"""Local web app: python server.py  ->  http://127.0.0.1:8765"""
from __future__ import annotations

import base64
import io
import json
import re
import sys
import threading
import traceback
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse, parse_qs

from PIL import Image, ImageOps

from tiktok_ai import series as SR
from tiktok_ai import stickman as SM
from tiktok_ai import shopee
from tiktok_ai.pipeline import RESOLUTIONS, make_video
from tiktok_ai.script_ai import STYLES, Product, Script, generate_script
from tiktok_ai.tts import VOICES

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
OUT = ROOT / "output"
UP = ROOT / "uploads"
OUT.mkdir(exist_ok=True)
UP.mkdir(exist_ok=True)
PORT = 8765

SAFE_UPLOAD = re.compile(r"^[a-f0-9]{32}\.(jpg|mp3|wav|m4a|aac|ogg|mp4|mov|webm|m4v)$")
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".aac", ".ogg")
VIDEO_EXT = (".mp4", ".mov", ".webm", ".m4v")
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".svg": "image/svg+xml", ".jpg": "image/jpeg", ".png": "image/png", ".mp4": "video/mp4",
        ".txt": "text/plain; charset=utf-8", ".json": "application/json; charset=utf-8",
        ".mov": "video/quicktime", ".webm": "video/webm", ".m4v": "video/mp4",
        ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg"}
JOBS: dict[str, dict] = {}


def save_image(data: bytes) -> str:
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    im.thumbnail((2000, 2000))
    name = f"{uuid.uuid4().hex}.jpg"
    im.save(UP / name, "JPEG", quality=92)
    return name


def upload_path(name: str) -> str:
    if not SAFE_UPLOAD.match(name or ""):
        raise ValueError("ไฟล์ไม่ถูกต้อง")
    return str(UP / name)


def product_from(d: dict) -> Product:
    if not (d.get("name") or "").strip():
        raise ValueError("กรุณาใส่ชื่อสินค้า")
    return Product(
        name=d["name"].strip(), details=d.get("details", ""), price=str(d.get("price", "")).strip(),
        promo=d.get("promo", ""), audience=d.get("audience", ""), style=d.get("style", "fun"),
        duration=int(d.get("duration") or 30), images=[upload_path(i) for i in d.get("images", [])],
        channel=d.get("channel", "tiktok"), link=d.get("link", ""),
        rating=str(d.get("rating", "")).strip(), reviews=str(d.get("reviews", "")).strip(),
        sold=str(d.get("sold", "")).strip(), free_shipping=bool(d.get("free_shipping")),
    )


def script_from(d: dict | None) -> Script | None:
    """Script from the editor; scene media upload ids become file paths."""
    if not d:
        return None
    d = json.loads(json.dumps(d))
    for s in d.get("scenes", []):
        s["media"] = upload_path(s["media"]) if s.get("media") else ""
    return Script.from_dict(d)


# ---------- API ----------
def api_config(_):
    return {"voices": VOICES, "styles": list(STYLES), "resolutions": list(RESOLUTIONS)}


def api_shopee(body):
    info = shopee.fetch(body.get("url", ""))
    images = []
    for u in info.image_urls[:6]:
        try:
            images.append(save_image(shopee.download(u)))
        except Exception:
            pass
    return {"name": info.name, "price": info.price, "description": info.description,
            "rating": info.rating, "reviews": info.reviews,
            "images": images, "note": info.note, "link": info.url}


def api_upload(body):
    raw = base64.b64decode(body["data"].split(",", 1)[-1])
    kind = body.get("kind")
    if kind in ("audio", "video"):
        ext = Path(body.get("filename", "")).suffix.lower()
        allowed = AUDIO_EXT if kind == "audio" else VIDEO_EXT
        if ext not in allowed:
            raise ValueError("รองรับ " + " / ".join(e[1:] for e in allowed))
        name = f"{uuid.uuid4().hex}{ext}"
        (UP / name).write_bytes(raw)
        return {"id": name, "kind": kind}
    return {"id": save_image(raw), "kind": "image"}


def api_script(body):
    p = product_from(body["product"])
    logs = []
    s = generate_script(p, use_ai=body.get("use_ai", True), api_key=body.get("api_key") or None, log=logs.append)
    return {"script": json.loads(s.to_json()), "logs": logs}


