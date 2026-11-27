"use strict";

const $ = (id) => document.getElementById(id);
const encoder = new TextEncoder();
const element = (tag, content, className) => {
  const node = document.createElement(tag);
  if (content !== undefined) node.textContent = content;
  if (className) node.className = className;
  return node;
};
const human = (value) => value.replaceAll("_", " ");
const modeLabel = (mode) => mode === "openai_compatible" ? "Live AI" : "Offline rules";

let review = null;
let previousRequest = null;
let samplePath = "review.sql";
let busy = false;

function status(message) {
  $("progress").textContent = message;
}

function error(message = "") {
  $("error").textContent = message;
  $("error").hidden = !message;
  if (message) {
    $("error").setAttribute("tabindex", "-1");
    $("error").focus();
  }
}

function setBusy(value) {
  busy = value;
  $("review-form").setAttribute("aria-busy", String(value));
  $("review-button").disabled = value;
  $("reset-button").disabled = value;
  $("delete-review").disabled = value;
  document.querySelectorAll("[data-example], .suppress-button").forEach((button) => {
    button.disabled = value;
  });
}

async function api(path, options) {
  const response = await fetch(path, options);
  if (response.status === 204) return null;
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    const requestId = problem?.request_id ? ` Request ${problem.request_id}.` : "";
    throw new Error((problem?.message || `Request failed (HTTP ${response.status}).`) + requestId);
  }
  return response.json();
}

function selectKind() {
  const diff = $("input-kind").value === "diff";
  $("sql-input").hidden = diff;
  $("diff-input").hidden = !diff;
}

function selectMode() {
  const mode = $("review-mode").value;
  $("live-disclosure").hidden = mode !== "openai_compatible";
  $("header-mode").textContent = modeLabel(mode);
}

function bySize(text) {
  return encoder.encode(text).byteLength;
}

async function decodeFiles(input, paths = []) {
  const files = [...input.files];
  if (files.length > 50 || files.reduce((sum, file) => sum + file.size, 0) > 1048576) {
    throw new Error("Upload up to 50 files and 1 MiB of input.");
  }
  return Promise.all(files.map(async (file) => {
    if (!file.name.toLowerCase().endsWith(".sql")) throw new Error("Upload only .sql files.");
    let content;
    try {
      content = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
    } catch {
      throw new Error("Upload SQL encoded as UTF-8.");
    }
    if (content.includes("\u0000")) throw new Error("Upload text without NUL characters.");
    const matches = paths.filter((path) => path.split("/").at(-1) === file.name);
    if (matches.length > 1) throw new Error("Snapshot filenames need unique matching paths in the diff.");
    return {path: matches[0] ?? file.name, content};
  }));
}

function snapshotPaths(diff, side) {
  const prefix = side === "base" ? "--- " : "+++ ";
  const strip = side === "base" ? "a/" : "b/";
  const paths = diff.split("\n")
    .filter((line) => line.startsWith(prefix))
    .map((line) => line.slice(4).split("\t", 1)[0].trim())
    .filter((path) => path !== "/dev/null")
    .map((path) => path.startsWith(strip) ? path.slice(2) : path);
  return [...new Set(paths)];
}

function readMetadata() {
  const text = $("metadata").value.trim();
  if (!text) return undefined;
  if (bySize(text) > 262144) throw new Error("Schema and contracts must be 256 KiB or smaller.");
  try {
    return JSON.parse(text);
  } catch {
    throw new Error("Schema and contracts must be valid JSON.");
  }
}

