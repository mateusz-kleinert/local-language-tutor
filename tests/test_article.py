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
