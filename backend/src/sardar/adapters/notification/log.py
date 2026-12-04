"""Structured-log notifications: one JSON line per notice on the `sardar.notify` logger. Owner: Ebratul.

The API and the worker install JSON logging (app/telemetry.py), so the line carries trace_id and span_id
and joins the relay's span.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict

from sardar.domain.remediation.notifications import WARNING, Notice


class LogNotifier:
    def __init__(self, logger: logging.Logger | None = None) -> None:
        self.log = logger or logging.getLogger("sardar.notify")

    def notify(self, notice: Notice) -> None:
        level = logging.WARNING if notice.level == WARNING else logging.INFO
        self.log.log(level, json.dumps({"notification": asdict(notice)}, default=str))
