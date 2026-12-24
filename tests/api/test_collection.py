from datetime import date, datetime, timedelta, timezone

from attention_tracker.api.admin import main as admin_main
from attention_tracker.storage.db import MIGRATIONS_DIR, Database
from attention_tracker.storage.repository import Repository, to_ts
from tests.api.conftest import payload


def onboard(client, issue, user_id="u1"):
    headers = issue(user_id)
    assert client.post("/v1/consent", headers=headers).status_code == 200
    return headers


def beat(covered_from=None, covered_until=None, **over):
    body = {"usage_access": "granted", "app_version": "1.0", "pending_sessions": 0, "tz_offset_minutes": 0}
    if covered_from:
        body |= {"covered_from": covered_from.isoformat(), "covered_until": covered_until.isoformat()}
    return body | over


def midnight(days_ago):
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return today - timedelta(days=days_ago)


def events_for(make_events, user_id, days_ago, num_days=2):
    d = midnight(days_ago)
    return make_events(user_id, num_days=num_days, start=(d.year, d.month, d.day))


def test_me_reports_consent_state(client, issue):
    headers = issue("u1")
    body = client.get("/v1/me", headers=headers).json()
    assert body["user_id"] == "u1" and body["device_id"] and body["consent_at"] is None


def test_heartbeat_needs_consent_and_is_validated(client, issue):
    headers = issue("u1")
    assert client.post("/v1/heartbeat", json=beat(), headers=headers).status_code == 403
    client.post("/v1/consent", headers=headers)
    assert client.post("/v1/heartbeat", json=beat(), headers=headers).status_code == 200
    half = beat() | {"covered_from": midnight(1).isoformat()}
    assert client.post("/v1/heartbeat", json=half, headers=headers).status_code == 422
    backwards = beat(midnight(1), midnight(2))
    assert client.post("/v1/heartbeat", json=backwards, headers=headers).status_code == 422
    revoked = beat(midnight(2), midnight(1), usage_access="revoked")
    assert client.post("/v1/heartbeat", json=revoked, headers=headers).status_code == 422


def test_covered_interval_is_clamped_not_rejected(client, issue):
    headers = onboard(client, issue)
    r = client.post("/v1/heartbeat", json=beat(midnight(400), midnight(-5)), headers=headers)
    assert r.status_code == 200
    [(start, end)] = client.app.state.repo.coverage_intervals("u1")
    now = datetime.now(timezone.utc)
    assert now - timedelta(days=91) < start and end <= now


def test_scores_report_coverage_and_status(client, issue, make_events):
    headers = onboard(client, issue)
    client.post("/v1/events", json=payload(events_for(make_events, "u1", 3)), headers=headers)
    body = client.get("/v1/users/u1/scores", headers=headers).json()
    assert {d["coverage"] for d in body["daily"]} == {"unknown"}

    client.post("/v1/heartbeat", json=beat(midnight(3), midnight(0)), headers=headers)
    body = client.get("/v1/users/u1/scores", headers=headers).json()
    by_day = {c["day"]: c["coverage"] for c in body["coverage"]}
    for days_ago in (3, 2, 1):
        assert by_day[midnight(days_ago).date().isoformat()] == "covered"
    assert body["collection"]["usage_access"] == "granted"


def test_withdrawal_blocks_collection_and_keeps_data(client, issue, make_events):
    headers = onboard(client, issue)
    client.post("/v1/events", json=payload(events_for(make_events, "u1", 5)), headers=headers)
    assert client.post("/v1/consent/withdraw", headers=headers).status_code == 200

    for path, body in [
        ("/v1/events", payload(events_for(make_events, "u1", 3))),
        ("/v1/heartbeat", beat()),
        ("/v1/labels/sas-sv", {"sas_sv_total": 30}),
    ]:
        r = client.post(path, json=body, headers=headers)
        assert r.status_code == 403 and "withdrawn" in r.json()["detail"]
    assert client.get("/v1/users/u1/export", headers=headers).json()["raw_events"]


def test_events_from_the_withdrawn_period_are_dropped_after_reconsent(client, issue, make_events):
    headers = onboard(client, issue)
    client.post("/v1/consent/withdraw", headers=headers)
    client.post("/v1/consent", headers=headers)
    # Move the withdrawal window to cover a known past span.
    client.app.state.db.conn.execute(
        "UPDATE consent_withdrawals SET withdrawn_at = ?, reconsented_at = ?",
        (to_ts(midnight(4)), to_ts(midnight(2))),
    )
    events = events_for(make_events, "u1", 5, num_days=4)
    inside = sum(midnight(4) <= e.timestamp < midnight(2) for e in events)
    r = client.post("/v1/events", json=payload(events), headers=headers).json()
    assert inside > 0 and r["dropped_withdrawn"] == inside and r["accepted"] == len(events) - inside

    client.post("/v1/heartbeat", json=beat(midnight(5), midnight(1)), headers=headers)
    assert client.app.state.repo.coverage_intervals("u1") == [
        (midnight(5), midnight(4)),
        (midnight(2), midnight(1)),
    ]


def test_delete_removes_heartbeats_and_withdrawals(client, issue):
    headers = onboard(client, issue)
    client.post("/v1/heartbeat", json=beat(), headers=headers)
    client.post("/v1/consent/withdraw", headers=headers)
    assert client.delete("/v1/users/u1", headers=headers).status_code == 204
    conn = client.app.state.db.conn
    for table in ("heartbeats", "consent_withdrawals"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_admin_set_label(tmp_path, capsys):
    db = str(tmp_path / "a.db")
    assert admin_main(["--db", db, "create-device", "u1"]) == 0
    assert admin_main(["--db", db, "set-label", "u1", "34"]) == 1  # no consent yet
    repo = Repository(Database(db))
    repo.set_consent("u1")
    assert admin_main(["--db", db, "set-label", "u1", "34", "--date", date(2026, 4, 1).isoformat()]) == 0
    label = repo.get_sas_sv("u1")
    assert label["sas_sv_total"] == 34 and label["collected_at"].startswith("2026-04-01")


def test_existing_m8_database_upgrades_in_place(tmp_path):
    only_first = tmp_path / "m1"
    only_first.mkdir()
    (only_first / "001_initial.sql").write_text((MIGRATIONS_DIR / "001_initial.sql").read_text())
    path = tmp_path / "old.db"
    old = Database(path, migrations_dir=only_first)
    old.conn.execute("INSERT INTO users(user_id, created_at, consent_at) VALUES ('u1', 'x', 'y')")
    old.close()

    user = Repository(Database(path)).get_user("u1")
    assert user["consent_at"] == "y" and user["consent_withdrawn_at"] is None
