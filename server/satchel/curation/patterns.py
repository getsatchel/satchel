"""Query patterns: questions that keep being answered with the same query shape.

A golden candidate (``golden.py``) needs one well-rated answer. A *pattern* needs repetition:
the answers to several people's questions, within the curation window, ran the same SQL (or
metric query) apart from their filter values. ``satchel.curation.fingerprint`` gives each such
call a ``fingerprint`` (stored on ``tool_call``) whose filter literals are lifted out as named
parameters, so "revenue by region for March" and "... for Q3" share one.

For each question (``session_turn``) in the window, the last successful ``run_sql`` /
``query_metrics`` call counts, unless the question got a 👎 or ended in a low-confidence
``report_answer``. Eval and sensitive sessions, and sessions with no user, are left out. Calls
are grouped by (fingerprint, connection). A group becomes a pattern when it has at least
``pattern_min_users`` people, ``pattern_min_questions`` questions and
``pattern_min_param_sets`` different filter values, and its questions read alike (mean
cosine to their centroid of at least ``pattern_question_similarity``), so one generic shape
(a lookup by id) does not merge unrelated questions.

A pattern already covered by a golden query (same shape, placeholder names ignored), or
dismissed within the window, is skipped. Otherwise each of its questions not yet recorded
becomes a ``query_pattern`` signal with ``dedupe = pattern:<fingerprint>``: the gap detector
groups them into one ``golden`` suggestion (no thresholds, like golden candidates), and the
drafter builds a parameterised ``promote_golden_query`` change from them
(``suggest.golden_change``). Nothing is published: a curator accepts or dismisses it.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from satchel.curation.config import CurationConfig
from satchel.curation.fingerprint import (
    Fingerprint,
    fingerprint_metric_query,
    fingerprint_sql,
)
from satchel.curation.golden import query_of
from satchel.data.gateway import DIALECTS
from satchel.llm.embeddings import EmbeddingProvider
from satchel.store.models import (
    Connection,
    ContextItem,
    ContextVersion,
    Feedback,
    GoldenQueryUse,
    SessionTurn,
    Signal,
    Suggestion,
    SuggestionSignal,
    ToolCall,
)
from satchel.store.models import Session as SessionRow
from satchel.store.scopes import session_not_eval

log = logging.getLogger("satchel.curation")

KIND = "query_pattern"
NONE = "-"  # tool_call.fingerprint for a call that has none
_PLACEHOLDER = re.compile(r":[a-z_][a-z0-9_]*")


def shape(fp: Fingerprint) -> str:
    """The fingerprint's canonical text with placeholder names erased, so a golden query whose
    parameters a curator renamed still matches the calls it came from."""
    return _PLACEHOLDER.sub("?", fp.canonical)


def dialects(s: Session, workspace_id: uuid.UUID) -> dict[str, str | None]:
    """Connection name → sqlglot dialect."""
    rows = s.execute(select(Connection.name, Connection.kind)
                     .where(Connection.workspace_id == workspace_id)).all()
    return {n: DIALECTS.get(k) for n, k in rows}


def fingerprint_call(call: ToolCall, dialect: str | None) -> Fingerprint | None:
    q = query_of(call)
    if q is None:
        return None
    kind, value = q
    if kind == "sql":
        return fingerprint_sql(str(value), dialect)
    return fingerprint_metric_query(value)


def connection_of(call: ToolCall) -> str | None:
    c = (call.result_meta or {}).get("connection") or (call.args or {}).get("connection")
    return str(c) if c else None


def golden_shapes(s: Session, workspace_id: uuid.UUID,
                  dialect_of: dict[str, str | None]) -> dict[str, tuple[uuid.UUID, uuid.UUID]]:
    """Shapes of the workspace's live golden queries → (item id, current version id)."""
    out: dict[str, tuple[uuid.UUID, uuid.UUID]] = {}
    rows = s.execute(
        select(ContextVersion.body, ContextItem.id, ContextVersion.id)
        .join(ContextItem, ContextItem.current_version_id == ContextVersion.id)
        .where(ContextItem.workspace_id == workspace_id, ContextItem.type == "golden_query",
               ContextItem.state != "deprecated"))
    for body, item_id, version_id in rows:
        try:
            d = yaml.safe_load(body)
        except yaml.YAMLError:
            continue
        if not isinstance(d, dict):
            continue
        fp: Fingerprint | None = None
        if d.get("sql"):
            fp = fingerprint_sql(str(d["sql"]), dialect_of.get(str(d.get("connection") or "")))
        elif isinstance(d.get("metric_query"), dict):
            fp = fingerprint_metric_query(d["metric_query"])
        if fp is not None:
            out.setdefault(shape(fp), (item_id, version_id))
    return out


