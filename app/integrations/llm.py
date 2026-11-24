"""Cliente de chat com ferramentas (API compatível com OpenAI, padrão Groq)."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3


class LLMError(Exception):
    """A IA não respondeu."""


class LLMClient:
    def __init__(self, api_key: str, model: str, base_url: str,
                 http: httpx.Client | None = None):
        self._api_key = api_key
        self.model = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._http = http or httpx.Client(timeout=60)

    @classmethod
    def from_settings(cls, settings: Settings) -> LLMClient:
        return cls(settings.groq_api_key.strip(), settings.llm_model, settings.llm_base_url)

    def chat(self, messages: list[dict], tools: list[dict] | None = None, *,
             json_mode: bool = False) -> dict[str, Any]:
        """Devolve a mensagem do assistente (com `content` e/ou `tool_calls`)."""
        body: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": 0.1}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self._api_key}"}

        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._http.post(self._url, json=body, headers=headers)
            except httpx.HTTPError as exc:
                logger.warning("IA: falha de rede (tentativa %s): %s", attempt, type(exc).__name__)
                wait = 2 ** attempt
            else:
                if response.status_code == 200:
                    return response.json()["choices"][0]["message"]
                logger.warning("IA: HTTP %s (tentativa %s)", response.status_code, attempt)
                if response.status_code not in (429, 500, 502, 503, 504):
                    raise LLMError(f"IA recusou a requisição (HTTP {response.status_code})")
                wait = min(float(response.headers.get("retry-after", 2 ** attempt)), 10)
            if attempt < MAX_ATTEMPTS:
                time.sleep(wait)
        raise LLMError("A IA não respondeu depois de várias tentativas.")
