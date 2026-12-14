"""Generate the app icon (multi-size ICO) and a favicon."""
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ICO = os.path.join(ROOT, "app.ico")
OUT_PNG = os.path.join(ROOT, "app", "static", "favicon.png")


def rounded(draw, box, radius, fill):
    draw.rounded_rectangle(box, radius=radius, fill=fill)


def make(size=512):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # gradient background
    grad = Image.new("RGB", (size, size))
    gd = ImageDraw.Draw(grad)
    top = (78, 161, 255)
    bot = (124, 92, 255)
    for y in range(size):
        t = y / max(1, size - 1)
        gd.line([(0, y), (size, y)], fill=tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)))
    mask = Image.new("L", (size, size), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * 0.22), fill=255)
    img.paste(grad, (0, 0), mask)

    # subtitle lines
    d.rounded_rectangle([size * 0.18, size * 0.60, size * 0.82, size * 0.68],
                        radius=size * 0.04, fill=(255, 255, 255, 240))
    d.rounded_rectangle([size * 0.24, size * 0.74, size * 0.76, size * 0.81],
                        radius=size * 0.035, fill=(255, 255, 255, 170))

    # glyph
    font = None
    for name in ("msyhbd.ttc", "msyh.ttc", "simhei.ttf"):
        try:
            font = ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", name),
                                      int(size * 0.44))
            break
        except Exception:
            continue
    if font:
        d.text((size * 0.5, size * 0.40), "字", font=font, fill=(255, 255, 255), anchor="mm")
    return img


def main():
    big = make(512)
    big.save(OUT_ICO, sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    make(128).save(OUT_PNG)
    print("icon:", OUT_ICO, os.path.getsize(OUT_ICO), "bytes")


if __name__ == "__main__":
    main()
