import io
import re
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from scandl.errors import PackageError
from scandl.naming import page_filename
from scandl.packager import package
from scandl.types import Document, OutputFormat, Page, PackageRequest

PAGES = tuple(Page(index=i, label=str(i), url=f"http://x/{i}") for i in (1, 2, 3))


def _jpeg(seed: int) -> bytes:
    buf = io.BytesIO()
    noise = Image.effect_noise((160, 160), 80 + seed).convert("RGB")
    noise.save(buf, "JPEG", quality=95)
    data = buf.getvalue()
    assert len(data) > 10000
    return data


@pytest.fixture
def req_factory(tmp_path: Path):
    pages_dir = tmp_path / "doc_pages"
    pages_dir.mkdir()
    blobs = {}
    for page in PAGES:
        blobs[page.index] = _jpeg(page.index)
        (pages_dir / page_filename(page)).write_bytes(blobs[page.index])
    doc = Document("p", "id", "t", "http://x", PAGES)

    def make(fmt: OutputFormat, keep: bool = True) -> PackageRequest:
        return PackageRequest(doc, pages_dir, tmp_path / "out" / "nested", "doc", fmt, keep)

    make.blobs = blobs
    make.pages_dir = pages_dir
    return make


def test_zip_round_trip_and_keep_pages(req_factory):
    out = package(req_factory(OutputFormat.ZIP, keep=True))
    assert out.name == "doc.zip"
    with zipfile.ZipFile(out) as zf:
        assert zf.namelist() == [page_filename(p) for p in PAGES]
        for page in PAGES:
            assert zf.read(page_filename(page)) == req_factory.blobs[page.index]
    assert req_factory.pages_dir.is_dir()
    assert not list(out.parent.glob("*.part"))


def test_zip_without_keep_removes_pages_dir_after_success(req_factory):
    out = package(req_factory(OutputFormat.ZIP, keep=False))
    assert out.is_file()
    assert not req_factory.pages_dir.exists()


def test_zip_overwrites_existing(req_factory):
    req = req_factory(OutputFormat.ZIP)
    req.output_dir.mkdir(parents=True)
    (req.output_dir / "doc.zip").write_bytes(b"old")
    out = package(req)
    with zipfile.ZipFile(out) as zf:
        assert len(zf.namelist()) == 3


@pytest.mark.parametrize("fmt", [OutputFormat.ZIP, OutputFormat.PDF, OutputFormat.FOLDER])
@pytest.mark.parametrize("damage", ["missing", "empty"])
def test_bad_page_fails_and_keeps_everything(req_factory, fmt, damage):
    target = req_factory.pages_dir / page_filename(PAGES[1])
    if damage == "missing":
        target.unlink()
    else:
        target.write_bytes(b"")
    req = req_factory(fmt, keep=False)
    with pytest.raises(PackageError, match=r"page 2\b") as info:
        package(req)
    assert info.value.kind == "package"
    assert req_factory.pages_dir.is_dir()
    assert not list(req.output_dir.rglob("*.part"))
    assert not list(req.output_dir.glob("doc*"))


def test_failed_write_keeps_pages_and_old_zip(req_factory, monkeypatch):
    req = req_factory(OutputFormat.ZIP, keep=False)
    req.output_dir.mkdir(parents=True)
    (req.output_dir / "doc.zip").write_bytes(b"old")

    def broken(archive, sources):
        raise PackageError("zip verification failed: simulated")

    monkeypatch.setattr("scandl.packager._verify_zip", broken)
    with pytest.raises(PackageError):
        package(req)
    assert (req.output_dir / "doc.zip").read_bytes() == b"old"
    assert not list(req.output_dir.glob("*.part"))
    assert req_factory.pages_dir.is_dir()


def test_verify_detects_size_mismatch(tmp_path):
    from scandl.packager import _verify_zip

    src = tmp_path / "p001.jpg"
    src.write_bytes(b"x" * 100)
    archive = tmp_path / "a.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("p001.jpg", b"x" * 99)
    with pytest.raises(PackageError):
        _verify_zip(archive, [src])


