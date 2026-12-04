// Owner: Ebratul. Autonomy levels (global, per incident, per action), the kill switch, budgets and the
// change history (R15). Lowering autonomy is open to everyone; raising it or turning the kill switch off
// needs a role from safety.yaml autonomy_roles. Every change needs a reason and is recorded.
import { useState } from "react";
import { Link } from "react-router-dom";
import { Gauge, History, ListChecks, ListTree, Power, SlidersHorizontal, Wallet, Wrench } from "lucide-react";
import { api } from "../../api/client";
import { useRole } from "../../app/role";
import {
  ActionKindBadge,
  AutonomyBadge,
  Badge,
  Banner,
  Button,
  ConfirmDialog,
  DiffValue,
  Field,
  Input,
  KeyValue,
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
import { errorInfo, useControls, useWrite, type ControlsView, type PolicyChange } from "../plan/api";
import { ErrorBanner } from "../plan/parts";

const LEVELS = ["L0", "L1", "L2", "L3"];
const LEVEL_OPTIONS = [
  { value: "L0", label: "L0 Observe" },
  { value: "L1", label: "L1 Suggest" },
  { value: "L2", label: "L2 Act with approval" },
  { value: "L3", label: "L3 Act within guardrails" },
];
const rank = (l: string) => LEVELS.indexOf(l);

type Change =
  | { kind: "level"; level: string; from: string; incident_id?: string; action_kind?: string; scope: string }
  | { kind: "kill"; on: boolean };

const page = PAGES.find((p) => p.path === "/controls")!;

export default function ControlsPage() {
  const { role } = useRole();
  const controls = useControls();
  const [change, setChange] = useState<Change | null>(null);
  const [globalLevel, setGlobalLevel] = useState<string | null>(null);
  const [incidentId, setIncidentId] = useState("");
  const [incidentLevel, setIncidentLevel] = useState("L0");

  const write = useWrite((c: { change: Change; reason: string }) =>
    c.change.kind === "kill"
      ? api.post<ControlsView>("/controls/kill-switch", { on: c.change.on, reason: c.reason })
      : api.put<ControlsView>("/controls/autonomy", {
          level: c.change.level,
          reason: c.reason,
          incident_id: c.change.incident_id,
          action_kind: c.change.action_kind,
        }),
  );

  if (controls.isLoading) return <Skeleton variant="rows" count={6} label="Loading controls" />;
  if (controls.error || !controls.data) return <ErrorBanner title="Could not load controls" error={controls.error} />;
  const c = controls.data;
  const privileged = c.roles.autonomy.includes(role);
  const needRole = `Needs role ${c.roles.autonomy.join(" or ")}`;

  /** Raising a level (less human control) is restricted; lowering is always allowed. */
  const levelBlock = (from: string, to: string) =>
    to === from ? "Already at this level" : rank(to) > rank(from) && !privileged ? `Raising autonomy: ${needRole.toLowerCase()}` : undefined;

  const selectedGlobal = globalLevel ?? c.level;
  const actionRows = Object.entries(c.per_action).map(([kind, level]) => ({ kind, level }));
  const incidentRows = Object.entries(c.incident_levels).map(([id, level]) => ({ id, level }));

  const historyColumns: Column<PolicyChange>[] = [
    { id: "at", header: "When", cell: (h) => <Timestamp value={h.at} />, sortValue: (h) => h.at ?? "" },
    { id: "who", header: "Who", cell: (h) => `${h.actor} (${h.role})` },
    {
      id: "what",
      header: "Change",
      cell: (h) =>
        h.type === "kill_switch_toggled" ? (
          <span>
            Kill switch <DiffValue before={h.from ? "on" : "off"} after={h.to ? "on" : "off"} />
          </span>
        ) : (
          <span className="flex items-baseline gap-2">
            <Mono muted>{h.scope ?? "global"}</Mono>
            <DiffValue before={String(h.from)} after={String(h.to)} />
          </span>
        ),
    },
    { id: "why", header: "Reason", cell: (h) => <span className="text-text-2">{h.reason}</span> },
  ];

  return (
    <div className="flex flex-col gap-5">
      <PageHeader title="Controls" color={page.color} icon={SlidersHorizontal} description={page.purpose} />

      <Panel
        color="plum"
        icon={Power}
        tone={c.kill_switch ? "sev1" : undefined}
        title="Kill switch"
        description="On: every incident is held at L0 before its next step. Nothing runs without a human."
        actions={
          c.kill_switch ? (
            <Button
              hint="Lets steps run again as the autonomy levels allow. Needs a written reason."
              onClick={() => setChange({ kind: "kill", on: false })}
              disabledReason={privileged ? undefined : `Turning the kill switch off: ${needRole.toLowerCase()}`}
            >
              Turn off
            </Button>
          ) : (
            <Button
              variant="danger"
              hint="Holds every incident at L0 before its next step. Anyone may turn it on; it needs a written reason."
              onClick={() => setChange({ kind: "kill", on: true })}
            >
              Turn on kill switch
            </Button>
          )
        }
      >
        {c.kill_switch ? (
          <Banner tone="danger" title="Kill switch is on">
            Automatic steps are stopped on every incident. Approved steps are refused with KILL_SWITCH_ON until it is turned off.
          </Banner>
        ) : (
          <span className="text-text-2">Off. Steps run as the autonomy levels below allow.</span>
        )}
      </Panel>

      <Panel color="indigo" icon={Gauge} title="Autonomy" description="The level the agent may act at, unless a step or an incident says otherwise">
        <div className="flex flex-wrap items-end gap-3">
          <KeyValue items={[{ label: "Current global level", value: <AutonomyBadge level={c.level} /> }]} />
          <Field label="New level" className="w-full sm:w-64">
            <Select value={selectedGlobal} onChange={(e) => setGlobalLevel(e.target.value)} options={LEVEL_OPTIONS} />
          </Field>
          <Button
            onClick={() => setChange({ kind: "level", level: selectedGlobal, from: c.level, scope: "global" })}
            disabledReason={levelBlock(c.level, selectedGlobal)}
          >
            Set global level
          </Button>
        </div>
      </Panel>

      {/* Side by side only on a wide screen: the per-step table needs the width for its level and its editor. */}
      <div className="grid grid-cols-1 gap-5 2xl:grid-cols-2">
        <Panel color="teal" icon={ListChecks} title="Level required per step" description="A step at or below the incident's level runs without approval" flush>
          <Table
            label="Level required per step"
            rows={actionRows}
            rowKey={(r) => r.kind}
            columns={[
              { id: "kind", header: "Step", cell: (r) => <ActionKindBadge kind={r.kind} />, sortValue: (r) => r.kind },
              { id: "level", header: "Requires", cell: (r) => <AutonomyBadge level={r.level} />, sortValue: (r) => r.level },
              {
                id: "set",
                header: "",
                align: "right",
                cell: (r) => (
                  <ActionLevelEditor
                    level={r.level}
                    // Requiring a lower level lets the agent act more: that is a raise in autonomy.
                    block={(to) => (to === r.level ? "Already at this level" : rank(to) < rank(r.level) && !privileged ? needRole : undefined)}
                    onSet={(to) => setChange({ kind: "level", level: to, from: r.level, action_kind: r.kind, scope: `action:${r.kind}` })}
                  />
                ),
              },
            ]}
          />
        </Panel>

        <Panel color="sky" icon={ListTree} title="Per-incident levels" description="Overrides the global level for one incident" flush>
          <Table
            label="Per-incident levels"
            rows={incidentRows}
            rowKey={(r) => r.id}
            columns={[
              {
                id: "id",
                header: "Incident",
                cell: (r) => (
                  <Link to={`/incidents/${r.id}#plan`} className="font-mono text-accent underline-offset-2 hover:underline">
                    {r.id}
                  </Link>
                ),
              },
              { id: "level", header: "Level", cell: (r) => <AutonomyBadge level={r.level} /> },
            ]}
            empty="No incident has its own level. Set one below."
          />
          <div className="flex flex-wrap items-end gap-3 border-t border-border px-4 py-4 sm:px-5">
            <Field label="Incident" className="w-full sm:w-40">
              <Input mono placeholder="INC-0001" value={incidentId} onChange={(e) => setIncidentId(e.target.value.trim())} />
            </Field>
            <Field label="Level" className="w-full sm:w-56">
              <Select value={incidentLevel} onChange={(e) => setIncidentLevel(e.target.value)} options={LEVEL_OPTIONS} />
            </Field>
            <Button
              onClick={() => {
                const from = c.incident_levels[incidentId] ?? c.level;
                setChange({ kind: "level", level: incidentLevel, from, incident_id: incidentId, scope: `incident:${incidentId}` });
              }}
              disabledReason={
                !incidentId
                  ? "Enter an incident ID"
                  : levelBlock(c.incident_levels[incidentId] ?? c.level, incidentLevel)
              }
            >
              Set for incident
            </Button>
          </div>
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
        <Panel color="ochre" icon={Wallet} title="Budgets and limits" description="config/safety.yaml, config/agent.yaml and config/adapters.yaml">
          <KeyValue
            items={[
              {
                label: "Remediation path",
                value:
                  c.remediation_mode === "git_pr" ? (
                    <Badge tone="accent" variant="outline">Git first: revert PR, CI, human merge, controller sync</Badge>
                  ) : (
                    <Badge tone="neutral" variant="outline">Simulated cluster: field-level roll back</Badge>
                  ),
                hint: <Mono muted>ports.remediation: {c.remediation_mode}</Mono>,
              },
              { label: "Steps per hour, whole platform", value: c.limits.max_actions_per_hour, mono: true },
              { label: "Approval timeout", value: c.limits.approval_timeout_minutes, mono: true, hint: "min, then escalate" },
              { label: "Hold after a human change", value: c.limits.human_change_hold_minutes, mono: true, hint: "min" },
              { label: "Same plan may fail verification", value: c.limits.max_identical_plans, mono: true, hint: "times, then escalate" },
              ...Object.entries(c.agent_budgets).map(([k, v]) => ({ label: <Mono muted>{k}</Mono>, value: v, mono: true })),
            ]}
          />
        </Panel>
        <Panel color="moss" icon={Wrench} title="Agent tools" description="What the model may call, by permission">
          <KeyValue
            items={Object.entries(c.tools).map(([perm, tools]) => ({
              label: <Badge tone={perm === "write" ? "sev2" : "neutral"}>{perm}</Badge>,
              value: tools.length ? tools.join(", ") : "None",
              mono: true,
            }))}
          />
        </Panel>
      </div>

      <Panel color="slate" icon={History} title="Change history" description="Newest first" flush>
        <Table
          label="Autonomy and kill switch changes"
          rows={c.history}
          rowKey={(h) => `${h.at}-${h.actor}-${h.type}-${String(h.to)}`}
          columns={historyColumns}
          empty="No change yet. Levels come from config/safety.yaml."
        />
      </Panel>

      <ConfirmDialog
        open={change !== null}
        onCancel={() => {
          setChange(null);
          write.reset();
        }}
        title={
          change?.kind === "kill"
            ? change.on
              ? "Turn on the kill switch"
              : "Turn off the kill switch"
            : change
              ? `Set ${change.scope} to ${change.level}`
              : ""
        }
        description={
          change?.kind === "kill"
            ? change.on
              ? "Every incident drops to L0 before its next step."
              : "Incidents go back to their configured levels."
            : "Recorded with your role and reason."
        }
        confirmLabel={change?.kind === "kill" ? (change.on ? "Turn on" : "Turn off") : "Apply"}
        tone={change?.kind === "kill" && change.on ? "danger" : "primary"}
        error={errorInfo(write.error)?.message}
        loading={write.isPending}
        onConfirm={async (reason) => {
          if (!change) return;
          await write.mutateAsync({ change, reason });
          setChange(null);
          setGlobalLevel(null);
        }}
      >
        {change?.kind === "level" && <DiffValue before={change.from} after={change.level} />}
      </ConfirmDialog>
    </div>
  );
}

function ActionLevelEditor({
  level,
  block,
  onSet,
}: {
  level: string;
  block: (to: string) => string | undefined;
  onSet: (to: string) => void;
}) {
  const [to, setTo] = useState(level);
  return (
    <div className="flex justify-end gap-2">
      <Select aria-label="Required level" size="sm" className="w-24" value={to} onChange={(e) => setTo(e.target.value)} options={LEVELS.map((l) => ({ value: l, label: l }))} />
      <Button size="sm" disabledReason={block(to)} onClick={() => onSet(to)}>
        Set
      </Button>
    </div>
  );
}
