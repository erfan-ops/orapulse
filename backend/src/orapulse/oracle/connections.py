"""Bounded, read-only per-target Oracle engine lifecycle."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from threading import BoundedSemaphore, Condition, Lock
from time import monotonic
from typing import TYPE_CHECKING, Final, Protocol, cast

import oracledb
import structlog
from sqlalchemy import URL, Engine, create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from orapulse.core.config import Settings
from orapulse.core.secrets import decrypt_secret

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection

    from orapulse.oracle.collector import TargetCollection
    from orapulse.oracle.metrics import MetricGroup


class OracleCollector(Protocol):
    """Typed collector contract used only over a manager-enforced read-only connection."""

    def collect(
        self,
        connection: Connection,
        group: MetricGroup,
        *,
        target_id: str,
        row_limit: int,
        sql_row_limit: int,
        include_sql_text: bool = False,
        now: datetime | None = None,
    ) -> TargetCollection: ...


log = structlog.get_logger(__name__)


class AuthenticationMode(StrEnum):
    """Supported Oracle authentication modes; SYS access must be explicit."""

    PASSWORD = "password"
    SYSDBA = "sysdba"


@dataclass(frozen=True, slots=True)
class TargetConnection:
    """Safe target connection metadata plus ciphertext, never a plaintext password."""

    target_id: str
    host: str
    port: int
    service_name: str
    username: str
    encrypted_password: str = field(repr=False)
    authentication_mode: AuthenticationMode = AuthenticationMode.PASSWORD

    def __post_init__(self) -> None:
        if not 1 <= self.port <= 65535:
            raise ValueError("Oracle target port must be between 1 and 65535")
        if not self.target_id or len(self.target_id) > 128:
            raise ValueError("Oracle target identifier length must be between 1 and 128")
        if not self.username or len(self.username) > 128:
            raise ValueError("Oracle target username length must be between 1 and 128")
        if not self.host or len(self.host) > 253 or any(char in self.host for char in "@/?#\\"):
            raise ValueError("Oracle target host is invalid")
        try:
            ipaddress.ip_address(self.host)
        except ValueError:
            labels = self.host.rstrip(".").split(".")
            if not all(
                re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                for label in labels
            ):
                raise ValueError("Oracle target host is invalid") from None
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", self.service_name):
            raise ValueError("Oracle service name contains unsupported characters")
        if not self.encrypted_password:
            raise ValueError("Encrypted Oracle target credential is required")


def build_oracle_url(target: TargetConnection, password: str) -> URL:
    """Build a URL from separate components so special characters are escaped safely."""

    if not password:
        raise ValueError("Oracle target credential cannot be empty")
    return URL.create(
        "oracle+oracledb",
        username=target.username,
        password=password,
        host=target.host,
        port=target.port,
        query={"service_name": target.service_name},
    )


def build_connect_args(
    target: TargetConnection,
    password: str,
    *,
    connect_timeout: float = 15.0,
    call_timeout_ms: int = 30_000,
) -> dict[str, object]:
    """Build bounded driver arguments with explicit SYSDBA and read-only intent."""

    if not 0 < connect_timeout <= 30:
        raise ValueError("Oracle connect timeout must be between 0 and 30 seconds")
    if not 0 < call_timeout_ms <= 60_000:
        raise ValueError("Oracle call timeout must be between 0 and 60000 milliseconds")
    if not password:
        raise ValueError("Oracle target credential cannot be empty")
    if (
        target.authentication_mode is AuthenticationMode.SYSDBA
        and target.username.casefold() != "sys"
    ):
        raise ValueError("SYSDBA authentication is supported only for the explicit SYS user")
    if (
        target.username.casefold() == "sys"
        and target.authentication_mode is not AuthenticationMode.SYSDBA
    ):
        raise ValueError("SYS connections require explicit SYSDBA authentication")

    args: dict[str, object] = {
        "password": password,
        "tcp_connect_timeout": connect_timeout,
        "events": False,
        "stmtcachesize": 0,
    }
    if target.authentication_mode is AuthenticationMode.SYSDBA:
        args["mode"] = oracledb.AUTH_MODE_SYSDBA
    return args


def _read_only_url(target: TargetConnection, password: str) -> URL:
    # Oracle read-only mode is set transactionally in the DBAPI connect hook below;
    # python-oracledb does not expose an access_mode connect argument.
    return build_oracle_url(target, password)


@dataclass(slots=True)
class _ManagedTarget:
    fingerprint: tuple[str, int, str, str, str, AuthenticationMode]
    engine: Engine
    semaphore: BoundedSemaphore
    condition: Condition = field(default_factory=Condition)
    active_leases: int = 0
    disposing: bool = False


_MAX_TARGETS: Final = 64
_MAX_PER_TARGET: Final = 1
_MAX_GLOBAL: Final = 16


class TargetConnectionManager:
    """Lazily keep at most one small, read-only pool per monitored target."""

    def __init__(
        self,
        settings: Settings,
        *,
        max_targets: int = _MAX_TARGETS,
        max_global_connections: int = _MAX_GLOBAL,
        max_per_target_connections: int = _MAX_PER_TARGET,
        connect_timeout: float = 30.0,
        call_timeout_ms: int = 60_000,
    ) -> None:
        if not 1 <= max_targets <= _MAX_TARGETS:
            raise ValueError("Target limit must be between 1 and 64")
        if not 1 <= max_global_connections <= _MAX_GLOBAL:
            raise ValueError("Global connection limit must be between 1 and 16")
        if not 1 <= max_per_target_connections <= 4:
            raise ValueError("Per-target connection limit must be between 1 and 4")
        if not 0 < connect_timeout <= 30 or not 0 < call_timeout_ms <= 60_000:
            raise ValueError("Oracle connection timeouts exceed supported safety bounds")
        self._settings = settings
        self._max_targets = max_targets
        self._max_per_target = max_per_target_connections
        self._connect_timeout = connect_timeout
        self._call_timeout_ms = call_timeout_ms
        self._global_slots = BoundedSemaphore(max_global_connections)
        self._targets: dict[str, _ManagedTarget] = {}
        self._lock = Lock()
        self._closed = False
        self._allow_development_sysdba = settings.allow_development_sysdba

    def _fingerprint(
        self,
        target: TargetConnection,
    ) -> tuple[str, int, str, str, str, AuthenticationMode]:
        return (
            target.host,
            target.port,
            target.service_name,
            target.username,
            target.encrypted_password,
            target.authentication_mode,
        )

    def _create_engine(self, target: TargetConnection) -> Engine:
        if target.authentication_mode is AuthenticationMode.SYSDBA:
            if not self._allow_development_sysdba:
                raise ValueError("Development SYSDBA targets are disabled")
            if self._settings.environment != "development":
                raise ValueError("SYSDBA target access is limited to development")
        password = decrypt_secret(
            target.encrypted_password,
            self._settings.target_encryption_key,
        ).get_secret_value()
        engine = create_engine(
            _read_only_url(target, password),
            connect_args=build_connect_args(
                target,
                password,
                connect_timeout=self._connect_timeout,
                call_timeout_ms=self._call_timeout_ms,
            ),
            poolclass=NullPool,
            pool_pre_ping=True,
            hide_parameters=True,
            echo=False,
        )

        @event.listens_for(engine, "connect")
        def set_driver_call_timeout(
            dbapi_connection: oracledb.Connection,
            connection_record: object,
        ) -> None:
            del connection_record
            dbapi_connection.call_timeout = self._call_timeout_ms

        @event.listens_for(engine, "begin")
        def set_read_only_transaction(connection: Connection) -> None:
            dbapi_connection = cast(oracledb.Connection, connection.connection.driver_connection)
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("SET TRANSACTION READ ONLY")
            finally:
                cursor.close()

        return engine

    def _target(self, target: TargetConnection) -> _ManagedTarget:
        replacement: _ManagedTarget | None = None
        with self._lock:
            if self._closed:
                raise RuntimeError("Oracle target connection manager is closed")
            fingerprint = self._fingerprint(target)
            current = self._targets.get(target.target_id)
            if current is not None and current.fingerprint == fingerprint:
                return current
            if current is None and len(self._targets) >= self._max_targets:
                raise RuntimeError("Oracle target connection limit reached")
            engine = self._create_engine(target)
            managed = _ManagedTarget(
                fingerprint=fingerprint,
                engine=engine,
                semaphore=BoundedSemaphore(self._max_per_target),
            )
            if current is not None:
                with current.condition:
                    current.disposing = True
                replacement = current
            self._targets[target.target_id] = managed
        if replacement is not None:
            self._dispose_managed(replacement)
        return managed

    def _lease(self, managed: _ManagedTarget) -> bool:
        with managed.condition:
            if managed.disposing:
                return False
            managed.active_leases += 1
            return True

    def _release_lease(self, managed: _ManagedTarget) -> None:
        with managed.condition:
            managed.active_leases -= 1
            managed.condition.notify_all()

    def _dispose_managed(self, managed: _ManagedTarget) -> None:
        with managed.condition:
            managed.disposing = True
            if not managed.condition.wait_for(
                lambda: managed.active_leases == 0,
                timeout=self._connect_timeout + self._call_timeout_ms / 1000 + 1,
            ):
                log.warning("Oracle target connection shutdown reached its deadline")
        managed.engine.dispose()

    def collect_read_only(
        self,
        target: TargetConnection,
        collector: OracleCollector,
        *,
        group: MetricGroup,
        target_id: str | None = None,
        now: datetime | None = None,
        row_limit: int = 50,
        sql_row_limit: int = 20,
        include_sql_text: bool = False,
    ) -> TargetCollection:
        """Run one typed metric group under manager-enforced read-only and capacity bounds."""

        if not 1 <= row_limit <= 200 or not 1 <= sql_row_limit <= 100:
            raise ValueError("Oracle collection row limits exceed supported safety bounds")
        if target_id not in {None, "", target.target_id}:
            raise ValueError("Oracle collection target identifier does not match connection")
        managed = self._target(target)
        if not self._lease(managed):
            raise RuntimeError("Oracle target configuration changed during collection")
        if not self._global_slots.acquire(timeout=self._connect_timeout):
            self._release_lease(managed)
            raise TimeoutError("Oracle collector connection capacity is unavailable")
        if not managed.semaphore.acquire(timeout=self._connect_timeout):
            self._global_slots.release()
            self._release_lease(managed)
            raise TimeoutError("Oracle target collection capacity is unavailable")
        try:
            with managed.engine.connect() as connection:
                return collector.collect(
                    connection,
                    group,
                    target_id=target.target_id,
                    row_limit=row_limit,
                    sql_row_limit=sql_row_limit,
                    include_sql_text=include_sql_text,
                    now=now,
                )
        finally:
            managed.semaphore.release()
            self._global_slots.release()
            self._release_lease(managed)

    def test_connection(self, target: TargetConnection) -> dict[str, object]:
        """Perform a read-only identity check and return only safe result metadata."""

        managed = self._target(target)
        if not self._lease(managed):
            return {"success": False, "error_category": "configuration_changed", "latency_ms": None}
        if not self._global_slots.acquire(timeout=self._connect_timeout):
            self._release_lease(managed)
            return {"success": False, "error_category": "capacity", "latency_ms": None}
        if not managed.semaphore.acquire(timeout=self._connect_timeout):
            self._global_slots.release()
            self._release_lease(managed)
            return {"success": False, "error_category": "capacity", "latency_ms": None}
        started = monotonic()
        try:
            with managed.engine.connect() as connection:
                row = connection.execute(
                    text(
                        "SELECT SYS_CONTEXT('USERENV', 'DB_NAME'), "
                        "SYS_CONTEXT('USERENV', 'SERVICE_NAME'), "
                        "SYS_CONTEXT('USERENV', 'INSTANCE_NAME') FROM dual"
                    )
                ).one()
            return {
                "success": True,
                "latency_ms": round((monotonic() - started) * 1000, 1),
                "database_name": _safe_identity(row[0]),
                "service_name": _safe_identity(row[1]),
                "instance_name": _safe_identity(row[2]),
                "error_category": None,
            }
        except (SQLAlchemyError, oracledb.Error) as error:
            log.warning(
                "Oracle target connection test failed",
                target_id=target.target_id,
                error_type=type(error).__name__,
            )
            return {
                "success": False,
                "latency_ms": round((monotonic() - started) * 1000, 1),
                "error_category": _error_category(error),
            }
        finally:
            managed.semaphore.release()
            self._global_slots.release()
            self._release_lease(managed)

    def dispose_target(self, target_id: str) -> None:
        """Dispose only after callers have finished; pool is non-persistent/NullPool."""

        with self._lock:
            managed = self._targets.pop(target_id, None)
            if managed is not None:
                with managed.condition:
                    managed.disposing = True
        if managed is not None:
            self._dispose_managed(managed)

    def close(self) -> None:
        """Idempotently dispose every engine during application shutdown."""

        with self._lock:
            if self._closed:
                return
            self._closed = True
            managed_targets = tuple(self._targets.values())
            self._targets.clear()
            for managed in managed_targets:
                with managed.condition:
                    managed.disposing = True
        for managed in managed_targets:
            self._dispose_managed(managed)


def _safe_identity(value: object) -> str | None:
    if value is None:
        return None
    safe = "".join(char for char in str(value) if char.isprintable()).strip()
    return safe[:128] or None


def _error_category(error: Exception) -> str:
    diagnostic = str(error).upper()
    for code, category in (
        ("ORA-01017", "authentication"),
        ("ORA-01031", "insufficient_privileges"),
        ("ORA-12154", "service_resolution"),
        ("ORA-12514", "service_unavailable"),
        ("ORA-12541", "listener_unavailable"),
        ("DPY-6005", "network"),
        ("DPY-4011", "connection_lost"),
    ):
        if code in diagnostic:
            return category
    return "connection_failed"
