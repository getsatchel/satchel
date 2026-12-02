"""Query fingerprints: a query's shape with its filter values lifted out as named parameters.

"Revenue by region for March" and "... for Q3" produce SQL that differs only in filter literals,
so they share a fingerprint, and the lifted values become the parameters of a parameterised
golden query. Pure functions over sqlglot; no database.

Rules for :func:`fingerprint_sql`:

- Only filter values are lifted: a literal (string, number, boolean, or a typed ``DATE`` /
  ``TIMESTAMP`` literal or cast) that is a direct operand of ``= <> > >= < <= LIKE ILIKE`` whose
  other operand contains a column, the whole literal list of ``col IN (...)`` (one list param),
  and the bounds of ``col BETWEEN a AND b``; inside WHERE, HAVING, QUALIFY or JOIN ON, at any
  depth (subqueries and CTEs included). Every other literal (LIMIT, select-list constants, CASE
  branches, function arguments) stays in the canonical text and is part of the shape.
- A param is named after its column. A column with exactly one lower and one upper bound is a
  range: the first range is ``start``/``end``, later ones ``<col>_start``/``<col>_end``.
  Collisions get ``_2``, ``_3``. Params are ordered by first appearance in the SQL.
- The canonical text is the normalized single-line SQL in the given dialect, comments removed,
  with every lifted value replaced by ``:name`` (whatever the dialect's own placeholder style).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

PARAM_TYPES = ("date", "timestamp", "number", "text", "boolean")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}(:?\d{2})?)?$"
)
_NAME_RE = re.compile(r"[^a-z0-9_]+")

_COMPARISONS: tuple[type[exp.Expr], ...] = (
    exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Like, exp.ILike,
)
_LOWER = (exp.GT, exp.GTE)  # col > lit is a lower bound
_UPPER = (exp.LT, exp.LTE)  # col < lit is an upper bound
_DATE_TYPES = {exp.DataType.Type.DATE, exp.DataType.Type.DATE32}
_TIMESTAMP_TYPES = {
    exp.DataType.Type.DATETIME,
    exp.DataType.Type.DATETIME64,
    exp.DataType.Type.TIMESTAMP,
    exp.DataType.Type.TIMESTAMPTZ,
    exp.DataType.Type.TIMESTAMPLTZ,
    exp.DataType.Type.TIMESTAMPNTZ,
}


@dataclass(frozen=True)
class Param:
    name: str
    type: str  # one of PARAM_TYPES
    value: Any
    list: bool = False


@dataclass(frozen=True)
class Fingerprint:
    key: str
    canonical: str
    params: tuple[Param, ...]


@dataclass
class _Candidate:
    """A lifted value before naming: the node(s) to replace and how to name them."""

    column: str
    role: str  # "lower", "upper" or "value"
    type: str
    value: Any
    is_list: bool
    position: tuple[int, int]
    replace: list[exp.Expr] = field(default_factory=list)
    name: str = ""


# --- public API ----------------------------------------------------------------------------


def fingerprint_sql(sql: str, dialect: str | None = None) -> Fingerprint | None:
    """Fingerprint a single SELECT/WITH query; None when it can't be parsed or isn't one."""
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except SqlglotError:
        return None
    if len(statements) != 1 or not isinstance(statements[0], exp.Query):
        return None
    tree = statements[0]

    candidates = _collect(tree)
    _assign_names(candidates)
    for cand in candidates:
        placeholder = exp.Placeholder(this=cand.name)
        if cand.is_list:
            in_node = cand.replace[0]
            in_node.set("expressions", [placeholder])
        else:
            cand.replace[0].replace(placeholder)

    try:
        canonical = _render(tree, dialect)
    except SqlglotError:
        return None
    params = tuple(
        Param(name=c.name, type=c.type, value=c.value, list=c.is_list) for c in candidates
    )
    digest = hashlib.sha256(canonical.encode()).hexdigest()[:16]
    return Fingerprint(key=f"sql:{digest}", canonical=canonical, params=params)


def fingerprint_metric_query(mq: dict[str, Any]) -> Fingerprint:
    """Fingerprint a semantic-layer metric query. Filters are not part of the shape."""
    shape = {
        "metrics": sorted(mq.get("metrics") or [], key=_stable),
        "dimensions": sorted(mq.get("dimensions") or [], key=_stable),
        "order_by": list(mq.get("order_by") or []),
        "limit": mq.get("limit"),
    }
    canonical = json.dumps(shape, sort_keys=True, default=str)
    digest = hashlib.sha256(canonical.encode()).hexdigest()[:16]
    return Fingerprint(key=f"metric:{digest}", canonical=canonical, params=())


def placeholders(sql: str, dialect: str | None = None) -> list[str]:
    """Distinct named placeholders (``:name``) in order of first appearance.

    Raises ValueError when the SQL can't be parsed. Postgres casts (``x::int``) are not
    placeholders.
    """
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except SqlglotError as e:
        raise ValueError(f"could not parse SQL: {e}") from e
    if not statements:
        raise ValueError("could not parse SQL: empty statement")
    found: list[tuple[tuple[int, int], str]] = []
    index = 0
    for statement in statements:
        for node in statement.walk(bfs=False):
            index += 1
            if isinstance(node, exp.Placeholder) and node.name:
                found.append((_position(node, index), node.name))
    names: list[str] = []
    for _, name in sorted(found):
        if name not in names:
            names.append(name)
    return names


def pretty(canonical: str, dialect: str | None = None) -> str:
    """Multi-line SQL for display, placeholders kept as ``:name``. Unparseable input is
    returned unchanged."""
    try:
        tree = sqlglot.parse_one(canonical, read=dialect)
        return _render(tree, dialect, pretty=True)
    except SqlglotError:
        return canonical


# --- internals -----------------------------------------------------------------------------


def _render(tree: exp.Expr, dialect: str | None, *, pretty: bool = False) -> str:
    """Render with every named placeholder as ``:name`` (dialects differ: $x, %(x)s, @x)."""

    def to_colon(node: exp.Expr) -> exp.Expr:
        if isinstance(node, exp.Placeholder) and node.name:
            return exp.var(f":{node.name}")
        return node

    return tree.transform(to_colon).sql(
        dialect=dialect, normalize=not pretty, comments=False, pretty=pretty
    )


def _stable(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def _start(node: exp.Expr) -> int | None:
    starts = [n.meta["start"] for n in node.walk() if isinstance(n.meta.get("start"), int)]
    return min(starts) if starts else None


def _position(
    node: exp.Expr, fallback: int, container: exp.Expr | None = None
) -> tuple[int, int]:
    """Source offset of the earliest token under ``node`` (sqlglot records it on literals and
    identifiers, not on booleans, so those fall back to their ``container``); DFS order breaks
    ties."""
    start = _start(node)
    if start is None and container is not None:
        start = _start(container)
    return (start if start is not None else 1 << 30, fallback)


def _in_filter(node: exp.Expr) -> bool:
    """True when ``node`` sits in a WHERE/HAVING/QUALIFY or a JOIN ON of its own query."""
    current = node
    while current.parent is not None:
        parent = current.parent
        if isinstance(parent, (exp.Where, exp.Having, exp.Qualify)):
            return True
        if isinstance(parent, exp.Join) and current.arg_key == "on":
            return True
        if isinstance(parent, exp.Query):
            return False
        current = parent
    return False


def _column_name(node: exp.Expr) -> str | None:
    column = node if isinstance(node, exp.Column) else node.find(exp.Column)
    return column.name if column is not None else None


def _literal(node: exp.Expr) -> tuple[str, Any] | None:
    """(type, python value) when ``node`` is a liftable literal, else None."""
    if isinstance(node, exp.Boolean):
        return "boolean", bool(node.this)
    if isinstance(node, exp.Neg) and isinstance(node.this, exp.Literal) and not node.this.is_string:
        kind, value = _literal(node.this) or ("number", 0)
        return kind, -value
    if isinstance(node, exp.Literal):
        if not node.is_string:
            text = node.this
            try:
                return "number", int(text)
            except ValueError:
                try:
                    return "number", float(text)
                except ValueError:
                    return None
        text = node.this
        if _DATE_RE.match(text):
            return "date", text
        if _TIMESTAMP_RE.match(text):
            return "timestamp", text
        return "text", text
    if isinstance(node, exp.Cast) and isinstance(node.this, exp.Literal) and node.this.is_string:
        to = node.to.this if isinstance(node.to, exp.DataType) else None
        if to in _DATE_TYPES:
            return "date", node.this.this
        if to in _TIMESTAMP_TYPES:
            return "timestamp", node.this.this
    return None


def _collect(tree: exp.Expr) -> list[_Candidate]:
    candidates: list[_Candidate] = []
    for index, node in enumerate(tree.walk(bfs=False)):
        if not _in_filter(node):
            continue
        if isinstance(node, _COMPARISONS):
            left, right = node.this, node.args.get("expression")
            if not isinstance(left, exp.Expr) or not isinstance(right, exp.Expr):
                continue
            for lit, other, literal_on_left in ((right, left, False), (left, right, True)):
                parsed = _literal(lit)
                column = _column_name(other) if parsed else None
                if parsed is None or column is None:
                    continue
                role = "value"
                if isinstance(node, _LOWER):
                    role = "upper" if literal_on_left else "lower"
                elif isinstance(node, _UPPER):
                    role = "lower" if literal_on_left else "upper"
                candidates.append(_Candidate(
                    column=column, role=role, type=parsed[0], value=parsed[1], is_list=False,
                    position=_position(lit, index, node), replace=[lit],
                ))
                break
        elif isinstance(node, exp.In):
            items = node.expressions
            column = _column_name(node.this) if node.this is not None else None
            if not items or column is None or node.args.get("query") is not None:
                continue
            parsed_items = [_literal(item) for item in items]
            if any(p is None for p in parsed_items):
                continue
            kinds = {p[0] for p in parsed_items if p is not None}
            candidates.append(_Candidate(
                column=column, role="value",
                type=kinds.pop() if len(kinds) == 1 else "text",
                value=[p[1] for p in parsed_items if p is not None], is_list=True,
                position=_position(items[0], index, node), replace=[node],
            ))
        elif isinstance(node, exp.Between):
            column = _column_name(node.this) if node.this is not None else None
            if column is None:
                continue
            for bound, role in (("low", "lower"), ("high", "upper")):
                value = node.args.get(bound)
                parsed = _literal(value) if isinstance(value, exp.Expr) else None
                if parsed is None or not isinstance(value, exp.Expr):
                    continue
                candidates.append(_Candidate(
                    column=column, role=role, type=parsed[0], value=parsed[1], is_list=False,
                    position=_position(value, index, node), replace=[value],
                ))
    candidates.sort(key=lambda c: c.position)
    return candidates


def _sanitize(name: str) -> str:
    cleaned = _NAME_RE.sub("_", name.lower()).strip("_") or "param"
    return f"_{cleaned}" if cleaned[0].isdigit() else cleaned


def _assign_names(candidates: list[_Candidate]) -> None:
    bounds: dict[str, dict[str, int]] = defaultdict(lambda: {"lower": 0, "upper": 0})
    for cand in candidates:
        if cand.role in ("lower", "upper"):
            bounds[_sanitize(cand.column)][cand.role] += 1
    range_columns: list[str] = []
    for cand in candidates:  # in order of first appearance
        col = _sanitize(cand.column)
        if bounds[col] == {"lower": 1, "upper": 1} and col not in range_columns:
            range_columns.append(col)

    used: set[str] = set()
    for cand in candidates:
        col = _sanitize(cand.column)
        base = col
        if col in range_columns and cand.role in ("lower", "upper"):
            suffix = "start" if cand.role == "lower" else "end"
            base = suffix if range_columns[0] == col else f"{col}_{suffix}"
        name, n = base, 1
        while name in used:
            n += 1
            name = f"{base}_{n}"
        used.add(name)
        cand.name = name
