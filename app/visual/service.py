"""Orquestra briefing + card + envio, sempre com caminho de fallback.

Ordem de degradação:
1. IA indisponível → classificação por palavras-chave e briefing padrão.
2. Ilustração indisponível → card com gradiente.
3. Card não montado ou envio de imagem recusado → mensagem de texto.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from app.config import Settings
from app.integrations.google_calendar import CalendarEvent
from app.integrations.image_gen import ImageGenerationError, ImageGenerator
from app.integrations.llm import LLMClient
from app.integrations.whatsapp import WhatsAppError
from app.visual.briefing import (
    Briefing,
    briefing_messages,
    make_briefing,
    parse_briefing,
)
from app.visual.card import render_card
from app.visual.themes import theme_for

logger = logging.getLogger(__name__)

MAX_CAPTION = 1000


class VisualService:
    def __init__(self, llm_factory: Callable[[], LLMClient], image_gen: ImageGenerator):
        self._llm_factory = llm_factory
        self._image_gen = image_gen

    @classmethod
    def from_settings(cls, settings: Settings,
                      llm_factory: Callable[[], LLMClient] | None = None) -> VisualService:
        return cls(llm_factory or (lambda: LLMClient.from_settings(settings)),
                   ImageGenerator.from_settings(settings))

    def build_briefing(self, event: CalendarEvent, now: datetime) -> Briefing:
        """Nunca levanta exceção: sem IA, usa a classificação e o texto padrão."""
        try:
            reply = self._llm_factory().chat(briefing_messages(event, now), json_mode=True)
            type_key, text = parse_briefing(reply.get("content") or "")
            if text is None:
                logger.warning("Briefing: resposta da IA sem JSON válido; usando texto padrão")
            return make_briefing(event, type_key, text, source="ia")
        except Exception as exc:  # LLMError, rede, parsing: o lembrete não pode depender disso
            logger.warning("Briefing: IA indisponível (%s); usando texto padrão", type(exc).__name__)
            return make_briefing(event, None, None, source="padrao")

    def build_card(self, event: CalendarEvent, briefing: Briefing) -> bytes | None:
        """Devolve o JPEG do card ou None se nem o gradiente puder ser montado."""
        theme = theme_for(briefing.type)
        background = None
        try:
            background = self._image_gen.generate(theme.image_prompt)
        except ImageGenerationError as exc:
            logger.warning("Ilustração não gerada (%s); card com gradiente", exc)
        try:
            return render_card(event, theme, background)
        except Exception:
            logger.exception("Falha ao montar o card")
            return None

    @staticmethod
    def send(sender, to: str, caption: str, card: bytes | None) -> str:
        """Envia o card com legenda; se não der, envia só o texto.

        Devolve "image", "text" ou "failed".
        """
        caption = caption[:MAX_CAPTION]
        if card:
            try:
                sender.send_image(to, card, caption)
                return "image"
            except (WhatsAppError, AttributeError, NotImplementedError) as exc:
                logger.warning("Envio da imagem falhou (%s); enviando texto", type(exc).__name__)
        try:
            sender.send_text(to, caption)
            return "text"
        except WhatsAppError:
            logger.exception("Envio do texto também falhou")
            return "failed"
