"""R8 export: the configured indicators as OpenSLO v1 YAML or Prometheus recording/alert rules.

Both are generated from the same LongSliSpec list and ladder the evaluator uses, so the
exported rules page on the same thresholds the platform shows. Plain text is built here
(the domain has no YAML library); the output is valid YAML.
"""
from __future__ import annotations

import re

from sardar.domain.slo.burn import parse_duration
from sardar.domain.slo.config import LadderTier
from sardar.domain.slo.longrun import LongSliSpec


def _q(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def selector(match: dict[str, str], without: tuple[str, ...] = (), extra: dict[str, str] | None = None) -> str:
    parts = []
    for key, val in {**match, **(extra or {})}.items():
        if key.endswith("_re"):
            parts.append(f"{key[:-3]}=~{_q(val)}")
        else:
            parts.append(f"{key}={_q(val)}")
    parts.extend(f'{label}=""' for label in without)
    return "{" + ",".join(parts) + "}"


def _metric_name(spec: LongSliSpec) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", spec.id)


def _by(spec: LongSliSpec) -> str:
    return f" by ({spec.group_by})" if spec.group_by else ""


def error_ratio_expr(spec: LongSliSpec, window: str) -> str:
    by = _by(spec)
    if spec.kind == "latency":
        good = selector(spec.match, spec.without, {"le": spec.threshold_le or "+Inf"})
        total = selector(spec.match, spec.without, {"le": "+Inf"})
        return (f"1 - (sum{by}(rate({spec.metric}{good}[{window}])) / "
                f"sum{by}(rate({spec.metric}{total}[{window}])))")
    bad = selector(spec.match, spec.without, spec.bad)
    if spec.total_match is not None:
        total = selector(spec.total_match, spec.total_without)
        join = f" / ignoring({spec.group_by}) group_left " if spec.group_by else " / "
        return (f"sum{by}(rate({spec.metric}{bad}[{window}])){join}"
                f"sum(rate({spec.metric}{total}[{window}]))")
    total = selector(spec.match, spec.without)
    return (f"sum{by}(rate({spec.metric}{bad}[{window}])) / "
            f"sum{by}(rate({spec.metric}{total}[{window}]))")


def prometheus_rules(specs: list[LongSliSpec], ladder: tuple[LadderTier, ...], service: str) -> str:
    windows = sorted({w for t in ladder for w in (t.long, t.short)}, key=lambda w: parse_duration(w))
    lines = ["groups:"]
    for spec in specs:
        name = _metric_name(spec)
        lines += [f"  - name: sardar-slo-{name}", "    rules:"]
        for w in windows:
            lines += [f"      - record: sli:{name}:error_ratio_rate{w}",
                      f"        expr: {_q(error_ratio_expr(spec, w))}"]
        budget = 1 - spec.objective
        for t in ladder:
            cond = (f"sli:{name}:error_ratio_rate{t.long} > ({t.factor:g} * {budget:.6g}) and "
                    f"sli:{name}:error_ratio_rate{t.short} > ({t.factor:g} * {budget:.6g})")
            lines += [f"      - alert: {name}_burn_tier{t.tier}",
                      f"        expr: {_q(cond)}",
                      "        for: 2m",
                      "        labels:",
                      f"          severity: {t.action}",
                      f"          service: {service}",
                      "        annotations:",
                      f"          summary: {_q(f'{spec.id}: burn above {t.factor:g}x over {t.long} and {t.short}')}"]
        lines += [f"      - alert: {name}_no_data",
                  f"        expr: {_q(f'absent_over_time({spec.metric}{selector(spec.match)}[5m])')}",
                  "        for: 2m",
                  "        labels:",
                  "          severity: page",
                  f"          service: {service}",
                  "        annotations:",
                  f"          summary: {_q(f'{spec.id}: no data (scrape gap); the indicator is not healthy by default')}"]
        if spec.budgeting_method == "timeslices":
            lines.append(f"      # {spec.id} is budgeted in timeslices by the platform; these rules use the occurrence ratio")
    return "\n".join(lines) + "\n"


def openslo(specs: list[LongSliSpec], service: str) -> str:
    docs = []
    for spec in specs:
        name = f"{service}-{spec.id}".lower()
        if spec.kind == "latency":
            good = f"{spec.metric}{selector(spec.match, spec.without, {'le': spec.threshold_le or '+Inf'})}"
            total = f"{spec.metric}{selector(spec.match, spec.without, {'le': '+Inf'})}"
            good_q, bad_q = f"sum(rate({good}[1m]))", None
        else:
            total = f"{spec.metric}{selector(spec.total_match or spec.match, spec.total_without if spec.total_match else spec.without)}"
            bad_q = f"sum(rate({spec.metric}{selector(spec.match, spec.without, spec.bad)}[1m]))"
            good_q = None
        total_q = f"sum(rate({total}[1m]))"
        method = "Timeslices" if spec.budgeting_method == "timeslices" else "Occurrences"
        lines = [
            "apiVersion: openslo/v1",
            "kind: SLO",
            "metadata:",
            f"  name: {name}",
            f"  displayName: {_q(spec.description or spec.id)}",
            "spec:",
            f"  service: {service}",
            f"  budgetingMethod: {method}",
            "  timeWindow:",
            f"    - duration: {spec.window_days}d",
            "      isRolling: true",
            "  indicator:",
            "    metadata:",
            f"      name: {name}-sli",
            "    spec:",
            "      ratioMetric:",
            "        counter: true",
        ]
        source = "metricSource:\n            type: Prometheus\n            spec:\n              query: "
        if good_q:
            lines.append("        good:\n          " + source + _q(good_q))
        else:
            lines.append("        bad:\n          " + source + _q(bad_q or ""))
        lines.append("        total:\n          " + source + _q(total_q))
        lines += ["  objectives:", f"    - displayName: {_q(spec.id)}", f"      target: {spec.objective}"]
        if method == "Timeslices":
            lines += [f"      timeSliceTarget: {spec.timeslice_good_ratio}", "      timeSliceWindow: 1m"]
        if spec.group_by:
            lines.insert(lines.index("  indicator:"), f"  # one objective per {spec.group_by} label value")
        docs.append("\n".join(lines))
    return "---\n" + "\n---\n".join(docs) + "\n"
