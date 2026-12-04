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
| Attribution precision | 1.0 (5 of 5) |
| Correct abstention rate | 1.0 |
| Attribution recall | 0.83 (5 of 6) |
| Evidence path validity (every cited id opens) | 1.0 |

## A real limitation, and how it is handled

Recall is 0.83 because of scenario J (a pool limit cut that binds only at peak). In the shipped fixture the overflow exists only in the last three hours, and the traffic peak falls outside them, so the data holds no failure above the baseline: 0.025% of requests fail in the window and 0.026% before it. The platform compares the window with the earlier part of the same series. When the rate is not elevated it does not invent a cause and does not exonerate the mesh either. It declines, ranks the limit cut first as a *latent* candidate by mechanism ("lowers a capacity limit; binds only when load exceeds it"), and explicitly rules out the innocent recent commit. That is the intended trade: a wrong cause leads to a wrong rollback, a decline leads to a human. The declined attribution lists what is missing, and an operator who corrects it can attach a rule (for example "changes from this author starting `hotfix:` are deliberate mitigations", or "this object is never the cause on this service"). The next attribution applies the rule, writes `learning_applied` with the correction id, and the Learn page shows every decision the rule changed.