async function buildRequest() {
  const input = {
    schema_version: "1.0",
    input_kind: $("input-kind").value,
    dialect: $("dialect").value,
    mode: $("review-mode").value,
    fail_on: $("gate-threshold").value,
    metadata: readMetadata(),
  };
  let sourceText;
  if (input.input_kind === "sql") {
    const text = $("sql-source").value;
    const uploaded = await decodeFiles($("sql-files"));
    if (text.trim() && uploaded.length) throw new Error("Clear the pasted SQL before reviewing uploaded files.");
    if (!text.trim() && !uploaded.length) throw new Error("Paste SQL or upload a .sql file to run a review.");
    input.files = uploaded.length ? uploaded : [{path: samplePath, content: text}];
    sourceText = input.files.map(({content}) => content);
  } else {
    const diff = $("diff-source").value;
    if (!diff.trim()) throw new Error("Paste a unified diff to run a review.");
    input.unified_diff = diff;
    const base = await decodeFiles($("base-files"), snapshotPaths(diff, "base"));
    const head = await decodeFiles($("head-files"), snapshotPaths(diff, "head"));
    if (base.length || head.length) {
      input.base_files = base;
      input.head_files = head;
    }
    sourceText = [diff, ...base.map(({content}) => content), ...head.map(({content}) => content)];
  }
  if (sourceText.reduce((sum, text) => sum + bySize(text), 0) > 1048576) {
    throw new Error("The combined SQL and diff input must be 1 MiB or smaller.");
  }
  return input;
}

function summaryItem(label, value, kind) {
  const node = element("div", undefined, kind ? `summary-item ${kind}` : "summary-item");
  node.append(element("small", label), element("strong", value));
  return node;
}

function showSummary(result) {
  const labels = {pass: "Gate passed", fail: "Gate failed", incomplete: "Incomplete review"};
  $("review-summary").replaceChildren(
    summaryItem("Gate", labels[result.gate], result.gate),
    summaryItem("Coverage", human(result.coverage)),
    summaryItem("Mode", modeLabel(result.mode)),
    summaryItem("Findings", result.counts.findings),
    summaryItem("Suppressed", result.counts.suppressed),
    summaryItem("Statements parsed", `${result.counts.parsed_statements} / ${result.counts.statements}`),
  );
  $("diagnostics").replaceChildren(...result.diagnostics.map((item) =>
    element("li", (item.file ? `${item.file} · ` : "") + item.message)));
  $("diagnostics").hidden = !result.diagnostics.length;
}

function showSource(span = null) {
  const source = review?.source_manifest[Number($("source-select").value)];
  const pre = $("source-preview");
  pre.replaceChildren();
  if (!source) {
    $("source-coverage").textContent = "Source context is unavailable.";
    return;
  }
  const changedRanges = source.changed_ranges.map((range) =>
    range.start_line === range.end_line ? String(range.start_line) : `${range.start_line}–${range.end_line}`);
  $("source-coverage").textContent = (source.complete ? "Complete source" : "Hunk context only")
    + (changedRanges.length ? ` · Changed lines ${changedRanges.join(", ")}` : "");
  const lines = source.content.split("\n");
  const nodes = document.createDocumentFragment();
  for (const [index, text] of lines.entries()) {
    const number = index + source.start_line;
    const changed = source.changed_ranges.some((range) => number >= range.start_line && number <= range.end_line);
    const row = element("span", undefined, changed ? "source-line changed" : "source-line");
    const gutter = element("span", number, "line-number");
    gutter.setAttribute("aria-hidden", "true");
    row.append(gutter);
    if (span && number >= span.start_line && number <= span.end_line) {
      const chars = Array.from(text);
      const start = number === span.start_line ? span.start_column - 1 : 0;
      const end = number === span.end_line ? span.end_column - 1 : chars.length;
      row.append(
        document.createTextNode(chars.slice(0, start).join("")),
        element("mark", chars.slice(start, end).join("")),
        document.createTextNode(chars.slice(end).join("")),
      );
    } else {
      row.append(document.createTextNode(text));
    }
    nodes.append(row);
  }
  pre.append(nodes);
}

function revealFinding(finding, focus = true) {
  const side = finding.source_side ?? (finding.diff_classification === "resolved" ? "base" : "head");
  const options = review.source_manifest;
  const containing = (source) => source.path === finding.file && source.side === side
    && source.start_line <= finding.span.start_line
    && finding.span.end_line < source.start_line + source.content.split("\n").length;
  let index = options.findIndex(containing);
  if (index < 0) index = options.findIndex((source) => source.path === finding.file);
  if (index >= 0) $("source-select").value = index;
  showSource(finding.span);
  if (focus) {
    $("source-preview").focus();
    $("source-preview").querySelector("mark")?.scrollIntoView({block: "nearest"});
  }
}

