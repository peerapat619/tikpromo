"""Write a TikTok promo script for a product: with Claude, or from a built-in template when offline.

Story formula (modelled on high-performing TikTok Shop product videos):
  1. hook + social proof      "เฮ้ย ดูดิ! แก้วที่ขายไปแล้วแสนใบ"   + big headline "ขายแล้ว 100k+" + rating badge
  2..n-2. one feature per scene, *demonstrated* (pour, tilt, wash...) in real places
  n-1. everyday use + specs   (size, colours) in a real setting (car, office, gym)
  n.   closing               name + checklist + rating/sold + "กดสินค้าด้านล่าง"
  (+)  price card            big price, rating, sold, free shipping
Each scene also carries an English prompt for an AI video generator (Google Flow / Veo, Dream Render...).
"""
from __future__ import annotations

import base64
import io
import json
import random
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path

MODEL = "claude-opus-5-5"
EFFECTS = ["zoom_in", "zoom_out", "pan_left", "pan_right"]

STYLES = {
    "fun": "สนุก กระฉับกระเฉง ภาษาวัยรุ่น เป็นกันเอง เหมือนเพื่อนป้ายยา",
    "review": "รีวิวจริงใจ เหมือนคนใช้จริงมาเล่าให้เพื่อนฟัง",
    "luxury": "หรูหรา พรีเมียม น่าเชื่อถือ",
    "sale": "ขายของแบบเร่งด่วน โปรแรง ของมีจำกัด กระตุ้นให้ซื้อทันที",
    "problem": "เปิดด้วยปัญหาที่ลูกค้าเจอ แล้วนำเสนอสินค้าเป็นทางแก้",
}


@dataclass
class Scene:
    narration: str                      # spoken line (also shown as subtitles)
    chip: str = ""                      # short yellow label at the top, e.g. "ฝาซีลสนิท · เอียงไม่หยด"
    keywords: list[str] = field(default_factory=list)  # words in the narration highlighted yellow
    shot: str = ""                      # what the viewer sees (Thai, for the editor)
    video_prompt: str = ""              # English prompt for an AI video generator
    image_index: int = 0                # product photo used when no clip is attached
    effect: str = "zoom_in"
    media: str = ""                     # attached clip / image path (optional)


@dataclass
class Script:
    title: str
    scenes: list[Scene]
    hook_title: str = ""                # big headline on scene 1, e.g. "ขายแล้ว 100k+"
    hook_subtitle: str = ""             # e.g. "แก้วเก็บเย็น 780 มล."
    checklist: list[str] = field(default_factory=list)  # closing bullet points
    cta: str = ""
    hashtags: list[str] = field(default_factory=list)
    post_caption: str = ""

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2)

    def prompts_text(self) -> str:
        out = []
        for i, s in enumerate(self.scenes, 1):
            out.append(f"--- ฉาก {i}: {s.shot}\n{s.video_prompt}")
        return "\n\n".join(out)

    @staticmethod
    def from_dict(d: dict) -> "Script":
        keys = Scene.__dataclass_fields__.keys()
        scenes = []
        for s in d.get("scenes", []):
            s = dict(s)
            if "caption" in s and not s.get("chip"):     # scripts saved by older versions
                s["chip"] = s.pop("caption")
            s.pop("caption", None)
            scenes.append(Scene(**{k: v for k, v in s.items() if k in keys}))
        return Script(
            title=d.get("title", ""), scenes=scenes, hook_title=d.get("hook_title", ""),
            hook_subtitle=d.get("hook_subtitle", ""), checklist=list(d.get("checklist", [])),
            cta=d.get("cta", ""), hashtags=list(d.get("hashtags", [])), post_caption=d.get("post_caption", ""),
        )


@dataclass
class Product:
    name: str
    details: str = ""
    price: str = ""
    promo: str = ""
    audience: str = ""
    style: str = "fun"
    duration: int = 30           # target seconds
    images: list[str] = field(default_factory=list)
    channel: str = "tiktok"      # "tiktok" (basket) or "shopee" (link in bio)
    link: str = ""
    rating: str = ""             # "4.9"
    reviews: str = ""            # "75.2k"
    sold: str = ""               # "100k+"
    free_shipping: bool = False


