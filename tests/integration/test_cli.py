import json
import os
import subprocess
import sys
from pathlib import Path

from sql_review_agent.core.models import FileInput, SQLRequest
from sql_review_agent.core.service import review

SQL_REVIEW = Path(sys.executable).with_name("sql-review")


def run(*arguments, cwd):
    return subprocess.run(
        [str(SQL_REVIEW), *map(str, arguments)],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        env=os.environ | {"LLM_PROVIDER": "demo"},
    )


def git(repo, *arguments):
    return subprocess.run(
        ["git", "-C", str(repo), *arguments], capture_output=True, text=True, check=True
    ).stdout.strip()


def test_cli_accepts_explicit_sql_in_a_parent_directory(tmp_path):
    (tmp_path / "inventory.sql").write_text("SELECT 1;", encoding="utf-8")
    work = tmp_path / "child"
    work.mkdir()
    result = run("file", "../inventory.sql", "--dialect", "postgres", "--format", "json", cwd=work)
    assert result.returncode == 0, result.stderr
    (source,) = json.loads(result.stdout)["source_manifest"]
    assert source["path"] == "inventory.sql"


def test_cli_uses_same_findings_and_returns_distinct_exit_codes(tmp_path):
    text = "SELECT customer_id\nFROM customers\nWHERE name = NULL;"
    file = tmp_path / "example.sql"
    file.write_text(text)
    result = run("file", file, "--dialect", "postgres", "--format", "json", cwd=tmp_path)
    assert result.returncode == 1, result.stderr
    normalized = json.loads(result.stdout)["findings"]
    expected = review(
        SQLRequest(dialect="postgres", files=[FileInput(path=file.name, content=text)])
    )
    assert normalized == [finding.model_dump(mode="json") for finding in expected.findings]
    assert run("demo", cwd=tmp_path).returncode == 0
    assert run("file", file, "--dialect", "wrong", cwd=tmp_path).returncode == 2
    assert (
        run(
            "file", file, "--dialect", "postgres", "--mode", "openai_compatible", cwd=tmp_path
        ).returncode
        == 3
    )
    patch = tmp_path / "change.patch"
    patch.write_text(
        "--- a/example.sql\n+++ b/example.sql\n@@ -2 +2 @@\n-WHERE name IS NULL\n+WHERE name=NULL\n"
    )
    assert (
        run("diff", patch, "--dialect", "postgres", "--require-complete", cwd=tmp_path).returncode
        == 4
    )


def test_cli_git_reads_blobs_without_mutation_and_classifies_each_kind(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Fixture Reviewer")
    git(tmp_path, "config", "user.email", "fixture@example.invalid")
    (tmp_path / "before.sql").write_text("SELECT x FROM t WHERE x = NULL;\n")
    (tmp_path / "removed.sql").write_text("DELETE FROM t;\n")
    (tmp_path / "readme.txt").write_text("First version.")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "Synthetic base")
    git(tmp_path, "mv", "before.sql", "renamed.sql")
    git(tmp_path, "rm", "removed.sql")
    (tmp_path / "added.sql").write_text("SELECT 1 / 0;\n")
    (tmp_path / "bin.sql").write_bytes(b"\x00\xff")
    (tmp_path / "readme.txt").write_text("Second version.")
    git(tmp_path, "add", ".")
    link = git(tmp_path, "rev-parse", "HEAD")
    git(tmp_path, "update-index", "--add", "--cacheinfo", f"160000,{link},vendor/component")
    git(tmp_path, "commit", "-qm", "Synthetic head")
    # An uncommitted revision and an unrelated file must not affect the historical review.
    (tmp_path / "added.sql").write_text("SELECT 1;")
    status = git(tmp_path, "status", "--porcelain")
    result = run(
        "git",
        "--repo",
        tmp_path,
        "--base",
        "HEAD^",
        "--head",
        "HEAD",
        "--dialect",
        "postgres",
        "--format",
        "json",
        cwd=tmp_path,
    )
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert report["coverage"] == "full"
    assert report["counts"]["files"] == 3
    assert report["counts"]["ignored_non_sql"] == 1
    assert report["counts"]["ignored_binary"] == 1
    assert report["counts"]["ignored_submodule"] == 1
    assert {(item["rule_id"], item["diff_classification"]) for item in report["findings"]} == {
        ("NULL001", "pre_existing"),
        ("DML001", "resolved"),
        ("DIV001", "introduced"),
    }
    assert git(tmp_path, "status", "--porcelain") == status
    assert (
        run(
            "git",
            "--repo",
            tmp_path,
            "--base=--bad",
            "--head",
            "HEAD",
            "--dialect",
            "postgres",
            cwd=tmp_path,
        ).returncode
        == 2
    )


def test_cli_suppressions_are_reasoned_and_visible(tmp_path):
    file = tmp_path / "fixture.sql"
    file.write_text("UPDATE t SET value = NULL;")
    (tmp_path / ".sql-review.yml").write_text(
        'schema_version: "1.0"\nsuppressions:\n  - rule_id: DML001\n'
        "    file: fixture.sql\n    reason: Full snapshot rebuild\n"
    )
    result = run(
        "file",
        file,
        "--dialect",
        "postgres",
        "--fail-on",
        "warning",
        "--format",
        "json",
        cwd=tmp_path,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert not report["findings"]
    assert report["suppressed_findings"][0]["suppression"]["reason"] == "Full snapshot rebuild"
