"""A golden query's SQL read as a metric: one aggregation over one table, grouped by dimensions.

Phase 3 of the query-patterns design. A golden query that is stable and heavily used can become a
governed metric in the semantic layer (dbt or Cube). :func:`analyze` decides whether its SQL has
that shape and takes it apart:

- the **measure**: one ``SUM`` / ``COUNT`` / ``COUNT(DISTINCT)`` / ``AVG`` / ``MIN`` / ``MAX``,
  with constant scaling folded in (``SUM(amount) / 100.0`` is ``SUM(amount / 100.0)``);
- the **fixed filters**: WHERE conditions without a parameter, which belong to the metric's
  definition (``status <> 'returned'``);
- the **window**: conditions relative to the current date, which say which period was asked
  about, not what the metric is, so they are left out of the definition;
- the **dimensions**: the GROUP BY columns, with a grain for ``DATE_TRUNC``;
- the **parameter filters**: ``col <op> :param`` conditions, which become filters of the metric
  query and filterable dimensions of the metric.

Anything else (joins, subqueries, CTEs, window functions, HAVING, several aggregations) is not a
metric yet; :class:`NotAMetric` says why. Measures compare by :class:`Measure`, a canonical
(aggregation, expression, filters) triple, so ``SUM(CASE WHEN f THEN x END)`` in a semantic model
and ``SUM(x) ... WHERE f`` in SQL are the same metric. Pure functions over sqlglot; no database.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

GRAINS = ("year", "quarter", "month", "week", "day", "hour", "minute")
_NOW: tuple[type[exp.Expr], ...] = (
    exp.CurrentDate, exp.CurrentDatetime, exp.CurrentTime, exp.CurrentTimestamp,
)
_NOW_NAMES = {"now", "today", "getdate", "sysdate", "current_date", "current_timestamp"}
_OPS: dict[type[exp.Expr], str] = {
    exp.EQ: "eq", exp.NEQ: "neq", exp.GT: "gt", exp.GTE: "gte", exp.LT: "lt", exp.LTE: "lte",
}
_FLIP = {"gt": "lt", "gte": "lte", "lt": "gt", "lte": "gte", "eq": "eq", "neq": "neq"}
_LINEAR = ("sum", "average")


class NotAMetric(ValueError):
    """The SQL is not one aggregation over one table; the message says what is in the way."""


@dataclass(frozen=True)
class Measure:
    """A measure in canonical form: comparable across SQL and semantic-layer definitions."""

    agg: str  # sum | count | count_distinct | average | min | max
    expr: str  # normalized inner expression; "*" for COUNT(*)
    filters: frozenset[str] = frozenset()

    def sql(self) -> str:
        """The measure as one SQL expression, filters folded into a CASE."""
        inner = self.expr
        if self.filters:
            cond = " AND ".join(sorted(self.filters))
            inner = f"CASE WHEN {cond} THEN {'1' if inner == '*' else inner} END"
        if self.agg == "count_distinct":
            return f"COUNT(DISTINCT {inner})"
        fn = {"sum": "SUM", "count": "COUNT", "average": "AVG", "min": "MIN", "max": "MAX"}
        return f"{fn[self.agg]}({inner})"


@dataclass(frozen=True)
class Dim:
    column: str
    grain: str | None  # set: a time dimension truncated to this grain
    alias: str


@dataclass(frozen=True)
class ParamFilter:
    column: str
    operator: str  # eq neq gt gte lt lte in not_in
    param: str


@dataclass(frozen=True)
class Order:
    member: str  # "measure" or a dimension column
    direction: str  # asc | desc


@dataclass
class MetricShape:
    table: str  # as written, lower-case: schema.table (or catalog.schema.table)
    measure: Measure
    measure_alias: str
    dims: list[Dim] = field(default_factory=list)
    params: list[ParamFilter] = field(default_factory=list)
    window: list[str] = field(default_factory=list)
    order: list[Order] = field(default_factory=list)
    limit: int | None = None

    def columns(self) -> list[str]:
        """Every column the metric needs as a dimension, in order of first use."""
        seen: list[str] = []
        for c in [*(d.column for d in self.dims), *(p.column for p in self.params)]:
            if c not in seen:
                seen.append(c)
        return seen


# --- normalisation ---------------------------------------------------------------------------


def _strip(node: exp.Expr) -> exp.Expr:
    """Drop table qualifiers and redundant parentheses, lower-case identifiers."""
    node = node.copy()
    for col in list(node.find_all(exp.Column)):
        col.set("table", None)
        col.set("db", None)
        col.set("catalog", None)
    while isinstance(node, exp.Paren):
        node = node.this
    for p in list(node.find_all(exp.Paren)):
        if isinstance(p.this, exp.Column | exp.Literal | exp.Paren):
            p.replace(p.this)
    return node


def norm(node: exp.Expr) -> str:
    """Canonical text of an expression (no qualifiers, identifiers lower-cased)."""
    return _strip(node).sql(normalize=True)


def conjuncts(node: exp.Expr | None) -> list[exp.Expr]:
    if node is None:
        return []
    while isinstance(node, exp.Paren):
        node = node.this
    if isinstance(node, exp.And):
        return [*conjuncts(node.left), *conjuncts(node.right)]
    return [node]


def _literal_number(node: exp.Expr) -> bool:
    while isinstance(node, exp.Paren):
        node = node.this
    return isinstance(node, exp.Literal) and not node.is_string


def _agg_of(node: exp.Expr) -> tuple[str, exp.Expr | None] | None:
    """(aggregation, inner expression) of a bare aggregate call; None for anything else."""
    if isinstance(node, exp.Count):
        inner = node.this
        if isinstance(inner, exp.Distinct):
            if len(inner.expressions) != 1:
                return None
            return "count_distinct", inner.expressions[0]
        if inner is None or isinstance(inner, exp.Star):
            return "count", None
        return "count", inner
    for cls, name in ((exp.Sum, "sum"), (exp.Avg, "average"), (exp.Min, "min"),
                      (exp.Max, "max")):
        if isinstance(node, cls):
            if isinstance(node.this, exp.Distinct):
                return None
            return name, node.this
    return None


def parse_measure(node: exp.Expr, base_filters: list[str] | None = None) -> Measure | None:
    """A measure expression in canonical form, or None when it is not a single aggregation.

    ``AGG(x) / c`` and ``AGG(x) * c`` fold the constant in for SUM and AVG, and
    ``AGG(CASE WHEN cond THEN x END)`` takes ``cond``'s conjuncts as filters."""
    while isinstance(node, exp.Paren):
        node = node.this
    scale: tuple[str, exp.Expr] | None = None
    if isinstance(node, exp.Div) and _literal_number(node.expression):
        scale, node = ("/", node.expression), node.this
    elif isinstance(node, exp.Mul) and _literal_number(node.expression):
        scale, node = ("*", node.expression), node.this
    elif isinstance(node, exp.Mul) and _literal_number(node.this):
        scale, node = ("*", node.this), node.expression
    while isinstance(node, exp.Paren):
        node = node.this
    got = _agg_of(node)
    if got is None:
        return None
    agg, inner = got
    filters = set(base_filters or [])
    if isinstance(inner, exp.Case) and len(inner.args.get("ifs") or []) == 1 \
            and inner.args.get("default") is None:
        when = inner.args["ifs"][0]
        filters |= {norm(c) for c in conjuncts(when.this)}
        inner = when.args.get("true")
        if agg == "count" and _literal_number(inner):
            inner = None
    if scale is not None:
        if agg not in _LINEAR or inner is None:
            return None
        op, k = scale
        inner = exp.Div(this=exp.Paren(this=inner.copy()), expression=k.copy()) if op == "/" \
            else exp.Mul(this=exp.Paren(this=inner.copy()), expression=k.copy())
    expr = "*" if inner is None else norm(inner)
    return Measure(agg, expr, frozenset(filters))


