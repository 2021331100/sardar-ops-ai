// Owner: Sagor. On-call single screen: what is burning, what is broken, what is waiting, platform state,
// and the open incidents.
import { ArrowRight, CheckSquare, FlaskConical, LayoutGrid, ListTree, type LucideIcon } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { Empty, Mono, PAGES, SECTION, cx, type SectionFamily, PageHeader, Panel, SeverityBadge, StatusBadge, Table, Timestamp, type Column } from "../../ui";
import ActiveCausesWidget from "../cause/ActiveCausesWidget";
import PendingApprovalsWidget from "../approvals/PendingApprovalsWidget";
import { useIncidents, type IncidentDoc } from "../incidents/api";
import { usePendingApprovals } from "../plan/api";
import { useRuns } from "../slo/api";
import PlatformStatusWidget from "../platform/PlatformStatusWidget";
import BurnSummaryWidget from "../slo/BurnSummaryWidget";

const page = PAGES.find((p) => p.path === "/")!;

const RANK: Record<string, number> = { "SEV-1": 0, "SEV-2": 1, "SEV-3": 2, UNATTRIBUTED: 3 };

const columns: Column<IncidentDoc>[] = [
  { id: "id", header: "ID", mono: true, cell: (i) => <Mono>{i.id}</Mono>, width: 112 },
  { id: "severity", header: "Severity", cell: (i) => <SeverityBadge severity={i.severity} />, width: 120 },
  { id: "status", header: "Status", cell: (i) => <StatusBadge status={i.status} />, width: 150 },
  { id: "service", header: "Service", cell: (i) => <Mono>{i.service}</Mono> },
  { id: "summary", header: "Summary", cell: (i) => i.summary },
  { id: "opened", header: "Opened", cell: (i) => <Timestamp value={i.opened_at} showRelative />, width: 180 },
];

function OpenIncidents() {
  const { data } = useIncidents();
  const navigate = useNavigate();
  const open = (data ?? [])
    .filter((i) => i.status !== "RESOLVED")
    .sort((a, b) => (RANK[a.severity] ?? 9) - (RANK[b.severity] ?? 9) || b.opened_at.localeCompare(a.opened_at))
    .slice(0, 8);
  return (
    <Panel
      title="Open incidents"
      description={data ? `${(data ?? []).filter((i) => i.status !== "RESOLVED").length} open, most severe first` : undefined}
      actions={
        <Link to="/incidents" className="text-sm text-accent hover:underline">
          All incidents
        </Link>
      }
      flush
    >
      <Table
        label="Open incidents"
        columns={columns}
        rows={open}
        rowKey={(i) => i.id}
        onRowClick={(i) => navigate(`/incidents/${i.id}`)}
        empty={<Empty title="No open incident" hint="Replay a scenario from the Scenarios page." />}
      />
    </Panel>
  );
}

interface StepCard {
  n: number;
  to: string;
  icon: LucideIcon;
  color: SectionFamily;
  title: string;
  value: string;
  hint: string;
  urgent?: boolean;
}

/** The workflow in three cards, each with its live number and a link to where that step is done. */
function WorkflowStrip() {
  const runs = useRuns();
  const incidents = useIncidents();
  const pending = usePendingApprovals();
  const open = (incidents.data ?? []).filter((i) => i.status !== "RESOLVED" && i.status !== "ESCALATED");
  const review = open.filter((i) => i.status === "NEEDS_REVIEW").length;
  const waiting = pending.data?.length ?? 0;
  const cards: StepCard[] = [
    {
      n: 1, to: "/scenarios", icon: FlaskConical, color: "ochre", title: "Run a scenario",
      value: `${runs.data?.length ?? 0} runs`, hint: "Load a fixture and start the pipeline",
    },
    {
      n: 2, to: "/incidents", icon: ListTree, color: "sky", title: "Handle incidents",
      value: `${open.length} open`, hint: review ? `${review} need a cause review` : "Each one shows its next step", urgent: review > 0,
    },
    {
      n: 3, to: "/approvals", icon: CheckSquare, color: "plum", title: "Approve fixes",
      value: `${waiting} waiting`, hint: waiting ? "Steps held for a named person" : "Nothing held right now", urgent: waiting > 0,
    },
  ];
  return (
    <nav aria-label="Workflow" className="grid grid-cols-1 gap-3 md:grid-cols-3">
      {cards.map((c) => {
        const sec = SECTION[c.color];
        const Icon = c.icon;
        return (
          <Link
            key={c.to}
            to={c.to}
            className={cx(
              "group flex items-center gap-4 rounded-md border border-t-4 border-border bg-surface px-4 py-4 text-text shadow-panel no-underline transition-[box-shadow,border-color] duration-150 hover:shadow-raised",
              c.urgent ? "border-t-sev2" : sec.strip,
              sec.hover,
            )}
          >
            <span aria-hidden className={cx("inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-sm", sec.soft, sec.text)}>
              <Icon size={22} />
            </span>
            <span className="flex min-w-0 flex-1 flex-col">
              <span className="text-sm text-text-2">Step {c.n} · {c.title}</span>
              <span className="text-md font-semibold tabular-nums">{c.value}</span>
              <span className={cx("truncate text-sm", c.urgent ? "font-medium text-sev2" : "text-text-3")}>{c.hint}</span>
            </span>
            <ArrowRight size={18} aria-hidden className="shrink-0 text-text-3 group-hover:text-text" />
          </Link>
        );
      })}
    </nav>
  );
}

export default function OverviewPage() {
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title={page.title} color={page.color} icon={LayoutGrid} description={page.purpose} />
      <WorkflowStrip />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <BurnSummaryWidget />
        <ActiveCausesWidget />
        <PendingApprovalsWidget />
        <PlatformStatusWidget />
      </div>
      <OpenIncidents />
    </div>
  );
}
