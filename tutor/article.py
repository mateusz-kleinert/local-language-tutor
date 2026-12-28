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


class ArticleError(Exception):
    """A problem to show to the user as it is."""


@dataclass(frozen=True)
class Article:
    title: str
    text: str


def read_article(url: str) -> Article:
    if not re.match(r"[a-z][a-z0-9+.-]*://", url, re.IGNORECASE):
        url = f"https://{url}"
    return extract(_download(url), url)


def _download(url: str) -> bytes:
    page = bytearray()
    try:
        with httpx.stream(
            "GET", url, headers=HEADERS, follow_redirects=True, timeout=20
        ) as response:
            response.raise_for_status()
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
    return bytes(page)


def extract(page: bytes, url: str) -> Article:
    """The title and text of the article, without menus, adverts and comments."""
    found = trafilatura.bare_extraction(
        page, url=url, with_metadata=True, include_comments=False, include_tables=False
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
