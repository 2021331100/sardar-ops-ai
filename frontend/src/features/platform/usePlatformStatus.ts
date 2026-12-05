// Owner: Sagor.
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";

export interface OwnSlo {
  name: string;
  objective: string;
  measured: number | null;
  samples: number;
  /** null: not enough samples to judge */
  met: boolean | null;
  method: string;
}

export interface AlertSummary {
  name: string;
  state: "firing" | "clear";
  value: number | null;
  last_fired_at: string | null;
  last_cleared_at: string | null;
}

export interface PlatformStatus {
  instance: string;
  ready: boolean;
  db: string;
  adapters: Record<string, string>;
  fixture_reading: string;
  read_only?: boolean;
  /** "store_read_only", "worker", "metrics_collector" (R7: Prometheus no longer scrapes the OTel Collector),
   * or the name of an open circuit breaker */
  degraded?: string[];
  /** health of the selected metrics port; null when it is the fixture */
  metrics_port?: { state: string; reason: string; checked_at?: string } | null;
  worker?: {
    alive: boolean;
    reason?: string;
    instance?: string;
    heartbeat_age_seconds?: number;
    stale_after_seconds?: number;
  };
  queue?: { depth: number; oldest_age_seconds: number; dead_letters: number; by_topic?: Record<string, number> };
  breakers?: { name: string; state: string; failures: number }[];
  instances?: { instance: string; heartbeat_age_seconds: number; up: boolean; ready: boolean; db: string | null }[];
  api?: {
    window_minutes: number;
    rate_per_min_5m: number;
    rate_per_min_by_instance_5m: Record<string, number>;
    errors_5xx_5m: number;
    p50_ms_5m: number | null;
    p95_ms_5m: number | null;
    own_slo: OwnSlo[];
  } | null;
  actions?: { window_hours: number; succeeded: number; failed: number; refused: number } | null;
  alerts?: AlertSummary[];
  telemetry_dropped?: number;
}

export interface AlertDetail extends AlertSummary {
  condition: string;
  window: string;
  recovery: string;
  evaluated_at: string | null;
  evidence: Record<string, unknown>;
  history: { id: string; type: "alert_fired" | "alert_cleared"; ts: string; value: number | null }[];
}

export interface SpanRow {
  ts: string;
  trace_id: string;
  span_id: string;
  parent_id: string | null;
  name: string;
  ms: number;
  status: string;
  process: string;
  attrs: Record<string, unknown>;
}

export const usePlatformStatus = () =>
  useQuery({ queryKey: ["platform-status"], queryFn: () => api.get<PlatformStatus>("/platform/status") });

export const usePlatformAlerts = () =>
  useQuery({ queryKey: ["platform-alerts"], queryFn: () => api.get<AlertDetail[]>("/platform/alerts") });

export const usePlatformSpans = (prefix?: string) =>
  useQuery({
    queryKey: ["platform-spans", prefix ?? ""],
    queryFn: () =>
      api.get<SpanRow[]>(`/platform/spans?limit=40${prefix ? `&prefix=${encodeURIComponent(prefix)}` : ""}`),
  });
