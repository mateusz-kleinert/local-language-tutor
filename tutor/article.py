"""Reading an article from the web, to talk about it."""

import re
import warnings
from dataclasses import dataclass

import httpx

with warnings.catch_warnings():
    # It imports proxy support that is not installed and not used here.
    warnings.filterwarnings("ignore", message="SOCKS support")
    import trafilatura

MAX_CHARS = 50_000  # What fits in the model's context beside the conversation
MIN_CHARS = 200  # Less is a cookie notice or a login page, not an article
MAX_BYTES = 10_000_000
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; article-reader)"}
_META_CHARSET = re.compile(rb"<meta[^>]*?charset\s*=[\s\"']*([\w.:-]+)", re.I)


class ArticleError(Exception):
    """A problem to show to the user as it is."""


@dataclass(frozen=True)
class Article:
    title: str
    text: str


def read_article(url: str) -> Article:
    if not re.match(r"[a-z][a-z0-9+.-]*://", url, re.IGNORECASE):
        url = f"https://{url}"
    page, charset = _download(url)
    return extract(page, url, charset)


def _download(url: str) -> tuple[bytes, str]:
    """The page, and its encoding if the server names one."""
    page = bytearray()
    try:
        with httpx.stream(
            "GET", url, headers=HEADERS, follow_redirects=True, timeout=20
        ) as response:
            response.raise_for_status()
            charset = response.charset_encoding or ""
            for chunk in response.iter_bytes():
                page += chunk
                if len(page) > MAX_BYTES:
                    raise ArticleError("The page is too large.")
    except httpx.HTTPStatusError as error:
        raise ArticleError(
            f"The website refused to show the page (error {error.response.status_code})."
        ) from error
    except httpx.TimeoutException as error:
        raise ArticleError("The website did not answer in time.") from error
    except (httpx.UnsupportedProtocol, httpx.InvalidURL, UnicodeError) as error:
        # UnicodeError: a part of the host name is empty or too long
        raise ArticleError("This is not a web address.") from error
    except httpx.HTTPError as error:
        raise ArticleError("The page could not be opened. Check the address.") from error
    except ValueError as error:  # From httpx, before it connects
        raise ArticleError(
            "The proxy in your environment variables is not supported."
        ) from error
    return bytes(page), charset


def _decode(page: bytes, charset: str) -> str | bytes:
    """The text of a page in the encoding it declares, even if some of it is invalid.

    Without a usable declaration the page stays as it is, for trafilatura to guess.
    """
    try:
        return page.decode()  # Valid UTF-8 is UTF-8, whatever the page declares
    except UnicodeDecodeError:
        pass
    if not charset and (declared := _META_CHARSET.search(page[:4096])):
        charset = declared[1].decode("ascii", "replace")
    if charset.lower() in ("iso-8859-1", "latin-1", "latin1", "us-ascii", "ascii"):
        charset = "cp1252"  # What these names mean on the web
    try:
        return page.decode(charset, "replace") if charset else page
    except (LookupError, UnicodeError):  # An unknown name, or not an encoding of text
        return page


def extract(page: bytes, url: str, charset: str = "") -> Article:
    """The title and text of the article, without menus, adverts and comments."""
    found = trafilatura.bare_extraction(
        _decode(page, charset),
        url=url,
        with_metadata=True,
        include_comments=False,
        include_tables=False,
    )
    text = (found.text or "").strip() if found else ""
    if len(text) < MIN_CHARS:
        raise ArticleError(
            "No article was found on this page. It may need a login or a full browser."
        )
    title = " ".join((found.title or url).split())
    return Article(title, shorten(text))


def shorten(text: str, limit: int = MAX_CHARS) -> str:
    """The beginning of a long text, up to the end of a paragraph or sentence."""
    if len(text) <= limit:
        return text
    text = text[:limit]
    for end in ("\n", ". ", " "):
        cut = text.rfind(end)
        if cut > limit // 2:
            return text[: cut + 1].rstrip()
    return text
