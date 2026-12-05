"""Provider port and strictly synthetic adapter; no IO or credentials."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class OfficialDay:
    day: date
    scope: str
    revision: int
    start: int
    end: int
    kwh: Decimal | None
    complete: bool
    withdrawn: bool = False


class DailyProvider(Protocol):
    def read(self, scope: str, start: date, end: date, as_of: int,
             after: int, limit: int) -> tuple[int, tuple[OfficialDay, ...]]:
        """One ordered page with its cursor; start inclusive, end exclusive."""


class SimulatedEnedis:
    def __init__(self, deliveries: list[tuple[int, OfficialDay]]):
        self._deliveries = sorted(deliveries, key=lambda delivery: delivery[0])

    def read(self, scope: str, start: date, end: date, as_of: int,
             after: int = 0, limit: int = 100) -> tuple[int, tuple[OfficialDay, ...]]:
        if not 0 <= after <= len(self._deliveries) or not 1 <= limit <= 1000 or start >= end:
            raise ValueError("Invalid page")
        rows = []
        cursor = after
        # Bound examined deliveries as well as payload size.
        for at, row in self._deliveries[after:after + limit]:
            if at > as_of:
                break
            cursor += 1
            if start <= row.day < end and row.scope == scope:
                rows.append(row)
        return cursor, tuple(rows)
