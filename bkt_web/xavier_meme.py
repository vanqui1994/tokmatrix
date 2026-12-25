"""Tự động dựng video Meme Xavier lồng tiếng 2 giọng + SFX chuẩn 1080×1920 (style YouTube Shorts Hàn/Đa ngôn ngữ).

Pipeline tự động:
  1. Lấy ảnh meme từ Instagram (@the_real_xaviers_world khi có download_cookies/instagram.txt),
     từ nguồn công khai (meme-api r/fuckxavier), hoặc từ thư mục ảnh local.
  2. Gemini Vision khoanh vùng ảnh gốc (bỏ tiêu đề & comment tiếng Anh cũ), lọc ảnh an toàn,
     dịch setup + chữ trong ảnh (nếu có) + 1-2 dòng punchline của Xavier sang ngôn ngữ kênh.
  3. Edge TTS 2 giọng đối lập (Nữ đọc setup, Nam trầm đọc Xavier) + cắt khoảng lặng + bộ SFX meme.
  4. Pillow + FFmpeg dựng 1080×1920: banner 2 dòng, dải tiêu đề trắng, reveal hộp comment Xavier
     đúng nhịp giọng nam, micro-zoom/shake khi chốt và hiệu ứng flash nổ ở meme cuối.

CLI:
  python -m bkt_web.xavier_meme --out demo_xavier.mp4 --lang KR --count 4
  python -m bkt_web.xavier_meme --source https://www.instagram.com/the_real_xaviers_world --out out.mp4
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

try:
    from bkt_web import key_vault, paths
except ImportError:
    import key_vault  # type: ignore
    import paths  # type: ignore

W, H, FPS = 1080, 1920, 30
ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "xavier"
DEFAULT_AVATAR = ASSETS_DIR / "avatar.png"

LANG_CONFIG: Dict[str, Dict[str, Any]] = {
    "KR": {
        "lang_name": "Korean (natural funny Korean meme slang, witty & punchy, like YouTube Shorts channel 밈아카이브)",
        "banner_top": "해외 개웃긴",
        "banner_bot": "Xavier 팩폭 모음ㅋㅋ",
        "setup_voice": "ko-KR-SunHiNeural",
        "setup_rate": "+13%",
        "setup_pitch": "+4Hz",
        "xavier_voice": "ko-KR-InJoonNeural",
        "xavier_rate": "+6%",
        "xavier_pitch": "-8Hz",
        "like_reply": "좋아요   답글",
    },
    "EN": {
        "lang_name": "English (punchy, deadpan savage internet meme style)",
        "banner_top": "SAVAGE MEMES",
        "banner_bot": "Xavier Replies Compilation",
        "setup_voice": "en-US-AvaNeural",
        "setup_rate": "+12%",
        "setup_pitch": "+2Hz",
        "xavier_voice": "en-US-AndrewNeural",
        "xavier_rate": "+5%",
        "xavier_pitch": "-8Hz",
        "like_reply": "Like   Reply",
    },
    "JP": {
        "lang_name": "Japanese (natural funny Japanese internet meme style, tsukkomi tone)",
        "banner_top": "海外の爆笑ネタ",
        "banner_bot": "Xavier辛口ツッコミ集w",
        "setup_voice": "ja-JP-NanamiNeural",
        "setup_rate": "+12%",
        "setup_pitch": "+3Hz",
        "xavier_voice": "ja-JP-KeitaNeural",
        "xavier_rate": "+5%",
        "xavier_pitch": "-8Hz",
        "like_reply": "いいね   返信",
    },
    "DE": {
        "lang_name": "German (punchy dry humor meme style)",
        "banner_top": "BRUTALE MEMES",
        "banner_bot": "Xavier Konter Compilation",
        "setup_voice": "de-DE-AmalaNeural",
        "setup_rate": "+12%",
        "setup_pitch": "+2Hz",
        "xavier_voice": "de-DE-ConradNeural",
        "xavier_rate": "+5%",
        "xavier_pitch": "-8Hz",
        "like_reply": "Gefällt mir   Antworten",
    },
    "VI": {
        "lang_name": "Vietnamese (hài hước, mặn mòi, ngắn gọn kiểu meme mạng xã hội)",
        "banner_top": "MEME CỰC MẶN",
        "banner_bot": "Tuyển Tập Cà Khịa Xavier",
        "setup_voice": "vi-VN-HoaiMyNeural",
        "setup_rate": "+14%",
        "setup_pitch": "+3Hz",
        "xavier_voice": "vi-VN-NamMinhNeural",
        "xavier_rate": "+8%",
        "xavier_pitch": "-8Hz",
        "like_reply": "Thích   Trả lời",
    },
}


# ---------------------------------------------------------------------------
# 1. Font & Text Wrapping
# ---------------------------------------------------------------------------

def _load_font(size: int, weight: str = "bold", lang: str = "KR") -> ImageFont.FreeTypeFont:
    """Nạp font CJK/Latin đậm sắc nét cho macOS, Linux VPS và Windows Xeon."""
    candidates: List[Tuple[str, int]] = []
    if sys.platform == "darwin":
        if lang in ("KR", "JP", "EN", "DE"):
            idx = {"heavy": 16, "extrabold": 14, "bold": 6, "semibold": 4, "regular": 0}.get(weight, 6)
            candidates.append(("/System/Library/Fonts/AppleSDGothicNeo.ttc", idx))
        candidates.extend([
            ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
            ("/System/Library/Fonts/Helvetica.ttc", 1 if weight != "regular" else 0),
        ])
    elif sys.platform == "win32":
        if lang == "JP":
            candidates.append(("C:/Windows/Fonts/YuGothB.ttc", 0))
        candidates.extend([
            ("C:/Windows/Fonts/malgunbd.ttf" if weight != "regular" else "C:/Windows/Fonts/malgun.ttf", 0),
            ("C:/Windows/Fonts/arialbd.ttf", 0),
        ])
    else:
        candidates.extend([
            ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if weight != "regular" else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
            ("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", 0),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
        ])
    for fp, idx in candidates:
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size, index=idx)
            except Exception:
                try:
                    return ImageFont.truetype(fp, size)
                except Exception:
                    continue
    return ImageFont.load_default()


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> List[str]:
    """Xuống dòng thông minh cho cả tiếng Hàn/Nhật (cắt theo từ hoặc ký tự) và Latin."""
    lines: List[str] = []
    for raw_para in (text or "").splitlines():
        para = raw_para.strip()
        if not para:
            continue
        words = para.split(" ")
        cur = ""
        for w in words:
            trial = f"{cur} {w}".strip() if cur else w
            if draw.textlength(trial, font=font) <= max_w:
                cur = trial
            else:
                if cur:
                    lines.append(cur)
                if draw.textlength(w, font=font) <= max_w:
                    cur = w
                else:
                    # Từ đơn quá dài (vd tiếng Nhật không dấu cách) -> cắt theo ký tự
                    buf = ""
                    for ch in w:
                        if draw.textlength(buf + ch, font=font) <= max_w:
                            buf += ch
                        else:
                            if buf:
                                lines.append(buf)
                            buf = ch
                    cur = buf
        if cur:
            lines.append(cur)
    return lines or [""]


# ---------------------------------------------------------------------------
# 2. Nguồn lấy ảnh Meme (Instagram / Public meme-api / Local Dir)
# ---------------------------------------------------------------------------

def _read_ig_cookie() -> str:
    ck_path = Path(getattr(paths, "STORAGE_DIR", Path(__file__).resolve().parent / "storage")) / "download_cookies" / "instagram.txt"
    if not ck_path.is_file():
        return ""
    pairs = []
    for ln in ck_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        parts = ln.split("\t")
        if len(parts) >= 7 and "instagram.com" in parts[0].lower():
            pairs.append(f"{parts[5]}={parts[6]}")
    return "; ".join(pairs)


def fetch_instagram_memes(handle_or_url: str, out_dir: Path, limit: int = 12) -> List[Path]:
    """Tải ảnh bài đăng (GraphImage + GraphSidecar) từ tài khoản Instagram (cần download_cookies/instagram.txt)."""
    from curl_cffi import requests as cffi_requests

    m = re.search(r"instagram\.com/([A-Za-z0-9._]+)", handle_or_url)
    username = m.group(1) if m else handle_or_url.strip().lstrip("@").split("?")[0].strip("/")
    ck = _read_ig_cookie()
    if not ck:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    sess = cffi_requests.Session(impersonate="chrome120")
    headers = {
        "x-ig-app-id": "936619743392459",
        "Referer": f"https://www.instagram.com/{username}/",
        "Cookie": ck,
    }
    try:
        r = sess.get(f"https://www.instagram.com/api/v1/users/web_profile_info/?username={urllib.parse.quote(username)}", headers=headers, timeout=15)
        if r.status_code != 200:
            return []
        edges = ((r.json().get("data") or {}).get("user") or {}).get("edge_owner_to_timeline_media", {}).get("edges") or []
        saved: List[Path] = []
        for edge in edges:
            node = edge.get("node") or {}
            img_urls: List[str] = []
            if node.get("__typename") == "GraphSidecar":
                for sc in (node.get("edge_sidecar_to_children") or {}).get("edges") or []:
                    sn = sc.get("node") or {}
                    if not sn.get("is_video") and sn.get("display_url"):
                        img_urls.append(sn["display_url"])
            elif not node.get("is_video") and node.get("display_url"):
                img_urls.append(node["display_url"])
            for idx, u in enumerate(img_urls):
                if len(saved) >= limit:
                    return saved
                ir = sess.get(u, timeout=15)
                if ir.status_code == 200 and len(ir.content) > 15000:
                    fp = out_dir / f"ig_{node.get('shortcode', len(saved))}_{idx}.jpg"
                    fp.write_bytes(ir.content)
                    saved.append(fp)
        return saved
    except Exception:
        return []
    finally:
        sess.close()


def fetch_public_xavier_memes(
    out_dir: Path, limit: int = 16, skip_hashes: Optional[set[str]] = None
) -> List[Path]:
    """Lấy ảnh meme Xavier/Pakalu độ phân giải cao từ nguồn công khai (meme-api + Arctic-Shift), lọc NSFW & trùng lặp."""
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: List[Path] = []
    seen_sha: set[str] = set(skip_hashes or ())
    ua_headers = {"User-Agent": "Mozilla/5.0"}

    def _try_save(url: str) -> None:
        if len(saved) >= limit or not re.search(r"\.(?:jpg|jpeg|png)$", url, re.I):
            return
        try:
            b = urllib.request.urlopen(urllib.request.Request(url, headers=ua_headers), timeout=15).read()
            if len(b) < 20000:
                return
            sha16 = hashlib.sha256(b).hexdigest()[:16]
            if sha16 in seen_sha:
                return
            seen_sha.add(sha16)
            ext = ".png" if url.lower().endswith(".png") else ".jpg"
            fp = out_dir / f"xavier_{len(saved) + 1:02d}_{sha16[:12]}{ext}"
            fp.write_bytes(b)
            saved.append(fp)
        except Exception:
            return

    # fuckxavier thường chỉ cache ~8 bài; bổ sung pakalupapito (cùng nhân vật Xavier gốc, ~50 bài) & xavier
    for sub in ("fuckxavier", "pakalupapito", "xavier"):
        if len(saved) >= limit:
            break
        try:
            req = urllib.request.Request(f"https://meme-api.com/gimme/{sub}/50", headers=ua_headers)
            with urllib.request.urlopen(req, timeout=15) as r:
                memes = json.loads(r.read().decode("utf-8")).get("memes") or []
        except Exception:
            continue
        for m in memes:
            if len(saved) >= limit:
                break
            if m.get("nsfw") or m.get("spoiler"):
                continue
            _try_save(str(m.get("url") or ""))

    # Dự phòng phân trang Arctic-Shift (r/fuckxavier) khi meme-api không đủ ảnh mới cho nhịp 6 bài/ngày
    before_ts: Optional[int] = None
    for _ in range(15):
        if len(saved) >= limit:
            break
        api_url = "https://arctic-shift.photon-reddit.com/api/posts/search?subreddit=fuckxavier&limit=100&sort=desc"
        if before_ts is not None:
            api_url += f"&before={before_ts}"
        try:
            req = urllib.request.Request(api_url, headers=ua_headers)
            with urllib.request.urlopen(req, timeout=15) as r:
                rows = json.loads(r.read().decode("utf-8")).get("data") or []
        except Exception:
            break
        if not rows:
            break
        min_ts: Optional[int] = None
        for row in rows:
            ts = row.get("created_utc")
            if isinstance(ts, (int, float)):
                ts_i = int(ts)
                if min_ts is None or ts_i < min_ts:
                    min_ts = ts_i
            if len(saved) >= limit:
                break
            if row.get("over_18") or row.get("spoiler"):
                continue
            _try_save(str(row.get("url") or ""))
        if min_ts is None or (before_ts is not None and min_ts >= before_ts):
            break
        before_ts = min_ts

    return saved


# ---------------------------------------------------------------------------
# 3. Vision AI phân tích ảnh + khoanh crop + dịch hài bản địa
# ---------------------------------------------------------------------------

def _trim_dark_margins(im: Image.Image) -> Image.Image:
    """Tự động cắt bỏ viền đen thừa của screenshot điện thoại (trên/dưới/trái/phải) trước khi phân tích."""
    arr = np.array(im.convert("RGB"))
    # Hàng/cột có độ sáng trung bình > 14 mới coi là nội dung thật
    row_ok = arr.mean(axis=(1, 2)) > 14
    col_ok = arr.mean(axis=(0, 2)) > 14
    if not row_ok.any() or not col_ok.any():
        return im
    ys = np.where(row_ok)[0]
    xs = np.where(col_ok)[0]
    y0, y1 = int(ys[0]), int(ys[-1]) + 1
    x0, x1 = int(xs[0]), int(xs[-1]) + 1
    if (x1 - x0) >= im.width * 0.35 and (y1 - y0) >= im.height * 0.25:
        return im.crop((x0, y0, x1, y1))
    return im


def _make_grid_preview(img_path: Path) -> bytes:
    """Vẽ lưới tọa độ 0..100% lên bản đã cắt viền đen để Vision AI khoanh crop & text box chuẩn từng %."""
    im = _trim_dark_margins(Image.open(img_path).convert("RGB"))
    im.thumbnail((840, 840), Image.Resampling.LANCZOS)
    w, h = im.size
    draw = ImageDraw.Draw(im)
    for pct in range(10, 100, 10):
        x = int(w * pct / 100)
        y = int(h * pct / 100)
        draw.line([(x, 0), (x, h)], fill=(255, 220, 0), width=1)
        draw.line([(0, y), (w, y)], fill=(255, 220, 0), width=1)
        draw.rectangle([(x + 2, 2), (x + 26, 16)], fill=(0, 0, 0))
        draw.text((x + 4, 3), str(pct), fill=(255, 230, 0))
        draw.rectangle([(2, y + 2), (26, y + 16)], fill=(0, 0, 0))
        draw.text((4, y + 3), str(pct), fill=(255, 230, 0))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=82)
    return buf.getvalue()


def _call_gemini_json(parts: List[Dict[str, Any]], api_key: str) -> Any:
    """Gọi Gemini Vision trả JSON, tự retry khi 429 RPM và fallback sang gemini-2.5-flash-lite."""
    import time
    import urllib.error

    body = json.dumps({
        "contents": [{"parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.35},
    }).encode("utf-8")

    last_err: Any = None
    for model in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        for attempt in range(3):
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    data = json.loads(r.read().decode("utf-8"))
                txt = data["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(txt)
            except urllib.error.HTTPError as exc:
                last_err = f"{model}: HTTP {exc.code} {exc.reason}"
                if exc.code in (429, 503) and attempt < 2:
                    time.sleep(5 * (attempt + 1))
                    continue
                break
            except Exception as exc:
                last_err = f"{model}: {exc}"
                break
    raise RuntimeError(f"Gemini Vision lỗi: {last_err}")


def analyze_memes_batch(
    img_paths: List[Path],
    lang: str = "KR",
    llm_order: Optional[List[str]] = None,
    timeout_s: int = 600,
) -> List[Optional[Dict[str, Any]]]:
    """Phân tích cả lô ảnh meme theo thứ tự nguồn AI (mặc định: antigravity -> gemini_web -> gemini_api).

    Tái sử dụng trực tiếp hàng đợi Antigravity (`transform_script.request_script`) và Gemini Web xoay phiên
    (`transform_script.ask_gemini`) của hệ thống; chỉ rơi về `gemini_api` khi 2 nguồn trên không chạy.
    """
    if not img_paths:
        return []

    cfg = LANG_CONFIG.get(lang.upper(), LANG_CONFIG["KR"])
    grid_dir = Path(getattr(paths, "STORAGE_DIR", Path(__file__).resolve().parent / "storage")) / "xavier_grids"
    grid_dir.mkdir(parents=True, exist_ok=True)
    grid_files: List[Path] = []
    for i, img_p in enumerate(img_paths):
        gf = grid_dir / f"{img_p.stem}_{i}_grid.jpg"
        gf.write_bytes(_make_grid_preview(img_p))
        grid_files.append(gf)

    base_rules = f"""You are a viral YouTube Shorts / TikTok meme editor (like Korean channel '밈아카이브').
