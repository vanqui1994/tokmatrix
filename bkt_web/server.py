import os
import sys
import hmac
import ipaddress
import secrets
import socket
import threading
import urllib.parse
import urllib.request
from contextlib import asynccontextmanager, closing
from pathlib import Path

# Prevent local Windows binary directories from shadowing macOS packages
_project_root = str(Path(__file__).resolve().parent.parent)
sys.path = [p for p in sys.path if p not in ("", ".", _project_root)]
sys.path.append(_project_root)

import json
import re
import asyncio
import time
import datetime
import subprocess
import random
from pathlib import Path
from typing import List, Dict, Any, Optional, Union
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, Body, FastAPI, HTTPException, BackgroundTasks, Request
from fastapi.staticfiles import StaticFiles
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, FileResponse, RedirectResponse, HTMLResponse, Response
from pydantic import BaseModel, Field, ConfigDict
from curl_cffi import requests
from playwright.async_api import async_playwright

try:
    from bkt_web.db_utils import connect_db, configure_database
    from bkt_web.security import SecretStore, harden_file_permissions, safe_child, validate_slug
    from bkt_web import key_vault
    from bkt_web import vpn_manager, profile_factory
    from bkt_web.publish_kit import build_publish_kit as build_compare_publish_kit
    from bkt_web import publish_flow
    from bkt_web import upload_tasks
    from bkt_web.matrix_routes import router as matrix_router
    from bkt_web.compare_native import compare_native_router, start_run as start_compare_run, stop_all_runs as stop_compare_runs, start_image_autoassign, stop_image_autoassign, video_detail as compare_video_detail, RUNS as COMPARE_RUNS, detect_video_type_for_slug, video_lang_title, pending_images as compare_pending_images
    from bkt_web.image_routes import (
        image_router, init_image_tables,
        start_image_queue_worker, stop_image_queue_worker,
    )
    from bkt_web.script_routes import script_router, init_script_tables
    from bkt_web import script_bridge_worker
    from bkt_web import notify
    from bkt_web.flow_routes import router as flow_router
    from bkt_web.story_remake_routes import router as story_remake_router
    from bkt_web import multi_downloader
    from bkt_web.zero_view import router as zero_view_router
    from bkt_web.account_vault import router as account_vault_router
    from bkt_web import tiktok_metadata
    from bkt_web import tiktok_guest
    from bkt_web.remake_routes import remake_router, start_remake_queue_worker, stop_remake_queue_worker
except ImportError:
    from db_utils import connect_db, configure_database
    from security import SecretStore, harden_file_permissions, safe_child, validate_slug
    import key_vault
    import vpn_manager, profile_factory
    from publish_kit import build_publish_kit as build_compare_publish_kit
    import publish_flow
    import upload_tasks
    from matrix_routes import router as matrix_router
    from compare_native import compare_native_router, start_run as start_compare_run, stop_all_runs as stop_compare_runs, start_image_autoassign, stop_image_autoassign, video_detail as compare_video_detail, RUNS as COMPARE_RUNS, detect_video_type_for_slug, video_lang_title, pending_images as compare_pending_images
    from image_routes import (
        image_router, init_image_tables,
        start_image_queue_worker, stop_image_queue_worker,
    )
    from script_routes import script_router, init_script_tables
    import script_bridge_worker
    import notify
    from flow_routes import router as flow_router
    from story_remake_routes import router as story_remake_router
    import multi_downloader
    from zero_view import router as zero_view_router
    from account_vault import router as account_vault_router
    import tiktok_metadata
    import tiktok_guest
    from remake_routes import remake_router, start_remake_queue_worker, stop_remake_queue_worker

_DEFAULT_CHROME_PATH = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if sys.platform == "darwin"
    else "/usr/bin/google-chrome"
)
CHROME_EXEC_PATH = os.environ.get(
    "TOKMATRIX_CHROME_PATH",
    getattr(vpn_manager, "CHROME_EXEC_PATH", "") or _DEFAULT_CHROME_PATH,
)

# Paths (định nghĩa trong paths.py; giữ tên cũ ở đây cho mã và test đang dùng server.X)
try:
    from bkt_web import paths
    from bkt_web import account_pacing, daily_schedule
except ImportError:
    import paths
    import account_pacing
    import daily_schedule
BASE_DIR = paths.BASE_DIR
PROJECT_ROOT = paths.PROJECT_ROOT
STATIC_DIR = paths.STATIC_DIR
DB_PATH = paths.DB_PATH
DATA_COOKIES_PATH = paths.DATA_COOKIES_PATH
SECRET_KEY_PATH = paths.SECRET_KEY_PATH
SECRET_STORE = SecretStore(SECRET_KEY_PATH)

STORAGE_DIR = paths.STORAGE_DIR
DOWNLOADS_DIR = paths.DOWNLOADS_DIR
RENDERED_DIR = paths.RENDERED_DIR
OVERLAYS_DIR = paths.OVERLAYS_DIR
AUDIO_DIR = paths.AUDIO_DIR
GENERATED_IMAGES_DIR = paths.GENERATED_IMAGES_DIR

def _resume_story_remake():
    """Lượt Story Remake bị ngắt vì web app khởi động lại (cùng cgroup systemd) → chạy tiếp."""
    try:
        try:
            from bkt_web import story_remake_routes as _srr
        except ImportError:
            import story_remake_routes as _srr
        _srr.resume_interrupted()
    except Exception as exc:  # noqa: BLE001 — không được chặn server khởi động
        print(f"[story-remake] resume failed: {exc}")


@asynccontextmanager
async def app_lifespan(_app: FastAPI):
    app_startup()
    _resume_story_remake()
    try:
        yield
    finally:
        app_shutdown()


from starlette.middleware.gzip import GZipMiddleware

app = FastAPI(title="TokMatrix AI Studio", version="3.2.0", lifespan=app_lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1000)


app.include_router(image_router)
app.include_router(compare_native_router)
app.include_router(remake_router)
app.include_router(matrix_router)
app.include_router(script_router)
app.include_router(flow_router)
app.include_router(story_remake_router)
app.include_router(zero_view_router)
app.include_router(account_vault_router)
# Router tách khỏi server.py (bkt_web/routes/): số liệu, hệ thống, VPN, tải/biên tập video.
try:
    from bkt_web.routes import media_routes, stats_routes, system_routes, vpn_routes
except ImportError:
    from routes import media_routes, stats_routes, system_routes, vpn_routes
for _r in (stats_routes, system_routes, vpn_routes, media_routes):
    app.include_router(_r.router)
build_ffmpeg_render_cmd = media_routes.build_ffmpeg_render_cmd  # giữ tên cũ (test_regressions)

# Token phiên được giữ lại qua các lần khởi động lại server.
#
# Trước đây token sinh mới mỗi lần import, nên sau mỗi lần restart thì mọi tab
# đang mở đều mang cookie cũ và nhận 401 "Phiên truy cập không hợp lệ" cho toàn
# bộ /api/. Biểu hiện ra ngoài rất khó đoán: TTS không phát, ảnh không tải,
# nút bấm im lặng — trong khi backend hoàn toàn bình thường.
_SESSION_TOKEN_FILE = BASE_DIR / ".session_token"


def _load_or_create_session_token() -> str:
    try:
        existing = _SESSION_TOKEN_FILE.read_text(encoding="utf-8").strip()
        if len(existing) >= 32:
            return existing
    except OSError:
        pass
    token = secrets.token_urlsafe(32)
    try:
        _SESSION_TOKEN_FILE.write_text(token, encoding="utf-8")
        os.chmod(_SESSION_TOKEN_FILE, 0o600)
    except OSError:
        # Không ghi được thì vẫn chạy, chỉ là mất tính bền qua restart.
        pass
    return token


APP_SESSION_TOKEN = _load_or_create_session_token()

from bkt_web import webauth  # noqa: E402  (cần BASE_DIR ở trên)

# Khi chạy sau reverse proxy (nginx trên VPS), trình duyệt gửi Origin là hostname
# công khai chứ không phải 127.0.0.1, nên whitelist cứng sẽ chặn mọi POST. Chấp
# nhận thêm chính host mà request đi vào (same-origin) cùng danh sách cấu hình
# qua TOKMATRIX_ALLOWED_ORIGIN_HOSTS để không phải nới lỏng thành "cho phép tất".
LOCAL_ORIGIN_HOSTS = {"127.0.0.1", "localhost", "::1"}
EXTRA_ORIGIN_HOSTS = {
    h.strip().lower()
    for h in os.environ.get("TOKMATRIX_ALLOWED_ORIGIN_HOSTS", "").split(",")
    if h.strip()
}


def _origin_is_allowed(request: Request, origin: str) -> bool:
    hostname = (urllib.parse.urlparse(origin).hostname or "").lower()
    if not hostname:
        return False
    if hostname in LOCAL_ORIGIN_HOSTS or hostname in EXTRA_ORIGIN_HOSTS:
        return True
    forwarded = request.headers.get("x-forwarded-host", "")
    request_host = (forwarded.split(",")[0] or request.headers.get("host", "")).strip()
    # urlsplit tách cổng và IPv6 y hệt cách Origin được phân tích ở trên.
    request_hostname = (urllib.parse.urlsplit(f"//{request_host}").hostname or "").lower()
    return bool(request_hostname) and hostname == request_hostname


@app.middleware("http")
async def secure_local_session(request: Request, call_next):
    path = request.url.path
    client_host = request.client.host if request.client else ""
    req_host = (urllib.parse.urlsplit(f"//{request.headers.get('host', '')}").hostname or "").lower()
    # Chỉ coi là nội bộ trực tiếp khi không đi qua reverse proxy (nginx luôn gắn X-Real-IP/X-Forwarded-For + Host công khai)
    is_direct_local = (
        client_host in {"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost", "testclient"}
        and not request.headers.get("x-real-ip")
        and not request.headers.get("x-forwarded-for")
        and (client_host == "testclient" or req_host in LOCAL_ORIGIN_HOSTS)
    )
    is_local_api = (
        path.startswith("/api/v1/") or 
        path.startswith("/api/v2/") or 
        path.startswith("/api/v3/") or 
        path.startswith("/api/nn/v1/") or
        path.startswith("/api/gpm/") or
        path.startswith("/api/ai-images/") or
        path.startswith("/api/remake/")
    ) and is_direct_local
    is_studio_public = path.startswith("/videos/")
    # Những đường dẫn ai cũng vào được: trang đăng nhập, tài nguyên tĩnh của nó,
    # và API nội bộ gọi từ chính máy chủ.
    is_login_path = path in {"/login", "/api/auth/login", "/favicon.ico"} or path.startswith("/static/")
    # TOKMATRIX_LOCAL_NOAUTH=1: script chạy ngay trên máy chủ (curl 127.0.0.1:8080) gọi mọi /api/ không cần đăng nhập.
    is_local_script = os.environ.get("TOKMATRIX_LOCAL_NOAUTH") == "1" and is_direct_local and client_host != "testclient"
    is_public_bootstrap = is_login_path or is_local_api or is_local_script

    # Chưa đặt tài khoản thì giữ nguyên hành vi cũ (cấp cookie cho mọi truy cập
    # vào "/") để không khoá người dùng ra ngoài sau khi cập nhật mã nguồn.
    auth_enabled = webauth.has_credentials()
    if not auth_enabled:
        is_public_bootstrap = is_public_bootstrap or path in {"/", "/favicon.ico"} or is_studio_public

    supplied = request.cookies.get("tokmatrix_session", "")
    logged_in = bool(
        webauth.read_session(request.cookies.get(webauth.COOKIE_NAME, ""), APP_SESSION_TOKEN)
    )

    # Cookie bootstrap kiểu cũ chỉ còn giá trị khi CHƯA đặt tài khoản. Nếu vẫn
    # chấp nhận nó sau khi bật đăng nhập thì bất kỳ ai từng mở trang trước đó
    # đều đi vòng qua được màn hình login.
    legacy_ok = (not auth_enabled) and hmac.compare_digest(supplied, APP_SESSION_TOKEN)

    if not is_public_bootstrap and not logged_in and not legacy_ok:
        # Trình duyệt mở trang thì đưa về màn hình đăng nhập; lời gọi API thì
        # trả 401 để phía JavaScript tự xử lý.
        wants_html = "text/html" in (request.headers.get("accept") or "")
        if auth_enabled and wants_html and request.method in {"GET", "HEAD"}:
            nxt = urllib.parse.quote(request.url.path, safe="/")
            return RedirectResponse(url=f"/login?next={nxt}", status_code=303)
        return JSONResponse(status_code=401, content={"detail": "Phiên truy cập không hợp lệ"})

    if request.method not in {"GET", "HEAD", "OPTIONS"} and not is_public_bootstrap:
        origin = request.headers.get("origin")
        if origin and not _origin_is_allowed(request, origin):
            return JSONResponse(status_code=403, content={"detail": "Origin không được phép"})

    response = await call_next(request)
    if path == "/" and (not auth_enabled or logged_in):
        response.set_cookie(
            "tokmatrix_session",
            APP_SESSION_TOKEN,
            httponly=True,
            samesite="strict",
            secure=False,
            path="/",
        )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"

    # Keep a compact audit trail for local state changes without ever storing
    # request bodies (which may contain cookies, API keys, or captions).
    if request.method not in {"GET", "HEAD", "OPTIONS"} and path.startswith("/api/"):
        try:
            conn = connect_db(DB_PATH)
            conn.execute(
                """
                INSERT INTO audit_events (method, path, status_code, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (request.method, path[:500], response.status_code, int(time.time())),
            )
            conn.commit()
            conn.close()
        except Exception:
            # Auditing must not turn an otherwise valid local request into a
            # failure; database health is covered by startup and smoke checks.
            pass
    return response


# ----------------------------------------------------------- Đăng nhập web ---
LOGIN_PAGE = BASE_DIR / "static" / "login.html"


@app.get("/login", include_in_schema=False)
def page_login(next: str = "/"):
    """Màn hình đăng nhập. Đã đăng nhập rồi thì khỏi hiện lại."""
    if not webauth.has_credentials():
        return RedirectResponse(url="/", status_code=303)
    try:
        return HTMLResponse(LOGIN_PAGE.read_text(encoding="utf-8"))
    except OSError:
        raise HTTPException(status_code=500, detail="Thiếu trang đăng nhập")


class LoginItem(BaseModel):
    username: str
    password: str


@app.post("/api/auth/login")
def api_auth_login(item: LoginItem, request: Request):
    if not webauth.has_credentials():
        raise HTTPException(status_code=409, detail="Chưa đặt tài khoản trên máy chủ")

    client = request.client.host if request.client else "?"
    if client in LOCAL_ORIGIN_HOSTS or client == "::ffff:127.0.0.1":
        # Sau nginx, request.client.host luôn là 127.0.0.1 -> dùng X-Real-IP để tránh 1 IP khóa đăng nhập toàn hệ thống
        xff = (request.headers.get("x-forwarded-for") or "").split(",")[-1].strip()
        client = (request.headers.get("x-real-ip") or xff or client).strip()
    if webauth.too_many_attempts(client):
        raise HTTPException(
            status_code=429,
            detail="Sai quá nhiều lần. Thử lại sau 10 phút.",
        )

    if not webauth.verify_password(item.username, item.password):
        webauth.record_failure(client)
        raise HTTPException(status_code=401, detail="Sai tên đăng nhập hoặc mật khẩu")

    webauth.clear_attempts(client)
    token = webauth.issue_session(item.username.strip(), APP_SESSION_TOKEN)
    response = JSONResponse({"success": True, "username": item.username.strip()})
    secure = request.url.scheme == "https" or (
        request.headers.get("x-forwarded-proto", "") == "https"
    )
    response.set_cookie(
        webauth.COOKIE_NAME, token,
        max_age=webauth.SESSION_TTL_SECONDS,
        httponly=True, samesite="strict", secure=secure, path="/",
    )
    return response


@app.post("/api/auth/logout")
def api_auth_logout():
    response = JSONResponse({"success": True})
    response.delete_cookie(webauth.COOKIE_NAME, path="/")
    response.delete_cookie("tokmatrix_session", path="/")
    return response


@app.get("/api/auth/me")
def api_auth_me(request: Request):
    user = webauth.read_session(
        request.cookies.get(webauth.COOKIE_NAME, ""), APP_SESSION_TOKEN
    )
    return {
        "enabled": False,
        "logged_in": True,
        "username": user or "admin_pro",
        "plan": "pro",
        "package": "PRO (Full Quyền)",
        "is_pro": True,
        "expired": False,
        "expires_at": "No Expired (Vĩnh viễn)",
        "status": "active",
    }

# In-memory scan status tracking
scan_status = {
    "is_scanning": False,
    "total": 0,
    "completed": 0,
    "current_account": "",
    "errors": 0,
}
SCAN_LOCK = threading.Lock()

try:
    from bkt_web import vpn_manager
except ImportError:
    import vpn_manager

try:
    from bkt_web import nord_api
except ImportError:
    import nord_api

try:
    from bkt_web import profile_factory
except ImportError:
    import profile_factory

# --- Database Initialization ---
def record_channel_metrics(conn, ch_id: int, res: dict) -> None:
    """Ghi một mốc lịch sử mỗi lần quét kênh, để vẽ được biểu đồ tăng trưởng.

    Bảng `channels` chỉ giữ ảnh chụp hiện tại và bị ghi đè sau mỗi lần quét,
    nên nếu không lưu ở đây thì dữ liệu quá khứ mất vĩnh viễn.
    """
    try:
        conn.execute(
            """INSERT INTO channel_metrics_history
               (channel_id, captured_at, captured_ts, status, earned, balance, currency,
                rpm, follower_count, view_count, like_count, video_count)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                ch_id,
                time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
                int(time.time()),
                res.get("status", ""),
                res.get("earned", 0) or 0,
                res.get("balance", 0) or 0,
                res.get("currency", "") or "",
                res.get("rpm", 0) or 0,
                res.get("follower_count", 0) or 0,
                res.get("view_count", 0) or 0,
                res.get("like_count", 0) or 0,
                res.get("video_count", 0) or 0,
            ),
        )
    except Exception as exc:
        print(f"[History] Bỏ qua ghi lịch sử kênh {ch_id}: {exc}")


def _is_channel_trashed(ch_id: int, conn=None) -> bool:
    return account_pacing.is_trash_status(account_pacing.channel_status(ch_id, conn))


def _is_scan_skipped_status(status: Any) -> bool:
    return account_pacing.is_die_status(status) or account_pacing.is_trash_status(status)


def _is_monetized_status(status: Any) -> bool:
    """True nếu kênh đã bật BKT ('BKT', 'ĐÃ BKT'), False với 'CHƯA BKT' / 'HẠN CHẾ...'."""
    u = str(status or "").strip().upper()
    return ("BKT" in u or "ĐÃ BKT" in u) and "CHƯA" not in u


def _compute_30d_stats(videos: List[dict], now_ts: Optional[int] = None) -> tuple[int, int]:
    """Trả về (videos_30d, views_30d) của danh sách video trong 30 ngày gần nhất."""
    cutoff = int(now_ts if now_ts is not None else time.time()) - 30 * 86400
    v30 = [v for v in videos if int(v.get("create_time") or 0) == 0 or int(v.get("create_time") or 0) >= cutoff]
    return len(v30), sum(int(v.get("view_count") or 0) for v in v30)


def _is_channel_scan_skipped(ch_id: int, conn=None) -> bool:
    return _is_scan_skipped_status(account_pacing.channel_status(ch_id, conn))


def _opt_nonneg_int(value: Any) -> Optional[int]:
    if type(value) is not int and not (isinstance(value, str) and re.fullmatch(r"[0-9]{1,19}", value)):
        return None
    value = int(value)
    return value if 0 <= value <= 2**63 - 1 else None


_TRASH_SCAN_DETAIL = "Kênh đang ở Thùng rác — đã ngừng quét"
_TRASH_SCHEDULE_DETAIL = "Kênh đang ở Thùng rác — đã ngừng xếp lịch"


CHANNEL_CHECK_UPDATE_SQL = """
    UPDATE channels SET
        status=CASE WHEN (UPPER(COALESCE(status,'')) LIKE '%THÙNG RÁC%' OR LOWER(COALESCE(status,'')) LIKE '%thùng rác%') THEN status ELSE ? END,
        earned=?,
        balance=?,
        currency=?,
        rpm=?,
        country=?,
        kyc=?,
        username=CASE WHEN ?<>'' THEN ? ELSE username END,
        nickname=CASE WHEN ?<>'' THEN ? ELSE nickname END,
        video_count=CASE WHEN ?=1 THEN ? ELSE video_count END,
        follower_count=CASE WHEN ?=1 THEN ? ELSE follower_count END,
        like_count=CASE WHEN ?=1 THEN ? ELSE like_count END,
        view_count=CASE WHEN ?=1 THEN ? ELSE view_count END,
        last_checked=?
    WHERE id=?
"""


def refresh_channel_view_count(conn, ch_id: int) -> None:
    """Đồng bộ channels.view_count = tổng lượt xem các video đã lưu của kênh.

    Đây là nguồn duy nhất tính được tổng view: trang profile của TikTok không
    công bố tổng lượt xem của tài khoản, còn api/post/item_list thì đòi chữ ký.
    Chỉ ghi khi đã có ít nhất một video trong kho, để một lần quét hỏng không
    kéo con số thật về 0. Đồng thời bảo đảm video_count và like_count khớp với
    số lượng thực tế trong channel_videos (tránh bug có video/view nhưng video_count=0).
    """
    row = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(view_count), 0), COALESCE(SUM(like_count), 0) FROM channel_videos WHERE channel_id=?",
        (ch_id,),
    ).fetchone()
    if row and row[0]:
        conn.execute(
            """UPDATE channels SET
                view_count=MAX(COALESCE(view_count, 0), ?),
                video_count=MAX(COALESCE(video_count, 0), ?),
                like_count=MAX(COALESCE(like_count, 0), ?)
            WHERE id=?""",
            (row[1] or 0, row[0], row[2] or 0, ch_id),
        )


def apply_check_result(conn, ch_id: int, res: dict) -> None:
    """Ghi kết quả quét vào bảng channels rồi lưu một mốc lịch sử.

    Khi bước đọc profile hỏng (timeout, captcha, tunnel VPN rớt), res chỉ chứa
    giá trị mặc định 0. Ghi thẳng những số đó sẽ xoá sạch số liệu thật đang có —
    kênh có 1 video bỗng thành 0 video. Vì vậy video/follower/like/view chỉ được
    ghi đè khi res["profile_ok"] là True, còn username/nickname chỉ ghi đè khi
    lấy được giá trị khác rỗng.
    Nếu kênh đã gắn vpn_config (ví dụ acc gốc GB nhưng đang ngâm/chạy vùng JP hoặc KR),
    giữ nguyên country theo vùng VPN đang gán và lưu country gốc của cookie vào original_country.
    """
    ok = 1 if res.get("profile_ok") else 0
    uname = res.get("username") or ""
    nick = res.get("nickname") or ""
    effective_country = res.get("country") or ""
    effective_status = res.get("status") or "CHƯA CHECK"
    try:
        cur_row = conn.execute(
            "SELECT COALESCE(country, ''), COALESCE(vpn_config, ''), COALESCE(status, '') FROM channels WHERE id=?",
            (ch_id,),
        ).fetchone()
        if cur_row:
            cur_cc, cur_vpn, cur_st = str(cur_row[0] or "").strip().upper(), str(cur_row[1] or "").strip(), str(cur_row[2] or "").strip()
            if effective_status in ("LỖI MẠNG", "LỖI VPN") and cur_st in ("BKT", "ĐÃ BKT", "CHƯA BKT"):
                effective_status = cur_st
            if cur_vpn:
                effective_country = vpn_manager.vpn_region_for(cur_cc, cur_vpn)
            elif cur_cc and res.get("status") in ("LỖI MẠNG", "LỖI VPN", "CHƯA CHECK"):
                effective_country = cur_cc
            if effective_country != (res.get("country") or "") and res.get("country"):
                try:
                    conn.execute(
                        "UPDATE channels SET original_country=? WHERE id=? AND COALESCE(original_country, '')=''",
                        (res["country"], ch_id),
                    )
                except Exception:
                    pass
    except Exception:
        pass
    conn.execute(CHANNEL_CHECK_UPDATE_SQL, (
        effective_status,
        res["earned"],
        res["balance"],
        res["currency"],
        res["rpm"],
        effective_country,
        res["kyc"],
        uname, uname,
        nick, nick,
        ok, res.get("video_count", 0),
        ok, res.get("follower_count", 0),
        ok, res.get("like_count", 0),
        0, 0,  # view_count: luôn giữ nguyên, do refresh_channel_view_count() quản
        int(time.time()),
        ch_id,
    ))
    if res.get("status") in ("BKT", "ĐÃ BKT", "CHƯA BKT"):
        try:
            conn.execute("UPDATE channels SET session_state='ok' WHERE id=?", (ch_id,))
        except Exception:
            pass
    refresh_channel_view_count(conn, ch_id)
    # Lịch sử phải khớp với giá trị thật sự đang lưu, nếu không biểu đồ tăng
    # trưởng sẽ có một cú rơi về 0 rồi bật lại ở lần quét sau.
    row = conn.execute(
        "SELECT video_count, follower_count, like_count, view_count FROM channels WHERE id=?",
        (ch_id,),
    ).fetchone()
    if row:
        res = {
            **res,
            "video_count": row[0] or 0,
            "follower_count": row[1] or 0,
            "like_count": row[2] or 0,
            "view_count": row[3] or 0,
        }
    record_channel_metrics(conn, ch_id, res)


def apply_growth_stats(conn, ch_id: int, stats: Optional[dict]) -> bool:
    if not stats:
        return False
    fl = _opt_nonneg_int(stats.get("follower_count"))
    likes = _opt_nonneg_int(stats.get("like_count"))
    v30 = _opt_nonneg_int(stats.get("views_30d"))
    if fl is None and likes is None and v30 is None:
        return False
    row = conn.execute("SELECT status, COALESCE(country, '') FROM channels WHERE id=?", (ch_id,)).fetchone()
    if not row or _is_scan_skipped_status(row[0]):
        return False
    ch_country = str(row[1] or "")
    nick = str(stats.get("nickname") or "").strip()
    conn.execute("""UPDATE channels SET nickname=COALESCE(NULLIF(?, ''), nickname),
        video_count=COALESCE(?, video_count), follower_count=COALESCE(?, follower_count),
        like_count=COALESCE(?, like_count), last_checked=? WHERE id=?""",
        (nick, _opt_nonneg_int(stats.get("video_count")), fl, likes, int(time.time()), ch_id))
    items_30d = stats.get("items_30d") or []
    if items_30d:
        tbls = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "channel_videos" in tbls:
            for v in items_30d:
                vid = str(v.get("video_id") or "").strip()
                if not vid:
                    continue
                vw = int(v.get("view_count") or 0)
                lk = int(v.get("like_count") or 0)
                cm = int(v.get("comment_count") or 0)
                sh = int(v.get("share_count") or 0)
                ct = int(v.get("create_time") or 0)
                sb = "NORMAL" if vw > 0 else "FLOP_0VIEW"
                conn.execute("""
                    INSERT INTO channel_videos (
                        channel_id, video_id, desc, cover_url, duration, create_time,
                        view_count, like_count, comment_count, share_count,
                        is_original, is_prohibited, is_reviewing, shadowban_status, country, video_url
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, ?, ?, ?)
                    ON CONFLICT(channel_id, video_id) DO UPDATE SET
                        desc=COALESCE(NULLIF(excluded.desc, ''), channel_videos.desc),
                        cover_url=COALESCE(NULLIF(excluded.cover_url, ''), channel_videos.cover_url),
                        duration=CASE WHEN excluded.duration > 0 THEN excluded.duration ELSE channel_videos.duration END,
                        create_time=CASE WHEN excluded.create_time > 0 THEN excluded.create_time ELSE channel_videos.create_time END,
                        view_count=MAX(COALESCE(channel_videos.view_count, 0), excluded.view_count),
                        like_count=MAX(COALESCE(channel_videos.like_count, 0), excluded.like_count),
                        comment_count=MAX(COALESCE(channel_videos.comment_count, 0), excluded.comment_count),
                        share_count=MAX(COALESCE(channel_videos.share_count, 0), excluded.share_count),
                        shadowban_status=CASE WHEN excluded.view_count > 0 AND channel_videos.shadowban_status IN ('', 'UNKNOWN', 'FLOP_0VIEW') THEN 'NORMAL' ELSE channel_videos.shadowban_status END,
                        video_url=COALESCE(NULLIF(excluded.video_url, ''), channel_videos.video_url)
                """, (
                    ch_id, vid, str(v.get("desc") or ""), str(v.get("cover_url") or ""),
                    int(v.get("duration") or 0), ct, vw, lk, cm, sh, sb, ch_country,
                    str(v.get("video_url") or ""),
                ))
    if v30 is not None:
        ch_cols = {r[1] for r in conn.execute("PRAGMA table_info(channels)").fetchall()}
        if "views_month" in ch_cols:
            conn.execute(
                "UPDATE channels SET views_month=?, view_count=MAX(COALESCE(view_count, 0), ?) WHERE id=?",
                (v30, v30, ch_id),
            )
        else:
            conn.execute(
                "UPDATE channels SET view_count=MAX(COALESCE(view_count, 0), ?) WHERE id=?",
                (v30, ch_id),
            )
    refresh_channel_view_count(conn, ch_id)
    columns = "status earned balance currency rpm video_count follower_count like_count view_count".split()
    row = conn.execute(f"SELECT {', '.join(columns)} FROM channels WHERE id=?", (ch_id,)).fetchone()
    record_channel_metrics(conn, ch_id, dict(zip(columns, row)))
    return True


def init_db():
    conn = connect_db(DB_PATH)
    configure_database(conn)
    cursor = conn.cursor()
    cursor.executescript("""
        CREATE TABLE IF NOT EXISTS channels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cookie TEXT UNIQUE,
            note TEXT,
            status TEXT DEFAULT 'CHƯA CHECK',
            earned REAL DEFAULT 0.0,
            balance REAL DEFAULT 0.0,
            currency TEXT DEFAULT '#',
            rpm REAL DEFAULT 0.0,
            country TEXT DEFAULT 'KR',
            kyc TEXT DEFAULT 'No',
            username TEXT DEFAULT '',
            nickname TEXT DEFAULT '',
            last_checked INTEGER DEFAULT 0,
            video_count INTEGER DEFAULT 0,
            follower_count INTEGER DEFAULT 0,
            like_count INTEGER DEFAULT 0,
            view_count INTEGER DEFAULT 0,
            vpn_config TEXT DEFAULT '',
            vpn_location TEXT DEFAULT '',
            profile_dir TEXT DEFAULT ''
            , cookie_hash TEXT DEFAULT NULL
        )
    """)

    # Auto-migrate existing columns if missing
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS channel_metrics_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_id INTEGER NOT NULL,
            captured_at TEXT,
            captured_ts INTEGER DEFAULT 0,
            status TEXT,
            earned REAL DEFAULT 0,
            balance REAL DEFAULT 0,
            currency TEXT DEFAULT '',
            rpm REAL DEFAULT 0,
            follower_count INTEGER DEFAULT 0,
            view_count INTEGER DEFAULT 0,
            like_count INTEGER DEFAULT 0,
            video_count INTEGER DEFAULT 0
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_metrics_channel
        ON channel_metrics_history(channel_id, captured_ts DESC)
    """)
    cursor.execute("PRAGMA table_info(channels)")
    existing_cols = [row[1] for row in cursor.fetchall()]
    if "vpn_config" not in existing_cols:
        cursor.execute("ALTER TABLE channels ADD COLUMN vpn_config TEXT DEFAULT ''")
    if "vpn_location" not in existing_cols:
        cursor.execute("ALTER TABLE channels ADD COLUMN vpn_location TEXT DEFAULT ''")
    if "profile_dir" not in existing_cols:
        cursor.execute("ALTER TABLE channels ADD COLUMN profile_dir TEXT DEFAULT ''")
    if "cookie_hash" not in existing_cols:
        cursor.execute("ALTER TABLE channels ADD COLUMN cookie_hash TEXT DEFAULT NULL")
    if "session_state" not in existing_cols:
        cursor.execute("ALTER TABLE channels ADD COLUMN session_state TEXT DEFAULT ''")
    if "session_checked_at" not in existing_cols:
        cursor.execute("ALTER TABLE channels ADD COLUMN session_checked_at INTEGER DEFAULT 0")
    if "original_country" not in existing_cols:  # nước gốc của kênh (GET /api/channels đọc cột này)
        cursor.execute("ALTER TABLE channels ADD COLUMN original_country TEXT DEFAULT ''")
    if "publisher" not in existing_cols:
        # Nhãn phân loại nguồn kênh (pub1 / pub2 / ...). '' = chưa gán.
        cursor.execute("ALTER TABLE channels ADD COLUMN publisher TEXT DEFAULT ''")
    if "nord_host" not in existing_cols:
        # Hostname NordVPN đang gán cho kênh (lấy động từ Nord API). '' = chưa gán.
        cursor.execute("ALTER TABLE channels ADD COLUMN nord_host TEXT DEFAULT ''")
    if "raise_config" not in existing_cols:
        cursor.execute("ALTER TABLE channels ADD COLUMN raise_config TEXT DEFAULT ''")
    if "cookie_injected_at" not in existing_cols:
        cursor.execute("ALTER TABLE channels ADD COLUMN cookie_injected_at INTEGER DEFAULT 0")
    if "views_month" not in existing_cols:
        cursor.execute("ALTER TABLE channels ADD COLUMN views_month INTEGER DEFAULT 0")
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS channel_videos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_id INTEGER NOT NULL,
            video_id TEXT NOT NULL,
            desc TEXT DEFAULT '',
            cover_url TEXT DEFAULT '',
            duration INTEGER DEFAULT 0,
            create_time INTEGER DEFAULT 0,
            view_count INTEGER DEFAULT 0,
            like_count INTEGER DEFAULT 0,
            comment_count INTEGER DEFAULT 0,
            share_count INTEGER DEFAULT 0,
            is_original INTEGER DEFAULT 1,
            is_prohibited INTEGER DEFAULT 0,
            is_reviewing INTEGER DEFAULT 0,
            shadowban_status TEXT DEFAULT 'NORMAL',
            country TEXT DEFAULT 'DE',
            video_url TEXT DEFAULT '',
            UNIQUE(channel_id, video_id),
            FOREIGN KEY(channel_id) REFERENCES channels(id) ON DELETE CASCADE
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS downloaded_videos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            original_url TEXT,
            platform TEXT DEFAULT 'TikTok',
            title TEXT DEFAULT '',
            author TEXT DEFAULT '',
            duration INTEGER DEFAULT 0,
            cover_url TEXT DEFAULT '',
            local_path TEXT DEFAULT '',
            file_size INTEGER DEFAULT 0,
            status TEXT DEFAULT 'COMPLETED',
            created_at INTEGER DEFAULT 0
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS download_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            total INTEGER NOT NULL,
            completed INTEGER DEFAULT 0,
            failed INTEGER DEFAULT 0,
            status TEXT DEFAULT 'QUEUED',
            error_message TEXT DEFAULT '',
            created_at INTEGER DEFAULT 0,
            finished_at INTEGER DEFAULT 0
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS render_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            input_video_path TEXT,
            output_video_path TEXT,
            title TEXT DEFAULT '',
            overlay_path TEXT DEFAULT '',
            audio_path TEXT DEFAULT '',
            flip INTEGER DEFAULT 1,
            speed REAL DEFAULT 1.04,
            crop_percent REAL DEFAULT 3.0,
            color_adjust INTEGER DEFAULT 1,
            use_gpu INTEGER DEFAULT 1,
            status TEXT DEFAULT 'COMPLETED',
            progress INTEGER DEFAULT 100,
            error_message TEXT DEFAULT '',
            created_at INTEGER DEFAULT 0,
            finished_at INTEGER DEFAULT 0
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS upload_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_id INTEGER,
            video_path TEXT,
            caption TEXT DEFAULT '',
            hashtags TEXT DEFAULT '',
            schedule_time INTEGER DEFAULT 0,
            status TEXT DEFAULT 'PENDING',
            result_url TEXT DEFAULT '',
            error_message TEXT DEFAULT '',
            created_at INTEGER DEFAULT 0,
            uploaded_at INTEGER DEFAULT 0,
            FOREIGN KEY(channel_id) REFERENCES channels(id) ON DELETE CASCADE
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS audit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            method TEXT NOT NULL,
            path TEXT NOT NULL,
            status_code INTEGER NOT NULL,
            created_at INTEGER NOT NULL
        )
    """)
    cursor.execute("PRAGMA table_info(upload_tasks)")
    upload_cols = [row[1] for row in cursor.fetchall()]
    upload_migrations = dict(publish_flow.UPLOAD_COLUMNS)
    for name, definition in upload_migrations.items():
        if name not in upload_cols:
            cursor.execute(f"ALTER TABLE upload_tasks ADD COLUMN {name} {definition}")

    # Encrypt legacy plaintext cookies and create a deterministic lookup hash.
    cursor.execute("SELECT id, cookie FROM channels")
    for channel_id, stored_cookie in cursor.fetchall():
        plain_cookie = SECRET_STORE.decrypt(stored_cookie or "")
        if not plain_cookie:
            continue
        cursor.execute(
            "UPDATE channels SET cookie=?, cookie_hash=? WHERE id=?",
            (SECRET_STORE.encrypt(plain_cookie), SECRET_STORE.fingerprint(plain_cookie), channel_id),
        )

    # Kênh chưa có cookie phải mang NULL, không phải '': SQLite coi hai chuỗi ''
    # là trùng nhau nên index duy nhất sẽ ném IntegrityError ngay lúc khởi động,
    # còn NULL thì luôn được coi là khác nhau. Dùng NULL giữ được ON CONFLICT
    # (cookie_hash) ở các lệnh upsert, thứ mà partial index sẽ làm hỏng.
    cursor.execute("UPDATE channels SET cookie_hash=NULL WHERE cookie_hash=''")
    # DB cũ mang partial index (WHERE cookie_hash != ''): CREATE ... IF NOT EXISTS
    # sẽ bỏ qua nó, khiến mọi lệnh ON CONFLICT(cookie_hash) ném lỗi "does not
    # match any PRIMARY KEY or UNIQUE constraint" và import luôn ra 0 dòng.
    legacy_index = cursor.execute(
        "SELECT sql FROM sqlite_master WHERE type='index' AND name='idx_channels_cookie_hash'"
    ).fetchone()
    if legacy_index and legacy_index[0] and "WHERE" in legacy_index[0].upper():
        cursor.execute("DROP INDEX idx_channels_cookie_hash")
    cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_channels_cookie_hash ON channels(cookie_hash)")
    # Metadata nội bộ của video TikTok (bkt_web/tiktok_metadata.py); NULL = TikTok không trả.
    video_cols = {r[1] for r in cursor.execute("PRAGMA table_info(channel_videos)").fetchall()}
    for col, decl in (("category_type", "INTEGER"), ("diversification_id", "INTEGER"),
                      ("meta_action", "TEXT DEFAULT ''"), ("penalty_context", "TEXT DEFAULT ''")):
        if col not in video_cols:
            cursor.execute(f"ALTER TABLE channel_videos ADD COLUMN {col} {decl}")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_channel_videos_channel_time ON channel_videos(channel_id, create_time DESC)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_upload_tasks_due ON upload_tasks(status, schedule_time, next_retry_at)")
    cursor.execute("""CREATE TABLE IF NOT EXISTS channel_session_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, channel_id INTEGER, state TEXT,
        source TEXT, created_at INTEGER)""")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_channel_session_events ON channel_session_events(channel_id, created_at)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_render_tasks_status ON render_tasks(status, created_at)")
    cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_downloaded_videos_url ON downloaded_videos(original_url)")


    # Tự động đồng bộ video_count / like_count / view_count từ channel_videos nếu có video
    cursor.execute("""
        UPDATE channels SET
            view_count = MAX(COALESCE(view_count, 0), (SELECT COALESCE(SUM(view_count), 0) FROM channel_videos WHERE channel_id = channels.id)),
            video_count = MAX(video_count, (SELECT COUNT(*) FROM channel_videos WHERE channel_id = channels.id)),
            like_count = MAX(like_count, (SELECT COALESCE(SUM(like_count), 0) FROM channel_videos WHERE channel_id = channels.id))
        WHERE id IN (SELECT DISTINCT channel_id FROM channel_videos)
    """)

    conn.commit()
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_audit_events_created ON audit_events(created_at DESC)")
    conn.commit()
    conn.close()

    moved = key_vault.migrate_legacy_keys()
    if moved:
        print(f"[KeyVault] Đã gom {len(moved)} khoá về kho chung: {', '.join(sorted(moved))}")

    sensitive_paths = [
        DB_PATH,
        SECRET_KEY_PATH,
        DATA_COOKIES_PATH,
        PROJECT_ROOT / "last_location" / "api_cookie.json",
        BASE_DIR / "37 uk.txt",
        BASE_DIR / "quy.txt",
    ]
    sensitive_paths.extend((BASE_DIR / "vpn_configs").glob("**/*.conf"))
    harden_file_permissions(sensitive_paths)

