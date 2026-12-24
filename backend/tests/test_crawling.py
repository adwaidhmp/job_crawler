import asyncio
import json
import sys
import time

import httpcore
import httpx
import pytest
import respx

from app.services.crawling import safety
from app.services.crawling.fetcher import Fetcher, FetchError
from app.services.crawling.safety import SafeBackend, UnsafeUrlError, is_public_ip, validate_url

REAL_RESOLVE = safety.resolve_public


@pytest.mark.parametrize("url", [
    "http://localhost/", "http://127.0.0.1/", "http://10.0.0.8/", "http://192.168.1.1/", "http://169.254.169.254/latest/meta-data", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
    "http://2130706433/", "http://0.0.0.0/", "http://metadata.google.internal/", "ftp://example.com/", "file:///etc/passwd", "https://user:pw@example.com/", "https://example.com:6379/",
    "https://www.linkedin.com/jobs", "https://in.indeed.com/viewjob", "https://www.naukri.com/x", "http://", "https://localhost./"])
def test_unsafe_urls_are_rejected(url):
    with pytest.raises(UnsafeUrlError):
        validate_url(url)


def test_public_addresses():
    assert validate_url("https://example.com/jobs?id=1")
    assert is_public_ip("93.184.216.34") and is_public_ip("2606:2800:220:1::1")
    for private in ("100.64.0.1", "224.0.0.1", "fd00::1", "fe80::1%eth0", "64:ff9b::7f00:1", "2002:7f00:1::", "nonsense"):
        assert not is_public_ip(private), private


async def test_connection_is_refused_when_dns_points_inside(monkeypatch):
    monkeypatch.setattr(safety, "resolve_public", REAL_RESOLVE)

    async def resolve_to(*addresses):
        async def getaddrinfo(host, port, **_):
            return [(2, 1, 6, "", (a, port)) for a in addresses]
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", getaddrinfo)

    for addresses in (["127.0.0.1"], ["93.184.216.34", "10.0.0.1"]):
        await resolve_to(*addresses)
        with pytest.raises(UnsafeUrlError):
            await SafeBackend().connect_tcp("innocent.example", 443)
    with pytest.raises(UnsafeUrlError):
        await SafeBackend().connect_tcp("innocent.example", 6379)


async def test_connects_to_the_checked_address(monkeypatch):
    async def resolve(host, port):
        return ["93.184.216.34"]

    monkeypatch.setattr(safety, "resolve_public", resolve)
    backend, used = SafeBackend(), []

    async def connect(host, *_):
        used.append(host)
        raise httpcore.ConnectError("stop here")

    monkeypatch.setattr(backend._inner, "connect_tcp", connect)
    with pytest.raises(httpcore.ConnectError):
        await backend.connect_tcp("innocent.example", 443)
    assert used == ["93.184.216.34"]


@respx.mock
async def test_redirect_into_the_network_is_blocked(infra, settings):
    respx.get("https://example.com/a").respond(302, headers={"Location": "http://169.254.169.254/latest"})
    inside = respx.get("http://169.254.169.254/latest").respond(text="secret")
    fetcher = Fetcher(settings)
    with pytest.raises(FetchError, match="safety rules"):
        await fetcher.get("https://example.com/a", min_interval=0)
    assert not inside.called
    await fetcher.aclose()


@respx.mock
async def test_retries_revalidation_and_size_limit(infra, settings, monkeypatch):
    async def no_wait(_):
        pass

    from app.services.crawling import fetcher as module
    monkeypatch.setattr(module.asyncio, "sleep", no_wait)
    settings = settings.model_copy(update={"crawl_max_retries": 2, "crawl_max_response_mb": 1})
    async with httpx.AsyncClient() as client:
        fetcher = Fetcher(settings, client)
        flaky = respx.get("https://example.com/flaky").mock(side_effect=[httpx.Response(503), httpx.ConnectTimeout("slow"), httpx.Response(200, text="ok")])
        assert (await fetcher.get("https://example.com/flaky", min_interval=0)).text == "ok" and flaky.call_count == 3
        down = respx.get("https://example.com/down").respond(500)
        with pytest.raises(FetchError, match="HTTP 500"):
            await fetcher.get("https://example.com/down?key=secret", min_interval=0)
        assert down.call_count == 3
        etag = respx.get("https://example.com/etag").mock(side_effect=[httpx.Response(200, text="v1", headers={"ETag": '"1"'}), httpx.Response(304)])
        await fetcher.get("https://example.com/etag", cache_ttl=1, min_interval=0)
        real = time.time()
        monkeypatch.setattr(module.time, "time", lambda: real + 5)
        again = await fetcher.get("https://example.com/etag", cache_ttl=1, min_interval=0)
        assert again.text == "v1" and again.from_cache and etag.calls[1].request.headers["If-None-Match"] == '"1"'
        respx.get("https://example.com/big").respond(content=b"x" * (1024 * 1024 + 1))
        with pytest.raises(FetchError, match="more than 1 MB"):
            await fetcher.get("https://example.com/big", min_interval=0)


@respx.mock
async def test_host_rate_limit_is_shared(infra, settings):
    respx.get(url__startswith="https://slow.example/").respond(text="ok")
    async with httpx.AsyncClient() as one, httpx.AsyncClient() as two:
        a, b = Fetcher(settings, one), Fetcher(settings, two)
        started = time.monotonic()
        await asyncio.gather(*(f.get(f"https://slow.example/{i}", min_interval=0.2) for i, f in enumerate((a, b, a, b))))
        assert time.monotonic() - started >= 0.55


@respx.mock
async def test_unreachable_robots_means_no_crawling(infra, settings):
    respx.get("https://down.example/robots.txt").respond(503)
    async with httpx.AsyncClient() as client:
        assert not await Fetcher(settings, client).robots_allowed("https://down.example/jobs")


async def test_spider_refuses_private_addresses():
    """Runs the real Scrapy process against a private address. No request leaves the machine."""
    options = {"seeds": ["http://127.0.0.1/careers"], "user_agent": "test", "concurrency": 1, "retries": 0, "timeout": 5, "max_pages": 1, "max_seconds": 10}
    process = await asyncio.create_subprocess_exec(sys.executable, "-m", "app.services.crawling.spider", stdin=-1, stdout=-1, stderr=-1)
    out, _ = await asyncio.wait_for(process.communicate(json.dumps(options).encode()), 30)
    items = [json.loads(line) for line in out.splitlines()]
    assert len(items) == 1 and "Private" in items[0]["warning"]
