# Manage rooms with Streamlit forms and show filtered inventory in a pandas table.
import sqlite3
from collections import Counter

import pandas as pd
import streamlit as st

from database import db
from database.seed import SAMPLES

from ui.common import header

header(1, "Resources")
with db.connect() as connection:
    rows = db.get_resources(connection)

if notice := st.session_state.pop("notice", None):
    st.success(notice)

active = sum(r["active"] for r in rows)
a, b, c = st.columns(3)
a.metric("Total resources", len(rows), border=True)
b.metric("Active", active, border=True)
c.metric("Inactive", len(rows) - active, border=True)
# Keep sample choices alongside labels added by users.
types = sorted({s[2] for s in SAMPLES} | {r["category"] for r in rows})
items = sorted({x for s in SAMPLES for x in s[-1]} | {x for r in rows for x in r["equipment"]})


def save(action, message, *args):
    """Run action with a database connection and args. Show message on success. Returns None."""
    try:
        with db.connect() as connection:
            action(connection, *args)
    # Translate database constraints into a message the user can act on.
    except sqlite3.IntegrityError as exc:
        st.error("That resource name is already in use." if "resources.name" in str(exc)
                 else "Check the resource details and try again.")
    except (ValueError, LookupError, sqlite3.Error) as exc:
        st.error(str(exc))
    else:
        st.session_state.notice = message
        st.rerun()


def editor(row=None):
    """Draw the form for an existing row or a new room when row is missing. Returns None."""
    data = row or {}
    # A different form key for each room keeps edits separate.
    with st.form(f"resource-{data.get('id', 'new')}", clear_on_submit=False):
        first, second = st.columns(2)
        name = first.text_input("Resource name", data.get("name", ""))
        category = second.selectbox("Resource type", types,
                                    index=types.index(data["category"]) if row else None,
                                    accept_new_options=True)
        location = first.text_input("Location", data.get("location", ""))
        capacity = second.number_input("Capacity", 1, value=data.get("capacity", 1), step=1)
        equipment = st.multiselect("Equipment", items, default=data.get("equipment", []),
                                   accept_new_options=True)
        if st.form_submit_button("Save changes" if row else "Add resource", type="primary"):
            fields = (name, category or "", location, capacity, equipment)
            if row:
                save(db.update_resource, "Resource updated.", row["id"], *fields)
            else:
                save(db.create_resource, "Resource added.", *fields)


inventory, add, edit = st.tabs(["Inventory", "Add resource", "Edit resource"])
with inventory:
    st.caption("Choose a type or combine filters to narrow the inventory.")
    a, b, c, d = st.columns(4)
    query = a.text_input("Search by name").strip().casefold()
    category = b.selectbox("Type", types, index=None, placeholder="All types")
    minimum = c.number_input("Minimum capacity", 0, step=1)
    status = d.selectbox("Status", ["All", "Active", "Inactive"])
    visible = []
    for r in rows:
        state = "Active" if r["active"] else "Inactive"
        if (query in r["name"].casefold() and category in (None, r["category"])
                and r["capacity"] >= minimum and status in ("All", state)):
            visible.append({"ID": r["id"], "Name": r["name"], "Type": r["category"],
                            "Capacity": r["capacity"], "Location": r["location"],
                            "Equipment": ", ".join(r["equipment"]), "Status": state})
    st.caption(f"Showing {len(visible)} of {len(rows)} resources")
    if visible:
        with st.container(horizontal=True):
            for label, count in Counter(r["Type"] for r in visible).items():
                st.badge(f"{label} / {count}", color="blue")
        st.dataframe(pd.DataFrame(visible), hide_index=True, width="stretch")
    else:
        st.info("No matching resources. Check the filters or add a resource.")
with add:
    editor()
with edit:
    if rows:
        by_id = {r["id"]: r for r in rows}
        selected = st.selectbox("Select resource", list(by_id),
                                format_func=lambda key: by_id[key]["name"])
        row = by_id[selected]
        st.badge("Active" if row["active"] else "Inactive", color="green" if row["active"] else "gray")
        st.caption("Deactivation preserves booking history and excludes the room from future allocations.")
        label = "Deactivate" if row["active"] else "Activate"
        if st.button(f"{label} resource", key=f"toggle-{selected}"):
            save(db.set_resource_active, f"Resource {label.lower()}d.", selected, not row["active"])
        editor(row)
    else:
        st.info("Add a resource before editing.")
