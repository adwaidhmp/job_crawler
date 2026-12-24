"""Finds published e-mail addresses and phone numbers in a page or a job posting. Addresses are never guessed.

HR and recruiting contacts are marked. Other addresses are kept only when they are the company's general ones (info@, contact@): the address
of an employee who has nothing to do with hiring is left out.
"""
import json
import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

import phonenumbers
from bs4 import BeautifulSoup

from app.sources.career_page import site_of
from app.utils.text import html_to_text

EMAIL = re.compile(r"(?<![\w.+/-])[a-z0-9][a-z0-9._%+-]{0,63}@(?:[a-z0-9-]+\.)+[a-z]{2,24}(?![\w-])", re.I)
_AT = re.compile(r"\s*[\[({<]\s*(?:at|@)\s*[\])}>]\s*", re.I)  # jobs [at] acme (dot) com
_DOT = re.compile(r"\s*[\[({<]\s*(?:dot|\.)\s*[\])}>]\s*", re.I)
_HR_NAME = re.compile(r"(^|[._-])(hr(d|team|desk|dept|admin|support|india|info|ops|head|manager|executive)?|human\.?resources?|careers?\w*|jobs?|recruit\w*|talent\w*|hiring|people(ops|team)?|"
                      r"resumes?|cvs?|vacanc\w*|join(us)?|joinourteam|work(withus)?|apply|applications?|internships?|placements?)([._-]|\d|$)", re.I)
_GENERAL_NAME = re.compile(r"^(info\w*|contact\w*|hello|hi|hey|office|enquir\w*|inquir\w*|admin|mail|email|team|connect|reach\w*|support|sales|help\w*|business|general|reception|lets-?talk|ops|operations)([._-]|\d|$)", re.I)
_IGNORED_NAME = re.compile(r"^(no-?reply|do-?not-?reply|donotreply|privacy|dpo|gdpr|legal|abuse|security|unsubscribe|webmaster|postmaster|hostmaster|dmca|copyright|\w*accommodat\w*|marketing|partner\w*|finance|accessib\w*|press|"
                           r"media|pr|investor\w*|ir|billing|invoices?|accounts?|complian\w*|grievance\w*|nodal\w*|your\W?(name|email)?|name|email|user(name)?|example|john(\.?doe)?|jane(\.?doe)?|"
                           r"firstname\w*|test|someone|you|me|xyz|abc)([._+-].*)?$", re.I)
_IGNORED_SITE = re.compile(r"(^|\.)(example\.(com|org|net)|domain\.com|email\.com|yourcompany\.com|company\.com|sentry\.io|sentry-next\.wixpress\.com|wixpress\.com|godaddy\.com|"
                           r"greenhouse\.io|lever\.co|ashbyhq\.com)$|\.(png|jpe?g|gif|svg|webp|css|js|ico|woff2?)$", re.I)
FREE_MAIL = {"gmail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com", "rediffmail.com", "live.com", "icloud.com", "protonmail.com", "proton.me", "zohomail.in", "zohomail.com"}
_HR_WORDS = re.compile(r"\bhr\b|human resources?|recruit|careers?\b|hiring|talent|r[eé]sum[eé]|\bcv\b|\bapply\b|\bjobs?\b|vacanc|interview|\bopenings?\b", re.I)
_PHONE_WORDS = re.compile(r"phone|\btel\b|mobile|\bmob\b|\bcall\b|whats ?app|contact|\bph\b|\bhr\b|☎|📞", re.I)
_FAX = re.compile(r"fax\W*$", re.I)
_HIRING_PAGE = re.compile(r"career|job|recruit|hiring|join|vacanc|opening|/hr\b", re.I)
_CONTACT_PAGE = re.compile(r"contact|reach|impressum|imprint|about|office|location", re.I)
_REGIONS = {"India": "IN", "United States": "US", "United Kingdom": "GB", "Germany": "DE", "Canada": "CA", "Australia": "AU", "Singapore": "SG", "United Arab Emirates": "AE",
            "France": "FR", "Netherlands": "NL", "Ireland": "IE", "Spain": "ES", "Poland": "PL"}
_NOT_COUNTRIES = {"IO", "AI", "CO", "ME", "TV", "LY", "GG", "TO", "SH", "SO", "FM", "CC", "WS", "VC", "AC"}  # country domains that anyone uses


@dataclass(frozen=True)
class Contact:
    kind: str  # email | phone
    value: str
    hr: bool
    page: str | None = None  # where it is published; None: in the job posting


def region_of(url: str | None, countries: list[str] = ()) -> str | None:
    """The country whose local phone numbers can be read, or None when only international numbers are safe to read."""
    code = (urlsplit(url or "").hostname or "").rpartition(".")[2].upper().replace("UK", "GB")
    if len(code) == 2 and code in phonenumbers.SUPPORTED_REGIONS and code not in _NOT_COUNTRIES:
        return code
    return _REGIONS.get(countries[0]) if len(countries) == 1 else None


def _email(value: str, context: str, *, hiring: bool, site: str | None, page: str | None) -> Contact | None:
    value = value.strip(" .,;:").lower()
    if not EMAIL.fullmatch(value):
        return None
    name, _, domain = value.partition("@")
    if _IGNORED_NAME.match(name) or _IGNORED_SITE.search(domain) or not site_of(f"https://{domain}") or re.fullmatch(r"[0-9a-f]{16,}", name):
        return None
    about_hiring = bool(_HR_WORDS.search(context.lower().replace(value, " ")))
    hr = bool(_HR_NAME.search(name)) or (about_hiring and not _GENERAL_NAME.match(name)) or (hiring and about_hiring)
    if site and site_of(f"https://{domain}") != site and not hr and domain not in FREE_MAIL:
        return None  # a partner or supplier
    if not hr and not _GENERAL_NAME.match(name) and not (site and name == site.split(".")[0]):
        return None  # an employee outside HR
    return Contact("email", value, hr, page)


