import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { endpoints } from "@/api/endpoints";
import type { ChangeDecision, EvidenceSession, SuggestionChange, SuggestionDetail, SuggestionSummary } from "@/api/types";
import { Pre } from "@/components/Code";
import { DiffView } from "@/components/DiffView";
import { ItemEditor, metaToText, parseMeta, type EditorValue } from "@/components/ItemEditor";
import { useToast } from "@/components/Toast";
import {
  Dropdown,
  ErrorBox,
  GitBadge,
  Icon,
  ICONS,
  ItemLink,
  Loading,
  Modal,
  Notice,
  Sheet,
  StatusDot,
  TableCard,
  TypeBadge,
} from "@/components/ui";
import { errMsg, timeAgo } from "@/lib/format";

export const SOURCE_LABEL: Record<string, string> = {
  signals: "Gap",
  hygiene: "Hygiene",
  golden: "Golden query",
};

const OP_LABEL: Record<string, string> = {
  create_item: "Add item",
  update_item: "Update item",
  deprecate_item: "Deprecate item",
  update_asset_doc: "Update asset doc",
  endorse_asset: "Endorse asset",
  promote_golden_query: "Promote golden query",
  promote_to_metric: "Propose a metric",
};

const FORMAT_LABEL: Record<string, string> = { dbt: "dbt", cube: "Cube" };

const SIGNAL_KIND_LABEL: Record<string, string> = {
  query_pattern: "Common question",
  metric_divergence: "Metric divergence",
  gap_flagged: "Gap flagged",
  stale_reference: "Stale reference",
  user_doubt: "User correction",
  metric_candidate: "Metric candidate",
  metric_available: "Metric available",
};

export interface TriageHandlers {
  accept?: () => void;
  edit?: () => void;
  dismiss?: () => void;
}

export function reviewState(s: SuggestionSummary): string {
  if (!s.drafted) return "No draft yet";
  if (s.pending_changes === 0) return "All reviewed";
  if (s.pending_changes === s.change_count) return `${s.change_count} change${s.change_count === 1 ? "" : "s"}`;
  return `${s.pending_changes} of ${s.change_count} left`;
}

function evalNote(r: ChangeDecision): string {
  if (r.eval_case) return ` Added eval case ${r.eval_case} to Golden queries.`;
  if (r.eval_case_note) return ` No eval case added: ${r.eval_case_note}.`;
  return "";
}

function invalidate(qc: ReturnType<typeof useQueryClient>, id?: string) {
  void qc.invalidateQueries({ queryKey: ["suggestions"] });
  if (id) void qc.invalidateQueries({ queryKey: ["suggestion", id] });
  void qc.invalidateQueries({ queryKey: ["items"] });
  void qc.invalidateQueries({ queryKey: ["changes"] });
}

