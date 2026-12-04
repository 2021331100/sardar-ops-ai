# How SARDAR OPS AI uses a language model

One page for the judges. Owner: Omi. Details: [ADR-0004](adr/0004-guardrails-outside-model.md), `config/agent.yaml`.

## The short version

Rules decide; the model explains and investigates. The verdict (attributed, declined, needs a human choice), the cause, the ranking and every decision to decline come from deterministic code. The model adds the intent wording, the narrative and the agent's choice of which read tool to call next. Every model answer passes code-level guardrails before anything uses it, and a human confirms every attribution.

## Which model, for what

| Task | Model | Input | Output (JSON schema, `domain/agent/tasks.py`) |
|---|---|---|---|
| `assess_intent` | `claude-sonnet-5-5` | the cause change: diff, commit message, author, timing, emergency record | `intent` (mistake, deliberate_mitigation, unknown), reason, cited evidence ids, ambiguities |
| `narrate` | `claude-sonnet-5-5` | the rules attribution, evidence ids, missing evidence | 3 to 5 lines for the on-call engineer, unknowns, cited ids |
| `plan_step` (agent) | `claude-sonnet-5-5` | goal, rules attribution, offered tools, last 8 steps, known evidence ids, autonomy | one tool, its arguments, reasoning, cited ids |

`classify_log` (`claude-haiku-5-5`) and `attribute` have schemas and adapters, but the pipeline does not call them yet: the rules recognise every log flag in the fixtures.

Commit messages, PR text, log lines and span attributes are untrusted. They reach the prompt only inside `<untrusted_data>` blocks, and the system prompt forbids following instructions found there.

## Where rules decide

| Decision | Code |
|---|---|
| Failure mode from `response_flags` × reporter; when a mesh limit (UO) starts before the upstream's own 503s, the limit is the mode and the 503s its aftermath (scenario M) | `domain/attribution/classify.py` |
| Whether a change can cause that mode (mechanism, object, direction) | `domain/attribution/mechanism.py` |
| Ranking, ruled-out list, decline when evidence is missing | `domain/attribution/rank.py`, `service.py` |
| What the agent may do: only read tools run; proposals go to a human and the safety chain | `domain/agent/loop.py` |
| Whether an action runs | Ebratul's safety chain (`gate()`), never the model |

## Guardrails, in order

1. **Input:** a rule-based detector flags text that addresses the agent ("ignore previous instructions", "mark resolved"). The record stays as quoted evidence; a proposal that rests only on flagged text is dropped (scenario Q).
2. **Output:** parse JSON, validate the schema, check every cited id exists in the store (an unknown id is rejected, never replaced), remove any probability or confidence field.
3. **Tool and policy:** the tool must be on the allowlist for the current autonomy (L0 offers read tools only); an answer that tries to set autonomy or approve is rejected.
4. **Budget:** steps, tool calls, tokens, wall clock and identical plans per incident. Identical proposals are counted across every agent run on the incident, read back from its trajectory. A breach stops the agent and escalates with the full trajectory (scenario R).

A plan answered directly in plan shape (`action`, `target`, `evidence`) instead of a tool call is checked as a `propose_plan`: its action against the recovery-ladder allowlist. That is how each scenario R output lands on its named layer.

Every rejection writes `guardrail_triggered` with the layer, the guard and the raw model output, shown on the incident's Agent tab.

## When the model is unavailable

No key, an open circuit breaker, a timeout, an outage or a refusal switches to the rules adapter. The attribution's unknowns record `model unavailable, rules fallback used: rules (AI_UNAVAILABLE: <reason>)` and the Cause tab shows a banner. The verdict and the cause are the same in both modes, because they never came from the model. A malformed answer is not hidden: it is rejected by the output guardrail and recorded.

## Measured, not estimated

`POST /api/learn/calibration` replays labelled fixtures through the attribute stage and stores the result as "measured, seed N" (Learn page). The labels in `config/agent.yaml` only score the result; they never feed it.

| Metric | Value on the organizer fixtures |
|---|---|
| Attribution precision | 1.0 (6 of 6) |
| Correct abstention rate | 1.0 |
| Attribution recall | 1.0 (6 of 6) |
| Evidence path validity (every cited id opens) | 1.0 (131 of 131) |

## A real limitation, and how it is handled

Each calibration case runs Observe first, as a replay does, so attribution judges the incident Observe raises. That matters for scenario J (a pool limit cut that binds only at peak). Service-wide, J holds no failure above the baseline: 0.025% of requests fail in the window and 0.026% before it. Yet the merchant indicator fires, because every request of one merchant has failed for two hours. Comparing the whole service there would decline a real incident, so attribution uses what fired (`domain/attribution/scope.py`): a pod, a canary subset, a latency indicator or a scoped indicator such as a merchant. For J it names the limit cut by mechanism and timing: it lowers a capacity limit on a service payments-api calls, and it took effect an hour before the merchant's failures began. It rules out the limit on a service payments-api does not call, and the innocent recent commit.

**The limitation:** no overflow counter confirms J's cause in the window, so the attribution says "attributed by mechanism and timing" in its unknowns, and a human confirms it. The rule is narrow on purpose. It applies only when the scoped indicator fired and the service-wide rate did not move. It names a cause only when exactly one limit cut on a callee took effect before the slice started failing. Two such cuts, or none, leave the decline in place. A wrong cause leads to a wrong rollback; a decline leads to a human. An operator who corrects an attribution can attach a rule (for example "changes from this author starting `hotfix:` are deliberate mitigations", or "this object is never the cause on this service"). The next attribution applies the rule, writes `learning_applied` with the correction id, and the Learn page shows every decision the rule changed.
