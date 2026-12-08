# D4 - Initial Tests and Limitations

Run: `pytest -v` (43 tests) and `python scripts/run_scenarios.py` (writes `transcripts/RESULTS.md`).
Paste the console output and screenshots from BITS Prayogshala into the report as evidence.

## Scenario tests (successful paths)
| Test | Input (summary) | Expected | Actual |
|---|---|---|---|
| UC-01 | VPN drop, 4 turns | asks OS; P2; `vpn_restart` not suggested; next fix after "tried that"; ticket after yes | see `transcripts/UC-01.md` |
| UC-02 | one message with 4 details | no questions; P1; charger suggested | `transcripts/UC-02.md` |
| UC-03 | macOS -> Windows correction | OS updated, diagnostics re-run, cache fix not repeated | `transcripts/UC-03.md` |
| UC-04 | Wi-Fi floor 3 | TIMEOUT shown as FAILED, no reading invented, ticket still possible | `transcripts/UC-04.md` |
| UC-05 | sick leave question | HR redirect, no ticket | `transcripts/UC-05.md` |
| UC-06 | asset LT-9999 then LT-1001 | NOT_FOUND then Dell Latitude found | `transcripts/UC-06.md` |
| UC-07 | 2 devices, urgency raised after summary | device choice; P3 -> P1; ticket P1 | `transcripts/UC-07.md` |

## Negative / edge tests (`tests/test_edge_cases.py`)
| Test | Input | Expected result |
|---|---|---|
| empty input | `"   "` | "didn't receive any text"; state unchanged |
| gibberish | `"asdf qwerty zzz"` | asks to describe the IT problem |
| very long input | 5,000+ chars | truncated to 1,000; no crash |
| unsupported OS | "Windows 7 desktop" | rejected with the supported list; asks for the OS again |
| ticket service down | fault `ticket_create`, then "yes" | SERVICE_UNAVAILABLE reported; no ticket ID; user can retry |
| all diagnostics fail | fault `diag:*` | all checks FAILED; no readings shown |
| "no" at confirmation | "no" | no ticket file written |
| change while confirming | "yes but the whole team is affected" | no ticket; P3 -> P2; summary shown again |
| duplicate confirmation | "yes" twice | exactly one ticket |
| unknown ticket ID | "status of INC-9999" | not-found message |
| ticket status | "status of INC-1001" | real status from the store |
| issue resolved | "never mind, it's working now" | closed, no ticket |
| start over | "start over" | state cleared |
| unknown employee | EMP-0000 | falls back to asking the OS |

Unit tests (`tests/test_units.py`): device extraction, tried-fix extraction, the priority table, fix selection by OS, the registry, ticket idempotency, the diagnostics location rule, validation of LLM output, and the LLM fallback (HTTP mocked).

## Known limitations
- The rule-based NLU covers the phrasing in the test set and similar variants. Unusual wording can be missed; the `--nlu llm` mode helps, but it has no measured accuracy yet (Phase II evaluation).
- 7 issue categories; one issue per conversation (a second issue starts after the first one is closed).
- "tried that" always refers to the last suggested fix.
- Sessions are kept in memory (lost when the server restarts); tickets persist in a JSON file with no concurrency beyond one process.
- Diagnostics are canned per category, OS and location; no real device telemetry.
- Replies are English-only templates.
