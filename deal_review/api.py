"""HTTP boundary with independent app identity and deal-level entitlement checks."""

from contextlib import asynccontextmanager
import json
import logging
import os
from pathlib import Path
import secrets
import time

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from .access import AccessStore, EntitlementUnavailable
from .auth import IDENTITY_HEADER, authenticator_from_env
from .review import review_deal, selector
from .vertex import VertexError

logger = logging.getLogger("uvicorn.error")
PAGE = Path(__file__).with_name("index.html").read_text()
MAX_BODY = 1024


def unique_pairs(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("repeated property")
    return obj


def create_app() -> FastAPI:
    mode = os.getenv("APP_MODE", "offline")
    if os.getenv("K_SERVICE") and mode != "vertex":
        raise RuntimeError("Cloud Run requires explicit vertex mode")
    auth_mode, auth = authenticator_from_env(mode)
    database = os.environ.get("DEAL_ENTITLEMENT_DB")
    if database is not None and (mode != "offline" or auth_mode != "synthetic" or os.getenv("K_SERVICE")):
        raise RuntimeError("Shared SQLite prototype is local synthetic only")
    engine = selector(mode)
    store = AccessStore(database)

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            store.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.access_store = store

    async def authenticated(request: Request) -> str | None:
        values = request.headers.getlist(IDENTITY_HEADER)
        if len(values) != 1:
            return None
        scheme, sep, token = values[0].partition(" ")
        if (scheme.lower() != "bearer" or not sep or not token or len(token) > 8192
                or not token.isascii() or any(c.isspace() for c in token) or "," in token):
            return None
        return await run_in_threadpool(auth.authenticate, token)

    def unauthorized():
        return JSONResponse({"error": "Application identity required"}, 401)

    def store_unavailable():
        logger.warning("entitlement_store_unavailable")
        return JSONResponse({"error": "Entitlement store unavailable"}, 503)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        nonce = secrets.token_urlsafe(18)
        request.state.nonce = nonce
        response = await call_next(request)
        response.headers.update({
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (
                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; "
                "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
            ),
        })
        return response

    @app.get("/")
    def page(request: Request):
        html = PAGE.replace("<!-- AUTH_MODE -->", "synthetic" if auth_mode == "synthetic" else "google")
        return HTMLResponse(html.replace("<script>", f'<script nonce="{request.state.nonce}">'))

    @app.get("/healthz")
    def health():
        return {"status": "ok", "mode": mode}

    @app.get("/api/catalog")
    async def list_deals(request: Request):
        principal = await authenticated(request)
        if principal is None:
            return unauthorized()
        try:
            return {"mode": mode, "deals": await run_in_threadpool(store.catalog, principal)}
        except EntitlementUnavailable:
            return store_unavailable()

    @app.post("/api/review")
    async def screen(request: Request):
        principal = await authenticated(request)
        if principal is None:
            return unauthorized()
        if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
            return JSONResponse({"error": "JSON required"}, 415)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY:
                return JSONResponse({"error": "Request too large"}, 413)
            body.extend(chunk)
        try:
            data = json.loads(body.decode("utf-8"), object_pairs_hook=unique_pairs)
            if (not isinstance(data, dict) or set(data) != {"deal_id", "as_of"}
                    or not all(isinstance(v, str) and v.isascii() for v in data.values())):
                raise ValueError
        except (ValueError, RecursionError):
            return JSONResponse({"error": "Expected deal_id and as_of only"}, 400)

        # Keep blocking ADC and Vertex I/O out of the ASGI event loop.

        start = time.monotonic()
        try:
            # The DB membership check happens before resolving any financial data,
            # signed clauses or model packets. The lookup is re-run per request.
            item = await run_in_threadpool(store.load, principal, data["deal_id"])
            result = await run_in_threadpool(
                review_deal, item.deal_id, item.record, data["as_of"], engine, mode
            )
        except EntitlementUnavailable:
            return store_unavailable()
        except LookupError:
            return JSONResponse({"error": "Unknown deal or date"}, 404)
        except VertexError:
            logger.warning("evidence_selection_failed mode=%s", mode)
            return JSONResponse({"error": "Could not verify evidence"}, 502)
        logger.info(json.dumps({
            "event": "review_complete", "mode": mode, "request_id": result["request_id"],
            "decision": result["decision"], "elapsed_ms": round((time.monotonic() - start) * 1000),
        }))
        return result

    return app
