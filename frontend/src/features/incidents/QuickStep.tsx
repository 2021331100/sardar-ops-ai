// Owner: Sagor. One-click demo path: the workflow panel's "Next step" runs the step itself (confirm cause,
// propose plan, approve, execute, verify, close) instead of only opening the tab. The same API calls the tabs
// make; the server's safety chain, roles and state machine still decide, and a refusal is shown here.
import { Zap } from "lucide-react";
import { useRef } from "react";
import { api } from "../../api/client";
import { ROLES, useRole } from "../../app/role";
import { Banner, Button } from "../../ui";
import {
  errorInfo,
  newIdempotencyKey,
  usePendingApprovals,
  usePlans,
  useWrite,
  type Saga,
} from "../plan/api";
import type { IncidentDoc } from "./api";
import type { StepId } from "./workflow";

interface Quick {
  label: string;
  hint: string;
  run: () => Promise<unknown>;
}

export default function QuickStep({
  incident: inc,
  current,
  saga,
}: {
  incident: IncidentDoc;
  current: StepId | null;
  saga: Saga | undefined;
}) {
  const { role } = useRole();
  const actor = ROLES.find((r) => r.role === role)?.actor ?? role;
  const plans = usePlans(inc.id);
  const pending = usePendingApprovals();
  const keys = useRef<Record<string, string>>({}); // a second click on the same step reuses its key (replay, not a new effect)
  const write = useWrite((fn: () => Promise<unknown>) => fn(), inc.id);

  const latest = (plans.data ?? [])[(plans.data ?? []).length - 1];
  const waiting = (pending.data ?? []).filter((p) => p.incident_id === inc.id);
  const note = `${actor} via the workflow panel`;

  let quick: Quick | null = null;
  if (current === "cause" && inc.status === "NEEDS_REVIEW" && inc.attribution?.verdict === "attributed") {
    quick = {
      label: "Confirm cause",
      hint: "Records your confirmation of the agent's attribution",
      run: () => api.post(`/incidents/${inc.id}/attribution`, { action: "confirm", rationale: `Evidence checked; confirmed by ${note}` }),
    };
  } else if (current === "plan" && ["ATTRIBUTED", "PLANNING"].includes(inc.status)) {
    quick = {
      label: "Propose plan",
      hint: "Builds the recovery ladder; each step passes the safety chain",
      run: () => api.post(`/incidents/${inc.id}/plans`, { created_by: "operator" }),
    };
  } else if (current === "approve" && waiting.length > 0) {
    const w = waiting[0];
    const what = w.action ? `${w.action.kind.replace(/_/g, " ")} on ${w.action.target}` : w.action_id;
    quick = {
      label: `Approve: ${what}`,
      hint: "Approves this exact step and its arguments, under your role",
      run: () =>
        api.post(`/incidents/${inc.id}/approvals`, {
          action_id: w.action_id,
          decision: "approve",
          rationale: `Arguments reviewed; approved by ${note}`,
        }),
    };
  } else if (current === "execute" && saga?.status !== "waiting_approval" && latest) {
    const a = latest.actions.find(
      (x) => (x.approval?.state ?? x.approval_state) === "approved" && x.kind !== "open_revert_pr",
    );
    if (a) {
      quick = {
        label: `Execute: ${a.kind.replace(/_/g, " ")}`,
        hint: "The safety chain checks it once more right before it runs",
        run: () => {
          const key = (keys.current[a.id] ??= newIdempotencyKey(a.id));
          return api.post(`/incidents/${inc.id}/actions`, { plan_id: a.plan_id, action_id: a.id, idempotency_key: key, dry_run: false });
        },
      };
    }
  } else if ((current === "verify" || current === "close") && inc.status === "VERIFYING") {
    quick = inc.verification?.recovered
      ? {
          label: "Close incident",
          hint: "Closure is a human act; records the recovery and the budget consumed",
          run: () =>
            api.post(`/incidents/${inc.id}/closure`, {
              recovery_note: `Recovery verified (cause removed, symptom resolved); closed by ${note}`,
            }),
        }
      : {
          label: "Verify recovery",
          hint: "Re-reads the SLI over the hold period: cause removed and symptom resolved, separately",
          run: () => api.post(`/incidents/${inc.id}/verification`),
        };
  }

  const err = errorInfo(write.error);
  if (!quick) return null;
  return (
    <div className="flex flex-col gap-2">
      <Button
        variant="primary"
        icon={Zap}
        hint={quick.hint}
        loading={write.isPending}
        onClick={() => write.mutate(quick!.run)}
      >
        {quick.label}
      </Button>
      {err && (
        <Banner tone="danger" title={err.message}>
          {err.detail}
        </Banner>
      )}
    </div>
  );
}
