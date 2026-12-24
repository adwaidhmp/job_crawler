import time
import uuid
from contextlib import AsyncExitStack, asynccontextmanager

import structlog
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg.errors import UndefinedColumn, UndefinedTable
from sqlalchemy.exc import ProgrammingError

from app.api import auth, jobs, misc, profiles, resume, search
from app.connector import consent
from app.connector.server import mount
from app.core.config import get_settings
from app.core.db import dispose_engine, init_engine
from app.core.logging import configure_logging, log
from app.core.redis import close_redis


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_engine()
    async with AsyncExitStack() as stack:
        if app.state.connector:
            await stack.enter_async_context(app.state.connector.session_manager.run())
        yield
    await close_redis()
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    app = FastAPI(title="JobHunter AI", version="1.0.0", lifespan=lifespan, docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json",
                  description="Finds vacancies across permitted public sources, removes duplicates and ranks them against a search profile.")
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def log_request(request: Request, call_next):
        request_id = uuid.uuid4().hex[:12]
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.exception("request_failed", method=request.method, path=request.url.path)
            response = JSONResponse({"detail": "Something went wrong on the server.", "request_id": request_id}, status_code=500)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path != "/api/health":
            log.info("request", method=request.method, path=request.url.path, status=response.status_code, ms=round((time.perf_counter() - started) * 1000))
        structlog.contextvars.clear_contextvars()
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(_request: Request, exc: RequestValidationError) -> JSONResponse:
        """One message per field. Submitted values are left out, so passwords are never echoed back."""
        errors = [{"field": ".".join(str(p) for p in e["loc"] if p not in ("body", "query", "path")), "message": e["msg"].removeprefix("Value error, ")} for e in exc.errors()]
        return JSONResponse({"detail": errors[0]["message"] if errors else "Invalid request", "errors": errors}, status_code=422)

    @app.exception_handler(ProgrammingError)
    async def old_database(_request: Request, exc: ProgrammingError) -> JSONResponse:
        """New code runs on a database that was not upgraded yet, which happens when only the code is reloaded."""
        if not isinstance(exc.orig, UndefinedTable | UndefinedColumn):
            raise exc
        log.error("database_outdated", hint="run: alembic upgrade head")
        return JSONResponse({"detail": "The app was updated and needs a restart. Stop it with Ctrl+C, then run scripts/dev.sh again."}, status_code=503)

    api = APIRouter(prefix="/api")
    for module in (auth, resume, search, jobs, profiles, misc, consent):
        api.include_router(module.router)
    app.include_router(api)
    app.state.connector = mount(app, settings) if settings.public_url else None
    return app


app = create_app()
