# CONTRACTS.md — চারজনের মধ্যে shared চুক্তি (একমাত্র source of truth)

> **মালিক: Sagor।** এই ফাইল ও এর কোড-রূপ (`domain/types.py`, `domain/ports.py`, `domain/events.py`, `domain/errors.py`) শুধু Sagor বদলাবে।
> অন্য কারো নতুন field বা event লাগলে Sagor-কে বলবে। Sagor এখানে ও কোডে একসাথে যোগ করে main-এ merge করবে।
> **নিয়ম: field যোগ করা যায়, বিদ্যমান field-এর নাম বা অর্থ বদলানো যায় না।**
> যেকোনো Claude session: কোড লেখার আগে এই ফাইলটা পুরো পড়বে, এখানকার নাম হুবহু ব্যবহার করবে।

---

## ১. টেকনিক্যাল ভিত্তি

| বিষয় | সিদ্ধান্ত |
|---|---|
| Python | 3.11+, package `sardar` (`backend/src/sardar`), `pyproject.toml`, ruff, pytest |
| Backend libs | fastapi, uvicorn, pydantic v2 (শুধু `app/` layer-এ), pyyaml, httpx, anthropic, opentelemetry-sdk |
| DB | SQLite, WAL mode, ফাইল `data/sardar.db`; দুটো API instance ও worker একই ফাইল ব্যবহার করে |
| Frontend | React 18 + Vite + TypeScript, react-router, @tanstack/react-query (polling ২ সেকেন্ড), Tailwind (শুধু `ui/tokens` থেকে আসা theme), recharts, lucide-react |
| Port | API `8001`, `8002` · nginx `8080` · frontend dev `5173` (proxy → 8080) |
| Deploy (VPS) | https://mucse.acllubricants.com (`82.112.237.249:8220`) · systemd `sardar-api@8001/8002`, `sardar-worker` · মালিক Milon · বিস্তারিত `docs/DEPLOY.md` |
| সময় | DB-তে সব UTC ISO-8601; UI-তে BST (`+06:00`) |
| ID format | `INC-0001`, `PLAN-0001`, `ACT-0001`, `EVT-000001`, `RUN-0001`, `JOB-000001` (outbox job) — প্রতিটার counter store থেকে আসে (Sagor) |
| Fixture reading | `config/adapters.yaml` → `fixtures.reading: corrected | part1` (default `corrected`) |

**Domain core নিয়ম:** `sardar/domain/**` শুধু standard library (`dataclasses`, `enum`, `datetime`, `typing`, `re`, `json`, `math`, `statistics`, `hashlib`) import করবে। pydantic, fastapi, sqlite3, httpx, anthropic, yaml, subprocess — কিছুই নয়। `backend/tests/test_architecture.py` এটা চেক করে।

---

## ২. ফাইল ownership (কে কোন ফাইল এডিট করে)

| Path | মালিক |
|---|---|
| `domain/types.py`, `ports.py`, `events.py`, `errors.py`, `lifecycle.py`, `pipeline.py`, `ids.py`, `incidents.py`, `codec.py` | Sagor |
| `domain/slo/**`, `domain/impact/**` | Milon |
| `domain/correlate/**`, `domain/attribution/**`, `domain/agent/**`, `domain/learn/**` | Omi |
| `domain/safety/**`, `domain/remediation/**`, `domain/verify/**` | Ebratul |
| `adapters/store/**`, `adapters/clock.py`, `adapters/resilience.py` | Sagor |
| `adapters/metrics/**` (fixture, prometheus, **sim_telemetry**) , `adapters/ingest/**` | Milon |
| `adapters/logs/**`, `adapters/traces/**`, `adapters/changes/**`, `adapters/reasoning/**` | Omi |
| `adapters/remediation/**`, `adapters/notification/**` | Ebratul |
| `app/main.py`, `app/worker.py`, `app/config.py`, `app/deps.py`, `app/telemetry.py`, `app/errors.py` | Sagor |
| `app/routers/incidents.py`, `platform.py` | Sagor |
| `app/routers/slo.py`, `observations.py`, `scenarios.py` | Milon |
| `app/routers/attribution.py`, `agent.py`, `learn.py`, `revisions.py`, `evidence.py` | Omi |
| `app/routers/plans.py`, `approvals.py`, `actions.py`, `verification.py`, `controls.py` | Ebratul |
| `config/adapters.yaml` · `slo.yaml` · `agent.yaml` · `safety.yaml` | Sagor · Milon · Omi · Ebratul |
| `backend/migrations/00_sagor_*.sql` · `10_milon_*` · `20_omi_*` · `30_ebratul_*` | নামের prefix অনুযায়ী |
| `backend/tests/core/**` · `tests/slo/**` · `tests/attribution/**` · `tests/remediation/**` | Sagor · Milon · Omi · Ebratul |
| `backend/tests/acceptance/test_<case>.py` | §৯-এর scenario মালিক |
| `frontend/src/ui/**` | Ebratul |
| `frontend/src/api/**`, `src/app/**`, `features/incidents/**`, `features/overview/**`, `features/platform/**` | Sagor |
| `features/slo/**`, `features/impact/**`, `features/scenarios/**` | Milon |
| `features/cause/**`, `features/trajectory/**`, `features/learn/**` | Omi |
| `features/plan/**`, `features/approvals/**`, `features/controls/**` | Ebratul |
| `infra/**`, `Makefile`, `.github/**`, `README.md`, `docs/c4/**` | Sagor |
| `docs/adr/000N-*.md` | ADR লেখক (§১০) |
| `docs/EVIDENCE.md` | Milon (সবাই নিজের অংশের লাইন পাঠাবে) |
| `sim/infra-mesh/**` | Ebratul |
| `deploy/vps/**`, `docs/DEPLOY.md`, VPS server (`82.112.237.249`) | Milon |

