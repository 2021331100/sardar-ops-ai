// Owner: Milon. One service in one run: exclusions, request vs metric path, burn ladder, 72 h view.
import { Badge, Banner, KeyValue, Panel, Skeleton, Stat, Table, type Column } from "../../ui";
import { useServiceReport, type TierView, type WindowView } from "./api";
import { burn, int, pct, ratio } from "./format";
import { LongWindowPanel } from "./LongWindowPanel";

type Exclusion = WindowView["exclusions"][number];

const exclusionColumns: Column<Exclusion>[] = [
  { id: "rule", header: "Rule", cell: (r) => r.rule_id, mono: true },
  { id: "enabled", header: "State", cell: (r) => <Badge tone={r.enabled ? "accent" : "neutral"}>{r.enabled ? "On" : "Off"}</Badge> },
  { id: "explanation", header: "Explanation", cell: (r) => r.explanation },
  { id: "matched", header: "Matched", numeric: true, cell: (r) => int(r.matched) },
  { id: "removed", header: "Removed", numeric: true, cell: (r) => int(r.removed), sortValue: (r) => r.removed },
  { id: "without", header: "SLI without rule", numeric: true, cell: (r) => pct(r.sli_without_rule, 3) },
];

const tierColumns: Column<TierView>[] = [
  { id: "tier", header: "Tier", numeric: true, cell: (t) => t.tier },
  { id: "windows", header: "Long / short", cell: (t) => `${t.long_window} / ${t.short_window}`, mono: true },
  { id: "threshold", header: "Page at", numeric: true, cell: (t) => `${t.threshold}×` },
  { id: "long", header: "Long burn", numeric: true, cell: (t) => burn(t.long_burn) },
  { id: "short", header: "Short burn", numeric: true, cell: (t) => burn(t.short_burn) },
  { id: "action", header: "Action", cell: (t) => t.action ?? "—" },
  {
    id: "firing",
    header: "State",
    cell: (t) => (t.firing ? <Badge tone="sev1" variant="solid">Firing</Badge> : <Badge tone="neutral">Below</Badge>),
  },
  { id: "assumption", header: "Long-window data", cell: (t) => <span className="text-text-2">{t.assumption ?? "covered by data"}</span> },
];

function PathCompare({ w, source }: { w: WindowView; source: string }) {
  const m = w.metric_sli;
  return (
    <Panel
      title="Request path and metric path"
      description={`The same user-visible indicator counted from request records and from edge metric series. Metric series: ${source}.`}
      actions={
        w.paths_agree === null ? (
          <Badge tone="neutral">Metric path unavailable</Badge>
        ) : w.paths_agree ? (
          <Badge tone="ok">Paths agree</Badge>
        ) : (
          <Badge tone="sev2">Paths disagree</Badge>
        )
      }
    >
      <div className="grid grid-cols-2 gap-4">
        <KeyValue
          items={[
            { label: "Request path bad / total", value: ratio(w.sli.bad, w.sli.total), mono: true },
            { label: "Request path SLI", value: pct(w.sli.sli, 3), mono: true },
            { label: "Raw (no exclusions)", value: `${ratio(w.sli.raw_bad, w.sli.raw_total)} · ${pct(w.sli.raw_error_rate)}`, mono: true },
          ]}
        />
        <KeyValue
          items={[
            { label: "Metric path bad / total", value: m ? ratio(m.bad, m.total) : "—", mono: true },
            { label: "Metric path SLI", value: m ? pct(m.sli, 3) : "—", mono: true },
            { label: "Series used", value: m ? `${m.evidence.length} series` : "—", hint: m?.evidence.map((e) => e.id).join(", ") },
          ]}
        />
      </div>
    </Panel>
  );
}

export function ServiceDetail({ service, runId }: { service: string; runId: string }) {
  const report = useServiceReport(service, runId);
  if (report.isLoading) return <Skeleton variant="rows" count={4} label="Loading report" />;
  if (report.isError || !report.data) {
    return <Banner tone="warning" title="Report unavailable">{(report.error as Error | null)?.message ?? "No data for this run."}</Banner>;
  }
  const r = report.data;
  const w = r.window;
  return (
    <div className="flex flex-col gap-4">
      {w && (
        <>
          {r.metrics_served_by.startsWith("fixture (failover") && (
            <Banner tone="warning" title="Metrics port degraded: serving the replayed store">{r.metrics_served_by}</Banner>
          )}
          {w.warnings.map((text) => (
            <Banner key={text} tone="warning" title={text} />
          ))}
          <Panel title={`${service} in ${r.run_id}`} description={w.reason}>
            <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
              <Stat label="User-visible bad / total" value={ratio(w.sli.bad, w.sli.total)} />
              <Stat label="Error rate" value={pct(w.sli.error_rate)} hint={`objective ${pct(w.sli.objective, 2)}`} />
              <Stat label="Single-window burn" value={burn(w.sli.single_window_burn)} hint="5-minute window only" />
              <Stat
                label="Budget consumed"
                value={int(w.budget.consumed)}
                unit={`of ${int(w.budget.total)}`}
                hint={`${pct(w.budget.consumed_ratio, 1)} of the ${w.sli.window_days}-day budget`}
              />
              <Stat label="Paging" value={w.sli.page ? "Yes" : "No"} deltaTone={w.sli.page ? "bad" : "neutral"} />
            </div>
          </Panel>
          <Panel title="Exclusions" description="What each rule removed, and the indicator if only that rule were toggled." flush>
            <Table columns={exclusionColumns} rows={w.exclusions} rowKey={(x) => x.rule_id} label="Exclusion rules" />
          </Panel>
          <PathCompare w={w} source={`${r.metrics_port} (served by ${r.metrics_served_by})`} />
          <Panel
            title="Multi-window burn ladder"
            description={`Long AND short window must both cross the threshold. Long-window assumption: ${w.long_window_assumption}.`}
            flush
          >
            <Table columns={tierColumns} rows={w.tiers} rowKey={(t) => String(t.tier)} label="Burn ladder tiers" />
          </Panel>
          {w.routes.length > 0 && (
            <Panel title="Routes" flush>
              <Table
                columns={[
                  { id: "route", header: "Route", cell: (x) => x.route, mono: true },
                  { id: "total", header: "User-visible", numeric: true, cell: (x) => int(x.total) },
                  { id: "bad", header: "Failed", numeric: true, cell: (x) => int(x.bad), sortValue: (x) => x.bad },
                  { id: "rate", header: "Error rate", numeric: true, cell: (x) => pct(x.error_rate) },
                ]}
                rows={w.routes}
                rowKey={(x) => x.route}
                label="Routes"
              />
            </Panel>
          )}
        </>
      )}
      {r.long_window && <LongWindowPanel data={r.long_window} />}
    </div>
  );
}
