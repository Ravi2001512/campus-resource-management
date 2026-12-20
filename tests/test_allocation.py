# Check that opening an existing database leaves saved inventory intact.
import sqlite3
from contextlib import closing

from database.db import initialize_database


def test_initialization_preserves_inventory(tmp_path):
    """Use tmp_path to check that a second initialization keeps the room and empty history.
    Returns None on success."""
    path = tmp_path / "data" / "test.db"
    initialize_database(path)
    with closing(sqlite3.connect(path)) as db:
        db.execute("INSERT INTO resources(id,name,category,location,capacity) VALUES (1, 'A1', 'Room', 'North', 10)")
        db.commit()
        # Reopen the same file to check that setup is safe on each page load.
        initialize_database(path)
        assert db.execute("SELECT name FROM resources").fetchall() == [("A1",)]
        assert db.execute("SELECT COUNT(*) FROM bookings").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM agent_activity").fetchone() == (0,)
