from __future__ import annotations

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict

from sql_review_agent.errors import AppError
from sql_review_agent.web import install_http_guards


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str


@pytest.fixture
def client():
    app = FastAPI(docs_url=None, redoc_url=None)
    install_http_guards(app, max_body_bytes=64)

    @app.post("/api/input")
    def receive(payload: Input, request: Request):
        if payload.label == "fail":
            raise AppError("CUSTOM_FAILURE", "Try a smaller input.", 409)
        if payload.label == "crash":
            raise RuntimeError("Sensitive file path or source")
        return {"label": payload.label, "request_id": request.state.request_id}

    with TestClient(app, base_url="http://localhost") as test_client:
        yield test_client


def test_valid_request_and_security_headers(client):
    response = client.post("/api/input", json={"label": "new"})
    assert response.status_code == 200
    assert response.json()["label"] == "new"
    assert response.headers["X-Request-ID"] == response.json()["request_id"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    ("headers", "code"),
    [
        ({"Host": "unrelated.example"}, "UNTRUSTED_HOST"),
        ({"Host": "localhost@external.example"}, "UNTRUSTED_HOST"),
        ({"Origin": "null"}, "ORIGIN_NOT_ALLOWED"),
        ({"Origin": "http://other.example"}, "ORIGIN_NOT_ALLOWED"),
        ({"Origin": "http://localhost:8080"}, "ORIGIN_NOT_ALLOWED"),
        ({"Sec-Fetch-Site": "cross-site"}, "ORIGIN_NOT_ALLOWED"),
        ({"Sec-Fetch-Site": "same-site"}, "ORIGIN_NOT_ALLOWED"),
    ],
)
def test_browser_and_rebinding_protections(client, headers, code):
    response = client.post("/api/input", json={"label": "demo"}, headers=headers)
    assert response.status_code == 403
    assert response.json()["code"] == code


def test_same_origin_with_normalized_default_port(client):
    response = client.post(
        "/api/input",
        json={"label": "demo"},
        headers={"Origin": "http://localhost:80", "Sec-Fetch-Site": "same-origin"},
    )
    assert response.status_code == 200


def test_body_limit_applies_to_declared_and_streamed_bodies(client):
    response = client.post("/api/input", json={"label": "a" * 100})
    assert response.status_code == 413
    assert response.json()["code"] == "INPUT_TOO_LARGE"

    def chunks():
        yield b"a" * 40
        yield b"a" * 40

    response = client.post("/api/input", content=chunks())
    assert response.status_code == 413
    assert response.json()["code"] == "INPUT_TOO_LARGE"


def test_recoverable_error_envelope_keeps_unsafe_input_private(client, caplog):
    malformed = client.post(
        "/api/input", content=b"{", headers={"Content-Type": "application/json"}
    )
    assert malformed.status_code == 400
    assert malformed.json()["code"] == "INVALID_JSON"
    unexpected = client.post("/api/input", json={"label": "ok", "private_data": "raw source"})
    assert unexpected.status_code == 422
    assert unexpected.json()["details"] == [{"field": "unknown field", "code": "extra_forbidden"}]
    assert "raw source" not in unexpected.text
    custom = client.post("/api/input", json={"label": "fail"})
    assert custom.status_code == 409
    assert custom.json() == {
        "code": "CUSTOM_FAILURE",
        "message": "Try a smaller input.",
        "details": [],
        "schema_version": "1.0",
        "request_id": custom.headers["X-Request-ID"],
        "retryable": False,
    }
    internal = client.post("/api/input", json={"label": "crash"})
    assert internal.status_code == 500
    assert internal.json()["code"] == "INTERNAL_ERROR"
    assert "Sensitive file path" not in internal.text
    assert "Sensitive file path" not in caplog.text
    assert internal.headers["X-Request-ID"] in caplog.text
    recovered = client.post("/api/input", json={"label": "recovered"})
    assert recovered.status_code == 200


def test_docs_serve_a_generated_schema_and_only_local_assets(client):
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "https://" not in docs.text
    assert "/docs/view.js" in docs.text
    assert "/docs/style.css" in docs.text
    assert client.get("/docs/view.js").headers["Content-Type"].startswith("text/javascript")
    assert "/api/input" in client.get("/openapi.json").json()["paths"]
