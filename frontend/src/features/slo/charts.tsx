// Owner: Milon. Time-series charts for the SLO views, drawn with recharts from design tokens only
// (SVG attributes need concrete colours, so the token values are read once from :root).
import { useMemo, useSyncExternalStore } from "react";
import {
  Area, AreaChart, CartesianGrid, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { formatBst, toDate } from "../../ui";

function readTokens() {
  const css = getComputedStyle(document.documentElement);
  const get = (name: string) => css.getPropertyValue(name).trim();
  return {
    accent: get("--accent"),
    accentSoft: get("--accent-soft"),
    text2: get("--text-2"),
    text3: get("--text-3"),
    sev1: get("--sev1"),
    sev3: get("--sev3"),
    surface3: get("--surface-3"),
    border: get("--border"),
    mono: get("--ui-font-mono"),
  };
}
let cached: ReturnType<typeof readTokens> | undefined;
const snapshot = () => (cached ??= readTokens());
const noSubscribe = () => () => {};
export const useChartTokens = () => useSyncExternalStore(noSubscribe, snapshot, snapshot);

const dayTime = (v: number) => {
  const d = toDate(v);
  // BST day and hour, e.g. "03 Dec 14:00"
  return formatBst(d).replace(/:\d\d BST$/, "");
};

export interface SliPoint {
  at: string;
  sli: number | null;
}

/**
 * SLI over the 72 h window as an area above a floor, with the objective as a dashed red
 * line, scrape gaps as grey bands (no data, never zero errors) and counter resets as ticks.
 */
export function SliTimeline({
  points,
  objective,
  gaps,
  resets,
  height = 220,
}: {
  points: SliPoint[];
  objective: number;
  gaps: [string, string][];
  resets: string[];
  height?: number;
}) {
  const c = useChartTokens();
  const data = useMemo(() => points.map((p) => ({ t: toDate(p.at).getTime(), sli: p.sli === null ? null : p.sli * 100 })), [points]);
  const values = data.map((d) => d.sli).filter((v): v is number => v !== null);
  const lowest = Math.min(objective * 100, ...values);
  // floor: a little below the lowest of the data and the objective, so the objective line never sits on the axis
  const floor = Math.max(0, Math.floor((lowest - Math.max(0.05, (100 - lowest) * 0.5)) * 100) / 100);
  const axis = { fill: c.text3, fontSize: 12, fontFamily: c.mono };

  return (
    <figure className="m-0 min-w-0">
      <figcaption className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-text-2">
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-0.5 w-4 bg-accent" aria-hidden /> SLI
        </span>
        <span className="inline-flex items-center gap-1.5">
          <svg width="16" height="8" aria-hidden><line x1="0" x2="16" y1="4" y2="4" stroke={c.sev1} strokeDasharray="4 3" /></svg>
          Objective <span className="font-mono tabular-nums">{(objective * 100).toFixed(2)}%</span>
        </span>
        {gaps.length > 0 && (
          <span className="inline-flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-4 rounded-sm bg-surface-3" aria-hidden /> Scrape gap (no data)
          </span>
        )}
        {resets.length > 0 && (
          <span className="inline-flex items-center gap-1.5">
            <span className="inline-block h-3 w-0.5 bg-sev3" aria-hidden /> Counter reset
          </span>
        )}
      </figcaption>
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 8, right: 36, bottom: 0, left: 0 }}>
            <CartesianGrid stroke={c.border} vertical={false} />
            {gaps.map(([a, b]) => (
              <ReferenceArea key={a} x1={toDate(a).getTime()} x2={toDate(b).getTime()} fill={c.surface3} fillOpacity={1} ifOverflow="extendDomain" />
            ))}
            {resets.map((r) => (
              <ReferenceLine key={r} x={toDate(r).getTime()} stroke={c.sev3} strokeWidth={1.5} />
            ))}
            <XAxis
              dataKey="t"
              type="number"
              scale="time"
              domain={["dataMin", "dataMax"]}
              tickFormatter={dayTime}
              tick={axis}
              tickLine={false}
              axisLine={{ stroke: c.border }}
              minTickGap={48}
            />
            <YAxis
              domain={[floor, 100]}
              tickFormatter={(v: number) => `${Number(v.toFixed(2))}%`}
              tick={axis}
              tickLine={false}
              axisLine={false}
              width={60}
              tickCount={5}
              allowDataOverflow
            />
            <ReferenceLine y={objective * 100} stroke={c.sev1} strokeDasharray="4 3" />
            <Tooltip
              isAnimationActive={false}
              cursor={{ stroke: c.text3 }}
              content={({ active, payload, label }) => {
                if (!active || !payload?.length) return null;
                const v = (payload[0].payload as { sli: number | null }).sli;
                return (
                  <div className="rounded-sm border border-border bg-surface px-2 py-1.5 text-sm shadow-dialog">
                    <div className="mb-0.5 text-text-2 tabular-nums">{formatBst(label as number)}</div>
                    <div className="font-mono tabular-nums">{v === null ? "no data (scrape gap)" : `SLI ${v.toFixed(3)}%`}</div>
                  </div>
                );
              }}
            />
            <Area
              type="linear"
              dataKey="sli"
              stroke={c.accent}
              strokeWidth={2}
              fill={c.accentSoft}
              fillOpacity={1}
              baseValue={floor}
              connectNulls={false}
              isAnimationActive={false}
              dot={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}
