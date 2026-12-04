/**
 * Dev-only catalogue of every design-system component (route: /__ui).
 * Values are illustrative sample data for layout review, not app logic.
 */
import { useState, type ReactNode } from "react";
import { Check, CheckSquare, Gauge, Hourglass, ListOrdered, Play, RotateCcw, ShieldCheck, ShieldOff, Wallet } from "lucide-react";
import {
  ActionKindBadge,
  ApprovalBadge,
  AutonomyBadge,
  Badge,
  Banner,
  BurnChart,
  Button,
  Checkbox,
  ConfirmDialog,
  Dialog,
  DiffValue,
  Drawer,
  Empty,
  EvidenceLink,
  Field,
  GuardBadge,
  IconButton,
  Input,
  KeyValue,
  Keyword,
  Mono,
  PAGES,
  PageHeader,
  Panel,
  SECTION,
  SafetyBadge,
  Select,
  SeverityBadge,
  Skeleton,
  Sparkline,
  Stat,
  StatusBadge,
  Table,
  Tabs,
  Textarea,
  Timeline,
  Timestamp,
  cx,
  type BurnPoint,
  type Column,
  type StatusValue,
  type TimelineItem,
} from "../index";

const SIM_NOW = "2026-12-03T02:23:00+06:00";

const tokenGroups: Array<{ name: string; tokens: string[] }> = [
  { name: "Surface", tokens: ["bg", "surface", "surface-2", "surface-3", "border", "border-strong"] },
  { name: "Text", tokens: ["text", "text-2", "text-3"] },
  { name: "Accent", tokens: ["accent", "accent-hover", "accent-soft", "accent-border"] },
  { name: "Navigation rail", tokens: ["nav-bg", "nav-surface", "nav-border", "nav-text", "nav-text-strong", "nav-accent"] },
  {
    name: "Section",
    tokens: ["leaf", "sky", "teal", "ochre", "plum", "indigo", "moss", "slate"].flatMap((f) => [`sec-${f}`, `sec-${f}-soft`]),
  },
  {
    name: "Meaning",
    tokens: [
      "sev1", "sev1-soft", "sev1-border", "sev2", "sev2-soft", "sev2-border", "sev3", "sev3-soft", "sev3-border",
      "ok", "ok-soft", "ok-border", "info", "info-soft", "info-border",
    ],
  },
];

const statuses: StatusValue[] = [
  "DETECTED",
  "ATTRIBUTING",
  "ATTRIBUTED",
  "NEEDS_REVIEW",
  "PLANNING",
  "AWAITING_APPROVAL",
  "EXECUTING",
  "VERIFYING",
  "RESOLVED",
  "ESCALATED",
];

interface SampleAction {
  id: string;
  level: number;
  name: string;
  kind: string;
  target: string;
  idem: "idempotent" | "non-idempotent" | "irreversible";
  reversible: boolean;
  note: string;
  blast: string;
  autonomy: "L0" | "L1" | "L2" | "L3";
  approval: "not_required" | "pending" | "approved" | "rejected" | "timed_out";
  guards: Array<{ guard: string; verdict: "allow" | "refuse" | "require_approval"; reason: string }>;
}

