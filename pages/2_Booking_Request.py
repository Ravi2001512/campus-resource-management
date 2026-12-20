# Ask the Request Analysis Agent for suggestions and let the user confirm a booking.
import sqlite3

import streamlit as st

from agents import request_agent
from core.decision_engine import DEFAULT, PRIORITIES
from services.gemini_service import configuration_status
from database import db

from ui.common import header, source_badge

header(2, "Booking request")
st.caption(configuration_status())
st.caption(f"Campus hours {DEFAULT.opens:%H:%M} to {DEFAULT.closes:%H:%M}. Outside-hours requests receive alternatives when possible.")
if notice := st.session_state.pop("queued", None):
    st.success(notice)
with db.connect() as c:
    resources = db.get_resources(c)
categories, items = request_agent.inventory_labels(resources)
if not categories:
    st.info("Add resources before requesting a booking.")
    st.stop()

st.subheader("1. Describe your event")
with st.expander("Example requests"):
    st.write("A computer laboratory for a tutorial with 24 students and a projector.")
    st.write("A lecture hall for a 90-person exam with a microphone.")
    st.write("A meeting room for 10 participants with a display.")
st.caption("Analysis sends your description and inventory labels to Gemini when configured. "
           "Leave personal details and credentials out of the description.")
text = st.text_area("Describe the event and its requirements", max_chars=2000,
                    placeholder="A computer lab for a tutorial with 24 students and a projector")
st.subheader("2. Analyze requirements")
# Store the suggestion across reruns. Each analysis starts a fresh form.
if st.button("Analyze request", type="primary", disabled=not text.strip()):
    with st.spinner("Checking the request against inventory labels..."):
        result, source = request_agent.analyze(text, resources)
    st.session_state.analysis = (text, result, source)
    st.session_state.revision = st.session_state.get("revision", 0) + 1

# Hide stale suggestions if the user edits the original description.
if "analysis" in st.session_state and st.session_state.analysis[0] == text:
    _, result, source = st.session_state.analysis
    st.subheader("3. Review extracted requirements")
    source_badge(source)
    st.text(f"{result.category or 'Choose a type'} / {result.capacity or 'Unspecified'} seats / "
             f"{result.purpose_type} / Suggested priority {PRIORITIES[result.purpose_type]}")
    st.text("Equipment: " + (", ".join(result.equipment) or "None identified"))
    st.text(result.reasoning)
    st.info("Check all requirements, including any omitted equipment. Enter the date and times separately.")
    with st.form(f"confirm-{st.session_state.revision}"):
        st.subheader("4. Requester and booking details")
        a, b = st.columns(2)
        name = a.text_input("Requester name")
        role = b.selectbox("Requester role", ["Student", "Lecturer", "Staff", "Other"])
        category = a.selectbox("Required resource type", categories,
                               index=categories.index(result.category) if result.category in categories else None)
        capacity = b.number_input("Required capacity", min_value=1, value=result.capacity, step=1)
        equipment = st.multiselect("Required equipment", items,
                                   default=[e for e in result.equipment if e in items])
        purpose_type = st.selectbox("Event type", list(PRIORITIES),
                                    index=list(PRIORITIES).index(result.purpose_type))
        st.caption("Queue order: exams, teaching, then other events. Equal priorities use submission order.")
        a, b, d = st.columns(3)
        day = a.date_input("Booking date")
        start = b.time_input("Start time", value=None)
        end = d.time_input("End time", value=None)
        st.subheader("5. Confirm and queue")
        st.caption("Submitting places this request in the priority queue. Allocation runs from Booking history.")
        # Remember the submitted revision so a rerun cannot queue it twice.
        revision = st.session_state.revision
        if st.form_submit_button("Confirm and queue", type="primary") and st.session_state.get("submitted") != revision:
            try:
                if not category or not capacity or not day or not start or not end:
                    raise ValueError("Complete the resource, capacity, date and time fields.")
                with db.connect() as c:
                    key = request_agent.submit(
                        c, requester=name, role=role, purpose=text, category=category,
                        capacity=capacity, equipment=equipment, day=day, start=start, end=end,
                        purpose_type=purpose_type, source=source, reasoning=result.reasoning)
            except ValueError as exc:
                st.error(str(exc))
            except sqlite3.Error:
                st.error("Could not save the request. Check your entries and try again.")
            else:
                st.session_state.submitted = revision
                del st.session_state.analysis
                st.session_state.queued = f"Booking #{key} queued. Open Booking History to process requests."
                st.rerun()

