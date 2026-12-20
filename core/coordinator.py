# Process bookings in priority order and save each decision in one SQLite transaction.
# JSON stores a complete decision in one activity record.
import json

from agents import allocation_agent, availability_agent, request_agent
from core.decision_engine import DEFAULT
from core.message_bus import MessageBus
from database import db


# Higher priorities come first. Equal priorities use the oldest ID first (FIFO).
def pending(c):
    """Return pending booking summaries from connection c in processing order."""
    return [dict(r) for r in c.execute("""SELECT id, priority, required_type, required_capacity,
            booking_date, start_time, end_time FROM bookings WHERE status='pending'
            ORDER BY priority DESC, id""")]


def decision_for(c, key):
    """Read booking ID key on connection c. Return its latest decision dictionary or None if
    unavailable."""
    # The newest decision includes any later confirmation of an alternative.
    row = c.execute("""SELECT message FROM agent_activity WHERE booking_id=?
                       AND message_type='rules:decision' ORDER BY id DESC LIMIT 1""", (key,)).fetchone()
    if row:
        try:
            return json.loads(row[0])
        except json.JSONDecodeError:
            return None  # Phase 3 stored only a sentence.


def process_next(path=None, policy=DEFAULT):
    """Process one booking at the database path under the given policy. Return the result
    with its explanation or None for an empty queue."""
    with db.connect(path) as c:
        c.execute("BEGIN IMMEDIATE")
        # Higher priority wins. Smaller IDs arrived first.
        row = c.execute("""SELECT * FROM bookings WHERE status='pending'
                           ORDER BY priority DESC, id ASC LIMIT 1""").fetchone()
        if not row:
            return None
        booking = dict(row, required_equipment=json.loads(row["required_equipment"]))
        # Map each receiver name to its function. Both agents share this transaction.
        bus = MessageBus(c, {"Availability": availability_agent.receive,
                             "Resource Allocation": allocation_agent.receive}, policy)
        # The call returns after Availability passes its results to Allocation.
        decision = request_agent.dispatch(bus, booking)
        db.save_activity(c, row["id"], "Resource Allocation", "Request Analysis",
                         "rules:decision", json.dumps(decision))
    # Leaving the transaction releases the write lock before a possible network delay.
    explanation, source = allocation_agent.explain(decision)
    with db.connect(path) as c:
        db.save_activity(c, row["id"], "Resource Allocation", "Request Analysis",
                         source, explanation)
    return dict(id=row["id"], **decision, explanation=explanation, source=source)


def process_all(path=None, policy=DEFAULT):
    """Use path and policy to process up to the initial queue size. Return completed results
    in order."""
    with db.connect(path) as c:
        # Bound the batch so new arrivals cannot keep it running forever.
        limit = c.execute("SELECT COUNT(*) FROM bookings WHERE status='pending'").fetchone()[0]
    results = []
    for _ in range(limit):
        result = process_next(path, policy)
        if not result:
            break
        results.append(result)
    return results


def confirm_alternative(key, option, path=None, policy=DEFAULT):
    """Recheck option for rejected booking ID key using path and policy. Return the updated
    decision or raise ValueError if the offer no longer applies."""
    with db.connect(path) as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT * FROM bookings WHERE id=? AND status='rejected'", (key,)).fetchone()
        # Only accept a recommendation that was actually saved for this booking.
        previous = decision_for(c, key)
        if not row or not previous or option not in previous["alternatives"]:
            raise ValueError("This recommendation is no longer applicable.")
        if c.execute("SELECT 1 FROM bookings WHERE status='pending' LIMIT 1").fetchone():
            raise ValueError("Process the pending queue before confirming alternatives.")
        revised = dict(row, required_equipment=json.loads(row["required_equipment"]),
                       start_time=option["start"], end_time=option["end"])
        # Recheck while holding the write lock in case another booking took the slot.
        choices, excluded, _ = availability_agent.assess(c, revised, policy)
        selected = next((r for r in choices if r["id"] == option["id"]), None)
        if not selected:
            raise ValueError("The resource or slot is no longer available.")
        reason = f"User confirmed {selected['name']} at {selected['start']} after revalidation."
        c.execute("UPDATE bookings SET start_time=?, end_time=? WHERE id=?",
                  (selected["start"], selected["end"], key))
        db.update_booking_status(c, key, "allocated", selected["id"], reason, confirmed=True)
        updated = dict(previous, status="allocated", selected=selected, candidates=choices,
                       excluded=excluded, alternatives=[], reason=reason, resource_id=selected["id"],
                       weights=policy.weights, confirmed=True)
        db.save_activity(c, key, "Resource Allocation", "Request Analysis",
                         "rules:decision", json.dumps(updated))
        return updated