def api_render(body):
    p = product_from(body["product"])
    opts = body.get("options", {})
    script = script_from(body.get("script"))
    if script is not None and not script.scenes:
        raise ValueError("สคริปต์ไม่มีฉาก")
    job = {"progress": 0.0, "logs": [], "done": False, "error": None, "video": None, "caption": ""}
    jid = uuid.uuid4().hex
    JOBS[jid] = job

    def run():
        try:
            out = make_video(
                p, OUT, use_ai=opts.get("use_ai", True), api_key=opts.get("api_key") or None,
                voice=opts.get("voice") or "th-TH-PremwadeeNeural", rate=opts.get("rate") or "+10%",
                size=RESOLUTIONS.get(opts.get("resolution"), (1080, 1920)),
                bgm=upload_path(opts["bgm"]) if opts.get("bgm") else None,
                bgm_volume=float(opts.get("bgm_volume") or 0.15), script=script,
                price_card=opts.get("price_card", True),
                log=job["logs"].append, on_progress=lambda f: job.__setitem__("progress", f))
            job["video"] = out.name
            job["caption"] = out.with_name(out.stem + "_caption.txt").read_text(encoding="utf-8")
        except Exception as e:
            job["error"] = str(e)
            job["logs"].append(traceback.format_exc())
        job["done"] = True

    threading.Thread(target=run, daemon=True).start()
    return {"job": jid}


# ---------- series ----------
def api_series_save(body):
    return {"series": SR.save_series(body["series"])}


def api_series_delete(body):
    SR.delete_series(body["id"])
    return {"ok": True}


def api_series_bible(body):
    logs = []
    s = SR.generate_bible(body.get("premise", "").strip(), body.get("genre", "drama"),
                          int(body.get("n_episodes") or 10), int(body.get("ep_seconds") or 60),
                          body.get("cast_notes", ""), api_key=body.get("api_key") or None,
                          use_ai=body.get("use_ai", True), log=logs.append)
    return {"series": SR.save_series(s), "logs": logs}


def api_series_episode(body):
    s = SR.load_series(body["id"])
    n = int(body["number"])
    photos = []
    for c in s.get("characters", []):
        if c.get("photo"):
            try:
                photos.append(upload_path(c["photo"]))
            except ValueError:
                pass
    logs = []
    ep = SR.generate_episode(s, n, body.get("notes", ""), api_key=body.get("api_key") or None,
                             use_ai=body.get("use_ai", True), images=photos, log=logs.append)
    eps = [e for e in s["episodes"] if e["number"] != n] + [ep]
    s["episodes"] = sorted(eps, key=lambda e: e["number"])
    return {"series": SR.save_series(s), "logs": logs}


def api_series_render(body):
    s = SR.load_series(body["id"])
    n = int(body["number"])
    opts = body.get("options", {})
    job = {"progress": 0.0, "logs": [], "done": False, "error": None, "video": None, "caption": ""}
    jid = uuid.uuid4().hex
    JOBS[jid] = job

    def run():
        try:
            out = SR.render_episode(
                s, n, OUT, resolve=upload_path, size=RESOLUTIONS.get(opts.get("resolution"), (1080, 1920)),
                bgm=upload_path(opts["bgm"]) if opts.get("bgm") else None,
                bgm_volume=float(opts.get("bgm_volume") or 0.12), show_names=opts.get("show_names", True),
                log=job["logs"].append, on_progress=lambda f: job.__setitem__("progress", f))
            job["video"] = out.name
            job["caption"] = out.with_name(out.stem + "_caption.txt").read_text(encoding="utf-8")
            latest = SR.load_series(s["id"])          # the user may have edited meanwhile
            for e in latest["episodes"]:
                if e["number"] == n:
                    e["video"] = out.name
            SR.save_series(latest)
        except Exception as e:
            job["error"] = str(e)
            job["logs"].append(traceback.format_exc())
        job["done"] = True

    threading.Thread(target=run, daemon=True).start()
    return {"job": jid}


# ---------- stick man ----------
def api_stick_config():
    return {"actions": SM.ACTIONS, "emotions": SM.EMOTIONS, "props": SM.PROPS, "objects": SM.OBJECTS,
            "colors": list(SM.INKS), "backgrounds": SM.BACKGROUNDS, "formats": SM.FORMATS}


def api_stick_script(body):
    topic = (body.get("topic") or "").strip()
    if not topic:
        raise ValueError("กรุณาใส่หัวข้อหรือเรื่องที่จะเล่า")
    logs = []
    sc = SM.generate_script(topic, body.get("format", "story"), int(body.get("seconds") or 45), body.get("notes", ""),
                            api_key=body.get("api_key") or None, use_ai=body.get("use_ai", True), log=logs.append)
    return {"script": sc, "logs": logs}


def api_stick_preview(body):
    im = SM.preview(body["scene"], size=(360, 640), t=float(body.get("t") or 1.2))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return {"image": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}


