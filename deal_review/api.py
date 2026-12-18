"""Small HTTP boundary. Cloud Run IAM authenticates requests in the deployment."""

import json
import logging
import os
from pathlib import Path
import secrets
import time

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from .review import catalog, review, selector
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
    engine = selector(mode)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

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
        return HTMLResponse(PAGE.replace("<script>", f'<script nonce="{request.state.nonce}">'))

    @app.get("/healthz")
    def health():
        return {"status": "ok", "mode": mode}

    @app.get("/api/catalog")
    def list_deals():
        return {"mode": mode, "deals": catalog()}

    @app.post("/api/review")
    async def screen(request: Request):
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
        from starlette.concurrency import run_in_threadpool

        start = time.monotonic()
        try:
            result = await run_in_threadpool(review, data["deal_id"], data["as_of"], engine, mode)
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
