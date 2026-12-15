"""Read basic product info from a pasted Shopee link.

Best effort and polite: the product name comes from the link itself (Shopee puts it in the URL),
then one ordinary request reads the page's public link-preview tags (og:title, og:image, ...).
Nothing here works around Shopee's bot protection; if the page doesn't share the details,
the user fills them in (or pastes the product text, which the AI cleans up).
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

UA = "Mozilla/5.0 (compatible; TikPromo/1.0; product link preview)"
SHOPEE_HOST = re.compile(r"(^|\.)(shopee\.[a-z.]+|shp\.ee)$", re.I)


@dataclass
class LinkInfo:
    url: str
    name: str = ""
    price: str = ""
    description: str = ""
    image_urls: list[str] = field(default_factory=list)
    rating: str = ""
    reviews: str = ""
    shop_id: str = ""
    item_id: str = ""
    note: str = ""


def is_shopee(url: str) -> bool:
    host = urllib.parse.urlparse(url.strip()).hostname or ""
    return bool(SHOPEE_HOST.search(host))


def _open(url: str, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "th-TH,th;q=0.9,en;q=0.5"})
    return urllib.request.urlopen(req, timeout=timeout)


def parse_url(url: str) -> LinkInfo:
    """Shop id, item id and product name straight from the URL (no network)."""
    info = LinkInfo(url=url)
    path = urllib.parse.unquote(urllib.parse.urlparse(url).path)
    m = re.search(r"/([^/]*)-i\.(\d+)\.(\d+)", path)
    if m:
        info.name = re.sub(r"[-_]+", " ", m.group(1)).strip()
        info.shop_id, info.item_id = m.group(2), m.group(3)
    else:
        m = re.search(r"/product/(\d+)/(\d+)", path)
        if m:
            info.shop_id, info.item_id = m.group(1), m.group(2)
    return info


def _meta(page: str, key: str) -> str:
    for pat in (rf'<meta[^>]+(?:property|name)=["\']{re.escape(key)}["\'][^>]*content=["\']([^"\']*)',
                rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']{re.escape(key)}["\']'):
        m = re.search(pat, page, re.I)
        if m:
            return html.unescape(m.group(1)).strip()
    return ""


def _from_ld_json(page: str, info: LinkInfo) -> None:
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for d in data if isinstance(data, list) else [data]:
            if not isinstance(d, dict) or d.get("@type") != "Product":
                continue
            info.name = info.name or d.get("name", "")
            info.description = info.description or d.get("description", "")
            imgs = d.get("image") or []
            info.image_urls += [i for i in ([imgs] if isinstance(imgs, str) else imgs) if i not in info.image_urls]
            offers = d.get("offers") or {}
            if isinstance(offers, list):
                offers = offers[0] if offers else {}
            p = offers.get("price") or offers.get("lowPrice")
            if p and not info.price:
                info.price = str(p)
            agg = d.get("aggregateRating") or {}
            if isinstance(agg, dict):
                try:
                    _rating(agg, info)
                except (TypeError, ValueError):
                    pass


def _rating(agg: dict, info: LinkInfo) -> None:
    if agg.get("ratingValue") and not info.rating:
        info.rating = f"{float(agg['ratingValue']):.1f}"
    cnt = agg.get("ratingCount") or agg.get("reviewCount")
    if cnt and not info.reviews:
        n = int(float(cnt))
        info.reviews = f"{n / 1000:.1f}k".replace(".0k", "k") if n >= 1000 else str(n)


def fetch(url: str) -> LinkInfo:
    url = url.strip()
    if not re.match(r"https?://", url):
        url = "https://" + url
    if not is_shopee(url):
        raise ValueError("ลิงก์นี้ไม่ใช่ Shopee")
    page = ""
    try:
        with _open(url) as r:               # also resolves short links (s.shopee / shp.ee)
            final = r.geturl()
            page = r.read(2_000_000).decode("utf-8", "replace")
    except Exception as e:
        final = url
        note = f"เปิดหน้าสินค้าไม่ได้ ({e})"
    else:
        note = ""
    info = parse_url(final)
    info.url = url

    title = _meta(page, "og:title")
    if title and "shopee" not in title.lower()[:12]:
        info.name = re.sub(r"\s*[|\-–]\s*Shopee.*$", "", title, flags=re.I).strip() or info.name
    info.description = _meta(page, "og:description") or _meta(page, "description")
    img = _meta(page, "og:image")
    if img:
        info.image_urls.append(img)
    info.price = _meta(page, "product:price:amount")
    _from_ld_json(page, info)
    info.description = re.sub(r"\s+", " ", info.description).strip()[:1500]

    if not info.name:
        note = note or "Shopee ไม่ได้ส่งรายละเอียดสินค้ามา"
    if not (info.image_urls and info.price):
        note = (note + " — " if note else "") + "กรอกราคา/เพิ่มรูปเอง หรือคัดลอกข้อความจากหน้าสินค้ามาวาง"
    info.note = note
    return info


def download(url: str, max_bytes=8_000_000) -> bytes:
    with _open(url, timeout=20) as r:
        return r.read(max_bytes)
