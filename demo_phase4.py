# Demonstrate priority, room selection, alternatives and concurrent requests offline.
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from core.coordinator import process_all, process_next
from database import db

DAY = "2027-03-15"


def run(path):
    """Build and check competing requests in the database at path. Print outcomes and return
    None."""
    db.initialize_database(path)
    with db.connect(path) as c:
        for name, capacity, items in [
            ("Small", 30, ["Display"]), ("Large", 60, ["Display"]),
            ("Tiny", 5, []), ("Bare", 40, []), ("Closed", 40, ["Display"])
        ]:
            db.create_resource(c, name, "Hall", "West", capacity, items)
        db.deactivate_resource(c, 5)

        def request(event, capacity, priority, start="09:00", end="10:00"):
            """Queue an event with capacity, priority and start and end times. Return its
            booking ID."""
            return db.create_booking(c, "Demo", "Staff", event, "Hall", capacity, DAY,
                                     start, end, ["Display"], priority)

        request("Club meeting", 55, 1)
        request("Exam", 55, 3)
        request("Teaching", 25, 2, "11:00", "12:00")
        request("No suitable room", 500, 1)

    exam, teaching, club, impossible = process_all(path)
    assert exam["id"] == 2 and exam["selected"]["name"] == "Large"
    assert teaching["selected"]["name"] == "Small"
    assert club["status"] == "rejected" and club["alternatives"]
    assert not impossible["alternatives"]
    print("Exam #2 beat club #1. Club rejected due to existing allocation.")
    print("Teaching candidates:", [(r["name"], r["score"]) for r in teaching["candidates"]])
    print("Selected:", teaching["selected"]["name"])
    print("Exclusions:", [(r["name"], r["reasons"]) for r in teaching["excluded"]])
    print("Club alternatives:", [(r["name"], r["start"], r["end"]) for r in club["alternatives"]])
    print("500 seats:", impossible["status"], "without alternatives")
    print("Simulated Gemini failure:", exam["source"])
    assert exam["source"] == "fallback:timeout"
    with db.connect(path) as c:
        for _ in range(2):
            request("Concurrent", 55, 2, "15:00", "16:00")
    # Two workers compete for one room. The write lock should allow only one winner.
    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = sorted(r["status"] for r in workers.map(process_next, [path, path]))
    assert outcomes == ["allocated", "rejected"]
    print("Concurrent attempts:", outcomes)


if __name__ == "__main__":
    # patch simulates a timeout so the fallback example works without a real API call.
    with TemporaryDirectory(dir=Path(__file__).parent) as folder, patch(
        "services.gemini_service._configuration", return_value=("gemini-3.5-flash-lite", "demo")
    ), patch("google.genai.Client", side_effect=TimeoutError):
        run(Path(folder) / "demo.db")
