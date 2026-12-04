// Owner: Milon. R8: 72 h counters - burn chart per indicator, scrape gaps, counter resets,
// occurrences vs timeslices side by side, per-merchant and per-route breakdown.
import { Badge, BurnChart, Panel, Stat, Table, Timestamp, type Column } from "../../ui";
import { SliTimeline } from "./charts";
import type { LongIndicator, LongResult, ServiceReport } from "./api";
import { burn, int, pct } from "./format";
import { BarList, FigureTitle } from "./viz";

type LongData = NonNullable<ServiceReport["long_window"]>;

function viewCell(r: LongResult, method: string) {
  const v = r.views[method];
  return v ? `${pct(v.sli, 3)} · ${pct(v.consumed_ratio, 0)} used` : "—";
}

const groupColumns: Column<LongResult>[] = [
  { id: "group", header: "Group", cell: (r) => r.group ?? "aggregate", mono: true },
  {
    id: "state",
    header: "State",
    cell: (r) =>
      r.no_data ? (
        <Badge tone="sev3">No data</Badge>
      ) : r.page ? (
        <Badge tone="sev1" variant="solid">Paging</Badge>
      ) : r.tiers.some((t) => t.low_traffic) ? (
        <Badge tone="neutral">Insufficient traffic</Badge>
      ) : (
        <Badge tone="ok">Healthy</Badge>
      ),
    sortValue: (r) => (r.page ? 0 : 1),
  },
  { id: "occ", header: "Occurrences", numeric: true, cell: (r) => viewCell(r, "occurrences") },
  { id: "ts", header: "Timeslices", numeric: true, cell: (r) => viewCell(r, "timeslices") },
  {
    id: "fast",
    header: "Tier 1 long / short",
    numeric: true,
    cell: (r) => (r.tiers[0] ? `${burn(r.tiers[0].long_burn)} / ${burn(r.tiers[0].short_burn)}` : "—"),
  },
  { id: "notes", header: "Notes", cell: (r) => <span className="text-text-2">{r.notes.join("; ") || "—"}</span> },
];

/** Per-group error rate, worst first: the one failing merchant stands out against a healthy aggregate. */
function GroupBars({ ind }: { ind: LongIndicator }) {
  const allowance = 1 - ind.objective;
  const groups = ind.results
    .filter((r) => r.group !== null)
    .map((r) => {
      const v = r.views[r.method] ?? Object.values(r.views)[0];
      return { r, err: v ? 1 - v.sli : 0 };
    })
    .sort((a, b) => b.err - a.err);
  const shown = groups.slice(0, 12);
  return (
    <div>
      <FigureTitle hint={groups.length > shown.length ? `worst ${shown.length} of ${groups.length}` : undefined}>
        Error rate by {ind.group_by}
      </FigureTitle>
      <BarList
        rows={shown.map(({ r, err }) => ({
          key: r.group!,
          label: r.group!,
          value: err,
          display: pct(err, 2),
          tone: r.no_data ? "sev3" : r.page ? "sev1" : err > allowance ? "sev2" : "ok",
          hint: r.no_data ? "no data" : r.page ? "paging" : r.tiers.some((t) => t.low_traffic) ? "insufficient traffic" : undefined,
        }))}
      />
    </div>
  );
}

