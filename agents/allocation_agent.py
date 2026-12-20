# Choose the highest ranked room and record the result before requesting an explanation.
from database import db
from services.gemini_service import Explanation, generate


def receive(bus, booking, choices, excluded, alternatives):
    """Use the bus connection to save the booking outcome. Return the decision with ranked
    choices, excluded rooms and alternatives."""
    # Availability already ranked the rooms. A different time needs user confirmation.
    selected = choices[0] if choices else None
    if selected:
        status, key = "allocated", selected["id"]
        reason = (f"{selected['name']} meets all requirements and ranks first "
                  f"with {selected['score']:.2f}/100.")
    else:
        status, key = "rejected", None
        reason = "No active, suitable resource is available within campus hours for that slot."
    db.update_booking_status(bus.connection, booking["id"], status, key, reason)
    requirements = {k: booking[k] for k in ("required_type", "required_capacity",
                    "required_equipment", "booking_date", "start_time", "end_time")}
    return dict(status=status, resource_id=key, reason=reason, priority=booking["priority"],
                requirements=requirements, candidates=choices, excluded=excluded, selected=selected,
                alternatives=alternatives, weights=bus.policy.weights)


def explain(decision):
    """Return explanation text and its source for a saved decision. Use the rule reason if
    Gemini fails."""
    # Limit the explanation request to facts about the saved outcome.
    facts = {k: decision[k] for k in ("status", "resource_id", "reason")}
    result, source = generate(
        "Explain the final campus booking decision in one sentence. Preserve the status and "
        "resource ID exactly. Do not invent facts or propose a different decision.",
        facts, Explanation)
    return (result.explanation if result else decision["reason"]), source
