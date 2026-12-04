// Owner: Ebratul. Git-first remediation as a saga (R11, statement Figure 10):
//   safety chain -> open PR -> CI -> human approval -> merge -> controller sync -> verify
// with the PR's patch, the CI checks, what the controller did, the compensations that ran and the
// repository log. Everything here is read from GET /incidents/{id}/sagas; the server decides.
import type { ReactNode } from "react";
import { Badge, Banner, DiffValue, KeyValue, Mono, Panel, Timestamp, cx, type Tone } from "../../ui";
import type { CiCheck, Compensation, GitCommit, PlanAction, Saga, SagaStatus, SagaStep, SagaStepStatus } from "./api";

const STEP_LABEL: Record<string, string> = {
  safety_chain: "Safety chain",
  open_pr: "Open PR",
  ci: "CI checks",
  approval: "Human approval",
  merge: "Merge",
  sync: "Controller sync",
  verify: "Verify",
};

const SAGA_STATUS: Record<SagaStatus, { tone: Tone; label: string }> = {
  running: { tone: "info", label: "Running" },
  waiting_approval: { tone: "sev2", label: "Waiting for a named human to merge" },
  waiting_sync: { tone: "sev2", label: "Merged, waiting for the sync window" },
  verifying: { tone: "accent", label: "Merged and synced, verifying" },
  done: { tone: "ok", label: "Recovered through Git" },
  verify_failed: { tone: "sev1", label: "Merged, recovery not verified" },
  compensated: { tone: "sev3", label: "Stopped and compensated" },
};

const STEP_STATUS: Record<SagaStepStatus, { label: string; dot: string; text: string }> = {
  pending: { label: "Pending", dot: "border border-border-strong bg-surface", text: "text-text-3" },
  running: { label: "Running", dot: "border-2 border-accent bg-accent-soft", text: "text-accent" },
  waiting: { label: "Waiting", dot: "border-2 border-sev2 bg-sev2-soft", text: "text-sev2" },
  done: { label: "Done", dot: "bg-ok", text: "text-ok" },
  failed: { label: "Failed", dot: "bg-sev1", text: "text-sev1" },
  compensated: { label: "Compensated", dot: "border-2 border-sev3 bg-sev3-soft", text: "text-sev3" },
};

const COMPENSATION_LABEL: Record<string, string> = {
  resync: "Controller re-applied Git",
  revert_merge: "Revert commit on main",
  close_pr: "PR closed, branch deleted",
};

/** The saga's state in one badge (also used by the Steps table). */
export function SagaStatusBadge({ status }: { status: SagaStatus }) {
  const s = SAGA_STATUS[status] ?? { tone: "neutral" as Tone, label: status };
  return (
    <Badge tone={s.tone} variant="outline">
      {s.label}
    </Badge>
  );
}

export function SagaPanel({ sagas, action }: { sagas: Saga[]; action?: PlanAction }) {
  if (!sagas.length) return null;
  const [current, ...earlier] = [...sagas].reverse();
  return (
    <Panel
      title="Git remediation"
      description={
        <>
          The fix goes through Git, never around the controller. Saga <Mono>{current.id}</Mono>
        </>
      }
      actions={<SagaStatusBadge status={current.status} />}
    >
      <div className="flex flex-col gap-5">
        <Stepper steps={current.steps} checks={current.checks} />
        {current.status === "compensated" && (
          <Banner tone="warning" title="Stopped; completed steps were undone in reverse order">
            {current.reason}
            <Compensations items={current.compensations} />
          </Banner>
        )}
        <div className="grid gap-5 xl:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
          <div className="flex min-w-0 flex-col gap-5">
            {current.pr && <PullRequestView saga={current} action={action} />}
            <SyncView step={current.steps.find((s) => s.name === "sync")} />
          </div>
          <div className="flex min-w-0 flex-col gap-5">
            <Section title="CI checks" aside={<CiSummary checks={current.checks} />}>
              <CiChecks checks={current.checks} />
            </Section>
            {current.git_log && current.git_log.length > 0 && (
              <Section title="Repository log" aside={<span className="text-sm text-text-3">main, newest first</span>}>
                <GitLog commits={current.git_log} saga={current} action={action} />
              </Section>
            )}
          </div>
        </div>
        {earlier.length > 0 && (
          <Section title="Earlier attempts">
            <ul className="flex flex-col gap-1">
              {earlier.map((s) => (
                <li key={s.id} className="flex flex-wrap items-baseline gap-2">
                  <Mono>{s.id}</Mono>
                  <SagaStatusBadge status={s.status} />
                  {s.reason && <span className="text-text-2">{s.reason}</span>}
                </li>
              ))}
            </ul>
          </Section>
        )}
      </div>
    </Panel>
  );
}