def parse_measure_sql(sql: str, base_filters: list[str] | None = None,
                      dialect: str | None = None) -> Measure | None:
    try:
        node = sqlglot.parse_one(sql, read=dialect)
    except SqlglotError:
        return None
    return parse_measure(node, base_filters)


def base_of_ref_sql(ref_sql: str) -> tuple[str, list[str]] | None:
    """(table, filters) of a semantic model's ``refSql`` when it only filters one table."""
    try:
        tree = sqlglot.parse_one(ref_sql)
    except SqlglotError:
        return None
    if not isinstance(tree, exp.Select) or tree.args.get("joins") or tree.args.get("group") \
            or tree.args.get("with_") or tree.args.get("with"):
        return None
    tables = list(tree.find_all(exp.Table))
    if len(tables) != 1 or any(True for _ in tree.find_all(exp.Subquery)):
        return None
    where = tree.args.get("where")
    return table_name(tables[0]), [norm(c) for c in conjuncts(where.this if where else None)]


def table_name(t: exp.Table) -> str:
    return ".".join(p for p in (t.catalog, t.db, t.name) if p).lower()


def same_table(a: str, b: str) -> bool:
    """Table names match on their last two parts (schema.table), ignoring case."""
    pa, pb = a.lower().split("."), b.lower().split(".")
    n = min(len(pa), len(pb), 2)
    return pa[-n:] == pb[-n:]


