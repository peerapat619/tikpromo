"""Render a 9:16 TikTok-Shop-style video.

Per scene: full-bleed shot (AI video clip, or product photo with Ken Burns) +
yellow feature chip on top + spoken subtitles with highlighted keywords at the bottom.
Scene 1 adds the hook headline + rating badge; the last scene adds the name/checklist/CTA end card;
an optional price card closes the video.
"""
from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .tts import FFMPEG

WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
INK = (28, 24, 32)
CHIP = (255, 214, 64)
HILITE = (255, 222, 0)
RED = (226, 36, 36)
SHOPEE = (238, 77, 45)
GREEN = (40, 190, 90)
PINK = (255, 46, 140)

ROOT = Path(__file__).resolve().parent.parent
FONT_CANDIDATES = [
    *sorted((ROOT / "fonts").glob("*.ttf")),   # drop e.g. Kanit-Bold.ttf here to use your own font
    Path("C:/Windows/Fonts/LeelaUIb.ttf"),
    Path("C:/Windows/Fonts/tahomabd.ttf"),
    Path("/System/Library/Fonts/Supplemental/Thonburi.ttc"),
    Path("/usr/share/fonts/truetype/tlwg/Loma-Bold.ttf"),
]
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}

_EMOJI = re.compile("[\U00010000-\U0010FFFF\u2600-\u27BF\uFE0F\u200D\u2B00-\u2BFF]")
_NO_LINE_START = set("\u0e30\u0e31\u0e32\u0e33\u0e34\u0e35\u0e36\u0e37\u0e38\u0e39\u0e3a\u0e45\u0e47\u0e48\u0e49\u0e4a\u0e4b\u0e4c\u0e4d\u0e4e")
_NO_LINE_END = set("\u0e40\u0e41\u0e42\u0e43\u0e44")
_MARKS = _NO_LINE_START - {"\u0e30", "\u0e32", "\u0e33", "\u0e45"}


# ---------------------------------------------------------------- text helpers
def font_path() -> str:
    for p in FONT_CANDIDATES:
        if p.exists():
            return str(p)
    raise FileNotFoundError("ไม่พบฟอนต์ภาษาไทย: ใส่ไฟล์ .ttf ไว้ในโฟลเดอร์ fonts/")


_font_cache: dict[int, ImageFont.FreeTypeFont] = {}


def font(size: int) -> ImageFont.FreeTypeFont:
    size = max(8, int(size))
    if size not in _font_cache:
        _font_cache[size] = ImageFont.truetype(font_path(), size)
    return _font_cache[size]


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", _EMOJI.sub("", text or "")).strip()


def vlen(s: str) -> int:
    """Visible length (Thai combining marks take no space)."""
    return sum(1 for c in s if c not in _MARKS)


