"""Offline tests for bounded, persisted diagnostics and storage APIs."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.dialects import oracle

from orapulse.core.time import utc_iso, utc_naive
from orapulse.models.collection import (
    CollectionRun,
    SessionSample,
    TablespaceSample,
    TargetCapability,
    TopSqlSample,
)
from orapulse.repositories.diagnostics import (
    DiagnosticRepository,
    SnapshotNotFoundError,
    _session_ordering,
)
from orapulse.schemas.diagnostics import (
    MAX_DIAGNOSTIC_ROWS,
    DiagnosticSnapshotQuery,
    TablespaceHistoryQuery,
    TopSqlSnapshotQuery,
    encode_top_sql_sort_token,
)
from orapulse.services.diagnostics import (
    read_session_snapshot,
    read_tablespace_history,
    read_tablespace_snapshot,
    read_top_sql_snapshot,
)
from tests.test_metric_history import (
    BASE,
    ApiHarness,
    _add_viewer,
    _harness,
    _login,
    _target,
    _write_headers,
)


def _add_run(sessions: Any, target_id: str, *, finished_at: datetime, group: str) -> str:
    with sessions() as session:
        run = CollectionRun(
            target_id=target_id,
            group_name=group,
            started_at=utc_naive(finished_at - timedelta(seconds=1)),
            finished_at=utc_naive(finished_at),
            duration_ms=1_000,
            status="success",
            error_category=None,
            metrics_count=1,
        )
        session.add(run)
        session.commit()
        session.refresh(run)
        return run.id


def _add_snapshot(sessions: Any, target_id: str, *, run_id: str, sampled_at: datetime) -> None:
    with sessions() as session:
        session.add_all(
            [
                SessionSample(
                    target_id=target_id,
                    run_id=run_id,
                    sid=10,
                    username="APPUSER",
                    status="ACTIVE",
                    program="batch",
                    machine="app-host",
                    sql_id="abc123",
                    event="db file sequential read",
                    wait_class="User I/O",
                    blocking_session=21,
                    seconds_in_wait=9,
                    sampled_at=utc_naive(sampled_at),
                ),
                TablespaceSample(
                    target_id=target_id,
                    run_id=run_id,
                    tablespace_name="USERS",
                    used_bytes=Decimal("25"),
                    capacity_bytes=Decimal("100"),
                    temp_used_bytes=Decimal("7"),
                    sampled_at=utc_naive(sampled_at),
                ),
                TopSqlSample(
                    target_id=target_id,
                    run_id=run_id,
                    sql_id="abc123",
                    elapsed_time_us=Decimal("9000000000000000"),
                    cpu_time_us=Decimal("1234567890123456"),
                    buffer_gets=Decimal("77"),
                    executions=Decimal("4"),
                    sampled_at=utc_naive(sampled_at),
                ),
            ]
        )
        session.commit()


def _insert_tablespace_points(
    sessions: Any,
    target_id: str,
    points: list[tuple[datetime, Decimal]],
) -> list[str]:
    ids: list[str] = []
    with sessions() as session:
        for index, (sampled_at, used_bytes) in enumerate(points):
            run = CollectionRun(
                target_id=target_id,
                group_name="storage",
                started_at=utc_naive(sampled_at - timedelta(seconds=1)),
                finished_at=utc_naive(sampled_at),
                duration_ms=1_000,
                status="success",
                error_category=None,
                metrics_count=1,
            )
            session.add(run)
            session.flush()
            row = TablespaceSample(
                id=f"{index + 1:032x}",
                target_id=target_id,
                run_id=run.id,
                tablespace_name="USERS",
                used_bytes=used_bytes,
                capacity_bytes=Decimal("100"),
                temp_used_bytes=None,
                sampled_at=utc_naive(sampled_at),
            )
            session.add(row)
            ids.append(row.id)
        session.commit()
    return ids


@pytest.fixture
def diagnostics_admin_api(
    monkeypatch: pytest.MonkeyPatch,
    api_test_db: tuple[Any, Any],
    api_settings: Any,
) -> Any:
    harness = _harness(monkeypatch, api_test_db, api_settings)
    with harness.client:
        yield harness


def test_diagnostic_snapshot_queries_require_complete_and_bounded_cursors() -> None:
    initial = DiagnosticSnapshotQuery.model_validate({"limit": MAX_DIAGNOSTIC_ROWS})
    assert initial.offset == 0
    cursor = DiagnosticSnapshotQuery.model_validate(
        {
            "limit": 1,
            "offset": 1,
            "sampled_at": "2026-10-20T12:00:00Z",
            "run_id": "a" * 32,
            "snapshot_count": 2,
        }
    )
    assert cursor.sampled_at == utc_naive(BASE)
    assert cursor.snapshot_count == 2
    for data in (
        {"offset": 1},
        {"offset": 1, "sampled_at": "2026-10-20T12:00:00Z", "run_id": "a" * 32},
        {"sampled_at": "2026-10-20T12:00:00Z"},
        {"run_id": "a" * 32},
        {"run_id": "A" * 32},
        {"offset": 0, "sampled_at": "2026-10-20T12:00:00Z", "run_id": "a" * 32},
        {"limit": MAX_DIAGNOSTIC_ROWS + 1},
        {"offset": 10_001},
        {"sampled_at": "2026-10-20T12:00:00"},
        {"offset": 0, "snapshot_count": 2},
        {
            "offset": 1,
            "sampled_at": "2026-10-20T12:00:00Z",
            "run_id": "a" * 32,
            "snapshot_count": 0,
        },
        {"sampled_at": "1700000000", "run_id": "a" * 32, "snapshot_count": 2, "offset": 1},
        {
            "sampled_at": "0001-01-01T00:00:00+01:00",
            "run_id": "a" * 32,
            "snapshot_count": 2,
            "offset": 1,
        },
    ):
        with pytest.raises(ValidationError):
            DiagnosticSnapshotQuery.model_validate(data)


def test_top_sql_continuation_binds_original_sort_field() -> None:
    sampled_at = utc_naive(datetime(2026, 10, 20, 12, 0))
    token = encode_top_sql_sort_token(
        sort_by="cpu_time_us",
        sampled_at=sampled_at,
        run_id="a" * 32,
        snapshot_count=2,
    )
    first = TopSqlSnapshotQuery.model_validate({"sort_by": "cpu_time_us", "limit": 1})
    assert first.sort_by == "cpu_time_us"
    continuation = TopSqlSnapshotQuery.model_validate(
        {
            "limit": 1,
            "offset": 1,
            "sampled_at": "2026-10-20T12:00:00Z",
            "run_id": "a" * 32,
            "snapshot_count": 2,
            "sort_token": token,
        }
    )
    assert continuation.sort_by == "cpu_time_us"
    explicit_match = TopSqlSnapshotQuery.model_validate(
        {
            "sort_by": "cpu_time_us",
            "limit": 1,
            "offset": 1,
            "sampled_at": "2026-10-20T12:00:00Z",
            "run_id": "a" * 32,
            "snapshot_count": 2,
            "sort_token": token,
        }
    )
    assert explicit_match.sort_by == "cpu_time_us"
    for data in (
        {
            "limit": 1,
            "offset": 1,
            "sampled_at": "2026-10-20T12:00:00Z",
            "run_id": "a" * 32,
            "snapshot_count": 2,
        },
        {
            "sort_by": "elapsed_time_us",
            "limit": 1,
            "offset": 1,
            "sampled_at": "2026-10-20T12:00:00Z",
            "run_id": "a" * 32,
            "snapshot_count": 2,
            "sort_token": token,
        },
        {
            "limit": 1,
            "offset": 1,
            "sampled_at": "2026-10-20T12:00:00Z",
            "run_id": "b" * 32,
            "snapshot_count": 2,
            "sort_token": token,
        },
        {
            "limit": 1,
            "offset": 1,
            "sampled_at": "2026-10-20T12:00:00Z",
            "run_id": "a" * 32,
            "snapshot_count": 2,
            "sort_token": "not-a-token",
        },
        {
            "limit": 1,
            "offset": 1,
            "sampled_at": "2026-10-20T12:00:00Z",
            "run_id": "a" * 32,
            "snapshot_count": 2,
            "sort_token": "sort_by",  # too short for a token payload
        },
        {
            "sort_by": "sql_text",
            "limit": 1,
            "offset": 1,
            "sampled_at": "2026-10-20T12:00:00Z",
            "run_id": "a" * 32,
            "snapshot_count": 2,
            "sort_token": token,
        },
        {
            "sort_by": "cpu_time_us",
            "limit": 1,
            "offset": 0,
            "sort_token": token,
        },
    ):
        with pytest.raises(ValidationError):
            TopSqlSnapshotQuery.model_validate(data)


def test_tablespace_history_schema_bounds_window_timezone_and_cursor() -> None:
    query = TablespaceHistoryQuery.model_validate(
        {
            "tablespace_name": " USERS ",
            "from": "2026-10-20T12:00:00+00:00",
            "to": "2026-10-21T12:00:00+00:00",
            "limit": 4,
        }
    )
    assert query.tablespace_name == "USERS"
    assert query.start == utc_naive(BASE)
    valid_window = {
        "tablespace_name": "USERS",
        "from": "2026-10-20T12:00:00Z",
        "to": "2026-10-21T12:00:00Z",
    }
    for invalid in (
        {**valid_window, "tablespace_name": " "},
        {**valid_window, "from": "2026-10-20T12:00:00"},
        {**valid_window, "from": "1700000000"},
        {**valid_window, "after": "1700000000", "after_id": "a" * 32},
        {**valid_window, "from": "0001-01-01T00:00:00+01:00"},
        {**valid_window, "to": "2026-11-20T12:00:00Z"},
        {**valid_window, "limit": 2_001},
        {**valid_window, "after": "2026-10-20T12:30:00Z"},
        {**valid_window, "after_id": "a" * 32},
        {**valid_window, "after": "2026-10-20T12:30:00Z", "after_id": "A" * 32},
        {**valid_window, "after": "2026-11-21T12:00:00Z", "after_id": "a" * 32},
    ):
        with pytest.raises(ValidationError):
            TablespaceHistoryQuery.model_validate(invalid)


def test_session_snapshot_ordering_uses_oracle_19c_compatible_case_expression() -> None:
    statement = select(SessionSample).order_by(*_session_ordering())
    compiled = str(statement.compile(dialect=oracle.dialect())).upper()
    assert "CASE WHEN" in compiled
    assert "BLOCKING_SESSION IS NOT NULL" in compiled
    assert "DESC" in compiled


def test_snapshot_pagination_is_pinned_to_original_run_and_reports_expiration(
    api_test_db: tuple[Any, Any],
) -> None:
    _, sessions = api_test_db
    with sessions() as session:
        session.add(_target("diagnostics-pages"))
        session.commit()
    first_run = _add_run(sessions, "diagnostics-pages", finished_at=BASE, group="sessions")
    first_time = BASE + timedelta(seconds=1)
    _add_snapshot(sessions, "diagnostics-pages", run_id=first_run, sampled_at=first_time)
    older_run = _add_run(
        sessions,
        "diagnostics-pages",
        finished_at=BASE + timedelta(minutes=1),
        group="sessions",
    )
    with sessions() as session:
        session.add(
            SessionSample(
                target_id="diagnostics-pages",
                run_id=older_run,
                sid=10,
                username="APPUSER",
                status="ACTIVE",
                program="batch",
                machine="app-host",
                sql_id="abc123",
                event="db file sequential read",
                wait_class="User I/O",
                blocking_session=None,
                seconds_in_wait=9,
                sampled_at=utc_naive(BASE + timedelta(minutes=1)),
            )
        )
        session.add(
            SessionSample(
                target_id="diagnostics-pages",
                run_id=older_run,
                sid=11,
                username="BLOCKER",
                status="ACTIVE",
                program="blocking-job",
                machine="app-host",
                sql_id="def456",
                event="db file sequential read",
                wait_class="User I/O",
                blocking_session=21,
                seconds_in_wait=2,
                sampled_at=utc_naive(BASE + timedelta(minutes=1)),
            )
        )
        session.commit()
    with sessions() as session:
        repository = DiagnosticRepository(session)
        latest = repository.latest_sessions("diagnostics-pages", limit=1)
        assert latest.run_id == older_run
        assert latest.has_more is True
        first_page = read_session_snapshot(
            session, "diagnostics-pages", expected_interval_seconds=15, limit=1
        )
        pinned_run = first_page.run_id
        assert pinned_run == older_run
        assert first_page.sampled_at == utc_iso(utc_naive(BASE + timedelta(minutes=1)))
        assert first_page.snapshot_count == 2
        assert first_page.rows[0].sid == 11
        if pinned_run is None or first_page.sampled_at is None:
            pytest.fail("Persisted page must provide a continuation cursor")
        continued = read_session_snapshot(
            session,
            "diagnostics-pages",
            expected_interval_seconds=15,
            limit=1,
            offset=1,
            sampled_at=utc_naive(
                datetime.fromisoformat(first_page.sampled_at.replace("Z", "+00:00"))
            ),
            run_id=pinned_run,
            snapshot_count=first_page.snapshot_count,
        )
        assert continued.run_id == pinned_run
        assert continued.has_more is False
        assert continued.rows[0].sid == 10
        retained_row = session.scalar(
            select(SessionSample).where(
                SessionSample.target_id == "diagnostics-pages",
                SessionSample.run_id == pinned_run,
                SessionSample.sid == 10,
            )
        )
        assert retained_row is not None
        session.delete(retained_row)
        session.commit()
        with pytest.raises(SnapshotNotFoundError, match="changed or expired"):
            repository.latest_sessions(
                "diagnostics-pages",
                limit=1,
                offset=1,
                sampled_at=utc_naive(
                    datetime.fromisoformat(first_page.sampled_at.replace("Z", "+00:00"))
                ),
                run_id=pinned_run,
                snapshot_count=first_page.snapshot_count,
            )
        with pytest.raises(SnapshotNotFoundError):
            repository.latest_sessions(
                "diagnostics-pages",
                limit=1,
                offset=1,
                sampled_at=utc_naive(BASE + timedelta(minutes=2)),
                run_id=pinned_run,
                snapshot_count=first_page.snapshot_count,
            )
        with pytest.raises(ValueError, match="cursor"):
            repository.latest_sessions("diagnostics-pages", limit=1, offset=1)


def test_snapshot_services_preserve_decimal_and_omit_sql_text_fields(
    api_test_db: tuple[Any, Any],
) -> None:
    _, sessions = api_test_db
    with sessions() as session:
        session.add(_target("diagnostics-safe"))
        session.commit()
    run_id = _add_run(sessions, "diagnostics-safe", finished_at=BASE, group="sessions")
    _add_snapshot(sessions, "diagnostics-safe", run_id=run_id, sampled_at=BASE)
    with sessions() as session:
        snapshot = read_session_snapshot(
            session, "diagnostics-safe", expected_interval_seconds=15, limit=10
        )
        encoded = snapshot.model_dump_json()
        assert snapshot.expected_interval_seconds == 15
        assert snapshot.capability_status is None
        assert snapshot.capability_error is None
        assert "sql_text" not in encoded
        assert "bind_values" not in encoded
        assert "abc123" in encoded  # SQL ID is a bounded operational identifier.
        tablespaces = read_tablespace_snapshot(session, "diagnostics-safe", limit=10)
        assert tablespaces.tablespaces[0].used_percent == 25.0
        assert tablespaces.tablespaces[0].temp_used_bytes == "7"
        top_sql = read_top_sql_snapshot(
            session, "diagnostics-safe", sort_by="cpu_time_us", limit=10
        )
        assert top_sql.rows[0].elapsed_time_us == "9000000000000000"
        assert top_sql.rows[0].cpu_time_us == "1234567890123456"
        assert top_sql.rows[0].plan_hash_value is None
        assert top_sql.rows[0].sql_text is None
        assert "not a global ranking" in top_sql.ranking_note
        assert top_sql.capability_status is None
        assert top_sql.capability_error is None
        assert '"sql_text":"' not in top_sql.model_dump_json()


def test_snapshot_services_report_persisted_capability_state(
    api_test_db: tuple[Any, Any],
) -> None:
    _, sessions = api_test_db
    with sessions() as session:
        session.add(_target("diagnostics-capability"))
        session.commit()
        session.add_all(
            [
                TargetCapability(
                    target_id="diagnostics-capability",
                    capability_key="sessions.diagnostics",
                    status="insufficient_privileges",
                    error_category="insufficient_privileges",
                    checked_at=utc_naive(BASE),
                ),
                TargetCapability(
                    target_id="diagnostics-capability",
                    capability_key="top_sql.top_sql",
                    status="view_unavailable",
                    error_category="view_unavailable",
                    checked_at=utc_naive(BASE),
                ),
            ]
        )
        session.commit()
    with sessions() as session:
        session_snapshot = read_session_snapshot(
            session, "diagnostics-capability", expected_interval_seconds=15, limit=10
        )
        assert session_snapshot.capability_status == "insufficient_privileges"
        assert session_snapshot.capability_error == "insufficient_privileges"
        top_sql = read_top_sql_snapshot(
            session, "diagnostics-capability", sort_by="elapsed_time_us", limit=10
        )
        assert top_sql.capability_status == "view_unavailable"
        assert top_sql.capability_error == "view_unavailable"


def test_session_snapshot_reports_blocker_relationships_and_chain_root(
    api_test_db: tuple[Any, Any],
) -> None:
    _, sessions = api_test_db
    with sessions() as session:
        session.add(_target("diagnostics-blockers"))
        session.commit()
    run_id = _add_run(sessions, "diagnostics-blockers", finished_at=BASE, group="sessions")
    with sessions() as session:
        session.add_all(
            [
                SessionSample(
                    target_id="diagnostics-blockers",
                    run_id=run_id,
                    sid=10,
                    username="WAITER",
                    status="ACTIVE",
                    sql_id="wait1",
                    blocking_session=21,
                    seconds_in_wait=30,
                    sampled_at=utc_naive(BASE),
                ),
                SessionSample(
                    target_id="diagnostics-blockers",
                    run_id=run_id,
                    sid=21,
                    username="MIDDLE",
                    status="ACTIVE",
                    blocking_session=30,
                    seconds_in_wait=15,
                    sampled_at=utc_naive(BASE),
                ),
                SessionSample(
                    target_id="diagnostics-blockers",
                    run_id=run_id,
                    sid=30,
                    username="ROOT",
                    status="INACTIVE",
                    program="sqlplus",
                    sampled_at=utc_naive(BASE),
                ),
            ]
        )
        session.commit()

    with sessions() as session:
        snapshot = read_session_snapshot(
            session, "diagnostics-blockers", expected_interval_seconds=15, limit=2
        )

    pairs = {pair.waiter_sid: pair for pair in snapshot.blocking_pairs}
    assert set(pairs) == {10, 21}
    assert pairs[10].blocker_sid == 21
    assert pairs[10].blocker_username == "MIDDLE"
    assert pairs[10].blocker_in_sample is True
    assert pairs[10].root_blocker_sid == 30
    assert pairs[21].blocker_username == "ROOT"
    assert pairs[21].root_blocker_sid == 30
    # The blocker map covers the whole bounded snapshot, not just the returned page.
    assert [row.sid for row in snapshot.rows] == [10, 21]


def test_tablespace_history_keyset_paging_handles_tied_timestamps(
    api_test_db: tuple[Any, Any],
) -> None:
    _, sessions = api_test_db
    with sessions() as session:
        session.add(_target("diagnostics-history"))
        session.commit()
    tied_at = BASE + timedelta(minutes=2)
    ids = _insert_tablespace_points(
        sessions,
        "diagnostics-history",
        [
            (BASE + timedelta(minutes=1), Decimal("10")),
            (tied_at, Decimal("20")),
            (tied_at, Decimal("30")),
            (BASE + timedelta(minutes=3), Decimal("40")),
        ],
    )
    query = TablespaceHistoryQuery.model_validate(
        {
            "tablespace_name": "USERS",
            "from": utc_iso(BASE),
            "to": utc_iso(BASE + timedelta(minutes=4)),
            "limit": 2,
        }
    )
    with sessions() as session:
        first = read_tablespace_history(session, "diagnostics-history", query)
        assert first.has_more is True
        assert first.row_count == 4
        assert first.points[0].used_bytes == "10"
        assert first.points[1].used_bytes == "20"
        assert first.next_after is not None and first.next_after_id is not None
        assert first.next_after_id == ids[1]
        second_query = TablespaceHistoryQuery.model_validate(
            {
                "tablespace_name": "USERS",
                "from": utc_iso(BASE),
                "to": utc_iso(BASE + timedelta(minutes=4)),
                "limit": 2,
                "after": first.next_after,
                "after_id": first.next_after_id,
            }
        )
        second = read_tablespace_history(session, "diagnostics-history", second_query)
        assert second.has_more is False
        assert [item.used_bytes for item in second.points] == ["30", "40"]
        assert second.next_after is None


def test_diagnostics_api_auth_roles_bounds_and_no_sensitive_columns(
    diagnostics_admin_api: ApiHarness,
) -> None:
    harness = diagnostics_admin_api
    unauthenticated = harness.client.get("/api/v1/databases/diagnostics-api/sessions")
    assert unauthenticated.status_code == 401
    csrf = _login(harness)
    _add_viewer(harness)
    viewer = TestClient(harness.app)
    _login(
        ApiHarness(harness.app, viewer, harness.engine, harness.sessions, harness.settings),
        username="viewer",
        password="a-placeholder-password-for-viewer-test",
    )
    with harness.sessions() as session:
        session.add(_target("diagnostics-api"))
        session.commit()
    run_id = _add_run(harness.sessions, "diagnostics-api", finished_at=BASE, group="sessions")
    _add_snapshot(harness.sessions, "diagnostics-api", run_id=run_id, sampled_at=BASE)
    with harness.sessions() as session:
        session.add(
            TopSqlSample(
                target_id="diagnostics-api",
                run_id=run_id,
                sql_id="second-sql",
                elapsed_time_us=Decimal("100"),
                cpu_time_us=Decimal("50"),
                buffer_gets=Decimal("8"),
                executions=Decimal("2"),
                sampled_at=utc_naive(BASE),
            )
        )
        session.commit()

    for endpoint in ("sessions", "tablespaces", "top-sql"):
        assert viewer.get(f"/api/v1/databases/diagnostics-api/{endpoint}").status_code == 403
        response = harness.client.get(f"/api/v1/databases/diagnostics-api/{endpoint}")
        assert response.status_code == 200
        api_payload = response.json()
        if endpoint == "top-sql":
            # Text is opt-in; the default response carries only a null placeholder.
            assert all(row["sql_text"] is None for row in api_payload["rows"])
        else:
            assert "sql_text" not in response.text
        assert "bind_values" not in response.text
        assert "test-only-ciphertext" not in response.text

    sessions_page = harness.client.get("/api/v1/databases/diagnostics-api/sessions")
    assert sessions_page.json()["expected_interval_seconds"] == 15
    top = harness.client.get(
        "/api/v1/databases/diagnostics-api/top-sql?sort_by=cpu_time_us&limit=1"
    )
    assert top.status_code == 200
    assert top.json()["sort_by"] == "cpu_time_us"
    assert top.json()["has_more"] is True
    sort_token = top.json()["next_sort_token"]
    assert isinstance(sort_token, str) and sort_token
    top_continuation = harness.client.get(
        "/api/v1/databases/diagnostics-api/top-sql",
        params={
            "sampled_at": top.json()["sampled_at"],
            "run_id": top.json()["run_id"],
            "snapshot_count": top.json()["snapshot_count"],
            "offset": 1,
            "sort_token": sort_token,
        },
    )
    assert top_continuation.status_code == 200
    assert top_continuation.json()["sort_by"] == "cpu_time_us"
    assert top_continuation.json()["has_more"] is False
    assert top_continuation.json()["next_sort_token"] is None
    top_missing_sort = harness.client.get(
        "/api/v1/databases/diagnostics-api/top-sql",
        params={
            "sampled_at": top.json()["sampled_at"],
            "run_id": top.json()["run_id"],
            "snapshot_count": top.json()["snapshot_count"],
            "offset": 1,
        },
    )
    assert top_missing_sort.status_code == 422
    top_changed_sort = harness.client.get(
        "/api/v1/databases/diagnostics-api/top-sql",
        params={
            "sort_by": "elapsed_time_us",
            "sampled_at": top.json()["sampled_at"],
            "run_id": top.json()["run_id"],
            "snapshot_count": top.json()["snapshot_count"],
            "offset": 1,
            "sort_token": sort_token,
        },
    )
    assert top_changed_sort.status_code == 422
    top_swapped_cursor = harness.client.get(
        "/api/v1/databases/diagnostics-api/top-sql",
        params={
            "sampled_at": top.json()["sampled_at"],
            "run_id": "c" * 32,
            "snapshot_count": top.json()["snapshot_count"],
            "offset": 1,
            "sort_token": sort_token,
        },
    )
    assert top_swapped_cursor.status_code == 422
    assert (
        harness.client.get("/api/v1/databases/diagnostics-api/top-sql?sort_by=sql_text").status_code
        == 422
    )
    assert harness.client.get("/api/v1/databases/missing-diagnostics/sessions").status_code == 404
    assert (
        harness.client.get("/api/v1/databases/diagnostics-api/sessions?offset=1").status_code == 422
    )
    assert (
        harness.client.get(
            f"/api/v1/databases/diagnostics-api/sessions?offset=1&sampled_at={utc_iso(BASE)}"
        ).status_code
        == 422
    )
    assert (
        harness.client.get("/api/v1/databases/diagnostics-api/sessions?limit=201").status_code
        == 422
    )

    history = harness.client.get(
        "/api/v1/databases/diagnostics-api/tablespaces/history",
        params={
            "tablespace_name": "USERS",
            "from": utc_iso(BASE - timedelta(minutes=1)),
            "to": utc_iso(BASE + timedelta(minutes=1)),
        },
    )
    assert history.status_code == 200
    assert history.json()["row_count"] == 1
    assert history.json()["points"][0]["used_percent"] == 25.0
    invalid_window = harness.client.get(
        "/api/v1/databases/diagnostics-api/tablespaces/history",
        params={
            "tablespace_name": "USERS",
            "from": "2026-10-20T12:00:00",
            "to": "2026-10-20T13:00:00Z",
        },
    )
    assert invalid_window.status_code == 422
    assert (
        harness.client.delete(
            "/api/v1/databases/diagnostics-api/sessions",
            headers=_write_headers(csrf),
        ).status_code
        == 405
    )


def test_top_sql_unknown_retained_run_returns_not_found(api_test_db: tuple[Any, Any]) -> None:
    _, sessions = api_test_db
    with sessions() as session:
        session.add(_target("diagnostics-expired"))
        session.commit()
    run_id = uuid4().hex
    with sessions() as session:
        with pytest.raises(SnapshotNotFoundError):
            DiagnosticRepository(session).latest_top_sql(
                "diagnostics-expired",
                sort_by="elapsed_time_us",
                limit=1,
                offset=1,
                sampled_at=utc_naive(BASE),
                run_id=run_id,
                snapshot_count=2,
            )
        assert (
            session.scalar(
                select(CollectionRun.id).where(CollectionRun.target_id == "diagnostics-expired")
            )
            is None
        )