def test_folder_moves_pages_and_replaces_existing(req_factory):
    req = req_factory(OutputFormat.FOLDER, keep=True)
    stale = req.output_dir / "doc"
    stale.mkdir(parents=True)
    (stale / "stale.txt").write_text("old")
    out = package(req)
    assert out == stale
    assert not req_factory.pages_dir.exists()
    assert sorted(p.name for p in out.iterdir()) == [page_filename(p) for p in PAGES]
    assert not (req.output_dir / "doc.old").exists()


def test_pdf_embeds_jpeg_losslessly(req_factory):
    pytest.importorskip("img2pdf", reason="img2pdf is not installed; PDF output unavailable")
    out = package(req_factory(OutputFormat.PDF, keep=False))
    data = out.read_bytes()
    assert data.startswith(b"%PDF")
    for blob in req_factory.blobs.values():
        assert blob in data
    assert len(re.findall(rb"/Type\s*/Page\b", data)) == 3
    assert not req_factory.pages_dir.exists()
    assert not list(out.parent.glob("*.part"))


_XPS_NS = "http://schemas.microsoft.com/xps/2005/06"
_XPS_FILES = {
    "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="fdseq" ContentType="application/vnd.ms-package.xps-fixeddocumentsequence+xml"/>'
    '<Default Extension="fdoc" ContentType="application/vnd.ms-package.xps-fixeddocument+xml"/>'
    '<Default Extension="xaml" ContentType="application/vnd.ms-package.xps-fixedpage+xml"/></Types>',
    "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Type="http://schemas.microsoft.com/xps/2005/06/fixedrepresentation" Target="/FixedDocumentSequence.fdseq" Id="R0"/></Relationships>',
    "FixedDocumentSequence.fdseq": f'<FixedDocumentSequence xmlns="{_XPS_NS}"><DocumentReference Source="/Document/FixedDocument.fdoc"/></FixedDocumentSequence>',
    "Document/FixedDocument.fdoc": f'<FixedDocument xmlns="{_XPS_NS}"><PageContent Source="/Pages/1.xaml"/><PageContent Source="/Pages/2.xaml"/></FixedDocument>',
    "Pages/1.xaml": f'<FixedPage xmlns="{_XPS_NS}" Width="200" Height="300"><Path Data="M 10,10 L 190,10 L 190,290 Z" Fill="#FF000000"/></FixedPage>',
    "Pages/2.xaml": f'<FixedPage xmlns="{_XPS_NS}" Width="200" Height="300"><Path Data="M 10,10 L 100,10 L 100,100 Z" Fill="#FF000000"/></FixedPage>',
}


@pytest.mark.parametrize("fmt", list(OutputFormat))
def test_xod_document_always_becomes_a_vector_pdf(tmp_path: Path, fmt: OutputFormat) -> None:
    pymupdf = pytest.importorskip("pymupdf")
    page = Page(index=1, label="xod", url="https://x/doc.pdf.xod", ext="xod")
    pages_dir = tmp_path / "doc_pages"
    pages_dir.mkdir()
    with zipfile.ZipFile(pages_dir / page_filename(page), "w") as archive:
        for name, body in _XPS_FILES.items():
            archive.writestr(name, body)
    req = PackageRequest(Document("schott", "1", "t", "https://x", (page,)), pages_dir, tmp_path / "out", "doc", fmt, False)
    result = package(req)
    assert result == tmp_path / "out" / "doc.pdf"
    with pymupdf.open(result) as pdf:
        assert pdf.page_count == 2
        assert len(pdf[0].get_drawings()) == 1
    assert not pages_dir.exists()
    assert not list((tmp_path / "out").glob("*.part"))


def test_damaged_xod_is_a_package_error(tmp_path: Path) -> None:
    pytest.importorskip("pymupdf")
    page = Page(index=1, label="xod", url="https://x/doc.pdf.xod", ext="xod")
    pages_dir = tmp_path / "doc_pages"
    pages_dir.mkdir()
    with zipfile.ZipFile(pages_dir / page_filename(page), "w") as archive:
        for name, body in _XPS_FILES.items():
            if name != "Pages/2.xaml":
                archive.writestr(name, body)
    req = PackageRequest(Document("schott", "1", "t", "https://x", (page,)), pages_dir, tmp_path / "out", "doc", OutputFormat.ZIP, True)
    with pytest.raises(PackageError):
        package(req)
    assert not list((tmp_path / "out").glob("*"))
