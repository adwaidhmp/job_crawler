from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings

_engine: AsyncEngine | None = None
_factory: async_sessionmaker[AsyncSession] | None = None


def init_engine(*, null_pool: bool = False) -> AsyncEngine:
    """Create the engine. Workers run each task in its own event loop, so they use NullPool."""
    global _engine, _factory
    kwargs = {"poolclass": NullPool} if null_pool else {"pool_size": 10, "max_overflow": 10, "pool_pre_ping": True}
    _engine = create_async_engine(get_settings().database_url, **kwargs)
    _factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


async def dispose_engine() -> None:
    global _engine, _factory
    if _engine is not None:
        await _engine.dispose()
    _engine = _factory = None


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Transaction scope: commit on success, roll back on any error."""
    if _factory is None:
        init_engine()
    async with _factory() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise


async def get_db() -> AsyncIterator[AsyncSession]:
    async with session_scope() as session:
        yield session
