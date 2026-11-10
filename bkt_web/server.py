import os
import sys
import hmac
import ipaddress
import secrets
import socket
import threading
import urllib.parse
from contextlib import asynccontextmanager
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
from fastapi.responses import JSONResponse, FileResponse, RedirectResponse, HTMLResponse, Response
from pydantic import BaseModel, Field, ConfigDict
from curl_cffi import requests
from playwright.async_api import async_playwright

try:
    from bkt_web.db_utils import connect_db, configure_database
    from bkt_web.security import SecretStore, harden_file_permissions, safe_child, validate_slug
    from bkt_web import key_vault
    from bkt_web import vpn_manager, profile_factory
    from bkt_web.nuoinick_routes import nn_router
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
    from bkt_web.autopilot_routes import router as autopilot_router
    from bkt_web.flow_routes import router as flow_router
    from bkt_web.story_remake_routes import router as story_remake_router
    from bkt_web import multi_downloader
    from bkt_web import dola_routes
    from bkt_web import dola_admin_proxy
    from bkt_web.muse_film_routes import router as muse_film_router
    from bkt_web.muse_remake_routes import router as muse_remake_router
    from bkt_web.pov_routes import router as pov_router
    from bkt_web.zero_view import router as zero_view_router
    from bkt_web import tiktok_metadata
    from bkt_web import tiktok_guest
    from bkt_web.autopilot import init_autopilot_db, start_autopilot, stop_autopilot
    from bkt_web.remake_routes import remake_router, start_remake_queue_worker, stop_remake_queue_worker
except ImportError:
    from db_utils import connect_db, configure_database
    from security import SecretStore, harden_file_permissions, safe_child, validate_slug
    import key_vault


    from nuoinick_routes import nn_router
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
    from autopilot_routes import router as autopilot_router
    from flow_routes import router as flow_router
    from story_remake_routes import router as story_remake_router
    import multi_downloader
    import dola_routes
    import dola_admin_proxy
    from muse_film_routes import router as muse_film_router
    from muse_remake_routes import router as muse_remake_router
    from pov_routes import router as pov_router
    from zero_view import router as zero_view_router
    import tiktok_metadata
    import tiktok_guest
    from autopilot import init_autopilot_db, start_autopilot, stop_autopilot
    from remake_routes import remake_router, start_remake_queue_worker, stop_remake_queue_worker

CHROME_EXEC_PATH = os.environ.get(
    "TOKMATRIX_CHROME_PATH",
    getattr(vpn_manager, "CHROME_EXEC_PATH", "/usr/bin/google-chrome"),
)

# Paths (định nghĩa trong paths.py; giữ tên cũ ở đây cho mã và test đang dùng server.X)
try:
    from bkt_web import paths
    from bkt_web import account_pacing
except ImportError:
    import paths
    import account_pacing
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


app.include_router(nn_router, prefix="/api/nn", tags=["nuoinick"])

# Chỉ nhánh /v1 và /v3 của nn_router mới cần nằm thẳng dưới /api để giả lập API
# cục bộ của GPM/OMO. Mount cả router ở đây sẽ nuốt mất /api/settings,
# /api/vpn/stats và /api/vpn/catalog/{country} của chính ứng dụng này.
GPM_COMPAT_PREFIXES = ("/v1/", "/v2/", "/v3/")
gpm_compat_router = APIRouter()
gpm_compat_router.routes.extend(
    route for route in nn_router.routes
    if getattr(route, "path", "").startswith(GPM_COMPAT_PREFIXES)
)
app.include_router(gpm_compat_router, prefix="/api", tags=["ssmatool_local_api"])
app.include_router(image_router)
app.include_router(compare_native_router)
app.include_router(remake_router)
app.include_router(matrix_router)
app.include_router(script_router)
app.include_router(autopilot_router)
app.include_router(flow_router)
app.include_router(story_remake_router)
app.include_router(dola_routes.router)
app.include_router(dola_admin_proxy.router)
app.include_router(muse_film_router)
app.include_router(muse_remake_router)
app.include_router(pov_router)
app.include_router(zero_view_router)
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
    is_local_api = (
        path.startswith("/api/v1/") or 
        path.startswith("/api/v2/") or 
        path.startswith("/api/v3/") or 
        path.startswith("/api/nn/v1/") or
        path.startswith("/api/gpm/") or
        path.startswith("/api/ai-images/") or
        path.startswith("/api/remake/")
    ) and client_host in {"127.0.0.1", "::1", "localhost", "testclient"}
    is_studio_public = path.startswith("/videos/")
    # Những đường dẫn ai cũng vào được: trang đăng nhập, tài nguyên tĩnh của nó,
    # và API nội bộ gọi từ chính máy chủ.
    is_login_path = path in {"/login", "/api/auth/login", "/favicon.ico"} or path.startswith("/static/")
    is_public_bootstrap = is_login_path or is_local_api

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


