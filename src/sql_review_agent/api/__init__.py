from __future__ import annotations

import asyncio
import secrets
import time
from collections import OrderedDict
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ..core.examples import example
from ..core.models import (
    MAX_FILES,
    MAX_LINES,
    MAX_METADATA,
    MAX_SOURCE,
    MAX_STATEMENTS,
    VERSION,
    Dialect,
    Review,
)
from ..core.models import (
    Request as ReviewInput,
)
from ..core.service import review
from ..errors import AppError
from ..exporters import json_report, markdown_report, sarif_report
from ..provider import Settings
from ..rules import CATALOGUE
from ..web import install_http_guards

COOKIE = "sql_review_session"
STATIC = Path(__file__).resolve().parents[1] / "static"


@dataclass
class Session:
    time: float
    reviews: dict[str, Review] = field(default_factory=dict)


class Sessions:
    def __init__(self, *, ttl=1800, maximum=48, per_session=4, clock=time.monotonic):
        self.ttl = ttl
        self.maximum = maximum
        self.per_session = per_session
        self.clock = clock
        self.data: OrderedDict[str, Session] = OrderedDict()
        self.lock = Lock()

    def _purge(self, now):
        while self.data and self.data[next(iter(self.data))].time <= now - self.ttl:
            self.data.popitem(last=False)

    def purge(self):
        with self.lock:
            self._purge(self.clock())

    def store(self, session_id, report):
        with self.lock:
            now = self.clock()
            self._purge(now)
            if session_id is None or session_id not in self.data:
                if len(self.data) >= self.maximum:
                    self.data.popitem(last=False)
                session_id = secrets.token_urlsafe(32)
                self.data[session_id] = Session(time=now)
            session = self.data[session_id]
            if len(session.reviews) >= self.per_session:
                session.reviews.pop(next(iter(session.reviews)))
            session.reviews[report.review_id] = report
            session.time = now
            self.data.move_to_end(session_id)
            return session_id

    def get(self, session_id, review_id, *, remove=False):
        with self.lock:
            now = self.clock()
            self._purge(now)
            session = self.data.get(session_id)
            if session is None or review_id not in session.reviews:
                raise AppError(
                    "review_not_found",
                    "This review is unavailable or expired in the current session.",
                    status_code=404,
                )
            session.time = now
            self.data.move_to_end(session_id)
            return session.reviews.pop(review_id) if remove else session.reviews[review_id]


def create_app(*, sessions=None, settings=None, transport=None):
    sessions = sessions if sessions is not None else Sessions()

    async def clean_expired():
        while True:
            await asyncio.sleep(min(sessions.ttl, 60))
            sessions.purge()

    @asynccontextmanager
    async def lifespan(_app):
        task = asyncio.create_task(clean_expired())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            with sessions.lock:
                sessions.data.clear()

    app = FastAPI(
        title="SQL Code Review Agent",
        version=VERSION,
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    install_http_guards(app, max_body_bytes=7_500_000)
    original_validation_handler = app.exception_handlers[RequestValidationError]

    @app.exception_handler(RequestValidationError)
    async def input_error(request, exc):
        configuration_fields = {
            "dialect",
            "schema_version",
            "enabled_rules",
            "mode",
            "fail_on",
            "format",
        }
        issues = exc.errors()
        if any(
            issue["type"] == "json_invalid"
            or (
                issue["type"] == "literal_error"
                and any(field in configuration_fields for field in issue["loc"])
            )
            for issue in issues
        ):
            return await original_validation_handler(request, exc)
        error = AppError(
            "INVALID_INPUT", "Check the required fields, file paths and request shape."
        )
        return JSONResponse(error.envelope(request.state.request_id), status_code=400)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def homepage():
        return FileResponse(STATIC / "index.html")

    @app.get("/health")
    def health():
        return {"status": "ok", "version": VERSION}

    @app.get("/api/capabilities")
    def capabilities():
        provider = settings if settings is not None else Settings.from_env()
        available = provider.provider == "openai_compatible" and provider.live_available
        return {
            "schema_version": "1.0",
            "configured_provider": provider.provider,
            "live_available": available,
            "modes": [
                {"id": "demo", "label": "Offline rules", "available": True},
                {"id": "openai_compatible", "label": "Live AI", "available": available},
            ],
            "dialects": ["postgres", "oracle", "trino"],
            "features": [
                "select",
                "cte",
                "joins",
                "aggregation",
                "union",
                "update",
                "delete",
                "diff",
            ],
            "rules": [
                {"id": id_, "title": title, "default_severity": severity}
                for id_, (title, severity) in CATALOGUE.items()
            ],
            "limits": {
                "source_bytes": MAX_SOURCE,
                "metadata_bytes": MAX_METADATA,
                "files": MAX_FILES,
                "lines": MAX_LINES,
                "statements": MAX_STATEMENTS,
                "session_seconds": sessions.ttl,
            },
        }

    @app.get("/api/examples/{name}")
    def load_example(name: str, dialect: Dialect = "postgres"):
        return example(name, dialect)

    @app.post("/api/reviews", response_model=Review)
    def create_review(payload: ReviewInput, request: Request, response: Response):
        report = review(payload, settings=settings, transport=transport)
        session_id = sessions.store(request.cookies.get(COOKIE), report)
        response.set_cookie(
            COOKIE,
            session_id,
            httponly=True,
            samesite="strict",
            path="/",
            secure=request.url.scheme == "https",
        )
        return report

    @app.get("/api/reviews/{review_id}", response_model=Review)
    def get_review(review_id: str, request: Request):
        return sessions.get(request.cookies.get(COOKIE), review_id)

    @app.delete("/api/reviews/{review_id}", status_code=204)
    def delete_review(review_id: str, request: Request):
        sessions.get(request.cookies.get(COOKIE), review_id, remove=True)
        return Response(status_code=204)

    @app.get("/api/reviews/{review_id}/export")
    def export_review(
        review_id: str, request: Request, format: Literal["json", "markdown", "sarif"]
    ):
        report = sessions.get(request.cookies.get(COOKIE), review_id)
        extension = {"json": "json", "markdown": "md", "sarif": "sarif"}[format]
        headers = {"Content-Disposition": f'attachment; filename="sql-review.{extension}"'}
        if format == "markdown":
            return Response(markdown_report(report), media_type="text/markdown", headers=headers)
        if format == "sarif":
            return JSONResponse(sarif_report(report), headers=headers)
        return Response(json_report(report), media_type="application/json", headers=headers)

    return app


app = create_app()
