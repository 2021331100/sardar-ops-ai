// Owner: Omi. Types and queries for attribution, the agent trajectory and Learn (CONTRACTS.md §9).
// Shared by features/cause, features/trajectory and features/learn.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "../../api/client";

export interface EvidenceRef {
  kind: string;
  id: string;
  query: string | null;
  note: string;
}

export interface Candidate {
  object_ref: string;
  field: string;
  previous: string | null;
  current: string | null;
  change_event_id: string | null;
  source: string;
  mechanism: string;
  rank: number;
  reason: string;
  evidence: EvidenceRef[];
}

export interface RuledOut {
  description: string;
  reason: string;
  evidence: EvidenceRef[];
}

export interface Attribution {
  verdict: "attributed" | "declined" | "needs_choice";
  cause: Candidate | null;
  candidates: Candidate[];
  ruled_out: RuledOut[];
  failure_mode: string | null;
  intent: string | null;
  intent_reason: string | null;
  missing_evidence: string[];
  unknowns: string[];
  narrative: string;
  injection_flags: EvidenceRef[];
  sources_searched: string[];
  produced_by: string;
  review_state: "unconfirmed" | "confirmed" | "corrected";
}

export interface IncidentLite {
  id: string;
  run_id: string;
  service: string;
  status: string;
  severity: string;
  attribution: Attribution | null;
}

export interface GateDecision {
  guard: string;
  verdict: string;
  reason: string;
  detail: Record<string, unknown>;
}

export interface TrajectoryStep {
  event_id: string;
  step: number;
  stage: string;
  input_digest: string;
  reasoning_summary: string;
  tool: string | null;
  args: Record<string, unknown>;
  result_digest: string;
  guardrails: GateDecision[];
  duration_ms: number;
  tokens_in: number;
  tokens_out: number;
  at: string;
  actor: string;
  role: string;
}

export interface GuardrailEvent {
  event_id: string;
  layer: string;
  guard: string;
  reason: string;
  raw?: string;
  model?: string;
  recorded_at: string;
}

export interface Trajectory {
  incident_id: string;
  steps: TrajectoryStep[];
  guardrails: GuardrailEvent[];
  taken_over: string | null;
  tokens: number;
}

export interface Ratio {
  value: number | null;
  numerator: number;
  denominator: number;
}

export interface CalibrationCase {
  case: string;
  expect: string;
  verdict: string;
  correct: boolean;
  named: string[] | null;
  answer: string[] | null;
  cited: number;
  unresolved: string[];
  note: string;
}

export interface CalibrationRun {
  id: string;
  seed: number | null;
  started_at: string;
  label: string;
  attribution_precision: Ratio;
  correct_abstention_rate: Ratio;
  attribution_recall: Ratio;
  evidence_path_validity: Ratio;
  cases: CalibrationCase[];
}

export interface LearnedRule {
  kind: "intent" | "exclude_object";
  author?: string;
  message_prefix?: string;
  intent?: string;
  object_ref?: string;
  service?: string;
}

export interface CorrectionRow {
  id: string;
  incident_id: string;
  kind: string;
  actor: string;
  role: string;
  rationale: string;
  created_at: string;
  rule: LearnedRule | null;
  applied: { incident_id: string; decision: string; before: string | null; after: string | null; at: string }[];
}

export interface EvidenceRecord {
  kind: string;
  id: string;
  record: unknown;
  query: string | null;
}

export const keys = {
  attribution: (id: string) => ["attribution", id] as const,
  trajectory: (id: string) => ["trajectory", id] as const,
  incident: (id: string) => ["incident", id] as const,
  history: (id: string) => ["history", id] as const,
  incidents: ["incidents", "causes"] as const,
  calibration: ["learn", "calibration"] as const,
  corrections: ["learn", "corrections"] as const,
};

/** 404 means "the attribute stage has not run yet"; that is a state, not an error. */
export const useAttribution = (id: string) =>
  useQuery({
    queryKey: keys.attribution(id),
    queryFn: async () => {
      try {
        return await api.get<Attribution>(`/incidents/${id}/attribution`);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });

export const useIncidentLite = (id: string) =>
  useQuery({ queryKey: keys.incident(id), queryFn: () => api.get<IncidentLite>(`/incidents/${id}`) });

export const useIncidents = () =>
  useQuery({ queryKey: keys.incidents, queryFn: () => api.get<IncidentLite[]>("/incidents") });

export const useTrajectory = (id: string) =>
  useQuery({ queryKey: keys.trajectory(id), queryFn: () => api.get<Trajectory>(`/incidents/${id}/trajectory`) });

export const useCalibration = () =>
  useQuery({ queryKey: keys.calibration, queryFn: () => api.get<CalibrationRun[]>("/learn/calibration") });

export const useCorrections = () =>
  useQuery({ queryKey: keys.corrections, queryFn: () => api.get<CorrectionRow[]>("/learn/corrections") });

export function useWrite<TVars, TOut>(fn: (vars: TVars) => Promise<TOut>, incidentId?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSettled: () => {
      if (incidentId) {
        for (const k of [keys.attribution, keys.trajectory, keys.incident, keys.history]) {
          qc.invalidateQueries({ queryKey: k(incidentId) });
        }
      }
      qc.invalidateQueries({ queryKey: ["learn"] });
    },
  });
}

export function errorText(e: unknown): { message: string; detail: string } | null {
  if (!e) return null;
  if (e instanceof ApiError) return { message: e.body.message, detail: e.body.detail };
  return { message: e instanceof Error ? e.message : String(e), detail: "" };
}

export const verdictLabel: Record<Attribution["verdict"], string> = {
  attributed: "Attributed",
  declined: "Declined: evidence is not enough",
  needs_choice: "Needs a human choice",
};

export const verdictTone = { attributed: "info", declined: "neutral", needs_choice: "sev2" } as const;

export const intentLabel: Record<string, string> = {
  mistake: "Mistake",
  deliberate_mitigation: "Deliberate mitigation",
  unknown: "Unknown",
};

export const ratio = (r: Ratio) =>
  r.denominator === 0 || r.value === null ? "n/a" : `${(r.value * 100).toFixed(1)}%`;
