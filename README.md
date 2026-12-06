For **Group 164**, allocated project is **IT helpdesk triage assistant** under **Enterprise IT & HR**.

**(Problem Definition and Use Cases)** for **Group 164 — IT Helpdesk Triage Assistant** so it directly satisfies the assignment rubric and gives concrete material for PDF report.

---

### 1. Problem Statement & Definition

* **Title:** Conversational IT Helpdesk Triage Assistant (Phase I)
* **Domain:** Enterprise IT Service Management (ITSM) & Technical Support
* **Real-World Problem:** Employees reporting technical issues often submit incomplete tickets, repeat troubleshooting steps that were already attempted, or face slow manual back-and-forth before an issue is diagnosed and routed with the right urgency. A structured, conversational assistant can gather device and symptom details naturally, run simulated diagnostics, avoid re-suggesting tried fixes, and raise a properly prioritized ticket after confirmation.
* **Target Users:** Internal employees (e.g., engineering, operations, sales, and support staff) experiencing everyday workplace IT issues such as VPN failures, Wi-Fi/network drops, software access/crashes, local device slowdowns, or peripheral/printer errors.
* **Expected Benefits:**
* Faster capture of structured device, environment, and symptom details from free-text descriptions.
* Fewer redundant troubleshooting steps by tracking fixes already tried within the conversation.
* More consistent initial priority assignment and cleaner ticket handoff summaries.


* **Boundaries (In-Scope vs. Out-of-Scope for Phase I):**
* **In-Scope:** Collecting device and issue details, validating required fields, tracking attempted fixes, running mock diagnostic checks, handling mid-conversation corrections and edge/failure cases, asking for confirmation, and creating a mock helpdesk ticket with priority (`P1`–`P4`) and summary.
* **Out-of-Scope:** Live production IT ticketing/CMDB writes, real employee credentials or PII, automated endpoint agents/remote remediation, HR/payroll/leave queries, and Phase II features (multi-agent orchestration, security hardening, or AgentOps).




* **Measurable Success Criteria:**
* **Slot & Context Accuracy:** Correctly extracts and retains device type/OS, issue category/symptoms, and previously tried fixes across multi-turn turns and corrections.
* **Diagnostic & Fix-Memory Integrity:** Runs applicable mock diagnostics and never re-recommends a fix already marked as tried in the session.
* **Confirmation & Ticket Completeness:** Always requests user confirmation before writing a mock ticket and outputs a valid ticket ID, assigned priority, fix history, and summary.
* **Fallback & Edge Handling:** Gracefully handles missing fields, unknown devices/errors, simulated diagnostic failures, and out-of-scope requests without hallucinating actions or IDs.





---

### 2. Functional Requirements (Phase I)

* **Free-Text & Multi-Detail Extraction:** Parse single or multiple details at once (e.g., *"My Windows laptop can't connect to office Wi-Fi, already restarted it"*).
* **Missing-Info Prompting & Rule Validation:** Identify missing required details (such as device/OS or core issue/symptom) and validate inputs against allowed categories/rules.
* **Fix-History Memory:** Maintain a list of fixes already attempted by the user or suggested earlier so they are skipped or noted rather than repeated.
* **Mock Diagnostic Execution:** Trigger mock diagnostic checks based on device and issue type, and handle simulated diagnostic timeouts/errors cleanly.
* **State Updates & Corrections:** Apply user updates (e.g., changing OS, severity context, or adding a previously tried fix) and re-evaluate diagnostics or priority if affected.
* **Confirmation & Mock Ticket Creation:** Present a pre-ticket summary, ask for explicit confirmation, and write a mock ticket with priority (`P1`–`P4`) and confirmation ID.
* **Error & Out-of-Scope Handling:** Respond clearly when an issue/device is unrecognized, a diagnostic check fails, or a request is outside IT helpdesk scope.

---

### Use Cases: Conversational IT Helpdesk Triage Assistant

#### `UC-01` · Multi-Turn Slot Filling & Fix History

* **Goal:** Diagnose a recurring VPN disconnect across multiple turns, track a previously tried fix, and prepare a confirmed ticket.
* **User Input & Prior Context:**
* *Turn 1:* `"Hi, my corporate VPN keeps disconnecting every 10 minutes."`
* *Turn 2:* `"It's a Windows 11 laptop, and I already restarted the VPN app."`


