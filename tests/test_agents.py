# Check that all three agents and their shared modules can load together.
from agents import allocation_agent, availability_agent, request_agent
from core import coordinator, decision_engine, message_bus


def test_scaffold_imports():
    """Check that importing every agent and core module succeeds. Returns None on success."""
    # An import failure prevents this check from running and alerts pytest.
    assert all((allocation_agent, availability_agent, request_agent,
                coordinator, decision_engine, message_bus))
