"""Learning from operator corrections (R14, owner: Omi).

An operator who corrects an attribution may attach a rule. The next attribution applies
it, and every application is reported (``learning_applied``) with the correction id and
the decision it changed, so a reviewer can see why the platform decided differently.

Two kinds of rule:

* ``intent``: changes matching ``author`` and/or ``message_prefix`` have the given intent
  (e.g. "hotfix: from this author = deliberate mitigation").
* ``exclude_object``: an object is never a cause for this service, with the operator's
  reason (e.g. "fx-rates-cache is not on the edge path"). The candidate moves to
  ruled-out, with the correction cited.

Rules only narrow or annotate a rules-made decision; they never invent a new cause.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

from ..correlate.labels import normalise_service
from ..types import Attribution, ChangeEvent, EvidenceKind, EvidenceRef, RuledOut

INTENT = "intent"
EXCLUDE_OBJECT = "exclude_object"
KINDS = (INTENT, EXCLUDE_OBJECT)


@dataclass(frozen=True)
class LearnedRule:
    correction_id: str
    kind: str
    rationale: str
    author: str | None = None
    message_prefix: str | None = None
    intent: str | None = None
    object_ref: str | None = None
    service: str | None = None  # limits the rule to incidents on this service; None = everywhere

    @classmethod
    def from_dict(cls, correction_id: str, rationale: str, d: dict) -> LearnedRule:
        kind = str(d.get("kind", ""))
        if kind not in KINDS:
            raise ValueError(f"unknown rule kind {kind!r}; use one of {list(KINDS)}")
        rule = cls(
            correction_id,
            kind,
            rationale,
            d.get("author") or None,
            d.get("message_prefix") or None,
            d.get("intent") or None,
            d.get("object_ref") or None,
            # stored in the same form the incident's service is compared in (Payments-API, an FQDN)
            normalise_service(d.get("service")) or None,
        )
        if kind == INTENT and (
            rule.intent not in ("mistake", "deliberate_mitigation", "unknown")
            or not (rule.author or rule.message_prefix)
        ):
            raise ValueError("an intent rule needs intent and at least one of author, message_prefix")
        if kind == EXCLUDE_OBJECT and not rule.object_ref:
            raise ValueError("an exclude_object rule needs object_ref")
        return rule

    def matches_change(self, change: ChangeEvent) -> bool:
        if self.author and (change.author or "").lower() != self.author.lower():
            return False
        if self.message_prefix and not (change.message or "").lower().startswith(self.message_prefix.lower()):
            return False
        return True


@dataclass(frozen=True)
class Applied:
    correction_id: str
    kind: str
    decision: str  # what changed, in one line
    before: str | None
    after: str | None


def apply_learning(
    att: Attribution, rules: list[LearnedRule], changes: dict[str, ChangeEvent], service: str | None
) -> tuple[Attribution, list[Applied]]:
    applied: list[Applied] = []
    here = normalise_service(service) if service else None
    scoped = [r for r in rules if r.service is None or normalise_service(r.service) == here]

    # 1. excluded objects leave the candidate list for ruled-out, with the correction cited
    excluded = {r.object_ref: r for r in scoped if r.kind == EXCLUDE_OBJECT}
    keep, moved = [], []
    for cand in att.candidates:
        rule = excluded.get(cand.object_ref)
        if rule is None:
            keep.append(cand)
            continue
        moved.append(
            RuledOut(
                description=f"{cand.source} {cand.change_event_id}: {cand.object_ref} {cand.field}",
                reason=f"operator correction {rule.correction_id}: {rule.rationale}",
                evidence=[
                    EvidenceRef(
                        EvidenceKind.CHANGE, cand.change_event_id or "", None, "ruled out by a learned rule"
                    )
                ]
                if cand.change_event_id
                else [],
            )
        )
        applied.append(
            Applied(
                rule.correction_id,
                rule.kind,
                f"{cand.object_ref} is no longer a candidate",
                cand.object_ref,
                None,
            )
        )
    if moved:
        keep = [dataclasses.replace(c, rank=i + 1) for i, c in enumerate(keep)]
        cause = att.cause if att.cause is not None and att.cause.object_ref not in excluded else None
        verdict = att.verdict
        missing = list(att.missing_evidence)
        explained = {}
        if att.cause is not None and cause is None:
            # the rules' cause was excluded: decline rather than promote an unproven runner-up
            verdict = "declined"
            missing.append(
                "the ranked cause was excluded by an operator correction; no other candidate is proven"
            )
            rule = excluded[att.cause.object_ref]
            # the intent and narrative described the excluded cause; they must not outlive it
            explained = {
                "intent": None,
                "intent_reason": None,
                "narrative": (
                    f"No cause is attributed. The ranked cause, {att.cause.object_ref} {att.cause.field}, "
                    f"was excluded by operator correction {rule.correction_id} ({rule.rationale}); "
                    "no other candidate is proven."
                ),
            }
        att = dataclasses.replace(
            att,
            candidates=keep,
            ruled_out=[*att.ruled_out, *moved],
            cause=cause,
            verdict=verdict,
            missing_evidence=missing,
            **explained,
        )

    # 2. intent of the cause change
    if att.cause is not None and att.cause.change_event_id in changes:
        change = changes[att.cause.change_event_id]
        for rule in scoped:
            if rule.kind == INTENT and rule.matches_change(change) and rule.intent != att.intent:
                applied.append(
                    Applied(
                        rule.correction_id,
                        rule.kind,
                        f"intent of {change.id} set by a learned rule",
                        att.intent,
                        rule.intent,
                    )
                )
                att = dataclasses.replace(
                    att,
                    intent=rule.intent,
                    intent_reason=f"operator correction {rule.correction_id}: {rule.rationale}",
                )
                break
    return att, applied
