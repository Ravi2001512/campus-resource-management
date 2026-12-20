# Deliver messages directly between Python agents in the same scheduling transaction.
from core.decision_engine import DEFAULT
from database.db import save_activity


class MessageBus:
    """Create a router with a shared database connection, named handlers and scheduling
    policy."""

    def __init__(self, connection, handlers, policy=DEFAULT):
        """Store the connection, receiver functions and policy for this booking process.
        Returns None."""
        self.policy = policy
        self.connection = connection
        self.handlers = handlers

    def send(self, sender, receiver, kind, booking, message, **payload):
        """Log sender, receiver, kind and message under the booking ID. Forward the booking
        and extra payload through the bus and return the receiver's result."""
        # The booking ID ties this handoff to the other messages for the same request.
        save_activity(self.connection, booking["id"], sender, receiver, kind, message)
        # A failed delivery raises an error so the coordinator rolls back the log too.
        handler = self.handlers[receiver]
        return handler(self, booking, **payload)

