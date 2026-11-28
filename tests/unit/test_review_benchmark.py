from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft7Validator, FormatChecker

from sql_review_agent.core.models import SQLRequest
from sql_review_agent.core.service import review
from sql_review_agent.evaluation import REQUEST_ADAPTER, check_report, load_cases
from sql_review_agent.exporters import json_report, markdown_report, sarif_report

CASES = {case["id"]: case for case in load_cases()}
RULES = {
    "PARSE001",
    "NULL001",
    "NULL002",
    "JOIN001",
    "JOIN002",
    "DIV001",
    "SET001",
    "DML001",
    "SCOPE001",
    "SELECT001",
}


def test_fixture_catalogue_keeps_every_mandatory_case_and_independent_labels():
    assert set(f"{case:02d}" for case in range(1, 41)) <= CASES.keys()
    assert len(CASES) >= 40
    labels = set()
    valid_count = 0
    for item in CASES.values():
        assert item["reason"].strip()
        assert item["dialects"]
        valid_count += item["valid"]
        labels.update(finding["rule_id"] for finding in item["expected"].get("findings", []))
        labels.update(item["expected"].get("allowed_rule_ids", []))
    assert labels == RULES
    assert valid_count >= 15
    assert any(item["held_out"] for item in CASES.values())


@pytest.mark.parametrize(
    ("case_number", "dialect"),
    [
        ("01", "postgres"),
        ("06", "trino"),
        ("08", "postgres"),
        ("54", "oracle"),
        ("13", "postgres"),
        ("19", "oracle"),
        ("21", "trino"),
        ("25", "postgres"),
        ("28", "oracle"),
        ("30", "postgres"),
        ("31", "trino"),
        ("34", "postgres"),
        ("37", "trino"),
        ("39", "oracle"),
        ("44", "oracle"),
        ("46", "postgres"),
        ("47", "postgres"),
        ("50", "postgres"),
    ],
)
def test_representative_rules_exclusions_and_scope_labels(case_number, dialect):
    case = CASES[case_number]
    payload = {"dialect": dialect, "mode": "demo", **case["request"]}
    report = review(REQUEST_ADAPTER.validate_python(payload))
    issues, _ = check_report(case["expected"], report)
    assert not issues, issues


def _canonical_id(occurrence):
    canonical = json.dumps(
        {
            "dialect": "postgres",
            "expression": "x = NULL",
            "file": "example.sql",
            "occurrence": occurrence,
            "rule_id": "NULL001",
            "scope": "statement:1",
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "sr_" + hashlib.sha256(canonical).hexdigest()[:24]


def test_repeated_fingerprints_follow_canonical_occurrence_counter():
    report = review(
        REQUEST_ADAPTER.validate_python({"dialect": "postgres", **CASES["50"]["request"]})
    )
    assert [finding.finding_id for finding in report.findings] == [
        _canonical_id(1),
        _canonical_id(2),
    ]


def test_unicode_sarif_uses_pinned_schema_and_exact_relative_location():
    case = CASES["40"]
    item = case["request"]["files"][0]
    report = review(
        SQLRequest(
            dialect="postgres",
            files=[{"path": "reports/unicode 🧪.sql", "content": item["content"]}],
        )
    )
    exported = sarif_report(report)
    schema = Path(__file__).with_name("fixtures") / "sarif-schema-2.1.0.json"
    pinned = schema.read_bytes()
    assert (
        hashlib.sha256(pinned).hexdigest()
        == "ad6db49878699b091f3eeb765b6e29e92a34bad4da88664d000c923b549c3a25"
    )
    validator = Draft7Validator(json.loads(pinned), format_checker=FormatChecker())
    validator.validate(exported)
    (run,) = exported["runs"]
    assert run["columnKind"] == "unicodeCodePoints"
    (result,) = run["results"]
    assert result["ruleId"] == "NULL001"
    assert result["properties"]["origin"] == "deterministic"
    assert result["partialFingerprints"]["sqlReview/v1"] == report.findings[0].finding_id
    (location,) = result["locations"]
    physical = location["physicalLocation"]
    assert physical["artifactLocation"]["uri"] == "reports/unicode%20%F0%9F%A7%AA.sql"
    assert physical["region"] == {"startLine": 1, "startColumn": 39, "endLine": 1, "endColumn": 47}


def test_markdown_escapes_user_filename_and_source_without_altering_json_evidence():
    raw_name = "reports/[link](https:untrusted).sql"
    quoted = '"<img>" = NULL'
    report = review(
        SQLRequest(
            dialect="postgres",
            files=[{"path": raw_name, "content": f"SELECT 1 FROM a WHERE {quoted};"}],
        )
    )
    exported = markdown_report(report)
    assert raw_name not in exported
    assert "`[link](https:untrusted)`" not in exported
    assert "<img>" not in exported
    assert "&lt;img&gt;" in exported
    data = json.loads(json_report(report))
    assert data["findings"][0]["file"] == raw_name
    assert data["findings"][0]["evidence"][0]["text"] == quoted


def test_suppression_reason_remains_visible_in_all_export_formats():
    request = REQUEST_ADAPTER.validate_python({"dialect": "postgres", **CASES["30"]["request"]})
    report = review(request)
    reason = "Intentional reset of synthetic staging data."
    assert reason in markdown_report(report)
    result = sarif_report(report)["runs"][0]["results"][0]
    assert result["suppressions"][0]["justification"] == reason
    exported = json.loads(json_report(report))
    assert exported["suppressed_findings"][0]["suppression"]["reason"] == reason
    assert exported["counts"]["suppressed"] == 1


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 AS shared, 2 AS extra UNION ALL CORRESPONDING SELECT 3 AS shared",
        "SELECT 1 UNION ALL (SELECT 2 AS shared, 3 AS extra "
        "UNION ALL CORRESPONDING SELECT 4 AS shared, 5 AS other)",
    ],
)
def test_trino_name_alignment_does_not_create_a_positional_arity_error(sql):
    request = SQLRequest(dialect="trino", files=[{"path": "corresponding.sql", "content": sql}])
    report = review(request)
    assert report.counts.parsed_statements == 1
    assert report.coverage == "partial"
    assert report.gate == "incomplete"
    assert not any(finding.rule_id == "SET001" for finding in report.findings)
    assert "SET_ALIGNMENT_UNSUPPORTED" in {item.code for item in report.diagnostics}

    request.enabled_rules = ["NULL001"]
    selected = review(request)
    assert selected.coverage == "full"
    assert selected.gate == "pass"