**Placeholder নিয়ম:** H0–H1-এ Sagor সব router ফাইল, সব feature export ফাইল আর stage class খালি placeholder হিসেবে বানিয়ে main-এ দেবে, যাতে build কখনো ভাঙে না। এরপর ownership মালিকের কাছে যায়, Sagor আর ওই ফাইল ধরবে না।

---

## ৩. Domain types (`domain/types.py`) — সব `@dataclass`

```python
class Severity(str, Enum):  SEV_1="SEV-1"; SEV_2="SEV-2"; SEV_3="SEV-3"; UNATTRIBUTED="UNATTRIBUTED"
class Status(str, Enum):    DETECTED; ATTRIBUTING; ATTRIBUTED; NEEDS_REVIEW; PLANNING; AWAITING_APPROVAL;
                            EXECUTING; VERIFYING; RESOLVED; ESCALATED            # value = নামের মতো
class Autonomy(str, Enum):  L0="L0"; L1="L1"; L2="L2"; L3="L3"
class LadderLevel(IntEnum): RETRY_WITH_BACKOFF=1; REFRESH=2; CIRCUIT_BREAK=3; FALL_BACK=4; ROLL_BACK=5;
                            QUARANTINE=6; ESCALATE=7
class IdempotencyClass(str, Enum): IDEMPOTENT="idempotent"; NON_IDEMPOTENT="non-idempotent"; IRREVERSIBLE="irreversible"
class EvidenceKind(str, Enum): METRIC="metric"; LOG="log"; SPAN="span"; CHANGE="change"; QUERY="query"

@dataclass(frozen=True)
class ScenarioRun:   id: str; scenario: str; seed: int | None; reading: str
                     window_start: datetime; window_end: datetime; sim_now: datetime   # সব "কত মিনিট আগে" হিসাব sim_now থেকে

@dataclass(frozen=True)
class RequestObservation: id: str; run_id: str; ts: datetime; route: str; service: str; outcome: str
                          attempt_number: int; is_canary: bool; mesh_rejected: bool; latency_ms: int
                          request_key: str | None = None      # একই user request-এর attempts জোড়া লাগাতে

@dataclass(frozen=True)
class MetricSample:  id: str; run_id: str; name: str; labels: dict[str, str]
                     window_start: datetime; window_end: datetime; value: float | None   # None = scrape gap

@dataclass(frozen=True)
class LogLine:       id: str; run_id: str; ts: datetime; service: str; level: str; message: str
                     trace_id: str | None; attrs: dict[str, Any]    # response_flags, reporter, request_id, upstream_cluster…

@dataclass(frozen=True)
class Span:          id: str; run_id: str; trace_id: str; span_id: str; parent_span_id: str | None
                     service: str; kind: str; status_code: str; attributes: dict[str, Any]

@dataclass(frozen=True)
class ChangeEvent:   id: str; run_id: str; source: str            # git | gitops | k8s_audit | feature_flag
                     at: datetime; repo: str | None; path: str | None
                     object_kind: str | None; object_name: str | None; field: str | None
                     previous: str | None; current: str | None; sha: str | None
                     author: str | None; merged_by: str | None
                     actor_type: str                              # human | bot | service_account | unknown
                     message: str | None; is_emergency: bool; change_record: str | None
                     merged_at: datetime | None; synced_at: datetime | None; raw: dict

@dataclass(frozen=True)
class EvidenceRef:   kind: EvidenceKind; id: str; query: str | None = None; note: str = ""
                     # নিয়ম: id অবশ্যই store-এ থাকতে হবে (Omi-র output guardrail চেক করে)

# ---------- Observe (Milon) ----------
@dataclass(frozen=True)
class ExclusionResult: rule_id: str; explanation: str; removed: int; sli_without_rule: float

@dataclass(frozen=True)
class TierResult:    tier: int; long_window: str; short_window: str; threshold: float
                     long_burn: float | None; short_burn: float | None; firing: bool; assumption: str | None

@dataclass(frozen=True)
class SliReport:     service: str; run_id: str; path: str            # "request" | "metric"
                     objective: float; window_days: int; budgeting_method: str
                     total: int; good: int; bad: int; sli: float; error_rate: float
                     raw_total: int; raw_bad: int; raw_error_rate: float
                     single_window_burn: float; tiers: list[TierResult]; exclusions: list[ExclusionResult]
                     budget_total: float; budget_consumed: float; budget_remaining_ratio: float
                     page: bool; evidence: list[EvidenceRef]; computed_at: datetime; config_version: str

@dataclass(frozen=True)
class Anomaly:       run_id: str; service: str; kind: str            # availability | latency | merchant | no_data | pod | canary
                     signature: str                                    # dedup key (একই signature = একই incident)
                     detected_at: datetime; sli: SliReport | None; detail: dict

# ---------- Impact (Milon) ----------
@dataclass(frozen=True)
class Impact:        affected_services: list[str]; affected_routes: list[str]; affected_pods: list[str]
                     user_visible_requests: int; user_visible_errors: int; user_visible_rate: float
                     internal_attempts: int; internal_errors: int; internal_rate: float
                     amplification: float | None; amplification_counters: dict[str, float]
                     severity: Severity; severity_reason: str; evidence: list[EvidenceRef]

# ---------- Attribute (Omi) ----------
@dataclass(frozen=True)
class Candidate:     object_ref: str                 # "DestinationRule/ledger-service"
                     field: str; previous: str | None; current: str | None
                     change_event_id: str | None; source: str; mechanism: str    # "UO pool overflow at reporter=source"
                     rank: int; reason: str; evidence: list[EvidenceRef]

@dataclass(frozen=True)
class RuledOut:      description: str; reason: str; evidence: list[EvidenceRef]

@dataclass(frozen=True)
class Attribution:   verdict: str                    # "attributed" | "declined" | "needs_choice"
                     cause: Candidate | None; candidates: list[Candidate]; ruled_out: list[RuledOut]
                     failure_mode: str | None        # pool_overflow | host_ejection | deadline | upstream_error | rate_limited | none
                     intent: str | None              # mistake | deliberate_mitigation | unknown  (+ intent_reason)
                     intent_reason: str | None
                     missing_evidence: list[str]; unknowns: list[str]; narrative: str
                     injection_flags: list[EvidenceRef]; sources_searched: list[str]
                     produced_by: str                # llm | rules | fault
                     review_state: str = "unconfirmed"   # unconfirmed | confirmed | corrected  (decision state, আলাদা)

# ---------- Decide / Remediate (Ebratul) ----------
@dataclass(frozen=True)
class GateDecision:  guard: str; verdict: str        # allow | refuse | require_approval
                     reason: str; detail: dict

@dataclass
class Action:        id: str; plan_id: str; ladder_level: LadderLevel; kind: str     # e.g. "roll_back"
                     target: str; args: dict; idempotency_class: IdempotencyClass
                     reversible: bool; reversibility_note: str; blast_radius: str
                     required_autonomy: Autonomy; requires_approval: bool
                     approval_state: str             # not_required | pending | approved | rejected | timed_out
                     gate: list[GateDecision]; undo: dict | None

@dataclass
class Plan:          id: str; incident_id: str; actions: list[Action]; created_by: str
                     edited_from: str | None; created_at: datetime

@dataclass(frozen=True)
class ActionCommand: incident_id: str; plan_id: str; action_id: str; actor: str; role: str
                     idempotency_key: str; dry_run: bool = False

@dataclass(frozen=True)
class ActionResult:  action_id: str; outcome: str    # applied | replayed | refused | failed | dry_run
                     before: dict; after: dict; message: str; original_event_id: str | None

@dataclass(frozen=True)
class Verification:  incident_id: str; cause_removed: bool; symptom_resolved: bool
                     hold_seconds: int; sli_before: float; sli_after: float; recovered: bool
                     note: str; recorded_at: datetime

# ---------- Incident (Sagor; projection থেকে তৈরি) ----------
@dataclass
class Incident:      id: str; run_id: str; service: str; summary: str; signature: str
                     status: Status; severity: Severity; severity_reason: str; autonomy: Autonomy
                     sli: SliReport | None; impact: Impact | None; attribution: Attribution | None
                     plan_ids: list[str]; verification: Verification | None
                     budget_consumed: float | None; opened_at: datetime; closed_at: datetime | None
                     recurrence_of: str | None; version: int

# ---------- Agent (Omi) ----------
@dataclass(frozen=True)
class TrajectoryStep: incident_id: str; step: int; stage: str; input_digest: str; reasoning_summary: str
                      tool: str | None; args: dict; result_digest: str; guardrails: list[GateDecision]
                      duration_ms: int; tokens_in: int; tokens_out: int; at: datetime

@dataclass(frozen=True)
class ReasoningResult: raw_text: str; parsed: dict | None; model: str; tokens_in: int; tokens_out: int
                       error: str | None              # "timeout" | "breaker_open" | "malformed" | None

# ---------- Pipeline (Sagor) ----------
@dataclass
class PipelineContext: run: ScenarioRun; incident: Incident | None; anomaly: Anomaly | None
                       sli: SliReport | None = None; impact: Impact | None = None
                       attribution: Attribution | None = None; plan: Plan | None = None
                       results: list[ActionResult] = field(default_factory=list)
                       verification: Verification | None = None

@dataclass(frozen=True)
class StageResult:   proceed: bool; reason: str; events: list["DomainEvent"]
```

