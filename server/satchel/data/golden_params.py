"""Fill a golden query's ``:name`` parameters with values an agent supplies.

Values are checked against each parameter's declaration (type, ``list``, ``allowed``) and then
put into the parsed SQL tree as literal nodes, so sqlglot renders them with the dialect's own
quoting: a text value can never become SQL. Dates and timestamps are rendered as string
literals, as an agent would write them, and must be ISO formatted.
"""

from __future__ import annotations

import re
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from satchel.core.item_types import GoldenParam

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIMESTAMP = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}(:?\d{2})?)?$")
MAX_LIST = 1000


class ParamError(ValueError):
    """A value is missing, of the wrong type, or not allowed. The message says which."""


def _check(p: GoldenParam, v: Any) -> Any:
    t = p.type
    if t == "boolean":
        if not isinstance(v, bool):
            raise ParamError(f":{p.name} must be true or false")
    elif t == "number":
        if isinstance(v, bool) or not isinstance(v, int | float):
            try:
                v = float(v) if "." in str(v) else int(str(v))
            except (TypeError, ValueError):
                raise ParamError(f":{p.name} must be a number") from None
    elif t == "date":
        if not isinstance(v, str) or not _DATE.match(v):
            raise ParamError(f":{p.name} must be a date like 2026-03-01")
    elif t == "timestamp":
        if not isinstance(v, str) or not (_TIMESTAMP.match(v) or _DATE.match(v)):
            raise ParamError(f":{p.name} must be a timestamp like 2026-03-01T00:00:00")
    else:
        if not isinstance(v, str):
            v = str(v)
    if p.allowed and v not in p.allowed:
        shown = ", ".join(str(a) for a in p.allowed)
        raise ParamError(f":{p.name} must be one of: {shown}")
    return v


def _literal(v: Any) -> exp.Expr:
    if isinstance(v, bool):
        return exp.Boolean(this=v)
    if isinstance(v, int | float):
        return exp.Literal.number(v)
    return exp.Literal.string(str(v))


def resolve(declared: list[GoldenParam], given: dict[str, Any]) -> dict[str, Any]:
    """Each declared parameter's checked value (defaults applied). Unknown names are refused."""
    names = {p.name for p in declared}
    if extra := sorted(set(given) - names):
        raise ParamError(f"unknown parameters: {', '.join(extra)}; this query takes "
                         + (", ".join(f":{n}" for n in sorted(names)) or "none"))
    out: dict[str, Any] = {}
    for p in declared:
        v = given.get(p.name, p.default)
        if v is None:
            raise ParamError(f":{p.name} is required ({p.type}{' list' if p.list else ''})")
        if p.list:
            vals = v if isinstance(v, list) else [v]
            if not vals or len(vals) > MAX_LIST:
                raise ParamError(f":{p.name} needs 1 to {MAX_LIST} values")
            out[p.name] = [_check(p, x) for x in vals]
        else:
            if isinstance(v, list):
                raise ParamError(f":{p.name} takes one value, not a list")
            out[p.name] = _check(p, v)
    return out


def bind(sql: str, declared: list[GoldenParam], given: dict[str, Any],
         dialect: str | None = None) -> tuple[str, dict[str, Any]]:
    """(the SQL with every ``:name`` replaced by its value, the values used)."""
    values = resolve(declared, given)
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except SqlglotError as e:
        raise ParamError(f"the golden query's SQL does not parse: {e}") from None
    for node in list(tree.find_all(exp.Placeholder)):
        name = node.name
        if name not in values:
            raise ParamError(f"the SQL uses :{name}, which is not declared")
        v = values[name]
        if isinstance(v, list):
            parent = node.parent
            if isinstance(parent, exp.In) and node in parent.expressions:
                i = parent.expressions.index(node)
                lits = [_literal(x) for x in v]
                parent.set("expressions", [*parent.expressions[:i], *lits,
                                           *parent.expressions[i + 1:]])
                continue
            node.replace(exp.Tuple(expressions=[_literal(x) for x in v]))
        else:
            node.replace(_literal(v))
    return tree.sql(dialect=dialect), values


# --- metric queries ---------------------------------------------------------------------------

_METRIC_PLACEHOLDER = re.compile(r"^:([a-z_][a-z0-9_]*)$")


def metric_placeholders(metric_query: dict[str, Any]) -> list[str]:
    """Parameter names a metric query uses: filter values written as ``":name"``."""
    out: list[str] = []
    for f in metric_query.get("filters") or []:
        if not isinstance(f, dict):
            continue
        v = f.get("value")
        m = _METRIC_PLACEHOLDER.match(v) if isinstance(v, str) else None
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


def bind_metric_query(metric_query: dict[str, Any], declared: list[GoldenParam],
                      given: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(the metric query with every ``":name"`` filter value replaced, the values used)."""
    values = resolve(declared, given)
    filters: list[Any] = []
    for f in metric_query.get("filters") or []:
        if isinstance(f, dict) and isinstance(f.get("value"), str) \
                and (m := _METRIC_PLACEHOLDER.match(f["value"])):
            name = m.group(1)
            if name not in values:
                raise ParamError(f"the metric query uses :{name}, which is not declared")
            f = {**f, "value": values[name]}
        filters.append(f)
    out = dict(metric_query)
    if filters:
        out["filters"] = filters
    return out, values
