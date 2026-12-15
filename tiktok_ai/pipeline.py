"""Product -> script -> voice -> video."""
from __future__ import annotations

import re
import shutil
import tempfile
import time
import wave
from pathlib import Path

from PIL import Image, ImageOps

from . import tts
from .render import VIDEO_EXT, Renderer, placeholder
from .script_ai import Product, Script, generate_script

RESOLUTIONS = {"1080x1920 (คมชัด)": (1080, 1920), "720x1280 (เร็ว)": (720, 1280)}
PRICE_CARD_SECONDS = 2.6


def safe_name(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", s).strip("_")[:40] or "video"


def load_images(paths: list[str], name: str) -> list[Image.Image]:
    imgs = []
    for p in paths:
        try:
            imgs.append(ImageOps.exif_transpose(Image.open(p)).convert("RGB"))
        except Exception:
            pass
    return imgs or [placeholder(name)]


def scene_media(scene, imgs):
    """Attached clip/image for the scene, else the product photo it points to."""
    if scene.media and Path(scene.media).is_file():
        if Path(scene.media).suffix.lower() in VIDEO_EXT:
            return scene.media
        try:
            return ImageOps.exif_transpose(Image.open(scene.media)).convert("RGB")
        except Exception:
            pass
    return imgs[scene.image_index % len(imgs)]


def proof_line(p: Product) -> str:
    parts = []
    if p.rating:
        parts.append(f"{p.rating}" + (f" จาก {p.reviews} รีวิว" if p.reviews else ""))
    if p.sold:
        parts.append(f"ขายแล้ว {p.sold}")
    return " · ".join(parts)


def append_silence(path: Path, seconds: float) -> None:
    with wave.open(str(path), "rb") as w:
        params, frames = w.getparams(), w.readframes(w.getnframes())
    with wave.open(str(path), "wb") as w:
        w.setparams(params)
        w.writeframes(frames + b"\x00" * int(params.framerate * seconds) * params.sampwidth * params.nchannels)


def make_video(product: Product, out_dir: str | Path = "output", *, use_ai=True, api_key=None,
               voice="th-TH-PremwadeeNeural", rate="+10%", size=(1080, 1920), fps=30,
               bgm: str | None = None, bgm_volume=0.15, script: Script | None = None, price_card=True,
               log=print, on_progress=lambda f: None) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{safe_name(product.name)}_{time.strftime('%Y%m%d_%H%M%S')}"

    # 1) script
    if script is None:
        script = generate_script(product, use_ai=use_ai, api_key=api_key, log=log)
    (out_dir / f"{stem}_script.json").write_text(script.to_json(), encoding="utf-8")
    (out_dir / f"{stem}_prompts.txt").write_text(script.prompts_text(), encoding="utf-8")
    log(f"📝 สคริปต์: {len(script.scenes)} ฉาก")
    for i, s in enumerate(script.scenes, 1):
        log(f"   {i}. [{s.chip or '-'}] {s.narration}")

    work = Path(tempfile.mkdtemp(prefix="tiktok_ai_"))
    try:
        # 2) voice-over
        log("🎙️ กำลังสร้างเสียงพากย์...")
        gap = 0.2
        wavs = tts.synthesize([s.narration for s in script.scenes], work, voice, rate, log=log)
        voice_wav = work / "voice.wav"
        durations = tts.concat_with_gaps(wavs, gap, voice_wav)
        voice_lens = [d - gap for d in durations]
        durations = [max(d, 1.5) for d in durations]

        # 3) visuals
        log("🎨 กำลังเตรียมภาพ...")
        imgs = load_images(product.images, product.name)
        r = Renderer(*size, fps=fps)
        n = len(script.scenes)
        checklist = list(script.checklist)
        if product.free_shipping and not any("ส่งฟรี" in c for c in checklist):
            checklist.append("ส่งฟรี")
        scenes = []
        for i, s in enumerate(script.scenes):
            hook = None
            if i == 0:
                hook = {"title": script.hook_title, "subtitle": script.hook_subtitle, "rating": product.rating}
            end = None
            if i == n - 1 and n > 1:
                end = {"name": script.hook_subtitle or script.title or product.name, "items": checklist[:4],
                       "proof": proof_line(product), "cta": script.cta, "channel": product.channel}
            scenes.append(r.prepare_scene(
                scene_media(s, imgs), effect=s.effect, narration=s.narration, voice_len=voice_lens[i],
                keywords=s.keywords, chip="" if (hook or end) else s.chip, hook=hook, end=end))
            if end:  # leave time for the checklist + CTA to land
                durations[i] = max(durations[i], 0.35 + (len(end["items"]) + bool(end["proof"])) * 0.45 + 1.3)

        if price_card and product.price:
            lines = []
            if product.rating:
                lines.append(f"คะแนน {product.rating}")
            if product.sold:
                lines.append(f"ขายแล้ว {product.sold}")
            if product.free_shipping:
                lines.append("ส่งฟรี")
            elif product.promo:
                lines.append(product.promo[:24])
            scenes.append(r.prepare_price_card(product.price, lines))
            durations.append(PRICE_CARD_SECONDS)

        # pad the voice track so the audio covers every frame
        with wave.open(str(voice_wav), "rb") as w:
            have = w.getnframes() / w.getframerate()
        if sum(durations) > have:
            append_silence(voice_wav, sum(durations) - have + 0.1)
        log(f"⏱️ ความยาวรวม {sum(durations):.1f} วินาที")

        # 4) render
        out = out_dir / f"{stem}.mp4"
        log("🎬 กำลังเรนเดอร์วิดีโอ...")
        r.render(scenes, durations, voice_wav, out, bgm=bgm or None, bgm_volume=bgm_volume, on_progress=on_progress)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    caption = f"{script.post_caption}\n\n{' '.join(script.hashtags)}".strip()
    if product.link:
        caption += f"\n\n🛒 สั่งซื้อ: {product.link}"
    (out_dir / f"{stem}_caption.txt").write_text(caption, encoding="utf-8")
    log(f"✅ เสร็จแล้ว: {out.resolve()}")
    return out
