# Operations: upgrades, backups, troubleshooting

## Upgrading

Satchel migrations are explicit Alembic revisions applied by `satchel db upgrade`. They run on an empty
database and on existing ones, so upgrades are in place.

| Deployment | How |
|---|---|
| Local | `satchel upgrade` (reinstalls and migrates). |
| Helm | `helm upgrade satchel oci://ghcr.io/getsatchel/charts/satchel --version <new>`; the pre-upgrade hook Job runs migrations before new pods start. |
| Cloud Run | Roll the image, then run the migrate Job. See [Cloud Run §8](../deploy/cloud-run.md). |
| Container | Run `satchel db upgrade` with the owner URL, then roll the replicas. |
| One VM (Compose) | Set `SATCHEL_IMAGE_TAG` in `.env`, then `docker compose pull && docker compose up -d`; the `db-upgrade` step migrates first. Then `docker image prune -a -f`, or old images fill the disk. See [One VM](../deploy/vm.md#6-operate). |

Read the [release notes](https://github.com/getsatchel/satchel/releases) for each version you skip. Back up first. Roll web and worker to the same version. `satchel status` shows the schema revision against head, and the local server's version next to the CLI's. After an upgrade, `curl https://<domain>/healthz` should show the new `version`.

## Backups

- **Postgres** holds everything that matters: context, releases, sessions, sealed secrets. Use your platform's
  snapshots or PITR (Cloud SQL, RDS) and test a restore. On a single-VM Docker Compose install (`deploy/vm/`), dump and restore with:
  ```bash
  docker compose exec -T postgres pg_dump -U satchel -Fc satchel > satchel-$(date +%F).dump
  # restore into a fresh database:
  docker compose exec -T postgres pg_restore -U satchel -d satchel --clean --if-exists < satchel-YYYY-MM-DD.dump
  ```
- **`SATCHEL_ENCRYPTION_KEY`** is not in the database. Back it up with your other secrets; without it stored
  secrets are unreadable ([details](../deploy/configuration.md)).
- **Result cache** is disposable (expires after `SATCHEL_RESULT_TTL_DAYS`).
- **Audit trail**: export with `satchel audit export` ([details](../deploy/storage-and-audit.md)).

## Health and logs

- `/healthz` (liveness) and `/readyz` (readiness). Both return the running `version` and the result widget's URI: `curl https://<domain>/healthz` confirms an upgrade.
- `SATCHEL_LOG_FORMAT=json` for structured logs.
- `satchel doctor` checks the database, RLS role, schema, token, embedder, result dir, connections and client
  configs, and prints the fix for each failure. It exits 1 on failure, so it works in CI.

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `password authentication failed for user "satchel_worker"` | Run `satchel db upgrade`; otherwise reset the role password ([Database](../deploy/database.md)). |
| UI redirects forever or login fails | `SATCHEL_PUBLIC_URL` must match the URL users visit and the OIDC redirect URI. |
| "Sign-in isn't set up" | The server has no identity provider: set `SATCHEL_OIDC_ISSUER`, `SATCHEL_OIDC_CLIENT_ID` and `SATCHEL_OIDC_CLIENT_SECRET`, and restart. |
| "No access" after signing in | The account isn't a member of the workspace, or its email isn't verified at the identity provider. The page names the email that signed in: an admin invites that address under **Settings > Members** (or allows explorers to join under **Sign-in**). A deactivated member also gets this until reactivated. |
| Someone sees "This page is for curators" | Their role doesn't include that page ([roles](../concepts/how-it-works.md#roles)); an admin changes it under **Settings > Members**. |
| MCP client connects then drops | Proxy buffering or idle timeout on the stream ([Helm: exposure](../deploy/helm.md)). |
| "sealed with key …" on a connection | `SATCHEL_ENCRYPTION_KEY` changed; restore it or re-enter secrets ([rotation](../deploy/configuration.md)). |
| Cannot save an LLM API key | `SATCHEL_ENCRYPTION_KEY` is not set. |
| Suggestions never appear | No chat model configured (Settings → Models or `SATCHEL_CHAT_*`); clustering still runs. |
| Search quality dropped after changing embeddings | `satchel sync reembed -w WORKSPACE`. |
| Results missing on another replica | Local `SATCHEL_RESULT_DIR` with several replicas; use `gs://` or `s3://`. |
| First local `satchel init` / `sync import` appears to hang | `SATCHEL_EMBEDDING_PROVIDER=fastembed` downloads ~640 MB of ONNX weights on first run into `~/.cache/satchel/fastembed` (pre-baked in the container image). Use `SATCHEL_EMBEDDING_PROVIDER=hash` for offline/fast local trials. |
| Warehouse connection test warns "role can write" | Grant only read-only privileges to the warehouse user (`SELECT` / BigQuery Data Viewer + Job User); see [Warehouses](../integrations/warehouses.md). |
| dbt git sync times out | Increase `SATCHEL_DBT_TIMEOUT_S` (default `300` s) or push pre-built `manifest.json` artifacts from CI instead of parsing in-server ([dbt](../integrations/dbt.md)). |
