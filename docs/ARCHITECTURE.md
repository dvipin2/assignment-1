# D2 - Architecture and Design

The diagrams below describe the code in `helpdesk/` exactly: every box is a real module or class.

## 1. High-level architecture

```mermaid
flowchart LR
    U([Employee]) -->|message| IF["Interface<br/>cli.py / api.py (FastAPI)"]
    IF -->|session_id, text| DM["Dialogue Manager<br/>dialogue.py"]
    DM -->|text, state| NLU["NLU<br/>nlu.py RuleExtractor<br/>llm_nlu.py GroqExtractor (optional)"]
    NLU -->|NLUResult: intents + slots| DM
    DM <-->|read / update| ST[("Dialogue State<br/>state.py TriageState")]
    DM -->|state| POL["Triage Policy<br/>policy.py + rules.json, fixes.json"]
    POL -->|missing slots, checks,<br/>next fix, priority| DM
    DM -->|lookup / run / create| SVC["Mock Services<br/>services.py"]
    SVC --> AR[("Asset registry<br/>assets.json")]
    SVC --> DG[("Diagnostics<br/>diagnostics.json")]
    SVC --> TK[("Ticket store<br/>runtime/tickets.json")]
    DM -->|state + results| RG["Response Generation<br/>responses.py templates"]
    RG -->|reply| IF --> U
    NLU -. optional HTTPS .-> GQ[(Groq API<br/>gpt-oss-20b)]
```

**Notes on the diagram**
- The LLM (dotted) is optional and only *extracts* information. Priority, the confirmation step, tool calls and reply text are deterministic code, so the assistant cannot invent a ticket ID or a diagnostic reading.
- All back ends are mocks driven by JSON files, so there are no credentials or PII. Fault injection comes from `HELPDESK_FAULTS`.

## 2. Component diagram (module interfaces)

```mermaid
classDiagram
    class DialogueManager {
      +start_session(employee_id, session_id) TriageState
      +handle(session_id, text) Reply
      -_turn(state, text) str
      -_apply(state, nlu, parts) list~str~
      -_resolve_device_choice(...) bool
      -_evaluate(state, parts) str
      -_create_ticket(state) str
    }
    class RuleExtractor {
      +parse(text, state) NLUResult
    }
    class GroqExtractor {
      +parse(text, state) NLUResult
    }
    class TriagePolicy {
      +missing_slots(state) list~str~
      +checks_for(state) list~str~
      +match_fix_ids(category, text) list~str~
      +next_fix(state) dict
      +compute_priority(state) tuple
    }
    class AssetRegistry {
      +lookup(tag) dict
      +assets_for_employee(employee_id) list
    }
    class DiagnosticService {
      +run(check, os, location) DiagnosticResult
    }
    class TicketService {
      +create(payload, idempotency_key) dict
      +get(ticket_id) dict
    }
    class TriageState {
      +stage
      +device
      +tried_fixes
      +diagnostics
      +priority
    }
    DialogueManager --> RuleExtractor
    DialogueManager --> GroqExtractor
    GroqExtractor --> RuleExtractor : fallback
    DialogueManager --> TriagePolicy
    DialogueManager --> AssetRegistry
    DialogueManager --> DiagnosticService
    DialogueManager --> TicketService
    DialogueManager --> TriageState
```

| Module | Interface | Input -> Output | Errors |
|---|---|---|---|
| `nlu.preprocess` | `preprocess(text)` | raw text -> normalised text (whitespace, dashes, max 1000 chars) | none |
| `nlu.RuleExtractor` | `parse(text, state)` | text -> `NLUResult` (dialogue acts + slots) | never raises |
| `llm_nlu.GroqExtractor` | `parse(text, state)` | text + state summary -> `NLUResult` (LLM slots validated against `rules.json`) | any failure falls back to the rules |
| `policy.TriagePolicy` | see class diagram | state -> missing slots / check names / next fix / (priority, reasons) | none (pure functions) |
| `services.AssetRegistry` | `lookup(tag)`, `assets_for_employee(id)` | tag/id -> asset dict(s) | `ServiceError("NOT_FOUND")` |
| `services.DiagnosticService` | `run(check, os, location)` | -> `DiagnosticResult(status ok/issue_found/error, detail, error_code)` | returns `status="error"` with `TIMEOUT`/`UNSUPPORTED`; never raises |
| `services.TicketService` | `create(payload, key)`, `get(id)` | -> ticket dict `{ticket_id, status, priority, ...}` | `ServiceError("SERVICE_UNAVAILABLE")`, `ServiceError("NOT_FOUND")`; `create` is idempotent per key |
| `dialogue.DialogueManager` | `handle(session_id, text)` | -> `Reply(text, state)` | catches everything; never claims an action that failed |
| `api` | `POST /chat`, `GET /tickets/{id}`, `GET /health` | JSON in -> `{session_id, reply, state}` | 404 for an unknown ticket |

## 3. User-to-response pipeline (one turn)

