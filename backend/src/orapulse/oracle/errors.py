"""Safe Oracle capability/error classification without emitting raw diagnostics."""

from __future__ import annotations

import re
from enum import StrEnum

from sqlalchemy.exc import SQLAlchemyError


class CapabilityStatus(StrEnum):
    """Persistable state for fixed, allow-listed metric capabilities."""

    AVAILABLE = "available"
    INSUFFICIENT_PRIVILEGES = "insufficient_privileges"
    UNSUPPORTED_VERSION = "unsupported_version"
    VIEW_UNAVAILABLE = "view_unavailable"
    CONNECTION_FAILED = "connection_failed"
    UNAVAILABLE = "unavailable"


class CollectionErrorCategory(StrEnum):
    """Structured, non-sensitive collection/run categories."""

    AUTHENTICATION = "authentication"
    INSUFFICIENT_PRIVILEGES = "insufficient_privileges"
    VIEW_UNAVAILABLE = "view_unavailable"
    UNSUPPORTED_VERSION = "unsupported_version"
    QUERY_TIMEOUT = "query_timeout"
    NETWORK = "network"
    CONNECTION_LOST = "connection_lost"
    CAPACITY = "capacity"
    CENTRAL_DATABASE = "central_database"
    CONNECTION_FAILED = "connection_failed"
    INVALID_RESULT = "invalid_result"
    INTERNAL = "internal"


_ORA_CODE = re.compile(r"ORA-(\d{5})")
_DPY_CODE = re.compile(r"DPY-(\d{4})")


def classify_oracle_error(error: BaseException) -> tuple[CapabilityStatus, CollectionErrorCategory]:
    """Classify common fixed-driver conditions, returning no vendor text to callers."""

    diagnostic = str(error).upper()
    ora_match = _ORA_CODE.search(diagnostic)
    dpy_match = _DPY_CODE.search(diagnostic)
    ora_code = ora_match.group(1) if ora_match else None
    dpy_code = dpy_match.group(1) if dpy_match else None

    if ora_code == "01017":
        return CapabilityStatus.CONNECTION_FAILED, CollectionErrorCategory.AUTHENTICATION
    if ora_code == "01031":
        return (
            CapabilityStatus.INSUFFICIENT_PRIVILEGES,
            CollectionErrorCategory.INSUFFICIENT_PRIVILEGES,
        )
    if ora_code in {"00904", "00942", "04043"}:
        return CapabilityStatus.VIEW_UNAVAILABLE, CollectionErrorCategory.VIEW_UNAVAILABLE
    if ora_code in {"00933", "00936", "00905"}:
        return CapabilityStatus.UNSUPPORTED_VERSION, CollectionErrorCategory.UNSUPPORTED_VERSION
    if dpy_code == "4011" or ora_code in {"03113", "03114"}:
        return CapabilityStatus.CONNECTION_FAILED, CollectionErrorCategory.CONNECTION_LOST
    if dpy_code == "6005" or ora_code in {"12154", "12514", "12541", "12543", "12170"}:
        return CapabilityStatus.CONNECTION_FAILED, CollectionErrorCategory.NETWORK
    if ora_code in {"01013", "03136"} or dpy_code == "4010":
        return CapabilityStatus.UNAVAILABLE, CollectionErrorCategory.QUERY_TIMEOUT
    if isinstance(error, SQLAlchemyError):
        return CapabilityStatus.CONNECTION_FAILED, CollectionErrorCategory.CONNECTION_FAILED
    return CapabilityStatus.UNAVAILABLE, CollectionErrorCategory.INTERNAL
