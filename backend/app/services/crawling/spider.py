"""Scrapy spider for company career pages. Runs as its own process because Twisted's reactor cannot be restarted.

Reads {"seeds": [...], ...options} from stdin and writes one JSON object per line to stdout.
"""
import json
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import scrapy
from scrapy.crawler import CrawlerProcess
from scrapy.exceptions import IgnoreRequest
from scrapy.resolver import CachingThreadedResolver

from app.services.crawling.safety import UnsafeUrlError, is_public_ip, validate_url
from app.sources.web_pages import JOB_LINK, SKIP_LINK, job_postings


class SafeResolver(CachingThreadedResolver):
    """Rejects names that resolve to private addresses, at the moment Scrapy connects."""

    def getHostByName(self, name, timeout=()):
        return super().getHostByName(name, timeout).addCallback(self._check, name)

    @staticmethod
    def _check(address, name):
        if not is_public_ip(address):
            raise UnsafeUrlError(f"{name} resolves to a private or reserved address")
        return address


class SafeUrlMiddleware:
    def process_request(self, request):  # also sees redirects
        try:
            validate_url(request.url)
        except UnsafeUrlError as exc:
            raise IgnoreRequest(str(exc)) from exc


class CareerSpider(scrapy.Spider):
    name = "careers"

    def __init__(self, seeds, **kwargs):
        super().__init__(**kwargs)
        self.start_urls = seeds
        # Links below a listing page (/acme → /acme/1234) are followed even when their path does not mention jobs.
        self.below = [(urlsplit(u).hostname, urlsplit(u).path.rstrip("/") + "/") for u in seeds if urlsplit(u).path.strip("/")]
        self.hosts = {(urlsplit(u).hostname or "").removeprefix("www.") for u in seeds}

    async def start(self):
        for url in self.start_urls:
            yield scrapy.Request(url, callback=self.parse, errback=self.failed, meta={"seed": True})

    def same_site(self, url: str) -> bool:
        return (urlsplit(url).hostname or "").removeprefix("www.") in self.hosts

    def is_job_link(self, url: str) -> bool:
        parts = urlsplit(url)
        below = any(parts.hostname == host and parts.path.startswith(path) for host, path in self.below)
        return self.same_site(url) and (below or bool(JOB_LINK.search(parts.path))) and not SKIP_LINK.search(parts.path)

    def parse(self, response):
        if not isinstance(response, scrapy.http.TextResponse) or not self.same_site(response.url):
            return
        postings = job_postings(response.text)
        for posting in postings:
            emit({"posting": posting, "page_url": response.url})
        if postings and not response.meta.get("seed"):
            return  # a job page; its links lead back to the listing
        for link in response.css("a::attr(href)").getall():
            url = response.urljoin(link)
            if url.startswith("http") and self.is_job_link(url):
                yield response.follow(url, callback=self.parse)

    def failed(self, failure):
        host = urlsplit(failure.request.url).hostname
        reason = failure.getErrorMessage() if failure.check(IgnoreRequest, UnsafeUrlError) else failure.type.__name__
        emit({"warning": f"{host}: could not be crawled ({reason or 'request ignored'})"})


def emit(item: dict) -> None:
    sys.stdout.write(json.dumps(item, default=str) + "\n")
    sys.stdout.flush()


def main() -> None:
    options = json.load(sys.stdin)
    process = CrawlerProcess({
        "USER_AGENT": options["user_agent"], "ROBOTSTXT_OBEY": True, "COOKIES_ENABLED": False, "TELNETCONSOLE_ENABLED": False,
        "TWISTED_DNS_RESOLVER": "app.services.crawling.spider.SafeResolver", "DNS_RESOLVER": "app.services.crawling.spider.SafeResolver",
        "DOWNLOADER_MIDDLEWARES": {
            "app.services.crawling.spider.SafeUrlMiddleware": 50,
            "scrapy.downloadermiddlewares.httpproxy.HttpProxyMiddleware": None,
        },
        "AUTOTHROTTLE_ENABLED": True, "AUTOTHROTTLE_START_DELAY": 1, "DOWNLOAD_DELAY": 1, "CONCURRENT_REQUESTS_PER_DOMAIN": 2,
        "CONCURRENT_REQUESTS": options["concurrency"], "DOWNLOAD_TIMEOUT": options["timeout"], "RETRY_TIMES": options["retries"],
        "DOWNLOAD_MAXSIZE": 10 * 1024 * 1024, "DEPTH_LIMIT": 2, "CLOSESPIDER_PAGECOUNT": options["max_pages"],
        "CLOSESPIDER_TIMEOUT": options["max_seconds"], "LOG_LEVEL": "ERROR",
        # Pages fetched in the last six hours are not requested again.
        "HTTPCACHE_ENABLED": True, "HTTPCACHE_EXPIRATION_SECS": 6 * 3600, "HTTPCACHE_GZIP": True,
        "HTTPCACHE_DIR": str(Path(tempfile.gettempdir()) / "jobhunter-httpcache"), "HTTPCACHE_IGNORE_HTTP_CODES": [401, 403, 404, 408, 429, 500, 502, 503, 504],
    })
    process.crawl(CareerSpider, seeds=options["seeds"])
    process.start()


if __name__ == "__main__":
    main()
