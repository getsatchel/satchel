"""Accepting a golden query adds an eval case to the ``golden-queries`` suite
(``satchel.curation.golden_eval``)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, select

from satchel.curation.golden_eval import SUITE_KEY, add_golden_case, case_id_for
from satchel.evals.store import latest_suite, save_suite, suite_of
from satchel.evals.suite import Case, Rubric, Suite
from satchel.store.db import workspace_session
from satchel.store.models import AuditEvent, EvalSuite
from tests.test_curation import Ws, _changes, _good_session
from tests.test_query_patterns import five_questions, run, settle, sql_for


@pytest.fixture
def ws(app_engine: Engine) -> Ws:
    return Ws(app_engine)


def _accept(ws: Ws, **body: Any) -> dict[str, Any]:
    (sug,) = [x for x in ws.suggestions() if x.source == "golden"]
    (c,) = _changes(ws)
    r = ws.client().post(f"/v1/suggestions/{sug.id}/changes/{c.id}/accept",
                         headers=ws.h("curator"), json=body)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def _suite(ws: Ws) -> Suite | None:
    with workspace_session(ws.id, engine=ws.engine) as s:
        row = latest_suite(s, ws.id, SUITE_KEY)
        return suite_of(row) if row else None


def test_case_ids_from_item_keys() -> None:
    assert case_id_for("queries/revenue-by-region.yaml") == "golden.revenue-by-region"
    assert case_id_for("queries/finance/q1 rev.yml") == "golden.finance.q1-rev"
    assert case_id_for("_odd/key.yaml") == "golden.odd.key"


def test_accepting_a_pattern_adds_a_concrete_case(ws: Ws) -> None:
    settle(ws)
    five_questions(ws)
    run(ws)
    out = _accept(ws)
    case_id = case_id_for(out["item_key"])
    assert out["eval_case"] == case_id and out["eval_case_note"] is None
    assert out["message"] == f"Added eval case {case_id} to Golden queries."
    assert out["change"]["result"]["eval_case"] == case_id
    suite = _suite(ws)
    assert suite is not None and suite.name == "Golden queries"
    (case,) = suite.cases
    assert case.id == case_id and case.tags == ["golden"]
    # The newest call's question and the SQL it actually ran, not the :start template.
    assert case.prompt.startswith("Revenue by region for 2026-")
    month = case.prompt.removeprefix("Revenue by region for ").rstrip("?")
    (rub,) = case.rubrics
    assert rub.grader == "sql_equivalent" and rub.expected_sql == sql_for(month)
    assert ":start" not in (rub.expected_sql or "")
    with workspace_session(ws.id, engine=ws.engine) as s:
        row = latest_suite(s, ws.id, SUITE_KEY)
        assert row is not None and row.managed_by == "ui" and row.version_seq == 1
        assert row.created_by == ws.users["curator"]
    with workspace_session(ws.id, engine=ws.engine) as s:
        actions = list(s.scalars(select(AuditEvent.action)))
    assert "eval.suite.save" in actions


def test_accepting_a_golden_candidate_uses_its_own_sql(ws: Ws) -> None:
    _good_session(ws)
    run(ws)
    out = _accept(ws)
    assert out["eval_case"] == "golden.what-was-revenue-by-month"
    suite = _suite(ws)
    assert suite is not None
    (case,) = suite.cases
    assert case.prompt == "What was revenue by month?"
    (rub,) = case.rubrics
    assert rub.expected_sql is not None and rub.expected_sql.startswith("select date_trunc")
    assert rub.connection == "warehouse"


def test_opting_out_adds_nothing(ws: Ws) -> None:
    _good_session(ws)
    run(ws)
    out = _accept(ws, add_eval_case=False)
    assert out["eval_case"] is None and out["eval_case_note"] is None
    assert _suite(ws) is None


def test_same_key_replaces_and_others_append(ws: Ws) -> None:
    body = "question: Revenue?\nvariants: []\nsql: select 1\nconnection: warehouse\n"
    with workspace_session(ws.id, engine=ws.engine) as s:
        a = add_golden_case(s, ws.id, None, "queries/rev.yaml", body, [])
        b = add_golden_case(s, ws.id, None, "queries/rev.yaml", body.replace("1", "2"), [])
        c = add_golden_case(s, ws.id, None, "queries/other.yaml", body, [])
        again = add_golden_case(s, ws.id, None, "queries/other.yaml", body, [])
    assert a.case_id == b.case_id == "golden.rev" and c.case_id == "golden.other"
    assert (a.suite_version, b.suite_version, c.suite_version) == (1, 2, 3)
    assert again.created is False and again.suite_version == 3
    suite = _suite(ws)
    assert suite is not None
    assert [x.id for x in suite.cases] == ["golden.rev", "golden.other"]
    assert suite.cases[0].rubrics[0].expected_sql == "select 2"


def test_metric_query_and_parameterised_without_example(ws: Ws) -> None:
    metric = "question: Revenue?\nmetric_query: {metrics: [revenue]}\n"
    templ = ("question: Revenue since?\nsql: select * from t where d >= :start\n"
             "parameters: [{name: start, type: date}]\n")
    with workspace_session(ws.id, engine=ws.engine) as s:
        m = add_golden_case(s, ws.id, None, "queries/m.yaml", metric, [])
        t = add_golden_case(s, ws.id, None, "queries/t.yaml", templ, [])
    assert m.case_id is None and m.note is None
    assert t.case_id is None and t.note is not None and "parameterised" in t.note
    assert _suite(ws) is None


def test_git_managed_suite_is_left_alone(ws: Ws) -> None:
    git_suite = Suite(id=SUITE_KEY, name="Golden queries", cases=[Case(
        id="mine", prompt="q", rubrics=[Rubric(grader="sql_equivalent", expected_sql="select 1")])])
    with workspace_session(ws.id, engine=ws.engine) as s:
        save_suite(s, ws.id, git_suite, managed_by="git")
    _good_session(ws)
    run(ws)
    out = _accept(ws)
    assert out["eval_case"] is None and "managed in git" in out["eval_case_note"]
    assert "managed in git" in out["message"]
    assert out["item_key"] == "queries/what-was-revenue-by-month.yaml"  # the draft still saved
    with workspace_session(ws.id, engine=ws.engine) as s:
        rows = list(s.scalars(select(EvalSuite).where(EvalSuite.key == SUITE_KEY)))
        assert len(rows) == 1 and [c.id for c in suite_of(rows[0]).cases] == ["mine"]
