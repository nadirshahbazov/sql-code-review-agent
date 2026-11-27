"""HTTP input limits, local browser isolation, and request-correlated safe errors."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from html import escape
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .errors import AppError
from .provider import is_loopback

LOGGER = logging.getLogger("uvicorn.error.local_requests")
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
KNOWN_METHODS = SAFE_METHODS | {"POST", "PUT", "PATCH", "DELETE"}
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
    "font-src 'self'; connect-src 'self'; object-src 'none'; form-action 'self'; "
    "base-uri 'none'; frame-ancestors 'none'"
)
HOST_CHARS = re.compile(r"[a-zA-Z0-9.\-:\[\]]{1,260}\Z")
FIELD_CHARS = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]{0,63}\Z")


def _origin(value: str) -> tuple[str, str, int] | None:
    try:
        url = urlsplit(value)
        host = url.hostname
        if (
            url.scheme not in {"http", "https"}
            or not host
            or not HOST_CHARS.fullmatch(url.netloc)
            or url.path
            or url.query
            or url.fragment
            or url.port == 0
        ):
            return None
        return url.scheme, host, url.port or (443 if url.scheme == "https" else 80)
    except ValueError:
        return None


def _bad_length() -> AppError:
    return AppError("INVALID_INPUT", "The request has an invalid body length.")


def _too_large() -> AppError:
    return AppError("INPUT_TOO_LARGE", "The request body exceeds the server's size limit.", 413)


class LocalHTTPGuards:
    def __init__(
        self, app: ASGIApp, *, max_body_bytes: int, allowed_hosts: Sequence[str] = ()
    ) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes
        self.allowed_hosts = {host.lower() for host in allowed_hosts}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        started_at = monotonic()
        status: int | None = None

        async def secure_send(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = CSP
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                headers["Cache-Control"] = "no-store"
                headers["X-Request-ID"] = request_id
            await send(message)

        try:
            headers = Headers(scope=scope)
            self._check_origin(scope, headers)
            limited_receive = await self._bounded_receive(scope, headers, receive)
            await self.app(scope, limited_receive, secure_send)
        except AppError as exc:
            if status is not None:
                raise
            await self._send_error(exc, request_id, scope, receive, secure_send)
        except Exception:
            if status is not None:
                raise
            LOGGER.error("unhandled http request failure request_id=%s", request_id)
            error = AppError("INTERNAL_ERROR", "The server could not complete the request.", 500)
            await self._send_error(error, request_id, scope, receive, secure_send)
        finally:
            if status is not None:
                LOGGER.info(
                    "request_id=%s operation=%s method=%s status=%d elapsed_ms=%d",
                    request_id,
                    getattr(scope.get("route"), "name", "unknown"),
                    scope["method"] if scope["method"] in KNOWN_METHODS else "other",
                    status,
                    (monotonic() - started_at) * 1000,
                )

    def _check_origin(self, scope: Scope, headers: Headers) -> None:
        hosts = headers.getlist("host")
        host = _origin(f"{scope.get('scheme', 'http')}://{hosts[0]}") if len(hosts) == 1 else None
        if not host or (not is_loopback(host[1]) and host[1] not in self.allowed_hosts):
            raise AppError(
                "UNTRUSTED_HOST", "Open the application through a trusted local address.", 403
            )
        origins = headers.getlist("origin")
        if origins and (len(origins) != 1 or _origin(origins[0]) != host):
            raise AppError(
                "ORIGIN_NOT_ALLOWED", "Open the application in its own browser tab.", 403
            )
        site = headers.get("sec-fetch-site")
        protected_path = scope["path"] == "/api" or scope["path"].startswith("/api/")
        if site not in {None, "none", "same-origin"} and (
            scope["method"] not in SAFE_METHODS or protected_path
        ):
            raise AppError(
                "ORIGIN_NOT_ALLOWED", "Open the application in its own browser tab.", 403
            )

    async def _bounded_receive(self, scope: Scope, headers: Headers, receive: Receive) -> Receive:
        lengths = headers.getlist("content-length")
        if lengths:
            if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,16}", lengths[0]):
                raise _bad_length()
            if int(lengths[0]) > self.max_body_bytes:
                raise _too_large()
        if scope["method"] in SAFE_METHODS and not lengths and "transfer-encoding" not in headers:
            return receive

        chunks = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                raise AppError("REQUEST_INCOMPLETE", "The request ended before its body arrived.")
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > self.max_body_bytes:
                raise _too_large()
            if chunk:
                chunks.append(chunk)
            if not message.get("more_body", False):
                break

        if lengths and size != int(lengths[0]):
            raise _bad_length()

        body = b"".join(chunks)
        chunks.clear()

        async def replay() -> Message:
            nonlocal body
            if body is None:
                return await receive()
            message = {"type": "http.request", "body": body, "more_body": False}
            body = None
            return message

        return replay

    @staticmethod
    async def _send_error(
        error: AppError, request_id: str, scope: Scope, receive: Receive, send: Send
    ) -> None:
        response = JSONResponse(error.envelope(request_id), status_code=error.status_code)
        await response(scope, receive, send)


async def _app_error(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(exc.envelope(request.state.request_id), status_code=exc.status_code)


async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    issues = exc.errors()
    if any(issue["type"] == "json_invalid" for issue in issues):
        return await _app_error(
            request, AppError("INVALID_JSON", "Send a well-formed JSON document.")
        )
    details = [
        {
            "field": ".".join(
                str(part)
                if isinstance(part, int) or (isinstance(part, str) and FIELD_CHARS.fullmatch(part))
                else "field"
                for part in issue["loc"][:8]
            )
            if issue["type"] != "extra_forbidden"
            else "unknown field",
            "code": issue["type"],
        }
        for issue in issues[:8]
    ]
    return await _app_error(
        request,
        AppError("INVALID_INPUT", "Check the input fields and value limits.", 422, details=details),
    )


async def _http_error(request: Request, exc: HTTPException) -> JSONResponse:
    errors = {
        400: ("INVALID_INPUT", "The request could not be read."),
        401: ("SESSION_REQUIRED", "Start a new local session and try again."),
        403: ("FORBIDDEN", "The request was refused."),
        404: ("NOT_FOUND", "The requested local resource could not be found."),
        405: ("METHOD_NOT_ALLOWED", "That method is unavailable on this route."),
        413: ("INPUT_TOO_LARGE", "The request body exceeds the server's size limit."),
        415: ("UNSUPPORTED_FILE", "That format is unsupported."),
        429: ("RESOURCE_LIMIT", "The local resource limit was reached. Try again later."),
    }
    code, message = errors.get(
        exc.status_code, ("HTTP_ERROR", "The request could not be completed.")
    )
    result = await _app_error(
        request, AppError(code, message, exc.status_code, retryable=exc.status_code == 429)
    )
    if exc.headers and "Allow" in exc.headers:
        result.headers["allow"] = exc.headers["Allow"]
    return result


def install_http_guards(
    app: FastAPI, *, max_body_bytes: int, allowed_hosts: Sequence[str] = ()
) -> None:
    """Enable loopback-only browser defaults and same-origin OpenAPI documentation."""
    if max_body_bytes <= 0:
        raise ValueError("The web body limit must be positive.")
    app.add_middleware(LocalHTTPGuards, max_body_bytes=max_body_bytes, allowed_hosts=allowed_hosts)
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(HTTPException, _http_error)
    if app.openapi_url and app.docs_url is None:
        _add_openapi_docs(app)


DOCS_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>API documentation</title>
<link rel="stylesheet" href="/docs/style.css">
<script defer src="/docs/view.js"></script>
</head>
<body>
<main>
  <h1 id="title">API documentation</h1>
  <a id="openapi" href="{schema_url}" download>Download OpenAPI JSON</a>
  <p id="status" role="status">Loading the API reference…</p>
  <section id="operations" aria-label="API operations"></section>
</main>
</body>
</html>
"""

