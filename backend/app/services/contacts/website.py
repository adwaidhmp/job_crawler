"""Finds a company's own website, and reads the pages on it that are likely to have contact details."""
import asyncio
import math
import re
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from urllib.parse import urldefrag, urljoin, urlsplit

import httpcore
from bs4 import BeautifulSoup
from rapidfuzz import fuzz

from app.services.contacts.extract import EMAIL, FREE_MAIL, Contact, from_page, merge
from app.services.crawling import safety
from app.services.crawling.fetcher import Fetcher, FetchError
from app.services.crawling.safety import UnsafeUrlError, is_prohibited_domain
from app.sources.career_page import HOSTED, site_of
from app.utils.text import html_to_text, is_http_url, norm_company, norm_url

MAX_PAGES = 15
_ENDINGS = ("com", "in", "ai", "io", "co", "co.in", "net", "org")
_BOARD_WORDS = re.compile(r"\b(careers?|jobs?|job board|hiring)\b", re.I)
_COMMON_WORDS = re.compile(r"\b(technolog(y|ies)|tech|solutions?|services?|software|systems?|labs?|group|global|india|company|consulting|consultancy|the)\b")
_PARKED = re.compile(r"domain (name )?(is|may be) (for sale|available)|buy this domain|this domain is parked|parked free|domain for sale|hugedomains|sedo domain", re.I)
_NOT_OWN = re.compile(r"(^|\.)(facebook|twitter|x|instagram|youtube|github|medium|crunchbase|glassdoor|wikipedia|google|greenhouse|lever|ashbyhq|himalayas|bit|t|forms|notion|linktr)\."
                      r"(com|io|co|org|app|ly|gle|site|ee)$", re.I)
_NO_NAME = re.compile(r"\b(stealth|confidential|undisclosed|anonymous|unnamed|hiring company|our client)\b", re.I)
_PAGE_RANK = [(re.compile(p, re.I), rank) for p, rank in (
    (r"contact|reach-?us|get-?in-?touch|impressum|imprint", 0), (r"career|jobs?\b|join|hiring|recruit|vacanc|opening|work-?with|life-?at|\bhr\b", 1),
    (r"about|team|people|company|who-we-are|office|location", 2), (r"support|help|faq|legal|privacy|terms", 3))]
_ARTICLE = re.compile(r"/(blogs?|news|articles?|insights?|resources?|case-stud(y|ies)|press|events?|products?|docs|tag|category|login|signup)(/|$)", re.I)
_COMMON_PATHS = ("/contact", "/contact-us", "/careers", "/about", "/about-us")

Read = Callable[[str], Awaitable[tuple[str, str]]]


def _compact(value: str) -> str:
    return value.replace(" ", "")


def names_of(company: str) -> tuple[str, str]:
    """The full normal form, and the part that identifies the company: ("acme software solutions", "acme")."""
    full = norm_company(_BOARD_WORDS.sub(" ", company)) or norm_company(company)
    core = re.sub(r"\s+", " ", _COMMON_WORDS.sub(" ", full)).strip()
    return full, core or full


def resembles(company: str, url: str) -> bool:
    """Does this address look like the company's own?"""
    label = re.sub(r"[^a-z0-9]", "", site_of(url).split(".")[0].lower())
    full, core = map(_compact, names_of(company))
    return len(label) >= 2 and (site_of(url).lower().replace(".", "") == full or label in (full, core) or len(label) >= 5 and max(fuzz.ratio(label, full), fuzz.ratio(label, core)) >= 88)


def _own(url: str | None) -> bool:
    host = urlsplit(url or "").hostname or ""
    return is_http_url(url) and not _NOT_OWN.search(host) and not HOSTED.search(host) and not is_prohibited_domain(url)


