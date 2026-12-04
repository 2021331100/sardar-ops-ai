// Owner: Milon. Number formats for SLO figures (one place, so every view reads the same).

export function burn(x: number | null | undefined): string {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  return x < 10 ? `${x.toFixed(1)}×` : `${Math.round(x)}×`;
}

/** "1h/5m 11.8× / 142×" */
export function tierBurn(t: { long_window: string; short_window: string; long_burn: number | null; short_burn: number | null }): string {
  return `${t.long_window}/${t.short_window} ${burn(t.long_burn)} / ${burn(t.short_burn)}`;
}

export function pct(x: number | null | undefined, digits = 2): string {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  return `${(x * 100).toFixed(digits)}%`;
}

export function int(x: number | null | undefined): string {
  if (x === null || x === undefined) return "—";
  return Math.round(x).toLocaleString("en-US");
}

export function ratio(bad: number, total: number): string {
  return `${int(bad)} / ${int(total)}`;
}
