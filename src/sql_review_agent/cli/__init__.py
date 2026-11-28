from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml
from pydantic import ValidationError
from yaml.tokens import AliasToken, AnchorToken

from ..core.examples import EXAMPLE_PATHS, example
from ..core.models import (
    MAX_METADATA,
    MAX_SOURCE,
    VERSION,
    DiffRequest,
    FileInput,
    Metadata,
    ReviewRequest,
    SQLRequest,
    Suppressions,
)
from ..core.service import review, review_git
from ..errors import AppError
from ..exporters import json_report, markdown_report, sarif_report
from ..provider import Settings
from ..rules import CATALOGUE


def arguments():
    parser = argparse.ArgumentParser(
        prog="sql-review", description="Review SQL and local Git changes without executing SQL."
    )
    parser.add_argument("--version", action="version", version=VERSION)
    commands = parser.add_subparsers(dest="command", required=True)
    server = commands.add_parser("serve", help="Start the local browser app.")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8000)
    demo = commands.add_parser("demo", help="Run a bundled offline example.")
    demo.add_argument("--example", choices=EXAMPLE_PATHS, default="null")
    demo.add_argument("--format", choices=["markdown", "json", "sarif"], default="markdown")
    file = commands.add_parser("file", help="Review complete SQL files.")
    file.add_argument("files", nargs="+", metavar="SQL_FILE")
    file.add_argument("--path", help="A relative source label when reviewing exactly one file.")
    diff = commands.add_parser(
        "diff", help="Review a unified diff, optionally with complete snapshots."
    )
    diff.add_argument("diff")
    diff.add_argument("--base-dir", type=Path)
    diff.add_argument("--head-dir", type=Path)
    git = commands.add_parser(
        "git", help="Read and review SQL blobs between two local Git commits."
    )
    git.add_argument("--repo", type=Path, required=True)
    git.add_argument("--base", required=True)
    git.add_argument("--head", required=True)
    for command in (file, diff, git):
        command.add_argument("--dialect", choices=["postgres", "oracle", "trino"], required=True)
        command.add_argument(
            "--schema", type=Path, help="Optional versioned JSON metadata and contracts."
        )
        command.add_argument(
            "--config", type=Path, help="Explicit JSON or YAML suppression configuration."
        )
        command.add_argument("--mode", choices=["demo", "openai_compatible"])
        command.add_argument("--rule", action="append", choices=list(CATALOGUE), dest="rules")
        command.add_argument("--format", choices=["markdown", "json", "sarif"], default="markdown")
        command.add_argument(
            "--fail-on", choices=["error", "warning", "info", "none"], default="error"
        )
        command.add_argument(
            "--require-complete", action=argparse.BooleanOptionalAction, default=command is git
        )
    benchmark = commands.add_parser("evaluate", help="Run the installed deterministic benchmark.")
    benchmark.add_argument("--suite", choices=["all"], default="all")
    benchmark.add_argument("--output", type=Path)
    return parser


def read_text(path: Path, limit: int):
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError as exc:
        raise AppError("file_read", "A selected input file could not be read.") from exc
    if len(data) > limit:
        raise AppError(
            "source_limit", "A selected input file exceeds its size limit.", status_code=413
        )
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AppError("invalid_encoding", "Use valid UTF-8 for input files.") from exc


def suppression_config(explicit: Path | None, default_root: Path):
    if explicit is None:
        candidates = [
            default_root / key
            for key in (".sql-review.yml", ".sql-review.yaml", ".sql-review.json")
        ]
        existing = [item for item in candidates if item.is_file()]
        if len(existing) > 1:
            raise AppError(
                "suppression_configuration",
                "Choose exactly one suppression configuration with --config.",
            )
        if not existing:
            return None
        explicit = existing[0]
        if not explicit.resolve().is_relative_to(default_root.resolve()):
            raise AppError(
                "suppression_configuration",
                "The default suppression configuration must be within the selected directory.",
            )
    source = read_text(explicit, MAX_METADATA)
    if explicit.suffix.lower() == ".json":
        return Suppressions.model_validate_json(source)
    try:
        if any(isinstance(token, (AnchorToken, AliasToken)) for token in yaml.scan(source)):
            raise AppError("suppression_configuration", "YAML anchors and aliases are unsupported.")
        return Suppressions.model_validate(yaml.safe_load(source))
    except (yaml.YAMLError, RecursionError) as exc:
        raise AppError(
            "suppression_configuration", "Provide valid versioned suppression YAML or JSON."
        ) from exc


