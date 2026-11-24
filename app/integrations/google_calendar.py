"""Acesso ao Google Agenda: autenticação OAuth e operações de eventos.

Este módulo só conversa com a API. Regras de negócio (confirmação, conflitos,
ambiguidade) ficam em app/services.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from httplib2.error import HttpLib2Error

from app.config import Settings

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
NUM_RETRIES = 3  # a biblioteca repete erros 429/5xx com backoff exponencial
AUTH_HINT = "Rode `python -m scripts.autorizar_google` para autorizar o acesso."


class CalendarError(Exception):
    """Falha ao falar com o Google Agenda. A mensagem pode ir para o usuário."""


class CalendarAuthError(CalendarError):
    """Token ausente, revogado ou expirado."""


class EventNotFound(CalendarError):
    """O evento não existe ou já foi excluído."""


@dataclass(frozen=True)
class CalendarEvent:
    id: str
    summary: str
    start: datetime
    end: datetime
    all_day: bool = False
    description: str | None = None
    location: str | None = None
    html_link: str | None = None
    updated: datetime | None = None
    attendees: tuple[str, ...] = ()


def event_id_for(key: str) -> str:
    """ID de evento estável a partir de uma chave (ex.: wamid da mensagem).

    O Google aceita IDs com caracteres 0-9 e a-v; hexadecimal é um subconjunto.
    Criar duas vezes com o mesmo ID devolve 409 em vez de duplicar o evento.
    """
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:40]


# ---------------------------------------------------------------- autenticação


def _save_token(creds: Credentials, token_file: Path) -> None:
    token_file.write_text(creds.to_json(), encoding="utf-8")


def load_credentials(
    credentials_file: str | Path,
    token_file: str | Path,
    *,
    interactive: bool = False,
) -> Credentials:
    """Carrega o token salvo, renovando se preciso.

    Só abre o navegador quando `interactive=True` (script de autorização).
    O servidor nunca faz isso: sem token válido, levanta CalendarAuthError.
    """
    credentials_file, token_file = Path(credentials_file), Path(token_file)
    creds: Credentials | None = None

    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)
        if creds.valid:
            return creds
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                _save_token(creds, token_file)
                return creds
            except RefreshError:
                logger.warning("Token do Google revogado ou expirado")
                if not interactive:
                    raise CalendarAuthError(
                        "A autorização do Google expirou. " + AUTH_HINT
                    ) from None

    if not interactive:
        raise CalendarAuthError("O Google Agenda ainda não foi autorizado. " + AUTH_HINT)

    if not credentials_file.exists():
        raise CalendarAuthError(f"Arquivo {credentials_file} não encontrado.")

    flow = InstalledAppFlow.from_client_secrets_file(str(credentials_file), SCOPES)
    creds = flow.run_local_server(port=0, open_browser=True)
    _save_token(creds, token_file)
    return creds


# ---------------------------------------------------------------- conversões


def _require_tz(value: datetime, name: str) -> None:
    if value.tzinfo is None:
        raise ValueError(f"{name} precisa ter fuso horário")


def _parse_time(raw: dict[str, str], tz: ZoneInfo) -> tuple[datetime, bool]:
    if "dateTime" in raw:
        return datetime.fromisoformat(raw["dateTime"].replace("Z", "+00:00")), False
    # Evento de dia inteiro: meia-noite no fuso da agenda
    return datetime.combine(date.fromisoformat(raw["date"]), time(0), tz), True


def _to_event(item: dict[str, Any], tz: ZoneInfo) -> CalendarEvent:
    start, all_day = _parse_time(item["start"], tz)
    end, _ = _parse_time(item["end"], tz)
    updated = item.get("updated")
    return CalendarEvent(
        id=item["id"],
        summary=item.get("summary", "(sem título)"),
        start=start,
        end=end,
        all_day=all_day,
        description=item.get("description"),
        location=item.get("location"),
        html_link=item.get("htmlLink"),
        updated=datetime.fromisoformat(updated.replace("Z", "+00:00")) if updated else None,
        attendees=tuple(a["email"] for a in item.get("attendees", []) if a.get("email")),
    )


# ---------------------------------------------------------------- cliente


class GoogleCalendarClient:
    def __init__(self, service: Any, calendar_id: str, timezone: str | None = None):
        self._service = service
        self.calendar_id = calendar_id
        self._timezone = timezone

    @classmethod
    def from_settings(cls, settings: Settings) -> GoogleCalendarClient:
        creds = load_credentials(
            settings.google_credentials_file, settings.google_token_file
        )
        service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        return cls(service, settings.google_calendar_id)

    # -- infraestrutura

    def _execute(self, request: Any, *, operation: str, event_id: str | None = None):
        try:
            return request.execute(num_retries=NUM_RETRIES)
        except HttpError as exc:
            status = exc.resp.status
            # 409 na criação com ID fixo é esperado (mensagem repetida)
            level = logging.INFO if status == 409 else logging.WARNING
            logger.log(
                level, "Google Agenda: %s falhou (HTTP %s, evento=%s)", operation, status, event_id
            )
            if status in (404, 410):
                raise EventNotFound("Esse evento não existe mais na agenda.") from exc
            if status == 401:
                raise CalendarAuthError("A autorização do Google expirou. " + AUTH_HINT) from exc
            if status == 403:
                raise CalendarError("O Google negou acesso a essa agenda.") from exc
            raise CalendarError("O Google Agenda recusou a operação.") from exc
        except RefreshError as exc:
            raise CalendarAuthError("A autorização do Google expirou. " + AUTH_HINT) from exc
        except (TimeoutError, TransportError, OSError, HttpLib2Error) as exc:
            logger.warning("Google Agenda indisponível em %s: %s", operation, type(exc).__name__)
            raise CalendarError("Não consegui falar com o Google Agenda agora.") from exc

    def _events(self):
        return self._service.events()

    @property
    def timezone(self) -> str:
        """Fuso configurado na própria agenda (vem junto da listagem de eventos)."""
        if self._timezone is None:
            response = self._execute(
                self._events().list(calendarId=self.calendar_id, maxResults=1),
                operation="timezone",
            )
            self._timezone = response.get("timeZone") or "UTC"
        return self._timezone

    @property
    def tzinfo(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def _time_body(self, value: datetime) -> dict[str, str]:
        return {"dateTime": value.isoformat(), "timeZone": self.timezone}

    # -- operações

    def create_event(
        self,
        summary: str,
        start: datetime,
        end: datetime,
        *,
        description: str | None = None,
        location: str | None = None,
        attendees: list[str] | None = None,
        idempotency_key: str | None = None,
    ) -> CalendarEvent:
        _require_tz(start, "start")
        _require_tz(end, "end")
        if end <= start:
            raise ValueError("O fim do evento precisa ser depois do início")

        body: dict[str, Any] = {
            "summary": summary,
            "start": self._time_body(start),
            "end": self._time_body(end),
        }
        if description:
            body["description"] = description
        if location:
            body["location"] = location
        if attendees:
            body["attendees"] = [{"email": email} for email in attendees]

        event_id = event_id_for(idempotency_key) if idempotency_key else None
        if event_id:
            body["id"] = event_id

        try:
            item = self._execute(
                self._events().insert(calendarId=self.calendar_id, body=body),
                operation="create",
                event_id=event_id,
            )
        except CalendarError as exc:
            # 409 com ID fixo = já criado antes (webhook repetido): devolve o existente
            cause = exc.__cause__
            if event_id and isinstance(cause, HttpError) and cause.resp.status == 409:
                logger.info("Evento %s já existia; reaproveitando", event_id)
                return self.get_event(event_id, include_cancelled=True)
            raise

        logger.info("Evento criado: %s", item["id"])
        return _to_event(item, self.tzinfo)

    def list_events(
        self,
        time_min: datetime,
        time_max: datetime,
        *,
        query: str | None = None,
        max_results: int = 250,
    ) -> list[CalendarEvent]:
        """Eventos que se sobrepõem ao intervalo, em ordem de início."""
        _require_tz(time_min, "time_min")
        _require_tz(time_max, "time_max")

        events: list[CalendarEvent] = []
        page_token: str | None = None
        while True:
            params: dict[str, Any] = {
                "calendarId": self.calendar_id,
                "timeMin": time_min.isoformat(),
                "timeMax": time_max.isoformat(),
                "singleEvents": True,  # expande eventos recorrentes
                "orderBy": "startTime",
                "maxResults": min(max_results, 250),
            }
            if query:
                params["q"] = query
            if page_token:
                params["pageToken"] = page_token

            response = self._execute(self._events().list(**params), operation="list")
            if self._timezone is None and response.get("timeZone"):
                self._timezone = response["timeZone"]

            tz = self.tzinfo
            events.extend(
                _to_event(item, tz)
                for item in response.get("items", [])
                if item.get("status") != "cancelled"
            )
            page_token = response.get("nextPageToken")
            if not page_token or len(events) >= max_results:
                return events[:max_results]

    def get_event(self, event_id: str, *, include_cancelled: bool = False) -> CalendarEvent:
        item = self._execute(
            self._events().get(calendarId=self.calendar_id, eventId=event_id),
            operation="get",
            event_id=event_id,
        )
        if item.get("status") == "cancelled" and not include_cancelled:
            raise EventNotFound("Esse evento não existe mais na agenda.")
        return _to_event(item, self.tzinfo)

    def update_event(
        self,
        event_id: str,
        *,
        summary: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        description: str | None = None,
        location: str | None = None,
        attendees: list[str] | None = None,
    ) -> CalendarEvent:
        """Altera só os campos informados.

        Mudando só o início, a duração original é mantida.
        """
        if start is not None:
            _require_tz(start, "start")
        if end is not None:
            _require_tz(end, "end")

        if start is not None and end is None:
            current = self.get_event(event_id)
            end = start + (current.end - current.start)
        elif end is not None and start is None:
            current = self.get_event(event_id)
            start = current.start
        if start is not None and end is not None and end <= start:
            raise ValueError("O fim do evento precisa ser depois do início")

        body: dict[str, Any] = {}
        if summary is not None:
            body["summary"] = summary
        if description is not None:
            body["description"] = description
        if location is not None:
            body["location"] = location
        if attendees is not None:
            body["attendees"] = [{"email": email} for email in attendees]
        if start is not None and end is not None:
            body["start"] = self._time_body(start)
            body["end"] = self._time_body(end)
        if not body:
            raise ValueError("Nenhuma alteração informada")

        item = self._execute(
            self._events().patch(calendarId=self.calendar_id, eventId=event_id, body=body),
            operation="update",
            event_id=event_id,
        )
        logger.info("Evento alterado: %s", event_id)
        return _to_event(item, self.tzinfo)

    def delete_event(self, event_id: str) -> None:
        self._execute(
            self._events().delete(calendarId=self.calendar_id, eventId=event_id),
            operation="delete",
            event_id=event_id,
        )
        logger.info("Evento excluído: %s", event_id)

