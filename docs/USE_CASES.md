# D1 - Problem Definition and Use Cases

## 1. Problem statement

| Item | Definition |
|---|---|
| **Title** | Conversational IT Helpdesk Triage Assistant (Phase I) |
| **Domain** | Enterprise IT service management - first-line (L1) support triage |
| **Real-world problem** | Employees raise IT tickets with missing details (no OS, no device, no description of impact). They are often asked to repeat fixes they already tried, and priority is set inconsistently. L1 agents spend the first few exchanges of every ticket just collecting facts. |
| **Target users** | Employees (engineering, operations, sales, support) with everyday IT problems: VPN, Wi-Fi, email/Outlook, device won't boot, slow device, app crashes, printers. Secondary: L1 engineers who receive the pre-triaged ticket. |
| **Why conversational** | Problems are described in free text and in varying order ("Urgent - MacBook won't boot, tried SMC reset"). A dialogue can pull several details from one message, ask only for what is missing, accept corrections ("actually it's Windows"), and confirm a summary before acting. A static form can't do any of this. |
| **Expected benefits** | Complete tickets on first submission; no repeated self-help steps; consistent rule-based P1-P4 priority; diagnostics attached to the ticket. |

### In scope (Phase I)
- Extracting issue category, device/OS, asset tag, location, urgency/impact and tried fixes from free text.
- Validating against rules and mock data: supported OS list, asset registry, required details per category.
- Remembering tried fixes, so a fix already tried is never suggested again.
- Running mock diagnostics, and reporting failed checks honestly.
- Corrections and changes after the summary, which recompute everything that depends on them.
- An explicit confirmation step before writing a mock ticket, plus ticket status lookup.
- Failure handling: unknown asset (no matching record), ambiguous device, service errors, out-of-scope requests, empty or unsupported input.

### Out of scope
- Real ITSM/CMDB systems, real credentials or PII, and remote remediation on real devices.
- HR, payroll, leave and facilities questions (detected and redirected).
- Phase II items: multi-agent planning, security hardening, AgentOps, large-scale evaluation.

### Measurable success criteria
Checked by `pytest` and `scripts/run_scenarios.py`:

| # | Criterion | Target | How measured |
|---|---|---|---|
| S1 | Use-case scenarios pass all turn-level expectations | 7 / 7 | `transcripts/RESULTS.md` |
| S2 | Required details captured from a single message when given (no repeated question) | 100% of scenario turns | UC-02 assertions |
| S3 | Fixes already tried that get suggested again | 0 | UC-01, UC-02, UC-03 assertions |
| S4 | Tickets created without an explicit "yes" on the current summary | 0 | edge tests `no_ticket_without_explicit_yes`, `change_during_confirmation...` |
| S5 | Diagnostic readings or ticket IDs reported but not produced by a service | 0 | UC-04, `all_diagnostics_fail...`, `ticket_service_down...` |
| S6 | Priority equals the rule-table value | 100% of priority assertions | `test_priority_rules` + scenarios |
| S7 | Turns from first message to the confirmation summary in the standard cases | <= 3 | transcripts |

## 2. Functional requirements

| ID | Requirement |
|---|---|
| FR1 | Extract several details from one free-text message (category, OS/version, model, asset tag, location, urgency, impact, tried fixes). |
| FR2 | Ask a targeted question for the first missing required detail (required details are defined per category in `data/rules.json`). |
| FR3 | Validate values: OS must be on the supported list; asset tags must exist in the registry; an employee with several devices must choose one. |
| FR4 | Keep a list of tried fixes, map it to the fix knowledge base, and suggest only fixes not yet tried that apply to the device's OS. |
| FR5 | Run the mock diagnostics for the category, and re-run them when OS, location or device changes. |
| FR6 | Compute P1-P4 priority with the deterministic rule table below, and show the reasons. |
| FR7 | Show a summary and create a ticket only after an explicit "yes". Any change made at that point re-shows the summary instead of creating the ticket. |
| FR8 | Report service failures as failures (no invented readings or IDs), and let the user retry. |
| FR9 | Decline out-of-scope requests without lookups, and point to the right team. |

### Priority rule table
`score = impact + 1 (if time-critical) + 1 (if several people are affected)`

The impact comes from the user's words when present, otherwise from the category default.

