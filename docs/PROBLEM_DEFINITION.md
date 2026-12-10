# D1 - Problem definition and use cases (Group 164 · IT helpdesk triage assistant)

## 1. Problem statement

* **Title:** Conversational IT Helpdesk Triage Assistant (Phase I)
* **Domain:** Enterprise IT service management (ITSM) / first-line technical support.
* **Real-world problem:** Employees raise IT tickets with missing information ("VPN not working"), repeat fixes they
  already tried, and wait for a human to ask the same follow-up questions before the ticket is routed. Priority is often
  guessed. A conversational front-end can collect the details, run first-level diagnostics, and hand the service desk a
  complete, consistently prioritised ticket.
* **Intended users:** Employees (engineering, sales, operations) with everyday issues - VPN, Wi-Fi/network, Outlook/email,
  boot or power failures, application crashes, slow machines, printers.
* **Why a conversational interface:** The user describes the problem in their own words, often giving several facts at once
  or correcting themselves ("actually it's Windows, not Mac"). A form cannot adapt to that; a dialogue can ask only for what is
  still missing and keep the earlier context.
* **Expected benefits:** fewer incomplete tickets, no repeated troubleshooting steps, consistent P1–P4 priority with a stated
  reason, shorter time to a routable ticket.

### In scope (Phase I)
Free-text slot extraction; multi-turn state; targeted questions and validation (supported OS list, ID formats, asset registry);
corrections that re-check diagnostics and priority; mock **lookups** (asset registry, diagnostics, ticket status) and a mock
**write** (ticket creation) behind an explicit confirmation; handling of service errors, unknown records, ambiguous devices,
unsupported platforms and out-of-scope requests; summary the user can review.

### Out of scope
Real ITSM/CMDB integration, real credentials or PII, remote remediation, HR/payroll/facilities requests, and all Phase II
topics (multi-agent planning, security hardening, AgentOps, governance).

## 2. Measurable objectives

| # | Objective | How it is measured (`scripts/run_evaluation.py`, `tests/`) | Target |
|---|---|---|---|
| O1 | Extract device/OS, issue category and tried fixes from free text, including several per message | Slot accuracy on 16 labelled utterances | ≥ 90 % |
| O2 | Never re-suggest a fix the user already tried | Fix-repeat violations over all scenarios | 0 |
| O3 | Never write a ticket without an explicit confirmation | Confirmation-gate violations | 0 |
| O4 | Never state an ID, reading or balance that no service returned | Invented-ID count; test T5/T4 (no fabricated readings) | 0 |
| O5 | Apply corrections and re-run what depends on them | Scenario UC-03 (OS change → diagnostics re-run, stale text removed) | pass |
| O6 | Survive service failures with a clear message and a usable fallback | Tests N5, N6, N10 (+ UC-04) | pass |
| O7 | All five use cases and ≥ 7 tests pass | pytest | 100 % |

Why these metrics: the project is a *transactional* assistant, so what matters is whether the transaction is correct and safe
(right slots, right priority, no unconfirmed or invented actions) rather than generic fluency scores such as BLEU.

## 3. Functional requirements

| ID | Requirement | Where implemented |
|---|---|---|
| FR1 | Extract goal and details (device/OS, issue, location, urgency, fixes tried) from free text, several per message | `nlu.py`, `extractor.py` |
| FR2 | Track state across turns | `state.py`, `assistant.py` |
| FR3 | Ask targeted questions for missing/invalid details and validate values against rules or mock data | `policy.missing_required_slots`, `responses.py`, supported-OS check, asset registry |
| FR4 | Apply corrections and re-check dependants (diagnostics, priority, fix suggestions) | `state.apply_extraction`, `assistant._finish` |
| FR5 | Act through mock services: ≥ 1 lookup and ≥ 1 write; confirm before the write; report the real result | `mock_services.py`, confirmation gate in `assistant._route` |
| FR6 | Handle failures: unavailable service, no matching record, ambiguous reference, out-of-scope, unsupported platform | tests N1–N11 |
| FR7 | Close with an actionable outcome and a summary | `responses.ticket_created` |

