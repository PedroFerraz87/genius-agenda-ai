from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuração lida do ambiente e do arquivo .env (veja .env.example)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./genius_agenda.db"
    log_level: str = "INFO"

    # Lembretes
    default_reminder_offsets: str = "1440,60,15"  # minutos antes do evento
    reminders_enabled: bool = True
    reminder_poll_seconds: int = 30
    reconcile_minutes: int = 5

    # Google Agenda
    google_calendar_id: str = "primary"
    google_credentials_file: str = "credentials.json"
    google_token_file: str = "token.json"

    # WhatsApp: "bridge" (WhatsApp Web via bridge/, gratuito) ou "meta" (Cloud API oficial)
    whatsapp_provider: str = "bridge"
    bridge_url: str = "http://127.0.0.1:3001"
    bridge_secret: str = ""

    whatsapp_access_token: str = ""
    whatsapp_app_id: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_business_account_id: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_allowed_number: str = ""

    # IA: qualquer API compatível com OpenAI (padrão: Groq, plano gratuito)
    groq_api_key: str = ""
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "openai/gpt-oss-120b"
    history_limit: int = 12  # mensagens anteriores enviadas como contexto
    history_max_hours: int = 6  # mensagens mais antigas que isso ficam fora do contexto

    # Briefing e cards (Módulo 5)
    visual_enabled: bool = True
    image_provider: str = "pollinations"  # "none" desliga a ilustração (fica só o gradiente)
    image_timeout_seconds: int = 20

    @property
    def reminder_offsets(self) -> list[int]:
        return [int(value) for value in self.default_reminder_offsets.split(",") if value.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
