import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { endpoints } from "@/api/endpoints";
import type { AssetNode } from "@/api/types";
import { ConnectSheet, ConnectSteps } from "@/components/ConnectAgent";
import { ErrorBox, Icon, ICONS, PageHeader, StatusDot, type Tone } from "@/components/ui";
import { fullTime, timeAgo } from "@/lib/format";
import { useRole } from "@/lib/role";

const DASH = "–";
const statusTone = (status: string): Tone => (status === "answered" ? "good" : status === "error" ? "bad" : "muted");

/**
 * Home for explorers and analysts. They ask questions in their agent, not here, so the page
 * says how to connect one, shows their recent questions, and what the agent knows about.
 */
export function Home() {
  const { me, can } = useRole();
  const userId = me.data?.user_id ?? undefined;
  const mine = useQuery({
    queryKey: ["turns", "home", userId],
    queryFn: () => endpoints.listTurns({ user_id: userId, limit: 5 }),
    enabled: me.data !== undefined,
  });
  // A member without a display name has their email as the name: greet only a real name.
  const name = me.data?.name;
  const first = name && !name.includes("@") ? name.split(/\s+/)[0] : undefined;
  const asked = (mine.data?.total ?? 0) > 0;
  const connect = <ConnectAgent compact={asked} />;
  return (
    <>
      <PageHeader
        title={first ? `Hi ${first}` : "Home"}
        sub={`Ask data questions in Claude or another agent. Satchel gives it ${me.data?.workspace_name ?? "this workspace"}'s definitions, so answers use the numbers your team agreed on.`}
      />
      <div className="space-y-8">
        {!asked && mine.isSuccess && connect}

        <section aria-labelledby="home-questions">
          <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
            <div className="flex items-baseline gap-2">
              <h2 id="home-questions" className="text-base font-semibold text-ink">
                Your recent questions
              </h2>
              {mine.data?.total != null && (
                <span className="font-mono text-xs tabular-nums text-muted">{mine.data.total}</span>
              )}
            </div>
            <div className="flex items-center gap-4 text-xs font-medium">
              <Link to={can("analyst") ? "/sessions?who=me" : "/sessions"} className="inline-flex items-center gap-1 text-accent hover:underline">
                All your questions
                <Icon d={ICONS.chevron} size={12} />
              </Link>
              {can("analyst") && (
                <Link to="/sessions" className="inline-flex items-center gap-1 text-muted hover:text-ink hover:underline">
                  What others asked
                  <Icon d={ICONS.chevron} size={12} />
                </Link>
              )}
            </div>
          </div>

          <div className="border-t border-line">
            {mine.isError && (
              <div className="py-4">
                <ErrorBox error={mine.error} />
              </div>
            )}
            {mine.isPending && <p className="py-6 text-sm text-muted">Loading...</p>}
            {mine.data && mine.data.turns.length === 0 && (
              <p className="py-6 text-sm text-muted">Nothing yet. Questions you ask your agent appear here with their answers.</p>
            )}
            {mine.data && mine.data.turns.length > 0 && (
              <ul className="divide-y divide-line">
                {mine.data.turns.map((t) => (
                  <li key={t.id}>
                    <Link
                      to={t.turn_count > 1 ? `/sessions/${t.session_id}?turn=${t.seq}` : `/sessions/${t.session_id}`}
                      className="group flex items-start justify-between gap-3 py-3 transition-colors"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="line-clamp-2 text-sm font-medium text-ink [overflow-wrap:anywhere] group-hover:text-accent">
                          {t.question ?? "(no question recorded)"}
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-x-3 text-xs text-muted">
                          <StatusDot tone={statusTone(t.status)}>{t.status}</StatusDot>
                          <span title={fullTime(t.started_at)}>{timeAgo(t.started_at)}</span>
                          {t.client && <span>{t.client}</span>}
                        </div>
                      </div>
                      <Icon d={ICONS.chevron} size={13} className="mt-1 text-muted/60 group-hover:text-ink" />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>

        <WhatItKnows />
        {asked && connect}
      </div>
      <ConnectSheet />
    </>
  );
}

/** How to add Satchel to an agent, from this server's own settings. */
function ConnectAgent({ compact }: { compact: boolean }) {
  return (
    <section aria-labelledby="home-connect">
      <div className="mb-3">
        <h2 id="home-connect" className="text-base font-semibold text-ink">
          {compact ? "Connect another agent" : "Connect your agent"}
        </h2>
        <p className="mt-0.5 text-sm text-muted">Add Satchel to your agent once, then ask data questions in any chat.</p>
      </div>
      <div className="card px-4 py-4 sm:px-5">
        <ConnectSteps />
      </div>
    </section>
  );
}

function count(nodes: AssetNode[]) {
  let tables = 0;
  let documented = 0;
  const walk = (n: AssetNode) => {
    if ((n.kind === "table" || n.kind === "view") && !n.dropped && !n.excluded_from_ai) {
      tables++;
      if (n.has_doc) documented++;
    }
    n.children.forEach(walk);
  };
  nodes.forEach(walk);
  return { tables, documented };
}

/** Published context by kind: what the agent can draw on when it answers. */
function WhatItKnows() {
  const items = (type: string) => ({
    queryKey: ["items", { type, state: "published", limit: 1 }],
    queryFn: () => endpoints.listItems({ type, state: "published", limit: 1 }),
  });
  const glossary = useQuery(items("glossary_term"));
  const golden = useQuery(items("golden_query"));
  const guides = useQuery(items("guide"));
  const assets = useQuery({ queryKey: ["assets", "", ""], queryFn: () => endpoints.listAssets({ connection: "", q: "" }) });
  const n = (q: { data?: { total: number } }) => (q.data ? q.data.total.toLocaleString() : DASH);
  const cov = assets.data ? count(assets.data.assets) : null;
  return (
    <section aria-labelledby="home-knows" className="border-t border-line pt-7">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="home-knows" className="text-base font-semibold text-ink">
          What your agent knows here
        </h2>
        <div className="flex items-center gap-4 text-xs font-medium">
          <Link to="/library" className="inline-flex items-center gap-1 text-accent hover:underline">
            Library
            <Icon d={ICONS.chevron} size={12} />
          </Link>
          <Link to="/catalog" className="inline-flex items-center gap-1 text-muted hover:text-ink hover:underline">
            Catalog
            <Icon d={ICONS.chevron} size={12} />
          </Link>
        </div>
      </div>
      <div className="grid grid-cols-2 border-y border-line lg:grid-cols-4">
        <Link
          to="/library?type=glossary_term"
          title="Business terms with an agreed definition. Agents use them instead of guessing what a word means."
          className="group block min-w-0 border-line py-3.5 transition-colors hover:bg-sunken/40 odd:pr-4 even:border-l even:pl-4 [&:nth-child(n+3)]:border-t lg:border-l lg:px-4 lg:first:border-l-0 lg:first:pl-0 lg:last:pr-0 lg:[&:nth-child(n+3)]:border-t-0"
        >
          <div className="text-xs font-medium text-muted group-hover:text-ink">Glossary terms</div>
          <div className="mt-1 text-xl font-semibold tabular-nums tracking-tight text-ink">{n(glossary)}</div>
        </Link>
        <Link
          to="/library?type=golden_query"
          title="Questions with a vetted SQL answer. Agents reuse them for the same or similar questions."
          className="group block min-w-0 border-line py-3.5 transition-colors hover:bg-sunken/40 odd:pr-4 even:border-l even:pl-4 [&:nth-child(n+3)]:border-t lg:border-l lg:px-4 lg:first:border-l-0 lg:first:pl-0 lg:last:pr-0 lg:[&:nth-child(n+3)]:border-t-0"
        >
          <div className="text-xs font-medium text-muted group-hover:text-ink">Golden queries</div>
          <div className="mt-1 text-xl font-semibold tabular-nums tracking-tight text-ink">{n(golden)}</div>
        </Link>
        <Link
          to="/library?type=guide"
          title="Notes on how to analyse this data: which tables to use, known pitfalls."
          className="group block min-w-0 border-line py-3.5 transition-colors hover:bg-sunken/40 odd:pr-4 even:border-l even:pl-4 [&:nth-child(n+3)]:border-t lg:border-l lg:px-4 lg:first:border-l-0 lg:first:pl-0 lg:last:pr-0 lg:[&:nth-child(n+3)]:border-t-0"
        >
          <div className="text-xs font-medium text-muted group-hover:text-ink">Guides</div>
          <div className="mt-1 text-xl font-semibold tabular-nums tracking-tight text-ink">{n(guides)}</div>
        </Link>
        <Link
          to="/catalog"
          title="Tables agents can query that have a description of their columns and caveats."
          className="group block min-w-0 border-line py-3.5 transition-colors hover:bg-sunken/40 odd:pr-4 even:border-l even:pl-4 [&:nth-child(n+3)]:border-t lg:border-l lg:px-4 lg:first:border-l-0 lg:first:pl-0 lg:last:pr-0 lg:[&:nth-child(n+3)]:border-t-0"
        >
          <div className="text-xs font-medium text-muted group-hover:text-ink">Documented tables</div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="text-xl font-semibold tabular-nums tracking-tight text-ink">{cov ? cov.documented.toLocaleString() : DASH}</span>
            {cov && <span className="text-xs text-muted">of {cov.tables}</span>}
          </div>
        </Link>
      </div>
    </section>
  );
}
