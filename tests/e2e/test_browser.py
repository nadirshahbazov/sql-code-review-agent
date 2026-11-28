"""Real Chromium workflows against the installed CLI's HTTP service."""

import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import pytest
from playwright.sync_api import expect

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.e2e


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    temp = tmp_path_factory.mktemp("sql-browser")
    with socket.socket() as port:
        port.bind(("127.0.0.1", 0))
        number = port.getsockname()[1]
    url = f"http://127.0.0.1:{number}"
    cli = Path(sys.executable).parent / "sql-review"
    env = dict(os.environ, LLM_PROVIDER="demo", LLM_MODEL="", LLM_API_KEY="")
    with (temp / "app.log").open("w+") as log:
        process = subprocess.Popen(
            [str(cli), "serve", "--host", "127.0.0.1", "--port", str(number)],
            cwd=temp,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 15
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    with urlopen(f"{url}/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except (OSError, URLError):
                    time.sleep(0.1)
            else:
                log.seek(0)
                pytest.fail(f"SQL review service did not start.\n{log.read()}")
            yield url
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def test_example_highlight_download_and_delete(page, app_url, tmp_path):
    page.set_viewport_size({"width": 1440, "height": 1000})
    page.goto(app_url)
    expect(page.get_by_text("Offline rules", exact=True).first).to_be_visible()
    page.get_by_role("button", name="NULL comparison", exact=True).click()
    expect(page.get_by_label("SQL text")).to_have_value(
        re.compile(r"SELECT customer_id\s+FROM customers\s+WHERE name = NULL;"),
    )
    page.get_by_role("button", name="Run review").click()
    expect(page.get_by_text("Gate failed", exact=True)).to_be_visible()
    expect(page.get_by_text("NULL001", exact=True)).to_be_visible()
    page.get_by_role("button", name="example.sql · line 3").click()
    expect(page.locator("#source-preview mark")).to_have_text("name = NULL")
    page.get_by_text("Evidence and suggested tests", exact=True).click()
    expect(page.get_by_text("source: name = NULL", exact=True)).to_be_visible()

    if os.getenv("AGENT_CAPTURE_SCREENSHOT") == "1":
        target = ROOT / "docs/screenshots/workflow.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        page.evaluate("window.scrollTo(0, 0)")
        page.screenshot(path=str(target), full_page=True, animations="disabled")

    for label, content_check in [
        ("JSON", lambda text: json.loads(text)["gate"] == "fail"),
        ("Markdown", lambda text: "NULL001" in text),
        ("SARIF", lambda text: json.loads(text)["runs"][0]["results"][0]["ruleId"] == "NULL001"),
    ]:
        with page.expect_download() as exported:
            page.get_by_role("link", name=label, exact=True).click()
        file = tmp_path / exported.value.suggested_filename
        exported.value.save_as(file)
        assert content_check(file.read_text())
    export_url = page.get_by_role("link", name="JSON", exact=True).get_attribute("href")
    assert export_url
    page.get_by_role("button", name="Delete", exact=True).click()
    expect(page.get_by_text("Waiting for a review", exact=True)).to_be_visible()
    expect(page.get_by_label("SQL text")).to_have_value("")
    assert page.request.get(app_url + export_url).status == 404


def test_mobile_keyboard_error_upload_and_explicit_dialect(page, app_url):
    page.set_viewport_size({"width": 390, "height": 880})
    page.goto(app_url)
    submit = page.get_by_role("button", name="Run review")
    submit.focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("alert")).to_have_text(
        "Paste SQL or upload a .sql file to run a review."
    )
    expect(page.get_by_role("alert")).to_be_focused()
    page.get_by_label("Dialect").select_option("trino")
    page.get_by_label("Or upload .sql files").set_input_files(
        {
            "name": "new_query.sql",
            "mimeType": "text/plain",
            "buffer": b"SELECT SUM(profit) / NULLIF(SUM(revenue), 0) AS margin FROM financials;",
        }
    )
    submit.click()
    expect(page.get_by_text("Gate passed", exact=True)).to_be_visible()
    expect(page.get_by_text("full", exact=True)).to_be_visible()
    expect(page.get_by_label("Source file and side")).to_contain_text("new_query.sql")
    assert page.locator("body").evaluate("(body) => body.scrollWidth <= window.innerWidth")


def test_astral_codepoint_highlight_and_safe_source(page, app_url):
    page.goto(app_url)
    query = "SELECT '🧪 <script>bad()</script>' AS label FROM sample WHERE x = NULL;"
    page.get_by_label("SQL text").fill(query)
    page.get_by_role("button", name="Run review").click()
    expect(page.get_by_text("NULL001", exact=True)).to_be_visible()
    page.get_by_role("button", name="review.sql · line 1").click()
    expect(page.locator("#source-preview mark")).to_have_text("x = NULL")
    expect(page.locator("#source-preview")).to_contain_text("<script>bad()</script>")
    assert page.locator("#source-preview script").count() == 0


def test_incomplete_diff_displays_hunk_coverage(page, app_url):
    page.goto(app_url)
    page.get_by_label("Input", exact=True).select_option("diff")
    page.get_by_label("Unified diff").fill(
        "--- a/reports/totals.sql\n"
        "+++ b/reports/totals.sql\n"
        "@@ -4,2 +4,2 @@\n"
        "-WHERE x IS NULL\n"
        "+WHERE x = NULL\n"
        " GROUP BY y;\n"
    )
    page.get_by_role("button", name="Run review").click()
    expect(page.get_by_text("Incomplete review", exact=True)).to_be_visible()
    expect(page.get_by_text("partial", exact=True)).to_be_visible()
    expect(page.locator("#source-coverage")).to_contain_text("Hunk context only")
    expect(page.locator("#source-coverage")).to_contain_text("Changed lines 4")
    expect(page.get_by_text("Gate passed", exact=True)).to_have_count(0)


def test_complete_diff_upload_resolves_nested_git_quoted_unicode_filename(page, app_url):
    page.goto(app_url)
    page.get_by_label("Input", exact=True).select_option("diff")
    page.get_by_label("Unified diff").fill(
        '--- "a/reports/\\303\\251vidence.sql"\n'
        '+++ "b/reports/\\303\\251vidence.sql"\n'
        "@@ -1 +1 @@\n"
        "-SELECT 1;\n"
        "+SELECT x FROM reports WHERE x = NULL;\n"
    )
    for label, content in (
        ("Base .sql files", b"SELECT 1;\n"),
        ("Head .sql files", b"SELECT x FROM reports WHERE x = NULL;\n"),
    ):
        page.get_by_label(label, exact=True).set_input_files(
            {"name": "évidence.sql", "mimeType": "text/plain", "buffer": content}
        )
    page.get_by_role("button", name="Run review").click()
    expect(page.get_by_text("Gate failed", exact=True)).to_be_visible()
    expect(page.get_by_text("introduced", exact=True)).to_be_visible()
    page.get_by_role("button", name="reports/évidence.sql · line 1").click()
    expect(page.locator("#source-preview mark")).to_have_text("x = NULL")
    expect(page.locator("#source-coverage")).to_contain_text("Changed lines 1")


def test_suppression_exports_the_reason(page, app_url):
    page.goto(app_url)
    page.get_by_role("button", name="NULL comparison", exact=True).click()
    expect(page.get_by_label("SQL text")).to_have_value(re.compile(r"name = NULL"))
    page.get_by_role("button", name="Run review").click()
    expect(page.get_by_text("Gate failed", exact=True)).to_be_visible()
    page.get_by_text("Suppress with a reason", exact=True).click()
    page.get_by_label("Suppression reason").fill("Known snapshot during review.")
    page.get_by_role("button", name="Suppress finding", exact=True).click()
    expect(page.get_by_text("Gate passed", exact=True)).to_be_visible()
    page.get_by_label("Suppressed", exact=True).check()
    expect(
        page.get_by_text("Suppression: Known snapshot during review.", exact=True)
    ).to_be_visible()
    export_path = page.get_by_role("link", name="JSON", exact=True).get_attribute("href")
    assert export_path
    result = page.request.get(app_url + export_path).json()
    assert (
        result["suppressed_findings"][0]["suppression"]["reason"] == "Known snapshot during review."
    )
