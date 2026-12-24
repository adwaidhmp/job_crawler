from datetime import UTC, datetime, timedelta
from hashlib import sha256

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError

from app.core.config import get_settings

COOKIE_NAME = "jobhunter_session"
_hasher = PasswordHasher()
# Verified when the account does not exist, so response time does not reveal which emails are registered.
_DUMMY_HASH = _hasher.hash("no-such-user")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (Argon2Error, InvalidHashError):
        return False


def password_mark(password_hash: str) -> str:
    """Goes into every session token, so that changing the password ends the sessions made with the old one."""
    return sha256(password_hash.encode()).hexdigest()[:16]


def create_token(user_id: int, password_hash: str) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "pwd": password_mark(password_hash), "iat": now, "exp": now + timedelta(minutes=settings.jwt_expire_minutes)}
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm="HS256")


def decode_token(token: str) -> tuple[int, str | None] | None:
    """The user id and the password mark. Tokens from before the mark existed have none; they run out by themselves."""
    try:
        payload = jwt.decode(
            token, get_settings().jwt_secret.get_secret_value(), algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
        return int(payload["sub"]), payload.get("pwd")
    except (jwt.PyJWTError, ValueError):
        return None
