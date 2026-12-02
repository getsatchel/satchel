"""Golden queries graduating to the semantic layer (query-patterns phase 3): the SQL read as a
metric, ``metric_candidate`` / ``metric_available`` detection, the dbt and Cube YAML, the rewrite
to a parameterised ``metric_query`` (same rows as the SQL), and ``run_golden_query`` on it.

``test_dbt_parse_accepts_the_proposal_and_the_sync_closes_the_loop`` runs the real ``dbt parse``
when dbt is installed (``SATCHEL_TEST_DBT`` or ``dbt`` on the PATH) and is skipped otherwise."""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml
from fastapi.testclient import TestClient
from mcp.client.session import ClientSession
from sqlalchemy import Engine, select

from satchel.api.app import create_app
from satchel.core.item_types import GoldenQuery
from satchel.curation.config import CurationConfig
from satchel.curation.golden_eval import SUITE_KEY, case_id_for
from satchel.curation.metric_shape import NotAMetric, analyze, parse_measure_sql
from satchel.curation.metrics import detect_metric_candidates
from satchel.curation.run import run_curation
from satchel.data.connections import add_connection
from satchel.data.crawl import crawl_connection
from satchel.data.golden_params import ParamError, bind, bind_metric_query
from satchel.data.semantic import build_cube_query, compile_query, load_published, merge_manifests
from satchel.evals.store import save_suite
from satchel.evals.suite import Case, Rubric, Suite
from satchel.mcp.auth import create_token, verify_token
from satchel.settings import Settings
from satchel.sources.service import add_source, sync_source
from satchel.store.db import admin_session, workspace_session
from satchel.store.models import (
    AppUser,
    ContextItem,
    EvalCaseResult,
    EvalRun,
    GoldenQueryUse,
    Release,
    Signal,
    Suggestion,
    SuggestionChange,
    SuggestionSignal,
    ToolCall,
)
from satchel.store.models import Session as SessionRow
from satchel.sync import import_context
from tests.helpers import build_jaffle_db, copy_example, unique_slug
from tests.test_curation import EMB
from tests.test_data_plane import result_rows, rid_of, start
from tests.test_mcp import Env, call, text_of, with_client

DBT_FIX = Path(__file__).parent / "fixtures" / "dbt"
DBT_PROJECT = Path(__file__).parents[2] / "examples" / "jaffle-shop" / "dbt"

REV = "queries/revenue-by-month-for-a-period.yaml"
REV_SQL = ("select date_trunc('month', order_date) as month, sum(amount) / 100.0 as revenue "
           "from analytics.orders where status not in ('returned', 'return_pending') "
           "and customer_id <> 0 and order_date >= :start and order_date < :end "
           "group by 1 order by 1")
CUST = "queries/customers-by-status.yaml"
CUST_SQL = ("select status, count(distinct customer_id) as customers from analytics.orders "
            "where order_date >= :start and order_date < :end group by status order by status")
METRIC = "queries/revenue-by-month-metric.yaml"
DATES = [{"name": "start", "type": "date"}, {"name": "end", "type": "date"}]
PERIOD = {"start": "2025-01-01", "end": "2025-07-01"}


# ---- shape analysis (no database) -------------------------------------------------------------


def test_measures_compare_across_sql_and_semantic_forms() -> None:
    shape = analyze(REV_SQL, "duckdb")
    assert shape.table == "analytics.orders" and shape.measure.agg == "sum"
    assert [(d.column, d.grain) for d in shape.dims] == [("order_date", "month")]
    assert [(p.column, p.operator, p.param) for p in shape.params] == [
        ("order_date", "gte", "start"), ("order_date", "lt", "end")]
    # The dbt adapter inlines filters into a CASE; the hand-written MDL filters its base model.
    dbt_form = parse_measure_sql("SUM(CASE WHEN (status NOT IN ('returned', 'return_pending') "
                                 "AND customer_id <> 0) THEN amount / 100.0 END)")
    mdl_form = parse_measure_sql("SUM(amount) / 100.0", [
        "NOT status IN ('returned', 'return_pending')", "customer_id <> 0"])
    assert shape.measure == dbt_form == mdl_form
    assert parse_measure_sql("SUM(amount)") != shape.measure


