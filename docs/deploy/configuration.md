# Configuration: environment vs Settings

Satchel has two places configuration lives, the same split Langfuse uses for self-hosting:

| Where | What | Who changes it |
|---|---|---|
| **Environment** (`SATCHEL_*`, set by Helm / Terraform / your secret store) | Anything needed before the database is reachable or that could lock people out: database URLs, `SATCHEL_PUBLIC_URL`, `SATCHEL_ENV`, OIDC, session and OAuth lifetimes, the result store, `SATCHEL_ENCRYPTION_KEY`. | Whoever runs the deployment. Restart to apply. |
| **Settings** in the UI (per workspace, stored in Postgres) | Things a workspace admin should manage without a redeploy: **Models** (LLM connections), **Members** (who can sign in, with which role) and **Limits** (SQL row cap and timeout, result cache, session retention), and, on their own pages under **Setup**, **Connections** (warehouses) and **Sources** (dbt, Cube, SQLMesh). **Jobs** shows background work. **Deployment** shows the environment's values read-only. | Workspace admins. Curators see Models, Connections, Jobs and Limits read-only. Applies immediately on every replica (read from the database per use). |

**The environment wins.** When a value is set in the environment it applies to every workspace,
and Settings shows it read-only ("managed by deployment"). GitOps installs can pin values that
way and still let the UI handle everything else.

The one exception is **Limits**: there the environment sets the *default* and a workspace admin
may override it within fixed bounds (below), because limits are a per-team decision.

## `SATCHEL_ENCRYPTION_KEY`

Secrets entered in the UI (LLM API keys, gateway headers, warehouse passwords, source tokens such
as a Cube API token) are stored encrypted. The key is
256 bits as 64 hex characters:

```
openssl rand -hex 32        # or: satchel secrets generate-key
```

- **Where it comes from.** The Terraform modules generate it (`random_id`) and store it in GCP
  Secret Manager / AWS Secrets Manager next to the database URLs (`<name>-encryption-key` /
  `<name>/encryption-key`); the runtime identity can read it, as with the other runtime secrets.
  With Helm alone, put `SATCHEL_ENCRYPTION_KEY` in the `existingSecret`. `satchel init` writes
  one into the local profile (`~/.config/satchel/config.toml`, mode 0600) for development.
- **Without it** Satchel still runs. Settings explains that API keys cannot be saved, keyless
  connections (a local Ollama) still work, and `satchel doctor` warns.
- **Not storing secrets at all.** Each secret field also takes a secret manager reference
  (`aws-sm:...`, `gcp-sm:...`), and `SATCHEL_SECRETS=references` refuses secret values entirely:
  see [Secrets](secrets.md).
- **Losing it** makes every stored secret unreadable. Connections then fail with "sealed with
  key …" and must be re-entered. Back it up with the rest of your secrets, not with the database.

How values are sealed (`satchel/core/crypto.py`; every stored secret is listed in
`satchel/secrets.py`, which `satchel secrets rotate` and `satchel doctor` cover):

- AES-256-GCM, a fresh 96-bit nonce per value.
- The associated data names the row and column (`llm_connection:<workspace>:<id>:api_key`), so
  a ciphertext copied into another row or workspace does not decrypt.
- Stored as `enc:v1:<key id>:<base64url>`. The key id is a short hash of the key, which lets a
  rotation tell old values from new.
- The API is write-only for secrets: responses carry a hint (`…abcd`) and header *names*, never
  values. Audit events (`llm_connection.*`) list which fields changed, never their values.
- Postgres row-level security keeps each workspace's rows to itself, as for every other table.

### Rotating the key

1. Generate a new key. Set it as `SATCHEL_ENCRYPTION_KEY` and move the old one to
   `SATCHEL_ENCRYPTION_KEY_PREVIOUS` (comma-separated if there are several). Deploy.
   Both keys decrypt; new writes use the new one.
2. Run `satchel secrets rotate` (as a Job, with the worker database URL). `--dry-run` counts.
3. `satchel doctor` should report no secrets on a previous key. Then remove
   `SATCHEL_ENCRYPTION_KEY_PREVIOUS` and deploy again.