# --- analysis --------------------------------------------------------------------------------


def _relative_to_now(node: exp.Expr) -> bool:
    if any(True for _ in node.find_all(*_NOW)):
        return True
    return any(f.name.lower() in _NOW_NAMES for f in node.find_all(exp.Anonymous))


def _column(node: exp.Expr) -> str | None:
    while isinstance(node, exp.Paren):
        node = node.this
    return node.name.lower() if isinstance(node, exp.Column) else None


def _placeholder(node: exp.Expr) -> str | None:
    while isinstance(node, exp.Paren):
        node = node.this
    return str(node.name) if isinstance(node, exp.Placeholder) and node.name else None


def _param_filters(node: exp.Expr) -> list[ParamFilter]:
    """``col <op> :p``, ``col [NOT] IN (:p)`` and ``col BETWEEN :a AND :b``."""
    for cls, op in _OPS.items():
        if isinstance(node, cls):
            col, ph = _column(node.this), _placeholder(node.expression)
            if col and ph:
                return [ParamFilter(col, op, ph)]
            col, ph = _column(node.expression), _placeholder(node.this)
            if col and ph:
                return [ParamFilter(col, _FLIP[op], ph)]
            break
    negated = isinstance(node, exp.Not)
    inner = node.this if negated else node
    if isinstance(inner, exp.In):
        col = _column(inner.this)
        vals = inner.expressions
        if col and len(vals) == 1 and (ph := _placeholder(vals[0])):
            return [ParamFilter(col, "not_in" if negated else "in", ph)]
    if isinstance(node, exp.Between):
        col, lo, hi = _column(node.this), _placeholder(node.args["low"]), \
            _placeholder(node.args["high"])
        if col and lo and hi:
            return [ParamFilter(col, "gte", lo), ParamFilter(col, "lte", hi)]
    raise NotAMetric(f"the filter {node.sql()!r} compares a parameter in a way a metric "
                     "filter cannot express")


def _dim(node: exp.Expr, alias: str) -> Dim | None:
    while isinstance(node, exp.Paren):
        node = node.this
    if isinstance(node, exp.Column):
        return Dim(node.name.lower(), None, alias)
    if isinstance(node, exp.TimestampTrunc | exp.DateTrunc | exp.DatetimeTrunc):
        col = _column(node.this)
        unit = node.args.get("unit")
        grain = (unit.name if unit is not None else "").lower()
        if col and grain in GRAINS:
            return Dim(col, grain, alias)
    return None


