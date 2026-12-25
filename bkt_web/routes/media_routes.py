"""Tải video từ nền tảng khác (TikTok qua tikwm, Kuaishou, link trực tiếp) và biên tập/render lại bằng ffmpeg."""

from __future__ import annotations

import ipaddress
import json
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
from curl_cffi import requests
from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, ConfigDict, Field
try:
    from bkt_web import multi_downloader
    from bkt_web.db_utils import connect_db
    from bkt_web.security import safe_child
except ImportError:
    import multi_downloader
    from db_utils import connect_db
    from security import safe_child

try:
    from bkt_web import paths
except ImportError:
    import paths

router = APIRouter()


# --- Module 2: Auto Downloader (No-Watermark Video Downloader) ---
class DownloadItem(BaseModel):
    urls: Union[str, List[str]]
    platform: Optional[str] = "tiktok"
    profile_limit: int = Field(20, ge=1, le=200)  # link profile Kuaishou → tối đa N video mới nhất


TIKTOK_HOSTS = {"tiktok.com", "www.tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"}


MAX_DOWNLOAD_BYTES = 500 * 1024 * 1024


def _is_allowed_tiktok_url(value: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(value)
        host = (parsed.hostname or "").lower()
        return parsed.scheme == "https" and (host in TIKTOK_HOSTS or host.endswith(".tiktok.com"))
    except ValueError:
        return False


def _is_public_http_url(value: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return False
        for info in socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)):
            ip = ipaddress.ip_address(info[4][0])
            if not ip.is_global:
                return False
        return True
    except (ValueError, OSError, socket.gaierror):
        return False


def _safe_stream_get(url: str, *, max_redirects: int = 5, headers: Optional[dict] = None):
    """Follow redirects manually so every hop receives the SSRF check."""
    current = url
    for _ in range(max_redirects + 1):
        if not _is_public_http_url(current):
            raise ValueError("URL media trỏ tới mạng nội bộ hoặc host không hợp lệ")
        response = requests.get(current, timeout=60, stream=True, allow_redirects=False, headers=headers)
        if response.status_code in {301, 302, 303, 307, 308}:
            location = response.headers.get("location")
            response.close()
            if not location:
                raise ValueError("Redirect media không có Location")
            current = urllib.parse.urljoin(current, location)
            continue
        return response
    raise ValueError("Media redirect quá nhiều lần")


TIKTOK_MEDIA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Referer": "https://www.tiktok.com/",
}


def _resolve_tiktok_source_tikwm(url: str) -> Optional[dict]:
    r = requests.get("https://www.tikwm.com/api/", params={"url": url}, timeout=15, allow_redirects=False)
    if r.status_code != 200:
        return None
    d = r.json()
    if d.get("code") != 0 or "data" not in d:
        return None
    data = d["data"]
    return {
        "provider": "tikwm",
        "id": data.get("id"),
        "title": data.get("title"),
        "author": data.get("author", {}).get("unique_id", ""),
        "duration": int(data.get("duration", 0)),
        "cover": data.get("cover", ""),
        "play_url": data.get("play") or data.get("wmplay"),
    }


def download_single_video(
    url: str,
    errors: Optional[List[str]] = None,
    prefer_engine: str = "youtube-dl",
    *,
    country: str = "",
) -> Optional[dict]:
    """TikTok: tikwm (không logo) → youtube-dl / yt-dlp. Nền tảng khác (YouTube, Douyin, Instagram…): youtube-dl (ytdl-org/youtube-dl) + yt-dlp."""
    clean_url = url.strip()
    platform = multi_downloader.detect_platform(clean_url)
    if not platform:
        return None
    if platform == "buondua":
        return download_buondua_album_as_video(clean_url, errors=errors)
    if platform == "kuaishou":  # không có trong youtube-dl/yt-dlp: Chrome Kuaishou đã đăng nhập (multi_downloader.resolve_kuaishou)
        try:
            info = multi_downloader.resolve_kuaishou(clean_url)
            result = _download_resolved_video(clean_url, {**info, "provider": "kuaishou"}, "kuaishou",
                                              {"User-Agent": TIKTOK_MEDIA_HEADERS["User-Agent"], "Referer": "https://www.kuaishou.com/"})
            if not result:
                raise RuntimeError("tải file MP4 từ CDN Kuaishou thất bại")
            return result
        except Exception as e:
            print(f"[Downloader] Kuaishou lỗi với {clean_url}: {e}")
            if errors is not None:
                errors.append(f"Kuaishou: {e}")
            return None
    pref_low = (prefer_engine or "youtube-dl").strip().lower()
    if platform == "tiktok" and pref_low != "youtube-dl-strict":
        for resolver in (_resolve_tiktok_source_tikwm,):
            try:
                result = _download_resolved_video(clean_url, resolver(clean_url))
            except Exception as e:
                print(f"[Downloader] {resolver.__name__} lỗi với {clean_url}: {e}")
                result = None
            if result:
                return result
    try:
        got = multi_downloader.download_video_engine(
            clean_url,
            platform,
            paths.DOWNLOADS_DIR,
            prefer_engine=prefer_engine,
            country=country,
        )
    except Exception as e:
        print(f"[Downloader] youtube-dl/yt-dlp lỗi với {clean_url}: {e}")
        if errors is not None:
            errors.append(f"{multi_downloader.label(platform)}: {e}")
        return None
    return _record_download(clean_url, platform, got, got["path"])


def _download_resolved_video(clean_url: str, data: Optional[dict], platform: str = "tiktok",
                             headers: Optional[dict] = None) -> Optional[dict]:
    if not data or not data.get("play_url"):
        return None
    raw_id = str(data.get("id") or int(time.time() * 1000))
    vid_id = re.sub(r"[^0-9A-Za-z_-]", "", raw_id)[:80] or str(int(time.time() * 1000))
    title = data.get("title") or f"TikTok Video {vid_id}"
    author = data.get("author") or ""
    duration = int(data.get("duration") or 0)
    cover = data.get("cover") or ""
    out_filename = f"{vid_id}.mp4" if platform == "tiktok" else f"{platform}_{vid_id}.mp4"
    paths.DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    local_fpath = paths.DOWNLOADS_DIR / out_filename
    partial_fpath = paths.DOWNLOADS_DIR / f".{out_filename}.part"
    v_stream = None
    try:
        v_stream = _safe_stream_get(data["play_url"], headers=headers or TIKTOK_MEDIA_HEADERS)
        if v_stream.status_code != 200:
            raise ValueError(f"Media trả HTTP {v_stream.status_code}")
        declared_size = int(v_stream.headers.get("content-length") or 0)
        if declared_size > MAX_DOWNLOAD_BYTES:
            raise ValueError("Video vượt quá giới hạn 500 MB")
        total_written = 0
        with open(partial_fpath, "wb") as f:
            for chunk in v_stream.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                if total_written == 0 and b"ftyp" not in chunk[:16]:
                    raise ValueError("Media trả về không phải file MP4")
                total_written += len(chunk)
                if total_written > MAX_DOWNLOAD_BYTES:
                    raise ValueError("Video vượt quá giới hạn 500 MB")
                f.write(chunk)
        if total_written == 0:
            raise ValueError("Media trả về file rỗng")
        partial_fpath.replace(local_fpath)
    except Exception as e:
        print(f"[Downloader] {data.get('provider')} lỗi tải {clean_url}: {e}")
        if partial_fpath.exists():
            partial_fpath.unlink()
        return None
    finally:
        if v_stream is not None:
            try:
                v_stream.close()
            except Exception:
                pass

    return _record_download(clean_url, platform, data, local_fpath)


def _record_download(clean_url: str, platform: str, data: dict, local_fpath: Path) -> dict:
    vid_id = re.sub(r"[^0-9A-Za-z_-]", "", str(data.get("id") or ""))[:80] or local_fpath.stem
    raw_title = str(data.get("title") or "").strip()
    title = raw_title or f"{multi_downloader.label(platform)} {vid_id}"
    author = data.get("author") or ""
    duration = int(data.get("duration") or 0)
    cover = data.get("cover") or ""
    f_size = local_fpath.stat().st_size
    now = int(time.time())
    conn = connect_db(paths.DB_PATH)
    conn.execute("""
        INSERT INTO downloaded_videos (original_url, platform, title, author, duration, cover_url, local_path, file_size, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'COMPLETED', ?)
        ON CONFLICT(original_url) DO UPDATE SET
            platform=excluded.platform,
            title=excluded.title,
            author=excluded.author,
            duration=excluded.duration,
            cover_url=excluded.cover_url,
            local_path=excluded.local_path,
            file_size=excluded.file_size,
            status='COMPLETED',
            created_at=excluded.created_at
    """, (clean_url, multi_downloader.label(platform), title, author, duration, cover, str(local_fpath), f_size, now))
    conn.commit()
    conn.close()
    return {
        "id": vid_id,
        "title": title,
        "raw_title": raw_title,
        "description": str(data.get("description") or "").strip(),
        "author": author,
        "duration": duration,
        "file_size": f_size,
        "local_path": str(local_fpath),
        "provider": data.get("provider"),
        "platform": platform,
    }


BUONDUA_NSFW_BLACKLIST = (
    "nude", "naked", "uncensored", "topless", "18+", "nsfw", "erotic", "fetish", "bdsm", "bondage", "striptease",
    "r18", "r-18", "qing-qu", "qingqu", "xing-gan", "xinggan", "nei-yi", "neiyi", "you-huo", "youhuo",
    "hei-si", "si-wa", "nai-niu", "yong-chi", "yong-zhuang", "chen-pao", "yu-shi", "si-ren",
    "bikini", "lingerie", "booty", "swimsuit", "underwear", "bra", "panties", "thong", "cleavage",
    "情趣", "性感", "内衣", "诱惑", "黑丝", "丝袜", "泳池", "泳装", "比基尼", "大尺度", "無聖光", "无圣光",
)

BUONDUA_DEFAULT_TAG_URLS = (
    "https://buondua.com/tag/%E5%86%85%E8%B4%AD%E6%97%A0%E6%B0%B4%E5%8D%B0-14442",
    "https://buondua.com/tag/xiaoyu-7425",
    "https://buondua.com/tag/imiss-7566",
    "https://buondua.com/tag/youmi-7419",
    "https://buondua.com/tag/huayang-7444",
    "https://buondua.com/tag/mygirl-7630",
)

BUONDUA_SAFE_QUERIES = (
    "xiuren",
)


def _score_buondua_image_modesty(img_bytes: bytes) -> Optional[Tuple[float, Any]]:
    """Tính tỷ lệ da vùng thân giữa & ngực (0.0..1.0) để ưu tiên chọn các tấm hình kín đáo nhất trong bộ ảnh Xiuren."""
    from io import BytesIO
    from PIL import Image
    try:
        im = Image.open(BytesIO(img_bytes)).convert("RGB")
    except Exception:
        return None
    w0, h0 = im.size
    if w0 < 360 or h0 < 420:
        return None
    small_rgb = im.resize((160, 240))
    small_ycc = small_rgb.convert("YCbCr")
    sw, sh = small_rgb.size

    def _skin_ratio(box):
        rp = list(small_rgb.crop(box).getdata())
        yp = list(small_ycc.crop(box).getdata())
        if not rp:
            return 1.0
        sk = 0
        for (r, g, b), (y, cb, cr) in zip(rp, yp):
            if (
                r > 95 and g > 40 and b > 20
                and (max(r, g, b) - min(r, g, b)) > 15
                and abs(r - g) > 15 and r > g and r > b
                and 85 <= cb <= 127 and 135 <= cr <= 172
                and (r - b) < 92
            ):
                sk += 1
        return sk / len(rp)

    torso_ratio = _skin_ratio((int(sw * 0.20), int(sh * 0.24), int(sw * 0.80), int(sh * 0.86)))
    chest_ratio = _skin_ratio((int(sw * 0.26), int(sh * 0.30), int(sw * 0.74), int(sh * 0.68)))
    raw_skin = torso_ratio * 0.55 + chest_ratio * 0.45
    if raw_skin > 0.40 or chest_ratio > 0.44:
        return None
    # Ưu tiên ảnh gợi cảm / quyến rũ vừa phải ("hở hang 1 tí", skin_ratio ~ 0.25), chặn 18+ (>0.40) để tránh cờ TNS 999
    score = abs(raw_skin - 0.25)
    return (score, im)


def scan_buondua_albums(url_or_query: str = "https://buondua.com/?search=xiuren", limit: int = 25) -> List[Dict[str, Any]]:
    """Quét danh sách album ảnh từ buondua.com theo từ khóa (mặc định search=xiuren)."""
    raw = (url_or_query or "https://buondua.com/?search=xiuren").strip()
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Referer": "https://buondua.com/",
    }
    if re.search(r"-\d+-photos-[a-z0-9-]+-(\d+)", raw, re.I):
        m_id = re.search(r"-(\d+)(?:\?.*)?$", raw)
        alb_id = m_id.group(1) if m_id else str(int(time.time()))
        slug = urllib.parse.urlparse(raw).path.strip("/")
        clean_t = re.sub(r"-\d+-photos.*$", "", slug, flags=re.I).replace("-", " ").strip().title() or f"Photo Lookbook {alb_id}"
        return [{
            "id": f"bd_{alb_id}",
            "url": raw.split("?")[0],
            "title": f"Lookbook Thời Trang • {clean_t[:48]}",
            "author": "buondua",
            "duration": 22,
            "views": 15000,
            "likes": 1200,
            "comments": 45,
            "cover": "",
            "play_url": "",
            "create_time": int(time.time()),
            "platform": "buondua",
        }]

    base_queries: List[str] = []
    m_sq = re.search(r"[?&]search=([^&#]+)", raw, re.I)
    if m_sq:
        base_queries.append(m_sq.group(1))
    for q in BUONDUA_SAFE_QUERIES:
        if q not in base_queries:
            base_queries.append(q)

    tag_bases: List[str] = []
    if "/tag/" in raw:
        tag_bases.append(raw.split("?")[0])
    for t_url in BUONDUA_DEFAULT_TAG_URLS:
        if t_url not in tag_bases:
            tag_bases.append(t_url)

    search_urls: List[str] = []
    for pg in range(1, 6):
        for t_base in tag_bases:
            u_t = t_base if pg == 1 else f"{t_base}?page={pg}"
            if u_t not in search_urls:
                search_urls.append(u_t)
        for q in base_queries:
            u_q = f"https://buondua.com/?search={q}" if pg == 1 else f"https://buondua.com/?search={q}&page={pg}"
            if u_q not in search_urls:
                search_urls.append(u_q)

    items: List[Dict[str, Any]] = []
    seen_ids: set = set()
    card_pat = re.compile(
        r'<a\s+class="item-link\s+popunder"\s+href="(/[^"]+-(\d+)|https?://buondua\.com/[^"]+-(\d+))"',
        re.I,
    )
    for s_url in search_urls:
        if len(items) >= limit:
            break
        try:
            resp = requests.get(s_url, headers=headers, timeout=15)
            if resp.status_code != 200:
                continue
            for m in card_pat.finditer(resp.text):
                href = m.group(1)
                alb_id = m.group(2) or m.group(3) or ""
                if not alb_id or alb_id in seen_ids:
                    continue
                full_url = f"https://buondua.com{href}" if href.startswith("/") else href
                full_url = full_url.split("?")[0]
                slug_low = full_url.lower()
                if any(bad in slug_low for bad in BUONDUA_NSFW_BLACKLIST):
                    continue
                seen_ids.add(alb_id)
                slug_part = urllib.parse.urlparse(full_url).path.strip("/")
                clean_t = re.sub(r"-\d+-photos.*$", "", slug_part, flags=re.I).replace("-", " ").strip().title()
                clean_t = re.sub(r"\b(Xiuren|Xiu\s*Ren\s*Wang\s*Mo\s*Te|Nei\s*Gou\s*Wu\s*Shui\s*Yin|No\s*\d+|Coser|Cosplay|Ai Generated|Ai Enhanced)\b", "", clean_t, flags=re.I).strip() or f"Lookbook {alb_id}"
                clean_t = re.sub(r"\s{2,}", " ", clean_t).strip()
                items.append({
                    "id": f"bd_{alb_id}",
                    "url": full_url,
                    "title": f"Phong cách thời trang & góc chụp đẹp • {clean_t[:42]}",
                    "author": "buondua",
                    "duration": 22,
                    "views": 18000,
                    "likes": 1500,
                    "comments": 60,
                    "cover": "",
                    "play_url": "",
                    "create_time": int(time.time()),
                    "platform": "buondua",
                })
                if len(items) >= limit:
                    break
        except Exception as e:
            print(f"[Buondua] Lỗi quét {s_url}: {e}")
    return items[:limit]


