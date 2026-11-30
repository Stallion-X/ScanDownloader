import json
from pathlib import Path
from types import MappingProxyType

import pytest

from scandl.sessions import SessionStore, apply_set_cookies, find_session
from scandl.types import SiteSession

GALLICA = "curl 'https://gallica.bnf.fr/iiif/x' -b 'cf_clearance=C1; JSESSIONID=J1' -A 'UA1'"


def _session(host: str) -> SiteSession:
    return SiteSession(host, MappingProxyType({"k": "v"}), MappingProxyType({}))


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://gallica.bnf.fr/iiif/ark:/12148/x/manifest.json", "gallica.bnf.fr"),
        ("https://img.gallica.bnf.fr/p1.jpg", "gallica.bnf.fr"),
        ("https://GALLICA.bnf.fr/x", "gallica.bnf.fr"),
        ("https://evilgallica.bnf.fr/x", None),
        ("https://gallica.bnf.fr.evil.com/x", None),
        ("https://bnf.fr/x", None),
        ("https://gallica.bnf.fr@evil.com/x", None),
        ("http://gallica.bnf.fr/x", None),
        ("not a url", None),
    ],
)
def test_find_session_matches_host_or_subdomain_only(url: str, expected: str | None) -> None:
    found = find_session(url, {"gallica.bnf.fr": _session("gallica.bnf.fr")})
    assert (found.host if found else None) == expected


def test_find_session_prefers_the_most_specific_site_and_allows_loopback_http() -> None:
    sessions = {"bnf.fr": _session("bnf.fr"), "img.bnf.fr": _session("img.bnf.fr")}
    found = find_session("https://a.img.bnf.fr/p.jpg", sessions)
    assert found is not None and found.host == "img.bnf.fr"
    loop = find_session("http://127.0.0.1:8080/x", {"127.0.0.1": _session("127.0.0.1")})
    assert loop is not None


def test_import_persists_and_reloads(tmp_path: Path) -> None:
    path = tmp_path / "cookies.json"
    store = SessionStore(path)
    status = store.import_curl(GALLICA)
    assert "gallica.bnf.fr" in status and "仅本次运行" not in status
    reloaded = SessionStore(path)
    assert reloaded.hosts() == ("gallica.bnf.fr",)
    session = reloaded.lookup("https://gallica.bnf.fr/iiif/x")
    assert session is not None
    assert dict(session.cookies) == {"cf_clearance": "C1", "JSESSIONID": "J1"}
    assert dict(session.headers) == {"user-agent": "UA1"}


def test_reimport_replaces_the_site_and_keeps_others(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "cookies.json")
    store.import_curl(GALLICA)
    store.import_curl("curl 'https://example.org/' -b 'sid=1'")
    store.import_curl("curl 'https://gallica.bnf.fr/' -b 'cf_clearance=C2'")
    reloaded = SessionStore(tmp_path / "cookies.json")
    assert set(reloaded.hosts()) == {"gallica.bnf.fr", "example.org"}
    gallica = reloaded.lookup("https://gallica.bnf.fr/")
    assert gallica is not None and dict(gallica.cookies) == {"cf_clearance": "C2"}


def test_damaged_file_is_ignored_with_a_warning_and_then_overwritten(tmp_path: Path) -> None:
    path = tmp_path / "cookies.json"
    path.write_text("{not json", encoding="utf-8")
    store = SessionStore(path)
    assert store.hosts() == () and len(store.warnings) == 1
    store.import_curl(GALLICA)
    assert json.loads(path.read_text(encoding="utf-8"))["sites"]["gallica.bnf.fr"]["cookies"]["cf_clearance"] == "C1"


def test_apply_set_cookies_updates_adds_and_expires() -> None:
    current = {"cf_clearance": "C1", "__cf_bm": "old", "gone": "x", "past": "y"}
    headers = [
        "__cf_bm=new; path=/; expires=Fri, 31 Dec 2099 23:59:59 GMT; HttpOnly",
        "added=1; Path=/",
        "gone=; Max-Age=0",
        "past=z; Expires=Thu, 01 Jan 1970 00:00:00 GMT",
        "garbage-without-equals",
        "maxage_wins=v; Expires=Thu, 01 Jan 1970 00:00:00 GMT; Max-Age=3600",
        "last_wins=v; Max-Age=3600; Max-Age=0",
        "bad_maxage=v; Max-Age=soon; Expires=Thu, 01 Jan 1970 00:00:00 GMT",
    ]
    assert apply_set_cookies(current, headers) == {
        "cf_clearance": "C1", "__cf_bm": "new", "added": "1", "maxage_wins": "v",
    }


def test_refresh_persists_for_a_known_host_and_ignores_others(tmp_path: Path) -> None:
    path = tmp_path / "cookies.json"
    store = SessionStore(path)
    store.import_curl(GALLICA)
    store.refresh("gallica.bnf.fr", ["__cf_bm=B2; path=/", "JSESSIONID=; Max-Age=0"])
    store.refresh("example.org", ["sid=1"])
    reloaded = SessionStore(path)
    assert reloaded.hosts() == ("gallica.bnf.fr",)
    session = reloaded.lookup("https://gallica.bnf.fr/")
    assert session is not None
    assert dict(session.cookies) == {"cf_clearance": "C1", "__cf_bm": "B2"}
    assert dict(session.headers) == {"user-agent": "UA1"}


def test_unwritable_location_keeps_the_import_for_this_run(tmp_path: Path) -> None:
    blocker = tmp_path / "a-file"
    blocker.write_text("x", encoding="utf-8")
    store = SessionStore(blocker / "cookies.json")
    status = store.import_curl(GALLICA)
    assert "仅本次运行" in status
    assert store.hosts() == ("gallica.bnf.fr",)