export function SuggestionDetailPane(props: {
  id: string;
  onClosed: () => void;
  registerShortcuts?: (h: TriageHandlers) => void;
}) {
  const { id, onClosed, registerShortcuts } = props;
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();

  const q = useQuery({ queryKey: ["suggestion", id], queryFn: () => endpoints.getSuggestion(id) });
  const [dismissing, setDismissing] = useState(false);
  const [reason, setReason] = useState("");

  const dismiss = useMutation({
    mutationFn: () => endpoints.dismissSuggestion(id, reason.trim()),
    onSuccess: () => {
      toast("ok", "Suggestion dismissed. Your reason will guide future drafts.");
      setDismissing(false);
      invalidate(qc, id);
      onClosed();
    },
    onError: (e) => toast("err", errMsg(e)),
  });

  const complete = useMutation({
    mutationFn: () => endpoints.completeSuggestion(id),
    onSuccess: () => {
      toast("ok", "Suggestion closed");
      invalidate(qc, id);
      onClosed();
    },
    onError: (e) => toast("err", errMsg(e)),
  });

  const runEvals = useMutation({
    mutationFn: (keys: string[]) => endpoints.createPreview(keys, `From suggestion: ${q.data?.title ?? id}`),
    onSuccess: (p) => {
      toast("ok", `Preview #${p.seq} created; running evals`);
      void qc.invalidateQueries({ queryKey: ["releases"] });
      nav(`/releases?preview=${p.id}&evals=1`);
    },
    onError: (e) => toast("err", errMsg(e)),
  });

  const s: SuggestionDetail | undefined = q.data;
  const open = s?.status === "open";
  const singleChange = open && s && s.changes.length === 1 ? s.changes[0] : undefined;
  const singlePending = Boolean(singleChange && singleChange.status === "pending");

  // Single-change shortcut registration lives inside SingleChangeTriage; multi-change registers dismiss.
  useEffect(() => {
    if (!registerShortcuts) return;
    if (!s || singlePending) return;
    registerShortcuts({
      dismiss: open ? () => setDismissing(true) : undefined,
    });
    return () => registerShortcuts({});
  }, [registerShortcuts, s, singlePending, open]);

  if (q.isPending) {
    return (
      <div className="p-6">
        <Loading />
      </div>
    );
  }
  if (q.isError || !s) {
    return (
      <div className="p-6">
        <ErrorBox error={q.error} />
      </div>
    );
  }

  const acceptedKeys = s.changes.flatMap((c) =>
    c.status === "accepted" && typeof c.result["item_key"] === "string" ? [c.result["item_key"]] : [],
  );

  if (singlePending && singleChange) {
    return (
      <SingleChangeSuggestion
        s={s}
        c={singleChange}
        onClosed={onClosed}
        onOpenDismiss={() => setDismissing(true)}
        onComplete={() => complete.mutate()}
        completePending={complete.isPending}
        registerShortcuts={registerShortcuts}
        dismissModal={
          <DismissModal
            open={dismissing}
            onClose={() => setDismissing(false)}
            reason={reason}
            setReason={setReason}
            isPending={dismiss.isPending}
            onConfirm={() => dismiss.mutate()}
          />
        }
      />
    );
  }

  return (
    <article aria-label={`Suggestion ${s.title}`}>
      <header className="sticky top-0 z-10 flex flex-wrap items-start justify-between gap-3 border-b border-line bg-bg/95 px-5 py-3.5 backdrop-blur-sm sm:px-7">
        <div className="min-w-0 flex-1">
          <h2 className="break-words text-base font-semibold text-ink sm:text-lg">{s.title}</h2>
          <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted">
            <span className="font-medium text-ink/80">{SOURCE_LABEL[s.source] ?? s.source}</span>
            {s.status !== "open" && (
              <StatusDot tone={s.status === "dismissed" ? "muted" : "good"}>{s.status}</StatusDot>
            )}
            <span>
              {s.evidence_count} signal{s.evidence_count === 1 ? "" : "s"} · {s.distinct_users} user{s.distinct_users === 1 ? "" : "s"} · {s.distinct_sessions} session{s.distinct_sessions === 1 ? "" : "s"}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {acceptedKeys.length > 0 && (
            <button
              type="button"
              className="btn btn-primary"
              disabled={runEvals.isPending}
              title="Creates a preview of the accepted drafts and runs the publish-gate evals"
              onClick={() => runEvals.mutate(acceptedKeys)}
            >
              Run evals
            </button>
          )}
          {open && (
            <>
              <button type="button" className="btn btn-danger" onClick={() => setDismissing(true)}>
                Dismiss
              </button>
              <button type="button" className="btn" disabled={complete.isPending} onClick={() => complete.mutate()}>
                Close
              </button>
            </>
          )}
        </div>
      </header>

      <div className="mx-auto max-w-4xl space-y-6 px-5 py-5 sm:px-7">
        <SummaryBlock s={s} />

        <section aria-label="Proposed changes">
          <h3 className="mb-3 text-sm font-semibold text-ink">
            Proposed changes <span className="ml-1 font-mono text-xs font-normal text-muted">({s.changes.length})</span>
          </h3>
          {s.changes.length === 0 ? (
            <p className="text-sm text-muted">No proposed changes.</p>
          ) : (
            <div className="divide-y divide-line border-t border-line">
              {s.changes.map((c) => (
                <div key={c.id} className="py-5 first:pt-4">
                  <ChangeBlock suggestionId={s.id} c={c} open={open} />
                </div>
              ))}
            </div>
          )}
        </section>

        <EvidenceSection sessions={s.evidence} truncated={s.evidence_truncated} signalKinds={s.signal_kinds} />
      </div>

      <DismissModal
        open={dismissing}
        onClose={() => setDismissing(false)}
        reason={reason}
        setReason={setReason}
        isPending={dismiss.isPending}
        onConfirm={() => dismiss.mutate()}
      />
    </article>
  );
}

