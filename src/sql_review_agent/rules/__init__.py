from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sqlglot import Dialect as GlotDialect
from sqlglot import exp

from ..core.models import Diagnostic, Evidence, Finding, Metadata, TableMetadata
from ..core.source import Statement, canonical
from ..errors import AppError

CATALOGUE = {
    "PARSE001": ("Unchecked statement", "error"),
    "NULL001": ("Comparison to NULL", "error"),
    "NULL002": ("NOT IN and unknown truth values", "warning"),
    "JOIN001": ("Null-rejecting outer-join filter", "warning"),
    "JOIN002": ("Join may repeat a contracted measure", "warning"),
    "DIV001": ("Division and zero denominator", "warning"),
    "SET001": ("UNION projection arity mismatch", "error"),
    "DML001": ("Modification without WHERE", "warning"),
    "SCOPE001": ("Ambiguous column", "error"),
    "SELECT001": ("Wildcard projection", "info"),
}

COMPARISONS = (exp.EQ, exp.NEQ, exp.LT, exp.LTE, exp.GT, exp.GTE)
NUMERIC_PREFIXES = (
    "int",
    "bigint",
    "smallint",
    "tinyint",
    "decimal",
    "numeric",
    "number",
    "real",
    "float",
    "double",
)


def fingerprint(dialect, expression, file, occurrence, rule_id, scope):
    data = {
        "dialect": dialect,
        "expression": expression,
        "file": file,
        "occurrence": occurrence,
        "rule_id": rule_id,
        "scope": scope,
    }
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sr_" + hashlib.sha256(encoded.encode()).hexdigest()[:24]


def unwrap(node):
    while isinstance(node, exp.Paren):
        node = node.this
    return node


def terms(node):
    node = unwrap(node)
    if isinstance(node, exp.And):
        yield from terms(node.this)
        yield from terms(node.expression)
    elif node is not None:
        yield node


def nearest(node, types):
    return next((parent for parent in ancestors(node) if isinstance(parent, types)), None)


def ancestors(node):
    parent = node.parent
    while parent is not None:
        yield parent
        parent = parent.parent


def number(node):
    node = unwrap(node)
    if isinstance(node, exp.Neg):
        inner = number(node.this)
        return -inner if inner is not None else None
    if isinstance(node, exp.Literal) and not node.is_string:
        try:
            return Decimal(node.this)
        except InvalidOperation:
            return None
    return None


@dataclass
class Table:
    alias: str
    key: str
    metadata: TableMetadata | None
    nullable_side: bool = False


def identifier_name(dialect, identifier):
    if isinstance(identifier, exp.Identifier):
        return dialect.normalize_identifier(identifier.copy()).name
    return ""


def metadata_name(dialect, key):
    quoted = len(key) >= 2 and key[0] == key[-1] == '"'
    raw = key[1:-1].replace('""', '"') if quoted else key
    return identifier_name(dialect, exp.to_identifier(raw, quoted=quoted))


def metadata_index(metadata, dialect):
    indexes = {}
    for name, table in metadata.tables.items():
        parts = re.findall(r'"(?:[^"]|"")*"|[^".]+', name)
        if not parts or ".".join(parts) != name:
            raise AppError(
                "metadata_identifier", "Use valid SQL identifier paths for metadata tables."
            )
        key = tuple(metadata_name(dialect, part) for part in parts)
        columns = {metadata_name(dialect, column) for column in table.columns}
        if key in indexes or len(columns) != len(table.columns):
            raise AppError(
                "metadata_identifier",
                "Metadata has multiple declarations for the same dialect-folded identifier.",
            )
        indexes[key] = (name, table)
    return indexes


