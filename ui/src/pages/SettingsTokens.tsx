import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { endpoints } from "@/api/endpoints";
import type { AccessToken, ConnectedApp, NewToken, TokenPolicy } from "@/api/types";
import { CopyField } from "@/components/CopyField";
import { useToast } from "@/components/Toast";
import { EmptyState, ErrorBox, ICONS, Icon, Loading, Modal, Notice, SectionHeading, Segmented, Sheet, StatusDot, TableCard, type Tone } from "@/components/ui";
import { errMsg, fullTime, timeAgo, timeUntil } from "@/lib/format";

const LIFETIMES = [7, 30, 90, 180, 365];
const GRACE: { id: number; label: string }[] = [
  { id: 0, label: "None" },
  { id: 1, label: "1 hour" },
  { id: 24, label: "24 hours" },
  { id: 168, label: "7 days" },
];
const STATUS: Record<AccessToken["status"], { tone: Tone; label: string } | null> = {
  active: null,
  expiring: { tone: "warn", label: "expiring" },
  rotating: { tone: "accent", label: "rotated" },
  expired: { tone: "bad", label: "expired" },
};

const date = (iso: string) => new Date(iso).toLocaleDateString();

function expiry(t: AccessToken) {
  if (!t.expires_at) return "Never";
  if (t.status === "expired") return `Expired ${date(t.expires_at)}`;
  return t.status === "rotating" || t.status === "expiring" ? `Ends ${timeUntil(t.expires_at)}` : date(t.expires_at);
}

/** Settings → Access tokens: personal access tokens for agents, CI and scripts, and the OAuth apps signed in as you. */
export function TokensSection({ admin }: { admin: boolean }) {
  const [sp, setSp] = useSearchParams();
  const everyone = admin && sp.get("show") === "everyone";
  const q = useQuery({ queryKey: ["tokens", everyone], queryFn: () => endpoints.listTokens(everyone) });
  const [creating, setCreating] = useState(false);
  const [rotating, setRotating] = useState<AccessToken | null>(null);
  const [revoking, setRevoking] = useState<AccessToken | null>(null);
  const [issued, setIssued] = useState<NewToken | null>(null);
  const qc = useQueryClient();
  const toast = useToast();

  const revoke = useMutation({
    mutationFn: (t: AccessToken) => endpoints.revokeToken(t.id),
    onSuccess: (_, t) => {
      toast("ok", `Revoked ${t.name}`);
      setRevoking(null);
      void qc.invalidateQueries({ queryKey: ["tokens"] });
    },
    onError: (e) => toast("err", errMsg(e)),
  });

  const show = (v: "mine" | "everyone") =>
    setSp(
      (prev) => {
        const n = new URLSearchParams(prev);
        if (v === "mine") n.delete("show");
        else n.set("show", v);
        return n;
      },
      { replace: true },
    );

  const create = (
    <button type="button" className="btn btn-primary btn-sm" onClick={() => setCreating(true)}>
      <Icon d={ICONS.plus} size={14} /> Create token
    </button>
  );

  return (
    <>
      <section aria-labelledby="tokens-h">
        <SectionHeading id="tokens-h" icon={ICONS.link} title="Access tokens" count={q.data?.tokens.length} actions={create} />
        <div className="space-y-3">
          <p className="max-w-prose text-sm text-muted">
            For CI, scripts and agents that can't sign in with a browser. A token acts as its owner, with their role. Claude and Claude Code sign in with OAuth instead and appear under Connected apps.
          </p>
          {admin && (
            <Segmented
              label="Show"
              value={everyone ? "everyone" : "mine"}
              onChange={show}
              options={[
                { id: "mine", label: "Mine" },
                { id: "everyone", label: "Everyone's" },
              ]}
            />
          )}
          {q.isPending ? (
            <Loading />
          ) : q.isError ? (
            <ErrorBox error={q.error} />
          ) : q.data.tokens.length === 0 ? (
            <EmptyState title="No tokens." icon={ICONS.link}>
              Create one for a CI job or a script. You see it once, when it's created.
            </EmptyState>
          ) : (
            <TokensTable rows={q.data.tokens} everyone={everyone} onRotate={setRotating} onRevoke={setRevoking} />
          )}
        </div>
      </section>
      <AppsSection admin={admin} everyone={everyone} />
      {admin && q.data && <PolicySection policy={q.data.policy} />}

      {creating && q.data && (
        <CreateSheet
          policy={q.data.policy}
          admin={admin}
          onClose={() => setCreating(false)}
          onIssued={(t) => {
            setCreating(false);
            setIssued(t);
          }}
        />
      )}
      {rotating && (
        <RotateModal
          t={rotating}
          onClose={() => setRotating(null)}
          onIssued={(t) => {
            setRotating(null);
            setIssued(t);
          }}
        />
      )}
      {issued && <IssuedSheet t={issued} onClose={() => setIssued(null)} />}
      <Modal
        open={revoking !== null}
        onClose={() => setRevoking(null)}
        title={revoking ? `Revoke ${revoking.name}?` : ""}
        footer={
          <>
            <button type="button" className="btn" onClick={() => setRevoking(null)}>
              Cancel
            </button>
            <button type="button" className="btn btn-danger" disabled={revoke.isPending} onClick={() => revoking && revoke.mutate(revoking)}>
              {revoke.isPending ? "Revoking..." : "Revoke"}
            </button>
          </>
        }
      >
        <p className="text-sm">Anything using it stops working at once. This can't be undone.</p>
      </Modal>
    </>
  );
}

