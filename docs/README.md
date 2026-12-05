# Satchel documentation

Satchel is a self-hosted context server for data agents. These docs are organised the way you'd approach it:
try it, understand it, run it in production, then integrate and extend it.

> **Status:** beta. Self-hosted and ready for team trials; minor breaking changes before 1.0 are called out in the release notes.

<!-- site: DocScreenshot defaultShot=library allowSwitch -->

## 1. Get started

| Page | What you'll do |
|---|---|
| [Install and quickstart](install.md) | Run Satchel locally with `satchel init`, connect Claude, ask a question. |
| [How Satchel works](concepts/how-it-works.md) | Context, sessions, signals, the curation loop, releases. |
| [Observability](concepts/observability.md) | Quality, adoption, grounding, performance and workflow adherence of agent answers. |
| [Evals](concepts/evals.md) | Measure answers with eval suites, gate publishing, run suites on a schedule. |
| [Roles](concepts/how-it-works.md#roles) | Who can do what: explorer, analyst, curator, admin, and what each sees in the UI. |

## 2. Self-hosting

Start with the [self-hosting overview](self-hosting/index.md) (architecture, prerequisites, production checklist), then pick a deployment:

| Target | Page |
|---|---|
| One VM (Docker Compose + Caddy, e.g. EC2) | [One VM](deploy/vm.md) |
| Any container runtime | [Container image](deploy/container.md) |
| Kubernetes (any cluster) | [Helm chart](deploy/helm.md) |
| GKE (Terraform + Helm) | [GKE](deploy/gke.md) |
| Amazon EKS (Terraform + Helm) | [EKS](deploy/eks.md) |
| Google Cloud Run (Terraform) | [Cloud Run](deploy/cloud-run.md) |
| Rehearse AWS locally | [floci](deploy/floci.md) |

Configure and operate it:

- [Configuration: environment vs Settings](deploy/configuration.md), including the encryption key.
- [Security](deploy/security.md): the controls Satchel applies itself, including its HTTP headers.
- [Secrets](deploy/secrets.md): read credentials from AWS Secrets Manager or GCP Secret Manager instead of storing them.
- [Database](deploy/database.md): roles, RLS, `satchel db bootstrap`.
- [Storage and audit](deploy/storage-and-audit.md): result cache and audit export.
- [Upgrading, backups and troubleshooting](self-hosting/operations.md)

<!-- site: InteractiveCloudDiagram initialCloud=aws -->

## 3. Integrate

- Clients: [Claude](integrations/claude.md) (Desktop, Code), Cursor and others via `satchel connect`.
- CI: the [GitHub Action](integrations/github-action.md) previews context repo pull requests, runs the eval gate and publishes on merge.
- Sources: [dbt](integrations/dbt.md), [Cube](integrations/cube.md), [SQLMesh](integrations/sqlmesh.md).
- [Writing a source adapter](adapters/writing-an-adapter.md) with `satchel-adapter-sdk`. Rules for community adapters: [compatibility](adapters/compatibility.md), [maturity tiers](adapters/maturity.md), [naming and listing](adapters/naming.md), and [wanted integrations](adapters/wanted.md).

## 4. Reference

- [CLI](reference/cli.md)
- [MCP tools](reference/mcp-tools.md)
- [Environment variables](reference/environment-variables.md)
- [REST API](reference/rest-api.md) (`satchel openapi` prints the full OpenAPI document; `ui/openapi.json` is the committed copy).

## 5. Design and contributing

- [Master architecture diagram](architecture/system.md)
- [Release notes](releases/0.10.0.md) (all releases: [GitHub releases](https://github.com/getsatchel/satchel/releases))
- [Contributing](https://github.com/getsatchel/satchel/blob/main/CONTRIBUTING.md)

## Working on these docs

The pages are plain markdown. Edit them here, in the same pull request as the change they describe; the website renders them from this repository. A push to `main` that changes `docs/` rebuilds https://getsatchel.dev (the `docs-site` workflow). New pages need an entry in the website's navigation, so mention them in the pull request.

**Interactive widgets.** The website shows interactive diagrams, explorers and screenshots inside some pages. Each one is placed by a marker, an HTML comment that GitHub hides:

```markdown
<!-- site: CurationLoopDiagram -->
<!-- site: DocScreenshot defaultShot=library allowSwitch -->
```

The website renders the widget where the marker is. A marker directly above a ```` ```mermaid ```` block replaces that diagram on the website, while GitHub still draws the Mermaid version. A marker directly above an image line (`![alt](../screenshots/....png)`) works the same way: GitHub shows the screenshot, the website shows the widget, which follows the reader's light or dark theme. Keep the markers when you edit a page, and never replace one with a Mermaid diagram or a picture: the website fails its build on a Mermaid block without a marker, because it cannot draw Mermaid. Pages under `architecture/` and `releases/` are linked on GitHub instead of rendered, so their diagrams stay Mermaid.
