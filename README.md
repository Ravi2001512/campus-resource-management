# CampusIQ

CampusIQ is a Streamlit application that uses three cooperating agents to match campus room requests with available spaces. It checks capacity, equipment, and scheduling conflicts before allocating a room.

**EEI6320 Intelligent Systems and Agent Technology | Phase 6**

## Features

- Manage lecture halls, computer labs, meeting rooms, and auditoriums.
- Submit booking requests, review alternatives, and track booking history.
- Monitor room utilization, booking outcomes, and agent activity.

## Quick start

With Python 3.14 installed, run these commands in PowerShell from the project root.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m database.seed
python -m streamlit run app.py
```

Open [CampusIQ](http://localhost:8501) in your browser. Press Ctrl+C to stop the server.

The app stores data in SQLite at `data/campus.db`. Skip `python -m database.seed` to start without the ten sample rooms.

## Optional Gemini integration

Rule-based booking works without an API key. To enable Gemini, set `GEMINI_API_KEY` in a local `.env` file using `.env.example` as a template, then restart Streamlit.

## Tests

```powershell
python -m pytest -q
```
