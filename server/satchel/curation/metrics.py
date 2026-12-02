"""Golden queries that graduate to the semantic layer (query-patterns design, phase 3).

A golden query that stays stable and heavily used is a candidate metric. Each curation pass,
:func:`detect_metric_candidates` looks at every published golden query with SQL and, when

- at least ``metric_min_users`` distinct people used it in the last ``metric_window_days``
  (``golden_query_use``),
- its eval case has passed in every run for at least ``metric_eval_days``, and
- its SQL is one aggregation over one table (:mod:`satchel.curation.metric_shape`),

does one of two things:

1. **A published metric already computes it** (same table, same aggregation, expression and
   filters; the query's dimensions and parameter filters are dimensions of the cube): it emits a
   ``metric_available`` signal. The drafted suggestion rewrites the golden query to a
   ``metric_query`` with the same parameters. This is also the step after a proposed metric
   lands: the next source sync brings the metric in and the next pass finds it.
2. **No metric does, and the connection has a dbt or Cube source**: it emits a
   ``metric_candidate`` signal. The drafted ``promote_to_metric`` change carries a dbt semantic
   model and metric (or a Cube cube) as a YAML file to add to that project. Satchel never writes
   to the project: the curator copies or downloads the file and sends it through that team's
   review.

Both kinds are drafted without an LLM (suggestion source ``golden``). A signal is emitted once per
golden query version, so a dismissed suggestion does not come back until the query changes.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlglot
import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlglot import exp
from sqlglot.errors import SqlglotError

from satchel.core.item_types import GoldenQuery
from satchel.curation.config import CurationConfig
from satchel.curation.metric_shape import (
    Measure,
    MetricShape,
    NotAMetric,
    analyze,
    base_of_ref_sql,
    describe,
    parse_measure_sql,
    same_table,
)
from satchel.curation.releases import release_items_stmt
from satchel.data.semantic import SemanticError, load_published, merge_manifests
from satchel.store.models import (
    Connection,
    ContextItem,
    ContextSource,
    ContextVersion,
    GoldenQueryUse,
    Signal,
    Suggestion,
    SuggestionChange,
)

log = logging.getLogger("satchel.curation")

CANDIDATE = "metric_candidate"
AVAILABLE = "metric_available"
KINDS = (CANDIDATE, AVAILABLE)
SEMANTIC_KINDS = ("dbt", "cube")
_IDENT = re.compile(r"[^a-z0-9_]+")


@dataclass
class MetricReport:
    considered: int = 0
    candidates: int = 0
    available: int = 0
    skipped: dict[str, int] = field(default_factory=dict)

    def skip(self, why: str) -> None:
        self.skipped[why] = self.skipped.get(why, 0) + 1

    def line(self) -> str:
        skipped = ", ".join(f"{k} {v}" for k, v in sorted(self.skipped.items()))
        return (f"{self.considered} golden queries considered, {self.candidates} metric "
                f"candidates, {self.available} rewrites" + (f" (skipped: {skipped})"
                                                            if skipped else ""))


# --- finding an existing metric --------------------------------------------------------------


@dataclass(frozen=True)
class Covering:
    """A published metric that computes a golden query, and the metric query that asks it."""

    metric: str
    cube: str
    model_key: str | None
    metric_query: dict[str, Any]


def _cube_base(mdl: dict[str, Any], cube: dict[str, Any]) -> tuple[str, list[str]] | None:
    """(table, base filters) of a cube's base model."""
    model = next((m for m in mdl.get("models") or [] if m["name"] == cube.get("baseObject")),
                 None)
    if model is None:
        return None
    if model.get("refSql"):
        return base_of_ref_sql(str(model["refSql"]))
    ref = model.get("tableReference") or {}
    if not ref.get("table"):
        return None
    parts = [ref.get("catalog"), ref.get("schema"), ref["table"]]
    return ".".join(p for p in parts if p).lower(), []


def _member(cube: dict[str, Any], column: str, *, time: bool) -> str | None:
    """The cube dimension whose expression is ``column`` (its own name preferred)."""
    want = norm_column(column)
    pools = [cube.get("timeDimensions") or []] if time else []
    pools += [cube.get("dimensions") or []] + ([] if time else [cube.get("timeDimensions") or []])
    for pool in pools:
        hits = [d["name"] for d in pool if norm_column(str(d.get("expression") or d["name"]))
                == want]
        if hits:
            return column if column in hits else hits[0]
    return None


