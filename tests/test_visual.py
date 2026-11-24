"""Módulo 5: classificação, briefing, card e envio, sempre com fallback."""

from datetime import timedelta
from io import BytesIO

import httpx
import pytest
from PIL import Image
from sqlalchemy import select

from app.db.models import Reminder
from app.integrations.google_calendar import CalendarEvent
from app.integrations.image_gen import ImageGenerationError, ImageGenerator
from app.integrations.llm import LLMError
from app.integrations.whatsapp import WhatsAppError
from app.services import reminder_service as rs
from app.visual.briefing import classify_by_keywords, parse_briefing
from app.visual.service import VisualService
from app.workers.reminder_worker import process_due
from tests.test_agent import NOW, FakeCalendar, ScriptedLLM, event, final


class FailingImageGen:
    def generate(self, prompt, width=1080, height=1080):
        raise ImageGenerationError("sem rede")


class NoImageGen:
    def generate(self, prompt, width=1080, height=1080):
        return None


class StaticImageGen:
    def __init__(self):
        buffer = BytesIO()
        Image.new("RGB", (64, 48), (200, 30, 30)).save(buffer, "PNG")
        self.png = buffer.getvalue()

    def generate(self, prompt, width=1080, height=1080):
        return self.png


class BrokenLLM:
    def chat(self, messages, tools=None, **kwargs):
        raise LLMError("fora do ar")


class RecordingSender:
    def __init__(self, image_fails=False, text_fails=False):
        self.images, self.texts = [], []
        self.image_fails, self.text_fails = image_fails, text_fails

    def send_image(self, to, image, caption="", mime_type="image/jpeg"):
        if self.image_fails:
            raise WhatsAppError("imagem recusada")
        self.images.append((to, image, caption))
        return "img"

    def send_text(self, to, body):
        if self.text_fails:
            raise WhatsAppError("texto recusado")
        self.texts.append((to, body))
        return "txt"


def test_classificacao_por_palavras_chave():
    assert classify_by_keywords("Dentista") == "saude"
    assert classify_by_keywords("Entrevista na Acme") == "entrevista"
    assert classify_by_keywords("Voo para São Paulo") == "viagem"
    assert classify_by_keywords("Reunião com fornecedor") == "reuniao"
    assert classify_by_keywords("xyz") == "outro"


def test_parse_briefing_tolera_texto_em_volta_e_lixo():
    assert parse_briefing('Claro! {"type": "estudo", "briefing": "Separe  o material."}') == (
        "estudo", "Separe o material.")
    assert parse_briefing("não é json") == (None, None)
    assert parse_briefing("") == (None, None)


def test_briefing_usa_a_ia_quando_ela_responde():
    llm = ScriptedLLM(final('{"type": "reuniao", "briefing": "Revise a pauta e confirme o link."}'))
    briefing = VisualService(lambda: llm, NoImageGen()).build_briefing(
        event("ev1", "Reunião com Ana", 12, 9), NOW)
    assert (briefing.type, briefing.label, briefing.source) == ("reuniao", "Reunião", "ia")
    assert briefing.text == "Revise a pauta e confirme o link."
    assert llm.seen[0][0]["role"] == "system" and "Reunião com Ana" in llm.seen[0][1]["content"]


def test_briefing_cai_no_padrao_sem_ia():
    briefing = VisualService(lambda: BrokenLLM(), NoImageGen()).build_briefing(
        event("ev1", "Consulta com dentista", 12, 9), NOW)
    assert briefing.type == "saude" and briefing.source == "padrao" and len(briefing.text) > 20


def test_tipo_invalido_da_ia_cai_para_palavras_chave():
    llm = ScriptedLLM(final('{"type": "banana", "briefing": "ok"}'))
    briefing = VisualService(lambda: llm, NoImageGen()).build_briefing(
        event("e", "Prova de cálculo", 12, 9), NOW)
    assert briefing.type == "estudo" and briefing.text == "ok"


@pytest.mark.parametrize("gen", [FailingImageGen(), NoImageGen(), StaticImageGen()])
def test_card_sempre_sai_como_jpeg_1080(gen):
    start = NOW + timedelta(days=3)
    ev = CalendarEvent(id="e", summary="Reunião de planejamento trimestral com toda a diretoria",
                       start=start, end=start + timedelta(hours=1), location="Sala 2, 3º andar")
    service = VisualService(lambda: BrokenLLM(), gen)
    card = service.build_card(ev, service.build_briefing(ev, NOW))
    assert card[:2] == b"\xff\xd8"  # JPEG
    assert Image.open(BytesIO(card)).size == (1080, 1080)


def test_envio_cai_para_texto_quando_imagem_falha():
    sender = RecordingSender(image_fails=True)
    assert VisualService.send(sender, "x", "legenda", b"jpeg") == "text"
    assert sender.texts == [("x", "legenda")]
    assert VisualService.send(RecordingSender(), "x", "legenda", None) == "text"
    assert VisualService.send(RecordingSender(), "x", "legenda", b"jpeg") == "image"
    assert VisualService.send(RecordingSender(image_fails=True, text_fails=True),
                              "x", "l", b"j") == "failed"


def test_primeiro_lembrete_vai_com_card_e_os_demais_em_texto(session):
    ev = event("ev1", "Reunião de vendas", 12, 9)
    calendar = FakeCalendar([ev])
    rs.sync_event(session, ev, [1440, 15], NOW)
    sender = RecordingSender()
    visual = VisualService(lambda: BrokenLLM(), NoImageGen())

    assert process_due(session, calendar, sender, "to", [1440, 15],
                       ev.start - timedelta(hours=23), visual) == 1
    assert len(sender.images) == 1
    caption = sender.images[0][2]
    assert "Lembrete" in caption and "Revise a pauta" in caption

    assert process_due(session, calendar, sender, "to", [1440, 15],
                       ev.start - timedelta(minutes=10), visual) == 1
    assert len(sender.images) == 1 and len(sender.texts) == 1


def test_imagem_falhando_nao_impede_o_lembrete(session):
    ev = event("ev1", "Dentista", 12, 9)
    calendar = FakeCalendar([ev])
    rs.sync_event(session, ev, [15], NOW)
    sender = RecordingSender(image_fails=True)
    visual = VisualService(lambda: BrokenLLM(), FailingImageGen())

    assert process_due(session, calendar, sender, "to", [15],
                       ev.start - timedelta(minutes=10), visual) == 1
    assert sender.images == [] and len(sender.texts) == 1 and "Lembrete" in sender.texts[0][1]


def test_erro_inesperado_no_envio_conta_como_tentativa(session):
    class ExplodingSender:
        def send_text(self, to, body):
            raise RuntimeError("bug")

    ev = event("ev1", "Dentista", 12, 9)
    rs.sync_event(session, ev, [15], NOW)
    process_due(session, FakeCalendar([ev]), ExplodingSender(), "to", [15],
                ev.start - timedelta(minutes=10))
    reminder = session.scalars(select(Reminder)).one()
    assert reminder.status == "pending" and reminder.attempts == 1
    assert "inesperado" in reminder.last_error


def test_gerador_de_imagem_valida_resposta():
    def html(request):
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>")

    gen = ImageGenerator("pollinations", http=httpx.Client(transport=httpx.MockTransport(html)))
    with pytest.raises(ImageGenerationError):
        gen.generate("x")
    assert ImageGenerator("none").generate("x") is None