/** The proposed dbt / Cube file: its path in the project, Copy and Download. */
function MetricFile({ path, body, format }: { path: string; body: string; format: string }) {
  const toast = useToast();
  const name = path.split("/").pop() || "metric.yml";
  const download = () => {
    const url = URL.createObjectURL(new Blob([body], { type: "application/yaml" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
  };
  return (
    <section aria-label={`Proposed ${FORMAT_LABEL[format] ?? ""} file ${path}`}>
      <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0 text-sm">
          <span className="text-muted">Add to the {FORMAT_LABEL[format] ?? "source"} project as </span>
          <span className="mono text-xs [overflow-wrap:anywhere]">{path}</span>
        </div>
        <div className="flex shrink-0 gap-2">
          <button
            type="button"
            className="btn btn-sm"
            onClick={() =>
              void navigator.clipboard.writeText(body).then(
                () => toast("ok", "YAML copied"),
                () => toast("err", "Copy failed: select the text and copy it"),
              )
            }
          >
            Copy
          </button>
          <button type="button" className="btn btn-sm" onClick={download}>
            Download
          </button>
        </div>
      </div>
      <pre className="max-h-96 overflow-auto rounded-md border border-line bg-sunken p-3 font-mono text-xs leading-relaxed">{body}</pre>
    </section>
  );
}

function SingleChangeSuggestion(props: {
  s: SuggestionDetail;
  c: SuggestionChange;
  onClosed: () => void;
  onOpenDismiss: () => void;
  onComplete: () => void;
  completePending: boolean;
  registerShortcuts?: (h: TriageHandlers) => void;
  dismissModal: React.ReactNode;
}) {
  const { s, c, onClosed, onOpenDismiss, onComplete, completePending, registerShortcuts, dismissModal } = props;
  const qc = useQueryClient();
  const toast = useToast();
  const itemType = c.item_type ?? "guide";
  const [editing, setEditing] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [rejectReason, setRejectReason] = useState("");
  const keyStart = c.proposed_key ?? "";
  const [key, setKey] = useState(keyStart);
  const [ev, setEv] = useState<EditorValue>({ body: c.proposed_body, metaText: metaToText(c.proposed_meta) });

  const isNew = c.target_key === null;
  const metric = c.op === "promote_to_metric";
  const format = String(c.proposed_meta["format"] ?? "");
  // A metric proposal goes to the dbt / Cube project, never to the golden query's own store.
  const gitTarget = c.target_managed_by === "git" && !metric;
  const canEval = c.op === "promote_golden_query" && /^sql\s*:/m.test(c.proposed_body) && !gitTarget;
  const [addEval, setAddEval] = useState(true);

  const accept = useMutation({
    mutationFn: (edited: boolean) => {
      const meta = parseMeta(ev.metaText);
      if (!meta.ok) throw new Error(meta.error);
      return endpoints.acceptSuggestionChange(s.id, c.id, {
        ...(edited ? { body: ev.body, meta: meta.value } : {}),
        ...(isNew && key.trim() && key.trim() !== c.proposed_key ? { key: key.trim() } : {}),
        ...(canEval ? { add_eval_case: addEval } : {}),
      });
    },
    onSuccess: (r) => {
      toast(
        "ok",
        r.edit_in_git
          ? (r.message ?? "Edit this in git")
          : r.item_key
            ? `Draft saved: ${r.item_key}.${evalNote(r)}`
            : "Accepted",
      );
      setEditing(false);
      invalidate(qc, s.id);
      if (!r.edit_in_git) onClosed();
    },
    onError: (e) => toast("err", errMsg(e)),
  });

  const reject = useMutation({
    mutationFn: () => endpoints.rejectSuggestionChange(s.id, c.id, rejectReason.trim() || null),
    onSuccess: () => {
      setRejecting(false);
      toast("ok", "Change rejected");
      invalidate(qc, s.id);
    },
    onError: (e) => toast("err", errMsg(e)),
  });

  useEffect(() => {
    if (!registerShortcuts) return;
    registerShortcuts({
      accept: () => {
        if (!accept.isPending) accept.mutate(false);
      },
      edit: c.op === "deprecate_item" || c.op === "promote_to_metric" ? undefined : () => setEditing(true),
      dismiss: onOpenDismiss,
    });
    return () => registerShortcuts({});
  }, [registerShortcuts, accept, c.op, onOpenDismiss]);

  return (
    <article aria-label={`Suggestion ${s.title}`}>
      <header className="sticky top-0 z-10 flex flex-wrap items-start justify-between gap-3 border-b border-line bg-bg/95 px-5 py-3.5 backdrop-blur-sm sm:px-7">
        <div className="min-w-0 flex-1">
          <h2 className="break-words text-base font-semibold text-ink sm:text-lg">{s.title}</h2>
          <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted">
            <span className="font-medium text-ink/80">{SOURCE_LABEL[s.source] ?? s.source}</span>
            <span>·</span>
            <span>{OP_LABEL[c.op] ?? c.op}</span>
            {metric && FORMAT_LABEL[format] && <span className="badge">{FORMAT_LABEL[format]}</span>}
            {metric && c.target_key && (
              <>
                <span>from</span>
                <ItemLink itemKey={c.target_key} />
              </>
            )}
            {c.target_asset && (
              <>
                <span>on</span>
                <span className="font-mono text-ink/80">{c.target_asset}</span>
              </>
            )}
            <span>·</span>
            <span>
              {s.evidence_count} signal{s.evidence_count === 1 ? "" : "s"} · {s.distinct_users} user{s.distinct_users === 1 ? "" : "s"} · {s.distinct_sessions} session{s.distinct_sessions === 1 ? "" : "s"}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {canEval && (
            <label
              className="flex min-h-9 items-center gap-1.5 text-xs text-muted sm:min-h-0"
              title="Adds the question and its SQL to the Golden queries eval suite, so a change that breaks this query fails the eval"
            >
              <input type="checkbox" checked={addEval} onChange={(e) => setAddEval(e.target.checked)} />
              Also add as an eval case
            </label>
          )}
          <button type="button" className="btn btn-danger" onClick={onOpenDismiss}>
            Dismiss
          </button>
          {!metric && (
            <button type="button" className="btn" disabled={c.op === "deprecate_item"} onClick={() => setEditing(true)}>
              Edit
            </button>
          )}
          <button
            type="button"
            className="btn btn-primary"
            disabled={accept.isPending}
            onClick={() => accept.mutate(false)}
            title={metric ? `Records that you added the file to the ${FORMAT_LABEL[format] ?? "source"} project; Satchel never writes to it` : undefined}
          >
            {metric ? "Mark as added" : gitTarget ? "Accept (git)" : "Accept"}
          </button>
          <Dropdown
            label="More suggestion actions"
            menuClassName="btn px-2"
            items={[
              { label: "Reject this change only", onSelect: () => setRejecting(true) },
              { label: "Close without changes", onSelect: onComplete, disabled: completePending },
            ]}
            trigger={<Icon d={ICONS.more} size={15} />}
          />
        </div>
      </header>

      <div className="mx-auto max-w-4xl space-y-5 px-5 py-5 sm:px-7">
        <SummaryBlock s={s} rationale={c.rationale} />

        {gitTarget && (
          <Notice tone="warn">
            Managed in git. Accepting records the decision; apply the edit in your context repository.
          </Notice>
        )}

        {c.op === "promote_golden_query" && c.parameters && c.parameters.length > 0 && (
          <ParametersTable params={c.parameters} />
        )}

        {metric ? (
          <MetricFile path={String(c.proposed_meta["path"] ?? "metric.yml")} body={c.proposed_body} format={format} />
        ) : c.op === "deprecate_item" ? (
          <div className="rounded-lg border border-line bg-sunken/40 p-4 text-sm text-muted">
            <div className="mb-1 flex items-center gap-2 font-medium text-ink">
              <span>Deprecate</span>
              {c.target_key ? <ItemLink itemKey={c.target_key} /> : null}
            </div>
            Accepting flags this item as deprecated; it leaves the live context when a release without it is published.
          </div>
        ) : (
          <DiffView
            fileKey={c.target_key ?? c.proposed_key ?? "new-item"}
            isLink={Boolean(c.target_key)}
            itemType={c.item_type}
            gitManaged={gitTarget}
            unified={c.diff.unified}
            currentBody={c.current_body}
            proposedBody={c.proposed_body}
            additions={c.diff.additions}
            deletions={c.diff.deletions}
            meta={c.proposed_meta}
          />
        )}

        <EvidenceSection sessions={s.evidence} truncated={s.evidence_truncated} signalKinds={s.signal_kinds} />
      </div>

      <Sheet
        wide
        open={editing}
        onClose={() => setEditing(false)}
        dirty={ev.body !== c.proposed_body || ev.metaText !== metaToText(c.proposed_meta) || key !== keyStart}
        title={`Edit before accepting: ${c.target_key ?? c.proposed_key ?? "new item"}`}
        footer={
          <>
            <button type="button" className="btn" onClick={() => setEditing(false)}>
              Cancel
            </button>
            <button type="button" className="btn btn-primary" disabled={accept.isPending} onClick={() => accept.mutate(true)}>
              Accept edited version
            </button>
          </>
        }
      >
        {isNew && (
          <label className="mb-3 block">
            <span className="label">Key for the new item</span>
            <input className="input mono w-full" value={key} onChange={(e) => setKey(e.target.value)} />
          </label>
        )}
        <ItemEditor type={itemType} value={ev} onChange={setEv} />
      </Sheet>

      <Modal
        open={rejecting}
        onClose={() => setRejecting(false)}
        dirty={rejectReason.trim() !== ""}
        title="Reject this change?"
        footer={
          <>
            <button type="button" className="btn" onClick={() => setRejecting(false)}>
              Cancel
            </button>
            <button type="button" className="btn btn-danger" disabled={reject.isPending} onClick={() => reject.mutate()}>
              Reject
            </button>
          </>
        }
      >
        <label className="block">
          <span className="label">Reason (optional, kept in the audit trail)</span>
          <textarea className="input w-full" rows={3} value={rejectReason} onChange={(e) => setRejectReason(e.target.value)} autoFocus />
        </label>
      </Modal>

      {dismissModal}
    </article>
  );
}

function SummaryBlock({ s, rationale }: { s: SuggestionDetail; rationale?: string }) {
  return (
    <div className="space-y-2.5 text-sm">
      <p className="max-w-3xl whitespace-pre-wrap leading-relaxed text-ink/90">{s.summary}</p>
      {rationale && rationale !== s.summary && (
        <p className="max-w-3xl text-xs text-muted">
          <span className="font-medium text-ink/80">Why: </span>
          {rationale}
        </p>
      )}
      {s.status === "dismissed" && s.dismiss_reason && <Notice>Dismissed: {s.dismiss_reason}</Notice>}
      {!s.drafted && s.status === "open" && (
        <Notice tone="warn">
          No changes have been drafted yet. Drafting needs a chat model (SATCHEL_CHAT_PROVIDER); the evidence below is still real.
          {s.draft_note ? ` ${s.draft_note}` : ""}
        </Notice>
      )}
      {s.drafted && s.draft_note && <p className="text-xs text-muted">Drafting note: {s.draft_note}</p>}
    </div>
  );
}

function ChangeBlock({ suggestionId, c, open }: { suggestionId: string; c: SuggestionChange; open: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const itemType = c.item_type ?? "guide";
  const [editing, setEditing] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const keyStart = c.proposed_key ?? "";
  const [key, setKey] = useState(keyStart);
  const [ev, setEv] = useState<EditorValue>({ body: c.proposed_body, metaText: metaToText(c.proposed_meta) });
  const isNew = c.target_key === null;
  const metric = c.op === "promote_to_metric";
  const format = String(c.proposed_meta["format"] ?? "");
  const gitTarget = c.target_managed_by === "git" && !metric;
  const pending = c.status === "pending" && open;
  const canEval = c.op === "promote_golden_query" && /^sql\s*:/m.test(c.proposed_body) && !gitTarget;
  const [addEval, setAddEval] = useState(true);

  const accept = useMutation({
    mutationFn: (edited: boolean) => {
      const meta = parseMeta(ev.metaText);
      if (!meta.ok) throw new Error(meta.error);
      return endpoints.acceptSuggestionChange(suggestionId, c.id, {
        ...(edited ? { body: ev.body, meta: meta.value } : {}),
        ...(isNew && key.trim() && key.trim() !== c.proposed_key ? { key: key.trim() } : {}),
        ...(canEval ? { add_eval_case: addEval } : {}),
      });
    },
    onSuccess: (r) => {
      toast(
        "ok",
        r.edit_in_git
          ? (r.message ?? "Edit this in git")
          : r.item_key
            ? `Draft saved: ${r.item_key}. Review it under Releases.${evalNote(r)}`
            : "Accepted",
      );
      setEditing(false);
      invalidate(qc, suggestionId);
    },
    onError: (e) => toast("err", errMsg(e)),
  });

  const reject = useMutation({
    mutationFn: () => endpoints.rejectSuggestionChange(suggestionId, c.id, reason.trim() || null),
    onSuccess: () => {
      setRejecting(false);
      invalidate(qc, suggestionId);
    },
    onError: (e) => toast("err", errMsg(e)),
  });

  const manual = c.result["manual"] === true;

  return (
    <div className="space-y-3" aria-label={`${OP_LABEL[c.op] ?? c.op} ${c.target_key ?? c.proposed_key ?? ""}`}>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2 text-sm">
          <span className="font-medium text-ink">{OP_LABEL[c.op] ?? c.op}</span>
          {metric && FORMAT_LABEL[format] && <span className="badge">{FORMAT_LABEL[format]}</span>}
          {metric && <span className="text-xs text-muted">from</span>}
          {c.item_type && <TypeBadge type={c.item_type} />}
          {c.target_key ? <ItemLink itemKey={c.target_key} /> : <span className="mono text-xs">{c.proposed_key}</span>}
          {c.target_asset && <span className="text-xs text-muted">on {c.target_asset}</span>}
          {gitTarget && <GitBadge />}
          {c.status !== "pending" && <StatusDot tone={c.status === "rejected" ? "bad" : "good"}>{c.status}</StatusDot>}
        </div>
        {pending && (
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            {canEval && (
              <label
                className="flex min-h-9 items-center gap-1.5 text-xs text-muted sm:min-h-0"
                title="Adds the question and its SQL to the Golden queries eval suite, so a change that breaks this query fails the eval"
              >
                <input type="checkbox" checked={addEval} onChange={(e) => setAddEval(e.target.checked)} />
                Also add as an eval case
              </label>
            )}
            <button type="button" className="btn btn-sm btn-danger" onClick={() => setRejecting(true)}>
              Reject
            </button>
            {!metric && (
              <button type="button" className="btn btn-sm" disabled={c.op === "deprecate_item"} onClick={() => setEditing(true)}>
                Edit
              </button>
            )}
            <button type="button" className="btn btn-sm btn-primary" disabled={accept.isPending} onClick={() => accept.mutate(false)}>
              {metric ? "Mark as added" : gitTarget ? "Accept (git)" : "Accept"}
            </button>
          </div>
        )}
      </div>

      {c.rationale && (
        <p className="text-sm text-muted">
          <span className="font-medium text-ink/80">Why: </span>
          {c.rationale}
        </p>
      )}
      {c.op === "promote_golden_query" && c.parameters && c.parameters.length > 0 && <ParametersTable params={c.parameters} />}
      {gitTarget && pending && (
        <Notice tone="warn">
          This item is managed in git. Accepting records the decision; apply the edit in the context repository.
        </Notice>
      )}
      {metric ? (
        <MetricFile path={String(c.proposed_meta["path"] ?? "metric.yml")} body={c.proposed_body} format={format} />
      ) : c.op === "deprecate_item" ? (
        <p className="text-sm text-muted">Accepting flags the item as deprecated; it leaves the live context when a release without it is published.</p>
      ) : (
        <DiffView
          compactHeader
          fileKey={c.target_key ?? c.proposed_key ?? "new-item"}
          isLink={Boolean(c.target_key)}
          itemType={c.item_type}
          gitManaged={gitTarget}
          unified={c.diff.unified}
          currentBody={c.current_body}
          proposedBody={c.proposed_body}
          additions={c.diff.additions}
          deletions={c.diff.deletions}
          meta={c.proposed_meta}
        />
      )}
      {c.status === "accepted" && typeof c.result["item_key"] === "string" && (
        <p className="text-sm text-muted">
          Draft saved as <ItemLink itemKey={c.result["item_key"]} />. Preview and publish from{" "}
          <Link to="/releases" className="text-accent hover:underline">
            Releases
          </Link>
          .
          {typeof c.result["eval_case"] === "string" && (
            <>
              {" "}Added eval case <span className="mono text-xs">{c.result["eval_case"]}</span> to{" "}
              <Link to="/evals" className="text-accent hover:underline">
                Golden queries
              </Link>
              .
            </>
          )}
        </p>
      )}
      {manual && (
        <>
          <Notice>{String(c.result["message"] ?? "Edit this in git.")}</Notice>
          {!metric && typeof c.result["proposed_body"] === "string" && <Pre>{c.result["proposed_body"]}</Pre>}
        </>
      )}
      {c.status === "rejected" && typeof c.result["reason"] === "string" && (
        <p className="text-xs text-muted">Rejected: {c.result["reason"]}</p>
      )}

      <Sheet
        wide
        open={editing}
        onClose={() => setEditing(false)}
        dirty={ev.body !== c.proposed_body || ev.metaText !== metaToText(c.proposed_meta) || key !== keyStart}
        title={`Edit before accepting: ${c.target_key ?? c.proposed_key ?? "new item"}`}
        footer={
          <>
            <button type="button" className="btn" onClick={() => setEditing(false)}>
              Cancel
            </button>
            <button type="button" className="btn btn-primary" disabled={accept.isPending} onClick={() => accept.mutate(true)}>
              Accept edited version
            </button>
          </>
        }
      >
        {isNew && (
          <label className="mb-3 block">
            <span className="label">Key for the new item</span>
            <input className="input mono w-full" value={key} onChange={(e) => setKey(e.target.value)} />
          </label>
        )}
        <ItemEditor type={itemType} value={ev} onChange={setEv} />
      </Sheet>

      <Modal
        open={rejecting}
        onClose={() => setRejecting(false)}
        dirty={reason.trim() !== ""}
        title="Reject this change?"
        footer={
          <>
            <button type="button" className="btn" onClick={() => setRejecting(false)}>
              Cancel
            </button>
            <button type="button" className="btn btn-danger" disabled={reject.isPending} onClick={() => reject.mutate()}>
              Reject
            </button>
          </>
        }
      >
        <label className="block">
          <span className="label">Reason (optional, kept in the audit trail)</span>
          <textarea className="input w-full" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} autoFocus />
        </label>
      </Modal>
    </div>
  );
}

function DismissModal(props: {
  open: boolean;
  onClose: () => void;
  reason: string;
  setReason: (v: string) => void;
  isPending: boolean;
  onConfirm: () => void;
}) {
  return (
    <Modal
      open={props.open}
      onClose={props.onClose}
      dirty={props.reason.trim() !== ""}
      title="Dismiss this suggestion?"
      footer={
        <>
          <button type="button" className="btn" onClick={props.onClose}>
            Cancel
          </button>
          <button type="button" className="btn btn-danger" disabled={!props.reason.trim() || props.isPending} onClick={props.onConfirm}>
            Dismiss
          </button>
        </>
      }
    >
      <label className="block">
        <span className="label">Reason (required: it is fed back into future suggestion prompts)</span>
        <textarea className="input w-full" rows={3} value={props.reason} onChange={(e) => props.setReason(e.target.value)} autoFocus />
      </label>
    </Modal>
  );
}

type Param = NonNullable<SuggestionChange["parameters"]>[number];
const MAX_SEEN = 6;
const fmtVal = (v: unknown): string => (typeof v === "string" ? v : JSON.stringify(v));
const fmtVals = (vs: unknown[]): string => {
  const shown = vs.slice(0, MAX_SEEN).map(fmtVal).join(", ");
  return vs.length > MAX_SEEN ? `${shown} +${vs.length - MAX_SEEN} more` : shown;
};

function ParametersTable({ params }: { params: Param[] }) {
  const typeLabel = (p: Param) => (p.list ? `${p.type} list` : p.type);
  return (
    <div className="space-y-1.5">
      <TableCard>
        <thead className="border-b border-line">
          <tr>
            <th className="th">Parameter</th>
            <th className="th hidden w-px whitespace-nowrap sm:table-cell">Type</th>
            <th className="th">Values seen</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {params.map((p) => {
            const observed = p.observed ?? [];
            const allowed = p.allowed ?? [];
            const showAllowed = allowed.length > 0 && fmtVals(allowed) !== fmtVals(observed);
            return (
              <tr key={p.name}>
                <td className="td min-w-[8rem]">
                  <span className="mono text-xs text-ink">:{p.name}</span>
                  <div className="mt-0.5 text-xs text-muted sm:hidden">{typeLabel(p)}</div>
                  {p.description && <div className="mt-0.5 text-xs text-muted">{p.description}</div>}
                </td>
                <td className="td hidden whitespace-nowrap text-xs text-muted sm:table-cell">{typeLabel(p)}</td>
                <td className="td min-w-[10rem]">
                  {observed.length > 0 ? <span className="mono text-xs [overflow-wrap:anywhere]">{fmtVals(observed)}</span> : <span className="text-xs text-muted">none recorded</span>}
                  {showAllowed && (
                    <div className="mt-0.5 text-xs text-muted [overflow-wrap:anywhere]">
                      Allowed: <span className="mono">{fmtVals(allowed)}</span>
                    </div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </TableCard>
      <p className="text-xs text-muted">Agents replace each :name with a value of its type.</p>
    </div>
  );
}

function EvidenceSection({
  sessions,
  truncated,
  signalKinds,
}: {
  sessions: EvidenceSession[];
  truncated: boolean;
  signalKinds: { kind: string; count: number }[];
}) {
  const [showAll, setShowAll] = useState(false);
  if (sessions.length === 0) return null;

  const visible = showAll ? sessions : sessions.slice(0, 3);
  return (
    <section aria-label="Evidence" className="border-t border-line pt-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold text-ink">
            Evidence <span className="ml-1 font-mono text-xs font-normal text-muted">({sessions.length} session{sessions.length === 1 ? "" : "s"})</span>
          </h3>
          {signalKinds.map((k) => (
            <span key={k.kind} className="badge font-mono">
              {SIGNAL_KIND_LABEL[k.kind] ?? k.kind} ×{k.count}
            </span>
          ))}
        </div>
      </div>

      <ul className="divide-y divide-line border-t border-line">
        {visible.map((e) => (
          <li key={`${e.session_id ?? "system"}:${e.turn_seq ?? ""}`} className="py-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
              <div className="min-w-0 flex-1">
                {e.session_id ? (
                  <Link
                    to={`/sessions/${e.session_id}${e.turn_seq != null ? `?turn=${e.turn_seq}` : ""}`}
                    className="font-medium text-accent hover:underline"
                  >
                    {e.question ? `"${e.question}"` : e.sensitive ? "Sensitive session" : "Open session"}
                  </Link>
                ) : (
                  <span className="font-medium text-ink">Context findings (no session)</span>
                )}
                {e.turn_seq != null && e.turn_seq > 1 && <span className="ml-2 text-xs text-muted">turn {e.turn_seq}</span>}
              </div>
              <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
                {e.user_label && <span>{e.user_label}</span>}
                {e.client && <span className="badge">{e.client}</span>}
                {e.started_at && <span>{timeAgo(e.started_at)}</span>}
                {e.redaction !== "none" && (
                  <span className="badge" title="Evidence is redacted for your role">
                    {e.redaction === "metadata_only" ? "metadata only" : "redacted"}
                  </span>
                )}
              </div>
            </div>
            {e.signals.length > 0 && (
              <ul className="mt-1.5 space-y-1">
                {e.signals.map((sg) => (
                  <li key={sg.id} className="text-xs text-muted">
                    <span className="mr-1.5 font-mono text-ink/70">{SIGNAL_KIND_LABEL[sg.kind] ?? sg.kind}:</span>
                    {sg.message ?? "details withheld"}
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>

      {sessions.length > 3 && (
        <button type="button" className="mt-2 text-xs font-medium text-accent hover:underline" onClick={() => setShowAll((v) => !v)}>
          {showAll ? "Show fewer sessions" : `Show all ${sessions.length} sessions`}
        </button>
      )}
      {truncated && <p className="mt-1.5 text-xs text-muted">Showing the 50 most recent sessions.</p>}
    </section>
  );
}
