"""Draws the TermSense icon (a document with a check mark) with Pillow."""

from __future__ import annotations

from PIL import Image, ImageDraw


def make_icon(size: int = 128, busy: bool = False) -> Image.Image:
    s = size / 128
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8 * s, 8 * s, 120 * s, 120 * s], radius=24 * s, fill=(59, 91, 219) if not busy else (181, 71, 8))
    d.rounded_rectangle([34 * s, 24 * s, 94 * s, 104 * s], radius=8 * s, fill=(255, 255, 255))
    for y in (40, 52, 64):
        d.line([44 * s, y * s, 84 * s, y * s], fill=(152, 162, 179), width=max(1, int(5 * s)))
    d.line([46 * s, 84 * s, 58 * s, 95 * s, 82 * s, 72 * s], fill=(6, 118, 71), width=max(2, int(9 * s)), joint="curve")
    return img


if __name__ == "__main__":
    from pathlib import Path

    out = Path(__file__).resolve().parent.parent / "extension" / "icon128.png"
    make_icon(128).save(out)
    print("wrote", out)
