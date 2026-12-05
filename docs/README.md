# Satchel documentation

Satchel is an open-source, self-hosted **context server for data agents**. Connect Claude, Claude Code, Cursor, ChatGPT, or Codex over MCP to serve versioned metrics, glossary terms, golden queries, and table docs — then capture agent gaps, review drafted fixes in an Inbox, and gate releases with evals.

> **Status:** beta. Self-hosted and ready for team trials; minor breaking changes before 1.0 are called out in the [release notes](releases/0.10.0.md).

## Start here

| Goal | Where to go |
|---|---|
| **Try Satchel locally in 2 minutes** | [Install & quickstart](install.md) — `uv tool install satchel-server && satchel init --example jaffle` |
| **Connect your AI agents** | [Connect MCP clients](integrations/claude.md) — Claude Desktop, Claude Code, Cursor, or `/connect` in the UI |
| **Understand the curation loop** | [How Satchel works](concepts/how-it-works.md) — context items, turns, signals, golden queries, and roles |
| **Connect your warehouse & semantic layer** | [Warehouses](integrations/warehouses.md) · [dbt](integrations/dbt.md) · [Cube](integrations/cube.md) · [SQLMesh](integrations/sqlmesh.md) |
| **Deploy for your team** | [Self-hosting overview](self-hosting/index.md) — One VM, Helm, EKS, GKE, or Cloud Run |

<!-- site: SystemTopologyDiagram -->

## How the system fits together

- **Postgres 17 + pgvector** is the only required dependency (no Redis, message broker, or separate vector DB).
- **Nothing auto-publishes.** Agents and the curation worker only propose changes; curators review diffs in the **Inbox**, preview against [Evals](concepts/evals.md), and publish versioned releases with one-step rollback.
- **Enterprise-ready by default:** OIDC SSO, OAuth 2.1 with PKCE, PostgreSQL Row-Level Security, keyless AWS/GCP Secret Manager references, and Cosign-signed container images.

<!-- site: InteractiveCloudDiagram initialCloud=aws -->

## Reference & releases

- **Reference:** [MCP tools](reference/mcp-tools.md) · [CLI](reference/cli.md) · [Environment variables](reference/environment-variables.md) · [REST API](reference/rest-api.md)
- **Architecture & releases:** [Master architecture diagram](architecture/system.md) · [0.10.0 Release notes](releases/0.10.0.md) · [Contributing](https://github.com/getsatchel/satchel/blob/main/CONTRIBUTING.md)
