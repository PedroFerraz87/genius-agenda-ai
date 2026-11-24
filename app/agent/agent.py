"""Ciclo do agente: a IA conversa e chama ferramentas até ter a resposta final.

O prompt traz a data atual, a semana e o mês correntes e os próximos dias
com o dia da semana, para "amanhã", "próxima terça" ou "este mês" virarem
datas certas. As regras de segurança valem em código (app/agent/tools.py);
aqui elas só orientam a conversa.
"""

from __future__ import annotations

import calendar as calmod
import json
import logging
from datetime import datetime, timedelta

from app.agent.tools import TOOL_SPECS, ToolExecutor
from app.integrations.google_calendar import CalendarError
from app.integrations.llm import LLMClient

logger = logging.getLogger(__name__)

MAX_STEPS = 8
WEEKDAYS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
            "sexta-feira", "sábado", "domingo"]


def system_prompt(now: datetime, timezone: str) -> str:
    today = now.date()
    monday = today - timedelta(days=today.weekday())
    first = today.replace(day=1)
    last = today.replace(day=calmod.monthrange(today.year, today.month)[1])
    upcoming = "\n".join(
        f"- {WEEKDAYS[d.weekday()]}: {d:%Y-%m-%d}"
        for d in (today + timedelta(days=i) for i in range(1, 8))
    )
    return f"""Você é o Genius Agenda, assistente pessoal que gerencia o Google Agenda do usuário pelo WhatsApp.
Responda sempre em português do Brasil, curto e direto. Formatação do WhatsApp: *negrito* com um
asterisco de cada lado; nunca use ##, ** ou tabelas.

Agora: {WEEKDAYS[now.weekday()]}, {now:%Y-%m-%d %H:%M} (fuso {timezone}).
Semana atual: {monday:%Y-%m-%d} a {monday + timedelta(days=6):%Y-%m-%d}. Mês atual: {first:%Y-%m-%d} a {last:%Y-%m-%d}.
Próximos dias:
{upcoming}

Regras:
1. Nunca invente data ou hora. Se o usuário não disser a hora, pergunte antes de criar.
2. Para alterar, excluir ou preparar um briefing, primeiro chame list_events para achar o evento.
   Se houver mais de um candidato, liste as opções numeradas e pergunte qual é. Nunca escolha sozinho.
3. Excluir: assim que souber qual é o evento, chame request_delete_event NA MESMA HORA, sem
   perguntar antes. Só depois que a ferramenta devolver "awaiting_confirmation" pergunte
   "Confirma a exclusão de <evento>? Responda sim ou não." O sistema executa quando o usuário
   responder sim. Nunca peça confirmação de exclusão sem ter chamado request_delete_event.
4. Se uma ferramenta devolver "conflict", avise o conflito, ofereça as "suggestions" como opções
   numeradas e pergunte como seguir (criar mesmo assim, escolher uma sugestão ou outro horário).
5. Só diga que algo foi feito se a ferramenta devolveu sucesso. Se devolver erro, diga que não conseguiu.
6. Ao confirmar, informe título, dia e horário (ex.: "Reunião com Ana marcada para ter, 11/11, 15:00–16:00").
7. Sem duração informada, use 60 minutos. Participantes só entram em attendees se o usuário der
   e-mails; nomes de pessoas vão no título ou na descrição.
8. Resumos: para "hoje", "amanhã", "esta semana" ou "este mês", chame list_events com o intervalo
   certo e apresente agrupado por dia, em ordem, com horários. Para "o que tenho de importante",
   destaque reuniões, entrevistas, viagens e prazos e diga o total. Sem eventos, diga que a agenda
   está livre no período.
9. Horário livre ou reagendamento: use find_free_slots e ofereça até 3 opções.
10. "Me prepara para..." ou pedido de briefing: ache o evento e chame prepare_briefing. Se "card"
    for "image" ou "text", o briefing já foi enviado: responda em uma frase curta. Se for
    "unavailable" ou "failed", inclua o briefing na sua resposta.
11. Lembretes: todo evento recebe alertas automáticos (padrão 24h, 1h e 15 min antes). Para ver ou
    mudar a antecedência use get_reminder_settings / set_reminder_offsets (minutos).
12. Assuntos fora de agenda: diga educadamente que você cuida só da agenda.
13. "Hoje", "amanhã", "esta semana" e "este mês" contam SEMPRE a partir de "Agora" acima, nunca do
    histórico. Mensagens anteriores de outro dia vêm com a data entre colchetes; um "hoje" dito
    nelas se refere àquele dia, não a agora."""


def date_reminder(now: datetime) -> str:
    """Reforço colocado logo antes da mensagem atual, quando há histórico.

    Modelos tendem a copiar o "hoje" de respostas anteriores; a data perto do
    fim da conversa pesa mais do que a do início.
    """
    today = now.date()
    return (f"Lembrete do sistema: agora é {WEEKDAYS[now.weekday()]}, {now:%Y-%m-%d %H:%M}. "
            f"Hoje = {today:%Y-%m-%d}; amanhã = {today + timedelta(days=1):%Y-%m-%d}. "
            "Datas chamadas de 'hoje' ou 'amanhã' em mensagens anteriores não valem mais.")


def run_agent(text: str, history: list[dict], executor: ToolExecutor, llm: LLMClient) -> str:
    now = executor.now
    messages = [{"role": "system", "content": system_prompt(now, executor.calendar.timezone)},
                *history]
    if history:
        messages.append({"role": "system", "content": date_reminder(now)})
    messages.append({"role": "user", "content": text})

    for _ in range(MAX_STEPS):
        reply = llm.chat(messages, TOOL_SPECS)
        calls = reply.get("tool_calls") or []
        if not calls:
            return (reply.get("content") or "").strip() or "Pode repetir, por favor?"

        messages.append({"role": "assistant", "content": reply.get("content") or "",
                         "tool_calls": calls})
        for call in calls:
            name = call["function"]["name"]
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
                result = executor.execute(name, args)
            except json.JSONDecodeError:
                result = {"error": "Argumentos inválidos"}
            except CalendarError as exc:
                result = {"error": str(exc)}
            logger.info("Ferramenta %s -> %s", name, result.get("status") or
                        ("erro" if "error" in result else "ok"))
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": json.dumps(result, ensure_ascii=False)})

    return "Não consegui concluir agora. Pode reformular o pedido?"
