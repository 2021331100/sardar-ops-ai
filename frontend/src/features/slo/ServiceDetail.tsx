// Owner: Milon. One service in one run: where the traffic went, exclusions, request vs metric
// path, the burn ladder, routes and the 72 h view.
import { Badge, Banner, KeyValue, Panel, Skeleton, Stat, Table, type Column } from "../../ui";
import { useServiceReport, type TierView, type WindowView } from "./api";
import { burn, int, pct, ratio } from "./format";
import { LongWindowPanel } from "./LongWindowPanel";
import { BarList, BurnAxis, BurnBullet, FigureTitle, Meter, SplitBar, burnAxisMax, type Segment, type VizTone } from "./viz";

type Exclusion = WindowView["exclusions"][number];

const exclusionTones: VizTone[] = ["info", "sev3", "muted"];

/** Raw requests split into what each exclusion removed, user-visible good and user-visible bad. */
function TrafficSplit({ w }: { w: WindowView }) {
  const removed = w.exclusions.filter((x) => x.enabled && x.removed > 0);
  const named = removed.reduce((s, x) => s + x.removed, 0);
  const overlap = Math.max(0, w.sli.raw_total - w.sli.total - named);
  const segments: Segment[] = [
    { key: "good", label: "User-visible good", value: w.sli.good, tone: "ok" },
    { key: "bad", label: "User-visible bad", value: w.sli.bad, tone: "sev1" },
    ...removed.map((x, i) => ({
      key: x.rule_id,
      label: `Excluded: ${x.rule_id}`,
      value: x.removed,
      tone: exclusionTones[Math.min(i, exclusionTones.length - 1)],
    })),
    ...(overlap > 0 ? [{ key: "other", label: "Excluded: other", value: overlap, tone: "muted" as VizTone }] : []),
  ];
  return (
    <div>
      <FigureTitle hint={`${int(w.sli.raw_total)} raw requests in the window`}>Where the traffic went</FigureTitle>
      <SplitBar segments={segments} label="Raw requests by outcome and exclusion" height={18} />
    </div>
  );
}

const exclusionColumns: Column<Exclusion>[] = [
  { id: "rule", header: "Rule", cell: (r) => r.rule_id, mono: true },
  { id: "enabled", header: "State", cell: (r) => <Badge tone={r.enabled ? "accent" : "neutral"}>{r.enabled ? "On" : "Off"}</Badge> },
  { id: "explanation", header: "Explanation", cell: (r) => r.explanation },
  { id: "matched", header: "Matched", numeric: true, cell: (r) => int(r.matched) },
  { id: "removed", header: "Removed", numeric: true, cell: (r) => int(r.removed), sortValue: (r) => r.removed },
  { id: "without", header: "SLI without rule", numeric: true, cell: (r) => pct(r.sli_without_rule, 3) },
];

function tierColumns(max: number): Column<TierView>[] {
  return [
    {
      id: "tier",
      header: "Tier",
      cell: (t) => (
        <div className="flex flex-col whitespace-nowrap">
          <span className="font-mono">
            {t.tier} · {t.long_window} / {t.short_window}
          </span>
          {t.action && <span className="text-sm text-text-3">{t.action}</span>}
        </div>
      ),
    },
    { id: "threshold", header: "Page at", numeric: true, cell: (t) => `${t.threshold}×` },
    {
      id: "chart",
      header: <BurnAxis max={max} />,
      width: "34%",
      cell: (t) => <BurnBullet long={t.long_burn} short={t.short_burn} threshold={t.threshold} max={max} firing={t.firing} />,
    },
    { id: "long", header: "Long burn", numeric: true, cell: (t) => burn(t.long_burn) },
    { id: "short", header: "Short burn", numeric: true, cell: (t) => burn(t.short_burn) },
    {
      id: "firing",
      header: "State",
      cell: (t) => (t.firing ? <Badge tone="sev1" variant="solid">Firing</Badge> : <Badge tone="neutral">Below</Badge>),
    },
    { id: "assumption", header: "Long-window data", cell: (t) => <span className="text-text-2">{t.assumption ?? "covered by data"}</span> },
  ];
}

