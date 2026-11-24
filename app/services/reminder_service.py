"""Lembretes de eventos: agendamento, cancelamento e textos.

A chave única (event_id, start_utc, offset_min) garante que cada alerta exista
uma vez só. Mudou o horário do evento, os lembretes antigos são cancelados e
novos são criados para o novo horário.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.models import AppState, Reminder
from app.integrations.google_calendar import CalendarEvent

OFFSETS_KEY = "reminder_offsets"
MAX_ATTEMPTS = 3
HORIZON_DAYS = 30  # até onde a reconciliação olha a agenda
WEEKDAYS_SHORT = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


# ---------------------------------------------------------------- intervalos


def get_offsets(session: Session, default: list[int]) -> list[int]:
    row = session.get(AppState, OFFSETS_KEY)
    if row is None:
        return sorted(default, reverse=True)
    return sorted(json.loads(row.value), reverse=True)


def set_offsets(session: Session, offsets: list[int]) -> list[int]:
    cleaned = sorted({int(o) for o in offsets if int(o) > 0}, reverse=True)
    if not cleaned:
        raise ValueError("Informe ao menos um intervalo em minutos, maior que zero")
    row = session.get(AppState, OFFSETS_KEY)
    if row is None:
        session.add(AppState(key=OFFSETS_KEY, value=json.dumps(cleaned)))
    else:
        row.value = json.dumps(cleaned)
    session.commit()
    return cleaned


def describe_offset(minutes: int) -> str:
    if minutes % 1440 == 0:
        days = minutes // 1440
        return "1 dia" if days == 1 else f"{days} dias"
    if minutes % 60 == 0:
        hours = minutes // 60
        return "1 hora" if hours == 1 else f"{hours} horas"
    return f"{minutes} minutos"


def horizon(now: datetime, offsets: list[int]) -> datetime:
    return now + timedelta(days=HORIZON_DAYS, minutes=max(offsets))


# ---------------------------------------------------------------- agendamento


def sync_event(session: Session, event: CalendarEvent, offsets: list[int],
               now: datetime) -> int:
    """Garante lembretes pendentes para o horário atual do evento.

    Lembretes pendentes de um horário anterior são cancelados. Devolve
    quantos lembretes novos foram criados.
    """
    start_utc = event.start
    session.execute(
        update(Reminder)
        .where(Reminder.event_id == event.id, Reminder.status == "pending",
               Reminder.start_utc != start_utc)
        .values(status="canceled", last_error="evento remarcado")
    )
    existing = set(session.scalars(
        select(Reminder.offset_min)
        .where(Reminder.event_id == event.id, Reminder.start_utc == start_utc)
    ))
    created = 0
    for offset in offsets:
        due_at = start_utc - timedelta(minutes=offset)
        if offset in existing or due_at <= now:
            continue
        session.add(Reminder(event_id=event.id, start_utc=start_utc,
                             offset_min=offset, due_at=due_at))
        created += 1
    session.commit()
    return created


def cancel_event(session: Session, event_id: str, reason: str = "evento excluído") -> int:
    result = session.execute(
        update(Reminder)
        .where(Reminder.event_id == event_id, Reminder.status == "pending")
        .values(status="canceled", last_error=reason)
    )
    session.commit()
    return result.rowcount


def cancel_all_pending(session: Session, reason: str) -> int:
    result = session.execute(
        update(Reminder).where(Reminder.status == "pending")
        .values(status="canceled", last_error=reason)
    )
    session.commit()
    return result.rowcount


# ---------------------------------------------------------------- envio


def due_reminders(session: Session, now: datetime) -> list[Reminder]:
    return list(session.scalars(
        select(Reminder)
        .where(Reminder.status == "pending", Reminder.due_at <= now)
        .order_by(Reminder.due_at)
    ))


def claim(session: Session, reminder: Reminder) -> bool:
    """Marca como 'sending' de forma atômica; False se outro processo pegou antes."""
    result = session.execute(
        update(Reminder)
        .where(Reminder.id == reminder.id, Reminder.status == "pending")
        .values(status="sending")
    )
    session.commit()
    return result.rowcount == 1


def mark_sent(session: Session, reminder: Reminder, now: datetime) -> None:
    reminder.status, reminder.sent_at = "sent", now
    session.commit()


def mark_canceled(session: Session, reminder: Reminder, reason: str) -> None:
    reminder.status, reminder.last_error = "canceled", reason
    session.commit()


def mark_failed_attempt(session: Session, reminder: Reminder, error: str,
                        now: datetime) -> None:
    reminder.attempts += 1
    reminder.last_error = error[:500]
    if reminder.attempts >= MAX_ATTEMPTS:
        reminder.status = "failed"
    else:
        reminder.status = "pending"
        reminder.due_at = now + timedelta(seconds=60 * reminder.attempts)
    session.commit()


def reset_stale_sending(session: Session) -> int:
    """Na partida, devolve a 'pending' o que ficou em 'sending' por uma queda do processo."""
    result = session.execute(
        update(Reminder).where(Reminder.status == "sending").values(status="pending")
    )
    session.commit()
    return result.rowcount


def is_first_for_event(session: Session, reminder: Reminder) -> bool:
    """True se nenhum outro lembrete deste evento/horário já foi enviado."""
    previous = session.scalar(
        select(Reminder.id)
        .where(Reminder.event_id == reminder.event_id, Reminder.start_utc == reminder.start_utc,
               Reminder.status == "sent", Reminder.id != reminder.id)
        .limit(1)
    )
    return previous is None


def pending_in_window(session: Session, until: datetime) -> list[Reminder]:
    return list(session.scalars(
        select(Reminder).where(Reminder.status == "pending", Reminder.start_utc <= until)
    ))


# ---------------------------------------------------------------- texto


def reminder_text(event: CalendarEvent, offset_min: int) -> str:
    start = event.start
    when = f"{WEEKDAYS_SHORT[start.weekday()]}, {start:%d/%m}"
    if event.all_day:
        return f"⏰ Lembrete: {event.summary} é {when} (dia inteiro). Falta {describe_offset(offset_min)}."
    where = f"\n📍 {event.location}" if event.location else ""
    return (f"⏰ Lembrete: {event.summary} começa em {describe_offset(offset_min)}.\n"
            f"🗓 {when} às {start:%H:%M}{where}")
