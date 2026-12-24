from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, Db, limit_auth
from app.core.config import get_settings
from app.core.security import COOKIE_NAME, create_token, hash_password, verify_password
from app.models import User, UserProfile
from app.schemas.api import AccountProfile, AuthOut, LoginIn, PasswordIn, PreferencesIn, RegisterIn, UserOut
from app.services.notifications.service import preferences

router = APIRouter(prefix="/auth", tags=["Authentication"])


def user_out(user: User) -> UserOut:
    return UserOut(id=user.id, email=user.email, name=user.name, notification_preferences=preferences(user))


def _signed_in(user: User, response: Response) -> AuthOut:
    settings = get_settings()
    token = create_token(user.id, user.password_hash)
    # HttpOnly keeps the token away from scripts; SameSite=Lax keeps other sites from using it.
    response.set_cookie(COOKIE_NAME, token, max_age=settings.jwt_expire_minutes * 60, httponly=True, samesite="lax", secure=settings.cookie_secure, path="/api")
    return AuthOut(access_token=token, user=user_out(user))


@router.get("/options")
async def options() -> dict[str, bool]:
    """What the sign-in page needs to know before anyone is signed in."""
    return {"registration_open": get_settings().allow_registration}


@router.post("/register", status_code=201, dependencies=[Depends(limit_auth)])
async def register(body: RegisterIn, response: Response, db: Db) -> AuthOut:
    if not get_settings().allow_registration:
        raise HTTPException(403, "Registration is closed on this server.")
    user = User(email=body.email.lower(), name=body.name, password_hash=hash_password(body.password), notification_preferences={})
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "An account with this email already exists.") from exc
    return _signed_in(user, response)


@router.post("/login", dependencies=[Depends(limit_auth)])
async def login(body: LoginIn, response: Response, db: Db) -> AuthOut:
    user = (await db.execute(select(User).where(User.email == body.email.lower()))).scalar_one_or_none()
    if not verify_password(body.password, user.password_hash if user else None) or not user.is_active:
        raise HTTPException(401, "The username or password is incorrect.")
    return _signed_in(user, response)


@router.post("/logout", status_code=204)
async def logout(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/api")


@router.get("/me")
async def me(user: CurrentUser) -> UserOut:
    return user_out(user)


@router.patch("/me/notifications")
async def update_preferences(body: PreferencesIn, user: CurrentUser) -> UserOut:
    user.notification_preferences = preferences(user) | body.model_dump(exclude_none=True)
    return user_out(user)


@router.get("/me/profile")
async def read_profile(user: CurrentUser, db: Db) -> AccountProfile:
    profile = await db.get(UserProfile, user.id)
    return (AccountProfile.model_validate(profile) if profile else AccountProfile()).model_copy(update={"name": user.name})


@router.put("/me/profile")
async def save_profile(body: AccountProfile, user: CurrentUser, db: Db) -> AccountProfile:
    """Replaces the whole profile."""
    user.name = body.name
    values = body.model_dump(exclude={"name"})
    await db.execute(insert(UserProfile).values(user_id=user.id, **values).on_conflict_do_update(index_elements=["user_id"], set_=values | {"updated_at": func.now()}))
    return body


@router.post("/me/password", dependencies=[Depends(limit_auth)])
async def change_password(body: PasswordIn, user: CurrentUser, response: Response) -> AuthOut:
    """Signs out every other browser. This one gets a new session."""
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Your current password is incorrect.")
    user.password_hash = hash_password(body.new_password)
    return _signed_in(user, response)
