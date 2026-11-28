from importlib.metadata import version

import httpx
import pytest
from fastapi.testclient import TestClient

from sql_review_agent.api import Sessions, create_app
from sql_review_agent.provider import Settings


def client(app=None):
    return TestClient(app or create_app(), base_url="http://localhost")


def input_(content="SELECT x FROM t WHERE x = NULL;", **changes):
    return {
        "input_kind": "sql",
        "dialect": "postgres",
        "files": [{"path": "fixture.sql", "content": content}],
        "mode": "demo",
        **changes,
    }


def test_session_enforces_isolation_all_exports_and_actual_delete():
    with client() as first:
        capabilities = first.get("/api/capabilities").json()
        assert capabilities["dialects"] == ["postgres", "oracle", "trino"]
        assert capabilities["modes"][0]["label"] == "Offline rules"
        assert first.get("/health").json() == {
            "status": "ok",
            "version": version("sql-code-review-agent"),
        }
        created = first.post("/api/reviews", json=input_())
        assert created.status_code == 200
        assert "HttpOnly" in created.headers["set-cookie"]
        assert "SameSite=strict" in created.headers["set-cookie"]
        report = created.json()
        assert report["gate"] == "fail"
        (finding,) = report["findings"]
        assert finding["evidence"][0]["text"] == "x = NULL"
        url = "/api/reviews/" + report["review_id"]
        assert first.get(url).json() == report
        assert first.get(url + "/export?format=json").json() == report
        assert "NULL001" in first.get(url + "/export?format=markdown").text
        assert first.get(url + "/export?format=sarif").json()["version"] == "2.1.0"
        other = TestClient(first.app, base_url="http://localhost")
        assert other.get(url).status_code == 404
        assert other.get(url + "/export?format=json").status_code == 404
        rejected = first.delete(url, headers={"Origin": "https://foreign.invalid"})
        assert rejected.status_code == 403
        assert first.delete(url, headers={"Origin": "http://localhost"}).status_code == 204
        assert first.get(url).status_code == 404


def test_fixed_idle_expiry_and_per_session_count():
    clock = [10.0]
    sessions = Sessions(ttl=2, per_session=1, clock=lambda: clock[0])
    with client(create_app(sessions=sessions)) as api:
        old = api.post("/api/reviews", json=input_("SELECT 1")).json()
        new = api.post("/api/reviews", json=input_("SELECT 2")).json()
        assert api.get("/api/reviews/" + old["review_id"]).status_code == 404
        clock[0] = 13.0
        assert api.get("/api/reviews/" + new["review_id"]).status_code == 404
        assert not sessions.data


def test_bad_input_size_and_recovery():
    with client() as api:
        bad = api.post(
            "/api/reviews", json=input_(files=[{"path": "../escape.sql", "content": "SELECT 1"}])
        )
        assert bad.status_code == 400
        assert bad.json()["request_id"]
        assert ".." not in bad.text
        assert api.post("/api/reviews", json=input_(dialect="unsupported")).status_code == 422
        assert api.post("/api/reviews", json=input_("x" * (1_048_576 + 1))).status_code == 413
        assert (
            api.post(
                "/api/reviews", content="{", headers={"Content-Type": "application/json"}
            ).status_code
            == 400
        )
        assert api.get("/health", headers={"Host": "foreign.invalid"}).status_code == 403
        valid = api.post("/api/reviews", json=input_("SELECT 1"))
        assert valid.status_code == 200
        assert valid.json()["gate"] == "pass"


def test_partial_diff_exposes_changed_ranges_and_cannot_pass():
    diff = "--- a/x.sql\n+++ b/x.sql\n@@ -2 +2 @@\n-WHERE x=0\n+WHERE x=NULL\n"
    with client() as api:
        response = api.post(
            "/api/reviews",
            json={
                "input_kind": "diff",
                "dialect": "trino",
                "unified_diff": diff,
            },
        )
        assert response.status_code == 200
        report = response.json()
        assert report["gate"] == "incomplete"
        assert report["coverage"] == "partial"
        assert report["source_manifest"][1]["changed_ranges"] == [{"start_line": 2, "end_line": 2}]
        assert "FULL_CONTEXT_MISSING" in {item["code"] for item in report["diagnostics"]}
        (finding,) = report["findings"]
        assert (finding["rule_id"], finding["source_side"], finding["diff_classification"]) == (
            "NULL001",
            "head",
            "indeterminate",
        )
        assert finding["evidence"][0]["text"] == "x=NULL"


def test_partial_diff_keeps_distinct_evidence_on_both_changed_sides():
    patch = (
        "--- a/inventory.sql\n+++ b/inventory.sql\n@@ -4 +4 @@\n"
        "-WHERE previous_count = NULL\n+WHERE current_count = NULL\n"
    )
    with client() as api:
        result = api.post(
            "/api/reviews",
            json={
                "input_kind": "diff",
                "dialect": "postgres",
                "unified_diff": patch,
            },
        )
    assert result.status_code == 200
    report = result.json()
    assert report["gate"] == "incomplete"
    assert {
        (finding["source_side"], finding["diff_classification"], finding["evidence"][0]["text"])
        for finding in report["findings"]
    } == {
        ("base", "indeterminate", "previous_count = NULL"),
        ("head", "indeterminate", "current_count = NULL"),
    }


