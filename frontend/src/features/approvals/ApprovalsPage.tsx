// Owner: Ebratul. Every step waiting for a human, with the guard that held it and the time left before
// it escalates (R15), and the in-app notifications. An approval covers one step with its exact arguments.
import { useState } from "react";
import { Link } from "react-router-dom";
import { CheckSquare, History, Hourglass } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useRole } from "../../app/role";
import {
  ActionKindBadge,
  ApprovalBadge,
  Badge,
  Banner,
  Button,
  ConfirmDialog,
  Mono,
  PAGES,
  PageHeader,
  Panel,
  Select,
  Skeleton,
  Table,
  Timestamp,
  type Column,
} from "../../ui";
import {
  errorInfo,
  useControls,
  usePendingApprovals,
  useWrite,
  verdictLabel,
  verdictTone,
  type ApprovalRow,
  type PendingApproval,
} from "../plan/api";
import { ActionArgs, ErrorBanner, GuardChain } from "../plan/parts";
import { Countdown } from "./Countdown";
import NotificationsPanel from "./NotificationsPanel";

type Decision = "approve" | "reject" | "escalate";
const verb: Record<Decision, string> = { approve: "Approve", reject: "Reject", escalate: "Escalate" };

const page = PAGES.find((p) => p.path === "/approvals")!;

export default function ApprovalsPage() {
  const { role } = useRole();
  const pending = usePendingApprovals();
  const controls = useControls();
  const [deciding, setDeciding] = useState<{ row: PendingApproval; decision: Decision } | null>(null);
  const [past, setPast] = useState<"approved" | "rejected" | "timed_out">("approved");

  const approvers = controls.data?.roles.approvers ?? ["platform", "sre"];
  const block = approvers.includes(role) ? undefined : `Approval needs role ${approvers.join(" or ")}`;
  const decide = useWrite(
    (v: { row: PendingApproval; decision: Decision; rationale: string }) =>
      api.post(`/incidents/${v.row.incident_id}/approvals`, {
        action_id: v.row.action_id,
        decision: v.decision,
        rationale: v.rationale,
      }),
    deciding?.row.incident_id,
  );

  const columns: Column<PendingApproval>[] = [
    {
      id: "incident",
      header: "Incident",
      cell: (r) => (
        <Link
          to={`/incidents/${r.incident_id}#plan`}
          className="whitespace-nowrap font-mono text-accent underline-offset-2 hover:underline"
        >
          {r.incident_id}
        </Link>
      ),
    },
    {
      id: "step",
      header: "Step",
      cell: (r) => (
        <div className="flex min-w-0 max-w-[300px] flex-col">
          {r.action?.kind ? <ActionKindBadge kind={r.action.kind} /> : <Mono>{r.action_id}</Mono>}
          <span className="truncate" title={r.action?.target}>
            <Mono muted>{r.action?.target}</Mono>
          </span>
        </div>
      ),
    },
    {
      id: "held",
      header: "Held by",
      cell: (r) => {
        const holds = (r.action?.gate ?? []).filter((d) => d.verdict !== "allow");
        if (!holds.length) return <span className="text-text-3">Autonomy level</span>;
        // Guard names here; each guard's full reason is in the expanded row and on hover.
        return (
          <div className="flex flex-wrap gap-1">
            {holds.map((d) => (
              <Badge key={d.guard} tone={verdictTone[d.verdict]} title={`${verdictLabel[d.verdict]}: ${d.reason}`}>
                <span className="font-mono">{d.guard}</span>
              </Badge>
            ))}
          </div>
        );
      },
    },
    {
      id: "left",
      header: "Time left",
      cell: (r) => (
        <div className="flex flex-col whitespace-nowrap">
          <Countdown until={r.timeout_at} />
          <span className="text-sm text-text-3">
            asked <Timestamp value={r.requested_at} />
          </span>
        </div>
      ),
      sortValue: (r) => r.timeout_at,
    },
    {
      id: "do",
      header: "",
      align: "right",
      cell: (r) => (
        <div className="flex flex-nowrap justify-end gap-2 whitespace-nowrap">
          <Button
            size="sm"
            variant="primary"
            disabledReason={block}
            hint="Lets this step run with exactly these arguments. You will be asked for a rationale."
            onClick={() => setDeciding({ row: r, decision: "approve" })}
          >
            Approve
          </Button>
          <Button
            size="sm"
            disabledReason={block}
            hint="Stops this step. The incident moves to needs review."
            onClick={() => setDeciding({ row: r, decision: "reject" })}
          >
            Reject
          </Button>
          <Button
            size="sm"
            variant="ghost"
            disabledReason={block}
            hint="Hands the incident to a person with the full evidence bundle."
            onClick={() => setDeciding({ row: r, decision: "escalate" })}
          >
            Escalate
          </Button>
        </div>
      ),
    },
  ];

  return (
    <div className="flex flex-col gap-5">
      <PageHeader title="Approvals" color={page.color} icon={CheckSquare} description={page.purpose} />
      <ErrorBanner title="Could not load approvals" error={pending.error} />
      {block && (
        <Banner tone="warning" title={`You are acting as ${role}, which cannot approve`}>
          Approve, Reject and Escalate need role {approvers.join(" or ")}. Switch "Acting as" at the top right.
        </Banner>
      )}
      <Panel
        color="plum"
        icon={Hourglass}
        title="Waiting for a decision"
        description={
          controls.data
            ? `Approvers: ${approvers.join(", ")} · unanswered requests escalate after ${controls.data.limits.approval_timeout_minutes} min`
            : undefined
        }
        flush
      >
        {pending.isLoading ? (
          <Skeleton variant="rows" count={3} label="Loading approvals" />
        ) : (
          <Table
            label="Pending approvals"
            rows={pending.data ?? []}
            rowKey={(r) => r.action_id}
            columns={columns}
            defaultSort={{ id: "left", dir: "asc" }}
            renderExpanded={(r) =>
              r.action ? (
                <div className="grid grid-cols-1 gap-4 py-1 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
                  <GuardChain gate={r.action.gate} />
                  <ActionArgs action={r.action} />
                </div>
              ) : null
            }
            empty="No step is waiting for approval. Held steps appear here with the guard that held them."
          />
        )}
      </Panel>

      <NotificationsPanel />

      <Panel
        color="slate"
        icon={History}
        title="Decided"
        actions={
          <Select
            aria-label="Decision"
            className="w-36 sm:w-44"
            value={past}
            onChange={(e) => setPast(e.target.value as typeof past)}
            options={[
              { value: "approved", label: "Approved" },
              { value: "rejected", label: "Rejected" },
              { value: "timed_out", label: "Timed out" },
            ]}
          />
        }
        flush
      >
        <DecidedTable state={past} />
      </Panel>

      <ConfirmDialog
        open={deciding !== null}
        onCancel={() => {
          setDeciding(null);
          decide.reset();
        }}
        title={deciding ? `${verb[deciding.decision]} ${deciding.row.action?.kind ?? deciding.row.action_id} for ${deciding.row.incident_id}` : ""}
        description="Recorded with your role. Changed arguments later need a new approval."
        confirmLabel={deciding ? verb[deciding.decision] : ""}
        tone={deciding?.decision === "approve" ? "primary" : "danger"}
        reasonLabel="Rationale"
        error={errorInfo(decide.error)?.message}
        loading={decide.isPending}
        onConfirm={async (rationale) => {
          if (!deciding) return;
          await decide.mutateAsync({ ...deciding, rationale });
          setDeciding(null);
        }}
      >
        {deciding?.row.action && <ActionArgs action={deciding.row.action} />}
      </ConfirmDialog>
    </div>
  );
}