def wrap(text: str, f: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    """Wrap on spaces; break over-long Thai runs by character without splitting a syllable's marks."""
    lines: list[str] = []
    for para in text.replace("\\n", "\n").split("\n"):
        para = clean(para)
        if not para:
            continue
        cur = ""
        for word in para.split(" "):
            trial = f"{cur} {word}".strip()
            if f.getlength(trial) <= max_w:
                cur = trial
                continue
            if cur:
                lines.append(cur)
            cur = ""
            for ch in word:
                if cur and f.getlength(cur + ch) > max_w and ch not in _NO_LINE_START:
                    cut = len(cur)
                    while cut > 1 and cur[cut - 1] in _NO_LINE_END:
                        cut -= 1
                    lines.append(cur[:cut])
                    cur = cur[cut:]
                cur += ch
        if cur:
            lines.append(cur)
    return lines or [""]


def fit_text(text: str, max_w: int, max_lines: int, start: int, min_size: int = 30):
    size = start
    while size > min_size:
        f = font(size)
        lines = wrap(text, f, max_w)
        if len(lines) <= max_lines:
            return f, lines
        size -= 4
    f = font(min_size)
    return f, wrap(text, f, max_w)[:max_lines]


def chunk_narration(text: str, max_chars: int = 20) -> list[str]:
    """Split narration into subtitle chunks at spaces (Thai phrases are space-separated)."""
    chunks, cur = [], ""
    for w in clean(text).split(" "):
        if cur and vlen(cur) + 1 + vlen(w) > max_chars:
            chunks.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        chunks.append(cur)
    return chunks or [""]


def segments(line: str, keywords: list[str]) -> list[tuple[str, bool]]:
    """Split a line into (text, highlighted) runs."""
    kws = sorted({clean(k) for k in keywords if clean(k)}, key=len, reverse=True)
    if not kws:
        return [(line, False)]
    out, i = [], 0
    pat = re.compile("|".join(re.escape(k) for k in kws))
    for m in pat.finditer(line):
        if m.start() > i:
            out.append((line[i:m.start()], False))
        out.append((m.group(0), True))
        i = m.end()
    if i < len(line):
        out.append((line[i:], False))
    return out


# ---------------------------------------------------------------- graphics
def star_points(cx, cy, r_out, r_in, n=5, rot=-90):
    pts = []
    for i in range(n * 2):
        r = r_out if i % 2 == 0 else r_in
        a = math.radians(rot + i * 180 / n)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def icon_check(d: ImageDraw.ImageDraw, x, y, s):
    d.ellipse((x, y, x + s, y + s), fill=GREEN)
    d.line([(x + s * .27, y + s * .52), (x + s * .44, y + s * .68), (x + s * .74, y + s * .34)],
           fill=WHITE, width=max(2, int(s * .12)), joint="curve")


def icon_star(d: ImageDraw.ImageDraw, x, y, s):
    d.ellipse((x, y, x + s, y + s), fill=RED)
    d.polygon(star_points(x + s / 2, y + s / 2 + s * .03, s * .36, s * .15), fill=WHITE)


def icon_cart(d: ImageDraw.ImageDraw, x, y, s, color=WHITE):
    w = max(2, int(s * .1))
    d.line([(x, y + s * .12), (x + s * .18, y + s * .12), (x + s * .32, y + s * .68), (x + s * .86, y + s * .68),
            (x + s * .98, y + s * .28), (x + s * .24, y + s * .28)], fill=color, width=w, joint="curve")
    for cx in (x + s * .38, x + s * .8):
        d.ellipse((cx - s * .08, y + s * .8, cx + s * .08, y + s * .96), fill=color)


def pill(text: str, size: int, bg, fg, max_w: int, border=None, border_w=0, icon=None,
         stroke=0, stroke_fill=BLACK, pad=(0.6, 0.28), radius=None) -> Image.Image:
    f, lines = fit_text(text, max_w, 1, size, min_size=max(14, size // 2))
    line = lines[0]
    asc, desc = f.getmetrics()
    th = asc + desc
    icon_w = int(th * 0.9) if icon else 0
    gap = int(th * 0.25) if icon else 0
    px, py = int(th * pad[0]), int(th * pad[1])
    w = int(f.getlength(line)) + icon_w + gap + 2 * px + 2 * stroke
    h = th + 2 * py
    sh = max(4, h // 12)
    im = Image.new("RGBA", (w + sh + 4, h + sh + 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    r = radius if radius is not None else h // 2
    d.rounded_rectangle((2 + sh // 2, 2 + sh, 2 + w + sh // 2, 2 + h + sh), radius=r, fill=(0, 0, 0, 80))
    d.rounded_rectangle((2, 2, 2 + w, 2 + h), radius=r, fill=bg, outline=border, width=border_w)
    x = 2 + px
    if icon:
        icon(d, x, 2 + py + (th - icon_w) / 2 + th * .04, icon_w)
        x += icon_w + gap
    d.text((x + stroke, 2 + py), line, font=f, fill=fg, stroke_width=stroke, stroke_fill=stroke_fill)
    return im


def subtitle_img(text: str, keywords: list[str], max_w: int, size: int) -> Image.Image:
    """White bold subtitle with a thick black outline; keywords in yellow (max 2 lines)."""
    f, lines = fit_text(text, max_w, 2, size, min_size=size * 2 // 3)
    stroke = max(4, f.size // 9)
    asc, desc = f.getmetrics()
    lh = int((asc + desc) * 1.05)
    w = int(max(f.getlength(l) for l in lines)) + 2 * stroke + 8
    im = Image.new("RGBA", (w, lh * len(lines) + 2 * stroke + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i, line in enumerate(lines):
        x = (w - f.getlength(line)) / 2
        for seg, hi in segments(line, keywords):
            d.text((x, stroke + 4 + i * lh), seg, font=f, fill=HILITE if hi else WHITE,
                   stroke_width=stroke, stroke_fill=BLACK)
            x += f.getlength(seg)
    return im


def big_text(text: str, max_w: int, size: int, fill, stroke_fill, stroke_k=0.1, max_lines=1) -> Image.Image:
    f, lines = fit_text(text, max_w, max_lines, size, min_size=size // 2)
    stroke = max(3, int(f.size * stroke_k))
    asc, desc = f.getmetrics()
    lh = asc + desc
    w = int(max(f.getlength(l) for l in lines)) + 2 * stroke + 12
    im = Image.new("RGBA", (w, lh * len(lines) + 2 * stroke + 12), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i, l in enumerate(lines):
        # drop shadow, then outlined text
        d.text(((w - f.getlength(l)) / 2 + 4, stroke + 10 + i * lh), l, font=f, fill=(0, 0, 0, 110),
               stroke_width=stroke, stroke_fill=(0, 0, 0, 110))
        d.text(((w - f.getlength(l)) / 2, stroke + 6 + i * lh), l, font=f, fill=fill,
               stroke_width=stroke, stroke_fill=stroke_fill)
    return im


def starburst(rating: str, size: int) -> Image.Image:
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = size / 2
    d.polygon(star_points(c, c, c * .98, c * .8, n=14), fill=(255, 196, 0))
    d.polygon(star_points(c, c, c * .88, c * .7, n=14), fill=(236, 52, 24))
    f = font(int(size * .3))
    t = clean(rating)
    tw = f.getlength(t)
    sw = size * .2
    x0 = c - (tw + sw * 1.05) / 2
    asc, desc = f.getmetrics()
    d.text((x0, c - (asc + desc) / 2), t, font=f, fill=WHITE, stroke_width=max(2, size // 40), stroke_fill=(120, 10, 0))
    d.polygon(star_points(x0 + tw + sw * .62, c + size * .01, sw / 2, sw / 4.6), fill=WHITE)
    return im.rotate(10, resample=Image.BICUBIC)


def cover(img: Image.Image, w: int, h: int, resample=Image.LANCZOS) -> Image.Image:
    s = max(w / img.width, h / img.height)
    r = img.resize((math.ceil(img.width * s), math.ceil(img.height * s)), resample)
    x, y = (r.width - w) // 2, (r.height - h) // 2
    return r.crop((x, y, x + w, y + h))


def placeholder(name: str, size=1080) -> Image.Image:
    im = Image.new("RGB", (size, int(size * 16 / 9)))
    d = ImageDraw.Draw(im)
    for y in range(im.height):
        t = y / im.height
        d.line([(0, y), (size, y)], fill=(int(40 + 180 * t), int(20 + 10 * t), int(60 + 60 * t)))
    f, lines = fit_text(name, size - 160, 3, 120)
    asc, desc = f.getmetrics()
    y0 = (im.height - (asc + desc) * len(lines)) / 2
    for i, l in enumerate(lines):
        d.text(((size - f.getlength(l)) / 2, y0 + i * (asc + desc)), l, font=f, fill=WHITE,
               stroke_width=5, stroke_fill=BLACK)
    return im


def product_card(img: Image.Image, box_w: int, box_h: int) -> Image.Image:
    s = min(box_w / img.width, box_h / img.height)
    w, h = int(img.width * s), int(img.height * s)
    photo = img.convert("RGB").resize((w, h), Image.LANCZOS)
    m = 40
    card = Image.new("RGBA", (w + 2 * m, h + 2 * m), (0, 0, 0, 0))
    shadow = Image.new("L", card.size, 0)
    ImageDraw.Draw(shadow).rounded_rectangle((m, m + 14, m + w, m + h + 14), radius=44, fill=150)
    card.putalpha(shadow.filter(ImageFilter.GaussianBlur(18)))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w, h), radius=44, fill=255)
    card.paste(photo, (m, m), mask)
    return card


def ease(t: float) -> float:
    return 1 - (1 - min(max(t, 0.0), 1.0)) ** 3


def back_ease(t: float) -> float:
    """Overshoot pop (0 -> 1.1 -> 1)."""
    t = min(max(t, 0.0), 1.0)
    c = 1.9
    return 1 + (c + 1) * (t - 1) ** 3 + c * (t - 1) ** 2


def scaled(im: Image.Image, s: float) -> Image.Image:
    if abs(s - 1) < 0.01:
        return im
    return im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.BILINEAR)


def faded(im: Image.Image, a: float) -> Image.Image:
    if a >= 1:
        return im
    r, g, b, al = im.split()
    return Image.merge("RGBA", (r, g, b, al.point(lambda v: int(v * a))))


# ---------------------------------------------------------------- shot sources
class ImageSource:
    """Product photo: full-bleed Ken Burns for tall photos, card on blurred background for square/wide ones."""

    def __init__(self, img: Image.Image, W: int, H: int, effect: str):
        self.W, self.H, self.effect = W, H, effect
        img = img.convert("RGB")
        self.full = img.width / img.height <= 0.8
        if self.full:
            self.big = cover(img, int(W * 1.15), int(H * 1.15))
        else:
            bg = cover(img, W, H).filter(ImageFilter.GaussianBlur(W // 28))
            self.bg = ImageEnhance.Brightness(bg).enhance(0.6)
            self.card = product_card(img, int(W * 0.9), int(H * 0.5))

    def _motion(self, p):
        z0, z1, dx = {"zoom_in": (1.0, 1.15, 0), "zoom_out": (1.15, 1.0, 0),
                      "pan_left": (1.08, 1.08, 1), "pan_right": (1.08, 1.08, -1)}.get(self.effect, (1.0, 1.12, 0))
        return z0 + (z1 - z0) * p, dx * (0.5 - p) * 2

    def frame(self, t: float, dur: float) -> Image.Image:
        W, H = self.W, self.H
        z, dx = self._motion(ease(t / max(dur, .01)) * .3 + (t / max(dur, .01)) * .7)
        if self.full:
            bw, bh = self.big.size
            cw, ch = bw / z, bh / z
            cx = bw / 2 + dx * (bw - cw) / 2
            box = (cx - cw / 2, (bh - ch) / 2, cx + cw / 2, (bh + ch) / 2)
            return self.big.resize((W, H), Image.BILINEAR, box=box)
        f = self.bg.copy()
        z = (0.94 + 0.06 * ease(t / 0.35)) * (0.9 + (z - 1.0) * 0.9)
        c = scaled(self.card, z)
        f.paste(c, ((W - c.width) // 2 + int(dx * W * 0.05), int(H * 0.46) - c.height // 2), c)
        return f

    def close(self):
        pass


class VideoSource:
    """AI video clip, scaled/cropped to fill the frame. Holds the last frame if the clip is shorter than the scene."""

    def __init__(self, path: str, W: int, H: int, fps: int):
        self.path, self.W, self.H, self.fps = path, W, H, fps
        self.proc = None
        self.last = None
        self.n = 0

    def frame(self, t: float, dur: float) -> Image.Image:
        if self.proc is None:
            vf = f"scale={self.W}:{self.H}:force_original_aspect_ratio=increase,crop={self.W}:{self.H},fps={self.fps}"
            self.proc = subprocess.Popen([FFMPEG, "-loglevel", "error", "-i", self.path, "-an", "-vf", vf,
                                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        size = self.W * self.H * 3
        buf = self.proc.stdout.read(size) if self.proc.stdout else b""
        if len(buf) == size:
            self.last = Image.frombytes("RGB", (self.W, self.H), buf)
        elif self.last is None:
            self.last = Image.new("RGB", (self.W, self.H))
        return self.last

    def close(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()


def make_source(media, W, H, fps, effect):
    if isinstance(media, (str, Path)) and Path(media).suffix.lower() in VIDEO_EXT:
        return VideoSource(str(media), W, H, fps)
    return ImageSource(media, W, H, effect)


# ---------------------------------------------------------------- renderer
class Renderer:
    def __init__(self, width=1080, height=1920, fps=30):
        self.W, self.H, self.fps = width, height, fps
        self.k = width / 1080
        # readability shade: darker at the top and bottom where text sits
        shade = Image.new("L", (1, height))
        for y in range(height):
            t = y / height
            a = 0
            if t > 0.55:
                a = int(150 * ((t - 0.55) / 0.45) ** 1.4)
            elif t < 0.25:
                a = int(70 * (1 - t / 0.25))
            shade.putpixel((0, y), a)
        self.shade = Image.new("RGBA", (width, height), (0, 0, 0, 255))
        self.shade.putalpha(shade.resize((width, height)))

    def px(self, v: float) -> int:
        return int(v * self.k)

    # ---- scene preparation
    def prepare_scene(self, media, *, effect: str, narration: str, voice_len: float, keywords=(),
                      chip: str = "", hook: dict | None = None, end: dict | None = None) -> dict:
        W = self.W
        sc = {"kind": "shot", "src": make_source(media, W, self.H, self.fps, effect)}
        sc["chip"] = pill(chip, self.px(44), CHIP, INK, int(W * 0.86), border=INK, border_w=self.px(4)) if chip else None

        # subtitles timed in proportion to their length across the spoken part of the scene
        chunks = chunk_narration(narration, 20)
        total = sum(vlen(c) for c in chunks) or 1
        t, subs = 0.05, []
        span = max(voice_len - 0.05, 0.5)
        for c in chunks:
            d = span * vlen(c) / total
            subs.append((subtitle_img(c, list(keywords), int(W * 0.9), self.px(72)), t, t + d))
            t += d
        sc["subs"] = subs

        sc["hook"] = None
        if hook and (hook.get("title") or hook.get("subtitle")):
            title = big_text(hook.get("title", ""), int(W * 0.86), self.px(118), (255, 206, 0), (150, 34, 0), 0.09) \
                if hook.get("title") else None
            sub = big_text(hook.get("subtitle", ""), int(W * 0.8), self.px(60), (255, 150, 20), WHITE, 0.08) \
                if hook.get("subtitle") else None
            badge = starburst(hook["rating"], self.px(190)) if hook.get("rating") else None
            sc["hook"] = (title.rotate(4, expand=True, resample=Image.BICUBIC) if title else None, sub, badge)

        sc["end"] = None
        if end:
            name = pill(end["name"], self.px(50), (40, 34, 52), (255, 214, 0), int(W * 0.8),
                        border=(255, 214, 0), border_w=self.px(4))
            items = []
            for text in end.get("items", []):
                items.append(pill(text, self.px(36), (255, 255, 255, 236), INK, int(W * 0.8), icon=icon_check))
            if end.get("proof"):
                items.append(pill(end["proof"], self.px(36), CHIP, INK, int(W * 0.84), icon=icon_star))
            color = SHOPEE if end.get("channel") == "shopee" else RED
            cta = pill(end.get("cta") or "กดสินค้าด้านล่างได้เลย", self.px(56), color, WHITE, int(W * 0.86),
                       border=(110, 12, 8), border_w=self.px(4),
                       icon=lambda d, x, y, s: icon_cart(d, x, y, s), stroke=self.px(2), stroke_fill=(110, 12, 8))
            sc["end"] = {"name": name, "items": items, "cta": cta.rotate(3, expand=True, resample=Image.BICUBIC)}
        return sc

    def prepare_price_card(self, price: str, lines: list[str]) -> dict:
        W, H = self.W, self.H
        bg = Image.new("RGB", (W, H))
        d = ImageDraw.Draw(bg)
        for y in range(H):
            t = y / H
            if t < 0.6:
                c = (int(16 + 30 * t), int(4 + 4 * t), int(12 + 20 * t))
            else:
                u = (t - 0.6) / 0.4
                c = (int(34 + 200 * u ** 1.5), int(6 + 34 * u ** 1.5), int(24 + 110 * u ** 1.5))
            d.line([(0, y), (W, y)], fill=c)
        r = self.px(300)
        cx, cy = W // 2, int(H * 0.33)
        m = self.px(16)
        ring = Image.new("RGBA", (2 * (r + m), 2 * (r + m)), (0, 0, 0, 0))
        ImageDraw.Draw(ring).ellipse((m, m, m + 2 * r, m + 2 * r), outline=PINK + (255,), width=self.px(12))
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        glow.alpha_composite(ring, (cx - r - m, cy - r - m))
        glow = glow.filter(ImageFilter.GaussianBlur(self.px(22)))
        price_txt = clean(price)
        if price_txt and not price_txt.startswith("฿"):
            price_txt = "฿" + re.sub(r"\s*(บาท|฿)\s*$", "", price_txt)
        p_img = big_text(price_txt, int(r * 1.65), self.px(210), WHITE, (200, 20, 110), 0.05)
        line_imgs = [big_text("· " + l, int(W * 0.8), self.px(70), WHITE, (60, 0, 30), 0.04) for l in lines]
        return {"kind": "price", "bg": bg, "ring": ring, "glow": glow, "price": p_img, "lines": line_imgs,
                "center": (cx, cy)}

    # ---- frames
    def price_frame(self, sc: dict, t: float) -> Image.Image:
        W, H = self.W, self.H
        f = sc["bg"].copy().convert("RGBA")
        s = back_ease(t / 0.45)
        if s > 0.02:
            f.alpha_composite(faded(sc["glow"], min(1.0, s)))
            cx, cy = sc["center"]
            ring = scaled(sc["ring"], s)
            f.alpha_composite(ring, (cx - ring.width // 2, cy - ring.height // 2))
            p = scaled(sc["price"], s)
            f.alpha_composite(p, (cx - p.width // 2, cy - p.height // 2))
        y = int(H * 0.54)
        for i, im in enumerate(sc["lines"]):
            a = ease((t - 0.35 - i * 0.18) / 0.3)
            if a > 0:
                f.alpha_composite(faded(im, a), ((W - im.width) // 2, y + int((1 - a) * self.px(40))))
            y += int(im.height * 0.95)
        # equalizer bars
        d = ImageDraw.Draw(f)
        n, bw = 16, self.px(34)
        gap = (W - self.px(80) - n * bw) / (n - 1)
        for i in range(n):
            h = self.px(30) + self.px(34) * (0.5 + 0.5 * math.sin(t * 7 + i * 0.7))
            x = self.px(40) + i * (bw + gap)
            yc = int(H * 0.8)
            d.rounded_rectangle((x, yc - h / 2, x + bw, yc + h / 2), radius=bw // 2, fill=(255, 120, 190, 230))
        return f.convert("RGB")

    def frame(self, sc: dict, t: float, dur: float) -> Image.Image:
        if sc["kind"] == "price":
            return self.price_frame(sc, t)
        W, H = self.W, self.H
        f = sc["src"].frame(t, dur).convert("RGBA")
        f.alpha_composite(self.shade)

        if sc["chip"] is not None:
            c = scaled(sc["chip"], back_ease((t - 0.1) / 0.35))
            if t > 0.1:
                f.alpha_composite(c, ((W - c.width) // 2, int(H * 0.19) - c.height // 2))

        if sc["hook"]:
            title, sub, badge = sc["hook"]
            y = int(H * 0.13)
            if title is not None:
                s = back_ease(t / 0.4)
                if s > 0.02:
                    im = scaled(title, s)
                    f.alpha_composite(im, ((W - im.width) // 2, y + (title.height - im.height) // 2))
                y += int(title.height * 0.86)
            if sub is not None:
                a = ease((t - 0.25) / 0.3)
                if a > 0:
                    f.alpha_composite(faded(sub, a), ((W - sub.width) // 2, y))
                if badge is not None:
                    s = back_ease((t - 0.45) / 0.35)
                    if s > 0.02:
                        b = scaled(badge, s)
                        bx = min(W - badge.width - self.px(12), (W + sub.width) // 2 + self.px(4))
                        by = y + sub.height // 2 - badge.height // 2
                        f.alpha_composite(b, (bx + (badge.width - b.width) // 2, by + (badge.height - b.height) // 2))

        if sc["end"]:
            e = sc["end"]
            x0, y = self.px(48), int(H * 0.15)
            a = ease((t - 0.05) / 0.3)
            if a > 0:
                f.alpha_composite(faded(e["name"], a), (x0 + int((1 - a) * -self.px(60)), y))
            y += e["name"].height + self.px(6)
            for i, it in enumerate(e["items"]):
                a = ease((t - 0.35 - i * 0.45) / 0.3)
                if a > 0:
                    f.alpha_composite(faded(it, a), (x0 + int((1 - a) * -self.px(50)), y))
                y += it.height + self.px(2)
            t_cta = 0.35 + len(e["items"]) * 0.45
            s = back_ease((t - t_cta) / 0.4)
            if s > 0.02:
                pulse = 1 + (0.04 * math.sin((t - t_cta) * 2 * math.pi * 1.4) if t > t_cta + 0.4 else 0)
                c = scaled(e["cta"], s * pulse)
                f.alpha_composite(c, ((W - c.width) // 2, int(H * 0.6) - c.height // 2))

        cur = None
        for im, ts, te in sc["subs"]:
            if t >= ts:
                cur = (im, ts)
        if cur:
            im, ts = cur
            s = 0.88 + 0.12 * ease((t - ts) / 0.12)
            im2 = scaled(im, s)
            f.alpha_composite(im2, ((W - im2.width) // 2, int(H * 0.775) - im2.height // 2))
        return f.convert("RGB")

    # ---- encode
    def render(self, scenes: list[dict], durations: list[float], audio: Path, out: Path,
               bgm: str | None = None, bgm_volume: float = 0.15, on_progress=lambda f: None) -> None:
        W, H, fps = self.W, self.H, self.fps
        cmd = [FFMPEG, "-y", "-loglevel", "error",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
               "-i", str(audio)]
        if bgm:
            cmd += ["-stream_loop", "-1", "-i", bgm,
                    "-filter_complex",
                    f"[2:a]volume={bgm_volume}[m];[1:a][m]amix=inputs=2:duration=first:normalize=0[a]",
                    "-map", "0:v", "-map", "[a]"]
        else:
            cmd += ["-map", "0:v", "-map", "1:a"]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(out)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

        total_frames = int(round(sum(durations) * fps))
        xfade = int(0.2 * fps)
        done, prev_last = 0, None
        try:
            for sc, dur in zip(scenes, durations):
                n = int(round(dur * fps))
                try:
                    for i in range(n):
                        img = self.frame(sc, i / fps, dur)
                        if prev_last is not None and i < xfade:
                            img = Image.blend(prev_last, img, (i + 1) / (xfade + 1))
                        proc.stdin.write(img.tobytes())
                        if i == n - 1:
                            prev_last = img
                        if (done + i) % 15 == 0:
                            on_progress((done + i) / total_frames)
                finally:
                    if "src" in sc:
                        sc["src"].close()
                done += n
            proc.stdin.close()
        except BrokenPipeError:
            pass
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg ล้มเหลว: {err.strip()}")
        on_progress(1.0)
