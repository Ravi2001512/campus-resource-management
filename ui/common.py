# Share Streamlit navigation, status labels and Plotly charts across the six pages.
import os

import plotly.express as px
import streamlit as st

from database import db
from services.gemini_service import configuration_status
from ui.data import latest_success

# Page indexes match the sidebar order. Each entry supplies path, label and icon.
NAV = [
    ("app.py", "Overview", "space_dashboard"),
    ("pages/1_Resources.py", "Resources", "meeting_room"),
    ("pages/2_Booking_Request.py", "Booking request", "add_circle"),
    ("pages/3_Booking_History.py", "Booking history", "calendar_month"),
    ("pages/4_Agent_Activity.py", "Agent activity", "hub"),
    ("pages/5_Analytics.py", "Analytics", "monitoring"),
]
# Keys match names saved in activity rows so the dashboard can count each agent.
AGENTS = {
    "Request Analysis": ("Request Analysis", "Extracts requirements and explains priority."),
    "Availability": ("Resource Availability", "Checks equipment, capacity and free slots."),
    "Resource Allocation": ("Resource Allocation", "Ranks rooms and explains decisions."),
}
COLORS = ["#2563EB", "#0D9488", "#D97706", "#7C3AED", "#DC2626"]
STATUS = {"allocated": "#15803D", "pending": "#D97706", "rejected": "#DC2626", "cancelled": "#64748B"}


def link(index):
    """Draw the navigation link at index in NAV. Returns None."""
    path, label, icon = NAV[index]
    from streamlit.errors import StreamlitPageNotFoundError
    try:
        st.page_link(path, label=label, icon=f":material/{icon}:", width="stretch")
    except StreamlitPageNotFoundError:
        # Standalone page entrypoints have no multipage registry.
        st.caption(label)


def header(index, title):
    """Set up the page at index with its title, database and shared sidebar. Returns None."""
    st.set_page_config(page_title=f"{title} | CampusIQ", page_icon=":material/school:", layout="wide")
    db.initialize_database()
    with st.sidebar:
        st.header(":material/school: CampusIQ")
        st.caption("Intelligent Campus Resource Management System")
        st.divider()
        for i in range(len(NAV)):
            link(i)
        st.divider()
    if os.getenv("CAMPUSIQ_DEMO") == "1" and db.DB_PATH.name == "demo.db":
        st.info("Demo workspace / temporary records and simulated Gemini responses in initial examples")
    st.title(title)


def connection(events):
    """Show configuration and the latest recorded Gemini success from events. Returns None."""
    verified = latest_success(events)
    st.caption(configuration_status())
    st.caption(f"Last recorded Gemini success: {verified} UTC" if verified else
               "No successful Gemini response recorded in this database.")


def source_badge(source):
    """Draw a badge for the recorded source or fallback reason. Returns None."""
    if source.startswith("gemini:"):
        st.badge("Gemini / " + source.split(":", 1)[1], color="blue")
    elif source.startswith("fallback:"):
        st.badge("Rule-based fallback / " + source.split(":", 1)[1].replace("_", " "), color="orange")
    else:
        st.badge(source, color="gray")


def rate(value):
    """Return value as a percentage string or N/A when the rate is undefined."""
    return "N/A" if value is None else f"{value:.1f}%"


def chart(title, counts, kind="bar", unit="Count", key=None):
    """Draw counts with a title, chart kind and axis unit. An optional key identifies the
    widget. Returns None."""
    with st.container(border=True):
        st.subheader(title)
        # Handle an empty selection before asking Plotly to draw a chart.
        if not counts or not any(counts.values()):
            st.caption("No matching activity yet.")
            return
        labels, values = list(counts), list(counts.values())
        if kind == "pie":
            fig = px.pie(names=labels, values=values, hole=.62, color=labels,
                         color_discrete_map=STATUS, color_discrete_sequence=COLORS)
            fig.update_traces(textinfo="value", textposition="inside")
            fig.update_layout(legend=dict(orientation="h", y=-.1))
        elif kind == "line":
            fig = px.line(x=labels, y=values, markers=True, color_discrete_sequence=COLORS)
        else:
            fig = px.bar(x=labels, y=values, color_discrete_sequence=COLORS, text_auto=True)
            fig.update_xaxes(type="category")
        fig.update_layout(height=310, margin=dict(t=12, b=16, l=12, r=12),
                          xaxis_title=None, yaxis_title=unit)
        st.plotly_chart(fig, key=key or title, config={"displayModeBar": False})


def booking_table(rows):
    """Display selected fields from booking rows in a compact table. Returns None."""
    st.dataframe([{"ID": b["id"], "Status": b["status"].title(), "Requester": b["requester"],
                   "Resource type": b["required_type"], "Date": b["booking_date"],
                   "Start": b["start_time"][:5], "End": b["end_time"][:5],
                   "Priority": b["priority"]} for b in rows], hide_index=True, width="stretch")


def snapshot():
    """Return rooms, bookings and activity from one consistent read of the campus database."""
    with db.connect() as c:
        # Keep all three reads at the same point in time while other users book rooms.
        c.execute("BEGIN")
        return db.get_resources(c), db.get_bookings(c), [dict(e) for e in db.get_activity(c)]

