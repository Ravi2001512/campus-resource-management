# Process pending requests through the coordinator and inspect saved decisions.
import sqlite3

import streamlit as st

from core.coordinator import confirm_alternative, decision_for, pending, process_all, process_next
from database import db
from services.gemini_service import configuration_status

from ui.common import COLORS, header, source_badge, booking_table
from ui.data import filter_bookings
import plotly.express as px

# Use words for display. SQLite still orders pending requests by number.
PRIORITY_LABELS = {1: "Low", 2: "Medium", 3: "High"}

header(3, "Booking history")
st.caption(configuration_status())
if notice := st.session_state.pop("processed", None):
    st.success(notice)
with db.connect() as c:
    queue = pending(c)
st.subheader(f"Pending queue ({len(queue)})")
st.caption("Exam first, then teaching, then other events. Equal priorities follow submission order.")
if queue:
    for row in queue:
        row["priority"] = PRIORITY_LABELS.get(row["priority"], "Unknown")
    st.dataframe(queue, hide_index=True, width="stretch", column_config={
        "id": "ID", "priority": "Priority", "required_type": "Room type",
        "required_capacity": "Seats", "booking_date": "Date", "start_time": "Start", "end_time": "End"})
else:
    st.caption("The queue is clear. New requests will appear here.")
a, b = st.columns(2)
one = a.button("Process next request", type="primary", disabled=not queue)
all_pending = b.button("Process all pending requests", disabled=not queue)
# The coordinator chooses the winner even if another user has changed the queue.
if one or all_pending:
    try:
        with st.spinner("Scheduling and preparing explanations..."):
            results = process_all() if all_pending else [process_next()]
        results = [r for r in results if r]
        if results:
            st.session_state.history_key = results[0]["id"]
            st.session_state.processed = "Processed " + ", ".join(
                f"#{r['id']} {r['status']}" for r in results)
        st.rerun()
    except sqlite3.Error:
        st.error("Database error. Refresh to check committed decisions before retrying.")

st.subheader("All bookings")
with db.connect() as c:
    bookings = db.get_bookings(c)
if not bookings:
    st.info("No bookings recorded yet.")
    st.stop()
a, b = st.columns(2)
query = a.text_input("Search by ID, name, purpose or type")
status = b.radio("Booking status", ["All", "Pending", "Allocated", "Rejected", "Cancelled"], horizontal=True)
bookings = filter_bookings(bookings, None if status == "All" else status.lower(), query)
if not bookings:
    st.info("No matching bookings. Clear the search or choose All.")
    st.stop()
for row in bookings:
    row["priority"] = PRIORITY_LABELS.get(row["priority"], "Unknown")
booking_table(bookings)
st.write("**Priority Guide**")
st.badge("High: Examinations", color="red")
st.badge("Medium: Lectures, practical sessions and academic activities", color="orange")
st.badge("Low: Club meetings and other activities", color="green")
st.caption("Higher-priority pending requests are processed first. Requests with equal priority "
           "follow the First In, First Out (FIFO) method.")

# Keep the inspected booking selected while it matches the filters.
by_id = {booking["id"]: booking for booking in bookings}
ids = list(by_id)
if st.session_state.get("history_key") not in ids:
    st.session_state.history_key = ids[0]
key = st.selectbox("Inspect booking", ids, key="history_key")
with db.connect() as c:
    decision = decision_for(c, key)
    events = db.get_activity(c, key)
record = by_id[key]
st.badge(record["status"].title(), color={"allocated": "green", "pending": "orange",
         "rejected": "red", "cancelled": "gray"}[record["status"]])
st.text(f"{record['requester']} ({record['requester_role']}) / {record['purpose']}")
st.caption(f"{record['booking_date']} / {record['start_time']} - {record['end_time']} / {record['priority']} priority")
if not decision:
    st.text(f"{record['required_type']} / {record['required_capacity']} seats / "
            + (", ".join(record["required_equipment"]) or "No equipment requested"))
    if record["decision_reason"]:
        st.text(record["decision_reason"])
    if record["resource_id"]:
        with db.connect() as c:
            st.text(c.execute("SELECT name FROM resources WHERE id=?", (record["resource_id"],)).fetchone()[0])
    if record["status"] == "pending":
        st.info("Waiting for allocation. Process the queue above to see the decision.")
        st.stop()
    st.info("Detailed scores are available for requests processed from Phase 4 onward.")
    st.stop()
st.subheader(f"Booking #{key} / {decision['status']}")
st.caption("Deterministic decision")
st.text(decision["reason"])
st.caption(f"{PRIORITY_LABELS.get(decision['priority'], 'Unknown')} priority / Original requirements")
with st.expander("View original requirements"):
    st.json(decision["requirements"])
if decision["selected"]:
    st.write("Selected resource")
    room = decision["selected"]
    st.text(f"{room['name']} / {room['location']} / {room['capacity']} seats / {room['score']:.2f} out of 100")
st.write("Candidate scores")
st.caption(f"Capacity / equipment / time weights: {decision['weights']}. "
           "Equal scores favor smaller capacity, then lower resource ID.")
# Compare the three components and final score side by side with Plotly.
if decision["candidates"]:
    candidates = decision["candidates"]
    comparison = [dict(Room=r["name"], Capacity=r["capacity_fit"], Equipment=r["equipment_fit"],
                       Time=r["time_fit"], Total=r["score"]) for r in candidates]
    fig = px.bar(comparison, x="Room", y=["Capacity", "Equipment", "Time", "Total"],
                 barmode="group", range_y=[0,105], color_discrete_sequence=COLORS,
                 labels={"name": "Room", "value": "Score", "variable": "Component"})
    fig.update_layout(legend=dict(orientation="h", y=1.2), height=390)
    st.plotly_chart(fig)
    st.dataframe(comparison, hide_index=True, width="stretch")
else:
    st.caption("No eligible resource at the requested time.")
with st.expander("Excluded resources and reasons"):
    for r in decision["excluded"]:
        st.text(f"{r['name']} / {', '.join(r['reasons'])}")
if decision["alternatives"]:
    st.subheader("Ranked alternatives")
    st.dataframe(decision["alternatives"], hide_index=True)
    if decision["status"] == "rejected":
        st.caption("Finish the pending queue first. Confirmation rechecks the slot and updates this booking.")
        for i, option in enumerate(decision["alternatives"]):
            if st.button(f"Confirm {option['name']} / {option['start']} - {option['end']}",
                         key=f"confirm-{key}-{i}", disabled=bool(queue)):
                try:
                    confirm_alternative(key, option)
                    st.session_state.processed = f"Alternative confirmed for booking #{key}."
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
                except sqlite3.Error:
                    st.error("Could not confirm the slot. Refresh and retry.")
# After confirmation the old explanation describes a different outcome.
if not decision.get("confirmed"):
    for event in events[::-1]:
        if event["sender_agent"] == "Resource Allocation" and event["message_type"].startswith(("gemini:", "fallback:")):
            st.caption("Supplementary explanation")
            source_badge(event["message_type"])
            st.text(event["message"])
            break

