"""Geração da ilustração de fundo dos cards.

Provedor padrão: Pollinations.ai, gratuito e sem chave. Qualquer falha vira
ImageGenerationError e o card cai para um fundo em gradiente. Com
IMAGE_PROVIDER=none a geração é pulada e só o gradiente é usado.
"""

from __future__ import annotations

import logging
import random
from urllib.parse import quote

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

POLLINATIONS_URL = "https://image.pollinations.ai/prompt/{prompt}"
MIN_IMAGE_BYTES = 2_000


class ImageGenerationError(Exception):
    """A imagem não pôde ser gerada."""


class ImageGenerator:
    def __init__(self, provider: str = "pollinations", timeout: float = 20,
                 http: httpx.Client | None = None):
        self.provider = provider.lower()
        self._http = http or httpx.Client(timeout=timeout, follow_redirects=True)

    @classmethod
    def from_settings(cls, settings: Settings) -> ImageGenerator:
        return cls(settings.image_provider, settings.image_timeout_seconds)

    def generate(self, prompt: str, width: int = 1080, height: int = 1080) -> bytes | None:
        """Devolve a imagem (bytes) ou None quando a geração está desligada."""
        if self.provider == "none":
            return None
        if self.provider != "pollinations":
            raise ImageGenerationError(f"Provedor de imagem desconhecido: {self.provider}")

        url = POLLINATIONS_URL.format(prompt=quote(prompt))
        params = {"width": width, "height": height, "nologo": "true",
                  "seed": random.randint(1, 10_000_000)}
        try:
            response = self._http.get(url, params=params)
        except httpx.HTTPError as exc:
            raise ImageGenerationError(f"falha de rede: {type(exc).__name__}") from exc
        if response.status_code != 200:
            raise ImageGenerationError(f"HTTP {response.status_code}")
        content_type = response.headers.get("content-type", "")
        if not content_type.startswith("image/") or len(response.content) < MIN_IMAGE_BYTES:
            raise ImageGenerationError(f"resposta não é imagem ({content_type or 'sem tipo'})")
        return response.content