With Terraform: copy the current value from the secret manager into
`SATCHEL_ENCRYPTION_KEY_PREVIOUS` (via `extra_values` / `extraEnv` from a secret), then
`terraform apply -replace=module.foundation.random_id.encryption_key`, and continue at step 2.

## Rate limits

Satchel limits the requests each client can make to the routes worth guessing at or flooding. This
matters where no WAF sits in front, as on [one VM](vm.md):

| Routes | Keyed by | Default | Setting |
|---|---|---|---|
| Sign-in (`/auth/login/start`, `/auth/callback`) and OAuth (`/oauth/...`) | client IP | 30 a minute | `SATCHEL_RATE_LIMIT_AUTH_PER_MIN` |
| `/mcp` | the bearer token (else the IP), so a team behind one NAT isn't one client | 600 a minute | `SATCHEL_RATE_LIMIT_MCP_PER_MIN` |
| Source push webhooks (`/v1/hooks/sources/*`) | client IP | 60 a minute | `SATCHEL_RATE_LIMIT_WEBHOOK_PER_MIN` |

Each is a token bucket: a client may burst up to the limit, then gets one more request every
`60 / limit` seconds. Past the limit the answer is `429` with `Retry-After`. `0` turns a group off.

Limits are kept in each server process, so N replicas allow up to N times the rate. A WAF in front
adds its own: on EKS, AWS WAF has a per-IP rate limit (`waf_rate_limit`).

**The client address.** Behind a proxy, every request comes from the proxy unless Satchel trusts
its `X-Forwarded-For`. `SATCHEL_FORWARDED_ALLOW_IPS` lists the proxies to trust: IPs or CIDRs,
comma-separated, or `*` when only the proxy can reach Satchel. The one-VM Compose file, the Helm
chart (`forwardedAllowIps`) and the Cloud Run module set `*`. Unset, only `127.0.0.1` is trusted.

## Settings → Models

The LLM that curation uses to draft suggestions and that evals use to drive the reference agent
and judges. Retrieval and the MCP tools never call it.

