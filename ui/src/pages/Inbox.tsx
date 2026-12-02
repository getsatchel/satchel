import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { endpoints } from "@/api/endpoints";
import type { ProposalOut, SuggestionSummary } from "@/api/types";
import { MOD_KEY, useCommandPalette } from "@/components/CommandPalette";
import { DiffView } from "@/components/DiffView";
import { ItemEditor, metaToText, parseMeta, type EditorValue } from "@/components/ItemEditor";
import { pageIcon } from "@/components/nav";
import { useToast } from "@/components/Toast";
import {
  Dropdown,
  EmptyState,
  ErrorBox,
  GitBadge,
  Icon,
  ICONS,
  ItemKey,
  ItemLink,
  Kbd,
  Loading,
  Modal,
  Notice,
  Segmented,
  Sheet,
  TypeBadge,
  useWide,
} from "@/components/ui";
import { errMsg, fullTime, timeAgo } from "@/lib/format";
import { reviewState, SOURCE_LABEL, SuggestionDetailPane, type TriageHandlers } from "@/pages/Suggestions";

type Filter = "all" | "suggestions" | "proposals";
type Status = "open" | "completed" | "dismissed";
type Sort = "evidence" | "recent";

type InboxEntry =
  | { key: string; kind: "suggestion"; at: string; s: SuggestionSummary }
  | { key: string; kind: "proposal"; at: string; p: ProposalOut };

