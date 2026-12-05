# MCP tools

Satchel serves 17 MCP tools at `/mcp` (Streamable HTTP; PAT or OAuth 2.1) or over stdio (`satchel mcp stdio`).

- Tool visibility is per principal and workspace; data-plane tools appear only when the workspace has a warehouse connection.
- Every member can call every tool except `propose_context_change`, which requires the `analyst` role or above ([roles](../concepts/how-it-works.md#roles)).
- Every call after `start_analysis` carries `session_id` and the user's question verbatim. Follow-up questions in the same session automatically start a new turn ([How Satchel works](../concepts/how-it-works.md#questions-within-a-session)).
- Authoritative schemas live in `server/satchel/tools/definitions.py` and are served to clients via `tools/list`.

<!-- site: McpToolsExplorer -->
<!-- site:fallback-start -->

## Session and answer

| Tool | Purpose |
|---|---|
| `start_analysis` | Begin a session for a data question. Call first with the question verbatim. Returns the workspace's agent instructions and always-on rules. |
| `report_answer` | Required final step: record the answer, metrics and tables used, confidence, caveats, and optional `headline`, `key_points`, and `result_ids` for the answer card. |

## Context

| Tool | Purpose |
|---|---|
| `search_context` | Hybrid full-text and vector search over metric definitions, glossary, table docs, golden queries, and guides. Call before writing SQL. |
| `get_context_pack` | Token-budgeted context pack for a question: agent instructions, rules, caveats, glossary, golden queries, table docs, and guides. |
| `get_item` | Read one context item in full by key (from a `[ctx:key@vN]` tag). |
| `list_tables` | List documented tables, optionally filtered to endorsed tables or a single connection. |
| `describe_table` | Columns, types, enums, units, grain, caveats, endorsement, and connection for a table. |

## Governed metrics and SQL (data plane)

| Tool | Purpose |
|---|---|
| `list_metrics` | List governed metrics, measures, and dimensions from the workspace's semantic models. |
| `describe_metric` | Inspect one metric's expression, base filters, dimensions, and time grains. |
| `query_metrics` | Run a governed metric query. Preferred over raw SQL whenever a metric fits. |
| `run_sql` | Run one read-only `SELECT` / `WITH` query, parsed with `sqlglot`, row-capped, timed out, in a read-only session. |
| `run_golden_query` | Run a published golden query by key with typed `:name` parameter values (runs like `run_sql` or `query_metrics` and records usage). |
| `get_result` | Page through an earlier `run_sql`, `run_golden_query`, or `query_metrics` result by `result_id`. |

## Feedback loop

| Tool | Purpose |
|---|---|
| `flag_context_gap` | Record that a term, metric, or rule was missing, ambiguous, or a data limitation. |
| `record_user_feedback` | Record user praise, doubt, or correction against the current question. |
| `propose_context_change` | Analyst role and above. Propose a new or changed item into the curators' Inbox (never auto-publishes; cannot propose agent instructions). |
| `rate_result` | App-only (hidden from the model): records thumbs up/down from the MCP Apps result card (`source=human`). |

<!-- site:fallback-end -->

## Agent instructions

Satchel sends its own workflow instructions at MCP `initialize`. Workspaces can add custom instructions under **Agent instructions** in the UI (or `agent.md` in a context repo, up to 8,000 characters). Like any context item, changes go through draft → preview → eval → publish and can be rolled back. Agents receive the published version from `start_analysis` and at the top of every context pack (`[ctx:agent.md@vN]`).

## Answer cards (MCP Apps)

Clients supporting `io.modelcontextprotocol/ui` (such as Claude Desktop and claude.ai) render `report_answer` as one Satchel answer card containing the headline, key points, interactive result tabs, deterministic data facts, SQL, citations, and thumbs up/down feedback. See [Connect MCP clients](../integrations/claude.md) for setup and screenshots.
