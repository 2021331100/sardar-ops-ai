// Owner: Milon. /slo: the run at a glance, the service table, then the selected service's
// detail, config editor and budgets.
import { useState } from "react";
import { Badge, Empty, Field, Panel, Select, SeverityBadge, Skeleton, Stat, Table, type Column } from "../../ui";
import { useRuns, useServices, useSloOverview, type SloOverview, type SloOverviewRow } from "./api";
import { BudgetsPanel } from "./BudgetsPanel";
import { ConfigEditor } from "./ConfigEditor";
import { burn, int, pct, tierBurn } from "./format";
import { ServiceDetail } from "./ServiceDetail";
import { BarList, BudgetMeter, FigureTitle } from "./viz";

const columns: Column<SloOverviewRow>[] = [
  { id: "service", header: "Service", cell: (r) => r.service, mono: true, sortValue: (r) => r.service },
  {
    id: "state",
    header: "State",
    cell: (r) => (r.severity ? <SeverityBadge severity={r.severity} /> : <Badge tone="ok" variant="dot">No incident</Badge>),
  },
  { id: "rate", header: "Requests/s", numeric: true, cell: (r) => r.request_rate.toFixed(1), sortValue: (r) => r.request_rate },
  { id: "sli", header: "SLI", numeric: true, cell: (r) => pct(r.sli, 3), sortValue: (r) => r.sli },
  { id: "objective", header: "Objective", numeric: true, cell: (r) => pct(r.objective, 2) },
  { id: "bad", header: "Bad / total", numeric: true, cell: (r) => `${int(r.bad)} / ${int(r.total)}` },
  {
    id: "budget",
    header: "Budget left",
    cell: (r) => <BudgetMeter remaining={r.budget_remaining_ratio} compact />,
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
];

/** The run in one row of figures, then error rate against the allowance for every service. */
function RunGlance({ data }: { data: SloOverview }) {
  const rows = data.services;
  const paging = rows.filter((r) => r.page);
  const worst = rows.reduce<SloOverviewRow | null>((a, r) => (!a || r.single_window_burn > a.single_window_burn ? r : a), null);
  const lowest = rows.reduce<SloOverviewRow | null>((a, r) => (!a || r.budget_remaining_ratio < a.budget_remaining_ratio ? r : a), null);
  const top = Math.max(...rows.map((r) => Math.max(r.error_rate, 1 - r.objective)), 0);

  return (
    <Panel
      title="Run at a glance"
      description={data.run ? `${data.run.id} · scenario ${data.run.scenario} · ${data.run.reading} reading` : undefined}
      tone={paging.length ? "sev1" : undefined}
    >
      <div className="grid grid-cols-2 gap-x-6 gap-y-4 md:grid-cols-5">
        <Stat label="Services measured" value={rows.length} hint={`config ${data.config_version}`} />
        <Stat
          label="Paging now"
          value={paging.length}
          tone={paging.length ? "sev1" : "ok"}
          hint={paging.map((r) => r.service).join(", ") || "no tier firing"}
        />
        <Stat
          label="Worst single-window burn"
          value={worst ? burn(worst.single_window_burn) : "—"}
          tone={worst?.page ? "sev1" : undefined}
          hint={worst?.service}
        />
        <Stat
          label="Lowest budget left"
          value={lowest ? pct(lowest.budget_remaining_ratio, 1) : "—"}
          tone={lowest && lowest.budget_remaining_ratio < 0.1 ? "sev1" : lowest && lowest.budget_remaining_ratio < 0.5 ? "sev2" : "ok"}
          hint={lowest?.service}
        />
        <Stat label="User-visible requests" value={int(rows.reduce((s, r) => s + r.total, 0))} hint="after exclusions" />
      </div>
      {rows.length > 0 && (
        <div className="mt-5 border-t border-border pt-4">
          <FigureTitle hint="bar: user-visible error rate · grey: the rate the objective allows">Error rate against allowance</FigureTitle>
          <div className="flex flex-col gap-3">
            {rows.map((r) => (
              <BarList
                key={r.service}
                max={top}
                rows={[
                  {
                    key: "err",
                    label: r.service,
                    value: r.error_rate,
                    display: `${pct(r.error_rate)} · ${burn(r.single_window_burn)}`,
                    tone: r.page ? "sev1" : r.error_rate > 1 - r.objective ? "sev2" : "ok",
                  },
                  { key: "allow", label: "", value: 1 - r.objective, display: `allows ${pct(1 - r.objective)}`, tone: "muted" },
                ]}
              />
            ))}
          </div>
        </div>
      )}
    </Panel>
  );
}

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
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0 max-w-3xl">
          <h1 className="m-0 text-lg font-semibold">SLO, error budget and burn rate</h1>
          <p className="m-0 mt-1 text-md text-text-2">
            Is the SLO really burning, or is the dashboard lying? Every figure is computed from stored observations;
            changing the config recomputes, it never re-ingests.
          </p>
        </div>
        <Field label="Run" className="w-full sm:w-80">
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

      {overview.isLoading ? (
        <Skeleton variant="rows" count={3} label="Loading run" />
      ) : (
        overview.data && overview.data.services.length > 0 && <RunGlance data={overview.data} />
      )}

      <Panel title="Services" description="Select a row for its exclusions, paths and burn ladder." flush>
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

      <BudgetsPanel />
      <ConfigEditor />
    </div>
  );
}
