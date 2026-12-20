# Calculate dashboard and analytics values from records already read from SQLite.
# Counter totals repeated labels. defaultdict groups time slots by room and date.
from collections import Counter, defaultdict
from datetime import date

from core.decision_engine import DEFAULT, occupied_seconds, seconds


def metrics(bookings):
    """Return status counts, total bookings and outcome rates for the supplied bookings."""
    counts = Counter(b["status"] for b in bookings)
    # Pending and cancelled bookings have no outcome to count in either rate.
    decided = counts["allocated"] + counts["rejected"]
    return dict(counts=counts, total=len(bookings),
                success=100 * counts["allocated"] / decided if decided else None,
                rejection=100 * counts["rejected"] / decided if decided else None)


def utilization(resources, bookings, start, end, policy=DEFAULT):
    """Return usage percentages by resource name from bookings between start and end,
    including both dates and using policy hours."""
    # Include both endpoints so selecting a single date counts as one day.
    days = (end - start).days + 1
    if days <= 0:
        raise ValueError("Choose an end date on or after the start date.")
    opening, closing = seconds(policy.opens), seconds(policy.closes)
    # Group by room and date so equal times on different days count separately.
    slots = defaultdict(list)
    for b in bookings:
        if b["status"] == "allocated" and start <= date.fromisoformat(b["booking_date"]) <= end:
            slots[b["resource_id"], b["booking_date"]].append(
                (seconds(b["start_time"]), seconds(b["end_time"])))
    # Reuse the scheduler's interval calculation to avoid counting overlaps twice.
    occupied = Counter()
    for (key, _), periods in slots.items():
        occupied[key] += occupied_seconds(periods, opening, closing)
    # Divide occupied seconds by all open seconds in the period and convert to percent.
    return {r["name"]: round(100 * occupied[r["id"]] / (days * (closing - opening)), 2)
            for r in resources}


def filter_bookings(rows, status, query):
    """Return rows matching the optional status and search query across booking details."""
    query = query.strip().casefold()
    matches = []
    for row in rows:
        if status and row["status"] != status:
            continue
        for field in ("id", "requester", "purpose", "required_type"):
            if query in str(row[field]).casefold():
                matches.append(row)
                break
    return matches


def filter_events(rows, filters):
    """Return event rows matching all selected filters. A None value leaves that field open."""
    return [r for r in rows if all(value is None or r[k] == value for k, value in filters.items())]


def source_counts(events):
    """Return counts of Gemini and fallback results in the supplied activity events."""
    return Counter(e["message_type"].split(":")[0] for e in events
                   if e["message_type"].startswith(("gemini:", "fallback:")))


def latest_success(events):
    """Return the latest recorded Gemini timestamp in events or None if none succeeded."""
    return max((e["created_at"] for e in events if e["message_type"].startswith("gemini:")),
               default=None)


def available_seats(resources, bookings, now, policy=DEFAULT):
    """Return available seats by resource ID using bookings, local time now and policy hours."""
    day = now.date().isoformat()
    at = seconds(now.time())
    open_now = policy.opens <= now.time() < policy.closes
    # A room booking reserves every seat until the end time, even for a small group.
    reserved = {b["resource_id"] for b in bookings
                if b["status"] == "allocated" and b["booking_date"] == day
                and seconds(b["start_time"]) <= at < seconds(b["end_time"])}
    return {r["id"]: r["capacity"] if open_now and r["active"] and r["id"] not in reserved else 0
            for r in resources}
