"""Rank candidate changes by mechanism; recency is only a tiebreaker.

A change survives only if it
  1. took effect before the end of the failing window,
  2. touched the object the failing traffic goes to (exact normalised name, so a
     near-identical sibling such as fx-rates-cache is ruled out),
  3. touched a field that can produce the observed failure mode, and
  4. moved that field in the direction that causes the failure.

Fields changed in the same commit form one candidate. Within it, the field that
the most observed distinguishing signals point at becomes the cause; the others
are reported as co-changes. Every rejected change is returned in ``ruled_out``
with the reason, which is what lets the operator disagree.

Input changes use the CONTRACTS.md ``ChangeEvent`` field names (dicts or objects).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..correlate.labels import normalise_service
from .classify import POOL_OVERFLOW, UPSTREAM_ERROR
from .mechanism import (
    _MODE_FIELDS,
    direction_supports,
    field_matches_mode,
    field_matches_signal,
    mesh_can_cause,
)

ATTRIBUTED, DECLINED, NEEDS_CHOICE = "attributed", "declined", "needs_choice"


def _get(rec: Any, name: str, default: Any = None) -> Any:
    if isinstance(rec, dict):
        return rec.get(name, default)
    return getattr(rec, name, default)


def _field_order(mode: str, fld: str) -> int:
    for i, pat in enumerate(_MODE_FIELDS.get(mode, ())):
        if re.search(pat, fld):
            return i
    return 99


@dataclass(frozen=True)
class RankedCandidate:
    object_ref: str
    field: str
    previous: str | None
    current: str | None
    change_event_id: str
    sha: str | None
    source: str
    at: datetime | None
    mechanism: str
    signals_matched: tuple[str, ...]
    co_changes: tuple[dict, ...]
    rank: int
    reason: str


@dataclass(frozen=True)
class RuledOutChange:
    change_event_id: str
    description: str
    reason: str


@dataclass
class RankResult:
    verdict: str
    candidates: list[RankedCandidate] = field(default_factory=list)
    ruled_out: list[RuledOutChange] = field(default_factory=list)
    missing_evidence: list[str] = field(default_factory=list)
    question: str | None = None

    @property
    def cause(self) -> RankedCandidate | None:
        return self.candidates[0] if self.verdict == ATTRIBUTED and self.candidates else None


def _describe(ch: Any) -> str:
    obj = f"{_get(ch, 'object_kind') or '?'}/{_get(ch, 'object_name') or '?'}"
    ref = _get(ch, "sha") or _get(ch, "id")
    return f"{_get(ch, 'source')} {ref}: {obj} {_get(ch, 'field')} {_get(ch, 'previous')} -> {_get(ch, 'current')}"


def rank_candidates(
    *,
    mode: str,
    callee: str | None,
    signals: dict[str, float],
    changes: list[Any],
    window_end: datetime,
    expected_signals: tuple[str, ...] = (),
    caller: str | None = None,
    discriminator: str | None = None,
    elevated: bool | None = None,
    rates: tuple[float, float] | None = None,
    rejected: dict[str, str] | None = None,
) -> RankResult:
    changes = _infer_previous(changes)
    result = _rank(mode=mode, callee=callee, signals=signals, changes=changes, window_end=window_end,
                   expected_signals=expected_signals, caller=caller, discriminator=discriminator,
                   elevated=elevated, rates=rates, rejected=rejected or {})
    _account_for_every_change(result, changes, mode, window_end)
    _keep_relevant_missing_signals(result, expected_signals, signals)
    return result


def _when(ch: Any) -> float:
    w = _get(ch, "synced_at") or _get(ch, "at")
    return w.timestamp() if w is not None else float("-inf")


def _infer_previous(changes: list[Any]) -> list[Any]:
    """A change with no recorded previous value (an audit patch, a kubectl edit) gets the value the
    latest earlier change on the same object and field left behind, so its direction can be judged."""
    last: dict[tuple, Any] = {}
    out = []
    for ch in sorted(changes, key=_when):
        key = (_get(ch, "object_kind"), _get(ch, "object_name"), _get(ch, "field"))
        if isinstance(ch, dict) and key[2] and ch.get("previous") is None and key in last:
            before = last[key]
            ch = {**ch, "previous": _get(before, "current"), "_previous_from": _get(before, "id")}
        if key[2] and _get(ch, "current") is not None:
            last[key] = ch
        out.append(ch)
    return out


def _keep_relevant_missing_signals(result: RankResult, expected: tuple[str, ...], signals: dict[str, float]) -> None:
    """An absent signal is missing evidence only if it is the one the named limit would leave behind."""
    if not result.candidates:
        return
    top = result.candidates[0].field
    absent = {sig for sig in expected if not any(sig in name for name, v in signals.items() if v)}
    result.missing_evidence = [
        m for m in result.missing_evidence
        if not any(m == f"metric {sig} is not present in the collected telemetry" for sig in absent)
        or any(m == f"metric {sig} is not present in the collected telemetry" and field_matches_signal(top, sig)
               for sig in absent)
    ]


def _rank(*, mode, callee, signals, changes, window_end, expected_signals, caller, discriminator,
          elevated, rates, rejected) -> RankResult:
    result = RankResult(verdict=DECLINED)
    named = _rejected_by_upstream(changes, callee, window_end, mode, rejected)
    if named:
        result.candidates = named
        result.verdict = ATTRIBUTED
        return result
    if elevated is False:
        _latent(result, changes, window_end, rates)
        return result
    present = {name: v for name, v in signals.items() if v}
    for sig in expected_signals:
        if not any(sig in name for name in present):
            result.missing_evidence.append(f"metric {sig} is not present in the collected telemetry")

    if not mesh_can_cause(mode):
        if mode == UPSTREAM_ERROR:
            reason = (discriminator or "the service returned the error itself with no proxy flag") + (
                "; no mesh setting produces this")
        else:
            reason = f"no configuration field is known to produce '{mode}'"
        for ch in changes:
            if _get(ch, "field") and _get(ch, "source") in ("git", "gitops") and _get(ch, "object_kind") in _MESH_KINDS:
                result.ruled_out.append(RuledOutChange(_get(ch, "id"), _describe(ch), f"mesh configuration exonerated: {reason}"))
        result.missing_evidence.append(f"cause lies outside the mesh configuration ({reason})")
        _correlated_outside_mesh(result, callee, changes, window_end)
        return result

    groups: dict[str, list[tuple[Any, tuple[str, ...]]]] = {}
    app_changes: list[Any] = []
    for ch in changes:
        fld = _get(ch, "field")
        cid = _get(ch, "id")
        if not fld:
            continue
        if _is_app_deploy(ch) and normalise_service(_get(ch, "object_name")) in {callee, caller} - {None}:
            effective = _get(ch, "synced_at") or _get(ch, "at")
            if effective is None or effective <= window_end:
                app_changes.append(ch)
                continue
        effective = _get(ch, "synced_at") or _get(ch, "at")
        if effective is not None and effective > window_end:
            result.ruled_out.append(RuledOutChange(cid, _describe(ch), "took effect after the failing window"))
            continue
        target = normalise_service(_get(ch, "object_name"))
        if callee is not None and target != callee:
            result.ruled_out.append(RuledOutChange(
                cid, _describe(ch), f"different object ({target}); the failing calls go to {callee}"))
            continue
        if not field_matches_mode(fld, mode):
            result.ruled_out.append(RuledOutChange(cid, _describe(ch), f"field {fld} cannot cause {mode}"))
            continue
        direction = direction_supports(mode, _get(ch, "previous"), _get(ch, "current"))
        if direction.supports is False:
            inferred = _get(ch, "_previous_from")
            note = f" (previous value from {inferred})" if inferred else ""
            result.ruled_out.append(RuledOutChange(cid, _describe(ch), direction.reason + note))
            continue
        matched = tuple(sorted(name for name in present if field_matches_signal(fld, name)))
        key = _get(ch, "sha") or cid
        groups.setdefault(key, []).append((ch, matched))

    if callee is None:
        result.missing_evidence.append("no single callee could be identified from the failing client spans")

    ranked: list[tuple[tuple, RankedCandidate]] = []
    for members in groups.values():
        members.sort(key=lambda m: (-len(m[1]), _field_order(mode, _get(m[0], "field"))))
        lead, matched = members[0]
        co = tuple({"field": _get(c, "field"), "previous": _get(c, "previous"), "current": _get(c, "current"),
                    "change_event_id": _get(c, "id")} for c, _ in members[1:])
        when = _get(lead, "synced_at") or _get(lead, "at")
        cand = RankedCandidate(
            object_ref=f"{_get(lead, 'object_kind')}/{_get(lead, 'object_name')}",
            field=_get(lead, "field"), previous=_get(lead, "previous"), current=_get(lead, "current"),
            change_event_id=_get(lead, "id"), sha=_get(lead, "sha"), source=_get(lead, "source"), at=when,
            mechanism=f"{mode}: {_get(lead, 'field')} {_get(lead, 'previous')} -> {_get(lead, 'current')}",
            signals_matched=matched, co_changes=co, rank=0,
            reason=(f"field can cause {mode}; "
                    + (f"signals {', '.join(matched)} point at it" if matched else "no distinguishing signal confirms it")),
        )
        score = (len(matched), when.timestamp() if when else 0.0)
        ranked.append((score, cand))

    for ch in app_changes:
        when = _get(ch, "synced_at") or _get(ch, "at")
        ranked.append(((-1, when.timestamp() if when else 0.0), RankedCandidate(
            object_ref=f"{_get(ch, 'object_kind')}/{_get(ch, 'object_name')}", field=_get(ch, "field"),
            previous=_get(ch, "previous"), current=_get(ch, "current"), change_event_id=_get(ch, "id"),
            sha=_get(ch, "sha"), source=_get(ch, "source"), at=when,
            mechanism="application deploy: would show application 503s at both reporters",
            signals_matched=(), co_changes=(), rank=0,
            reason=("ranked below the mesh candidates: " + discriminator) if discriminator
            else "application deploy near the failure; no signal ties it to the failure mode")))

    ranked.sort(key=lambda x: x[0], reverse=True)
    result.candidates = [
        RankedCandidate(**{**c.__dict__, "rank": i + 1}) for i, (_, c) in enumerate(ranked)
    ]
    if not result.candidates or ranked[0][0][0] < 0:
        result.missing_evidence.append(
            f"no change on {callee or 'the failing callee'} touches a field that can cause {mode}")
        return result
    if len(ranked) > 1 and ranked[0][0][0] == ranked[1][0][0] and ranked[0][0][0] == 0:
        result.verdict = NEEDS_CHOICE
        result.question = ("Two or more changes could cause this and no signal separates them: "
                           + " or ".join(c.object_ref + " " + c.field for c in result.candidates[:2]) + "?")
        return result
    result.verdict = ATTRIBUTED
    return result


def _rejected_by_upstream(changes, callee, window_end, mode, rejected: dict[str, str]) -> list[RankedCandidate]:
    """A change whose value the callee's own error log names (``field=value``): the callee rejected it.

    That is direct evidence whatever the failure mode looks like from outside (a crashed upstream
    shows as ejected hosts or as errors), so it ranks before any mechanism match. Newest first.
    """
    hits = []
    for ch in changes:
        cid = _get(ch, "id")
        if cid not in rejected:
            continue
        when = _get(ch, "synced_at") or _get(ch, "at")
        if when is not None and when > window_end:
            continue
        if callee is not None and normalise_service(_get(ch, "object_name")) != callee:
            continue
        hits.append(ch)
    hits.sort(key=_when, reverse=True)
    return [
        RankedCandidate(
            object_ref=f"{_get(ch, 'object_kind')}/{_get(ch, 'object_name')}", field=_get(ch, "field"),
            previous=_get(ch, "previous"), current=_get(ch, "current"), change_event_id=_get(ch, "id"),
            sha=_get(ch, "sha"), source=_get(ch, "source"), at=_get(ch, "synced_at") or _get(ch, "at"),
            mechanism=(f"{_get(ch, 'object_name')} rejected {_get(ch, 'field')}={_get(ch, 'current')} "
                       f"and failed; {mode} followed"),
            signals_matched=(), co_changes=(), rank=i,
            reason=(f"{_get(ch, 'object_name')}'s own log {rejected[_get(ch, 'id')]} names the value this "
                    f"{_get(ch, 'source')} change set"),
        )
        for i, ch in enumerate(hits, start=1)
    ]


def _is_app_deploy(ch: Any) -> bool:
    return _get(ch, "field") == "image" or (
        _get(ch, "object_kind") in ("Deployment", "Rollout") and "image" in str(_get(ch, "field") or ""))


_MESH_KINDS = {"DestinationRule", "VirtualService", "EnvoyFilter", "PeerAuthentication", "Sidecar"}


def _relates_to(object_name: str | None, callee: str) -> bool:
    """Exact service match, or an object named after the service (``ledger.*``, ``ledger-*``).

    This is a correlation, not a cause: callers present it as "correlated with" and
    ask for review, never as an attribution.
    """
    if not object_name:
        return False
    name = object_name.lower()
    if normalise_service(name) == callee:
        return True
    stem = callee.removesuffix("-service")
    return len(stem) >= 4 and (name.startswith((stem + ".", stem + "-")))


def _correlated_outside_mesh(result: RankResult, callee: str | None, changes: list[Any], window_end: datetime) -> None:
    if callee is None:
        return
    found = []
    for ch in changes:
        effective = _get(ch, "synced_at") or _get(ch, "at")
        if effective is not None and effective > window_end:
            continue
        if _get(ch, "object_kind") in _MESH_KINDS or not _relates_to(_get(ch, "object_name"), callee):
            continue
        if _get(ch, "source") == "k8s_audit" and str(_get(ch, "message") or "").split(" ")[0] in ("get", "list", "watch"):
            continue  # reads change nothing
        found.append(ch)
    found.sort(key=lambda c: (_get(c, "synced_at") or _get(c, "at")) or window_end, reverse=True)
    for i, ch in enumerate(found, start=1):
        result.candidates.append(RankedCandidate(
            object_ref=f"{_get(ch, 'object_kind')}/{_get(ch, 'object_name')}", field=_get(ch, "field") or "",
            previous=_get(ch, "previous"), current=_get(ch, "current"), change_event_id=_get(ch, "id"),
            sha=_get(ch, "sha"), source=_get(ch, "source"), at=_get(ch, "synced_at") or _get(ch, "at"),
            mechanism="correlated only: a non-mesh change on the failing upstream before the failures",
            signals_matched=(), co_changes=(), rank=i,
            reason="correlated with the failure by object and time; no mechanism is proven"))
    if found:
        result.verdict = NEEDS_CHOICE
        result.question = ("The mesh is exonerated. Which of these non-mesh changes on "
                           f"{callee} caused the upstream errors, if any: "
                           + "; ".join(c.object_ref for c in result.candidates) + "?")


def _latent(result: RankResult, changes: list[Any], window_end: datetime, rates: tuple[float, float] | None) -> None:
    """No failure above baseline: nothing can be attributed. A change that lowered a capacity
    limit is listed by mechanism, as a limit that binds only under more load than this window had."""
    shown = (f": {rates[0]:.3%} of requests failed in the window, {rates[1]:.3%} before it"
             if rates else "")
    result.missing_evidence.append(f"no failure above the baseline in the failing window{shown}")
    latent = []
    for ch in changes:
        fld = _get(ch, "field")
        effective = _get(ch, "synced_at") or _get(ch, "at")
        if not fld or _get(ch, "object_kind") not in _MESH_KINDS:
            continue
        if effective is not None and effective > window_end:
            continue
        if not field_matches_mode(fld, POOL_OVERFLOW):
            continue
        if direction_supports(POOL_OVERFLOW, _get(ch, "previous"), _get(ch, "current")).supports is not True:
            continue
        latent.append(ch)
    latent.sort(key=lambda c: (_get(c, "synced_at") or _get(c, "at")) or window_end, reverse=True)
    for i, ch in enumerate(latent, start=1):
        result.candidates.append(RankedCandidate(
            object_ref=f"{_get(ch, 'object_kind')}/{_get(ch, 'object_name')}", field=_get(ch, "field"),
            previous=_get(ch, "previous"), current=_get(ch, "current"), change_event_id=_get(ch, "id"),
            sha=_get(ch, "sha"), source=_get(ch, "source"), at=_get(ch, "synced_at") or _get(ch, "at"),
            mechanism=f"latent {POOL_OVERFLOW}: {_get(ch, 'field')} lowered "
                      f"{_get(ch, 'previous')} -> {_get(ch, 'current')}; binds only when load exceeds it",
            signals_matched=(), co_changes=(), rank=i,
            reason="lowers a capacity limit, so it can fail at peak load; no overflow was observed in this window"))
    if latent:
        result.question = ("No failure is visible above the baseline. Check the peak-hour overflow counters for "
                           + "; ".join(c.object_ref + " " + c.field for c in result.candidates) + ".")


def _account_for_every_change(result: RankResult, changes: list[Any], mode: str, window_end: datetime) -> None:
    """Every change in the window ends up either a candidate or ruled out with a reason."""
    seen = {c.change_event_id for c in result.candidates} | {r.change_event_id for r in result.ruled_out}
    co = {c["change_event_id"]: lead for lead in result.candidates for c in lead.co_changes}
    for ch in changes:
        cid = _get(ch, "id")
        if cid in seen:
            continue
        if cid in co:
            lead = co[cid]
            note = "the cause" if lead.rank == 1 and result.verdict == ATTRIBUTED else f"candidate {lead.rank}"
            result.ruled_out.append(RuledOutChange(
                cid, _describe(ch),
                f"changed in the same commit as {note} ({lead.field}), but no observed signal points at this field"))
            continue
        effective = _get(ch, "synced_at") or _get(ch, "at")
        verb = str(_get(ch, "message") or "").split(" ")[0]
        if effective is not None and effective > window_end:
            reason = "took effect after the failing window"
        elif _get(ch, "source") == "k8s_audit" and verb in ("get", "list", "watch"):
            reason = f"read-only API call ({verb}); it changes nothing"
        elif not _get(ch, "field") and _get(ch, "source") == "git":
            # a commit whose content cannot be read can be neither proven nor excluded
            result.missing_evidence.append(
                f"{_describe(ch)}: the change's content is not recoverable"
                + (f" ({_get(ch, 'message')})" if _get(ch, "message") else "")
                + "; it can be neither proven nor excluded")
            continue
        elif not _get(ch, "field"):
            reason = "records an event, not a field change"
        else:
            reason = f"no mechanism links {_get(ch, 'object_kind')}/{_get(ch, 'object_name')} {_get(ch, 'field')} to {mode}"
        result.ruled_out.append(RuledOutChange(cid, _describe(ch), reason))