CHANNEL_CTA = {
    "tiktok": ("กดสินค้าด้านล่างได้เลย", "กดสินค้าด้านล่างได้เลย",
               "ขายผ่าน TikTok Shop: ปิดท้ายให้คนดู 'กดสินค้าด้านล่าง' / กดตะกร้า"),
    "shopee": ("พิกัด Shopee ในโปรไฟล์", "พิกัดช้อปปี้อยู่ในโปรไฟล์ กดลิงก์ได้เลย",
               "ขายผ่าน Shopee: ปิดท้ายให้คนดูกดลิงก์ในโปรไฟล์/คอมเมนต์ (ห้ามพูดถึงตะกร้า TikTok)"),
}

SCENE_SCHEMA = {
    "type": "object",
    "properties": {
        "narration": {"type": "string"},
        "chip": {"type": "string"},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "shot": {"type": "string"},
        "video_prompt": {"type": "string"},
        "image_index": {"type": "integer"},
        "effect": {"type": "string", "enum": EFFECTS},
    },
    "required": ["narration", "chip", "keywords", "shot", "video_prompt", "image_index", "effect"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "hook_title": {"type": "string"},
        "hook_subtitle": {"type": "string"},
        "scenes": {"type": "array", "items": SCENE_SCHEMA},
        "checklist": {"type": "array", "items": {"type": "string"}},
        "cta": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "post_caption": {"type": "string"},
    },
    "required": ["title", "hook_title", "hook_subtitle", "scenes", "checklist", "cta", "hashtags", "post_caption"],
    "additionalProperties": False,
}

SYSTEM = """คุณคือครีเอเตอร์ TikTok Shop มืออาชีพ เขียนสคริปต์วิดีโอแนวตั้งโปรโมทสินค้าภาษาไทย ที่ "เล่าด้วยการโชว์ใช้งานจริง" ไม่ใช่สไลด์โชว์

โครงเรื่อง (ทำตามลำดับนี้):
1. ฉาก hook (2-4 วินาที): อุทานดึงความสนใจ + social proof เช่น "เฮ้ย ดูดิ! แก้วเก็บเย็นที่ขายไปแล้วแสนใบ" ภาพคือสินค้ากำลังถูกใช้แบบเห็นผลทันที
2. ฉากจุดเด่น 2-3 ฉาก: ฉากละ 1 จุดเด่น และต้อง "พิสูจน์ให้เห็น" ด้วยการกระทำ (เทน้ำ, คว่ำแก้ว, เขย่า, ล้าง, ทา, ยืด) ในสถานที่จริงที่ต่างกัน (ครัว, อ่างล้างหน้า, โต๊ะทำงาน)
3. ฉากใช้งานจริง + สเปก: ขนาด/ความจุ/จำนวนสี ในชีวิตประจำวัน (ในรถ, ออฟฟิศ, ยิม, กระเป๋า)
4. ฉากปิด: สรุปสั้น + ชวนกดซื้อตามช่องทางขาย (พูดราคา/ส่งฟรีถ้ามี)

กติกาแต่ละช่อง:
- narration: คำพูดที่ AI จะอ่านออกเสียงและขึ้นเป็นซับไตเติล ภาษาพูดธรรมชาติ ประโยคสั้น เว้นวรรคระหว่างวลีเสมอ (ใช้ตัดซับ) ไม่มีอีโมจิ/สัญลักษณ์ เขียนตัวเลขเป็นคำอ่าน เช่น "เจ็ดร้อยแปดสิบมิล"
- chip: ป้ายสรุปจุดเด่นของฉากบนจอ ไม่เกิน 24 ตัวอักษร ใช้ " · " คั่นได้ เช่น "ฝาซีลสนิท · เอียงไม่หยด", "จุ 780 มล. · มี 6 สี" (ฉาก hook และฉากปิดให้เว้นว่าง "")
- keywords: 1-2 คำที่ "ปรากฏตรงตัวใน narration" ให้ไฮไลต์สีเหลือง เช่น ["ขายไปแล้วแสนใบ"]
- shot: บรรยายภาพสั้นๆ เป็นภาษาไทย
- video_prompt: prompt ภาษาอังกฤษสำหรับ AI สร้างวิดีโอ (Google Flow/Veo) 1 ช็อต ยาว 6-8 วินาที ต้องบรรยายหน้าตาสินค้าให้ตรงกับรูปจริงทุกครั้ง (สี วัสดุ รูปทรง โลโก้) ให้หน้าตาเหมือนกันทุกฉาก + มือคนกำลังทำอะไร + สถานที่ + แสง + มุมกล้อง ลงท้ายด้วย "Vertical 9:16, photorealistic, natural light, no text, no subtitles."
- image_index: รูปสินค้าที่ใกล้กับช็อตนี้ที่สุด (ใช้แทนเมื่อยังไม่มีคลิป) วนใช้ให้หลากหลาย
- effect: zoom_in / zoom_out / pan_left / pan_right สลับกัน
- hook_title: หัวข้อใหญ่บนฉากแรก สั้นมาก เน้นตัวเลข เช่น "ขายแล้ว 100k+" (ถ้าไม่มียอดขาย ใช้จุดขายเด่นสุด เช่น "เย็นนาน 24 ชม.")
- hook_subtitle: ชื่อสินค้าแบบสั้น + สเปกเด่น เช่น "แก้วเก็บเย็น 780 มล."
- checklist: 3-4 ข้อสั้นๆ สำหรับการ์ดท้ายคลิป เช่น "สแตนเลส 304 · ปลอด BPA", "มี 6 สีให้เลือก", "ส่งฟรี" (ห้ามใส่ราคาหรือคะแนน ระบบใส่ให้เอง)
- cta: ข้อความปุ่มท้ายคลิป สั้น
- hashtags 5-8 อัน; post_caption: แคปชันโพสต์ (ใส่อีโมจิได้)
- ความเร็วพูดประมาณ 5 พยางค์ต่อวินาที ให้ความยาวรวมใกล้เวลาที่กำหนด
- ห้ามกล่าวอ้างเกินจริง ห้ามแต่งตัวเลข (ยอดขาย คะแนน สเปก) ที่ไม่มีในข้อมูล"""