* **Expected System Actions:**
* **Memory:** Extract `issue = VPN disconnect`; record `restart VPN app` under `tried_fixes`.
* **Dialogue / Rules:** Prompt for missing device/OS on Turn 1; once `Windows 11` is provided in Turn 2, run mock `vpn_gateway_check` and `network_adapter_diag`.


* **Expected Response:** Asks for device/OS in Turn 1; after Turn 2, reports mock diagnostic findings without recommending a VPN app restart, proposes a priority (e.g., `P2`), and asks for confirmation to raise a ticket.
* **Success Condition:** Device/OS captured, tried fix never re-suggested, mock diagnostics executed, and confirmation requested before ticket creation.

---

#### `UC-02` · Multi-Detail Extraction in a Single Turn

* **Goal:** Capture device, symptom, urgency, and multiple attempted fixes from one detailed message.
* **User Input & Prior Context:**
* *Turn 1:* `"Urgent—my MacBook Pro won't boot before a client demo at 2 PM. Tried holding the power button for 15 seconds and SMC reset."`


* **Expected System Actions:**
* **Memory:** Extract `device = MacBook Pro (macOS)`, `symptom = won't boot`, `urgency = high (client demo at 2 PM)`, and `tried_fixes = ["power button hold (15s)", "SMC reset"]`.
* **Tool:** Run mock `hardware_power_diag`.


* **Expected Response:** Acknowledges both attempted fixes, shares mock hardware diagnostic status, assigns a high priority (e.g., `P1`/`P2` per triage rules), displays a ticket summary, and asks for confirmation.
* **Success Condition:** All initial slots and both prior fixes extracted on Turn 1 without redundant questions; summary and confirmation prompt shown.

---

#### `UC-03` · Mid-Conversation User Correction

* **Goal:** Handle a user correcting their operating system and adding a previously tried fix mid-flow.
* **User Input & Prior Context:**
* *Turn 1:* `"Outlook crashes when opening shared calendars on my Mac."` *(System runs macOS Outlook check)*
* *Turn 2:* `"Sorry, correction—it's actually Windows, not Mac, and I already cleared the Outlook cache."`


* **Expected System Actions:**
* **Memory:** Overwrite `os` from `macOS` to `Windows`, append `clear Outlook cache` to `tried_fixes`, and invalidate macOS-specific context.
* **Tool:** Run mock `windows_outlook_profile_diag`.


* **Expected Response:** Confirms the OS change and updated fix history, avoids suggesting cache clearing, runs the Windows Outlook check, and requests confirmation to create the ticket.
* **Success Condition:** State cleanly reflects `Windows` and `clear Outlook cache`; outdated macOS assumptions are replaced before ticket confirmation.

---

#### `UC-04` · Mock Diagnostic / Service Error Handling

* **Goal:** Recover gracefully when a mock diagnostic tool times out or returns a service error.
* **User Input & Prior Context:**
* *Turn 1:* `"My laptop Wi-Fi keeps dropping on floor 3."` *(Device/OS known from session/profile: `ThinkPad / Linux`)*


* **Expected System Actions:**
* **Tool:** Invoke mock `wifi_controller_diag`, which simulates a service timeout/error.
* **Memory:** Log the failed diagnostic check while preserving `issue = Wi-Fi dropping` and `location = floor 3`.


* **Expected Response:** Clearly reports that the diagnostic service timed out/failed without fabricating diagnostic readings, offers a safe fallback or manual step, and lets the user confirm raising a ticket.
* **Success Condition:** Zero fabricated diagnostic results; error communicated clearly and ticket workflow remains usable.

---

#### `UC-05` · Out-of-Scope Request Handling

* **Goal:** Reject an out-of-scope non-IT request cleanly without creating a false ticket or inventing data.
* **User Input & Prior Context:**
* *Turn 1:* `"Can you check how many sick leaves I have left next week?"`


* **Expected System Actions:**
* **Intent / Policy Check:** Classify input as out-of-scope (`HR / Leave management`).
* **Memory / Backend:** Do not query HR data or create an IT helpdesk ticket.


* **Expected Response:** Politely clarifies that the assistant only handles IT helpdesk triage and tickets, avoids guessing leave balances, and invites the user to share any IT issue.
* **Success Condition:** Out-of-scope request handled cleanly with no hallucinated balance and no unintended ticket created.

---