def record_matches(s: Session, workspace_id: uuid.UUID, members: list[_Member],
                   fps: dict[int, Fingerprint], covered: dict[str, tuple[uuid.UUID, uuid.UUID]],
                   dialect_of: dict[str, str | None]) -> int:
    """A run_sql / query_metrics answer with a golden query's shape is a use of it."""
    if not covered:
        return 0
    ids = [m.call.id for m in members if m.call.fingerprint not in (None, NONE)]
    done = set(s.scalars(select(GoldenQueryUse.tool_call_id)
                         .where(GoldenQueryUse.tool_call_id.in_(ids)))) if ids else set()
    added = 0
    for m in members:
        if m.call.id in done or m.call.fingerprint in (None, NONE):
            continue
        fp = fps.get(m.call.id) or fingerprint_call(m.call, dialect_of.get(connection_of(m.call)
                                                                         or ""))
        if fp is None or shape(fp) not in covered:
            continue
        item_id, version_id = covered[shape(fp)]
        s.add(GoldenQueryUse(
            workspace_id=workspace_id, item_id=item_id, version_id=version_id,
            tool_call_id=m.call.id, user_id=m.user_id, via="match",
            params={p.name: p.value for p in fp.params}, created_at=m.call.created_at))
        added += 1
    return added


@dataclass
class _Member:
    turn: SessionTurn
    call: ToolCall
    user_id: uuid.UUID
    session_id: uuid.UUID
    question: str


def _answers(s: Session, workspace_id: uuid.UUID, since: datetime) -> list[_Member]:
    """The last successful data call of each eligible question in the window."""
    rows = s.execute(
        select(ToolCall, SessionTurn, SessionRow.user_id)
        .join(SessionTurn, SessionTurn.id == ToolCall.turn_id)
        .join(SessionRow, SessionRow.id == ToolCall.session_id)
        .where(SessionRow.workspace_id == workspace_id, SessionRow.sensitive.is_(False),
               SessionRow.user_id.is_not(None), session_not_eval(),
               SessionTurn.started_at >= since, SessionTurn.question.is_not(None),
               ToolCall.tool.in_(("run_sql", "query_metrics", "report_answer")))
        .order_by(ToolCall.id)
    ).all()
    last: dict[int, tuple[ToolCall, SessionTurn, uuid.UUID]] = {}
    low: set[int] = set()
    calls_of: dict[int, list[int]] = defaultdict(list)
    for call, turn, uid in rows:
        if call.tool == "report_answer":
            if call.error is None and (call.args or {}).get("confidence") == "low":
                low.add(turn.id)
            continue
        calls_of[turn.id].append(call.id)
        if uid is not None and call.error is None and query_of(call) is not None:
            last[turn.id] = (call, turn, uid)
    if not last:
        return []
    ids = [c for cs in calls_of.values() for c in cs]
    down = {tid for (tid,) in s.execute(
        select(ToolCall.turn_id).join(Feedback, Feedback.tool_call_id == ToolCall.id)
        .where(ToolCall.id.in_(ids), Feedback.rating < 0))}
    return [
        _Member(turn, call, uid, call.session_id, str(turn.question).strip())
        for tid, (call, turn, uid) in last.items()
        if tid not in low and tid not in down and str(turn.question or "").strip()
    ]


def _alike(questions: list[str], emb: EmbeddingProvider, floor: float) -> bool:
    if floor <= 0 or len(questions) < 2:
        return True
    v = np.asarray(emb.embed(questions), dtype=np.float64)
    v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-12
    c = v.mean(axis=0)
    c /= np.linalg.norm(c) + 1e-12
    return float((v @ c).mean()) >= floor


def _params_key(fp: Fingerprint, call: ToolCall) -> str:
    if fp.params:
        return json.dumps([p.value for p in fp.params], sort_keys=True, default=str)
    if call.tool == "query_metrics":  # filter values are a metric query's parameters
        return json.dumps((call.args or {}).get("filters"), sort_keys=True, default=str)
    return ""