DOCS_CSS = """
:root { color-scheme: light; font-family: system-ui, sans-serif; color: #14253a; background: #f6f8fb; }
main { max-width: 66rem; padding: 1.5rem; margin-inline: auto; }
a { color: #194b87; }
details { line-height: 1.6; margin-block: .5rem; border: 1px solid #adb9cb; border-radius: .4rem;
  padding: .5rem .8rem; background: #fff; }
summary { cursor: pointer; font-family: ui-monospace, monospace; overflow-wrap: anywhere; }
pre { padding: .8rem; background: #f0f3f8; white-space: pre-wrap; overflow-wrap: anywhere; }
"""

DOCS_JS = """
"use strict";
const title = document.querySelector("#title");
const schema = document.querySelector("#openapi");
const status = document.querySelector("#status");
const operations = document.querySelector("#operations");
async function load() {
  try {
    const response = await fetch(schema.href);
    if (!response.ok) throw new Error();
    const api = await response.json();
    title.textContent = api.info.title + " API";
    status.textContent = "Version " + api.info.version;
    for (const [path, methods] of Object.entries(api.paths)) {
      for (const [method, operation] of Object.entries(methods)) {
        if (!operation.responses) continue;
        const detail = document.createElement("details");
        const label = document.createElement("summary");
        const spec = document.createElement("pre");
        label.textContent = method.toUpperCase() + " " + path + " · " + (operation.summary || "");
        spec.textContent = JSON.stringify(operation, null, 2);
        detail.append(label, spec);
        operations.append(detail);
      }
    }
  } catch {
    status.textContent = "Could not load the API reference. Try reloading this page.";
  }
}
load();
"""


def _add_openapi_docs(app: FastAPI) -> None:
    assert app.openapi_url is not None

    @app.get("/docs", include_in_schema=False)
    def docs() -> HTMLResponse:
        return HTMLResponse(DOCS_HTML.format(schema_url=escape(app.openapi_url, quote=True)))

    @app.get("/docs/style.css", include_in_schema=False)
    def styles() -> Response:
        return Response(DOCS_CSS, media_type="text/css")

    @app.get("/docs/view.js", include_in_schema=False)
    def script() -> Response:
        return Response(DOCS_JS, media_type="text/javascript")
