**Architecture and Design** for  **IT Helpdesk Triage Assistant (Group 164)** so it matches core fields (`device_details`, `symptoms`, `tried_fixes`, `diagnostic_results`, `priority`) and satisfies the rubric requirements for architecture diagrams, data flow, state management, module interfaces, technology choices, and a 4-member split.

---

### 1. High-Level Architecture & Component Overview

For Phase I, let's keep the architecture modular and single-workflow—focused on state tracking, rule/model-assisted extraction, mock diagnostics, confirmation gating, and mock ticket persistence without multi-agent overhead or unimplemented Phase II features.

```text
[User (CLI / Web UI / API)]
           │
           ▼
┌─────────────────────────────────────────┐
│        1. Conversation & State          │
│  • Session store (turn history)         │
│  • Structured slots:                    │
│      - device_details                   │
│      - symptoms                         │
│      - tried_fixes                      │
│      - diagnostic_results               │
│      - priority (P1-P4)                 │
│      - awaiting_confirmation            │
└───────────────────┬─────────────────────┘
                    │
                    ▼
┌─────────────────────────────────────────┐
│    2. Triage, Extraction & Policy       │
│  • Scope & intent check (IT vs out-of-   │
│    scope / ambiguous / correction)      │
│  • Slot extractor & correction applier  │
│  • Priority & confirmation policy       │
└─────────┬────────────────────┬──────────┘
          │                    │
          ▼                    ▼
┌───────────────────┐  ┌───────────────────┐
│ 3. Mock Services  │  │ 4. Response &     │
│  • Diagnostic     │  │    Summary Gen    │
│    runner (with   │  │  • Missing-info   │
│    simulated      │  │    prompts        │
│    errors)        │  │  • Diagnostic/    │
│  • Mock ticket    │  │    error replies  │
│    store (create/ │  │  • Confirmation   │
│    read/list)     │  │    & ticket ID    │
└───────────────────┘  └───────────────────┘

```

---

### 2. User-to-Response Pipeline & Data Flow

1. **Input & Scope Guard:** Receives the user message and session ID; checks whether the request is in-scope IT helpdesk triage, a confirmation/correction reply, ambiguous, or out-of-scope.
2. **State & Correction Update:** Updates `tried_fixes`, applies mid-conversation corrections (overwriting changed slots and flagging dependent diagnostics or priority for re-evaluation), and extracts new `device_details` or `symptoms`.
3. **Validation & Diagnostic Execution:** Checks whether minimum required details are present. If ready and not yet run (or invalidated by a correction), invokes the mock diagnostic service—filtering out any recommendations already in `tried_fixes` and capturing any simulated service errors without fabricating readings.
4. **Priority Assignment & Confirmation Gate:** Computes initial `priority` (`P1`–`P4`) from symptom severity/impact and diagnostic/context signals, displays a structured summary, and asks for explicit user confirmation before writing a ticket.
5. **Mock Ticket Creation & Response:** On user confirmation, writes the record to the mock ticket store, generates a ticket ID, and returns a final summary.

---

### 3. Dialogue State & Module Interfaces

#### Session State Schema (`TriageSessionState`)

* `session_id`: Unique identifier for the conversation
* `turn_count`: Number of user turns processed
* `scope_status`: `in_scope`, `ambiguous`, or `out_of_scope`
* `device_details`: Device model, OS, network/location, or asset info
* `symptoms`: Reported problem behavior and impact/urgency cues
* `tried_fixes`: Deduplicated list of fixes already attempted by the user or suggested earlier
* `diagnostic_results`: Outputs, status, or error/timeout records from mock diagnostic runs
* `priority`: Assigned ticket priority (`P1`, `P2`, `P3`, or `P4`)
* `awaiting_confirmation`: Boolean indicating whether a ticket summary is pending user approval
* `created_ticket_id`: Ticket ID returned after mock creation (or `None` prior to confirmation)

#### Key Module Interfaces

* `extract_and_update_state(state, user_message)` → Returns updated `TriageSessionState` and a list of changed/corrected fields.
* `run_mock_diagnostics(state)` → Runs relevant mock checks based on `device_details` and `symptoms`, respecting `tried_fixes` and returning structured diagnostic results or error metadata.
* `compute_priority(state)` → Evaluates deterministic rules over `symptoms`, `device_details`, and `diagnostic_results` to assign `P1`–`P4`.
* `create_mock_ticket(state)` → Persists a ticket record after `awaiting_confirmation` is confirmed and returns the generated ticket ID and record.
* `generate_response(state, events)` → Formats targeted follow-up questions, diagnostic/error updates, confirmation prompts, or final ticket confirmations.

---

### 4. Technology Decisions & Trade-Offs

| Component | Choice | Rationale & Trade-Offs |
| --- | --- | --- |
| **Language & Runtime** | Python 3.11.18 | Fast prototyping, clear typing/dataclasses, easy local execution and unit/integration testing. |
| **State & Triage Logic** | Explicit typed state + deterministic rules (optionally paired with a lightweight classifier/LLM extractor) | Predictable state transitions, easy debugging of mid-conversation corrections and `P1`–`P4` rules, and full control over confirmation gating; rule/pattern logic is deterministic though less flexible on phrasing than an LLM if used alone. |
| **Mock Diagnostics & Ticket Store** | In-memory / JSON-backed mock services with fault injection | Zero external credentials or PII risk, reproducible test runs, and easy simulation of diagnostic timeouts/errors; lacks live ITSM integration by design in Phase I. |
| **Interface Layer** | Simple CLI and/or lightweight web UI (e.g., Streamlit or FastAPI/CLI) | Easy to start via a single command in a `README`, inspect transcripts, and record screen demos; UI polish is secondary to core dialogue reliability. |

---

### 5. Suggested 4-Member Ownership Split (for D5 & GitHub/Video)

| Member | Owned Module / Area | Key Responsibilities |
| --- | --- | --- |
| **Member 1** | Dialogue State & Correction Engine | `TriageSessionState`, multi-detail extraction, mid-conversation slot updates, and `tried_fixes` tracking |
| **Member 2** | Triage, Scope & Priority Policy | Out-of-scope/ambiguity handling, diagnostic trigger rules, and `P1`–`P4` priority logic |
| **Member 3** | Mock Diagnostics & Ticket Backend | Mock diagnostic checks, simulated failure/error handling, confirmation gate, and mock ticket store |
| **Member 4** | Interface, Runner & Test Suite | Entrypoint/UI/CLI, transcript runner, functional + negative/edge test suite, and reproducibility setup |

---
