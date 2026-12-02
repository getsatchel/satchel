"""Pydantic schemas for context item bodies/meta (design §3.2)."""

from __future__ import annotations

import builtins
from datetime import date
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WorkspaceRule(_Strict):
    body: str = Field(min_length=1)
    domain: str | None = None


AGENT_INSTRUCTIONS_MAX = 8000


class AgentInstructions(_Strict):
    """How agents should behave in this workspace, added after Satchel's own workflow."""

    body: str = Field(min_length=1, max_length=AGENT_INSTRUCTIONS_MAX)


class Guide(_Strict):
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    tags: list[str] = Field(default_factory=list)
    body: str = Field(min_length=1)


class GlossaryTerm(_Strict):
    term: str = Field(min_length=1)
    synonyms: list[str] = Field(default_factory=list)
    definition: str = Field(min_length=1)
    related_assets: list[str] = Field(default_factory=list)


ParamType = Literal["date", "timestamp", "number", "text", "boolean"]


class GoldenParam(_Strict):
    """A value the agent fills in: the SQL refers to it as ``:name``."""

    name: str = Field(pattern=r"^[a-z_][a-z0-9_]*$", max_length=63)
    type: ParamType = "text"
    description: str | None = None
    list: bool = False
    default: Any = None
    allowed: builtins.list[Any] = Field(default_factory=builtins.list)


class GoldenQuery(_Strict):
    question: str = Field(min_length=1)
    variants: list[str] = Field(default_factory=list)
    sql: str | None = None
    metric_query: dict[str, Any] | None = None
    connection: str | None = None
    parameters: list[GoldenParam] = Field(default_factory=list)
    verified_by: str | None = None

    def model_post_init(self, __context: Any) -> None:
        if bool(self.sql) == bool(self.metric_query):
            raise ValueError("exactly one of sql or metric_query is required")
        names = [p.name for p in self.parameters]
        if len(set(names)) != len(names):
            raise ValueError("parameter names must be unique")
        if self.metric_query:
            from satchel.data.golden_params import metric_placeholders

            used = metric_placeholders(self.metric_query)
            if missing := [n for n in used if n not in names]:
                raise ValueError(f"metric_query uses undeclared parameters: {', '.join(missing)}")
            if unused := [n for n in names if n not in used]:
                raise ValueError(f"parameters not used in metric_query: {', '.join(unused)}")
        if self.sql:
            from satchel.curation.fingerprint import placeholders

            try:
                used = placeholders(self.sql)
            except ValueError as e:
                if not self.parameters:
                    return  # unparseable SQL without parameters: accepted, as before
                raise ValueError(f"sql: {e}") from e
            if missing := [n for n in used if n not in names]:
                raise ValueError(f"sql uses undeclared parameters: {', '.join(missing)}")
            if unused := [n for n in names if n not in used]:
                raise ValueError(f"parameters not used in sql: {', '.join(unused)}")


class AssetColumn(_Strict):
    name: str
    description: str | None = None
    enum_values: list[str] = Field(default_factory=list)
    unit: str | None = None
    pii: bool = False
    data_type: str | None = None
    required: bool = False  # not null
    unique: bool = False


class AssetDoc(_Strict):
    asset: str = Field(min_length=1, description="fqn of the documented asset")
    description: str | None = None
    enum_values: list[str] = Field(default_factory=list)
    unit: str | None = None
    grain: str | None = None
    caveats: list[str] = Field(default_factory=list)
    pii: bool = False
    endorsed: bool = False
    columns: list[AssetColumn] = Field(default_factory=list)
    owner: str | None = None
    tags: list[str] = Field(default_factory=list)
    joins: list[str] = Field(default_factory=list)  # "customer_id -> schema.table.column"
    used_by: list[str] = Field(default_factory=list)  # dashboards and other consumers


class Endorsement(_Strict):
    asset: str = Field(min_length=1)
    endorsed: bool = False
    excluded_from_ai: bool = False
    reason: str | None = None


class SemanticModel(_Strict):
    format: Literal["ossie", "wren_mdl"]
    body: str = Field(min_length=1)


class Caveat(_Strict):
    body: str = Field(min_length=1)
    applies_to: list[str] = Field(min_length=1)
    valid_from: date | None = None
    valid_to: date | None = None

    def model_post_init(self, __context: Any) -> None:
        if self.valid_from and self.valid_to and self.valid_to < self.valid_from:
            raise ValueError("valid_to must not precede valid_from")