def api_stick_render(body):
    script = body.get("script") or {}
    if not script.get("scenes"):
        raise ValueError("สคริปต์ไม่มีฉาก")
    opts = body.get("options", {})
    job = {"progress": 0.0, "logs": [], "done": False, "error": None, "video": None, "caption": ""}
    jid = uuid.uuid4().hex
    JOBS[jid] = job

    def run():
        try:
            out = SM.render(
                script, OUT, voice=opts.get("voice") or "th-TH-NiwatNeural", rate=opts.get("rate") or "+8%",
                size=RESOLUTIONS.get(opts.get("resolution"), (1080, 1920)),
                bgm=upload_path(opts["bgm"]) if opts.get("bgm") else None,
                bgm_volume=float(opts.get("bgm_volume") or 0.12),
                log=job["logs"].append, on_progress=lambda f: job.__setitem__("progress", f))
            job["video"] = out.name
            job["caption"] = out.with_name(out.stem + "_caption.txt").read_text(encoding="utf-8")
        except Exception as e:
            job["error"] = str(e)
            job["logs"].append(traceback.format_exc())
        job["done"] = True

    threading.Thread(target=run, daemon=True).start()
    return {"job": jid}


POST = {"/api/stick/script": api_stick_script, "/api/stick/preview": api_stick_preview,
        "/api/stick/render": api_stick_render, "/api/shopee": api_shopee, "/api/upload": api_upload, "/api/script": api_script, "/api/render": api_render,
        "/api/series/save": api_series_save, "/api/series/delete": api_series_delete,
        "/api/series/bible": api_series_bible, "/api/series/episode": api_series_episode,
        "/api/series/render": api_series_render}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _file(self, path: Path, download=False):
        if not path.is_file():
            return self.send_error(HTTPStatus.NOT_FOUND)
        size = path.stat().st_size
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1)); end = int(m.group(2)) if m.group(2) else end
            else:
                start = size - int(m.group(2))
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", MIME.get(path.suffix.lower(), "application/octet-stream"))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-cache")
        if download:
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{path.name}")
        self.end_headers()
        with path.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 16, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return
                left -= len(chunk)

    def do_GET(self):
        u = urlparse(self.path)
        path = unquote(u.path)
        if path == "/api/config":
            return self._json(api_config(None))
        if path == "/api/stick/config":
            return self._json(api_stick_config())
        if path == "/api/series":
            return self._json({"series": SR.list_series(), "genres": SR.GENRES, "emotions": list(SR.EMOTIONS),
                               "narrator": SR.NARRATOR})
        if path.startswith("/api/series/"):
            try:
                return self._json({"series": SR.load_series(path.rsplit("/", 1)[-1])})
            except (ValueError, FileNotFoundError):
                return self._json({"error": "ไม่พบซีรีส์"}, 404)
        if path.startswith("/api/prompts/"):
            _, _, _, sid, n = path.split("/", 4)
            return self._json({"text": SR.prompts_text(SR.load_series(sid), int(n))})
        if path.startswith("/api/job/"):
            job = JOBS.get(path.rsplit("/", 1)[-1])
            return self._json(job or {"error": "ไม่พบงาน", "done": True}, 200 if job else 404)
        if path.startswith("/uploads/"):
            try:
                return self._file(Path(upload_path(path.split("/", 2)[2])))
            except ValueError:
                return self.send_error(HTTPStatus.NOT_FOUND)
        if path.startswith("/output/"):
            name = path.split("/", 2)[2]
            if "/" in name or "\\" in name or name.startswith("."):
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self._file(OUT / name, download="dl" in parse_qs(u.query))
        name = "index.html" if path in ("/", "") else path.lstrip("/")
        target = (WEB / name).resolve()
        if WEB.resolve() not in target.parents:
            return self.send_error(HTTPStatus.NOT_FOUND)
        return self._file(target)

    def do_POST(self):
        fn = POST.get(urlparse(self.path).path)
        if not fn:
            return self.send_error(HTTPStatus.NOT_FOUND)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            return self._json(fn(body))
        except Exception as e:
            return self._json({"error": str(e)}, 400)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else PORT
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        print(f"พอร์ต {port} ถูกใช้อยู่ (เปิดโปรแกรมซ้ำอยู่หรือเปล่า?) ปิดหน้าต่างเดิมก่อน หรือใช้ --port 8766")
        sys.exit(1)
    url = f"http://127.0.0.1:{port}"
    print(f"TikPromo กำลังทำงานที่ {url}  (กด Ctrl+C เพื่อปิด)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
