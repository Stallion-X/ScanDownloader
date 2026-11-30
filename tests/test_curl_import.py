import pytest

from scandl.curl_import import parse_curl
from scandl.errors import CookieImportError

CHROME_BASH = r"""curl --url 'https://gallica.bnf.fr/iiif/ark:/12148/x/manifest.json' \
  -H 'accept: text/html,application/xhtml+xml' \
  -H 'accept-language: zh-CN,zh;q=0.9' \
  -H 'cache-control: max-age=0' \
  -b $'tarteaucitrongallica=\u0021xiti=wait; xtvrn=$18798$566142$; cf_clearance=AAA-bbb_ccc; JSESSIONID=J1' \
  -H 'sec-ch-ua: "Chromium";v="158", "Google Chrome";v="158"' \
  -H 'sec-ch-ua-platform: "Windows"' \
  -H 'sec-fetch-dest: document' \
  -H 'user-agent: Mozilla/5.0 Chrome/158'"""


def test_chrome_bash_copy_keeps_cookies_and_identity_headers_only() -> None:
    (session,) = parse_curl(CHROME_BASH)
    assert session.host == "gallica.bnf.fr"
    assert dict(session.cookies) == {
        "tarteaucitrongallica": "!xiti=wait",
        "xtvrn": "$18798$566142$",
        "cf_clearance": "AAA-bbb_ccc",
        "JSESSIONID": "J1",
    }
    assert dict(session.headers) == {
        "accept-language": "zh-CN,zh;q=0.9",
        "sec-ch-ua": '"Chromium";v="158", "Google Chrome";v="158"',
        "sec-ch-ua-platform": '"Windows"',
        "user-agent": "Mozilla/5.0 Chrome/158",
    }


def test_repeated_commands_later_wins_and_hosts_are_kept_apart() -> None:
    text = (
        CHROME_BASH
        + " ;\ncurl 'https://gallica.bnf.fr/a' -b 'cf_clearance=NEWER' -A 'UA2' ;\n"
        + "curl \"https://www.example.org/p\" -H \"Cookie: sid=42; theme=dark\""
    )
    sessions = {s.host: s for s in parse_curl(text)}
    assert set(sessions) == {"gallica.bnf.fr", "www.example.org"}
    assert dict(sessions["gallica.bnf.fr"].cookies) == {"cf_clearance": "NEWER"}
    assert sessions["gallica.bnf.fr"].headers["user-agent"] == "UA2"
    assert dict(sessions["www.example.org"].cookies) == {"sid": "42", "theme": "dark"}


def test_copy_all_skips_requests_without_cookies() -> None:
    text = "curl 'https://fonts.example.net/a.woff2' -H 'user-agent: UA' ;\n" + CHROME_BASH
    assert [s.host for s in parse_curl(text)] == ["gallica.bnf.fr"]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "hello world",
        "fetch('https://x.org/', {credentials: 'include'})",
        "curl -b 'a=1'",
        "curl 'https://x.org/a'",
        "curl 'https://x.org/a' ; curl 'https://y.org/b'",
        "curl 'https://x.org/a' -b 'unterminated",
        "curl 'https://x.org/a' -b $'sid=1\\r\\nX-Evil: 1'",
    ],
)
def test_unusable_text_is_a_readable_error(text: str) -> None:
    with pytest.raises(CookieImportError):
        parse_curl(text)


def test_repr_never_shows_secrets() -> None:
    (session,) = parse_curl(CHROME_BASH)
    assert "AAA-bbb_ccc" not in repr(session)
    assert "Chrome/158" not in repr(session)