---

## ৪. Ports (`domain/ports.py`) — সব `typing.Protocol`

```python
class Clock(Protocol):           def now(self) -> datetime: ...
class MetricsQuery(Protocol):    # Milon
    def requests(self, run_id: str, start: datetime, end: datetime, service: str | None = None) -> list[RequestObservation]: ...
    def series(self, run_id: str, name: str, match: dict[str, str], start: datetime, end: datetime) -> list[MetricSample]: ...
    def describe_query(self, name: str, match: dict[str, str]) -> str: ...   # PromQL বা fixture query text, evidence link-এর জন্য
class LogQuery(Protocol):        # Omi
    def search(self, run_id: str, start: datetime, end: datetime, *, service: str | None = None,
               trace_id: str | None = None, request_id: str | None = None) -> list[LogLine]: ...
    def describe_query(self, **kw) -> str: ...
class TraceQuery(Protocol):      # Omi
    def trace(self, run_id: str, trace_id: str) -> list[Span]: ...
    def search(self, run_id: str, start: datetime, end: datetime, *, status: str | None = None,
               service: str | None = None) -> list[Span]: ...
    def describe_query(self, **kw) -> str: ...
class ChangeEventSource(Protocol):  # Omi
    def list_changes(self, run_id: str, start: datetime, end: datetime, sources: list[str] | None = None) -> list[ChangeEvent]: ...
    def get(self, run_id: str, change_id: str) -> ChangeEvent | None: ...
    def searched_sources(self) -> list[str]: ...
class Reasoning(Protocol):       # Omi
    def complete(self, task: str, payload: dict, schema: dict) -> ReasoningResult: ...
    # task ∈ {"classify_log", "assess_intent", "attribute", "narrate", "plan_step"}
class Remediation(Protocol):     # Ebratul
    def current(self, object_ref: str, field: str) -> str | None: ...
    def apply(self, action: Action, idempotency_key: str, dry_run: bool) -> ActionResult: ...
    def undo(self, action: Action, idempotency_key: str) -> ActionResult: ...
    def controller_state(self, object_ref: str) -> dict: ...   # self_heal, interval, sync_window, last_revert
class Notification(Protocol):    # Ebratul
    def notify(self, event: "DomainEvent") -> None: ...
class AuditStore(Protocol):      # Sagor
    def append(self, events: list["DomainEvent"], outbox: list[dict] | None = None,
               expected_version: int | None = None) -> None: ...      # এক transaction
    def load(self, entity_id: str) -> list["DomainEvent"]: ...
    def stream(self, after_seq: int = 0, limit: int = 500) -> list["DomainEvent"]: ...
    def healthy(self) -> bool: ...
class IncidentViews(Protocol):   # Sagor (CQRS read side, incidents_view projection)
    def get_incident(self, incident_id: str) -> Incident | None: ...
    def list_incidents(self, *, severity=None, status=None, service=None) -> list[Incident]: ...
    def incidents_by_signature(self, signature: str) -> list[Incident]: ...   # newest first
    def incidents_by_group(self, run_id: str, group_key: str) -> list[Incident]: ...  # alert storm (O), newest first
    def history(self, entity_id: str) -> list["DomainEvent"]: ...          # entity_id OR correlation_id
class IncidentCommand(Protocol): # Sagor (driving port; API ও worker এটা দিয়েই state বদলায়)
    def open(self, anomaly: Anomaly, actor: str) -> Incident: ...
    def get(self, incident_id: str) -> Incident: ...                  # না পেলে NotFound
    def transition(self, incident_id: str, to: Status, reason: str, actor: str, role: str,
                   payload: dict | None = None) -> Incident: ...       # ভুল হলে InvalidTransition
    def record(self, incident_id: str, event_type: str, actor: str, role: str, payload: dict) -> None: ...
class Stage(Protocol):           # প্রত্যেক stage মালিক নিজের stage class বানায়
    name: str
    def run(self, ctx: PipelineContext) -> StageResult: ...
class RunCatalog(Protocol):      # Milon implement করবে (scenario_runs); worker run_id থেকে run লোড করে
    def get_run(self, run_id: str) -> ScenarioRun | None: ...                   # না পেলে None, কখনো অন্য run নয়
```

