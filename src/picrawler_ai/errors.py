"""Errors of the service. Their reasons are the ones of the backend ``BlockedReason``."""

from enum import StrEnum


class Reason(StrEnum):
    DISABLED = "disabled"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    QUIET_HOURS = "quiet_hours"
    BUDGET_BLOCKED = "budget_blocked"
    INVALID_REPLY = "invalid_reply"
    # Only on the wire: the answer was interrupted on request.
    CANCELLED = "cancelled"


class ServiceError(Exception):
    """Base class: an answer cannot be produced."""

    reason: Reason = Reason.UNAVAILABLE


class UnavailableError(ServiceError):
    reason = Reason.UNAVAILABLE


class DisabledError(ServiceError):
    reason = Reason.DISABLED


class QuietHoursError(ServiceError):
    reason = Reason.QUIET_HOURS


class BudgetBlockedError(ServiceError):
    reason = Reason.BUDGET_BLOCKED


class InvalidReplyError(ServiceError):
    reason = Reason.INVALID_REPLY