function BurnLadder({ w }: { w: WindowView }) {
  const max = burnAxisMax(
    w.tiers.flatMap((t) => [t.long_burn, t.short_burn]),
    w.tiers.map((t) => t.threshold),
  );
  return (
    <Panel title="Multi-window burn ladder" description="Pages only when long AND short cross the threshold" tone={w.sli.page ? "sev1" : undefined} flush>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1 border-b border-border px-4 py-2 text-sm text-text-2">
        <span className="inline-flex items-center gap-1.5"><span className="inline-block h-2 w-4 rounded-sm bg-accent" aria-hidden />Long window</span>
        <span className="inline-flex items-center gap-1.5"><span className="inline-block h-1 w-4 rounded-sm bg-text-2" aria-hidden />Short window</span>
        <span className="inline-flex items-center gap-1.5"><span className="inline-block h-3 w-0.5 bg-sev1" aria-hidden />Page threshold</span>
        <span className="text-text-3">Log scale. Long-window assumption: {w.long_window_assumption}.</span>
      </div>
      <Table columns={tierColumns(max)} rows={w.tiers} rowKey={(t) => String(t.tier)} label="Burn ladder tiers" />
    </Panel>
  );
}

function PathCompare({ w, source }: { w: WindowView; source: string }) {
  const m = w.metric_sli;
  const allowance = 1 - w.sli.objective;
  const top = Math.max(w.sli.error_rate, w.sli.raw_error_rate, m?.error_rate ?? 0, allowance);
  return (
    <Panel
      title="Request path and metric path"
      description="The same indicator, counted two ways"
      actions={
        w.paths_agree === null ? (
          <Badge tone="neutral">Metric path unavailable</Badge>
        ) : w.paths_agree ? (
          <Badge tone="ok" variant="dot">Paths agree</Badge>
        ) : (
          <Badge tone="sev2" variant="dot">Paths disagree</Badge>
        )
      }
    >
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
        <div className="lg:col-span-3">
          <FigureTitle hint="the raw rate includes excluded traffic">Error rate by source</FigureTitle>
          <BarList
            max={top}
            labelWidth="sm:w-44"
            valueWidth="sm:w-20"
            rows={[
              { key: "req", label: "Request path", value: w.sli.error_rate, display: pct(w.sli.error_rate), tone: w.sli.page ? "sev1" : "accent" },
              ...(m ? [{ key: "met", label: "Metric path", value: m.error_rate, display: pct(m.error_rate), tone: (m.page ? "sev1" : "accent") as VizTone }] : []),
              { key: "raw", label: "Raw, no exclusions", value: w.sli.raw_error_rate, display: pct(w.sli.raw_error_rate), tone: "muted" },
              { key: "allow", label: "Objective allows", value: allowance, display: pct(allowance), tone: "ok" },
            ]}
          />
          <p className="m-0 mt-3 text-sm text-text-3">Metric series: {source}.</p>
        </div>
        <div className="flex flex-col gap-4 lg:col-span-2">
          <KeyValue
            items={[
              { label: "Request path bad / total", value: ratio(w.sli.bad, w.sli.total), mono: true },
              { label: "Request path SLI", value: pct(w.sli.sli, 3), mono: true },
              { label: "Metric path bad / total", value: m ? ratio(m.bad, m.total) : "—", mono: true },
              { label: "Metric path SLI", value: m ? pct(m.sli, 3) : "—", mono: true },
              { label: "Raw bad / total", value: ratio(w.sli.raw_bad, w.sli.raw_total), mono: true },
              { label: "Series used", value: m ? `${m.evidence.length} series` : "—", hint: m?.evidence.map((e) => e.id).join(", ") },
            ]}
          />
        </div>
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
  const allowance = w ? 1 - w.sli.objective : 0;
  return (
    <div className="flex flex-col gap-5">
      {w && (
        <>
          {r.metrics_served_by.startsWith("fixture (failover") && (
            <Banner tone="warning" title="Metrics port degraded: serving the replayed store">{r.metrics_served_by}</Banner>
          )}
          {w.warnings.map((text) => (
            <Banner key={text} tone="warning" title={text} />
          ))}
          <Panel
            title={<span className="font-mono">{service}</span>}
            description={`${r.run_id} · scenario ${r.scenario}`}
            tone={w.sli.page ? "sev1" : w.anomaly ? "sev2" : "ok"}
            actions={
              w.sli.page ? <Badge tone="sev1" variant="solid">Paging</Badge> : w.anomaly ? <Badge tone="sev2">{w.anomaly.kind}</Badge> : <Badge tone="ok" variant="dot">Not paging</Badge>
            }
          >
            <p className="m-0 mb-4 text-md text-text-2">{w.reason}</p>
            <div className="grid grid-cols-2 gap-x-6 gap-y-4 md:grid-cols-5">
              <Stat label="User-visible bad / total" value={ratio(w.sli.bad, w.sli.total)} />
              <Stat
                label="Error rate"
                value={pct(w.sli.error_rate)}
                tone={w.sli.error_rate > allowance ? (w.sli.page ? "sev1" : "sev2") : "ok"}
                hint={`objective allows ${pct(allowance)}`}
              />
              <Stat label="Single-window burn" value={burn(w.sli.single_window_burn)} tone={w.sli.page ? "sev1" : undefined} hint="5-minute window only" />
              <Stat label="Budget consumed" value={int(w.budget.consumed)} unit={`of ${int(w.budget.total)}`} hint={`${w.sli.window_days}-day budget`} />
              <Stat label="Budget left" value={pct(w.budget.remaining_ratio, 1)} tone={w.budget.remaining_ratio < 0.1 ? "sev1" : w.budget.remaining_ratio < 0.5 ? "sev2" : "ok"} />
            </div>
            <div className="mt-4">
              <Meter
                value={w.budget.remaining_ratio}
                tone={w.budget.remaining_ratio < 0.1 ? "sev1" : w.budget.remaining_ratio < 0.5 ? "sev2" : "ok"}
                label={`Budget left ${pct(w.budget.remaining_ratio, 1)}`}
                height={8}
              />
              <div className="mt-1 flex justify-between text-sm text-text-3">
                <span>{pct(w.budget.consumed_ratio, 1)} of the budget used by this window</span>
                <span className="font-mono tabular-nums">{int(w.budget.expected_requests)} expected requests in {w.sli.window_days} days</span>
              </div>
            </div>
            <div className="mt-5 border-t border-border pt-4">
              <TrafficSplit w={w} />
            </div>
          </Panel>

          <BurnLadder w={w} />

          <Panel title="Exclusions" description="What each rule removed, and the SLI if that rule alone were off" flush>
            <Table columns={exclusionColumns} rows={w.exclusions} rowKey={(x) => x.rule_id} label="Exclusion rules" />
          </Panel>

          <PathCompare w={w} source={`${r.metrics_port} (served by ${r.metrics_served_by})`} />

          {w.routes.length > 0 && (
            <Panel title="Routes" description="User-visible error rate per route; red is above the allowance">
              <BarList
                labelWidth="sm:w-64"
                valueWidth="sm:w-56"
                rows={[...w.routes]
                  .sort((a, b) => b.error_rate - a.error_rate)
                  .map((x) => ({
                    key: x.route,
                    label: x.route,
                    value: x.error_rate,
                    display: `${pct(x.error_rate)} · ${int(x.bad)} / ${int(x.total)}`,
                    tone: x.error_rate > allowance ? "sev1" : "ok",
                  }))}
              />
            </Panel>
          )}
        </>
      )}
      {r.long_window && <LongWindowPanel data={r.long_window} />}
    </div>
  );
}
