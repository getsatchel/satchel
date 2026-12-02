import { useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { endpoints } from "@/api/endpoints";
import type { Analytics, AssetNode, EvalRun } from "@/api/types";
import { MOD_KEY, useCommandPalette } from "@/components/CommandPalette";
import { ConnectSheet } from "@/components/ConnectAgent";
import { useToast } from "@/components/Toast";
import {
  Dropdown,
  ErrorBox,
  Icon,
  ICONS,
  ItemKey,
  Segmented,
  type MenuItem,
} from "@/components/ui";
import { errMsg, fullTime, timeAgo } from "@/lib/format";
import { useRole } from "@/lib/role";
import { Home } from "@/pages/Home";
import { change, pct as obsPct } from "@/pages/Observability";

const DASH = "–";
const PERIODS = [7, 30, 90] as const;

const SOURCE_LABEL: Record<string, string> = {
  signals: "Gap",
  hygiene: "Hygiene",
  golden: "Golden query",
};

function Skel({ w = "w-12", h = "h-5" }: { w?: string; h?: string }) {
  return <span className={`inline-block ${h} ${w} animate-pulse rounded bg-sunken align-middle`} aria-hidden />;
}

const fmt = (n: number | null | undefined) => (n == null || Number.isNaN(n) ? DASH : n.toLocaleString());
const pct = (num: number, den: number) => (den > 0 ? `${Math.round((num / den) * 100)}%` : DASH);

function val<T>(q: UseQueryResult<T>, pick: (d: T) => ReactNode): ReactNode {
  if (q.isPending) return <Skel />;
  if (q.isError || q.data === undefined) return DASH;
  return pick(q.data);
}

function coverage(nodes: AssetNode[]) {
  const c = { tables: 0, documented: 0, endorsed: 0, excluded: 0 };
  const walk = (n: AssetNode) => {
    if ((n.kind === "table" || n.kind === "view") && !n.dropped) {
      c.tables++;
      if (n.has_doc) c.documented++;
      if (n.endorsed) c.endorsed++;
      if (n.excluded_from_ai) c.excluded++;
    }
    n.children.forEach(walk);
  };
  nodes.forEach(walk);
  return c;
}

function latestFinished(runs: EvalRun[]): EvalRun | undefined {
  return runs
    .filter((r) => r.finished_at && r.status !== "running")
    .sort((a, b) => String(b.finished_at).localeCompare(String(a.finished_at)))[0];
}

export function Dashboard() {
  const { can, loaded, me } = useRole();
  if (!loaded) return null;
  if (!can("curator")) return <Home />;
  return <CuratorDashboard isAdmin={me.data?.role === "admin"} />;
}

function CuratorDashboard({ isAdmin }: { isAdmin: boolean }) {
  const openPalette = useCommandPalette();
  const qc = useQueryClient();
  const toast = useToast();

  const sug = useQuery({
    queryKey: ["suggestions", "open", "evidence"],
    queryFn: () => endpoints.listSuggestions({ status: "open", sort: "evidence" }),
  });
  const props = useQuery({ queryKey: ["proposals"], queryFn: endpoints.listProposals });
  const changes = useQuery({ queryKey: ["changes"], queryFn: endpoints.listChanges });
  const releases = useQuery({ queryKey: ["releases"], queryFn: () => endpoints.listReleases("published") });

  const runCuration = useMutation({
    mutationFn: () => endpoints.runCuration(true),
    onSuccess: (r) => {
      toast(
        "ok",
        `Curation finished: ${r.suggestions_created} new, ${r.suggestions_extended} extended, ${r.drafted} drafted` +
          (r.llm === "none" ? " (no LLM configured, drafting skipped)" : ""),
      );
      if (r.errors.length) toast("err", r.errors.join("; "));
      void qc.invalidateQueries({ queryKey: ["suggestions"] });
      void qc.invalidateQueries({ queryKey: ["items"] });
      void qc.invalidateQueries({ queryKey: ["changes"] });
    },
    onError: (e) => toast("err", errMsg(e)),
  });

  const sugCount = sug.data?.total ?? 0;
  const propCount = props.data?.proposals.length ?? 0;
  const inboxTotal = sugCount + propCount;
  const draftCount = changes.data?.changes.length ?? 0;
  const currentRelease = releases.data?.releases.find((r) => r.is_current) ?? releases.data?.releases[0];

  const primaryAction =
    inboxTotal > 0
      ? { label: `Review ${inboxTotal} in Inbox`, to: "/inbox" }
      : draftCount > 0
        ? { label: `Preview & publish (${draftCount})`, to: "/releases" }
        : { label: "New context item", to: "/library/new" };

  const menuItems: MenuItem[] = [
    { label: "New context item", icon: ICONS.plus, to: "/library/new" },
    { label: "Connect an agent", icon: ICONS.external, to: "/dashboard?sheet=connect" },
  ];
  if (isAdmin) {
    menuItems.push({
      label: runCuration.isPending ? "Running curation..." : "Run curation now",
      icon: ICONS.pulse,
      onSelect: () => runCuration.mutate(),
      disabled: runCuration.isPending,
    });
  }

  return (
    <>
      <header className="mb-7 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold tracking-[-0.02em] text-ink sm:text-2xl">Dashboard</h1>
          <p className="mt-1 text-sm text-muted">Review agent findings, ship context updates, and track answer quality.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="btn btn-ghost hidden gap-1 font-mono text-xs text-muted sm:inline-flex"
            onClick={openPalette}
            aria-label="Open command palette"
            aria-keyshortcuts="Meta+K Control+K"
          >
            <Icon d={ICONS.command} size={13} />
            {MOD_KEY === "⌘" ? "⌘K" : "Ctrl+K"}
          </button>
          <Dropdown
            label="More actions"
            items={menuItems}
            menuClassName="btn px-2.5"
            trigger={
              <>
                <Icon d={ICONS.plus} size={14} />
                <span>More</span>
                <Icon d={ICONS.down} size={13} className="text-muted" />
              </>
            }
          />
          <Link to={primaryAction.to} className="btn btn-primary">
            {primaryAction.label}
          </Link>
        </div>
      </header>

      <div className="space-y-8">
        <LoopStrip
          sug={sug}
          props={props}
          changes={changes}
          releases={releases}
        />

        <GetStarted />

        <div className="grid items-start gap-8 lg:grid-cols-[minmax(0,1.45fr)_minmax(19rem,1fr)]">
          <NeedsReview sug={sug} props={props} />
          <UnpublishedDrafts changes={changes} currentReleaseSeq={currentRelease?.seq ?? null} />
        </div>

        <div className="border-t border-line pt-7">
          <AgentActivity />
          <ContextHealth releases={releases} />
        </div>
      </div>

      <ConnectSheet />
    </>
  );
}

function LoopStrip(props: {
  sug: ReturnType<typeof useQuery<Awaited<ReturnType<typeof endpoints.listSuggestions>>>>;
  props: ReturnType<typeof useQuery<Awaited<ReturnType<typeof endpoints.listProposals>>>>;
  changes: ReturnType<typeof useQuery<Awaited<ReturnType<typeof endpoints.listChanges>>>>;
  releases: ReturnType<typeof useQuery<Awaited<ReturnType<typeof endpoints.listReleases>>>>;
}) {
  const sugCount = props.sug.data?.total ?? 0;
  const propCount = props.props.data?.proposals.length ?? 0;
  const inboxTotal = sugCount + propCount;
  const inboxLoading = props.sug.isPending || props.props.isPending;

  const changeList = props.changes.data?.changes ?? [];
  const byKind = (k: string) => changeList.filter((c) => c.kind === k).length;
  const draftsLoading = props.changes.isPending;

  const current = props.releases.data?.releases.find((r) => r.is_current) ?? props.releases.data?.releases[0];
  const relLoading = props.releases.isPending;

  return (
    <nav aria-label="Curation loop" className="grid grid-cols-1 divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface sm:grid-cols-3 sm:divide-x sm:divide-y-0">
      <Link to="/inbox" className="group flex min-w-0 flex-col justify-between px-4 py-3.5 transition-colors hover:bg-sunken/60 sm:px-5">
        <div className="flex items-center justify-between gap-2 text-xs font-medium text-muted">
          <span className="inline-flex items-center gap-1.5">
            {!inboxLoading && inboxTotal > 0 && <span className="h-1.5 w-1.5 rounded-full bg-warn" aria-hidden />}
            Inbox
          </span>
          <Icon d={ICONS.chevron} size={13} className="text-muted/60 transition-transform group-hover:translate-x-0.5 group-hover:text-ink" />
        </div>
        <div className="mt-1.5 text-lg font-semibold tabular-nums tracking-tight text-ink">
          {inboxLoading ? <Skel w="w-20" /> : inboxTotal > 0 ? `${inboxTotal} waiting` : "All clear"}
        </div>
        <div className="mt-0.5 text-xs text-muted">
          {inboxLoading ? <Skel w="w-28" h="h-3.5" /> : `${sugCount} suggestion${sugCount === 1 ? "" : "s"} · ${propCount} proposal${propCount === 1 ? "" : "s"}`}
        </div>
      </Link>

      <Link to="/releases" className="group flex min-w-0 flex-col justify-between px-4 py-3.5 transition-colors hover:bg-sunken/60 sm:px-5">
        <div className="flex items-center justify-between gap-2 text-xs font-medium text-muted">
          <span className="inline-flex items-center gap-1.5">
            {!draftsLoading && changeList.length > 0 && <span className="h-1.5 w-1.5 rounded-full bg-warn" aria-hidden />}
            Unpublished drafts
          </span>
          <Icon d={ICONS.chevron} size={13} className="text-muted/60 transition-transform group-hover:translate-x-0.5 group-hover:text-ink" />
        </div>
        <div className="mt-1.5 text-lg font-semibold tabular-nums tracking-tight text-ink">
          {draftsLoading ? <Skel w="w-20" /> : changeList.length > 0 ? `${changeList.length} draft${changeList.length === 1 ? "" : "s"}` : "None pending"}
        </div>
        <div className="mt-0.5 text-xs text-muted">
          {draftsLoading ? (
            <Skel w="w-28" h="h-3.5" />
          ) : changeList.length > 0 ? (
            `${byKind("create")} new · ${byKind("update")} updated${byKind("deprecate") ? ` · ${byKind("deprecate")} deprecated` : ""}`
          ) : (
            "Ready when you accept or edit items"
          )}
        </div>
      </Link>

      <Link to="/releases?tab=history" className="group flex min-w-0 flex-col justify-between px-4 py-3.5 transition-colors hover:bg-sunken/60 sm:px-5">
        <div className="flex items-center justify-between gap-2 text-xs font-medium text-muted">
          <span className="inline-flex items-center gap-1.5">
            {!relLoading && current && <span className="h-1.5 w-1.5 rounded-full bg-good" aria-hidden />}
            Live release
          </span>
          <Icon d={ICONS.chevron} size={13} className="text-muted/60 transition-transform group-hover:translate-x-0.5 group-hover:text-ink" />
        </div>
        <div className="mt-1.5 font-mono text-lg font-semibold tabular-nums tracking-tight text-ink">
          {relLoading ? <Skel w="w-14" /> : current ? `v${current.seq}` : "None yet"}
        </div>
        <div className="mt-0.5 text-xs text-muted">
          {relLoading ? (
            <Skel w="w-28" h="h-3.5" />
          ) : current ? (
            `Published ${timeAgo(current.created_at)} · ${current.item_count} items`
          ) : (
            "Publish a preview to serve agents"
          )}
        </div>
      </Link>
    </nav>
  );
}

/**
 * What a new workspace still needs: a warehouse, context, a release, an agent. Lists only what
 * is missing and goes away when nothing is; the first row has the action.
 */
function GetStarted() {
  const me = useQuery({ queryKey: ["me"], queryFn: endpoints.me, retry: false });
  const conns = useQuery({ queryKey: ["connections"], queryFn: endpoints.listConnections });
  const sources = useQuery({ queryKey: ["sources"], queryFn: endpoints.listSources });
  const items = useQuery({ queryKey: ["items", "any"], queryFn: () => endpoints.listItems({ limit: 1 }) });
  const releases = useQuery({ queryKey: ["releases", "published"], queryFn: () => endpoints.listReleases("published") });
  const sessions = useQuery({ queryKey: ["sessions", "any"], queryFn: () => endpoints.listSessions({ limit: 1 }) });
  if (!conns.data || !sources.data || !items.data || !releases.data || !sessions.data) return null;
  const admin = me.data?.role === "admin";
  const steps: { title: string; detail: string; done: boolean; to?: string; action: string; adminOnly?: boolean }[] = [
    {
      title: "Connect a warehouse",
      detail: "Agents query it read-only; its tables fill the Catalog.",
      done: conns.data.length > 0,
      to: "/connections?sheet=new",
      action: "Add connection",
      adminOnly: true,
    },
    {
      title: "Add context",
      detail: "A dbt, Cube or SQLMesh source, or items written in the Library.",
      done: sources.data.length > 0 || items.data.total > 0,
      to: "/sources?sheet=new",
      action: "Add source",
      adminOnly: true,
    },
    {
      title: "Publish a release",
      detail: "Agents are served published context only.",
      done: releases.data.total > 0,
      to: "/releases",
      action: "Review changes",
    },
    {
      title: "Connect an agent",
      detail: "Claude or another MCP client. Sessions appear once it asks a question.",
      done: sessions.data.total > 0,
      to: "/dashboard?sheet=connect",
      action: "Connect",
    },
  ];
  const todo = steps.filter((s) => !s.done);
  if (todo.length === 0) return null;
  return (
    <section aria-labelledby="dash-start" className="rounded-xl border border-line bg-surface">
      <div className="flex items-center justify-between border-b border-line px-4 py-3 sm:px-5">
        <h2 id="dash-start" className="text-sm font-semibold text-ink">
          Finish workspace setup
        </h2>
        <span className="font-mono text-xs tabular-nums text-muted">{todo.length} remaining</span>
      </div>
      <ul className="divide-y divide-line">
        {todo.map((s, i) => (
          <li key={s.title} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 sm:px-5">
            <div className="min-w-0 flex-1 basis-48">
              <div className="text-sm font-medium text-ink">{s.title}</div>
              <p className="mt-0.5 text-xs text-muted">{s.detail}</p>
            </div>
            {i === 0 &&
              (s.adminOnly && !admin ? (
                <span className="text-xs text-muted">An admin can do this.</span>
              ) : (
                <Link to={s.to!} className="btn btn-sm">
                  {s.action}
                </Link>
              ))}
          </li>
        ))}
      </ul>
    </section>
  );
}

function NeedsReview(props: {
  sug: ReturnType<typeof useQuery<Awaited<ReturnType<typeof endpoints.listSuggestions>>>>;
  props: ReturnType<typeof useQuery<Awaited<ReturnType<typeof endpoints.listProposals>>>>;
}) {
  const rows = useMemo(() => {
    const sugRows = (props.sug.data?.suggestions ?? []).map((s) => ({
      id: `s:${s.id}`,
      to: `/inbox?item=${encodeURIComponent(`s:${s.id}`)}`,
      kind: SOURCE_LABEL[s.source] ?? s.source,
      tone: "warn" as const,
      at: s.updated_at,
      title: s.title,
      detail: s.summary.split("\n")[0],
      meta: `${s.evidence_count} signal${s.evidence_count === 1 ? "" : "s"} · ${s.pending_changes} change${s.pending_changes === 1 ? "" : "s"}`,
    }));
    const propRows = (props.props.data?.proposals ?? []).map((p) => ({
      id: `p:${p.key}`,
      to: `/inbox?item=${encodeURIComponent(`p:${p.key}`)}`,
      kind: "Agent proposal",
      tone: "info" as const,
      at: p.created_at,
      title: p.key,
      detail: p.rationale ?? p.session_question ?? "",
      meta: p.proposed_by_label ? `from ${p.proposed_by_label}` : p.op === "update_item" ? "Update" : "New item",
    }));
    return [...sugRows, ...propRows].sort((a, b) => b.at.localeCompare(a.at)).slice(0, 5);
  }, [props.sug.data, props.props.data]);

  const totalCount = (props.sug.data?.total ?? 0) + (props.props.data?.proposals.length ?? 0);
  const loading = props.sug.isPending || props.props.isPending;

  return (
    <section aria-labelledby="dash-review" className="min-w-0">
      <div className="mb-3 flex items-baseline justify-between gap-2">
        <div className="flex items-baseline gap-2">
          <h2 id="dash-review" className="text-base font-semibold text-ink">
            Needs review
          </h2>
          {!loading && totalCount > 0 && <span className="font-mono text-xs tabular-nums text-muted">{totalCount}</span>}
        </div>
        <Link to="/inbox" className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">
          Open Inbox
          <Icon d={ICONS.chevron} size={12} />
        </Link>
      </div>

      {(props.sug.isError || props.props.isError) && (
        <div className="mb-3">
          <ErrorBox error={props.sug.error ?? props.props.error} />
        </div>
      )}

      <div className="border-t border-line">
        {loading && (
          <ul className="divide-y divide-line" aria-busy="true" aria-label="Loading review items">
            {[0, 1, 2].map((i) => (
              <li key={i} className="space-y-2 py-3.5">
                <Skel w="w-24" h="h-3.5" />
                <Skel w="w-72 max-w-full" />
              </li>
            ))}
          </ul>
        )}
        {!loading && rows.length === 0 && !props.sug.isError && !props.props.isError && (
          <p className="py-6 text-sm text-muted">Nothing waiting in the Inbox. New items appear after curation runs or an agent proposes an edit.</p>
        )}
        {!loading && rows.length > 0 && (
          <ul className="divide-y divide-line" aria-label="Latest items to review">
            {rows.map((r) => (
              <li key={r.id}>
                <Link to={r.to} className="group block py-3 transition-colors">
                  <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
                    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-muted">
                      <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${r.tone === "warn" ? "bg-warn" : "bg-info"}`} aria-hidden />
                      {r.kind}
                    </span>
                    <span className="text-xs text-muted" title={fullTime(r.at)}>
                      {timeAgo(r.at)}
                    </span>
                  </div>
                  <div className="mt-0.5 truncate text-sm font-medium text-ink [overflow-wrap:anywhere] group-hover:text-accent">
                    {r.title}
                  </div>
                  {r.detail && <p className="mt-0.5 truncate text-xs text-muted">{r.detail}</p>}
                  {r.meta && <div className="mt-1 font-mono text-[11px] text-muted">{r.meta}</div>}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

function UnpublishedDrafts(props: {
  changes: ReturnType<typeof useQuery<Awaited<ReturnType<typeof endpoints.listChanges>>>>;
  currentReleaseSeq: number | null;
}) {
  const list = props.changes.data?.changes ?? [];
  const shown = list.slice(0, 5);
  const kindLabel = (k: string) => (k === "create" ? "new" : k === "deprecate" ? "deprecated" : "updated");

  return (
    <section aria-labelledby="dash-drafts" className="min-w-0">
      <div className="mb-3 flex items-baseline justify-between gap-2">
        <div className="flex items-baseline gap-2">
          <h2 id="dash-drafts" className="text-base font-semibold text-ink">
            Unpublished drafts
          </h2>
          {!props.changes.isPending && list.length > 0 && (
            <span className="font-mono text-xs tabular-nums text-muted">{list.length}</span>
          )}
        </div>
        <Link to="/releases" className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">
          Releases
          <Icon d={ICONS.chevron} size={12} />
        </Link>
      </div>

      {props.changes.isError && (
        <div className="mb-3">
          <ErrorBox error={props.changes.error} />
        </div>
      )}

      <div className="border-t border-line">
        {props.changes.isPending && (
          <ul className="divide-y divide-line" aria-busy="true">
            {[0, 1].map((i) => (
              <li key={i} className="space-y-1.5 py-3">
                <Skel w="w-40" />
                <Skel w="w-24" h="h-3.5" />
              </li>
            ))}
          </ul>
        )}
        {!props.changes.isPending && list.length === 0 && !props.changes.isError && (
          <p className="py-6 text-sm text-muted">
            Working tree is clean. {props.currentReleaseSeq != null ? `Agents are reading v${props.currentReleaseSeq}.` : "No published release yet."}
          </p>
        )}
        {!props.changes.isPending && shown.length > 0 && (
          <>
            <ul className="divide-y divide-line" aria-label="Unpublished drafts">
              {shown.map((c) => (
                <li key={c.key}>
                  <Link to="/releases" className="group flex items-center justify-between gap-3 py-2.5 transition-colors">
                    <div className="min-w-0 flex-1 text-sm">
                      <div className="truncate font-medium text-ink group-hover:text-accent">
                        <ItemKey itemKey={c.key} fit />
                      </div>
                      <div className="mt-0.5 text-xs text-muted">{kindLabel(c.kind)}</div>
                    </div>
                    <div className="inline-flex shrink-0 items-center gap-1.5 font-mono text-xs tabular-nums">
                      {c.diff.additions > 0 && <span className="text-good">+{c.diff.additions}</span>}
                      {c.diff.deletions > 0 && <span className="text-bad">-{c.diff.deletions}</span>}
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
            {list.length > shown.length && (
              <p className="pt-2 text-xs text-muted">
                +{list.length - shown.length} more in{" "}
                <Link to="/releases" className="text-accent hover:underline">
                  Releases
                </Link>
              </p>
            )}
          </>
        )}
      </div>
    </section>
  );
}

function AgentActivity() {
  const [days, setDays] = useState<(typeof PERIODS)[number]>(30);
  const q = useQuery({ queryKey: ["analytics", days], queryFn: () => endpoints.analytics(days), placeholderData: (p) => p });
  const h = (pick: (d: Analytics["headline"]) => ReactNode) => val(q, (d) => pick(d.headline));
  const hDelta = (pick: (d: Analytics["headline"]) => string | undefined) => {
    if (q.isPending || q.isError || !q.data) return null;
    return pick(q.data.headline) ?? null;
  };

  const dailyTotals = useMemo(() => {
    const perDay = q.data?.adoption.per_day ?? [];
    if (perDay.length === 0) return [];
    const byDay = new Map<string, number>();
    for (const row of perDay) {
      byDay.set(row.day, (byDay.get(row.day) ?? 0) + row.questions);
    }
    return [...byDay.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([day, count]) => ({ day, count }));
  }, [q.data]);

  const maxDay = dailyTotals.reduce((m, d) => Math.max(m, d.count), 1);

  return (
    <section aria-labelledby="dash-activity">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h2 id="dash-activity" className="text-base font-semibold text-ink">
            Agent activity
          </h2>
          <div className="flex items-center gap-3 text-xs text-muted">
            <Link to="/sessions" className="hover:text-ink hover:underline">
              Sessions
            </Link>
            <Link to="/observability" className="hover:text-ink hover:underline">
              Observability
            </Link>
          </div>
        </div>
        <Segmented
          label="Time range"
          options={PERIODS.map((p) => ({ id: p, label: `${p}d` }))}
          value={days}
          onChange={setDays}
        />
      </div>

      {q.isError ? (
        <ErrorBox error={q.error} />
      ) : (
        <div className="grid grid-cols-2 border-y border-line lg:grid-cols-4">
          <MetricCell
            label="Questions"
            title="Questions agents worked on in the period."
            value={h((d) => fmt(d.questions.value ?? 0))}
            delta={hDelta((d) => change(d.questions, "count", days))}
            to="/observability?tab=adoption"
          />
          <MetricCell
            label="Thumbs up"
            title="Share of thumbs that were up, from people and agents."
            value={h((d) => obsPct(d.thumbs_up_rate.value))}
            delta={hDelta((d) => change(d.thumbs_up_rate, "rate", days))}
            to="/observability?tab=quality"
          />
          <MetricCell
            label="Governed"
            title="Data answers that used a governed metric rather than only raw SQL."
            value={h((d) => obsPct(d.governed_rate.value))}
            delta={hDelta((d) => change(d.governed_rate, "rate", days))}
            to="/observability?tab=grounding"
          />
          <MetricCell
            label="Adherence"
            title="Questions where the agent followed every workflow rule that applied."
            value={h((d) => obsPct(d.adherence_rate.value))}
            delta={hDelta((d) => change(d.adherence_rate, "rate", days))}
            to="/observability?tab=adherence"
          />
        </div>
      )}

      {dailyTotals.length > 1 && (
        <div className="mt-4">
          <div className="flex h-10 items-end gap-1" role="img" aria-label={`Daily question volume over the last ${dailyTotals.length} recorded days`}>
            {dailyTotals.map((d) => {
              const heightPct = d.count === 0 ? 6 : Math.max(12, Math.round((d.count / maxDay) * 100));
              return (
                <div
                  key={d.day}
                  className="group relative flex h-full flex-1 items-end"
                  title={`${d.day}: ${d.count} question${d.count === 1 ? "" : "s"}`}
                >
                  <div
                    className="w-full rounded-t-[2px] bg-accent/35 transition-colors group-hover:bg-accent"
                    style={{ height: `${heightPct}%` }}
                  />
                </div>
              );
            })}
          </div>
          <div className="mt-1.5 flex items-center justify-between font-mono text-[11px] text-muted">
            <span>{dailyTotals[0]?.day}</span>
            <span>Daily questions</span>
            <span>{dailyTotals[dailyTotals.length - 1]?.day}</span>
          </div>
        </div>
      )}
    </section>
  );
}

function MetricCell(props: { label: string; title: string; value: ReactNode; delta: string | null; to: string }) {
  return (
    <Link
      to={props.to}
      title={props.title}
      className="group block min-w-0 border-line py-3.5 transition-colors hover:bg-sunken/40 odd:pr-4 even:border-l even:pl-4 [&:nth-child(n+3)]:border-t lg:border-l lg:px-4 lg:first:border-l-0 lg:first:pl-0 lg:last:pr-0 lg:[&:nth-child(n+3)]:border-t-0"
    >
      <div className="text-xs font-medium text-muted group-hover:text-ink">{props.label}</div>
      <div className="mt-1 text-xl font-semibold tabular-nums tracking-tight text-ink">{props.value}</div>
      {props.delta && <div className="mt-0.5 truncate text-xs text-muted">{props.delta}</div>}
    </Link>
  );
}

function useItemCount(state: string) {
  return useQuery({ queryKey: ["items", { state, limit: 1 }], queryFn: () => endpoints.listItems({ state, limit: 1 }) });
}

function ContextHealth({
  releases,
}: {
  releases: ReturnType<typeof useQuery<Awaited<ReturnType<typeof endpoints.listReleases>>>>;
}) {
  const pub = useItemCount("published");
  const assets = useQuery({ queryKey: ["assets", "", ""], queryFn: () => endpoints.listAssets({ connection: "", q: "" }) });
  const runs = useQuery({ queryKey: ["eval-runs"], queryFn: () => endpoints.listEvalRuns({}) });

  const cov = assets.data ? coverage(assets.data.assets) : null;
  const run = runs.data ? latestFinished(runs.data) : undefined;
  const runDen = run ? run.cases_pass + run.cases_fail + run.cases_error : 0;
  const runRate = run && runDen ? run.cases_pass / runDen : null;
  const current = releases.data?.releases.find((r) => r.is_current) ?? releases.data?.releases[0];
  const firstError = [pub, assets, runs].find((x) => x.isError)?.error;

  return (
    <section aria-label="Context health" className="mt-6 border-t border-line pt-4">
      {firstError != null && (
        <div className="mb-3">
          <ErrorBox error={firstError} />
        </div>
      )}
      <div className="flex flex-wrap items-center gap-x-7 gap-y-2.5 text-sm">
        <Link to="/catalog" className="inline-flex items-baseline gap-2 text-muted hover:text-ink">
          <span>Doc coverage</span>
          <span className="font-mono font-semibold tabular-nums text-ink">
            {assets.isPending ? <Skel w="w-10" h="h-4" /> : cov ? pct(cov.documented, cov.tables) : DASH}
          </span>
          {cov && (
            <span className="font-mono text-xs text-muted">
              ({cov.documented}/{cov.tables})
            </span>
          )}
        </Link>

        <Link to="/library" className="inline-flex items-baseline gap-2 text-muted hover:text-ink">
          <span>Published items</span>
          <span className="font-mono font-semibold tabular-nums text-ink">
            {pub.isPending ? <Skel w="w-8" h="h-4" /> : fmt(pub.data?.total)}
          </span>
          {current && <span className="font-mono text-xs text-muted">in v{current.seq}</span>}
        </Link>

        <Link to="/evals" className="inline-flex items-center gap-2 text-muted hover:text-ink">
          <span>Last eval</span>
          {runs.isPending ? (
            <Skel w="w-10" h="h-4" />
          ) : runRate == null ? (
            <span className="font-mono font-semibold text-ink">{DASH}</span>
          ) : (
            <span className="inline-flex items-center gap-1.5">
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  runRate >= 0.9 ? "bg-good" : runRate >= 0.7 ? "bg-warn" : "bg-bad"
                }`}
                aria-hidden
              />
              <span className="font-mono font-semibold tabular-nums text-ink">{Math.round(runRate * 100)}%</span>
              {run && (
                <span className="text-xs text-muted">
                  {run.suite_key.split("/").pop()} · {timeAgo(run.finished_at)}
                </span>
              )}
            </span>
          )}
        </Link>
      </div>
    </section>
  );
}
