"""Stick-man explainer videos (the viral "stick figure + narrator" format), drawn procedurally.

Claude writes a script where each scene says: what the narrator says, a big caption, and a small layout:
actors (stick figures with an action, emotion, prop, speech bubble) and objects (house, money, chart...).
This module animates it at 2x supersampling for smooth lines, adds subtitles + voice-over, and encodes MP4.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw

from . import tts
from .render import (Renderer, back_ease, big_text, chunk_narration, clean, ease, fit_text, font, scaled,
                     subtitle_img, vlen, star_points)
from .script_ai import MODEL

ACTIONS = ["stand", "talk", "walk", "run", "wave", "point", "think", "celebrate", "shocked", "sad", "cry",
           "angry", "shrug", "facepalm", "sit", "hold", "dance", "fall", "sleep"]
EMOTIONS = ["neutral", "happy", "sad", "angry", "surprised"]
PROPS = ["none", "phone", "money", "coffee", "book", "laptop", "heart", "bag", "flower", "sign"]
OBJECTS = ["house", "building", "tree", "desk", "chair", "bed", "car", "sun", "moon", "cloud", "money", "coin",
           "clock", "chart_up", "chart_down", "lightbulb", "question", "exclamation", "heart", "trophy", "door",
           "star", "arrow"]
INKS = {"black": (20, 20, 20), "red": (220, 40, 40), "blue": (30, 100, 220), "green": (30, 150, 70),
        "orange": (240, 130, 20), "purple": (130, 60, 200)}
BACKGROUNDS = ["white", "paper", "sky", "night"]
FORMATS = {
    "story": "เล่าเรื่องชีวิต/เหตุการณ์ มีจุดพลิก ตอนจบมีข้อคิด",
    "compare": "เปรียบเทียบ A vs B (เช่น คนจน vs คนรวย, คนขยัน vs คนขี้เกียจ) ใช้จอแบ่งครึ่งซ้าย-ขวา",
    "explain": "อธิบายความรู้/ข้อเท็จจริงให้เข้าใจง่าย ทีละขั้น",
    "funny": "ตลก มุกเรียลๆ ในชีวิตประจำวัน หักมุมตอนจบ",
    "whatif": "จะเกิดอะไรขึ้นถ้า... ไล่ผลลัพธ์ทีละขั้นจนถึงจุดสุดโต่ง",
}
SS = 2  # supersampling factor

# ---------------------------------------------------------------- figure
H_FIG = 520           # stick-figure height in 1080-wide units
SEG = {"head": .115, "torso": .30, "ua": .17, "fa": .16, "th": .22, "sh": .21}


def _pose(action: str, t: float, emotion: str) -> dict:
    """Joint angles in degrees from straight down; + = toward the facing side. A = front limb, B = back limb."""
    p = dict(A_ua=18, A_fa=-4, B_ua=-18, B_fa=4, A_th=7, A_sh=0, B_th=-7, B_sh=0,
             lean=0, tilt=0, dy=0.0, dx=0.0, rot=0, mouth=0.0, extra=None)
    breath = math.sin(t * 2.2)
    p["A_ua"] += 2 * breath
    p["B_ua"] -= 2 * breath
    if action == "talk":
        s = math.sin(t * 5)
        p.update(A_ua=40 + 14 * s, A_fa=-45 - 20 * math.sin(t * 5 + 1), mouth=abs(math.sin(t * 9)))
    elif action in ("walk", "run"):
        fast = action == "run"
        w = t * (11 if fast else 7)
        s = math.sin(w)
        amp_l, amp_a = (42, 50) if fast else (24, 22)
        p.update(A_th=amp_l * s, B_th=-amp_l * s, A_sh=-abs(amp_l * 1.1 * max(0, -s)), B_sh=-abs(amp_l * 1.1 * max(0, s)),
                 A_ua=-amp_a * s, B_ua=amp_a * s, A_fa=-70 if fast else -15, B_fa=-70 if fast else -15,
                 lean=12 if fast else 3, dy=-abs(math.cos(w)) * (.03 if fast else .012))
    elif action == "wave":
        p.update(A_ua=155, A_fa=25 * math.sin(t * 9))
    elif action == "point":
        p.update(A_ua=88, A_fa=0, lean=4)
    elif action == "think":
        p.update(A_ua=22, A_fa=150, tilt=10, B_ua=-10, B_fa=-60, extra="think")
    elif action == "celebrate":
        j = abs(math.sin(t * 6))
        p.update(A_ua=150 + 12 * math.sin(t * 12), B_ua=-150 - 12 * math.sin(t * 12), A_fa=0, B_fa=0,
                 dy=-j * .14, A_th=10 + 25 * j, A_sh=-40 * j, B_th=-10 - 25 * j, B_sh=-40 * j)
    elif action == "shocked":
        p.update(A_ua=135, B_ua=-135, A_fa=20, B_fa=-20, dx=math.sin(t * 50) * .004,
                 dy=-max(0, math.sin(min(t, .3) / .3 * math.pi)) * .06, extra="shock")
    elif action in ("sad", "cry"):
        p.update(A_ua=5, B_ua=-5, A_fa=0, B_fa=0, lean=10, tilt=-18, extra="tears" if action == "cry" else None)
    elif action == "angry":
        p.update(A_ua=40, A_fa=-115, B_ua=-40, B_fa=115, dx=math.sin(t * 45) * .005, extra="steam")
    elif action == "shrug":
        k = .5 + .5 * math.sin(t * 3)
        p.update(A_ua=45, A_fa=-115 - 10 * k, B_ua=-45, B_fa=115 + 10 * k, tilt=6 * k)
    elif action == "facepalm":
        p.update(A_ua=15, A_fa=158, tilt=-10, lean=5)
    elif action == "sit":
        p.update(A_th=88, B_th=82, A_sh=-88, B_sh=-82, A_ua=25, A_fa=-60, B_ua=10, B_fa=-50)
    elif action == "hold":
        p.update(A_ua=45, A_fa=-55)
    elif action == "dance":
        s = math.sin(t * 6)
        p.update(A_ua=120 * (s > 0) + 30, B_ua=-120 * (s <= 0) - 30, A_fa=40 * s, B_fa=-40 * s,
                 A_th=15 + 10 * s, B_th=-15 + 10 * s, lean=8 * s, dy=-abs(s) * .03)
    elif action in ("fall", "sleep"):
        # sleep: head to the left (the bed's pillow side); fall: head to the right
        p.update(rot=-90 if action == "sleep" else 90, A_ua=10, B_ua=-10,
                 extra="zzz" if action == "sleep" else "dizzy")
    if emotion == "sad" and action == "stand":
        p.update(tilt=-12, lean=6)
    return p


def _vec(angle_deg: float, length: float, f: int):
    a = math.radians(angle_deg)
    return math.sin(a) * length * f, math.cos(a) * length


def draw_figure(d: ImageDraw.ImageDraw, x: float, ground: float, h: float, action: str, emotion: str,
                facing: str, ink, t: float, prop: str = "none", bg_fill=(255, 255, 255)):
    f = 1 if facing != "left" else -1
    p = _pose(action, t, emotion)
    lw = max(3, int(h * .038))
    L = {k: v * h for k, v in SEG.items()}

    # skeleton in local coords with the hip at (0,0)
    def leg(th, sh):
        kx, ky = _vec(th, L["th"], f)
        fx, fy = _vec(th + sh, L["sh"], f)
        return (kx, ky), (kx + fx, ky + fy)
    knA, ftA = leg(p["A_th"], p["A_sh"])
    knB, ftB = leg(p["B_th"], p["B_sh"])
    lean = math.radians(p["lean"]) * f
    neck = (math.sin(lean) * L["torso"], -math.cos(lean) * L["torso"])
    sh_pt = (neck[0] - math.sin(lean) * h * .03, neck[1] + math.cos(lean) * h * .03)

    def arm(ua, fa):
        ex, ey = _vec(ua, L["ua"], f)
        hx, hy = _vec(ua + fa, L["fa"], f)
        return (sh_pt[0] + ex, sh_pt[1] + ey), (sh_pt[0] + ex + hx, sh_pt[1] + ey + hy)
    elA, hdA = arm(p["A_ua"], p["A_fa"])
    elB, hdB = arm(p["B_ua"], p["B_fa"])
    tilt = math.radians(p["tilt"]) * f
    hr = L["head"]
    head = (neck[0] + math.sin(lean + tilt * .6) * (hr * 1.05), neck[1] - math.cos(lean + tilt * .6) * (hr * 1.05))

    # where the hip sits: feet on the ground (or lying down)
    if p["rot"]:
        # lying down: centre the body on x (legs one way, head the other)
        hip_w = (x - math.copysign(h * .08, p["rot"]), ground - lw * 1.2)
    else:
        lowest = max(ftA[1], ftB[1], knA[1], knB[1])
        hip_w = (x + p["dx"] * h * 3, ground - lowest + p["dy"] * h * 3)
    rot = math.radians(p["rot"]) * f

    def W(pt):
        px, py = pt
        if rot:
            px, py = px * math.cos(rot) - py * math.sin(rot), px * math.sin(rot) + py * math.cos(rot)
        return hip_w[0] + px, hip_w[1] + py

    def seg(a, b):
        a, b = W(a), W(b)
        d.line([a, b], fill=ink, width=lw)
        for c in (a, b):
            d.ellipse((c[0] - lw / 2, c[1] - lw / 2, c[0] + lw / 2, c[1] + lw / 2), fill=ink)

    for kn, ft in ((knB, ftB), (knA, ftA)):
        seg((0, 0), kn)
        seg(kn, ft)
    seg((0, 0), neck)
    seg(sh_pt, elB)
    seg(elB, hdB)
    seg(sh_pt, elA)
    seg(elA, hdA)

    # head + face
    hc = W(head)
    d.ellipse((hc[0] - hr, hc[1] - hr, hc[0] + hr, hc[1] + hr), fill=bg_fill, outline=ink, width=lw)
    fx = f * (1 if not rot else 0)
    ex = hc[0] + fx * hr * .32
    ey = hc[1] - hr * .12 + (hr * .25 if p["tilt"] < -8 else 0)
    er = hr * (.13 if emotion == "surprised" or action == "shocked" else .09)
    closed = action == "sleep"
    for ox in (-hr * .3, hr * .3):
        if closed:
            d.line([(ex + ox - er, ey), (ex + ox + er, ey)], fill=ink, width=max(2, lw // 2))
        else:
            d.ellipse((ex + ox - er, ey - er, ex + ox + er, ey + er), fill=ink)
    bw = max(2, lw // 2)
    if emotion == "angry" or action == "angry":
        for s in (-1, 1):
            d.line([(ex + s * hr * .5, ey - hr * .32), (ex + s * hr * .12, ey - hr * .18)], fill=ink, width=bw)
    if emotion == "sad" or action in ("sad", "cry"):
        for s in (-1, 1):
            d.line([(ex + s * hr * .48, ey - hr * .16), (ex + s * hr * .14, ey - hr * .3)], fill=ink, width=bw)
    my = ey + hr * .42
    mw = hr * .32
    if p["mouth"] > .3 or emotion == "surprised" or action == "shocked":
        o = hr * (.1 + .1 * max(p["mouth"], .6 if action == "shocked" or emotion == "surprised" else 0))
        d.ellipse((ex - o * .8, my - o, ex + o * .8, my + o), fill=ink)
    elif emotion == "happy" or action in ("celebrate", "dance", "wave"):
        d.arc((ex - mw, my - mw * 1.1, ex + mw, my + mw * .5), 20, 160, fill=ink, width=bw)
    elif emotion == "sad" or action in ("sad", "cry"):
        d.arc((ex - mw, my - mw * .1, ex + mw, my + mw * 1.2), 200, 340, fill=ink, width=bw)
    else:
        d.line([(ex - mw * .6, my), (ex + mw * .6, my)], fill=ink, width=bw)

    # extras
    if p["extra"] == "tears":
        for i, ox in enumerate((-hr * .3, hr * .3)):
            ph = (t * 1.6 + i * .5) % 1
            ty = ey + hr * .2 + ph * hr * 1.4
            r = hr * .1
            d.ellipse((ex + ox - r, ty - r, ex + ox + r, ty + r * 1.3), fill=(70, 150, 255))
    elif p["extra"] == "steam":
        for s in (-1, 1):
            ph = (t * 1.5) % 1
            sx, sy = hc[0] + s * hr * 1.1, hc[1] - hr * (1.0 + ph * .8)
            d.arc((sx - hr * .3, sy - hr * .3, sx + hr * .3, sy + hr * .3), 180, 360, fill=(150, 150, 150), width=bw)
    elif p["extra"] == "shock":
        draw_object(d, "exclamation", hc[0] + f * hr * 1.6, hc[1] - hr * 1.8, h * .5, t)
    elif p["extra"] == "think":
        for i, r in enumerate((.12, .18, .26)):
            cx, cy = hc[0] + f * hr * (1.1 + i * .45), hc[1] - hr * (1.1 + i * .55)
            d.ellipse((cx - hr * r, cy - hr * r, cx + hr * r, cy + hr * r), outline=ink, width=bw)
    elif p["extra"] == "zzz":
        fz = font(int(hr * .9))
        for i in range(3):
            ph = (t * .8 + i / 3) % 1
            d.text((hc[0] + hr * (.6 + ph), hc[1] - hr * (1 + ph * 2)), "Z", font=fz, fill=ink)
    elif p["extra"] == "dizzy":
        for i in range(3):
            a = t * 5 + i * 2.1
            sx, sy = hc[0] + math.cos(a) * hr * 1.2, hc[1] - hr * 1.0 + math.sin(a) * hr * .35
            d.polygon(star_points(sx, sy, hr * .22, hr * .1), fill=(255, 200, 0))

    if prop and prop != "none":
        hx, hy = W(hdA)
        draw_prop(d, prop, hx, hy, h, f, ink)
    return hc, hr


def draw_prop(d, prop, x, y, h, f, ink):
    s = h * .12
    lw = max(2, int(h * .02))
    if prop == "phone":
        d.rounded_rectangle((x - s * .35, y - s * .7, x + s * .35, y + s * .5), radius=s * .12, fill=(40, 40, 50), outline=ink, width=lw)
        d.rectangle((x - s * .25, y - s * .58, x + s * .25, y + s * .32), fill=(120, 200, 255))
    elif prop == "money":
        for i in range(3):
            o = i * s * .12
            d.rectangle((x - s * .8 + o, y - s * .45 - o, x + s * .8 + o, y + s * .4 - o), fill=(110, 200, 110), outline=(30, 110, 40), width=lw)
        d.text((x - s * .2 + s * .24, y - s * .55), "฿", font=font(int(s * .7)), fill=(20, 90, 30))
    elif prop == "coffee":
        d.polygon([(x - s * .4, y - s * .6), (x + s * .4, y - s * .6), (x + s * .3, y + s * .5), (x - s * .3, y + s * .5)],
                  fill=(255, 255, 255), outline=ink)
        d.rectangle((x - s * .42, y - s * .2, x + s * .4, y + s * .1), fill=(150, 90, 50))
    elif prop == "book":
        d.rectangle((x - s * .6, y - s * .45, x + s * .6, y + s * .45), fill=(220, 60, 60), outline=ink, width=lw)
        d.line([(x, y - s * .45), (x, y + s * .45)], fill=ink, width=lw)
    elif prop == "laptop":
        d.rectangle((x - s * .9 * f, y - s * .9, x + s * .1 * f, y), fill=(60, 60, 70), outline=ink, width=lw)
        d.line([(x - s * 1.0 * f, y), (x + s * .5 * f, y)], fill=ink, width=lw * 2)
    elif prop == "heart":
        draw_object(d, "heart", x, y - s * .2, h * .35, 0)
    elif prop == "bag":
        d.rounded_rectangle((x - s * .55, y + s * .1, x + s * .55, y + s * 1.1), radius=s * .15, fill=(240, 170, 60), outline=ink, width=lw)
        d.arc((x - s * .35, y - s * .25, x + s * .35, y + s * .45), 180, 360, fill=ink, width=lw)
    elif prop == "flower":
        d.line([(x, y), (x, y - s * 1.2)], fill=(40, 140, 60), width=lw)
        for a in range(5):
            r = math.radians(a * 72)
            cx, cy = x + math.cos(r) * s * .3, y - s * 1.2 + math.sin(r) * s * .3
            d.ellipse((cx - s * .22, cy - s * .22, cx + s * .22, cy + s * .22), fill=(255, 110, 160))
        d.ellipse((x - s * .15, y - s * 1.35, x + s * .15, y - s * 1.05), fill=(255, 210, 0))
    elif prop == "sign":
        d.line([(x, y), (x, y - s * 1.6)], fill=(120, 80, 40), width=lw * 2)
        d.rectangle((x - s * 1.1, y - s * 2.6, x + s * 1.1, y - s * 1.5), fill=(255, 255, 255), outline=ink, width=lw)


def draw_object(d, kind, x, y, size, t, ink=(20, 20, 20)):
    """x, y = bottom-centre for ground objects, centre for floating ones. size ~ figure height."""
    s = size
    lw = max(3, int(s * .025))
    if kind == "house":
        d.rectangle((x - s * .4, y - s * .55, x + s * .4, y), fill=(255, 245, 225), outline=ink, width=lw)
        d.polygon([(x - s * .5, y - s * .55), (x, y - s * .95), (x + s * .5, y - s * .55)], fill=(220, 70, 60), outline=ink)
        d.rectangle((x - s * .1, y - s * .3, x + s * .1, y), fill=(140, 90, 50), outline=ink, width=lw)
    elif kind == "building":
        d.rectangle((x - s * .3, y - s * 1.4, x + s * .3, y), fill=(200, 215, 235), outline=ink, width=lw)
        for r in range(6):
            for c in (-1, 1):
                wx, wy = x + c * s * .13, y - s * 1.25 + r * s * .2
                d.rectangle((wx - s * .06, wy, wx + s * .06, wy + s * .1), fill=(255, 230, 120), outline=ink, width=max(2, lw // 2))
    elif kind == "tree":
        d.rectangle((x - s * .06, y - s * .5, x + s * .06, y), fill=(130, 85, 45), outline=ink, width=lw)
        d.ellipse((x - s * .35, y - s * 1.05, x + s * .35, y - s * .4), fill=(90, 180, 90), outline=ink, width=lw)
    elif kind == "desk":
        d.rectangle((x - s * .45, y - s * .42, x + s * .45, y - s * .36), fill=(170, 120, 70), outline=ink, width=lw)
        for c in (-1, 1):
            d.line([(x + c * s * .4, y - s * .36), (x + c * s * .4, y)], fill=ink, width=lw)
    elif kind == "chair":
        d.line([(x - s * .15, y - s * .45), (x + s * .15, y - s * .45)], fill=ink, width=lw)
        d.line([(x - s * .15, y - s * .45), (x - s * .15, y - s * .85)], fill=ink, width=lw)
        for c in (-1, 1):
            d.line([(x + c * s * .15, y - s * .45), (x + c * s * .15, y)], fill=ink, width=lw)
    elif kind == "bed":
        d.rectangle((x - s * .6, y - s * .28, x + s * .6, y - s * .12), fill=(150, 190, 240), outline=ink, width=lw)
        d.rectangle((x - s * .6, y - s * .45, x - s * .52, y), fill=ink)
        d.rectangle((x + s * .52, y - s * .3, x + s * .6, y), fill=ink)
        d.ellipse((x - s * .5, y - s * .38, x - s * .25, y - s * .26), fill=(255, 255, 255), outline=ink, width=lw)
    elif kind == "car":
        d.rounded_rectangle((x - s * .55, y - s * .35, x + s * .55, y - s * .1), radius=s * .06, fill=(230, 60, 60), outline=ink, width=lw)
        d.polygon([(x - s * .3, y - s * .35), (x - s * .18, y - s * .55), (x + s * .22, y - s * .55), (x + s * .35, y - s * .35)],
                  fill=(180, 220, 255), outline=ink)
        for c in (-1, 1):
            d.ellipse((x + c * s * .32 - s * .11, y - s * .21, x + c * s * .32 + s * .11, y + s * .01), fill=(40, 40, 40))
    elif kind == "sun":
        r = s * .22
        for i in range(10):
            a = math.radians(i * 36 + t * 20)
            d.line([(x + math.cos(a) * r * 1.3, y + math.sin(a) * r * 1.3), (x + math.cos(a) * r * 1.7, y + math.sin(a) * r * 1.7)],
                   fill=(255, 170, 0), width=lw)
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 210, 40), outline=(240, 150, 0), width=lw)
    elif kind == "moon":
        r = s * .2
        d.ellipse((x - r, y - r, x + r, y + r), fill=(250, 235, 160))
        d.ellipse((x - r * .4, y - r * 1.1, x + r * 1.5, y + r * .7), fill=(30, 35, 64))
    elif kind == "cloud":
        for ox, oy, r in ((-.2, 0, .16), (0, -.08, .2), (.22, 0, .15)):
            d.ellipse((x + ox * s - r * s, y + oy * s - r * s, x + ox * s + r * s, y + oy * s + r * s), fill=(255, 255, 255), outline=(170, 180, 200), width=lw)
    elif kind == "money":
        for i in range(4):
            o = i * s * .06
            d.rectangle((x - s * .3, y - s * .12 - o, x + s * .3, y - o), fill=(110, 200, 110), outline=(30, 110, 40), width=lw)
        d.text((x - s * .05, y - s * .32), "฿", font=font(int(s * .16)), fill=(20, 90, 30))
    elif kind == "coin":
        r = s * .14
        bob = math.sin(t * 4) * s * .03
        d.ellipse((x - r, y - r + bob, x + r, y + r + bob), fill=(255, 205, 40), outline=(200, 140, 0), width=lw)
        fz = font(int(r * 1.3))
        d.text((x - fz.getlength("฿") / 2, y - r * .85 + bob), "฿", font=fz, fill=(160, 100, 0))
    elif kind == "clock":
        r = s * .2
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255), outline=ink, width=lw)
        a = t * 3
        d.line([(x, y), (x + math.sin(a) * r * .8, y - math.cos(a) * r * .8)], fill=ink, width=lw)
        d.line([(x, y), (x + r * .45, y)], fill=ink, width=lw)
    elif kind in ("chart_up", "chart_down"):
        w, hh = s * .7, s * .5
        d.line([(x - w / 2, y - hh), (x - w / 2, y), (x + w / 2, y)], fill=ink, width=lw)
        up = kind == "chart_up"
        k = min(1, t / 1.2)
        pts = [(-.45, .75), (-.2, .55), (0, .65), (.2, .35), (.42, .1)] if up else [(-.45, .1), (-.2, .3), (0, .25), (.2, .55), (.42, .85)]
        pts = [(x + px * w, y - hh + py * hh) for px, py in pts]
        n = max(2, int(1 + k * (len(pts) - 1)))
        d.line(pts[:n], fill=(30, 170, 70) if up else (220, 40, 40), width=lw * 2, joint="curve")
    elif kind == "lightbulb":
        r = s * .16
        glow = .5 + .5 * math.sin(t * 6)
        d.ellipse((x - r * 1.6, y - r * 1.6, x + r * 1.6, y + r * 1.6), fill=(255, 245, int(150 + 80 * glow)))
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 225, 60), outline=ink, width=lw)
        d.rectangle((x - r * .45, y + r * .8, x + r * .45, y + r * 1.3), fill=(150, 150, 150), outline=ink, width=lw)
    elif kind in ("question", "exclamation"):
        ch = "?" if kind == "question" else "!"
        fz = font(int(s * .45))
        bob = math.sin(t * 5) * s * .03
        d.text((x - fz.getlength(ch) / 2, y - s * .3 + bob), ch, font=fz, fill=(230, 50, 50) if ch == "!" else ink,
               stroke_width=max(2, lw // 2), stroke_fill=(255, 255, 255))
    elif kind == "heart":
        r = s * .12
        beat = 1 + .08 * math.sin(t * 8)
        r *= beat
        d.ellipse((x - r * 2, y - r * 1.4, x, y + r * .6), fill=(240, 50, 90))
        d.ellipse((x, y - r * 1.4, x + r * 2, y + r * .6), fill=(240, 50, 90))
        d.polygon([(x - r * 1.95, y - r * .2), (x + r * 1.95, y - r * .2), (x, y + r * 2.1)], fill=(240, 50, 90))
    elif kind == "trophy":
        d.polygon([(x - s * .22, y - s * .6), (x + s * .22, y - s * .6), (x + s * .12, y - s * .3), (x - s * .12, y - s * .3)],
                  fill=(255, 200, 40), outline=ink)
        d.rectangle((x - s * .04, y - s * .3, x + s * .04, y - s * .12), fill=(255, 200, 40), outline=ink, width=lw)
        d.rectangle((x - s * .16, y - s * .12, x + s * .16, y), fill=(140, 90, 40), outline=ink, width=lw)
    elif kind == "door":
        d.rectangle((x - s * .22, y - s * .85, x + s * .22, y), fill=(160, 100, 60), outline=ink, width=lw)
        d.ellipse((x + s * .1, y - s * .45, x + s * .15, y - s * .4), fill=(255, 210, 0))
    elif kind == "star":
        r = s * .15 * (1 + .1 * math.sin(t * 6))
        d.polygon(star_points(x, y, r, r * .45), fill=(255, 205, 30), outline=(220, 150, 0))
    elif kind == "arrow":
        w = s * .5
        k = ease(t / .5)
        d.line([(x - w / 2, y), (x - w / 2 + w * k, y)], fill=(230, 50, 50), width=lw * 2)
        tip = x - w / 2 + w * k
        d.polygon([(tip, y - s * .08), (tip + s * .14, y), (tip, y + s * .08)], fill=(230, 50, 50))


FLOATING = {"sun", "moon", "cloud", "coin", "clock", "lightbulb", "question", "exclamation", "heart", "star", "arrow",
            "chart_up", "chart_down"}


# ---------------------------------------------------------------- scenes
class StickRenderer(Renderer):
    def __init__(self, width=1080, height=1920, fps=24):
        super().__init__(width, height, fps)
        self.ground = int(height * .66)

    def _bg(self, kind: str, split: tuple[str, str] | None, objects: list[dict]) -> tuple[Image.Image, tuple]:
        W, H, S = self.W * SS, self.H * SS, SS
        if kind == "night":
            im = Image.new("RGB", (W, H), (30, 35, 64))
        elif kind == "paper":
            im = Image.new("RGB", (W, H), (250, 246, 234))
        else:
            im = Image.new("RGB", (W, H), (255, 255, 255))
        d = ImageDraw.Draw(im)
        if kind == "paper":
            for y in range(int(H * .05), H, int(56 * self.k * S)):
                d.line([(0, y), (W, y)], fill=(215, 225, 240), width=S)
        elif kind == "sky":
            for y in range(int(self.ground * S)):
                t = y / (self.ground * S)
                d.line([(0, y), (W, y)], fill=(int(170 + 85 * t), int(215 + 40 * t), 255))
        elif kind == "night":
            import random
            rnd = random.Random(7)
            for _ in range(60):
                sx, sy = rnd.random() * W, rnd.random() * self.ground * S * .9
                r = rnd.random() * 3 * S + S
                d.ellipse((sx - r, sy - r, sx + r, sy + r), fill=(255, 255, 220))
        ink = (235, 235, 245) if kind == "night" else (20, 20, 20)
        g = self.ground * S
        d.line([(0, g), (W, g)], fill=ink, width=int(5 * self.k * S))
        if split:
            d.line([(W / 2, H * .17), (W / 2, g)], fill=(190, 190, 190), width=int(4 * self.k * S))
        for o in objects:
            kind_o = o.get("type")
            if kind_o not in OBJECTS:
                continue
            size = {"small": .55, "medium": 1.0, "large": 1.6}.get(o.get("size"), 1.0) * H_FIG * self.k * S
            x = float(o.get("x", .5)) * W
            try:
                oy = float(o.get("y") or 0)
            except (TypeError, ValueError):
                oy = 0.0
            if oy > .02:
                y = oy * H                      # explicit height (floating)
            elif kind_o in FLOATING:
                y = .3 * H
            else:
                y = g                           # sits on the ground
            half = size * (.6 if kind_o in ("bed", "car", "desk") else .45)
            if kind_o in ("bed", "car", "desk", "chair") and W > 2 * half:
                x = min(max(x, half), W - half)   # keep it inside the frame
            o["_px"] = (x, y, size)
        return im, ink

    def prepare_stick(self, scene: dict, narration_len: float, voice_lead: float = 0.15) -> dict:
        W = self.W
        split = (scene.get("split_left", ""), scene.get("split_right", "")) \
            if clean(scene.get("split_left", "")) or clean(scene.get("split_right", "")) else None
        objects = [dict(o) for o in scene.get("objects", [])]
        bg, ink = self._bg(scene.get("background", "white"), split, objects)
        night = scene.get("background") == "night"
        sc = {"kind": "stick", "bg": bg, "ink": ink, "objects": objects, "actors": scene.get("actors", []),
              "night": night}
        sc["caption"] = big_text(scene["caption"], int(W * .9), self.px(96), (20, 20, 20) if not night else (255, 255, 255),
                                 (255, 255, 255) if not night else (20, 20, 20), 0.07, max_lines=2) \
            if clean(scene.get("caption", "")) else None
        sc["labels"] = None
        if split:
            sc["labels"] = [big_text(l, int(W * .45), self.px(64), (230, 50, 50) if i == 0 else (30, 100, 220),
                                     (255, 255, 255), 0.08) if clean(l) else None for i, l in enumerate(split)]
        # bubbles (pre-rendered at 1x)
        sc["bubbles"] = []
        for a in sc["actors"]:
            sc["bubbles"].append(self._bubble(a.get("say", "")) if clean(a.get("say", "")) else None)
        sc["names"] = [big_text(a["name"], int(W * .4), self.px(46), (20, 20, 20) if not night else WHITE_,
                                (255, 255, 255) if not night else (20, 20, 20), 0.1) if clean(a.get("name", "")) else None
                       for a in sc["actors"]]
        chunks = chunk_narration(scene.get("narration", ""), 22)
        total = sum(vlen(c) for c in chunks) or 1
        t, subs = voice_lead, []
        span = max(narration_len, .5)
        for c in chunks:
            dd = span * vlen(c) / total
            subs.append((subtitle_img(c, scene.get("keywords", []), int(W * .9), self.px(64)), t, t + dd))
            t += dd
        sc["subs"] = subs
        return sc

    def _bubble(self, text: str) -> Image.Image:
        f, lines = fit_text(text, int(self.W * .42), 3, self.px(44), min_size=self.px(28))
        asc, desc = f.getmetrics()
        lh = asc + desc
        pad = self.px(22)
        w = int(max(f.getlength(l) for l in lines)) + 2 * pad
        h = lh * len(lines) + 2 * pad
        tail = self.px(34)
        im = Image.new("RGBA", (w + 8, h + tail + 8), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        lw = max(3, self.px(5))
        d.polygon([(w * .35, h), (w * .3, h + tail), (w * .55, h)], fill=(255, 255, 255), outline=(20, 20, 20))
        d.rounded_rectangle((2, 2, w, h), radius=self.px(26), fill=(255, 255, 255), outline=(20, 20, 20), width=lw)
        d.line([(w * .35 + 2, h - lw / 2), (w * .55 - 2, h - lw / 2)], fill=(255, 255, 255), width=lw)
        for i, l in enumerate(lines):
            d.text(((w - f.getlength(l)) / 2, pad + i * lh), l, font=f, fill=(20, 20, 20))
        return im

    def frame(self, sc: dict, t: float, dur: float) -> Image.Image:
        if sc.get("kind") != "stick":
            return super().frame(sc, t, dur)
        W, H, S = self.W, self.H, SS
        im = sc["bg"].copy()
        d = ImageDraw.Draw(im)
        for o in sc["objects"]:
            if "_px" in o:
                x, y, size = o["_px"]
                pop = back_ease((t - .1) / .35)
                if pop > .02:
                    draw_object(d, o["type"], x, y, size * pop if o["type"] in FLOATING else size, t, ink=sc["ink"])
        heads = []
        h = H_FIG * self.k * S
        for a in sc["actors"]:
            x0 = float(a.get("x", .5))
            x1 = float(a.get("to_x", x0) if a.get("to_x") not in (None, "") else x0)
            act = a.get("action", "stand")
            k = min(1.0, t / max(dur * .85, .1)) if x1 != x0 else 1
            if x1 != x0 and act not in ("walk", "run"):
                act = "walk" if k < 1 else act
            x = (x0 + (x1 - x0) * k) * W * S
            facing = a.get("facing") or ("right" if x1 >= x0 else "left")
            gy = self.ground * S
            if act == "sleep":           # lie on a bed if one is nearby
                for o in sc["objects"]:
                    if o["type"] == "bed" and "_px" in o and abs(o["_px"][0] - x) < W * S * .3:
                        bx, by, bs = o["_px"]          # already in supersampled px
                        x, gy = bx, by - bs * .28
                        break
            ink = INKS.get(a.get("color", "black"), INKS["black"])
            if sc["night"] and a.get("color", "black") == "black":
                ink = (240, 240, 245)
            hc, hr = draw_figure(d, x, gy, h * float(a.get("scale", 1) or 1), act, a.get("emotion", "neutral"),
                                 facing, ink, t + hash(a.get("name", "")) % 7 * .37, a.get("prop", "none"),
                                 bg_fill=(30, 35, 64) if sc["night"] else (255, 255, 255))
            heads.append((hc[0] / S, hc[1] / S, hr / S))
        frame = im.reduce(S).convert("RGBA")

        if sc["labels"]:
            for i, lab in enumerate(sc["labels"]):
                if lab is not None:
                    cx = W * (.25 if i == 0 else .75)
                    frame.alpha_composite(lab, (int(cx - lab.width / 2), int(H * .19)))
        for (hx, hy, hr), name, bub in zip(heads, sc["names"], sc["bubbles"]):
            if name is not None:
                frame.alpha_composite(name, (int(hx - name.width / 2), int(hy - hr * 1.3 - name.height)))
            if bub is not None and t > .35:
                s = back_ease((t - .35) / .3)
                b = scaled(bub, s)
                bx = int(min(max(hx - b.width * .35, self.px(10)), W - b.width - self.px(10)))
                by = int(hy - hr * 1.5 - b.height - (name.height if name is not None else 0))
                frame.alpha_composite(b, (bx, max(by, int(H * .3))))
        if sc["caption"] is not None:
            s = back_ease(t / .35)
            c = scaled(sc["caption"], s)
            frame.alpha_composite(c, ((W - c.width) // 2, int(H * .1) + (sc["caption"].height - c.height) // 2))
        for sub, ts, te in sc["subs"]:
            if ts <= t < te + .2:
                frame.alpha_composite(sub, ((W - sub.width) // 2, int(H * .8) - sub.height // 2))
                break
        return frame.convert("RGB")


WHITE_ = (255, 255, 255)


# ---------------------------------------------------------------- Claude
SCENE_SCHEMA = {
    "type": "object",
    "properties": {
        "narration": {"type": "string"},
        "caption": {"type": "string"},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "background": {"type": "string", "enum": BACKGROUNDS},
        "split_left": {"type": "string"},
        "split_right": {"type": "string"},
        "actors": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "x": {"type": "number"}, "to_x": {"type": "number"},
                "action": {"type": "string", "enum": ACTIONS},
                "emotion": {"type": "string", "enum": EMOTIONS},
                "facing": {"type": "string", "enum": ["left", "right"]},
                "prop": {"type": "string", "enum": PROPS},
                "color": {"type": "string", "enum": list(INKS)},
                "say": {"type": "string"},
            },
            "required": ["name", "x", "to_x", "action", "emotion", "facing", "prop", "color", "say"],
            "additionalProperties": False}},
        "objects": {"type": "array", "items": {
            "type": "object",
            "properties": {"type": {"type": "string", "enum": OBJECTS}, "x": {"type": "number"},
                           "y": {"type": "number"}, "size": {"type": "string", "enum": ["small", "medium", "large"]}},
            "required": ["type", "x", "y", "size"], "additionalProperties": False}},
    },
    "required": ["narration", "caption", "keywords", "background", "split_left", "split_right", "actors", "objects"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "scenes": {"type": "array", "items": SCENE_SCHEMA},
        "post_caption": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "scenes", "post_caption", "hashtags"],
    "additionalProperties": False,
}

SYSTEM = f"""คุณคือครีเอเตอร์คลิปสติกแมน (stick man) ไวรัลบน TikTok/YouTube Shorts ภาษาไทย
คลิปแนวนี้: ตัวการ์ตูนเส้นสีดำบนพื้นขาว + เสียงผู้บรรยายเล่าเรื่องเร็วๆ กระชับ + ข้อความตัวใหญ่บนจอ
ทำให้คนดูจนจบ: ประโยคแรกต้องสะดุดหู (คำถาม ตัวเลขช็อก หรือสถานการณ์ที่ทุกคนเคยเจอ) ทุกฉากมีอะไรใหม่ ตอนจบหักมุมหรือมีข้อคิดที่โดนใจ

