# Launch an isolated Streamlit demonstration with simulated initial Gemini responses.
from datetime import date, timedelta
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from agents import request_agent
from core.coordinator import process_all
from database import db
from database.seed import seed
from services import gemini_service as service


def populate():
    """Seed the configured demo database and create example outcomes and a pending request.
    Returns None."""
    seed(db.DB_PATH)
    with db.connect() as c:
        resources = db.get_resources(c)
        for event, kind, size, day in [
            ("Club meeting", "Other", 120, 0), ("Exam", "Exam", 120, 0),
            ("Tutorial", "Teaching", 45, 1), ("Workshop", "Other", 800, 2)
        ]:
            text = f"{event} in a lecture hall for {size} students with a projector and microphone"
            items = ["Projector", "Microphone"] if day == 0 else ["Projector"]
            text = text if day == 0 else text.removesuffix(" and microphone")
            response = dict(category="Lecture Hall", equipment=items, capacity=size,
                            purpose_type=kind, reasoning=f"Demonstration classification: {kind}.")
            with patch.object(service, "_configuration", return_value=(service.MODEL, "demo")), patch(
                    "google.genai.Client") as client:
                client.return_value.__enter__.return_value.models.generate_content.return_value = (
                    SimpleNamespace(text=json.dumps(response)))
                analysis, source = request_agent.analyze(text, resources)
                assert source.startswith("gemini:")
            request_agent.submit(c, requester="Demo user", role="Staff", purpose=text,
                category=analysis.category, capacity=analysis.capacity, equipment=analysis.equipment,
                day=date.today()+timedelta(days=day), start="10:00", end="11:00",
                purpose_type=analysis.purpose_type, source="simulation:extraction", reasoning=analysis.reasoning)
    # Force local explanations so the initial results can be reproduced offline.
    with patch.object(service, "_configuration", return_value=(service.MODEL, None)):
        results = process_all()
    assert [r["status"] for r in results] == ["allocated", "allocated", "rejected", "rejected"]
    with db.connect() as c:
        db.create_booking(c, "Demo student", "Student", "Team review", "Meeting Room",
                          8, date.today(), "13:00", "14:00", priority=1)


if __name__ == "__main__":
    from streamlit.web import cli

    with TemporaryDirectory(dir=Path(__file__).resolve().parent) as folder:
        db.DB_PATH = Path(folder) / "demo.db"
        os.environ["CAMPUSIQ_DEMO"] = "1"
        # Keep interactive requests offline unless the presenter explicitly enables live calls.
        if "--live" not in sys.argv:
            service.ENV = Path(folder) / ".env"
            os.environ.update(GEMINI_API_KEY="", GEMINI_MODEL=service.MODEL)
        populate()
        print("Demo ready: simulated extraction, allocation, conflict, alternatives and fallback.", flush=True)
        if "--check" not in sys.argv:
            sys.argv = ["streamlit", "run", "app.py", "--server.address=127.0.0.1",
                        "--server.port=18547", "--server.headless=true"]
            cli.main()
