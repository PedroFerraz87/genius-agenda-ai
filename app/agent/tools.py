"""Ferramentas que a IA pode chamar. As regras de segurança ficam aqui, em código.

- Criar exige data e hora exatas (a IA pergunta se faltar).
- Conflito de horário é avisado antes de criar ou mover, com sugestões de
  horários livres.
- Excluir só registra uma ação pendente; quem executa é a confirmação "sim",
  tratada fora da IA (app/services/conversation_service.py).
- Toda resposta vem do retorno real do Google.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.integrations.google_calendar import CalendarEvent, GoogleCalendarClient
from app.services import reminder_service
from app.services.conversation_service import create_pending_delete
from app.services.reminder_service import WEEKDAYS_SHORT
from app.visual.service import VisualService

logger = logging.getLogger(__name__)

DEFAULT_DURATION_MIN = 60
WORK_START_HOUR, WORK_END_HOUR = 8, 20
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_events",
            "description": "Lista eventos da agenda entre duas datas (inclusive). Use para "
                           "consultar a agenda (dia, semana, mês) e para achar o evento antes de "
                           "alterar, excluir ou preparar um briefing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "start_date": {"type": "string", "description": "Data inicial AAAA-MM-DD"},
                    "end_date": {"type": "string", "description": "Data final AAAA-MM-DD"},
                    "query": {"type": "string", "description": "Texto opcional para filtrar pelo título"},
                },
                "required": ["start_date", "end_date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_free_slots",
            "description": "Encontra horários livres na agenda, para sugerir quando marcar ou "
                           "remarcar algo.",
            "parameters": {
                "type": "object",
                "properties": {
                    "start_date": {"type": "string", "description": "AAAA-MM-DD"},
                    "end_date": {"type": "string", "description": "AAAA-MM-DD"},
                    "duration_minutes": {"type": "integer", "description": "Padrão 60"},
                    "earliest_hour": {"type": "integer", "description": "Hora inicial do dia (padrão 8)"},
                    "latest_hour": {"type": "integer", "description": "Hora final do dia (padrão 20)"},
                    "max_results": {"type": "integer", "description": "Padrão 5"},
                },
                "required": ["start_date", "end_date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_event",
            "description": "Cria um evento. Só chame com data E hora informadas pelo usuário.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "start": {"type": "string", "description": "Início local AAAA-MM-DDTHH:MM"},
                    "duration_minutes": {"type": "integer", "description": "Padrão 60"},
                    "description": {"type": "string"},
                    "location": {"type": "string"},
                    "attendees": {"type": "array", "items": {"type": "string"},
                                  "description": "E-mails dos participantes. Só inclua e-mails que "
                                                 "o usuário informou; nomes vão na descrição."},
                    "allow_conflict": {"type": "boolean",
                                       "description": "true só depois que o usuário aceitar o conflito"},
                },
                "required": ["title", "start"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_event",
            "description": "Altera um evento existente (use o id de list_events): título, horário, "
                           "duração, descrição, local ou participantes. Mudando só o início, a "
                           "duração é mantida.",
            "parameters": {
                "type": "object",
                "properties": {
                    "event_id": {"type": "string"},
                    "title": {"type": "string"},
                    "start": {"type": "string", "description": "Novo início AAAA-MM-DDTHH:MM"},
                    "duration_minutes": {"type": "integer"},
                    "description": {"type": "string"},
                    "location": {"type": "string"},
                    "attendees": {"type": "array", "items": {"type": "string"},
                                  "description": "Lista completa de e-mails (substitui a atual)"},
                    "allow_conflict": {"type": "boolean"},
                },
                "required": ["event_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_delete_event",
            "description": "Pede a exclusão de um evento (use o id de list_events). NÃO exclui: "
                           "registra o pedido e você deve perguntar ao usuário se confirma (sim/não).",
            "parameters": {
                "type": "object",
                "properties": {"event_id": {"type": "string"}},
                "required": ["event_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "prepare_briefing",
            "description": "Prepara o usuário para um evento: classifica o compromisso, gera um "
                           "briefing curto e envia um card visual pelo WhatsApp.",
            "parameters": {
                "type": "object",
                "properties": {"event_id": {"type": "string"}},
                "required": ["event_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_reminder_settings",
            "description": "Mostra com quanta antecedência os lembretes são enviados.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_reminder_offsets",
            "description": "Define a antecedência dos lembretes, em minutos antes do evento "
                           "(ex.: [1440, 60, 15] = 24h, 1h e 15 min). Substitui a lista atual.",
            "parameters": {
                "type": "object",
                "properties": {"minutes": {"type": "array", "items": {"type": "integer"}}},
                "required": ["minutes"],
            },
        },
    },
]


def format_event(event: CalendarEvent) -> str:
    if event.all_day:
        return f"{event.summary} — {event.start:%d/%m} (dia inteiro)"
    return f"{event.summary} — {event.start:%d/%m %H:%M}–{event.end:%H:%M}"


def format_slot(start: datetime, end: datetime) -> str:
    return f"{WEEKDAYS_SHORT[start.weekday()]} {start:%d/%m} {start:%H:%M}–{end:%H:%M}"


def _event_dict(event: CalendarEvent) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": event.id,
        "title": event.summary,
        "start": event.start.strftime("%Y-%m-%dT%H:%M"),
        "end": event.end.strftime("%Y-%m-%dT%H:%M"),
        "all_day": event.all_day,
        "text": format_event(event),
    }
    if event.location:
        data["location"] = event.location
    if event.attendees:
        data["attendees"] = list(event.attendees)
    return data


def _validate_emails(attendees: list[str] | None) -> list[str] | None:
    if attendees is None:
        return None
    cleaned = [a.strip() for a in attendees if a and a.strip()]
    invalid = [a for a in cleaned if not EMAIL_RE.match(a)]
    if invalid:
        raise ValueError(f"participantes precisam ser e-mails válidos: {', '.join(invalid)}")
    return cleaned


class ToolExecutor:
    def __init__(self, calendar: GoogleCalendarClient, session: Session, phone: str,
                 idempotency_key: str, now: datetime, default_offsets: list[int] | None = None,
                 sender=None, visual: VisualService | None = None):
        self.calendar = calendar
        self.session = session
        self.phone = phone
        self.idempotency_key = idempotency_key
        self.now = now
        self.default_offsets = default_offsets or [1440, 60, 15]
        self.sender = sender
        self.visual = visual
        self._creates = 0

    # -- apoio

    @property
    def tz(self) -> ZoneInfo:
        return self.calendar.tzinfo

    @property
    def offsets(self) -> list[int]:
        return reminder_service.get_offsets(self.session, self.default_offsets)

    def _schedule_reminders(self, event: CalendarEvent) -> None:
        reminder_service.sync_event(self.session, event, self.offsets, self.now)

    def _parse_local(self, value: str) -> datetime:
        parsed = datetime.fromisoformat(value.strip())
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=self.tz)

    def _conflicts(self, start: datetime, end: datetime, ignore_id: str | None = None):
        return [
            e for e in self.calendar.list_events(start, end)
            if e.id != ignore_id and not e.all_day and e.start < end and e.end > start
        ]

    def _next_quarter(self) -> datetime:
        rounded = self.now.replace(second=0, microsecond=0)
        extra = (15 - rounded.minute % 15) % 15
        return rounded + timedelta(minutes=extra)

    def _free_slots(self, day: date, duration: timedelta, earliest: int, latest: int,
                    after: datetime | None = None, limit: int = 5,
                    ignore_id: str | None = None) -> list[tuple[datetime, datetime]]:
        day_start = datetime.combine(day, time(earliest), self.tz)
        day_end = datetime.combine(day, time(latest), self.tz)
        busy = sorted((e for e in self.calendar.list_events(day_start, day_end)
                       if not e.all_day and e.id != ignore_id), key=lambda e: e.start)
        cursor = max(day_start, self._next_quarter(), after or day_start)
        step = max(duration, timedelta(hours=1))
        slots: list[tuple[datetime, datetime]] = []
        for event in busy:
            while cursor + duration <= min(event.start, day_end) and len(slots) < limit:
                slots.append((cursor, cursor + duration))
                cursor += step
            cursor = max(cursor, event.end)
        while cursor + duration <= day_end and len(slots) < limit:
            slots.append((cursor, cursor + duration))
            cursor += step
        return slots

    def _suggestions(self, begin: datetime, duration: timedelta,
                     ignore_id: str | None = None) -> list[dict[str, str]]:
        """Até 3 horários livres: no mesmo dia depois do pedido, ou no dia seguinte."""
        slots = self._free_slots(begin.date(), duration, WORK_START_HOUR, WORK_END_HOUR,
                                 after=begin, limit=3, ignore_id=ignore_id)
        if not slots:
            slots = self._free_slots(begin.date() + timedelta(days=1), duration,
                                     WORK_START_HOUR, WORK_END_HOUR, limit=3, ignore_id=ignore_id)
        return [{"start": s.strftime("%Y-%m-%dT%H:%M"), "text": format_slot(s, e)} for s, e in slots]

    def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            return {"error": f"Ferramenta desconhecida: {name}"}
        try:
            return handler(**args)
        except (TypeError, ValueError) as exc:
            return {"error": f"Parâmetros inválidos: {exc}"}

    # -- consulta

    def _tool_list_events(self, start_date: str, end_date: str, query: str | None = None):
        first = datetime.combine(date.fromisoformat(start_date), time(0), self.tz)
        last = datetime.combine(date.fromisoformat(end_date), time(0), self.tz) + timedelta(days=1)
        events = self.calendar.list_events(first, last, query=query or None)
        return {"count": len(events), "events": [_event_dict(e) for e in events]}

    def _tool_find_free_slots(self, start_date: str, end_date: str, duration_minutes: int = 60,
                              earliest_hour: int = WORK_START_HOUR, latest_hour: int = WORK_END_HOUR,
                              max_results: int = 5):
        if not 0 <= earliest_hour < latest_hour <= 24:
            raise ValueError("faixa de horas inválida")
        duration = timedelta(minutes=duration_minutes or DEFAULT_DURATION_MIN)
        day, last = date.fromisoformat(start_date), date.fromisoformat(end_date)
        slots: list[tuple[datetime, datetime]] = []
        while day <= last and len(slots) < max_results:
            slots += self._free_slots(day, duration, earliest_hour, latest_hour,
                                      limit=max_results - len(slots))
            day += timedelta(days=1)
        return {"count": len(slots),
                "slots": [{"start": s.strftime("%Y-%m-%dT%H:%M"), "end": e.strftime("%Y-%m-%dT%H:%M"),
                           "text": format_slot(s, e)} for s, e in slots]}

    # -- escrita

    def _tool_create_event(self, title: str, start: str, duration_minutes: int | None = None,
                           description: str | None = None, location: str | None = None,
                           attendees: list[str] | None = None, allow_conflict: bool = False):
        begin = self._parse_local(start)
        duration = timedelta(minutes=duration_minutes or DEFAULT_DURATION_MIN)
        end = begin + duration
        emails = _validate_emails(attendees)
        if begin < self.now - timedelta(minutes=5):
            return {"error": "Esse horário já passou. Confirme a data com o usuário."}
        if not allow_conflict:
            clashes = self._conflicts(begin, end)
            if clashes:
                return {"status": "conflict", "conflicts": [format_event(e) for e in clashes],
                        "suggestions": self._suggestions(begin, duration),
                        "hint": "Avise o conflito, ofereça as sugestões e pergunte como seguir."}
        self._creates += 1
        event = self.calendar.create_event(
            title, begin, end, description=description, location=location, attendees=emails,
            idempotency_key=f"{self.idempotency_key}:{self._creates}",
        )
        self._schedule_reminders(event)
        return {"status": "created", "event": _event_dict(event),
                "reminders": [reminder_service.describe_offset(o) for o in self.offsets]}

    def _tool_update_event(self, event_id: str, title: str | None = None, start: str | None = None,
                           duration_minutes: int | None = None, description: str | None = None,
                           location: str | None = None, attendees: list[str] | None = None,
                           allow_conflict: bool = False):
        current = self.calendar.get_event(event_id)
        emails = _validate_emails(attendees)
        new_start = self._parse_local(start) if start else None
        if duration_minutes and new_start is None:
            new_start = current.start
        new_end = None
        if new_start is not None:
            length = (timedelta(minutes=duration_minutes) if duration_minutes
                      else current.end - current.start)
            new_end = new_start + length
            if not allow_conflict:
                clashes = self._conflicts(new_start, new_end, ignore_id=event_id)
                if clashes:
                    return {"status": "conflict", "conflicts": [format_event(e) for e in clashes],
                            "suggestions": self._suggestions(new_start, length, ignore_id=event_id),
                            "hint": "Avise o conflito, ofereça as sugestões e pergunte como seguir."}
        if all(v is None for v in (title, new_start, description, location, emails)):
            return {"error": "Nada para alterar."}
        event = self.calendar.update_event(event_id, summary=title, start=new_start, end=new_end,
                                           description=description, location=location,
                                           attendees=emails)
        self._schedule_reminders(event)
        return {"status": "updated", "before": format_event(current), "event": _event_dict(event)}

    def _tool_request_delete_event(self, event_id: str):
        event = self.calendar.get_event(event_id)
        create_pending_delete(self.session, self.phone, event.id, format_event(event), self.now)
        return {"status": "awaiting_confirmation", "event": format_event(event),
                "hint": "Pergunte: 'Confirma a exclusão de <evento>? Responda sim ou não.'"}

    # -- briefing (Módulo 5)

    def _tool_prepare_briefing(self, event_id: str):
        event = self.calendar.get_event(event_id)
        if self.visual is None:
            return {"error": "O briefing está desativado nesta instalação."}
        briefing = self.visual.build_briefing(event, self.now)
        result = {"event": format_event(event), "type": briefing.label, "briefing": briefing.text}
        if self.sender is None:
            result["card"] = "unavailable"
            return result
        card = self.visual.build_card(event, briefing)
        caption = f"{format_event(event)}\n\n{briefing.text}"
        result["card"] = VisualService.send(self.sender, self.phone, caption, card)
        return result

    # -- lembretes

    def _tool_get_reminder_settings(self):
        offsets = self.offsets
        return {"offsets_minutes": offsets,
                "text": ", ".join(reminder_service.describe_offset(o) for o in offsets) + " antes"}

    def _tool_set_reminder_offsets(self, minutes: list[int]):
        offsets = reminder_service.set_offsets(self.session, minutes)
        # Reagenda o que está por vir com os novos intervalos
        reminder_service.cancel_all_pending(self.session, "intervalos alterados")
        for event in self.calendar.list_events(self.now, reminder_service.horizon(self.now, offsets)):
            reminder_service.sync_event(self.session, event, offsets, self.now)
        return {"status": "updated", "offsets_minutes": offsets,
                "text": ", ".join(reminder_service.describe_offset(o) for o in offsets) + " antes"}
