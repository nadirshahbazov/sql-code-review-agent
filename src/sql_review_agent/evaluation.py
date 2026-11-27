"""Execute independently labelled SQL cases without a model provider."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from .core.models import Finding, Request, Review
from .core.service import review
from .errors import AppError

REQUEST_ADAPTER = TypeAdapter(Request)
METRIC_RULES = {"NULL001", "JOIN001", "DIV001", "SET001", "SCOPE001"}


def load_cases():
    bundled = resources.files("sql_review_agent").joinpath("data", "benchmark.json")
    if bundled.is_file():
        return json.loads(bundled.read_text(encoding="utf-8"))["cases"]
    local = Path(__file__).resolve().parents[2] / "evals" / "fixtures" / "cases.json"
    return json.loads(local.read_text(encoding="utf-8"))["cases"]


def _label(finding: Finding):
    return finding.rule_id, finding.status, finding.severity, finding.diff_classification


def _expected_label(item):
    return (
        item["rule_id"],
        item["status"],
        item["severity"],
        item.get("diff_classification", "not_applicable"),
    )


def _span_tuple(span):
    return span.start_line, span.start_column, span.end_line, span.end_column


def _findings_issues(expected, actual: list[Finding], dialect):
    if Counter(map(_expected_label, expected)) != Counter(map(_label, actual)):
        return [
            f"finding labels: expected {list(map(_expected_label, expected))}, got {list(map(_label, actual))}"
        ]
    issues = []
    available = list(actual)
    for item in expected:
        index = next(
            i for i, finding in enumerate(available) if _label(finding) == _expected_label(item)
        )
        finding = available.pop(index)
        if item.get("span") and (
            _span_tuple(finding.span) != tuple(item["span"])
            or finding.location_precision != "exact"
        ):
            issues.append(
                f"{finding.rule_id}: incorrect exact source span {finding.span.model_dump()}"
            )
        if item.get("quote") and not any(
            evidence.kind == "source" and evidence.text == item["quote"]
            for evidence in finding.evidence
        ):
            issues.append(f"{finding.rule_id}: expected exact evidence {item['quote']!r}")
        if item.get("evidence_kind") and not any(
            evidence.kind == item["evidence_kind"] for evidence in finding.evidence
        ):
            issues.append(f"{finding.rule_id}: expected {item['evidence_kind']} evidence")
        expected_id = item.get("finding_id_by_dialect", {}).get(dialect)
        if expected_id is not None and expected_id != finding.finding_id:
            issues.append(
                f"{finding.rule_id}: expected fingerprint {expected_id}, got {finding.finding_id}"
            )
        if item.get("explanation_pattern") and not re.search(
            item["explanation_pattern"], finding.explanation, re.I
        ):
            issues.append(
                f"{finding.rule_id}: explanation did not distinguish the relevant operand"
            )
        if item.get("suppression_reason") and (
            finding.suppression is None or finding.suppression.reason != item["suppression_reason"]
        ):
            issues.append(f"{finding.rule_id}: suppression reason missing from stored finding")
    return issues


def _source_from_lines(source, span):
    # Independent source lookup: code-point coordinates are relative to each supplied segment.
    lines = source.content.split("\n")
    start_line = span.start_line - source.start_line
    end_line = span.end_line - source.start_line
    if not (0 <= start_line <= end_line < len(lines)):
        return None
    start_column = span.start_column - 1
    end_column = span.end_column - 1
    if start_column > len(lines[start_line]) or end_column > len(lines[end_line]):
        return None
    if start_line == end_line:
        return lines[start_line][start_column:end_column]
    middle = lines[start_line + 1 : end_line]
    return "\n".join([lines[start_line][start_column:], *middle, lines[end_line][:end_column]])


def check_report(expected, report: Review):
    problems = []
    if report.coverage != expected["coverage"]:
        problems.append(f"expected {expected['coverage']} coverage, got {report.coverage}")
    if report.gate != expected["gate"]:
        problems.append(f"expected {expected['gate']} gate, got {report.gate}")
    if (
        report.mode != "demo"
        or report.provider_verification.state != "offline"
        or report.provider_verification.calls
    ):
        problems.append("benchmark must use offline rules and zero provider calls")
    if "findings" in expected:
        problems.extend(_findings_issues(expected["findings"], report.findings, report.dialect))
    if expected.get("allowed_rule_ids") and any(
        finding.rule_id not in expected["allowed_rule_ids"] for finding in report.findings
    ):
        problems.append("diagnostic-only fixture returned an unexpected finding rule")
    problems.extend(
        _findings_issues(expected.get("suppressed", []), report.suppressed_findings, report.dialect)
    )
    if "diagnostic_code" in expected and not any(
        note.code == expected["diagnostic_code"] for note in report.diagnostics
    ):
        problems.append(f"missing diagnostic {expected['diagnostic_code']}")
    if "diagnostic_pattern" in expected and not any(
        re.search(expected["diagnostic_pattern"], note.message, re.I) for note in report.diagnostics
    ):
        problems.append("missing required diagnostic explanation")
    if expected.get("partial_head_line") and not any(
        not source.complete
        and source.side == "head"
        and any(
            r.start_line <= expected["partial_head_line"] <= r.end_line
            for r in source.changed_ranges
        )
        for source in report.source_manifest
    ):
        problems.append("the supplied changed head line is not present in a partial source segment")
    if expected.get("distinct_ids") and len({item.finding_id for item in report.findings}) != len(
        report.findings
    ):
        problems.append("repeated expressions did not receive distinct fingerprints")

    mapping_checks = 0
    for finding in [*report.findings, *report.suppressed_findings]:
        for evidence in finding.evidence:
            if (
                finding.location_precision != "exact"
                or evidence.kind != "source"
                or evidence.span is None
            ):
                continue
            mapping_checks += 1
            if not any(
                source.path == finding.file
                and _source_from_lines(source, evidence.span) == evidence.text
                for source in report.source_manifest
            ):
                problems.append(
                    f"{finding.rule_id}: exact source quote mismatches its code-point coordinates"
                )
    return problems, mapping_checks


def _metric_counts(expected, report):
    labels = Counter(
        _expected_label(finding)
        for finding in expected.get("findings", [])
        if finding["rule_id"] in METRIC_RULES
        and (finding["status"], finding["severity"]) == ("confirmed", "error")
    )
    actual = (
        Counter(
            _label(finding)
            for finding in report.findings
            if finding.rule_id in METRIC_RULES
            and finding.origin == "deterministic"
            and (finding.status, finding.severity) == ("confirmed", "error")
        )
        if report
        else Counter()
    )
    return (
        sum((labels & actual).values()),
        sum((actual - labels).values()),
        sum((labels - actual).values()),
    )


def evaluate():
    cases = load_cases()
    results = []
    true_positives = false_positives = false_negatives = valid = false_blocks = exact_checks = 0
    for case in cases:
        for dialect in case["dialects"]:
            expected = case["expected"]
            report = None
            actual_status = None
            problems = []
            checks = 0
            try:
                request = REQUEST_ADAPTER.validate_python(
                    {"dialect": dialect, "mode": "demo", **case["request"]}
                )
                report = review(request)
            except ValidationError:
                actual_status = 422
            except AppError as error:
                actual_status = error.status_code
                if "input_error" not in expected:
                    problems.append(f"unexpected application error {error.code}")
            except Exception as error:
                problems.append(f"unexpected {type(error).__name__}")

            if "input_error" in expected:
                if actual_status != expected["input_error"]:
                    problems.append(
                        f"expected rejection status {expected['input_error']}, got {actual_status}"
                    )
            elif report is not None:
                observed, checks = check_report(expected, report)
                problems.extend(observed)
            elif not problems:
                problems.append(f"expected a review report, got status {actual_status}")

            tp, fp, fn = _metric_counts(expected, report)
            true_positives += tp
            false_positives += fp
            false_negatives += fn
            exact_checks += checks
            if case["valid"]:
                valid += 1
                false_blocks += report is not None and report.gate == "fail"
            results.append(
                {
                    "case_id": case["id"],
                    "title": case["title"],
                    "dialect": dialect,
                    "held_out": case["held_out"],
                    "passed": not problems,
                    "issues": problems,
                    "coverage": report.coverage if report else None,
                    "gate": report.gate if report else None,
                    "status": actual_status,
                }
            )

    precision = (
        true_positives / (true_positives + false_positives)
        if true_positives + false_positives
        else None
    )
    recall = (
        true_positives / (true_positives + false_negatives)
        if true_positives + false_negatives
        else None
    )
    passed = sum(row["passed"] for row in results)
    return {
        "schema_version": "1.0",
        "run_date": datetime.now(UTC).date().isoformat(),
        "mode": "demo",
        "provider": None,
        "model": None,
        "labelled_fixtures": len(cases),
        "fixture_runs": len(results),
        "passed": passed,
        "held_out_runs": sum(row["held_out"] for row in results),
        "incomplete_coverage_runs": sum(row["coverage"] in {"partial", "none"} for row in results),
        "precision": precision,
        "recall": recall,
        "true_positives": true_positives,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "false_blocks": false_blocks,
        "valid_cases": valid,
        "false_block_rate": false_blocks / valid if valid else None,
        "exact_quote_mapping_checks": exact_checks,
        "ai_suggestions": {
            "suggestion_correctness": None,
            "harmful_rate": None,
            "harmful_count": None,
            "reviewed_suggestion_count": 0,
            "cases": [],
        },
        "release_targets_met": (
            passed == len(results)
            and not false_blocks
            and precision is not None
            and precision >= 0.95
            and recall is not None
            and recall >= 0.90
        ),
        "cases": results,
    }


def run_evaluation(output: Path | None = None) -> int:
    result = evaluate()
    if output is None:
        output = Path("artifacts/evaluation.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"{result['passed']}/{result['fixture_runs']} offline fixture runs passed "
        f"across {result['labelled_fixtures']} labelled cases."
    )
    print(
        f"Precision: {result['precision']}; recall: {result['recall']}; false blocks: {result['false_blocks']}."
    )
    for case in result["cases"]:
        if not case["passed"]:
            print(
                f"{case['case_id']} {case['dialect']} {case['title']}: {'; '.join(case['issues'])}"
            )
    print(f"Machine-readable results: {output}")
    return int(not result["release_targets_met"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    return run_evaluation(args.output)
