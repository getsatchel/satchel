"""Golden query usage: ``run_golden_query`` (binding, validation, usage rows), matched run_sql
calls counting as uses, the ranking term and the usage API."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from mcp.client.session import ClientSession
from sqlalchemy import Engine, select

from satchel.api.app import create_app
from satchel.core.item_types import GoldenParam
from satchel.curation.run import run_curation
from satchel.data.connections import add_connection
from satchel.data.crawl import crawl_connection
from satchel.data.golden_params import ParamError, bind
from satchel.mcp.auth import create_token, verify_token
from satchel.retrieval.search import usage_boost
from satchel.settings import Settings
from satchel.store.db import admin_session
from satchel.store.models import AppUser, ContextItem, GoldenQueryUse, ToolCall
from satchel.store.models import Session as SessionRow
from satchel.sync import import_context
from tests.helpers import build_jaffle_db, copy_example, unique_slug
from tests.test_curation import EMB
from tests.test_data_plane import result_rows, rid_of, start
from tests.test_mcp import Env, call, text_of, with_client

KEY = "queries/revenue-by-status.yaml"
SQL = ("select status, sum(amount) as revenue from analytics.orders "
       "where order_date >= :start and order_date < :end and status in (:statuses) "
       "group by status order by status")


@pytest.fixture(scope="module", autouse=True)
def result_dir(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    d = tmp_path_factory.mktemp("results")
    mp = pytest.MonkeyPatch()
    mp.setenv("SATCHEL_RESULT_DIR", str(d))
    yield d
    mp.undo()


@pytest.fixture(scope="module")
def env(app_engine: Engine, tmp_path_factory: pytest.TempPathFactory) -> Env:
    wh = build_jaffle_db(tmp_path_factory.mktemp("wh") / "jaffle.duckdb")
    slug = unique_slug("gq")
    repo = copy_example(tmp_path_factory.mktemp("gq"))
    (repo / KEY).write_text(yaml.safe_dump({
        "question": "Revenue by order status for a period", "connection": "warehouse",
        "sql": SQL,
        "parameters": [
            {"name": "start", "type": "date"}, {"name": "end", "type": "date"},
            {"name": "statuses", "type": "text", "list": True,
             "default": ["completed", "shipped"],
             "allowed": ["placed", "shipped", "completed", "returned", "return_pending"]}],
    }, sort_keys=False))
    r = import_context(repo, slug, embedder=EMB, engine=app_engine)
    add_connection(slug, "warehouse", "duckdb", {"path": str(wh)}, engine=app_engine)
    crawl_connection(slug, "warehouse", engine=app_engine)
    email = f"{slug}@example.com"
    raw, _ = create_token(slug, email, "t", engine=app_engine)
    p = verify_token(raw, engine=app_engine)
    assert p is not None
    return Env(app_engine, slug, r.workspace_id, email, p)


def uses(env: Env) -> list[GoldenQueryUse]:
    with admin_session(engine=env.engine) as s:
        rows = list(s.scalars(select(GoldenQueryUse).where(
            GoldenQueryUse.workspace_id == env.workspace_id).order_by(GoldenQueryUse.id)))
        s.expunge_all()
        return rows


def test_bind_checks_values_and_quotes_text() -> None:
    ps = [GoldenParam(name="start", type="date"), GoldenParam(name="who", type="text"),
          GoldenParam(name="n", type="number", default=5)]
    sql = "select * from t where d >= :start and name = :who and x > :n"
    out, vals = bind(sql, ps, {"start": "2026-01-01", "who": "o'brien; drop table t"},
                     "postgres")
    assert "'o''brien; drop table t'" in out and "x > 5" in out
    assert vals == {"start": "2026-01-01", "who": "o'brien; drop table t", "n": 5}
    for bad, msg in [({"who": "a"}, ":start is required"),
                     ({"start": "March", "who": "a"}, "must be a date"),
                     ({"start": "2026-01-01", "who": "a", "zzz": 1}, "unknown parameters: zzz"),
                     ({"start": "2026-01-01", "who": ["a"]}, "takes one value")]:
        with pytest.raises(ParamError, match=msg):
            bind(sql, ps, bad)


def test_run_golden_query(env: Env, tmp_path: Path) -> None:
    q = "revenue by status in March 2025"

    async def fn(c: ClientSession) -> tuple[str, str, str]:
        await c.initialize()
        names = {t.name for t in (await c.list_tools()).tools}
        assert "run_golden_query" in names
        sid = await start(c, q)
        ok = await call(c, "run_golden_query", session_id=sid, question=q, key=KEY,
                        params={"start": "2025-03-01", "end": "2025-04-01"})
        bad = await call(c, "run_golden_query", session_id=sid, question=q, key=KEY,
                         params={"start": "2025-03-01", "end": "2025-04-01",
                                 "statuses": ["lost"]})
        missing = await call(c, "run_golden_query", session_id=sid, question=q,
                             key="queries/nope.yaml")
        return text_of(ok), text_of(bad), text_of(missing)

    ok, bad, missing = with_client(env, fn)
    rows = result_rows(env, rid_of(ok))
    assert {r[0] for r in rows} <= {"completed", "shipped"} and rows
    assert "must be one of" in bad and "No published golden query" in missing
    (u,) = [u for u in uses(env) if u.via == "tool"]
    assert u.ok and u.params == {"start": "2025-03-01", "end": "2025-04-01",
                                 "statuses": ["completed", "shipped"]}
    with admin_session(engine=env.engine) as s:
        tc = s.get(ToolCall, u.tool_call_id)
        assert tc is not None and tc.tool == "run_golden_query"
        assert "'2025-03-01'" in tc.result_meta["sql"]


def test_matching_run_sql_counts_as_a_use_and_the_api_reports_it(env: Env) -> None:
    q = "revenue by status in May 2025"
    concrete = (SQL.replace(":start", "'2025-05-01'").replace(":end", "'2025-06-01'")
                .replace(":statuses", "'completed'"))

    async def fn(c: ClientSession) -> None:
        await c.initialize()
        sid = await start(c, q)
        await call(c, "run_sql", session_id=sid, question=q, sql=concrete)
        await call(c, "run_sql", session_id=sid, question="something else",
                   sql="select count(*) from analytics.orders")

    with_client(env, fn)
    before = len(uses(env))
    rep = run_curation(env.workspace_id, engine=env.engine, embedder=EMB, use_llm=False)
    assert rep is not None and rep.errors == []
    matched = [u for u in uses(env) if u.via == "match"]
    assert len(uses(env)) == before + 1 and len(matched) == 1
    assert matched[0].params == {"start": "2025-05-01", "end": "2025-06-01",
                                 "status": ["completed"]}
    run_curation(env.workspace_id, engine=env.engine, embedder=EMB, use_llm=False)
    assert len(uses(env)) == before + 1  # idempotent

    with admin_session(engine=env.engine) as s:
        uid = s.scalars(select(AppUser.id).where(AppUser.email == env.email)).one()
    client = TestClient(create_app(env.engine, EMB, settings=Settings(dev_auth=True),
                                   mcp=False))
    h = {"X-Satchel-Workspace": env.slug, "X-Satchel-User": str(uid)}
    body = client.get("/v1/golden-queries/usage", headers=h).json()
    row = next(g for g in body["golden_queries"] if g["key"] == KEY)
    assert body["golden_queries"][0]["key"] == KEY  # most used first
    ok = [u for u in uses(env) if u.ok]
    assert (row["users"], row["calls"], row["via_tool"]) == (
        1, len(ok), sum(u.via == "tool" for u in ok))
    assert row["last_used_at"] is not None
    detail = client.get(f"/v1/golden-queries/usage/{KEY}", headers=h).json()
    assert sum(d["calls"] for d in detail["per_day"]) == len(ok)
    assert detail["top_values"] == []  # the token's user is an analyst, not a curator
    assert client.get("/v1/golden-queries/usage/queries/nope.yaml",
                      headers=h).status_code == 404


def test_usage_boost_is_capped() -> None:
    assert usage_boost(0) == 0.0
    assert 0 < usage_boost(1) < usage_boost(5) < usage_boost(50) == 0.3
    assert json.dumps(usage_boost(1000)) == "0.3"


def test_used_golden_query_ranks_higher(env: Env) -> None:
    from satchel.retrieval.search import search_context
    from satchel.store.db import workspace_session

    def score() -> float:
        with workspace_session(env.workspace_id, engine=env.engine) as s:
            hits = search_context(s, "revenue by order status", embedder=EMB, k=30)
            return next(h.score for h in hits if h.key == KEY)

    before = score()
    with admin_session(engine=env.engine) as s:
        item_id = s.scalars(select(ContextItem.id).where(
            ContextItem.workspace_id == env.workspace_id, ContextItem.key == KEY)).one()
        for _ in range(4):  # distinct people running it
            uid = uuid.uuid4()
            s.add(AppUser(id=uid, workspace_id=env.workspace_id, role="analyst"))
            s.flush()
            sid = uuid.uuid4()
            s.add(SessionRow(id=sid, workspace_id=env.workspace_id, user_id=uid,
                             client="test", question="q"))
            s.flush()
            tc = ToolCall(session_id=sid, tool="run_golden_query", args={})
            s.add(tc)
            s.flush()
            s.add(GoldenQueryUse(workspace_id=env.workspace_id, item_id=item_id,
                                 tool_call_id=tc.id, user_id=uid, via="tool", params={}))
    assert score() > before