### Pipeline runner-এর নিয়ম (`domain/pipeline.py`, Sagor)
- **Stage event লিখবে না, ফেরত দেবে।** `StageResult.events`-এ রাখো (`from sardar.domain.pipeline import stage_event` → `stage_event(EventType.X, payload)`)। Runner `IncidentCommand.record()` দিয়ে incident-এ লেখে; `id/seq/ts/entity_id` runner বসায়। Payload CONTRACTS §৫ মেনে হবে (যেমন `indicator_computed`-এ পুরো SliReport), নইলে projection append বাতিল করে।
- Incident খোলার আগের event (Collect/Observe) runner জমিয়ে রাখে, incident খোলার পর লেখে।
- Status যা runner বদলায়: Observe-এর পর `ctx.anomaly` থাকলে `open()` (signature dedup), না থাকলে chain শেষ, incident নেই · Correlate-এর আগে `DETECTED/NEEDS_REVIEW → ATTRIBUTING` · Attribute-এর পর `ctx.attribution.verdict == "attributed"` হলে `ATTRIBUTED`, নইলে `NEEDS_REVIEW` এবং chain থামে · Decide-এর পর `ATTRIBUTED → PLANNING`। এর পরের সব transition Ebratul-এর stage নিজে করে (`IncidentCommand` constructor-এ পায়)।
- Stage-এর constructor-এ dependency লাগলে class-এ `@classmethod from_services(cls, services)` রাখো; `services`-এ আছে `store, command, clock, run_catalog, span, enqueue()` (`app/deps.py: Services`)। না থাকলে stage no-arg বানানো হয়।
- Stage তালিকা ও ক্রম: `config/adapters.yaml → pipeline.stages`।

