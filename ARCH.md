# D2 - Architecture and design (IT Helpdesk Triage Assistant)

Diagrams are Mermaid (rendered by GitHub; export to PNG for the PDF report). Names in the diagrams are the real
modules/functions in `helpdesk/`.

## Figure 1 - High-level architecture

```mermaid
flowchart LR
    U([Employee]) --> UI["Interface<br/>app.py (Streamlit) / cli.py"]
    UI --> DM["Dialogue manager<br/>assistant.HelpdeskTriageAssistant.handle_turn"]
    DM <--> ST[("Session state<br/>state.TriageSessionState")]
    DM --> EX["Extractor<br/>extractor.TriageExtractor"]
    EX --> NLU["Deterministic validators + helpers<br/>nlu.py"]
    EX --> LLM["LLM (Ollama qwen2.5 / Groq)<br/>llm_client.py + GEPA prompt"]
    DM --> POL["Policy<br/>policy.py: required slots, P1-P4, fix playbook"]
    DM --> SVC["Mock services<br/>mock_services.py"]
    SVC --> A[("assets.json<br/>lookup")]
    SVC --> D["Diagnostics<br/>lookup + fault injection"]
    SVC --> T[("tickets.json<br/>write")]
    DM --> RS["Response templates<br/>responses.py"]
    RS --> UI
```

*Figure 1.* The LLM reads the user's message (extraction only); everything that produces a decision or a user-visible
sentence is deterministic code.

## Figure 2 - Per-turn pipeline (user message → response)

```mermaid
flowchart TD
    M[User message] --> E{empty?}
    E -- yes --> G[Ask for the issue]
    E -- no --> TL{Ticket ID in message?}
    TL -- yes --> TS["Ticket lookup -> real status or 'no match'"]
    TL -- no --> PT{Ticket already created?}
    PT -- "thanks / yes / no" --> PR[Short acknowledgement]
    PT -- "new issue" --> RESET[start_new_issue]
    PT -- no --> CG
    RESET --> CG{Awaiting confirmation?}
    CG -- "yes" --> WR["create_ticket (WRITE)<br/>success -> ticket ID<br/>error -> 'not created', stay in confirmation"]
    CG -- "no / cancel" --> CAN[No ticket, ask what to change]
    CG -- "retry" --> RD[Re-run failed diagnostics]
    CG -- "other / not waiting" --> X["1 LLM extraction + validation"]
    X -- "model down / bad JSON x2" --> MU["Tell the user, change nothing"]
    X --> SC{Scope}
    SC -- out of scope --> OOS[Refuse, no state change, no tool call]
    SC -- in scope --> AL["2 Asset lookup / disambiguation<br/>(found, none, many, service down)"]
    AL --> AP["3 apply_extraction<br/>corrections: latest value wins, dependants invalidated"]
    AP --> V{4 Unsupported OS or pending choice?}
    V -- yes --> VQ[Explain / ask which device]
    V -- no --> MS{5 Missing required slots?}
    MS -- yes --> Q[Targeted question]
    MS -- no --> DG["6 Diagnostics (re-run if category/OS changed)<br/>errors recorded, never faked"]
    DG --> PRI["7 compute_priority + recommend_next_step"]
    PRI --> SUM["8 Summary + 'confirm?'<br/>awaiting_confirmation = True"]
```

*Figure 2.* The only edge that writes a ticket is the confirmation branch.

## Figure 3 - Dialogue state machine

```mermaid
stateDiagram-v2
    [*] --> Collecting
    Collecting --> Collecting: missing slot -> question
    Collecting --> AwaitingConfirmation: slots complete, diagnostics + priority, summary shown
    AwaitingConfirmation --> Collecting: user changes something (state updated, re-checked)
    AwaitingConfirmation --> AwaitingConfirmation: retry diagnostics / ticket write failed
    AwaitingConfirmation --> Collecting: user cancels
    AwaitingConfirmation --> Closed: "yes" and write succeeds -> ticket ID
    Closed --> Collecting: new issue (state reset, transcript kept)
```

## Dialogue state design (`state.TriageSessionState`)

