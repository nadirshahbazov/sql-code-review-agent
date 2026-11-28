from __future__ import annotations

import os
import secrets
import time
from collections import defaultdict, deque
from datetime import UTC, datetime
from pathlib import Path

from sqlglot import Dialect as GlotDialect

from ..errors import AppError
from ..providers.advisory import assist
from ..rules import CATALOGUE, metadata_index, run_rules
from .diff import diff_sources, parse_diff, source_lines
from .git import git_sources
from .models import (
    MAX_FILES,
    MAX_LINES,
    MAX_METADATA,
    MAX_SOURCE,
    Counts,
    Diagnostic,
    DiffRequest,
    FileInput,
    Metadata,
    ProviderVerification,
    Review,
    ReviewRequest,
    Source,
    SQLRequest,
)
from .source import canonical, parse_sources, remaining

ORDER = {"error": 0, "warning": 1, "info": 2, "none": -1}
LIMITATION = "SQL parser coverage describes supported static checks. Database validity and runtime behavior are unverified."


def deadline_from_env() -> float:
    try:
        seconds = float(os.getenv("SQL_REVIEW_DEADLINE_SECONDS", "60"))
    except ValueError:
        seconds = 0
    if not 0 < seconds <= 180:
        raise AppError(
            "review_configuration",
            "Configure a positive review deadline up to 180 seconds.",
            status_code=422,
        )
    return time.monotonic() + seconds


def verify_limits(texts, *, files=None):
    if files is not None and files > MAX_FILES:
        raise AppError("file_limit", "Review at most 50 SQL files.", status_code=413)
    size = lines = 0
    for text in texts:
        try:
            size += len(text.encode("utf-8"))
        except UnicodeError as exc:
            raise AppError("invalid_encoding", "Use valid UTF-8 SQL or diff text.") from exc
        if "\x00" in text:
            raise AppError("invalid_encoding", "Use UTF-8 SQL or diff text without NUL characters.")
        lines += len(source_lines(text))
    if size > MAX_SOURCE:
        raise AppError("source_limit", "Use at most 1 MiB of total review input.", status_code=413)
    if lines > MAX_LINES:
        raise AppError("line_limit", "Use at most 20,000 total source lines.", status_code=413)


def file_index(files: list[FileInput]):
    paths = [file.path for file in files]
    if len(set(paths)) != len(paths):
        raise AppError(
            "duplicate_file", "Each source filename is required to be unique per snapshot."
        )
    if any(not path.lower().endswith(".sql") for path in paths):
        raise AppError("file_type", "Use repository-relative filenames ending in .sql.")
    return paths


def acquire(request):
    if isinstance(request, SQLRequest):
        file_index(request.files)
        verify_limits((item.content for item in request.files), files=len(request.files))
        return (
            [Source(path=item.path, content=item.content) for item in request.files],
            {},
            Counts(),
        )
    base = request.base_files or []
    head = request.head_files or []
    file_index(base)
    file_index(head)
    files = set(item.path for item in base + head)
    verify_limits([request.unified_diff, *(item.content for item in base + head)], files=len(files))
    records = parse_diff(request.unified_diff)
    if len(records) > MAX_FILES:
        raise AppError("file_limit", "Review at most 50 input files.", status_code=413)
    for side in ("base", "head"):
        names = [path for item in records if (path := getattr(item, side))]
        if len(set(names)) != len(names):
            raise AppError("duplicate_file", "A diff may list each file only once on each side.")
    sources, renames, ignored = diff_sources(records, request.base_files, request.head_files)
    return sources, renames, Counts(ignored_non_sql=ignored)


def unchanged_lines(source):
    rows = source_lines(source.content)
    index = 1
    for changed in source.changed_ranges:
        for number in range(index, changed.start_line):
            yield number, rows[number - 1]
        index = changed.end_line + 1
    for number in range(index, len(rows) + 1):
        yield number, rows[number - 1]


def match_unchanged_findings(before, head, sources, renames):
    base_sources = {source.path: source for source in sources if source.side == "base"}
    line_maps = {}
    for source in sources:
        if source.side != "head":
            continue
        base = base_sources.get(renames.get(source.path, source.path))
        if base is not None:
            line_maps[source.path] = {
                new_number: old_number
                for (old_number, old_row), (new_number, new_row) in zip(
                    unchanged_lines(base), unchanged_lines(source)
                )
                if old_row == new_row
            }

    def anchor(item, path, first, last):
        return (
            path,
            first,
            last,
            item.span.start_column,
            item.span.end_column,
            item._identity[1],
            item.rule_id,
            item.severity,
            item.status,
        )

    anchors = defaultdict(deque)
    for key, item in before.items():
        if item._identity and item.location_precision == "exact":
            anchors[anchor(item, item.file, item.span.start_line, item.span.end_line)].append(key)
    for item in head:
        if not item._identity or item.location_precision != "exact":
            continue
        mapping = line_maps.get(item.file, {})
        first = mapping.get(item.span.start_line)
        if first is None or any(
            mapping.get(line) != first + line - item.span.start_line
            for line in range(item.span.start_line, item.span.end_line + 1)
        ):
            continue
        last = first + item.span.end_line - item.span.start_line
        key = anchor(item, renames.get(item.file, item.file), first, last)
        if anchors.get(key):
            before.pop(anchors[key].popleft())
            item.diff_classification = "pre_existing"


