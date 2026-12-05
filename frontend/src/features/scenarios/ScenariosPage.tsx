// Owner: Milon. /scenarios: step 1 of the workflow. Pick a scenario and run it; the live run panel follows
// the pipeline until Observe opens an incident (or finds none) and links straight to it. A replay only
// loads data; an incident opens only if the Observe stage finds an anomaly.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, FlaskConical, History, ListChecks, Play, Radar, Settings2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, api } from "../../api/client";
import {
  Badge,
  Banner,
  Button,
  Field,
  Input,
  Mono,
  PAGES,
  PageHeader,
  Panel,
  Select,
  SeverityBadge,
  Skeleton,
  StatusBadge,
  Stepper,
  Table,
  Timestamp,
  formatDuration,
  type StepState,
} from "../../ui";
import { usePlatformStatus } from "../platform/usePlatformStatus";
import { int } from "../slo/format";
import { Meter } from "../slo/viz";
import { useRuns, useScenarios, type RunSummary, type ScenarioRow } from "../slo/api";

const page = PAGES.find((p) => p.path === "/scenarios")!;

interface RunDetail extends RunSummary {
  incidents: { id: string; signature: string; status: string; severity: string }[];
}

/** After this long with an empty queue and no incident, the run is taken as finished without an anomaly. */
const SETTLE_MS = 12_000;

const HOW = [
  { n: 1, title: "Run a scenario", body: "Loads its telemetry, changes and topology as a new run." },
  { n: 2, title: "Incident opens", body: "Observe pages on a burning SLO and the agent finds the cause." },
  { n: 3, title: "Approve the fix", body: "The safety chain holds risky steps for a named person." },
  { n: 4, title: "PR, verify, close", body: "A revert PR or rollback, then recovery is checked before closure." },
];

