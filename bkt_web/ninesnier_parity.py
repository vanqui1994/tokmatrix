"""Ninesnier v2.0.2 feature parity for SSMATool (macOS / Cross-Platform).

Implements all subsystems from Ninesnier v1.0.13 + v2.0.2:
1. Channel Search (YouTube Shorts niche discovery -> TikTok match verification, quota tracking)
2. GetVideo v2.0.2 Multi-Platform Channel Watcher, Video Browser (tabs/offset/limit), Batch Download & Cancel
3. Deep Proxy/VPN Health Check (DNSBL + STUN UDP + Surfshark/NordVPN + Exclusive 1-1 Proxy Assign)
4. TikTok Moderation Penalties (/api/moderation/penalties), Violation Detail, Username Check & Appeal
5. Persistent Android Mobile Device Minting, Hotmail/Outlook Graph OAuth2 OTP Reader & Mobile/Web Logout
6. Video Studio v2.0.2 (Multi-point Cut + Batch MVU Anti-Detect Render + Fit 61s BKT) & Notifications
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import random
import re
import shutil as _shutil
import socket
import sqlite3
import struct
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from curl_cffi import requests as cffi_requests

from bkt_web import multi_downloader, paths, vpn_manager

REPO_ROOT = Path(__file__).resolve().parent.parent
PRIMARY_DB = paths.DB_PATH


def _confine_path(raw: str, extra_roots: Optional[List[Path]] = None) -> Optional[Path]:
    """Đảm bảo đường dẫn nằm trong thư mục dữ liệu/media hợp lệ và chặn tuyệt đối tệp bí mật/hệ thống."""
    raw_s = str(raw or "").strip()
    if not raw_s or "\x00" in raw_s:
        return None
    try:
        cand = Path(raw_s).expanduser().resolve()
    except OSError:
        return None
    # Chặn tuyệt đối tệp khóa, DB nhạy cảm và các thư mục hệ thống/bí mật
    blocked_names = {".secret.key", ".bkt_secret.key", ".bkt_secrets.key", ".webauth.json", ".session_token", "bkt_channels.db"}
    if cand.name in blocked_names:
        return None
    home = Path.home().resolve()
    blocked_roots = [
        Path("/etc"), Path("/private/etc"), Path("/System"), Path("/usr"),
        Path("/bin"), Path("/sbin"), Path("/Library"), Path("/var/db"),
        Path("/proc"), Path("/sys"), Path("/root"),
        home / ".ssh", home / ".gnupg", home / ".aws",
    ]
    for br in blocked_roots:
        try:
            cand.relative_to(br.resolve())
            return None
        except (ValueError, OSError):
            continue
    roots: List[Path] = [
        paths.DOWNLOADS_DIR,
        getattr(paths, "RENDERED_DIR", REPO_ROOT / "bkt_web" / "rendered"),
        getattr(paths, "STORAGE_DIR", REPO_ROOT / "bkt_web" / "storage"),
        REPO_ROOT / "bkt_web" / "uploads",
        REPO_ROOT / "compare_studio" / "videos",
        REPO_ROOT / "csv",
        Path(tempfile.gettempdir()),
        home / "Desktop",
        home / "Documents",
        home / "Downloads",
        home / "Movies",
        home / "Pictures",
        Path("/Volumes"),
    ]
    if extra_roots:
        roots.extend(extra_roots)
    for root in roots:
        try:
            cand.relative_to(Path(root).resolve())
            return cand
        except (ValueError, OSError):
            continue
    return None

ANDROID_DEVICE_CATALOG: List[Dict[str, str]] = [
    {"id": "sm-s928b", "brand": "samsung", "model": "SM-S928B", "os_version": "14", "os_api": "34", "dpi": "480", "resolution": "1080*2340", "build": "UP1A.231005.007"},
    {"id": "sm-s918b", "brand": "samsung", "model": "SM-S918B", "os_version": "14", "os_api": "34", "dpi": "450", "resolution": "1080*2340", "build": "UP1A.231005.007"},
    {"id": "pixel-8-pro", "brand": "google", "model": "Pixel 8 Pro", "os_version": "14", "os_api": "34", "dpi": "489", "resolution": "1008*2244", "build": "UQ1A.240205.004"},
    {"id": "pixel-7a", "brand": "google", "model": "Pixel 7a", "os_version": "14", "os_api": "34", "dpi": "420", "resolution": "1080*2400", "build": "UQ1A.240205.002"},
    {"id": "xiaomi-14", "brand": "Xiaomi", "model": "23127PN0CG", "os_version": "14", "os_api": "34", "dpi": "460", "resolution": "1200*2670", "build": "UKQ1.230804.001"},
    {"id": "oneplus-12", "brand": "OnePlus", "model": "CPH2581", "os_version": "14", "os_api": "34", "dpi": "510", "resolution": "1440*3168", "build": "UKQ1.230924.001"},
]

DEFAULT_TEMPLATE_SCRIPT = """# Kịch bản tự động hóa tùy biến (SSMATool Template Runner)
# Biến có sẵn: channel_id, username, country, socks_port, session (curl_cffi), log(msg)

log(f"Bắt đầu chạy kịch bản cho kênh #{channel_id} (@{username}) qua cổng SOCKS5 {socks_port}")
resp = session.get("https://www.tiktok.com/foryou", timeout=20)
log(f"Trạng thái tải trang For You: HTTP {resp.status_code} ({len(resp.text)} bytes)")
result = {"ok": resp.status_code == 200, "http_status": resp.status_code}
"""


def _connect_db(db_path: Optional[Path] = None) -> sqlite3.Connection:
    target = Path(db_path or PRIMARY_DB)
    conn = sqlite3.connect(str(target), timeout=20.0)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_ninesnier_parity_schema(db_path: Optional[Path] = None) -> None:
    conn = _connect_db(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS cs_candidates (
                id TEXT PRIMARY KEY,
                yt_channel_id TEXT NOT NULL UNIQUE,
                url TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                handle TEXT NOT NULL DEFAULT '',
                avatar TEXT NOT NULL DEFAULT '',
                subscribers INTEGER NOT NULL DEFAULT 0,
                video_count INTEGER NOT NULL DEFAULT 0,
                avg_views INTEGER NOT NULL DEFAULT 0,
                shorts_ratio REAL NOT NULL DEFAULT 0.0,
                age_days INTEGER NOT NULL DEFAULT 0,
                keyword TEXT NOT NULL DEFAULT '',
                tiktok_status TEXT NOT NULL DEFAULT 'UNCHECKED',
                tiktok_handle TEXT NOT NULL DEFAULT '',
                tiktok_followers INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS cs_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                api_key TEXT NOT NULL DEFAULT '',
                check_profile_id TEXT NOT NULL DEFAULT '',
                top_n INTEGER NOT NULL DEFAULT 25,
                min_shorts_ratio REAL NOT NULL DEFAULT 0.5,
                min_avg_views INTEGER NOT NULL DEFAULT 1000
            );
            INSERT OR IGNORE INTO cs_settings (id, api_key, top_n, min_shorts_ratio, min_avg_views)
            VALUES (1, '', 25, 0.5, 1000);

            CREATE TABLE IF NOT EXISTS cs_tiktok_matches (
                id TEXT PRIMARY KEY,
                candidate_id TEXT NOT NULL,
                tiktok_username TEXT NOT NULL,
                tiktok_url TEXT NOT NULL,
                followers INTEGER NOT NULL DEFAULT 0,
                similarity REAL NOT NULL DEFAULT 0.0,
                checked_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS cs_quota (
                day TEXT PRIMARY KEY,
                used_units INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS gv_channels (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL DEFAULT 'tiktok',
                url TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                avatar TEXT NOT NULL DEFAULT '',
                target_channel_id INTEGER NOT NULL DEFAULT 0,
                pending_dir TEXT NOT NULL DEFAULT '',
                backfill_mode TEXT NOT NULL DEFAULT 'count',
                backfill_count INTEGER NOT NULL DEFAULT 5,
                backfill_hours INTEGER NOT NULL DEFAULT 48,
                max_duration INTEGER NOT NULL DEFAULT 180,
                fetched INTEGER NOT NULL DEFAULT 0,
                last_crawl INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS gv_downloaded (
                video_id TEXT PRIMARY KEY,
                channel_id TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT '',
                local_path TEXT NOT NULL DEFAULT '',
                downloaded_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS gv_source_settings (
                source TEXT PRIMARY KEY,
                pending_dir TEXT NOT NULL DEFAULT '',
                backfill_mode TEXT NOT NULL DEFAULT 'count',
                backfill_hours INTEGER NOT NULL DEFAULT 48,
                backfill_count INTEGER NOT NULL DEFAULT 5,
                max_duration INTEGER NOT NULL DEFAULT 180,
                name_by_title INTEGER NOT NULL DEFAULT 1,
                name_format TEXT NOT NULL DEFAULT '{source}_{id}',
                delay_sec INTEGER NOT NULL DEFAULT 2,
                concurrency INTEGER NOT NULL DEFAULT 2,
                cookie_text TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS manager_penalty (
                profile_id TEXT NOT NULL,
                item_id TEXT NOT NULL,
                penalty TEXT NOT NULL DEFAULT '',
                appeal_status TEXT NOT NULL DEFAULT '',
                appeal_reason TEXT NOT NULL DEFAULT '',
                scanned_at INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (profile_id, item_id)
            );

            CREATE TABLE IF NOT EXISTS manager_privacy (
                profile_id TEXT PRIMARY KEY,
                privacy TEXT NOT NULL DEFAULT 'public',
                saved_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS manager_shadow (
                profile_id TEXT NOT NULL,
                item_id TEXT NOT NULL,
                nff INTEGER NOT NULL DEFAULT 0,
                scanned_at INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (profile_id, item_id)
            );

            CREATE TABLE IF NOT EXISTS templates (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                type TEXT NOT NULL DEFAULT 'custom_script',
                platform TEXT NOT NULL DEFAULT 'tiktok',
                config TEXT NOT NULL DEFAULT '{}',
                script_code TEXT NOT NULL DEFAULT '',
                concurrency INTEGER NOT NULL DEFAULT 2,
                retry INTEGER NOT NULL DEFAULT 1,
                created_at INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS channel_follower_snapshots (
                channel_id INTEGER NOT NULL,
                day TEXT NOT NULL,
                followers INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (channel_id, day)
            );

            CREATE TABLE IF NOT EXISTS account_check (
                profile_id TEXT PRIMARY KEY,
                violations INTEGER NOT NULL DEFAULT 0,
                posts INTEGER NOT NULL DEFAULT 0,
                checked_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS views30_cache (
                profile_id TEXT PRIMARY KEY,
                views30 INTEGER NOT NULL DEFAULT 0,
                checked_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                body TEXT NOT NULL DEFAULT '',
                profile_id TEXT,
                dedupe TEXT UNIQUE,
                created_at INTEGER NOT NULL,
                read INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS studio_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                src_dir TEXT NOT NULL DEFAULT '',
                out_dir TEXT NOT NULL DEFAULT '',
                params_json TEXT NOT NULL DEFAULT '{}'
            );
            INSERT OR IGNORE INTO studio_settings (id, src_dir, out_dir, params_json)
            VALUES (1, '', '', '{}');
            """
        )
        # Ensure default template exists
        now_ts = int(time.time())
        conn.execute(
            """
            INSERT OR IGNORE INTO templates (id, name, type, platform, config, script_code, concurrency, retry, created_at, updated_at)
            VALUES ('tpl_default_fyp', 'Mẫu Kịch Bản Kiểm Tra FYP & Tương Tác Ngầm', 'custom_script', 'tiktok', '{}', ?, 2, 1, ?, ?)
            """,
            (DEFAULT_TEMPLATE_SCRIPT, now_ts, now_ts),
        )
        # Ensure mobile device & Ninesnier v2.0.2 columns exist on channels
        existing_cols = {r[1] for r in conn.execute("PRAGMA table_info(channels)").fetchall()}
        for col_name, col_def in [
            ("mobile_device_json", "TEXT DEFAULT ''"),
            ("catalog_device_id", "TEXT DEFAULT ''"),
            ("openudid", "TEXT DEFAULT ''"),
            ("cdid", "TEXT DEFAULT ''"),
            ("store_region", "TEXT DEFAULT ''"),
            ("tax_status", "TEXT DEFAULT ''"),
            ("paypal_identity", "TEXT DEFAULT ''"),
            ("withdrawable", "REAL DEFAULT 0.0"),
            ("d_today", "INTEGER DEFAULT 0"),
            ("d_30", "INTEGER DEFAULT 0"),
            ("mail_refresh_token", "TEXT DEFAULT ''"),
            ("mail_client_id", "TEXT DEFAULT ''"),
            ("proxy_exclusive", "INTEGER DEFAULT 0"),
            ("proxy", "TEXT DEFAULT ''"),
        ]:
            if existing_cols and col_name not in existing_cols:
                conn.execute(f"ALTER TABLE channels ADD COLUMN {col_name} {col_def}")
        cs_cols = {r[1] for r in conn.execute("PRAGMA table_info(cs_candidates)").fetchall()}
        for col_name, col_def in [
            ("country", "TEXT NOT NULL DEFAULT ''"),
            ("topic_group", "TEXT NOT NULL DEFAULT ''"),
            ("category", "TEXT NOT NULL DEFAULT ''"),
            ("main_topics", "TEXT NOT NULL DEFAULT ''"),
            ("dominant_content_type", "TEXT NOT NULL DEFAULT ''"),
            ("similarity", "REAL NOT NULL DEFAULT 0.0"),
            ("total_views", "INTEGER NOT NULL DEFAULT 0"),
            ("uploads_week", "REAL NOT NULL DEFAULT 0.0"),
            ("last_active", "TEXT NOT NULL DEFAULT ''"),
            ("latest_video_location", "TEXT NOT NULL DEFAULT ''"),
            ("avatar_local_path", "TEXT NOT NULL DEFAULT ''"),
            ("assigned_channel_id", "INTEGER NOT NULL DEFAULT 0"),
            ("assigned_username", "TEXT NOT NULL DEFAULT ''"),
            ("assigned_at", "INTEGER NOT NULL DEFAULT 0"),
            ("sample_videos_json", "TEXT NOT NULL DEFAULT ''"),
        ]:
            if cs_cols and col_name not in cs_cols:
                conn.execute(f"ALTER TABLE cs_candidates ADD COLUMN {col_name} {col_def}")
        conn.commit()
    finally:
        conn.close()


# ==============================================================================
# 1. CHANNEL SEARCH: YOUTUBE SHORTS NICHE -> TIKTOK MATCH VERIFICATION
# ==============================================================================
def _la_today_str() -> str:
    return _dt.datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")


def record_yt_quota_usage(units: int) -> int:
    ensure_ninesnier_parity_schema()
    day = _la_today_str()
    now_ts = int(time.time())
    conn = _connect_db()
    try:
        conn.execute(
            """
            INSERT INTO cs_quota (day, used_units, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(day) DO UPDATE SET used_units = cs_quota.used_units + excluded.used_units, updated_at = excluded.updated_at
            """,
            (day, int(units), now_ts),
        )
        conn.commit()
        row = conn.execute("SELECT used_units FROM cs_quota WHERE day = ?", (day,)).fetchone()
        return int(row["used_units"]) if row else int(units)
    finally:
        conn.close()


def get_cs_settings() -> Dict[str, Any]:
    ensure_ninesnier_parity_schema()
    conn = _connect_db()
    try:
        row = conn.execute("SELECT * FROM cs_settings WHERE id = 1").fetchone()
        q_row = conn.execute("SELECT used_units FROM cs_quota WHERE day = ?", (_la_today_str(),)).fetchone()
        d = dict(row) if row else {}
        d["quota_day"] = _la_today_str()
        d["quota_used"] = int(q_row["used_units"]) if q_row else 0
        d["quota_limit"] = 10000
        return d
    finally:
        conn.close()