class Context:
    def __init__(self, statement: Statement, metadata: Metadata, enabled, table_index):
        self.statement = statement
        self.dialect = statement.dialect
        self.gl = GlotDialect.get_or_raise(self.dialect)
        self.metadata = metadata
        self.enabled = enabled
        self.findings = []
        self.diagnostics = []
        self.selects = (
            {id(node): n for n, node in enumerate(statement.ast.find_all(exp.Select), 1)}
            if statement.ast
            else {}
        )
        self.seen = defaultdict(int)
        self.table_index = table_index
        self.contracts = []
        self.scope_cache = {}

    def identifier(self, identifier):
        return identifier_name(self.gl, identifier)

    def metadata_name(self, key):
        return metadata_name(self.gl, key)

    def column_metadata(self, table, key):
        if table and table.metadata:
            for name, value in table.metadata.columns.items():
                if self.metadata_name(name) == key:
                    return name, value
        return None, None

    def tables(self, select):
        if id(select) not in self.scope_cache:
            self.scope_cache[id(select)] = self.build_scope(select)
        return self.scope_cache[id(select)]

    def build_scope(self, select):
        tables = {}
        seen_ctes = set()
        for query in [select, *ancestors(select)]:
            with_ = query.args.get("with_")
            if with_:
                seen_ctes.update(
                    self.identifier(cte.args["alias"].this) for cte in with_.expressions
                )

        from_ = select.args.get("from_")
        sources = [(from_.this, "")] if from_ and from_.this else []
        sources.extend((join.this, join.side) for join in select.args.get("joins") or [])
        for source, side in sources:
            if side in {"RIGHT", "FULL"}:
                for value in tables.values():
                    value.nullable_side = True
            alias = source.args.get("alias") if source else None
            label = self.identifier(alias.this) if alias else ""
            info = ("", None)
            if isinstance(source, exp.Table):
                label = label or self.identifier(source.this)
                parts = tuple(self.identifier(part) for part in source.parts)
                if parts and (len(parts) > 1 or parts[0] not in seen_ctes):
                    info = self.table_index.get(parts, ("", None))
            # An unknown derived source must stop proofs of unqualified binding.
            if not label or label in tables:
                label = f"#{len(tables)}"
                info = ("", None)
            tables[label] = Table(label, *info, nullable_side=side in {"LEFT", "FULL"})
        return tables

    def column_table(self, column, select):
        if not isinstance(column, exp.Column) or not select:
            return None
        tables = self.tables(select)
        if column.table:
            return tables.get(self.identifier(column.args.get("table")))
        if any(table.metadata is None for table in tables.values()):
            return None
        name = self.identifier(column.this)
        owners = [table for table in tables.values() if self.column_metadata(table, name)[1]]
        return owners[0] if len(owners) == 1 else None

    def column(self, column, select):
        table = self.column_table(column, select)
        if table is None:
            return table, None, None
        name, metadata = self.column_metadata(table, self.identifier(column.this))
        return table, name, metadata

    def col_evidence(self, table, column, field_name=None):
        suffix = f".{field_name}" if field_name else ""
        reference = f"tables.{table.key}.columns.{column}{suffix}"
        return Evidence(
            kind="metadata", text="User-supplied schema assertion.", reference=reference
        )

    def scope(self, node):
        base = f"statement:{self.statement.index}"
        if not self.statement.source.complete:
            base = f"hunk:{self.statement.source.start_line}:{base}"
        query = node if isinstance(node, exp.Select) else nearest(node, exp.Select)
        if query is None or query is self.statement.ast:
            return base
        return f"{base}/select:{self.selects[id(query)]}"

    def emit(
        self,
        rule,
        node,
        explanation,
        test,
        *,
        status="risk",
        severity=None,
        title=None,
        reason=None,
        evidence=(),
        assumptions=(),
    ):
        if rule not in self.enabled:
            return
        statement = self.statement
        span, text, exact = (
            statement.locate(node)
            if node is not None
            else (
                statement.span(statement.start, statement.end),
                statement.source.content[statement.start : statement.end],
                False,
            )
        )
        expression = canonical(node, self.dialect) if node is not None else "unchecked"
        scope = self.scope(node) if node is not None else f"statement:{statement.index}"
        key = (scope, rule, expression)
        self.seen[key] += 1
        finding_id = fingerprint(
            self.dialect, expression, statement.source.path, self.seen[key], rule, scope
        )
        confidence = {"confirmed": "high", "risk": "medium", "insufficient_evidence": "low"}[status]
        item = Finding(
            finding_id=finding_id,
            rule_id=rule,
            file=statement.source.path,
            source_side=statement.source.side,
            dialect=self.dialect,
            statement_index=statement.index,
            span=span,
            location_precision="exact" if exact else "statement",
            severity=severity or CATALOGUE[rule][1],
            status=status,
            confidence=confidence,
            confidence_reason=reason or "The selected rule matched supported parsed syntax.",
            title=title or CATALOGUE[rule][0],
            explanation=explanation,
            evidence=[Evidence(kind="source", text=text, span=span), *evidence],
            assumptions=list(assumptions),
            suggested_tests=[test],
        )
        item._identity = (scope, expression, self.seen[key], rule)
        self.findings.append(item)

    def diagnostic(self, code, message):
        statement = self.statement
        self.diagnostics.append(
            Diagnostic(
                code=code,
                message=message,
                file=statement.source.path,
                statement_index=statement.index,
                span=statement.span(statement.start, statement.end),
            )
        )

    def bind_contracts(self):
        statement = self.statement
        for contract in self.metadata.contracts:
            if (
                contract.file != statement.source.path
                or contract.statement_index != statement.index
            ):
                continue
            if not statement.source.complete or not isinstance(statement.ast, exp.Select):
                self.diagnostic(
                    "CONTRACT_UNRESOLVED", "A contract could not be bound to a complete SELECT."
                )
                continue
            tables = self.tables(statement.ast)
            aliases = {self.metadata_name(alias) for alias in contract.preserve_unmatched_aliases}
            if not aliases <= tables.keys():
                self.diagnostic(
                    "CONTRACT_UNRESOLVED", "A preservation contract refers to an unknown alias."
                )
                aliases = set()
            grains = []
            for grain in contract.measure_grains:
                alias = self.metadata_name(grain.source_alias)
                measure = self.metadata_name(grain.measure_column)
                key = [self.metadata_name(col) for col in grain.key]
                table = tables.get(alias)
                if not all(
                    self.column_metadata(table, col)[1] is not None for col in [measure, *key]
                ):
                    self.diagnostic(
                        "CONTRACT_UNRESOLVED",
                        "A measure-grain contract refers to an unknown alias or column.",
                    )
                else:
                    grains.append((alias, measure, key))
            self.contracts.append((contract, aliases, grains))


