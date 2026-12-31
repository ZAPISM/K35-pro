"""Generate packaging/k35.ico (the K35 app + installer icon).

The mark mirrors the in-app brand: white "K35" on a warm-ink (#1e1d1a) rounded
square. Build-time helper only (needs Pillow); the icon itself is committed.

    python packaging/make_icon.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

INK = (30, 29, 26, 255)
WHITE = (255, 255, 255, 255)
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]


def _font(size: int) -> ImageFont.FreeTypeFont:
    candidates = [
        Path(r"C:\Windows\Fonts\seguisb.ttf"),  # Segoe UI Semibold
        Path(r"C:\Windows\Fonts\segoeuib.ttf"),  # Segoe UI Bold
        Path(r"C:\Windows\Fonts\arialbd.ttf"),
    ]
    for path in candidates:
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


def _render(size: int) -> Image.Image:
    # Supersample for clean rounded corners, then downsample.
    scale = 4
    big = size * scale
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = max(0, round(big * 0.045))
    radius = round(big * 0.22)
    draw.rounded_rectangle([pad, pad, big - pad - 1, big - pad - 1], radius=radius, fill=INK)
    # Small sizes read better with a single letter + digits kept as tight as possible.
    text = "K35"
    font_px = round(big * (0.36 if size <= 24 else 0.34))
    font = _font(font_px)
    # Manual letter spacing keeps "K35" legible at 16 px without looking cramped.
    spacing = round(font_px * 0.03)
    widths = [draw.textlength(ch, font=font) for ch in text]
    total = sum(widths) + spacing * (len(text) - 1)
    # Optical centre: digits sit slightly high in most fonts.
    bbox = draw.textbbox((0, 0), text, font=font)
    text_h = bbox[3] - bbox[1]
    x = (big - total) / 2
    y = (big - text_h) / 2 - bbox[1]
    for ch, w in zip(text, widths):
        draw.text((x, y), ch, font=font, fill=WHITE)
        x += w + spacing
    return img.resize((size, size), Image.LANCZOS)


def main() -> int:
    out = Path(__file__).resolve().parent / "k35.ico"
    images = [_render(s) for s in SIZES]
    # Pillow writes every supplied size into the .ico directory.
    largest = images[-1]
    extras = list(reversed(images[:-1]))
    largest.save(out, format="ICO", sizes=[(s, s) for s in SIZES], append_images=extras)
    print(f"wrote {out} ({out.stat().st_size} bytes, sizes {SIZES})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