def analyze(sql: str, dialect: str | None = None) -> MetricShape:
    """Take a golden query's SQL apart as a metric. Raises :class:`NotAMetric`."""
    try:
        statements = [x for x in sqlglot.parse(sql, read=dialect) if x is not None]
    except SqlglotError as e:
        raise NotAMetric(f"the SQL does not parse: {e}") from None
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise NotAMetric("it is not a single SELECT (CTEs and UNIONs are not supported)")
    tree = statements[0]
    for key, why in (("with_", "it uses a CTE"), ("with", "it uses a CTE"),
                     ("joins", "it joins tables (only one table is supported so far)"),
                     ("having", "it has a HAVING clause"), ("qualify", "it has a QUALIFY clause"),
                     ("distinct", "it selects DISTINCT rows")):
        if tree.args.get(key):
            raise NotAMetric(why)
    if any(True for _ in tree.find_all(exp.Subquery)) or \
            any(isinstance(x, exp.Select) and x is not tree for x in tree.find_all(exp.Select)):
        raise NotAMetric("it has a subquery")
    if any(True for _ in tree.find_all(exp.Window)):
        raise NotAMetric("it uses a window function")
    tables = list(tree.find_all(exp.Table))
    if len(tables) != 1:
        raise NotAMetric("it reads more than one table")
    table = table_name(tables[0])

    # WHERE: fixed filters, the asked-about window, parameter filters.
    fixed: list[str] = []
    window: list[str] = []
    params: list[ParamFilter] = []
    where = tree.args.get("where")
    for c in conjuncts(where.this if where else None):
        if any(True for _ in c.find_all(exp.Placeholder)):
            params += _param_filters(c)
        elif _relative_to_now(c):
            window.append(norm(c))
        else:
            fixed.append(norm(c))

    # SELECT: one measure, the rest dimensions.
    measure: Measure | None = None
    measure_alias = ""
    dims: list[Dim] = []
    by_alias: dict[str, Dim] = {}
    by_text: dict[str, Dim] = {}
    for i, proj in enumerate(tree.expressions):
        node = proj.unalias()
        alias = proj.alias_or_name or f"col{i + 1}"
        if any(True for _ in node.find_all(exp.AggFunc)):
            if measure is not None:
                raise NotAMetric("it computes more than one aggregation")
            measure = parse_measure(node, fixed)
            if measure is None:
                raise NotAMetric(f"{node.sql()!r} is not a single SUM, COUNT, COUNT(DISTINCT), "
                                 "AVG, MIN or MAX")
            measure_alias = alias
            continue
        d = _dim(node, alias)
        if d is None:
            raise NotAMetric(f"the column {node.sql()!r} is neither a column nor a DATE_TRUNC "
                             "of one")
        dims.append(d)
        by_alias[alias.lower()] = d
        by_text[norm(node)] = d
    if measure is None:
        raise NotAMetric("it has no aggregation")

    # GROUP BY must be exactly the dimensions.
    group = tree.args.get("group")
    grouped: list[Dim] = []
    projections = tree.expressions
    for g in (group.expressions if group else []):
        if isinstance(g, exp.Literal) and not g.is_string:
            pos = int(g.name) - 1
            if not 0 <= pos < len(projections):
                raise NotAMetric(f"GROUP BY {g.name} is out of range")
            target = projections[pos]
            d = by_text.get(norm(target.unalias()))
        else:
            d = by_text.get(norm(g)) or (by_alias.get(g.name.lower())
                                         if isinstance(g, exp.Column) else None)
        if d is None:
            raise NotAMetric(f"GROUP BY {g.sql()!r} is not one of the selected columns")
        grouped.append(d)
    if {id(d) for d in grouped} != {id(d) for d in dims}:
        raise NotAMetric("the GROUP BY does not match the selected columns")

    order: list[Order] = []
    order_by = tree.args.get("order")
    for o in (order_by.expressions if order_by is not None else []):
        node = o.this
        direction = "desc" if o.args.get("desc") else "asc"
        if isinstance(node, exp.Literal) and not node.is_string:
            pos = int(node.name) - 1
            if not 0 <= pos < len(projections):
                raise NotAMetric(f"ORDER BY {node.name} is out of range")
            node = projections[pos]
            name = node.alias_or_name.lower()
            node = node.unalias()
        else:
            name = node.name.lower() if isinstance(node, exp.Column) else ""
        if name == measure_alias.lower() or any(True for _ in node.find_all(exp.AggFunc)):
            order.append(Order("measure", direction))
            continue
        d = by_alias.get(name) or by_text.get(norm(node))
        if d is None:
            raise NotAMetric(f"ORDER BY {o.sql()!r} is not a selected column")
        order.append(Order(d.column, direction))

    limit: int | None = None
    lim = tree.args.get("limit")
    if lim is not None:
        val = lim.args.get("expression")
        if not (isinstance(val, exp.Literal) and not val.is_string):
            raise NotAMetric("its LIMIT is not a number")
        limit = int(val.name)
    return MetricShape(table, measure, measure_alias, dims, params, window, order, limit)


def describe(shape: MetricShape) -> dict[str, Any]:
    """A JSON-safe summary for signal payloads and the UI."""
    return {
        "table": shape.table, "measure": shape.measure.sql(), "aggregation": shape.measure.agg,
        "dimensions": [{"column": d.column, "grain": d.grain} for d in shape.dims],
        "filters": sorted(shape.measure.filters),
        "parameters": [{"column": p.column, "operator": p.operator, "param": p.param}
                       for p in shape.params],
        "window": shape.window,
    }