def null_comparison(ctx, node):
    if not (
        isinstance(unwrap(node.this), exp.Null) or isinstance(unwrap(node.expression), exp.Null)
    ):
        return
    is_equal = isinstance(node, exp.EQ)
    other = node.expression if isinstance(unwrap(node.this), exp.Null) else node.this
    ctx.emit(
        "NULL001",
        node,
        f"This {'equality' if is_equal else 'inequality'} predicate does not test whether "
        f"{canonical(other, ctx.dialect)} is null.",
        f"Include one null {other.name or 'value'} and one non-null {other.name or 'value'}.",
        status="confirmed",
        title=("Equality" if is_equal else "Inequality") + " comparison to NULL",
        reason="The parsed predicate compares a column directly to a NULL literal."
        if isinstance(other, exp.Column)
        else "One operand is a literal NULL.",
    )


def comparable_column(a, b, ctx):
    return (
        isinstance(a, exp.Column)
        and isinstance(b, exp.Column)
        and ctx.identifier(a.this) == ctx.identifier(b.this)
        and (
            ctx.identifier(a.args.get("table")) == ctx.identifier(b.args.get("table"))
            or (
                (not a.table or not b.table)
                and ctx.column_table(a, nearest(a, exp.Select)) is not None
                and ctx.column_table(a, nearest(a, exp.Select))
                is ctx.column_table(b, nearest(b, exp.Select))
            )
        )
    )


