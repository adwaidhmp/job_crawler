"""Create an account from the server, also while registration is closed.

Usage: python -m app.create_user USERNAME_OR_EMAIL [NAME]    (asks for the password, or reads it from a pipe)
"""
import asyncio
import sys
from getpass import getpass

from sqlalchemy.exc import IntegrityError

from app.core.db import dispose_engine, session_scope
from app.core.security import hash_password
from app.models import User


async def create_user(login: str, password: str, name: str = "") -> None:
    async with session_scope() as db:
        db.add(User(email=login.strip().lower(), name=name, password_hash=hash_password(password), notification_preferences={}))


async def _main(login: str, password: str, name: str) -> None:
    try:
        await create_user(login, password, name)
    finally:
        await dispose_engine()


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3) or not sys.argv[1].strip():
        sys.exit(__doc__)
    secret = getpass("Password: ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
    if not secret:
        sys.exit("The password cannot be empty.")
    try:
        asyncio.run(_main(sys.argv[1], secret, sys.argv[2] if len(sys.argv) == 3 else ""))
    except IntegrityError:
        sys.exit(f"“{sys.argv[1]}” already exists.")
    print(f"Created “{sys.argv[1].strip().lower()}”.")
