"""Caller -> callee dependency graph from the scenario's edge path (statement §3).

The edge path is a list of levels; a level is one service or a list of parallel services:
``["gateway-edge", "payments-api", ["ledger-service", "kyc-service", "fx-rates-service"]]``.
Blast radius follows only the caller direction: a failure in a callee reaches users through
its callers, never through services that merely share a team, namespace or callee (R3).
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class DependencyGraph:
    edges: frozenset[tuple[str, str]]      # (caller, callee)
    edge_services: frozenset[str]

    @classmethod
    def from_edge_path(cls, edge_path: list[Any] | None) -> DependencyGraph:
        levels = [[x] if isinstance(x, str) else [str(y) for y in x] for x in (edge_path or [])]
        edges = {(a, b) for upper, lower in itertools.pairwise(levels) for a in upper for b in lower}
        return cls(frozenset(edges), frozenset(s for level in levels for s in level))

    def on_edge_path(self, service: str) -> bool:
        return service in self.edge_services

    def callers_of(self, service: str) -> list[str]:
        """Every service that reaches ``service`` through calls, nearest first."""
        out: list[str] = []
        frontier = [service]
        while frontier:
            nxt = sorted({a for a, b in self.edges if b in frontier and a not in out and a != service})
            out.extend(nxt)
            frontier = nxt
        return out
