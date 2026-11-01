"""Database types that preserve the application contract on Oracle 19c."""

from __future__ import annotations

from sqlalchemy import Integer
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator


class OracleBoolean(TypeDecorator[bool]):
    """Store Python booleans as 0/1 integers, compatible with Oracle before 23c."""

    impl = Integer
    cache_ok = True

    def process_bind_param(self, value: bool | None, dialect: Dialect) -> int | None:
        del dialect
        if value is None:
            return None
        if not isinstance(value, bool):
            raise TypeError("OracleBoolean values must be bool or None")
        return int(value)

    def process_result_value(self, value: int | None, dialect: Dialect) -> bool | None:
        del dialect
        return None if value is None else bool(value)