def classify(base, head, statements, renames, partial, sources):
    unparsed = {
        (statement.source.side, statement.source.path)
        for statement in statements
        if statement.error
    }

    def changed_span(item, side):
        return any(
            statement.source.side == side
            and statement.source.path == item.file
            and statement.source.start_line <= item.span.start_line
            and any(
                region.start_line <= item.span.end_line and region.end_line >= item.span.start_line
                for region in statement.source.changed_ranges
            )
            for statement in statements
        )

    if partial:
        for item in [*base, *head]:
            item.diff_classification = "indeterminate"
        return [item for item in [*head, *base] if changed_span(item, item.source_side)]

    def direct_key(item, path):
        return (path, item._identity, item.status, item.severity)

    before = {direct_key(item, item.file): item for item in base}
    fingerprints = {}
    shifted = defaultdict(deque)
    moved = {old: new for new, old in renames.items()}
    match_unchanged_findings(before, head, sources, renames)
    for item in head:
        if item.diff_classification == "pre_existing":
            continue
        path = renames.get(item.file, item.file)
        key = direct_key(item, path)
        if key in before:
            item.diff_classification = "pre_existing"
            before.pop(key)
        else:
            item.diff_classification = "indeterminate"

    def relocated_key(item, path):
        if item._identity is None:
            return None
        key = (item.source_side, item.file, item.statement_index)
        signature = fingerprints.get(key)
        if signature is None:
            statement = next(
                (
                    candidate
                    for candidate in statements
                    if (candidate.source.side, candidate.source.path, candidate.index) == key
                ),
                None,
            )
            if statement is None or statement.ast is None:
                return None
            signature = canonical(statement.ast, statement.dialect)
            fingerprints[key] = signature
        scope, expression, occurrence, rule_id = item._identity
        return (
            path,
            signature,
            scope.partition("/")[2],
            expression,
            occurrence,
            rule_id,
            item.status,
            item.severity,
        )

    for key, item in before.items():
        if signature := relocated_key(item, item.file):
            shifted[signature].append(key)
    for item in head:
        if item.diff_classification == "pre_existing":
            continue
        path = renames.get(item.file, item.file)
        signature = relocated_key(item, path)
        if signature and shifted.get(signature):
            before.pop(shifted[signature].popleft())
            item.diff_classification = "pre_existing"
        elif ("base", path) not in unparsed and item.rule_id != "PARSE001":
            item.diff_classification = "introduced"

    for item in before.values():
        head_name = moved.get(item.file, item.file)
        if ("head", head_name) in unparsed or item.rule_id == "PARSE001":
            item.diff_classification = "indeterminate"
        else:
            item.diff_classification = "resolved"
    return [*head, *before.values()]


def suppression_for(finding, suppressions):
    today = datetime.now(UTC).date()
    for rule in suppressions:
        if (
            (not rule.rule_id or rule.rule_id == finding.rule_id)
            and (not rule.fingerprint or rule.fingerprint == finding.finding_id)
            and (not rule.file or rule.file == finding.file)
            and (not rule.statement_index or rule.statement_index == finding.statement_index)
            and (not rule.expires or rule.expires >= today)
        ):
            return rule
    return None


def gated(findings, coverage, threshold, is_diff):
    blocking = any(
        finding.origin == "deterministic"
        and finding.status == "confirmed"
        and ORDER[finding.severity] <= ORDER[threshold]
        and (not is_diff or finding.diff_classification == "introduced")
        for finding in findings
    )
    return "fail" if blocking else "incomplete" if coverage != "full" else "pass"


