/** Renders the API's unified diff text with +/- colouring. */
export function UnifiedDiff({ text, empty = "No textual change." }: { text: string; empty?: string }) {
  if (!text.trim()) return <p className="text-sm text-muted">{empty}</p>;
  return (
    <pre className="max-h-80 overflow-auto rounded border border-line bg-surface text-xs leading-5">
      {text.split("\n").map((ln, i) => {
        const cls =
          ln.startsWith("+++") || ln.startsWith("---")
            ? "text-muted"
            : ln.startsWith("+")
              ? "bg-good-soft text-good"
              : ln.startsWith("-")
                ? "bg-bad-soft text-bad"
                : ln.startsWith("@@")
                  ? "text-accent"
                  : "";
        return (
          <div key={i} className={`whitespace-pre-wrap px-2.5 ${cls}`}>
            {ln || " "}
          </div>
        );
      })}
    </pre>
  );
}

export function DiffStat({ add, del }: { add: number; del: number }) {
  if (add === 0 && del === 0) return <span className="mono text-xs tabular-nums text-muted">0</span>;
  return (
    <span className="inline-flex items-center gap-1.5 mono text-xs tabular-nums">
      {add > 0 && <span className="text-good">+{add}</span>}
      {del > 0 && <span className="text-bad">-{del}</span>}
    </span>
  );
}
