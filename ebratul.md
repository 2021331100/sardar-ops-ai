# ebratul.md — Decide, Remediate, Verify, Autonomy ও Design System

> **Claude-এর জন্য:** তুমি Ebratul-কে সাহায্য করছ। আগে `CLAUDE.md` আর `CONTRACTS.md` পুরো পড়ো, তারপর এই ফাইল। Ebratul-এর সাথে বাংলায় কথা বলবে।
> শুধু নিচের "তোমার ফাইল" তালিকার ফাইল এডিট করবে। Branch: `ebratul/remediate`।

## এক নজরে
তুমি সিদ্ধান্ত ৩-এর মালিক: **"নিজে থেকে ঠিক করা যাবে, নাকি এটা মানুষের হাতে?"** সেই সাথে **পুরো app-এর UI design system-ও তোমার।**
কাজের মধ্যে আছে: safety chain (Chain of Responsibility), recovery ladder, safety classification, approval, idempotent execution, Git-based remediation saga, simulated cluster ও GitOps controller, verify (cause removed বনাম symptom resolved), closure, escalation, autonomy L0–L3 আর kill switch, tool ও policy guardrail।
**প্রথম ৩ ঘণ্টা design system** (সবাই এর ওপর UI বানাবে), তারপর backend।

পড়তে হবে: statement §2 Decision 3, R4 R5 R6 (§6), §9, §12, §13 F G H, §17 errata #9, §18 R11 R12, §19 (Chain of Responsibility, Command + Saga, Outbox), §20 (autonomy, human checkpoints, tool ও policy layer), §21 M · `pset_final/fixtures/advanced/variants/gitops-*.json` · `pset_final/examples/api/action-refused.json` · `pset_final/starter/config/*.example.yaml`।

## তোমার ফাইল
`frontend/src/ui/**` (design system: tokens, components, `index.ts`)
`backend/src/sardar/domain/{safety,remediation,verify}/**`
`backend/src/sardar/adapters/{remediation,notification}/**`
`backend/src/sardar/app/routers/{plans,approvals,actions,verification,controls}.py`
`backend/migrations/30_ebratul_*.sql`, `backend/tests/remediation/**`, `tests/acceptance/test_{F,G,H,M}.py`
`config/safety.yaml`, `sim/infra-mesh/**`, `docs/adr/0005-no-fighting-gitops.md`
`frontend/src/features/{plan,approvals,controls}/**`

**ধরবে না:** lifecycle table (Sagor — তুমি `IncidentCommand.transition()` ডাকবে), attribution (Omi), SLI গণিত (Milon — `evaluate_slo` ডাকবে)।

---

## ধাপ ০ (H0–H3) — Design system (সবার আগে, সবাই অপেক্ষায়)

উদ্দেশ্য: রাত ২টায় on-call engineer ব্যবহার করবে এমন **শান্ত, ঘন, পেশাদার ops tool।** AI-generated চেহারা একদম নয় (PLAN.md §৫)।

**Tokens** (`src/ui/tokens.css` CSS variable + `tailwind.config.ts` শুধু এগুলোই expose করবে; Tailwind-এর default palette বন্ধ):
```
--bg: #F7F7F5     --surface: #FFFFFF   --surface-2: #F1F1EE   --border: #E2E2DC   --border-strong: #C9C9C1
--text: #1C1F1E   --text-2: #4A504D    --text-3: #7A807C
--accent: #2F5D50 (tea green)          --accent-hover: #264C41   --accent-soft: #E6EFEB
--sev1: #B42318  --sev1-soft: #FDECEA  --sev2: #B54708  --sev2-soft: #FEF3E2
--sev3: #475467  --sev3-soft: #EEF1F4  --ok: #2E7D4F    --ok-soft: #E8F3EC   --info: #1F5FA8
--radius: 4px (input, badge) / 6px (panel)   --shadow: none; dialog-এ শুধু 0 8px 24px rgba(0,0,0,.12)
font: "IBM Plex Sans" 13px/20px base, 12px secondary, 15px section title, 20px page title (600 weight)
mono: "IBM Plex Mono" 12px — ID, commit, field path, সংখ্যা, query
spacing: 4px grid (4, 8, 12, 16, 24, 32)   table row: 34px   numbers: font-variant-numeric: tabular-nums
```

