# Authentication, OIDC & members

Satchel acts as an **OIDC relying party** (authorization code + PKCE, confidential client) for human UI sign-in, and as an **OAuth 2.1 authorization server** for MCP clients so agents act as the signed-in user.

## 1. Identity provider setup (OIDC)

In every provider, register the redirect/callback URI as:

```text
<SATCHEL_PUBLIC_URL>/auth/callback
```

Satchel requests `openid email profile` scopes and checks `email_verified` by default.

| IdP | Setup | `SATCHEL_OIDC_ISSUER` |
|---|---|---|
| **Google** | Cloud Console → APIs & Services → Credentials → OAuth client ID (Web application); add redirect URI; configure consent screen (Internal for Workspace). | `https://accounts.google.com` |
| **Okta** | Applications → Create App Integration → OIDC → Web Application; add sign-in redirect URI; assign users or groups. | `https://<org>.okta.com` (or `https://<org>.okta.com/oauth2/default`) |
| **Microsoft Entra ID** | App registrations → New registration (Web) → add redirect URI; create client secret; Token configuration → add optional `email` claim to ID token. Set `SATCHEL_OIDC_REQUIRE_VERIFIED_EMAIL=false` (single-tenant only; Entra omits `email_verified`). | `https://login.microsoftonline.com/<tenant-id>/v2.0` |
| **Amazon Cognito** | Create a User Pool app client with authorization code grant and `openid email profile`. Optional: set `SATCHEL_OIDC_CREATE_USERS=true` to auto-create Cognito users when inviting members. | `https://cognito-idp.<region>.amazonaws.com/<pool-id>` |
| **Dex** *(local)* | `docker compose -f deploy/compose/docker-compose.yml --profile auth up -d`. Static user `analyst@satchel.test` / `password`, client `satchel` / `satchel-secret`. | `http://localhost:5556/dex` |

Set `SATCHEL_OIDC_CLIENT_ID` and `SATCHEL_OIDC_CLIENT_SECRET` via environment variables or your secret manager (Satchel never stores them in Postgres).

### Local end-to-end with Dex

```bash
cd deploy/compose && docker compose --profile auth up -d && cd ../../server
export SATCHEL_MIGRATION_DATABASE_URL=postgresql+psycopg://satchel:satchel@localhost:5433/satchel
export SATCHEL_EMBEDDING_PROVIDER=hash
uv run satchel db upgrade
uv run satchel sync import ../examples/jaffle-shop/context -w jaffle
uv run satchel token create -w jaffle --user analyst@satchel.test --name seed
export SATCHEL_PUBLIC_URL=http://localhost:8080 SATCHEL_OIDC_ISSUER=http://localhost:5556/dex \
       SATCHEL_OIDC_CLIENT_ID=satchel SATCHEL_OIDC_CLIENT_SECRET=satchel-secret
uv run satchel serve api --port 8080 &
.venv/bin/python ../scripts/oauth_smoke.py
```

## 2. Browser UI sign-in & API auth

- `GET /auth/login?workspace=<slug>&next=/path` renders the sign-in page (accepts optional `&login_hint=<email>`). Set `SATCHEL_OIDC_DISPLAY_NAME` to customize the button label (otherwise guessed from the issuer).
- Successful login sets the `satchel_session` cookie. `GET /auth/me` returns the user and `csrf_token` (send as `X-CSRF-Token` on state-changing requests); `POST /auth/logout` ends the session.
- `/v1/*` accepts either the session cookie or `Authorization: Bearer <PAT or OAuth access token>`.
- Unverified `X-Satchel-Workspace` / `X-Satchel-User` headers only work with `SATCHEL_DEV_AUTH=1` in development (refused in production).

## 3. Members, invites & sign-in policy

Manage workspace access under **Settings → Members** (admins only; see [roles](../concepts/how-it-works.md#roles)).

- **Invite members:** Enter one or more email addresses and a role (default `analyst`). Their first sign-in with that verified email links the account. Each invite includes a **Copy link** URL that pre-selects the workspace and passes `login_hint` to the IdP.
- **Auto-creating IdP accounts (Cognito):** With `SATCHEL_OIDC_CREATE_USERS=true`, inviting a member also creates their Cognito user and emails a temporary password (requires `cognito-idp:AdminCreateUser`).
- **Role changes & deactivation:** Change roles inline or **Deactivate** a member to immediately refuse their tokens, sessions, and sign-ins while preserving their history. Guards prevent changing your own role, deactivating yourself, or removing the last active admin.
- **Self-provisioning sign-in policy:** By default, uninvited users are refused. Admins can allow people from specific email domains to join automatically as `explorer` on first sign-in:
  ```bash
  satchel workspace auth -w SLUG --provision explorer --allow-domain example.com
  ```

All membership changes are recorded in the audit log (`user.invite`, `user.role_change`, `user.disable`, `user.enable`, `user.uninvite`, `user.idp_account`, `workspace.auth.update`). REST: `GET/POST /v1/members`, `PATCH/DELETE /v1/members/{id}`, `PUT /v1/members/sign-in`.
