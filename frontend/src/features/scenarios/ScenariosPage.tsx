// Owner: Milon. /scenarios: the fixture index (Part I, Part II, variants), reading and seed,
// Replay, and run history. A replay only loads data; an incident opens if Observe finds one.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, api } from "../../api/client";
import { Badge, Banner, Button, Field, Input, Panel, Select, Skeleton, Stat, Table, Timestamp } from "../../ui";
import { int } from "../slo/format";
import { BarList, FigureTitle, Meter } from "../slo/viz";
import { useRuns, useScenarios, type RunSummary, type ScenarioRow } from "../slo/api";

export default function ScenariosPage() {
  const [reading, setReading] = useState("corrected");
  const [seedText, setSeedText] = useState("");
  const seed = seedText.trim() === "" ? undefined : Number(seedText);
  const seedValid = seed === undefined || (Number.isInteger(seed) && seed >= 0);
  // the list follows the seed only after typing stops, so "123" is one request, not three
  const [listSeed, setListSeed] = useState<number | undefined>(undefined);
  useEffect(() => {
    const t = setTimeout(() => setListSeed(seedValid ? seed : undefined), 400);
    return () => clearTimeout(t);
  }, [seed, seedValid]);
  const scenarios = useScenarios(listSeed);
  const seedPending = listSeed !== undefined && scenarios.data !== undefined && scenarios.data.some((r) => !r.seed_ready);
  const runs = useRuns();
  const qc = useQueryClient();
  const [last, setLast] = useState<RunSummary | null>(null);

  const replay = useMutation({
    mutationFn: (id: string) => api.post<RunSummary>(`/scenarios/${encodeURIComponent(id)}/replay`, { reading, seed: seed ?? null }),
    onSuccess: (run) => {
      setLast(run);
      qc.invalidateQueries();
    },
  });
  const err = replay.error instanceof ApiError ? replay.error.body : null;
  const rows = scenarios.data ?? [];
  // record counts only: "points_per_series" is a series length, not a number of records
  const records = (s: ScenarioRow) =>
    Object.entries(s.counts).reduce((a, [k, v]) => a + (typeof v === "number" && !k.startsWith("points") ? v : 0), 0);
  const maxRecords = Math.max(1, ...rows.map(records));
  const runsByScenario = new Map<string, number>();
  for (const r of runs.data ?? []) runsByScenario.set(r.scenario, (runsByScenario.get(r.scenario) ?? 0) + 1);

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0 max-w-3xl">
          <h1 className="m-0 text-lg font-semibold">Scenarios</h1>
          <p className="m-0 mt-1 text-md text-text-2">
            Read from the fixture index. Each replay is a new run and earlier runs are kept. Loading data never opens an
            incident by itself: only the Observe stage does.
          </p>
        </div>
        <div className="flex flex-wrap gap-3">
          <Field label="Reading">
            <Select
              value={reading}
              onChange={(e) => setReading(e.target.value)}
              options={[
                { value: "corrected", label: "Corrected" },
                { value: "part1", label: "Part 1 (errata)" },
              ]}
            />
          </Field>
          <Field label="Seed" hint="Empty: shipped fixtures" error={seedValid ? undefined : "A whole number, 0 or more"}>
            <Input mono value={seedText} onChange={(e) => setSeedText(e.target.value)} placeholder="e.g. 7" />
          </Field>
        </div>
      </div>

      {err && <Banner tone="danger" title={err.message}>{err.detail}</Banner>}
      {seedPending && (
        <Banner tone="info" title={`Seed ${listSeed} is not generated yet`}>
          The list shows the shipped fixture index. The first replay with this seed generates the whole set, which can take a few minutes.
        </Banner>
      )}
      {last && (
        <Banner tone="info" title={`${last.id} loaded from scenario ${last.scenario}`}>
          The pipeline job is queued. An incident opens only if the Observe stage finds an anomaly.
        </Banner>
      )}

      <Panel title="At a glance">
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
          <div className="grid grid-cols-2 content-start gap-x-6 gap-y-4 lg:col-span-2">
            <Stat label="Scenarios" value={rows.length} hint={`${rows.filter((r) => r.part === "I").length} in Part I`} />
            <Stat label="Runs loaded" value={runs.data?.length ?? 0} hint="never discarded" />
            <Stat label="Records indexed" value={int(rows.reduce((a, r) => a + records(r), 0))} />
            <Stat label="Reading" value={reading === "corrected" ? "Corrected" : "Part 1"} hint={seed === undefined ? "shipped fixtures" : `seed ${seed}`} />
          </div>
          <div className="lg:col-span-3">
            <FigureTitle hint="most replayed first">Runs per scenario</FigureTitle>
            <BarList
              labelWidth="sm:w-48"
              rows={[...runsByScenario.entries()]
                .sort((a, b) => b[1] - a[1])
                .slice(0, 8)
                .map(([k, v]) => ({ key: k, label: k, value: v, display: `${v} ${v === 1 ? "run" : "runs"}` }))}
              empty="No run yet. Replay a scenario below."
            />
          </div>
        </div>
      </Panel>

      <Panel title="Fixture index" flush>
        {scenarios.isLoading ? (
          <Skeleton variant="rows" count={8} label="Loading scenarios" />
        ) : (
          <Table<ScenarioRow>
            label="Scenarios"
            rows={rows}
            rowKey={(s) => s.id}
            columns={[
              { id: "id", header: "ID", mono: true, cell: (s) => s.id, sortValue: (s) => s.id },
              { id: "part", header: "Part", cell: (s) => <Badge tone={s.part === "I" ? "neutral" : "info"}>{s.part}</Badge> },
              { id: "title", header: "Title", cell: (s) => <span className="block min-w-48 max-w-md">{s.title}</span> },
              { id: "req", header: "Requirements", mono: true, cell: (s) => s.requirements.join(", ") || "—" },
              {
                id: "counts",
                header: "Records",
                sortValue: (s) => records(s),
                cell: (s) => (
                  <div className="flex min-w-48 flex-col gap-1">
                    <div className="flex items-center gap-2">
                      <Meter value={records(s) / maxRecords} label={`${int(records(s))} records`} className="flex-1" />
                      <span className="w-16 text-right font-mono tabular-nums">{int(records(s))}</span>
                    </div>
                    <span className="max-w-sm text-sm text-text-3">{Object.entries(s.counts).map(([k, v]) => `${k} ${v}`).join(" · ") || "—"}</span>
                  </div>
                ),
              },
              { id: "runs", header: "Runs", numeric: true, cell: (s) => s.runs },
              {
                id: "replay",
                header: "",
                align: "right",
                cell: (s) => (
                  <Button
                    size="sm"
                    variant="secondary"
                    loading={replay.isPending && replay.variables === s.id}
                    disabledReason={seedValid ? undefined : "Fix the seed first"}
                    onClick={() => replay.mutate(s.id)}
                  >
                    Replay
                  </Button>
                ),
              },
            ]}
          />
        )}
      </Panel>

      <Panel title="Run history" flush>
        <Table<RunSummary>
          label="Runs"
          rows={runs.data ?? []}
          rowKey={(r) => r.id}
          maxHeight={360}
          empty="No run yet. Replay a scenario above."
          columns={[
            { id: "id", header: "Run", mono: true, cell: (r) => r.id },
            { id: "scenario", header: "Scenario", mono: true, cell: (r) => r.scenario },
            { id: "reading", header: "Reading", cell: (r) => r.reading },
            { id: "seed", header: "Seed", numeric: true, cell: (r) => r.seed ?? "—" },
            { id: "window", header: "Window end (sim now)", cell: (r) => <Timestamp value={r.sim_now} /> },
            { id: "created", header: "Loaded", cell: (r) => <Timestamp value={r.created_at} /> },
            { id: "by", header: "By", cell: (r) => r.created_by },
            { id: "slo", header: "", align: "right", cell: () => <Link className="text-accent underline" to="/slo">SLO</Link> },
          ]}
        />
      </Panel>
    </div>
  );
}