def nonnull_operand(node):
    node = unwrap(node)
    negated = isinstance(node, exp.Not)
    condition = unwrap(node.this) if negated else node
    if (
        isinstance(condition, exp.Is)
        and isinstance(unwrap(condition.expression), exp.Null)
        and negated != bool(condition.args.get("negate"))
    ):
        return unwrap(condition.this)
    return None


def null_guard(node, value, ctx):
    return comparable_column(nonnull_operand(node), value, ctx)


def not_in(ctx, node):
    inner = unwrap(node.this)
    if not isinstance(inner, exp.In):
        return
    lhs = unwrap(inner.this)
    scope = nearest(inner, exp.Select)
    effects = []
    references = []
    unknown = []
    rhs_nonempty = bool(inner.expressions or inner.args.get("query"))
    if any(isinstance(unwrap(item), exp.Null) for item in inner.expressions):
        effects.append("The list contains NULL. An unmatched non-null input can yield UNKNOWN.")
    elif any(isinstance(unwrap(item), exp.Column) for item in inner.expressions):
        unknown.append("List expressions may be nullable; no null occurrence was established.")
    query = inner.args.get("query")
    if (
        isinstance(query, exp.Subquery)
        and isinstance(query.this, exp.Select)
        and len(query.this.expressions) == 1
    ):
        selection = query.this.expressions[0]
        projection = unwrap(selection.this if isinstance(selection, exp.Alias) else selection)
        where = query.this.args.get("where")
        guarded = any(
            null_guard(term, projection, ctx) for term in terms(where.this if where else None)
        )
        table, name, column = ctx.column(projection, query.this)
        if isinstance(projection, exp.Null):
            effects.append("Any row returned by this subquery projects literal NULL.")
        elif guarded or isinstance(projection, exp.Literal):
            pass
        elif table and (table.nullable_side or column and column.nullable is True):
            effects.append(
                "The subquery projection may be NULL. An unmatched input can yield UNKNOWN."
            )
            if column and column.nullable is True:
                references.append(ctx.col_evidence(table, name, "nullable"))
        elif column is None or column.nullable is not False:
            unknown.append(
                "Subquery-result nullability is unknown. No NULL occurrence was established."
            )
    elif query:
        unknown.append("Subquery-result nullability could not be resolved in this scope.")

    where = scope.args.get("where") if scope else None
    lhs_guard = any(null_guard(term, lhs, ctx) for term in terms(where.this if where else None))
    table, name, column = ctx.column(lhs, scope)
    nullable_lhs = (
        isinstance(lhs, exp.Null)
        or table
        and (table.nullable_side or column and column.nullable is True)
    )
    if rhs_nonempty and nullable_lhs and not lhs_guard:
        effects.append(
            "A NULL left operand separately yields UNKNOWN when the right side is nonempty."
        )
        if table and column and column.nullable is True:
            references.append(ctx.col_evidence(table, name, "nullable"))
    if effects or unknown:
        ctx.emit(
            "NULL002",
            node,
            " ".join(effects + unknown),
            "Check null, matching and unmatched inputs with both empty and nonempty right sides.",
            status="risk" if effects else "insufficient_evidence",
            reason="Three-valued logic; row values and data distribution are unverified.",
            evidence=references,
        )


def rejects_null(term, nullable_alias, ctx):
    if isinstance(term, COMPARISONS):
        operands = [unwrap(term.this), unwrap(term.expression)]
        return all(
            isinstance(node, (exp.Column, exp.Literal, exp.Null, exp.Boolean)) for node in operands
        ) and any(
            isinstance(node, exp.Column)
            and ctx.identifier(node.args.get("table")) == nullable_alias
            for node in operands
        )
    column = nonnull_operand(term)
    return (
        isinstance(column, exp.Column)
        and ctx.identifier(column.args.get("table")) == nullable_alias
    )


def alias_for(source, ctx):
    alias = source.args.get("alias")
    return ctx.identifier(alias.this if alias else source.this)