export function Inbox() {
  const [sp, setSp] = useSearchParams();
  const qc = useQueryClient();
  const toast = useToast();
  const openPalette = useCommandPalette();
  const wide = useWide();

  const statusParam = sp.get("status");
  const status: Status = statusParam === "completed" || statusParam === "dismissed" ? statusParam : "open";
  const filterParam = sp.get("filter");
  const filter: Filter =
    status !== "open"
      ? "suggestions"
      : filterParam === "suggestions" || filterParam === "proposals"
        ? filterParam
        : "all";
  const sortParam = sp.get("sort");
  const sort: Sort = sortParam === "recent" ? "recent" : "evidence";
  const selectedKey = sp.get("item");

  const setParam = useCallback(
    (patch: Record<string, string | null>, replace = true) => {
      setSp(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [k, v] of Object.entries(patch)) {
            if (v === null) next.delete(k);
            else next.set(k, v);
          }
          return next;
        },
        { replace },
      );
    },
    [setSp],
  );

  const me = useQuery({ queryKey: ["me"], queryFn: endpoints.me, staleTime: 60_000 });
  const sug = useQuery({
    queryKey: ["suggestions", status, sort],
    queryFn: () => endpoints.listAllSuggestions({ status, sort }),
  });
  const props = useQuery({ queryKey: ["proposals"], queryFn: endpoints.listProposals });
  const changes = useQuery({ queryKey: ["changes"], queryFn: endpoints.listChanges });

  const isAdmin = me.data?.role === "admin";
  const runCuration = useMutation({
    mutationFn: (useLlm: boolean) => endpoints.runCuration(useLlm),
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

  const sugList = useMemo(() => sug.data?.suggestions ?? [], [sug.data]);
  const propList = useMemo(() => (status === "open" ? (props.data?.proposals ?? []) : []), [status, props.data]);

  const entries = useMemo<InboxEntry[]>(() => {
    const out: InboxEntry[] = [];
    if (filter !== "proposals") {
      for (const s of sugList) out.push({ key: `s:${s.id}`, kind: "suggestion", at: s.updated_at, s });
    }
    if (status === "open" && filter !== "suggestions") {
      for (const p of propList) out.push({ key: `p:${p.key}`, kind: "proposal", at: p.created_at, p });
    }
    if (sort === "recent") {
      out.sort((a, b) => b.at.localeCompare(a.at));
    } else {
      const score = (e: InboxEntry) => (e.kind === "suggestion" ? e.s.evidence_count : 1.5);
      out.sort((a, b) => score(b) - score(a) || b.at.localeCompare(a.at));
    }
    return out;
  }, [sugList, propList, filter, status, sort]);

  const activeEntry = useMemo(() => {
    if (selectedKey) {
      const found = entries.find((e) => e.key === selectedKey);
      if (found) return found;
    }
    return wide ? entries[0] : undefined;
  }, [entries, selectedKey, wide]);

  const selectKey = useCallback(
    (key: string | null) => setParam({ item: key }, true),
    [setParam],
  );

  const advanceFrom = useCallback(
    (resolvedKey: string) => {
      const idx = entries.findIndex((e) => e.key === resolvedKey);
      const next = entries[idx + 1] ?? entries[idx - 1];
      setParam({ item: next ? next.key : null }, true);
    },
    [entries, setParam],
  );

  const shortcutsRef = useRef<TriageHandlers>({});
  const registerShortcuts = useCallback((h: TriageHandlers) => {
    shortcutsRef.current = h;
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // A focused widget (a dropdown menu, the view-mode toggle) handled the key already.
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
      const t = e.target as HTMLElement | null;
      if (t?.closest('[role="menu"]')) return;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      if (document.querySelector('dialog[open], [role="dialog"]')) return;

      if (e.key === "j" || e.key === "ArrowDown") {
        if (entries.length === 0) return;
        e.preventDefault();
        const curIdx = activeEntry ? entries.findIndex((x) => x.key === activeEntry.key) : -1;
        const nextIdx = curIdx < entries.length - 1 ? curIdx + 1 : 0;
        const target = entries[nextIdx];
        if (target) selectKey(target.key);
      } else if (e.key === "k" || e.key === "ArrowUp") {
        if (entries.length === 0) return;
        e.preventDefault();
        const curIdx = activeEntry ? entries.findIndex((x) => x.key === activeEntry.key) : 0;
        const prevIdx = curIdx > 0 ? curIdx - 1 : entries.length - 1;
        const target = entries[prevIdx];
        if (target) selectKey(target.key);
      } else if (e.key === "a" && shortcutsRef.current.accept) {
        e.preventDefault();
        shortcutsRef.current.accept();
      } else if (e.key === "e" && shortcutsRef.current.edit) {
        e.preventDefault();
        shortcutsRef.current.edit();
      } else if (e.key === "d" && shortcutsRef.current.dismiss) {
        e.preventDefault();
        shortcutsRef.current.dismiss();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [entries, activeEntry, selectKey]);

  const nSug = sug.data?.total ?? 0;
  const nProp = propList.length;
  const nAllOpen = nSug + nProp;
  const changesCount = changes.data?.changes.length ?? 0;
  const isLoading = sug.isPending || (status === "open" && props.isPending);
  const error = sug.error ?? (status === "open" ? props.error : null);

  const statusLabel = status === "open" ? "Open" : status === "completed" ? "Completed" : "Dismissed";
  const sortLabel = sort === "evidence" ? "Evidence" : "Newest";

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line bg-bg px-4 py-2.5 sm:px-6">
        <div className="flex flex-wrap items-center gap-2">
          <div className="mr-1 flex items-baseline gap-2">
            <h1 className="text-lg font-semibold tracking-[-0.02em] text-ink">Inbox</h1>
            {!isLoading && (
              <span className="font-mono text-xs tabular-nums text-muted">
                {entries.length}
              </span>
            )}
          </div>

          {status === "open" && (
            <Segmented
              label="Filter queue"
              options={[
                { id: "all" as Filter, label: `All (${nAllOpen})` },
                { id: "suggestions" as Filter, label: `Suggestions (${nSug})` },
                { id: "proposals" as Filter, label: `Proposals (${nProp})` },
              ]}
              value={filter}
              onChange={(v) => setParam({ filter: v === "all" ? null : v, item: null })}
            />
          )}

          <Dropdown
            label="Status"
            align="left"
            menuClassName="btn px-2.5 text-xs"
            items={[
              {
                label: "Open",
                selected: status === "open",
                onSelect: () => setParam({ status: null, filter: null, item: null }),
              },
              {
                label: "Completed",
                selected: status === "completed",
                onSelect: () => setParam({ status: "completed", filter: null, item: null }),
              },
              {
                label: "Dismissed",
                selected: status === "dismissed",
                onSelect: () => setParam({ status: "dismissed", filter: null, item: null }),
              },
            ]}
            trigger={
              <>
                <span className="text-muted">Status:</span>
                <span>{statusLabel}</span>
                <Icon d={ICONS.down} size={13} className="text-muted" />
              </>
            }
          />

          <Dropdown
            label="Sort"
            align="left"
            menuClassName="btn px-2.5 text-xs"
            items={[
              {
                label: "Most evidence",
                selected: sort === "evidence",
                onSelect: () => setParam({ sort: null }),
              },
              {
                label: "Newest",
                selected: sort === "recent",
                onSelect: () => setParam({ sort: "recent" }),
              },
            ]}
            trigger={
              <>
                <span className="text-muted">Sort:</span>
                <span>{sortLabel}</span>
                <Icon d={ICONS.down} size={13} className="text-muted" />
              </>
            }
          />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {changesCount > 0 && (
            <Link to="/releases" className="btn gap-1.5 px-2.5 text-xs" title="Review accepted drafts and publish a release">
              <span className="h-1.5 w-1.5 rounded-full bg-warn" aria-hidden />
              <span className="tabular-nums">{changesCount}</span> draft{changesCount === 1 ? "" : "s"} ready
              <Icon d={ICONS.chevron} size={12} className="text-muted" />
            </Link>
          )}

          {isAdmin && (
            <Dropdown
              label="Curation"
              align="right"
              menuClassName="btn px-2.5 text-xs"
              items={[
                {
                  label: runCuration.isPending ? "Running curation..." : "Run curation now",
                  icon: ICONS.pulse,
                  onSelect: () => runCuration.mutate(true),
                  disabled: runCuration.isPending,
                },
                {
                  label: "Run without LLM",
                  onSelect: () => runCuration.mutate(false),
                  disabled: runCuration.isPending,
                },
              ]}
              trigger={
                <>
                  <span>Curation</span>
                  <Icon d={ICONS.down} size={13} className="text-muted" />
                </>
              }
            />
          )}

          <button
            type="button"
            className="btn btn-ghost hidden gap-1 px-2 font-mono text-xs text-muted sm:inline-flex"
            onClick={openPalette}
            aria-label="Open command palette"
          >
            <Icon d={ICONS.command} size={13} />
            {MOD_KEY === "⌘" ? "⌘K" : "Ctrl+K"}
          </button>
        </div>
      </header>

      {isLoading ? (
        <div className="p-6">
          <Loading />
        </div>
      ) : error ? (
        <div className="p-6">
          <ErrorBox error={error} />
        </div>
      ) : entries.length === 0 ? (
        <div className="mx-auto w-full max-w-2xl p-6 sm:p-10">
          <EmptyState
            title={status === "open" ? "Inbox is clear." : `No ${status} items.`}
            muted={
              status === "open"
                ? filter === "proposals"
                  ? "Agent proposals appear when an MCP client suggests a context edit."
                  : "New suggestions appear after curation clusters repeated agent gaps."
                : undefined
            }
            icon={pageIcon("/inbox")}
            action={
              changesCount > 0 ? (
                <Link to="/releases" className="btn btn-primary">
                  Preview &amp; publish ({changesCount} draft{changesCount === 1 ? "" : "s"})
                </Link>
              ) : undefined
            }
          >
            {status === "open"
              ? "Nothing needs review right now. Accepting items here creates drafts that you preview and publish from Releases."
              : "Switch status back to Open to review pending suggestions and agent proposals."}
          </EmptyState>
        </div>
      ) : (
        <div className="min-h-0 flex-1 lg:grid lg:grid-cols-[minmax(18.5rem,22rem)_minmax(0,1fr)]">
          <section
            aria-label="Review queue"
            className={`flex min-h-0 flex-col border-line bg-rail/50 lg:border-r ${activeEntry ? "hidden lg:flex" : "flex"}`}
          >
            <ul className="min-h-0 flex-1 space-y-1 overflow-y-auto p-2" role="listbox" aria-label="Inbox items">
              {entries.map((entry) => (
                <QueueRow
                  key={entry.key}
                  entry={entry}
                  active={activeEntry?.key === entry.key}
                  onSelect={() => selectKey(entry.key)}
                />
              ))}
            </ul>
            <div className="hidden shrink-0 items-center justify-between border-t border-line bg-rail/80 px-3.5 py-2 text-[11px] text-muted lg:flex">
              <span className="inline-flex items-center gap-1">
                <Kbd>J</Kbd>
                <Kbd>K</Kbd> move
              </span>
              <span className="inline-flex items-center gap-1">
                <Kbd>A</Kbd> accept
              </span>
              <span className="inline-flex items-center gap-1">
                <Kbd>E</Kbd> edit
              </span>
              <span className="inline-flex items-center gap-1">
                <Kbd>D</Kbd> dismiss
              </span>
            </div>
          </section>

          <section
            aria-label="Review detail"
            className={`min-h-0 min-w-0 overflow-y-auto bg-bg ${activeEntry ? "block" : "hidden lg:block"}`}
          >
            {activeEntry && (
              <>
                <div className="border-b border-line px-4 py-2 lg:hidden">
                  <button type="button" className="btn btn-ghost btn-sm -ml-2" onClick={() => selectKey(null)}>
                    <Icon d="M15 18l-6-6 6-6" size={14} />
                    All items
                  </button>
                </div>
                {activeEntry.kind === "suggestion" ? (
                  <SuggestionDetailPane
                    key={activeEntry.s.id}
                    id={activeEntry.s.id}
                    onClosed={() => advanceFrom(activeEntry.key)}
                    registerShortcuts={registerShortcuts}
                  />
                ) : (
                  <ProposalDetailPane
                    key={activeEntry.p.key}
                    p={activeEntry.p}
                    onResolved={() => advanceFrom(activeEntry.key)}
                    registerShortcuts={registerShortcuts}
                  />
                )}
              </>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

function QueueRow({ entry, active, onSelect }: { entry: InboxEntry; active: boolean; onSelect: () => void }) {
  const rowCls = `block w-full rounded-lg px-3 py-2.5 text-left transition-colors ${
    active ? "bg-surface text-ink shadow-xs ring-1 ring-line" : "hover:bg-sunken/80"
  }`;

  if (entry.kind === "suggestion") {
    const s = entry.s;
    const dotTone = s.drafted ? (s.pending_changes > 0 ? "bg-warn" : "bg-good") : "bg-muted/50";
    return (
      <li>
        <button type="button" role="option" aria-selected={active} onClick={onSelect} className={rowCls}>
          <div className="flex items-center justify-between gap-2 text-xs text-muted">
            <span className="inline-flex items-center gap-1.5 font-medium text-ink/80">
              <span className={`h-1.5 w-1.5 rounded-full ${dotTone}`} aria-hidden />
              {SOURCE_LABEL[s.source] ?? s.source}
            </span>
            <span title={fullTime(s.updated_at)}>{timeAgo(s.updated_at)}</span>
          </div>
          <div className="mt-1 line-clamp-2 text-sm font-medium leading-snug text-ink">{s.title}</div>
          <div className="mt-1.5 flex items-center justify-between gap-2 text-xs text-muted">
            <span className="truncate">
              {s.evidence_count} signal{s.evidence_count === 1 ? "" : "s"}
              {s.distinct_users > 0 && ` · ${s.distinct_users} user${s.distinct_users === 1 ? "" : "s"}`}
            </span>
            <span className="shrink-0 font-mono text-[11px] tabular-nums">{reviewState(s)}</span>
          </div>
        </button>
      </li>
    );
  }

  const p = entry.p;
  const shortName = p.key.split("/").pop() ?? p.key;
  return (
    <li>
      <button type="button" role="option" aria-selected={active} onClick={onSelect} className={rowCls}>
        <div className="flex items-center justify-between gap-2 text-xs text-muted">
          <span className="inline-flex items-center gap-1.5 font-medium text-ink/80">
            <span className="h-1.5 w-1.5 rounded-full bg-info" aria-hidden />
            Proposal
          </span>
          <span title={fullTime(p.created_at)}>{timeAgo(p.created_at)}</span>
        </div>
        <div className="mt-1 line-clamp-2 text-sm font-medium leading-snug text-ink">
          <span className="font-mono text-[13px]">{shortName}</span>
          {p.rationale && <span className="block truncate font-normal text-muted">{p.rationale}</span>}
        </div>
        <div className="mt-1.5 flex items-center justify-between gap-2 text-xs text-muted">
          <span className="truncate">{p.proposed_by_label ? `from ${p.proposed_by_label}` : "from agent"}</span>
          <span className="shrink-0 font-mono text-[11px]">{p.op === "update_item" ? "Update" : "New item"}</span>
        </div>
      </button>
    </li>
  );
}

function ProposalDetailPane({
  p,
  onResolved,
  registerShortcuts,
}: {
  p: ProposalOut;
  onResolved: () => void;
  registerShortcuts?: (h: TriageHandlers) => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [newKey, setNewKey] = useState(p.key);
  const [ev, setEv] = useState<EditorValue>({ body: p.body, metaText: metaToText(p.meta) });
  const isUpdate = p.op === "update_item";
  const gitTarget = p.target_managed_by === "git";

  const done = (msg: string) => {
    toast("ok", msg);
    void qc.invalidateQueries({ queryKey: ["proposals"] });
    void qc.invalidateQueries({ queryKey: ["items"] });
    void qc.invalidateQueries({ queryKey: ["changes"] });
    onResolved();
  };

  const accept = useMutation({
    mutationFn: () => {
      const meta = parseMeta(ev.metaText);
      if (!meta.ok) throw new Error(meta.error);
      const edited = ev.body !== p.body || ev.metaText !== metaToText(p.meta);
      return endpoints.acceptProposal(p.key, {
        key: !isUpdate && newKey.trim() && newKey.trim() !== p.key ? newKey.trim() : undefined,
        ...(edited ? { body: ev.body, meta: meta.value } : {}),
      });
    },
    onSuccess: (r) => done(`Draft saved: ${r.item_key ?? p.key}`),
    onError: (e) => toast("err", errMsg(e)),
  });

  const reject = useMutation({
    mutationFn: () => endpoints.rejectProposal(p.key, reason.trim()),
    onSuccess: () => {
      setRejecting(false);
      done("Proposal rejected");
    },
    onError: (e) => toast("err", errMsg(e)),
  });

  useEffect(() => {
    if (!registerShortcuts) return;
    registerShortcuts({
      accept: gitTarget ? undefined : () => !accept.isPending && accept.mutate(),
      edit: gitTarget ? undefined : () => setEditing(true),
      dismiss: () => setRejecting(true),
    });
    return () => registerShortcuts({});
  }, [registerShortcuts, gitTarget, accept]);

  return (
    <article aria-label={`Proposal ${p.key}`}>
      <header className="sticky top-0 z-10 flex flex-wrap items-start justify-between gap-3 border-b border-line bg-bg/95 px-5 py-3.5 backdrop-blur-sm sm:px-7">
        <div className="min-w-0 flex-1">
          <h2 className="font-mono text-base font-semibold text-ink [overflow-wrap:anywhere] sm:text-lg">
            <ItemKey itemKey={p.key} />
          </h2>
          <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted">
            <TypeBadge type={p.type} />
            <span>{isUpdate ? "Proposes an update to" : "Proposes a new item"}</span>
            {p.target && <ItemLink itemKey={p.target} />}
            {gitTarget && <GitBadge />}
            <span>·</span>
            <span>
              {p.proposed_by_label ?? "an agent"} · {timeAgo(p.created_at)}
            </span>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="btn btn-danger" onClick={() => setRejecting(true)}>
            Reject
          </button>
          <button type="button" className="btn" disabled={gitTarget} onClick={() => setEditing(true)}>
            Edit
          </button>
          <button type="button" className="btn btn-primary" disabled={gitTarget || accept.isPending} onClick={() => accept.mutate()}>
            Accept
          </button>
        </div>
      </header>

      <div className="mx-auto max-w-4xl space-y-5 px-5 py-5 sm:px-7">
        {gitTarget && (
          <Notice tone="warn">
            The target is managed in git, so this proposal cannot be applied here. Make the change in the context repository and reject this proposal.
          </Notice>
        )}

        <div className="space-y-2 text-sm">
          {p.rationale && <p className="max-w-3xl leading-relaxed text-ink/90">{p.rationale}</p>}
          {p.session_id && (
            <p className="text-xs text-muted">
              From session:{" "}
              <Link to={`/sessions/${p.session_id}`} className="font-medium text-accent hover:underline">
                {p.session_question ? `"${p.session_question}"` : "Open session"}
              </Link>
            </p>
          )}
        </div>

        <DiffView
          fileKey={p.key}
          isLink={Boolean(p.target)}
          itemType={p.type}
          gitManaged={gitTarget}
          unified={p.diff?.unified}
          proposedBody={p.body}
          additions={p.diff?.additions}
          deletions={p.diff?.deletions}
          meta={p.meta}
        />
      </div>

      <Sheet
        wide
        open={editing}
        onClose={() => setEditing(false)}
        dirty={ev.body !== p.body || ev.metaText !== metaToText(p.meta) || newKey !== p.key}
        title={`Edit before accepting: ${p.key}`}
        footer={
          <>
            <button type="button" className="btn" onClick={() => setEditing(false)}>
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={accept.isPending}
              onClick={() => accept.mutate(undefined, { onSuccess: () => setEditing(false) })}
            >
              Accept edited version
            </button>
          </>
        }
      >
        {!isUpdate && (
          <label className="mb-3 block">
            <span className="label">Key for the new item</span>
            <input className="input mono w-full" value={newKey} onChange={(e) => setNewKey(e.target.value)} />
          </label>
        )}
        <ItemEditor type={p.type} value={ev} onChange={setEv} />
      </Sheet>

      <Modal
        open={rejecting}
        onClose={() => setRejecting(false)}
        dirty={reason.trim() !== ""}
        title="Reject this proposal?"
        footer={
          <>
            <button type="button" className="btn" onClick={() => setRejecting(false)}>
              Cancel
            </button>
            <button type="button" className="btn btn-danger" disabled={!reason.trim() || reject.isPending} onClick={() => reject.mutate()}>
              Reject
            </button>
          </>
        }
      >
        <label className="block">
          <span className="label">Reason (kept in the audit trail)</span>
          <textarea className="input w-full" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} autoFocus />
        </label>
      </Modal>
    </article>
  );
}
