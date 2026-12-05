<div align="center">
  <a href="https://getsatchel.dev">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg" />
      <source media="(prefers-color-scheme: light)" srcset="docs/assets/logo-light.svg" />
      <img src="docs/assets/logo-light.svg" alt="Satchel" width="220" />
    </picture>
  </a>

  <h3>Shared context so data agents stop guessing.</h3>
  <p>An open-source, self-hosted <strong>context server for data agents</strong> over MCP. Postgres is the only required dependency.</p>

  <p>
    <a href="https://github.com/getsatchel/satchel/releases"><img src="https://img.shields.io/github/v/release/getsatchel/satchel?include_prereleases&style=flat-square&color=2F45E8" alt="Release" /></a>
    <a href="https://pypi.org/project/satchel-server/"><img src="https://img.shields.io/pypi/v/satchel-server?style=flat-square&color=2F45E8" alt="PyPI" /></a>
    <a href="https://github.com/getsatchel/satchel/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/getsatchel/satchel/ci.yml?branch=main&style=flat-square" alt="CI" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-52525b?style=flat-square" alt="Apache-2.0 License" /></a>
    <img src="https://img.shields.io/badge/status-beta-059669?style=flat-square" alt="Status: Beta" />
  </p>

  <p>
    <a href="https://getsatchel.dev">Website</a> ·
    <a href="https://getsatchel.dev/docs/overview">Documentation</a> ·
    <a href="#quickstart">Quickstart</a> ·
    <a href="#self-hosting">Self-Hosting</a> ·
    <a href="docs/architecture/system.md">Architecture</a> ·
    <a href="CHANGELOG.md">Changelog</a>
  </p>
</div>

<br />

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/inbox-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/inbox-light.png" />
    <img src="docs/screenshots/inbox-light.png" alt="Satchel Curator Inbox: clustered agent gaps and drafted context diffs ready for review" width="960" />
  </picture>
</p>

---

## Why Satchel?

Bring your own agent (**Claude**, **Claude Code**, **Cursor**, **ChatGPT**, **Codex**, or any MCP client) and connect it to Satchel over MCP. Satchel builds the layer nobody ships — **shared context, a feedback loop, and human-in-the-loop curation**:

1. **Serve governed context.** Versioned, permissioned definitions about your data — metrics, glossary terms, parameterised golden queries, table docs, caveats, and endorsements — synced from dbt, Cube, or SQLMesh or edited in the UI.
2. **Learn from real sessions.** Records tool traces, SQL retries, flagged context gaps, and user thumbs up/down feedback across every connected client.
3. **Turn signals into reviewable diffs.** Clusters recurring gaps into drafted edits, lifts repeated query shapes into parameterised golden queries (`run_golden_query`), and graduates widely used golden queries into dbt or Cube metric YAML.
4. **Evaluate before publishing.** Nothing auto-publishes. Curators triage suggestions in the **Inbox**, preview changes against an eval gate, and ship versioned releases with one-step rollback.