def join_filters(ctx, select):
    where = select.args.get("where")
    from_ = select.args.get("from_")
    joins = select.args.get("joins") or []
    if not where or not from_ or any(join.side in {"FULL", "RIGHT"} for join in joins):
        return
    preserved = {alias_for(from_.this, ctx)}
    for join in joins:
        alias = alias_for(join.this, ctx)
        if join.side == "LEFT" and alias:
            contracts = [
                (contract, keys & preserved)
                for contract, keys, _ in ctx.contracts
                if select is ctx.statement.ast and keys & preserved
            ]
            references = [
                Evidence(
                    kind="contract",
                    reference=f"contracts.{c.id}.preserve_unmatched_aliases",
                    text=f"Preserve unmatched rows for {', '.join(sorted(keys))}.",
                )
                for c, keys in contracts
            ]
            for condition in terms(where.this):
                if not rejects_null(condition, alias, ctx):
                    continue
                ctx.emit(
                    "JOIN001",
                    condition,
                    f"This WHERE predicate removes null-extended rows from {alias}."
                    + (
                        " That contradicts the supplied preservation contract."
                        if references
                        else " Whether removing those rows is appropriate depends on intent."
                    ),
                    "Include a row on the preserved side with no match, plus matched rows that pass and fail the filter.",
                    status="confirmed" if references else "risk",
                    severity="error" if references else "warning",
                    evidence=references,
                    assumptions=[]
                    if references
                    else ["No enforced contract specifies whether unmatched rows must remain."],
                )
        preserved.add(alias)


def covered_join_keys(ctx, join, alias, others):
    on = join.args.get("on")
    using = join.args.get("using")
    if using and len(others) == 1:
        return {ctx.identifier(identifier) for identifier in using}
    keys = set()
    for term in terms(on):
        if not isinstance(term, exp.EQ):
            continue
        a, b = unwrap(term.this), unwrap(term.expression)
        if not isinstance(a, exp.Column) or not isinstance(b, exp.Column):
            continue
        for left, right in ((a, b), (b, a)):
            if (
                ctx.identifier(left.args.get("table")) == alias
                and ctx.identifier(right.args.get("table")) in others
            ):
                keys.add(ctx.identifier(left.this))
    return keys


def unique_covered(ctx, table, columns):
    return bool(
        table
        and table.metadata
        and any(
            {ctx.metadata_name(key) for key in keys} <= columns
            for keys in table.metadata.unique_keys
        )
    )


def aggregation_grains(ctx, select):
    if select is not ctx.statement.ast or not ctx.contracts:
        return
    from_ = select.args.get("from_")
    joins = select.args.get("joins") or []
    if not joins or not from_:
        return
    tables = ctx.tables(select)
    direct_sums = [
        unwrap(item.this if isinstance(item, exp.Alias) else item) for item in select.expressions
    ]
    for contract, _, grains in ctx.contracts:
        for alias, measure, key in grains:
            for sum_ in direct_sums:
                if not isinstance(sum_, exp.Sum) or not isinstance(unwrap(sum_.this), exp.Column):
                    continue
                column = unwrap(sum_.this)
                if (
                    ctx.identifier(column.args.get("table")) != alias
                    or ctx.identifier(column.this) != measure
                ):
                    continue
                previous = {alias_for(from_.this, ctx)}
                risk = None
                for join in joins:
                    rhs = alias_for(join.this, ctx)
                    if alias in previous:
                        keys = covered_join_keys(ctx, join, rhs, previous)
                        if not unique_covered(ctx, tables.get(rhs), keys):
                            risk = rhs or "a joined source"
                            break
                    elif alias == rhs:
                        prior = next(iter(previous)) if len(previous) == 1 else None
                        keys = covered_join_keys(ctx, join, prior, {rhs}) if prior else set()
                        if not prior or not unique_covered(ctx, tables.get(prior), keys):
                            risk = "the preceding join input"
                            break
                    previous.add(rhs)
                if risk:
                    ctx.emit(
                        "JOIN002",
                        sum_,
                        f"At-most-one matching row from {risk} is unverified. "
                        f"This sum may count a {alias} key more than once.",
                        "Build an input with two matching join rows and reconcile the sum against one value per source key.",
                        evidence=[
                            Evidence(
                                kind="contract",
                                reference=f"contracts.{contract.id}.measure_grains",
                                text=f"Sum {alias}.{measure} once per key ({', '.join(key)}).",
                            )
                        ],
                        assumptions=["Actual cardinality and duplicate records are unknown."],
                    )


