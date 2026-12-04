// Owner: Milon. Response shapes of the SLO, scenarios and impact routes (backend/src/sardar/app/routers).
// Replace with the generated src/api/types.ts once `npm run gen:api` covers these routes.
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";

export interface TierView {
  tier: number;
  long_window: string;
  short_window: string;
  threshold: number;
  action?: string;
  firing: boolean;
  long_burn: number | null;
  short_burn: number | null;
  long_coverage?: number;
  short_coverage?: number;
  assumption: string | null;
}

export interface EvidenceRef {
  kind: string;
  id: string;
  query: string | null;
  note: string;
}

export interface SliReport {
  service: string;
  run_id: string;
  path: "request" | "metric";
  objective: number;
  window_days: number;
  budgeting_method: string;
  total: number;
  good: number;
  bad: number;
  sli: number;
  error_rate: number;
  raw_total: number;
  raw_bad: number;
  raw_error_rate: number;
  single_window_burn: number;
  tiers: TierView[];
  exclusions: { rule_id: string; explanation: string; removed: number; sli_without_rule: number }[];
  budget_total: number;
  budget_consumed: number;
  budget_remaining_ratio: number;
  page: boolean;
  evidence: EvidenceRef[];
  computed_at: string;
  config_version: string;
}

export interface Impact {
  affected_services: string[];
  affected_routes: string[];
  affected_pods: string[];
  user_visible_requests: number;
  user_visible_errors: number;
  user_visible_rate: number;
  internal_attempts: number;
  internal_errors: number;
  internal_rate: number;
  amplification: number | null;
  amplification_counters: Record<string, number>;
  severity: string;
  severity_reason: string;
  evidence: EvidenceRef[];
}

export interface RunSummary {
  id: string;
  scenario: string;
  title: string;
  part: string;
  seed: number | null;
  reading: string;
  window_start: string;
  window_end: string;
  sim_now: string;
  created_at: string;
  created_by: string;
  counts: Record<string, unknown>;
}

export interface WindowView {
  service: string;
  sli: SliReport;
  metric_sli: SliReport | null;
  paths_agree: boolean | null;
  warnings: string[];
  low_traffic: boolean;
  long_window_assumption: string;
  tiers: TierView[];
  exclusions: { rule_id: string; enabled: boolean; explanation: string; matched: number; removed: number; sli_without_rule: number }[];
  routes: { route: string; total: number; bad: number; error_rate: number }[];
  budget: { total: number; consumed: number; remaining_ratio: number; consumed_ratio: number; expected_requests: number };
  impact: Impact | null;
  anomaly: { kind: string; signature: string } | null;
  reason: string;
}

export interface LongResult {
  sli_id: string;
  group: string | null;
  method: string;
  objective: number;
  page: boolean;
  no_data: { since: number; message: string } | null;
  tiers: (TierView & { low_traffic: boolean })[];
  views: Record<string, { method: string; good: number; total: number; sli: number; allowed_bad: number; consumed_ratio: number }>;
  notes: string[];
}

export interface LongIndicator {
  id: string;
  kind: string;
  group_by: string | null;
  budgeting_method: string;
  scope: "user" | "internal";
  assumption: string | null;
  objective: number;
  first_page: number | null;
  alerts: { kind: string; fired_at: string; cleared_at: string | null }[];
  results: LongResult[];
  chart: {
    at: string;
    sli: number | null;
    long_burn: number | null;
    short_burn: number | null;
    threshold: number | null;
    long_window: string | null;
    short_window: string | null;
    no_data: boolean;
    page: boolean;
  }[];
}

export interface ServiceReport {
  service: string;
  run_id: string;
  scenario: string;
  part: string;
  config_version: string;
  window: WindowView | null;
  long_window: {
    start: string;
    step_seconds: number;
    points: number;
    resets: string[];
    gaps: [string, string][];
    indicators: LongIndicator[];
  } | null;
  /** config/adapters.yaml ports.metrics, and who actually answered (a failover names the store) */
  metrics_port: string;
  metrics_served_by: string;
}