ITEM_TYPES: dict[str, type[BaseModel]] = {
    "workspace_rule": WorkspaceRule,
    "agent_instructions": AgentInstructions,
    "guide": Guide,
    "glossary_term": GlossaryTerm,
    "golden_query": GoldenQuery,
    "asset_doc": AssetDoc,
    "endorsement": Endorsement,
    "semantic_model": SemanticModel,
    "caveat": Caveat,
}

# Meta keys that belong to source-managed items (design §8.3): ``source`` is owned by the upstream
# tool and replaced on every sync, ``overlay`` holds analyst additions. They are not part of an
# item's own schema, so validation ignores them.
SOURCE_META_KEYS = ("source", "overlay")

# Types whose body is markdown text; meta carries the remaining fields.
_MARKDOWN_BODY = {"workspace_rule", "agent_instructions", "guide", "caveat", "semantic_model"}

# Types only people write: agents cannot propose them and the suggestion engine never drafts them,
# so nothing an agent reads can rewrite the instructions agents receive.
CURATOR_ONLY_TYPES = {"agent_instructions"}
# The canonical key, at the context repo root like workspace.md.
AGENT_INSTRUCTIONS_KEY = "agent.md"


class ItemValidationError(ValueError):
    pass


def validate_item(item_type: str, body: str, meta: dict[str, Any] | None = None) -> BaseModel:
    """Validate a (body, meta) pair for the given type; return the parsed model.

    Markdown-bodied types take ``body`` as text and the rest from ``meta``; YAML-bodied
    types (glossary_term, golden_query, asset_doc, endorsement) parse ``body`` as YAML and
    merge ``meta`` over it.
    """
    model = ITEM_TYPES.get(item_type)
    if model is None:
        raise ItemValidationError(f"unknown item type: {item_type}")
    meta = {k: v for k, v in (meta or {}).items() if k not in SOURCE_META_KEYS}
    data: dict[str, Any]
    if item_type in _MARKDOWN_BODY:
        data = {**meta, "body": body}
    else:
        try:
            parsed = yaml.safe_load(body) if body.strip() else {}
        except yaml.YAMLError as e:
            raise ItemValidationError(f"{item_type}: invalid YAML: {e}") from e
        if not isinstance(parsed, dict):
            raise ItemValidationError(f"{item_type}: body must be a YAML mapping")
        data = {**parsed, **meta}
    try:
        return model.model_validate(data)
    except ValidationError as e:
        raise ItemValidationError(f"{item_type}: {e}") from e


def normalized_meta(
    item_type: str, body: str, meta: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Validate and return ``meta`` enriched with structured YAML fields for fast DB queries.

    Preserves all caller-supplied ``meta`` keys while ensuring YAML-bodied items (`glossary_term`,
    `golden_query`, `asset_doc`, `endorsement`) store their structured fields (`term`, `synonyms`,
    `asset`, `endorsed`, `excluded_from_ai`, `columns`, etc.) in `ContextVersion.meta` so runtime
    retrieval and signal extractors never need to call ``yaml.safe_load`` on hot paths.
    """
    raw_meta = dict(meta or {})
    model = validate_item(item_type, body, raw_meta)
    if item_type in _MARKDOWN_BODY:
        return raw_meta
    dumped = model.model_dump(mode="json", exclude_none=True)
    return {**dumped, **raw_meta}


def _is_enriched(item_type: str, meta: dict[str, Any]) -> bool:
    if item_type == "asset_doc":
        return "asset" in meta and "columns" in meta
    if item_type == "endorsement":
        return "asset" in meta and "excluded_from_ai" in meta
    if item_type == "glossary_term":
        return "term" in meta and "definition" in meta
    if item_type == "golden_query":
        return "question" in meta and ("sql" in meta or "metric_query" in meta)
    return bool(meta)


def yaml_item_dict(
    item_type: str, body: str, meta: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Return the structured dict for a YAML-bodied item, reading from ``meta`` when already
    enriched by :func:`normalized_meta` and falling back to ``yaml.safe_load(body)`` for
    pre-enrichment rows."""
    m = dict(meta or {})
    if _is_enriched(item_type, m):
        return m
    try:
        parsed = yaml.safe_load(body) if body.strip() else {}
    except yaml.YAMLError:
        return m
    if not isinstance(parsed, dict):
        return m
    return {**parsed, **m}