def nonzero_guard(condition, denominator, ctx):
    if not isinstance(condition, (exp.NEQ, exp.GT, exp.LT, exp.GTE, exp.LTE)):
        return False
    left, right = unwrap(condition.this), unwrap(condition.expression)
    if comparable_column(left, denominator, ctx):
        guarded = number(right)
        op = type(condition)
    elif comparable_column(right, denominator, ctx):
        guarded = number(left)
        op = {exp.GT: exp.LT, exp.GTE: exp.LTE, exp.LT: exp.GT, exp.LTE: exp.GTE}.get(
            type(condition), type(condition)
        )
    else:
        return False
    return guarded is not None and (
        (op is exp.NEQ and guarded == 0)
        or (op is exp.GT and guarded >= 0)
        or (op is exp.GTE and guarded > 0)
        or (op is exp.LT and guarded <= 0)
        or (op is exp.LTE and guarded < 0)
    )


def numeric_type(metadata):
    return metadata and metadata.type and metadata.type.casefold().startswith(NUMERIC_PREFIXES)


def division(ctx, node):
    numerator, denominator = unwrap(node.this), unwrap(node.expression)
    if isinstance(numerator, exp.Null):
        return
    if isinstance(denominator, exp.Nullif) and number(denominator.expression) == 0:
        return
    lineage = list(ancestors(node))
    if ctx.dialect == "trino" and any(isinstance(parent, exp.Try) for parent in lineage):
        return
    if any(isinstance(parent, exp.Case) for parent in lineage):
        # CASE visibility/reachability varies; no unconditional claim across branches.
        return
    select = nearest(node, exp.Select)
    where = select.args.get("where") if select else None
    if where and where not in lineage and not any(isinstance(p, exp.Join) for p in lineage):
        if any(
            nonzero_guard(term, denominator, ctx)
            for term in terms(
                where.this,
            )
        ):
            return
    value = number(denominator)
    lhs_table, lhs_name, lhs = ctx.column(numerator, select)
    rhs_table, rhs_name, rhs = ctx.column(denominator, select)
    guaranteed_numerator = number(numerator) is not None or (
        numeric_type(lhs) and lhs.nullable is False and not lhs_table.nullable_side
    )
    if value is not None and value == 0 and guaranteed_numerator:
        evidence = [ctx.col_evidence(lhs_table, lhs_name)] if lhs else []
        ctx.emit(
            "DIV001",
            node,
            "This direct division has a non-null numeric numerator and a zero literal denominator.",
            "Verify the intended handling of a zero denominator and a representative nonzero denominator.",
            status="confirmed",
            severity="error",
            evidence=evidence,
        )
    elif (value == 0 and isinstance(numerator, (exp.Column, exp.Sum, exp.Count))) or (
        isinstance(denominator, (exp.Column, exp.Sum, exp.Count))
        and (rhs is None or rhs.type is None or numeric_type(rhs))
    ):
        evidence = [ctx.col_evidence(rhs_table, rhs_name)] if numeric_type(rhs) else []
        ctx.emit(
            "DIV001",
            node,
            "No supported guard establishes a nonzero denominator here.",
            "Verify zero, null and a nonzero denominator using the intended numeric types.",
            evidence=evidence,
            assumptions=["Runtime values and numeric behavior are unverified."],
        )


