"""RunCatalog for the pipeline runner (owner: Milon). Path fixed in CONTRACTS §4 / app/deps.py.

Sagor's deps builds it as ``RunCatalogAdapter(store)``. It resolves a run id to the
ScenarioRun a replay stored, and also hands the Collect/Observe stages their data source
and the active SLO configuration (``from_services`` reads ``observe_source`` and
``observe_config`` from here), so the domain stages never import an adapter.
An unknown run id returns None; it is never replaced by another run.
"""
from __future__ import annotations

from typing import Any

from sardar.adapters.ingest.observe_store import ObserveStore
from sardar.adapters.metrics.factory import SelectedObserveSource
from sardar.domain.slo.stage import ObserveConfig
from sardar.domain.types import ScenarioRun


class RunCatalogAdapter:
    def __init__(self, store: Any) -> None:
        self.store = ObserveStore(store.db_path)
        # series reads follow config/adapters.yaml ports.metrics (read on each call); run facts and
        # request observations stay on the store the replay filled
        self.observe_source = SelectedObserveSource(self.store)

    def get_run(self, run_id: str) -> ScenarioRun | None:
        doc = self.store.get_run(run_id)
        return ObserveStore.scenario_run(doc) if doc is not None else None

    def observe_config(self) -> ObserveConfig:
        from sardar.adapters.ingest.replay import observe_config

        return observe_config(self.store)
