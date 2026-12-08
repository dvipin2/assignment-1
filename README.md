# IT Helpdesk Triage Assistant - Group 164

Conversational AI (S1-26_AIMLCZG521), Assignment 1, Phase I. Domain: Enterprise IT & HR.

A task-oriented chat assistant for employees with everyday IT problems. It:
- collects device and issue details from free text (several details in one message work too)
- remembers the fixes the employee has already tried and never suggests them again
- runs mock diagnostic checks
- handles corrections and changes of mind
- asks for confirmation, then raises a mock ticket with priority P1-P4 and a ticket ID

All data and services are synthetic.

- Problem definition & use cases (D1): [`docs/USE_CASES.md`](docs/USE_CASES.md)
- Architecture & design (D2): [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- Transcripts (D3) and scenario results: [`transcripts/`](transcripts/)
- Tests (D4): [`tests/`](tests/) and [`docs/TESTS.md`](docs/TESTS.md)

## 1. Setup

```bash
git clone https://github.com/dvipin2/assignment-1.git
cd assignment-1
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

No API key is needed for the default (rule-based) mode.

## 2. Run

**Chat in the terminal**
```bash
python -m helpdesk.cli                        # anonymous user
python -m helpdesk.cli --employee EMP-1004    # simulated signed-in employee with 2 laptops
python -m helpdesk.cli --debug                # also prints the dialogue state after each turn
```

**HTTP API** (interactive docs at http://127.0.0.1:8000/docs)
```bash
uvicorn helpdesk.api:app --reload
curl -X POST localhost:8000/chat -H "Content-Type: application/json" \
     -d '{"message": "My VPN keeps dropping every 10 minutes on Windows 11"}'
```

**Optional: LLM extraction with Groq**
```bash
cp .env.example .env        # then put your GROQ_API_KEY in .env
set -a; source .env; set +a
python -m helpdesk.cli --nlu llm
```
If the LLM call fails, the assistant falls back to the rule-based extractor automatically.

**Fault injection (for the error-handling demo)**
```bash
HELPDESK_FAULTS="diag:*" python -m helpdesk.cli          # every diagnostic times out
HELPDESK_FAULTS="ticket_create" python -m helpdesk.cli   # the ticket service is down
```

## 3. Reproduce transcripts and tests

```bash
python scripts/run_scenarios.py     # runs UC-01..UC-07 -> transcripts/UC-xx.md + transcripts/RESULTS.md
pytest -v                           # 43 tests: 7 scenarios + 14 negative/edge + 22 unit
```

## 4. Try these in the CLI

| Say this | What it shows |
|---|---|
| `my vpn keeps disconnecting every 10 minutes` then `Windows 11, already restarted the VPN app` then `tried that` then `yes` | multi-turn, fix memory, confirmed ticket |
| `Outlook crashes on my Mac` then `actually it's Windows, not Mac` | correction, diagnostics re-run |
| (with `--employee EMP-1004`) `my laptop is slow` then `the Mac one` then `it's blocking my release today` | ambiguous device, priority recomputed |
| `my laptop is slow, asset tag LT-9999` | no matching record |
| `how many sick leaves do I have left?` | out of scope |
| `status of INC-1001` | ticket lookup |

Synthetic data: employees `EMP-1001` to `EMP-1004`, assets `LT-1001`, `LT-2002`, `LT-3003`, `LT-4001`, `LT-4002` (see `data/assets.json`).

## 5. Repository layout and module ownership (D5)

| Member | Module (from ARCH split) | Files / functions owned |
|---|---|---|
| Member 1 | Dialogue State & Correction Engine | `helpdesk/state.py`; `helpdesk/nlu.py` (`RuleExtractor`, `extract_tried_fixes`); `helpdesk/llm_nlu.py`; `dialogue.py: _apply, _use_asset, _resolve_device_choice` |
| Member 2 | Triage, Scope & Priority Policy | `helpdesk/policy.py` (`missing_slots`, `checks_for`, `next_fix`, `compute_priority`); `data/rules.json`; `data/fixes.json`; `responses.out_of_scope` |
| Member 3 | Mock Diagnostics & Ticket Backend | `helpdesk/services.py` (`AssetRegistry`, `DiagnosticService`, `TicketService`); `data/assets.json`; `data/diagnostics.json`; `dialogue.py: _create_ticket, _ticket_status` (confirmation gate) |
| Member 4 | Interface, Runner & Test Suite | `helpdesk/cli.py`; `helpdesk/api.py`; `helpdesk/responses.py`; `dialogue.py: handle, _turn, _evaluate`; `scripts/run_scenarios.py`; `scenarios/scenarios.json`; `tests/` |

```
helpdesk/      application code (see table above)
data/          synthetic rules, fixes, assets and diagnostic results (JSON, editable without code changes)
scenarios/     the 7 use cases as executable conversations with expected results
scripts/       transcript runner
tests/         pytest suite
transcripts/   generated transcripts + RESULTS.md
docs/          D1 use cases, D2 architecture, D4 test table
runtime/       created at run time: tickets.json (git-ignored)
```

## 6. AI assistance disclosure

Parts of the initial code skeleton and documentation were drafted with an AI assistant (Claude) and then reviewed, run, tested and adapted by the team. Each member is responsible for understanding, extending and explaining the module listed against their name. See the contribution matrix in the report for each member's commits.
