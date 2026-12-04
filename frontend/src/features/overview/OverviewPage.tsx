// Owner: Sagor. On-call single screen: what is burning, what is broken, what is waiting, platform state,
// and the open incidents.
import { LayoutGrid } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { Empty, Mono, PAGES, PageHeader, Panel, SeverityBadge, StatusBadge, Table, Timestamp, type Column } from "../../ui";
import ActiveCausesWidget from "../cause/ActiveCausesWidget";
import PendingApprovalsWidget from "../approvals/PendingApprovalsWidget";
import { useIncidents, type IncidentDoc } from "../incidents/api";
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

export default function OverviewPage() {
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title={page.title} color={page.color} icon={LayoutGrid} description={page.purpose} />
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
