# Add sample rooms from the command line while keeping existing rooms and bookings.
from database.db import connect, create_resource, initialize_database

# A stable key identifies a sample even if its display name changes.
SAMPLES = [
    ("H1", "Mahaweli Hall", "Lecture Hall", "Engineering A101", 120, ["Projector", "Microphone"]),
    ("H2", "Kelani Hall", "Lecture Hall", "Science B201", 80, ["Whiteboard", "Projector"]),
    ("H3", "Kalu Hall", "Lecture Hall", "Education C102", 60, ["Whiteboard"]),
    ("H4", "Walawe Hall", "Lecture Hall", "Humanities D301", 150, ["Projector", "Sound system"]),
    ("L1", "Networks Lab", "Computer Laboratory", "IT E101", 32, ["Computers", "Routers"]),
    ("L2", "Software Lab", "Computer Laboratory", "IT E202", 48, ["Computers", "Projector"]),
    ("L3", "Multimedia Lab", "Computer Laboratory", "Media F105", 24, ["Computers", "Headsets"]),
    ("M1", "Senate Room", "Meeting Room", "Administration G201", 20, ["Display", "Video conferencing"]),
    ("M2", "Research Room", "Meeting Room", "Library H102", 10, ["Whiteboard", "Display"]),
    ("A1", "Convocation Auditorium", "Auditorium", "Main Campus West", 600,
     ["Stage", "Sound system", "Projector", "Microphone"]),
]


def seed(path=None):
    """Initialize the database at path or the default location. Return the number of rooms
    added."""
    initialize_database(path)
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        for key, name, *fields in SAMPLES:
            if not db.execute("SELECT 1 FROM resources WHERE seed_key=? OR name=?", (key, name)).fetchone():
                create_resource(db, name, *fields, seed_key=key)
        return db.total_changes


if __name__ == "__main__":
    print(f"Added {seed()} resources.")
