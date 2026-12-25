"""Số liệu tổng: bảng điều khiển, thống kê tài khoản, lịch sử doanh thu/follower theo kênh."""

from __future__ import annotations

import asyncio
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Optional
from contextlib import asynccontextmanager, closing
from fastapi import APIRouter, BackgroundTasks, Body, HTTPException, Query
from pydantic import BaseModel, StrictBool, StrictInt
try:
    from bkt_web.db_utils import connect_db
except ImportError:
    from db_utils import connect_db

try:
    from bkt_web import paths
except ImportError:
    import paths

router = APIRouter()


@asynccontextmanager
async def channel_tiktok_session(ch_id: int, edit_profile: bool = False):
    """Cookie + cổng SOCKS của tunnel RIÊNG của kênh (khoá = id kênh, như lúc quét/đăng bài).

    Không dựng tunnel thứ hai cùng config: hai wireproxy cùng key/server cho một kênh làm phiên đăng bài đang chạy
    chập chờn. Tunnel đang có thì dùng lại và không tắt; tunnel mở mới thì để reaper tự tắt sau
    TOKMATRIX_CHANNEL_PROXY_IDLE_TTL (một lượt đăng bài dùng lại nó sẽ bỏ hạn này).
    """
    from bkt_web.security import SecretStore

    conn = connect_db(paths.DB_PATH)
    try:
        channel = conn.execute("SELECT * FROM channels WHERE id=?", (ch_id,)).fetchone()
        names = [d[0] for d in conn.execute("SELECT * FROM channels LIMIT 0").description]
    finally:
        conn.close()
    if not channel:
        raise HTTPException(status_code=404, detail="Không tìm thấy kênh")
    row = dict(zip(names, channel))
    if edit_profile and ("THÙNG RÁC" in (row.get("status") or "") or "DIE" in (row.get("status") or "").upper()):
        # acc chết thì trang hồ sơ không có nút Edit profile → báo đúng lý do thay vì mở trình duyệt vô ích
        raise HTTPException(status_code=409, detail=f"Kênh #{ch_id} đang ở {row.get('status')}: {(row.get('note') or '').strip()[:160]}")
    if not row.get("vpn_config"):
        raise HTTPException(status_code=503, detail="Kênh chưa có VPN riêng")
    cookie = SecretStore(paths.SECRET_KEY_PATH).decrypt(row["cookie"])
    if not cookie:
        raise HTTPException(status_code=503, detail="Kênh chưa có cookie")
    async with channel_tunnel(ch_id, row["vpn_config"]) as port:
        yield cookie, port, (row.get("original_country") or row.get("country") or "")


@asynccontextmanager
async def channel_tunnel(ch_id: int, vpn_config: str):
    """Cổng SOCKS của tunnel WireGuard riêng của kênh (khoá = id kênh), đã kiểm tra tới TikTok.

    Tunnel đang có thì dùng lại và không tắt; tunnel mở mới thì để reaper tự tắt sau
    TOKMATRIX_CHANNEL_PROXY_IDLE_TTL (một lượt đăng bài dùng lại nó sẽ bỏ hạn này).
    """
    import os
    from bkt_web import vpn_manager

    with vpn_manager.TUNNEL_LOCK:
        before = vpn_manager.get_active_tunnel(ch_id, vpn_config)
        existed, prior_expiry = before is not None, (before or {}).get("expires_at")
    try:
        tunnel = await asyncio.to_thread(vpn_manager.start_verified_wireguard_proxy, ch_id, vpn_config)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="VPN của kênh không kết nối được TikTok") from exc
    try:
        yield tunnel["socks_port"]
    finally:
        # Tunnel do lượt này mở, hoặc tunnel quét (có hạn) mà start_verified vừa bỏ hạn → đặt lại hạn để reaper tắt;
        # tunnel đăng bài (không hạn) đang chạy thì giữ nguyên.
        if not existed or prior_expiry:
            ttl = int(os.environ.get("TOKMATRIX_CHANNEL_PROXY_IDLE_TTL", "300") or 300)
            vpn_manager.mark_scan_tunnel(ch_id, ttl, vpn_config, prior_expiry=prior_expiry or 0)


async def guest_items(username: str, max_items: int = 60) -> dict:
    """Danh sách video như khách (không cookie): đi thẳng trước, TikTok chặn mềm thì quét lại qua VPN riêng của
    kênh có username này. Username không thuộc kênh nào / kênh chưa có VPN thì báo lỗi, không dùng tunnel khác."""
    from bkt_web import tiktok_guest

    try:
        return {**await tiktok_guest.fetch_guest_items(username, max_items=max_items), "via": "direct"}
    except tiktok_guest.GuestBlocked as exc:
        blocked = exc
    except tiktok_guest.GuestScanError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    name = tiktok_guest.clean_username(username)
    conn = connect_db(paths.DB_PATH)
    try:
        row = conn.execute("SELECT id, vpn_config FROM channels WHERE lower(username)=lower(?) "
                           "AND COALESCE(vpn_config, '')!='' ORDER BY id LIMIT 1", (name,)).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=422, detail=f"{blocked}; @{name} không phải kênh có VPN riêng nên không quét lại qua VPN")
    async with channel_tunnel(row[0], row[1]) as port:
        try:
            result = await tiktok_guest.fetch_guest_items(name, max_items=max_items, socks_port=port)
        except tiktok_guest.GuestScanError as exc:
            raise HTTPException(status_code=422, detail=f"{blocked}; qua VPN của kênh: {exc}") from exc
    return {**result, "via": "vpn"}


# Bộ nhớ đệm (TTL Cache) tiết kiệm gọi API ngoài / mở tunnel VPN lặp lại
_STUDIO_DATA_CACHE: dict[tuple, tuple[float, dict]] = {}
_GUEST_SCAN_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_STATS: dict[str, int] = {"studio_hits": 0, "guest_hits": 0, "health_hits": 0, "saved_external_calls": 0}
STUDIO_CACHE_TTL_SEC = 900.0   # 15 phút
GUEST_CACHE_TTL_SEC = 1800.0   # 30 phút


@router.get("/api/channels/{ch_id}/tiktok-data")
async def api_channel_tiktok_data(
    ch_id: int, section: str = Query(pattern="^(analytics|video|videos|rewards|programs|wallet|region)$"),
    video_id: str = "", date_range: int = 1, refresh: bool = False,
):
    from bkt_web import tiktok_verified

    if section == "video" and (not video_id.isdecimal() or len(video_id) > 25):
        raise HTTPException(status_code=400, detail="video_id không hợp lệ")
    if date_range not in (1, 2, 3, 4):
        raise HTTPException(status_code=400, detail="date_range không hợp lệ")

    cache_key = (str(paths.DB_PATH), int(ch_id), str(section), str(video_id), int(date_range))
    now_f = time.time()
    if not refresh:
        hit = _STUDIO_DATA_CACHE.get(cache_key)
        if hit and (now_f - hit[0]) <= STUDIO_CACHE_TTL_SEC:
            _CACHE_STATS["studio_hits"] += 1
            _CACHE_STATS["saved_external_calls"] += 1
            return {
                **hit[1],
                "cached": True,
                "cache_age_sec": int(now_f - hit[0]),
            }

    # chưa có VPN riêng -> 503, không gọi thẳng TikTok bằng IP VPS
    async with channel_tiktok_session(ch_id) as (cookie, port, country):
        result = await asyncio.to_thread(tiktok_verified.fetch, cookie, port, section, video_id, date_range, country)
    if not result["ok"]:
        raise HTTPException(status_code=502, detail=result["error"])
    payload = {"channel_id": ch_id, "section": section, "data": result["data"], "cached": False, "cache_age_sec": 0}
    _STUDIO_DATA_CACHE[cache_key] = (now_f, payload)
    return payload


@router.get("/api/channels/{ch_id}/videos/{video_id}/verify")
async def api_verify_channel_video(ch_id: int, video_id: str):
    from bkt_web import tiktok_video_checks

    if not video_id.isdecimal() or len(video_id) > 25:
        raise HTTPException(status_code=400, detail="video_id không hợp lệ")
    conn = connect_db(paths.DB_PATH)
    try:
        owned = conn.execute("SELECT 1 FROM channel_videos WHERE channel_id=? AND video_id=?",
                             (ch_id, video_id)).fetchone()
    finally:
        conn.close()
    if not owned:
        raise HTTPException(status_code=404, detail="Video không thuộc kênh đang theo dõi")
    async with channel_tiktok_session(ch_id) as (cookie, port, _country):
        result = await asyncio.to_thread(tiktok_video_checks.check_video, cookie, port, video_id)
    if not result["ok"]:
        raise HTTPException(status_code=502, detail="Không xác minh được trạng thái video từ TikTok")
    return result


async def _resolve_video_detail(video_id: str, ch_id: int | None = None, username: str = "") -> dict:
    """Lấy chi tiết 1 video theo yêu cầu (on-demand khi bấm nút):
    1. Thử lấy trực tiếp từ trang video công khai TikTok bằng curl_cffi (~0.6s).
    2. Nếu IP máy chủ bị TikTok giới hạn tạm thời và kênh có VPN riêng → lấy qua WireGuard tunnel của kênh.
    3. Nếu có bản lưu itemStruct trong storage hoặc trong bảng channel_videos → fallback an toàn không lỗi 502.
    Đồng thời cập nhật lại thống kê & metadata mới nhất vào bảng channel_videos."""
    import json as _json
    from pathlib import Path
    from bkt_web import tiktok_metadata

    vid = str(video_id or "").strip()
    if not vid.isdecimal() or len(vid) > 25:
        raise HTTPException(status_code=400, detail="video_id không hợp lệ")

    resolved_cid: int | None = int(ch_id) if ch_id else None
    clean_u = str(username or "").strip().lstrip("@")
    ch_country = "DE"
    vpn_config = ""
    db_vrow: dict | None = None

    conn = connect_db(paths.DB_PATH)
    try:
        conn.row_factory = sqlite3.Row
        if not resolved_cid:
            v_match = conn.execute(
                "SELECT channel_id FROM channel_videos WHERE video_id=? ORDER BY id DESC LIMIT 1",
                (vid,),
            ).fetchone()
            if v_match and v_match["channel_id"]:
                resolved_cid = int(v_match["channel_id"])
            elif clean_u:
                c_match = conn.execute(
                    "SELECT id FROM channels WHERE lower(username)=lower(?) LIMIT 1",
                    (clean_u,),
                ).fetchone()
                if c_match:
                    resolved_cid = int(c_match["id"])

        if resolved_cid:
            ch_row = conn.execute(
                "SELECT id, COALESCE(username, '') AS username, COALESCE(original_country, '') AS oc, "
                "COALESCE(country, '') AS cc, COALESCE(vpn_config, '') AS vpn_config, "
                "COALESCE(cookie, '') AS cookie FROM channels WHERE id=?",
                (resolved_cid,),
            ).fetchone()
            if ch_row:
                if not clean_u:
                    clean_u = str(ch_row["username"] or "").strip().lstrip("@")
                ch_country = str(ch_row["oc"] or ch_row["cc"] or "DE").strip().upper()
                vpn_config = str(ch_row["vpn_config"] or "").strip()
                raw_cookie_enc = str(ch_row["cookie"] or "").strip()
            else:
                raw_cookie_enc = ""

            v_row = conn.execute(
                "SELECT * FROM channel_videos WHERE channel_id=? AND video_id=? LIMIT 1",
                (resolved_cid, vid),
            ).fetchone()
            if v_row:
                db_vrow = dict(v_row)
        else:
            raw_cookie_enc = ""
    finally:
        conn.close()

    item: dict | None = None
    via = "direct"
    official_pen: dict = {}

    # Lấy song song thông tin bổ sung từ TikWM API (is_nff_or_nr)
    tikwm_task = asyncio.create_task(asyncio.to_thread(tiktok_metadata.fetch_tikwm_video_info, vid, clean_u))

    # Bước 1: Lấy trực tiếp qua curl_cffi (~0.6s)
    item = await asyncio.to_thread(tiktok_metadata.fetch_single_video_item, vid, clean_u, None)

    # Bước 2: Nếu IP máy chủ bị TikTok chặn mềm (hoặc kênh có cookie+VPN để kiểm tra NFF chính thức trên TikTok Studio)
    if resolved_cid and vpn_config and (item is None or raw_cookie_enc):
        try:
            from bkt_web import tiktok_video_checks
            from bkt_web.security import SecretStore
            cookie_plain = SecretStore(paths.SECRET_KEY_PATH).decrypt(raw_cookie_enc) if raw_cookie_enc else ""
            async with channel_tunnel(resolved_cid, vpn_config) as port:
                if item is None:
                    item = await asyncio.to_thread(tiktok_metadata.fetch_single_video_item, vid, clean_u, port)
                    if item is not None:
                        via = "vpn"
                if cookie_plain:
                    chk = await asyncio.to_thread(tiktok_video_checks.check_video, cookie_plain, port, vid)
                    if isinstance(chk, dict) and isinstance(chk.get("official"), dict):
                        official_pen = chk["official"]
        except Exception:
            pass

    tikwm_data = await tikwm_task

    # Bước 3: Fallback sang file guest_channel_<id>.json nếu có sẵn itemStruct đầy đủ (có bitrateInfo)
    if item is None and resolved_cid:
        try:
            storage_file = Path(paths.DB_PATH).resolve().parent / "storage" / f"guest_channel_{resolved_cid}.json"
            if storage_file.exists():
                raw_data = _json.loads(storage_file.read_text(encoding="utf-8"))
                for cand in (raw_data.get("items") or []):
                    if isinstance(cand, dict) and str(cand.get("id") or "") == vid:
                        item = cand
                        via = "storage_cache"
                        break
        except Exception:
            pass

    # Bước 4: Fallback sang dữ liệu đã lưu trong bảng channel_videos hoặc từ TikWM nếu video đã ẩn/xoá hoặc TikTok chặn
    if item is None and db_vrow:
        pen_obj = {}
        raw_pen = db_vrow.get("penalty_context")
        if isinstance(raw_pen, str) and raw_pen.strip():
            try:
                pen_obj = _json.loads(raw_pen)
            except Exception:
                pen_obj = {}
        item = {
            "id": vid,
            "desc": db_vrow.get("desc") or "",
            "createTime": db_vrow.get("create_time") or 0,
            "locationCreated": db_vrow.get("country") or ch_country,
            "CategoryType": db_vrow.get("category_type"),
            "diversificationId": db_vrow.get("diversification_id"),
            "penaltyContext": pen_obj,
            "author": {"uniqueId": clean_u},
            "stats": {
                "playCount": db_vrow.get("view_count") or 0,
                "diggCount": db_vrow.get("like_count") or 0,
                "commentCount": db_vrow.get("comment_count") or 0,
                "shareCount": db_vrow.get("share_count") or 0,
            },
            "video": {
                "duration": db_vrow.get("duration") or 0,
                "cover": db_vrow.get("cover_url") or "",
            },
        }
        via = "db_cache"
    elif item is None and isinstance(tikwm_data, dict) and tikwm_data.get("id"):
        item = {"id": vid, "desc": tikwm_data.get("title") or "", "video": {"duration": tikwm_data.get("duration") or 0}}
        via = "tikwm"

    if item is None:
        raise HTTPException(status_code=404, detail=f"Không lấy được dữ liệu chi tiết cho video {vid} từ TikTok")

    detail = tiktok_metadata.parse_video_detail_item(
        item,
        fallback_country=ch_country,
        tikwm_data=tikwm_data,
        official_penalty=official_pen,
    )

    # Nếu lấy được trực tiếp từ TikTok (direct/vpn/storage_cache) và thuộc kênh trong hệ thống → cập nhật lại DB
    if resolved_cid and via in ("direct", "vpn", "storage_cache"):
        conn = connect_db(paths.DB_PATH)
        try:
            pen_json = _json.dumps(detail.get("penalty") or {}, ensure_ascii=False)
            cat_id = (detail.get("category") or {}).get("id")
            div_id = (detail.get("sub_niche") or {}).get("id")
            conn.execute(
                """
                UPDATE channel_videos SET
                    desc = CASE WHEN ? != '' THEN ? ELSE desc END,
                    view_count = MAX(view_count, ?),
                    like_count = MAX(like_count, ?),
                    comment_count = MAX(comment_count, ?),
                    share_count = MAX(share_count, ?),
                    duration = CASE WHEN ? > 0 THEN ? ELSE duration END,
                    country = CASE WHEN ? != '' AND ? != '—' THEN ? ELSE country END,
                    category_type = COALESCE(?, category_type),
                    diversification_id = COALESCE(?, diversification_id),
                    meta_action = CASE WHEN ? != 'NO_PENALTY_DATA' THEN ? ELSE meta_action END,
                    penalty_context = CASE WHEN ? != '{}' THEN ? ELSE penalty_context END
                WHERE channel_id = ? AND video_id = ?
                """,
                (
                    detail["desc"], detail["desc"],
                    detail["views"],
                    detail["likes"],
                    detail["comments"],
                    detail["shares"],
                    detail["duration"], detail["duration"],
                    detail["country"], detail["country"], detail["country"],
                    cat_id,
                    div_id,
                    detail["action"], detail["action"],
                    pen_json, pen_json,
                    resolved_cid, vid,
                ),
            )
            conn.commit()
        except Exception:
            pass
        finally:
            conn.close()

    return {
        "ok": True,
        "via": via,
        "channel_id": resolved_cid,
        **detail,
    }


