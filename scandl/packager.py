"""Turn a directory of downloaded page files into a zip, a folder or a PDF."""

from __future__ import annotations

import os
import shutil
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import assert_never

from scandl.errors import PackageError
from scandl.naming import page_filename
from scandl.types import OutputFormat, PackageRequest

_ZIP_LEVEL = 6


def _ordered_sources(req: PackageRequest) -> list[Path]:
    """Page files in Page.index order; every one must exist and be non-empty."""
    sources: list[Path] = []
    for page in sorted(req.doc.pages, key=lambda p: p.index):
        path = req.pages_dir / page_filename(page)
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise PackageError(f"page {page.index} is missing: {path}") from exc
        if size == 0:
            raise PackageError(f"page {page.index} is empty: {path}")
        sources.append(path)
    return sources


def _verify_zip(archive: Path, sources: list[Path]) -> None:
    try:
        with zipfile.ZipFile(archive) as zf:
            bad = zf.testzip()
            if bad is not None:
                raise PackageError(f"zip verification failed: corrupt entry {bad}")
            infos = zf.infolist()
            if len(infos) != len(sources):
                raise PackageError(
                    f"zip verification failed: {len(infos)} entries, expected {len(sources)}"
                )
            for info, src in zip(infos, sources, strict=True):
                if info.filename != src.name or info.file_size != src.stat().st_size:
                    raise PackageError(f"zip verification failed: entry {info.filename} differs")
    except (zipfile.BadZipFile, OSError) as exc:
        raise PackageError(f"zip verification failed: {exc}") from exc


def _write_zip(part: Path, sources: list[Path]) -> None:
    try:
        with zipfile.ZipFile(
            part, "w", zipfile.ZIP_DEFLATED, compresslevel=_ZIP_LEVEL
        ) as zf:
            for src in sources:
                zf.write(src, arcname=src.name)
    except (OSError, zipfile.BadZipFile) as exc:
        raise PackageError(f"cannot write zip: {exc}") from exc
    _verify_zip(part, sources)


def _write_pdf(part: Path, sources: list[Path]) -> None:
    try:
        import img2pdf
    except ImportError as exc:
        raise PackageError("PDF needs img2pdf, which is not available") from exc
    try:
        data = img2pdf.convert([str(src) for src in sources])
        part.write_bytes(data)
    except (img2pdf.ImageOpenError, img2pdf.PdfTooLargeError, ValueError, OSError) as exc:
        raise PackageError(f"PDF needs img2pdf to read every page, but conversion failed: {exc}") from exc


def _write_xod_pdf(part: Path, sources: list[Path]) -> None:
    """XOD is XPS underneath: convert each document to PDF (text and vectors stay vectors)."""
    try:
        import pymupdf
    except ImportError as exc:
        raise PackageError("converting XOD to PDF needs PyMuPDF, which is not available") from exc
    pymupdf.TOOLS.mupdf_display_errors(False)
    try:
        with pymupdf.open() as merged:
            for src in sources:
                with pymupdf.open(src, filetype="xps") as xps:
                    with pymupdf.open("pdf", xps.convert_to_pdf()) as converted:
                        merged.insert_pdf(converted)
            merged.save(part, garbage=4, deflate=True)
    except (RuntimeError, ValueError, OSError, pymupdf.mupdf.FzErrorBase) as exc:
        raise PackageError(f"cannot convert XOD to PDF: {exc}") from exc


def _publish_file(
    final: Path, sources: list[Path], writer: Callable[[Path, list[Path]], None]
) -> None:
    """Write via a .part file and atomically replace `final`; clean up on failure."""
    part = final.with_name(final.name + ".part")
    try:
        writer(part, sources)
        os.replace(part, final)
    except OSError as exc:
        raise PackageError(f"cannot publish {final.name}: {exc}") from exc
    finally:
        part.unlink(missing_ok=True)


def _package_folder(req: PackageRequest) -> Path:
    target = req.output_dir / req.name
    if target.resolve() == req.pages_dir.resolve():
        return target
    backup = req.output_dir / f"{req.name}.old"
    try:
        if backup.exists():
            shutil.rmtree(backup)
        if target.exists():
            os.replace(target, backup)
        try:
            shutil.move(req.pages_dir, target)
        except OSError:
            if backup.exists():
                os.replace(backup, target)
            raise
        if backup.exists():
            shutil.rmtree(backup)
    except OSError as exc:
        raise PackageError(f"cannot move pages to {target}: {exc}") from exc
    return target


def _drop_pages(req: PackageRequest) -> None:
    if req.keep_pages:
        return
    try:
        shutil.rmtree(req.pages_dir)
    except OSError as exc:
        raise PackageError(f"packaged, but cannot remove {req.pages_dir}: {exc}") from exc


def package(req: PackageRequest) -> Path:
    """Build the artifact for `req.fmt` and return its path."""
    sources = _ordered_sources(req)
    try:
        req.output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PackageError(f"cannot create {req.output_dir}: {exc}") from exc
    if all(page.ext == "xod" for page in req.doc.pages):
        # A viewer document, not page images: the only useful result is a PDF, whatever req.fmt says.
        final = req.output_dir / f"{req.name}.pdf"
        _publish_file(final, sources, _write_xod_pdf)
        _drop_pages(req)
        return final
    match req.fmt:
        case OutputFormat.FOLDER:
            return _package_folder(req)
        case OutputFormat.ZIP:
            final = req.output_dir / f"{req.name}.zip"
            _publish_file(final, sources, _write_zip)
        case OutputFormat.PDF:
            final = req.output_dir / f"{req.name}.pdf"
            _publish_file(final, sources, _write_pdf)
        case _:
            assert_never(req.fmt)
    _drop_pages(req)
    return final