| Impact | Score | Examples |
|---|---|---|
| blocked | 3 | "can't work", "blocking", "won't boot" (default for boot) |
| severe | 2 | "every 10 minutes", "constantly" |
| degraded | 1 | default for VPN, Wi-Fi, email, printer, app crash, performance |
| minor | 0 | "slightly", "cosmetic", "doesn't really stop my work" |

Mapping: score >= 4 is **P1**, 2-3 is **P2**, 1 is **P3**, 0 is **P4**.

## 3. Use-case scenarios

Each row is executable: `scenarios/scenarios.json` holds the conversation and the expected results, and `transcripts/UC-xx.md` holds the actual run.

| ID | Goal | User input and prior context | Expected system action (tool / memory / retrieval) | Expected response | Success condition |
|---|---|---|---|---|---|
| **UC-01** (multi-turn) | Triage a recurring VPN drop and raise a ticket | T1 "my corporate VPN keeps disconnecting every 10 minutes" -> T2 "Windows 11 laptop, already restarted the VPN app" -> T3 "tried that already" -> T4 "yes please"; no prior context | Memory: category, OS, tried fix `vpn_restart`. Tools: `vpn_gateway_check`, `network_adapter_diag`. Fix KB lookup. Write: `TicketService.create` | T1 asks for the OS. T2 gives a summary with diagnostics, P2, and an untried fix (adapter power saving). T3 records it and offers the next fix. T4 returns `INC-xxxx` | OS captured; `vpn_restart` never suggested; P2; ticket exists in the store only after "yes" |
| **UC-02** (multi-detail) | Capture everything from one message | "Urgent - my MacBook Pro won't boot before a client demo at 2 PM. Tried holding the power button for 15 seconds and SMC reset." | Memory: boot, macOS, MacBook Pro, urgent, 2 tried fixes. Tool: `hardware_power_diag` | A summary straight away with P1, suggesting the charger (not the power hold or SMC reset) | No question asked on T1; both fixes mapped (`power_hold`, `smc_reset`); P1 |
| **UC-03** (user correction) | Correct the OS mid-conversation | T1 "Outlook crashes when opening shared calendars on my Mac" (macOS check runs: healthy) -> T2 "Sorry, correction - it's actually Windows, not Mac, and I already cleared the Outlook cache" -> T3 "yes" | Memory: OS overwritten macOS -> Windows, model cleared, cache fix recorded. Tool: diagnostics re-run for Windows | "Updated operating system: macOS -> Windows", "re-ran the diagnostics"; new Windows finding; suggests re-adding the calendar | State OS = Windows; no macOS result remains; cache fix not suggested again; ticket shows Windows |
| **UC-04** (service error) | Handle a diagnostic timeout honestly | Signed-in EMP-1003 (ThinkPad T14, Linux). "My laptop Wi-Fi keeps dropping on floor 3." -> "ok raise it" | Lookup: employee's single asset auto-filled. Tool: `wifi_controller_diag` returns TIMEOUT (floor 3 controller offline) | Shows `FAILED [TIMEOUT]` with "NO reading"; other check shown normally; P3; ticket on "ok" | Zero invented readings; the failure is recorded in the ticket; workflow still completes |
| **UC-05** (out of scope) | Decline a non-IT request | "Can you check how many sick leaves I have left next week?" | Scope check: HR topic. No lookup, no state change | Says it's an HR question, points to the HR portal, invites an IT issue | No balance invented; no ticket; category remains empty |
| **UC-06** (no matching record) | Unknown asset tag | T1 "My laptop is really slow, asset tag LT-9999." -> T2 "Sorry, the tag is LT-1001." | Lookup: `AssetRegistry.lookup` returns NOT_FOUND, then found. Tool: `endpoint_health_check` | T1: "couldn't find asset LT-9999" and asks for the OS. T2: "Found LT-1001 ... Dell Latitude 7440" and a summary | No device invented for LT-9999; correct device after the fix; P3 |
| **UC-07** (ambiguity + change after summary) | Pick between 2 devices, then raise urgency before confirming | Signed-in EMP-1004 (Dell XPS 13 + MacBook Air). T1 "My laptop is very slow since this morning" -> T2 "The Mac one." -> T3 "Actually it's now blocking my release today, I can't work." -> T4 "yes" | Lookup: 2 assets, so ask which. Memory: chosen asset, impact blocked, urgency high. Priority recomputed | T1 lists both devices. T2 summary with P3. T3 "Priority changed from P3 to P1" and the summary again (no ticket yet). T4 ticket with P1 | Asset LT-4002 chosen; ticket created with P1 only after re-confirmation |
