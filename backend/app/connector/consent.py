"""The pages a user sees while connecting an app, and the list of connected apps.

The pages are plain HTML from the API, under /api so that they share the web app's session cookie. They use no scripts.
"""
from html import escape
from typing import Annotated, Literal

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.api import auth
from app.api.deps import CurrentUser, Db, limit_auth, session_user
from app.connector.provider import CONSENT_PATH, LOOPBACK, MCP_PATH, PendingRequest, Provider
from app.core.config import get_settings
from app.core.security import COOKIE_NAME
from app.models import OAuthGrant, User
from app.schemas.api import ConnectionOut, ConnectorOut, LoginIn

router = APIRouter(prefix="/oauth")
RequestKey = Annotated[str, Query(alias="request", max_length=100)]
HEADERS = {
    "Cache-Control": "no-store", "Referrer-Policy": "same-origin", "X-Frame-Options": "DENY",
    # No form-action: browsers apply it to the redirect after a form too, which would block the way back to the app.
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
}
STYLE = """
:root{color-scheme:light dark;--bg:oklch(.985 .002 170);--surface:#fff;--line:oklch(.915 .005 170);--strong:oklch(.66 .012 170);--ink:oklch(.23 .015 180);--ink2:oklch(.44 .015 180);
--accent:oklch(.45 .085 172);--on:oklch(.99 .005 170);--bad:oklch(.51 .17 27)}
@media(prefers-color-scheme:dark){:root{--bg:oklch(.175 .008 180);--surface:oklch(.21 .009 180);--line:oklch(.3 .011 180);--strong:oklch(.52 .014 180);--ink:oklch(.95 .005 170);
--ink2:oklch(.78 .01 175);--accent:oklch(.76 .105 170);--on:oklch(.19 .03 175);--bad:oklch(.76 .125 25)}}
*{box-sizing:border-box}body{margin:0;min-height:100dvh;display:grid;place-items:center;padding:1.5rem 1rem;background:var(--bg);color:var(--ink);font:1rem/1.5 system-ui,sans-serif}
main{width:100%;max-width:26rem;padding:1.5rem;background:var(--surface);border:1px solid var(--line);border-radius:.75rem}
.brand{margin:0 0 1rem;font-weight:600;color:var(--accent)}h1{margin:0 0 .5rem;font-size:1.25rem;line-height:1.3;overflow-wrap:anywhere}p{margin:.5rem 0;color:var(--ink2)}
ul{margin:.75rem 0;padding-left:1.2rem}li{margin:.3rem 0}label{display:block;margin-top:1rem;font-size:.875rem;font-weight:500}
input{width:100%;margin-top:.25rem;padding:.6rem .75rem;font:inherit;color:inherit;background:var(--surface);border:1px solid var(--strong);border-radius:.5rem}
button{min-height:2.75rem;padding:.5rem 1rem;font:inherit;font-weight:500;color:inherit;background:none;border:1px solid var(--strong);border-radius:.5rem;cursor:pointer}
button.main{color:var(--on);background:var(--accent);border-color:var(--accent)}button.link{min-height:0;padding:0;border:0;color:var(--accent);text-decoration:underline}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}.row{display:flex;gap:.75rem;margin-top:1.25rem}.row button{flex:1}.wide{width:100%;margin-top:1.25rem}
.error{color:var(--bad)}.small{font-size:.875rem}strong{color:var(--ink);overflow-wrap:anywhere}"""


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
                        f"<title>{escape(title)} – JobHunter AI</title><style>{STYLE}</style></head>"
                        f'<body><main><p class="brand">JobHunter AI</p><h1>{escape(title)}</h1>{body}</main></body></html>', status, HEADERS)


def _expired() -> HTMLResponse:
    return _page("This request has expired", "<p>Go back to the app you were connecting and start again.</p>", 410)


def _login_page(key: str, pending: PendingRequest, error: str = "", login: str = "", status: int = 200) -> HTMLResponse:
    problem = f'<p class="error" role="alert">{escape(error)}</p>' if error else ""
    return _page("Sign in to continue", f"""<p><strong>{escape(pending.client_name)}</strong> wants to connect to your account.</p>{problem}
<form method="post" action="/api/oauth/login?request={escape(key)}">
<label>Email or username<input name="email" value="{escape(login)}" autocomplete="username" autocapitalize="none" maxlength="320" required autofocus></label>
<label>Password<input name="password" type="password" autocomplete="current-password" maxlength="128" required></label>
<button class="main wide">Sign in</button></form>""", status)


