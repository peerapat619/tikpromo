"""AI short-drama series: series bible -> episodes (with continuity) -> rendered vertical episodes.

A series is one JSON file in series/. It holds the "bible" (premise, visual style, characters with a fixed
English appearance description, season arc, episode outlines) and every episode written so far.
Each new episode is written from the bible + the summaries of the previous episodes, so the story stays
consistent and every episode ends on a cliffhanger.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import tempfile
import time
import uuid
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from . import tts
from .render import (BLACK, INK, VIDEO_EXT, WHITE, Renderer, back_ease, big_text, chunk_narration, clean, ease,
                     faded, fit_text, font, make_source, pill, scaled, subtitle_img, vlen)
from .script_ai import MODEL, _image_block

ROOT = Path(__file__).resolve().parent.parent
SERIES_DIR = ROOT / "series"

GENRES = {
    "drama": "ดราม่าเข้มข้น ครอบครัว/ความสัมพันธ์",
    "romance": "โรแมนติก หวานปนเจ็บ",
    "revenge": "แก้แค้น ทวงคืน ตบหน้าคนที่เคยดูถูก",
    "thriller": "ระทึกขวัญ ปริศนา หักมุม",
    "horror": "สยองขวัญ ผี ความเชื่อไทย",
    "comedy": "ตลก เสียดสี ชีวิตประจำวัน",
    "fantasy": "แฟนตาซี ย้อนเวลา พลังพิเศษ",
}
# emotion -> (rate, pitch, volume) for the voice
EMOTIONS = {
    "ปกติ": ("+0%", "+0Hz", "+0%"),
    "ตื่นเต้น": ("+12%", "+10Hz", "+0%"),
    "โกรธ": ("+8%", "+4Hz", "+15%"),
    "เศร้า": ("-12%", "-6Hz", "-5%"),
    "กระซิบ": ("-6%", "-2Hz", "-35%"),
    "กลัว": ("+15%", "+14Hz", "-5%"),
    "เย็นชา": ("-8%", "-8Hz", "+0%"),
    "เยาะเย้ย": ("-4%", "+6Hz", "+5%"),
}
NARRATOR = "บรรยาย"
FEMALE = ["th-TH-PremwadeeNeural", "th-TH-AcharaNeural"]
MALE = ["th-TH-NiwatNeural"]
COLORS = [(255, 214, 64), (120, 220, 255), (255, 150, 180), (150, 240, 150), (210, 170, 255), (255, 180, 110)]
END_CARD_SECONDS = 3.5


# ---------------------------------------------------------------- storage
def _path(sid: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{12}", sid or ""):
        raise ValueError("รหัสซีรีส์ไม่ถูกต้อง")
    return SERIES_DIR / f"{sid}.json"


def list_series() -> list[dict]:
    SERIES_DIR.mkdir(exist_ok=True)
    out = []
    for p in sorted(SERIES_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            s = json.loads(p.read_text(encoding="utf-8"))
            out.append({"id": s["id"], "title": s.get("title", ""), "genre": s.get("genre", ""),
                        "episodes": len(s.get("episodes", [])),
                        "written": sum(1 for e in s.get("episodes", []) if e.get("scenes"))})
        except Exception:
            pass
    return out


def load_series(sid: str) -> dict:
    return json.loads(_path(sid).read_text(encoding="utf-8"))


def save_series(s: dict) -> dict:
    SERIES_DIR.mkdir(exist_ok=True)
    s.setdefault("id", uuid.uuid4().hex[:12])
    s["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    assign_voices(s)
    _path(s["id"]).write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    return s


def delete_series(sid: str) -> None:
    _path(sid).unlink(missing_ok=True)


def assign_voices(s: dict) -> None:
    """Give every character a voice + pitch + subtitle colour; same-voice characters get different pitches."""
    used: dict[str, int] = {}
    for i, c in enumerate(s.get("characters", [])):
        c.setdefault("color", i % len(COLORS))
        if not c.get("voice"):
            pool = MALE if c.get("gender") == "male" else FEMALE
            c["voice"] = pool[sum(1 for x in s["characters"][:i] if x.get("gender") == c.get("gender")) % len(pool)]
        n = used.get(c["voice"], 0)
        used[c["voice"]] = n + 1
        c.setdefault("pitch", ["+0Hz", "-10Hz", "+10Hz", "-18Hz"][n % 4])
    s.setdefault("narrator_voice", "th-TH-NiwatNeural")


# ---------------------------------------------------------------- Claude
SYSTEM = """คุณคือนักเขียนบทซีรีส์สั้นแนวตั้ง (micro-drama) สำหรับ TikTok ภาษาไทย แบบที่คนดูต้องกดดูตอนต่อไป
หลักการเขียน:
- ทุกตอนเปิดด้วยฉากที่ดึงคนดูใน 3 วินาทีแรก (ความขัดแย้ง ความลับ เหตุการณ์ช็อก) และจบด้วย cliffhanger ที่ทำให้อยากดูตอนต่อไป
- ตัวละครมีเป้าหมาย ความลับ และความขัดแย้งชัดเจน เรื่องเดินเร็ว ทุกฉากต้องมีอะไรเปลี่ยน
- บทพูดสั้น เป็นธรรมชาติแบบคนไทยพูดจริง ประโยคละไม่เกิน 2 วินาทีโดยประมาณ ไม่มีอีโมจิ
- ภาษาสุภาพพอดูได้ทุกวัย ไม่มีเนื้อหาทางเพศโจ่งแจ้ง ความรุนแรงไม่โจ่งแจ้ง
- ฉากละไม่เกิน 8 วินาที เพราะ AI สร้างคลิปได้ทีละ 8 วินาที"""


def _client(api_key):
    import anthropic
    return anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()


def _ask(api_key, user_content, schema: dict, effort="medium") -> dict:
    response = _client(api_key).beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": user_content}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("Claude ปฏิเสธคำขอนี้ ลองปรับเรื่องย่อแล้วลองใหม่")
    return json.loads("".join(b.text for b in response.content if b.type == "text"))


BIBLE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "logline": {"type": "string"},
        "tone": {"type": "string"},
        "setting": {"type": "string"},
        "visual_style": {"type": "string"},
        "season_arc": {"type": "string"},
        "characters": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "name": {"type": "string"}, "role": {"type": "string"}, "personality": {"type": "string"},
                "look": {"type": "string"}, "gender": {"type": "string", "enum": ["female", "male"]},
            },
            "required": ["name", "role", "personality", "look", "gender"], "additionalProperties": False}},
        "episodes": {"type": "array", "items": {
            "type": "object",
            "properties": {"number": {"type": "integer"}, "title": {"type": "string"}, "outline": {"type": "string"}},
            "required": ["number", "title", "outline"], "additionalProperties": False}},
    },
    "required": ["title", "logline", "tone", "setting", "visual_style", "season_arc", "characters", "episodes"],
    "additionalProperties": False,
}


def generate_bible(premise: str, genre: str, n_episodes: int, ep_seconds: int, cast_notes: str = "",
                   api_key: str | None = None, use_ai: bool = True, log=print) -> dict:
    base = {"premise": premise, "genre": genre, "n_episodes": n_episodes, "ep_seconds": ep_seconds,
            "cast_notes": cast_notes}
    if use_ai:
        try:
            log("🤖 Claude กำลังวางโครงซีรีส์...")
            text = (
                f"ไอเดียเรื่อง: {premise}\n"
                f"แนว: {GENRES.get(genre, genre)}\n"
                f"ตัวละครที่อยากได้ (ถ้ามี): {cast_notes or '-'}\n"
                f"จำนวนตอน: {n_episodes} ตอน, ตอนละประมาณ {ep_seconds} วินาที\n\n"
                "สร้างไบเบิลซีรีส์:\n"
                "- title: ชื่อเรื่องภาษาไทย สั้น จำง่าย ดึงดูด\n"
                "- logline: เรื่องย่อ 1-2 ประโยค; tone: อารมณ์ของเรื่อง; setting: ยุค สถานที่หลัก\n"
                "- visual_style: ภาษาอังกฤษ สไตล์ภาพที่จะใช้กับทุกคลิป เช่น 'cinematic Thai drama, warm film look, "
                "shallow depth of field, soft contrast' (ยาว 1 ประโยค)\n"
                "- season_arc: เส้นเรื่องทั้งซีซัน จุดพลิก และตอนจบ\n"
                "- characters: 2-5 ตัว ชื่อไทย; look = ภาษาอังกฤษ บรรยายหน้าตาให้ละเอียดและตายตัว (อายุ เพศ เชื้อชาติไทย "
                "ทรงผม สีผม รูปหน้า ชุดประจำตัวพร้อมสี) เพื่อใช้ซ้ำทุกคลิปให้ AI สร้างหน้าเหมือนเดิม\n"
                f"- episodes: ครบ {n_episodes} ตอน แต่ละตอนมี outline 2-3 ประโยค และจบด้วยจุดค้าง"
            )
            bible = _ask(api_key, [{"type": "text", "text": text}], BIBLE_SCHEMA, effort="medium")
            bible["episodes"] = [{"number": i + 1, "title": e.get("title", ""), "outline": e.get("outline", "")}
                                 for i, e in enumerate(bible["episodes"][:n_episodes])]
            return {**base, **bible}
        except Exception as e:
            log(f"⚠️ ใช้ AI ไม่ได้ ({type(e).__name__}: {e}) → สร้างโครงเปล่าให้กรอกเอง")
    return {**base, "title": premise[:30] or "ซีรีส์ใหม่", "logline": premise, "tone": "", "setting": "",
            "visual_style": "cinematic Thai drama, natural light, shallow depth of field",
            "season_arc": "",
            "characters": [
                {"name": "มายด์", "role": "นางเอก", "personality": "", "gender": "female",
                 "look": "Thai woman, 25 years old, long straight black hair, wearing a white blouse"},
                {"name": "ภูมิ", "role": "พระเอก", "personality": "", "gender": "male",
                 "look": "Thai man, 28 years old, short black hair, wearing a navy shirt"}],
            "episodes": [{"number": i + 1, "title": f"ตอนที่ {i + 1}", "outline": ""} for i in range(n_episodes)]}


def episode_schema(names: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "scenes": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "location": {"type": "string"},
                    "caption": {"type": "string"},
                    "shot": {"type": "string"},
                    "video_prompt": {"type": "string"},
                    "lines": {"type": "array", "items": {
                        "type": "object",
                        "properties": {
                            "speaker": {"type": "string", "enum": names + [NARRATOR]},
                            "text": {"type": "string"},
                            "emotion": {"type": "string", "enum": list(EMOTIONS)},
                        },
                        "required": ["speaker", "text", "emotion"], "additionalProperties": False}},
                },
                "required": ["location", "caption", "shot", "video_prompt", "lines"], "additionalProperties": False}},
            "cliffhanger": {"type": "string"},
            "next_teaser": {"type": "string"},
            "summary": {"type": "string"},
            "post_caption": {"type": "string"},
            "hashtags": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["title", "scenes", "cliffhanger", "next_teaser", "summary", "post_caption", "hashtags"],
        "additionalProperties": False,
    }


def _story_so_far(s: dict, number: int) -> str:
    parts = []
    for e in s.get("episodes", []):
        if e["number"] >= number:
            break
        if e.get("summary"):
            parts.append(f"EP{e['number']} {e.get('title', '')}: {e['summary']}"
                         + (f" (จบด้วย: {e['cliffhanger']})" if e.get("cliffhanger") else ""))
        elif e.get("outline"):
            parts.append(f"EP{e['number']} (โครง): {e['outline']}")
    return "\n".join(parts) or "- (นี่คือตอนแรก)"


def generate_episode(s: dict, number: int, notes: str = "", api_key: str | None = None, use_ai: bool = True,
                     images: list[str] | None = None, log=print) -> dict:
    eps = {e["number"]: e for e in s.get("episodes", [])}
    cur = eps.get(number, {"number": number, "title": f"ตอนที่ {number}", "outline": ""})
    nxt = eps.get(number + 1)
    names = [c["name"] for c in s.get("characters", [])]
    n_scenes = max(4, min(16, round(s.get("ep_seconds", 60) / 6)))
    if use_ai:
        try:
            log(f"🤖 Claude กำลังเขียนบท EP{number}...")
            cast = "\n".join(f"- {c['name']} ({c.get('role', '')}): {c.get('personality', '')} | LOOK: {c.get('look', '')}"
                             for c in s.get("characters", []))
            text = (
                f"ซีรีส์: {s.get('title')}\nเรื่องย่อ: {s.get('logline')}\nแนว: {GENRES.get(s.get('genre'), s.get('genre'))}"
                f"\nอารมณ์: {s.get('tone')}\nฉาก/ยุค: {s.get('setting')}\nเส้นเรื่องซีซัน: {s.get('season_arc')}\n"
                f"VISUAL STYLE (ใส่ท้ายทุก video_prompt): {s.get('visual_style')}\n\nตัวละคร:\n{cast}\n\n"
                f"เรื่องที่ผ่านมา:\n{_story_so_far(s, number)}\n\n"
                f"เขียนบท EP{number}: {cur.get('title', '')}\nโครงตอนนี้: {cur.get('outline') or '(คิดต่อจากเรื่องที่ผ่านมา)'}\n"
                + (f"ตอนถัดไป (ปูทางไว้): {nxt.get('outline')}\n" if nxt and nxt.get("outline") else "")
                + (f"ข้อกำหนดเพิ่มเติมจากผู้สร้าง: {notes}\n" if notes else "")
                + f"\nความยาวประมาณ {s.get('ep_seconds', 60)} วินาที ประมาณ {n_scenes} ฉาก\n"
                "กติกาแต่ละฉาก:\n"
                "- location: สถานที่ + เวลา สั้นๆ เช่น 'ร้านกาแฟ · กลางคืน'\n"
                "- caption: ข้อความบนจอ (ไม่บังคับ) เช่น '3 ปีต่อมา' ถ้าไม่ต้องการให้เว้นว่าง\n"
                "- shot: บรรยายภาพเป็นภาษาไทย\n"
                "- video_prompt: ภาษาอังกฤษ 1 ช็อต 8 วินาที สำหรับ Google Flow/Veo: ตัวละครในช็อตให้ใส่ LOOK ของตัวนั้น"
                "แบบคำต่อคำทุกครั้ง + การกระทำ + สีหน้า + สถานที่ + แสง + มุมกล้อง + VISUAL STYLE; "
                "ลงท้าย 'Vertical 9:16, no text, no subtitles.'\n"
                "- lines: บทพูด 0-3 บรรทัด speaker ต้องเป็นชื่อตัวละครหรือ 'บรรยาย' (เสียงเล่าเรื่อง ใช้น้อยๆ) "
                "emotion เลือกให้ตรงอารมณ์\n"
                "ฉากแรกต้อง hook ทันที ฉากสุดท้ายต้องค้างคา\n"
                "summary: สรุปเหตุการณ์ตอนนี้ 2-3 ประโยค (ใช้ต่อเรื่องตอนถัดไป); cliffhanger: จุดค้างตอนจบ; "
                "next_teaser: ประโยคยั่วให้ดูตอนต่อไป สั้นๆ; post_caption + hashtags สำหรับโพสต์ TikTok"
            )
            content = [b for b in (_image_block(p) for p in (images or [])[:6]) if b]
            if content:
                text += "\nรูปที่แนบคือหน้าตาตัวละครตามลำดับรายชื่อ ให้ LOOK ตรงกับรูป"
            content.append({"type": "text", "text": text})
            ep = _ask(api_key, content, episode_schema(names), effort="medium")
            for sc in ep["scenes"]:
                sc.update(media="", media_kind="", clip_audio=False)
            return {**cur, **ep, "number": number}
        except Exception as e:
            log(f"⚠️ ใช้ AI ไม่ได้ ({type(e).__name__}: {e}) → สร้างโครงบทเปล่าให้กรอกเอง")
    who = names[0] if names else NARRATOR
    scenes = [{"location": "", "caption": "", "shot": "", "video_prompt": "", "media": "", "media_kind": "",
               "clip_audio": False,
               "lines": [{"speaker": NARRATOR if i == 0 else who, "emotion": "ปกติ",
                          "text": (cur.get("outline") or "เขียนบทพูดที่นี่") if i == 0 else "เขียนบทพูดที่นี่"}]}
              for i in range(4)]
    return {**cur, "number": number, "scenes": scenes, "cliffhanger": "", "next_teaser": "", "summary": "",
            "post_caption": "", "hashtags": []}


# ---------------------------------------------------------------- rendering
def storyboard(scene: dict, idx: int, W: int, H: int) -> Image.Image:
    """Dark card standing in for a shot that has no clip yet."""
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    hue = [(30, 22, 48), (18, 34, 44), (44, 24, 30), (22, 38, 28)][idx % 4]
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(c * (0.5 + t)) for c in hue))
    k = W / 1080
    f, lines = fit_text(scene.get("location") or f"ฉาก {idx + 1}", int(W * .84), 2, int(70 * k))
    y = int(H * .36)
    for l in lines:
        d.text(((W - f.getlength(l)) / 2, y), l, font=f, fill=(235, 235, 235))
        y += int(f.size * 1.3)
    f2, lines2 = fit_text(scene.get("shot", ""), int(W * .8), 5, int(40 * k))
    y += int(20 * k)
    for l in lines2:
        d.text(((W - f2.getlength(l)) / 2, y), l, font=f2, fill=(170, 170, 180))
        y += int(f2.size * 1.35)
    f3 = font(int(28 * k))
    t = "ภาพสตอรี่บอร์ด · แนบคลิปจาก Flow เพื่อแทนที่"
    d.text(((W - f3.getlength(t)) / 2, int(H * .9)), t, font=f3, fill=(120, 120, 130))
    return im


class DramaRenderer(Renderer):
    def name_tag(self, name: str, color) -> Image.Image:
        return pill(name, self.px(40), color + (240,), INK, int(self.W * .6), pad=(0.5, 0.18))

    def prepare_drama(self, media, *, effect: str, lines: list[dict], caption: str, show_names: bool,
                      title: dict | None) -> dict:
        W = self.W
        sc = {"kind": "drama", "src": make_source(media, W, self.H, self.fps, effect)}
        subs = []
        for ln in lines:
            chunks = chunk_narration(ln["text"], 22)
            total = sum(vlen(c) for c in chunks) or 1
            t = ln["t0"]
            tag = self.name_tag(ln["speaker"], ln["color"]) if show_names and ln["speaker"] != NARRATOR else None
            for c in chunks:
                d = (ln["t1"] - ln["t0"]) * vlen(c) / total
                sub = subtitle_img(c, [], int(W * .9), self.px(66))
                if tag is not None:
                    both = Image.new("RGBA", (max(sub.width, tag.width), tag.height + sub.height), (0, 0, 0, 0))
                    both.alpha_composite(tag, ((both.width - tag.width) // 2, 0))
                    both.alpha_composite(sub, ((both.width - sub.width) // 2, tag.height))
                    sub = both
                subs.append((sub, t, t + d + 0.15))
                t += d
        sc["subs"] = subs
        sc["caption"] = pill(caption, self.px(40), (0, 0, 0, 160), WHITE, int(W * .8), radius=self.px(14)) \
            if clean(caption) else None
        sc["title"] = None
        if title:
            sc["title"] = (
                pill(title["series"], self.px(38), (0, 0, 0, 170), (255, 214, 64), int(W * .8)),
                big_text(f"EP.{title['number']}", int(W * .7), self.px(170), WHITE, BLACK, 0.06),
                big_text(title["title"], int(W * .86), self.px(64), (255, 214, 64), BLACK, 0.08, max_lines=2),
            )
        return sc

    def prepare_end_card(self, series_title: str, next_no: int | None, teaser: str) -> dict:
        W, H = self.W, self.H
        bg = Image.new("RGB", (W, H))
        d = ImageDraw.Draw(bg)
        for y in range(H):
            t = y / H
            d.line([(0, y), (W, y)], fill=(int(10 + 30 * t), int(8 + 6 * t), int(18 + 40 * t)))
        return {"kind": "end", "bg": bg,
                "head": big_text("ติดตามตอนต่อไป", int(W * .86), self.px(92), WHITE, BLACK, 0.06),
                "ep": big_text(f"EP.{next_no}" if next_no else "ตอนจบ", int(W * .6), self.px(140), (255, 214, 64),
                               BLACK, 0.05),
                "teaser": big_text(teaser, int(W * .86), self.px(52), (230, 230, 240), BLACK, 0.06, max_lines=3)
                if clean(teaser) else None,
                "series": pill(series_title, self.px(38), (255, 255, 255, 30), WHITE, int(W * .8)),
                "follow": pill("กดติดตาม ไม่พลาดตอนใหม่", self.px(50), (254, 44, 85), WHITE, int(W * .86))}

    def frame(self, sc: dict, t: float, dur: float) -> Image.Image:
        if sc["kind"] == "end":
            return self.end_frame(sc, t)
        if sc["kind"] != "drama":
            return super().frame(sc, t, dur)
        W, H = self.W, self.H
        f = sc["src"].frame(t, dur).convert("RGBA")
        f.alpha_composite(self.shade)
        if sc["caption"] is not None and t < 3.0:
            a = min(ease(t / 0.4), ease((3.0 - t) / 0.4))
            c = sc["caption"]
            f.alpha_composite(faded(c, a), (self.px(44), int(H * .12)))
        if sc["title"] and t < 3.2:
            series, ep, title = sc["title"]
            out = ease((3.2 - t) / 0.5)
            if not hasattr(self, "_black"):
                self._black = Image.new("RGBA", (W, H), (0, 0, 0, 255))
            f = Image.blend(f, self._black, 0.6 * min(ease(t / 0.3), out))
            y = int(H * .3)
            a = min(ease(t / 0.3), out)
            f.alpha_composite(faded(series, a), ((W - series.width) // 2, y))
            y += series.height + self.px(10)
            s = back_ease((t - 0.15) / 0.45)
            if s > 0.02:
                im = faded(scaled(ep, s), out)
                f.alpha_composite(im, ((W - im.width) // 2, y + (ep.height - im.height) // 2))
            y += ep.height
            a = min(ease((t - 0.5) / 0.4), out)
            if a > 0:
                f.alpha_composite(faded(title, a), ((W - title.width) // 2, y))
        for im, ts, te in sc["subs"]:
            if ts <= t < te:
                s = 0.9 + 0.1 * ease((t - ts) / 0.12)
                im2 = scaled(im, s)
                f.alpha_composite(im2, ((W - im2.width) // 2, int(H * .79) - im2.height // 2))
                break
        return f.convert("RGB")

    def end_frame(self, sc: dict, t: float) -> Image.Image:
        W, H = self.W, self.H
        f = sc["bg"].copy().convert("RGBA")
        y = int(H * .22)
        a = ease(t / 0.4)
        f.alpha_composite(faded(sc["series"], a), ((W - sc["series"].width) // 2, y))
        y += sc["series"].height + self.px(30)
        f.alpha_composite(faded(sc["head"], a), ((W - sc["head"].width) // 2, y + int((1 - a) * self.px(40))))
        y += sc["head"].height
        s = back_ease((t - 0.3) / 0.5)
        if s > 0.02:
            im = scaled(sc["ep"], s)
            f.alpha_composite(im, ((W - im.width) // 2, y + (sc["ep"].height - im.height) // 2))
        y += sc["ep"].height + self.px(20)
        if sc["teaser"] is not None:
            a = ease((t - 0.7) / 0.5)
            if a > 0:
                f.alpha_composite(faded(sc["teaser"], a), ((W - sc["teaser"].width) // 2, y))
        s = back_ease((t - 1.2) / 0.4)
        if s > 0.02:
            pulse = 1 + (0.04 * math.sin((t - 1.6) * 2 * math.pi * 1.3) if t > 1.6 else 0)
            b = scaled(sc["follow"], s * pulse)
            f.alpha_composite(b, ((W - b.width) // 2, int(H * .74) - b.height // 2))
        return f.convert("RGB")


def _silence(seconds: float) -> bytes:
    return b"\x00\x00" * int(tts.SAMPLE_RATE * max(0.0, seconds))


def _wav_bytes(path: Path) -> bytes:
    with wave.open(str(path), "rb") as w:
        return w.readframes(w.getnframes())


def render_episode(s: dict, number: int, out_dir: Path, *, resolve=lambda m: m, size=(1080, 1920), fps=30,
                   bgm: str | None = None, bgm_volume=0.12, show_names=True, log=print,
                   on_progress=lambda f: None) -> Path:
    ep = next((e for e in s["episodes"] if e["number"] == number), None)
    if not ep or not ep.get("scenes"):
        raise ValueError(f"EP{number} ยังไม่มีบท")
    assign_voices(s)
    chars = {c["name"]: c for c in s.get("characters", [])}
    out_dir.mkdir(parents=True, exist_ok=True)
    W, H = size
    work = Path(tempfile.mkdtemp(prefix="series_"))
    dead: set = set()
    try:
        log("🎙️ กำลังพากย์เสียงตัวละคร...")
        pcm = bytearray()
        timed_scenes, durations = [], []
        for i, sc in enumerate(ep["scenes"]):
            media_path = resolve(sc["media"]) if sc.get("media") else ""
            is_clip = bool(media_path) and Path(media_path).suffix.lower() in VIDEO_EXT
            lines_out = []
            if sc.get("clip_audio") and is_clip:
                wav = work / f"clip_{i}.wav"
                try:
                    tts.to_wav(Path(media_path), wav)
                    data = _wav_bytes(wav)
                except Exception:
                    log(f"⚠️ ฉาก {i + 1}: คลิปไม่มีเสียง → ใช้ความเงียบ 4 วินาที")
                    data = _silence(4.0)
                dur = len(data) / 2 / tts.SAMPLE_RATE
                spoken = [l for l in sc.get("lines", []) if clean(l.get("text", ""))]
                total = sum(vlen(l["text"]) for l in spoken) or 1
                t = 0.2
                for l in spoken:
                    d = (dur - 0.4) * vlen(l["text"]) / total
                    c = chars.get(l["speaker"])
                    lines_out.append({"speaker": l["speaker"], "text": l["text"], "t0": t, "t1": t + d,
                                      "color": COLORS[c.get("color", 0) % len(COLORS)] if c else WHITE})
                    t += d
                pcm += data
            else:
                t = 0.25
                buf = bytearray(_silence(0.25))
                for j, l in enumerate(sc.get("lines", [])):
                    text = clean(l.get("text", ""))
                    if not text:
                        continue
                    c = chars.get(l["speaker"])
                    if c:
                        voices = [c["voice"]] + [v for v in (FEMALE if c["voice"] in FEMALE else MALE + FEMALE)
                                                 if v != c["voice"]]
                        base_pitch = int(re.sub(r"[^-\d]", "", c.get("pitch", "+0Hz")) or 0)
                    else:
                        voices = [s.get("narrator_voice", "th-TH-NiwatNeural")] + MALE + FEMALE
                        base_pitch = -4
                    rate, pitch, volume = EMOTIONS.get(l.get("emotion"), EMOTIONS["ปกติ"])
                    p = base_pitch + int(re.sub(r"[^-\d]", "", pitch) or 0)
                    wav = work / f"line_{i}_{j}.wav"
                    used = tts.speak_line(text, voices, wav, rate=rate, pitch=f"{p:+d}Hz", volume=volume, dead=dead)
                    if not used and voices[0] in FEMALE:   # female voices down: raised male voice beats silence
                        used = tts.speak_line(text, MALE, wav, rate=rate, pitch=f"{p + 30:+d}Hz", volume=volume,
                                              dead=dead)
                    data = _wav_bytes(wav) if used else _silence(max(1.2, vlen(text) * 0.08))
                    d = len(data) / 2 / tts.SAMPLE_RATE
                    lines_out.append({"speaker": l["speaker"], "text": text, "t0": t, "t1": t + d,
                                      "color": COLORS[c.get("color", 0) % len(COLORS)] if c else WHITE})
                    buf += data + _silence(0.3)
                    t += d + 0.3
                dur = max(t + 0.2, 2.0 if lines_out else 3.0)
                buf += _silence(dur - len(buf) / 2 / tts.SAMPLE_RATE)
                pcm += buf
            timed_scenes.append((sc, media_path, lines_out))
            durations.append(dur)
        if dead:
            log(f"⚠️ บางเสียงใช้ไม่ได้ตอนนี้ ({', '.join(sorted(dead))}) → ใช้เสียงอื่นแทน")

        pcm += _silence(END_CARD_SECONDS + 0.1)
        voice_wav = work / "episode.wav"
        with wave.open(str(voice_wav), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(tts.SAMPLE_RATE)
            w.writeframes(bytes(pcm))

        log("🎨 กำลังเตรียมภาพ...")
        r = DramaRenderer(W, H, fps=fps)
        prepared = []
        for i, (sc, media_path, lines_out) in enumerate(timed_scenes):
            media = media_path
            if media and Path(media).suffix.lower() not in VIDEO_EXT:
                try:
                    media = ImageOps.exif_transpose(Image.open(media)).convert("RGB")
                except Exception:
                    media = ""
            if not media:
                media = storyboard(sc, i, W, H)
            title = {"series": s.get("title", ""), "number": number, "title": ep.get("title", "")} if i == 0 else None
            prepared.append(r.prepare_drama(media, effect=["zoom_in", "pan_left", "zoom_out", "pan_right"][i % 4],
                                            lines=lines_out, caption=sc.get("caption", ""), show_names=show_names,
                                            title=title))
        has_next = any(e["number"] == number + 1 for e in s["episodes"])
        prepared.append(r.prepare_end_card(s.get("title", ""), number + 1 if has_next else None,
                                           ep.get("next_teaser", "")))
        durations.append(END_CARD_SECONDS)
        log(f"⏱️ ความยาว {sum(durations):.1f} วินาที")

        stem = f"{re.sub(r'[^0-9A-Za-zก-๙]+', '_', s.get('title', 'series'))[:30]}_EP{number}_{time.strftime('%H%M%S')}"
        out = out_dir / f"{stem}.mp4"
        log("🎬 กำลังเรนเดอร์...")
        r.render(prepared, durations, voice_wav, out, bgm=bgm, bgm_volume=bgm_volume, on_progress=on_progress)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    tags = list(ep.get("hashtags", [])) + [f"#EP{number}", "#ซีรีส์สั้น"]
    caption = f"{s.get('title', '')} EP.{number} {ep.get('title', '')}\n{ep.get('post_caption', '')}\n\n{' '.join(tags)}"
    out.with_name(out.stem + "_caption.txt").write_text(caption.strip(), encoding="utf-8")
    log(f"✅ เสร็จแล้ว: {out.name}")
    return out


def prompts_text(s: dict, number: int) -> str:
    ep = next((e for e in s["episodes"] if e["number"] == number), {})
    return "\n\n".join(f"--- EP{number} ฉาก {i + 1}: {sc.get('location', '')} · {sc.get('shot', '')}\n{sc.get('video_prompt', '')}"
                       for i, sc in enumerate(ep.get("scenes", [])))