**Components** (CONTRACTS §১০-এর তালিকা, প্রতিটা `src/ui/` ফোল্ডারে, `index.ts` থেকে export):
- `Button` (primary / secondary / danger / ghost, size sm/md, loading, disabled + tooltip কারণ), `IconButton` (lucide icon, aria-label বাধ্যতামূলক)
- `Badge`, `SeverityBadge` (SEV-1/2/3/UNATTRIBUTED), `StatusBadge` (১০টা status), `SafetyBadge` (idempotent / non-idempotent / irreversible, reversible ✓/✗ লেখায়)
- `Table` (sticky header, sortable, ডান-align numeric column, row click, empty state)
- `KeyValue` (label বাম, value ডান, mono option), `Stat` (ছোট: label, value, delta — বিশাল KPI card নয়)
- `Tabs` (URL hash sync), `Panel` (title, actions slot, 1px border), `Banner` (info / warning / danger / degraded)
- `Timeline` (event list: time, actor·role, type, note, before→after), `EvidenceLink` (kind icon + mono ID, click → drawer), `DiffValue` (`200 → 20`, পুরনো মান strike-through নয়, ধূসর)
- `Timestamp` (BST `03 Dec 02:01:00 BST`, hover-এ UTC ও relative "4 min ago" — sim clock থেকে আসা `now` prop নেয়)
- `Mono`, `Dialog`, `ConfirmDialog` (ঝুঁকিপূর্ণ কাজে কারণ লেখা বাধ্যতামূলক), `Empty`, `Skeleton`, `Drawer`
- `BurnChart` (recharts, threshold dashed line, দুই window দুই রঙ: accent ও text-2), `Sparkline`

**নিষিদ্ধ:** gradient, glassmorphism, glow, emoji, sparkle icon, "AI-powered" ব্যাজ, `rounded-2xl`, বড় shadow, typing animation, gradient text, বানানো confidence %, chat bubble।
**Copy:** sentence case, নির্দিষ্ট ও তথ্যপূর্ণ। যেমন "Rollback held: farhana.akter@… changed this object 4 min ago (rule: human change within 30 min)"।
- [ ] `/__ui` route-এ সব component-এর একটা preview page (শুধু dev mode-এ)।
- [ ] H3-এ main-এ merge → সবাইকে বলো। পরে কারো নতুন component লাগলে তুমি বানাবে।

---

## ধাপে ধাপে backend

### ধাপ ১ (H3–H6) — Safety chain ও ladder plan (R4)
- [ ] **`config/safety.yaml`**: `human_change_hold_minutes: 30`, `emergency_pattern: "^EMERGENCY-"`, `controllers` (fixture-এর `context.controllers` override করে না, default), `max_actions_per_hour`, `approval_timeout_minutes`, `approver_roles: [platform, sre]`।
- [ ] **Guard chain** (`domain/safety/`): প্রতিটা guard একটা class — `check(action, ctx) -> GateDecision`। ক্রম config থেকে:
  1. `HumanRecencyGuard` — target object-এর শেষ change `actor_type=human` আর `sim_now - at < hold` → `require_approval`, reason-এ author ও বয়স (F: ২২ মিনিট)
  2. `EmergencyGuard` — message `emergency_pattern` মেলে বা `is_emergency` বা `change_record` আছে → `require_approval`
  3. `SelfHealOwnershipGuard` — object-এর path-এ self-heal controller → out-of-band apply হলে `refuse` + `CONTROLLER_CONFLICT` (controller নাম, interval)। Git PR পথ হলে allow।
  4. `SyncWindowGuard` — deny sync window চালু থাকলে self-heal লড়বে না → false-positive refusal এড়াতে conflict তুলে নেয় (`gitops-sync-window` variant)
  5. `IdempotencyGuard` — non-idempotent বা irreversible → `require_approval`
  6. `BlastRadiusGuard` — একাধিক service বা edge-wide → `require_approval`
  7. `AutonomyGuard` — action-এর `required_autonomy` > incident autonomy → `require_approval` বা L0-তে `refuse`
  8. `ApprovalGuard` — approval লাগলে আর না থাকলে `require_approval`
  
  প্রথম `refuse`-এ থামে, সব `require_approval` জমা হয়। নতুন guard = নতুন class + config-এ নাম, পুরনো কোড বদলায় না। Unit test প্রতিটা guard-এর।