def test_failed_live_request_stays_failed_and_keeps_key_private():
    settings = Settings(
        provider="openai_compatible",
        base_url="https://provider.invalid/v1",
        model="mock-sql-model",
        api_key="synthetic-test-credential",
    )

    def auth_error(request):
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer synthetic-test-credential"
        return httpx.Response(401, json={"message": "synthetic-test-credential"})

    with client(create_app(settings=settings, transport=httpx.MockTransport(auth_error))) as api:
        failed = api.post("/api/reviews", json=input_("SELECT 1", mode="openai_compatible"))
        assert failed.status_code == 502
        assert failed.json()["request_id"]
        assert "synthetic-test-credential" not in failed.text
        assert "set-cookie" not in failed.headers
        assert api.post("/api/reviews", json=input_("SELECT 1")).json()[
            "provider_verification"
        ] == {
            "state": "offline",
            "model": None,
            "calls": 0,
        }


def test_diff_rejects_contradictory_snapshots_and_giant_numeric_headers():
    with client() as api:
        common = {"input_kind": "diff", "dialect": "postgres"}
        malformed = "--- a/a.sql\n+++ b/a.sql\n@@ -" + ("9" * 4500) + " +1 @@\n"
        result = api.post("/api/reviews", json=common | {"unified_diff": malformed})
        assert result.status_code == 400
        diff = "--- a/a.sql\n+++ b/a.sql\n@@ -1 +1 @@\n-SELECT 1\n+SELECT 2\n"
        result = api.post(
            "/api/reviews",
            json=common
            | {
                "unified_diff": diff,
                "base_files": [{"path": "a.sql", "content": "SELECT 1"}],
                "head_files": [{"path": "a.sql", "content": "SELECT 3"}],
            },
        )
        assert result.status_code == 400


def test_complete_diff_keeps_unchanged_relocated_statements_out_of_the_gate():
    before = "SELECT x FROM t WHERE x = NULL;\n"
    after = "SELECT 1;\n" + before
    diff = "--- a/a.sql\n+++ b/a.sql\n@@ -1 +1,2 @@\n+SELECT 1;\n " + before
    with client() as api:
        result = api.post(
            "/api/reviews",
            json={
                "input_kind": "diff",
                "dialect": "postgres",
                "unified_diff": diff,
                "base_files": [{"path": "a.sql", "content": before}],
                "head_files": [{"path": "a.sql", "content": after}],
            },
        ).json()
    assert result["coverage"] == "full"
    assert result["gate"] == "pass"
    (finding,) = result["findings"]
    assert finding["diff_classification"] == "pre_existing"
    assert finding["statement_index"] == 2
    assert finding["span"]["start_line"] == 2


def test_conflicting_dialect_folded_metadata_is_invalid():
    metadata = {
        "tables": {
            "Orders": {"columns": {"value": {"nullable": True}}},
            "orders": {"columns": {"value": {"nullable": False}}},
        }
    }
    with client() as api:
        result = api.post(
            "/api/reviews", json=input_("SELECT value FROM orders", metadata=metadata)
        )
    assert result.status_code == 400
    assert result.json()["code"] == "metadata_identifier"


def test_complete_diff_keeps_the_supplied_changed_lines_for_identical_text():
    query = "SELECT x FROM inventory WHERE x = NULL;\n"
    patch = "--- a/reports/source.sql\n+++ b/reports/source.sql\n@@ -1 +0,0 @@\n-" + query
    with client() as api:
        result = api.post(
            "/api/reviews",
            json={
                "input_kind": "diff",
                "dialect": "postgres",
                "unified_diff": patch,
                "base_files": [{"path": "source.sql", "content": query * 2}],
                "head_files": [{"path": "source.sql", "content": query}],
            },
        )
    assert result.status_code == 200
    report = result.json()
    assert report["coverage"] == "full"
    assert report["gate"] == "pass"
    base, head = report["source_manifest"]
    assert base["path"] == head["path"] == "reports/source.sql"
    assert base["changed_ranges"] == [{"start_line": 1, "end_line": 1}]
    assert head["changed_ranges"] == []
    assert {
        (finding["source_side"], finding["diff_classification"], finding["span"]["start_line"])
        for finding in report["findings"]
    } == {("base", "resolved", 1), ("head", "pre_existing", 1)}


@pytest.mark.parametrize(
    "hunks",
    [
        "@@ -1 +1 @@\n-SELECT 1;\n+SELECT 2;\n@@ -1 +1 @@\n-SELECT 1;\n+SELECT 3;\n",
        "@@ -1 +1 @@\n SELECT 1;\n",
        "@@ -1,0 +1,0 @@\n",
    ],
)
def test_partial_diff_rejects_hunks_without_consistent_change_regions(hunks):
    with client() as api:
        result = api.post(
            "/api/reviews",
            json={
                "input_kind": "diff",
                "dialect": "postgres",
                "unified_diff": "--- a/example.sql\n+++ b/example.sql\n" + hunks,
            },
        )
    assert result.status_code == 400
    assert result.json()["code"] == "invalid_diff"
