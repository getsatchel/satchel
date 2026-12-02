"""A golden query whose eval case fails is stale: lower in search, a hygiene finding, and
flagged in the usage API."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from satchel.curation.config import CurationConfig
from satchel.curation.golden_eval import SUITE_KEY, case_id_for, golden_eval_status
from satchel.curation.hygiene import run_hygiene
from satchel.evals.store import save_suite
from satchel.evals.suite import Case, Rubric, Suite
from satchel.retrieval.search import search_context
from satchel.store.db import admin_session, workspace_session
from satchel.store.models import EvalCaseResult, EvalRun, Release, Signal
from tests.test_curation import EMB, Ws, jaffle  # noqa: F401

KEY = "queries/monthly-revenue.yaml"


def record_run(ws: Ws, outcomes: dict[str, list[str]], *, age_minutes: int = 0) -> None:
    """A completed run of the Golden queries suite with these per-case attempt outcomes."""
    with admin_session(engine=ws.engine) as s:
        cases = [Case(id=cid, prompt="q", rubrics=[Rubric(grader="sql_equivalent",
                                                          expected_sql="select 1")])
                 for cid in outcomes]
        row, _ = save_suite(s, ws.id, Suite(id=SUITE_KEY, name="Golden queries", cases=cases))
        rel = s.scalars(select(Release.id).where(Release.workspace_id == ws.id)).first()
        assert rel is not None
        done = datetime.now(UTC) - timedelta(minutes=age_minutes)
        run = EvalRun(workspace_id=ws.id, suite_id=row.id, release_id=rel, status="completed",
                      started_at=done - timedelta(minutes=1), finished_at=done)
        s.add(run)
        s.flush()
        for cid, outs in outcomes.items():
            for i, o in enumerate(outs, 1):
                s.add(EvalCaseResult(workspace_id=ws.id, run_id=run.id, case_key=cid,
                                     attempt=i, outcome=o))


def status(ws: Ws) -> dict[str, str]:
    with workspace_session(ws.id, engine=ws.engine) as s:
        return {k: v.outcome for k, v in golden_eval_status(s, ws.id).items()}


def score(ws: Ws) -> float:
    with workspace_session(ws.id, engine=ws.engine) as s:
        hits = search_context(s, "monthly revenue last quarter", embedder=EMB, k=30)
        return next(h.score for h in hits if h.key == KEY)


def test_failing_eval_case_marks_the_golden_query_stale(jaffle: Ws) -> None:  # noqa: F811
    ws = jaffle
    case = case_id_for(KEY)
    assert case == "golden.monthly-revenue"
    assert status(ws) == {}
    before = score(ws)

    # An older passing run is superseded by the latest run, where no attempt passed.
    record_run(ws, {case: ["pass"]}, age_minutes=60)
    assert status(ws) == {KEY: "pass"}
    record_run(ws, {case: ["fail", "error"], "golden.unknown-case": ["fail"]})
    assert status(ws) == {KEY: "fail"}
    assert score(ws) < before

    with admin_session(engine=ws.engine) as s:
        rep = run_hygiene(s, ws.id, CurationConfig(), EMB, None)
        assert rep.emitted.get("golden_eval_failing") == 1
        sig = s.scalars(select(Signal).where(Signal.workspace_id == ws.id,
                                             Signal.kind == "golden_eval_failing")).one()
        assert sig.payload["case"] == case and KEY in sig.payload["text"]
        # Not repeated for the same run.
        assert run_hygiene(s, ws.id, CurationConfig(), EMB, None).emitted.get(
            "golden_eval_failing") is None

    body = ws.client().get("/v1/golden-queries/usage", headers=ws.h("analyst")).json()
    row = next(g for g in body["golden_queries"] if g["key"] == KEY)
    assert (row["eval_case"], row["eval_outcome"]) == (case, "fail")
    detail = ws.client().get(f"/v1/golden-queries/usage/{KEY}", headers=ws.h("analyst")).json()
    assert detail["eval_outcome"] == "fail" and detail["eval_run_id"]

    # Passing again clears it.
    record_run(ws, {case: ["fail", "pass"]})
    assert status(ws) == {KEY: "pass"}
    assert abs(score(ws) - before) < 1e-9