def norm_column(expr: str) -> str:
    return expr.strip().strip('"').lower()


def find_covering_metric(mdl: dict[str, Any], shape: MetricShape,
                         model_keys: dict[str, str] | None = None) -> Covering | None:
    """The first published metric that computes ``shape``, with every dimension and parameter
    filter it needs, or None."""
    for cube in mdl.get("cubes") or []:
        base = _cube_base(mdl, cube)
        if base is None or not same_table(base[0], shape.table):
            continue
        for m in cube.get("measures") or []:
            measure = parse_measure_sql(str(m.get("expression") or ""), base[1])
            if measure is None or measure != shape.measure:
                continue
            owners = sum(1 for c in mdl.get("cubes") or [] for x in c.get("measures") or []
                         if x["name"] == m["name"])
            asked = m["name"] if owners == 1 else f"{cube['name']}.{m['name']}"
            mq = _metric_query(cube, m["name"], asked, shape)
            if mq is not None:
                return Covering(m["name"], cube["name"], (model_keys or {}).get(cube["name"]),
                                mq)
    return None


def _metric_query(cube: dict[str, Any], metric: str, asked: str,
                  shape: MetricShape) -> dict[str, Any] | None:
    """The metric query; ``asked`` is the metric's name, qualified by its cube when another cube
    has a measure of the same name (order_by takes the bare name)."""
    dims: list[str] = []
    names: dict[str, str] = {}
    for d in shape.dims:
        name = _member(cube, d.column, time=bool(d.grain))
        if name is None:
            return None
        names[d.column] = name
        dims.append(f"{name}:{d.grain}" if d.grain else name)
    filters: list[dict[str, Any]] = []
    for p in shape.params:
        name = names.get(p.column) or _member(cube, p.column, time=False)
        if name is None:
            return None
        filters.append({"dimension": name, "operator": p.operator, "value": f":{p.param}"})
    mq: dict[str, Any] = {"metrics": [asked]}
    if dims:
        mq["dimensions"] = dims
    if filters:
        mq["filters"] = filters
    order = [{"member": metric if o.member == "measure" else names[o.member],
              "direction": o.direction} for o in shape.order if o.member == "measure"
             or o.member in names]
    if order:
        mq["order_by"] = order
    if shape.limit:
        mq["limit"] = shape.limit
    return mq


# --- proposing a new metric ------------------------------------------------------------------


@dataclass(frozen=True)
class SemanticSource:
    id: uuid.UUID
    name: str
    kind: str  # dbt | cube


@dataclass(frozen=True)
class TableInfo:
    """What the source knows about the golden query's table."""

    fqn: str
    name: str  # dbt model / Cube cube name
    path: str | None  # the model's file in the project
    resource_type: str | None
    column_types: dict[str, str]
    primary_key: str | None


def metric_name(shape: MetricShape, taken: set[str]) -> str:
    m = shape.measure
    col = _first_column(m.expr)
    table = shape.table.rsplit(".", 1)[-1]
    if m.agg == "count":
        base = f"{table}_count" if not col else f"{col}_count"
    elif m.agg == "count_distinct":
        base = f"distinct_{col.removesuffix('_id') or col}"
    else:
        word = {"sum": "total", "average": "average", "min": "min", "max": "max"}[m.agg]
        base = f"{word}_{col or table}"
    base = re.sub(r"_+", "_", base)[:60].strip("_") or "metric"
    name, n = base, 2
    while name in taken:
        name, n = f"{base}_{n}", n + 1
    return name


def _first_column(expr: str) -> str:
    if expr == "*":
        return ""
    try:
        col = next(sqlglot.parse_one(expr).find_all(exp.Column), None)
    except SqlglotError:
        col = None
    return _IDENT.sub("_", (col.name if col is not None else expr).lower()).strip("_")


def _label(name: str) -> str:
    return name.replace("_", " ").strip().capitalize()


def _time_columns(shape: MetricShape, info: TableInfo, param_types: dict[str, str]) -> list[str]:
    out: list[str] = []
    for d in shape.dims:
        if d.grain and d.column not in out:
            out.append(d.column)
    for p in shape.params:
        typ = param_types.get(p.param, "")
        col_type = info.column_types.get(p.column, "")
        if (typ in ("date", "timestamp") or "date" in col_type or "time" in col_type) \
                and p.column not in out:
            out.append(p.column)
    return out