function findingDetail(finding) {
  const desc = element("details");
  desc.append(element("summary", "Evidence and suggested tests"));
  desc.append(element("p", `Confidence is ${finding.confidence}. ${finding.confidence_reason}`, "hint"));
  const evidence = element("ul", undefined, "evidence-list");
  for (const item of finding.evidence) {
    evidence.append(element("li", `${item.reference ?? item.kind}: ${item.text}`));
  }
  if (finding.evidence.length) desc.append(evidence);
  for (const [label, values] of [["Assumptions", finding.assumptions], ["Suggested tests", finding.suggested_tests]]) {
    if (!values.length) continue;
    const list = element("ul");
    for (const item of values) list.append(element("li", item));
    desc.append(element("strong", label), list);
  }
  if (finding.patch) {
    desc.append(element("strong", "Unapplied patch"), element("pre", finding.patch));
    if (finding.patch_validation?.message) desc.append(element("p", finding.patch_validation.message));
  }
  return desc;
}

function suppressionForm(finding) {
  const box = element("details", undefined, "suppression-form");
  const label = element("label", "Suppression reason");
  const reason = element("input");
  reason.type = "text";
  reason.maxLength = 1000;
  reason.placeholder = "Explain why this finding is accepted";
  label.append(reason);
  const apply = element("button", "Suppress finding", "secondary suppress-button");
  apply.type = "button";
  apply.addEventListener("click", () => {
    if (busy) return;
    if (!reason.value.trim()) {
      reason.setCustomValidity("Enter a suppression reason.");
      reason.reportValidity();
      return;
    }
    const suppressions = previousRequest.suppressions?.suppressions ?? [];
    runReview({...previousRequest, suppressions: {schema_version: "1.0", suppressions: [
      ...suppressions, {fingerprint: finding.finding_id, file: finding.file, reason: reason.value.trim()},
    ]}});
  });
  reason.addEventListener("input", () => reason.setCustomValidity(""));
  box.append(element("summary", "Suppress with a reason"), label, apply);
  return box;
}

function renderFinding(finding) {
  const card = element("article", undefined, `finding ${finding.severity}`);
  const flags = element("div", undefined, "row");
  const labels = [finding.rule_id, human(finding.status)];
  if (finding.origin === "llm") labels.push("AI suggestion");
  if (finding.suppression) labels.push("Suppressed");
  if (finding.diff_classification !== "not_applicable") labels.push(human(finding.diff_classification));
  for (const label of labels) flags.append(element("span", label, "pill"));
  const link = element("button", `${finding.file} · line ${finding.span.start_line}`, "secondary source-link");
  link.type = "button";
  link.addEventListener("click", () => revealFinding(finding));
  card.append(flags, element("h4", finding.title, "finding-title"), element("p", finding.explanation), link, findingDetail(finding));
  if (finding.suppression) {
    card.append(element("p", `Suppression: ${finding.suppression.reason}`));
  } else if (finding.origin === "deterministic" && finding.diff_classification !== "resolved") {
    card.append(suppressionForm(finding));
  }
  return card;
}

function showFindings() {
  const checked = new Set([...document.querySelectorAll(".filter-row input:checked")].map((item) => item.value));
  let visible = review.findings.filter((finding) => checked.has(finding.origin === "llm" ? "llm" : finding.status));
  if (checked.has("suppressed")) visible = [...visible, ...review.suppressed_findings];
  const container = $("findings");
  container.replaceChildren();
  for (const [severity, label] of [["error", "Errors"], ["warning", "Warnings"], ["info", "Information"]]) {
    const matches = visible.filter((finding) => finding.severity === severity);
    if (!matches.length) continue;
    const group = element("div", undefined, "finding-group stack compact");
    group.append(element("h4", label), ...matches.map(renderFinding));
    container.append(group);
  }
  if (!visible.length) {
    const text = review.coverage !== "full" ? "No visible findings in the analyzed context." : "No findings match the selected filters.";
    container.append(element("p", text, "hint"));
  }
}

