# Start Streamlit here. Combine booking counts, charts and current seat availability.
from collections import Counter
from datetime import datetime

import streamlit as st

from ui.common import AGENTS, booking_table, chart, connection, header, link, rate, snapshot
from ui.data import available_seats, metrics, utilization

# Streamlit reruns this script after interactions. Read related totals together.
header(0, "Campus overview")
resources, bookings, events = snapshot()
stats = metrics(bookings)
counts = stats["counts"]
active = sum(r["active"] for r in resources)
# Pair six labels and values with two rows of three metric cards.
for col, label, value in zip(st.columns(3) + st.columns(3),
        ["Total resources", "Active resources", "Inactive resources",
         "Total bookings", "Allocated bookings", "Pending bookings"],
        [len(resources), active, len(resources)-active, len(bookings), counts["allocated"], counts["pending"]]):
    col.metric(label, value, border=True)

st.markdown(f":red-badge[Rejected  {counts['rejected']}]   "
            f":green-badge[Allocation success  {rate(stats['success'])}]   "
            f":blue-badge[{len(AGENTS)} intelligent agents]")
with st.container(horizontal=True):
    for i in (2, 3, 1):
        link(i)
left, right = st.columns(2)
with left:
    chart("Resource distribution", Counter(r["category"] for r in resources), "pie")
with right:
    chart("Booking status", counts, "pie")
st.subheader("Recent requests")
if bookings:
    booking_table(bookings[:5])
else:
    st.info("No bookings yet. Open Booking request to submit the first one.")


# Refresh only the room directory as bookings start and end.
@st.fragment(run_every="30s")
def resource_directory():
    """Read the latest snapshot and draw today's room table. Takes no inputs and returns
    None."""
    rooms, requests, _ = snapshot()
    now = datetime.now()
    today = now.date()
    seats = available_seats(rooms, requests, now)
    st.caption(f"Updated {now:%H:%M:%S} local time. Whole-room bookings reserve all seats. "
               "Inactive rooms and rooms outside campus hours show zero.")
    usage = utilization(rooms, requests, today, today)
    if rooms:
        st.dataframe([{"Resource": r["name"], "Location": r["location"], "Seats": r["capacity"],
                       "Available seats now": seats[r["id"]],
                       "Status": "Active" if r["active"] else "Inactive", "Utilization": usage[r["name"]]}
                      for r in rooms], hide_index=True, width="stretch",
                     column_config={"Utilization": st.column_config.ProgressColumn(
                         min_value=0, max_value=100, format="%.1f%%")})
    else:
        st.info("Open Resources to register your first room.")


with st.expander("Resource directory and today's utilization", expanded=True):
    resource_directory()
st.subheader("Agent activity")
st.caption(f"{len(events)} recorded messages")
connection(events)
sent = Counter(e["sender_agent"] for e in events)
for col, (agent, (name, _)) in zip(st.columns(3), AGENTS.items()):
    col.write(f"**{name}**  \n{sent[agent]} sent")