const actions: SampleAction[] = [
  {
    id: "ACT-0001",
    level: 1,
    name: "Retry with backoff",
    kind: "retry_with_backoff",
    target: "VirtualService/payments-to-ledger",
    idem: "idempotent",
    reversible: true,
    note: "Restores the previous retry policy on undo.",
    blast: "1 route",
    autonomy: "L3",
    approval: "not_required",
    guards: [{ guard: "AutonomyGuard", verdict: "allow", reason: "L3 action, incident at L2 permits it" }],
  },
  {
    id: "ACT-0002",
    level: 3,
    name: "Circuit break",
    kind: "circuit_break",
    target: "payments-api → ledger-service /v1/ledger/entries",
    idem: "idempotent",
    reversible: true,
    note: "Single route; removing the breaker restores traffic.",
    blast: "1 route",
    autonomy: "L3",
    approval: "not_required",
    guards: [{ guard: "BlastRadiusGuard", verdict: "allow", reason: "Single route on one service" }],
  },
  {
    id: "ACT-0003",
    level: 5,
    name: "Roll back",
    kind: "roll_back",
    target: "DestinationRule/ledger-service",
    idem: "idempotent",
    reversible: true,
    note: "Field-level revert of maxConnections and http1MaxPendingRequests via Git PR.",
    blast: "ledger-service callers",
    autonomy: "L2",
    approval: "pending",
    guards: [
      { guard: "HumanRecencyGuard", verdict: "require_approval", reason: "farhana.akter@kolapata.example changed this object 22 min ago (hold: 30 min)" },
      { guard: "EmergencyGuard", verdict: "require_approval", reason: "Commit message matches ^EMERGENCY-" },
      { guard: "SelfHealOwnershipGuard", verdict: "allow", reason: "Change goes through a Git PR, not out of band" },
      { guard: "IdempotencyGuard", verdict: "allow", reason: "Idempotent and reversible" },
    ],
  },
  {
    id: "ACT-0004",
    level: 7,
    name: "Escalate",
    kind: "escalate",
    target: "TEAM-LEDGER on-call",
    idem: "idempotent",
    reversible: true,
    note: "Notification only.",
    blast: "none",
    autonomy: "L1",
    approval: "not_required",
    guards: [],
  },
];

const timeline: TimelineItem[] = [
  { id: "EVT-000101", ts: "2026-12-03T02:05:04+06:00", actor: "worker", role: "system", type: "incident_detected", note: "payments-api availability burn on gateway-edge" },
  { id: "EVT-000107", ts: "2026-12-03T02:05:31+06:00", actor: "auto-agent", role: "agent", type: "cause_attributed", note: "DestinationRule/ledger-service maxConnections", before: "200", after: "20", tone: "info" },
  { id: "EVT-000112", ts: "2026-12-03T02:06:02+06:00", actor: "auto-agent", role: "agent", type: "plan_proposed", note: "PLAN-0001, 4 actions" },
  {
    id: "EVT-000113",
    ts: "2026-12-03T02:06:03+06:00",
    actor: "auto-agent",
    role: "agent",
    type: "action_refused",
    note: "Rollback held: farhana.akter@… changed this object 22 min ago (rule: human change within 30 min)",
    tone: "sev1",
  },
  { id: "EVT-000120", ts: "2026-12-03T02:09:40+06:00", actor: "sre-demo", role: "sre", type: "approval_granted", note: "Ledger team confirms the cap was a mistake", tone: "ok" },
];

function burnSeries(): BurnPoint[] {
  const start = Date.parse("2026-12-03T01:20:00+06:00");
  return Array.from({ length: 46 }, (_, i) => {
    const t = start + i * 60_000;
    const minute = i - 41; // incident onset around 02:01
    const short = minute < 0 ? 0.4 + (i % 5) * 0.1 : 142;
    const long = minute < 0 ? 0.5 : Math.min(142, ((minute + 1) / 60) * 142 + 0.5);
    return { t, long, short };
  });
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <h2 className="m-0 text-md font-semibold text-text">{title}</h2>
      {children}
    </section>
  );
}