| Group | Fields | Purpose |
|---|---|---|
| Device | `os`, `device_type`, `device_model`, `asset`, `employee_id`, `pending_choice`, `unsupported_os` | What the user is on; `device_details` is derived from these |
| Issue | `symptoms`, `category`, `location`, `deadline`, `org_wide`, `impact_note` | Drives diagnostics and priority |
| Fix memory | `tried_fixes` (labels), `tried_fix_ids` (canonical) | Matching on ids makes "never re-suggest" reliable |
| Backend results | `diagnostic_results`, `diagnostics_signature` = (category, OS), `priority`, `priority_reason` | Signature change ⇒ diagnostics are re-run |
| Flow control | `awaiting_confirmation`, `created_ticket_id`, `ticket_error` | Confirmation gate and idempotency |
| Observability | `history`, `last_events`, `extractor_mode`, `turn_count` | Debug panel / transcripts |

**Correction handling.** `apply_extraction` lets the latest explicit value win (negation-aware: "Windows, not Mac" ⇒ Windows).
If the OS family changes it also drops facts derived from the old platform (device model, registry asset, "on my Mac" wording).
Any change clears `awaiting_confirmation`; the diagnostics signature then differs, so diagnostics, priority and the suggested
next step are recomputed before the user is asked to confirm again. Explicit retractions ("not urgent") are honoured too.

## Module interfaces

| Module | Function / class | Contract |
|---|---|---|
| `assistant.py` | `HelpdeskTriageAssistant.handle_turn(state, text) -> str` | Mutates `state`, returns the reply; never raises (internal errors → apology, no action) |
| `extractor.py` | `TriageExtractor(llm_fn).extract(state, text) -> dict` | Normalised slots (`os`, `device_*`, `symptoms`, `category`, `fixes`, `signals`, ids, `scope`). Raises `ExtractorUnavailable` if the model is unreachable or returns unusable JSON twice |
| `nlu.py` | `detect_os`, `detect_device`, `detect_category`, `extract_fixes`, `classify_reply`, … | Pure validator/helper functions, no I/O; `classify_reply` keeps the yes/no confirmation gate independent of the model |
| `state.py` | `TriageSessionState.apply_extraction(ext) -> list[str]` | Merge + return human-readable change notes |
| `policy.py` | `compute_priority(state) -> (P, reason)`, `missing_required_slots(state)`, `recommend_next_step(state)` | Pure functions of the state |
| `mock_services.py` | `MockAssetService.by_asset_tag / by_employee`, `MockDiagnosticService.run_diagnostics(category, os)`, `MockTicketStore.create_ticket / get_ticket / list_tickets` | Raise `AssetServiceUnavailable` / return error entries / raise `TicketWriteError` when faults are armed |
| `responses.py` | `summary`, `ticket_created`, `ask_for_missing`, … | Template text built only from state and service results |

## Technology decisions

| Decision | Choice | Why / trade-off |
|---|---|---|
| Language | Python | Course requirement-friendly, dataclasses, easy tests |
| Dialogue management | Explicit state + rules (frame/slot-filling) | Predictable, testable corrections and confirmation gating; less flexible than a free LLM agent, which is acceptable for a transactional task |
| Understanding | **LLM extractor + deterministic validators** | The LLM copes with free phrasing, several details per message and corrections. Its JSON is re-validated by rules (supported OS list, canonical fixes, ID formats) and grounded (a fix is accepted only if the user said it). If the model is unavailable the assistant says so and changes nothing |
| LLM | Ollama `qwen2.5` (local), JSON mode, temperature 0, one retry on malformed JSON | No API key/cost, data stays local, runs on Prayogshala; a small model is less accurate than hosted models, hence the validation layer |
| Prompt | GEPA-optimised extraction prompt (`artifacts/`) | Tuned on labelled triage examples (notebook); used only for extraction |
| Priority | Deterministic P1–P4 rules with reasons | Explainable and testable; an LLM-chosen priority would not be reproducible (the LLM's suggestion is logged but ignored) |
| Responses | Templates | The assistant cannot invent data or claim actions: text only contains state/service values |
| Backends | JSON/in-memory mocks with fault injection | No credentials/PII; failures reproducible on demand |
| UI | Streamlit chat + state inspector | One command to start; shows state/events for the demo video |
| Retrieval/RAG | Not used in Phase I | The task needs lookups by key (asset/ticket id), not document retrieval; a KB-article RAG step is a Phase II candidate |

## Data flow summary

1. **Input & preprocessing** - strip, empty check, ID regexes (`INC-…`, `LT-…`, `EMP-…`).
2. **Understanding** - LLM returns the GEPA JSON; values are validated against rule lists and gaps filled by deterministic detectors.
3. **State persistence** - one `TriageSessionState` per conversation (held in memory/Streamlit session; tickets persisted to `data/tickets.json`).
4. **Application logic** - corrections, required slots, diagnostics, priority, playbook.
5. **Response generation** - templates over state and service results.