### Worker job (outbox) — topic ও payload
| topic | payload | handler |
|---|---|---|
| `run_pipeline` | `{run_id}` (শুরু থেকে) বা `{incident_id, from_stage?}` (resume, default `correlate`) | Sagor (built-in) |
| `resume_pipeline` | `{incident_id, from_stage}` | Sagor (built-in) |
| `execute_action` | Ebratul ঠিক করবে | Ebratul |
| `verify` | Ebratul ঠিক করবে | Ebratul |

- Job রাখা: state change-এর সাথে → `append(events, outbox=[{"topic", "payload"}])` / `IncidentCommand.record(..., outbox=[...])` (এক transaction)। State change ছাড়া (যেমন scenario replay) → `services.enqueue(topic, payload, job_id?)`; একই `job_id` দুবার = একটাই job। নিজের row আর event/outbox এক transaction-এ লাগলে (যেমন replay-এর run + `scenario_replayed` + `run_pipeline`) → নিজের `BEGIN IMMEDIATE` connection-এ `SqliteStore.append_on(conn, events, outbox)`; events/outbox-এর SQL নিজে লিখবে না।
- Delivery at-least-once (lease 60 s, তারপর অন্য worker নেয়)। Side effect idempotent রাখা handler-এর দায়িত্ব।
- `DomainError` (NotFound, InvalidTransition…) = স্থায়ী ব্যর্থতা → সাথে সাথে dead-letter। `VersionConflict` ও অন্য exception → `worker.max_attempts` পর্যন্ত retry।
- **অন্যের handler-এর জায়গা (এই path-এ বানালেই worker নিজে তুলে নেবে, কাউকে `deps.py` ধরতে হবে না):** `backend/src/sardar/adapters/remediation/jobs.py` → `JOB_HANDLERS: dict[str, Callable[[dict, Services], None]]`, `PERIODIC: list[Callable[[Services], None]]` (যেমন `check_timeouts`, heartbeat-এর সাথে প্রতি ৫ সেকেন্ডে চলে)। Handler নেই এমন topic queue-তে থেকে যায়, হারায় না।
- `RunCatalog` adapter-এর জায়গা: `backend/src/sardar/adapters/ingest/runs.py` → `class RunCatalogAdapter(store)` (Milon)।

### Reliability (R17, §14A/§14C) — সবার জন্য
- **Fail-closed:** state বদলায় এমন প্রতিটা endpoint (actions, approvals, attribution confirm/correct, PATCH, reopen, kill switch, autonomy) শুরুতেই `from sardar.app.deps import require_writable; require_writable()` ডাকবে। Store-এ write lock না পেলে `DEGRADED_READ_ONLY` (503); read endpoint-এ ডাকবে না।
- **Circuit breaker:** বাইরের dependency (LLM, git, telemetry source) `from sardar.adapters.resilience import breaker; breaker("llm").call(fn)` দিয়ে ডাকবে। একই নামে একটাই breaker; খোলা থাকলে `/ready`, `/platform/status`-এর `degraded`-এ নাম দেখা যায়।
- `/ready`: 503 শুধু store পড়া না গেলে বা migration বাকি থাকলে (nginx তখন instance বাদ দেয়)। Worker বন্ধ, breaker খোলা, store read-only → 200, কিন্তু `degraded: ["worker" | "store_read_only" | <breaker name>]`, `read_only: bool`।
- Drill: `make kill-worker`, `make kill-8001`, `make chaos-db-lock`, `make test-chaos`। Test-এর জন্য বাড়তি job module: `adapters.yaml` → `worker.job_modules: [...]`।