You are given {len(img_paths)} Xavier meme images in order (index 0 to {len(img_paths) - 1}). Each image has a yellow 10% coordinate grid overlaid (0..100% left-to-right and top-to-bottom).

Return ONE valid JSON object with key "items" containing an array of EXACTLY {len(img_paths)} objects (one per input image in the same order):
{{
  "items": [
    {{
      "index": 0,
      "is_safe_xavier": true/false,
      "reject_reason": "",
      "image_crop_pct": [x0, y0, x1, y1],
      "in_image_overlays": [
        {{"box": [x0, y0, x1, y1], "text": "<translated short text>", "style": "impact" or "whitebox"}}
      ],
      "setup_title": "<short funny title/setup in {cfg['lang_name']}>",
      "xavier_lines": ["<Xavier's savage punchline in {cfg['lang_name']}>"],
      "sfx_mid": "whoa" | "suspense" | "huh" | "ding",
      "sfx_end": "boom" | "punch" | "laugh"
    }}
  ]
}}

CRITICAL RULES:
1. Set "is_safe_xavier": false ONLY if ANY of these apply:
   - sexual/NSFW visuals (sex toys, suggestive veggies/hands, nudity) or graphic violence,
   - Xavier's comment is an IMAGE/MEME PICTURE (e.g., Winnie the Pooh or reaction pic) instead of actual written text,
   - non-English text (e.g. Spanish) or unreadable tiny text,
   - there is NO written Xavier / Pakalu Papito reply or punchline at all in the image.
   (NOTE: Both photo-based memes AND tweet/post screenshots WITH a funny written Xavier or Pakalu Papito reply/joke ARE valid — keep them!)