ฉากหนึ่ง = ประโยคบรรยาย 1-2 ประโยค (ยาวประมาณ 3-6 วินาที) จัดภาพด้วยข้อมูลต่อไปนี้:
- narration: คำบรรยาย ภาษาพูด เว้นวรรคระหว่างวลี ไม่มีอีโมจิ เขียนตัวเลขเป็นคำอ่าน
- caption: ข้อความใหญ่บนจอ สั้นมาก (ไม่เกิน 18 ตัวอักษร) เช่น "เงินเดือน 15,000" หรือเว้นว่าง
- keywords: คำใน narration ที่ไฮไลต์สีเหลือง 0-2 คำ
- background: {', '.join(BACKGROUNDS)} (night = กลางคืน)
- split_left / split_right: ใช้เมื่อเปรียบเทียบ 2 ฝั่ง เช่น "คนจน" / "คนรวย" (ไม่ใช้ให้เว้นว่าง) ตัวละครฝั่งซ้าย x 0.15-0.4 ฝั่งขวา 0.6-0.85
- actors: 0-3 ตัว; x/to_x = ตำแหน่งแนวนอน 0-1 (to_x ต่างจาก x = เดินไป); action: {', '.join(ACTIONS)};
  emotion: {', '.join(EMOTIONS)}; prop (ของในมือ ใช้กับ action hold/talk/stand): {', '.join(PROPS)};
  color: สีเส้นตัวละคร ({', '.join(INKS)}) ใช้แยกตัวละคร (ตัวหลักใช้ black); say: คำพูดในบอลลูนสั้นๆ หรือเว้นว่าง;
  name: ป้ายชื่อเหนือหัว (สั้น) หรือเว้นว่าง