def evaluate_sources(
    sources, renames, counts, request, deadline, *, is_diff, partial, settings=None, transport=None
):
    verify_limits(item.content for item in sources)
    metadata = request.metadata or Metadata()
    if len(metadata.model_dump_json().encode()) > MAX_METADATA:
        raise AppError(
            "metadata_limit",
            "Use at most 256 KiB of schema and contract metadata.",
            status_code=413,
        )
    suppressions = request.suppressions.suppressions if request.suppressions else []
    if request.suppressions and len(request.suppressions.model_dump_json().encode()) > MAX_METADATA:
        raise AppError(
            "suppression_limit",
            "Use at most 256 KiB of suppression configuration.",
            status_code=413,
        )
    table_index = metadata_index(metadata, GlotDialect.get_or_raise(request.dialect))
    statements = parse_sources(sources, request.dialect, deadline)
    counts.files = len(
        {
            renames.get(source.path, source.path) if source.side == "head" else source.path
            for source in sources
        }
    )
    counts.statements = len(statements)
    counts.parsed_statements = sum(statement.ast is not None for statement in statements)
    enabled = set(request.enabled_rules or CATALOGUE)
    diagnostics = [Diagnostic(code="STATIC_REVIEW", message=LIMITATION)]
    if metadata.tables or metadata.contracts:
        diagnostics.append(
            Diagnostic(
                code="METADATA_ASSERTED",
                message="Schema and contracts are user-supplied assertions.",
            )
        )
    if partial:
        diagnostics.append(
            Diagnostic(
                code="FULL_CONTEXT_MISSING",
                message="Only supplied hunks were analysed. Provide complete base and head files for classification.",
            )
        )
    parsed_targets = {
        (statement.source.path, statement.index)
        for statement in statements
        if statement.source.side == "head" and statement.ast is not None
    }
    head_paths = {source.path for source in sources if source.side == "head"}
    for contract in metadata.contracts:
        if (
            contract.file in head_paths
            and (contract.file, contract.statement_index) not in parsed_targets
        ):
            diagnostics.append(
                Diagnostic(
                    code="CONTRACT_UNRESOLVED",
                    file=contract.file,
                    statement_index=contract.statement_index,
                    message="A contract could not be bound to a supported statement in the selected head source.",
                )
            )
    sides = {"base": [], "head": []}
    for statement in statements:
        remaining(deadline)
        findings, notes = run_rules(statement, metadata, enabled, table_index)
        sides[statement.source.side].extend(findings)
        diagnostics.extend(notes)

    gaps = any(
        item.code
        in {"PARSE001", "CONTRACT_UNRESOLVED", "SET_ARITY_UNKNOWN", "SET_ALIGNMENT_UNSUPPORTED"}
        for item in diagnostics
    )
    if partial:
        coverage = "partial"
    elif not counts.parsed_statements and not is_diff:
        coverage = "none"
        if not statements:
            diagnostics.append(
                Diagnostic(code="NO_STATEMENTS", message="Enter a supported SQL statement.")
            )
    elif gaps:
        coverage = "partial" if counts.parsed_statements else "none"
    else:
        coverage = "full"
    if is_diff and not statements and not partial:
        diagnostics.append(
            Diagnostic(code="NO_CHANGED_SQL", message="No reviewable SQL statements changed.")
        )
    findings = (
        classify(sides["base"], sides["head"], statements, renames, partial, sources)
        if is_diff
        else sides["head"]
    )
    provider = ProviderVerification(state="offline")
    if request.mode == "openai_compatible":
        additional, notes, provider = assist(
            statements, metadata, findings, deadline, is_diff, settings, transport
        )
        findings += additional
        diagnostics += notes
    active = []
    suppressed = []
    findings.sort(
        key=lambda item: (
            ORDER[item.severity],
            item.file,
            item.span.start_line,
            item.span.start_column,
            item.rule_id,
        )
    )
    for item in findings:
        rule = suppression_for(item, suppressions)
        if rule:
            item.suppression = rule
            suppressed.append(item)
        else:
            active.append(item)
    counts.findings = len(active)
    counts.suppressed = len(suppressed)
    remaining(deadline)
    return Review(
        review_id=secrets.token_urlsafe(22),
        mode=request.mode,
        dialect=request.dialect,
        coverage=coverage,
        diagnostics=diagnostics,
        findings=active,
        suppressed_findings=suppressed,
        gate=gated(active, coverage, request.fail_on, is_diff),
        source_manifest=sources,
        counts=counts,
        provider_verification=provider,
    )


def review(request: SQLRequest | DiffRequest, *, settings=None, transport=None):
    deadline = deadline_from_env()
    sources, renames, counts = acquire(request)
    is_diff = isinstance(request, DiffRequest)
    return evaluate_sources(
        sources,
        renames,
        counts,
        request,
        deadline,
        is_diff=is_diff,
        partial=is_diff and request.base_files is None,
        settings=settings,
        transport=transport,
    )


def review_git(repo: Path, base: str, head: str, request: ReviewRequest):
    deadline = deadline_from_env()
    sources, renames, counts = git_sources(repo, base, head, deadline)
    return evaluate_sources(
        sources, renames, counts, request, deadline, is_diff=True, partial=False
    )
