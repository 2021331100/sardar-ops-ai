# ADR-0003: Exclusions, budgeting and the burn ladder are configuration

- Status: accepted
- Owner: Milon
- Requirements: R1, R3, R8; statement §2 Decision 1, §4.6, Appendix A, §17 errata #1, #4, #5

## Context

Decision 1 asks whether the SLO is really burning or whether the dashboard is lying. In the fixtures, the answer depends on choices that operators argue about:

- whether canary traffic counts (B);
- whether requests the mesh shed count (C);
- whether retried attempts count (D);
- how long the long window is;
- whether budget is spent per request or per minute;
- how a 5-minute fixture fills a 1 h window (errata #5).

Judges will regenerate the fixtures with other seeds and may change the objective during the demonstration.

If these choices sit in code as `if` statements, every change is a code change and a redeploy. Nobody can see which rule removed which requests, and the same number cannot be recomputed under a different rule.

## Decision

Every rule that changes the indicator is data in `config/slo.yaml`, evaluated by pure domain code (`sardar/domain/slo`, standard library only).

| Concern | Pattern | Where |
|---|---|---|
| Exclusions (canary, mesh shed, retried attempt) | Specification: each rule is `{id, enabled, match}` with operator suffixes (`_gt`, `_in`, ...). A rule reports what it removed and the indicator without it. | `exclusions.py`, `indicator.py` |
| Metric path | The same exclusions expressed as label selectors over the edge counters, so the indicator is computed a second, independent way | `metric_path.py` |
| Burn ladder | Strategy: a list of tiers `{factor, long, short, action}`. Both the long and the short window must burn. | `burn.py` |
| Long-window fill for 5-minute fixtures | Named assumption (`sustained` or `prior_clean`), written next to every tier it affects | `burn.py` |
| Budgeting | `occurrences` or `timeslices` per indicator. Both are always computed and shown side by side. | `longrun.py` |
| 72 h indicators | `long_window.slis`: metric, selectors, `bad`, optional `total_match` for a denominator from other series, `group_by`, `scope: user \| internal`, `min_requests` guard, stated `assumption` | `longrun.py` |
| Impact | Which rules mark a subset (SEV-2) and which remove retry attempts (amplification) | `impact:` section, `domain/impact` |

A configuration change goes through `PUT /api/slo/config` and works as follows:

1. It is validated by the same parser the evaluator uses; an invalid value fails with 422 and names the field.
2. It is saved as a new version in `slo_config_versions`, with the actor, role and reason, and `slo_config_changed` is recorded.
3. Every open incident is recomputed from the observations already stored, with before and after shown side by side. Nothing is re-ingested.

The same specifications generate the OpenSLO documents and the Prometheus rules (`export.py`), so the exported alerts page on the same thresholds the platform shows.

## Consequences

- An operator can switch a rule off, change the objective or switch the assumption, and see the effect on the same incident at once. The history records who did it and why.
- Adding a rule, a tier or an indicator is a configuration change. The evaluator does not change.
- The numbers do not depend on scenario letters or record ids, so a judge-regenerated fixture set gives the same answers. The tests regenerate the fixtures with seed 7 and check this.
- The configuration is now part of the evidence. Each indicator states the assumption behind it, such as the long-window fill or the upstream denominator, and every reason that indicator produces repeats it.
- Cost: a bad configuration can hide an incident, for example an exclusion that matches everything. Two things guard against this: each exclusion's removed count is shown next to the indicator, and the raw (unexcluded) error rate is always shown beside the user-visible one.
