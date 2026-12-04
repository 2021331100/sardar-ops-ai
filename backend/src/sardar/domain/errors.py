"""Domain errors. Code form of CONTRACTS.md §7. Owner: Sagor. Standard library only.

app/errors.py maps each class to its HTTP status and the body {"error", "message", "detail"}.
"""

from __future__ import annotations


class DomainError(Exception):
    code: str = "DOMAIN_ERROR"

    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail

    def to_body(self) -> dict[str, str]:
        return {"error": self.code, "message": self.message, "detail": self.detail}


class ValidationFailed(DomainError):
    code = "VALIDATION_FAILED"


class NotFound(DomainError):
    """Unknown incident / plan / action / object / revision. Never substitute a different ID."""

    code = "NOT_FOUND"


class ForbiddenRole(DomainError):
    code = "FORBIDDEN_ROLE"


class ApprovalMissing(DomainError):
    code = "APPROVAL_MISSING"


class InvalidTransition(DomainError):
    code = "INVALID_TRANSITION"


class RecentHumanChange(DomainError):
    code = "RECENT_HUMAN_CHANGE"


class ControllerConflict(DomainError):
    code = "CONTROLLER_CONFLICT"


class VerificationMissing(DomainError):
    code = "VERIFICATION_MISSING"


class KillSwitchOn(DomainError):
    code = "KILL_SWITCH_ON"


class DegradedReadOnly(DomainError):
    code = "DEGRADED_READ_ONLY"


class AiUnavailable(DomainError):
    code = "AI_UNAVAILABLE"


class VersionConflict(DomainError):
    """Optimistic-concurrency failure in AuditStore.append (expected_version mismatch)."""

    code = "VERSION_CONFLICT"
