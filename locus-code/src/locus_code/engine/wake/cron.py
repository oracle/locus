# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Cron expressions: five fields, read and matched against a time."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from locus_code.engine.wake.base import ScheduleError

if TYPE_CHECKING:
    pass


def _field(text: str, low: int, high: int, name: str) -> frozenset[int]:
    """The values one cron field stands for."""
    values: set[int] = set()
    for part in text.split(","):
        base, slash, step_text = part.partition("/")
        try:
            step = int(step_text) if slash else 1
            if base == "*":
                first, last = low, high
            elif "-" in base:
                first_text, _, last_text = base.partition("-")
                first, last = int(first_text), int(last_text)
            else:
                first = int(base)
                last = high if slash else first
        except ValueError:
            raise ScheduleError(f"the {name} field {text!r} is not a cron field") from None
        if step < 1 or first > last or first < low or last > high:
            raise ScheduleError(f"the {name} field {text!r} is outside {low}-{high}")
        values.update(range(first, last + 1, step))
    return frozenset(values)


@dataclass(frozen=True)
class Cron:
    """A five-field cron expression, in local time."""

    text: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    #: Whether the day-of-month and the day-of-week field name particular days.
    #: When both do, a day that matches either one counts, as in cron.
    by_day: bool
    by_weekday: bool

    @classmethod
    def parse(cls, text: str) -> Cron:
        fields = text.split()
        if len(fields) != 5:
            raise ScheduleError(
                "a cron expression has five fields: minute hour day-of-month month day-of-week"
            )
        minute, hour, day, month, weekday = fields
        return cls(
            text=" ".join(fields),
            minutes=_field(minute, 0, 59, "minute"),
            hours=_field(hour, 0, 23, "hour"),
            days=_field(day, 1, 31, "day-of-month"),
            months=_field(month, 1, 12, "month"),
            # 7 is Sunday too.
            weekdays=frozenset(value % 7 for value in _field(weekday, 0, 7, "day-of-week")),
            by_day=not day.startswith("*"),
            by_weekday=not weekday.startswith("*"),
        )

    def _on_day(self, moment: datetime) -> bool:
        day = moment.day in self.days
        weekday = (moment.weekday() + 1) % 7 in self.weekdays  # cron counts from Sunday
        if self.by_day and self.by_weekday:
            return day or weekday
        return day and weekday

    def next_after(self, after: float) -> float | None:
        """The first matching minute later than ``after``, or ``None`` when there is none."""
        moment = datetime.fromtimestamp(after).replace(second=0, microsecond=0)
        moment += timedelta(minutes=1)
        limit = moment + timedelta(days=4 * 366)  # far enough for a 29 February
        while moment < limit:
            if moment.month not in self.months:
                year, month = divmod(moment.month, 12)
                moment = moment.replace(
                    year=moment.year + year, month=month + 1, day=1, hour=0, minute=0
                )
            elif not self._on_day(moment):
                moment = (moment + timedelta(days=1)).replace(hour=0, minute=0)
            elif moment.hour not in self.hours:
                moment = (moment + timedelta(hours=1)).replace(minute=0)
            elif moment.minute not in self.minutes:
                moment += timedelta(minutes=1)
            else:
                return moment.timestamp()
        return None
