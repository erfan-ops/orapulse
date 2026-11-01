"""Fixed Oracle metric query normalization tests."""

from decimal import Decimal

from orapulse.oracle.metrics import MetricGroup, normalize_rows


def test_workload_osstat_names_preserve_time_suffix() -> None:
    values = normalize_rows(
        MetricGroup.WORKLOAD,
        [
            {"name": "BUSY_TIME", "value": 120},
            {"name": "IDLE_TIME", "value": 480},
        ],
        max_rows=2,
    )

    assert {value.key: value.raw_value for value in values} == {
        "host.cpu_busy_time_cs": Decimal(120),
        "host.cpu_idle_time_cs": Decimal(480),
    }
