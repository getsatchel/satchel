"""Settings → Access tokens: personal access tokens and connected OAuth apps.

* ``GET /v1/tokens``: your live tokens; ``?all=true`` (admin) every member's. Also the
  workspace's token policy.
* ``POST /v1/tokens``: create a token for yourself (an admin may create one for another member,
  such as a CI user). The token is returned once. An expiry is required, up to the policy's
  ``max_days``.
* ``POST /v1/tokens/{id}/rotate``: a new token with the same name, owner and lifetime. The old
  one keeps working for ``grace_hours`` (default 24), so a CI secret can be swapped without an
  outage.
* ``POST /v1/tokens/current/rotate``: the bearer token rotates itself, so a scheduled job can
  rotate its own secret.
* ``DELETE /v1/tokens/{id}``: revoke now.
* ``GET /v1/tokens/apps``, ``DELETE /v1/tokens/apps/{grant_id}``: OAuth clients (Claude, Claude
  Code) signed in as you (``?all=true`` for admins: everyone's), and revoking one grant.
* ``PUT /v1/tokens/policy``: the longest token lifetime the workspace allows (admin).

Creating a token or rotating one by id needs a signed-in person (the UI session), not a bearer
token: a leaked token cannot mint itself long-lived successors, only rotate itself. Owners
manage their own tokens; admins manage everyone's. Every change is audited (``token.create``,
``token.rotate``, ``token.revoke``, ``oauth.revoke``, ``workspace.tokens.update``).
"""


import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from satchel.api.auth import Auth, Caller
from satchel.api.common import audit
from satchel.mcp.auth import DEFAULT_SCOPES, PREFIX, hash_token
from satchel.oauth.tokens import revoke_family
from satchel.store.db import admin_session, workspace_session
from satchel.store.models import ApiToken, AppUser, OAuthClient, Workspace

DEFAULT_DAYS = 90
DEFAULT_MAX_DAYS = 365
MAX_GRACE_HOURS = 168
EXPIRING_SOON = timedelta(days=14)

Status = Literal["active", "expiring", "expired", "rotating"]


class TokenOut(BaseModel):
    id: uuid.UUID
    name: str
    user_id: uuid.UUID
    email: str | None
    role: str
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None = Field(description="None: never (created before the policy).")
    status: Status = Field(
        description="expiring: within 14 days; rotating: replaced, working until expires_at.")
    is_yours: bool
    is_current: bool = Field(description="The token this request was made with.")


class TokenPolicy(BaseModel):
    max_days: int = Field(DEFAULT_MAX_DAYS, ge=1, le=3650,
                          description="The longest lifetime a new token may have.")
    default_days: int = Field(DEFAULT_DAYS, description="The lifetime offered by default.")


class TokensOut(BaseModel):
    tokens: list[TokenOut]
    policy: TokenPolicy


class TokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    expires_in_days: int = Field(DEFAULT_DAYS, ge=1)
    user_id: uuid.UUID | None = Field(None, description="Admins only: the member it is for.")


class TokenRotate(BaseModel):
    grace_hours: int = Field(24, ge=0, le=MAX_GRACE_HOURS,
                             description="How long the old token keeps working.")


class NewTokenOut(BaseModel):
    token: str = Field(description="Shown once. Only its hash is stored.")
    info: TokenOut
    replaces: uuid.UUID | None = None
    old_expires_at: datetime | None = None


class AppOut(BaseModel):
    id: uuid.UUID = Field(description="The grant: every token issued from one sign-in.")
    client_name: str
    client_id: str
    user_id: uuid.UUID
    email: str | None
    signed_in_at: datetime
    last_used_at: datetime | None
    is_yours: bool


class PolicyIn(BaseModel):
    max_days: int = Field(ge=1, le=3650)


def _policy(ws: Workspace) -> TokenPolicy:
    cfg = (ws.settings or {}).get("tokens", {})
    max_days = int(cfg.get("max_days", DEFAULT_MAX_DAYS))
    return TokenPolicy(max_days=max_days, default_days=min(DEFAULT_DAYS, max_days))


def _status(t: ApiToken, now: datetime) -> Status:
    if t.expires_at is not None and t.expires_at <= now:
        return "expired"
    if t.rotated_at is not None:
        return "rotating"
    if t.expires_at is not None and t.expires_at - now <= EXPIRING_SOON:
        return "expiring"
    return "active"


def _out(t: ApiToken, u: AppUser, who: Caller, now: datetime) -> TokenOut:
    return TokenOut(
        id=t.id, name=t.name, user_id=t.user_id, email=u.email, role=u.role,
        created_at=t.created_at, last_used_at=t.last_used_at, expires_at=t.expires_at,
        status=_status(t, now), is_yours=t.user_id == who.user_id,
        is_current=t.id == who.token_id,
    )


