-- Store one row per room. STRICT checks column types and CHECK limits allowed values.
CREATE TABLE resources (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK(name = trim(name) AND name <> ''),
    category TEXT NOT NULL CHECK(trim(category) <> ''),
    location TEXT NOT NULL CHECK(trim(location) <> ''),
    capacity INTEGER NOT NULL CHECK(capacity > 0),
    equipment TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(equipment) AND json_type(equipment)='array'),
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    seed_key TEXT UNIQUE
) STRICT;

-- Keep requests pending until allocation. A foreign key links the chosen room to its booking.
CREATE TABLE bookings (
    id INTEGER PRIMARY KEY,
    requester TEXT NOT NULL CHECK(trim(requester) <> ''),
    requester_role TEXT NOT NULL CHECK(trim(requester_role) <> ''),
    purpose TEXT NOT NULL CHECK(trim(purpose) <> ''),
    required_type TEXT NOT NULL CHECK(trim(required_type) <> ''),
    required_capacity INTEGER NOT NULL CHECK(required_capacity > 0),
    required_equipment TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(required_equipment) AND json_type(required_equipment)='array'),
    booking_date TEXT NOT NULL CHECK(date(booking_date,'+0 days') IS booking_date),
    start_time TEXT NOT NULL CHECK(time(start_time) IS start_time AND start_time < '24:00:00'),
    end_time TEXT NOT NULL CHECK(time(end_time) IS end_time AND end_time < '24:00:00' AND end_time > start_time),
    priority INTEGER NOT NULL DEFAULT 1 CHECK(priority > 0),
    resource_id INTEGER REFERENCES resources(id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','allocated','rejected','cancelled')),
    decision_reason TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK(status <> 'allocated' OR resource_id IS NOT NULL)
) STRICT;

-- Link messages to booking IDs so the history page can reconstruct the decision.
CREATE TABLE agent_activity (
    id INTEGER PRIMARY KEY,
    booking_id INTEGER REFERENCES bookings(id) ON DELETE RESTRICT,
    sender_agent TEXT NOT NULL CHECK(trim(sender_agent) <> ''),
    receiver_agent TEXT NOT NULL CHECK(trim(receiver_agent) <> ''),
    message_type TEXT NOT NULL CHECK(trim(message_type) <> ''),
    message TEXT NOT NULL CHECK(trim(message) <> ''),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
) STRICT;

-- Indexes help SQLite find booked slots and related records without scanning every row.
CREATE INDEX booking_slots ON bookings(resource_id, status, booking_date, start_time, end_time);
CREATE INDEX booking_status ON bookings(status);
CREATE INDEX activity_booking ON agent_activity(booking_id, created_at);
CREATE INDEX inventory_filter ON resources(category, active, capacity);