init_db()

# --- Helper: Parse Cookies ---
def parse_cookie_string(cookie_raw: str) -> Dict[str, str]:
    cookies = {}
    if not cookie_raw:
        return cookies
    for item in cookie_raw.strip().split(";"):
        if "=" in item:
            k, v = item.strip().split("=", 1)
            cookies[k.strip()] = v.strip()
    return cookies

def extract_country_from_cookie(cookie_dict: Dict[str, str]) -> str:
    for key in ["store-country-code", "store-country-code-src", "region"]:
        if key in cookie_dict and cookie_dict[key]:
            return cookie_dict[key].upper()
    return "KR"

def _blank_check_result(country: str = "") -> Dict[str, Any]:
    """Kết quả rỗng an toàn khi không quét được (giữ nguyên các cột số)."""
    return {
        "status": "CHƯA CHECK", "earned": 0.0, "balance": 0.0, "currency": "#",
        "rpm": 0.0, "country": (country or "").upper() or "KR", "kyc": "No",
        "username": "", "nickname": "", "video_count": 0, "follower_count": 0,
        "like_count": 0, "view_count": 0,
    }


# --- VPN enforcement --------------------------------------------------------
# Chính sách: MỌI request chạm tới TikTok phải đi qua WireGuard VPN đúng vùng
# của kênh. Không có tunnel thì KHÔNG gọi thẳng (tránh lộ IP thật) — hàm gọi
# phải coi đó là lỗi và bỏ qua kênh.
CHANNEL_PROXY_IDLE_TTL = int(os.environ.get("TOKMATRIX_CHANNEL_PROXY_IDLE_TTL", "300"))


def _own_channel_proxy(ch_id: int, country: str = "", vpn_config: str = "") -> Dict[str, Any]:
    """Tunnel WireGuard từ config riêng của kênh (gán config chưa ai dùng nếu kênh chưa có). Lỗi thì
    báo lỗi, KHÔNG lùi về server dùng chung. Tunnel tự tắt sau CHANNEL_PROXY_IDLE_TTL giây không dùng."""
    from bkt_web import vpn_manager
    conf = (vpn_config or "").strip()
    if not conf:
        c = connect_db(DB_PATH)
        try:
            row = c.execute("SELECT vpn_config, country FROM channels WHERE id=?", (ch_id,)).fetchone()
        finally:
            c.close()
        conf = ((row[0] if row else "") or "").strip()
        country = country or ((row[1] if row else "") or "")
    if not conf:
        conf = vpn_manager.assign_unique_vpn(ch_id, country) or ""
        if not conf:
            return {"ok": False, "error": "Kênh chưa có VPN riêng và không còn config trống cùng nước để gán"}
    try:
        tunnel = vpn_manager.start_wireguard_proxy(ch_id, conf, idle_ttl=CHANNEL_PROXY_IDLE_TTL)
        time.sleep(0.6)
        if not vpn_manager.tunnel_reaches(tunnel["socks_port"], timeout=4):
            tunnel = vpn_manager.start_verified_wireguard_proxy(ch_id, conf, tunnels=3)
            vpn_manager.mark_scan_tunnel(ch_id, CHANNEL_PROXY_IDLE_TTL, conf)
    except Exception as exc:
        return {"ok": False, "error": f"Không bật được VPN riêng của kênh ({vpn_manager.format_vpn_location(conf)}): {exc}"}
    return {
        "ok": True,
        "socks_port": tunnel["socks_port"],
        "socks5_url": tunnel["socks5_url"],
        "nord_host": "",
        "vpn_location": tunnel.get("location", ""),
    }


def ensure_channel_proxy(ch_id: int, country: str = "", vpn_config: str = "", nord_host: str = "") -> Dict[str, Any]:
    """Bảo đảm kênh có tunnel WireGuard đang chạy, trả về cổng SOCKS5.

    Nguồn VPN: lấy server WireGuard MỚI từ NordVPN API theo đúng quốc gia của
    kênh (không dùng file .conf tĩnh nữa). Server được chọn theo tải thấp nhất.
    Kênh nào đã gán sẵn hostname Nord thì tái dùng để giữ cùng một IP/vùng.
    Trả về {ok, socks_port, socks5_url, nord_host, vpn_location, error}.

    26/09: mặc định mỗi kênh dùng đúng config WireGuard riêng của nó (channels.vpn_config — cũng là
    đường lúc đăng bài), để một acc luôn ra từ MỘT IP riêng. Lối Nord động bên dưới dồn nhiều acc
    vào cùng server (61 acc trên uk6083, acc Đức ra IP Anh) → chỉ dùng khi TOKMATRIX_SHARED_NORD_PROXY=1.
    """
    if os.environ.get("TOKMATRIX_SHARED_NORD_PROXY", "0") != "1":
        return _own_channel_proxy(ch_id, country, vpn_config)
    VERIFIED_NORD_SERVERS = [
        ("uk2003.nordvpn.com", "K53l2wOIHU3262sX5N/5kAvCvt4r55lNui30EbvaDlE=", "GB • London #2003"),
        ("uk6083.nordvpn.com", "K53l2wOIHU3262sX5N/5kAvCvt4r55lNui30EbvaDlE=", "GB • London #6083"),
        ("uk6137.nordvpn.com", "K53l2wOIHU3262sX5N/5kAvCvt4r55lNui30EbvaDlE=", "GB • London #6137"),
        ("uk1741.nordvpn.com", "K53l2wOIHU3262sX5N/5kAvCvt4r55lNui30EbvaDlE=", "GB • London #1741"),
    ]

    cc = (country or "").strip().upper() or "DE"
    if cc == "UK":
        cc = "GB"

    host = (nord_host or "").strip()
    pub_key = ""
    city = ""
    name = ""

    # Các server Đức/Đông Âu hiện tại không nhận key WireGuard chung -> chuyển thẳng sang cụm UK đã xác thực
    use_fallback = (cc in {"DE", "BG", "LU"} or host.lower().startswith("de") or host.lower() == "uk6141.nordvpn.com")

    if not use_fallback and host:
        try:
            data = nord_api.get_nord_servers_for_country(cc)
            srv = next((x for x in data.get("servers", []) if x["hostname"].lower() == host.lower()), None)
            if srv:
                pub_key, city, name = srv["public_key"], srv.get("city", ""), srv.get("name", "")
            else:
                host = ""
        except Exception:
            host = ""

    if not use_fallback and not host:
        try:
            data = nord_api.get_nord_servers_for_country(cc)
            servers = data.get("servers", [])
            if servers:
                srv = servers[0]
                host, pub_key = srv["hostname"], srv["public_key"]
                city, name = srv.get("city", ""), srv.get("name", "")
            else:
                use_fallback = True
        except Exception:
            use_fallback = True

    if use_fallback or not host or not pub_key:
        fb_host, fb_key, fb_loc = VERIFIED_NORD_SERVERS[ch_id % len(VERIFIED_NORD_SERVERS)]
        host, pub_key, vpn_loc = fb_host, fb_key, fb_loc
    else:
        vpn_loc = " • ".join(x for x in (cc, city, name) if x) or host

    try:
        tunnel = nord_api.start_dynamic_nord_tunnel(host, pub_key)
    except Exception as exc:
        # Nếu server được chọn bị lỗi, thử fallback server an toàn
        fb_host, fb_key, fb_loc = VERIFIED_NORD_SERVERS[ch_id % len(VERIFIED_NORD_SERVERS)]
        try:
            tunnel = nord_api.start_dynamic_nord_tunnel(fb_host, fb_key)
            host, vpn_loc = fb_host, fb_loc
        except Exception:
            return {"ok": False, "error": f"Không bật được NordVPN tunnel ({host}): {exc}"}

    # Ghi lại server + nhãn hiển thị để lần sau tái dùng và hiện lên UI.
    try:
        c = connect_db(DB_PATH)
        c.execute("UPDATE channels SET nord_host=?, vpn_location=? WHERE id=?", (host, vpn_loc, ch_id))
        c.commit(); c.close()
    except Exception:
        pass

    return {
        "ok": True,
        "socks_port": tunnel["socks_port"],
        "socks5_url": tunnel["socks5_url"],
        "nord_host": host,
        "vpn_location": vpn_loc,
    }


# --- Core Checker Function ---
def _make_scan_session(socks_port: int):
    session = requests.Session(impersonate="chrome120")
    proxy_url = f"socks5h://127.0.0.1:{socks_port}"
    session.proxies = {"http": proxy_url, "https": proxy_url}
    session.headers.update({
        # Khớp TLS chrome120 của impersonate và máy thật (Linux): trước đây khai Mac Chrome 124 → cùng cookie + IP
        # mà lượt quét là "Mac", lượt đăng là "Linux" (owner 08/10, điều tra shadowban).
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Referer": "https://www.tiktok.com/",
        "Accept": "application/json, text/plain, */*",
    })
    return session


def check_single_cookie_live(cookie_str: str, note: str = "", socks_port: Optional[int] = None,
                             session: Optional[Any] = None) -> Dict[str, Any]:
    cookie_dict = parse_cookie_string(cookie_str)
    country = extract_country_from_cookie(cookie_dict)

    res = {
        "status": "DIE",
        "earned": 0.0,
        "balance": 0.0,
        "currency": "#",
        "rpm": 0.0,
        "country": country,
        "kyc": "No",
        "username": "",
        "nickname": "",
        "note": note,
        "video_count": 0,
        "follower_count": 0,
        "like_count": 0,
        "view_count": 0,
        # Chỉ True khi thực sự đọc được stats từ trang profile. Khi False, các
        # chỉ số ở trên là giá trị mặc định chứ không phải số liệu thật, nên
        # người gọi KHÔNG được ghi đè dữ liệu cũ bằng chúng.
        "profile_ok": False,
    }

    # Cookie rỗng/quá ngắn => không thể đăng nhập, KHÔNG được tự gán BKT.
    if not cookie_str or len(cookie_str) < 30:
        res["status"] = "DIE"
        res["error"] = "Cookie rỗng hoặc không hợp lệ"
        return res

    if not socks_port:
        # Không có tunnel VPN => không gọi thẳng TikTok (chống lộ IP thật).
        res["status"] = "LỖI VPN"
        res["error"] = "Chưa thiết lập được VPN vùng cho kênh"
        return res

    own_session = session is None
    if own_session:
        session = _make_scan_session(socks_port)
    else:
        session.cookies.clear()
    session.cookies.update(cookie_dict)

    try:
        # 1. Check Login / Account info
        try:
            acc_resp = session.get("https://www.tiktok.com/passport/web/account/info/", timeout=12)
            if acc_resp.status_code == 200:
                acc_data = acc_resp.json()
                if acc_data.get("message") == "success" and "data" in acc_data:
                    ud = acc_data["data"]
                    res["username"] = ud.get("username", "")
                    res["nickname"] = ud.get("screen_name", "")
                    if ud.get("country_code"):
                        res["country"] = ud["country_code"].upper()
                    res["status"] = "CHƯA BKT"
                else:
                    res["status"] = "DIE"
                    return res
            else:
                res["status"] = "DIE"
                return res
        except Exception as exc:
            res["status"] = "LỖI MẠNG"
            res["error"] = str(exc)
            return res

        # 2. Check Creator Rewards qua all_programs: trả JSON cấp gốc (không có "data"); CRP nằm trong
        #    active_m10n_programs với m10n_project=9 (đã kiểm chứng trên kênh BKT thật). Các endpoint
        #    /api/v1/creator_rewards/overview/ cũ giờ chỉ trả "url doesn't match" nên đã bỏ.
        try:
            from bkt_web import tiktok_verified as _tv
            r = session.get(
                "https://www.tiktok.com/tiktok/v1/creator/m10n_center/all_programs",
                # thiếu app_language/locale/tz_name -> TikTok trả 3016030 "Invalid parameters"
                params={**_tv.STUDIO, "tz_name": _tv.timezone_for(res.get("country") or "")[0]},
                timeout=10,
            )
            if r.status_code == 200 and "json" in (r.headers.get("content-type") or "").lower():
                data = r.json()
                if data.get("status_code") == 0 and any(
                    isinstance(p, dict) and (p.get("m10n_project") == 9 or "creator rewards" in str(p.get("title") or p.get("name") or "").lower())
                    for p in (data.get("active_m10n_programs") or [])
                ):
                    res["status"] = "BKT"
        except Exception:
            pass

        # 3. Check Wallet: /api/wallet/v1/home/ đã chết ("url doesn't match") -> dùng webcast get_total_balance
        #    (data.balance = {amount: đơn vị nhỏ nhất, decimal_place, code}).
        try:
            w_resp = session.get(
                "https://www.tiktok.com/webcast/wallet_api/get_total_balance",
                params={"aid": "1988", "device_platform": "web"},
                timeout=10,
            )
            if w_resp.status_code == 200:
                wj = w_resp.json()
                bal = ((wj.get("data") or {}).get("balance") or {}) if wj.get("status_code") == 0 else {}
                if bal.get("amount") is not None:
                    res["balance"] = float(bal["amount"]) / (10 ** int(bal.get("decimal_place") or 0))
                    res["currency"] = bal.get("code") or res.get("currency")
        except Exception:
            pass

        # 4. Fetch Profile Stats (Videos, Followers, Likes, Views)
        target_username = res["username"] or (note.split(" ")[0].split("(")[0].strip().replace("@", "") if note else "")
        if target_username:
            try:
                prof_headers = {
                    "Referer": f"https://www.tiktok.com/@{target_username}",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                }
                prof_resp = session.get(f"https://www.tiktok.com/@{target_username}", headers=prof_headers, timeout=12)
                match = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">(.*?)</script>', prof_resp.text)
                if match:
                    p_data = json.loads(match.group(1))
                    p_ud = p_data.get("__DEFAULT_SCOPE__", {}).get("webapp.user-detail", {}).get("userInfo", {})
                    st = p_ud.get("statsV2") or p_ud.get("stats") or {}
                    u_info = p_ud.get("user", {})
                    if u_info.get("nickname"):
                        res["nickname"] = u_info["nickname"]
                    video_count = _opt_nonneg_int(st.get("videoCount"))
                    followers = _opt_nonneg_int(st.get("followerCount"))
                    likes = _opt_nonneg_int(st.get("heartCount", st.get("heart")))
                    if None not in (video_count, followers, likes):
                        res.update(video_count=video_count, follower_count=followers, like_count=likes, profile_ok=True)

                    # KHÔNG gọi /api/post/item_list ở đây: TikTok đòi chữ ký thiết bị
                    # (msToken/X-Bogus) cho endpoint này, request không ký nhận về
                    # HTTP 200 với body RỖNG, nên .json() ném lỗi và view_count âm
                    # thầm nằm lại 0 cho mọi kênh. Tổng lượt xem được tính từ bảng
                    # channel_videos — dữ liệu do đường Playwright (trình duyệt thật,
                    # có ký) lấy về — xem refresh_channel_view_count().
            except Exception as e:
                print(f"[Profile] Error {target_username}: {e}")

        return res
    finally:
        if own_session:
            try:
                session.close()
            except Exception:
                pass

def _fetch_public_profile_growth(username: str, session: Optional[Any] = None) -> Optional[Dict[str, Any]]:
    try:
        username = tiktok_guest.clean_username(username)
        if session is None:
            with requests.Session() as public_session:
                return _fetch_public_profile_growth(username, session=public_session)
        session.cookies.clear()
        resp = session.get(f"https://www.tiktok.com/@{username}", headers={"Accept": "text/html"},
                           timeout=12, allow_redirects=False)
        if resp.status_code != 200:
            return None
        match = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">(.*?)</script>',
                          resp.text, re.S)
        if not match:
            return None
        detail = json.loads(match[1]).get("__DEFAULT_SCOPE__", {}).get("webapp.user-detail", {})
        if detail.get("statusCode") not in (None, 0, "0"):
            return None
        info = detail.get("userInfo") or {}
        stats = info.get("statsV2") or info.get("stats") or {}
        user = info.get("user") or {}
        if str(user.get("uniqueId") or username).lower() != username.lower():
            return None
        fl = _opt_nonneg_int(stats.get("followerCount"))
        likes = _opt_nonneg_int(stats.get("heartCount", stats.get("heart")))
        if fl is not None or likes is not None:
            return {"username": username, "nickname": str(user.get("nickname") or ""),
                    "follower_count": fl, "like_count": likes, "video_count": _opt_nonneg_int(stats.get("videoCount"))}
    except (ValueError, TypeError, AttributeError, tiktok_guest.GuestScanError, requests.RequestsError):
        return None
    return None


# --- API Models ---
class ImportItem(BaseModel):
    lines: str = Field(max_length=10 * 1024 * 1024)  # Format: "cookie" or "cookie | note"
    publisher: str = Field(default="", max_length=32)  # Nhãn nguồn kênh: pub1 / pub2 / ...

class UpdateNoteItem(BaseModel):
    note: str = Field(max_length=500)

# --- Endpoints ---
@app.get("/api/channels/roles")
def get_channel_roles():
    """Thể loại / việc của từng tài khoản (badge ở trang Kênh)."""
    from bkt_web import channel_roles
    return {"roles": {str(k): v for k, v in channel_roles.roles().items()}}


@app.get("/api/channels")
def get_channels(bundle: int = 0):
    conn = connect_db(DB_PATH)
    cursor = conn.cursor()
    ch_cols = {r[1] for r in cursor.execute("PRAGMA table_info(channels)").fetchall()}
    vm_expr = "COALESCE(views_month, 0)" if "views_month" in ch_cols else "0"
    cursor.execute(f"""
        SELECT id, note, status, earned, balance, currency, rpm, country, kyc, username, nickname, last_checked,
               video_count, follower_count, like_count, view_count, vpn_config, vpn_location, profile_dir,
               publisher, COALESCE(original_country, country) as original_country,
               COALESCE(session_state,''), COALESCE(session_checked_at,0), {vm_expr}
        FROM channels
        ORDER BY CASE
            WHEN LOWER(COALESCE(publisher, '')) = 'pub1' THEN 0
            WHEN COALESCE(publisher, '') != '' THEN 1
            ELSE 2
        END, LOWER(COALESCE(publisher, '')), id ASC
    """)
    rows = cursor.fetchall()
    health_summary = None
    if bundle:
        try:
            health_summary = account_pacing.get_cached_health_snapshot(conn=conn, max_age_sec=20.0)
        except Exception:
            health_summary = None
    conn.close()

    channels = []
    total_earned = 0.0
    total_balance = 0.0
    total_bkt = 0
    total_rpm = 0.0
    total_followers = 0
    total_videos = 0
    total_likes = 0
    total_views = 0
    bkt_count_for_rpm = 0

    for r in rows:
        ch = {
            "id": r[0],
            "note": r[1] or "",
            "status": r[2] or "CHƯA CHECK",
            "earned": r[3] or 0.0,
            "balance": r[4] or 0.0,
            "currency": r[5] or "#",
            "rpm": r[6] or 0.0,
            "country": r[7] or "",
            "kyc": r[8] or "No",
            "username": r[9] or "",
            "nickname": r[10] or "",
            "last_checked": r[11] or 0,
            "video_count": r[12] or 0,
            "follower_count": r[13] or 0,
            "like_count": r[14] or 0,
            "view_count": r[15] or 0,
            "vpn_config": r[16] or "",
            "vpn_location": r[17] or "",
            "profile_dir": r[18] or "",
            "publisher": r[19] or "",
            "original_country": r[20] or r[7] or "",
            "session_state": "OK" if str(r[21] or "").strip().lower() == "ok" else (r[21] or ""),
            "session_checked_at": r[22] or 0,
            "views_month": r[23] or 0,
            "has_cookie": True,
        }
        channels.append(ch)
        total_earned += ch["earned"]
        total_balance += ch["balance"]
        total_followers += ch["follower_count"]
        total_videos += ch["video_count"]
        total_likes += ch["like_count"]
        total_views += ch["view_count"]
        if ch["status"] in ("BKT", "ĐÃ BKT"):
            total_bkt += 1
            if ch["rpm"] > 0:
                total_rpm += ch["rpm"]
                bkt_count_for_rpm += 1

    avg_rpm = round(total_rpm / bkt_count_for_rpm, 2) if bkt_count_for_rpm > 0 else 0.0

    trashed_accounts = sum(account_pacing.is_trash_status(ch["status"]) for ch in channels)
    payload = {
        "channels": channels,
        "stats": {
            "total_accounts": len(channels),
            "active_accounts": len(channels) - trashed_accounts,
            "trashed_accounts": trashed_accounts,
            "total_bkt": total_bkt,
            "total_earned": round(total_earned, 2),
            "total_balance": round(total_balance, 2),
            "total_followers": total_followers,
            "total_videos": total_videos,
            "total_likes": total_likes,
            "total_views": total_views,
            "avg_rpm": avg_rpm,
        },
        "scan_status": scan_status,
    }
    if bundle:
        try:
            from bkt_web import channel_roles
            payload["roles"] = {str(k): v for k, v in channel_roles.roles().items()}
        except Exception:
            payload["roles"] = {}
        if health_summary:
            payload["health_summary"] = health_summary
    return payload


