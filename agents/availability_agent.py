# Find suitable rooms and pass ranked choices to the Resource Allocation Agent.
from collections import defaultdict

from core.decision_engine import evaluate, seconds
from database import db


def assess(c, booking, policy):
    """Read the booking date's schedule from connection c. Return matches, exclusions and
    alternatives under the given policy."""
    # defaultdict starts an empty list for each room. Only allocated bookings block time.
    schedules = defaultdict(list)
    for key, start, end in c.execute("""SELECT resource_id,start_time,end_time FROM bookings
            WHERE booking_date=? AND status='allocated'""", (booking["booking_date"],)):
        schedules[key].append((seconds(start), seconds(end)))
    return evaluate(db.get_resources(c), booking, schedules, policy)


def receive(bus, booking):
    """Check the booking using the bus policy and return the allocation agent's decision."""
    choices, excluded, alternatives = assess(bus.connection, booking, bus.policy)
    return bus.send("Availability", "Resource Allocation", "candidates", booking,
                    f"{len(choices)} eligible, {len(excluded)} excluded, {len(alternatives)} alternatives.",
                    choices=choices, excluded=excluded, alternatives=alternatives)
