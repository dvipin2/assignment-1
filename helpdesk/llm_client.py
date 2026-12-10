import os
import random
import time
from dataclasses import dataclass
from typing import Callable, Optional

import requests

try:  # optional: read HELPDESK_* settings from a local .env file
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None


@dataclass
class LLMConfig:
    provider: str = "groq"  # "groq" | "openai_compat" | "ollama"
    model: str = "llama-3.3-70b-versatile"
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    temperature: float = 0.0
    max_tokens: int = 600
    timeout_sec: int = 180
    min_interval_sec: float = 1.5
    max_retries: int = 4

    @classmethod
    def from_env(cls) -> "LLMConfig":
        if load_dotenv:
            load_dotenv(override=True)  # .env wins over stale shell variables (from feature/d2-arch)
        provider = os.getenv("HELPDESK_LLM_PROVIDER", "ollama").strip().lower()
        if provider == "ollama":
            default_model = "qwen2.5:latest"
            default_base = "http://localhost:11434"
            api_key = os.getenv("OLLAMA_API_KEY", "ollama")
        elif provider == "openai_compat":
            default_model = "gpt-4o-mini"
            default_base = "https://api.openai.com/v1"
            api_key = os.getenv("OPENAI_API_KEY", "")
        else:
            provider = "groq"
            default_model = "llama-3.3-70b-versatile"
            default_base = "https://api.groq.com/openai/v1"
            api_key = os.getenv("GROQ_API_KEY", "")

        return cls(
            provider=provider,
            model=os.getenv("HELPDESK_LLM_MODEL", default_model).strip(),
            api_key=api_key,
            base_url=os.getenv("HELPDESK_LLM_BASE_URL", default_base).strip().rstrip("/"),
            temperature=float(os.getenv("HELPDESK_LLM_TEMPERATURE", "0.0")),
            max_tokens=int(os.getenv("HELPDESK_LLM_MAX_TOKENS", "600")),
            timeout_sec=int(os.getenv("HELPDESK_LLM_TIMEOUT_SEC", "180")),
            min_interval_sec=float(os.getenv("HELPDESK_MIN_INTERVAL_SEC", "0" if provider == "ollama" else "1.5")),
            max_retries=int(os.getenv("HELPDESK_MAX_RETRIES", "4")),
        )


class HelpdeskLLMClient:
    def __init__(self, config: Optional[LLMConfig] = None):
        self.cfg = config or LLMConfig.from_env()
        self._last_call_ts = 0.0

    def _pace(self) -> None:
        if self.cfg.min_interval_sec <= 0:
            return
        now = time.monotonic()
        elapsed = now - self._last_call_ts
        if elapsed < self.cfg.min_interval_sec:
            time.sleep(self.cfg.min_interval_sec - elapsed)
        self._last_call_ts = time.monotonic()

    def _call_openai_compatible(self, system_prompt: str, user_prompt: str) -> str:
        url = f"{self.cfg.base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.cfg.api_key:
            headers["Authorization"] = f"Bearer {self.cfg.api_key}"

        payload = {
            "model": self.cfg.model,
            "temperature": self.cfg.temperature,
            "max_tokens": self.cfg.max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=self.cfg.timeout_sec)
        if resp.status_code == 429:
            retry_after = resp.headers.get("retry-after")
            raise RuntimeError(f"429 Rate Limit (retry-after={retry_after}): {resp.text}")
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]

    def _call_ollama(self, system_prompt: str, user_prompt: str) -> str:
        url = f"{self.cfg.base_url}/api/chat"
        payload = {
            "model": self.cfg.model,
            "stream": False,
            "format": "json",  # constrain Ollama to valid JSON output
            "options": {
                "temperature": self.cfg.temperature,
                "num_predict": self.cfg.max_tokens,
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        resp = requests.post(url, json=payload, timeout=self.cfg.timeout_sec)
        resp.raise_for_status()
        data = resp.json()
        return data["message"]["content"]

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        for attempt in range(self.cfg.max_retries + 1):
            self._pace()
            try:
                if self.cfg.provider == "ollama":
                    return self._call_ollama(system_prompt, user_prompt)
                return self._call_openai_compatible(system_prompt, user_prompt)
            except Exception as exc:
                msg = str(exc).lower()
                is_rate_limit = "429" in msg or "rate limit" in msg or "too many requests" in msg
                if not is_rate_limit or attempt == self.cfg.max_retries:
                    raise
                backoff = min(30.0, (2 ** attempt) + random.uniform(0.2, 0.8))
                time.sleep(backoff)


def build_llm_fn(config: Optional[LLMConfig] = None) -> Callable[[str, str], str]:
    client = HelpdeskLLMClient(config=config)
    return client.generate

def ollama_status(base_url: str = "http://localhost:11434", model: Optional[str] = None, timeout: float = 3.0) -> str:
    """Return a short human-readable status line for the sidebar / CLI (never raises)."""
    try:
        resp = requests.get(f"{base_url.rstrip('/')}/api/tags", timeout=timeout)
        resp.raise_for_status()
        names = [m.get("name", "") for m in resp.json().get("models", [])]
    except Exception as exc:
        return f"Ollama not reachable at {base_url} ({type(exc).__name__})"
    if model and model not in names and f"{model}:latest" not in names:
        return f"Ollama is up but model '{model}' is not pulled (available: {', '.join(names) or 'none'})"
    return f"Ollama is up; models: {', '.join(names) or 'none'}"
