from __future__ import annotations

import codecs
import difflib
import re
from dataclasses import dataclass, field

from ..errors import AppError
from .models import FileInput, Range, Source, display_path

HEADER = re.compile(r"^@@ -([0-9]{1,9})(?:,([0-9]{1,9}))? \+([0-9]{1,9})(?:,([0-9]{1,9}))? @@")
NULL_PATH = "/dev/null"


def invalid(message="The unified diff is malformed or incomplete."):
    return AppError("invalid_diff", message)


def file_label(label: str, prefix: str, *, prefixed=True):
    label = label.split("\t", 1)[0].strip()
    if not label:
        raise invalid("Use repository-relative paths in pasted diff headers.")
    if label.startswith('"'):
        try:
            if not label.endswith('"') or len(label) < 2:
                raise ValueError
            label = codecs.escape_decode(label[1:-1].encode())[0].decode("utf-8")
        except (ValueError, UnicodeError) as exc:
            raise invalid("Use valid Git-quoted UTF-8 filenames.") from exc
    if label == NULL_PATH:
        return None
    if prefixed:
        label = label.removeprefix(prefix)
    try:
        return display_path(label)
    except ValueError as exc:
        raise invalid(str(exc)) from exc


@dataclass
class Hunk:
    base_start: int
    base_size: int
    head_start: int
    head_size: int
    rows: list[str] = field(default_factory=list)

    def offset(self, side):
        start, size = (
            (self.base_start, self.base_size)
            if side == "base"
            else (self.head_start, self.head_size)
        )
        return start - bool(size)

    def changed_lines(self, side):
        excluded, changed = ("+", "-") if side == "base" else ("-", "+")
        line = self.offset(side)
        for row in self.rows:
            if row[0] != excluded:
                line += 1
                if row[0] == changed:
                    yield line

    def snapshot(self, side: str, path: str) -> Source | None:
        begin = max(1, self.base_start if side == "base" else self.head_start)
        removed = "+" if side == "base" else "-"
        viewed = [row for row in self.rows if row[0] != removed]
        if not viewed:
            return None
        return Source(
            path=path,
            side=side,
            complete=False,
            start_line=begin,
            content="\n".join(row[1:] for row in viewed),
            changed_ranges=to_ranges(self.changed_lines(side)),
        )


@dataclass
class ChangedFile:
    base: str | None = None
    head: str | None = None
    hunks: list[Hunk] = field(default_factory=list)
    has_headers: bool = False


def to_ranges(lines) -> list[Range]:
    result: list[Range] = []
    for line in lines:
        if result and line <= result[-1].end_line + 1:
            result[-1].end_line = max(line, result[-1].end_line)
        else:
            result.append(Range(start_line=line, end_line=line))
    return result


def parse_diff(text: str) -> list[ChangedFile]:
    lines = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    records = []
    current = None
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        if line.startswith("diff --git "):
            current = ChangedFile()
            records.append(current)
        elif line.startswith("rename from ") or line.startswith("rename to "):
            if current is None:
                raise invalid()
            if line.startswith("rename from "):
                current.base = file_label(line[12:], "a/", prefixed=False)
            else:
                current.head = file_label(line[10:], "b/", prefixed=False)
        elif line.startswith("--- "):
            if current is None or current.has_headers:
                current = ChangedFile()
                records.append(current)
            current.base = file_label(line[4:], "a/")
            if index >= len(lines) or not lines[index].startswith("+++ "):
                raise invalid()
            current.head = file_label(lines[index][4:], "b/")
            current.has_headers = True
            index += 1
        elif line.startswith("@@ "):
            if current is None or not current.has_headers or not (match := HEADER.match(line)):
                raise invalid()
            a, b, c, d = match.groups()
            hunk = Hunk(int(a), int(b or 1), int(c), int(d or 1))
            if (hunk.base_size and hunk.base_start < 1) or (hunk.head_size and hunk.head_start < 1):
                raise invalid()
            if (current.base is None and hunk.base_size) or (
                current.head is None and hunk.head_size
            ):
                raise invalid("A /dev/null side of a diff cannot contain source lines.")
            if current.hunks:
                previous = current.hunks[-1]
                if (
                    hunk.offset("base") < previous.offset("base") + previous.base_size
                    or hunk.offset("head") < previous.offset("head") + previous.head_size
                ):
                    raise invalid("Diff hunks must be ordered and cannot overlap.")
            consumed_base = consumed_head = 0
            while consumed_base < hunk.base_size or consumed_head < hunk.head_size:
                if index >= len(lines):
                    raise invalid()
                row = lines[index]
                index += 1
                if row.startswith("\\ No newline at end of file"):
                    continue
                if not row or row[0] not in {" ", "-", "+"}:
                    raise invalid()
                consumed_base += row[0] in {" ", "-"}
                consumed_head += row[0] in {" ", "+"}
                if consumed_base > hunk.base_size or consumed_head > hunk.head_size:
                    raise invalid("A hunk's displayed line counts do not match its header.")
                hunk.rows.append(row)
            if all(row[0] == " " for row in hunk.rows):
                raise invalid("Each diff hunk needs at least one added or removed line.")
            current.hunks.append(hunk)
        elif line.startswith(("Binary files ", "GIT binary patch")):
            raise invalid("Pasted binary diffs are unsupported. Provide SQL text or a text diff.")
        elif line and not line.startswith(
            (
                "index ",
                "new file mode ",
                "deleted file mode ",
                "old mode ",
                "new mode ",
                "similarity index ",
                "dissimilarity index ",
                "\\ No newline at end of file",
            )
        ):
            raise invalid()
    if not records or any(not (record.base or record.head) for record in records):
        raise invalid("Include unified diff file headers and their SQL changes.")
    for record in records:
        if not record.hunks and not (record.base and record.head and record.base != record.head):
            raise invalid("Include at least one changed hunk or a complete rename.")
    return records


