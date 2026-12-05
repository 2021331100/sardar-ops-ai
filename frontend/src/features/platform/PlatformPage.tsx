// Owner: Sagor. Platform health (R13, R17, statement §14B): instances, worker, queue, actions, API rate and
// p95, breakers, the three alerts with last fire/clear, the platform's own SLO and its latest spans.
import { Server } from "lucide-react";
import { Badge, Empty, KeyValue, Mono, PageHeader, PAGES, Panel, Skeleton, Stat, Table, Timestamp, type Column } from "../../ui";
import {
  usePlatformAlerts,
  usePlatformSpans,
  usePlatformStatus,
  type AlertDetail,
  type OwnSlo,
  type PlatformStatus,
  type SpanRow,
} from "./usePlatformStatus";

const page = PAGES.find((p) => p.path === "/platform")!;

type Instance = NonNullable<PlatformStatus["instances"]>[number];
type Breaker = NonNullable<PlatformStatus["breakers"]>[number];

const fmt = (v: number | null | undefined, unit = "", digits = 1) =>
  v === null || v === undefined ? "no data" : `${v.toFixed(digits)}${unit}`;

const instanceCols: Column<Instance>[] = [
  { id: "instance", header: "Instance", cell: (i) => <Mono>{i.instance}</Mono> },
  {
    id: "state",
    header: "State",
    cell: (i) =>
      !i.up ? <Badge tone="sev1">Down</Badge> : i.ready ? <Badge tone="ok">Ready</Badge> : <Badge tone="sev2">Not ready</Badge>,
  },
  { id: "beat", header: "Heartbeat", cell: (i) => `${i.heartbeat_age_seconds.toFixed(0)} s ago`, numeric: true },
];

const alertCols: Column<AlertDetail>[] = [
  { id: "name", header: "Alert", cell: (a) => <Mono>{a.name}</Mono>, width: 160 },
  {
    id: "state",
    header: "State",
    cell: (a) => (a.state === "firing" ? <Badge tone="sev1" variant="solid">Firing</Badge> : <Badge tone="ok">Clear</Badge>),
    width: 90,
  },
  {
    id: "def",
    header: "Condition · window · recovery",
    cell: (a) => (
      <div className="flex flex-col gap-1 py-1 text-sm">
        <span>{a.condition}</span>
        <span className="text-text-2">Window: {a.window}</span>
        <span className="text-text-2">Recovery: {a.recovery}</span>
      </div>
    ),
  },
  { id: "value", header: "Value", cell: (a) => (a.value === null ? "—" : Number.isInteger(a.value) ? a.value : a.value.toFixed(1)), numeric: true, width: 80 },
  {
    id: "last",
    header: "Last fired / cleared",
    cell: (a) => (
      <div className="flex flex-col text-sm">
        <span>{a.last_fired_at ? <Timestamp value={a.last_fired_at} /> : "never fired"}</span>
        <span className="text-text-2">{a.last_cleared_at ? <Timestamp value={a.last_cleared_at} /> : "never cleared"}</span>
      </div>
    ),
    width: 200,
  },
];

const sloCols: Column<OwnSlo>[] = [
  { id: "name", header: "SLO", cell: (s) => <Mono>{s.name}</Mono> },
  { id: "objective", header: "Objective", cell: (s) => s.objective },
  {
    id: "measured",
    header: "Measured",
    cell: (s) =>
      s.measured === null ? "no data" : s.name.includes("latency") ? `${s.measured.toFixed(1)} ms` : `${(s.measured * 100).toFixed(2)}%`,
    numeric: true,
  },
  { id: "samples", header: "Samples", cell: (s) => s.samples, numeric: true },
  {
    id: "result",
    header: "Result",
    cell: (s) =>
      s.met === null ? <Badge>Not enough data</Badge> : s.met ? <Badge tone="ok">Met</Badge> : <Badge tone="sev1">Missed</Badge>,
  },
];

const breakerCols: Column<Breaker>[] = [
  { id: "name", header: "Dependency", cell: (b) => <Mono>{b.name}</Mono> },
  { id: "state", header: "State", cell: (b) => (b.state === "closed" ? <Badge tone="ok">Closed</Badge> : <Badge tone="sev1">{b.state}</Badge>) },
  { id: "failures", header: "Failures", cell: (b) => b.failures, numeric: true },
];

