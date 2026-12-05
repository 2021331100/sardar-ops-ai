// Owner: Sagor. Incident list: ID, severity, status, service, summary, opened (BST), bad requests charged to the budget; filter chips.
import { useMemo } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ListTree } from "lucide-react";
import { Badge, Empty, Mono, PageHeader, PAGES, Panel, SeverityBadge, Skeleton, StatusBadge, Table, Timestamp, type Column } from "../../ui";
import { int } from "../slo/format";
import { useIncidents, type IncidentDoc } from "./api";

const page = PAGES.find((p) => p.path === "/incidents")!;

const SEVERITIES = ["SEV-1", "SEV-2", "SEV-3", "UNATTRIBUTED"];
const STATUSES = [
  "DETECTED",
  "ATTRIBUTING",
  "NEEDS_REVIEW",
  "ATTRIBUTED",
  "PLANNING",
  "AWAITING_APPROVAL",
  "EXECUTING",
  "VERIFYING",
  "RESOLVED",
  "ESCALATED",
];

const columns: Column<IncidentDoc>[] = [
  { id: "id", header: "ID", mono: true, cell: (i) => <Mono>{i.id}</Mono>, sortValue: (i) => i.id, width: 124 },
  {
    id: "severity",
    header: "Severity",
    cell: (i) => <SeverityBadge severity={i.severity} />,
    sortValue: (i) => (SEVERITIES.indexOf(i.severity) + 10) % 10,
    width: 120,
  },
  { id: "status", header: "Status", cell: (i) => <StatusBadge status={i.status} />, sortValue: (i) => i.status, width: 150 },
  { id: "service", header: "Service", cell: (i) => <Mono>{i.service}</Mono>, sortValue: (i) => i.service },
  {
    id: "summary",
    header: "Summary",
    cell: (i) => (
      <span>
        {i.summary}
        {i.recurrence_of && (
          <Badge tone="sev2" variant="outline" className="ml-2" title={`Same signature as ${i.recurrence_of}`}>
            Recurrence
          </Badge>
        )}
      </span>
    ),
  },
  {
    id: "opened",
    header: "Opened",
    cell: (i) => <Timestamp value={i.opened_at} />,
    sortValue: (i) => i.opened_at,
    width: 180,
  },
  {
    id: "budget",
    header: "Bad requests",
    cell: (i) => int(i.budget_consumed),
    sortValue: (i) => i.budget_consumed ?? -1,
    numeric: true,
    width: 140,
  },
];

function Chips({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: string[];
  value: string | null;
  onChange: (v: string | null) => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-1" role="group" aria-label={label}>
      <span className="mr-1 text-sm text-text-3">{label}</span>
      {options.map((o) => {
        const on = value === o;
        return (
          <button
            key={o}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(on ? null : o)}
            className={`h-6 rounded-sm border px-2 text-sm ${
              on ? "border-accent bg-accent-soft text-accent" : "border-border bg-surface text-text-2 hover:bg-surface-2"
            }`}
          >
            {o.replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase())}
          </button>
        );
      })}
    </div>
  );
}

export default function IncidentsPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const filters = { severity: params.get("severity") ?? undefined, status: params.get("status") ?? undefined };
  const { data, isLoading, isError, error } = useIncidents(filters);

  const set = (key: string) => (v: string | null) => {
    const next = new URLSearchParams(params);
    if (v) next.set(key, v);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const open = useMemo(() => (data ?? []).filter((i) => i.status !== "RESOLVED").length, [data]);

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Incidents" color={page.color} icon={ListTree} description={page.purpose} />
      <div className="flex flex-col gap-2">
        <Chips label="Severity" options={SEVERITIES} value={filters.severity ?? null} onChange={set("severity")} />
        <Chips label="Status" options={STATUSES} value={filters.status ?? null} onChange={set("status")} />
      </div>
      <Panel
        title="All incidents"
        description={data ? `${data.length} shown, ${open} not resolved` : undefined}
        flush
      >
        {isLoading ? (
          <Skeleton variant="rows" count={6} label="Loading incidents" />
        ) : isError ? (
          <Empty title="Could not load incidents" hint={(error as Error).message} />
        ) : (
          <Table
            label="Incidents"
            columns={columns}
            rows={data ?? []}
            rowKey={(i) => i.id}
            onRowClick={(i) => navigate(`/incidents/${i.id}`)}
            defaultSort={{ id: "opened", dir: "desc" }}
            empty={
              <Empty
                title={filters.severity || filters.status ? "No incident matches these filters" : "No incidents yet"}
                hint={filters.severity || filters.status ? "Clear a filter chip." : "Replay a scenario from the Scenarios page."}
              />
            }
          />
        )}
      </Panel>
    </div>
  );
}