- **Providers.** Anthropic; Gemini, with a Gemini API key from Google AI Studio (Satchel calls
  Google's OpenAI-compatible endpoint, default model `gemini-2.5-flash`); and anything that speaks
  OpenAI's `/chat/completions` (OpenAI, Azure OpenAI, vLLM, Ollama, LiteLLM, gateways). Optional base URL, default model, API key and extra
  headers (for gateways that authenticate with their own header).
- **No API key at all.** Two providers use the server's own cloud identity, so Satchel stores
  nothing:
  - **Amazon Bedrock**, for Claude. The model is a Bedrock model or inference profile id, such as
    `eu.anthropic.claude-sonnet-4-5-20250929-v1:0`. The region defaults to the server's.
    - **Access:** the server's AWS role needs `bedrock:InvokeModel`; the EKS Terraform's
      `enable_bedrock = true` grants it. Model access must also be enabled in the Bedrock console.
  - **Vertex AI**, for Claude (a `claude-...` model) or Gemini (any other model name).
    - **Location:** the GCP project defaults to `GOOGLE_CLOUD_PROJECT`, and the region to
      `global`.
    - **Access:** the server's service account needs `roles/aiplatform.user`; the GKE and Cloud
      Run Terraform's `enable_vertex_ai = true` grants it and enables the API. Claude models must
      also be enabled in Model Garden.
- **Default.** One connection per workspace is the default: curation uses it, and so do eval
  suites that do not pin a model. A suite pinned to a provider uses that provider's connection.
- **Test** makes one tiny call with no retries, before or after saving. Errors are shown with any
  secret scrubbed.
- **Roles.** Curators can see the page; only admins add, edit, test or delete.
- **Base URLs** must be http(s), must not embed credentials, and must not point at link-local or
  cloud metadata addresses (169.254.0.0/16, `metadata.google.internal`). Private hosts are allowed
  because self-hosted models usually live there. The test call runs from the server, so admins
  can reach anything the server can: treat the admin role accordingly.

REST: `GET/POST /v1/llm-connections`, `PATCH/DELETE /v1/llm-connections/{id}`,
`POST /v1/llm-connections/test` (OpenAPI at `/docs`).

### With `SATCHEL_CHAT_*`

If the deployment sets `SATCHEL_CHAT_PROVIDER` (plus `_MODEL`, `_BASE_URL`, `_API_KEY`), that
provider is used for every workspace. Settings shows it read-only with a Test button, and the
workspace connections apply once it is removed. Existing installs keep working unchanged.

## Connections & Sources

- **Warehouses (`Setup → Connections`):** Guided setup for PostgreSQL, DuckDB, BigQuery, and Snowflake (including browser-generated Snowflake RSA keys, read-only write-privilege warnings on **Test**, and catalog crawling). See [Warehouses](../integrations/warehouses.md).
- **Upstream sources (`Setup → Sources`):** Sync dbt, Cube, SQLMesh, or custom adapters from git repositories, `s3://`/`gs://`, or CI uploads, with scheduled syncs and GitHub/GitLab push webhooks. See [Sources: sync, git, schedules & webhooks](../integrations/sources.md).

## Settings → Members & Authentication

Workspace invitations, invite links, role management, self-provisioning sign-in policies, and OIDC identity provider setup live in [Authentication, OIDC & members](authentication.md).

## Settings → Jobs

Curators and admins. Background work runs as jobs from a queue in Postgres: source syncs, warehouse
crawls, curation runs and eval runs. The tab lists them by status (queued, running, failed, done) with
their attempts and last error. **Retry** re-queues a failed sync, crawl or curation run (audited as
`job.retry`). Finished jobs are deleted after 14 days. REST: `GET /v1/jobs`, `GET /v1/jobs/{id}`,
`POST /v1/jobs/{id}/retry`.

## Settings → Limits

Each limit's default comes from the environment; an admin can override it for their workspace or
set it back to the default. Overrides are stored in `workspace.settings.limits` and audited as
`workspace.limits`.

| Limit | Default (environment) | Allowed override | Applies to |
|---|---|---|---|
| SQL row cap | `SATCHEL_SQL_ROW_CAP` (1000) | 1 – 100,000 rows | `run_sql`, `query_metrics`, eval ground-truth SQL; larger results are truncated |
| SQL timeout | `SATCHEL_SQL_TIMEOUT_S` (30) | 1 – 600 seconds | the same queries; cancelled in the warehouse |
| Result cache | `SATCHEL_RESULT_TTL_DAYS` (7) | 1 – 365 days | new results (existing ones keep their expiry) |
| Session retention | `SATCHEL_SESSION_RETENTION_DAYS` (unset: keep forever) | 7 – 3,650 days, or keep forever | agent sessions, see below |

**Session retention.** After each pass the worker deletes sessions whose latest question is older
than the retention period (a conversation still in use is kept), with their questions, tool calls and the record of context served to them, at most 500
per workspace per pass. What points at them is kept and detached: signals (and so the suggestions
built from them), eval results and cached query results. Sessions with feedback are kept, since
feedback is evidence for suggestions. Each deletion is audited as `retention.purge` with counts.
The audit trail itself is never pruned by Satchel; retain or expire the exported objects with your
bucket's lifecycle rules ([storage-and-audit.md](storage-and-audit.md)).

The deployment default can also be set without `extraEnv`: Helm value `sessionRetentionDays`, or
Terraform variable `session_retention_days` on the `cloud-run`, `gke` and `eks` examples and
modules. Both accept 7 to 3,650 days, or null to keep sessions forever.

<!-- site: LimitsSliders -->

## Settings → Deployment

Admins see the server's effective configuration, grouped (server, database, sign-in, encryption,
embeddings, curation model, data), each value with the `SATCHEL_*` variable that sets it and
whether it was set or is the default. Secrets show only whether they are set; database URLs hide
their password. It is read-only: change the environment and restart.
