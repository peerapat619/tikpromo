"""Command line: python make_video.py --name "..." --details "..." --price 299 --images a.jpg b.jpg"""
import argparse
import sys

from tiktok_ai.pipeline import make_video
from tiktok_ai.script_ai import STYLES, Product, load_script
from tiktok_ai.tts import VOICES

sys.stdout.reconfigure(encoding="utf-8")

ap = argparse.ArgumentParser(description="สร้างวิดีโอ TikTok โปรโมทสินค้าด้วย AI")
ap.add_argument("--name", required=True, help="ชื่อสินค้า")
ap.add_argument("--details", default="", help="จุดเด่น (คั่นด้วย , หรือขึ้นบรรทัดใหม่)")
ap.add_argument("--price", default="")
ap.add_argument("--promo", default="")
ap.add_argument("--audience", default="")
ap.add_argument("--rating", default="", help="คะแนน เช่น 4.9")
ap.add_argument("--reviews", default="", help="จำนวนรีวิว เช่น 75.2k")
ap.add_argument("--sold", default="", help="ยอดขาย เช่น 100k+")
ap.add_argument("--free-shipping", action="store_true")
ap.add_argument("--no-price-card", action="store_true", help="ไม่ใส่การ์ดราคาท้ายคลิป")
ap.add_argument("--channel", default="tiktok", choices=["tiktok", "shopee"])
ap.add_argument("--link", default="")
ap.add_argument("--style", default="fun", choices=list(STYLES))
ap.add_argument("--duration", type=int, default=30, help="ความยาวโดยประมาณ (วินาที)")
ap.add_argument("--images", nargs="*", default=[])
ap.add_argument("--voice", default="th-TH-PremwadeeNeural", choices=list(VOICES.values()))
ap.add_argument("--rate", default="+10%", help="ความเร็วเสียงพูด เช่น +0%% +15%%")
ap.add_argument("--bgm", default=None, help="ไฟล์เพลงประกอบ (mp3)")
ap.add_argument("--bgm-volume", type=float, default=0.15)
ap.add_argument("--fast", action="store_true", help="เรนเดอร์ 720x1280 (เร็วกว่า)")
ap.add_argument("--no-ai", action="store_true", help="ไม่ใช้ Claude ใช้สคริปต์แม่แบบ")
ap.add_argument("--script", default=None, help="ใช้ไฟล์ _script.json ที่แก้ไขเองแล้ว")
ap.add_argument("--out", default="output")
a = ap.parse_args()

p = Product(a.name, a.details, a.price, a.promo, a.audience, a.style, a.duration, a.images,
            channel=a.channel, link=a.link, rating=a.rating, reviews=a.reviews, sold=a.sold,
            free_shipping=a.free_shipping)
make_video(p, a.out, use_ai=not a.no_ai, voice=a.voice, rate=a.rate, price_card=not a.no_price_card,
           size=(720, 1280) if a.fast else (1080, 1920), bgm=a.bgm, bgm_volume=a.bgm_volume,
           script=load_script(a.script) if a.script else None,
           on_progress=lambda f: print(f"\r   {f:5.0%}", end="", flush=True) if f < 1 else print("\r   100%"))