export interface SloOverviewRow {
  service: string;
  objective: number;
  sli: number;
  error_rate: number;
  request_rate: number;
  total: number;
  bad: number;
  budget_remaining_ratio: number;
  single_window_burn: number;
  page: boolean;
  tiers: TierView[];
  severity: string | null;
}

export interface SloOverview {
  run: Pick<RunSummary, "id" | "scenario" | "title" | "reading" | "seed" | "part"> | null;
  config_version: string;
  services: SloOverviewRow[];
}

export interface SloConfigDoc {
  version: string;
  config: {
    services: Record<string, { objective: number; window_days: number; budgeting_method?: string }>;
    exclusions: { id: string; enabled?: boolean; description?: string }[];
    long_window_assumption?: string;
  };
  history: { version: string; created_at: string; actor: string; role: string; reason: string }[];
}

export interface ConfigChangeResult {
  version: string;
  previous_version: string;
  recomputed: {
    incident_id: string;
    service: string;
    run_id: string;
    before: { sli: number; single_window_burn: number; page: boolean; firing_tiers: number[]; severity: string | null } | null;
    after: { sli: number; single_window_burn: number; page: boolean; firing_tiers: number[]; severity: string | null };
  }[];
}

export interface BudgetsDoc {
  incidents: {
    incident_id: string;
    service: string;
    run_id: string;
    status: string;
    severity: string;
    opened_at: string;
    budget_consumed: number | null;
    budget_total: number | null;
    share_of_budget: number | null;
    config_version: string | null;
  }[];
  /** One row per (service, run_id): each replay has its own 30-day budget, so rows are not cumulative. */
  by_run: { service: string; run_id: string; budget_consumed: number; budget_total: number | null; share_of_budget: number | null }[];
}

export interface ScenarioRow {
  id: string;
  title: string;
  part: string;
  file: string;
  requirements: string[];
  counts: Record<string, number>;
  runs: number;
  last_run: RunSummary | null;
  seed: number | null;
  /** false: this seed is not generated yet; the shipped index is listed and the first replay generates it */
  seed_ready: boolean;
}

export interface ServiceSlo {
  service: string;
  objective: number;
  window_days: number;
  budgeting_method: string;
  edge_path: boolean;
  measured_at: string | null;
}

export interface IncidentImpactDoc {
  incident_id: string;
  service: string;
  severity: string;
  severity_reason: string;
  impact: Impact | null;
  sli: SliReport | null;
  budget_consumed: number | null;
}

const qs = (params: Record<string, string | number | null | undefined>) => {
  const p = Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== "");
  return p.length ? "?" + p.map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&") : "";
};

export const useSloOverview = (runId?: string) =>
  useQuery({ queryKey: ["slo", runId ?? ""], queryFn: () => api.get<SloOverview>(`/slo${qs({ run_id: runId })}`) });

export const useServiceReport = (service: string | undefined, runId?: string) =>
  useQuery({
    queryKey: ["slo-report", service, runId ?? ""],
    queryFn: () => api.get<ServiceReport>(`/slo/${encodeURIComponent(service!)}/report${qs({ run_id: runId })}`),
    enabled: !!service,
    refetchInterval: false,
  });

export const useSloConfig = () =>
  useQuery({ queryKey: ["slo-config"], queryFn: () => api.get<SloConfigDoc>("/slo/config"), refetchInterval: false });

export const useServices = () => useQuery({ queryKey: ["services"], queryFn: () => api.get<ServiceSlo[]>("/services") });

export const useRuns = () => useQuery({ queryKey: ["runs"], queryFn: () => api.get<RunSummary[]>("/runs") });

export const useBudgets = () => useQuery({ queryKey: ["budgets"], queryFn: () => api.get<BudgetsDoc>("/budgets") });

export const useScenarios = (seed?: number) =>
  useQuery({
    queryKey: ["scenarios", seed ?? null],
    queryFn: () => api.get<ScenarioRow[]>(`/scenarios${qs({ seed })}`),
    refetchInterval: 5000,
  });

export const useIncidentImpact = (incidentId: string) =>
  useQuery({
    queryKey: ["impact", incidentId],
    queryFn: () => api.get<IncidentImpactDoc>(`/incidents/${encodeURIComponent(incidentId)}/impact`),
  });

export { qs };