function TokensTable(props: { rows: AccessToken[]; everyone: boolean; onRotate: (t: AccessToken) => void; onRevoke: (t: AccessToken) => void }) {
  return (
    <TableCard>
      <thead className="border-b border-line">
        <tr>
          <th className="th w-full">Token</th>
          <th className="th hidden w-px whitespace-nowrap md:table-cell">Last used</th>
          <th className="th w-px whitespace-nowrap">Expires</th>
          <th className="th hidden w-px sm:table-cell">
            <span className="sr-only">Actions</span>
          </th>
        </tr>
      </thead>
      <tbody className="divide-y divide-line">
        {props.rows.map((t) => {
          const st = STATUS[t.status];
          const actions = <TokenActions t={t} onRotate={props.onRotate} onRevoke={props.onRevoke} />;
          return (
            <tr key={t.id} className={t.status === "expired" ? "text-muted" : undefined}>
              <td className="td min-w-[11rem]">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className={`font-medium [overflow-wrap:anywhere] ${t.status === "expired" ? "" : "text-ink"}`}>{t.name}</span>
                  {t.is_current && <span className="badge">this request</span>}
                  {st && <StatusDot tone={st.tone}>{st.label}</StatusDot>}
                </div>
                {props.everyone && (
                  <div className="mt-0.5 text-xs text-muted [overflow-wrap:anywhere]">
                    {t.email ?? "(no email)"} · {t.role}
                  </div>
                )}
                <div className="mt-0.5 text-xs text-muted md:hidden">{t.last_used_at ? `Used ${timeAgo(t.last_used_at)}` : "Never used"}</div>
                <div className="-ml-2 mt-1 sm:hidden">{actions}</div>
              </td>
              <td className="td hidden whitespace-nowrap text-muted md:table-cell" title={t.last_used_at ? fullTime(t.last_used_at) : undefined}>
                {t.last_used_at ? timeAgo(t.last_used_at) : "Never"}
              </td>
              <td className={`td whitespace-nowrap ${t.status === "expiring" ? "text-warn" : "text-muted"}`} title={t.expires_at ? fullTime(t.expires_at) : "Created before tokens had to expire"}>
                {expiry(t)}
              </td>
              <td className="td hidden whitespace-nowrap text-right sm:table-cell">{actions}</td>
            </tr>
          );
        })}
      </tbody>
    </TableCard>
  );
}

function TokenActions({ t, onRotate, onRevoke }: { t: AccessToken; onRotate: (t: AccessToken) => void; onRevoke: (t: AccessToken) => void }) {
  return (
    <span className="inline-flex gap-1">
      {t.status !== "expired" && t.status !== "rotating" && (
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => onRotate(t)} aria-label={`Rotate ${t.name}`}>
          Rotate
        </button>
      )}
      <button type="button" className="btn btn-ghost btn-sm text-bad" onClick={() => onRevoke(t)} aria-label={`Revoke ${t.name}`}>
        Revoke
      </button>
    </span>
  );
}

