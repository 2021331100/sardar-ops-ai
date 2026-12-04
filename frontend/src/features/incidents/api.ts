// Owner: Sagor. Incident read models and hooks (GET /incidents, /incidents/{id}, /history/{id}).
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";

export type IncidentStatus =
  | "DETECTED"
  | "ATTRIBUTING"
  | "NEEDS_REVIEW"
  | "ATTRIBUTED"
  | "PLANNING"
  | "AWAITING_APPROVAL"
  | "EXECUTING"
  | "VERIFYING"
  | "RESOLVED"
  | "ESCALATED";

export interface IncidentDoc {
  id: string;
  run_id: string;
  service: string;
  summary: string;
  signature: string;
  status: IncidentStatus | string;
  severity: string;
  severity_reason: string;
  autonomy: string;
  sli: {
    sli: number;
    error_rate: number;
    objective: number;
    page: boolean;
    budget_total: number;
    budget_remaining_ratio: number;
    single_window_burn: number;
  } | null;
  attribution: { verdict: string; narrative?: string; review_state?: string; produced_by?: string } | null;
  verification: { cause_removed: boolean; symptom_resolved: boolean; recovered: boolean; note?: string } | null;
  plan_ids: string[];
  budget_consumed: number | null;
  opened_at: string;
  closed_at: string | null;
  recurrence_of: string | null;
  version: number;
}

export type HistoryCategory = "decision" | "processing" | "agent";

export interface HistoryEvent {
  id: string;
  seq: number;
  entity_id: string;
  entity_type: string;
  type: string;
  actor: string;
  role: string;
  ts: string;
  payload: Record<string, unknown>;
  correlation_id: string | null;
  category: HistoryCategory;
}

export interface IncidentFilters {
  severity?: string;
  status?: string;
  service?: string;
}

function query(filters: IncidentFilters): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(filters)) if (v) q.set(k, v);
  const s = q.toString();
  return s ? `?${s}` : "";
}

export const useIncidents = (filters: IncidentFilters = {}) =>
  useQuery({ queryKey: ["incidents", filters], queryFn: () => api.get<IncidentDoc[]>(`/incidents${query(filters)}`) });

export const useIncident = (id: string) =>
  useQuery({ queryKey: ["incident", id], queryFn: () => api.get<IncidentDoc>(`/incidents/${encodeURIComponent(id)}`) });

export const useHistory = (id: string, category?: HistoryCategory) =>
  useQuery({
    queryKey: ["history", id, category ?? "all"],
    queryFn: () =>
      api.get<HistoryEvent[]>(`/history/${encodeURIComponent(id)}${category ? `?category=${category}` : ""}`),
  });

/** "status_changed" -> "Status changed" */
export function eventLabel(type: string): string {
  const s = type.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** The plain-language reason an event carries, if any. */
export function eventReason(e: HistoryEvent): string | undefined {
  const p = e.payload;
  for (const key of ["reason", "note", "summary", "message", "narrative"]) {
    const v = p[key];
    if (typeof v === "string" && v) return v;
  }
  const inner = p.attribution as { narrative?: string } | undefined;
  return typeof inner?.narrative === "string" ? inner.narrative : undefined;
}

const REFUSED = new Set([
  "action_refused",
  "closure_refused",
  "guardrail_triggered",
  "injection_flagged",
  "approval_timed_out",
  "approval_rejected",
  "verification_failed",
  "cause_declined",
]);
const PROPOSED = new Set([
  "incident_detected",
  "severity_changed",
  "cause_attributed",
  "plan_proposed",
  "approval_requested",
  "action_executed",
  "recovery_verified",
  "observation_added",
]);

/** Summary columns: what the machine proposed, what a human decided, what the system refused. */
export function column(e: HistoryEvent): "proposed" | "confirmed" | "refused" | null {
  if (REFUSED.has(e.type) && e.category !== "decision") return "refused";
  if (e.category === "decision") return "confirmed";
  if (PROPOSED.has(e.type)) return "proposed";
  return null;
}
