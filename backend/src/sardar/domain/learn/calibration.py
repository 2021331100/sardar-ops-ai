"""Calibration metrics (R14, owner: Omi): how often the attribution is right, and when it abstains.

Inputs are labelled cases: ``expect`` is ``attribute`` (a cause should be named) or
``abstain`` (the evidence does not support one, or a human must choose). For cases whose
answer is known exactly (from the organizer's acceptance file), the named object and
field must match too. The numbers are measurements on the labelled set, not probabilities.
"""

from __future__ import annotations

from dataclasses import dataclass, field

ATTRIBUTE, ABSTAIN = "attribute", "abstain"


@dataclass(frozen=True)
class CaseResult:
    case: str
    expect: str
    verdict: str
    named: tuple[str, str] | None  # (object_ref, field) of the cause, if any
    answer: tuple[str, str] | None  # exact expected (object_ref, field), if known
    cited: tuple[str, ...]
    resolvable: frozenset[str]
    note: str = ""

    @property
    def attributed(self) -> bool:
        return self.verdict == "attributed"

    @property
    def correct(self) -> bool:
        if self.expect == ABSTAIN:
            return not self.attributed
        if not self.attributed:
            return False
        return self.answer is None or self.named == self.answer


@dataclass
class Calibration:
    cases: list[CaseResult] = field(default_factory=list)

    def _ratio(self, num: int, den: int) -> dict:
        return {"value": round(num / den, 3) if den else None, "numerator": num, "denominator": den}

    def summary(self) -> dict:
        attributed = [c for c in self.cases if c.attributed]
        should_abstain = [c for c in self.cases if c.expect == ABSTAIN]
        should_attribute = [c for c in self.cases if c.expect == ATTRIBUTE]
        cited = [(c, i) for c in self.cases for i in c.cited]
        return {
            "attribution_precision": self._ratio(
                sum(c.expect == ATTRIBUTE and c.correct for c in attributed), len(attributed)
            ),
            "correct_abstention_rate": self._ratio(
                sum(c.correct for c in should_abstain), len(should_abstain)
            ),
            "attribution_recall": self._ratio(
                sum(c.correct for c in should_attribute), len(should_attribute)
            ),
            "evidence_path_validity": self._ratio(sum(i in c.resolvable for c, i in cited), len(cited)),
            "cases": [
                {
                    "case": c.case,
                    "expect": c.expect,
                    "verdict": c.verdict,
                    "correct": c.correct,
                    "named": list(c.named) if c.named else None,
                    "answer": list(c.answer) if c.answer else None,
                    "cited": len(c.cited),
                    "unresolved": sorted(set(c.cited) - c.resolvable),
                    "note": c.note,
                }
                for c in self.cases
            ],
        }
