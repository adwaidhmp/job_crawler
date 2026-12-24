"""SSRF protection. Every outgoing crawler connection resolves and checks the address it really connects to."""
import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

import httpcore
import httpx
from httpcore._backends.auto import AutoBackend

ALLOWED_PORTS = {80, 443}
_NAT64 = ipaddress.ip_network("64:ff9b::/96")

# Sites whose terms forbid automated collection. Never fetched, even when a search API returns them.
PROHIBITED_DOMAINS = (
    "linkedin.com", "indeed.com", "indeed.co.in", "naukri.com", "glassdoor.com", "glassdoor.co.in",
    "monster.com", "foundit.in", "ziprecruiter.com",
)


class UnsafeUrlError(ValueError):
    pass


def is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = ip.ipv4_mapped or ip.sixtofour
        if ip in _NAT64:
            embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if embedded is not None:
            return is_public_ip(str(embedded))
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def is_prohibited_domain(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in PROHIBITED_DOMAINS)


def validate_url(url: str) -> str:
    """Static checks that need no DNS lookup. The address itself is checked when connecting."""
    try:
        parts = urlsplit(url)
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise UnsafeUrlError("Malformed URL") from exc
    if parts.scheme not in ("http", "https"):
        raise UnsafeUrlError("Only http and https URLs are allowed")
    if parts.username or parts.password:
        raise UnsafeUrlError("URLs must not contain credentials")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".home.arpa")):
        raise UnsafeUrlError("Internal hosts are not allowed")
    if port not in ALLOWED_PORTS:
        raise UnsafeUrlError("Only ports 80 and 443 are allowed")
    literal = host.strip("[]")
    if (":" in literal or literal.replace(".", "").isdigit()) and not is_public_ip(literal):
        raise UnsafeUrlError("Private and reserved addresses are not allowed")
    if is_prohibited_domain(url):
        raise UnsafeUrlError("This site does not permit automated access")
    return url


async def resolve_public(host: str, port: int) -> list[str]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise httpcore.ConnectError(f"Cannot resolve {host}") from exc
    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if not addresses or not all(is_public_ip(a) for a in addresses):
        raise UnsafeUrlError(f"{host} resolves to a private or reserved address")
    return addresses


class SafeBackend(httpcore.AsyncNetworkBackend):
    """Connects to the exact address that was checked, so DNS rebinding cannot swap it afterwards."""

    def __init__(self) -> None:
        self._inner = AutoBackend()

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):  # noqa: ASYNC109
        if port not in ALLOWED_PORTS:
            raise UnsafeUrlError("Only ports 80 and 443 are allowed")
        error: Exception | None = None
        for address in await resolve_public(host, port):
            try:
                return await self._inner.connect_tcp(address, port, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                error = exc
        raise error or httpcore.ConnectError(f"Cannot connect to {host}")

    async def connect_unix_socket(self, *args, **kwargs):
        raise UnsafeUrlError("Unix sockets are not allowed")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class SafeTransport(httpx.AsyncHTTPTransport):
    def __init__(self, max_connections: int = 20) -> None:
        super().__init__(trust_env=False)
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(), max_connections=max_connections,
            max_keepalive_connections=10, keepalive_expiry=15, network_backend=SafeBackend(),
        )
