"""Testes da integração com o Google Agenda, sem rede (respostas simuladas)."""

import json
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import pytest
from googleapiclient.discovery import build
from googleapiclient.http import HttpMockSequence

from app.integrations.google_calendar import (
    CalendarAuthError,
    CalendarError,
    EventNotFound,
    GoogleCalendarClient,
    event_id_for,
    load_credentials,
)

SP = ZoneInfo("America/Sao_Paulo")
CAL_ID = "teste@group.calendar.google.com"


def ok(body: dict) -> tuple[dict, str]:
    return {"status": "200"}, json.dumps(body)


def error(status: int) -> tuple[dict, str]:
    return {"status": str(status)}, json.dumps({"error": {"code": status, "message": "x"}})


def item(event_id="ev1", start="2026-11-05T10:00:00-03:00", end="2026-11-05T10:30:00-03:00",
         summary="Reunião", **extra) -> dict:
    return {
        "id": event_id,
        "summary": summary,
        "start": {"dateTime": start, "timeZone": "America/Sao_Paulo"},
        "end": {"dateTime": end, "timeZone": "America/Sao_Paulo"},
        "updated": "2026-11-04T12:00:00.000Z",
        **extra,
    }


def make_client(responses):
    http = HttpMockSequence(list(responses))
    service = build("calendar", "v3", http=http, static_discovery=True)
    return GoogleCalendarClient(service, CAL_ID, timezone="America/Sao_Paulo"), http


def body_of(http, index):
    return json.loads(http.request_sequence[index][2])


def test_event_id_estavel_e_valido_para_o_google():
    first = event_id_for("wamid.HBgM123")
    assert first == event_id_for("wamid.HBgM123")
    assert first != event_id_for("wamid.outro")
    assert re.fullmatch(r"[0-9a-v]{5,1024}", first)


def test_criar_envia_horario_com_fuso_da_agenda():
    client, http = make_client([ok(item())])
    start = datetime(2026, 11, 5, 10, 0, tzinfo=SP)

    event = client.create_event("Reunião", start, start + timedelta(minutes=30))

    sent = body_of(http, 0)
    assert sent["start"] == {"dateTime": "2026-11-05T10:00:00-03:00", "timeZone": "America/Sao_Paulo"}
    assert "id" not in sent
    assert event.start == start
    assert event.end - event.start == timedelta(minutes=30)


def test_criar_repetido_devolve_evento_existente_sem_duplicar():
    event_id = event_id_for("wamid.1")
    client, http = make_client([error(409), ok(item(event_id=event_id))])
    start = datetime(2026, 11, 5, 10, 0, tzinfo=SP)

    event = client.create_event("Reunião", start, start + timedelta(minutes=30),
                                idempotency_key="wamid.1")

    assert event.id == event_id
    assert body_of(http, 0)["id"] == event_id
    assert http.request_sequence[1][1] == "GET"


def test_criar_rejeita_data_sem_fuso_e_fim_antes_do_inicio():
    client, http = make_client([])
    naive = datetime(2026, 11, 5, 10, 0)
    with pytest.raises(ValueError):
        client.create_event("x", naive, naive + timedelta(hours=1))
    start = datetime(2026, 11, 5, 10, 0, tzinfo=SP)
    with pytest.raises(ValueError):
        client.create_event("x", start, start)
    assert http.request_sequence == []


def test_listar_pagina_ignora_cancelados_e_entende_dia_inteiro():
    all_day = {"id": "ev3", "summary": "Feriado", "start": {"date": "2026-11-15"},
               "end": {"date": "2026-11-16"}}
    client, http = make_client([
        ok({"timeZone": "America/Sao_Paulo", "nextPageToken": "p2",
            "items": [item("ev1"), item("ev2", status="cancelled")]}),
        ok({"timeZone": "America/Sao_Paulo", "items": [all_day]}),
    ])
    start = datetime(2026, 11, 1, tzinfo=SP)

    events = client.list_events(start, start + timedelta(days=30), query="Reunião")

    assert [e.id for e in events] == ["ev1", "ev3"]
    assert events[1].all_day and events[1].start == datetime(2026, 11, 15, tzinfo=SP)
    first_query = parse_qs(urlparse(http.request_sequence[0][0]).query)
    assert first_query["singleEvents"] == ["true"] and first_query["q"] == ["Reunião"]
    assert "pageToken" in parse_qs(urlparse(http.request_sequence[1][0]).query)


def test_mover_so_o_inicio_mantem_a_duracao():
    client, http = make_client([
        ok(item(end="2026-11-05T11:00:00-03:00")),  # GET atual: 1 hora
        ok(item(start="2026-11-06T15:00:00-03:00", end="2026-11-06T16:00:00-03:00")),
    ])

    event = client.update_event("ev1", start=datetime(2026, 11, 6, 15, 0, tzinfo=SP))

    sent = body_of(http, 1)
    assert http.request_sequence[1][1] == "PATCH"
    assert sent["end"]["dateTime"] == "2026-11-06T16:00:00-03:00"
    assert event.end - event.start == timedelta(hours=1)


def test_renomear_nao_mexe_no_horario():
    client, http = make_client([ok(item(summary="Novo nome"))])

    client.update_event("ev1", summary="Novo nome")

    assert body_of(http, 0) == {"summary": "Novo nome"}


def test_excluir_evento_inexistente_vira_event_not_found():
    client, _ = make_client([error(404)])
    with pytest.raises(EventNotFound):
        client.delete_event("nao-existe")


def test_evento_cancelado_conta_como_inexistente():
    client, _ = make_client([ok(item(status="cancelled"))])
    with pytest.raises(EventNotFound):
        client.get_event("ev1")


def test_erro_do_google_vira_calendar_error_com_mensagem_amigavel():
    client, _ = make_client([error(400)])
    start = datetime(2026, 11, 5, 10, 0, tzinfo=UTC)
    with pytest.raises(CalendarError, match="recusou"):
        client.create_event("x", start, start + timedelta(hours=1))


def test_sem_rede_vira_calendar_error_e_nao_erro_generico(monkeypatch):
    """DNS fora do ar: o httplib2 levanta ServerNotFoundError, que não é OSError."""
    from httplib2.error import ServerNotFoundError

    import app.integrations.google_calendar as gc

    monkeypatch.setattr(gc, "NUM_RETRIES", 0)  # sem as esperas entre tentativas

    class OfflineHttp:
        def request(self, *args, **kwargs):
            raise ServerNotFoundError("Unable to find the server at www.googleapis.com")

    service = build("calendar", "v3", http=OfflineHttp(), static_discovery=True)
    client = GoogleCalendarClient(service, CAL_ID, timezone="America/Sao_Paulo")
    now = datetime(2026, 11, 5, 10, 0, tzinfo=UTC)
    with pytest.raises(CalendarError, match="Não consegui falar"):
        client.list_events(now, now + timedelta(days=1))


def test_servidor_sem_token_nao_abre_navegador(tmp_path):
    with pytest.raises(CalendarAuthError, match="autorizar_google"):
        load_credentials(tmp_path / "credentials.json", tmp_path / "token.json")