export default function UiPreview() {
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [drawer, setDrawer] = useState<{ kind: string; id: string } | null>(null);
  const [lastDecision, setLastDecision] = useState<string>("");

  const columns: Column<SampleAction>[] = [
    { id: "level", header: "Level", numeric: true, width: 64, sortValue: (a) => a.level, cell: (a) => <Mono>{a.level}</Mono> },
    { id: "name", header: "Action", sortValue: (a) => a.name, cell: (a) => a.name },
    { id: "target", header: "Target", cell: (a) => <Mono>{a.target}</Mono> },
    { id: "safety", header: "Safety", cell: (a) => <SafetyBadge idempotencyClass={a.idem} reversible={a.reversible} note={a.note} /> },
    { id: "blast", header: "Blast radius", cell: (a) => <span className="text-text-2">{a.blast}</span> },
    { id: "autonomy", header: "Needs", cell: (a) => <AutonomyBadge level={a.autonomy} /> },
    { id: "approval", header: "Approval", cell: (a) => <ApprovalBadge state={a.approval} /> },
  ];

  return (
    <div className="min-h-screen bg-bg">
      <header className="border-b border-border bg-surface">
        <div className="mx-auto flex h-12 max-w-[1200px] items-center justify-between px-6">
          <div className="flex items-baseline gap-3">
            <h1 className="m-0 text-lg font-semibold">Design system</h1>
            <span className="text-sm text-text-3">SARDAR OPS AI · src/ui · dev only</span>
          </div>
          <span className="text-sm text-text-2">
            Sim clock <Timestamp value={SIM_NOW} />
          </span>
        </div>
      </header>

      <main className="mx-auto flex max-w-[1200px] flex-col gap-10 px-6 py-8">
        <Section title="Tokens">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {tokenGroups.map((g) => (
              <Panel key={g.name} title={g.name}>
                <div className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-2">
                  {g.tokens.map((t) => (
                    <div key={t} className="flex items-center gap-2">
                      <span className="h-6 w-6 shrink-0 rounded-sm border border-border" style={{ background: `var(--${t})` }} />
                      <Mono muted>--{t}</Mono>
                    </div>
                  ))}
                </div>
              </Panel>
            ))}
          </div>
          <Panel title="Type">
            <div className="flex flex-col gap-2">
              <p className="m-0 text-lg font-semibold">Page title · 26px / 600</p>
              <p className="m-0 text-md font-semibold">Section title · 18px / 600</p>
              <p className="m-0 text-base">Body · 16px / 24px. Rollback held: farhana.akter@… changed this object 4 min ago.</p>
              <p className="m-0 text-sm text-text-2">Secondary · 14px / 20px</p>
              <p className="m-0">
                <Mono>Mono · trafficPolicy.connectionPool.tcp.maxConnections · a41f9c2 · 4,260 / 30,000</Mono>
              </p>
            </div>
          </Panel>
        </Section>

        <Section title="Section colours and page header">
          <PageHeader
            title="Approvals"
            color="plum"
            icon={CheckSquare}
            description="Steps the safety chain held for a person. Approve, reject or escalate each one, with your reason."
            actions={<Button variant="primary">Main action</Button>}
          />
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {PAGES.map((p) => (
              <div key={p.path} className={cx("rounded-md border p-4", SECTION[p.color].soft, SECTION[p.color].border)}>
                <div className={cx("font-semibold", SECTION[p.color].text)}>{p.title}</div>
                <Mono muted>--sec-{p.color}</Mono>
              </div>
            ))}
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <Panel color="plum" icon={Hourglass} title="Waiting for a decision" description="color=plum, icon">
              A tinted header names the block.
            </Panel>
            <Panel color="indigo" icon={Gauge} title="Autonomy" description="color=indigo">
              Each block of a page gets its own family.
            </Panel>
            <Panel color="ochre" icon={Wallet} tone="sev1" title="Budgets" description="color=ochre, tone=sev1">
              A meaning tone still wins the top strip.
            </Panel>
          </div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Default card" value="14.2" unit="/min" hint="last 5 min" />
            <Stat label="Breach" value="142" unit="×" tone="sev1" hint="page ≥ 14.4×" />
            <Stat label="Section card" value="3" color="teal" hint="color=teal" />
            <Stat label="Plain" value="0" plain hint="plain, no card" />
          </div>
        </Section>

        <Section title="Buttons">
          <Panel>
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="primary" icon={Check} hint="Lets this exact step run with these arguments">
                Approve
              </Button>
              <Button variant="secondary" icon={Play}>
                Dry-run
              </Button>
              <Button variant="danger" icon={ShieldOff}>
                Kill switch
              </Button>
              <Button variant="ghost">Mark read</Button>
              <Button variant="primary" loading>
                Executing
              </Button>
              <Button variant="primary" disabledReason="Close needs a recorded verification (VERIFICATION_MISSING)">
                Close incident
              </Button>
              <Button size="sm" variant="secondary" icon={RotateCcw}>
                Small
              </Button>
              <IconButton label="Re-run verification" icon={RotateCcw} />
              <Button variant="secondary" disabled>
                Blocked
              </Button>
            </div>
            <p className="m-0 mt-3 text-sm text-text-2">
              Every button has a fill and an edge at rest. Hover deepens the fill and lifts it 1px; pressing sets it
              down. A blocked button turns grey and keeps its reason on hover. In a panel header a link looks like
              the secondary button; an ID link (<a href="#ids" className="font-mono">INC-0003</a>) is a chip.
            </p>
          </Panel>
        </Section>

        <Section title="Badges">
          <Panel>
            <div className="flex flex-col gap-3">
              <div className="flex flex-wrap gap-2">
                <SeverityBadge severity="SEV-1" />
                <SeverityBadge severity="SEV-2" />
                <SeverityBadge severity="SEV-3" />
                <SeverityBadge severity="UNATTRIBUTED" />
              </div>
              <div className="flex flex-wrap gap-2">
                {statuses.map((s) => (
                  <StatusBadge key={s} status={s} />
                ))}
              </div>
              <div className="flex flex-wrap gap-2">
                <SafetyBadge idempotencyClass="idempotent" reversible />
                <SafetyBadge idempotencyClass="non-idempotent" reversible />
                <SafetyBadge idempotencyClass="irreversible" reversible={false} note="Deleting a namespace cannot be undone." />
              </div>
              <div className="flex flex-wrap gap-2">
                <AutonomyBadge level="L0" />
                <AutonomyBadge level="L1" />
                <AutonomyBadge level="L2" />
                <AutonomyBadge level="L3" />
                <ApprovalBadge state="pending" />
                <ApprovalBadge state="approved" />
                <ApprovalBadge state="timed_out" />
                <Badge tone="info" mono>
                  reading: corrected
                </Badge>
              </div>
              <div className="flex flex-wrap gap-2">
                {["retry_with_backoff", "circuit_break", "fall_back", "roll_back", "open_revert_pr", "quarantine", "load_shed", "escalate"].map((k) => (
                  <ActionKindBadge key={k} kind={k} />
                ))}
              </div>
              <div className="flex flex-wrap gap-2">
                {["human_recency", "emergency", "self_heal_ownership", "sync_window", "idempotency", "blast_radius", "autonomy", "action_budget", "approval"].map((g) => (
                  <GuardBadge key={g} guard={g} />
                ))}
                <Keyword color="teal">maxConnections</Keyword>
              </div>
            </div>
          </Panel>
        </Section>

        <Section title="Banners">
          <div className="flex flex-col gap-2">
            <Banner tone="degraded" title="Read-only degraded mode">
              The audit store is unreachable. Analysis continues; execute, approve and close are disabled until it recovers.
            </Banner>
            <Banner tone="warning" title="AI unavailable: attribution by rules" action={<Button size="sm">Open manual review</Button>}>
              The reasoning adapter's breaker is open after 3 timeouts. Inputs are preserved.
            </Banner>
            <Banner tone="danger" title="Self-heal conflict on DestinationRule/ledger-service">
              argocd/mesh-sync reverts out-of-band changes within 30 s. Remediation must go through a Git PR.
            </Banner>
            <Banner tone="info" title="Long-window assumption">
              The 5-minute fixture has no 1-hour history; the prior 55 minutes are assumed clean.
            </Banner>
          </div>
        </Section>

        <Section title="Panel, KeyValue, Stat">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-[2fr_3fr]">
            <Panel title="Attributed cause" description="unconfirmed · tone=accent" tone="accent">
              <KeyValue
                items={[
                  { label: "Object", value: "DestinationRule/ledger-service", mono: true },
                  { label: "Field", value: "trafficPolicy.connectionPool.tcp.maxConnections", mono: true },
                  { label: "Change", value: <DiffValue before="200" after="20" /> },
                  { label: "Commit", value: "a41f9c2", mono: true, hint: "infra/mesh" },
                  { label: "Author", value: "farhana.akter@kolapata.example" },
                  { label: "Committed", value: <Timestamp value="2026-12-03T02:01:00+06:00" now={SIM_NOW} showRelative /> },
                  { label: "Merged by", value: null },
                ]}
              />
            </Panel>
            <Panel title="gateway-edge · availability" description="objective 99.9% · 30 d · tone=sev1" tone="sev1">
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                <Stat label="User-visible SLI" value="85.80" unit="%" hint="4,260 / 30,000 failed" />
                <Stat label="Burn (5m)" value="142" unit="×" tone="sev1" delta="page ≥ 14.4×" deltaTone="bad" />
                <Stat label="Burn (1h)" value="11.8" unit="×" hint="prior 55 min assumed clean" />
                <Stat label="Budget left" value="98.36" unit="%" delta="−1.64%" deltaTone="bad" />
              </div>
              <div className="mt-4 flex items-center gap-3">
                <span className="text-sm text-text-2">Short-window burn, last 30 min</span>
                <Sparkline label="Short-window burn" values={[0.4, 0.5, 0.4, null, 0.6, 0.5, 9, 142, 142, 141]} threshold={14.4} className="text-sev1" />
              </div>
            </Panel>
          </div>
        </Section>

        <Section title="Table (sortable, expandable guard chain, row click)">
          <Panel title="Plan PLAN-0001" description="least to most invasive" flush actions={<Button size="sm" variant="secondary">Edit plan</Button>}>
            <Table
              label="Recovery ladder"
              columns={columns}
              rows={actions}
              rowKey={(a) => a.id}
              defaultSort={{ id: "level", dir: "asc" }}
              defaultExpanded={["ACT-0003"]}
              renderExpanded={(a) =>
                a.guards.length === 0 ? null : (
                  <ol className="m-0 flex list-none flex-col gap-1 p-0">
                    {a.guards.map((g) => (
                      <li key={g.guard} className="grid grid-cols-[180px_130px_minmax(0,1fr)] gap-3">
                        <Mono>{g.guard}</Mono>
                        <Badge tone={g.verdict === "allow" ? "ok" : g.verdict === "refuse" ? "sev1" : "sev2"}>
                          {g.verdict === "require_approval" ? "Requires approval" : g.verdict === "allow" ? "Allow" : "Refuse"}
                        </Badge>
                        <span className="text-text-2">{g.reason}</span>
                      </li>
                    ))}
                  </ol>
                )
              }
            />
          </Panel>
          <Panel title="Empty and loading" flush>
            <Table
              label="Empty example"
              columns={columns}
              rows={[]}
              rowKey={(a) => a.id}
              empty={<Empty title="No plan proposed yet." hint="A plan appears once the cause is attributed." />}
            />
            <Skeleton variant="rows" count={3} />
          </Panel>
        </Section>

        <Section title="Tabs">
          <Panel>
            <Tabs
              tabs={[
                { id: "summary", label: "Summary", content: <p className="m-0 text-text-2">Summary tab content.</p> },
                { id: "plan", label: "Plan & actions", count: 4, color: "indigo", icon: ListOrdered, content: <p className="m-0 text-text-2">Plan tab content: tab color=indigo.</p> },
                { id: "verify", label: "Verify & close", color: "teal", icon: ShieldCheck, content: <p className="m-0 text-text-2">Verify tab content: tab color=teal.</p> },
                { id: "history", label: "History", content: <Skeleton count={4} /> },
                { id: "learn", label: "Learn", disabled: true, content: null },
              ]}
            />
          </Panel>
        </Section>

        <Section title="Timeline, evidence, time">
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-[3fr_2fr]">
            <Panel title="History" description="INC-0001">
              <Timeline items={timeline} now={SIM_NOW} />
            </Panel>
            <Panel title="Evidence">
              <div className="flex flex-col items-start gap-1.5">
                <EvidenceLink kind="metric" id="MET-A-0004" note="upstream_rq_pending_overflow" onOpen={setDrawer} />
                <EvidenceLink kind="log" id="LOG-A-0002" note="UO, reporter=source" onOpen={setDrawer} />
                <EvidenceLink kind="span" id="SPAN-A-0003" note="CLIENT 503, no SERVER span" onOpen={setDrawer} />
                <EvidenceLink kind="change" id="CFG-014" note="a41f9c2" onOpen={setDrawer} />
                <EvidenceLink kind="query" id="Q-17" note="PromQL" />
              </div>
              <div className="mt-4 flex flex-col gap-1 text-sm text-text-2">
                <span>
                  Full: <Timestamp value="2026-12-03T02:01:00+06:00" now={SIM_NOW} />
                </span>
                <span>
                  Time only: <Timestamp value="2026-12-03T02:01:00+06:00" format="time" />
                </span>
                <span>
                  Missing: <Timestamp value={null} />
                </span>
              </div>
            </Panel>
          </div>
        </Section>

        <Section title="Forms and dialogs">
          <Panel>
            <div className="grid max-w-[640px] grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="Target" hint="Object/name">
                <Input mono defaultValue="DestinationRule/ledger-service" />
              </Field>
              <Field label="Autonomy level">
                <Select
                  defaultValue="L2"
                  options={[
                    { value: "L0", label: "L0 · observe" },
                    { value: "L1", label: "L1 · suggest" },
                    { value: "L2", label: "L2 · act with approval" },
                    { value: "L3", label: "L3 · act within guardrails" },
                  ]}
                />
              </Field>
              <Field label="maxConnections" error="Must be a positive integer">
                <Input mono defaultValue="-5" />
              </Field>
              <Field label="Note">
                <Textarea placeholder="Optional" rows={2} />
              </Field>
            </div>
            <div className="mt-3 flex flex-wrap gap-6">
              <Checkbox mono label="canary-route" defaultChecked hint="Exclude requests with is_canary = true" />
              <Checkbox mono label="retried-attempt" hint="Count only the first attempt of each request" />
              <Checkbox label="Disabled" disabled />
            </div>
            <div className="mt-4 flex flex-wrap items-center gap-2">
              <Button variant="primary" onClick={() => setConfirmOpen(true)}>
                Approve rollback…
              </Button>
              <Button onClick={() => setDialogOpen(true)}>Open dialog</Button>
              {lastDecision && <span className="text-sm text-text-2">Recorded reason: “{lastDecision}”</span>}
            </div>
          </Panel>
        </Section>

        <Section title="Burn chart">
          <Panel title="Tier 1 · page at 14.4×" description="gateway-edge · payments-api">
            <BurnChart data={burnSeries()} threshold={14.4} longLabel="1h" shortLabel="5m" note="Long window before 02:00 assumes the prior 55 min were clean." />
          </Panel>
        </Section>
      </main>

      <ConfirmDialog
        open={confirmOpen}
        onCancel={() => setConfirmOpen(false)}
        onConfirm={async (reason) => {
          await new Promise((r) => setTimeout(r, 600));
          setLastDecision(reason);
          setConfirmOpen(false);
        }}
        title="Approve ACT-0003: roll back"
        description="Approves this exact action and arguments. Changing the arguments needs a new approval."
        confirmLabel="Approve"
      >
        <KeyValue
          items={[
            { label: "Target", value: "DestinationRule/ledger-service", mono: true },
            { label: "Change", value: <DiffValue before="20" after="200" /> },
            { label: "Held by", value: "HumanRecencyGuard, EmergencyGuard" },
          ]}
        />
      </ConfirmDialog>

      <Dialog
        open={dialogOpen}
        onClose={() => setDialogOpen(false)}
        title="Edit action arguments"
        footer={
          <>
            <Button onClick={() => setDialogOpen(false)}>Cancel</Button>
            <Button variant="primary" onClick={() => setDialogOpen(false)}>
              Save as new plan
            </Button>
          </>
        }
      >
        <p className="m-0 text-text-2">An edit creates a new plan and is recorded as a correction.</p>
      </Dialog>

      <Drawer open={drawer !== null} onClose={() => setDrawer(null)} title="Evidence" subtitle={drawer && <Mono>{`${drawer.kind} · ${drawer.id}`}</Mono>}>
        <p className="m-0 text-text-2">The owning feature loads the record from GET /api/evidence/{"{kind}"}/{"{id}"} and renders it here.</p>
      </Drawer>
    </div>
  );
}
