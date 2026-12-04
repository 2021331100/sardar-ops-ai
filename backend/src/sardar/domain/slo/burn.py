"""Multi-window, multi-burn-rate ladder (R1, statement §4.2 and Appendix C).

burn = error_rate / (1 - objective). A tier fires only when the long AND the short
window both burn at or above its factor.

A fixture covers only a few minutes, so windows longer than the data need an explicit
assumption (errata #5). It is configuration, and it is written into every result:

* ``sustained``   - the observed rate held for the whole window.
* ``prior_clean`` - the time before the data was clean at the same traffic
                    (5 minutes at 14.2% inside 1 hour gives 11.8x).

For the readings named in ``prior_clean_beyond_data_readings`` the configured assumption
applies only to tiers whose short window the data covers; a tier whose short window is
longer than the data reads ``prior_clean`` there.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sardar.domain.slo.config import LadderTier

_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


def parse_duration(text: str) -> timedelta:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smhdw])\s*", text)
    if not m:
        raise ValueError(f"unsupported window '{text}' (use e.g. 5m, 1h, 3d)")
    return timedelta(**{_UNITS[m.group(2)]: float(m.group(1))})


def burn_rate(error_rate: float, objective: float) -> float:
    return error_rate / (1.0 - objective)


def _fmt(td: timedelta) -> str:
    secs = int(td.total_seconds())
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs % size == 0 and secs >= size:
            return f"{secs // size}{unit}"
    return f"{secs}s"


@dataclass(frozen=True)
class WindowBurn:
    window: str
    total: int
    bad: int
    error_rate: float | None
    burn: float | None
    coverage: float            # share of the window covered by data (1.0 = full)
    assumption: str | None     # set when coverage < 1


@dataclass(frozen=True)
class TierEvaluation:
    tier: int
    long_window: str
    short_window: str
    threshold: float
    action: str
    long: WindowBurn
    short: WindowBurn

    @property
    def firing(self) -> bool:
        return (self.long.burn is not None and self.short.burn is not None
                and self.long.burn >= self.threshold and self.short.burn >= self.threshold)

    @property
    def assumption(self) -> str | None:
        notes = [w.assumption for w in (self.long, self.short) if w.assumption]
        return "; ".join(notes) or None


def window_burn(samples: tuple[tuple[datetime, bool], ...], data_start: datetime, data_end: datetime,
                window: str, objective: float, assumption: str) -> WindowBurn:
    """Burn over [data_end - window, data_end)."""
    length = parse_duration(window)
    span = data_end - data_start
    start = data_end - length
    total = bad = 0
    for ts, is_bad in samples:
        if start <= ts < data_end:
            total += 1
            bad += is_bad
    covered = min(length, span)
    coverage = covered / length if length else 1.0
    note: str | None = None
    rate: float | None
    if total == 0:
        rate = None
    elif coverage >= 1.0:
        rate = bad / total
    elif assumption == "prior_clean":
        scaled_total = total / coverage
        rate = bad / scaled_total
        note = (f"{window}: data covers {_fmt(covered)}; assumed the prior "
                f"{_fmt(length - covered)} was clean at the same traffic")
    else:
        rate = bad / total
        note = f"{window}: data covers {_fmt(covered)}; assumed the observed rate held for the whole window"
    return WindowBurn(
        window=window, total=total, bad=bad, error_rate=rate,
        burn=None if rate is None else burn_rate(rate, objective),
        coverage=coverage, assumption=note,
    )


def tier_assumption(tier: LadderTier, data_start: datetime, data_end: datetime, assumption: str,
                    prior_clean_beyond_data: bool) -> str:
    """With ``prior_clean_beyond_data``, the configured assumption may only stretch data the
    short window actually saw: when even the short window is longer than the data, nothing
    shows the rate held, so the tier reads its windows as ``prior_clean``. A 5-minute fixture
    keeps the configured assumption for the 1h/5m tier and uses ``prior_clean`` from the
    6h/30m tier on.
    """
    if prior_clean_beyond_data and parse_duration(tier.short) > data_end - data_start:
        return "prior_clean"
    return assumption


def evaluate_ladder(samples: tuple[tuple[datetime, bool], ...], data_start: datetime, data_end: datetime,
                    ladder: tuple[LadderTier, ...], objective: float, assumption: str,
                    prior_clean_beyond_data: bool = False) -> list[TierEvaluation]:
    out = []
    for t in ladder:
        a = tier_assumption(t, data_start, data_end, assumption, prior_clean_beyond_data)
        out.append(TierEvaluation(
            tier=t.tier, long_window=t.long, short_window=t.short, threshold=t.factor, action=t.action,
            long=window_burn(samples, data_start, data_end, t.long, objective, a),
            short=window_burn(samples, data_start, data_end, t.short, objective, a),
        ))
    return out
