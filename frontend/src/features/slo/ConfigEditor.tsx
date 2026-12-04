// Owner: Milon. Objective, window, budgeting method, exclusion toggles and long-window
// assumption -> PUT /slo/config -> a new version; open incidents are recomputed from the
// same stored observations and shown before / after.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ApiError, api } from "../../api/client";
import { Badge, Banner, Button, DiffValue, Field, Input, Panel, Select, Table, Timestamp } from "../../ui";
import { useSloConfig, type ConfigChangeResult } from "./api";
import { burn, pct } from "./format";

type Draft = {
  objective: Record<string, string>;
  windowDays: Record<string, string>;
  method: Record<string, string>;
  exclusions: Record<string, boolean>;
  assumption: string;
  reason: string;
};

export function ConfigEditor() {
  const cfg = useSloConfig();
  const qc = useQueryClient();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [result, setResult] = useState<ConfigChangeResult | null>(null);

  useEffect(() => {
    if (!cfg.data || draft) return;
    const c = cfg.data.config;
    setDraft({
      objective: Object.fromEntries(Object.entries(c.services).map(([k, v]) => [k, String(v.objective)])),
      windowDays: Object.fromEntries(Object.entries(c.services).map(([k, v]) => [k, String(v.window_days)])),
      method: Object.fromEntries(Object.entries(c.services).map(([k, v]) => [k, v.budgeting_method ?? "occurrences"])),
      exclusions: Object.fromEntries(c.exclusions.map((e) => [e.id, e.enabled !== false])),
      assumption: c.long_window_assumption ?? "sustained",
      reason: "",
    });
  }, [cfg.data, draft]);

  const save = useMutation({
    mutationFn: (d: Draft) =>
      api.put<ConfigChangeResult>("/slo/config", {
        reason: d.reason,
        services: Object.fromEntries(
          Object.keys(d.objective).map((s) => [
            s,
            { objective: Number(d.objective[s]), window_days: Number(d.windowDays[s]), budgeting_method: d.method[s] },
          ]),
        ),
        exclusions: d.exclusions,
        long_window_assumption: d.assumption,
      }),
    onSuccess: (res) => {
      setResult(res);
      setDraft((d) => (d ? { ...d, reason: "" } : d));
      qc.invalidateQueries();
    },
  });

  if (!cfg.data || !draft) return null;
  const set = (patch: Partial<Draft>) => setDraft({ ...draft, ...patch });
  const err = save.error instanceof ApiError ? save.error.body : null;

  return (
    <Panel
      title="SLO configuration"
      description={`Active version ${cfg.data.version}. Saving creates a new version and recomputes open incidents.`}
    >
      <div className="flex flex-col gap-4">
        {Object.keys(draft.objective).map((s) => (
          <div key={s} className="grid grid-cols-1 gap-3 md:grid-cols-4">
            <div className="self-end font-mono">{s}</div>
            <Field label="Objective" hint="e.g. 0.999 or 0.99">
              <Input mono value={draft.objective[s]} onChange={(e) => set({ objective: { ...draft.objective, [s]: e.target.value } })} />
            </Field>
            <Field label="Window (days)">
              <Input mono value={draft.windowDays[s]} onChange={(e) => set({ windowDays: { ...draft.windowDays, [s]: e.target.value } })} />
            </Field>
            <Field label="Budgeting method">
              <Select
                value={draft.method[s]}
                onChange={(e) => set({ method: { ...draft.method, [s]: e.target.value } })}
                options={[
                  { value: "occurrences", label: "Occurrences" },
                  { value: "timeslices", label: "Timeslices" },
                ]}
              />
            </Field>
          </div>
        ))}
        <div className="flex flex-wrap gap-4">
          {Object.entries(draft.exclusions).map(([id, on]) => (
            <label key={id} className="flex items-center gap-2">
              <input type="checkbox" checked={on} onChange={(e) => set({ exclusions: { ...draft.exclusions, [id]: e.target.checked } })} />
              <span className="font-mono">{id}</span>
            </label>
          ))}
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <Field label="Long-window assumption" hint="How a 5-minute fixture fills a 1 h or longer window (errata #5)">
            <Select
              value={draft.assumption}
              onChange={(e) => set({ assumption: e.target.value })}
              options={[
                { value: "sustained", label: "Sustained: the window's rate held" },
                { value: "prior_clean", label: "Prior clean: the rest was healthy" },
              ]}
            />
          </Field>
          <Field label="Reason" hint="Recorded in history" className="md:col-span-2">
            <Input value={draft.reason} onChange={(e) => set({ reason: e.target.value })} />
          </Field>
        </div>
        {err && <Banner tone="danger" title={err.message}>{err.detail}</Banner>}
        <div>
          <Button
            variant="primary"
            loading={save.isPending}
            disabledReason={draft.reason.trim() ? undefined : "Write a reason first"}
            onClick={() => save.mutate(draft)}
          >
            Save and recompute
          </Button>
        </div>
        {result && (
          <Table
            label="Recomputed incidents"
            rows={result.recomputed}
            rowKey={(r) => r.incident_id}
            empty={`Saved ${result.version}. No open incident to recompute.`}
            columns={[
              { id: "inc", header: "Incident", cell: (r) => r.incident_id, mono: true },
              { id: "sli", header: "SLI", cell: (r) => <DiffValue before={pct(r.before?.sli, 3)} after={pct(r.after.sli, 3)} /> },
              {
                id: "burn",
                header: "Single-window burn",
                cell: (r) => <DiffValue before={burn(r.before?.single_window_burn)} after={burn(r.after.single_window_burn)} />,
              },
              {
                id: "tiers",
                header: "Firing tiers",
                cell: (r) => <DiffValue before={r.before?.firing_tiers.join(", ") || "none"} after={r.after.firing_tiers.join(", ") || "none"} />,
              },
              { id: "sev", header: "Severity", cell: (r) => <DiffValue before={r.before?.severity ?? "—"} after={r.after.severity ?? "—"} /> },
            ]}
          />
        )}
        {cfg.data.history.length > 0 && (
          <Table
            label="Config history"
            rows={cfg.data.history}
            rowKey={(h) => h.version}
            maxHeight={200}
            columns={[
              { id: "v", header: "Version", cell: (h) => <Badge mono>{h.version}</Badge> },
              { id: "at", header: "Saved", cell: (h) => <Timestamp value={h.created_at} /> },
              { id: "who", header: "By", cell: (h) => `${h.actor} (${h.role})` },
              { id: "why", header: "Reason", cell: (h) => h.reason },
            ]}
          />
        )}
        <div className="flex gap-3 text-text-2">
          Export:
          <a className="text-accent underline" href="/api/slo/export?format=openslo" target="_blank" rel="noreferrer">OpenSLO YAML</a>
          <a className="text-accent underline" href="/api/slo/export?format=prometheus" target="_blank" rel="noreferrer">Prometheus rules</a>
        </div>
      </div>
    </Panel>
  );
}
