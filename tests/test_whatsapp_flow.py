"""Etapa 6: mensagem recebida -> filtro de número -> idempotência -> resposta."""

import hashlib
import hmac
import json
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

import app.services.message_handler as handler
import app.webhook as webhook
from app.config import get_settings
from app.integrations.whatsapp import (
    WhatsAppClient,
    WhatsAppError,
    phone_variants,
    same_phone,
)
from app.main import app

SECRET = "segredo-de-teste"


class FakeWhatsApp:
    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def send_text(self, to: str, body: str) -> str:
        self.sent.append((to, body))
        return "wamid.resposta"


@pytest.fixture
def fake(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "whatsapp_app_secret", SECRET)
    monkeypatch.setattr(settings, "whatsapp_allowed_number", "5581912345678")
    whatsapp = FakeWhatsApp()
    monkeypatch.setattr(webhook, "get_whatsapp", lambda: whatsapp)
    # O agente é testado em test_agent.py; aqui só o caminho do webhook
    monkeypatch.setattr(handler, "answer", lambda text, phone, wamid, **kw: f"Recebi: {text}")
    return whatsapp


def post_message(client, sender="558112345678", text="oi", wamid=None):
    wamid = wamid or f"wamid.{uuid.uuid4().hex}"
    payload = {"entry": [{"changes": [{"value": {"messages": [{
        "from": sender, "id": wamid, "type": "text", "text": {"body": text}}]}}]}]}
    body = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/webhook", content=body, headers={"X-Hub-Signature-256": signature})


def test_numero_brasileiro_com_e_sem_o_nove_e_o_mesmo():
    assert same_phone("558112345678", "+55 (81) 91234-5678")
    assert phone_variants("5581912345678") == {"5581912345678", "558112345678"}
    assert not same_phone("558112345678", "5581912345679")


def test_mensagem_do_numero_autorizado_recebe_eco_no_numero_cadastrado(fake):
    # A Meta entrega o remetente sem o 9; a resposta vai para o número com o 9
    with TestClient(app) as client:
        response = post_message(client, sender="558112345678", text="Marque reunião amanhã")
    assert response.status_code == 200
    assert fake.sent == [("5581912345678", "Recebi: Marque reunião amanhã")]


def test_webhook_repetido_responde_uma_vez_so(fake):
    wamid = f"wamid.{uuid.uuid4().hex}"
    with TestClient(app) as client:
        post_message(client, wamid=wamid)
        second = post_message(client, wamid=wamid)
    assert second.status_code == 200
    assert len(fake.sent) == 1


def test_numero_desconhecido_e_ignorado(fake):
    with TestClient(app) as client:
        response = post_message(client, sender="5511912345678")
    assert response.status_code == 200
    assert fake.sent == []


def test_mensagem_que_nao_e_texto_recebe_aviso():
    whatsapp = FakeWhatsApp()
    handler.handle_message({"type": "audio", "id": "x"}, whatsapp, "5581912345678")
    assert whatsapp.sent == [("5581912345678", handler.NOT_TEXT)]


def test_cliente_envia_texto_e_nao_repete_erro_4xx():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            return httpx.Response(200, json={"messages": [{"id": "wamid.ok"}]})
        return httpx.Response(400, json={"error": {"code": 131030, "message": "not allowed"}})

    client = WhatsAppClient("token", "123", http=httpx.Client(transport=httpx.MockTransport(handler)))

    assert client.send_text("+55 81 91234-5678", "olá") == "wamid.ok"
    assert calls[0]["to"] == "5581912345678" and calls[0]["text"] == {"body": "olá"}
    with pytest.raises(WhatsAppError, match="not allowed"):
        client.send_text("5581912345678", "de novo")
    assert len(calls) == 2  # 4xx não é repetido
