// Owner: Milon. Engineering-manager view: error budget each incident consumed (GET /budgets).
import { Link } from "react-router-dom";
import { Panel, SeverityBadge, StatusBadge, Table, Timestamp } from "../../ui";
import { useBudgets } from "./api";
import { int, pct } from "./format";
import { BarList, FigureTitle } from "./viz";

export function BudgetsPanel() {
  const budgets = useBudgets();
  const rows = budgets.data?.incidents ?? [];
  const byService = Object.entries(budgets.data?.by_service ?? {});
  return (
    <Panel
      title="Budget consumed by incident"
      description={
        byService.length
          ? byService.map(([s, v]) => `${s}: ${int(v)} bad requests charged`).join(" · ")
          : "Charged on user-visible failures only; excluded traffic and retry attempts are not charged."
      }
      flush
    >
      {rows.length > 0 && (
        <div className="border-b border-border p-4">
          <FigureTitle hint="share of the window's error budget, largest first">Budget burned per incident</FigureTitle>
          <BarList
            labelWidth="w-28"
            rows={[...rows]
              .filter((r) => (r.share_of_budget ?? 0) > 0)
              .sort((a, b) => (b.share_of_budget ?? 0) - (a.share_of_budget ?? 0))
              .slice(0, 8)
              .map((r) => ({
                key: r.incident_id,
                label: r.incident_id,
                value: r.share_of_budget ?? 0,
                display: `${pct(r.share_of_budget, 1)} · ${int(r.budget_consumed)}`,
                tone: r.severity === "SEV-1" ? "sev1" : r.severity === "SEV-2" ? "sev2" : "sev3",
                hint: r.service,
              }))}
            empty="No incident has charged the budget yet."
          />
        </div>
      )}
      <Table
        label="Budget per incident"
        rows={rows}
        rowKey={(r) => r.incident_id}
        empty="No incident has consumed budget yet."
        defaultSort={{ id: "consumed", dir: "desc" }}
        columns={[
          { id: "id", header: "Incident", mono: true, cell: (r) => <Link className="text-accent underline" to={`/incidents/${r.incident_id}`}>{r.incident_id}</Link> },
          { id: "service", header: "Service", mono: true, cell: (r) => r.service },
          { id: "sev", header: "Severity", cell: (r) => <SeverityBadge severity={r.severity} /> },
          { id: "status", header: "Status", cell: (r) => <StatusBadge status={r.status} /> },
          { id: "opened", header: "Opened", cell: (r) => <Timestamp value={r.opened_at} /> },
          { id: "consumed", header: "Bad requests", numeric: true, cell: (r) => int(r.budget_consumed), sortValue: (r) => r.budget_consumed ?? 0 },
          { id: "share", header: "Share of budget", numeric: true, cell: (r) => pct(r.share_of_budget, 1), sortValue: (r) => r.share_of_budget ?? 0 },
          { id: "cfg", header: "Config", mono: true, cell: (r) => r.config_version ?? "—" },
        ]}
      />
    </Panel>
  );
}