function Section({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="min-w-0">
      <div className="mb-2 flex items-baseline justify-between gap-3 border-b border-border pb-1.5">
        <h3 className="m-0 text-sm font-semibold uppercase tracking-wide text-text-2">{title}</h3>
        {aside}
      </div>
      {children}
    </section>
  );
}

// ------------------------------------------------------------------ stepper

function stepSummary(s: SagaStep, checks: CiCheck[]): ReactNode {
  const d = s.detail ?? {};
  if (s.status === "failed" && d.error) return String(d.error);
  switch (s.name) {
    case "safety_chain":
      if (!d.verdict) return null;
      return d.holds?.length ? `held by ${d.holds.join(", ")}` : "every guard allows";
    case "open_pr":
      return d.head ? <Mono size="inherit">{d.base} → {d.head}</Mono> : null;
    case "ci": {
      if (!checks.length) return null;
      const passed = checks.filter((c) => c.ok).length;
      return `${passed} of ${checks.length} passed`;
    }
    case "approval":
      if (d.approver) return `by ${d.approver}`;
      return s.status === "waiting" ? "a named human merges" : null;
    case "merge":
      return d.merge_sha ? <Mono size="inherit">{d.merge_sha}</Mono> : null;
    case "sync":
      if (s.status === "waiting") return d.reason ?? "sync window closed";
      return d.controller ? `${d.controller}, ${d.mode}` : null;
    case "verify":
      if (s.status === "done") return "recovered";
      if (s.status === "failed") return "not recovered";
      if (s.status === "running") return "checking cause and symptom";
      return null;
  }
  return null;
}

