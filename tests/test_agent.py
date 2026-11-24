"""Agente com IA e Google simulados: regras que ficam em código."""

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.integrations.google_calendar import CalendarEvent, EventNotFound
from app.services import message_handler

TZ = ZoneInfo("America/Recife")
NOW = datetime(2026, 11, 9, 10, 0, tzinfo=TZ)  # segunda-feira
PHONE = "5581912345678"


class FakeCalendar:
    timezone = "America/Recife"
    tzinfo = TZ

    def __init__(self, events=()):
        self.events = {e.id: e for e in events}
        self.created_keys = []

    def list_events(self, start, end, query=None):
        return sorted(
            (e for e in self.events.values() if e.start < end and e.end > start
             and (not query or query.lower() in e.summary.lower())),
            key=lambda e: e.start)

    def get_event(self, event_id, include_cancelled=False):
        if event_id not in self.events:
            raise EventNotFound("não existe")
        return self.events[event_id]

    def create_event(self, summary, start, end, description=None, location=None,
                     attendees=None, idempotency_key=None):
        self.created_keys.append(idempotency_key)
        event = CalendarEvent(id=f"ev{len(self.events) + 1}", summary=summary, start=start, end=end,
                              description=description, location=location,
                              attendees=tuple(attendees or ()))
        self.events[event.id] = event
        return event

    def update_event(self, event_id, summary=None, start=None, end=None, description=None,
                     location=None, attendees=None):
        old = self.get_event(event_id)
        new = CalendarEvent(id=event_id, summary=summary or old.summary,
                            start=start or old.start, end=end or old.end,
                            description=description if description is not None else old.description,
                            location=location if location is not None else old.location,
                            attendees=tuple(attendees) if attendees is not None else old.attendees)
        self.events[event_id] = new
        return new

    def delete_event(self, event_id):
        self.get_event(event_id)
        del self.events[event_id]