def _mint(s: Session, user: AppUser, name: str, days: int) -> tuple[str, ApiToken]:
    raw = PREFIX + secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    tok = ApiToken(workspace_id=user.workspace_id, user_id=user.id, hash=hash_token(raw),
                   name=name, scopes=list(DEFAULT_SCOPES), created_at=now,
                   expires_at=now + timedelta(days=days))
    s.add(tok)
    s.flush()
    return raw, tok


def make_router(auth: Auth) -> APIRouter:
    r = APIRouter(tags=["tokens"])
    Who = Annotated[Caller, Depends(auth.require("explorer"))]
    Adm = Annotated[Caller, Depends(auth.require("admin"))]
    eng = auth.ctx.engine

    def session(who: Caller):  # type: ignore[no-untyped-def]
        return workspace_session(who.workspace_id, who.user_id, engine=eng)

    def need_person(who: Caller, what: str) -> None:
        if who.auth == "bearer":
            raise HTTPException(403, f"{what} needs a signed-in person (the UI), not a token")
        if who.user_id is None:
            raise HTTPException(403, f"{what} needs a member")

    def ws_of(s: Session, who: Caller) -> Workspace:
        ws = s.get(Workspace, who.workspace_id)
        assert ws is not None
        return ws

    def live_token(s: Session, who: Caller, token_id: uuid.UUID) -> tuple[ApiToken, AppUser]:
        row = s.execute(
            select(ApiToken, AppUser).join(AppUser, AppUser.id == ApiToken.user_id)
            .where(ApiToken.id == token_id, ApiToken.kind == "pat",
                   ApiToken.revoked_at.is_(None))
        ).first()
        if row is None or (row[0].user_id != who.user_id and not who.has_role("admin")):
            raise HTTPException(404, "no such token")
        return row[0], row[1]

    def rotate(s: Session, who: Caller, old: ApiToken, user: AppUser,
               grace_hours: int) -> NewTokenOut:
        now = datetime.now(UTC)
        if old.expires_at is not None and old.expires_at <= now:
            raise HTTPException(409, "this token has expired; create a new one")
        if old.rotated_at is not None:
            raise HTTPException(409, "this token was already rotated")
        policy = _policy(ws_of(s, who))
        lifetime = ((old.expires_at - old.created_at).days if old.expires_at
                    else policy.default_days)
        raw, new = _mint(s, user, old.name, max(1, min(lifetime, policy.max_days)))
        until = now + timedelta(hours=grace_hours)
        old.rotated_at = now
        old.expires_at = until if old.expires_at is None else min(old.expires_at, until)
        if grace_hours == 0:
            old.revoked_at = now
        audit(s, who, "token.rotate", {"token": old.id, "new_token": new.id, "name": old.name,
                                       "user": user.id, "old_expires_at": old.expires_at,
                                       "expires_at": new.expires_at})
        return NewTokenOut(token=raw, info=_out(new, user, who, now), replaces=old.id,
                           old_expires_at=old.expires_at)

    @r.get("/v1/tokens", response_model=TokensOut)
    def list_tokens(who: Who, all: bool = False) -> TokensOut:
        if all and not who.has_role("admin"):
            raise HTTPException(403, "requires the admin role to see everyone's tokens")
        now = datetime.now(UTC)
        with session(who) as s:
            stmt = (
                select(ApiToken, AppUser).join(AppUser, AppUser.id == ApiToken.user_id)
                .where(ApiToken.kind == "pat", ApiToken.revoked_at.is_(None),
                       ApiToken.expires_at.is_(None)
                       | (ApiToken.expires_at > now - timedelta(days=30)))
                .order_by(func.lower(func.coalesce(AppUser.email, "")),
                          ApiToken.created_at.desc())
            )
            if not all:
                stmt = stmt.where(ApiToken.user_id == who.user_id)
            rows = s.execute(stmt).all()
            return TokensOut(tokens=[_out(t, u, who, now) for t, u in rows],
                             policy=_policy(ws_of(s, who)))

    @r.post("/v1/tokens", response_model=NewTokenOut, status_code=201)
    def create(req: TokenCreate, who: Who) -> NewTokenOut:
        need_person(who, "creating a token")
        uid = req.user_id or who.user_id
        if uid != who.user_id and not who.has_role("admin"):
            raise HTTPException(403, "requires the admin role to create a token for someone else")
        with session(who) as s:
            policy = _policy(ws_of(s, who))
            if req.expires_in_days > policy.max_days:
                raise HTTPException(
                    422, f"the workspace allows tokens of up to {policy.max_days} days")
            user = s.get(AppUser, uid)
            if user is None:
                raise HTTPException(404, "no such member")
            if user.disabled_at is not None:
                raise HTTPException(409, "this member is deactivated")
            raw, tok = _mint(s, user, req.name.strip(), req.expires_in_days)
            audit(s, who, "token.create", {"token": tok.id, "name": tok.name, "user": user.id,
                                           "email": user.email, "role": user.role,
                                           "expires_at": tok.expires_at})
            return NewTokenOut(token=raw, info=_out(tok, user, who, datetime.now(UTC)))

    @r.post("/v1/tokens/current/rotate", response_model=NewTokenOut, status_code=201)
    def rotate_current(req: TokenRotate, who: Who) -> NewTokenOut:
        if who.auth != "bearer" or who.token_kind != "pat" or who.token_id is None:
            raise HTTPException(400, "call this with the personal access token to rotate")
        with session(who) as s:
            tok, user = live_token(s, who, who.token_id)
            return rotate(s, who, tok, user, req.grace_hours)

    @r.post("/v1/tokens/{token_id}/rotate", response_model=NewTokenOut, status_code=201)
    def rotate_by_id(token_id: uuid.UUID, req: TokenRotate, who: Who) -> NewTokenOut:
        need_person(who, "rotating a token by id")
        with session(who) as s:
            tok, user = live_token(s, who, token_id)
            return rotate(s, who, tok, user, req.grace_hours)

    @r.delete("/v1/tokens/{token_id}", status_code=204)
    def revoke(token_id: uuid.UUID, who: Who) -> Response:
        with session(who) as s:
            tok, _user = live_token(s, who, token_id)
            tok.revoked_at = datetime.now(UTC)
            audit(s, who, "token.revoke", {"token": tok.id, "name": tok.name,
                                           "user": tok.user_id})
        return Response(status_code=204)

    @r.get("/v1/tokens/apps", response_model=list[AppOut])
    def list_apps(who: Who, all: bool = False) -> list[AppOut]:
        if all and not who.has_role("admin"):
            raise HTTPException(403, "requires the admin role to see everyone's apps")
        now = datetime.now(UTC)
        with session(who) as s:
            # A grant is live while its refresh token is: access tokens last an hour.
            live = (
                select(ApiToken.family_id)
                .where(ApiToken.kind == "oauth_refresh", ApiToken.revoked_at.is_(None),
                       ApiToken.family_id.is_not(None),
                       (ApiToken.expires_at.is_(None)) | (ApiToken.expires_at > now))
            )
            stmt = (
                select(ApiToken.family_id, ApiToken.user_id, ApiToken.client_id,
                       func.min(ApiToken.created_at), func.max(ApiToken.last_used_at))
                .where(ApiToken.family_id.in_(live))
                .group_by(ApiToken.family_id, ApiToken.user_id, ApiToken.client_id)
            )
            if not all:
                stmt = stmt.where(ApiToken.user_id == who.user_id)
            rows = s.execute(stmt).all()
            emails = dict(s.execute(select(AppUser.id, AppUser.email).where(
                AppUser.id.in_({r[1] for r in rows}))).tuples().all())
        # oauth_client is global (admin-only under RLS); read just these clients' names.
        ids = {r[2] for r in rows if r[2]}
        with admin_session(engine=eng) as a:
            names = dict(a.execute(select(OAuthClient.client_id, OAuthClient.client_name)
                                   .where(OAuthClient.client_id.in_(ids))).tuples().all())
        out = [
            AppOut(id=fam, client_name=names.get(cid or "", cid or "unknown client"),
                   client_id=cid or "", user_id=uid,
                   email=emails.get(uid),
                   signed_in_at=first, last_used_at=last, is_yours=uid == who.user_id)
            for fam, uid, cid, first, last in rows
        ]
        return sorted(out, key=lambda a: (a.email or "", a.signed_in_at))

    @r.delete("/v1/tokens/apps/{grant_id}", status_code=204)
    def revoke_app(grant_id: uuid.UUID, who: Who) -> Response:
        with session(who) as s:
            tok = s.scalars(select(ApiToken).where(ApiToken.family_id == grant_id)).first()
            if tok is None or (tok.user_id != who.user_id and not who.has_role("admin")):
                raise HTTPException(404, "no such app")
            n = revoke_family(s, grant_id)
            audit(s, who, "oauth.revoke", {"grant": grant_id, "client_id": tok.client_id,
                                           "user": tok.user_id, "tokens": n})
        return Response(status_code=204)

    @r.put("/v1/tokens/policy", response_model=TokenPolicy)
    def set_policy(req: PolicyIn, who: Adm) -> TokenPolicy:
        with session(who) as s:
            ws = ws_of(s, who)
            before = _policy(ws).max_days
            ws.settings = {**(ws.settings or {}), "tokens": {"max_days": req.max_days}}
            flag_modified(ws, "settings")
            audit(s, who, "workspace.tokens.update", {"from": before, "to": req.max_days})
            return _policy(ws)

    return r
