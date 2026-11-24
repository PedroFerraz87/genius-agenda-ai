"""Autoriza o acesso ao Google Agenda (abre o navegador uma vez).

Uso: python -m scripts.autorizar_google [--anonimo]
Gera o token.json, que fica fora do Git.

Com --anonimo, abre a tela de login numa janela anônima do navegador, para
escolher a conta sem interferência de quem já está logado.
"""

import shutil
import subprocess
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

from app.config import get_settings
from app.integrations.google_calendar import SCOPES, load_credentials

PORT = 8765
BROWSERS = [
    ("chrome", ["--incognito"]),
    ("msedge", ["--inedge"]),
    ("firefox", ["-private-window"]),
]


def _open_anonymous(url: str) -> bool:
    for name, flags in BROWSERS:
        path = shutil.which(name) or shutil.which(f"{name}.exe")
        if path:
            subprocess.Popen([path, *flags, url])
            return True
    return False


def authorize_anonymous(credentials_file: str, token_file: str) -> None:
    flow = InstalledAppFlow.from_client_secrets_file(credentials_file, SCOPES)

    # run_local_server gera a URL (com estado e PKCE próprios); interceptamos
    # essa mesma URL para abri-la na janela anônima, em vez de gerar outra.
    original = flow.authorization_url

    def capture(**kwargs):
        url, state = original(**kwargs)
        print("Se o navegador não abrir, use esta URL numa janela anônima:", url, flush=True)
        if not _open_anonymous(url):
            print("Não achei Chrome, Edge ou Firefox.", flush=True)
        return url, state

    flow.authorization_url = capture
    creds = flow.run_local_server(port=PORT, open_browser=False, prompt="consent")
    with open(token_file, "w", encoding="utf-8") as fh:
        fh.write(creds.to_json())


def main() -> None:
    settings = get_settings()
    if "--anonimo" in sys.argv:
        authorize_anonymous(settings.google_credentials_file, settings.google_token_file)
    else:
        load_credentials(
            settings.google_credentials_file,
            settings.google_token_file,
            interactive=True,
        )
    print(f"Autorizado. Token salvo em {settings.google_token_file}.")


if __name__ == "__main__":
    main()