def is_sql(path: str | None) -> bool:
    return bool(path and path.casefold().endswith(".sql"))


def source_lines(text: str) -> list[str]:
    lines = text.split("\n")
    return lines[:-1] if lines[-1] == "" else lines


def changed_ranges(old: str, new: str) -> tuple[list[Range], list[Range]]:
    matcher = difflib.SequenceMatcher(a=source_lines(old), b=source_lines(new), autojunk=True)
    base_lines, head_lines = [], []
    for tag, a, b, c, d in matcher.get_opcodes():
        if tag != "equal":
            base_lines.extend(range(a + 1, b + 1))
            head_lines.extend(range(c + 1, d + 1))
    return to_ranges(base_lines), to_ranges(head_lines)


def verify_pair(record: ChangedFile, old, new):
    old_lines, new_lines = source_lines(old), source_lines(new)
    previous_old, previous_new = 0, 0
    for hunk in record.hunks:
        a = hunk.offset("base")
        c = hunk.offset("head")
        old_rows = [row[1:] for row in hunk.rows if row[0] != "+"]
        new_rows = [row[1:] for row in hunk.rows if row[0] != "-"]
        if (
            a < previous_old
            or c < previous_new
            or a > len(old_lines)
            or c > len(new_lines)
            or old_lines[previous_old:a] != new_lines[previous_new:c]
            or old_lines[a : a + len(old_rows)] != old_rows
            or new_lines[c : c + len(new_rows)] != new_rows
        ):
            raise invalid(
                "The supplied snapshots do not agree with the diff's hunk context and changes."
            )
        previous_old, previous_new = a + len(old_rows), c + len(new_rows)
    if old_lines[previous_old:] != new_lines[previous_new:]:
        raise invalid("The complete snapshots differ outside the supplied hunks.")


def index_snapshots(files, expected_paths):
    by_name = {}
    for path in expected_paths:
        by_name.setdefault(path.rsplit("/", 1)[-1], []).append(path)
    result = {}
    for file in files or []:
        path = file.path
        if path not in expected_paths and "/" not in path:
            matches = by_name.get(path, [])
            if len(matches) > 1:
                raise invalid(
                    "Snapshot filenames shared by multiple files need their full relative paths."
                )
            if matches:
                path = matches[0]
        if path in result:
            raise invalid("Multiple snapshots refer to the same changed SQL file.")
        result[path] = file.content
    return result


def diff_sources(records, base_files: list[FileInput] | None, head_files: list[FileInput] | None):
    complete = base_files is not None
    sql_records = [record for record in records if is_sql(record.base) or is_sql(record.head)]
    base = index_snapshots(base_files, {record.base for record in sql_records if record.base})
    head = index_snapshots(head_files, {record.head for record in sql_records if record.head})
    sources = []
    renames = {}
    for record in sql_records:
        if record.base and record.head:
            renames[record.head] = record.base
        if not complete:
            for hunk in record.hunks:
                for side, path in (("base", record.base), ("head", record.head)):
                    if is_sql(path) and (source := hunk.snapshot(side, path)):
                        sources.append(source)
            continue
        if (
            record.base is not None
            and record.base not in base
            or record.head is not None
            and record.head not in head
        ):
            raise invalid(
                "Provide complete snapshots for every changed SQL file on each existing side."
            )
        old = base.pop(record.base, "")
        new = head.pop(record.head, "")
        verify_pair(record, old, new)
        if is_sql(record.base):
            sources.append(
                Source(
                    path=record.base,
                    side="base",
                    content=old,
                    changed_ranges=to_ranges(
                        line for hunk in record.hunks for line in hunk.changed_lines("base")
                    ),
                )
            )
        if is_sql(record.head):
            sources.append(
                Source(
                    path=record.head,
                    content=new,
                    changed_ranges=to_ranges(
                        line for hunk in record.hunks for line in hunk.changed_lines("head")
                    ),
                )
            )
    if base or head:
        raise invalid("A supplied snapshot does not correspond to a changed SQL file.")
    return sources, renames, len(records) - len(sql_records)
