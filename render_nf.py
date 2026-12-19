"""Netflix-style Top 10 tile, drawn in a standard 2:3 poster so every app shows it correctly.

  * a big outlined rank number on the left, partly behind the poster
  * the poster on the right with rounded corners
  * a red status badge on the bottom edge (New Series / New Season / New Episodes / New)
  * a minimal "Genre · ★ 7.0" line (IMDb rating) at the bottom of the artwork
"""
import io, os
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
F = lambda w, s: ImageFont.truetype(os.path.join(HERE, "fonts", f"Inter-{w}.ttf"), s)

W, H = 600, 900
PW, PH = 430, 645            # poster size inside the tile
PX, PY = W - PW, 52         # poster position (right side)
RED = (229, 9, 20)
STAR = (245, 197, 24)


def _rounded(img, r):
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, img.width - 1, img.height - 1), r, fill=255)
    return m


def _fit(img, w, h):
    img = img.convert("RGB")
    s = max(w / img.width, h / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    l, t = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((l, t, l + w, t + h))


def render(poster_bytes, rank, info=None):
    info = info or {}
    tile = Image.new("RGB", (W, H), (0, 0, 0))
    d = ImageDraw.Draw(tile)

    # --- outlined rank number, bottom aligned with the poster
    txt = str(rank)
    f = F(900, 100)
    cap = f.getbbox("0")[3] - f.getbbox("0")[1]
    size = int(100 * (PH * 0.80) / cap)
    if len(txt) > 1:
        size = int(size * 0.60)
    f = F(900, size)
    l, t, r, b = f.getbbox(txt)
    tracking = -int(size * 0.16) if len(txt) > 1 else 0
    x = 6 - l
    y = PY + PH - b
    if len(txt) == 1:
        d.text((x, y), txt, font=f, fill=(0, 0, 0), stroke_width=7, stroke_fill=(235, 235, 235))
    else:      # "10": draw digits tighter, like the Netflix row
        cx = x
        for ch in txt:
            d.text((cx, y), ch, font=f, fill=(0, 0, 0), stroke_width=7, stroke_fill=(235, 235, 235))
            cx += f.getlength(ch) + tracking

    # --- soft shadow so the poster lifts off the number
    sh = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sh).rounded_rectangle((PX - 10, PY + 6, PX + PW, PY + PH + 10), 18, fill=230)
    tile.paste((0, 0, 0), (0, 0), sh.filter(ImageFilter.GaussianBlur(14)))

    # --- poster with bottom fade for the info line
    p = _fit(Image.open(io.BytesIO(poster_bytes)), PW, PH)
    tile.paste(p, (PX, PY), _rounded(p, 14))

    # --- red badge sitting on the bottom edge
    badge = info.get("badge")
    if badge:
        fb = F(800, 30)
        tw = fb.getlength(badge)
        bw, bh = tw + 40, 50
        bx = PX + (PW - bw) / 2
        by = PY + PH - bh + 4
        d.rounded_rectangle((bx, by, bx + bw, by + bh), 8, fill=RED)
        d.text((bx + bw / 2, by + bh / 2 + 1), badge, font=fb, fill=(255, 255, 255), anchor="mm")

    # --- minimal "Genre · ★ 7.0" line under the poster
    genre, rating = info.get("genre"), info.get("rating")
    parts = []
    if genre:
        parts.append(("t", genre))
    if rating:
        if parts:
            parts.append(("t", "  \u00b7  "))
        parts.append(("star", None))
        parts.append(("t", f" {rating}"))
    if parts:
        fi = F(600, 34)
        widths = [fi.getlength(v) if k == "t" else 30 for k, v in parts]
        cx = PX + (PW - sum(widths)) / 2
        base_y = PY + PH + 92
        for (k, v), w_ in zip(parts, widths):
            if k == "t":
                d.text((cx, base_y), v, font=fi, fill=(210, 210, 210), anchor="ls")
            else:
                _star(d, cx + 14, base_y - 12, 14, STAR)
            cx += w_

    out = io.BytesIO()
    tile.save(out, "JPEG", quality=88, optimize=True, progressive=True)
    return out.getvalue()


def _star(d, cx, cy, r, col):
    import math
    pts = []
    for i in range(10):
        rr = r if i % 2 == 0 else r * 0.45
        a = -math.pi / 2 + i * math.pi / 5
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(pts, fill=col)
