"""Card visual do compromisso, montado com Pillow.

A ilustração de fundo pode vir de IA; título, data, horário e local são
sempre desenhados por código, para não depender do modelo de imagem
renderizar texto. Sem ilustração, o fundo é um gradiente do tema.
"""

from __future__ import annotations

import logging
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.integrations.google_calendar import CalendarEvent
from app.visual.themes import Theme

logger = logging.getLogger(__name__)

W = H = 1080
MARGIN = 72
MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
          "setembro", "outubro", "novembro", "dezembro"]
WEEKDAYS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]

FONT_CANDIDATES = {
    True: ["C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
           "/System/Library/Fonts/Supplemental/Arial Bold.ttf"],
    False: ["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf"],
}


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES[bold]:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default(size=size)


def _hex(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def gradient(top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    img = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(img)
    for y in range(H):
        t = y / (H - 1)
        draw.line([(0, y), (W, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom, strict=True)))
    return img


def cover(raw: bytes) -> Image.Image:
    """Redimensiona a imagem para cobrir o card inteiro, cortando as sobras."""
    img = Image.open(BytesIO(raw)).convert("RGB")
    scale = max(W / img.width, H / img.height)
    img = img.resize((max(W, round(img.width * scale)), max(H, round(img.height * scale))),
                     Image.LANCZOS)
    left, top = (img.width - W) // 2, (img.height - H) // 2
    return img.crop((left, top, left + W, top + H))


def wrap(text: str, font, max_width: int, max_lines: int) -> list[str]:
    words, lines, current = text.split(), [], ""
    for word in words:
        trial = f"{current} {word}".strip()
        if not current or font.getlength(trial) <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
            if len(lines) == max_lines:
                break
    if len(lines) < max_lines and current:
        lines.append(current)
    if lines and len(" ".join(lines).split()) < len(words):
        last = lines[-1]
        while len(last) > 1 and font.getlength(last + "…") > max_width:
            last = last[:-1].rstrip()
        lines[-1] = last + "…"
    return lines


def when_text(event: CalendarEvent) -> tuple[str, str]:
    start = event.start
    date_text = f"{WEEKDAYS[start.weekday()]}, {start.day} de {MONTHS[start.month - 1]}"
    time_text = "Dia inteiro" if event.all_day else f"{start:%H:%M} – {event.end:%H:%M}"
    return date_text, time_text


def render_card(event: CalendarEvent, theme: Theme, background: bytes | None = None) -> bytes:
    base: Image.Image | None = None
    if background:
        try:
            base = cover(background)
        except Exception:  # imagem corrompida ou formato inesperado
            logger.warning("Ilustração de fundo inválida; usando gradiente")
    if base is None:
        base = gradient(_hex(theme.colors[0]), _hex(theme.colors[1]))

    # Escurece a parte de baixo para o texto ficar legível em qualquer fundo
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shade = ImageDraw.Draw(overlay)
    start_y = int(H * 0.30)
    for y in range(start_y, H):
        alpha = int(215 * ((y - start_y) / (H - start_y)) ** 1.2)
        shade.line([(0, y), (W, y)], fill=(8, 12, 24, alpha))
    img = Image.alpha_composite(base.convert("RGBA"), overlay)
    draw = ImageDraw.Draw(img)

    # Etiqueta do tipo
    badge_font = _font(30, bold=True)
    label = theme.label.upper()
    badge_w = badge_font.getlength(label) + 44
    draw.rounded_rectangle([MARGIN, MARGIN, MARGIN + badge_w, MARGIN + 58], radius=29,
                           fill=_hex(theme.colors[1]))
    draw.text((MARGIN + 22, MARGIN + 11), label, font=badge_font, fill="white")

    # Bloco de texto ancorado embaixo
    title_font, meta_font, small_font = _font(74, bold=True), _font(44), _font(36)
    date_text, time_text = when_text(event)
    rows: list[tuple[str, object, object, int]] = [
        (line, title_font, "white", 86) for line in wrap(event.summary, title_font, W - 2 * MARGIN, 3)
    ]
    rows += [("", None, None, 20), (date_text, meta_font, (226, 232, 240), 56),
             (time_text, meta_font, "white", 56)]
    location = (event.location or "").strip()
    if location:
        rows.append((wrap(location, small_font, W - 2 * MARGIN, 1)[0], small_font, (203, 213, 225), 48))

    y = H - MARGIN - 40 - sum(row[3] for row in rows)
    for text, font, color, height in rows:
        if font is not None:
            draw.text((MARGIN, y), text, font=font, fill=color)
        y += height

    footer_font = _font(26)
    footer = "Genius Agenda AI"
    draw.text((W - MARGIN - footer_font.getlength(footer), H - MARGIN + 4), footer,
              font=footer_font, fill=(203, 213, 225))

    buffer = BytesIO()
    img.convert("RGB").save(buffer, "JPEG", quality=88, optimize=True)
    return buffer.getvalue()