```mermaid
sequenceDiagram
    actor U as Employee
    participant DM as DialogueManager
    participant N as Extractor
    participant P as Policy
    participant S as Mock services
    participant R as Responses
    U->>DM: "It's Windows 11, already restarted the VPN app"
    DM->>DM: 1. preprocess (normalise, truncate)
    DM->>N: 2. parse(text, state)
    N-->>DM: NLUResult{os=Windows 11, tried_fixes=[...]}
    DM->>DM: 3. route acts (reset / status / out of scope / yes / no)
    DM->>DM: 4. _apply: merge slots, detect corrections, mark diagnostics stale
    DM->>P: 5. missing_slots(state)
    alt details missing
        DM->>R: targeted question
    else complete
        DM->>S: 6. run each check (if stale)
        S-->>DM: DiagnosticResult[]
        DM->>P: next_fix (skip tried), compute_priority
        DM->>R: 7. summary + "yes / no / change?"
    end
    R-->>U: reply
    U->>DM: "yes"
    DM->>S: TicketService.create(payload, key)
    S-->>DM: ticket (read back with get())
    DM->>R: ticket_created(ticket)
    R-->>U: "Done - ticket INC-1001 ..."
```

## 4. Dialogue state design

### Stage machine
```mermaid
stateDiagram-v2
    [*] --> COLLECTING
    COLLECTING --> COLLECTING: missing detail then ask
    COLLECTING --> AWAITING_DEVICE_CHOICE: employee has 2+ devices
    AWAITING_DEVICE_CHOICE --> COLLECTING: device chosen
    COLLECTING --> AWAITING_CONFIRMATION: details complete then diagnostics + summary
    AWAITING_CONFIRMATION --> AWAITING_CONFIRMATION: correction / new info then recompute + summary again
    AWAITING_CONFIRMATION --> COLLECTING: no
    AWAITING_CONFIRMATION --> AWAITING_CONFIRMATION: ticket service error (retry)
    AWAITING_CONFIRMATION --> CLOSED: yes then ticket created
    COLLECTING --> CLOSED: it's working now
    CLOSED --> COLLECTING: new issue / start over
```
Out-of-scope messages and ticket-status lookups are answered from any stage without changing the state.

### `TriageState` schema (`helpdesk/state.py`)
| Field | Type | Purpose |
|---|---|---|
| `session_id`, `employee_id`, `turn_count`, `history` | str, str?, int, list | session identity and transcript |
| `stage` | `Stage` enum | position in the state machine above |
| `issue_category`, `symptom` | str? | one of 7 categories in `rules.json`; the user's own description |
| `device` | `Device{os, os_version, device_type, model, asset_tag}` | structured so each part can be validated and corrected separately |
| `location`, `urgency_high`, `urgency_reason`, `impact`, `impact_reason`, `multi_user` | | inputs to priority, stored with the user's words as reasons |
| `tried_fixes` / `tried_fix_ids` | list[str] | user's wording / mapped knowledge-base ids (**fix memory**) |
| `suggested_fix_id` | str? | the last fix offered, so "tried that" knows what "that" means |
| `diagnostics`, `diagnostics_stale` | list[`DiagnosticResult`], bool | tool results; set stale when OS, location or device changes, which forces a re-run |
| `priority`, `priority_reasons` | str, list | recomputed on every summary; a change is announced |
| `device_candidates` | list | registry matches waiting for the user to choose |
| `ticket_id` | str? | set only from the ticket store's response |

**Correction handling:** a newly extracted value that differs from the stored one overwrites it and is announced ("Updated operating system: macOS -> Windows"). Values that depend on it are invalidated: the model/asset from the old OS are cleared, diagnostics are marked stale and re-run, and priority and next fix are recomputed. If this happens while waiting for confirmation, the summary is shown again and a fresh "yes" is required.

**Persistence:** sessions are kept in memory, keyed by `session_id`. An optional JSON snapshot can be written per turn (`DialogueManager(session_dir=...)`). Tickets are persisted to `runtime/tickets.json` with atomic writes.

## 5. Technology decisions

| Decision | Choice | Why | Trade-off |
|---|---|---|---|
| Language | Python 3.10+ (tested on 3.13) | course standard; dataclasses for a typed state; fast to test | - |
| NLU (default) | Regex/keyword `RuleExtractor` | deterministic, so tests and transcripts can be reproduced; no API key; easy to explain | narrower phrasing coverage than an LLM |
| NLU (optional) | Groq `openai/gpt-oss-20b`, temperature 0, JSON output, validated and merged with the rules | handles free phrasing; same model the group tuned with DSPy + GEPA (task LM `gpt-oss-20b`, reflection LM `gpt-oss-120b`); an optimised prompt can be loaded via `HELPDESK_LLM_INSTRUCTIONS_FILE` | network latency, rate limits, non-determinism, so it falls back to the rules on failure |
| Dialogue management | Hand-written state machine + slot filling | explicit control of confirmation and correction logic; required by the brief (substantive original code) | more code than a framework such as Rasa |
| Priority | Deterministic score table in `rules.json` | auditable, testable, explainable reasons | needs tuning by IT staff |
| Responses | Templates | can only print values produced by code or services, so there is no hallucination | less natural wording |
| Back ends | JSON-file mocks with fault injection | synthetic data, reproducible failures for the error-handling demo | no live ITSM integration (Phase II) |
| Interfaces | CLI + FastAPI (`/chat`) | CLI for the video demo; API shows it is callable; Swagger UI for free | no graphical chat UI |
| Tests | pytest + executable scenario file | the same scenarios produce the transcripts and the tests, so the report, code and video agree | - |

## 6. Phase II extensions (planned only, not implemented)
Retrieval over a real KB article set with citations, an LLM-written reply layer with grounding checks, a larger evaluation set with DSPy/GEPA prompt optimisation and held-out scores, an approval workflow and escalation, security hardening (prompt-injection filtering, PII redaction), and AgentOps tracing.
