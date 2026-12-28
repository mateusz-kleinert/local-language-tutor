import httpx
import pytest

from tutor import article
from tutor.article import ArticleError, extract, read_article, shorten

SENTENCE = "Bees visit many flowers every day and carry pollen between them. "
PAGE = f"""<html><head><title>Why bees matter</title></head><body>
<nav><a href="/">Home</a> <a href="/login">Log in</a></nav>
<article><h1>Why bees matter</h1><p>{SENTENCE * 4}</p><p>{SENTENCE * 3}</p></article>
<footer>Copyright notice</footer></body></html>""".encode()


def answer_with(monkeypatch, handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(article.httpx, "stream", client.stream)


def test_only_the_article_is_kept():
    found = extract(PAGE, "https://example.com/bees")
    assert found.title == "Why bees matter"
    assert "carry pollen" in found.text
    assert "Log in" not in found.text
    assert "Copyright" not in found.text


@pytest.mark.parametrize(
    "page", [b"", b"%PDF-1.7 \x00\x01", b"<html><body><p>Please log in</p></body></html>"]
)
def test_page_without_an_article(page):
    with pytest.raises(ArticleError, match="No article"):
        extract(page, "https://example.com")


POLISH = "Zażółć gęślą jaźń: ważne spółki i łąki są piękne, mówi leśniczy. "
POLISH_PAGE = f"""<html><head>META<title>Ważne</title></head><body><article>
<p>{POLISH * 4}</p><p>{POLISH * 3}</p></article></body></html>"""


@pytest.mark.parametrize(
    "encoding, header, meta",
    [
        ("utf-8", "text/html; charset=iso-8859-1", b""),  # The server is wrong
        ("iso-8859-2", "text/html; charset=ISO-8859-2", b""),
        ("iso-8859-2", "text/html", b"<meta http-equiv='Content-Type'"
         b" content='text/html; charset=iso-8859-2'>"),
        ("cp1250", "text/html; charset=windows-1250", b""),
    ],
)
def test_letters_survive_in_any_declared_encoding(monkeypatch, encoding, header, meta):
    page = POLISH_PAGE.encode(encoding).replace(b"META", meta)
    answer_with(
        monkeypatch,
        lambda request: httpx.Response(200, content=page, headers={"Content-Type": header}),
    )
    found = read_article("example.com")
    assert found.title == "Ważne"
    assert POLISH.strip() in found.text


@pytest.mark.parametrize("charset, meta", [("utf-8", ""), ("", "<meta charset=utf-8>")])
def test_one_invalid_byte_does_not_garble_the_page(charset, meta):
    text = "La región está lejos. El niño preguntó por qué la canción terminó así. "
    page = f"<html><head>{meta}</head><body><article><p>{text * 4}</p></article>".encode()
    page += b"<footer>\xff</footer></body></html>"
    assert text.strip() in extract(page, "https://example.com", charset).text


@pytest.mark.parametrize("charset", ["", "no-such-encoding", "base64"])
def test_page_without_a_usable_encoding_is_still_read(charset):
    page = PAGE.replace(b"Copyright", b"\xa9")
    assert "carry pollen" in extract(page, "https://example.com", charset).text


@pytest.mark.parametrize(
    "proxy, problem",
    [("socks5://127.0.0.1:1", "could not be opened"), ("socks://127.0.0.1:1", "proxy")],
)
def test_socks_proxy_in_the_environment(monkeypatch, proxy, problem):
    for name in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setenv("ALL_PROXY", proxy)
    with pytest.raises(ArticleError, match=problem):
        read_article("https://example.com")


def test_https_is_added(monkeypatch):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, content=PAGE)

    answer_with(monkeypatch, handler)
    assert read_article("example.com/bees").title == "Why bees matter"
    assert seen == ["https://example.com/bees"]


def test_problems_are_explained(monkeypatch):
    answer_with(monkeypatch, lambda request: httpx.Response(403))
    with pytest.raises(ArticleError, match="403"):
        read_article("https://example.com")


@pytest.mark.parametrize("url", ["ftp://example.com/x", "https://", "not a url", "http://[x", "example..com/x", "a" * 64 + ".com"])
def test_not_a_web_address(url):
    with pytest.raises(ArticleError):
        read_article(url)


def test_long_text_ends_at_a_paragraph_or_sentence():
    assert shorten("short", 100) == "short"
    assert shorten("a" * 60 + "\n" + "b" * 60, 100) == "a" * 60
    assert shorten("a" * 60 + ". " + "b" * 60, 100) == "a" * 60 + "."
    assert len(shorten("a" * 200, 100)) == 100
