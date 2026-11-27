from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator

Dialect = Literal["postgres", "oracle", "trino"]
Mode = Literal["demo", "openai_compatible"]
Severity = Literal["error", "warning", "info"]
Status = Literal["confirmed", "risk", "insufficient_evidence"]
DiffClass = Literal["not_applicable", "introduced", "pre_existing", "resolved", "indeterminate"]
RuleID = Literal[
    "PARSE001",
    "NULL001",
    "NULL002",
    "JOIN001",
    "JOIN002",
    "DIV001",
    "SET001",
    "DML001",
    "SCOPE001",
    "SELECT001",
]
Threshold = Literal["error", "warning", "info", "none"]
VERSION = "0.1.0"
MAX_SOURCE = 1_048_576
MAX_METADATA = 262_144
MAX_LINES = 20_000
MAX_FILES = 50
MAX_STATEMENTS = 200


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def display_path(path: str) -> str:
    if (
        not path
        or len(path) > 500
        or any(unicodedata.category(char).startswith("C") for char in path)
    ):
        raise ValueError("Provide a nonempty relative filename without control characters.")
    path = path.replace("\\", "/")
    if path.startswith("/") or re.match(r"^[a-zA-Z]:", path):
        raise ValueError("Use repository-relative filenames.")
    segments = path.split("/")
    if ".." in segments:
        raise ValueError("Parent-directory components are not allowed.")
    normalized = "/".join(part for part in segments if part not in {"", "."})
    if not normalized:
        raise ValueError("Provide a relative filename.")
    return normalized


class FileInput(StrictModel):
    path: str
    content: str

    _path = field_validator("path")(display_path)

    @field_validator("content")
    @classmethod
    def normalize_text(cls, text: str) -> str:
        text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
        if "\x00" in text:
            raise ValueError("Use UTF-8 SQL text without NUL characters.")
        text.encode("utf-8")
        return text


class ColumnMetadata(StrictModel):
    type: Annotated[str, Field(min_length=1, max_length=150)] | None = None
    nullable: bool | None = None


class TableMetadata(StrictModel):
    columns: Annotated[dict[str, ColumnMetadata], Field(min_length=1, max_length=500)]
    unique_keys: Annotated[list[list[str]], Field(max_length=100)] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_keys(self):
        for key in self.unique_keys:
            if not key or len(set(key)) != len(key) or any(col not in self.columns for col in key):
                raise ValueError("Unique keys must name distinct declared columns.")
        return self