- [ ] **Ladder** (`domain/remediation/ladder.py`): Omi-র `Attribution` আর Milon-এর `Impact` থেকে action বানায়, least → most invasive: `retry_with_backoff → refresh → circuit_break (single route) → fall_back → roll_back (field-level, Git revert PR) → quarantine → escalate`। প্রতিটায় `idempotency_class`, `reversible` + `reversibility_note`, `blast_radius`, `required_autonomy` (`agent.yaml`-এর `autonomy.per_action`), `undo`। **কখনো "restart payments-api" প্রথম action নয়** — failure mode `pool_overflow` হলে restart বা scale ladder-এ থাকবেই না, আর কেন নেই সেটা note-এ লেখা থাকবে।
- [ ] Attribution `declined` হলে plan = শুধু `escalate` বা `ask_operator`।
- [ ] **DecideStage**: `assess_impact` (Milon) → plan → gate → `plan_proposed` → `PLANNING` থেকে `AWAITING_APPROVAL` (approval লাগলে, `approval_requested` event) বা `EXECUTING` (সব L3 + allow)।
- [ ] API: `POST /incidents/{id}/plans`, `GET /incidents/{id}/plans`, `PUT /plans/{id}` (edit → নতুন plan, `edited_from`, `plan_edited` event = correction)।

### ধাপ ২ (H6–H10) — Execute, approvals, verify, closure (R5, R6)
- [ ] **Approvals:** `POST /incidents/{id}/approvals {action_id, decision: approve|reject|escalate, rationale}` — role `approver_roles`-এ না থাকলে `FORBIDDEN_ROLE`। Approve মানে **নির্দিষ্ট action ও তার args**-এর approval (args বদলালে নতুন approval)। Reject → `NEEDS_REVIEW`। Timeout (Sagor-এর worker তোমার `check_timeouts()` ডাকে) → `approval_timed_out` → `ESCALATED`, কখনো auto-approve নয়।
- [ ] **Execute** `POST /incidents/{id}/actions` (ActionCommand), validation order CONTRACTS §৭ অনুযায়ী:
  1. field → 2. plan/action ID resolve (`NOT_FOUND`) → 3. **idempotency_keys** — key আগে থাকলে `200 {"outcome":"replayed", "original": …}` + `action_replayed` event, side effect নেই (incident VERIFYING বা RESOLVED-এ থাকলেও) → 4. kill switch / role / approval (`KILL_SWITCH_ON`, `APPROVAL_MISSING`, `RECENT_HUMAN_CHANGE`) → 5. state (`INVALID_TRANSITION`) → outbox-এ `execute_action` job (Sagor-এর worker চালাবে) → `EXECUTING`।
  - `idempotency_keys` insert আর event একই transaction-এ (Sagor-এর `append(..., outbox=...)`)। দুটো একসাথে আসা request → একটা `applied`, অন্যটা `replayed` (UNIQUE constraint দিয়ে)। Test: একই key দুইবার → এক effect, দুই record।
  - Refusal → `action_refused` event + guard নাম, incident নিজের অবস্থাতেই থাকে।
  - **Demo request** `pset_final/examples/api/action-refused.json` হুবহু পাঠালে 409 আসতে হবে।