def test_relative_dates_are_the_window_not_the_definition() -> None:
    doc = yaml.safe_load(copy_example_query("monthly-revenue.yaml"))
    shape = analyze(doc["sql"], "duckdb")
    assert len(shape.window) == 2 and all("CURRENT_DATE" in w for w in shape.window)
    assert not any("order_date" in f for f in shape.measure.filters)


def copy_example_query(name: str) -> str:
    return (Path(__file__).parents[2] / "examples" / "jaffle-shop" / "context" / "queries"
            / name).read_text()


@pytest.mark.parametrize(("sql", "why"), [
    ("select a, sum(x), count(*) from t group by a", "more than one aggregation"),
    ("select a, sum(x) from t join u on t.id = u.id group by a", "joins"),
    ("select a, sum(x) over () from t", "window function"),
    ("with c as (select * from t) select sum(x) from c", "CTE"),
    ("select a, sum(x) from t where a = lower(:p) group by a", "cannot express"),
    ("select a, b, sum(x) from t group by a", "GROUP BY"),
    ("select a, sum(x) from t group by a having sum(x) > 1", "HAVING"),
])
def test_what_is_not_a_metric(sql: str, why: str) -> None:
    with pytest.raises(NotAMetric, match=why):
        analyze(sql)


def test_metric_query_parameters_validate_and_bind() -> None:
    mq = {"metrics": ["revenue"], "dimensions": ["order_date:month"],
          "filters": [{"dimension": "order_date", "operator": "gte", "value": ":start"},
                      {"dimension": "order_date", "operator": "lt", "value": ":end"},
                      {"dimension": "status", "operator": "in", "value": ":statuses"}]}
    params = [*DATES, {"name": "statuses", "type": "text", "list": True,
                       "default": ["completed"]}]
    q = GoldenQuery.model_validate({"question": "q", "metric_query": mq, "parameters": params})
    bound, values = bind_metric_query(q.metric_query or {}, q.parameters, PERIOD)
    assert [f["value"] for f in bound["filters"]] == ["2025-01-01", "2025-07-01", ["completed"]]
    assert values["statuses"] == ["completed"] and mq["filters"][0]["value"] == ":start"
    with pytest.raises(ParamError, match="must be a date"):
        bind_metric_query(mq, q.parameters, {"start": "soon", "end": "2025-07-01"})
    with pytest.raises(ValueError, match="undeclared parameters: statuses"):
        GoldenQuery.model_validate({"question": "q", "metric_query": mq, "parameters": DATES})
    with pytest.raises(ValueError, match="not used in metric_query: other"):
        GoldenQuery.model_validate({"question": "q", "metric_query": mq, "parameters": [
            *params, {"name": "other", "type": "text"}]})


# ---- end to end ---------------------------------------------------------------------------------


