# Measure scheduling with synthetic data and a local explanation to exclude network delays.
import csv
import math
import platform
from pathlib import Path
from statistics import mean, median
from tempfile import TemporaryDirectory
# perf_counter measures elapsed time, including the wait for SQLite writes.
from time import perf_counter
from unittest.mock import patch

from core import coordinator
from core.decision_engine import eligible, score
from database import db

ROOT = Path(__file__).resolve().parent
DAY = "2027-02-01"
# Repeat each workload to reduce the effect of a single slow run.
REPEATS = 3


def prepare(path, rooms, requests):
    """Create a database at path with the given counts of rooms and requests. Returns None."""
    db.initialize_database(path)
    with db.connect(path) as c:
        for i in range(rooms):
            db.create_resource(c, f"Room {i:03}", "Hall", "West", 30 + i, ["Display"])
        for i in range(requests):
            db.create_booking(c, "Synthetic", "Staff", "Session", "Hall", 20, DAY,
                              "10:00", "11:00", ["Display"], 1 + i % 3)


def measure(folder, rooms, requests):
    """Run repeated trials in folder for the room and request counts. Return timing and
    outcome statistics."""
    batches, individual, availability, scoring = [], [], [], []
    original = coordinator.process_next

    def timed(path, policy):
        """Time one call using path and policy, record milliseconds and return the original
        decision."""
        start = perf_counter()
        result = original(path, policy)
        individual.append((perf_counter() - start) * 1000)
        return result

    for iteration in range(REPEATS):
        path = folder / f"{rooms}-{requests}-{iteration}.db"
        prepare(path, rooms, requests)
        with db.connect(path) as c:
            booking = db.get_bookings(c)[0]
            resources = db.get_resources(c)
            for _ in range(10):
                start = perf_counter()
                free = [r for r in resources if eligible(r, booking)
                        and not db.has_overlap(c, r["id"], DAY, "10:00", "11:00")]
                split = perf_counter()
                for resource in free:
                    score(resource, booking, 0)
                finish = perf_counter()
                availability.append((split - start) * 1000)
                scoring.append((finish - split) * 1000)
        # Temporarily time individual requests while the normal batch loop runs.
        with patch.object(coordinator, "process_next", timed):
            start = perf_counter()
            results = coordinator.process_all(path)
            batches.append((perf_counter() - start) * 1000)
        allocated = sum(r["status"] == "allocated" for r in results)
        assert allocated == min(rooms, requests) and len(results) == requests
        assert len({r["resource_id"] for r in results if r["resource_id"]}) == allocated
    return dict(resources=rooms, requests=requests, repeats=REPEATS,
                availability_ms=mean(availability), scoring_ms=mean(scoring),
                first_allocation_ms=mean(individual[::requests]), batch_ms=mean(batches),
                batch_per_request_ms=mean(batches)/requests, mean_ms=mean(individual),
                median_ms=median(individual), p95_ms=sorted(individual)[math.ceil(.95*len(individual))-1],
                allocated=allocated, rejected=requests-allocated, python=platform.python_version(),
                system=platform.system(), sqlite=db.sqlite3.sqlite_version)


if __name__ == "__main__":
    # Use disposable databases and a local explanation to measure scheduling alone.
    with TemporaryDirectory(dir=ROOT) as temp, patch(
            "agents.allocation_agent.explain", lambda d: (d["reason"], "fallback:benchmark")):
        rows = []
        for rooms in (10, 50, 100):
            for count in (10, 50, 100):
                row = measure(Path(temp), rooms, count)
                rows.append({k: round(v, 5) if isinstance(v, float) else v for k, v in row.items()})
                print(rooms, count, rows[-1]["batch_ms"], flush=True)
        with (ROOT / "docs/performance_results.csv").open("w", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