@router.get("/api/channels/{ch_id}/videos/{video_id}/detail")
async def api_channel_video_detail(ch_id: int, video_id: str):
    """Lấy chi tiết 1 video của kênh khi người dùng bấm nút 'Chi tiết'."""
    return await _resolve_video_detail(video_id=video_id, ch_id=ch_id)


@router.get("/api/tiktok-metadata/video/{video_id}")
@router.get("/api/videos/{video_id}/detail")
async def api_tiktok_metadata_video_detail(video_id: str, channel_id: int | None = None, username: str = ""):
    """Lấy chi tiết 1 video bất kỳ theo video_id khi người dùng bấm nút 'Get chi tiết'."""
    return await _resolve_video_detail(video_id=video_id, ch_id=channel_id, username=username)


@router.post("/api/channels/{ch_id}/videos/duplicates")
async def api_channel_video_duplicates(ch_id: int):
    from bkt_web import tiktok_video_checks

    conn = connect_db(paths.DB_PATH)
    try:
        rows = conn.execute(
            "SELECT channel_id, video_id, cover_url, create_time FROM channel_videos "
            "WHERE channel_id=? ORDER BY create_time DESC LIMIT 60", (ch_id,)
        ).fetchall()
    finally:
        conn.close()
    async with channel_tiktok_session(ch_id) as (_, port, _country):
        return await asyncio.to_thread(tiktok_video_checks.compare_covers, rows, port)


class MetadataSource(BaseModel):
    text: str = ""


class CaptionValidationRequest(BaseModel):
    caption: str = ""
    channel_id: int | None = None
    target_category_id: int | None = None
    country: str = ""
    duration_sec: int = 65


@router.get("/api/tiktok-metadata/catalog")
def api_tiktok_metadata_catalog():
    from bkt_web import tiktok_metadata as tm

    return {
        "categories": [{"id": k, "identifier": v[0], "name": v[1]} for k, v in tm.CATEGORY_TYPES.items()],
        "sub_niche_ranges": [{"from": lo, "to": hi, "group": g} for lo, hi, g in tm.SUB_NICHE_RANGES],
        "sub_niches": tm.SUB_NICHE_CODES,
        "actions": tm.ACTIONS,
    }


@router.post("/api/tiktok-metadata/validate-caption")
def api_tiktok_metadata_validate_caption(req: CaptionValidationRequest):
    """Kiểm tra Caption & Hashtag khớp ngách AI trước khi đăng (100% nội bộ, 0 tốn API ngoài)."""
    from bkt_web import tiktok_metadata

    target_cat = req.target_category_id
    country = (req.country or "").strip().upper()
    if req.channel_id and (not target_cat or not country):
        conn = connect_db(paths.DB_PATH)
        try:
            row = conn.execute(
                "SELECT COALESCE(original_country, ''), COALESCE(country, '') FROM channels WHERE id=?",
                (int(req.channel_id),),
            ).fetchone()
            if row and not country:
                country = (row[0] or row[1] or "DE").strip().upper()
            if not target_cat:
                cat_row = conn.execute(
                    "SELECT category_type, COUNT(*) AS cnt FROM channel_videos "
                    "WHERE channel_id=? AND category_type IS NOT NULL AND category_type > 0 "
                    "GROUP BY category_type ORDER BY cnt DESC LIMIT 1",
                    (int(req.channel_id),),
                ).fetchone()
                if cat_row and cat_row[0]:
                    target_cat = int(cat_row[0])
        except sqlite3.Error:
            pass
        finally:
            conn.close()

    return tiktok_metadata.validate_caption_for_niche(
        caption=req.caption,
        target_category_id=target_cat,
        country=country or "DE",
        duration_sec=req.duration_sec,
    )


@router.get("/api/tiktok-metadata/guest")
async def api_tiktok_metadata_guest(username: str, max_items: int = Query(60, ge=1, le=500), force: bool = False):
    """Danh sách video công khai của @username đọc như khách (không cookie; VPN của kênh chỉ khi bị chặn) + phán quyết; không ghi DB.
    Có cache 30 phút để tránh mở lại Chrome headless / dính GuestBlocked của TikTok khi bấm nhiều lần."""
    from bkt_web import tiktok_guest, tiktok_metadata

    try:
        clean_u = tiktok_guest.clean_username(username).lower()
    except tiktok_guest.GuestScanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    cache_key = (str(paths.DB_PATH), clean_u, int(max_items))
    now_f = time.time()
    if not force:
        hit = _GUEST_SCAN_CACHE.get(cache_key)
        if hit and (now_f - hit[0]) <= GUEST_CACHE_TTL_SEC:
            _CACHE_STATS["guest_hits"] += 1
            _CACHE_STATS["saved_external_calls"] += 1
            return {
                **hit[1],
                "cached": True,
                "cache_age_sec": int(now_f - hit[0]),
            }

    try:
        result = await guest_items(username, max_items=max_items)
    except tiktok_guest.GuestScanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    payload = {
        "username": result["username"],
        "pages": result["pages"],
        "has_more": result["has_more"],
        "via": result["via"],
        "cached": False,
        "cache_age_sec": 0,
        **tiktok_metadata.summarize(result["items"]),
    }
    _GUEST_SCAN_CACHE[cache_key] = (now_f, payload)
    return payload


