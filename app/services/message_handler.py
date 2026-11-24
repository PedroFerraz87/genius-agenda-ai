"""Trata uma mensagem recebida e responde pelo WhatsApp.

Ordem:
1. Se há uma exclusão aguardando confirmação, "sim"/"não" é resolvido aqui,
   em código, sem passar pela IA.
2. Senão, o agente (IA + ferramentas da agenda) produz a resposta.

Qualquer falha vira uma resposta honesta: nunca dizemos que algo foi feito
sem o retorno real da integração.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import datetime, timedelta

from app.agent.agent import run_agent
from app.agent.tools import ToolExecutor
from app.config import Settings, get_settings
from app.db.session import SessionLocal
from app.integrations.google_calendar import (
    CalendarAuthError,
    CalendarError,
    EventNotFound,
    GoogleCalendarClient,
)
from app.integrations.llm import LLMClient, LLMError
from app.integrations.whatsapp import WhatsAppError
from app.services import conversation_service as conv
from app.services import reminder_service
from app.visual.service import VisualService

logger = logging.getLogger(__name__)

NOT_TEXT = "Por enquanto eu só entendo mensagens de texto."
UNEXPECTED = "Algo deu errado do meu lado e não consegui concluir. Pode tentar de novo?"

_BOLD = re.compile(r"\*\*(.+?)\*\*")
_HEADING = re.compile(r"^#{1,6}\s+", re.MULTILINE)


def to_whatsapp(text: str) -> str:
    """Converte o markdown que a IA às vezes emite para a formatação do WhatsApp."""
    text = text.replace(" ", " ").replace(" ", " ")
    text = _BOLD.sub(r"*\1*", text)
    return _HEADING.sub("", text).strip()


def default_calendar() -> GoogleCalendarClient:
    return GoogleCalendarClient.from_settings(get_settings())


def default_llm() -> LLMClient:
    return LLMClient.from_settings(get_settings())


def default_visual(settings: Settings | None = None,
                   llm_factory: Callable[[], LLMClient] | None = None) -> VisualService | None:
    settings = settings or get_settings()
    if not settings.visual_enabled:
        return None
    return VisualService.from_settings(settings, llm_factory)


def resolve_pending(session, phone: str, text: str, calendar: GoogleCalendarClient,
                    now: datetime) -> str | None:
    pending = conv.get_pending(session, phone, now)
    if pending is None:
        return None
    label = pending.payload.get("label", "o evento")
    if conv.is_yes(text):
        try:
            calendar.delete_event(pending.payload["event_id"])
        except EventNotFound:
            conv.close_pending(session, pending, "failed")
            return f"Esse evento já não existia mais na agenda: {label}."
        conv.close_pending(session, pending, "done")
        reminder_service.cancel_event(session, pending.payload["event_id"])
        return f"Pronto, excluí: {label}."
    if conv.is_no(text):
        conv.close_pending(session, pending, "canceled")
        return f"Ok, não excluí. {label} continua na agenda."
    # Mudou de assunto: a exclusão não acontece
    conv.close_pending(session, pending, "canceled")
    return None


def answer(text: str, phone: str, wamid: str,
           calendar_factory: Callable[[], GoogleCalendarClient] = default_calendar,
           llm_factory: Callable[[], LLMClient] = default_llm,
           now: datetime | None = None,
           sender=None,
           visual: VisualService | None = None) -> str:
    """Produz a resposta para uma mensagem. `sender` permite enviar cards antes do texto."""
    settings = get_settings()
    with SessionLocal() as session:
        try:
            calendar = calendar_factory()
            now = now or datetime.now(calendar.tzinfo)
            reply = resolve_pending(session, phone, text, calendar, now)
            if reply is None:
                history = conv.load_history(
                    session, phone, settings.history_limit, now=now,
                    max_age=timedelta(hours=settings.history_max_hours))
                executor = ToolExecutor(
                    calendar, session, phone, wamid, now,
                    default_offsets=settings.reminder_offsets,
                    sender=sender,
                    visual=visual or default_visual(settings, llm_factory),
                )
                reply = run_agent(text, history, executor, llm_factory())
        except CalendarAuthError:
            logger.error("Google Agenda sem autorização")
            reply = ("Perdi o acesso ao Google Agenda. Peça para o administrador "
                     "rodar a autorização de novo.")
        except CalendarError as exc:
            reply = f"Não consegui acessar a agenda agora: {exc}"
        except LLMError:
            logger.exception("Falha na IA")
            reply = "Estou com dificuldade para entender agora. Tente de novo em instantes."
        except Exception:
            logger.exception("Erro inesperado ao processar a mensagem %s", wamid)
            reply = UNEXPECTED

        reply = to_whatsapp(reply)
        conv.save_message(session, phone, "user", text)
        conv.save_message(session, phone, "assistant", reply)
    return reply


def handle_message(message: dict, whatsapp, reply_to: str) -> None:
    """Responde para `reply_to` (o número cadastrado), não para o `from`.

    No Brasil o `from` pode vir sem o 9 e a Meta recusa esse formato (131030)
    quando a lista de destinatários tem o número com o 9.
    """
    if message.get("type") == "text":
        text = message.get("text", {}).get("body", "").strip()
        reply = (answer(text, reply_to, message.get("id", ""), sender=whatsapp)
                 if text else "Pode repetir?")
    else:
        reply = NOT_TEXT
    try:
        whatsapp.send_text(reply_to, reply)
    except WhatsAppError:
        logger.exception("Não foi possível responder a mensagem %s", message.get("id"))
