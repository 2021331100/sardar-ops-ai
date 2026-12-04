"""Label normalisation for correlating telemetry to services and mesh objects.

Envoy names upstream clusters like ``outbound|8080||ledger-service.payments.svc.cluster.local``.
Spans say ``server.address = ledger-service``; logs may say ``upstream = ledger-service``.
All of these must reduce to one service id before evidence can be joined.

Matching is exact on the normalised name. Two services whose names are merely
similar (``fx-rates-service`` vs ``fx-rates-cache``) are different entities
(statement section 8), so no fuzzy or prefix matching is done here.
"""

from __future__ import annotations

import re

_CLUSTER = re.compile(
    r"^(?P<direction>outbound|inbound)\|(?P<port>\d*)\|(?P<subset>[^|]*)\|(?P<host>.*)$"
)


def normalise_service(label: str | None) -> str | None:
    """Reduce a cluster name, FQDN, host:port or plain name to a bare service id.

    Returns ``None`` for empty input. Never guesses: an unrecognised shape is
    returned lower-cased and stripped, not mapped to the nearest known service.
    """
    if label is None:
        return None
    text = str(label).strip()
    if not text or text == "-":
        return None
    match = _CLUSTER.match(text)
    if match:
        text = match.group("host")
    # host:port -> host
    if ":" in text and not text.startswith("["):
        host, _, port = text.rpartition(":")
        if port.isdigit():
            text = host
    # ledger-service.payments.svc.cluster.local -> ledger-service
    if "." in text:
        text = text.split(".", 1)[0]
    return text.lower()


def cluster_subset(label: str | None) -> str | None:
    """Return the subset of an Envoy cluster name (e.g. ``canary``), if any."""
    if not label:
        return None
    match = _CLUSTER.match(str(label).strip())
    if not match:
        return None
    return match.group("subset") or None


def same_entity(a: str | None, b: str | None) -> bool:
    """True only when both labels normalise to exactly the same service id."""
    na, nb = normalise_service(a), normalise_service(b)
    return na is not None and na == nb


def resolve_known(label: str | None, known_services: set[str] | list[str]) -> str | None:
    """Map a label to a known service id, or ``None`` if it is unknown.

    Unknown identifiers are never converted into a valid one (statement section 8);
    the caller must report ``None`` as unknown and keep the record in review.
    """
    name = normalise_service(label)
    if name is None:
        return None
    return name if name in set(known_services) else None
