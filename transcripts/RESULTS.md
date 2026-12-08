# Scenario results

| ID | Scenario | Turns | Result | Failed checks |
|---|---|---|---|---|
| UC-01 | Multi-turn VPN triage with fix memory, ending in a confirmed ticket | 4 | PASS | - |
| UC-02 | Several details in one message (device, symptom, urgency, two tried fixes) | 2 | PASS | - |
| UC-03 | User correction: macOS -> Windows, diagnostics re-run, fix memory updated | 3 | PASS | - |
| UC-04 | Diagnostic service error is reported, never invented | 2 | PASS | - |
| UC-05 | Out-of-scope HR request is declined without lookups or tickets | 1 | PASS | - |
| UC-06 | No matching record for an asset tag, then corrected tag is found | 2 | PASS | - |
| UC-07 | Ambiguous device, then urgency changes after the summary (priority recomputed before confirming) | 4 | PASS | - |
