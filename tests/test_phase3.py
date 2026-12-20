# Use a simulated Gemini client to check extraction, fallback and agent cooperation.
import json
from datetime import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from agents import request_agent
from core.coordinator import process_next
from database import db
from services import gemini_service as service

ANSWER = dict(category="Hall", capacity=30, equipment=["Projector"], purpose_type="Exam",
              reasoning="An examination has first priority.")


@pytest.fixture
def api(tmp_path, monkeypatch):
    """Use monkeypatch and tmp_path to isolate settings and storage. Yield the mock API call."""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(service, "ENV", tmp_path / ".env")
    monkeypatch.setenv("GEMINI_API_KEY", "mock-credential")
    monkeypatch.setenv("GEMINI_MODEL", service.MODEL)
    db.initialize_database()
    with db.connect() as c:
        db.create_resource(c, "Main", "Hall", "North", 40, ["Projector"])
    # Replace the network call with a predictable response for each test.
    with patch("google.genai.models.Models.generate_content") as mock:
        mock.return_value = SimpleNamespace(text=json.dumps(ANSWER))
        yield mock


def analyze():
    """Return the analysis and source for a fixed exam request."""
    with db.connect() as c:
        return request_agent.analyze("Exam in a Hall for 30 students with Projector", db.get_resources(c))


def queue(kind="Exam", capacity=30, source="fallback:test"):
    """Submit an event kind, capacity and source to the test database and return its ID."""
    with db.connect() as c:
        return request_agent.submit(c, requester="Sam", role="Staff", purpose="Session",
                                    category="Hall", capacity=capacity, equipment=["Projector"],
                                    day="2027-01-10", start="09:00", end="10:00", purpose_type=kind,
                                    source=source, reasoning="Reviewed")


def test_sdk_and_messages(api):
    """Check the simulated api response and messages for a complete request. Returns None on
    success."""
    result, source = analyze()
    assert result.model_dump() == ANSWER and source == "gemini:gemini-3.5-flash-lite"
    assert api.call_args.kwargs["model"] == "gemini-3.5-flash-lite"
    key = queue(source=source)
    api.return_value.text = json.dumps(dict(status="allocated", resource_id=1,
                                           explanation="Main fits the request."))
    decision = process_next()
    assert decision["source"] == source and decision["explanation"] == "Main fits the request."
    with db.connect() as c:
        logs = db.get_activity(c, key)
        assert [r["message_type"] for r in logs] == [
            source, "check", "candidates", "rules:decision", source]
        assert logs[1]["receiver_agent"] == logs[2]["sender_agent"] == "Availability"
        assert logs[2]["receiver_agent"] == "Resource Allocation"


@pytest.mark.parametrize("bad", [{"capacity": -1}, {"capacity": "30"}, {"equipment": ["Unknown"]},
                                 {"category": "Lab"}, {"priority": 99}, {"reasoning": " "}])
def test_invalid_analysis(api, bad):
    """Use api to check that a bad response triggers local rules. Returns None on success."""
    api.return_value.text = json.dumps(ANSWER | bad)
    result, source = analyze()
    assert source == "fallback:invalid_response" and result.capacity == 30


@pytest.mark.parametrize("error,reason", [(TimeoutError(), "timeout"),
                                          (RuntimeError("mock-credential"), "api_error")])
def test_offline(api, error, reason):
    """Make api raise error and check the recorded fallback reason. Returns None on success."""
    api.side_effect = error
    result, source = analyze()
    assert source == f"fallback:{reason}"
    assert result.equipment == ["Projector"] and result.purpose_type == "Exam"
    key = queue(source=source)
    assert process_next()["source"] == source
    with db.connect() as c:
        logs = [dict(r) for r in db.get_activity(c, key)]
        assert logs[0]["message_type"] == logs[-1]["message_type"] == source
        assert "mock-credential" not in str(logs)


def test_config(api, monkeypatch):
    """Use monkeypatch to vary settings and check whether api gets called. Returns None on
    success."""
    monkeypatch.setenv("GEMINI_MODEL", "other")
    assert analyze()[1] == "fallback:model_missing_or_mismatched"
    monkeypatch.setenv("GEMINI_MODEL", service.MODEL)
    monkeypatch.delenv("GEMINI_API_KEY")
    assert analyze()[1] == "fallback:no_key"
    api.assert_not_called()


def test_priority_and_conflict(api):
    """Use the api fixture to check which conflicting request wins. Returns None on success."""
    first = queue("Other")
    second = queue("Exam")
    third = queue("Exam")
    api.return_value.text = "not JSON"
    decisions = [process_next() for _ in range(3)]
    assert [r["id"] for r in decisions] == [second, third, first]
    assert [r["status"] for r in decisions] == ["allocated", "rejected", "rejected"]
    assert all(r["source"] == "fallback:invalid_response" for r in decisions)
    assert process_next() is None


@pytest.mark.parametrize("field", ["capacity", "active", "category", "equipment"])
def test_mandatory_and_false_explanation(api, field):
    """Change one room field and check that a false api approval cannot override rejection.
    Returns None on success."""
    queue()
    with db.connect() as c:
        db.update_resource(c, 1, "Main", "Lab" if field == "category" else "Hall",
                           "North", 10 if field == "capacity" else 40,
                           [] if field == "equipment" else ["Projector"])
        if field == "active":
            db.deactivate_resource(c, 1)
    api.return_value.text = json.dumps(dict(status="allocated", resource_id=1, explanation="Approved"))
    decision = process_next()
    assert decision["status"] == "rejected" and decision["source"] == "fallback:invalid_response"


def test_booking_screen(api):
    """Use api to check the booking form from analysis through submission. Returns None on
    success."""
    app = AppTest.from_file(str(Path("pages/2_Booking_Request.py").resolve())).run(timeout=30)
    app.text_area[0].input("Exam in a Hall for 30 students with Projector").run()
    app.button[0].click().run()
    assert not app.exception and app.number_input[0].value == 30
    app.text_input[0].input("Sam")
    app.time_input[0].set_value(time(9))
    app.time_input[1].set_value(time(10))
    app.button[1].click().run()
    assert app.success
    with db.connect() as c:
        assert db.get_bookings(c)[0]["priority"] == 3

def test_concurrent_workers(api):
    """Check that competing workers using the api fixture cannot double-book. Returns None on
    success."""
    from concurrent.futures import ThreadPoolExecutor

    queue()
    queue()
    api.side_effect = TimeoutError()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: process_next(), range(2)))
    assert sorted(r["status"] for r in results) == ["allocated", "rejected"]
    assert len({r["id"] for r in results}) == 2
