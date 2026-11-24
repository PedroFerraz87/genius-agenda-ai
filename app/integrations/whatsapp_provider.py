"""Escolha do provedor de WhatsApp pela configuração (WHATSAPP_PROVIDER).

Todos os provedores expõem a mesma interface mínima (MessageSender), então o
resto do sistema não sabe por onde a mensagem sai.
"""

from __future__ import annotations

from typing import Protocol

from app.config import Settings, get_settings


class MessageSender(Protocol):
    def send_text(self, to: str, body: str) -> str: ...

    def send_image(self, to: str, image: bytes, caption: str = "",
                   mime_type: str = "image/jpeg") -> str: ...


def get_whatsapp(settings: Settings | None = None) -> MessageSender:
    settings = settings or get_settings()
    provider = settings.whatsapp_provider.lower()
    if provider == "bridge":
        from app.integrations.bridge_whatsapp import BridgeWhatsAppClient
        return BridgeWhatsAppClient.from_settings(settings)
    if provider == "meta":
        from app.integrations.whatsapp import WhatsAppClient
        return WhatsAppClient.from_settings(settings)
    raise ValueError(f"WHATSAPP_PROVIDER desconhecido: {settings.whatsapp_provider!r} (use bridge ou meta)")
