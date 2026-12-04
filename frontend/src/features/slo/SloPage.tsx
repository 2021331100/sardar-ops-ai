// Owner: Milon. /slo: service table, then the selected service's detail, config editor and budgets.
import { useState } from "react";
import { Badge, Empty, Field, Panel, Select, SeverityBadge, Skeleton, Table, type Column } from "../../ui";
import { useRuns, useServices, useSloOverview, type SloOverviewRow } from "./api";
import { BudgetsPanel } from "./BudgetsPanel";
import { ConfigEditor } from "./ConfigEditor";
import { burn, int, pct, tierBurn } from "./format";
import { ServiceDetail } from "./ServiceDetail";

const columns: Column<SloOverviewRow>[] = [
  { id: "service", header: "Service", cell: (r) => r.service, mono: true, sortValue: (r) => r.service },
  { id: "rate", header: "Requests/s", numeric: true, cell: (r) => r.request_rate.toFixed(1), sortValue: (r) => r.request_rate },
  { id: "sli", header: "SLI", numeric: true, cell: (r) => pct(r.sli, 3), sortValue: (r) => r.sli },
  { id: "objective", header: "Objective", numeric: true, cell: (r) => pct(r.objective, 2) },
  { id: "bad", header: "Bad / total", numeric: true, cell: (r) => `${int(r.bad)} / ${int(r.total)}` },
  {
    id: "budget",
    header: "Budget left",
    numeric: true,
    cell: (r) => pct(r.budget_remaining_ratio, 1),
    sortValue: (r) => r.budget_remaining_ratio,
  },
  { id: "single", header: "Single window", numeric: true, cell: (r) => burn(r.single_window_burn), sortValue: (r) => r.single_window_burn },
  {
    id: "tiers",
    header: "Burn per tier (long / short)",
    cell: (r) => (
      <div className="flex flex-wrap gap-1">
        {r.tiers.map((t) => (
          <Badge key={t.tier} tone={t.firing ? "sev1" : "neutral"} variant={t.firing ? "solid" : "outline"} mono
            title={t.assumption ?? `tier ${t.tier}: page at ${t.threshold}×`}>
            {tierBurn(t)}
          </Badge>
        ))}
      </div>
    ),
  },
  {
    id: "state",
    header: "State",
    cell: (r) => (r.severity ? <SeverityBadge severity={r.severity} /> : <Badge tone="ok">No incident</Badge>),
  },
];

export default function SloPage() {
  const runs = useRuns();
  const [runId, setRunId] = useState<string>("");
  const overview = useSloOverview(runId || undefined);
  const [service, setService] = useState<string | undefined>();
  const rows = overview.data?.services ?? [];
  const selected = service ?? rows[0]?.service;
  const activeRun = runId || overview.data?.run?.id || runs.data?.[0]?.id;
  // no five-minute rows (a Part II run): report on the edge service the SLO config names
  const services = useServices();
  const edgeService = services.data?.find((s) => s.edge_path)?.service ?? services.data?.[0]?.service;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold">SLO, error budget and burn rate</h1>
          <p className="text-text-2">
            Every figure is computed from stored observations with config {overview.data?.config_version ?? "…"}; changing
            the config recomputes, it never re-ingests.
          </p>
        </div>
        <Field label="Run" className="w-80">
          <Select
            value={runId}
            onChange={(e) => {
              setRunId(e.target.value);
              setService(undefined);
            }}
            options={[
              { value: "", label: "Newest five-minute run" },
              ...(runs.data ?? []).map((r) => ({ value: r.id, label: `${r.id} · ${r.scenario} · ${r.reading}${r.seed !== null ? ` · seed ${r.seed}` : ""}` })),
            ]}
          />
        </Field>
      </div>

      <Panel
        title="Services"
        description={overview.data?.run ? `${overview.data.run.id}: scenario ${overview.data.run.scenario}, ${overview.data.run.title}` : undefined}
        flush
      >
        {overview.isLoading ? (
          <Skeleton variant="rows" count={2} label="Loading services" />
        ) : (
          <Table
            columns={columns}
            rows={rows}
            rowKey={(r) => r.service}
            onRowClick={(r) => setService(r.service)}
            selectedKey={selected}
            label="Services with an SLO"
            empty={<Empty title="No five-minute run yet" hint="Replay a scenario from the Scenarios page, then come back." />}
          />
        )}
      </Panel>

      {selected && activeRun && <ServiceDetail service={selected} runId={activeRun} />}
      {!rows.length && activeRun && edgeService && <ServiceDetail service={edgeService} runId={activeRun} />}

      <ConfigEditor />
      <BudgetsPanel />
    </div>
  );
}
