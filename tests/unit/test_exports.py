import hashlib
import json
from pathlib import Path

from jsonschema import Draft7Validator

from sql_review_agent.core.models import FileInput, SQLRequest, SuppressionRule, Suppressions
from sql_review_agent.core.service import review
from sql_review_agent.exporters import json_report, markdown_report, sarif_report


def test_exports_preserve_unicode_and_suppression_and_escape_user_text():
    source = "SELECT '😀' AS note FROM t WHERE \"<script>\" = NULL;"
    report = review(
        SQLRequest(
            dialect="postgres",
            files=[FileInput(path="<img>.sql", content=source)],
            suppressions=Suppressions(
                suppressions=[
                    SuppressionRule(
                        rule_id="NULL001", reason="[review](https://example.invalid) <script>"
                    )
                ]
            ),
        )
    )
    assert report.gate == "pass"
    encoded = json.loads(json_report(report))
    (finding,) = encoded["suppressed_findings"]
    assert finding["evidence"][0]["text"] == '"<script>" = NULL'
    assert finding["span"] == {
        "start_line": 1,
        "start_column": 33,
        "end_line": 1,
        "end_column": 50,
    }
    text = markdown_report(report)
    assert "<script>" not in text
    assert "[review](" not in text
    assert "&lt;script&gt;" in text

    pinned_schema = Path(__file__).with_name("fixtures") / "sarif-schema-2.1.0.json"
    data = pinned_schema.read_bytes()
    assert (
        hashlib.sha256(data).hexdigest()
        == "ad6db49878699b091f3eeb765b6e29e92a34bad4da88664d000c923b549c3a25"
    )
    sarif = sarif_report(report)
    Draft7Validator(json.loads(data)).validate(sarif)
    (run,) = sarif["runs"]
    assert run["columnKind"] == "unicodeCodePoints"
    (result,) = run["results"]
    location = result["locations"][0]["physicalLocation"]
    assert location["region"] == {"startLine": 1, "startColumn": 33, "endLine": 1, "endColumn": 50}
    assert location["artifactLocation"]["uri"] == "%3Cimg%3E.sql"
    assert result["suppressions"][0]["kind"] == "external"
    assert result["partialFingerprints"]["sqlReview/v1"] == finding["finding_id"]
