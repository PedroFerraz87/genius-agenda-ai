"""Worker de lembretes.

A cada ciclo (30 s): envia os lembretes vencidos, relendo o evento no Google
antes de cada envio. A cada N ciclos (5 min): reconcilia com a agenda, para
pegar eventos criados, movidos ou excluídos direto no Google Agenda.

O primeiro alerta de cada evento vai com briefing e card visual; os demais,
só texto. Qualquer falha no visual cai para o texto, e qualquer erro
inesperado conta como tentativa falha, para o lembrete nunca ficar preso.
"""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Reminder
from app.integrations.google_calendar import (
    CalendarError,
    EventNotFound,
    GoogleCalendarClient,
)
from app.integrations.whatsapp import WhatsAppError
from app.services import reminder_service as rs
from app.visual.service import VisualService

logger = logging.getLogger(__name__)


def _deliver(session: Session, calendar: GoogleCalendarClient, sender, reply_to: str,
             offsets: list[int], now: datetime, visual: VisualService | None,
             reminder: Reminder) -> bool:
    try:
        event = calendar.get_event(reminder.event_id)
    except EventNotFound:
        rs.mark_canceled(session, reminder, "evento excluído")
        return False
    except CalendarError as exc:
        rs.mark_failed_attempt(session, reminder, f"google: {exc}", now)
        return False

    if event.start != reminder.start_utc:
        rs.mark_canceled(session, reminder, "evento remarcado")
        rs.sync_event(session, event, offsets, now)
        return False
    if event.start <= now:
        rs.mark_canceled(session, reminder, "evento já começou")
        return False

    text = rs.reminder_text(event, reminder.offset_min)
    try:
        if visual is not None and rs.is_first_for_event(session, reminder):
            briefing = visual.build_briefing(event, now)
            card = visual.build_card(event, briefing)
            outcome = visual.send(sender, reply_to, f"{text}\n\n{briefing.text}", card)
            if outcome == "failed":
                raise WhatsAppError("envio do lembrete com briefing falhou")
        else:
            sender.send_text(reply_to, text)
    except WhatsAppError as exc:
        rs.mark_failed_attempt(session, reminder, f"whatsapp: {exc}", now)
        return False

    rs.mark_sent(session, reminder, now)
    logger.info("Lembrete enviado: %s (%s min antes)", event.summary, reminder.offset_min)
    return True


def process_due(session: Session, calendar: GoogleCalendarClient, sender, reply_to: str,
                offsets: list[int], now: datetime, visual: VisualService | None = None) -> int:
    """Envia os lembretes vencidos. Devolve quantos foram enviados."""
    sent = 0
    for reminder in rs.due_reminders(session, now):
        if not rs.claim(session, reminder):
            continue
        try:
            if _deliver(session, calendar, sender, reply_to, offsets, now, visual, reminder):
                sent += 1
        except Exception as exc:  # nunca deixar o lembrete preso em "sending"
            logger.exception("Erro inesperado ao enviar o lembrete %s", reminder.id)
            rs.mark_failed_attempt(session, reminder, f"inesperado: {type(exc).__name__}", now)
    return sent


def reconcile(session: Session, calendar: GoogleCalendarClient, offsets: list[int],
              now: datetime) -> dict[str, int]:
    """Alinha os lembretes com o que está na agenda hoje."""
    until = rs.horizon(now, offsets)
    events = {e.id: e for e in calendar.list_events(now, until)}

    created = sum(rs.sync_event(session, e, offsets, now) for e in events.values())
    canceled = 0
    for reminder in rs.pending_in_window(session, until):
        if reminder.event_id in events:
            continue  # sync_event acima já tratou remarcação
        try:
            event = calendar.get_event(reminder.event_id)
        except EventNotFound:
            rs.mark_canceled(session, reminder, "evento excluído")
            canceled += 1
        except CalendarError:
            continue
        else:
            if event.start != reminder.start_utc:
                rs.mark_canceled(session, reminder, "evento remarcado")
                rs.sync_event(session, event, offsets, now)
                canceled += 1
    return {"events": len(events), "created": created, "canceled": canceled}


class ReminderWorker:
    def __init__(self, settings: Settings, session_factory, calendar_factory, sender_factory,
                 visual: VisualService | None = None):
        self.settings = settings
        self.session_factory = session_factory
        self.calendar_factory = calendar_factory
        self.sender_factory = sender_factory
        self.visual = visual
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="reminder-worker", daemon=True)
        self._calendar: GoogleCalendarClient | None = None

    def start(self) -> None:
        with self.session_factory() as session:
            stale = rs.reset_stale_sending(session)
        if stale:
            logger.warning("Lembretes: %s alerta(s) voltaram para a fila após queda", stale)
        logger.info("Lembretes: verificando a cada %ss, reconciliando a cada %s min",
                    self.settings.reminder_poll_seconds, self.settings.reconcile_minutes)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _calendar_client(self) -> GoogleCalendarClient:
        if self._calendar is None:
            self._calendar = self.calendar_factory()
        return self._calendar

    def tick(self, now: datetime, do_reconcile: bool) -> None:
        with self.session_factory() as session:
            offsets = rs.get_offsets(session, self.settings.reminder_offsets)
            calendar = self._calendar_client()
            if do_reconcile:
                logger.info("Reconciliação: %s", reconcile(session, calendar, offsets, now))
            process_due(session, calendar, self.sender_factory(),
                        self.settings.whatsapp_allowed_number, offsets, now, self.visual)

    def _run(self) -> None:
        every = max(1, (self.settings.reconcile_minutes * 60) // self.settings.reminder_poll_seconds)
        cycle = 0
        while not self._stop.is_set():
            try:
                self.tick(datetime.now(UTC), do_reconcile=cycle % every == 0)
            except Exception:
                logger.exception("Falha no worker de lembretes")
                self._calendar = None  # força recriar o cliente no próximo ciclo
            cycle += 1
            self._stop.wait(self.settings.reminder_poll_seconds)
