# Exercise all six Streamlit pages with sample inventory in a temporary database.
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from database import db
from database.seed import seed


@pytest.fixture
def inventory(tmp_path, monkeypatch):
    """Seed rooms in tmp_path, redirect reads with monkeypatch and return the database path."""
    path = tmp_path / "ui.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    seed(path)
    return path


# Run the same page-load check on the dashboard and every numbered page.
@pytest.mark.parametrize("file", [Path("app.py"), *Path("pages").glob("*.py")])
def test_page(inventory, file):
    """Load file against the test inventory and check its title and expected dashboard
    values. Returns None on success."""
    app = AppTest.from_file(str(file.resolve())).run(timeout=30)
    assert not app.exception
    assert app.title
    if file.name == "app.py":
        assert [m.value for m in app.metric] == ["10", "10", "0", "0", "0", "0"]
        assert app.get("plotly_chart")


def test_inventory_actions(inventory):
    """Exercise room controls using the isolated inventory. Returns None on success."""
    app = AppTest.from_file(str(Path("pages/1_Resources.py").resolve())).run(timeout=30)
    app.text_input[1].input("Tutorial Room")
    app.text_input[2].input("West")
    app.selectbox[2].select("Meeting Room")
    app.button[0].click().run()
    assert app.success and app.metric[0].value == "11"
    app.text_input[0].input("tutorial").run()
    assert len(app.dataframe[0].value) == 1
    app.button[1].click().run()
    assert app.metric[2].value == "1"
    app.text_input[3].input("Renamed")
    app.button[2].click().run()
    with db.connect(inventory) as c:
        assert any(r["name"] == "Renamed" for r in db.get_resources(c))


def test_dashboard_counts(inventory):
    """Check dashboard totals after changing the sample inventory. Returns None on success."""
    with db.connect(inventory) as c:
        key = db.get_resources(c)[0]["id"]
        db.deactivate_resource(c, key)
        for status in ("pending", "allocated", "cancelled"):
            booking = db.create_booking(c, "Sam", "Staff", "Talk", "Hall", 1,
                                        "2026-12-18", "09:00", "10:00")
            db.update_booking_status(c, booking, status, key)
    app = AppTest.from_file(str(Path("app.py").resolve())).run(timeout=30)
    assert [m.value for m in app.metric] == ["10", "9", "1", "3", "1", "1"]
