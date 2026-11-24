"""Aponta o webhook da Meta para a URL atual do túnel cloudflared.

Uso: python -m scripts.atualizar_webhook [URL]
Sem URL, lê a última URL *.trycloudflare.com em logs/tunnel.log.
Também garante que o app está inscrito na conta do WhatsApp.
"""

import re
import sys
import time
from pathlib import Path

import httpx

from app.config import get_settings

GRAPH = "https://graph.facebook.com/v25.0"
TUNNEL_LOG = Path("logs/tunnel.log")


def tunnel_url(wait_seconds: int = 60) -> str:
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if TUNNEL_LOG.exists():
            found = re.findall(r"https://[a-z0-9-]+\.trycloudflare\.com", TUNNEL_LOG.read_text(
                encoding="utf-8", errors="ignore"))
            if found:
                return found[-1]
        time.sleep(1)
    raise SystemExit("URL do túnel não encontrada em logs/tunnel.log")


def wait_reachable(url: str, wait_seconds: int = 90) -> None:
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        try:
            if httpx.get(f"{url}/health", timeout=10).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(3)
    raise SystemExit(f"{url} não respondeu; o servidor está rodando?")


def main() -> None:
    settings = get_settings()
    app_id = settings.whatsapp_app_id
    url = (sys.argv[1] if len(sys.argv) > 1 else tunnel_url()).rstrip("/")
    wait_reachable(url)

    app_token = f"{app_id}|{settings.whatsapp_app_secret.strip()}"
    response = httpx.post(f"{GRAPH}/{app_id}/subscriptions", params={"access_token": app_token}, data={
        "object": "whatsapp_business_account",
        "callback_url": f"{url}/webhook",
        "verify_token": settings.whatsapp_verify_token,
        "fields": "messages",
    }, timeout=30)
    response.raise_for_status()

    waba = settings.whatsapp_business_account_id
    if waba:
        httpx.post(f"{GRAPH}/{waba}/subscribed_apps", timeout=30, headers={
            "Authorization": f"Bearer {settings.whatsapp_access_token.strip()}"}).raise_for_status()

    print(f"Webhook da Meta apontando para {url}/webhook")


if __name__ == "__main__":
    main()