const spanCols: Column<SpanRow>[] = [
  { id: "ts", header: "Time", cell: (s) => <Timestamp value={s.ts} format="time" />, width: 110 },
  { id: "name", header: "Span", cell: (s) => <Mono>{s.name}</Mono> },
  { id: "ms", header: "Duration", cell: (s) => `${s.ms.toFixed(1)} ms`, numeric: true, width: 100 },
  { id: "process", header: "Process", cell: (s) => <Mono muted>{s.process}</Mono> },
  { id: "trace", header: "Trace", cell: (s) => <Mono muted title={s.trace_id}>{s.trace_id.slice(0, 12)}</Mono>, width: 120 },
];

export default function PlatformPage() {
  const { data, isLoading } = usePlatformStatus();
  const alerts = usePlatformAlerts();
  const spans = usePlatformSpans();

  if (isLoading) return <Skeleton variant="rows" count={6} label="Loading platform status" />;
  const w = data?.worker;
  const q = data?.queue;
  const api = data?.api;

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Platform" color={page.color} icon={Server} description={page.purpose} />

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-6">
        <Stat label="Request rate" value={fmt(api?.rate_per_min_5m)} unit="/min" hint="last 5 min, both instances" />
        <Stat label="Latency p95" value={fmt(api?.p95_ms_5m)} unit="ms" hint={`p50 ${fmt(api?.p50_ms_5m, " ms")}`} />
        <Stat label="5xx" value={api?.errors_5xx_5m ?? "—"} hint="last 5 min" />
        <Stat label="Queue depth" value={q?.depth ?? "—"} hint={`oldest ${fmt(q?.oldest_age_seconds, " s", 0)}`} />
        <Stat label="Actions succeeded" value={data?.actions?.succeeded ?? "—"} hint="last 24 h" />
        <Stat label="Actions failed" value={data?.actions?.failed ?? "—"} hint={`refused ${data?.actions?.refused ?? "—"}`} />
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Panel title="API instances" description={`heartbeat every 5 s; this page from ${data?.instance ?? "—"}`} flush>
          <Table
            label="API instances"
            columns={instanceCols}
            rows={data?.instances ?? []}
            rowKey={(i) => i.instance}
            empty={<Empty title="No instance heartbeat yet" />}
          />
        </Panel>
        <Panel title="Worker and queue">
          <KeyValue
            items={[
              { label: "Worker", value: w?.alive ? <Badge tone="ok">Alive</Badge> : <Badge tone="sev1">{w?.reason ?? "Down"}</Badge> },
              {
                label: "Heartbeat",
                value: w?.heartbeat_age_seconds === undefined ? "none" : `${w.heartbeat_age_seconds.toFixed(0)} s ago`,
              },
              { label: "Instance", value: w?.instance ?? "—", mono: true },
              { label: "Dead letters", value: q?.dead_letters ?? "—", mono: true },
            ]}
          />
        </Panel>
        <Panel title="Circuit breakers" flush>
          <Table
            label="Circuit breakers"
            columns={breakerCols}
            rows={data?.breakers ?? []}
            rowKey={(b) => b.name}
            empty={<Empty title="No outbound dependency called yet" />}
          />
        </Panel>
      </div>

      <Panel title="Alerts" description="evaluated every 10 s by the worker and each API instance" flush>
        <Table
          label="Alerts"
          columns={alertCols}
          rows={alerts.data ?? []}
          rowKey={(a) => a.name}
          empty={<Empty title="Not evaluated yet" hint="Start the API or the worker." />}
        />
      </Panel>

      <Panel
        title="Own SLO"
        description={api ? `last ${api.window_minutes} min; method: ${api.own_slo[0]?.method ?? ""}` : undefined}
        flush
      >
        <Table label="Own SLO" columns={sloCols} rows={api?.own_slo ?? []} rowKey={(s) => s.name} />
      </Panel>

      <Panel title="Latest spans" description="stage.*, job.*, tool.*, llm.*, http; every process" flush>
        <Table
          label="Latest spans"
          columns={spanCols}
          rows={spans.data ?? []}
          rowKey={(s) => s.span_id}
          maxHeight={360}
          empty={<Empty title="No spans recorded yet" />}
        />
      </Panel>

      <Panel title="Adapters" description="config/adapters.yaml">
        <KeyValue items={Object.entries(data?.adapters ?? {}).map(([port, adapter]) => ({ label: port, value: adapter, mono: true }))} />
      </Panel>
    </div>
  );
}