- [ ] **Simulated cluster** (`adapters/remediation/simulated_cluster.py`): `sim_cluster_state` টেবিল, object/field → value (fixture-এর `config_revisions` থেকে শুরু)। `apply` before/after রেকর্ড করে, `undo` আগের মানে ফেরত নেয়। আগের history কখনো মোছে না।
- [ ] **VerifyStage** / `POST /incidents/{id}/verification`: Milon-এর `sim_telemetry.next_window()` → `evaluate_slo` → hold period (config, যেমন ২ window) জুড়ে target-এর ভেতরে থাকলে `recovery_verified`। দুটো আলাদা চেক: `cause_removed` (cluster-এ field পুরনো মানে ফিরেছে) আর `symptom_resolved` (SLI target-এর ভেতরে)। না হলে `verification_failed` → `PLANNING` (কারণ সহ)। একই plan দ্বিতীয়বার ব্যর্থ হলে বা `max_identical_plans` পার হলে → `ESCALATED` + evidence bundle (attribution, impact, plan, প্রতিটা action result, verification, trajectory link) — **H: loop নয়।**
- [ ] **Closure** `POST /incidents/{id}/closure {recovery_note}`: recorded verification না থাকলে `VERIFICATION_MISSING` + `closure_refused` event। থাকলে `incident_resolved` সহ budget consumed (Milon-এর SliReport থেকে) → `RESOLVED`। শুধু human role (agent নয়)।
- [ ] `POST /incidents/{id}/resume` (ESCALATED → PLANNING, escalation reason সংরক্ষিত)।
- [ ] **Frontend:**
  - `PlanTab`: ladder টেবিল (level number + নাম, action, target `Mono`, `SafetyBadge`, blast radius, required autonomy, approval state)। Row expand করলে **guard chain** — প্রতিটা guard-এর verdict ও reason, চিপের সারি নয়, তালিকা হিসেবে। বাটন: Approve / Reject / Edit (dialog-এ args edit + rationale) / Execute / Dry-run। Replay হলে "Replayed — no additional effect (original at 02:07:14 BST)" message।
  - `VerifyTab`: hold progress, cause removed ✓/✗ আর symptom resolved ✓/✗ আলাদা, SLI before → after, Close বাটন (verification না থাকলে disabled + কারণ), escalation evidence bundle।
  - `/approvals`: pending তালিকা, timeout countdown, এক ক্লিকে incident-এ যাওয়া।
  - `PendingApprovalsWidget`।

### ✅ H10 checkpoint: A–H end-to-end। F, G, H তোমার।

| Case | যা হতে হবে |
|---|---|
| F | rollback proposed, executed নয়; approval লাগবে; audit-এ principal, বয়স (২২ min), কারণ; auto-agent execute-এ `RECENT_HUMAN_CHANGE` |
| G | self-heal conflict ধরা, refuse, escalate; দুই controller একই object-এ লড়ছে তার evidence (controller নাম, path, interval, আগের revert) |
| H | `context.remediation_attempt` অনুযায়ী prior revision-ও ভাঙা → verification ব্যর্থ → escalate, অসীম retry নয়; platform readable |

