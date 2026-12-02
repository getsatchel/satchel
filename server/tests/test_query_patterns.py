"""Query patterns (``satchel.curation.patterns``): repeated query shapes become parameterised
golden-query suggestions; golden query parameters are validated and rendered."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from sqlalchemy import Engine, select

from satchel.core.item_types import GoldenQuery
from satchel.core.render import render_golden_query
from satchel.curation.run import run_curation
from satchel.store.db import admin_session
from satchel.store.models import Signal, ToolCall, Workspace
from tests.test_curation import EMB, Ws, _add_item, _changes, _turn


@pytest.fixture
def ws(app_engine: Engine) -> Ws:
    return Ws(app_engine)


MONTHS = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]


def sql_for(month: str, region: str = "north") -> str:
    y, m = month.split("-")
    end = f"{y}-{int(m) + 1:02d}-01"
    return ("SELECT region, sum(amount) AS revenue FROM analytics.orders "
            f"WHERE ordered_at >= '{month}-01' AND ordered_at < '{end}' "
            f"AND status IN ('completed', 'shipped') GROUP BY region ORDER BY revenue DESC")


def settle(ws: Ws, **cfg: Any) -> None:
    """Hash embeddings don't read meaning, so the question-similarity check is off unless a
    test turns it on."""
    with admin_session(engine=ws.engine) as s:
        w = s.get(Workspace, ws.id)
        assert w is not None
        w.settings = {"curation": {"pattern_question_similarity": 0.0, **cfg}}


def ask(ws: Ws, user: str, question: str, sql: str, **kw: Any) -> int:
    sid = ws.session(user, question, sensitive=kw.pop("sensitive", False))
    return _turn(ws, sid, 1, question, sql=sql, **kw)


USERS = ["analyst", "u2", "u3", "curator", "explorer"]


def five_questions(ws: Ws) -> None:
    for user, month in zip(USERS, MONTHS, strict=False):
        ask(ws, user, f"Revenue by region for {month}?", sql_for(month))


def run(ws: Ws) -> Any:
    rep = run_curation(ws.id, engine=ws.engine, embedder=EMB, use_llm=False)
    assert rep is not None and rep.errors == []
    return rep


def test_repeated_shape_becomes_a_parameterised_golden_query(ws: Ws) -> None:
    settle(ws)
    five_questions(ws)
    rep = run(ws)
    assert rep.query_patterns == 5
    ids = [sg.payload["tool_call_id"] for sg in _pattern_signals(ws)]
    with admin_session(engine=ws.engine) as s:
        fps = set(s.scalars(select(ToolCall.fingerprint).where(ToolCall.id.in_(ids))))
        assert len(fps) == 1 and next(iter(fps)).startswith("sql:")
    (sug,) = [x for x in ws.suggestions() if x.source == "golden"]
    assert sug.distinct_users == 5 and "5 questions from 5 people" in sug.summary
    (c,) = _changes(ws)
    assert c.op == "promote_golden_query"
    doc = yaml.safe_load(c.proposed_body)
    assert [p["name"] for p in doc["parameters"]] == ["start", "end", "status"]
    assert [p["type"] for p in doc["parameters"]] == ["date", "date", "text"]
    assert doc["parameters"][2]["list"] is True
    assert doc["parameters"][2]["allowed"] == ["completed", "shipped"]
    assert ":start" in doc["sql"] and "'2026-" not in doc["sql"]
    assert doc["question"].startswith("Revenue by region for") and len(doc["variants"]) == 4
    assert "Asked 5 times by 5 people" in c.rationale

    # The Inbox shows each parameter with the values seen.
    d = ws.client().get(f"/v1/suggestions/{sug.id}", headers=ws.h("curator")).json()
    (ch,) = d["changes"]
    params = {p["name"]: p for p in ch["parameters"]}
    assert params["start"]["observed"] == [f"{m}-01" for m in MONTHS[:5]]
    assert params["status"]["observed"] == ["completed", "shipped"]

    # Idempotent; accepting it covers the shape, so later questions raise nothing new.
    assert run(ws).query_patterns == 0
    r = ws.client().post(f"/v1/suggestions/{sug.id}/changes/{c.id}/accept",
                         headers=ws.h("curator"), json={})
    assert r.status_code == 200, r.text
    ask(ws, "u2", "Revenue by region for June?", sql_for("2026-06"))
    assert run(ws).query_patterns == 0


def test_thresholds(ws: Ws) -> None:
    settle(ws)
    # Two people only.
    for i, month in enumerate(MONTHS[:5]):
        ask(ws, ["analyst", "u2"][i % 2], f"Revenue for {month}?", sql_for(month))
    assert run(ws).query_patterns == 0
    # Five people, always the same values (another shape): nothing to parameterise.
    for user in USERS:
        ask(ws, user, "Revenue in the south for January?", sql_for("2026-01", "south")
            .replace("GROUP BY region", "AND region = 'south' GROUP BY region"))
    assert run(ws).query_patterns == 0


def test_configurable_thresholds(ws: Ws) -> None:
    settle(ws, pattern_min_users=2, pattern_min_questions=3)
    for user, month in zip(["analyst", "u2", "analyst"], MONTHS, strict=False):
        ask(ws, user, f"Revenue for {month}?", sql_for(month))
    assert run(ws).query_patterns == 3


def _pattern_signals(ws: Ws) -> list[Signal]:
    with admin_session(engine=ws.engine) as s:
        rows = list(s.scalars(select(Signal).where(Signal.workspace_id == ws.id,
                                                   Signal.kind == "query_pattern")))
        s.expunge_all()
        return rows


def test_bad_answers_and_sensitive_sessions_are_left_out(ws: Ws) -> None:
    settle(ws)
    five_questions(ws)
    ask(ws, "u2", "Revenue for July?", sql_for("2026-07"), rating=-1)
    ask(ws, "u3", "Revenue for August?", sql_for("2026-08"), confidence="low")
    ask(ws, "curator", "Revenue for September?", sql_for("2026-09"), sensitive=True)
    assert run(ws).query_patterns == 5
    qs = {sg.payload["question"] for sg in _pattern_signals(ws)}
    assert not any(m in " ".join(qs) for m in ("July", "August", "September"))


def test_dismissed_pattern_is_not_raised_again(ws: Ws) -> None:
    settle(ws)
    five_questions(ws)
    run(ws)
    (sug,) = [x for x in ws.suggestions() if x.source == "golden"]
    r = ws.client().post(f"/v1/suggestions/{sug.id}/dismiss", headers=ws.h("curator"),
                         json={"reason": "not useful"})
    assert r.status_code == 200, r.text
    ask(ws, "u2", "Revenue by region for June?", sql_for("2026-06"))
    assert run(ws).query_patterns == 0


def test_existing_golden_query_with_renamed_parameters_covers_the_shape(ws: Ws) -> None:
    settle(ws)
    _add_item(ws, "queries/rev.yaml", "golden_query", yaml.safe_dump({
        "question": "Revenue by region", "connection": "warehouse",
        "sql": "select region, sum(amount) as revenue from analytics.orders where ordered_at "
               ">= :from_day and ordered_at < :to_day and status in (:states) group by region "
               "order by revenue desc",
        "parameters": [{"name": "from_day", "type": "date"}, {"name": "to_day", "type": "date"},
                       {"name": "states", "type": "text", "list": True}]}))
    five_questions(ws)
    assert run(ws).query_patterns == 0


def test_question_similarity_guard(ws: Ws) -> None:
    settle(ws, pattern_question_similarity=0.99)
    five_questions(ws)
    assert run(ws).query_patterns == 0


def test_golden_query_parameters_are_validated_and_rendered() -> None:
    ok = {"question": "Revenue by region", "sql": "select 1 from t where d >= :start",
          "parameters": [{"name": "start", "type": "date", "description": "First day"}]}
    q = GoldenQuery.model_validate(ok)
    text = render_golden_query(q)
    assert ":start (date): First day" in text
    with pytest.raises(ValueError, match="undeclared parameters: start"):
        GoldenQuery.model_validate({**ok, "parameters": []})
    with pytest.raises(ValueError, match="not used in sql: extra"):
        GoldenQuery.model_validate({**ok, "parameters": [*ok["parameters"],
                                                          {"name": "extra"}]})
    with pytest.raises(ValueError):
        GoldenQuery.model_validate({**ok, "parameters": [{"name": "Bad-Name"}]})
    # Postgres casts are not parameters.
    GoldenQuery.model_validate({"question": "x", "sql": "select d::date from t"})
