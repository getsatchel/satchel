# REST API

Satchel serves its REST API under `/v1` on the same HTTP server as the Curator UI and `/mcp` (`satchel serve api`). The authoritative schema is the OpenAPI 3.1 document served at `/openapi.json` (and committed at `ui/openapi.json`; run `satchel openapi` to print it).

## Authentication & headers

Every `/v1/*` route (except unauthenticated push webhooks at `/v1/hooks/sources/{id}`) requires one of:

- **Bearer token** (PAT or OAuth 2.1 access token): `Authorization: Bearer satchel_pat_...`
- **Browser session cookie** from OIDC sign-in (`/auth/login`), paired with `X-CSRF-Token` on state-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`).
- **Local dev headers** (`X-Satchel-Workspace` and optional `X-Satchel-User`), only when `SATCHEL_DEV_AUTH=1` in development.

Role checks (`admin > curator > analyst > explorer`) are enforced server-side on every endpoint ([roles](../concepts/how-it-works.md#roles)).

## Self-service tokens & rotation

- `GET /v1/tokens` — list your personal access tokens (`?all=true` for admins).
- `POST /v1/tokens` — create a new token (requires a browser UI session; token value is returned once).
- `POST /v1/tokens/{id}/rotate` — rotate a token with a `grace_hours` overlap window.
- `POST /v1/tokens/current/rotate` — rotate the bearer PAT currently calling the endpoint (useful for CI automation).
- `DELETE /v1/tokens/{id}` — revoke a token immediately.

Users can also create tokens and copy client setup commands on the **Connect agent** page (`/connect`) or manage tokens and connected OAuth apps under **Settings > Access tokens**.

## Key route groups

| Prefix | Purpose |
|---|---|
| `/v1/me`, `/v1/connect` | Signed-in identity, workspace role, and MCP connection metadata. |
| `/v1/items`, `/v1/search`, `/v1/context-pack` | Context library CRUD, hybrid search, and token-budgeted context packs. |
| `/v1/changes`, `/v1/previews`, `/v1/releases` | Draft workbench, preview builds, eval-gated publishing, and rollback. |
| `/v1/suggestions`, `/v1/proposals`, `/v1/curate/run` | Inbox triage, agent proposals, and triggering curation runs. |
| `/v1/sync/preview`, `/v1/sync/import` | CI context-repo uploads (`.tar.gz` bundles, used by the [GitHub Action](../integrations/github-action.md)). |
| `/v1/sources`, `/v1/connections`, `/v1/assets` | Upstream source adapters (dbt, Cube, SQLMesh), warehouse connections, and catalog assets. |
| `/v1/evals/*` | Eval suites, runs, run comparisons, and preview publish gates. |
| `/v1/sessions`, `/v1/turns`, `/v1/observability/*`, `/v1/golden-queries/usage` | Session inspection, agent analytics, and golden query usage. |
| `/v1/jobs` | Background job queue status and retries (`source.sync`, `connection.crawl`, `curation.run`, `eval.run`). |
| `/v1/audit` | Append-only workspace audit log (keyset paginated). |

## Errors & rate limits

- Error responses return JSON `{"detail": "..."}` with standard HTTP status codes (`400`, `401`, `403`, `404`, `409`, `422`, `429`, `503`).
- Rate-limited responses return `429` with a `Retry-After` header in seconds ([Configuration: rate limits](../deploy/configuration.md#rate-limits)).
