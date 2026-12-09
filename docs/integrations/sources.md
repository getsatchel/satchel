# Sources: sync, git, schedules & webhooks

Satchel syncs metadata, metrics, column types, and lineage from upstream tools — [dbt](dbt.md), [Cube](cube.md), [SQLMesh](sqlmesh.md), or any custom [source adapter](../adapters/writing-an-adapter.md) — into versioned context items.

Admins add, edit, and remove sources under **Setup → Sources**; curators can trigger syncs and inspect sync history.

## Where source files come from

1. **Git repository** — Satchel clones only the configured paths on every sync (supports Cube, SQLMesh, committed dbt `target/`, or in-server `dbt parse`).
2. **Object storage (`s3://` or `gs://`)** — read on every sync using the server's cloud identity (IRSA / Pod Identity / Workload Identity). Grant read access via `source_artifact_buckets` in Terraform (`roles/storage.objectViewer` on GCP; `s3:GetObject` + `s3:ListBucket` on AWS).
3. **CI / UI upload** — upload artifacts for a one-off sync in the UI or from CI:
   ```bash
   curl -F manifest=@target/manifest.json -F catalog=@target/catalog.json \
     -H "Authorization: Bearer $SATCHEL_TOKEN" \
     "$SATCHEL_URL/v1/sources/<id>/sync"
   ```
4. **Server paths** — set via the CLI (`satchel source add`) or `satchel.config.yaml` only.

## Syncing from a git repository

Choose **Git repository** when adding a source, supply the `https://` URL, branch/tag/commit, and (for private repos) a read-only token (GitHub fine-grained *Contents: read*, GitLab `read_repository`, or Bitbucket access token + username). Click **Test repository** (`git ls-remote`) before saving.

- **Sandboxed clone:** Every sync runs a shallow, sparse blob-filtered clone into a temp folder and deletes it immediately. Enforced guardrails: `https://` only, DNS host pinned and private/loopback/metadata IPs refused, redirects refused, no hooks/submodules/symlinks, and tokens sent via `Authorization` header (never in URLs or command lines).
- **dbt from git (`dbt parse`):** Point Satchel at the folder containing `dbt_project.yml` and your target schema; each sync runs `dbt deps` + `dbt parse` in an isolated virtualenv (`/opt/dbt/bin/dbt` in the image, or `SATCHEL_DBT_BIN`, capped by `SATCHEL_DBT_TIMEOUT_S=300`). See [dbt: From a git repository](dbt.md#from-a-git-repository).

## Automated syncs (schedules & push webhooks)

Both require stored file locations (git, `s3://`, `gs://`, or CLI paths; upload-only sources cannot auto-sync).

### Scheduled syncs
Set **Sync automatically** in the source form (`sync_interval_hours`: 1–168 hours, or CLI `--sync-interval-hours N`). `satchel worker` checks due sources every `SATCHEL_SOURCE_TICK_MIN` minutes (default `5`; `0` disables). Failed syncs retry with exponential backoff (15m → 30m → 60m → 120m, capped at the interval).

### Push webhooks
Under **Automation** on a source's page, click **Set up webhook** (or run `satchel source webhook NAME`). Satchel shows the URL (`$SATCHEL_PUBLIC_URL/v1/hooks/sources/<id>`) and a generated secret once (sealed with `SATCHEL_ENCRYPTION_KEY`; rotate or remove anytime).

- **GitHub:** Repository → Settings → Webhooks → `application/json`, paste secret, *Just the push event* (`X-Hub-Signature-256`).
- **GitLab:** Project → Settings → Webhooks → *Secret token*, *Push events* (`X-Gitlab-Token`).
- **Custom CI:** `curl -X POST -H "X-Gitlab-Token: $SECRET" "$URL"`.

Webhook deliveries are rate-limited per IP (`SATCHEL_RATE_LIMIT_WEBHOOK_PER_MIN`, default `60`/min), capped at 1 MiB (`413`), and return constant-time `401` on unknown sources or bad signatures. Matching pushes return `202` and queue a single deduplicated sync job.

## Concurrency, jobs & REST restrictions

- **Unchanged git commits skipped:** Automatic syncs run `git ls-remote` first and skip work when the commit, config, and adapter version haven't changed (manual and CLI syncs always run).
- **Advisory locks & async jobs:** Every sync holds a Postgres advisory lock on the source so two replicas never collide. **Sync now** (`POST /v1/sources/{id}/sync` without files) returns `202` with a job ID (`GET /v1/jobs/{id}`); pass `?wait=true` or upload files to run inline.
- **REST/UI restrictions:** File inputs over REST accept only git paths, `s3://`/`gs://`, or uploads (server paths are CLI-only); `*_env` secret-name fields are refused over REST (use encrypted secret fields or [secret manager references](../deploy/secrets.md)); `*_url` fields block link-local and cloud metadata IPs.
- **Removing a source** deprecates and detaches its items without deleting history.
