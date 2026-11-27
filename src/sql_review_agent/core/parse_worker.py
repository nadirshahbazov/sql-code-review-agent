"""Small disposable parser process. Input and output contain JSON only."""

import json
import logging
import sys
from collections import deque

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from .models import MAX_STATEMENTS

logging.disable(logging.CRITICAL)

SUPPORTED = (exp.Select, exp.Union, exp.Update, exp.Delete)


def parse_jobs(jobs, dialect):
    output = []
    count = 0
    for job in jobs:
        sql = job["content"]
        try:
            tokens = sqlglot.tokenize(sql, read=dialect)
        except (SqlglotError, RecursionError):
            count += 1
            output.append(
                [{"start": 0, "end": len(sql), "error": "The tokenizer could not read this SQL."}]
            )
            continue

        statement_chunks = []
        chunk = []
        for token in tokens:
            if token.token_type.name == "SEMICOLON":
                if chunk:
                    statement_chunks.append(chunk)
                chunk = []
            else:
                chunk.append(token)
        if chunk:
            statement_chunks.append(chunk)
        count += len(statement_chunks)
        if count > MAX_STATEMENTS:
            return {"limit": "A review supports at most 200 statements across both snapshots."}

        statements = []
        for chunk in statement_chunks:
            start = chunk[0].start
            end = chunk[-1].end + 1
            item = {"start": start, "end": end}
            statements.append(item)
            segment = sql[start:end]
            leading = [token.text.upper() for token in chunk[:5]]
            if leading[0] in {"BEGIN", "DECLARE"} or (
                leading[0] == "CREATE"
                and any(
                    word in {"FUNCTION", "PROCEDURE", "TRIGGER", "PACKAGE"} for word in leading[1:]
                )
            ):
                item["end"] = len(sql)
                item["error"] = "Procedural SQL is outside supported static review."
                break
            depth = 0
            max_depth = 0
            for token in chunk:
                if token.token_type.name == "L_PAREN":
                    depth += 1
                    max_depth = max(depth, max_depth)
                elif token.token_type.name == "R_PAREN":
                    depth -= 1
            if max_depth > 75 or len(chunk) > 24_000:
                item["error"] = "This statement exceeds the parser's nesting or token limit."
                continue
            try:
                prefix = "SELECT 1 " if job["hunk"] and leading[0] == "WHERE" else ""
                result = sqlglot.parse_one(prefix + segment, read=dialect)
                if not isinstance(result, SUPPORTED):
                    item["error"] = "This statement type is outside supported static review."
                    continue
                # SQLGlot accepts vendor commands as opaque Command nodes.
                if result.find(exp.Command) or result.find(exp.Placeholder) and job["hunk"]:
                    item["error"] = "An opaque construct prevents supported static review."
                    continue
                queue = deque([(result, 1)])
                nodes = 0
                while queue:
                    node, level = queue.popleft()
                    nodes += 1
                    if nodes > 12_000 or level > 100:
                        raise ValueError
                    if prefix and "start" in node.meta:
                        if node.meta["start"] < len(prefix):
                            node.meta.clear()
                        else:
                            node.meta["start"] -= len(prefix)
                            node.meta["end"] -= len(prefix)
                    queue.extend((child, level + 1) for child in node.iter_expressions())
                item["ast"] = result.dump()
                item["tokens"] = [
                    [token.token_type.name, token.text, token.start, token.end]
                    for token in sqlglot.tokenize(segment, read=dialect)
                ]
            except (SqlglotError, RecursionError, ValueError):
                item["error"] = (
                    "SQL could not be parsed in the selected dialect and supported scope."
                )
        output.append(statements)
    return {"jobs": output}


def main():
    request = json.load(sys.stdin)
    try:
        import resource
    except ImportError:
        resource = None
    if resource:
        for limit, value in ((resource.RLIMIT_CPU, 20), (resource.RLIMIT_AS, 512 * 1024 * 1024)):
            _, hard = resource.getrlimit(limit)
            if hard != resource.RLIM_INFINITY:
                value = min(value, hard)
            resource.setrlimit(limit, (value, value))
    json.dump(parse_jobs(request["jobs"], request["dialect"]), sys.stdout, separators=(",", ":"))


if __name__ == "__main__":
    main()