def _image_block(path: str) -> dict | None:
    """Downscale an image and wrap it as a base64 content block so Claude can see the product."""
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB")
        im.thumbnail((1024, 1024))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                             "data": base64.b64encode(buf.getvalue()).decode()}}
    except Exception:
        return None


def social_proof(p: Product) -> str:
    parts = []
    if p.rating:
        parts.append(f"คะแนน {p.rating}" + (f" จาก {p.reviews} รีวิว" if p.reviews else ""))
    if p.sold:
        parts.append(f"ขายแล้ว {p.sold}")
    if p.free_shipping:
        parts.append("ส่งฟรี")
    return ", ".join(parts)


def generate_with_claude(p: Product, api_key: str | None = None) -> Script:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
    n_scenes = max(4, min(8, round(p.duration / 5)))
    n_images = max(1, len(p.images))
    brief = (
        f"ชื่อสินค้า: {p.name}\n"
        f"รายละเอียด/จุดเด่น (อาจเป็นข้อความที่คัดลอกมาจากหน้าร้าน ให้คัดเฉพาะจุดขายที่สำคัญ): {p.details or '-'}\n"
        f"ราคา: {p.price or '-'}\n"
        f"โปรโมชัน: {p.promo or '-'}\n"
        f"ยอดขาย/รีวิว (ใช้ได้เฉพาะตัวเลขนี้): {social_proof(p) or 'ไม่มีข้อมูล ห้ามแต่งตัวเลข'}\n"
        f"ช่องทางขาย: {CHANNEL_CTA.get(p.channel, CHANNEL_CTA['tiktok'])[2]}\n"
        f"กลุ่มเป้าหมาย: {p.audience or 'คนทั่วไป'}\n"
        f"สไตล์: {STYLES.get(p.style, p.style)}\n"
        f"ความยาววิดีโอ: ประมาณ {p.duration} วินาที, {n_scenes} ฉาก\n"
        f"จำนวนรูปสินค้า: {n_images} รูป (image_index 0 ถึง {n_images - 1})"
    )
    content: list[dict] = [b for b in (_image_block(i) for i in p.images[:6]) if b]
    if content:
        brief += "\nรูปสินค้าแนบมาด้านบนตามลำดับ image_index ให้ดูรูปแล้วบรรยายสินค้าใน video_prompt ให้ตรงกับของจริง"
    content.append({"type": "text", "text": brief})

    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": content}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("Claude ปฏิเสธคำขอนี้ ลองปรับรายละเอียดสินค้าแล้วลองใหม่")
    text = "".join(b.text for b in response.content if b.type == "text")
    script = Script.from_dict(json.loads(text))
    for s in script.scenes:
        s.image_index = s.image_index % n_images
        if s.effect not in EFFECTS:
            s.effect = "zoom_in"
    return script