2. "image_crop_pct" [x0, y0, x1, y1] MUST keep FULL width [0, y0, 100, y1] unless there is obvious empty padding — NEVER slice off letters or faces on the left/right edges! Strictly cut OFF the white header caption above the photo and the Xavier comment box below the photo.
3. ONLY if the setup image contains text sitting on a SOLID FLAT single-color background (like a white whiteboard, solid white comic panel, or blank speech bubble), put that region in "in_image_overlays" with `"style": "whitebox"` and translated text. NEVER cover or blur real photographs (keep real photos 100% intact and crisp, put the translation in "setup_title" on the top white bar instead!). Otherwise return [].
4. "setup_title": short, catchy, natural spoken phrase in {cfg['lang_name']} (max 22 chars for Korean/Japanese, max 40 chars for English/German/Vietnamese). NO emojis, NO hashtags, NO unpronounceable consonant-only slang like "ㅂㅂ" or "ㅋㅋ".
5. "xavier_lines": 1 line (or 2 short lines if Xavier has a 2-beat comeback, max 24 chars each for KR/JP). Faithful to Xavier's ACTUAL written joke in the image — NEVER invent a joke if Xavier only posted a picture! Natural, deadpan, savage tone in {cfg['lang_name']}. NO emojis, NO "Xavier:" prefix, NO consonant-only slang.
6. Choose "sfx_mid" and "sfx_end" to match the comedic beat."""

    order = llm_order or [
        x.strip().lower()
        for x in os.environ.get("TOKMATRIX_XAVIER_LLM", "gemini_web,gemini_api").split(",")
        if x.strip()
    ]
    res: Any = None
    errors: List[str] = []
    for src in order:
        try:
            if src == "antigravity":
                from bkt_web import transform_script
                files_list = "\n".join(f"  - index {i} ({img_paths[i].name}): {gf}" for i, gf in enumerate(grid_files))
                ag_prompt = f"Read these Xavier meme grid images before answering:\n{files_list}\n\n{base_rules}"
                res = transform_script.request_script(ag_prompt, lang=lang.lower(), timeout_s=timeout_s)
            elif src in ("gemini_web", "gemini"):
                from bkt_web import chatgpt_web, transform_script
                if not any(chatgpt_web._reachable(chatgpt_web.PROVIDERS[n]["cdp"]) for n in chatgpt_web.GEMINI_NAMES):
                    raise RuntimeError("không có cổng CDP Gemini Web khả dụng")
                res = transform_script.ask_gemini(base_rules, [str(gf) for gf in grid_files])
            elif src == "gemini_api":
                api_key = key_vault.get_key("ai.gemini") or os.environ.get("GEMINI_API_KEY", "")
                if not api_key:
                    raise RuntimeError("thiếu key ai.gemini")
                parts: List[Dict[str, Any]] = [{"text": base_rules}]
                for i, gf in enumerate(grid_files):
                    parts.append({"text": f"Image index {i} ({img_paths[i].name}):"})
                    parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(gf.read_bytes()).decode("ascii")}})
                res = _call_gemini_json(parts, api_key)
            else:
                continue
            items_chk = res.get("items") if isinstance(res, dict) else (res if isinstance(res, list) else [])
            if items_chk:
                print(f"[xavier] phân tích Vision xong qua nguồn: {src}", flush=True)
                break
            errors.append(f"{src}: JSON thiếu items")
            res = None
        except Exception as exc:
            errors.append(f"{src}: {str(exc)[:140]}")
            res = None

    if res is None:
        raise RuntimeError("Không nguồn AI nào phân tích được ảnh meme — " + " | ".join(errors))

    items = res.get("items") if isinstance(res, dict) else (res if isinstance(res, list) else [])
    by_idx: Dict[int, Dict[str, Any]] = {}
    for pos, it in enumerate(items or []):
        if isinstance(it, dict) and "image_crop_pct" in it:
            idx = int(it.get("index", pos)) if str(it.get("index", "")).isdigit() else pos
            by_idx[idx] = it
    return [by_idx.get(i) for i in range(len(img_paths))]


def analyze_meme_image(img_path: Path, lang: str = "KR", llm_order: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    """Phân tích đơn lẻ 1 ảnh meme qua analyze_memes_batch."""
    out = analyze_memes_batch([img_path], lang=lang, llm_order=llm_order)
    return out[0] if out else None


# ---------------------------------------------------------------------------
# 4. Âm thanh: Edge TTS 2 giọng + Bộ SFX Meme tổng hợp (48kHz stereo WAV)
# ---------------------------------------------------------------------------

def _write_wav(path: Path, samples: np.ndarray, sr: int = 48000) -> Path:
    s = np.clip(samples, -0.98, 0.98)
    pcm = (s * 32767.0).astype(np.int16)
    stereo = np.column_stack((pcm, pcm)).ravel()
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(stereo.tobytes())
    return path


def _build_sfx_wav(kind: str, out_path: Path, sr: int = 48000) -> float:
    """Tổng hợp bộ SFX meme không dính bản quyền (Vine Boom, Suspense, Whoa, Huh, Ding, Punch, Explosion)."""
    rng = np.random.default_rng(abs(hash(kind)) % (2**31))

    if kind == "boom":
        dur = 0.72
        t = np.linspace(0, dur, int(sr * dur), endpoint=False)
        freq = 36.0 + 95.0 * np.exp(-t * 15.0)
        phase = 2 * np.pi * np.cumsum(freq) / sr
        sub = np.sin(phase) * np.exp(-t * 4.2)
        harm = 0.45 * np.tanh(2.8 * np.sin(phase * 2.0)) * np.exp(-t * 9.0)
        click = rng.normal(0, 0.35, len(t)) * np.exp(-t * 90.0)
        sig = 0.85 * (sub + harm + click)
    elif kind == "explosion":
        dur = 1.05
        t = np.linspace(0, dur, int(sr * dur), endpoint=False)
        freq = 28.0 + 110.0 * np.exp(-t * 10.0)
        sub = np.sin(2 * np.pi * np.cumsum(freq) / sr) * np.exp(-t * 3.0)
        noise = rng.normal(0, 1.0, len(t))
        # Low-pass moving average để tiếng nổ trầm dày
        kern = np.ones(18) / 18.0
        rumble = np.convolve(noise, kern, mode="same") * np.exp(-t * 3.6) * 2.2
        crack = rng.normal(0, 0.5, len(t)) * np.exp(-t * 28.0)
        sig = 0.85 * np.tanh(1.6 * (sub * 0.9 + rumble + crack))
    elif kind == "suspense":
        # 2 nốt pizzicato huyền bí kiểu thám tử
        dur = 0.70
        t = np.linspace(0, dur, int(sr * dur), endpoint=False)
        sig = np.zeros_like(t)
        for start_s, f0 in ((0.0, 293.66), (0.28, 277.18)):
            mask = t >= start_s
            dt = t[mask] - start_s
            tone = (np.sin(2 * np.pi * f0 * dt) + 0.35 * np.sin(2 * np.pi * f0 * 2.0 * dt)
                    + 0.15 * np.sin(2 * np.pi * f0 * 1.498 * dt))
            sig[mask] += 0.55 * tone * np.exp(-dt * 8.5)
    elif kind == "whoa":
        # Slide-up vui tai kiểu hoạt hình/meme
        dur = 0.58
        t = np.linspace(0, dur, int(sr * dur), endpoint=False)
        f = 340.0 + 520.0 * np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 0.7
        ph = 2 * np.pi * np.cumsum(f) / sr
        env = np.sin(np.pi * t / dur) ** 0.6 * np.exp(-t * 1.6)
        sig = 0.55 * (np.sin(ph) + 0.30 * np.sin(2 * ph)) * env
    elif kind == "huh":
        # Âm hỏi ngắn nhanh ("huh?")
        dur = 0.42
        t = np.linspace(0, dur, int(sr * dur), endpoint=False)
        f = 220.0 + 360.0 * (t / dur) ** 1.4
        ph = 2 * np.pi * np.cumsum(f) / sr
        env = np.sin(np.pi * t / dur) ** 0.5
        sig = 0.55 * (np.sin(ph) + 0.4 * np.sin(2 * ph)) * env
    elif kind == "ding":
        dur = 0.45
        t = np.linspace(0, dur, int(sr * dur), endpoint=False)
        sig = 0.50 * (np.sin(2 * np.pi * 1046.5 * t) + 0.4 * np.sin(2 * np.pi * 1567.98 * t)) * np.exp(-t * 8.0)
    elif kind == "laugh":
        # Nhịp comic 3 nốt bật nảy kiểu rimshot/chọc cười
        dur = 0.62
        t = np.linspace(0, dur, int(sr * dur), endpoint=False)
        sig = np.zeros_like(t)
        for st, f0 in ((0.0, 520.0), (0.14, 440.0), (0.30, 660.0)):
            m = t >= st
            dt = t[m] - st
            sig[m] += 0.48 * np.sin(2 * np.pi * f0 * dt) * np.exp(-dt * 14.0)
    else:  # "punch" — tiếng pop/slap giòn chuyển cảnh
        dur = 0.48
        t = np.linspace(0, dur, int(sr * dur), endpoint=False)
        f = 65.0 + 260.0 * np.exp(-t * 32.0)
        body = np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-t * 10.0)
        snap = rng.normal(0, 0.55, len(t)) * np.exp(-t * 55.0)
        sig = 0.78 * np.tanh(1.5 * (body + snap))

    _write_wav(out_path, sig, sr)
    return dur


async def _edge_tts_save(text: str, voice: str, rate: str, pitch: str, out_mp3: Path) -> None:
    import edge_tts
    comm = edge_tts.Communicate(text, voice=voice, rate=rate, pitch=pitch)
    await comm.save(str(out_mp3))


def _tts_to_clean_wav(text: str, voice: str, rate: str, pitch: str, work: Path, stem: str) -> Tuple[Path, float]:
    """Sinh giọng TTS và cắt gọn khoảng lặng thừa đầu/cuối để nhịp đọc sắc như kênh YouTube mẫu."""
    mp3 = work / f"{stem}.mp3"
    wav = work / f"{stem}.wav"
    asyncio.run(_edge_tts_save(text, voice, rate, pitch, mp3))
    cmd = [
        "ffmpeg", "-y", "-i", str(mp3),
        "-af", "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-42dB,areverse,silenceremove=start_periods=1:start_silence=0.05:start_threshold=-42dB,areverse,aresample=48000",
        "-ac", "2", "-ar", "48000", str(wav),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    dur = _probe_dur(wav)
    if dur < 0.25:  # Phòng trường hợp câu quá ngắn bị cắt sạch
        subprocess.run(["ffmpeg", "-y", "-i", str(mp3), "-ac", "2", "-ar", "48000", str(wav)], check=True, capture_output=True)
        dur = _probe_dur(wav)
    return wav, dur


def _probe_dur(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True,
    )
    try:
        return float((r.stdout or "0").strip())
    except ValueError:
        return 0.0


# ---------------------------------------------------------------------------
# 5. Dựng khung hình Pillow chuẩn style 밈아카이브 (1080×1920)
# ---------------------------------------------------------------------------

def _load_xavier_avatar(size: int = 104) -> Image.Image:
    if DEFAULT_AVATAR.is_file():
        return Image.open(DEFAULT_AVATAR).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    # Fallback vẽ avatar tròn tối giản nếu chưa có file asset
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((0, 0, size - 1, size - 1), fill=(235, 220, 195, 255))
    f = _load_font(int(size * 0.55), "heavy", "EN")
    bb = d.textbbox((0, 0), "X", font=f)
    d.text(((size - (bb[2] - bb[0])) // 2, (size - (bb[3] - bb[1])) // 2 - 4), "X", fill=(40, 40, 40, 255), font=f)
    return im


def _trim_white_header_band(im: Image.Image) -> Image.Image:
    """Tự động cắt sạch dải tiêu đề nền trắng chữ tiếng Anh ở mép trên ảnh meme (tránh trùng với thanh tiêu đề đã dịch)."""
    arr = np.array(im.convert("RGB"))
    h, w, _ = arr.shape
    if h < 120 or w < 120:
        return im
    # Hàng header nền trắng có >=70% số pixel là trắng tinh (>235), kể cả khi chữ đậm nằm sát lề
    white_frac = ((arr[:, :, 0] > 235) & (arr[:, :, 1] > 235) & (arr[:, :, 2] > 235)).mean(axis=1)
    header_row = white_frac > 0.70
    if not header_row[:4].any():
        return im
    non_hdr = np.where(~header_row)[0]
    if len(non_hdr) == 0:
        return im
    cut_y = int(non_hdr[0])
    if 18 <= cut_y <= int(h * 0.40):
        return im.crop((0, cut_y, w, h))
    return im


def _prepare_setup_photo(
    img_path: Path,
    crop_pct: List[float],
    overlays: List[Dict[str, Any]],
    lang: str,
    max_w: int = 1020,
    max_h: int = 860,
) -> Image.Image:
    """Cắt chính xác phần ảnh trên + dịch đè chữ trong ảnh (nếu có) + phóng nét Lanczos."""
    orig = _trim_dark_margins(Image.open(img_path).convert("RGB"))
    ow, oh = orig.size
    x0, y0, x1, y1 = [max(0.0, min(100.0, float(v))) for v in (crop_pct or [0, 0, 100, 75])]
    # Giữ đủ bề ngang nếu AI chỉ hơi cắt nhích vào mép (<8%) để không bao giờ cụt chữ trái/phải
    if x0 < 8.0:
        x0 = 0.0
    if x1 > 92.0:
        x1 = 100.0
    if x1 - x0 < 20 or y1 - y0 < 15:
        x0, y0, x1, y1 = 0.0, 0.0, 100.0, 75.0
    cx0, cy0, cx1, cy1 = int(ow * x0 / 100), int(oh * y0 / 100), int(ow * x1 / 100), int(oh * y1 / 100)
    cropped = orig.crop((cx0, cy0, cx1, cy1))
    if not overlays:
        cropped = _trim_white_header_band(cropped)

    # Vẽ đè chữ đã dịch cho các chữ nằm trong ảnh gốc (vd Impact meme caption)
    if overlays:
        cw, ch = cropped.size
        # Phóng trước lên kích thước đích để chữ dịch đè luôn siêu sắc nét!
        scale = min(max_w / max(1, cw), max_h / max(1, ch))
        tw, th = max(2, int(cw * scale)), max(2, int(ch * scale))
        cropped = cropped.resize((tw, th), Image.Resampling.LANCZOS)
        draw = ImageDraw.Draw(cropped)
        for ov in overlays:
            box = ov.get("box") or []
            txt = str(ov.get("text") or "").strip()
            if len(box) != 4 or not txt:
                continue
            bx0, by0, bx1, by1 = [float(v) for v in box]
            # Chuyển tọa độ % của ảnh gốc sang pixel trên ảnh đã crop & resize
            px0 = int(max(0.0, (bx0 - x0) / max(1.0, x1 - x0)) * tw)
            py0 = int(max(0.0, (by0 - y0) / max(1.0, y1 - y0)) * th)
            px1 = int(min(1.0, (bx1 - x0) / max(1.0, x1 - x0)) * tw)
            py1 = int(min(1.0, (by1 - y0) / max(1.0, y1 - y0)) * th)
            bw, bh = px1 - px0, py1 - py0
            if bw < 30 or bh < 18:
                continue
            style = str(ov.get("style") or "whitebox").lower()
            if style != "whitebox":
                # Không làm mờ hoặc che mảng lên ảnh chụp thật — giữ nguyên 100% nội dung gốc sắc nét
                continue
            # Chỉ đè nền phẳng khi viền quanh hộp thật sự là nền đơn sắc (tránh che mất ảnh chụp)
            border_px = np.concatenate([
                np.array(cropped.crop((px0, py0, px1, min(th, py0 + 3)))).reshape(-1, 3),
                np.array(cropped.crop((px0, max(0, py1 - 3), px1, py1))).reshape(-1, 3),
            ], axis=0)
            if border_px.size == 0 or float(border_px.std(axis=0).mean()) > 26.0:
                continue
            med = tuple(int(v) for v in np.median(border_px, axis=0))
            luma = 0.299 * med[0] + 0.587 * med[1] + 0.114 * med[2]
            fill_bg = (255, 255, 255) if luma > 235 else med
            fg = (15, 15, 15) if luma > 125 else (255, 255, 255)
            draw.rectangle([(px0, py0), (px1, py1)], fill=fill_bg)
            fsize = max(24, min(52, int(bh * 0.42)))
            font = _load_font(fsize, "bold", lang)
            lines = _wrap_text(draw, txt, font, int(bw * 0.92))
            lh = int(fsize * 1.2)
            sy = py0 + max(0, (bh - lh * len(lines)) // 2)
            for li, ln in enumerate(lines):
                lw = draw.textlength(ln, font=font)
                draw.text((px0 + (bw - lw) / 2, sy + li * lh), ln, font=font, fill=fg)
        return cropped

    cw, ch = cropped.size
    scale = min(max_w / max(1, cw), max_h / max(1, ch))
    return cropped.resize((max(2, int(cw * scale)), max(2, int(ch * scale))), Image.Resampling.LANCZOS)


def _render_frame(
    photo: Image.Image,
    setup_title: str,
    xavier_lines_visible: List[str],
    lang: str,
    banner_top: str,
    banner_bot: str,
    avatar: Image.Image,
    explosion_alpha: float = 0.0,
) -> Image.Image:
    """Vẽ 1 khung hình 1080×1920 sắc nét theo đúng bố cục bản YouTube mẫu."""
    cfg = LANG_CONFIG.get(lang.upper(), LANG_CONFIG["KR"])
    canvas = Image.new("RGB", (W, H), (0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    # 1. Banner cố định trên cùng (2 dòng: trắng + xanh neon #55FF33)
    f_b1 = _load_font(76, "heavy", lang)
    f_b2 = _load_font(82, "heavy", lang)
    w1 = draw.textlength(banner_top, font=f_b1)
    draw.text(((W - w1) / 2, 118), banner_top, font=f_b1, fill=(255, 255, 255))
    w2 = draw.textlength(banner_bot, font=f_b2)
    draw.text(((W - w2) / 2, 204), banner_bot, font=f_b2, fill=(92, 255, 58))

    # 2. Dải tiêu đề trắng ngang (giống hệt thanh trắng của 밈아카이브)
    f_sub = _load_font(50, "heavy", lang)
    sub_lines = _wrap_text(draw, setup_title, f_sub, W - 76)[:2]
    bar_h = 92 if len(sub_lines) == 1 else 148
    bar_y = 312
    draw.rectangle([(0, bar_y), (W, bar_y + bar_h)], fill=(255, 255, 255))
    lh_sub = 58
    sy = bar_y + (bar_h - lh_sub * len(sub_lines)) // 2 - 2
    for i, ln in enumerate(sub_lines):
        lw = draw.textlength(ln, font=f_sub)
        draw.text(((W - lw) / 2, sy + i * lh_sub), ln, font=f_sub, fill=(15, 15, 15))

    # 3. Khung ảnh setup ở giữa
    photo_y = bar_y + bar_h + 10
    photo_x = (W - photo.width) // 2
    canvas.paste(photo, (photo_x, photo_y))

    # 4. Hộp comment Xavier bên dưới (chỉ vẽ khi đã tới nhịp reveal!)
    if xavier_lines_visible:
        card_w = min(1020, max(photo.width, 940))
        card_x = (W - card_w) // 2
        card_y = photo_y + photo.height + 12

        f_name = _load_font(36, "heavy", "EN")
        f_body = _load_font(46, "bold", lang)
        f_meta = _load_font(26, "semibold", lang)

        av_sz = 112
        pad_x = 24
        text_x = card_x + pad_x + av_sz + 22
        text_max_w = card_x + card_w - pad_x - text_x

        wrapped_all: List[str] = []
        for xl in xavier_lines_visible:
            wrapped_all.extend(_wrap_text(draw, xl, f_body, text_max_w))

        body_lh = 58
        body_h = len(wrapped_all) * body_lh
        content_h = max(av_sz, 48 + body_h + 40)
        card_h = content_h + 44

        # Nền trắng + viền đỏ đặc trưng meme Xavier
        draw.rounded_rectangle([(card_x, card_y), (card_x + card_w, card_y + card_h)], radius=14, fill=(255, 255, 255), outline=(218, 42, 34), width=7)

        # Avatar tròn Xavier
        av_res = avatar.resize((av_sz, av_sz), Image.Resampling.LANCZOS)
        canvas.paste(av_res, (card_x + pad_x, card_y + 22), av_res)

        # Tên "Xavier" + nội dung punchline
        ty = card_y + 20
        draw.text((text_x, ty), "Xavier", font=f_name, fill=(32, 32, 32))
        ty += 46
        for ln in wrapped_all:
            draw.text((text_x, ty), ln, font=f_body, fill=(10, 10, 10))
            ty += body_lh
        draw.text((text_x, ty + 8), cfg["like_reply"], font=f_meta, fill=(135, 140, 150))

    # 5. Hiệu ứng flash/nổ sáng ở meme kết cuối video
    if explosion_alpha > 0.01:
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        cx, cy = W // 2, photo_y + photo.height // 2 + 80
        for rad, col in (
            (int(680 * explosion_alpha), (255, 140, 20, int(110 * explosion_alpha))),
            (int(480 * explosion_alpha), (255, 220, 70, int(175 * explosion_alpha))),
            (int(290 * explosion_alpha), (255, 255, 235, int(230 * explosion_alpha))),
        ):
            if rad > 4:
                od.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=col)
        ov = ov.filter(ImageFilter.GaussianBlur(radius=32))
        canvas = Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB")

    return canvas


def _still_to_clip(img_path: Path, wav_path: Path, dur: float, out_mp4: Path, zoom_to: float = 1.03, shake: bool = False) -> None:
    """Biến 1 khung PNG + audio WAV thành clip MP4 30fps mượt (zoom nhẹ / rung nhẹ khi punchline)."""
    frames = max(2, int(round(dur * FPS)))
    if shake:
        # Micro-shake 5 frame đầu (0.16s) rồi giữ zoom nhẹ
        vf = (
            f"scale=1120:1992,crop=1080:1920:"
            f"'20+if(lt(n,6),sin(n*2.7)*14*(1-n/6),0)':"
            f"'36+if(lt(n,6),cos(n*3.1)*14*(1-n/6),0)',"
            f"fps={FPS},format=yuv420p"
        )
    elif zoom_to > 1.001:
        dz = (zoom_to - 1.0) / frames
        vf = (
            f"zoompan=z='min({zoom_to:.4f},1+{dz:.6f}*on)':"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s={W}x{H}:fps={FPS},format=yuv420p"
        )
    else:
        vf = f"fps={FPS},format=yuv420p"

    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-t", f"{dur:.3f}", "-i", str(img_path),
        "-i", str(wav_path),
        "-vf", vf,
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-t", f"{dur:.3f}",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def _concat_wavs(wavs: List[Path], out_wav: Path, gap_s: float = 0.0) -> float:
    parts: List[np.ndarray] = []
    sr = 48000
    gap = np.zeros(int(sr * gap_s), dtype=np.float32) if gap_s > 0 else None
    for idx, p in enumerate(wavs):
        with wave.open(str(p), "rb") as wf:
            ch = wf.getnchannels()
            raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
            mono = raw.reshape(-1, ch).mean(axis=1) if ch > 1 else raw
        parts.append(mono)
        if gap is not None and idx + 1 < len(wavs):
            parts.append(gap)
    merged = np.concatenate(parts) if parts else np.zeros(sr // 4, dtype=np.float32)
    _write_wav(out_wav, merged, sr)
    return len(merged) / sr


def build_xavier_video(
    meme_items: List[Tuple[Path, Dict[str, Any]]],
    out_mp4: Path,
    lang: str = "KR",
    banner_top: str = "",
    banner_bot: str = "",
) -> Dict[str, Any]:
    """Dựng video hoàn chỉnh 1080×1920 từ danh sách (ảnh, kịch bản Vision JSON)."""
    lang = lang.upper()
    cfg = LANG_CONFIG.get(lang, LANG_CONFIG["KR"])
    b_top = banner_top or cfg["banner_top"]
    b_bot = banner_bot or cfg["banner_bot"]
    avatar = _load_xavier_avatar(108)

    work = Path(tempfile.mkdtemp(prefix="xavier_build_"))
    try:
        sfx_cache: Dict[str, Tuple[Path, float]] = {}

        def get_sfx(kind: str) -> Tuple[Path, float]:
            k = kind if kind in ("whoa", "suspense", "huh", "ding", "boom", "punch", "laugh", "explosion") else "boom"
            if k not in sfx_cache:
                p = work / f"sfx_{k}.wav"
                d = _build_sfx_wav(k, p)
                sfx_cache[k] = (p, d)
            return sfx_cache[k]

        clips: List[Path] = []
        summary_memes: List[Dict[str, Any]] = []

        for m_idx, (img_path, plan) in enumerate(meme_items):
            is_last = (m_idx == len(meme_items) - 1)
            setup_title = str(plan.get("setup_title") or "").strip()
            xlines = [str(x).strip() for x in (plan.get("xavier_lines") or []) if str(x).strip()][:2]
            if not setup_title or not xlines:
                continue

            photo = _prepare_setup_photo(
                img_path,
                plan.get("image_crop_pct") or [0, 0, 100, 75],
                plan.get("in_image_overlays") or [],
                lang=lang,
            )

            # 1) Phase Setup: giọng nữ đọc tiêu đề + SFX chờ (chưa hiện hộp Xavier)
            f_setup_png = work / f"m{m_idx}_setup.png"
            _render_frame(photo, setup_title, [], lang, b_top, b_bot, avatar).save(f_setup_png)
            w_setup, _ = _tts_to_clean_wav(setup_title, cfg["setup_voice"], cfg["setup_rate"], cfg["setup_pitch"], work, f"m{m_idx}_setup_tts")
            w_mid, _ = get_sfx(str(plan.get("sfx_mid") or "whoa"))
            w_seg1 = work / f"m{m_idx}_seg1.wav"
            d_seg1 = _concat_wavs([w_setup, w_mid], w_seg1, gap_s=0.10)
            c1 = work / f"m{m_idx}_c1.mp4"
            # Giữ banner + thanh trắng cố định 100% (không zoom cả khung gây nhảy banner giữa Setup & Reveal)
            _still_to_clip(f_setup_png, w_seg1, d_seg1, c1, zoom_to=1.0)
            clips.append(c1)

            # 2) Phase Reveal Xavier (1 hoặc 2 bước bung tuần tự!)
            shown: List[str] = []
            for li, xline in enumerate(xlines):
                shown.append(xline)
                is_final_line = (li == len(xlines) - 1)
                f_rev_png = work / f"m{m_idx}_rev{li}.png"
                _render_frame(photo, setup_title, list(shown), lang, b_top, b_bot, avatar).save(f_rev_png)
                w_xav, _ = _tts_to_clean_wav(xline, cfg["xavier_voice"], cfg["xavier_rate"], cfg["xavier_pitch"], work, f"m{m_idx}_xav{li}")
                if is_final_line:
                    end_sfx_kind = "explosion" if is_last else str(plan.get("sfx_end") or "boom")
                    w_end, d_end = get_sfx(end_sfx_kind)
                    if is_last:
                        # Meme cuối: đọc xong rồi bung flash nổ riêng!
                        c_x = work / f"m{m_idx}_cx{li}.mp4"
                        w_x_pad = work / f"m{m_idx}_xav{li}_pad.wav"
                        d_x = _concat_wavs([w_xav], w_x_pad, gap_s=0.0)
                        _still_to_clip(f_rev_png, w_x_pad, d_x + 0.08, c_x, zoom_to=1.0, shake=False)
                        clips.append(c_x)

                        f_exp_png = work / f"m{m_idx}_exp.png"
                        _render_frame(photo, setup_title, list(shown), lang, b_top, b_bot, avatar, explosion_alpha=0.92).save(f_exp_png)
                        c_exp = work / f"m{m_idx}_cexp.mp4"
                        _still_to_clip(f_exp_png, w_end, d_end, c_exp, zoom_to=1.0, shake=True)
                        clips.append(c_exp)
                    else:
                        w_rev_all = work / f"m{m_idx}_rev{li}_all.wav"
                        d_rev = _concat_wavs([w_xav, w_end], w_rev_all, gap_s=0.08)
                        c_x = work / f"m{m_idx}_cx{li}.mp4"
                        _still_to_clip(f_rev_png, w_rev_all, d_rev, c_x, zoom_to=1.0, shake=False)
                        clips.append(c_x)
                else:
                    c_x = work / f"m{m_idx}_cx{li}.mp4"
                    _still_to_clip(f_rev_png, w_xav, _probe_dur(w_xav) + 0.12, c_x, zoom_to=1.0, shake=False)
                    clips.append(c_x)

            summary_memes.append({
                "image": img_path.name,
                "setup_title": setup_title,
                "xavier_lines": xlines,
                "sfx_mid": plan.get("sfx_mid"),
                "sfx_end": "explosion" if is_last else plan.get("sfx_end"),
            })

        if not clips:
            raise RuntimeError("Không dựng được clip nào từ danh sách meme")

        concat_txt = work / "concat.txt"
        concat_txt.write_text("\n".join(f"file '{c.as_posix()}'" for c in clips), encoding="utf-8")
        raw_mp4 = work / "raw_concat.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(raw_mp4)],
            check=True, capture_output=True,
        )
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        # Chuẩn hóa âm lượng -14 LUFS + tối ưu faststart cho TikTok/YouTube Shorts
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(raw_mp4),
                "-c:v", "copy",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                "-movflags", "+faststart",
                str(out_mp4),
            ],
            check=True, capture_output=True,
        )
        return {
            "ok": True,
            "output": str(out_mp4),
            "duration_sec": round(_probe_dur(out_mp4), 2),
            "memes_count": len(summary_memes),
            "memes": summary_memes,
            "lang": lang,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


def auto_produce(
    out_mp4: Path,
    source: str = "auto",
    input_dir: Optional[Path] = None,
    lang: str = "KR",
    count: int = 4,
    banner_top: str = "",
    banner_bot: str = "",
    llm_order: Optional[List[str]] = None,
    plan_json: Optional[Path] = None,
    used_hashes_file: Optional[Path] = None,
) -> Dict[str, Any]:
    """Chạy tự động trọn gói: lấy ảnh -> Antigravity/Vision phân tích & lọc an toàn -> lồng tiếng 2 giọng + SFX -> xuất MP4."""
    tmp_dl = Path(tempfile.mkdtemp(prefix="xavier_src_"))
    try:
        # Đọc danh sách SHA-256 đã dùng trước khi tải nguồn để fetch đủ ảnh mới ngay từ đầu
        prior_used: set[str] = set()
        if used_hashes_file and Path(used_hashes_file).is_file():
            try:
                prior_used = set(json.loads(Path(used_hashes_file).read_text(encoding="utf-8")))
            except Exception:
                prior_used = set()

        candidates: List[Path] = []
        if input_dir and Path(input_dir).is_dir():
            candidates = sorted(
                p for p in Path(input_dir).iterdir()
                if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
            )
        elif "instagram.com" in source or source == "instagram":
            candidates = fetch_instagram_memes(source if "instagram.com" in source else "the_real_xaviers_world", tmp_dl, limit=max(16, count * 4))
            if not candidates:
                candidates = fetch_public_xavier_memes(tmp_dl, limit=max(16, count * 4), skip_hashes=prior_used)
        else:
            if source == "auto":
                candidates = fetch_instagram_memes("the_real_xaviers_world", tmp_dl, limit=max(16, count * 4))
            if not candidates:
                candidates = fetch_public_xavier_memes(tmp_dl, limit=max(16, count * 4), skip_hashes=prior_used)

        if not candidates:
            raise RuntimeError("Không lấy được ảnh meme Xavier nào từ nguồn đã chọn")

        # Khử trùng theo nội dung SHA-256 + loại ảnh đã dùng ở các tập trước của kênh
        unique_cands: List[Path] = []
        cand_sha: Dict[Path, str] = {}
        seen_sha: set[str] = set(prior_used)
        for p in candidates:
            sha = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            if sha not in seen_sha:
                seen_sha.add(sha)
                cand_sha[p] = sha
                unique_cands.append(p)

        picked: List[Tuple[Path, Dict[str, Any]]] = []
        seen_titles: set[str] = set()
        if plan_json and Path(plan_json).is_file():
            # Cho phép Antigravity truyền thẳng kịch bản JSON đã tự soi ảnh (0 gọi API ngoài)
            raw_plan = json.loads(Path(plan_json).read_text(encoding="utf-8"))
            items = raw_plan.get("items") if isinstance(raw_plan, dict) else raw_plan
            by_name = {p.name: p for p in unique_cands}
            for it in (items or []):
                if len(picked) >= count or not isinstance(it, dict) or not it.get("is_safe_xavier", True):
                    continue
                img_p = by_name.get(str(it.get("image") or "")) or (
                    unique_cands[int(it["index"])] if str(it.get("index", "")).isdigit() and int(it["index"]) < len(unique_cands) else None
                )
                if img_p:
                    picked.append((img_p, it))
        else:
            # Gửi từng lô 6 ảnh qua chuỗi nguồn AI (mặc định antigravity -> gemini_web -> gemini_api)
            for start in range(0, len(unique_cands), 6):
                if len(picked) >= count:
                    break
                chunk = unique_cands[start : start + 6]
                try:
                    plans = analyze_memes_batch(chunk, lang=lang, llm_order=llm_order)
                except Exception as exc:
                    print(f"[xavier] lỗi lô {start // 6 + 1}: {exc}", flush=True)
                    continue
                for img_p, plan in zip(chunk, plans):
                    if len(picked) >= count:
                        break
                    if not plan or not plan.get("is_safe_xavier"):
                        print(f"[xavier] lọc bỏ {img_p.name}: {(plan or {}).get('reject_reason', 'unsafe/invalid')}", flush=True)
                        continue
                    title_key = re.sub(r"\W+", "", str(plan.get("setup_title") or "").lower())
                    if not title_key or title_key in seen_titles:
                        continue
                    seen_titles.add(title_key)
                    picked.append((img_p, plan))
                    print(f"[xavier] chọn #{len(picked)} {img_p.name}: {plan['setup_title']} -> {plan['xavier_lines']}", flush=True)

        min_needed = min(count, 3) if count >= 3 else 1
        if len(picked) < min_needed:
            raise RuntimeError(f"Không đủ meme Xavier hợp lệ sau bước lọc Vision ({len(picked)}/{min_needed})")
        res = build_xavier_video(picked, out_mp4, lang=lang, banner_top=banner_top, banner_bot=banner_bot)
        if used_hashes_file and res.get("ok"):
            try:
                Path(used_hashes_file).parent.mkdir(parents=True, exist_ok=True)
                updated = sorted(prior_used | {cand_sha[p] for p, _ in picked if p in cand_sha})
                Path(used_hashes_file).write_text(json.dumps(updated[-2000:], ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
        return res
    finally:
        shutil.rmtree(tmp_dl, ignore_errors=True)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Auto Xavier Meme Dubbed Video Generator (1080x1920)")
    ap.add_argument("--out", required=True, help="Đường dẫn file MP4 xuất ra")
    ap.add_argument("--source", default="auto", help="auto | reddit | instagram | URL instagram")
    ap.add_argument("--input-dir", default="", help="Thư mục chứa sẵn ảnh meme (tuỳ chọn)")
    ap.add_argument("--lang", default="KR", choices=list(LANG_CONFIG.keys()), help="Ngôn ngữ lồng tiếng & chữ")
    ap.add_argument("--count", type=int, default=4, help="Số meme ghép trong 1 video (4 ≈ 28s, 9 ≈ 63s BKT)")
    ap.add_argument("--banner-top", default="", help="Ghi đè dòng 1 banner")
    ap.add_argument("--banner-bot", default="", help="Ghi đè dòng 2 banner")
    ap.add_argument("--llm", default="", help="Thứ tự nguồn AI, vd antigravity,gemini_web,gemini_api")
    ap.add_argument("--plan-json", default="", help="File JSON kịch bản do Antigravity phân tích sẵn (0 gọi API)")
    args = ap.parse_args(argv)

    llm_order = [x.strip().lower() for x in args.llm.split(",") if x.strip()] if args.llm else None
    res = auto_produce(
        out_mp4=Path(args.out),
        source=args.source,
        input_dir=Path(args.input_dir) if args.input_dir else None,
        lang=args.lang,
        count=max(1, args.count),
        banner_top=args.banner_top,
        banner_bot=args.banner_bot,
        llm_order=llm_order,
        plan_json=Path(args.plan_json) if args.plan_json else None,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
