# CampusIQ

Intelligent Campus Resource Management System

EEI6320 Intelligent Systems and Agent Technology | Phase 6

## Run from campus-resource-management in PowerShell

Use the project .venv (Python 3.14.2). For a fresh checkout only, run
`py -3.14 -m venv .venv` and install requirements after activation.

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip check
python -m database.seed
python -m streamlit run app.py
```

Open http://localhost:8501 and stop with Ctrl+C. If activation is unavailable,
replace python with `.\.venv\Scripts\python.exe`. Skip the seed command for
an empty installation. It adds four lecture halls, three computer laboratories,
two meeting rooms and one auditorium. Stable seed keys protect edited samples.
Matching names are skipped and existing records are never overwritten.

## Resource management

The overview reports total, active and inactive resources, total bookings,
allocated bookings and pending requests. The category chart splits inventory
by status. Under Resources, filter by name, type, minimum capacity and status.
Add resources with unique names, a location, type, positive whole-number
capacity and optional equipment. Select or enter equipment names. Use Edit
resource to change details or toggle availability while preserving history.

## SQLite architecture

The overview, resource page and seed command initialize data/campus.db.
The generated database is ignored by Git. database/schema.sql defines strict
tables. Use database.db.connect() as a context manager for every operation.
It enables foreign keys per connection, commits on success, rolls back on
exceptions and closes the connection. Pass the connection to the operations
in database/db.py. Equipment lists are stored as JSON arrays.

| Table | Contents |
| --- | --- |
| resources | ID, unique name (SQLite NOCASE), category (type), location, capacity, equipment, active flag, UTC creation time, optional seed key |
| bookings | ID, requester, role, purpose, required type, capacity and equipment, local date and times, positive integer priority, optional resource ID, status, decision reason, UTC creation time |
| agent_activity | ID, optional booking ID, sender, receiver, message type, content and UTC timestamp |

One resource can have many bookings. One booking can have many activity
entries. Foreign keys restrict deletion of referenced records. Indexes cover
inventory filters, booking status, resource slots and activity by booking.

Booking requests begin pending. Status can be pending, allocated, rejected
or cancelled. Allocated records require a resource. Slots use one local date
and whole seconds. has_overlap checks allocated slots on that resource and
date where existing start < requested end and existing end > requested start.
Adjacent slots are allowed. The coordinator checks suitability and conflicts under BEGIN IMMEDIATE and commits the decision before any explanation call.

## Migration

Back up populated databases before upgrading. Initialization recognizes the
Phase 1 tables and rebuilds them in one transaction, setting user_version to 2.
IDs, relationships, messages and existing timestamps are retained. Missing
capacities and priority default to 1, equipment to empty, role and receiver
to Unknown, and new creation timestamps to migration time. Review legacy
capacities before booking. Incompatible rows (such as duplicate names or
overnight slots) abort migration and leave the original tables intact.

## Tests

```powershell
python -m pytest -q
```

Tests use temporary SQLite files. They cover migration and rollback, inventory,
seed repeatability, booking boundaries, foreign keys, activity persistence,
Streamlit page execution and resource form interactions.

## Gemini and the three agents

Google lists [Gemini 3.5 Flash-Lite](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite)
as stable. The only accepted GEMINI_MODEL is gemini-3.5-flash-lite. Public
listing does not guarantee access for your key, region, billing tier or quota.

For a fresh checkout run this from the project root before launching Streamlit.

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set GEMINI_API_KEY privately in the ignored .env or in the server environment.
Keep the template blank. Never put a key in a prompt, source file, commit,
screenshot or activity log. Environment variables override the local file,
which python-dotenv reads without interpolation. No key is needed for tests
or rule-based operation. Restart Streamlit after changing configuration.

1. Open Booking Request and describe the event, for example "A computer lab
   for a tutorial with 24 students and a projector". Analyze sends the text
   and available inventory labels to Google when configured. Omit personal
   information. The Request Analysis Agent suggests type, capacity, equipment
   and an event class with a priority rationale. Review and correct every field,
   enter the local date and times, then confirm. Unconfirmed suggestions are
   session-only. The confirmed request and analysis source are recorded together.
2. In Booking History choose Process next request to handle one
   pending request. The local policy in core/decision_engine.py uses the
   confirmed event type (Exam 3, Teaching 2, Other 1), then lowest booking ID.
   This local demonstration trusts the reviewer and has no role authentication.
3. The Request Analysis Agent sends the queued booking through the synchronous
   message bus to Availability. It checks active status, exact type, minimum
   capacity, every required equipment item and time conflicts. It sends matching
   resources to Resource Allocation. The highest weighted score wins, then smaller capacity and lower
   lowest resource ID. No suitable room means rejection.
4. Resource Allocation commits the binding reason locally. Gemini receives
   only the decision, resource ID and reason (which may include a room name)
   for a supplementary explanation. View the source and messages in Agent
   Activity. Free text can be inaccurate. The recorded status and local
   reason remain authoritative.

services/gemini_service.py uses the official google-genai client, one attempt
and a 10-second HTTP timeout per call. Pydantic validates strict JSON, required
fields, ranges and enums. Inventory labels and returned status and ID are
checked against local data. No alternative model is used. Missing credentials,
model mismatches, provider errors, timeouts and invalid output use keyword
extraction or the deterministic decision reason. Keyword extraction recognizes
inventory labels and common participant counts and can miss paraphrases.

Activity types gemini:gemini-3.5-flash-lite and fallback:<reason> identify the
source of analysis and explanation. rules:decision is the binding decision.
The Phase 3 tests mock the SDK and use temporary SQLite databases. They do
not measure live availability, latency, response quality or API charges.

## Phase 4 / Hybrid allocation

The three agents exchange messages in process. Gemini suggests structured
requirements and supplementary explanations. Users confirm the inputs.
Python and SQLite control eligibility, ordering, scores and final decisions.
Booking History shows the queue, rankings, rejection reasons and alternatives.
Agent Activity shows recorded calls in sequence, including the complete
rules:decision JSON. No schema changes or historical score backfill are needed.

### Scoring

Configure DEFAULT in core/decision_engine.py or pass a Policy to the
coordinator. Only active rooms of the requested type with sufficient seats,
all required equipment and an available in-hours slot are scored. Existing
allocated slots block overlaps. A booking ending exactly at the requested
start is compatible.

| Component | Formula on a 0 to 100 scale | Default weight |
| --- | --- | --- |
| Capacity | 100 x requested seats / available seats | 50% |
| Equipment | 100 / (1 + 0.1 x count of extra equipment types) | 30% |
| Time | 100 x free operating seconds / daily operating seconds | 20% |

The total is the weighted sum divided by the sum of weights, rounded to
four decimal places. Displayed components are rounded independently.
The capacity term favors smaller sufficient rooms. The equipment term
preserves specialized rooms for requests that need their equipment.
The time term balances daily use, counting the union of existing allocated
periods inside campus hours. It is shared by every free slot for that room
on that date. Equal extra equipment counts or equal daily loads produce
identical scores for those terms. With both tied, the smallest sufficient
room wins. Otherwise a larger room can win overall. Equal totals favor
smaller capacity and then lower resource ID.

### Queue, transactions and alternatives

Process all pending requests runs at most the initial queue length. Each
iteration selects the current highest priority pending request, breaking
ties by ascending booking ID. Each decision has its own BEGIN IMMEDIATE
transaction. It reads allocated intervals after obtaining the write lock,
checks candidates, updates status and writes messages and the decision
together. An exception rolls back that request. Earlier committed decisions
survive. No confirmed booking is displaced. Gemini runs after commit, so
an interrupted explanation can leave a valid decision without extra prose.
The coordinator is the scheduling entry point. Direct low-level status
updates check transitions and overlap but do not enforce all eligibility criteria.

For the requested date, recommendations first list other eligible rooms
at the exact time, then slots on a 30-minute grid starting at 08:00 and
ending by 20:00. Rank changed slots by absolute start-time shift, then
score, capacity, ID and earlier start. Keep the original duration and show
at most three options. Allocated requests show alternatives for comparison
only. Rejected requests can be confirmed explicitly once the queue clears.
Confirmation rechecks the stored choice under a new write lock, updates the
same booking and keeps the original request in its audit trail. If another
user takes that slot, select a different option. Recommendations are
snapshots, not reservations. There is no cross-day search or named room
preference. Any eligible same-time room can satisfy the original request.

### Offline demonstration

Run from the project root with the virtual environment active.

```powershell
python demo_phase4.py
python -m pip check
python -m pytest -q
```

The demo creates and removes a temporary database, simulates an API timeout
and prints scores, exclusions, priority conflict outcomes, alternatives,
a request without any match and concurrent worker outcomes. It does not
use campus.db or send API requests. For 25 seats, the 30-seat room scores
91.6667 and the 60-seat room with one occupied hour scores 69.1667.

## Phase 5 / CampusIQ walkthrough

Use the sidebar to navigate. On small screens, open it with the upper-left
control. Swipe across wide tables for additional fields.

| Page | Workflow | Captured in Chrome |
| --- | --- | --- |
| Overview | Check inventory, outcomes, recent requests, utilization today and recorded Gemini success. | [Desktop](docs/screenshots/0-full.png) / [Mobile](docs/screenshots/0-390.png) |
| Resources | Filter by name, category, seats and status. Add, edit or deactivate a room. | [Desktop](docs/screenshots/1-full.png) / [Mobile](docs/screenshots/1-390.png) |
| Booking request | Describe the event, analyze, check the suggestion, enter details and confirm once. | [Desktop](docs/screenshots/2-full.png) / [Mobile](docs/screenshots/2-390.png) |
| Booking history | Process the queue, search or filter, inspect scores and confirm a rechecked alternative. | [Desktop](docs/screenshots/3-full.png) / [Mobile](docs/screenshots/3-390.png) |
| Agent activity | Filter the timeline by booking, sender, receiver or message type. Expand decision payloads. | [Desktop](docs/screenshots/4-full.png) / [Mobile](docs/screenshots/4-390.png) |
| Analytics | Select an inclusive booking-date range for demand, outcomes, usage and utilization. | [Desktop](docs/screenshots/5-full.png) / [Mobile](docs/screenshots/5-390.png) |

These are captures of the isolated demo. The mobile images show the first
viewport at 390 x 844. The desktop links show expanded page heights at
1440 pixels wide. The same directory also contains 1440 x 960 views.
Some labels may change slightly between captures and the current build.

### Isolated classroom demo

From the project root with the project environment activated, run
`python demo_ui.py` and open http://127.0.0.1:18547. Each launch uses a
temporary SQLite database. Stop with Ctrl+C. Run `python demo_ui.py --check`
for a noninteractive fixture check and `python demo_phase4.py` for all
eleven allocation scenarios, including missing equipment and concurrency.

1. Inspect the allocated exam and rejected club request for the same room.
   Compare the tutorial candidates and the rejection for 800 seats.
2. Open Agent activity and expand the recorded allocation messages. Seed
   extraction uses simulated SDK responses and is marked simulation:extraction.
   Explanation fallback is intentional. The default demo makes no API calls.
3. Process the pending team review. Select the rejected club booking, review
   its alternatives and confirm one. Check the updated analytics.
4. Try a new request. For live Gemini extraction in this temporary workspace,
   explicitly start with `python demo_ui.py --live` instead. Configured
   credentials are used for new interactions only. This may incur charges.
   Use synthetic text. Check the result badge and recorded source after
   submission. Initial samples remain simulated in both modes.

### Metric definitions and limits

- Overview uses all bookings. Analytics uses the booking date, including both
  endpoints, rather than the creation date. Total includes every status.
  Pending, allocated, rejected and cancelled counts use current status.
  Success = 100 x allocated / (allocated + rejected). Rejection replaces
  the numerator with rejected. With no decisions the rates show N/A.
- Booking trends count records by scheduled date with observations. Priority
  distribution counts requests per priority. Most booked counts allocated
  bookings per room and displays up to ten. Category distribution counts
  all current resources, including inactive ones.
- Utilization per room = 100 x occupied seconds / (inclusive calendar days
  x configured daily operating seconds). Count only allocated slots clipped
  to campus hours. Merge overlapping intervals before summing. Overview
  uses the local calendar day. Historical active periods, holidays and
  changing opening hours are unavailable, so every day uses the current
  policy for every room.
- Agent count is the number of defined agent roles. Overview counts sent
  messages and the timeline counts sent or received messages per agent,
  counting self-messages once. No heartbeat is inferred. AI usage counts
  gemini: and fallback: events for bookings in the selected date range.
  A booking may have multiple results. Simulations and unsaved analyses
  are excluded. These counts do not measure API billing.
- Configured means the expected model and a nonempty key are present. Last
  recorded success is the most recent persisted Gemini result timestamp
  (UTC), not a current connectivity test or the time of an unsaved analysis.
- Form revisions guard against resubmitting the same reviewed form during
  reruns. Independent submissions in separate tabs remain possible.
  Run `python -m pytest -q` to exercise all screens with temporary databases.


## Phase 6 / Final local verification

From campus-resource-management use the existing environment. Use the
same synthetic inputs as the walkthrough above for a classroom presentation.

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip check
python -m pytest -q
python demo_phase4.py
python demo_ui.py --check
python benchmark_system.py
python -m streamlit run app.py
```

Stop the normal server with Ctrl+C. Use `python demo_ui.py` for the isolated
offline workspace or `python demo_ui.py --live` for optional live interactions.
The benchmark replaces docs/performance_results.csv with a fresh local run.
Archive the existing CSV first if preserving the original evaluation timings.
It uses 27 temporary SQLite batches and excludes network latency.

See [Phase 6 verification](docs/final_verification.md) for the evidence index.
This is a trusted local prototype. No role verification prevents a user from
selecting exam priority. Use synthetic descriptions and restrict access.
In the final live check teaching and explanation succeeded, while two exam
attempts used fallback. Verify the displayed source before attributing a
decision explanation or suggestion to Gemini.

## Studying this version

Read the [worked booking trace](docs/CODE_EXPLANATION.md), [53 viva questions](docs/VIVA_CODE_GUIDE.md) and [refactor checks](docs/REFACTOR_VERIFICATION.md). The academic report and original screenshots describe Phase 6. Its timings are preserved in docs/phase6_performance_results.csv.