def union_arity(ctx, node):
    if node.args.get("by_name") or node.args.get("on"):
        ctx.diagnostic(
            "SET_ALIGNMENT_UNSUPPORTED",
            "This UNION matches projections by name. SET001 checks positional UNION arity.",
        )
        return

    def fixed(query):
        query = query.this if isinstance(query, exp.Subquery) else query
        if isinstance(query, exp.Union):
            if query.args.get("by_name") or query.args.get("on"):
                return None
            a, b = fixed(query.this), fixed(query.expression)
            return a if a == b else None
        if not isinstance(query, exp.Select) or any(item.is_star for item in query.expressions):
            return None
        return len(query.expressions)

    a, b = fixed(node.this), fixed(node.expression)
    if a is None or b is None:
        ctx.diagnostic(
            "SET_ARITY_UNKNOWN",
            "UNION arity was not compared because an operand's projection count is unresolved.",
        )
    elif a != b:
        ctx.emit(
            "SET001",
            node,
            f"The UNION has {a} projected columns on the left and {b} on the right.",
            "Compare the number and order of output columns on both sides.",
            status="confirmed",
        )


def scope_and_star(ctx, select):
    for expression in select.expressions:
        if expression.is_star:
            ctx.emit(
                "SELECT001",
                expression,
                "A wildcard projection makes output columns depend on source schema changes.",
                "Compare expected report columns after adding a harmless source column.",
                status="confirmed",
                reason="An explicit projection wildcard is present in the parsed query.",
            )
    tables = ctx.tables(select)
    if len(tables) < 2 or any(table.metadata is None for table in tables.values()):
        return
    joins = select.args.get("joins") or []
    if any(join.method == "NATURAL" for join in joins):
        return
    using = {
        ctx.identifier(identifier) for join in joins for identifier in join.args.get("using") or []
    }
    aliases = {
        ctx.identifier(expr.args["alias"])
        for expr in select.expressions
        if isinstance(expr, exp.Alias)
    }
    for column in select.find_all(exp.Column):
        if column.table or column.is_star or nearest(column, exp.Select) is not select:
            continue
        key = ctx.identifier(column.this)
        if key in using or key in aliases or nearest(column, (exp.Order, exp.Group, exp.Qualify)):
            continue
        owners = [(table, ctx.column_metadata(table, key)[0]) for table in tables.values()]
        owners = [(table, name) for table, name in owners if name is not None]
        if len(owners) > 1:
            ctx.emit(
                "SCOPE001",
                column,
                "This unqualified column is declared on multiple in-scope sources: "
                + ", ".join(table.alias for table, _ in owners)
                + ".",
                "Qualify the intended source and check it against the reporting definition.",
                status="confirmed",
                evidence=[ctx.col_evidence(table, name) for table, name in owners],
                assumptions=["The supplied schema is accurate."],
            )


def run_rules(statement, metadata, enabled, table_index):
    ctx = Context(statement, metadata, enabled, table_index)
    if statement.error:
        ctx.diagnostic("PARSE001", statement.error)
        ctx.emit(
            "PARSE001",
            None,
            statement.error,
            "Verify dialect and complete statement context before relying on this review.",
            status="insufficient_evidence",
            reason="The parser cannot establish coverage here.",
        )
        return ctx.findings, ctx.diagnostics

    ctx.bind_contracts()
    for node in statement.ast.walk(bfs=False):
        if isinstance(node, (exp.EQ, exp.NEQ)) and not (
            isinstance(node.parent, exp.Update) and node in node.parent.expressions
        ):
            null_comparison(ctx, node)
        elif isinstance(node, exp.Not):
            not_in(ctx, node)
        elif isinstance(node, exp.Div):
            division(ctx, node)
        elif isinstance(node, exp.Union) and "SET001" in enabled:
            union_arity(ctx, node)
        elif isinstance(node, (exp.Update, exp.Delete)) and not node.args.get("where"):
            ctx.emit(
                "DML001",
                node,
                "This operation has no WHERE clause. Its target scope may be broad.",
                "Verify the intended target row set against a representative fixture without applying the change.",
                status="confirmed",
                title=f"{type(node).__name__.upper()} without WHERE",
            )
        elif isinstance(node, exp.Select):
            scope_and_star(ctx, node)
            join_filters(ctx, node)
            aggregation_grains(ctx, node)
    return ctx.findings, ctx.diagnostics
