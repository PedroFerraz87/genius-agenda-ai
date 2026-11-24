"""Lembretes: agendamento, envio sem duplicar, releitura do Google e reconciliação."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db.models import Reminder
from app.integrations.google_calendar import CalendarEvent
from app.integrations.whatsapp import WhatsAppError
from app.services import reminder_service as rs
from app.workers.reminder_worker import process_due, reconcile
from tests.test_agent import (
    NOW,
    FakeCalendar,
    ScriptedLLM,
    ask,
    event,
    final,
    tool_call,
)

OFFSETS = [1440, 60, 15]
TO = "5581912345678"


class FakeSender:
    def __init__(self, fail_times=0):
        self.sent, self.fail_times = [], fail_times

    def send_text(self, to, body):
        if self.fail_times:
            self.fail_times -= 1
            raise WhatsAppError("ponte fora")
        self.sent.append((to, body))
        return "id"


def rows(session, **filters):
    query = select(Reminder)
    for key, value in filters.items():
        query = query.where(getattr(Reminder, key) == value)
    return list(session.scalars(query.order_by(Reminder.offset_min.desc())))


# --------------------------------------------------------------- agendamento


def test_criar_evento_agenda_tres_lembretes(session):
    ev = event("ev1", "Reunião", 12, 9)  # quinta 09:00, 3 dias depois de NOW
    assert rs.sync_event(session, ev, OFFSETS, NOW) == 3
    pending = rows(session, status="pending")
    assert [r.offset_min for r in pending] == [1440, 60, 15]
    assert pending[0].due_at == ev.start - timedelta(days=1)
    # repetir não duplica
    assert rs.sync_event(session, ev, OFFSETS, NOW) == 0
    assert len(rows(session)) == 3


def test_evento_proximo_so_recebe_lembretes_ainda_futuros(session):
    # NOW é 09/11 10:00; evento às 10:30 → só o alerta de 15 min ainda está no futuro
    ev = CalendarEvent(id="ev1", summary="x", start=NOW + timedelta(minutes=30),
                       end=NOW + timedelta(minutes=60))
    assert rs.sync_event(session, ev, OFFSETS, NOW) == 1
    assert [r.offset_min for r in rows(session)] == [15]


def test_mover_evento_cancela_antigos_e_cria_novos(session):
    ev = event("ev1", "Reunião", 12, 9)
    rs.sync_event(session, ev, OFFSETS, NOW)
    moved = event("ev1", "Reunião", 12, 17)
    rs.sync_event(session, moved, OFFSETS, NOW)

    assert len(rows(session, status="canceled")) == 3
    pending = rows(session, status="pending")
    assert len(pending) == 3 and all(r.start_utc == moved.start for r in pending)


def test_excluir_pelo_chat_cancela_lembretes(session):
    calendar = FakeCalendar([event("ev1", "Reunião de vendas", 12, 9)])
    rs.sync_event(session, calendar.events["ev1"], OFFSETS, NOW)
    ask("Cancele a reunião", calendar, ScriptedLLM(
        tool_call("request_delete_event", event_id="ev1"), final("Confirma?")))
    ask("sim", calendar, ScriptedLLM())
    assert rows(session, status="pending") == []
    assert len(rows(session, status="canceled")) == 3


def test_criar_pelo_chat_ja_agenda_lembretes(session):
    calendar = FakeCalendar()
    ask("Marque reunião quinta às 9h", calendar, ScriptedLLM(
        tool_call("create_event", title="Reunião", start="2026-11-12T09:00"), final("ok")))
    assert len(rows(session, event_id="ev1", status="pending")) == 3


# --------------------------------------------------------------- envio


def test_envia_lembrete_vencido_uma_vez_so(session):
    ev = event("ev1", "Dentista", 12, 9)
    calendar = FakeCalendar([ev])
    rs.sync_event(session, ev, OFFSETS, NOW)
    sender = FakeSender()
    at_24h = ev.start - timedelta(hours=24) + timedelta(seconds=5)

    assert process_due(session, calendar, sender, TO, OFFSETS, at_24h) == 1
    assert process_due(session, calendar, sender, TO, OFFSETS, at_24h) == 0
    assert sender.sent == [(TO, rs.reminder_text(ev, 1440))]
    assert "1 dia" in sender.sent[0][1] and "qui, 12/11 às 09:00" in sender.sent[0][1]
    assert [r.status for r in rows(session)] == ["sent", "pending", "pending"]


def test_relê_o_google_antes_de_enviar_e_nao_avisa_horario_antigo(session):
    ev = event("ev1", "Dentista", 12, 9)
    calendar = FakeCalendar([ev])
    rs.sync_event(session, ev, OFFSETS, NOW)
    # Movido direto no Google Agenda, sem passar pelo chat
    calendar.events["ev1"] = event("ev1", "Dentista", 12, 15)
    sender = FakeSender()

    assert process_due(session, calendar, sender, TO, OFFSETS,
                       ev.start - timedelta(hours=24) + timedelta(seconds=5)) == 0
    assert sender.sent == []
    assert len(rows(session, status="canceled")) >= 1
    new = rows(session, status="pending")
    assert all(r.start_utc == calendar.events["ev1"].start for r in new) and len(new) == 3


def test_evento_excluido_no_google_nao_gera_alerta(session):
    ev = event("ev1", "Dentista", 12, 9)
    calendar = FakeCalendar([ev])
    rs.sync_event(session, ev, OFFSETS, NOW)
    del calendar.events["ev1"]
    sender = FakeSender()

    process_due(session, calendar, sender, TO, OFFSETS, ev.start - timedelta(minutes=10))
    assert sender.sent == []
    assert all(r.status == "canceled" for r in rows(session))


def test_pc_desligado_envia_atrasado_se_evento_ainda_nao_comecou(session):
    ev = event("ev1", "Dentista", 12, 9)
    calendar = FakeCalendar([ev])
    rs.sync_event(session, ev, OFFSETS, NOW)
    sender = FakeSender()
    # Religou 10 min antes do evento: os 3 lembretes estão vencidos e saem de uma vez
    assert process_due(session, calendar, sender, TO, OFFSETS, ev.start - timedelta(minutes=10)) == 3
    # Religou depois do evento: nada é enviado
    rs.sync_event(session, event("ev2", "Outro", 12, 9), OFFSETS, NOW)
    calendar.events["ev2"] = event("ev2", "Outro", 12, 9)
    assert process_due(session, calendar, sender, TO, OFFSETS, ev.start + timedelta(minutes=5)) == 0
    assert all(r.status == "canceled" for r in rows(session, event_id="ev2"))


def test_falha_no_envio_tenta_de_novo_e_desiste_na_terceira(session):
    ev = event("ev1", "Dentista", 12, 9)
    calendar = FakeCalendar([ev])
    rs.sync_event(session, ev, [15], NOW)
    sender = FakeSender(fail_times=5)
    t = ev.start - timedelta(minutes=14)

    process_due(session, calendar, sender, TO, [15], t)
    r = rows(session)[0]
    assert r.status == "pending" and r.attempts == 1 and r.due_at > t
    process_due(session, calendar, sender, TO, [15], r.due_at)
    process_due(session, calendar, sender, TO, [15], rows(session)[0].due_at)
    assert rows(session)[0].status == "failed"
    assert sender.sent == []


# --------------------------------------------------------------- reconciliação


def test_reconciliacao_pega_evento_criado_direto_no_google(session):
    calendar = FakeCalendar([event("ev1", "Criado no celular", 12, 9)])
    result = reconcile(session, calendar, OFFSETS, NOW)
    assert result["created"] == 3
    assert len(rows(session, event_id="ev1", status="pending")) == 3


def test_reconciliacao_cancela_excluido_e_remarca_movido(session):
    calendar = FakeCalendar([event("ev1", "A", 12, 9), event("ev2", "B", 13, 9)])
    reconcile(session, calendar, OFFSETS, NOW)
    del calendar.events["ev1"]
    calendar.events["ev2"] = event("ev2", "B", 13, 14)

    result = reconcile(session, calendar, OFFSETS, NOW)

    assert all(r.status == "canceled" for r in rows(session, event_id="ev1"))
    pending_b = rows(session, event_id="ev2", status="pending")
    assert len(pending_b) == 3 and all(r.start_utc == calendar.events["ev2"].start for r in pending_b)
    assert result["canceled"] >= 1


# --------------------------------------------------------------- intervalos


def test_mudar_intervalos_pelo_chat_reagenda(session):
    calendar = FakeCalendar([event("ev1", "Reunião", 12, 9)])
    reconcile(session, calendar, OFFSETS, NOW)
    llm = ScriptedLLM(tool_call("set_reminder_offsets", minutes=[120, 10]),
                      final("Agora aviso 2 horas e 10 minutos antes."))

    ask("Me avise 2 horas e 10 minutos antes", calendar, llm)

    assert rs.get_offsets(session, OFFSETS) == [120, 10]
    assert [r.offset_min for r in rows(session, status="pending")] == [120, 10]
    result = json.loads(llm.seen[1][-1]["content"])
    assert result["text"] == "2 horas, 10 minutos antes"


def test_intervalo_invalido_e_rejeitado(session):
    with pytest.raises(ValueError):
        rs.set_offsets(session, [0, -5])
    assert rs.describe_offset(1440) == "1 dia" and rs.describe_offset(90) == "90 minutos"
