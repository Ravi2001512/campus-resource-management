# Apply campus rules to local times, room requirements and daily schedules.
# A frozen dataclass groups the settings. isfinite rejects invalid numeric weights.
from dataclasses import dataclass
from datetime import time
from math import isfinite

# Higher numbers run first. The confirmed event type supplies the number.
PRIORITIES = {"Exam": 3, "Teaching": 2, "Other": 1}


@dataclass(frozen=True)
class Policy:
    """Create a policy from opening and closing times, the slot interval in minutes and three
    scoring weights. The settings stay fixed during scheduling."""
    opens: time = time(8)
    closes: time = time(20)
    interval_minutes: int = 30
    # The default score gives seats 50 percent, equipment 30 and free time 20.
    weights: tuple = (50, 30, 20)

    def __post_init__(self):
        """Check this policy after creation. Return None or raise ValueError for invalid
        settings."""
        if (self.opens >= self.closes or type(self.interval_minutes) is not int
                or self.interval_minutes < 1 or len(self.weights) != 3
                or any(not isfinite(w) or w < 0 for w in self.weights)
                or sum(self.weights) <= 0):
            raise ValueError("Invalid operating hours, interval or scoring weights.")


DEFAULT = Policy()


def seconds(value):
    """Return seconds since midnight for a local time or ISO time string."""
    t = time.fromisoformat(str(value))
    return t.hour * 3600 + t.minute * 60 + t.second


def clock(value):
    """Return an ISO time string for a value in seconds since midnight."""
    return time(value // 3600, value // 60 % 60, value % 60).isoformat()


def exclusions(resource, booking):
    """Return every reason the resource fails the booking's room requirements."""
    reasons = []
    if not resource["active"]:
        reasons.append("Inactive")
    if resource["category"] != booking["required_type"]:
        reasons.append("Wrong category")
    if resource["capacity"] < booking["required_capacity"]:
        reasons.append("Insufficient capacity")
    # Set subtraction leaves only requested items the room lacks.
    missing = set(booking["required_equipment"]) - set(resource["equipment"])
    if missing:
        reasons.append("Missing " + ", ".join(sorted(missing)))
    return reasons


def eligible(resource, booking):
    """Return True if the resource meets the booking's room requirements before checking
    time."""
    return not exclusions(resource, booking)


def score(resource, booking, busy_seconds, policy=DEFAULT):
    """Use the resource, booking, busy seconds and policy weights to return three fit scores
    and their weighted average."""
    # A full room uses its seats efficiently.
    capacity_fit = 100 * booking["required_capacity"] / resource["capacity"]
    # Save extra equipment for requests that need it.
    extra = set(resource["equipment"]) - set(booking["required_equipment"])
    equipment_fit = 100 / (1 + 0.1 * len(extra))
    # Use the free fraction of the operating day.
    day = seconds(policy.closes) - seconds(policy.opens)
    time_fit = 100 * max(0, 1 - busy_seconds / day)

    seats, equipment, availability = policy.weights
    # Multiply each fit by its weight, divide by the weight sum, then round.
    total = (seats * capacity_fit + equipment * equipment_fit + availability * time_fit)
    return dict(capacity_fit=round(capacity_fit, 2), equipment_fit=round(equipment_fit, 2),
                time_fit=round(time_fit, 2), score=round(total / sum(policy.weights), 4))


def occupied_seconds(slots, opening, closing):
    """Return booked seconds between opening and closing, counting overlapping slots only
    once."""
    busy = 0
    cursor = opening
    for start, end in sorted(slots):
        # Clip to campus hours and skip time already counted before the cursor.
        busy += max(0, min(end, closing) - max(start, cursor))
        cursor = max(cursor, end)
    return busy


def is_free(slots, start, end):
    """Return True if none of the booked slots overlaps the proposed start and end in
    seconds."""
    for booked_start, booked_end in slots:
        # Strict comparisons let one session start exactly when another ends.
        if booked_start < end and booked_end > start:
            return False
    return True


def rank(option):
    """Return the sorting key for one room option, including two ways to break ties."""
    # Highest score first, then smallest room and lowest ID.
    return -option["score"], option["capacity"], option["id"]


def evaluate(resources, booking, schedules, policy=DEFAULT):
    """Check resources against a booking, schedules by room ID and campus policy. Return
    ranked matches, exclusions and up to three suggestions."""
    opening, closing = seconds(policy.opens), seconds(policy.closes)
    start, end = seconds(booking["start_time"]), seconds(booking["end_time"])
    duration = end - start
    # Use the same duration for every offer and leave enough time before closing.
    grid = range(opening, closing - duration + 1, policy.interval_minutes * 60)
    # Search nearby times first, preferring earlier times at equal distance.
    nearby = sorted((abs(at - start), at) for at in grid if at != start)
    choices, rejected, alternatives = [], [], []
    for resource in resources:
        key = resource["id"]
        summary = {k: resource[k] for k in ("id", "name", "capacity", "location")}
        # Changing the time cannot fix capacity, category, equipment or inactive status.
        reasons = exclusions(resource, booking)
        if reasons:
            rejected.append(dict(summary, reasons=reasons))
            continue
        slots = schedules.get(key, [])

        if start < opening or end > closing:
            reasons.append("Outside campus hours")
        if not is_free(slots, start, end):
            reasons.append("Allocated booking conflict")
        if reasons:
            rejected.append(dict(summary, reasons=reasons))
        # A time conflict can still allow another slot. The daily score is shared by all slots.
        busy = occupied_seconds(slots, opening, closing)
        components = score(resource, booking, busy, policy)
        if not reasons:
            choices.append(dict(summary, start=clock(start), end=clock(end), **components))

        # A fourth time for this room cannot reach the global top three.
        found = 0
        for distance, at in nearby:
            if not is_free(slots, at, at + duration):
                continue
            option = dict(summary, start=clock(at), end=clock(at + duration), **components)
            alternatives.append((distance, rank(option), at, option))
            found += 1
            if found == 3:
                break
    choices.sort(key=rank)
    # Offer other rooms at the requested time before suggesting a time change.
    suggestions = choices[1:4]
    # Sort by distance, room rank and then start time for predictable offers.
    for _, _, _, option in sorted(alternatives):
        if len(suggestions) == 3:
            break
        suggestions.append(option)
    return choices, rejected, suggestions
