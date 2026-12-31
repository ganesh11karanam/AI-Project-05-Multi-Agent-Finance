# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

"""Optional Ollama/Qwen planner; financial facts never come from this service."""

import json
import os

import requests


class LLMUnavailable(RuntimeError):
    pass


class OllamaPlanner:
    def __init__(self, base_url=None, model=None, timeout_seconds=None, enabled=None):
        self.base_url = (base_url or os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")).rstrip("/")
        self.model = model or os.getenv("OLLAMA_MODEL", "qwen2.5:0.5b")
        self.timeout_seconds = timeout_seconds or float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "2"))
        self.enabled = (os.getenv("OLLAMA_ENABLED", "true").lower() == "true") if enabled is None else enabled

    def propose_plan(self, user_request: str) -> dict:
        if not self.enabled:
            raise LLMUnavailable("Ollama planning is disabled.")
        prompt = (
            "Return JSON only with keys objective and customer_identifier. "
            "Extract a customer identifier only if it appears literally in the request. "
            "Do not calculate or assert finance facts. Request: " + user_request
        )
        try:
            response = requests.post(
                self.base_url + "/api/generate",
                json={"model": self.model, "prompt": prompt, "stream": False, "format": "json", "options": {"temperature": 0}},
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
            parsed = json.loads(payload.get("response", ""))
            if not isinstance(parsed, dict):
                raise ValueError("planner response must be a JSON object")
            return parsed
        except (requests.RequestException, ValueError, TypeError, json.JSONDecodeError) as exc:
            raise LLMUnavailable("Ollama planning is unavailable or returned invalid output.") from exc