def output(report, format_):
    if format_ == "json":
        sys.stdout.write(json_report(report))
    elif format_ == "sarif":
        print(json.dumps(sarif_report(report), indent=2, ensure_ascii=False))
    else:
        sys.stdout.write(markdown_report(report))


def file_request(args, common):
    if args.path and len(args.files) != 1:
        raise AppError("source_path", "--path requires exactly one SQL file.")
    files = []
    size = 0
    if len(args.files) > 50:
        raise AppError("file_limit", "Review at most 50 SQL files.", status_code=413)
    for name in args.files:
        source = Path(name)
        relative_label = not source.is_absolute() and ".." not in source.parts
        path = args.path or (source.as_posix() if relative_label else source.name)
        content = read_text(source, MAX_SOURCE - size)
        size += len(content.encode("utf-8"))
        files.append(FileInput(path=path, content=content))
    return SQLRequest(files=files, **common)


def diff_request(args, common):
    from ..core.diff import is_sql, parse_diff

    if (args.base_dir is None) != (args.head_dir is None):
        raise AppError("snapshot_paths", "Provide both --base-dir and --head-dir, or neither.")
    diff = read_text(Path(args.diff), MAX_SOURCE)
    if args.base_dir is None:
        return DiffRequest(unified_diff=diff, **common)
    records = parse_diff(diff)
    if len(records) > 50:
        raise AppError("file_limit", "Review at most 50 changed SQL files.", status_code=413)
    size = len(diff.encode("utf-8"))
    a, b = [], []
    for record in records:
        if not (is_sql(record.base) or is_sql(record.head)):
            continue
        for path, directory, sequence in (
            (record.base, args.base_dir, a),
            (record.head, args.head_dir, b),
        ):
            if path is not None:
                root = directory.resolve()
                source = (root / path).resolve()
                if not source.is_relative_to(root):
                    raise AppError(
                        "snapshot_paths", "A snapshot file resolves outside the selected directory."
                    )
                content = read_text(source, MAX_SOURCE - size)
                size += len(content.encode("utf-8"))
                sequence.append(FileInput(path=path, content=content))
    return DiffRequest(unified_diff=diff, base_files=a, head_files=b, **common)


def main(argv=None):
    args = arguments().parse_args(argv)
    try:
        if args.command == "serve":
            import uvicorn

            uvicorn.run(
                "sql_review_agent.api:app", host=args.host, port=args.port, access_log=False
            )
            return 0
        if args.command == "evaluate":
            from ..evaluation import run_evaluation

            return run_evaluation(args.output)
        if args.command == "demo":
            output(review(example(args.example)), args.format)
            # The demonstration is successful even when its intentionally faulty SQL fails the gate.
            return 0

        root = args.repo if args.command == "git" else Path.cwd()
        common = {
            "dialect": args.dialect,
            "metadata": Metadata.model_validate_json(read_text(args.schema, MAX_METADATA))
            if args.schema
            else None,
            "mode": args.mode if args.mode else Settings.from_env().provider,
            "suppressions": suppression_config(args.config, root),
            "enabled_rules": args.rules,
            "fail_on": args.fail_on,
        }
        if args.command == "file":
            report = review(file_request(args, common))
        elif args.command == "diff":
            report = review(diff_request(args, common))
        else:
            report = review_git(args.repo, args.base, args.head, ReviewRequest(**common))
        output(report, args.format)
        if report.gate == "fail":
            return 1
        if report.gate == "incomplete" and args.require_complete:
            return 4
        return 0
    except ValidationError as exc:
        field = ".".join(str(part) for part in exc.errors(include_input=False)[0]["loc"])
        print(
            f"invalid_input: Check the input structure{f' at {field}' if field else ''}.",
            file=sys.stderr,
        )
        return 2
    except AppError as exc:
        print(f"{exc.code}: {exc.message}", file=sys.stderr)
        return 3 if exc.status_code >= 500 or exc.code.startswith("PROVIDER_") else 2
    except (OSError, ValueError):
        print("operation_error: The requested operation could not finish.", file=sys.stderr)
        return 3
