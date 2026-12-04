"""Incidents API (CONTRACTS.md §9). Owner: Sagor.

GET /incidents, GET /incidents/{id}, PATCH /incidents/{id}, POST /incidents/{id}/reopen, GET /history/{entity_id}.
Implemented in step 2 (sagor.md) on top of the event store and IncidentCommandService.
"""

from fastapi import APIRouter

router = APIRouter(tags=["incidents"])
