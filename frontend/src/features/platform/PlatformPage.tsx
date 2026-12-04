// Owner: Sagor. Platform health (R13, R17, statement §14B): instances, worker, queue, actions, API rate and
// p95, breakers, the three alerts with last fire/clear, the platform's own SLO and its latest spans.
// Plain token-styled markup until Ebratul's src/ui lands on main; swap to Table/Badge/Panel then.
import type { ReactNode } from "react";
import {
  usePlatformAlerts,
  usePlatformSpans,
  usePlatformStatus,
  type AlertDetail,
  type OwnSlo,
} from "./usePlatformStatus";

const BST = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Dhaka",
  year: "numeric",
  month: "short",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

function bst(ts: string | null | undefined): string {
  return ts ? `${BST.format(new Date(ts))} BST` : "never";
}

function num(v: number | null | undefined, unit = "", digits = 1): string {
  return v === null || v === undefined ? "no data" : `${v.toFixed(digits)}${unit}`;
}

function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="rounded-md border border-border bg-surface">
      <header className="flex items-baseline justify-between border-b border-border px-4 py-2">
        <h2 className="text-md font-semibold">{title}</h2>
        {note && <span className="text-xs text-text-3">{note}</span>}
      </header>
      {children}
    </section>
  );
}

function State({ tone, children }: { tone: "ok" | "bad" | "warn" | "muted"; children: ReactNode }) {
  const cls = {
    ok: "border-ok text-ok bg-ok-soft",
    bad: "border-sev1 text-sev1 bg-sev1-soft",
    warn: "border-sev2 text-sev2 bg-sev2-soft",
    muted: "border-border text-text-2 bg-surface-2",
  }[tone];
  return <span className={`inline-block rounded border px-1.5 text-xs font-medium ${cls}`}>{children}</span>;
}

function Th({ children }: { children: ReactNode }) {
  return <th className="h-8 px-4 text-left text-xs font-medium text-text-2">{children}</th>;
}

function Td({ children, mono }: { children: ReactNode; mono?: boolean }) {
  return <td className={`h-8 px-4 ${mono ? "font-mono" : ""}`}>{children}</td>;
}

