"""Pure text helpers: HTML to readable text, and the normal forms used for de-duplication."""
import hashlib
import html
import json
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup, NavigableString

_BLOCKS = {"p", "div", "section", "article", "ul", "ol", "table", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6"}


def html_to_text(value: str | None) -> str:
    """Convert HTML to plain text with line breaks and bullets. No markup survives, so it is safe to display."""
    if not value:
        return ""
    if "&lt;" in value and "<" not in value:  # some feeds escape their markup twice
        value = html.unescape(value)
    if "<" not in value:
        return _tidy(html.unescape(value))
    soup = BeautifulSoup(value, "lxml")
    for tag in soup(["script", "style", "noscript", "iframe", "svg", "head"]):
        tag.decompose()
    for li in soup.find_all("li"):
        li.insert(0, NavigableString("\n• "))
    for tag in soup.find_all(_BLOCKS):
        if tag.name == "br":
            tag.replace_with("\n")
        else:
            tag.insert(0, NavigableString("\n"))
            tag.append(NavigableString("\n"))
    return _tidy(soup.get_text())


def _tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\xa0", " ").replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"•\s*\n+\s*", "• ", text)
    text = re.sub(r"\n+(?=• )", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _ascii(value: str) -> str:
    return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode() or value


_COMPANY_SUFFIX = re.compile(
    r"\b(incorporated|inc|llc|llp|ltd|limited|pvt|private|corp|corporation|gmbh|ag|se|bv|sa|sas|plc|pty|co|kg|ug)\b")


def norm_company(value: str) -> str:
    text = re.sub(r"[^a-z0-9 ]+", " ", _ascii(value).lower().replace("&", " and "))
    stripped = re.sub(r"\s+", " ", _COMPANY_SUFFIX.sub(" ", text)).strip()
    return (stripped or re.sub(r"\s+", " ", text).strip() or value.lower().strip())[:200]


_TITLE_SUBS = [
    (re.compile(r"\((?:[mwfdxhi*]\s*[/|]\s*)+[a-z*]+\)|\b(?:m/w/d|m/f/d|f/m/d|w/m/d|h/f)\b", re.I), " "),
    (re.compile(r"\bsr\b\.?", re.I), "senior"),
    (re.compile(r"\bjr\b\.?", re.I), "junior"),
    (re.compile(r"\b(?:back)[- ]end\b", re.I), "backend"),
    (re.compile(r"\b(?:front)[- ]end\b", re.I), "frontend"),
    (re.compile(r"\bfull[- ]stack\b", re.I), "fullstack"),
    (re.compile(r"\bmid[- ]level\b", re.I), "mid"),
]


def norm_title(value: str) -> str:
    text = value
    for pattern, replacement in _TITLE_SUBS:
        text = pattern.sub(replacement, text)
    text = _ascii(text).lower()
    text = re.sub(r"[^a-z0-9+#. ]+", " ", text)
    text = re.sub(r"(?<!\S)\.(?=\s|$)|\.(?=\s|$)", " ", text)
    return (re.sub(r"\s+", " ", text).strip() or value.lower().strip())[:300]


_TRACKING = re.compile(r"^(utm_.*|ref|referrer|referer|source|src|gh_src|lever-source|lever-origin|fbclid|gclid|trk|mc_.*)$", re.I)


def norm_url(url: str) -> str:
    """Canonical URL for comparison only: tracking parameters, fragment, www and trailing slash removed."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower().removeprefix("www.")
    query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query) if not _TRACKING.match(k)))
    path = re.sub(r"/(apply|application)$", "", parts.path.rstrip("/"))
    return urlunsplit(("https", host, path, query, ""))[:2000]


def is_http_url(url: str | None) -> bool:
    if not url:
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname)


def stable_hash(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()
