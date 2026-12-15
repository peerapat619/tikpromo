"""คลิปสติกแมนจากบรรทัดคำสั่ง

ตัวอย่าง:
  python make_stickman.py --topic "ทำไมเงินเดือนขึ้นแต่เงินไม่เหลือ" --format compare --seconds 45
  python make_stickman.py --script output/stickman_xxx_script.json      (เรนเดอร์ใหม่จากสคริปต์ที่แก้แล้ว)
"""
import argparse
import json
import sys
from pathlib import Path

from tiktok_ai import stickman as SM


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="สร้างคลิปสติกแมน")
    ap.add_argument("--topic", help="หัวข้อ/เรื่องที่จะเล่า")
    ap.add_argument("--format", default="story", choices=list(SM.FORMATS))
    ap.add_argument("--seconds", type=int, default=45)
    ap.add_argument("--notes", default="", help="สั่งเพิ่ม")
    ap.add_argument("--script", help="ไฟล์ _script.json ที่มีอยู่แล้ว")
    ap.add_argument("--voice", default="th-TH-NiwatNeural")
    ap.add_argument("--rate", default="+8%")
    ap.add_argument("--bgm", help="เพลงประกอบ")
    ap.add_argument("--bgm-volume", type=float, default=0.12)
    ap.add_argument("--fast", action="store_true", help="720x1280 เรนเดอร์เร็ว")
    ap.add_argument("--no-ai", action="store_true", help="ไม่ใช้ Claude (ใช้สคริปต์แม่แบบ)")
    ap.add_argument("--out", default="output")
    a = ap.parse_args()

    if a.script:
        script = json.loads(Path(a.script).read_text(encoding="utf-8"))
    elif a.topic:
        script = SM.generate_script(a.topic, a.format, a.seconds, a.notes, use_ai=not a.no_ai)
    else:
        ap.error("ต้องใส่ --topic หรือ --script")
    SM.render(script, Path(a.out), voice=a.voice, rate=a.rate, size=(720, 1280) if a.fast else (1080, 1920),
              bgm=a.bgm, bgm_volume=a.bgm_volume)


if __name__ == "__main__":
    main()
