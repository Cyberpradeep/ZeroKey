"""
FastAPI application setup with lifecycle management, structured logging,
restricted CORS, and optional bearer token authentication.
"""

import hmac
import time
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from config.settings import settings
from config.logger import get_logger
from providers import get_provider
from server.routes import router

logger = get_logger("server.app")
provider = get_provider(settings.PROVIDER)


class AuthMiddleware(BaseHTTPMiddleware):
    """Enforces optional bearer token authentication on /api/* and /v1/* routes."""
    async def dispatch(self, request: Request, call_next):
        api_key = settings.ZEROKEY_API_KEY
        path = request.url.path
        if api_key and request.method != "OPTIONS" and (path.startswith("/api/") or path.startswith("/v1/")):
            auth_header = request.headers.get("Authorization", "")
            expected = f"Bearer {api_key}"
            if not hmac.compare_digest(auth_header, expected):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Invalid or missing bearer API key."},
                )
        return await call_next(request)


class LoggingMiddleware(BaseHTTPMiddleware):
    """Logs all incoming HTTP requests and response metrics using structlog."""
    async def dispatch(self, request: Request, call_next):
        start_time = time.time()
        client_host = request.client.host if request.client else "unknown"

        response = await call_next(request)
        duration_ms = round((time.time() - start_time) * 1000, 2)

        logger.info(
            "HTTP request completed",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            client_ip=client_host,
            latency_ms=duration_ms
        )
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting up ZeroKey Web-to-API Engine...")
    try:
        await provider.initialize()
    except Exception as e:
        logger.warning("Startup browser initialization deferred", error=str(e))
        logger.info("Browser will initialize automatically on the first request.")
    yield
    logger.info("Shutting down ZeroKey Web-to-API Engine...")
    await provider.close()


def create_app() -> FastAPI:
    app = FastAPI(
        title="ZeroKey: Free ChatGPT-to-OpenAI API Bridge",
        description="Local, private API bridge supporting Think Mode, Web Search, Deep Research, and Attachments",
        version="2.0.0",
        lifespan=lifespan
    )

    # Optional bearer authentication middleware
    app.add_middleware(AuthMiddleware)

    # Restricted localhost-only CORS by default (configurable via CORS_ORIGINS)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )

    # Structured request logger middleware
    app.add_middleware(LoggingMiddleware)

    app.include_router(router)
    return app


app = create_app()