function Stepper({ steps, checks }: { steps: SagaStep[]; checks: CiCheck[] }) {
  return (
    <div className="overflow-x-auto">
      <ol className="m-0 grid min-w-[760px] list-none grid-cols-7 p-0" aria-label="Saga steps">
        {steps.map((s, i) => {
          const st = STEP_STATUS[s.status] ?? STEP_STATUS.pending;
          const next = steps[i + 1];
          const summary = stepSummary(s, checks);
          return (
            <li key={s.name} className="relative min-w-0 pr-3">
              <div className="flex h-4 items-center" aria-hidden>
                <span className={cx("relative z-[1] h-3 w-3 shrink-0", st.dot)} style={{ borderRadius: "50%" }} />
                {next && (
                  <span
                    className={cx(
                      "ml-1 h-px flex-1",
                      s.status === "done" && next.status !== "pending" ? "bg-ok" : "bg-border",
                    )}
                  />
                )}
              </div>
              <div className="mt-2 text-sm font-medium text-text">{STEP_LABEL[s.name] ?? s.name}</div>
              <div className={cx("text-xs font-medium uppercase tracking-wide", st.text)}>{st.label}</div>
              {summary && <div className="mt-0.5 break-words text-sm text-text-2">{summary}</div>}
              {s.at && (
                <div className="mt-0.5 text-xs text-text-3">
                  <Timestamp value={s.at} />
                </div>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

// ------------------------------------------------------------------ PR, diff, CI

function PullRequestView({ saga, action }: { saga: Saga; action?: PlanAction }) {
  const pr = saga.pr!;
  const tone: Tone = pr.state === "merged" ? "accent" : pr.state === "closed" ? "sev3" : "ok";
  const protect = (action?.args?.protect as { sha: string; field: string; change_record?: string }[] | undefined) ?? [];
  return (
    <Section
      title="Pull request"
      aside={
        <Badge tone={tone} variant="outline">
          {pr.state === "merged" ? "Merged" : pr.state === "closed" ? "Closed" : "Open"}
        </Badge>
      }
    >
      <div className="mb-3 font-medium text-text">{pr.title}</div>
      <KeyValue
        items={[
          { label: "Branch", value: pr.branch, mono: true },
          { label: "Commits", value: <DiffValue before={pr.base.slice(0, 7)} after={pr.head.slice(0, 7)} />, hint: "base → head" },
          { label: "File", value: pr.path, mono: true },
          { label: "Merge commit", value: pr.merge_sha ? pr.merge_sha.slice(0, 7) : null, mono: true },
          ...(action?.args?.revert_of
            ? [{ label: "Reverts", value: String(action.args.revert_of), mono: true, hint: "field-level, not git revert" }]
            : []),
          ...(protect.length
            ? [
                {
                  label: "Kept as is",
                  value: (
                    <span className="flex flex-col">
                      {protect.map((p) => (
                        <span key={`${p.sha}-${p.field}`}>
                          <Mono>{p.sha.slice(0, 7)}</Mono> <Mono muted>{p.field}</Mono>
                          {p.change_record && <span className="text-text-2"> ({p.change_record})</span>}
                        </span>
                      ))}
                    </span>
                  ),
                  hint: "later commits on this file",
                },
              ]
            : []),
        ]}
      />
      {pr.diff && <DiffBlock diff={pr.diff} className="mt-3" />}
    </Section>
  );
}

/** A unified diff in mono, additions and removals tinted. Shared with the dry-run result. */
export function DiffBlock({ diff, className }: { diff: string; className?: string }) {
  const lines = diff.replace(/\n$/, "").split("\n");
  return (
    <pre
      aria-label="Patch"
      className={cx("m-0 overflow-x-auto rounded-sm border border-border bg-surface-2 py-1.5 font-mono text-sm leading-5", className)}
    >
      {lines.map((line, i) => {
        const meta = line.startsWith("diff --git") || line.startsWith("index ");
        const file = line.startsWith("+++") || line.startsWith("---");
        const cls = meta
          ? "text-text-3"
          : file
            ? "font-medium text-text-2"
            : line.startsWith("@@")
              ? "text-info"
              : line.startsWith("+")
                ? "bg-ok-soft text-ok"
                : line.startsWith("-")
                  ? "bg-sev1-soft text-sev1"
                  : "text-text";
        return (
          <span key={i} className={cx("block whitespace-pre px-3", cls)}>
            {line || " "}
          </span>
        );
      })}
    </pre>
  );
}

function CiSummary({ checks }: { checks: CiCheck[] }) {
  if (!checks.length) return <span className="text-sm text-text-3">Not run</span>;
  const failed = checks.filter((c) => !c.ok).length;
  return failed ? (
    <Badge tone="sev1">{failed} failed</Badge>
  ) : (
    <Badge tone="ok">All {checks.length} passed</Badge>
  );
}

function CiChecks({ checks }: { checks: CiCheck[] }) {
  if (!checks.length) return <span className="text-text-3">CI runs once the PR is open.</span>;
  return (
    <ul className="m-0 flex list-none flex-col divide-y divide-border rounded-sm border border-border p-0">
      {checks.map((c) => (
        <li key={c.name} className="grid grid-cols-[52px_minmax(0,1fr)] items-baseline gap-3 px-3 py-2">
          <Badge tone={c.ok ? "ok" : "sev1"}>{c.ok ? "Pass" : "Fail"}</Badge>
          <div className="min-w-0">
            <Mono>{c.name}</Mono>
            <div className="break-words text-sm text-text-2">{c.detail}</div>
          </div>
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------ sync, compensations, log

interface Written {
  field: string;
  before: unknown;
  after: unknown;
}

function SyncView({ step }: { step?: SagaStep }) {
  if (!step || step.status === "pending") return null;
  const d = step.detail ?? {};
  const written = (d.written as Written[] | undefined) ?? [];
  const live = (d.live as Record<string, unknown> | undefined) ?? {};
  const git = (d.git as Record<string, unknown> | undefined) ?? {};
  const fields = Array.from(new Set([...Object.keys(git), ...Object.keys(live)]));
  return (
    <Section
      title="Controller sync"
      aside={
        <span className={cx("text-sm font-medium", (STEP_STATUS[step.status] ?? STEP_STATUS.pending).text)}>
          {(STEP_STATUS[step.status] ?? STEP_STATUS.pending).label}
        </span>
      }
    >
      <KeyValue
        items={[
          { label: "Controller", value: d.controller ? `${d.controller} (${d.mode})` : null },
          { label: "Revision", value: d.revision, mono: true },
          { label: "What happened", value: d.how ?? d.reason },
        ]}
      />
      {fields.length > 0 && (
        <table className="mt-3 w-full border-separate border-spacing-0 text-sm">
          <thead>
            <tr className="text-left text-text-2">
              <th className="border-b border-border py-1 pr-3 font-medium">Field</th>
              <th className="border-b border-border py-1 pr-3 font-medium">In Git</th>
              <th className="border-b border-border py-1 font-medium">Live</th>
            </tr>
          </thead>
          <tbody>
            {fields.map((f) => {
              const w = written.find((x) => x.field === f);
              const match = String(git[f] ?? "") === String(live[f] ?? "");
              return (
                <tr key={f}>
                  <td className="py-1 pr-3 align-top">
                    <Mono muted>{f}</Mono>
                  </td>
                  <td className="py-1 pr-3 align-top">
                    <Mono>{String(git[f] ?? "")}</Mono>
                  </td>
                  <td className="py-1 align-top">
                    {w ? (
                      <DiffValue before={String(w.before ?? "")} after={String(w.after ?? "")} />
                    ) : (
                      <Mono className={match ? undefined : "text-sev2"}>{String(live[f] ?? "")}</Mono>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </Section>
  );
}

function Compensations({ items }: { items: Compensation[] }) {
  if (!items.length) return <span className="block text-text-3">Nothing had to be undone.</span>;
  return (
    <ol className="mt-2 flex list-none flex-col gap-1 p-0">
      {items.map((c, i) => (
        <li key={`${c.step}-${i}`} className="flex flex-wrap items-baseline gap-2">
          <Badge tone={c.ok ? "ok" : "sev1"}>{c.ok ? "Done" : "Failed"}</Badge>
          <Mono>{c.compensation}</Mono>
          <span className="text-text-2">
            {COMPENSATION_LABEL[c.compensation] ?? ""} (undoes {STEP_LABEL[c.step] ?? c.step})
          </span>
          {c.error && <span className="text-sev1">{c.error}</span>}
        </li>
      ))}
    </ol>
  );
}

function GitLog({ commits, saga, action }: { commits: GitCommit[]; saga: Saga; action?: PlanAction }) {
  const head = saga.pr?.head;
  const merge = saga.pr?.merge_sha;
  const kept = ((action?.args?.protect as { message?: string; change_record?: string }[] | undefined) ?? []).filter(
    (p) => p.message,
  );
  return (
    <ol className="m-0 flex list-none flex-col p-0">
      {commits.map((c) => {
        const ours = c.sha === head || (merge && c.sha.startsWith(merge));
        const keep = kept.find((p) => p.message === c.subject);
        const revertCommit = !ours && c.subject.startsWith("Revert ");
        return (
          <li key={c.sha} className="grid grid-cols-[64px_minmax(0,1fr)] gap-x-3 border-b border-border py-1.5 last:border-b-0">
            <Mono muted={!ours}>{c.short}</Mono>
            <div className="min-w-0">
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="min-w-0 break-words text-text">{c.subject}</span>
                {ours && <Badge tone="accent">{c.merge ? "merge" : "this PR"}</Badge>}
                {keep && <Badge tone="sev2">kept{keep.change_record ? ` ${keep.change_record}` : ""}</Badge>}
                {revertCommit && <Badge tone="sev3">compensation</Badge>}
              </div>
              <div className="text-xs text-text-3">
                {c.author.split("@")[0]} · <Timestamp value={c.date} />
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
