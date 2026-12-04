// Owner: Omi. Cause tab: the attributed change or the reason for declining, every claim linked to its
// evidence, ranked candidates, what was ruled out, and the human review (confirm, correct, decline)
// with an optional rule that Learn applies to later incidents (R2, R3, R14).
import { useState } from "react";
import { api } from "../../api/client";
import {
  Badge,
  Banner,
  Button,
  DiffValue,
  Dialog,
  Empty,
  EvidenceLink,
  Field,
  Input,
  KeyValue,
  Mono,
  Panel,
  Select,
  Skeleton,
  Table,
  Textarea,
} from "../../ui";
import {
  errorText,
  intentLabel,
  useAttribution,
  useIncidentLite,
  useWrite,
  verdictLabel,
  verdictTone,
  type Attribution,
  type Candidate,
  type EvidenceRef,
  type LearnedRule,
} from "./api";
import { EvidenceDrawer, type OpenRef } from "./EvidenceDrawer";

type Action = "confirm" | "correct" | "decline";

function Evidence({ refs, onOpen }: { refs: EvidenceRef[]; onOpen: (r: OpenRef) => void }) {
  if (!refs.length) return <span className="text-text-3">No evidence cited</span>;
  return (
    <span className="flex flex-wrap gap-2">
      {refs.map((r) => (
        <EvidenceLink
          key={`${r.kind}:${r.id}`}
          kind={r.kind}
          id={r.id}
          note={r.note}
          onOpen={() => onOpen({ kind: r.kind, id: r.id, query: r.query, note: r.note })}
        />
      ))}
    </span>
  );
}

function List({ items, empty }: { items: string[]; empty: string }) {
  if (!items.length) return <p className="text-text-3">{empty}</p>;
  return (
    <ul className="flex list-disc flex-col gap-1 pl-5">
      {items.map((t, i) => (
        <li key={i}>{t}</li>
      ))}
    </ul>
  );
}

