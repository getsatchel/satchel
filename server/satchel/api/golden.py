"""Golden query usage: how often each golden query answered a question (``golden_query_use``).

* ``GET /v1/golden-queries/usage?days=30``: every golden query with its distinct users, calls
  (through ``run_golden_query`` and matched ``run_sql`` / ``query_metrics``), failures and last
  use, most used first. Any member.
* ``GET /v1/golden-queries/usage/{key}?days=30``: one golden query's calls per day and, for
  curators, the parameter values used most often.
"""

import uuid
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import distinct, func, select

from satchel.api.auth import Auth, Caller
from satchel.curation.golden_eval import GoldenEvalStatus, golden_eval_status
from satchel.store.db import workspace_session
from satchel.store.models import ContextItem, ContextVersion, GoldenQueryUse

Days = Annotated[int, Query(ge=1, le=365)]


class GoldenUsageOut(BaseModel):
    key: str
    state: str
    users: int = Field(description="Distinct people in the period.")
    calls: int = Field(description="Successful runs in the period.")
    via_tool: int = Field(description="Of those, through run_golden_query.")
    failed: int = Field(description="run_golden_query calls that failed (bad values, SQL error).")
    last_used_at: datetime | None = Field(description="Most recent successful use, any time.")
    eval_case: str | None = Field(None, description="Its case in the Golden queries suite.")
    eval_outcome: Literal["pass", "fail", "error"] | None = Field(
        None, description="The case's result in the suite's latest completed run; fail marks "
        "the golden query stale (ranked lower, and a hygiene suggestion).")
    eval_run_id: uuid.UUID | None = None
    eval_at: datetime | None = None


class GoldenUsageList(BaseModel):
    days: int
    golden_queries: list[GoldenUsageOut]


class DayCount(BaseModel):
    day: date
    calls: int


class ParamValues(BaseModel):
    values: dict[str, Any]
    calls: int


class GoldenUsageDetail(GoldenUsageOut):
    days: int
    per_day: list[DayCount]
    top_values: list[ParamValues] = Field(
        default_factory=list, description="Curators only: the parameter values used most.")


def _param_order(s: Any, item: ContextItem) -> list[str]:
    """The golden query's parameter names, as declared (jsonb loses the order)."""
    ver = s.get(ContextVersion, item.current_version_id) if item.current_version_id else None
    try:
        doc = yaml.safe_load(ver.body) if ver is not None else None
    except yaml.YAMLError:
        return []
    params = doc.get("parameters") if isinstance(doc, dict) else None
    return [str(p.get("name")) for p in params or [] if isinstance(p, dict)]


def _ordered(values: dict[str, Any], order: list[str]) -> dict[str, Any]:
    rank = {n: i for i, n in enumerate(order)}
    return dict(sorted(values.items(), key=lambda kv: (rank.get(kv[0], len(rank)), kv[0])))


def make_router(auth: Auth) -> APIRouter:
    r = APIRouter(tags=["golden-queries"])
    Who = Annotated[Caller, Depends(auth.require("explorer"))]
    eng = auth.ctx.engine

    def summary(s: Any, item_ids: list[uuid.UUID], since: datetime) -> dict[uuid.UUID, Any]:
        U = GoldenQueryUse
        rows = s.execute(
            select(U.item_id,
                   func.count(distinct(U.user_id)).filter(U.ok.is_(True), U.created_at >= since),
                   func.count().filter(U.ok.is_(True), U.created_at >= since),
                   func.count().filter(U.ok.is_(True), U.via == "tool", U.created_at >= since),
                   func.count().filter(U.ok.is_(False), U.created_at >= since),
                   func.max(U.created_at).filter(U.ok.is_(True)))
            .where(U.item_id.in_(item_ids)).group_by(U.item_id))
        return {row[0]: row[1:] for row in rows}

    def out(item: ContextItem, stats: Any, ev: GoldenEvalStatus | None) -> dict[str, Any]:
        users, calls, via_tool, failed, last = stats or (0, 0, 0, 0, None)
        return {"key": item.key, "state": item.state, "users": users, "calls": calls,
                "via_tool": via_tool, "failed": failed, "last_used_at": last,
                "eval_case": ev.case_id if ev else None,
                "eval_outcome": ev.outcome if ev else None,
                "eval_run_id": ev.run_id if ev else None,
                "eval_at": ev.finished_at if ev else None}

    @r.get("/v1/golden-queries/usage", response_model=GoldenUsageList)
    def list_usage(who: Who, days: Days = 30) -> GoldenUsageList:
        since = datetime.now(UTC) - timedelta(days=days)
        with workspace_session(who.workspace_id, who.user_id, engine=eng) as s:
            items = list(s.scalars(select(ContextItem).where(
                ContextItem.type == "golden_query", ContextItem.state != "deprecated")))
            stats = summary(s, [i.id for i in items], since)
            evs = golden_eval_status(s, who.workspace_id)
            rows = [GoldenUsageOut(**out(i, stats.get(i.id), evs.get(i.key))) for i in items]
        rows.sort(key=lambda x: (-x.users, -x.calls, x.key))
        return GoldenUsageList(days=days, golden_queries=rows)

    @r.get("/v1/golden-queries/usage/{key:path}", response_model=GoldenUsageDetail)
    def item_usage(key: str, who: Who, days: Days = 30) -> GoldenUsageDetail:
        since = datetime.now(UTC) - timedelta(days=days)
        with workspace_session(who.workspace_id, who.user_id, engine=eng) as s:
            item = s.scalars(select(ContextItem).where(
                ContextItem.key == key, ContextItem.type == "golden_query")).first()
            if item is None:
                raise HTTPException(404, f"no golden query {key}")
            stats = summary(s, [item.id], since).get(item.id)
            day = func.date_trunc("day", GoldenQueryUse.created_at)
            per_day = [DayCount(day=d.date(), calls=n) for d, n in s.execute(
                select(day, func.count())
                .where(GoldenQueryUse.item_id == item.id, GoldenQueryUse.ok.is_(True),
                       GoldenQueryUse.created_at >= since)
                .group_by(day).order_by(day))]
            top: list[ParamValues] = []
            order = _param_order(s, item)
            if who.has_role("curator"):
                seen: Counter[str] = Counter()
                vals: dict[str, dict[str, Any]] = {}
                for (p,) in s.execute(
                    select(GoldenQueryUse.params)
                    .where(GoldenQueryUse.item_id == item.id, GoldenQueryUse.ok.is_(True),
                           GoldenQueryUse.created_at >= since, GoldenQueryUse.params != {})):
                    k = repr(sorted(p.items()))
                    seen[k] += 1
                    vals[k] = p
                top = [ParamValues(values=_ordered(vals[k], order), calls=n)
                       for k, n in seen.most_common(10)]
            ev = golden_eval_status(s, who.workspace_id).get(item.key)
            return GoldenUsageDetail(**out(item, stats, ev), days=days, per_day=per_day,
                                     top_values=top)

    return r