function KV({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-1 px-4 py-3">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-text-2">{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

function SloRow({ s }: { s: OwnSlo }) {
  const unit = s.name.includes("latency") ? " ms" : "";
  const measured = s.measured === null ? "no data" : unit ? `${s.measured.toFixed(1)}${unit}` : `${(s.measured * 100).toFixed(2)}%`;
  return (
    <tr className="border-t border-border align-top">
      <Td mono>{s.name}</Td>
      <Td>{s.objective}</Td>
      <Td mono>{measured}</Td>
      <Td mono>{s.samples}</Td>
      <Td>
        {s.met === null ? <State tone="muted">Not enough data</State> : s.met ? <State tone="ok">Met</State> : <State tone="bad">Missed</State>}
      </Td>
      <td className="px-4 py-1 text-xs text-text-3">{s.method}</td>
    </tr>
  );
}

function AlertRow({ a }: { a: AlertDetail }) {
  return (
    <tr className="border-t border-border align-top">
      <Td mono>{a.name}</Td>
      <Td>{a.state === "firing" ? <State tone="bad">Firing</State> : <State tone="ok">Clear</State>}</Td>
      <td className="max-w-md px-4 py-1 text-xs">
        <div><span className="text-text-3">Condition: </span>{a.condition}</div>
        <div><span className="text-text-3">Window: </span>{a.window}</div>
        <div><span className="text-text-3">Recovery: </span>{a.recovery}</div>
      </td>
      <Td mono>{a.value === null ? "-" : a.value}</Td>
      <td className="px-4 py-1 text-xs">
        <div>Fired: {bst(a.last_fired_at)}</div>
        <div>Cleared: {bst(a.last_cleared_at)}</div>
        <div className="text-text-3">Evaluated: {bst(a.evaluated_at)}</div>
      </td>
      <td className="px-4 py-1 text-xs">
        {a.history.length === 0 ? (
          <span className="text-text-3">No changes yet</span>
        ) : (
          a.history.slice(-4).map((h) => (
            <div key={h.id} className="font-mono">
              {h.type === "alert_fired" ? "fired" : "cleared"} {bst(h.ts)}
            </div>
          ))
        )}
      </td>
    </tr>
  );
}

export default function PlatformPage() {
  const { data } = usePlatformStatus();
  const alerts = usePlatformAlerts();
  const spans = usePlatformSpans();
  const w = data?.worker;
  const q = data?.queue;

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-lg font-semibold">Platform</h1>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Section title="API instances" note="heartbeat every 5 s, stale after 15 s">
          <table className="w-full">
            <thead>
              <tr>
                <Th>Instance</Th>
                <Th>State</Th>
                <Th>Heartbeat</Th>
              </tr>
            </thead>
            <tbody>
              {(data?.instances ?? []).map((i) => (
                <tr key={i.instance} className="border-t border-border">
                  <Td mono>{i.instance}</Td>
                  <Td>
                    {!i.up ? <State tone="bad">Down</State> : i.ready ? <State tone="ok">Ready</State> : <State tone="warn">Not ready</State>}
                  </Td>
                  <Td mono>{i.heartbeat_age_seconds.toFixed(0)} s ago</Td>
                </tr>
              ))}
              {(data?.instances ?? []).length === 0 && (
                <tr>
                  <td colSpan={3} className="px-4 py-2 text-text-3">No instance heartbeat yet</td>
                </tr>
              )}
            </tbody>
          </table>
          <p className="border-t border-border px-4 py-2 text-xs text-text-3">This page was served by {data?.instance ?? "-"}</p>
        </Section>

        <Section title="Worker and queue">
          <KV
            rows={[
              ["Worker", w?.alive ? <State tone="ok">Alive</State> : <State tone="bad">{w?.reason ?? "Down"}</State>],
              ["Heartbeat", w?.heartbeat_age_seconds === undefined ? "none" : `${w.heartbeat_age_seconds.toFixed(0)} s ago`],
              ["Queue depth", <span className="font-mono">{q?.depth ?? "-"}</span>],
              ["Oldest job", <span className="font-mono">{num(q?.oldest_age_seconds, " s", 0)}</span>],
              ["Dead letters", <span className="font-mono">{q?.dead_letters ?? "-"}</span>],
            ]}
          />
        </Section>

        <Section title="Actions and API" note="actions: last 24 h; API: last 5 min, both instances">
          <KV
            rows={[
              ["Actions succeeded", <span className="font-mono">{data?.actions?.succeeded ?? "-"}</span>],
              ["Actions failed", <span className="font-mono">{data?.actions?.failed ?? "-"}</span>],
              ["Actions refused", <span className="font-mono">{data?.actions?.refused ?? "-"}</span>],
              ["Request rate", <span className="font-mono">{num(data?.api?.rate_per_min_5m, " /min")}</span>],
              ["5xx", <span className="font-mono">{data?.api?.errors_5xx_5m ?? "-"}</span>],
              ["Latency p50 / p95", <span className="font-mono">{num(data?.api?.p50_ms_5m, " ms")} / {num(data?.api?.p95_ms_5m, " ms")}</span>],
            ]}
          />
        </Section>
      </div>

      <Section title="Alerts" note="evaluated every 10 s by the worker and each API instance">
        <table className="w-full">
          <thead>
            <tr>
              <Th>Alert</Th>
              <Th>State</Th>
              <Th>Definition</Th>
              <Th>Value</Th>
              <Th>Last change</Th>
              <Th>History</Th>
            </tr>
          </thead>
          <tbody>
            {(alerts.data ?? []).map((a) => (
              <AlertRow key={a.name} a={a} />
            ))}
            {alerts.data?.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-2 text-text-3">Not evaluated yet. Start the API or the worker.</td>
              </tr>
            )}
          </tbody>
        </table>
      </Section>

      <Section title="Own SLO" note={data?.api ? `window: last ${data.api.window_minutes} min` : undefined}>
        <table className="w-full">
          <thead>
            <tr>
              <Th>SLO</Th>
              <Th>Objective</Th>
              <Th>Measured</Th>
              <Th>Samples</Th>
              <Th>Result</Th>
              <Th>Method</Th>
            </tr>
          </thead>
          <tbody>
            {(data?.api?.own_slo ?? []).map((s) => (
              <SloRow key={s.name} s={s} />
            ))}
          </tbody>
        </table>
      </Section>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Section title="Circuit breakers">
          <table className="w-full">
            <tbody>
              {(data?.breakers ?? []).map((b) => (
                <tr key={b.name} className="border-t border-border first:border-0">
                  <Td mono>{b.name}</Td>
                  <Td>{b.state === "closed" ? <State tone="ok">Closed</State> : <State tone="bad">{b.state}</State>}</Td>
                  <Td mono>{b.failures} failures</Td>
                </tr>
              ))}
              {(data?.breakers ?? []).length === 0 && (
                <tr>
                  <td className="px-4 py-2 text-text-3">No outbound dependency called yet</td>
                </tr>
              )}
            </tbody>
          </table>
        </Section>

        <div className="lg:col-span-2">
          <Section title="Latest spans" note="stage.*, job.*, tool.*, llm.*, http; all processes">
            <table className="w-full">
              <thead>
                <tr>
                  <Th>Time</Th>
                  <Th>Span</Th>
                  <Th>Duration</Th>
                  <Th>Process</Th>
                  <Th>Trace</Th>
                </tr>
              </thead>
              <tbody>
                {(spans.data ?? []).map((s) => (
                  <tr key={s.span_id} className="border-t border-border">
                    <Td mono>{bst(s.ts).replace(" BST", "")}</Td>
                    <Td mono>{s.name}</Td>
                    <Td mono>{s.ms.toFixed(1)} ms</Td>
                    <Td mono>{s.process}</Td>
                    <Td mono>{s.trace_id.slice(0, 12)}</Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
        </div>
      </div>

      <Section title="Adapters" note="config/adapters.yaml">
        <table className="w-full">
          <tbody>
            {Object.entries(data?.adapters ?? {}).map(([port, adapter]) => (
              <tr key={port} className="h-8 border-t border-border first:border-0">
                <td className="px-4 text-text-2">{port}</td>
                <td className="px-4 font-mono">{adapter}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>
    </div>
  );
}
