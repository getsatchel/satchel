"""Settings → Access tokens (``satchel.api.tokens``): create, list, rotate with grace, revoke,
self-rotation, connected OAuth apps and the lifetime policy."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select

from satchel.mcp.auth import create_token, hash_token, verify_token
from satchel.store.db import admin_session
from satchel.store.models import ApiToken, OAuthClient
from tests.test_settings_admin import Env, make_env


def bearer(raw: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {raw}"}


def listed(env: Env, role: str = "admin", **params: Any) -> dict[str, dict[str, Any]]:
    r = env.client.get("/v1/tokens", headers=env.h(role), params=params)
    assert r.status_code == 200, r.text
    return {f"{t['email']}/{t['name']}": t for t in r.json()["tokens"]}


def test_create_list_revoke(app_engine: Engine, tmp_path: Path) -> None:
    env = make_env(app_engine, tmp_path)
    admin, cur = f"admin@{env.slug}.test", f"curator@{env.slug}.test"
    r = env.post("/v1/tokens", {"name": "laptop", "expires_in_days": 30}, role="curator")
    assert r.status_code == 201, r.text
    raw = r.json()["token"]
    assert raw.startswith("satchel_pat_") and verify_token(raw, engine=app_engine) is not None
    info = r.json()["info"]
    assert info["email"] == cur and info["status"] == "active" and info["is_yours"]
    exp = datetime.fromisoformat(info["expires_at"])
    assert timedelta(days=29) < exp - datetime.now(UTC) <= timedelta(days=30)

    # an admin creates one for a CI member; curators can't
    ci = str(env.users["explorer"])
    assert env.post("/v1/tokens", {"name": "ci", "user_id": ci},
                    role="curator").status_code == 403
    assert env.post("/v1/tokens", {"name": "ci", "user_id": ci}).status_code == 201

    assert set(listed(env, "curator")) == {f"{cur}/laptop"}
    assert env.client.get("/v1/tokens?all=true", headers=env.h("curator")).status_code == 403
    assert set(listed(env, all="true")) == {f"{cur}/laptop", f"explorer@{env.slug}.test/ci"}
    assert listed(env) == {}  # the admin has none of their own

    # someone else's token is invisible to a non-admin; the owner and admins can revoke
    tid = listed(env, "curator")[f"{cur}/laptop"]["id"]
    assert env.client.delete(f"/v1/tokens/{tid}", headers=env.h("explorer")).status_code == 404
    assert env.client.delete(f"/v1/tokens/{tid}", headers=env.h()).status_code == 204
    assert verify_token(raw, engine=app_engine) is None
    assert listed(env, "curator") == {}
    assert [a.target["name"] for a in env.actions("token.revoke")] == ["laptop"]
    assert len(env.actions("token.create")) == 2
    assert admin not in {a.target.get("email") for a in env.actions("token.create")}


def test_policy_and_person_only_create(app_engine: Engine, tmp_path: Path) -> None:
    env = make_env(app_engine, tmp_path)
    assert env.post("/v1/tokens", {"name": "x", "expires_in_days": 400}).status_code == 422
    r = env.client.put("/v1/tokens/policy", json={"max_days": 30}, headers=env.h())
    assert r.json() == {"max_days": 30, "default_days": 30}
    assert env.client.put("/v1/tokens/policy", json={"max_days": 30},
                          headers=env.h("curator")).status_code == 403
    assert env.post("/v1/tokens", {"name": "x", "expires_in_days": 31}).status_code == 422
    body = env.client.get("/v1/tokens", headers=env.h()).json()
    assert body["policy"] == {"max_days": 30, "default_days": 30}

    # a bearer token can't mint more tokens or rotate others by id
    raw, tid = create_token(env.slug, f"admin@{env.slug}.test", "cli", engine=app_engine)
    assert env.client.post("/v1/tokens", json={"name": "y", "expires_in_days": 1},
                           headers=bearer(raw)).status_code == 403
    assert env.client.post(f"/v1/tokens/{tid}/rotate", json={},
                           headers=bearer(raw)).status_code == 403


def test_rotate_with_grace(app_engine: Engine, tmp_path: Path) -> None:
    env = make_env(app_engine, tmp_path)
    r = env.post("/v1/tokens", {"name": "github", "expires_in_days": 60})
    old_raw, old_id = r.json()["token"], r.json()["info"]["id"]

    r = env.post(f"/v1/tokens/{old_id}/rotate", {"grace_hours": 2})
    assert r.status_code == 201, r.text
    body = r.json()
    new_raw = body["token"]
    assert body["replaces"] == old_id and body["info"]["name"] == "github"
    life = datetime.fromisoformat(body["info"]["expires_at"]) - datetime.now(UTC)
    assert timedelta(days=59) < life <= timedelta(days=60)
    left = datetime.fromisoformat(body["old_expires_at"]) - datetime.now(UTC)
    assert timedelta(hours=1) < left <= timedelta(hours=2)
    # both work during the grace period; the old one shows as rotating and can't rotate again
    assert verify_token(old_raw, engine=app_engine) is not None
    assert verify_token(new_raw, engine=app_engine) is not None
    toks = env.client.get("/v1/tokens", headers=env.h()).json()["tokens"]
    assert sorted(t["status"] for t in toks) == ["active", "rotating"]
    assert env.post(f"/v1/tokens/{old_id}/rotate", {}).status_code == 409

    # grace 0 revokes the old token at once
    new_id = body["info"]["id"]
    r = env.post(f"/v1/tokens/{new_id}/rotate", {"grace_hours": 0})
    assert verify_token(new_raw, engine=app_engine) is None
    assert verify_token(r.json()["token"], engine=app_engine) is not None
    assert len(env.actions("token.rotate")) == 2


def test_self_rotation(app_engine: Engine, tmp_path: Path) -> None:
    env = make_env(app_engine, tmp_path)
    raw, tid = create_token(env.slug, f"curator@{env.slug}.test", "ci", engine=app_engine)
    r = env.client.post("/v1/tokens/current/rotate", json={"grace_hours": 1},
                        headers=bearer(raw))
    assert r.status_code == 201, r.text
    assert r.json()["replaces"] == str(tid)
    # a never-expiring legacy token rotates into the default lifetime
    life = datetime.fromisoformat(r.json()["info"]["expires_at"]) - datetime.now(UTC)
    assert timedelta(days=89) < life <= timedelta(days=90)
    new = r.json()["token"]
    assert verify_token(raw, engine=app_engine) is not None  # grace
    assert env.client.post("/v1/tokens/current/rotate", json={},
                           headers=bearer(raw)).status_code == 409
    assert env.client.post("/v1/tokens/current/rotate", json={},
                           headers=bearer(new)).status_code == 201
    # not a bearer call: nothing to rotate
    assert env.post("/v1/tokens/current/rotate", {}).status_code == 400


def _grant(engine: Engine, env: Env, role: str, client_id: str) -> uuid.UUID:
    fam = uuid.uuid4()
    now = datetime.now(UTC)
    with admin_session(engine=engine) as s:
        if s.scalars(select(OAuthClient).where(OAuthClient.client_id == client_id)).first() is None:
            s.add(OAuthClient(client_id=client_id, client_name="Claude", redirect_uris=["x"],
                              grant_types=["authorization_code"], registration_kind="dcr"))
            s.flush()
        for kind, ttl in (("oauth_access", timedelta(hours=1)), ("oauth_refresh",
                                                                 timedelta(days=30))):
            s.add(ApiToken(workspace_id=env.ws_id, user_id=env.users[role],
                           hash=hash_token(uuid.uuid4().hex), name=f"oauth:{client_id}",
                           kind=kind, client_id=client_id, family_id=fam, resource="r",
                           expires_at=now + ttl, last_used_at=now))
    return fam


def test_connected_apps(app_engine: Engine, tmp_path: Path) -> None:
    env = make_env(app_engine, tmp_path)
    cid = f"client-{uuid.uuid4().hex[:8]}"
    mine = _grant(app_engine, env, "curator", cid)
    theirs = _grant(app_engine, env, "explorer", cid)

    r = env.client.get("/v1/tokens/apps", headers=env.h("curator"))
    assert r.status_code == 200, r.text
    assert [(a["id"], a["client_name"], a["is_yours"]) for a in r.json()] == [
        (str(mine), "Claude", True)]
    assert env.client.get("/v1/tokens/apps?all=true",
                          headers=env.h("curator")).status_code == 403
    assert {a["id"] for a in env.client.get("/v1/tokens/apps?all=true",
                                            headers=env.h()).json()} == {str(mine), str(theirs)}

    assert env.client.delete(f"/v1/tokens/apps/{theirs}",
                             headers=env.h("curator")).status_code == 404
    assert env.client.delete(f"/v1/tokens/apps/{mine}",
                             headers=env.h("curator")).status_code == 204
    assert env.client.get("/v1/tokens/apps", headers=env.h("curator")).json() == []
    with admin_session(engine=app_engine) as s:
        assert all(t.revoked_at is not None for t in s.scalars(
            select(ApiToken).where(ApiToken.family_id == mine)))
    assert [a.target["tokens"] for a in env.actions("oauth.revoke")] == [2]
