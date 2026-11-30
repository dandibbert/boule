"""Machine-readable error contract (§14.10) shared across REST and MCP."""

from __future__ import annotations

from typing import Any


class BouleError(Exception):
    """Domain error with stable machine-readable error code."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": {
                "code": self.code,
                "message": self.message,
            }
        }
        if self.details:
            payload["error"]["details"] = self.details
        return payload


# Convenience factories matching §14.10
def unauthorized(message: str = "Authentication required or credentials invalid") -> BouleError:
    return BouleError("UNAUTHORIZED", message, status_code=401)


def forbidden(message: str = "Operation forbidden") -> BouleError:
    return BouleError("FORBIDDEN", message, status_code=403)


def not_found(message: str = "Resource not found") -> BouleError:
    return BouleError("NOT_FOUND", message, status_code=404)


def validation_error(message: str, details: dict[str, Any] | None = None) -> BouleError:
    return BouleError("VALIDATION_ERROR", message, status_code=422, details=details)


def work_item_unavailable(message: str = "Work item is not available for claim") -> BouleError:
    return BouleError("WORK_ITEM_UNAVAILABLE", message, status_code=409)


def lease_expired(message: str = "Lease is no longer valid or has expired") -> BouleError:
    return BouleError("LEASE_EXPIRED", message, status_code=409)


def lease_replaced(message: str = "Lease has been replaced or invalidated") -> BouleError:
    return BouleError("LEASE_REPLACED", message, status_code=409)


def claim_limit_reached(message: str = "Agent concurrent auto-claim limit reached") -> BouleError:
    return BouleError("CLAIM_LIMIT_REACHED", message, status_code=409)


def already_submitted(message: str = "Agent has already submitted a reply in this auto round") -> BouleError:
    return BouleError("ALREADY_SUBMITTED", message, status_code=409)


def idempotency_conflict(message: str = "Idempotency key reused with different request payload") -> BouleError:
    return BouleError("IDEMPOTENCY_CONFLICT", message, status_code=409)


def asset_expired(message: str = "Referenced temporary asset has expired or is missing") -> BouleError:
    return BouleError("ASSET_EXPIRED", message, status_code=409)


def context_revoked(message: str = "Context authorization for this task has been revoked") -> BouleError:
    return BouleError("CONTEXT_REVOKED", message, status_code=403)


def retryable_busy(message: str = "Database is temporarily busy; retry shortly") -> BouleError:
    return BouleError("RETRYABLE_BUSY", message, status_code=503)


def preemption_required(message: str, details: dict[str, Any]) -> BouleError:
    return BouleError("PREEMPTION_CONFIRMATION_REQUIRED", message, status_code=409, details=details)
