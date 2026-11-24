"""Entrada da ponte WhatsApp Web (bridge/index.js).

A ponte só repassa mensagens da conversa "Você" do próprio usuário, então
não há filtro de número aqui; a proteção é o segredo compartilhado
(BRIDGE_SECRET), e a ponte escuta apenas em localhost.
"""

import hmac
import logging

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from app.config import get_settings
from app.integrations.whatsapp_provider import get_whatsapp
from app.services import message_handler
from app.services.idempotency import claim_message

logger = logging.getLogger(__name__)
router = APIRouter()

SELF_PHONE = "self"  # chave da conversa no histórico e nas ações pendentes


class BridgeMessage(BaseModel):
    id: str
    text: str
    sender: str = ""


@router.post("/bridge/message")
def receive(message: BridgeMessage,
            x_bridge_secret: str = Header(default="")) -> dict[str, str]:
    secret = get_settings().bridge_secret
    if not secret or not hmac.compare_digest(x_bridge_secret, secret):
        raise HTTPException(status_code=401, detail="Segredo inválido")

    if not claim_message(message.id):
        logger.info("Mensagem %s já processada; ignorando repetição", message.id)
        return {"reply": ""}

    logger.info("Mensagem recebida (ponte): id=%s", message.id)
    text = message.text.strip()
    if not text:
        return {"reply": "Pode repetir?"}
    # O sender permite enviar o card do briefing antes da resposta em texto
    reply = message_handler.answer(text, SELF_PHONE, message.id, sender=get_whatsapp())
    return {"reply": reply}
