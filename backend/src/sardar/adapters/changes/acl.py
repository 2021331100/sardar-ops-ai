"""Change ACL: Part I ``config_revisions`` and Part II ``change_events`` from all
four sources (git, gitops, k8s_audit, feature_flag) -> the ``ChangeEvent`` shape.

Returned dicts carry exactly the CONTRACTS.md ``ChangeEvent`` field names.
``raw`` keeps the original record unchanged (statement section 8: linking never
rewrites a revision).
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from sardar.adapters.traces.otlp import content_id, parse_ts
from sardar.domain.attribution.actors import actor_type

DEFAULT_EMERGENCY_PATTERN = r"^EMERGENCY-"

_DIR_KIND = {
    "destinationrules": "DestinationRule",
    "virtualservices": "VirtualService",
    "peerauthentications": "PeerAuthentication",
    "envoyfilters": "EnvoyFilter",
    "services": "Service",
    "deployments": "Deployment",
    "rollouts": "Rollout",
    "configmaps": "ConfigMap",
}
_RESOURCE_KIND = {
    "destinationrule": "DestinationRule",
    "virtualservice": "VirtualService",
    "configmap": "ConfigMap",
    "deployment": "Deployment",
    "service": "Service",
    "rollout": "Rollout",
    "envoyfilter": "EnvoyFilter",
    "peerauthentication": "PeerAuthentication",
}


def _object_from_path(path: str | None) -> tuple[str | None, str | None]:
    if not path:
        return None, None
    p = PurePosixPath(path)
    if p.name == "kustomization.yaml":
        return "Kustomization", p.parent.name or None
    kind = _DIR_KIND.get(p.parent.name)
    return (kind, p.stem) if kind else (None, None)


def _is_emergency(rec: dict, message: str | None, pattern: str) -> bool:
    if rec.get("is_emergency") is True:
        return True
    first_line = (message or "").splitlines()[0] if message else ""
    return bool(re.search(pattern, first_line))


def _base(run_id: str, source: str, rec: dict) -> dict:
    return {
        "id": rec.get("id") or content_id("CHG", rec),
        "run_id": run_id,
        "source": source,
        "at": None, "repo": None, "path": None,
        "object_kind": None, "object_name": None, "field": None,
        "previous": None, "current": None, "sha": None,
        "author": None, "merged_by": None, "actor_type": "unknown",
        "message": None, "is_emergency": False, "change_record": None,
        "merged_at": None, "synced_at": None,
        "raw": dict(rec),
    }


def from_config_revision(rec: dict, run_id: str, pattern: str = DEFAULT_EMERGENCY_PATTERN) -> dict:
    ev = _base(run_id, "git", rec)
    kind, name = rec.get("object_kind"), rec.get("object_name")
    if not kind:
        kind, name = _object_from_path(rec.get("path"))
    ev.update(
        at=parse_ts(rec.get("committed_at")), repo=rec.get("repository"), path=rec.get("path"),
        object_kind=kind, object_name=name, field=rec.get("field"),
        previous=rec.get("previous_value"), current=rec.get("current_value"),
        sha=rec.get("commit_sha"), author=rec.get("author"), merged_by=rec.get("merged_by"),
        actor_type=actor_type(rec.get("author")), message=rec.get("message"),
        is_emergency=_is_emergency(rec, rec.get("message"), pattern),
        change_record=rec.get("change_record"),
        merged_at=parse_ts(rec.get("merged_at")), synced_at=parse_ts(rec.get("synced_at")),
    )
    return ev


def from_change_event(rec: dict, run_id: str, pattern: str = DEFAULT_EMERGENCY_PATTERN) -> dict:
    source = rec.get("source", "unknown")
    ev = _base(run_id, source, rec)
    ev["at"] = parse_ts(rec.get("at"))
    if source == "git":
        kind, name = _object_from_path(rec.get("path"))
        ev.update(
            repo=rec.get("repo"), path=rec.get("path"), object_kind=kind, object_name=name,
            field=rec.get("field"), previous=rec.get("previous"), current=rec.get("current"),
            sha=rec.get("sha"), author=rec.get("author"), merged_by=rec.get("merged_by"),
            actor_type=actor_type(rec.get("author")), message=rec.get("message"),
            is_emergency=_is_emergency(rec, rec.get("message"), pattern),
            change_record=rec.get("change_record"),
        )
    elif source == "k8s_audit":
        resource = str(rec.get("resource") or "")
        rkind, _, rname = resource.partition("/")
        ev.update(
            object_kind=_RESOURCE_KIND.get(rkind.lower(), rkind or None), object_name=rname or None,
            field=rec.get("field"), previous=rec.get("previous"), current=rec.get("value", rec.get("current")),
            author=rec.get("user"), actor_type=actor_type(rec.get("user")),
            message=" ".join(str(x) for x in (rec.get("verb"), rec.get("user_agent"), rec.get("note")) if x) or None,
        )
    elif source == "feature_flag":
        ev.update(
            object_kind="FeatureFlag", object_name=rec.get("flag"), field="state",
            previous=rec.get("previous"), current=rec.get("current"),
            author=rec.get("actor"), actor_type=actor_type(rec.get("actor")),
            message=f"{rec.get('provider', 'flag')}: {rec.get('flag')} {rec.get('previous')} -> {rec.get('current')}",
        )
    elif source == "gitops" and rec.get("image"):
        image = str(rec["image"])
        name, _, tag = image.rpartition(":") if ":" in image else (image, "", None)
        ev.update(
            object_kind="Deployment", object_name=name.rsplit("/", 1)[-1] or None, field="image",
            current=tag or image, sha=rec.get("revision"), author=rec.get("initiated_by"),
            actor_type=actor_type(rec.get("initiated_by")),
            message=f"{rec.get('controller', 'gitops')} sync {rec.get('app')}: {image} {rec.get('result', '')}".strip(),
            synced_at=parse_ts(rec.get("at")),
        )
    elif source == "gitops":
        ev.update(
            object_kind=rec.get("kind") or "Application", object_name=rec.get("name") or rec.get("app"),
            sha=rec.get("revision"), author=rec.get("initiated_by"),
            actor_type=actor_type(rec.get("initiated_by")),
            message=" ".join(str(x) for x in (rec.get("controller"), rec.get("event"), rec.get("result"),
                                                rec.get("reason")) if x) or None,
            synced_at=parse_ts(rec.get("at")) if rec.get("event") == "sync" else None,
        )
    return ev


def from_remediation_attempt(rec: dict, run_id: str, earlier: list[dict]) -> dict:
    """A remediation that was already applied (``context.remediation_attempt``) is a change too.

    The record names the action, the target and the value it applied, not the field. A roll_back
    restores what the latest earlier change on that target replaced, so the field and the value it
    replaced are read from that change when its previous value is the one applied.
    """
    ev = _base(run_id, "remediation", rec)
    kind, _, name = str(rec.get("target") or "").partition("/")
    applied = rec.get("applied_value")
    at = parse_ts(rec.get("at"))
    before = [c for c in earlier if c["object_kind"] == kind and c["object_name"] == name
              and c["field"] and c["at"] is not None and (at is None or c["at"] <= at)]
    undone = max((c for c in before if str(c["previous"]) == str(applied)), key=lambda c: c["at"], default=None)
    action = rec.get("action") or "remediation"
    ev.update(
        at=at, object_kind=kind or None, object_name=name or None,
        field=undone["field"] if undone else None,
        previous=undone["current"] if undone else None, current=applied,
        author=rec.get("actor") or "remediation", actor_type=actor_type(rec.get("actor") or "remediation-bot"),
        message=" ".join(str(x) for x in (action, rec.get("target"), "->", applied,
                                          f"(undoes {undone['id']})" if undone else None,
                                          f"({rec['note']})" if rec.get("note") else None) if x is not None),
    )
    return ev


def normalise_changes(data: dict, run_id: str) -> list[dict]:
    """All change records in a fixture, oldest first."""
    context = data.get("context") or {}
    pattern = context.get("declared_emergency_pattern") or DEFAULT_EMERGENCY_PATTERN
    if "config_revisions" in data:
        events = [from_config_revision(r, run_id, pattern) for r in data["config_revisions"]]
    else:
        events = [from_change_event(r, run_id, pattern) for r in data.get("change_events", [])]
    attempts = context.get("remediation_attempt")
    for rec in [attempts] if isinstance(attempts, dict) else list(attempts or []):
        events.append(from_remediation_attempt(rec, run_id, events))
    return sorted(events, key=lambda e: (e["at"] is None, e["at"] or 0))


def searched_sources(data: dict) -> list[str]:
    """Every source this adapter queried, whether or not it returned anything."""
    remediation = ["remediation"] if (data.get("context") or {}).get("remediation_attempt") else []
    if "config_revisions" in data:
        return ["git", *remediation]
    return ["git", "gitops", "k8s_audit", "feature_flag", *remediation]