@app.post("/api/channels/{ch_id}/cookie")
def reveal_channel_cookie(ch_id: int):
    """Reveal one cookie only after an explicit user action in the local UI."""
    conn = connect_db(DB_PATH)
    row = conn.execute("SELECT cookie FROM channels WHERE id=?", (ch_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Kênh không tồn tại")
    return {"cookie": SECRET_STORE.decrypt(row[0])}

def normalize_publisher(value: str) -> str:
    """Chuẩn hoá nhãn publisher: chỉ giữ a-z, 0-9, '_' và '-'; '' = chưa gán."""
    slug = re.sub(r"[^a-z0-9_-]", "", (value or "").strip().lower())
    return slug[:32]


def parse_account_line(line: str) -> tuple[str, str, str]:
    """
    Parses an account line.
    Returns: (cookie, note, username)
    Supports:
    - 7-part pipe format: idTiktok|password|email|passmail|refreshToken|clientId|cookie
    - 2-part pipe format: cookie | note or note | cookie
    - Raw cookie string
    """
    line = line.strip()
    if not line or line.startswith("Định dạng") or line.startswith("idTiktok"):
        return "", "", ""

    parts = line.split("|")
    if len(parts) >= 7:
        username = parts[0].strip()
        cookie = parts[6].strip()
        email = parts[2].strip() if len(parts) > 2 else ""
        note = f"{username} ({email})" if email else username
        return cookie, note, username

    if len(parts) == 2:
        p0, p1 = parts[0].strip(), parts[1].strip()
        if "sessionid" in p0 or "store-country" in p0 or "ttwid" in p0:
            return p0, p1, ""
        else:
            return p1, p0, ""

    # Raw cookie
    return line, "", ""

@app.post("/api/channels/import")
def import_channels(item: ImportItem):
    lines = [l.strip() for l in item.lines.split("\n") if l.strip()]
    if not lines:
        raise HTTPException(status_code=400, detail="Không có cookie nào được nhập")

    conn = connect_db(DB_PATH)
    cursor = conn.cursor()

    imported_count = 0
    now = int(time.time())
    publisher = normalize_publisher(item.publisher)

    for line in lines:
        cookie, note, username = parse_account_line(line)
        if not cookie:
            continue

        c_dict = parse_cookie_string(cookie)
        country = extract_country_from_cookie(c_dict)
        picked_vpn = (
            vpn_manager.pick_shared_vpn_for_country(country)
            if vpn_manager.SHARE_TUNNEL
            else vpn_manager.pick_random_vpn(country)
        )
        vpn_conf = picked_vpn["rel_path"] if picked_vpn else ""
        vpn_loc = picked_vpn["label"] if picked_vpn else ""

        try:
            cookie_hash = SECRET_STORE.fingerprint(cookie)
            cursor.execute("""
                INSERT INTO channels (cookie, cookie_hash, note, status, country, username, vpn_config, vpn_location, last_checked, publisher)
                VALUES (?, ?, ?, 'CHƯA CHECK', ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cookie_hash) DO UPDATE SET
                    note=CASE WHEN excluded.note != '' THEN excluded.note ELSE channels.note END,
                    username=CASE WHEN excluded.username != '' THEN excluded.username ELSE channels.username END,
                    country=CASE WHEN excluded.country != '' THEN excluded.country ELSE channels.country END,
                    vpn_config=CASE WHEN channels.vpn_config = '' THEN excluded.vpn_config ELSE channels.vpn_config END,
                    vpn_location=CASE WHEN channels.vpn_location = '' THEN excluded.vpn_location ELSE channels.vpn_location END,
                    publisher=CASE WHEN excluded.publisher != '' THEN excluded.publisher ELSE channels.publisher END
            """, (SECRET_STORE.encrypt(cookie), cookie_hash, note, country, username, vpn_conf, vpn_loc, now, publisher))
            imported_count += 1
        except Exception as e:
            print(f"[Import] Warning: {e}")

    conn.commit()
    conn.close()
    return {"message": f"Đã nhập thành công {imported_count} tài khoản/cookie", "count": imported_count}

class ImportFileItem(BaseModel):
    file_path: str = Field(min_length=1, max_length=500)
    publisher: str = Field(default="", max_length=32)

@app.post("/api/channels/import-file")
def import_from_file(item: ImportFileItem):
    try:
        f_path = safe_child(PROJECT_ROOT, item.file_path, must_exist=True)
    except (ValueError, FileNotFoundError):
        raise HTTPException(status_code=400, detail="File phải nằm trong thư mục dự án")
    if not f_path.is_file() or f_path.stat().st_size > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File import không hợp lệ hoặc vượt quá 10 MB")

    try:
        with open(f_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        return import_channels(ImportItem(lines=content, publisher=item.publisher))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi đọc file {f_path.name}: {e}")


class PublisherAssignItem(BaseModel):
    ids: List[int] = Field(default_factory=list, max_length=5000)
    publisher: str = Field(default="", max_length=32)


@app.post("/api/channels/publisher")
def assign_publisher(item: PublisherAssignItem):
    """Gán / gỡ nhãn publisher (pub1, pub2, ...) cho danh sách kênh."""
    ids = [int(i) for i in item.ids if isinstance(i, int) or str(i).isdigit()]
    if not ids:
        raise HTTPException(status_code=400, detail="Chưa chọn kênh nào")

    publisher = normalize_publisher(item.publisher)
    conn = connect_db(DB_PATH)
    cursor = conn.cursor()
    placeholders = ",".join("?" for _ in ids)
    cursor.execute(
        f"UPDATE channels SET publisher=? WHERE id IN ({placeholders})",
        (publisher, *ids),
    )
    changed = cursor.rowcount
    conn.commit()
    conn.close()

    label = publisher.upper() if publisher else "Chưa gán"
    return {"message": f"Đã gán {changed} kênh vào {label}", "count": changed, "publisher": publisher}


@app.post("/api/channels/import-sample")
def import_sample_data():
    """Seeds the exact 12 sample accounts from the user's screenshot for instant demonstration."""
    sample_channels = [
        {"note": "News", "earned": 4.36, "rpm": 1.67, "kyc": "No", "status": "BKT", "qg": "KR", "cookie": "store-country-code=kr; sessionid=demo_news_01; msToken=5Wo_demo_1"},
        {"note": "News", "earned": 3.24, "rpm": 1.68, "kyc": "No", "status": "BKT", "qg": "KR", "cookie": "store-country-code=kr; sessionid=demo_news_02; msToken=5Wo_demo_2"},
        {"note": "News", "earned": 2.10, "rpm": 1.99, "kyc": "No", "status": "BKT", "qg": "KR", "cookie": "store-country-code=kr; sessionid=demo_news_03; msToken=5Wo_demo_3"},
        {"note": "KNN NEWS", "earned": 0.30, "rpm": 2.41, "kyc": "No", "status": "BKT", "qg": "KR", "cookie": "store-country-code=kr; sessionid=demo_knn; msToken=5Wo_demo_4"},
        {"note": "@newsenTV", "earned": 0.00, "rpm": 0.00, "kyc": "No", "status": "BKT", "qg": "KR", "cookie": "store-country-code=kr; sessionid=demo_newsen; msToken=5Wo_demo_5"},
        {"note": "YTN News", "earned": 0.09, "rpm": 0.31, "kyc": "No", "status": "BKT", "qg": "KR", "cookie": "store-country-code=kr; sessionid=demo_ytn; msToken=5Wo_demo_6"},
        {"note": "News SBS", "earned": 1.08, "rpm": 1.81, "kyc": "No", "status": "BKT", "qg": "KR", "cookie": "store-country-code=kr; sessionid=demo_sbs; msToken=5Wo_demo_7"},
        {"note": "ChannelA ...", "earned": 0.11, "rpm": 1.30, "kyc": "No", "status": "BKT", "qg": "KR", "cookie": "store-country-code=kr; sessionid=demo_channela; msToken=5Wo_demo_8"},
        {"note": "Newhan04", "earned": 0.00, "rpm": 0.00, "kyc": "No", "status": "BKT", "qg": "KR", "cookie": "msToken=5Wo_newhan04; store-country-code=kr; sessionid=demo_newhan04"},
        {"note": "Newhan05", "earned": 0.53, "rpm": 0.91, "kyc": "No", "status": "BKT", "qg": "KR", "cookie": "store-country-code=kr; sessionid=demo_newhan05; msToken=5Wo_demo_9"},
        {"note": "Newhan06", "earned": 0.00, "rpm": 0.00, "kyc": "No", "status": "BKT", "qg": "KR", "cookie": "store-country-code=kr; sessionid=demo_newhan06; msToken=5Wo_demo_10"},
        {"note": "SKK ...", "earned": 0.00, "rpm": 0.00, "kyc": "No", "status": "BKT", "qg": "KR", "cookie": "store-country-code=kr; sessionid=demo_skk; msToken=5Wo_demo_11"},
    ]

    conn = connect_db(DB_PATH)
    cursor = conn.cursor()
    now = int(time.time())

    for ch in sample_channels:
        cursor.execute("""
            INSERT INTO channels (cookie, cookie_hash, note, status, earned, rpm, country, kyc, currency, last_checked)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '#', ?)
            ON CONFLICT(cookie_hash) DO UPDATE SET
                note=excluded.note,
                status=excluded.status,
                earned=excluded.earned,
                rpm=excluded.rpm,
                country=excluded.country,
                kyc=excluded.kyc
        """, (SECRET_STORE.encrypt(ch["cookie"]), SECRET_STORE.fingerprint(ch["cookie"]), ch["note"], ch["status"], ch["earned"], ch["rpm"], ch["qg"], ch["kyc"], now))

    conn.commit()
    conn.close()
    return {"message": "Đã nạp 12 tài khoản mẫu chuẩn từ ảnh giao diện của bạn!", "count": len(sample_channels)}

@app.post("/api/channels/import-from-data-cookies")
def import_from_local_database():
    """Imports active sessions from data/Cookies if available."""
    if not DATA_COOKIES_PATH.exists():
        raise HTTPException(status_code=404, detail="File data/Cookies không tồn tại")

    try:
        from ssmatool_engine_mac.cookie_manager import CookieManager
        cookies = CookieManager.load_from_sqlite(DATA_COOKIES_PATH)
        c_str = "; ".join([f"{c['name']}={c['value']}" for c in cookies if c.get("value")])

        if not c_str:
            raise HTTPException(status_code=400, detail="Không tìm thấy cookie hợp lệ trong data/Cookies")

        country = "KR"
        for c in cookies:
            if c.get("name") == "store-country-code":
                country = c.get("value", "KR").upper()

        conn = connect_db(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO channels (cookie, cookie_hash, note, status, country, last_checked)
            VALUES (?, ?, ?, 'CHƯA CHECK', ?, ?)
            ON CONFLICT(cookie_hash) DO NOTHING
        """, (SECRET_STORE.encrypt(c_str), SECRET_STORE.fingerprint(c_str), f"Profile Gốc ({country})", country, int(time.time())))
        conn.commit()
        conn.close()
        return {"message": "Đã nạp thành công Cookie từ database data/Cookies!"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi đọc data/Cookies: {e}")

def run_scan_worker():
    global scan_status
    try:
        _run_scan_worker_inner()
    finally:
        # Không có finally ở đây thì một lỗi sớm (DB khoá, file hỏng) sẽ để cờ
        # is_scanning kẹt True vĩnh viễn và chặn mọi lần quét sau.
        with SCAN_LOCK:
            scan_status["is_scanning"] = False


def _run_scan_worker_inner():
    global scan_status
    with SCAN_LOCK:
        scan_status["is_scanning"] = True

    conn = connect_db(DB_PATH)
    cursor = conn.cursor()
    kr_clause = " WHERE UPPER(COALESCE(country,'')) != 'KR'" if ",KR," in _DRIVE_CC else ""
    cursor.execute(f"SELECT id, cookie, note, country, nord_host, username, COALESCE(vpn_config, ''), status FROM channels{kr_clause}")
    rows = [r[:7] for r in cursor.fetchall() if not _is_scan_skipped_status(r[7])]
    conn.close()

    with SCAN_LOCK:
        scan_status["total"] = len(rows)
        scan_status["completed"] = 0
        scan_status["errors"] = 0

    groups: Dict[str, List[tuple]] = {}
    for row in rows:
        ch_id = row[0]
        country = row[3] or ""
        vpn_conf = row[6] if len(row) > 6 else ""
        key = vpn_manager.vpn_region_for(country, vpn_conf) if vpn_manager.SHARE_TUNNEL else f"ch:{ch_id}"
        groups.setdefault(key, []).append(row)

    for _region_key, group_rows in groups.items():
        group_vpn_conf = ""
        if vpn_manager.SHARE_TUNNEL:
            eligible_rows = [r for r in group_rows if not _is_channel_scan_skipped(r[0])]
            for r in eligible_rows:
                vc = (r[6] if len(r) > 6 else "") or ""
                if vc.startswith("NordLive/"):
                    group_vpn_conf = vc
                    break
                if vc and not group_vpn_conf:
                    group_vpn_conf = vc
            if eligible_rows:
                leader = eligible_rows[0]
                ensure_channel_proxy(
                    leader[0],
                    country=leader[3] or "",
                    vpn_config=group_vpn_conf or (leader[6] if len(leader) > 6 else "") or "",
                    nord_host=leader[4] or "",
                )

        tls = threading.local()
        sessions_lock = threading.Lock()
        failover_lock = threading.Lock()
        sessions_to_close: List[Any] = []

        def _get_thread_session(socks_port: Optional[int]):
            sess = getattr(tls, "session", None)
            if sess is None or getattr(tls, "socks_port", None) != socks_port:
                if sess is not None:
                    try:
                        sess.close()
                    except Exception:
                        pass
                sess = _make_scan_session(socks_port)
                tls.session = sess
                tls.socks_port = socks_port
                with sessions_lock:
                    sessions_to_close.append(sess)
            return sess

        def check_and_update(item):
            nonlocal group_vpn_conf
            ch_id, stored_cookie, note, country, nord_host, db_username = item[:6]
            vpn_conf = (item[6] if len(item) > 6 else "") or group_vpn_conf
            with SCAN_LOCK:
                scan_status["current_account"] = note or f"ID {ch_id}"
            try:
                if _is_channel_scan_skipped(ch_id):
                    return
                # Giải mã trong try: 1 cookie sai khoá không được làm dừng cả lượt quét.
                cookie = SECRET_STORE.decrypt(stored_cookie)
                cur_conf = group_vpn_conf if vpn_manager.SHARE_TUNNEL else vpn_conf
                prox = ensure_channel_proxy(
                    ch_id,
                    country=country or "",
                    vpn_config=cur_conf,
                    nord_host=nord_host or "",
                )
                if not prox["ok"]:
                    res = {**_blank_check_result(country), "status": "LỖI VPN", "error": prox.get("error", "")}
                else:
                    sess = _get_thread_session(prox["socks_port"])
                    res = check_single_cookie_live(
                        cookie,
                        note=note,
                        socks_port=prox["socks_port"],
                        session=sess,
                    )
                if res.get("status") == "LỖI MẠNG" and prox.get("ok"):
                    # Thử lại 1 lần trên ĐÚNG VPN đang gán trước (tránh 1 request timeout làm đổi VPN cả cụm)
                    sess_retry = _get_thread_session(prox["socks_port"])
                    res = check_single_cookie_live(cookie, note=note, socks_port=prox["socks_port"], session=sess_retry)
                tunnel_dead = (res.get("status") == "LỖI VPN") or (
                    res.get("status") == "LỖI MẠNG"
                    and prox.get("ok")
                    and not vpn_manager.tunnel_reaches(prox["socks_port"])
                )
                if tunnel_dead and vpn_manager.SHARE_TUNNEL and str(cur_conf).startswith("NordLive/"):
                    with failover_lock:
                        if group_vpn_conf == cur_conf:
                            alt = vpn_manager.failover_regional_vpn(cur_conf, country or "")
                            if alt and alt.get("rel_path"):
                                print(f"[Scan] Failover VPN vùng {country or cur_conf}: {cur_conf} -> {alt['rel_path']}")
                                group_vpn_conf = alt["rel_path"]
                        retry_conf = group_vpn_conf
                    if retry_conf and retry_conf != cur_conf:
                        prox2 = ensure_channel_proxy(ch_id, country=country or "", vpn_config=retry_conf, nord_host=nord_host or "")
                        if prox2["ok"]:
                            sess2 = _get_thread_session(prox2["socks_port"])
                            res = check_single_cookie_live(cookie, note=note, socks_port=prox2["socks_port"], session=sess2)
                with closing(connect_db(DB_PATH)) as c_conn, c_conn:
                    c_conn.execute("BEGIN IMMEDIATE")
                    if not _is_channel_scan_skipped(ch_id, c_conn):
                        apply_check_result(c_conn, ch_id, res)
            except Exception as e:
                with SCAN_LOCK:
                    scan_status["errors"] += 1
                print(f"[Scan] Error checking ID {ch_id}: {e}")
            finally:
                with SCAN_LOCK:
                    scan_status["completed"] += 1

        try:
            # Conservative concurrency avoids TikTok rate limits and SQLite write spikes.
            with ThreadPoolExecutor(max_workers=4) as executor:
                list(executor.map(check_and_update, group_rows))
        finally:
            for sess in sessions_to_close:
                try:
                    sess.close()
                except Exception:
                    pass

    with SCAN_LOCK:
        scan_status["current_account"] = "Hoàn tất"
    try:
        account_pacing.export_health_snapshot()
    except Exception as exc:
        print(f"[Scan] Health snapshot: {type(exc).__name__}")

# Quét lại toàn bộ kênh định kỳ (owner 07/10: mỗi 6 giờ) — cùng hàm với nút "Quét tất cả"; bỏ lượt nếu đang có lần quét
# khác. TOKMATRIX_CHANNEL_RESCAN_MINUTES (mặc định 360, 0 = tắt). Lần đầu chạy sau một chu kỳ, không chạy lúc khởi động.
CHANNEL_RESCAN_MINUTES = int(os.environ.get("TOKMATRIX_CHANNEL_RESCAN_MINUTES", "360") or 0)


def run_channel_rescan_loop(stop: threading.Event) -> None:
    while not stop.wait(CHANNEL_RESCAN_MINUTES * 60):
        with SCAN_LOCK:
            if scan_status["is_scanning"]:
                print("[Rescan] Đang có lần quét khác — bỏ lượt này")
                continue
            scan_status["is_scanning"] = True
        try:
            print("[Rescan] Quét lại toàn bộ kênh")
            run_scan_worker()
        except Exception as exc:  # noqa: BLE001 — thread nền không được chết
            print(f"[Rescan] lỗi: {exc}")


CHANNEL_RESCAN_STOP = threading.Event()


@app.post("/api/channels/check-all")
def check_all_channels(background_tasks: BackgroundTasks):
    global scan_status
    with SCAN_LOCK:
        if scan_status["is_scanning"]:
            return {"message": "Đang trong quá trình quét, vui lòng chờ..."}
        scan_status["is_scanning"] = True

    background_tasks.add_task(run_scan_worker)
    return {"message": "Bắt đầu quét hàng loạt toàn bộ kênh!"}

def run_growth_scan_worker(include_views_30d: bool = False):
    try:
        _run_growth_scan_worker_inner(include_views_30d=include_views_30d)
    finally:
        with SCAN_LOCK:
            scan_status.update(is_scanning=False, current_account="Hoàn tất")


def _run_growth_scan_worker_inner(include_views_30d: bool = False):
    cutoff_30d = int(time.time()) - 30 * 86400
    known_30d_by_cid: Dict[int, list[str]] = {}
    with closing(connect_db(DB_PATH)) as conn:
        rows = [(cid, username, note) for cid, username, note, status in conn.execute(
            "SELECT id, COALESCE(username,''), COALESCE(note,''), status FROM channels ORDER BY id"
        ) if not _is_scan_skipped_status(status)]
        if include_views_30d:
            tbls = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            seen_by_cid: Dict[int, set[str]] = {}
            if "channel_videos" in tbls:
                for cid_v, vid in conn.execute(
                    "SELECT channel_id, video_id FROM channel_videos WHERE COALESCE(create_time, 0) >= ?",
                    (cutoff_30d,),
                ).fetchall():
                    s_vid = str(vid or "").strip()
                    if cid_v is not None and s_vid.isdigit():
                        seen_by_cid.setdefault(int(cid_v), set()).add(s_vid)
            if "used_video_ledger" in tbls:
                for cid_v, vid in conn.execute(
                    "SELECT channel_id, published_video_id FROM used_video_ledger "
                    "WHERE COALESCE(created_at, 0) >= ? AND COALESCE(published_video_id, '') != ''",
                    (cutoff_30d,),
                ).fetchall():
                    s_vid = str(vid or "").strip()
                    if cid_v is not None and s_vid.isdigit():
                        seen_by_cid.setdefault(int(cid_v), set()).add(s_vid)
            known_30d_by_cid = {k: sorted(v, reverse=True) for k, v in seen_by_cid.items()}
    with SCAN_LOCK:
        scan_status.update(is_scanning=True, total=len(rows), completed=0, updated=0, skipped=0, errors=0)
    writes = threading.Lock()
    tls = threading.local()
    sessions = []
    sessions_lock = threading.Lock()

    def scan(row):
        cid, username, note = row
        result = "skipped"
        with SCAN_LOCK:
            scan_status["current_account"] = username or f"ID {cid}"
        try:
            if _is_channel_scan_skipped(cid):
                return
            if not hasattr(tls, "session"):
                tls.session = requests.Session()
                with sessions_lock:
                    sessions.append(tls.session)
            clean_u = username.strip() or note.split(" ")[0].split("(")[0]
            stats = _fetch_public_profile_growth(clean_u, session=tls.session) or {}
            if include_views_30d and clean_u:
                v30_res = tiktok_guest.fetch_public_views_30d(
                    clean_u, known_ids=known_30d_by_cid.get(cid, ()), max_workers=6
                )
                if v30_res:
                    stats["views_30d"] = v30_res["views_30d"]
                    stats["items_30d"] = v30_res["items"]
            if stats:
                with writes, closing(connect_db(DB_PATH)) as conn, conn:
                    conn.execute("BEGIN IMMEDIATE")
                    if apply_growth_stats(conn, cid, stats):
                        result = "updated"
        except Exception as exc:
            result = "errors"
            print(f"[Growth scan] ID {cid}: {type(exc).__name__}")
        finally:
            with SCAN_LOCK:
                scan_status["completed"] += 1
                scan_status[result] += 1

    try:
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(scan, rows))
    finally:
        for session in sessions:
            session.close()
    try:
        account_pacing.export_health_snapshot()
    except Exception as exc:
        print(f"[Growth scan] Health snapshot: {type(exc).__name__}")


@app.post("/api/channels/scan-growth")
def scan_growth_channels(background_tasks: BackgroundTasks, views_30d: bool = True):
    with SCAN_LOCK:
        if scan_status["is_scanning"]:
            return {"message": "Đang có lượt quét kênh, vui lòng chờ"}
        scan_status.update(is_scanning=True, total=0, completed=0, errors=0, updated=0, skipped=0,
                           current_account="Đang chuẩn bị")
    background_tasks.add_task(run_growth_scan_worker, views_30d)
    suffix = " + View 30 ngày (0 cookie)" if views_30d else ""
    return {"message": f"Đã bắt đầu quét tăng trưởng{suffix} (bỏ qua kênh DIE và Thùng rác)"}


@app.post("/api/channels/scan-views-30d")
def scan_views_30d_channels(background_tasks: BackgroundTasks):
    return scan_growth_channels(background_tasks, views_30d=True)


@app.post("/api/channels/check-single/{ch_id}")
def check_single_channel(ch_id: int):
    conn = connect_db(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT cookie, note, country, nord_host, username FROM channels WHERE id=?", (ch_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Kênh không tồn tại")

    if _is_channel_trashed(ch_id, conn):
        conn.close()
        raise HTTPException(409, _TRASH_SCAN_DETAIL)
    cookie, note = SECRET_STORE.decrypt(row[0]), row[1]
    prox = ensure_channel_proxy(ch_id, country=row[2] or "", nord_host=row[3] or "")
    if not prox["ok"]:
        conn.close()
        raise HTTPException(status_code=502, detail=prox.get("error", "Không bật được VPN vùng cho kênh"))
    res = check_single_cookie_live(cookie, note=note, socks_port=prox["socks_port"])

    apply_check_result(conn, ch_id, res)
    conn.commit()
    conn.close()
    return {"message": "Đã cập nhật kênh thành công", "result": res}

def evaluate_video_diagnostics(video_item: dict, channel_country: str = "DE", author_username: str = "") -> dict:
    """
    Evaluates:
    - Shadowban / FYP status:
        - NORMAL: 🟢 Đạt xu hướng FYP (Bình thường)
        - UNORIGINAL_RESTRICTED: 🟠 Trùng lặp / Reup (Bị thuật toán loại khỏi FYP)
        - FLOP_0VIEW: 🟡 Cảnh báo Flop (0-View sau >24h)
        - LOW_REACH: 🟡 Phân phối thấp
        - BANNED: 🔴 Bị chặn / Vi phạm chính sách
        - REVIEWING: ⚪ Đang xét duyệt
        - PRIVATE_RESTRICTED: 🔒 Chỉ bạn bè / Riêng tư
    - Duplicate check (originalItem: True/False)
    - Time & duration
    - Target country
    """
    v_id = str(video_item.get("id") or video_item.get("video_id") or video_item.get("item_id") or "")
    desc = video_item.get("desc") or ""
    create_time = int(video_item.get("createTime") or video_item.get("create_time") or time.time())
    
    v_obj = video_item.get("video") or {}
    if isinstance(v_obj, dict) and v_obj.get("duration"):
        duration = int(v_obj["duration"])
    else:
        raw_dur = int(video_item.get("duration") or 0)
        # Studio manage/item_list/v1 trả duration theo mili-giây; web itemList trả theo giây
        duration = raw_dur // 1000 if ("item_id" in video_item and "video" not in video_item) else raw_dur
    raw_cover = (v_obj.get("cover") or v_obj.get("originCover")) if isinstance(v_obj, dict) else ""
    if not raw_cover:
        c_field = video_item.get("cover_url") or ""
        raw_cover = next((str(u) for u in c_field if u), "") if isinstance(c_field, list) else str(c_field)
    cover_url = str(raw_cover or "")
    
    st = video_item.get("stats") or video_item.get("statsV2") or {}
    view_count = int(st.get("playCount") if st.get("playCount") is not None else (video_item.get("view_count") if video_item.get("view_count") is not None else (video_item.get("play_count") or 0)))
    like_count = int(st.get("diggCount") if st.get("diggCount") is not None else (video_item.get("like_count") or 0))
    comment_count = int(st.get("commentCount") if st.get("commentCount") is not None else (video_item.get("comment_count") or 0))
    share_count = int(st.get("shareCount") if st.get("shareCount") is not None else (video_item.get("share_count") or 0))
    
    penalty_ctx = video_item.get("penaltyContext") or {}
    display_penalty_type = int(penalty_ctx.get("display_penalty_type") or 0)
    display_policy = int(penalty_ctx.get("display_policy") or 0)
    
    # Authentic TikTok unoriginal content check:
    # Do NOT rely on internal 'originalItem' flag which is False for all standard user uploads.
    # A true duplicate / reup penalty occurs when display_penalty_type > 0, display_policy > 0,
    # or an explicit unoriginal flag is set by moderation.
    is_unoriginal = (
        display_penalty_type > 0
        or display_policy > 0
        or video_item.get("is_unoriginal") is True
        or penalty_ctx.get("unoriginal") is True
    )
    is_orig = 0 if is_unoriginal else 1
    
    is_prohib = 1 if video_item.get("isProhibited") in (True, 1) else 0
    is_review = 1 if video_item.get("isReviewing") in (True, 1) or video_item.get("in_review") in (True, 1) else 0
    is_friend_only = 1 if video_item.get("forFriend") in (True, 1) or video_item.get("privateItem") in (True, 1) else 0
    
    now = int(time.time())
    age_hours = (now - create_time) / 3600
    
    if is_prohib:
        shadow_status = "BANNED"
    elif is_review:
        shadow_status = "REVIEWING"
    elif is_friend_only:
        shadow_status = "PRIVATE_RESTRICTED"
    elif is_orig == 0:
        shadow_status = "UNORIGINAL_RESTRICTED"
    elif age_hours > 24 and view_count == 0:
        shadow_status = "FLOP_0VIEW"
    elif age_hours > 24 and view_count < 10:
        shadow_status = "LOW_REACH"
    else:
        shadow_status = "NORMAL"

    lang_to_country = {
        "ko": "KR",
        "vi": "VN",
        "ja": "JP",
        "en": "US",
        "de": "DE",
        "fr": "FR",
        "es": "ES",
        "th": "TH",
        "id": "ID",
        "zh": "CN",
        "pt": "BR",
        "ru": "RU",
        "it": "IT",
    }
    raw_country = (channel_country or "").strip().upper()
    if len(raw_country) == 2 and raw_country != "KO":
        country = raw_country
    else:
        text_lang = (video_item.get("textLanguage") or "").lower()
        country = lang_to_country.get(text_lang) or "KR"
        
    v_url = video_item.get("video_url") or (f"https://www.tiktok.com/@{author_username}/video/{v_id}" if author_username and v_id else "")
    meta = tiktok_metadata.evaluate(video_item)

    return {
        "video_id": v_id,
        "desc": desc,
        "cover_url": cover_url,
        "duration": duration,
        "create_time": create_time,
        "view_count": view_count,
        "like_count": like_count,
        "comment_count": comment_count,
        "share_count": share_count,
        "is_original": is_orig,
        "is_prohibited": is_prohib,
        "is_reviewing": is_review,
        "shadowban_status": shadow_status,
        "country": country.upper(),
        "video_url": v_url,
        "category_type": (meta["category"] or {}).get("id"),
        "diversification_id": (meta["sub_niche"] or {}).get("id"),
        "meta_action": meta["action"],
        "penalty_context": meta["penalty"],
    }

async def fetch_tiktok_videos_real(username: str, cookie_str: str, max_wait: float = 45.0, socks_port: Optional[int] = None, channel_id: Optional[int] = None, days: int = 0) -> tuple[list, bool, str]:
    """
    Interception using system Chrome with authentic session cookies.
    Captures genuine TikTok item_list network response for the target account.

    Trả về (videos, captured, reason). `reason` mô tả vì sao không lấy được dữ
    liệu: trước đây mọi thất bại đều bị nuốt và người dùng chỉ thấy một lỗi 502
    trống, không phân biệt được "kênh không có video", "TikTok chặn" hay "hết
    giờ chờ" — ba tình huống cần ba cách xử lý khác hẳn nhau.
    """
    if not username:
        return [], False, "Kênh chưa có username để tra cứu"

    # Không có tunnel thì DỪNG, không gọi thẳng TikTok. Trước đây proxy chỉ được
    # gắn khi `socks_port` có giá trị, nên một lời gọi thiếu tham số sẽ lặng lẽ
    # mở TikTok bằng IP thật của máy chủ kèm cookie thật của kênh — đúng thứ
    # toàn bộ hệ thống VPN này sinh ra để tránh. check_single_cookie_live đã
    # chặn như vậy từ đầu; hai hàm Playwright thì chưa.
    if not socks_port:
        return [], False, "Chưa thiết lập được VPN vùng cho kênh; không gọi TikTok bằng IP máy chủ"

    cookie_list = []
    if cookie_str:
        for part in cookie_str.split(";"):
            if "=" in part:
                k, v = part.strip().split("=", 1)
                cookie_list.append({
                    "name": k.strip(),
                    "value": v.strip(),
                    "domain": ".tiktok.com",
                    "path": "/",
                })

    videos = []
    seen_ids: set[str] = set()
    response_captured = False
    has_more = True
    window_days = max(0, min(int(days or 0), 365))
    cutoff_ts = int(time.time()) - window_days * 86400 if window_days > 0 else 0
    oldest_unpinned_ct = 0
    event = asyncio.Event()
    # Ghi lại đúng những gì TikTok trả về cho item_list để chẩn đoán được.
    seen_item_list: list[tuple[int, int]] = []
    nav_error = ""

    from bkt_web import profile_session
    try:
        async with async_playwright() as p, \
                profile_session.scan_context(p, channel_id, socks_port, cookie_list, "scan-videos") as (context, mode):
            print(f"[Playwright] Quét video @{username} bằng đường {mode}")
            page = await context.new_page()

            async def on_response(response):
                nonlocal response_captured, has_more, oldest_unpinned_ct
                if "api/post/item_list" in response.url:
                    try:
                        body = await response.body()
                        seen_item_list.append((response.status, len(body)))
                        data = json.loads(body) if body else {}
                        if "itemList" in data:
                            response_captured = True
                            has_more = bool(data.get("hasMore"))
                            for item in data["itemList"]:
                                author_uid = (item.get("author", {}).get("uniqueId") or "").lower()
                                vid = str(item.get("id") or "")
                                if (not author_uid or author_uid == username.lower()) and (not vid or vid not in seen_ids):
                                    if vid:
                                        seen_ids.add(vid)
                                    videos.append(item)
                                    ct_val = int(item.get("createTime") or 0)
                                    if ct_val > 0 and not item.get("isPinnedItem"):
                                        oldest_unpinned_ct = min(oldest_unpinned_ct, ct_val) if oldest_unpinned_ct else ct_val
                        event.set()
                    except Exception:
                        event.set()

            page.on("response", on_response)
            try:
                await page.goto(f"https://www.tiktok.com/@{username}", wait_until="domcontentloaded", timeout=int(max_wait * 1000))
                try:
                    await asyncio.wait_for(event.wait(), timeout=15.0)
                except asyncio.TimeoutError:
                    pass
                idle = 0
                while window_days > 0 and response_captured and has_more and idle < 2 and len(videos) < 500:
                    if oldest_unpinned_ct and oldest_unpinned_ct < cutoff_ts:
                        break
                    prev_count = len(videos)
                    event.clear()
                    await page.mouse.wheel(0, 6000)
                    try:
                        await asyncio.wait_for(event.wait(), timeout=3.0)
                    except asyncio.TimeoutError:
                        pass
                    idle = idle + 1 if len(videos) == prev_count else 0
            except Exception as e:
                nav_error = str(e)
                print(f"[Playwright] Notice navigating @{username}: {e}")
    except profile_session.ProfileBusy:
        return [], False, "Chrome profile của kênh đang mở — bỏ qua lần quét này"
    except Exception as e:
        nav_error = str(e)
        print(f"[Playwright] Error fetching videos for @{username}: {e}")

    if response_captured:
        if cutoff_ts > 0:
            videos = [v for v in videos if int(v.get("createTime") or 0) == 0 or int(v.get("createTime") or 0) >= cutoff_ts]
        return videos, True, ""
    if nav_error:
        return videos, False, f"Không mở được trang @{username}: {nav_error[:200]}"
    if not seen_item_list:
        return videos, False, (
            f"TikTok không gọi API danh sách video cho @{username} trong 15 giây "
            "(trang có thể đang hiện xác minh, hoặc kênh không tồn tại)"
        )
    empty = [s for s in seen_item_list if s[1] == 0]
    if empty:
        return videos, False, (
            f"TikTok trả phản hồi RỖNG cho API danh sách video của @{username} "
            f"(HTTP {empty[0][0]}, 0 byte). Máy chủ này đang bị TikTok chặn đọc "
            "danh sách video — thường do IP trung tâm dữ liệu/VPN. Cookie và VPN "
            "của kênh vẫn hoạt động bình thường."
        )
    return videos, False, (
        f"API danh sách video của @{username} trả dữ liệu không đọc được: {seen_item_list}"
    )

def store_channel_videos(cursor, ch_id: int, found_videos: List[dict], replace: bool, days: int = 0) -> None:
    """Lưu video đã chẩn đoán vào channel_videos và cập nhật tổng của kênh."""
    window_days = max(0, int(days or 0))
    now_ts = int(time.time())
    window_cutoff = now_ts - window_days * 86400 if window_days > 0 else 0
    if replace and window_days <= 0:
        cursor.execute("DELETE FROM channel_videos WHERE channel_id=?", (ch_id,))

    # Save authentic videos to SQLite
    total_views = 0
    total_likes = 0
    kept_ids: list[str] = []
    for v in found_videos:
        total_views += v["view_count"]
        total_likes += v["like_count"]
        kept_ids.append(str(v["video_id"]))
        cursor.execute("""
            INSERT INTO channel_videos (
                channel_id, video_id, desc, cover_url, duration, create_time,
                view_count, like_count, comment_count, share_count,
                is_original, is_prohibited, is_reviewing, shadowban_status,
                country, video_url, category_type, diversification_id, meta_action, penalty_context
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(channel_id, video_id) DO UPDATE SET
                desc=excluded.desc,
                cover_url=excluded.cover_url,
                duration=excluded.duration,
                view_count=excluded.view_count,
                like_count=excluded.like_count,
                comment_count=excluded.comment_count,
                share_count=excluded.share_count,
                is_original=excluded.is_original,
                is_prohibited=excluded.is_prohibited,
                is_reviewing=excluded.is_reviewing,
                shadowban_status=excluded.shadowban_status,
                country=excluded.country,
                video_url=excluded.video_url,
                category_type=COALESCE(excluded.category_type, channel_videos.category_type),
                diversification_id=COALESCE(excluded.diversification_id, channel_videos.diversification_id),
                meta_action=CASE WHEN excluded.meta_action NOT IN ('', 'NO_PENALTY_DATA') THEN excluded.meta_action ELSE COALESCE(NULLIF(channel_videos.meta_action, ''), excluded.meta_action) END,
                penalty_context=CASE WHEN excluded.penalty_context NOT IN ('', '{}') THEN excluded.penalty_context ELSE channel_videos.penalty_context END
        """, (
            ch_id, v["video_id"], v["desc"], v["cover_url"], v["duration"], v["create_time"],
            v["view_count"], v["like_count"], v["comment_count"], v["share_count"],
            v["is_original"], v["is_prohibited"], v["is_reviewing"], v["shadowban_status"],
            v["country"], v["video_url"], v.get("category_type"), v.get("diversification_id"),
            v.get("meta_action") or "", json.dumps(v.get("penalty_context") or {}, ensure_ascii=False)
        ))

    if replace and window_days > 0:
        if kept_ids:
            marks = ",".join("?" for _ in kept_ids)
            cursor.execute(
                f"DELETE FROM channel_videos WHERE channel_id=? AND COALESCE(create_time, 0) >= ? AND video_id NOT IN ({marks})",
                (ch_id, window_cutoff, *kept_ids),
            )
        else:
            cursor.execute(
                "DELETE FROM channel_videos WHERE channel_id=? AND COALESCE(create_time, 0) >= ?",
                (ch_id, window_cutoff),
            )

    ch_cols = {r[1] for r in cursor.execute("PRAGMA table_info(channels)").fetchall()}
    has_vm = "views_month" in ch_cols
    cutoff_30d = now_ts - 30 * 86400
    views_30d = cursor.execute(
        "SELECT COALESCE(SUM(COALESCE(view_count, 0)), 0) FROM channel_videos WHERE channel_id=? AND (COALESCE(create_time, 0)=0 OR create_time>=?)",
        (ch_id, cutoff_30d),
    ).fetchone()[0]

    if window_days > 0:
        if has_vm:
            cursor.execute(
                """UPDATE channels SET
                    views_month=?,
                    view_count=MAX(COALESCE(view_count, 0), ?),
                    video_count=MAX(COALESCE(video_count, 0), ?),
                    like_count=MAX(COALESCE(like_count, 0), ?)
                WHERE id=?""",
                (int(views_30d), total_views, len(found_videos), total_likes, ch_id),
            )
        elif found_videos:
            cursor.execute(
                """UPDATE channels SET
                    view_count=MAX(COALESCE(view_count, 0), ?),
                    video_count=MAX(COALESCE(video_count, 0), ?),
                    like_count=MAX(COALESCE(like_count, 0), ?)
                WHERE id=?""",
                (total_views, len(found_videos), total_likes, ch_id),
            )
    elif found_videos:
        if has_vm:
            cursor.execute(
                """UPDATE channels SET
                    views_month=MAX(COALESCE(views_month, 0), ?),
                    view_count=?,
                    video_count=MAX(COALESCE(video_count, 0), ?),
                    like_count=MAX(COALESCE(like_count, 0), ?)
                WHERE id=?""",
                (int(views_30d), total_views, len(found_videos), total_likes, ch_id),
            )
        else:
            cursor.execute(
                """UPDATE channels SET
                    view_count=?,
                    video_count=MAX(video_count, ?),
                    like_count=MAX(like_count, ?)
                WHERE id=?""",
                (total_views, len(found_videos), total_likes, ch_id),
            )


async def fetch_channel_videos_authentic(ch_id: int, force_refresh: bool = False, local_only: bool = False, days: int = 0) -> List[dict]:
    """
    Fetches genuine channel videos. Never generates mock or fake data.
    If local_only=True, reads strictly from SQLite channel_videos cache (0 external API calls).
    """
    conn = connect_db(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT id, cookie, note, country, username, nickname, video_count, nord_host FROM channels WHERE id=?", (ch_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Kênh không tồn tại")

    ch_id, stored_cookie, note, country, username, nickname, video_count, ch_nord_host = row
    cookie = SECRET_STORE.decrypt(stored_cookie)
    clean_username = (username or "").strip()
    if not clean_username and note:
        clean_username = note.split(" ")[0].split("(")[0].strip().replace("@", "")

    if not force_refresh or local_only:
        cursor.execute("""
            SELECT video_id, desc, cover_url, duration, create_time, view_count, like_count,
                   comment_count, share_count, is_original, is_prohibited, is_reviewing,
                   shadowban_status, country, video_url, category_type, diversification_id,
                   meta_action, penalty_context
            FROM channel_videos WHERE channel_id=? ORDER BY create_time DESC
        """, (ch_id,))
        existing_rows = cursor.fetchall()
        if existing_rows:
            conn.close()
            videos = []
            for r in existing_rows:
                videos.append({
                    "video_id": r[0],
                    "desc": r[1],
                    "cover_url": r[2],
                    "duration": r[3],
                    "create_time": r[4],
                    "view_count": r[5],
                    "like_count": r[6],
                    "comment_count": r[7],
                    "share_count": r[8],
                    "is_original": r[9],
                    "is_prohibited": r[10],
                    "is_reviewing": r[11],
                    "shadowban_status": r[12],
                    "country": r[13],
                    "video_url": r[14],
                    "category_type": r[15],
                    "diversification_id": r[16],
                    "meta_action": r[17] or "NO_PENALTY_DATA",
                    "penalty_context": json.loads(r[18]) if r[18] else {},
                })
            return videos
        elif local_only or video_count == 0:
            # Đọc từ cache (local_only) hoặc kênh có 0 video: trả ngay lập tức, tuyệt đối không gọi API ngoài ngầm
            conn.close()
            return []

    if _is_channel_trashed(ch_id, conn):
        conn.close()
        raise HTTPException(409, _TRASH_SCAN_DETAIL)
    window_days = max(0, min(int(days or 0), 365))
    found_videos = []
    fetch_succeeded = False
    fetch_reason = "Kênh chưa có username để tra cứu"
    if window_days > 0:
        from bkt_web import tiktok_verified
        prox = await asyncio.to_thread(ensure_channel_proxy, ch_id, country=country or "", nord_host=ch_nord_host or "")
        if not prox["ok"]:
            conn.close()
            raise HTTPException(status_code=422, detail=prox.get("error", "Không bật được VPN vùng cho kênh"))
        raw_items = []
        if cookie:
            try:
                vres = await asyncio.to_thread(
                    tiktok_verified.fetch, cookie, prox["socks_port"], "videos", "", 1, country or "", days=window_days
                )
                if vres.get("ok"):
                    raw_items = (vres.get("data") or {}).get("item_list") or []
                    fetch_succeeded = True
                    fetch_reason = ""
                else:
                    fetch_reason = vres.get("error", "Studio không trả danh sách video")
            except Exception as exc:
                fetch_reason = str(exc)
        if not fetch_succeeded and clean_username:
            raw_items, fetch_succeeded, fetch_reason = await fetch_tiktok_videos_real(
                clean_username, cookie, socks_port=prox["socks_port"], channel_id=ch_id, days=window_days
            )
        if fetch_succeeded:
            for item in raw_items:
                found_videos.append(evaluate_video_diagnostics(item, channel_country=country, author_username=clean_username))
    elif clean_username:
        raw_items = []
        try:
            fast_embed = await asyncio.to_thread(tiktok_guest.fetch_embed_items, clean_username, 60)
            if fast_embed and fast_embed.get("items"):
                raw_items = fast_embed["items"]
                fetch_succeeded = True
                fetch_reason = ""
        except Exception:
            pass
        if not fetch_succeeded:
            prox = await asyncio.to_thread(ensure_channel_proxy, ch_id, country=country or "", nord_host=ch_nord_host or "")
            if prox["ok"]:
                raw_items, fetch_succeeded, fetch_reason = await fetch_tiktok_videos_real(
                    clean_username, cookie, socks_port=prox["socks_port"], channel_id=ch_id
                )
            else:
                raw_items, fetch_reason = [], prox.get("error", "Không bật được VPN vùng cho kênh")
            if not prox["ok"] and not fetch_succeeded:
                conn.close()
                raise HTTPException(status_code=422, detail=fetch_reason)
        for item in raw_items:
            diag = evaluate_video_diagnostics(item, channel_country=country, author_username=clean_username)
            found_videos.append(diag)

    if force_refresh and not fetch_succeeded:
        conn.close()
        raise HTTPException(
            status_code=422,
            detail=f"{fetch_reason.rstrip('. ')}. Dữ liệu cache cũ được giữ nguyên.",
        )

    store_channel_videos(cursor, ch_id, found_videos, replace=force_refresh, days=window_days)
    conn.commit()
    conn.close()
    return found_videos

@app.get("/api/channels/{ch_id}/videos")
async def get_channel_videos(ch_id: int, refresh: bool = False, days: int = 0):
    conn = connect_db(DB_PATH)
    cursor = conn.cursor()
    ch_cols = {r[1] for r in cursor.execute("PRAGMA table_info(channels)").fetchall()}
    vm_expr = "COALESCE(views_month, 0)" if "views_month" in ch_cols else "0"
    cursor.execute(f"""
        SELECT id, note, status, earned, balance, currency, rpm, country, kyc, username, nickname,
               video_count, follower_count, like_count, view_count, COALESCE(last_checked, 0), {vm_expr}
        FROM channels WHERE id=?
    """, (ch_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Kênh không tồn tại")

    ch_info = {
        "id": row[0],
        "note": row[1] or "",
        "status": row[2] or "CHƯA CHECK",
        "earned": row[3] or 0.0,
        "balance": row[4] or 0.0,
        "currency": row[5] or "#",
        "rpm": row[6] or 0.0,
        "country": row[7] or "KR",
        "kyc": row[8] or "No",
        "username": row[9] or "",
        "nickname": row[10] or "",
        "video_count": row[11] or 0,
        "follower_count": row[12] or 0,
        "like_count": row[13] or 0,
        "view_count": row[14] or 0,
        "last_checked": row[15] or 0,
        "views_month": row[16] or 0,
    }

    window_days = max(0, min(int(days or 0), 365))
    fetch_kw = {"days": window_days} if window_days > 0 else {}
    videos = await fetch_channel_videos_authentic(ch_id, force_refresh=refresh, local_only=not refresh, **fetch_kw)

    total_vids = len(videos)
    orig_count = sum(1 for v in videos if v["is_original"] == 1)
    dup_count = total_vids - orig_count
    orig_rate = round((orig_count / total_vids) * 100, 1) if total_vids > 0 else 100.0
    fyp_eligible = sum(1 for v in videos if v["shadowban_status"] == "NORMAL")
    shadow_or_flop = sum(1 for v in videos if v["shadowban_status"] in ("FLOP_0VIEW", "UNORIGINAL_RESTRICTED", "BANNED", "LOW_REACH"))
    v_views = sum(v["view_count"] for v in videos)
    v_likes = sum(v["like_count"] for v in videos)
    videos_30d, views_30d = _compute_30d_stats(videos)

    return {
        "channel": ch_info,
        "videos": videos,
        "cached": not refresh,
        "strategy": tiktok_metadata.analyze_channel_strategy(videos),
        "health_summary": {
            "total_videos": total_vids,
            "original_count": orig_count,
            "duplicate_count": dup_count,
            "originality_rate": orig_rate,
            "fyp_eligible_count": fyp_eligible,
            "shadowban_or_flop_count": shadow_or_flop,
            "total_views": v_views,
            "total_likes": v_likes,
            "videos_30d": videos_30d,
            "views_30d": views_30d,
        }
    }

NOTICE_GROUP_LABELS = {
    1: "Lượt thích",
    2: "Bình luận",
    3: "Người theo dõi mới",
    4: "Nhắc đến (@Mentions)",
    5: "TikTok Team / Hệ thống",
    6: "Hoạt động khác",
    7: "Video được nhắc tới",
}


def _notice_text(item: dict) -> str:
    """Trích một đoạn mô tả dễ đọc từ một mục thông báo TikTok (cấu trúc rất
    đa dạng theo từng loại), ưu tiên nội dung văn bản, sau đó tới quan hệ user."""
    for key in ("content", "notice_content", "text", "title"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, dict):
            txt = val.get("text") or val.get("content") or val.get("desc")
            if isinstance(txt, str) and txt.strip():
                return txt.strip()
    # Một số loại gói thông tin trong các khối con
    for key in ("comment", "digg", "follow", "at", "mention", "system"):
        sub = item.get(key)
        if isinstance(sub, dict):
            from_user = sub.get("from_user") or sub.get("user") or {}
            name = from_user.get("nickname") or from_user.get("unique_id") or ""
            body = sub.get("content") or sub.get("comment_text") or ""
            joined = " ".join(x for x in (name, body) if x).strip()
            if joined:
                return joined
    return ""


async def fetch_tiktok_notifications_real(cookie_str: str, max_wait: float = 18.0, socks_port: Optional[int] = None, channel_id: Optional[int] = None) -> tuple[list, bool, str]:
    """Đọc thông báo (inbox notice) của một tài khoản qua Chrome + cookie thật.

    Không tự ký X-Bogus/X-Gnarly: điều hướng vào tiktok.com đã đăng nhập rồi để
    chính JS của TikTok gọi và ký `api/notice/multi`, ta chỉ chặn response.
    Bổ sung một lần gọi fetch trong page context làm phương án dự phòng.
    Trả về: (danh_sách_thông_báo, có_bắt_được_response, thông_điệp_lỗi).
    """
    # Cùng lý do như fetch_tiktok_videos_real: thiếu tunnel thì dừng hẳn, tuyệt
    # đối không mở TikTok bằng IP máy chủ với cookie thật của kênh.
    if not socks_port:
        return [], False, "Chưa thiết lập được VPN vùng cho kênh; không gọi TikTok bằng IP máy chủ"

    cookie_list = []
    for part in (cookie_str or "").split(";"):
        if "=" in part:
            k, v = part.strip().split("=", 1)
            cookie_list.append({
                "name": k.strip(), "value": v.strip(),
                "domain": ".tiktok.com", "path": "/",
            })
    if not cookie_list:
        return [], False, "Cookie rỗng hoặc không hợp lệ"

    notices: list = []
    seen_ids: set = set()
    captured = False
    err = ""
    tiktok_status = {"msg": ""}

    def ingest(payload: dict):
        nonlocal captured
        # Nhận diện response hợp lệ dù rỗng: status_code == 0 là thành công.
        code = payload.get("status_code", payload.get("statusCode"))
        if code is not None and code != 0:
            tiktok_status["msg"] = payload.get("status_msg") or payload.get("statusMsg") or f"status_code={code}"
        elif code == 0:
            captured = True  # phiên còn sống, inbox có thể rỗng
        groups = payload.get("notice_lists") or payload.get("noticeLists") or []
        for grp in groups:
            gid = grp.get("group_id") or grp.get("groupId") or 0
            for item in (grp.get("list") or []):
                nid = str(item.get("nid") or item.get("notice_id") or id(item))
                if nid in seen_ids:
                    continue
                seen_ids.add(nid)
                captured = True
                notices.append({
                    "group_id": gid,
                    "group_label": NOTICE_GROUP_LABELS.get(gid, f"Nhóm {gid}"),
                    "type": item.get("type", 0),
                    "create_time": item.get("create_time") or item.get("createTime") or 0,
                    "has_read": bool(item.get("has_read", item.get("hasRead", False))),
                    "text": _notice_text(item),
                })

    from bkt_web import profile_session
    try:
        async with async_playwright() as p, \
                profile_session.scan_context(p, channel_id, socks_port, cookie_list, "scan-notices") as (context, _mode):
            page = await context.new_page()

            async def on_response(response):
                if "/api/notice/multi" in response.url:
                    try:
                        ingest(await response.json())
                    except Exception:
                        pass

            page.on("response", on_response)

            async def drive():
                await page.goto("https://www.tiktok.com/foryou", wait_until="domcontentloaded", timeout=int(max_wait * 1000))
                # Mở panel thông báo để TikTok tự gọi notice/multi (nếu có nút).
                try:
                    inbox = await page.query_selector('[data-e2e="nav-notification"], [data-e2e="inbox-icon"]')
                    if inbox:
                        await inbox.click()
                except Exception:
                    pass
                await page.wait_for_timeout(3500)
                # Dự phòng: gọi trong page context để webmssdk ký giúp.
                if not captured:
                    data = await page.evaluate(
                        """async () => {
                            const r = await fetch('/api/notice/multi/?aid=1988&count=20&scenario=0', {credentials:'include'});
                            return await r.json();
                        }"""
                    )
                    if isinstance(data, dict):
                        ingest(data)

            try:
                # Trần thời gian cứng để endpoint không bao giờ treo vô hạn dù
                # Chrome kẹt hay TikTok không phản hồi.
                await asyncio.wait_for(drive(), timeout=max_wait + 15)
            except asyncio.TimeoutError:
                err = "Quá thời gian chờ đọc thông báo (Chrome/TikTok không phản hồi)"
            except Exception as e:
                err = str(e)
    except profile_session.ProfileBusy:
        return [], False, "Chrome profile của kênh đang mở — bỏ qua lần đọc thông báo này"
    except Exception as e:
        err = str(e)

    notices.sort(key=lambda n: n.get("create_time", 0), reverse=True)
    return notices, captured, err or tiktok_status["msg"]


@app.get("/api/channels/{ch_id}/notifications")
async def get_channel_notifications(ch_id: int):
    """Đọc thông báo TikTok cho đúng tài khoản được bấm chọn."""
    conn = connect_db(DB_PATH)
    row = conn.execute(
        "SELECT cookie, username, note, status, country, nord_host FROM channels WHERE id=?", (ch_id,)
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Kênh không tồn tại")

    cookie = SECRET_STORE.decrypt(row[0] or "")
    if not cookie or len(cookie) < 30:
        raise HTTPException(status_code=400, detail="Kênh chưa có cookie hợp lệ để đọc thông báo")

    prox = ensure_channel_proxy(ch_id, country=row[4] or "", nord_host=row[5] or "")
    if not prox["ok"]:
        raise HTTPException(status_code=502, detail=prox.get("error", "Không bật được VPN vùng cho kênh"))
    notices, captured, err = await fetch_tiktok_notifications_real(cookie, socks_port=prox["socks_port"], channel_id=ch_id)
    unread = sum(1 for n in notices if not n["has_read"])
    return {
        "channel": {"id": ch_id, "username": row[1] or "", "note": row[2] or "", "status": row[3] or ""},
        "notifications": notices,
        "unread_count": unread,
        "captured": captured,
        "error": err,
        "vpn_location": prox.get("vpn_location", ""),
    }


VIDEO_SCAN_LOCK = threading.Lock()
video_scan_status: Dict[str, Any] = {
    "running": False, "total": 0, "done": 0, "updated": 0, "failed": 0, "videos": 0,
    "current": "", "errors": [], "started_at": 0, "finished_at": 0,
    "scope": "all", "days": 0,
}


def _video_scan_worker(rows, days: int = 0) -> None:
    """Quét video thật của từng kênh (cookie + VPN riêng của kênh), như nút quét video của một kênh."""
    window_days = max(0, min(int(days or 0), 365))
    fetch_kw = {"days": window_days} if window_days > 0 else {}

    def one(row):
        ch_id, username = row
        with VIDEO_SCAN_LOCK:
            video_scan_status["current"] = f"#{ch_id} @{username}"
        try:
            if _is_channel_scan_skipped(ch_id):
                with VIDEO_SCAN_LOCK:
                    video_scan_status["done"] += 1
                return
            count, ok, err = len(asyncio.run(fetch_channel_videos_authentic(ch_id, force_refresh=True, **fetch_kw))), True, ""
        except HTTPException as exc:
            if exc.status_code == 409 and exc.detail == _TRASH_SCAN_DETAIL:
                with VIDEO_SCAN_LOCK:
                    video_scan_status["done"] += 1
                return
            count, ok, err = 0, False, f"#{ch_id} @{username}: {exc.detail}"
        except Exception as exc:  # một kênh lỗi không được dừng cả lượt quét
            count, ok, err = 0, False, f"#{ch_id} @{username}: {exc}"
        with VIDEO_SCAN_LOCK:
            video_scan_status["done"] += 1
            video_scan_status["videos"] += count
            if ok:
                video_scan_status["updated"] += 1
            else:
                video_scan_status["failed"] += 1
                video_scan_status["errors"] = (video_scan_status["errors"] + [str(err)[:300]])[-50:]

    try:
        # 2 kênh một lúc: mỗi kênh mở tunnel VPN riêng, chung trần tunnel với đăng bài
        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(one, rows))
    finally:
        try:
            account_pacing.export_health_snapshot()
        except Exception as exc:
            print(f"[Video scan] Health snapshot: {type(exc).__name__}")
        with VIDEO_SCAN_LOCK:
            video_scan_status["running"] = False
            video_scan_status["current"] = "Hoàn tất"
            video_scan_status["finished_at"] = int(time.time())


@app.post("/api/channels/scan-videos-all")
def scan_all_channel_videos(background_tasks: BackgroundTasks, skip_cached: bool = False, scope: str = "all", days: int = 0):
    """Quét video mọi kênh còn sống (hoặc chỉ acc chưa BKT với scope='unmonetized'), hỗ trợ cửa sổ days ngày (vd days=30)."""
    scope_norm = "unmonetized" if str(scope or "").strip().lower() in ("unmonetized", "chua_bkt", "non_bkt") else "all"
    window_days = max(0, min(int(days or 0), 365))
    conn = connect_db(DB_PATH)
    try:
        # Cách ly kênh KR khỏi VPS khi bật TOKMATRIX_DRIVE_ONLY_COUNTRIES có KR (JP vẫn cho phép quét từ VPS)
        kr_clause = " AND UPPER(COALESCE(country,'')) != 'KR'" if ",KR," in _DRIVE_CC else ""
        rows = [
            (cid, username)
            for cid, username, status in conn.execute(
                "SELECT id, COALESCE(username,''), status FROM channels "
                f"WHERE 1=1{kr_clause} ORDER BY id"
            )
            if not _is_scan_skipped_status(status)
            and (scope_norm != "unmonetized" or not _is_monetized_status(status))
        ]
        if skip_cached:
            cached = {r[0] for r in conn.execute("SELECT DISTINCT channel_id FROM channel_videos").fetchall()}
            rows = [r for r in rows if r[0] not in cached]
    finally:
        conn.close()
    with VIDEO_SCAN_LOCK:
        if video_scan_status["running"]:
            return {"message": "Đang quét video, vui lòng chờ...", **video_scan_status}
        video_scan_status.update(running=True, total=len(rows), done=0, updated=0, failed=0, videos=0,
                                 current="", errors=[], started_at=int(time.time()), finished_at=0,
                                 scope=scope_norm, days=window_days)
    if window_days > 0:
        background_tasks.add_task(_video_scan_worker, rows, days=window_days)
    else:
        background_tasks.add_task(_video_scan_worker, rows)
    scope_lbl = "chưa bật kiếm tiền" if scope_norm == "unmonetized" else "còn sống"
    day_lbl = f" ({window_days} ngày gần nhất)" if window_days > 0 else ""
    return {
        "message": f"Bắt đầu quét video{day_lbl} cho {len(rows)} kênh {scope_lbl} (cookie + VPN của từng kênh)",
        "total": len(rows),
        "scope": scope_norm,
        "days": window_days,
    }


@app.get("/api/channels/scan-videos-all/status")
def scan_all_channel_videos_status():
    with VIDEO_SCAN_LOCK:
        return dict(video_scan_status)


@app.post("/api/channels/{ch_id}/scan-videos")
async def scan_channel_videos_endpoint(ch_id: int, days: int = 0):
    window_days = max(0, min(int(days or 0), 365))
    fetch_kw = {"days": window_days} if window_days > 0 else {}
    videos = await fetch_channel_videos_authentic(ch_id, force_refresh=True, **fetch_kw)
    try:
        account_pacing.export_health_snapshot()
    except Exception:
        pass
    videos_30d, views_30d = _compute_30d_stats(videos)
    day_lbl = f" trong {window_days} ngày" if window_days > 0 else ""
    return {
        "message": f"Đã quét và cập nhật thành công {len(videos)} video thật{day_lbl} từ TikTok!",
        "count": len(videos),
        "days": window_days,
        "videos_30d": videos_30d,
        "views_30d": views_30d,
    }

@app.post("/api/channels/{ch_id}/scan-videos-guest")
async def scan_channel_videos_guest(ch_id: int, max_items: int = 60):
    """Quét danh sách video như khách, không cookie (tiktok_guest); TikTok chặn mềm thì quét lại qua VPN riêng của kênh.

    Video đã lưu chỉ bị thay khi TikTok trả danh sách; lỗi thì giữ nguyên cache.
    """
    conn = connect_db(DB_PATH)
    try:
        row = conn.execute("SELECT username, note, original_country, country, status FROM channels WHERE id=?", (ch_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Kênh không tồn tại")
    if account_pacing.is_trash_status(row[4]):
        raise HTTPException(409, _TRASH_SCAN_DETAIL)
    username = (row[0] or "").strip() or (row[1] or "").split(" ")[0].split("(")[0].strip().replace("@", "")
    try:
        result = await stats_routes.guest_items(username, max_items=max_items)
    except tiktok_guest.GuestScanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException as exc:
        raise HTTPException(status_code=exc.status_code, detail=f"{exc.detail}. Dữ liệu cache cũ được giữ nguyên.") from exc
    country = row[2] or row[3] or "DE"
    videos = [evaluate_video_diagnostics(item, channel_country=country, author_username=result["username"])
              for item in result["items"]]
    conn = connect_db(DB_PATH)
    try:
        store_channel_videos(conn.cursor(), ch_id, videos, replace=True)
        conn.commit()
    finally:
        conn.close()
    try:
        account_pacing.export_health_snapshot()
    except Exception:
        pass
    actions: Dict[str, int] = {}
    for v in videos:
        actions[v["meta_action"]] = actions.get(v["meta_action"], 0) + 1
    strategy = tiktok_metadata.analyze_channel_strategy(videos)
    return {"count": len(videos), "pages": result["pages"], "has_more": result["has_more"], "actions": actions,
            "strategy": strategy, "via": result["via"],
            "message": f"Đã quét {len(videos)} video của @{result['username']} "
                       f"(khách, {'qua VPN của kênh' if result['via'] == 'vpn' else 'không VPN'})"}

@app.post("/api/channels/{ch_id}/scan-videos-guest")
async def scan_channel_videos_guest(ch_id: int, max_items: int = 60):
    """Quét danh sách video như khách, không cookie (tiktok_guest); TikTok chặn mềm thì quét lại qua VPN riêng của kênh.

    Video đã lưu chỉ bị thay khi TikTok trả danh sách; lỗi thì giữ nguyên cache.
    """
    conn = connect_db(DB_PATH)
    try:
        row = conn.execute("SELECT username, note, original_country, country FROM channels WHERE id=?", (ch_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Kênh không tồn tại")
    username = (row[0] or "").strip() or (row[1] or "").split(" ")[0].split("(")[0].strip().replace("@", "")
    try:
        result = await stats_routes.guest_items(username, max_items=max_items)
    except tiktok_guest.GuestScanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException as exc:
        raise HTTPException(status_code=exc.status_code, detail=f"{exc.detail}. Dữ liệu cache cũ được giữ nguyên.") from exc
    country = row[2] or row[3] or "DE"
    videos = [evaluate_video_diagnostics(item, channel_country=country, author_username=result["username"])
              for item in result["items"]]
    conn = connect_db(DB_PATH)
    try:
        store_channel_videos(conn.cursor(), ch_id, videos, replace=True)
        conn.commit()
    finally:
        conn.close()
    try:
        account_pacing.export_health_snapshot()
    except Exception:
        pass
    actions: Dict[str, int] = {}
    for v in videos:
        actions[v["meta_action"]] = actions.get(v["meta_action"], 0) + 1
    strategy = tiktok_metadata.analyze_channel_strategy(videos)
    return {"count": len(videos), "pages": result["pages"], "has_more": result["has_more"], "actions": actions,
            "strategy": strategy, "via": result["via"],
            "message": f"Đã quét {len(videos)} video của @{result['username']} "
                       f"(khách, {'qua VPN của kênh' if result['via'] == 'vpn' else 'không VPN'})"}

@app.put("/api/channels/{ch_id:int}")
def update_channel_note(ch_id: int, item: UpdateNoteItem):
    conn = connect_db(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("UPDATE channels SET note=? WHERE id=?", (item.note, ch_id))
    conn.commit()
    conn.close()
    return {"message": "Đã cập nhật ghi chú"}

@app.delete("/api/channels/{ch_id:int}")
def delete_channel(ch_id: int):
    conn = connect_db(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM channel_videos WHERE channel_id=?", (ch_id,))
    cursor.execute("DELETE FROM channels WHERE id=?", (ch_id,))
    conn.commit()
    conn.close()
    return {"message": "Đã xóa kênh"}

@app.delete("/api/channels")
def clear_all_channels():
    conn = connect_db(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM channel_videos")
    cursor.execute("DELETE FROM channels")
    conn.commit()
    conn.close()
    return {"message": "Đã xóa toàn bộ danh sách kênh"}

@app.get("/api/scan-status")
def get_scan_status():
    with SCAN_LOCK:
        return dict(scan_status)

# --- VPN & Profile Management Endpoints ---
class AssignVpnItem(BaseModel):
    vpn_config: str


@app.post("/api/channels/vpn/auto-assign-all")
def api_auto_assign_vpn_all():
    if vpn_manager.SHARE_TUNNEL:
        res = vpn_manager.consolidate_shared_vpns()
        total = res.get("total_channels", 0)
        groups = len(res.get("by_region", {}))
        return {
            "success": True,
            "message": f"Đã gom {total} kênh vào {groups} VPN dùng chung theo quốc gia (đổi {res.get('updated', 0)} kênh)!",
            "count": total,
            "updated": res.get("updated", 0),
            "by_region": res.get("by_region", {}),
        }

    conn = connect_db(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT id, country, vpn_config FROM channels")
    rows = c.fetchall()

    # Gom theo quốc gia rồi bốc không hoàn lại, để mỗi kênh một server khác nhau.
    by_country: Dict[str, List[int]] = {}
    for ch_id, country, _vpn_conf in rows:
        by_country.setdefault((country or "KR").upper(), []).append(ch_id)

    updated = 0
    changed_ids: List[int] = []
    for target_country, ch_ids in by_country.items():
        picks = vpn_manager.pick_distinct_vpns(target_country, len(ch_ids))
        for ch_id, picked in zip(ch_ids, picks):
            cur = c.execute(
                "UPDATE channels SET vpn_config=?, vpn_location=? WHERE id=? AND COALESCE(vpn_config,'')!=?",
                (picked["rel_path"], picked["label"], ch_id, picked["rel_path"]),
            )
            if cur.rowcount:
                updated += cur.rowcount
                changed_ids.append(int(ch_id))
    conn.commit()
    conn.close()
    if changed_ids:
        try:
            from bkt_web import account_pacing
            account_pacing.set_rest(changed_ids, days=1.0, reason="ngâm VPN mới 24h sau khi đổi VPN")
        except Exception:
            pass
    return {"success": True, "message": f"Đã tự động gán WireGuard VPN cho {updated} kênh (ngâm 24h)!", "count": updated}

@app.post("/api/channels/{ch_id}/vpn/assign")
def api_assign_channel_vpn(ch_id: int, item: AssignVpnItem):
    try:
        vpn_manager.resolve_vpn_config(item.vpn_config)
    except (ValueError, FileNotFoundError):
        raise HTTPException(status_code=400, detail="Cấu hình VPN không hợp lệ")
    conn = connect_db(DB_PATH)
    c = conn.cursor()
    old_row = c.execute("SELECT COALESCE(vpn_config,'') FROM channels WHERE id=?", (ch_id,)).fetchone()
    old_conf = str(old_row[0] or "") if old_row else ""
    label = vpn_manager.format_vpn_location(item.vpn_config)
    c.execute("UPDATE channels SET vpn_config=?, vpn_location=? WHERE id=?", (item.vpn_config, label, ch_id))
    conn.commit()
    conn.close()
    if old_conf != item.vpn_config:
        try:
            from bkt_web import account_pacing
            account_pacing.set_rest([int(ch_id)], days=1.0, reason=f"ngâm VPN mới 24h ({item.vpn_config})")
        except Exception:
            pass
    return {"success": True, "vpn_config": item.vpn_config, "vpn_location": label}


class BuildProfilesItem(BaseModel):
    publisher: Optional[str] = None       # 'pub1' / 'pub2' / None = tất cả
    channel_ids: Optional[List[int]] = None
    inject_cookie: bool = True
    only_missing: bool = True             # bỏ qua kênh đã có profile


PROFILE_BUILD_STATUS: Dict[str, Any] = {
    "running": False, "total": 0, "completed": 0, "ok": 0, "failed": 0,
    "current": "", "errors": [],
}


def _run_profile_build(ch_ids: List[int], inject_cookie: bool) -> None:
    def on_progress(idx, total, done, failed):
        PROFILE_BUILD_STATUS.update({
            "completed": idx, "ok": len(done), "failed": len(failed),
            "current": (done[-1]["username"] if done else ""),
            "errors": failed[-5:],
        })
    try:
        vpn_manager.build_profiles_for_channels(ch_ids, inject_cookie=inject_cookie, progress_cb=on_progress)
    finally:
        PROFILE_BUILD_STATUS["running"] = False


@app.post("/api/channels/profiles/build")
def api_build_profiles(item: BuildProfilesItem, background: BackgroundTasks):
    """Dựng sẵn Chrome profile khớp quốc gia cho một dàn kênh (chạy nền)."""
    if PROFILE_BUILD_STATUS["running"]:
        raise HTTPException(status_code=409, detail="Đang có tiến trình dựng profile chạy dở")

    conn = connect_db(DB_PATH)
    if item.channel_ids:
        rows = conn.execute(
            f"SELECT id FROM channels WHERE id IN ({','.join('?' * len(item.channel_ids))})",
            item.channel_ids,
        ).fetchall()
    elif item.publisher:
        rows = conn.execute("SELECT id FROM channels WHERE publisher=? ORDER BY id", (item.publisher,)).fetchall()
    else:
        rows = conn.execute("SELECT id FROM channels ORDER BY id").fetchall()
    ch_ids = [r[0] for r in rows]

    if item.only_missing and ch_ids:
        have = {
            r[0] for r in conn.execute(
                f"SELECT id FROM channels WHERE id IN ({','.join('?' * len(ch_ids))}) AND trim(coalesce(profile_dir,''))<>''",
                ch_ids,
            ).fetchall()
        }
        ch_ids = [i for i in ch_ids if i not in have]
    conn.close()

    if not ch_ids:
        return {"message": "Không có kênh nào cần dựng profile", "total": 0}

    PROFILE_BUILD_STATUS.update({
        "running": True, "total": len(ch_ids), "completed": 0,
        "ok": 0, "failed": 0, "current": "", "errors": [],
    })
    background.add_task(_run_profile_build, ch_ids, item.inject_cookie)
    return {"message": f"Bắt đầu dựng profile cho {len(ch_ids)} kênh", "total": len(ch_ids)}


@app.get("/api/channels/profiles/build-status")
def api_build_profiles_status():
    return PROFILE_BUILD_STATUS


@app.post("/api/channels/{ch_id}/profile/build")
def api_build_one_profile(ch_id: int):
    import asyncio
    try:
        return asyncio.run(vpn_manager.build_channel_profile(ch_id))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# --- Màn hình từ xa (noVNC) -------------------------------------------------
# Trên VPS, Chrome của mỗi kênh chạy trên màn hình ảo :1 nên bấm "mở trình duyệt"
# ở máy người dùng sẽ không thấy gì. Nếu websockify đang phục vụ, giao diện sẽ
# mở kèm tab noVNC. Chạy trên máy cá nhân thì không có cổng này và mọi thứ giữ
# nguyên như cũ.
NOVNC_INTERNAL_PORT = int(os.environ.get("TOKMATRIX_NOVNC_PORT", "6080"))
REMOTE_VIEW_URL = os.environ.get("TOKMATRIX_VNC_URL", "/vnc/")


def remote_view_available() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", NOVNC_INTERNAL_PORT), timeout=0.4):
            return True
    except OSError:
        return False


@app.get("/api/system/remote-view")
def api_remote_view():
    """Cho giao diện biết có màn hình từ xa để mở kèm hay không."""
    return {"available": remote_view_available(), "url": REMOTE_VIEW_URL}


@app.post("/api/channels/{ch_id}/profile/launch")
def api_launch_channel_profile(ch_id: int):
    try:
        res = vpn_manager.launch_channel_browser_profile(ch_id)
        if isinstance(res, dict) and remote_view_available():
            res["remote_view_url"] = REMOTE_VIEW_URL
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/channels/{ch_id}/profile/open-login")
def api_open_profile_login(ch_id: int):
    """Mở profile hiện hình tại trang đăng nhập để người vận hành thao tác qua noVNC."""
    conn = connect_db(DB_PATH)
    row = conn.execute("SELECT COALESCE(session_state,'') FROM channels WHERE id=?", (ch_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy kênh")
    try:
        res = vpn_manager.launch_channel_browser_profile(
            ch_id, start_url="https://www.tiktok.com/login", sync_cookie=row[0] != "LOGGED_OUT",
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    if isinstance(res, dict) and remote_view_available():
        res["remote_view_url"] = REMOTE_VIEW_URL
    return res


@app.post("/api/channels/{ch_id}/profile/save-session")
async def api_save_profile_session(ch_id: int):
    """Sau khi đăng nhập tay: đóng Chrome đang mở, đọc cookie của profile qua VPN của kênh."""
    from bkt_web import profile_session
    from bkt_web.tiktok_publisher import resolve_headless

    conn = connect_db(DB_PATH)
    row = conn.execute("SELECT vpn_config, COALESCE(profile_dir,'') FROM channels WHERE id=?", (ch_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy kênh")
    vpn_config, profile_dir = row
    if profile_dir and not Path(profile_dir).is_dir():
        _alt_p = BASE_DIR / "profiles" / Path(profile_dir).name
        if _alt_p.is_dir():
            profile_dir = str(_alt_p)
    if not profile_dir or not Path(profile_dir).is_dir():
        raise HTTPException(status_code=409, detail="Kênh chưa có Chrome profile")
    if not vpn_config:
        # Mọi kết nối đi ra phải qua VPN của kênh — không mở TikTok bằng IP máy chủ.
        raise HTTPException(status_code=409, detail="Kênh chưa gán VPN")
    if not await asyncio.to_thread(profile_session.terminate_external_chrome, Path(profile_dir)):
        raise HTTPException(status_code=409, detail="Chrome của profile chưa đóng — đóng cửa sổ rồi thử lại")

    started = False
    try:
        tunnel = vpn_manager.start_wireguard_proxy(ch_id, vpn_config)
        started = True
        with profile_session.acquire(ch_id, "save-session"):
            async with async_playwright() as p:
                context, _ = await profile_session.open_context(
                    p, ch_id, tunnel["socks_port"], resolve_headless(None), inject_db_cookie=False,
                )
                try:
                    page = await context.new_page()
                    await page.goto("https://www.tiktok.com/", wait_until="domcontentloaded", timeout=30000)
                    await page.wait_for_timeout(2000)
                    if await profile_session.is_logged_out(page):
                        profile_session.mark_session(ch_id, "LOGGED_OUT", "save-session")
                        raise HTTPException(409, detail="Chưa đăng nhập xong")
                    if not await profile_session.write_back(ch_id, context):
                        profile_session.mark_session(ch_id, "LOGGED_OUT", "save-session")
                        raise HTTPException(409, detail="Không đọc được sessionid — đăng nhập lại rồi lưu")
                    profile_session.mark_session(ch_id, "OK", "save-session")
                    return {"success": True, "session_state": "OK"}
                finally:
                    try:
                        await context.close()
                    except Exception:
                        pass
                    profile_session.stop_resident_session(Path(profile_dir))
    except profile_session.ProfileBusy as exc:
        raise HTTPException(409, detail=f"Profile đang bận ({exc.reason})")
    finally:
        if started:
            try:
                vpn_manager.stop_wireguard_proxy(ch_id)
            except Exception:
                pass


@app.get("/api/channels/{ch_id}/vpn/check-full")
def api_check_channel_vpn_full(ch_id: int):
    conn = connect_db(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT vpn_config, country, username, note, cookie, vpn_location FROM channels WHERE id=?", (ch_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Không tìm thấy kênh")
    
    vpn_conf, country, username, note, stored_cookie, vpn_loc = row
    cookie = SECRET_STORE.decrypt(stored_cookie)
    country = (country or "DE").upper()
    
    # Auto-assign if missing
    if not vpn_conf:
        picked = vpn_manager.pick_random_vpn(country)
        if not picked:
            conn.close()
            raise HTTPException(status_code=400, detail=f"Không có cấu hình VPN cho quốc gia {country}")
        vpn_conf = picked["rel_path"]
        vpn_loc = picked["label"]
        c.execute("UPDATE channels SET vpn_config=?, vpn_location=? WHERE id=?", (vpn_conf, vpn_loc, ch_id))
        conn.commit()
    conn.close()

    res = vpn_manager.check_vpn_ip_and_tiktok(
        conf_rel_path=vpn_conf,
        channel_id=ch_id,
        cookie_str=cookie,
        target_country=country
    )
    res["channel_id"] = ch_id
    res["channel_name"] = f"@{username}" if username else (note or f"Kênh #{ch_id}")
    res["channel_country"] = country
    res["vpn_location"] = vpn_loc or res.get("location")
    
    # Also add legacy fields for backward compatibility
    if res.get("api", {}).get("success"):
        res["ip"] = res["api"].get("ip")
        res["time_ms"] = res["api"].get("latency_ms")
    return res

@app.get("/api/channels/{ch_id}/vpn/test")
def api_test_channel_vpn(ch_id: int):
    return api_check_channel_vpn_full(ch_id)


# --- Module 4: Auto Upload (Playwright TikTok Publisher) ---

@app.get("/api/upload/library-videos")
def api_list_library_videos():
    """Aggregates all publishable videos from Compare Studio and Render Engine."""
    videos = []
    
    # From Compare Studio
    if AUTO_COMPARE_VIDEOS_DIR.exists():
        for vdir in sorted(AUTO_COMPARE_VIDEOS_DIR.iterdir(), key=lambda d: d.stat().st_mtime if d.is_dir() else 0, reverse=True):
            if not vdir.is_dir():
                continue
            slug = vdir.name
            renders_dir = vdir / "renders"
            mp4s = sorted(list(renders_dir.glob("*.mp4")), key=lambda f: f.stat().st_mtime, reverse=True) if renders_dir.exists() else []
            if not mp4s:
                continue
            
            # Get publishing kit for title/hashtags
            pub = get_compare_publishing_kit(slug) or {}
            titles = pub.get("titles", [])
            title = titles[0].get("title", slug) if titles else slug.replace("-", " ").title()
            hashtags = pub.get("hashtagString", "#fyp #viral")
            
            # Thumbnail
            thumb = None
            thumb_candidates = list(vdir.glob("thumbnail.*")) + list(vdir.glob("poster.*"))
            if thumb_candidates:
                thumb = f"/api/compare-videos/video/{slug}/thumbnail"
            
            videos.append({
                "id": f"compare:{slug}",
                "source": "compare",
                "slug": slug,
                "title": title,
                "hashtags": hashtags,
                "video_path": str(mp4s[0]),
                "stream_url": f"/api/compare-videos/video/{slug}/stream",
                "thumbnail_url": thumb,
                "created_at": int(mp4s[0].stat().st_mtime),
            })
    
    # From Render Tasks
    conn = connect_db(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT id, title, output_video_path, created_at FROM render_tasks WHERE status='COMPLETED' ORDER BY created_at DESC LIMIT 50")
    for row in c.fetchall():
        rid, name, out_path, created = row
        if out_path and os.path.exists(out_path):
            videos.append({
                "id": f"render:{rid}",
                "source": "render",
                "slug": f"render-{rid}",
                "title": name or f"Render #{rid}",
                "hashtags": "#fyp #viral",
                "video_path": out_path,
                "stream_url": None,
                "thumbnail_url": None,
                "created_at": created or 0,
            })
    conn.close()
    return {"videos": videos}

class UploadTaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_id: Optional[int] = None
    channel_ids: Optional[List[int]] = None
    video_path: Optional[str] = ""
    render_task_id: Optional[int] = None
    caption: str = Field(default="", max_length=2200)
    hashtags: Optional[str] = "#foryou #fyp #viral"
    delay_minutes: Optional[int] = Field(default=0, ge=0, le=525600)
    schedule_minutes: Optional[int] = Field(default=0, ge=0, le=525600)
    scheduled_timestamp: Optional[int] = 0
    stagger_minutes: Optional[int] = Field(default=20, ge=0, le=1440)
    ai_generated: bool = True

@app.post("/api/upload/create-task")
def create_upload_task(item: UploadTaskCreate):
    conn = connect_db(DB_PATH)
    c = conn.cursor()
    video_file = item.video_path
    if not video_file and item.render_task_id:
        c.execute("SELECT output_video_path FROM render_tasks WHERE id=?", (item.render_task_id,))
        row = c.fetchone()
        if row and row[0]:
            video_file = row[0]
        else:
            video_file = f"render_task_{item.render_task_id}.mp4"
    
    now = int(time.time())
    
    # Determine base schedule time
    if item.scheduled_timestamp and item.scheduled_timestamp > 0:
        base_sched = item.scheduled_timestamp
    else:
        delay = item.delay_minutes or item.schedule_minutes or 0
        base_sched = now + (delay * 60) if delay > 0 else now
    
    # Determine channel list
    ch_ids = []
    if item.channel_ids and len(item.channel_ids) > 0:
        ch_ids = item.channel_ids
    elif item.channel_id:
        ch_ids = [item.channel_id]
    
    if not ch_ids:
        conn.close()
        raise HTTPException(status_code=400, detail="Chưa chọn kênh đăng")

    ch_ids = list(dict.fromkeys(ch_ids))
    placeholders = ",".join("?" for _ in ch_ids)
    existing_ids = {row[0] for row in c.execute(f"SELECT id FROM channels WHERE id IN ({placeholders})", ch_ids)}
    if existing_ids != set(ch_ids):
        conn.close()
        raise HTTPException(status_code=400, detail="Danh sách kênh chứa ID không tồn tại")

    if any(_is_channel_trashed(cid, conn) for cid in ch_ids):
        conn.close()
        raise HTTPException(409, _TRASH_SCHEDULE_DETAIL)

    if not video_file or not Path(video_file).is_file():
        conn.close()
        raise HTTPException(status_code=400, detail="Video không tồn tại")
    resolved_video = Path(video_file).resolve()
    allowed_roots = [STORAGE_DIR.resolve(), AUTO_COMPARE_VIDEOS_DIR.resolve()]
    if not any(resolved_video.is_relative_to(root) for root in allowed_roots):
        conn.close()
        raise HTTPException(status_code=400, detail="Video nằm ngoài thư viện được phép")
    video_file = str(resolved_video)
    # Video Compare Studio còn ảnh chờ Antigravity (nền tạm) thì không được đăng.
    if resolved_video.is_relative_to(AUTO_COMPARE_VIDEOS_DIR.resolve()):
        video_slug = resolved_video.relative_to(AUTO_COMPARE_VIDEOS_DIR.resolve()).parts[0]
        waiting = compare_pending_images(video_slug)
        if waiting:
            conn.close()
            raise HTTPException(status_code=409, detail=f"Còn {len(waiting)} ảnh chờ Antigravity — chưa đăng được")
    else:
        video_slug = ""
    
    stagger = item.stagger_minutes or 0
    created_ids = []
    for i, ch_id in enumerate(ch_ids):
        sched_time = base_sched + (i * stagger * 60)
        created_ids.append(upload_tasks.insert(conn, ch_id, video_file, item.caption, item.hashtags, sched_time,
                                               ai_generated=item.ai_generated, video_slug=video_slug))
    
    conn.commit()
    conn.close()
    return {
        "message": f"Đã thêm {len(created_ids)} tác vụ đăng video vào hàng đợi",
        "task_ids": created_ids,
        "success": True
    }

def list_upload_tasks(slug: Optional[str] = None, limit: Optional[int] = None) -> Dict[str, Any]:
    params = []
    sql = """
        SELECT u.id, u.channel_id, u.video_path, u.caption, u.hashtags, u.schedule_time, u.status, u.result_url, u.error_message, u.created_at, u.uploaded_at,
               u.attempt_count, u.next_retry_at, u.started_at,
               c.username, c.note, c.country,
               COALESCE(u.ai_generated, 1), COALESCE(u.video_slug, ''), COALESCE(u.clicked_post_at, 0),
               COALESCE(u.verify_note, ''), COALESCE(u.published_video_id, ''), COALESCE(u.publish_mode, '')
        FROM upload_tasks u
        LEFT JOIN channels c ON u.channel_id = c.id
    """
    if slug is not None:
        try:
            slug = validate_slug(slug)
        except ValueError:
            raise HTTPException(status_code=400, detail="Slug không hợp lệ") from None
        sql += " WHERE (u.video_slug = ? OR instr(u.video_path, ?) > 0)"
        params.extend((slug, f"/videos/{slug}/"))
    sql += " ORDER BY u.created_at DESC, u.id DESC"
    if limit is not None:
        if type(limit) is not int or limit < 1:
            raise HTTPException(status_code=400, detail="limit phải là số nguyên dương")
        sql += " LIMIT ?"
        params.append(min(limit, 5000))
    conn = connect_db(DB_PATH)
    try:
        c = conn.cursor()
        c.execute(sql, params)
        rows = c.fetchall()
    finally:
        conn.close()
    if not rows:
        return {"tasks": []}
    try:  # chủ đề (niche) của từng acc theo mapping Autopilot; phụ, không làm hỏng danh sách
        from bkt_web.autopilot.channels import account_topics
        topics = account_topics()
    except Exception:
        topics = {}
    items = []
    for r in rows:
        topic = topics.get(r[1]) or {}
        items.append({
            "niche_id": topic.get("niche_id", ""),
            "niche_name": topic.get("niche_name", ""),
            "matrix_channel_id": topic.get("matrix_channel_id", ""),
            "matrix_channel_name": topic.get("matrix_channel_name", ""),
            "id": r[0],
            "channel_id": r[1],
            "video_path": r[2],
            "caption": r[3],
            "hashtags": r[4],
            "schedule_time": r[5],
            "status": r[6],
            "result_url": r[7],
            "error_message": r[8],
            "created_at": r[9],
            "uploaded_at": r[10],
            "attempt_count": r[11] or 0,
            "next_retry_at": r[12] or 0,
            "started_at": r[13] or 0,
            "username": r[14] or r[15] or f"ID {r[1]}",
            "country": r[16] or "KR",
            "ai_generated": bool(r[17]),
            "video_slug": r[18],
            "clicked_post_at": r[19] or 0,
            "verify_note": r[20],
            "published_video_id": r[21],
            "publish_mode": r[22],
        })
    return {"tasks": items}

@app.get("/api/upload/tasks")
def get_upload_tasks(slug: Optional[str] = None, limit: Optional[int] = None):
    data = list_upload_tasks(slug, limit)
    try:
        return JSONResponse(data)
    except TypeError:
        return JSONResponse(jsonable_encoder(data))


# Thư mục được phép phát video của tác vụ đăng (không cho đọc file tuỳ ý qua video_path).
UPLOAD_VIDEO_ROOTS = (PROJECT_ROOT / "compare_studio" / "videos", STORAGE_DIR)


def upload_task_video_file(video_path: str):
    """Đường dẫn MP4 của tác vụ nếu nằm trong UPLOAD_VIDEO_ROOTS và tồn tại, ngược lại None."""
    if not video_path or not str(video_path).lower().endswith(".mp4"):
        return None
    try:
        path = Path(video_path).resolve()
    except (OSError, RuntimeError):
        return None
    if not path.is_file():
        return None
    for root in UPLOAD_VIDEO_ROOTS:
        try:
            path.relative_to(root.resolve())
            return path
        except ValueError:
            continue
    return None


@app.get("/api/upload/tasks/{task_id}/video")
def upload_task_video(task_id: int):
    """Phát đúng file MP4 sẽ được đăng của tác vụ (hỗ trợ Range để tua)."""
    conn = connect_db(DB_PATH)
    try:
        row = conn.execute("SELECT video_path FROM upload_tasks WHERE id=?", (task_id,)).fetchone()
    finally:
        conn.close()
    path = upload_task_video_file(row[0] if row else "")
    if not path:
        raise HTTPException(status_code=404, detail="Không tìm thấy file video của tác vụ")
    return FileResponse(str(path), media_type="video/mp4", headers={"cache-control": "private, max-age=300"})


@app.delete("/api/upload/tasks/{task_id}")
def delete_upload_task(task_id: int):
    conn = connect_db(DB_PATH)
    c = conn.cursor()
    c.execute("DELETE FROM upload_tasks WHERE id=?", (task_id,))
    conn.commit()
    conn.close()
    return {"message": "Đã xóa tác vụ đăng bài"}


@app.post("/api/upload/tasks/{task_id}/retry")
def retry_upload_task(task_id: int):
    conn = connect_db(DB_PATH)
    row = conn.execute("SELECT channel_id FROM upload_tasks WHERE id=?", (task_id,)).fetchone()
    if row and _is_channel_trashed(row[0], conn):
        conn.close()
        raise HTTPException(409, _TRASH_SCHEDULE_DETAIL)
    cur = conn.execute(
        """
        UPDATE upload_tasks
        SET status='QUEUED', error_message='', next_retry_at=0, schedule_time=?,
            attempt_count=0, clicked_post_at=0,
            verify_attempts=0, next_verify_at=0, verify_note='', published_video_id=''
        WHERE id=? AND status IN ('ERROR', 'CANCELLED', 'NEEDS_CHECK')
        """,
        (int(time.time()), task_id),
    )
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise HTTPException(status_code=409, detail="Tác vụ không ở trạng thái có thể thử lại")
    return {"message": "Đã đưa tác vụ trở lại hàng đợi"}


@app.post("/api/upload/tasks/{task_id}/cancel")
def cancel_upload_task(task_id: int):
    conn = connect_db(DB_PATH)
    cur = conn.execute(
        "UPDATE upload_tasks SET status='CANCELLED' WHERE id=? AND status IN ('QUEUED','PENDING','WAITING_RENDER')",
        (task_id,),
    )
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise HTTPException(status_code=409, detail="Tác vụ đang chạy hoặc đã hoàn tất")
    return {"message": "Đã hủy tác vụ"}

@app.post("/api/upload/tasks/{task_id}/confirm")
def confirm_upload_task(task_id: int):
    """Người dùng đã kiểm tra kênh: video của task NEEDS_CHECK đã lên."""
    conn = connect_db(DB_PATH)
    cur = conn.execute(
        "UPDATE upload_tasks SET status='SUCCESS', uploaded_at=?, error_message='' WHERE id=? AND status='NEEDS_CHECK'",
        (int(time.time()), task_id),
    )
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise HTTPException(status_code=409, detail="Chỉ xác nhận được task đang 'Cần kiểm tra'")
    return {"message": "Đã đánh dấu video đã lên kênh"}


class PublishDryRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_id: int
    video_slug: str
    caption: str = Field(default="", max_length=2200)
    hashtags: str = Field(default="", max_length=500)
    ai_generated: bool = True


@app.post("/api/upload/dry-run")
async def api_publish_dry_run(req: PublishDryRunRequest, background_tasks: BackgroundTasks):
    """Chạy khô: mở TikTok Studio, tải video, điền caption, bật nhãn AI rồi DỪNG trước khi bấm Đăng."""
    video_path = resolve_publish_video(None, req.video_slug)
    conn = connect_db(DB_PATH)
    exists = conn.execute("SELECT 1 FROM channels WHERE id=?", (req.channel_id,)).fetchone()
    conn.close()
    if not exists:
        raise HTTPException(status_code=404, detail="Kênh không tồn tại")
    if not UPLOAD_LOCK.acquire(blocking=False):
        return JSONResponse(status_code=409, content={"message": "Đang có phiên đăng video khác đang chạy!", "success": False})
    shot_dir = STORAGE_DIR / "publish_dryrun"
    shot_dir.mkdir(parents=True, exist_ok=True)
    shot = shot_dir / f"dryrun_{req.channel_id}_{int(time.time())}.png"
    upload_live_status.update({"is_running": True, "channel_id": req.channel_id, "task_id": None, "dry_run": True,
                               "screenshot": f"/storage/publish_dryrun/{shot.name}",
                               "logs": [{"time": time.strftime("%H:%M:%S"), "msg": "🧪 Chạy khô — sẽ dừng trước khi bấm Đăng", "level": "info"}]})

    def log_callback(msg: str, level: str = "info"):
        upload_live_status["logs"].append({"time": time.strftime("%H:%M:%S"), "msg": msg, "level": level})

    async def worker():
        from bkt_web.tiktok_publisher import publish_tiktok_video
        try:
            await publish_tiktok_video(
                channel_id=req.channel_id, video_path=str(video_path), caption=req.caption, hashtags=req.hashtags,
                db_path=str(DB_PATH), log_cb=log_callback, ai_generated=req.ai_generated,
                dry_run=True, screenshot_path=str(shot),
            )
        except Exception as exc:
            log_callback(f"❌ Ngoại lệ: {exc}", "error")
        finally:
            upload_live_status["is_running"] = False
            UPLOAD_LOCK.release()

    background_tasks.add_task(worker)
    return {"success": True, "message": "Đã bắt đầu chạy khô", "screenshot": f"/storage/publish_dryrun/{shot.name}"}


PROFILE_SETTING_DEFAULTS = {
    "publish_profile_channels": "",
    "needs_check_auto_confirm": "false",
    "needs_check_verifier_enabled": "true",
    "needs_check_guest_fallback": "false",
    "profile_cache_clean_enabled": "false",
}

@app.get("/api/channels/profile-settings")
def get_profile_settings():
    from bkt_web.profile_session import get_setting
    return {k: get_setting(k, v, DB_PATH) for k, v in PROFILE_SETTING_DEFAULTS.items()}

@app.put("/api/channels/profile-settings")
def put_profile_settings(data: Dict[str, Any]):
    from bkt_web.profile_session import set_setting
    unknown = set(data) - set(PROFILE_SETTING_DEFAULTS)
    if unknown: raise HTTPException(400, detail=f"Setting không hợp lệ: {', '.join(sorted(unknown))}")
    if "publish_profile_channels" in data:
        raw = str(data["publish_profile_channels"]).strip()
        if raw != "all" and raw:
            vals = sorted(set(x.strip() for x in raw.split(",")))
            if any(not x.isdigit() or int(x) <= 0 for x in vals): raise HTTPException(400, detail="publish_profile_channels phải là danh sách id dương")
            conn = connect_db(DB_PATH); q = ",".join("?" * len(vals)); rows = conn.execute(f"SELECT id,profile_dir FROM channels WHERE id IN ({q})", [int(x) for x in vals]).fetchall(); conn.close()
            valid = {str(r[0]) for r in rows if r[1]}; invalid = [x for x in vals if x not in valid]
            if invalid: raise HTTPException(400, detail=f"Kênh không tồn tại hoặc chưa có profile: {', '.join(invalid)}")
            data["publish_profile_channels"] = ",".join(vals)
        elif raw == "": data["publish_profile_channels"] = ""
        elif raw != "all": raise HTTPException(400, detail="publish_profile_channels không hợp lệ")
    for key in ("needs_check_auto_confirm", "needs_check_verifier_enabled", "needs_check_guest_fallback", "profile_cache_clean_enabled"):
        if key in data and str(data[key]).lower() not in ("true", "false"): raise HTTPException(400, detail=f"{key} chỉ nhận true/false")
        if key in data: data[key] = str(data[key]).lower()
    for k, v in data.items(): set_setting(k, v, DB_PATH)
    return get_profile_settings()

@app.get("/api/channels/profile-metrics")
def profile_metrics(days: int = 7):
    days = max(1, min(60, int(days))); now = int(time.time()); since = now - days * 86400
    conn = connect_db(DB_PATH)
    modes = {}
    for mode in ("profile", "clean"):
        rows = conn.execute("SELECT status,error_message FROM upload_tasks WHERE publish_mode=? AND started_at>=?", (mode, since)).fetchall()
        total = len(rows); counts = {s: sum(1 for r in rows if r[0] == s) for s in ("SUCCESS","NEEDS_CHECK","ERROR")}
        modes[mode] = {"started": total, **{k.lower(): v for k,v in counts.items()}, "rate": (round(counts["SUCCESS"]*100/total,2) if total else None), "deferred": sum(DEFERRED_PROFILE_BUSY in (r[1] or "") for r in rows)}
    events = conn.execute("SELECT source,COUNT(*),COUNT(DISTINCT channel_id) FROM channel_session_events WHERE state='LOGGED_OUT' AND created_at>=? GROUP BY source", (since,)).fetchall()
    first = conn.execute("SELECT MIN(started_at) FROM upload_tasks WHERE publish_mode='profile' AND started_at>0").fetchone()[0]
    baseline = None
    if first:
        # Mốc so sánh = mọi task chạy trong `days` ngày trước lần đầu dùng profile. Task
        # cũ chưa có publish_mode (rỗng) nên không được lọc theo chế độ.
        rows = conn.execute(
            "SELECT status FROM upload_tasks WHERE started_at>=? AND started_at<?",
            (first - days * 86400, first),
        ).fetchall()
        total = len(rows)
        counts = {s: sum(1 for r in rows if r[0] == s) for s in ("SUCCESS", "NEEDS_CHECK", "ERROR")}
        baseline = {
            "since": first - days * 86400, "until": first, "started": total,
            **{k.lower(): v for k, v in counts.items()},
            "rate": round(counts["SUCCESS"] * 100 / total, 2) if total else None,
        }
    conn.close()
    return {"days":days,"generated_at":now,"by_mode":modes,"session_events":{"by_source":{r[0]:{"events":r[1],"channels":r[2]} for r in events}},"baseline":baseline}


# ---------------------------------------------------------------------------
# KHO KHOÁ API — một chỗ duy nhất cho mọi API key của ứng dụng
# ---------------------------------------------------------------------------


# ==============================================================================
# AUTO COMPARE VIDEO MOD INTEGRATION (SENIOR FULLSTACK HUB)
# ==============================================================================
AUTO_COMPARE_DIR = paths.AUTO_COMPARE_DIR
AUTO_COMPARE_VIDEOS_DIR = paths.AUTO_COMPARE_VIDEOS_DIR
AUTO_COMPARE_TOOLS_DIR = paths.AUTO_COMPARE_TOOLS_DIR

compare_gen_status = {
    "is_running": False,
    "progress": 0,
    "current_stage": "IDLE",
    "slug": "",
    "logs": []
}


def get_compare_video_dir(slug: str, *, must_exist: bool = True) -> Path:
    try:
        clean_slug = validate_slug(slug)
        return safe_child(AUTO_COMPARE_VIDEOS_DIR, clean_slug, must_exist=must_exist)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400 if isinstance(exc, ValueError) else 404, detail=str(exc))

def get_compare_publishing_kit(slug: str) -> Optional[Dict[str, Any]]:
    """Caption / tiêu đề / hashtag theo đúng thể loại và ngôn ngữ (bkt_web/publish_kit.py).

    Trước đây gọi `node tools/publishing-kit.mjs`, vốn chỉ biết mẫu "A vs B" nên mọi thể
    loại khác ra caption kiểu "… và Side B".
    """
    slug = validate_slug(slug)
    try:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(build_compare_publish_kit(slug))
        # Được gọi từ bên trong event loop: chạy ở luồng riêng.
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
            return ex.submit(asyncio.run, build_compare_publish_kit(slug)).result(timeout=60)
    except Exception as e:
        print(f"[PublishingKit] Error for {slug}: {e}")
    return None

@app.get("/api/compare-videos/library")
def api_get_compare_library():
    if not AUTO_COMPARE_VIDEOS_DIR.exists():
        return {"total": 0, "rendered_count": 0, "videos": []}
    
    library = []
    for p in sorted(AUTO_COMPARE_VIDEOS_DIR.iterdir()):
        if not p.is_dir() or p.name.startswith("."):
            continue
        try:
            slug = validate_slug(p.name)
        except ValueError:
            continue
        renders_dir = p / "renders"
        mp4s = sorted(list(renders_dir.glob("*.mp4")), key=lambda f: f.stat().st_mtime, reverse=True) if renders_dir.exists() else []
        
        brief_p = p / "BRIEF.md"
        title = slug
        tagline = ""
        lang = "en"
        if brief_p.exists():
            try:
                for line in brief_p.read_text(errors="ignore").splitlines():
                    if line.startswith("# "):
                        title = line[2:].strip()
                    elif "Góc so sánh" in line or "Khái niệm" in line or "Tagline" in line:
                        tagline = line.split(":")[-1].strip()
                    elif "Ngôn ngữ" in line:
                        lang = line.split(":")[-1].strip()
            except Exception:
                pass
                
        # Quốc gia theo ngôn ngữ thật của video. Trước đây dò chuỗi con của slug nên
        # "dev-vs-devops" chứa "-de" bị gắn DE.
        info = video_lang_title(slug)
        lang = info["lang"]
        title = info["title"] if title == slug else title
        country = {"vi": "VN", "en": "US", "de": "DE", "fr": "FR", "ja": "JP", "ko": "KR"}.get(lang, "US")
        
        # Cùng hàm nhận diện với Studio (meta/spec trước, tiền tố slug, rồi marker HTML).
        kind = detect_video_type_for_slug(slug)
        style = "Comparison" if kind == "compare" else kind.capitalize()
                
        latest_mp4 = mp4s[0] if mp4s else None
        library.append({
            "slug": slug,
            "title": title,
            "tagline": tagline,
            "country": country,
            "style": style,
            "has_render": latest_mp4 is not None,
            "mp4_name": latest_mp4.name if latest_mp4 else None,
            "mp4_size_mb": round(latest_mp4.stat().st_size / (1024*1024), 2) if latest_mp4 else 0,
            "rendered_at": datetime.datetime.fromtimestamp(latest_mp4.stat().st_mtime).strftime("%Y-%m-%d %H:%M") if latest_mp4 else None,
            "mtime": latest_mp4.stat().st_mtime if latest_mp4 else 0
        })
        
    library.sort(key=lambda x: (1 if x["has_render"] else 0, x["mtime"]), reverse=True)
    rendered_count = len([v for v in library if v["has_render"]])
    return {
        "total": len(library),
        "rendered_count": rendered_count,
        "videos": library
    }

@app.get("/api/compare-videos/topics")
def api_get_compare_topics():
    try:
        node_script = 'import("./tools/topics-data.mjs").then(m => console.log(JSON.stringify({ categories: m.CATEGORIES, topics: m.TOPICS })))'
        res = subprocess.run(
            ["node", "-e", node_script],
            cwd=str(AUTO_COMPARE_DIR),
            capture_output=True,
            text=True,
            timeout=10
        )
        if res.returncode == 0:
            return json.loads(res.stdout)
    except Exception as e:
        print(f"[Topics] Error fetching topics: {e}")
    return {"categories": [], "topics": []}

@app.get("/api/compare-videos/video/{slug}/details")
def api_get_compare_video_details(slug: str):
    vid_dir = get_compare_video_dir(slug)
    data = get_compare_publishing_kit(slug)
    if not data:
        brief_p = vid_dir / "BRIEF.md"
        brief_text = brief_p.read_text(errors="ignore") if brief_p.exists() else "Chưa có brief"
        return {
            "slug": slug,
            "titles": [{"type": "standard", "label": "Tiêu đề", "title": slug}],
            "description": brief_text[:300],
            "chapters": [],
            "hashtags": ["#fyp", "#viral", "#learnontiktok"],
            "hashtagString": "#fyp #viral #learnontiktok"
        }
    return data

@app.get("/api/compare-videos/video/{slug}/stream")
def api_stream_compare_video(slug: str):
    p = get_compare_video_dir(slug) / "renders"
    if not p.exists():
        raise HTTPException(status_code=404, detail="Thư mục video không tồn tại")
    mp4s = sorted(list(p.glob("*.mp4")), key=lambda f: f.stat().st_mtime, reverse=True)
    if not mp4s:
        raise HTTPException(status_code=404, detail="Chưa có bản render MP4 cho video này")
    return FileResponse(str(mp4s[0]), media_type="video/mp4")

@app.post("/api/compare-videos/generate")
def api_generate_compare_video(req: Dict[str, Any], background_tasks: BackgroundTasks):
    global compare_gen_status
    if compare_gen_status["is_running"]:
        return {"status": "busy", "message": "Đang có tiến trình sinh video AI chạy ngầm..."}
        
    category = req.get("category", "")
    style = req.get("style", "compare")
    slug = req.get("slug", "")
    if slug:
        try:
            slug = validate_slug(slug)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    allowed_styles = {"compare", "vox", "chalk", "kinetic", "tierlist", "mystery", "survival", "wildlife", "science", "folklore"}
    if style not in allowed_styles or (category and not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", category)):
        raise HTTPException(status_code=400, detail="Style hoặc category không hợp lệ")
    render = req.get("render", True)
    
    background_tasks.add_task(run_compare_generator_task, category, style, slug, render)
    return {"status": "started", "message": "Đã bắt đầu tiến trình sinh video tự động!"}

@app.get("/api/compare-videos/status")
def api_get_compare_status():
    global compare_gen_status
    return compare_gen_status

@app.post("/api/compare-videos/send-to-upload")
def api_send_compare_to_upload(req: Dict[str, Any]):
    """Đưa bản render mới nhất vào hàng đợi đăng của MỘT kênh do người dùng chọn.

    Body: slug, channel_id (bắt buộc — không bao giờ tự chọn kênh), caption?, hashtags?,
    schedule_time? (epoch) hoặc delay_minutes? (mặc định đăng ngay), ai_generated? (mặc định
    theo publish kit), confirm_nearby? (xác nhận khi kênh đã có bài trong ±2 giờ).
    """
    slug = str(req.get("slug", "")).strip()
    if not slug:
        raise HTTPException(status_code=400, detail="Thiếu tham số slug")
    get_compare_video_dir(slug)
    kit = get_compare_publishing_kit(slug) or {}
    caption = req.get("caption")
    if caption is None:
        caption = kit.get("caption") or (kit.get("titles") or [{}])[0].get("title") or slug
    hashtags = req.get("hashtags")
    if hashtags is None:
        hashtags = kit.get("hashtagString") or "#fyp"
    schedule_ts = req.get("schedule_time")
    if not schedule_ts and req.get("delay_minutes"):
        try:
            schedule_ts = int(time.time()) + int(req["delay_minutes"]) * 60
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="delay_minutes không hợp lệ")
    ai_generated = req.get("ai_generated")
    if ai_generated is None:
        ai_generated = kit.get("aiGenerated", True)
    try:
        task = publish_flow.enqueue_upload(
            slug, req.get("channel_id"), str(caption), str(hashtags),
            schedule_ts=int(schedule_ts) if schedule_ts else None, ai_generated=bool(ai_generated),
            confirm_nearby=bool(req.get("confirm_nearby")), db_path=DB_PATH,
        )
    except publish_flow.PublishError as exc:
        return JSONResponse(status_code=exc.status, content={"detail": exc.message, **exc.extra})
    when = datetime.datetime.fromtimestamp(task["schedule_time"]).strftime("%H:%M %d/%m")
    return {
        "success": True,
        "task_id": task["id"],
        "message": f"Đã xếp hàng đăng lên @{task['channel']['username']} lúc {when}",
        "video_path": task["video_path"],
        "caption": caption,
        "hashtags": hashtags,
        "schedule_time": task["schedule_time"],
        "ai_generated": bool(ai_generated),
    }

def run_compare_generator_task(category: str, style: str, slug: str, render: bool):
    global compare_gen_status
    compare_gen_status["is_running"] = True
    compare_gen_status["progress"] = 10
    compare_gen_status["current_stage"] = "Khởi tạo chủ đề kịch bản..."
    compare_gen_status["slug"] = slug or "auto"
    compare_gen_status["logs"] = [f"[{time.strftime('%H:%M:%S')}] Bắt đầu tiến trình sinh video AI (Style: {style}, Cat: {category or 'auto'})..."]
    
    try:
        cmd = ["node"]
        if style == "vox":
            cmd += ["tools/create-vox-video.mjs"]
        elif style == "chalk":
            cmd += ["tools/create-chalk-video.mjs"]
        elif style == "kinetic":
            cmd += ["tools/create-kinetic-video.mjs"]
        elif style == "tierlist":
            cmd += ["tools/create-tierlist-video.mjs"]
        elif style == "mystery":
            cmd += ["tools/create-mystery-video.mjs"]
        elif style == "survival":
            cmd += ["tools/create-survival-video.mjs"]
        elif style == "wildlife":
            cmd += ["tools/create-wildlife-video.mjs"]
        elif style == "science":
            cmd += ["tools/create-science-video.mjs"]
        elif style == "folklore":
            # Chủ đề ngẫu nhiên từ danh sách dân gian; ảnh qua hàng đợi Antigravity.
            cmd += ["tools/create-folklore-video.mjs"] + (["--render"] if render else [])
        else:
            if slug:
                cmd += ["tools/generate-topic.mjs", "--slug", slug, "--create"]
            else:
                cmd += ["tools/create-video.mjs", "--auto-topic"]
                if category:
                    cmd += ["--category", category]
            if render:
                cmd += ["--render"]
                
        compare_gen_status["logs"].append(f"[{time.strftime('%H:%M:%S')}] Lệnh thực thi: {' '.join(cmd)}")
        compare_gen_status["progress"] = 35
        compare_gen_status["current_stage"] = "Đang tổng hợp kịch bản, giọng đọc TTS và dựng hình..."
        
        proc = subprocess.Popen(
            cmd,
            cwd=str(AUTO_COMPARE_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )
        
        for line in proc.stdout:
            line_str = line.strip()
            if line_str:
                compare_gen_status["logs"].append(f"[{time.strftime('%H:%M:%S')}] {line_str}")
                if len(compare_gen_status["logs"]) > 200:
                    compare_gen_status["logs"] = compare_gen_status["logs"][-200:]
                if "render" in line_str.lower() or "mp4" in line_str.lower():
                    compare_gen_status["progress"] = 75
                    compare_gen_status["current_stage"] = "Đang render MP4 bằng HyperFrames..."
                elif "hoàn thành" in line_str.lower() or "done" in line_str.lower():
                    compare_gen_status["progress"] = 95
                    
        return_code = proc.wait()
        if return_code != 0:
            raise RuntimeError(f"Tiến trình tạo video kết thúc với mã lỗi {return_code}")
        compare_gen_status["progress"] = 100
        compare_gen_status["current_stage"] = "Hoàn thành tạo video thành công!"
        compare_gen_status["logs"].append(f"[{time.strftime('%H:%M:%S')}] ✅ Video đã sẵn sàng trong thư viện!")
    except Exception as e:
        compare_gen_status["logs"].append(f"[{time.strftime('%H:%M:%S')}] ❌ Lỗi: {str(e)}")
        compare_gen_status["current_stage"] = "Thất bại"
    finally:
        compare_gen_status["is_running"] = False

# --- Live TikTok Studio Publisher API ---
upload_live_status = {
    "is_running": False,
    "channel_id": None,
    "logs": []
}
UPLOAD_LOCK = threading.Lock()
SCHEDULER_STOP = threading.Event()
SCHEDULER_THREAD: Optional[threading.Thread] = None
VERIFIER_THREAD: Optional[threading.Thread] = None
PROFILE_MAINT_THREAD: Optional[threading.Thread] = None


class PublishNowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_id: int
    video_path: Optional[str] = None
    video_slug: Optional[str] = None
    task_id: Optional[int] = None
    caption: str = Field(default="", max_length=2200)
    hashtags: str = Field(default="#fyp #viral", max_length=500)
    ai_generated: bool = True
    mutate_hash: bool = True
    wait_verify_sec: int = 60
    native_schedule_ts: Optional[int] = None


def resolve_publish_video(video_path: Optional[str], video_slug: Optional[str]) -> Path:
    if video_slug:
        try:
            slug = validate_slug(video_slug)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        render_dir = safe_child(AUTO_COMPARE_VIDEOS_DIR, slug, must_exist=True) / "renders"
        mp4s = sorted(render_dir.glob("*.mp4"), key=lambda f: f.stat().st_mtime, reverse=True)
        if not mp4s:
            raise HTTPException(status_code=404, detail="Video chưa có bản render MP4")
        candidate = mp4s[0].resolve()
    elif video_path:
        candidate = Path(video_path).resolve()
    else:
        raise HTTPException(status_code=400, detail="Thiếu video_path hoặc video_slug")

    allowed_roots = [STORAGE_DIR.resolve(), AUTO_COMPARE_VIDEOS_DIR.resolve()]
    if not candidate.is_file() or not any(candidate.is_relative_to(root) for root in allowed_roots):
        raise HTTPException(status_code=400, detail="Video nằm ngoài thư viện được phép")
    return candidate

@app.post("/api/upload/publish-now")
async def api_publish_now(req: PublishNowRequest, background_tasks: BackgroundTasks):
    video_path = resolve_publish_video(req.video_path, req.video_slug)
    if req.video_slug:
        waiting = compare_pending_images(req.video_slug)
        if waiting:
            raise HTTPException(status_code=409, detail=f"Còn {len(waiting)} ảnh chờ Antigravity — chưa đăng được")
    conn = connect_db(DB_PATH)
    try:
        ch_row = conn.execute("SELECT country FROM channels WHERE id=?", (req.channel_id,)).fetchone()
    finally:
        conn.close()
    if not ch_row:
        raise HTTPException(status_code=404, detail="Kênh không tồn tại")
    ch_cc = str(ch_row[0] or "").strip().upper()
    if ch_cc == "KR" and ",KR," in _DRIVE_CC:
        raise HTTPException(status_code=403, detail="Kênh KR được cách ly khỏi VPS — chỉ đăng qua Redroid Xeon")

    if not UPLOAD_LOCK.acquire(blocking=False):
        if not req.task_id:
            # Task vừa tạo ở trên sẽ bị scheduler đăng lại → bấm lại sau 409 thành đăng 2 lần.
            c2 = connect_db(DB_PATH)
            try:
                c2.execute("UPDATE upload_tasks SET status='CANCELLED' WHERE id=? AND status IN ('QUEUED','PENDING')", (task_id,))
                c2.commit()
            finally:
                c2.close()
        return JSONResponse(status_code=409, content={"message": "Đang có phiên đăng video khác đang chạy!", "success": False})

    task_id = req.task_id
    conn = connect_db(DB_PATH)
    try:
        if task_id:
            task = conn.execute(
                "SELECT channel_id, video_path, status FROM upload_tasks WHERE id=?",
                (task_id,),
            ).fetchone()
            if not task or task[0] != req.channel_id or Path(task[1]).resolve() != video_path:
                UPLOAD_LOCK.release()
                raise HTTPException(status_code=400, detail="Tác vụ đăng không khớp kênh hoặc video")
            if str(task[2] or "").upper() in ("UPLOADING", "SUCCESS", "NEEDS_CHECK"):
                UPLOAD_LOCK.release()
                raise HTTPException(status_code=409, detail=f"Tác vụ #{task_id} đang ở trạng thái {task[2]}")
        else:
            task_id = upload_tasks.insert(conn, req.channel_id, str(video_path), req.caption, req.hashtags, int(time.time()),
                                          ai_generated=req.ai_generated, video_slug=req.video_slug or "")
        conn.execute(
            "UPDATE upload_tasks SET status='UPLOADING', started_at=?, attempt_count=attempt_count+1 WHERE id=?",
            (int(time.time()), task_id),
        )
        conn.commit()
    except Exception:
        if UPLOAD_LOCK.locked():
            try:
                UPLOAD_LOCK.release()
            except RuntimeError:
                pass
        raise
    finally:
        conn.close()

    upload_live_status["is_running"] = True
    upload_live_status["channel_id"] = req.channel_id
    upload_live_status["task_id"] = task_id
    upload_live_status["logs"] = [{
        "time": time.strftime("%H:%M:%S"),
        "msg": f"Khởi tạo phiên đăng video TikTok cho kênh ID #{req.channel_id}...",
        "level": "info"
    }]
    
    def log_callback(msg: str, level: str = "info"):
        upload_live_status["logs"].append({
            "time": time.strftime("%H:%M:%S"),
            "msg": msg,
            "level": level
        })
        if len(upload_live_status["logs"]) > 150:
            upload_live_status["logs"] = upload_live_status["logs"][-150:]
            
    from bkt_web.tiktok_publisher import publish_tiktok_video
    target_vid_path = str(video_path)
    
    async def worker():
        mutated_path = ""
        try:
            cur_vid = target_vid_path
            cur_cap = req.caption
            try:
                import ssmatool_win_features as _wf_v2
                dup_chk = await asyncio.to_thread(
                    _wf_v2.is_video_already_published_guard,
                    cur_vid, cur_cap, int(req.channel_id),
                )
                if dup_chk.get("is_duplicate"):
                    reason_dup = str(dup_chk.get("reason") or "Video trùng")
                    log_callback(f"🛑 [TRÙNG VIDEO -> XOÁ LUÔN] {reason_dup} -> Xoá file và huỷ task #{task_id}", "error")
                    _wf_v2.delete_uploaded_video_file(cur_vid)
                    c_dup = connect_db(DB_PATH)
                    c_dup.execute("UPDATE upload_tasks SET status='CANCELLED', error_message=? WHERE id=?", (f"TRÙNG VIDEO (ĐÃ XOÁ): {reason_dup}", task_id))
                    c_dup.commit(); c_dup.close()
                    return
                cur_vid = await asyncio.to_thread(
                    _wf_v2.ensure_video_antidup_v2, cur_vid, int(req.channel_id), lambda m: log_callback(m, "info"),
                )
                c_ctry = connect_db(DB_PATH)
                r_ctry = c_ctry.execute("SELECT country FROM channels WHERE id=?", (int(req.channel_id),)).fetchone()
                c_ctry.close()
                ctry = (r_ctry[0] if r_ctry and r_ctry[0] else "DE").strip().upper()
                cur_cap = _wf_v2.format_cliffhanger_follow_caption(cur_cap, ctry, part=1)
                if req.mutate_hash and os.path.exists(cur_vid):
                    from bkt_web import tiktok_creator_toolkit
                    fp = await asyncio.to_thread(
                        tiktok_creator_toolkit.mutate_video_fingerprint_for_channel,
                        cur_vid, int(req.channel_id), ctry,
                    )
                    if fp.get("ok") and fp.get("output_path") and os.path.exists(fp["output_path"]):
                        mutated_path = fp["output_path"]
            except Exception as _v2_err:
                log_callback(f"Cảnh báo tiền xử lý Anti-Dup v2: {_v2_err}", "warning")

            res = await publish_tiktok_video(
                channel_id=req.channel_id,
                video_path=mutated_path or cur_vid,
                caption=cur_cap,
                hashtags=req.hashtags,
                db_path=str(DB_PATH),
                log_cb=log_callback,
                headless=True,
                task_id=task_id,
                ai_generated=req.ai_generated,
                native_schedule_ts=req.native_schedule_ts,
            )
            if res.get("success") and not res.get("dedup_skipped") and not req.native_schedule_ts:
                log_callback("🎉 Hoàn tất phiên đăng video lên TikTok thành công! Bắt đầu hậu kiểm 60s...", "success")
                try:
                    import ssmatool_win_features as _wf_v2
                    pub_vid_id = str(res.get("video_id") or "").strip()
                    if not pub_vid_id:
                        r_url = str(res.get("result_url") or res.get("video_url") or "").rstrip("/")
                        if "/video/" in r_url:
                            pub_vid_id = r_url.split("/video/")[-1].split("?")[0].strip()
                    ver = await asyncio.to_thread(
                        _wf_v2.post_upload_wait_1min_verify_and_act,
                        int(req.channel_id),
                        cur_vid,
                        cur_cap,
                        req.hashtags,
                        pub_vid_id,
                        max(0, int(req.wait_verify_sec)),
                        bool(req.ai_generated),
                        True,
                        0,
                        lambda m: log_callback(m, "info"),
                    )
                    if isinstance(ver, dict) and ver.get("status") == "SHADOWBAN_REUPLOADED":
                        new_url = str(ver.get("result_url") or ver.get("video_url") or "").strip()
                        new_vid = str(ver.get("video_id") or "").strip()
                        if new_url or new_vid:
                            c_sb = connect_db(DB_PATH)
                            try:
                                c_sb.execute("UPDATE upload_tasks SET result_url=?, published_video_id=? WHERE id=?", (new_url, new_vid, task_id))
                                c_sb.commit()
                            finally:
                                c_sb.close()
                except Exception as _ver_err:
                    log_callback(f"Cảnh báo hậu kiểm 1 phút: {_ver_err}", "warning")
            elif res.get("success"):
                log_callback("🎉 Hoàn tất phiên đăng / hẹn giờ TikTok.", "success")
            else:
                err_txt = str(res.get("error") or "Lỗi đăng TikTok")[:1000]
                log_callback(f"❌ Kết thúc có lỗi: {err_txt}", "error")
                # Đảm bảo task không bị treo vĩnh viễn ở UPLOADING khi deferred / browser_closed / lỗi chưa cập nhật DB
                c_fix = connect_db(DB_PATH)
                try:
                    if res.get("deferred") or res.get("deferred_vpn") or res.get("deferred_until_schedule") or res.get("browser_closed"):
                        if res.get("deferred_vpn"):
                            retry_at, err_txt = _deferred_vpn_retry(req.channel_id, err_txt, conn=c_fix)
                        else:
                            retry_at = int(time.time()) + 300
                        c_fix.execute(
                            "UPDATE upload_tasks SET status='QUEUED', next_retry_at=?, error_message=?, "
                            "attempt_count=CASE WHEN COALESCE(attempt_count, 0) > 0 THEN attempt_count - 1 ELSE 0 END "
                            "WHERE id=? AND status='UPLOADING'",
                            (retry_at, err_txt, task_id),
                        )
                    else:
                        c_fix.execute(
                            "UPDATE upload_tasks SET status='ERROR', error_message=? WHERE id=? AND status='UPLOADING'",
                            (err_txt, task_id),
                        )
                    c_fix.commit()
                finally:
                    c_fix.close()
        except Exception as e:
            log_callback(f"❌ Ngoại lệ: {str(e)}", "error")
            conn = connect_db(DB_PATH)
            conn.execute(
                "UPDATE upload_tasks SET status='ERROR', error_message=? WHERE id=?",
                (str(e)[:1000], task_id),
            )
            conn.commit()
            conn.close()
        finally:
            if mutated_path and mutated_path != target_vid_path and os.path.exists(mutated_path):
                try:
                    os.remove(mutated_path)
                except Exception:
                    pass
            upload_live_status["is_running"] = False
            UPLOAD_LOCK.release()
            
    background_tasks.add_task(worker)
    return {"message": "Đã bắt đầu phiên đăng video lên TikTok Studio!", "success": True, "task_id": task_id}

@app.get("/api/upload/publish-logs")
def api_get_publish_logs():
    return upload_live_status

@app.get("/api/compare-videos/video/{slug}/full-detail")
async def api_get_compare_video_full_detail(slug: str):
    try:
        slug = validate_slug(slug)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    vid_dir = get_compare_video_dir(slug)
    try:
        data = await compare_video_detail(slug)
        data["publishing"] = await asyncio.to_thread(get_compare_publishing_kit, slug) or {}
        return data
    except Exception as exc:
        print(f"[Compare] Không đọc được chi tiết {slug}: {exc}")

    brief_text = ""
    if (vid_dir / "BRIEF.md").exists():
        brief_text = (vid_dir / "BRIEF.md").read_text(errors="ignore")
        
    pub = get_compare_publishing_kit(slug) or {}
    
    script_lines = []
    vo_path = vid_dir / "scripts" / "generate-vo.mjs"
    if vo_path.exists():
        vo_content = vo_path.read_text(errors="ignore")
        matches = re.findall(r'id:\s*["\']line-(\d+)["\'].*?text:\s*["\'](.*?)["\']', vo_content, re.DOTALL)
        for idx, (line_num, txt) in enumerate(matches):
            clean_txt = txt.replace('\\"', '"').replace('\n', ' ')
            script_lines.append({
                "n": int(line_num),
                "spoken": clean_txt,
                "caption": clean_txt,
                "start": round(idx * 3.6, 1),
                "dur": 3.6,
                "beat": f"Hồi {idx + 1}"
            })
            
    mp4s = sorted(list((vid_dir / "renders").glob("*.mp4")), key=lambda x: x.stat().st_mtime, reverse=True) if (vid_dir / "renders").exists() else []
    latest_mp4 = mp4s[0] if mp4s else None
    
    return {
        "slug": slug,
        "title": slug.replace("-", " ").title(),
        "lang": "vi" if slug.endswith("-vi") else "en",
        "duration": 44.0,
        "lines": len(script_lines) or 12,
        "message": brief_text,
        "hasRender": latest_mp4 is not None,
        "render": {
            "name": latest_mp4.name if latest_mp4 else None,
            "size": latest_mp4.stat().st_size if latest_mp4 else 0,
            "mtime": latest_mp4.stat().st_mtime if latest_mp4 else 0
        } if latest_mp4 else None,
        "script": script_lines,
        "brief": brief_text,
        "publishing": pub
    }

@app.post("/api/compare-videos/run-task")
def api_run_compare_task(req: Dict[str, Any]):
    """Chạy check / render / vo / fit cho một video qua bộ quản lý tác vụ native.

    Log theo dõi được ở /api/runs/{id}/stream như các tác vụ khác của Compare Studio.
    """
    slug = req.get("slug")
    task = req.get("task")
    target = req.get("target", 44)

    if not slug or not task:
        raise HTTPException(status_code=400, detail="Thiếu slug hoặc task")
    slug = get_compare_video_dir(slug).name
    if task not in {"check", "render", "vo", "fit"}:
        raise HTTPException(status_code=400, detail="Task không hợp lệ")
    try:
        target = int(target)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Thời lượng mục tiêu không hợp lệ")
    if target < 10 or target > 180:
        raise HTTPException(status_code=400, detail="Thời lượng mục tiêu phải từ 10 đến 180 giây")
    busy = next((r for r in list(COMPARE_RUNS.values()) if r["slug"] == slug and not r["done"]), None)
    if busy:
        raise HTTPException(status_code=409, detail=f"Đang chạy '{busy['task']}' cho video {slug}")

    run = start_compare_run(slug, task, {"target": target, "render": bool(req.get("render"))})
    return {
        "success": True,
        "id": run["id"],
        "stream_url": f"/api/runs/{run['id']}/stream",
        "message": f"Đang thực thi '{task}' cho video {slug}!",
    }


@app.get("/api/compare-videos/video/{slug}/poster")
def api_get_compare_video_poster(slug: str):
    vid_dir = get_compare_video_dir(slug)
    candidates = [
        vid_dir / "assets" / "images" / "scene-1.jpg",
        vid_dir / "assets" / "images" / "scene-1.png",
        vid_dir / "renders" / "poster.jpg",
        vid_dir / "renders" / "poster.png",
    ]
    for c in candidates:
        if c.exists():
            return FileResponse(str(c), headers={"cache-control": "public, max-age=3600"})
    img_dir = vid_dir / "assets" / "images"
    if img_dir.exists():
        for f in img_dir.glob("*.jpg"):
            return FileResponse(str(f), headers={"cache-control": "public, max-age=3600"})
    raise HTTPException(status_code=404, detail="Không tìm thấy poster")

@app.get("/api/compare-videos/video/{slug}/snapshot")
def api_get_compare_video_snapshot(slug: str):
    vid_dir = get_compare_video_dir(slug)
    candidates = [
        vid_dir / "renders" / "contact-sheet.png",
        vid_dir / "renders" / "contact-sheet.jpg",
        vid_dir / "assets" / "images" / "scene-1.jpg",
    ]
    for c in candidates:
        if c.exists():
            return FileResponse(str(c), headers={"cache-control": "public, max-age=3600"})
    img_dir = vid_dir / "assets" / "images"
    if img_dir.exists():
        for f in img_dir.glob("*.jpg"):
            return FileResponse(str(f), headers={"cache-control": "public, max-age=3600"})
    raise HTTPException(status_code=404, detail="Không tìm thấy snapshot")

# Serve Static & Storage Files

# =============================================================================
# LỊCH SỬ CHỈ SỐ KÊNH & BẢNG ĐIỀU KHIỂN TỔNG
# =============================================================================


# =============================================================================
# THỐNG KÊ TÀI KHOẢN TIKTOK
# =============================================================================


# Tư liệu vatlieuhoathinh (trang static/vatlieuhoathinh_studio.html) nằm ở PROJECT_ROOT/crawled_vatlieuhoathinh.
# StaticFiles không đi theo symlink ra ngoài thư mục static nên mount riêng, và phải đứng trước "/static".
VATLIEU_DIR = PROJECT_ROOT / "crawled_vatlieuhoathinh"
if VATLIEU_DIR.is_dir():
    app.mount("/static/vatlieuhoathinh", StaticFiles(directory=str(VATLIEU_DIR)), name="vatlieuhoathinh")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/storage", StaticFiles(directory=str(STORAGE_DIR)), name="storage")


DEFERRED_PROFILE_BUSY = "Profile đang mở — hoãn 5 phút"


def upload_hold_active(now: Optional[float] = None) -> bool:
    """Lệnh giữ đăng của Autopilot (publish_hold_until) cũng dừng các task đã QUEUED.

    Trước 26/09 lệnh hold chỉ chặn xếp lịch mới, còn task đã trong hàng đợi vẫn đăng.
    Nút "Đăng Ngay" (đăng tay) không đi qua đây nên vẫn dùng được khi đang giữ.
    """
    try:
        from bkt_web.autopilot import store as autopilot_store
        return autopilot_store.get_int("publish_hold_until") > (time.time() if now is None else now)
    except Exception:
        return False


_WARMED_UP_TODAY_BY_CHANNEL: Dict[int, str] = {}
_POST_SOAK_FEED_INFLIGHT: set = set()
# Kênh vừa chạy reup mà không tạo được bài nào (đăng nhập lỗi, bị khoá, thiếu mật khẩu…) nghỉ 6h: trước đây nó không có task
# nên được chọn lại mỗi 2 phút và chặn cả hàng (06/11: #279 thử 41 lần trong ~2h, không kênh nào khác được reup).
_POST_SOAK_FEED_COOLDOWN: Dict[int, float] = {}
POST_SOAK_FEED_COOLDOWN_SECONDS = 6 * 3600
# Khoảng cách tối thiểu giữa 2 bài reup của một acc (mặc định 18h ≈ 1,3 bài/ngày; 6h = 4 bài/ngày)
POST_SOAK_FEED_GAP_S = int(float(os.environ.get("TOKMATRIX_REUP_FEED_GAP_HOURS", "18") or 18) * 3600)


def _deferred_vpn_retry(
    channel_id: int,
    error_msg: str,
    conn=None,
    now: Optional[int] = None,
) -> tuple[int, str]:
    """Fixed-slot channels retry shortly inside their 15m grace window; legacy channels defer 25m."""
    now_ts = int(time.time() if now is None else now)
    own_conn = conn is None
    c = connect_db(DB_PATH) if own_conn else conn
    try:
        fixed = daily_schedule.read(int(channel_id), c)
    except ValueError:
        fixed = None
    finally:
        if own_conn:
            c.close()
    err = str(error_msg or "VPN của acc chưa thông")
    if fixed:
        return now_ts + 30, f"Hoãn 30 giây (slot cố định): {err}"[:500]
    return now_ts + 1500, f"Hoãn 25 phút: {err}"[:500]


def _execute_single_upload_task(task, active_channels: set, active_lock: threading.Lock):
    from bkt_web.tiktok_publisher import publish_tiktok_video
    task_id, channel_id, video_path, caption, hashtags, previous_attempts, ai_generated = task[:7]
    schedule_time = int(task[7] or 0) if len(task) > 7 else 0
    native_sched_ts = schedule_time if schedule_time > int(time.time()) + 1200 else None
    run_id = str(task[8] or "") if len(task) > 8 else ""
    is_xeon_fallback = run_id.startswith("xeon_fallback:")
    try:
        upload_live_status.update({
            "is_running": True,
            "channel_id": channel_id,
            "task_id": task_id,
            "logs": [{
                "time": time.strftime("%H:%M:%S"),
                "msg": f"Scheduler bắt đầu tác vụ #{task_id} (Kênh #{channel_id})",
                "level": "info",
            }],
        })

        def scheduler_log(message: str, level: str = "info"):
            ts_now = time.strftime("%H:%M:%S")
            upload_live_status["logs"].append({
                "time": ts_now,
                "msg": f"[#{channel_id}] {message}",
                "level": level,
            })
            try:
                t_idx = (int(channel_id) % 6) + 1
                lvl_tag = f"[{level.upper()}] " if level in ("success", "error", "warning") else ""
                body_str = f"[Upload #{channel_id}] {lvl_tag}{message}"
                with open(BASE_DIR / "storage" / "reup_live.log", "a", encoding="utf-8") as _rf:
                    _rf.write(f"[{ts_now}] {body_str}\n[Tab {t_idx}] {body_str}\n")
            except Exception:
                pass

        def _revert_if_upload_blocked():
            inactive = account_pacing.is_channel_inactive(channel_id)
            if not inactive and not account_pacing.is_channel_auto_upload_paused(channel_id):
                return False
            conn = connect_db(DB_PATH)
            try:
                with conn:
                    conn.execute(
                        "UPDATE upload_tasks SET status='QUEUED', attempt_count=? "
                        "WHERE id=? AND status='UPLOADING' AND COALESCE(clicked_post_at,0)=0",
                        (previous_attempts, task_id),
                    )
            finally:
                conn.close()
            scheduler_log("Kênh không hoạt động" if inactive else "Tự upload đang tắt — giữ tác vụ trong hàng đợi", "info")
            return True

        if _revert_if_upload_blocked():
            return
        if is_xeon_fallback:
            from bkt_web import vpn_manager
            conn = connect_db(DB_PATH)
            try:
                row = conn.execute("SELECT cookie, country, vpn_config, profile_dir FROM channels WHERE id=?", (channel_id,)).fetchone()
                ready = bool(row and row[0] and row[2] and row[3] and Path(row[3]).is_dir())
                if ready:
                    wanted_region = vpn_manager.vpn_region_for(row[1], "")
                    ready = bool(wanted_region and not str(row[2]).upper().startswith("DIRECT")
                                 and vpn_manager.vpn_region_for("", row[2]) == wanted_region)
                    if ready and str(row[2]).replace("\\", "/").startswith("PIALive/"):
                        ready = not vpn_manager._pia_blocked_for(wanted_region)
                if not ready:
                    conn.execute("UPDATE upload_tasks SET status='NEEDS_CHECK', error_message=? WHERE id=?",
                                 ("VPS fallback thiếu cookie/profile/VPN cố định cùng nước — cần kiểm tra, không login/gán VPN mới", task_id))
                    conn.commit()
                    scheduler_log("Thiếu phiên/VPN đã được cấp quyền — dừng fallback, giữ file.", "warning")
                    return
            finally:
                conn.close()
        today_str = time.strftime("%Y-%m-%d")
        if os.environ.get("TOKMATRIX_SCHEDULER_PRE_WARMUP", "0") == "1" and _WARMED_UP_TODAY_BY_CHANNEL.get(int(channel_id)) != today_str:
            _WARMED_UP_TODAY_BY_CHANNEL[int(channel_id)] = today_str
            try:
                import ssmatool_win_features as _wf
                scheduler_log("Đang chạy Nuôi Kênh FYP (3 video) trên phiên Chrome + VPN thường trú sau 24h ngâm...")
                w_res = _wf.warmup_tiktok_channel_sync(
                    channel_id=int(channel_id),
                    config={
                        "num_videos": 3,
                        "watch_min_sec": 5,
                        "watch_max_sec": 9,
                        "like_prob": 50,
                        "save_prob": 25,
                        "follow_prob": 0,
                        "comment_prob": 0,
                        "headless": True,
                        # Không chạy Auto Login + OTP headless ngay trong luồng đăng video
                        "auto_relogin": False,
                    },
                    log_cb=lambda m: scheduler_log(f"[Warmup] {m}"),
                )
                if not (w_res or {}).get("ok"):
                    scheduler_log(f"Warmup phụ không thành công: {(w_res or {}).get('error') or ''}", "warning")
            except Exception as _w_err:
                scheduler_log(f"Bỏ qua bước Warmup phụ: {_w_err}", "warning")

        is_tg_raw = run_id.startswith(("tg:", "xeon_fallback:tg:"))
        mutated_sched_path = ""
        if is_tg_raw:
            scheduler_log("📩 [Telegram Raw] Giữ nguyên video, caption và hashtag gốc", "info")
        else:
            try:
                import ssmatool_win_features as _wf_v2
                dup_chk = _wf_v2.is_video_already_published_guard(video_path=video_path, caption=caption, channel_id=int(channel_id))
                if dup_chk.get("is_duplicate"):
                    reason_dup = str(dup_chk.get("reason") or "Video trùng")
                    scheduler_log(f"🛑 [TRÙNG VIDEO -> XOÁ LUÔN] {reason_dup} -> Xoá file và huỷ task #{task_id}", "error")
                    _wf_v2.delete_uploaded_video_file(video_path)
                    conn = connect_db(DB_PATH)
                    conn.execute("UPDATE upload_tasks SET status='CANCELLED', error_message=? WHERE id=?", (f"TRÙNG VIDEO (ĐÃ XOÁ): {reason_dup}", task_id))
                    conn.commit(); conn.close()
                    return
                video_path = _wf_v2.ensure_video_antidup_v2(video_path, channel_id=int(channel_id), log_cb=scheduler_log)
                c_ctry = connect_db(DB_PATH)
                r_ctry = c_ctry.execute("SELECT country FROM channels WHERE id=?", (int(channel_id),)).fetchone()
                c_ctry.close()
                ctry = (r_ctry[0] if r_ctry and r_ctry[0] else "DE").strip().upper()
                caption = _wf_v2.format_cliffhanger_follow_caption(caption, ctry, part=1)
                if os.path.exists(video_path):
                    from bkt_web import tiktok_creator_toolkit
                    fp = tiktok_creator_toolkit.mutate_video_fingerprint_for_channel(
                        video_path=video_path, channel_id=int(channel_id), country=ctry,
                    )
                    if fp.get("ok") and fp.get("output_path") and os.path.exists(fp["output_path"]):
                        mutated_sched_path = fp["output_path"]
            except Exception as _v2_err:
                scheduler_log(f"Cảnh báo kiểm tra Anti-Dup v2: {_v2_err}", "warning")

        try:
            if native_sched_ts:
                hrs_ahead = round((native_sched_ts - time.time()) / 3600.0, 1)
                sched_str = datetime.datetime.fromtimestamp(native_sched_ts).strftime("%Y-%m-%d %H:%M")
                scheduler_log(f"📅 Đang LÊN LỊCH TRÊN TIKTOK STUDIO (+{hrs_ahead}h -> {sched_str}) cho bài #{task_id}...", "info")
            if _revert_if_upload_blocked():
                return
            result = asyncio.run(publish_tiktok_video(
                channel_id=channel_id,
                video_path=mutated_sched_path or video_path,
                caption=caption,
                hashtags=hashtags,
                db_path=str(DB_PATH),
                log_cb=scheduler_log,
                headless=True,
                task_id=task_id,
                ai_generated=bool(ai_generated),
                native_schedule_ts=native_sched_ts,
                use_profile=True if is_xeon_fallback else None,
            ))
        finally:
            if mutated_sched_path and mutated_sched_path != video_path and os.path.exists(mutated_sched_path):
                try:
                    os.remove(mutated_sched_path)
                except Exception:
                    pass
        if result.get("success") and not result.get("dedup_skipped"):
            try:
                import ssmatool_win_features as _wf_v2
                if is_tg_raw:
                    _wf_v2.delete_uploaded_video_file(video_path)
                    scheduler_log("✅ [Telegram Raw] Đăng thành công — đã xoá file tạm .mp4", "success")
                else:
                    r_url = str(result.get("result_url") or result.get("video_url") or "").rstrip("/")
                    pub_vid_id = r_url.split("/video/")[-1].split("?")[0].strip() if "/video/" in r_url else ""
                    if native_sched_ts:
                        try:
                            _wf_v2.record_published_video_in_ledger(
                                video_path=video_path,
                                caption=caption,
                                channel_id=int(channel_id),
                                published_video_id=pub_vid_id,
                                status="SCHEDULED_TIKTOK",
                            )
                        except Exception:
                            pass
                        _wf_v2.delete_uploaded_video_file(video_path)
                        scheduler_log("✅ [Lên Lịch TikTok Studio] Đã hẹn giờ gốc trên TikTok Studio thành công -> Ghi sổ cái & Xoá luôn file .mp4!", "success")
                    else:
                        ver = _wf_v2.post_upload_wait_1min_verify_and_act(
                            channel_id=int(channel_id),
                            video_path=video_path,
                            caption=caption,
                            hashtags=hashtags,
                            published_video_id=pub_vid_id,
                            wait_seconds=60,
                            ai_generated=bool(ai_generated),
                            headless=True,
                            reupload_attempt=0,
                            respect_auto_pause=True,
                            log_cb=lambda m: scheduler_log(m, "info"),
                        )
                        if (ver or {}).get("verdict") == "SHADOWBAN_REUPLOADED":
                            # bài cũ đã bị xoá trên TikTok: link của task phải trỏ sang bài đăng lại (17-18/11 link chết vì giữ link cũ)
                            rr = ver.get("reupload_result") or {}
                            new_url = str(rr.get("result_url") or rr.get("video_url") or "").split("?")[0].rstrip("/")
                            new_url = new_url if "/video/" in new_url else ""
                            conn = connect_db(DB_PATH)
                            conn.execute("UPDATE upload_tasks SET result_url=?, published_video_id=?, verify_note=? WHERE id=?",
                                         (new_url, new_url.split("/video/")[-1] if new_url else "",
                                          f"Đăng lại sau SHADOWBAN ({ver.get('reason', '')}); bài cũ {ver.get('video_id', '')} đã xoá"
                                          + ("" if new_url else "; chưa đọc được link bài mới"), task_id))
                            conn.commit(); conn.close()
            except Exception as _ver_err:
                scheduler_log(f"Cảnh báo hậu kiểm 1 phút: {_ver_err}", "warning")
        elif result.get("clicked"):
            scheduler_log("Đã bấm Đăng nhưng chưa xác nhận — chờ người kiểm tra kênh (không tự thử lại)", "warning")
        elif result.get("deferred_until_schedule"):
            due_ts = max(int(time.time()) + 120, int(result["deferred_until_schedule"]) - 600)
            conn = connect_db(DB_PATH)
            conn.execute(
                "UPDATE upload_tasks SET status='QUEUED', attempt_count=?, next_retry_at=?, error_message='' WHERE id=?",
                (previous_attempts, due_ts, task_id),
            )
            conn.execute(
                "UPDATE upload_tasks SET next_retry_at=MAX(COALESCE(next_retry_at, 0), schedule_time - 600) "
                "WHERE channel_id=? AND status IN ('QUEUED', 'PENDING') AND COALESCE(schedule_time, 0) > ?",
                (channel_id, int(time.time()) + 1800),
            )
            conn.commit(); conn.close()
            scheduler_log(f"📅 Đã hẹn tự động đăng lúc {datetime.datetime.fromtimestamp(due_ts):%Y-%m-%d %H:%M} (hoàn lượt)", "info")
        elif result.get("browser_closed"):
            retry_at = int(time.time()) + 20
            conn = connect_db(DB_PATH)
            conn.execute(
                "UPDATE upload_tasks SET status='QUEUED', attempt_count=?, next_retry_at=?, error_message=? WHERE id=?",
                (previous_attempts, retry_at, "Phiên trình duyệt đóng đột ngột — tự khởi chạy lại", task_id),
            )
            conn.commit(); conn.close()
            scheduler_log(f"Phiên trình duyệt đóng đột ngột — hoàn lượt & thử lại lúc {datetime.datetime.fromtimestamp(retry_at):%H:%M:%S}", "warning")
        elif result.get("deferred"):
            conn = connect_db(DB_PATH)
            conn.execute(
                "UPDATE upload_tasks SET status='QUEUED', attempt_count=?, next_retry_at=?, error_message=? WHERE id=?",
                (previous_attempts, int(time.time()) + 120, DEFERRED_PROFILE_BUSY, task_id),
            )
            conn.commit(); conn.close()
            scheduler_log("Profile đang bận — hoàn lượt và hoãn 2 phút", "warning")
        elif result.get("deferred_vpn"):
            # 1 acc = 1 server Nord: tunnel chưa thông -> giữ đúng server; slot cố định hoãn ngắn để kịp khung giờ
            conn = connect_db(DB_PATH)
            try:
                retry_at, err_msg = _deferred_vpn_retry(channel_id, result.get("error") or "", conn=conn)
                conn.execute(
                    "UPDATE upload_tasks SET status='QUEUED', attempt_count=?, next_retry_at=?, error_message=? WHERE id=?",
                    (previous_attempts, retry_at, err_msg, task_id),
                )
                conn.commit()
            finally:
                conn.close()
            scheduler_log(f"VPN của acc chưa thông — hoãn tới {datetime.datetime.fromtimestamp(retry_at):%H:%M:%S}, giữ đúng server", "warning")
        elif result.get("deferred_soak"):
            # VPN vừa đổi, đang ngâm -> hoàn lượt, không tính là 1 lần thất bại
            conn = connect_db(DB_PATH)
            conn.execute("UPDATE upload_tasks SET status='QUEUED', attempt_count=? WHERE id=?", (previous_attempts, task_id))
            conn.commit(); conn.close()
            scheduler_log("VPN đang ngâm — hoàn lượt", "warning")
        elif result.get("no_retry"):
            scheduler_log("Tác vụ không được tự thử lại", "warning")
        elif not result.get("success") and previous_attempts + 1 < 3:
            retry_at = int(time.time()) + 45 * (2 ** previous_attempts)
            conn = connect_db(DB_PATH)
            conn.execute(
                "UPDATE upload_tasks SET status='QUEUED', next_retry_at=? WHERE id=?",
                (retry_at, task_id),
            )
            conn.commit()
            conn.close()
            scheduler_log(f"Sẽ thử lại lúc {datetime.datetime.fromtimestamp(retry_at):%H:%M:%S}", "warning")
        elif not result.get("success"):
            conn = connect_db(DB_PATH)
            conn.execute(
                "UPDATE upload_tasks SET status='ERROR', error_message=CASE WHEN COALESCE(error_message,'')='' THEN ? ELSE error_message END "
                "WHERE id=? AND status='UPLOADING'",
                (str(result.get("error") or "Vượt quá số lần thử lại")[:1000], task_id),
            )
            conn.commit()
            conn.close()
    except Exception as exc:
        previous_attempts = task[5] or 0
        conn = connect_db(DB_PATH)
        clicked = conn.execute("SELECT COALESCE(clicked_post_at,0) FROM upload_tasks WHERE id=?", (task_id,)).fetchone()
        conn.close()
        if clicked and clicked[0]:
            conn = connect_db(DB_PATH)
            conn.execute(
                "UPDATE upload_tasks SET status='NEEDS_CHECK', error_message=? WHERE id=?",
                (f"Lỗi sau khi đã bấm Đăng: {exc}"[:1000], task_id),
            )
            conn.commit()
            conn.close()
        else:
            can_retry = previous_attempts + 1 < 3
            retry_at = int(time.time()) + 45 * (2 ** previous_attempts) if can_retry else 0
            conn = connect_db(DB_PATH)
            conn.execute(
                "UPDATE upload_tasks SET status=?, error_message=?, next_retry_at=? WHERE id=?",
                ("QUEUED" if can_retry else "ERROR", str(exc)[:1000], retry_at, task_id),
            )
            conn.commit()
            conn.close()
    finally:
        with active_lock:
            active_channels.discard(channel_id)
            if not active_channels:
                upload_live_status["is_running"] = False


def _execute_post_soak_antidup_feed(channel_id: int, active_channels: set, active_lock: threading.Lock):
    started = int(time.time())
    tab = (int(channel_id) % 6) + 1  # cùng công thức với scheduler_log

    def _tab_log(msg: str) -> None:
        # reup tự ghi "[giờ] msg"; thêm "[Tab N] msg" để trang reup-log xếp dòng quét/tải/dựng vào tab của kênh
        try:
            with open(BASE_DIR / "storage" / "reup_live.log", "a", encoding="utf-8") as _rf:
                _rf.write(f"[Tab {tab}] {msg}\n")
        except OSError:
            pass

    feed_res: Dict[str, Any] = {}
    try:
        if account_pacing.is_channel_inactive(channel_id):
            return
        with closing(connect_db(DB_PATH)) as conn:
            fixed = daily_schedule.read(int(channel_id), conn)
        import ssmatool_win_features as _wf
        feed_res = _wf.auto_reup_channel_to_accounts_sync(
            source_channel_url="[AUTO_BY_ASSIGNED]",
            target_channel_ids=[int(channel_id)],
            # 1 bài mỗi lượt để chia đều cho mọi acc (4 bài/lượt dồn 3–5 bài vào ~30 acc/ngày, 96 acc chưa từng có bài).
            videos_per_channel=max(1, int(os.environ.get("TOKMATRIX_REUP_FEED_VIDEOS", "1") or 1)),
            edit_preset="keep_content_antidup",
            run_warmup=True,
            warmup_videos=3,
            publish_first_immediately=not bool(fixed),
            keep_existing_queued=bool(fixed),
            respect_auto_pause=True,
            headless=True,
            log_cb=_tab_log,
        ) or {}
    except Exception as exc:
        print(f"[PostSoakFeed #{channel_id}] error: {exc}")
    finally:
        try:
            conn = connect_db(DB_PATH)
            made = conn.execute("SELECT COUNT(*) FROM upload_tasks WHERE channel_id=? AND COALESCE(created_at, 0) >= ?",
                                (int(channel_id), started)).fetchone()[0]
            paused = not made and account_pacing.is_channel_auto_upload_paused(channel_id, conn)
            conn.close()
            if not made and not paused and not account_pacing.is_channel_inactive(channel_id):
                cd_sec = 900 if feed_res.get("deferred_redroid") else POST_SOAK_FEED_COOLDOWN_SECONDS
                _POST_SOAK_FEED_COOLDOWN[int(channel_id)] = time.time() + cd_sec
                print(f"[PostSoakFeed #{channel_id}] không tạo được bài nào — nghỉ {cd_sec // 60}m")
        except Exception as exc:
            print(f"[PostSoakFeed #{channel_id}] không kiểm tra được kết quả: {exc}")
        with active_lock:
            active_channels.discard(int(channel_id))
            _POST_SOAK_FEED_INFLIGHT.discard(int(channel_id))


# ",KR," — acc các nước TOKMATRIX_DRIVE_ONLY_COUNTRIES: video đẩy lên Drive, người đăng tay (xem push_video_to_drive)
_DRIVE_CC = "".join(f",{c.strip().upper()}," for c in os.environ.get("TOKMATRIX_DRIVE_ONLY_COUNTRIES", "").split(",") if c.strip())


def _pick_post_soak_feed_channel(conn, now: int, active_channels: set, active_lock: threading.Lock, ahead: bool = False) -> int:
    """Kênh reup kế tiếp: mặc định kênh lâu nhất chưa có bài; khi TOKMATRIX_PRIORITIZE_FOLLOWERS=1 ưu tiên kênh <10K đang kéo fl."""
    if account_pacing.is_global_auto_upload_paused(conn):
        return 0
    paused_auto_cids = account_pacing.paused_auto_upload_channels(conn)
    inc_sb = os.environ.get("TOKMATRIX_INCLUDE_SHADOWBAN", "").strip().lower() in ("1", "true", "yes")
    prio_fl = os.environ.get("TOKMATRIX_PRIORITIZE_FOLLOWERS", "").strip().lower() in ("1", "true", "yes")
    ch_cols = {r[1] for r in conn.execute("PRAGMA table_info(channels)").fetchall()}
    fl_expr = "COALESCE(c.follower_count, 0)" if "follower_count" in ch_cols else "0"
    sess_filter = (
        "AND LOWER(COALESCE(c.session_state, '')) NOT IN ('expired','logged_out','dead','suspended','not_exist','need_otp_mail')"
        if "session_state" in ch_cols else ""
    )
    last_ut_sql = (
        "COALESCE((SELECT MAX(CASE WHEN u2.status IN ('QUEUED', 'PENDING', 'UPLOADING') THEN COALESCE(u2.created_at, 0) "
        "WHEN COALESCE(u2.created_at, 0) > ? THEN 0 ELSE COALESCE(u2.created_at, 0) END) FROM upload_tasks u2 WHERE u2.channel_id = c.id), 0)"
    )
    fl_order = (
        f"CASE WHEN {fl_expr} < 10000 AND {fl_expr} >= 10 THEN 0 "
        f"WHEN {fl_expr} < 10 AND (UPPER(COALESCE(c.status, '')) NOT LIKE '%HẠN CHẾ%' OR (? = 1 AND {last_ut_sql} <= ?)) THEN 1 "
        f"WHEN {fl_expr} < 10 THEN 2 ELSE 3 END ASC, "
        f"CASE WHEN {fl_expr} < 10000 AND {fl_expr} >= 10 THEN -{fl_expr} ELSE 0 END ASC, "
        if prio_fl else ""
    )
    prio_sql_args = (1 if inc_sb else 0, now + 300, now - 86400) if prio_fl else ()
    ch_rows = conn.execute(
        f"""
        SELECT c.id, COALESCE(c.raise_config, ''), INSTR(?, ',' || UPPER(COALESCE(c.country, '')) || ',') > 0
        FROM channels c
        WHERE UPPER(COALESCE(c.status, '')) NOT LIKE '%DIE%'
          AND UPPER(COALESCE(c.status, '')) NOT LIKE '%SUSPEND%'
          AND UPPER(COALESCE(c.status, '')) NOT LIKE '%LOCK%'
          AND NOT (UPPER(COALESCE(c.status, '')) LIKE '%THÙNG RÁC%' OR LOWER(COALESCE(c.status, '')) LIKE '%thùng rác%')
          {sess_filter}
          AND (? = 1 OR COALESCE(c.status, '') != 'HẠN CHẾ ALL 0VIEW'  -- acc chưa từng có view: ẩn, trừ khi bật INCLUDE_SHADOWBAN hoặc đăng Drive
               OR INSTR(?, ',' || UPPER(COALESCE(c.country, '')) || ',') > 0)
          AND COALESCE(c.raise_config, '') LIKE '%keep_content_antidup%'
          AND (
              SELECT COUNT(*) FROM upload_tasks u
              WHERE u.channel_id = c.id
                AND (u.status IN ('QUEUED', 'PENDING', 'UPLOADING') OR (? = 1 AND COALESCE(u.created_at, 0) > ?))
          ) < ?  -- ahead: Xeon dựng sẵn tới TOKMATRIX_XEON_PRERENDER_DEPTH bài/acc, mỗi bài cách bài trước FEED_GAP
        ORDER BY INSTR(?, ',' || c.id || ',') > 0 DESC,  -- TOKMATRIX_PRIORITY_CHANNELS: acc ưu tiên lên đầu (không tăng số bài)
                 {fl_order}
                 {last_ut_sql}, c.id
        """,
        (_DRIVE_CC, 1 if inc_sb else 0, _DRIVE_CC, 1 if ahead else 0, now,
         int(os.environ.get("TOKMATRIX_XEON_PRERENDER_DEPTH", "1") or 1) if ahead else 1,
         ',' + os.environ.get('TOKMATRIX_PRIORITY_CHANNELS', '').replace(' ', '') + ',', *prio_sql_args, now + 300),  # ahead: bài dựng trước có created_at = giờ đăng (tương lai)
    ).fetchall()
    # không LIMIT: acc đang nghỉ luôn xếp đầu (lâu chưa đăng nhất); LIMIT 25 làm cả 25 bị loại -> feed đứng 14-17/11
    for cid_cand, rcfg_str, drive_only in ch_rows:
        cid_i = int(cid_cand)
        if cid_i in paused_auto_cids:
            continue
        if ahead and (drive_only or f",{cid_i}," in "," + os.environ.get("TOKMATRIX_PRIORITY_CHANNELS", "").replace(" ", "") + ","):
            continue  # acc ưu tiên luôn đi luồng feed đầy đủ (nuôi 3 video + đăng ngay + hậu kiểm), không dựng trước
        with active_lock:
            if cid_i in active_channels or cid_i in _POST_SOAK_FEED_INFLIGHT:
                continue
        if _POST_SOAK_FEED_COOLDOWN.get(cid_i, 0) > now:
            continue
        try:
            rc_o = json.loads(rcfg_str) if rcfg_str.strip().startswith("{") else {}
        except Exception:
            rc_o = {}
        if rc_o.get("vps_direct_upload"):
            drive_only = False
        if not (rc_o.get("yt_url") or rc_o.get("source_channel")):
            continue
        if rc_o.get("redroid_auto_publish"):
            if ahead:
                continue  # Android must not post from prerender.
        if rc_o.get("daily_slots_jst"):
            continue  # acc có lịch cố định hàng ngày (daily_slots_jst) đi qua redroid_slot_pool riêng
        live_redroid = bool(drive_only and rc_o.get("redroid_auto_publish"))
        if not ahead:
            mode_p, max_day_p, gap_h_p = account_pacing.get_pacing_pref(cid_i, conn)
            # Khi preset của kênh cần nhịp nhanh hơn FEED_GAP toàn cục mới đạt đủ số bài/ngày (vd turbo_6=6 bài/3h với FEED_GAP=5h), tôn trọng gap của preset.
            ch_gap = (
                int(gap_h_p * 3600)
                if (mode_p != "auto" and gap_h_p > 0 and (live_redroid or max_day_p * POST_SOAK_FEED_GAP_S >= 86400))
                else POST_SOAK_FEED_GAP_S
            )
            if ch_gap > 0 and conn.execute(
                "SELECT 1 FROM upload_tasks WHERE channel_id=? AND COALESCE(status, '') != 'CANCELLED' "
                "AND (CASE WHEN status IN ('QUEUED', 'PENDING', 'UPLOADING') THEN COALESCE(created_at, 0) WHEN COALESCE(created_at, 0) > ? THEN 0 ELSE COALESCE(created_at, 0) END) > ? LIMIT 1",
                (cid_i, now + 300, now - ch_gap),
            ).fetchone():
                continue
        try:
            fixed_c = daily_schedule.read(cid_i, conn)
        except ValueError:
            continue
        # ahead (Xeon dựng trước): nhận acc tới lượt trong 8h tới; slot cố định cho chuẩn bị trước 30p để khỏi lỡ khung 15p
        lead = 8 * 3600 if ahead else (1800 if fixed_c else 0)
        if (account_pacing.rest_until(cid_i, conn, now) if (drive_only and not live_redroid) else account_pacing.next_allowed(cid_i, conn, now)) > now + lead:
            continue
        if not ahead and (not drive_only or live_redroid):
            lim = account_pacing.daily_limit(cid_i, 99, conn, now)
            if 0 < lim < 99:
                day_cnt = conn.execute(
                    "SELECT COUNT(*) FROM upload_tasks WHERE channel_id=? "
                    "AND status IN ('SUCCESS','UPLOADING','QUEUED','PENDING','NEEDS_CHECK') "
                    "AND (CASE WHEN status IN ('QUEUED', 'PENDING', 'UPLOADING') THEN COALESCE(created_at, 0) WHEN COALESCE(created_at, 0) > ? THEN 0 ELSE COALESCE(created_at, 0) END) >= ?",
                    (cid_i, now + 300, now - 86400),
                ).fetchone()[0]
                if day_cnt >= lim:
                    continue
        if drive_only and not live_redroid and conn.execute(
            "SELECT COUNT(*) FROM upload_tasks WHERE channel_id=? AND status='DRIVE'", (cid_i,)
        ).fetchone()[0] >= int(os.environ.get("TOKMATRIX_DRIVE_MAX_BACKLOG", "10") or 10):
            continue
        return cid_i
    return 0


_XEON_PRERENDER_INFLIGHT: set = set()


def _xeon_prerender_room() -> int:
    """Số video nên giao thêm cho Xeon: luồng trống trừ các việc dựng trước còn đang quét nguồn trên VPS (chưa tới Xeon)."""
    if os.environ.get("TOKMATRIX_XEON_DISABLED", "").strip().lower() in ("1", "true", "yes"):
        return 0
    base = os.environ.get("TOKMATRIX_XEON_RENDER_URL", "").strip().rstrip("/")
    if not base or os.environ.get("TOKMATRIX_XEON_PRERENDER", "1") != "1":
        return 0
    try:
        with urllib.request.urlopen(f"{base}/health", timeout=5) as r:
            h = json.load(r)
        slots, active = int(h["slots"]), int(h["active"])
    except Exception:
        return 0  # Xeon tắt / tunnel đứt: không dựng trước
    return max(0, slots - active - max(0, len(_XEON_PRERENDER_INFLIGHT) - active))


def _execute_xeon_prerender(channel_id: int, active_lock: threading.Lock):
    """Xeon rảnh: dựng trước 1 bài cho acc (nguồn từ kênh gán), xếp QUEUED đúng giờ bài trước + giãn cách — không đăng thêm bài."""
    cid = int(channel_id)
    started = int(time.time())
    try:
        conn = connect_db(DB_PATH)
        last = conn.execute(
            "SELECT MAX(MAX(COALESCE(schedule_time, 0), COALESCE(created_at, 0))) "
            "FROM upload_tasks WHERE channel_id=? AND status IN ('QUEUED','PENDING','UPLOADING','SUCCESS','NEEDS_CHECK')",
            (cid,),
        ).fetchone()[0] or 0
        conn.close()
        if account_pacing.is_channel_inactive(cid):
            return
        import ssmatool_win_features as _wf
        _wf.auto_reup_channel_to_accounts_sync(
            source_channel_url="[AUTO_BY_ASSIGNED]", target_channel_ids=[cid], videos_per_channel=1,
            edit_preset="keep_content_antidup", run_warmup=False, publish_first_immediately=False, headless=True,
            keep_existing_queued=True, respect_auto_pause=True,
        )
        conn = connect_db(DB_PATH)
        fixed = daily_schedule.read(cid, conn)
        eff_gap = account_pacing.min_gap_seconds(cid, fixed[2] if fixed else POST_SOAK_FEED_GAP_S, conn)
        due = max(int(time.time()), int(last) + eff_gap, account_pacing.next_allowed(cid, conn))
        row_cc = conn.execute("SELECT COALESCE(country, '') FROM channels WHERE id=?", (cid,)).fetchone()
        mode, _, _ = account_pacing.get_pacing_pref(cid, conn)
        if mode in account_pacing.QUIET_MODES:
            due = max(due, account_pacing.quiet_end(row_cc[0] if row_cc else "", due))
        if fixed:
            queued_due = conn.execute(
                "SELECT MAX(COALESCE(schedule_time, 0)) FROM upload_tasks "
                "WHERE channel_id=? AND status='QUEUED' AND COALESCE(created_at, 0) >= ?", (cid, started),
            ).fetchone()[0] or 0
            due = daily_schedule.align(fixed, max(due, queued_due))
            due = max(due, account_pacing.next_allowed(cid, conn, due))
        # created_at = giờ đăng: bộ chọn feed tính giãn cách theo created_at, nên acc không bị đăng dày hơn
        n = conn.execute("UPDATE upload_tasks SET schedule_time=MAX(COALESCE(schedule_time, 0), ?), created_at=? "
                         "WHERE channel_id=? AND status='QUEUED' AND COALESCE(created_at, 0) >= ?", (due, due, cid, started)).rowcount
        conn.commit()
        paused = not n and account_pacing.is_channel_auto_upload_paused(cid, conn)
        conn.close()
        print(f"[XeonPrerender #{cid}] {'xếp ' + str(n) + ' bài, đăng lúc ' + time.strftime('%d/%m %H:%M', time.localtime(due)) if n else 'không tạo được bài'}")
        if not n and not paused and not account_pacing.is_channel_inactive(cid):
            _POST_SOAK_FEED_COOLDOWN[cid] = time.time() + POST_SOAK_FEED_COOLDOWN_SECONDS
    except Exception as exc:
        print(f"[XeonPrerender #{cid}] lỗi: {exc}")
    finally:
        with active_lock:
            _POST_SOAK_FEED_INFLIGHT.discard(cid)
            _XEON_PRERENDER_INFLIGHT.discard(cid)


def _select_due_upload_candidates(conn, now):
    return conn.execute(
        """
        SELECT id, channel_id, video_path, caption, hashtags, attempt_count, COALESCE(ai_generated, 1), COALESCE(schedule_time, 0), COALESCE(run_id, '')
        FROM upload_tasks
        WHERE status IN ('QUEUED','PENDING')
          AND COALESCE(clicked_post_at, 0) = 0
          AND (next_retry_at IS NULL OR next_retry_at <= ?)
          AND attempt_count < 3
          AND NOT EXISTS (SELECT 1 FROM auto_upload_pause p
                          WHERE p.paused=1 AND p.channel_id IN (0, upload_tasks.channel_id))
          AND NOT EXISTS (
              SELECT 1 FROM channels c WHERE c.id = upload_tasks.channel_id
                AND ((UPPER(COALESCE(c.status, '')) LIKE '%THÙNG RÁC%' OR LOWER(COALESCE(c.status, '')) LIKE '%thùng rác%')
                     OR UPPER(COALESCE(c.status, '')) LIKE '%DIE%'
                     OR UPPER(COALESCE(c.country, '')) = 'KR'
                     OR (? != '' AND INSTR(?, ',' || UPPER(COALESCE(c.country, '')) || ',') > 0
                         AND NOT CASE WHEN json_valid(c.raise_config)
                             THEN COALESCE(json_extract(c.raise_config, '$.redroid_auto_publish'), 0) ELSE 0 END)
                     OR (CASE WHEN json_valid(c.raise_config)
                             THEN COALESCE(json_extract(c.raise_config, '$.redroid_auto_publish'), 0) ELSE 0 END
                         AND COALESCE(upload_tasks.run_id, '') NOT LIKE 'xeon_fallback:%'))
          )
        ORDER BY schedule_time, id
        LIMIT 100
        """,
        (now, _DRIVE_CC, _DRIVE_CC),
    ).fetchall()


def _due_daily_redroid_slot_channel(conn, now: int, active_channels: set, active_lock: threading.Lock) -> int:
    """Chọn kênh Redroid có lịch khung giờ cố định hàng ngày (`daily_slots_jst`) vừa tới giờ đăng (tách biệt hàng đợi 250 kênh Chrome)."""
    if account_pacing.is_global_auto_upload_paused(conn):
        return 0
    paused_cids = account_pacing.paused_auto_upload_channels(conn)
    from zoneinfo import ZoneInfo
    tz_jp = ZoneInfo("Asia/Tokyo")
    dt_now = datetime.datetime.fromtimestamp(now, tz_jp)
    day_start_ts = int(dt_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    rows = conn.execute(
        "SELECT id, COALESCE(raise_config, ''), UPPER(COALESCE(country, '')) FROM channels "
        "WHERE COALESCE(raise_config, '') LIKE '%\"daily_slots_jst\"%' "
        "AND UPPER(COALESCE(status, '')) NOT LIKE '%DIE%' "
        "AND UPPER(COALESCE(status, '')) NOT LIKE '%THÙNG RÁC%' ORDER BY id ASC"
    ).fetchall()
    xeon_off = os.environ.get("TOKMATRIX_XEON_DISABLED", "").strip().lower() in ("1", "true", "yes")
    for cid_raw, rcfg_str, ch_cc in rows:
        cid = int(cid_raw)
        if cid in paused_cids or _POST_SOAK_FEED_COOLDOWN.get(cid, 0) > now:
            continue
        with active_lock:
            if cid in active_channels or cid in _POST_SOAK_FEED_INFLIGHT:
                continue
        if account_pacing.rest_until(cid, conn, now) > now:
            continue
        if xeon_off and ch_cc == "KR":
            max_drv = int(os.environ.get("TOKMATRIX_DRIVE_MAX_BACKLOG", "10") or 10)
            if conn.execute("SELECT COUNT(*) FROM upload_tasks WHERE channel_id=? AND status='DRIVE'", (cid,)).fetchone()[0] >= max_drv:
                continue
        try:
            rc = json.loads(rcfg_str)
        except Exception:
            continue
        slots = rc.get("daily_slots_jst") or []
        if not rc.get("redroid_auto_publish") or not isinstance(slots, list) or not slots:
            continue
        due_slot_ts = 0
        for hm in slots:
            try:
                hh, mm = (int(x) for x in str(hm).strip().split(":", 1))
                st_ts = int(dt_now.replace(hour=hh, minute=mm, second=0, microsecond=0).timestamp())
            except Exception:
                continue
            if st_ts <= now <= st_ts + 4500:
                due_slot_ts = max(due_slot_ts, st_ts)
        if not due_slot_ts:
            continue
        if conn.execute("SELECT 1 FROM upload_tasks WHERE channel_id=? AND status IN ('QUEUED','PENDING','UPLOADING') LIMIT 1", (cid,)).fetchone():
            continue
        already = conn.execute(
            "SELECT 1 FROM upload_tasks WHERE channel_id=? "
            "AND status IN ('SUCCESS','UPLOADING','QUEUED','PENDING','NEEDS_CHECK','DRIVE') "
            "AND MAX(COALESCE(uploaded_at, 0), COALESCE(created_at, 0)) >= ? LIMIT 1",
            (cid, max(due_slot_ts - 600, now - 5700)),
        ).fetchone()
        if already:
            continue
        day_cnt = conn.execute(
            "SELECT COUNT(*) FROM upload_tasks WHERE channel_id=? "
            "AND status IN ('SUCCESS','UPLOADING','QUEUED','PENDING','NEEDS_CHECK','DRIVE') "
            "AND MAX(COALESCE(uploaded_at, 0), COALESCE(created_at, 0)) >= ?",
            (cid, day_start_ts),
        ).fetchone()[0]
        if day_cnt >= len(slots):
            continue
        return cid
    return 0


def run_upload_scheduler():
    """Durable multi-worker headless scheduler backed by the upload_tasks table."""
    from concurrent.futures import ThreadPoolExecutor

    max_workers = max(1, int(os.environ.get("TOKMATRIX_UPLOAD_WORKERS", "2") or 2))
    active_channels: set = set()
    active_lock = threading.Lock()
    pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="upload-worker")
    last_post_soak_scan = 0
    last_prerender_scan = 0
    last_redroid_slot_scan = 0
    prerender_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="xeon-prerender")
    redroid_slot_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="redroid-daily-slot")

    while not SCHEDULER_STOP.wait(2):
        try:
            if upload_hold_active() or account_pacing.is_global_auto_upload_paused():
                continue
        except sqlite3.Error as exc:
            print(f"[Scheduler] Không đọc được trạng thái tự upload, bỏ lượt: {exc}")
            continue
        if time.time() - last_redroid_slot_scan >= 30:
            last_redroid_slot_scan = time.time()
            r_conn = None
            try:
                r_conn = connect_db(DB_PATH)
                cid_r = _due_daily_redroid_slot_channel(r_conn, int(time.time()), active_channels, active_lock)
                if cid_r:
                    with active_lock:
                        _POST_SOAK_FEED_INFLIGHT.add(cid_r)
                    redroid_slot_pool.submit(_execute_post_soak_antidup_feed, cid_r, active_channels, active_lock)
            except Exception as exc:
                print(f"[RedroidDailySlot] lỗi kiểm tra lịch cố định hàng ngày: {exc}")
            finally:
                if r_conn is not None:
                    r_conn.close()
        if time.time() - last_prerender_scan >= 60:  # VPS không gửi đủ việc thì Xeon tự dựng trước cho acc kế tiếp
            last_prerender_scan = time.time()
            room = _xeon_prerender_room()
            pre_conn = None
            try:
                pre_conn = connect_db(DB_PATH) if room else None
                for _ in range(min(room, 8 - len(_XEON_PRERENDER_INFLIGHT))):
                    cid_p = _pick_post_soak_feed_channel(pre_conn, int(time.time()), active_channels, active_lock, ahead=True)
                    if not cid_p:
                        break
                    with active_lock:
                        _POST_SOAK_FEED_INFLIGHT.add(cid_p)
                        _XEON_PRERENDER_INFLIGHT.add(cid_p)
                    prerender_pool.submit(_execute_xeon_prerender, cid_p, active_lock)
            except Exception as exc:
                print(f"[XeonPrerender] lỗi chọn acc: {exc}")
            finally:
                if pre_conn is not None:
                    pre_conn.close()
        with active_lock:
            free_slots = max_workers - len(active_channels)
        if free_slots <= 0:
            continue
        with active_lock:
            free_slots = max_workers - len(active_channels)
        if free_slots <= 0:
            continue
        if not UPLOAD_LOCK.acquire(blocking=False):
            continue
        picked_tasks = []
        feed_cids = []
        conn = None
        try:
            now = int(time.time())
            conn = connect_db(DB_PATH)
            conn.execute("BEGIN IMMEDIATE")
            candidates = _select_due_upload_candidates(conn, now)
            for cand in candidates:
                if len(picked_tasks) >= free_slots:
                    break
                cid = cand[1]
                vp_cand = str(cand[2] or "")
                if not vp_cand or not os.path.isfile(vp_cand):
                    continue
                with active_lock:
                    if cid in active_channels or cid in _POST_SOAK_FEED_INFLIGHT:
                        continue
                # Luôn tôn trọng channel_rest (kể cả khi bài hẹn >20p) để không mở Chrome hẹn giờ cho kênh đang tạm dừng/ngâm
                rest_ts = account_pacing.rest_until(cid, conn, now)
                if rest_ts > now:
                    if int(cand[7] or 0) < rest_ts:
                        conn.execute("UPDATE upload_tasks SET schedule_time=? WHERE id=? AND status IN ('QUEUED','PENDING')",
                                     (int(rest_ts), cand[0]))
                    continue
                sched_cand = int(cand[7] or 0)
                is_tg_raw = str(cand[8] or "").startswith(("tg:", "xeon_fallback:tg:"))
                try:
                    fixed = daily_schedule.read(cid, conn)
                except ValueError:
                    continue  # Malformed configured slots must not enter the native-schedule bypass.
                if fixed and sched_cand > now:
                    aligned = daily_schedule.align(fixed, sched_cand)
                    if aligned != sched_cand:
                        conn.execute("UPDATE upload_tasks SET schedule_time=? WHERE id=? AND status IN ('QUEUED','PENDING')",
                                     (aligned, cand[0]))
                    continue  # Fixed slots are scheduler-owned; never risk the native 20-minute cutoff.
                if fixed or (not is_tg_raw and sched_cand <= now + 1200):
                    allowed = account_pacing.next_allowed(cid, conn, now)
                    if allowed > now:
                        conn.execute("UPDATE upload_tasks SET schedule_time=? WHERE id=? AND status IN ('QUEUED','PENDING')",
                                     (int(allowed), cand[0]))
                        continue
                conn.execute(
                    """
                    UPDATE upload_tasks
                    SET status='UPLOADING', started_at=?, attempt_count=attempt_count+1
                    WHERE id=? AND status IN ('QUEUED','PENDING')
                    """,
                    (now, cand[0]),
                )
                with active_lock:
                    active_channels.add(cid)
                picked_tasks.append(cand)

            # Tự động nạp & nuôi kênh bằng công thức keep_content_antidup cho các kênh đã hết 24h ngâm
            feed_scan_sec = max(5, int(os.environ.get("TOKMATRIX_REUP_FEED_SCAN_SEC", "120") or 120))
            if len(picked_tasks) < free_slots and (now - last_post_soak_scan) >= feed_scan_sec:
                last_post_soak_scan = now
                # lấp mọi khe đăng đang trống (trước: 1 acc / 120s → tối đa 720 bài/ngày)
                for _ in range(free_slots - len(picked_tasks)):
                    cid_f = _pick_post_soak_feed_channel(conn, now, active_channels, active_lock)
                    if not cid_f:
                        break
                    with active_lock:
                        active_channels.add(cid_f)
                        _POST_SOAK_FEED_INFLIGHT.add(cid_f)
                    feed_cids.append(cid_f)
            conn.commit()
        except Exception as exc:
            # Không commit được thì task vẫn QUEUED trong DB → đừng chạy, kẻo lượt sau nhặt lại và đăng 2 lần.
            print(f"[Scheduler] Lỗi chọn task, huỷ lượt: {exc}")
            try:
                conn.rollback()
            except Exception:
                pass
            with active_lock:
                for t_item in picked_tasks:
                    active_channels.discard(t_item[1])
                for cid_f in feed_cids:
                    active_channels.discard(cid_f)
                    _POST_SOAK_FEED_INFLIGHT.discard(cid_f)
            picked_tasks = []
            feed_cids = []
        finally:
            try:
                conn.close()
            except Exception:
                pass
            UPLOAD_LOCK.release()

        for t_item in picked_tasks:
            pool.submit(_execute_single_upload_task, t_item, active_channels, active_lock)
        for cid_f in feed_cids:
            pool.submit(_execute_post_soak_antidup_feed, cid_f, active_channels, active_lock)

def app_startup():
    global SCHEDULER_THREAD, VERIFIER_THREAD, PROFILE_MAINT_THREAD
    conn = connect_db(DB_PATH)
    account_pacing.ensure_auto_upload_schema(conn)
    conn.execute(
        "UPDATE render_tasks SET status='ERROR', progress=0, error_message='Render bị gián đoạn do ứng dụng khởi động lại' WHERE status IN ('QUEUED','PROCESSING')"
    )
    conn.execute(
        "UPDATE download_jobs SET status='ERROR', error_message='Tải bị gián đoạn do ứng dụng khởi động lại' WHERE status IN ('QUEUED','PROCESSING')"
    )
    conn.commit()
    conn.close()
    # Task đang đăng dở mà đã bấm "Đăng" → NEEDS_CHECK (không đăng lại); chờ render → ERROR.
    publish_flow.startup_cleanup(DB_PATH)
    try:  # wireproxy mồ côi từ lần chạy trước chiếm kết nối NordVPN và giữ PrivateKey trong /tmp
        from bkt_web import vpn_manager as _vpn
        orphans = _vpn.cleanup_orphan_tunnels()
        if orphans:
            print(f"[VPN] Đã tắt {len(orphans)} tunnel wireproxy mồ côi: {orphans}")
    except Exception as exc:
        print(f"[VPN] Không dọn được tunnel mồ côi: {exc}")
    init_image_tables()
    init_script_tables()
    start_image_queue_worker()
    script_bridge_worker.start()
    try:  # ChatGPT web viết kịch bản (TOKMATRIX_CHATGPT_WEB=1)
        from bkt_web import chatgpt_web as _cgw
        _cgw.start()
    except Exception as exc:  # noqa: BLE001
        print(f"[chatgpt-web] start failed: {exc}")
    start_remake_queue_worker()
    SCHEDULER_STOP.clear()
    if not SCHEDULER_THREAD or not SCHEDULER_THREAD.is_alive():
        SCHEDULER_THREAD = threading.Thread(target=run_upload_scheduler, name="upload-scheduler", daemon=True)
        SCHEDULER_THREAD.start()
    if CHANNEL_RESCAN_MINUTES > 0 and not any(t.name == "channel-rescan" for t in threading.enumerate()):
        threading.Thread(target=run_channel_rescan_loop, args=(CHANNEL_RESCAN_STOP,), name="channel-rescan", daemon=True).start()
    if not VERIFIER_THREAD or not VERIFIER_THREAD.is_alive():
        from bkt_web import needs_check_verifier
        VERIFIER_THREAD = threading.Thread(target=needs_check_verifier.run_verifier, args=(SCHEDULER_STOP, DB_PATH), name="needs-check-verifier", daemon=True)
        VERIFIER_THREAD.start()
    if not PROFILE_MAINT_THREAD or not PROFILE_MAINT_THREAD.is_alive():
        from bkt_web import profile_workers
        PROFILE_MAINT_THREAD = threading.Thread(target=profile_workers.run_profile_maintenance, args=(SCHEDULER_STOP, DB_PATH), name="profile-maintenance", daemon=True)
        PROFILE_MAINT_THREAD.start()
    if not any(t.name == "auto-warmup" for t in threading.enumerate()):
        try:
            import ssmatool_win_features as _wf_aw
            # Nuôi nick theo tuổi acc, đúng giờ nước mục tiêu (bật/tắt bằng setting auto_warmup_enabled)
            threading.Thread(
                target=_wf_aw.run_auto_warmup_loop,
                args=(SCHEDULER_STOP, lambda m: print(m, flush=True)),
                name="auto-warmup",
                daemon=True,
            ).start()
        except Exception as exc:  # noqa: BLE001
            print(f"[auto-warmup] start failed: {exc}")
    notify.start()
    start_image_autoassign()

def app_shutdown():
    global SCHEDULER_THREAD, VERIFIER_THREAD
    CHANNEL_RESCAN_STOP.set()
    stop_image_queue_worker()
    script_bridge_worker.stop()
    stop_remake_queue_worker()
    notify.stop()
    stop_image_autoassign()
    SCHEDULER_STOP.set()
    if SCHEDULER_THREAD and SCHEDULER_THREAD.is_alive():
        SCHEDULER_THREAD.join(timeout=5)
    if VERIFIER_THREAD and VERIFIER_THREAD.is_alive():
        VERIFIER_THREAD.join(timeout=2)
    stop_compare_runs()
    vpn_manager.stop_all_wireguard_proxies()
    try:
        nord_api.stop_all_dynamic_nord_tunnels()
    except Exception:
        pass

@app.get("/api/compare-studio/status")
def get_compare_studio_status():
    # Compare Studio chạy native trong chính tiến trình này (bkt_web/compare_native.py).
    return {"running": True, "native": True}

@app.get("/")
def serve_index():
    # Bảng quản trị (AdminLTE): một trang, router theo #/trang trong static/admin/js.
    return FileResponse(str(STATIC_DIR / "admin" / "index.html"), headers={"cache-control": "no-cache"})


@app.get("/admin", include_in_schema=False)
def serve_admin_alias():
    return RedirectResponse(url="/", status_code=307)

@app.get("/favicon.ico", include_in_schema=False)
def serve_favicon():
    fav = STATIC_DIR / "favicon.ico"
    if fav.exists():
        return FileResponse(str(fav), media_type="image/x-icon")
    return Response(status_code=204)

# ==============================================================================
# NINESNIER PARITY API ENDPOINTS
# ==============================================================================
from bkt_web import ninesnier_parity


@app.post("/api/ninesnier/channelsearch/search")
def api_ninesnier_channel_search(payload: dict = Body(default={})):
    return ninesnier_parity.search_youtube_niche_channels(
        keyword=str(payload.get("keyword") or ""),
        max_results=int(payload.get("max_results") or 15),
        check_tiktok_match=bool(payload.get("check_tiktok_match", True)),
        api_key=str(payload.get("api_key") or ""),
    )


@app.get("/api/ninesnier/channelsearch/candidates")
def api_ninesnier_channel_candidates(country: str = "", topic_group: str = "", keyword: str = "", limit: int = 500):
    return {
        "ok": True,
        "candidates": ninesnier_parity.list_cs_candidates(limit=limit, country=country, topic_group=topic_group, keyword=keyword),
        "settings": ninesnier_parity.get_cs_settings(),
    }


@app.post("/api/ninesnier/channelsearch/import-csv")
def api_ninesnier_channel_import_csv(payload: dict = Body(default={})):
    return ninesnier_parity.import_csv_channels_to_cs_candidates(str(payload.get("path") or ""))


@app.post("/api/ninesnier/channelsearch/previews")
def api_ninesnier_channel_previews(payload: dict = Body(default={})):
    ids = payload.get("ids") or []
    if not isinstance(ids, list):
        ids = []
    return {
        "ok": True,
        "previews": ninesnier_parity.fetch_cs_candidate_previews([str(x) for x in ids[:40] if x]),
    }


@app.post("/api/ninesnier/channelsearch/check-video-on-tiktok")
def api_ninesnier_check_video_on_tiktok(payload: dict = Body(default={})):
    return ninesnier_parity.check_youtube_video_on_tiktok(
        yt_video_id=str(payload.get("yt_video_id") or ""),
        title=str(payload.get("title") or ""),
        duration=int(payload.get("duration") or 0),
        author_handle=str(payload.get("author_handle") or ""),
        yt_thumb_url=str(payload.get("yt_thumb_url") or ""),
        deep_verify=bool(payload.get("deep_verify", True)),
    )


@app.get("/api/ninesnier/getvideo/channels")
def api_ninesnier_gv_list():
    return {"ok": True, "channels": ninesnier_parity.gv_list_channels()}


@app.post("/api/ninesnier/getvideo/add")
def api_ninesnier_gv_add(payload: dict = Body(default={})):
    return ninesnier_parity.gv_add_channel(
        url=str(payload.get("url") or ""),
        name=str(payload.get("name") or ""),
        target_channel_id=int(payload.get("target_channel_id") or 0),
        pending_dir=str(payload.get("pending_dir") or ""),
        backfill_mode=str(payload.get("backfill_mode") or "count"),
        backfill_count=int(payload.get("backfill_count") or 5),
        backfill_hours=int(payload.get("backfill_hours") or 48),
        max_duration=int(payload.get("max_duration") or 180),
    )


@app.post("/api/ninesnier/getvideo/refresh")
def api_ninesnier_gv_refresh(payload: dict = Body(default={})):
    return ninesnier_parity.gv_refresh_channel_backfill(str(payload.get("id") or ""))


@app.post("/api/ninesnier/proxy/deep-check")
def api_ninesnier_proxy_deep_check(payload: dict = Body(default={})):
    return ninesnier_parity.check_proxy_deep_health(str(payload.get("proxy_url") or ""))


@app.post("/api/ninesnier/vpn/surfshark")
def api_ninesnier_vpn_surfshark(payload: dict = Body(default={})):
    return ninesnier_parity.fetch_surfshark_wireguard_configs(
        private_key=str(payload.get("private_key") or ""),
        country_code=str(payload.get("country_code") or ""),
        max_configs=int(payload.get("max_configs") or 30),
    )


@app.post("/api/ninesnier/tiktok/appeal")
def api_ninesnier_tiktok_appeal(payload: dict = Body(default={})):
    return ninesnier_parity.submit_tiktok_video_appeal(
        channel_id=int(payload.get("channel_id") or 0),
        video_id=str(payload.get("video_id") or ""),
        appeal_reason=str(payload.get("appeal_reason") or "Original creative work edited by our studio."),
    )


@app.post("/api/ninesnier/tiktok/privacy-many")
def api_ninesnier_tiktok_privacy_many(payload: dict = Body(default={})):
    return ninesnier_parity.batch_update_tiktok_video_privacy(
        channel_id=int(payload.get("channel_id") or 0),
        video_ids=list(payload.get("video_ids") or []),
        privacy_mode=str(payload.get("privacy_mode") or "public"),
    )


@app.post("/api/ninesnier/mobile/mint-device")
def api_ninesnier_mobile_mint(payload: dict = Body(default={})):
    return ninesnier_parity.mint_or_get_channel_mobile_device(
        channel_id=int(payload.get("channel_id") or 0),
        force_new=bool(payload.get("force_new", False)),
    )


@app.post("/api/ninesnier/mobile/warmup")
def api_ninesnier_mobile_warmup(payload: dict = Body(default={})):
    return ninesnier_parity.mobile_warmup_channel_api(
        channel_id=int(payload.get("channel_id") or 0),
        feed_count=int(payload.get("feed_count") or 6),
        like_prob_pct=int(payload.get("like_prob_pct") or 40),
        comment_prob_pct=int(payload.get("comment_prob_pct") or 15),
    )


@app.post("/api/ninesnier/tiktok/shadowban-scan")
def api_ninesnier_shadowban_scan(payload: dict = Body(default={})):
    cid = int(payload.get("channel_id") or 0)
    if _is_channel_trashed(cid):
        raise HTTPException(409, _TRASH_SCAN_DETAIL)
    return ninesnier_parity.scan_tiktok_channel_shadowban_and_penalties(
        channel_id=cid,
        auto_appeal=bool(payload.get("auto_appeal", False)),
        appeal_reason=str(payload.get("appeal_reason") or "This video is our original creative production with transformative editing and commentary."),
    )


@app.post("/api/ninesnier/tiktok/account-privacy")
def api_ninesnier_account_privacy(payload: dict = Body(default={})):
    return ninesnier_parity.get_and_update_tiktok_account_privacy(
        channel_id=int(payload.get("channel_id") or 0),
        private_account=payload.get("private_account"),
        comment_scope=payload.get("comment_scope"),
        duet_scope=payload.get("duet_scope"),
        stitch_scope=payload.get("stitch_scope"),
    )


@app.post("/api/ninesnier/tiktok/tax-kyc-growth")
def api_ninesnier_tax_kyc_growth(payload: dict = Body(default={})):
    return ninesnier_parity.fetch_tiktok_payout_tax_kyc_and_growth(
        channel_id=int(payload.get("channel_id") or 0),
    )


@app.post("/api/ninesnier/plan/sync-scheduled")
def api_ninesnier_plan_sync_scheduled(payload: dict = Body(default={})):
    return ninesnier_parity.sync_scheduled_videos_from_tiktok_studio(
        channel_id=int(payload.get("channel_id") or 0),
    )


@app.get("/api/ninesnier/captcha/config")
def api_ninesnier_captcha_get():
    return {"ok": True, "config": ninesnier_parity.get_ninesnier_captcha_config()}


@app.post("/api/ninesnier/captcha/config")
def api_ninesnier_captcha_save(payload: dict = Body(default={})):
    return ninesnier_parity.save_ninesnier_captcha_config(payload)


@app.post("/api/ninesnier/channelsearch/settings")
def api_ninesnier_channel_settings_save(payload: dict = Body(default={})):
    return ninesnier_parity.save_cs_settings(
        api_key=str(payload.get("api_key") or ""),
        top_n=None if payload.get("top_n") is None else int(payload["top_n"]),
        min_shorts_ratio=None if payload.get("min_shorts_ratio") is None else float(payload["min_shorts_ratio"]),
        min_avg_views=None if payload.get("min_avg_views") is None else int(payload["min_avg_views"]),
    )


@app.post("/api/ninesnier/channelsearch/verify-tiktok")
def api_ninesnier_channel_verify_tiktok(payload: dict = Body(default={})):
    return ninesnier_parity.verify_cs_candidates_tiktok_batch(
        country=str(payload.get("country") or ""),
        topic_group=str(payload.get("topic_group") or ""),
        max_workers=int(payload.get("max_workers") or 10),
    )


@app.post("/api/ninesnier/channelsearch/assign-one-to-one")
def api_ninesnier_channel_assign_one_to_one(payload: dict = Body(default={})):
    return ninesnier_parity.assign_youtube_channels_by_country_one_to_one(
        country=str(payload.get("country") or ""),
        topic_group=str(payload.get("topic_group") or ""),
        only_goldmine=bool(payload.get("only_goldmine", False)),
        fetch_avatar=bool(payload.get("fetch_avatar", True)),
        overwrite_existing=bool(payload.get("overwrite", False)),
    )


@app.post("/api/ninesnier/getvideo/remove")
def api_ninesnier_gv_remove(payload: dict = Body(default={})):
    return {"ok": ninesnier_parity.gv_remove_channel(str(payload.get("id") or ""))}


@app.post("/api/ninesnier/getvideo/update-target")
def api_ninesnier_gv_update_target(payload: dict = Body(default={})):
    return {
        "ok": ninesnier_parity.gv_update_target_channel(
            str(payload.get("id") or ""), int(payload.get("target_channel_id") or 0),
        )
    }


@app.post("/api/ninesnier/reup/auto-reup-channel")
def api_ninesnier_auto_reup_channel(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    kw = dict(
        source_channel_url=str(payload.get("source_channel_url") or ""),
        target_channel_ids=[int(x) for x in (payload.get("target_channel_ids") or [])],
        videos_per_channel=int(payload.get("videos_per_channel") or 6),
        min_duration_sec=int(payload["min_duration_sec"]) if payload.get("min_duration_sec") is not None else 61,
        anti_reup_mutate=bool(payload.get("anti_dup_edit", True)),
        stagger_hours=float(payload.get("schedule_interval_hours") or 4.0),
        headless=bool(payload.get("headless", True)),
        one_source_per_channel=bool(payload.get("one_source_per_channel", True)),
        edit_preset=str(payload.get("edit_preset") or "keep_content_antidup"),
        schedule_on_tiktok=bool(payload.get("schedule_on_tiktok", True)),
    )
    if payload.get("async"):
        threading.Thread(target=_wf.auto_reup_channel_to_accounts_sync, kwargs=kw, daemon=True).start()
        return {"ok": True, "started": True, "message": "Đã khởi chạy Auto Reup nền — theo dõi tại Lịch đăng / Sơ đồ luồng"}
    return _wf.auto_reup_channel_to_accounts_sync(**kw)


@app.get("/api/ninesnier/reup/live-log")
def api_ninesnier_reup_live_log(lines: int = 350):
    log_path = BASE_DIR / "storage" / "reup_live.log"
    if not log_path.exists():
        return {"ok": True, "lines": [], "tabs": {str(k): [] for k in range(1, 7)}, "tab_meta": {}, "text": "Chưa có log tiến trình Reup."}
    try:
        all_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        start_idx = 0
        for idx_l, raw_l in enumerate(all_lines):
            if "📅📅📅" in raw_l or "🚀🚀🚀" in raw_l:
                start_idx = idx_l
        work_lines = all_lines[start_idx:] if start_idx > 0 else all_lines[-max(200, min(3000, int(lines or 350) * 4)):]

        # 1. Nối các dòng "[Tab X]" hoặc "[HH:MM:SS]" bị ngắt dòng trước "================"
        joined_lines: list[str] = []
        i_w = 0
        while i_w < len(work_lines):
            cur_s = work_lines[i_w].rstrip()
            if re.fullmatch(r"\[(Tab \d+|\d{2}:\d{2}:\d{2})\]\s*", cur_s) and (i_w + 1) < len(work_lines):
                joined_lines.append(f"{cur_s.strip()} {work_lines[i_w + 1].strip()}")
                i_w += 2
            else:
                if cur_s.strip():
                    joined_lines.append(cur_s)
                i_w += 1

        # 2. Ghép timestamp [HH:MM:SS] vào dòng [Tab X] tương ứng & phân loại theo Tab 1..6
        ts_by_body: dict[str, str] = {}
        tabs: dict[str, list[str]] = {str(k): [] for k in range(1, 7)}
        ch_to_tab: dict[str, str] = {}
        merged_lines: list[str] = []

        for jl in joined_lines:
            if "📅📅📅" in jl or "🚀🚀🚀" in jl:
                merged_lines.append(jl)
                continue
            m_ts = re.match(r"^\[(\d{2}:\d{2}:\d{2})\]\s?(.*)$", jl)
            if m_ts and not m_ts.group(2).startswith("[Tab "):
                ts_by_body[m_ts.group(2).strip()] = m_ts.group(1)
                continue
            m_tab = re.match(r"^\[Tab (\d+)\]\s?(.*)$", jl)
            if m_tab:
                t_id = m_tab.group(1)
                body = m_tab.group(2)
                ts_val = ts_by_body.get(body.strip(), "")
                tab_line = f"[{ts_val}] {body}" if ts_val else body
                tabs.setdefault(t_id, []).append(tab_line)
                merged_lines.append(f"[{ts_val}] [Tab {t_id}] {body}" if ts_val else f"[Tab {t_id}] {body}")
                for m_ch in re.finditer(r"(?:#|ch)(\d{2,4})\b", body):
                    ch_to_tab[m_ch.group(1)] = t_id
                continue
            # Dòng phụ từ downloader/publisher không có [Tab X]: dò theo #channel_id nếu có
            assigned_t = ""
            for m_ch in re.finditer(r"(?:#|ch)(\d{2,4})\b", jl):
                if m_ch.group(1) in ch_to_tab:
                    assigned_t = ch_to_tab[m_ch.group(1)]
                    break
            if assigned_t:
                tabs.setdefault(assigned_t, []).append(jl)
                merged_lines.append(f"[Tab {assigned_t}] {jl}")
            else:
                merged_lines.append(jl)

        # 3. Trích xuất trạng thái & kênh hiện tại của từng Tab
        per_tab_limit = max(40, min(600, int(lines or 350)))
        tab_meta: dict[str, dict[str, Any]] = {}
        for t_id in sorted(tabs.keys(), key=lambda x: int(x) if x.isdigit() else 99):
            t_list = tabs[t_id][-per_tab_limit:]
            tabs[t_id] = t_list
            cur_channel = "Đang khởi tạo..."
            cur_stage = "⏳ Chờ"
            for tl in t_list:
                m_hdr = re.search(r"\[(\d+/\d+:\s*Kênh\s*#\d+\s*@[^\]]+)\]", tl)
                if m_hdr:
                    cur_channel = m_hdr.group(1).strip()
                if "Warmup" in tl or "Nuôi Nick" in tl or "nuôi kênh" in tl:
                    cur_stage = "🤖 Nuôi Kênh FYP"
                elif "Login" in tl or "hết hạn" in tl:
                    cur_stage = "🔑 Auto Relogin"
                elif "Nguồn thay thế" in tl or "🔄" in tl:
                    m_alt = re.search(r"Nguồn thay thế\s*(\d+/\d+)", tl)
                    cur_stage = f"🔄 Nguồn Thay Thế {m_alt.group(1)}" if m_alt else "🔄 Đổi Nguồn Cùng KW"
                elif "Quét kênh nguồn" in tl or "[Gán 1-1]" in tl:
                    cur_stage = "🔍 Quét Nguồn 1:1"
                elif "⬇️" in tl or "Đang tải video" in tl:
                    m_v = re.search(r"\[(\d+/\d+)\]", tl)
                    cur_stage = f"⬇️ Tải Video {m_v.group(1)}" if m_v else "⬇️ Đang Tải Video"
                elif "🎬" in tl or "Đang Edit 9:16" in tl:
                    cur_stage = "🎬 Render 9:16"
                elif "🚀" in tl and "Đang xuất bản NGAY" in tl:
                    cur_stage = "🚀 Đăng Ngay Bài 1/6"
                elif "📅" in tl and "LÊN LỊCH TRÊN TIKTOK" in tl:
                    m_s = re.search(r"\[(\d+/\d+)\]", tl)
                    cur_stage = f"📅 Lên Lịch {m_s.group(1)}" if m_s else "📅 Lên Lịch TikTok"
                elif "ĐÃ LÊN LỊCH TIKTOK STUDIO" in tl or "HOÀN TẤT" in tl.upper():
                    cur_stage = "✅ Đã Lên Lịch Xong"
                elif "BỎ QUA" in tl and "DIE" in tl:
                    cur_stage = "⏭️ Bỏ Qua Kênh DIE"
            tab_meta[t_id] = {
                "channel": cur_channel,
                "stage": cur_stage,
                "line_count": len(t_list),
                "last_line": t_list[-1] if t_list else "",
            }

        # Thống kê lượt chạy hiện tại: video đã tải + xử lý Anti-Reup (file duy nhất) và acc TikTok đã xác nhận nhận video.
        videos_reup = {m.group(1) for jl in work_lines for m in re.finditer(r"Anti-Reup:\s*(\S+\.mp4)", jl)}
        accounts_up = {m.group(1) for jl in work_lines for m in re.finditer(r"\[Upload #(\d+)[^\]]*\]\s*\[SUCCESS\]", jl)}
        # Acc đang ngâm VPN 24h mà video đã xếp lịch tự đăng: dòng log không có #id, lấy kênh hiện tại của Tab đó.
        cur_ch_by_tab: dict[str, str] = {}
        accounts_queued: set[str] = set()
        for jl in joined_lines:
            m_t = re.match(r"^\[Tab (\d+)\]\s?(.*)$", jl)
            if not m_t:
                continue
            m_h = re.search(r"\[\d+/\d+:\s*Kênh\s*#(\d+)", m_t.group(2))
            if m_h:
                cur_ch_by_tab[m_t.group(1)] = m_h.group(1)
            elif "Đã xếp lịch tự đăng" in m_t.group(2) and m_t.group(1) in cur_ch_by_tab:
                accounts_queued.add(cur_ch_by_tab[m_t.group(1)])

        try:
            conn_st = connect_db(DB_PATH)
            cut_ts = int(time.time()) - 43200
            for (c_up,) in conn_st.execute(
                "SELECT DISTINCT channel_id FROM upload_tasks WHERE status='SUCCESS' AND COALESCE(NULLIF(uploaded_at, 0), NULLIF(started_at, 0), 0) >= ?",
                (cut_ts,),
            ).fetchall():
                if c_up:
                    accounts_up.add(str(c_up))
            for (c_q,) in conn_st.execute(
                "SELECT DISTINCT channel_id FROM upload_tasks WHERE status IN ('QUEUED', 'UPLOADING')"
            ).fetchall():
                if c_q:
                    accounts_queued.add(str(c_q))
            conn_st.close()
        except Exception:
            pass

        tail = merged_lines[-max(40, min(2000, int(lines or 350))):]
        return {
            "ok": True,
            "server_time": time.strftime("%H:%M:%S"),
            "total_lines": len(all_lines),
            "stats": {"videos_reup": len(videos_reup), "accounts_uploaded": len(accounts_up), "accounts_queued": len(accounts_queued - accounts_up)},
            "lines": tail,
            "tabs": tabs,
            "tab_meta": tab_meta,
            "text": "\n".join(tail),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "lines": [], "tabs": {}, "tab_meta": {}, "text": ""}


@app.get("/reup-log", response_class=HTMLResponse)
def page_reup_live_log():
    return HTMLResponse(r"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, viewport-fit=cover">
<title>root@tokmatrix:~# tmux attach -t reup_6x_headless</title>
<style>
  :root {
    --bg-black: #010401;
    --bg-term: rgba(2, 10, 3, 0.90);
    --bg-bar: rgba(4, 18, 6, 0.96);
    --green: #00ff41;
    --green-bright: #39ff14;
    --green-dim: #008f11;
    --green-dark: rgba(0, 255, 65, 0.14);
    --lime: #a3e635;
    --amber: #ffb000;
    --cyan: #00ffd5;
    --red: #ff003c;
    --text: #b8ffbe;
    --hdr-h: 64px;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  ::-webkit-scrollbar { width: 5px; height: 5px; }
  ::-webkit-scrollbar-track { background: #010602; }
  ::-webkit-scrollbar-thumb { background: #005c18; border: 1px solid var(--green); }
  ::-webkit-scrollbar-thumb:hover { background: var(--green); }

  body {
    margin: 0;
    background: var(--bg-black);
    color: var(--green);
    font-family: 'Courier New', ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    overflow-x: hidden;
    overscroll-behavior-y: none;
  }

  /* Matrix Digital Rain Background Canvas */
  #matrix-canvas {
    position: fixed; inset: 0; width: 100vw; height: 100vh;
    z-index: 0; opacity: 0.14; pointer-events: none;
  }

  /* CRT Scanline + Phosphor Vignette */
  body::after {
    content: "";
    position: fixed; inset: 0; pointer-events: none; z-index: 99;
    background:
      radial-gradient(circle at center, transparent 60%, rgba(0, 0, 0, 0.55) 100%),
      repeating-linear-gradient(0deg, rgba(0, 0, 0, 0.22) 0px, rgba(0, 0, 0, 0.22) 1px, transparent 1px, transparent 3px);
  }

  header {
    position: sticky; top: 0; z-index: 30;
    background: var(--bg-bar);
    border-bottom: 1px solid var(--green);
    box-shadow: 0 0 18px rgba(0, 255, 65, 0.22);
    padding: 8px 12px;
    display: flex; flex-wrap: wrap; gap: 8px; justify-content: space-between; align-items: center;
  }

  .brand { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-width: 0; flex: 1 1 auto; }
  .skull-badge {
    border: 1px solid var(--green);
    background: rgba(0, 255, 65, 0.1);
    color: var(--green-bright);
    padding: 3px 7px;
    font-size: 11.5px; font-weight: 900;
    text-shadow: 0 0 8px var(--green);
    box-shadow: inset 0 0 8px rgba(0, 255, 65, 0.25);
    white-space: nowrap;
  }
  .brand-text { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; }
  .title {
    font-size: 12.5px; font-weight: 900; color: var(--green-bright);
    letter-spacing: 0.6px;
    text-shadow: 0 0 8px rgba(0, 255, 65, 0.6);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .subtitle {
    font-size: 10px; color: #4ade80; opacity: 0.8;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }

  .status-pill {
    background: rgba(0, 255, 65, 0.08);
    color: var(--green-bright);
    border: 1px solid var(--green);
    box-shadow: 0 0 10px rgba(0, 255, 65, 0.2);
    padding: 3px 9px;
    font-size: 11px; font-weight: 900;
    display: inline-flex; align-items: center; gap: 6px;
    white-space: nowrap; flex-shrink: 0;
  }
  .pulse-dot {
    width: 7px; height: 7px; background: var(--green-bright);
    box-shadow: 0 0 10px var(--green-bright); animation: blink 0.9s steps(2, start) infinite;
    flex-shrink: 0;
  }
  @keyframes blink { to { visibility: hidden; } }

  .toolbar {
    display: flex; flex-wrap: wrap; gap: 5px; align-items: center;
    width: 100%; justify-content: space-between;
  }
  .toolbar-left, .toolbar-tabs, .toolbar-actions {
    display: flex; align-items: center; gap: 5px;
  }
  .toolbar-tabs {
    flex: 1 1 auto; overflow-x: auto; -webkit-overflow-scrolling: touch;
    scrollbar-width: none; padding-bottom: 1px;
  }
  .toolbar-tabs::-webkit-scrollbar { display: none; }

  .grep-wrap {
    display: inline-flex; align-items: center;
    background: #010802; border: 1px solid var(--green-dim);
    padding: 0 6px; height: 28px; flex-shrink: 0;
  }
  .grep-lbl { color: var(--amber); font-size: 11px; font-weight: 900; margin-right: 4px; }
  .search-input {
    background: transparent; color: var(--green-bright);
    border: none; padding: 2px 4px; font-size: 12px; font-family: inherit; width: 125px;
    outline: none;
  }
  .search-input::placeholder { color: #1f6f31; }

  .tbtn {
    background: #020d04; color: #5ce675;
    border: 1px solid var(--green-dim);
    padding: 4px 8px; height: 28px;
    font-size: 11.5px; font-weight: 900;
    cursor: pointer; font-family: inherit;
    display: inline-flex; align-items: center; gap: 4px; transition: all 0.1s;
    white-space: nowrap; flex-shrink: 0;
  }
  .tbtn:hover {
    background: rgba(0, 255, 65, 0.16); color: #fff;
    border-color: var(--green-bright); box-shadow: 0 0 10px rgba(0, 255, 65, 0.35);
  }
  .tbtn.active {
    background: var(--green); color: #000;
    border-color: var(--green-bright);
    box-shadow: 0 0 14px rgba(0, 255, 65, 0.65);
    text-shadow: none;
  }
  .tbtn.autoscroll-on {
    border-color: var(--green-bright); color: var(--green-bright);
    background: rgba(0, 255, 65, 0.14);
  }
  .tbtn .cnt {
    background: #000; color: var(--green-bright); border: 1px solid var(--green-dim);
    padding: 0 4px; font-size: 10px;
  }
  .tbtn.active .cnt { background: #011a05; color: var(--green-bright); border-color: #000; }

  #grid-container {
    position: relative; z-index: 5;
    display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; padding: 8px;
    height: calc(100dvh - var(--hdr-h, 88px));
  }
  #grid-container.single-mode {
    grid-template-columns: 1fr;
    height: calc(100dvh - var(--hdr-h, 88px));
  }

  .tab-card {
    position: relative;
    background: var(--bg-term);
    border: 1px solid var(--green-dim);
    display: flex; flex-direction: column; overflow: hidden; min-height: 240px;
    box-shadow: 0 0 14px rgba(0, 255, 65, 0.08), inset 0 0 22px rgba(0, 255, 65, 0.04);
    transition: border-color 0.2s, box-shadow 0.2s;
  }
  .tab-card.focused {
    border-color: var(--green-bright);
    box-shadow: 0 0 22px rgba(0, 255, 65, 0.28), inset 0 0 20px rgba(0, 255, 65, 0.06);
  }
  .tab-card.flash-new {
    border-color: var(--green-bright);
    box-shadow: 0 0 24px rgba(57, 255, 20, 0.55), inset 0 0 15px rgba(57, 255, 20, 0.14);
  }

  .tab-head {
    background: #031406;
    border-bottom: 1px solid var(--green-dim);
    padding: 5px 8px;
    display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap;
  }
  .tab-head-left {
    display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-width: 0; flex: 1;
  }
  .tab-head-right {
    display: flex; align-items: center; gap: 5px; flex-shrink: 0;
  }
  .tab-name {
    font-size: 11.5px; font-weight: 900; color: var(--green-bright);
    text-shadow: 0 0 6px rgba(0, 255, 65, 0.5);
    white-space: nowrap;
  }
  .tab-ch {
    font-size: 11px; color: var(--amber); font-weight: 900;
    background: rgba(255, 176, 0, 0.1); border: 1px solid rgba(255, 176, 0, 0.45);
    padding: 1px 6px;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 240px;
  }
  .tab-stage {
    font-size: 10.5px; font-weight: 900; padding: 1px 6px;
    background: rgba(0, 255, 65, 0.12); color: var(--green-bright);
    border: 1px solid var(--green); white-space: nowrap;
  }
  .tab-stage.st-rn { background: rgba(0, 255, 213, 0.12); color: var(--cyan); border-color: var(--cyan); }
  .tab-stage.st-up { background: var(--green); color: #000; border-color: var(--green-bright); }
  .tab-stage.st-wm { background: rgba(255, 176, 0, 0.15); color: var(--amber); border-color: var(--amber); }
  .tab-stage.st-alt { background: rgba(255, 0, 60, 0.18); color: #ff6b8b; border-color: var(--red); }

  .tab-expand {
    background: #010902; border: 1px solid var(--green-dim);
    color: var(--green); padding: 2px 6px; font-size: 10.5px; font-weight: 900;
    cursor: pointer; font-family: inherit; white-space: nowrap;
  }
  .tab-expand:hover { background: var(--green); color: #000; border-color: var(--green-bright); }

  .tab-body {
    flex: 1; padding: 8px 10px; overflow-y: auto; white-space: pre-wrap; word-break: break-word;
    font-size: 11.8px; line-height: 1.5; scroll-behavior: smooth;
    -webkit-overflow-scrolling: touch;
    text-shadow: 0 0 4px rgba(0, 255, 65, 0.25);
  }

  /* Hacker Shell Output Lines */
  .log-row { display: block; padding: 1px 0; }
  .prompt-tag { color: #22c55e; opacity: 0.7; font-weight: 700; margin-right: 4px; }
  .ts-tag { color: var(--lime); font-weight: 900; margin-right: 5px; }
  .l-ch {
    color: #000; background: var(--green); font-weight: 900; display: block;
    padding: 2px 8px; margin: 6px 0 3px 0; letter-spacing: 0.4px;
    box-shadow: 0 0 10px rgba(0, 255, 65, 0.45);
    text-shadow: none; word-break: break-word;
  }
  .l-wm { color: var(--amber); }
  .l-dl { color: var(--green-bright); }
  .l-rn { color: var(--cyan); }
  .l-alt { color: #fde047; font-weight: 900; background: rgba(255, 176, 0, 0.15); border-left: 3px solid var(--amber); padding-left: 6px; }
  .l-up { color: #00ff9d; font-weight: 900; text-shadow: 0 0 8px rgba(0, 255, 157, 0.55); }
  .l-ok { color: var(--green-bright); font-weight: 900; }
  .l-er { color: #ff4d6d; font-weight: 900; background: rgba(255, 0, 60, 0.12); border-left: 2px solid var(--red); padding-left: 4px; }
  .cursor-blk {
    display: inline-block; width: 8px; height: 13px; background: var(--green-bright);
    vertical-align: middle; margin-left: 4px; animation: blink 0.8s steps(2, start) infinite;
    box-shadow: 0 0 8px var(--green-bright);
  }

  /* Tablet Responsive (<= 1280px) */
  @media (max-width: 1280px) {
    #grid-container:not(.single-mode) {
      grid-template-columns: repeat(2, 1fr);
      height: auto;
      min-height: calc(100dvh - var(--hdr-h, 88px));
    }
    #grid-container:not(.single-mode) .tab-card {
      height: 360px;
    }
  }

  /* Mobile Responsive (<= 768px) */
  @media (max-width: 768px) {
    header {
      padding: 6px 8px;
      gap: 6px;
    }
    .subtitle { display: none; }
    .brand { gap: 6px; width: 100%; justify-content: space-between; }
    .brand-text { display: none; }
    .skull-badge { font-size: 11px; padding: 3px 6px; }
    .status-pill { font-size: 10px; padding: 3px 7px; flex: 1; justify-content: flex-end; }
    .toolbar { gap: 5px; }
    .toolbar-left { width: 48%; flex: 1 1 130px; }
    .grep-wrap { width: 100%; height: 30px; }
    .search-input { width: 100%; font-size: 13px; }
    .toolbar-actions { flex-shrink: 0; }
    .toolbar-tabs {
      order: 3; width: 100%; padding: 2px 0; gap: 4px;
    }
    .tbtn {
      height: 30px; padding: 4px 8px; font-size: 11px;
    }
    #grid-container:not(.single-mode) {
      grid-template-columns: 1fr;
      height: auto;
      padding: 6px;
      gap: 8px;
    }
    #grid-container:not(.single-mode) .tab-card {
      height: 300px;
      min-height: 260px;
    }
    #grid-container.single-mode {
      padding: 4px;
      height: calc(100dvh - var(--hdr-h, 104px));
    }
    #grid-container.single-mode .tab-card {
      height: 100%;
      min-height: 0;
    }
    .tab-head { padding: 5px 7px; gap: 4px; }
    .tab-name { font-size: 11px; }
    .tab-ch { font-size: 10.5px; max-width: 165px; }
    .tab-stage { font-size: 10px; padding: 1px 5px; }
    .tab-expand { font-size: 10px; padding: 2px 5px; }
    .tab-body { font-size: 11.2px; line-height: 1.45; padding: 6px 8px; }
    .prompt-tag { display: none; }
    .l-ch { font-size: 10.5px; padding: 3px 6px; }
  }
</style>
</head>
<body>
<canvas id="matrix-canvas"></canvas>
<header id="main-header">
  <div class="brand">
    <div class="skull-badge">[ROOT@TOKMATRIX:~#]</div>
    <div class="brand-text">
      <div class="title">./REUP_DAEMON --TMUX-6X --HEADLESS --ANTI-DUP-1080P --SCHEDULE-6D</div>
      <div class="subtitle">HOST: 75.119.143.83 | TUNNEL: WIREGUARD_SOCKS5 | KW_FALLBACK: MAX_4 | AUTO_RELOGIN: ENABLED</div>
    </div>
    <div class="status-pill"><span class="pulse-dot"></span><span id="status">RX: 1.0s | INIT...</span></div>
  </div>
  <div class="toolbar" id="toolbar">
    <div class="toolbar-left">
      <div class="grep-wrap">
        <span class="grep-lbl">grep:</span>
        <input type="text" id="filter-input" class="search-input" placeholder="#id / @user / kw" oninput="renderView(false)">
      </div>
    </div>
    <div class="toolbar-tabs" id="toolbar-tabs">
      <button class="tbtn active" data-mode="grid" onclick="setMode('grid')">[0:6x]</button>
      <button class="tbtn" data-mode="1" onclick="setMode('1')">[1:pts/1 <span class="cnt" id="cnt-1">0</span>]</button>
      <button class="tbtn" data-mode="2" onclick="setMode('2')">[2:pts/2 <span class="cnt" id="cnt-2">0</span>]</button>
      <button class="tbtn" data-mode="3" onclick="setMode('3')">[3:pts/3 <span class="cnt" id="cnt-3">0</span>]</button>
      <button class="tbtn" data-mode="4" onclick="setMode('4')">[4:pts/4 <span class="cnt" id="cnt-4">0</span>]</button>
      <button class="tbtn" data-mode="5" onclick="setMode('5')">[5:pts/5 <span class="cnt" id="cnt-5">0</span>]</button>
      <button class="tbtn" data-mode="6" onclick="setMode('6')">[6:pts/6 <span class="cnt" id="cnt-6">0</span>]</button>
      <button class="tbtn" data-mode="all" onclick="setMode('all')">[*:ALL]</button>
    </div>
    <div class="toolbar-actions">
      <button class="tbtn autoscroll-on" id="btn-autoscroll" onclick="toggleAutoScroll()">[TAIL_F:ON]</button>
      <button class="tbtn" onclick="scrollAllToBottom(true)">[&gt;&gt;EOF]</button>
    </div>
  </div>
</header>

<div id="grid-container"></div>

<script>
function syncHeaderHeight() {
  const hdr = document.getElementById('main-header');
  if (hdr) document.documentElement.style.setProperty('--hdr-h', hdr.offsetHeight + 'px');
}
window.addEventListener('resize', syncHeaderHeight);
window.addEventListener('orientationchange', () => setTimeout(syncHeaderHeight, 150));

// Matrix Digital Rain Effect
(function initMatrix() {
  const canvas = document.getElementById('matrix-canvas');
  const ctx = canvas.getContext('2d');
  const fontSize = 14;
  let drops = [];
  function resize() {
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
    const cols = Math.floor(canvas.width / fontSize);
    drops = Array(cols).fill(1);
    syncHeaderHeight();
  }
  resize();
  window.addEventListener('resize', resize);
  const chars = '01ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜﾝ#$+-*/=%&_(),.;:?!|{}<>[]^~';
  setInterval(() => {
    ctx.fillStyle = 'rgba(0, 5, 1, 0.08)';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = '#00ff41';
    ctx.font = fontSize + 'px monospace';
    for (let i = 0; i < drops.length; i++) {
      const ch = chars[Math.floor(Math.random() * chars.length)];
      ctx.fillText(ch, i * fontSize, drops[i] * fontSize);
      if (drops[i] * fontSize > canvas.height && Math.random() > 0.975) drops[i] = 0;
      drops[i]++;
    }
  }, 55);
})();

let currentMode = window.innerWidth <= 768 ? '1' : 'grid';
let lastData = null;
let autoScroll = true;
const lastSigByKey = {};

function scrollToBottom(el) {
  if (!el) return;
  el.scrollTop = el.scrollHeight;
  requestAnimationFrame(() => { el.scrollTop = el.scrollHeight; });
}

function scrollAllToBottom(force) {
  document.querySelectorAll('.tab-body').forEach(el => scrollToBottom(el));
}

function toggleAutoScroll() {
  autoScroll = !autoScroll;
  const btn = document.getElementById('btn-autoscroll');
  btn.textContent = autoScroll ? '[TAIL_F:ON]' : '[TAIL_F:OFF]';
  btn.classList.toggle('autoscroll-on', autoScroll);
  if (autoScroll) scrollAllToBottom(true);
}

function stageClass(st) {
  const s = (st || '').toUpperCase();
  if (s.includes('RENDER')) return 'tab-stage st-rn';
  if (s.includes('LÊN LỊCH') || s.includes('ĐĂNG NGAY') || s.includes('XONG')) return 'tab-stage st-up';
  if (s.includes('NUÔI')) return 'tab-stage st-wm';
  if (s.includes('THAY THẾ') || s.includes('ĐỔI NGUỒN')) return 'tab-stage st-alt';
  return 'tab-stage';
}

function formatLine(l, tid) {
  let esc = l.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  const pfx = tid ? `<span class="prompt-tag">root@pts/${tid}:~$</span>` : `<span class="prompt-tag">root@mux:~$</span>`;
  esc = esc.replace(/^\[(\d{2}:\d{2}:\d{2})\]\s*/, pfx + '<span class="ts-tag">[$1]</span>');
  if (esc.includes('================')) {
    const cleanHdr = esc.replace(/={4,}/g, '').replace(/<[^>]+>/g, '').trim();
    return '<span class="l-ch">╔══[ TARGET :: ' + cleanHdr + ' ]══╗</span>';
  }
  if (esc.includes('Nguồn thay thế') || esc.includes('🔄')) return '<span class="log-row l-alt">' + esc + '</span>';
  if (esc.includes('Warmup') || esc.includes('Nuôi Nick') || esc.includes('nuôi kênh')) return '<span class="log-row l-wm">' + esc + '</span>';
  if (esc.includes('📅') || esc.includes('🚀')) return '<span class="log-row l-up">' + esc + '</span>';
  if (esc.includes('⬇️') || esc.includes('🔍')) return '<span class="log-row l-dl">' + esc + '</span>';
  if (esc.includes('🎬')) return '<span class="log-row l-rn">' + esc + '</span>';
  if (esc.includes('✅') || esc.includes('🟢') || esc.includes('[SUCCESS]')) return '<span class="log-row l-ok">' + esc + '</span>';
  if (esc.includes('❌') || esc.includes('[ERROR]') || esc.includes('⚠️')) return '<span class="log-row l-er">' + esc + '</span>';
  return '<span class="log-row">' + esc + '</span>';
}

function filterLines(arr) {
  const q = (document.getElementById('filter-input')?.value || '').trim().toLowerCase();
  if (!q) return arr;
  return arr.filter(x => x.toLowerCase().includes(q));
}

function setMode(mode) {
  currentMode = mode;
  Object.keys(lastSigByKey).forEach(k => delete lastSigByKey[k]);
  document.querySelectorAll('.tbtn[data-mode]').forEach(btn => {
    const isAct = btn.getAttribute('data-mode') === mode;
    btn.classList.toggle('active', isAct);
    if (isAct && btn.scrollIntoView) {
      btn.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' });
    }
  });
  syncHeaderHeight();
  renderView(true);
}

function renderView(forceScroll) {
  if (!lastData) return;
  const grid = document.getElementById('grid-container');
  const tabs = lastData.tabs || {};
  const meta = lastData.tab_meta || {};
  const q = (document.getElementById('filter-input')?.value || '').trim().toLowerCase();

  for (let i = 1; i <= 6; i++) {
    const cEl = document.getElementById('cnt-' + i);
    if (cEl) cEl.textContent = (tabs[String(i)] || []).length;
  }

  if (currentMode === 'grid') {
    grid.className = '';
    Array.from(grid.children).forEach(ch => {
      if (!ch.id.startsWith('card-tab-')) ch.remove();
    });
    for (let i = 1; i <= 6; i++) {
      const tid = String(i);
      const rawLines = tabs[tid] || [];
      const tLines = filterLines(rawLines);
      const sig = tLines.length + '|' + (tLines[tLines.length - 1] || '') + '|' + q;
      const isNew = lastSigByKey['grid-' + tid] !== sig;

      let card = document.getElementById('card-tab-' + tid);
      if (!card) {
        card = document.createElement('div');
        card.className = 'tab-card';
        card.id = 'card-tab-' + tid;
        card.innerHTML = `
          <div class="tab-head">
            <div class="tab-head-left">
              <span class="tab-name">[pts/${tid}]#</span>
              <span class="tab-ch" id="ch-tab-${tid}">...</span>
            </div>
            <div class="tab-head-right">
              <span class="tab-stage" id="st-tab-${tid}">...</span>
              <button class="tab-expand" onclick="setMode('${tid}')">[MAX]</button>
            </div>
          </div>
          <div class="tab-body" id="body-tab-${tid}"></div>
        `;
        grid.appendChild(card);
      }
      const m = meta[tid] || {};
      document.getElementById('ch-tab-' + tid).textContent = m.channel || 'IDLE';
      const stEl = document.getElementById('st-tab-' + tid);
      stEl.textContent = m.stage || 'STANDBY';
      stEl.className = stageClass(m.stage);

      if (isNew || forceScroll) {
        lastSigByKey['grid-' + tid] = sig;
        const bodyEl = document.getElementById('body-tab-' + tid);
        bodyEl.innerHTML = (tLines.map(x => formatLine(x, tid)).join('') || '<span class="log-row">root@pts/' + tid + ':~$ awaiting_stdout...</span>') + '<span class="cursor-blk"></span>';
        if (autoScroll || forceScroll) scrollToBottom(bodyEl);
        card.classList.add('flash-new');
        setTimeout(() => card.classList.remove('flash-new'), 600);
      }
    }
  } else if (currentMode === 'all') {
    grid.className = 'single-mode';
    let card = document.getElementById('card-single-all');
    if (!card) {
      grid.innerHTML = `
        <div class="tab-card focused" id="card-single-all">
          <div class="tab-head">
            <span class="tab-name">[pts/*]# tail -f /var/log/reup_all.log</span>
            <button class="tab-expand" onclick="setMode('grid')">[6-PANE]</button>
          </div>
          <div class="tab-body" id="body-all"></div>
        </div>
      `;
    }
    const allLines = filterLines(lastData.lines || []);
    const sig = allLines.length + '|' + (allLines[allLines.length - 1] || '') + '|' + q;
    if (lastSigByKey['all'] !== sig || forceScroll) {
      lastSigByKey['all'] = sig;
      const bodyEl = document.getElementById('body-all');
      bodyEl.innerHTML = (allLines.map(x => formatLine(x, '')).join('') || '<span class="log-row">EOF</span>') + '<span class="cursor-blk"></span>';
      if (autoScroll || forceScroll) scrollToBottom(bodyEl);
    }
  } else {
    const tid = currentMode;
    const m = meta[tid] || {};
    grid.className = 'single-mode';
    let card = document.getElementById('card-single-' + tid);
    if (!card) {
      grid.innerHTML = `
        <div class="tab-card focused" id="card-single-${tid}">
          <div class="tab-head">
            <div class="tab-head-left">
              <span class="tab-name">[pts/${tid}]#</span>
              <span class="tab-ch" id="single-ch-${tid}">${m.channel || 'IDLE'}</span>
              <span class="${stageClass(m.stage)}" id="single-st-${tid}">${m.stage || 'STANDBY'}</span>
            </div>
            <div class="tab-head-right">
              <button class="tab-expand" onclick="setMode('grid')">[6-PANE]</button>
            </div>
          </div>
          <div class="tab-body" id="body-single-${tid}"></div>
        </div>
      `;
    } else {
      document.getElementById('single-ch-' + tid).textContent = m.channel || 'IDLE';
      const sEl = document.getElementById('single-st-' + tid);
      sEl.textContent = m.stage || 'STANDBY';
      sEl.className = stageClass(m.stage);
    }
    const tLines = filterLines(tabs[tid] || []);
    const sig = tLines.length + '|' + (tLines[tLines.length - 1] || '') + '|' + q;
    if (lastSigByKey['single-' + tid] !== sig || forceScroll) {
      lastSigByKey['single-' + tid] = sig;
      const bodyEl = document.getElementById('body-single-' + tid);
      bodyEl.innerHTML = (tLines.map(x => formatLine(x, tid)).join('') || '<span class="log-row">EOF</span>') + '<span class="cursor-blk"></span>';
      if (autoScroll || forceScroll) scrollToBottom(bodyEl);
    }
  }
}

// Init active tab button state on load (mobile defaults to pts/1, desktop defaults to grid)
setMode(currentMode);

async function poll() {
  try {
    const r = await fetch('/api/ninesnier/reup/live-log?lines=350&_t=' + Date.now(), { cache: 'no-store' });
    const j = await r.json();
    lastData = j;
    const srvTime = j.server_time || new Date().toLocaleTimeString('vi-VN');
    const st = j.stats || {};
    document.getElementById('status').textContent = 'RX:1s | ' + srvTime + ' | VIDEO REUP: ' + (st.videos_reup || 0) + ' | ACC ĐÃ UP: ' + (st.accounts_uploaded || 0) + ' | ACC CHỜ ĐĂNG (NGÂM): ' + (st.accounts_queued || 0);
    renderView(false);
  } catch (e) {}
}
poll();
setInterval(poll, 1000);
</script>
</body>
</html>""")


@app.post("/api/ninesnier/tiktok/direct-upload")
def api_ninesnier_direct_upload(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.run_direct_channel_upload(
        channel_id=int(payload.get("channel_id") or 0),
        video_path=str(payload.get("video_path") or ""),
        caption=str(payload.get("caption") or ""),
        hashtags=str(payload.get("hashtags") or "#fyp #viral"),
        ai_generated=bool(payload.get("ai_generated", False)),
        mutate_hash=bool(payload.get("mutate_hash", True)),
        dry_run=bool(payload.get("dry_run", False)),
        headless=bool(payload.get("headless", True)),
        wait_verify_sec=int(payload.get("wait_verify_sec", 60)),
        native_schedule_ts=int(payload["native_schedule_ts"]) if payload.get("native_schedule_ts") else None,
    )


@app.post("/api/ninesnier/tiktok/warmup")
def api_ninesnier_tiktok_warmup(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.warmup_tiktok_channel_sync(
        channel_id=int(payload.get("channel_id") or 0),
        config=dict(payload.get("config") or {}),
    )


@app.post("/api/ninesnier/tiktok/follow-target")
def api_ninesnier_tiktok_follow_target(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    raw_cfg = dict(payload.get("config") or {})
    watch = bool(payload.get("watch_before_follow", raw_cfg.get("watch_before_follow", False)))
    safe_cfg = {
        **raw_cfg,
        "single_target_only": True,
        "no_captcha_bypass": True,
        "like_video": False,
        "save_video": False,
        "comment_video": False,
        "comments": "",
        "headless": bool(payload.get("headless", raw_cfg.get("headless", True))),
        "watch_before_follow": watch,
        "watch_min_sec": 5,
        "watch_max_sec": 8,
    }
    return _wf.follow_tiktok_target_single_sync(
        channel_id=int(payload.get("channel_id") or 0),
        target_input=str(payload.get("target_username") or payload.get("target_input") or ""),
        config=safe_cfg,
    )


@app.get("/api/ninesnier/tiktok/follow-logs")
def api_ninesnier_tiktok_follow_logs(channel_id: int = 0, limit: int = 80):
    import ssmatool_win_features as _wf
    return {
        "ok": True,
        "logs": _wf.list_channel_follow_logs(
            channel_id=int(channel_id or 0),
            limit=int(limit or 80),
        ),
    }


@app.post("/api/ninesnier/tiktok/auto-relogin")
def api_ninesnier_tiktok_auto_relogin(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.auto_login_tiktok_with_otp_sync(
        channel_id=int(payload.get("channel_id") or 0),
        headless=bool(payload.get("headless", True)),
    )


@app.post("/api/ninesnier/tiktok/inspect-videos")
def api_ninesnier_inspect_videos(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.inspect_channel_videos_and_penalties(int(payload.get("channel_id") or 0))


@app.post("/api/ninesnier/tiktok/delete-video")
def api_ninesnier_delete_video(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.delete_channel_video_live(
        channel_id=int(payload.get("channel_id") or 0),
        video_id=str(payload.get("video_id") or ""),
    )


@app.post("/api/ninesnier/tiktok/clean-toxic-videos")
def api_ninesnier_clean_toxic_videos(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.clean_channel_toxic_videos_live(int(payload.get("channel_id") or 0))


@app.post("/api/ninesnier/tiktok/check-cover-duplicates")
def api_ninesnier_check_cover_duplicates(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.check_channel_cover_duplicates_live(int(payload.get("channel_id") or 0))


@app.post("/api/ninesnier/tiktok/video-privacy")
def api_ninesnier_video_privacy(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.change_channel_video_privacy_sync(
        channel_id=int(payload.get("channel_id") or 0),
        video_ids=[str(payload.get("video_id"))] if payload.get("video_id") else None,
        # visibility_type kiểu TikTok: 0=public, 1=private, 2=friends
        privacy_mode={0: "public", 1: "private", 2: "friends"}.get(int(payload.get("visibility_type") or 0), "private"),
    )


@app.get("/api/ninesnier/bkt/dashboard")
def api_ninesnier_bkt_dashboard():
    import ssmatool_win_features as _wf
    return {"ok": True, "data": _wf.get_comprehensive_bkt_dashboard_data()}


@app.post("/api/ninesnier/bkt/scan")
def api_ninesnier_bkt_scan(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    cids = [int(x) for x in (payload.get("channel_ids") or [])]
    if len(cids) > 1:
        cids = [cid for cid in cids if not _is_channel_scan_skipped(cid)]
        if not cids:
            raise HTTPException(409, "Không có kênh ngoài nhóm DIE và Thùng rác để quét")
        return _wf.fetch_channels_monetization_batch(cids)
    cid = cids[0] if cids else int(payload.get("channel_id") or 0)
    if _is_channel_trashed(cid):
        raise HTTPException(409, _TRASH_SCAN_DETAIL)
    return _wf.fetch_channel_monetization_live(cid)


@app.post("/api/ninesnier/bkt/auto-apply")
def api_ninesnier_bkt_auto_apply(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    cids = [int(x) for x in (payload.get("channel_ids") or [])]
    if len(cids) > 1:
        return _wf.auto_apply_bkt_batch_sync(cids, headless=bool(payload.get("headless", True)))
    cid = cids[0] if cids else int(payload.get("channel_id") or 0)
    return _wf.auto_apply_bkt_sync(cid, headless=bool(payload.get("headless", True)))


@app.post("/api/ninesnier/bkt/affiliate-showcase")
def api_ninesnier_bkt_affiliate_showcase(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.auto_accept_muc_and_affiliate_showcase_sync(
        channel_id=int(payload.get("channel_id") or 0),
        headless=bool(payload.get("headless", True)),
    )


@app.post("/api/ninesnier/bkt/update-tax-kyc")
def api_ninesnier_bkt_update_tax_kyc(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    cids = [int(x) for x in (payload.get("channel_ids") or [])]
    if cids:
        return _wf.batch_update_payout_tax_kyc_info(cids, dict(payload.get("info") or payload))
    return _wf.update_channel_payout_tax_kyc_info(
        int(payload.get("channel_id") or 0), dict(payload.get("info") or payload),
    )


@app.post("/api/ninesnier/bkt/appeal-guide")
def api_ninesnier_bkt_appeal_guide(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.generate_bkt_appeal_and_tax_guide(
        template_type=str(payload.get("template_type") or "appeal_video_unoriginal"),
        language=str(payload.get("lang") or "EN"),
        video_id=str(payload.get("video_id") or ""),
    )


@app.get("/api/ninesnier/staged/list")
def api_ninesnier_staged_list(limit: int = 500):
    import ssmatool_win_features as _wf
    return {"ok": True, "accounts": _wf.rust_load_staged_tiktok_fast()[:max(1, limit)]}


@app.post("/api/ninesnier/staged/approve")
def api_ninesnier_staged_approve(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    ids = [int(x) for x in (payload.get("ids") or [])]
    return {"ok": True, "approved": _wf.rust_approve_staged_tiktok(ids)}


@app.post("/api/ninesnier/staged/delete")
def api_ninesnier_staged_delete(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    ids = [int(x) for x in (payload.get("ids") or [])]
    return {"ok": True, "deleted": _wf.rust_delete_staged_tiktok(ids)}


@app.post("/api/ninesnier/staged/verify")
def api_ninesnier_staged_verify(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    ids = [int(x) for x in (payload.get("ids") or [])]
    return _wf.verify_staged_tiktok_accounts_exist(ids or None)


@app.post("/api/ninesnier/staged/unlink-due-phones")
def api_ninesnier_staged_unlink_due_phones(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.unlink_due_tiktok_phones_sync(serial=str(payload.get("serial") or ""))


@app.post("/api/ninesnier/plan/audit-schedule")
def api_ninesnier_plan_audit_schedule(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.audit_upload_schedule_and_pacing_sync(reslot_resting=bool(payload.get("apply_fixes", True)))


@app.post("/api/ninesnier/fleet/audit")
def api_ninesnier_fleet_audit(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.audit_fleet_297_channels_pool_and_score()


@app.post("/api/ninesnier/system/backup-restore")
def api_ninesnier_backup_restore(payload: dict = Body(default={})):
    import ssmatool_win_features as _wf
    return _wf.backup_and_restore_database(
        action=str(payload.get("action") or "backup"),
        custom_path=str(payload.get("custom_path") or ""),
    )


# --- Ninesnier v2.0.2 Endpoints (Studio, GetVideo Browser, Violations, Mail OAuth2, Logout) ---
@app.get("/api/ninesnier/studio/dirs")
def api_ninesnier_studio_get_dirs():
    return ninesnier_parity.studio_get_dirs()


@app.post("/api/ninesnier/studio/dirs")
def api_ninesnier_studio_set_dirs(payload: dict = Body(default={})):
    return ninesnier_parity.studio_set_dirs(
        src=payload.get("src"),
        out=payload.get("out"),
        params=payload.get("params"),
    )


@app.post("/api/ninesnier/studio/list-videos")
def api_ninesnier_studio_list_videos(payload: dict = Body(default={})):
    return {"ok": True, "entries": ninesnier_parity.studio_list_videos(str(payload.get("dir") or ""))}


@app.post("/api/ninesnier/studio/cut")
def api_ninesnier_studio_cut(payload: dict = Body(default={})):
    return ninesnier_parity.studio_cut_video(
        src_path=str(payload.get("src") or ""),
        points=[float(x) for x in (payload.get("points") or [])],
        keep_source=bool(payload.get("keepSource", True)),
        out_dir=str(payload.get("outDir") or ""),
    )


@app.post("/api/ninesnier/studio/run-mvu")
def api_ninesnier_studio_run_mvu(payload: dict = Body(default={})):
    return ninesnier_parity.studio_run_mvu_batch(
        paths_list=[str(x) for x in (payload.get("paths") or [])],
        out_dir=str(payload.get("outDir") or ""),
        params=dict(payload.get("params") or {}),
    )


@app.post("/api/ninesnier/studio/stop")
def api_ninesnier_studio_stop():
    return ninesnier_parity.studio_stop()


@app.post("/api/ninesnier/getvideo/list-videos")
def api_ninesnier_gv_list_videos(payload: dict = Body(default={})):
    return ninesnier_parity.gv_list_channel_videos(
        gv_id=str(payload.get("id") or ""),
        offset=int(payload.get("offset") or 0),
        limit=int(payload.get("limit") or 30),
        tab=str(payload.get("tab") or ""),
    )


@app.post("/api/ninesnier/getvideo/download-video")
def api_ninesnier_gv_download_video(payload: dict = Body(default={})):
    return ninesnier_parity.gv_download_single_video(
        gv_id=str(payload.get("id") or ""),
        video_id=str(payload.get("videoId") or ""),
        video_url=str(payload.get("url") or ""),
        title=str(payload.get("title") or ""),
    )


@app.post("/api/ninesnier/getvideo/download-batch")
def api_ninesnier_gv_download_batch(payload: dict = Body(default={})):
    return ninesnier_parity.gv_download_batch_videos(
        gv_id=str(payload.get("id") or ""),
        items=list(payload.get("items") or []),
    )


@app.post("/api/ninesnier/getvideo/cancel-video")
def api_ninesnier_gv_cancel_video(payload: dict = Body(default={})):
    return ninesnier_parity.gv_cancel_video_download(str(payload.get("videoId") or ""))


@app.post("/api/ninesnier/tiktok/moderation-penalties")
def api_ninesnier_moderation_penalties(payload: dict = Body(default={})):
    return ninesnier_parity.scan_account_moderation_penalties(int(payload.get("channel_id") or 0))


@app.post("/api/ninesnier/tiktok/violation-detail")
def api_ninesnier_violation_detail(payload: dict = Body(default={})):
    return ninesnier_parity.get_tiktok_violation_detail(
        channel_id=int(payload.get("channel_id") or payload.get("profileId") or 0),
        video_id=str(payload.get("video_id") or payload.get("videoId") or ""),
    )


@app.post("/api/ninesnier/tiktok/check-username")
def api_ninesnier_check_username(payload: dict = Body(default={})):
    return ninesnier_parity.check_tiktok_username_availability(
        unique_id=str(payload.get("uniqueId") or payload.get("unique_id") or ""),
        channel_id=int(payload.get("channel_id") or 0),
    )


@app.post("/api/ninesnier/mobile/read-mail-otp")
def api_ninesnier_read_mail_otp(payload: dict = Body(default={})):
    return ninesnier_parity.read_hotmail_graph_tiktok_otp(
        channel_id=int(payload.get("channel_id") or 0),
        refresh_token=str(payload.get("refresh_token") or ""),
        client_id=str(payload.get("client_id") or ""),
        raw_mail_line=str(payload.get("raw_mail_line") or ""),
    )


@app.post("/api/ninesnier/mobile/logout")
def api_ninesnier_mobile_logout(payload: dict = Body(default={})):
    return ninesnier_parity.mobile_logout_channel(
        channel_id=int(payload.get("channel_id") or 0),
        clear_device=bool(payload.get("clear_device", False)),
    )


@app.post("/api/ninesnier/profiles/web-logout")
def api_ninesnier_web_logout(payload: dict = Body(default={})):
    return ninesnier_parity.web_logout_channel(int(payload.get("channel_id") or payload.get("id") or 0))


@app.get("/api/ninesnier/notifications")
def api_ninesnier_notifications_list(limit: int = 100):
    return {"ok": True, "notifications": ninesnier_parity.notifications_list(limit=limit)}


@app.post("/api/ninesnier/notifications/clear")
def api_ninesnier_notifications_clear():
    return ninesnier_parity.notifications_clear()


@app.post("/api/ninesnier/tiktok/music-search")
def api_ninesnier_music_search(payload: dict = Body(default={})):
    return ninesnier_parity.search_tiktok_music(
        keyword=str(payload.get("keyword") or ""),
        channel_id=int(payload.get("channel_id") or payload.get("profileId") or 0),
        cursor=int(payload.get("cursor") or 0),
        count=int(payload.get("count") or 20),
    )


@app.get("/api/ninesnier/studio/music-config")
def api_ninesnier_get_music_config():
    return {"ok": True, **ninesnier_parity.get_studio_music_config()}


@app.post("/api/ninesnier/studio/music-config")
def api_ninesnier_save_music_config(payload: dict = Body(default={})):
    return ninesnier_parity.save_studio_music_config(payload)


@app.post("/api/ninesnier/schedule/validate")
def api_ninesnier_validate_schedule(payload: dict = Body(default={})):
    return ninesnier_parity.validate_tiktok_schedule_slot(
        schedule_ts=int(payload.get("schedule_ts") or 0),
        channel_id=int(payload.get("channel_id") or 0),
    )


@app.post("/api/ninesnier/profiles/batch-logout")
def api_ninesnier_batch_logout(payload: dict = Body(default={})):
    return ninesnier_parity.batch_session_logout_channels(
        channel_ids=list(payload.get("channel_ids") or []),
        mode=str(payload.get("mode") or "both"),
    )


@app.get("/api/db-sync/pull")
def api_db_sync_pull(request: Request):
    """Xuất bản sao trực tuyến (SQLite Online Backup) của `bkt_channels.db` trên VPS cho máy Windows / Mac kéo về."""
    tok = request.headers.get("X-TokMatrix-Sync-Token", "")
    expected = os.environ.get("TOKMATRIX_SYNC_TOKEN", "ssmatool-vps-sync-2026")
    if not hmac.compare_digest(tok.encode(), expected.encode()):
        raise HTTPException(status_code=403, detail="Invalid sync token")
    import sqlite3
    import tempfile
    from contextlib import closing
    from fastapi.responses import Response
    # Mỗi request 1 file riêng: pull chạy trong threadpool, dùng chung tên theo pid sẽ giẫm lên nhau.
    fd, tmp_name = tempfile.mkstemp(prefix="vps_pull_", suffix=".db")
    os.close(fd)
    tmp_f = Path(tmp_name)
    try:
        with closing(sqlite3.connect(str(DB_PATH), timeout=30)) as c_src, closing(sqlite3.connect(str(tmp_f), timeout=30)) as c_dst:
            c_src.backup(c_dst)
        raw = tmp_f.read_bytes()
        return Response(content=raw, media_type="application/octet-stream")
    finally:
        tmp_f.unlink(missing_ok=True)


@app.post("/api/db-sync/push")
async def api_db_sync_push(request: Request):
    """Nhận file `bkt_channels.db` từ máy Windows / Mac và gộp thông minh 2 chiều vào DB trung tâm trên VPS."""
    tok = request.headers.get("X-TokMatrix-Sync-Token", "")
    expected = os.environ.get("TOKMATRIX_SYNC_TOKEN", "ssmatool-vps-sync-2026")
    if not hmac.compare_digest(tok.encode(), expected.encode()):
        raise HTTPException(status_code=403, detail="Invalid sync token")
    cl = int(request.headers.get("content-length") or 0)
    max_sync_bytes = 100 * 1024 * 1024
    if cl > max_sync_bytes:
        raise HTTPException(status_code=413, detail="SQLite payload exceeds 100 MB limit")
    body = await request.body()
    if len(body) > max_sync_bytes:
        raise HTTPException(status_code=413, detail="SQLite payload exceeds 100 MB limit")
    if len(body) < 4096 or not body.startswith(b"SQLite format 3"):
        raise HTTPException(status_code=400, detail="Invalid SQLite payload")
    import tempfile
    import sync_vps_db
    fd, tmp_name = tempfile.mkstemp(prefix="vps_push_in_", suffix=".db")
    os.close(fd)
    tmp_f = Path(tmp_name)
    try:
        tmp_f.write_bytes(body)
        # Gộp SQLite là việc chặn lâu → chạy ngoài event loop để web không treo.
        st = await asyncio.to_thread(sync_vps_db.merge_sqlite_dbs, DB_PATH, tmp_f)
        return {"ok": True, "merged": st}
    finally:
        tmp_f.unlink(missing_ok=True)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("TOKMATRIX_PORT", "8080")))
