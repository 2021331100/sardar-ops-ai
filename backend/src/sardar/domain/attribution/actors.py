"""Who made a change: human, bot, service account, or unknown.

Only an *identified human principal* triggers the 30-minute recency guard, so the
classification is deliberately conservative: a team name, a console, an unsigned
``unknown <dev@laptop>`` author or an empty value is ``unknown``, not ``human``.
"""

from __future__ import annotations

import re

HUMAN = "human"
BOT = "bot"
SERVICE_ACCOUNT = "service_account"
UNKNOWN = "unknown"

_BOT = re.compile(r"\[bot\]|(^|[^a-z])bot($|[^a-z])|-bot@|^(auto-sync|self-heal|argocd|flux|renovate|dependabot)\b", re.IGNORECASE)
_EMAIL = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$", re.IGNORECASE)


def actor_type(actor: str | None) -> str:
    if actor is None:
        return UNKNOWN
    text = str(actor).strip()
    if not text or text.lower().startswith("unknown"):
        return UNKNOWN
    if text.startswith("system:serviceaccount:"):
        return SERVICE_ACCOUNT
    if _BOT.search(text):
        return BOT
    if _EMAIL.match(text):
        return HUMAN
    return UNKNOWN
