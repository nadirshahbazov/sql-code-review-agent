from __future__ import annotations

import html
from urllib.parse import quote

from ..core.models import VERSION, Review
from ..rules import CATALOGUE

SCHEMA_URI = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/os/schemas/sarif-schema-2.1.0.json"


def json_report(report: Review):
    return report.model_dump_json(indent=2) + "\n"


def safe(value):
    # Escaping Markdown metacharacters and HTML with entities preserves literal text.
    escaped = html.escape(str(value), quote=True)
    for char in ("\\", "#", "*", "_", "~", "`", "[", "]", "!", "|", "(", ")", ":"):
        escaped = escaped.replace(char, f"&#{ord(char)};")
    return escaped.replace("\n", " ")


def markdown_report(report: Review):
    mode = "Offline rules" if report.mode == "demo" else "Live AI"
    rows = [
        "# SQL review",
        "",
        f"{mode} · {report.dialect} · Coverage {report.coverage} · Gate {report.gate}",
        "",
        f"{report.counts.parsed_statements}/{report.counts.statements} statements parsed. "
        f"{report.counts.findings} findings and {report.counts.suppressed} suppressed.",
        "",
    ]
    for finding in [*report.findings, *report.suppressed_findings]:
        rows += [
            f"## {safe(finding.rule_id)} · {safe(finding.title)}",
            "",
            f"{safe(finding.file)} line {finding.span.start_line}, column {finding.span.start_column} · "
            f"{finding.severity} · {safe(finding.status)} · {finding.origin} · {finding.confidence} confidence",
            "",
            safe(finding.explanation),
            "",
            safe(finding.confidence_reason),
            "",
        ]
        if finding.diff_classification != "not_applicable":
            rows.extend([f"Diff classification: {safe(finding.diff_classification)}", ""])
        if finding.suppression:
            rows.extend([f"Suppressed: {safe(finding.suppression.reason)}", ""])
        for item in finding.evidence:
            if item.kind == "source":
                rows.append("<pre>" + html.escape(item.text) + "</pre>")
            else:
                rows.append(f"- {safe(item.kind)} · {safe(item.reference)} · {safe(item.text)}")
        rows += [
            "",
            *(f"- Assumption: {safe(item)}" for item in finding.assumptions),
            *(f"- Suggested test: {safe(item)}" for item in finding.suggested_tests),
            "",
        ]
        if finding.patch_validation:
            rows.extend([safe(finding.patch_validation.message), ""])
        if finding.patch:
            rows.extend(["<pre>" + html.escape(finding.patch) + "</pre>", ""])
    if report.diagnostics:
        rows += [
            "## Coverage notes",
            "",
            *(f"- {safe(item.message)}" for item in report.diagnostics),
            "",
        ]
    return "\n".join(rows).strip() + "\n"


def sarif_report(report: Review) -> dict:
    findings = [*report.findings, *report.suppressed_findings]
    rules = dict(CATALOGUE)
    rules.update(
        {
            item.rule_id: ("Advisory SQL review", "info")
            for item in findings
            if item.rule_id not in CATALOGUE
        }
    )
    levels = {"error": "error", "warning": "warning", "info": "note"}
    indices = {key: index for index, key in enumerate(rules)}
    results = []
    for item in findings:
        result = {
            "ruleId": item.rule_id,
            "ruleIndex": indices[item.rule_id],
            "level": levels[item.severity],
            "message": {"text": item.explanation},
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {
                            "uri": quote(item.file, safe="/"),
                            "uriBaseId": "%SRCROOT%",
                        },
                        "region": {
                            "startLine": item.span.start_line,
                            "startColumn": item.span.start_column,
                            "endLine": item.span.end_line,
                            "endColumn": item.span.end_column,
                        },
                    }
                }
            ],
            "partialFingerprints": {"sqlReview/v1": item.finding_id},
            "properties": {
                "origin": item.origin,
                "status": item.status,
                "confidence": item.confidence,
                "diffClassification": item.diff_classification,
                "locationPrecision": item.location_precision,
                "statementIndex": item.statement_index,
            },
        }
        if item.suppression:
            result["suppressions"] = [
                {"kind": "external", "status": "accepted", "justification": item.suppression.reason}
            ]
        results.append(result)
    return {
        "$schema": SCHEMA_URI,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "SQL Code Review Agent",
                        "version": VERSION,
                        "rules": [
                            {
                                "id": key,
                                "shortDescription": {"text": label},
                                "defaultConfiguration": {"level": levels[severity]},
                            }
                            for key, (label, severity) in rules.items()
                        ],
                    }
                },
                "columnKind": "unicodeCodePoints",
                "results": results,
                "properties": {
                    "coverage": report.coverage,
                    "gate": report.gate,
                    "dialect": report.dialect,
                },
            }
        ],
    }
