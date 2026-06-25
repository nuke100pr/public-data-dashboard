"""FastAPI application factory."""
from __future__ import annotations

import logging
import time
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pdd_core.config import get_settings
from sqlalchemy import text

from .db import get_engine
from .ratelimit import limiter, policies
from .routers import admin, analytics, auth, catalog, dashboards, experiments, exports, prices
from .security import decode_access_token

log = logging.getLogger("pdd.api")
API_PREFIX = "/api/v1"


def problem(status: int, title: str, detail: object = None, instance: str | None = None, **extra) -> JSONResponse:
    body = {"type": "about:blank", "title": title, "status": status, "detail": detail, "instance": instance, **extra}
    return JSONResponse(body, status_code=status, media_type="application/problem+json",
                        headers=extra.pop("headers", None) if "headers" in extra else None)


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="Public Data Dashboard API", version="1.0.0",
                  description="Government-reported agricultural commodity prices in Indian markets. "
                              "Every data response carries a `meta` block with source, licence, dataset version "
                              "and freshness. Prices are ₹ per quintal; missing values are null, never 0.",
                  openapi_url=f"{API_PREFIX}/openapi.json", docs_url=f"{API_PREFIX}/docs", redoc_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origin_list, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type"], expose_headers=["X-Request-ID", "Retry-After"])

    @app.middleware("http")
    async def frame(request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        start = time.perf_counter()
        # Rate limit: per user when a valid bearer token is present, else per client IP.
        auth_h = request.headers.get("Authorization", "")
        payload = decode_access_token(auth_h[7:]) if auth_h.lower().startswith("bearer ") else None
        if request.url.path.startswith(API_PREFIX) and not request.url.path.endswith(("/docs", "/openapi.json")):
            policy = ("admin" if payload and payload.get("role") == "admin" else
                      "registered" if payload else "anonymous")
            key = f"u:{payload['sub']}" if payload else f"ip:{request.client.host if request.client else '-'}"
            allowed, remaining, retry = limiter.hit(key, policies.get(policy)[0])
            if not allowed:
                resp = JSONResponse({"type": "about:blank", "title": "Too Many Requests", "status": 429,
                                     "detail": "rate limit exceeded"}, status_code=429,
                                    media_type="application/problem+json",
                                    headers={"Retry-After": str(int(retry) + 1), "X-Request-ID": rid})
                return resp
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-Frame-Options"] = "DENY"
        if s.cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        log.info("%s %s %s %.1fms rid=%s", request.method, request.url.path, response.status_code,
                 (time.perf_counter() - start) * 1000, rid)
        return response

    @app.exception_handler(HTTPException)
    async def http_exc(request: Request, exc: HTTPException):
        return problem(exc.status_code, {400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found",
                                         409: "Conflict", 422: "Unprocessable Entity", 429: "Too Many Requests"}
                       .get(exc.status_code, "Error"), exc.detail, str(request.url.path))

    @app.exception_handler(RequestValidationError)
    async def validation_exc(request: Request, exc: RequestValidationError):
        errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return problem(422, "Unprocessable Entity", "request validation failed", str(request.url.path), errors=errors)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error on %s", request.url.path)
        return problem(500, "Internal Server Error", "unexpected error; it has been logged", str(request.url.path))

    for r in (catalog.router, prices.router, auth.router, dashboards.router, exports.router, analytics.router,
              admin.router, experiments.router):
        app.include_router(r, prefix=API_PREFIX)

    @app.get(f"{API_PREFIX}/health", tags=["health"])
    def health():
        with get_engine().connect() as c:
            c.execute(text("SELECT 1"))
        return {"status": "ok", "version": s.code_version}

    return app


app = create_app()
