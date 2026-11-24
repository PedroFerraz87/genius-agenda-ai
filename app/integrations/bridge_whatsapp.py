"""Envio pela ponte WhatsApp Web (bridge/index.js), usado pelos lembretes."""

from __future__ import annotations

import base64

import httpx

from app.config import Settings
from app.integrations.whatsapp import WhatsAppError


class BridgeWhatsAppClient:
    def __init__(self, url: str, secret: str, http: httpx.Client | None = None):
        self._url = url.rstrip("/") + "/send"
        self._secret = secret
        self._http = http or httpx.Client(timeout=20)

    @classmethod
    def from_settings(cls, settings: Settings) -> BridgeWhatsAppClient:
        return cls(settings.bridge_url, settings.bridge_secret)

    def _send(self, payload: dict) -> str:
        try:
            response = self._http.post(self._url, json=payload,
                                       headers={"X-Bridge-Secret": self._secret})
        except httpx.HTTPError as exc:
            raise WhatsAppError("A ponte do WhatsApp não está rodando.") from exc
        if response.status_code != 200:
            raise WhatsAppError(response.json().get("error", "Envio recusado pela ponte"))
        return response.json().get("id", "")

    def send_text(self, to: str, body: str) -> str:
        """`to` é ignorado: a ponte sempre envia para a conversa "Você"."""
        return self._send({"text": body})

    def send_image(self, to: str, image: bytes, caption: str = "",
                   mime_type: str = "image/jpeg") -> str:
        return self._send({"image_base64": base64.b64encode(image).decode("ascii"),
                           "mime_type": mime_type, "caption": caption})
