"""Teste real contra o Google Agenda: cria, lista, altera e exclui um evento.

Uso: python -m scripts.testar_google [--manter]
Com --manter, o evento de teste fica na agenda para conferência visual.
"""

import sys
from datetime import datetime, time, timedelta

from app.config import get_settings
from app.integrations.google_calendar import EventNotFound, GoogleCalendarClient


def show(label: str, event) -> None:
    print(f"  {label}: {event.summary} | {event.start:%d/%m %H:%M} - {event.end:%H:%M}")


def main() -> None:
    keep = "--manter" in sys.argv
    client = GoogleCalendarClient.from_settings(get_settings())
    tz = client.tzinfo
    print(f"Agenda: {client.calendar_id[:12]}... | fuso: {client.timezone}")

    tomorrow = datetime.now(tz).date() + timedelta(days=1)
    start = datetime.combine(tomorrow, time(10, 0), tz)

    print("1. Criar")
    key = f"teste-{datetime.now().timestamp()}"
    created = client.create_event(
        "Teste Genius Agenda", start, start + timedelta(minutes=30), idempotency_key=key
    )
    show("criado", created)

    print("2. Criar de novo com a mesma chave (não pode duplicar)")
    again = client.create_event(
        "Teste Genius Agenda", start, start + timedelta(minutes=30), idempotency_key=key
    )
    assert again.id == created.id, "evento duplicado!"
    print("  ok, mesmo evento")

    print("3. Listar o dia")
    day = client.list_events(start - timedelta(hours=10), start + timedelta(hours=14))
    assert any(e.id == created.id for e in day), "evento não apareceu na lista"
    for event in day:
        show("na agenda", event)

    print("4. Alterar: mover para 11h e renomear (duração mantida)")
    moved = client.update_event(
        created.id, summary="Teste Genius Agenda (movido)", start=start + timedelta(hours=1)
    )
    assert moved.end - moved.start == timedelta(minutes=30)
    show("alterado", moved)

    if keep:
        print(f"Evento mantido na agenda: {moved.html_link}")
        return

    print("5. Excluir")
    client.delete_event(created.id)
    try:
        client.get_event(created.id)
    except EventNotFound:
        print("  ok, não existe mais")
    else:
        raise AssertionError("evento ainda existe")

    print("Tudo certo.")


if __name__ == "__main__":
    main()
