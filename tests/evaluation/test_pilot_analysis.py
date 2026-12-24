from datetime import datetime, timedelta, timezone

import pytest

from attention_tracker.api.auth import issue_device
from attention_tracker.api.scoring_job import ScoringJob
from attention_tracker.evaluation.pilot_analysis import analyse, assess_participant, main
from attention_tracker.schema.taxonomy_loader import TaxonomyLoader
from attention_tracker.storage.db import Database
from attention_tracker.storage.repository import Repository, to_ts
from attention_tracker.synthetic.archetypes import ARCHETYPES
from attention_tracker.synthetic.generator import SyntheticEventGenerator

START = datetime(2026, 3, 2, tzinfo=timezone.utc)
DAYS = 12


@pytest.fixture
def repo(tmp_path):
    return Repository(Database(tmp_path / "p.db"))


def enrol(repo, user_id="u1", *, covered_days=DAYS, label=30, label_day=DAYS):
    device_id, _token = issue_device(repo, user_id)
    repo.set_consent(user_id)
    events = SyntheticEventGenerator().generate(user_id, ARCHETYPES["DOOMSCROLLER"], START, num_days=DAYS)
    repo.insert_events(user_id, events)
    repo.insert_heartbeat(
        user_id,
        device_id,
        usage_access="granted",
        app_version="1",
        pending_sessions=0,
        tz_offset_minutes=0,
        covered_from=START,
        covered_until=START + timedelta(days=covered_days),
    )
    if label is not None:
        repo.upsert_sas_sv_total(user_id, label, to_ts(START + timedelta(days=label_day, hours=12)))
    ScoringJob(repo, TaxonomyLoader(include_extended=True)).score_user(user_id)


def test_mean_of_daily_scores_over_covered_days(repo):
    enrol(repo, covered_days=11)
    p = assess_participant(repo, "u1")
    daily = [d["heuristic_score"] for d in repo.list_daily_scores("u1")][:11]
    assert p.excluded is None and p.valid_days == 11
    assert p.mean_score == pytest.approx(sum(daily) / 11)


def test_days_from_the_label_day_on_are_left_out(repo):
    enrol(repo, label_day=10)
    assert assess_participant(repo, "u1").valid_days == 10


@pytest.mark.parametrize(
    "kwargs,reason",
    [({"covered_days": 9}, "9 valid days"), ({"label": None}, "no SAS-SV")],
)
def test_exclusions(repo, kwargs, reason):
    enrol(repo, **kwargs)
    assert reason in assess_participant(repo, "u1").excluded


def test_withdrawn_participant_is_excluded(repo):
    enrol(repo)
    repo.withdraw_consent("u1")
    participants, report = analyse(repo)
    assert participants[0].excluded == "no active consent" and report.n_users == 0


def test_cli(repo, tmp_path, capsys):
    enrol(repo)
    assert main(["--db", str(tmp_path / "p.db")]) == 0
    out = capsys.readouterr().out
    assert "included" in out and "need at least 20" in out
    assert main(["--db", str(tmp_path / "missing.db")]) == 1