def _extra_time(info: TableInfo, times: list[str]) -> str | None:
    """A date column of the table when the query uses none: MetricFlow needs one per measure."""
    if times:
        return None
    return next((c for c, t in info.column_types.items() if "date" in t or "time" in t), None)


def _measure_expr(m: Measure) -> str:
    """The measure's ``expr``: the inner expression, filters folded into a CASE."""
    inner = "1" if m.expr == "*" else m.expr
    if not m.filters:
        return inner
    return f"CASE WHEN {' AND '.join(sorted(m.filters))} THEN {inner} END"


_DBT_AGG = {"sum": "sum", "count": "count", "count_distinct": "count_distinct",
            "average": "average", "min": "min", "max": "max"}
_CUBE_AGG = {"sum": "sum", "count": "count", "count_distinct": "count_distinct",
             "average": "avg", "min": "min", "max": "max"}


def dbt_yaml(shape: MetricShape, info: TableInfo, name: str, question: str, golden_key: str,
             param_types: dict[str, str]) -> str:
    """A dbt properties file with one semantic model over the golden query's dbt model and one
    simple metric, ready for ``models/``."""
    times = _time_columns(shape, info, param_types)
    extra = _extra_time(info, times)
    sm_name = f"{info.name}_{name}"[:80]
    dims: list[dict[str, Any]] = []
    if extra:
        times = [extra]
        dims.append({"name": extra, "type": "time", "type_params": {"time_granularity": "day"}})
    for col in shape.columns():
        if col in times:
            dims.append({"name": col, "type": "time",
                         "type_params": {"time_granularity": "day"}})
        else:
            dims.append({"name": col, "type": "categorical"})
    sm: dict[str, Any] = {
        "name": sm_name,
        "description": f"Proposed by Satchel from the golden query {golden_key}.",
        "model": f"ref('{info.name}')",
    }
    if times:
        sm["defaults"] = {"agg_time_dimension": times[0]}
    if info.primary_key:
        sm["entities"] = [{"name": sm_name, "type": "primary", "expr": info.primary_key}]
    if dims:
        sm["dimensions"] = dims
    sm["measures"] = [{"name": name, "agg": _DBT_AGG[shape.measure.agg],
                       "expr": _measure_expr(shape.measure)}]
    doc = {
        "version": 2,
        "semantic_models": [sm],
        "metrics": [{
            "name": name, "label": _label(name), "description": question,
            "type": "simple", "type_params": {"measure": name},
        }],
    }
    return _dump(doc)


def cube_yaml(shape: MetricShape, info: TableInfo, name: str, question: str, golden_key: str,
              param_types: dict[str, str]) -> str:
    """A Cube data model file with one cube over the golden query's table and one measure."""
    times = _time_columns(shape, info, param_types)
    dims: list[dict[str, Any]] = []
    if info.primary_key:
        dims.append({"name": info.primary_key, "sql": info.primary_key, "type": "number"
                     if "int" in info.column_types.get(info.primary_key, "") else "string",
                     "primary_key": True})
    for col in shape.columns():
        if col == info.primary_key:
            continue
        typ = "time" if col in times else (
            "number" if any(t in info.column_types.get(col, "")
                            for t in ("int", "double", "decimal", "numeric", "float"))
            else "string")
        dims.append({"name": col, "sql": col, "type": typ})
    measure: dict[str, Any] = {"name": name, "type": _CUBE_AGG[shape.measure.agg],
                               "description": question}
    if shape.measure.expr != "*":
        measure["sql"] = shape.measure.expr
    if shape.measure.filters:
        measure["filters"] = [{"sql": f} for f in sorted(shape.measure.filters)]
    cube: dict[str, Any] = {
        "name": f"{info.name}_{name}"[:80],
        "sql_table": info.fqn,
        "description": f"Proposed by Satchel from the golden query {golden_key}.",
        "measures": [measure],
    }
    if dims:
        cube["dimensions"] = dims
    return _dump({"cubes": [cube]})