function CreateSheet({ policy, admin, onClose, onIssued }: { policy: TokenPolicy; admin: boolean; onClose: () => void; onIssued: (t: NewToken) => void }) {
  const [name, setName] = useState("");
  const options = [...new Set([...LIFETIMES.filter((d) => d <= policy.max_days), policy.max_days])].sort((a, b) => a - b);
  const [days, setDays] = useState(options.includes(policy.default_days) ? policy.default_days : options[options.length - 1]!);
  const [owner, setOwner] = useState("");
  const members = useQuery({ queryKey: ["members"], queryFn: endpoints.listMembers, enabled: admin });
  const active = (members.data?.members ?? []).filter((m) => m.status !== "deactivated");
  const [error, setError] = useState<string | null>(null);
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: () => endpoints.createToken({ name: name.trim(), expires_in_days: days, user_id: owner || null }),
    onSuccess: (t) => {
      void qc.invalidateQueries({ queryKey: ["tokens"] });
      onIssued(t);
    },
    onError: (e) => setError(errMsg(e)),
  });
  return (
    <Sheet
      open
      onClose={onClose}
      dirty={name.trim() !== ""}
      title="Create token"
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" form="token-form" className="btn btn-primary" disabled={save.isPending || !name.trim()}>
            {save.isPending ? "Creating..." : "Create"}
          </button>
        </>
      }
    >
      <form
        id="token-form"
        className="space-y-4"
        onSubmit={(ev) => {
          ev.preventDefault();
          setError(null);
          save.mutate();
        }}
      >
        <label className="block">
          <span className="label">Name</span>
          <input className="input w-full" value={name} onChange={(e) => setName(e.target.value)} placeholder="github-publish" maxLength={100} autoComplete="off" spellCheck={false} />
          <span className="mt-1 block text-xs text-muted">What uses it, so you know what breaks if you revoke it.</span>
        </label>
        <div>
          <span className="label">Expires after</span>
          <Segmented label="Expires after" options={options.map((d) => ({ id: d, label: `${d} days` }))} value={days} onChange={setDays} />
          <span className="mt-1 block text-xs text-muted">The workspace allows up to {policy.max_days} days. Rotate it before then.</span>
        </div>
        {admin && (
          <label className="block">
            <span className="label">For</span>
            <select className="input w-full" value={owner} onChange={(e) => setOwner(e.target.value)}>
              <option value="">Me</option>
              {active
                .filter((m) => !m.is_you)
                .map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.email ?? m.name} ({m.role})
                  </option>
                ))}
            </select>
            <span className="mt-1 block text-xs text-muted">For CI, invite a member such as ci@your-company with the role it needs, then create its token here.</span>
          </label>
        )}
        {error && <ErrorBox error={error} />}
      </form>
    </Sheet>
  );
}

function RotateModal({ t, onClose, onIssued }: { t: AccessToken; onClose: () => void; onIssued: (t: NewToken) => void }) {
  const [grace, setGrace] = useState(24);
  const qc = useQueryClient();
  const toast = useToast();
  const rotate = useMutation({
    mutationFn: () => endpoints.rotateToken(t.id, grace),
    onSuccess: (n) => {
      void qc.invalidateQueries({ queryKey: ["tokens"] });
      onIssued(n);
    },
    onError: (e) => toast("err", errMsg(e)),
  });
  return (
    <Modal
      open
      onClose={onClose}
      title={`Rotate ${t.name}?`}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="btn btn-primary" disabled={rotate.isPending} onClick={() => rotate.mutate()}>
            {rotate.isPending ? "Rotating..." : "Rotate"}
          </button>
        </>
      }
    >
      <div className="space-y-3 text-sm">
        <p>You get a new token with the same name, owner and lifetime. Replace the old one wherever it's used.</p>
        <div>
          <span className="label">Old token keeps working for</span>
          <Segmented label="Old token keeps working for" options={GRACE} value={grace} onChange={setGrace} />
        </div>
      </div>
    </Modal>
  );
}

function IssuedSheet({ t, onClose }: { t: NewToken; onClose: () => void }) {
  return (
    <Sheet
      open
      onClose={onClose}
      title={t.replaces ? `Rotated ${t.info.name}` : `Created ${t.info.name}`}
      footer={
        <button type="button" className="btn btn-primary" onClick={onClose}>
          Done
        </button>
      }
    >
      <div className="space-y-4">
        <Notice tone="warn">Copy the token now. Satchel stores only a hash, so it can't show it again.</Notice>
        <CopyField label="Token" value={t.token} secret />
        <p className="text-sm text-muted">
          {t.info.email ? `Acts as ${t.info.email} (${t.info.role}). ` : ""}
          {t.info.expires_at ? `Expires ${date(t.info.expires_at)}.` : ""}
          {t.replaces && (t.old_expires_at && new Date(t.old_expires_at) > new Date() ? ` The old token works until ${fullTime(t.old_expires_at)}.` : " The old token no longer works.")}
        </p>
        <div>
          <span className="label">Rotate it from CI</span>
          <p className="mb-2 text-xs text-muted">A token can replace itself, so a scheduled job can rotate its own secret:</p>
          <CopyField label="Command" value={`curl -X POST -H "Authorization: Bearer $SATCHEL_TOKEN" -H 'Content-Type: application/json' -d '{"grace_hours": 24}' ${window.location.origin}/v1/tokens/current/rotate`} />
        </div>
      </div>
    </Sheet>
  );
}

