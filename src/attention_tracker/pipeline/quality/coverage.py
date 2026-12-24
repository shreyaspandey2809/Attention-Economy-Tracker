"""Per-day collection coverage from the intervals a collector reports having read.

`completeness.py` cannot tell "did not use the phone" from "collector not running".
This module can: a day that was read in full and has no sessions is genuine non-use.

Intervals are (start, end) pairs of timezone-aware datetimes. Days are local
calendar days for one UTC offset. Pure functions, no I/O.
"""

from datetime import date, datetime, time, timedelta, timezone

Interval = tuple[datetime, datetime]

COVERED = "covered"
PARTIAL = "partial"
UNCOVERED = "uncovered"
NOT_STARTED = "not_started"
UNKNOWN = "unknown"

# A day missing no more than this still counts as covered.
DEFAULT_TOLERANCE = timedelta(minutes=15)


def merge_intervals(intervals: list[Interval]) -> list[Interval]:
    """Sorted, non-overlapping union. Touching intervals join; empty ones are dropped."""
    merged: list[Interval] = []
    for start, end in sorted(i for i in intervals if i[1] > i[0]):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def subtract_intervals(intervals: list[Interval], holes: list[Interval]) -> list[Interval]:
    """`intervals` minus `holes`, merged."""
    out = merge_intervals(intervals)
    for hole_start, hole_end in merge_intervals(holes):
        remaining: list[Interval] = []
        for start, end in out:
            if hole_end <= start or hole_start >= end:
                remaining.append((start, end))
                continue
            if start < hole_start:
                remaining.append((start, hole_start))
            if hole_end < end:
                remaining.append((hole_end, end))
        out = remaining
    return out


def local_day_bounds_utc(day: date, tz_offset_minutes: int) -> Interval:
    start = datetime.combine(day, time.min, tzinfo=timezone.utc) - timedelta(minutes=tz_offset_minutes)
    return start, start + timedelta(days=1)


def to_local_day(moment: datetime, tz_offset_minutes: int) -> date:
    return (moment.astimezone(timezone.utc) + timedelta(minutes=tz_offset_minutes)).date()


def compute_day_coverage(
    day: date,
    intervals: list[Interval],
    tz_offset_minutes: int,
    *,
    has_heartbeats: bool,
    tolerance: timedelta = DEFAULT_TOLERANCE,
) -> str:
    """One of covered / partial / uncovered / not_started / unknown.

    unknown: no heartbeat at all (e.g. synthetic data). uncovered: heartbeats exist
    but none of this day was read. not_started: the day ends before collection began.
    """
    if not has_heartbeats:
        return UNKNOWN
    merged = merge_intervals(intervals)
    if not merged:
        return UNCOVERED
    day_start, day_end = local_day_bounds_utc(day, tz_offset_minutes)
    if day_end <= merged[0][0]:
        return NOT_STARTED
    read = sum(
        (max(timedelta(0), min(end, day_end) - max(start, day_start)) for start, end in merged),
        timedelta(0),
    )
    if read <= timedelta(0):
        return UNCOVERED
    return COVERED if (day_end - day_start) - read <= tolerance else PARTIAL
