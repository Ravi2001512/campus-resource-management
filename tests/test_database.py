# Use temporary SQLite files to check migration, constraints and booking safety.
import sqlite3
from collections import Counter

import pytest

from database import db
from database.seed import seed

DAY = "2026-12-18"


@pytest.fixture
def path(tmp_path):
    """Create a database under tmp_path and return its path."""
    path = tmp_path / "test.db"
    db.initialize_database(path)
    return path


@pytest.fixture
def conn(path):
    """Yield an open connection to the test database at path."""
    with db.connect(path) as c:
        yield c


def legacy(path, status):
    """Build an old database at path with the given booking status. Returns None."""
    with db.connect(path) as c:
        # Recreate the earlier table layout so migration can be tested without real records.
        c.executescript("""
            CREATE TABLE resources(id INTEGER PRIMARY KEY,name TEXT,category TEXT,location TEXT);
            CREATE TABLE bookings(id INTEGER PRIMARY KEY,resource_id INTEGER REFERENCES resources(id),
                requester TEXT,starts_at TEXT,ends_at TEXT,status TEXT);
            CREATE TABLE agent_activity(id INTEGER PRIMARY KEY,agent TEXT,message TEXT,created_at TEXT);
            INSERT INTO resources VALUES(8,'Room A','Hall','West');
            INSERT INTO agent_activity VALUES(7,'Sender','test','2026-01-01');
        """)
        c.execute("INSERT INTO bookings VALUES(3,8,'Sam','2026-12-18 09:00','2026-12-18 10:00',?)",
                  (status,))


def test_migration(tmp_path):
    """Check that upgrading old records under tmp_path preserves their links. Returns None on
    success."""
    path = tmp_path / "legacy.db"
    legacy(path, "allocated")
    db.initialize_database(path)
    db.initialize_database(path)
    with db.connect(path) as c:
        assert db.get_resources(c)[0]["name"] == "Room A"
        assert db.get_bookings(c)[0]["id"] == 3
        assert db.has_overlap(c, 8, DAY, "09:30", "11:00")
        assert db.get_activity(c)[0]["created_at"] == "2026-01-01"
        assert not c.execute("PRAGMA foreign_key_check").fetchall()


def test_rollback(tmp_path):
    """Check that a failed upgrade under tmp_path leaves the old tables intact. Returns None
    on success."""
    path = tmp_path / "bad.db"
    legacy(path, "unsupported")
    with pytest.raises(sqlite3.IntegrityError):
        db.initialize_database(path)
    with db.connect(path) as c:
        assert c.execute("SELECT starts_at FROM bookings").fetchone()[0] == "2026-12-18 09:00"
        assert c.execute("PRAGMA user_version").fetchone()[0] == 0


def test_resource_lifecycle(conn):
    """Use conn to check room creation, editing and deactivation. Returns None on success."""
    key = db.create_resource(conn, "A", "Hall", "West", 10)
    assert db.get_resources(conn)[0]["active"]
    db.update_resource(conn, key, "B", "Lab", "East", 22, ["PC"])
    db.deactivate_resource(conn, key)
    row = db.get_resources(conn)[0]
    assert (row["name"], row["capacity"], row["equipment"], row["active"]) == ("B", 22, ["PC"], 0)
    db.set_resource_active(conn, key, True)
    assert db.get_resources(conn)[0]["active"]


@pytest.mark.parametrize("value", [0, -1, 1.2, True])
def test_capacity(conn, value):
    """Check that conn rejects the invalid capacity value. Returns None on success."""
    with pytest.raises(ValueError):
        db.create_resource(conn, "A", "Lab", "West", value)


def test_duplicate(conn):
    """Check that conn rejects duplicate room names. Returns None on success."""
    db.create_resource(conn, "A", "Lab", "West", 1)
    with pytest.raises(sqlite3.IntegrityError):
        db.create_resource(conn, " a ", "Lab", "West", 2)


def test_seed(path):
    """Check that repeated seeding at path avoids duplicate rooms. Returns None on success."""
    assert seed(path) == 10
    with db.connect(path) as c:
        rows = db.get_resources(c)
        assert Counter(r["category"] for r in rows) == {
            "Lecture Hall": 4, "Computer Laboratory": 3, "Meeting Room": 2, "Auditorium": 1}
        db.update_resource(c, rows[0]["id"], "Custom", "Room", "West", 44)
    assert seed(path) == 0
    with db.connect(path) as c:
        assert any(r["name"] == "Custom" for r in db.get_resources(c))


def book(c, start="09:00", end="10:00"):
    """Use connection c to queue a booking between start and end and return its ID."""
    return db.create_booking(c, "Sam", "Staff", "Talk", "Hall", 10, DAY, start, end)


def test_foreign_keys(conn):
    """Use conn to check that missing parent records cannot be referenced. Returns None on
    success."""
    booking = book(conn)
    with pytest.raises(sqlite3.IntegrityError):
        db.update_booking_status(conn, booking, "allocated", 99)
    key = db.create_resource(conn, "A", "Hall", "West", 10)
    db.update_booking_status(conn, booking, "allocated", key)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM resources WHERE id=?", (key,))


@pytest.mark.parametrize("end", ["09:00", "08:00", "25:00"])
def test_invalid_slot(conn, end):
    """Check that conn rejects a slot with the supplied invalid end. Returns None on success."""
    with pytest.raises(ValueError):
        book(conn, end=end)


@pytest.mark.parametrize("start,end,blocked", [
    ("08:00", "09:00", False), ("10:00", "11:00", False),
    ("08:30", "09:30", True), ("09:30", "10:30", True),
    ("08:00", "11:00", True), ("09:00", "10:00", True)])
def test_overlap(conn, start, end, blocked):
    """Compare the interval from start to end with the expected blocked flag on conn. Returns
    None on success."""
    key = db.create_resource(conn, "A", "Hall", "West", 10)
    booking = book(conn)
    for status in ("pending", "allocated", "cancelled", "rejected"):
        db.update_booking_status(conn, booking, status, key)
        assert db.has_overlap(conn, key, DAY, start, end) == (blocked and status == "allocated")
        assert not db.has_overlap(conn, key, "2026-12-19", start, end)


def test_activity(path):
    """Check activity stored in the database at path. Returns None on success."""
    with db.connect(path) as c:
        key = book(c)
        db.save_activity(c, key, "A", "B", "request", "Sam's request")
    with db.connect(path) as c:
        assert db.get_activity(c, key)[0]["message"] == "Sam's request"
