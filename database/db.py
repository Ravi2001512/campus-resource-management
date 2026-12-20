# Keep room, booking and agent records in SQLite. Callers share a connection for related writes.
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, time
from pathlib import Path

# Path anchors the default file to this project even when launched elsewhere.
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "campus.db"


@contextmanager
def connect(path=None):
    """Yield a connection for path or the campus database. Commit on success, roll back on
    error and always close it."""
    path = Path(path or DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        # Read columns by name and enforce links between tables on every connection.
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        # SQLite commits or rolls back here. The outer closing block releases the file.
        with db:
            yield db


def initialize_database(path=None):
    """Create or upgrade the database at path, defaulting to the campus file. Returns None."""
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        # The stored version prevents repeated migration when a page reruns.
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 2:
            return
        if version not in (0, 1):
            raise ValueError("Unsupported schema version")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        legacy = {
            "resources": "id name category location",
            "bookings": "id resource_id requester starts_at ends_at status",
            "agent_activity": "id agent message created_at",
        }
        migrate = bool(tables.intersection(legacy))
        if migrate:
            # Only fixed table names are used here. Check the old layout before renaming.
            for table, fields in legacy.items():
                columns = db.execute("SELECT name FROM pragma_table_info(?)", (table,))
                if [r[0] for r in columns] != fields.split():
                    raise ValueError("Unexpected Phase 1 schema")
                db.execute(f"ALTER TABLE {table} RENAME TO old_{table}")
        # Execute DDL individually so the rename and copy share one transaction.
        for statement in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if statement.strip():
                db.execute(statement)
        if migrate:
            _copy_legacy(db)
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Foreign key check failed")
        db.execute("PRAGMA user_version=2")


def _copy_legacy(db):
    """Copy the old tables on connection db while keeping IDs and links intact. Returns None."""
    db.execute("""INSERT INTO resources(id,name,category,location,capacity)
                  SELECT id,name,category,location,1 FROM old_resources""")
    for row in db.execute("SELECT * FROM old_bookings"):
        # Older bookings store full timestamps. Reject any conversion that would lose time information.
        start = datetime.fromisoformat(row["starts_at"])
        end = datetime.fromisoformat(row["ends_at"])
        if start.date() != end.date() or start.tzinfo or end.tzinfo or start.microsecond or end.microsecond:
            raise ValueError("Legacy slot cannot be represented as same-day local seconds")
        db.execute("""INSERT INTO bookings
            (id,resource_id,requester,requester_role,purpose,required_type,
             required_capacity,booking_date,start_time,end_time,status)
            VALUES (?,?,?,'Unknown','Legacy booking',
                    (SELECT category FROM resources WHERE id=?),1,?,?,?,?)""",
            (row["id"], row["resource_id"], row["requester"], row["resource_id"],
             start.date().isoformat(), start.time().isoformat(), end.time().isoformat(), row["status"]))
    db.execute("""INSERT INTO agent_activity
                  (id,sender_agent,receiver_agent,message_type,message,created_at)
                  SELECT id,agent,'Unknown','legacy',message,created_at FROM old_agent_activity""")
    for table in ("old_agent_activity", "old_bookings", "old_resources"):
        db.execute(f"DROP TABLE {table}")


def _positive(value):
    """Return value if it is a positive SQLite integer, otherwise raise ValueError."""
    if type(value) is not int or value < 1 or value > 2**63 - 1:
        raise ValueError("Capacity and priority must be positive integers.")
    return value


def _equipment(items):
    """Return a JSON list of distinct, trimmed equipment names from items."""
    if not isinstance(items, (list, tuple)) or any(
        not isinstance(x, str) or not x.strip() for x in items
    ):
        raise ValueError("Choose equipment names from a list.")
    return json.dumps(sorted({x.strip() for x in items}))


def _fields(name, category, location, capacity, equipment):
    """Validate name, category, location, capacity and equipment. Return values in SQL column
    order."""
    if not all(x.strip() for x in (name, category, location)):
        raise ValueError("Name, type and location are required.")
    return name.strip(), category.strip(), location.strip(), _positive(capacity), _equipment(equipment)


def create_resource(db, name, category, location, capacity, equipment=(), *, seed_key=None):
    """Insert the room details using db and return the new ID. An optional seed_key
    identifies a sample room across runs."""
    # Question marks bind values separately so a name cannot change the SQL.
    return db.execute("""INSERT INTO resources(name,category,location,capacity,equipment,seed_key)
                         VALUES (?,?,?,?,?,?)""",
                      (*_fields(name, category, location, capacity, equipment), seed_key)).lastrowid


def get_resources(db):
    """Read rooms from db and return dictionaries in name order with equipment decoded as
    lists."""
    return [dict(r, equipment=json.loads(r["equipment"])) for r in
            db.execute("SELECT * FROM resources ORDER BY name")]


def _check(cursor):
    """Check the update cursor for a changed row. Return None or raise LookupError if
    missing."""
    if not cursor.rowcount:
        raise LookupError("Record no longer exists.")


def update_resource(db, resource_id, name, category, location, capacity, equipment=()):
    """Replace the named room fields and equipment for resource_id on db. Returns None."""
    _check(db.execute("""UPDATE resources SET name=?,category=?,location=?,capacity=?,equipment=?
                         WHERE id=?""",
                      (*_fields(name, category, location, capacity, equipment), resource_id)))


def set_resource_active(db, resource_id, active):
    """Set the active flag for resource_id on db without deleting its history. Returns None."""
    _check(db.execute("UPDATE resources SET active=? WHERE id=?", (active, resource_id)))


def deactivate_resource(db, resource_id):
    """Mark resource_id inactive on db so future searches exclude it. Returns None."""
    set_resource_active(db, resource_id, False)


def _slot(day, start, end):
    """Return standard date and time strings for a valid same-day interval given day, start
    and end."""
    start, end = time.fromisoformat(str(start)), time.fromisoformat(str(end))
    if any(t.tzinfo or t.microsecond for t in (start, end)) or start >= end:
        raise ValueError("Use local times with the end after the start on the same day.")
    return date.fromisoformat(str(day)).isoformat(), start.isoformat(), end.isoformat()


def create_booking(db, requester, requester_role, purpose, required_type, required_capacity,
                   booking_date, start_time, end_time, required_equipment=(), priority=1):
    """Insert a pending request on db using the requester and role, purpose, room
    requirements, date, times and priority. Return the booking ID."""
    if _positive(priority) > 3:
        raise ValueError("Priority must be 1, 2 or 3.")
    return db.execute("""INSERT INTO bookings
        (requester,requester_role,purpose,required_type,required_capacity,booking_date,
         start_time,end_time,required_equipment,priority) VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (requester, requester_role, purpose, required_type, _positive(required_capacity),
         *_slot(booking_date, start_time, end_time), _equipment(required_equipment),
         priority)).lastrowid


def get_bookings(db):
    """Read bookings from db and return dictionaries newest first with equipment decoded."""
    return [dict(r, required_equipment=json.loads(r["required_equipment"])) for r in
            db.execute("SELECT * FROM bookings ORDER BY id DESC")]


def update_booking_status(db, booking_id, status, resource_id=None, reason=None, *, confirmed=False):
    """Change booking_id on db to status with an optional resource_id and reason. The
    confirmed flag allows allocation after rejection. Returns None."""
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    row = db.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
    if not row:
        raise LookupError("Booking no longer exists.")
    # List legal next states for each current state to protect booking history.
    allowed = {"pending": {"pending", "allocated", "rejected", "cancelled"},
               "allocated": {"cancelled"}, "cancelled": {"rejected"}, "rejected": set()}
    if confirmed and row["status"] == "rejected":
        allowed["rejected"].add("allocated")
    if status not in allowed[row["status"]]:
        raise ValueError("Invalid booking status transition.")
    if row["status"] != "pending" and status != "allocated" and resource_id not in (None, row["resource_id"]):
        raise ValueError("Cannot change a historical resource.")
    if status == "allocated":
        # Check under the write lock so another worker cannot reserve this gap first.
        target = row["resource_id"] if resource_id is None else resource_id
        if has_overlap(db, target, row["booking_date"], row["start_time"], row["end_time"]):
            raise ValueError("This resource already has an overlapping allocation.")
    _check(db.execute("""UPDATE bookings SET status=?, resource_id=coalesce(?,resource_id),
                         decision_reason=? WHERE id=?""", (status, resource_id, reason, booking_id)))


def has_overlap(db, resource_id, booking_date, start_time, end_time):
    """Return True if resource_id on db has an allocation overlapping the requested date and
    time interval."""
    day, start, end = _slot(booking_date, start_time, end_time)
    # One overlap is enough. A meeting ending at the next start is allowed.
    return db.execute("""SELECT 1 FROM bookings WHERE resource_id=? AND status='allocated'
                         AND booking_date=? AND start_time < ? AND end_time > ? LIMIT 1""",
                      (resource_id, day, end, start)).fetchone() is not None


def save_activity(db, booking_id, sender_agent, receiver_agent, message_type, message):
    """Store the sender, receiver, type and message on db for booking_id. Return the activity
    ID."""
    return db.execute("""INSERT INTO agent_activity
        (booking_id,sender_agent,receiver_agent,message_type,message) VALUES (?,?,?,?,?)""",
        (booking_id, sender_agent, receiver_agent, message_type, message)).lastrowid


def get_activity(db, booking_id=None):
    """Return activity rows from db in insertion order, optionally limited to one booking_id."""
    if booking_id is None:
        return db.execute("SELECT * FROM agent_activity ORDER BY id").fetchall()
    return db.execute("SELECT * FROM agent_activity WHERE booking_id=? ORDER BY id",
                      (booking_id,)).fetchall()
