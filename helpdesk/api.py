"""HTTP API (FastAPI).

  uvicorn helpdesk.api:app --reload
  POST /chat     {"message": "...", "session_id": optional, "employee_id": optional}
  GET  /tickets/{ticket_id}
  GET  /health
Interactive docs: http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import os
from typing import Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .dialogue import DialogueManager
from .llm_nlu import build_extractor
from .services import ServiceError, Services

services = Services()
manager = DialogueManager(services, extractor=build_extractor(os.environ.get("HELPDESK_NLU", "rules"), services.rules))
app = FastAPI(title="IT Helpdesk Triage Assistant - Group 164")


class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None
    employee_id: Optional[str] = None


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    state: dict


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    if req.session_id and req.session_id in manager.sessions:
        sid = req.session_id
    else:
        sid = manager.start_session(employee_id=req.employee_id, session_id=req.session_id).session_id
    reply = manager.handle(sid, req.message)
    state = {k: v for k, v in reply.state.to_dict().items() if k != "history"}
    return ChatResponse(session_id=sid, reply=reply.text, state=state)


@app.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: str) -> dict:
    try:
        return services.tickets.get(ticket_id)
    except ServiceError as err:
        raise HTTPException(status_code=404, detail=err.message)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
