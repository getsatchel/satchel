# Self-hosting Satchel

Satchel is designed to be self-hosted. This page covers what you run, what you need, and how to choose a
deployment path.

## Components

| Component | Required | Notes |
|---|---|---|
| **web** (`satchel serve api`) | yes | UI, REST `/v1`, MCP `/mcp`, OAuth/OIDC on one port (8080). Stateless; scale horizontally. Also runs queued eval runs, source syncs, crawls and curation runs (`SATCHEL_WEB_JOB_THREADS`). |
| **worker** (`satchel worker`) | recommended | Queues curation per workspace, expired result purge, session retention, scheduled source syncs, [scheduled eval runs](../concepts/evals.md#scheduled-runs) and any queued job. Run as a Deployment, or a CronJob with `--once`. |
| **migrate Job** (`satchel db upgrade`) | yes | Runs before each release. Optionally runs `satchel db bootstrap` first. |
| **Postgres 17 + pgvector** | yes | The only required dependency. The app connects as a non-superuser role so RLS applies. |
| **Object store** (GCS or S3) | optional | Result cache (Parquet) and audit exports. A local directory works for one replica. |
| **OIDC identity provider** | production | Okta, Google, Entra, Amazon Cognito, Keycloak, Dex. People sign in to the UI and connect agents through it. `SATCHEL_DEV_AUTH` is for localhost only. |
| **LLM / embedding APIs** | optional | Needed to draft suggestions. Embeddings default to local `fastembed`. |

## Which deployment should I pick?

| Option | Best for | Scaling & HA | Ops effort | Guide |
|---|---|---|---|---|
| **Local CLI (`satchel init`)** | Laptop evaluation & solo testing | Single host | Minimal | [Install](../install.md) |
| **One VM (Docker Compose)** | Fast team trial or small org (EC2 / GCE + Caddy + Cognito) | Single VM | Low | [One VM](../deploy/vm.md) |
| **Google Cloud Run** | Serverless GCP teams wanting zero cluster management | Auto-scaling + Jobs | Low | [Cloud Run](../deploy/cloud-run.md) |
| **Amazon EKS (Terraform + Helm)** | Production AWS teams with private VPC, RDS, S3, KMS, WAF | Multi-AZ HPA | Medium | [EKS](../deploy/eks.md) |
| **Google GKE Autopilot** | Production GCP teams on Kubernetes with Cloud SQL & Gateway API | Multi-AZ HPA | Medium | [GKE](../deploy/gke.md) |
| **Kubernetes (Helm)** | Any existing Kubernetes 1.29+ cluster | Multi-replica HPA | Medium | [Helm](../deploy/helm.md) |
| **Container image** | ECS, Nomad, custom Compose, or bare Docker hosts | Bring your own | Custom | [Container](../deploy/container.md) |

<!-- site: InteractiveCloudDiagram initialCloud=cloudrun -->

## Prerequisites

- A Postgres 17 database with the `vector` extension and a superuser-capable URL for the one-time bootstrap.
- A public HTTPS URL for `SATCHEL_PUBLIC_URL` (required in production; MCP clients and OIDC callbacks use it).
- An OIDC client for the UI and for MCP OAuth.
- A 256-bit `SATCHEL_ENCRYPTION_KEY` if admins will store API keys or warehouse passwords in the UI
  (`satchel secrets generate-key`).

<!-- site: SelfHostingSizer -->

## Production checklist

- [ ] `SATCHEL_ENV=production`, `SATCHEL_DEV_AUTH` unset.
- [ ] HTTPS in front, and the MCP stream not buffered or timed out by the proxy ([Helm: exposure](../deploy/helm.md)).
- [ ] Three database roles: owner (migrations), `satchel_app` (requests, RLS applies), `satchel_worker` (internal jobs). See [Database](../deploy/database.md).
- [ ] Secrets in a secret manager, not in Helm values ([Helm: secrets](../deploy/helm.md)).
- [ ] `SATCHEL_ENCRYPTION_KEY` backed up separately from the database.
- [ ] Result store on GCS or S3 if running more than one replica ([Storage](../deploy/storage-and-audit.md)).
- [ ] Audit export scheduled (`satchel audit export`).
- [ ] Postgres backups and a tested restore ([Operations](operations.md)).
- [ ] Sign-in works, and the first admin has invited the team under **Settings > Members** with the right [roles](../concepts/how-it-works.md#roles). Decide whether people who were not invited are refused (the default) or join as explorers.
- [ ] `satchel doctor` clean.

## Configuration model

Deployment-level values live in the environment; per-workspace values (models, connections, limits,
sources) live in Settings in the UI. The environment wins. See [Configuration](../deploy/configuration.md)
and the [environment variable reference](../reference/environment-variables.md).
