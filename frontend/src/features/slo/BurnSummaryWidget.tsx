// Owner: Milon. Overview widget: the three worst burns among open incidents, and budget left.
import { Link } from "react-router-dom";
import { Empty, Panel, SeverityBadge, Skeleton, Table } from "../../ui";
import { useSloOverview } from "./api";
import { burn } from "./format";
import { BudgetMeter } from "./viz";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";

interface IncidentLite {
  id: string;
  service: string;
  status: string;
  severity: string;
  sli: { single_window_burn: number; budget_remaining_ratio: number; tiers: { tier: number; firing: boolean }[] } | null;
}

export default function BurnSummaryWidget() {
  const incidents = useQuery({ queryKey: ["incidents", "burn-widget"], queryFn: () => api.get<IncidentLite[]>("/incidents") });
  const overview = useSloOverview();
  const worst = (incidents.data ?? [])
    .filter((i) => i.status !== "RESOLVED" && i.sli)
    .sort((a, b) => (b.sli!.single_window_burn ?? 0) - (a.sli!.single_window_burn ?? 0))
    .slice(0, 3);
  const services = overview.data?.services ?? [];

  return (
    <Panel
      title="Worst burn"
      description={services.length ? "Open incidents by burn, and budget left per service" : "No five-minute run measured yet."}
      actions={<Link className="text-accent underline" to="/slo">SLO page</Link>}
      flush
    >
      {services.length > 0 && (
        <ul className="m-0 grid list-none grid-cols-1 gap-x-6 gap-y-2 border-b border-border p-4 md:grid-cols-2">
          {services.map((s) => (
            <li key={s.service} className="flex items-center gap-3">
              <span className="w-36 shrink-0 truncate font-mono">{s.service}</span>
              <div className="flex-1"><BudgetMeter remaining={s.budget_remaining_ratio} compact /></div>
            </li>
          ))}
        </ul>
      )}
      {incidents.isLoading ? (
        <Skeleton variant="rows" count={3} label="Loading burn" />
      ) : worst.length === 0 ? (
        <Empty title="No open incident is burning budget" hint="Replay a scenario to see one." />
      ) : (
        <Table
          label="Worst burning incidents"
          rows={worst}
          rowKey={(i) => i.id}
          columns={[
            {
              // the service sits under the ID, so the six facts fit a half-width panel without scrolling
              id: "id",
              header: "Incident",
              mono: true,
              cell: (i) => (
                <span className="flex flex-col">
                  <Link className="text-accent underline" to={`/incidents/${i.id}`}>{i.id}</Link>
                  <span className="text-text-3">{i.service}</span>
                </span>
              ),
            },
            { id: "sev", header: "Severity", cell: (i) => <SeverityBadge severity={i.severity} /> },
            { id: "burn", header: "Burn", numeric: true, cell: (i) => burn(i.sli!.single_window_burn) },
            { id: "tiers", header: "Tiers", cell: (i) => i.sli!.tiers.filter((t) => t.firing).map((t) => t.tier).join(", ") || "none" },
            { id: "budget", header: "Budget left", cell: (i) => <BudgetMeter remaining={i.sli!.budget_remaining_ratio} compact /> },
          ]}
        />
      )}
    </Panel>
  );
}
