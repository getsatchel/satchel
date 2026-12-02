"""Accepting a golden query adds an eval case to the ``golden-queries`` suite.

The case asks the golden query's question and grades the agent's final SQL with
``sql_equivalent`` against the golden query's SQL, so a schema or context change that breaks a
verified query shows up as a failing case (and blocks publishing once the suite is in
``publish.require_evals``). Both sides are concrete: a parameterised golden query uses the newest
``query_pattern`` signal's question and the SQL the agent actually ran, with real values.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

import yaml
from pydantic import ValidationError
from sqlalchemy.orm import Session

from satchel.evals.store import latest_suite, save_suite, suite_of
from satchel.evals.suite import MAX_CASES, Case, Rubric, Suite, SuiteError
from satchel.store.models import Signal

SUITE_KEY = "golden-queries"
SUITE_NAME = "Golden queries"
SUITE_DESCRIPTION = (
    "Verified golden queries, added when a curator accepts one from the Inbox. Each case asks "
    "the question and checks the agent's SQL returns the same result as the golden query."
)
TAG = "golden"


@dataclass
class GoldenCaseResult:
    case_id: str | None  # the case added or replaced; None when skipped
    note: str | None = None  # why it was skipped
    suite_version: int | None = None
    created: bool = False  # a new suite version was saved


def case_id_for(item_key: str) -> str:
    """``queries/revenue-by-region.yaml`` -> ``golden.revenue-by-region``."""
    k = re.sub(r"\.ya?ml$", "", item_key.strip())
    k = re.sub(r"^queries/", "", k).replace("/", ".")
    k = re.sub(r"[^A-Za-z0-9_.-]+", "-", k)
    k = re.sub(r"^[^A-Za-z0-9]+", "", k).strip(".-") or "query"
    return f"{TAG}.{k}"


def _example(doc: dict[str, Any], signals: list[Signal]) -> tuple[str, str] | str:
    """-> (question, concrete SQL), or why there is none."""
    sql = str(doc.get("sql") or "").strip()
    if not doc.get("parameters"):
        return str(doc.get("question") or "").strip(), sql
    runs = [x for x in signals if x.kind == "query_pattern" and x.payload.get("sql")
            and str(x.payload.get("question") or "").strip()]
    if not runs:
        return "the golden query is parameterised and no concrete example was recorded"
    newest = max(runs, key=lambda x: x.id)
    return str(newest.payload["question"]).strip(), str(newest.payload["sql"]).strip()


def golden_case(item_key: str, body_yaml: str, signals: list[Signal]) -> Case | str | None:
    """The eval case for a golden query, why it can't be made, or None for a metric query (no
    SQL to compare against)."""
    try:
        doc = yaml.safe_load(body_yaml)
    except yaml.YAMLError:
        return "the golden query is not valid YAML"
    if not isinstance(doc, dict):
        return "the golden query is not a YAML mapping"
    if not str(doc.get("sql") or "").strip():
        return None
    ex = _example(doc, signals)
    if isinstance(ex, str):
        return ex
    question, sql = ex
    if not question:
        return "the golden query has no question"
    conn = doc.get("connection")
    try:
        return Case(
            id=case_id_for(item_key), prompt=question, tags=[TAG],
            rubrics=[Rubric(grader="sql_equivalent", expected_sql=sql,
                            connection=str(conn) if conn else None)],
        )
    except ValidationError as e:
        return f"the eval case is invalid: {e.errors()[0]['msg']}"


def add_golden_case(
    s: Session, workspace_id: uuid.UUID, user_id: uuid.UUID | None, item_key: str,
    body_yaml: str, signals: list[Signal],
) -> GoldenCaseResult:
    """Add (or replace) the case for ``item_key`` in the ``golden-queries`` suite, creating the
    suite as UI-managed if missing. Never touches a git-managed suite. A metric query (no SQL)
    is skipped without a note."""
    case = golden_case(item_key, body_yaml, signals)
    if case is None:
        return GoldenCaseResult(None)
    if isinstance(case, str):
        return GoldenCaseResult(None, case)
    row = latest_suite(s, workspace_id, SUITE_KEY)
    if row is None:
        suite = Suite(id=SUITE_KEY, name=SUITE_NAME, description=SUITE_DESCRIPTION, cases=[case])
    else:
        if row.managed_by == "git":
            return GoldenCaseResult(None, f"the {SUITE_NAME} suite is managed in git")
        try:
            cur = suite_of(row)
        except SuiteError as e:
            return GoldenCaseResult(None, f"the {SUITE_NAME} suite is invalid: {e}")
        cases = list(cur.cases)
        at = next((i for i, c in enumerate(cases) if c.id == case.id), None)
        if at is not None:
            cases[at] = case
        elif len(cases) >= MAX_CASES:
            return GoldenCaseResult(None, f"the {SUITE_NAME} suite is full ({MAX_CASES} cases)")
        else:
            cases.append(case)
        suite = cur.model_copy(update={"cases": cases})
    saved, created = save_suite(s, workspace_id, suite, created_by=user_id)
    return GoldenCaseResult(case.id, None, saved.version_seq, created)


# ----------------------------------------------------------------------------- eval status


@dataclass(frozen=True)
class GoldenEvalStatus:
    """A golden query's case in the latest finished run of the Golden queries suite."""

    case_id: str
    outcome: str  # pass | fail (no attempt passed) | error (the harness could not grade it)
    run_id: uuid.UUID
    finished_at: Any


