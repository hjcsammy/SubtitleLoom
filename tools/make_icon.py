"""Generate the app icon (multi-size ICO), favicon and README logo.

The mark is language-neutral on purpose: a caption card with a play triangle and two
subtitle bars — reads as "video with subtitles" in any language and survives 16px.
"""
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ICO = os.path.join(ROOT, "app.ico")
OUT_PNG = os.path.join(ROOT, "app", "static", "favicon.png")
OUT_LOGO = os.path.join(ROOT, "docs", "app-icon.png")

TOP = (78, 161, 255)      # #4EA1FF
BOTTOM = (124, 92, 255)   # #7C5CFF
INK = (32, 48, 84)        # card content

SS = 4                    # supersample factor for smooth edges


def _gradient(size):
    grad = Image.new("RGB", (1, size))
    px = grad.load()
    for y in range(size):
        t = y / max(1, size - 1)
        px[0, y] = tuple(int(TOP[i] + (BOTTOM[i] - TOP[i]) * t) for i in range(3))
    return grad.resize((size, size))


def make(size):
    """Draw at `size` logical pixels, supersampled then downscaled."""
    s = size * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))

    # rounded tile
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.23), fill=255)
    img.paste(_gradient(s), (0, 0), mask)
    d = ImageDraw.Draw(img)

    # caption card
    d.rounded_rectangle([s * 0.13, s * 0.18, s * 0.87, s * 0.82], radius=s * 0.13,
                        fill=(255, 255, 255, 255))

    # play triangle
    cy = s * 0.385
    d.polygon([(s * 0.35, cy - s * 0.105), (s * 0.35, cy + s * 0.105), (s * 0.525, cy)], fill=INK)

    # two subtitle bars
    bar_h = s * 0.066
    y = s * 0.585
    for w in (0.50, 0.36):
        d.rounded_rectangle([s * 0.22, y, s * 0.22 + s * w, y + bar_h], radius=bar_h / 2, fill=INK)
        y += bar_h + s * 0.052

    return img.resize((size, size), Image.LANCZOS)


def main():
    big = make(512)
    big.save(OUT_ICO, sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    make(64).save(OUT_PNG)
    os.makedirs(os.path.dirname(OUT_LOGO), exist_ok=True)
    make(512).save(OUT_LOGO)
    print("icon:", OUT_ICO, os.path.getsize(OUT_ICO), "bytes")
    print("favicon:", OUT_PNG)
    print("logo:", OUT_LOGO)


if __name__ == "__main__":
    main()
