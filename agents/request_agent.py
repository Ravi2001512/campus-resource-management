# Turn event descriptions into suggestions and queue only confirmed requirements.
# Regular expressions match attendance and event words when Gemini is unavailable.
import re

from core.decision_engine import PRIORITIES
from database import db
from services.gemini_service import Analysis, generate


def inventory_labels(resources):
    """Return sorted, unique category and equipment labels from the resource list."""
    categories = set()
    equipment = set()
    for room in resources:
        categories.add(room["category"])
        equipment.update(room["equipment"])
    return sorted(categories), sorted(equipment)


def analyze(text, resources):
    """Match request text to known resources. Return an Analysis suggestion and its actual
    source."""
    categories, equipment = inventory_labels(resources)
    # Give Gemini the inventory vocabulary so the user can review real choices.
    result, source = generate(
        "Extract campus requirements using exact inventory labels. Use null for unknown type or "
        "capacity. Classify Exam (3), Teaching (2) or Other (1) and briefly justify priority.",
        {"request": text, "categories": categories, "equipment": equipment}, Analysis)
    if result:
        return result, source

    # Local rules still work when Gemini is unavailable or returns invalid data.
    lower = text.casefold()
    # A number needs an attendance word so a room number alone is not a head count.
    match = re.search(r"(?<![\w.,+\-])([1-9]\d{0,5})\s*(?:people|students?|seats?|participants?|attendees?)\b", lower)
    kind = "Other"
    if re.search(r"\b(exam|examination|midterm)\b", lower):
        kind = "Exam"
    elif re.search(r"\b(class|tutorial|teaching|lesson)\b", lower):
        kind = "Teaching"
    category = None
    # Try longer labels first so a short name cannot hide a more specific match.
    for label in sorted(categories, key=len, reverse=True):
        if label.casefold() in lower:
            category = label
            break
    if not category and "computer lab" in lower and "Computer Laboratory" in categories:
        category = "Computer Laboratory"
    return Analysis(category=category, capacity=int(match[1]) if match else None,
                    equipment=[e for e in equipment if e.casefold() in lower],
                    purpose_type=kind, reasoning=f"Keyword rules suggest {kind} (priority {PRIORITIES[kind]})."), source


def submit(c, *, requester, role, purpose, category, capacity, equipment, day, start, end,
           purpose_type, source, reasoning):
    """Use connection c to save the requester, role, purpose, confirmed room needs and time
    slot. Use purpose_type for priority and log the suggestion source and reasoning.
    Return the booking ID."""
    # Reload inventory because rooms may have changed since analysis.
    categories, items = inventory_labels(db.get_resources(c))
    if category not in categories or not set(equipment).issubset(items):
        raise ValueError("Select a known resource type and equipment.")
    if not all(s.strip() for s in (requester, role, purpose)):
        raise ValueError("Name, role and purpose are required.")
    if purpose_type not in PRIORITIES:
        raise ValueError("Select a recognized event type.")
    # The confirmed event type determines priority, regardless of AI wording.
    priority = PRIORITIES[purpose_type]
    key = db.create_booking(c, requester.strip(), role, purpose, category, capacity, day,
                            start, end, equipment, priority)
    db.save_activity(c, key, "Request Analysis", "Request Analysis", source,
                     f"Suggestion: {reasoning} Confirmed: {purpose_type}, priority {priority}.")
    return key


def dispatch(bus, booking):
    """Send the confirmed booking through the bus and return the final decision."""
    return bus.send("Request Analysis", "Availability", "check", booking,
                    f"Check {booking['required_type']} for {booking['required_capacity']} people.")