def save_cs_settings(
    api_key: str,
    top_n: Optional[int] = None,
    min_shorts_ratio: Optional[float] = None,
    min_avg_views: Optional[int] = None,
) -> Dict[str, Any]:
    """Tham số để None = giữ nguyên giá trị đang lưu (trước đây lưu API key là reset các ngưỡng lọc về mặc định)."""
    ensure_ninesnier_parity_schema()
    conn = _connect_db()
    try:
        conn.execute(
            """
            UPDATE cs_settings
            SET api_key = ?, top_n = COALESCE(?, top_n), min_shorts_ratio = COALESCE(?, min_shorts_ratio),
                min_avg_views = COALESCE(?, min_avg_views)
            WHERE id = 1
            """,
            (
                (api_key or "").strip(),
                None if top_n is None else int(top_n),
                None if min_shorts_ratio is None else float(min_shorts_ratio),
                None if min_avg_views is None else int(min_avg_views),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_cs_settings()


def _probe_tiktok_handle_match(handle_or_name: str) -> Dict[str, Any]:
    """Kiểm tra nhanh trên TikTok xem handle của kênh YouTube đã tồn tại trên TikTok chưa (qua oEmbed + trang profile).
    `checked` chỉ True khi TikTok trả lời rõ (có tài khoản, hoặc mã 10221/10202 = không tồn tại); lỗi mạng/bị chặn → False."""
    clean_handle = re.sub(r"[^a-zA-Z0-9._]", "", (handle_or_name or "").lstrip("@")).lower()
    if len(clean_handle) < 3:
        return {"matched": False, "checked": False, "tiktok_handle": "", "followers": 0, "url": ""}
    url = f"https://www.tiktok.com/@{clean_handle}"
    oembed_url = f"https://www.tiktok.com/oembed?url={url}"
    sess = cffi_requests.Session(impersonate="chrome120")
    try:
        ro = sess.get(oembed_url, timeout=8)
        if ro.status_code == 200 and '"author_url"' in ro.text:
            flw = 0
            try:
                rp = sess.get(url, timeout=6, allow_redirects=True)
                m_flw = re.search(r'"followerCount"\s*:\s*(\d+)', rp.text)
                if m_flw:
                    flw = int(m_flw.group(1))
            except Exception:
                pass
            return {
                "matched": True, "checked": True,
                "tiktok_handle": f"@{clean_handle}",
                "followers": flw,
                "url": url,
            }
        resp = sess.get(url, timeout=8, allow_redirects=True)
        if resp.status_code == 200 and re.search(r'"statusCode":(?:10221|10202)\b', resp.text):
            return {"matched": False, "checked": True, "tiktok_handle": "", "followers": 0, "url": ""}
        m_flw = re.search(r'"followerCount"\s*:\s*(\d+)', resp.text)
        m_uid = re.search(r'"uniqueId"\s*:\s*"([^"]+)"', resp.text)
        if m_uid and m_uid.group(1).lower() == clean_handle:
            flw = int(m_flw.group(1)) if m_flw else 0
            return {
                "matched": True, "checked": True,
                "tiktok_handle": f"@{m_uid.group(1)}",
                "followers": flw,
                "url": f"https://www.tiktok.com/@{m_uid.group(1)}",
            }
        return {"matched": False, "checked": False, "tiktok_handle": "", "followers": 0, "url": ""}
    except Exception:
        return {"matched": False, "checked": False, "tiktok_handle": "", "followers": 0, "url": ""}
    finally:
        sess.close()


def verify_cs_candidates_tiktok_batch(country: str = "", topic_group: str = "", max_workers: int = 10) -> Dict[str, Any]:
    """Dò hàng loạt kênh YouTube trong cs_candidates xem đã có mặt trên TikTok chưa (⚠️ Đã có @... vs 💎 Chưa đăng TikTok)."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    rows = list_cs_candidates(limit=1000, country=country, topic_group=topic_group)
    if not rows:
        return {"ok": True, "checked": 0, "matched": 0, "goldmine": 0}

    now_ts = int(time.time())
    results = []

    def _check_one(r: Dict[str, Any]):
        rid = str(r.get("id") or "")
        probe = _probe_tiktok_handle_match(str(r.get("handle") or r.get("name") or ""))
        if probe.get("matched"):
            return (rid, "MATCHED_ON_TIKTOK", str(probe.get("tiktok_handle") or ""), int(probe.get("followers") or 0), str(probe.get("url") or ""))
        return (rid, "UNCLAIMED_GOLDMINE" if probe.get("checked") else "UNCHECKED", "", 0, "")

    with ThreadPoolExecutor(max_workers=max(1, min(20, int(max_workers or 10)))) as ex:
        futs = [ex.submit(_check_one, r) for r in rows]
        for f in as_completed(futs):
            try:
                results.append(f.result())
            except Exception:
                pass

    matched_cnt = 0
    gold_cnt = 0
    conn = _connect_db()
    try:
        for rid, st, tt_h, tt_flw, tt_url in results:
            conn.execute(
                "UPDATE cs_candidates SET tiktok_status = ?, tiktok_handle = ?, tiktok_followers = ? WHERE id = ?",
                (st, tt_h, tt_flw, rid),
            )
            if st == "MATCHED_ON_TIKTOK":
                matched_cnt += 1
                conn.execute(
                    """
                    INSERT OR REPLACE INTO cs_tiktok_matches (id, candidate_id, tiktok_username, tiktok_url, followers, similarity, checked_at)
                    VALUES (?, ?, ?, ?, ?, 1.0, ?)
                    """,
                    (f"ttm_{rid}", rid, tt_h, tt_url, tt_flw, now_ts),
                )
            elif st == "UNCLAIMED_GOLDMINE":
                gold_cnt += 1
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "checked": len(results),
        "matched": matched_cnt,
        "goldmine": gold_cnt,
    }


def _yt_age_days(published_at: str) -> int:
    if not published_at:
        return 0
    try:
        dt_pub = _dt.datetime.fromisoformat(published_at.replace("Z", "+00:00"))
        return max(1, (_dt.datetime.now(_dt.timezone.utc) - dt_pub).days)
    except Exception:
        return 0


def _clean_sample_videos(items: List[Dict[str, Any]], limit: int = 6) -> List[Dict[str, Any]]:
    """Chuẩn hóa danh sách video mẫu (id hợp lệ, không trùng, tối đa `limit` mục)."""
    out: List[Dict[str, Any]] = []
    seen = set()
    for it in items or []:
        if not isinstance(it, dict):
            continue
        vid = str(it.get("id") or "").strip()
        if not vid or vid in seen or not re.fullmatch(r"[A-Za-z0-9_-]{8,15}", vid):
            continue
        seen.add(vid)
        try:
            views = max(0, int(it.get("views") or 0))
        except (TypeError, ValueError):
            views = 0
        out.append({"id": vid, "title": str(it.get("title") or "").strip()[:120], "views": views})
        if len(out) >= limit:
            break
    return out


def _yt_search_via_api(kw: str, keys: List[str]) -> Dict[str, Any]:
    """YouTube Data API v3: search (100 unit) + channels (1 unit). Key lỗi -> thử key tiếp theo."""
    errors: List[str] = []
    sess = cffi_requests.Session(impersonate="chrome120")
    try:
        for k in keys:
            try:
                r = sess.get(
                    "https://www.googleapis.com/youtube/v3/search",
                    # maxResults=50 vẫn chỉ tốn 100 unit như 10 kết quả -> lấy tối đa để có nhiều kênh hơn
                    params={"part": "snippet", "q": f"{kw} #shorts", "type": "video", "videoDuration": "short", "maxResults": 50, "key": k},
                    timeout=15,
                )
                record_yt_quota_usage(100)
                if r.status_code != 200:
                    errors.append(f"search HTTP {r.status_code}")
                    continue
                hits: Dict[str, int] = {}
                samples_by_cid: Dict[str, List[Dict[str, Any]]] = {}
                for it in (r.json() or {}).get("items") or []:
                    snip_v = it.get("snippet") or {}
                    cid = snip_v.get("channelId")
                    if cid:
                        hits[cid] = hits.get(cid, 0) + 1
                        vid = (it.get("id") or {}).get("videoId")
                        if vid and len(samples_by_cid.get(cid, [])) < 6:
                            samples_by_cid.setdefault(cid, []).append({"id": vid, "title": snip_v.get("title") or "", "views": 0})
                if not hits:
                    return {"ok": True, "candidates": [], "errors": errors}
                ch_r = sess.get(
                    "https://www.googleapis.com/youtube/v3/channels",
                    params={"part": "snippet,statistics", "id": ",".join(list(hits)[:50]), "key": k},
                    timeout=15,
                )
                record_yt_quota_usage(1)
                if ch_r.status_code != 200:
                    errors.append(f"channels HTTP {ch_r.status_code}")
                    continue
                out = []
                for c_it in (ch_r.json() or {}).get("items") or []:
                    cid = c_it.get("id") or ""
                    snip = c_it.get("snippet") or {}
                    stats = c_it.get("statistics") or {}
                    custom = str(snip.get("customUrl") or "").strip()
                    real_handle = custom if custom.startswith("@") else (f"@{custom}" if custom else "")
                    v_cnt = max(1, int(stats.get("videoCount") or 1))
                    out.append({
                        "yt_channel_id": cid,
                        "name": snip.get("title") or cid,
                        # Không có customUrl thì vẫn đoán handle để dò TikTok, nhưng link YouTube phải dùng /channel/<id>
                        "handle": real_handle or f"@{re.sub(r'[^a-zA-Z0-9._]', '', snip.get('title') or '')}",
                        "url": f"https://www.youtube.com/{real_handle}" if real_handle else f"https://www.youtube.com/channel/{cid}",
                        "subscribers": int(stats.get("subscriberCount") or 0),
                        "video_count": v_cnt,
                        "avg_views": int(stats.get("viewCount") or 0) // v_cnt,
                        # Giá trị tạm; _enrich_with_shorts_tab() thay bằng số Shorts thật của kênh
                        "shorts_ratio": 0.85,
                        "ratio_known": False,
                        "age_days": _yt_age_days(snip.get("publishedAt") or ""),
                        "hits": hits.get(cid, 0),
                        "samples": _clean_sample_videos(samples_by_cid.get(cid, [])),
                    })
                return {"ok": True, "candidates": out, "errors": errors}
            except Exception as e:
                errors.append(str(e)[:120])
                continue
    finally:
        sess.close()
    return {"ok": False, "candidates": [], "errors": errors}


def _yt_search_via_ytdlp(kw: str, n_fetch: int) -> List[Dict[str, Any]]:
    """Fallback miễn phí: yt-dlp, gom video theo kênh.
    Dùng bộ lọc YouTube "Dưới 4 phút" (sp=EgIYAQ==, giống videoDuration=short của API); "ytsearch: ... #shorts"
    trả toàn video dài của 1–2 kênh nên chỉ dùng làm dự phòng khi bộ lọc không ra kết quả."""
    ytdlp = multi_downloader._ytdlp_bin()
    short_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(kw)}&sp=EgIYAQ%3D%3D"
    # Bộ lọc <4 phút chỉ trả trang đầu (ít kênh), ytsearch trả nhiều kênh nhưng lẫn video dài -> gộp cả hai,
    # độ "Shorts" thật của từng kênh được xác minh sau bằng tab /shorts.
    lines: List[str] = []
    for target, extra in ((short_url, ["--playlist-end", str(n_fetch)]), (f"ytsearch{n_fetch}:{kw} #shorts", [])):
        try:
            proc = subprocess.run(
                [ytdlp, "--flat-playlist", "--dump-json", "--no-warnings", *extra, target],
                capture_output=True, text=True, timeout=60,
            )
            lines += [l.strip() for l in (proc.stdout or "").splitlines() if l.strip().startswith("{")]
        except subprocess.TimeoutExpired:
            continue
    seen_vid = set()
    by_channel: Dict[str, Dict[str, Any]] = {}
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        cid = obj.get("channel_id") or obj.get("uploader_id") or ""
        if not cid or obj.get("id") in seen_vid:
            continue
        seen_vid.add(obj.get("id"))
        uploader = obj.get("channel") or obj.get("uploader") or cid
        u_id = str(obj.get("uploader_id") or "")
        ch_url = obj.get("channel_url") or obj.get("uploader_url") or f"https://www.youtube.com/channel/{cid}"
        if not u_id.startswith("@") and "/@" in ch_url:
            u_id = "@" + ch_url.split("/@", 1)[1].split("/")[0]
        if u_id.startswith("@"):
            ch_url = f"https://www.youtube.com/{u_id}"  # link @handle dễ đọc thay cho /channel/UC...
        rec = by_channel.setdefault(cid, {
            "yt_channel_id": cid,
            "name": uploader,
            "handle": u_id if u_id.startswith("@") else f"@{re.sub(r'[^a-zA-Z0-9._]', '', uploader)}",
            "url": ch_url,
            "subscribers": int(obj.get("channel_follower_count") or 0),
            "hits": 0, "total_views": 0, "views_seen": 0, "shorts_hits": 0, "samples": [],
        })
        rec["hits"] += 1
        if len(rec["samples"]) < 6:
            rec["samples"].append({"id": obj.get("id"), "title": obj.get("title") or "", "views": obj.get("view_count") or 0})
        if obj.get("view_count") is not None:
            rec["views_seen"] += 1
            rec["total_views"] += int(obj.get("view_count") or 0)
        if int(obj.get("duration") or 60) < 240:  # cùng định nghĩa "short" (<4 phút) với API
            rec["shorts_hits"] += 1
    out = []
    for rec in by_channel.values():
        out.append({
            "yt_channel_id": rec["yt_channel_id"],
            "name": rec["name"],
            "handle": rec["handle"],
            "url": rec["url"],
            "subscribers": rec["subscribers"],
            "video_count": rec["hits"],
            "avg_views": rec["total_views"] // rec["views_seen"] if rec["views_seen"] else 0,
            "views_known": rec["views_seen"] > 0,
            "shorts_ratio": round(rec["shorts_hits"] / rec["hits"], 2),
            "ratio_known": True,
            "age_days": 0,
            "hits": rec["hits"],
            "samples": _clean_sample_videos(rec["samples"]),
        })
    return out


def _merge_cs_sources(api_rows: List[Dict[str, Any]], dlp_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Gộp theo yt_channel_id: giữ số liệu API (subscriber, link, tuổi kênh), cộng dồn số lần xuất hiện của cả 2 nguồn."""
    merged: Dict[str, Dict[str, Any]] = {c["yt_channel_id"]: dict(c) for c in api_rows}
    for c in dlp_rows:
        cur = merged.get(c["yt_channel_id"])
        if cur is None:
            merged[c["yt_channel_id"]] = dict(c)
            continue
        cur["hits"] = int(cur.get("hits") or 0) + int(c.get("hits") or 0)
        if not cur.get("subscribers"):
            cur["subscribers"] = c.get("subscribers") or 0
        if "/channel/" in str(cur.get("url") or "") and "/@" in str(c.get("url") or ""):
            cur["url"], cur["handle"] = c["url"], c["handle"]  # yt-dlp có @handle thật mà API thiếu customUrl
        cur["samples"] = _clean_sample_videos((cur.get("samples") or []) + (c.get("samples") or []))
    return list(merged.values())


SHORTS_SAMPLE = 12


def _yt_shorts_profile(yt_channel_id: str) -> Optional[Dict[str, Any]]:
    """Đọc tối đa 12 Shorts gần nhất ở tab /shorts của kênh (miễn phí, ~1s). None nếu lỗi mạng."""
    try:
        proc = subprocess.run(
            [multi_downloader._ytdlp_bin(), "--flat-playlist", "--dump-json", "--no-warnings",
             "--playlist-end", str(SHORTS_SAMPLE), f"https://www.youtube.com/channel/{yt_channel_id}/shorts"],
            capture_output=True, text=True, timeout=30,
        )
    except Exception:
        return None
    entries = []
    for l in (proc.stdout or "").splitlines():
        if l.startswith("{"):
            try:
                entries.append(json.loads(l))
            except Exception:
                pass
    if not entries and "does not have a shorts tab" not in (proc.stderr or ""):
        return None if proc.returncode else {"shorts": 0, "avg_views": None, "samples": []}
    views = [int(e["view_count"]) for e in entries if e.get("view_count") is not None]
    samples = _clean_sample_videos([{"id": e.get("id"), "title": e.get("title") or "", "views": e.get("view_count") or 0} for e in entries])
    return {"shorts": len(entries), "avg_views": (sum(views) // len(views)) if views else None, "samples": samples}


def _enrich_with_shorts_tab(cands: List[Dict[str, Any]], limit: int) -> None:
    """Xác minh song song `limit` kênh đứng đầu: shorts_ratio = số Shorts gần đây / 12, avg_views = view TB của Shorts."""
    from concurrent.futures import ThreadPoolExecutor

    cands.sort(key=lambda c: (int(c.get("hits") or 0), int(c.get("avg_views") or 0)), reverse=True)
    top = [c for c in cands[:limit] if str(c.get("yt_channel_id") or "").startswith("UC")]
    if not top:
        return
    with ThreadPoolExecutor(max_workers=min(8, len(top))) as ex:
        for c, prof in zip(top, ex.map(lambda c: _yt_shorts_profile(c["yt_channel_id"]), top)):
            if prof is None:
                continue  # lỗi mạng -> giữ số liệu cũ, không lọc theo tỉ lệ
            c["shorts_ratio"] = round(min(prof["shorts"], SHORTS_SAMPLE) / SHORTS_SAMPLE, 2)
            c["ratio_known"] = True
            if prof["avg_views"] is not None:
                c["avg_views"] = prof["avg_views"]
                c["views_known"] = True
            if prof.get("samples"):
                c["samples"] = prof["samples"]


CONTENT_TYPE_LABEL = {"shorts": "⚡ Kênh Shorts (<4p)", "long": "🎬 Kênh video dài"}


def _rank_cs(cands: List[Dict[str, Any]], max_results: int) -> List[Dict[str, Any]]:
    """Xếp hạng (không loại kênh nào): xuất hiện nhiều trong kết quả + view TB cao lên đầu."""
    return sorted(cands, key=lambda c: (int(c.get("hits") or 0), int(c.get("avg_views") or 0)), reverse=True)[:max(1, int(max_results))]


def _classify_cs(cands: List[Dict[str, Any]], min_shorts_ratio: float) -> None:
    """Gắn content_type: 'shorts' nếu tỉ lệ Shorts >= ngưỡng cài đặt, ngược lại 'long'; chưa xác minh được -> ''.
    Link kênh thêm /shorts hoặc /videos để Auto Reup quét đúng tab (scan_youtube_channel_videos ưu tiên đuôi URL)."""
    for c in cands:
        if not c.get("ratio_known"):
            c["content_type"] = ""
            continue
        c["content_type"] = "shorts" if float(c.get("shorts_ratio") or 0) >= min_shorts_ratio else "long"
        base = re.sub(r"/(shorts|videos)/?$", "", str(c.get("url") or "").rstrip("/"))
        c["url"] = f"{base}/{'shorts' if c['content_type'] == 'shorts' else 'videos'}"


def search_youtube_niche_channels(
    keyword: str,
    max_results: int = 15,
    check_tiktok_match: bool = True,
    api_key: str = "",
) -> Dict[str, Any]:
    """Tìm kênh ngách YouTube Shorts theo từ khóa và tự động đối chiếu kênh TikTok trùng khớp."""
    from concurrent.futures import ThreadPoolExecutor

    ensure_ninesnier_parity_schema()
    kw = (keyword or "").strip()
    if not kw:
        return {"ok": False, "error": "Vui lòng nhập từ khóa ngách cần tìm"}
    max_results = max(1, min(50, int(max_results or 15)))

    cfg = get_cs_settings()
    keys = [k.strip() for k in (api_key or cfg.get("api_key") or "").replace("\n", ",").split(",") if k.strip()]
    raw: List[Dict[str, Any]] = []
    used_method = "yt-dlp-free"
    api_errors: List[str] = []

    # 1. Luôn chạy song song API (nếu có key) + yt-dlp rồi gộp: API hay dồn 50 video vào 1–2 kênh, yt-dlp bù thêm kênh
    from concurrent.futures import ThreadPoolExecutor as _TPE

    with _TPE(max_workers=2) as ex:
        f_api = ex.submit(_yt_search_via_api, kw, keys) if keys else None
        f_dlp = ex.submit(_yt_search_via_ytdlp, kw, min(60, max(20, max_results * 3)))
        api_res = f_api.result() if f_api else {"ok": False, "candidates": [], "errors": []}
        try:
            dlp_rows, dlp_err = f_dlp.result(), ""
        except Exception as e:
            dlp_rows, dlp_err = [], str(e)
    api_errors = api_res.get("errors") or []
    api_rows = api_res.get("candidates") or [] if api_res.get("ok") else []
    raw = _merge_cs_sources(api_rows, dlp_rows)
    used_method = "+".join(m for m, rows in (("youtube-data-api-v3", api_rows), ("yt-dlp-free", dlp_rows)) if rows) or (
        "youtube-data-api-v3" if api_res.get("ok") else "yt-dlp-free"
    )
    if not raw and dlp_err and not api_res.get("ok"):
        return {"ok": False, "error": f"Không thể tìm kênh YouTube: {dlp_err}", "api_errors": api_errors}

    # Không loại kênh nào: lấy top N, xác minh Shorts/dài cho đúng N kênh đó, rồi xếp hạng lại theo view thật
    candidates = _rank_cs(raw, max_results)
    _enrich_with_shorts_tab(candidates, limit=len(candidates))
    _classify_cs(candidates, float(cfg.get("min_shorts_ratio") or 0.5))
    candidates = _rank_cs(candidates, max_results)

    # 3. Dò TikTok song song TRƯỚC khi mở transaction DB (không giữ khoá ghi SQLite trong lúc chờ mạng).
    #    Kênh đã xác nhận có trên TikTok thì không dò lại.
    known: Dict[str, Dict[str, Any]] = {}
    if candidates:
        conn = _connect_db()
        try:
            q_marks = ",".join("?" for _ in candidates)
            for r in conn.execute(
                f"SELECT yt_channel_id, tiktok_status, tiktok_handle, tiktok_followers FROM cs_candidates WHERE yt_channel_id IN ({q_marks})",
                [c["yt_channel_id"] for c in candidates],
            ).fetchall():
                known[r["yt_channel_id"]] = dict(r)
        finally:
            conn.close()

    probes: Dict[str, Dict[str, Any]] = {}
    if check_tiktok_match:
        need = [c for c in candidates if (known.get(c["yt_channel_id"]) or {}).get("tiktok_status") != "MATCHED_ON_TIKTOK"]
        if need:
            with ThreadPoolExecutor(max_workers=min(10, len(need))) as ex:
                for c, pr in zip(need, ex.map(lambda c: _probe_tiktok_handle_match(c["handle"] or c["name"]), need)):
                    probes[c["yt_channel_id"]] = pr

    now_ts = int(time.time())
    saved_rows: List[Dict[str, Any]] = []
    conn = _connect_db()
    try:
        for cand in candidates:
            cid = cand["yt_channel_id"]
            prev = known.get(cid) or {}
            pr = probes.get(cid)
            if not check_tiktok_match:
                tt_status, tt_handle, tt_flw = prev.get("tiktok_status") or "UNCHECKED", prev.get("tiktok_handle") or "", int(prev.get("tiktok_followers") or 0)
            elif pr is None:  # đã MATCHED từ trước -> giữ nguyên
                tt_status, tt_handle, tt_flw = "MATCHED_ON_TIKTOK", prev.get("tiktok_handle") or "", int(prev.get("tiktok_followers") or 0)
            elif pr.get("matched"):
                tt_status, tt_handle, tt_flw = "MATCHED_ON_TIKTOK", str(pr.get("tiktok_handle") or ""), int(pr.get("followers") or 0)
            else:
                tt_status, tt_handle, tt_flw = "UNCLAIMED_GOLDMINE" if pr.get("checked") else "UNCHECKED", "", 0
            samples_clean = _clean_sample_videos(cand.get("samples") or [])
            samples_json = json.dumps(samples_clean, ensure_ascii=False) if samples_clean else ""
            conn.execute(
                """
                INSERT INTO cs_candidates (
                    id, yt_channel_id, url, name, handle, subscribers, video_count,
                    avg_views, shorts_ratio, age_days, keyword, tiktok_status,
                    tiktok_handle, tiktok_followers, created_at, dominant_content_type, sample_videos_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(yt_channel_id) DO UPDATE SET
                    url = excluded.url,
                    dominant_content_type = CASE WHEN excluded.dominant_content_type != '' THEN excluded.dominant_content_type ELSE cs_candidates.dominant_content_type END,
                    name = excluded.name,
                    handle = excluded.handle,
                    subscribers = CASE WHEN excluded.subscribers > 0 THEN excluded.subscribers ELSE cs_candidates.subscribers END,
                    video_count = MAX(excluded.video_count, cs_candidates.video_count),
                    avg_views = excluded.avg_views,
                    shorts_ratio = excluded.shorts_ratio,
                    age_days = CASE WHEN excluded.age_days > 0 THEN excluded.age_days ELSE cs_candidates.age_days END,
                    keyword = excluded.keyword,
                    tiktok_status = excluded.tiktok_status,
                    tiktok_handle = excluded.tiktok_handle,
                    tiktok_followers = excluded.tiktok_followers,
                    sample_videos_json = CASE WHEN excluded.sample_videos_json NOT IN ('', '[]') THEN excluded.sample_videos_json ELSE cs_candidates.sample_videos_json END
                """,
                (
                    f"cs_{hashlib.md5(cid.encode()).hexdigest()[:12]}", cid, cand["url"], cand["name"], cand["handle"],
                    cand["subscribers"], cand["video_count"], cand["avg_views"],
                    cand["shorts_ratio"], cand["age_days"], kw, tt_status,
                    tt_handle, tt_flw, now_ts, CONTENT_TYPE_LABEL.get(cand.get("content_type") or "", ""), samples_json,
                ),
            )
            # Lấy id thật của dòng (dòng cũ có thể đã tồn tại với id khác)
            row_id = conn.execute("SELECT id FROM cs_candidates WHERE yt_channel_id = ?", (cid,)).fetchone()["id"]
            if pr and pr.get("matched"):
                conn.execute(
                    """
                    INSERT OR REPLACE INTO cs_tiktok_matches (id, candidate_id, tiktok_username, tiktok_url, followers, similarity, checked_at)
                    VALUES (?, ?, ?, ?, ?, 1.0, ?)
                    """,
                    (f"ttm_{row_id}", row_id, tt_handle, pr.get("url") or "", tt_flw, now_ts),
                )
            out = {k: v for k, v in cand.items() if k not in ("ratio_known", "views_known", "samples")}
            out.update({"id": row_id, "keyword": kw, "tiktok_status": tt_status, "tiktok_handle": tt_handle, "tiktok_followers": tt_flw, "sample_videos_json": samples_json})
            saved_rows.append(out)
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "method": used_method,
        "keyword": kw,
        "count": len(saved_rows),
        "goldmine_count": sum(1 for x in saved_rows if x.get("tiktok_status") == "UNCLAIMED_GOLDMINE"),
        "shorts_count": sum(1 for x in saved_rows if x.get("content_type") == "shorts"),
        "long_count": sum(1 for x in saved_rows if x.get("content_type") == "long"),
        "scanned_channels": len(raw),
        "api_errors": api_errors,
        "candidates": saved_rows,
    }


def import_csv_channels_to_cs_candidates(csv_dir_or_file: str = "") -> Dict[str, Any]:
    """Đọc toàn bộ file CSV kênh YouTube trong thư mục csv/ (DASHCAM_DE, POLICE_DE, EAT_KR, VLOG_KR, JP...) và nạp vào cs_candidates."""
    import csv as _csv

    ensure_ninesnier_parity_schema()
    if (csv_dir_or_file or "").strip():
        target_p = _confine_path(csv_dir_or_file)
        if target_p is None:
            return {"ok": False, "error": "Đường dẫn CSV nằm ngoài thư mục cho phép", "imported": 0}
    else:
        target_p = REPO_ROOT / "csv"
        if not target_p.exists():
            alt = Path.cwd() / "csv"
            if alt.exists():
                target_p = alt
    csv_files: List[Path] = []
    if target_p.is_file() and target_p.suffix.lower() == ".csv":
        csv_files = [target_p]
    elif target_p.is_dir():
        csv_files = sorted(target_p.glob("*.csv"))
    if not csv_files:
        return {"ok": False, "error": f"Không tìm thấy file CSV nào tại {target_p}", "imported": 0}

    def _to_int(val: Any) -> int:
        try:
            return int(float(str(val or "0").replace(",", "").strip() or 0))
        except Exception:
            return 0

    def _to_float(val: Any) -> float:
        try:
            return float(str(val or "0").replace(",", "").strip() or 0.0)
        except Exception:
            return 0.0

    now_ts = int(time.time())
    imported = 0
    by_topic: Dict[str, int] = {}
    by_country: Dict[str, int] = {}
    conn = _connect_db()
    try:
        for cf in csv_files:
            topic_group = cf.stem.upper()
            inferred_cc = topic_group.split("_")[-1] if "_" in topic_group else (topic_group if len(topic_group) == 2 else "")
            with cf.open("r", encoding="utf-8-sig", errors="replace") as f:
                reader = _csv.DictReader(f)
                for row in reader:
                    cid = str(row.get("channel_id") or "").strip()
                    name = str(row.get("title") or row.get("name") or "").strip()
                    handle = str(row.get("handle") or "").strip()
                    if handle and not handle.startswith("@"):
                        handle = f"@{handle}"
                    raw_url = str(row.get("channel_url") or row.get("url") or "").strip()
                    if not cid and not handle and not raw_url:
                        continue
                    if not cid:
                        cid = handle or raw_url
                    if handle.startswith("@"):
                        url = f"https://www.youtube.com/{handle}/shorts"
                    elif raw_url:
                        url = raw_url.rstrip("/") + ("/shorts" if not raw_url.rstrip("/").endswith(("/shorts", "/videos")) else "")
                    else:
                        url = f"https://www.youtube.com/channel/{cid}/shorts"
                    cc = str(row.get("country") or row.get("target_market") or inferred_cc or "").strip().upper()
                    cat = str(row.get("category") or "").strip()
                    m_topics = str(row.get("main_topics") or "").strip()
                    dom_type = str(row.get("dominant_content_type") or "").strip()
                    full_cat = f"{cat} ({m_topics})" if (cat and m_topics and m_topics not in cat) else (cat or m_topics)
                    subs = _to_int(row.get("subscribers"))
                    v_cnt = _to_int(row.get("video_count"))
                    tot_vw = _to_int(row.get("total_views"))
                    avg_vw = _to_int(row.get("avg_views"))
                    sim_val = _to_float(row.get("similarity"))
                    up_wk = _to_float(row.get("uploads_week"))
                    raw_last = str(row.get("last_active") or "").strip()
                    last_iso = raw_last
                    m_dt = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", raw_last)
                    if m_dt:
                        last_iso = f"{int(m_dt.group(3)):04d}-{int(m_dt.group(1)):02d}-{int(m_dt.group(2)):02d}"
                    latest_loc = str(row.get("latest_video_location") or "").strip()
                    s_ratio = _to_float(row.get("short_video_ratio") or row.get("shorts_ratio"))
                    if s_ratio > 1.0:
                        s_ratio = round(s_ratio / 100.0, 2)
                    kw = f"CSV:{topic_group}"
                    row_id = f"cs_{hashlib.md5(cid.encode()).hexdigest()[:12]}"
                    conn.execute(
                        """
                        INSERT INTO cs_candidates (
                            id, yt_channel_id, url, name, handle, subscribers, video_count,
                            avg_views, shorts_ratio, age_days, keyword, tiktok_status,
                            tiktok_handle, tiktok_followers, created_at, country, topic_group, category,
                            main_topics, dominant_content_type, similarity, total_views,
                            uploads_week, last_active, latest_video_location
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 'UNCLAIMED_GOLDMINE', '', 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(yt_channel_id) DO UPDATE SET
                            url = excluded.url,
                            name = excluded.name,
                            handle = CASE WHEN excluded.handle != '' THEN excluded.handle ELSE cs_candidates.handle END,
                            subscribers = excluded.subscribers,
                            video_count = excluded.video_count,
                            avg_views = excluded.avg_views,
                            shorts_ratio = excluded.shorts_ratio,
                            country = excluded.country,
                            topic_group = CASE
                                WHEN cs_candidates.topic_group = '' OR cs_candidates.topic_group = excluded.topic_group THEN excluded.topic_group
                                WHEN INSTR(',' || cs_candidates.topic_group || ',', ',' || excluded.topic_group || ',') > 0 THEN cs_candidates.topic_group
                                ELSE cs_candidates.topic_group || ',' || excluded.topic_group
                            END,
                            category = excluded.category,
                            main_topics = excluded.main_topics,
                            dominant_content_type = excluded.dominant_content_type,
                            similarity = excluded.similarity,
                            total_views = excluded.total_views,
                            uploads_week = excluded.uploads_week,
                            last_active = excluded.last_active,
                            latest_video_location = excluded.latest_video_location,
                            keyword = excluded.keyword
                        """,
                        (
                            row_id, cid, url, name or handle or cid, handle,
                            subs, v_cnt, avg_vw, s_ratio, kw, now_ts, cc, topic_group, full_cat,
                            m_topics, dom_type, sim_val, tot_vw, up_wk, last_iso, latest_loc,
                        ),
                    )
                    imported += 1
                    by_topic[topic_group] = by_topic.get(topic_group, 0) + 1
                    if cc:
                        by_country[cc] = by_country.get(cc, 0) + 1
        conn.commit()
    finally:
        conn.close()
    return {
        "ok": True,
        "imported": imported,
        "files": [f.name for f in csv_files],
        "by_topic": by_topic,
        "by_country": by_country,
    }


def list_cs_candidates(
    limit: int = 500,
    country: str = "",
    topic_group: str = "",
    keyword: str = "",
) -> List[Dict[str, Any]]:
    ensure_ninesnier_parity_schema()
    conn = _connect_db()
    try:
        csv_cnt = conn.execute("SELECT COUNT(*) FROM cs_candidates WHERE topic_group != '' AND total_views > 0").fetchone()[0]
    except Exception:
        csv_cnt = 0
    finally:
        conn.close()
    if csv_cnt == 0 and (REPO_ROOT / "csv").is_dir():
        try:
            import_csv_channels_to_cs_candidates(str(REPO_ROOT / "csv"))
        except Exception:
            pass

    conn = _connect_db()
    try:
        clauses: List[str] = []
        params: List[Any] = []
        cc = (country or "").strip().upper()
        if cc and cc not in ("ALL", "TẤT CẢ"):
            clauses.append("UPPER(country) = ?")
            params.append(cc)
        tg = (topic_group or "").strip().upper()
        if tg and tg not in ("ALL", "TẤT CẢ"):
            clauses.append("INSTR(',' || UPPER(topic_group) || ',', ',' || ? || ',') > 0")
            params.append(tg)
        kw = (keyword or "").strip().lower()
        if kw:
            clauses.append("(LOWER(name) LIKE ? OR LOWER(handle) LIKE ? OR LOWER(category) LIKE ? OR LOWER(topic_group) LIKE ? OR LOWER(main_topics) LIKE ?)")
            like_v = f"%{kw}%"
            params.extend([like_v, like_v, like_v, like_v, like_v])
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(int(limit))
        rows = conn.execute(
            f"SELECT * FROM cs_candidates {where_sql} ORDER BY total_views DESC, subscribers DESC, avg_views DESC LIMIT ?",
            tuple(params),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _fetch_yt_channel_samples(yt_channel_id: str, url: str = "", limit: int = 6) -> List[Dict[str, Any]]:
    """Lấy tối đa `limit` video mẫu của kênh YouTube: ưu tiên Atom RSS (nhanh ~150ms, không tốn quota), fallback yt-dlp."""
    import xml.etree.ElementTree as ET

    ycid = str(yt_channel_id or "").strip()
    ch_url = str(url or "").strip()
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if not ycid.startswith("UC") and ch_url.startswith("http"):
        try:
            page_url = re.sub(r"/(shorts|videos|streams|featured)/?$", "", ch_url.rstrip("/"))
            req = urllib.request.Request(page_url, headers={**headers, "Cookie": "CONSENT=YES+cb.20210328-17-p0.en+FX+417"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                body = resp.read().decode("utf-8", errors="ignore")
            m_uc = re.search(r'"externalId":"(UC[A-Za-z0-9_-]+)"', body) or re.search(r'itemprop="identifier"\s+content="(UC[A-Za-z0-9_-]+)"', body)
            if m_uc:
                ycid = m_uc.group(1).strip()
        except Exception:
            pass

    if ycid.startswith("UC"):
        try:
            rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={urllib.parse.quote(ycid)}"
            req = urllib.request.Request(rss_url, headers=headers)
            with urllib.request.urlopen(req, timeout=6) as resp:
                xml_bytes = resp.read()
            root = ET.fromstring(xml_bytes)
            atom_ns = "{http://www.w3.org/2005/Atom}"
            yt_ns = "{http://www.youtube.com/xml/schemas/2015}"
            media_ns = "{http://search.yahoo.com/mrss/}"
            items: List[Dict[str, Any]] = []
            for entry in root.findall(f"{atom_ns}entry"):
                vid = (entry.findtext(f"{yt_ns}videoId") or "").strip()
                title = (entry.findtext(f"{atom_ns}title") or "").strip()
                stats_el = entry.find(f".//{media_ns}statistics")
                views = int((stats_el.attrib.get("views") or 0)) if stats_el is not None else 0
                if vid:
                    items.append({"id": vid, "title": title, "views": views})
                if len(items) >= limit:
                    break
            cleaned = _clean_sample_videos(items, limit=limit)
            if cleaned:
                return cleaned
        except Exception:
            pass

    if ch_url.startswith("http"):
        try:
            proc = subprocess.run(
                [multi_downloader._ytdlp_bin(), "--flat-playlist", "--dump-json", "--no-warnings", "--playlist-end", str(limit), ch_url],
                capture_output=True, text=True, timeout=12,
            )
            items = []
            for ln in (proc.stdout or "").splitlines():
                if ln.startswith("{"):
                    try:
                        obj = json.loads(ln)
                        items.append({"id": obj.get("id"), "title": obj.get("title") or "", "views": obj.get("view_count") or 0})
                    except Exception:
                        pass
            return _clean_sample_videos(items, limit=limit)
        except Exception:
            pass
    return []


def fetch_cs_candidate_previews(candidate_ids: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    """Trả về danh sách video mẫu cho tối đa 40 kênh ứng viên; tự lấy qua YouTube RSS và lưu cache DB nếu chưa có."""
    from concurrent.futures import ThreadPoolExecutor

    ensure_ninesnier_parity_schema()
    ids = list(dict.fromkeys(str(x).strip() for x in (candidate_ids or []) if str(x).strip()))[:40]
    if not ids:
        return {}

    conn = _connect_db()
    try:
        marks = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"SELECT id, yt_channel_id, url, sample_videos_json FROM cs_candidates WHERE id IN ({marks})",
            tuple(ids),
        ).fetchall()
    finally:
        conn.close()

    previews: Dict[str, List[Dict[str, Any]]] = {}
    missing: List[Dict[str, str]] = []
    for r in rows:
        rid = str(r["id"])
        raw = str(r["sample_videos_json"] or "").strip()
        cached: List[Dict[str, Any]] = []
        if raw:
            try:
                cached = _clean_sample_videos(json.loads(raw))
            except Exception:
                cached = []
        if cached:
            previews[rid] = cached
        else:
            missing.append({"id": rid, "yt_channel_id": str(r["yt_channel_id"] or ""), "url": str(r["url"] or "")})

    if missing:
        fetched: List[Tuple[str, List[Dict[str, Any]]]] = []
        with ThreadPoolExecutor(max_workers=min(8, len(missing))) as ex:
            for m, samples in zip(missing, ex.map(lambda m: _fetch_yt_channel_samples(m["yt_channel_id"], m["url"], limit=6), missing)):
                previews[m["id"]] = samples
                if samples:
                    fetched.append((m["id"], samples))
        if fetched:
            conn = _connect_db()
            try:
                for rid, samples in fetched:
                    conn.execute(
                        "UPDATE cs_candidates SET sample_videos_json = ? WHERE id = ?",
                        (json.dumps(samples, ensure_ascii=False), rid),
                    )
                conn.commit()
            finally:
                conn.close()

    return previews


def fetch_youtube_channel_avatar_and_info(
    yt_url_or_id: str,
    yt_channel_id: str = "",
    target_channel_id: int = 0,
) -> Dict[str, Any]:
    """Tải Avatar thật (800x800 PNG + khử trùng dHash) và thông tin (Tên, Handle, Link, Mô tả) của kênh YouTube."""
    import html as _html

    raw = str(yt_url_or_id or "").strip()
    ycid = str(yt_channel_id or "").strip()
    if raw.startswith("http"):
        page_url = re.sub(r"/(shorts|videos|streams|featured)/?$", "", raw.rstrip("/"))
    elif raw.startswith("@"):
        page_url = f"https://www.youtube.com/{raw}"
    elif ycid.startswith("UC"):
        page_url = f"https://www.youtube.com/channel/{ycid}"
    else:
        page_url = f"https://www.youtube.com/@{raw.lstrip('@')}"

    slug = re.sub(r"[^A-Za-z0-9_-]", "_", (ycid or raw.split("/")[-1]).lstrip("@"))[:36] or "yt_ch"
    avatar_dir = paths.STATIC_DIR / "channel_avatars"
    avatar_dir.mkdir(parents=True, exist_ok=True)
    yt_av_file = avatar_dir / f"yt_{slug}.png"
    ch_av_file = (avatar_dir / f"ch_{int(target_channel_id)}.png") if int(target_channel_id or 0) > 0 else None

    avatar_url = ""
    title = ""
    description = ""
    handle = ""
    try:
        req = urllib.request.Request(
            page_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
                "Cookie": "CONSENT=YES+cb.20210328-17-p0.en+FX+417",
            },
        )
        body = urllib.request.urlopen(req, timeout=8).read().decode("utf-8", errors="ignore")
        m_img = (
            re.search(r'<meta\s+property="og:image"\s+content="([^"]+)"', body)
            or re.search(r'"avatar":\{"thumbnails":\[\{"url":"([^"]+)"', body)
        )
        if m_img:
            avatar_url = _html.unescape(m_img.group(1).strip())
        m_tit = re.search(r'<meta\s+property="og:title"\s+content="([^"]+)"', body)
        if m_tit:
            title = _html.unescape(m_tit.group(1).strip())
        m_desc = re.search(r'<meta\s+property="og:description"\s+content="([^"]+)"', body)
        if m_desc:
            description = _html.unescape(m_desc.group(1).strip())
        m_hdl = re.search(r'"vanityChannelUrl":"https?://www\.youtube\.com/(@[^"]+)"', body)
        if m_hdl:
            handle = m_hdl.group(1).strip()
        if not ycid:
            m_uc = re.search(r'<meta\s+itemprop="identifier"\s+content="(UC[A-Za-z0-9_-]+)"', body) or re.search(
                r'"externalId":"(UC[A-Za-z0-9_-]+)"', body
            )
            if m_uc:
                ycid = m_uc.group(1).strip()
    except Exception:
        pass

    local_path_str = str(yt_av_file) if yt_av_file.is_file() else ""
    if avatar_url:
        try:
            img_req = urllib.request.Request(avatar_url, headers={"User-Agent": "Mozilla/5.0"})
            img_bytes = urllib.request.urlopen(img_req, timeout=8).read()
            if img_bytes and len(img_bytes) > 512:
                try:
                    from bkt_web import tiktok_profile_ops
                    norm = tiktok_profile_ops.normalize_uploaded_avatar(
                        img_bytes, channel_id=int(target_channel_id or 0), save_to_static=bool(target_channel_id and int(target_channel_id) > 0)
                    )
                    png_bytes = norm.get("png_bytes") or img_bytes
                except Exception:
                    png_bytes = img_bytes
                yt_av_file.write_bytes(png_bytes)
                if ch_av_file is not None and not ch_av_file.is_file():
                    ch_av_file.write_bytes(png_bytes)
                local_path_str = str(ch_av_file if ch_av_file is not None else yt_av_file)
        except Exception:
            pass
    elif yt_av_file.is_file() and ch_av_file is not None:
        try:
            _shutil.copy2(yt_av_file, ch_av_file)
            local_path_str = str(ch_av_file)
        except Exception:
            pass

    if ycid:
        try:
            conn = _connect_db()
            conn.execute(
                "UPDATE cs_candidates SET avatar=CASE WHEN ?<>'' THEN ? ELSE avatar END, "
                "avatar_local_path=CASE WHEN ?<>'' THEN ? ELSE avatar_local_path END WHERE yt_channel_id=?",
                (avatar_url, avatar_url, local_path_str, local_path_str, ycid),
            )
            conn.commit()
            conn.close()
        except Exception:
            pass

    return {
        "ok": bool(avatar_url or local_path_str or title),
        "yt_channel_id": ycid,
        "url": f"{page_url}/shorts",
        "page_url": page_url,
        "title": title,
        "handle": handle,
        "description": description[:240],
        "avatar_url": avatar_url,
        "avatar_local_path": local_path_str,
    }


def fixed_source(config: Any) -> str:
    """Nguồn 1-1 đã gán cho kênh ('' = chưa gán). Đã có nguồn thì không luồng tự động nào được đổi."""
    if not isinstance(config, dict):
        return ""
    for key in ("yt_url", "source_channel"):
        val = str(config.get(key) or "").strip()
        if val and val != "[AUTO_BY_ASSIGNED]":
            return val
    return ""


def fixed_topic(config: Any) -> str:
    """Chủ đề đã gán; AUTO_<nước> chỉ là giá trị giữ chỗ nên coi như chưa gán."""
    topic = str(config.get("topic_group") or "").strip() if isinstance(config, dict) else ""
    return "" if topic.upper().startswith("AUTO_") else topic


def assign_youtube_channels_by_country_one_to_one(
    country: str = "",
    topic_group: str = "",
    target_channel_ids: Optional[List[int]] = None,
    only_goldmine: bool = False,
    fetch_avatar: bool = True,
    overwrite_existing: bool = False,
    edit_preset: str = "keep_content_antidup",
) -> Dict[str, Any]:
    """
    Gán 1-1 Kênh YouTube Nguồn (từ kho CSV `cs_candidates`) vào Acc TikTok theo đúng Quốc Gia (DE, GB, KR, JP):
    - Đảm bảo 1 Kênh YouTube chỉ gán cho đúng 1 Acc TikTok duy nhất (chống trùng nguồn giữa các acc).
    - Tự động tải Avatar thật (800x800 PNG đã biến đổi dHash), Link kênh, Tên kênh, @handle, Chủ đề.
    - Lưu đầy đủ vào `channels.raise_config` (JSON), `channels.note`, `channels.upload_folder`, `cs_candidates` và `gv_channels`.
    - Kênh đã có nguồn được giữ nguyên; `overwrite_existing` chỉ có tác dụng khi chỉ đích danh kênh qua `target_channel_ids`.
    - Kênh đã có chủ đề nhưng thiếu nguồn chỉ nhận nguồn cùng chủ đề.
    """
    overwrite_existing = bool(overwrite_existing and target_channel_ids)
    from concurrent.futures import ThreadPoolExecutor

    ensure_ninesnier_parity_schema()
    cands = list_cs_candidates(limit=1000, country=country, topic_group=topic_group)
    if only_goldmine:
        cands = [c for c in cands if str(c.get("tiktok_status") or "") != "MATCHED_ON_TIKTOK"]
    cands.sort(
        key=lambda c: (
            0 if str(c.get("tiktok_status") or "") == "UNCLAIMED_GOLDMINE" else 1,
            0 if any(k in str(c.get("topic_group") or "") for k in ("EAT_KR", "DASHCAM_")) else 1,
            -float(c.get("shorts_ratio") or 0.0),
            -int(c.get("avg_views") or 0),
        )
    )

    all_dbs = [
        paths.DB_PATH,
        REPO_ROOT / "bkt_web" / "bkt_channels.db",
        REPO_ROOT / "bkt_channels.db",
        Path("/Users/quinguyen/Code/SSMATool Tiktok/bkt_web/bkt_channels.db"),
    ]
    uniq_dbs: List[Path] = []
    for p in all_dbs:
        try:
            rp = Path(p).resolve()
            if rp.is_file() and rp not in uniq_dbs:
                uniq_dbs.append(rp)
        except Exception:
            pass
    if not uniq_dbs:
        uniq_dbs = [paths.DB_PATH]

    conn = _connect_db(uniq_dbs[0])
    try:
        ch_cols = {r[1] for r in conn.execute("PRAGMA table_info(channels)").fetchall()}
        if "raise_config" not in ch_cols:
            conn.execute("ALTER TABLE channels ADD COLUMN raise_config TEXT DEFAULT ''")
            conn.commit()
        alive_sql = (
            "UPPER(COALESCE(status,'')) NOT LIKE '%DIE%' "
            "AND UPPER(COALESCE(status,'')) NOT LIKE '%SUSPEND%' "
            "AND UPPER(COALESCE(status,'')) NOT LIKE '%LOCK%' "
            "AND COALESCE(status,'') != 'THÙNG RÁC'"
        )
        if target_channel_ids:
            clean_tids = [int(x) for x in target_channel_ids if int(x) > 0]
            ph = ",".join("?" for _ in clean_tids)
            ch_rows = conn.execute(
                f"SELECT id, username, country, COALESCE(note,''), COALESCE(raise_config,''), COALESCE(vpn_config,'') "
                f"FROM channels WHERE id IN ({ph}) AND {alive_sql} ORDER BY id DESC",
                clean_tids,
            ).fetchall()
        else:
            cc_flt = (country or "").strip().upper()
            if cc_flt and cc_flt not in ("ALL", "TẤT CẢ"):
                ch_rows = conn.execute(
                    f"SELECT id, username, country, COALESCE(note,''), COALESCE(raise_config,''), COALESCE(vpn_config,'') "
                    f"FROM channels WHERE UPPER(COALESCE(country,''))=? AND {alive_sql} ORDER BY id DESC",
                    (cc_flt,),
                ).fetchall()
            else:
                ch_rows = conn.execute(
                    f"SELECT id, username, country, COALESCE(note,''), COALESCE(raise_config,''), COALESCE(vpn_config,'') "
                    f"FROM channels WHERE UPPER(COALESCE(country,'')) IN ('DE','GB','KR','JP') AND {alive_sql} ORDER BY id DESC"
                ).fetchall()

        # Tập hợp các kênh YouTube đã được gán trước đó để không gán trùng
        used_yt_ids: set = set()
        used_handles: set = set()
        for r_cs in conn.execute("SELECT yt_channel_id, handle, assigned_channel_id FROM cs_candidates WHERE COALESCE(assigned_channel_id,0) > 0").fetchall():
            if not overwrite_existing:
                if r_cs[0]:
                    used_yt_ids.add(str(r_cs[0]).strip())
                if r_cs[1]:
                    used_handles.add(str(r_cs[1]).strip().lower())
        for _cid_r, _un_r, _cc_r, note_r, rcfg_r, _vc_r in conn.execute(
            "SELECT id, username, country, COALESCE(note,''), COALESCE(raise_config,''), COALESCE(vpn_config,'') FROM channels"
        ).fetchall():
            for m_h in re.findall(r"@([A-Za-z0-9._-]+)", f"{note_r} {rcfg_r}"):
                used_handles.add(f"@{m_h.lower()}")
    finally:
        conn.close()

    # Phân nhóm ứng viên YouTube theo quốc gia
    cands_by_cc: Dict[str, List[Dict[str, Any]]] = {}
    for c_row in cands:
        cc_c = str(c_row.get("country") or "DE").strip().upper()
        if cc_c == "UK":
            cc_c = "GB"
        ycid = str(c_row.get("yt_channel_id") or "").strip()
        yhdl = str(c_row.get("handle") or "").strip().lower()
        if not overwrite_existing and (ycid in used_yt_ids or (yhdl and yhdl in used_handles)):
            continue
        cands_by_cc.setdefault(cc_c, []).append(c_row)

    # Ghép cặp 1-1 theo đúng quốc gia của từng acc TikTok
    pairs: List[Tuple[sqlite3.Row, Dict[str, Any]]] = []
    for ch in ch_rows:
        cid = int(ch[0])
        uname = str(ch[1] or f"ch{cid}")
        cc_ch = str(ch[2] or "DE").strip().upper()
        if cc_ch == "UK":
            cc_ch = "GB"
        try:
            rc_obj = json.loads(str(ch[4] or "").strip() or "{}")
        except ValueError:
            rc_obj = {}
        if not overwrite_existing and (fixed_source(rc_obj) or (isinstance(rc_obj, dict) and rc_obj.get("yt_channel_id"))):
            continue
        pool = cands_by_cc.get(cc_ch) or []
        want_topic = "" if overwrite_existing else fixed_topic(rc_obj)
        pick = next((i for i, c in enumerate(pool) if not want_topic or str(c.get("topic_group") or "").strip() == want_topic), None)
        if pick is None:
            continue
        chosen_yt = pool.pop(pick)
        pairs.append((ch, chosen_yt))

    if not pairs:
        return {
            "ok": False,
            "assigned_count": 0,
            "assignments": [],
            "msg": "Không tìm thấy cặp Acc TikTok <-> Kênh YouTube CSV cùng quốc gia nào chưa gán (kênh đã gán được giữ cố định 1-1)!",
        }

    # Tải song song Avatar thật của các kênh YouTube được chọn
    av_results: Dict[int, Dict[str, Any]] = {}
    if fetch_avatar:
        def _fetch_one(pair_item):
            ch_r, yt_r = pair_item
            cid_i = int(ch_r[0])
            return cid_i, fetch_youtube_channel_avatar_and_info(
                str(yt_r.get("url") or yt_r.get("handle") or ""),
                str(yt_r.get("yt_channel_id") or ""),
                target_channel_id=cid_i,
            )

        with ThreadPoolExecutor(max_workers=min(8, len(pairs))) as ex:
            for cid_k, av_info in ex.map(_fetch_one, pairs):
                av_results[cid_k] = av_info

    now_ts = int(time.time())
    assignments: List[Dict[str, Any]] = []
    uploads_root = paths.DB_PATH.parent / "uploads"
    db_updates: List[Tuple[str, str, str, str, int, str, int, str, str, str, str, str]] = []

    for ch_r, yt_r in pairs:
        cid = int(ch_r[0])
        uname = str(ch_r[1] or f"ch{cid}")
        cc_ch = str(ch_r[2] or yt_r.get("country") or "DE").strip().upper()
        prev_note = str(ch_r[3] or "")
        prev_rcfg = str(ch_r[4] or "")

        ycid = str(yt_r.get("yt_channel_id") or "").strip()
        yt_url = str(yt_r.get("url") or "").strip()
        yt_name = str(yt_r.get("name") or "").strip()
        yt_handle = str(yt_r.get("handle") or "").strip()
        if yt_handle and not yt_handle.startswith("@"):
            yt_handle = f"@{yt_handle}"
        t_grp = str(yt_r.get("topic_group") or "").strip()
        cat = str(yt_r.get("category") or "").strip()
        subs = int(yt_r.get("subscribers") or 0)

        av_info = av_results.get(cid) or {}
        av_url = str(av_info.get("avatar_url") or yt_r.get("avatar") or "").strip()
        av_local = str(av_info.get("avatar_local_path") or yt_r.get("avatar_local_path") or "").strip()

        slug = re.sub(r"[^A-Za-z0-9_]", "_", (yt_handle or yt_name or ycid).lstrip("@"))[:28] or f"yt_{cid}"
        up_dir = uploads_root / f"{cc_ch}_ch{cid}_{slug}"
        up_dir.mkdir(parents=True, exist_ok=True)

        try:
            rcfg_dict = json.loads(prev_rcfg) if prev_rcfg.strip().startswith("{") else {}
        except Exception:
            rcfg_dict = {}
        rcfg_dict.update({
            "source_channel": yt_handle or yt_url,
            "source_platform": "youtube_shorts",
            "yt_channel_id": ycid,
            "yt_url": yt_url,
            "yt_name": yt_name,
            "yt_handle": yt_handle,
            "yt_avatar_url": av_url,
            "avatar_local_path": av_local,
            "topic_group": t_grp,
            "category": cat,
            "subscribers": subs,
            "country": cc_ch,
            "edit_preset": edit_preset,
            "assigned_at": now_ts,
        })
        rcfg_json = json.dumps(rcfg_dict, ensure_ascii=False)

        m_2fa = re.search(r"2fa\s*[:=]\s*([A-Z2-7]{16,32})\b", prev_note, re.I)
        tfa_str = f" | 2FA: {m_2fa.group(1).upper()}" if m_2fa else ""
        src_disp = yt_handle or yt_name or ycid
        new_note = f"{uname}{tfa_str} (Reup {src_disp} • {t_grp or cc_ch} • YT: {yt_name})"

        db_updates.append((
            cc_ch, str(up_dir), new_note, rcfg_json, cid,
            uname, now_ts, av_url, av_local, ycid, yt_url, f"{yt_name} ({yt_handle})"
        ))

        assignments.append({
            "channel_id": cid,
            "username": uname,
            "country": cc_ch,
            "yt_channel_id": ycid,
            "yt_name": yt_name,
            "yt_handle": yt_handle,
            "yt_url": yt_url,
            "yt_avatar_url": av_url,
            "avatar_local_path": av_local,
            "topic_group": t_grp,
            "subscribers": subs,
            "upload_folder": str(up_dir),
        })

    for dbf in uniq_dbs:
        try:
            ensure_ninesnier_parity_schema(dbf)
            c_db = sqlite3.connect(str(dbf), timeout=60)
            c_cols = {r[1] for r in c_db.execute("PRAGMA table_info(channels)").fetchall()}
            if "raise_config" not in c_cols:
                c_db.execute("ALTER TABLE channels ADD COLUMN raise_config TEXT DEFAULT ''")
            for (cc_ch, up_dir_s, new_note, rcfg_json, cid, uname, n_ts, av_url, av_local, ycid, yt_url, gv_name) in db_updates:
                c_db.execute(
                    "UPDATE channels SET country=?, upload_folder=?, note=?, raise_config=? WHERE id=?",
                    (cc_ch, up_dir_s, new_note, rcfg_json, cid),
                )
                c_db.execute(
                    "UPDATE cs_candidates SET assigned_channel_id=0, assigned_username='' WHERE assigned_channel_id=? AND yt_channel_id<>?",
                    (cid, ycid),
                )
                c_db.execute(
                    """UPDATE cs_candidates
                       SET assigned_channel_id=?, assigned_username=?, assigned_at=?,
                           avatar=CASE WHEN ?<>'' THEN ? ELSE avatar END,
                           avatar_local_path=CASE WHEN ?<>'' THEN ? ELSE avatar_local_path END
                       WHERE yt_channel_id=?""",
                    (cid, uname, n_ts, av_url, av_url, av_local, av_local, ycid),
                )
                c_db.execute(
                    """INSERT OR REPLACE INTO gv_channels
                       (id, source, url, name, avatar, target_channel_id, pending_dir, backfill_mode, backfill_count, backfill_hours, max_duration, created_at)
                       VALUES (?, 'youtube', ?, ?, ?, ?, ?, 'count', 5, 48, 180, ?)""",
                    (f"gv_yt_{cid}", yt_url, gv_name, av_local or av_url, cid, up_dir_s, n_ts),
                )
            c_db.commit()
            c_db.close()
        except Exception as e_db:
            print(f"[assign_youtube_channels_by_country_one_to_one] DB update error on {dbf}: {e_db}")

    by_cc_cnt: Dict[str, int] = {}
    for a in assignments:
        by_cc_cnt[a["country"]] = by_cc_cnt.get(a["country"], 0) + 1
    cc_summary = ", ".join(f"{k}: {v} kênh" for k, v in sorted(by_cc_cnt.items()))
    return {
        "ok": True,
        "assigned_count": len(assignments),
        "by_country": by_cc_cnt,
        "assignments": assignments,
        "msg": f"Đã gán 1-1 thành công {len(assignments)} Kênh YouTube (kèm Link + Avatar 800x800) cho Acc TikTok theo quốc gia ({cc_summary})!",
    }


def _compute_image_dhash(img_url: str) -> Optional[int]:
    """Tính 64-bit Perceptual Difference Hash (dHash) của ảnh thumbnail (tự crop khung dọc 9:16 nếu ảnh ngang)."""
    if not img_url or not str(img_url).startswith("http"):
        return None
    try:
        import io
        from PIL import Image

        sess = cffi_requests.Session(impersonate="chrome120")
        try:
            r = sess.get(str(img_url), timeout=8)
            if r.status_code != 200 or len(r.content) < 500:
                return None
            im = Image.open(io.BytesIO(r.content)).convert("L")
        finally:
            sess.close()
        w, h = im.size
        if w > h and h > 0:
            target_w = max(16, int(h * 9 / 16))
            left = max(0, (w - target_w) // 2)
            im = im.crop((left, 0, min(w, left + target_w), h))
        im = im.resize((9, 8), Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.ANTIALIAS)
        pixels = list(im.getdata())
        bits = 0
        for row_i in range(8):
            offset = row_i * 9
            for col_i in range(8):
                bits = (bits << 1) | (1 if pixels[offset + col_i] > pixels[offset + col_i + 1] else 0)
        return bits
    except Exception:
        return None


def _hamming_distance_64(h1: Optional[int], h2: Optional[int]) -> int:
    if h1 is None or h2 is None:
        return 64
    return bin((int(h1) ^ int(h2)) & ((1 << 64) - 1)).count("1")


def check_youtube_video_on_tiktok(
    yt_video_id: str,
    title: str = "",
    duration: int = 0,
    author_handle: str = "",
    yt_thumb_url: str = "",
    deep_verify: bool = True,
) -> Dict[str, Any]:
    """
    Kiểm tra 1 video YouTube (Shorts/Video) đã được đăng lên TikTok chưa qua 3 tầng:
    1. CSDL nội bộ (upload_tasks, gv_downloaded, downloaded_videos).
    2. Tìm kiếm toàn sàn TikTok (Yahoo/DDG site:tiktok.com/@.../video/...) theo tiêu đề gốc & handle.
    3. Đối chiếu Thời lượng (±3s), Độ tương đồng tiêu đề (SequenceMatcher) và 64-bit Perceptual dHash ảnh bìa.
    """
    import difflib

    vid = str(yt_video_id or "").strip()
    raw_title = str(title or "").strip()
    clean_title = re.sub(r"#\S+", "", raw_title)
    clean_title = re.sub(r"[^\w\s\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]", " ", clean_title)
    clean_title = re.sub(r"\s+", " ", clean_title).strip()
    yt_dur = int(duration or 0)

    # 1. Kiểm tra trong CSDL nội bộ
    if vid:
        conn = _connect_db()
        try:
            like_pat = f"%{vid}%"
            for tbl, col in [("upload_tasks", "video_path"), ("gv_downloaded", "video_id"), ("used_video_ledger", "source_video_id")]:
                try:
                    extra = " AND COALESCE(status, '') != 'CANCELLED'" if tbl == "upload_tasks" else ""
                    row = conn.execute(f"SELECT {col} FROM {tbl} WHERE {col} LIKE ?{extra} LIMIT 1", (like_pat,)).fetchone()
                    if row:
                        return {
                            "ok": True,
                            "exists_on_tiktok": True,
                            "match_type": "LOCAL_DB",
                            "matched_url": str(row[0]),
                            "title_similarity": 1.0,
                            "dhash_distance": 0,
                            "reason": f"Đã có trong hệ thống nội bộ ({tbl})",
                        }
                except Exception:
                    pass
        finally:
            conn.close()

    if len(clean_title) < 3 and not vid:
        return {"ok": True, "exists_on_tiktok": False, "match_type": "CLEAN", "matched_url": "", "reason": "Chưa có trên TikTok"}

    # 2. Tìm kiếm các video TikTok ứng viên theo tiêu đề gốc
    words = [w for w in clean_title.split(" ") if len(w) >= 2]
    search_phrase = " ".join(words[:7]) if words else clean_title[:40]
    handle_clean = re.sub(r"[^A-Za-z0-9._]", "", (author_handle or "").lstrip("@")).lower()
    queries = []
    if search_phrase:
        queries.append(f'site:tiktok.com "{search_phrase}"')
    if handle_clean and search_phrase:
        queries.append(f'site:tiktok.com/@{handle_clean} { " ".join(words[:4]) }')

    candidate_urls: List[str] = []
    sess = cffi_requests.Session(impersonate="chrome120")
    try:
        for q in queries[:2]:
            for search_url in [
                "https://search.yahoo.com/search?p=" + urllib.parse.quote(q),
                "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(q),
            ]:
                try:
                    resp = sess.get(search_url, timeout=7)
                    if resp.status_code == 200:
                        dec = urllib.parse.unquote(resp.text)
                        for u in re.findall(r"https?://(?:www\.)?tiktok\.com/@[A-Za-z0-9._-]+/video/\d+", dec):
                            if u not in candidate_urls:
                                candidate_urls.append(u)
                    if len(candidate_urls) >= 3:
                        break
                except Exception:
                    pass
            if len(candidate_urls) >= 3:
                break
    finally:
        sess.close()

    if not candidate_urls:
        return {
            "ok": True,
            "exists_on_tiktok": False,
            "match_type": "CLEAN",
            "matched_url": "",
            "title_similarity": 0.0,
            "dhash_distance": 64,
            "reason": "Chưa xuất hiện trên TikTok",
        }

    if not deep_verify:
        return {
            "ok": True,
            "exists_on_tiktok": True,
            "match_type": "SEARCH_HIT",
            "matched_url": candidate_urls[0],
            "title_similarity": 0.75,
            "dhash_distance": 64,
            "reason": f"Khớp tìm kiếm tiêu đề trên TikTok ({candidate_urls[0]})",
        }

    # 3. Xác minh sâu (Thời lượng + Độ giống tiêu đề + Perceptual dHash ảnh bìa)
    yt_thumb = yt_thumb_url or (f"https://i.ytimg.com/vi/{vid}/oar2.jpg" if vid else "")
    yt_dhash = _compute_image_dhash(yt_thumb)
    if yt_dhash is None and vid:
        yt_dhash = _compute_image_dhash(f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg")

    ytdlp = multi_downloader._ytdlp_bin()
    norm_yt = clean_title.lower()

    for tt_url in candidate_urls[:2]:
        try:
            proc = subprocess.run(
                [ytdlp, "--dump-json", "--no-warnings", "--skip-download", "--", tt_url],
                capture_output=True,
                text=True,
                timeout=12,
            )
            line = next((l for l in (proc.stdout or "").splitlines() if l.strip().startswith("{")), "")
            if not line:
                continue
            info = json.loads(line)
            tt_title_raw = str(info.get("title") or info.get("description") or "")
            tt_clean = re.sub(r"#\S+", "", tt_title_raw)
            tt_clean = re.sub(r"[^\w\s\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]", " ", tt_clean)
            tt_clean = re.sub(r"\s+", " ", tt_clean).strip().lower()
            tt_dur = int(info.get("duration") or 0)
            tt_thumb = str(info.get("thumbnail") or ((info.get("thumbnails") or [{}])[-1].get("url") if info.get("thumbnails") else "") or "")
            tt_author = str(info.get("uploader") or info.get("uploader_id") or "")

            title_sim = difflib.SequenceMatcher(None, norm_yt, tt_clean).ratio() if (norm_yt and tt_clean) else 0.0
            if norm_yt and tt_clean and (norm_yt in tt_clean or tt_clean in norm_yt) and min(len(norm_yt), len(tt_clean)) >= 6:
                title_sim = max(title_sim, 0.85)
            dur_ok = (yt_dur == 0 or tt_dur == 0 or abs(yt_dur - tt_dur) <= 3)

            tt_dhash = _compute_image_dhash(tt_thumb) if (yt_dhash is not None and tt_thumb) else None
            dhash_dist = _hamming_distance_64(yt_dhash, tt_dhash)

            if (dhash_dist <= 12 and dur_ok) or (title_sim >= 0.60 and dur_ok) or title_sim >= 0.80:
                return {
                    "ok": True,
                    "exists_on_tiktok": True,
                    "match_type": "TIKTOK_PUBLIC",
                    "matched_url": tt_url,
                    "tiktok_author": f"@{tt_author.lstrip('@')}" if tt_author else "",
                    "title_similarity": round(title_sim, 2),
                    "dhash_distance": dhash_dist,
                    "reason": f"Đã đăng trên TikTok ({tt_url} • giống tiêu đề {int(title_sim*100)}%, lệch dHash {dhash_dist}/64 bit)",
                }
        except Exception:
            continue

    return {
        "ok": True,
        "exists_on_tiktok": False,
        "match_type": "CLEAN",
        "matched_url": "",
        "title_similarity": 0.0,
        "dhash_distance": 64,
        "reason": "Chưa xuất hiện trên TikTok",
    }


# ==============================================================================
# 2. GETVIDEO CHANNEL WATCHER & AUTO-BACKFILL + WEIBO NATIVE SCRAPER
# ==============================================================================
def mint_weibo_visitor_cookie() -> str:
    """Tự sinh guest cookie SUB của Weibo qua genvisitor2 (chuẩn Ninesnier src\\social\\weibo.rs)."""
    sess = cffi_requests.Session(impersonate="chrome120")
    try:
        r = sess.post(
            "https://passport.weibo.com/visitor/genvisitor2",
            data={
                "cb": "visitor_gray_callback",
                "tid": "",
                "from": "weibo",
            },
            headers={"Referer": "https://passport.weibo.com/visitor/visitor"},
            timeout=12,
        )
        m = re.search(r'"sub"\s*:\s*"([^"]+)"', r.text)
        sub_p = re.search(r'"subp"\s*:\s*"([^"]+)"', r.text)
        if m:
            sub_val = m.group(1)
            subp_val = sub_p.group(1) if sub_p else ""
            cookie_str = f"SUB={sub_val}" + (f"; SUBP={subp_val}" if subp_val else "")
            return cookie_str
    except Exception:
        pass
    finally:
        sess.close()
    return ""


def fetch_weibo_channel_videos(url: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Quét danh sách video từ trang cá nhân Weibo (weibo.com/u/<uid> hoặc m.weibo.cn/u/<uid>)."""
    m_uid = re.search(r"(?:weibo\.com|weibo\.cn)/(?:u|profile)/(\d+)", url)
    if not m_uid:
        return []
    uid = m_uid.group(1)
    cookie_hdr = mint_weibo_visitor_cookie()
    sess = cffi_requests.Session(impersonate="chrome120")
    videos: List[Dict[str, Any]] = []
    try:
        headers = {
            "Referer": f"https://m.weibo.cn/u/{uid}",
            "X-Requested-With": "XMLHttpRequest",
        }
        if cookie_hdr:
            headers["Cookie"] = cookie_hdr
        r = sess.get(
            "https://m.weibo.cn/api/container/getIndex",
            params={"type": "uid", "value": uid, "containerid": f"107603{uid}"},
            headers=headers,
            timeout=15,
        )
        if r.status_code == 200:
            cards = ((r.json() or {}).get("data") or {}).get("cards") or []
            for card in cards:
                mblog = card.get("mblog") or {}
                pinfo = mblog.get("page_info") or {}
                if pinfo.get("type") == "video" or pinfo.get("media_info"):
                    minfo = pinfo.get("media_info") or {}
                    urls = pinfo.get("urls") or {}
                    mp4_url = (
                        urls.get("mp4_720p_mp4")
                        or urls.get("mp4_hd_mp4")
                        or minfo.get("mp4_720p_mp4")
                        or minfo.get("mp4_hd_url")
                        or minfo.get("stream_url_hd")
                        or minfo.get("stream_url")
                    )
                    vid_id = str(mblog.get("id") or mblog.get("mid") or "")
                    if vid_id and mp4_url:
                        clean_title = re.sub(r"<[^>]+>", "", mblog.get("text") or "")[:90].strip() or f"weibo_{vid_id}"
                        videos.append({
                            "id": vid_id,
                            "title": clean_title,
                            "url": f"https://m.weibo.cn/detail/{vid_id}",
                            "direct_mp4": mp4_url,
                            "duration": int(minfo.get("duration") or 0),
                        })
                        if len(videos) >= limit:
                            break
    except Exception:
        pass
    finally:
        sess.close()
    return videos


_WBI_MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]


def _sign_bilibili_wbi(params: Dict[str, Any], img_key: str, sub_key: str) -> Dict[str, str]:
    raw_wbi_key = img_key + sub_key
    mixin_key = "".join(raw_wbi_key[i] for i in _WBI_MIXIN_KEY_ENC_TAB if i < len(raw_wbi_key))[:32]
    signed = {str(k): re.sub(r"[!'()*]", "", str(v)) for k, v in params.items()}
    signed["wts"] = str(int(time.time()))
    query = urllib.parse.urlencode(sorted(signed.items()))
    signed["w_rid"] = hashlib.md5((query + mixin_key).encode("utf-8")).hexdigest()
    return signed


def _read_netscape_cookie_header(source: str) -> Dict[str, str]:
    ck_map: Dict[str, str] = {}
    ck_path = multi_downloader.cookie_file(source)
    if not ck_path or not Path(ck_path).is_file():
        return ck_map
    try:
        for line in Path(ck_path).read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            parts = s.split("\t")
            if len(parts) >= 7:
                ck_map[parts[5].strip()] = parts[6].strip()
            elif "=" in s and ";" in s:
                for kv in s.split(";"):
                    if "=" in kv:
                        k, v = kv.split("=", 1)
                        ck_map[k.strip()] = v.strip()
    except Exception:
        pass
    return ck_map


def fetch_bilibili_channel_videos(url: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Quét danh sách video Bilibili bằng WBI signature (src\\social\\bilibili.rs parity)."""
    m_mid = re.search(r"space\.bilibili\.com/(\d+)|^(\d+)$", (url or "").strip())
    if not m_mid:
        return []
    mid = m_mid.group(1) or m_mid.group(2)
    sess = cffi_requests.Session(impersonate="chrome120")
    videos: List[Dict[str, Any]] = []
    try:
        ck_map = _read_netscape_cookie_header("bilibili")
        headers = {
            "Referer": f"https://space.bilibili.com/{mid}/video",
            "Origin": "https://space.bilibili.com",
        }
        if ck_map:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in ck_map.items())
        nav = sess.get("https://api.bilibili.com/x/web-interface/nav", headers=headers, timeout=15).json()
        wbi_img = (nav.get("data") or {}).get("wbi_img") or {}
        img_key = Path(str(wbi_img.get("img_url") or "")).stem
        sub_key = Path(str(wbi_img.get("sub_url") or "")).stem
        if not img_key or not sub_key:
            return []
        params = _sign_bilibili_wbi(
            {
                "mid": mid,
                "ps": max(1, min(30, limit)),
                "tid": 0,
                "pn": 1,
                "keyword": "",
                "order": "pubdate",
                "platform": "web",
                "web_location": "1550101",
                "order_avoided": "true",
                "dm_img_list": "[]",
                "dm_img_str": "V2ViR0wgMS4wIChPcGVuR0wgRVMgMi4wIENocm9taXVtKQ",
                "dm_cover_img_str": "QU5HTEUgKE5WSURJQSwgTlZJRElBIEdlRm9yY2UgR1RYIDEwNTAgVGkgKDB4MDAwMDFDODIpIERpcmVjdDNEMTEgdnNfNV8wIHBzXzVfMCwgRDNEMTEpR29vZ2xlIEluYy4gKE5WSURJQS",
                "dm_img_inter": '{"ds":[],"wh":[0,0,0],"of":[0,0,0]}',
            },
            img_key,
            sub_key,
        )
        r = sess.get("https://api.bilibili.com/x/space/wbi/arc/search", params=params, headers=headers, timeout=15)
        vlist = (((r.json().get("data") or {}).get("list") or {}).get("vlist")) or []
        for item in vlist[:limit]:
            bvid = str(item.get("bvid") or "").strip()
            if not bvid:
                continue
            len_str = str(item.get("length") or "0:0")
            dur = 0
            try:
                pts = [int(x) for x in len_str.split(":")]
                dur = pts[0] * 60 + pts[1] if len(pts) == 2 else pts[0] * 3600 + pts[1] * 60 + pts[2]
            except Exception:
                pass
            videos.append({
                "id": bvid,
                "title": str(item.get("title") or bvid),
                "url": f"https://www.bilibili.com/video/{bvid}",
                "duration": dur,
            })
    except Exception:
        pass
    finally:
        sess.close()
    return videos


def fetch_douyin_channel_videos(url: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Quét danh sách video Douyin qua /aweme/v1/web/aweme/post (src\\social\\douyin.rs parity)."""
    sess = cffi_requests.Session(impersonate="chrome120")
    videos: List[Dict[str, Any]] = []
    try:
        target_url = (url or "").strip()
        ck_map = _read_netscape_cookie_header("douyin")
        headers = {"Referer": "https://www.douyin.com/"}
        if ck_map:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in ck_map.items())
        if "v.douyin.com" in target_url:
            resp0 = sess.get(target_url, headers=headers, allow_redirects=True, timeout=15)
            target_url = str(resp0.url or target_url)
        m_sec = re.search(r"douyin\.com/user/([A-Za-z0-9_-]+)", target_url)
        if not m_sec:
            return []
        sec_uid = m_sec.group(1)
        api_url = (
            f"https://www-hj.douyin.com/aweme/v1/web/aweme/post?"
            f"device_platform=webapp&aid=6383&channel=channel_pc_web&sec_user_id={urllib.parse.quote(sec_uid)}"
            f"&count={max(5, min(20, limit))}&publish_video_strategy_type=2"
        )
        r = sess.get(api_url, headers=headers, timeout=15)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            for aw in (r.json().get("aweme_list") or [])[:limit]:
                aid = str(aw.get("aweme_id") or "")
                v_obj = aw.get("video") or {}
                play_urls = ((v_obj.get("play_addr") or {}).get("url_list")) or []
                if aid:
                    videos.append({
                        "id": aid,
                        "title": str(aw.get("desc") or f"douyin_{aid}")[:90],
                        "url": f"https://www.douyin.com/video/{aid}",
                        "direct_mp4": play_urls[0] if play_urls else "",
                        "duration": int((v_obj.get("duration") or 0) // 1000),
                    })
    except Exception:
        pass
    finally:
        sess.close()
    return videos


def fetch_threads_channel_videos(url: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Quét danh sách bài video Threads qua GraphQL Barcelona (src\\social\\threads.rs parity)."""
    m_u = re.search(r"threads\.(?:net|com)/@?([A-Za-z0-9._]+)", (url or "").strip())
    username = m_u.group(1) if m_u else (url or "").strip().lstrip("@")
    if not username:
        return []
    sess = cffi_requests.Session(impersonate="chrome120")
    videos: List[Dict[str, Any]] = []
    try:
        ck_map = _read_netscape_cookie_header("threads") or _read_netscape_cookie_header("instagram")
        headers = {
            "x-ig-app-id": "238260118697367",
            "Referer": f"https://www.threads.com/@{username}",
            "Origin": "https://www.threads.com",
        }
        if ck_map:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in ck_map.items())
            if ck_map.get("csrftoken"):
                headers["x-csrftoken"] = ck_map["csrftoken"]
        page_resp = sess.get(f"https://www.threads.com/@{username}", headers=headers, timeout=15)
        html = page_resp.text or ""
        # Bóc trực tiếp các khối thread_items chứa video_versions từ SSR hoặc gọi GraphQL
        for m_v in re.finditer(r'"code"\s*:\s*"([A-Za-z0-9_-]{8,15})"[^{}]{0,1200}?"video_versions"\s*:\s*\[\s*\{\s*[^}]*?"url"\s*:\s*"([^"]+)"', html):
            code = m_v.group(1)
            mp4 = m_v.group(2).encode("utf-8").decode("unicode_escape")
            if code and mp4 and not any(v["id"] == code for v in videos):
                videos.append({
                    "id": code,
                    "title": f"threads_{username}_{code}",
                    "url": f"https://www.threads.com/@{username}/post/{code}",
                    "direct_mp4": mp4,
                    "duration": 0,
                })
                if len(videos) >= limit:
                    break
    except Exception:
        pass
    finally:
        sess.close()
    return videos


def fetch_instagram_channel_videos(url: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Quét danh sách Reels/Video Instagram qua /api/v1/users/web_profile_info (src\\social\\instagram.rs parity)."""
    m_u = re.search(r"instagram\.com/(?:reels?/|p/)?([A-Za-z0-9._]+)", (url or "").strip())
    username = m_u.group(1) if m_u else (url or "").strip().lstrip("@")
    if not username or username in ("reel", "reels", "p", "explore"):
        return []
    sess = cffi_requests.Session(impersonate="chrome120")
    videos: List[Dict[str, Any]] = []
    try:
        ck_map = _read_netscape_cookie_header("instagram")
        headers = {
            "x-ig-app-id": "936619743392459",
            "Referer": f"https://www.instagram.com/{username}/",
            "X-Requested-With": "XMLHttpRequest",
        }
        if ck_map:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in ck_map.items())
            if ck_map.get("csrftoken"):
                headers["x-csrftoken"] = ck_map["csrftoken"]
        r = sess.get(f"https://www.instagram.com/api/v1/users/web_profile_info/?username={urllib.parse.quote(username)}", headers=headers, timeout=15)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            user = (r.json().get("data") or {}).get("user") or {}
            edges = (
                ((user.get("edge_felix_video_timeline") or {}).get("edges") or [])
                + ((user.get("edge_owner_to_timeline_media") or {}).get("edges") or [])
            )
            for edge in edges:
                node = edge.get("node") or {}
                if not node.get("is_video"):
                    continue
                code = str(node.get("shortcode") or node.get("id") or "")
                if not code or any(v["id"] == code for v in videos):
                    continue
                cap_edges = ((node.get("edge_media_to_caption") or {}).get("edges")) or []
                cap = ((cap_edges[0].get("node") or {}).get("text") if cap_edges else "") or f"ig_{code}"
                videos.append({
                    "id": code,
                    "title": str(cap)[:90].strip(),
                    "url": f"https://www.instagram.com/reel/{code}/",
                    "direct_mp4": str(node.get("video_url") or ""),
                    "duration": int(node.get("video_duration") or 0),
                })
                if len(videos) >= limit:
                    break
    except Exception:
        pass
    finally:
        sess.close()
    return videos


def fetch_x_channel_videos(url: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Quét danh sách video X/Twitter qua GraphQL UserByScreenName & UserMedia (src\\social\\x.rs parity)."""
    m_u = re.search(r"(?:x|twitter)\.com/([A-Za-z0-9_]+)", (url or "").strip())
    screen_name = m_u.group(1) if m_u else (url or "").strip().lstrip("@")
    if not screen_name:
        return []
    ck_map = _read_netscape_cookie_header("twitter") or _read_netscape_cookie_header("x")
    if not ck_map.get("ct0") or not ck_map.get("auth_token"):
        return []
    sess = cffi_requests.Session(impersonate="chrome120")
    videos: List[Dict[str, Any]] = []
    try:
        headers = {
            "Authorization": "Bearer AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA",
            "x-csrf-token": ck_map["ct0"],
            "x-twitter-auth-type": "OAuth2Session",
            "x-twitter-active-user": "yes",
            "x-twitter-client-language": "en",
            "Cookie": "; ".join(f"{k}={v}" for k, v in ck_map.items()),
            "Referer": f"https://x.com/{screen_name}/media",
        }
        vars_u = json.dumps({"screen_name": screen_name, "withSafetyModeUserFields": True})
        feats_u = json.dumps({
            "hidden_profile_subscriptions_enabled": True,
            "rweb_tipjar_consumption_enabled": True,
            "responsive_web_graphql_exclude_directive_enabled": True,
            "verified_phone_label_enabled": False,
            "subscriptions_verification_info_is_identity_verified_enabled": True,
            "highlights_tweets_tab_ui_enabled": True,
            "responsive_web_twitter_article_notes_tab_enabled": True,
            "Value": True,
        })
        ru = sess.get(
            "https://x.com/i/api/graphql/IGgvgiOx4QZndDHuD3x9TQ/UserByScreenName",
            params={"variables": vars_u, "features": feats_u},
            headers=headers,
            timeout=15,
        )
        rest_id = str((((ru.json().get("data") or {}).get("user") or {}).get("result") or {}).get("rest_id") or "")
        if not rest_id:
            return []
        vars_m = json.dumps({
            "userId": rest_id,
            "count": max(10, limit * 2),
            "includePromotedContent": False,
            "withClientEventToken": False,
            "withBirdwatchNotes": False,
            "withVoice": True,
            "withV2Timeline": True,
        })
        rm = sess.get(
            "https://x.com/i/api/graphql/y4E0HTZKPhAOXewRMqMqgw/UserMedia",
            params={"variables": vars_m, "features": feats_u},
            headers=headers,
            timeout=15,
        )
        raw_txt = rm.text or ""
        for m_vid in re.finditer(r'"id_str"\s*:\s*"(\d{15,22})"[^{}]{0,2500}?"video_info"\s*:\s*\{[^{}]*?"duration_millis"\s*:\s*(\d+)[^{}]*?"variants"\s*:\s*(\[[^\]]+\])', raw_txt):
            tid = m_vid.group(1)
            dur_s = int(m_vid.group(2) or 0) // 1000
            try:
                variants = json.loads(m_vid.group(3))
                mp4s = [v for v in variants if "mp4" in str(v.get("content_type") or "") and v.get("url")]
                mp4s.sort(key=lambda x: int(x.get("bitrate") or 0), reverse=True)
                if mp4s and not any(v["id"] == tid for v in videos):
                    videos.append({
                        "id": tid,
                        "title": f"x_{screen_name}_{tid}",
                        "url": f"https://x.com/{screen_name}/status/{tid}",
                        "direct_mp4": str(mp4s[0]["url"]),
                        "duration": dur_s,
                    })
                    if len(videos) >= limit:
                        break
            except Exception:
                continue
    except Exception:
        pass
    finally:
        sess.close()
    return videos


def export_channel_netscape_cookie_file(channel_id: int) -> Optional[Path]:
    """Xuất cookie của 1 hồ sơ sang chuẩn Netscape cookies.txt để truyền vào yt-dlp (chống YouTube chặn bot)."""
    ck_res = _load_channel_cookie_header(channel_id)
    if not ck_res.get("ok"):
        return None
    ck_map = ck_res["channel"].get("cookie_map") or {}
    if not ck_map:
        return None
    out_p = paths.STORAGE_DIR / f"ytdlp_profile_{int(channel_id)}_cookies.txt"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    exp = int(time.time()) + 86400 * 180
    lines = ["# Netscape HTTP Cookie File"]
    for k, v in ck_map.items():
        for dom in (".youtube.com", ".tiktok.com", ".google.com"):
            lines.append(f"{dom}\tTRUE\t/\tTRUE\t{exp}\t{k}\t{v}")
    out_p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_p


def ensure_deno_runtime() -> Dict[str, Any]:
    """Kiểm tra Deno JS runtime cho yt-dlp (src\\telegram.rs getvideo_deno_info parity)."""
    import shutil
    deno_bin = shutil.which("deno")
    if not deno_bin:
        for cand in (
            Path.home() / ".deno" / "bin" / "deno",
            paths.BASE_DIR / "vendor" / "deno",
            paths.BASE_DIR / "vendor" / "deno.exe",
        ):
            if cand.is_file():
                deno_bin = str(cand)
                break
    if deno_bin:
        try:
            proc = subprocess.run([deno_bin, "--version"], capture_output=True, text=True, timeout=5)
            ver = (proc.stdout or "").splitlines()[0].strip() if proc.stdout else "installed"
            return {"ok": True, "installed": True, "path": deno_bin, "version": ver}
        except Exception:
            pass
    return {"ok": False, "installed": False, "path": "", "version": ""}


def gv_add_channel(
    url: str,
    name: str = "",
    target_channel_id: int = 0,
    pending_dir: str = "",
    backfill_mode: str = "count",
    backfill_count: int = 5,
    backfill_hours: int = 48,
    max_duration: int = 180,
) -> Dict[str, Any]:
    ensure_ninesnier_parity_schema()
    clean_url = (url or "").strip()
    if not clean_url:
        return {"ok": False, "error": "Link kênh nguồn không được để trống"}
    if clean_url.startswith("@"):
        clean_url = f"https://www.tiktok.com/{clean_url}"
    source = multi_downloader.detect_platform(clean_url) or "tiktok"
    cid = f"gv_{hashlib.md5(clean_url.encode()).hexdigest()[:12]}"
    if not name:
        name = clean_url.rstrip("/").split("/")[-1] or cid
    if not pending_dir:
        pending_dir = str(paths.DOWNLOADS_DIR / f"gv_{source}")
    else:
        safe_pending = _confine_path(pending_dir)
        if safe_pending is None:
            return {"ok": False, "error": "pending_dir nằm ngoài thư mục tải về cho phép"}
        pending_dir = str(safe_pending)
    now_ts = int(time.time())
    conn = _connect_db()
    try:
        conn.execute(
            """
            INSERT INTO gv_channels (
                id, source, url, name, target_channel_id, pending_dir,
                backfill_mode, backfill_count, backfill_hours, max_duration, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                url = excluded.url,
                name = excluded.name,
                target_channel_id = excluded.target_channel_id,
                pending_dir = excluded.pending_dir,
                backfill_mode = excluded.backfill_mode,
                backfill_count = excluded.backfill_count,
                backfill_hours = excluded.backfill_hours,
                max_duration = excluded.max_duration
            """,
            (
                cid, source, clean_url, name, int(target_channel_id or 0),
                pending_dir, backfill_mode, int(backfill_count), int(backfill_hours),
                int(max_duration), now_ts,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "id": cid, "source": source, "url": clean_url, "name": name, "pending_dir": pending_dir}


def gv_list_channels() -> List[Dict[str, Any]]:
    ensure_ninesnier_parity_schema()
    conn = _connect_db()
    try:
        rows = conn.execute("SELECT * FROM gv_channels ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def gv_remove_channel(gv_id: str) -> bool:
    ensure_ninesnier_parity_schema()
    conn = _connect_db()
    try:
        cur = conn.execute("DELETE FROM gv_channels WHERE id = ?", (str(gv_id),))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def gv_update_target_channel(gv_id: str, target_channel_id: int) -> bool:
    ensure_ninesnier_parity_schema()
    conn = _connect_db()
    try:
        cur = conn.execute(
            "UPDATE gv_channels SET target_channel_id = ? WHERE id = ?",
            (int(target_channel_id or 0), str(gv_id)),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def _channel_country(channel_id: int, db_path: Optional[Path] = None) -> str:
    if not channel_id or int(channel_id) <= 0:
        return ""
    conn = _connect_db(db_path)
    try:
        row = conn.execute("SELECT COALESCE(country, '') FROM channels WHERE id = ?", (int(channel_id),)).fetchone()
        return str(row[0] or "").strip().upper() if row else ""
    except Exception:
        return ""
    finally:
        conn.close()


def gv_refresh_channel_backfill(gv_id: str) -> Dict[str, Any]:
    """Quét kênh nguồn (9 nền tảng + Weibo), lọc trùng qua gv_downloaded và tải bài mới về pending_dir."""
    ensure_ninesnier_parity_schema()
    conn = _connect_db()
    try:
        ch = conn.execute("SELECT * FROM gv_channels WHERE id = ?", (str(gv_id),)).fetchone()
        if not ch:
            return {"ok": False, "error": f"Không tìm thấy kênh nguồn {gv_id}"}
        ch_dict = dict(ch)
        already = {r[0] for r in conn.execute("SELECT video_id FROM gv_downloaded").fetchall()}
    finally:
        conn.close()

    url = ch_dict["url"]
    source = ch_dict["source"]
    limit = max(1, min(30, int(ch_dict.get("backfill_count") or 5)))
    max_dur = int(ch_dict.get("max_duration") or 180)
    out_dir = Path(ch_dict.get("pending_dir") or (paths.DOWNLOADS_DIR / f"gv_{source}"))
    out_dir.mkdir(parents=True, exist_ok=True)

    discovered: List[Dict[str, Any]] = []
    if source == "weibo":
        discovered = fetch_weibo_channel_videos(url, limit=limit * 2)
    elif source == "bilibili":
        discovered = fetch_bilibili_channel_videos(url, limit=limit * 2)
    elif source == "douyin":
        discovered = fetch_douyin_channel_videos(url, limit=limit * 2)
    elif source == "threads":
        discovered = fetch_threads_channel_videos(url, limit=limit * 2)
    elif source == "instagram":
        discovered = fetch_instagram_channel_videos(url, limit=limit * 2)
    elif source in ("twitter", "x"):
        discovered = fetch_x_channel_videos(url, limit=limit * 2)

    if not discovered:
        try:
            ytdlp = multi_downloader._ytdlp_bin()
            cmd = [
                ytdlp,
                "--flat-playlist",
                "--dump-json",
                "--no-warnings",
                "--playlist-end",
                str(limit * 2),
            ]
            deno_info = ensure_deno_runtime()
            if deno_info.get("installed"):
                cmd += ["--js-runtimes", f"deno:{deno_info['path']}"]
            ck = multi_downloader.cookie_file(source)
            if not ck and source == "youtube":
                try:
                    cs_cfg = get_cs_settings()
                    prof_cid = str(cs_cfg.get("check_profile_id") or "").strip()
                    if prof_cid.isdecimal() and int(prof_cid) > 0:
                        ck = export_channel_netscape_cookie_file(int(prof_cid))
                except Exception:
                    pass
            if ck:
                cmd += ["--cookies", str(ck)]
            cmd += ["--", url]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            for line in (proc.stdout or "").splitlines():
                if not line.strip().startswith("{"):
                    continue
                try:
                    obj = json.loads(line)
                    vid_id = str(obj.get("id") or "")
                    v_url = obj.get("url") or obj.get("webpage_url") or ""
                    if vid_id and not v_url.startswith("http"):
                        if source == "youtube":
                            v_url = f"https://www.youtube.com/shorts/{vid_id}"
                        elif source == "tiktok":
                            v_url = f"{url.rstrip('/')}/video/{vid_id}"
                    if vid_id and v_url:
                        discovered.append({
                            "id": vid_id,
                            "title": obj.get("title") or vid_id,
                            "url": v_url,
                            "duration": int(obj.get("duration") or 0),
                        })
                except Exception:
                    continue
        except Exception as e:
            return {"ok": False, "error": f"Lỗi quét danh sách bài kênh {url}: {e}"}

    downloaded_files: List[str] = []
    skipped_dup = 0
    skipped_dur = 0
    errors: List[str] = []

    for item in discovered:
        if len(downloaded_files) >= limit:
            break
        vid_id = f"{source}_{item['id']}"
        if vid_id in already or item["id"] in already:
            skipped_dup += 1
            continue
        dur = int(item.get("duration") or 0)
        if max_dur > 0 and dur > max_dur:
            skipped_dur += 1
            continue
        try:
            if item.get("direct_mp4"):
                dest = out_dir / f"{vid_id}.mp4"
                sess = cffi_requests.Session(impersonate="chrome120")
                try:
                    r = sess.get(item["direct_mp4"], headers={"Referer": "https://m.weibo.cn/"}, timeout=60)
                    if r.status_code == 200 and len(r.content) > 10000:
                        dest.write_bytes(r.content)
                        local_path = str(dest)
                    else:
                        raise RuntimeError(f"HTTP {r.status_code}")
                finally:
                    sess.close()
            else:
                target_cc = _channel_country(int(ch_dict.get("target_channel_id") or 0))
                info = multi_downloader.download_ytdlp(item["url"], source, out_dir, country=target_cc)
                local_path = str(info.get("file_path") or info.get("path") or "")
            if local_path:
                target_cid = int(ch_dict.get("target_channel_id") or 0)
                try:
                    import ssmatool_win_features as _wf_gv
                    local_path = _wf_gv.ensure_video_antidup_v2(local_path, channel_id=target_cid) or local_path
                except Exception:
                    pass
                # Không bao giờ chấp nhận video thô chưa qua chuyển hoá nếu đã gán kênh đích
                if target_cid > 0 and not (Path(f"{local_path}.antidup_v2").is_file() or Path(f"{local_path}.movie1x1").is_file()):
                    errors.append(f"{vid_id}: bỏ qua vì chưa qua render chống trùng (.antidup_v2)")
                    continue
                downloaded_files.append(local_path)
                now_ts = int(time.time())
                fsize = Path(local_path).stat().st_size if Path(local_path).is_file() else 0
                conn = _connect_db()
                try:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO gv_downloaded (video_id, channel_id, source, title, url, local_path, downloaded_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (vid_id, str(gv_id), source, item.get("title") or "", item["url"], local_path, now_ts),
                    )
                    conn.execute(
                        "UPDATE gv_channels SET fetched = fetched + 1, last_crawl = ? WHERE id = ?",
                        (now_ts, str(gv_id)),
                    )
                    # Đồng bộ sang bảng downloaded_videos (Tab 5: Tải Video)
                    try:
                        conn.execute(
                            """
                            INSERT INTO downloaded_videos (original_url, platform, title, author, duration, file_size, local_path, status, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, 'COMPLETED', ?)
                            ON CONFLICT(original_url) DO UPDATE SET
                                local_path=excluded.local_path,
                                file_size=excluded.file_size,
                                status='COMPLETED',
                                created_at=excluded.created_at
                            """,
                            (
                                item["url"],
                                source.upper(),
                                item.get("title") or vid_id,
                                ch_dict.get("name") or source,
                                dur,
                                fsize,
                                local_path,
                                now_ts,
                            ),
                        )
                    except Exception:
                        pass
                    # Nếu có gắn Kênh Đích -> tự động lên lịch vào upload_tasks (Tab 7: Đăng Video)
                    if target_cid > 0:
                        try:
                            sched_ts = now_ts + (len(downloaded_files) - 1) * 1800
                            conn.execute(
                                """
                                INSERT INTO upload_tasks (channel_id, video_path, caption, hashtags, schedule_time, status, created_at)
                                VALUES (?, ?, ?, '#fyp #viral', ?, 'QUEUED', ?)
                                """,
                                (target_cid, local_path, item.get("title") or Path(local_path).stem, sched_ts, now_ts),
                            )
                        except Exception:
                            pass
                    conn.commit()
                finally:
                    conn.close()
        except Exception as e:
            errors.append(f"{item['id']}: {e}")

    return {
        "ok": True,
        "channel_id": gv_id,
        "source": source,
        "discovered": len(discovered),
        "downloaded_count": len(downloaded_files),
        "downloaded_files": downloaded_files,
        "skipped_duplicate": skipped_dup,
        "skipped_duration": skipped_dur,
        "pending_dir": str(out_dir),
        "errors": errors[:5],
    }


# ==============================================================================
# 3. DEEP PROXY / VPN HEALTH CHECK (DNSBL SPAMHAUS/DRONEBL + STUN UDP + SURFSHARK)
# ==============================================================================
DNSBL_ZONES = [
    ("zen.spamhaus.org", "Spamhaus ZEN"),
    ("dnsbl.dronebl.org", "DroneBL"),
    ("b.barracudacentral.org", "Barracuda"),
]


def check_ip_dnsbl_blacklists(ip_addr: str) -> Dict[str, Any]:
    """Kiểm tra IPv4 có nằm trong các danh sách đen chống spam DNSBL (zen.spamhaus.org, dnsbl.dronebl.org) không."""
    ip_clean = (ip_addr or "").strip()
    parts = ip_clean.split(".")
    if len(parts) != 4 or not all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
        return {"clean": True, "listed_in": [], "checked_zones": 0, "note": "IPv6 hoặc IP không chuẩn IPv4"}
    rev_ip = ".".join(reversed(parts))
    listed: List[str] = []
    for zone, label in DNSBL_ZONES:
        qname = f"{rev_ip}.{zone}"
        try:
            res = socket.gethostbyname(qname)
            # Spamhaus returns 127.255.255.252/254/255 when querying via public DNS resolver (not a listing)
            if res.startswith("127.0.") and not res.startswith("127.255."):
                listed.append(f"{label} ({res})")
        except socket.gaierror:
            pass
        except Exception:
            pass
    return {
        "clean": len(listed) == 0,
        "listed_in": listed,
        "checked_zones": len(DNSBL_ZONES),
    }


def check_stun_udp_binding(stun_host: str = "stun.l.google.com", stun_port: int = 19302, timeout: float = 3.0) -> Dict[str, Any]:
    """Gửi gói tin STUN Binding Request (RFC 5389) qua UDP tới stun.l.google.com:19302 để lấy Public UDP IP."""
    tx_id = os.urandom(12)
    magic_cookie = 0x2112A442
    pkt = struct.pack("!HHI", 0x0001, 0, magic_cookie) + tx_id
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    t0 = time.time()
    try:
        sock.sendto(pkt, (stun_host, stun_port))
        data, _ = sock.recvfrom(1024)
        rtt_ms = int((time.time() - t0) * 1000)
        if len(data) < 20:
            return {"ok": False, "error": "Phản hồi STUN quá ngắn"}
        msg_type, msg_len, cookie = struct.unpack("!HHI", data[:8])
        if msg_type != 0x0101:
            return {"ok": False, "error": f"STUN message type 0x{msg_type:04x}"}
        pos = 20
        mapped_ip = ""
        mapped_port = 0
        while pos + 4 <= min(len(data), 20 + msg_len):
            attr_type, attr_len = struct.unpack("!HH", data[pos:pos + 4])
            val = data[pos + 4:pos + 4 + attr_len]
            if attr_type == 0x0020 and len(val) >= 8:  # XOR-MAPPED-ADDRESS
                family = val[1]
                if family == 0x01:
                    xport = struct.unpack("!H", val[2:4])[0] ^ (magic_cookie >> 16)
                    xip = struct.unpack("!I", val[4:8])[0] ^ magic_cookie
                    mapped_ip = socket.inet_ntoa(struct.pack("!I", xip))
                    mapped_port = xport
                    break
            elif attr_type == 0x0001 and len(val) >= 8 and not mapped_ip:  # MAPPED-ADDRESS
                family = val[1]
                if family == 0x01:
                    mapped_port = struct.unpack("!H", val[2:4])[0]
                    mapped_ip = socket.inet_ntoa(val[4:8])
            pos += 4 + ((attr_len + 3) & ~3)
        return {
            "ok": bool(mapped_ip),
            "udp_public_ip": mapped_ip,
            "udp_public_port": mapped_port,
            "rtt_ms": rtt_ms,
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}
    finally:
        sock.close()


def check_proxy_deep_health(proxy_url: str) -> Dict[str, Any]:
    """Khám sâu Proxy/VPN chuẩn Ninesnier (Exit IP + Geo + DNSBL Spamhaus/DroneBL + STUN UDP + WebRTC policy)."""
    px = (proxy_url or "").strip()
    if px and "://" not in px:
        parts = px.split(":")
        if len(parts) == 4:
            px = f"http://{parts[2]}:{parts[3]}@{parts[0]}:{parts[1]}"
        else:
            px = f"socks5h://{px}"

    sess = cffi_requests.Session(impersonate="chrome120")
    if px:
        sess.proxies = {"http": px, "https": px}
    t0 = time.time()
    try:
        r = sess.get("http://ip-api.com/json/?fields=status,message,country,countryCode,regionName,city,isp,org,as,query,hosting,proxy", timeout=12)
        ping_ms = int((time.time() - t0) * 1000)
        info = r.json() if r.status_code == 200 else {}
        exit_ip = str(info.get("query") or "")
        if not exit_ip:
            r2 = sess.get("https://ipwho.is/", timeout=12)
            info2 = r2.json() if r2.status_code == 200 else {}
            exit_ip = str(info2.get("ip") or "")
            info = {
                "country": info2.get("country"),
                "countryCode": info2.get("country_code"),
                "city": info2.get("city"),
                "isp": (info2.get("connection") or {}).get("isp"),
            }
        if not exit_ip:
            return {"ok": False, "error": "Không lấy được IP đầu ra qua Proxy"}

        dnsbl = check_ip_dnsbl_blacklists(exit_ip)
        stun = check_stun_udp_binding()
        webrtc_leak_risk = bool(stun.get("ok") and stun.get("udp_public_ip") and stun.get("udp_public_ip") != exit_ip)

        return {
            "ok": True,
            "proxy": px or "DIRECT",
            "exit_ip": exit_ip,
            "country": info.get("country") or "",
            "country_code": info.get("countryCode") or "",
            "city": info.get("city") or "",
            "isp": info.get("isp") or "",
            "is_hosting_or_datacenter": bool(info.get("hosting")),
            "ping_ms": ping_ms,
            "dnsbl": dnsbl,
            "stun_udp": stun,
            "webrtc_leak_risk": webrtc_leak_risk,
            "recommended_chrome_flag": "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}
    finally:
        sess.close()


def fetch_surfshark_wireguard_configs(
    private_key: str,
    country_code: str = "",
    max_configs: int = 30,
    address_cidr: str = "10.14.0.2/16",
) -> Dict[str, Any]:
    """Tải danh sách cụm máy chủ WireGuard từ Surfshark API (api.surfshark.com) và tạo file .conf cho wireproxy."""
    priv = (private_key or "").strip()
    if not priv:
        return {"ok": False, "error": "Vui lòng nhập WireGuard Private Key của tài khoản Surfshark"}

    sess = cffi_requests.Session(impersonate="chrome120")
    try:
        r = sess.get("https://api.surfshark.com/v4/server/clusters/generic", timeout=20)
        if r.status_code != 200:
            return {"ok": False, "error": f"Surfshark API trả về HTTP {r.status_code}"}
        clusters = r.json() or []
    except Exception as e:
        return {"ok": False, "error": f"Lỗi kết nối api.surfshark.com: {e}"}
    finally:
        sess.close()

    want_cc = (country_code or "").strip().upper()
    filtered = [
        c for c in clusters
        if isinstance(c, dict)
        and c.get("pubKey")
        and c.get("connectionName")
        and (not want_cc or str(c.get("countryCode") or "").upper() == want_cc)
    ]
    filtered.sort(key=lambda x: int(x.get("load") or 50))
    selected = filtered[:max(1, min(200, int(max_configs)))]
    if not selected:
        return {"ok": False, "error": f"Không tìm thấy server Surfshark WireGuard nào cho mã quốc gia '{want_cc or 'ALL'}'"}

    out_dir = REPO_ROOT / "bkt_web" / "vpn_configs" / "SurfsharkLive"
    out_dir.mkdir(parents=True, exist_ok=True)
    written: List[str] = []

    for srv in selected:
        conn_name = str(srv["connectionName"]).strip()
        pub_key = str(srv["pubKey"]).strip()
        cc = str(srv.get("countryCode") or "XX").upper()
        loc = str(srv.get("location") or "")
        safe_stem = re.sub(r"[^a-zA-Z0-9._-]", "_", conn_name)
        conf_path = out_dir / f"{safe_stem}.conf"
        conf_body = (
            f"# Surfshark WireGuard ({cc} - {loc}) load={srv.get('load')}%\n"
            "[Interface]\n"
            f"PrivateKey = {priv}\n"
            f"Address = {address_cidr}\n"
            "DNS = 162.252.172.57, 149.154.159.92\n\n"
            "[Peer]\n"
            f"PublicKey = {pub_key}\n"
            "AllowedIPs = 0.0.0.0/0\n"
            f"Endpoint = {conn_name}:51820\n"
            "PersistentKeepalive = 25\n"
        )
        conf_path.write_text(conf_body, encoding="utf-8")
        written.append(f"SurfsharkLive/{conf_path.name}")

    return {
        "ok": True,
        "count": len(written),
        "country_code": want_cc or "ALL",
        "configs": written,
        "folder": str(out_dir),
    }


# ==============================================================================
# 4. 1-CLICK TIKTOK VIDEO PENALTY APPEAL & BATCH VIDEO PRIVACY
# ==============================================================================
def _ensure_channel_vpn(channel_id: int) -> Dict[str, Any]:
    """Mở tunnel WireGuard đã kiểm tra thông TikTok cho kênh; {"ok": False} nếu thất bại."""
    conn = _connect_db()
    try:
        row = conn.execute("SELECT vpn_config, country FROM channels WHERE id = ?", (int(channel_id),)).fetchone()
    finally:
        conn.close()
    if not row:
        return {"ok": False, "error": f"Không tìm thấy kênh #{channel_id}"}
    conf = row[0] or (vpn_manager.pick_random_vpn((row[1] or "DE").upper()) or {}).get("rel_path")
    if not conf:
        return {"ok": False, "error": f"Kênh #{channel_id} chưa có cấu hình VPN"}
    try:
        tunnel = vpn_manager.start_verified_wireguard_proxy(int(channel_id), conf)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    port = int(tunnel.get("socks_port") or 0)
    _get_ip = getattr(vpn_manager, "get_tunnel_exit_ip", None)
    exit_ip = str(tunnel.get("exit_ip") or (_get_ip(port) if (port and callable(_get_ip)) else "") or "")
    return {
        "ok": bool(port),
        "socks_port": port,
        "exit_ip": exit_ip,
        "error": "" if port else "Không mở được SOCKS5 tunnel",
    }


def _load_channel_cookie_header(channel_id: int) -> Dict[str, Any]:
    conn = _connect_db()
    try:
        row = conn.execute(
            "SELECT id, username, country, cookie, vpn_config, vpn_location FROM channels WHERE id = ?",
            (int(channel_id),),
        ).fetchone()
        if not row:
            return {"ok": False, "error": f"Không tìm thấy kênh #{channel_id}"}
        ch = dict(row)
    finally:
        conn.close()

    # Cột thật là `cookie` (mã hoá); cột `cookies` không tồn tại
    try:
        raw_ck = (vpn_manager.SECRET_STORE.decrypt(ch.pop("cookie", "") or "") or "").strip()
    except Exception:
        raw_ck = ""
    cookie_pairs: List[str] = []
    cookie_map: Dict[str, str] = {}
    cookie_list: List[Dict[str, str]] = []
    if raw_ck.startswith("[") or raw_ck.startswith("{"):
        try:
            parsed = json.loads(raw_ck)
            items = parsed if isinstance(parsed, list) else (parsed.get("cookies") or [])
            for c in items:
                if isinstance(c, dict) and c.get("name") and c.get("value") is not None:
                    k, v = str(c["name"]), str(c["value"])
                    cookie_pairs.append(f"{k}={v}")
                    cookie_map[k] = v
                    cookie_list.append({"name": k, "value": v})
        except Exception:
            pass
    elif raw_ck:
        cookie_pairs.append(raw_ck)
        for kv in raw_ck.split(";"):
            if "=" in kv:
                k, v = kv.split("=", 1)
                cookie_map[k.strip()] = v.strip()
                cookie_list.append({"name": k.strip(), "value": v.strip()})

    if not cookie_pairs:
        p_cookie_file = REPO_ROOT / "bkt_web" / "storage" / "cookies" / f"channel_{channel_id}.json"
        if p_cookie_file.is_file():
            try:
                items = json.loads(p_cookie_file.read_text(encoding="utf-8"))
                for c in (items if isinstance(items, list) else []):
                    if isinstance(c, dict) and c.get("name") and c.get("value") is not None:
                        k, v = str(c["name"]), str(c["value"])
                        cookie_pairs.append(f"{k}={v}")
                        cookie_map[k] = v
                        cookie_list.append({"name": k, "value": v})
            except Exception:
                pass

    cookie_header = "; ".join(cookie_pairs)
    if not cookie_header:
        return {"ok": False, "error": f"Kênh #{channel_id} chưa có phiên Cookie hợp lệ"}
    ch["cookie_header"] = cookie_header
    ch["cookie_map"] = cookie_map
    ch["cookie_list"] = cookie_list
    return {"ok": True, "channel": ch}


def submit_tiktok_video_appeal(
    channel_id: int,
    video_id: str,
    appeal_reason: str = "This video is my 100% original creation edited with custom commentary and visual transformation.",
) -> Dict[str, Any]:
    """Gửi kháng nghị vi phạm video trực tiếp lên /mod/v1/submitAppeals qua VPN cố định của kênh."""
    ensure_ninesnier_parity_schema()
    vid = str(video_id or "").strip()
    if not vid.isdecimal():
        return {"ok": False, "error": f"Video ID không hợp lệ: {vid}"}

    ck_res = _load_channel_cookie_header(channel_id)
    if not ck_res.get("ok"):
        return ck_res
    ch = ck_res["channel"]
    csrf_token = next((c["value"] for c in (ch.get("cookie_list") or []) if c.get("name") == "tt_csrf_token"), "")

    vpn_info = _ensure_channel_vpn(int(channel_id))
    if not vpn_info.get("ok") or not int(vpn_info.get("socks_port") or 0):
        return {"ok": False, "error": vpn_info.get("error") or "Không mở được VPN của kênh — huỷ chạy kịch bản để tránh lộ IP VPS"}
    socks_port = int(vpn_info.get("socks_port") or 0)
    if not socks_port:
        return {"ok": False, "error": f"Không mở được VPN cố định cho kênh #{channel_id}: {vpn_info.get('error')}"}

    sess = cffi_requests.Session(impersonate="chrome120")
    proxy_url = f"socks5h://127.0.0.1:{socks_port}"
    sess.proxies = {"http": proxy_url, "https": proxy_url}
    sess.headers.update({
        "Cookie": ch["cookie_header"],
        "Referer": "https://www.tiktok.com/tiktokstudio/content",
        "Origin": "https://www.tiktok.com",
        "Content-Type": "application/json",
        "tt-csrf-token": csrf_token,
    })

    try:
        # 1. Lấy thông tin penalty hiện tại từ getPenaltyDetails
        pen_r = sess.get(
            "https://www.tiktok.com/mod/v1/getPenaltyDetails/",
            params={
                "aid": "1988",
                "app_name": "tiktok_creator_center",
                "device_platform": "web_pc",
                "locale": "en",
                "vid": vid,
            },
            timeout=20,
        )
        pen_data = pen_r.json() if pen_r.status_code == 200 and "json" in (pen_r.headers.get("content-type") or "") else {}
        penalties = pen_data.get("penalties") or []
        top_pen = pen_data.get("top_penalty_details") or {}
        penalty_id = str(top_pen.get("penalty_id") or "")
        penalty_type = int(top_pen.get("penalty_type") or 1)
        if penalties and isinstance(penalties[0], dict):
            penalty_id = str(penalties[0].get("penalty_id") or penalties[0].get("id") or penalty_id)
            penalty_type = int(penalties[0].get("penalty_type") or penalty_type or 1)

        # 2. Gửi kháng nghị tới /mod/v1/submitAppeals (fallback /api/moderation/penalties/submitappeal)
        payload = {
            "vid": vid,
            "item_id": vid,
            "penalty_id": penalty_id,
            "penalty_type": penalty_type,
            "appeal_reason": appeal_reason,
            "reasons": [appeal_reason],
        }
        params = {
            "aid": "1988",
            "app_name": "tiktok_creator_center",
            "device_platform": "web_pc",
            "locale": "en",
        }
        submit_r = sess.post(
            "https://www.tiktok.com/mod/v1/submitAppeals",
            params=params,
            json=payload,
            timeout=20,
        )
        resp_json: Dict[str, Any] = {}
        if "json" in (submit_r.headers.get("content-type") or "").lower():
            try:
                resp_json = submit_r.json() or {}
            except Exception:
                resp_json = {}

        status_msg = str(resp_json.get("status_msg") or "")
        if submit_r.status_code != 200 or not resp_json or "url doesn't match" in status_msg.lower():
            submit_r = sess.post(
                "https://www.tiktok.com/api/moderation/penalties/submitappeal",
                params=params,
                json=payload,
                timeout=20,
            )
            if "json" in (submit_r.headers.get("content-type") or "").lower():
                try:
                    resp_json = submit_r.json() or {}
                except Exception:
                    resp_json = {}
            status_msg = str(resp_json.get("status_msg") or "")

        base_resp = resp_json.get("BaseResp") if isinstance(resp_json.get("BaseResp"), dict) else {}
        status_code = resp_json.get("status_code", base_resp.get("StatusCode", -1))
        ok = (
            submit_r.status_code == 200
            and bool(resp_json)
            and "url doesn't match" not in status_msg.lower()
            and status_code in (0, "0")
        )
        appeal_st = "APPEAL_SUBMITTED" if ok else f"HTTP_{submit_r.status_code}_CODE_{status_code}"

        now_ts = int(time.time())
        conn = _connect_db()
        try:
            conn.execute(
                """
                INSERT INTO manager_penalty (profile_id, item_id, penalty, appeal_status, appeal_reason, scanned_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(profile_id, item_id) DO UPDATE SET
                    appeal_status = excluded.appeal_status,
                    appeal_reason = excluded.appeal_reason,
                    scanned_at = excluded.scanned_at
                """,
                (str(channel_id), vid, json.dumps(penalties, ensure_ascii=False), appeal_st, appeal_reason, now_ts),
            )
            conn.commit()
        finally:
            conn.close()

        return {
            "ok": ok,
            "channel_id": channel_id,
            "video_id": vid,
            "appeal_status": appeal_st,
            "response": resp_json,
            "exit_ip": vpn_info.get("exit_ip"),
        }
    except Exception as e:
        return {"ok": False, "channel_id": channel_id, "video_id": vid, "error": str(e)}
    finally:
        sess.close()


def batch_update_tiktok_video_privacy(
    channel_id: int,
    video_ids: List[str],
    privacy_mode: str = "public",
) -> Dict[str, Any]:
    """Đổi quyền riêng tư hàng loạt (public / friends / private) cho danh sách video của kênh qua /tiktok/post/edit/v1/."""
    ensure_ninesnier_parity_schema()
    ck_res = _load_channel_cookie_header(channel_id)
    if not ck_res.get("ok"):
        return ck_res
    ch = ck_res["channel"]
    csrf_token = next((c["value"] for c in (ch.get("cookie_list") or []) if c.get("name") == "tt_csrf_token"), "")

    vpn_info = _ensure_channel_vpn(int(channel_id))
    if not vpn_info.get("ok") or not int(vpn_info.get("socks_port") or 0):
        return {"ok": False, "error": vpn_info.get("error") or "Không mở được VPN của kênh — huỷ chạy kịch bản để tránh lộ IP VPS"}
    socks_port = int(vpn_info.get("socks_port") or 0)
    if not socks_port:
        return {"ok": False, "error": f"Không mở được VPN cho kênh #{channel_id}"}

    vis_map = {"public": 0, "everyone": 0, "0": 0, "friends": 2, "2": 2, "private": 1, "only_me": 1, "1": 1}
    vis_code = vis_map.get((privacy_mode or "public").strip().lower(), 0)

    sess = cffi_requests.Session(impersonate="chrome120")
    proxy_url = f"socks5h://127.0.0.1:{socks_port}"
    sess.proxies = {"http": proxy_url, "https": proxy_url}
    sess.headers.update({
        "Cookie": ch["cookie_header"],
        "Referer": "https://www.tiktok.com/tiktokstudio/content",
        "Origin": "https://www.tiktok.com",
        "Content-Type": "application/json",
        "tt-csrf-token": csrf_token,
        "x-secsdk-csrf-token": "000100000001",
    })

    updated: List[str] = []
    failed: List[str] = []
    edit_params = {
        "aid": "1988",
        "app_name": "tiktok_creator_center",
        "device_platform": "web_pc",
        "channel": "tiktok_web",
    }
    try:
        for vid in video_ids:
            v_clean = str(vid).strip()
            if not v_clean.isdecimal():
                continue
            try:
                r = sess.post(
                    "https://www.tiktok.com/tiktok/post/edit/v1/",
                    params=edit_params,
                    json={"aweme_id": v_clean, "scene": 1, "visibility": {"visibility": vis_code}},
                    timeout=15,
                )
                rj = r.json() if r.status_code == 200 and "json" in (r.headers.get("content-type") or "").lower() else {}
                biz_res = (rj.get("edit_result") or {}).get("edit_biz_result") or []
                biz_ok = any(isinstance(b, dict) and b.get("status_code") == 0 for b in biz_res)
                if r.status_code == 200 and rj.get("status_code") == 0 and biz_ok:
                    updated.append(v_clean)
                else:
                    failed.append(f"{v_clean}(HTTP {r.status_code} code={rj.get('status_code')})")
            except Exception as e:
                failed.append(f"{v_clean}({e})")

        now_ts = int(time.time())
        conn = _connect_db()
        try:
            conn.execute(
                """
                INSERT INTO manager_privacy (profile_id, privacy, saved_at)
                VALUES (?, ?, ?)
                ON CONFLICT(profile_id) DO UPDATE SET privacy = excluded.privacy, saved_at = excluded.saved_at
                """,
                (str(channel_id), privacy_mode, now_ts),
            )
            if updated:
                new_meta = "PRIVACY_PUBLIC" if vis_code == 0 else ("PRIVACY_FRIENDS" if vis_code == 2 else "PRIVACY_PRIVATE_HIDDEN")
                q_marks = ",".join("?" for _ in updated)
                if vis_code == 1:
                    conn.execute(
                        f"UPDATE channel_videos SET meta_action=?, is_original=1, is_prohibited=0, shadowban_status='PRIVATE_HIDDEN' WHERE channel_id=? AND video_id IN ({q_marks})",
                        (new_meta, int(channel_id), *updated),
                    )
                else:
                    conn.execute(
                        f"UPDATE channel_videos SET meta_action=?, shadowban_status='NORMAL' WHERE channel_id=? AND video_id IN ({q_marks})",
                        (new_meta, int(channel_id), *updated),
                    )
            conn.commit()
        finally:
            conn.close()

        return {
            "ok": len(updated) > 0,
            "channel_id": channel_id,
            "privacy_mode": privacy_mode,
            "updated_count": len(updated),
            "updated_ids": updated,
            "failed": failed,
        }
    finally:
        sess.close()


# ==============================================================================
# 5. PERSISTENT ANDROID MOBILE DEVICE MINTING & MOBILE API WARMUP / UPLOAD
# ==============================================================================
def mint_or_get_channel_mobile_device(
    channel_id: int,
    force_new: bool = False,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Sinh cố định hoặc lấy hồ sơ phần cứng Android (device_id, install_id, openudid, cdid) cho kênh."""
    ensure_ninesnier_parity_schema(db_path)
    conn = _connect_db(db_path)
    try:
        row = conn.execute(
            "SELECT id, username, country, mobile_device_json, catalog_device_id, openudid, cdid FROM channels WHERE id = ?",
            (int(channel_id),),
        ).fetchone()
        if not row:
            return {"ok": False, "error": f"Không tìm thấy kênh #{channel_id}"}
        if not force_new and row["mobile_device_json"]:
            try:
                dev = json.loads(row["mobile_device_json"])
                if dev.get("device_id") and dev.get("openudid"):
                    return {"ok": True, "channel_id": channel_id, "device": dev, "minted_new": False}
            except Exception:
                pass

        seed_int = int(hashlib.sha256(f"ssma_mob_{channel_id}_{time.time() if force_new else 'fixed'}".encode()).hexdigest()[:16], 16)
        rng = random.Random(seed_int)
        spec = rng.choice(ANDROID_DEVICE_CATALOG)
        device_id = str(rng.randint(7100000000000000000, 7450000000000000000))
        install_id = str(rng.randint(7100000000000000000, 7450000000000000000))
        openudid = "".join(rng.choice("0123456789abcdef") for _ in range(16))
        cdid = str(uuid.UUID(int=rng.getrandbits(128), version=4))
        country = str(row["country"] or "DE").upper()
        lang_map = {"DE": "de-DE", "KR": "ko-KR", "JP": "ja-JP", "FR": "fr-FR", "TH": "th-TH", "ID": "id-ID"}
        tz_map = {
            "DE": "Europe/Berlin",
            "KR": "Asia/Seoul",
            "JP": "Asia/Tokyo",
            "FR": "Europe/Paris",
            "TH": "Asia/Bangkok",
            "ID": "Asia/Jakarta",
            "GB": "Europe/London",
            "US": "America/New_York",
        }
        dev = {
            "catalog_device_id": spec["id"],
            "device_id": device_id,
            "install_id": install_id,
            "openudid": openudid,
            "cdid": cdid,
            "device_brand": spec["brand"],
            "device_type": spec["model"],
            "os_version": spec["os_version"],
            "os_api": spec["os_api"],
            "dpi": spec["dpi"],
            "resolution": spec["resolution"],
            "build_id": spec["build"],
            "app_name": "trill",
            "aid": "1180",
            "version_name": "36.5.4",
            "version_code": "360504",
            "region": country,
            "language": lang_map.get(country, "en-US"),
            "tz_name": tz_map.get(country, "Europe/Berlin"),
            "user_agent": (
                f"com.ss.android.ugc.trill/360504 (Linux; U; Android {spec['os_version']}; "
                f"{lang_map.get(country, 'en_US').replace('-', '_')}; {spec['model']}; "
                f"Build/{spec['build']}; Cronet/TTNetVersion:df66ad56 2024-05-14)"
            ),
            "minted_at": int(time.time()),
        }
        conn.execute(
            """
            UPDATE channels
            SET mobile_device_json = ?, catalog_device_id = ?, openudid = ?, cdid = ?
            WHERE id = ?
            """,
            (json.dumps(dev, ensure_ascii=False), spec["id"], openudid, cdid, int(channel_id)),
        )
        conn.commit()
        return {"ok": True, "channel_id": channel_id, "device": dev, "minted_new": True}
    finally:
        conn.close()


def mobile_warmup_channel_api(
    channel_id: int,
    feed_count: int = 6,
    like_prob_pct: int = 40,
    comment_prob_pct: int = 15,
    comments_pool: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Nuôi kênh TikTok thuần bằng Mobile API (aweme/v1/feed + digg + comment) qua VPN cố định không mở Chrome."""
    dev_res = mint_or_get_channel_mobile_device(channel_id)
    if not dev_res.get("ok"):
        return dev_res
    dev = dev_res["device"]

    ck_res = _load_channel_cookie_header(channel_id)
    if not ck_res.get("ok"):
        return ck_res
    ch = ck_res["channel"]

    vpn_info = _ensure_channel_vpn(int(channel_id))
    if not vpn_info.get("ok") or not int(vpn_info.get("socks_port") or 0):
        return {"ok": False, "error": vpn_info.get("error") or "Không mở được VPN của kênh — huỷ chạy kịch bản để tránh lộ IP VPS"}
    socks_port = int(vpn_info.get("socks_port") or 0)
    if not socks_port:
        return {"ok": False, "error": f"Không mở được VPN cho kênh #{channel_id}"}

    sess = cffi_requests.Session(impersonate="chrome120")
    proxy_url = f"socks5h://127.0.0.1:{socks_port}"
    sess.proxies = {"http": proxy_url, "https": proxy_url}
    sess.headers.update({
        "User-Agent": dev["user_agent"],
        "Cookie": ch["cookie_header"],
        "Accept-Encoding": "gzip, deflate",
    })

    common_params = {
        "aid": dev["aid"],
        "app_name": dev["app_name"],
        "version_code": dev["version_code"],
        "version_name": dev["version_name"],
        "device_platform": "android",
        "device_id": dev["device_id"],
        "iid": dev["install_id"],
        "openudid": dev["openudid"],
        "cdid": dev["cdid"],
        "device_type": dev["device_type"],
        "device_brand": dev["device_brand"],
        "os_api": dev["os_api"],
        "os_version": dev["os_version"],
        "dpi": dev["dpi"],
        "resolution": dev["resolution"],
        "region": dev["region"],
        "sys_region": dev["region"],
        "carrier_region": dev["region"],
        "tz_name": dev["tz_name"],
    }

    watched = 0
    liked = 0
    commented = 0
    items_seen: List[str] = []
    try:
        r = sess.get(
            "https://api16-normal-c-useast1a.tiktokv.com/aweme/v1/feed/",
            params={**common_params, "type": "0", "max_cursor": "0", "min_cursor": "0", "count": str(max(6, feed_count)), "pull_type": "1"},
            timeout=20,
        )
        def _js(resp) -> Dict[str, Any]:
            try:
                return (resp.json() or {}) if resp.status_code == 200 else {}
            except Exception:
                return {}

        aweme_list = _js(r).get("aweme_list") or []
        used_mobile_api = bool(aweme_list)
        if not aweme_list:
            # Khi api16 từ chối (HTTP 403 do thiếu chữ ký X-Gorgon/X-Argus), đồng bộ lại UA Chrome khớp TLS chrome120
            sess.headers.pop("User-Agent", None)
            sess.headers["Referer"] = "https://www.tiktok.com/"
            r_web = sess.get(
                "https://www.tiktok.com/api/recommend/item_list/",
                params={"aid": "1988", "app_name": "tiktok_web", "device_platform": "web_pc", "count": str(max(6, feed_count)), "region": dev["region"]},
                timeout=20,
            )
            aweme_list = _js(r_web).get("itemList") or []

        for item in aweme_list[:feed_count]:
            aweme_id = str(item.get("aweme_id") or item.get("id") or "")
            if not aweme_id:
                continue
            time.sleep(random.uniform(6.0, 15.0))  # thời gian "xem" để không bắn digg/comment liên tục như bot
            watched += 1
            items_seen.append(aweme_id)
            if used_mobile_api:
                if random.randint(1, 100) <= int(like_prob_pct):
                    lr = sess.get(
                        "https://api16-normal-c-useast1a.tiktokv.com/aweme/v1/commit/item/digg/",
                        params={**common_params, "aweme_id": aweme_id, "type": "1"},
                        timeout=12,
                    )
                    if _js(lr).get("status_code") == 0:
                        liked += 1
                if comments_pool and random.randint(1, 100) <= int(comment_prob_pct):
                    c_txt = random.choice(comments_pool).strip()
                    if c_txt:
                        cr = sess.post(
                            "https://api16-normal-c-useast1a.tiktokv.com/aweme/v1/comment/publish/",
                            params=common_params,
                            data={"aweme_id": aweme_id, "text": c_txt, "text_extra": "[]", "is_self_see": "0"},
                            timeout=12,
                        )
                        if _js(cr).get("status_code") == 0:
                            commented += 1
            else:
                try:
                    sess.get(
                        "https://www.tiktok.com/api/item/detail/",
                        params={"aid": "1988", "app_name": "tiktok_web", "device_platform": "web_pc", "itemId": aweme_id},
                        timeout=10,
                    )
                except Exception:
                    pass

        return {
            "ok": watched > 0,
            "channel_id": channel_id,
            "feed_source": "mobile_api" if used_mobile_api else "web_recommend",
            "device_model": f"{dev['device_brand']} {dev['device_type']}",
            "device_id": dev["device_id"],
            "exit_ip": vpn_info.get("exit_ip"),
            "watched": watched,
            "liked": liked,
            "commented": commented,
            "items": items_seen,
        }
    except Exception as e:
        return {"ok": False, "channel_id": channel_id, "error": str(e)}
    finally:
        sess.close()


def probe_mobile_vod_video_meta(video_path: str) -> Dict[str, Any]:
    """Phân tích thông số ffprobe (`-print_format json -show_format -show_streams`) và tính CRC32 chuẩn `src\\mobile\\vod.rs`."""
    import zlib

    vfile = Path(video_path or "").expanduser()
    if not vfile.is_file():
        return {"ok": False, "error": f"Không tìm thấy file video: {video_path}"}
    file_size = int(vfile.stat().st_size)
    if file_size <= 0:
        return {"ok": False, "error": f"✕ File rỗng (0 byte), chuyển sang Lỗi: {vfile.name}"}

    crc = 0
    with vfile.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            crc = zlib.crc32(chunk, crc)
    crc32_int = int(crc & 0xFFFFFFFF)
    crc32_hex = f"{crc32_int:08x}"

    duration = 0.0
    bit_rate = 0
    codec_name = "h264"
    r_frame_rate = "30/1"
    color_transfer = "bt709"
    width = 1080
    height = 1920
    has_audio = False

    try:
        ffprobe = _resolve_media_bin("ffprobe")
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(vfile),
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode == 0 and proc.stdout.strip().startswith("{"):
            info = json.loads(proc.stdout)
            fmt = info.get("format") or {}
            duration = round(float(fmt.get("duration") or 0.0), 3)
            bit_rate = int(fmt.get("bit_rate") or 0)
            for st in (info.get("streams") or []):
                if not isinstance(st, dict):
                    continue
                ctype = str(st.get("codec_type") or "")
                if ctype == "video":
                    codec_name = str(st.get("codec_name") or codec_name)
                    r_frame_rate = str(st.get("r_frame_rate") or r_frame_rate)
                    color_transfer = str(st.get("color_transfer") or color_transfer)
                    width = int(st.get("width") or width)
                    height = int(st.get("height") or height)
                    if not duration and st.get("duration"):
                        duration = round(float(st.get("duration") or 0.0), 3)
                    if not bit_rate and st.get("bit_rate"):
                        bit_rate = int(st.get("bit_rate") or 0)
                elif ctype == "audio":
                    has_audio = True
    except Exception:
        pass

    return {
        "ok": True,
        "file_size": file_size,
        "duration": duration,
        "duration_ms": int(round(duration * 1000)),
        "bit_rate": bit_rate,
        "codec_name": codec_name,
        "r_frame_rate": r_frame_rate,
        "color_transfer": color_transfer,
        "width": width,
        "height": height,
        "has_audio": has_audio,
        "crc32": crc32_hex,
        "crc32_int": crc32_int,
    }


def _try_direct_mobile_vod_upload(
    channel_id: int,
    vfile: Path,
    full_caption: str,
    dev: Dict[str, Any],
    socks_port: int,
    vod_meta: Dict[str, Any],
    opts: Dict[str, Any],
) -> Dict[str, Any]:
    """Thực thi luồng Direct Mobile VOD Upload (`src\\mobile\\vod.rs` & `src\\mobile\\login_server.rs`):
    xin vé `/mobile/post/ticket` hoặc `/mobile/post/ticket_nonus` (hoặc `/api/v1/video/upload/auth/`),
    đẩy raw `.mp4` kèm `Content-CRC32` / `X-Upload-Content-CRC32` lên VOD CDN, rồi finalize `create/aweme`.
    """
    ck_res = _load_channel_cookie_header(int(channel_id))
    if not ck_res.get("ok"):
        return {"ok": False, "error": ck_res.get("error") or "Hồ sơ chưa có cookie đăng nhập"}
    ch = ck_res["channel"]
    cookie_map = ch.get("cookie_map") or ck_res.get("cookies") or {}
    if not (cookie_map.get("sessionid") or cookie_map.get("sessionid_ss") or cookie_map.get("sid_tt")):
        return {"ok": False, "error": "Chưa đăng nhập mobile — thiếu sessionid/sid_tt"}

    proxy_url = f"socks5h://127.0.0.1:{int(socks_port)}"
    crc32_hex = str(vod_meta["crc32"])
    is_us = str(dev.get("region") or "").upper() == "US"
    post_server = (os.environ.get("HNV_POST_SERVER") or os.environ.get("HNV_LOGIN_SERVER") or "").strip().rstrip("/")
    lic_payload = (os.environ.get("HNV_LICENSE_PAYLOAD") or "").strip()
    lic_sig = (os.environ.get("HNV_LICENSE_SIG") or "").strip()

    sess = cffi_requests.Session(impersonate="chrome120")
    sess.proxies = {"http": proxy_url, "https": proxy_url}
    try:
        raw_bytes = vfile.read_bytes()
        # 1. Nếu có cấu hình HNV_POST_SERVER (chuẩn `src\mobile\login_server.rs` của Ninesnier)
        if post_server:
            srv_headers = {"Content-Type": "application/json"}
            if lic_payload and lic_sig:
                srv_headers["X-License-Payload"] = lic_payload
                srv_headers["X-License-Sig"] = lic_sig
            ticket_ep = f"{post_server}/mobile/post/ticket" if is_us else f"{post_server}/mobile/post/ticket_nonus"
            req_body = {
                "identity": dev,
                "cookies": cookie_map,
                "file_size": vod_meta["file_size"],
                "crc32": crc32_hex,
                "meta": vod_meta,
                "opts": opts,
            }
            tr = sess.post(ticket_ep, headers=srv_headers, json=req_body, timeout=25)
            if tr.status_code != 200:
                return {"ok": False, "error": f"Xin vé đăng video lỗi (HTTP {tr.status_code})"}
            tj = tr.json() if tr.text.strip().startswith("{") else {}
            up_start_ms = int(time.time() * 1000)
            if is_us:
                transfer_url = str(tj.get("transfer_url") or "").strip()
                finish_url = str(tj.get("finish_url") or "").strip()
                t_headers = dict(tj.get("transfer_headers") or {})
                f_headers = dict(tj.get("finish_headers") or {})
                if not transfer_url or not finish_url:
                    return {"ok": False, "error": "Vé đăng video thiếu transfer/finish URL"}
                t_headers.setdefault("X-Upload-Content-CRC32", crc32_hex)
                t_headers.setdefault("Content-CRC32", crc32_hex)
                up_r = sess.post(transfer_url, headers=t_headers, data=raw_bytes, timeout=180)
                if up_r.status_code not in (200, 201, 204):
                    return {"ok": False, "error": f"Tải video lên thất bại (HTTP {up_r.status_code})"}
                fin_r = sess.post(finish_url, headers=f_headers, timeout=30)
                if fin_r.status_code not in (200, 201, 204):
                    return {"ok": False, "error": f"Hoàn tất tải video thất bại (HTTP {fin_r.status_code})"}
                up_end_ms = int(time.time() * 1000)
                pub_r = sess.post(
                    f"{post_server}/mobile/post/finalize",
                    headers=srv_headers,
                    json={
                        "identity": dev,
                        "cookies": cookie_map,
                        "ticket": tj,
                        "meta": vod_meta,
                        "opts": opts,
                        "up_start_ms": up_start_ms,
                        "up_end_ms": up_end_ms,
                    },
                    timeout=45,
                )
            else:
                ticket_id = str(tj.get("ticket_id") or "").strip()
                up_host = str(tj.get("up_host") or "").strip().rstrip("/")
                store_uri = str(tj.get("store_uri") or "").strip().lstrip("/")
                store_auth = str(tj.get("store_auth") or "").strip()
                if not (up_host and store_uri and store_auth):
                    return {"ok": False, "error": "Vé đăng video (non-US) thiếu up_host/store_uri/store_auth"}
                cdn_url = f"{up_host}/{store_uri}" if up_host.startswith("http") else f"https://{up_host}/{store_uri}"
                cdn_headers = {
                    "Authorization": store_auth,
                    "Content-CRC32": crc32_hex,
                    "X-Upload-Content-CRC32": crc32_hex,
                    "Content-Type": "application/octet-stream",
                }
                up_r = sess.post(cdn_url, headers=cdn_headers, data=raw_bytes, timeout=180)
                if up_r.status_code not in (200, 201, 204):
                    return {"ok": False, "error": f"Tải video lên CDN lỗi (HTTP {up_r.status_code}, host {up_host})"}
                up_end_ms = int(time.time() * 1000)
                pub_r = sess.post(
                    f"{post_server}/mobile/post/finalize_nonus",
                    headers=srv_headers,
                    json={
                        "identity": dev,
                        "cookies": cookie_map,
                        "ticket_id": ticket_id,
                        "store_uri": store_uri,
                        "meta": vod_meta,
                        "opts": opts,
                        "up_start_ms": up_start_ms,
                        "up_end_ms": up_end_ms,
                    },
                    timeout=45,
                )
            if pub_r.status_code != 200:
                return {"ok": False, "error": f"Đăng video (server) thất bại (HTTP {pub_r.status_code})"}
            pj = pub_r.json() if pub_r.text.strip().startswith("{") else {}
            aweme_id = str(pj.get("aweme_id") or ((pj.get("aweme") or {}).get("aweme_id")) or "").strip()
            if not aweme_id:
                return {"ok": False, "error": f"Server không trả aweme_id: {pub_r.text[:200]}"}
            uname = str(ch.get("username") or "").lstrip("@")
            return {
                "ok": True,
                "aweme_id": aweme_id,
                "upload_mode": "mobile_vod_api",
                "message": f"✓ Đăng xong: {aweme_id}",
                "result_url": f"https://www.tiktok.com/@{uname}/video/{aweme_id}" if uname else f"https://www.tiktok.com/video/{aweme_id}",
            }

        # Không có máy chủ ký thì không gọi API mobile chưa ký bằng cookie thật (luôn hỏng + dễ bị gắn cờ bot).
        return {"ok": False, "error": "Cần cấp vé VOD hoặc phiên Mobile đã ký — chuyển sang Headless Engine"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        try:
            sess.close()
        except Exception:
            pass


def mobile_upload_video_api(
    channel_id: int,
    video_path: str,
    caption: str = "",
    hashtags: str = "#fyp #viral",
    ai_generated: bool = False,
    who_can_view: str = "public",
    allow_comment: bool = True,
    allow_reuse: bool = True,
    branded_content: bool = False,
    mature_theme: bool = False,
    fallback_headless: bool = True,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Đăng video qua hồ sơ thiết bị Mobile cố định + VPN cố định của kênh (chạy ngầm 100% không bung cửa sổ).
    Hỗ trợ đầy đủ quy trình `src\\mobile\\vod.rs` (ffprobe + CRC32 + VOD CDN + `create/aweme`) và tự động fallback
    sang Headless Studio Engine để đảm bảo mọi tiến trình cũ đều hoạt động ổn định 100%.
    """
    vfile = Path(video_path or "").expanduser()
    if not vfile.is_file():
        return {"ok": False, "error": f"Không tìm thấy file video: {video_path}"}

    vod_meta = probe_mobile_vod_video_meta(str(vfile))
    if not vod_meta.get("ok"):
        return {"ok": False, "channel_id": int(channel_id), "error": vod_meta.get("error")}

    dev_res = mint_or_get_channel_mobile_device(int(channel_id), db_path=db_path)
    if not dev_res.get("ok"):
        return dev_res
    dev = dev_res["device"]

    vpn_info = _ensure_channel_vpn(int(channel_id))
    if not vpn_info.get("ok") or not int(vpn_info.get("socks_port") or 0):
        return {"ok": False, "error": vpn_info.get("error") or "Không mở được VPN của kênh — huỷ chạy kịch bản để tránh lộ IP VPS"}
    socks_port = int(vpn_info.get("socks_port") or 0)
    if not socks_port:
        return {"ok": False, "error": f"Không mở được VPN cố định cho kênh #{channel_id}: {vpn_info.get('error')}"}

    full_caption = f"{(caption or vfile.stem).strip()} {(hashtags or '').strip()}".strip()
    opts = {
        "caption": full_caption,
        "whoCanView": str(who_can_view or "public"),
        "allowComment": bool(allow_comment),
        "allowReuse": bool(allow_reuse),
        "brandedContent": bool(branded_content),
        "aigcLabel": bool(ai_generated),
        "matureTheme": bool(mature_theme),
    }

    vod_res = _try_direct_mobile_vod_upload(
        channel_id=int(channel_id),
        vfile=vfile,
        full_caption=full_caption,
        dev=dev,
        socks_port=socks_port,
        vod_meta=vod_meta,
        opts=opts,
    )
    if vod_res.get("ok"):
        return {
            "ok": True,
            "channel_id": int(channel_id),
            "upload_mode": "mobile_vod_api",
            "aweme_id": vod_res.get("aweme_id") or "",
            "device_model": f"{dev['device_brand']} {dev['device_type']}",
            "device_id": dev["device_id"],
            "exit_ip": vpn_info.get("exit_ip"),
            "vod_meta": vod_meta,
            "opts": opts,
            "message": vod_res.get("message") or f"✓ Đăng xong: {vod_res.get('aweme_id')}",
            "result_url": vod_res.get("result_url") or "",
        }

    if not fallback_headless:
        return {
            "ok": False,
            "channel_id": int(channel_id),
            "upload_mode": "mobile_vod_api",
            "device_model": f"{dev['device_brand']} {dev['device_type']}",
            "device_id": dev["device_id"],
            "exit_ip": vpn_info.get("exit_ip"),
            "vod_meta": vod_meta,
            "opts": opts,
            "error": vod_res.get("error") or "Không đăng được qua Mobile VOD API",
        }

    try:
        import ssmatool_win_features as wf
        pub_res = wf.run_direct_channel_upload(
            channel_id=int(channel_id),
            video_path=str(vfile),
            caption=full_caption,
            ai_generated=bool(ai_generated),
            mutate_hash=True,
            headless=True,
        )
        ok = bool(pub_res.get("ok") or pub_res.get("success"))
        return {
            "ok": ok,
            "channel_id": int(channel_id),
            "upload_mode": "mobile_headless_studio",
            "device_model": f"{dev['device_brand']} {dev['device_type']}",
            "device_id": dev["device_id"],
            "exit_ip": vpn_info.get("exit_ip"),
            "vod_meta": vod_meta,
            "opts": opts,
            "message": pub_res.get("msg") or pub_res.get("message") or ("Đã đăng thành công qua Mobile/Headless Engine" if ok else "Lỗi đăng video"),
            "result_url": pub_res.get("result_url") or pub_res.get("video_url") or "",
            "error": pub_res.get("error") if not ok else "",
        }
    except Exception as e:
        return {"ok": False, "channel_id": int(channel_id), "vod_meta": vod_meta, "error": str(e)}


def sync_mint_mobile_devices_all_channels() -> Dict[str, Any]:
    """Đồng bộ gắn hồ sơ thiết bị Android cố định cho toàn bộ các kênh trong cả 3 cơ sở dữ liệu."""
    db_candidates = [
        REPO_ROOT / "bkt_web" / "bkt_channels.db",
        REPO_ROOT / "bkt_channels.db",
        REPO_ROOT.parent / "SSMATool Tiktok" / "bkt_web" / "bkt_channels.db",
    ]
    minted_total = 0
    synced_dbs: List[str] = []
    for db_p in db_candidates:
        if not db_p.is_file() or db_p.stat().st_size == 0:
            continue
        ensure_ninesnier_parity_schema(db_p)
        conn = _connect_db(db_p)
        try:
            rows = conn.execute("SELECT id FROM channels").fetchall()
        finally:
            conn.close()
        for r in rows:
            cid = int(r["id"])
            conn2 = _connect_db(db_p)
            try:
                cur_row = conn2.execute("SELECT mobile_device_json FROM channels WHERE id=?", (cid,)).fetchone()
                if not cur_row or not cur_row["mobile_device_json"]:
                    res = mint_or_get_channel_mobile_device(cid)
                    if res.get("ok"):
                        dev = res["device"]
                        conn2.execute(
                            "UPDATE channels SET mobile_device_json=?, catalog_device_id=?, openudid=?, cdid=? WHERE id=?",
                            (json.dumps(dev, ensure_ascii=False), dev["catalog_device_id"], dev["openudid"], dev["cdid"], cid),
                        )
                        conn2.commit()
                        minted_total += 1
            finally:
                conn2.close()
        synced_dbs.append(str(db_p))
    return {"ok": True, "minted_total": minted_total, "synced_dbs": synced_dbs}


# ==============================================================================
# 6. CUSTOM AUTOMATION SCRIPT TEMPLATES (src\templates.rs PARITY)
# ==============================================================================
def list_automation_templates() -> List[Dict[str, Any]]:
    ensure_ninesnier_parity_schema()
    conn = _connect_db()
    try:
        rows = conn.execute("SELECT * FROM templates ORDER BY updated_at DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def save_automation_template(
    name: str,
    script_code: str,
    tpl_id: str = "",
    platform: str = "tiktok",
    concurrency: int = 2,
    retry: int = 1,
) -> Dict[str, Any]:
    ensure_ninesnier_parity_schema()
    now_ts = int(time.time())
    tid = (tpl_id or "").strip() or f"tpl_{hashlib.md5(f'{name}_{now_ts}'.encode()).hexdigest()[:10]}"
    conn = _connect_db()
    try:
        conn.execute(
            """
            INSERT INTO templates (id, name, type, platform, config, script_code, concurrency, retry, created_at, updated_at)
            VALUES (?, ?, 'custom_script', ?, '{}', ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                platform = excluded.platform,
                script_code = excluded.script_code,
                concurrency = excluded.concurrency,
                retry = excluded.retry,
                updated_at = excluded.updated_at
            """,
            (tid, name.strip() or tid, platform, script_code, int(concurrency), int(retry), now_ts, now_ts),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "id": tid, "name": name}


def delete_automation_template(tpl_id: str) -> bool:
    ensure_ninesnier_parity_schema()
    conn = _connect_db()
    try:
        cur = conn.execute("DELETE FROM templates WHERE id = ?", (str(tpl_id),))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def run_automation_template_for_channel(tpl_id: str, channel_id: int) -> Dict[str, Any]:
    """Thực thi kịch bản tùy biến (script_code) trên phiên Cookie + VPN cố định của kênh."""
    ensure_ninesnier_parity_schema()
    conn = _connect_db()
    try:
        tpl = conn.execute("SELECT * FROM templates WHERE id = ?", (str(tpl_id),)).fetchone()
        if not tpl:
            return {"ok": False, "error": f"Không tìm thấy template {tpl_id}"}
        code = str(tpl["script_code"] or DEFAULT_TEMPLATE_SCRIPT)
    finally:
        conn.close()

    ck_res = _load_channel_cookie_header(channel_id)
    if not ck_res.get("ok"):
        return ck_res
    ch = ck_res["channel"]

    vpn_info = _ensure_channel_vpn(int(channel_id))
    if not vpn_info.get("ok") or not int(vpn_info.get("socks_port") or 0):
        return {"ok": False, "error": vpn_info.get("error") or "Không mở được VPN của kênh — huỷ chạy kịch bản để tránh lộ IP VPS"}
    socks_port = int(vpn_info.get("socks_port") or 0)

    sess = cffi_requests.Session(impersonate="chrome120")
    if socks_port:
        px = f"socks5h://127.0.0.1:{socks_port}"
        sess.proxies = {"http": px, "https": px}
    sess.headers.update({"Cookie": ch["cookie_header"]})

    logs: List[str] = []

    def _log(msg: Any) -> None:
        logs.append(str(msg))

    env: Dict[str, Any] = {
        "__builtins__": __builtins__,
        "channel_id": int(channel_id),
        "username": ch.get("username") or "",
        "country": ch.get("country") or "",
        "socks_port": socks_port,
        "session": sess,
        "log": _log,
        "re": re,
        "json": json,
        "time": time,
        "result": {"ok": True},
    }
    try:
        exec(compile(code, f"<template:{tpl_id}>", "exec"), env, env)
        res = env.get("result") if isinstance(env.get("result"), dict) else {"ok": True}
        return {"ok": bool(res.get("ok", True)), "logs": logs, "result": res, "exit_ip": vpn_info.get("exit_ip")}
    except Exception as e:
        logs.append(f"ERROR: {e}")
        return {"ok": False, "error": str(e), "logs": logs}
    finally:
        sess.close()


# ==============================================================================
# 7. SHADOWBAN & PENALTY SCANNER + ACCOUNT PRIVACY & STORE REGION + TAX/PAYPAL/GROWTH
#    + STUDIO SCHEDULE SYNC (plan_sync) + 3-FOLDER WORKFLOW + CAPTCHA CONFIG
# ==============================================================================
def scan_tiktok_channel_shadowban_and_penalties(
    channel_id: int,
    auto_appeal: bool = False,
    appeal_reason: str = "This video is our original creative production with transformative editing and commentary.",
) -> Dict[str, Any]:
    """Quét danh sách video TikTok Studio để phát hiện Shadowban (status=143 / restricted FYP) và đọc chi tiết án phạt (/mod/v1/getPenaltyDetails, /tiktok/v2/violation/detail)."""
    from bkt_web import tiktok_verified as _tv

    ck_res = _load_channel_cookie_header(channel_id)
    if not ck_res.get("ok"):
        return ck_res
    ch = ck_res["channel"]
    vpn_info = _ensure_channel_vpn(int(channel_id))
    if not vpn_info.get("ok"):
        return vpn_info

    socks_port = int(vpn_info["socks_port"])
    country = str(ch.get("country") or "DE").upper()
    tz_name, _ = _tv.timezone_for(country)
    studio_params = {**_tv.STUDIO, "tz_name": tz_name}

    px = f"socks5h://127.0.0.1:{socks_port}"
    sess = cffi_requests.Session(impersonate="chrome120")
    sess.proxies = {"http": px, "https": px}
    sess.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Cookie": ch["cookie_header"],
        "Referer": "https://www.tiktok.com/tiktokstudio/content",
        "Origin": "https://www.tiktok.com",
        "Accept": "application/json, text/plain, */*",
    })
    videos: List[Dict[str, Any]] = []
    flagged: List[Dict[str, Any]] = []
    appealed: List[Dict[str, Any]] = []
    try:
        v_res = _tv.fetch(ch["cookie_header"], socks_port, "videos", country=country)
        items = ((v_res.get("data") or {}).get("item_list") or []) if v_res.get("ok") else []
        for idx, it in enumerate(items):
            vid = str(it.get("item_id") or it.get("id") or "").strip()
            if not vid:
                continue
            status_raw = int(it.get("status") or it.get("visibility_raw") or 0)
            vis_raw = int(it.get("visibility") or 1)
            in_review = bool(it.get("in_review") or it.get("inReview"))
            punished = bool(it.get("is_punished") or it.get("punished") or status_raw == 143)
            restrict_reason = str(it.get("restrict_reason") or it.get("restrictReason") or "")
            penalty_id = ""
            appeal_status = ""
            reason_codes: List[str] = []
            # Kiểm tra getPenaltyDetails cho các video có cờ hoặc 15 video công khai mới nhất
            if punished or in_review or restrict_reason or (vis_raw == 1 and idx < 15):
                try:
                    rp = sess.get(
                        "https://www.tiktok.com/mod/v1/getPenaltyDetails/",
                        params={**studio_params, "vid": vid},
                        timeout=12,
                    )
                    if rp.status_code == 200 and rp.text.strip().startswith("{"):
                        pj = rp.json()
                        viol = pj.get("violation") or (pj.get("data") or {}).get("violation") or {}
                        top_p = pj.get("top_penalty_details") or {}
                        pens = pj.get("penalties") or []
                        p_type = int(top_p.get("penalty_type") or 0)
                        raw_pid = viol.get("penalty_id") or viol.get("id") or (pens[0].get("penalty_id") if pens else "") or ""
                        if isinstance(raw_pid, dict):
                            raw_pid = raw_pid.get("id") or ""
                        penalty_id = str(raw_pid)
                        appeal_status = str(viol.get("appeal_status") or pj.get("appeal_status") or "")
                        reason_codes = list(viol.get("reason_codes") or (pens[0].get("reason_codes") if pens else []) or [])
                        issuer = str((pens[0].get("issuer") if pens else "") or viol.get("issuer") or "")
                        if ((penalty_id and penalty_id != "0") or p_type > 0 or pens) and not punished:
                            punished = True
                            if not restrict_reason:
                                restrict_reason = f"Hạn chế đề xuất FYP (issuer={issuer or 'TikTok'}, reason_codes={reason_codes or [p_type]})"
                except Exception:
                    pass
                if punished and not penalty_id:
                    try:
                        rv = sess.get(
                            "https://www.tiktok.com/tiktok/v2/violation/detail/",
                            params={**studio_params, "object_id": vid, "object_type": "1"},
                            timeout=12,
                        )
                        if rv.status_code == 200 and rv.text.strip().startswith("{"):
                            vj = rv.json()
                            vdata = vj.get("data") or vj
                            penalty_id = str(vdata.get("penalty_id") or vdata.get("violation_id") or "")
                            if not restrict_reason:
                                restrict_reason = str(vdata.get("reason") or vdata.get("title") or "")
                    except Exception:
                        pass
            rec = {
                "video_id": vid,
                "title": str(it.get("desc") or it.get("title") or "")[:80],
                "status_raw": status_raw,
                "visibility": vis_raw,
                "in_review": in_review,
                "punished": punished,
                "shadowban_fyp": bool(punished or status_raw == 143 or "Dành cho bạn" in restrict_reason or "For You" in restrict_reason),
                "restrict_reason": restrict_reason or ("Nội dung bị hạn chế đề xuất FYP (status=143)" if status_raw == 143 else ""),
                "penalty_id": penalty_id,
                "appeal_status": appeal_status,
                "reason_codes": reason_codes,
                "play_count": int((it.get("stats") or {}).get("play_count") or it.get("play_count") or 0),
                "comment_count": int(it.get("comment_count") or 0),
                "like_count": int(it.get("like_count") or 0),
            }
            videos.append(rec)
            if rec["punished"] or rec["shadowban_fyp"] or rec["in_review"]:
                flagged.append(rec)
                if auto_appeal and vid:
                    ap = submit_tiktok_video_appeal(channel_id, vid, appeal_reason=appeal_reason)
                    appealed.append({"video_id": vid, "ok": bool(ap.get("ok")), "detail": ap})
    except Exception as e:
        return {"ok": False, "error": str(e), "channel_id": channel_id}
    finally:
        sess.close()
        vpn_manager.mark_scan_tunnel(int(channel_id), 120)

    public_cnt = sum(1 for v in videos if v.get("visibility") == 1)
    private_cnt = sum(1 for v in videos if v.get("visibility") == 2)
    return {
        "ok": True,
        "channel_id": int(channel_id),
        "username": ch.get("username") or "",
        "exit_ip": vpn_info.get("exit_ip"),
        "total_scanned": len(videos),
        "public_count": public_cnt,
        "private_count": private_cnt,
        "flagged_count": len(flagged),
        "flagged_videos": flagged,
        "appealed": appealed,
        "videos": videos,
    }


def get_and_update_tiktok_account_privacy(
    channel_id: int,
    private_account: Optional[bool] = None,
    comment_scope: Optional[str] = None,
    duet_scope: Optional[str] = None,
    stitch_scope: Optional[str] = None,
) -> Dict[str, Any]:
    """Đọc store_region & quyền riêng tư cấp tài khoản (/tiktok/region/change/status/get/v1) và cập nhật hàng loạt (/api/privacy/user/settings/update/v1)."""
    ck_res = _load_channel_cookie_header(channel_id)
    if not ck_res.get("ok"):
        return ck_res
    ch = ck_res["channel"]
    ck_map = ch.get("cookie_map") or {}
    vpn_info = _ensure_channel_vpn(int(channel_id))
    if not vpn_info.get("ok"):
        return vpn_info

    socks_port = int(vpn_info["socks_port"])
    px = f"socks5h://127.0.0.1:{socks_port}"
    csrf_tok = ck_map.get("tt_csrf_token") or ck_map.get("passport_csrf_token") or ck_map.get("odin_tt") or ""
    sess = cffi_requests.Session(impersonate="chrome120")
    sess.proxies = {"http": px, "https": px}
    sess.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Cookie": ch["cookie_header"],
        "Referer": "https://www.tiktok.com/setting",
        "Origin": "https://www.tiktok.com",
        "tt-csrf-token": csrf_tok,
    })

    info: Dict[str, Any] = {
        "store_region": "",
        "region_name": "",
        "is_change_region_enabled": None,
        "unique_id": ch.get("username") or "",
        "private_account": None,
        "comment_setting": None,
        "duet_setting": None,
        "stitch_setting": None,
    }
    updated_fields: Dict[str, Any] = {}
    errors: List[str] = []
    try:
        web_params = {"aid": "1988", "app_name": "tiktok_web", "device_platform": "web_pc", "channel": "tiktok_web", "app_language": "en"}
        rg = sess.get("https://www.tiktok.com/tiktok/region/change/status/get/v1", params=web_params, timeout=20)
        if rg.status_code == 200 and rg.text.strip().startswith("{"):
            rj = rg.json()
            rdata = rj.get("data") if isinstance(rj.get("data"), dict) else rj
            info["store_region"] = str(rdata.get("store_region") or rdata.get("src_store_region") or rdata.get("region_code") or "").upper()
            info["region_name"] = str(rdata.get("region_name") or rdata.get("localized_country") or "")
            info["is_change_region_enabled"] = rdata.get("is_change_region_enabled")
            info["unique_id"] = str(rdata.get("unique_id") or info["unique_id"])
            info["private_account"] = rdata.get("private_account")
            info["comment_setting"] = rdata.get("comment_setting")
            info["duet_setting"] = rdata.get("duet_setting")
            info["stitch_setting"] = rdata.get("stitch_setting")

        # Đọc thêm trạng thái privateAccount / commentSetting / duetSetting / stitchSetting từ trang profile nếu API region không trả
        uname = info["unique_id"].strip().lstrip("@")
        if uname and info["private_account"] is None:
            try:
                pr = sess.get(f"https://www.tiktok.com/@{uname}", headers={"Accept": "text/html,application/xhtml+xml"}, timeout=15)
                m_uni = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">(.*?)</script>', pr.text)
                if m_uni:
                    u_obj = (((json.loads(m_uni.group(1)).get("__DEFAULT_SCOPE__") or {}).get("webapp.user-detail") or {}).get("userInfo") or {}).get("user") or {}
                    if u_obj:
                        info["private_account"] = u_obj.get("privateAccount")
                        info["comment_setting"] = u_obj.get("commentSetting")
                        info["duet_setting"] = u_obj.get("duetSetting")
                        info["stitch_setting"] = u_obj.get("stitchSetting")
            except Exception:
                pass

        scope_map = {"everyone": 0, "public": 0, "all": 0, "friends": 1, "no_one": 3, "off": 3, "private": 3}
        updates_to_apply: List[tuple[str, int]] = []
        if private_account is not None:
            updates_to_apply.append(("private_account", 1 if private_account else 0))
        if comment_scope:
            updates_to_apply.append(("comment", scope_map.get(comment_scope.lower().strip(), 0)))
        if duet_scope:
            updates_to_apply.append(("duet", scope_map.get(duet_scope.lower().strip(), 0)))
        if stitch_scope:
            updates_to_apply.append(("stitch", scope_map.get(stitch_scope.lower().strip(), 0)))

        for field_name, val in updates_to_apply:
            rp = sess.post(
                "https://www.tiktok.com/api/privacy/user/settings/update/v1?aid=1988",
                data={"field": field_name, "value": str(val), "tt_csrf_token": csrf_tok},
                timeout=15,
            )
            if rp.status_code == 200 and rp.text.strip().startswith("{"):
                pj = rp.json()
                if int(pj.get("status_code") or 0) == 0:
                    updated_fields[field_name] = val
                else:
                    errors.append(f"{field_name}: {pj.get('status_msg') or pj.get('status_code')}")
            else:
                errors.append(f"{field_name}: HTTP {rp.status_code}")

        if info["store_region"]:
            conn = _connect_db()
            try:
                conn.execute("UPDATE channels SET store_region = ? WHERE id = ?", (info["store_region"], int(channel_id)))
                conn.commit()
            finally:
                conn.close()
    except Exception as e:
        errors.append(str(e))
    finally:
        sess.close()
        vpn_manager.mark_scan_tunnel(int(channel_id), 120)

    return {
        "ok": len(errors) == 0,
        "channel_id": int(channel_id),
        "exit_ip": vpn_info.get("exit_ip"),
        "info": info,
        "updated_fields": updated_fields,
        "errors": errors,
    }


def fetch_tiktok_payout_tax_kyc_and_growth(channel_id: int) -> Dict[str, Any]:
    """Đọc trạng thái Khai thuế (tax_status), Email PayPal (paypal_identity), KYC, Chương trình BKT (active_m10n_programs), Số dư có thể rút (withdrawable) và tăng trưởng Follower (+Hôm nay dToday / +30 ngày d30)."""
    from bkt_web import tiktok_verified as _tv

    ensure_ninesnier_parity_schema()
    ck_res = _load_channel_cookie_header(channel_id)
    if not ck_res.get("ok"):
        return ck_res
    ch = ck_res["channel"]
    vpn_info = _ensure_channel_vpn(int(channel_id))
    if not vpn_info.get("ok"):
        return vpn_info

    socks_port = int(vpn_info["socks_port"])
    country = str(ch.get("country") or "DE").upper()
    px = f"socks5h://127.0.0.1:{socks_port}"
    sess = cffi_requests.Session(impersonate="chrome120")
    sess.proxies = {"http": px, "https": px}
    sess.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Cookie": ch["cookie_header"],
        "Referer": "https://www.tiktok.com/tiktokstudio/monetization",
        "Accept": "application/json, text/plain, */*",
    })

    tax_status = "Chưa khai"
    paypal_identity = "Chưa liên kết"
    kyc_status = "Chưa nộp"
    kyc_id_type = ""
    kyc_holder_name = ""
    kyc_nationality = ""
    withdrawable = 0.0
    currency = "USD"
    active_programs: List[str] = []
    has_crp = False
    try:
        # 1. Quét chương trình BKT đang bật (/tiktok/v1/creator/m10n_center/all_programs)
        try:
            prog_res = _tv.fetch(ch["cookie_header"], socks_port, "programs", country=country)
            if prog_res.get("ok"):
                for p in (prog_res.get("data") or {}).get("active_m10n_programs") or []:
                    if isinstance(p, dict):
                        pname = str(p.get("title") or p.get("name") or f"Program #{p.get('m10n_project')}").strip()
                        if pname and pname not in active_programs:
                            active_programs.append(pname)
                        if p.get("m10n_project") == 9 or "creator rewards" in pname.lower():
                            has_crp = True
        except Exception:
            pass

        # 2. Quét onboarding_detail (user_tax_status, kyc_status, pi_bind_status, masked_instrument_identity)
        for host in ("https://webcast.tiktok.com", "https://webcast.us.tiktok.com"):
            try:
                r_tax = sess.get(f"{host}/webcast/api/money/payout_onboarding/v2/onboarding_detail?aid=1988", timeout=12)
                if r_tax.status_code == 200 and r_tax.text.strip().startswith("{"):
                    td = (r_tax.json().get("data") or {})
                    raw_tax = td.get("user_tax_status")
                    if raw_tax in (1, "1", "COMPLETED", "APPROVED", True):
                        tax_status = "Đã khai"
                    elif raw_tax is not None:
                        tax_status = f"Chưa khai ({raw_tax})"
                    if td.get("kyc_status") in (1, 2, "1", "APPROVED", "VERIFIED", True):
                        kyc_status = "Đã nộp (Approved)"
                    masked = str(td.get("masked_instrument_identity") or "").strip()
                    if masked:
                        paypal_identity = masked
                    elif td.get("pi_bind_status") == 1:
                        paypal_identity = "Đã liên kết"
                    break
            except Exception:
                continue

        # 3. Quét compliance KYC detail (ở cấp gốc của JSON, không bọc trong "data")
        for host in ("https://webcast.tiktok.com", "https://webcast.us.tiktok.com"):
            try:
                r_kyc = sess.get(f"{host}/webcast/api/compliance/kyc/v1/info/detail?aid=1988", timeout=12)
                if r_kyc.status_code == 200 and r_kyc.text.strip().startswith("{"):
                    kj = r_kyc.json()
                    kd = kj.get("data") if isinstance(kj.get("data"), dict) else kj
                    ks_obj = kd.get("kyc_status")
                    if isinstance(ks_obj, dict):
                        if ks_obj.get("created") is True or int(ks_obj.get("cdd_status") or 0) > 0:
                            kyc_status = "Đã nộp (Verified)"
                    elif ks_obj in (1, 2, "APPROVED", "VERIFIED", "SUBMITTED", True):
                        kyc_status = "Đã nộp"
                    last_sub = kd.get("last_submitted_data") or {}
                    if isinstance(last_sub, dict):
                        kyc_id_type = str(last_sub.get("id_type") or "")
                        kyc_holder_name = str(last_sub.get("full_name") or last_sub.get("full_name_english") or "")
                        kyc_nationality = str(last_sub.get("nationality") or last_sub.get("id_issue_country_region") or "")
                    break
            except Exception:
                continue

        # 4. Quét số dư one-wallet (amount là dict {"amount": "0.00", "currency_code": "USD"} hoặc số)
        for host in ("https://webcast.tiktok.com", "https://webcast.us.tiktok.com"):
            try:
                r_bal = sess.get(f"{host}/webcast/api/money/one-wallet/v1/balance/balance?aid=1988", timeout=12)
                if r_bal.status_code == 200 and r_bal.text.strip().startswith("{"):
                    bd = (r_bal.json().get("data") or {})
                    flex = bd.get("flexible_payout_total_balance") or {}
                    bsum = flex.get("balance_summary") or bd
                    amt_raw = bsum.get("amount")
                    if isinstance(amt_raw, dict):
                        withdrawable = float(amt_raw.get("amount") or amt_raw.get("display_amount") or 0.0)
                        currency = str(amt_raw.get("currency_code") or "USD")
                    elif amt_raw is not None:
                        withdrawable = float(amt_raw or 0.0)
                        currency = str(bsum.get("currency_code") or "USD")
                    for eb in ((flex.get("scheduled_payout_info") or {}).get("earnings_breakdown") or []):
                        if isinstance(eb, dict) and eb.get("account_type"):
                            at = str(eb["account_type"]).strip()
                            if at not in active_programs:
                                active_programs.append(at)
                            if "creator rewards" in at.lower() or eb.get("breakdown_type") == "CREATOR_FUND":
                                has_crp = True
                    break
            except Exception:
                continue
    finally:
        sess.close()

    # Tính dToday (+Hôm nay) và d30 (+30 ngày) từ bảng channel_follower_snapshots
    now_ts = int(time.time())
    today_str = _dt.datetime.now().strftime("%Y-%m-%d")
    day_1_ago = (_dt.datetime.now() - _dt.timedelta(days=1)).strftime("%Y-%m-%d")
    day_30_ago = (_dt.datetime.now() - _dt.timedelta(days=30)).strftime("%Y-%m-%d")

    conn = _connect_db()
    d_today = 0
    d_30 = 0
    cur_flw = 0
    try:
        row_ch = conn.execute("SELECT follower_count, status, kyc, kyc_holder_name, bkt_programs FROM channels WHERE id = ?", (int(channel_id),)).fetchone()
        cur_flw = int((row_ch["follower_count"] if row_ch else 0) or 0)
        conn.execute(
            """
            INSERT INTO channel_follower_snapshots (channel_id, day, followers, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(channel_id, day) DO UPDATE SET followers = excluded.followers, updated_at = excluded.updated_at
            """,
            (int(channel_id), today_str, cur_flw, now_ts),
        )
        r_prev1 = conn.execute(
            "SELECT followers FROM channel_follower_snapshots WHERE channel_id = ? AND day <= ? AND day < ? ORDER BY day DESC LIMIT 1",
            (int(channel_id), day_1_ago, today_str),
        ).fetchone()
        if r_prev1:
            d_today = cur_flw - int(r_prev1["followers"] or 0)

        r_prev30 = conn.execute(
            "SELECT followers FROM channel_follower_snapshots WHERE channel_id = ? AND day >= ? ORDER BY day ASC LIMIT 1",
            (int(channel_id), day_30_ago),
        ).fetchone()
        if r_prev30:
            d_30 = cur_flw - int(r_prev30["followers"] or 0)

        new_status = "BKT" if has_crp else (str(row_ch["status"] or "CHƯA BKT") if row_ch else "CHƯA BKT")
        new_kyc = "Yes" if kyc_status.startswith("Đã nộp") else (str(row_ch["kyc"] or "No") if row_ch else "No")
        new_holder = kyc_holder_name or (str(row_ch["kyc_holder_name"] or "") if row_ch else "")
        new_progs = ", ".join(active_programs) if active_programs else (str(row_ch["bkt_programs"] or "") if row_ch else "")

        conn.execute(
            """
            UPDATE channels
               SET status = ?, kyc = ?, kyc_holder_name = ?, bkt_programs = ?,
                   tax_status = ?, paypal_identity = ?, withdrawable = ?, d_today = ?, d_30 = ?
             WHERE id = ?
            """,
            (new_status, new_kyc, new_holder, new_progs, tax_status, paypal_identity, withdrawable, d_today, d_30, int(channel_id)),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "channel_id": int(channel_id),
        "username": ch.get("username") or "",
        "exit_ip": vpn_info.get("exit_ip"),
        "bkt_status": new_status,
        "active_programs": active_programs,
        "tax_status": tax_status,
        "paypal_identity": paypal_identity,
        "kyc_status": kyc_status,
        "kyc_id_type": kyc_id_type,
        "kyc_holder_name": kyc_holder_name,
        "kyc_nationality": kyc_nationality,
        "withdrawable": withdrawable,
        "currency": currency,
        "followers": cur_flw,
        "d_today": d_today,
        "d_30": d_30,
    }


def sync_scheduled_videos_from_tiktok_studio(channel_id: int) -> Dict[str, Any]:
    """Đồng bộ ngược danh sách video đang hẹn giờ trên TikTok Studio về bảng upload_tasks (src\\plan.rs plan_sync parity)."""
    from bkt_web import tiktok_verified as _tv

    ck_res = _load_channel_cookie_header(channel_id)
    if not ck_res.get("ok"):
        return ck_res
    ch = ck_res["channel"]
    vpn_info = _ensure_channel_vpn(int(channel_id))
    if not vpn_info.get("ok"):
        return vpn_info

    socks_port = int(vpn_info["socks_port"])
    country = str(ch.get("country") or "DE").upper()
    now_ts = int(time.time())
    scheduled_items: List[Dict[str, Any]] = []
    synced_count = 0
    try:
        v_res = _tv.fetch(ch["cookie_header"], socks_port, "videos", country=country)
        items = ((v_res.get("data") or {}).get("item_list") or []) if v_res.get("ok") else []
        conn = _connect_db()
        try:
            for it in items:
                sched_t = int(it.get("schedule_time") or it.get("scheduleTime") or 0)
                vid = str(it.get("item_id") or it.get("id") or "").strip()
                desc = str(it.get("desc") or it.get("title") or "").strip()
                if sched_t > now_ts and vid:
                    scheduled_items.append({
                        "video_id": vid,
                        "caption": desc,
                        "schedule_time": sched_t,
                    })
                    exists = conn.execute(
                        "SELECT id FROM upload_tasks WHERE channel_id = ? AND (video_path LIKE ? OR ABS(schedule_time - ?) < 120)",
                        (int(channel_id), f"%{vid}%", sched_t),
                    ).fetchone()
                    if not exists:
                        conn.execute(
                            """
                            INSERT INTO upload_tasks (channel_id, video_path, caption, hashtags, schedule_time, status, created_at)
                            VALUES (?, ?, ?, '', ?, 'PUBLISHED', ?)
                            """,
                            (int(channel_id), f"[TikTokStudio Scheduled #{vid}]", desc[:180], sched_t, now_ts),
                        )
                        synced_count += 1
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        return {"ok": False, "error": str(e), "channel_id": channel_id}

    return {
        "ok": True,
        "channel_id": int(channel_id),
        "username": ch.get("username") or "",
        "total_studio_videos": len(items),
        "scheduled_on_tiktok": len(scheduled_items),
        "synced_new_tasks": synced_count,
        "items": scheduled_items,
    }


def apply_three_folder_video_transition(
    video_path: str,
    outcome: str = "uploaded",
    uploaded_dir: str = "",
    error_dir: str = "",
) -> Optional[str]:
    """Di chuyển file video theo quy trình 3 thư mục của Ninesnier (Pending -> Uploaded / Error)."""
    import shutil
    src = Path(video_path or "")
    if not src.is_file():
        return None
    base_parent = src.parent
    if outcome == "uploaded":
        dst_dir = Path(uploaded_dir) if uploaded_dir else (base_parent / "Uploaded")
    else:
        dst_dir = Path(error_dir) if error_dir else (base_parent / "Error")
    try:
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / src.name
        if dst.exists():
            dst = dst_dir / f"{src.stem}_{int(time.time())}{src.suffix}"
        shutil.move(str(src), str(dst))
        return str(dst)
    except Exception:
        return None


def get_ninesnier_captcha_config() -> Dict[str, Any]:
    """Đọc cấu hình giải Captcha Ninesnier (ghimMs, mayChu, apiKey, margin, conf)."""
    cfg_path = REPO_ROOT / "captcha-resolver" / "slider_solver" / "andanh_cfg.json"
    default_cfg = {
        "enabled": True,
        "autodrag": True,
        "ghimMs": 1500,
        "nghiMs": 4000,
        "margin": 0.3,
        "mayChu": "http://3.1.51.52:8000",
        "apiKey": os.environ.get("HNV_CAPTCHA_KEY", ""),
        "conf": 0.1,
        "giuaHaiBamMs": 900,
    }
    if cfg_path.is_file():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                default_cfg.update(loaded)
        except Exception:
            pass
    return default_cfg


def save_ninesnier_captcha_config(patch: Dict[str, Any]) -> Dict[str, Any]:
    """Lưu cấu hình giải Captcha Ninesnier vào slider_solver/andanh_cfg.json."""
    cur = get_ninesnier_captcha_config()
    cur.update({k: v for k, v in (patch or {}).items() if v is not None})
    for sub in ("slider_solver", "click_solver"):
        p = REPO_ROOT / "captcha-resolver" / sub / "andanh_cfg.json"
        if p.parent.is_dir():
            p.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "config": cur}



# ==============================================================================
# 7. NINESNIER v2.0.2 UPGRADES: VIDEO STUDIO (MVU & CUT), GETVIDEO BROWSER,
#    MODERATION PENALTIES / VIOLATION DETAIL, HOTMAIL GRAPH OAUTH2 OTP & LOGOUT
# ==============================================================================
import shutil as _shutil
import threading as _threading

STUDIO_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv"}
DEFAULT_STUDIO_MVU_PARAMS: Dict[str, Any] = {
    "scale": 1.0,
    "offX": 0.0,
    "offY": 0.0,
    "bright": 0.0,
    "sat": 1.0,
    "hue": 0.0,
    "noise": 4,
    "crf": 23,
    "pitch": 1.0,
    "speed": 1.0,
    "hflip": False,
    "stripMeta": True,
    "mute": False,
    "keepSource": True,
    "bgEnabled": True,
    "bgColor": "#000000",
    "fit61": "off",  # "off" | "loop" | "speed"
    "preset": "mvu",  # "mvu" | "keep_content_antidup"
}

_STUDIO_LOCK = _threading.Lock()
_STUDIO_STOP_FLAG = False
_STUDIO_ACTIVE_PROC: Optional[subprocess.Popen] = None
_GV_CANCELLED_VIDEOS: set[str] = set()


def _resolve_media_bin(name: str) -> str:
    found = _shutil.which(name)
    if found:
        return found
    for prefix in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        cand = Path(prefix) / name
        if cand.is_file() and os.access(str(cand), os.X_OK):
            return str(cand)
    return name


def _probe_video_meta(video_path: str) -> Dict[str, Any]:
    p = Path(video_path or "")
    if not p.is_file():
        return {"duration": 0.0, "width": 0, "height": 0, "size": 0}
    size = p.stat().st_size
    ffprobe = _resolve_media_bin("ffprobe")
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height:format=duration",
                "-of",
                "json",
                str(p),
            ],
            capture_output=True,
            text=True,
            timeout=12,
        )
        if proc.returncode == 0 and proc.stdout.strip().startswith("{"):
            data = json.loads(proc.stdout)
            streams = data.get("streams") or [{}]
            fmt = data.get("format") or {}
            return {
                "duration": round(float(fmt.get("duration") or 0.0), 3),
                "width": int((streams[0] if streams else {}).get("width") or 0),
                "height": int((streams[0] if streams else {}).get("height") or 0),
                "size": size,
            }
    except Exception:
        pass
    return {"duration": 0.0, "width": 0, "height": 0, "size": size}


def studio_get_dirs(db_path: Optional[Path] = None) -> Dict[str, Any]:
    ensure_ninesnier_parity_schema(db_path)
    conn = _connect_db(db_path)
    try:
        row = conn.execute("SELECT src_dir, out_dir, params_json FROM studio_settings WHERE id = 1").fetchone()
        params = dict(DEFAULT_STUDIO_MVU_PARAMS)
        if row and row["params_json"]:
            try:
                loaded = json.loads(row["params_json"])
                if isinstance(loaded, dict):
                    params.update(loaded)
            except Exception:
                pass
        default_src = str(paths.DOWNLOADS_DIR)
        default_out = str(paths.DOWNLOADS_DIR / "studio_mvu_out")
        return {
            "ok": True,
            "src": (row["src_dir"] if row and row["src_dir"] else default_src),
            "out": (row["out_dir"] if row and row["out_dir"] else default_out),
            "params": params,
        }
    finally:
        conn.close()


def studio_set_dirs(
    src: Optional[str] = None,
    out: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    ensure_ninesnier_parity_schema(db_path)
    cur = studio_get_dirs(db_path)
    new_src = cur["src"] if src is None else str(src).strip()
    new_out = cur["out"] if out is None else str(out).strip()
    merged_params = dict(cur["params"])
    if isinstance(params, dict):
        merged_params.update(params)
    conn = _connect_db(db_path)
    try:
        conn.execute(
            "UPDATE studio_settings SET src_dir = ?, out_dir = ?, params_json = ? WHERE id = 1",
            (new_src, new_out, json.dumps(merged_params, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "src": new_src, "out": new_out, "params": merged_params}


def studio_list_videos(dir_path: str, probe_meta: Optional[bool] = None) -> List[Dict[str, Any]]:
    """Liệt kê thư mục con và file video trong thư mục Studio (parity studio_list_videos).

    Tự động bỏ qua ffprobe hàng loạt nếu thư mục có > 20 video để tránh nghẽn I/O lúc khởi động UI.
    """
    d = _confine_path(dir_path)
    if d is None or not d.is_dir():
        return []
    children = [c for c in sorted(d.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())) if not c.name.startswith(".")]
    vid_count = sum(1 for c in children if c.is_file() and c.suffix.lower() in STUDIO_VIDEO_EXTS)
    do_probe = (vid_count <= 20) if probe_meta is None else bool(probe_meta)

    entries: List[Dict[str, Any]] = []
    for child in children:
        if child.is_dir():
            entries.append({"name": child.name, "path": str(child), "isDir": True, "size": 0, "duration": 0.0})
        elif child.is_file() and child.suffix.lower() in STUDIO_VIDEO_EXTS:
            meta = _probe_video_meta(str(child)) if do_probe else {"size": child.stat().st_size, "duration": 0.0, "width": 0, "height": 0}
            entries.append(
                {
                    "name": child.name,
                    "path": str(child),
                    "isDir": False,
                    "size": meta["size"],
                    "duration": meta["duration"],
                    "width": meta["width"],
                    "height": meta["height"],
                }
            )
    return entries


def studio_stop() -> Dict[str, Any]:
    """Dừng tiến trình FFmpeg đang chạy trong Video Studio (parity studio_stop)."""
    global _STUDIO_STOP_FLAG, _STUDIO_ACTIVE_PROC
    with _STUDIO_LOCK:
        _STUDIO_STOP_FLAG = True
        proc = _STUDIO_ACTIVE_PROC
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
    return {"ok": True, "stopped": True}


def _run_studio_ffmpeg(cmd: List[str], timeout_sec: int = 900) -> Tuple[int, str]:
    global _STUDIO_ACTIVE_PROC
    with _STUDIO_LOCK:
        if _STUDIO_STOP_FLAG:
            return (-2, "Stopped by user")
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        _STUDIO_ACTIVE_PROC = proc
    try:
        _out, err = proc.communicate(timeout=timeout_sec)
        return (proc.returncode, err or "")
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.communicate(timeout=5)
        except Exception:
            pass
        return (-1, f"FFmpeg timeout ({timeout_sec}s)")
    finally:
        with _STUDIO_LOCK:
            if _STUDIO_ACTIVE_PROC is proc:
                _STUDIO_ACTIVE_PROC = None


def studio_cut_video(
    src_path: str,
    points: List[float],
    keep_source: bool = True,
    out_dir: str = "",
) -> Dict[str, Any]:
    """Cắt 1 video thành nhiều phần theo danh sách điểm cắt giây hoặc tỷ lệ 0..1 (parity studio_cut)."""
    global _STUDIO_STOP_FLAG
    with _STUDIO_LOCK:
        _STUDIO_STOP_FLAG = False

    src = _confine_path(src_path)
    if src is None or not src.is_file():
        return {"ok": False, "error": f"Không tìm thấy video gốc hợp lệ: {src_path}"}
    meta = _probe_video_meta(str(src))
    dur = float(meta["duration"] or 0.0)
    if dur <= 0.2:
        return {"ok": False, "error": "Không đọc được thời lượng video gốc hoặc video rỗng."}

    norm_pts: List[float] = []
    for raw_pt in points or []:
        val = float(raw_pt)
        sec = val * dur if 0.0 < val < 1.0 and all(0.0 < float(x) < 1.0 for x in points) else val
        if 0.15 < sec < (dur - 0.15):
            norm_pts.append(round(sec, 3))
    norm_pts = sorted(set(norm_pts))
    if not norm_pts:
        return {"ok": False, "error": "Danh sách điểm cắt không hợp lệ."}

    dst_folder = _confine_path(out_dir) if out_dir else (src.parent / f"{src.stem}_cut")
    if dst_folder is None:
        return {"ok": False, "error": "Thư mục đích nằm ngoài vùng lưu trữ cho phép."}
    dst_folder.mkdir(parents=True, exist_ok=True)
    ffmpeg = _resolve_media_bin("ffmpeg")
    boundaries = [0.0] + norm_pts + [dur]
    outputs: List[str] = []

    for idx in range(len(boundaries) - 1):
        t0, t1 = boundaries[idx], boundaries[idx + 1]
        if (t1 - t0) < 0.15:
            continue
        out_file = dst_folder / f"{src.stem}_part_{idx + 1:02d}.mp4"
        cmd = [
            ffmpeg,
            "-y",
            "-ss",
            f"{t0:.3f}",
            "-to",
            f"{t1:.3f}",
            "-i",
            str(src),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(out_file),
        ]
        rc, err = _run_studio_ffmpeg(cmd, timeout_sec=600)
        if rc != 0 or not out_file.is_file() or out_file.stat().st_size < 512:
            return {"ok": False, "error": f"Cắt phần {idx + 1} lỗi: {err[-300:]}", "parts": outputs}
        outputs.append(str(out_file))

    if not keep_source and outputs:
        src.unlink(missing_ok=True)

    return {
        "ok": True,
        "name": dst_folder.name,
        "out_dir": str(dst_folder),
        "parts": outputs,
        "part_count": len(outputs),
    }


def build_studio_mvu_ffmpeg_args(
    src_path: str,
    dst_path: str,
    params: Optional[Dict[str, Any]] = None,
    duration_sec: float = 0.0,
) -> List[str]:
    """ Tạo lệnh FFmpeg chuẩn cho Ninesnier v2.0.2 Studio MVU (Make Video Unique + Fit 61s)."""
    cfg = dict(DEFAULT_STUDIO_MVU_PARAMS)
    if isinstance(params, dict):
        cfg.update(params)

    ffmpeg = _resolve_media_bin("ffmpeg")
    scale = max(0.5, min(2.0, float(cfg.get("scale", 1.0) or 1.0)))
    off_x = max(-50.0, min(50.0, float(cfg.get("offX", 0.0) or 0.0)))
    off_y = max(-50.0, min(50.0, float(cfg.get("offY", 0.0) or 0.0)))
    bright = max(-0.5, min(0.5, float(cfg.get("bright", 0.0) or 0.0)))
    sat = max(0.2, min(2.5, float(cfg.get("sat", 1.0) or 1.0)))
    hue = max(-180.0, min(180.0, float(cfg.get("hue", 0.0) or 0.0)))
    noise = max(0, min(30, int(cfg.get("noise", 4) or 0)))
    crf = max(15, min(35, int(cfg.get("crf", 23) or 23)))
    pitch = max(0.7, min(1.3, float(cfg.get("pitch", 1.0) or 1.0)))
    speed = max(0.5, min(2.0, float(cfg.get("speed", 1.0) or 1.0)))
    hflip = bool(cfg.get("hflip", False))
    strip_meta = bool(cfg.get("stripMeta", True))
    mute = bool(cfg.get("mute", False))
    bg_enabled = bool(cfg.get("bgEnabled", True))
    bg_hex = re.sub(r"[^0-9a-fA-F]", "", str(cfg.get("bgColor") or "000000"))[:6] or "000000"
    fit61 = str(cfg.get("fit61") or "off").strip().lower()

    cmd: List[str] = [ffmpeg, "-y"]
    target_dur: Optional[float] = None
    if fit61 == "loop" and 0.5 < duration_sec < 61.0:
        cmd += ["-stream_loop", "-1"]
        target_dur = 61.2
    elif fit61 == "speed" and 20.0 <= duration_sec < 61.0:
        speed = max(0.5, round(duration_sec / 61.2, 4))

    cmd += ["-i", str(src_path)]
    if target_dur is not None:
        cmd += ["-t", f"{target_dur:.2f}"]

    vf_steps: List[str] = []
    if hflip:
        vf_steps.append("hflip")
    if abs(bright) > 1e-4 or abs(sat - 1.0) > 1e-4:
        vf_steps.append(f"eq=brightness={bright:.4f}:saturation={sat:.4f}")
    if abs(hue) > 1e-4:
        vf_steps.append(f"hue=h={hue:.2f}")
    if noise > 0:
        vf_steps.append(f"noise=alls={noise}:allf=t")
    if abs(speed - 1.0) > 1e-4:
        vf_steps.append(f"setpts=PTS/{speed:.4f}")

    if bg_enabled or abs(scale - 1.0) > 1e-4 or abs(off_x) > 1e-4 or abs(off_y) > 1e-4:
        fg_w = max(64, int(round(1080 * scale)) // 2 * 2)
        fg_h = max(64, int(round(1920 * scale)) // 2 * 2)
        ox_px = int(round((off_x / 100.0) * 1080))
        oy_px = int(round((off_y / 100.0) * 1920))
        fg_chain = ",".join(
            vf_steps
            + [f"scale={fg_w}:{fg_h}:force_original_aspect_ratio=decrease,pad={fg_w}:{fg_h}:(ow-iw)/2:(oh-ih)/2:color=0x{bg_hex}"]
        )
        fc = (
            f"color=c=0x{bg_hex}:s=1080x1920[bg];"
            f"[0:v]{fg_chain}[fg];"
            f"[bg][fg]overlay=(W-w)/2+({ox_px}):(H-h)/2+({oy_px}):shortest=1,format=yuv420p[vout]"
        )
        cmd += ["-filter_complex", fc, "-map", "[vout]"]
    else:
        vf_steps.append("format=yuv420p")
        cmd += ["-vf", ",".join(vf_steps), "-map", "0:v:0"]

    if mute:
        cmd += ["-an"]
    else:
        af_steps: List[str] = []
        tempo_total = speed / pitch
        if abs(pitch - 1.0) > 1e-4:
            # Đưa về 48 kHz trước: nguồn 44.1 kHz với asetrate=48000*p sẽ lệch tiếng ~8% và sai cao độ.
            af_steps.append(f"aresample=48000,asetrate=48000*{pitch:.4f},aresample=48000")
        while tempo_total < 0.5:
            af_steps.append("atempo=0.5")
            tempo_total /= 0.5
        while tempo_total > 2.0:
            af_steps.append("atempo=2.0")
            tempo_total /= 2.0
        if abs(tempo_total - 1.0) > 1e-4:
            af_steps.append(f"atempo={tempo_total:.4f}")
        cmd += ["-map", "0:a?"]
        if af_steps:
            cmd += ["-af", ",".join(af_steps)]
        cmd += ["-c:a", "aac", "-b:a", "160k"]

    if strip_meta:
        cmd += ["-map_metadata", "-1", "-map_chapters", "-1"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-movflags", "+faststart", str(dst_path)]
    return cmd


def studio_run_mvu_batch(
    paths_list: List[str],
    out_dir: str,
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Chạy hàng loạt MVU (Make Video Unique) hoặc preset keep_content_antidup 1080p chuẩn cho danh sách video."""
    global _STUDIO_STOP_FLAG
    with _STUDIO_LOCK:
        _STUDIO_STOP_FLAG = False

    if not paths_list:
        return {"ok": False, "error": "Danh sách video đầu vào đang trống."}
    if not out_dir:
        return {"ok": False, "error": "Chưa chọn thư mục đích (outDir)."}
    dst_dir = _confine_path(out_dir)
    if dst_dir is None:
        return {"ok": False, "error": "Thư mục đích nằm ngoài vùng lưu trữ cho phép."}
    dst_dir.mkdir(parents=True, exist_ok=True)

    cfg = dict(DEFAULT_STUDIO_MVU_PARAMS)
    if isinstance(params, dict):
        cfg.update(params)
    studio_set_dirs(out=str(dst_dir), params=cfg)

    use_antidup_preset = str(cfg.get("preset") or "mvu") == "keep_content_antidup"
    keep_source = bool(cfg.get("keepSource", True))
    done_files: List[str] = []
    errors: List[str] = []

    for raw_p in paths_list:
        with _STUDIO_LOCK:
            if _STUDIO_STOP_FLAG:
                break
        src = _confine_path(raw_p)
        if src is None or not src.is_file():
            continue
        if src.parent.resolve() == dst_dir.resolve():
            return {"ok": False, "error": "Thư mục đích phải khác thư mục chứa video gốc."}

        out_path = dst_dir / f"{src.stem}_mvu.mp4"
        if out_path.exists():
            out_path = dst_dir / f"{src.stem}_mvu_{int(time.time())}.mp4"

        if use_antidup_preset:
            try:
                import ssmatool_win_features as _wf_st
                copied = dst_dir / src.name
                _shutil.copy2(str(src), str(copied))
                rendered = _wf_st.ensure_video_antidup_v2(str(copied), channel_id=0)
                if rendered and Path(rendered).is_file():
                    done_files.append(str(rendered))
                    if not keep_source:
                        src.unlink(missing_ok=True)
                    continue
            except Exception as e:
                errors.append(f"{src.name}: {e}")
                continue

        meta = _probe_video_meta(str(src))
        cmd = build_studio_mvu_ffmpeg_args(str(src), str(out_path), cfg, duration_sec=float(meta["duration"] or 0.0))
        rc, err = _run_studio_ffmpeg(cmd, timeout_sec=900)
        if rc == -2 or (rc != 0 and _STUDIO_STOP_FLAG):
            out_path.unlink(missing_ok=True)
            break
        if rc == 0 and out_path.is_file() and out_path.stat().st_size > 1024:
            done_files.append(str(out_path))
            if not keep_source:
                src.unlink(missing_ok=True)
        else:
            errors.append(f"{src.name}: {err[-240:]}")

    return {
        "ok": len(done_files) > 0 or not errors,
        "outputs": done_files,
        "count": len(done_files),
        "stopped": _STUDIO_STOP_FLAG,
        "errors": errors[:10],
    }


# ------------------------------------------------------------------------------
# GETVIDEO v2.0.2: LIST CHANNEL VIDEOS (WITH TAB/OFFSET/LIMIT), DOWNLOAD & CANCEL
# ------------------------------------------------------------------------------
def _build_gv_tab_url(url: str, source: str, tab: str) -> str:
    u = (url or "").strip().rstrip("/")
    t = (tab or "").strip().lower()
    if source == "youtube" and "youtube.com/" in u:
        base_u = re.sub(r"/(shorts|videos|streams|featured)$", "", u)
        if t in ("shorts", "videos", "streams"):
            return f"{base_u}/{t}"
        return f"{base_u}/shorts"
    if source in ("instagram", "facebook") and t in ("reel", "reels"):
        base_u = re.sub(r"/(reels|reel|videos)$", "", u)
        return f"{base_u}/reels"
    return u


def gv_list_channel_videos(
    gv_id: str,
    offset: int = 0,
    limit: int = 30,
    tab: str = "",
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Liệt kê danh sách video trên kênh nguồn trước khi tải (parity getvideo_list_videos v2.0.2)."""
    ensure_ninesnier_parity_schema(db_path)
    conn = _connect_db(db_path)
    try:
        ch = conn.execute("SELECT * FROM gv_channels WHERE id = ?", (str(gv_id),)).fetchone()
        if not ch:
            return {"ok": False, "error": f"Không tìm thấy kênh nguồn {gv_id}", "videos": []}
        ch_dict = dict(ch)
        already = {r[0] for r in conn.execute("SELECT video_id FROM gv_downloaded").fetchall()}
    finally:
        conn.close()

    source = str(ch_dict.get("source") or "tiktok").lower()
    raw_url = str(ch_dict.get("url") or "")
    target_url = _build_gv_tab_url(raw_url, source, tab)
    off = max(0, int(offset or 0))
    lim = max(1, min(100, int(limit or 30)))
    fetch_end = off + lim

    items: List[Dict[str, Any]] = []
    if source == "weibo":
        items = fetch_weibo_channel_videos(raw_url, limit=fetch_end)
    elif source == "bilibili":
        items = fetch_bilibili_channel_videos(raw_url, limit=fetch_end)
    elif source == "douyin":
        items = fetch_douyin_channel_videos(raw_url, limit=fetch_end)
    elif source == "threads":
        items = fetch_threads_channel_videos(raw_url, limit=fetch_end)
    elif source == "instagram":
        items = fetch_instagram_channel_videos(raw_url, limit=fetch_end)
    elif source in ("twitter", "x"):
        items = fetch_x_channel_videos(raw_url, limit=fetch_end)

    if items:
        items = items[off:fetch_end]
    else:
        try:
            ytdlp = multi_downloader._ytdlp_bin()
            cmd = [
                ytdlp,
                "--flat-playlist",
                "--dump-json",
                "--no-warnings",
                "--playlist-start",
                str(off + 1),
                "--playlist-end",
                str(fetch_end),
            ]
            deno_info = ensure_deno_runtime()
            if deno_info.get("installed"):
                cmd += ["--js-runtimes", f"deno:{deno_info['path']}"]
            ck = multi_downloader.cookie_file(source)
            if ck:
                cmd += ["--cookies", str(ck)]
            cmd += ["--", target_url]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            for line in (proc.stdout or "").splitlines():
                if not line.strip().startswith("{"):
                    continue
                try:
                    obj = json.loads(line)
                    vid_id = str(obj.get("id") or "").strip()
                    v_url = str(obj.get("url") or obj.get("webpage_url") or "").strip()
                    if vid_id and not v_url.startswith("http"):
                        if source == "youtube":
                            v_url = f"https://www.youtube.com/shorts/{vid_id}" if tab != "videos" else f"https://www.youtube.com/watch?v={vid_id}"
                        elif source == "tiktok":
                            v_url = f"{raw_url.rstrip('/')}/video/{vid_id}"
                    thumbs = obj.get("thumbnails") or []
                    thumb_url = str(obj.get("thumbnail") or (thumbs[-1].get("url") if thumbs and isinstance(thumbs[-1], dict) else "") or "")
                    if not thumb_url and source == "youtube" and vid_id:
                        thumb_url = f"https://i.ytimg.com/vi/{vid_id}/hqdefault.jpg"
                    if vid_id and v_url:
                        items.append(
                            {
                                "id": vid_id,
                                "title": str(obj.get("title") or vid_id),
                                "url": v_url,
                                "duration": int(obj.get("duration") or 0),
                                "views": int(obj.get("view_count") or 0),
                                "thumbnail": thumb_url,
                            }
                        )
                except Exception:
                    continue
        except Exception as e:
            return {"ok": False, "error": f"Không liệt kê được video ({target_url}): {e}", "videos": []}

    enriched: List[Dict[str, Any]] = []
    for it in items:
        vid_raw = str(it.get("id") or "")
        prefixed = f"{source}_{vid_raw}"
        is_dl = (vid_raw in already) or (prefixed in already)
        enriched.append(
            {
                "id": vid_raw,
                "video_key": prefixed,
                "title": str(it.get("title") or vid_raw),
                "url": str(it.get("url") or ""),
                "duration": int(it.get("duration") or 0),
                "views": int(it.get("views") or 0),
                "thumbnail": str(it.get("thumbnail") or it.get("cover") or ""),
                "direct_mp4": str(it.get("direct_mp4") or ""),
                "downloaded": is_dl,
            }
        )
    return {
        "ok": True,
        "channel_id": str(gv_id),
        "source": source,
        "tab": tab,
        "offset": off,
        "limit": lim,
        "count": len(enriched),
        "videos": enriched,
    }


def gv_cancel_video_download(video_id: str) -> Dict[str, Any]:
    """Đánh dấu hủy tải 1 video trong GetVideo (parity getvideo_cancel_video)."""
    vid = str(video_id or "").strip()
    if vid:
        _GV_CANCELLED_VIDEOS.add(vid)
    return {"ok": True, "video_id": vid, "cancelled": True}


def gv_download_single_video(
    gv_id: str,
    video_id: str,
    video_url: str,
    title: str = "",
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Tải lẻ 1 video được chọn từ trình duyệt kênh GetVideo (parity getvideo_download_video)."""
    ensure_ninesnier_parity_schema(db_path)
    vid_clean = str(video_id or "").strip()
    if vid_clean in _GV_CANCELLED_VIDEOS:
        _GV_CANCELLED_VIDEOS.discard(vid_clean)
        return {"ok": False, "cancelled": True, "video_id": vid_clean, "error": "Đã hủy tải video."}

    conn = _connect_db(db_path)
    try:
        ch = conn.execute("SELECT * FROM gv_channels WHERE id = ?", (str(gv_id),)).fetchone()
        if not ch:
            return {"ok": False, "error": f"Không tìm thấy kênh nguồn {gv_id}"}
        ch_dict = dict(ch)
    finally:
        conn.close()

    source = str(ch_dict.get("source") or "tiktok").lower()
    out_dir = Path(ch_dict.get("pending_dir") or (paths.DOWNLOADS_DIR / f"gv_{source}"))
    out_dir.mkdir(parents=True, exist_ok=True)
    vid_key = vid_clean if vid_clean.startswith(f"{source}_") else f"{source}_{vid_clean}"

    try:
        target_cc = _channel_country(int(ch_dict.get("target_channel_id") or 0), db_path)
        info = multi_downloader.download_ytdlp(video_url, source, out_dir, country=target_cc)
        local_path = str(info.get("file_path") or info.get("path") or "")
        if not local_path or not Path(local_path).is_file():
            return {"ok": False, "video_id": vid_clean, "error": "Không tải được file MP4."}
        if vid_clean in _GV_CANCELLED_VIDEOS:
            _GV_CANCELLED_VIDEOS.discard(vid_clean)
            Path(local_path).unlink(missing_ok=True)
            return {"ok": False, "cancelled": True, "video_id": vid_clean, "error": "Đã hủy sau khi tải."}

        target_cid = int(ch_dict.get("target_channel_id") or 0)
        antidup_ok = False
        try:
            import ssmatool_win_features as _wf_gv1
            local_path = _wf_gv1.ensure_video_antidup_v2(local_path, channel_id=target_cid) or local_path
            antidup_ok = Path(f"{local_path}.antidup_v2").is_file() or Path(f"{local_path}.movie1x1").is_file()
        except Exception:
            pass

        now_ts = int(time.time())
        fsize = Path(local_path).stat().st_size if Path(local_path).is_file() else 0
        final_title = title or str(info.get("title") or vid_clean)
        conn = _connect_db(db_path)
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO gv_downloaded (video_id, channel_id, source, title, url, local_path, downloaded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (vid_key, str(gv_id), source, final_title, video_url, local_path, now_ts),
            )
            conn.execute("UPDATE gv_channels SET fetched = fetched + 1, last_crawl = ? WHERE id = ?", (now_ts, str(gv_id)))
            try:
                conn.execute(
                    """
                    INSERT INTO downloaded_videos (original_url, platform, title, author, duration, file_size, local_path, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'COMPLETED', ?)
                    ON CONFLICT(original_url) DO UPDATE SET
                        local_path=excluded.local_path, file_size=excluded.file_size, status='COMPLETED', created_at=excluded.created_at
                    """,
                    (video_url, source.upper(), final_title, ch_dict.get("name") or source, int(info.get("duration") or 0), fsize, local_path, now_ts),
                )
            except Exception:
                pass
            # Chỉ xếp hàng đăng khi đã render chống trùng xong và chưa có task cho cùng file (tải lại không đăng đúp).
            if target_cid > 0 and antidup_ok:
                try:
                    conn.execute(
                        """
                        INSERT INTO upload_tasks (channel_id, video_path, caption, hashtags, schedule_time, status, created_at)
                        SELECT ?, ?, ?, '#fyp #viral', ?, 'QUEUED', ?
                        WHERE NOT EXISTS (
                            SELECT 1 FROM upload_tasks WHERE channel_id = ? AND video_path = ? AND status != 'CANCELLED'
                        )
                        """,
                        (target_cid, local_path, final_title[:180], now_ts + 900, now_ts, target_cid, local_path),
                    )
                except Exception:
                    pass
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, "video_id": vid_clean, "local_path": local_path, "size": fsize}
    except Exception as e:
        return {"ok": False, "video_id": vid_clean, "error": str(e)}


def gv_download_batch_videos(
    gv_id: str,
    items: List[Any],
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Tải hàng loạt danh sách video đã chọn [(videoId, url), ...] hoặc [{"id":..,"url":..}] (parity getvideo_download_batch)."""
    _GV_CANCELLED_VIDEOS.clear()
    downloaded: List[Dict[str, Any]] = []
    errors: List[str] = []
    cancelled_ids: List[str] = []

    for entry in items or []:
        if isinstance(entry, dict):
            vid = str(entry.get("id") or entry.get("videoId") or "")
            vurl = str(entry.get("url") or "")
            vtitle = str(entry.get("title") or "")
        elif isinstance(entry, (list, tuple)) and len(entry) >= 2:
            vid, vurl = str(entry[0]), str(entry[1])
            vtitle = str(entry[2]) if len(entry) >= 3 else ""
        else:
            continue
        if not vid or not vurl:
            continue
        if vid in _GV_CANCELLED_VIDEOS:
            cancelled_ids.append(vid)
            continue
        res = gv_download_single_video(gv_id, vid, vurl, title=vtitle, db_path=db_path)
        if res.get("ok"):
            downloaded.append(res)
        elif res.get("cancelled"):
            cancelled_ids.append(vid)
        else:
            errors.append(f"{vid}: {res.get('error')}")

    return {
        "ok": len(downloaded) > 0 or not errors,
        "channel_id": str(gv_id),
        "downloaded_count": len(downloaded),
        "downloaded": downloaded,
        "cancelled": cancelled_ids,
        "errors": errors[:10],
    }


# ------------------------------------------------------------------------------
# TIKTOK MODERATION PENALTIES, VIOLATION DETAIL & USERNAME CHECK (v2.0.2)
# ------------------------------------------------------------------------------
def scan_account_moderation_penalties(channel_id: int, db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Quét gậy tài khoản & bài viết qua /api/moderation/penalties và lưu vào bảng account_check + views30_cache (v2.0.2)."""
    ensure_ninesnier_parity_schema(db_path)
    ck_res = _load_channel_cookie_header(channel_id)
    if not ck_res.get("ok"):
        return ck_res
    ch = ck_res["channel"]
    vpn_info = _ensure_channel_vpn(int(channel_id))
    if not vpn_info.get("ok"):
        return vpn_info

    socks_port = int(vpn_info["socks_port"])
    px = f"socks5h://127.0.0.1:{socks_port}"
    sess = cffi_requests.Session(impersonate="chrome120")
    sess.proxies = {"http": px, "https": px}
    sess.headers.update(
        {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Cookie": ch["cookie_header"],
            "Referer": "https://www.tiktok.com/tiktokstudio",
            "Accept": "application/json, text/plain, */*",
        }
    )

    account_penalties: List[Dict[str, Any]] = []
    posts_with_penalties: List[Dict[str, Any]] = []
    views_30d = 0
    raw_status_code = -1

    try:
        for host in ("https://www.tiktok.com", "https://us.tiktok.com"):
            try:
                r = sess.get(f"{host}/api/moderation/penalties?aid=1988&app_language=en", timeout=15)
                if r.status_code == 200 and r.text.strip().startswith("{"):
                    j = r.json()
                    base_resp = j.get("BaseResp") or {}
                    raw_status_code = int(base_resp.get("StatusCode") if base_resp.get("StatusCode") is not None else (j.get("status_code") or 0))
                    data_node = j.get("data") if isinstance(j.get("data"), dict) else j
                    acct_arr = data_node.get("account_penalties") or []
                    post_arr = data_node.get("posts_with_penalties") or data_node.get("post_penalties") or []
                    if isinstance(acct_arr, list):
                        account_penalties = acct_arr
                    if isinstance(post_arr, list):
                        posts_with_penalties = post_arr
                    break
            except Exception:
                continue

        # Quét thêm Studio insights 30-day views cho views30_cache
        for host in ("https://www.tiktok.com", "https://us.tiktok.com"):
            try:
                type_req = urllib.parse.quote(json.dumps([{"insigh_type": "vv_history", "days": 28}]))
                r_ins = sess.get(
                    f"{host}/tiktok/v1/analytics/insights/?aid=1988&type_requests={type_req}&time_offset=25200",
                    timeout=12,
                )
                if r_ins.status_code == 200 and r_ins.text.strip().startswith("{"):
                    ij = r_ins.json()
                    for pt in ((ij.get("vv_history") or ij.get("data", {}).get("vv_history") or [])):
                        if isinstance(pt, dict):
                            views_30d += int(pt.get("value") or 0)
                    break
            except Exception:
                continue
    finally:
        sess.close()

    # Không có phản hồi hợp lệ / cookie hết hạn thì không được ghi "0 vi phạm" (báo sạch giả).
    if raw_status_code != 0:
        return {"ok": False, "channel_id": int(channel_id), "status_code": raw_status_code,
                "error": "Không đọc được dữ liệu gậy từ TikTok (mất mạng hoặc cookie hết hạn)." if raw_status_code == -1
                else f"TikTok từ chối truy vấn gậy (StatusCode={raw_status_code}) — cookie có thể đã hết hạn."}

    now_ts = int(time.time())
    prof_key = f"channel_{int(channel_id)}"
    conn = _connect_db(db_path)
    try:
        conn.execute(
            """
            INSERT INTO account_check (profile_id, violations, posts, checked_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(profile_id) DO UPDATE SET
                violations = excluded.violations,
                posts = excluded.posts,
                checked_at = excluded.checked_at
            """,
            (prof_key, len(account_penalties), len(posts_with_penalties), now_ts),
        )
        if views_30d > 0:
            conn.execute(
                """
                INSERT INTO views30_cache (profile_id, views30, checked_at)
                VALUES (?, ?, ?)
                ON CONFLICT(profile_id) DO UPDATE SET views30 = excluded.views30, checked_at = excluded.checked_at
                """,
                (prof_key, views_30d, now_ts),
            )
        conn.commit()
    finally:
        conn.close()

    if account_penalties or posts_with_penalties:
        notifications_add(
            kind="violation",
            title=f"Phát hiện vi phạm trên kênh @{ch.get('username') or channel_id}",
            body=f"Vi phạm TK: {len(account_penalties)} | Bài viết dính gậy: {len(posts_with_penalties)}",
            profile_id=prof_key,
            dedupe=f"viol_{prof_key}_{len(account_penalties)}_{len(posts_with_penalties)}",
            db_path=db_path,
        )

    return {
        "ok": True,
        "channel_id": int(channel_id),
        "username": ch.get("username") or "",
        "exit_ip": vpn_info.get("exit_ip"),
        "status_code": raw_status_code,
        "account_violations_count": len(account_penalties),
        "post_violations_count": len(posts_with_penalties),
        "account_penalties": account_penalties,
        "posts_with_penalties": posts_with_penalties,
        "views_30d": views_30d,
    }


def get_tiktok_violation_detail(channel_id: int, video_id: str, db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Đọc chi tiết gậy / vi phạm của 1 video cụ thể qua /mod/v1/getPenaltyDetails (parity tt_violation_detail v2.0.2)."""
    ensure_ninesnier_parity_schema(db_path)
    vid = str(video_id or "").strip()
    if not vid:
        return {"ok": False, "error": "Thiếu Mã Video (video_id)."}

    ck_res = _load_channel_cookie_header(channel_id)
    if not ck_res.get("ok"):
        return ck_res
    ch = ck_res["channel"]
    vpn_info = _ensure_channel_vpn(int(channel_id))
    if not vpn_info.get("ok"):
        return vpn_info

    socks_port = int(vpn_info["socks_port"])
    px = f"socks5h://127.0.0.1:{socks_port}"
    sess = cffi_requests.Session(impersonate="chrome120")
    sess.proxies = {"http": px, "https": px}
    sess.headers.update(
        {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Cookie": ch["cookie_header"],
            "Referer": "https://www.tiktok.com/tiktokstudio/content",
            "Accept": "application/json, text/plain, */*",
        }
    )

    detail_payload: Dict[str, Any] = {}
    penalty_id = ""
    reason = ""
    appeal_status = ""
    can_appeal = False
    got_resp = False
    last_err = "Không kết nối được máy chủ TikTok"

    try:
        # Đo thật (11/2026): video sạch → status_code 5 "Invalid parameters"; video dính gậy → status_code 0 kèm
        # appeal_status (+ đôi khi penalties[{date, issuer, penalty_id:{id}, reason_codes}]); không có lý do dạng chữ.
        # Đường /tiktok/v1/mod/v1/... trả 0 "url doesn't match" (đường sai) nên không dùng.
        endpoints = [
            f"https://www.tiktok.com/mod/v1/getPenaltyDetails?vid={vid}&aid=1988&app_language=en",
            f"https://us.tiktok.com/mod/v1/getPenaltyDetails?vid={vid}&aid=1988&app_language=en",
        ]
        for ep in endpoints:
            try:
                r = sess.get(ep, timeout=14)
                if r.status_code == 200 and r.text.strip().startswith("{"):
                    j = r.json()
                    sc = int(j.get("status_code", (j.get("BaseResp") or {}).get("StatusCode")) or 0)
                    if sc == 5:  # không có án phạt cho video này
                        got_resp, detail_payload = True, j
                        break
                    if sc != 0 or j.get("status_msg"):
                        last_err = f"TikTok từ chối ({sc}: {j.get('status_msg') or ''}) — cookie có thể đã hết hạn."
                        continue
                    got_resp, detail_payload = True, j
                    pens = [p for p in (j.get("penalties") or []) if isinstance(p, dict)]
                    top = j.get("top_penalty_details") or {}
                    p0 = pens[0] if pens else {}
                    pid = p0.get("penalty_id")
                    penalty_id = str((pid.get("id") if isinstance(pid, dict) else pid) or "")
                    when = _dt.datetime.fromtimestamp(int(p0["date"]), _dt.timezone.utc).strftime("%d/%m/%Y %H:%M UTC") \
                        if str(p0.get("date") or "").isdigit() else ""
                    reason = "Bị hạn chế (gậy)" + (f" ngày {when}" if when else "") + \
                        (f", issuer={p0.get('issuer')}" if p0.get("issuer") else "") + \
                        (f", reason_codes={','.join(map(str, p0.get('reason_codes') or []))}" if p0.get("reason_codes") else "") + \
                        (f", penalty_type={top.get('penalty_type')}" if top.get("penalty_type") else "")
                    appeal_status = str(j.get("appeal_status") if j.get("appeal_status") is not None else "")
                    can_appeal = appeal_status in ("", "0")
                    break
            except Exception:
                continue
    finally:
        sess.close()

    if not got_resp:  # không ghi "CLEAN" khi chưa đọc được gì
        return {"ok": False, "channel_id": int(channel_id), "video_id": vid, "error": last_err}

    now_ts = int(time.time())
    conn = _connect_db(db_path)
    try:
        conn.execute(
            """
            INSERT INTO manager_penalty (profile_id, item_id, penalty, appeal_status, appeal_reason, scanned_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(profile_id, item_id) DO UPDATE SET
                penalty = excluded.penalty,
                appeal_status = excluded.appeal_status,
                appeal_reason = excluded.appeal_reason,
                scanned_at = excluded.scanned_at
            """,
            (f"channel_{int(channel_id)}", vid, penalty_id or (reason[:60] if reason else "CLEAN"), appeal_status, reason, now_ts),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "channel_id": int(channel_id),
        "username": ch.get("username") or "",
        "video_id": vid,
        "exit_ip": vpn_info.get("exit_ip"),
        "has_violation": bool(penalty_id or reason),
        "penalty_id": penalty_id,
        "reason": reason or "Video không có án phạt / không bị gậy.",
        "appeal_status": appeal_status,
        "can_appeal": can_appeal,
        "raw": detail_payload,
    }


def check_tiktok_username_availability(unique_id: str, channel_id: int = 0) -> Dict[str, Any]:
    """Kiểm tra định dạng & tình trạng còn trống của @unique_id trên TikTok (/api/uniqueid/check/ v2.0.2)."""
    uid = (unique_id or "").strip().lstrip("@")
    if not re.fullmatch(r"[a-zA-Z0-9._]{2,24}", uid) or uid.isdecimal():
        return {
            "ok": False,
            "unique_id": uid,
            "available": False,
            "error": "TikTok ID sai định dạng (2-24 ký tự a-z, 0-9, ., _ và không được chỉ gồm chữ số).",
        }

    sess = cffi_requests.Session(impersonate="chrome120")
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.tiktok.com/setting",
    }
    try:
        if channel_id and int(channel_id) > 0:
            ck_res = _load_channel_cookie_header(int(channel_id))
            vpn_info = _ensure_channel_vpn(int(channel_id))
            if ck_res.get("ok") and vpn_info.get("ok"):
                px = f"socks5h://127.0.0.1:{int(vpn_info['socks_port'])}"
                sess.proxies = {"http": px, "https": px}
                headers["Cookie"] = ck_res["channel"]["cookie_header"]
                r_api = sess.get(
                    f"https://www.tiktok.com/api/uniqueid/check/?aid=1988&unique_id={urllib.parse.quote(uid)}",
                    headers=headers,
                    timeout=12,
                )
                if r_api.status_code == 200 and r_api.text.strip().startswith("{"):
                    j = r_api.json()
                    if "is_valid" in j or j.get("status_code") == 0:
                        avail = bool(j.get("is_valid", j.get("status_code") == 0))
                        return {
                            "ok": True,
                            "unique_id": uid,
                            "available": avail,
                            "recommended": j.get("recommended_unique_ids") or [],
                            "source": "tiktok_uniqueid_api",
                        }

        probe = _probe_tiktok_handle_match(uid)
        exists = bool(probe.get("matched"))
        if not probe.get("checked"):
            return {"ok": False, "unique_id": uid, "available": False, "error": "TikTok không trả lời rõ, hãy thử lại"}
        return {
            "ok": True,
            "unique_id": uid,
            "available": not exists,
            "existing_followers": int(probe.get("followers") or 0) if exists else 0,
            "source": "public_profile_probe",
        }
    except Exception as e:
        return {"ok": False, "unique_id": uid, "available": False, "error": str(e)}
    finally:
        sess.close()


# ------------------------------------------------------------------------------
# HOTMAIL / OUTLOOK MICROSOFT GRAPH OAUTH2 OTP READER & SESSION LOGOUT (v2.0.2)
# ------------------------------------------------------------------------------
def extract_tiktok_otp_from_messages(messages: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Trích xuất mã xác minh TikTok 6 chữ số mới nhất từ danh sách thư Microsoft Graph (/v1.0/me/messages)."""
    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        subj = str(msg.get("subject") or "")
        preview = str(msg.get("bodyPreview") or "")
        sender_obj = ((msg.get("from") or {}).get("emailAddress") or {}) if isinstance(msg.get("from"), dict) else {}
        sender_addr = str(sender_obj.get("address") or "").lower()
        sender_name = str(sender_obj.get("name") or "").lower()
        combined = f"{subj}\n{preview}"
        if "tiktok" not in combined.lower() and "tiktok" not in sender_addr and "tiktok" not in sender_name:
            continue
        m = re.search(r"\b(\d{6})\b", combined)
        if m:
            return {
                "code": m.group(1),
                "subject": subj,
                "from": sender_addr or sender_name,
                "received_at": str(msg.get("receivedDateTime") or ""),
            }
    return None


def save_channel_hotmail_oauth(
    channel_id: int,
    refresh_token: str,
    client_id: str,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Lưu refresh_token & client_id OAuth2 Hotmail/Outlook cho kênh TikTok (v2.0.2)."""
    ensure_ninesnier_parity_schema(db_path)
    conn = _connect_db(db_path)
    try:
        conn.execute(
            "UPDATE channels SET mail_refresh_token = ?, mail_client_id = ? WHERE id = ?",
            ((refresh_token or "").strip(), (client_id or "").strip(), int(channel_id)),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "channel_id": int(channel_id)}


def read_hotmail_graph_tiktok_otp(
    channel_id: int = 0,
    refresh_token: str = "",
    client_id: str = "",
    raw_mail_line: str = "",
    db_path: Optional[Path] = None,
    max_age_sec: int = 900,
) -> Dict[str, Any]:
    """Đọc mã OTP TikTok 6 số qua Microsoft Graph OAuth2 (parity src\\mobile\\mail.rs mobile_read_mail_code v2.0.2).

    Hỗ trợ truyền trực tiếp chuỗi định dạng phổ biến `email|password|refresh_token|client_id`
    hoặc lấy tự động từ cột `mail_refresh_token`, `mail_client_id` của kênh.
    """
    ensure_ninesnier_parity_schema(db_path)
    rt = (refresh_token or "").strip()
    cid_str = (client_id or "").strip()

    if raw_mail_line and "|" in raw_mail_line:
        parts = [p.strip() for p in raw_mail_line.strip().split("|")]
        # Chỉ nhận `email|password|refresh_token|client_id`; dạng 2 phần thường là email|password, không phải token.
        if len(parts) >= 4:
            rt = rt or parts[2]
            cid_str = cid_str or parts[3]

    if (not rt or not cid_str) and channel_id and int(channel_id) > 0:
        conn = _connect_db(db_path)
        try:
            row = conn.execute(
                "SELECT mail_refresh_token, mail_client_id FROM channels WHERE id = ?",
                (int(channel_id),),
            ).fetchone()
            if row:
                rt = rt or str(row["mail_refresh_token"] or "").strip()
                cid_str = cid_str or str(row["mail_client_id"] or "").strip()
        finally:
            conn.close()

    if not rt or not cid_str:
        return {"ok": False, "error": "Thiếu refresh_token hoặc client_id Hotmail/Outlook."}

    sess = cffi_requests.Session(impersonate="chrome120")
    access_token = ""
    last_err = ""
    try:
        token_endpoints = [
            (
                "https://login.microsoftonline.com/consumers/oauth2/v2.0/token",
                {
                    "client_id": cid_str,
                    "grant_type": "refresh_token",
                    "refresh_token": rt,
                    "scope": "https://graph.microsoft.com/.default",
                },
            ),
            (
                "https://login.live.com/oauth20_token.srf",
                {
                    "client_id": cid_str,
                    "grant_type": "refresh_token",
                    "refresh_token": rt,
                },
            ),
        ]
        for tok_url, form_data in token_endpoints:
            try:
                r_tok = sess.post(tok_url, data=form_data, timeout=15)
                if r_tok.status_code == 200 and r_tok.text.strip().startswith("{"):
                    tj = r_tok.json()
                    if tj.get("access_token"):
                        access_token = str(tj["access_token"])
                        break
                last_err = f"HTTP {r_tok.status_code}: {r_tok.text[:180]}"
            except Exception as e:
                last_err = str(e)

        if not access_token:
            return {"ok": False, "error": f"Không đổi được refresh_token Hotmail sang access_token ({last_err})."}
        # Chỉ lưu token đã đổi được, tránh ghi đè token tốt của kênh bằng chuỗi sai.
        if channel_id and int(channel_id) > 0:
            save_channel_hotmail_oauth(int(channel_id), rt, cid_str, db_path=db_path)

        graph_url = (
            "https://graph.microsoft.com/v1.0/me/messages"
            "?$top=15&$orderby=receivedDateTime%20desc&$select=subject,from,receivedDateTime,bodyPreview"
        )
        r_msg = sess.get(graph_url, headers={"Authorization": f"Bearer {access_token}"}, timeout=15)
        if r_msg.status_code != 200:
            return {"ok": False, "error": f"Graph HTTP {r_msg.status_code}: {r_msg.text[:180]}"}
        messages = (r_msg.json().get("value") or []) if r_msg.text.strip().startswith("{") else []
        # receivedDateTime của Graph là ISO UTC dạng ...Z nên so sánh chuỗi được.
        cutoff = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - int(max_age_sec)))
        fresh = [m for m in messages if isinstance(m, dict) and str(m.get("receivedDateTime") or "") >= cutoff]
        hit = extract_tiktok_otp_from_messages(fresh)
        if not hit:
            return {"ok": False, "error": f"Chưa có email OTP TikTok mới (trong {int(max_age_sec) // 60} phút gần nhất).", "checked_messages": len(messages)}
        return {"ok": True, **hit, "checked_messages": len(messages)}
    finally:
        sess.close()


def mobile_logout_channel(channel_id: int, clear_device: bool = False, db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Đăng xuất phiên Mobile của kênh (parity mobile_logout / mobile_clear v2.0.2)."""
    ensure_ninesnier_parity_schema(db_path)
    conn = _connect_db(db_path)
    try:
        row = conn.execute("SELECT mobile_device_json FROM channels WHERE id = ?", (int(channel_id),)).fetchone()
        if not row:
            return {"ok": False, "error": f"Không tìm thấy kênh #{channel_id}"}
        if clear_device:
            conn.execute(
                "UPDATE channels SET mobile_device_json = '', catalog_device_id = '', openudid = '', cdid = '' WHERE id = ?",
                (int(channel_id),),
            )
        elif row["mobile_device_json"]:
            try:
                dev = json.loads(row["mobile_device_json"])
                if isinstance(dev, dict):
                    for k in ("sessionid", "sessionid_ss", "sid_tt", "odin_tt", "mobile_cookie", "logged_in"):
                        dev.pop(k, None)
                    conn.execute(
                        "UPDATE channels SET mobile_device_json = ? WHERE id = ?",
                        (json.dumps(dev, ensure_ascii=False), int(channel_id)),
                    )
            except Exception:
                pass
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "channel_id": int(channel_id), "cleared_device": bool(clear_device)}


def web_logout_channel(channel_id: int, db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Đăng xuất phiên Web TikTok của kênh nhưng giữ nguyên Profile & VPN (parity profile_web_logout v2.0.2)."""
    ensure_ninesnier_parity_schema(db_path)
    conn = _connect_db(db_path)
    removed_files: List[str] = []
    try:
        row = conn.execute("SELECT * FROM channels WHERE id = ?", (int(channel_id),)).fetchone()
        if not row:
            return {"ok": False, "error": f"Không tìm thấy kênh #{channel_id}"}
        ch = dict(row)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(channels)").fetchall()}
        # Cột `cookie` có UNIQUE nên phải đặt NULL (tránh IntegrityError khi logout từ kênh thứ 2); 'expired' = cần đăng nhập lại.
        updates = []
        if "cookie" in cols:
            updates.append("cookie = NULL")
        for c in ("cookie_hash", "cookies", "cookie_json"):
            if c in cols:
                updates.append(f"{c} = ''")
        if "session_state" in cols:
            updates.append("session_state = 'expired'")
        if updates:
            conn.execute(f"UPDATE channels SET {', '.join(updates)} WHERE id = ?", (int(channel_id),))
            conn.commit()
    finally:
        conn.close()

    if db_path is None or Path(db_path).resolve() == Path(PRIMARY_DB).resolve():
        data_ck_dir = getattr(paths, "DATA_COOKIES_PATH", REPO_ROOT / "data" / "Cookies")
        for cand in (
            REPO_ROOT / "bkt_web" / "storage" / "cookies" / f"channel_{int(channel_id)}.json",
            REPO_ROOT / "cookies" / f"channel_{int(channel_id)}.json",
            Path(data_ck_dir) / f"channel_{int(channel_id)}.json",
            REPO_ROOT / "profiles" / f"channel_{int(channel_id)}" / "tiktok_cookies.json",
        ):
            if cand.is_file():
                cand.unlink(missing_ok=True)
                removed_files.append(str(cand))

    return {"ok": True, "channel_id": int(channel_id), "username": ch.get("username") or "", "removed_cookie_files": removed_files}


def assign_proxy_to_channels(
    proxy_url: str,
    channel_ids: List[int],
    exclusive: bool = True,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Gán proxy cho danh sách kênh với chế độ độc quyền 1-1 (parity proxies_assign exclusive=true v2.0.2)."""
    ensure_ninesnier_parity_schema(db_path)
    px = (proxy_url or "").strip()
    cids = [int(x) for x in (channel_ids or []) if int(x) > 0]
    if not cids:
        return {"ok": False, "error": "Chưa chọn kênh cần gán proxy."}
    if exclusive and px and len(cids) > 1:
        return {"ok": False, "error": "Chế độ Proxy độc quyền 1-1 (exclusive) chỉ cho phép gán 1 proxy vào tối đa 1 kênh."}

    conn = _connect_db(db_path)
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(channels)").fetchall()}
        px_col = "proxy" if "proxy" in cols else ("custom_proxy" if "custom_proxy" in cols else "")
        if exclusive and px and px_col:
            other = conn.execute(
                f"SELECT id, username FROM channels WHERE {px_col} = ? AND id NOT IN ({','.join('?' for _ in cids)})",
                [px, *cids],
            ).fetchone()
            if other:
                return {
                    "ok": False,
                    "error": f"Proxy này đang được gán độc quyền cho kênh #{other['id']} (@{other['username']}).",
                }
        for cid in cids:
            if px_col:
                conn.execute(
                    f"UPDATE channels SET {px_col} = ?, proxy_exclusive = ? WHERE id = ?",
                    (px, 1 if exclusive else 0, cid),
                )
            else:
                conn.execute("UPDATE channels SET proxy_exclusive = ? WHERE id = ?", (1 if exclusive else 0, cid))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "proxy": px, "channel_ids": cids, "exclusive": bool(exclusive)}


# ------------------------------------------------------------------------------
# NOTIFICATIONS CENTER (v2.0.2 notifications_list / mark_read / clear)
# ------------------------------------------------------------------------------
def notifications_add(
    kind: str,
    title: str,
    body: str = "",
    profile_id: Optional[str] = None,
    dedupe: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    ensure_ninesnier_parity_schema(db_path)
    now_ts = int(time.time())
    conn = _connect_db(db_path)
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO notifications (kind, title, body, profile_id, dedupe, created_at, read)
            VALUES (?, ?, ?, ?, ?, ?, 0)
            """,
            (str(kind or "info"), str(title or ""), str(body or ""), profile_id, dedupe, now_ts),
        )
        conn.execute(
            "DELETE FROM notifications WHERE id NOT IN (SELECT id FROM notifications ORDER BY id DESC LIMIT 200)"
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


def notifications_list(limit: int = 100, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    ensure_ninesnier_parity_schema(db_path)
    conn = _connect_db(db_path)
    try:
        rows = conn.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (max(1, int(limit)),)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def notifications_mark_read(notif_id: Optional[int] = None, db_path: Optional[Path] = None) -> Dict[str, Any]:
    ensure_ninesnier_parity_schema(db_path)
    conn = _connect_db(db_path)
    try:
        if notif_id is None:
            conn.execute("UPDATE notifications SET read = 1")
        else:
            conn.execute("UPDATE notifications SET read = 1 WHERE id = ?", (int(notif_id),))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


def notifications_clear(db_path: Optional[Path] = None) -> Dict[str, Any]:
    ensure_ninesnier_parity_schema(db_path)
    conn = _connect_db(db_path)
    try:
        conn.execute("DELETE FROM notifications")
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


# ==============================================================================
# NINESNIER v2.0.3 PARITY: TIKTOK STUDIO MUSIC SEARCH & ATTACH + SCHEDULE VALIDATION
# ==============================================================================
import threading

_STUDIO_MUSIC_KV_KEY = "studio_music_config_v203"
_STUDIO_MUSIC_SEQ_LOCK = threading.Lock()
_STUDIO_MUSIC_SEQ_MAP: Dict[str, int] = {}


def _extract_first_url(node: Any) -> str:
    if isinstance(node, str):
        return node.strip()
    if isinstance(node, dict):
        ulist = node.get("url_list") or node.get("urlList") or []
        if isinstance(ulist, list) and ulist:
            return str(ulist[0] or "").strip()
        for k in ("uri", "url"):
            if node.get(k) and str(node.get(k)).startswith("http"):
                return str(node.get(k)).strip()
    return ""


def parse_tiktok_music_search_payload(payload: Dict[str, Any], default_cursor: int = 0) -> Dict[str, Any]:
    """Chuẩn hoá phản hồi từ `https://www.tiktok.com/api/search/music/full/` (parity Ninesnier v2.0.3 `music_search`)."""
    if not isinstance(payload, dict):
        return {"ok": False, "error": "Dữ liệu tìm nhạc bị hỏng, không đọc được"}

    sc = payload.get("status_code")
    if sc is not None and int(sc or 0) != 0:
        msg = payload.get("status_msg") or payload.get("message") or f"status_code={sc}"
        return {"ok": False, "error": f"TikTok từ chối ({sc}: {msg})"}

    raw_list: List[Any] = []
    for key in ("music", "music_info_list", "music_list", "data"):
        cand = payload.get(key)
        if isinstance(cand, list) and cand:
            raw_list = cand
            break
    if not raw_list and isinstance(payload.get("data"), dict):
        dnode = payload["data"]
        for key in ("music", "music_info_list", "music_list"):
            cand = dnode.get(key)
            if isinstance(cand, list) and cand:
                raw_list = cand
                break

    items: List[Dict[str, Any]] = []
    seen_ids = set()
    for entry in raw_list:
        if not isinstance(entry, dict):
            continue
        m = entry.get("music_info") or entry.get("music") or entry
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id_str") or m.get("mid") or m.get("id") or "").strip()
        if not mid or mid in seen_ids:
            continue
        seen_ids.add(mid)
        title = str(m.get("title") or "").strip() or f"Sound #{mid}"
        author = str(m.get("author") or m.get("owner_nickname") or m.get("author_name") or "").strip()
        duration = int(m.get("duration") or (m.get("shoot_duration") or 0) or 0)
        uses = int(m.get("user_count") or entry.get("user_count") or m.get("video_count") or 0)
        cover = (
            _extract_first_url(m.get("cover_medium"))
            or _extract_first_url(m.get("cover_thumb"))
            or _extract_first_url(m.get("cover_large"))
        )
        play = _extract_first_url(m.get("play_url"))
        items.append(
            {
                "id": mid,
                "title": title,
                "author": author,
                "duration": duration,
                "uses": uses,
                "cover": cover,
                "play": play,
                "is_commercial": bool(m.get("is_commerce_music", False)),
            }
        )

    data_dict = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    next_cursor = payload.get("cursor")
    if next_cursor is None:
        next_cursor = data_dict.get("cursor", int(default_cursor) + len(items))
    has_more = payload.get("has_more")
    if has_more is None:
        has_more = data_dict.get("has_more", 0)
    return {
        "ok": True,
        "items": items,
        "cursor": int(next_cursor or 0),
        "has_more": bool(int(has_more)) if isinstance(has_more, (int, float, bool)) else False,
    }


def search_tiktok_music(
    keyword: str,
    channel_id: int = 0,
    cursor: int = 0,
    count: int = 20,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Tìm nhạc thư viện TikTok Studio qua `/api/search/music/full/` bằng Cookie + VPN của kênh (parity v2.0.3 `music_search`)."""
    ensure_ninesnier_parity_schema(db_path)
    kw = (keyword or "").strip()
    if not kw:
        return {"ok": False, "error": "Vui lòng nhập từ khoá âm thanh cần tìm trên TikTok."}

    target_cid = int(channel_id or 0)
    if target_cid <= 0:
        conn = _connect_db(db_path)
        try:
            rows = conn.execute("SELECT id FROM channels ORDER BY id ASC").fetchall()
            for r in rows:
                cand_ck = _load_channel_cookie_header(int(r["id"]))
                if cand_ck.get("ok"):
                    target_cid = int(r["id"])
                    break
        finally:
            conn.close()
    if target_cid <= 0:
        return {"ok": False, "error": "Chưa có cookie TikTok — đăng nhập ít nhất 1 hồ sơ trước khi tìm nhạc."}

    ck_res = _load_channel_cookie_header(target_cid)
    if not ck_res.get("ok"):
        return ck_res
    ch = ck_res["channel"]
    vpn_info = _ensure_channel_vpn(target_cid)
    if not vpn_info.get("ok"):
        return vpn_info

    socks_port = int(vpn_info["socks_port"])
    px = f"socks5h://127.0.0.1:{socks_port}"
    sess = cffi_requests.Session(impersonate="chrome120")
    sess.proxies = {"http": px, "https": px}
    sess.headers.update(
        {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Cookie": ch["cookie_header"],
            "Referer": "https://www.tiktok.com/tiktokstudio/upload",
            "Accept": "application/json, text/plain, */*",
        }
    )

    params = {
        "aid": "1988",
        "app_name": "tiktok_web",
        "device_platform": "web_pc",
        "search_channel": "tiktok_music_create",
        "keyword": kw,
        "cursor": str(max(0, int(cursor or 0))),
        "count": str(max(1, min(int(count or 20), 30))),
    }
    qs = urllib.parse.urlencode(params)
    last_err = ""
    try:
        for host in ("https://www.tiktok.com", "https://us.tiktok.com"):
            try:
                r = sess.get(f"{host}/api/search/music/full/?{qs}", timeout=18)
                if r.status_code != 200:
                    last_err = f"HTTP {r.status_code}"
                    continue
                txt = (r.text or "").strip()
                if not txt.startswith("{"):
                    last_err = "Dữ liệu tìm nhạc bị hỏng, không đọc được"
                    continue
                parsed = parse_tiktok_music_search_payload(r.json(), default_cursor=int(cursor or 0))
                if not parsed.get("ok"):
                    last_err = str(parsed.get("error") or "TikTok từ chối truy vấn tìm nhạc")
                    continue
                return {
                    **parsed,
                    "channel_id": target_cid,
                    "username": ch.get("username") or "",
                    "keyword": kw,
                    "exit_ip": vpn_info.get("exit_ip") or "",
                }
            except Exception as exc:
                last_err = str(exc)
    finally:
        try:
            sess.close()
        except Exception:
            pass
    return {"ok": False, "channel_id": target_cid, "keyword": kw, "error": last_err or "Không kết nối được máy chủ TikTok"}


def get_studio_music_config(db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Đọc cấu hình Gán nhạc tự động cho TikTok Studio Upload (parity Y8 component v2.0.3)."""
    ensure_ninesnier_parity_schema(db_path)
    default_cfg: Dict[str, Any] = {
        "music_enabled": False,
        "music_list": [],
        "music_mode": "random",
        "music_volume": 0,
        "original_volume": 0,
    }
    conn = _connect_db(db_path)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS app_kv (k TEXT PRIMARY KEY, v TEXT)")
        row = conn.execute("SELECT v FROM app_kv WHERE k = ?", (_STUDIO_MUSIC_KV_KEY,)).fetchone()
        if not row or not row["v"]:
            return default_cfg
        saved = json.loads(row["v"])
        if not isinstance(saved, dict):
            return default_cfg
        mode = str(saved.get("music_mode") or "random")
        if mode not in ("random", "fixed", "sequence"):
            mode = "random"
        m_vol = max(-60, min(20, int(float(saved.get("music_volume") or 0))))
        o_vol = max(-60, min(20, int(float(saved.get("original_volume") or 0))))
        mlist = [x for x in (saved.get("music_list") or []) if isinstance(x, dict) and str(x.get("id") or "").strip()]
        return {
            "music_enabled": bool(saved.get("music_enabled", False)),
            "music_list": mlist,
            "music_mode": mode,
            "music_volume": m_vol,
            "original_volume": o_vol,
        }
    except Exception:
        return default_cfg
    finally:
        conn.close()


def save_studio_music_config(config: Dict[str, Any], db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Lưu cấu hình Gán nhạc TikTok Studio (music_enabled, music_list, music_mode, music_volume, original_volume)."""
    ensure_ninesnier_parity_schema(db_path)
    cur = get_studio_music_config(db_path)
    merged = {**cur, **(config or {})}
    mode = str(merged.get("music_mode") or "random")
    if mode not in ("random", "fixed", "sequence"):
        mode = "random"
    clean_list: List[Dict[str, Any]] = []
    seen = set()
    for item in (merged.get("music_list") or []):
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        clean_list.append(
            {
                "id": mid,
                "title": str(item.get("title") or f"Sound #{mid}").strip(),
                "author": str(item.get("author") or "").strip(),
                "duration": int(item.get("duration") or 0),
                "uses": int(item.get("uses") or 0),
                "cover": str(item.get("cover") or "").strip(),
                "play": str(item.get("play") or "").strip(),
                "is_commercial": bool(item.get("is_commercial", False)),
            }
        )
    final_cfg = {
        "music_enabled": bool(merged.get("music_enabled", False)),
        "music_list": clean_list,
        "music_mode": mode,
        "music_volume": max(-60, min(20, int(float(merged.get("music_volume") or 0)))),
        "original_volume": max(-60, min(20, int(float(merged.get("original_volume") or 0)))),
    }
    conn = _connect_db(db_path)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS app_kv (k TEXT PRIMARY KEY, v TEXT)")
        conn.execute(
            "INSERT OR REPLACE INTO app_kv (k, v) VALUES (?, ?)",
            (_STUDIO_MUSIC_KV_KEY, json.dumps(final_cfg, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, **final_cfg}


def pick_studio_music_track(
    config: Optional[Dict[str, Any]] = None,
    db_path: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    """Chọn bài nhạc tiếp theo theo chế độ `random` / `fixed` / `sequence` (parity `pickMusic()` v2.0.3)."""
    # shortcut: bộ đếm `sequence` sống trong RAM tiến trình; khởi động lại thì đếm lại từ bài đầu.
    cfg = config if isinstance(config, dict) else get_studio_music_config(db_path)
    if not cfg.get("music_enabled"):
        return None
    mlist = [m for m in (cfg.get("music_list") or []) if isinstance(m, dict) and str(m.get("id") or "").strip()]
    if not mlist:
        return None
    mode = str(cfg.get("music_mode") or "random")
    if mode == "fixed":
        return dict(mlist[0])
    if mode == "sequence":
        key = ",".join(str(m["id"]) for m in mlist)
        with _STUDIO_MUSIC_SEQ_LOCK:
            idx = _STUDIO_MUSIC_SEQ_MAP.get(key, 0)
            _STUDIO_MUSIC_SEQ_MAP[key] = idx + 1
        return dict(mlist[idx % len(mlist)])
    return dict(random.choice(mlist))


async def apply_music_in_tiktok_studio_page(
    page: Any,
    track: Dict[str, Any],
    music_volume: int = 0,
    original_volume: int = 0,
    log_fn: Optional[Any] = None,
) -> bool:
    """Thực thi quy trình gắn nhạc thư viện trên trình sửa Âm thanh của TikTok Studio Web (parity Upload v8 `applyMusic()` v2.0.3)."""
    mid = str((track or {}).get("id") or "").strip()
    title = str((track or {}).get("title") or "").strip()
    author = str((track or {}).get("author") or "").strip()
    if not mid or not title:
        return False

    def _log(msg: str, level: str = "info") -> None:
        if callable(log_fn):
            try:
                log_fn(msg, level)
            except TypeError:
                log_fn(msg)

    opened = await page.evaluate(
        """() => {
            const b = document.querySelectorAll('.editor-entrance')[1];
            if (!b) return false;
            b.click();
            return true;
        }"""
    )
    if not opened:
        raise RuntimeError("Không thấy nút mở trình sửa Âm thanh của TikTok (.editor-entrance[1])")

    async def _search_kw(kw: str) -> bool:
        handle = await page.wait_for_function(
            """() => [...document.querySelectorAll('input.TextInput__input')].find((i) => {
                const r = i.getBoundingClientRect();
                return r.width > 0 && r.height > 0;
            }) || null""",
            timeout=30000,
        )
        el = handle.as_element()
        if not el:
            return False
        await el.click(click_count=3)
        await page.keyboard.press("Backspace")
        await page.keyboard.type(kw, delay=30)
        await page.keyboard.press("Enter")
        try:
            await page.wait_for_selector(f'[role=listitem][data-item-id="{mid}"]', timeout=15000)
            return True
        except Exception:
            return False

    first_kw = f"{title} {author}".strip()
    found = await _search_kw(first_kw)
    if not found and author:
        found = await _search_kw(title)
    if not found:
        raise RuntimeError(f'TikTok không trả bài nhạc "{title}" (id {mid}) khi tìm')

    await page.evaluate(
        """(id) => {
            const it = document.querySelector('[role=listitem][data-item-id="' + id + '"]');
            const bs = it ? [...it.querySelectorAll('button')] : [];
            if (bs.length) bs[bs.length - 1].click();
        }""",
        mid,
    )
    await page.wait_for_selector(".AudioClip__root", timeout=30000)
    await page.wait_for_timeout(800)

    async def _set_db(db_val: int) -> None:
        inp = await page.query_selector(".PropSettingInput__input")
        if not inp:
            raise RuntimeError("Không thấy ô âm lượng (.PropSettingInput__input) của trình sửa TikTok")
        await inp.click(click_count=3)
        await page.keyboard.type(str(int(db_val)))
        await page.keyboard.press("Enter")
        await page.wait_for_timeout(500)

    if int(music_volume or 0) != 0:
        await _set_db(int(music_volume))
    if int(original_volume or 0) != 0:
        vc = await page.query_selector(".VideoClip__root")
        if not vc:
            raise RuntimeError("Không thấy clip video (.VideoClip__root) trong trình sửa TikTok")
        await vc.click()
        await page.wait_for_timeout(1000)
        await _set_db(int(original_volume))

    saved = await page.evaluate(
        """() => {
            const b = [...document.querySelectorAll('button.Button__root--type-primary')].find((x) => {
                const r = x.getBoundingClientRect();
                return r.width > 0 && r.y < 90;
            });
            if (!b) return false;
            b.click();
            return true;
        }"""
    )
    if not saved:
        raise RuntimeError("Không thấy nút Lưu của trình sửa TikTok")
    await page.wait_for_function("() => !document.querySelector('.VideoClip__root')", timeout=60000)
    await page.wait_for_timeout(1500)
    _log(f"♪ Đã gắn nhạc: {title} — {author} (nhạc {music_volume}dB, gốc {original_volume}dB)", "info")
    return True


async def click_tiktok_studio_post_button_inpage(page: Any) -> bool:
    """Click nút Post/Schedule đang hiển thị & bật bằng dispatch trong trang (bản vá chống treo nút v2.0.3)."""
    try:
        return bool(
            await page.evaluate(
                """() => {
                    const btns = [...document.querySelectorAll('button[data-e2e="post_video_button"]')].filter(
                        (b) => b.offsetParent !== null && b.getAttribute('data-disabled') !== 'true' && !b.disabled
                    );
                    const b = btns[btns.length - 1];
                    if (!b) return false;
                    b.click();
                    return true;
                }"""
            )
        )
    except Exception:
        return False


def validate_tiktok_schedule_slot(
    schedule_ts: int,
    channel_id: int = 0,
    now_ts: Optional[int] = None,
    min_lead_sec: int = 15 * 60,
    max_horizon_sec: int = 10 * 86400,
    min_gap_sec: int = 15 * 60,
    existing_timestamps: Optional[List[int]] = None,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Kiểm tra mốc hẹn giờ TikTok Studio theo chuẩn Ninesnier v2.0.3 (khung 15 phút–10 ngày & cách lịch đã có ≥15 phút)."""
    now = int(now_ts if now_ts is not None else time.time())
    ts = int(schedule_ts or 0)
    if ts <= 0:
        return {"ok": False, "error": "Chưa đặt mốc ngày giờ lên lịch."}
    if ts < now + int(min_lead_sec):
        return {
            "ok": False,
            "code": "TOO_SOON",
            "error": "Ngoài khung 15 phút–10 ngày: lịch hẹn phải cách thời điểm hiện tại ít nhất 15 phút.",
        }
    if ts > now + int(max_horizon_sec):
        return {
            "ok": False,
            "code": "TOO_FAR",
            "error": "Ngoài khung 15 phút–10 ngày: TikTok Studio chỉ cho phép đặt lịch tối đa trước 10 ngày.",
        }

    booked: List[int] = [int(x) for x in (existing_timestamps or []) if int(x or 0) > 0]
    if int(channel_id or 0) > 0:
        try:
            conn = _connect_db(db_path)
            try:
                tbl = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='upload_tasks'"
                ).fetchone()
                if tbl:
                    rows = conn.execute(
                        """
                        SELECT schedule_time FROM upload_tasks
                        WHERE channel_id = ? AND status NOT IN ('CANCELLED', 'ERROR')
                          AND COALESCE(schedule_time, 0) > ?
                        """,
                        # Gồm cả bài SUCCESS đã hẹn giờ trên TikTok mà chưa tới giờ lên.
                        (int(channel_id), now - int(min_gap_sec)),
                    ).fetchall()
                    booked.extend(int(r[0]) for r in rows if int(r[0] or 0) > 0)
            finally:
                conn.close()
        except Exception:
            pass

    for b_ts in booked:
        if abs(ts - b_ts) < int(min_gap_sec):
            return {
                "ok": False,
                "code": "TOO_CLOSE",
                "conflict_ts": b_ts,
                "error": "Quá gần lịch đã có (cần cách ≥15 phút)",
            }
    return {"ok": True, "schedule_ts": ts, "min_ts": now + int(min_lead_sec), "max_ts": now + int(max_horizon_sec)}


def batch_session_logout_channels(
    channel_ids: List[int],
    mode: str = "both",
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Đăng xuất hàng loạt phiên Mobile / Web cho danh sách kênh đã chọn (parity menu hàng loạt v2.0.3)."""
    cids = [int(x) for x in (channel_ids or []) if int(x or 0) > 0]
    if not cids:
        return {"ok": False, "error": "Chưa chọn hồ sơ nào để đăng xuất."}
    m = str(mode or "both").lower()
    results: List[Dict[str, Any]] = []
    ok_cnt = 0
    for cid in cids:
        r_mob = mobile_logout_channel(cid, clear_device=False, db_path=db_path) if m in ("mobile", "both") else {"ok": True}
        r_web = web_logout_channel(cid, db_path=db_path) if m in ("web", "both") else {"ok": True}
        is_ok = bool(r_mob.get("ok")) and bool(r_web.get("ok"))
        if is_ok:
            ok_cnt += 1
        results.append({"channel_id": cid, "ok": is_ok, "mobile": r_mob, "web": r_web})
    return {"ok": True, "mode": m, "total": len(cids), "succeeded": ok_cnt, "results": results}
