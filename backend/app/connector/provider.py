"""OAuth 2.1 server for the MCP connector: who may connect, and which tokens are valid.

The MCP SDK implements the endpoints (/authorize, /token, /register, /revoke) and checks PKCE. This class stores the data behind them.
Requests waiting for approval and authorization codes live in Redis for minutes; clients, grants and token hashes live in PostgreSQL.
"""
import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime, timedelta

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import InvalidRedirectUriError, OAuthClientInformationFull
from mcp.shared.auth import OAuthToken as TokenResponse
from pydantic import AnyUrl, BaseModel
from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.config import Settings, get_settings
from app.core.db import session_scope
from app.core.logging import log
from app.core.ratelimit import enforce
from app.core.redis import get_redis
from app.models import OAuthClient, OAuthGrant, OAuthToken, User

SCOPE = "jobhunter"
MCP_PATH = "/mcp"
CONSENT_PATH = "/api/oauth/consent"
REQUEST_SECONDS = 600
CODE_SECONDS = 300
ACCESS_LIFETIME = timedelta(hours=1)
REFRESH_LIFETIME = timedelta(days=60)
# A client that lost the answer to a refresh may repeat it. Later reuse means that the token was copied.
REFRESH_RETRY = timedelta(seconds=60)
UNUSED_CLIENT_LIFETIME = timedelta(days=90)
REGISTRATIONS_PER_HOUR = 100
LOOPBACK = ("localhost", "127.0.0.1", "[::1]")


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _client_secret(client_id: str) -> str:
    """Derived from JWT_SECRET, so client secrets need not be stored."""
    return hmac.new(get_settings().jwt_secret.get_secret_value().encode(), f"oauth-client:{client_id}".encode(), hashlib.sha256).hexdigest()


def _without_port(url: AnyUrl) -> tuple:
    return url.scheme, url.host, url.path, url.query


class Client(OAuthClientInformationFull):
    def validate_redirect_uri(self, redirect_uri: AnyUrl | None) -> AnyUrl:
        """Desktop apps such as Claude Code listen on a different local port each time, so that port is ignored (RFC 8252, 7.3)."""
        try:
            return super().validate_redirect_uri(redirect_uri)
        except InvalidRedirectUriError:
            if redirect_uri and redirect_uri.host in LOOPBACK and any(_without_port(redirect_uri) == _without_port(u) for u in self.redirect_uris or []):
                return redirect_uri
            raise


class PendingRequest(BaseModel):
    """What an app asked for, while the user decides."""
    client_id: str
    client_name: str
    params: AuthorizationParams