export default function CauseTab({ incidentId }: { incidentId: string }) {
  const att = useAttribution(incidentId);
  const incident = useIncidentLite(incidentId);
  const [opened, setOpened] = useState<OpenRef | null>(null);
  const [review, setReview] = useState<Action | null>(null);

  if (att.isLoading) return <Skeleton variant="rows" count={6} label="Loading the attribution" />;
  const loadErr = errorText(att.error);
  if (loadErr)
    return (
      <Banner tone="danger" title="Could not load the attribution">
        {loadErr.message}
      </Banner>
    );
  const a = att.data;
  if (!a)
    return (
      <Panel title="Cause">
        <Empty
          title="No attribution yet"
          hint="The attribute stage runs after detection; this tab fills in when it has decided or declined."
        />
      </Panel>
    );

  const degraded = a.produced_by.includes("AI_UNAVAILABLE");
  const runId = incident.data?.run_id;

  return (
    <div className="flex flex-col gap-4">
      {degraded && (
        <Banner tone="degraded" title="Language model unavailable: rules decided alone">
          <Mono>{a.produced_by}</Mono>. The verdict and the cause come from rules in every mode; only the intent
          wording and the narrative are missing.
        </Banner>
      )}
      {a.injection_flags.length > 0 && (
        <Banner tone="warning" title="Instructions found inside evidence text">
          These records contain text that tries to direct the operator or the agent. They are quoted as data
          and never used as proof: <Evidence refs={a.injection_flags} onOpen={setOpened} />
        </Banner>
      )}

      <Panel
        title="Decision"
        description={a.narrative || undefined}
        actions={
          <div className="flex gap-2">
            <Button size="sm" variant="primary" onClick={() => setReview("confirm")}
              disabledReason={a.cause ? (a.review_state === "confirmed" ? "Already confirmed" : undefined) : "There is no cause to confirm"}>
              Confirm
            </Button>
            <Button size="sm" variant="secondary" onClick={() => setReview("correct")}>
              Correct
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setReview("decline")}
              disabledReason={a.verdict === "declined" ? "Already declined" : undefined}>
              Decline
            </Button>
          </div>
        }
      >
        <KeyValue
          items={[
            { label: "Verdict", value: <Badge tone={verdictTone[a.verdict]}>{verdictLabel[a.verdict]}</Badge> },
            {
              label: "Review",
              value: <Badge tone={a.review_state === "unconfirmed" ? "sev2" : "ok"}>{a.review_state}</Badge>,
              hint: "A human confirms or corrects every attribution",
            },
            { label: "Failure mode", value: a.failure_mode ?? "none found", mono: true },
            {
              label: "Intent",
              value: a.intent ? intentLabel[a.intent] ?? a.intent : "—",
              hint: a.intent_reason ?? undefined,
            },
            { label: "Decided by", value: a.produced_by, mono: true },
            { label: "Sources searched", value: a.sources_searched.join(", ") || "—", mono: true },
          ]}
        />
      </Panel>

      {a.cause ? (
        <Panel title="Attributed cause" description={a.cause.mechanism}>
          <KeyValue
            items={[
              { label: "Object", value: a.cause.object_ref, mono: true },
              { label: "Field", value: a.cause.field, mono: true },
              { label: "Change", value: <DiffValue before={a.cause.previous} after={a.cause.current} /> },
              {
                label: "Change event",
                value: a.cause.change_event_id ? (
                  <EvidenceLink kind="change" id={a.cause.change_event_id}
                    onOpen={() => setOpened({ kind: "change", id: a.cause!.change_event_id! })} />
                ) : (
                  "—"
                ),
              },
              { label: "Source", value: a.cause.source, mono: true },
              { label: "Why this one", value: a.cause.reason },
              { label: "Evidence", value: <Evidence refs={a.cause.evidence} onOpen={setOpened} /> },
            ]}
          />
        </Panel>
      ) : (
        <Panel title="No cause named" description="The platform declines rather than guess when the evidence does not prove a change.">
          <List items={a.missing_evidence} empty="No missing evidence was recorded." />
        </Panel>
      )}

      <Panel title="Candidates" description="Ranked by the evidence each one has; the first is the cause only if it is proven." flush>
        <Table
          label="Candidate changes"
          rows={a.candidates}
          rowKey={(c) => `${c.rank}:${c.object_ref}:${c.field}`}
          empty={<Empty title="No candidate change in the window" />}
          columns={[
            { id: "rank", header: "Rank", numeric: true, cell: (c) => c.rank },
            { id: "obj", header: "Object", mono: true, cell: (c) => c.object_ref },
            { id: "field", header: "Field", mono: true, cell: (c) => c.field },
            { id: "diff", header: "Change", cell: (c) => <DiffValue before={c.previous} after={c.current} /> },
            { id: "reason", header: "Reason", cell: (c) => c.reason },
            { id: "ev", header: "Evidence", cell: (c) => <Evidence refs={c.evidence} onOpen={setOpened} /> },
          ]}
        />
      </Panel>

      <Panel title="Ruled out" flush>
        <Table
          label="Ruled out"
          rows={a.ruled_out}
          rowKey={(r) => r.description}
          empty={<Empty title="Nothing was ruled out" />}
          columns={[
            { id: "what", header: "What", cell: (r) => r.description },
            { id: "why", header: "Why", cell: (r) => r.reason },
            { id: "ev", header: "Evidence", cell: (r) => <Evidence refs={r.evidence} onOpen={setOpened} /> },
          ]}
        />
      </Panel>

      <div className="grid grid-cols-2 gap-4">
        <Panel title="Missing evidence">
          <List items={a.missing_evidence} empty="Nothing missing for this decision." />
        </Panel>
        <Panel title="Unknowns">
          <List items={a.unknowns} empty="No open questions were recorded." />
        </Panel>
      </div>

      <EvidenceDrawer open={opened} runId={runId} onClose={() => setOpened(null)} />
      {review && (
        <ReviewDialog
          incidentId={incidentId}
          service={incident.data?.service}
          att={a}
          action={review}
          onClose={() => setReview(null)}
        />
      )}
    </div>
  );
}

const ACTION_TITLE: Record<Action, string> = {
  confirm: "Confirm the cause",
  correct: "Correct the cause",
  decline: "Decline: no cause is proven",
};