@router.post("/api/tiktok-metadata/evaluate")
def api_tiktok_metadata_evaluate(source: MetadataSource):
    """Phân tích JSON danh sách video (item_list / itemList) hoặc HTML view-source dán vào; không ghi DB."""
    from bkt_web import tiktok_metadata

    if len(source.text) > 20_000_000:
        raise HTTPException(status_code=413, detail="Nội dung quá lớn (tối đa 20 MB)")
    try:
        items = tiktok_metadata.extract_items(source.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return tiktok_metadata.summarize(items)


class MetadataIngestRequest(BaseModel):
    text: str = ""
    channel_id: int | None = None
    auto_apply_pacing: bool = True


@router.post("/api/tiktok-metadata/ingest")
def api_tiktok_metadata_ingest(req: MetadataIngestRequest):
    """Nạp JSON trang list video TikTok (item_list / itemList / view-source) vào kênh đích,
    lưu categoryType + diversificationId + penaltyContext vào channel_videos và tự động áp dụng phác đồ Xây Kênh."""
    import json as _json
    from bkt_web import account_pacing, tiktok_metadata

    if len(req.text) > 20_000_000:
        raise HTTPException(status_code=413, detail="Nội dung quá lớn (tối đa 20 MB)")
    try:
        items = tiktok_metadata.extract_items(req.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    conn = connect_db(paths.DB_PATH)
    try:
        ch_rows = conn.execute(
            "SELECT id, COALESCE(username, ''), COALESCE(note, ''), COALESCE(original_country, ''), COALESCE(country, '') FROM channels"
        ).fetchall()
        by_id: dict[int, tuple[str, str]] = {}
        by_uname: dict[str, int] = {}
        for cid, uname, note, oc, cc in ch_rows:
            clean_u = (uname or "").strip().lstrip("@").lower()
            if not clean_u and note:
                clean_u = note.split(" ")[0].split("(")[0].strip().lstrip("@").lower()
            country = (oc or cc or "DE").strip().upper()
            by_id[int(cid)] = (clean_u, country)
            if clean_u:
                by_uname[clean_u] = int(cid)

        grouped: dict[int, list[dict]] = {}
        for item in items:
            target_cid = int(req.channel_id) if (req.channel_id and int(req.channel_id) in by_id) else None
            if not target_cid:
                a_obj = item.get("author") if isinstance(item.get("author"), dict) else {}
                a_uid = str(a_obj.get("uniqueId") or a_obj.get("unique_id") or "").strip().lstrip("@").lower()
                if a_uid and a_uid in by_uname:
                    target_cid = by_uname[a_uid]
            if target_cid:
                grouped.setdefault(target_cid, []).append(item)

        if not grouped:
            raise HTTPException(
                status_code=400,
                detail="Không tìm thấy kênh khớp với @username trong JSON — vui lòng chọn kênh đích trong ô 'Áp dụng cho kênh'",
            )

        # Đảm bảo đủ cột metadata trên channel_videos
        cv_cols = {r[1] for r in conn.execute("PRAGMA table_info(channel_videos)").fetchall()}
        for col, decl in (
            ("category_type", "INTEGER"),
            ("diversification_id", "INTEGER"),
            ("meta_action", "TEXT DEFAULT ''"),
            ("penalty_context", "TEXT DEFAULT ''"),
        ):
            if col not in cv_cols:
                conn.execute(f"ALTER TABLE channel_videos ADD COLUMN {col} {decl}")

        ingested_videos = 0
        auto_actions: list[str] = []
        cursor = conn.cursor()

        for cid, ch_items in grouped.items():
            uname, country = by_id[cid]
            for item in ch_items:
                vid = str(item.get("id") or item.get("aweme_id") or "").strip()
                if not vid:
                    continue
                meta = tiktok_metadata.evaluate(item)
                stats = item.get("stats") or item.get("statsV2") or item.get("statistics") or {}
                v_obj = item.get("video") if isinstance(item.get("video"), dict) else {}
                views = tiktok_metadata._int(stats.get("playCount") or stats.get("play_count")) or 0
                likes = tiktok_metadata._int(stats.get("diggCount") or stats.get("digg_count")) or 0
                comments = tiktok_metadata._int(stats.get("commentCount") or stats.get("comment_count")) or 0
                shares = tiktok_metadata._int(stats.get("shareCount") or stats.get("share_count")) or 0
                ctime = tiktok_metadata._int(item.get("createTime") or item.get("create_time")) or int(time.time())
                dur = tiktok_metadata._int(v_obj.get("duration") or item.get("duration")) or 0
                cover = str(v_obj.get("cover") or v_obj.get("originCover") or "")
                desc = str(item.get("desc") or "")
                v_url = str(item.get("video_url") or (f"https://www.tiktok.com/@{uname}/video/{vid}" if uname else ""))

                act = meta["action"]
                if act == "FLAG_FYP_SHADOWBAN":
                    sb_status = "FLOP_0VIEW"
                elif act in ("FLAG_REUP_SUPPRESSED", "FLAG_AUDIO_COPYRIGHT"):
                    sb_status = "UNORIGINAL_RESTRICTED"
                elif act in ("FLAG_POLICY_VIOLATION", "DISCARD_UNAVAILABLE"):
                    sb_status = "BANNED"
                elif act == "PENDING_REVIEW":
                    sb_status = "REVIEWING"
                else:
                    sb_status = "NORMAL" if (act == "QUALIFIED_NORMAL" or views > 0) else "FLOP_0VIEW"

                cursor.execute(
                    """
                    INSERT INTO channel_videos (
                        channel_id, video_id, desc, cover_url, duration, create_time,
                        view_count, like_count, comment_count, share_count,
                        is_original, is_prohibited, is_reviewing, shadowban_status,
                        country, video_url, category_type, diversification_id, meta_action, penalty_context
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(channel_id, video_id) DO UPDATE SET
                        desc=excluded.desc,
                        cover_url=CASE WHEN excluded.cover_url != '' THEN excluded.cover_url ELSE channel_videos.cover_url END,
                        duration=CASE WHEN excluded.duration > 0 THEN excluded.duration ELSE channel_videos.duration END,
                        view_count=MAX(channel_videos.view_count, excluded.view_count),
                        like_count=MAX(channel_videos.like_count, excluded.like_count),
                        comment_count=MAX(channel_videos.comment_count, excluded.comment_count),
                        share_count=MAX(channel_videos.share_count, excluded.share_count),
                        shadowban_status=excluded.shadowban_status,
                        category_type=excluded.category_type,
                        diversification_id=excluded.diversification_id,
                        meta_action=excluded.meta_action,
                        penalty_context=excluded.penalty_context
                    """,
                    (
                        cid,
                        vid,
                        desc,
                        cover,
                        dur,
                        ctime,
                        views,
                        likes,
                        comments,
                        shares,
                        0 if meta["flags"].get("is_reup") else 1,
                        1 if (meta["flags"].get("is_severe") or meta["flags"].get("is_restricted")) else 0,
                        1 if meta["flags"].get("is_pending") else 0,
                        sb_status,
                        country,
                        v_url,
                        (meta["category"] or {}).get("id"),
                        (meta["sub_niche"] or {}).get("id"),
                        act,
                        _json.dumps(meta["penalty"] or {}, ensure_ascii=False),
                    ),
                )
                ingested_videos += 1

            cursor.execute(
                """
                UPDATE channels SET
                    view_count = MAX(COALESCE(view_count, 0), (SELECT COALESCE(SUM(view_count), 0) FROM channel_videos WHERE channel_id=?)),
                    video_count = MAX(COALESCE(video_count, 0), (SELECT COUNT(*) FROM channel_videos WHERE channel_id=?)),
                    like_count = MAX(COALESCE(like_count, 0), (SELECT COALESCE(SUM(like_count), 0) FROM channel_videos WHERE channel_id=?))
                WHERE id=?
                """,
                (cid, cid, cid, cid),
            )
        conn.commit()
    finally:
        conn.close()

    summary_eval = tiktok_metadata.summarize(items)
    strat = summary_eval["strategy"]
    pen_b = strat["penalty_breakdown"]

    if req.auto_apply_pacing:
        target_cids = list(grouped.keys())
        if int(pen_b.get("fyp_shadowban") or 0) > 0:
            account_pacing.set_rest(target_cids, days=1.0, reason="ngâm đúng VPN 24h (display_penalty_type=3 từ JSON item_list)")
            auto_actions.append(f"Đã tự động bật Ngâm VPN 24h cho {len(target_cids)} kênh bị chặn FYP (display=3)")
        elif int(pen_b.get("policy_violation") or 0) > 0 or int(pen_b.get("reup_suppressed") or 0) > 0:
            account_pacing.set_pacing(target_cids, mode="warmup_1")
            moved = account_pacing.reslot_channels(target_cids)
            auto_actions.append(f"Đã hạ nhịp an toàn 1 bài/ngày (cách ≥20h) và rải lại {moved} task cho kênh bị cờ T&S/Reup")
        else:
            moved = account_pacing.reslot_channels(target_cids)
            if moved:
                auto_actions.append(f"Đã rải lại {moved} video chờ đăng vào đúng khung giờ vàng bản địa")

    health_snap = account_pacing.export_health_snapshot()
    return {
        "ok": True,
        "matched_channels": list(grouped.keys()),
        "ingested_videos": ingested_videos,
        "auto_actions": auto_actions,
        "message": (
            f"Đã nạp {ingested_videos} video vào {len(grouped)} kênh"
            + (f" · {'; '.join(auto_actions)}" if auto_actions else "")
        ),
        **summary_eval,
        "health_summary": health_snap,
    }


class VideoDeleteConfirmation(BaseModel):
    confirm: bool = False


@router.post("/api/channels/{ch_id}/videos/{video_id}/delete")
async def api_delete_channel_video(ch_id: int, video_id: str, request: VideoDeleteConfirmation):
    from bkt_web import profile_session, tiktok_video_ops

    if not request.confirm:
        raise HTTPException(status_code=400, detail="Phải xác nhận xóa video")
    if not video_id.isdecimal() or len(video_id) > 25:
        raise HTTPException(status_code=400, detail="video_id không hợp lệ")
    conn = connect_db(paths.DB_PATH)
    try:
        owned = conn.execute("SELECT 1 FROM channel_videos WHERE channel_id=? AND video_id=?",
                             (ch_id, video_id)).fetchone()
    finally:
        conn.close()
    if not owned:
        raise HTTPException(status_code=404, detail="Video không thuộc kênh đang theo dõi")
    try:
        async with channel_tiktok_session(ch_id) as (cookie, port, _country):
            result = await tiktok_video_ops.delete_video(ch_id, video_id, cookie, port)
    except profile_session.ProfileBusy as exc:
        raise HTTPException(status_code=409, detail="Profile kênh đang bận; không xóa video") from exc
    except profile_session.ProfileMissing as exc:
        raise HTTPException(status_code=503, detail="Không mở được profile kênh") from exc
    if not result["ok"]:
        raise HTTPException(status_code=502, detail=result["error"])
    conn = None
    try:
        conn = connect_db(paths.DB_PATH)
        conn.execute("DELETE FROM channel_videos WHERE channel_id=? AND video_id=?", (ch_id, video_id))
        conn.commit()
    except sqlite3.DatabaseError:
        return {"ok": True, "video_id": video_id, "cached_row_removed": False}
    finally:
        if conn:
            conn.close()
    return {"ok": True, "video_id": video_id, "cached_row_removed": True}


@router.get("/api/channels/{ch_id}/history")
def api_channel_history(ch_id: int, days: int = 30):
    """Chuỗi thời gian doanh thu / RPM / follower của một kênh."""
    since = int(time.time()) - max(1, days) * 86400
    conn = connect_db(paths.DB_PATH)
    try:
        rows = conn.execute(
            """SELECT captured_at, captured_ts, earned, balance, rpm,
                      follower_count, view_count, like_count, video_count, status
               FROM channel_metrics_history
               WHERE channel_id=? AND captured_ts >= ?
               ORDER BY captured_ts ASC""",
            (ch_id, since),
        ).fetchall()
        info = conn.execute(
            "SELECT note, username, nickname, currency FROM channels WHERE id=?", (ch_id,)
        ).fetchone()
    finally:
        conn.close()

    points = [
        {
            "captured_at": r[0], "captured_ts": r[1], "earned": r[2], "balance": r[3],
            "rpm": r[4], "follower_count": r[5], "view_count": r[6], "like_count": r[7],
            "video_count": r[8], "status": r[9],
        }
        for r in rows
    ]
    growth = {}
    if len(points) >= 2:
        first, last = points[0], points[-1]
        growth = {
            "earned": round((last["earned"] or 0) - (first["earned"] or 0), 2),
            "follower": (last["follower_count"] or 0) - (first["follower_count"] or 0),
            "view": (last["view_count"] or 0) - (first["view_count"] or 0),
        }
    return {
        "success": True,
        "channel": {
            "id": ch_id,
            "note": info[0] if info else "",
            "username": info[1] if info else "",
            "nickname": info[2] if info else "",
            "currency": info[3] if info else "",
        },
        "points": points,
        "growth": growth,
        "total": len(points),
    }


@router.get("/api/channels/history-summary")
def api_channels_history_summary(days: int = 30):
    """Tổng hợp chuỗi thời gian toàn hệ thống theo từng ngày (giữ số liệu gần nhất của mỗi kênh qua các ngày quét lẻ)."""
    days = max(1, min(int(30 if days is None else days), 365))
    since = int(time.time()) - days * 86400
    conn = connect_db(paths.DB_PATH)
    try:
        has_channels = (conn.execute("SELECT COUNT(*) FROM channels").fetchone() or [0])[0] > 0
        ch_filter = "AND channel_id IN (SELECT id FROM channels)" if has_channels else ""
        baseline_rows = conn.execute(
            f"""SELECT channel_id, MAX(captured_ts) AS ts,
                      COALESCE(earned, 0), COALESCE(follower_count, 0),
                      COALESCE(view_count, 0), COALESCE(like_count, 0),
                      COALESCE(video_count, 0), COALESCE(rpm, 0)
               FROM channel_metrics_history
               WHERE captured_ts < ? {ch_filter}
               GROUP BY channel_id""",
            (since,),
        ).fetchall()
        daily_rows = conn.execute(
            f"""SELECT date(captured_ts, 'unixepoch', 'localtime') AS day,
                      channel_id,
                      MAX(captured_ts) AS ts,
                      COALESCE(earned, 0), COALESCE(follower_count, 0),
                      COALESCE(view_count, 0), COALESCE(like_count, 0),
                      COALESCE(video_count, 0), COALESCE(rpm, 0)
               FROM channel_metrics_history
               WHERE captured_ts >= ? {ch_filter}
               GROUP BY day, channel_id
               ORDER BY day ASC, channel_id ASC""",
            (since,),
        ).fetchall()
    finally:
        conn.close()

    latest_by_ch: dict[int, dict[str, float]] = {}
    for cid, _ts, earned, fl, vw, lk, vd, rpm in baseline_rows:
        if cid is not None:
            latest_by_ch[int(cid)] = {
                "earned": float(earned or 0),
                "followers": int(fl or 0),
                "views": int(vw or 0),
                "likes": int(lk or 0),
                "videos": int(vd or 0),
                "rpm": float(rpm or 0),
            }

    by_day: dict[str, list[tuple]] = {}
    for row in daily_rows:
        day_str = row[0]
        if day_str:
            by_day.setdefault(str(day_str), []).append(row)

    result_days = []
    for day_str in sorted(by_day.keys()):
        day_items = by_day[day_str]
        for _d, cid, _ts, earned, fl, vw, lk, vd, rpm in day_items:
            if cid is not None:
                latest_by_ch[int(cid)] = {
                    "earned": float(earned or 0),
                    "followers": int(fl or 0),
                    "views": int(vw or 0),
                    "likes": int(lk or 0),
                    "videos": int(vd or 0),
                    "rpm": float(rpm or 0),
                }
        vals = list(latest_by_ch.values())
        sum_earned = sum(v["earned"] for v in vals)
        sum_fl = sum(int(v["followers"]) for v in vals)
        sum_vw = sum(int(v["views"]) for v in vals)
        sum_lk = sum(int(v["likes"]) for v in vals)
        sum_vd = sum(int(v["videos"]) for v in vals)
        avg_rpm = (sum(v["rpm"] for v in vals) / len(vals)) if vals else 0.0
        result_days.append({
            "day": day_str,
            "earned": round(sum_earned, 2),
            "followers": int(sum_fl),
            "views": int(sum_vw),
            "likes": int(sum_lk),
            "videos": int(sum_vd),
            "rpm": round(avg_rpm, 2),
            "channels": len(day_items),
            "fleet_channels": len(vals),
        })

    return {
        "success": True,
        "days": result_days,
    }


_FACTORY_DISK_CACHE: dict = {"at": 0.0, "data": None}
_MF_INDEXED: set[str] = set()
_SR_JOB_CACHE: dict[str, tuple[float, str, bool, bool]] = {}
_STUDIO_VID_CACHE: dict[str, tuple[float, int, int, int]] = {"dir": "", "mtime": 0.0, "projects": 0, "rendered": 0, "scripts": 0}
_STATIC_COUNTS_CACHE: dict[str, Any] = {"at": 0.0, "data": None}
_DASHBOARD_SUMMARY_CACHE: dict[str, Any] = {"key": None, "at": 0.0, "res": None}


def _db_state_key(db_path: str) -> tuple[str, int, int]:
    """Khóa trạng thái file DB + WAL để tự vô hiệu hoá cache ngay khi có bản ghi mới (kể cả trong unit test)."""
    import os
    m1 = m2 = 0
    try:
        m1 = os.stat(db_path).st_mtime_ns
    except OSError:
        pass
    try:
        m2 = os.stat(f"{db_path}-wal").st_mtime_ns
    except OSError:
        pass
    return (str(db_path), m1, m2)


def _scan_factory_disk_and_dbs() -> dict:
    """Quét nhanh số liệu Chủ đề, Gán kênh, Kịch bản, Video đã gen, Hình ảnh & Job từ các kho dữ liệu (cache 60s + mtime)."""
    now_m = time.monotonic()
    if _FACTORY_DISK_CACHE["data"] is not None and (now_m - _FACTORY_DISK_CACHE["at"]) < 60.0:
        return _FACTORY_DISK_CACHE["data"]

    import json
    from pathlib import Path

    bkt_dir = Path(__file__).resolve().parent.parent
    root_dir = bkt_dir.parent
    comp_dir = root_dir / "compare_studio"
    storage_dir = bkt_dir / "storage"

    # 1 & 7b. Các file cấu hình chủ đề / catalog / MP4 thư mục phụ (ít biến động, cache 180s)
    if _STATIC_COUNTS_CACHE["data"] is not None and (now_m - _STATIC_COUNTS_CACHE["at"]) < 180.0:
        sc_static = _STATIC_COUNTS_CACHE["data"]
        curated_by_niche = sc_static["curated_by_niche"]
        gen_by_niche = sc_static["gen_by_niche"]
        story_remake_mp4 = sc_static["story_remake_mp4"]
        muse_remake_mp4 = sc_static["muse_remake_mp4"]
        muse_films_mp4 = sc_static["muse_films_mp4"]
        ks_vector_mp4 = sc_static["ks_vector_mp4"]
        pov_mp4 = sc_static["pov_mp4"]
        gen_img_disk = sc_static["gen_img_disk"]
        verified_scripts = sc_static["verified_scripts"]
        catalog_stories = sc_static["catalog_stories"]
    else:
        curated_by_niche: dict[str, int] = {}
        curated_dir = comp_dir / "config" / "topics"
        if curated_dir.is_dir():
            for p in sorted(curated_dir.glob("*.txt")):
                try:
                    lines = [ln.strip() for ln in p.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip() and not ln.strip().startswith("#")]
                    curated_by_niche[p.stem] = len(lines)
                except Exception:
                    pass

        gen_by_niche: dict[str, int] = {}
        gen_dir = storage_dir / "autopilot_topics"
        if gen_dir.is_dir():
            for p in sorted(gen_dir.glob("*.txt")):
                try:
                    lines = [ln.strip() for ln in p.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip() and not ln.strip().startswith("#")]
                    gen_by_niche[p.stem] = len(lines)
                except Exception:
                    pass

        def _count_mp4(sub: str) -> int:
            p = storage_dir / sub
            return len(list(p.rglob("*.mp4"))) if p.is_dir() else 0

        story_remake_mp4 = _count_mp4("story_remake")
        muse_remake_mp4 = _count_mp4("muse_remake")
        muse_films_mp4 = _count_mp4("muse_films")
        ks_vector_mp4 = _count_mp4("kuaishou_vector")
        pov_mp4 = _count_mp4("pov_channel") + _count_mp4("pov_story") + _count_mp4("mascot_explainer") + _count_mp4("dola_videos")

        gen_img_dir = bkt_dir / "static" / "generated_images"
        gen_img_disk = 0
        if gen_img_dir.is_dir():
            gen_img_disk = sum(1 for f in gen_img_dir.rglob("*") if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"))

        verified_scripts = 0
        vs_path = storage_dir / "remake_verified_scripts.json"
        if vs_path.is_file():
            try:
                verified_scripts = len(json.loads(vs_path.read_text(encoding="utf-8", errors="ignore")))
            except Exception:
                pass

        catalog_stories = 0
        cat_path = bkt_dir / "static" / "remake_vector_catalog.json"
        if cat_path.is_file():
            try:
                catalog_stories = len(json.loads(cat_path.read_text(encoding="utf-8", errors="ignore")).get("example_stories") or {})
            except Exception:
                pass

        _STATIC_COUNTS_CACHE["at"] = now_m
        _STATIC_COUNTS_CACHE["data"] = {
            "curated_by_niche": curated_by_niche,
            "gen_by_niche": gen_by_niche,
            "story_remake_mp4": story_remake_mp4,
            "muse_remake_mp4": muse_remake_mp4,
            "muse_films_mp4": muse_films_mp4,
            "ks_vector_mp4": ks_vector_mp4,
            "pov_mp4": pov_mp4,
            "gen_img_disk": gen_img_disk,
            "verified_scripts": verified_scripts,
            "catalog_stories": catalog_stories,
        }

    # 2. Autopilot DB (gán kênh 1:1, lịch sử chủ đề đã dùng, kế hoạch đang chạy/chờ)
    ap_mapped = 0
    ap_by_niche: dict[str, int] = {}
    ap_by_lang: dict[str, int] = {}
    ap_used_topics = 0
    ap_used_by_niche: dict[str, int] = {}
    ap_plans_by_status: dict[str, int] = {}
    adb_path = storage_dir / "autopilot.db"
    if adb_path.is_file() and adb_path.stat().st_size > 0:
        try:
            c = sqlite3.connect(str(adb_path), timeout=3)
            try:
                ap_mapped = int((c.execute("SELECT COUNT(*) FROM autopilot_channel_map").fetchone() or [0])[0])
                ap_by_niche = {str(r[0]): int(r[1]) for r in c.execute("SELECT niche_id, COUNT(*) FROM autopilot_channel_map GROUP BY niche_id").fetchall()}
                ap_by_lang = {str(r[0]): int(r[1]) for r in c.execute("SELECT language, COUNT(*) FROM autopilot_channel_map GROUP BY language").fetchall()}
                ap_used_topics = int((c.execute("SELECT COUNT(*) FROM autopilot_topic_history").fetchone() or [0])[0])
                ap_used_by_niche = {str(r[0]): int(r[1]) for r in c.execute("SELECT niche_id, COUNT(*) FROM autopilot_topic_history GROUP BY niche_id").fetchall()}
                ap_plans_by_status = {str(r[0]): int(r[1]) for r in c.execute("SELECT status, COUNT(*) FROM autopilot_plans GROUP BY status").fetchall()}
            finally:
                c.close()
        except Exception:
            pass

    # 3. Matrix Factory DB (tạo covering index một lần để tránh full-table scan 68 MB trên scene_artifacts)
    mf_channels = 0
    mf_topics = 0
    mf_scripts = 0
    mf_jobs_by_state: dict[str, int] = {}
    mf_jobs_by_engine: dict[str, int] = {}
    mf_artifacts_by_type: dict[str, int] = {}
    mf_path = storage_dir / "matrix_factory.db"
    if mf_path.is_file() and mf_path.stat().st_size > 0:
        try:
            mf_key = str(mf_path)
            c = sqlite3.connect(mf_key, timeout=3)
            try:
                if mf_key not in _MF_INDEXED:
                    try:
                        c.execute("CREATE INDEX IF NOT EXISTS idx_scene_artifacts_type ON scene_artifacts(artifact_type)")
                        c.execute("CREATE INDEX IF NOT EXISTS idx_content_jobs_state ON content_jobs(state)")
                        c.execute("CREATE INDEX IF NOT EXISTS idx_content_jobs_engine ON content_jobs(engine_type)")
                        c.commit()
                        _MF_INDEXED.add(mf_key)
                    except Exception:
                        pass
                mf_channels = int((c.execute("SELECT COUNT(*) FROM channels").fetchone() or [0])[0])
                mf_topics = int((c.execute("SELECT COUNT(*) FROM topics").fetchone() or [0])[0])
                mf_scripts = int((c.execute("SELECT COUNT(*) FROM content_registry").fetchone() or [0])[0])
                mf_jobs_by_state = {str(r[0]): int(r[1]) for r in c.execute("SELECT state, COUNT(*) FROM content_jobs GROUP BY state").fetchall()}
                mf_jobs_by_engine = {str(r[0]): int(r[1]) for r in c.execute("SELECT engine_type, COUNT(*) FROM content_jobs GROUP BY engine_type ORDER BY COUNT(*) DESC").fetchall()}
                mf_artifacts_by_type = {str(r[0]): int(r[1]) for r in c.execute("SELECT artifact_type, COUNT(*) FROM scene_artifacts GROUP BY artifact_type").fetchall()}
            finally:
                c.close()
        except Exception:
            pass

    # 4. Asset Ledger DB (hình ảnh đã đối soát SHA256/pHash)
    asset_ledger_count = 0
    al_path = storage_dir / "asset_ledger.db"
    if al_path.is_file() and al_path.stat().st_size > 0:
        try:
            c = sqlite3.connect(str(al_path), timeout=3)
            try:
                asset_ledger_count = int((c.execute("SELECT COUNT(*) FROM assets").fetchone() or [0])[0])
            finally:
                c.close()
        except Exception:
            pass

    # 5. Muse Remake & POV Channel DB
    muse_sources = 0
    muse_videos_by_st: dict[str, int] = {}
    muse_path = storage_dir / "muse_remake.db"
    if muse_path.is_file() and muse_path.stat().st_size > 0:
        try:
            c = sqlite3.connect(str(muse_path), timeout=3)
            try:
                muse_sources = int((c.execute("SELECT COUNT(*) FROM sources").fetchone() or [0])[0])
                muse_videos_by_st = {str(r[0]): int(r[1]) for r in c.execute("SELECT status, COUNT(*) FROM videos GROUP BY status").fetchall()}
            finally:
                c.close()
        except Exception:
            pass

    pov_sources = 0
    pov_path = storage_dir / "pov_channel.db"
    if pov_path.is_file() and pov_path.stat().st_size > 0:
        try:
            c = sqlite3.connect(str(pov_path), timeout=3)
            try:
                pov_sources = int((c.execute("SELECT COUNT(*) FROM sources").fetchone() or [0])[0])
            finally:
                c.close()
        except Exception:
            pass

    # 6. Source Remakes (chỉ đọc lại job.json nào có st_mtime thay đổi)
    sr_total = 0
    sr_by_st: dict[str, int] = {}
    sr_with_lines = 0
    sr_with_mp4 = 0
    sr_dir = storage_dir / "source_remakes"
    if sr_dir.is_dir():
        for jf in sr_dir.glob("*/job.json"):
            try:
                k = str(jf)
                mt = jf.stat().st_mtime
                cached_sr = _SR_JOB_CACHE.get(k)
                if cached_sr is not None and cached_sr[0] == mt:
                    _, st, has_lines, has_mp4 = cached_sr
                else:
                    jd = json.loads(jf.read_text(encoding="utf-8", errors="ignore"))
                    st = str(jd.get("status") or "unknown")
                    has_lines = bool(jd.get("lines"))
                    has_mp4 = bool(jd.get("output"))
                    _SR_JOB_CACHE[k] = (mt, st, has_lines, has_mp4)
                sr_total += 1
                sr_by_st[st] = sr_by_st.get(st, 0) + 1
                if has_lines:
                    sr_with_lines += 1
                if has_mp4:
                    sr_with_mp4 += 1
            except Exception:
                pass

    # 7. Studio Videos & Rendered MP4s (cache theo mtime của compare_studio/videos)
    studio_projects = 0
    studio_rendered = 0
    studio_scripts = 0
    vids_dir = comp_dir / "videos"
    if vids_dir.is_dir():
        vdir_str = str(vids_dir)
        vdir_mt = vids_dir.stat().st_mtime
        if _STUDIO_VID_CACHE["dir"] == vdir_str and _STUDIO_VID_CACHE["mtime"] == vdir_mt and _STUDIO_VID_CACHE["projects"] > 0:
            studio_projects = int(_STUDIO_VID_CACHE["projects"])
            studio_rendered = int(_STUDIO_VID_CACHE["rendered"])
            studio_scripts = int(_STUDIO_VID_CACHE["scripts"])
        else:
            for d in vids_dir.iterdir():
                if not d.is_dir() or d.name.startswith("."):
                    continue
                studio_projects += 1
                if (d / "renders" / f"{d.name}.mp4").is_file() or (d / "output.mp4").is_file():
                    studio_rendered += 1
                if (d / "data.json").is_file() or (d / "story.json").is_file() or (d / "index.html").is_file():
                    studio_scripts += 1
            _STUDIO_VID_CACHE.update({
                "dir": vdir_str,
                "mtime": vdir_mt,
                "projects": studio_projects,
                "rendered": studio_rendered,
                "scripts": studio_scripts,
            })

    all_niches = sorted(set(curated_by_niche.keys()) | set(ap_by_niche.keys()))
    niche_rows = []
    for nid in all_niches:
        c_cnt = curated_by_niche.get(nid, 0)
        g_cnt = gen_by_niche.get(nid, 0)
        u_cnt = ap_used_by_niche.get(nid, 0)
        ch_cnt = ap_by_niche.get(nid, 0)
        niche_rows.append({
            "niche_id": nid,
            "channels": ch_cnt,
            "curated": c_cnt,
            "ai_generated": g_cnt,
            "total_pool": c_cnt + g_cnt,
            "used": u_cnt,
        })
    niche_rows.sort(key=lambda x: (-x["channels"], -x["total_pool"], x["niche_id"]))

    res = {
        "curated_topics": sum(curated_by_niche.values()),
        "ai_generated_topics": sum(gen_by_niche.values()),
        "niches_count": len(curated_by_niche) or len(all_niches),
        "niche_rows": niche_rows,
        "ap_mapped": ap_mapped,
        "ap_by_lang": ap_by_lang,
        "ap_used_topics": ap_used_topics,
        "ap_plans_by_status": ap_plans_by_status,
        "mf_channels": mf_channels,
        "mf_topics": mf_topics,
        "mf_scripts": mf_scripts,
        "mf_jobs_by_state": mf_jobs_by_state,
        "mf_jobs_by_engine": mf_jobs_by_engine,
        "mf_artifacts_by_type": mf_artifacts_by_type,
        "asset_ledger_count": asset_ledger_count,
        "muse_sources": muse_sources,
        "muse_videos_by_st": muse_videos_by_st,
        "pov_sources": pov_sources,
        "sr_total": sr_total,
        "sr_by_st": sr_by_st,
        "sr_with_lines": sr_with_lines,
        "sr_with_mp4": sr_with_mp4,
        "studio_projects": studio_projects,
        "studio_rendered": studio_rendered,
        "studio_scripts": studio_scripts,
        "story_remake_mp4": story_remake_mp4,
        "muse_remake_mp4": muse_remake_mp4,
        "muse_films_mp4": muse_films_mp4,
        "ks_vector_mp4": ks_vector_mp4,
        "pov_mp4": pov_mp4,
        "gen_img_disk": gen_img_disk,
        "verified_scripts": verified_scripts,
        "catalog_stories": catalog_stories,
    }
    _FACTORY_DISK_CACHE["at"] = now_m
    _FACTORY_DISK_CACHE["data"] = res
    return res


@router.get("/api/dashboard/summary")
def api_dashboard_summary():
    """Số liệu gom chuẩn xác cho Bảng Điều Khiển: kênh, khán giả, sức khoẻ & ngâm VPN 24h, sản xuất video, lịch đăng."""
    now_m = time.monotonic()
    db_key = _db_state_key(str(paths.DB_PATH))
    if (
        _DASHBOARD_SUMMARY_CACHE["res"] is not None
        and _DASHBOARD_SUMMARY_CACHE["key"] == db_key
        and (now_m - _DASHBOARD_SUMMARY_CACHE["at"]) < 8.0
    ):
        return _DASHBOARD_SUMMARY_CACHE["res"]

    conn = connect_db(paths.DB_PATH)

    def scalar(sql, params=(), default=0):
        try:
            row = conn.execute(sql, params).fetchone()
            return (row[0] if row and row[0] is not None else default)
        except Exception:
            return default

    def rows(sql, params=()):
        try:
            return conn.execute(sql, params).fetchall()
        except Exception:
            return []

    try:
        now_ts = int(time.time())
        today_start = int(time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d")))

        # 1. Kênh & Khán giả (sửa lỗi CHƯA BKT bị đếm nhầm vào monetized)
        total_channels = scalar("SELECT COUNT(*) FROM channels")
        monetized_channels = scalar(
            "SELECT COUNT(*) FROM channels WHERE (status LIKE '%BKT%' OR status LIKE '%Đã bật%') AND status NOT LIKE '%CHƯA%'"
        )
        dead_channels = scalar("SELECT COUNT(*) FROM channels WHERE status LIKE '%DIE%'")
        net_err_channels = scalar("SELECT COUNT(*) FROM channels WHERE status LIKE '%LỖI%'")
        unmonetized_channels = max(0, total_channels - monetized_channels - dead_channels)

        ch_lookup: dict[int, dict] = {}
        for r in rows("SELECT id, COALESCE(username,''), COALESCE(country,''), COALESCE(status,''), COALESCE(vpn_config,'') FROM channels"):
            ch_lookup[int(r[0])] = {
                "id": int(r[0]),
                "username": r[1] or f"Kênh #{r[0]}",
                "country": r[2] or "—",
                "status": r[3] or "—",
                "vpn_config": r[4] or "",
            }

        # 2. Sức khoẻ đội kênh & Ngâm VPN 24h (đọc trực tiếp từ conn để không ghi đè file khi test)
        health_summary = {
            "healthy_total": 0,
            "healthy_verified": 0,
            "shadowban_soaking": 0,
            "shadowban_active": 0,
            "shadowban_total": 0,
            "dead_total": dead_channels,
            "starved_total": 0,
            "recovery_total": 0,
            "warmup_total": 0,
            "ramp_up_total": 0,
            "scale_bkt_total": 0,
            "viral_channels_total": 0,
            "focused_niche_total": 0,
            "soaking_list": [],
            "attention_list": [],
        }
        resting_ids: set[int] = set()
        try:
            from bkt_web import account_pacing
            hmap = account_pacing.channel_health_map(conn=conn, now=now_ts)
            vals = list(hmap.values())
            for cid, h in hmap.items():
                if int(h.get("rest_until") or 0) > now_ts:
                    resting_ids.add(int(cid))
            soaking_items = [h for h in vals if h.get("health_state") == "shadowban_soaking"]
            soaking_items.sort(key=lambda x: int(x.get("rest_until") or 0))
            attention_items = [
                h for h in vals
                if h.get("health_state") == "shadowban"
                or (h.get("is_healthy") and not (h.get("readiness_checks") or {}).get("vpn"))
                or h.get("is_starved")
            ]
            attention_items.sort(
                key=lambda x: (
                    0 if x.get("health_state") == "shadowban" else (1 if not (x.get("readiness_checks") or {}).get("vpn") else 2),
                    -int(x.get("avg_views") or 0),
                )
            )
            health_summary = {
                "healthy_total": sum(1 for v in vals if v.get("is_healthy")),
                "healthy_verified": sum(1 for v in vals if v.get("is_healthy") and v.get("verified_clean")),
                "shadowban_soaking": len(soaking_items),
                "shadowban_active": sum(1 for v in vals if v.get("health_state") == "shadowban"),
                "shadowban_total": sum(1 for v in vals if v.get("is_shadowbanned")),
                "dead_total": sum(1 for v in vals if v.get("health_state") == "dead"),
                "starved_total": sum(1 for v in vals if v.get("is_starved")),
                "recovery_total": sum(1 for v in vals if v.get("growth_stage") == "recovery"),
                "warmup_total": sum(1 for v in vals if v.get("growth_stage") == "warmup"),
                "ramp_up_total": sum(1 for v in vals if v.get("growth_stage") == "ramp_up"),
                "scale_bkt_total": sum(1 for v in vals if v.get("growth_stage") == "scale_bkt"),
                "viral_channels_total": sum(1 for v in vals if int(v.get("viral_1k_videos") or 0) > 0),
                "focused_niche_total": sum(1 for v in vals if v.get("niche_status") == "FOCUSED"),
                "soaking_list": [
                    {
                        "channel_id": int(h["channel_id"]),
                        "username": ch_lookup.get(int(h["channel_id"]), {}).get("username", f"#{h['channel_id']}"),
                        "country": ch_lookup.get(int(h["channel_id"]), {}).get("country", "—"),
                        "vpn_config": ch_lookup.get(int(h["channel_id"]), {}).get("vpn_config", ""),
                        "rest_until": int(h.get("rest_until") or 0),
                        "rest_reason": h.get("rest_reason") or "Ngâm đúng VPN 24h",
                        "soak_count": int(h.get("soak_count") or 0),
                    }
                    for h in soaking_items[:6]
                ],
                "attention_list": [
                    {
                        "channel_id": int(h["channel_id"]),
                        "username": ch_lookup.get(int(h["channel_id"]), {}).get("username", f"#{h['channel_id']}"),
                        "country": ch_lookup.get(int(h["channel_id"]), {}).get("country", "—"),
                        "health_state": h.get("health_state"),
                        "health_score": int(h.get("health_score") or 0),
                        "growth_stage": h.get("growth_stage"),
                        "queued_tasks": int(h.get("queued_tasks") or 0),
                        "recommendation": h.get("recommendation") or "",
                    }
                    for h in attention_items[:6]
                ],
            }
        except Exception:
            pass

        # 3. Hàng đợi đăng bài (kèm thông tin kênh & lọc kênh đang hoạt động lên trước)
        raw_next = rows(
            """SELECT u.id, u.caption, u.schedule_time, u.channel_id, u.video_path,
                      COALESCE(c.username, ''), COALESCE(c.country, '')
               FROM upload_tasks u
               LEFT JOIN channels c ON c.id = u.channel_id
               WHERE u.status IN ('QUEUED','PENDING')
               ORDER BY u.schedule_time ASC
               LIMIT 30"""
        )
        next_tasks = []
        for r in raw_next:
            cid = int(r[3]) if r[3] is not None else 0
            is_resting = cid in resting_ids
            vpath = str(r[4] or "")
            vslug = vpath.rsplit("/", 1)[-1] if vpath else ""
            next_tasks.append({
                "id": r[0],
                "caption": (r[1] or vslug or "")[:70],
                "schedule_time": r[2],
                "channel_id": cid,
                "username": r[5] or (f"Kênh #{cid}" if cid else "—"),
                "country": r[6] or "—",
                "video_slug": vslug[:45],
                "is_resting": is_resting,
            })
        # Ưu tiên hiển thị các lịch của kênh đang hoạt động (không bị khoá ngâm VPN) lên đầu
        next_tasks.sort(key=lambda x: (1 if x["is_resting"] else 0, int(x["schedule_time"] or 0)))
        next_tasks = next_tasks[:8]

        # 4. Dây chuyền sản xuất (Studio, Vector Remake, Vector Auto-Learner, Video kênh đã quét, Chủ đề, Kịch bản, Hình gen, Job)
        fscan = _scan_factory_disk_and_dbs()
        studio_total = fscan["studio_projects"]
        studio_rendered = fscan["studio_rendered"]

        vec_pipe = {"running": False, "sources": 0, "videos": {}}
        try:
            from bkt_web import kuaishou_vector
            vec_pipe = kuaishou_vector.status()
        except Exception:
            pass

        vec_learn = {
            "running": False,
            "engine": "gemini_api",
            "busy": None,
            "learned_rigs": 0,
            "pending": 0,
            "generating": 0,
            "failed": 0,
            "learned_count": 0,
        }
        try:
            from bkt_web import vector_learned, vector_learner, vector_learning
            st = vector_learner.status()
            items = vector_learning.items()
            vec_learn = {
                "running": bool(st.get("running")),
                "engine": st.get("engine") or "gemini_api",
                "busy": st.get("busy"),
                "last": st.get("last"),
                "learned_rigs": len(vector_learned.rigs()),
                "pending": sum(1 for i in items if i.get("status") == "pending"),
                "generating": sum(1 for i in items if i.get("status") == "generating"),
                "failed": sum(1 for i in items if i.get("status") == "failed"),
                "learned_count": sum(1 for i in items if i.get("status") == "learned"),
            }
        except Exception:
            pass

        cv_counts = {str(r[0]): int(r[1]) for r in rows("SELECT shadowban_status, COUNT(*) FROM channel_videos GROUP BY shadowban_status")}
        tracked_total = sum(cv_counts.values())
        tracked_normal = cv_counts.get("NORMAL", 0)
        tracked_flop = cv_counts.get("FLOP_0VIEW", 0) + cv_counts.get("UNORIGINAL_RESTRICTED", 0) + cv_counts.get("BANNED", 0)
        tracked_low = cv_counts.get("LOW_REACH", 0)

        vpn_assigned = sum(1 for v in ch_lookup.values() if v["vpn_config"].strip())
        ch_videos_live = int(scalar("SELECT SUM(COALESCE(video_count, 0)) FROM channels") or 0)

        rt_counts = {str(r[0]): int(r[1]) for r in rows("SELECT status, COUNT(*) FROM render_tasks GROUP BY status")}
        render_stats = {
            "queued": rt_counts.get("QUEUED", 0),
            "processing": rt_counts.get("PROCESSING", 0),
            "done": rt_counts.get("COMPLETED", 0) + rt_counts.get("DONE", 0),
            "error": rt_counts.get("ERROR", 0),
        }

        ut_counts = {str(r[0]): int(r[1]) for r in rows("SELECT status, COUNT(*) FROM upload_tasks GROUP BY status")}
        upload_stats = {
            "queued": ut_counts.get("QUEUED", 0) + ut_counts.get("PENDING", 0),
            "uploading": ut_counts.get("UPLOADING", 0),
            "success": ut_counts.get("SUCCESS", 0),
            "failed": ut_counts.get("FAILED", 0) + ut_counts.get("ERROR", 0),
            "needs_check": ut_counts.get("NEEDS_CHECK", 0),
            "waiting_render": ut_counts.get("WAITING_RENDER", 0),
            "cancelled": ut_counts.get("CANCELLED", 0),
            "due_24h": scalar(
                "SELECT COUNT(*) FROM upload_tasks WHERE status IN ('QUEUED','PENDING') AND schedule_time >= ? AND schedule_time <= ?",
                (now_ts - 3600, now_ts + 86400),
            ),
            "published_24h": scalar(
                "SELECT COUNT(*) FROM upload_tasks WHERE status='SUCCESS' AND COALESCE(uploaded_at, schedule_time, 0) >= ?",
                (now_ts - 86400,),
            ),
            "next": next_tasks,
        }

        iq_counts = {str(r[0]): int(r[1]) for r in rows("SELECT status, COUNT(*) FROM image_queue GROUP BY status")}
        images_stats = {
            "pending": iq_counts.get("pending", 0),
            "processing": iq_counts.get("processing", 0),
            "completed": iq_counts.get("completed", 0),
            "failed": iq_counts.get("failed", 0),
            "library": scalar("SELECT COUNT(*) FROM image_assets"),
        }

        # Tổng hợp chi tiết Chủ đề, Gán kênh, Kịch bản, Video đã gen, Video đăng, Hình gen & Job đang chạy/queue
        mf_st = fscan["mf_jobs_by_state"]
        sr_st = fscan["sr_by_st"]
        ap_st = fscan["ap_plans_by_status"]
        vp_vids = vec_pipe.get("videos") or {}
        muse_vids = fscan["muse_videos_by_st"]
        mf_art = fscan["mf_artifacts_by_type"]

        # Kịch bản đang gen ngay lúc này
        scripts_generating_now = (
            int(mf_st.get("PLANNING", 0))
            + int(mf_st.get("SCRIPTING", 0))
            + int(mf_st.get("SCRIPT_QA", 0))
            + int(sr_st.get("transcribing", 0))
            + int(sr_st.get("writing", 0))
        )
        scripts_total = (
            int(fscan["mf_scripts"])
            + int(fscan["studio_scripts"])
            + int(fscan["sr_with_lines"])
            + int(fscan["catalog_stories"])
            + int(fscan["verified_scripts"])
        )

        # Video đã gen
        matrix_completed = int(mf_st.get("SCHEDULED", 0)) + int(mf_st.get("READY_TO_PUBLISH", 0))
        vector_done = int(sr_st.get("done", 0)) + int(vp_vids.get("done", 0))
        muse_mp4_total = int(fscan["muse_remake_mp4"]) + int(fscan["muse_films_mp4"])
        total_mp4_on_disk = (
            int(studio_rendered)
            + int(fscan["story_remake_mp4"])
            + muse_mp4_total
            + int(fscan["sr_with_mp4"])
            + int(fscan["ks_vector_mp4"])
            + int(fscan["pov_mp4"])
        )

        # Job đang chạy & trong queue
        ap_running = int(ap_st.get("producing", 0)) + int(ap_st.get("starting", 0))
        mf_running = (
            int(mf_st.get("PLANNING", 0))
            + int(mf_st.get("SCRIPTING", 0))
            + int(mf_st.get("SCRIPT_QA", 0))
            + int(mf_st.get("ASSET_QA", 0))
            + int(mf_st.get("RENDERING", 0))
        )
        sr_running = int(sr_st.get("transcribing", 0)) + int(sr_st.get("writing", 0)) + int(sr_st.get("rendering", 0))
        ks_running = int(vp_vids.get("making", 0))
        muse_running = int(muse_vids.get("making", 0))
        vl_running = int(vec_learn.get("generating") or 0) + (1 if vec_learn.get("busy") and not vec_learn.get("generating") else 0)

        jobs_running_total = (
            ap_running
            + mf_running
            + sr_running
            + ks_running
            + muse_running
            + vl_running
            + int(render_stats["processing"])
            + int(upload_stats["uploading"])
            + int(images_stats["processing"])
        )

        ap_queued = int(ap_st.get("planned", 0))
        mf_queued = int(mf_st.get("RETRY_WAIT", 0))
        sr_queued = int(sr_st.get("queued", 0))
        ks_queued = int(vp_vids.get("queued", 0)) + int(vp_vids.get("available", 0))
        muse_queued = int(muse_vids.get("queued", 0))
        vl_queued = int(vec_learn.get("pending") or 0)

        jobs_queued_total = (
            int(upload_stats["queued"])
            + ap_queued
            + sr_queued
            + ks_queued
            + muse_queued
            + vl_queued
            + mf_queued
            + int(render_stats["queued"])
            + int(images_stats["pending"])
        )

        # Hình ảnh đã gen
        img_matrix_scenes = int(mf_art.get("image", 0))
        img_matrix_graphics = int(mf_art.get("canvas", 0)) + int(mf_art.get("svg", 0))
        img_total_generated = img_matrix_scenes + int(fscan["gen_img_disk"]) + int(images_stats["completed"])

        factory_summary = {
            "topics": {
                "total": int(fscan["curated_topics"]) + int(fscan["ai_generated_topics"]) + int(fscan["mf_topics"]),
                "curated": int(fscan["curated_topics"]),
                "ai_generated": int(fscan["ai_generated_topics"]),
                "matrix_ready": int(fscan["mf_topics"]),
                "used_history": int(fscan["ap_used_topics"]),
                "niches_count": int(fscan["niches_count"]),
                "by_niche": fscan["niche_rows"],
            },
            "assignments": {
                "autopilot_mapped": int(fscan["ap_mapped"]),
                "unassigned_autopilot": max(0, total_channels - int(fscan["ap_mapped"])),
                "by_language": fscan["ap_by_lang"],
                "matrix_configs": int(fscan["mf_channels"]),
                "kuaishou_vector_sources": int(vec_pipe.get("sources") or 0),
                "muse_sources": int(fscan["muse_sources"]),
                "pov_sources": int(fscan["pov_sources"]),
                "vpn_assigned": vpn_assigned,
            },
            "scripts": {
                "total": scripts_total,
                "matrix_scripts": int(fscan["mf_scripts"]),
                "studio_scripts": int(fscan["studio_scripts"]),
                "vector_ai_scripts": int(fscan["sr_with_lines"]),
                "catalog_and_verified": int(fscan["catalog_stories"]) + int(fscan["verified_scripts"]),
                "scene_texts": int(mf_art.get("text", 0)),
                "narrations": int(mf_art.get("narration", 0)),
                "generating_now": scripts_generating_now,
            },
            "videos_gen": {
                "total_mp4_on_disk": total_mp4_on_disk,
                "studio_projects": studio_total,
                "studio_rendered": studio_rendered,
                "matrix_completed": matrix_completed,
                "matrix_by_engine": [{"engine": k, "count": v} for k, v in fscan["mf_jobs_by_engine"].items()],
                "vector_remake_done": vector_done,
                "source_remake_mp4": int(fscan["sr_with_mp4"]),
                "kuaishou_vector_done": int(vp_vids.get("done", 0)),
                "story_remake_mp4": int(fscan["story_remake_mp4"]),
                "muse_mp4": muse_mp4_total,
                "pov_and_other_mp4": int(fscan["pov_mp4"]),
                "render_tasks_done": int(render_stats["done"]),
            },
            "videos_pub": {
                "published_tasks": int(upload_stats["success"]),
                "published_24h": int(upload_stats["published_24h"]),
                "live_on_channels": ch_videos_live,
                "tracked_on_channels": tracked_total,
                "queued_to_publish": int(upload_stats["queued"]),
                "due_24h": int(upload_stats["due_24h"]),
                "uploading_now": int(upload_stats["uploading"]),
                "failed": int(upload_stats["failed"]),
                "needs_check": int(upload_stats["needs_check"]),
            },
            "jobs": {
                "running_total": jobs_running_total,
                "queued_total": jobs_queued_total,
                "running_breakdown": {
                    "autopilot_producing": ap_running,
                    "matrix_jobs": mf_running,
                    "vector_remake": sr_running + ks_running,
                    "vector_learner": vl_running,
                    "muse_remake": muse_running,
                    "render_tasks": int(render_stats["processing"]),
                    "uploading": int(upload_stats["uploading"]),
                    "ai_images": int(images_stats["processing"]),
                },
                "queued_breakdown": {
                    "upload_queue": int(upload_stats["queued"]),
                    "autopilot_planned": ap_queued,
                    "source_remake_queue": sr_queued,
                    "kuaishou_vector_available": ks_queued,
                    "muse_queue": muse_queued,
                    "muse_available": int(muse_vids.get("available", 0)),
                    "vector_learner_pending": vl_queued,
                    "matrix_retry_wait": mf_queued,
                    "render_queue": int(render_stats["queued"]),
                    "ai_images_queue": int(images_stats["pending"]),
                },
            },
            "images_gen": {
                "total_generated": img_total_generated,
                "matrix_scene_images": img_matrix_scenes,
                "matrix_graphics": img_matrix_graphics,
                "generated_images_disk": int(fscan["gen_img_disk"]),
                "asset_ledger": int(fscan["asset_ledger_count"]),
                "queue_completed": int(images_stats["completed"]),
                "queue_pending": int(images_stats["pending"]),
                "queue_processing": int(images_stats["processing"]),
                "queue_failed": int(images_stats["failed"]),
                "library_db": int(images_stats["library"]),
            },
        }

        data = {
            "channels": {
                "total": total_channels,
                "monetized": monetized_channels,
                "unmonetized": unmonetized_channels,
                "dead": dead_channels,
                "network_error": net_err_channels,
                "vpn_assigned": vpn_assigned,
                "earned_total": round(scalar("SELECT SUM(earned) FROM channels") or 0, 2),
                "balance_total": round(scalar("SELECT SUM(balance) FROM channels") or 0, 2),
                "checked_today": scalar("SELECT COUNT(*) FROM channels WHERE last_checked >= ?", (today_start,)),
                "followers": int(scalar("SELECT SUM(COALESCE(follower_count, 0)) FROM channels") or 0),
                "views": int(scalar("SELECT SUM(COALESCE(view_count, 0)) FROM channels") or 0),
                "likes": int(scalar("SELECT SUM(COALESCE(like_count, 0)) FROM channels") or 0),
                "videos": ch_videos_live,
                "by_country": [
                    {
                        "country": r[0] or "Khác",
                        "count": int(r[1] or 0),
                        "followers": int(r[2] or 0),
                        "views": int(r[3] or 0),
                    }
                    for r in rows(
                        """SELECT COALESCE(NULLIF(TRIM(country),''), 'Khác') AS ctry,
                                  COUNT(*), SUM(COALESCE(follower_count,0)), SUM(COALESCE(view_count,0))
                           FROM channels GROUP BY ctry ORDER BY COUNT(*) DESC"""
                    )
                ],
            },
            "health": health_summary,
            "render": render_stats,
            "upload": upload_stats,
            "production": {
                "studio_videos": studio_total,
                "studio_rendered": studio_rendered,
                "vector_pipeline": vec_pipe,
                "vector_learner": vec_learn,
                "tracked_videos": {
                    "total": tracked_total,
                    "normal": tracked_normal,
                    "flop": tracked_flop,
                    "low_reach": tracked_low,
                },
            },
            "factory": factory_summary,
            "top_channels": [
                {
                    "id": int(r[0]),
                    "username": r[1] or f"Kênh #{r[0]}",
                    "country": r[2] or "—",
                    "status": r[3] or "—",
                    "followers": int(r[4] or 0),
                    "views": int(r[5] or 0),
                    "likes": int(r[6] or 0),
                    "videos": int(r[7] or 0),
                }
                for r in rows(
                    """SELECT id, username, country, status,
                              COALESCE(follower_count,0), COALESCE(view_count,0),
                              COALESCE(like_count,0), COALESCE(video_count,0)
                       FROM channels
                       WHERE COALESCE(view_count,0) > 0 OR COALESCE(follower_count,0) > 0
                       ORDER BY CASE WHEN COALESCE(status,'') LIKE '%DIE%' THEN 1 ELSE 0 END ASC,
                                COALESCE(view_count,0) DESC, COALESCE(follower_count,0) DESC
                       LIMIT 6"""
                )
            ],
            "top_videos": [
                {
                    "video_id": r[0],
                    "desc": (r[1] or "")[:70],
                    "views": int(r[2] or 0),
                    "likes": int(r[3] or 0),
                    "comments": int(r[4] or 0),
                    "shadowban_status": r[5] or "NORMAL",
                    "video_url": r[6] or "",
                    "channel_id": int(r[7] or 0),
                    "username": r[8] or f"Kênh #{r[7]}",
                    "country": r[9] or "—",
                }
                for r in rows(
                    """SELECT v.video_id, v.desc, COALESCE(v.view_count,0), COALESCE(v.like_count,0),
                              COALESCE(v.comment_count,0), v.shadowban_status, v.video_url,
                              v.channel_id, COALESCE(c.username,''), COALESCE(c.country,'')
                       FROM channel_videos v
                       LEFT JOIN channels c ON c.id = v.channel_id
                       ORDER BY COALESCE(v.view_count,0) DESC
                       LIMIT 6"""
                )
            ],
            "images": images_stats,
            "accounts": {
                "fb_reg": scalar("SELECT COUNT(*) FROM fb_reg_accounts"),
                "fb_live": scalar("SELECT COUNT(*) FROM fb_accounts"),
                "nicks": scalar("SELECT COUNT(*) FROM FacebookAccounts")
                         + scalar("SELECT COUNT(*) FROM TikTokAccounts"),
            },
            "recent_errors": [
                {"kind": "Render", "id": r[0], "message": (r[1] or "")[:120], "at": r[2], "channel_id": None}
                for r in rows(
                    "SELECT id, error_message, created_at FROM render_tasks WHERE status='ERROR' ORDER BY id DESC LIMIT 4"
                )
            ] + [
                {
                    "kind": "Đăng TikTok",
                    "id": r[0],
                    "message": (r[1] or "")[:120],
                    "at": r[2],
                    "channel_id": r[3],
                    "username": r[4] or (f"Kênh #{r[3]}" if r[3] else ""),
                }
                for r in rows(
                    """SELECT u.id, u.error_message, u.created_at, u.channel_id, COALESCE(c.username,'')
                       FROM upload_tasks u
                       LEFT JOIN channels c ON c.id = u.channel_id
                       WHERE u.status IN ('FAILED','ERROR')
                       ORDER BY u.id DESC LIMIT 6"""
                )
            ],
        }
    finally:
        conn.close()
    res_out = {"success": True, "data": data}
    _DASHBOARD_SUMMARY_CACHE.update({"key": db_key, "at": time.monotonic(), "res": res_out})
    return res_out


def _stats_bucket(rows, label_key="label"):
    """Chuẩn hoá kết quả GROUP BY thành danh sách có nhãn và số lượng."""
    return [{label_key: (r[0] or "(trống)"), "count": r[1]} for r in rows]


@router.get("/api/stats/accounts")
def api_stats_accounts(days: int = 30):
    """Thống kê toàn bộ tài khoản TikTok: cơ cấu, khán giả, tăng trưởng, nội dung.

    Tiền tệ được gom theo từng mã thay vì cộng gộp: bảng `channels` giữ mỗi kênh
    một `currency` riêng (EUR, GBP, KRW…) nên một phép SUM duy nhất sẽ ra con số
    vô nghĩa. Ứng dụng không có nguồn tỷ giá nào, vì vậy không quy đổi và cũng
    không tự gắn ký hiệu "$" cho số tiền của kênh khác vùng.
    """
    days = max(1, min(int(30 if days is None else days), 365))
    since = int(time.time()) - days * 86400
    today_start = int(time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d")))
    conn = connect_db(paths.DB_PATH)

    def rows(sql, params=()):
        try:
            return conn.execute(sql, params).fetchall()
        except Exception:
            return []

    def scalar(sql, params=(), default=0):
        row = rows(sql, params)
        if not row or row[0][0] is None:
            return default
        return row[0][0]

    try:
        totals = {
            "channels": scalar("SELECT COUNT(*) FROM channels"),
            "monetized": scalar("SELECT COUNT(*) FROM channels WHERE status LIKE '%BKT%' AND status NOT LIKE '%CHƯA%'"),
            "dead": scalar("SELECT COUNT(*) FROM channels WHERE status LIKE '%DIE%'"),
            "never_checked": scalar("SELECT COUNT(*) FROM channels WHERE COALESCE(last_checked, 0) = 0"),
            "checked_today": scalar("SELECT COUNT(*) FROM channels WHERE last_checked >= ?", (today_start,)),
            "kyc_done": scalar("SELECT COUNT(*) FROM channels WHERE kyc NOT IN ('No', '', 'no')"),
            "vpn_assigned": scalar("SELECT COUNT(*) FROM channels WHERE COALESCE(vpn_config, '') <> ''"),
            "with_profile": scalar("SELECT COUNT(*) FROM channels WHERE COALESCE(profile_dir, '') <> ''"),
        }

        ch_cols = {r[1] for r in rows("PRAGMA table_info(channels)")}
        has_vm = "views_month" in ch_cols
        vm_sql = "COALESCE(SUM(views_month), 0)" if has_vm else "0"
        audience_row = rows(
            f"""SELECT COALESCE(SUM(follower_count), 0), COALESCE(SUM(like_count), 0),
                       COALESCE(SUM(view_count), 0), COALESCE(SUM(video_count), 0), {vm_sql}
                FROM channels"""
        )
        f, l, v, vid, v30_ch = audience_row[0] if audience_row else (0, 0, 0, 0, 0)
        cut_30d = int(time.time()) - 30 * 86400
        v30_cv_total = int(scalar(
            "SELECT COALESCE(SUM(COALESCE(view_count, 0)), 0) FROM channel_videos "
            "WHERE COALESCE(create_time, 0) >= ?",
            (cut_30d,),
        ) or 0)
        audience = {
            "followers": int(f or 0),
            "likes": int(l or 0),
            "views": int(v or 0),
            "views_30d": max(int(v30_ch or 0), v30_cv_total),
            "videos": int(vid or 0),
            "avg_followers": round((f or 0) / totals["channels"], 1) if totals["channels"] else 0,
        }

        # Mỗi mã tiền tệ một dòng. "#" là giá trị mặc định khi kênh chưa quét ra tiền tệ.
        money = [
            {
                "currency": r[0] or "#",
                "channels": r[1],
                "earned": round(r[2] or 0, 2),
                "balance": round(r[3] or 0, 2),
                "avg_rpm": round(r[4] or 0, 2),
            }
            for r in rows(
                """SELECT currency, COUNT(*), SUM(earned), SUM(balance), AVG(rpm)
                   FROM channels GROUP BY currency ORDER BY SUM(earned) DESC"""
            )
        ]

        by_status = _stats_bucket(rows(
            "SELECT status, COUNT(*) FROM channels GROUP BY status ORDER BY COUNT(*) DESC"
        ), "status")
        by_country = [
            {
                "country": r[0] or "(trống)",
                "count": r[1],
                "followers": int(r[2] or 0),
                "views": int(r[3] or 0),
                "monetized": r[4],
            }
            for r in rows(
                """SELECT country, COUNT(*), SUM(follower_count), SUM(view_count),
                          SUM(CASE WHEN status LIKE '%BKT%' AND status NOT LIKE '%CHƯA%' THEN 1 ELSE 0 END)
                   FROM channels GROUP BY country ORDER BY COUNT(*) DESC"""
            )
        ]
        by_publisher = _stats_bucket(rows(
            "SELECT COALESCE(NULLIF(publisher, ''), 'Chưa gán'), COUNT(*) FROM channels GROUP BY 1 ORDER BY COUNT(*) DESC"
        ), "publisher")

        # Chuỗi theo ngày: mỗi kênh chỉ lấy mốc cuối cùng trong ngày rồi mới cộng lại,
        # nếu không thì một ngày quét nhiều lần sẽ nhân đôi số follower.
        series = [
            {
                "day": r[0],
                "followers": int(r[1] or 0),
                "views": int(r[2] or 0),
                "likes": int(r[3] or 0),
                "channels": r[4],
            }
            for r in rows(
                """SELECT day, SUM(follower_count), SUM(view_count), SUM(like_count), COUNT(*)
                   FROM (
                       SELECT date(captured_ts, 'unixepoch', 'localtime') AS day,
                              channel_id,
                              MAX(captured_ts) AS ts,
                              follower_count, view_count, like_count
                       FROM channel_metrics_history
                       WHERE captured_ts >= ?
                       GROUP BY day, channel_id
                   )
                   GROUP BY day ORDER BY day ASC""",
                (since,),
            )
        ]
        growth = {}
        if len(series) >= 2:
            first, last = series[0], series[-1]
            growth = {
                "followers": last["followers"] - first["followers"],
                "views": last["views"] - first["views"],
                "likes": last["likes"] - first["likes"],
                "from_day": first["day"],
                "to_day": last["day"],
            }

        top_channels = [
            {
                "id": r[0], "username": r[1] or "", "note": r[2] or "", "status": r[3] or "",
                "country": r[4] or "", "followers": int(r[5] or 0), "views": int(r[6] or 0),
                "videos": int(r[7] or 0),
            }
            for r in rows(
                """SELECT id, username, note, status, country, follower_count, view_count, video_count
                   FROM channels ORDER BY follower_count DESC, view_count DESC LIMIT 10"""
            )
        ]

        videos = {
            "total": scalar("SELECT COUNT(*) FROM channel_videos"),
            "channels_with_videos": scalar("SELECT COUNT(DISTINCT channel_id) FROM channel_videos"),
            "prohibited": scalar("SELECT COUNT(*) FROM channel_videos WHERE is_prohibited=1"),
            "reviewing": scalar("SELECT COUNT(*) FROM channel_videos WHERE is_reviewing=1"),
            "not_original": scalar("SELECT COUNT(*) FROM channel_videos WHERE is_original=0"),
            "by_shadowban": _stats_bucket(rows(
                "SELECT shadowban_status, COUNT(*) FROM channel_videos GROUP BY shadowban_status ORDER BY COUNT(*) DESC"
            ), "shadowban"),
            "top": [
                {
                    "video_id": r[0], "desc": (r[1] or "")[:80], "views": int(r[2] or 0),
                    "likes": int(r[3] or 0), "comments": int(r[4] or 0), "shares": int(r[5] or 0),
                    "channel_id": r[6], "url": r[7] or "",
                }
                for r in rows(
                    """SELECT video_id, desc, view_count, like_count, comment_count, share_count,
                              channel_id, video_url
                       FROM channel_videos ORDER BY view_count DESC LIMIT 10"""
                )
            ],
        }

        # Kênh lâu chưa quét nhất — đây là việc cần làm, không phải số liệu trang trí.
        stale = [
            {
                "id": r[0], "username": r[1] or "", "note": r[2] or "",
                "last_checked": int(r[3] or 0), "status": r[4] or "",
            }
            for r in rows(
                """SELECT id, username, note, last_checked, status FROM channels
                   ORDER BY COALESCE(last_checked, 0) ASC LIMIT 8"""
            )
        ]

        # Radar tiến độ BKT (mốc 10.000 follower + 100.000 view 30 ngày) cho kênh chưa BKT và chưa chết.
        v30_by_ch = {
            int(r[0]): int(r[1] or 0)
            for r in rows(
                "SELECT channel_id, COALESCE(SUM(COALESCE(view_count, 0)), 0) FROM channel_videos "
                "WHERE COALESCE(create_time, 0) >= ? GROUP BY channel_id",
                (cut_30d,),
            )
            if r[0] is not None
        }
        vm_col = "COALESCE(views_month, 0)" if has_vm else "0"
        bkt_candidates = []
        for r in rows(
            f"""SELECT id, username, note, country, status, COALESCE(follower_count, 0),
                       COALESCE(view_count, 0), {vm_col}
                FROM channels
                WHERE COALESCE(status, '') NOT LIKE '%DIE%'
                  AND UPPER(COALESCE(status, '')) NOT LIKE '%THÙNG RÁC%'
                  AND NOT (COALESCE(status, '') LIKE '%BKT%' AND COALESCE(status, '') NOT LIKE '%CHƯA%')
                  AND (COALESCE(follower_count, 0) > 0 OR COALESCE(view_count, 0) > 0 OR {vm_col} > 0)"""
        ):
            fc = int(r[5] or 0)
            v30 = max(int(r[7] or 0), v30_by_ch.get(int(r[0]), 0))
            vc = v30 if v30 > 0 else int(r[6] or 0)
            f_pct = min(100.0, round(fc / 10000.0 * 100, 1))
            v_pct = min(100.0, round(vc / 100000.0 * 100, 1))
            prog = round((f_pct + v_pct) / 2.0, 1)
            bkt_candidates.append({
                "id": r[0], "username": r[1] or "", "note": r[2] or "", "country": r[3] or "",
                "status": r[4] or "", "followers": fc, "views": vc, "views_30d": v30,
                "follower_pct": f_pct, "view_pct": v_pct, "bkt_progress": prog,
            })
        bkt_candidates.sort(key=lambda x: (x["bkt_progress"], x["followers"], x["views"]), reverse=True)
        bkt_candidates = bkt_candidates[:8]

        # Radar tăng trưởng nhanh trong 24–48 giờ gần nhất từ channel_metrics_history.
        window_ts = int(time.time()) - 2 * 86400
        fastest_growing = []
        for r in rows(
            """SELECT c.id, c.username, c.note, c.country, c.status,
                      COALESCE(c.follower_count, 0), COALESCE(c.view_count, 0),
                      h.base_followers, h.base_views
               FROM channels c
               JOIN (
                   SELECT m1.channel_id, m1.follower_count AS base_followers, m1.view_count AS base_views
                   FROM channel_metrics_history m1
                   JOIN (
                       SELECT channel_id, MIN(captured_ts) AS min_ts
                       FROM channel_metrics_history
                       WHERE captured_ts >= ?
                       GROUP BY channel_id
                   ) m2 ON m1.channel_id = m2.channel_id AND m1.captured_ts = m2.min_ts
                   GROUP BY m1.channel_id
               ) h ON h.channel_id = c.id""",
            (window_ts,),
        ):
            cur_f, cur_v = int(r[5] or 0), int(r[6] or 0)
            df = max(0, cur_f - int(r[7] or 0))
            dv = max(0, cur_v - int(r[8] or 0))
            if df > 0 or dv > 0:
                fastest_growing.append({
                    "id": r[0], "username": r[1] or "", "note": r[2] or "", "country": r[3] or "",
                    "status": r[4] or "", "followers": cur_f, "views": cur_v,
                    "delta_followers": df, "delta_views": dv,
                })
        fastest_growing.sort(key=lambda x: (x["delta_followers"] * 20 + x["delta_views"], x["delta_views"]), reverse=True)
        fastest_growing = fastest_growing[:8]

        radar = {
            "bkt_candidates": bkt_candidates,
            "fastest_growing_24h": fastest_growing,
        }
    finally:
        conn.close()

    return {
        "success": True,
        "data": {
            "days": days,
            "totals": totals,
            "audience": audience,
            "money": money,
            "by_status": by_status,
            "by_country": by_country,
            "by_publisher": by_publisher,
            "series": series,
            "growth": growth,
            "top_channels": top_channels,
            "videos": videos,
            "stale": stale,
            "radar": radar,
        },
    }


class ChannelRestRequest(BaseModel):
    days: float = 1.0
    reason: str = "ngâm đúng VPN 24h (thủ công)"


class BulkChannelHealthRequest(BaseModel):
    channel_ids: list[int]
    action: str  # "rest" | "release" | "soak" | "set_publisher" | "set_note"
    days: float = 1.0
    reason: str = "ngâm đúng VPN 24h (hàng loạt)"
    value: str = ""


@router.get("/api/channels/health")
def api_channels_health(refresh: bool = False):
    """Tổng hợp trạng thái Shadowban / Ngâm VPN / Sống ổn cho toàn bộ kênh (ưu tiên đọc cache RAM 25s trừ khi refresh=true)."""
    from bkt_web import account_pacing

    if not refresh:
        _CACHE_STATS["health_hits"] += 1
        return account_pacing.get_cached_health_snapshot(max_age_sec=25.0)
    conn = connect_db(paths.DB_PATH)
    try:
        return account_pacing.export_health_snapshot(conn=conn)
    finally:
        conn.close()


@router.get("/api/channels/build-audit")
def api_channels_build_audit():
    """Kiểm toán toàn đội kênh & độ phủ Cache (100% SQLite nội bộ — 0 gọi API ngoài):
    - Độ phủ Cache Video & Metadata (số kênh đã có cache vs thiếu cache)
    - Xung đột lịch đăng cùng VPN (VPN Collision Detector)
    - Top kênh tiệm cận BKT kèm Điểm Tín Nhiệm (Trust Score 0-100)
    - Thống kê số lượt gọi API ngoài đã tiết kiệm được
    """
    from bkt_web import account_pacing

    audit = account_pacing.fleet_cache_and_build_audit()
    audit["runtime_cache"] = {
        **_CACHE_STATS,
        "studio_entries": len(_STUDIO_DATA_CACHE),
        "guest_entries": len(_GUEST_SCAN_CACHE),
    }
    return audit


class ResolveVpnCollisionsRequest(BaseModel):
    min_gap_minutes: int = 25


@router.post("/api/channels/resolve-vpn-collisions")
def api_channels_resolve_vpn_collisions(req: ResolveVpnCollisionsRequest | None = None):
    """Tự động giãn cách các lịch đăng QUEUED của các kênh dùng chung 1 vpn_config tối thiểu 25 phút (chống trùng IP đăng bài cùng lúc)."""
    from bkt_web import account_pacing

    gap = max(10, min(180, int((req.min_gap_minutes if req else 25) or 25)))
    res = account_pacing.resolve_vpn_schedule_collisions(min_gap_minutes=gap)
    return {
        "ok": True,
        **res,
        "message": (
            f"Đã tự động giãn cách {res['moved_tasks']} lịch đăng trên {res['vpns_adjusted']} cụm VPN (cách nhau ≥{gap} phút)"
            if res["moved_tasks"] > 0
            else "Không có xung đột lịch đăng nào trên cùng VPN cần giãn cách"
        ),
    }


@router.post("/api/cache/clear")
def api_cache_clear():
    """Xoá bộ nhớ đệm RAM (Studio, Guest Scan, Health Snapshot) khi người dùng muốn làm mới hoàn toàn."""
    from bkt_web import account_pacing

    n_studio = len(_STUDIO_DATA_CACHE)
    n_guest = len(_GUEST_SCAN_CACHE)
    _STUDIO_DATA_CACHE.clear()
    _GUEST_SCAN_CACHE.clear()
    account_pacing._HEALTH_MEM_CACHE.clear()
    return {
        "ok": True,
        "cleared_studio": n_studio,
        "cleared_guest": n_guest,
        "message": f"Đã làm sạch bộ nhớ đệm ({n_studio} phiên Studio, {n_guest} phiên Guest)",
    }


class AutoUploadToggleRequest(BaseModel):
    enabled: StrictBool


@router.get("/api/channels/auto-upload-status")
def api_auto_upload_status():
    from bkt_web import account_pacing

    with closing(connect_db(paths.DB_PATH)) as conn:
        account_pacing.ensure_auto_upload_schema(conn)
        return {"ok": True, **account_pacing.get_auto_upload_status(conn)}


@router.post("/api/channels/auto-upload-global")
def api_toggle_global_auto_upload(req: AutoUploadToggleRequest):
    from bkt_web import account_pacing

    with closing(connect_db(paths.DB_PATH)) as conn:
        account_pacing.set_global_auto_upload(req.enabled, conn)
        return {"ok": True, **account_pacing.get_auto_upload_status(conn),
                "message": "Đã bật tự upload toàn hệ thống" if req.enabled else "Đã tắt tự upload toàn hệ thống"}


@router.post("/api/channels/{ch_id:int}/auto-upload")
def api_toggle_channel_auto_upload(ch_id: int, req: AutoUploadToggleRequest):
    from bkt_web import account_pacing

    if not 0 < ch_id < 2**63:
        raise HTTPException(400, "ID kênh không hợp lệ")
    with closing(connect_db(paths.DB_PATH)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("SELECT 1 FROM channels WHERE id=?", (ch_id,)).fetchone():
            raise HTTPException(404, "Không tìm thấy kênh")
        account_pacing.set_channel_auto_upload(ch_id, req.enabled, conn)
        status = account_pacing.get_auto_upload_status(conn)
    return {"ok": True, **status, "channel_id": ch_id,
            "enabled": ch_id not in status["paused_channel_ids"],
            "effective_enabled": status["global_enabled"] and ch_id not in status["paused_channel_ids"],
            "message": f"Đã lưu chế độ tự upload cho kênh #{ch_id}"}


class TrashDeadChannelsRequest(BaseModel):
    expected_channel_ids: Optional[list[StrictInt]] = None


@router.post("/api/channels/trash-dead")
def api_trash_dead_channels(req: Optional[TrashDeadChannelsRequest] = Body(default=None)):
    from bkt_web import account_pacing

    expected = req.expected_channel_ids if req else None
    if expected is not None and any(not 0 < cid < 2**63 for cid in expected):
        raise HTTPException(400, "ID kênh xác nhận không hợp lệ")
    with closing(connect_db(paths.DB_PATH)) as conn:
        try:
            res = account_pacing.trash_dead_channels(conn, expected_channel_ids=expected)
        except account_pacing.TrashBatchMismatchError as exc:
            raise HTTPException(409, f"Danh sách kênh DIE vừa thay đổi ({len(exc.actual_ids)} hiện tại, "
                                     f"{len(exc.expected_ids)} đã xác nhận) — vui lòng tải lại danh sách") from exc
        try:
            summary = account_pacing.export_health_snapshot(conn=conn)
        except Exception:
            summary = {}
    return {"ok": True, **res, "summary": {k: v for k, v in summary.items() if k != "channels"},
            "message": f"Đã chuyển {res['trashed_count']} kênh DIE vào Thùng rác"}


class ChannelPacingRequest(BaseModel):
    mode: str = "auto"
    reslot: bool = True


@router.post("/api/channels/optimize-fleet")
def api_channels_optimize_fleet():
    """Tối ưu toàn đội kênh 1-Click: tự ngâm 24h acc Shadowban, rải lại lịch giờ vàng và xuất báo cáo xây kênh."""
    from bkt_web import account_pacing

    res = account_pacing.optimize_fleet()
    return {
        **res,
        "message": (
            f"Đã tối ưu đội kênh: Ngâm 24h {res['quarantined_sb']} acc SB · "
            f"Rải lại giờ vàng {res['reslotted_tasks']} task · "
            f"Phát hiện {res['starved_channels']} acc sạch đang rỗng hàng đợi"
        ),
    }


@router.post("/api/channels/bulk-health")
def api_channels_bulk_health(req: BulkChannelHealthRequest):
    """Thao tác hàng loạt cho danh sách kênh: ngâm VPN 24h, gỡ ngâm, chỉnh nhịp đăng, rải lại giờ vàng, đảo feed soak, đổi nguồn hoặc ghi chú."""
    from bkt_web import account_pacing

    ids = sorted({int(x) for x in (req.channel_ids or []) if int(x) > 0})
    if not ids:
        raise HTTPException(status_code=400, detail="Chưa chọn kênh nào")
    act = (req.action or "").strip().lower()
    if act == "rest":
        days = max(0.1, min(float(req.days or 1.0), 30.0))
        account_pacing.set_rest(ids, days=days, reason=req.reason or "ngâm đúng VPN 24h")
        summary = account_pacing.export_health_snapshot()
        return {
            "ok": True,
            "count": len(ids),
            "message": f"Đã đưa {len(ids)} kênh vào ngâm VPN {int(round(days * 24))}h",
            "summary": summary,
        }
    if act == "release":
        n = account_pacing.release(ids, reslot=True)
        summary = account_pacing.export_health_snapshot()
        return {
            "ok": True,
            "count": n,
            "message": f"Đã mở khoá ngâm VPN và xếp lại lịch đăng cho {len(ids)} kênh",
            "summary": summary,
        }
    if act == "set_pacing":
        mode = (req.value or "auto").strip()
        account_pacing.set_pacing(ids, mode=mode)
        moved = account_pacing.reslot_channels(ids)
        summary = account_pacing.export_health_snapshot()
        label = account_pacing.PACING_PRESETS.get(mode, (0, 0, mode))[2]
        return {
            "ok": True,
            "count": len(ids),
            "reslotted": moved,
            "message": f"Đã đặt nhịp đăng '{label}' cho {len(ids)} kênh (rải lại {moved} task giờ vàng)",
            "summary": summary,
        }
    if act == "reslot":
        moved = account_pacing.reslot_channels(ids)
        summary = account_pacing.export_health_snapshot()
        return {
            "ok": True,
            "count": len(ids),
            "reslotted": moved,
            "message": f"Đã rải lại {moved} video chờ đăng của {len(ids)} kênh vào đúng khung giờ vàng bản địa",
            "summary": summary,
        }
    if act == "soak":
        soaked = 0
        for cid in ids[:35]:
            if account_pacing.soak_channel_on_vpn(cid).get("ok"):
                soaked += 1
        summary = account_pacing.export_health_snapshot()
        return {
            "ok": True,
            "count": soaked,
            "message": f"Đã chạy soak VPN cho {soaked}/{min(len(ids), 35)} kênh",
            "summary": summary,
        }
    if act in ("set_publisher", "set_note"):
        col = "publisher" if act == "set_publisher" else "note"
        val = (req.value or "").strip()[:500]
        conn = connect_db(paths.DB_PATH)
        try:
            ph = ",".join("?" for _ in ids)
            conn.execute(f"UPDATE channels SET {col}=? WHERE id IN ({ph})", [val, *ids])
            conn.commit()
        finally:
            conn.close()
        return {
            "ok": True,
            "count": len(ids),
            "message": f"Đã cập nhật {col} cho {len(ids)} kênh",
        }
    raise HTTPException(status_code=400, detail=f"Thao tác không hợp lệ: {act}")


def _bg_soak_and_export(ch_id: int) -> None:
    from bkt_web import account_pacing
    try:
        account_pacing.soak_channel_on_vpn(ch_id)
        account_pacing.export_health_snapshot()
    except Exception:
        pass


@router.post("/api/channels/{ch_id}/pacing")
def api_channel_set_pacing(ch_id: int, req: ChannelPacingRequest):
    """Đặt chế độ nhịp đăng xây kênh cho 1 kênh và rải lại lịch giờ vàng."""
    from bkt_web import account_pacing

    mode = (req.mode or "auto").strip()
    account_pacing.set_pacing([ch_id], mode=mode)
    moved = account_pacing.reslot_channels([ch_id]) if req.reslot else 0
    summary = account_pacing.export_health_snapshot()
    label = account_pacing.PACING_PRESETS.get(mode, (0, 0, mode))[2]
    return {
        "ok": True,
        "reslotted": moved,
        "message": f"Đã đặt nhịp đăng '{label}' cho kênh #{ch_id}" + (f" (rải lại {moved} video giờ vàng)" if moved else ""),
        "health": summary["channels"].get(str(ch_id)),
    }


@router.post("/api/channels/{ch_id}/rest")
def api_channel_set_rest(ch_id: int, req: ChannelRestRequest, bg: BackgroundTasks):
    """Đưa kênh vào chế độ nghỉ & ngâm đúng VPN (mặc định 24h)."""
    from bkt_web import account_pacing

    days = max(0.1, min(float(req.days or 1.0), 30.0))
    account_pacing.set_rest([ch_id], days=days, reason=req.reason or "ngâm đúng VPN 24h")
    summary = account_pacing.export_health_snapshot()
    bg.add_task(_bg_soak_and_export, ch_id)
    return {
        "ok": True,
        "message": f"Đã đưa kênh #{ch_id} vào chế độ ngâm VPN {int(round(days * 24))}h",
        "health": summary["channels"].get(str(ch_id)),
    }


@router.post("/api/channels/{ch_id}/release")
def api_channel_release_rest(ch_id: int):
    """Gỡ kênh khỏi chế độ nghỉ/ngâm VPN và xếp lại lịch đăng sớm nhất."""
    from bkt_web import account_pacing

    account_pacing.release([ch_id], reslot=True)
    summary = account_pacing.export_health_snapshot()
    return {
        "ok": True,
        "message": f"Đã gỡ ngâm VPN và mở lại lịch đăng cho kênh #{ch_id}",
        "health": summary["channels"].get(str(ch_id)),
    }


@router.post("/api/channels/{ch_id}/soak-vpn")
def api_channel_soak_now(ch_id: int, bg: BackgroundTasks):
    """Chạy ngay 1 lượt đảo feed / đọc thông báo qua đúng VPN của kênh."""
    bg.add_task(_bg_soak_and_export, ch_id)
    return {
        "ok": True,
        "message": f"Đang kích hoạt phiên đảo feed Soak VPN ngầm cho kênh #{ch_id}",
    }


def _bg_soak_due_cluster() -> None:
    from bkt_web import account_pacing
    try:
        account_pacing.soak_due_channels(min_interval_sec=300, max_channels=40)
    except Exception:
        pass


@router.post("/api/channels/soak-due")
def api_channels_soak_due(bg: BackgroundTasks):
    """Kích hoạt ngâm VPN theo cụm cho toàn bộ các kênh đang trong chế độ nghỉ 24h."""
    bg.add_task(_bg_soak_due_cluster)
    return {
        "ok": True,
        "message": "Đang chạy ngầm phiên đảo feed Soak VPN gom theo cụm VPN cho các kênh đang nghỉ 24h",
    }


class HookMutateRequest(BaseModel):
    topic: str = ""
    target_category_id: Optional[int] = None
    country: str = "DE"
    duration_sec: int = 65


@router.post("/api/tiktok-metadata/mutate-hooks")
def api_mutate_viral_hooks(req: HookMutateRequest):
    """Tạo 6 biến thể Hook & Caption tâm lý học đa ngôn ngữ + xoay vòng Hashtag chống trùng lặp giữa các kênh (0 API)."""
    from bkt_web import tiktok_metadata
    return tiktok_metadata.mutate_viral_hooks(
        topic=req.topic,
        target_category_id=req.target_category_id,
        country=req.country,
        duration_sec=req.duration_sec,
    )


@router.get("/api/channels/viral-dna-lab")
def api_channels_viral_dna_lab(refresh: bool = False):
    """Phòng Lab Độc Lạ: Giải phẫu DNA Viral nội bộ, Ma trận Mỏ Vàng Ngách Con, Radar Chống Đụng Hàng & Máy Mô Phỏng Doanh Thu BKT (0 API)."""
    from bkt_web import account_pacing
    return account_pacing.analyze_fleet_viral_dna(force_refresh=refresh)


class ProfileValidateUsernameRequest(BaseModel):
    username: str = ""


class ProfileAvatarGenRequest(BaseModel):
    label_text: str = ""
    theme: str = "neon_cyber"
    subtitle: str = ""
    country: str = ""
    category_id: int = 116
    seed: str | None = None
    uploaded_data_url: str | None = None
    save_to_static: bool = False


class ProfileAvatarUpdateRequest(BaseModel):
    avatar_data_url: str | None = None
    avatar_theme: str | None = None
    avatar_label: str | None = None
    avatar_subtitle: str | None = None
    apply_live: bool = False


class ProfileUsernameUpdateRequest(BaseModel):
    new_username: str | None = None
    new_nickname: str | None = None
    new_bio: str | None = None
    apply_live: bool = False


class ProfileUpdateRequest(BaseModel):
    action: str | None = "all"  # "avatar" | "username" | "all"
    new_username: str | None = None
    new_nickname: str | None = None
    new_bio: str | None = None
    avatar_data_url: str | None = None
    avatar_theme: str | None = None
    avatar_label: str | None = None
    avatar_subtitle: str | None = None
    apply_live: bool = False


@router.get("/api/channels/{ch_id}/profile-ops/suggestions")
def api_channel_profile_suggestions(ch_id: int, category_id: int | None = None, country: str = ""):
    """Lấy thông tin hồ sơ hiện tại của kênh + 8 gợi ý (Username, Nickname, Bio, Theme Avatar) chuẩn SEO theo ngách & quốc gia (0 API)."""
    from bkt_web import tiktok_profile_ops

    conn = connect_db(paths.DB_PATH)
    try:
        row = conn.execute(
            "SELECT id, COALESCE(username, ''), COALESCE(nickname, ''), "
            "COALESCE(original_country, ''), COALESCE(country, ''), COALESCE(note, ''), "
            "COALESCE(vpn_config, ''), COALESCE(cookie, '') "
            "FROM channels WHERE id=?",
            (ch_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy kênh")
        ch_country = (country or row[3] or row[4] or "DE").strip().upper()
        dom_cat = category_id
        if not dom_cat:
            cat_row = conn.execute(
                "SELECT category_type, COUNT(*) AS cnt FROM channel_videos "
                "WHERE channel_id=? AND category_type IS NOT NULL AND category_type > 0 "
                "GROUP BY category_type ORDER BY cnt DESC LIMIT 1",
                (ch_id,),
            ).fetchone()
            dom_cat = int(cat_row[0]) if cat_row and cat_row[0] else 116

        pack = tiktok_profile_ops.suggest_profile_identities(
            country=ch_country,
            category_id=dom_cat,
            current_username=row[1],
            current_nickname=row[2],
            count=8,
            conn=conn,
            exclude_channel_id=ch_id,
        )
    finally:
        conn.close()

    avatar_file = tiktok_profile_ops.AVATAR_DIR / f"ch_{int(ch_id)}.png"
    avatar_url = f"/static/channel_avatars/ch_{int(ch_id)}.png?v={int(avatar_file.stat().st_mtime)}" if avatar_file.exists() else None
    return {
        "channel_id": ch_id,
        "username": row[1],
        "nickname": row[2],
        "country": ch_country,
        "category_id": dom_cat,
        "note": row[5],
        "has_vpn": bool(str(row[6]).strip()),
        "has_cookie": bool(str(row[7]).strip()),
        "avatar_url": avatar_url,
        **pack,
    }


@router.post("/api/channels/{ch_id}/profile-ops/validate-username")
def api_channel_validate_username(ch_id: int, req: ProfileValidateUsernameRequest):
    """Kiểm tra cú pháp TikTok uniqueId + chống trùng lặp với các kênh khác trong hệ thống (0 API)."""
    from bkt_web import tiktok_profile_ops

    conn = connect_db(paths.DB_PATH)
    try:
        return tiktok_profile_ops.validate_tiktok_username(
            req.username,
            conn=conn,
            exclude_channel_id=ch_id,
        )
    finally:
        conn.close()


@router.post("/api/channels/{ch_id}/profile-ops/generate-avatar")
def api_channel_generate_avatar(ch_id: int, req: ProfileAvatarGenRequest):
    """Tạo Avatar thương hiệu độc bản 800×800 PNG (0 API) hoặc chuẩn hóa ảnh tải lên cho kênh."""
    from bkt_web import tiktok_profile_ops

    if req.uploaded_data_url:
        try:
            res = tiktok_profile_ops.normalize_uploaded_avatar(
                req.uploaded_data_url,
                channel_id=ch_id,
                save_to_static=req.save_to_static,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Ảnh tải lên không hợp lệ: {exc}") from exc
    else:
        res = tiktok_profile_ops.generate_channel_avatar_png(
            channel_id=ch_id,
            label_text=req.label_text or f"CH{ch_id}",
            country=req.country or "DE",
            category_id=req.category_id or 116,
            theme=req.theme or "neon_cyber",
            subtitle=req.subtitle or req.country or "STUDIO",
            seed=req.seed or str(time.time_ns()),
            save_to_static=req.save_to_static,
        )
    return {k: v for k, v in res.items() if k != "png_bytes"}


def _prepare_channel_avatar_bytes(
    ch_id: int,
    *,
    avatar_data_url: str | None,
    avatar_theme: str | None,
    avatar_label: str | None,
    avatar_subtitle: str | None,
    fallback_label: str,
    ch_country: str,
    require_avatar: bool = False,
) -> tuple[bytes | None, dict | None]:
    """Chuẩn bị PNG bytes 800×800 cho Avatar từ ảnh tải lên, theme thiết kế hoặc file đã lưu sẵn."""
    from bkt_web import tiktok_profile_ops

    if avatar_data_url:
        try:
            avatar_meta = tiktok_profile_ops.normalize_uploaded_avatar(
                avatar_data_url,
                channel_id=ch_id,
                save_to_static=True,
            )
            return avatar_meta["png_bytes"], avatar_meta
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Dữ liệu ảnh Avatar không hợp lệ: {exc}") from exc
    if avatar_theme:
        avatar_meta = tiktok_profile_ops.generate_channel_avatar_png(
            channel_id=ch_id,
            label_text=avatar_label or fallback_label or f"C{ch_id}",
            country=ch_country,
            theme=avatar_theme,
            subtitle=avatar_subtitle or ch_country,
            save_to_static=True,
        )
        return avatar_meta["png_bytes"], avatar_meta
    if require_avatar:
        avatar_file = tiktok_profile_ops.AVATAR_DIR / f"ch_{int(ch_id)}.png"
        if avatar_file.exists():
            raw = avatar_file.read_bytes()
            return raw, {
                "static_url": f"/static/channel_avatars/ch_{int(ch_id)}.png?v={int(avatar_file.stat().st_mtime)}",
                "dhash": tiktok_profile_ops._compute_dhash_from_image(
                    tiktok_profile_ops.Image.open(tiktok_profile_ops.io.BytesIO(raw))
                ),
            }
        # Nếu chưa có file sẵn, sinh mặc định theo theme neon_cyber
        avatar_meta = tiktok_profile_ops.generate_channel_avatar_png(
            channel_id=ch_id,
            label_text=avatar_label or fallback_label or f"C{ch_id}",
            country=ch_country,
            theme="neon_cyber",
            subtitle=avatar_subtitle or ch_country,
            save_to_static=True,
        )
        return avatar_meta["png_bytes"], avatar_meta
    return None, None


def _invalidate_channel_profile_caches(ch_id: int, *usernames: str | None) -> None:
    from bkt_web import account_pacing

    for k in [k for k in _STUDIO_DATA_CACHE if len(k) > 1 and k[1] == int(ch_id)]:
        _STUDIO_DATA_CACHE.pop(k, None)
    for u in {str(x or "").strip().lower() for x in usernames if x}:
        if u:
            for k in [k for k in _GUEST_SCAN_CACHE if len(k) > 1 and k[1] == u]:
                _GUEST_SCAN_CACHE.pop(k, None)
    getattr(account_pacing, "_HEALTH_MEM_CACHE", {}).clear()
    getattr(account_pacing, "_VIRAL_LAB_CACHE", {}).clear()


@router.post("/api/channels/{ch_id}/profile-ops/update-avatar")
async def api_channel_update_avatar(ch_id: int, req: ProfileAvatarUpdateRequest):
    """Action 1 (Độc lập): Chỉ đổi Avatar 800×800 cho kênh (không can thiệp Username, Nickname hay Bio).
    - `apply_live=False`: Lưu Avatar chuẩn bị nội bộ vào `/static/channel_avatars/ch_{id}.png` (0s).
    - `apply_live=True`: Mở trình duyệt qua WireGuard VPN riêng của kênh và cập nhật riêng Avatar trên TikTok.
    """
    from bkt_web import tiktok_profile_ops

    conn = connect_db(paths.DB_PATH)
    try:
        row = conn.execute(
            "SELECT id, COALESCE(username, ''), COALESCE(nickname, ''), COALESCE(original_country, ''), COALESCE(country, '') "
            "FROM channels WHERE id=?",
            (ch_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy kênh")
        current_username = str(row[1] or "").strip().lstrip("@")
        current_nickname = str(row[2] or "").strip()
        ch_country = (row[3] or row[4] or "DE").strip().upper()
    finally:
        conn.close()

    avatar_bytes, avatar_meta = _prepare_channel_avatar_bytes(
        ch_id,
        avatar_data_url=req.avatar_data_url,
        avatar_theme=req.avatar_theme,
        avatar_label=req.avatar_label,
        avatar_subtitle=req.avatar_subtitle,
        fallback_label=current_nickname or current_username or f"C{ch_id}",
        ch_country=ch_country,
        require_avatar=True,
    )
    if not avatar_bytes:
        raise HTTPException(status_code=400, detail="Chưa có ảnh Avatar để cập nhật.")

    live_result: dict | None = None
    if req.apply_live:
        async with channel_tiktok_session(ch_id, edit_profile=True) as (cookie, port, _country):
            live_result = await asyncio.to_thread(
                tiktok_profile_ops.update_tiktok_avatar,
                ch_id,
                cookie,
                port,
                current_username,
                avatar_bytes,
            )
        if not live_result.get("ok"):
            raise HTTPException(
                status_code=422,
                detail=live_result.get("error") or "Không thể đổi Avatar trực tiếp trên TikTok",
            )

    _invalidate_channel_profile_caches(ch_id, current_username)

    return {
        "ok": True,
        "action": "avatar",
        "channel_id": ch_id,
        "mode": "live_tiktok" if req.apply_live else "staged_local",
        "username": current_username,
        "nickname": current_nickname,
        "avatar_url": (avatar_meta or {}).get("static_url"),
        "avatar_dhash": (avatar_meta or {}).get("dhash"),
        "live_result": live_result,
        "message": (
            f"Đã đổi Avatar trực tiếp trên TikTok cho kênh #{ch_id} (@{current_username}) qua VPN riêng!"
            if req.apply_live
            else f"Đã lưu Avatar 800×800 độc bản cho kênh #{ch_id} (@{current_username}) (0s)!"
        ),
    }


@router.post("/api/channels/{ch_id}/profile-ops/update-username")
async def api_channel_update_username(ch_id: int, req: ProfileUsernameUpdateRequest):
    """Action 2 (Độc lập): Chỉ đổi Username (@uniqueId), Nickname & Bio cho kênh (không đụng tới Avatar).
    - `apply_live=False`: Lưu Username/Nickname/Bio chuẩn bị nội bộ trong DB (0s).
    - `apply_live=True`: Mở trình duyệt qua WireGuard VPN riêng của kênh để đổi trên TikTok, thành công mới lưu DB.
    """
    from bkt_web import tiktok_profile_ops

    conn = connect_db(paths.DB_PATH)
    try:
        row = conn.execute(
            "SELECT id, COALESCE(username, ''), COALESCE(nickname, ''), COALESCE(original_country, ''), COALESCE(country, '') "
            "FROM channels WHERE id=?",
            (ch_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy kênh")
        current_username = str(row[1] or "").strip().lstrip("@")
        current_nickname = str(row[2] or "").strip()

        clean_new_username: str | None = None
        if req.new_username is not None and req.new_username.strip():
            cand = req.new_username.strip().lstrip("@").lower()
            if cand != current_username.lower():
                val = tiktok_profile_ops.validate_tiktok_username(cand, conn=conn, exclude_channel_id=ch_id)
                if not val["ok"]:
                    raise HTTPException(status_code=400, detail="; ".join(val["errors"]))
                clean_new_username = val["clean_username"]
            else:
                clean_new_username = current_username
    finally:
        conn.close()

    has_nick = bool(req.new_nickname and req.new_nickname.strip())
    has_bio = bool(req.new_bio is not None and req.new_bio.strip())
    if not clean_new_username and not has_nick and not has_bio:
        raise HTTPException(status_code=400, detail="Vui lòng nhập Username mới, Nickname mới hoặc Bio để cập nhật.")

    live_result: dict | None = None
    if req.apply_live:
        target_new_username = (
            clean_new_username
            if (clean_new_username and clean_new_username.lower() != current_username.lower())
            else None
        )
        async with channel_tiktok_session(ch_id, edit_profile=True) as (cookie, port, _country):
            live_result = await asyncio.to_thread(
                tiktok_profile_ops.update_tiktok_username,
                ch_id,
                cookie,
                port,
                current_username,
                target_new_username,
                req.new_nickname,
                req.new_bio,
            )
        if not live_result.get("ok"):
            raise HTTPException(
                status_code=422,
                detail=live_result.get("error") or "Không thể đổi Username/Nickname trực tiếp trên TikTok",
            )

    final_username = clean_new_username or current_username
    final_nickname = req.new_nickname.strip() if has_nick else current_nickname

    conn = connect_db(paths.DB_PATH)
    try:
        import re as _re
        updates = ["username=?", "nickname=?"]
        params: list[object] = [final_username, final_nickname]
        if has_bio:
            row_note = conn.execute("SELECT COALESCE(note, '') FROM channels WHERE id=?", (ch_id,)).fetchone()
            old_note = (row_note[0] if row_note else "") or ""
            cleaned_note = _re.sub(r"\s*\[BIO:[^\]]*\]", "", old_note).strip()
            bio_tag = f"[BIO: {req.new_bio.strip()[:60]}]"
            new_note = f"{cleaned_note} {bio_tag}".strip()
            updates.append("note=?")
            params.append(new_note)
        params.append(ch_id)
        conn.execute(f"UPDATE channels SET {', '.join(updates)} WHERE id=?", tuple(params))
        conn.commit()
    finally:
        conn.close()

    _invalidate_channel_profile_caches(ch_id, current_username, final_username)

    return {
        "ok": True,
        "action": "username",
        "channel_id": ch_id,
        "mode": "live_tiktok" if req.apply_live else "staged_local",
        "username": final_username,
        "nickname": final_nickname,
        "bio": (req.new_bio or "").strip(),
        "live_result": live_result,
        "message": (
            f"Đã đổi Username (@{final_username}) & thông tin kênh #{ch_id} trực tiếp trên TikTok qua VPN riêng!"
            if req.apply_live
            else f"Đã lưu Username (@{final_username}) & Nickname nội bộ cho kênh #{ch_id} (0s)!"
        ),
    }


@router.post("/api/channels/{ch_id}/profile-ops/update")
async def api_channel_update_profile(ch_id: int, req: ProfileUpdateRequest):
    """Cập nhật hồ sơ kênh (hỗ trợ `action='avatar'`, `action='username'` hoặc `action='all'`):
    - `apply_live=False`: Lưu chuẩn bị nội bộ trong DB + `/static/channel_avatars/ch_{id}.png` (0s, không mở trình duyệt).
    - `apply_live=True`: Mở phiên trình duyệt qua đúng WireGuard VPN riêng của kênh + `profile_session.scan_context` để đổi trực tiếp trên TikTok.
    """
    action_mode = (req.action or "all").strip().lower()
    if action_mode == "avatar":
        return await api_channel_update_avatar(
            ch_id,
            ProfileAvatarUpdateRequest(
                avatar_data_url=req.avatar_data_url,
                avatar_theme=req.avatar_theme,
                avatar_label=req.avatar_label,
                avatar_subtitle=req.avatar_subtitle,
                apply_live=req.apply_live,
            ),
        )
    if action_mode == "username":
        return await api_channel_update_username(
            ch_id,
            ProfileUsernameUpdateRequest(
                new_username=req.new_username,
                new_nickname=req.new_nickname,
                new_bio=req.new_bio,
                apply_live=req.apply_live,
            ),
        )

    from bkt_web import tiktok_profile_ops

    conn = connect_db(paths.DB_PATH)
    try:
        row = conn.execute(
            "SELECT id, COALESCE(username, ''), COALESCE(nickname, ''), COALESCE(original_country, ''), COALESCE(country, '') "
            "FROM channels WHERE id=?",
            (ch_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy kênh")
        current_username = str(row[1] or "").strip().lstrip("@")
        current_nickname = str(row[2] or "").strip()
        ch_country = (row[3] or row[4] or "DE").strip().upper()

        clean_new_username: str | None = None
        if req.new_username is not None and req.new_username.strip():
            cand = req.new_username.strip().lstrip("@").lower()
            if cand != current_username.lower():
                val = tiktok_profile_ops.validate_tiktok_username(cand, conn=conn, exclude_channel_id=ch_id)
                if not val["ok"]:
                    raise HTTPException(status_code=400, detail="; ".join(val["errors"]))
                clean_new_username = val["clean_username"]
    finally:
        conn.close()

    avatar_bytes, avatar_meta = _prepare_channel_avatar_bytes(
        ch_id,
        avatar_data_url=req.avatar_data_url,
        avatar_theme=req.avatar_theme,
        avatar_label=req.avatar_label,
        avatar_subtitle=req.avatar_subtitle,
        fallback_label=req.new_nickname or clean_new_username or current_nickname or current_username or f"C{ch_id}",
        ch_country=ch_country,
        require_avatar=False,
    )

    live_result: dict | None = None
    if req.apply_live:
        async with channel_tiktok_session(ch_id, edit_profile=True) as (cookie, port, _country):
            live_result = await asyncio.to_thread(
                tiktok_profile_ops.update_tiktok_profile,
                ch_id,
                cookie,
                port,
                current_username,
                clean_new_username,
                req.new_nickname,
                req.new_bio,
                avatar_bytes,
            )
        if not live_result.get("ok"):
            raise HTTPException(
                status_code=422,
                detail=live_result.get("error") or "Không thể cập nhật hồ sơ trực tiếp trên TikTok",
            )

    # Cập nhật thông tin kênh vào SQLite nội bộ
    final_username = clean_new_username or current_username
    final_nickname = (req.new_nickname.strip() if req.new_nickname and req.new_nickname.strip() else current_nickname)

    conn = connect_db(paths.DB_PATH)
    try:
        import re as _re
        updates = ["username=?", "nickname=?"]
        params: list[object] = [final_username, final_nickname]
        if req.new_bio is not None and req.new_bio.strip():
            row_note = conn.execute("SELECT COALESCE(note, '') FROM channels WHERE id=?", (ch_id,)).fetchone()
            old_note = (row_note[0] if row_note else "") or ""
            cleaned_note = _re.sub(r"\s*\[BIO:[^\]]*\]", "", old_note).strip()
            bio_tag = f"[BIO: {req.new_bio.strip()[:60]}]"
            new_note = f"{cleaned_note} {bio_tag}".strip()
            updates.append("note=?")
            params.append(new_note)
        params.append(ch_id)
        conn.execute(f"UPDATE channels SET {', '.join(updates)} WHERE id=?", tuple(params))
        conn.commit()
    finally:
        conn.close()

    _invalidate_channel_profile_caches(ch_id, current_username, clean_new_username)

    return {
        "ok": True,
        "action": "all",
        "channel_id": ch_id,
        "mode": "live_tiktok" if req.apply_live else "staged_local",
        "username": final_username,
        "nickname": final_nickname,
        "bio": (req.new_bio or "").strip(),
        "avatar_url": (avatar_meta or {}).get("static_url"),
        "avatar_dhash": (avatar_meta or {}).get("dhash"),
        "live_result": live_result,
        "message": (
            f"Đã cập nhật trực tiếp hồ sơ TikTok (@{final_username}) qua VPN riêng của kênh #{ch_id}!"
            if req.apply_live
            else f"Đã lưu Username (@{final_username}), Nickname & Avatar độc bản cho kênh #{ch_id} (0s)!"
        ),
    }


# ---------------------------------------------------------------------------
# Bộ Công Cụ Creator Bắt Trend & Phóng Video Lên FYP (Creator Trend Wave Suite)
# ---------------------------------------------------------------------------

class CreatorScriptBlueprintRequest(BaseModel):
    topic: str = ""
    country: str = "DE"
    category_id: int = 117
    framework_id: str = "reverse_ranking"
    duration_sec: int = 65


class CreatorPreflightScoreRequest(BaseModel):
    caption: str = ""
    hashtags: str = ""
    duration_sec: int = 65
    country: str = "DE"
    target_category_id: int = 117
    channel_id: int | None = None
    video_path: str | None = None
    auto_boost: bool = False


class CreatorDispatchWaveRequest(BaseModel):
    video_path: str
    channel_ids: list[int]
    base_caption: str = ""
    base_hashtags: str = ""
    topic: str = ""
    target_category_id: int = 117
    schedule_mode: str = "prime_wave"
    stagger_minutes: int = 18
    mutate_per_channel: bool = True
    mutate_video_hash: bool = True
    enforce_niche_guard: bool = False
    ai_generated: int = 0


@router.get("/api/creator/radar")
def api_creator_radar(country: str = "ALL"):
    """Đồng hồ Đỉnh Sóng 5 Quốc Gia (DE/KR/JP/US/VN), Radar Ý Tưởng Bắt Trend & Danh sách Kênh Sẵn Sàng Phóng."""
    from bkt_web import tiktok_creator_toolkit
    conn = connect_db(paths.DB_PATH)
    try:
        return tiktok_creator_toolkit.get_trend_radar_and_wave_clock(country=country, conn=conn)
    finally:
        conn.close()


@router.get("/api/creator/bkt-audit")
def api_creator_bkt_audit(country: str = "ALL"):
    """Trạm Sát Hạch Điều Kiện Bật & Giữ BKT 30 Ngày (10K Follow + 100K View + Tỷ lệ bài >=60s + Quét dọn bài cờ arb=301/302)."""
    from bkt_web import tiktok_creator_toolkit
    conn = connect_db(paths.DB_PATH)
    try:
        return tiktok_creator_toolkit.audit_bkt_readiness(country=country, conn=conn)
    finally:
        conn.close()


@router.post("/api/creator/script-blueprint")
def api_creator_script_blueprint(req: CreatorScriptBlueprintRequest):
    """Tạo kịch bản 65s BKT 6 nhịp giữ chân + Seamless Loop + 6 biến thể Hook trong 0ms."""
    from bkt_web import tiktok_creator_toolkit
    return tiktok_creator_toolkit.generate_viral_script_blueprint(
        topic=req.topic,
        country=req.country,
        category_id=int(req.category_id or 117),
        framework_id=req.framework_id,
        duration_sec=int(req.duration_sec or 65),
    )


def _validate_creator_video_path(raw_path: str) -> str:
    vp = (raw_path or "").strip()
    if not vp:
        return ""
    try:
        cand = Path(vp).resolve()
    except OSError:
        raise HTTPException(status_code=400, detail="Đường dẫn video không hợp lệ")
    allowed = [paths.STORAGE_DIR.resolve(), (paths.BASE_DIR / "uploads").resolve(), paths.AUTO_COMPARE_VIDEOS_DIR.resolve()]
    if not any(cand.is_relative_to(root) for root in allowed):
        raise HTTPException(status_code=400, detail="Video nằm ngoài thư viện được phép")
    return str(cand)


@router.post("/api/creator/preflight-score")
def api_creator_preflight_score(req: CreatorPreflightScoreRequest):
    """Chấm điểm thuật toán TikTok FYP Pre-Flight (thang 100 điểm, hạng S/A/B/C) + Tự động nâng cấp Hạng S."""
    from bkt_web import tiktok_creator_toolkit
    safe_vp = _validate_creator_video_path(req.video_path) if req.video_path else ""
    conn = connect_db(paths.DB_PATH)
    try:
        return tiktok_creator_toolkit.score_fyp_preflight(
            caption=req.caption,
            hashtags=req.hashtags,
            duration_sec=int(req.duration_sec or 65),
            country=req.country,
            target_category_id=int(req.target_category_id or 117),
            channel_id=req.channel_id,
            video_path=safe_vp,
            auto_boost=bool(req.auto_boost),
            conn=conn,
        )
    finally:
        conn.close()


@router.post("/api/creator/dispatch-wave")
def api_creator_dispatch_wave(req: CreatorDispatchWaveRequest):
    """Phóng 1 video ra nhiều kênh cùng lúc với cơ chế tự đổi Hash MP4 + xoay Hook/Hashtag chống trùng lặp & đón đỉnh sóng."""
    from bkt_web import account_pacing, tiktok_creator_toolkit
    safe_vp = _validate_creator_video_path(req.video_path)
    if not safe_vp:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn video hợp lệ")
    conn = connect_db(paths.DB_PATH)
    try:
        res = tiktok_creator_toolkit.dispatch_trend_wave_tasks(
            video_path=safe_vp,
            channel_ids=req.channel_ids,
            base_caption=req.base_caption,
            base_hashtags=req.base_hashtags,
            topic=req.topic,
            target_category_id=int(req.target_category_id or 117),
            schedule_mode=req.schedule_mode,
            stagger_minutes=int(req.stagger_minutes or 18),
            mutate_per_channel=bool(req.mutate_per_channel),
            mutate_video_hash=bool(req.mutate_video_hash),
            enforce_niche_guard=bool(req.enforce_niche_guard),
            ai_generated=int(req.ai_generated or 0),
            conn=conn,
        )
    finally:
        conn.close()

    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error") or "Không thể lên lịch phóng video")

    getattr(account_pacing, "_HEALTH_MEM_CACHE", {}).clear()
    _DASHBOARD_SUMMARY_CACHE["res"] = None
    return res


