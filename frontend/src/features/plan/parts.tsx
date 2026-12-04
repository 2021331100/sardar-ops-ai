// Owner: Ebratul. Small pieces shared by the plan, verify, approvals and controls screens.
import { Badge, Banner, DiffValue, GuardBadge, Mono } from "../../ui";
import { errorInfo, verdictLabel, verdictTone, type ErrorInfo, type GateDecision, type PlanAction } from "./api";

/** An API error as the server wrote it: code, message and the detail (who, when, what to do). */
export function ErrorBanner({
  title,
  error,
  info,
  hint,
}: {
  title: string;
  error?: unknown;
  info?: ErrorInfo | null;
  hint?: string;
}) {
  const e = info ?? errorInfo(error);
  if (!e) return null;
  return (
    <Banner tone="danger" title={title || e.code}>
      <span className="text-text">{e.message}</span>
      {e.detail && <span className="block">{e.detail}</span>}
      {hint && <span className="block text-text-3">{hint}</span>}
    </Banner>
  );
}

interface FieldChange {
  field: string;
  from_value?: unknown;
  to_value?: unknown;
}

/** What a step changes: field-level diffs for a roll back, the arguments otherwise. */
export function ActionArgs({ action }: { action: Pick<PlanAction, "kind" | "target" | "args"> }) {
  const a = action.args ?? {};
  const fields = (a.fields as FieldChange[] | undefined) ??
    (a.field ? [{ field: String(a.field), from_value: a.from_value, to_value: a.to_value }] : []);
  if (fields.length) {
    return (
      <div className="flex flex-col gap-1">
        <Mono muted className="break-all">{String(a.object_ref ?? action.target)}</Mono>
        {fields.map((f) => (
          <div key={f.field} className="flex min-w-0 flex-wrap items-baseline gap-x-2">
            <Mono className="break-all">{f.field}</Mono>
            <DiffValue before={show(f.from_value)} after={show(f.to_value)} />
          </div>
        ))}
      </div>
    );
  }
  // `evidence` is prose the plan already shows in its banner; nested objects get their own rows.
  const entries = Object.entries(a).filter(([k]) => k !== "evidence");
  if (!entries.length) return <span className="text-text-3">No arguments</span>;
  return <ArgList entries={entries} />;
}

function ArgList({ entries }: { entries: [string, unknown][] }) {
  return (
    <dl className="m-0 grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-0.5">
      {entries.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-text-2">{k}</dt>
          <dd className="m-0 min-w-0 break-words">
            {v && typeof v === "object" && !Array.isArray(v) ? (
              <div className="border-l border-border pl-2">
                <ArgList entries={Object.entries(v as Record<string, unknown>)} />
              </div>
            ) : (
              <Mono>{show(v)}</Mono>
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
}

const show = (v: unknown) =>
  v === null || v === undefined ? "" : typeof v === "string" ? v : JSON.stringify(v);

/** The safety chain in its configured order, one line per guard. */
export function GuardChain({ gate }: { gate: GateDecision[] }) {
  if (!gate.length) return <span className="text-text-3">The safety chain has not run on this step.</span>;
  return (
    <ol className="flex flex-col divide-y divide-border rounded-sm border border-border">
      {gate.map((d, i) => (
        <li key={d.guard} className="grid grid-cols-[24px_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 px-3 py-2 md:grid-cols-[24px_210px_150px_minmax(0,1fr)]">
          <span className="text-right font-mono text-sm tabular-nums text-text-3">{i + 1}</span>
          <span>
            <GuardBadge guard={d.guard} />
          </span>
          <span>
            <Badge tone={verdictTone[d.verdict]}>{verdictLabel[d.verdict]}</Badge>
          </span>
          <span className="col-span-3 min-w-0 break-words text-text-2 md:col-span-1">{d.reason}</span>
        </li>
      ))}
    </ol>
  );
}
