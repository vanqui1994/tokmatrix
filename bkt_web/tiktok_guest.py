"""Danh sách video công khai của một tài khoản TikTok, đọc như khách (guest).

Không cookie, không đăng nhập, không VPN: Chrome mở `tiktok.com/@user`,
để chính JS của TikTok ký và gọi `api/post/item_list`, rồi cuộn trang để lấy
các trang tiếp theo. Request HTTP trần (curl) không dùng được: sau lượt đầu
TikTok trả trang WAF "Please wait…" thay cho HTML có dữ liệu. Chrome headless
cũng chỉ được vài lượt rồi item_list trả HTTP 200 body rỗng (10/2026), nên mặc
định mở Chrome có cửa sổ (đặt ngoài màn hình) khi có màn hình; VPS không có
DISPLAY hoặc TOKMATRIX_GUEST_HEADLESS=1 thì chạy headless.

Mỗi item chứa `penaltyContext`, `CategoryType`, `diversificationId`
(xem `tiktok_metadata`). Hàm chỉ đọc, không ghi DB.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys

USERNAME = re.compile(r"^[A-Za-z0-9._]{2,24}$")
GUEST_SLOTS = asyncio.Semaphore(int(os.environ.get("TOKMATRIX_GUEST_SCAN_SLOTS", "2") or 2))


class GuestScanError(RuntimeError):
    pass


class GuestBlocked(GuestScanError):
    """item_list chỉ trả body rỗng: TikTok chặn mềm khách từ IP này (thử lại qua VPN của kênh)."""


def clean_username(value: str) -> str:
    name = (value or "").strip()
    match = re.search(r"tiktok\.com/@([^/?#]+)", name)
    if match:
        name = match.group(1)
    name = name.lstrip("@")
    if not USERNAME.match(name):
        raise GuestScanError("Username TikTok không hợp lệ")
    return name


def _headless() -> bool:
    forced = os.environ.get("TOKMATRIX_GUEST_HEADLESS", "").strip()
    if forced in ("0", "1"):
        return forced == "1"
    return sys.platform.startswith("linux") and not os.environ.get("DISPLAY")


def _chrome_path() -> str:
    try:
        from bkt_web import vpn_manager
        exe = getattr(vpn_manager, "CHROME_EXEC_PATH", "")
    except Exception:
        exe = ""
    return exe if exe and os.path.exists(exe) else ""


_VIDEO_ID_RE = re.compile(r"/video/([0-9]{17,22})")


def snowflake_create_time(video_id: str) -> int:
    """Tách mốc Unix create_time từ 32 bit cao của TikTok Snowflake video_id."""
    s = str(video_id or "").strip()
    if not s.isdigit():
        return 0
    ts = int(s) >> 32
    return ts if 1500000000 < ts < 2500000000 else 0


def _db_known_video_ids(username: str) -> list[str]:
    """Lấy thêm video_id đã biết của kênh trong DB (channel_videos ∪ used_video_ledger) để không sót bài."""
    try:
        import sqlite3
        from bkt_web import paths
        if not getattr(paths, "DB_PATH", None) or not os.path.exists(paths.DB_PATH):
            return []
        conn = sqlite3.connect(paths.DB_PATH, timeout=5.0)
        try:
            seen: list[str] = []
            seen_set: set[str] = set()
            for sql in (
                "SELECT v.video_id FROM channel_videos v "
                "JOIN channels c ON c.id = v.channel_id "
                "WHERE lower(c.username) = lower(?) ORDER BY v.create_time DESC LIMIT 150",
                "SELECT l.published_video_id FROM used_video_ledger l "
                "JOIN channels c ON c.id = l.channel_id "
                "WHERE lower(c.username) = lower(?) AND COALESCE(l.published_video_id, '') != '' "
                "ORDER BY l.created_at DESC LIMIT 150",
            ):
                try:
                    rows = conn.execute(sql, (username,)).fetchall()
                except Exception:
                    rows = []
                for r in rows:
                    vid = str(r[0] or "").strip() if r else ""
                    if vid.isdigit() and vid not in seen_set:
                        seen_set.add(vid)
                        seen.append(vid)
            return seen
        finally:
            conn.close()
    except Exception:
        return []


def fetch_embed_items(username: str, max_items: int = 60, socks_port: int | None = None) -> dict | None:
    """Lấy danh sách itemStruct đầy đủ (CategoryType, diversificationId, penaltyContext, indexEnabled, stats)
    qua trang embed công khai + m.tiktok.com/v/<id>.html bằng curl_cffi (~1-3 giây, không cần mở Chrome).
    Trả None nếu không lấy được để fallback sang Chrome."""
    from concurrent.futures import ThreadPoolExecutor
    from curl_cffi import requests as cffi_requests
    from bkt_web import tiktok_metadata

    username = clean_username(username)
    max_items = max(1, min(int(max_items or 60), 500))
    proxies = None
    if socks_port:
        proxy_url = f"socks5h://127.0.0.1:{int(socks_port)}"
        proxies = {"http": proxy_url, "https": proxy_url}

    video_ids: list[str] = []
    embed_video_map: dict[str, dict] = {}
    embed_author_stats: dict = {}
    dec = json.JSONDecoder()
    for imp in ("chrome110", "safari15_5", "chrome107", "chrome120"):
        try:
            resp = cffi_requests.get(
                f"https://www.tiktok.com/embed/@{username}",
                impersonate=imp,
                proxies=proxies,
                timeout=12,
                allow_redirects=True,
            )
            if resp.status_code == 200 and resp.text and "Access Denied" not in resp.text[:300]:
                for vid in _VIDEO_ID_RE.findall(resp.text):
                    if vid not in video_ids:
                        video_ids.append(vid)
                idx_src = resp.text.find('"source":{"url"')
                if idx_src >= 0:
                    obj_src, _ = dec.raw_decode(resp.text, idx_src + len('"source":'))
                    for rk, rv in (obj_src.get("data") or {}).items():
                        if rk.startswith("/embed/@") and isinstance(rv, dict):
                            uinfo = rv.get("userInfo") or {}
                            if uinfo:
                                embed_author_stats = {
                                    "followerCount": int(uinfo.get("followerCount") or 0),
                                    "heartCount": int(uinfo.get("heartCount") or 0),
                                    "followingCount": int(uinfo.get("followingCount") or 0),
                                }
                            for v_it in (rv.get("videoList") or []):
                                if isinstance(v_it, dict) and v_it.get("id"):
                                    v_id_s = str(v_it["id"])
                                    embed_video_map[v_id_s] = v_it
                                    if v_id_s not in video_ids:
                                        video_ids.append(v_id_s)
                if video_ids:
                    break
        except Exception:
            continue

    known_db_ids = set(_db_known_video_ids(username))
    for vid in known_db_ids:
        if vid not in video_ids:
            video_ids.append(vid)

    if not video_ids:
        return None

    target_ids = video_ids[:max_items]

    def _fetch_one(vid: str) -> dict | None:
        for imp in ("chrome110", "safari15_5", "chrome120"):
            for url in (
                f"https://m.tiktok.com/v/{vid}.html",
                f"https://www.tiktok.com/@{username}/video/{vid}",
            ):
                try:
                    r = cffi_requests.get(
                        url,
                        impersonate=imp,
                        proxies=proxies,
                        timeout=10,
                        allow_redirects=True,
                    )
                    if r.status_code != 200 or not r.text or "Access Denied" in r.text[:300]:
                        continue
                    extracted = tiktok_metadata.extract_items(r.text)
                    if extracted and isinstance(extracted[0], dict):
                        return extracted[0]
                except Exception:
                    continue
            try:
                r2 = cffi_requests.get(
                    f"https://www.tiktok.com/embed/v2/{vid}",
                    impersonate=imp,
                    proxies=proxies,
                    timeout=10,
                    allow_redirects=True,
                )
                if r2.status_code == 200 and r2.text and '"source":{"url"' in r2.text:
                    idx2 = r2.text.find('"source":{"url"')
                    obj2, _ = dec.raw_decode(r2.text, idx2 + len('"source":'))
                    for rk2, rv2 in (obj2.get("data") or {}).items():
                        if rk2.startswith("/embed/v2/") and isinstance(rv2, dict):
                            vdata = rv2.get("videoData") or rv2
                            i_inf = vdata.get("itemInfos") or {}
                            a_inf = vdata.get("authorInfos") or {}
                            a_st = vdata.get("authorStats") or embed_author_stats
                            if i_inf.get("id"):
                                covers = i_inf.get("covers") or []
                                return {
                                    "id": str(i_inf.get("id")),
                                    "desc": str(i_inf.get("text") or ""),
                                    "createTime": int(i_inf.get("createTime") or 0),
                                    "video": {
                                        "cover": covers[0] if covers else "",
                                        "duration": int(((i_inf.get("video") or {}).get("videoMeta") or {}).get("duration") or 0),
                                    },
                                    "author": {
                                        "uniqueId": str(a_inf.get("uniqueId") or username),
                                        "nickname": str(a_inf.get("nickName") or username),
                                        "id": str(a_inf.get("userId") or ""),
                                        "secUid": str(a_inf.get("secUid") or ""),
                                    },
                                    "stats": {
                                        "playCount": int(i_inf.get("playCount") or 0),
                                        "diggCount": int(i_inf.get("diggCount") or 0),
                                        "commentCount": int(i_inf.get("commentCount") or 0),
                                        "shareCount": int(i_inf.get("shareCount") or 0),
                                    },
                                    "authorStats": a_st,
                                    "locationCreated": str(i_inf.get("locationCreated") or ""),
                                }
            except Exception:
                continue
        if vid in embed_video_map:
            ev = embed_video_map[vid]
            return {
                "id": str(ev.get("id") or vid),
                "desc": str(ev.get("desc") or ""),
                "createTime": int(ev.get("createTime") or 0),
                "video": {
                    "cover": str(ev.get("coverUrl") or ev.get("originCoverUrl") or ""),
                    "duration": int((ev.get("videoMeta") or {}).get("duration") or 0),
                },
                "author": {"uniqueId": username, "nickname": username},
                "stats": {
                    "playCount": int(ev.get("playCount") or 0),
                    "diggCount": 0,
                    "commentCount": 0,
                    "shareCount": 0,
                },
                "authorStats": embed_author_stats,
            }
        return None

    items: list[dict] = []
    seen: set[str] = set()
    workers = min(6, len(target_ids))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for item in pool.map(_fetch_one, target_ids):
            if not isinstance(item, dict):
                continue
            vid = str(item.get("id") or "")
            author = ((item.get("author") or {}).get("uniqueId") or "").lower()
            if vid and vid not in seen and (not author or author == username.lower() or vid in known_db_ids):
                seen.add(vid)
                items.append(item)

    if not items:
        return None
    return {
        "username": username,
        "items": items[:max_items],
        "pages": 1,
        "has_more": len(video_ids) > len(target_ids),
    }


def fetch_public_views_30d(
    username: str,
    known_ids=(),
    now_ts: int | None = None,
    socks_port: int | None = None,
    max_workers: int = 8,
    session=None,
) -> dict | None:
    """Quét tổng lượt xem trong 30 ngày gần nhất ở chế độ khách 0-cookie.

    Stage 1: `embed/@username` (1 request) lấy ~10 video mới nhất kèm playCount.
    Stage 2: Với các video_id còn lại trong 30 ngày từ DB (`known_ids`), tải trang
    `/@username/video/<id>` để cập nhật playCount thực tế.
    """
    import time as _time
    from concurrent.futures import ThreadPoolExecutor
    from curl_cffi import requests as cffi_requests
    from bkt_web import tiktok_metadata

    username = clean_username(username)
    ref_now = int(now_ts if now_ts is not None else _time.time())
    cutoff_30d = ref_now - 30 * 86400
    proxies = None
    if socks_port:
        proxy_url = f"socks5h://127.0.0.1:{int(socks_port)}"
        proxies = {"http": proxy_url, "https": proxy_url}

    http_get = session.get if session is not None else cffi_requests.get
    embed_ok = False
    items_by_id: dict[str, dict] = {}
    extra_ids: list[str] = []
    dec = json.JSONDecoder()

    for imp in ("chrome110", "chrome120", "safari15_5"):
        try:
            kw = {"proxies": proxies, "timeout": 12, "allow_redirects": True}
            if session is None:
                kw["impersonate"] = imp
            resp = http_get(f"https://www.tiktok.com/embed/@{username}", **kw)
            if resp.status_code != 200 or not resp.text or "Access Denied" in resp.text[:300]:
                continue
            embed_ok = True
            for vid in _VIDEO_ID_RE.findall(resp.text):
                if vid not in extra_ids:
                    extra_ids.append(vid)
            idx_src = resp.text.find('"source":{"url"')
            if idx_src >= 0:
                obj_src, _ = dec.raw_decode(resp.text, idx_src + len('"source":'))
                for rk, rv in (obj_src.get("data") or {}).items():
                    if rk.startswith("/embed/@") and isinstance(rv, dict):
                        for ev in (rv.get("videoList") or []):
                            if not isinstance(ev, dict) or not ev.get("id"):
                                continue
                            vid = str(ev["id"]).strip()
                            if not vid.isdigit():
                                continue
                            ct = int(ev.get("createTime") or snowflake_create_time(vid))
                            if ct > 0 and ct < cutoff_30d:
                                continue
                            items_by_id[vid] = {
                                "video_id": vid,
                                "desc": str(ev.get("desc") or ""),
                                "cover_url": str(ev.get("coverUrl") or ev.get("originCoverUrl") or ""),
                                "duration": int((ev.get("videoMeta") or {}).get("duration") or 0),
                                "create_time": ct,
                                "view_count": int(ev.get("playCount") or 0),
                                "like_count": int(ev.get("diggCount") or 0),
                                "comment_count": int(ev.get("commentCount") or 0),
                                "share_count": int(ev.get("shareCount") or 0),
                                "video_url": f"https://www.tiktok.com/@{username}/video/{vid}",
                            }
            break
        except Exception:
            continue

    pending_ids: list[str] = []
    seen_pending: set[str] = set()
    for raw_id in (*extra_ids, *(known_ids or ())):
        vid = str(raw_id or "").strip()
        if not vid.isdigit() or vid in items_by_id or vid in seen_pending:
            continue
        sf_ts = snowflake_create_time(vid)
        if sf_ts > 0 and sf_ts < cutoff_30d:
            continue
        seen_pending.add(vid)
        pending_ids.append(vid)

    def _fetch_vid(vid: str) -> dict | None:
        for imp in ("chrome131", "chrome110"):
            try:
                kw = {"proxies": proxies, "timeout": 10, "allow_redirects": True}
                if session is None:
                    kw["impersonate"] = imp
                r = http_get(f"https://www.tiktok.com/@{username}/video/{vid}", **kw)
                if r.status_code != 200 or not r.text or "Access Denied" in r.text[:300]:
                    continue
                extracted = tiktok_metadata.extract_items(r.text)
                if not extracted or not isinstance(extracted[0], dict):
                    return None
                it = extracted[0]
                st = it.get("stats") or {}
                ct = int(it.get("createTime") or snowflake_create_time(vid))
                if ct > 0 and ct < cutoff_30d:
                    return None
                vid_info = it.get("video") or {}
                return {
                    "video_id": str(it.get("id") or vid),
                    "desc": str(it.get("desc") or ""),
                    "cover_url": str(vid_info.get("cover") or vid_info.get("originCover") or ""),
                    "duration": int(vid_info.get("duration") or 0),
                    "create_time": ct,
                    "view_count": int(st.get("playCount") or 0),
                    "like_count": int(st.get("diggCount") or 0),
                    "comment_count": int(st.get("commentCount") or 0),
                    "share_count": int(st.get("shareCount") or 0),
                    "video_url": f"https://www.tiktok.com/@{username}/video/{vid}",
                }
            except Exception:
                continue
        return None

    if pending_ids:
        workers = max(1, min(int(max_workers or 8), len(pending_ids)))
        if workers == 1 or session is not None:
            fetched_iter = (_fetch_vid(v) for v in pending_ids)
            for item in fetched_iter:
                if item:
                    items_by_id[item["video_id"]] = item
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for item in pool.map(_fetch_vid, pending_ids):
                    if item:
                        items_by_id[item["video_id"]] = item

    if not embed_ok and not items_by_id:
        return None
    items_30d = sorted(items_by_id.values(), key=lambda x: int(x.get("create_time") or 0), reverse=True)
    return {
        "username": username,
        "views_30d": sum(int(x.get("view_count") or 0) for x in items_30d),
        "videos_30d": len(items_30d),
        "items": items_30d,
    }


async def fetch_guest_items(username: str, max_items: int = 60, timeout: float = 90.0,
                            socks_port: int | None = None) -> dict:
    """Trả {username, items, pages, has_more}; GuestBlocked / GuestScanError nếu TikTok không trả item_list.

    `socks_port`: đi qua tunnel SOCKS (VPN của kênh) thay vì IP máy; vẫn không cookie.
    """
    from playwright.async_api import async_playwright

    username = clean_username(username)
    max_items = max(1, min(int(max_items or 60), 500))

    # Ưu tiên lấy nhanh qua trang embed + m.tiktok.com/v/<id>.html (1-3s, không tốn RAM mở Chrome, không bị chặn item_list rỗng)
    try:
        fast_res = await asyncio.to_thread(fetch_embed_items, username, max_items, socks_port)
        if fast_res and fast_res.get("items"):
            return fast_res
    except Exception:
        pass

    pages: list[dict] = []
    errors: list[str] = []
    empty = 0
    arrived = asyncio.Event()

    async def run():
        headless = _headless()
        args = ["--disable-blink-features=AutomationControlled", "--no-sandbox"]
        if not headless:
            args += ["--window-position=-2400,-2400", "--window-size=1280,900"]
        launch = {"headless": headless, "args": args}
        if socks_port:
            launch["proxy"] = {"server": f"socks5://127.0.0.1:{int(socks_port)}"}
        exe = _chrome_path()
        if exe:
            launch["executable_path"] = exe
        async with async_playwright() as p:
            browser = await p.chromium.launch(**launch)
            try:
                context = await browser.new_context(locale="en-US", viewport={"width": 1280, "height": 900})
                page = await context.new_page()

                async def on_response(response):
                    if "api/post/item_list" not in response.url:
                        return
                    nonlocal empty
                    try:
                        body = await response.body()
                        if not body:
                            empty += 1
                            errors.append(f"HTTP {response.status}: body rỗng (TikTok chặn mềm khách)")
                            arrived.set()
                            return
                        data = json.loads(body)
                    except Exception as exc:
                        errors.append(f"HTTP {response.status}: {str(exc)[:80]}")
                        arrived.set()
                        return
                    if isinstance(data, dict) and isinstance(data.get("itemList"), list):
                        pages.append(data)
                    else:
                        errors.append(f"HTTP {response.status}: phản hồi không có itemList")
                    arrived.set()

                page.on("response", on_response)
                try:
                    await page.goto(f"https://www.tiktok.com/@{username}", wait_until="domcontentloaded", timeout=40000)
                except Exception as exc:
                    errors.append(f"Không mở được trang: {str(exc)[:120]}")
                try:
                    await asyncio.wait_for(arrived.wait(), 20)
                except asyncio.TimeoutError:
                    return
                idle = 0
                while idle < 2 and sum(len(pg["itemList"]) for pg in pages) < max_items:
                    if pages and not pages[-1].get("hasMore"):
                        break
                    before = len(pages)
                    await page.mouse.wheel(0, 6000)
                    await page.wait_for_timeout(2500)
                    idle = idle + 1 if len(pages) == before else 0
            except Exception as exc:  # cửa sổ bị đóng / Chrome thoát: giữ các trang đã nhận
                errors.append(f"Chrome dừng giữa chừng: {str(exc)[:120]}")
            finally:
                try:
                    await browser.close()
                except Exception:
                    pass

    async with GUEST_SLOTS:
        try:
            await asyncio.wait_for(run(), timeout)
        except asyncio.TimeoutError:
            errors.append("Hết giờ chờ")
    if not pages and empty and empty == len(errors):
        raise GuestBlocked(f"TikTok chặn mềm khách ({empty} lần item_list body rỗng)")
    if not pages:
        raise GuestScanError("TikTok không trả danh sách video cho khách"
                             + (f" ({'; '.join(errors[:3])})" if errors else " (có thể bị captcha hoặc kênh riêng tư)"))
    seen, items = set(), []
    for data in pages:
        for item in data["itemList"]:
            vid = str(item.get("id") or "")
            author = ((item.get("author") or {}).get("uniqueId") or "").lower()
            if vid and vid not in seen and (not author or author == username.lower()):
                seen.add(vid)
                items.append(item)
    return {"username": username, "items": items[:max_items], "pages": len(pages),
            "has_more": bool(pages[-1].get("hasMore"))}
