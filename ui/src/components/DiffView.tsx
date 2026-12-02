import { useMemo, useState } from "react";
import { Pre } from "@/components/Code";
import { Markdown } from "@/components/Markdown";
import { GitBadge, ItemKey, ItemLink } from "@/components/ui";
import { isYamlType } from "@/lib/format";

interface DiffLine {
  kind: "hunk" | "add" | "del" | "ctx";
  oldNum?: number;
  newNum?: number;
  text: string;
}

const HUNK_RE = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$/;

function parseUnifiedDiff(
  unified: string | null | undefined,
  currentBody: string | null | undefined,
  proposedBody: string,
): { lines: DiffLine[]; adds: number; dels: number } {
  const empty = { lines: [], adds: 0, dels: 0 };
  // The server always sends a diff, against an empty body for a new item, so an
  // empty string means the body is unchanged (a metadata-only change).
  if (typeof unified === "string") {
    if (!unified.trimEnd()) return empty;
  } else {
    // No diff from the server: a new item shows its whole body as added.
    if (!proposedBody || currentBody === proposedBody) return empty;
    const bodyLines = proposedBody.split("\n");
    return {
      lines: bodyLines.map((text, idx) => ({ kind: "add", newNum: idx + 1, text })),
      adds: bodyLines.length,
      dels: 0,
    };
  }
  const raw = unified.trimEnd();

  const lines: DiffLine[] = [];
  let oldLine = 1;
  let newLine = 1;
  let adds = 0;
  let dels = 0;
  let inHunk = false;

  for (const ln of raw.split("\n")) {
    // File headers only come before the first hunk; after it, "--- x" is a deleted "-- x".
    if (!inHunk && (ln.startsWith("--- ") || ln.startsWith("+++ "))) continue;
    const hunk = HUNK_RE.exec(ln);
    if (hunk) {
      inHunk = true;
      oldLine = Number(hunk[1]);
      newLine = Number(hunk[2]);
      lines.push({ kind: "hunk", text: ln });
      continue;
    }
    if (ln.startsWith("+")) {
      adds++;
      lines.push({ kind: "add", newNum: newLine++, text: ln.slice(1) });
    } else if (ln.startsWith("-")) {
      dels++;
      lines.push({ kind: "del", oldNum: oldLine++, text: ln.slice(1) });
    } else if (ln.startsWith("\\")) {
      continue;
    } else {
      lines.push({ kind: "ctx", oldNum: oldLine++, newNum: newLine++, text: ln.startsWith(" ") ? ln.slice(1) : ln });
    }
  }

  return { lines, adds, dels };
}

