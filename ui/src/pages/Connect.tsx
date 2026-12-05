import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { endpoints } from "@/api/endpoints";
import type { NewToken } from "@/api/types";
import { ConnectSteps } from "@/components/ConnectAgent";
import { CopyField } from "@/components/CopyField";
import { docsUrl } from "@/components/nav";
import { ErrorBox, Icon, ICONS, Notice, PageHeader, PanelSection } from "@/components/ui";
import { useRole } from "@/lib/role";

function agentSystemPrompt(workspaceName: string, workspaceSlug: string): string {
  return [
    `You have access to the "${workspaceName}" (${workspaceSlug}) Satchel MCP server, which holds our team's governed data definitions, metrics, golden queries, and table documentation.`,
    "",
    "When answering any data or analytics question:",
    "1. Call start_analysis first with the user's question verbatim, then follow the workspace's agent instructions and rules it returns.",
    "2. Check Satchel before writing SQL: use search_context, get_context_pack, list_metrics, or describe_table to get the approved definitions and caveats.",
    "3. Prefer governed query_metrics or published run_golden_query over raw run_sql whenever a metric or golden query fits.",
    "4. If a definition, metric, or rule is missing or ambiguous, call flag_context_gap so curators can fill it in.",
    "5. Finish every question with report_answer, citing the metrics, tables, and any caveats.",
  ].join("\n");
}

function starterTestPrompt(workspaceName: string): string {
  return `Using Satchel, check what governed metrics and endorsed tables are available in ${workspaceName}, and tell me what data you can help me answer questions about.`;
}

function QuickTokenCard({ workspaceSlug, defaultName }: { workspaceSlug: string; defaultName: string }) {
  const [name, setName] = useState(defaultName);
  const [days, setDays] = useState(30);
  const [created, setCreated] = useState<NewToken | null>(null);
  const policy = useQuery({
    queryKey: ["tokens-policy"],
    queryFn: () => endpoints.listTokens(false),
    retry: false,
  });
  const maxDays = policy.data?.policy.max_days ?? 90;

  const mint = useMutation({
    mutationFn: () => endpoints.createToken({ name: name.trim() || defaultName, expires_in_days: days }),
    onSuccess: (tok) => setCreated(tok),
  });

  if (created) {
    return (
      <div className="space-y-3 rounded-lg border border-good/30 bg-good/5 p-4">
        <div className="flex items-center justify-between gap-2">
          <p className="text-sm font-medium text-ink">Personal access token created</p>
          <span className="badge badge-good">Shown once</span>
        </div>
        <p className="text-xs text-muted">
          Copy this token now — Satchel only stores a hash and cannot show it again.
        </p>
        <CopyField label={`Token (${name.trim() || defaultName})`} value={created.token} />
        <button type="button" className="btn btn-sm" onClick={() => setCreated(null)}>
          Create another token
        </button>
      </div>
    );
  }

  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        mint.mutate();
      }}
    >
      <p className="text-sm text-muted">
        Clients that do not support OAuth sign-in (such as Cursor or local CLI scripts) authenticate with a personal access token scoped to your account in{" "}
        <code className="text-ink">{workspaceSlug}</code>.
      </p>
      {mint.isError && <ErrorBox error={mint.error} />}
      <div className="flex flex-wrap items-end gap-3">
        <label className="min-w-[180px] flex-1">
          <span className="label">Token name</span>
          <input
            className="input w-full"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. cursor-laptop"
            required
          />
        </label>
        <label className="w-32">
          <span className="label">Expires (days)</span>
          <input
            type="number"
            min={1}
            max={maxDays}
            className="input w-full tabular-nums"
            value={days}
            onChange={(e) => setDays(Math.max(1, Math.min(maxDays, Number(e.target.value) || 1)))}
          />
        </label>
        <button type="submit" className="btn btn-primary" disabled={mint.isPending}>
          {mint.isPending ? "Creating..." : "Create token"}
        </button>
      </div>
    </form>
  );
}

export function Connect() {
  const info = useQuery({ queryKey: ["connect"], queryFn: endpoints.connect, staleTime: Infinity });
  const { me, can } = useRole();

  if (info.isError) return <ErrorBox error={info.error} />;
  if (!info.data || !me.data) return <p className="text-sm text-muted">Loading...</p>;

  const c = info.data;
  const wsName = me.data.workspace_name;
  const wsSlug = me.data.workspace_slug;
  const shareUrl = `${window.location.origin}/connect`;

  return (
    <div className="space-y-8">
      <PageHeader
        title="Connect an agent"
        sub={`Connect Claude, Claude Code, Cursor, Codex, or any MCP client to ${wsName}.`}
        actions={
          <a className="btn" href={docsUrl("integrations/claude")} target="_blank" rel="noreferrer">
            MCP setup guide
            <Icon d={ICONS.external} size={13} strokeWidth={2} />
          </a>
        }
      />

      {/* 1. Server address & auth summary */}
      <section className="card space-y-4 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-ink">MCP server address</h2>
            <p className="mt-0.5 text-xs text-muted">
              Satchel speaks MCP over Streamable HTTP. Agents act as your signed-in account with your workspace permissions.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <span className={`badge ${c.oauth ? "badge-good" : "badge-neutral"}`}>
              {c.oauth ? (c.provider ? `SSO: ${c.provider}` : "OAuth 2.1") : "Token auth"}
            </span>
            <span className={`badge ${c.public ? "badge-good" : "badge-warn"}`}>
              {c.public ? "Public HTTPS" : "Local / private URL"}
            </span>
          </div>
        </div>
        <CopyField label="MCP URL" value={c.mcp_url} />
        {can("curator") && (
          <div className="border-t border-line pt-3">
            <CopyField label="Team onboarding link (share with teammates)" value={shareUrl} />
          </div>
        )}
      </section>

      {/* 2. Client-specific setup instructions */}
      <section className="card p-5">
        <PanelSection title="Client setup">
          <ConnectSteps />
        </PanelSection>
      </section>

      {/* 3. Prompts for AI agents */}
      <section className="card space-y-5 p-5">
        <PanelSection title="Prompt for your AI agent">
          <div className="space-y-4">
            <p className="text-sm text-muted">
              Paste this into your agent's custom instructions (Claude Project instructions,{" "}
              <code className="text-ink">CLAUDE.md</code>, Cursor Rules, or ChatGPT instructions) so it always checks{" "}
              <span className="text-ink">{wsName}</span> before writing SQL.
            </p>
            <CopyField label="Agent instructions prompt" value={agentSystemPrompt(wsName, wsSlug)} />
            <div className="border-t border-line pt-4">
              <p className="mb-2 text-sm text-muted">
                Once connected, paste this starter prompt into a new chat to verify your agent can reach Satchel:
              </p>
              <CopyField label="First test prompt" value={starterTestPrompt(wsName)} />
            </div>
          </div>
        </PanelSection>
      </section>

      {/* 4. Self-service personal access token (for Cursor / CLI / non-OAuth clients) */}
      <section className="card p-5">
        <PanelSection title="Personal access token">
          {me.data.auth === "session" ? (
            <QuickTokenCard workspaceSlug={wsSlug} defaultName="mcp-agent" />
          ) : (
            <Notice tone="info">
              Creating personal access tokens in the UI requires an interactive browser sign-in session. In local dev mode, create a token with{" "}
              <code>satchel token create --workspace {wsSlug} --name agent</code>.
            </Notice>
          )}
        </PanelSection>
      </section>
    </div>
  );
}
