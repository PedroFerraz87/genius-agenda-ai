import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app

SECRET = "segredo-de-teste"
VERIFY = "verifica-123"


@pytest.fixture
def client(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "whatsapp_app_secret", SECRET)
    monkeypatch.setattr(settings, "whatsapp_verify_token", VERIFY)
    with TestClient(app) as test_client:
        yield test_client


def sign(body: bytes) -> str:
    return "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()


def test_verificacao_da_meta_devolve_o_challenge(client):
    response = client.get("/webhook", params={
        "hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "42"})
    assert response.status_code == 200
    assert response.text == "42"


def test_verificacao_com_token_errado_e_recusada(client):
    response = client.get("/webhook", params={
        "hub.mode": "subscribe", "hub.verify_token": "errado", "hub.challenge": "42"})
    assert response.status_code == 403


def test_evento_com_assinatura_valida_e_aceito(client, caplog):
    payload = {"entry": [{"changes": [{"value": {"statuses": [{
        "status": "failed", "recipient_id": "558112345678",
        "errors": [{"code": 131030, "title": "Recipient not in allowed list"}]}]}}]}]}
    body = json.dumps(payload).encode()

    with caplog.at_level("INFO"):
        response = client.post("/webhook", content=body,
                               headers={"X-Hub-Signature-256": sign(body)})

    assert response.status_code == 200
    assert "131030" in caplog.text


@pytest.mark.parametrize("header", [None, "sha256=abc", "md5=xyz"])
def test_evento_sem_assinatura_valida_e_recusado(client, header):
    headers = {"X-Hub-Signature-256": header} if header else {}
    response = client.post("/webhook", content=b'{"entry": []}', headers=headers)
    assert response.status_code == 401