### ধাপ ৩ (H10–H16) — R11 Git saga, GitOps sim, autonomy
- [ ] `sim/infra-mesh`: local git repo (`git init`, manifest YAML ফাইল; fixture-এর revision থেকে commit history বানানো — commit message, author)। Git কমান্ড শুধু `adapters/remediation/git_pr.py`-এ (subprocess)।
- [ ] **GitOps controller sim** (`gitops_controller_sim.py`): Argo-style (self-heal, ৩০ s, প্রতিবার backoff বাড়ে) আর Flux-style (১০ মিনিট interval, out-of-band fix "কাজ করছে মনে হয়" তারপর নীরবে revert)। Sync window (deny)। Worker-এর tick-এ চলে।
- [ ] **Saga** (`domain/remediation/saga.py`, Command + Saga): `safety_chain → open_revert_pr (branch + field-level patch) → human approval + CI (YAML validate, schema check) → merge → controller sync confirmed → verify`। প্রতিটা step-এর `compensate` (PR বন্ধ, আগের revision ফেরত, auto-sync আবার চালু)। ব্যর্থ হলে উল্টো ক্রমে compensation, `saga_compensated` event।
- [ ] **Revert conflict** (`gitops-revert-conflict`): plain `git revert` পরের `EMERGENCY-` commit (CHG-2207)-ও উল্টে দেবে → শুধু ওই field-এর line patch।
- [ ] **Flux slow** (`gitops-flux-slow`): out-of-band fix ১০ মিনিট পর regress করবে — আগেই predict করবে ("will be reverted at next reconcile, ~10 min") আর Git পথ বেছে নেবে।
- [ ] Remediation adapter swap: `adapters.yaml`-এ `remediation: simulated | git_pr`।
- [ ] **Autonomy ও kill switch** (`domain/remediation/policy.py`): `autonomy_for(incident)`, `allowed_tools()`, `set_level()`, `kill_switch()`। Kill switch চালু → সব incident L0, পরের step-এর আগেই কার্যকর। **Model output কখনো autonomy বাড়াতে পারবে না** (policy layer — R-এর "raise autonomy" fault এখানে reject)। `autonomy_changed`, `kill_switch_toggled` event।
- [ ] L2 বনাম L3: একই action (যেমন `circuit_break` single route) L2-তে approval চায়, operator L3 করলে নিজে চলে — demo-যোগ্য।
- [ ] `max_actions_per_hour` (platform-wide) পার হলে refuse।
- [ ] `/controls` page: global autonomy level, per-action override টেবিল, kill switch (ConfirmDialog + কারণ), budgets দেখানো (read-only, `agent.yaml` থেকে), পরিবর্তনের history।

### ধাপ ৪ (H16–H22) — M, variants, docs
- [ ] **M (metastable):** revert সফল (`cause_removed=true`) কিন্তু retry storm চলতে থাকে (`symptom_resolved=false`) → plan-এ held load-shedding step (approval লাগবে), একই revert আবার নয়।
- [ ] Notification adapter: in-app notification (event subscribe, Observer pattern) + structured log।
- [ ] ADR-0005: "Remediation কেন GitOps controller-এর সাথে লড়ে না" (Git-first saga, self-heal detection, sync window)।
- [ ] UI polish pass: সবার page ঘুরে token বা component-এর বাইরে কিছু থাকলে সংশ্লিষ্ট মালিককে জানানো।

---

## অন্যদের সাথে interface
| তুমি দাও | কে নেয় | কখন |
|---|---|---|
| `src/ui` design system | সবাই | **H3** |
| `DecideStage`, `RemediateStage`, `VerifyStage` | Sagor (pipeline) | H9 |
| `gate()`, `policy.allowed_tools()`, `policy.autonomy_for()`, `escalate()`, `propose_plan` handler | Omi (agent) | H8 |
| `Remediation.current()`, `controller_state()` | Milon (sim telemetry) | H10 |
| `check_timeouts()`, `execute_action` job handler | Sagor (worker) | H8 |
| `controller_revert` event | Sagor (alert #3) | H14 |

| তুমি নাও | কার কাছ থেকে |
|---|---|
| `IncidentCommand`, store + outbox, worker | Sagor |
| `Attribution` (cause, intent, change), `ChangeEventSource` | Omi |
| `assess_impact`, `evaluate_slo`, `sim_telemetry.next_window` | Milon |

## Done-এর সংজ্ঞা
- [ ] F, G, H, M acceptance টেস্ট সবুজ, fresh seed-এও
- [ ] একই idempotency key দুইবার → এক effect, দুই record (concurrent-ও)
- [ ] তিন রকম 409 আলাদা code ও message
- [ ] Verification ছাড়া closure হয় না, refusal রেকর্ড হয়
- [ ] Git saga-র প্রতিটা step আর compensation দেখা যায়
- [ ] Kill switch পরের step-এর আগেই agent থামায়; L2 → L3 পরিবর্তনে একই action-এর আচরণ বদলায়
- [ ] Design system ছাড়া কোনো page-এ নিজস্ব রঙ বা style নেই
