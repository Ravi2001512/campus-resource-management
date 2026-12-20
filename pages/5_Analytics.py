# Use booking dates and counters to show demand, results and room usage.
from collections import Counter
from datetime import date
from operator import itemgetter

import streamlit as st

from ui.common import chart, header, rate, snapshot
from ui.data import metrics, source_counts, utilization

header(5, "Analytics")
resources, bookings, events = snapshot()
dates = [date.fromisoformat(b["booking_date"]) for b in bookings] or [date.today()]
period = st.date_input("Booking dates", value=(min(dates), max(dates)))
if len(period) != 2:
    st.info("Choose an end date to calculate utilization.")
    st.stop()
start, end = period
rows = [b for b in bookings if start.isoformat() <= b["booking_date"] <= end.isoformat()]
# Use booking IDs to include only messages for the selected date range.
ids = {b["id"] for b in rows}
stats = metrics(rows)
for col, label, value in zip(st.columns(4), ("Bookings", "Success rate", "Rejection rate", "Pending"),
                            (len(rows), rate(stats["success"]), rate(stats["rejection"]), stats["counts"]["pending"])):
    col.metric(label, value, border=True)
st.caption("Rates use allocated and rejected requests only. Inventory reflects today's directory.")
if not rows:
    st.info("No bookings in this period. Select a different range or submit a request.")
names = {r["id"]: r["name"] for r in resources}
# Count allocated bookings separately from the time they occupy.
frequency = Counter(names[b["resource_id"]] for b in rows if b["status"] == "allocated")
usage = utilization(resources, rows, start, end)
a, b = st.columns(2)
with a:
    chart("Booking trends", dict(sorted(Counter(r["booking_date"] for r in rows).items())), "line")
    chart("Most booked resources", dict(frequency.most_common(10)))
    chart("Inventory by type", Counter(r["category"] for r in resources), "pie")
with b:
    priorities = Counter(f"Priority {row['priority']}" for row in rows)
    chart("Booking priorities", priorities, "pie")
    chart("Resource utilization", dict(sorted(usage.items(), key=itemgetter(1), reverse=True)), unit="Percent")
    chart("Gemini and fallback", source_counts(e for e in events if e["booking_id"] in ids), "pie")
st.caption("Utilization uses allocated minutes within campus hours across all selected days. "
           "AI usage counts recorded analysis and explanation results for these bookings.")