def _dismissed(s: Session, workspace_id: uuid.UUID, since: datetime) -> set[str]:
    rows = s.execute(
        select(Signal.payload["dedupe"].astext)
        .join(SuggestionSignal, SuggestionSignal.signal_id == Signal.id)
        .join(Suggestion, Suggestion.id == SuggestionSignal.suggestion_id)
        .where(Suggestion.workspace_id == workspace_id, Suggestion.status == "dismissed",
               Suggestion.updated_at >= since, Signal.kind == KIND))
    return {str(k) for (k,) in rows if k}


def detect_query_patterns(
    s: Session, workspace_id: uuid.UUID, cfg: CurationConfig, emb: EmbeddingProvider, *,
    now: datetime | None = None,
) -> int:
    """Emit ``query_pattern`` signals for repeated query shapes. Returns the number emitted."""
    since = (now or datetime.now(UTC)) - timedelta(days=cfg.window_days)
    members = _answers(s, workspace_id, since)
    if not members:
        return 0
    dialect_of = dialects(s, workspace_id)
    fps: dict[int, Fingerprint] = {}
    groups: dict[tuple[str, str], list[_Member]] = defaultdict(list)
    for m in members:
        conn = connection_of(m.call)
        key = m.call.fingerprint
        if key is None:
            # Parse once to fill the column (and keep the parameters for this pass).
            fp = fingerprint_call(m.call, dialect_of.get(conn or ""))
            if fp is not None:
                fps[m.call.id] = fp
            key = fp.key if fp is not None else NONE
            if m.call.fingerprint != key:
                m.call.fingerprint = key
        if key == NONE:
            continue
        groups[(key, conn or "")].append(m)
    s.flush()

    covered = golden_shapes(s, workspace_id, dialect_of)
    record_matches(s, workspace_id, members, fps, covered, dialect_of)
    dismissed = _dismissed(s, workspace_id, since)
    recorded: dict[str, set[int]] = defaultdict(set)
    for dedupe, tid in s.execute(
        select(Signal.payload["dedupe"].astext, Signal.turn_id)
        .where(Signal.workspace_id == workspace_id, Signal.kind == KIND)):
        if dedupe and tid is not None:
            recorded[str(dedupe)].add(int(tid))

    emitted = 0
    for (key, conn), group in groups.items():
        dedupe = f"pattern:{key}"
        if dedupe in dismissed:
            continue
        if len({m.user_id for m in group}) < cfg.pattern_min_users:
            continue
        if len(group) < cfg.pattern_min_questions:
            continue
        fp_of = {m.call.id: fps.get(m.call.id) or fingerprint_call(
            m.call, dialect_of.get(conn)) for m in group}
        if any(f is None for f in fp_of.values()):
            continue
        sets = {_params_key(fp_of[m.call.id], m.call) for m in group}  # type: ignore[arg-type]
        if len(sets) < cfg.pattern_min_param_sets:
            continue
        head = fp_of[group[-1].call.id]
        assert head is not None
        if shape(head) in covered:
            continue
        if not _alike([m.question for m in group], emb, cfg.pattern_question_similarity):
            continue
        users = len({m.user_id for m in group})
        for m in group:
            if m.turn.id in recorded[dedupe]:
                continue
            fp = fp_of[m.call.id]
            assert fp is not None
            q = query_of(m.call)
            assert q is not None
            s.add(Signal(
                workspace_id=workspace_id, session_id=m.session_id, user_id=m.user_id,
                turn_id=m.turn.id, kind=KIND, source="implicit",
                payload={
                    "text": f"Asked often: {m.question}", "question": m.question,
                    "fingerprint": key, "dedupe": dedupe, "connection": conn or None,
                    q[0]: q[1], "canonical": fp.canonical, "tool_call_id": m.call.id,
                    "params": [{"name": p.name, "type": p.type, "value": p.value,
                                "list": p.list} for p in fp.params],
                    "pattern": {"questions": len(group), "users": users,
                                "param_sets": len(sets)},
                },
            ))
            recorded[dedupe].add(m.turn.id)
            emitted += 1
    s.flush()
    if emitted:
        log.info("query patterns: %d signal(s)", emitted)
    return emitted
