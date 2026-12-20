# Check seat counts at booking boundaries and when rooms are closed.
from datetime import datetime

from ui.data import available_seats


def test_whole_room_availability():
    """Check whole-room reservations, inactive rooms, dates and pending requests. Returns
    None on success."""
    rooms = [dict(id=1, capacity=80, active=True), dict(id=2, capacity=20, active=False)]
    slot = dict(resource_id=1, booking_date="2026-12-18", start_time="09:00:00",
                end_time="10:00:00", status="allocated", required_capacity=40)

    def check(hour, booking=slot):
        """Return seat counts at the given hour with the supplied booking or the sample slot."""
        return available_seats(rooms, [booking], datetime(2026, 12, 18, hour))

    # A reservation blocks the whole room at its start and releases it at its end.
    assert check(8) == {1: 80, 2: 0}
    assert check(9)[1] == 0
    assert check(10)[1] == 80
    assert check(20)[1] == 0
    assert check(9, dict(slot, status="pending"))[1] == 80
    assert check(9, dict(slot, booking_date="2026-12-19"))[1] == 80
