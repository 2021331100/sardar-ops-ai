"""Severity from measured impact and burn rate, never from how loud the symptom is (R3, §3).

SEV-1  user-visible burn crosses a paging tier (the tier, windows and threshold are named)
SEV-2  degradation confined to a subset: a canary, a replica, a route, an internal dependency
SEV-3  a configuration or health anomaly with no measured user-visible impact
None   nothing abnormal: the Observe stage ends the chain without an incident

Log counts are not an input here, on purpose.
"""
from __future__ import annotations

from dataclasses import dataclass

SEV_1, SEV_2, SEV_3 = "SEV-1", "SEV-2", "SEV-3"


@dataclass(frozen=True)
class SeverityDecision:
    severity: str | None
    reason: str
    scope: str            # service | subset | replica | internal | none
    page: bool


def _fmt(x: float) -> str:
    return f"{x:.1f}x" if x < 10 else f"{x:.0f}x"


def decide_severity(*, service: str, page: bool, firing: list[tuple[int, str, str, float, float]],
                    single_window_burn: float, low_traffic: bool, user_visible_bad: int, user_visible_total: int,
                    unhealthy_pods: list[str], known_replicas: int,
                    subset_failures: dict[str, int], other_excluded_failures: dict[str, int],
                    on_edge_path: bool) -> SeverityDecision:
    """``firing`` holds (tier, long window, short window, threshold, long burn) for each firing tier."""
    burn = _fmt(single_window_burn)
    if not on_edge_path:
        if user_visible_bad:
            return SeverityDecision(SEV_2, f"{service} is off the edge request path; "
                                    f"{user_visible_bad:,} failures are internal only", "internal", False)
        return SeverityDecision(None, f"{service} is off the edge request path; no internal failures", "none", False)

    if page and firing:
        tier, long_w, short_w, threshold, long_burn = firing[0]
        return SeverityDecision(
            SEV_1,
            f"user-visible burn {burn} over {short_w}, {_fmt(long_burn)} over {long_w}: "
            f"tier {tier} page threshold {threshold:g}x crossed on both windows "
            f"({user_visible_bad:,} of {user_visible_total:,} requests failed)",
            "service", True)

    below = f"user-visible burn {burn} is below every paging tier"
    if low_traffic:
        below = f"insufficient traffic ({user_visible_total:,} user-visible requests); no burn alert"

    if unhealthy_pods:
        ready = known_replicas - len(unhealthy_pods)
        return SeverityDecision(
            SEV_2,
            f"{', '.join(unhealthy_pods)} not ready ({ready} of {known_replicas} replicas ready); "
            f"blast radius limited to that replica; {below}",
            "replica", False)

    subset = {k: v for k, v in subset_failures.items() if v}
    if subset:
        what = ", ".join(f"{v:,} failures in {k}" for k, v in subset.items())
        return SeverityDecision(SEV_2, f"degradation confined to a subset ({what}, excluded from the "
                                f"user-visible indicator); {below}", "subset", False)

    other = {k: v for k, v in other_excluded_failures.items() if v}
    if other:
        what = ", ".join(f"{v:,} failed requests removed by {k}" for k, v in other.items())
        return SeverityDecision(SEV_3, f"anomaly with no user-visible burn ({what}); {below}", "none", False)

    if low_traffic and user_visible_bad:
        return SeverityDecision(SEV_3, below, "none", False)

    return SeverityDecision(None, f"no user-visible burn on {service}; {below}", "none", False)