def _phone(number: phonenumbers.PhoneNumber, context: str, page: str | None) -> Contact:
    return Contact("phone", phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.INTERNATIONAL), bool(_HR_WORDS.search(context)), page)


def _around(text: str, start: int, end: int) -> str:
    """The same line, and the one above it when that is short enough to be a label."""
    *above, line = text[max(0, start - 160):start].split("\n")
    label = next((part.strip() for part in reversed(above) if part.strip()), "")
    return f"{label if len(label) <= 40 else ''} {line[-120:]} {text[end:end + 60].split(chr(10))[0]}"


def from_text(text: str, *, region: str | None = None, site: str | None = None, page: str | None = None, hiring: bool = True, phones: bool = True) -> list[Contact]:
    text = _DOT.sub(".", _AT.sub("@", text))
    found = [_email(m.group(0), _around(text, *m.span()), hiring=hiring, site=site, page=page) for m in EMAIL.finditer(text)]
    if phones:
        for match in phonenumbers.PhoneNumberMatcher(text, region):
            before = text[max(0, match.start - 40):match.start]
            context = _around(text, match.start, match.end)
            if not _FAX.search(before.rstrip(" :.-") + " ") and (match.raw_string.startswith("+") or _PHONE_WORDS.search(context)):
                found.append(_phone(match.number, context, page))
    return merge(c for c in found if c)


def from_page(html: str, url: str, region: str | None = None) -> list[Contact]:
    soup = BeautifulSoup(html, "lxml")
    site, path = site_of(url), urlsplit(url).path
    hiring = bool(_HIRING_PAGE.search(path)) or bool(_HIRING_PAGE.search((urlsplit(url).hostname or "").split(".")[0]))
    found: list[Contact | None] = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            found += _structured(json.loads(script.string or "", strict=False), site, url, region)
        except (ValueError, RecursionError):
            continue
    for tag in soup.select("[data-cfemail]"):  # shown to visitors as a normal address
        tag.string = _decode(tag["data-cfemail"]) or tag.get_text()
    for a in soup.find_all("a", href=True):
        scheme, _, target = a["href"].strip().partition(":")
        context = " ".join([a.get_text(" "), a.parent.get_text(" ")[:200] if a.parent else ""])
        if scheme.lower() == "mailto":
            for address in unquote(target.partition("?")[0]).split(","):
                found.append(_email(address, context, hiring=hiring, site=site, page=url))
        elif scheme.lower() == "tel" and "fax" not in context.lower():
            if number := _parse(unquote(target), region):
                found.append(_phone(number, context, url))
    for tag in soup(["title", "script", "style"]):
        tag.decompose()
    if soup.head:
        soup.head.name = "div"  # in untidy pages, visible text can end up in the head
    for tag in soup.find_all(["a", "span", "footer", "td", "th", "dt", "dd", "label", "button", "address"]):
        tag.insert(0, " ")  # <span>Email</span><a>info@… must not be read as “Emailinfo@…”
        tag.append(" ")
    # Outside contact and careers pages, digits in running text are too often something else.
    readable = hiring or bool(_CONTACT_PAGE.search(path))
    return merge([c for c in found if c] + from_text(html_to_text(str(soup)), region=region, site=site, page=url, hiring=hiring, phones=readable))


def _structured(node, site: str, url: str, region: str | None) -> list[Contact | None]:
    if isinstance(node, list):
        return [c for child in node for c in _structured(child, site, url, region)]
    if not isinstance(node, dict):
        return []
    label = f"{node.get('contactType') or ''} {node.get('name') or ''}" if "ContactPoint" in str(node.get("@type")) else ""
    found = [c for child in node.values() if isinstance(child, dict | list) for c in _structured(child, site, url, region)]
    if isinstance(node.get("email"), str):
        found.append(_email(node["email"].removeprefix("mailto:"), label, hiring=False, site=site, page=url))
    if isinstance(node.get("telephone"), str) and (number := _parse(node["telephone"], region)):
        found.append(_phone(number, label, url))
    return found


def _parse(value: str, region: str | None) -> phonenumbers.PhoneNumber | None:
    try:
        number = phonenumbers.parse(value, region)
    except phonenumbers.NumberParseException:
        return None
    return number if phonenumbers.is_valid_number(number) else None


def _decode(value: str) -> str | None:
    try:
        data = bytes.fromhex(value)
        return bytes(b ^ data[0] for b in data[1:]).decode()
    except (ValueError, IndexError):
        return None


def merge(contacts, limit: int = 4) -> list[Contact]:
    """Without duplicates, HR first and e-mail before phone, at most `limit` of each sort."""
    best: dict[str, Contact] = {}
    for c in contacts:
        if c.value not in best or (c.hr and not best[c.value].hr):
            best[c.value] = c
    counts: dict[tuple, int] = {}
    kept = []
    for c in sorted(best.values(), key=lambda c: (not c.hr, c.kind != "email")):
        counts[c.hr, c.kind] = counts.get((c.hr, c.kind), 0) + 1
        if counts[c.hr, c.kind] <= limit:
            kept.append(c)
    return kept