def _dump(doc: dict[str, Any]) -> str:
    class _Dumper(yaml.SafeDumper):
        pass

    def _none(dumper: yaml.SafeDumper, _v: None) -> yaml.ScalarNode:
        return dumper.represent_scalar("tag:yaml.org,2002:null", "")

    _Dumper.add_representer(type(None), _none)
    return yaml.dump(doc, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100)


def proposed_path(source: SemanticSource, info: TableInfo, name: str) -> str:
    if source.kind == "dbt":
        folder = info.path.rsplit("/", 1)[0] if info.path and "/" in info.path else "models"
        return f"{folder}/satchel_{name}.yml"
    return f"model/cubes/{info.name}_{name}.yml"


# --- loading ---------------------------------------------------------------------------------


@dataclass
class _Golden:
    item: ContextItem
    version: ContextVersion
    query: GoldenQuery


def _published_golden(s: Session, workspace_id: uuid.UUID) -> list[_Golden]:
    out: list[_Golden] = []
    rows = s.execute(release_items_stmt(None).where(
        ContextItem.workspace_id == workspace_id, ContextItem.type == "golden_query"))
    for item, ver in rows:
        try:
            q = GoldenQuery.model_validate(yaml.safe_load(ver.body))
        except Exception:  # noqa: BLE001 - an invalid published item is skipped, not fatal
            continue
        out.append(_Golden(item, ver, q))
    out.sort(key=lambda g: g.item.key)
    return out


def _users(s: Session, workspace_id: uuid.UUID, since: datetime) -> dict[uuid.UUID, int]:
    rows = s.execute(
        select(GoldenQueryUse.item_id, func.count(func.distinct(GoldenQueryUse.user_id)))
        .where(GoldenQueryUse.workspace_id == workspace_id, GoldenQueryUse.ok.is_(True),
               GoldenQueryUse.created_at >= since)
        .group_by(GoldenQueryUse.item_id))
    return {i: int(n) for i, n in rows}


def semantic_sources(s: Session, workspace_id: uuid.UUID) -> dict[str, list[SemanticSource]]:
    """Connection name → its dbt and Cube sources (a source with no connection is listed under
    ``""``)."""
    out: dict[str, list[SemanticSource]] = {}
    rows = s.execute(
        select(ContextSource.id, ContextSource.name, ContextSource.kind, Connection.name)
        .outerjoin(Connection, Connection.id == ContextSource.connection_id)
        .where(ContextSource.workspace_id == workspace_id,
               ContextSource.kind.in_(SEMANTIC_KINDS))
        .order_by(ContextSource.name))
    for sid, name, kind, conn in rows:
        out.setdefault(conn or "", []).append(SemanticSource(sid, name, kind))
    return out


def table_info(s: Session, source: SemanticSource, table: str) -> TableInfo | None:
    """The source's asset doc for ``table``: the dbt model (or Cube cube) that builds it."""
    rows = s.execute(
        select(ContextVersion.meta)
        .join(ContextItem, ContextItem.current_version_id == ContextVersion.id)
        .where(ContextItem.source_id == source.id, ContextItem.type == "asset_doc",
               ContextItem.state != "deprecated"))
    for (meta,) in rows:
        asset = ((meta or {}).get("source") or {}).get("asset") or {}
        fqn = str(asset.get("fqn") or "")
        if not fqn or not same_table(fqn, table):
            continue
        sm = asset.get("source_meta") or {}
        rtype = sm.get("resource_type")
        if source.kind == "dbt" and rtype not in (None, "model", "snapshot", "seed"):
            continue
        cols = {str(c.get("name", "")).lower(): str(c.get("data_type") or "").lower()
                for c in asset.get("columns") or []}
        grain = asset.get("grain") or []
        pk = grain[0] if isinstance(grain, list) and len(grain) == 1 else None
        if pk is None:
            pk = next((str(c["name"]) for c in asset.get("columns") or []
                       if c.get("unique") and c.get("required")), None)
        return TableInfo(fqn=fqn, name=str(asset.get("name") or fqn.rsplit(".", 1)[-1]),
                         path=sm.get("path"), resource_type=rtype, column_types=cols,
                         primary_key=pk)
    return None


def _emitted(s: Session, workspace_id: uuid.UUID, dedupe: str) -> bool:
    return s.scalar(select(Signal.id).where(
        Signal.workspace_id == workspace_id, Signal.kind.in_(KINDS),
        Signal.payload["dedupe"].astext == dedupe).limit(1)) is not None


