"""Envio de mensagens pela WhatsApp Cloud API."""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

GRAPH_URL = "https://graph.facebook.com/v25.0"
MAX_ATTEMPTS = 3


class WhatsAppError(Exception):
    """Falha ao enviar mensagem."""


def digits(number: str) -> str:
    return re.sub(r"\D", "", number or "")


def phone_variants(number: str) -> set[str]:
    """Formas equivalentes de um celular brasileiro, com e sem o 9 extra.

    O WhatsApp identifica contas antigas do Brasil sem o 9 (ex.: 558112345678),
    mesmo que o número seja 5581912345678.
    """
    n = digits(number)
    variants = {n}
    if n.startswith("55"):
        if len(n) == 13 and n[4] == "9":
            variants.add(n[:4] + n[5:])
        elif len(n) == 12:
            variants.add(n[:4] + "9" + n[4:])
    return variants


def same_phone(a: str, b: str) -> bool:
    return bool(phone_variants(a) & phone_variants(b))


class WhatsAppClient:
    def __init__(self, token: str, phone_number_id: str, http: httpx.Client | None = None):
        self._token = token
        self._phone_number_id = phone_number_id
        self._http = http or httpx.Client(timeout=20)

    @classmethod
    def from_settings(cls, settings: Settings) -> WhatsAppClient:
        return cls(settings.whatsapp_access_token.strip(), settings.whatsapp_phone_number_id)

    def _post(self, payload: dict[str, Any]) -> str:
        url = f"{GRAPH_URL}/{self._phone_number_id}/messages"
        headers = {"Authorization": f"Bearer {self._token}"}
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._http.post(url, json=payload, headers=headers)
            except httpx.HTTPError as exc:
                logger.warning("WhatsApp: falha de rede (tentativa %s): %s",
                               attempt, type(exc).__name__)
            else:
                if response.status_code < 400:
                    return response.json()["messages"][0]["id"]
                error = response.json().get("error", {}) if response.content else {}
                logger.warning("WhatsApp: HTTP %s, código %s (tentativa %s)",
                               response.status_code, error.get("code"), attempt)
                # Erros 4xx (exceto limite de taxa) não melhoram repetindo
                if response.status_code < 500 and response.status_code != 429:
                    raise WhatsAppError(error.get("message", "Envio recusado"))
            if attempt < MAX_ATTEMPTS:
                time.sleep(2 ** attempt)
        raise WhatsAppError("Não consegui enviar a mensagem pelo WhatsApp.")

    def send_text(self, to: str, body: str) -> str:
        return self._post({
            "messaging_product": "whatsapp",
            "to": digits(to),
            "type": "text",
            "text": {"body": body[:4096]},
        })

    def send_image(self, to: str, image: bytes, caption: str = "",
                   mime_type: str = "image/jpeg") -> str:
        """Sobe a imagem como mídia e envia com legenda."""
        upload = self._http.post(
            f"{GRAPH_URL}/{self._phone_number_id}/media",
            headers={"Authorization": f"Bearer {self._token}"},
            data={"messaging_product": "whatsapp", "type": mime_type},
            files={"file": ("card.jpg", image, mime_type)},
        )
        if upload.status_code >= 400:
            raise WhatsAppError("Não consegui enviar a imagem para o WhatsApp.")
        media_id = upload.json()["id"]
        return self._post({
            "messaging_product": "whatsapp",
            "to": digits(to),
            "type": "image",
            "image": {"id": media_id, "caption": caption[:1024]},
        })

    def send_template(self, to: str, name: str, language: str = "pt_BR",
                      components: list[dict] | None = None) -> str:
        template: dict[str, Any] = {"name": name, "language": {"code": language}}
        if components:
            template["components"] = components
        return self._post({
            "messaging_product": "whatsapp",
            "to": digits(to),
            "type": "template",
            "template": template,
        })