function Indicator({ ind, data }: { ind: LongIndicator; data: LongData }) {
  const first = ind.chart.find((p) => p.threshold !== null);
  const pointTime = (i: number | null) =>
    i === null ? null : new Date(new Date(data.start).getTime() + (i + 1) * data.step_seconds * 1000).toISOString();
  return (
    <Panel
      title={`${ind.id} (${ind.kind}, ${ind.budgeting_method}, objective ${pct(ind.objective, 2)})`}
      description={[
        ind.scope === "internal" ? "Internal dependency, not the user-visible SLO." : null,
        ind.group_by
          ? `One indicator per ${ind.group_by}; the aggregate can stay healthy while one group fails.`
          : ind.first_page !== null
            ? `First page at point ${ind.first_page}.`
            : "Did not page in this run.",
        ind.assumption ? `Assumption: ${ind.assumption}.` : null,
      ]
        .filter(Boolean)
        .join(" ")}
      actions={ind.first_page !== null ? <Timestamp value={pointTime(ind.first_page)} /> : undefined}
    >
      <div className="flex flex-col gap-3">
        {!ind.group_by && ind.chart.length > 0 && (
          <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
            <div>
              <FigureTitle hint="72 h">SLI</FigureTitle>
              <SliTimeline points={ind.chart} objective={ind.objective} gaps={data.gaps} resets={data.resets} />
            </div>
            {first && (
              <div>
                <FigureTitle hint="first tier">Burn rate</FigureTitle>
                <BurnChart
                  data={ind.chart.map((p) => ({ t: p.at, long: p.long_burn, short: p.short_burn }))}
                  threshold={first.threshold ?? 14.4}
                  longLabel={first.long_window ?? "long"}
                  shortLabel={first.short_window ?? "short"}
                  height={220}
                  note="Gaps are breaks: a scrape gap is no data, never zero errors."
                />
              </div>
            )}
          </div>
        )}
        {ind.group_by && ind.results.length > 1 && <GroupBars ind={ind} />}
        {ind.alerts.length > 0 && (
          <Table
            columns={[
              { id: "kind", header: "Alert", cell: (a) => <Badge tone={a.kind === "no_data" ? "sev3" : "sev1"}>{a.kind}</Badge> },
              { id: "fired", header: "Fired", cell: (a) => <Timestamp value={a.fired_at} /> },
              { id: "cleared", header: "Cleared", cell: (a) => (a.cleared_at ? <Timestamp value={a.cleared_at} /> : "still firing") },
            ]}
            rows={ind.alerts}
            rowKey={(a) => `${a.kind}-${a.fired_at}`}
            label={`${ind.id} alerts`}
          />
        )}
        <Table
          columns={groupColumns}
          rows={ind.results}
          rowKey={(r) => r.group ?? "aggregate"}
          label={`${ind.id} results`}
          maxHeight={320}
          defaultSort={{ id: "state", dir: "asc" }}
        />
      </div>
    </Panel>
  );
}

export function LongWindowPanel({ data }: { data: LongData }) {
  return (
    <div className="flex flex-col gap-4">
      <Panel
        title="72 h counters"
        description={`${int(data.points)} points of ${data.step_seconds} s from cumulative counters. Increases handle resets; gaps raise a no-data alert.`}
      >
        <div className="mb-4 grid grid-cols-2 gap-x-6 gap-y-4 md:grid-cols-4">
          <Stat label="Indicators" value={data.indicators.length} />
          <Stat
            label="Paging"
            value={data.indicators.filter((i) => i.results.some((r) => r.page)).length}
            tone={data.indicators.some((i) => i.results.some((r) => r.page)) ? "sev1" : "ok"}
          />
          <Stat label="Scrape gaps" value={data.gaps.length} tone={data.gaps.length ? "sev2" : undefined} hint="raised as no-data" />
          <Stat label="Counter resets" value={data.resets.length} hint="handled by increase()" />
        </div>
        <div className="flex flex-wrap gap-6">
          <div className="flex flex-col gap-1">
            <span className="text-text-2">Counter resets</span>
            {data.resets.length ? data.resets.map((t) => <Timestamp key={t} value={t} />) : <span>—</span>}
          </div>
          <div className="flex flex-col gap-1">
            <span className="text-text-2">Scrape gaps</span>
            {data.gaps.length
              ? data.gaps.map(([a, b]) => (
                  <span key={a} className="flex gap-1">
                    <Timestamp value={a} format="time" /> to <Timestamp value={b} format="time" />
                  </span>
                ))
              : <span>—</span>}
          </div>
        </div>
      </Panel>
      {data.indicators.map((ind) => (
        <Indicator key={ind.id} ind={ind} data={data} />
      ))}
    </div>
  );
}
