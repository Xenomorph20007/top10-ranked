"""Ranked poster overlay in the same look as the Nuvio sports banners:
Barlow Condensed, white type with a soft shadow, dark pitch-black fade, lime accent."""
import io, os
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_XB = os.path.join(HERE, "fonts", "BarlowCondensed-ExtraBold.ttf")
FONT_B = os.path.join(HERE, "fonts", "BarlowCondensed-Bold.ttf")

W, H = 580, 870
INK = (12, 20, 16)          # #0c1410
LIME = (182, 242, 58)       # #b6f23a


def _fit(img):
    img = img.convert("RGB")
    s = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    l, t = (img.width - W) // 2, (img.height - H) // 2
    return img.crop((l, t, l + W, t + H))


def _fade():
    """Dark fade from the left edge and the bottom so the number always reads."""
    a = Image.new("L", (W, H), 0)
    px = a.load()
    for x in range(W):
        fx = max(0.0, 1 - x / (W * 0.62)) ** 1.6
        for y in range(H):
            fy = max(0.0, (y - H * 0.45) / (H * 0.55)) ** 1.8
            px[x, y] = int(235 * min(1.0, fx * 0.95 + fy * 0.55))
    return a


_FADE = None


def render(poster_bytes, rank, label="TODAY", info=None):
    info = info or {}
    global _FADE
    if _FADE is None:
        _FADE = _fade()
    base = _fit(Image.open(io.BytesIO(poster_bytes)))
    base.paste(Image.new("RGB", (W, H), INK), (0, 0), _FADE)

    txt = str(rank)
    # big numeral: same height for every rank (cap height ~ 27% of the poster)
    f = ImageFont.truetype(FONT_XB, 400)
    cap = f.getbbox("0")[3] - f.getbbox("0")[1]
    size = int(400 * (H * 0.27) / cap)
    f = ImageFont.truetype(FONT_XB, size)
    l, t, r, b = f.getbbox(txt)
    x = 26 - l
    y = H - 34 - b

    # soft shadow, like the sports titles
    sh = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sh).text((x + 6, y + 10), txt, font=f, fill=200)
    sh = sh.filter(ImageFilter.GaussianBlur(18))
    base.paste(Image.new("RGB", (W, H), (0, 0, 0)), (0, 0), sh)

    d = ImageDraw.Draw(base)
    d.text((x, y), txt, font=f, fill=(255, 255, 255))

    # lime accent bar + small label above the number
    top = y + t
    lf = ImageFont.truetype(FONT_B, 34)
    lab = f"TOP 10 \u00b7 {label}"
    lb = lf.getbbox(lab)
    ly = top - 22 - (lb[3] - lb[1])
    d.rectangle((28, ly + lb[1] - 2, 34, ly + lb[3] + 2), fill=LIME)
    sh2 = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sh2).text((46, ly + 2), lab, font=lf, fill=180)
    base.paste(Image.new("RGB", (W, H), (0, 0, 0)), (0, 0), sh2.filter(ImageFilter.GaussianBlur(4)))
    d.text((46, ly), lab, font=lf, fill=LIME)

    # --- Nuvio-style extras
    INTER = os.path.join(HERE, "fonts", "Inter-800.ttf")
    badge = info.get("badge")
    if badge:                                   # red pill, top-left
        fb = ImageFont.truetype(INTER, 34)
        tw = fb.getlength(badge)
        bx, by, bw, bh = 22, 22, tw + 36, 56
        sh3 = Image.new("L", (W, H), 0)
        ImageDraw.Draw(sh3).rounded_rectangle((bx, by + 4, bx + bw, by + bh + 4), 12, fill=160)
        base.paste(Image.new("RGB", (W, H), (0, 0, 0)), (0, 0), sh3.filter(ImageFilter.GaussianBlur(8)))
        d.rounded_rectangle((bx, by, bx + bw, by + bh), 12, fill=(229, 9, 20))
        d.text((bx + bw / 2, by + bh / 2 + 1), badge, font=fb, fill=(255, 255, 255), anchor="mm")
    genre, rating = info.get("genre"), info.get("rating")
    if genre or rating:                         # "Genre · ★ 7.0", bottom-right
        fi = ImageFont.truetype(INTER, 32)
        right, base_y = W - 24, H - 40
        items = []
        if genre:
            items.append(("t", genre))
        if rating:
            if items:
                items.append(("t", " \u00b7 "))
            items += [("star", None), ("t", f" {rating}")]
        widths = [fi.getlength(v) if k == "t" else 30 for k, v in items]
        cx = right - sum(widths)
        cx = max(cx, x + (r - l) + 18)          # never run into the number
        pill = Image.new("L", (W, H), 0)
        ImageDraw.Draw(pill).rounded_rectangle((cx - 14, base_y - 38, cx + sum(widths) + 14, base_y + 14), 14, fill=190)
        base.paste(Image.new("RGB", (W, H), (0, 0, 0)), (0, 0), pill)
        for (k, v), w_ in zip(items, widths):
            if k == "t":
                d.text((cx, base_y), v, font=fi, fill=(240, 240, 240), anchor="ls")
            else:
                _star(d, cx + 14, base_y - 12, 14, (245, 197, 24))
            cx += w_

    out = io.BytesIO()
    base.save(out, "JPEG", quality=88, optimize=True, progressive=True)
    return out.getvalue()


def _star(d, cx, cy, r, col):
    import math
    pts = []
    for i in range(10):
        rr = r if i % 2 == 0 else r * 0.45
        a = -math.pi / 2 + i * math.pi / 5
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(pts, fill=col)
