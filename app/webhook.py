"""Webhook do WhatsApp Cloud API.

GET: verificação feita pela Meta ao cadastrar a URL.
POST: eventos (mensagens recebidas e status de entrega), aceitos só com
assinatura válida. Cada mensagem é processada uma única vez (wamid) e só
do número autorizado; a resposta sai em segundo plano para o webhook
devolver 200 rápido e a Meta não reenviar.
"""

import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from app.config import get_settings
from app.integrations.whatsapp import same_phone
from app.integrations.whatsapp_provider import get_whatsapp
from app.services.idempotency import claim_message
from app.services.message_handler import handle_message

logger = logging.getLogger(__name__)
router = APIRouter()


def signature_is_valid(body: bytes, header: str | None, app_secret: str) -> bool:
    if not header or not header.startswith("sha256=") or not app_secret:
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


@router.get("/webhook", response_class=PlainTextResponse)
def verify(
    mode: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge"),
) -> str:
    expected = get_settings().whatsapp_verify_token
    if mode == "subscribe" and expected and hmac.compare_digest(token, expected):
        logger.info("Webhook verificado pela Meta")
        return challenge
    raise HTTPException(status_code=403, detail="Token de verificação inválido")


def _messages(payload: dict) -> list[dict]:
    return [
        message
        for entry in payload.get("entry", [])
        for change in entry.get("changes", [])
        for message in change.get("value", {}).get("messages", [])
    ]


def _log_events(payload: dict) -> None:
    """Registra o essencial, sem conteúdo de mensagens."""
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for status in value.get("statuses", []):
                errors = [
                    f"{e.get('code')} {e.get('title')}" for e in status.get("errors", [])
                ]
                logger.info(
                    "Status de mensagem: %s para %s%s",
                    status.get("status"),
                    status.get("recipient_id"),
                    f" | erro: {'; '.join(errors)}" if errors else "",
                )
            for message in value.get("messages", []):
                logger.info(
                    "Mensagem recebida: tipo=%s de=%s id=%s",
                    message.get("type"),
                    message.get("from"),
                    message.get("id"),
                )


@router.post("/webhook")
async def receive(request: Request, background: BackgroundTasks) -> dict[str, str]:
    body = await request.body()
    settings = get_settings()
    secret = settings.whatsapp_app_secret
    if not signature_is_valid(body, request.headers.get("X-Hub-Signature-256"), secret):
        logger.warning("Webhook recusado: assinatura inválida")
        raise HTTPException(status_code=401, detail="Assinatura inválida")

    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="JSON inválido") from None

    _log_events(payload)

    for message in _messages(payload):
        sender, wamid = message.get("from", ""), message.get("id", "")
        if not same_phone(sender, settings.whatsapp_allowed_number):
            logger.info("Mensagem ignorada: número %s não autorizado", sender)
            continue
        if not wamid or not claim_message(wamid):
            logger.info("Mensagem %s já processada; ignorando repetição", wamid)
            continue
        background.add_task(
            handle_message, message, get_whatsapp(), settings.whatsapp_allowed_number
        )

    return {"status": "ok"}
