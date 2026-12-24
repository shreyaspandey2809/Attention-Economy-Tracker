from datetime import date, datetime, timedelta, timezone

from attention_tracker.pipeline.quality.coverage import (
    compute_day_coverage,
    local_day_bounds_utc,
    merge_intervals,
    subtract_intervals,
)

DAY = date(2026, 3, 2)
IST = 330


def at(hour, minute=0, day=2):
    return datetime(2026, 3, day, hour, minute, tzinfo=timezone.utc)


def cover(intervals, offset=0, **kw):
    kw.setdefault("has_heartbeats", True)
    return compute_day_coverage(DAY, intervals, offset, **kw)


def test_merge_joins_overlapping_and_touching_and_drops_empty():
    got = merge_intervals([(at(5), at(6)), (at(1), at(3)), (at(3), at(4)), (at(2), at(3)), (at(8), at(8))])
    assert got == [(at(1), at(4)), (at(5), at(6))]


def test_subtract_splits_and_trims():
    got = subtract_intervals([(at(0), at(10))], [(at(2), at(3)), (at(9), at(12))])
    assert got == [(at(0), at(2)), (at(3), at(9))]


def test_local_day_bounds_use_the_offset():
    start, end = local_day_bounds_utc(DAY, IST)
    assert start == at(18, 30, day=1) and end - start == timedelta(days=1)


def test_no_heartbeats_is_unknown_and_heartbeats_without_data_is_uncovered():
    assert cover([], has_heartbeats=False) == "unknown"
    assert cover([]) == "uncovered"


def test_full_day_is_covered_even_with_no_usage_at_night():
    assert cover([(at(0), at(0, day=3))]) == "covered"


def test_small_shortfall_is_tolerated_and_large_one_is_partial():
    assert cover([(at(0, 15), at(0, day=3))]) == "covered"
    assert cover([(at(0, 16), at(0, day=3))]) == "partial"


def test_split_reads_add_up():
    assert cover([(at(0), at(12)), (at(12), at(0, day=3))]) == "covered"


def test_day_before_collection_began_and_day_missed_later():
    assert cover([(at(0, day=5), at(0, day=6))]) == "not_started"
    assert cover([(at(0, day=1), at(0, day=2)), (at(0, day=4), at(0, day=5))]) == "uncovered"