function reviewURL(id) {
  return `/api/reviews/${encodeURIComponent(id)}`;
}

function render(result) {
  $("empty").hidden = Boolean(result);
  $("result").hidden = !result;
  $("export-actions").hidden = !result;
  if (!result) {
    $("source-preview").replaceChildren();
    $("findings").replaceChildren();
    $("diagnostics").replaceChildren();
    $("source-select").replaceChildren();
    $("review-summary").replaceChildren();
    return;
  }
  for (const format of ["json", "markdown", "sarif"]) {
    $(`export-${format}`).href = reviewURL(result.review_id) + `/export?format=${format}`;
  }
  showSummary(result);
  $("source-select").replaceChildren(...result.source_manifest.map((source, i) => {
    const option = element("option", source.complete && source.side === "head" ? source.path
      : `${source.path} · ${source.side} · line ${source.start_line}`);
    option.value = i;
    return option;
  }));
  showSource();
  showFindings();
}

async function runReview(reuse) {
  if (busy) return;
  error();
  setBusy(true);
  status("Validating the input and reviewing SQL…");
  try {
    const data = reuse ?? await buildRequest();
    const result = await api("/api/reviews", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(data),
    });
    const prior = review;
    review = result;
    previousRequest = data;
    render(result);
    status("Review complete.");
    if (prior) {
      await api(reviewURL(prior.review_id), {method: "DELETE"}).catch(() => {
        status("Review complete. The previous result will expire if it could not be deleted.");
      });
    }
  } catch (problem) {
    error(problem.message);
    status("Review did not complete.");
  } finally {
    setBusy(false);
  }
}

async function loadExample(name) {
  if (busy) return;
  setBusy(true);
  error();
  status("Loading the example…");
  try {
    const sample = await api(`/api/examples/${name}`);
    $("review-form").reset();
    $("input-kind").value = sample.input_kind;
    $("dialect").value = sample.dialect;
    $("review-mode").value = "demo";
    samplePath = sample.files[0].path;
    $("sql-source").value = sample.files[0].content;
    $("metadata").value = sample.metadata ? JSON.stringify(sample.metadata, null, 2) : "";
    $("loaded-files").textContent = "";
    selectKind();
    selectMode();
    status("Example loaded. Run review to see its findings.");
    $("review-button").focus();
  } catch (problem) {
    error(problem.message);
    status("");
  } finally {
    setBusy(false);
  }
}

async function resetReview() {
  if (busy) return;
  setBusy(true);
  error();
  try {
    if (review) await api(reviewURL(review.review_id), {method: "DELETE"});
    $("review-form").reset();
    $("loaded-files").textContent = "";
    samplePath = "review.sql";
    review = null;
    previousRequest = null;
    selectKind();
    selectMode();
    render(null);
    status("Review cleared.");
    $("sql-source").focus();
  } catch (problem) {
    error(problem.message);
  } finally {
    setBusy(false);
  }
}

$("review-form").addEventListener("submit", (event) => {
  event.preventDefault();
  runReview();
});
$("input-kind").addEventListener("change", selectKind);
$("review-mode").addEventListener("change", selectMode);
$("reset-button").addEventListener("click", resetReview);
$("delete-review").addEventListener("click", resetReview);
$("source-select").addEventListener("change", () => showSource());
$("sql-files").addEventListener("change", () => {
  $("loaded-files").textContent = [...$("sql-files").files].map((file) => file.name).join(", ");
});
document.querySelectorAll(".filter-row input").forEach((input) => {
  input.addEventListener("change", () => review && showFindings());
});
document.querySelectorAll("[data-example]").forEach((button) => {
  button.addEventListener("click", () => loadExample(button.dataset.example));
});
api("/api/capabilities").then((capabilities) => {
  const live = Boolean(capabilities.live_available);
  $("review-mode").querySelector('[value="openai_compatible"]').disabled = !live;
  $("provider-status").textContent = live ? "Live provider configured." : "Live provider unavailable. Offline rules are available.";
}).catch(() => {
  $("provider-status").textContent = "Provider configuration could not be read. Offline rules are available.";
});
