import { useMemo, useSyncExternalStore } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatBst, formatBstTime, toDate, type TimeInput } from "./lib/time";

export interface BurnPoint {
  t: TimeInput;
  /** Burn rate over the long window at t, or null if not computable. */
  long: number | null;
  /** Burn rate over the short window at t. */
  short: number | null;
}

export interface BurnChartProps {
  data: BurnPoint[];
  /** Page threshold for this tier, e.g. 14.4. */
  threshold: number;
  /** Window names shown in the legend, e.g. "1h" and "5m". */
  longLabel: string;
  shortLabel: string;
  height?: number;
  /** One line under the legend, e.g. the long-window assumption for a 5-minute fixture. */
  note?: string;
}

/** Recharts needs concrete colours in SVG attributes, so read the token values once. */
function readTokens() {
  const css = getComputedStyle(document.documentElement);
  const get = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;
  return {
    accent: get("--accent", "#2f5d50"),
    text2: get("--text-2", "#4a504d"),
    text3: get("--text-3", "#7a807c"),
    sev1: get("--sev1", "#b42318"),
    border: get("--border", "#e2e2dc"),
  };
}
let cached: ReturnType<typeof readTokens> | undefined;
const tokenSnapshot = () => (cached ??= readTokens());
const noSubscribe = () => () => {};

/** 142 → "142×", 14.4 → "14.4×", 0 → "0×" */
const fmtBurn = (v: number) => `${Number(v.toFixed(v >= 100 ? 0 : 1))}×`;

/** Rounds an axis maximum up to 1, 2 or 5 × 10^k so the ticks land on round numbers. */
function niceCeil(v: number): number {
  if (v <= 0) return 1;
  const exp = 10 ** Math.floor(Math.log10(v));
  const f = v / exp;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * exp;
}

function Swatch({ color, dashed }: { color: string; dashed?: boolean }) {
  return (
    <svg width="16" height="8" aria-hidden className="shrink-0">
      <line x1="0" x2="16" y1="4" y2="4" stroke={color} strokeWidth={dashed ? 1 : 2} strokeDasharray={dashed ? "4 3" : undefined} />
    </svg>
  );
}

/**
 * Multi-window burn rate: the long window in accent, the short window in grey,
 * the page threshold dashed red. A burn pages only when both lines are above it.
 */
export function BurnChart({ data, threshold, longLabel, shortLabel, height = 200, note }: BurnChartProps) {
  const c = useSyncExternalStore(noSubscribe, tokenSnapshot, tokenSnapshot);
  const points = useMemo(
    () => data.map((p) => ({ t: toDate(p.t).getTime(), long: p.long, short: p.short })),
    [data],
  );
  const maxY = Math.max(threshold * 1.15, ...points.flatMap((p) => [p.long ?? 0, p.short ?? 0]));

  return (
    <figure className="m-0 min-w-0">
      <figcaption className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-text-2">
        <span className="inline-flex items-center gap-1.5">
          <Swatch color={c.accent} />
          Long window <span className="font-mono">{longLabel}</span>
        </span>
        <span className="inline-flex items-center gap-1.5">
          <Swatch color={c.text2} />
          Short window <span className="font-mono">{shortLabel}</span>
        </span>
        <span className="inline-flex items-center gap-1.5">
          <Swatch color={c.sev1} dashed />
          Page threshold <span className="font-mono tabular-nums">{fmtBurn(threshold)}</span>
        </span>
        {note && <span className="basis-full text-text-3">{note}</span>}
      </figcaption>
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={points} margin={{ top: 8, right: 24, bottom: 0, left: 0 }}>
            <CartesianGrid stroke={c.border} vertical={false} />
            <XAxis
              dataKey="t"
              type="number"
              scale="time"
              domain={["dataMin", "dataMax"]}
              tickFormatter={(v: number) => formatBstTime(v, false)}
              tick={{ fill: c.text3, fontSize: 12, fontFamily: "var(--ui-font-mono)" }}
              tickLine={false}
              axisLine={{ stroke: c.border }}
              minTickGap={24}
            />
            <YAxis
              domain={[0, niceCeil(maxY)]}
              tickCount={5}
              tickFormatter={fmtBurn}
              tick={{ fill: c.text3, fontSize: 12, fontFamily: "var(--ui-font-mono)" }}
              tickLine={false}
              axisLine={false}
              width={44}
            />
            <ReferenceLine y={threshold} stroke={c.sev1} strokeDasharray="4 3" ifOverflow="extendDomain" />
            <Tooltip
              isAnimationActive={false}
              cursor={{ stroke: c.border }}
              content={({ active, payload, label }) => {
                if (!active || !payload?.length) return null;
                const row = payload[0].payload as { long: number | null; short: number | null };
                return (
                  <div className="rounded-sm border border-border bg-surface px-2 py-1.5 text-sm shadow-dialog">
                    <div className="mb-0.5 text-text-2 tabular-nums">{formatBst(label as number)}</div>
                    <div className="font-mono tabular-nums">
                      {longLabel} {row.long === null ? "—" : fmtBurn(row.long)} · {shortLabel} {row.short === null ? "—" : fmtBurn(row.short)}
                    </div>
                  </div>
                );
              }}
            />
            <Line type="linear" dataKey="long" stroke={c.accent} strokeWidth={2} dot={false} isAnimationActive={false} connectNulls={false} name={longLabel} />
            <Line type="linear" dataKey="short" stroke={c.text2} strokeWidth={1.5} dot={false} isAnimationActive={false} connectNulls={false} name={shortLabel} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}
