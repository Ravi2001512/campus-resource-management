# Test empty pages, booking forms, analytics and activity filters with Streamlit AppTest.
from datetime import date, time
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from core.coordinator import pending, process_all
from database import db
from ui.data import filter_bookings, filter_events, latest_success, metrics, source_counts, utilization


@pytest.fixture
def campus(tmp_path, monkeypatch):
    """Use monkeypatch and tmp_path to provide an empty offline database. Yield no value."""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "ui.db")
    db.initialize_database()
    with patch("services.gemini_service._configuration", return_value=(None, None)):
        yield


def page(index):
    """Run the page at index and return its AppTest object after checking for errors."""
    path = next(Path("pages").glob(f"{index}_*.py")) if index else Path("app.py")
    app = AppTest.from_file(str(path.resolve())).run(timeout=30)
    assert not app.exception
    return app


def requests():
    """Create two competing requests with different priorities. Returns None."""
    with db.connect() as c:
        db.create_resource(c, "North", "Hall", "A", 40, ["Projector"])
        for priority in (1, 3):
            db.create_booking(c, "Sam", "Staff", "Session", "Hall", 20, date.today(),
                              "09:00", "10:00", priority=priority)


@pytest.mark.parametrize("index", range(6))
def test_empty_pages(campus, index):
    """Check that page index opens on an empty campus. Returns None on success."""
    app = page(index)
    assert app.title
    if index == 5:
        assert [m.value for m in app.metric] == ["0", "N/A", "N/A", "0"]


def test_metrics():
    """Check that only decided bookings contribute to rates. Returns None on success."""
    rows = [dict(status=s) for s in ["allocated", "allocated", "pending", "cancelled", "rejected"]]
    stats = metrics(rows)
    assert stats["total"] == 5 and stats["success"] == pytest.approx(200/3)
    assert stats["rejection"] == pytest.approx(100/3)
    assert metrics([])["success"] is None


def test_utilization():
    """Check how booked intervals contribute to room usage. Returns None on success."""
    day = date(2027, 1, 1)
    b = dict(booking_date=day.isoformat(), status="allocated", resource_id=1,
             start_time="07:00", end_time="10:00")
    rows = [b, dict(b, start_time="09:00", end_time="11:00"),
            dict(b, status="pending", end_time="16:00"), dict(b, booking_date="2026-01-01")]
    assert utilization([dict(id=1, name="A")], rows, day, date(2027, 1, 2)) == {"A": 12.5}


def test_queue_scores_and_dashboard(campus):
    """Check the campus queue, visible scores and dashboard after processing. Returns None on
    success."""
    requests()
    app = page(3)
    # The queue uses numbers for scheduling. Booking History shows their names.
    with db.connect() as c:
        assert [row["priority"] for row in pending(c)] == [3, 1]
    assert list(app.dataframe[0].value["priority"]) == ["High", "Low"]
    app.button[1].click().run()
    assert not app.exception and app.get("plotly_chart")
    assert "Total" in app.dataframe[-2].value or any("Total" in t.value for t in app.dataframe)
    app.radio[0].set_value("Rejected").run()
    assert not app.exception and len(app.dataframe[0].value) == 1
    app.button[2].click().run()
    assert not app.exception and app.success
    assert [m.value for m in page(0).metric] == ["1", "1", "0", "2", "2", "0"]
    assert [m.value for m in page(5).metric] == ["2", "100.0%", "0.0%", "0"]


def test_filters_and_sources(campus):
    """Check that campus filters match records and source labels reflect recorded events.
    Returns None on success."""
    requests()
    process_all()
    with db.connect() as c:
        records = db.get_bookings(c)
        db.save_activity(c, 2, "Request Analysis", "Availability", "gemini:test", "mock")
        events = db.get_activity(c)
    assert len(filter_bookings(records, "allocated", "SAM")) == 1
    assert not filter_bookings(records, None, "unknown")
    assert source_counts(events) == {"fallback": 2, "gemini": 1}
    assert latest_success(events) == events[-1]["created_at"]
    assert latest_success(events[:-1]) is None
    assert len(filter_events(events, dict(sender_agent="Request Analysis", receiver_agent="Availability",
                                          booking_id=2, message_type="gemini:test"))) == 1
    app = page(4)
    app.selectbox[3].select("gemini:test").run()
    assert any("1 of" in c.value for c in app.caption)
    assert any("Last recorded Gemini success" in c.value for c in app.caption)


def test_validation_and_reruns(campus):
    """Check that invalid campus form entries fail and reruns do not duplicate a submission.
    Returns None on success."""
    requests()
    app = page(2)
    app.text_area[0].input("Tutorial in a Hall for 20 students").run()
    app.button[0].click().run()
    app.button[1].click().run()
    assert app.error
    app.text_input[0].input("Sam")
    app.time_input[0].set_value(time(12))
    app.time_input[1].set_value(time(11))
    app.button[1].click().run()
    assert app.error
    app.time_input[1].set_value(time(13))
    app.button[1].click().run()
    assert app.success
    # Repeat the page without clicking submit again to check for duplicate rows.
    app.run().run()
    assert len(app.button) == 1
    with db.connect() as c:
        assert len(db.get_bookings(c)) == 3