@pytest.fixture(scope="module", autouse=True)
def result_dir(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    d = tmp_path_factory.mktemp("results")
    mp = pytest.MonkeyPatch()
    mp.setenv("SATCHEL_RESULT_DIR", str(d))
    yield d
    mp.undo()


class MetricsEnv(Env):
    warehouse: Path
    dbt_dir: Path


def _golden(path: Path, key: str, question: str, body: dict[str, Any]) -> None:
    (path / key).write_text(yaml.safe_dump({"question": question, "connection": "warehouse",
                                            **body}, sort_keys=False))


@pytest.fixture(scope="module")
def env(app_engine: Engine, tmp_path_factory: pytest.TempPathFactory) -> MetricsEnv:
    wh = build_jaffle_db(tmp_path_factory.mktemp("wh") / "jaffle.duckdb")
    slug = unique_slug("gm")
    repo = copy_example(tmp_path_factory.mktemp("gm"))
    _golden(repo, REV, "Revenue by month for a period", {"sql": REV_SQL, "parameters": DATES})
    _golden(repo, CUST, "Customers by order status for a period",
            {"sql": CUST_SQL, "parameters": DATES})
    _golden(repo, METRIC, "Revenue by month (metric)", {
        "metric_query": {"metrics": ["orders.revenue"], "dimensions": ["order_date:month"],
                         "filters": [{"dimension": "order_date", "operator": "gte",
                                      "value": ":start"},
                                     {"dimension": "order_date", "operator": "lt",
                                      "value": ":end"}],
                         "order_by": [{"member": "order_date", "direction": "asc"}]},
        "parameters": DATES})
    r = import_context(repo, slug, embedder=EMB, engine=app_engine)
    add_connection(slug, "warehouse", "duckdb", {"path": str(wh)}, engine=app_engine)
    crawl_connection(slug, "warehouse", engine=app_engine)
    dbt_dir = tmp_path_factory.mktemp("dbt")
    for n in ("manifest", "semantic_manifest", "catalog"):
        shutil.copy(DBT_FIX / f"{n}.json", dbt_dir / f"{n}.json")
    add_source(slug, "dbt", "jaffle", {
        **{n: str(dbt_dir / f"{n}.json") for n in ("manifest", "semantic_manifest", "catalog")},
        "connection": "warehouse", "publish": "auto"}, engine=app_engine)
    sync_source(slug, "jaffle", embedder=EMB, engine=app_engine)
    email = f"{slug}@example.com"
    raw, _ = create_token(slug, email, "t", engine=app_engine)
    p = verify_token(raw, engine=app_engine)
    assert p is not None
    e = MetricsEnv(app_engine, slug, r.workspace_id, email, p)
    e.warehouse, e.dbt_dir = wh, dbt_dir
    for key in (REV, CUST):
        used_by(e, key, 10)
    runs(e, {REV: "pass", CUST: "pass"}, days=[45, 20, 0])
    return e


def item_id(env: Env, key: str) -> uuid.UUID:
    with admin_session(engine=env.engine) as s:
        return s.scalars(select(ContextItem.id).where(
            ContextItem.workspace_id == env.workspace_id, ContextItem.key == key)).one()


def used_by(env: Env, key: str, people: int) -> None:
    iid = item_id(env, key)
    with admin_session(engine=env.engine) as s:
        for _ in range(people):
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
            s.add(GoldenQueryUse(workspace_id=env.workspace_id, item_id=iid, tool_call_id=tc.id,
                                 user_id=uid, via="tool", params=PERIOD))


def runs(env: Env, outcomes: dict[str, str], *, days: list[int]) -> None:
    """Completed runs of the Golden queries suite, ``days`` ago, each grading every golden query
    in ``outcomes`` with its outcome."""
    with admin_session(engine=env.engine) as s:
        row, _ = save_suite(s, env.workspace_id, Suite(id=SUITE_KEY, name="Golden queries", cases=[
            Case(id=case_id_for(k), prompt="q", rubrics=[Rubric(grader="sql_equivalent",
                                                                expected_sql="select 1")])
            for k in outcomes]))
        rel = s.scalars(select(Release.id).where(Release.workspace_id == env.workspace_id)).first()
        assert rel is not None
        for d in days:
            done = datetime.now(UTC) - timedelta(days=d, minutes=1)
            run = EvalRun(workspace_id=env.workspace_id, suite_id=row.id, release_id=rel,
                          status="completed", started_at=done - timedelta(minutes=1),
                          finished_at=done)
            s.add(run)
            s.flush()
            for k, outcome in outcomes.items():
                s.add(EvalCaseResult(workspace_id=env.workspace_id, run_id=run.id,
                                     case_key=case_id_for(k), attempt=1, outcome=outcome))


def changes_for(env: Env, key: str, kind: str) -> list[tuple[Suggestion, SuggestionChange]]:
    with admin_session(engine=env.engine) as s:
        rows = s.execute(
            select(Suggestion, SuggestionChange)
            .join(SuggestionChange, SuggestionChange.suggestion_id == Suggestion.id)
            .join(SuggestionSignal, SuggestionSignal.suggestion_id == Suggestion.id)
            .join(Signal, Signal.id == SuggestionSignal.signal_id)
            .where(Suggestion.workspace_id == env.workspace_id, Signal.kind == kind,
                   Signal.payload["item"].astext == key)).all()
        s.expunge_all()
        return [(a, b) for a, b in rows]


def curate(env: Env) -> Any:
    rep = run_curation(env.workspace_id, engine=env.engine, embedder=EMB, use_llm=False)
    assert rep is not None and rep.errors == []
    return rep


def same_rows(env: MetricsEnv, sql: str, metric_query: dict[str, Any], params: list[Any],
              values: dict[str, Any]) -> tuple[list[Any], list[Any]]:
    """The golden SQL's rows and the metric query's rows, for the same parameter values."""
    gq = GoldenQuery.model_validate({"question": "q", "sql": sql, "parameters": params})
    bound_sql, _ = bind(sql, gq.parameters, values, "duckdb")
    mq, _ = bind_metric_query(metric_query, gq.parameters, values)
    with workspace_session(env.workspace_id, engine=env.engine) as s:
        mdl = merge_manifests(load_published(s))
    q = build_cube_query(mdl, mq["metrics"], mq.get("dimensions", []), mq.get("filters", []),
                         mq.get("order_by", []), mq.get("limit"))
    compiled = compile_query(mdl, q, "duckdb")
    con = duckdb.connect(str(env.warehouse), read_only=True)
    try:
        a = con.execute(bound_sql).fetchall()
        b = con.execute(compiled.sql).fetchall()
    finally:
        con.close()

    def norm(rows: list[Any]) -> list[Any]:
        out = []
        for r in rows:
            out.append(tuple(x.date() if isinstance(x, datetime) else
                             round(float(x), 6) if isinstance(x, int | float) and
                             not isinstance(x, bool) else x for x in r))
        return sorted(out, key=repr)

    return norm(a), norm(b)


def test_a_golden_query_an_existing_metric_computes_is_rewritten_to_it(env: MetricsEnv) -> None:
    curate(env)
    (sug, change), = changes_for(env, REV, "metric_available")
    assert sug.source == "golden" and "revenue" in sug.title
    assert change.op == "update_item" and change.target_item_id == item_id(env, REV)
    doc = yaml.safe_load(change.proposed_body)
    assert "sql" not in doc and doc["parameters"] == DATES
    mq = doc["metric_query"]
    assert mq["metrics"] in (["sales.revenue"], ["orders.revenue"])  # two cubes define revenue
    assert {f["value"] for f in mq["filters"]} == {":start", ":end"}
    a, b = same_rows(env, REV_SQL, mq, DATES, PERIOD)
    assert a and a == b
    # Emitted once per golden query version.
    curate(env)
    assert len(changes_for(env, REV, "metric_available")) == 1


def test_a_new_metric_is_proposed_as_dbt_yaml(env: MetricsEnv) -> None:
    curate(env)
    (sug, change), = changes_for(env, CUST, "metric_candidate")
    assert change.op == "promote_to_metric" and sug.title.startswith("Propose a metric")
    meta = change.proposed_meta
    assert meta["format"] == "dbt" and meta["source"] == "jaffle" and meta["model"] == "orders"
    assert meta["path"].endswith(f"satchel_{meta['metric']}.yml")
    doc = yaml.safe_load(change.proposed_body)
    (sm,) = doc["semantic_models"]
    assert sm["model"] == "ref('orders')" and sm["defaults"] == {"agg_time_dimension":
                                                                 "order_date"}
    assert sm["measures"] == [{"name": "distinct_customer", "agg": "count_distinct",
                               "expr": "customer_id"}]
    assert {d["name"]: d["type"] for d in sm["dimensions"]} == {
        "status": "categorical", "order_date": "time"}
    assert doc["metrics"][0]["type_params"] == {"measure": "distinct_customer"}

    # Accepting records the decision; the file goes to the dbt project by hand.
    users = {}
    with admin_session(engine=env.engine) as s:
        uid = uuid.uuid4()
        s.add(AppUser(id=uid, workspace_id=env.workspace_id, role="curator",
                      email=f"cur-{uid.hex[:6]}@x.test"))
        users["curator"] = uid
    client = TestClient(create_app(env.engine, EMB, settings=Settings(dev_auth=True),
                                   mcp=False))
    h = {"X-Satchel-Workspace": env.slug, "X-Satchel-User": str(users["curator"])}
    detail = client.get(f"/v1/suggestions/{sug.id}", headers=h).json()
    (c,) = detail["changes"]
    assert c["op"] == "promote_to_metric" and c["proposed_meta"]["path"] == meta["path"]
    r = client.post(f"/v1/suggestions/{sug.id}/changes/{change.id}/accept", headers=h, json={})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["edit_in_git"] is True and meta["path"] in out["message"]
    assert out["change"]["status"] == "applied"


def test_thresholds_hold_back_graduation(env: MetricsEnv) -> None:
    with workspace_session(env.workspace_id, engine=env.engine) as s:
        rep = detect_metric_candidates(s, env.workspace_id, CurationConfig(metric_min_users=11))
        assert rep.candidates == rep.available == 0 and rep.skipped["too few users"] >= 2
        rep = detect_metric_candidates(s, env.workspace_id, CurationConfig(metric_eval_days=60))
        assert rep.skipped["eval not passing long enough"] >= 2
        s.rollback()
    # A failure in the latest run breaks the streak (REV: its rewrite was already proposed, and
    # CUST's streak is still needed by the dbt test below).
    runs(env, {REV: "fail", CUST: "pass"}, days=[0])
    with workspace_session(env.workspace_id, engine=env.engine) as s:
        rep = detect_metric_candidates(s, env.workspace_id, CurationConfig())
        assert rep.skipped["eval not passing long enough"] == 1
        s.rollback()


def test_run_golden_query_runs_a_parameterised_metric_query(env: MetricsEnv) -> None:
    q = "revenue by month in the first half of 2025"

    async def fn(c: ClientSession) -> tuple[str, str]:
        await c.initialize()
        sid = await start(c, q)
        ok = await call(c, "run_golden_query", session_id=sid, question=q, key=METRIC,
                        params=PERIOD)
        bad = await call(c, "run_golden_query", session_id=sid, question=q, key=METRIC,
                         params={"start": "2025-01-01"})
        return text_of(ok), text_of(bad)

    ok, bad = with_client(env, fn)
    rows = result_rows(env, rid_of(ok))
    assert len(rows) == 6 and ":end is required" in bad
    months = sorted(r[0] if isinstance(r[0], date) else r[0] for r in rows)
    assert str(months[0]).startswith("2025-01")
    with admin_session(engine=env.engine) as s:
        use = s.scalars(select(GoldenQueryUse).where(
            GoldenQueryUse.item_id == item_id(env, METRIC))).one()
        assert use.ok and use.params == PERIOD


def _dbt() -> list[str] | None:
    exe = os.environ.get("SATCHEL_TEST_DBT") or shutil.which("dbt")
    if not exe:
        return None
    try:
        subprocess.run([exe, "--version"], check=True, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return [exe]


def test_dbt_parse_accepts_the_proposal_and_the_sync_closes_the_loop(
    env: MetricsEnv, tmp_path: Path
) -> None:
    dbt = _dbt()
    if dbt is None:
        pytest.skip("dbt is not installed (set SATCHEL_TEST_DBT to a dbt executable)")
    curate(env)
    (_, change), = changes_for(env, CUST, "metric_candidate")
    project = tmp_path / "dbt"
    shutil.copytree(DBT_PROJECT, project, ignore=shutil.ignore_patterns(
        "target", "logs", "*.duckdb", ".python-version"))
    dest = project / change.proposed_meta["path"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(change.proposed_body)
    run = subprocess.run([*dbt, "parse", "--profiles-dir", "."], cwd=project, text=True,
                         capture_output=True, timeout=300,
                         env={**os.environ, "DBT_DUCKDB_PATH": str(env.warehouse)})
    assert run.returncode == 0, run.stdout + run.stderr

    # The metric lands: the next sync brings it in, the next pass proposes the rewrite.
    for n in ("manifest", "semantic_manifest"):
        shutil.copy(project / "target" / f"{n}.json", env.dbt_dir / f"{n}.json")
    sync_source(env.slug, "jaffle", embedder=EMB, engine=env.engine)
    curate(env)
    (_, rw), = changes_for(env, CUST, "metric_available")
    mq = yaml.safe_load(rw.proposed_body)["metric_query"]
    assert mq["metrics"] == [change.proposed_meta["metric"]]
    a, b = same_rows(env, CUST_SQL, mq, DATES, PERIOD)
    assert a and a == b


def test_cube_yaml_loads_as_the_same_measure(tmp_path: Path) -> None:
    """The proposed Cube file, added to the jaffle Cube model, is read by satchel's Cube adapter
    as a queryable measure equal to the golden query's, and returns the same rows."""
    from satchel.curation.metrics import TableInfo, cube_yaml, find_covering_metric
    from tests.test_source_cube import MODEL as CUBE_MODEL
    from tests.test_source_cube import load, tree

    sql = ("select status, sum(amount) / 100.0 as revenue from analytics.orders "
           "where customer_id <> 0 and order_date >= :start and order_date < :end "
           "group by status order by status")
    shape = analyze(sql, "duckdb")
    info = TableInfo(fqn="analytics.orders", name="orders", path=None, resource_type=None,
                     column_types={"order_id": "integer", "order_date": "date",
                                   "status": "varchar", "amount": "integer"},
                     primary_key="order_id")
    body = cube_yaml(shape, info, "total_amount", "Revenue by status", "queries/x.yaml",
                     {"start": "date", "end": "date"})
    snap = load(tree(CUBE_MODEL, **{"cubes/satchel_total_amount.yml": body.encode()}))
    (model,) = snap.semantic_models
    assert "orders_total_amount" in {c["name"] for c in model.mdl["cubes"]}
    covered = find_covering_metric(model.mdl, shape)
    assert covered is not None and covered.cube == "orders_total_amount"
    wh = build_jaffle_db(tmp_path / "jaffle.duckdb")
    con = duckdb.connect(str(wh), read_only=True)
    try:
        mq, _ = bind_metric_query(covered.metric_query, GoldenQuery.model_validate(
            {"question": "q", "sql": sql, "parameters": DATES}).parameters, PERIOD)
        q = build_cube_query(model.mdl, mq["metrics"], mq.get("dimensions", []),
                             mq.get("filters", []), mq.get("order_by", []), mq.get("limit"))
        got = con.execute(compile_query(model.mdl, q, "duckdb").sql).fetchall()
        bound, _ = bind(sql, GoldenQuery.model_validate(
            {"question": "q", "sql": sql, "parameters": DATES}).parameters, PERIOD, "duckdb")
        want = con.execute(bound).fetchall()
    finally:
        con.close()
    assert want and sorted((r[0], round(float(r[1]), 6)) for r in got) == \
        sorted((r[0], round(float(r[1]), 6)) for r in want)
