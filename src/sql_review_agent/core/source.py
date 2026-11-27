from __future__ import annotations

import bisect
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from ..errors import AppError
from .models import Dialect, Source, Span


def remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise AppError("review_timeout", "The overall review deadline expired.", status_code=504)
    return seconds


@dataclass
class Statement:
    source: Source
    index: int
    start: int
    end: int
    dialect: Dialect
    line_offsets: list[int]
    ast: exp.Expression | None = None
    error: str | None = None
    tokens: list[list] = field(default_factory=list)

    def coordinate(self, offset):
        line = bisect.bisect_right(self.line_offsets, offset) - 1
        return line + self.source.start_line, offset - self.line_offsets[line] + 1

    def span(self, start, end) -> Span:
        first = self.coordinate(start)
        last = self.coordinate(end)
        return Span(
            start_line=first[0], start_column=first[1], end_line=last[0], end_column=last[1]
        )

    def locate(self, node: exp.Expression) -> tuple[Span, str, bool]:
        fallback = (
            self.span(self.start, self.end),
            self.source.content[self.start : self.end],
            False,
        )
        if node is self.ast:
            return fallback[0], fallback[1], True
        if not self.tokens:
            return fallback
        positions = [child.meta["start"] for child in node.walk() if "start" in child.meta]
        if not positions:
            return fallback
        try:
            needle = [
                token_key(t.token_type.name, t.text)
                for t in sqlglot.tokenize(canonical(node, self.dialect), read=self.dialect)
            ]
        except (SqlglotError, RecursionError):
            return fallback
        if not needle:
            return fallback
        starts = [token[2] for token in self.tokens]
        anchor = bisect.bisect_right(starts, min(positions)) - 1
        low = max(0, anchor - len(needle) + 1)
        for i in range(low, anchor + 1):
            window = self.tokens[i : i + len(needle)]
            if not window or window[-1][3] < max(positions):
                continue
            if [token_key(token[0], token[1]) for token in window] == needle:
                begin = self.start + window[0][2]
                end = self.start + window[-1][3] + 1
                return self.span(begin, end), self.source.content[begin:end], True
        return fallback


def token_key(kind, text):
    if kind in {"STRING", "IDENTIFIER", "NUMBER"}:
        return kind, text
    if kind in {"NEQ", "EQ"}:
        return kind, ""
    return kind, text.casefold()


def canonical(node, dialect):
    return node.sql(dialect=dialect, comments=False)


def parse_sources(sources: list[Source], dialect: Dialect, deadline: float) -> list[Statement]:
    if not sources:
        return []
    request = {
        "dialect": dialect,
        "jobs": [{"content": source.content, "hunk": not source.complete} for source in sources],
    }
    try:
        result = subprocess.run(
            [sys.executable, "-m", "sql_review_agent.core.parse_worker"],
            input=json.dumps(request),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={
                key: value
                for key, value in os.environ.items()
                if not key.startswith("LLM_") and key != "OPENAI_API_KEY"
            },
            timeout=min(remaining(deadline), 25),
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise AppError(
            "parse_timeout", "Static SQL parsing exceeded its deadline.", status_code=504
        ) from error
    if result.returncode:
        raise AppError(
            "parser_limit",
            "Static SQL parsing exceeded its resource limit or could not start.",
            status_code=422,
        )
    decoded = json.loads(result.stdout)
    if "limit" in decoded:
        raise AppError("statement_limit", decoded["limit"], status_code=413)
    statements = []
    for source, items in zip(sources, decoded["jobs"], strict=True):
        line_offsets = [0, *(i + 1 for i, char in enumerate(source.content) if char == "\n")]
        for index, item in enumerate(items, 1):
            if item["start"] == item["end"]:
                continue
            statements.append(
                Statement(
                    source=source,
                    index=index,
                    dialect=dialect,
                    line_offsets=line_offsets,
                    start=item["start"],
                    end=item["end"],
                    ast=exp.Expression.load(item["ast"]) if "ast" in item else None,
                    tokens=item.get("tokens", []),
                    error=item.get("error"),
                )
            )
    return statements


def exact_span_text(source: Source, span: Span) -> str | None:
    lines = source.content.split("\n")
    start = span.start_line - source.start_line
    end = span.end_line - source.start_line
    if start < 0 or end >= len(lines):
        return None
    first_column = span.start_column - 1
    last_column = span.end_column - 1
    if first_column > len(lines[start]) or last_column > len(lines[end]):
        return None
    if start == end:
        return lines[start][first_column:last_column] or None
    selected = lines[start : end + 1]
    selected[0] = selected[0][first_column:]
    selected[-1] = selected[-1][:last_column]
    return "\n".join(selected)