## 4. Use-case table (five required scenarios + extras)

| ID | Goal | User input and prior context | Expected system action (tool / memory / retrieval) | Expected response | Success condition |
|---|---|---|---|---|---|
| **UC-01** (multi-turn) | Diagnose a recurring VPN disconnect across turns | T1: "Hi, my corporate VPN keeps disconnecting every 10 minutes." T2: "It's a Windows 11 laptop, and I already restarted the VPN app." | Memory: category `vpn`, `restart_vpn_app` stored in tried fixes. Dialogue: T1 device/OS missing → question. Tool: `vpn_gateway_check`, `network_adapter_diag`. Rules: P2 | T1 asks device/OS. T2 shows readings, says it is *not* suggesting a VPN restart, proposes P2 and asks to confirm | OS captured; tried fix never re-suggested; both checks run; no ticket before "yes"; after "yes" ticket `INC-10001` exists with the fix history |
| **UC-02** (multi-detail) | Capture device, symptom, urgency and two fixes from one message | T1: "Urgent—my MacBook Pro won't boot before a client demo at 2 PM. Tried holding the power button for 15 seconds and SMC reset." | Memory: macOS/MacBook Pro, category `boot`, deadline, fixes `power_hold(15s)` + `smc_reset`. Tool: `hardware_power_diag`. Rules: P1 | Summary with both fixes, hardware reading, P1 + reason (client demo at 2 PM), next step = escalate to L2, asks for confirmation | All slots from one turn, no redundant question, summary + confirmation shown |
| **UC-03** (correction) | User corrects OS and adds a fix | T1: "Outlook crashes when opening shared calendars on my Mac." T2: "Sorry, correction—it's actually Windows, not Mac, and I already cleared the Outlook cache." | Memory: OS macOS→Windows (negation-aware), add `clear_outlook_cache`, drop stale "Mac" wording. Tool: re-run as `windows_outlook_profile_diag` (was `macos_outlook_check`). Priority re-checked | States "OS: macOS → Windows", shows the Windows check, does not suggest clearing the cache again | State holds Windows + fix; diagnostics re-run for the new OS; confirmation requested |
| **UC-04** (service error) | Recover when a diagnostic service times out | T1: "My laptop Wi-Fi keeps dropping on floor 3. My asset tag is LT-1042." with the diagnostic service failing once | Lookup: asset `LT-1042` → ThinkPad T14 / Linux / Floor 3. Tool: `wifi_controller_diag` times out; `network_adapter_diag` succeeds. Retry on request | Reports "FAILED … timed out", shows no reading for that check, offers retry or ticket with diagnostics marked unavailable | Zero fabricated readings; "retry" re-runs and succeeds; ticket flow still works |
| **UC-05** (out of scope) | Refuse a non-IT request cleanly | T1: "Can you check how many sick leaves I have left next week?" | Scope check → out-of-scope. No lookup, no ticket | Polite refusal naming what it can help with; no balance | No number invented, no ticket, state unchanged |
| EX-06 | Resolve an ambiguous reference | "My device is very slow, my employee id is EMP-1002" → "the second one" | Lookup returns 2 assets → ask → resolve ordinal/name | Lists both devices, then continues with the chosen one (iPhone) | Correct asset adopted; ticket carries `PH-3001` |
| EX-07 | No matching record | "My VPN drops, asset tag LT-9999" | Lookup returns nothing | Says the tag was not found and asks for device/OS | No invented device |
| EX-08 | Ticket write failure | "yes" while the store is failing | Write raises | Says the ticket was **not** created; retry works | No false "created" claim |
| EX-09 | Ticket status lookup | "what is the status of INC-10001?" / "INC-99999" | Lookup in ticket store | Real status, or "couldn't find" | No guessed status |