export function DiffView(props: {
  fileKey: string;
  isLink?: boolean;
  itemType?: string | null;
  gitManaged?: boolean;
  unified?: string | null;
  currentBody?: string | null;
  proposedBody: string;
  additions?: number;
  deletions?: number;
  opLabel?: string;
  compactHeader?: boolean;
  meta?: Record<string, unknown> | null;
}) {
  const [mode, setMode] = useState<"diff" | "preview">("diff");

  const parsed = useMemo(
    () => parseUnifiedDiff(props.unified, props.currentBody, props.proposedBody),
    [props.unified, props.currentBody, props.proposedBody],
  );
  const adds = props.additions ?? parsed.adds;
  const dels = props.deletions ?? parsed.dels;
  const hasMeta = Boolean(props.meta && Object.keys(props.meta).length > 0);
  const useCodePreview = isYamlType(props.itemType ?? "guide") && !props.proposedBody.trimStart().startsWith("#");

  return (
    <div className="overflow-hidden rounded-lg border border-line bg-surface">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-sunken/70 px-3.5 py-1.5">
        {props.compactHeader ? (
          <div className="flex items-center gap-2 text-xs text-muted">
            <span>{mode === "diff" ? "Proposed diff" : "Rendered preview"}</span>
          </div>
        ) : (
          <div className="flex min-w-0 flex-wrap items-center gap-2 text-xs">
            {props.opLabel && <span className="font-medium text-ink">{props.opLabel}</span>}
            <span className="min-w-0 font-mono text-ink">
              {props.isLink ? <ItemLink itemKey={props.fileKey} /> : <ItemKey itemKey={props.fileKey} />}
            </span>
            {props.itemType && <span className="badge font-mono">{props.itemType}</span>}
            {props.gitManaged && <GitBadge />}
          </div>
        )}
        <div className="ml-auto flex items-center gap-3">
          {(adds > 0 || dels > 0) && (
            <span className="inline-flex items-center gap-1.5 font-mono text-xs tabular-nums" aria-label={`${adds} additions, ${dels} deletions`}>
              {adds > 0 && <span className="text-good">+{adds}</span>}
              {dels > 0 && <span className="text-bad">-{dels}</span>}
            </span>
          )}
          <div role="group" aria-label="View mode" className="inline-flex h-7 items-center rounded-md border border-line bg-bg/70 p-0.5">
            {(["diff", "preview"] as const).map((m) => (
              <button
                key={m}
                type="button"
                aria-pressed={mode === m}
                onClick={() => setMode(m)}
                className={`inline-flex h-full items-center rounded px-2 text-xs font-medium capitalize transition-colors ${
                  mode === m ? "bg-surface text-ink shadow-xs ring-1 ring-line/80" : "text-muted hover:text-ink"
                }`}
              >
                {m}
              </button>
            ))}
          </div>
        </div>
      </div>

      {mode === "diff" ? (
        parsed.lines.length === 0 ? (
          <p className="px-4 py-4 text-sm text-muted">
            No textual change.{hasMeta && " Only the metadata changes; see Metadata below."}
          </p>
        ) : (
          <div className="max-h-[28rem] overflow-auto font-mono text-[12.5px] leading-[1.55]" role="region" aria-label={`Diff for ${props.fileKey}`}>
            <table className="w-full border-collapse">
              <tbody>
                {parsed.lines.map((ln, i) => {
                  if (ln.kind === "hunk") {
                    return (
                      <tr key={i} className="bg-sunken/60 text-muted">
                        <td className="w-10 select-none border-r border-line/70 px-2 py-1 text-right text-[11px]" aria-hidden />
                        <td className="w-10 select-none border-r border-line/70 px-2 py-1 text-right text-[11px]" aria-hidden />
                        <td className="w-5 select-none px-1 py-1 text-center" aria-hidden />
                        <td className="whitespace-pre-wrap px-2.5 py-1 text-xs text-muted">{ln.text}</td>
                      </tr>
                    );
                  }
                  const rowCls =
                    ln.kind === "add"
                      ? "bg-good-soft/65 text-ink"
                      : ln.kind === "del"
                        ? "bg-bad-soft/65 text-ink"
                        : "text-ink/85";
                  const signCls = ln.kind === "add" ? "text-good font-semibold" : ln.kind === "del" ? "text-bad font-semibold" : "text-muted/50";
                  const sign = ln.kind === "add" ? "+" : ln.kind === "del" ? "-" : " ";
                  return (
                    <tr key={i} className={rowCls}>
                      <td className="w-10 select-none border-r border-line/60 px-2 py-0.5 text-right text-[11px] tabular-nums text-muted">
                        {ln.oldNum ?? ""}
                      </td>
                      <td className="w-10 select-none border-r border-line/60 px-2 py-0.5 text-right text-[11px] tabular-nums text-muted">
                        {ln.newNum ?? ""}
                      </td>
                      <td className={`w-5 select-none px-1 py-0.5 text-center ${signCls}`} aria-hidden>
                        {sign}
                      </td>
                      <td className="whitespace-pre-wrap break-words px-2.5 py-0.5 [overflow-wrap:anywhere]">
                        {ln.text || " "}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )
      ) : (
        <div className="max-h-[28rem] overflow-auto p-4">
          {useCodePreview ? <Pre>{props.proposedBody}</Pre> : <Markdown>{props.proposedBody}</Markdown>}
        </div>
      )}

      {hasMeta && (
        <details className="border-t border-line bg-sunken/40 px-3.5 py-2 text-xs">
          <summary className="cursor-pointer select-none font-medium text-muted hover:text-ink">Metadata</summary>
          <div className="mt-2">
            <Pre>{JSON.stringify(props.meta, null, 2)}</Pre>
          </div>
        </details>
      )}
    </div>
  );
}