class Likeness:
    """Tells whether a website and a company's job postings are about the same business, by the unusual words they share.

    A name alone proves little: cred.ai, cred.org and cred.club are three organisations."""

    def __init__(self, company: str, postings: list[str], others: list[str]):
        known = [_words(text) for text in others]  # postings of other companies show which words are common
        counts = Counter(word for words in known for word in words)
        ours = set().union(*map(_words, postings)) - _words(company)
        self.weights = {w: math.log((len(known) + 1) / (counts[w] + 1)) for w in ours if counts[w] <= 0.08 * len(known)}
        self.distinct_name = len(_compact(names_of(company)[1])) >= 8  # "quantum strides" is rarely two companies, "vertex" often is

    def score(self, text: str) -> float:
        """0 if the text does not look like the same business. The limits come from comparing about 80 real companies with sites of the same name."""
        shared = self.weights.keys() & _words(text)
        score = sum(self.weights[w] for w in shared)
        enough = score >= 50 or score >= 25 and len(shared) >= 0.08 * len(self.weights) or self.distinct_name and score >= 12
        return score if enough else 0


def _words(text: str) -> set[str]:
    return set(re.findall(r"[^\W\d_]{5,}", text.lower()))


async def website_on_board(url: str, fetcher: Fetcher) -> str | None:
    """The company's website as given on a job board's page for one of its jobs."""
    try:
        if not await fetcher.robots_allowed(url):
            return None
        page = await fetcher.get(url, cache_ttl=86400)
    except (FetchError, UnsafeUrlError):
        return None
    soup = BeautifulSoup(page.text, "lxml")
    found = []
    for script in soup.find_all("script", type="application/ld+json"):
        found += re.findall(r'"sameAs"\s*:\s*\[?\s*"([^"]+)"', script.string or "")
    found += re.findall(r'"publicWebsite"\s*:\s*"([^"]+)"', page.text)  # Ashby
    if site_of(url) == "lever.co":  # its pages link to nothing but Lever, the company and the company's profiles
        found += [a["href"] for a in soup.find_all("a", href=True)]
    for address in (a.replace("\\/", "/") for a in found):
        if _own(address) and site_of(address) != site_of(url):
            return f"https://{site_of(address)}/"
    return None


async def find_website(company: str, texts: list[str], stated: list[str], boards: list[str], likeness: Likeness, fetcher: Fetcher) -> tuple[str | None, bool]:
    """(address, was it guessed). Stated addresses come first, then those in job postings and on job boards, then a check of likely names."""
    for url in stated:
        if _own(url):
            parts = urlsplit(url)
            return f"{parts.scheme}://{parts.netloc}/", False
    for text in texts:
        addresses = [f"https://{m.group(0).rpartition('@')[2].lower()}/" for m in EMAIL.finditer(text)] + re.findall(r"https?://[^\s\"'<>)]+", text)
        for url in addresses:
            if _own(url) and site_of(url) not in FREE_MAIL and resembles(company, url):
                return f"https://{site_of(url)}/", False
    for url in boards:
        if address := await website_on_board(url, fetcher):
            return address, False
    if _NO_NAME.search(company):
        return None, False
    full, core = names_of(company)

    async def best(urls: list[str]) -> str | None:
        scores = await asyncio.gather(*(_score(full, url, likeness, fetcher) for url in urls))
        top = max(scores, default=0)
        return next(url for url, score in zip(urls, scores, strict=True) if score >= 0.9 * top) if top else None  # one site often has several addresses: prefer .com

    if key := fetcher.settings.brave_search_api_key:
        try:
            data = (await fetcher.get("https://api.search.brave.com/res/v1/web/search", params={"q": f'"{company}" official website', "count": 10}, cache_ttl=30 * 86400, min_interval=1.1,
                                      headers={"X-Subscription-Token": key.get_secret_value(), "Accept": "application/json"})).json()
            results = [r.get("url") for r in (data.get("web") or {}).get("results", [])]
            if url := await best(list(dict.fromkeys(f"https://{site_of(u)}/" for u in results if _own(u) and resembles(company, u)))):
                return url, True
        except FetchError:
            pass
    labels = [label for label in dict.fromkeys((_compact(full), full.replace(" ", "-"), _compact(core))) if re.fullmatch(r"[a-z0-9-]{4,63}", label)]
    if match := re.fullmatch(r"(.{2,}) (ai|io|co)", full):  # "Hypeon AI" is usually at hypeon.ai
        if url := await best([f"https://{label}.{match[2]}/" for label in dict.fromkeys((_compact(match[1]), match[1].replace(" ", "-"))) if re.fullmatch(r"[a-z0-9-]{2,63}", label)]):
            return url, True
    for label in labels:
        if url := await best([f"https://{label}.{ending}/" for ending in _ENDINGS]):
            return url, True
    return None, False