- objects: 0-4 ชิ้น type: {', '.join(OBJECTS)}; x 0-1; y: 0 สำหรับของที่วางบนพื้น (ระบบวางบนพื้นให้) หรือ 0.15-0.5 สำหรับของลอย (ดวงอาทิตย์ เมฆ เหรียญ หลอดไฟ ?/!) ; size small/medium/large
- ห้ามวางของทับตัวละคร ให้เว้นระยะ x อย่างน้อย 0.2
- ภาษาไม่หยาบ ไม่สร้างความเกลียดชัง ข้อมูลจริงเท่านั้นถ้าเป็นความรู้"""


def generate_script(topic: str, fmt: str = "story", seconds: int = 45, notes: str = "", api_key=None,
                    use_ai=True, log=print) -> dict:
    n = max(5, min(20, round(seconds / 4.5)))
    if use_ai:
        try:
            import anthropic
            log("🤖 Claude กำลังเขียนสคริปต์สติกแมน...")
            client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
            text = (f"หัวข้อ/เรื่อง: {topic}\nรูปแบบ: {FORMATS.get(fmt, fmt)}\n"
                    f"ความยาวประมาณ {seconds} วินาที ประมาณ {n} ฉาก\n" + (f"ข้อกำหนดเพิ่ม: {notes}\n" if notes else "")
                    + "post_caption: แคปชันโพสต์สั้นๆ ชวนคอมเมนต์; hashtags 4-6 อัน")
            response = client.beta.messages.create(
                model=MODEL, max_tokens=16000, system=SYSTEM,
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
                messages=[{"role": "user", "content": text}],
            )
            if response.stop_reason == "refusal":
                raise RuntimeError("Claude ปฏิเสธหัวข้อนี้")
            return json.loads("".join(b.text for b in response.content if b.type == "text"))
        except Exception as e:
            log(f"⚠️ ใช้ AI ไม่ได้ ({type(e).__name__}: {e}) → ใช้สคริปต์แม่แบบ (แบ่งประโยคจากหัวข้อ)")
    return template_script(topic)


def _actor(**k) -> dict:
    a = {"name": "", "x": .5, "action": "stand", "emotion": "neutral", "facing": "right",
         "prop": "none", "color": "black", "say": ""}
    a.update(k)
    a.setdefault("to_x", a["x"])
    return a


def template_script(topic: str) -> dict:
    """No-AI fallback. Several sentences → one scene each; one line → a story outline to edit."""
    topic = (topic or "").strip() or "เรื่องของคุณ"
    sentences = [s.strip() for s in re.split(r"[\n.!?]+", topic) if s.strip()]
    E = lambda **k: {"caption": "", "keywords": [], "background": "white", "split_left": "", "split_right": "",
                     "objects": [], **k}
    if len(sentences) >= 3:
        acts = ["talk", "think", "shocked", "walk", "celebrate", "sad", "point"]
        scenes = []
        for i, s in enumerate(sentences[:20]):
            a = acts[i % len(acts)]
            scenes.append(E(narration=s, actors=[_actor(action=a, x=.25 if a == "walk" else .5,
                                                        to_x=.7 if a == "walk" else .5,
                                                        emotion="happy" if a == "celebrate" else "neutral")],
                            objects=[{"type": "question", "x": .78, "y": .3, "size": "medium"}] if a == "think" else []))
    else:
        t = sentences[0][:60]
        scenes = [
            E(narration=f"รู้ไหม {t}", caption=t, keywords=[t] if vlen(t) <= 20 else [],
              actors=[_actor(action="think")], objects=[{"type": "question", "x": .78, "y": .3, "size": "medium"}]),
            E(narration="ส่วนใหญ่ คนเราคิดแบบนี้", actors=[_actor(action="talk", x=.35, say="ก็แค่นี้เอง"),
                                                       _actor(action="shrug", x=.7, facing="left", color="blue")]),
            E(narration="แต่ความจริง ไม่ได้เป็นอย่างนั้นเลย", caption="แต่...", background="night",
              actors=[_actor(action="shocked", emotion="surprised")]),
            E(narration="ลองเทียบกันดู ฝั่งซ้ายทำแบบเดิม ฝั่งขวาเปลี่ยนวิธีคิด", split_left="แบบเดิม", split_right="แบบใหม่",
              actors=[_actor(action="sad", emotion="sad", x=.25), _actor(action="celebrate", emotion="happy", x=.75, color="green")],
              objects=[]),
            E(narration="ผ่านไปหนึ่งปี ผลลัพธ์ต่างกันมาก", caption="1 ปีผ่านไป",
              objects=[{"type": "chart_up", "x": .3, "y": .45, "size": "medium"}],
              actors=[_actor(action="point", x=.7, facing="left")]),
            E(narration="ถ้าเป็นคุณ จะเลือกแบบไหน คอมเมนต์บอกกันหน่อย", caption="คุณเลือกแบบไหน?",
              actors=[_actor(action="wave", emotion="happy")]),
        ]
    return {"title": topic[:40], "scenes": scenes, "post_caption": f"{topic[:80]} คุณคิดยังไง?",
            "hashtags": ["#สติกแมน", "#เล่าเรื่อง", "#ข้อคิด", "#tiktokไทย"]}


# ---------------------------------------------------------------- render
def preview(scene: dict, size=(540, 960), t: float = 1.2) -> Image.Image:
    r = StickRenderer(*size, fps=24)
    sc = r.prepare_stick(scene, 3.0)
    return r.frame(sc, t, 4.0)


def render(script: dict, out_dir: Path, *, voice="th-TH-NiwatNeural", rate="+8%", size=(1080, 1920), fps=24,
           bgm=None, bgm_volume=0.12, log=print, on_progress=lambda f: None) -> Path:
    scenes = script.get("scenes", [])
    if not scenes:
        raise ValueError("สคริปต์ไม่มีฉาก")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="stick_"))
    try:
        log("🎙️ กำลังสร้างเสียงบรรยาย...")
        wavs = tts.synthesize([s.get("narration", "") or " " for s in scenes], work, voice, rate, log=log)
        import wave
        lead, gap = .15, .2          # picture lands a beat before the voice; short pause after it
        voice_lens, durations, frames = [], [], bytearray()
        for w in wavs:
            with wave.open(str(w), "rb") as r:
                data = r.readframes(r.getnframes())
            v = len(data) / 2 / tts.SAMPLE_RATE
            dur = max(lead + v + gap, 1.6)
            voice_lens.append(v)
            durations.append(dur)
            seg = b"\x00\x00" * int(tts.SAMPLE_RATE * lead) + data
            need = int(tts.SAMPLE_RATE * dur) * 2
            frames += seg[:need] + b"\x00" * max(0, need - len(seg))
        voice_wav = work / "voice.wav"
        with wave.open(str(voice_wav), "wb") as o:
            o.setnchannels(1); o.setsampwidth(2); o.setframerate(tts.SAMPLE_RATE)
            o.writeframes(bytes(frames))
        log(f"⏱️ ความยาว {sum(durations):.1f} วินาที")

        log("🎨 กำลังวาดสติกแมน...")
        r = StickRenderer(*size, fps=fps)
        prepared = [r.prepare_stick(s, v, lead) for s, v in zip(scenes, voice_lens)]
        stem = f"stickman_{re.sub(r'[^0-9A-Za-zก-๙]+', '_', script.get('title', ''))[:30]}_{time.strftime('%H%M%S')}"
        out = out_dir / f"{stem}.mp4"
        log("🎬 กำลังเรนเดอร์...")
        r.render(prepared, durations, voice_wav, out, bgm=bgm, bgm_volume=bgm_volume, on_progress=on_progress)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    caption = f"{script.get('post_caption', '')}\n\n{' '.join(script.get('hashtags', []))}".strip()
    out.with_name(out.stem + "_caption.txt").write_text(caption, encoding="utf-8")
    out.with_name(out.stem + "_script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"✅ เสร็จแล้ว: {out.name}")
    return out
