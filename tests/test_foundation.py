from datetime import UTC, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.db.models import ProcessedMessage, Reminder
from app.main import app


def make_reminder(start: datetime) -> Reminder:
    return Reminder(
        event_id="evento-1",
        start_utc=start,
        offset_min=15,
        due_at=start - timedelta(minutes=15),
    )


def test_health():
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_reminder_duplicado_e_bloqueado(session):
    start = datetime(2026, 11, 2, 17, 0, tzinfo=UTC)
    session.add(make_reminder(start))
    session.commit()

    session.add(make_reminder(start))
    with pytest.raises(IntegrityError):
        session.commit()


def test_mesmo_evento_em_novo_horario_gera_novo_lembrete(session):
    start = datetime(2026, 11, 2, 17, 0, tzinfo=UTC)
    session.add(make_reminder(start))
    session.add(make_reminder(start + timedelta(hours=2)))
    session.commit()

    assert session.query(Reminder).count() == 2


def test_webhook_repetido_e_bloqueado(session):
    session.add(ProcessedMessage(wamid="wamid.123"))
    session.commit()

    session.add(ProcessedMessage(wamid="wamid.123"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_data_com_fuso_volta_em_utc(session):
    brasilia = timezone(timedelta(hours=-3))
    start = datetime(2026, 11, 2, 14, 0, tzinfo=brasilia)
    session.add(make_reminder(start))
    session.commit()
    session.expire_all()

    saved = session.query(Reminder).one()
    assert saved.start_utc == start
    assert saved.start_utc.tzinfo == UTC