### নিজের observability (R13, §14B) — সবার জন্য
- **Span:** `from sardar.app.telemetry import span` → `with span("tool.query_metrics", incident_id=..., run_id=...):`। নাম: `stage.<name>` (runner দেয়), `job.<topic>` (worker দেয়), `tool.<name>`, `llm.<call>` (Omi: প্রতিটা LLM call, model ও token attribute সহ), `saga.<step>` (Ebratul)। সব process-এর span `platform_spans` টেবিলে যায়, `/platform`-এ দেখা যায়; `OTEL_EXPORTER_OTLP_ENDPOINT` থাকলে collector-এও।
- **Log:** `from sardar.app.telemetry import log` → `log.info(...)`। JSON line, trace_id/span_id সহ। `print` নয়।
- **Alert ৩ (controller revert):** self-heal controller platform action revert করলে Ebratul `action_failed` বা `saga_compensated` record করবে payload-এ `reason: "controller_revert"`, `action_id`, `controller` দিয়ে। এটুকুই alert-এর জন্য যথেষ্ট।
- **Alert ১ (page burn):** Milon-এর `indicator_computed` (SliReport.page) থেকে নিজে থেকে আসে; আলাদা কিছু লাগবে না।
- **Alert storm (scenario O):** Observe/Correlate যখন বোঝে কয়েকটা anomaly-র একই upstream কারণ, `Anomaly.detail["group_key"]` বসাবে (যেমন `"upstream:fx-rates-cache"`; record ID বা scenario letter নয়, telemetry থেকে পাওয়া upstream নাম)। একই run + একই `group_key` → `open()` একটাই incident রাখে, বাকিগুলো `observation_added` (`related: true`)। `group_key` না থাকলে signature দিয়ে আগের মতো dedup।
- Config: `adapters.yaml` → `platform.alerts.*`, `platform.own_slo.*`। Latency মাপা: `make measure-latency` (route, percentile, concurrency, duration, method সহ JSON)।

Stage class-এর জায়গা: `domain/slo/stage.py: CollectStage, ObserveStage` (Milon) · `domain/correlate/stage.py: CorrelateStage`, `domain/attribution/stage.py: AttributeStage`, `domain/learn/stage.py: LearnStage` (Omi) · `domain/remediation/stage.py: DecideStage, RemediateStage`, `domain/verify/stage.py: VerifyStage` (Ebratul)। DecideStage নিজের ভেতরে Milon-এর `assess_impact` ডাকে।

---

## ৫. Domain events (`domain/events.py`)

```python
@dataclass(frozen=True)
class DomainEvent: id: str; seq: int | None; entity_id: str; entity_type: str   # incident | plan | action | slo | agent | platform
                   type: str; actor: str; role: str; ts: datetime; payload: dict; correlation_id: str | None
```

| type | কে লেখে | payload-এ যা থাকবে |
|---|---|---|
| `incident_detected` | Sagor (open) | anomaly signature, service, run_id |
| `observation_added` | Sagor (open, dedup) | একই signature-এর anomaly খোলা incident-এ যোগ হলো: signature, service, kind, run_id, detected_at, detail |
| `indicator_computed` | Milon | SliReport (dict), config_version |
| `slo_config_changed` | Milon | before, after |
| `severity_changed` | Milon (impact) / Sagor (PATCH) | from, to, reason |
| `cause_attributed` / `cause_declined` | Omi | Attribution (dict) / missing_evidence |
| `cause_confirmed` / `cause_corrected` | Omi (API) | actor, before, after, rationale |
| `injection_flagged` | Omi | evidence ref, matched text |
| `agent_step` | Omi | TrajectoryStep (dict) |
| `guardrail_triggered` | Omi (input/output/budget) · Ebratul (tool/policy) | layer, guard, reason, raw (preserved) |
| `plan_proposed` / `plan_edited` | Ebratul | Plan (dict) / diff |
| `approval_requested` / `approval_granted` / `approval_rejected` / `approval_timed_out` | Ebratul | action_id, approver, role, rationale |
| `action_executed` / `action_replayed` / `action_refused` / `action_failed` | Ebratul | ActionResult, idempotency_key, guard |
| `saga_step` / `saga_compensated` | Ebratul | step, status |
| `recovery_verified` / `verification_failed` | Ebratul | Verification (dict) |
| `closure_refused` / `incident_resolved` | Ebratul | reason / budget_consumed, recovery |
| `incident_escalated` / `incident_reopened` | Ebratul / Sagor | reason, evidence bundle |
| `status_changed` | Sagor (lifecycle, transition-এর সময় স্বয়ংক্রিয়) | from, to, reason |
| `autonomy_changed` / `kill_switch_toggled` | Ebratul | from, to, actor |
| `scenario_replayed` | Milon | run_id, scenario, seed, reading |
| `alert_fired` / `alert_cleared` | Sagor | `entity_id = alert:<name>`, `entity_type = alert`; payload: alert, condition, window, recovery, value, evidence |
| `learning_applied` | Omi | correction id, decision changed |