function HowItWorks() {
  return (
    <ol className="m-0 grid list-none grid-cols-1 gap-3 p-0 sm:grid-cols-2 xl:grid-cols-4">
      {HOW.map((h) => (
        <li key={h.n} className="flex items-start gap-3 rounded-sm border border-border bg-surface px-4 py-3">
          <span
            aria-hidden
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-sec-ochre-soft font-mono text-sm font-semibold text-sec-ochre"
          >
            {h.n}
          </span>
          <span className="min-w-0">
            <span className="block font-semibold text-text">{h.title}</span>
            <span className="block text-sm text-text-2">{h.body}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}

/** The run being followed: data loaded, Observe running, then the incident(s) it opened with a link. */
function LiveRun({ run, autoOpen = false }: { run: RunSummary; autoOpen?: boolean }) {
  const navigate = useNavigate();
  const detail = useQuery({
    queryKey: ["run", run.id],
    queryFn: () => api.get<RunDetail>(`/runs/${encodeURIComponent(run.id)}`),
  });
  const status = usePlatformStatus();
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  const incidents = detail.data?.incidents ?? [];
  const queueEmpty = (status.data?.queue?.depth ?? 0) === 0;
  const age = now - new Date(run.created_at).getTime();
  const found = incidents.length > 0;
  const quiet = !found && queueEmpty && age > SETTLE_MS;

  const observe: StepState = found || quiet ? "done" : "active";
  const incident: StepState = found ? "done" : "upcoming";

  // A run started on this page goes straight to its incident: one click from scenario to the workflow.
  const first = incidents[0]?.id;
  useEffect(() => {
    if (autoOpen && first) navigate(`/incidents/${first}`);
  }, [autoOpen, first, navigate]);

  return (
    <Panel
      icon={Radar}
      color="ochre"
      tone={found ? "ok" : quiet ? "neutral" : "accent"}
      title={`Run ${run.id}`}
      description={
        <>
          Scenario <Mono>{run.scenario}</Mono> · {run.title} · started <Timestamp value={run.created_at} showRelative />
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <Stepper
          label="Run progress"
          steps={[
            { id: "load", label: "Data loaded", state: "done", detail: `${run.reading}${run.seed !== null ? `, seed ${run.seed}` : ""}` },
            {
              id: "observe",
              label: "Observe",
              state: observe,
              detail: observe === "active" ? `running ${formatDuration(Math.max(0, age))}` : found ? "anomaly found" : "no anomaly",
            },
            {
              id: "incident",
              label: "Incident",
              state: incident,
              detail: found ? `${incidents.length} opened` : quiet ? "none opened" : undefined,
            },
          ]}
        />
        {found ? (
          <ul className="m-0 flex list-none flex-col gap-2 p-0">
            {incidents.map((i) => (
              <li
                key={i.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-sm border border-l-4 border-border border-l-ok bg-ok-soft px-4 py-3"
              >
                <div className="flex min-w-0 flex-wrap items-center gap-3">
                  <Mono className="font-semibold">{i.id}</Mono>
                  <SeverityBadge severity={i.severity} />
                  <StatusBadge status={i.status} />
                  <span className="text-sm text-text-2">The next step is on the incident page.</span>
                </div>
                <Button variant="primary" onClick={() => navigate(`/incidents/${i.id}`)}>
                  Open incident
                  <ArrowRight size={18} aria-hidden />
                </Button>
              </li>
            ))}
          </ul>
        ) : quiet ? (
          <Banner tone="info" title="No anomaly in this run">
            Observe found no SLO burning fast enough to page, so no incident was opened. That is the expected result for
            a quiet scenario. Pick another one above.
          </Banner>
        ) : (
          <p className="m-0 text-text-2">
            The pipeline job is queued or running. This panel updates by itself; an incident opens only if Observe finds
            an anomaly.
          </p>
        )}
      </div>
    </Panel>
  );
}

export default function ScenariosPage() {
  const [reading, setReading] = useState("corrected");
  const [seedText, setSeedText] = useState("");
  const [options, setOptions] = useState(false);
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
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
  });
  const err = replay.error instanceof ApiError ? replay.error.body : null;
  const rows = scenarios.data ?? [];
  // record counts only: "points_per_series" is a series length, not a number of records
  const records = (s: ScenarioRow) =>
    Object.entries(s.counts).reduce((a, [k, v]) => a + (typeof v === "number" && !k.startsWith("points") ? v : 0), 0);
  const maxRecords = Math.max(1, ...rows.map(records));

  // The run to follow: the one just started here, else the latest loaded by anyone.
  const latest = useMemo(
    () => [...(runs.data ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at))[0],
    [runs.data],
  );
  const following = last ?? latest;

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Scenarios"
        color={page.color}
        icon={FlaskConical}
        description="Step 1 of the workflow. Pick a scenario and press Run: the pipeline loads it, and if Observe finds an anomaly an incident opens with a link right here."
        actions={
          <Button variant="secondary" icon={Settings2} aria-expanded={options} onClick={() => setOptions((o) => !o)}>
            {options ? "Hide options" : "Options"}
          </Button>
        }
        meta={
          <>
            <span>{rows.length} scenarios</span>
            <span>{runs.data?.length ?? 0} runs kept</span>
            <span>
              Reading <Mono>{reading}</Mono> · {seed === undefined ? "shipped fixtures" : `seed ${seed}`}
            </span>
          </>
        }
      />

      {options && (
        <Panel title="Run options" description="Most runs need neither. Changing them applies to the next Run.">
          <div className="flex flex-wrap gap-4">
            <Field label="Reading" hint="Corrected applies the errata; Part 1 reads the statement as printed">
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
        </Panel>
      )}

      {err && <Banner tone="danger" title={err.message}>{err.detail}</Banner>}
      {seedPending && (
        <Banner tone="info" title={`Seed ${listSeed} is not generated yet`}>
          The list shows the shipped fixture index. The first run with this seed generates the whole set, which can take a few minutes.
        </Banner>
      )}

      {following ? <LiveRun key={following.id} run={following} autoOpen={last !== null && following.id === last.id} /> : <HowItWorks />}

      <Panel icon={ListChecks} color="ochre" title="Pick a scenario" description="Each Run is a new run; earlier runs are kept." flush>
        {scenarios.isLoading ? (
          <Skeleton variant="rows" count={8} label="Loading scenarios" />
        ) : (
          <Table<ScenarioRow>
            label="Scenarios"
            rows={rows}
            rowKey={(s) => s.id}
            columns={[
              { id: "id", header: "ID", mono: true, cell: (s) => s.id, sortValue: (s) => s.id, width: 72 },
              {
                id: "title",
                header: "Scenario",
                cell: (s) => (
                  <div className="flex min-w-56 max-w-xl flex-col gap-1">
                    <span className="font-medium text-text">{s.title}</span>
                    <span className="flex flex-wrap items-center gap-2 text-sm text-text-3">
                      <Badge tone={s.part === "I" ? "neutral" : "info"}>Part {s.part}</Badge>
                      {s.requirements.length > 0 && <Mono muted>{s.requirements.join(", ")}</Mono>}
                    </span>
                  </div>
                ),
              },
              {
                id: "counts",
                header: "Records",
                sortValue: (s) => records(s),
                cell: (s) => (
                  <div className="flex min-w-40 items-center gap-2" title={Object.entries(s.counts).map(([k, v]) => `${k} ${v}`).join(" · ")}>
                    <Meter value={records(s) / maxRecords} label={`${int(records(s))} records`} className="flex-1" />
                    <span className="w-16 text-right font-mono tabular-nums">{int(records(s))}</span>
                  </div>
                ),
              },
              { id: "runs", header: "Runs", numeric: true, cell: (s) => s.runs, width: 72 },
              {
                id: "replay",
                header: "",
                align: "right",
                cell: (s) => (
                  <Button
                    size="sm"
                    variant="primary"
                    icon={Play}
                    loading={replay.isPending && replay.variables === s.id}
                    disabledReason={seedValid ? undefined : "Fix the seed in Options first"}
                    hint="Loads this scenario as a new run and starts the pipeline"
                    onClick={() => replay.mutate(s.id)}
                  >
                    Run
                  </Button>
                ),
              },
            ]}
          />
        )}
      </Panel>

      <Panel icon={History} color="slate" title="Run history" description="Every run is kept, newest first." flush>
        <Table<RunSummary>
          label="Runs"
          rows={runs.data ?? []}
          rowKey={(r) => r.id}
          maxHeight={360}
          defaultSort={{ id: "created", dir: "desc" }}
          empty="No run yet. Run a scenario above."
          columns={[
            { id: "id", header: "Run", mono: true, cell: (r) => r.id },
            { id: "scenario", header: "Scenario", mono: true, cell: (r) => r.scenario },
            { id: "reading", header: "Reading", cell: (r) => r.reading },
            { id: "seed", header: "Seed", numeric: true, cell: (r) => r.seed ?? "—" },
            { id: "window", header: "Window end (sim now)", cell: (r) => <Timestamp value={r.sim_now} /> },
            { id: "created", header: "Loaded", cell: (r) => <Timestamp value={r.created_at} />, sortValue: (r) => r.created_at },
            { id: "by", header: "By", cell: (r) => r.created_by },
            {
              id: "follow",
              header: "",
              align: "right",
              cell: (r) => (
                <Button size="sm" variant="ghost" onClick={() => { setLast(r); window.scrollTo({ top: 0, behavior: "smooth" }); }}>
                  Follow
                </Button>
              ),
            },
          ]}
        />
      </Panel>
      <p className="m-0 text-sm text-text-3">
        Budgets and burn for the loaded run are on the <Link to="/slo" className="text-accent hover:underline">SLO page</Link>.
      </p>
    </div>
  );
}
