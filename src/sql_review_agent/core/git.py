from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from ..errors import AppError
from .diff import changed_ranges, is_sql
from .models import MAX_FILES, MAX_SOURCE, Counts, Source, display_path
from .source import remaining


def git_error(message):
    return AppError("git_input", message)


def read_git(repo, deadline, *args):
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    environment.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_NO_LAZY_FETCH="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_PROTOCOL_FROM_USER="0",
    )
    try:
        result = subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                "core.fsmonitor=false",
                "-c",
                "protocol.allow=never",
                "-c",
                "core.hooksPath=" + os.devnull,
                *args,
            ],
            env=environment,
            capture_output=True,
            timeout=min(remaining(deadline), 15),
            check=False,
        )
    except FileNotFoundError as exc:
        raise AppError("git_unavailable", "Git is unavailable.", status_code=503) from exc
    except subprocess.TimeoutExpired as exc:
        raise AppError(
            "git_timeout", "Git did not finish within the deadline.", status_code=504
        ) from exc
    if result.returncode:
        raise git_error(
            "Git could not read the selected repository or revision. Check both local revisions."
        )
    return result.stdout


def revision(repo, ref, deadline):
    if not ref or ref.startswith("-") or any(char in ref for char in "\n\r\x00"):
        raise git_error("Supply a local revision without leading dashes or control characters.")
    raw = read_git(repo, deadline, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
    oid = raw.decode("ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", oid):
        raise git_error("Git did not identify a commit.")
    return oid


def git_paths(repo, deadline, old, new):
    lines = read_git(
        repo,
        deadline,
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--find-renames",
        "--ignore-submodules=none",
        "--name-status",
        "-z",
        old,
        new,
        "--",
    ).split(b"\0")
    iterator = iter(lines)
    for raw in iterator:
        if not raw:
            break
        status = raw.decode("ascii")
        first = next(iterator)
        if status.startswith(("R", "C")):
            second = next(iterator)
            yield first, second
        elif status == "A":
            yield None, first
        elif status == "D":
            yield first, None
        else:
            yield first, first


def read_side(repo, deadline, rev, path, max_size):
    if path is None:
        return None, None
    name = path.decode("utf-8")
    listing = read_git(repo, deadline, "--literal-pathspecs", "ls-tree", "-z", rev, "--", name)
    mode, object_type, oid = listing.split(b"\t", 1)[0].split()
    if mode == b"120000":
        return "ignored_symlink", None
    if object_type == b"commit":
        return "ignored_submodule", None
    if object_type != b"blob":
        return "ignored_non_sql", None
    hash_ = oid.decode("ascii")
    if int(read_git(repo, deadline, "cat-file", "-s", hash_)) > max_size:
        raise AppError(
            "source_limit", "Changed SQL blobs exceed the 1 MiB input limit.", status_code=413
        )
    content = read_git(repo, deadline, "cat-file", "blob", hash_)
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return "ignored_binary", None
    if "\x00" in decoded:
        return "ignored_binary", None
    return None, decoded.replace("\r\n", "\n").replace("\r", "\n")


def git_sources(folder: Path, base: str, head: str, deadline: float):
    if not folder.is_dir():
        raise git_error("Choose an existing local Git repository directory.")
    repo = folder.resolve()
    git_dir = Path(read_git(repo, deadline, "rev-parse", "--absolute-git-dir").decode().strip())
    if not git_dir.is_relative_to(repo) or git_dir.is_symlink():
        raise git_error(
            "Select a self-contained local repository with its Git directory inside it."
        )
    object_dir = git_dir / "objects"
    if not object_dir.resolve().is_relative_to(repo) or any(
        (object_dir / "info" / name).exists() for name in ("alternates", "http-alternates")
    ):
        raise git_error("Repositories with external object stores are unsupported.")
    old, new = revision(repo, base, deadline), revision(repo, head, deadline)
    counters = Counts()
    sources = []
    renames = {}
    size = 0
    sql_count = 0
    for old_raw, new_raw in git_paths(repo, deadline, old, new):
        remaining(deadline)
        # Check slot types before names: submodules are commonly named without a SQL suffix.
        old_name = old_raw.decode("utf-8", errors="replace") if old_raw else None
        new_name = new_raw.decode("utf-8", errors="replace") if new_raw else None
        if not (is_sql(old_name) or is_sql(new_name)):
            status = None
            for rev, raw in ((old, old_raw), (new, new_raw)):
                if raw and b"\xef\xbf\xbd" not in raw:
                    path = raw.decode("utf-8", errors="replace")
                    listing = read_git(
                        repo, deadline, "--literal-pathspecs", "ls-tree", "-z", rev, "--", path
                    )
                    if listing.startswith(b"160000 "):
                        status = "ignored_submodule"
                        break
            counter = status or "ignored_non_sql"
            setattr(counters, counter, getattr(counters, counter) + 1)
            continue
        sql_count += 1
        if sql_count > MAX_FILES:
            raise AppError("file_limit", "Review at most 50 changed SQL files.", status_code=413)
        try:
            old_name = display_path(old_raw.decode("utf-8")) if old_raw else None
            new_name = display_path(new_raw.decode("utf-8")) if new_raw else None
        except (ValueError, UnicodeError) as exc:
            raise git_error("A changed SQL filename is not a safe UTF-8 display path.") from exc
        a_reason, previous = read_side(repo, deadline, old, old_raw, MAX_SOURCE - size)
        b_reason, current = read_side(repo, deadline, new, new_raw, MAX_SOURCE - size)
        ignore = a_reason or b_reason
        if ignore:
            setattr(counters, ignore, getattr(counters, ignore) + 1)
            continue
        size += sum(len(text.encode("utf-8")) for text in (previous, current) if text is not None)
        if size > MAX_SOURCE:
            raise AppError(
                "source_limit", "Changed SQL blobs exceed the 1 MiB input limit.", status_code=413
            )
        old_ranges, new_ranges = changed_ranges(previous or "", current or "")
        if is_sql(old_name):
            sources.append(
                Source(path=old_name, side="base", content=previous, changed_ranges=old_ranges)
            )
        if is_sql(new_name):
            sources.append(Source(path=new_name, content=current, changed_ranges=new_ranges))
        if is_sql(old_name) and is_sql(new_name):
            renames[new_name] = old_name
    return sources, renames, counters
