"""Nível Avançado e Módulo 5 pelo chat: sugestões, horários livres, participantes, briefing."""

import json

from app.visual.service import VisualService
from tests.test_agent import FakeCalendar, ScriptedLLM, ask, event, final, tool_call
from tests.test_visual import BrokenLLM, NoImageGen, RecordingSender


def tool_result(llm, index=1):
    return json.loads(llm.seen[index][-1]["content"])


def test_conflito_traz_sugestoes_de_horarios_livres():
    calendar = FakeCalendar([event("ev9", "Dentista", 10, 15)])
    llm = ScriptedLLM(tool_call("create_event", title="Reunião", start="2026-11-10T15:30"),
                      final("Conflito com Dentista. Sugestões: 16:00, 17:00 ou 18:00."))

    ask("Reunião amanhã 15h30", calendar, llm)

    result = tool_result(llm)
    assert result["status"] == "conflict"
    assert [s["start"] for s in result["suggestions"]] == [
        "2026-11-10T16:00", "2026-11-10T17:00", "2026-11-10T18:00"]
    assert list(calendar.events) == ["ev9"]


def test_find_free_slots_respeita_eventos_e_janela():
    calendar = FakeCalendar([event("a", "A", 12, 9), event("b", "B", 12, 14)])
    llm = ScriptedLLM(tool_call("find_free_slots", start_date="2026-11-12", end_date="2026-11-12",
                                duration_minutes=60, earliest_hour=8, latest_hour=12), final("..."))

    ask("Quando tenho tempo livre quinta de manhã?", calendar, llm)

    slots = tool_result(llm)["slots"]
    assert [s["start"][-5:] for s in slots] == ["08:00", "10:00", "11:00"]
    assert slots[0]["text"] == "qui 12/11 08:00–09:00"


def test_cria_com_participantes_local_e_descricao():
    calendar = FakeCalendar()
    llm = ScriptedLLM(tool_call("create_event", title="Reunião com Yuri", start="2026-11-10T14:00",
                                location="Sala 2", description="Alinhar proposta",
                                attendees=["yuri@empresa.com"]), final("ok"))

    ask("Marca reunião com o Yuri amanhã às 14h na sala 2", calendar, llm)

    created = calendar.events["ev1"]
    assert created.location == "Sala 2"
    assert created.attendees == ("yuri@empresa.com",)
    assert created.description == "Alinhar proposta"


def test_participante_sem_email_valido_e_recusado():
    calendar = FakeCalendar()
    llm = ScriptedLLM(tool_call("create_event", title="X", start="2026-11-10T14:00",
                                attendees=["Yuri"]), final("..."))
    ask("marca com o Yuri", calendar, llm)
    assert calendar.events == {} and "e-mails" in tool_result(llm)["error"]


def test_prepare_briefing_envia_card_e_devolve_texto():
    calendar = FakeCalendar([event("ev1", "Entrevista na Acme", 12, 9)])
    sender = RecordingSender()
    llm = ScriptedLLM(
        tool_call("list_events", start_date="2026-11-12", end_date="2026-11-12"),
        tool_call("prepare_briefing", event_id="ev1"),
        final('{"type": "entrevista", "briefing": "Releia a vaga e prepare exemplos."}'),
        final("Enviei o card com o briefing. Boa entrevista!"),
    )

    reply = ask("Me prepara para a entrevista de quinta", calendar, llm, sender=sender,
                visual=VisualService(lambda: llm, NoImageGen()))

    assert "card" in reply.lower()
    assert len(sender.images) == 1 and "Releia a vaga" in sender.images[0][2]
    result = tool_result(llm, 3)
    assert result["card"] == "image" and result["type"] == "Entrevista"


def test_prepare_briefing_sem_sender_devolve_briefing_para_a_resposta():
    calendar = FakeCalendar([event("ev1", "Prova de cálculo", 12, 9)])
    llm = ScriptedLLM(tool_call("prepare_briefing", event_id="ev1"), final("Separe o material."))

    ask("me prepara", calendar, llm, visual=VisualService(lambda: BrokenLLM(), NoImageGen()))

    result = tool_result(llm)
    assert result["card"] == "unavailable" and result["type"] == "Estudo" and result["briefing"]