# --- detection -------------------------------------------------------------------------------


def detect_metric_candidates(
    s: Session, workspace_id: uuid.UUID, cfg: CurationConfig, *, now: datetime | None = None,
) -> MetricReport:
    from satchel.curation.golden_eval import golden_pass_since
    from satchel.curation.patterns import dialects

    now = now or datetime.now(UTC)
    report = MetricReport()
    golden = [g for g in _published_golden(s, workspace_id) if g.query.sql]
    if not golden:
        return report
    users = _users(s, workspace_id, now - timedelta(days=cfg.metric_window_days))
    passing = golden_pass_since(s, workspace_id)
    eval_cutoff = now - timedelta(days=cfg.metric_eval_days)
    dialect_of = dialects(s, workspace_id)
    sources = semantic_sources(s, workspace_id)
    published = load_published(s)
    try:
        mdl = merge_manifests(published) if published else None
    except SemanticError:
        mdl = None
    model_keys: dict[str, str] = {}
    for p in published:
        for cube in p.mdl.get("cubes") or []:
            model_keys.setdefault(cube["name"], p.key)

    for g in golden:
        report.considered += 1
        n_users = users.get(g.item.id, 0)
        if n_users < cfg.metric_min_users:
            report.skip("too few users")
            continue
        since = passing.get(g.item.key)
        if since is None or since > eval_cutoff:
            report.skip("eval not passing long enough")
            continue
        conn = g.query.connection or ""
        try:
            shape = analyze(str(g.query.sql), dialect_of.get(conn))
        except NotAMetric:
            report.skip("not a single aggregation")
            continue
        base = {"item": g.item.key, "version": g.version.seq, "users": n_users,
                "question": g.query.question, "connection": conn or None,
                "shape": describe(shape)}
        covering = find_covering_metric(mdl, shape, model_keys) if mdl else None
        if covering is not None:
            if shape.window:
                report.skip("covered, but filtered relative to today")
                continue
            dedupe = f"{AVAILABLE}:{g.item.key}@v{g.version.seq}:{covering.metric}"
            if _emitted(s, workspace_id, dedupe):
                continue
            s.add(Signal(
                workspace_id=workspace_id, kind=AVAILABLE, source="implicit",
                payload={**base, "dedupe": dedupe, "metric": covering.metric,
                         "cube": covering.cube, "model_key": covering.model_key,
                         "metric_query": covering.metric_query},
                item_ids=[g.item.id]))
            report.available += 1
            continue
        srcs = sources.get(conn, []) or (sources.get("", []) if not conn else [])
        target = next(((src, info) for src in srcs
                       if (info := table_info(s, src, shape.table)) is not None), None)
        if target is None:
            report.skip("no dbt or Cube source for the table")
            continue
        src, info = target
        dedupe = f"{CANDIDATE}:{g.item.key}@v{g.version.seq}"
        if _emitted(s, workspace_id, dedupe):
            continue
        s.add(Signal(
            workspace_id=workspace_id, kind=CANDIDATE, source="implicit",
            payload={**base, "dedupe": dedupe, "source": src.name, "source_kind": src.kind,
                     "source_id": str(src.id), "model": info.name},
            item_ids=[g.item.id]))
        report.candidates += 1
    s.flush()
    log.info("metric candidates: %s", report.line())
    return report


# --- drafting --------------------------------------------------------------------------------


def _golden_of(s: Session, sig: Signal) -> _Golden | None:
    key = str(sig.payload.get("item") or "")
    row = s.execute(release_items_stmt(None).where(
        ContextItem.workspace_id == sig.workspace_id, ContextItem.key == key)).first()
    if row is None:
        return None
    item, ver = row
    try:
        q = GoldenQuery.model_validate(yaml.safe_load(ver.body))
    except Exception:  # noqa: BLE001
        return None
    return _Golden(item, ver, q)