def _consent_page(key: str, pending: PendingRequest, user: User) -> HTMLResponse:
    host = pending.params.redirect_uri.host or ""
    destination = "an app on this computer" if host in LOOPBACK else host
    return _page(f"Allow {pending.client_name} to use your account?", f"""<p>Signed in as <strong>{escape(user.email)}</strong>.</p>
<p>It will be able to:</p><ul><li>See your searches, job matches, applications, notes and notifications</li><li>Start searches and crawl careers pages</li>
<li>Add, change and delete saved searches, tracked applications and settings</li></ul>
<p>It never sees your password, and JobHunter AI never applies for a job.</p>
<p>You will return to <strong>{escape(destination)}</strong>. Allow this only if you started it yourself.</p>
<form method="post" action="/api/oauth/decision?request={escape(key)}" class="row"><button name="decision" value="deny">Cancel</button><button class="main" name="decision" value="allow">Allow</button></form>
<form method="post" action="/api/oauth/switch?request={escape(key)}"><p class="small">Not you? <button class="link">Use another account</button></p></form>""")


def _back(key: str) -> RedirectResponse:
    return RedirectResponse(f"{CONSENT_PATH}?request={key}", 303, HEADERS)


async def _browser_user(request: Request, db: Db) -> User | None:
    try:
        return await session_user(request, db)
    except HTTPException:
        return None


@router.get("/consent", include_in_schema=False)
async def consent(key: RequestKey, request: Request, db: Db) -> HTMLResponse:
    pending = await Provider.pending(key)
    if pending is None:
        return _expired()
    user = await _browser_user(request, db)
    return _consent_page(key, pending, user) if user else _login_page(key, pending)


@router.post("/login", include_in_schema=False, response_model=None)
async def login(key: RequestKey, body: Annotated[LoginIn, Form()], request: Request, db: Db) -> HTMLResponse | RedirectResponse:
    pending = await Provider.pending(key)
    if pending is None:
        return _expired()
    response = _back(key)
    try:
        await limit_auth(request)
        await auth.login(body, response, db)
    except HTTPException as exc:
        return _login_page(key, pending, exc.detail, body.email, exc.status_code)
    return response


@router.post("/switch", include_in_schema=False)
async def switch_account(key: RequestKey) -> RedirectResponse:
    response = _back(key)
    response.delete_cookie(COOKIE_NAME, path="/api")
    return response


@router.post("/decision", include_in_schema=False, response_model=None)
async def decision(key: RequestKey, decision: Annotated[Literal["allow", "deny"], Form()], request: Request, db: Db) -> HTMLResponse | RedirectResponse:
    # The session cookie is SameSite=Lax, so another site cannot submit this form on the user's behalf.
    user = await _browser_user(request, db)
    if user is None:
        return _back(key)
    target = await Provider(get_settings()).decide(key, user.id, decision == "allow")
    return RedirectResponse(target, 303, HEADERS) if target else _expired()


@router.get("/connections", tags=["Connected apps"])
async def connections(user: CurrentUser, db: Db) -> ConnectorOut:
    """The address to add in Claude, and the apps that can use this account."""
    grants = (await db.execute(select(OAuthGrant).where(OAuthGrant.user_id == user.id).options(joinedload(OAuthGrant.client)).order_by(OAuthGrant.last_used_at.desc()))).scalars()
    base = get_settings().public_url
    return ConnectorOut(url=f"{base}{MCP_PATH}" if base else None, connections=[
        ConnectionOut(id=g.id, name=g.client.name, created_at=g.created_at, last_used_at=g.last_used_at) for g in grants])


@router.delete("/connections/{connection_id}", status_code=204, tags=["Connected apps"])
async def disconnect(connection_id: int, user: CurrentUser, db: Db) -> None:
    """Sign an app out. Its tokens stop working at once."""
    grant = await db.get(OAuthGrant, connection_id)
    if grant is None or grant.user_id != user.id:
        raise HTTPException(404, "This app is not connected.")
    await db.delete(grant)
