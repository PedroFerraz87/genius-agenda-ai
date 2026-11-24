"""Garante que cada mensagem recebida seja processada uma única vez."""

from sqlalchemy.exc import IntegrityError

from app.db.models import ProcessedMessage
from app.db.session import SessionLocal


def claim_message(message_id: str) -> bool:
    """Registra o id da mensagem; False se ela já foi processada (entrega repetida)."""
    with SessionLocal() as session:
        session.add(ProcessedMessage(wamid=message_id))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            return False
    return True