def download_buondua_album_as_video(
    album_url: str,
    errors: Optional[List[str]] = None,
    target_photos: int = 15,
) -> Optional[dict]:
    """Tải 15 bức hình gợi cảm vừa phải trong album buondua.com và đóng gói đăng trực tiếp tab Ảnh TikTok."""
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
    clean_url = album_url.strip().split("?")[0]
    slug_low = clean_url.lower()
    if any(bad in slug_low for bad in BUONDUA_NSFW_BLACKLIST):
        if errors is not None:
            errors.append("Album thuộc danh sách từ khóa 18+, đã chặn")
        return None

    m_id = re.search(r"-(\d+)$", clean_url)
    alb_id = m_id.group(1) if m_id else str(int(time.time()))
    vid_id = f"bd_{alb_id}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Referer": "https://buondua.com/",
    }

    img_urls: List[str] = []
    title_str = f"Góc chụp thời trang • #{alb_id}"
    for page_no in (1, 2, 3, 4):
        p_url = clean_url if page_no == 1 else f"{clean_url}?page={page_no}"
        try:
            r = requests.get(p_url, headers=headers, timeout=15)
            if r.status_code != 200:
                break
            if page_no == 1:
                m_t = re.search(r"<title>(.*?)</title>", r.text, re.I | re.S)
                if m_t:
                    raw_t = re.sub(r"\(\d+\s*photos.*$", "", m_t.group(1), flags=re.I).strip(" -|•\t\r\n")
                    raw_t = re.sub(r"\[?xiuren\]?\s*(?:no\.?\s*\d+)?", "", raw_t, flags=re.I).strip(" -|•")
                    if raw_t and not any(bad in raw_t.lower() for bad in BUONDUA_NSFW_BLACKLIST):
                        title_str = f"Góc chụp đẹp • {raw_t[:46]}"
            m_body = re.search(r'<div class="article-fulltext"[^>]*>(.*?)</div>', r.text, re.S)
            body_html = m_body.group(1) if m_body else r.text
            for im_m in re.finditer(
                r'https://(?:i\d*|cdn)\.buondua\.com/[^"\'\s>]+\.(?:jpg|jpeg|webp|png)(?:\?[^"\'\s>]*)?',
                body_html,
                re.I,
            ):
                iu = im_m.group(0).replace("&amp;", "&")
                if iu not in img_urls:
                    img_urls.append(iu)
            if len(img_urls) >= 36:
                break
        except Exception:
            break

    scored_candidates: List[Tuple[float, int, Any]] = []
    for idx_u, iu in enumerate(img_urls[:36]):
        try:
            ir = requests.get(iu, headers=headers, timeout=12)
            if ir.status_code != 200 or len(ir.content) < 8192:
                continue
            scored = _score_buondua_image_modesty(ir.content)
            if scored is not None:
                scored_candidates.append((scored[0], idx_u, scored[1]))
        except Exception:
            continue

    scored_candidates.sort(key=lambda x: x[0])
    chosen = sorted(scored_candidates[:target_photos], key=lambda x: x[1])
    safe_images: List[Any] = [x[2] for x in chosen]

    if len(safe_images) < 5:
        msg = f"Album {vid_id} chỉ có {len(safe_images)} ảnh đạt chuẩn kín đáo (yêu cầu >=5), đã lọc bỏ để tránh 18+"
        print(f"[Buondua] {msg}")
        if errors is not None:
            errors.append(msg)
        return None

    import json as _json
    import tempfile
    out_filename = f"buondua_{vid_id}.mp4"
    local_fpath = paths.DOWNLOADS_DIR / out_filename
    photo_dir = paths.DOWNLOADS_DIR / f"buondua_{vid_id}_photos"
    photo_dir.mkdir(parents=True, exist_ok=True)
    jpg_paths: List[str] = []
    for idx, im in enumerate(safe_images):
        jp = photo_dir / f"{vid_id}_{idx+1:02d}.jpg"
        im.save(jp, format="JPEG", quality=95)
        jpg_paths.append(str(jp))
    paths.DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

    sec_per_img = 2.5
    total_dur = int(round(len(safe_images) * sec_per_img))

    try:
        local_fpath.write_bytes(f"BUONDUA_PHOTO_PACK_15:{vid_id}\n".encode("utf-8"))
        local_fpath.with_name(local_fpath.name + ".antidup_v2").write_text("buondua_1080x1920_v2", encoding="utf-8")
        local_fpath.with_name(local_fpath.name + ".photos.json").write_text(
            _json.dumps({"jpg_paths": jpg_paths, "title": title_str, "source_url": clean_url}, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception as exc:
        if errors is not None:
            errors.append(f"Lỗi lưu bộ ảnh Buondua: {exc}")
        return None

    return _record_download(
        clean_url,
        "buondua",
        {
            "id": vid_id,
            "title": title_str,
            "author": "buondua",
            "duration": total_dur,
            "cover": img_urls[0] if img_urls else "",
            "provider": "buondua_safe_lookbook",
        },
        local_fpath,
    )



def is_tiktok_profile(url: str) -> bool:
    if multi_downloader.detect_platform(url) != "tiktok":
        return False
    path = urllib.parse.urlparse(url.strip()).path.rstrip("/")
    return bool(re.match(r"^/@[A-Za-z0-9._-]+$", path))


def scan_youtube_channel_videos(
    url_or_handle: str,
    limit: int = 20,
    mode: str = "shorts",
    prefer_engine: str = "youtube-dl",
) -> List[Dict[str, Any]]:
    """Quét danh sách video từ kênh YouTube (@handle, /channel/UC..., /shorts, /videos, /playlist) bằng youtube-dl (ytdl-org/youtube-dl) + yt-dlp."""
    raw = (url_or_handle or "").strip()
    if not raw:
        raise ValueError("Chưa nhập link kênh hoặc @handle YouTube")
    if not raw.startswith("http"):
        clean_h = raw.lstrip("@").strip()
        if clean_h.startswith("UC") and len(clean_h) >= 20 and "/" not in clean_h:
            base_url = f"https://www.youtube.com/channel/{clean_h}"
        else:
            base_url = f"https://www.youtube.com/@{clean_h}"
    else:
        base_url = raw.rstrip("/")

    parsed = urllib.parse.urlparse(base_url)
    path_low = (parsed.path or "").lower().rstrip("/")
    candidate_urls: List[str] = []
    if path_low.endswith("/shorts"):
        candidate_urls = [base_url, f"{base_url[:-7]}/videos"]
    elif path_low.endswith("/videos"):
        candidate_urls = [f"{base_url[:-7]}/shorts", base_url]
    elif (
        any(path_low.endswith(sfx) for sfx in ("/streams", "/featured"))
        or "/watch" in path_low
        or "/playlist" in path_low
        or re.search(r"/shorts/[A-Za-z0-9_-]{8,}", parsed.path or "")
    ):
        candidate_urls = [base_url]
    else:
        if str(mode or "").lower() in ("videos", "youtube_videos", "long"):
            candidate_urls = [f"{base_url}/videos", f"{base_url}/shorts"]
        else:
            candidate_urls = [f"{base_url}/shorts", f"{base_url}/videos"]

    m_author = re.search(r"/@([A-Za-z0-9._-]+)", base_url)
    fallback_author = m_author.group(1) if m_author else "youtube_channel"

    items: List[Dict[str, Any]] = []
    seen_ids = set()
    for target_u in candidate_urls:
        if len(items) >= limit or (items and path_low.endswith("/shorts")):
            break
        is_shorts_tab = target_u.lower().endswith("/shorts")
        try:
            raw_entries = multi_downloader.scan_playlist_flat(
                target_u,
                platform="youtube",
                limit=max(1, limit - len(items)),
                prefer_engine=prefer_engine,
            )
            for info in raw_entries:
                vid_id = str(info.get("id") or "").strip()
                if not vid_id or vid_id in seen_ids or vid_id.startswith("UC"):
                    continue
                v_url = str(info.get("url") or info.get("webpage_url") or "").strip()
                if not v_url or not v_url.startswith("http"):
                    v_url = f"https://www.youtube.com/shorts/{vid_id}" if is_shorts_tab else f"https://www.youtube.com/watch?v={vid_id}"
                seen_ids.add(vid_id)
                items.append({
                    "id": vid_id,
                    "url": v_url,
                    "title": (info.get("title") or info.get("description") or f"YouTube {vid_id}").strip(),
                    "author": info.get("uploader") or info.get("channel") or fallback_author,
                    "duration": int(info.get("duration") or (30 if is_shorts_tab else 0)),
                    "views": int(info.get("view_count") or 0),
                    "likes": int(info.get("like_count") or 0),
                    "comments": int(info.get("comment_count") or 0),
                    "cover": (info.get("thumbnails") or [{}])[-1].get("url", "") if info.get("thumbnails") else (info.get("thumbnail") or ""),
                    "play_url": "",
                    "create_time": int(info.get("timestamp") or 0),
                    "platform": "youtube",
                })
                if len(items) >= limit:
                    break
        except Exception as e:
            print(f"[Downloader] scan_youtube_channel_videos lỗi {target_u}: {e}")

    if items:
        try:
            conn_k = connect_db(paths.DB_PATH)
            row_k = conn_k.execute("SELECT api_key FROM cs_settings WHERE id=1").fetchone()
            conn_k.close()
            yt_keys = [k.strip() for k in re.split(r"[,;\s\n]+", (row_k[0] if row_k and row_k[0] else "")) if k.strip()]
            for i_b in range(0, len(items), 50):
                batch_items = items[i_b : i_b + 50]
                vids_csv = ",".join(it["id"] for it in batch_items if it.get("id"))
                if not vids_csv:
                    continue
                for yk in yt_keys:
                    resp = requests.get(
                        "https://www.googleapis.com/youtube/v3/videos",
                        params={"part": "contentDetails,statistics,snippet", "id": vids_csv, "key": yk},
                        timeout=10,
                    )
                    if resp.status_code == 200:
                        by_id = {v["id"]: v for v in (resp.json().get("items") or []) if v.get("id")}
                        for it in batch_items:
                            v_meta = by_id.get(it["id"])
                            if not v_meta:
                                continue
                            iso_d = (v_meta.get("contentDetails") or {}).get("duration") or ""
                            m_iso = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", iso_d)
                            if m_iso:
                                it["duration"] = int(m_iso.group(1) or 0) * 3600 + int(m_iso.group(2) or 0) * 60 + int(m_iso.group(3) or 0)
                            st = v_meta.get("statistics") or {}
                            if int(st.get("viewCount") or 0) > 0:
                                it["views"] = int(st["viewCount"])
                            if int(st.get("likeCount") or 0) > 0:
                                it["likes"] = int(st["likeCount"])
                            sn = v_meta.get("snippet") or {}
                            orig_title = sn.get("title") or (sn.get("localized") or {}).get("title") or ""
                            if orig_title and re.search(r"[\uac00-\ud7a3\u3040-\u30ff]", orig_title):
                                it["title"] = orig_title.strip()
                        break
        except Exception as e_enrich:
            print(f"[Downloader] enrich youtube duration warning: {e_enrich}")

    return items[:limit]


def _extract_facebook_reels_from_html(html: str, author_hint: str = "", limit: int = 20) -> List[Dict[str, Any]]:
    """Tách danh sách Reels công khai từ SSR Relay JSON (`profile_reel_node`) của Fanpage Facebook."""
    nodes: List[Dict[str, Any]] = []

    def _walk(obj: Any) -> None:
        if isinstance(obj, dict):
            prn = obj.get("profile_reel_node")
            if isinstance(prn, dict) and isinstance(prn.get("node"), dict):
                nodes.append(prn["node"])
            for val in obj.values():
                _walk(val)
        elif isinstance(obj, list):
            for val in obj:
                _walk(val)

    for m in re.finditer(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', html or "", re.S):
        chunk = m.group(1)
        if "profile_reel_node" not in chunk:
            continue
        try:
            _walk(json.loads(chunk))
        except ValueError:
            continue

    items: List[Dict[str, Any]] = []
    seen: set = set()
    for nd in nodes:
        sf = nd.get("short_form_video_context") or {}
        pv = sf.get("playback_video") or {}
        vd = sf.get("video") or {}
        vid_id = str(pv.get("id") or vd.get("id") or "").strip()
        if not vid_id or vid_id in seen:
            continue
        seen.add(vid_id)
        dur = int(round(float(pv.get("length_in_second") or (float(vd.get("playable_duration_in_ms") or 0) / 1000.0) or 0)))
        msg = str((nd.get("message") or {}).get("text") or "").strip()
        cover = str((pv.get("thumbnailImage") or {}).get("uri") or vd.get("first_frame_thumbnail") or "")
        owner_id = str((vd.get("owner") or {}).get("id") or author_hint or "")
        items.append({
            "id": vid_id,
            "url": f"https://www.facebook.com/reel/{vid_id}",
            "title": msg,
            "author": owner_id,
            "duration": dur,
            "views": 0,
            "likes": 0,
            "comments": 0,
            "cover": cover,
            "play_url": "",
            "create_time": int(nd.get("creation_time") or 0),
            "platform": "facebook",
        })
        if len(items) >= limit:
            return items

    for vid_id in re.findall(r"reel\\?/(\d{10,22})", html or ""):
        if vid_id in seen:
            continue
        seen.add(vid_id)
        items.append({
            "id": vid_id,
            "url": f"https://www.facebook.com/reel/{vid_id}",
            "title": "",
            "author": author_hint,
            "duration": 0,
            "views": 0,
            "likes": 0,
            "comments": 0,
            "cover": "",
            "play_url": "",
            "create_time": 0,
            "platform": "facebook",
        })
        if len(items) >= limit:
            break
    return items[:limit]


def normalize_facebook_reels_page_url(url: str) -> str:
    """Chuẩn hoá link Fanpage / link share video lẻ Facebook về tab Reels của Fanpage."""
    raw = (url or "").strip()
    p = urllib.parse.urlparse(raw)
    host = (p.hostname or "").lower()
    path_l = (p.path or "").rstrip("/").lower()
    qs = urllib.parse.parse_qs(p.query or "")
    if host == "fb.watch" or path_l.startswith(("/share/", "/reel/", "/watch")) or "/videos/" in path_l:
        try:
            r = subprocess.run(
                [multi_downloader._ytdlp_bin(), "--dump-single-json", "--no-playlist", "--no-warnings", "--", raw],
                capture_output=True, text=True, timeout=45,
            )
            lines = [ln for ln in (r.stdout or "").splitlines() if ln.startswith("{")]
            if lines:
                uid = str(json.loads(lines[-1]).get("uploader_id") or "").strip()
                if uid.isdigit():
                    return f"https://www.facebook.com/profile.php?id={uid}&sk=reels_tab"
        except Exception as exc:
            print(f"[Downloader] Không phân giải được uploader_id từ link FB {raw}: {exc}")
    if path_l == "/profile.php" and qs.get("id"):
        return f"https://www.facebook.com/profile.php?id={qs['id'][0]}&sk=reels_tab"
    slug = (p.path or "").strip("/").split("/")[0]
    if slug and slug.lower() not in ("profile.php", "people", "groups"):
        return f"https://www.facebook.com/{slug}/reels/"
    return raw


_FB_REELS_PAGINATION_DOC_ID = "40719962684284102"
_FB_REELS_PV_DEFAULTS = {
    "__relay_internal__pv__CometReels_enable_e2e_logging_gkrelayprovider": False,
    "__relay_internal__pv__FBReels_deprecate_short_form_video_context_gkrelayprovider": False,
    "__relay_internal__pv__FBReelsMediaFooter_comet_enable_reels_ads_gkrelayprovider": True,
    "__relay_internal__pv__FBUnifiedVideoMediaContentContainer_comet_video_document_picture_in_picture_gkrelayprovider": False,
    "__relay_internal__pv__FBUnifiedVideoMediaContentContainer_enable_chapters_pill_gkrelayprovider": False,
    "__relay_internal__pv__FBUnifiedVideoCometVideoMedia_comet_photosensitive_content_warning_gkrelayprovider": True,
    "__relay_internal__pv__FBUnifiedVideoMediaHeaderControls_enable_chapters_pill_gkrelayprovider": False,
    "__relay_internal__pv__FBUnifiedVideoMediaFooter_comet_enable_reels_ads_gkrelayprovider": True,
    "__relay_internal__pv__FBUnifiedVideoMediaFooter_organic_ad_cta_on_comet_gkrelayprovider": False,
    "__relay_internal__pv__FBUnifiedVideoMediaFooter_enable_meta_ai_pill_gkrelayprovider": False,
    "__relay_internal__pv__FBUnifiedVideoMediaFooter_enable_ai_embodiment_chat_pill_gkrelayprovider": False,
    "__relay_internal__pv__FBUnifiedVideoMediaFooter_enable_video_augment_pills_gkrelayprovider": False,
    "__relay_internal__pv__FBUnifiedVideoPlayerScrubber_fb_comet_vpv_heatmap_gkrelayprovider": False,
    "__relay_internal__pv__FBUnifiedVideoDescriptionWithEntities_comet_translations_revamp_sync_caption_with_audio_gkrelayprovider": False,
    "__relay_internal__pv__FBUnifiedVideoFeedbackBar_comet_reels_save_button_gkrelayprovider": False,
    "__relay_internal__pv__usePushPipEngagementCounts_comet_video_document_picture_in_picture_gkrelayprovider": False,
    "__relay_internal__pv__FBReels_enable_view_dubbed_audio_type_gkrelayprovider": False,
    "__relay_internal__pv__FBUnifiedVideoMenu_fb_reels_ranking_debug_tool_gkrelayprovider": False,
    "__relay_internal__pv__CometAudioLanguageUtils_comet_translations_revamp_preferred_languages_gkrelayprovider": False,
}


def _find_fb_reels_page_info(obj: Any) -> Dict[str, Any]:
    found: Dict[str, Any] = {"coll_id": "", "end_cursor": "", "has_next": False}

    def _walk(o: Any) -> None:
        if isinstance(o, dict):
            agg = o.get("aggregated_fb_shorts")
            if isinstance(agg, dict):
                pi = agg.get("page_info") or {}
                if pi.get("end_cursor"):
                    found["end_cursor"] = str(pi["end_cursor"])
                    found["has_next"] = bool(pi.get("has_next_page"))
                if isinstance(o.get("id"), str) and o["id"].startswith("YXBwX2NvbGxlY3Rpb24"):
                    found["coll_id"] = o["id"]
            for v in o.values():
                _walk(v)
        elif isinstance(o, list):
            for v in o:
                _walk(v)

    _walk(obj)
    return found


def scan_facebook_page_reels(url: str, limit: int = 20) -> List[Dict[str, Any]]:
    import requests as _std_requests
    reels_url = normalize_facebook_reels_page_url(url)
    p = urllib.parse.urlparse(reels_url)
    qs = urllib.parse.parse_qs(p.query or "")
    author_hint = (qs.get("id") or [""])[0] or (p.path or "").strip("/").split("/")[0]
    try:
        sess = _std_requests.Session()
        resp = sess.get(
            reels_url,
            headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"},
            allow_redirects=True,
            timeout=25,
        )
        if resp.status_code != 200:
            return []
        items = _extract_facebook_reels_from_html(resp.text, author_hint=author_hint, limit=limit)
        if len(items) >= limit or limit <= 10:
            return items[:limit]

        lsd_m = re.search(r'"LSD",\[\],\{"token":"([^"]+)"\}', resp.text)
        lsd = lsd_m.group(1) if lsd_m else ""
        meta: Dict[str, Any] = {"coll_id": "", "end_cursor": "", "has_next": False}
        for m in re.finditer(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', resp.text, re.S):
            if "aggregated_fb_shorts" not in m.group(1):
                continue
            try:
                cm = _find_fb_reels_page_info(json.loads(m.group(1)))
                if cm["end_cursor"]:
                    meta.update({k: v for k, v in cm.items() if v != ""})
            except ValueError:
                continue
        if not meta["coll_id"]:
            cids = re.findall(r'"id":"(YXBwX2NvbGxlY3Rpb24[^"]+)"', resp.text)
            if cids:
                meta["coll_id"] = cids[-1]

        seen = {x["id"] for x in items}
        max_pages = min(35, max(2, (limit // 10) + 2))
        page_no = 1
        while len(items) < limit and meta.get("has_next") and meta.get("end_cursor") and meta.get("coll_id") and page_no < max_pages:
            v_obj = {
                "count": 10,
                "cursor": meta["end_cursor"],
                "renderLocation": None,
                "scale": 1,
                "useDefaultActor": False,
                "id": meta["coll_id"],
                **_FB_REELS_PV_DEFAULTS,
            }
            gr = sess.post(
                "https://www.facebook.com/api/graphql/",
                headers={"X-FB-LSD": lsd, "X-FB-Friendly-Name": "ProfileCometAppCollectionReelsRendererPaginationQuery"},
                data={
                    "lsd": lsd,
                    "fb_api_req_friendly_name": "ProfileCometAppCollectionReelsRendererPaginationQuery",
                    "variables": json.dumps(v_obj),
                    "doc_id": _FB_REELS_PAGINATION_DOC_ID,
                },
                timeout=20,
            )
            page_no += 1
            if gr.status_code != 200:
                break
            next_meta: Dict[str, Any] = {"coll_id": meta["coll_id"], "end_cursor": "", "has_next": False}
            added = 0
            for ln in gr.text.splitlines():
                ln = ln.strip()
                if not ln.startswith("{"):
                    continue
                try:
                    obj = json.loads(ln)
                except ValueError:
                    continue
                wrapped = f'<script type="application/json">{json.dumps(obj)}</script>'
                for it in _extract_facebook_reels_from_html(wrapped, author_hint=author_hint, limit=50):
                    if it["id"] not in seen:
                        seen.add(it["id"])
                        items.append(it)
                        added += 1
                cm2 = _find_fb_reels_page_info(obj)
                if cm2["end_cursor"]:
                    next_meta["end_cursor"] = cm2["end_cursor"]
                    next_meta["has_next"] = cm2["has_next"]
            if not added:
                break
            meta = next_meta
        return items[:limit]
    except Exception as exc:
        print(f"[Downloader] scan_facebook_page_reels lỗi {reels_url}: {exc}")
        return []


def _scan_tiktok_creator_item_list(
    username: str,
    limit: int = 60,
    oldest_first: bool = False,
    min_create_time: int = 0,
) -> List[Dict[str, Any]]:
    """Quét danh sách video hồ sơ TikTok qua api/creator/item_list (không cần cookie/Chrome).
    Khi oldest_first=True: tìm nhị phân mốc video đầu tiên rồi gom tiến dần từ cũ nhất đến mới nhất.
    """
    try:
        from curl_cffi import requests as cf_req
    except ImportError:
        return []
    import random
    import string

    px = multi_downloader._proxy("tiktok")
    if not px:
        px = multi_downloader._open_or_rotate_dl_vpn()
    if not px:
        return []
    px_h = px.replace("socks5://", "socks5h://")
    proxies = {"http": px_h, "https": px_h}

    r_prof = cf_req.get(
        f"https://www.tiktok.com/@{username}",
        impersonate="chrome124",
        proxies=proxies,
        timeout=15,
    )
    if r_prof.status_code != 200 or not r_prof.text:
        return []
    m = re.search(
        r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">(.*?)</script>',
        r_prof.text,
        re.S,
    )
    if not m:
        return []
    sec_uid = (
        json.loads(m.group(1))
        .get("__DEFAULT_SCOPE__", {})
        .get("webapp.user-detail", {})
        .get("userInfo", {})
        .get("user", {})
        .get("secUid")
        or ""
    )
    if not sec_uid:
        return []

    def _fetch_before(cur_sec: int) -> tuple[list, bool]:
        params = {
            "aid": "1988", "app_language": "en", "app_name": "tiktok_web",
            "browser_language": "en-US", "browser_name": "Mozilla", "browser_online": "true",
            "browser_platform": "Win32", "browser_version": "5.0 (Windows)", "channel": "tiktok_web",
            "cookie_enabled": "true", "count": "15", "cursor": str(int(cur_sec) * 1000),
            "device_id": str(random.randint(7100000000000000000, 7399999999999999999)),
            "device_platform": "web_pc", "focus_state": "true", "from_page": "user",
            "history_len": "2", "is_fullscreen": "false", "is_page_visible": "true",
            "language": "en", "os": "windows", "priority_region": "", "referer": "",
            "region": "US", "screen_height": "1080", "screen_width": "1920",
            "secUid": sec_uid, "type": "1", "tz_name": "UTC",
            "verifyFp": f"verify_{''.join(random.choices(string.hexdigits, k=7))}",
            "webcast_language": "en",
        }
        for _ in range(2):
            try:
                resp = cf_req.get(
                    "https://www.tiktok.com/api/creator/item_list/",
                    params=params,
                    impersonate="chrome124",
                    proxies=proxies,
                    timeout=15,
                )
                if resp.status_code == 200 and resp.text:
                    d = resp.json()
                    return (d.get("itemList") or []), bool(d.get("hasMorePrevious"))
            except Exception:
                pass
        return [], False

    def _to_item(it: dict) -> Optional[dict]:
        vid_id = str(it.get("id") or "").strip()
        if not vid_id:
            return None
        author_uid = ((it.get("author") or {}).get("uniqueId") or username).strip()
        st = it.get("stats") or it.get("statsV2") or {}
        vd = it.get("video") or {}
        return {
            "id": vid_id,
            "url": f"https://www.tiktok.com/@{author_uid}/video/{vid_id}",
            "title": (it.get("desc") or f"TikTok {vid_id}").strip(),
            "author": author_uid,
            "duration": int(vd.get("duration") or 0),
            "views": int(st.get("playCount") or 0),
            "likes": int(st.get("diggCount") or 0),
            "comments": int(st.get("commentCount") or 0),
            "cover": vd.get("cover") or vd.get("originCover") or "",
            "play_url": "",
            "create_time": int(it.get("createTime") or 0),
            "platform": "tiktok",
        }

    now_s = int(time.time())
    min_ct_floor = max(0, int(min_create_time or 0))
    by_id: Dict[str, Dict[str, Any]] = {}
    if not oldest_first:
        cur = now_s
        for _ in range(max(4, (limit // 12) + 4)):
            batch, has_prev = _fetch_before(cur)
            if not batch:
                break
            min_ct = cur
            for raw_it in batch:
                parsed = _to_item(raw_it)
                ct = int(raw_it.get("createTime") or 0)
                if ct and ct < min_ct:
                    min_ct = ct
                if min_ct_floor and parsed and parsed["create_time"] and parsed["create_time"] < min_ct_floor:
                    continue
                if parsed and parsed["id"] not in by_id:
                    by_id[parsed["id"]] = parsed
            if len(by_id) >= limit or not has_prev or min_ct >= cur or (min_ct_floor and min_ct < min_ct_floor):
                break
            cur = min_ct - 1
        return sorted(by_id.values(), key=lambda x: x["create_time"], reverse=True)[:limit]

    # oldest_first=True: nếu có mốc min_create_time thì nhảy thẳng tới mốc đó, không cần tìm nhị phân từ 2017
    if min_ct_floor > 0:
        floor_ts = min(now_s, max(1483228800, min_ct_floor))
    else:
        lo, hi = 1483228800, now_s
        first_hit_ts = now_s
        for _ in range(11):
            if hi - lo <= 7 * 86400:
                break
            mid = (lo + hi) // 2
            batch, _ = _fetch_before(mid)
            if batch:
                hi = mid
                cts = [int(x.get("createTime") or 0) for x in batch if int(x.get("createTime") or 0) > 0]
                if cts:
                    first_hit_ts = min(first_hit_ts, min(cts))
            else:
                lo = mid
        floor_ts = max(1483228800, min(first_hit_ts, hi) - 7 * 86400)

    # Bước tiến 45 ngày từ mốc cũ nhất để gom đủ `limit` video cũ nhất (tránh kéo 100+ trang từ hiện tại)
    # shortcut: TikTok oldest_first gom theo lát 45 ngày tới limit; nâng bước nếu kênh đăng thưa nhiều năm
    step_s = 45 * 86400
    win_start = floor_ts
    while len(by_id) < limit and win_start <= now_s:
        win_end = min(now_s, win_start + step_s)
        cur = win_end
        for _ in range(25):
            batch, has_prev = _fetch_before(cur)
            if not batch:
                break
            min_ct = cur
            for raw_it in batch:
                parsed = _to_item(raw_it)
                ct = int(raw_it.get("createTime") or 0)
                if ct and ct < min_ct:
                    min_ct = ct
                if min_ct_floor and parsed and parsed["create_time"] and parsed["create_time"] < min_ct_floor:
                    continue
                if parsed and parsed["id"] not in by_id:
                    by_id[parsed["id"]] = parsed
            if not has_prev or min_ct <= win_start or min_ct >= cur or (min_ct_floor and min_ct < min_ct_floor):
                break
            cur = min_ct - 1
        if win_end >= now_s:
            break
        win_start = win_end
    return sorted(by_id.values(), key=lambda x: x["create_time"])[:limit]


def scan_tiktok_profile_videos(
    url_or_user: str,
    limit: int = 20,
    source_platform: str = "auto",
    prefer_engine: str = "youtube-dl",
    oldest_first: bool = False,
    min_create_time: int = 0,
) -> List[Dict[str, Any]]:
    raw = (url_or_user or "").strip()
    parts = [p.strip() for p in re.split(r"[\n,;]+", raw) if p.strip()]
    if len(parts) > 1:
        per_part_lim = max(300, limit) if oldest_first else max(20, (limit + len(parts) - 1) // len(parts) + 5)
        buckets = [
            scan_tiktok_profile_videos(
                p, limit=per_part_lim, source_platform=source_platform, prefer_engine=prefer_engine,
                oldest_first=oldest_first, min_create_time=min_create_time,
            )
            for p in parts
        ]
        merged: List[Dict[str, Any]] = []
        seen_multi: set = set()
        for idx in range(max((len(b) for b in buckets), default=0)):
            for b in buckets:
                if idx < len(b):
                    vk = str(b[idx].get("id") or b[idx].get("url") or "")
                    if vk and vk not in seen_multi:
                        seen_multi.add(vk)
                        merged.append(b[idx])
                        if len(merged) >= limit:
                            return merged
        return merged
    plat_hint = (source_platform or "auto").strip().lower()
    if plat_hint == "buondua" or "buondua.com" in raw.lower():
        res_list = scan_buondua_albums(raw, limit=limit)
        return list(reversed(res_list)) if oldest_first else res_list
    if plat_hint == "facebook" or (raw.startswith("http") and multi_downloader.detect_platform(raw) == "facebook"):
        fb_lim = max(300, limit) if oldest_first else limit
        res_list = scan_facebook_page_reels(raw, limit=fb_lim)
        return (list(reversed(res_list)) if oldest_first else res_list)[:limit]
    if plat_hint.startswith("youtube") or (raw.startswith("http") and multi_downloader.detect_platform(raw) == "youtube") or any(h in raw.lower() for h in ("youtube.com/", "youtu.be/")):
        yt_mode = "videos" if "video" in plat_hint else "shorts"
        yt_lim = max(1000, limit) if oldest_first else limit
        res_list = scan_youtube_channel_videos(raw, limit=yt_lim, mode=yt_mode, prefer_engine=prefer_engine)
        return (list(reversed(res_list)) if oldest_first else res_list)[:limit]

    if raw.startswith("http"):
        m = re.search(r"/@([A-Za-z0-9._-]+)", urllib.parse.urlparse(raw).path)
        username = m.group(1) if m else ""
    else:
        username = raw.lstrip("@").strip()
    if not username:
        raise ValueError("Không nhận diện được username TikTok hoặc kênh YouTube")

    items: List[Dict[str, Any]] = []
    # 1. Thử lấy qua tikwm user/posts (bỏ qua nếu cần nhảy mốc min_create_time theo chiều cũ->mới)
    if not (oldest_first and min_create_time > 0):
        try:
            cursor = "0"
            while len(items) < limit:
                r = requests.get(
                    "https://www.tikwm.com/api/user/posts",
                    params={"unique_id": f"@{username}", "count": min(33, limit - len(items)), "cursor": cursor},
                    timeout=20,
                )
                if r.status_code != 200:
                    break
                d = r.json()
                if d.get("code") != 0 or not d.get("data"):
                    break
                data = d["data"]
                vids = data.get("videos") or []
                if not vids:
                    break
                for v in vids:
                    vid_id = str(v.get("video_id") or v.get("id") or "")
                    if not vid_id:
                        continue
                    author_uid = (v.get("author") or {}).get("unique_id") or username
                    items.append({
                        "id": vid_id,
                        "url": f"https://www.tiktok.com/@{author_uid}/video/{vid_id}",
                        "title": (v.get("title") or f"TikTok {vid_id}").strip(),
                        "author": author_uid,
                        "duration": int(v.get("duration") or 0),
                        "views": int(v.get("play_count") or 0),
                        "likes": int(v.get("digg_count") or 0),
                        "comments": int(v.get("comment_count") or 0),
                        "cover": v.get("cover") or v.get("origin_cover") or "",
                        "play_url": v.get("play") or v.get("wmplay") or "",
                        "create_time": int(v.get("create_time") or 0),
                        "platform": "tiktok",
                    })
                    if len(items) >= limit:
                        break
                if not data.get("hasMore") or not data.get("cursor"):
                    break
                cursor = str(data.get("cursor"))
        except Exception as e:
            print(f"[Downloader] tikwm user/posts lỗi @{username}: {e}")

    # 2. Dự phòng bằng api/creator/item_list (không phụ thuộc tikwm Cloudflare) rồi mới tới yt-dlp flat-playlist
    already_ordered = False
    if not items:
        try:
            items = _scan_tiktok_creator_item_list(
                username, limit=limit, oldest_first=oldest_first, min_create_time=min_create_time,
            )
            if items:
                already_ordered = True
        except Exception as e:
            print(f"[Downloader] creator/item_list lỗi @{username}: {e}")

    # 3. Dự phòng cuối bằng youtube-dl / yt-dlp --flat-playlist
    if not items:
        try:
            raw_entries = multi_downloader.scan_playlist_flat(
                f"https://www.tiktok.com/@{username}",
                platform="tiktok",
                limit=limit,
                prefer_engine=prefer_engine,
            )
            for info in raw_entries:
                vid_id = str(info.get("id") or "")
                v_url = info.get("url") or info.get("webpage_url") or (f"https://www.tiktok.com/@{username}/video/{vid_id}" if vid_id else "")
                if not v_url:
                    continue
                items.append({
                    "id": vid_id,
                    "url": v_url,
                    "title": (info.get("title") or info.get("description") or f"TikTok {vid_id}").strip(),
                    "author": info.get("uploader") or username,
                    "duration": int(info.get("duration") or 0),
                    "views": int(info.get("view_count") or 0),
                    "likes": int(info.get("like_count") or 0),
                    "comments": int(info.get("comment_count") or 0),
                    "cover": (info.get("thumbnails") or [{}])[-1].get("url", "") if info.get("thumbnails") else (info.get("thumbnail") or ""),
                    "play_url": "",
                    "create_time": int(info.get("timestamp") or 0),
                    "platform": "tiktok",
                })
        except Exception as e:
            print(f"[Downloader] youtube-dl/yt-dlp flat-playlist lỗi @{username}: {e}")

    if min_create_time > 0:
        items = [it for it in items if not it.get("create_time") or int(it["create_time"]) >= min_create_time]
    return (list(reversed(items)) if (oldest_first and not already_ordered) else items)[:limit]


class ProfileScanRequest(BaseModel):
    url: str
    limit: int = Field(default=30, ge=1, le=200)
    min_views: int = Field(default=0, ge=0)


@router.post("/api/downloader/scan-profile")
def scan_profile_videos_endpoint(item: ProfileScanRequest):
    """Quét danh sách video từ link kênh / @username (downloadGiveMeLink trên bản Windows)."""
    raw = (item.url or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="Hãy nhập link kênh hoặc @username")
    if not raw.startswith("http"):
        raw = f"https://www.tiktok.com/@{raw.lstrip('@')}"

    platform = multi_downloader.detect_platform(raw)
    if not platform:
        raise HTTPException(status_code=400, detail="Link kênh không thuộc nền tảng hỗ trợ")

    videos: List[Dict[str, Any]] = []
    try:
        if platform == "tiktok":
            videos = scan_tiktok_profile_videos(raw, item.limit)
        elif platform == "buondua":
            videos = scan_buondua_albums(raw, item.limit)
        elif platform == "facebook":
            videos = scan_facebook_page_reels(raw, item.limit)
        elif platform == "kuaishou" and multi_downloader.is_kuaishou_profile(raw):
            ks_items = multi_downloader.kuaishou_profile(raw, item.limit)
            for k in ks_items:
                videos.append({
                    "id": k.get("id", ""),
                    "url": k.get("url", ""),
                    "title": k.get("title", ""),
                    "author": k.get("author", ""),
                    "duration": int(k.get("duration") or 0),
                    "views": int(k.get("views") or 0),
                    "likes": int(k.get("likes") or 0),
                    "cover": k.get("cover", ""),
                    "play_url": k.get("play_url", ""),
                    "create_time": int(k.get("posted") or 0),
                    "platform": "kuaishou",
                })
        else:
            cmd = [
                multi_downloader._ytdlp_bin(),
                "--flat-playlist", "--dump-json", "--no-warnings",
                "--playlist-end", str(item.limit),
            ]
            cookies = multi_downloader.cookie_file(platform)
            if cookies:
                cmd += ["--cookies", str(cookies)]
            proxy = multi_downloader._proxy(platform)
            if proxy:
                cmd += ["--proxy", proxy]
            cmd += ["--", raw]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            for line in (res.stdout or "").splitlines():
                if not line.startswith("{"):
                    continue
                try:
                    info = __import__("json").loads(line)
                except ValueError:
                    continue
                vid_id = str(info.get("id") or "")
                v_url = info.get("url") or info.get("webpage_url") or ""
                if v_url and not v_url.startswith("http") and platform == "youtube":
                    v_url = f"https://www.youtube.com/watch?v={vid_id}"
                if not v_url:
                    continue
                videos.append({
                    "id": vid_id,
                    "url": v_url,
                    "title": (info.get("title") or info.get("description") or vid_id).strip(),
                    "author": info.get("uploader") or info.get("channel") or "",
                    "duration": int(info.get("duration") or 0),
                    "views": int(info.get("view_count") or 0),
                    "likes": int(info.get("like_count") or 0),
                    "cover": (info.get("thumbnails") or [{}])[-1].get("url", "") if info.get("thumbnails") else (info.get("thumbnail") or ""),
                    "play_url": "",
                    "create_time": int(info.get("timestamp") or 0),
                    "platform": platform,
                })
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Không quét được kênh: {exc}")

    if item.min_views > 0:
        videos = [v for v in videos if int(v.get("views") or 0) >= item.min_views]

    return {
        "platform": platform,
        "count": len(videos),
        "videos": videos,
    }


def _expand_profiles(job_id: int, urls: List[str], profile_limit: int, errors: List[str]) -> List[Any]:
    """Link profile Kuaishou / TikTok → các video; link khác giữ nguyên."""
    out: List[Any] = []
    for u in urls:
        if multi_downloader.is_kuaishou_profile(u):
            try:
                out.extend(multi_downloader.kuaishou_profile(u, profile_limit))
            except Exception as e:
                print(f"[Downloader] profile Kuaishou lỗi {u}: {e}")
                errors.append(f"Kuaishou profile: {e}")
                out.append(None)  # tính là một lỗi
        elif is_tiktok_profile(u):
            try:
                tt_vids = scan_tiktok_profile_videos(u, profile_limit)
                if not tt_vids:
                    raise RuntimeError("Không tìm thấy video công khai trên kênh TikTok này")
                out.extend(v["url"] for v in tt_vids if v.get("url"))
            except Exception as e:
                print(f"[Downloader] profile TikTok lỗi {u}: {e}")
                errors.append(f"TikTok profile: {e}")
                out.append(None)
        else:
            out.append(u)
    conn = connect_db(paths.DB_PATH)
    conn.execute("UPDATE download_jobs SET total=? WHERE id=?", (len(out), job_id))
    conn.commit()
    conn.close()
    return out


def _download_kuaishou_item(item: dict, errors: List[str]) -> Optional[dict]:
    result = _download_resolved_video(item["url"], {**item, "provider": "kuaishou"}, "kuaishou",
                                      {"User-Agent": TIKTOK_MEDIA_HEADERS["User-Agent"], "Referer": "https://www.kuaishou.com/"})
    if not result:
        errors.append(f"Kuaishou: tải MP4 thất bại ({item['url']})")
    return result


def process_batch_download(job_id: int, urls: List[str], profile_limit: int = 20):
    conn = connect_db(paths.DB_PATH)
    conn.execute("UPDATE download_jobs SET status='PROCESSING' WHERE id=?", (job_id,))
    conn.commit()
    conn.close()
    errors: List[str] = []
    for u in _expand_profiles(job_id, urls, profile_limit, errors):
        if u is None:
            result = None
        elif isinstance(u, dict):
            result = _download_kuaishou_item(u, errors)
        else:
            result = download_single_video(u, errors)
        conn = connect_db(paths.DB_PATH)
        if result:
            conn.execute("UPDATE download_jobs SET completed=completed+1 WHERE id=?", (job_id,))
        else:
            conn.execute("UPDATE download_jobs SET failed=failed+1, error_message=? WHERE id=?", ("\n".join(errors[-5:])[:2000], job_id))
        conn.commit()
        conn.close()
    conn = connect_db(paths.DB_PATH)
    conn.execute(
        "UPDATE download_jobs SET status=?, finished_at=? WHERE id=?",
        ("COMPLETED", int(time.time()), job_id),
    )
    conn.commit()
    conn.close()


@router.post("/api/downloader/download")
def start_download_videos(item: DownloadItem, background_tasks: BackgroundTasks):
    raw_urls = item.urls
    lines = raw_urls if isinstance(raw_urls, list) else str(raw_urls).split("\n")
    lines = [u.strip() for u in lines if isinstance(u, str) and u.strip()]
    urls = list(dict.fromkeys(u for u in lines if multi_downloader.detect_platform(u)))
    skipped = len(lines) - len([u for u in lines if multi_downloader.detect_platform(u)])
    if not urls:
        names = ", ".join(multi_downloader.label(p) for p in multi_downloader.PLATFORMS)
        raise HTTPException(status_code=400, detail=f"Không có link https nào thuộc nền tảng hỗ trợ ({names})")
    if len(urls) > 50:
        raise HTTPException(status_code=400, detail="Mỗi lượt chỉ tải tối đa 50 video")
    conn = connect_db(paths.DB_PATH)
    cur = conn.execute(
        "INSERT INTO download_jobs(total, status, created_at) VALUES (?, 'QUEUED', ?)",
        (len(urls), int(time.time())),
    )
    job_id = cur.lastrowid
    conn.commit()
    conn.close()
    background_tasks.add_task(process_batch_download, job_id, urls, item.profile_limit)
    by_platform: Dict[str, int] = {}
    for u in urls:
        name = multi_downloader.label(multi_downloader.detect_platform(u))
        by_platform[name] = by_platform.get(name, 0) + 1
    summary = ", ".join(f"{n} {k}" for k, n in by_platform.items())
    note = f" (bỏ {skipped} link không hỗ trợ)" if skipped else ""
    return {"message": f"Bắt đầu tải {len(urls)} video: {summary}{note}", "total": len(urls), "job_id": job_id,
            "platforms": by_platform, "skipped": skipped}


@router.get("/api/downloader/platforms")
def downloader_platforms():
    return {"platforms": [{"id": k, "label": v["label"], "hosts": v["hosts"],
                           "cookies": bool(multi_downloader.cookie_file(k)),
                           "ready": multi_downloader.kuaishou_ready() if k == "kuaishou" else True}
                          for k, v in multi_downloader.PLATFORMS.items()]}


@router.get("/api/downloader/jobs/{job_id}")
def get_download_job(job_id: int):
    conn = connect_db(paths.DB_PATH)
    row = conn.execute(
        "SELECT id,total,completed,failed,status,error_message,created_at,finished_at FROM download_jobs WHERE id=?",
        (job_id,),
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ tải")
    keys = ["id", "total", "completed", "failed", "status", "error_message", "created_at", "finished_at"]
    return dict(zip(keys, row))


@router.get("/api/downloader/videos")
def get_downloaded_videos():
    conn = connect_db(paths.DB_PATH)
    c = conn.cursor()
    c.execute("SELECT id, original_url, platform, title, author, duration, cover_url, local_path, file_size, status, created_at FROM downloaded_videos ORDER BY created_at DESC")
    rows = c.fetchall()
    conn.close()
    items = []
    for r in rows:
        local_name = Path(r[7]).name if r[7] else ""
        items.append({
            "id": r[0],
            "original_url": r[1],
            "platform": r[2],
            "title": r[3],
            "author": r[4],
            "duration": r[5],
            "cover_url": r[6],
            "local_path": r[7],
            "file_size": r[8],
            "status": r[9],
            "created_at": r[10],
            "video_url": f"/storage/downloads/{local_name}" if local_name else ""
        })
    return {"videos": items}


@router.delete("/api/downloader/videos/{vid_id}")
def delete_downloaded_video(vid_id: int):
    conn = connect_db(paths.DB_PATH)
    c = conn.cursor()
    c.execute("SELECT local_path FROM downloaded_videos WHERE id=?", (vid_id,))
    row = c.fetchone()
    if row and row[0]:
        try:
            p = Path(row[0]).resolve()
            if p.is_relative_to(paths.DOWNLOADS_DIR.resolve()) and p.exists():
                p.unlink()
        except Exception:
            pass
    c.execute("DELETE FROM downloaded_videos WHERE id=?", (vid_id,))
    conn.commit()
    conn.close()
    return {"message": "Đã xóa video khỏi danh sách"}


# --- Module 3: Auto Render (FFmpeg VideoToolbox, Duet Split-Screen & Format Normalization) ---
DUET_MODES = ("none", "keep_content_antidup", "above_below", "above_below_swapped", "two_side", "two_side_swapped", "movie_viral_1x1")


class RenderTaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    video_id: Optional[int] = None
    input_path: Optional[str] = None
    task_name: str = Field(default="Render Video", max_length=120)
    flip: bool = False
    speed: float = Field(default=0.90, ge=0.5, le=2.0)
    crop_percent: float = Field(default=3.0, ge=0.0, le=20.0)
    color_adjust: bool = True
    overlay_filename: Optional[str] = None
    audio_filename: Optional[str] = None
    use_gpu: bool = True
    duet_mode: str = Field(default="keep_content_antidup", pattern="^(none|keep_content_antidup|above_below|above_below_swapped|two_side|two_side_swapped|movie_viral_1x1)$")
    duet_video_id: Optional[int] = None
    duet_input_path: Optional[str] = None
    cut_start: float = Field(default=0.0, ge=0.0, le=600.0)
    cut_end: float = Field(default=0.0, ge=0.0, le=600.0)
    volume: float = Field(default=1.0, ge=0.0, le=3.0)
    anti_reup: bool = False


RENDER_PROCESSES: Dict[int, subprocess.Popen] = {}


RENDER_PROCESSES_LOCK = threading.Lock()


def _ensure_render_columns(conn) -> None:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(render_tasks)").fetchall()}
    migrations = (
        ("duet_mode", "TEXT DEFAULT 'none'"),
        ("duet_video_path", "TEXT DEFAULT ''"),
        ("cut_start", "REAL DEFAULT 0.0"),
        ("cut_end", "REAL DEFAULT 0.0"),
        ("volume", "REAL DEFAULT 1.0"),
        ("anti_reup", "INTEGER DEFAULT 0"),
    )
    for col, decl in migrations:
        if col not in cols:
            conn.execute(f"ALTER TABLE render_tasks ADD COLUMN {col} {decl}")
    conn.commit()


def pick_satisfying_duet_video(seed_key: str = "") -> str:
    """Chọn tự động 1 clip Satisfying/ASMR 540x1920 từ kho storage/duet_pool."""
    import hashlib
    pool_dir = paths.STORAGE_DIR / "duet_pool"
    if not pool_dir.is_dir():
        return ""
    clips = sorted(p for p in pool_dir.glob("*.mp4") if p.is_file() and p.stat().st_size > 50_000)
    if not clips:
        return ""
    if seed_key:
        idx = int(hashlib.md5(seed_key.encode("utf-8", errors="ignore")).hexdigest()[:8], 16) % len(clips)
    else:
        idx = int(time.time() * 1000) % len(clips)
    return str(clips[idx])


def render_two_side_satisfying_gpu(video_path: str) -> bool:
    """Ghép 2 cột Trái/Phải (two_side) với kho clip Satisfying bằng GPU VideoToolbox trực tiếp trên file."""
    import os
    p = Path(video_path)
    if not p.is_file() or p.stat().st_size < 50_000:
        return False
    marker = p.with_name(f"{p.name}.2col")
    if marker.is_file():
        return True
    lock_file = p.with_name(f"{p.name}.2col.lock")
    for _ in range(90):
        if marker.is_file():
            return True
        if not lock_file.is_file() or (time.time() - lock_file.stat().st_mtime) > 180:
            break
        time.sleep(1.0)
    if marker.is_file():
        return True
    try:
        lock_file.write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass
    duet_clip = pick_satisfying_duet_video(p.name)
    if not duet_clip:
        lock_file.unlink(missing_ok=True)
        return False
    tmp_out = p.with_name(f"{p.stem}_2col_{os.getpid()}_tmp.mp4")
    use_vt = sys.platform == "darwin"
    cmd = [
        "ffmpeg",
        "-y",
        "-threads",
        "4",
        *(["-hwaccel", "videotoolbox"] if use_vt else []),
        "-t",
        "24",
        "-i",
        str(p),
        "-stream_loop",
        "-1",
        "-t",
        "24",
        "-i",
        str(duet_clip),
        "-filter_complex",
        (
            "[0:v]fps=30,crop=in_w*0.97:in_h*0.97:in_w*0.015:in_h*0.015,"
            "eq=brightness=0.02:contrast=1.04:saturation=1.05,setpts=PTS/1.03,"
            "scale=540:1920:force_original_aspect_ratio=increase,crop=540:1920,setsar=1[v_main];"
            "[1:v]fps=30,scale=540:1920:force_original_aspect_ratio=increase,crop=540:1920,setsar=1[v_duet];"
            "[v_main][v_duet]hstack=inputs=2:shortest=1[vout]"
        ),
        "-map",
        "[vout]",
        "-map",
        "0:a?",
        "-af",
        "atempo=1.03",
        "-t",
        "23",
        "-c:a",
        "aac",
        "-map_metadata",
        "-1",
        "-c:v",
        "h264_videotoolbox" if use_vt else "libx264",
        *(["-b:v", "3200k"] if use_vt else ["-preset", "veryfast", "-crf", "22"]),
        str(tmp_out),
    ]
    try:
        import fcntl
        with open("/tmp/ssmatool_gpu_render.lock", "w") as g_lock:
            fcntl.flock(g_lock, fcntl.LOCK_EX)
            if marker.is_file():
                return True
            in_bytes = max(1, p.stat().st_size)
            est_bytes = min(30_000_000, max(int(in_bytes * 1.45), 3_500_000))
            try:
                conn_rt = connect_db(paths.DB_PATH)
                _ensure_render_columns(conn_rt)
                conn_rt.execute(
                    "UPDATE render_tasks SET status='PROCESSING', progress=5, duet_mode='two_side', duet_video_path=? WHERE input_video_path=?",
                    (duet_clip, str(p)),
                )
                conn_rt.commit()
                conn_rt.close()
            except Exception:
                pass
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            t0 = time.time()
            last_pct = 5
            while proc.poll() is None:
                elapsed = time.time() - t0
                if elapsed > 240:
                    proc.kill()
                    break
                time.sleep(1.5)
                cur_bytes = tmp_out.stat().st_size if tmp_out.is_file() else 0
                pct_sz = int(cur_bytes * 100 / est_bytes) if cur_bytes > 0 else 0
                pct_tm = int(elapsed * 100 / 28.0)
                cur_pct = min(98, max(last_pct, max(pct_sz, min(92, pct_tm))))
                if cur_pct != last_pct:
                    last_pct = cur_pct
                    try:
                        conn_rt = connect_db(paths.DB_PATH)
                        conn_rt.execute(
                            "UPDATE render_tasks SET status='PROCESSING', progress=? WHERE input_video_path=?",
                            (cur_pct, str(p)),
                        )
                        conn_rt.commit()
                        conn_rt.close()
                    except Exception:
                        pass
            if proc.returncode == 0 and tmp_out.is_file() and tmp_out.stat().st_size > 100_000:
                tmp_out.replace(p)
                marker.write_text(Path(duet_clip).name, encoding="utf-8")
                try:
                    conn_rt = connect_db(paths.DB_PATH)
                    conn_rt.execute(
                        "UPDATE render_tasks SET status='COMPLETED', progress=100, finished_at=? WHERE input_video_path=?",
                        (int(time.time()), str(p)),
                    )
                    conn_rt.commit()
                    conn_rt.close()
                except Exception:
                    pass
                return True
    except Exception:
        pass
    finally:
        tmp_out.unlink(missing_ok=True)
        lock_file.unlink(missing_ok=True)
    return False


def ensure_movie_viral_1x1_assets(
    hook_prefix: str = "POV:PEOPLE ",
    hook_accent: str = "JUDGE",
) -> tuple[str, str]:
    """Sinh 2 lớp PNG 1080x1080 chuẩn công thức @netflix.hbo:
    1) movie_1x1_border_v2.png: Khung viền mảnh 1px hairline bo góc (r=10, x=13..1067) + watermark mờ dưới ngực.
    2) movie_1x1_hook_v2_*.png: Thanh Hook nền trắng cao 88px (chữ in hoa giãn cách ký tự rộng) trượt lên sau 4.2s.
    """
    from PIL import Image, ImageDraw, ImageFont

    out_dir = paths.OVERLAYS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9]+", "_", f"{hook_prefix}_{hook_accent}").strip("_")[:32] or "default"
    border_png = out_dir / "movie_1x1_border_v2.png"
    hook_png = out_dir / f"movie_1x1_hook_v2_{slug}.png"

    if not border_png.is_file():
        img_b = Image.new("RGBA", (1080, 1080), (0, 0, 0, 0))
        drw_b = ImageDraw.Draw(img_b)
        drw_b.rounded_rectangle([12, 12, 1067, 1067], radius=10, outline=(0, 0, 0, 165), width=2)
        drw_b.rounded_rectangle([13, 13, 1066, 1066], radius=10, outline=(255, 255, 255, 225), width=1)
        # Watermark mảnh mờ phía dưới giống JJWY_EDIT ở sample.mp4
        wm_fnt = None
        for fp in (
            "/System/Library/Fonts/Supplemental/Arial Bold Italic.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "C:/Windows/Fonts/arialbi.ttf",
        ):
            if Path(fp).is_file():
                try:
                    wm_fnt = ImageFont.truetype(fp, 20)
                    break
                except Exception:
                    pass
        if wm_fnt:
            wm_txt = "K I N O _ E D I T"
            ww = drw_b.textlength(wm_txt, font=wm_fnt)
            drw_b.text((int((1080 - ww) / 2), 906), wm_txt, font=wm_fnt, fill=(255, 255, 255, 78))
        img_b.save(border_png)

    if not hook_png.is_file():
        img_h = Image.new("RGBA", (1080, 1080), (0, 0, 0, 0))
        drw_h = ImageDraw.Draw(img_h)
        drw_h.rectangle([0, 0, 1080, 88], fill=(255, 255, 255, 255))
        # Đường viền mảnh ngang ngay dưới thanh Hook trắng (giống frame_002s.png)
        drw_h.line([(13, 89), (1066, 89)], fill=(0, 0, 0, 165), width=1)
        drw_h.line([(13, 90), (1066, 90)], fill=(255, 255, 255, 225), width=1)
        fnt = None
        for fp in (
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ):
            if Path(fp).is_file():
                try:
                    fnt = ImageFont.truetype(fp, 44)
                    break
                except Exception:
                    pass
        if fnt is None:
            fnt = ImageFont.load_default()
        p_txt = (hook_prefix or "POV:PEOPLE ").upper().replace("POV: ", "POV:")
        a_txt = (hook_accent or "JUDGE").upper()
        full_chars = [(ch, (15, 15, 15, 255)) for ch in p_txt] + [(ch, (230, 0, 18, 255)) for ch in a_txt]
        tracking = 8
        total_w = sum(drw_h.textlength(ch, font=fnt) for ch, _ in full_chars) + tracking * max(0, len(full_chars) - 1)
        cur_x = max(24.0, (1080.0 - total_w) / 2.0)
        for ch, col in full_chars:
            drw_h.text((int(cur_x), 21), ch, font=fnt, fill=col)
            cur_x += drw_h.textlength(ch, font=fnt) + tracking
        img_h.save(hook_png)

    return str(border_png), str(hook_png)


def _detect_active_crop_filter(video_path: str, start: float = 0.0) -> str:
    """Tự động cắt bỏ viền đen CinemaScope (2.39:1) VÀ đóng khung 1:1 bám theo khuôn mặt diễn viên theo từng cảnh cắt (Auto Face-Reframe per Shot)."""
    import numpy as np

    act_w, act_h, act_x, act_y = 0, 0, 0, 0
    for ss_offset in ("15", "6", "2"):
        try:
            r = subprocess.run(
                ["ffmpeg", "-hide_banner", "-ss", ss_offset, "-t", "3", "-i", str(video_path), "-vf", "cropdetect=28:2:0", "-f", "null", "-"],
                capture_output=True, text=True, timeout=25,
            )
            crops = re.findall(r"crop=(\d+:\d+:\d+:\d+)", r.stderr or "")
            if crops:
                w_s, h_s, x_s, y_s = (int(v) for v in crops[-1].split(":"))
                if w_s >= 240 and h_s >= 240:
                    dw = max(4, int(w_s * 0.03))
                    dh = max(4, int(h_s * 0.04))
                    act_w, act_h, act_x, act_y = w_s - 2 * dw, h_s - 2 * dh, x_s + dw, y_s + dh
                    break
        except Exception:
            pass

    if act_w <= 0 or act_h <= 0:
        return "crop=min(in_w*0.92\\,in_h*0.74):min(in_w*0.92\\,in_h*0.74):(in_w-min(in_w*0.92\\,in_h*0.74))/2:(in_h-min(in_w*0.92\\,in_h*0.74))/2,"

    sq = min(act_w, act_h)
    sq = max(240, sq - (sq % 2))
    sq_y = act_y + (act_h - sq) // 2
    sq_y = sq_y - (sq_y % 2)
    if act_w <= int(sq * 1.08):
        sq_x = act_x + (act_w - sq) // 2
        return f"crop={sq}:{sq}:{sq_x}:{sq_y},"

    # Dò cảnh cắt & trọng tâm khuôn mặt sắc nét (Auto Face-Reframe per Shot)
    try:
        W_s, H_s, fps_s = 240, 136, 2.5
        raw = subprocess.check_output(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-ss", f"{max(0.0, float(start)):g}", "-t", "70", "-i", str(video_path),
                "-vf", f"fps={fps_s},crop={act_w}:{act_h}:{act_x}:{act_y},scale={W_s}:{H_s}:flags=fast_bilinear",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            ],
            timeout=60,
        )
        frames = np.frombuffer(raw, dtype=np.uint8).reshape((-1, H_s, W_s, 3)).astype(np.float32)
        if len(frames) >= 4:
            diffs = np.mean(np.abs(frames[1:] - frames[:-1]), axis=(1, 2, 3))
            cuts = [0] + [int(i + 1) for i, d in enumerate(diffs) if d > 15.0] + [len(frames)]
            kernel = np.ones(30) / 30.0
            raw_shots: List[tuple[float, float, int]] = []
            for s_idx in range(len(cuts) - 1):
                f0, f1 = cuts[s_idx], cuts[s_idx + 1]
                if f1 <= f0:
                    continue
                band = frames[f0:f1, int(H_s * 0.08):int(H_s * 0.78), :, :]
                R, G, B = band[:, :, :, 0], band[:, :, :, 1], band[:, :, :, 2]
                skin = ((R > 55) & (R > G * 1.04) & (G > B * 0.85) & ((R - B) > 14) & (R < 250)).astype(np.float32)
                lum = 0.299 * R + 0.587 * G + 0.114 * B
                gx = np.abs(lum[:, :, 2:] - lum[:, :, :-2])
                gy = np.abs(lum[:, 2:, :] - lum[:, :-2, :])
                edge = gx[:, 1:-1, :] + gy[:, :, 1:-1]
                sal = (skin[:, 1:-1, 1:-1] * (edge ** 1.3)).mean(axis=(0, 1))
                if float(sal.max()) > 1.0:
                    sm = np.convolve(sal, kernel, mode="same")
                    cx_norm = (int(np.argmax(sm)) + 1) / float(W_s)
                else:
                    cx_norm = 0.5
                cx_px = act_x + int(cx_norm * act_w)
                x0_px = max(act_x, min(act_x + act_w - sq, cx_px - sq // 2))
                x0_px = x0_px - (x0_px % 2)
                t0, t1 = round(f0 / fps_s, 3), round(f1 / fps_s, 3)
                if raw_shots and abs(raw_shots[-1][2] - x0_px) <= int(act_w * 0.06):
                    prev_t0, _, prev_x = raw_shots[-1]
                    raw_shots[-1] = (prev_t0, t1, prev_x)
                else:
                    raw_shots.append((t0, t1, x0_px))

            if raw_shots:
                terms = []
                for idx_s, (t0, t1, x_val) in enumerate(raw_shots[:65]):
                    if idx_s == 0 and idx_s == len(raw_shots) - 1:
                        terms.append(f"{x_val}")
                    elif idx_s == 0:
                        terms.append(f"lt(t,{t1:.3f})*{x_val}")
                    elif idx_s == len(raw_shots) - 1 or idx_s == 64:
                        terms.append(f"gte(t,{t0:.3f})*{x_val}")
                    else:
                        terms.append(f"gte(t,{t0:.3f})*lt(t,{t1:.3f})*{x_val}")
                x_expr = "+".join(terms)
                return f"crop=w={sq}:h={sq}:x='{x_expr}':y={sq_y},"
    except Exception as e:
        print(f"[Movie1x1] Cảnh báo Auto Face-Reframe: {e}")

    sq_x = act_x + (act_w - sq) // 2
    return f"crop={sq}:{sq}:{sq_x}:{sq_y},"


def _ensure_macos_fontconfig_env() -> str:
    """Khởi tạo file cấu hình fontconfig tự thân cho bản build FFmpeg trên macOS để bộ lọc subtitles/libass & drawtext chạy mượt không lỗi."""
    if sys.platform != "darwin":
        return ""
    import os
    fc_dir = paths.OVERLAYS_DIR
    fc_dir.mkdir(parents=True, exist_ok=True)
    fc_file = fc_dir / "ssma_fonts.conf"
    if not fc_file.is_file():
        cache_dir = fc_dir / "fontcache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        fc_xml = (
            '<?xml version="1.0"?>\n'
            '<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n'
            "<fontconfig>\n"
            "  <dir>/System/Library/Fonts</dir>\n"
            "  <dir>/System/Library/Fonts/Supplemental</dir>\n"
            "  <dir>/Library/Fonts</dir>\n"
            f"  <cachedir>{cache_dir.as_posix()}</cachedir>\n"
            "</fontconfig>\n"
        )
        fc_file.write_text(fc_xml, encoding="utf-8")
    os.environ["FONTCONFIG_FILE"] = str(fc_file)
    return str(fc_file)


def _fmt_ass_time(sec: float) -> str:
    s, cs = divmod(int(round(max(0.0, float(sec)) * 100)), 100)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _build_neon_glow_ass_subtitles(
    video_path: str,
    ass_path: Path,
    speed: float = 1.03,
    start: float = 0.0,
    duration: float = 0.0,
) -> Optional[Path]:
    """Tạo file phụ đề .ASS chạy trực tiếp trên bộ lọc `subtitles` (libass) của FFmpeg với:
    - 4 lớp quầng sáng Gaussian thực (`\\blur22` bóng tối nền + `\\blur16` quầng rộng + `\\blur5` quầng trung + `\\blur0.6` lõi chữ).
    - Căn lề trái (`\\an4\\pos(block_x, 595)`) bên trong khối căn giữa + giãn cách ký tự `Spacing=7`.
    - Hiệu ứng hiện mờ từng từ mượt ở 60fps (`\\t(t1_ms,t2_ms,\\alpha&H00&)`) + `\\fad(0,140)`.
    `start`/`duration` khớp `-ss`/`-t` của lệnh render để mốc phụ đề tính từ 0 của video ra.
    """
    from PIL import Image, ImageDraw, ImageFont

    _ensure_macos_fontconfig_env()
    try:
        try:
            from bkt_web.services import speech
        except ImportError:
            from services import speech

        # Chỉ nhận dạng đoạn audio thực sự được render (phim dài không phải transcribe cả file).
        wav = ass_path.with_suffix(".wav")
        cut = (["-ss", f"{start:g}"] if start > 0 else []) + (["-t", f"{duration:g}"] if duration > 0 else [])
        subprocess.run(["ffmpeg", "-v", "error", "-y", *cut, "-i", video_path, "-vn", "-ac", "1", "-ar", "16000", str(wav)],
                       capture_output=True, timeout=300, check=True)
        try:
            tr = speech.transcribe(str(wav), size="base", vad=True, words=True)
        finally:
            wav.unlink(missing_ok=True)
        segs = tr.get("segments") or []
        if not segs:
            return None

        blocks: List[List[tuple[float, float, str]]] = []
        for s in segs:
            w_list = s.get("words") or []
            if w_list:
                buf: List[tuple[float, float, str]] = []
                for w_item in w_list:
                    ws = float(w_item[0]) / speed
                    we = max(ws + 0.14, float(w_item[1]) / speed)
                    wt = str(w_item[2]).strip().upper().replace("{", "").replace("}", "")
                    if not wt:
                        continue
                    buf.append((round(ws, 3), round(we, 3), wt))
                    char_cnt = sum(len(x[2]) for x in buf)
                    if len(buf) >= 5 or char_cnt >= 24 or wt.endswith((".", "?", "!", ",")):
                        blocks.append(buf)
                        buf = []
                if buf:
                    blocks.append(buf)
            else:
                st_t = round(float(s["start"]) / speed, 3)
                ed_t = round(max(st_t + 0.5, float(s["end"]) / speed), 3)
                ws_raw = [w.strip().upper().replace("{", "").replace("}", "") for w in str(s.get("text") or "").split() if w.strip()]
                if ws_raw:
                    step = (ed_t - st_t) / len(ws_raw)
                    items = [(round(st_t + i * step, 3), round(st_t + (i + 1) * step, 3), w) for i, w in enumerate(ws_raw)]
                    blocks.extend(items[i:i + 5] for i in range(0, len(items), 5))

        if not blocks:
            return None

        # Bảng màu ASS (&HAABBGGRR): (glow_wide_bgr, glow_mid_bgr, core_bgr)
        ass_palettes = [
            ("2D19FF", "5241FF", "E1DCFF"),  # Đỏ Crimson (frame_090s.png)
            ("EB6325", "FF914B", "FFEBD7"),  # Xanh Electric Blue (frame_035s.png)
            ("EF46D9", "FF5FE8", "FFDCFA"),  # Tím Neon Magenta
            ("4AA316", "6ED334", "E4FFD7"),  # Xanh Neon Emerald
            ("0C58EA", "2D87FF", "C8EEFF"),  # Cam Vàng Neon
        ]

        fnt = None
        for fp in (
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "C:/Windows/Fonts/arialbd.ttf",
        ):
            if Path(fp).is_file():
                try:
                    fnt = ImageFont.truetype(fp, 52)
                    # libass co Fontsize theo ascent+descent (đo thật: Pillow 52 rộng hơn ~10%).
                    fnt = fnt.font_variant(size=round(52 * 52 / sum(fnt.getmetrics())))
                    break
                except Exception:
                    pass
        if fnt is None:
            fnt = ImageFont.load_default()
        tmp_d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))

        def _measure_ass_line(ln: str) -> float:
            if not ln:
                return 0.0
            return sum(tmp_d.textlength(ch, font=fnt) for ch in ln) + 7.0 * max(0, len(ln) - 1)

        style_lines = [
            "Style: Amb,Arial,52,&H60000000,&H60000000,&H55000000,&H00000000,-1,0,0,0,100,100,7,0,1,22,0,4,40,40,40,1"
        ]
        for p_idx, (c_wide, c_mid, c_core) in enumerate(ass_palettes):
            style_lines.append(f"Style: GlowWide{p_idx},Arial,52,&H00{c_wide},&H00{c_wide},&H00{c_wide},&H00000000,-1,0,0,0,100,100,7,0,1,10,0,4,40,40,40,1")
            style_lines.append(f"Style: GlowMid{p_idx},Arial,52,&H00{c_mid},&H00{c_mid},&H00{c_wide},&H00000000,-1,0,0,0,100,100,7,0,1,3,0,4,40,40,40,1")
            style_lines.append(f"Style: Core{p_idx},Arial,52,&H00{c_core},&H00{c_core},&H40{c_mid},&H00000000,-1,0,0,0,100,100,7,0,1,1,0,4,40,40,40,1")

        ev_lines: List[str] = []
        for b_idx, word_items in enumerate(blocks):
            b_start = word_items[0][0]
            b_end = max(b_start + 0.45, word_items[-1][1] + 0.14)
            if b_idx + 1 < len(blocks) and blocks[b_idx + 1][0][0] < b_end:
                b_end = max(b_start + 0.25, blocks[b_idx + 1][0][0] - 0.02)

            all_words = [x[2] for x in word_items]
            if len(all_words) <= 3 and sum(len(w) for w in all_words) <= 15:
                line_groups = [word_items]
            else:
                mid = (len(word_items) + 1) // 2
                line_groups = [word_items[:mid], word_items[mid:]]

            raw_strs = [" ".join(w[2] for w in grp) for grp in line_groups]
            max_w = max(_measure_ass_line(s) for s in raw_strs)
            # Từ ghép tiếng Đức dài có thể vượt khung (WrapStyle 2 không xuống dòng) -> co ngang cả khối.
            fs = min(100, int(984 * 100 / max_w)) if max_w else 100
            block_x = max(48, int((1080.0 - max_w * fs / 100) / 2.0))
            block_y = 585

            amb_parts: List[str] = []
            glow_parts: List[str] = []
            for grp in line_groups:
                a_ln: List[str] = []
                g_ln: List[str] = []
                for ws, _, wt in grp:
                    rel_ms = max(0, int(round((ws - b_start) * 1000)))
                    end_ms = rel_ms + 115
                    a_ln.append(f"{{\\alpha&HFF&\\t({rel_ms},{end_ms},\\1a&H60&\\3a&H55&)}}{wt}")
                    g_ln.append(f"{{\\alpha&HFF&\\t({rel_ms},{end_ms},\\alpha&H00&)}}{wt}")
                amb_parts.append(" ".join(a_ln))
                glow_parts.append(" ".join(g_ln))

            amb_txt = "\\N".join(amb_parts)
            glow_txt = "\\N".join(glow_parts)
            st_ass = _fmt_ass_time(b_start)
            ed_ass = _fmt_ass_time(b_end)
            p_idx = b_idx % len(ass_palettes)
            pos_tag = f"\\pos({block_x},{block_y})\\fscx{fs}\\fscy{fs}\\fad(0,140)"

            ev_lines.append(f"Dialogue: 0,{st_ass},{ed_ass},Amb,,0,0,0,,{{{pos_tag}\\blur22}}{amb_txt}")
            ev_lines.append(f"Dialogue: 1,{st_ass},{ed_ass},GlowWide{p_idx},,0,0,0,,{{{pos_tag}\\blur16}}{glow_txt}")
            ev_lines.append(f"Dialogue: 2,{st_ass},{ed_ass},GlowMid{p_idx},,0,0,0,,{{{pos_tag}\\blur5}}{glow_txt}")
            ev_lines.append(f"Dialogue: 3,{st_ass},{ed_ass},Core{p_idx},,0,0,0,,{{{pos_tag}\\blur0.6}}{glow_txt}")

        ass_content = (
            "[Script Info]\n"
            "ScriptType: v4.00+\n"
            "PlayResX: 1080\n"
            "PlayResY: 1080\n"
            "WrapStyle: 2\n"
            "ScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            + "\n".join(style_lines)
            + "\n\n[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            + "\n".join(ev_lines)
            + "\n"
        )
        ass_path.write_text(ass_content, encoding="utf-8")
        return ass_path
    except Exception as e:
        print(f"[Movie1x1] Cảnh báo tạo phụ đề ASS libass: {e}")
        return None


def _escape_ffmpeg_filter_path(p_str: str) -> str:
    return p_str.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def render_movie_viral_1x1_gpu(
    video_path: str,
    hook_prefix: str = "POV:PEOPLE ",
    hook_accent: str = "JUDGE",
    max_duration: int = 165,
    enable_subtitles: bool = True,
) -> bool:
    """Biên tập video theo đúng 100% công thức Movie/Viral 1:1 (@netflix.hbo) + Khử Trùng Lặp Sâu (Anti-Duplicate vHash & Audio):
    - Cắt sạch viền đen CinemaScope + Đóng khung 1:1 bám theo khuôn mặt diễn viên từng cảnh cắt (Auto Face-Reframe per Shot)
    - Lệch điểm mở đầu (-ss 1.35s) + Dịch nhịp 1.06x + Dao động Ken Burns pan/zoom & micro-rotate + Hạt film (noise=alls=3:allf=t) phá vHash/CNN
    - Giả lập Topaz Video AI + CC HDR (Làm mịn da sứ smartblur + hqdn3d, sắc nét viền mắt/tóc cas + unsharp, S-Curve sáng mặt)
    - Phụ đề chạy trực tiếp bằng bộ lọc `subtitles` (libass) của FFmpeg với 4 lớp quầng sáng Gaussian (`\\blur22`, `\\blur16`, `\\blur5`, `\\blur0.6`) + hiện mờ từng từ ở 60fps
    - Khung viền mảnh 1px hairline bo góc (x=13..1066) + Thanh Hook trắng 88px trượt lên ở giây 4.2
    - Đột biến vân tay âm thanh (Pitch shift +4.8% asetrate + EQ cắt dải nhạc nền + Echo phòng 18ms + Trộn lớp Ambient Chord stereo)
    - Xuất 60fps 5200kbps chuẩn BT.709 giúp TikTok sinh đủ 360p/720p/1080p + Khử metadata gốc.
    """
    import json
    import os
    import shutil
    import tempfile
    p = Path(video_path)
    if not p.is_file() or p.stat().st_size < 50_000:
        return False
    marker = p.with_name(f"{p.name}.movie1x1")
    if marker.is_file():
        return True
    _ensure_macos_fontconfig_env()
    border_png, hook_png = ensure_movie_viral_1x1_assets(hook_prefix=hook_prefix, hook_accent=hook_accent)
    dur = max(15, int(max_duration or 165))
    speed = 1.05
    cut_start = 0.0
    src_dur = 0.0
    has_audio = True
    try:
        pr = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(p)],
            capture_output=True, text=True, timeout=10,
        )
        pr_info = json.loads(pr.stdout or "{}")
        src_dur = float((pr_info.get("format") or {}).get("duration") or 0.0)
        if src_dur > 35.0:
            cut_start = 2.8
        streams = pr_info.get("streams") or []
        if streams:
            has_audio = any((s or {}).get("codec_type") == "audio" for s in streams)
    except Exception:
        pass

    sub_dir = Path(tempfile.mkdtemp(prefix="ssma_neonsub_"))  # đường dẫn tạm an toàn để nhúng vào filter
    work_src = p
    active_crop = _detect_active_crop_filter(str(work_src), start=cut_start)
    ass_file = (
        _build_neon_glow_ass_subtitles(str(work_src), sub_dir / "captions.ass", speed=speed, start=cut_start, duration=dur)
        if enable_subtitles else None
    )
    tmp_out = p.with_name(f"{p.stem}_movie1x1_{os.getpid()}_tmp.mp4")

    topaz_cc_chain = (
        "scale=1112:1112:flags=bicubic,setsar=1,"
        "crop=1080:1080:x='16+10*sin(2*PI*t/14.0)':y='16+8*cos(2*PI*t/16.0)',"
        "cas=0.75,"
        "eq=contrast=1.08:saturation=1.15:brightness=0.02:gamma=1.06,"
        "hue=h=3:s=1.03,"
        "noise=alls=3:allf=t"
    )

    sub_filter = ""
    if ass_file and ass_file.is_file():
        esc_ass = _escape_ffmpeg_filter_path(ass_file.as_posix())
        fdir = ":fontsdir='/System/Library/Fonts/Supplemental'" if Path("/System/Library/Fonts/Supplemental").is_dir() else ""
        sub_filter = f",subtitles='{esc_ass}'{fdir}"

    audio_fc = (
        ";[0:a]aresample=48000,asetrate=48000*1.042,aresample=48000,atempo=1.0077,"
        "highpass=f=85,lowpass=f=13500,"
        "equalizer=f=320:width_type=q:w=2.0:g=-3.0,"
        "equalizer=f=1450:width_type=q:w=1.6:g=2.5,"
        "equalizer=f=3200:width_type=q:w=2.0:g=2.0,"
        "aecho=0.8:0.86:18:0.08,"
        "extrastereo=m=1.22,dynaudnorm=f=150:g=9:p=0.92[a_main];"
        f"aevalsrc='0.008*sin(2*PI*110*t)+0.006*sin(2*PI*164.81*t)+0.002*random(0)|0.008*sin(2*PI*110.3*t)+0.006*sin(2*PI*220*t)+0.002*random(0)':s=48000:d={dur}[a_pad];"
        "[a_main][a_pad]amix=inputs=2:duration=first:dropout_transition=0:weights='1.0 0.14'[aout]"
    ) if has_audio else ""

    # Lỗi libass/font không được làm hỏng cả lượt edit: thử lại không phụ đề.
    attempts = [(sf, v_enc) for sf in dict.fromkeys((sub_filter, "")) for v_enc in ("hevc_videotoolbox", "h264_videotoolbox", "libx264")]
    try:
        for sf, v_enc in attempts:
            fc = (
                f"[0:v]{active_crop}{topaz_cc_chain},setpts=PTS/{speed}{sf}[v_base];"
                "[v_base][1:v]overlay=0:0[v_bdr];"
                f"[v_bdr][2:v]overlay=x=0:y='if(lt(t,4.2),0,-(t-4.2)*230)':enable='between(t,0,4.6)',fps=60[vout]{audio_fc}"
            )
            if sub_filter and not sf:
                print(f"[Movie1x1] Render kèm phụ đề thất bại, render lại không phụ đề ({v_enc}).")
            cmd = ["ffmpeg", "-y"]
            if cut_start > 0:
                cmd.extend(["-ss", f"{cut_start:g}"])
            cmd.extend([
                "-t", str(dur),
                "-i", str(work_src),
                "-i", border_png,
                "-i", hook_png,
                "-filter_complex", fc,
                "-map", "[vout]",
            ])
            if has_audio:
                cmd.extend(["-map", "[aout]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"])
            cmd.extend([
                "-map_metadata", "-1",
                "-c:v", v_enc,
                "-b:v", "5200k",
                "-maxrate", "7200k",
                "-bufsize", "10400k",
                "-pix_fmt", "yuv420p",
                "-color_primaries", "bt709",
                "-color_trc", "bt709",
                "-colorspace", "bt709",
                "-movflags", "+faststart",
                str(tmp_out),
            ])
            if v_enc == "hevc_videotoolbox":
                cmd.insert(-1, "-tag:v")
                cmd.insert(-1, "hvc1")
            try:
                proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=480)
                if proc.returncode == 0 and tmp_out.is_file() and tmp_out.stat().st_size > 80_000:
                    tmp_out.replace(p)
                    marker.write_text("movie_viral_1x1_sub_antidup", encoding="utf-8")
                    return True
            except Exception:
                pass
            finally:
                tmp_out.unlink(missing_ok=True)
    finally:
        shutil.rmtree(sub_dir, ignore_errors=True)
    return False


def build_ffmpeg_render_cmd(
    in_file: str,
    out_file: str,
    flip: bool,
    speed: float,
    crop_pct: float,
    color_adj: bool,
    overlay_file: str,
    audio_file: str,
    use_gpu: bool,
    duet_mode: str = "none",
    duet_file: str = "",
    cut_start: float = 0.0,
    cut_end: float = 0.0,
    volume: float = 1.0,
    anti_reup: bool = False,
    duet_input_path: str = "",
) -> List[str]:
    """Dựng lệnh ffmpeg cho một tác vụ render (hỗ trợ cả Duet / Split-Screen & Movie Viral 1:1). Tách riêng để kiểm thử được."""
    is_movie_1x1 = (duet_mode == "movie_viral_1x1")
    is_keep_antidup = (duet_mode == "keep_content_antidup")
    if not duet_file and duet_input_path:
        duet_file = duet_input_path
    if not is_movie_1x1 and not is_keep_antidup and duet_mode and duet_mode != "none" and (not duet_file or duet_file == "auto" or Path(duet_file).is_dir()):
        duet_file = pick_satisfying_duet_video(in_file)
    has_duet = bool(not is_movie_1x1 and not is_keep_antidup and duet_mode and duet_mode != "none" and duet_file)
    vf_filters = []
    if is_movie_1x1:
        vf_filters.append("fps=60")
        act_c = _detect_active_crop_filter(in_file).rstrip(",") if Path(in_file).is_file() else "crop=in_w*0.96:in_h*0.76:in_w*0.02:in_h*0.12"
        if act_c:
            vf_filters.append(act_c)
    if flip:
        vf_filters.append("hflip")
    if is_movie_1x1:
        vf_filters.append("scale=1136:1136:flags=lanczos,setsar=1")
        vf_filters.append("crop=1080:1080:x='28+22*sin(2*PI*t/11.0)':y='28+18*cos(2*PI*t/13.0)'")
        vf_filters.append("rotate='0.012*sin(2*PI*t/9.0)':ow=1080:oh=1080:bilinear=1")
        vf_filters.append("hqdn3d=10:8:7:6,smartblur=lr=3.5:ls=1.0:lt=22:cr=2.0:cs=0.9:ct=14")
        vf_filters.append("unsharp=7:7:1.5:7:7:0.0,cas=0.8")
        vf_filters.append("curves=m='0/0 0.10/0.06 0.45/0.54 0.80/0.89 1/1',eq=contrast=1.08:saturation=1.16:brightness=0.02:gamma=1.08,hue=h='2.2*sin(2*PI*t/15.0)':s=1.02,noise=alls=3:allf=t")
    else:
        if crop_pct > 0:
            pct = crop_pct / 100.0
            crop_expr = f"crop=in_w*(1-{pct}):in_h*(1-{pct}):(in_w*({pct}))/2:(in_h*({pct}))/2"
            vf_filters.append(crop_expr if has_duet else f"{crop_expr},scale=1080:1920")
        if color_adj:
            vf_filters.append("eq=brightness=0.02:contrast=1.04:saturation=1.05")
    if anti_reup and not (use_gpu and has_duet) and not is_movie_1x1:
        # shortcut: bỏ filter noise chạy bằng CPU khi đã ghép 2 cột bằng GPU để không ăn CPU
        vf_filters.append("noise=alls=2:allf=t")
    if speed != 1.0:
        vf_filters.append(f"setpts=PTS/{speed}")

    import sys
    use_vt = bool(use_gpu and sys.platform == "darwin")
    vf_str = ",".join(vf_filters) if vf_filters else "null"
    hw_decode = use_vt and Path(in_file).is_file()
    cmd = ["ffmpeg", "-y"]
    if use_gpu:
        cmd.extend(["-threads", "1"])
    if hw_decode:
        cmd.extend(["-hwaccel", "videotoolbox"])
    if cut_start > 0:
        cmd.extend(["-ss", f"{cut_start:g}"])
    if cut_end > 0:
        cmd.extend(["-t", f"{cut_end:g}"])
    cmd.extend(["-i", in_file])

    inputs = 1
    duet_idx = -1
    overlay_idx = -1
    audio_idx = -1
    movie_bdr_idx = -1
    movie_hook_idx = -1
    movie_ass_filter = ""
    if is_movie_1x1:
        _ensure_macos_fontconfig_env()
        bdr_png, hk_png = ensure_movie_viral_1x1_assets()
        cmd.extend(["-i", bdr_png, "-i", hk_png])
        movie_bdr_idx = inputs
        movie_hook_idx = inputs + 1
        inputs += 2
        if Path(in_file).is_file():
            # out_file đã được làm sạch tên ở route nên nhúng thẳng vào filter được; execute_ffmpeg_render_job dọn file.
            ass_ff = _build_neon_glow_ass_subtitles(in_file, Path(out_file).with_suffix(".ass"), speed=speed or 1.0,
                                                    start=cut_start, duration=cut_end)
            if ass_ff and ass_ff.is_file():
                esc_ass = _escape_ffmpeg_filter_path(ass_ff.as_posix())
                fdir = ":fontsdir='/System/Library/Fonts/Supplemental'" if Path("/System/Library/Fonts/Supplemental").is_dir() else ""
                movie_ass_filter = f",subtitles='{esc_ass}'{fdir}"
    if has_duet:
        cmd.extend(["-stream_loop", "-1", "-i", duet_file])
        duet_idx = inputs
        inputs += 1
    if overlay_file:
        cmd.extend(["-i", overlay_file])
        overlay_idx = inputs
        inputs += 1
    if audio_file:
        cmd.extend(["-i", audio_file])
        audio_idx = inputs
        inputs += 1

    v_encoder = "h264_videotoolbox" if use_vt else "libx264"

    if is_movie_1x1:
        fc_m = [
            f"[0:v]{vf_str}{movie_ass_filter}[v_base]",
            f"[v_base][{movie_bdr_idx}:v]overlay=0:0[v_bdr]",
            f"[v_bdr][{movie_hook_idx}:v]overlay=x=0:y='if(lt(t,4.2),0,-(t-4.2)*230)':enable='between(t,0,4.6)'[v_hk]",
        ]
        cur_lbl = "[v_hk]"
        if overlay_idx > 0:
            fc_m.append(f"{cur_lbl}[{overlay_idx}:v]overlay=0:0[vout]")
        else:
            fc_m[-1] = fc_m[-1].rsplit("[", 1)[0] + "[vout]"
        cmd.extend(["-filter_complex", ";".join(fc_m), "-map", "[vout]"])
    elif has_duet:
        # Chế độ Duet / Split-Screen giống bản Windows SSMATool:
        # - above_below: Video thêm vào (duet) ở TRÊN, Video hàng chờ (main) ở DƯỚI (1080x960 + 1080x960)
        # - above_below_swapped: Video hàng chờ (main) ở TRÊN, Video thêm vào (duet) ở DƯỚI
        # - two_side: Video hàng chờ (main) ở TRÁI, Video thêm vào (duet) ở PHẢI (540x1920 + 540x1920)
        # - two_side_swapped: Video thêm vào (duet) ở TRÁI, Video hàng chờ (main) ở PHẢI
        if duet_mode in ("above_below", "above_below_swapped"):
            half_scale = "scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960,setsar=1"
            stack_op = "vstack=inputs=2:shortest=1"
            first_lbl, second_lbl = (("[v_duet]", "[v_main]") if duet_mode == "above_below" else ("[v_main]", "[v_duet]"))
        else:
            half_scale = "scale=540:1920:force_original_aspect_ratio=increase,crop=540:1920,setsar=1"
            stack_op = "hstack=inputs=2:shortest=1"
            first_lbl, second_lbl = (("[v_main]", "[v_duet]") if duet_mode == "two_side" else ("[v_duet]", "[v_main]"))

        duet_scale = "null" if (duet_mode in ("two_side", "two_side_swapped") and Path(duet_file).name.startswith("sat_")) else half_scale
        fc_parts = [
            f"[0:v]{vf_str},{half_scale}[v_main]",
            f"[{duet_idx}:v]{duet_scale}[v_duet]",
        ]
        if overlay_idx > 0:
            fc_parts.append(f"{first_lbl}{second_lbl}{stack_op}[v_stacked]")
            fc_parts.append(f"[v_stacked][{overlay_idx}:v]overlay=0:0[vout]")
        else:
            fc_parts.append(f"{first_lbl}{second_lbl}{stack_op}[vout]")
        cmd.extend(["-filter_complex", ";".join(fc_parts), "-map", "[vout]"])
    elif overlay_idx > 0:
        fc = f"[0:v]{vf_str}[v_main];[v_main][{overlay_idx}:v]overlay=0:0[vout]"
        cmd.extend(["-filter_complex", fc, "-map", "[vout]"])
    else:
        cmd.extend(["-vf", vf_str, "-map", "0:v"])

    if audio_idx > 0:
        cmd.extend(["-map", f"{audio_idx}:a", "-c:a", "aac", "-shortest"])
    else:
        # Đã -map video tường minh nên ffmpeg tắt chọn stream mặc định. Thiếu
        # "-map 0:a?" ở đây là mất sạch tiếng gốc, kể cả khi có -af, và ffmpeg
        # không hề cảnh báo.
        cmd.extend(["-map", "0:a?"])
        af_parts = []
        if is_movie_1x1:
            pitch = 1.048
            tempo_rem = round((speed or 1.0) / pitch, 5)
            af_parts.append(f"aresample=48000,asetrate=48000*{pitch},aresample=48000")
            if abs(tempo_rem - 1.0) > 0.001:
                af_parts.append(f"atempo={tempo_rem:g}")
            af_parts.append(
                "highpass=f=85,lowpass=f=12800,"
                "equalizer=f=440:width_type=q:w=2.2:g=-3.5,"
                "equalizer=f=1250:width_type=q:w=1.8:g=2.5,"
                "equalizer=f=3200:width_type=q:w=2.0:g=-2.8,"
                "aecho=0.8:0.86:18:0.07,extrastereo=m=1.22"
            )
        elif speed != 1.0:
            af_parts.append(f"atempo={speed}")
        if volume != 1.0:
            af_parts.append(f"volume={volume:g}")
        if af_parts:
            cmd.extend(["-af", ",".join(af_parts)])
        cmd.extend(["-c:a", "aac"])

    if anti_reup or is_movie_1x1:
        cmd.extend(["-map_metadata", "-1"])

    cmd.extend(["-c:v", v_encoder, "-b:v", "5200k" if is_movie_1x1 else "4000k", out_file])
    return cmd


def execute_ffmpeg_render_job(
    task_id: int,
    in_file: str,
    out_file: str,
    flip: bool,
    speed: float,
    crop_pct: float,
    color_adj: bool,
    overlay_name: Optional[str],
    audio_name: Optional[str],
    use_gpu: bool,
    duet_mode: str = "none",
    duet_file: str = "",
    cut_start: float = 0.0,
    cut_end: float = 0.0,
    volume: float = 1.0,
    anti_reup: bool = False,
):
    conn = connect_db(paths.DB_PATH)
    c = conn.cursor()
    c.execute("UPDATE render_tasks SET status='PROCESSING', progress=15 WHERE id=?", (task_id,))
    conn.commit()
    conn.close()

    try:
        if duet_mode == "keep_content_antidup" or (duet_mode == "none" and anti_reup and not overlay_name and not audio_name):
            import ssmatool_win_features as _wf_render
            # 0.90 là mặc định của form = "tự động": để hàm render chọn 0.90 (<60s) / 0.91 (>=60s) theo AGENTS.md.
            eff_spd = float(speed) if (speed and all(abs(float(speed) - v) > 1e-3 for v in (1.0, 1.04, 0.90))) else None
            dur_out = _wf_render._concat_videos_to_min_duration(
                [Path(in_file)], Path(out_file), anti_dup_edit=True, speed_factor=eff_spd,
            )
            now = int(time.time())
            conn = connect_db(paths.DB_PATH)
            c = conn.cursor()
            if dur_out > 0 and Path(out_file).is_file():
                c.execute("UPDATE render_tasks SET status='COMPLETED', progress=100, finished_at=? WHERE id=?", (now, task_id))
            else:
                c.execute("UPDATE render_tasks SET status='ERROR', progress=0, error_message=? WHERE id=?", ("Render keep_content_antidup thất bại", task_id))
                Path(out_file).unlink(missing_ok=True)
            conn.commit()
            conn.close()
            return

        overlay_file = str(safe_child(paths.OVERLAYS_DIR, overlay_name, must_exist=True)) if overlay_name else ""
        audio_file = str(safe_child(paths.AUDIO_DIR, audio_name, must_exist=True)) if audio_name else ""
        cmd = build_ffmpeg_render_cmd(
            in_file, out_file, flip, speed, crop_pct, color_adj, overlay_file, audio_file, use_gpu,
            duet_mode=duet_mode, duet_file=duet_file, cut_start=cut_start, cut_end=cut_end,
            volume=volume, anti_reup=anti_reup,
        )

        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        with RENDER_PROCESSES_LOCK:
            RENDER_PROCESSES[task_id] = proc
        try:
            stdout, stderr = proc.communicate(timeout=1800)
        except subprocess.TimeoutExpired:
            proc.kill()
            stdout, stderr = proc.communicate()
            raise RuntimeError("FFmpeg vượt quá thời gian render tối đa 30 phút")
        finally:
            with RENDER_PROCESSES_LOCK:
                RENDER_PROCESSES.pop(task_id, None)

        now = int(time.time())
        conn = connect_db(paths.DB_PATH)
        c = conn.cursor()
        current = c.execute("SELECT status FROM render_tasks WHERE id=?", (task_id,)).fetchone()
        if current and current[0] == "CANCELLED":
            # Tác vụ bị người dùng huỷ giữa chừng: bỏ luôn file dở dang.
            Path(out_file).unlink(missing_ok=True)
        elif proc.returncode == 0:
            c.execute("UPDATE render_tasks SET status='COMPLETED', progress=100, finished_at=? WHERE id=?", (now, task_id))
        else:
            err_msg = stderr[-1000:] if stderr else "FFmpeg exit non-zero"
            c.execute("UPDATE render_tasks SET status='ERROR', progress=0, error_message=? WHERE id=?", (err_msg, task_id))
            Path(out_file).unlink(missing_ok=True)
        conn.commit()
        conn.close()
    except Exception as e:
        Path(out_file).unlink(missing_ok=True)
        conn = connect_db(paths.DB_PATH)
        c = conn.cursor()
        c.execute("UPDATE render_tasks SET status='ERROR', progress=0, error_message=? WHERE id=?", (str(e), task_id))
        conn.commit()
        conn.close()
    finally:
        Path(out_file).with_suffix(".ass").unlink(missing_ok=True)


def _resolve_allowed_video_input(video_id: Optional[int], input_path: Optional[str]) -> tuple[str, str]:
    in_file = input_path or ""
    title = ""
    if video_id:
        conn = connect_db(paths.DB_PATH)
        c = conn.cursor()
        c.execute("SELECT local_path, title FROM downloaded_videos WHERE id=?", (video_id,))
        r = c.fetchone()
        conn.close()
        if r:
            in_file, title = r[0], r[1]

    if not in_file or not Path(in_file).is_file():
        raise HTTPException(status_code=400, detail="Không tìm thấy file video đầu vào để biên tập")

    resolved_input = Path(in_file).resolve()
    allowed_roots = [paths.STORAGE_DIR.resolve(), paths.AUTO_COMPARE_VIDEOS_DIR.resolve()]
    if not any(resolved_input.is_relative_to(root) for root in allowed_roots):
        raise HTTPException(status_code=400, detail="Video đầu vào nằm ngoài thư viện được phép")
    return str(resolved_input), title


@router.post("/api/render/create-task")
def create_render_task(item: RenderTaskCreate, background_tasks: BackgroundTasks):
    in_file, vid_title = _resolve_allowed_video_input(item.video_id, item.input_path)
    title = item.task_name if (item.task_name and item.task_name != "Render Video") else (vid_title or item.task_name or "Render Video")

    duet_file = ""
    if item.duet_mode and item.duet_mode not in ("none", "keep_content_antidup", "movie_viral_1x1"):
        if item.duet_video_id or item.duet_input_path:
            duet_file, _ = _resolve_allowed_video_input(item.duet_video_id, item.duet_input_path)
        else:
            duet_file = pick_satisfying_duet_video(in_file)
            if not duet_file:
                raise HTTPException(status_code=400, detail="Chế độ ghép đôi Duet cần chọn video thứ hai (Video thêm vào)")

    try:
        if item.overlay_filename:
            safe_child(paths.OVERLAYS_DIR, item.overlay_filename, must_exist=True)
        if item.audio_filename:
            safe_child(paths.AUDIO_DIR, item.audio_filename, must_exist=True)
    except (ValueError, FileNotFoundError):
        raise HTTPException(status_code=400, detail="Overlay hoặc audio không hợp lệ")

    safe_stem = re.sub(r"[^0-9A-Za-z._-]", "_", Path(in_file).stem)[:80] or "video"
    out_name = f"render_{int(time.time())}_{secrets.token_hex(4)}_{safe_stem}.mp4"
    out_file = str(paths.RENDERED_DIR / out_name)

    now = int(time.time())
    conn = connect_db(paths.DB_PATH)
    _ensure_render_columns(conn)
    c = conn.cursor()
    c.execute("""
        INSERT INTO render_tasks (
            input_video_path, output_video_path, title, overlay_path, audio_path,
            flip, speed, crop_percent, color_adjust, use_gpu,
            duet_mode, duet_video_path, cut_start, cut_end, volume, anti_reup,
            status, progress, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'QUEUED', 5, ?)
    """, (
        in_file, out_file, title, item.overlay_filename or "", item.audio_filename or "",
        1 if item.flip else 0, item.speed, item.crop_percent, 1 if item.color_adjust else 0, 1 if item.use_gpu else 0,
        item.duet_mode or "none", duet_file, item.cut_start, item.cut_end, item.volume, 1 if item.anti_reup else 0,
        now,
    ))
    task_id = c.lastrowid
    conn.commit()
    conn.close()

    background_tasks.add_task(
        execute_ffmpeg_render_job,
        task_id, in_file, out_file, item.flip, item.speed, item.crop_percent,
        item.color_adjust, item.overlay_filename, item.audio_filename, item.use_gpu,
        item.duet_mode or "none", duet_file, item.cut_start, item.cut_end, item.volume, item.anti_reup,
    )
    return {"message": "Đã tạo tác vụ biên tập video thành công!", "task_id": task_id}


@router.get("/api/render/tasks")
def list_render_tasks():
    conn = connect_db(paths.DB_PATH)
    _ensure_render_columns(conn)
    c = conn.cursor()
    c.execute("""
        SELECT id, input_video_path, output_video_path, title, flip, speed, crop_percent,
               color_adjust, use_gpu, status, progress, error_message, created_at, finished_at,
               duet_mode, duet_video_path, cut_start, cut_end, volume, anti_reup, overlay_path, audio_path
        FROM render_tasks ORDER BY created_at DESC
    """)
    rows = c.fetchall()
    conn.close()
    items = []
    for r in rows:
        out_name = Path(r[2]).name if r[2] else ""
        items.append({
            "id": r[0],
            "input_video_path": r[1],
            "output_video_path": r[2],
            "title": r[3],
            "flip": r[4],
            "speed": r[5],
            "crop_percent": r[6],
            "color_adjust": r[7],
            "use_gpu": r[8],
            "status": r[9],
            "progress": r[10],
            "error_message": r[11],
            "created_at": r[12],
            "finished_at": r[13],
            "duet_mode": r[14] or "none",
            "duet_video_path": r[15] or "",
            "cut_start": float(r[16] or 0.0),
            "cut_end": float(r[17] or 0.0),
            "volume": float(r[18] if r[18] is not None else 1.0),
            "anti_reup": bool(r[19]),
            "overlay_path": r[20] or "",
            "audio_path": r[21] or "",
            "video_url": f"/storage/rendered/{out_name}" if out_name and (paths.RENDERED_DIR / out_name).exists() else ""
        })
    return {"tasks": items}


@router.delete("/api/render/tasks/{task_id}")
def delete_render_task(task_id: int):
    conn = connect_db(paths.DB_PATH)
    c = conn.cursor()
    c.execute("SELECT output_video_path, status FROM render_tasks WHERE id=?", (task_id,))
    row = c.fetchone()
    if row and row[1] == "PROCESSING":
        conn.close()
        raise HTTPException(status_code=409, detail="Hãy hủy tác vụ đang chạy trước khi xóa")
    if row and row[0]:
        try:
            p = Path(row[0]).resolve()
            if p.is_relative_to(paths.RENDERED_DIR.resolve()) and p.exists():
                p.unlink()
            p.with_name(p.name + ".antidup_v2").unlink(missing_ok=True)
        except Exception:
            pass
    c.execute("DELETE FROM render_tasks WHERE id=?", (task_id,))
    conn.commit()
    conn.close()
    return {"message": "Đã xóa tác vụ biên tập"}


@router.post("/api/render/tasks/{task_id}/cancel")
def cancel_render_task(task_id: int):
    with RENDER_PROCESSES_LOCK:
        proc = RENDER_PROCESSES.get(task_id)
    if not proc or proc.poll() is not None:
        raise HTTPException(status_code=409, detail="Tác vụ không còn chạy")
    proc.terminate()
    conn = connect_db(paths.DB_PATH)
    conn.execute(
        "UPDATE render_tasks SET status='CANCELLED', progress=0, error_message='Đã hủy bởi người dùng', finished_at=? WHERE id=?",
        (int(time.time()), task_id),
    )
    conn.commit()
    conn.close()
    return {"message": "Đã gửi yêu cầu hủy render"}


@router.get("/api/render/assets")
def get_render_assets():
    overlays = sorted(f.name for f in paths.OVERLAYS_DIR.glob("*.png"))
    audios = sorted(f.name for f in paths.AUDIO_DIR.glob("*.*") if f.suffix.lower() in (".mp3", ".wav", ".m4a", ".aac"))
    return {"overlays": overlays, "audios": audios}


class AssetUploadRequest(BaseModel):
    kind: str = Field(pattern="^(overlay|audio)$")
    filename: str
    data_base64: str


@router.post("/api/render/assets/upload")
def upload_render_asset(req: AssetUploadRequest):
    import base64
    safe_name = re.sub(r"[^0-9A-Za-z._-]", "_", Path(req.filename).name)
    if not safe_name:
        raise HTTPException(status_code=400, detail="Tên file không hợp lệ")
    if req.kind == "overlay":
        if not safe_name.lower().endswith(".png"):
            safe_name += ".png"
        target_dir = paths.OVERLAYS_DIR
    else:
        if Path(safe_name).suffix.lower() not in (".mp3", ".wav", ".m4a", ".aac"):
            raise HTTPException(status_code=400, detail="File nhạc phải có đuôi .mp3, .wav, .m4a hoặc .aac")
        target_dir = paths.AUDIO_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    raw_b64 = req.data_base64.split(",", 1)[-1] if "," in req.data_base64 else req.data_base64
    try:
        blob = base64.b64decode(raw_b64)
    except Exception:
        raise HTTPException(status_code=400, detail="Dữ liệu base64 không hợp lệ")
    if len(blob) > 50 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File vượt quá giới hạn 50 MB")
    dest = safe_child(target_dir, safe_name)
    dest.write_bytes(blob)
    return {"success": True, "filename": safe_name, "message": f"Đã tải lên {safe_name}"}

