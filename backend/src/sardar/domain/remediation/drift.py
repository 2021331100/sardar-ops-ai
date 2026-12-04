"""When a GitOps controller puts Git's value back over an out-of-band fix (platform alert #3). Owner: Ebratul.

The safety chain refuses a direct write on an object a reconciler owns, except while a deny sync window
pauses that reconciler: then a human may approve the write, and it holds only until the window closes
(sync_window guard). The controller does not forget: once it may sync again it applies Git, which still
holds the bad value, and the fix is gone.

`revert_due` answers, for one applied direct write, whether that moment has come. Sim time is frozen per
run at `sim_now`; after a write it moves on with the wall clock (the run's minute after the write is the
real minute after it), so a 30 s self-heal is seen 30 s later and a window that ends at 03:00 is seen when
the run's clock passes 03:00.

  - window active at the write: due when it is no longer active at the run's clock
  - no window: due after the controller's revert time (self-heal) or interval (Flux-style)

The service then writes Git's value back as the controller (history keeps it) and records
`action_failed` with reason `controller_revert`, which Sagor's alert #3 reads.
"""
from __future__ import annotations

import dataclasses
from datetime import datetime, timedelta
from typing import Any

from sardar.domain.safety.context import (
    SafetyContext,
    active_deny_window,
    changes_to,
    owning_controllers,
    reconcile_behaviour,
)

CONTROLLER_REVERT = "controller_revert"   # the reason platform alert #3 matches exactly
DIRECT_KINDS = frozenset({"roll_back"})    # the only direct writes that touch Git-owned config


def fields_of(action: Any) -> list[dict]:
    """[{field, from_value (Git's value), to_value (the fix)}] of a direct roll_back."""
    a = action.args
    return list(a.get("fields") or [{"field": a["field"], "from_value": a.get("from_value"), "to_value": a["to_value"]}])


def revert_due(ctx: SafetyContext, action: Any, applied_at: datetime, now: datetime) -> dict | None:
    """The controller that reverts this write now, or None (not owned, still held, or not yet)."""
    if action.kind not in DIRECT_KINDS or (action.args or {}).get("via") == "git_pr":
        return None
    owners = [(c, b) for c in owning_controllers(ctx, changes_to(ctx, action.target))
              if (b := reconcile_behaviour(c)) is not None]
    if not owners:
        return None
    controller, behaviour = owners[0]
    elapsed = max(0.0, (now - applied_at).total_seconds())
    run_clock = ctx.sim_now + timedelta(seconds=elapsed)
    held = active_deny_window(ctx, controller)
    name = controller.get("name") or "controller"
    if held is not None:
        if active_deny_window(dataclasses.replace(ctx, sim_now=run_clock), controller) is not None:
            return None
        until = held.get("until")
        how = (f"the {name} deny sync window closed{' at ' + until.strftime('%H:%M') if until else ''} and "
               f"{name} applied Git again")
    else:
        seconds = behaviour["reverts_within_seconds"]
        if seconds is None or elapsed < seconds:
            return None
        how = (f"{name} self-heal put Git's value back within {seconds} s" if behaviour["mode"] == "self_heal"
               else f"{name} reconciled after {controller.get('interval') or f'{seconds} s'} and applied Git again")
    return {"controller": name, "app": controller.get("app") or name, "path": controller.get("path"),
            "mode": behaviour["mode"], "run_clock": run_clock, "how": how}
