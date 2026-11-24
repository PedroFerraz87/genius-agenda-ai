"""Histórico curto da conversa e ações pendentes de confirmação."""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ConversationMessage, PendingAction

PENDING_TTL = timedelta(minutes=10)
HISTORY_MAX_AGE = timedelta(hours=6)

_YES = {"sim", "s", "pode", "confirmo", "confirma", "isso", "ok", "pode sim", "sim pode",
        "claro", "manda", "pode excluir", "exclui", "exclua", "yes"}
_NO = {"nao", "n", "cancela", "cancelar", "deixa", "nao precisa", "melhor nao", "no"}


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z ]", "", text).strip()


def is_yes(text: str) -> bool:
    return _normalize(text) in _YES


def is_no(text: str) -> bool:
    return _normalize(text) in _NO


def load_history(session: Session, phone: str, limit: int, now: datetime | None = None,
                 max_age: timedelta = HISTORY_MAX_AGE) -> list[dict[str, str]]:
    """Últimas mensagens recentes. Mensagens de outro dia levam a data na frente.

    Sem isso a IA se ancora em "hoje" de conversas antigas: um "criado para hoje,
    09/11" de ontem faz "hoje" virar 09/11 na conversa de amanhã. O fuso de `now`
    define o que é "outro dia".
    """
    now = now or datetime.now(UTC)
    rows = session.scalars(
        select(ConversationMessage)
        .where(ConversationMessage.phone == phone,
               ConversationMessage.created_at >= now - max_age)
        .order_by(ConversationMessage.id.desc())
        .limit(limit)
    ).all()
    today = now.date()
    history = []
    for row in reversed(rows):
        when = row.created_at.astimezone(now.tzinfo)
        content = row.content if when.date() == today else f"[{when:%d/%m %H:%M}] {row.content}"
        history.append({"role": row.role, "content": content})
    return history


def save_message(session: Session, phone: str, role: str, content: str) -> None:
    session.add(ConversationMessage(phone=phone, role=role, content=content))
    session.commit()


def get_pending(session: Session, phone: str, now: datetime) -> PendingAction | None:
    return session.scalars(
        select(PendingAction)
        .where(PendingAction.phone == phone, PendingAction.status == "pending",
               PendingAction.expires_at > now)
        .order_by(PendingAction.id.desc())
    ).first()


def create_pending_delete(session: Session, phone: str, event_id: str, label: str,
                          now: datetime) -> None:
    # Só uma pendência por vez: a nova substitui as anteriores
    for old in session.scalars(select(PendingAction).where(
            PendingAction.phone == phone, PendingAction.status == "pending")):
        old.status = "replaced"
    session.add(PendingAction(
        phone=phone, action="delete", payload={"event_id": event_id, "label": label},
        expires_at=now + PENDING_TTL,
    ))
    session.commit()


def close_pending(session: Session, pending: PendingAction, status: str) -> None:
    pending.status = status
    session.commit()