def metric_change(s: Session, sug: Suggestion, sig: Signal) -> tuple[
    SuggestionChange | None, str
]:
    """The ``promote_to_metric`` change: the YAML file to add to the dbt or Cube project."""
    from satchel.curation.patterns import dialects

    g = _golden_of(s, sig)
    if g is None or not g.query.sql:
        return None, "the golden query is no longer published"
    conn = g.query.connection or ""
    try:
        shape = analyze(g.query.sql, dialects(s, sug.workspace_id).get(conn))
    except NotAMetric as e:
        return None, f"the golden query is not a metric: {e}"
    src_row = s.get(ContextSource, uuid.UUID(str(sig.payload.get("source_id"))))
    if src_row is None:
        return None, "the source is gone"
    source = SemanticSource(src_row.id, src_row.name, src_row.kind)
    info = table_info(s, source, shape.table)
    if info is None:
        return None, f"{source.name} no longer describes {shape.table}"
    published = load_published(s)
    taken = {str(m["name"]) for p in published for c in p.mdl.get("cubes") or []
             for m in c.get("measures") or []}
    name = metric_name(shape, taken)
    types: dict[str, str] = {p.name: str(p.type) for p in g.query.parameters}
    write = dbt_yaml if source.kind == "dbt" else cube_yaml
    body = write(shape, info, name, g.query.question, g.item.key, types)
    path = proposed_path(source, info, name)
    users = int(sig.payload.get("users") or 0)
    window = (" Its filters relative to today (" + "; ".join(shape.window) + ") say which "
              "period was asked about, so they are left out of the definition."
              if shape.window else "")
    return SuggestionChange(
        suggestion_id=sug.id, op="promote_to_metric", target_item_id=g.item.id,
        item_type="golden_query", proposed_body=body,
        proposed_meta={"format": source.kind, "source": source.name, "path": path,
                       "metric": name, "model": info.name, "golden_key": g.item.key,
                       "golden_seq": g.version.seq},
        rationale=(
            f"{g.item.key} was used by {users} people and its eval case keeps passing, and its "
            f"SQL is one {shape.measure.agg.replace('_', ' ')} over {shape.table}. As a "
            f"{'dbt' if source.kind == 'dbt' else 'Cube'} metric it is defined once, in the "
            "project that owns the data. Add the file to the project through its normal "
            "review; after the next sync Satchel proposes rewriting the golden query to use "
            f"the metric.{window}"),
    ), ""


def rewrite_change(s: Session, sug: Suggestion, sig: Signal) -> tuple[
    SuggestionChange | None, str
]:
    """An ``update_item`` that rewrites the golden query to ask the metric."""
    from satchel.curation.suggest import _yaml_dump

    g = _golden_of(s, sig)
    if g is None:
        return None, "the golden query is no longer published"
    mq = sig.payload.get("metric_query")
    if not isinstance(mq, dict):
        return None, "no metric query"
    out: dict[str, Any] = {"question": g.query.question}
    if g.query.variants:
        out["variants"] = list(g.query.variants)
    # JSONB does not keep key order: put the metric query back in reading order.
    order = ("metrics", "dimensions", "filters", "order_by", "limit")
    mq = {k: mq[k] for k in (*order, *sorted(set(mq) - set(order))) if k in mq}
    if isinstance(mq.get("filters"), list):
        mq["filters"] = [{k: f[k] for k in ("dimension", "operator", "value") if k in f}
                         if isinstance(f, dict) else f for f in mq["filters"]]
    if isinstance(mq.get("order_by"), list):
        mq["order_by"] = [{k: o[k] for k in ("member", "direction") if k in o}
                          if isinstance(o, dict) else o for o in mq["order_by"]]
    out["metric_query"] = mq
    if g.query.connection:
        out["connection"] = g.query.connection
    if g.query.parameters:
        out["parameters"] = [p.model_dump(exclude_none=True, exclude_defaults=True)
                             for p in g.query.parameters]
    if g.query.verified_by:
        out["verified_by"] = g.query.verified_by
    body = _yaml_dump(out)
    try:
        GoldenQuery.model_validate(yaml.safe_load(body))
    except Exception as e:  # noqa: BLE001
        return None, f"the rewritten golden query is invalid: {e}"
    metric = str(sig.payload.get("metric"))
    return SuggestionChange(
        suggestion_id=sug.id, op="update_item", target_item_id=g.item.id,
        item_type="golden_query", proposed_body=body, proposed_meta=dict(g.version.meta or {}),
        rationale=(
            f"The published metric {metric} computes the same number as this query's SQL (same "
            "table, aggregation and filters), so the golden query can ask the metric instead "
            "and stay in step with its definition. The SQL stays in the version history, and "
            "the golden query's eval case still compares results with it."),
    ), ""