class MeasureGrain(StrictModel):
    source_alias: str
    measure_column: str
    key: Annotated[list[str], Field(min_length=1, max_length=30)]

    @field_validator("key")
    @classmethod
    def distinct(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("Measure grain key columns must be distinct.")
        return value


class Contract(StrictModel):
    id: Annotated[str, Field(min_length=1, max_length=100)]
    file: str
    statement_index: int = Field(default=1, ge=1, le=200)
    description: str = Field(default="", max_length=2000)
    preserve_unmatched_aliases: list[str] = Field(default_factory=list, max_length=50)
    measure_grains: list[MeasureGrain] = Field(default_factory=list, max_length=50)

    _path = field_validator("file")(display_path)


class Metadata(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    tables: dict[str, TableMetadata] = Field(default_factory=dict, max_length=100)
    contracts: list[Contract] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def distinct_contract_ids(self):
        if len({contract.id for contract in self.contracts}) != len(self.contracts):
            raise ValueError("Contract IDs must be unique.")
        return self


class SuppressionRule(StrictModel):
    rule_id: RuleID | None = None
    fingerprint: str | None = Field(default=None, pattern=r"^sr_[0-9a-f]{24}$")
    file: str | None = None
    statement_index: int | None = Field(default=None, ge=1, le=200)
    reason: str = Field(min_length=1, max_length=1000)
    expires: date | None = None

    @field_validator("file")
    @classmethod
    def normalize_file(cls, value):
        return display_path(value) if value is not None else None

    @field_validator("reason")
    @classmethod
    def reason_is_text(cls, value):
        if not value.strip():
            raise ValueError("A suppression needs a reason.")
        return value.strip()

    @model_validator(mode="after")
    def target(self):
        if self.rule_id is None and self.fingerprint is None:
            raise ValueError("A suppression needs a rule_id or fingerprint.")
        if self.statement_index is not None and self.file is None:
            raise ValueError("Statement scope also needs a file.")
        return self


class Suppressions(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    suppressions: list[SuppressionRule] = Field(default_factory=list, max_length=200)


class ReviewRequest(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    dialect: Dialect
    metadata: Metadata | None = None
    enabled_rules: Annotated[list[RuleID], Field(min_length=1, max_length=10)] | None = None
    mode: Mode = "demo"
    suppressions: Suppressions | None = None
    fail_on: Threshold = "error"


class SQLRequest(ReviewRequest):
    input_kind: Literal["sql"] = "sql"
    files: list[FileInput] = Field(min_length=1)


class DiffRequest(ReviewRequest):
    input_kind: Literal["diff"] = "diff"
    unified_diff: str = Field(min_length=1)
    base_files: list[FileInput] | None = None
    head_files: list[FileInput] | None = None

    @model_validator(mode="after")
    def paired_snapshots(self):
        if (self.base_files is None) != (self.head_files is None):
            raise ValueError("Supply both complete base and head files, or neither.")
        return self


Request = Annotated[SQLRequest | DiffRequest, Field(discriminator="input_kind")]


class Span(StrictModel):
    start_line: int = Field(ge=1)
    start_column: int = Field(ge=1)
    end_line: int = Field(ge=1)
    end_column: int = Field(ge=1)

    @model_validator(mode="after")
    def ordered(self):
        if (self.start_line, self.start_column) >= (self.end_line, self.end_column):
            raise ValueError("The exclusive end of a span must follow its start.")
        return self


class Evidence(StrictModel):
    kind: Literal["source", "metadata", "contract"]
    text: str
    span: Span | None = None
    reference: str | None = None


class PatchValidation(StrictModel):
    applies: bool
    syntax_valid: bool
    semantics_verified: Literal[False] = False
    message: str


class Finding(StrictModel):
    _identity: tuple[str, str, int, str] | None = PrivateAttr(default=None)

    schema_version: Literal["1.0"] = "1.0"
    finding_id: str
    dialect: Dialect
    rule_id: str
    file: str
    source_side: Literal["base", "head"] = "head"
    statement_index: int = Field(ge=1)
    span: Span
    location_precision: Literal["exact", "statement"]
    severity: Severity
    status: Status
    origin: Literal["deterministic", "llm"] = "deterministic"
    confidence: Literal["high", "medium", "low"]
    confidence_reason: str
    title: str
    explanation: str
    evidence: list[Evidence]
    assumptions: list[str] = Field(default_factory=list)
    suggested_tests: list[str] = Field(default_factory=list)
    patch: str | None = None
    patch_validation: PatchValidation | None = None
    diff_classification: DiffClass = "not_applicable"
    suppression: SuppressionRule | None = None


class Diagnostic(StrictModel):
    code: str
    message: str
    file: str | None = None
    statement_index: int | None = None
    span: Span | None = None


class Range(StrictModel):
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)


class Source(StrictModel):
    path: str
    side: Literal["base", "head"] = "head"
    complete: bool = True
    start_line: int = 1
    content: str
    changed_ranges: list[Range] = Field(default_factory=list)


class Counts(StrictModel):
    files: int = 0
    statements: int = 0
    parsed_statements: int = 0
    findings: int = 0
    suppressed: int = 0
    ignored_non_sql: int = 0
    ignored_binary: int = 0
    ignored_submodule: int = 0
    ignored_symlink: int = 0


class ProviderVerification(StrictModel):
    state: Literal["offline", "completed", "not_attempted"]
    model: str | None = None
    calls: int = 0


class Review(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    review_id: str
    mode: Mode
    dialect: Dialect
    coverage: Literal["full", "partial", "none"]
    diagnostics: list[Diagnostic]
    findings: list[Finding]
    suppressed_findings: list[Finding]
    gate: Literal["pass", "fail", "incomplete"]
    source_manifest: list[Source]
    counts: Counts
    provider_verification: ProviderVerification
