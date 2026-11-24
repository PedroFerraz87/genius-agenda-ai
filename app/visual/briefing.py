"""Classificação do compromisso e briefing curto.

A IA devolve um JSON com tipo e briefing. Se ela falhar ou responder algo
inválido, a classificação cai para palavras-chave e o briefing para um
texto padrão por tipo. O lembrete nunca depende desse módulo funcionar.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime

from app.integrations.google_calendar import CalendarEvent
from app.visual.themes import THEMES, theme_for

MAX_BRIEFING_CHARS = 600

KEYWORDS: dict[str, tuple[str, ...]] = {
    "entrevista": ("entrevista", "seletivo", "recrutador", "interview"),
    "saude": ("medic", "dentista", "consulta", "exame", "terapia", "fisio", "psic",
              "academia", "treino", "vacina", "hospital", "clinica"),
    "viagem": ("viagem", "voo", "aeroporto", "hotel", "embarque", "check-in", "checkin",
               "rodoviaria", "onibus", "trem"),
    "estudo": ("estud", "aula", "prova", "curso", "leitura", "faculdade", "escola",
               "monitoria", "revisao", "seminario", "tcc"),
    "pessoal": ("aniversario", "almoco", "jantar", "familia", "amigo", "festa", "casamento",
                "churrasco", "cinema", "show", "igreja", "culto"),
    "reuniao": ("reuni", "meeting", "call", "alinhamento", "1:1", "one on one", "cliente",
                "fornecedor", "daily", "sync", "kickoff", "apresentacao", "demo"),
    "trabalho": ("trabalho", "entrega", "deadline", "prazo", "sprint", "deploy", "plantao",
                 "relatorio", "projeto"),
}

FALLBACK_BRIEFINGS = {
    "reuniao": "Revise a pauta e os pontos que você quer alinhar, confirme o link ou a sala e "
               "separe as anotações das conversas anteriores.",
    "estudo": "Separe o material, revise as anotações da última vez e defina o que quer concluir "
              "nesta sessão.",
    "viagem": "Confira documentos, horário de embarque e o trajeto até o local de partida. Deixe "
              "a bagagem pronta com antecedência.",
    "entrevista": "Releia a descrição da vaga e o seu currículo, prepare exemplos concretos do "
                  "que já fez e confirme o link ou o endereço.",
    "saude": "Leve documento e carteirinha, anote sintomas ou dúvidas e confirme se precisa de "
             "jejum ou exames anteriores.",
    "pessoal": "Confirme horário e local com quem vai estar lá e veja se precisa levar algo.",
    "trabalho": "Liste o que precisa estar pronto, separe os arquivos envolvidos e avise quem "
                "depende dessa entrega.",
    "outro": "Confirme horário e local e separe o que você vai precisar levar.",
}


@dataclass(frozen=True)
class Briefing:
    type: str
    label: str
    text: str
    source: str  # "ia" ou "padrao"


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()


def classify_by_keywords(title: str, description: str | None = None) -> str:
    haystack = _normalize(f"{title} {description or ''}")
    for type_key, words in KEYWORDS.items():
        if any(word in haystack for word in words):
            return type_key
    return "outro"


def fallback_briefing(event: CalendarEvent, type_key: str) -> str:
    text = FALLBACK_BRIEFINGS.get(type_key, FALLBACK_BRIEFINGS["outro"])
    if event.location:
        text += f" Local: {event.location}."
    return text


def _relative(event: CalendarEvent, now: datetime) -> str:
    delta = event.start - now
    minutes = int(delta.total_seconds() // 60)
    if minutes < 0:
        return "já começou"
    if minutes < 60:
        return f"começa em {minutes} minutos"
    if minutes < 48 * 60:
        return f"começa em {minutes // 60} horas"
    return f"começa em {minutes // 1440} dias"


def briefing_messages(event: CalendarEvent, now: datetime) -> list[dict[str, str]]:
    types = ", ".join(THEMES)
    system = (
        "Você prepara briefings curtos para compromissos de agenda. Responda SOMENTE um JSON "
        f'válido no formato {{"type": "<um de: {types}>", "briefing": "<texto>"}}. '
        "O briefing é em português do Brasil, com 2 a 4 frases e no máximo 400 caracteres, "
        "prático e específico: o que preparar, levar ou confirmar. Use apenas as informações "
        "fornecidas; não invente nomes, links, endereços ou fatos. Sem markdown."
    )
    when = "dia inteiro" if event.all_day else f"{event.start:%d/%m/%Y %H:%M} até {event.end:%H:%M}"
    details = [f"Título: {event.summary}", f"Quando: {when} ({_relative(event, now)})"]
    if event.location:
        details.append(f"Local: {event.location}")
    if event.description:
        details.append(f"Descrição: {event.description[:800]}")
    if event.attendees:
        details.append(f"Participantes: {', '.join(event.attendees[:10])}")
    return [{"role": "system", "content": system},
            {"role": "user", "content": "\n".join(details)}]


def parse_briefing(content: str) -> tuple[str | None, str | None]:
    """Extrai (type, briefing) do texto da IA; tolera texto em volta do JSON."""
    if not content:
        return None, None
    match = re.search(r"\{.*\}", content, flags=re.S)
    if not match:
        return None, None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None, None
    type_key = str(data.get("type", "")).strip().lower() or None
    text = str(data.get("briefing", "")).strip() or None
    if text:
        text = re.sub(r"\s+", " ", text)[:MAX_BRIEFING_CHARS]
    return type_key, text


def make_briefing(event: CalendarEvent, type_key: str | None, text: str | None,
                  source: str) -> Briefing:
    theme = theme_for(type_key)
    if theme.key == "outro" and type_key not in THEMES:
        theme = theme_for(classify_by_keywords(event.summary, event.description))
    final_text = text or fallback_briefing(event, theme.key)
    return Briefing(type=theme.key, label=theme.label, text=final_text,
                    source=source if text else "padrao")