**Payload ও linking নিয়ম:** domain dataclass পাঠালে `domain/codec.py`-এর `to_jsonable()` দিয়ে dict বানাও। `indicator_computed`-এ SliReport পুরো payload বা `payload["sli"]`, `recovery_verified`-এ Verification পুরো payload বা `payload["verification"]`, `plan_proposed`-এ `payload["id"]` = plan id। Plan বা action-এর event-এ `correlation_id = incident id` দেবে, তাহলে `GET /history/{incident_id}`-এ সেগুলোও আসবে। Incident event লেখো `IncidentCommand.record()` দিয়ে (`incident_detected`, `status_changed`, `incident_reopened` এভাবে লেখা যায় না)।

**State পরিবর্তনের একমাত্র পথ:** `IncidentCommand.transition()`। কেউ সরাসরি `incidents` টেবিলে লিখবে না।

---

## ৬. Lifecycle transitions (Sagor-এর `lifecycle.py` এটাই enforce করবে)

```
DETECTED → ATTRIBUTING
ATTRIBUTING → ATTRIBUTED | NEEDS_REVIEW
NEEDS_REVIEW → ATTRIBUTING
ATTRIBUTED → PLANNING
PLANNING → AWAITING_APPROVAL | EXECUTING | ESCALATED
AWAITING_APPROVAL → EXECUTING | NEEDS_REVIEW | ESCALATED (timeout)
EXECUTING → VERIFYING | ESCALATED
VERIFYING → RESOLVED (verification + closure record লাগবে) | PLANNING | ESCALATED
ESCALATED → PLANNING (human resume)
RESOLVED → ATTRIBUTING (reopen; আগের closure সংরক্ষিত)
```

User-visible impact নেই এমন anomaly-তেও (যেমন canary-only, এক pod crash) incident খোলা হবে, কিন্তু SEV-2 বা SEV-3 আর `page=false`। এটা ঠিক করে Milon-এর severity logic। "কিছুই অস্বাভাবিক নয়" হলে Observe stage `proceed=False, reason="no user-visible burn"` দিয়ে chain শেষ করবে, incident খুলবে না।

---

## ৭. Errors (`domain/errors.py` + `app/errors.py`)

Body: `{"error": "<CODE>", "message": "...", "detail": "..."}`

| Code | HTTP | কখন |
|---|---|---|
| `VALIDATION_FAILED` | 422 | field নেই / ভুল type |
| `NOT_FOUND` | 404 | অজানা incident / plan / action / object / revision — কখনো অন্য ID বসানো যাবে না |
| `FORBIDDEN_ROLE` | 403 | role-এর অনুমতি নেই (কোন role লাগবে বলবে) |
| `APPROVAL_MISSING` | 409 | approval লাগবে কিন্তু নেই (approver role-এর নাম) |
| `INVALID_TRANSITION` | 409 | current status থেকে যাওয়া যায় না (current status বলবে) |
| `RECENT_HUMAN_CHANGE` | 409 | target মানুষ সম্প্রতি বদলেছে (author, সময়, incident কোন অবস্থায়) |
| `CONTROLLER_CONFLICT` | 409 | self-heal controller object-এর মালিক |
| `VERIFICATION_MISSING` | 409 | verification ছাড়া closure |
| `KILL_SWITCH_ON` | 409 | kill switch চালু, শুধু L0 |
| `DEGRADED_READ_ONLY` | 503 | store/audit পাওয়া যাচ্ছে না, execute বন্ধ |
| `AI_UNAVAILABLE` | 503 | LLM ব্যর্থ; input সংরক্ষিত, manual review |
| replay | 200 | `{"outcome":"replayed", "original": {...}}` |

Validation order (actions endpoint): field → identifier resolve → **idempotency** → role/approval → state precondition।

Role header: `X-Role: sre | platform | service_owner | manager | agent`, `X-Actor: <demo name>`। Demo user: `sre-demo`, `platform-demo`, `owner-demo`, `manager-demo`, agent = `auto-agent`।

---

## ৮. DB টেবিল (প্রত্যেকে নিজের migration-এ বানাবে)

| টেবিল | মালিক | নোট |
|---|---|---|
| `events(seq PK autoincrement, id, entity_id, entity_type, type, actor, role, ts, payload_json, correlation_id)` | Sagor | append-only |
| `outbox(id, event_id, topic, payload_json, created_at, dispatched_at, attempts)` | Sagor | |
| `incidents_view`, `counters`, `heartbeats`, `alerts`, `api_requests`, `platform_spans` | Sagor | projection / platform (heartbeat component: `worker`, `api:<instance>`) |
| `scenario_runs`, `request_observations`, `metric_samples`, `counters_72h` | Milon | `run_id` index |
| `slo_config_versions` | Milon | |
| `log_lines`, `spans`, `change_events`, `trajectories`, `corrections`, `calibration_runs` | Omi | |
| `plans`, `actions`, `idempotency_keys(key PK, action_id, result_json, first_event_id, created_at)`, `sim_cluster_state`, `approvals` | Ebratul | |

অন্যের টেবিল সরাসরি পড়া যাবে না। পড়তে হলে মালিকের port বা function দিয়ে পড়বে।

---

## ৯. API routes (prefix `/api`)