function ReviewDialog({
  incidentId,
  service,
  att,
  action,
  onClose,
}: {
  incidentId: string;
  service?: string;
  att: Attribution;
  action: Action;
  onClose: () => void;
}) {
  const [rationale, setRationale] = useState("");
  const [pick, setPick] = useState<string>(att.candidates[0] ? "0" : "manual");
  const [manual, setManual] = useState({ object_ref: "", field: "", previous: "", current: "" });
  const [ruleKind, setRuleKind] = useState<"" | LearnedRule["kind"]>("");
  const [rule, setRule] = useState<LearnedRule>({
    kind: "intent",
    author: "",
    message_prefix: "",
    intent: "deliberate_mitigation",
    object_ref: att.cause?.object_ref ?? "",
    service: service ?? "",
  });

  const send = useWrite((body: Record<string, unknown>) => api.post(`/incidents/${incidentId}/attribution`, body), incidentId);
  const err = errorText(send.error);

  const chosen: Candidate | null = pick === "manual" ? null : att.candidates[Number(pick)] ?? null;
  const correction =
    action !== "correct"
      ? undefined
      : chosen
        ? {
            object_ref: chosen.object_ref,
            field: chosen.field,
            previous: chosen.previous,
            current: chosen.current,
            change_event_id: chosen.change_event_id,
          }
        : {
            object_ref: manual.object_ref,
            field: manual.field,
            previous: manual.previous || null,
            current: manual.current || null,
          };
  const ruleBody =
    ruleKind === "intent"
      ? { kind: "intent", author: rule.author || undefined, message_prefix: rule.message_prefix || undefined, intent: rule.intent }
      : ruleKind === "exclude_object"
        ? { kind: "exclude_object", object_ref: rule.object_ref, service: rule.service || undefined }
        : undefined;

  const blocked = !rationale.trim()
    ? "Write why; it is recorded and used by Learn"
    : action === "correct" && !correction?.object_ref
      ? "Name the object that caused it"
      : undefined;

  const submit = async () => {
    await send.mutateAsync({ action, rationale: rationale.trim(), correction, rule: ruleBody });
    onClose();
  };

  return (
    <Dialog
      open
      onClose={onClose}
      title={ACTION_TITLE[action]}
      size="lg"
      description="Recorded in the incident history with your role. A rule changes later attributions and every use of it is shown on the Learn page."
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={send.isPending} disabledReason={blocked} onClick={() => submit().catch(() => undefined)}>
            {action === "confirm" ? "Confirm" : action === "correct" ? "Save correction" : "Decline"}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        {err && (
          <Banner tone="danger" title="Not saved">
            {err.message}
            {err.detail && <span className="block">{err.detail}</span>}
          </Banner>
        )}
        {action === "correct" && (
          <>
            <Field label="Actual cause">
              <Select
                value={pick}
                onChange={(e) => setPick(e.target.value)}
                options={[
                  ...att.candidates.map((c, i) => ({ value: String(i), label: `#${c.rank} ${c.object_ref} ${c.field}` })),
                  { value: "manual", label: "Another object (type it)" },
                ]}
              />
            </Field>
            {pick === "manual" && (
              <div className="grid grid-cols-2 gap-3">
                <Field label="Object">
                  <Input mono placeholder="Kind/name" value={manual.object_ref} onChange={(e) => setManual({ ...manual, object_ref: e.target.value })} />
                </Field>
                <Field label="Field">
                  <Input mono value={manual.field} onChange={(e) => setManual({ ...manual, field: e.target.value })} />
                </Field>
                <Field label="Previous value">
                  <Input mono value={manual.previous} onChange={(e) => setManual({ ...manual, previous: e.target.value })} />
                </Field>
                <Field label="Current value">
                  <Input mono value={manual.current} onChange={(e) => setManual({ ...manual, current: e.target.value })} />
                </Field>
              </div>
            )}
          </>
        )}
        <Field label="Rationale" hint="Specific: what you checked and what it showed">
          <Textarea rows={3} value={rationale} onChange={(e) => setRationale(e.target.value)} />
        </Field>
        <Field label="Teach a rule" hint="Optional. Applies to later attributions only, never this one">
          <Select
            value={ruleKind}
            onChange={(e) => setRuleKind(e.target.value as typeof ruleKind)}
            options={[
              { value: "", label: "No rule" },
              { value: "intent", label: "Intent: changes like this are a mistake or a mitigation" },
              { value: "exclude_object", label: "Exclude: this object is never the cause here" },
            ]}
          />
        </Field>
        {ruleKind === "intent" && (
          <div className="grid grid-cols-3 gap-3">
            <Field label="Author">
              <Input mono value={rule.author} onChange={(e) => setRule({ ...rule, author: e.target.value })} />
            </Field>
            <Field label="Message starts with">
              <Input mono placeholder="hotfix:" value={rule.message_prefix} onChange={(e) => setRule({ ...rule, message_prefix: e.target.value })} />
            </Field>
            <Field label="Intent">
              <Select
                value={rule.intent}
                onChange={(e) => setRule({ ...rule, intent: e.target.value })}
                options={Object.entries(intentLabel).map(([value, label]) => ({ value, label }))}
              />
            </Field>
          </div>
        )}
        {ruleKind === "exclude_object" && (
          <div className="grid grid-cols-2 gap-3">
            <Field label="Object">
              <Input mono value={rule.object_ref} onChange={(e) => setRule({ ...rule, object_ref: e.target.value })} />
            </Field>
            <Field label="Only for service" hint="Empty: every service">
              <Input mono value={rule.service} onChange={(e) => setRule({ ...rule, service: e.target.value })} />
            </Field>
          </div>
        )}
      </div>
    </Dialog>
  );
}
