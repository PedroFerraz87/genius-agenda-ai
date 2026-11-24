import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

import app.services.message_handler as handler
from app.config import get_settings
from app.integrations.bridge_whatsapp import BridgeWhatsAppClient
from app.integrations.whatsapp import WhatsAppError
from app.main import app

SECRET = "segredo-ponte"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(get_settings(), "bridge_secret", SECRET)
    monkeypatch.setattr(handler, "answer", lambda text, phone, wamid, **kw: f"Recebi: {text} ({phone})")
    with TestClient(app) as test_client:
        yield test_client


def post(client, text="oi", id_=None, secret=SECRET):
    return client.post("/bridge/message", json={"id": id_ or uuid.uuid4().hex, "text": text},
                       headers={"X-Bridge-Secret": secret})


def test_ponte_recebe_e_devolve_a_resposta(client):
    response = post(client, "O que tenho amanhã?")
    assert response.status_code == 200
    assert response.json() == {"reply": "Recebi: O que tenho amanhã? (self)"}


def test_ponte_com_segredo_errado_e_recusada(client):
    assert post(client, secret="errado").status_code == 401


def test_ponte_nao_processa_a_mesma_mensagem_duas_vezes(client):
    id_ = uuid.uuid4().hex
    assert post(client, id_=id_).json()["reply"]
    assert post(client, id_=id_).json() == {"reply": ""}


def test_cliente_da_ponte_envia_e_trata_ponte_desligada():
    seen = []

    def ok(request):
        seen.append((request.headers["X-Bridge-Secret"], request.content))
        return httpx.Response(200, json={"id": "MSG1"})

    bridge = BridgeWhatsAppClient("http://ponte", "s", http=httpx.Client(transport=httpx.MockTransport(ok)))
    assert bridge.send_text("qualquer", "lembrete") == "MSG1"
    assert seen[0][0] == "s"

    def down(request):
        raise httpx.ConnectError("recusado")

    offline = BridgeWhatsAppClient("http://ponte", "s", http=httpx.Client(transport=httpx.MockTransport(down)))
    with pytest.raises(WhatsAppError, match="não está rodando"):
        offline.send_text("x", "y")
