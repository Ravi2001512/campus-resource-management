# Check scheduling rules and what happens when workers compete or a write fails.
from concurrent.futures import ThreadPoolExecutor
from datetime import time
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from agents import allocation_agent
from core import coordinator as co
from core.decision_engine import Policy, score
from database import db

DAY = "2027-04-04"


@pytest.fixture
def campus(tmp_path, monkeypatch):
    """Use monkeypatch and tmp_path to provide one offline hall. Yield no value."""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "campus.db")
    db.initialize_database()
    with db.connect() as c:
        db.create_resource(c, "Main", "Hall", "East", 40, ["Screen"])
    with patch("services.gemini_service._configuration", return_value=(None, None)):
        yield


def book(priority=1, start="10:00", end="11:00", capacity=30):
    """Queue a request with priority, start, end and capacity. Return its ID."""
    with db.connect() as c:
        return db.create_booking(c, "Test", "Staff", "Meeting", "Hall", capacity, DAY,
                                 start, end, ["Screen"], priority)


def test_scores():
    """Compare default and equal weights against known scores. Returns None on success."""
    value = score(dict(capacity=40, equipment=["Screen", "PC"]),
                  dict(required_capacity=20, required_equipment=["Screen"]), 21600)
    assert value == dict(capacity_fit=50, equipment_fit=90.91, time_fit=50, score=62.2727)
    assert score(dict(capacity=40, equipment=[]), dict(required_capacity=40,
                 required_equipment=[]), 0, Policy(weights=(1, 1, 1)))["score"] == 100


@pytest.mark.parametrize("kwargs", [dict(opens=time(20)), dict(interval_minutes=0),
                                    dict(weights=(-1, 1, 1)), dict(weights=(0, 0, 0))])
def test_policy(kwargs):
    """Check that invalid settings in kwargs raise ValueError. Returns None on success."""
    with pytest.raises(ValueError):
        Policy(**kwargs)


def test_ties_and_other_resources(campus):
    """Use campus to check room size and ID tie breaks and the order of alternatives. Returns
    None on success."""
    with db.connect() as c:
        db.create_resource(c, "Z", "Hall", "West", 35, ["Screen"])
        db.create_resource(c, "A", "Hall", "West", 35, ["Screen"])
    book()
    decision = co.process_next(policy=Policy(weights=(0, 1, 0)))
    assert decision["resource_id"] == 2
    assert [r["id"] for r in decision["alternatives"][:2]] == [3, 1]


def test_batch_and_confirm(campus):
    """Check priority, FIFO and revalidation of a competing offer on campus. Returns None on
    success."""
    ids = [book(p) for p in (1, 3, 3)]
    results = co.process_all()
    assert [r["id"] for r in results] == [ids[1], ids[2], ids[0]]
    winner, second, third = results
    assert winner["status"] == "allocated"
    option = second["alternatives"][0]
    assert option["start"] == "09:00:00" and option["end"] == "10:00:00"
    assert len(second["alternatives"]) == 3
    co.confirm_alternative(second["id"], option)
    with pytest.raises(ValueError):
        co.confirm_alternative(third["id"], option)
    with db.connect() as c:
        assert co.decision_for(c, second["id"])["confirmed"]
        assert co.decision_for(c, second["id"])["requirements"]["start_time"] == "10:00:00"
        assert len(db.get_activity(c, second["id"])) == 5
        assert db.has_overlap(c, 1, DAY, "10:30", "11:00")


def test_hours_and_interval(campus):
    """Check suggested times under custom hours and intervals on campus. Returns None on
    success."""
    book(start="06:00", end="07:15")
    result = co.process_next(policy=Policy(time(9), time(11), 15))
    assert result["status"] == "rejected"
    assert [r["end"] for r in result["alternatives"]] == ["10:15:00", "10:30:00", "10:45:00"]


def test_invalid_alternatives(campus):
    """Check that unsuitable rooms on campus never become alternatives. Returns None on
    success."""
    book(capacity=50)
    with db.connect() as c:
        db.create_resource(c, "Bare", "Hall", "West", 60)
        db.create_resource(c, "Off", "Hall", "West", 60, ["Screen"])
        db.deactivate_resource(c, 3)
    result = co.process_next()
    assert not result["alternatives"] and len(result["excluded"]) == 3


def test_rollback(campus):
    """Check that a failed decision write restores the campus queue and log. Returns None on
    success."""
    key = book()
    original = db.save_activity

    def fail(*args):
        """Raise on a decision message or forward args and return the saved activity ID."""
        if args[4] == "rules:decision":
            raise RuntimeError("simulated failure")
        return original(*args)

    # Fail just before commit to check that the booking and messages roll back together.
    with patch.object(db, "save_activity", fail), pytest.raises(RuntimeError):
        co.process_next()
    with db.connect() as c:
        assert co.pending(c)[0]["id"] == key and not db.get_activity(c)


def test_lock_released_before_explanation(campus):
    """Check that campus accepts another writer during explanation. Returns None on success."""
    book()

    def explain(decision):
        """Use a second writer to check the decision was committed. Return mock text and
        source."""
        with db.connect() as c:
            c.execute("PRAGMA busy_timeout=0")
            c.execute("BEGIN IMMEDIATE")
            assert not co.pending(c)
        return "OK", "fallback:test"

    with patch.object(allocation_agent, "explain", explain):
        co.process_next()


def test_concurrent_confirm(campus):
    """Check that two confirmations on campus cannot reserve one slot twice. Returns None on
    success."""
    for _ in range(3):
        book()
    _, a, b = co.process_all()

    def confirm(r):
        """Try the first offer in result r and return whether it was accepted."""
        try:
            co.confirm_alternative(r["id"], r["alternatives"][0])
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(confirm, [a, b])) == 1


def test_history(campus):
    """Check campus history controls, confirmation and the activity display. Returns None on
    success."""
    book()
    book()
    app = AppTest.from_file(str(Path("pages/3_Booking_History.py").resolve())).run(timeout=30)
    app.button[1].click().run()
    assert not app.exception and app.success
    app.selectbox[0].select(2).run()
    assert not app.exception
    app.button[2].click().run()
    assert app.success and not app.exception
    activity = AppTest.from_file(str(Path("pages/4_Agent_Activity.py").resolve())).run(timeout=30)
    assert not activity.exception and activity.json