def generate_template(p: Product) -> Script:
    """Offline fallback following the same story formula, no AI needed."""
    n_images = max(1, len(p.images))
    feats = [f.strip(" -•\t") for f in re.split(r"[,\n]", p.details) if f.strip(" -•\t")]
    feats = feats[: max(2, min(4, p.duration // 7))] or ["คุณภาพดี ใช้งานง่าย", "คุ้มค่าเกินราคา"]
    look = f"the product '{p.name}' exactly as in the reference photo"
    proof = f"ที่ขายไปแล้ว {p.sold}" if p.sold else "ที่กำลังฮิตตอนนี้"
    scenes = [Scene(
        narration=f"เฮ้ย ดูดิ! {p.name} {proof}",
        keywords=[proof.replace("ที่", "", 1)] if p.sold else [],
        shot="โชว์สินค้ากำลังถูกใช้งาน",
        video_prompt=f"Close-up of hands using {look} on a bright kitchen counter, satisfying first moment of use. "
                     "Vertical 9:16, photorealistic, natural light, no text, no subtitles.",
        image_index=0, effect="zoom_in")]
    places = ["on a bathroom sink", "on a wooden table next to a window", "in a car cup holder", "on an office desk"]
    for i, f in enumerate(feats, 1):
        scenes.append(Scene(
            narration=f, chip=f[:24], keywords=[], shot=f"โชว์จุดเด่น: {f}",
            video_prompt=f"Hands demonstrating '{f}' with {look}, {places[(i - 1) % len(places)]}. "
                         "Vertical 9:16, photorealistic, natural light, no text, no subtitles.",
            image_index=i % n_images, effect=EFFECTS[i % len(EFFECTS)]))
    cta, cta_voice, _ = CHANNEL_CTA.get(p.channel, CHANNEL_CTA["tiktok"])
    deal = " ".join(x for x in (f"ราคาเพียง {p.price} บาท" if p.price else "", p.promo,
                                "ส่งฟรี" if p.free_shipping else "") if x)
    scenes.append(Scene(
        narration=f"{deal} {cta_voice}".strip(), shot="ภาพสินค้าสวยๆ ปิดท้าย",
        video_prompt=f"Slow push-in on {look} standing on a table, soft warm light, premium product shot. "
                     "Vertical 9:16, photorealistic, no text, no subtitles.",
        image_index=(len(feats) + 1) % n_images, effect="zoom_out"))
    checklist = [f[:30] for f in feats[:2]] + (["ส่งฟรี"] if p.free_shipping else [])
    shop_tag = "#ShopeeTH" if p.channel == "shopee" else "#TikTokShop"
    return Script(
        title=p.name[:40], scenes=scenes,
        hook_title=f"ขายแล้ว {p.sold}" if p.sold else random.choice(["ของมันต้องมี!", "ของดีบอกต่อ!"]),
        hook_subtitle=p.name[:30], checklist=checklist, cta=cta,
        hashtags=["#" + re.sub(r"\s+", "", p.name)[:30], shop_tag, "#ของดีบอกต่อ", "#รีวิว", "#ป้ายยา", "#fyp"],
        post_caption=f"{p.name} ของมันต้องมี ✨ {deal} 🛒 {cta}",
    )


def generate_script(p: Product, use_ai: bool = True, api_key: str | None = None, log=print) -> Script:
    if use_ai:
        try:
            log("🤖 กำลังให้ Claude เขียนสคริปต์...")
            return generate_with_claude(p, api_key)
        except Exception as e:  # missing key, network, etc. -> still produce a video
            log(f"⚠️ ใช้ AI ไม่ได้ ({type(e).__name__}: {e}) → ใช้สคริปต์แม่แบบแทน")
    return generate_template(p)


def load_script(path: str | Path) -> Script:
    return Script.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
