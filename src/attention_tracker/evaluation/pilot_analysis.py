"""Pilot analysis: database -> one score per participant -> correlation with SAS-SV.

    python -m attention_tracker.evaluation.pilot_analysis --db attention.db

Aggregation rule (docs/validation_protocol.md, fixed before data collection):
a participant's score is the plain mean of their daily heuristic scores (each
day already time-weighted across apps) over valid days. A valid day was read in
full by the collector, has usage, and falls before the day the SAS-SV was filled
in. Participants need MIN_VALID_DAYS valid days and active consent.
"""

import argparse
import os
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from attention_tracker.api.app import DB_ENV_VAR, DEFAULT_DB_PATH
from attention_tracker.api.collection import day_coverage
from attention_tracker.api.scoring_job import ModelCache, ScoringJob
from attention_tracker.evaluation.validation import ValidityReport, score_vs_label_validity
from attention_tracker.pipeline.quality.coverage import COVERED, to_local_day
from attention_tracker.schema.taxonomy_loader import TaxonomyLoader
from attention_tracker.storage.db import Database
from attention_tracker.storage.repository import Repository, from_ts

MIN_VALID_DAYS = 10


@dataclass(frozen=True)
class Participant:
    user_id: str
    valid_days: int
    mean_score: float | None
    sas_sv_total: int | None
    excluded: str | None  # reason, or None when included


def assess_participant(repo: Repository, user_id: str, min_days: int = MIN_VALID_DAYS) -> Participant:
    user = repo.get_user(user_id)
    label = repo.get_sas_sv(user_id)
    total = label["sas_sv_total"] if label else None

    last = repo.last_heartbeat(user_id)
    offset = last["tz_offset_minutes"] if last else 0
    daily = {date.fromisoformat(d["day"]): d["heuristic_score"] for d in repo.list_daily_scores(user_id)}
    coverage = day_coverage(repo, user_id, list(daily))
    label_day = to_local_day(from_ts(label["collected_at"]), offset) if label else None
    scores = [
        score
        for day, score in sorted(daily.items())
        if coverage.get(day) == COVERED and (label_day is None or day < label_day)
    ]

    if user is None or user["consent_at"] is None or user["consent_withdrawn_at"] is not None:
        excluded = "no active consent"
    elif total is None:
        excluded = "no SAS-SV total"
    elif len(scores) < min_days:
        excluded = f"{len(scores)} valid days, need {min_days}"
    else:
        excluded = None
    mean = sum(scores) / len(scores) if scores else None
    return Participant(user_id, len(scores), mean, total, excluded)


def analyse(repo: Repository, min_days: int = MIN_VALID_DAYS) -> tuple[list[Participant], ValidityReport]:
    participants = [assess_participant(repo, uid, min_days) for uid in repo.list_user_ids()]
    included = [p for p in participants if p.excluded is None]
    report = score_vs_label_validity(
        {p.user_id: p.mean_score for p in included},  # type: ignore[misc]
        {p.user_id: p.sas_sv_total for p in included},  # type: ignore[misc]
    )
    return participants, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="attention_tracker.evaluation.pilot_analysis")
    parser.add_argument("--db", default=None, help="SQLite path")
    args = parser.parse_args(argv)
    path = args.db or os.environ.get(DB_ENV_VAR, DEFAULT_DB_PATH)
    if not Path(path).exists():
        print(f"no database at {path}", file=sys.stderr)
        return 1

    repo = Repository(Database(path))
    ScoringJob(repo, TaxonomyLoader(include_extended=True), ModelCache()).score_stale_users()
    participants, report = analyse(repo)

    print("user_id\tvalid_days\tmean_score\tsas_sv\tstatus")
    for p in participants:
        mean = "-" if p.mean_score is None else f"{p.mean_score:.2f}"
        print(f"{p.user_id}\t{p.valid_days}\t{mean}\t{p.sas_sv_total or '-'}\t{p.excluded or 'included'}")
    print(f"\n{report.interpretation}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