class ScriptedLLM:
    """Devolve respostas pré-definidas e guarda o que recebeu."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.seen = []

    def chat(self, messages, tools=None, **kwargs):
        self.seen.append([dict(m) for m in messages])
        return self.replies.pop(0)


def tool_call(name, **args):
    return {"content": "", "tool_calls": [{
        "id": f"call_{name}", "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)}}]}


def final(text):
    return {"content": text}


def event(id_, title, day, hour, minutes=60):
    start = datetime(2026, 11, day, hour, 0, tzinfo=TZ)
    return CalendarEvent(id=id_, summary=title, start=start, end=start + timedelta(minutes=minutes))


def ask(text, calendar, llm, wamid="wamid.1", **kwargs):
    return message_handler.answer(text, PHONE, wamid, calendar_factory=lambda: calendar,
                                  llm_factory=lambda: llm, now=NOW, **kwargs)


@pytest.fixture(autouse=True)
def clean_db(session):
    yield


def test_cria_evento_e_usa_wamid_para_nao_duplicar():
    calendar = FakeCalendar()
    llm = ScriptedLLM(
        tool_call("create_event", title="Reunião com Ana", start="2026-11-10T15:00"),
        final("Reunião com Ana marcada para ter, 10/11, 15:00–16:00."),
    )

    reply = ask("Marque reunião com Ana amanhã às 15h", calendar, llm, wamid="wamid.abc")

    assert "15:00" in reply
    created = calendar.events["ev1"]
    assert created.start == datetime(2026, 11, 10, 15, 0, tzinfo=TZ)
    assert created.end - created.start == timedelta(minutes=60)
    assert calendar.created_keys == ["wamid.abc:1"]
    # A data de hoje e o fuso vão no prompt para resolver "amanhã"
    assert "2026-11-09" in llm.seen[0][0]["content"]


def test_conflito_nao_cria_e_volta_para_a_ia():
    calendar = FakeCalendar([event("ev9", "Dentista", 10, 15)])
    llm = ScriptedLLM(
        tool_call("create_event", title="Reunião", start="2026-11-10T15:30"),
        final("Você já tem Dentista nesse horário. Crio mesmo assim?"),
    )

    ask("Reunião amanhã 15h30", calendar, llm)

    assert list(calendar.events) == ["ev9"]
    tool_result = json.loads(llm.seen[1][-1]["content"])
    assert tool_result["status"] == "conflict"


def test_horario_no_passado_e_recusado():
    calendar = FakeCalendar()
    llm = ScriptedLLM(tool_call("create_event", title="X", start="2026-11-08T09:00"), final("..."))
    ask("marca ontem 9h", calendar, llm)
    assert calendar.events == {}
    assert "error" in json.loads(llm.seen[1][-1]["content"])


def test_excluir_so_acontece_depois_do_sim():
    calendar = FakeCalendar([event("ev1", "Reunião de vendas", 12, 9)])
    llm = ScriptedLLM(
        tool_call("request_delete_event", event_id="ev1"),
        final("Confirma a exclusão de Reunião de vendas — 12/11 09:00? Responda sim ou não."),
    )

    ask("Cancele a reunião de vendas", calendar, llm)
    assert "ev1" in calendar.events  # ainda não excluiu

    reply = ask("sim", calendar, ScriptedLLM())  # nem passa pela IA
    assert "ev1" not in calendar.events
    assert "excluí" in reply


def test_responder_nao_cancela_a_exclusao():
    calendar = FakeCalendar([event("ev1", "Reunião de vendas", 12, 9)])
    ask("Cancele a reunião", calendar, ScriptedLLM(
        tool_call("request_delete_event", event_id="ev1"), final("Confirma?")))

    reply = ask("não", calendar, ScriptedLLM())

    assert "ev1" in calendar.events
    assert "não excluí" in reply


def test_mudar_de_assunto_descarta_a_exclusao_pendente():
    calendar = FakeCalendar([event("ev1", "Reunião de vendas", 12, 9)])
    ask("Cancele a reunião", calendar, ScriptedLLM(
        tool_call("request_delete_event", event_id="ev1"), final("Confirma?")))

    ask("o que tenho amanhã?", calendar, ScriptedLLM(final("Nada amanhã.")))
    ask("sim", calendar, ScriptedLLM(final("Sim o quê?")))

    assert "ev1" in calendar.events


def test_mover_mantem_duracao_e_lista_antes():
    calendar = FakeCalendar([event("ev1", "Reunião com Ana", 12, 9, minutes=30)])
    llm = ScriptedLLM(
        tool_call("list_events", start_date="2026-11-12", end_date="2026-11-12", query="Ana"),
        tool_call("update_event", event_id="ev1", start="2026-11-12T17:00"),
        final("Reunião com Ana movida para qui, 12/11, 17:00–17:30."),
    )

    ask("Mude a reunião com a Ana para 17h", calendar, llm)

    moved = calendar.events["ev1"]
    assert moved.start.hour == 17 and moved.end - moved.start == timedelta(minutes=30)


def test_historico_da_conversa_vai_para_a_ia():
    calendar = FakeCalendar()
    ask("oi", calendar, ScriptedLLM(final("Olá! Como posso ajudar?")))
    llm = ScriptedLLM(final("..."))
    ask("e amanhã?", calendar, llm)
    roles = [m["role"] for m in llm.seen[0]]
    assert roles == ["system", "user", "assistant", "system", "user"]
    # Com histórico, a data de hoje é repetida logo antes da pergunta atual
    assert "Hoje = 2026-11-09; amanhã = 2026-11-10" in llm.seen[0][3]["content"]


def test_sem_historico_nao_ha_lembrete_de_data():
    llm = ScriptedLLM(final("Olá!"))
    ask("oi", FakeCalendar(), llm)
    assert [m["role"] for m in llm.seen[0]] == ["system", "user"]


def test_historico_antigo_fica_de_fora_e_o_de_outro_dia_vem_datado(session):
    """Um "criado para hoje" de ontem não pode fazer a IA achar que hoje é ontem."""
    from app.db.models import ConversationMessage
    from app.services import conversation_service as conv

    session.add_all([
        ConversationMessage(phone=PHONE, role="user", content="oi de anteontem",
                            created_at=NOW - timedelta(days=2)),
        ConversationMessage(phone=PHONE, role="assistant", content="criado para hoje",
                            created_at=NOW - timedelta(hours=11)),  # 08/11 23:00
        ConversationMessage(phone=PHONE, role="user", content="e amanhã?",
                            created_at=NOW - timedelta(minutes=5)),
    ])
    session.commit()
    history = conv.load_history(session, PHONE, 12, now=NOW, max_age=timedelta(hours=12))
    assert [m["content"] for m in history] == ["[08/11 23:00] criado para hoje", "e amanhã?"]


def test_resposta_usa_formatacao_do_whatsapp():
    calendar = FakeCalendar()
    reply = ask("o que tenho hoje?", calendar,
                ScriptedLLM(final("## Hoje\n**Reunião** 14:00 – 15:00")))
    assert reply == "Hoje\n*Reunião* 14:00 – 15:00"