> **Status:** beta. Ready for self-hosted team trials and early production use; minor breaking changes before 1.0 are always called out in [release notes](https://github.com/getsatchel/satchel/releases).

## What's included

| Area | Built-in support |
|---|---|
| **MCP Clients** | Claude Desktop / claude.ai (with MCP Apps answer cards), Claude Code, Cursor, ChatGPT, Codex, any Streamable HTTP or stdio MCP client |
| **Semantic & Source Adapters** | `dbt`, `Cube`, `SQLMesh` (plus [`satchel-adapter-sdk`](sdk/) for custom adapters) |
| **Warehouses** | DuckDB, PostgreSQL, BigQuery, Snowflake (guarded read-only SQL gateway via `sqlglot` + `wren-core`) |
| **LLM Providers** *(optional, for drafting & evals)* | Anthropic, Google Gemini, keyless Amazon Bedrock & Vertex AI, or any OpenAI-compatible endpoint (Ollama, vLLM, LiteLLM) |
| **Auth & Security** | OIDC SSO (Okta, Entra ID, Google, Cognito), OAuth 2.1 with PKCE, self-service PATs with grace-period rotation, PostgreSQL Row-Level Security, AWS/GCP Secret Manager references, Cosign-signed images with SPDX SBOM & SLSA provenance |
| **Team Onboarding** | Built-in `/connect` page in the UI with MCP URL, copyable agent prompts, client setup steps, and self-service tokens |

## Quickstart

Needs [uv](https://docs.astral.sh/uv/) and Docker. Installs `satchel-server` from PyPI (which includes the Curator UI and Jaffle Shop demo). See [`docs/install.md`](docs/install.md) for details:

```bash
uv tool install satchel-server   # the command is `satchel`
satchel init --example jaffle    # Postgres, migrations, workspace, admin, token, sample data
satchel up                       # UI + REST + MCP at http://localhost:8080
satchel connect claude-desktop   # writes client config (also: claude-code, cursor)
satchel doctor                   # checks everything and prints the fix for anything wrong
```

### In-chat answer cards (MCP Apps)

In Claude and other MCP Apps clients, Satchel renders one clean answer card per question with the headline, key points, interactive result tabs, deterministic data facts, SQL, citations, and thumbs up/down feedback straight into your Inbox:

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/answer-card-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/answer-card-light.png" />
    <img src="docs/screenshots/answer-card-light.png" alt="Satchel MCP Apps answer card in Claude" width="580" />
  </picture>
</p>

### Inside the Curator UI

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/library-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/library-light.png" />
    <img src="docs/screenshots/library-light.png" alt="Satchel Context Library" width="960" />
  </picture>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/session-inspector-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/session-inspector-light.png" />
    <img src="docs/screenshots/session-inspector-light.png" alt="Satchel Session Inspector" width="960" />
  </picture>
</p>

More light and dark screenshots live in [`docs/screenshots/`](docs/screenshots/).

## Self-Hosting

**PostgreSQL 17 + pgvector is the only required dependency** — no Redis, message broker, or separate vector database. The container image (`ghcr.io/getsatchel/satchel`) runs air-gapped with local ONNX embeddings baked in.

- **One VM (Docker Compose + Caddy + Cognito):** [`docs/deploy/vm.md`](docs/deploy/vm.md)
- **Kubernetes (Helm chart):** [`docs/deploy/helm.md`](docs/deploy/helm.md)
- **Amazon EKS (Terraform + Helm):** [`docs/deploy/eks.md`](docs/deploy/eks.md)
- **Google GKE Autopilot (Terraform + Helm):** [`docs/deploy/gke.md`](docs/deploy/gke.md)
- **Google Cloud Run (Terraform):** [`docs/deploy/cloud-run.md`](docs/deploy/cloud-run.md)
- **Container image & security controls:** [`docs/deploy/container.md`](docs/deploy/container.md) · [`docs/deploy/security.md`](docs/deploy/security.md)

## Curation loop

Satchel turns what agents struggle with into reviewable suggestions. A job embeds signals, runs hygiene checks (stale references, dead/duplicate/contradictory items, failing golden-query evals), clusters gaps, and has a chat model draft concrete changes. Curators review everything in the **Inbox**; accepting creates a draft that still goes through preview, eval gate, and publish.

```bash
cd server
uv run satchel curate run --workspace jaffle            # embed -> hygiene -> cluster -> draft
uv run satchel curate run --workspace jaffle --no-llm   # everything except model calls
uv run satchel curate show --workspace jaffle --bodies  # suggestions and proposed changes
uv run satchel worker                                   # every workspace, every SATCHEL_CURATE_INTERVAL_MIN (1440)
uv run satchel worker --once                            # one pass, for a Cloud Run Job / Kubernetes CronJob
```

Configure a chat model in **Settings → Models** or via environment variables (`SATCHEL_CHAT_PROVIDER` = `anthropic`, `gemini`, `bedrock`, `vertex`, or `openai_compat`; see [`docs/reference/environment-variables.md`](docs/reference/environment-variables.md)).

## Development

Requires [uv](https://docs.astral.sh/uv/), Python 3.12, Docker (tests use testcontainers), and Node 22 for the UI.

<details>
<summary><strong>Demo from a repo checkout</strong></summary>

`scripts/demo.sh` wraps `satchel init --example jaffle --yes`, `satchel up`, and a UI build with dev header auth (`SATCHEL_DEV_AUTH=1`, localhost only). Use `scripts/demo.sh --detach` to keep your terminal and `scripts/demo-down.sh` (`--volumes` deletes data) to stop it. To populate sample activity without a client:

```bash
SATCHEL_TOKEN=... uv run --project server python scripts/demo_activity.py
```

</details>

<details>
<summary><strong>Server, UI & MCP Widgets development commands</strong></summary>

```bash
# Server (Python 3.12)
cd server
uv sync
docker compose -f ../deploy/compose/docker-compose.yml up -d   # Postgres 17 + pgvector on :5433
export SATCHEL_DATABASE_URL=postgresql+psycopg://satchel_app:satchel_app@localhost:5433/satchel
export SATCHEL_MIGRATION_DATABASE_URL=postgresql+psycopg://satchel:satchel@localhost:5433/satchel
uv run satchel db upgrade
uv run ruff check . && uv run mypy satchel && uv run pytest -q

# Curator UI (React 19, TypeScript, Vite, Tailwind, TanStack Query)
cd ui
npm ci
npm run dev                                                    # http://localhost:5173
npm run typecheck && npm run lint && npm run build && npm run test:e2e

# MCP Apps Result Widget (TypeScript + esbuild -> server/satchel/resources/widgets/result.html)
cd ui-widgets
npm ci && npm run build && npm run test:e2e
```

Row-level security: workspace tables use `FORCE ROW LEVEL SECURITY` keyed on `satchel.workspace_id` / `satchel.user_id`. Connect the app as `satchel_app` (non-superuser); server-internal jobs use `satchel_worker` (`SATCHEL_ADMIN_DATABASE_URL`). See [`docs/deploy/database.md`](docs/deploy/database.md).

</details>

## Contributing & Licence

Contributions are welcome — especially new [source adapters](docs/adapters/writing-an-adapter.md), docs, and bug reports. See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`AGENTS.md`](AGENTS.md) for setup, checks, and DCO sign-off (`git commit -s`).

Licensed under [Apache-2.0](LICENSE).