function DecidedTable({ state }: { state: string }) {
  const rows = useQuery({
    queryKey: ["approvals", state],
    queryFn: () => api.get<ApprovalRow[]>(`/approvals?state=${state}`),
  });
  const columns: Column<ApprovalRow>[] = [
    {
      id: "incident",
      header: "Incident",
      cell: (r) => (
        <Link to={`/incidents/${r.incident_id}#plan`} className="font-mono text-accent underline-offset-2 hover:underline">
          {r.incident_id}
        </Link>
      ),
    },
    { id: "action", header: "Action", cell: (r) => <Mono>{r.action_id}</Mono> },
    { id: "state", header: "State", cell: (r) => <ApprovalBadge state={r.state} /> },
    { id: "by", header: "Decided by", cell: (r) => (r.approver ? `${r.approver} (${r.role})` : "Timeout") },
    { id: "why", header: "Rationale", cell: (r) => <span className="text-text-2">{r.rationale}</span> },
    { id: "at", header: "Decided", cell: (r) => <Timestamp value={r.decided_at} />, sortValue: (r) => r.decided_at },
  ];
  if (rows.isLoading) return <Skeleton variant="rows" count={2} label="Loading decisions" />;
  return (
    <Table
      label="Decided approvals"
      rows={rows.data ?? []}
      rowKey={(r) => r.action_id}
      columns={columns}
      defaultSort={{ id: "at", dir: "desc" }}
      empty="Nothing decided in this state yet."
    />
  );
}