| Method · Path | মালিক |
|---|---|
| `GET /health`, `GET /ready`, `GET /platform/status`, `GET /platform/alerts`, `GET /platform/spans?limit&prefix` | Sagor |
| `GET /incidents?severity&status&service`, `GET /incidents/{id}`, `PATCH /incidents/{id}`, `POST /incidents/{id}/reopen`, `GET /history/{entity_id}` | Sagor |
| `GET /services`, `GET /slo`, `PUT /slo/config`, `GET /slo/{service}/report?run_id`, `GET /observations?run_id&kind&start&end` | Milon |
| `GET /scenarios`, `POST /scenarios/{id}/replay {seed?, reading?}`, `GET /runs/{run_id}`, `GET /budgets` | Milon |
| `GET /incidents/{id}/impact` | Milon |
| `POST /incidents/{id}/attribution {confirm|correct|decline …}`, `GET /incidents/{id}/attribution` | Omi |
| `GET /incidents/{id}/trajectory`, `POST /incidents/{id}/agent/takeover`, `GET /evidence/{kind}/{id}`, `GET /revisions?path`, `GET /changes?run_id` | Omi |
| `GET /learn/calibration`, `GET /learn/corrections`, `GET /incidents/{id}/review` | Omi |
| `POST /incidents/{id}/plans`, `GET /incidents/{id}/plans`, `PUT /plans/{id}` (edit) | Ebratul |
| `POST /incidents/{id}/approvals {action_id, decision, rationale}`, `GET /approvals?state=pending` | Ebratul |
| `POST /incidents/{id}/actions` (ActionCommand) | Ebratul |
| `POST /incidents/{id}/verification`, `POST /incidents/{id}/closure`, `POST /incidents/{id}/resume` | Ebratul |
| `GET/PUT /controls/autonomy`, `POST /controls/kill-switch` | Ebratul |

---

## ১০. Frontend contract

Routes (`src/app/routes.tsx`, Sagor H1-এ সব বসাবে):
`/` Overview · `/incidents` · `/incidents/:id` · `/slo` · `/scenarios` · `/approvals` · `/controls` · `/learn` · `/platform`

Incident detail tabs ও component (প্রত্যেক মালিক নিজের ফাইলে এই নামেই default export করবে, prop `{ incidentId: string }`):

| Tab | Component ফাইল | মালিক |
|---|---|---|
| Summary | `features/incidents/SummaryTab.tsx` | Sagor |
| Impact | `features/impact/ImpactTab.tsx` | Milon |
| Cause | `features/cause/CauseTab.tsx` | Omi |
| Agent | `features/trajectory/TrajectoryTab.tsx` | Omi |
| Plan & actions | `features/plan/PlanTab.tsx` | Ebratul |
| Verify & close | `features/plan/VerifyTab.tsx` | Ebratul |
| History | `features/incidents/HistoryTab.tsx` | Sagor |

Overview widgets (prop ছাড়া): `features/slo/BurnSummaryWidget.tsx` (Milon) · `features/cause/ActiveCausesWidget.tsx` (Omi) · `features/approvals/PendingApprovalsWidget.tsx` (Ebratul) · `features/platform/PlatformStatusWidget.tsx` (Sagor)।

API client: `src/api/client.ts` (Sagor) — `api.get<T>(path)`, `api.post<T>(path, body)`; role/actor header স্বয়ংক্রিয়ভাবে যোগ হয়। Types: `src/api/types.ts`, `npm run gen:api` দিয়ে OpenAPI থেকে generate হয়, হাতে লেখা নয়।

UI component (Ebratul, `src/ui/index.ts` থেকে import): `Button, IconButton, Badge, SeverityBadge, StatusBadge, SafetyBadge, Table, KeyValue, Tabs, Panel, Banner, Timeline, EvidenceLink, DiffValue, Timestamp, Mono, Dialog, ConfirmDialog, Empty, Skeleton, BurnChart, Sparkline, Stat`। নিজস্ব CSS বা রঙ লেখা নিষেধ।

---

## ১১. Simulated mesh — post-remediation telemetry কোথা থেকে আসে

Fixture-এ শুধু incident-এর ৫ মিনিট আছে। Verify করতে "পরের window" লাগে:
- **Ebratul**-এর `simulated_cluster` প্রতিটা object/field-এর current value রাখে, আর GitOps controller sim (self-heal 30 s, Flux 10 min, sync window) চালায়।
- **Milon**-এর `adapters/metrics/sim_telemetry.py` → `next_window(run, cluster_state) -> list[RequestObservation]`। Cluster state অনুযায়ী পরের ৫ মিনিটের telemetry বানায়: attributed field আগের মানে ফিরলে baseline error rate, না ফিরলে আগের মতো। নিয়ম scenario `context`-এর fact (যেমন `remediation_attempt`, `controllers`, `retry_policy`) থেকে আসবে, scenario ID থেকে নয়।
- Verify (Ebratul) → Milon-এর `evaluate_slo` দিয়ে নতুন window মাপে।