function AppsSection({ admin, everyone }: { admin: boolean; everyone: boolean }) {
  const q = useQuery({ queryKey: ["apps", everyone], queryFn: () => endpoints.listApps(everyone) });
  const [revoking, setRevoking] = useState<ConnectedApp | null>(null);
  const qc = useQueryClient();
  const toast = useToast();
  const revoke = useMutation({
    mutationFn: (a: ConnectedApp) => endpoints.revokeApp(a.id),
    onSuccess: (_, a) => {
      toast("ok", `Signed out ${a.client_name}`);
      setRevoking(null);
      void qc.invalidateQueries({ queryKey: ["apps"] });
    },
    onError: (e) => toast("err", errMsg(e)),
  });
  return (
    <section aria-labelledby="apps-h">
      <SectionHeading id="apps-h" icon={ICONS.command} title="Connected apps" count={q.data?.length} />
      {q.isPending ? (
        <Loading />
      ) : q.isError ? (
        <ErrorBox error={q.error} />
      ) : q.data.length === 0 ? (
        <EmptyState title="No connected apps." icon={ICONS.command}>
          {admin && everyone ? "Nobody has signed in an app with OAuth." : "Apps you sign in to Satchel with, such as Claude, show here."}
        </EmptyState>
      ) : (
        <TableCard>
          <thead className="border-b border-line">
            <tr>
              <th className="th w-full">App</th>
              <th className="th hidden w-px whitespace-nowrap md:table-cell">Signed in</th>
              <th className="th w-px whitespace-nowrap">Last used</th>
              <th className="th w-px">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {q.data.map((a) => (
              <tr key={a.id}>
                <td className="td min-w-[10rem]">
                  <div className="font-medium text-ink [overflow-wrap:anywhere]">{a.client_name}</div>
                  {everyone && <div className="mt-0.5 text-xs text-muted [overflow-wrap:anywhere]">{a.email ?? "(no email)"}</div>}
                </td>
                <td className="td hidden whitespace-nowrap text-muted md:table-cell" title={fullTime(a.signed_in_at)}>
                  {timeAgo(a.signed_in_at)}
                </td>
                <td className="td whitespace-nowrap text-muted" title={a.last_used_at ? fullTime(a.last_used_at) : undefined}>
                  {a.last_used_at ? timeAgo(a.last_used_at) : "Never"}
                </td>
                <td className="td whitespace-nowrap text-right">
                  <button type="button" className="btn btn-ghost btn-sm text-bad" onClick={() => setRevoking(a)} aria-label={`Sign out ${a.client_name}${everyone && a.email ? ` for ${a.email}` : ""}`}>
                    Sign out
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </TableCard>
      )}
      <Modal
        open={revoking !== null}
        onClose={() => setRevoking(null)}
        title={revoking ? `Sign out ${revoking.client_name}?` : ""}
        footer={
          <>
            <button type="button" className="btn" onClick={() => setRevoking(null)}>
              Cancel
            </button>
            <button type="button" className="btn btn-danger" disabled={revoke.isPending} onClick={() => revoking && revoke.mutate(revoking)}>
              {revoke.isPending ? "Signing out..." : "Sign out"}
            </button>
          </>
        }
      >
        <p className="text-sm">It loses access at once{revoking && !revoking.is_yours && revoking.email ? ` for ${revoking.email}` : ""}. Signing in again from the app reconnects it.</p>
      </Modal>
    </section>
  );
}

function PolicySection({ policy }: { policy: TokenPolicy }) {
  const [days, setDays] = useState(String(policy.max_days));
  const qc = useQueryClient();
  const toast = useToast();
  const n = Number(days);
  const valid = Number.isInteger(n) && n >= 1 && n <= 3650;
  const save = useMutation({
    mutationFn: () => endpoints.setTokenPolicy(n),
    onSuccess: (p) => {
      toast("ok", `New tokens can last up to ${p.max_days} days`);
      void qc.invalidateQueries({ queryKey: ["tokens"] });
    },
    onError: (e) => toast("err", errMsg(e)),
  });
  return (
    <section aria-labelledby="token-policy-h">
      <SectionHeading id="token-policy-h" icon={ICONS.clock} title="Token lifetime" />
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(ev) => {
          ev.preventDefault();
          save.mutate();
        }}
      >
        <label className="block">
          <span className="label">Longest lifetime for new tokens, in days</span>
          <input className="input w-32" type="number" min={1} max={3650} value={days} onChange={(e) => setDays(e.target.value)} />
        </label>
        <button type="submit" className="btn" disabled={!valid || n === policy.max_days || save.isPending}>
          {save.isPending ? "Saving..." : "Save"}
        </button>
      </form>
      <p className="mt-2 text-xs text-muted">Existing tokens keep their expiry. Rotating one gives it at most this lifetime.</p>
    </section>
  );
}
