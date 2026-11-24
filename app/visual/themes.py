"""Tipos de compromisso e o tema visual de cada um."""

from __future__ import annotations

from dataclasses import dataclass

PROMPT_SUFFIX = (", flat vector illustration, soft gradient background, minimalist, "
                 "calm, high quality, no text, no letters, no words, no watermark")


@dataclass(frozen=True)
class Theme:
    key: str
    label: str
    colors: tuple[str, str]  # gradiente (topo, base) em hex
    scene: str  # descrição da ilustração de fundo

    @property
    def image_prompt(self) -> str:
        return self.scene + PROMPT_SUFFIX


THEMES: dict[str, Theme] = {
    "reuniao": Theme("reuniao", "Reunião", ("#1e3a8a", "#3b82f6"),
                     "modern office meeting table with laptops and coffee, blue tones"),
    "estudo": Theme("estudo", "Estudo", ("#4c1d95", "#8b5cf6"),
                    "desk with books, notebook and a warm lamp, purple tones"),
    "viagem": Theme("viagem", "Viagem", ("#0f766e", "#14b8a6"),
                    "airplane window, suitcase and map, travel, teal tones"),
    "entrevista": Theme("entrevista", "Entrevista", ("#312e81", "#6366f1"),
                        "two chairs facing each other in a bright office, handshake, indigo tones"),
    "saude": Theme("saude", "Saúde", ("#14532d", "#22c55e"),
                   "calm wellness scene with plants and soft light, green tones"),
    "pessoal": Theme("pessoal", "Pessoal", ("#7c2d12", "#f97316"),
                     "warm gathering with friends and family, cozy, orange tones"),
    "trabalho": Theme("trabalho", "Trabalho", ("#1f2937", "#64748b"),
                      "focused workspace with laptop and sticky notes, slate tones"),
    "outro": Theme("outro", "Compromisso", ("#334155", "#94a3b8"),
                   "calendar page and clock on a clean desk, neutral tones"),
}


def theme_for(type_key: str | None) -> Theme:
    return THEMES.get((type_key or "").lower(), THEMES["outro"])