class Provider(OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]):
    def __init__(self, settings: Settings):
        self.base_url = settings.public_url
        self.resource = f"{settings.public_url}{MCP_PATH}"
        self.redirect_hosts = settings.oauth_redirect_hosts

    # --- Clients ---

    def _redirect_allowed(self, uri: AnyUrl) -> bool:
        if uri.username or uri.password or uri.fragment or len(str(uri)) > 1000:
            return False
        if uri.scheme == "http":
            return uri.host in LOOPBACK
        return uri.scheme == "https" and uri.port == 443 and uri.host in self.redirect_hosts

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        await enforce("oauth-register", REGISTRATIONS_PER_HOUR, 3600)  # anyone can call this
        uris = client_info.redirect_uris or []
        # Anyone can register a client named “Claude”. Limiting where codes can be sent keeps an imitation from receiving one.
        if len(uris) > 10 or not all(self._redirect_allowed(u) for u in uris):
            raise RegistrationError("invalid_redirect_uri", "This server does not allow that redirect address. The owner can add its host to OAUTH_REDIRECT_HOSTS.")
        client_info.scope = SCOPE
        if client_info.client_secret:
            client_info.client_secret = _client_secret(client_info.client_id)
        info = client_info.model_dump(mode="json", include={"redirect_uris", "token_endpoint_auth_method"})
        info["grant_types"] = ["authorization_code", "refresh_token"]
        async with session_scope() as db:
            await db.execute(delete(OAuthClient).where(OAuthClient.created_at < datetime.now(UTC) - UNUSED_CLIENT_LIFETIME, ~exists().where(OAuthGrant.client_id == OAuthClient.id)))
            db.add(OAuthClient(id=client_info.client_id, name=(client_info.client_name or "Unnamed app").strip()[:100], info=info))

    async def get_client(self, client_id: str) -> Client | None:
        async with session_scope() as db:
            row = await db.get(OAuthClient, client_id)
        if row is None:
            return None
        public = row.info["token_endpoint_auth_method"] == "none"
        return Client(client_id=row.id, client_name=row.name, scope=SCOPE, client_secret=None if public else _client_secret(row.id), **row.info)

    # --- Approval ---

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if params.resource and params.resource.rstrip("/") != self.resource:
            raise AuthorizeError("invalid_target", f"This server only gives access to {self.resource}")
        key = secrets.token_urlsafe(32)
        pending = PendingRequest(client_id=client.client_id, client_name=client.client_name or "", params=params)
        await get_redis().set(f"oauth:request:{key}", pending.model_dump_json(), ex=REQUEST_SECONDS)
        return f"{self.base_url}{CONSENT_PATH}?request={key}"

    @staticmethod
    async def pending(key: str) -> PendingRequest | None:
        data = await get_redis().get(f"oauth:request:{key}")
        return PendingRequest.model_validate_json(data) if data else None

    async def decide(self, key: str, user_id: int, allow: bool) -> str | None:
        """Record the user's decision. Returns where to send the browser, or None if the request expired or was already answered."""
        data = await get_redis().getdel(f"oauth:request:{key}")
        if not data:
            return None
        request = PendingRequest.model_validate_json(data)
        params = request.params
        if not allow:
            return construct_redirect_uri(str(params.redirect_uri), error="access_denied", error_description="The user did not allow access.", state=params.state)
        code = secrets.token_urlsafe(32)
        stored = AuthorizationCode(
            code="", scopes=[SCOPE], expires_at=time.time() + CODE_SECONDS, client_id=request.client_id, code_challenge=params.code_challenge, redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly, resource=self.resource, subject=str(user_id))
        await get_redis().set(f"oauth:code:{_digest(code)}", stored.model_dump_json(), ex=CODE_SECONDS)
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    # --- Tokens ---

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str) -> AuthorizationCode | None:
        data = await get_redis().get(f"oauth:code:{_digest(authorization_code)}")
        return AuthorizationCode.model_validate_json(data).model_copy(update={"code": authorization_code}) if data else None

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode) -> TokenResponse:
        if not await get_redis().delete(f"oauth:code:{_digest(authorization_code.code)}"):  # a code works once, also when two requests race
            raise TokenError("invalid_grant", "authorization code does not exist")
        now = datetime.now(UTC)
        async with session_scope() as db:
            await db.execute(delete(OAuthToken).where(OAuthToken.expires_at < now))
            await db.execute(delete(OAuthGrant).where(~exists().where(OAuthToken.grant_id == OAuthGrant.id)))
            grant = OAuthGrant(user_id=int(authorization_code.subject), client_id=client.client_id, resource=authorization_code.resource)
            db.add(grant)
            await db.flush()
            log.info("connector_authorized", user_id=grant.user_id, client=client.client_name)
            return await self._issue(db, grant.id)

    @staticmethod
    async def _issue(db: AsyncSession, grant_id: int) -> TokenResponse:
        access, refresh, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), datetime.now(UTC)
        db.add_all([OAuthToken(token_hash=_digest(access), grant_id=grant_id, kind="access", expires_at=now + ACCESS_LIFETIME),
                    OAuthToken(token_hash=_digest(refresh), grant_id=grant_id, kind="refresh", expires_at=now + REFRESH_LIFETIME)])
        await db.execute(update(OAuthGrant).where(OAuthGrant.id == grant_id).values(last_used_at=now))
        return TokenResponse(access_token=access, refresh_token=refresh, expires_in=int(ACCESS_LIFETIME.total_seconds()), scope=SCOPE)

    async def _find(self, db: AsyncSession, token: str, kind: str) -> OAuthToken | None:
        """A token that has not expired and whose user may still sign in."""
        return (await db.execute(select(OAuthToken).join(OAuthGrant).join(User, User.id == OAuthGrant.user_id).where(
            OAuthToken.token_hash == _digest(token), OAuthToken.kind == kind, OAuthToken.expires_at > datetime.now(UTC), User.is_active,
        ).options(joinedload(OAuthToken.grant)))).scalar_one_or_none()

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        async with session_scope() as db:
            row = await self._find(db, refresh_token, "refresh")
            if row is None or row.grant.client_id != client.client_id:
                return None
            if row.used_at and row.used_at < datetime.now(UTC) - REFRESH_RETRY:
                log.warning("connector_refresh_token_reused", user_id=row.grant.user_id, client=client.client_name)
                await db.execute(delete(OAuthGrant).where(OAuthGrant.id == row.grant_id))
                return None
            return RefreshToken(token=refresh_token, client_id=client.client_id, scopes=[SCOPE], expires_at=int(row.expires_at.timestamp()),
                                resource=row.grant.resource, subject=str(row.grant.user_id))

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]) -> TokenResponse:
        async with session_scope() as db:
            grant_id = (await db.execute(update(OAuthToken).where(OAuthToken.token_hash == _digest(refresh_token.token)).values(
                used_at=func.coalesce(OAuthToken.used_at, datetime.now(UTC))).returning(OAuthToken.grant_id))).scalar_one_or_none()
            if grant_id is None:  # disconnected a moment ago
                raise TokenError("invalid_grant", "refresh token does not exist")
            return await self._issue(db, grant_id)

    async def load_access_token(self, token: str) -> AccessToken | None:
        async with session_scope() as db:
            row = await self._find(db, token, "access")
        if row is None:
            return None
        return AccessToken(token=token, client_id=row.grant.client_id, scopes=[SCOPE], expires_at=int(row.expires_at.timestamp()),
                           resource=row.grant.resource, subject=str(row.grant.user_id))

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        async with session_scope() as db:
            await db.execute(delete(OAuthGrant).where(OAuthGrant.id.in_(select(OAuthToken.grant_id).where(OAuthToken.token_hash == _digest(token.token)))))