CHANNEL_CHECK_UPDATE_SQL = """
    UPDATE channels SET
        status=CASE WHEN status='THÙNG RÁC' THEN status ELSE ? END,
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
                video_count=MAX(video_count, ?),
                like_count=MAX(like_count, ?)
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
            if effective_status in ("LỖI MẠNG", "LỖI VPN") and cur_st in ("BKT", "CHƯA BKT"):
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
    if res.get("status") in ("BKT", "CHƯA BKT"):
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
        if not vpn_manager.tunnel_reaches(tunnel["socks_port"], timeout=4):
            tunnel = vpn_manager.start_verified_wireguard_proxy(ch_id, conf, tunnels=3)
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
                    st = p_ud.get("stats", {}) or p_ud.get("statsV2", {})
                    u_info = p_ud.get("user", {})
                    if u_info.get("nickname"):
                        res["nickname"] = u_info["nickname"]
                    res["video_count"] = int(st.get("videoCount", 0))
                    res["follower_count"] = int(st.get("followerCount", 0))
                    res["like_count"] = int(st.get("heartCount", st.get("heart", 0)))
                    res["profile_ok"] = bool(st)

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
    cursor.execute("""
        SELECT id, note, status, earned, balance, currency, rpm, country, kyc, username, nickname, last_checked,
               video_count, follower_count, like_count, view_count, vpn_config, vpn_location, profile_dir,
               publisher, COALESCE(original_country, country) as original_country,
               COALESCE(session_state,''), COALESCE(session_checked_at,0)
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
            from bkt_web import account_pacing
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
            "has_cookie": True,
        }
        channels.append(ch)
        total_earned += ch["earned"]
        total_balance += ch["balance"]
        total_followers += ch["follower_count"]
        total_videos += ch["video_count"]
        total_likes += ch["like_count"]
        total_views += ch["view_count"]
        if ch["status"] == "BKT":
            total_bkt += 1
            if ch["rpm"] > 0:
                total_rpm += ch["rpm"]
                bkt_count_for_rpm += 1

    avg_rpm = round(total_rpm / bkt_count_for_rpm, 2) if bkt_count_for_rpm > 0 else 0.0

    payload = {
        "channels": channels,
        "stats": {
            "total_accounts": len(channels),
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
    cursor.execute("SELECT id, cookie, note, country, nord_host, username, COALESCE(vpn_config, '') FROM channels")
    rows = cursor.fetchall()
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
            for r in group_rows:
                vc = (r[6] if len(r) > 6 else "") or ""
                if vc.startswith("NordLive/"):
                    group_vpn_conf = vc
                    break
                if vc and not group_vpn_conf:
                    group_vpn_conf = vc
            if group_rows:
                leader = group_rows[0]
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
                c_conn = connect_db(DB_PATH)
                apply_check_result(c_conn, ch_id, res)
                c_conn.commit()
                c_conn.close()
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

@app.post("/api/channels/check-single/{ch_id}")
def check_single_channel(ch_id: int):
    conn = connect_db(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT cookie, note, country, nord_host, username FROM channels WHERE id=?", (ch_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Kênh không tồn tại")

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
    v_id = str(video_item.get("id") or video_item.get("video_id") or "")
    desc = video_item.get("desc") or ""
    create_time = int(video_item.get("createTime") or video_item.get("create_time") or time.time())
    
    v_obj = video_item.get("video", {})
    duration = int(v_obj.get("duration") or video_item.get("duration") or 0)
    cover_url = v_obj.get("cover") or v_obj.get("originCover") or video_item.get("cover_url") or ""
    
    st = video_item.get("stats", {}) or video_item.get("statsV2", {})
    view_count = int(st.get("playCount") or video_item.get("view_count") or 0)
    like_count = int(st.get("diggCount") or video_item.get("like_count") or 0)
    comment_count = int(st.get("commentCount") or video_item.get("comment_count") or 0)
    share_count = int(st.get("shareCount") or video_item.get("share_count") or 0)
    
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
    is_review = 1 if video_item.get("isReviewing") in (True, 1) else 0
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

async def fetch_tiktok_videos_real(username: str, cookie_str: str, max_wait: float = 45.0, socks_port: Optional[int] = None, channel_id: Optional[int] = None) -> tuple[list, bool, str]:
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
    response_captured = False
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
                nonlocal response_captured
                if "api/post/item_list" in response.url:
                    try:
                        body = await response.body()
                        seen_item_list.append((response.status, len(body)))
                        data = json.loads(body) if body else {}
                        if "itemList" in data:
                            response_captured = True
                            for item in data["itemList"]:
                                author_uid = (item.get("author", {}).get("uniqueId") or "").lower()
                                if not author_uid or author_uid == username.lower():
                                    videos.append(item)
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
            except Exception as e:
                nav_error = str(e)
                print(f"[Playwright] Notice navigating @{username}: {e}")
    except profile_session.ProfileBusy:
        return [], False, "Chrome profile của kênh đang mở — bỏ qua lần quét này"
    except Exception as e:
        nav_error = str(e)
        print(f"[Playwright] Error fetching videos for @{username}: {e}")

    if response_captured:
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

def store_channel_videos(cursor, ch_id: int, found_videos: List[dict], replace: bool) -> None:
    """Lưu video đã chẩn đoán vào channel_videos và cập nhật tổng của kênh."""
    if replace:
        cursor.execute("DELETE FROM channel_videos WHERE channel_id=?", (ch_id,))

    # Save authentic videos to SQLite
    total_views = 0
    total_likes = 0
    for v in found_videos:
        total_views += v["view_count"]
        total_likes += v["like_count"]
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
                category_type=excluded.category_type,
                diversification_id=excluded.diversification_id,
                meta_action=excluded.meta_action,
                penalty_context=excluded.penalty_context
        """, (
            ch_id, v["video_id"], v["desc"], v["cover_url"], v["duration"], v["create_time"],
            v["view_count"], v["like_count"], v["comment_count"], v["share_count"],
            v["is_original"], v["is_prohibited"], v["is_reviewing"], v["shadowban_status"],
            v["country"], v["video_url"], v.get("category_type"), v.get("diversification_id"),
            v.get("meta_action") or "", json.dumps(v.get("penalty_context") or {}, ensure_ascii=False)
        ))

    if found_videos:
        cursor.execute(
            """UPDATE channels SET
                view_count=?,
                video_count=MAX(video_count, ?),
                like_count=MAX(like_count, ?)
            WHERE id=?""",
            (total_views, len(found_videos), total_likes, ch_id),
        )


async def fetch_channel_videos_authentic(ch_id: int, force_refresh: bool = False, local_only: bool = False) -> List[dict]:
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

    found_videos = []
    fetch_succeeded = False
    fetch_reason = "Kênh chưa có username để tra cứu"
    if clean_username:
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

    store_channel_videos(cursor, ch_id, found_videos, replace=force_refresh)
    conn.commit()
    conn.close()
    return found_videos

@app.get("/api/channels/{ch_id}/videos")
async def get_channel_videos(ch_id: int, refresh: bool = False):
    conn = connect_db(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, note, status, earned, balance, currency, rpm, country, kyc, username, nickname,
               video_count, follower_count, like_count, view_count, COALESCE(last_checked, 0)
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
    }

    videos = await fetch_channel_videos_authentic(ch_id, force_refresh=refresh, local_only=not refresh)

    total_vids = len(videos)
    orig_count = sum(1 for v in videos if v["is_original"] == 1)
    dup_count = total_vids - orig_count
    orig_rate = round((orig_count / total_vids) * 100, 1) if total_vids > 0 else 100.0
    fyp_eligible = sum(1 for v in videos if v["shadowban_status"] == "NORMAL")
    shadow_or_flop = sum(1 for v in videos if v["shadowban_status"] in ("FLOP_0VIEW", "UNORIGINAL_RESTRICTED", "BANNED", "LOW_REACH"))
    v_views = sum(v["view_count"] for v in videos)
    v_likes = sum(v["like_count"] for v in videos)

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
}


def _video_scan_worker(rows) -> None:
    """Quét video thật của từng kênh (cookie + VPN riêng của kênh), như nút quét video của một kênh."""
    def one(row):
        ch_id, username = row
        with VIDEO_SCAN_LOCK:
            video_scan_status["current"] = f"#{ch_id} @{username}"
        try:
            count, ok, err = len(asyncio.run(fetch_channel_videos_authentic(ch_id, force_refresh=True))), True, ""
        except HTTPException as exc:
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
        with VIDEO_SCAN_LOCK:
            video_scan_status["running"] = False
            video_scan_status["current"] = "Hoàn tất"
            video_scan_status["finished_at"] = int(time.time())


@app.post("/api/channels/scan-videos-all")
def scan_all_channel_videos(background_tasks: BackgroundTasks, skip_cached: bool = False):
    """Quét video mọi kênh còn sống, chạy nền. skip_cached=True bỏ qua kênh đã có video trong channel_videos."""
    conn = connect_db(DB_PATH)
    try:
        rows = conn.execute(
            "SELECT id, COALESCE(username,'') FROM channels "
            "WHERE COALESCE(status,'') NOT IN ('THÙNG RÁC','DIE') ORDER BY id"
        ).fetchall()
        if skip_cached:
            cached = {r[0] for r in conn.execute("SELECT DISTINCT channel_id FROM channel_videos").fetchall()}
            rows = [r for r in rows if r[0] not in cached]
    finally:
        conn.close()
    with VIDEO_SCAN_LOCK:
        if video_scan_status["running"]:
            return {"message": "Đang quét video, vui lòng chờ...", **video_scan_status}
        video_scan_status.update(running=True, total=len(rows), done=0, updated=0, failed=0, videos=0,
                                 current="", errors=[], started_at=int(time.time()), finished_at=0)
    background_tasks.add_task(_video_scan_worker, rows)
    return {"message": f"Bắt đầu quét video {len(rows)} kênh (cookie + VPN của từng kênh)", "total": len(rows)}


@app.get("/api/channels/scan-videos-all/status")
def scan_all_channel_videos_status():
    with VIDEO_SCAN_LOCK:
        return dict(video_scan_status)


@app.post("/api/channels/{ch_id}/scan-videos")
async def scan_channel_videos_endpoint(ch_id: int):
    videos = await fetch_channel_videos_authentic(ch_id, force_refresh=True)
    try:
        account_pacing.export_health_snapshot()
    except Exception:
        pass
    return {"message": f"Đã quét và cập nhật thành công {len(videos)} video thật từ TikTok!", "count": len(videos)}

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

    videos.extend(dola_routes.library_videos())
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

@app.get("/api/upload/tasks")
def list_upload_tasks():
    conn = connect_db(DB_PATH)
    c = conn.cursor()
    c.execute("""
        SELECT u.id, u.channel_id, u.video_path, u.caption, u.hashtags, u.schedule_time, u.status, u.result_url, u.error_message, u.created_at, u.uploaded_at,
               u.attempt_count, u.next_retry_at, u.started_at,
               c.username, c.note, c.country,
               COALESCE(u.ai_generated, 1), COALESCE(u.video_slug, ''), COALESCE(u.clicked_post_at, 0),
               COALESCE(u.verify_note, ''), COALESCE(u.published_video_id, ''), COALESCE(u.publish_mode, '')
        FROM upload_tasks u
        LEFT JOIN channels c ON u.channel_id = c.id
        ORDER BY u.created_at DESC
    """)
    rows = c.fetchall()
    conn.close()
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
    channel_exists = conn.execute("SELECT 1 FROM channels WHERE id=?", (req.channel_id,)).fetchone()
    if not channel_exists:
        conn.close()
        raise HTTPException(status_code=404, detail="Kênh không tồn tại")

    task_id = req.task_id
    if task_id:
        task = conn.execute(
            "SELECT channel_id, video_path, status FROM upload_tasks WHERE id=?",
            (task_id,),
        ).fetchone()
        if not task or task[0] != req.channel_id or Path(task[1]).resolve() != video_path:
            conn.close()
            raise HTTPException(status_code=400, detail="Tác vụ đăng không khớp kênh hoặc video")
    else:
        task_id = upload_tasks.insert(conn, req.channel_id, str(video_path), req.caption, req.hashtags, int(time.time()),
                                      ai_generated=req.ai_generated, video_slug=req.video_slug or "")
    conn.commit()
    conn.close()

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

    conn = connect_db(DB_PATH)
    conn.execute(
        "UPDATE upload_tasks SET status='UPLOADING', started_at=?, attempt_count=attempt_count+1 WHERE id=?",
        (int(time.time()), task_id),
    )
    conn.commit()
    conn.close()
    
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
            if res.get("success"):
                log_callback("🎉 Hoàn tất phiên đăng video lên TikTok thành công! Bắt đầu hậu kiểm 60s...", "success")
                try:
                    import ssmatool_win_features as _wf_v2
                    pub_vid_id = str(res.get("video_id") or "").strip()
                    if not pub_vid_id:
                        r_url = str(res.get("result_url") or res.get("video_url") or "").rstrip("/")
                        if "/video/" in r_url:
                            pub_vid_id = r_url.split("/video/")[-1].split("?")[0].strip()
                    await asyncio.to_thread(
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
                except Exception as _ver_err:
                    log_callback(f"Cảnh báo hậu kiểm 1 phút: {_ver_err}", "warning")
            else:
                log_callback(f"❌ Kết thúc có lỗi: {res.get('error')}", "error")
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


def _execute_single_upload_task(task, active_channels: set, active_lock: threading.Lock):
    from bkt_web.tiktok_publisher import publish_tiktok_video
    task_id, channel_id, video_path, caption, hashtags, previous_attempts, ai_generated = task[:7]
    schedule_time = int(task[7] or 0) if len(task) > 7 else 0
    native_sched_ts = schedule_time if schedule_time > int(time.time()) + 1200 else None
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

        mutated_sched_path = ""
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
                    _wf_v2.post_upload_wait_1min_verify_and_act(
                        channel_id=int(channel_id),
                        video_path=video_path,
                        caption=caption,
                        hashtags=hashtags,
                        published_video_id=pub_vid_id,
                        wait_seconds=60,
                        ai_generated=bool(ai_generated),
                        headless=True,
                        reupload_attempt=0,
                        log_cb=lambda m: scheduler_log(m, "info"),
                    )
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

    try:
        import ssmatool_win_features as _wf
        _wf.auto_reup_channel_to_accounts_sync(
            source_channel_url="[AUTO_BY_ASSIGNED]",
            target_channel_ids=[int(channel_id)],
            # 1 bài mỗi lượt để chia đều cho mọi acc (4 bài/lượt dồn 3–5 bài vào ~30 acc/ngày, 96 acc chưa từng có bài).
            videos_per_channel=max(1, int(os.environ.get("TOKMATRIX_REUP_FEED_VIDEOS", "1") or 1)),
            edit_preset="keep_content_antidup",
            run_warmup=True,
            warmup_videos=3,
            publish_first_immediately=True,
            headless=True,
            log_cb=_tab_log,
        )
    except Exception as exc:
        print(f"[PostSoakFeed #{channel_id}] error: {exc}")
    finally:
        try:
            conn = connect_db(DB_PATH)
            made = conn.execute("SELECT COUNT(*) FROM upload_tasks WHERE channel_id=? AND COALESCE(created_at, 0) >= ?",
                                (int(channel_id), started)).fetchone()[0]
            conn.close()
            if not made:
                _POST_SOAK_FEED_COOLDOWN[int(channel_id)] = time.time() + POST_SOAK_FEED_COOLDOWN_SECONDS
                print(f"[PostSoakFeed #{channel_id}] không tạo được bài nào — nghỉ {POST_SOAK_FEED_COOLDOWN_SECONDS // 3600}h")
        except Exception as exc:
            print(f"[PostSoakFeed #{channel_id}] không kiểm tra được kết quả: {exc}")
        with active_lock:
            active_channels.discard(int(channel_id))
            _POST_SOAK_FEED_INFLIGHT.discard(int(channel_id))


def _pick_post_soak_feed_channel(conn, now: int, active_channels: set, active_lock: threading.Lock) -> int:
    """Kênh reup kế tiếp: kênh lâu nhất chưa có bài (chưa từng có thì trước), để mọi acc lần lượt có bài.

    Trước đây xếp KR trước rồi id giảm dần và lấy kênh hợp lệ đầu tiên: acc id cao luôn được chọn, 96 acc (88 DE) chưa từng có bài.
    """
    ch_rows = conn.execute(
        """
        SELECT c.id, COALESCE(c.raise_config, '')
        FROM channels c
        WHERE UPPER(COALESCE(c.status, '')) NOT LIKE '%DIE%'
          AND UPPER(COALESCE(c.status, '')) NOT LIKE '%SUSPEND%'
          AND UPPER(COALESCE(c.status, '')) NOT LIKE '%LOCK%'
          AND COALESCE(c.status, '') != 'THÙNG RÁC'
          AND COALESCE(c.raise_config, '') LIKE '%keep_content_antidup%'
          AND NOT EXISTS (
              SELECT 1 FROM upload_tasks u
              WHERE u.channel_id = c.id
                AND (u.status IN ('QUEUED', 'PENDING', 'UPLOADING') OR COALESCE(u.created_at, 0) > ? - 64800)
          )
        ORDER BY COALESCE((SELECT MAX(COALESCE(u2.created_at, 0)) FROM upload_tasks u2 WHERE u2.channel_id = c.id), 0), c.id
        LIMIT 25
        """,
        (now,),
    ).fetchall()
    for cid_cand, rcfg_str in ch_rows:
        cid_i = int(cid_cand)
        with active_lock:
            if cid_i in active_channels or cid_i in _POST_SOAK_FEED_INFLIGHT:
                continue
        if _POST_SOAK_FEED_COOLDOWN.get(cid_i, 0) > now:
            continue
        if account_pacing.rest_until(cid_i, conn, now) > now:
            continue
        try:
            rc_o = json.loads(rcfg_str) if rcfg_str.strip().startswith("{") else {}
        except Exception:
            rc_o = {}
        if not (rc_o.get("yt_url") or rc_o.get("source_channel")):
            continue
        return cid_i
    return 0


def run_upload_scheduler():
    """Durable multi-worker headless scheduler backed by the upload_tasks table."""
    from concurrent.futures import ThreadPoolExecutor

    max_workers = max(1, int(os.environ.get("TOKMATRIX_UPLOAD_WORKERS", "2") or 2))
    active_channels: set = set()
    active_lock = threading.Lock()
    pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="upload-worker")
    last_post_soak_scan = 0

    while not SCHEDULER_STOP.wait(2):
        if upload_hold_active():
            continue
        with active_lock:
            free_slots = max_workers - len(active_channels)
        if free_slots <= 0:
            continue
        if not UPLOAD_LOCK.acquire(blocking=False):
            continue
        picked_tasks = []
        feed_cid = 0
        conn = None
        try:
            now = int(time.time())
            conn = connect_db(DB_PATH)
            conn.execute("BEGIN IMMEDIATE")
            candidates = conn.execute(
                """
                SELECT id, channel_id, video_path, caption, hashtags, attempt_count, COALESCE(ai_generated, 1), COALESCE(schedule_time, 0)
                FROM upload_tasks
                WHERE status IN ('QUEUED','PENDING')
                  AND COALESCE(clicked_post_at, 0) = 0
                  AND (next_retry_at IS NULL OR next_retry_at <= ?)
                  AND attempt_count < 3
                  AND NOT EXISTS (
                      SELECT 1 FROM channels c WHERE c.id = upload_tasks.channel_id
                        AND (COALESCE(c.status, '') = 'THÙNG RÁC' OR UPPER(COALESCE(c.status, '')) LIKE '%DIE%')
                  )
                ORDER BY schedule_time, id
                LIMIT 100
                """,
                (now,),
            ).fetchall()
            for cand in candidates:
                if len(picked_tasks) >= free_slots:
                    break
                cid = cand[1]
                vp_cand = str(cand[2] or "")
                if not vp_cand or not os.path.isfile(vp_cand):
                    conn.execute(
                        "UPDATE upload_tasks SET status='ERROR', error_message='Không tìm thấy file video trên máy' WHERE id=? AND status IN ('QUEUED','PENDING')",
                        (cand[0],),
                    )
                    continue
                with active_lock:
                    if cid in active_channels:
                        continue
                rest_ts = account_pacing.rest_until(cid, conn, now)
                if rest_ts > now:
                    conn.execute(
                        "UPDATE upload_tasks SET next_retry_at=? WHERE id=? AND status IN ('QUEUED','PENDING')",
                        (int(rest_ts), cand[0]),
                    )
                    continue
                sched_cand = int(cand[7] or 0)
                if sched_cand <= now + 1200:
                    allowed = account_pacing.next_allowed(cid, conn, now)
                    if allowed > now:
                        conn.execute("UPDATE upload_tasks SET next_retry_at=? WHERE id=? AND status IN ('QUEUED','PENDING')",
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
            if len(picked_tasks) < free_slots and (now - last_post_soak_scan) >= 120:
                last_post_soak_scan = now
                feed_cid = _pick_post_soak_feed_channel(conn, now, active_channels, active_lock)
                if feed_cid:
                    with active_lock:
                        active_channels.add(feed_cid)
                        _POST_SOAK_FEED_INFLIGHT.add(feed_cid)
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
                if feed_cid:
                    active_channels.discard(feed_cid)
                    _POST_SOAK_FEED_INFLIGHT.discard(feed_cid)
            picked_tasks = []
            feed_cid = 0
        finally:
            try:
                conn.close()
            except Exception:
                pass
            UPLOAD_LOCK.release()

        for t_item in picked_tasks:
            pool.submit(_execute_single_upload_task, t_item, active_channels, active_lock)
        if feed_cid > 0:
            pool.submit(_execute_post_soak_antidup_feed, feed_cid, active_channels, active_lock)

def app_startup():
    global SCHEDULER_THREAD, VERIFIER_THREAD, PROFILE_MAINT_THREAD
    conn = connect_db(DB_PATH)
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
    init_autopilot_db()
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
    start_autopilot()
    notify.start()
    start_image_autoassign()
    dola_routes.start_worker()

def app_shutdown():
    global SCHEDULER_THREAD, VERIFIER_THREAD
    CHANNEL_RESCAN_STOP.set()
    stop_image_queue_worker()
    script_bridge_worker.stop()
    stop_remake_queue_worker()
    stop_autopilot(timeout=15)
    notify.stop()
    stop_image_autoassign()
    dola_routes.stop_worker()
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
    return ninesnier_parity.scan_tiktok_channel_shadowban_and_penalties(
        channel_id=int(payload.get("channel_id") or 0),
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
    return ninesnier_parity.save_cs_settings(**payload)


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
    return _wf.auto_reup_channel_to_accounts_sync(
        source_channel_url=str(payload.get("source_channel_url") or ""),
        target_channel_ids=[int(x) for x in (payload.get("target_channel_ids") or [])],
        videos_per_channel=int(payload.get("videos_per_channel") or 6),
        min_duration_sec=int(payload.get("min_duration_sec") or 61),
        anti_reup_mutate=bool(payload.get("anti_dup_edit", True)),
        stagger_hours=float(payload.get("schedule_interval_hours") or 4.0),
        headless=bool(payload.get("headless", True)),
        one_source_per_channel=bool(payload.get("one_source_per_channel", True)),
        edit_preset=str(payload.get("edit_preset") or "keep_content_antidup"),
        schedule_on_tiktok=bool(payload.get("schedule_on_tiktok", True)),
    )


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
                "SELECT DISTINCT channel_id FROM upload_tasks WHERE status='SUCCESS' AND COALESCE(uploaded_at, started_at, 0) >= ?",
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
    return _wf.follow_tiktok_target_single_sync(
        channel_id=int(payload.get("channel_id") or 0),
        target_input=str(payload.get("target_username") or payload.get("target_input") or ""),
        config=dict(payload.get("config") or {}),
    )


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
        return _wf.fetch_channels_monetization_batch(cids)
    cid = cids[0] if cids else int(payload.get("channel_id") or 0)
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
    body = await request.body()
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
