"""Collection status and per-day coverage for one user, read from stored heartbeats."""

from datetime import date, timedelta

from attention_tracker.pipeline.quality.coverage import compute_day_coverage, to_local_day
from attention_tracker.storage.repository import Repository


def day_coverage(
    repo: Repository,
    user_id: str,
    scored_days: list[date],
    start: date | None = None,
    end: date | None = None,
) -> dict[date, str]:
    """Coverage for every local day from the first to the last scored or covered day.

    Days with no sessions are included: a covered day without usage is real non-use.
    The newest heartbeat's UTC offset defines the day boundaries.
    """
    last = repo.last_heartbeat(user_id)
    offset = last["tz_offset_minutes"] if last else 0
    intervals = repo.coverage_intervals(user_id)

    days = set(scored_days)
    for begin, finish in intervals:
        days.add(to_local_day(begin, offset))
        days.add(to_local_day(finish - timedelta(microseconds=1), offset))
    if not days:
        return {}
    first = max(min(days), start) if start else min(days)
    final = min(max(days), end) if end else max(days)

    return {
        day: compute_day_coverage(day, intervals, offset, has_heartbeats=last is not None)
        for day in (first + timedelta(days=i) for i in range((final - first).days + 1))
    }