async def _score(full_name: str, url: str, likeness: Likeness, fetcher: Fetcher) -> float:
    """How well the site at a guessed address fits the company; 0 if it is not the company's."""
    host = urlsplit(url).hostname
    try:
        await safety.resolve_public(host, 443)  # most guesses do not exist; do not spend a request on them
        if not await fetcher.robots_allowed(url):
            return 0
        page = await fetcher.get(url, cache_ttl=86400)
    except (FetchError, UnsafeUrlError, httpcore.ConnectError, OSError, UnicodeError):
        return 0
    if site_of(page.url) != site_of(url) and not resembles(full_name, page.url):
        return 0
    soup = BeautifulSoup(page.text, "lxml")
    title = soup.title.get_text(" ") if soup.title else ""
    meta = " ".join(str(m.get("content") or "")[:300] for m in soup.select('meta[property="og:site_name"], meta[property="og:title"], meta[property="og:description"], meta[name="description"]'))
    text = html_to_text(page.text)
    if _PARKED.search(f"{title} {text[:3000]}"):
        return 0
    text = f"{title} {meta} {text}"[:60000]
    return likeness.score(text) if f" {full_name} " in f" {norm_company(text)} " or _name_in(full_name, text) else 0


def _name_in(name: str, text: str) -> bool:
    return bool(re.search(r"\b" + r"[\W_]*".join(map(re.escape, name.split())) + r"\b", text, re.I))


def _links(html: str, page_url: str, site: str) -> dict[str, int]:
    found: dict[str, int] = {}
    for a in BeautifulSoup(html, "lxml").find_all("a", href=True):
        try:
            url = urldefrag(urljoin(page_url, a["href"].strip())).url
            parts = urlsplit(url)
        except ValueError:
            continue
        if parts.scheme not in ("http", "https") or site_of(url) != site or re.search(r"\.(pdf|docx?|png|jpe?g|gif|svg|zip|mp4|xml|ics)$", parts.path, re.I):
            continue
        if _ARTICLE.search(parts.path):
            continue
        label = f"{parts.path} {a.get_text(' ')[:60]}"
        rank = next((r for pattern, r in _PAGE_RANK if pattern.search(label)), None)
        if rank is not None:
            depth = parts.path.strip("/").count("/")
            found[url] = min(found.get(url, 99), rank * 10 + min(depth, 9))
    return found


async def read_site(start: list[str], read: Read, region: str | None, max_pages: int = MAX_PAGES, seconds: float = 60) -> tuple[list[Contact], int]:
    """Contacts on the site, and how many pages were read. Stops once both an HR e-mail and a phone number are known."""
    site = site_of(start[0])
    root = f"{urlsplit(start[0]).scheme}://{urlsplit(start[0]).netloc}"
    queue = {url: -1 for url in start} | {root + path: 25 for path in _COMMON_PATHS}  # guessed paths come after real links
    seen: set[str] = set()
    contacts: list[Contact] = []
    pages = attempts = 0
    stop_at = time.monotonic() + seconds  # keep what a slow site has given so far
    while queue and time.monotonic() < stop_at and pages < max_pages and attempts < max_pages * 2:
        url = min(queue, key=queue.get)
        del queue[url]
        if norm_url(url) in seen:
            continue
        seen.add(norm_url(url))
        attempts += 1
        try:
            final, html = await read(url)
        except (FetchError, UnsafeUrlError):
            continue
        if site_of(final) != site and pages:
            continue
        site = site_of(final)  # the first page may redirect to the company's current domain
        seen.add(norm_url(final))
        pages += 1
        contacts = merge([*contacts, *from_page(html, final, region)])
        if any(c.hr and c.kind == "email" for c in contacts) and any(c.kind == "phone" for c in contacts):
            break
        for link, rank in _links(html, final, site).items():
            if norm_url(link) not in seen:
                queue[link] = min(queue.get(link, 99), rank)
    return contacts, pages