def golden_pass_since(s: Session, workspace_id: uuid.UUID) -> dict[str, Any]:
    """Item key → when its case started passing without a break: the finish time of the oldest
    run in the unbroken run of passes that ends with the latest completed run of the
    ``golden-queries`` suite. A case missing from a run breaks the streak."""
    from sqlalchemy import select

    from satchel.store.models import ContextItem, EvalCaseResult, EvalRun, EvalSuite

    runs = list(s.execute(
        select(EvalRun.id, EvalRun.finished_at)
        .join(EvalSuite, EvalSuite.id == EvalRun.suite_id)
        .where(EvalRun.workspace_id == workspace_id, EvalSuite.key == SUITE_KEY,
               EvalRun.status == "completed", EvalRun.finished_at.is_not(None))
        .order_by(EvalRun.finished_at.desc()).limit(200)))
    if not runs:
        return {}
    passed: dict[uuid.UUID, set[str]] = {r.id: set() for r in runs}
    for run_id, case_key, outcome in s.execute(
        select(EvalCaseResult.run_id, EvalCaseResult.case_key, EvalCaseResult.outcome)
        .where(EvalCaseResult.run_id.in_(list(passed)))
    ):
        if outcome == "pass":
            passed[run_id].add(case_key)
    keys = s.scalars(select(ContextItem.key).where(
        ContextItem.workspace_id == workspace_id, ContextItem.type == "golden_query",
        ContextItem.state != "deprecated"))
    out: dict[str, Any] = {}
    for key in keys:
        case = case_id_for(key)
        since = None
        for r in runs:  # newest first
            if case not in passed[r.id]:
                break
            since = r.finished_at
        if since is not None:
            out[key] = since
    return out


def golden_eval_status(s: Session, workspace_id: uuid.UUID) -> dict[str, GoldenEvalStatus]:
    """Item key → its case's result in the latest completed run of the ``golden-queries`` suite.

    A case passes when any attempt passed, fails when an attempt failed and none passed, and is
    ``error`` otherwise (skipped or not graded). Cases map back to golden queries by
    :func:`case_id_for`, so a case a person renamed in the suite no longer maps."""
    from sqlalchemy import select

    from satchel.store.models import ContextItem, EvalCaseResult, EvalRun, EvalSuite

    run = s.execute(
        select(EvalRun.id, EvalRun.finished_at)
        .join(EvalSuite, EvalSuite.id == EvalRun.suite_id)
        .where(EvalRun.workspace_id == workspace_id, EvalSuite.key == SUITE_KEY,
               EvalRun.status == "completed", EvalRun.finished_at.is_not(None))
        .order_by(EvalRun.finished_at.desc()).limit(1)
    ).first()
    if run is None:
        return {}
    outcomes: dict[str, set[str]] = {}
    for case_key, outcome in s.execute(
        select(EvalCaseResult.case_key, EvalCaseResult.outcome)
        .where(EvalCaseResult.run_id == run.id)
    ):
        outcomes.setdefault(case_key, set()).add(outcome)
    if not outcomes:
        return {}
    keys = s.scalars(select(ContextItem.key).where(
        ContextItem.workspace_id == workspace_id, ContextItem.type == "golden_query",
        ContextItem.state != "deprecated"))
    out: dict[str, GoldenEvalStatus] = {}
    for key in keys:
        got = outcomes.get(case_id_for(key))
        if not got:
            continue
        outcome = "pass" if "pass" in got else "fail" if "fail" in got else "error"
        out[key] = GoldenEvalStatus(case_id_for(key), outcome, run.id, run.finished_at)
    return out
