"""Date periods passed on the command line as YYYY-MM-DD/YYYY-MM-DD (both ends inclusive)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .errors import PipelineError


@dataclass(frozen=True)
class Period:
    start: date
    end: date  # inclusive

    @property
    def label(self) -> str:
        return f"{self.start.isoformat()}/{self.end.isoformat()}"

    @property
    def end_exclusive(self) -> date:
        """openEO temporal extents are half-open [start, end)."""
        return self.end + timedelta(days=1)

    @property
    def midpoint(self) -> date:
        return self.start + (self.end - self.start) // 2

    def longer_than_months(self, months: int) -> bool:
        """True if the period is longer than `months` calendar months
        (2023-01-01/2023-12-31 is exactly 12 months; so is 2024-02-29/2025-02-28)."""
        return self.end >= anniversary(self.start, months)

    def contains(self, day: date) -> bool:
        return self.start <= day <= self.end

    def months(self) -> set[int]:
        """Calendar months touched by the period."""
        months, cur = set(), self.start.replace(day=1)
        while cur <= self.end:
            months.add(cur.month)
            cur = (cur.replace(day=28) + timedelta(days=4)).replace(day=1)
        return months


def anniversary(day: date, months: int) -> date:
    """The same day `months` later; a day that does not exist there (Feb 29,
    Jan 31 + 1 month) rolls over to the 1st of the following month."""
    month0 = day.month - 1 + months
    year, month = day.year + month0 // 12, month0 % 12 + 1
    try:
        return date(year, month, day.day)
    except ValueError:
        return date(year + month // 12, month % 12 + 1, 1)


def parse_period(text: str, name: str = "period") -> Period:
    parts = text.split("/")
    if len(parts) != 2:
        raise PipelineError(f"--{name} must look like YYYY-MM-DD/YYYY-MM-DD, got {text!r}.")
    try:
        start, end = (date.fromisoformat(p.strip()) for p in parts)
    except ValueError:
        raise PipelineError(f"--{name} has an invalid date: {text!r} (expected YYYY-MM-DD/YYYY-MM-DD).") from None
    if end < start:
        raise PipelineError(f"--{name} ends before it starts: {text!r}.")
    return Period(start, end)


def check_order(before: Period, after: Period) -> None:
    if after.start <= before.end:
        raise PipelineError(
            f"The 'after' period ({after.label}) must start after the 'before' period ends ({before.label})."
        )


def season_warning(before: Period, after: Period) -> str | None:
    """Different months of the year mean different phenology, which looks like loss."""
    mb, ma = before.months(), after.months()
    if mb != ma:
        return (
            f"Periods cover different months of the year (before: {sorted(mb)}, after: {sorted(ma)}); "
            "seasonal vegetation changes can show up as false loss."
        )
    return None
