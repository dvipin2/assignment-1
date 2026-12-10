"""Streamlit chat UI for the IT Helpdesk Triage Assistant.

Run:  streamlit run app.py
Offline rule-based extraction is the default; switch to Ollama in the sidebar (e.g. on BITS Prayogshala).
"""
import os
import uuid
from pathlib import Path

import streamlit as st

from helpdesk.factory import build_assistant
from helpdesk.llm_client import LLMConfig, ollama_status
from helpdesk.state import TriageSessionState

st.set_page_config(page_title="IT Helpdesk Triage Assistant", page_icon="🛠️", layout="wide")

DEMO_SCENARIOS = {
    "UC-01 VPN multi-turn": ["Hi, my corporate VPN keeps disconnecting every 10 minutes.", "It's a Windows 11 laptop, and I already restarted the VPN app."],
    "UC-02 Many details at once": ["Urgent—my MacBook Pro won't boot before a client demo at 2 PM. Tried holding the power button for 15 seconds and SMC reset."],
    "UC-03 Correction": ["Outlook crashes when opening shared calendars on my Mac.", "Sorry, correction—it's actually Windows, not Mac, and I already cleared the Outlook cache."],
    "UC-04 Diagnostic failure": ["My laptop Wi-Fi keeps dropping on floor 3. My asset tag is LT-1042."],
    "UC-05 Out of scope": ["Can you check how many sick leaves I have left next week?"],
    "Ambiguous device (EMP-1002)": ["My device is very slow, my employee id is EMP-1002"],
}


def new_session(use_llm: bool, model: str, base_url: str) -> None:
    cfg = None
    if use_llm:
        os.environ["HELPDESK_LLM_PROVIDER"] = "ollama"
        cfg = LLMConfig.from_env()
        cfg.model, cfg.base_url = model, base_url.rstrip("/")
    st.session_state.assistant = build_assistant(use_llm=use_llm, llm_config=cfg)
    st.session_state.state = TriageSessionState(session_id=f"sess-{uuid.uuid4().hex[:8]}")
    st.session_state.messages = []
    st.session_state.use_llm = use_llm


def queue_demo(name: str) -> None:
    st.session_state.queue = list(DEMO_SCENARIOS[name])


# ----------------------------- session init ---------------------------------
if "assistant" not in st.session_state:
    new_session(False, "qwen2.5:latest", "http://localhost:11434")
    st.session_state.queue = []

assistant, state = st.session_state.assistant, st.session_state.state

# ------------------------------- sidebar ------------------------------------
with st.sidebar:
    st.header("Settings")
    mode = st.radio("Extraction engine", ["Offline rules (no LLM)", "Ollama LLM"], index=1 if st.session_state.use_llm else 0,
                    help="Offline mode needs no model or credits. Ollama mode uses the GEPA-tuned prompt.")
    model = st.text_input("Ollama model", value="qwen2.5:latest", disabled=mode.startswith("Offline"))
    base_url = st.text_input("Ollama URL", value="http://localhost:11434", disabled=mode.startswith("Offline"))
    if mode.startswith("Ollama") and st.button("Check Ollama"):
        st.info(ollama_status(base_url, model))
    if st.button("Apply & start new conversation", type="primary"):
        new_session(mode.startswith("Ollama"), model, base_url)
        st.rerun()

    st.header("Failure injection")
    st.caption("Arm a one-shot failure, then chat, to demo error handling.")
    c1, c2 = st.columns(2)
    c1.button("Diagnostics timeout", on_click=assistant.diagnostics.arm_failure, use_container_width=True)
    c2.button("Ticket write error", on_click=assistant.ticket_store.arm_write_failure, use_container_width=True)
    st.checkbox("Asset registry down", key="assets_down")
    assistant.assets.unavailable = st.session_state.assets_down
    st.caption(f"Armed: diagnostics={'yes' if assistant.diagnostics.armed else 'no'}, "
               f"ticket write={'yes' if assistant.ticket_store.fail_next_write else 'no'}")

    st.header("Demo scenarios")
    for name in DEMO_SCENARIOS:
        st.button(name, key=f"demo-{name}", on_click=queue_demo, args=(name,), use_container_width=True)

# -------------------------------- main --------------------------------------
st.title("🛠️ IT Helpdesk Triage Assistant")
st.caption(f"Session {state.session_id} · extractor: {'LLM (Ollama)' if st.session_state.use_llm else 'offline rules'} · all data is synthetic")

chat_col, debug_col = st.columns([3, 2])

with chat_col:
    if not st.session_state.messages:
        st.session_state.messages.append({"role": "assistant", "content": "Hi! I'm the IT helpdesk triage assistant. Describe your IT issue and device, and I'll run diagnostics and raise a ticket once you confirm."})
    for m in st.session_state.messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])

    typed = st.chat_input("Describe your IT issue…")
    pending = st.session_state.queue.pop(0) if st.session_state.queue else None
    user_text = typed or pending
    if user_text:
        st.session_state.messages.append({"role": "user", "content": user_text})
        reply = assistant.handle_turn(state, user_text)
        st.session_state.messages.append({"role": "assistant", "content": reply})
        if st.session_state.queue:  # more queued demo messages: rerun to process the next one
            st.rerun()
        with st.chat_message("user"):
            st.markdown(user_text)
        with st.chat_message("assistant"):
            st.markdown(reply)

with debug_col:
    st.subheader("Dialogue state")
    st.json(
        {
            "device": state.device_details,
            "issue": state.symptoms,
            "category": state.category,
            "location": state.location,
            "tried_fixes": state.tried_fixes,
            "priority": state.priority,
            "awaiting_confirmation": state.awaiting_confirmation,
            "created_ticket_id": state.created_ticket_id,
            "extractor_mode": state.extractor_mode,
        },
        expanded=True,
    )
    st.subheader("Last turn events")
    st.code("\n".join(state.last_events) or "—")
    with st.expander("Mock ticket store"):
        st.json(assistant.ticket_store.list_tickets()[-5:] or [])
