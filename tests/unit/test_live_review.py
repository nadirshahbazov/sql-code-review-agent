from __future__ import annotations

import json

import httpx
import pytest

from sql_review_agent.core.models import DiffRequest, SQLRequest
from sql_review_agent.core.service import review
from sql_review_agent.errors import AppError
from sql_review_agent.provider import Settings

SETTINGS = Settings("openai_compatible", "http://127.0.0.1:7999/v1", "controlled-model")
SQL = "SELECT x FROM a WHERE x = NULL;\n"
PATCH = "--- a/inspect.sql\n+++ b/inspect.sql\n@@ -1 +1 @@\n-SELECT x FROM a WHERE x = NULL;\n+SELECT x FROM a WHERE x IS NULL;\n"


def request():
    return SQLRequest(
        dialect="postgres",
        mode="openai_compatible",
        files=[{"path": "inspect.sql", "content": SQL}],
        metadata={
            "tables": {
                "a": {"columns": {"x": {"type": "integer", "nullable": True}}},
                "unrelated": {"columns": {"placeholder": {"type": "text"}}},
            },
        },
    )


def suggestion(**kwargs):
    return {
        "file": "inspect.sql",
        "statement_index": 1,
        "span": {"start_line": 1, "start_column": 23, "end_line": 1, "end_column": 31},
        "quote": "x = NULL",
        "title": "Verify null intent",
        "explanation": "Consider a test with a null and a non-null x.",
        "suggested_tests": ["Evaluate expected behavior for the report with null x."],
        **kwargs,
    }


def completion(*suggestions):
    content = json.dumps({"suggestions": suggestions})
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def test_live_review_matches_exact_context_and_keeps_patch_unapplied():
    def handler(http_request):
        payload = json.loads(http_request.content)
        source = json.loads(payload["messages"][2]["content"])
        assert source["selected_sql"][0]["file"] == "inspect.sql"
        assert source["selected_sql"][0]["sql"].strip() == SQL.strip().rstrip(";")
        assert "tables.a.columns.x.nullable" in source["metadata_assertions"]
        assert "unrelated" not in json.dumps(source["metadata_assertions"])
        return completion(
            suggestion(metadata_references=["tables.a.columns.x.nullable"], patch=PATCH),
            suggestion(rule_id="NULL001"),
        )

    report = review(request(), settings=SETTINGS, transport=httpx.MockTransport(handler))
    assert report.provider_verification.state == "completed"
    assert report.provider_verification.model == "controlled-model"
    assert report.provider_verification.calls == 1
    assert report.mode == "openai_compatible"
    assert report.gate == "fail"
    (deterministic,) = [item for item in report.findings if item.origin == "deterministic"]
    (advisory,) = [item for item in report.findings if item.origin == "llm"]
    assert deterministic.rule_id == "NULL001"
    assert advisory.status == "risk"
    assert advisory.severity == "info"
    assert advisory.patch == PATCH
    assert advisory.patch_validation.applies and advisory.patch_validation.syntax_valid
    assert not advisory.patch_validation.semantics_verified
    assert report.source_manifest[0].content == SQL


def test_retries_and_repairs_share_the_three_call_sql_review_budget():
    responses = iter(
        [
            httpx.Response(429),
            completion(suggestion(file="fabricated.sql")),
            completion(suggestion()),
        ]
    )
    requests = []

    def handler(request):
        requests.append(request)
        return next(responses)

    report = review(request(), settings=SETTINGS, transport=httpx.MockTransport(handler))
    assert report.provider_verification.calls == len(requests) == 3
    assert report.provider_verification.state == "completed"
    repair = json.loads(requests[-1].content)["messages"][-1]["content"]
    assert "exact visible spans" in repair
    assert "fabricated.sql" not in repair


@pytest.mark.parametrize(
    "fields", [{"file": "wrong.sql"}, {"metadata_references": ["tables.unknown"]}]
)
def test_fabricated_source_or_metadata_is_rejected_after_the_bounded_repair(fields):
    calls = []

    def handler(request):
        calls.append(request)
        return completion(suggestion(**fields))

    with pytest.raises(AppError) as failure:
        review(request(), settings=SETTINGS, transport=httpx.MockTransport(handler))
    assert failure.value.code == "INVALID_PROVIDER_OUTPUT"
    assert failure.value.status_code == 502
    assert len(calls) == 3


def test_live_advisories_cannot_block_a_valid_offline_query():
    sql = "SELECT x FROM a WHERE x IS NULL;\n"
    valid = SQLRequest(
        dialect="postgres",
        mode="openai_compatible",
        fail_on="info",
        files=[{"path": "inspect.sql", "content": sql}],
    )
    item = suggestion(
        span={"start_line": 1, "start_column": 23, "end_line": 1, "end_column": 32},
        quote="x IS NULL",
    )
    report = review(
        valid, settings=SETTINGS, transport=httpx.MockTransport(lambda _: completion(item))
    )
    assert report.gate == "pass"
    assert {item.origin for item in report.findings} == {"llm"}


def test_live_mode_without_parseable_context_reports_no_provider_request():
    partial = DiffRequest(
        dialect="postgres",
        mode="openai_compatible",
        unified_diff="--- a/inspect.sql\n+++ b/inspect.sql\n@@ -8 +8 @@\n-  a = 1\n+  a = 2\n",
    )

    def no_network(_):
        pytest.fail("The provider should not receive an unsupported hunk")

    report = review(partial, settings=SETTINGS, transport=httpx.MockTransport(no_network))
    assert report.provider_verification.state == "not_attempted"
    assert report.mode == "openai_compatible"
    assert report.gate == "incomplete"
    assert "AI_CONTEXT_LIMIT" in {item.code for item in report.diagnostics}
