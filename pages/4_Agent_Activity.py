# Follow messages between agents by booking ID and expand saved JSON decisions.
import json

import streamlit as st

from ui.common import AGENTS, connection, header, snapshot, source_badge
from ui.data import filter_events

header(4, "Agent activity")
_, bookings, events = snapshot()
connection(events)
for col, (agent, (name, responsibility)) in zip(st.columns(3), AGENTS.items()):
    messages = [e for e in events if agent in (e["sender_agent"], e["receiver_agent"])]
    with col.container(border=True):
        st.write(f"**{name} Agent**")
        st.caption(responsibility)
        st.metric("Messages sent or received", len(messages))
        st.caption("Last event (UTC)  " + messages[-1]["created_at"] if messages else "No recorded activity")

st.subheader("Communication timeline")
columns = st.columns(4)
# Each empty selection leaves that part of the search unrestricted.
filters = {}
for col, field, label in zip(columns, ("booking_id", "sender_agent", "receiver_agent", "message_type"),
                             ("Booking ID", "Sender", "Receiver", "Message type")):
    choices = [b["id"] for b in bookings] if field == "booking_id" else sorted({e[field] for e in events})
    filters[field] = col.selectbox(label, choices, index=None, placeholder="All")
visible = filter_events(events, filters)
st.caption(f"{len(visible)} of {len(events)} events / oldest first")
if not visible:
    st.info("No matching messages. Clear the filters or submit a request.")
for event in visible:
    with st.container(border=True):
        st.caption(f"{event['created_at']} UTC / Booking #{event['booking_id']}")
        source_badge(event["message_type"])
        st.text(f"{event['sender_agent']} -> {event['receiver_agent']}")
        try:
            # Decisions contain JSON. Ordinary messages take the text path below.
            details = json.loads(event["message"])
        except ValueError:
            details = None
        if isinstance(details, dict):
            if details.get("reason"):
                st.text(details["reason"])
            with st.expander("Structured payload"):
                st.json(details)
        else:
            st.text(event["message"])
