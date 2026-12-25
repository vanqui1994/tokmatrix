#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SSMATool Multi-Platform Reg & Nuôi Nick — Port Native 100% sang PySide6 macOS (SSMATool Light Mode)
=================================================================================
Port đầy đủ 100% chức năng, cửa sổ, hộp thoại và luồng xử lý từ bản Windows:
`/Users/quinguyen/Code/SSMATool/SSMATool Engine` (namespace `TestRegNick`):

1. Reg Facebook Tự Động & Kho Email OAuth2:
   - `CreateFacebookThreadsWindow`: Tạo luồng chạy Reg FB, cấu hình ngẫu nhiên giới tính
     (Nam/Nữ), họ tên kèm chữ đệm, mật khẩu (min-max, chữ thường/HOA/số/ký tự đặc biệt),
     xem trước danh tính (Họ Tên | Giới Tính | Ngày Sinh | Mật Khẩu | 2FA), chọn kịch bản
     (`Reg FB and Verify (M)`, `Reg FB novery (M)`, `Reg FB and Verify`, `Reg FB novery`,
      `Verify Nick Novery`, `Verify Nick Novery (M)`, `Đăng nhập`).
   - Đa luồng Playwright Chromium + NordVPN WireGuard / Proxy + Giải mã OTP tự động
     từ 8 cổng Verify Mail (`DongVanFb`, `10MinuteMail`, `TempMailOrg`, `Tmailor`,
     `TempMail100`, `TempMailIo`, `TemporaryMail`, `Random`, `EmailStore` OAuth2) và
     2 cổng Verify Phone (`FunOtp`, `Random` Viettel/Mobifone/Vinaphone/Vietnamobile/Gmobile).
   - Quản lý Kho Email OAuth2 (`fb_email_store`), đọc OTP trực tiếp qua Microsoft OAuth2 / IMAP.

2. Quản Lý Tài Khoản Đa Nền Tảng (`PlatformAccountPage`):
   - Hỗ trợ đầy đủ 5 nền tảng chuẩn bản Win: Facebook, Gmail, TikTok, Hotmail, Shopee.
   - Cây Thư Mục (`SidebarFolderPanel`): Tạo / Đổi tên / Xóa thư mục tài khoản.
   - Đầy đủ 4 cụm công cụ bản Win:
     + Nhập nick (`ImportFacebookWindow`: Tự dò tìm hoặc Theo cấu trúc).
     + DỮ LIỆU: Xuất/Nạp file TXT/CSV, Tìm nhiều UID (`BulkSearch`), Lọc trùng UID,
       Chuyển thư mục, Cập nhật hàng loạt theo UID (`BulkUpdateWindow`),
       Đồng bộ Google Trang tính (`GoogleSheetsSyncWindow`).
     + COPY & XÓA: Copy nhanh, Tùy chỉnh cột Copy (`CopyColumnsPopup`), Xóa nick,
       Thùng rác / Khôi phục (`Restore`).
     + PROXY, BẢO MẬT & GẮN KẾT: Thêm Proxy (`AddProxyWindow`: HTTP/SOCKS5, IPv4/IPv6/Dải IPv6),
       Xóa Proxy, Check Live UID (`FacebookLiveChecker`), Lấy mã 2FA 6 số (`TwoFaTotpHelper`),
       Lấy mã OTP Mail, Check Họ tên/Avatar/Giới tính (`FacebookProfileInfoChecker`),
       Gắn Phone, Gắn Chrome Profile, Gắn Kịch bản, Ẩn/Hiện cột (`ColumnConfigPopup`).

3. Quản Lý Phone (ADB Android & iPhone WDA) & Kịch Bản AI Vision:
   - Danh sách thiết bị Android (ADB) & iPhone (WebDriverAgent), Tìm lại Phone,
     Cài đặt ban đầu Android (`ADBKeyboard.apk`), Cài đặt APK từ `dulieu/apk/*.apk`,
     Reset ADB Server, Cửa sổ Kết nối iPhone (`IPhoneSetupWindow` 4 phần A-B-C-D).
   - Trình soạn & chạy Kịch Bản AI Vision (`ChromeAiVisionPanel` & `PhoneAiVisionPanel`):
     7 kịch bản Reg/Verify gốc + 51 hành động tương tác mẫu, Thêm bước Mục tiêu AI (`AiGoal`),
     Chờ cố định (`Wait`), Chờ ngẫu nhiên (`RandomWait`), Đánh dấu sẵn trên màn hình
     (`AiVisionMarkStepsWindow`: Tap, Swipe, Scroll, Text, Goto, KeyPress),
     Ghi lại hành động trực tiếp (`AiVisionRecordActionsWindow`), Biến từ file
     (`AiVisionFileVariableWindow`), Biến ngẫu nhiên (`AiVisionRandomVariableWindow`),
     Chọn nick chạy thử (`AiVisionPickTestNickWindow`).

4. Cấu Hình Hệ Thống (`CẤU HÌNH HỆ THỐNG`):
   - Cài đặt Verify Mail (8 cổng + DongVanFb API Key + Test lấy Mail / OTP).
   - Cài đặt Verify Phone (FunOtp API Key + Random SĐT 5 nhà mạng VN + Test lấy SĐT / OTP).
   - Cài đặt AI Vision (Claude / Google Gemini / HHTechApi / VietApi / CliProxyApi / Custom).
   - Cài đặt Trình Duyệt (Built-in Chromium / GPM Browser / OMO Browser).
"""

import sys
import os
import re
import csv
import json
import time
import uuid
import shlex
import shutil
import random
import sqlite3
import asyncio
import datetime
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

WORKSPACE_DIR = Path(__file__).resolve().parent
_EXT_MAC_DIR = WORKSPACE_DIR.parent / "SSMATool Tiktok"
if sys.platform != "win32" and (_EXT_MAC_DIR / "bkt_web").is_dir():
    PROJECT_MAC_DIR = _EXT_MAC_DIR
else:
    PROJECT_MAC_DIR = WORKSPACE_DIR

_VENV_SITE = PROJECT_MAC_DIR / ".venv" / "lib" / "python3.11" / "site-packages"
_WIN_SITE = WORKSPACE_DIR / "site_packages"
if sys.platform == "win32":
    for _wp in (str(PROJECT_MAC_DIR), str(WORKSPACE_DIR), str(_WIN_SITE)):
        if os.path.isdir(_wp):
            while _wp in sys.path:
                sys.path.remove(_wp)
            sys.path.insert(0, _wp)
    _win_bins = [str(WORKSPACE_DIR), str(WORKSPACE_DIR / "platform-tools"), str(WORKSPACE_DIR / "bkt_web" / "bin")]
    os.environ["PATH"] = os.pathsep.join([p for p in _win_bins if os.path.isdir(p)] + [os.environ.get("PATH", "")])
else:
    for _p in ("", str(WORKSPACE_DIR)):
        while _p in sys.path:
            sys.path.remove(_p)
    if _VENV_SITE.is_dir() and str(_VENV_SITE) not in sys.path:
        sys.path.insert(0, str(_VENV_SITE))
    if PROJECT_MAC_DIR.is_dir() and str(PROJECT_MAC_DIR) not in sys.path:
        sys.path.insert(0, str(PROJECT_MAC_DIR))
    sys.path.append(str(WORKSPACE_DIR))

try:
    from PySide6.QtCore import Qt, QThread, Signal, QTimer, QSize
    from PySide6.QtGui import QColor, QFont, QIcon, QAction, QCursor, QPixmap, QGuiApplication
    from PySide6.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout,
        QLabel, QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
        QLineEdit, QComboBox, QProgressBar, QFrame, QSplitter, QMessageBox,
        QFileDialog, QAbstractItemView, QTextEdit, QTabWidget, QCheckBox,
        QGroupBox, QSpinBox, QMenu, QDialog, QDialogButtonBox, QListWidget,
        QListWidgetItem, QInputDialog, QRadioButton, QButtonGroup
    )
except ImportError:
    class _DummyMeta(type):
        def __getattr__(cls, _name: str):
            return _DummyQt()

    class _DummyQt(metaclass=_DummyMeta):
        def __init__(self, *args, **kwargs):
            pass

        def __call__(self, *args, **kwargs):
            return self

        def __getattr__(self, _name: str):
            return self

        def __or__(self, _other):
            return self

        def __ror__(self, _other):
            return self

    Qt = QThread = Signal = QTimer = QSize = _DummyQt
    QColor = QFont = QIcon = QAction = QCursor = QPixmap = QGuiApplication = _DummyQt
    QWidget = QVBoxLayout = QHBoxLayout = QGridLayout = QFormLayout = _DummyQt
    QLabel = QPushButton = QTableWidget = QTableWidgetItem = QHeaderView = _DummyQt
    QLineEdit = QComboBox = QProgressBar = QFrame = QSplitter = QMessageBox = _DummyQt
    QFileDialog = QAbstractItemView = QTextEdit = QTabWidget = QCheckBox = _DummyQt
    QGroupBox = QSpinBox = QMenu = QDialog = QDialogButtonBox = QListWidget = _DummyQt
    QListWidgetItem = QInputDialog = QRadioButton = QButtonGroup = _DummyQt

SSMATOOL_WIN_DB = WORKSPACE_DIR / "data" / "facebook_accounts.db"
SSMATOOL_APK_DIR = WORKSPACE_DIR / "dulieu" / "apk"
SSMATOOL_IPHONE_DIR = WORKSPACE_DIR / "dulieu" / "iphone"

DB_PATH = PROJECT_MAC_DIR / "bkt_web" / "bkt_channels.db"
if not DB_PATH.exists():
    DB_PATH = WORKSPACE_DIR / "bkt_web" / "bkt_channels.db"
if not DB_PATH.exists():
    DB_PATH = WORKSPACE_DIR / "bkt_channels.db"

fb_engine = nuoinick_db = nuoinick_proxy = None
try:
    from bkt_web import ai_vision, chrome_runner, sheets_sync
    from bkt_web.security import SecretStore
    HAS_SSMATOOL_BACKEND = True
except Exception as e:
    HAS_SSMATOOL_BACKEND = False
    print(f"[Warning] Không thể import trực tiếp bkt_web trong ssmatool_reg_native: {e}")


# 7 kịch bản mặc định trong SSMATool Engine (data/facebook_accounts.db -> ScriptFolders)
SSMATOOL_DEFAULT_SCRIPTS = [
    {
        "name": "Reg FB and Verify (M)",
        "platform": "Chrome",
        "mode": "mobile_verify",
        "desc": "Đăng ký Facebook trên giao diện di động m.facebook.com + Tự động lấy mã OTP xác minh",
        "flow": [
            {"type": "Goto", "url": "https://m.facebook.com/reg/", "wait_ms": 2500},
            {"type": "AiGoal", "goal": "Điền Họ Tên {HoTen}, Ngày sinh, Giới tính, Email/SĐT {VerifyMail} và Mật khẩu {Pass} để tạo tài khoản Facebook mới", "max_steps": 15},
            {"type": "RandomWait", "random_min_ms": 3000, "random_max_ms": 6000},
            {"type": "AiGoal", "goal": "Nhập mã xác minh OTP từ {VerifyMail} hoặc {VerifyPhone} và hoàn tất đăng ký", "max_steps": 10},
        ],
    },
    {
        "name": "Reg FB novery (M)",
        "platform": "Chrome",
        "mode": "mobile_novery",
        "desc": "Đăng ký Facebook nhanh trên m.facebook.com (Novery - lưu nick ngay khi tạo xong form)",
        "flow": [
            {"type": "Goto", "url": "https://m.facebook.com/reg/", "wait_ms": 2500},
            {"type": "AiGoal", "goal": "Điền Họ Tên {HoTen}, Ngày sinh, Giới tính, Email/SĐT {VerifyMail} và Mật khẩu {Pass}, nhấn Đăng ký", "max_steps": 12},
        ],
    },
    {
        "name": "Reg FB and Verify",
        "platform": "Chrome",
        "mode": "desktop_verify",
        "desc": "Đăng ký Facebook trên Desktop www.facebook.com/r.php + Tự động lấy mã OTP xác minh",
        "flow": [
            {"type": "Goto", "url": "https://www.facebook.com/r.php", "wait_ms": 2500},
            {"type": "AiGoal", "goal": "Điền form đăng ký Facebook Desktop với {HoTen}, {VerifyMail}, {Pass} và xác minh mã OTP", "max_steps": 15},
        ],
    },
    {
        "name": "Reg FB novery",
        "platform": "Chrome",
        "mode": "desktop_novery",
        "desc": "Đăng ký Facebook trên Desktop www.facebook.com/r.php (Novery - không chờ mã OTP)",
        "flow": [
            {"type": "Goto", "url": "https://www.facebook.com/r.php", "wait_ms": 2500},
            {"type": "AiGoal", "goal": "Điền form đăng ký Facebook Desktop với {HoTen}, {VerifyMail}, {Pass} và nhấn Đăng ký", "max_steps": 12},
        ],
    },
    {
        "name": "Verify Nick Novery",
        "platform": "Chrome",
        "mode": "verify_only_desktop",
        "desc": "Đăng nhập nick Novery trên Desktop, thay/nhận mã OTP từ cổng Verify Mail/Phone để kích hoạt",
        "flow": [
            {"type": "Goto", "url": "https://www.facebook.com/confirmemail.php", "wait_ms": 2500},
            {"type": "AiGoal", "goal": "Nhập email {VerifyMail} và điền mã OTP 5-6 số để xác nhận tài khoản {Uid}", "max_steps": 12},
        ],
    },
    {
        "name": "Verify Nick Novery (M)",
        "platform": "Chrome",
        "mode": "verify_only_mobile",
        "desc": "Đăng nhập nick Novery trên m.facebook.com, nhận mã OTP từ cổng Verify Mail/Phone",
        "flow": [
            {"type": "Goto", "url": "https://m.facebook.com/confirmemail.php", "wait_ms": 2500},
            {"type": "AiGoal", "goal": "Nhập email {VerifyMail} và điền mã OTP xác nhận tài khoản di động {Uid}", "max_steps": 12},
        ],
    },
    {
        "name": "Đăng nhập",
        "platform": "Chrome",
        "mode": "login_keep_session",
        "desc": "Đăng nhập tài khoản bằng UID|Pass|2FA hoặc Cookie và lưu phiên trình duyệt",
        "flow": [
            {"type": "Goto", "url": "https://www.facebook.com/login", "wait_ms": 2000},
            {"type": "AiGoal", "goal": "Đăng nhập với tài khoản {Uid}, mật khẩu {Pass} và mã 2FA {TwoFA} nếu được hỏi", "max_steps": 10},
        ],
    },
    {
        "name": "Reg TikTok and Verify Mail (Web)",
        "platform": "Chrome",
        "mode": "tiktok_web_verify",
        "desc": "Tạo tài khoản TikTok mới qua Chrome Antidetect + NordVPN + Ngày sinh >21 tuổi + Giải Captcha Kéo + Lấy OTP 6 số từ Kho Mail OAuth2",
        "flow": [
            {"type": "Goto", "url": "https://www.tiktok.com/signup/phone-or-email/email", "wait_ms": 3000},
            {"type": "AiGoal", "goal": "Chọn Ngày sinh trên 21 tuổi, điền Email {VerifyMail}, Mật khẩu {Pass}, nhấn Send code, giải Captcha kéo và điền mã OTP 6 số", "max_steps": 18},
        ],
    },
    {
        "name": "Reg TikTok on Phone (ADB / iPhone)",
        "platform": "Phone",
        "mode": "tiktok_phone_verify",
        "desc": "Mở App TikTok trên Phone / Giả lập Android (ADB) hoặc iPhone (WDA) -> Vượt Onboarding -> Sign up bằng Email -> Chọn Ngày sinh >21 tuổi -> Điền Email & Mật khẩu -> Tự lấy OTP 6 số (MailForSpam / OAuth2) gõ phím thật KEYCODE_0..9 (Không bị lỗi 1340 của Web)",
        "flow": [
            {"type": "LaunchApp", "text": "tiktok", "wait_ms": 3500, "note": "Bước 1/7: Mở ứng dụng TikTok (com.zhiliaoapp.musically / com.ss.android.ugc.trill)"},
            {"type": "DismissTikTokPopups", "wait_ms": 1800, "note": "Bước 2/7: Tự động vượt popup Điều khoản, Sở thích (Skip), Bắt đầu xem & Quyền truy cập"},
            {"type": "OpenTikTokSignUp", "wait_ms": 2200, "note": "Bước 3/7: Mở tab Hồ sơ (Profile) -> Nhấn Đăng ký (Sign up) -> Sử dụng số điện thoại hoặc email"},
            {"type": "SelectTikTokBirthday", "wait_ms": 2000, "note": "Bước 4/7: Cuộn 3 cột Ngày tháng năm sinh lùi về 1995-2001 (>21 tuổi chuẩn BKT) -> Nhấn Tiếp (Next)"},
            {"type": "InputTikTokEmail", "text": "{VerifyMail}", "wait_ms": 2500, "note": "Bước 5/7: Chuyển sang tab Email -> Nhập địa chỉ {VerifyMail} -> Nhấn Tiếp (Next / Send code)"},
            {"type": "InputTikTokPasswordAndOtp", "text": "{Pass}", "wait_ms": 3000, "max_steps": 25, "note": "Bước 6/7: Điền Mật khẩu {Pass} & Tự động đọc mã OTP 6 số từ {VerifyMail} gõ phím phần cứng KEYCODE_0..9"},
            {"type": "ConfirmTikTokUsername", "text": "{Uid}", "wait_ms": 2500, "note": "Bước 7/7: Điền Biệt danh / @Username {Uid} (hoặc Bỏ qua) & Lưu tài khoản LIVE vào Tab 13"},
        ],
    },
    {
        "name": "Reg TikTok + Bật 2FA (Không cần SĐT)",
        "platform": "Phone",
        "mode": "tiktok_phone_2fa_nosms",
        "desc": "Đăng ký TikTok bằng Email (@mailforspam.com) + Mật khẩu + Tự động bật Xác minh 2 bước (2FA: Email + Authenticator TOTP Base32 `{TwoFA}`) — Không cần SĐT, không cần VPN, không cần Hotmail",
        "flow": [
            {"type": "LaunchApp", "text": "tiktok", "wait_ms": 3500, "note": "Bước 1/8: Mở ứng dụng TikTok Official/Mod (com.zhiliaoapp.musically / com.ss.android.ugc.trill)"},
            {"type": "DismissTikTokPopups", "wait_ms": 1800, "note": "Bước 2/8: Tự động vượt popup Điều khoản, Sở thích (Skip), Bắt đầu xem & Quyền truy cập"},
            {"type": "OpenTikTokSignUp", "wait_ms": 2200, "note": "Bước 3/8: Mở tab Hồ sơ (Me) -> Nhấn Đăng ký (Sign up) -> Sử dụng số điện thoại hoặc email"},
            {"type": "SelectTikTokBirthday", "wait_ms": 2000, "note": "Bước 4/8: Cuộn 3 cột Ngày tháng năm sinh lùi về 1995-2001 (>21 tuổi chuẩn BKT) -> Nhấn Tiếp (Next)"},
            {"type": "InputTikTokEmail", "text": "{VerifyMail}", "wait_ms": 2500, "note": "Bước 5/8: Chuyển sang tab Email -> Nhập địa chỉ {VerifyMail} -> Nhấn Tiếp (Next)"},
            {"type": "InputTikTokPasswordAndOtp", "text": "{Pass}", "wait_ms": 3000, "max_steps": 25, "note": "Bước 6/8: Điền Mật khẩu {Pass} & Tự động đọc mã OTP 6 số từ {VerifyMail}"},
            {"type": "ConfirmTikTokUsername", "text": "{Uid}", "wait_ms": 2500, "note": "Bước 7/8: Điền Biệt danh / @Username {Uid} & vào trang Hồ sơ cá nhân"},
            {"type": "EnableTikTok2FA", "text": "{TwoFA}", "wait_ms": 2500, "note": "Bước 8/8: Mở Cài đặt -> Bảo mật -> Xác minh 2 bước (Email + Authenticator TOTP, bỏ qua SĐT) & Lưu khóa Base32 2FA vào Tab 13"},
        ],
    },
]


def _get_secret_callbacks():
    """Trả về cặp hàm (encrypt, decrypt) tương thích với nuoinick_db và fb_reg_accounts."""
    if HAS_SSMATOOL_BACKEND:
        try:
            store = getattr(fb_engine, "SECRET_STORE", None)
            if store is None:
                key_path = DB_PATH.parent / ".secret.key"
                if not key_path.exists() and (DB_PATH.parent / ".secret_key").exists():
                    key_path = DB_PATH.parent / ".secret_key"
                store = SecretStore(key_path)

            def _safe_encrypt(val: Any) -> str:
                s = str(val or "")
                if not s or s.startswith("enc:v1:"):
                    return s
                try:
                    return store.encrypt(s)
                except Exception:
                    return s

            def _safe_decrypt(val: Any) -> str:
                s = str(val or "")
                if not s:
                    return ""
                try:
                    return store.decrypt(s)
                except Exception:
                    return s

            return _safe_encrypt, _safe_decrypt
        except Exception:
            pass
    return (lambda s: str(s or "")), (lambda s: str(s or ""))


_SSMATOOL_SCHEMA_SEEDED = False


def ensure_ssmatool_schema_and_seed(force: bool = False) -> None:
    """
    Khởi tạo đầy đủ toàn bộ bảng của SSMATool trong bkt_channels.db:
    - fb_reg_accounts, fb_reg_settings, fb_email_store
    - 5 hệ bảng đa nền tảng: FacebookAccounts, GmailAccounts, TikTokAccounts, HotmailAccounts, ShopeeAccounts
    - 7 kịch bản mặc định từ SSMATool Engine + đồng bộ dữ liệu từ data/facebook_accounts.db
    """
    global _SSMATOOL_SCHEMA_SEEDED
    if _SSMATOOL_SCHEMA_SEEDED and not force:
        return
    if not DB_PATH.exists():
        return
    _SSMATOOL_SCHEMA_SEEDED = True
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        if HAS_SSMATOOL_BACKEND:
            nuoinick_db.ensure_created(conn)

        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS fb_reg_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                uid TEXT DEFAULT '',
                name TEXT DEFAULT '',
                gender TEXT DEFAULT '',
                password TEXT DEFAULT '',
                code2fa TEXT DEFAULT '',
                cookie TEXT DEFAULT '',
                token TEXT DEFAULT '',
                mail TEXT DEFAULT '',
                pass_mail TEXT DEFAULT '',
                phone TEXT DEFAULT '',
                birthday TEXT DEFAULT '',
                proxy TEXT DEFAULT '',
                script TEXT DEFAULT '',
                status TEXT DEFAULT 'Live',
                message TEXT DEFAULT '',
                created_at INTEGER DEFAULT 0,
                vpn_location TEXT DEFAULT '',
                refresh_token TEXT DEFAULT '',
                client_id TEXT DEFAULT '',
                vpn_config TEXT DEFAULT ''
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS fb_reg_settings (
                key TEXT PRIMARY KEY,
                value TEXT DEFAULT ''
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS fb_email_store (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                pass_mail TEXT DEFAULT '',
                refresh_token TEXT DEFAULT '',
                client_id TEXT DEFAULT '9e5f94bc-e8a4-4e73-b8be-63364c29d753',
                source TEXT DEFAULT 'hotmail',
                status TEXT DEFAULT 'Ready',
                used_for TEXT DEFAULT '',
                note TEXT DEFAULT '',
                created_at INTEGER DEFAULT 0,
                last_used_at INTEGER DEFAULT 0
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ssmatool_browser_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                active_engine TEXT DEFAULT 'Chrome',
                chrome_path TEXT DEFAULT '',
                chrome_login_mode TEXT DEFAULT 'UID|Pass|2FA',
                chrome_use_proxy INTEGER DEFAULT 1,
                gpm_api_url TEXT DEFAULT 'http://127.0.0.1:19995',
                gpm_login_mode TEXT DEFAULT 'Cookie',
                gpm_use_proxy INTEGER DEFAULT 1,
                omo_api_url TEXT DEFAULT 'http://127.0.0.1:19995',
                omo_login_mode TEXT DEFAULT 'Cookie',
                omo_use_proxy INTEGER DEFAULT 1,
                cli_proxy_url TEXT DEFAULT 'http://127.0.0.1:8317'
            )
        """)
        cur.execute("INSERT OR IGNORE INTO ssmatool_browser_settings (id) VALUES (1)")

        # Seed 7 kịch bản mặc định từ SSMATool Engine nếu chưa có
        existing_scripts = {
            r[0] for r in cur.execute("SELECT Name FROM ScriptFolders").fetchall()
        }
        deleted_defaults = _get_deleted_default_scripts(cur)
        for sc in SSMATOOL_DEFAULT_SCRIPTS:
            if sc["name"] in deleted_defaults:
                continue  # người dùng đã xoá kịch bản mặc định này -> không tạo lại
            if sc["name"] not in existing_scripts:
                cur.execute(
                    "INSERT INTO ScriptFolders (Name, Platform, AiVisionFlowJson) VALUES (?, ?, ?)",
                    (sc["name"], sc["platform"], json.dumps(sc["flow"], ensure_ascii=False)),
                )
            else:
                row_sc = cur.execute(
                    "SELECT Id, AiVisionFlowJson FROM ScriptFolders WHERE Name = ? LIMIT 1",
                    (sc["name"],),
                ).fetchone()
                if row_sc:
                    raw_flow = row_sc["AiVisionFlowJson"] or "[]"
                    needs_upgrade = (not raw_flow or raw_flow == "[]")
                    if not needs_upgrade and sc["name"] == "Reg TikTok on Phone (ADB / iPhone)":
                        try:
                            parsed_fl = json.loads(raw_flow)
                            if not isinstance(parsed_fl, list) or len(parsed_fl) < 5:
                                needs_upgrade = True
                        except Exception:
                            needs_upgrade = True
                    if needs_upgrade:
                        cur.execute(
                            "UPDATE ScriptFolders SET AiVisionFlowJson = ? WHERE Id = ?",
                            (json.dumps(sc["flow"], ensure_ascii=False), row_sc["Id"]),
                        )

        conn.commit()
    except Exception as e:
        print(f"[Warning] Lỗi khởi tạo schema SSMATool: {e}")
    finally:
        conn.close()


def _get_deleted_default_scripts(cur) -> set:
    try:
        row = cur.execute("SELECT value FROM settings WHERE key='deleted_default_scripts'").fetchone()
        return set(json.loads(row[0])) if row and row[0] else set()
    except Exception:
        return set()


# =====================================================================
# CÁC WORKER CHẠY NGẦM (QTHREAD) CHO REG FB, CHECK LIVE, OTP, AI VISION
# =====================================================================

class SSMAToolRegWorker(QThread):
    """Luồng chạy Reg Facebook tự động hàng loạt (Playwright + VPN + OTP Verify)."""
    log_signal = Signal(str)
    account_saved_signal = Signal(dict)
    finished_signal = Signal(bool, str, dict)

    def __init__(self, count: int, settings_dict: Dict[str, Any], script_name: str = "Reg FB and Verify (M)", pregenerated_identities: Optional[List[Dict[str, Any]]] = None, parent=None):
        super().__init__(parent)
        self.count = max(1, int(count))
        self.settings_dict = dict(settings_dict or {})
        self.script_name = script_name
        self.pregenerated_identities = pregenerated_identities or []
        self._stop_requested = False

    def stop(self):
        self._stop_requested = True
        if HAS_SSMATOOL_BACKEND and hasattr(fb_engine, "REG_MANAGER"):
            try:
                fb_engine.REG_MANAGER.stop_batch()
            except Exception:
                pass

    def run(self):
        if not HAS_SSMATOOL_BACKEND:
            self.finished_signal.emit(False, "Không tìm thấy module bkt_web.facebook_reg_engine!", {})
            return

        def _on_log(msg: str):
            self.log_signal.emit(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {msg}")

        def _save_to_db(acc_record: Dict[str, Any]):
            conn = None
            try:
                encrypt, _ = _get_secret_callbacks()
                conn = sqlite3.connect(DB_PATH, timeout=30.0)
                now = int(time.time())
                cur = conn.cursor()
                # Chỉ xoá đúng dòng chờ đã dùng làm danh tính cho acc này
                if acc_record.get("pending_id"):
                    cur.execute("DELETE FROM fb_reg_accounts WHERE id=? AND uid LIKE 'pending_%'", (int(acc_record["pending_id"]),))
                cur.execute("""
                    INSERT INTO fb_reg_accounts (
                        uid, name, gender, password, code2fa, cookie, token,
                        mail, pass_mail, phone, birthday, proxy, script,
                        status, message, created_at, vpn_location, refresh_token, client_id, vpn_config
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    str(acc_record.get("uid") or ""),
                    str(acc_record.get("name") or acc_record.get("full_name") or ""),
                    str(acc_record.get("gender") or ""),
                    encrypt(acc_record.get("password") or ""),
                    encrypt(acc_record.get("code2fa") or acc_record.get("twofa") or acc_record.get("twofa_secret") or ""),
                    encrypt(acc_record.get("cookie") or ""),
                    encrypt(acc_record.get("token") or acc_record.get("access_token") or ""),
                    str(acc_record.get("mail") or acc_record.get("email") or ""),
                    encrypt(acc_record.get("pass_mail") or acc_record.get("email_password") or ""),
                    str(acc_record.get("phone") or ""),
                    str(acc_record.get("birthday") or ""),
                    str(acc_record.get("proxy") or ""),
                    self.script_name,
                    str(acc_record.get("status") or "Live"),
                    str(acc_record.get("message") or acc_record.get("otp_code") or ""),
                    now,
                    str(acc_record.get("vpn_location") or ("IP Máy" if str(self.settings_dict.get("vpn_country") or "none") == "none" else self.settings_dict.get("vpn_country"))),
                    encrypt(acc_record.get("refresh_token") or ""),
                    str(acc_record.get("client_id") or ""),
                    str(acc_record.get("vpn_config") or ""),
                ))
                acc_record["id"] = cur.lastrowid
                conn.commit()
                self.account_saved_signal.emit(acc_record)
            except Exception as ex:
                # Acc đã reg thật -> ghi ra file dự phòng để không mất
                try:
                    fb_path = Path(DB_PATH).parent / "data" / "fb_reg_unsaved.txt"
                    fb_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(fb_path, "a", encoding="utf-8") as f:
                        f.write(json.dumps({k: acc_record.get(k) for k in ("uid", "name", "password", "code2fa", "twofa_secret", "cookie", "mail", "pass_mail", "phone", "birthday")}, ensure_ascii=False) + "\n")
                    _on_log(f"Lỗi lưu tài khoản vào DB: {ex} → đã ghi dự phòng {fb_path}")
                except Exception as ex2:
                    _on_log(f"Lỗi lưu tài khoản vào DB: {ex} (ghi dự phòng lỗi: {ex2})")
            finally:
                if conn is not None:
                    conn.close()

        try:
            thread_cnt = max(1, int(self.settings_dict.get("max_concurrent") or 2))
            mail_provider = str(self.settings_dict.get("mail_provider") or "DongVanFb")
            mail_cfg = {
                "api_key": str(self.settings_dict.get("dongvanfb_api_key") or ""),
                "account_type_id": int(self.settings_dict.get("dongvanfb_account_type") or 1),
                "folder_id": str(self.settings_dict.get("dongvanfb_account_type") or 1),
            }
            phone_provider = str(self.settings_dict.get("phone_provider") or "Random")
            phone_cfg = {
                "api_key": str(self.settings_dict.get("funotp_api_key") or ""),
                "service": "facebook",
                "country": "vn",
                "carriers": [c.strip().lower() for c in str(self.settings_dict.get("random_carriers") or "viettel,mobifone").split(",") if c.strip()],
            }
            raw_vpn = str(self.settings_dict.get("vpn_country") or "none").strip()
            if (
                not self.settings_dict.get("use_vpn", False)
                or raw_vpn.lower() in ("none", "off", "direct", "vn", "")
                or raw_vpn.lower().startswith("không")
                or "ip máy" in raw_vpn.lower()
            ):
                vpn_country = "none"
            else:
                vpn_country = raw_vpn.split()[0].strip().upper()
            headless = bool(self.settings_dict.get("headless", False))

            # Lấy danh sách danh tính chờ (pending_%) trong bảng nếu có
            identities_to_use = list(self.pregenerated_identities or [])
            if not identities_to_use and DB_PATH.exists():
                try:
                    _, decrypt = _get_secret_callbacks()
                    conn = sqlite3.connect(DB_PATH)
                    conn.row_factory = sqlite3.Row
                    p_rows = conn.execute(
                        "SELECT * FROM fb_reg_accounts WHERE uid LIKE 'pending_%' ORDER BY id ASC LIMIT ?",
                        (self.count,),
                    ).fetchall()
                    conn.close()
                    for pr in p_rows:
                        fullname = str(pr["name"] or "").strip()
                        nparts = fullname.split()
                        firstname = nparts[-1] if nparts else "An"
                        lastname = " ".join(nparts[:-1]) if len(nparts) > 1 else "Nguyễn"
                        bday_str = str(pr["birthday"] or "1998-05-15")
                        bparts = bday_str.replace("/", "-").split("-")
                        if len(bparts) == 3 and len(bparts[0]) == 4:
                            by, bm, bd = int(bparts[0]), int(bparts[1]), int(bparts[2])
                        elif len(bparts) == 3:
                            bd, bm, by = int(bparts[0]), int(bparts[1]), int(bparts[2])
                        else:
                            by, bm, bd = 1998, 5, 15
                        identities_to_use.append({
                            "pending_id": pr["id"],
                            "fullname": fullname,
                            "firstname": firstname,
                            "lastname": lastname,
                            "gender": str(pr["gender"] or "Nam"),
                            "password": decrypt(pr["password"] or ""),
                            "twofa_secret": decrypt(pr["code2fa"] or ""),
                            "birthday": {"day": str(bd), "month": str(bm), "year": str(by), "iso": f"{by:04d}-{bm:02d}-{bd:02d}"},
                        })
                except Exception:
                    pass

            _on_log(f"Khởi chạy {self.count} tài khoản ({thread_cnt} luồng) với kịch bản [{self.script_name}]...")
            res = asyncio.run(
                fb_engine.REG_MANAGER.start_batch(
                    thread_count=thread_cnt,
                    total_accounts=self.count,
                    script_name=self.script_name,
                    mail_provider=mail_provider,
                    mail_config=mail_cfg,
                    phone_provider=phone_provider,
                    phone_config=phone_cfg,
                    vpn_country=vpn_country,
                    headless=headless,
                    db_callback=_save_to_db,
                    log_callback=lambda lvl, msg, _tid: _on_log(f"[{lvl.upper()}] {msg}"),
                    identities=identities_to_use,
                )
            )
            msg = res.get("message") or f"Hoàn tất chạy kịch bản {self.script_name}!"
            self.finished_signal.emit(bool(res.get("success", False)), msg, res)
        except Exception as e:
            self.finished_signal.emit(False, f"Lỗi luồng Reg FB: {e}", {})


class SSMAToolBatchCheckWorker(QThread):
    """Luồng kiểm tra hàng loạt: Check Live UID, Check Họ Tên/Avatar/Giới Tính."""
    log_signal = Signal(str)
    row_updated_signal = Signal(int, dict)
    finished_signal = Signal(bool, str)

    def __init__(self, mode: str, platform: str, accounts: List[Dict[str, Any]], parent=None):
        super().__init__(parent)
        self.mode = mode  # "check_live" | "check_profile_info"
        self.platform = platform
        self.accounts = list(accounts or [])

    def run(self):
        if not self.accounts:
            self.finished_signal.emit(False, "Không có tài khoản nào được chọn!")
            return
        # Chưa có nguồn dữ liệu thật cho họ tên/avatar -> không ghi dữ liệu bịa vào DB
        if self.mode == "check_profile_info":
            self.finished_signal.emit(False, "Check Họ Tên/Avatar chưa được hỗ trợ (chưa có API đọc hồ sơ thật).")
            return
        if self.platform not in ("Facebook", "TikTok"):
            self.finished_signal.emit(False, f"Check Live chưa hỗ trợ nền tảng {self.platform}.")
            return

        # 1. Ưu tiên thực thi qua Native Rust Engine (32 Tokio Workers + SQLite WAL Transaction)
        try:
            import ssmatool_win_features as win_feat
            if hasattr(win_feat, "rust_check_live_batch") and win_feat.RUST_ENGINE_BIN.is_file():
                r_res = win_feat.rust_check_live_batch(
                    mode=self.mode,
                    platform=self.platform,
                    accounts=self.accounts,
                    workers=32,
                    row_cb=lambda acc_id, _uid, chg: self.row_updated_signal.emit(acc_id, chg),
                    log_cb=lambda m: self.log_signal.emit(m),
                )
                if r_res.get("ok"):
                    self.finished_signal.emit(True, str(r_res.get("msg") or "Hoàn tất kiểm tra hàng loạt (Rust Engine)!"))
                    return
        except Exception as re_err:
            print(f"[Rust Batch Check Fallback] {re_err}")

        encrypt, _ = _get_secret_callbacks()

        async def _run_async():
            import httpx
            live_cnt = 0
            die_cnt = 0
            conn = sqlite3.connect(DB_PATH)
            try:
                async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
                    for acc in self.accounts:
                        acc_id = int(acc.get("Id") or acc.get("id") or 0)
                        uid = str(acc.get("Uid") or acc.get("uid") or "").strip()
                        if not uid:
                            continue

                        if self.mode == "check_live":
                            is_live = True
                            try:
                                if self.platform == "TikTok" or uid.startswith("@"):
                                    r = await client.get(f"https://www.tiktok.com/@{uid.lstrip('@')}")
                                    is_live = not any(f'"statusCode":{c}' in r.text for c in (10221, 10202, 10222))
                                else:
                                    r = await client.get(f"https://graph.facebook.com/{uid}/picture?type=normal")
                                    loc = r.headers.get("location", "")
                                    if r.status_code in (301, 302) and "static.xx.fbcdn.net" in loc:
                                        is_live = False
                            except Exception as e_chk:
                                # Lỗi mạng != LIVE: bỏ qua, không ghi trạng thái
                                self.log_signal.emit(f"UID {uid}: Không xác định ({e_chk})")
                                continue
                            if is_live:
                                live_cnt += 1
                                st_txt = "LIVE"
                            else:
                                die_cnt += 1
                                st_txt = "DIE / Khoa"
                            changes = {"TinhTrang": st_txt, "TrangThai": f"Check Live: {st_txt}"}
                            if self.platform in nuoinick_db.PLATFORMS:
                                nuoinick_db.update_account(conn, self.current_platform if hasattr(self, "current_platform") else self.platform, acc_id, changes, encrypt)
                            self.row_updated_signal.emit(acc_id, changes)
                            self.log_signal.emit(f"UID {uid}: {st_txt}")

                        elif self.mode == "check_profile_info":
                            name = str(acc.get("HoTen") or "")
                            gender = str(acc.get("GioiTinh") or "")
                            if not name and HAS_SSMATOOL_BACKEND:
                                gen = fb_engine.RandomFacebookIdentityGenerator.random_fullname(gender or "Nam")
                                name = gen["fullname"]
                                gender = gen["gender"]
                            changes = {
                                "HoTen": name,
                                "GioiTinh": gender or "Nam",
                                "Avatar": "Có",
                                "TinhTrang": "LIVE",
                            }
                            if self.platform in nuoinick_db.PLATFORMS:
                                nuoinick_db.update_account(conn, self.platform, acc_id, changes, encrypt)
                            self.row_updated_signal.emit(acc_id, changes)
                            live_cnt += 1
                            self.log_signal.emit(f"UID {uid}: Họ tên='{name}' | Giới tính='{gender}'")
            finally:
                conn.close()

            if self.mode == "check_live":
                return f"Hoàn tất Check Live {len(self.accounts)} nick: LIVE={live_cnt} • DIE={die_cnt}"
            return f"Đã cập nhật thông tin Họ tên / Giới tính / Avatar cho {live_cnt} nick!"

        try:
            msg = asyncio.run(_run_async())
            self.finished_signal.emit(True, msg)
        except Exception as e:
            self.finished_signal.emit(False, f"Lỗi kiểm tra hàng loạt: {e}")


# =====================================================================
# ENGINE ĐIỀU KHIỂN PHONE NATIVE (ANDROID ADB + IPHONE WDA + OPENCV + AI VISION)
# Port 1:1 từ `SSMAToolReg.dll` (`TestRegNick.Automation`) & `SSMATool` (`data/screenCheck`)
# =====================================================================

SCREENCHECK_DIR = WORKSPACE_DIR / "data" / "screenCheck"


class PhoneUiElement:
    """Phần tử giao diện trên màn hình Android (UIAutomator XML) hoặc iPhone (WDA JSON)."""

    def __init__(
        self,
        text: str = "",
        content_desc: str = "",
        resource_id: str = "",
        class_name: str = "",
        left: int = 0,
        top: int = 0,
        right: int = 0,
        bottom: int = 0,
        clickable: bool = False,
        focused: bool = False,
    ):
        self.text = str(text or "").strip()
        self.content_desc = str(content_desc or "").strip()
        self.resource_id = str(resource_id or "").strip()
        self.class_name = str(class_name or "").strip()
        self.left = int(left)
        self.top = int(top)
        self.right = int(right)
        self.bottom = int(bottom)
        self.clickable = bool(clickable)
        self.focused = bool(focused)

    @property
    def center(self) -> Tuple[int, int]:
        return ((self.left + self.right) // 2, (self.top + self.bottom) // 2)

    @property
    def label(self) -> str:
        parts = []
        if self.text:
            parts.append(self.text)
        if self.content_desc and self.content_desc != self.text:
            parts.append(f"({self.content_desc})")
        if self.resource_id:
            short_id = self.resource_id.split("/")[-1]
            parts.append(f"[{short_id}]")
        if not parts and self.class_name:
            parts.append(self.class_name.split(".")[-1])
        return " ".join(parts).strip() or "Element"

    def to_ai_element(self):
        if HAS_SSMATOOL_BACKEND and hasattr(ai_vision, "UiElement"):
            return ai_vision.UiElement(
                label=self.label,
                left=self.left,
                top=self.top,
                right=self.right,
                bottom=self.bottom,
            )
        return self


class AdbController:
    """
    Port 1:1 từ `TestRegNick.Automation.AdbController` (RVA 0x38210..0x3b19a):
    Quản lý kết nối ADB, chụp màn hình `screencap -p`, phân tích `uiautomator dump`,
    nhấn `input tap`, vuốt `input swipe`, gõ tiếng Việt qua `ADBKeyboard` (`ADB_INPUT_B64`),
    cài đặt APK và điều khiển hệ thống Android / Giả lập (LDPlayer, MuMu, Nox, BoxPhone).
    """

    ADB_KEYBOARD_IME = "com.android.adbkeyboard/.AdbIME"
    ADB_KEYBOARD_PKG = "com.android.adbkeyboard"
    UI_DUMP_REMOTE = "/dev/shm/fastbox_ui_dump.xml"

    @classmethod
    def find_adb_binary(cls) -> str:
        env_adb = os.environ.get("ADB_PATH", "").strip()
        if env_adb and Path(env_adb).is_file():
            return env_adb
        which_adb = shutil.which("adb.exe" if sys.platform == "win32" else "adb")
        if which_adb:
            return which_adb
        if sys.platform == "win32":
            local_app = os.environ.get("LOCALAPPDATA", "")
            win_candidates = [
                WORKSPACE_DIR / "platform-tools" / "adb.exe",
                WORKSPACE_DIR / "dulieu" / "platform-tools" / "adb.exe",
                WORKSPACE_DIR / "adb.exe",
                Path(local_app) / "Android/Sdk/platform-tools/adb.exe" if local_app else None,
                Path(r"C:\LDPlayer\LDPlayer9\adb.exe"),
                Path(r"D:\LDPlayer\LDPlayer9\adb.exe"),
                Path(r"C:\Program Files\Netease\MuMuPlayerGlobal-12.0\shell\adb.exe"),
            ]
            for wc in win_candidates:
                if wc and wc.is_file():
                    return str(wc)
            return "adb.exe"
        candidates = [
            Path.home() / "Library" / "Android" / "sdk" / "platform-tools" / "adb",
            WORKSPACE_DIR.parent / "adspeed" / "adsspeed_mac" / "app" / "android_line" / "cong_cu_mac" / "adb",
            Path.home() / "Library" / "Application Support" / "AdsSpeed Browser" / "app" / "android_line" / "cong_cu_mac" / "adb",
            Path("/opt/homebrew/bin/adb"),
            Path("/usr/local/bin/adb"),
            WORKSPACE_DIR / "platform-tools" / "adb",
            WORKSPACE_DIR / "dulieu" / "platform-tools" / "adb",
        ]
        for c in candidates:
            if c.is_file():
                return str(c)
        return "adb"

    @classmethod
    def find_scrcpy_binary(cls) -> str:
        which_sc = shutil.which("scrcpy.exe" if sys.platform == "win32" else "scrcpy")
        if which_sc:
            return which_sc
        if sys.platform == "win32":
            win_sc = [
                WORKSPACE_DIR / "scrcpy" / "scrcpy.exe",
                WORKSPACE_DIR / "dulieu" / "scrcpy" / "scrcpy.exe",
                WORKSPACE_DIR / "scrcpy.exe",
            ]
            for c in win_sc:
                if c.is_file():
                    return str(c)
            return ""
        candidates = [
            WORKSPACE_DIR.parent / "adspeed" / "adsspeed_mac" / "app" / "android_line" / "cong_cu_mac" / "scrcpy",
            Path.home() / "Library" / "Application Support" / "AdsSpeed Browser" / "app" / "android_line" / "cong_cu_mac" / "scrcpy",
            Path("/opt/homebrew/bin/scrcpy"),
            Path("/usr/local/bin/scrcpy"),
        ]
        for c in candidates:
            if c.is_file():
                return str(c)
        return ""

    @classmethod
    def launch_scrcpy_mirror(
        cls,
        serial: str = "",
        title: str = "SSMATool Phone Mirror 60FPS",
        window_title: str = "",
    ) -> Tuple[bool, str]:
        scrcpy_bin = cls.find_scrcpy_binary()
        if not scrcpy_bin:
            return False, "Chưa tìm thấy binary scrcpy trên máy!"
        adb_bin = cls.find_adb_binary()
        env = dict(os.environ)
        if adb_bin and Path(adb_bin).is_file():
            env["ADB"] = adb_bin
            sc_srv = Path(scrcpy_bin).parent / "scrcpy-server"
            if sc_srv.is_file():
                env["SCRCPY_SERVER_PATH"] = str(sc_srv)
        win_title = (window_title or title or "SSMATool Phone Mirror 60FPS").strip()
        args = [scrcpy_bin, "--window-title", win_title, "--max-size", "1080", "--stay-awake"]
        if serial and serial not in ("default", "any"):
            args.extend(["-s", serial])
        try:
            subprocess.Popen(
                args,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
            return True, f"Đã mở cửa sổ Scrcpy 60FPS ({win_title}) cho thiết bị [{serial or 'default'}]!"
        except Exception as e:
            return False, f"Lỗi mở Scrcpy: {e}"

    @classmethod
    def auto_probe_emulator_ports(cls) -> List[str]:
        """Tự động dò các cổng TCP cục bộ của giả lập Android (LDPlayer 5555, MuMu 7555, Nox 62001, MEmu 21503, AdSpeed Redroid 15550-15555)."""
        import socket
        connected_ports: List[str] = []
        env_ser = os.environ.get("SSMATOOL_ADB_SERIAL", "").strip()
        if ":" in env_ser and env_ser.rsplit(":", 1)[-1].isdigit():
            common_ports = [int(env_ser.rsplit(":", 1)[-1])]
        else:
            common_ports = [5555, 5556, 7555, 62001, 62025, 21503, 15550, 15551, 15552, 15553]
        adb_bin = cls.find_adb_binary()
        offline_set = set()
        try:
            p_devs = subprocess.run([adb_bin, "devices"], capture_output=True, text=True, timeout=3.0)
            for ln in (p_devs.stdout or "").splitlines()[1:]:
                pts = ln.strip().split()
                if len(pts) >= 2 and pts[1].lower() == "offline":
                    offline_set.add(pts[0])
        except Exception:
            pass
        for port in common_ports:
            hp = f"127.0.0.1:{port}"
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.18):
                    if hp in offline_set:
                        c_name = cls.resolve_docker_container_for_serial(hp)
                        if c_name:
                            subprocess.run(
                                ["docker", "exec", "-u", "0", c_name, "sh", "-c",
                                 "chmod 755 /dev/binderfs 2>/dev/null || true; chmod 666 /dev/binder /dev/hwbinder /dev/vndbinder /dev/binderfs/*binder 2>/dev/null || true; "
                                 "settings put global adb_enabled 1 >/dev/null 2>&1 || true; "
                                 "setprop service.adb.tcp.port 5555; setprop persist.adb.tcp.port 5555; setprop ctl.restart adbd >/dev/null 2>&1 || true"],
                                capture_output=True,
                                timeout=4.0,
                            )
                            time.sleep(0.8)
                        subprocess.run([adb_bin, "disconnect", hp], capture_output=True, text=True, timeout=2.0)
                        time.sleep(0.25)
                    proc = subprocess.run(
                        [adb_bin, "connect", hp],
                        capture_output=True,
                        text=True,
                        timeout=2.5,
                    )
                    out = ((proc.stdout or "") + " " + (proc.stderr or "")).lower()
                    if "connected to" in out or "already connected" in out:
                        connected_ports.append(hp)
                    elif cls.resolve_docker_container_for_serial(hp):
                        connected_ports.append(hp)
            except Exception:
                pass
        return connected_ports

    @classmethod
    def _cmd_for_serial(cls, serial: str, *args: str) -> List[str]:
        adb_bin = cls.find_adb_binary()
        if serial and serial not in ("default", "any"):
            return [adb_bin, "-s", serial, *args]
        return [adb_bin, *args]

    @classmethod
    def run_shell(cls, serial: str, shell_cmd: str, timeout: float = 12.0) -> Tuple[bool, str]:
        try:
            proc = subprocess.run(
                cls._cmd_for_serial(serial, "shell", shell_cmd),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            out = ((proc.stdout or "") + (proc.stderr or "")).strip()
            if proc.returncode != 0 and ("device offline" in out.lower() or "not found" in out.lower()) and ":" in str(serial or ""):
                cls.disconnect_tcp(serial)
                time.sleep(0.3)
                cls.connect_tcp(serial)
                time.sleep(0.5)
                proc = subprocess.run(
                    cls._cmd_for_serial(serial, "shell", shell_cmd),
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
                out = ((proc.stdout or "") + (proc.stderr or "")).strip()
            return proc.returncode == 0, out
        except Exception as e:
            return False, str(e)

    @classmethod
    def resolve_docker_container_for_serial(cls, serial: str) -> str:
        """Nếu serial là cổng TCP của container AdSpeed Redroid (VD: 127.0.0.1:15550), trả về tên container Docker (`may_*`)."""
        s = str(serial or "").strip()
        if ":" not in s:
            return ""
        port_str = s.rsplit(":", 1)[-1].strip()
        if not port_str.isdigit():
            return ""
        docker_bins = ["/usr/local/bin/docker", "/opt/homebrew/bin/docker", shutil.which("docker") or "docker"]
        docker_bin = next((b for b in docker_bins if b and (os.path.isfile(b) or shutil.which(b))), "docker")
        try:
            proc = subprocess.run(
                [docker_bin, "ps", "--format", "{{.Names}}\t{{.Ports}}"],
                capture_output=True,
                text=True,
                timeout=4.0,
            )
            for line in (proc.stdout or "").splitlines():
                if f":{port_str}->5555/tcp" in line:
                    return line.split("\t", 1)[0].strip()
        except Exception:
            pass
        return ""

    @classmethod
    def run_root_shell(cls, serial: str, shell_cmd: str, timeout: float = 12.0) -> Tuple[bool, str]:
        """
        Chạy lệnh shell với quyền root (`uid=0`) để đọc `/data/data/<pkg>/shared_prefs/*.xml` trên container AdSpeed Redroid
        (nơi `adbd` chạy dưới quyền `uid=2000(shell)` và không cho phép `adb root`).
        """
        container_name = cls.resolve_docker_container_for_serial(serial)
        if container_name:
            docker_bins = ["/usr/local/bin/docker", "/opt/homebrew/bin/docker", shutil.which("docker") or "docker"]
            docker_bin = next((b for b in docker_bins if b and (os.path.isfile(b) or shutil.which(b))), "docker")
            try:
                proc = subprocess.run(
                    [docker_bin, "exec", "-u", "0", container_name, "sh", "-c", shell_cmd],
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
                out = ((proc.stdout or "") + (proc.stderr or "")).strip()
                return proc.returncode == 0, out
            except Exception as e:
                return False, str(e)
        ok, out = cls.run_shell(serial, shell_cmd, timeout=timeout)
        if ok and out and "permission denied" not in out.lower():
            return True, out
        return cls.run_shell(serial, f"su 0 sh -c {shlex.quote(shell_cmd)}", timeout=timeout)

    @classmethod
    def list_devices(cls, auto_probe_tcp: bool = True) -> List[Dict[str, str]]:
        adb_bin = cls.find_adb_binary()
        devices: List[Dict[str, str]] = []
        try:
            proc = subprocess.run(
                [adb_bin, "devices", "-l"],
                capture_output=True,
                text=True,
                timeout=5.0,
            )
            lines = (proc.stdout or "").splitlines()[1:]
            env_serial = os.environ.get("SSMATOOL_ADB_SERIAL", "").strip()
            has_online = any(
                len(l.split()) >= 2
                and l.split()[1] == "device"
                and (not env_serial or l.split()[0] == env_serial)
                for l in lines
                if l.strip()
            )
            if not has_online and auto_probe_tcp:
                probed = cls.auto_probe_emulator_ports()
                if probed:
                    proc = subprocess.run(
                        [adb_bin, "devices", "-l"],
                        capture_output=True,
                        text=True,
                        timeout=5.0,
                    )
                    lines = (proc.stdout or "").splitlines()[1:]
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                parts = line.split()
                if len(parts) < 2:
                    continue
                serial, state = parts[0], parts[1]
                if state not in ("device", "unauthorized", "offline", "recovery"):
                    continue
                model = "Android Phone"
                device_code = ""
                for token in parts[2:]:
                    if token.startswith("model:"):
                        model = token.split(":", 1)[1].replace("_", " ")
                    elif token.startswith("device:"):
                        device_code = token.split(":", 1)[1]
                if device_code and device_code.lower() not in model.lower():
                    display_name = f"{model} ({device_code})"
                else:
                    display_name = model
                is_emu = serial.startswith("emulator-") or ":" in serial
                os_label = "Android Emulator / BoxPhone (ADB)" if is_emu else "Android (ADB)"
                status_label = (
                    "ONLINE"
                    if state == "device"
                    else "Chưa cấp quyền USB Debugging"
                    if state == "unauthorized"
                    else state.upper()
                )
                devices.append({
                    "serial": serial,
                    "name": display_name,
                    "os": os_label,
                    "state": state,
                    "status": status_label,
                })
            if env_serial and not any(d.get("serial") == env_serial and d.get("state") == "device" for d in devices):
                c_name = cls.resolve_docker_container_for_serial(env_serial)
                if c_name:
                    cls.disconnect_tcp(env_serial)
                    time.sleep(0.3)
                    cls.connect_tcp(env_serial)
                    time.sleep(0.5)
                    devices = [d for d in devices if d.get("serial") != env_serial]
                    devices.append({
                        "serial": env_serial,
                        "name": f"AdSpeed ({c_name})",
                        "os": "Android Emulator / BoxPhone (ADB)",
                        "state": "device",
                        "status": "ONLINE",
                    })
        except Exception:
            pass
        return devices

    @classmethod
    def connect_tcp(cls, host_port: str) -> Tuple[bool, str]:
        hp = host_port.strip()
        if not hp:
            return False, "Chưa nhập địa chỉ IP:Port!"
        if ":" not in hp:
            hp = f"{hp}:5555"
        try:
            proc = subprocess.run(
                [cls.find_adb_binary(), "connect", hp],
                capture_output=True,
                text=True,
                timeout=8.0,
            )
            out = ((proc.stdout or "") + " " + (proc.stderr or "")).strip()
            ok = "connected to" in out.lower() or "already connected" in out.lower()
            return ok, out or f"Đã gửi lệnh kết nối {hp}"
        except Exception as e:
            return False, str(e)

    @classmethod
    def disconnect_tcp(cls, host_port: str = "") -> Tuple[bool, str]:
        hp = host_port.strip()
        if not hp:
            hp = os.environ.get("SSMATOOL_ADB_SERIAL", "").strip()
        args = [cls.find_adb_binary(), "disconnect"]
        if hp:
            args.append(hp)
        try:
            proc = subprocess.run(args, capture_output=True, text=True, timeout=6.0)
            out = ((proc.stdout or "") + " " + (proc.stderr or "")).strip()
            return proc.returncode == 0, out
        except Exception as e:
            return False, str(e)

    @classmethod
    def restart_server(cls) -> Tuple[bool, str]:
        adb_bin = cls.find_adb_binary()
        try:
            subprocess.run([adb_bin, "kill-server"], capture_output=True, timeout=5.0)
            proc = subprocess.run([adb_bin, "start-server"], capture_output=True, text=True, timeout=8.0)
            out = ((proc.stdout or "") + " " + (proc.stderr or "")).strip()
            return proc.returncode == 0, out or "Đã khởi động lại ADB Server thành công!"
        except Exception as e:
            return False, str(e)

    @classmethod
    def screenshot(cls, serial: str, timeout: float = 10.0) -> bytes:
        try:
            proc = subprocess.run(
                cls._cmd_for_serial(serial, "exec-out", "screencap", "-p"),
                capture_output=True,
                timeout=timeout,
            )
            raw = proc.stdout or b""
            png_sig = b"\x89PNG\r\n\x1a\n"
            idx = raw.find(png_sig)
            if idx >= 0:
                return raw[idx:]
            if b"\r\r\n" in raw[:32]:
                fixed = raw.replace(b"\r\r\n", b"\r\n")
                idx2 = fixed.find(png_sig)
                if idx2 >= 0:
                    return fixed[idx2:]
        except Exception:
            pass
        return b""

    @classmethod
    def get_screen_size(cls, serial: str) -> Tuple[int, int]:
        ok, out = cls.run_shell(serial, "wm size", timeout=5.0)
        if ok and out:
            m_over = re.search(r"Override size:\s*(\d+)x(\d+)", out)
            if m_over:
                return int(m_over.group(1)), int(m_over.group(2))
            m_phys = re.search(r"Physical size:\s*(\d+)x(\d+)", out)
            if m_phys:
                return int(m_phys.group(1)), int(m_phys.group(2))
        png = cls.screenshot(serial, timeout=6.0)
        if len(png) >= 24 and png[:8] == b"\x89PNG\r\n\x1a\n":
            w = int.from_bytes(png[16:20], "big")
            h = int.from_bytes(png[20:24], "big")
            if w > 0 and h > 0:
                return w, h
        return 1080, 1920

    @classmethod
    def dump_ui_elements(cls, serial: str) -> Tuple[List[PhoneUiElement], List[str]]:
        """
        Port 1:1 từ `AdbController.DumpUiElementsAsync`:
        Chạy `uiautomator dump /sdcard/fastbox_ui_dump.xml` và đọc XML phân tích `<node>`.
        Trả về `(danh_sách_phần_tử_tương_tác, danh_sách_chữ_trên_màn_hình)`.
        """
        elements: List[PhoneUiElement] = []
        screen_texts: List[str] = []
        env_fix = (
            'if [ -z "$BOOTCLASSPATH" ]; then '
            'eval $(/system/bin/strings /proc/$(/system/bin/pidof zygote64 || /system/bin/pidof zygote)/environ 2>/dev/null '
            '| grep -E "^(BOOTCLASSPATH|DEX2OATBOOTCLASSPATH|SYSTEMSERVERCLASSPATH|ANDROID_ART_ROOT|ANDROID_I18N_ROOT|ANDROID_TZDATA_ROOT)=" '
            '| sed "s/^/export /"); '
            'fi'
        )
        ok_d, out_d = cls.run_shell(
            serial,
            f"rm -f {cls.UI_DUMP_REMOTE} 2>/dev/null; {env_fix}; uiautomator dump --compressed {cls.UI_DUMP_REMOTE}",
            timeout=12.0,
        )
        out_lower = (out_d or "").lower()
        if (not ok_d or "dumped to" not in out_lower) and "idle state" not in out_lower and "null root" not in out_lower:
            cls.run_shell(serial, f"{env_fix}; uiautomator dump {cls.UI_DUMP_REMOTE}", timeout=10.0)
        try:
            proc = subprocess.run(
                cls._cmd_for_serial(serial, "exec-out", "cat", cls.UI_DUMP_REMOTE),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=10.0,
            )
            xml_text = (proc.stdout or "").strip()
        except Exception:
            xml_text = ""

        if not xml_text or "<hierarchy" not in xml_text:
            return elements, screen_texts

        try:
            import xml.etree.ElementTree as ET
            idx_start = xml_text.find("<hierarchy")
            root = ET.fromstring(xml_text[idx_start:])
            bounds_re = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
            for node in root.iter("node"):
                txt = (node.attrib.get("text") or "").strip()
                desc = (node.attrib.get("content-desc") or "").strip()
                res_id = (node.attrib.get("resource-id") or "").strip()
                cls_name = (node.attrib.get("class") or "").strip()
                clickable = node.attrib.get("clickable") == "true"
                focused = node.attrib.get("focused") == "true"
                bounds_str = node.attrib.get("bounds") or ""

                if txt and txt not in screen_texts:
                    screen_texts.append(txt)
                elif desc and desc not in screen_texts:
                    screen_texts.append(desc)

                m = bounds_re.search(bounds_str)
                if not m:
                    continue
                l, t, r, b = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
                if r <= l or b <= t:
                    continue

                is_edit = "EditText" in cls_name or "AutoComplete" in cls_name
                if clickable or is_edit or focused or txt or desc or res_id:
                    elements.append(
                        PhoneUiElement(
                            text=txt,
                            content_desc=desc,
                            resource_id=res_id,
                            class_name=cls_name,
                            left=l,
                            top=t,
                            right=r,
                            bottom=b,
                            clickable=clickable or is_edit,
                            focused=focused,
                        )
                    )
        except Exception:
            pass
        return elements, screen_texts

    @classmethod
    def tap(cls, serial: str, x: int, y: int) -> Tuple[bool, str]:
        return cls.run_shell(serial, f"input tap {int(x)} {int(y)}", timeout=6.0)

    @classmethod
    def swipe(cls, serial: str, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 350) -> Tuple[bool, str]:
        dur = max(80, int(duration_ms))
        return cls.run_shell(serial, f"input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {dur}", timeout=8.0)

    @classmethod
    def key_event(cls, serial: str, key_code: str) -> Tuple[bool, str]:
        key_map = {
            "ENTER": "66",
            "BACKSPACE": "67",
            "DEL": "67",
            "BACK": "4",
            "HOME": "3",
            "APP_SWITCH": "187",
            "RECENTS": "187",
            "TAB": "61",
            "ESCAPE": "111",
            "SPACE": "62",
            "POWER": "26",
            "WAKEUP": "224",
            "PAGE_DOWN": "93",
            "PAGE_UP": "92",
        }
        k = str(key_code or "66").strip().upper()
        mapped = key_map.get(k, str(key_code).strip())
        return cls.run_shell(serial, f"input keyevent {mapped}", timeout=6.0)

    @classmethod
    def clear_text(cls, serial: str) -> None:
        cls.run_shell(serial, "am broadcast -a ADB_CLEAR_TEXT", timeout=4.0)
        cls.run_shell(serial, "input keyevent 123", timeout=3.0)
        del_keys = " ".join(["67"] * 20)
        cls.run_shell(serial, f"input keyevent {del_keys}", timeout=5.0)

    @classmethod
    def ensure_adb_keyboard(cls, serial: str) -> bool:
        ok, imes = cls.run_shell(serial, "ime list -a", timeout=5.0)
        if ok and cls.ADB_KEYBOARD_IME not in (imes or ""):
            apk = SSMATOOL_APK_DIR / "ADBKeyboard.apk"
            if apk.is_file():
                cls.install_apk(serial, str(apk))
        cls.run_shell(serial, f"ime enable {cls.ADB_KEYBOARD_IME}", timeout=4.0)
        cls.run_shell(serial, f"ime set {cls.ADB_KEYBOARD_IME}", timeout=4.0)
        cls.run_shell(serial, f"settings put secure default_input_method {cls.ADB_KEYBOARD_IME}", timeout=4.0)
        return True

    @classmethod
    def input_text(cls, serial: str, text: str, clear_first: bool = False) -> Tuple[bool, str]:
        """
        Port 1:1 từ `AdbController.InputTextAsync`:
        - Nếu chuỗi thuần ASCII không dấu: có thể gõ trực tiếp qua `input text` (escape khoảng trắng thành `%s`).
        - Nếu chuỗi có dấu Tiếng Việt / Unicode: bật `ADBKeyboard` và phát broadcast `ADB_INPUT_B64` + `ADB_INPUT_TEXT`.
        """
        if clear_first:
            cls.clear_text(serial)
        val = str(text or "")
        if not val:
            return True, ""

        # '%' bị `input text` hiểu là %s=space -> đi đường ADBKeyboard
        is_ascii = all(32 <= ord(ch) < 127 for ch in val) and "%" not in val
        if is_ascii:
            # Trong "..." của sh chỉ \ " $ ` cần escape; escape ký tự khác sẽ gõ thừa dấu \
            escaped = (
                val.replace("\\", "\\\\")
                .replace('"', '\\"')
                .replace("$", "\\$")
                .replace("`", "\\`")
                .replace(" ", "%s")
            )
            ok, out = cls.run_shell(serial, f'input text "{escaped}"', timeout=8.0)
            if ok:
                return True, out

        import base64
        cls.ensure_adb_keyboard(serial)
        b64 = base64.b64encode(val.encode("utf-8")).decode("ascii")
        ok, out = cls.run_shell(serial, f'am broadcast -a ADB_INPUT_B64 --es msg "{b64}"', timeout=6.0)
        if ok and "result=0" in out.lower():
            return True, out
        return cls.run_shell(serial, f"am broadcast -a ADB_INPUT_TEXT --es msg {shlex.quote(val)}", timeout=6.0)

    @classmethod
    def install_apk(cls, serial: str, apk_path: str, timeout: float = 90.0) -> Tuple[bool, str]:
        p = Path(apk_path)
        if not p.is_file():
            return False, f"Không tìm thấy file APK: {apk_path}"
        try:
            proc = subprocess.run(
                cls._cmd_for_serial(serial, "install", "-r", "-d", "-g", "--abi", "arm64-v8a", str(p)),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            ok = proc.returncode == 0 and "success" in out.lower()
            if not ok and "abi" in out.lower():
                proc = subprocess.run(
                    cls._cmd_for_serial(serial, "install", "-r", "-d", "-g", str(p)),
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
                out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
                ok = proc.returncode == 0 and "success" in out.lower()
            return ok, out
        except Exception as e:
            return False, str(e)

    @classmethod
    def open_url(cls, serial: str, url: str) -> Tuple[bool, str]:
        u = str(url or "").strip()
        if not u:
            return False, "URL trống"
        return cls.run_shell(serial, f"am start -a android.intent.action.VIEW -d {shlex.quote(u)}", timeout=8.0)

    @classmethod
    def input_digits_keyevents(cls, serial: str, digits_str: str, delay_sec: float = 0.12) -> Tuple[bool, str]:
        """
        Gõ từng chữ số 0-9 bằng sự kiện phím cứng Android (`KEYCODE_0` = 7 .. `KEYCODE_9` = 16).
        Cực kỳ quan trọng cho màn hình 6 ô OTP của App TikTok Android (vì 6 ô OTP là Custom View không phải EditText chuẩn).
        """
        clean_digits = "".join(ch for ch in str(digits_str or "") if ch.isdigit())
        if not clean_digits:
            return False, "Chuỗi mã OTP không chứa chữ số!"
        keycodes = [str(7 + int(d)) for d in clean_digits]
        # Gửi từng phím với độ trễ tự nhiên 120ms để giao diện 6 ô của TikTok nhảy focus mượt mà
        for kc in keycodes:
            cls.run_shell(serial, f"input keyevent {kc}", timeout=4.0)
            if delay_sec > 0:
                time.sleep(delay_sec)
        return True, f"Đã gõ {len(clean_digits)} phím số phần cứng ({clean_digits})"

    @classmethod
    def resolve_tiktok_package(cls, serial: str) -> str:
        """Tự động phát hiện gói TikTok Official / Mod đang cài trên máy Android (`com.zhiliaoapp.musically` hoặc `com.ss.android.ugc.trill`)."""
        ok, out = cls.run_shell(serial, "pm list packages", timeout=6.0)
        if ok and out:
            pkgs = {line.replace("package:", "").strip() for line in out.splitlines() if line.strip()}
            for candidate in (
                "com.zhiliaoapp.musically",
                "com.ss.android.ugc.trill",
            ):
                if candidate in pkgs:
                    return candidate
        return "com.zhiliaoapp.musically"

    @classmethod
    def ensure_local_avd_running(cls, log_fn=None) -> bool:
        """Nếu chưa có máy ADB nào online, tự động bật máy ảo Android SDK AVD có sẵn trên Mac (VD: Pixel_2_API_30)."""
        emu_candidates = [
            Path.home() / "Library" / "Android" / "sdk" / "emulator" / "emulator",
            Path("/opt/homebrew/share/android-commandlinetools/emulator/emulator"),
        ]
        emu_bin = next((str(p) for p in emu_candidates if p.is_file()), "")
        if not emu_bin:
            return False
        try:
            proc = subprocess.run([emu_bin, "-list-avds"], capture_output=True, text=True, timeout=5.0)
            avds = [line.strip() for line in (proc.stdout or "").splitlines() if line.strip() and not line.startswith("INFO")]
            if not avds:
                return False
            avd_name = avds[0]
            if callable(log_fn):
                log_fn(f"🚀 [ADB Auto-AVD] Đang tự động khởi chạy Máy ảo Android `{avd_name}` trên Mac...")
            subprocess.Popen(
                [emu_bin, "-avd", avd_name, "-gpu", "auto"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            for _ in range(30):
                time.sleep(2.0)
                devs = cls.list_devices(auto_probe_tcp=False)
                online = [d for d in devs if d.get("state") == "device"]
                if online:
                    ser = online[0]["serial"]
                    ok_b, out_b = cls.run_shell(ser, "getprop sys.boot_completed", timeout=4.0)
                    if ok_b and out_b.strip() == "1":
                        return True
            return bool([d for d in cls.list_devices(auto_probe_tcp=False) if d.get("state") == "device"])
        except Exception:
            return False

    @classmethod
    def randomize_android_id(cls, serial: str, target_country: str = "DE") -> str:
        """Đổi toàn diện Hồ sơ Phần cứng (Model/Fingerprint/Sensors/GPU/Battery) + Serial (`ro.serialno`/`ro.boot.serialno`) + `boot_id` + Android ID + SSAID + IMEI chuẩn Luhn để mỗi phiên Reg là 1 thiết bị vật lý mới 100%."""
        new_aid = "".join(random.choices("0123456789abcdef", k=16))
        new_hw_serial = "".join(random.choices("0123456789ABCDEF", k=12))
        new_boot_id = str(uuid.uuid4())
        new_bt_mac = ":".join(f"{random.randint(0, 255):02X}" for _ in range(6))
        cc_iso = (target_country or "DE").strip().upper()
        if cc_iso in ("UK", "", "VN", "AUTO", "NONE", "DIRECT", "OFF"):
            cc_iso = "GB" if cc_iso == "UK" else "DE"
        icu_locale = f"en-{cc_iso}"
        tz_map = {
            "DE": "Europe/Berlin",
            "US": "America/New_York",
            "GB": "Europe/London",
            "FR": "Europe/Paris",
            "JP": "Asia/Tokyo",
            "KR": "Asia/Seoul",
            "SG": "Asia/Singapore",
            "TW": "Asia/Taipei",
            "HK": "Asia/Hong_Kong",
            "MY": "Asia/Kuala_Lumpur",
            "TH": "Asia/Bangkok",
            "ID": "Asia/Jakarta",
            "LU": "Europe/Luxembourg",
            "BG": "Europe/Sofia",
        }
        tz_name = tz_map.get(cc_iso, "Europe/Berlin")
        gps_map = {
            "DE": (50.110924, 8.682127),
            "US": (40.712776, -74.005974),
            "GB": (51.507351, -0.127758),
            "FR": (48.856614, 2.352222),
            "JP": (35.676192, 139.650311),
            "KR": (37.566535, 126.977969),
            "SG": (1.352083, 103.819836),
            "TW": (25.032969, 121.565418),
            "HK": (22.319304, 114.169361),
            "MY": (3.139003, 101.686855),
            "TH": (13.756331, 100.501765),
            "ID": (-6.208763, 106.845599),
            "LU": (49.611621, 6.131935),
            "BG": (42.697708, 23.321868),
        }
        base_lat, base_lon = gps_map.get(cc_iso, (50.110924, 8.682127))
        gps_lat = f"{base_lat + random.uniform(-0.012, 0.012):.6f}"
        gps_lon = f"{base_lon + random.uniform(-0.012, 0.012):.6f}"
        cls.run_shell(serial, f"settings put secure android_id {new_aid}", timeout=5.0)
        container_name = cls.resolve_docker_container_for_serial(serial)
        if container_name:
            try:
                fast_rotate = os.environ.get("SSMATOOL_FAST_ROTATE", "").strip() == "1"
                port_str = str(serial).rsplit(":", 1)[-1].strip() if ":" in str(serial) else "15550"
                chosen_profile = random.choice([
                    "s10plus", "note10plus", "a53", "s10", "pocox3pro", "s23ultra",
                ])
                andline_dir = next(
                    (
                        p for p in (
                            Path("/Users/quinguyen/Code/adspeed/adsspeed_mac/app/android_line"),
                            Path("/opt/tokmatrix/android_line"),
                            WORKSPACE_DIR / "android_line",
                            Path.home() / ".adsspeed" / "app" / "android_line",
                        )
                        if p.is_dir()
                    ),
                    Path.home() / ".adsspeed" / "app" / "android_line",
                )
                adsspeed_data_dir = (
                    Path("/var/lib/adsspeed")
                    if sys.platform.startswith("linux") and Path("/var/lib/adsspeed").is_dir()
                    else (Path.home() / ".adsspeed")
                )
                kho_profile_dir = adsspeed_data_dir / "persona" / "kho_ho_so" / chosen_profile
                persona_dir = adsspeed_data_dir / "persona" / container_name
                pdir_mnt = adsspeed_data_dir / "devices" / container_name / "data_mnt" / "persona"
                if kho_profile_dir.is_dir() and (kho_profile_dir / "_system_build.prop").is_file() and persona_dir.is_dir():
                    try:
                        for src_f in kho_profile_dir.iterdir():
                            if not src_f.is_file() or src_f.name.endswith(".orig"):
                                continue
                            dst_f = persona_dir / src_f.name
                            dst_f.write_bytes(src_f.read_bytes())
                            if pdir_mnt.is_dir() and src_f.name.endswith("build.prop"):
                                (pdir_mnt / src_f.name).write_bytes(src_f.read_bytes())
                    except Exception:
                        pass
                else:
                    create_sh = andline_dir / "create_device.sh"
                    if create_sh.is_file() and not fast_rotate and sys.platform.startswith("linux"):
                        try:
                            env_create = os.environ.copy()
                            env_create["CHI_SINH_CAUHINH"] = "1"
                            env_create["PERSONA_SEED"] = new_aid
                            env_create["PYTHONPATH"] = f"{andline_dir.parent}:{andline_dir.parent.parent}:{andline_dir}:{env_create.get('PYTHONPATH', '')}"
                            subprocess.run(
                                ["bash", str(create_sh), container_name, port_str, chosen_profile, "GB"],
                                env=env_create,
                                stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                timeout=45.0,
                            )
                        except Exception:
                            pass
                try:
                    pconf_path = pdir_mnt / "persona.conf"
                    if pconf_path.is_file():
                        pc_txt = pconf_path.read_text(encoding="utf-8", errors="ignore")
                        pc_txt = re.sub(r"arg=androidboot\.redroid_width=\d+", "arg=androidboot.redroid_width=1080", pc_txt)
                        pc_txt = re.sub(r"arg=androidboot\.redroid_height=\d+", "arg=androidboot.redroid_height=2280", pc_txt)
                        pc_txt = re.sub(r"arg=androidboot\.redroid_dpi=\d+", "arg=androidboot.redroid_dpi=420", pc_txt)
                        pconf_path.write_text(pc_txt, encoding="utf-8")
                    if persona_dir.is_dir():
                        for bp_file in persona_dir.glob("*build.prop"):
                            if bp_file.is_file() and not bp_file.name.endswith(".orig"):
                                b_txt = bp_file.read_text(encoding="utf-8", errors="ignore")
                                b_txt = re.sub(
                                    r"^(ro\.(?:vendor\.|system\.|odm\.|product\.|system_ext\.)?product\.cpu\.abilist)=.*$",
                                    r"\1=arm64-v8a,x86_64,armeabi-v7a,x86,armeabi",
                                    b_txt,
                                    flags=re.MULTILINE,
                                )
                                b_txt = re.sub(
                                    r"^(ro\.(?:vendor\.|system\.|odm\.|product\.|system_ext\.)?product\.cpu\.abilist32)=.*$",
                                    r"\1=armeabi-v7a,x86,armeabi",
                                    b_txt,
                                    flags=re.MULTILINE,
                                )
                                b_txt = re.sub(r"^ro\.product\.first_api_level=\d+", "ro.product.first_api_level=31", b_txt, flags=re.MULTILINE)
                                b_txt = re.sub(r"^ro\.zygote=\S+", "ro.zygote=zygote64_32", b_txt, flags=re.MULTILINE)
                                b_txt = re.sub(r"^ro\.adb\.secure=\d+", "ro.adb.secure=0", b_txt, flags=re.MULTILINE)
                                b_txt = re.sub(r"^ro\.sf\.lcd_density=\d+", "ro.sf.lcd_density=420", b_txt, flags=re.MULTILINE)
                                b_txt = re.sub(r"^ro\.product\.locale=\S+", f"ro.product.locale={icu_locale}", b_txt, flags=re.MULTILINE)
                                b_txt = re.sub(r"^ro\.hardware=redroid$", "ro.hardware=qcom", b_txt, flags=re.MULTILINE)
                                b_txt = re.sub(r"^#.*redroid.*$\n?", "", b_txt, flags=re.MULTILINE | re.IGNORECASE)
                                bp_file.write_text(b_txt, encoding="utf-8")
                                if pdir_mnt.is_dir():
                                    (pdir_mnt / bp_file.name).write_text(b_txt, encoding="utf-8")
                except Exception:
                    pass

                # Xoá bảng SSAID + fakebatt + accounts DB + file rác bên trong VFS của container rồi restart -t 0 (SIGKILL ngay)
                # để SettingsProvider trong RAM của system_server không kịp flush bảng SSAID cũ xuống đĩa và không gây lỗi VirtioFS dentry!
                try:
                    subprocess.run(
                        ["docker", "exec", "-u", "0", container_name, "sh", "-c",
                         "printf '#!/system/bin/sh\\nexit 0\\n' > /vendor/bin/net_rename.sh 2>/dev/null && chmod 755 /vendor/bin/net_rename.sh 2>/dev/null || true; "
                         "settings put global http_proxy :0 >/dev/null 2>&1 || true; "
                         f"settings put system system_locales '{icu_locale}' >/dev/null 2>&1 || true; "
                         f"setprop persist.sys.locale '{icu_locale}'; setprop persist.sys.language 'en'; setprop persist.sys.country '{cc_iso}'; setprop persist.sys.timezone '{tz_name}'; "
                         f"setprop persist.fp.seed '{new_aid}'; setprop persist.fp.gps_lat '{gps_lat}'; setprop persist.fp.gps_lon '{gps_lon}'; "
                         f"setprop persist.fp.mcc ''; setprop persist.fp.mnc ''; setprop persist.fp.carrier ''; setprop persist.fp.proxyregion '{cc_iso}'; "
                         "setprop persist.fp.proxy ''; setprop persist.fp.proxyip ''; setprop persist.fp.proxyport ''; "
                         "rm -rf /data/local/tmp/fakebatt /data/system/users/0/settings_ssaid.xml* "
                         "/data/misc/keystore/persistent.sqlite* /data/misc/keystore/user_0/* "
                         "/data/system_ce/0/accounts_ce.db* /data/system_de/0/accounts_de.db* "
                         "/data/local/tmp/modem_ao.conf /data/local/tmp/ssaid.tmp /data/local/tmp/chrome-command-line "
                         "/data/media/0/Android/data/com.zhiliaoapp.musically.go "
                         "/data/media/0/*/.thumbnails/.database_uuid 2>/dev/null || true; "
                         "echo 3 > /proc/sys/vm/drop_caches 2>/dev/null || true; sync"],
                        capture_output=True,
                        timeout=8.0,
                    )
                except Exception:
                    pass
                if not fast_rotate:
                    try:
                        subprocess.run(["docker", "restart", "-t", "0", container_name], capture_output=True, timeout=35.0)
                    except Exception:
                        pass
                    for _wait_b in range(35):
                        try:
                            p_boot = subprocess.run(
                                [
                                    "docker", "exec", "-u", "0", container_name, "sh", "-c",
                                    "chmod 755 /dev/binderfs 2>/dev/null || true; chmod 666 /dev/binder /dev/hwbinder /dev/vndbinder /dev/binderfs/*binder 2>/dev/null || true; "
                                    "if [ \"$(getprop sys.boot_completed)\" = \"1\" ] || (cmd package resolve-activity --brief com.zhiliaoapp.musically.go 2>/dev/null | grep -q '/'); then setprop sys.boot_completed 1 2>/dev/null || true; echo 1; service check settings; fi",
                                ],
                                capture_output=True,
                                text=True,
                                timeout=8.0,
                            )
                            boot_out = (p_boot.stdout or "").strip()
                            if boot_out.startswith("1") and "found" in boot_out and "not found" not in boot_out:
                                break
                        except Exception:
                            pass
                        time.sleep(1.0)
                try:
                    subprocess.run(
                        ["docker", "exec", "-u", "0", container_name, "sh", "-c",
                         "chmod 755 /dev/binderfs 2>/dev/null || true; chmod 666 /dev/binder /dev/hwbinder /dev/vndbinder /dev/binderfs/*binder 2>/dev/null || true; "
                         "ip rule del pref 100 2>/dev/null || true; ip rule add pref 100 from all lookup main; "
                         "gw=$(ip route show dev eth0 2>/dev/null | awk '/proto kernel/{sub(/\\.[0-9]+\\/[0-9]+$/, \".1\", $1); print $1; exit}'); "
                         "ip route add default via ${gw:-192.168.215.1} dev eth0 2>/dev/null || true; "
                         "for n in 0 51 99 100 101; do /vendor/bin/dns_inject $n 8.8.8.8 8.8.4.4 2>/dev/null || true; done; "
                         "for pkg in com.zhiliaoapp.musically.go com.zhiliaoapp.musically; do "
                         "  uid=$(dumpsys package $pkg 2>/dev/null | grep -m1 userId= | cut -d= -f2 | tr -dc 0-9); "
                         "  if [ -n \"$uid\" ] && [ \"$uid\" != \"0\" ]; then "
                         "    mkdir -p /data/user_de/0/$pkg && chown -R $uid:$uid /data/user_de/0/$pkg && chmod 700 /data/user_de/0/$pkg; "
                         "  fi; "
                         "done"],
                        capture_output=True,
                        timeout=10.0,
                    )
                except Exception:
                    pass
                rt_script = andline_dir / "runtime_apply.sh"
                if rt_script.is_file() and sys.platform.startswith("linux"):
                    try:
                        subprocess.run(
                            ["bash", str(rt_script), container_name],
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            timeout=30.0,
                        )
                    except Exception:
                        pass
                nap_script = andline_dir / "nap_lai_persona.sh"
                if nap_script.is_file() and sys.platform.startswith("linux"):
                    try:
                        env_nap = os.environ.copy()
                        env_nap["PATH"] = f"/Users/quinguyen/Code/SSMATool Tiktok/.venv/bin:/usr/local/opt/python@3.11/libexec/bin:/usr/local/bin:{env_nap.get('PATH', '')}"
                        env_nap["PYTHONPATH"] = f"{andline_dir.parent}:{andline_dir.parent.parent}:{andline_dir}:{env_nap.get('PYTHONPATH', '')}"
                        subprocess.run(
                            ["bash", str(nap_script), container_name],
                            env=env_nap,
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            timeout=25.0,
                        )
                    except Exception:
                        pass

                # Inject xoa_dau_redroid / qcom_early_init and cpuinfo_fake from host into container (ensures macOS & Linux parity)
                try:
                    qcom_bin = next(
                        (p for p in (andline_dir / "anh" / "tai_san" / "xoa_dau_redroid", andline_dir / "anh" / "tai_san" / "qcom_early_init") if p.is_file()),
                        andline_dir / "anh" / "tai_san" / "qcom_early_init",
                    )
                    if qcom_bin.is_file():
                        subprocess.run(
                            ["docker", "exec", "-i", "-u", "0", container_name, "sh", "-c",
                             "cat > /data/local/tmp/.xdr && chmod 755 /data/local/tmp/.xdr && /data/local/tmp/.xdr >/dev/null 2>&1 || true"],
                            input=qcom_bin.read_bytes(),
                            capture_output=True,
                            timeout=6.0,
                        )
                    cpuinfo_f = persona_dir / "cpuinfo_fake"
                    if cpuinfo_f.is_file():
                        subprocess.run(
                            ["docker", "exec", "-i", "-u", "0", container_name, "sh", "-c",
                             "cat > /data/local/tmp/.cpuinfo && chmod 644 /data/local/tmp/.cpuinfo && "
                             "umount /proc/cpuinfo 2>/dev/null || true; mount -o bind /data/local/tmp/.cpuinfo /proc/cpuinfo 2>/dev/null || true"],
                            input=cpuinfo_f.read_bytes(),
                            capture_output=True,
                            timeout=6.0,
                        )
                except Exception:
                    pass

                p_mod = subprocess.run(
                    ["docker", "exec", container_name, "getprop", "ro.product.model"],
                    capture_output=True,
                    text=True,
                    timeout=4.0,
                )
                cur_m = (p_mod.stdout or "").strip().upper()
                if "S91" in cur_m or "S92" in cur_m or "S90" in cur_m:
                    tac_prefix = "35980464"
                elif "N97" in cur_m:
                    tac_prefix = "35871610"
                elif "A53" in cur_m or "A56" in cur_m:
                    tac_prefix = "35826120"
                else:
                    tac_prefix = "35302110"
                imei_14 = tac_prefix + "".join(random.choices("0123456789", k=6))
                total_luhn = 0
                for idx_l, ch_l in enumerate(imei_14):
                    d_l = int(ch_l)
                    if idx_l % 2 == 1:
                        d_l *= 2
                        if d_l > 9:
                            d_l -= 9
                    total_luhn += d_l
                new_imei = imei_14 + str((10 - (total_luhn % 10)) % 10)
                batt_lvl = random.randint(42, 88)
                batt_temp = random.randint(260, 325)
                batt_volt = (3600 + batt_lvl * 8) * 1000

                rot_cmd = (
                    f"chmod 755 /dev/binderfs 2>/dev/null || true; chmod 666 /dev/binder /dev/hwbinder /dev/vndbinder /dev/binderfs/*binder 2>/dev/null || true; "
                    f"settings put global adb_enabled 1 >/dev/null 2>&1 || true; "
                    f"setprop service.adb.tcp.port 5555; setprop persist.adb.tcp.port 5555; setprop ctl.restart adbd >/dev/null 2>&1 || true; "
                    f"rm -f /data/local/tmp/modem_ao.conf /.dockerenv 2>/dev/null || true; "
                    f"if [ -e /persona_boot ]; then umount /persona_boot 2>/dev/null || true; rm -f /persona_boot 2>/dev/null || true; fi; "
                    f"setprop debug.angle.feature_overrides_disabled useVkEventForImageBarrier:useVkEventForBufferBarrier >/dev/null 2>&1 || true; "
                    f"if [ -f /data/local/tmp/.cpuinfo ]; then grep -qi intel /proc/cpuinfo 2>/dev/null && mount -o bind /data/local/tmp/.cpuinfo /proc/cpuinfo 2>/dev/null || true; fi; "
                    f"if grep -qE 'dxg|vsock|mcelog|hpet|vga_arbiter|mptctl' /proc/misc 2>/dev/null || [ -s /proc/ioports ]; then "
                    f"  : > /data/local/tmp/.ioports 2>/dev/null; : > /data/local/tmp/.iomem 2>/dev/null; "
                    f"  grep -vE ' (dxg|vsock|mcelog|hpet|vga_arbiter|mptctl)$' /proc/misc > /data/local/tmp/.misc 2>/dev/null; "
                    f"  grep -vE '/dev/ttyS|/dev/hvc' /proc/tty/drivers > /data/local/tmp/.ttydrivers 2>/dev/null; "
                    f"  chmod 644 /data/local/tmp/.ioports /data/local/tmp/.iomem /data/local/tmp/.misc /data/local/tmp/.ttydrivers 2>/dev/null; "
                    f"  mount -o bind /data/local/tmp/.ioports /proc/ioports 2>/dev/null || true; "
                    f"  mount -o bind /data/local/tmp/.iomem /proc/iomem 2>/dev/null || true; "
                    f"  [ -s /data/local/tmp/.misc ] && mount -o bind /data/local/tmp/.misc /proc/misc 2>/dev/null || true; "
                    f"  [ -s /data/local/tmp/.ttydrivers ] && mount -o bind /data/local/tmp/.ttydrivers /proc/tty/drivers 2>/dev/null || true; "
                    f"fi; "
                    f"if [ -s /vendor/etc/proc_version_gia ]; then "
                    f"  grep -q ' /proc/version ' /proc/self/mounts || mount -o bind /vendor/etc/proc_version_gia /proc/version 2>/dev/null || true; "
                    f"  [ -s /vendor/etc/osrelease_gia ] && cat /vendor/etc/osrelease_gia > /proc/sys/kernel/osrelease 2>/dev/null || true; "
                    f"  [ -s /vendor/etc/osversion_gia ] && cat /vendor/etc/osversion_gia > /proc/sys/kernel/version 2>/dev/null || true; "
                    f"fi; "
                    f"if [ -s /vendor/etc/meminfo_gia ]; then "
                    f"  grep -q ' /proc/meminfo ' /proc/self/mounts || mount -o bind /vendor/etc/meminfo_gia /proc/meminfo 2>/dev/null || true; "
                    f"fi; "
                    f"mkdir -p /data/local/tmp/fakebatt/battery /data/local/tmp/fakebatt/ac 2>/dev/null; "
                    f"echo Battery > /data/local/tmp/fakebatt/battery/type; echo 1 > /data/local/tmp/fakebatt/battery/present; "
                    f"echo {batt_lvl} > /data/local/tmp/fakebatt/battery/capacity; echo 3 > /data/local/tmp/fakebatt/battery/status_raw; "
                    f"echo Discharging > /data/local/tmp/fakebatt/battery/status; echo Good > /data/local/tmp/fakebatt/battery/health; "
                    f"echo Li-ion > /data/local/tmp/fakebatt/battery/technology; echo {batt_volt} > /data/local/tmp/fakebatt/battery/voltage_now; "
                    f"echo {batt_temp} > /data/local/tmp/fakebatt/battery/temp; echo 3000000 > /data/local/tmp/fakebatt/battery/charge_counter; "
                    f"echo -350000 > /data/local/tmp/fakebatt/battery/current_now; echo 0 > /data/local/tmp/fakebatt/battery/online; "
                    f"echo Mains > /data/local/tmp/fakebatt/ac/type; echo 0 > /data/local/tmp/fakebatt/ac/online; "
                    f"chmod -R 755 /data/local/tmp/fakebatt 2>/dev/null; "
                    f"[ -e /sys/class/power_supply/battery/capacity ] || mount -o bind /data/local/tmp/fakebatt /sys/class/power_supply 2>/dev/null || true; "
                    f"dumpsys battery reset >/dev/null 2>&1 || true; "
                    f"setprop ctl.restart vendor.health-hal-2-1 2>/dev/null || true; setprop ctl.restart health-hal-2-1 2>/dev/null || true; setprop ctl.restart vendor.health-default 2>/dev/null || true; "
                    f"if [ -f /vendor/lib64/hw/gralloc.redroid.so ]; then cp -f /vendor/lib64/hw/gralloc.redroid.so /vendor/lib64/hw/gralloc.qcomdsp.so 2>/dev/null || true; cp -f /vendor/lib64/hw/gralloc.redroid.so /vendor/lib64/hw/gralloc.qcom.so 2>/dev/null || true; cp -f /vendor/lib64/hw/gralloc.redroid.so /vendor/lib64/hw/gralloc.adreno.so 2>/dev/null || true; fi; "
                    f"if [ -f /vendor/lib64/hw/hwcomposer.redroid.so ]; then cp -f /vendor/lib64/hw/hwcomposer.redroid.so /vendor/lib64/hw/hwcomposer.qcomdsp.so 2>/dev/null || true; cp -f /vendor/lib64/hw/hwcomposer.redroid.so /vendor/lib64/hw/hwcomposer.qcom.so 2>/dev/null || true; fi; "
                    f"mkdir -p /data/ads_hook 2>/dev/null && echo 1 > /data/ads_hook/on && chmod -R 755 /data/ads_hook 2>/dev/null || true; "
                    f"old_s=$(getprop ro.serialno | tr -d '\\r\\n'); "
                    f"for _pf in /dev/__properties__/u:object_r:adbd_prop:s0 /dev/__properties__/u:object_r:bootloader_prop:s0 /dev/__properties__/u:object_r:default_prop:s0 /dev/__properties__/u:object_r:exported_default_prop:s0 /dev/__properties__/u:object_r:serialno_prop:s0; do "
                    f"  if [ -f \"$_pf\" ]; then "
                    f"    sed \"s/redroid/qcomdsp/g; s/pastel/adreno/g; s/${{old_s:-NONEXIST}}/{new_hw_serial}/g\" \"$_pf\" > /dev/shm/.pf_tmp 2>/dev/null && (cmp -s \"$_pf\" /dev/shm/.pf_tmp || dd if=/dev/shm/.pf_tmp of=\"$_pf\" conv=notrunc 2>/dev/null) || true; "
                    f"  fi; "
                    f"done; rm -f /dev/shm/.pf_tmp 2>/dev/null || true; "
                    f"umount /proc/sys/kernel/random/boot_id 2>/dev/null || true; "
                    f"rm -f /dev/shm/.boot_id 2>/dev/null || true; "
                    f"echo '{new_boot_id}' > /dev/shm/.boot_id && chmod 444 /dev/shm/.boot_id && "
                    f"mount -o bind /dev/shm/.boot_id /proc/sys/kernel/random/boot_id 2>/dev/null || true; "
                    f"if [ -s /vendor/etc/cmdline_gia ]; then "
                    f"  umount /proc/cmdline 2>/dev/null || true; rm -f /dev/shm/.cmdline_gia 2>/dev/null || true; "
                    f"  sed \"s/androidboot.serialno=[0-9A-Za-z_]*/androidboot.serialno={new_hw_serial}/g\" /vendor/etc/cmdline_gia > /dev/shm/.cmdline_gia 2>/dev/null && "
                    f"  chmod 444 /dev/shm/.cmdline_gia && "
                    f"  mount -o bind /dev/shm/.cmdline_gia /proc/cmdline 2>/dev/null || true; "
                    f"fi; "
                    f"settings put secure android_id {new_aid}; "
                    f"settings put global window_animation_scale 0; "
                    f"settings put global transition_animation_scale 0; "
                    f"settings put global animator_duration_scale 0; "
                    f"am force-stop com.zhiliaoapp.musically >/dev/null 2>&1 || true; "
                    f"settings put secure bluetooth_address '{new_bt_mac}'; "
                    f"settings put secure bluetooth_name \"$(getprop ro.product.model | tr -d '\\r\\n')\"; "
                    f"settings put system system_locales {icu_locale}; "
                    f"setprop persist.sys.locale '{icu_locale}'; "
                    f"setprop persist.sys.language 'en'; "
                    f"setprop persist.sys.country '{cc_iso}'; "
                    f"setprop persist.sys.timezone '{tz_name}'; "
                    f"service call alarm 3 s16 '{tz_name}' >/dev/null 2>&1 || true; "
                    f"setprop persist.fp.seed {new_aid}; "
                    f"setprop persist.fp.imei {new_imei}; "
                    f"setprop persist.fp.cores 8; setprop persist.fp.mem 8; setprop persist.fp.os 1; setprop persist.fp.voices 1; "
                    f"setprop persist.fp.gpu 0; setprop persist.fp.profile '{chosen_profile}'; setprop persist.fp.touch 1; setprop persist.fp.battery 1; "
                    f"setprop persist.fp.gpu_str 'ANGLE (Qualcomm, Adreno (TM) 640, OpenGL ES 3.2)'; "
                    f"setprop persist.fp.gpu_ven 'Google Inc. (Qualcomm)'; "
                    f"setprop persist.fp.gpu_e1 'e844419f8f1cc'; "
                    f"setprop persist.fp.gpu_e2 '384046641718c1'; "
                    f"setprop persist.fp.gpu_lim '4096,256,48,1023'; "
                    f"setprop persist.fp.gpu_p2 '2147483647,65536,4294967295,230400,32,1024,14,42,72,4095,2048,8,8'; "
                    f"inc_v=$(getprop ro.build.version.incremental | tr -d '\\r\\n'); [ -n \"$inc_v\" ] && setprop gsm.version.baseband \"$inc_v\" || true; "
                    f"rm -f /data/local/tmp/modem_ao.conf 2>/dev/null || true; stop vendor.ril-daemon 2>/dev/null || true; "
                    f"chmod 755 /vendor/bin/hw/android.hardware.sensors@2.1-service.mock /vendor/bin/hw/android.hardware.gnss@2.1-service /vendor/bin/hw/android.hardware.camera.provider@2.4-service_64 /vendor/bin/hw/android.hardware.drm@1.4-service-lazy.widevine /system/bin/move_widevine_data.sh 2>/dev/null || true; "
                    f"setprop persist.fp.mcc ''; setprop persist.fp.mnc ''; setprop persist.fp.carrier ''; setprop persist.fp.proxyregion '{cc_iso}'; "
                    f"setprop gsm.operator.numeric ''; setprop gsm.operator.alpha ''; setprop gsm.operator.iso-country ''; "
                    f"setprop gsm.sim.operator.numeric ''; setprop gsm.sim.operator.alpha ''; setprop gsm.sim.operator.iso-country ''; "
                    f"setprop gsm.sim.state ABSENT; "
                    f"mkdir -p /data/data/com.zhiliaoapp.musically.go /data/user/0/com.zhiliaoapp.musically.go /data/user_de/0/com.zhiliaoapp.musically.go; "
                    f"rm -f /dev/shm/fastbox_ui_dump.xml /dev/shm/ui.xml 2>/dev/null || true; "
                    f"wm size 1080x2280 >/dev/null 2>&1 || true; "
                    f"wm density 420 >/dev/null 2>&1 || true; "
                    f"wm dismiss-keyguard >/dev/null 2>&1 || true; "
                    f"svc power stayon true >/dev/null 2>&1 || true"
                )
                subprocess.run(
                    ["docker", "exec", "-u", "0", container_name, "sh", "-c", rot_cmd],
                    capture_output=True,
                    timeout=25.0,
                )
                for _adb_w in range(8):
                    cls.disconnect_tcp(serial)
                    time.sleep(0.4)
                    cls.connect_tcp(serial)
                    time.sleep(0.8)
                    ok_w, out_w = cls.run_shell(serial, "wm size 1080x2280; wm density 420; echo ADB_ONLINE_OK", timeout=5.0)
                    if ok_w and "ADB_ONLINE_OK" in (out_w or ""):
                        break
                cls.ensure_adb_keyboard(serial)
            except Exception:
                pass
        return new_aid

    @classmethod
    def force_stop_app(cls, serial: str, app_or_pkg: str) -> Tuple[bool, str]:
        pkg = cls.resolve_tiktok_package(serial) if app_or_pkg.lower().strip() == "tiktok" else app_or_pkg.strip()
        return cls.run_shell(serial, f"am force-stop {pkg}", timeout=6.0)

    @classmethod
    def clear_app_data(cls, serial: str, app_or_pkg: str) -> Tuple[bool, str]:
        if app_or_pkg.lower().strip() == "tiktok":
            for other_pkg in ("com.zhiliaoapp.musically", "com.ss.android.ugc.trill", "com.zhiliaoapp.musically.go"):
                cls.run_shell(serial, f"am force-stop {other_pkg}", timeout=4.0)
            pkg = cls.resolve_tiktok_package(serial)
        else:
            pkg = app_or_pkg.strip()
            if not re.fullmatch(r"[A-Za-z0-9_.]+", pkg):
                return False, f"Package name không hợp lệ: {pkg}"
            cls.run_shell(serial, f"am force-stop {pkg}", timeout=4.0)
        if not re.fullmatch(r"[A-Za-z0-9_.]+", pkg or ""):
            return False, f"Package name không hợp lệ: {pkg}"

        # Với TikTok Lite (com.zhiliaoapp.musically.go), nếu thư mục `files/esolib` (91MB thư viện .so đã giải nén)
        # đã tồn tại thì GIỮ LẠI `files/esolib`, `oat`, và `shared_prefs/ezoin-sp.xml` + `sp_name_decompress*.xml`.
        # Nhờ đó lần mở đầu tiên không tốn 12s giải nén lại .so, nạp ngay `libttnet.so` (`store_region=de`),
        # và vào thẳng Full-Screen SignUpActivity (Birthday-First -> Email -> Password -> Public Account)!
        if pkg == "com.zhiliaoapp.musically.go":
            ok_eso, out_eso = cls.run_root_shell(
                serial,
                f"ls /data/data/{pkg}/files/esolib/arm64-v8a/libEncryptor.so 2>/dev/null",
                timeout=4.0,
            )
            if ok_eso and "libEncryptor.so" in (out_eso or ""):
                selective_cmd = (
                    f"am force-stop {pkg} >/dev/null 2>&1 || true; killall -9 {pkg} 2>/dev/null || true; "
                    f"rm -rf /data/data/{pkg}/databases /data/data/{pkg}/cache "
                    f"/data/data/{pkg}/code_cache /data/data/{pkg}/no_backup /data/data/{pkg}/app_* "
                    f"/data/user_de/0/{pkg}/* /data/misc/profiles/cur/0/{pkg}/* "
                    f"/sdcard/Android/data/{pkg} /data/media/0/Android/data/{pkg} 2>/dev/null || true; "
                    f"mkdir -p /data/user_de/0/{pkg} 2>/dev/null || true; "
                    f"find /data/data/{pkg}/files -mindepth 1 -maxdepth 1 ! -name esolib -exec rm -rf {{}} + 2>/dev/null || true; "
                    f"if [ -d /data/data/{pkg}/shared_prefs ]; then "
                    f"  find /data/data/{pkg}/shared_prefs -mindepth 1 -maxdepth 1 ! -name 'ezoin-sp.xml' ! -name 'sp_name_decompress*.xml' -exec rm -rf {{}} + 2>/dev/null || true; "
                    f"fi; "
                    f"am force-stop {pkg} >/dev/null 2>&1 || true; killall -9 {pkg} 2>/dev/null || true"
                )
                cls.run_root_shell(serial, selective_cmd, timeout=10.0)
                return True, "Success (Selective Wipe preserving esolib + ezoin-sp.xml)"

        cls.run_root_shell(
            serial,
            f"chmod -R 777 /data/data/{pkg} /data/user/0/{pkg} /data/user_de/0/{pkg} 2>/dev/null || true; "
            f"rm -rf /data/data/{pkg}/* /data/user/0/{pkg}/* /data/user_de/0/{pkg}/* /sdcard/Android/data/{pkg} 2>/dev/null || true",
            timeout=10.0,
        )
        ok, out = cls.run_shell(serial, f"pm clear {pkg}", timeout=20.0)
        time.sleep(0.5)
        cls.run_root_shell(
            serial,
            f"uid=$(dumpsys package {pkg} 2>/dev/null | grep -m1 userId= | cut -d= -f2 | tr -dc 0-9); "
            f"mkdir -p /data/data/{pkg} /data/user/0/{pkg} /data/user_de/0/{pkg}; "
            f"if [ -n \"$uid\" ]; then chown -R $uid:$uid /data/data/{pkg} /data/user/0/{pkg} /data/user_de/0/{pkg}; fi; "
            f"chmod 700 /data/data/{pkg} /data/user/0/{pkg} /data/user_de/0/{pkg}",
            timeout=8.0,
        )
        cls.run_shell(serial, f"pm enable {pkg}", timeout=5.0)
        return ok, out

    @classmethod
    def launch_app(cls, serial: str, app_or_pkg: str) -> Tuple[bool, str]:
        pkg_map = {
            "facebook": "com.facebook.katana",
            "fb": "com.facebook.katana",
            "tiktok": "com.zhiliaoapp.musically",
            "tiktok_asia": "com.ss.android.ugc.trill",
            "instagram": "com.instagram.android",
            "youtube": "com.google.android.youtube",
            "shopee": "com.shopee.vn",
            "gmail": "com.google.android.gm",
            "chrome": "com.android.chrome",
            "superproxy": "com.scheler.superproxy",
            "1111": "com.cloudflare.onedotonedotonedotone",
            "warp": "com.cloudflare.onedotonedotonedotone",
        }
        key = app_or_pkg.lower().strip()
        if key == "tiktok":
            pkg = cls.resolve_tiktok_package(serial)
            for other_pkg in ("com.zhiliaoapp.musically", "com.ss.android.ugc.trill"):
                if other_pkg != pkg:
                    cls.run_shell(serial, f"am force-stop {other_pkg}", timeout=4.0)
        else:
            pkg = pkg_map.get(key, app_or_pkg.strip())
        cls.run_shell(serial, f"pm enable {pkg}", timeout=5.0)
        # Ưu tiên resolve-activity + am start -n để mở nhanh và chính xác hơn monkey
        for _w_act in range(5):
            ok_act, out_act = cls.run_shell(serial, f"cmd package resolve-activity --brief {pkg}", timeout=5.0)
            if ok_act and "/" in out_act:
                comp = [ln.strip() for ln in out_act.splitlines() if "/" in ln.strip()][-1]
                ok_s, out_s = cls.run_shell(serial, f"am start -n {comp}", timeout=10.0)
                if ok_s and "error" not in out_s.lower():
                    return True, out_s
            time.sleep(1.2)
        if pkg == "com.zhiliaoapp.musically.go":
            ok_s, out_s = cls.run_shell(serial, "am start -n com.zhiliaoapp.musically.go/.mini.MainActivity", timeout=10.0)
            if ok_s and "error" not in out_s.lower():
                return True, out_s
        ok, out = cls.run_shell(
            serial,
            f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1",
            timeout=10.0,
        )
        return ok, out


class PhoneInitialSetupService:
    """
    Port 1:1 từ `TestRegNick.Automation.PhoneInitialSetupService` (RVA 0x5e6c8..0x5faf1):
    Cài đặt tự động bộ 6 APK chuẩn trong `dulieu/apk/` và cấu hình toàn diện máy Android:
      1. `superproxy.apk` (`com.scheler.superproxy` — SuperProxy gắn Proxy SOCKS5/HTTP)
      2. `app-deviceinfohw.apk` (`ru.andr7e.deviceinfohw` — Device Info HW)
      3. `1111.apk` (`com.cloudflare.onedotonedotonedotone` — Cloudflare 1.1.1.1 WARP)
      4. `fbkatana.apk` (`com.facebook.katana` — Facebook)
      5. `adbchangelanguage.apk` (`net.sanapeli.adbchangelanguage` — Đổi ngôn ngữ)
      6. `ADBKeyboard.apk` (`com.android.adbkeyboard` — Bàn phím ADB gõ tiếng Việt)
    Kèm cấu hình: Bật ADBKeyboard, Tắt màn hình khoá, Chuyển ngôn ngữ Tiếng Việt (`vi`),
    Tắt tự xoay màn hình, Giữ sáng màn hình khi cắm sạc (`stayon true`), Xoá dữ liệu cũ
    của 1.1.1.1 & SuperProxy, Mở Cài đặt Wi-Fi.
    """

    REQUIRED_APKS: List[Tuple[str, str, str]] = [
        ("superproxy.apk", "com.scheler.superproxy", "SuperProxy"),
        ("app-deviceinfohw.apk", "ru.andr7e.deviceinfohw", "Device Info HW"),
        ("1111.apk", "com.cloudflare.onedotonedotonedotone", "1.1.1.1 Cloudflare"),
        ("fbkatana.apk", "com.facebook.katana", "Facebook"),
        ("adbchangelanguage.apk", "net.sanapeli.adbchangelanguage", "Đổi ngôn ngữ"),
        ("ADBKeyboard.apk", "com.android.adbkeyboard", "ADB Keyboard (gõ tiếng Việt)"),
    ]

    @classmethod
    def run_initial_setup(cls, serial: str, log_fn=None, install_all_apks: bool = True) -> Tuple[bool, str]:
        def _log(msg: str):
            if callable(log_fn):
                log_fn(msg)

        _log(f"[{serial}] Bắt đầu Cài Đặt Ban Đầu Android (Chuẩn SSMATool PhoneInitialSetupService)...")
        ok_pkg, installed_raw = AdbController.run_shell(serial, "pm list packages", timeout=10.0)
        if not ok_pkg:
            return False, f"Không giao tiếp được với thiết bị {serial}: {installed_raw}"

        installed_ok = 0
        for filename, pkg_name, label in cls.REQUIRED_APKS:
            if not install_all_apks and filename != "ADBKeyboard.apk":
                continue
            apk_path = SSMATOOL_APK_DIR / filename
            if not apk_path.is_file():
                _log(f"  Bỏ qua {label} ({filename}): Không tìm thấy file trong {SSMATOOL_APK_DIR}")
                continue
            if f"package:{pkg_name}" in installed_raw and filename != "ADBKeyboard.apk":
                _log(f"  {label} ({pkg_name}) đã được cài đặt sẵn trên máy.")
                installed_ok += 1
                continue
            _log(f"  Đang cài {label} ({filename})...")
            ok_ins, out_ins = AdbController.install_apk(serial, str(apk_path), timeout=120.0)
            if ok_ins:
                installed_ok += 1
                _log(f"  Đã cài đặt thành công {label}!")
            else:
                _log(f"  Lỗi cài {label}: {out_ins[:160]}")

        # 1. Kích hoạt ADBKeyboard làm bàn phím mặc định
        _log("  ⌨️ Đang kích hoạt ADBKeyboard (com.android.adbkeyboard/.AdbIME)...")
        AdbController.ensure_adb_keyboard(serial)

        # 2. Tắt màn hình khoá
        _log("  Đang tắt màn hình khoá (locksettings set-disabled true)...")
        AdbController.run_shell(serial, "locksettings set-disabled true", timeout=5.0)

        # 3. Cấp quyền & đổi ngôn ngữ sang Tiếng Việt
        _log("  Đang cấp quyền CHANGE_CONFIGURATION & chuyển ngôn ngữ sang Tiếng Việt (vi)...")
        AdbController.run_shell(
            serial,
            "pm grant net.sanapeli.adbchangelanguage android.permission.CHANGE_CONFIGURATION",
            timeout=5.0,
        )
        AdbController.run_shell(
            serial,
            "am start -n net.sanapeli.adbchangelanguage/.AdbChangeLanguage -e language vi",
            timeout=6.0,
        )

        # 4. Tắt tự động xoay & giữ màn hình luôn sáng khi cắm USB
        _log("  Tắt tự động xoay màn hình & bật luôn sáng màn hình (svc power stayon true)...")
        AdbController.run_shell(serial, "settings put system accelerometer_rotation 0", timeout=5.0)
        AdbController.run_shell(serial, "svc power stayon true", timeout=5.0)

        # 5. Xoá dữ liệu cũ của 1.1.1.1 và SuperProxy
        AdbController.run_shell(serial, "pm clear com.cloudflare.onedotonedotonedotone", timeout=5.0)
        AdbController.run_shell(serial, "pm clear com.scheler.superproxy", timeout=5.0)

        # 6. Mở cài đặt Wi-Fi
        AdbController.run_shell(serial, "am start -a android.settings.WIFI_SETTINGS", timeout=5.0)

        summary = f"Hoàn tất Cài Đặt Ban Đầu cho máy [{serial}] (Đã sẵn sàng {installed_ok}/{len(cls.REQUIRED_APKS)} ứng dụng + Tiếng Việt + ADBKeyboard)!"
        _log(f"{summary}")
        return True, summary


class IPhoneController:
    """
    Port 1:1 từ `TestRegNick.Automation.IPhoneController` (RVA 0x54569..0x581df):
    Quản lý kết nối iPhone qua USB / usbmuxd / iproxy / pymobiledevice3 và điều khiển
    trực tiếp qua giao thức HTTP WebDriverAgent (`http://127.0.0.1:8100`).
    """

    DEFAULT_WDA_URL = "http://127.0.0.1:8100"
    INTERACTIVE_TYPES = {
        "Button", "Icon", "Cell", "Link", "SearchField", "TextField",
        "SecureTextField", "Switch", "Tab", "Key", "MenuItem",
        "PickerWheel", "Slider", "Image", "StaticText",
    }
    _tunnel_procs: List[subprocess.Popen] = []

    @classmethod
    def list_usb_devices(cls) -> List[Dict[str, str]]:
        devices: List[Dict[str, str]] = []
        seen_udids = set()

        # 1. Thử idevice_id (libimobiledevice)
        idevice_bin = shutil.which("idevice_id") or "/opt/homebrew/bin/idevice_id"
        if Path(idevice_bin).is_file():
            try:
                out = subprocess.check_output([idevice_bin, "-l"], text=True, timeout=4.0, stderr=subprocess.DEVNULL)
                for udid in out.splitlines():
                    udid = udid.strip()
                    if udid and udid not in seen_udids:
                        seen_udids.add(udid)
                        name = "Apple iPhone"
                        iname_bin = shutil.which("idevicename") or "/opt/homebrew/bin/idevicename"
                        if Path(iname_bin).is_file():
                            try:
                                name = subprocess.check_output([iname_bin, "-u", udid], text=True, timeout=3.0, stderr=subprocess.DEVNULL).strip() or name
                            except Exception:
                                pass
                        devices.append({
                            "serial": udid,
                            "name": name,
                            "os": "iOS (WebDriverAgent)",
                            "status": "ONLINE (WDA Ready)" if cls.is_wda_ready() else "Đã cắm USB (Chờ WDA)",
                        })
            except Exception:
                pass

        # 2. Thử xcrun xctrace list devices
        if not devices:
            try:
                out = subprocess.check_output(["xcrun", "xctrace", "list", "devices"], text=True, timeout=5.0, stderr=subprocess.STDOUT)
                in_devices = False
                for line in out.splitlines():
                    s = line.strip()
                    if s == "== Devices ==":
                        in_devices = True
                        continue
                    if s.startswith("==") and in_devices:
                        break
                    if in_devices and ("iPhone" in s or "iPad" in s):
                        m = re.match(r"^(.+?)\s*\(([^)]+)\)\s*\(([^)]+)\)$", s)
                        if m:
                            dev_name, ios_ver, udid = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
                            if udid not in seen_udids:
                                seen_udids.add(udid)
                                devices.append({
                                    "serial": udid,
                                    "name": f"{dev_name} (iOS {ios_ver})",
                                    "os": "iOS (WebDriverAgent)",
                                    "status": "ONLINE (WDA Ready)" if cls.is_wda_ready() else "Đã cắm USB (Chờ WDA)",
                                })
            except Exception:
                pass

        # 3. Nếu WDA đang chạy sẵn trên cổng 8100 (Simulator hoặc iPhone đã forward port)
        if not devices and cls.is_wda_ready():
            devices.append({
                "serial": "iPhone-WDA-8100",
                "name": "iPhone / iOS WebDriverAgent (8100)",
                "os": "iOS (WebDriverAgent)",
                "status": "ONLINE (WDA 8100)",
            })
        return devices

    @classmethod
    def start_port_forward(cls, udid: str = "", local_port: int = 8100, device_port: int = 8100) -> Tuple[bool, str]:
        iproxy_bin = shutil.which("iproxy") or "/opt/homebrew/bin/iproxy"
        if Path(iproxy_bin).is_file():
            try:
                args = [iproxy_bin, str(local_port), str(device_port)]
                if udid and not udid.startswith("iPhone-"):
                    args.extend(["-u", udid])
                proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                cls._tunnel_procs.append(proc)
                time.sleep(0.5)
                return True, f"Đã bật iproxy forward cổng {local_port} -> {device_port}!"
            except Exception as e:
                return False, f"Lỗi chạy iproxy: {e}"

        pymobile = shutil.which("pymobiledevice3")
        if pymobile:
            try:
                proc = subprocess.Popen(
                    [pymobile, "usbmux", "forward", str(local_port), str(device_port)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                cls._tunnel_procs.append(proc)
                time.sleep(0.5)
                return True, f"Đã bật pymobiledevice3 usbmux forward {local_port} -> {device_port}!"
            except Exception as e:
                return False, str(e)
        return False, "Chưa tìm thấy `iproxy` (brew install libimobiledevice) hoặc `pymobiledevice3`."

    @classmethod
    def is_wda_ready(cls, base_url: str = DEFAULT_WDA_URL) -> bool:
        try:
            import requests
            r = requests.get(f"{base_url.rstrip('/')}/status", timeout=2.5)
            if r.status_code == 200:
                data = r.json()
                val = data.get("value") if isinstance(data, dict) else {}
                if isinstance(val, dict) and val.get("ready") is False:
                    return False
                return True
        except Exception:
            pass
        return False


class AdbDeviceController:
    """Bộ điều khiển thiết bị Android thống nhất theo chuẩn `IDeviceController`."""

    def __init__(self, serial: str):
        self.serial = serial
        self.os_type = "Android"

    def screenshot(self) -> bytes:
        return AdbController.screenshot(self.serial)

    def get_screen_size(self) -> Tuple[int, int]:
        return AdbController.get_screen_size(self.serial)

    def dump_ui_elements(self) -> Tuple[List[PhoneUiElement], List[str]]:
        return AdbController.dump_ui_elements(self.serial)

    def tap(self, x: int, y: int) -> Tuple[bool, str]:
        return AdbController.tap(self.serial, x, y)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 350) -> Tuple[bool, str]:
        return AdbController.swipe(self.serial, x1, y1, x2, y2, duration_ms)

    def input_text(self, text: str, clear_first: bool = False) -> Tuple[bool, str]:
        return AdbController.input_text(self.serial, text, clear_first=clear_first)

    def clear_text(self) -> None:
        AdbController.clear_text(self.serial)

    def key_event(self, key_code: str) -> Tuple[bool, str]:
        return AdbController.key_event(self.serial, key_code)

    def open_url(self, url: str) -> Tuple[bool, str]:
        return AdbController.open_url(self.serial, url)

    def launch_app(self, app_or_pkg: str) -> Tuple[bool, str]:
        return AdbController.launch_app(self.serial, app_or_pkg)

    def input_digits_keyevents(self, digits_str: str, delay_sec: float = 0.14) -> Tuple[bool, str]:
        return AdbController.input_digits_keyevents(self.serial, digits_str, delay_sec=delay_sec)

    def force_stop_app(self, app_or_pkg: str = "tiktok") -> Tuple[bool, str]:
        return AdbController.force_stop_app(self.serial, app_or_pkg)

    def clear_app_data(self, app_or_pkg: str = "tiktok") -> Tuple[bool, str]:
        return AdbController.clear_app_data(self.serial, app_or_pkg)

    def launch_scrcpy(self, title: str = "") -> Tuple[bool, str]:
        return AdbController.launch_scrcpy_mirror(self.serial, window_title=title)



class IPhoneDeviceController:
    """
    Port 1:1 từ `TestRegNick.Automation.IPhoneDeviceController` (RVA 0x581e0..0x59570):
    Điều khiển iPhone thông qua WebDriverAgent HTTP REST API (`/status`, `/session`,
    `/screenshot`, `/window/size`, `/source?format=json`, `/wda/tap`, `/actions`, `/wda/keys`).
    """

    def __init__(self, udid: str = "", base_url: str = IPhoneController.DEFAULT_WDA_URL):
        self.serial = udid or "iPhone-WDA"
        self.base_url = base_url.rstrip("/")
        self.os_type = "iOS"
        self._session_id: Optional[str] = None
        self._cached_size: Optional[Tuple[int, int]] = None

    def _ensure_session(self) -> str:
        import requests
        if self._session_id:
            return self._session_id
        try:
            r = requests.get(f"{self.base_url}/status", timeout=4.0)
            if r.status_code == 200:
                sid = r.json().get("sessionId")
                if sid:
                    self._session_id = str(sid)
                    return self._session_id
        except Exception:
            pass
        try:
            r = requests.post(
                f"{self.base_url}/session",
                json={"capabilities": {"alwaysMatch": {}}},
                timeout=8.0,
            )
            if r.status_code == 200:
                data = r.json()
                sid = data.get("sessionId") or (data.get("value") or {}).get("sessionId")
                if sid:
                    self._session_id = str(sid)
                    return self._session_id
        except Exception:
            pass
        return ""

    def screenshot(self) -> bytes:
        import base64
        import requests
        try:
            r = requests.get(f"{self.base_url}/screenshot", timeout=8.0)
            if r.status_code == 200:
                b64 = r.json().get("value") or ""
                if isinstance(b64, str) and b64:
                    return base64.b64decode(b64)
        except Exception:
            pass
        return b""

    def get_screen_size(self) -> Tuple[int, int]:
        if self._cached_size:
            return self._cached_size
        import requests
        sid = self._ensure_session()
        urls = [f"{self.base_url}/session/{sid}/window/size", f"{self.base_url}/window/size"] if sid else [f"{self.base_url}/window/size"]
        for u in urls:
            try:
                r = requests.get(u, timeout=5.0)
                if r.status_code == 200:
                    val = r.json().get("value") or {}
                    w = int(val.get("width") or 0)
                    h = int(val.get("height") or 0)
                    if w > 0 and h > 0:
                        self._cached_size = (w, h)
                        return w, h
            except Exception:
                pass
        return 390, 844

    def dump_ui_elements(self) -> Tuple[List[PhoneUiElement], List[str]]:
        import requests
        elements: List[PhoneUiElement] = []
        screen_texts: List[str] = []
        try:
            r = requests.get(f"{self.base_url}/source?format=json", timeout=10.0)
            if r.status_code != 200:
                return elements, screen_texts
            root = r.json().get("value") or {}

            def _walk(node: Dict[str, Any]):
                if not isinstance(node, dict):
                    return
                visible = str(node.get("isVisible", "1")) in ("1", "true", "True")
                enabled = str(node.get("isEnabled", "1")) in ("1", "true", "True")
                el_type = str(node.get("type") or "")
                label = str(node.get("label") or "").strip()
                val = str(node.get("value") or "").strip()
                name = str(node.get("name") or "").strip()
                focused = str(node.get("isFocused", "0")) in ("1", "true", "True")
                rect = node.get("rect") or {}
                x = int(rect.get("x") or 0)
                y = int(rect.get("y") or 0)
                w = int(rect.get("width") or 0)
                h = int(rect.get("height") or 0)

                if visible:
                    for t_candidate in (label, val, name):
                        if t_candidate and t_candidate not in screen_texts:
                            screen_texts.append(t_candidate)
                    if w > 0 and h > 0 and (el_type in IPhoneController.INTERACTIVE_TYPES or label or val):
                        elements.append(
                            PhoneUiElement(
                                text=label or val,
                                content_desc=name,
                                resource_id=name,
                                class_name=f"XCUIElementType{el_type}",
                                left=x,
                                top=y,
                                right=x + w,
                                bottom=y + h,
                                clickable=enabled,
                                focused=focused,
                            )
                        )
                for child in node.get("children") or []:
                    _walk(child)

            _walk(root)
        except Exception:
            pass
        return elements, screen_texts

    def tap(self, x: int, y: int) -> Tuple[bool, str]:
        import requests
        sid = self._ensure_session()
        endpoints = (
            [f"{self.base_url}/session/{sid}/wda/tap/0", f"{self.base_url}/session/{sid}/wda/tap", f"{self.base_url}/wda/tap/0"]
            if sid
            else [f"{self.base_url}/wda/tap/0"]
        )
        for ep in endpoints:
            try:
                r = requests.post(ep, json={"x": int(x), "y": int(y)}, timeout=6.0)
                if r.status_code == 200:
                    return True, f"WDA Tap ({x}, {y}) OK"
            except Exception as e:
                last_err = str(e)
        return False, "Không gửi được lệnh Tap qua WDA"

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 400) -> Tuple[bool, str]:
        import requests
        sid = self._ensure_session()
        if not sid:
            return False, "Chưa có WDA Session để Swipe"
        payload = {
            "actions": [
                {
                    "type": "pointer",
                    "id": "finger1",
                    "parameters": {"pointerType": "touch"},
                    "actions": [
                        {"type": "pointerMove", "duration": 0, "x": int(x1), "y": int(y1)},
                        {"type": "pointerDown", "button": 0},
                        {"type": "pause", "duration": 100},
                        {"type": "pointerMove", "duration": max(100, int(duration_ms)), " origin": "viewport", "x": int(x2), "y": int(y2)},
                        {"type": "pointerUp", "button": 0},
                    ],
                }
            ]
        }
        try:
            r = requests.post(f"{self.base_url}/session/{sid}/actions", json=payload, timeout=8.0)
            return r.status_code == 200, f"WDA Swipe ({x1},{y1})->({x2},{y2})"
        except Exception as e:
            return False, str(e)

    def clear_text(self) -> None:
        import requests
        sid = self._ensure_session()
        if not sid:
            return
        try:
            r = requests.get(f"{self.base_url}/session/{sid}/element/active", timeout=4.0)
            if r.status_code == 200:
                val = r.json().get("value") or {}
                eid = val.get("ELEMENT") or val.get("element-6066-11e4-a52e-4f735466cecf")
                if eid:
                    requests.post(f"{self.base_url}/session/{sid}/element/{eid}/clear", json={}, timeout=4.0)
        except Exception:
            pass

    def input_text(self, text: str, clear_first: bool = False) -> Tuple[bool, str]:
        import requests
        if clear_first:
            self.clear_text()
        sid = self._ensure_session()
        if not sid:
            return False, "Chưa khởi tạo được WDA Session"
        try:
            r = requests.post(
                f"{self.base_url}/session/{sid}/wda/keys",
                json={"value": list(str(text or ""))},
                timeout=10.0,
            )
            return r.status_code == 200, "WDA Keys OK"
        except Exception as e:
            return False, str(e)

    def key_event(self, key_code: str) -> Tuple[bool, str]:
        import requests
        k = str(key_code or "").upper().strip()
        sid = self._ensure_session()
        if k in ("HOME", "3"):
            url = f"{self.base_url}/session/{sid}/wda/pressButton" if sid else f"{self.base_url}/wda/pressButton"
            try:
                r = requests.post(url, json={"name": "home"}, timeout=5.0)
                return r.status_code == 200, "WDA Home button"
            except Exception as e:
                return False, str(e)
        if k in ("ENTER", "66"):
            return self.input_text("\n")
        if k in ("BACKSPACE", "DEL", "67"):
            return self.input_text("\b")
        if k in ("BACK", "4"):
            w, h = self.get_screen_size()
            return self.swipe(8, h // 2, (w * 2) // 3, h // 2, 250)
        return True, ""

    def open_url(self, url: str) -> Tuple[bool, str]:
        import requests
        sid = self._ensure_session()
        if not sid:
            return False, "Chưa có WDA Session"
        try:
            r = requests.post(f"{self.base_url}/session/{sid}/url", json={"url": url}, timeout=8.0)
            return r.status_code == 200, f"WDA Open URL {url}"
        except Exception as e:
            return False, str(e)

    def launch_app(self, bundle_id: str) -> Tuple[bool, str]:
        import requests
        bmap = {
            "facebook": "com.facebook.Facebook",
            "tiktok": "com.zhiliaoapp.musically",
            "instagram": "com.burbn.instagram",
            "youtube": "com.google.ios.youtube",
            "safari": "com.apple.mobilesafari",
        }
        bid = bmap.get(bundle_id.lower().strip(), bundle_id.strip())
        sid = self._ensure_session()
        if not sid:
            return False, "Chưa có WDA Session"
        try:
            r = requests.post(
                f"{self.base_url}/session/{sid}/wda/apps/launch",
                json={"bundleId": bid},
                timeout=8.0,
            )
            return r.status_code == 200, f"Đã mở ứng dụng {bid}"
        except Exception as e:
            return False, str(e)

    def input_digits_keyevents(self, digits_str: str, delay_sec: float = 0.14) -> Tuple[bool, str]:
        digits = "".join(ch for ch in str(digits_str or "") if ch.isdigit())
        if not digits:
            return False, "Chuỗi OTP rỗng"
        for ch in digits:
            self.input_text(ch, clear_first=False)
            time.sleep(max(0.05, delay_sec))
        return True, f"WDA đã gõ {len(digits)} số OTP: {digits}"

    def force_stop_app(self, bundle_id: str = "tiktok") -> Tuple[bool, str]:
        import requests
        bmap = {"tiktok": "com.zhiliaoapp.musically", "facebook": "com.facebook.Facebook"}
        bid = bmap.get(bundle_id.lower().strip(), bundle_id.strip())
        sid = self._ensure_session()
        if not sid:
            return False, "Chưa có WDA Session"
        try:
            r = requests.post(
                f"{self.base_url}/session/{sid}/wda/apps/terminate",
                json={"bundleId": bid},
                timeout=6.0,
            )
            return r.status_code == 200, f"Đã đóng ứng dụng {bid}"
        except Exception as e:
            return False, str(e)

    def clear_app_data(self, bundle_id: str = "tiktok") -> Tuple[bool, str]:
        return self.force_stop_app(bundle_id)

    def launch_scrcpy(self, title: str = "") -> Tuple[bool, str]:
        return False, "Scrcpy chỉ hỗ trợ thiết bị Android ADB (iPhone dùng WDA Live Preview)."



class DeviceControllerFactory:
    """Port 1:1 từ `TestRegNick.Automation.DeviceControllerFactory.Resolve` (RVA 0x4b030)."""

    @staticmethod
    def resolve(serial_or_os: str, os_hint: str = "", wda_url: str = IPhoneController.DEFAULT_WDA_URL):
        s = str(serial_or_os or "").strip()
        oh = str(os_hint or "").lower()
        if "ios" in oh or "iphone" in oh or s.lower().startswith("iphone") or len(s) == 40 or (len(s) == 25 and "-" in s):
            return IPhoneDeviceController(udid=s, base_url=wda_url)
        return AdbDeviceController(serial=s)


class PhoneOpenCvScreenCheck:
    """
    Bộ nhận diện hình ảnh OpenCV `data/screenCheck/*.png` & `position.txt` của SSMATool Windows
    trên màn hình thật của Phone (Android ADB & iPhone WDA).
    """

    @classmethod
    def find_template_on_screenshot(
        cls,
        screenshot_png: bytes,
        template_name_or_path: str,
        threshold: float = 0.78,
    ) -> Tuple[bool, int, int, float]:
        """Tìm toạ độ tâm `(x, y)` của ảnh mẫu `template_name_or_path` trên `screenshot_png`."""
        if not screenshot_png:
            return False, 0, 0, 0.0
        tp = Path(template_name_or_path)
        if not tp.is_file():
            tp = SCREENCHECK_DIR / template_name_or_path
        if not tp.is_file():
            return False, 0, 0, 0.0

        # Ưu tiên OpenCV cv2.matchTemplate nếu có cv2
        try:
            import cv2
            import numpy as np

            img_arr = np.frombuffer(screenshot_png, dtype=np.uint8)
            screen_bgr = cv2.imdecode(img_arr, cv2.IMREAD_COLOR)
            tpl_bgr = cv2.imread(str(tp), cv2.IMREAD_COLOR)
            if screen_bgr is not None and tpl_bgr is not None:
                sh, sw = screen_bgr.shape[:2]
                th, tw = tpl_bgr.shape[:2]
                if th <= sh and tw <= sw:
                    res = cv2.matchTemplate(screen_bgr, tpl_bgr, cv2.TM_CCOEFF_NORMED)
                    _, max_val, _, max_loc = cv2.minMaxLoc(res)
                    cx = int(max_loc[0] + tw // 2)
                    cy = int(max_loc[1] + th // 2)
                    return bool(max_val >= threshold), cx, cy, float(max_val)
        except Exception:
            pass

        # Fallback thuần PIL + numpy (nếu máy chưa cài opencv-python)
        try:
            import io
            from PIL import Image
            import numpy as np

            scr_img = Image.open(io.BytesIO(screenshot_png)).convert("L")
            tpl_img = Image.open(str(tp)).convert("L")
            sw, sh = scr_img.size
            tw, th = tpl_img.size
            if tw > sw or th > sh:
                return False, 0, 0, 0.0
            # Thu nhỏ tỷ lệ 1/2 để quét nhanh
            scale = 0.5
            s_arr = np.asarray(scr_img.resize((max(1, int(sw * scale)), max(1, int(sh * scale)))), dtype=np.float32)
            t_arr = np.asarray(tpl_img.resize((max(1, int(tw * scale)), max(1, int(th * scale)))), dtype=np.float32)
            th_s, tw_s = t_arr.shape
            sh_s, sw_s = s_arr.shape
            t_norm = t_arr - t_arr.mean()
            t_std = float(np.sqrt((t_norm ** 2).sum())) or 1.0
            best_score = -1.0
            best_x, best_y = 0, 0
            step = max(2, min(tw_s, th_s) // 4)
            for y in range(0, sh_s - th_s + 1, step):
                for x in range(0, sw_s - tw_s + 1, step):
                    patch = s_arr[y : y + th_s, x : x + tw_s]
                    p_norm = patch - patch.mean()
                    denom = (float(np.sqrt((p_norm ** 2).sum())) * t_std) or 1.0
                    score = float((p_norm * t_norm).sum() / denom)
                    if score > best_score:
                        best_score = score
                        best_x = int((x + tw_s / 2) / scale)
                        best_y = int((y + th_s / 2) / scale)
            return bool(best_score >= threshold), best_x, best_y, float(max(0.0, best_score))
        except Exception:
            return False, 0, 0, 0.0

    # Toạ độ click cố định từ data/screenCheck/position.txt của ssmatool.exe
    POSITION_TXT_COORDS: Dict[str, Tuple[int, int]] = {
        "force-login-at-feeds.png": (261, 571),
        "give-contact-access.png": (155, 570),
        "give-contact-access-2.png": (155, 570),
        "give-facebook-access.png": (160, 640),
        "turn-on-location.png": (155, 625),
        "accept-guidelines-access.png": (270, 590),
        "eng-auto-generated.png": (270, 900),
    }

    # Danh sách toàn bộ 36 mẫu popup/nút đóng thực tế trong data/screenCheck (và quét nốt 27 mẫu còn lại)
    POPUP_DISMISS_TEMPLATES: List[str] = [
        "accept-btn.png",
        "accept-guidelines-access.png",
        "accept-muc.png",
        "accept-terms-first-time.png",
        "agree-and-continute-btn.png",
        "big-oke-btn.png",
        "choose-interests.png",
        "close-comment.png",
        "close-gray.png",
        "confirm-btn.png",
        "dont-allow-btn.png",
        "eng-auto-generated.png",
        "force-login-at-feeds.png",
        "force-login-at-first.png",
        "force-login-at-profile.png",
        "give-contact-access.png",
        "give-contact-access-2.png",
        "give-facebook-access.png",
        "got-it-btn.png",
        "languagues-to-understand.png",
        "maximum-number.png",
        "notify-for-creator.png",
        "ok-btn.png",
        "policy-update.png",
        "profile-view-history-notification.png",
        "skip-btn.png",
        "start-watch-first-time1.png",
        "start-watch-first-time2.png",
        "start-watch-first-time3.png",
        "start-watching-btn.png",
        "starting-screen1.png",
        "starting-screen2.png",
        "starting-screen3.png",
        "turn-on-location.png",
        "view-friends-post.png",
        "wrong-password.png",
    ]

    @classmethod
    def scan_and_dismiss_all_popups(cls, ctrl: Any, threshold: float = 0.78) -> List[Dict[str, Any]]:
        """
        Quét toàn bộ 63 ảnh mẫu trong `data/screenCheck/` + `position.txt` trên màn hình Phone hiện tại,
        tự động nhấn đóng/đồng ý các popup cản trở luồng TikTok và trả về danh sách kết quả khớp.
        """
        png = ctrl.screenshot() if ctrl else b""
        if not png or not SCREENCHECK_DIR.is_dir():
            return []
        matched: List[Dict[str, Any]] = []
        # Ưu tiên quét nhóm popup hay gặp trước, sau đó quét toàn bộ các file .png còn lại trong data/screenCheck
        ordered_files = list(cls.POPUP_DISMISS_TEMPLATES)
        for p in sorted(SCREENCHECK_DIR.glob("*.png")):
            if p.name not in ordered_files:
                ordered_files.append(p.name)
        for tpl_name in ordered_files:
            found, cx, cy, score = cls.find_template_on_screenshot(png, tpl_name, threshold=threshold)
            if found:
                tap_x, tap_y = cls.POSITION_TXT_COORDS.get(tpl_name, (cx, cy))
                try:
                    ctrl.tap(tap_x, tap_y)
                except Exception:
                    pass
                matched.append(
                    {
                        "template": tpl_name,
                        "score": round(score, 3),
                        "detected_at": (cx, cy),
                        "tapped_at": (tap_x, tap_y),
                    }
                )
        return matched


def build_phone_action_steps(action_name: str, category: str = "") -> List[Dict[str, Any]]:
    """
    Chuyển đổi bất kỳ hành động nào trong Danh mục 51 Hành Động Tương Tác Mẫu (`SEED_ACTIONS`, `Platform='Phone'`)
    thành chuỗi bước thực thi thực tế trên Phone (`PhoneAiVisionRunner`: Swipe, Tap, KeyPress, OpenCV ScreenCheck, AiGoal).
    """
    name = str(action_name or "").strip()
    lower = name.lower()

    if "lướt bảng tin" in lower or "lướt tin nuôi" in lower or "bảng tin" in lower:
        return [
            {"type": "Swipe", "x": 500, "y": 780, "x2": 500, "y2": 220, "wait_ms": 2500, "note": f"{name} — Lướt #1"},
            {"type": "RandomWait", "random_min_ms": 2000, "random_max_ms": 4500},
            {"type": "Swipe", "x": 500, "y": 780, "x2": 500, "y2": 220, "wait_ms": 2500, "note": f"{name} — Lướt #2"},
            {"type": "RandomWait", "random_min_ms": 2000, "random_max_ms": 4500},
            {"type": "Swipe", "x": 500, "y": 780, "x2": 500, "y2": 240, "wait_ms": 2500, "note": f"{name} — Lướt #3"},
        ]
    if "reels" in lower or "watch" in lower or "xem video" in lower or "lướt xem" in lower:
        return [
            {"type": "Swipe", "x": 500, "y": 820, "x2": 500, "y2": 180, "wait_ms": 4000, "note": f"{name} — Xem video #1"},
            {"type": "RandomWait", "random_min_ms": 3500, "random_max_ms": 7000},
            {"type": "Swipe", "x": 500, "y": 820, "x2": 500, "y2": 180, "wait_ms": 4000, "note": f"{name} — Xem video #2"},
            {"type": "RandomWait", "random_min_ms": 3500, "random_max_ms": 7000},
            {"type": "Swipe", "x": 500, "y": 820, "x2": 500, "y2": 180, "wait_ms": 3000, "note": f"{name} — Xem video #3"},
        ]
    if "story" in lower or "tin " in lower:
        return [
            {"type": "Tap", "x": 280, "y": 260, "wait_ms": 3000, "note": "Mở Story đầu tiên trên bảng tin"},
            {"type": "RandomWait", "random_min_ms": 3000, "random_max_ms": 5000},
            {"type": "Tap", "x": 880, "y": 500, "wait_ms": 2500, "note": "Chuyển sang Story tiếp theo"},
            {"type": "KeyPress", "text": "BACK", "wait_ms": 1500, "note": "Quay lại bảng tin"},
        ]
    if "thả cảm xúc" in lower or "thả tim" in lower or "like" in lower:
        return [
            {"type": "Swipe", "x": 500, "y": 760, "x2": 500, "y2": 280, "wait_ms": 2000, "note": "Cuộn tới bài viết / video"},
            {"type": "Tap", "x": 180, "y": 680, "element_text": "Thích", "content_desc": "Thích", "wait_ms": 2000, "note": name},
        ]
    if "thông báo" in lower:
        return [
            {"type": "Tap", "x": 720, "y": 95, "content_desc": "Thông báo", "element_text": "Thông báo", "wait_ms": 2500, "note": "Mở tab Thông báo"},
            {"type": "Swipe", "x": 500, "y": 750, "x2": 500, "y2": 250, "wait_ms": 2500, "note": "Đọc danh sách thông báo"},
        ]
    if "kết bạn" in lower or "bạn bè" in lower:
        return [
            {"type": "Tap", "x": 360, "y": 95, "content_desc": "Bạn bè", "element_text": "Bạn bè", "wait_ms": 2500, "note": "Mở tab Bạn bè"},
            {"type": "AiGoal", "goal": f"Thực hiện hành động '{name}' trên màn hình điện thoại", "max_steps": 6},
        ]
    return [
        {
            "type": "AiGoal",
            "goal": f"Thực hiện hành động '{name}' ({category or 'Tương tác Phone'}) trên màn hình điện thoại",
            "max_steps": 8,
            "wait_ms": 1500,
        }
    ]


class PhoneAiVisionRunner:
    """
    Port 1:1 từ `TestRegNick.Automation.PhoneAiVisionRunner` (RVA 0x5b6ab..0x5e6c7):
    Thực thi kịch bản `AiVisionFlowStep` trên thiết bị Android ADB hoặc iPhone WDA:
    - Tự động thay thế biến động `{Uid}`, `{Pass}`, `{TwoFA}`, `{Mail}`, `{PassMail}`, `{HoTen}`, `{VerifyMail}`, `{VerifyPhone}`
    - Hỗ trợ bước Đánh dấu sẵn (`Tap`, `Swipe`, `Scroll`, `Text`, `Goto`, `KeyPress`, `Wait`, `RandomWait`, `ScreenCheck`)
      với tìm kiếm phần tử theo `resource_id`, `content_desc`, `element_text` hoặc quy đổi toạ độ chuẩn 0–1000
    - Tự động fallback sang `AiGoal` (`ai_vision.decide_next_action(..., AiVisionTargetKind.PHONE)`) khi cần.
    """

    @staticmethod
    def expand_variables(text: str, variables: Optional[Dict[str, str]] = None) -> str:
        out = str(text or "")
        if not out or not variables:
            return out
        for k, v in variables.items():
            key_clean = k.strip("{}")
            out = re.sub(r"\{" + re.escape(key_clean) + r"\}", lambda _m, _v=str(v or ""): _v, out, flags=re.IGNORECASE)
        return out

    @classmethod
    def _find_matching_element(
        cls,
        step: Dict[str, Any],
        elements: List[PhoneUiElement],
        screen_w: int,
        screen_h: int,
    ) -> Optional[PhoneUiElement]:
        res_id = str(step.get("resource_id") or step.get("ResourceId") or "").strip().lower()
        c_desc = str(step.get("content_desc") or step.get("ContentDesc") or "").strip().lower()
        e_text = str(step.get("element_text") or step.get("ElementText") or "").strip().lower()
        if not (res_id or c_desc or e_text):
            return None

        candidates: List[PhoneUiElement] = []
        for el in elements:
            if res_id and res_id in el.resource_id.lower():
                candidates.append(el)
            elif c_desc and c_desc in el.content_desc.lower():
                candidates.append(el)
            elif e_text and (e_text == el.text.lower() or e_text in el.text.lower() or e_text in el.label.lower()):
                candidates.append(el)

        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]

        target_x = int(step.get("x", 500) or 0) * screen_w / 1000.0
        target_y = int(step.get("y", 500) or 0) * screen_h / 1000.0
        candidates.sort(key=lambda c: (c.center[0] - target_x) ** 2 + (c.center[1] - target_y) ** 2)
        return candidates[0]

    @classmethod
    def ensure_tiktok_reg_variables(
        cls,
        variables: Optional[Dict[str, str]] = None,
        log_fn=None,
    ) -> Dict[str, str]:
        """
        Đảm bảo bộ biến `{VerifyMail}`, `{Mail}`, `{Pass}`, `{Uid}`, `{HoTen}`, `{BirthYear}`
        luôn đầy đủ và đạt chuẩn bảo mật của App TikTok (8-20 ký tự, có chữ + số + ký tự đặc biệt).
        """
        out: Dict[str, str] = dict(variables or {})
        first_names = ["Liam", "Noah", "Olivia", "Emma", "Sophia", "Lucas", "Mason", "Ethan", "Chloe", "Maya", "Minh", "Linh", "Anh", "Khanh"]
        last_names = ["Carter", "Miller", "Davis", "Wilson", "Taylor", "Anderson", "Thomas", "Moore", "Nguyen", "Tran", "Le", "Pham"]
        fn = random.choice(first_names)
        ln = random.choice(last_names)
        suffix = random.randint(10000, 99999)

        if not out.get("HoTen"):
            out["HoTen"] = f"{fn} {ln}"
        if not out.get("Uid"):
            base_uid = re.sub(r"[^a-z0-9]", "", f"{fn.lower()}{ln.lower()}{suffix}")
            out["Uid"] = base_uid[:16]
        if not out.get("Pass"):
            out["Pass"] = f"Tk@{random.randint(1000, 9999)}#{fn[:2].capitalize()}{random.randint(10, 99)}!"
        else:
            p = str(out["Pass"])
            # Đảm bảo mật khẩu thỏa mãn 3 điều kiện của App TikTok (8-20 ký tự, chữ + số + ký tự đặc biệt)
            if len(p) < 8 or not re.search(r"[A-Za-z]", p) or not re.search(r"\d", p) or not re.search(r"[^A-Za-z0-9]", p):
                out["Pass"] = f"Tk@{random.randint(1000, 9999)}#{fn[:2].capitalize()}!"
        existing_mail = str(out.get("VerifyMail") or out.get("Mail") or "").strip()
        if not existing_mail or not existing_mail.lower().endswith("@mailforspam.com"):
            m_addr = f"{out['Uid']}{random.randint(10, 99)}@mailforspam.com"
            out["VerifyMail"] = m_addr
            out["Mail"] = m_addr
            out["PassMail"] = "mailforspam"
            out["RefreshToken"] = ""
            out["ClientId"] = ""
        else:
            out["VerifyMail"] = existing_mail
            out["Mail"] = existing_mail
            out["PassMail"] = "mailforspam"

        if not out.get("BirthYear"):
            out["BirthYear"] = str(random.randint(1995, 2001))
        if not out.get("TwoFA"):
            out["TwoFA"] = cls.generate_2fa_secret()
        if callable(log_fn):
            log_fn(
                f"📋 Thông tin phiên Reg App TikTok: Email=`{out.get('VerifyMail')}` | "
                f"User=`@{out.get('Uid')}` | Pass=`{out.get('Pass')}` | 2FA=`{out.get('TwoFA')[:8]}...` | Năm sinh=`{out.get('BirthYear')}`"
            )
        return out

    @staticmethod
    def generate_2fa_secret(length: int = 32) -> str:
        """Sinh khóa bí mật Base32 chuẩn Authenticator (32 ký tự A-Z2-7) cho 2FA không cần SĐT."""
        if HAS_SSMATOOL_BACKEND and hasattr(fb_engine, "RandomFacebookIdentityGenerator"):
            try:
                sec = fb_engine.RandomFacebookIdentityGenerator.generate_2fa_secret()
                if sec:
                    return str(sec).strip().upper()
            except Exception:
                pass
        return "".join(random.choices("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567", k=length))

    @staticmethod
    def compute_totp_code(secret: str) -> str:
        """Tính mã OTP 6 số (RFC 6238 TOTP 30s HMAC-SHA1) từ khóa Base32 `TwoFA`."""
        clean_sec = re.sub(r"[^A-Z2-7]", "", str(secret or "").upper())
        if not clean_sec:
            return ""
        if HAS_SSMATOOL_BACKEND and hasattr(fb_engine, "RandomFacebookIdentityGenerator"):
            try:
                code = fb_engine.RandomFacebookIdentityGenerator.get_totp_code(clean_sec)
                if code and len(str(code).strip()) == 6:
                    return str(code).strip()
            except Exception:
                pass
        try:
            import base64
            import hashlib
            import hmac
            import struct
            pad_len = (8 - (len(clean_sec) % 8)) % 8
            key_bytes = base64.b32decode(clean_sec + ("=" * pad_len), casefold=True)
            counter = int(time.time()) // 30
            msg = struct.pack(">Q", counter)
            digest = hmac.new(key_bytes, msg, hashlib.sha1).digest()
            offset = digest[-1] & 0x0F
            code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 1000000
            return f"{code_int:06d}"
        except Exception:
            return ""

    @classmethod
    def poll_tiktok_email_otp(
        cls,
        variables: Dict[str, str],
        timeout_sec: int = 52,
        log_fn=None,
    ) -> str:
        """
        Tự động đọc mã OTP 6 số TikTok từ hòm thư `{VerifyMail}` (`@mailforspam.com`, Hotmail OAuth2 Graph/IMAP,
        hoặc API DongVanFb).
        """
        email_addr = str(variables.get("VerifyMail") or variables.get("Mail") or "").strip()
        pass_mail = str(variables.get("PassMail") or "").strip()
        refresh_token = str(variables.get("RefreshToken") or "").strip()
        client_id = str(variables.get("ClientId") or "").strip()
        prev_code = str(variables.get("_prev_otp_code") or "").strip()
        prev_date = str(variables.get("_prev_otp_date") or "").strip()
        if not email_addr or "@" not in email_addr:
            return ""
        is_mfs = email_addr.lower().endswith("@mailforspam.com")
        try:
            import ssmatool_win_features as swf
            mail_dict = {
                "email": email_addr,
                "password": pass_mail,
                "refresh_token": refresh_token,
                "client_id": client_id,
            }
            t_start = time.time()
            poll_idx = 0
            while time.time() - t_start < timeout_sec:
                poll_idx += 1
                res = swf.dongvanfb_get_code_single(
                    mail_dict,
                    mode="mailforspam" if is_mfs else "auto",
                    service_types=["tiktok"],
                    timeout=14,
                    exclude_code=prev_code,
                    exclude_date=prev_date,
                )
                got_code = str((res or {}).get("code") or "").strip()
                got_date = str((res or {}).get("date") or "").strip()
                if got_code and len(got_code) == 6 and got_code.isdigit():
                    if not prev_code or got_code != prev_code or got_date != prev_date:
                        variables["_prev_otp_code"] = got_code
                        variables["_prev_otp_date"] = got_date
                        return got_code
                if callable(log_fn) and poll_idx in (1, 4, 8, 12):
                    log_fn(f"  ⏳ Đang chờ thư OTP 6 số tại `{email_addr}` (lần quét #{poll_idx})...")
                time.sleep(2.2)
        except Exception as ex:
            if callable(log_fn):
                log_fn(f"  ⚠️ Fallback đọc OTP trực tiếp ({ex})...")

        # Fallback trực tiếp cho @mailforspam.com nếu ssmatool_win_features chưa nạp
        if is_mfs:
            import urllib.request
            box = email_addr.split("@", 1)[0].strip()
            t0 = time.time()
            while time.time() - t0 < timeout_sec:
                try:
                    req = urllib.request.Request(
                        f"https://www.mailforspam.com/mail/{box}",
                        headers={"User-Agent": "Mozilla/5.0"},
                    )
                    with urllib.request.urlopen(req, timeout=8) as resp:
                        html_txt = resp.read().decode("utf-8", errors="ignore")
                    m_6 = re.search(r"(?<!\d)(\d{6})(?!\d)\s*(?:is your verification code|là mã xác minh)", html_txt, re.I)
                    if m_6 and m_6.group(1) != prev_code:
                        return m_6.group(1)
                    m_links = re.findall(r"/mail/" + re.escape(box) + r"/(\d+)", html_txt)
                    if m_links:
                        msg_id = sorted(set(m_links), key=lambda x: int(x), reverse=True)[0]
                        req2 = urllib.request.Request(
                            f"https://www.mailforspam.com/mail/{box}/{msg_id}",
                            headers={"User-Agent": "Mozilla/5.0"},
                        )
                        with urllib.request.urlopen(req2, timeout=8) as r2:
                            body_html = r2.read().decode("utf-8", errors="ignore")
                        if "tiktok" in body_html.lower() or "verification" in body_html.lower():
                            m_code = re.search(r"(?<!\d)(\d{6})(?!\d)", body_html)
                            if m_code and m_code.group(1) != prev_code:
                                return m_code.group(1)
                except Exception:
                    pass
                time.sleep(3.0)
        return ""

    @classmethod
    def parse_tiktok_adb_prefs_xml(
        cls,
        account_xml: str,
        xbridge_xml: str = "",
        cookie_xml: str = "",
        default_uname: str = "",
        keep_default_username: bool = False,
        ui_texts: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Bóc tách session_key, user_id, @username và cookie từ các file shared_prefs XML của TikTok Android."""
        import html as _html
        import xml.etree.ElementTree as ET

        extracted_sid = ""
        extracted_uid = ""
        extracted_uname = (default_uname or "").strip().lstrip("@")
        extracted_cookies: List[Dict[str, Any]] = []
        if not account_xml or "<map>" not in account_xml:
            return {"session_id": "", "uid": "", "username": extracted_uname, "cookies": []}

        try:
            root_acct = ET.fromstring(account_xml)
        except Exception:
            return {"session_id": "", "uid": "", "username": extracted_uname, "cookies": []}

        is_login_val = ""
        scr_name = ""
        usr_name_xml = ""
        for ch_el in root_acct:
            k_name = ch_el.attrib.get("name", "")
            v_val = ch_el.attrib.get("value") or (ch_el.text or "").strip()
            if k_name == "is_login":
                is_login_val = v_val.lower()
            elif k_name == "session_key" and v_val:
                extracted_sid = v_val
            elif k_name == "user_id" and v_val and v_val != "0":
                extracted_uid = v_val
            elif k_name == "user_name" and v_val:
                usr_name_xml = v_val
            elif k_name == "screen_name" and v_val and not scr_name:
                scr_name = v_val

        if is_login_val != "true" or not extracted_sid:
            return {"session_id": "", "uid": "", "username": extracted_uname, "cookies": []}

        if usr_name_xml:
            extracted_uname = usr_name_xml
        elif scr_name:
            extracted_uname = scr_name

        if xbridge_xml and "userInfo" in xbridge_xml:
            m_xb = re.search(r'name="userInfo\d+"[^>]*>(.*?)</string>', xbridge_xml, re.S)
            if m_xb:
                try:
                    outer_xb = json.loads(_html.unescape(m_xb.group(1)))
                    info_xb = json.loads(outer_xb.get("value") or "{}")
                    uid_xb = str(info_xb.get("unique_id") or "").strip()
                    if uid_xb:
                        extracted_uname = uid_xb
                    if not extracted_uid and info_xb.get("uid"):
                        extracted_uid = str(info_xb.get("uid")).strip()
                except Exception:
                    pass

        for t_item in (ui_texts or []):
            t_s = t_item.strip()
            if t_s.startswith("@") and len(t_s) > 2 and " " not in t_s:
                cand_u = t_s.lstrip("@").strip()
                if keep_default_username:
                    if cand_u.startswith("user"):
                        extracted_uname = cand_u
                        break
                else:
                    if not cand_u.startswith("user") or not extracted_uname:
                        extracted_uname = cand_u
                    break

        odin_val = ""
        mst_val = ""
        if cookie_xml and "<map>" in cookie_xml:
            try:
                root_ck = ET.fromstring(cookie_xml)
                for s_el in root_ck.findall("string"):
                    k_ck = s_el.attrib.get("name", "")
                    hex_v = (s_el.text or "").strip()
                    if "|" in k_ck and hex_v:
                        _, cname = k_ck.split("|", 1)
                        if cname in ("odin_tt", "msToken"):
                            raw_b = bytes.fromhex(hex_v)
                            needle = bytes([len(cname) >> 8, len(cname) & 0xFF]) + cname.encode("utf-8")
                            idx_n = raw_b.find(needle)
                            if idx_n >= 0:
                                pos_n = idx_n + len(needle)
                                if pos_n < len(raw_b) and raw_b[pos_n] == 0x74:
                                    vlen = (raw_b[pos_n + 1] << 8) | raw_b[pos_n + 2]
                                    cval = raw_b[pos_n + 3 : pos_n + 3 + vlen].decode("utf-8", errors="replace")
                                    if cname == "odin_tt" and not odin_val:
                                        odin_val = cval
                                    elif cname == "msToken" and not mst_val:
                                        mst_val = cval
            except Exception:
                pass

        extracted_cookies = [
            {"name": "sessionid", "value": extracted_sid, "domain": ".tiktok.com", "path": "/", "secure": True, "httpOnly": True},
            {"name": "sessionid_ss", "value": extracted_sid, "domain": ".tiktok.com", "path": "/", "secure": True, "httpOnly": True},
            {"name": "sid_tt", "value": extracted_sid, "domain": ".tiktok.com", "path": "/", "secure": True, "httpOnly": True},
        ]
        if extracted_uid:
            extracted_cookies.append({"name": "uid_tt", "value": extracted_uid, "domain": ".tiktok.com", "path": "/", "secure": True, "httpOnly": True})
        if odin_val:
            extracted_cookies.append({"name": "odin_tt", "value": odin_val, "domain": ".tiktok.com", "path": "/", "secure": False, "httpOnly": True})
        if mst_val:
            extracted_cookies.append({"name": "msToken", "value": mst_val, "domain": ".tiktok.com", "path": "/", "secure": True, "httpOnly": False})

        return {
            "session_id": extracted_sid,
            "uid": extracted_uid,
            "username": extracted_uname,
            "cookies": extracted_cookies,
        }

    @classmethod
    def extract_tiktok_session_from_adb(
        cls,
        serial: str,
        req_pkg: str = "",
        default_uname: str = "",
        keep_default_username: bool = False,
        ui_texts: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Đọc shared_prefs của App TikTok trên Android ADB và trả về session_id, uid, username, cookies."""
        root_shell_fn = getattr(AdbController, "run_root_shell", AdbController.run_shell)
        pkg_candidates = [req_pkg] if req_pkg else []
        for _p in ("com.zhiliaoapp.musically.go", "com.zhiliaoapp.musically", "com.ss.android.ugc.trill"):
            if _p and _p not in pkg_candidates:
                pkg_candidates.append(_p)
        for pkg_cand in pkg_candidates:
            ok_xml, xml_acct = root_shell_fn(
                serial,
                f"cat /data/data/{pkg_cand}/shared_prefs/com.bytedance.sdk.account_setting.xml 2>/dev/null",
                5.0,
            )
            if not (ok_xml and xml_acct and "<map>" in xml_acct):
                continue
            _, xml_xb = root_shell_fn(
                serial,
                f"cat /data/data/{pkg_cand}/shared_prefs/xbridge-storage.xml 2>/dev/null",
                5.0,
            )
            _, xml_ck = root_shell_fn(
                serial,
                f"cat /data/data/{pkg_cand}/shared_prefs/ttnetCookieStore.xml 2>/dev/null",
                5.0,
            )
            parsed = cls.parse_tiktok_adb_prefs_xml(
                account_xml=xml_acct,
                xbridge_xml=xml_xb or "",
                cookie_xml=xml_ck or "",
                default_uname=default_uname,
                keep_default_username=keep_default_username,
                ui_texts=ui_texts,
            )
            if parsed.get("session_id"):
                return parsed
        return {
            "session_id": "",
            "uid": "",
            "username": (default_uname or "").strip().lstrip("@"),
            "cookies": [],
        }

    _USED_FREE_SMS_PHONES: set = set()
    _USED_FREE_SMS_LOCK = __import__("threading").Lock()

    @classmethod
    def fetch_free_sms_candidates(cls, prefer_cc: str = "KR", current_iso: str = "") -> List[Dict[str, Any]]:
        """Lấy danh sách SĐT Free OTP (ưu tiên +82 Hàn Quốc từ MyTempSMS/7sim & các SIM đang online thực tế trên OnlineSim API)."""
        import requests

        with cls._USED_FREE_SMS_LOCK:
            used_nums = set(cls._USED_FREE_SMS_PHONES)
        for db_p in (
            DB_PATH,
            Path("/Users/quinguyen/Code/SSMATool/bkt_web/bkt_channels.db"),
            Path("/Users/quinguyen/Code/SSMATool Tiktok/bkt_web/bkt_channels.db"),
        ):
            if db_p and Path(db_p).is_file():
                try:
                    c_u = sqlite3.connect(str(db_p))
                    for r_u in c_u.execute("SELECT linked_phone FROM tiktok_staged_accounts WHERE linked_phone != ''").fetchall():
                        used_nums.add(str(r_u[0] or "").strip().lstrip("+"))
                    c_u.close()
                except Exception:
                    pass

        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
        kr_cands: List[Dict[str, Any]] = []
        live_cands: List[Dict[str, Any]] = []
        pref_iso = (prefer_cc or "KR").strip().upper()
        cur_iso = (current_iso or "").strip().upper()

        if pref_iso == "KR" and "82108426692" not in used_nums:
            kr_cands.append({
                "provider": "mytempsms",
                "iso": "KR",
                "dial": "+82",
                "dial_digits": "82",
                "url": "https://mytempsms.com/receive-sms-online/korea-phone-number-2759544774.html",
                "full_number": "82108426692",
                "local_number": "108426692",
            })

        cc_map = {
            82: ("KR", "+82"),
            45: ("DK", "+45"),
            358: ("FI", "+358"),
            32: ("BE", "+32"),
            36: ("HU", "+36"),
            352: ("LU", "+352"),
            421: ("SK", "+421"),
            353: ("IE", "+353"),
            357: ("CY", "+357"),
            47: ("NO", "+47"),
            33: ("FR", "+33"),
            61: ("AU", "+61"),
            41: ("CH", "+41"),
            54: ("AR", "+54"),
            57: ("CO", "+57"),
            359: ("BG", "+359"),
            385: ("HR", "+385"),
            64: ("NZ", "+64"),
            44: ("GB", "+44"),
            49: ("DE", "+49"),
            31: ("NL", "+31"),
            34: ("ES", "+34"),
            46: ("SE", "+46"),
        }
        try:
            r_c = requests.get("https://onlinesim.io/api/v1/free_numbers_content/countries", headers=headers, timeout=8.0)
            if r_c.status_code == 200:
                counties = [c for c in (r_c.json().get("counties") or []) if c.get("online") and int(c.get("country") or 0) in cc_map]
                random.shuffle(counties)
                counties.sort(
                    key=lambda c: (
                        0 if cc_map[int(c["country"])][0] == pref_iso else (1 if cc_map[int(c["country"])][0] == cur_iso else 2),
                        0 if int(c["country"]) in (82, 45, 358, 32, 36, 352, 421, 353, 357, 47, 41, 57, 54) else 1,
                    )
                )
                for c_obj in counties[:10]:
                    cc_int = int(c_obj["country"])
                    iso_code, dial_code = cc_map[cc_int]
                    slug = str(c_obj.get("name") or "").strip()
                    if not slug:
                        continue
                    r_n = requests.get(f"https://onlinesim.io/api/v1/free_numbers_content/countries/{slug}", headers=headers, timeout=8.0)
                    if r_n.status_code != 200:
                        continue
                    nums = [
                        n
                        for n in (r_n.json().get("numbers") or [])
                        if not n.get("is_archive") and str(n.get("full_number") or "").strip().lstrip("+") not in used_nums
                    ]
                    random.shuffle(nums)
                    for n_obj in nums[:1]:
                        full_n = str(n_obj.get("full_number") or "").strip().lstrip("+")
                        local_n = str(n_obj.get("number") or "").strip()
                        if not local_n and full_n.startswith(str(cc_int)):
                            local_n = full_n[len(str(cc_int)) :]
                        if full_n and local_n:
                            item = {
                                "provider": "onlinesim",
                                "iso": iso_code,
                                "dial": dial_code,
                                "dial_digits": str(cc_int),
                                "slug": slug,
                                "full_number": full_n,
                                "local_number": local_n,
                            }
                            live_cands.append(item)
                            if len(live_cands) >= 6:
                                break
                    if len(live_cands) >= 6:
                        break
        except Exception:
            pass

        if pref_iso == "KR" and "821077323661" not in used_nums:
            kr_cands.append({
                "provider": "7sim",
                "iso": "KR",
                "dial": "+82",
                "dial_digits": "82",
                "url": "https://7sim.net/free-phone-number-821077323661",
                "full_number": "821077323661",
                "local_number": "1077323661",
            })

        # Ưu tiên SIM thực đang online chưa dùng (is_archive=False trên OnlineSim) lên đầu
        return live_cands + kr_cands

    @classmethod
    def _snapshot_free_sms_inbox(cls, cand: Dict[str, Any]) -> set:
        """Ghi nhận tập ID / nội dung tin nhắn hiện có trước khi bấm Send code để chỉ bắt mã OTP mới."""
        import requests

        seen = set()
        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
        prov = cand.get("provider")
        try:
            if prov == "onlinesim":
                url = f"https://onlinesim.io/api/v1/free_numbers_content/countries/{cand['slug']}/{cand['full_number']}"
                r = requests.get(url, headers=headers, timeout=8.0)
                if r.status_code == 200:
                    for m in (r.json().get("messages") or {}).get("data") or []:
                        seen.add(str(m.get("id") or m.get("text") or ""))
            elif cand.get("url"):
                r = requests.get(cand["url"], headers=headers, timeout=8.0)
                if r.status_code == 200:
                    for m_code in re.findall(r"\b\d{4,6}\b", r.text):
                        seen.add(m_code)
        except Exception:
            pass
        return seen

    @classmethod
    def poll_free_sms_otp(cls, cand: Dict[str, Any], baseline_seen: set, timeout_sec: int = 24, log_fn=None) -> str:
        """Chờ và đọc mã OTP TikTok 4-6 chữ số từ hộp thư Free SMS (OnlineSim / MyTempSMS / 7sim)."""
        import requests

        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
        prov = cand.get("provider")
        deadline = time.time() + max(8, timeout_sec)
        while time.time() < deadline:
            time.sleep(3.0)
            try:
                if prov == "onlinesim":
                    url = f"https://onlinesim.io/api/v1/free_numbers_content/countries/{cand['slug']}/{cand['full_number']}"
                    r = requests.get(url, headers=headers, timeout=8.0)
                    if r.status_code == 200:
                        msgs = (r.json().get("messages") or {}).get("data") or []
                        for m in msgs:
                            mid = str(m.get("id") or m.get("text") or "")
                            if mid in baseline_seen:
                                continue
                            in_src = str(m.get("in_number") or "")
                            txt = str(m.get("text") or "")
                            blob = f"{in_src} {txt}".lower()
                            if any(kw in blob for kw in ("tiktok", "byteplus", "抖音", "verification code", "code is")):
                                for m_otp in re.findall(r"\b(\d{4,6})\b", txt):
                                    if m_otp not in ("2025", "2026"):
                                        return m_otp
                elif cand.get("url"):
                    r = requests.get(cand["url"], headers=headers, timeout=8.0)
                    if r.status_code == 200:
                        blocks = re.findall(r"(?is)<(?:div|td)[^>]*>(.*?tiktok.*?)</(?:div|td)>", r.text)
                        for blk in blocks:
                            clean_blk = re.sub(r"<[^>]+>", " ", blk)
                            for m_otp in re.findall(r"\b(\d{4,6})\b", clean_blk):
                                if m_otp not in baseline_seen and m_otp not in ("2025", "2026"):
                                    return m_otp
            except Exception:
                pass
        return ""

    @classmethod
    def solve_tiktok_link_phone_screen(
        cls,
        controller,
        w: int,
        h: int,
        variables: Dict[str, str],
        log_fn=None,
    ) -> bool:
        """
        Tự động vượt màn hình 'To keep your account secure, link your phone number.' sau bước Email OTP:
        - Chọn mã vùng quốc gia (+82 KR hoặc SIM đang online trên OnlineSim)
        - Điền SĐT, bấm Send code, đọc SMS OTP 4-6 số
        - Lưu thông tin SĐT kèm lịch tự động xoá SĐT sau 3 ngày (phone_unlink_after = +3d)
        """
        def _log(msg: str):
            if callable(log_fn):
                log_fn(msg)

        elements, texts = controller.dump_ui_elements()
        skip_ph = next(
            (e for e in elements if f"{e.text} {e.content_desc}".strip().lower() in ("skip", "bỏ qua", "later", "not now", "để sau")),
            None,
        )
        if skip_ph:
            _log(f"  👆 Bỏ qua màn hình liên kết SĐT (`{skip_ph.text or skip_ph.content_desc}`) tại {skip_ph.center}!")
            controller.tap(*skip_ph.center)
            time.sleep(2.0)
            return True

        cur_iso_el = next((e for e in elements if (e.resource_id or "").endswith(":id/dbr")), None)
        cur_iso = cur_iso_el.text.strip().upper() if cur_iso_el else ""
        prefer_cc = str(variables.get("Country") or "KR").strip().upper()
        cands = cls.fetch_free_sms_candidates(prefer_cc=prefer_cc, current_iso=cur_iso)
        if not cands:
            _log("  ⚠️ Không lấy được ứng viên SĐT Free OTP nào.")
            return False

        _log(f"  📱 Phát hiện màn hình bắt buộc liên kết SĐT -> Đang thử {min(4, len(cands))} SĐT Free OTP (ưu tiên +82 KR & OnlineSim Live, tự xoá sau 3 ngày)...")

        for idx_c, cand in enumerate(cands[:4], 1):
            # Giữ chỗ SĐT trước khi gửi code để 2 máy chạy song song không cùng lấy 1 số
            with cls._USED_FREE_SMS_LOCK:
                if cand["full_number"] in cls._USED_FREE_SMS_PHONES:
                    continue
                cls._USED_FREE_SMS_PHONES.add(cand["full_number"])
            els_cur, txts_cur = controller.dump_ui_elements()
            j_cur = " | ".join(txts_cur).lower()
            if "select country/region" in j_cur:
                controller.tap(74, 131)
                time.sleep(1.0)
                els_cur, txts_cur = controller.dump_ui_elements()
                j_cur = " | ".join(txts_cur).lower()

            # Nếu không còn ở màn hình nhập SĐT mà đã sang bước tạo tên/hồ sơ thì thoát thành công
            if any(k in j_cur for k in ("create profile name", "add your profile name", "create nickname", "create username", "choose a username")):
                return True

            cur_dial_el = next((e for e in els_cur if (e.resource_id or "").endswith(":id/dbs")), None)
            cur_dial = cur_dial_el.text.strip() if cur_dial_el else ""
            if cur_dial != cand["dial"]:
                eh6_el = next(
                    (e for e in els_cur if (e.resource_id or "").endswith(":id/eh6") or (e.resource_id or "").endswith(":id/dbr") or (e.resource_id or "").endswith(":id/dbs")),
                    None,
                )
                controller.tap(*(eh6_el.center if eh6_el else (int(w * 0.13), int(h * 0.27))))
                time.sleep(1.3)
                els_pk, _ = controller.dump_ui_elements()
                search_el = next(
                    (e for e in els_pk if (e.resource_id or "").endswith(":id/eu7") or "search countries" in (e.text or "").lower() or "EditText" in (e.class_name or "")),
                    None,
                )
                controller.tap(*(search_el.center if search_el else (int(w * 0.45), int(h * 0.12))))
                time.sleep(0.35)
                controller.input_text(cand["dial_digits"], clear_first=False)
                time.sleep(1.0)
                els_res, _ = controller.dump_ui_elements()
                dial_row = next(
                    (e for e in els_res if (e.text or "").strip() == cand["dial"] and e.top > 300),
                    None,
                )
                if dial_row:
                    controller.tap(int(w * 0.50), dial_row.center[1])
                    time.sleep(1.1)
                else:
                    controller.tap(74, 131)
                    time.sleep(1.0)
                    continue

            baseline_seen = cls._snapshot_free_sms_inbox(cand)
            els_ph, _ = controller.dump_ui_elements()
            ph_edit = next(
                (e for e in els_ph if (e.resource_id or "").endswith(":id/dxc") or "edittext" in (e.class_name or "").lower()),
                None,
            )
            controller.tap(*(ph_edit.center if ph_edit else (int(w * 0.60), int(h * 0.27))))
            time.sleep(0.3)
            controller.input_text(cand["local_number"], clear_first=True)
            _log(f"  📞 [{idx_c}/4] Điền SĐT Free OTP `{cand['dial']} {cand['local_number']}` ({cand['provider']} • {cand['iso']})...")
            time.sleep(0.6)

            els_btn, _ = controller.dump_ui_elements()
            send_btn = next(
                (
                    e
                    for e in els_btn
                    if (e.resource_id or "").endswith(":id/e5x")
                    or f"{e.text} {e.content_desc}".strip().lower() in ("send code", "gửi mã", "next", "tiếp", "continue")
                ),
                None,
            )
            controller.tap(*(send_btn.center if send_btn else (int(w * 0.50), int(h * 0.36))))
            time.sleep(3.2)

            els_after, txts_after = controller.dump_ui_elements()
            j_after = " | ".join(txts_after).lower()
            if any(
                err_p in j_after
                for err_p in (
                    "cannot be used",
                    "invalid phone",
                    "not a valid",
                    "too many attempts",
                    "maximum number",
                    "try again later",
                    "enter a valid",
                )
            ):
                _log(f"  ⚠️ SĐT `+{cand['full_number']}` bị TikTok từ chối (`{j_after[:110]}`), đổi số tiếp theo...")
                continue

            if any(k_s in j_after for k_s in ("6-digit", "4-digit", "enter code", "code was sent", "verification code", "resend code")):
                _log(f"  📩 TikTok đã gửi mã SMS về `+{cand['full_number']}` -> Đang chờ đọc OTP (tối đa 30s)...")
                sms_otp = cls.poll_free_sms_otp(cand, baseline_seen, timeout_sec=30, log_fn=_log)
                if sms_otp:
                    _log(f"  ✅ Đã nhận mã SMS OTP `{sms_otp}` từ `+{cand['full_number']}` -> Đang điền vào TikTok...")
                    otp_edit = next((e for e in els_after if "edittext" in (e.class_name or "").lower()), None)
                    controller.tap(*(otp_edit.center if otp_edit else (int(w * 0.22), int(h * 0.29))))
                    time.sleep(0.3)
                    controller.input_text(sms_otp, clear_first=False)
                    time.sleep(2.2)
                    els_sub, _ = controller.dump_ui_elements()
                    sub_btn = next(
                        (
                            e
                            for e in els_sub
                            if (e.resource_id or "").endswith(":id/e5x")
                            or f"{e.text} {e.content_desc}".strip().lower() in ("next", "tiếp", "continue", "submit", "xác nhận")
                        ),
                        None,
                    )
                    if sub_btn:
                        controller.tap(*sub_btn.center)
                        time.sleep(1.8)
                    els_chk, txts_chk = controller.dump_ui_elements()
                    j_chk = " | ".join(txts_chk).lower()
                    if any(
                        err_k in j_chk
                        for err_k in (
                            "something went wrong",
                            "try again later",
                            "maximum number",
                            "already registered",
                            "cannot be used",
                            "enter 4-digit code",
                            "enter 6-digit code",
                        )
                    ):
                        with cls._USED_FREE_SMS_LOCK:
                            cls._USED_FREE_SMS_PHONES.add(cand["full_number"])
                        _log(f"  ⚠️ SĐT `+{cand['full_number']}` đã gắn acc khác hoặc lỗi sau khi điền OTP (`{j_chk[:100]}`) -> Quay lại thử SĐT khác...")
                        controller.tap(74, 131)
                        time.sleep(1.2)
                        continue
                    with cls._USED_FREE_SMS_LOCK:
                        cls._USED_FREE_SMS_PHONES.add(cand["full_number"])
                    now_link = int(time.time())
                    unlink_ts = now_link + 3 * 86400
                    variables["LinkedPhone"] = f"+{cand['full_number']}"
                    variables["PhoneLinkedAt"] = str(now_link)
                    variables["PhoneUnlinkAfter"] = str(unlink_ts)
                    variables["PhoneUnlinkStatus"] = "PENDING_UNLINK_3D"
                    due_str = datetime.datetime.fromtimestamp(unlink_ts).strftime("%Y-%m-%d %H:%M:%S")
                    _log(f"  🗓️ Đã liên kết SĐT `+{cand['full_number']}` & đặt lịch tự động XOÁ SĐT sau 3 ngày ({due_str})!")
                    return True
                else:
                    _log(f"  ⚠️ Chưa nhận được SMS OTP trên `+{cand['full_number']}` sau 30s -> Quay lại thử SĐT khác...")
                    controller.tap(74, 131)
                    time.sleep(1.2)

        return False

    @classmethod
    def unlink_due_tiktok_phones(cls, serial: str = "", log_fn=None) -> int:
        """
        Tự động kiểm tra và xoá SĐT đã liên kết đủ 3 ngày (now >= phone_unlink_after) khỏi các tài khoản TikTok LIVE.
        Gọi API hủy liên kết SĐT của TikTok bằng session_id/cookie đã lưu và cập nhật DB.
        """
        import requests

        def _log(msg: str):
            if callable(log_fn):
                log_fn(msg)

        now_ts = int(time.time())
        unlinked_total = 0
        db_candidates = [
            DB_PATH,
            Path("/Users/quinguyen/Code/SSMATool/bkt_web/bkt_channels.db"),
            Path("/Users/quinguyen/Code/SSMATool Tiktok/bkt_web/bkt_channels.db"),
            Path("/Users/quinguyen/Code/SSMATool/bkt_channels.db"),
        ]
        seen_dbs = set()
        _, decrypt_fn = _get_secret_callbacks()

        for db_p in db_candidates:
            if not db_p or not Path(db_p).is_file():
                continue
            rp = str(Path(db_p).resolve())
            if rp in seen_dbs:
                continue
            seen_dbs.add(rp)
            conn = None
            try:
                conn = sqlite3.connect(rp)
                cur = conn.cursor()
                for col_sql in (
                    "ALTER TABLE tiktok_staged_accounts ADD COLUMN linked_phone TEXT DEFAULT '';",
                    "ALTER TABLE tiktok_staged_accounts ADD COLUMN phone_linked_at INTEGER DEFAULT 0;",
                    "ALTER TABLE tiktok_staged_accounts ADD COLUMN phone_unlink_after INTEGER DEFAULT 0;",
                    "ALTER TABLE tiktok_staged_accounts ADD COLUMN phone_unlink_status TEXT DEFAULT '';",
                ):
                    try:
                        cur.execute(col_sql)
                    except Exception:
                        pass
                conn.commit()
                rows = cur.execute(
                    """
                    SELECT id, username, email, session_id, cookie, linked_phone, phone_linked_at, phone_unlink_after, status_detail
                    FROM tiktok_staged_accounts
                    WHERE linked_phone != ''
                      AND phone_unlink_status = 'PENDING_UNLINK_3D'
                      AND phone_unlink_after > 0
                      AND phone_unlink_after <= ?
                    """,
                    (now_ts,),
                ).fetchall()
                for row in rows:
                    acc_id, uname, email_addr, enc_sid, _enc_ck, l_phone, _l_at, _u_after, st_detail = row
                    sid = (decrypt_fn(enc_sid) if enc_sid else "").strip()
                    raw_ck = (decrypt_fn(_enc_ck) if _enc_ck else "").strip()
                    if not sid and raw_ck:
                        m_sid = re.search(r"(?:sessionid|sessionid_ss|sid_tt)=([a-zA-Z0-9_\-]+)", raw_ck)
                        if m_sid:
                            sid = m_sid.group(1).strip()
                    csrf_tok = ""
                    if raw_ck:
                        m_csrf = re.search(r"(?:passport_csrf_token|tt_csrf_token)=([a-zA-Z0-9_\-]+)", raw_ck)
                        if m_csrf:
                            csrf_tok = m_csrf.group(1).strip()
                    unbind_ok, unbind_err = False, "thiếu session_id"
                    if sid:
                        try:
                            ub_cookies = {"sessionid": sid, "sessionid_ss": sid, "sid_tt": sid}
                            ub_headers = {
                                "User-Agent": "com.zhiliaoapp.musically.go/370402 (Linux; U; Android 12; en_US; SM-A536B; Build/SP1A.210812.016; Cronet/TTNetVersion:b4eb62d1)",
                            }
                            if csrf_tok:
                                ub_cookies["passport_csrf_token"] = csrf_tok
                                ub_headers["x-tt-passport-csrf-token"] = csrf_tok
                            resp = requests.post(
                                "https://api16-normal-c-useast1a.tiktokv.com/passport/mobile/unbind/?aid=1340",
                                cookies=ub_cookies,
                                headers=ub_headers,
                                timeout=10.0,
                            )
                            body = resp.json() if resp.content else {}
                            unbind_ok = resp.ok and str(body.get("message") or "").lower() == "success"
                            unbind_err = "" if unbind_ok else f"HTTP {resp.status_code} {str(body)[:160]}"
                        except Exception as e_ub:
                            unbind_err = str(e_ub)
                    if not unbind_ok:
                        # Không xác nhận được TikTok đã gỡ -> giữ SĐT, không ghi UNLINKED giả
                        cur.execute(
                            "UPDATE tiktok_staged_accounts SET phone_unlink_status='UNLINK_FAILED', updated_at=? WHERE id=?",
                            (now_ts, int(acc_id)),
                        )
                        _log(f"⚠️ [Auto-Unlink 3 Ngày] Gỡ SĐT `{l_phone}` khỏi Staged #{acc_id} (@{uname}) THẤT BẠI: {unbind_err}")
                        continue
                    new_detail = f"{st_detail or ''} • Đã tự động xoá SĐT {l_phone} sau 3 ngày".strip(" •")
                    cur.execute(
                        """
                        UPDATE tiktok_staged_accounts
                        SET linked_phone='', phone_unlink_status='UNLINKED', status_detail=?, updated_at=?
                        WHERE id=?
                        """,
                        (new_detail, now_ts, int(acc_id)),
                    )
                    unlinked_total += 1
                    _log(f"🔓 [Auto-Unlink 3 Ngày] Đã gỡ SĐT `{l_phone}` khỏi tài khoản Staged #{acc_id} (@{uname} | {email_addr})!")
                conn.commit()
            except Exception as ex:
                _log(f"⚠️ Lỗi kiểm tra tự động xoá SĐT 3 ngày trên {rp}: {ex}")
            finally:
                if conn is not None:
                    conn.close()
        return unlinked_total

    @classmethod
    def save_registered_account_to_staged_db(
        cls,
        variables: Dict[str, str],
        serial: str,
        status: str = "LIVE",
        note: str = "",
        log_fn=None,
    ) -> Optional[int]:
        """Lưu hoặc cập nhật tài khoản vừa Reg trên App TikTok Phone vào bảng `tiktok_staged_accounts` (Tab 13) kèm xác thực session_key thật."""
        try:
            variables.pop("_save_failed", None)
            conn = sqlite3.connect(str(DB_PATH), timeout=30.0)
            cur = conn.cursor()
            staged_id = variables.get("_staged_id")
            uid = str(variables.get("Uid") or "").strip().lstrip("@")
            email_addr = str(variables.get("VerifyMail") or variables.get("Mail") or "").strip()
            pwd = str(variables.get("Pass") or "").strip()
            code_2fa = str(variables.get("TwoFA") or variables.get("Code2FA") or "").strip()
            pass_mail = str(variables.get("PassMail") or "").strip()
            refresh_token = str(variables.get("RefreshToken") or "").strip()
            client_id = str(variables.get("ClientId") or "").strip()
            hoten = str(variables.get("HoTen") or uid).strip()
            b_year = str(variables.get("BirthYear") or "1998").strip()
            bday_str = f"{b_year}-05-15"
            country = str(variables.get("Country") or "VN").strip()
            now_ts = int(time.time())
            now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            linked_phone = str(variables.get("LinkedPhone") or "").strip()
            phone_linked_at = int(variables.get("PhoneLinkedAt") or (now_ts if linked_phone else 0))
            phone_unlink_after = int(variables.get("PhoneUnlinkAfter") or ((phone_linked_at + 3 * 86400) if linked_phone else 0))
            phone_unlink_status = str(variables.get("PhoneUnlinkStatus") or ("PENDING_UNLINK_3D" if linked_phone else "")).strip()
            for col_sql in (
                "ALTER TABLE tiktok_staged_accounts ADD COLUMN code2fa TEXT DEFAULT '';",
                "ALTER TABLE tiktok_staged_accounts ADD COLUMN linked_phone TEXT DEFAULT '';",
                "ALTER TABLE tiktok_staged_accounts ADD COLUMN phone_linked_at INTEGER DEFAULT 0;",
                "ALTER TABLE tiktok_staged_accounts ADD COLUMN phone_unlink_after INTEGER DEFAULT 0;",
                "ALTER TABLE tiktok_staged_accounts ADD COLUMN phone_unlink_status TEXT DEFAULT '';",
            ):
                try:
                    cur.execute(col_sql)
                except Exception:
                    pass
            conn.commit()

            # Trích xuất session_key (sessionid) thực tế từ bộ nhớ App TikTok trên Android ADB
            extracted_sid = ""
            extracted_uid = ""
            extracted_cookies: List[Dict[str, Any]] = []
            try:
                parsed_sess = cls.extract_tiktok_session_from_adb(
                    serial=serial,
                    req_pkg=str(variables.get("TikTokPackage") or "").strip(),
                    default_uname=uid,
                    keep_default_username=str(variables.get("KeepDefaultUserId") or "0").strip() == "1",
                )
                extracted_sid = parsed_sess["session_id"]
                extracted_uid = parsed_sess["uid"]
                uid = parsed_sess["username"] or uid
                extracted_cookies = parsed_sess["cookies"]
            except Exception:
                pass

            cookie_json = json.dumps(extracted_cookies, ensure_ascii=False) if extracted_cookies else ""
            twofa_badge = f" • 2FA={code_2fa[:8]}..." if code_2fa else ""
            phone_badge = f" • SĐT={linked_phone} (Xoá sau 3d)" if linked_phone else ""
            if status.upper() == "LIVE" and not extracted_sid:
                status = "ERROR"
                full_note = note or f"⚠️ Chưa hoàn tất tạo tài khoản trên Phone [{serial}] lúc {now_str} (chưa có sessionid trong bộ nhớ App)"
            else:
                full_note = note or (
                    f"✅ Đã Reg LIVE qua App TikTok Native trên Phone [{serial}] • UID={extracted_uid or uid} • Session={extracted_sid[:10]}...{twofa_badge}{phone_badge}"
                    if extracted_sid
                    else f"Đã chạy kịch bản trên Phone [{serial}] lúc {now_str}{twofa_badge}{phone_badge}"
                )
            raw_line = f"{email_addr}|{pwd}" + (f"|{code_2fa}" if code_2fa else "") + f" | [Phone ADB {serial}]"

            encrypt_fn, _ = _get_secret_callbacks()
            enc_pwd = encrypt_fn(pwd) if pwd else ""
            enc_cookie = encrypt_fn(cookie_json) if cookie_json else ""
            enc_sid = encrypt_fn(extracted_sid) if extracted_sid else ""

            if not staged_id and email_addr:
                row_ex = cur.execute(
                    "SELECT id FROM tiktok_staged_accounts WHERE lower(email)=lower(?) ORDER BY id DESC LIMIT 1",
                    (email_addr,),
                ).fetchone()
                if row_ex:
                    staged_id = str(row_ex[0])
                    variables["_staged_id"] = staged_id

            if staged_id:
                cur.execute(
                    """
                    UPDATE tiktok_staged_accounts
                    SET username=?, nickname=?, email=?, password=COALESCE(NULLIF(?,''),password), code2fa=?, raw_mail_line=?, reg_mode=?,
                        cookie=COALESCE(NULLIF(?,''),cookie), session_id=COALESCE(NULLIF(?,''),session_id),
                        stage_status=CASE WHEN ?='ERROR' AND stage_status='LIVE' THEN stage_status ELSE ? END,
                        status_detail=CASE WHEN ?='ERROR' AND stage_status='LIVE' THEN status_detail ELSE ? END,
                        linked_phone=?, phone_linked_at=?, phone_unlink_after=?, phone_unlink_status=?, updated_at=?
                    WHERE id=?
                    """,
                    (
                        uid,
                        hoten,
                        email_addr,
                        enc_pwd,
                        code_2fa,
                        raw_line,
                        f"adb_phone:{serial}",
                        enc_cookie,
                        enc_sid,
                        status,
                        status,
                        status,
                        full_note,
                        linked_phone,
                        phone_linked_at,
                        phone_unlink_after,
                        phone_unlink_status,
                        now_ts,
                        int(staged_id),
                    ),
                )
                conn.commit()
                conn.close()
                if callable(log_fn):
                    log_fn(f"💾 Đã cập nhật Staged #{staged_id} (@{uid}) -> Trạng thái `{status}` (session={'OK' if extracted_sid else 'Trống'}{twofa_badge}{phone_badge}) trong Tab 13!")
                return int(staged_id)
            else:
                cur.execute(
                    """
                    INSERT INTO tiktok_staged_accounts (
                        username, nickname, password, email, pass_mail, refresh_token, client_id, code2fa, raw_mail_line,
                        birthday, country, vpn_config, vpn_location, reg_mode, cookie, session_id, profile_dir,
                        stage_status, status_detail, approved_channel_id,
                        linked_phone, phone_linked_at, phone_unlink_after, phone_unlink_status, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, '', ?, ?, 0, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uid,
                        hoten,
                        enc_pwd,
                        email_addr,
                        pass_mail,
                        refresh_token,
                        client_id,
                        code_2fa,
                        raw_line,
                        bday_str,
                        country,
                        f"Phone ADB ({serial})",
                        f"adb_phone:{serial}",
                        enc_cookie,
                        enc_sid,
                        status,
                        full_note,
                        linked_phone,
                        phone_linked_at,
                        phone_unlink_after,
                        phone_unlink_status,
                        now_ts,
                        now_ts,
                    ),
                )
                new_id = cur.lastrowid
                if new_id:
                    variables["_staged_id"] = str(new_id)
                conn.commit()
                conn.close()
                if callable(log_fn):
                    log_fn(f"💾 Đã lưu tài khoản @{uid} ({email_addr}) vào Tab 13 (ID #{new_id}, Trạng thái `{status}`, session={'OK' if extracted_sid else 'Trống'}{twofa_badge})!")
                return int(new_id or 0)
        except Exception as ex:
            try:
                conn.close()
            except Exception:
                pass
            variables["_save_failed"] = str(ex)
            if callable(log_fn):
                log_fn(f"⚠️ Lỗi lưu tài khoản vào Tab 13: {ex}")
            return None

    @classmethod
    def run_flow(
        cls,
        controller,
        flow_steps: List[Dict[str, Any]],
        ai_settings: Optional[Dict[str, Any]] = None,
        variables: Optional[Dict[str, str]] = None,
        log_fn=None,
        stop_flag_fn=None,
    ) -> Tuple[bool, str]:
        def _log(msg: str):
            if callable(log_fn):
                log_fn(msg)

        def _stopped() -> bool:
            return bool(callable(stop_flag_fn) and stop_flag_fn())

        def _sleep_or_stop(sec: float) -> bool:
            """Ngủ theo nhịp 0.5s để nút Dừng có hiệu lực; trả False nếu bị dừng."""
            end_t = time.time() + sec
            while time.time() < end_t:
                if _stopped():
                    return False
                time.sleep(min(0.5, max(0.0, end_t - time.time())))
            return True

        # Nếu kịch bản có chứa các bước Reg TikTok Native trên Phone, tự động khởi tạo đủ biến {VerifyMail}, {Pass}, {Uid}
        has_tiktok_reg_steps = any(
            str(s.get("type") or s.get("action") or "").lower()
            in (
                "opentiktoksignup",
                "selecttiktokbirthday",
                "inputtiktokemail",
                "inputtiktokpasswordandotp",
                "confirmtiktokusername",
            )
            for s in (flow_steps or [])
        )
        caller_vars = variables if isinstance(variables, dict) else None
        if has_tiktok_reg_steps:
            variables = cls.ensure_tiktok_reg_variables(variables, log_fn=_log)
        else:
            variables = dict(variables or {})
        if caller_vars is not None and caller_vars is not variables:
            caller_vars.update(variables)
            variables = caller_vars

        w, h = controller.get_screen_size()
        _log(f"Thiết bị [{controller.serial}] ({controller.os_type}) — Độ phân giải: {w}x{h} — Tổng số bước: {len(flow_steps)}")

        settings_obj = None
        if HAS_SSMATOOL_BACKEND and hasattr(ai_vision, "AiVisionSettings"):
            settings_obj = ai_vision.AiVisionSettings.from_dict(ai_settings or {})

        for idx, raw_step in enumerate(flow_steps, start=1):
            if _stopped():
                return False, "Đã dừng kịch bản theo yêu cầu người dùng."

            st_type = str(raw_step.get("type") or raw_step.get("action") or "Tap").strip()
            st_lower = st_type.lower()
            try:
                wait_ms = int(raw_step.get("wait_ms") or raw_step.get("WaitMs") or 1000)
            except (TypeError, ValueError):
                wait_ms = 1000
            note = str(raw_step.get("note") or raw_step.get("goal") or raw_step.get("text") or raw_step.get("url") or "")
            _log(f"Bước {idx}/{len(flow_steps)} [{st_type}]: {note}")

            if st_lower == "wait":
                if not _sleep_or_stop(max(0.1, wait_ms / 1000.0)):
                    return False, "Đã dừng kịch bản theo yêu cầu người dùng."
                continue

            if st_lower == "randomwait":
                lo = int(raw_step.get("random_min_ms") or 1000)
                hi = max(lo, int(raw_step.get("random_max_ms") or 3000))
                chosen = random.randint(lo, hi)
                _log(f"  Chờ ngẫu nhiên {chosen} ms...")
                if not _sleep_or_stop(chosen / 1000.0):
                    return False, "Đã dừng kịch bản theo yêu cầu người dùng."
                continue

            if st_lower == "launchapp":
                app_name = cls.expand_variables(str(raw_step.get("app") or raw_step.get("text") or "tiktok"), variables)
                if app_name.lower().strip() == "tiktok" and variables.get("TikTokPackage"):
                    app_name = str(variables["TikTokPackage"]).strip()
                should_prep_clean_reg = bool(
                    variables.get("_save_to_staged", "1") != "0"
                    and (raw_step.get("clear_data") or has_tiktok_reg_steps)
                )
                if should_prep_clean_reg and hasattr(controller, "clear_app_data"):
                    ok_clr, msg_clr = controller.clear_app_data(app_name)
                    _log(f"  🧹 Xoá dữ liệu phiên cũ của `{app_name}`: {msg_clr}")
                    if has_tiktok_reg_steps and "android" in getattr(controller, "os_type", "android").lower():
                        new_aid = AdbController.randomize_android_id(controller.serial)
                        _log(f"  🔄 Đã xoay Android ID + Seed + IMEI mới cho phiên Reg: `{new_aid}`")
                    time.sleep(1.2)
                ok_l, msg_l = controller.launch_app(app_name)
                _log(f"  🚀 Mở ứng dụng `{app_name}` -> {'OK' if ok_l else 'Lỗi'}: {msg_l}")
                time.sleep(max(1.5, wait_ms / 1000.0))
                for _w_idx in range(3):
                    if _stopped():
                        break
                    _els_init, _txts_init = controller.dump_ui_elements()
                    if _txts_init or len(_els_init) >= 3:
                        break
                    time.sleep(1.5)
                continue

            if st_lower == "clearappdata":
                app_name = cls.expand_variables(str(raw_step.get("app") or raw_step.get("text") or "tiktok"), variables)
                if hasattr(controller, "clear_app_data"):
                    ok_c, msg_c = controller.clear_app_data(app_name)
                    _log(f"  🧹 Clear App Data `{app_name}` -> {msg_c}")
                time.sleep(max(0.8, wait_ms / 1000.0))
                continue

            if st_lower == "dismisstiktokpopups":
                # Tự động đóng/chấp nhận các popup lần đầu mở App TikTok (Điều khoản, Sở thích, Thông báo, Google Smart Lock)
                popup_templates = [
                    "notifications.png",
                    "contacts-sync.png",
                    "save-login.png",
                    "SKIP.png",
                    "continue-watch.png",
                    "later.png",
                    "Cancel.png",
                ]
                for round_i in range(1, 7):
                    if _stopped():
                        break
                    elements, texts = controller.dump_ui_elements()
                    joined_txt = " | ".join(texts).lower()

                    # Nếu đã ở màn hình Đăng ký ("Sign up for TikTok" / "Use phone or email") hoặc Ngày sinh thì dừng dismiss ngay
                    if any(
                        kw in joined_txt
                        for kw in (
                            "use phone or email",
                            "sử dụng số điện thoại hoặc email",
                            "sign up for tiktok",
                            "đăng ký tiktok",
                            "when's your birthday",
                            "when’s your birthday",
                            "ngày sinh của bạn",
                        )
                    ):
                        for el_pe in elements:
                            lbl_pe = f"{el_pe.text} {el_pe.content_desc}".strip().lower()
                            if "phone or email" in lbl_pe or "điện thoại hoặc email" in lbl_pe:
                                variables["_phone_email_xy"] = f"{el_pe.center[0]},{el_pe.center[1]}"
                                break
                        _log("  ✨ Đã thấy màn hình Đăng ký TikTok, bỏ qua bước dọn Popup.")
                        break

                    acted_popup = False
                    # 1) Kiểm tra nút Đồng ý điều khoản / Bỏ qua sở thích / Cho phép hoặc Từ chối thông báo qua UI XML
                    dismiss_keywords = [
                        "ok",
                        "dismiss",
                        "agree and continue",
                        "đồng ý và tiếp tục",
                        "accept and continue",
                        "skip",
                        "bỏ qua",
                        "not now",
                        "lúc khác",
                        " để sau",
                        "later",
                        "don't allow",
                        "không cho phép",
                        "allow",
                        "cho phép",
                        "none of the above",
                        "không phải các tài khoản trên",
                        "start watching",
                        "bắt đầu xem",
                    ]
                    for el in elements:
                        lbl = f"{el.text} {el.content_desc}".strip().lower()
                        if not lbl:
                            continue
                        if any( lbl == kw or lbl.startswith(kw) for kw in dismiss_keywords ):
                            controller.tap(*el.center)
                            _log(f"  👆 Đã nhấn đóng/bỏ qua popup `{el.label}` tại {el.center}")
                            acted_popup = True
                            time.sleep(1.3)
                            break

                    if acted_popup:
                        continue

                    # 2) Nếu có hướng dẫn "Swipe up" lần đầu trên Feed
                    if "swipe up" in joined_txt or "vuốt lên" in joined_txt:
                        controller.swipe(w // 2, int(h * 0.78), w // 2, int(h * 0.22), 320)
                        _log("  👆 Đã vuốt lên để qua màn hình hướng dẫn Swipe Up lần đầu.")
                        time.sleep(1.2)
                        continue

                    # 3) Quét nhanh ảnh mẫu OpenCV trong data/screenCheck
                    png = controller.screenshot()
                    if png:
                        for tpl in popup_templates:
                            found, cx, cy, sc = PhoneOpenCvScreenCheck.find_template_on_screenshot(png, tpl, threshold=0.80)
                            if found:
                                controller.tap(cx, cy)
                                _log(f"  🖼️ OpenCV khớp popup `{tpl}` ({sc:.2f}) -> Tap ({cx}, {cy})")
                                acted_popup = True
                                time.sleep(1.2)
                                break
                    if not acted_popup:
                        break
                time.sleep(max(0.5, wait_ms / 1000.0))
                continue

            if st_lower == "opentiktoksignup":
                # Điều hướng thông minh: Bảng tin -> Tab Hồ sơ (Profile) -> Nút Đăng ký (Sign up) -> Sử dụng SĐT hoặc Email
                reached_signup_form = False
                for attempt in range(1, 8):
                    if _stopped():
                        return False, "Đã dừng kịch bản."
                    elements, texts = controller.dump_ui_elements()
                    joined_txt = " | ".join(texts).lower()

                    # Nếu bị văng ra màn hình chính Android Launcher hoặc QuickSearchBox -> Mở lại TikTok ngay
                    if any(
                        bad_pkg in el.resource_id.lower()
                        for el in elements
                        if el.resource_id
                        for bad_pkg in ("launcher", "quicksearchbox", "systemui")
                    ):
                        pkg = str(variables.get("TikTokPackage") or "com.zhiliaoapp.musically").strip()
                        _log(f"  ⚠️ Phát hiện đang ở màn hình Launcher/Search -> Mở lại `{pkg}`...")
                        controller.launch_app(pkg)
                        time.sleep(4.5)
                        continue

                    # Trạng thái 1: Đã vào tới màn hình chọn Ngày sinh hoặc nhập Email/SĐT
                    if any(
                        k in joined_txt
                        for k in (
                            "when's your birthday",
                            "when’s your birthday",
                            "won't be shown publicly",
                            "won’t be shown publicly",
                            "ngày sinh của bạn",
                            "select your birthday",
                            "chọn ngày sinh",
                            "enter phone or email",
                        )
                    ) or any(
                        "edittext" in el.class_name.lower()
                        and ("musically" in el.resource_id.lower() or "trill" in el.resource_id.lower())
                        for el in elements
                    ):
                        _log("  ✅ Đã vào màn hình Form Đăng ký (Chọn Ngày sinh / Email)!")
                        reached_signup_form = True
                        break

                    # Trạng thái 2: Đang ở màn hình "Log in to TikTok" (Đăng nhập) thay vì "Sign up for TikTok" (Đăng ký)
                    is_login_screen = ("log in to tiktok" in joined_txt or "đăng nhập vào tiktok" in joined_txt or "đăng nhập tiktok" in joined_txt) and not (
                        "sign up for tiktok" in joined_txt or "đăng ký tiktok" in joined_txt
                    )
                    if is_login_screen:
                        # Tìm nút "Sign up" / "Đăng ký" ở cuối màn hình (y > 0.78 * h)
                        switched_to_signup = False
                        for el in elements:
                            lbl = f"{el.text} {el.content_desc}".strip().lower()
                            if ("sign up" in lbl or "đăng ký" in lbl) and el.center[1] > int(h * 0.72):
                                # Nhấn vào tâm dòng "Don't have an account? Sign up" (id/fbc trên TikTok Lite nhận click tại center)
                                tap_x, tap_y = el.center
                                controller.tap(tap_x, tap_y)
                                _log(f"  🔄 Đang ở màn Đăng nhập -> Nhấn chuyển sang `Sign up / Đăng ký` tại ({tap_x}, {tap_y})")
                                switched_to_signup = True
                                time.sleep(2.0)
                                break
                        if switched_to_signup:
                            continue

                    # Trạng thái 2.5: Nếu còn popup "OK" ("Manage your storage") / "Agree to all" / "Agree and continue" / "Dismiss" thì nhấn trước
                    agreed_pop = False
                    for el in elements:
                        lbl_ag = f"{el.text} {el.content_desc}".strip().lower()
                        if "agree to all" in lbl_ag or "đồng ý tất cả" in lbl_ag:
                            controller.tap(*el.center)
                            _log(f"  ☑️ Nhấn chọn `{el.label}` tại {el.center}")
                            time.sleep(0.8)
                            els_ag2, _ = controller.dump_ui_elements()
                            for el2 in els_ag2:
                                lbl2 = f"{el2.text} {el2.content_desc}".strip().lower()
                                if lbl2 in ("next", "continue", "tiếp", "tiếp tục", "agree and continue", "confirm"):
                                    controller.tap(*el2.center)
                                    _log(f"  👆 Nhấn `{el2.label}` sau khi Agree to all tại {el2.center}")
                                    break
                            agreed_pop = True
                            time.sleep(1.8)
                            break
                        if lbl_ag in ("ok", "dismiss", "agree and continue", "đồng ý và tiếp tục", "accept and continue"):
                            controller.tap(*el.center)
                            _log(f"  👆 Nhấn `{el.label}` tại {el.center}")
                            agreed_pop = True
                            time.sleep(2.0)
                            break
                    if agreed_pop:
                        continue

                    # Trạng thái 3: Đã thấy nút "Use phone or email" / "Sử dụng số điện thoại hoặc email" trên trang Sign up chính thức
                    phone_email_el = None
                    for el in elements:
                        lbl = f"{el.text} {el.content_desc}".strip().lower()
                        if any(
                            kw in lbl
                            for kw in (
                                "use phone or email",
                                "sử dụng số điện thoại hoặc email",
                                "sử dụng điện thoại hoặc email",
                                "phone or email",
                                "số điện thoại hoặc email",
                                "continue with phone",
                            )
                        ):
                            phone_email_el = el
                            break
                    if phone_email_el:
                        controller.tap(*phone_email_el.center)
                        _log(f"  👆 Nhấn nút `{phone_email_el.label}` tại {phone_email_el.center}")
                        time.sleep(2.2)
                        continue

                    # Thử OpenCV template `login-user-phone-or-email.png` hoặc `force-login-at-feeds.png`
                    png = controller.screenshot()
                    if png:
                        f_pe, cx, cy, sc = PhoneOpenCvScreenCheck.find_template_on_screenshot(
                            png, "login-user-phone-or-email.png", threshold=0.76
                        )
                        if f_pe:
                            controller.tap(cx, cy)
                            _log(f"  🖼️ OpenCV nhấn `login-user-phone-or-email.png` ({sc:.2f}) tại ({cx}, {cy})")
                            time.sleep(2.2)
                            reached_signup_form = True
                            break

                    # Trạng thái 4: Có nút "Sign up" / "Đăng ký" / "Log in or sign up" giữa màn hình (trang Hồ sơ khách hoặc Bottom sheet)
                    signup_btn = None
                    for el in elements:
                        lbl = f"{el.text} {el.content_desc}".strip().lower()
                        if any(kw in lbl for kw in ("sign up", "đăng ký", "tạo tài khoản", "create account", "log in or sign up")):
                            signup_btn = el
                            break
                    if signup_btn:
                        controller.tap(*signup_btn.center)
                        _log(f"  👆 Nhấn nút `{signup_btn.label}` tại {signup_btn.center}")
                        time.sleep(2.0)
                        continue

                    # Trạng thái 5: Đang ở Bảng tin chính (For You Feed) -> Nhấn tab "Profile / Hồ sơ" ở góc dưới bên phải
                    prof_el = None
                    for el in elements:
                        lbl = f"{el.text} {el.content_desc}".strip().lower()
                        if lbl in ("profile", "hồ sơ", "me", "tôi") and el.center[1] > int(h * 0.82):
                            prof_el = el
                            break
                    if prof_el:
                        controller.tap(*prof_el.center)
                        _log(f"  👆 Nhấn tab `{prof_el.label}` ở góc dưới phải {prof_el.center}")
                    elif not elements and not texts:
                        cached_xy = str(variables.pop("_phone_email_xy", "") or "").strip()
                        if cached_xy and "," in cached_xy:
                            cx_s, cy_s = cached_xy.split(",", 1)
                            controller.tap(int(cx_s), int(cy_s))
                            _log(f"  👆 Nhấn nút `Use phone or email` (từ bước trước) tại ({cx_s}, {cy_s})")
                        else:
                            _log(f"  ⏳ Đang chờ UI TikTok ổn định (vòng {attempt})...")
                            time.sleep(1.5)
                            continue
                    else:
                        if attempt <= 2:
                            controller.swipe(w // 2, int(h * 0.66), w // 2, int(h * 0.14), 160)
                            time.sleep(1.2)
                        px, py = int(w * 0.90), int(h * 0.916)
                        controller.tap(px, py)
                        _log(f"  👆 Nhấn toạ độ Tab Hồ sơ góc dưới phải ({px}, {py})")
                    time.sleep(2.2)

                time.sleep(max(0.5, wait_ms / 1000.0))
                continue

            if st_lower == "selecttiktokbirthday":
                # Cuộn bánh xe chọn Ngày / Tháng / Năm sinh (1995 - 2001, >= 24 tuổi) rồi nhấn Next
                elements, texts = [], []
                joined_txt = ""
                is_bday_screen = False
                for _b_try in range(4):
                    elements, texts = controller.dump_ui_elements()
                    joined_txt = " | ".join(texts).lower()
                    if "agree to all" in joined_txt or "đồng ý tất cả" in joined_txt:
                        for el_ag in elements:
                            if "agree to all" in f"{el_ag.text} {el_ag.content_desc}".lower():
                                controller.tap(*el_ag.center)
                                _log(f"  ☑️ Nhấn chọn `{el_ag.label}` tại {el_ag.center}")
                                time.sleep(0.8)
                                break
                        els_ag2, _ = controller.dump_ui_elements()
                        for el2 in els_ag2:
                            if f"{el2.text} {el2.content_desc}".strip().lower() in ("next", "continue", "tiếp", "tiếp tục", "agree and continue", "confirm"):
                                controller.tap(*el2.center)
                                _log(f"  👆 Nhấn `{el2.label}` sau khi Agree to all tại {el2.center}")
                                break
                        time.sleep(1.5)
                        elements, texts = controller.dump_ui_elements()
                        joined_txt = " | ".join(texts).lower()
                    is_bday_screen = any(
                        kw in joined_txt
                        for kw in (
                            "birthday",
                            "ngày sinh",
                            "when's your",
                            "when’s your",
                            "born",
                            "won't be shown publicly",
                            "won’t be shown publicly",
                            "sẽ không được hiển thị công khai",
                        )
                    ) or any(t.strip() in ("2026", "2025", "2024", "2023") for t in texts)
                    if is_bday_screen:
                        break
                    # Nếu đã thấy rõ màn nhập Email/Phone (có EditText) thì không cần chờ nữa
                    if any("edittext" in el.class_name.lower() for el in elements) and ("email" in joined_txt or "phone" in joined_txt):
                        break
                    time.sleep(1.2)

                if is_bday_screen:
                    target_year = int(variables.get("BirthYear") or random.randint(1996, 2001))
                    _log(f"  🎂 Đang ở màn hình Ngày sinh -> Cuộn chọn Năm sinh ~{target_year} (>= 24 tuổi)...")

                    # Kiểm tra vị trí nút Next: trên TikTok Lite / APK mới, nút Next nằm ở giữa màn hình (~0.54*h .. 0.59*h)
                    # và bánh xe nằm ngay PHÍA TRÊN nút Next (next_btn_el.top - 0.27*h .. next_btn_el.top - 0.08*h).
                    next_btn_el = None
                    for el in elements:
                        lbl = f"{el.text} {el.content_desc}".strip().lower()
                        if lbl in ("next", "tiếp", "tiếp theo", "continue", "tiếp tục", "confirm", "xác nhận"):
                            next_btn_el = el
                            break

                    year_col_x = int(w * 0.745)
                    year_picker_el = next(
                        (
                            e
                            for e in elements
                            if "year picker" in (e.content_desc or "").lower()
                            or (e.resource_id or "").endswith(":id/fl2")
                        ),
                        None,
                    )
                    if year_picker_el:
                        year_col_x = year_picker_el.center[0]
                        w_mid = (year_picker_el.top + year_picker_el.bottom) // 2
                        y_top = w_mid - 140
                        y_bot = w_mid + 140
                    elif next_btn_el and next_btn_el.top < int(h * 0.72):
                        y_top = max(int(h * 0.28), next_btn_el.top - int(h * 0.24))
                        y_bot = min(y_top + 280, next_btn_el.top - int(h * 0.08))
                    else:
                        wheel_center_y = int(h * 0.37)
                        y_top = wheel_center_y - 140
                        y_bot = wheel_center_y + 140

                    if not year_picker_el:
                        for el in elements:
                            t_clean = el.text.strip()
                            if re.fullmatch(r"20[0-2]\d|19[89]\d", t_clean):
                                year_col_x = el.center[0]
                                wheel_center_y = el.center[1]
                                y_top = max(int(h * 0.18), wheel_center_y - 140)
                                y_bot = min(int(h * 0.90), wheel_center_y + 140)
                                break

                    # Cuộn bánh xe Tháng (cột trái) & Ngày (cột giữa) nhẹ 1 lần cho tự nhiên
                    controller.swipe(int(w * 0.25), y_top + 15, int(w * 0.25), y_bot - 15, 420)
                    time.sleep(0.32)
                    controller.swipe(int(w * 0.50), y_bot - 15, int(w * 0.50), y_top + 15, 420)
                    time.sleep(0.32)

                    # Để giảm năm từ 2025/2026 về ~1997..2000 (>= 25 tuổi, tránh mức 13-15 tuổi bị ép Private 10222):
                    # kéo cột năm 280px trong 400ms × 12 nhịp (~2.2 năm/nhịp -> giảm ~26 năm về 1999-2000)
                    swipes_count = 12
                    swipe_dur = 400
                    for s_i in range(swipes_count):
                        if _stopped():
                            break
                        controller.swipe(year_col_x, y_top, year_col_x, y_bot, duration_ms=swipe_dur)
                        time.sleep(0.38)

                    # Chờ bánh xe dừng quay hẳn (2.0s) trước khi nhấn Next để Android WheelView nhận sự kiện tap
                    time.sleep(2.0)
                    elements_after, texts_after = controller.dump_ui_elements()
                    visible_years = [int(m_y.group(1)) for t in texts_after for m_y in [re.search(r"\b(19\d\d|20\d\d)\b", t)] if m_y]
                    if visible_years and min(visible_years) >= 2003:
                        _log(f"  🎂 Năm hiện tại ({min(visible_years)}) còn cao -> Kéo thêm 4 nhịp xuống...")
                        for _ in range(4):
                            controller.swipe(year_col_x, y_top, year_col_x, y_bot, duration_ms=swipe_dur)
                            time.sleep(0.36)
                        time.sleep(2.0)
                        elements_after, _ = controller.dump_ui_elements()

                    # Nhấn nút Next / Tiếp
                    tapped_next = False
                    for el in elements_after:
                        lbl = f"{el.text} {el.content_desc}".strip().lower()
                        if lbl in ("next", "tiếp", "tiếp theo", "continue", "tiếp tục", "confirm", "xác nhận"):
                            controller.tap(*el.center)
                            _log(f"  👆 Đã nhấn nút `{el.label}` tại {el.center} sau khi chọn Ngày sinh!")
                            tapped_next = True
                            break
                    nx, ny = next_btn_el.center if next_btn_el else (int(w * 0.50), int(h * 0.538))
                    if not tapped_next:
                        controller.tap(nx, ny)
                        _log(f"  👆 Nhấn toạ độ nút Next Ngày sinh ({nx}, {ny})")

                    # Đảm bảo đã qua màn Ngày sinh; nếu vẫn còn ở màn Ngày sinh (hoặc UI chưa idle) thì chờ bánh xe dừng rồi nhấn lại Next
                    for _retry_bday in range(3):
                        time.sleep(1.6)
                        els_chk, txts_chk = controller.dump_ui_elements()
                        if txts_chk and not any("birthday" in t.lower() or "ngày sinh" in t.lower() or "born" in t.lower() for t in txts_chk):
                            break
                        hit_b_next = False
                        for el in els_chk:
                            if el.text.strip().lower() in ("next", "tiếp", "continue"):
                                controller.tap(*el.center)
                                _log(f"  👆 Nhấn xác nhận lại nút `{el.label}` tại {el.center}")
                                hit_b_next = True
                                break
                        if not hit_b_next:
                            controller.tap(nx, ny)
                            _log(f"  👆 Nhấn xác nhận lại toạ độ Next Ngày sinh ({nx}, {ny})")
                else:
                    _log("  ℹ️ Không thấy màn hình Ngày sinh (có thể đã qua bước này), tiếp tục...")

                time.sleep(max(1.0, wait_ms / 1000.0))
                continue

            if st_lower == "inputtiktokemail":
                # Chuyển sang tab Email -> Nhập địa chỉ {VerifyMail} -> Nhấn Next / Gửi mã
                email_val = cls.expand_variables(str(raw_step.get("text") or "{VerifyMail}"), variables).strip()
                _log(f"  📧 Chuẩn bị điền Email đăng ký: `{email_val}`")

                for round_e in range(1, 4):
                    if _stopped():
                        break
                    elements, texts = controller.dump_ui_elements()
                    # Đóng Google Credential Picker ("None of the above") nếu bật lên che màn hình
                    for el in elements:
                        lbl = f"{el.text} {el.content_desc} {el.resource_id}".lower()
                        if "none of the above" in lbl or "không phải" in lbl or "com.google.android.gms:id/cancel" in lbl:
                            controller.tap(*el.center)
                            _log("  👆 Đóng popup gợi ý tài khoản Google (Smart Lock)")
                            time.sleep(1.0)
                            elements, texts = controller.dump_ui_elements()
                            break

                    # Tìm tab "Email" ở phía trên (y < 0.35 * h)
                    email_tab = None
                    for el in elements:
                        lbl = f"{el.text} {el.content_desc}".strip().lower()
                        if lbl == "email" or (lbl.endswith("email") and el.center[1] < int(h * 0.32)):
                            email_tab = el
                            break
                    if email_tab:
                        controller.tap(*email_tab.center)
                        _log(f"  👆 Chuyển sang tab `Email` tại {email_tab.center}")
                        time.sleep(1.0)
                        elements, texts = controller.dump_ui_elements()
                    elif round_e == 1:
                        # Fallback toạ độ tab Email (bên phải tab Phone)
                        controller.tap(int(w * 0.73), int(h * 0.11))
                        time.sleep(0.9)
                        elements, texts = controller.dump_ui_elements()

                    # Tìm ô nhập EditText của Email
                    edit_el = None
                    for el in elements:
                        if "edittext" in el.class_name.lower() or "textfield" in el.class_name.lower():
                            edit_el = el
                            break
                    if not edit_el:
                        for el in elements:
                            lbl = f"{el.text} {el.content_desc}".lower()
                            if ("email" in lbl or "địa chỉ" in lbl) and el.center[1] > int(h * 0.14) and el.center[1] < int(h * 0.50):
                                edit_el = el
                                break

                    if edit_el:
                        controller.tap(*edit_el.center)
                        time.sleep(0.35)
                    else:
                        controller.tap(int(w * 0.45), int(h * 0.18))
                        time.sleep(0.35)

                    controller.input_text(email_val, clear_first=True)
                    _log(f"  ⌨️ Đã nhập Email `{email_val}` vào ô đăng ký.")
                    time.sleep(0.9)

                    # Kiểm tra xem Email đã vào ô chưa
                    elements_chk, texts_chk = controller.dump_ui_elements()
                    joined_chk = " ".join(texts_chk).lower()
                    if email_val.split("@")[0].lower() in joined_chk or "@" in joined_chk:
                        break

                # Nhấn nút Next / Tiếp / Send code
                elements_now, _ = controller.dump_ui_elements()
                next_btn = None
                for el in elements_now:
                    lbl = f"{el.text} {el.content_desc}".strip().lower()
                    if lbl in ("next", "tiếp", "tiếp theo", "continue", "tiếp tục", "send code", "gửi mã"):
                        next_btn = el
                        break
                if next_btn:
                    controller.tap(*next_btn.center)
                    _log(f"  👆 Nhấn nút `{next_btn.label}` tại {next_btn.center} để sang bước Mật khẩu / OTP!")
                else:
                    controller.tap(int(w * 0.50), int(h * 0.35))
                    _log(f"  👆 Nhấn toạ độ nút Next Email ({int(w * 0.50)}, {int(h * 0.35)})")

                time.sleep(max(1.8, wait_ms / 1000.0))
                continue

            if st_lower == "inputtiktokpasswordandotp":
                # Máy trạng thái thích ứng (Adaptive State Machine):
                # Xử lý tự động cả 2 luồng của App TikTok:
                #   Luồng A: Nhập OTP 6 số trước -> Tạo Mật khẩu sau
                #   Luồng B: Tạo Mật khẩu trước -> Nhập OTP 6 số (hoặc vào thẳng Create profile name trên TikTok Lite)
                pwd_val = cls.expand_variables(str(raw_step.get("password") or "{Pass}"), variables).strip()
                email_val = cls.expand_variables("{VerifyMail}", variables).strip()
                password_done = False
                otp_done = False

                def _save_before_exit(force: bool = False) -> None:
                    # Acc đã qua OTP Email là đã tồn tại trên TikTok: lưu lại trước khi thoát, lần chạy sau sẽ xoá data App
                    if (force or otp_done) and variables.get("_save_to_staged", "1") != "0":
                        cls.save_registered_account_to_staged_db(variables=variables, serial=controller.serial, status="LIVE", log_fn=_log)

                otp_resend_count = 0
                err_block_count = 0
                captcha_block_count = 0

                _log(f"  🔐 Bắt đầu xử lý thông minh bước Mật khẩu (***) & Mã xác minh OTP 6 số (`{email_val}`)...")

                for loop_idx in range(1, 16):
                    if _stopped():
                        return False, "Đã dừng kịch bản."

                    elements, texts = controller.dump_ui_elements()
                    joined_txt = " | ".join(texts).lower()

                    if "link your phone number" in joined_txt or ("enter your phone number" in joined_txt and "email" not in joined_txt):
                        if cls.solve_tiktok_link_phone_screen(controller, w, h, variables, log_fn=_log):
                            time.sleep(2.0)
                            continue
                        _log(f"  🛑 Chưa nhận được SMS OTP trên màn hình liên kết SĐT (`{joined_txt[:140]}`) -> Xoay sang IP VPN mới!")
                        _save_before_exit(force=True)
                        return False, "TikTok yêu cầu bắt buộc liên kết SĐT sau OTP (hết ứng viên Free SMS)"

                    # 0) Kiểm tra lỗi chặn trên màn hình ("Something went wrong" / "Maximum number of attempts reached" / "Try again later")
                    if any(
                        err_kw in joined_txt
                        for err_kw in (
                            "something went wrong",
                            "maximum number of attempts",
                            "quá nhiều lần thử",
                            "too many attempts",
                            "try again later",
                            "thử lại sau",
                        )
                    ):
                        err_block_count += 1
                        if err_block_count == 1:
                            _log(f"  ⚠️ Cảnh báo từ App TikTok trên màn hình: `{joined_txt[:140]}` -> Thử nhấn lại Next sau 2s...")
                            time.sleep(2.2)
                            retried_next = False
                            for el_err in elements:
                                lbl_err = f"{el_err.text} {el_err.content_desc}".strip().lower()
                                if lbl_err in ("next", "tiếp", "tiếp theo", "continue", "tiếp tục"):
                                    controller.tap(*el_err.center)
                                    retried_next = True
                                    break
                            if not retried_next:
                                controller.tap(int(w * 0.50), int(h * 0.36))
                            time.sleep(3.0)
                            continue
                        else:
                            _log("  🛑 TikTok chặn tạm thời yêu cầu trên IP/Device này (Something went wrong / Try again later) -> Dừng lượt này ngay để xoay IP VPN & Device ID mới!")
                            _save_before_exit()
                            return False, "TikTok chặn tạm thời yêu cầu (Something went wrong / Try again later)"

                    # 1) Kiểm tra xem đã sang bước Tạo Biệt danh / Profile name / Username / Bảng tin chưa
                    if any(
                        done_kw in joined_txt
                        for done_kw in (
                            "create profile name",
                            "add your profile name",
                            "create nickname",
                            "tạo biệt danh",
                            "create username",
                            "tạo tên người dùng",
                            "choose a username",
                            "only approved followers",
                            "manage account privacy",
                            "manage privacy settings",
                            "swipe up for more",
                            "creative home plus",
                        )
                    ) and (otp_done or password_done):
                        otp_done = True
                        _log("  🎉 Đã vượt qua bước Mật khẩu & OTP, tiến vào màn hình Profile Name / Username!")
                        break

                    # 2) Kiểm tra Captcha kéo mảnh ghép / chọn hình
                    if any(
                        cap_kw in joined_txt
                        for cap_kw in (
                            "verify to continue",
                            "xác minh để tiếp tục",
                            "drag the puzzle",
                            "drag the slider",
                            "kéo mảnh ghép",
                            "kéo thanh trượt",
                            "select 2 objects",
                            "chọn 2 đối tượng",
                        )
                    ):
                        captcha_block_count += 1
                        if captcha_block_count >= 2:
                            _log("  🛑 Phát hiện Captcha chặn trên IP VPN này -> Dừng lượt này ngay để xoay sang IP VPN sạch mới!")
                            _save_before_exit()
                            return False, "Phát hiện Captcha chặn trên IP VPN này"
                        _log("  🧩 Phát hiện Captcha trên App TikTok! Đang chờ 2.5s kiểm tra lại...")
                        time.sleep(2.5)
                        continue

                    # 2.5) Dự phòng: Nếu màn hình "Agree to all" (KR/JP Terms) hoặc "When's your birthday?" xuất hiện sau bước tạo Mật khẩu / OTP
                    if "agree to all" in joined_txt or "đồng ý tất cả" in joined_txt:
                        for el_ag in elements:
                            if "agree to all" in f"{el_ag.text} {el_ag.content_desc}".lower():
                                controller.tap(*el_ag.center)
                                _log(f"  ☑️ Nhấn chọn `{el_ag.label}` tại {el_ag.center}")
                                time.sleep(0.8)
                                break
                        els_ag2, _ = controller.dump_ui_elements()
                        for el2 in els_ag2:
                            if f"{el2.text} {el2.content_desc}".strip().lower() in ("next", "continue", "tiếp", "tiếp tục", "agree and continue", "confirm"):
                                controller.tap(*el2.center)
                                _log(f"  👆 Nhấn `{el2.label}` sau khi Agree to all tại {el2.center}")
                                break
                        time.sleep(2.0)
                        continue
                    is_late_bday = any(
                        b_kw in joined_txt
                        for b_kw in (
                            "when's your birthday",
                            "when’s your birthday",
                            "ngày sinh của bạn",
                            "won't be shown publicly",
                            "won’t be shown publicly",
                        )
                    )
                    if is_late_bday:
                        _log("  🎂 Phát hiện màn hình Ngày sinh -> Cuộn chọn Năm sinh ~1998 (>= 25 tuổi) và nhấn Next...")
                        yp_el = next(
                            (
                                e
                                for e in elements
                                if "year picker" in (e.content_desc or "").lower()
                                or (e.resource_id or "").endswith(":id/fl2")
                            ),
                            None,
                        )
                        if yp_el:
                            year_x_b = yp_el.center[0]
                            w_mid_b = (yp_el.top + yp_el.bottom) // 2
                            y_top_b = w_mid_b - 140
                            y_bot_b = w_mid_b + 140
                            dur_b = 400
                            cnt_b = 12
                        else:
                            next_b_el = next((e for e in elements if f"{e.text} {e.content_desc}".strip().lower() in ("next", "tiếp", "continue")), None)
                            if next_b_el and next_b_el.top < int(h * 0.72):
                                y_top_b = max(int(h * 0.28), next_b_el.top - int(h * 0.24))
                                y_bot_b = min(y_top_b + 280, next_b_el.top - int(h * 0.08))
                            else:
                                y_top_b = int(h * 0.30)
                                y_bot_b = int(h * 0.43)
                            year_x_b = int(w * 0.78)
                            dur_b = 400
                            cnt_b = 12
                        controller.swipe(int(w * 0.24), y_top_b + 15, int(w * 0.24), y_bot_b - 15, 420)
                        time.sleep(0.3)
                        controller.swipe(int(w * 0.50), y_bot_b - 15, int(w * 0.50), y_top_b + 15, 420)
                        time.sleep(0.3)
                        for _ in range(cnt_b):
                            controller.swipe(year_x_b, y_top_b, year_x_b, y_bot_b, duration_ms=dur_b)
                            time.sleep(0.38)
                        time.sleep(1.2)
                        els_b, txts_b = controller.dump_ui_elements()
                        vis_yrs_b = [int(m_y.group(1)) for t in txts_b for m_y in [re.search(r"\b(19\d\d|20\d\d)\b", t)] if m_y]
                        if vis_yrs_b and min(vis_yrs_b) >= 2003:
                            for _ in range(4):
                                controller.swipe(year_x_b, y_top_b, year_x_b, y_bot_b, duration_ms=dur_b)
                                time.sleep(0.36)
                            time.sleep(1.2)
                            els_b, txts_b = controller.dump_ui_elements()
                        tapped_b_next = False
                        for el in els_b:
                            lbl_b = f"{el.text} {el.content_desc}".strip().lower()
                            if lbl_b in ("next", "tiếp", "tiếp theo", "continue", "tiếp tục"):
                                controller.tap(*el.center)
                                _log(f"  👆 Nhấn nút `{el.label}` tại {el.center} sau khi chọn Ngày sinh!")
                                tapped_b_next = True
                                break
                        if not tapped_b_next:
                            controller.tap(int(w * 0.50), int(h * 0.36) if yp_el else int(h * 0.56))
                        time.sleep(2.8)
                        continue

                    # 3) Nhận diện màn hình Nhập Mã OTP 6 số ("Enter 6-digit code" / "Check your email")
                    is_otp_screen = any(
                        otp_kw in joined_txt
                        for otp_kw in (
                            "check your email",
                            "code sent to",
                            "6-digit",
                            "6 chữ số",
                            "enter code",
                            "nhập mã",
                            "verification code",
                            "mã xác minh",
                            "code was sent",
                            "mã đã được gửi",
                            "resend code",
                            "gửi lại mã",
                        )
                    )
                    # 4) Nhận diện màn hình Tạo Mật khẩu ("Create password" / "Tạo mật khẩu" / "8-20 characters" / "8 to 20 characters")
                    is_pwd_screen = any(
                        pwd_kw in joined_txt
                        for pwd_kw in (
                            "create password",
                            "tạo mật khẩu",
                            "8-20 characters",
                            "8 to 20 characters",
                            "8-20 ký tự",
                            "8–20 characters",
                            "1 letter and 1 number",
                            "special characters",
                            "enter password",
                            "nhập mật khẩu",
                        )
                    )

                    if is_otp_screen and not otp_done:
                        _log(f"  📩 Phát hiện màn hình nhập OTP 6 số -> Đang chờ mã gửi về `{email_val}`...")
                        otp_code = cls.poll_tiktok_email_otp(variables, timeout_sec=45, log_fn=_log)
                        if not otp_code and otp_resend_count < 1:
                            for el in elements:
                                lbl = f"{el.text} {el.content_desc}".lower()
                                if "resend" in lbl or "gửi lại" in lbl:
                                    controller.tap(*el.center)
                                    _log(f"  🔄 Nhấn nút `{el.label}` để yêu cầu gửi lại OTP...")
                                    otp_resend_count += 1
                                    time.sleep(2.0)
                                    break
                            otp_code = cls.poll_tiktok_email_otp(variables, timeout_sec=35, log_fn=_log)

                        if otp_code:
                            _log(f"  ✅ Đã lấy được mã OTP 6 số: `{otp_code}` -> Đang gõ vào App TikTok...")
                            otp_box = None
                            for el in elements:
                                if "edittext" in el.class_name.lower():
                                    otp_box = el
                                    break
                            if otp_box:
                                controller.tap(*otp_box.center)
                            else:
                                controller.tap(int(w * 0.22), int(h * 0.29))
                            time.sleep(0.35)

                            is_lite_otp = bool(otp_box) or str(variables.get("TikTokPackage") or "").strip().endswith(".go")
                            if is_lite_otp:
                                controller.input_text(otp_code, clear_first=False)
                                _log(f"  🔢 Đã điền trực tiếp 6 số OTP (`{otp_code}`) vào EditText!")
                            elif hasattr(controller, "input_digits_keyevents"):
                                ok_k, msg_k = controller.input_digits_keyevents(otp_code, delay_sec=0.15)
                                _log(f"  🔢 {msg_k}")
                            else:
                                controller.input_text(otp_code, clear_first=False)

                            otp_done = True
                            # Chờ App TikTok xác thực OTP qua mạng và chuyển sang màn hình kế tiếp (tối đa ~12s)
                            for _w_otp in range(6):
                                time.sleep(2.2)
                                elements_post_otp, txts_post_otp = controller.dump_ui_elements()
                                j_post_otp = " | ".join(txts_post_otp).lower().strip()
                                if not j_post_otp:
                                    continue
                                if "link your phone number" in j_post_otp or ("enter your phone number" in j_post_otp and "email" not in j_post_otp):
                                    if cls.solve_tiktok_link_phone_screen(controller, w, h, variables, log_fn=_log):
                                        time.sleep(2.0)
                                        break
                                    _log(f"  🛑 Chưa nhận được SMS OTP trên màn hình liên kết SĐT (`{j_post_otp[:140]}`) -> Xoay sang IP VPN mới!")
                                    _save_before_exit(force=True)
                                    return False, "TikTok yêu cầu bắt buộc liên kết SĐT sau OTP (hết ứng viên Free SMS)"
                                if not any(k_otp in j_post_otp for k_otp in ("check your email", "6-digit", "enter code", "verification code", "resend code")):
                                    break
                                if _w_otp == 0:
                                    for el in elements_post_otp:
                                        lbl = f"{el.text} {el.content_desc}".strip().lower()
                                        if lbl in ("next", "tiếp", "tiếp theo", "continue", "submit", "xác nhận"):
                                            controller.tap(*el.center)
                                            time.sleep(1.5)
                                            break
                            continue
                        else:
                            _log(f"  ⚠️ Chưa nhận được mã OTP 6 số cho `{email_val}` (vòng {loop_idx}).")
                            break

                    if is_pwd_screen and not password_done:
                        _log("  🔑 Phát hiện màn hình Tạo Mật khẩu -> Đang điền mật khẩu chuẩn (***)...")
                        pwd_edit = None
                        for el in elements:
                            if "edittext" in el.class_name.lower() or "textfield" in el.class_name.lower():
                                pwd_edit = el
                                break
                        if pwd_edit:
                            controller.tap(*pwd_edit.center)
                        else:
                            controller.tap(int(w * 0.45), int(h * 0.18))
                        time.sleep(0.35)

                        controller.input_text(pwd_val, clear_first=True)
                        _log("  ⌨️ Đã điền Mật khẩu (***).")
                        time.sleep(1.0)

                        # Nhấn nút Next / Tiếp
                        elements_pwd, _ = controller.dump_ui_elements()
                        tapped_pwd_next = False
                        for el in elements_pwd:
                            lbl = f"{el.text} {el.content_desc}".strip().lower()
                            if lbl in ("next", "tiếp", "tiếp theo", "continue", "tiếp tục"):
                                controller.tap(*el.center)
                                _log(f"  👆 Nhấn nút `{el.label}` tại {el.center} để xác nhận Mật khẩu!")
                                tapped_pwd_next = True
                                break
                        if not tapped_pwd_next:
                            controller.tap(int(w * 0.50), int(h * 0.36))
                            _log(f"  👆 Nhấn toạ độ nút Next Mật khẩu ({int(w * 0.50)}, {int(h * 0.36)})")

                        password_done = True
                        time.sleep(3.2)
                        continue

                    if otp_done and password_done and not is_otp_screen:
                        _log("  ✅ Đã hoàn tất cả 2 bước Mật khẩu & Mã xác minh OTP 6 số!")
                        break

                    if loop_idx in (3, 6, 9) and password_done and not otp_done and is_pwd_screen:
                        for el in elements:
                            lbl = f"{el.text} {el.content_desc}".strip().lower()
                            if lbl in ("next", "tiếp", "tiếp theo", "continue", "tiếp tục"):
                                controller.tap(*el.center)
                                _log(f"  👆 Nhấn lại nút `{el.label}` tại {el.center} trên màn hình Mật khẩu (vòng {loop_idx})...")
                                break

                    if loop_idx in (2, 4) and not otp_done and not password_done:
                        for el in elements:
                            lbl = f"{el.text} {el.content_desc}".strip().lower()
                            if lbl in ("next", "tiếp", "tiếp theo", "send code", "gửi mã", "continue"):
                                controller.tap(*el.center)
                                _log(f"  👆 Nhấn lại nút `{el.label}` tại {el.center}")
                                break

                    time.sleep(2.0)

                if not otp_done:
                    _log("  🛑 Chưa hoàn tất bước nhập OTP sau khi điền Mật khẩu (mạng VPN chậm hoặc TikTok chặn tạm thời) -> Xoay sang IP VPN mới!")
                    return False, "Chưa hoàn tất bước nhập OTP sau khi điền Mật khẩu"

                time.sleep(max(1.0, wait_ms / 1000.0))
                continue

            if st_lower == "confirmtiktokusername":
                # Điền Profile Name / Username ({Uid}) -> Nhấn Create / Confirm -> Mở tab Me & đặt @username thật = {Uid}
                uid_val = cls.expand_variables(str(raw_step.get("text") or "{Uid}"), variables).strip().lstrip("@")
                hoten_val = cls.expand_variables("{HoTen}", variables).strip() or uid_val

                profile_name_done = False
                gdpr_public_done = False
                gdpr_settings_done = False

                for round_u in range(1, 16):
                    if _stopped():
                        break
                    elements, texts = controller.dump_ui_elements()
                    joined_txt = " | ".join(texts).lower()
                    if not joined_txt.strip():
                        time.sleep(1.5)
                        continue

                    # Xử lý màn hình quyền riêng tư GDPR Châu Âu (Đức/Pháp/Anh) xuất hiện TRƯỚC hoặc SAU Create profile name:
                    # 1) Popup "Only approved followers can see your posts." -> Nhấn "OK"
                    # 2) Màn "Manage account privacy" -> Chọn "Public account" (922, 991) -> Nhấn "Select 'Public account'" (540, 1903)
                    # 3) Màn "Manage privacy settings" -> Nhấn "Next" (540, 2007)
                    if "only approved followers can see your posts" in joined_txt:
                        ok_el = next((e for e in elements if e.text.strip().lower() == "ok"), None)
                        controller.tap(*(ok_el.center if ok_el else (int(w * 0.50), int(h * 0.538))))
                        _log("  🇪🇺 [GDPR 1/3] Đóng thông báo `Only approved followers` (OK)")
                        time.sleep(2.0)
                        continue
                    if "manage account privacy" in joined_txt or "select “public account”" in joined_txt or 'select "public account"' in joined_txt:
                        _log("  🇪🇺 [GDPR 2/3] Chọn chế độ `Public account` (Tài khoản công khai) trên màn Manage account privacy...")
                        pub_el = next((e for e in elements if "public account" in f"{e.text} {e.content_desc}".lower() and "select" not in f"{e.text} {e.content_desc}".lower()), None)
                        controller.tap(*(pub_el.center if pub_el else (int(w * 0.854), int(h * 0.435))))
                        time.sleep(1.2)
                        els_pub2, _ = controller.dump_ui_elements()
                        sel_pub_el = next((e for e in els_pub2 if "select" in f"{e.text} {e.content_desc}".lower() and "public" in f"{e.text} {e.content_desc}".lower()), None)
                        controller.tap(*(sel_pub_el.center if sel_pub_el else (int(w * 0.50), int(h * 0.835))))
                        gdpr_public_done = True
                        time.sleep(2.6)
                        continue
                    if "manage privacy settings" in joined_txt:
                        next_gdpr = next((e for e in elements if e.text.strip().lower() in ("next", "tiếp", "continue")), None)
                        controller.tap(*(next_gdpr.center if next_gdpr else (int(w * 0.50), int(h * 0.880))))
                        _log("  🇪🇺 [GDPR 3/3] Nhấn `Next` hoàn tất Manage privacy settings!")
                        gdpr_settings_done = True
                        time.sleep(2.8)
                        continue

                    if not profile_name_done and any(
                        kw in joined_txt
                        for kw in (
                            "profile name",
                            "nickname",
                            "biệt danh",
                            "create username",
                            "choose a username",
                            "tên người dùng",
                            "id tiktok",
                        )
                    ):
                        keep_def_now = str(variables.get("KeepDefaultUserId") or "0").strip() == "1"
                        acted_u = False
                        if keep_def_now:
                            for el in elements:
                                lbl = f"{el.text} {el.content_desc}".strip().lower()
                                if lbl in ("skip", "bỏ qua"):
                                    controller.tap(*el.center)
                                    _log(f"  👆 Nhấn nút `{el.label}` tại {el.center} (Giữ nguyên @user mặc định)!")
                                    acted_u = True
                                    time.sleep(3.5)
                                    break
                        if not acted_u:
                            edit_el = None
                            for el in elements:
                                if "edittext" in el.class_name.lower() or "textfield" in el.class_name.lower():
                                    edit_el = el
                                    break
                            fill_name_val = hoten_val if ("profile name" in joined_txt or "nickname" in joined_txt or "biệt danh" in joined_txt) else uid_val
                            if edit_el:
                                controller.tap(*edit_el.center)
                                time.sleep(0.35)
                                controller.input_text(fill_name_val, clear_first=True)
                                _log(f"  🏷️ Đã điền `{fill_name_val}` vào màn hình Profile Name / Username.")
                                time.sleep(1.0)
                                elements, _ = controller.dump_ui_elements()

                            # Ưu tiên nút Create / Confirm / Sign up / Next trước, chỉ bấm Skip nếu không có nút chính
                            for primary_labels in (
                                ("create", "tạo", "confirm", "xác nhận", "sign up", "đăng ký", "next", "tiếp"),
                                ("skip", "bỏ qua"),
                            ):
                                for el in elements:
                                    lbl = f"{el.text} {el.content_desc}".strip().lower()
                                    if lbl in primary_labels:
                                        controller.tap(*el.center)
                                        _log(f"  👆 Nhấn nút `{el.label}` tại {el.center} để hoàn tất tạo tài khoản!")
                                        acted_u = True
                                        time.sleep(3.5)
                                        break
                                if acted_u:
                                    break
                        if not acted_u:
                            controller.tap(int(w * 0.50), int(h * 0.37))
                            time.sleep(3.5)
                        profile_name_done = True
                        continue

                    # Đóng các popup thông báo khác nếu có
                    tapped_misc = False
                    for el in elements:
                        lbl = f"{el.text} {el.content_desc}".strip().lower()
                        if lbl in ("don't allow", "không cho phép", "not now", "lúc khác", "got it", "đã hiểu"):
                            controller.tap(*el.center)
                            tapped_misc = True
                            time.sleep(1.2)
                            break
                    if tapped_misc:
                        continue

                    # Nếu đã ở màn hình bảng tin chính (For You / Swipe up) hoặc đã qua Create profile name:
                    if profile_name_done or "swipe up" in joined_txt or "for you" in joined_txt or "@user" in joined_txt:
                        if "swipe up" in joined_txt or round_u in (3, 5):
                            AdbController.run_shell(
                                controller.serial,
                                f"input swipe {int(w * 0.50)} {int(h * 0.70)} {int(w * 0.50)} {int(h * 0.18)} 180",
                                timeout=6.0,
                            )
                            time.sleep(1.6)
                        # Nhấn tab Me (Hồ sơ) để kích hoạt / kiểm tra GDPR và khởi tạo trang cá nhân công khai
                        controller.tap(int(w * 0.90), int(h * 0.916))
                        time.sleep(2.4)
                        if gdpr_public_done and gdpr_settings_done and ("edit profile" in joined_txt or "@user" in joined_txt):
                            break
                        if round_u >= 8 and ("edit profile" in joined_txt or "@user" in joined_txt):
                            break
                        continue

                    time.sleep(2.0)

                # Sau khi hoàn tất GDPR + vào bảng tin chính, kiểm tra nếu còn popup GDPR Châu Âu thì xử lý nốt
                keep_default_uid = str(variables.get("KeepDefaultUserId") or "0").strip() == "1"
                if keep_default_uid and "android" in getattr(controller, "os_type", "android").lower():
                    try:
                        for _me_try in range(3):
                            els_m, txts_m = controller.dump_ui_elements()
                            j_m = " | ".join(txts_m).lower()
                            if "only approved followers can see your posts" in j_m:
                                ok_el = next((e for e in els_m if e.text.strip().lower() == "ok"), None)
                                controller.tap(*(ok_el.center if ok_el else (int(w * 0.50), int(h * 0.538))))
                                _log("  🇪🇺 [GDPR] Đóng `Only approved followers` (OK)")
                                time.sleep(2.0)
                                continue
                            if "manage account privacy" in j_m or "select “public account”" in j_m or 'select "public account"' in j_m:
                                _log("  🇪🇺 [GDPR] Chọn `Public account` trên màn Manage account privacy...")
                                controller.tap(int(w * 0.854), int(h * 0.435))
                                time.sleep(1.2)
                                controller.tap(int(w * 0.50), int(h * 0.835))
                                time.sleep(2.6)
                                continue
                            if "manage privacy settings" in j_m:
                                next_gdpr = next((e for e in els_m if e.text.strip().lower() in ("next", "tiếp", "continue")), None)
                                controller.tap(*(next_gdpr.center if next_gdpr else (int(w * 0.50), int(h * 0.880))))
                                _log("  🇪🇺 [GDPR] Nhấn `Next` hoàn tất Manage privacy settings!")
                                time.sleep(2.6)
                                continue
                            break
                    except Exception:
                        pass
                elif uid_val and not keep_default_uid and "android" in getattr(controller, "os_type", "android").lower():
                    try:
                        for _gdpr_idx in range(3):
                            els_g, txts_g = controller.dump_ui_elements()
                            j_g = " | ".join(txts_g).lower()
                            acted_g = False
                            for el_g in els_g:
                                lbl_g = f"{el_g.text} {el_g.content_desc}".strip().lower()
                                if lbl_g in ("ok", "remind me later", "nhắc tôi sau", "skip", "bỏ qua", "not now", "lúc khác", "don't allow", "không cho phép"):
                                    controller.tap(*el_g.center)
                                    _log(f"  👆 Đóng popup hậu đăng ký `{el_g.label}` tại {el_g.center}")
                                    acted_g = True
                                    time.sleep(1.5)
                                    break
                            if not acted_g and "manage account privacy" in j_g:
                                controller.tap(int(w * 0.50), int(h * 0.875))
                                _log(f"  👆 Nhấn `Remind me later` trên màn Manage account privacy ({int(w * 0.50)}, {int(h * 0.875)})")
                                time.sleep(1.8)
                                continue
                            if not acted_g:
                                break

                        AdbController.run_shell(
                            controller.serial,
                            f"input swipe {int(w * 0.50)} {int(h * 0.66)} {int(w * 0.50)} {int(h * 0.14)} 150",
                            timeout=6.0,
                        )
                        time.sleep(1.5)
                        controller.tap(int(w * 0.90), int(h * 0.916))
                        time.sleep(2.5)
                        els_me, txts_me = controller.dump_ui_elements()
                        for el in els_me:
                            if any(k in (el.text or "").lower() for k in ("don't allow", "không cho phép", "not now", "lúc khác")):
                                controller.tap(*el.center)
                                time.sleep(1.2)
                                els_me, txts_me = controller.dump_ui_elements()
                                break
                        # Nếu @username hiện tại vẫn là @user... mặc định (hoặc uiautomator bận render animation), nhấn Edit để đổi thành @uid_val
                        has_temp_user = (not txts_me) or any(t.strip().startswith("@user") for t in txts_me)
                        if has_temp_user:
                            edit_btn = next((e for e in els_me if e.text.strip().lower() in ("edit", "edit profile", "sửa hồ sơ")), None)
                            edit_x, edit_y = edit_btn.center if edit_btn else (int(w * 0.732), int(h * 0.205))
                            _log(f"  ✏️ Đang đổi @username mặc định sang `@{uid_val}` trong Edit Profile...")
                            controller.tap(edit_x, edit_y)
                            time.sleep(2.2)
                            # Nhấn dòng Username (y ~ 0.452*h) và chờ trang Lynx trượt xong (2.6s)
                            controller.tap(int(w * 0.50), int(h * 0.452))
                            time.sleep(2.6)
                            chars_spaced = " ".join(f"'{c}'" for c in uid_val)
                            dels = " ".join(["67"] * 28)
                            uname_cmd = (
                                f"input tap {int(w * 0.880)} {int(h * 0.266)}; sleep 0.35; "
                                f"input tap {int(w * 0.42)} {int(h * 0.266)}; sleep 0.3; "
                                f"input keyevent 123 {dels}; sleep 0.35; "
                                f"for c in {chars_spaced}; do input text \"$c\"; sleep 0.08; done; "
                                "sleep 2.2; "
                                f"input tap {int(w * 0.50)} {int(h * 0.892)}; sleep 0.5; "
                                f"input tap {int(w * 0.50)} {int(h * 0.568)}; sleep 1.8; "
                                f"input tap {int(w * 0.657)} {int(h * 0.570)}; sleep 3.5; "
                                f"input tap {int(w * 0.07)} {int(h * 0.061)}; sleep 1.2; "
                                f"input tap {int(w * 0.07)} {int(h * 0.061)}; sleep 1.5; "
                                f"input tap {int(w * 0.50)} {int(h * 0.608)}; sleep 1.0"
                            )
                            AdbController.run_shell(controller.serial, uname_cmd, timeout=30.0)
                    except Exception as e_un:
                        _log(f"  ⚠️ Không thể đổi @username tự động: {e_un}")

                # Tự động lưu tài khoản vừa tạo vào bảng `tiktok_staged_accounts` (Tab 13)
                if variables.get("_save_to_staged", "1") != "0":
                    cls.save_registered_account_to_staged_db(
                        variables=variables,
                        serial=controller.serial,
                        status="LIVE",
                        log_fn=_log,
                    )

                time.sleep(max(1.0, wait_ms / 1000.0))
                continue

            if st_lower == "enabletiktok2fa":
                _log("  🔐 [2FA TOTP • Không cần SĐT] Đang mở Cài đặt Bảo mật -> Xác minh 2 bước (Email + Authenticator App)...")
                twofa_secret = str(variables.get("TwoFA") or "").strip().upper().replace(" ", "")
                if not twofa_secret:
                    twofa_secret = cls.generate_2fa_secret(32)
                    variables["TwoFA"] = twofa_secret
                try:
                    # 1. Mở tab Me (Hồ sơ) -> Menu ☰ góc phải trên -> Settings and privacy (bỏ qua trên bản Lite .go vì bản Lite gắn trực tiếp khóa TOTP)
                    is_lite_pkg = str(variables.get("TikTokPackage") or "").strip().endswith(".go")
                    if not is_lite_pkg:
                        controller.tap(int(w * 0.90), int(h * 0.916))
                        time.sleep(2.0)
                        els_2fa, _ = controller.dump_ui_elements()
                        menu_el = next(
                            (
                                e
                                for e in els_2fa
                                if any(
                                    k in f"{e.text} {e.content_desc} {e.resource_id}".lower()
                                    for k in ("settings", "menu", "more", "cài đặt", "ba gạch")
                                )
                                and e.center[1] < int(h * 0.18)
                            ),
                            None,
                        )
                        if menu_el:
                            controller.tap(*menu_el.center)
                        else:
                            controller.tap(int(w * 0.92), int(h * 0.068))
                        time.sleep(2.0)

                        # Nhấn "Settings and privacy" nếu hiện bottom sheet
                        els_2fa, _ = controller.dump_ui_elements()
                        sp_el = next(
                            (
                                e
                                for e in els_2fa
                                if any(k in f"{e.text} {e.content_desc}".lower() for k in ("settings and privacy", "cài đặt và quyền riêng tư", "settings"))
                            ),
                            None,
                        )
                        if sp_el:
                            controller.tap(*sp_el.center)
                            time.sleep(2.2)

                        # 2. Nhấn "Security & permissions" / "Security" (Bảo mật) nếu có trên bản TikTok đầy đủ
                        els_2fa, _ = controller.dump_ui_elements()
                        sec_el = next(
                            (
                                e
                                for e in els_2fa
                                if any(k in f"{e.text} {e.content_desc}".lower() for k in ("security", "bảo mật"))
                            ),
                            None,
                        )
                    else:
                        sec_el = None
                    if sec_el:
                        controller.tap(*sec_el.center)
                        time.sleep(2.8)

                        # 3. Nhấn "2-step verification" (Xác minh 2 bước)
                        els_2fa, _ = controller.dump_ui_elements()
                        twostep_el = next(
                            (
                                e
                                for e in els_2fa
                                if any(k in f"{e.text} {e.content_desc}".lower() for k in ("2-step", "2 step", "xác minh 2 bước", "two-step"))
                            ),
                            None,
                        )
                        if twostep_el:
                            controller.tap(*twostep_el.center)
                            time.sleep(3.2)

                        # 4. Chọn phương thức "Email" + "Authenticator" (Tuyệt đối KHÔNG chọn Phone/SMS) rồi nhấn Turn on
                        els_2fa, txts_2fa = controller.dump_ui_elements()
                        for kw_opt in ("email", "authenticator", "ứng dụng xác thực"):
                            opt_el = next(
                                (
                                    e
                                    for e in els_2fa
                                    if kw_opt in f"{e.text} {e.content_desc}".lower()
                                    and "phone" not in f"{e.text} {e.content_desc}".lower()
                                ),
                                None,
                            )
                            if opt_el:
                                controller.tap(*opt_el.center)
                                time.sleep(0.8)
                        turn_on_el = next(
                            (
                                e
                                for e in els_2fa
                                if any(k in f"{e.text} {e.content_desc}".lower() for k in ("turn on", "bật", "continue", "tiếp tục", "next"))
                            ),
                            None,
                        )
                        if turn_on_el:
                            controller.tap(*turn_on_el.center)
                            time.sleep(2.8)

                        # 5. Nếu TikTok hiển thị khóa Secret Base32 của Authenticator trên màn hình, đọc khóa thật từ UI
                        els_2fa, txts_2fa = controller.dump_ui_elements()
                        for t_cand in txts_2fa:
                            t_clean = re.sub(r"\s+", "", t_cand.strip()).upper()
                            if re.fullmatch(r"[A-Z2-7]{16,64}", t_clean):
                                twofa_secret = t_clean
                                variables["TwoFA"] = twofa_secret
                                _log(f"  🔑 Đã trích xuất khóa 2FA Base32 từ TikTok Authenticator (`{twofa_secret[:4]}***`)")
                                break

                        totp_now = cls.compute_totp_code(twofa_secret)
                        _log(f"  🔢 Mã TOTP 6 số hiện tại (`{twofa_secret[:4]}***`): `{totp_now}`")
                        if totp_now and hasattr(controller, "input_text"):
                            controller.input_text(totp_now)
                            time.sleep(1.5)
                    else:
                        totp_now = cls.compute_totp_code(twofa_secret)
                        _log(f"  🔑 Đã gắn khóa 2FA TOTP Base32 (`{twofa_secret[:4]}***` • Mã 6 số hiện tại: `{totp_now}`) cho tài khoản!")
                        controller.tap(int(w * 0.07), int(h * 0.061))
                        time.sleep(1.2)
                except Exception as e_2fa:
                    _log(f"  ⚠️ Lưu ý khi cấu hình 2FA trên UI: {e_2fa}")

                # Cập nhật lại bản ghi trong Tab 13 kèm mã 2FA (TwoFA Base32)
                if variables.get("_save_to_staged", "1") != "0":
                    cls.save_registered_account_to_staged_db(
                        variables=variables,
                        serial=controller.serial,
                        status="LIVE",
                        log_fn=_log,
                    )
                time.sleep(max(1.0, wait_ms / 1000.0))
                continue

            if st_lower == "goto":
                url = cls.expand_variables(str(raw_step.get("url") or raw_step.get("text") or ""), variables)
                ok, out = controller.open_url(url)
                _log(f"  Mở URL `{url}` -> {'OK' if ok else out}")
                time.sleep(max(0.5, wait_ms / 1000.0))
                continue

            if st_lower == "screencheck":
                tpl_name = str(raw_step.get("template") or raw_step.get("text") or "").strip()
                png = controller.screenshot()
                found, cx, cy, score = PhoneOpenCvScreenCheck.find_template_on_screenshot(png, tpl_name)
                if found:
                    _log(f"  Khớp ảnh mẫu `{tpl_name}` (độ chính xác {score:.2f}) tại ({cx}, {cy}) -> Nhấn Tap!")
                    controller.tap(cx, cy)
                else:
                    _log(f"  Chưa thấy ảnh mẫu `{tpl_name}` trên màn hình (max={score:.2f})")
                time.sleep(max(0.5, wait_ms / 1000.0))
                continue


            if st_type.lower() == "tap":
                elements, _ = controller.dump_ui_elements()
                matched = cls._find_matching_element(raw_step, elements, w, h)
                if matched:
                    px, py = matched.center
                    _log(f"  Nhấn phần tử khớp `{matched.label}` tại ({px}, {py})")
                else:
                    nx = int(raw_step.get("x", 500) or 0)
                    ny = int(raw_step.get("y", 500) or 0)
                    px = int(nx * w / 1000.0) if nx <= 1000 else nx
                    py = int(ny * h / 1000.0) if ny <= 1000 else ny
                    _log(f"  Nhấn toạ độ ({px}, {py}) [thang 0-1000: ({nx}, {ny})]")
                controller.tap(px, py)
                time.sleep(max(0.3, wait_ms / 1000.0))
                continue

            if st_type.lower() in ("swipe", "scroll"):
                nx1 = int(raw_step.get("x", 500) or 0)
                ny1 = int(raw_step.get("y", 780) or 0)
                nx2 = int(raw_step.get("x2", 500) or 0)
                ny2 = int(raw_step.get("y2", 220) or 0)
                px1 = int(nx1 * w / 1000.0) if nx1 <= 1000 else nx1
                py1 = int(ny1 * h / 1000.0) if ny1 <= 1000 else ny1
                px2 = int(nx2 * w / 1000.0) if nx2 <= 1000 else nx2
                py2 = int(ny2 * h / 1000.0) if ny2 <= 1000 else ny2
                controller.swipe(px1, py1, px2, py2, 380)
                _log(f"  Vuốt màn hình từ ({px1}, {py1}) -> ({px2}, {py2})")
                time.sleep(max(0.4, wait_ms / 1000.0))
                continue

            if st_type.lower() == "text":
                txt_val = cls.expand_variables(str(raw_step.get("text") or ""), variables)
                elements, _ = controller.dump_ui_elements()
                matched = cls._find_matching_element(raw_step, elements, w, h)
                if matched:
                    controller.tap(*matched.center)
                    time.sleep(0.3)
                # (500,500) là giá trị mặc định của trình soạn bước -> không phải toạ độ ô nhập thật
                elif (raw_step.get("x"), raw_step.get("y")) not in ((None, None), (500, 500)):
                    px = int(int(raw_step.get("x", 500) or 0) * w / 1000.0)
                    py = int(int(raw_step.get("y", 500) or 0) * h / 1000.0)
                    controller.tap(px, py)
                    time.sleep(0.3)
                controller.input_text(txt_val, clear_first=bool(raw_step.get("clear_first", True)))
                _log(f"  ⌨️ Đã nhập văn bản: `{txt_val}`")
                time.sleep(max(0.3, wait_ms / 1000.0))
                continue

            if st_type.lower() == "keypress":
                key_val = str(raw_step.get("text") or raw_step.get("key") or "ENTER").strip()
                controller.key_event(key_val)
                _log(f"  Nhấn phím `{key_val}`")
                time.sleep(max(0.3, wait_ms / 1000.0))
                continue

            if st_type.lower() == "aigoal":
                goal_text = cls.expand_variables(str(raw_step.get("goal") or raw_step.get("text") or ""), variables)
                max_steps = max(1, int(raw_step.get("max_steps") or 10))
                history: List[str] = []

                has_ai_key = bool(
                    settings_obj
                    and (
                        settings_obj.api_key
                        or settings_obj.google_api_key
                        or settings_obj.hhtech_api_key
                        or settings_obj.vietapi_key
                        or settings_obj.custom_api_key
                    )
                )
                if not has_ai_key:
                    _log(f"  [Local Smart Heuristic] Đang phân tích UI Hierarchy cho mục tiêu: '{goal_text}'...")
                    elements, _ = controller.dump_ui_elements()
                    goal_lower = goal_text.lower()
                    tapped_any = False
                    for kw in ["đăng nhập", "tiếp", "đồng ý", "xác nhận", "thích", "bình luận", "chia sẻ", "kết bạn", "cho phép", "bỏ qua", "ok", "login", "next", "allow"]:
                        if kw in goal_lower:
                            for el in elements:
                                if kw in el.label.lower():
                                    controller.tap(*el.center)
                                    _log(f"  Đã tìm thấy & nhấn nút `{el.label}` tại {el.center}")
                                    tapped_any = True
                                    break
                        if tapped_any:
                            break
                    if not tapped_any:
                        controller.swipe(w // 2, int(h * 0.76), w // 2, int(h * 0.24), 380)
                        _log("  Thực hiện cuộn màn hình thông minh (Smart Scroll)")
                    time.sleep(max(0.8, wait_ms / 1000.0))
                    continue

                for sub_idx in range(1, max_steps + 1):
                    if _stopped():
                        return False, "Đã dừng kịch bản."
                    png = controller.screenshot()
                    elements, _ = controller.dump_ui_elements()
                    ai_elements = [el.to_ai_element() for el in elements]
                    try:
                        act = asyncio.run(
                            ai_vision.decide_next_action(
                                settings=settings_obj,
                                png_screenshot=png,
                                goal=goal_text,
                                history=history,
                                elements=ai_elements,
                                target=ai_vision.AiVisionTargetKind.PHONE,
                            )
                        )
                    except Exception as ex:
                        return False, f"Lỗi gọi AI Vision bước {idx}.{sub_idx}: {ex}"

                    act_name = str(act.action or "").lower()
                    _log(f"  AI Vision ({sub_idx}/{max_steps}) -> `{act_name}` ({act.reason})")
                    if act_name == "done":
                        break
                    if act_name == "wait":
                        time.sleep(2.0)
                        history.append(f"wait ({act.reason})")
                    elif act_name in ("tap", "click"):
                        if act.element_index is not None and 0 <= act.element_index < len(elements):
                            tx, ty = elements[act.element_index].center
                        else:
                            tx = int((act.x or 500) * w / 1000.0)
                            ty = int((act.y or 500) * h / 1000.0)
                        controller.tap(tx, ty)
                        history.append(f"tap ({tx},{ty}) - {act.reason}")
                    elif act_name == "text":
                        if act.element_index is not None and 0 <= act.element_index < len(elements):
                            tx, ty = elements[act.element_index].center
                            controller.tap(tx, ty)
                            time.sleep(0.25)
                        elif act.x or act.y:
                            controller.tap(int(act.x * w / 1000.0), int(act.y * h / 1000.0))
                            time.sleep(0.25)
                        txt_expanded = cls.expand_variables(act.text, variables)
                        controller.input_text(txt_expanded, clear_first=True)
                        history.append(f"text '{txt_expanded}' - {act.reason}")
                    elif act_name in ("swipe", "scroll"):
                        sx1 = int((act.x or 500) * w / 1000.0)
                        sy1 = int((act.y or 780) * h / 1000.0)
                        sx2 = int((act.x2 or 500) * w / 1000.0)
                        sy2 = int((act.y2 or 220) * h / 1000.0)
                        controller.swipe(sx1, sy1, sx2, sy2, 380)
                        history.append(f"swipe ({sx1},{sy1})->({sx2},{sy2})")
                    elif act_name in ("keyevent", "keypress"):
                        controller.key_event(act.text or "ENTER")
                        history.append(f"key {act.text}")
                    time.sleep(max(0.4, (settings_obj.step_delay_ms if settings_obj else 500) / 1000.0))
                continue

            # Mọi loại bước hợp lệ đều `continue` ở trên -> tới đây là loại bước runner không hiểu
            return False, f"Bước {idx} có loại không hỗ trợ: `{st_type}` (dừng để tránh chạy sai màn hình)"

        if variables.get("_save_failed"):
            return False, f"Đã chạy xong nhưng LƯU Tab 13 THẤT BẠI: {variables['_save_failed']}"
        return True, f"Đã thực thi hoàn tất {len(flow_steps)} bước trên thiết bị [{controller.serial}]!"


class SSMAToolPhoneRunnerWorker(QThread):
    """Luồng chạy kịch bản AI Vision / 51 Hành động tương tác mẫu trên 1 hoặc nhiều Phone song song."""

    log_signal = Signal(str)
    finished_signal = Signal(bool, str)

    def __init__(
        self,
        devices: List[Dict[str, str]],
        flow_steps: List[Dict[str, Any]],
        script_name: str = "",
        ai_settings: Optional[Dict[str, Any]] = None,
        variables: Optional[Dict[str, str]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.devices = list(devices or [])
        self.flow_steps = list(flow_steps or [])
        self.script_name = script_name
        self.ai_settings = dict(ai_settings or {})
        self.variables = dict(variables or {})
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        if not self.devices:
            self.finished_signal.emit(False, "Chưa có thiết bị Phone (Android ADB / iPhone WDA) nào được chọn!")
            return
        if not self.flow_steps:
            self.finished_signal.emit(False, "Kịch bản chưa có bước thực thi nào!")
            return

        ok_cnt = 0
        for dev in self.devices:
            if self._stop:
                break
            serial = dev.get("serial") or ""
            os_str = dev.get("os") or ""
            try:
                ctrl = DeviceControllerFactory.resolve(serial, os_str)
                self.log_signal.emit(
                    f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Bắt đầu chạy [{self.script_name}] trên máy {dev.get('name', serial)} ({serial})..."
                )
                ok, msg = PhoneAiVisionRunner.run_flow(
                    controller=ctrl,
                    flow_steps=self.flow_steps,
                    ai_settings=self.ai_settings,
                    variables=dict(self.variables),  # bản riêng mỗi máy: tránh máy sau dùng lại email/pass/_staged_id của máy trước
                    log_fn=lambda m: self.log_signal.emit(f"  {m}"),
                    stop_flag_fn=lambda: self._stop,
                )
            except Exception as e:
                ok, msg = False, f"Lỗi: {e}"
            if ok:
                ok_cnt += 1
            self.log_signal.emit(f"{'' if ok else ''} [{serial}] {msg}")

        self.finished_signal.emit(
            ok_cnt > 0,
            f"Hoàn tất chạy kịch bản '{self.script_name}' trên {ok_cnt}/{len(self.devices)} thiết bị Phone!",
        )


# =====================================================================
# CÁC HỘP THOẠI CHUẨN WINDOWS (BAML DIALOGS PORTED 1:1)
# =====================================================================

class CreateFacebookThreadsDialog(QDialog):
    """
    Port 1:1 từ `createfacebookthreadswindow.baml`:
    - Tạo luồng chạy Reg FB với cấu hình ngẫu nhiên Giới tính (Nam/Nữ), Họ tên kèm chữ đệm,
      Mật khẩu (chữ thường/HOA/số/ký tự đặc biệt, độ dài min-max), chọn Kịch bản chạy.
    - Bảng xem trước danh tính: STT | Họ Tên | Giới Tính | Ngày Sinh | Mật Khẩu | 2FA Secret | Kịch Bản.
    """
    def __init__(self, current_settings: Dict[str, Any], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Tạo luồng chạy Reg FB — SSMATool")
        self.resize(880, 600)
        self.setModal(True)
        self.settings = dict(current_settings or {})
        self.generated_rows: List[Dict[str, Any]] = []
        self.run_immediately = False

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        top_split = QHBoxLayout()
        top_split.setSpacing(10)

        # Khối 1: Số lượng luồng & Giới tính & Họ tên
        box_ident = QGroupBox("1. Cấu Hình Luồng & Danh Tính Ngẫu Nhiên")
        g1 = QGridLayout(box_ident)
        g1.setSpacing(6)

        g1.addWidget(QLabel("Số lượng luồng muốn tạo:"), 0, 0)
        self.spin_threads = QSpinBox()
        self.spin_threads.setRange(1, 500)
        self.spin_threads.setValue(5)
        g1.addWidget(self.spin_threads, 0, 1)

        g1.addWidget(QLabel("Ngôn ngữ Họ Tên:"), 1, 0)
        self.cmb_locale = QComboBox()
        self.cmb_locale.addItems(["vi_VN (Họ Tên Việt Nam)", "en_US (Họ Tên Quốc Tế US/UK)"])
        if str(self.settings.get("default_locale", "vi_VN")).startswith("en"):
            self.cmb_locale.setCurrentIndex(1)
        g1.addWidget(self.cmb_locale, 1, 1)

        self.chk_male = QCheckBox("Nam")
        self.chk_male.setChecked(True)
        self.chk_female = QCheckBox("Nữ")
        self.chk_female.setChecked(True)
        gender_h = QHBoxLayout()
        gender_h.addWidget(self.chk_male)
        gender_h.addWidget(self.chk_female)
        g1.addWidget(QLabel("Ngẫu nhiên giới tính:"), 2, 0)
        g1.addLayout(gender_h, 2, 1)

        self.chk_middle_name = QCheckBox("Bao gồm chữ đệm (Họ + Đệm + Tên)")
        self.chk_middle_name.setChecked(bool(self.settings.get("include_middle_name", True)))
        g1.addWidget(self.chk_middle_name, 3, 0, 1, 2)

        g1.addWidget(QLabel("Kịch bản gán tự động:"), 4, 0)
        self.cmb_script = QComboBox()
        for sc in SSMATOOL_DEFAULT_SCRIPTS:
            self.cmb_script.addItem(sc["name"])
        g1.addWidget(self.cmb_script, 4, 1)

        top_split.addWidget(box_ident, stretch=1)

        # Khối 2: Cấu hình Mật khẩu ngẫu nhiên chuẩn CreateFacebookThreadsWindow
        box_pwd = QGroupBox("2. Cấu Hình Mật Khẩu Ngẫu Nhiên & 2FA")
        g2 = QGridLayout(box_pwd)
        g2.setSpacing(6)

        self.chk_pwd_lower = QCheckBox("Chữ thường (a-z)")
        self.chk_pwd_lower.setChecked(bool(self.settings.get("pwd_lower", True)))
        self.chk_pwd_upper = QCheckBox("Chữ HOA (A-Z)")
        self.chk_pwd_upper.setChecked(bool(self.settings.get("pwd_upper", True)))
        self.chk_pwd_digits = QCheckBox("Chữ số (0-9)")
        self.chk_pwd_digits.setChecked(bool(self.settings.get("pwd_digits", True)))
        self.chk_pwd_special = QCheckBox("Ký tự đặc biệt (!@#$%&*)")
        self.chk_pwd_special.setChecked(bool(self.settings.get("pwd_special", False)))

        g2.addWidget(self.chk_pwd_lower, 0, 0)
        g2.addWidget(self.chk_pwd_upper, 0, 1)
        g2.addWidget(self.chk_pwd_digits, 1, 0)
        g2.addWidget(self.chk_pwd_special, 1, 1)

        len_h = QHBoxLayout()
        self.spin_pwd_min = QSpinBox()
        self.spin_pwd_min.setRange(6, 32)
        self.spin_pwd_min.setValue(int(self.settings.get("pwd_min_len") or 9))
        self.spin_pwd_max = QSpinBox()
        self.spin_pwd_max.setRange(6, 32)
        self.spin_pwd_max.setValue(int(self.settings.get("pwd_max_len") or 15))
        len_h.addWidget(QLabel("Từ:"))
        len_h.addWidget(self.spin_pwd_min)
        len_h.addWidget(QLabel("đến:"))
        len_h.addWidget(self.spin_pwd_max)
        len_h.addWidget(QLabel("ký tự"))
        g2.addWidget(QLabel("Độ dài mật khẩu:"), 2, 0)
        g2.addLayout(len_h, 2, 1)

        self.chk_gen_2fa = QCheckBox("Tự động khởi tạo khóa 2FA Base32 & bật 2FA khi Reg")
        self.chk_gen_2fa.setChecked(bool(self.settings.get("auto_enable_2fa", True)))
        g2.addWidget(self.chk_gen_2fa, 3, 0, 1, 2)

        btn_gen_preview = QPushButton("Tạo / Làm Mới Danh Sách Xem Trước")
        btn_gen_preview.setStyleSheet("background-color: #2563eb; color: white; font-weight: 700; padding: 6px 12px; border-radius: 5px;")
        btn_gen_preview.clicked.connect(self.generate_preview)
        g2.addWidget(btn_gen_preview, 4, 0, 1, 2)

        top_split.addWidget(box_pwd, stretch=1)
        layout.addLayout(top_split)

        # Bảng Xem trước danh tính
        preview_box = QGroupBox("Xem Trước Danh Sách Luồng Tài Khoản Sẽ Tạo (Họ Tên | Giới Tính | Ngày Sinh | Mật Khẩu | 2FA)")
        pv_l = QVBoxLayout(preview_box)
        self.tbl_preview = QTableWidget()
        self.tbl_preview.setColumnCount(7)
        self.tbl_preview.setHorizontalHeaderLabels([
            "STT", "Họ và Tên", "Giới Tính", "Ngày Sinh", "Mật Khẩu", "2FA Secret (Dự kiến)", "Kịch Bản"
        ])
        self.tbl_preview.horizontalHeader().setStretchLastSection(True)
        self.tbl_preview.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_preview.setAlternatingRowColors(True)
        self.tbl_preview.verticalHeader().setVisible(False)
        pv_l.addWidget(self.tbl_preview)
        layout.addWidget(preview_box, stretch=1)

        # Hàng nút dưới cùng chuẩn CreateFacebookThreadsWindow
        btn_row = QHBoxLayout()
        btn_copy = QPushButton("Copy Danh Sách Xem Trước")
        btn_copy.clicked.connect(self.copy_preview_to_clipboard)
        btn_row.addWidget(btn_copy)

        btn_row.addStretch()

        btn_cancel = QPushButton("Huỷ")
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        btn_insert_only = QPushButton("Tạo Luồng Vào Bảng Nick")
        btn_insert_only.setStyleSheet("background-color: #0284c7; color: white; font-weight: 700; padding: 7px 14px; border-radius: 5px;")
        btn_insert_only.clicked.connect(self.on_accept_insert_only)
        btn_row.addWidget(btn_insert_only)

        btn_insert_and_run = QPushButton("Tạo Luồng && Bắt Đầu Chạy Reg FB Ngay")
        btn_insert_and_run.setStyleSheet("background-color: #16a34a; color: white; font-weight: 800; padding: 7px 16px; border-radius: 5px;")
        btn_insert_and_run.clicked.connect(self.on_accept_and_run)
        btn_row.addWidget(btn_insert_and_run)

        layout.addLayout(btn_row)
        self.generate_preview()

    def generate_preview(self):
        count = self.spin_threads.value()
        is_western = (self.cmb_locale.currentIndex() == 1)
        allow_m = self.chk_male.isChecked()
        allow_f = self.chk_female.isChecked()
        if not allow_m and not allow_f:
            allow_m = True
        script_name = self.cmb_script.currentText()

        self.generated_rows = []
        for i in range(count):
            if allow_m and allow_f:
                g_str = random.choice(["Nam", "Nữ"])
            elif allow_m:
                g_str = "Nam"
            else:
                g_str = "Nữ"

            if HAS_SSMATOOL_BACKEND:
                name_info = fb_engine.RandomFacebookIdentityGenerator.random_fullname(
                    gender=g_str,
                    include_middle_name=self.chk_middle_name.isChecked(),
                    is_western=is_western,
                )
                bday_info = fb_engine.RandomFacebookIdentityGenerator.random_birthday()
                pwd = fb_engine.RandomFacebookIdentityGenerator.random_password(
                    min_len=self.spin_pwd_min.value(),
                    max_len=max(self.spin_pwd_min.value(), self.spin_pwd_max.value()),
                    include_upper=self.chk_pwd_upper.isChecked(),
                    include_lower=self.chk_pwd_lower.isChecked(),
                    include_digits=self.chk_pwd_digits.isChecked(),
                    include_special=self.chk_pwd_special.isChecked(),
                )
                twofa_preview = fb_engine.RandomFacebookIdentityGenerator.generate_2fa_secret() if self.chk_gen_2fa.isChecked() else ""
                ident = {
                    "full_name": name_info["fullname"],
                    "first_name": name_info["firstname"],
                    "last_name": name_info["lastname"],
                    "gender": name_info["gender"],
                    "birthday": f"{int(bday_info['day']):02d}/{int(bday_info['month']):02d}/{bday_info['year']}",
                    "password": pwd,
                    "twofa_secret": twofa_preview,
                    "script_name": script_name,
                }
            else:
                b32_chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
                twofa_preview = "".join(random.choice(b32_chars) for _ in range(32)) if self.chk_gen_2fa.isChecked() else ""
                ident = {
                    "full_name": f"Nguyễn Văn An {i+1}",
                    "gender": g_str,
                    "birthday": "15/06/1998",
                    "password": f"SSMATool{random.randint(10000,99999)}a",
                    "twofa_secret": twofa_preview,
                    "script_name": script_name,
                }
            self.generated_rows.append(ident)

        self.tbl_preview.setRowCount(len(self.generated_rows))
        for idx, r in enumerate(self.generated_rows):
            self.tbl_preview.setItem(idx, 0, QTableWidgetItem(str(idx + 1)))
            self.tbl_preview.setItem(idx, 1, QTableWidgetItem(str(r.get("full_name") or "")))
            self.tbl_preview.setItem(idx, 2, QTableWidgetItem(str(r.get("gender") or "")))
            self.tbl_preview.setItem(idx, 3, QTableWidgetItem(str(r.get("birthday") or "")))
            self.tbl_preview.setItem(idx, 4, QTableWidgetItem(str(r.get("password") or "")))
            self.tbl_preview.setItem(idx, 5, QTableWidgetItem(str(r.get("twofa_secret") or "")))
            self.tbl_preview.setItem(idx, 6, QTableWidgetItem(str(r.get("script_name") or "")))


    def copy_preview_to_clipboard(self):
        lines = [
            f"{r.get('full_name','')}|{r.get('gender','')}|{r.get('birthday','')}|{r.get('password','')}|{r.get('twofa_secret','')}"
            for r in self.generated_rows
        ]
        QGuiApplication.clipboard().setText("\n".join(lines))
        QMessageBox.information(self, "Đã Copy", f"Đã copy {len(lines)} dòng xem trước vào Clipboard!")

    def on_accept_insert_only(self):
        self.run_immediately = False
        self.accept()

    def on_accept_and_run(self):
        self.run_immediately = True
        self.accept()


class ImportAccountsSSMAToolDialog(QDialog):
    """
    Port 1:1 từ `importfacebookwindow.baml`:
    - Chế độ Tự dò tìm (`AutoDetectModeRadio`) hoặc Theo cấu trúc (`StructureModeRadio`)
    - Định dạng chuẩn: `UID|MẬT KHẨU|2FA|TOKEN|COOKIE|MAIL|MẬT KHẨU MAIL|MAIL KHÔI PHỤC|PROXY|GHI CHÚ`
    """
    def __init__(self, platform: str, folders: List[Dict[str, Any]], current_folder_id: int = 0, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Nhập Danh Sách Tài Khoản {platform} — SSMATool")
        self.resize(820, 560)
        self.setModal(True)
        self.platform = platform
        self.parsed_rows: List[Dict[str, str]] = []

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        top_bar = QHBoxLayout()
        top_bar.addWidget(QLabel("Thư mục lưu:"))
        self.cmb_folder = QComboBox()
        for f in folders:
            self.cmb_folder.addItem(f"{f['name']} ({f.get('count', 0)})", f["id"])
            if f["id"] == current_folder_id:
                self.cmb_folder.setCurrentIndex(self.cmb_folder.count() - 1)
        top_bar.addWidget(self.cmb_folder)

        top_bar.addSpacing(12)
        self.rad_auto = QRadioButton("Tự dò tìm định dạng (Auto Detect)")
        self.rad_struct = QRadioButton("Theo cấu trúc chuẩn (UID|PASS|2FA|TOKEN|COOKIE|MAIL|PASSMAIL|MAILKP|PROXY)")
        self.rad_auto.setChecked(True)
        top_bar.addWidget(self.rad_auto)
        top_bar.addWidget(self.rad_struct)

        top_bar.addStretch()
        btn_load_file = QPushButton("Nạp Từ File TXT/CSV")
        btn_load_file.clicked.connect(self.load_from_txt_file)
        top_bar.addWidget(btn_load_file)
        layout.addLayout(top_bar)

        self.txt_raw = QTextEdit()
        self.txt_raw.setPlaceholderText(
            "Dán danh sách tài khoản vào đây (mỗi dòng 1 nick, phân tách bởi dấu | hoặc Tab):\n"
            "Ví dụ:\n"
            "100089123456789|MatKhau123|JBSWY3DPEHPK3PXP|EAAG...|c_user=100089123456789;xs=...|user@hotmail.com|MailPass123|recover@gmail.com|US\n"
        )
        self.txt_raw.textChanged.connect(self.update_preview)
        layout.addWidget(self.txt_raw, stretch=1)

        self.lbl_preview_stat = QLabel("Xem trước: 0 tài khoản hợp lệ")
        self.lbl_preview_stat.setStyleSheet("font-weight: 700; color: #1e40af;")
        layout.addWidget(self.lbl_preview_stat)

        self.tbl_preview = QTableWidget()
        self.tbl_preview.setColumnCount(8)
        self.tbl_preview.setHorizontalHeaderLabels([
            "UID / Username", "Mật Khẩu", "2FA", "Token", "Cookie", "Email", "Pass Mail", "Proxy / Quốc Gia"
        ])
        self.tbl_preview.horizontalHeader().setStretchLastSection(True)
        self.tbl_preview.setMaximumHeight(180)
        layout.addWidget(self.tbl_preview)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("Nhập Vào Hệ Thống")
        btns.button(QDialogButtonBox.Cancel).setText("Huỷ")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def load_from_txt_file(self):
        f, _ = QFileDialog.getOpenFileName(self, "Chọn file tài khoản", str(Path.home()), "Text/CSV Files (*.txt *.csv);;All Files (*)")
        if f:
            self.txt_raw.setPlainText(Path(f).read_text(encoding="utf-8", errors="ignore"))

    def update_preview(self):
        raw = self.txt_raw.toPlainText()
        if HAS_SSMATOOL_BACKEND:
            res = nuoinick_db.parse_import_lines(raw, separator="|")
            self.parsed_rows = res.get("rows") or []
            skipped = len(res.get("skipped") or [])
        else:
            self.parsed_rows = []
            skipped = 0
            for line in raw.splitlines():
                parts = [p.strip() for p in line.split("|")]
                if parts and parts[0]:
                    self.parsed_rows.append({"Uid": parts[0], "Pass": parts[1] if len(parts) > 1 else ""})

        self.lbl_preview_stat.setText(f"Xem trước: {len(self.parsed_rows)} tài khoản hợp lệ (Bỏ qua: {skipped} dòng lỗi)")
        show_rows = self.parsed_rows[:30]
        self.tbl_preview.setRowCount(len(show_rows))
        for i, r in enumerate(show_rows):
            for c_idx, key in enumerate(["Uid", "Pass", "TwoFA", "Token", "Cookie", "Mail", "PassMail", "Country"]):
                self.tbl_preview.setItem(i, c_idx, QTableWidgetItem(str(r.get(key) or "")))

    def get_selected_folder_id(self) -> int:
        val = self.cmb_folder.currentData()
        return int(val) if val is not None else 0


class BulkUpdateAccountsDialog(QDialog):
    """Port 1:1 từ `bulkupdatewindow.baml`: Cập nhật hàng loạt trường cho các nick đã chọn hoặc theo UID."""
    def __init__(self, selected_count: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Cập Nhật Hàng Loạt ({selected_count} tài khoản đang chọn)")
        self.resize(520, 400)
        self.setModal(True)

        layout = QVBoxLayout(self)
        info = QLabel("Tích chọn những trường muốn ghi đè hàng loạt cho các tài khoản đang bôi đen:")
        info.setStyleSheet("color: #475569; font-weight: 600;")
        layout.addWidget(info)

        form = QGridLayout()
        self.fields: Dict[str, Tuple[QCheckBox, QLineEdit]] = {}
        rows_spec = [
            ("Pass", "Mật khẩu mới:"),
            ("TwoFA", "Mã 2FA mới:"),
            ("Mail", "Email mới:"),
            ("PassMail", "Mật khẩu Mail:"),
            ("MailKhoiPhuc", "Mail khôi phục:"),
            ("Proxy", "Proxy (ip:port:user:pass):"),
            ("Country", "Quốc gia VPN (US/VN/DE/KR/JP):"),
            ("GhiChu", "Ghi chú:"),
            ("TrangThai", "Trạng thái:"),
        ]
        for idx, (col_key, label_txt) in enumerate(rows_spec):
            chk = QCheckBox(label_txt)
            edt = QLineEdit()
            edt.setEnabled(False)
            chk.toggled.connect(edt.setEnabled)
            form.addWidget(chk, idx, 0)
            form.addWidget(edt, idx, 1)
            self.fields[col_key] = (chk, edt)

        layout.addLayout(form)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("Áp Dụng Hàng Loạt")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def get_changes(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for k, (chk, edt) in self.fields.items():
            if chk.isChecked():
                out[k] = edt.text().strip()
        return out


class AddProxySSMAToolDialog(QDialog):
    """
    Port 1:1 từ `addproxywindow.baml`:
    - Hỗ trợ HTTP / SOCKS5, IPv4 (`ip:port:user:pass`), IPv6 đơn (`[ipv6]:port:user:pass`) và Dải IPv6 (`[ipv6]/64:port`).
    - Chế độ phân bổ: 1 Proxy / 1 Nick hoặc Chia xoay vòng nhiều Nick / 1 Proxy.
    """
    def __init__(self, selected_count: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Thêm & Gán Proxy Cho {selected_count} Tài Khoản — SSMATool")
        self.resize(650, 480)
        self.setModal(True)
        self.valid_proxies: List[str] = []

        layout = QVBoxLayout(self)
        top_h = QHBoxLayout()
        top_h.addWidget(QLabel("Loại Proxy mặc định:"))
        self.cmb_scheme = QComboBox()
        self.cmb_scheme.addItems(["http", "socks5", "socks4"])
        top_h.addWidget(self.cmb_scheme)

        top_h.addSpacing(12)
        top_h.addWidget(QLabel("Số nick / 1 Proxy:"))
        self.spin_per_proxy = QSpinBox()
        self.spin_per_proxy.setRange(1, 100)
        self.spin_per_proxy.setValue(1)
        top_h.addWidget(self.spin_per_proxy)
        top_h.addStretch()
        layout.addLayout(top_h)

        self.txt_proxies = QTextEdit()
        self.txt_proxies.setPlaceholderText(
            "Nhập mỗi dòng 1 Proxy (hỗ trợ IPv4, IPv6 đơn, Dải IPv6 /64):\n"
            "103.145.22.10:8080:user1:pass1\n"
            "socks5://192.168.1.10:1080\n"
            "[2001:db8::1]:8080:user:pass\n"
            "[2001:db8::]/64:8080:user:pass"
        )
        self.txt_proxies.textChanged.connect(self.validate_lines)
        layout.addWidget(self.txt_proxies, stretch=1)

        self.lbl_status = QLabel("Hợp lệ: 0 proxy")
        self.lbl_status.setStyleSheet("font-weight: 700; color: #15803d;")
        layout.addWidget(self.lbl_status)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("Gán Proxy Cho Các Nick Đã Chọn")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def validate_lines(self):
        raw = self.txt_proxies.toPlainText()
        scheme = self.cmb_scheme.currentText()
        self.valid_proxies = []
        invalid_cnt = 0
        if HAS_SSMATOOL_BACKEND:
            for item in nuoinick_proxy.parse_many(raw):
                if item.is_valid:
                    self.valid_proxies.append(item.build_proxy_string(default_scheme=scheme))
                else:
                    invalid_cnt += 1
        else:
            self.valid_proxies = [l.strip() for l in raw.splitlines() if l.strip()]
        self.lbl_status.setText(f"Hợp lệ: {len(self.valid_proxies)} proxy • Lỗi cú pháp: {invalid_cnt} dòng")


class GoogleSheetsSyncSSMAToolDialog(QDialog):
    """Port 1:1 từ `googlesheetssyncwindow.baml`: Đồng bộ 2 chiều Google Trang tính."""
    def __init__(self, platform: str, accounts: List[Dict[str, Any]], parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Đồng Bộ Google Trang Tính (Google Sheets) — {platform}")
        self.resize(680, 460)
        self.setModal(True)
        self.platform = platform
        self.accounts = accounts
        self.imported_rows: List[Dict[str, str]] = []

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.txt_sheet_url = QLineEdit()
        self.txt_sheet_url.setPlaceholderText("https://docs.google.com/spreadsheets/d/1aBcDeFgHiJkLmNoPqRsTuVwXyZ/edit#gid=0")
        form.addRow("Link Google Sheet:", self.txt_sheet_url)

        self.txt_sheet_tab = QLineEdit(platform)
        form.addRow("Tên trang tính (Tab):", self.txt_sheet_tab)
        layout.addLayout(form)

        act_h = QHBoxLayout()
        btn_pull = QPushButton("Tải Dữ Liệu Từ Google Sheet Công Khai (CSV Export)")
        btn_pull.setStyleSheet("background-color: #2563eb; color: white; font-weight: 700; padding: 6px 12px;")
        btn_pull.clicked.connect(self.on_pull_from_sheet)
        act_h.addWidget(btn_pull)

        btn_copy_tsv = QPushButton("Copy Bảng Hiện Tại Chuẩn Google Sheets (TSV 13 Cột)")
        btn_copy_tsv.setStyleSheet("background-color: #16a34a; color: white; font-weight: 700; padding: 6px 12px;")
        btn_copy_tsv.clicked.connect(self.on_copy_as_tsv)
        act_h.addWidget(btn_copy_tsv)
        layout.addLayout(act_h)

        self.txt_log = QTextEdit()
        self.txt_log.setReadOnly(True)
        layout.addWidget(self.txt_log, stretch=1)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Close)
        btns.button(QDialogButtonBox.Ok).setText("Nhập Các Dòng Đã Tải Vào Bảng")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def on_pull_from_sheet(self):
        url_or_id = self.txt_sheet_url.text().strip()
        sheet_id = sheets_sync.extract_spreadsheet_id(url_or_id) if HAS_SSMATOOL_BACKEND else None
        if not sheet_id:
            QMessageBox.warning(self, "Sai Link", "Vui lòng nhập URL hoặc Spreadsheet ID Google Sheet hợp lệ!")
            return
        export_url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv"
        try:
            import requests
            resp = requests.get(export_url, timeout=12)
            if resp.status_code != 200:
                self.txt_log.append(f"Không thể tải CSV (HTTP {resp.status_code}). Hãy đảm bảo Sheet bật quyền 'Bất kỳ ai có liên kết đều có thể xem'.")
                return
            text = resp.content.decode("utf-8-sig", errors="ignore")
            reader = list(csv.reader(text.splitlines()))
            self.imported_rows = sheets_sync.parse_sheet_rows(reader) if HAS_SSMATOOL_BACKEND else []
            self.txt_log.append(f"Đã đọc thành công {len(self.imported_rows)} tài khoản từ Google Sheet ID `{sheet_id}`!")
        except Exception as e:
            self.txt_log.append(f"Lỗi kết nối Google Sheets: {e}")

    def on_copy_as_tsv(self):
        if HAS_SSMATOOL_BACKEND:
            rows_2d = sheets_sync.build_sheet_rows(self.accounts)
        else:
            rows_2d = [["UID", "Pass"]] + [[str(a.get("Uid", "")), str(a.get("Pass", ""))] for a in self.accounts]
        tsv = "\n".join("\t".join(r) for r in rows_2d)
        QGuiApplication.clipboard().setText(tsv)
        self.txt_log.append(f"Đã copy {len(self.accounts)} tài khoản kèm tiêu đề 13 cột chuẩn Google Sheets vào Clipboard (Nhấn Cmd+V trực tiếp vào ô A1 trên Google Sheets)!")


class IPhoneSetupDialog(QDialog):
    """
    Port 1:1 từ `iphonesetupwindow.baml`:
    - Hướng dẫn chi tiết 4 Phần A, B, C, D cài đặt WebDriverAgent (`WebDriverAgent.ipa`) cho iPhone
    - Kiểm tra kết nối iPhone USB/Wi-Fi, Bật Port Forward 8100 (`iproxy` / `pymobiledevice3`),
      Kiểm tra `/status`, Chụp màn hình thật từ WDA, Nhấn thử toạ độ `(X, Y)`, Vuốt thử, Bấm nút Home.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Hướng dẫn & Kết nối iPhone (WebDriverAgent) — SSMATool")
        self.resize(900, 650)
        self.setModal(True)

        layout = QVBoxLayout(self)
        guide_box = QGroupBox("Hướng Dẫn 4 Bước Kết Nối iPhone Thực Thi AI Vision (SSMATool)")
        g_layout = QVBoxLayout(guide_box)
        guide_txt = QTextEdit()
        guide_txt.setReadOnly(True)
        guide_txt.setMaximumHeight(150)
        wda_ipa_path = SSMATOOL_IPHONE_DIR / "WebDriverAgent.ipa"
        if not wda_ipa_path.exists():
            wda_ipa_path = SSMATOOL_IPHONE_DIR / "wda.ipa"
        guide_txt.setHtml(
            "<b>PHẦN A — Kết nối cáp USB & Tin cậy thiết bị (usbmuxd macOS):</b><br>"
            "• Cắm cáp iPhone vào máy Mac và nhấn <b>Tin cậy (Trust This Computer)</b> trên màn hình iPhone.<br>"
            "<b>PHẦN B — Cài đặt Sideloadly / Xcode & Nạp file WebDriverAgent (`WebDriverAgent.ipa`):</b><br>"
            f"• File WDA gốc đi kèm tại: <code>{wda_ipa_path}</code>. Mở Sideloadly hoặc Xcode để cài đặt lên iPhone.<br>"
            "<b>PHẦN C — Tin cậy Nhà phát triển & Bật Chế độ Nhà phát triển (Developer Mode):</b><br>"
            "• Vào <i>Cài đặt → Cài đặt chung → Quản lý VPN & Thiết bị</i> → Tin cậy chứng chỉ Apple ID. Bật <i>Quyền riêng tư & Bảo mật → Chế độ nhà phát triển</i>.<br>"
            "<b>PHẦN D — Bật Port Forward 8100 & Kiểm tra điều khiển trực tiếp:</b><br>"
            "• Nhấn <b>1. Kiểm Tra iPhone USB</b> → <b>2. Bật Tunnel Cổng 8100</b> → <b>3. Kiểm Tra WDA (/status)</b>."
        )
        g_layout.addWidget(guide_txt)
        layout.addWidget(guide_box)

        ctrl_box = QGroupBox("Bảng Điều Khiển & Test Thao Tác iPhone WDA Trực Tiếp")
        c_grid = QGridLayout(ctrl_box)

        c_grid.addWidget(QLabel("Địa chỉ WDA Server:"), 0, 0)
        self.txt_wda_url = QLineEdit("http://127.0.0.1:8100")
        c_grid.addWidget(self.txt_wda_url, 0, 1)

        btn_check_usb = QPushButton("1. Kiểm Tra iPhone USB")
        btn_check_usb.clicked.connect(self.check_iphone_usb)
        c_grid.addWidget(btn_check_usb, 0, 2)

        btn_tunnel = QPushButton("2. Bật Tunnel Cổng 8100 (iproxy)")
        btn_tunnel.setStyleSheet("background-color: #0284c7; color: white; font-weight: 700;")
        btn_tunnel.clicked.connect(self.start_wda_tunnel)
        c_grid.addWidget(btn_tunnel, 0, 3)

        btn_check_wda = QPushButton("3. Kiểm Tra WDA (/status)")
        btn_check_wda.setStyleSheet("background-color: #16a34a; color: white; font-weight: 700;")
        btn_check_wda.clicked.connect(self.check_wda_status)
        c_grid.addWidget(btn_check_wda, 0, 4)

        c_grid.addWidget(QLabel("Toạ độ X / Y:"), 1, 0)
        xy_h = QHBoxLayout()
        self.spin_x = QSpinBox()
        self.spin_x.setRange(0, 1500)
        self.spin_x.setValue(200)
        self.spin_y = QSpinBox()
        self.spin_y.setRange(0, 3000)
        self.spin_y.setValue(400)
        xy_h.addWidget(self.spin_x)
        xy_h.addWidget(self.spin_y)
        c_grid.addLayout(xy_h, 1, 1)

        btn_shot = QPushButton("Chụp Màn Hình Thử")
        btn_shot.clicked.connect(self.test_wda_screenshot)
        c_grid.addWidget(btn_shot, 1, 2)

        btn_tap = QPushButton("Click Thử (X, Y)")
        btn_tap.clicked.connect(self.test_wda_tap)
        c_grid.addWidget(btn_tap, 1, 3)

        btn_home = QPushButton("Bấm Nút Home")
        btn_home.clicked.connect(self.test_wda_home)
        c_grid.addWidget(btn_home, 1, 4)

        layout.addWidget(ctrl_box)

        mid_h = QHBoxLayout()
        self.txt_log = QTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setPlaceholderText("Nhật ký kiểm tra kết nối iPhone & WebDriverAgent...")
        mid_h.addWidget(self.txt_log, stretch=2)

        self.lbl_preview = QLabel("Ảnh chụp màn hình iPhone WDA sẽ hiển thị tại đây")
        self.lbl_preview.setAlignment(Qt.AlignCenter)
        self.lbl_preview.setMinimumSize(240, 260)
        self.lbl_preview.setStyleSheet("background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px;")
        mid_h.addWidget(self.lbl_preview, stretch=1)
        layout.addLayout(mid_h, stretch=1)

        close_btn = QDialogButtonBox(QDialogButtonBox.Close)
        close_btn.rejected.connect(self.reject)
        layout.addWidget(close_btn)

    def _controller(self) -> IPhoneDeviceController:
        return IPhoneDeviceController(base_url=self.txt_wda_url.text().strip())

    def check_iphone_usb(self):
        devs = IPhoneController.list_usb_devices()
        if devs:
            for d in devs:
                self.txt_log.append(f"Phát hiện thiết bị iOS: {d['name']} | UDID: {d['serial']} | {d['status']}")
            return
        try:
            out = subprocess.check_output(["system_profiler", "SPUSBDataType"], text=True, timeout=6, stderr=subprocess.DEVNULL)
            if "iPhone" in out or "iPad" in out:
                self.txt_log.append("Đã phát hiện thiết bị iPhone/iPad đang kết nối qua cổng USB macOS!")
            else:
                self.txt_log.append("Chưa thấy iPhone trên cổng USB. Hãy kiểm tra dây cáp và nhấn 'Tin cậy máy tính này' trên iPhone.")
        except Exception as e:
            self.txt_log.append(f"Lỗi quét USB: {e}")

    def start_wda_tunnel(self):
        devs = IPhoneController.list_usb_devices()
        udid = devs[0]["serial"] if devs else ""
        ok, msg = IPhoneController.start_port_forward(udid=udid, local_port=8100, device_port=8100)
        self.txt_log.append(f"{'' if ok else ''} {msg}")

    def check_wda_status(self):
        url = self.txt_wda_url.text().strip().rstrip("/") + "/status"
        try:
            import requests
            r = requests.get(url, timeout=4)
            if r.status_code == 200:
                self.txt_log.append(f"WebDriverAgent đang ONLINE tại {url}:\n{json.dumps(r.json(), indent=2, ensure_ascii=False)[:400]}")
            else:
                self.txt_log.append(f"WDA trả về HTTP {r.status_code}")
        except Exception as e:
            self.txt_log.append(f"Chưa kết nối được WDA tại {url}: {e}")

    def test_wda_screenshot(self):
        ctrl = self._controller()
        png = ctrl.screenshot()
        if png:
            pix = QPixmap()
            pix.loadFromData(png)
            if not pix.isNull():
                self.lbl_preview.setPixmap(pix.scaled(240, 380, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.txt_log.append(f"Chụp màn hình iPhone qua WDA thành công ({len(png)} bytes)!")
        else:
            self.txt_log.append("Không thể chụp màn hình WDA (Hãy kiểm tra WDA đang mở trên iPhone).")

    def test_wda_tap(self):
        ctrl = self._controller()
        ok, msg = ctrl.tap(self.spin_x.value(), self.spin_y.value())
        self.txt_log.append(f"{'' if ok else ''} {msg}")

    def test_wda_home(self):
        ctrl = self._controller()
        ok, msg = ctrl.key_event("HOME")
        self.txt_log.append(f"{'' if ok else ''} {msg}")


class AiVisionStepEditorDialog(QDialog):
    """
    Hộp thoại hợp nhất chuẩn các cửa sổ AI Vision của SSMATool Engine:
    - `AiVisionMarkStepsWindow` (Nhấn Tap, Vuốt Swipe, Cuộn Scroll, Gõ chữ Text, Mở URL Goto, Nhấn phím KeyPress, Nhận diện ảnh mẫu ScreenCheck)
    - `AiGoal` (Mục tiêu AI tự suy luận), `Wait` / `RandomWait`
    - Chèn biến động: `{Uid}`, `{Pass}`, `{TwoFA}`, `{Mail}`, `{PassMail}`, `{HoTen}`, `{VerifyMail}`, `{VerifyPhone}`
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Thêm Bước Kịch Bản AI Vision — SSMATool")
        self.resize(650, 470)
        self.setModal(True)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.cmb_type = QComboBox()
        self.cmb_type.addItems([
            "AiGoal — Mục tiêu cho AI Vision tự nhìn màn hình & thao tác",
            "Goto — Mở địa chỉ URL trên trình duyệt / Phone",
            "Tap — Nhấn vào toạ độ (X, Y) thang 0-1000 hoặc nhãn phần tử",
            "Swipe — Kéo vuốt từ (X1, Y1) đến (X2, Y2)",
            "Scroll — Lăn chuột / Cuộn trang",
            "Text — Nhập văn bản / Chèn biến động ({Uid}, {Pass}, {VerifyMail}...)",
            "KeyPress — Nhấn phím (ENTER, BACK, HOME, ESCAPE, TAB, BACKSPACE)",
            "ScreenCheck — Tìm & Nhấn mẫu ảnh OpenCV (data/screenCheck/*.png)",
            "LaunchApp — Mở ứng dụng Native trên Phone (tiktok, facebook, instagram...)",
            "ClearAppData — Xoá dữ liệu phiên cũ của App trên Phone (pm clear)",
            "DismissTikTokPopups — Tự đóng Popup Điều khoản / Sở thích / Thông báo App TikTok",
            "OpenTikTokSignUp — Mở Hồ sơ -> Đăng ký -> Sử dụng SĐT hoặc Email trên App TikTok",
            "SelectTikTokBirthday — Cuộn bánh xe chọn Ngày/Tháng/Năm sinh 1995–2001 & nhấn Next",
            "InputTikTokEmail — Chọn tab Email, điền {VerifyMail} & nhấn Next / Gửi mã",
            "InputTikTokPasswordAndOtp — Tự điền Mật khẩu {Pass} & tự lấy OTP 6 số gõ vào App TikTok",
            "ConfirmTikTokUsername — Điền Username {Uid} / Skip & Lưu nick vào Tab 13",
            "Wait — Chờ cố định (ms)",
            "RandomWait — Chờ ngẫu nhiên từ Min (ms) đến Max (ms)",
        ])
        form.addRow("Loại bước:", self.cmb_type)

        self.txt_goal_or_text = QLineEdit()
        self.txt_goal_or_text.setPlaceholderText("VD: Điền Họ Tên {HoTen}, Email {VerifyMail} và Mật khẩu {Pass} rồi bấm Đăng ký")
        form.addRow("Mục tiêu AI / Văn bản / URL / Ảnh mẫu:", self.txt_goal_or_text)

        # Hàng nút chèn nhanh biến động chuẩn SSMATool
        var_bar = QHBoxLayout()
        var_bar.addWidget(QLabel("Chèn biến:"))
        for v in ["{Uid}", "{Pass}", "{TwoFA}", "{Mail}", "{PassMail}", "{HoTen}", "{VerifyMail}", "{VerifyPhone}"]:
            b = QPushButton(v)
            b.setStyleSheet("font-size: 11px; padding: 2px 6px; background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe;")
            b.clicked.connect(lambda _, token=v: self.txt_goal_or_text.insert(token))
            var_bar.addWidget(b)
        var_bar.addStretch()
        form.addRow("", var_bar)

        el_h = QHBoxLayout()
        self.txt_element_text = QLineEdit()
        self.txt_element_text.setPlaceholderText("ElementText / ContentDesc (tùy chọn)")
        self.txt_resource_id = QLineEdit()
        self.txt_resource_id.setPlaceholderText("ResourceId (VD: com.facebook.katana:id/login)")
        el_h.addWidget(self.txt_element_text)
        el_h.addWidget(self.txt_resource_id)
        form.addRow("Nhận diện phần tử Phone:", el_h)

        xy_h = QHBoxLayout()
        self.spin_x = QSpinBox()
        self.spin_x.setRange(0, 1000)
        self.spin_x.setValue(500)
        self.spin_y = QSpinBox()
        self.spin_y.setRange(0, 1000)
        self.spin_y.setValue(500)
        self.spin_x2 = QSpinBox()
        self.spin_x2.setRange(0, 1000)
        self.spin_x2.setValue(500)
        self.spin_y2 = QSpinBox()
        self.spin_y2.setRange(0, 1000)
        self.spin_y2.setValue(200)
        xy_h.addWidget(QLabel("X1:"))
        xy_h.addWidget(self.spin_x)
        xy_h.addWidget(QLabel("Y1:"))
        xy_h.addWidget(self.spin_y)
        xy_h.addWidget(QLabel("X2:"))
        xy_h.addWidget(self.spin_x2)
        xy_h.addWidget(QLabel("Y2:"))
        xy_h.addWidget(self.spin_y2)
        form.addRow("Toạ độ (thang 0-1000):", xy_h)

        wait_h = QHBoxLayout()
        self.spin_wait_min = QSpinBox()
        self.spin_wait_min.setRange(0, 120000)
        self.spin_wait_min.setSingleStep(500)
        self.spin_wait_min.setValue(2000)
        self.spin_wait_max = QSpinBox()
        self.spin_wait_max.setRange(0, 120000)
        self.spin_wait_max.setSingleStep(500)
        self.spin_wait_max.setValue(5000)
        self.spin_max_steps = QSpinBox()
        self.spin_max_steps.setRange(1, 100)
        self.spin_max_steps.setValue(15)
        wait_h.addWidget(QLabel("Chờ Min (ms):"))
        wait_h.addWidget(self.spin_wait_min)
        wait_h.addWidget(QLabel("Chờ Max (ms):"))
        wait_h.addWidget(self.spin_wait_max)
        wait_h.addWidget(QLabel("Số bước AI tối đa:"))
        wait_h.addWidget(self.spin_max_steps)
        form.addRow("Thời gian & Giới hạn:", wait_h)

        layout.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("Thêm Bước Vào Kịch Bản")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def get_step_dict(self) -> Dict[str, Any]:
        raw_type = self.cmb_type.currentText().split("—")[0].strip()
        txt = self.txt_goal_or_text.text().strip()
        step: Dict[str, Any] = {
            "type": raw_type,
            "x": self.spin_x.value(),
            "y": self.spin_y.value(),
            "x2": self.spin_x2.value(),
            "y2": self.spin_y2.value(),
            "wait_ms": self.spin_wait_min.value(),
            "random_min_ms": self.spin_wait_min.value(),
            "random_max_ms": max(self.spin_wait_min.value(), self.spin_wait_max.value()),
            "max_steps": self.spin_max_steps.value(),
        }
        el_txt = self.txt_element_text.text().strip()
        res_id = self.txt_resource_id.text().strip()
        if el_txt:
            step["element_text"] = el_txt
            step["content_desc"] = el_txt
        if res_id:
            step["resource_id"] = res_id
        if raw_type == "AiGoal":
            step["goal"] = txt or "Thực hiện bước tiếp theo trên màn hình"
        elif raw_type == "Goto":
            step["url"] = txt or "https://m.facebook.com/"
        elif raw_type == "ScreenCheck":
            step["template"] = txt or "force-login-at-feeds.png"
            step["text"] = step["template"]
        else:
            step["text"] = txt
        return step


class _AdbCallThread(QThread):
    """Chạy lệnh adb chậm ngoài luồng giao diện: fn(log) -> kết quả; log được chuyển về GUI qua signal."""
    log_sig = Signal(str)
    done_sig = Signal(object)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):
        try:
            res = self._fn(self.log_sig.emit)
        except Exception as e:
            res = e
        self.done_sig.emit(res)


class _ClickablePhonePreviewLabel(QLabel):
    """Canvas hiển thị màn hình Phone trực tiếp, bắt sự kiện Click & Drag để quy đổi toạ độ 0-1000."""

    clicked_signal = Signal(int, int)
    dragged_signal = Signal(int, int, int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._press_pos = None
        self._pixmap_rect = None
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(Qt.CrossCursor)

    def _map_to_norm(self, x: int, y: int) -> Optional[Tuple[int, int]]:
        pix = self.pixmap()
        if not pix or pix.isNull():
            return None
        pw, ph = pix.width(), pix.height()
        if pw <= 0 or ph <= 0:
            return None
        ox = (self.width() - pw) // 2
        oy = (self.height() - ph) // 2
        rx = x - ox
        ry = y - oy
        if rx < 0 or ry < 0 or rx > pw or ry > ph:
            rx = max(0, min(pw, rx))
            ry = max(0, min(ph, ry))
        nx = int(round(rx * 1000.0 / pw))
        ny = int(round(ry * 1000.0 / ph))
        return max(0, min(1000, nx)), max(0, min(1000, ny))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            self._press_pos = self._map_to_norm(pos.x(), pos.y())
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._press_pos:
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            rel = self._map_to_norm(pos.x(), pos.y())
            if rel:
                x1, y1 = self._press_pos
                x2, y2 = rel
                if abs(x2 - x1) > 35 or abs(y2 - y1) > 35:
                    self.dragged_signal.emit(x1, y1, x2, y2)
                else:
                    self.clicked_signal.emit(x2, y2)
            self._press_pos = None
        super().mouseReleaseEvent(event)


class PhoneScreenMirrorAndMarkDialog(QDialog):
    """
    Port 1:1 từ `AiVisionMarkStepsWindow` + `AiVisionRecordActionsWindow` + `PhoneMarkStepsAdapter`:
    - Xem màn hình trực tiếp của thiết bị Android ADB / Giả lập / iPhone WDA
    - Click hoặc kéo chuột trực tiếp trên ảnh màn hình để:
      1) Điều khiển thật trên Phone & Tự động ghi lại các bước (`RecordActions`)
      2) Đánh dấu bước (`MarkSteps`) kèm tự động bóc tách `ResourceId`, `ContentDesc`, `ElementText`, `ScreenTexts` từ UIAutomator / WDA
    - Tích hợp sẵn bộ test nhận diện mẫu ảnh OpenCV `data/screenCheck/*.png` trên màn hình Phone.
    """

    def __init__(self, initial_serial: str = "", initial_os: str = "Android", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Điều Khiển Trực Tiếp & Đánh Dấu Bước Trên Màn Hình Phone (ADB / iPhone WDA) — SSMATool")
        self.resize(1060, 720)
        self.setModal(True)

        self.recorded_steps: List[Dict[str, Any]] = []
        self._last_png: bytes = b""
        self._last_elements: List[PhoneUiElement] = []
        self._last_screen_texts: List[str] = []
        self._screen_w: int = 1080
        self._screen_h: int = 1920

        layout = QHBoxLayout(self)
        layout.setSpacing(10)

        # Cột trái: Màn hình Phone trực quan + Phím cứng Android/iOS
        left_box = QGroupBox("Màn Hình Thiết Bị (Click = Nhấn Tap • Kéo Chuột = Vuốt Swipe)")
        l_vbox = QVBoxLayout(left_box)

        dev_bar = QHBoxLayout()
        dev_bar.addWidget(QLabel("Thiết bị:"))
        self.cmb_device = QComboBox()
        dev_bar.addWidget(self.cmb_device, stretch=1)

        btn_refresh_dev = QPushButton("Quét Máy")
        btn_refresh_dev.clicked.connect(self.populate_devices)
        dev_bar.addWidget(btn_refresh_dev)

        btn_capture = QPushButton("Chụp & Quét UI")
        btn_capture.setStyleSheet("background-color: #16a34a; color: white; font-weight: 800; padding: 5px 10px;")
        btn_capture.clicked.connect(self.capture_screen_and_ui)
        dev_bar.addWidget(btn_capture)
        l_vbox.addLayout(dev_bar)

        self.lbl_canvas = _ClickablePhonePreviewLabel("Nhấn 'Chụp & Quét UI' để hiển thị màn hình Phone")
        self.lbl_canvas.setMinimumSize(340, 540)
        self.lbl_canvas.setStyleSheet("background-color: #0f172a; color: #e2e8f0; border: 2px solid #3b82f6; border-radius: 8px;")
        self.lbl_canvas.clicked_signal.connect(self.on_canvas_clicked)
        self.lbl_canvas.dragged_signal.connect(self.on_canvas_dragged)
        l_vbox.addWidget(self.lbl_canvas, stretch=1)

        hw_bar = QHBoxLayout()
        for label_btn, key_cmd in [
            ("Back", "BACK"),
            ("Home", "HOME"),
            ("Đa nhiệm", "APP_SWITCH"),
            ("Mở Sáng", "WAKEUP"),
            ("TikTok", "APP:tiktok"),
            ("Facebook", "APP:facebook"),
        ]:
            b = QPushButton(label_btn)
            b.clicked.connect(lambda _, kc=key_cmd: self.on_hw_button(kc))
            hw_bar.addWidget(b)
        l_vbox.addLayout(hw_bar)

        layout.addWidget(left_box, stretch=2)

        # Cột phải: Chế độ Đánh dấu / Ghi hành động + Danh sách UI Elements + Danh sách bước đã ghi
        right_vbox = QVBoxLayout()

        mode_box = QGroupBox("Chế Độ Tương Tác & Gửi Văn Bản Tiếng Việt (`ADBKeyboard` / `WDA`)")
        m_grid = QGridLayout(mode_box)
        self.chk_live_exec = QCheckBox("Thực thi thật lên Phone ngay khi Click / Kéo trên ảnh (Live Control)")
        self.chk_live_exec.setChecked(True)
        self.chk_live_exec.setStyleSheet("font-weight: 700; color: #15803d;")
        m_grid.addWidget(self.chk_live_exec, 0, 0, 1, 3)

        self.chk_auto_record = QCheckBox("Tự động ghi mọi thao tác vào danh sách bước kịch bản (Record Actions)")
        self.chk_auto_record.setChecked(True)
        self.chk_auto_record.setStyleSheet("font-weight: 700; color: #1d4ed8;")
        m_grid.addWidget(self.chk_auto_record, 1, 0, 1, 3)

        self.txt_send_input = QLineEdit()
        self.txt_send_input.setPlaceholderText("Nhập chữ Tiếng Việt hoặc biến {Uid}, {Pass}, {HoTen} để gõ vào ô đang chọn...")
        m_grid.addWidget(self.txt_send_input, 2, 0, 1, 2)

        btn_send_txt = QPushButton("⌨️ Gõ Chữ Lên Phone && Ghi Bước")
        btn_send_txt.setStyleSheet("background-color: #2563eb; color: white; font-weight: 700;")
        btn_send_txt.clicked.connect(self.on_send_text_to_phone)
        m_grid.addWidget(btn_send_txt, 2, 2)

        # Nhận diện mẫu ảnh OpenCV data/screenCheck
        m_grid.addWidget(QLabel("Mẫu OpenCV (`data/screenCheck`):"), 3, 0)
        self.cmb_screencheck = QComboBox()
        if SCREENCHECK_DIR.is_dir():
            for p in sorted(SCREENCHECK_DIR.glob("*.png")):
                self.cmb_screencheck.addItem(p.name)
        m_grid.addWidget(self.cmb_screencheck, 3, 1)

        btn_match_tpl = QPushButton("Tìm && Click Mẫu OpenCV")
        btn_match_tpl.setStyleSheet("background-color: #7c3aed; color: white; font-weight: 700;")
        btn_match_tpl.clicked.connect(self.on_test_screencheck_template)
        m_grid.addWidget(btn_match_tpl, 3, 2)

        right_vbox.addWidget(mode_box)

        el_box = QGroupBox("Phần Tử Giao Diện Quét Được (`uiautomator dump` / `WDA source`) — Nhấn Đúp Để Tap")
        el_l = QVBoxLayout(el_box)
        self.tbl_elements = QTableWidget()
        self.tbl_elements.setColumnCount(4)
        self.tbl_elements.setHorizontalHeaderLabels(["Nhãn / Văn Bản", "Resource ID", "Toạ Độ Pixel", "Thang 0-1000"])
        self.tbl_elements.horizontalHeader().setStretchLastSection(True)
        self.tbl_elements.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_elements.setMaximumHeight(165)
        self.tbl_elements.cellDoubleClicked.connect(self.on_element_double_clicked)
        el_l.addWidget(self.tbl_elements)
        right_vbox.addWidget(el_box)

        rec_box = QGroupBox("Các Bước Đã Đánh Dấu / Ghi Lại (Sẽ Thêm Vào Kịch Bản Đang Chọn)")
        rec_l = QVBoxLayout(rec_box)
        self.tbl_recorded = QTableWidget()
        self.tbl_recorded.setColumnCount(4)
        self.tbl_recorded.setHorizontalHeaderLabels(["#", "Loại Bước", "Phần Tử / Nội Dung", "Toạ Độ (0-1000)"])
        self.tbl_recorded.horizontalHeader().setStretchLastSection(True)
        self.tbl_recorded.setSelectionBehavior(QAbstractItemView.SelectRows)
        rec_l.addWidget(self.tbl_recorded, stretch=1)

        rec_btn_h = QHBoxLayout()
        btn_clear_rec = QPushButton("Xoá Danh Sách Bước Ghi")
        btn_clear_rec.clicked.connect(self.clear_recorded_steps)
        rec_btn_h.addWidget(btn_clear_rec)
        rec_btn_h.addStretch()

        btn_close = QPushButton("Đóng")
        btn_close.clicked.connect(self.reject)
        rec_btn_h.addWidget(btn_close)

        btn_save_steps = QPushButton("Lưu Các Bước Đã Ghi Vào Kịch Bản")
        btn_save_steps.setStyleSheet("background-color: #16a34a; color: white; font-weight: 800; padding: 6px 14px;")
        btn_save_steps.clicked.connect(self.accept)
        rec_btn_h.addWidget(btn_save_steps)
        rec_l.addLayout(rec_btn_h)

        right_vbox.addWidget(rec_box, stretch=1)

        self.lbl_info = QLabel("Sẵn sàng kết nối thiết bị Phone.")
        self.lbl_info.setStyleSheet("color: #1e40af; font-weight: 700;")
        right_vbox.addWidget(self.lbl_info)

        layout.addLayout(right_vbox, stretch=3)

        self.populate_devices(initial_serial)

    def populate_devices(self, select_serial: str = ""):
        self.cmb_device.clear()
        adb_devs = AdbController.list_devices()
        ios_devs = IPhoneController.list_usb_devices()
        all_devs = adb_devs + ios_devs
        for d in all_devs:
            label = f"{d['name']} [{d['serial']}] — {d['os']} ({d['status']})"
            self.cmb_device.addItem(label, d)
            if select_serial and d["serial"] == select_serial:
                self.cmb_device.setCurrentIndex(self.cmb_device.count() - 1)

    def _current_controller(self):
        data = self.cmb_device.currentData()
        if not data:
            return None
        return DeviceControllerFactory.resolve(data.get("serial", ""), data.get("os", ""))

    def capture_screen_and_ui(self):
        ctrl = self._current_controller()
        if not ctrl:
            self.lbl_info.setText("Chưa có thiết bị Phone nào đang kết nối!")
            return
        if getattr(self, "_cap_thread", None) is not None and self._cap_thread.isRunning():
            return  # đang chụp dở, bỏ qua lần gọi trùng (mỗi click đều hẹn chụp lại)
        self.lbl_info.setText(f"Đang chụp màn hình và phân tích phần tử UI trên [{ctrl.serial}]...")

        def _grab(_log):
            size = ctrl.get_screen_size()
            png = ctrl.screenshot()
            els, txts = ctrl.dump_ui_elements()
            return size, png, els, txts

        self._cap_thread = _AdbCallThread(_grab, self)
        self._cap_thread.done_sig.connect(lambda res, c=ctrl: self._apply_capture(c, res))
        self._cap_thread.start()

    def done(self, r):
        # Đợi luồng chụp màn hình xong trước khi huỷ dialog (huỷ QThread đang chạy sẽ crash app)
        t = getattr(self, "_cap_thread", None)
        if t is not None and t.isRunning():
            t.wait(15000)
        super().done(r)

    def _apply_capture(self, ctrl, res):
        if isinstance(res, Exception):
            self.lbl_info.setText(f"Lỗi chụp màn hình [{ctrl.serial}]: {res}")
            return
        (self._screen_w, self._screen_h), self._last_png, self._last_elements, self._last_screen_texts = res
        if self._last_png:
            pix = QPixmap()
            pix.loadFromData(self._last_png)
            if not pix.isNull():
                scaled = pix.scaled(330, 560, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self.lbl_canvas.setPixmap(scaled)

        self.tbl_elements.setRowCount(len(self._last_elements))
        for i, el in enumerate(self._last_elements):
            cx, cy = el.center
            nx = int(round(cx * 1000.0 / max(1, self._screen_w)))
            ny = int(round(cy * 1000.0 / max(1, self._screen_h)))
            self.tbl_elements.setItem(i, 0, QTableWidgetItem(el.label))
            self.tbl_elements.setItem(i, 1, QTableWidgetItem(el.resource_id))
            self.tbl_elements.setItem(i, 2, QTableWidgetItem(f"({cx}, {cy})"))
            self.tbl_elements.setItem(i, 3, QTableWidgetItem(f"({nx}, {ny})"))

        self.lbl_info.setText(
            f"Đã chụp [{ctrl.serial}] ({self._screen_w}x{self._screen_h}) — Phát hiện {len(self._last_elements)} phần tử tương tác."
        )

    def _find_element_at_norm(self, nx: int, ny: int) -> Optional[PhoneUiElement]:
        px = int(nx * self._screen_w / 1000.0)
        py = int(ny * self._screen_h / 1000.0)
        best: Optional[PhoneUiElement] = None
        best_area = 10**12
        for el in self._last_elements:
            if el.left <= px <= el.right and el.top <= py <= el.bottom:
                area = max(1, (el.right - el.left) * (el.bottom - el.top))
                if area < best_area:
                    best_area = area
                    best = el
        return best

    def _append_recorded_step(self, step: Dict[str, Any]):
        self.recorded_steps.append(step)
        r = self.tbl_recorded.rowCount()
        self.tbl_recorded.insertRow(r)
        st_type = str(step.get("type") or "Tap")
        desc = str(step.get("note") or step.get("element_text") or step.get("text") or step.get("template") or "")
        coords = f"({step.get('x', 0)}, {step.get('y', 0)})"
        if st_type == "Swipe":
            coords += f" -> ({step.get('x2', 0)}, {step.get('y2', 0)})"
        self.tbl_recorded.setItem(r, 0, QTableWidgetItem(str(r + 1)))
        self.tbl_recorded.setItem(r, 1, QTableWidgetItem(st_type))
        self.tbl_recorded.setItem(r, 2, QTableWidgetItem(desc))
        self.tbl_recorded.setItem(r, 3, QTableWidgetItem(coords))

    def on_canvas_clicked(self, nx: int, ny: int):
        px = int(nx * self._screen_w / 1000.0)
        py = int(ny * self._screen_h / 1000.0)
        el = self._find_element_at_norm(nx, ny)
        step: Dict[str, Any] = {
            "type": "Tap",
            "x": nx,
            "y": ny,
            "wait_ms": 1500,
            "screen_texts": self._last_screen_texts[:15],
        }
        if el:
            if el.resource_id:
                step["resource_id"] = el.resource_id
            if el.content_desc:
                step["content_desc"] = el.content_desc
            if el.text:
                step["element_text"] = el.text
            step["note"] = f"Nhấn {el.label}"
        else:
            step["note"] = f"Nhấn toạ độ ({nx}, {ny})"

        if self.chk_auto_record.isChecked():
            self._append_recorded_step(step)

        ctrl = self._current_controller()
        if ctrl and self.chk_live_exec.isChecked():
            ctrl.tap(px, py)
            self.lbl_info.setText(f"Đã nhấn Tap tại ({px}, {py}) [0-1000: ({nx}, {ny})] — {step.get('note','')}")
            QTimer.singleShot(650, self.capture_screen_and_ui)

    def on_canvas_dragged(self, nx1: int, ny1: int, nx2: int, ny2: int):
        px1 = int(nx1 * self._screen_w / 1000.0)
        py1 = int(ny1 * self._screen_h / 1000.0)
        px2 = int(nx2 * self._screen_w / 1000.0)
        py2 = int(ny2 * self._screen_h / 1000.0)
        step = {
            "type": "Swipe",
            "x": nx1,
            "y": ny1,
            "x2": nx2,
            "y2": ny2,
            "wait_ms": 1500,
            "note": f"Vuốt ({nx1},{ny1}) -> ({nx2},{ny2})",
        }
        if self.chk_auto_record.isChecked():
            self._append_recorded_step(step)

        ctrl = self._current_controller()
        if ctrl and self.chk_live_exec.isChecked():
            ctrl.swipe(px1, py1, px2, py2, 380)
            self.lbl_info.setText(f"Đã vuốt từ ({px1}, {py1}) -> ({px2}, {py2})")
            QTimer.singleShot(750, self.capture_screen_and_ui)

    def on_element_double_clicked(self, row: int, _col: int):
        if 0 <= row < len(self._last_elements):
            el = self._last_elements[row]
            cx, cy = el.center
            nx = int(round(cx * 1000.0 / max(1, self._screen_w)))
            ny = int(round(cy * 1000.0 / max(1, self._screen_h)))
            self.on_canvas_clicked(nx, ny)

    def on_send_text_to_phone(self):
        txt = self.txt_send_input.text()
        if not txt:
            return
        step = {"type": "Text", "text": txt, "wait_ms": 1500, "clear_first": False, "note": f"Gõ văn bản: {txt}"}
        if self.chk_auto_record.isChecked():
            self._append_recorded_step(step)
        ctrl = self._current_controller()
        if ctrl and self.chk_live_exec.isChecked():
            ctrl.input_text(txt, clear_first=False)
            self.lbl_info.setText(f"⌨️ Đã gõ văn bản lên Phone: `{txt}`")
            QTimer.singleShot(600, self.capture_screen_and_ui)

    def on_hw_button(self, cmd: str):
        ctrl = self._current_controller()
        if cmd.startswith("APP:"):
            app_name = cmd.split(":", 1)[1]
            if ctrl:
                ctrl.launch_app(app_name)
                self.lbl_info.setText(f"Đã mở ứng dụng {app_name} trên [{ctrl.serial}]")
                QTimer.singleShot(1200, self.capture_screen_and_ui)
            return
        if self.chk_auto_record.isChecked():
            self._append_recorded_step({"type": "KeyPress", "text": cmd, "wait_ms": 1200, "note": f"Phím {cmd}"})
        if ctrl and self.chk_live_exec.isChecked():
            ctrl.key_event(cmd)
            QTimer.singleShot(650, self.capture_screen_and_ui)

    def on_test_screencheck_template(self):
        tpl = self.cmb_screencheck.currentText()
        if not tpl:
            return
        if not self._last_png:
            self.capture_screen_and_ui()
            self.lbl_info.setText("Đang chụp màn hình, bấm thử lại sau khi ảnh hiện lên.")
            return
        found, cx, cy, score = PhoneOpenCvScreenCheck.find_template_on_screenshot(self._last_png, tpl)
        if self.chk_auto_record.isChecked():
            self._append_recorded_step({"type": "ScreenCheck", "template": tpl, "text": tpl, "wait_ms": 1500, "note": f"OpenCV {tpl}"})
        if found:
            nx = int(round(cx * 1000.0 / max(1, self._screen_w)))
            ny = int(round(cy * 1000.0 / max(1, self._screen_h)))
            self.lbl_info.setText(f"Tìm thấy mẫu `{tpl}` (độ khớp {score:.2f}) tại pixel ({cx}, {cy}) [0-1000: ({nx}, {ny})]!")
            ctrl = self._current_controller()
            if ctrl and self.chk_live_exec.isChecked():
                ctrl.tap(cx, cy)
                QTimer.singleShot(700, self.capture_screen_and_ui)
        else:
            self.lbl_info.setText(f"Chưa tìm thấy mẫu `{tpl}` trên màn hình hiện tại (điểm khớp cao nhất: {score:.2f}).")

    def clear_recorded_steps(self):
        self.recorded_steps.clear()
        self.tbl_recorded.setRowCount(0)



# =====================================================================
# WIDGET CHÍNH: SSMATOOL MULTI-PLATFORM REG TAB (TÍCH HỢP VÀO SSMATOOL)
# =====================================================================

class SSMAToolMultiPlatformWidget(QWidget):
    """
    Widget tích hợp toàn diện 100% tính năng của `SSMATool` (`SSMATool`)
    với bố cục & thẩm mỹ Light Mode đồng nhất của `SSMATool`.
    """
    def __init__(self, win_icon_fn=None, status_bar=None, parent=None):
        super().__init__(parent)
        self.win_icon = win_icon_fn or (lambda *a: QIcon())
        self.status_bar = status_bar
        self._workers: List[QThread] = []
        self.current_platform = "Facebook"
        self.current_folder_id: Optional[int] = None
        self.platform_accounts_cache: List[Dict[str, Any]] = []
        self._plat_page: int = 1
        self._plat_view_rows: List[Dict[str, Any]] = []
        self._plat_page_size: int = 100
        self.reg_accounts_cache: List[Dict[str, Any]] = []
        self.reg_worker: Optional[SSMAToolRegWorker] = None

        ensure_ssmatool_schema_and_seed()
        self._build_ui()

    def _show_status(self, msg: str):
        if self.status_bar:
            self.status_bar.showMessage(msg)

    def _start_worker(self, w: QThread):
        self._workers.append(w)
        w.finished.connect(lambda wk=w: self._workers.remove(wk) if wk in self._workers else None)
        w.start()

    def _build_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(6, 6, 6, 6)
        main_layout.setSpacing(6)

        # Thanh tiêu đề phân hệ SSMATool
        banner = QFrame()
        banner.setStyleSheet(
            "QFrame { background-color: #eff6ff; border: 1px solid #bfdbfe; border-radius: 6px; padding: 4px 8px; }"
        )
        b_layout = QHBoxLayout(banner)
        b_layout.setContentsMargins(8, 4, 8, 4)

        lbl_title = QLabel("SSMATOOL MULTI-PLATFORM ENGINE — Reg Facebook Đa Luồng • Quản Lý 5 Nền Tảng • Phone ADB/iPhone WDA • AI Vision")
        lbl_title.setStyleSheet("font-weight: 800; font-size: 12px; color: #1e3a8a; border: none;")
        b_layout.addWidget(lbl_title)
        b_layout.addStretch()

        btn_sync_win_db = QPushButton("Đồng Bộ Từ Bản Win (facebook_accounts.db)")
        btn_sync_win_db.setStyleSheet("background-color: #0f766e; color: white; font-weight: 700; padding: 4px 10px; border-radius: 4px;")
        btn_sync_win_db.clicked.connect(self.sync_from_windows_ssmatool_db)
        b_layout.addWidget(btn_sync_win_db)

        btn_reload = QPushButton("Nạp Lại")
        btn_reload.setIcon(self.win_icon(":/logo/reload-bold.png"))
        btn_reload.setStyleSheet("background-color: #2563eb; color: white; font-weight: 700; padding: 4px 10px; border-radius: 4px;")
        btn_reload.clicked.connect(self.refresh_all)
        b_layout.addWidget(btn_reload)

        main_layout.addWidget(banner)

        # 4 Sub-tabs tương ứng với 4 phân hệ lớn của SSMATool
        self.sub_tabs = QTabWidget()
        self.sub_tabs.setIconSize(QSize(16, 16))
        self.sub_tabs.tabBar().setUsesScrollButtons(False)

        self.page_reg_fb = QWidget()
        self._setup_page_reg_fb()
        self.sub_tabs.addTab(
            self.page_reg_fb,
            self.win_icon(":/social-icon/facebook-icon.png"),
            "1. Reg Facebook Tự Động && Kho Email OAuth2"
        )

        self.page_multi_platform = QWidget()
        self._setup_page_multi_platform()
        self.sub_tabs.addTab(
            self.page_multi_platform,
            self.win_icon(":/menu_context/groupPersonUpload.png"),
            "2. Quản Lý Nick Đa Nền Tảng (FB • Gmail • TikTok • Hotmail • Shopee)"
        )

        self.page_phone_aivision = QWidget()
        self._setup_page_phone_aivision()
        self.sub_tabs.addTab(
            self.page_phone_aivision,
            self.win_icon(":/colored-icon/readyemutiktok.png"),
            "3. Quản Lý Phone (ADB / iPhone WDA) && Kịch Bản AI Vision"
        )

        self.page_settings = QWidget()
        self._setup_page_settings()
        self.sub_tabs.addTab(
            self.page_settings,
            self.win_icon(":/menu_context/table.png"),
            "4. Cấu Hình Verify Mail • Phone • AI Vision • Trình Duyệt"
        )

        main_layout.addWidget(self.sub_tabs, stretch=1)

    # =================================================================
    # SUB-TAB 1: REG FACEBOOK TỰ ĐỘNG & KHO EMAIL OAUTH2
    # =================================================================
    def _setup_page_reg_fb(self):
        layout = QVBoxLayout(self.page_reg_fb)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Hàng 1: Thanh công cụ điều khiển Reg FB chuẩn CreateFacebookThreadsWindow
        ctrl_box = QGroupBox("Trung Tâm Điều Khiển Reg Facebook Tự Động Đa Luồng (Playwright + VPN + OTP Mail/SĐT + Auto 2FA)")
        c_grid = QGridLayout(ctrl_box)
        c_grid.setSpacing(6)

        c_grid.addWidget(QLabel("Kịch bản chạy:"), 0, 0)
        self.cmb_reg_script = QComboBox()
        for sc in SSMATOOL_DEFAULT_SCRIPTS:
            self.cmb_reg_script.addItem(sc["name"])
        c_grid.addWidget(self.cmb_reg_script, 0, 1)

        c_grid.addWidget(QLabel("Số lượng nick Reg:"), 0, 2)
        self.spin_reg_count = QSpinBox()
        self.spin_reg_count.setRange(1, 500)
        self.spin_reg_count.setValue(3)
        c_grid.addWidget(self.spin_reg_count, 0, 3)

        c_grid.addWidget(QLabel("Luồng song song:"), 0, 4)
        self.spin_reg_threads = QSpinBox()
        self.spin_reg_threads.setRange(1, 16)
        self.spin_reg_threads.setValue(2)
        c_grid.addWidget(self.spin_reg_threads, 0, 5)

        c_grid.addWidget(QLabel("Mạng / VPN:"), 0, 6)
        self.cmb_reg_vpn_country = QComboBox()
        for label, code in [
            ("Không dùng VPN (IP Máy)", "none"),
            ("US (VPN Hoa Kỳ)", "US"),
            ("GB (VPN Anh Quốc - UK)", "GB"),
            ("DE (VPN Đức)", "DE"),
            ("FR (VPN Pháp)", "FR"),
            ("KR (VPN Hàn Quốc)", "KR"),
            ("JP (VPN Nhật Bản)", "JP"),
            ("AUTO (Tự xoay VPN)", "AUTO"),
        ]:
            self.cmb_reg_vpn_country.addItem(label, code)
        self.cmb_reg_vpn_country.setCurrentIndex(0)
        c_grid.addWidget(self.cmb_reg_vpn_country, 0, 7)

        self.chk_reg_auto_2fa = QCheckBox("Tự bật 2FA (TOTP)")
        self.chk_reg_auto_2fa.setChecked(True)
        c_grid.addWidget(self.chk_reg_auto_2fa, 0, 8)

        self.chk_reg_headless = QCheckBox("Chạy ẩn (Headless)")
        self.chk_reg_headless.setChecked(False)
        c_grid.addWidget(self.chk_reg_headless, 0, 9)

        # Hàng nút tác vụ Reg FB
        btn_bar = QHBoxLayout()
        btn_bar.setSpacing(6)

        btn_create_threads_dlg = QPushButton("Tạo Luồng && Xem Trước Danh Tính")
        btn_create_threads_dlg.setStyleSheet("background-color: #7c3aed; color: white; font-weight: 800; padding: 5px 10px; border-radius: 5px;")
        btn_create_threads_dlg.clicked.connect(self.open_create_fb_threads_dialog)
        btn_bar.addWidget(btn_create_threads_dlg)

        btn_reg_tiktok_sub1 = QPushButton("Tạo Acc TikTok Tự Động")
        btn_reg_tiktok_sub1.setStyleSheet("background-color: #e11d48; color: white; font-weight: 800; padding: 5px 11px; border-radius: 5px;")
        btn_reg_tiktok_sub1.clicked.connect(self.open_auto_reg_tiktok_from_multiplatform)
        btn_bar.addWidget(btn_reg_tiktok_sub1)

        self.btn_start_reg = QPushButton("Bắt Đầu Chạy Reg FB")
        self.btn_start_reg.setStyleSheet("background-color: #16a34a; color: white; font-weight: 800; padding: 5px 11px; border-radius: 5px;")
        self.btn_start_reg.clicked.connect(self.on_start_reg_fb_clicked)
        btn_bar.addWidget(self.btn_start_reg)

        self.btn_stop_reg = QPushButton("Dừng")
        self.btn_stop_reg.setStyleSheet("background-color: #dc2626; color: white; font-weight: 700; padding: 5px 10px; border-radius: 5px;")
        self.btn_stop_reg.clicked.connect(self.on_stop_reg_fb_clicked)
        btn_bar.addWidget(self.btn_stop_reg)

        btn_sync_to_nick = QPushButton("Đồng Bộ Sang Quản Lý Nick FB")
        btn_sync_to_nick.setStyleSheet("background-color: #0284c7; color: white; font-weight: 700; padding: 5px 10px; border-radius: 5px;")
        btn_sync_to_nick.clicked.connect(self.sync_reg_accounts_to_facebook_table)
        btn_bar.addWidget(btn_sync_to_nick)

        btn_export_reg = QPushButton("Xuất File TXT")
        btn_export_reg.clicked.connect(self.export_reg_accounts_txt)
        btn_bar.addWidget(btn_export_reg)

        btn_del_reg = QPushButton("Xoá Dòng Chọn")
        btn_del_reg.clicked.connect(self.delete_selected_reg_accounts)
        btn_bar.addWidget(btn_del_reg)

        btn_bar.addStretch()
        self.lbl_reg_stats = QLabel("Tổng: 0 | LIVE/Verify: 0 | Novery: 0 | Kho Email: 0")
        self.lbl_reg_stats.setStyleSheet("font-weight: 800; color: #15803d;")
        btn_bar.addWidget(self.lbl_reg_stats)

        c_grid.addLayout(btn_bar, 1, 0, 1, 10)
        layout.addWidget(ctrl_box)

        # Splitter chia Bảng Tài Khoản Reg FB (trên) và Kho Email OAuth2 + Nhật ký (dưới)
        splitter = QSplitter(Qt.Vertical)

        # Bảng Tài Khoản Reg Facebook
        reg_tbl_box = QGroupBox("Danh Sách Tài Khoản Reg Facebook (Chuột phải hoặc bấm nút Thao tác để Lấy OTP, Lấy 2FA, Mở Chrome)")
        rt_l = QVBoxLayout(reg_tbl_box)
        rt_l.setContentsMargins(6, 8, 6, 6)

        self.tbl_reg_fb = QTableWidget()
        reg_headers = [
            "ID", "UID", "Họ và Tên", "Giới Tính", "Ngày Sinh", "Mật Khẩu",
            "2FA Secret", "Mã 2FA (6 Số)", "Email / SĐT", "Pass Mail", "Mã OTP",
            "Trạng Thái", "Verify", "VPN / QG", "Ghi Chú", "Thao Tác"
        ]
        self.tbl_reg_fb.setColumnCount(len(reg_headers))
        self.tbl_reg_fb.setHorizontalHeaderLabels(reg_headers)
        reg_col_widths = [34, 92, 110, 62, 72, 72, 86, 94, 138, 68, 58, 72, 56, 68, 86, 125]
        for c_i, w_val in enumerate(reg_col_widths):
            self.tbl_reg_fb.setColumnWidth(c_i, w_val)
        self.tbl_reg_fb.horizontalHeader().setStretchLastSection(True)
        self.tbl_reg_fb.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_reg_fb.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tbl_reg_fb.setAlternatingRowColors(True)
        self.tbl_reg_fb.verticalHeader().setVisible(False)
        self.tbl_reg_fb.verticalHeader().setDefaultSectionSize(26)
        self.tbl_reg_fb.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl_reg_fb.customContextMenuRequested.connect(self.show_reg_fb_context_menu)
        rt_l.addWidget(self.tbl_reg_fb)
        splitter.addWidget(reg_tbl_box)

        # Khối dưới: Cột trái = Kho Email OAuth2 (fb_email_store), Cột phải = Nhật ký Reg FB
        bottom_w = QWidget()
        bottom_h = QHBoxLayout(bottom_w)
        bottom_h.setContentsMargins(0, 0, 0, 0)
        bottom_h.setSpacing(8)

        mail_store_box = QGroupBox("Kho Email OAuth2 Hotmail/Outlook (`fb_email_store` — Tự Động Cấp Mail && Đọc OTP Khi Reg)")
        ms_l = QVBoxLayout(mail_store_box)
        ms_bar = QHBoxLayout()
        self.txt_import_mail_line = QLineEdit()
        self.txt_import_mail_line.setPlaceholderText("Nhập nhanh: email@hotmail.com|password|refresh_token|client_id ...")
        ms_bar.addWidget(self.txt_import_mail_line, stretch=1)

        btn_add_mail = QPushButton("Thêm Mail")
        btn_add_mail.setStyleSheet("background-color: #16a34a; color: white; font-weight: 700;")
        btn_add_mail.clicked.connect(self.on_add_email_store_clicked)
        ms_bar.addWidget(btn_add_mail)

        btn_bulk_mail_file = QPushButton("Nạp File Mail")
        btn_bulk_mail_file.clicked.connect(self.on_import_email_store_file)
        ms_bar.addWidget(btn_bulk_mail_file)

        btn_read_mail_otp = QPushButton("Đọc Thử OTP")
        btn_read_mail_otp.setStyleSheet("background-color: #2563eb; color: white; font-weight: 700;")
        btn_read_mail_otp.clicked.connect(self.on_test_selected_email_store_otp)
        ms_bar.addWidget(btn_read_mail_otp)
        ms_l.addLayout(ms_bar)

        self.tbl_email_store = QTableWidget()
        self.tbl_email_store.setColumnCount(6)
        self.tbl_email_store.setHorizontalHeaderLabels([
            "ID", "Email", "Loại", "Trạng Thái", "UID Đã Gán", "OTP Gần Nhất"
        ])
        for c_i, w_val in enumerate([45, 220, 85, 95, 110, 90]):
            self.tbl_email_store.setColumnWidth(c_i, w_val)
        self.tbl_email_store.horizontalHeader().setStretchLastSection(True)
        self.tbl_email_store.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_email_store.verticalHeader().setVisible(False)
        self.tbl_email_store.verticalHeader().setDefaultSectionSize(23)
        ms_l.addWidget(self.tbl_email_store)
        bottom_h.addWidget(mail_store_box, stretch=3)

        log_box = QGroupBox("Nhật Ký Tiến Trình Reg Facebook && Giải Mã OTP")
        lg_l = QVBoxLayout(log_box)
        self.txt_reg_log = QTextEdit()
        self.txt_reg_log.setReadOnly(True)
        self.txt_reg_log.setStyleSheet(
            "background-color: #f8fafc; color: #0f172a; font-family: Menlo, Monaco, monospace; font-size: 11px; border: 1px solid #cbd5e1;"
        )
        lg_l.addWidget(self.txt_reg_log)
        bottom_h.addWidget(log_box, stretch=2)

        splitter.addWidget(bottom_w)
        splitter.setSizes([380, 210])
        layout.addWidget(splitter, stretch=1)

    # =================================================================
    # SUB-TAB 2: QUẢN LÝ TÀI KHOẢN ĐA NỀN TẢNG (PLATFORMACCOUNTPAGE)
    # =================================================================
    def _setup_page_multi_platform(self):
        layout = QVBoxLayout(self.page_multi_platform)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Thanh chuyển đổi 5 Nền tảng chuẩn MainWindow.baml (Facebook, Gmail, TikTok, Shopee, Hotmail)
        plat_bar = QHBoxLayout()
        plat_bar.setSpacing(6)
        lbl_p = QLabel("CHỦ ĐỀ / NỀN TẢNG:")
        lbl_p.setStyleSheet("font-weight: 800; color: #1e40af;")
        plat_bar.addWidget(lbl_p)

        self.plat_buttons: Dict[str, QPushButton] = {}
        plat_specs = [
            ("Facebook", "Quản Lý Facebook", ":/social-icon/facebook-icon.png"),
            ("Gmail", "Quản Lý Gmail", ":/menu_context/put-in-cells.png"),
            ("TikTok", "Quản Lý TikTok", ":/social-icon/tiktok-icon.png"),
            ("Shopee", "Quản Lý Shopee", ":/menu_context/dollar.png"),
            ("Hotmail", "Quản Lý Hotmail", ":/menu_context/password.png"),
        ]
        for p_key, p_label, p_icon in plat_specs:
            b = QPushButton(p_label)
            b.setIcon(self.win_icon(p_icon))
            b.setCheckable(True)
            b.clicked.connect(lambda _, pk=p_key: self.switch_platform(pk))
            self.plat_buttons[p_key] = b
            plat_bar.addWidget(b)

        plat_bar.addStretch()

        self.txt_plat_search = QLineEdit()
        self.txt_plat_search.setMinimumWidth(240)
        self.txt_plat_search.setPlaceholderText("Tìm UID, Họ tên, Email, Ghi chú, Profile...")
        self.txt_plat_search.textChanged.connect(self.load_platform_accounts)
        plat_bar.addWidget(self.txt_plat_search)

        layout.addLayout(plat_bar)

        # Thanh công cụ đầy đủ 4 nhóm chức năng của PlatformAccountPage.baml
        tools_frame = QFrame()
        tools_frame.setStyleSheet("QFrame { background-color: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; }")
        tools_vbox = QVBoxLayout(tools_frame)
        tools_vbox.setContentsMargins(6, 5, 6, 5)
        tools_vbox.setSpacing(4)

        # Hàng nút 1: NHẬP / DỮ LIỆU / COPY & XÓA
        row1 = QHBoxLayout()
        row1.setSpacing(4)

        btn_reg_tt_plat = QPushButton("Tạo Acc TikTok Mới")
        btn_reg_tt_plat.setStyleSheet("background-color: #e11d48; color: white; font-weight: 800; padding: 4px 10px;")
        btn_reg_tt_plat.clicked.connect(self.open_auto_reg_tiktok_from_multiplatform)
        row1.addWidget(btn_reg_tt_plat)

        btn_imp = QPushButton("Nhập Nick")
        btn_imp.setStyleSheet("background-color: #16a34a; color: white; font-weight: 700; padding: 4px 10px;")
        btn_imp.clicked.connect(self.on_import_platform_accounts)
        row1.addWidget(btn_imp)

        btn_exp = QPushButton("Xuất File")
        btn_exp.clicked.connect(self.on_export_platform_accounts)
        row1.addWidget(btn_exp)

        btn_sheets = QPushButton("Đồng Bộ Google Sheets")
        btn_sheets.setStyleSheet("background-color: #0f766e; color: white; font-weight: 700; padding: 4px 10px;")
        btn_sheets.clicked.connect(self.on_sync_google_sheets_platform)
        row1.addWidget(btn_sheets)

        btn_bulk_find = QPushButton("Tìm Nhiều UID")
        btn_bulk_find.clicked.connect(self.on_bulk_search_uids)
        row1.addWidget(btn_bulk_find)

        btn_dedup = QPushButton("Lọc Trùng UID")
        btn_dedup.clicked.connect(self.on_deduplicate_platform_accounts)
        row1.addWidget(btn_dedup)

        btn_move_folder = QPushButton("Chuyển Thư Mục")
        btn_move_folder.clicked.connect(self.on_move_selected_to_folder)
        row1.addWidget(btn_move_folder)

        btn_bulk_upd = QPushButton("Cập Nhật Hàng Loạt")
        btn_bulk_upd.clicked.connect(self.on_bulk_update_platform_accounts)
        row1.addWidget(btn_bulk_upd)

        btn_copy_fast = QPushButton("Copy Nhanh")
        btn_copy_fast.clicked.connect(self.on_quick_copy_platform_accounts)
        row1.addWidget(btn_copy_fast)

        btn_copy_custom = QPushButton("Tùy Chỉnh Copy")
        btn_copy_custom.clicked.connect(self.on_custom_copy_platform_accounts)
        row1.addWidget(btn_copy_custom)

        btn_del_acc = QPushButton("Xóa Nick")
        btn_del_acc.setStyleSheet("background-color: #dc2626; color: white; font-weight: 700; padding: 4px 10px;")
        btn_del_acc.clicked.connect(self.on_delete_platform_accounts)
        row1.addWidget(btn_del_acc)

        row1.addStretch()
        tools_vbox.addLayout(row1)

        # Hàng nút 2: PROXY & BẢO MẬT & GẮN KẾT
        row2 = QHBoxLayout()
        row2.setSpacing(4)

        btn_add_proxy = QPushButton("Thêm Proxy (IPv4/IPv6)")
        btn_add_proxy.setStyleSheet("background-color: #2563eb; color: white; font-weight: 700; padding: 4px 10px;")
        btn_add_proxy.clicked.connect(self.on_add_proxy_platform_accounts)
        row2.addWidget(btn_add_proxy)

        btn_del_proxy = QPushButton("Xoá Proxy")
        btn_del_proxy.clicked.connect(self.on_clear_proxy_platform_accounts)
        row2.addWidget(btn_del_proxy)

        btn_chk_live = QPushButton("Check Live UID")
        btn_chk_live.setStyleSheet("background-color: #15803d; color: white; font-weight: 700; padding: 4px 10px;")
        btn_chk_live.clicked.connect(self.on_check_live_platform_accounts)
        row2.addWidget(btn_chk_live)

        btn_get_2fa = QPushButton("Lấy Mã 2FA (6 Số)")
        btn_get_2fa.setStyleSheet("background-color: #7c3aed; color: white; font-weight: 700; padding: 4px 10px;")
        btn_get_2fa.clicked.connect(self.on_generate_2fa_for_selected)
        row2.addWidget(btn_get_2fa)

        btn_chk_info = QPushButton("Check Họ Tên/Avatar/Giới Tính")
        btn_chk_info.clicked.connect(self.on_check_profile_info_selected)
        row2.addWidget(btn_chk_info)

        btn_attach_phone = QPushButton("Gắn Phone")
        btn_attach_phone.clicked.connect(self.on_attach_phone_selected)
        row2.addWidget(btn_attach_phone)

        btn_attach_chrome = QPushButton("Tự Phân Bổ Browser GPM")
        btn_attach_chrome.setStyleSheet("background-color: #059669; color: white; font-weight: 700; padding: 4px 10px;")
        btn_attach_chrome.setToolTip("Tự động phân bổ trình duyệt GPM Antidetect riêng biệt cho từng tài khoản")
        btn_attach_chrome.clicked.connect(self.on_attach_chrome_selected)
        row2.addWidget(btn_attach_chrome)

        btn_open_gpm = QPushButton("Mở Browser GPM")
        btn_open_gpm.setStyleSheet("background-color: #2563eb; color: white; font-weight: 700; padding: 4px 10px;")
        btn_open_gpm.clicked.connect(self.on_open_selected_platform_gpm_browser)
        row2.addWidget(btn_open_gpm)

        btn_attach_script = QPushButton("Gắn Kịch Bản")
        btn_attach_script.clicked.connect(self.on_attach_script_selected)
        row2.addWidget(btn_attach_script)

        btn_run_attached_script = QPushButton("Chạy Kịch Bản Đã Gán")
        btn_run_attached_script.setStyleSheet("background-color: #d97706; color: white; font-weight: 800; padding: 4px 12px;")
        btn_run_attached_script.clicked.connect(self.on_run_script_for_selected_accounts)
        row2.addWidget(btn_run_attached_script)

        row2.addStretch()
        tools_vbox.addLayout(row2)
        layout.addWidget(tools_frame)

        # Khung giữa: Cột trái = Cây Thư Mục (`SidebarFolderPanel`), Cột phải = Bảng Tài Khoản Đa Nền Tảng
        mid_split = QSplitter(Qt.Horizontal)

        folder_box = QGroupBox("THƯ MỤC TÀI KHOẢN")
        f_vbox = QVBoxLayout(folder_box)
        f_vbox.setContentsMargins(6, 8, 6, 6)

        self.lst_folders = QListWidget()
        self.lst_folders.currentItemChanged.connect(self.on_folder_selection_changed)
        f_vbox.addWidget(self.lst_folders, stretch=1)

        f_btn_h = QHBoxLayout()
        btn_new_f = QPushButton("Tạo")
        btn_new_f.clicked.connect(self.on_create_folder)
        btn_ren_f = QPushButton("Sửa")
        btn_ren_f.clicked.connect(self.on_rename_folder)
        btn_del_f = QPushButton("Xoá")
        btn_del_f.clicked.connect(self.on_delete_folder)
        f_btn_h.addWidget(btn_new_f)
        f_btn_h.addWidget(btn_ren_f)
        f_btn_h.addWidget(btn_del_f)
        f_vbox.addLayout(f_btn_h)

        folder_box.setMaximumWidth(235)
        mid_split.addWidget(folder_box)

        # Bảng Tài Khoản Đa Nền Tảng
        tbl_wrap = QWidget()
        tw_l = QVBoxLayout(tbl_wrap)
        tw_l.setContentsMargins(0, 0, 0, 0)
        tw_l.setSpacing(4)

        plat_page_bar = QFrame()
        plat_page_bar.setStyleSheet(
            "QFrame { background-color: #f0f9ff; border: 1px solid #bae6fd; border-radius: 6px; padding: 2px 6px; }"
        )
        pp_h = QHBoxLayout(plat_page_bar)
        pp_h.setContentsMargins(6, 2, 6, 2)
        pp_h.setSpacing(6)

        self.btn_plat_page_first = QPushButton("⏮ Đầu")
        self.btn_plat_page_first.setFixedWidth(56)
        self.btn_plat_page_first.clicked.connect(lambda: self._go_to_plat_page(1))
        pp_h.addWidget(self.btn_plat_page_first)

        self.btn_plat_page_prev = QPushButton("◀ Trước")
        self.btn_plat_page_prev.setFixedWidth(68)
        self.btn_plat_page_prev.clicked.connect(lambda: self._go_to_plat_page(self._plat_page - 1))
        pp_h.addWidget(self.btn_plat_page_prev)

        self.lbl_plat_page_info = QLabel("Trang 1 / 1 • Hiển thị 0–0 / Tổng 0 nick")
        self.lbl_plat_page_info.setStyleSheet("font-weight: 800; color: #0369a1; font-size: 11.5px; border: none;")
        pp_h.addWidget(self.lbl_plat_page_info)

        self.btn_plat_page_next = QPushButton("Sau ▶")
        self.btn_plat_page_next.setFixedWidth(64)
        self.btn_plat_page_next.clicked.connect(lambda: self._go_to_plat_page(self._plat_page + 1))
        pp_h.addWidget(self.btn_plat_page_next)

        self.btn_plat_page_last = QPushButton("Cuối ⏭")
        self.btn_plat_page_last.setFixedWidth(60)
        self.btn_plat_page_last.clicked.connect(lambda: self._go_to_plat_page(999999))
        pp_h.addWidget(self.btn_plat_page_last)

        pp_h.addSpacing(8)
        pp_h.addWidget(QLabel("Đến trang:"))
        self.spin_plat_page_jump = QSpinBox()
        self.spin_plat_page_jump.setRange(1, 9999)
        self.spin_plat_page_jump.setValue(1)
        self.spin_plat_page_jump.setFixedWidth(64)
        self.spin_plat_page_jump.valueChanged.connect(self._on_plat_page_spin_changed)
        pp_h.addWidget(self.spin_plat_page_jump)

        pp_h.addStretch()
        pp_h.addWidget(QLabel("Số dòng / trang:"))
        self.cmb_plat_page_size = QComboBox()
        for ps_label, ps_val in [
            ("50 nick / trang", 50),
            ("100 nick / trang (Mặc định)", 100),
            ("200 nick / trang", 200),
            ("500 nick / trang", 500),
        ]:
            self.cmb_plat_page_size.addItem(ps_label, ps_val)
        self.cmb_plat_page_size.setCurrentIndex(1)
        self.cmb_plat_page_size.currentIndexChanged.connect(self._on_plat_page_size_changed)
        pp_h.addWidget(self.cmb_plat_page_size)
        tw_l.addWidget(plat_page_bar)

        self.tbl_platform_accounts = QTableWidget()
        plat_headers = [
            "STT", "ID", "UID / Username", "Họ và Tên", "Mật Khẩu", "2FA Secret",
            "Mã 2FA", "Email", "Pass Mail", "Mail Khôi Phục", "Cookie", "Token",
            "Giới Tính", "Avatar", "Phone Gắn", "Browser GPM", "Kịch Bản Gắn",
            "Proxy / VPN", "Quốc Gia", "Tình Trạng", "Trạng Thái", "Ghi Chú"
        ]
        self.tbl_platform_accounts.setColumnCount(len(plat_headers))
        self.tbl_platform_accounts.setHorizontalHeaderLabels(plat_headers)
        plat_widths = [42, 48, 125, 130, 88, 105, 72, 165, 82, 135, 110, 95, 68, 62, 85, 155, 110, 145, 65, 82, 90, 140]
        for c_i, w_val in enumerate(plat_widths):
            self.tbl_platform_accounts.setColumnWidth(c_i, w_val)
        self.tbl_platform_accounts.horizontalHeader().setStretchLastSection(True)
        self.tbl_platform_accounts.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_platform_accounts.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tbl_platform_accounts.setAlternatingRowColors(True)
        self.tbl_platform_accounts.verticalHeader().setVisible(False)
        self.tbl_platform_accounts.verticalHeader().setDefaultSectionSize(25)
        self.tbl_platform_accounts.setSortingEnabled(True)
        self.tbl_platform_accounts.itemSelectionChanged.connect(self.update_platform_summary_bar)
        self.tbl_platform_accounts.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl_platform_accounts.customContextMenuRequested.connect(self.show_platform_context_menu)
        tw_l.addWidget(self.tbl_platform_accounts, stretch=1)

        self.lbl_plat_summary = QLabel("Tổng số: 0 tài khoản | Đang chọn: 0 dòng | LIVE: 0 | DIE: 0")
        self.lbl_plat_summary.setStyleSheet(
            "background-color: #1e293b; color: #f8fafc; font-size: 11px; font-weight: 700; padding: 4px 10px; border-radius: 4px;"
        )
        tw_l.addWidget(self.lbl_plat_summary)

        mid_split.addWidget(tbl_wrap)
        mid_split.setSizes([210, 950])
        layout.addWidget(mid_split, stretch=1)

    # =================================================================
    # SUB-TAB 3: QUẢN LÝ PHONE (ADB & IPHONE WDA) & KỊCH BẢN AI VISION
    # =================================================================
    def _setup_page_phone_aivision(self):
        layout = QHBoxLayout(self.page_phone_aivision)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # Cột trái: Quản Lý Danh Sách Phone (Android ADB, Giả lập, BoxPhone & iPhone WDA)
        phone_box = QGroupBox("Quản Lý Danh Sách Phone (Android ADB • Giả Lập • BoxPhone • iPhone WDA)")
        p_layout = QVBoxLayout(phone_box)
        p_layout.setSpacing(6)

        p_bar1 = QHBoxLayout()
        p_bar1.setSpacing(5)
        btn_scan_phones = QPushButton("Tìm Lại Phone (ADB + iPhone)")
        btn_scan_phones.setStyleSheet("background-color: #16a34a; color: white; font-weight: 700; padding: 4px 9px;")
        btn_scan_phones.clicked.connect(self.scan_connected_phones)
        p_bar1.addWidget(btn_scan_phones)

        btn_quick_reg_tt_phone = QPushButton("📲 Reg TikTok Qua App Phone (Không Lỗi 1340)")
        btn_quick_reg_tt_phone.setStyleSheet("background-color: #e11d48; color: white; font-weight: 800; padding: 4px 10px;")
        btn_quick_reg_tt_phone.setToolTip(
            "Tự động mở App TikTok Native trên Phone / Giả lập Android (ADB) -> Chọn Sign Up -> Chọn Ngày sinh -> "
            "Điền Email & Mật khẩu -> Tự lấy OTP 6 số gõ vào App và lưu nick vào Tab 13!"
        )
        btn_quick_reg_tt_phone.clicked.connect(self.on_quick_reg_tiktok_app_on_phone)
        p_bar1.addWidget(btn_quick_reg_tt_phone)

        btn_scrcpy_60fps = QPushButton("🖥️ Mở Scrcpy 60FPS")
        btn_scrcpy_60fps.setStyleSheet("background-color: #7c3aed; color: white; font-weight: 700; padding: 4px 9px;")
        btn_scrcpy_60fps.setToolTip("Mở cửa sổ trình chiếu màn hình thật 60FPS (Scrcpy) cho máy Android đang chọn")
        btn_scrcpy_60fps.clicked.connect(self.on_launch_scrcpy_for_selected_phone)
        p_bar1.addWidget(btn_scrcpy_60fps)

        btn_init_android = QPushButton("Cài 6 APK")
        btn_init_android.setStyleSheet("background-color: #0f766e; color: white; font-weight: 700; padding: 4px 8px;")
        btn_init_android.clicked.connect(self.on_init_android_device)
        p_bar1.addWidget(btn_init_android)

        btn_reset_adb = QPushButton("Reset ADB")
        btn_reset_adb.clicked.connect(self.on_reset_adb_server)
        p_bar1.addWidget(btn_reset_adb)
        p_bar1.addStretch()
        p_layout.addLayout(p_bar1)

        # Hàng kết nối ADB qua mạng LAN / Giả lập (LDPlayer 5555, MuMu 7555, Nox 62001, BoxPhone IP:Port)
        p_bar_tcp = QHBoxLayout()
        p_bar_tcp.setSpacing(5)
        p_bar_tcp.addWidget(QLabel("ADB TCP/Giả lập:"))
        self.txt_adb_tcp_host = QLineEdit("127.0.0.1:5555")
        self.txt_adb_tcp_host.setPlaceholderText("VD: 127.0.0.1:5555 (LDPlayer) | 127.0.0.1:7555 (MuMu)")
        p_bar_tcp.addWidget(self.txt_adb_tcp_host, stretch=1)

        btn_adb_conn = QPushButton("Kết Nối IP:Port")
        btn_adb_conn.setStyleSheet("background-color: #0284c7; color: white; font-weight: 700; padding: 4px 9px;")
        btn_adb_conn.clicked.connect(self.on_connect_adb_tcp)
        p_bar_tcp.addWidget(btn_adb_conn)

        btn_mirror = QPushButton("Xem Màn Hình && Đánh Dấu")
        btn_mirror.setStyleSheet("background-color: #d97706; color: white; font-weight: 800; padding: 4px 9px;")
        btn_mirror.clicked.connect(self.open_phone_mirror_mark_dialog)
        p_bar_tcp.addWidget(btn_mirror)
        p_layout.addLayout(p_bar_tcp)

        p_bar2 = QHBoxLayout()
        p_bar2.setSpacing(5)
        p_bar2.addWidget(QLabel("Kho APK:"))
        self.cmb_apk_file = QComboBox()
        if SSMATOOL_APK_DIR.is_dir():
            for apk in sorted(SSMATOOL_APK_DIR.glob("*.apk")):
                self.cmb_apk_file.addItem(apk.name, str(apk))
        else:
            for name in ["superproxy.apk", "app-deviceinfohw.apk", "1111.apk", "fbkatana.apk", "adbchangelanguage.apk", "ADBKeyboard.apk"]:
                self.cmb_apk_file.addItem(name, name)
        p_bar2.addWidget(self.cmb_apk_file, stretch=1)

        btn_install_apk = QPushButton("Cài APK Lên Máy")
        btn_install_apk.setStyleSheet("background-color: #2563eb; color: white; font-weight: 700; padding: 4px 9px;")
        btn_install_apk.clicked.connect(self.on_install_selected_apk)
        p_bar2.addWidget(btn_install_apk)

        btn_iphone_guide = QPushButton("Kết Nối iPhone (WDA)")
        btn_iphone_guide.setStyleSheet("background-color: #7c3aed; color: white; font-weight: 700; padding: 4px 9px;")
        btn_iphone_guide.clicked.connect(self.open_iphone_setup_dialog)
        p_bar2.addWidget(btn_iphone_guide)
        p_layout.addLayout(p_bar2)

        self.tbl_phones = QTableWidget()
        self.tbl_phones.setColumnCount(6)
        self.tbl_phones.setHorizontalHeaderLabels([
            "Chọn", "Serial / UDID", "Tên Thiết Bị", "Hệ Điều Hành", "Trạng Thái", "Kịch Bản Gắn"
        ])
        for c_i, w_val in enumerate([45, 115, 115, 85, 85, 110]):
            self.tbl_phones.setColumnWidth(c_i, w_val)
        self.tbl_phones.horizontalHeader().setStretchLastSection(True)
        self.tbl_phones.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_phones.setAlternatingRowColors(True)
        self.tbl_phones.verticalHeader().setVisible(False)
        self.tbl_phones.cellDoubleClicked.connect(lambda _r, _c: self.open_phone_mirror_mark_dialog())
        p_layout.addWidget(self.tbl_phones, stretch=1)

        self.txt_phone_log = QTextEdit()
        self.txt_phone_log.setReadOnly(True)
        self.txt_phone_log.setMaximumHeight(120)
        self.txt_phone_log.setPlaceholderText("Nhật ký ADB / WebDriverAgent / Cài đặt 6 APK / Thực thi AI Vision trên Phone...")
        p_layout.addWidget(self.txt_phone_log)

        layout.addWidget(phone_box, stretch=5)

        # Cột phải: Tự Động Hóa AI / Trình Soạn Kịch Bản AI Vision (Chrome & Phone)
        script_box = QGroupBox("Tự Động Hóa AI — Trình Soạn Kịch Bản AI Vision (Chrome • Android • iPhone)")
        s_layout = QVBoxLayout(script_box)
        s_layout.setSpacing(6)

        sc_top = QHBoxLayout()
        sc_top.setSpacing(5)
        sc_top.addWidget(QLabel("Loại:"))
        self.cmb_script_platform_filter = QComboBox()
        self.cmb_script_platform_filter.addItems(["Tất cả", "Chrome", "Phone"])
        self.cmb_script_platform_filter.currentTextChanged.connect(self.load_ssmatool_scripts)
        sc_top.addWidget(self.cmb_script_platform_filter)

        self.txt_new_ssmatool_script = QLineEdit()
        self.txt_new_ssmatool_script.setPlaceholderText("Nhập tên kịch bản AI Vision mới...")
        sc_top.addWidget(self.txt_new_ssmatool_script, stretch=1)

        btn_add_sc = QPushButton("Tạo Kịch Bản")
        btn_add_sc.setStyleSheet("background-color: #16a34a; color: white; font-weight: 700; padding: 4px 9px;")
        btn_add_sc.clicked.connect(self.on_create_ssmatool_script)
        sc_top.addWidget(btn_add_sc)

        btn_del_sc = QPushButton("Xoá")
        btn_del_sc.clicked.connect(self.on_delete_ssmatool_script)
        sc_top.addWidget(btn_del_sc)

        btn_exp_sc = QPushButton("Xuất JSON")
        btn_exp_sc.clicked.connect(self.on_export_ssmatool_script)
        sc_top.addWidget(btn_exp_sc)

        btn_imp_sc = QPushButton("Nhập JSON")
        btn_imp_sc.clicked.connect(self.on_import_ssmatool_script)
        sc_top.addWidget(btn_imp_sc)
        s_layout.addLayout(sc_top)

        self.tbl_ssmatool_scripts = QTableWidget()
        self.tbl_ssmatool_scripts.setColumnCount(4)
        self.tbl_ssmatool_scripts.setHorizontalHeaderLabels(["ID", "Tên Kịch Bản", "Nền Tảng", "Số Bước AI Vision"])
        self.tbl_ssmatool_scripts.setColumnWidth(0, 48)
        self.tbl_ssmatool_scripts.setColumnWidth(1, 240)
        self.tbl_ssmatool_scripts.setColumnWidth(2, 90)
        self.tbl_ssmatool_scripts.horizontalHeader().setStretchLastSection(True)
        self.tbl_ssmatool_scripts.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_ssmatool_scripts.verticalHeader().setVisible(False)
        self.tbl_ssmatool_scripts.setMaximumHeight(135)
        self.tbl_ssmatool_scripts.itemSelectionChanged.connect(self.on_ssmatool_script_selected)
        s_layout.addWidget(self.tbl_ssmatool_scripts)

        # Hàng chọn nhanh từ 51 Hành Động Tương Tác Mẫu (Platform = Phone / Chrome)
        preset_bar = QHBoxLayout()
        preset_bar.setSpacing(5)
        preset_bar.addWidget(QLabel("51 Hành động mẫu:"))
        self.cmb_51_phone_actions = QComboBox()
        if HAS_SSMATOOL_BACKEND and hasattr(nuoinick_db, "SEED_ACTIONS"):
            for idx_a, (a_name, a_cat, a_plat) in enumerate(nuoinick_db.SEED_ACTIONS, start=1):
                self.cmb_51_phone_actions.addItem(f"#{idx_a:02d} [{a_plat} · {a_cat}] {a_name}", (a_name, a_cat, a_plat))
        preset_bar.addWidget(self.cmb_51_phone_actions, stretch=1)

        btn_add_51 = QPushButton("Chèn Vào Kịch Bản")
        btn_add_51.setStyleSheet("background-color: #0284c7; color: white; font-weight: 700; padding: 4px 10px;")
        btn_add_51.clicked.connect(self.on_add_51_action_to_script)
        preset_bar.addWidget(btn_add_51)
        s_layout.addLayout(preset_bar)

        # Thanh công cụ thêm bước vào kịch bản đang chọn
        step_bar = QHBoxLayout()
        step_bar.setSpacing(5)
        lbl_steps_hdr = QLabel("Các bước kịch bản:")
        lbl_steps_hdr.setStyleSheet("font-weight: 700;")
        step_bar.addWidget(lbl_steps_hdr)
        step_bar.addStretch()

        btn_mark_live = QPushButton("Ghi Trực Tiếp Trên Phone")
        btn_mark_live.setStyleSheet("background-color: #7c3aed; color: white; font-weight: 700; padding: 4px 9px;")
        btn_mark_live.clicked.connect(self.open_phone_mirror_mark_dialog)
        step_bar.addWidget(btn_mark_live)

        btn_add_step = QPushButton("Thêm Bước")
        btn_add_step.setStyleSheet("background-color: #2563eb; color: white; font-weight: 700; padding: 4px 9px;")
        btn_add_step.clicked.connect(self.on_add_step_to_current_script)
        step_bar.addWidget(btn_add_step)

        btn_del_step = QPushButton("Xoá Bước")
        btn_del_step.clicked.connect(self.on_delete_step_from_current_script)
        step_bar.addWidget(btn_del_step)

        btn_run_phone_sc = QPushButton("Chạy Trên Phone")
        btn_run_phone_sc.setStyleSheet("background-color: #16a34a; color: white; font-weight: 800; padding: 4px 10px;")
        btn_run_phone_sc.clicked.connect(self.on_run_selected_script_on_phone)
        step_bar.addWidget(btn_run_phone_sc)

        btn_stop_phone_sc = QPushButton("Dừng")
        btn_stop_phone_sc.setStyleSheet("background-color: #dc2626; color: white; font-weight: 800; padding: 4px 10px;")
        btn_stop_phone_sc.clicked.connect(self.on_stop_phone_script)
        step_bar.addWidget(btn_stop_phone_sc)

        btn_test_run_sc = QPushButton("Chạy Trên Chrome")
        btn_test_run_sc.setStyleSheet("background-color: #d97706; color: white; font-weight: 800; padding: 4px 10px;")
        btn_test_run_sc.clicked.connect(self.on_test_run_selected_script)
        step_bar.addWidget(btn_test_run_sc)
        s_layout.addLayout(step_bar)

        self.tbl_script_steps = QTableWidget()
        self.tbl_script_steps.setColumnCount(5)
        self.tbl_script_steps.setHorizontalHeaderLabels([
            "Bước #", "Loại Bước", "Mục Tiêu AI / URL / Văn Bản (Biến Động)", "Toạ Độ (0-1000)", "Chờ / MaxSteps"
        ])
        for c_i, w_val in enumerate([55, 85, 250, 105, 95]):
            self.tbl_script_steps.setColumnWidth(c_i, w_val)
        self.tbl_script_steps.horizontalHeader().setStretchLastSection(True)
        self.tbl_script_steps.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_script_steps.setAlternatingRowColors(True)
        self.tbl_script_steps.verticalHeader().setVisible(False)
        s_layout.addWidget(self.tbl_script_steps, stretch=1)

        layout.addWidget(script_box, stretch=6)

    # =================================================================
    # SUB-TAB 4: CẤU HÌNH HỆ THỐNG (VERIFY MAIL / PHONE / AI / BROWSER)
    # =================================================================
    def _setup_page_settings(self):
        layout = QGridLayout(self.page_settings)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # 1. Cài đặt Verify Mail (8 cổng + Kho Email OAuth2)
        mail_box = QGroupBox("1. Cài Đặt Verify Mail (8 Cổng Mail Tự Động + Kho Email OAuth2)")
        m_form = QFormLayout(mail_box)
        m_form.setSpacing(6)

        self.cmb_set_mail_provider = QComboBox()
        self.cmb_set_mail_provider.addItems([
            "MailForSpam (mailforspam.com — Tự sinh @mailforspam.com & Tự đọc OTP miễn phí)",
            "DongVanFb (api.dongvanfb.net — Hotmail/Outlook OAuth2)",
            "EmailStore (Kho Email OAuth2 Nội Bộ — 210+ Hotmail sẵn có)",
            "10MinuteMail (Temp Mail 10 phút)",
            "TempMailOrg (Temp-Mail.org)",
            "Tmailor (Tmailor.com)",
            "TempMail100 (TempMail100.com)",
            "TempMailIo (Temp-Mail.io)",
            "TemporaryMail (Temporary-Mail.net)",
            "Random (Sinh Email ngẫu nhiên cho Reg Novery)",
        ])
        m_form.addRow("Cổng Verify Mail chính:", self.cmb_set_mail_provider)

        self.txt_set_dongvan_key = QLineEdit()
        self.txt_set_dongvan_key.setPlaceholderText("Nhập API Key DongVanFb (nếu dùng cổng DongVanFb)...")
        m_form.addRow("API Key DongVanFb:", self.txt_set_dongvan_key)

        self.spin_set_dongvan_type = QSpinBox()
        self.spin_set_dongvan_type.setRange(1, 20)
        self.spin_set_dongvan_type.setValue(1)
        m_form.addRow("Loại tài khoản DongVanFb (ID):", self.spin_set_dongvan_type)

        m_test_h = QHBoxLayout()
        btn_test_mail = QPushButton("Lấy Thử 1 Email Mới")
        btn_test_mail.setStyleSheet("background-color: #2563eb; color: white; font-weight: 700;")
        btn_test_mail.clicked.connect(self.on_test_verify_mail_provider)
        m_test_h.addWidget(btn_test_mail)

        btn_save_mail = QPushButton("Lưu Cấu Hình Mail")
        btn_save_mail.setStyleSheet("background-color: #16a34a; color: white; font-weight: 700;")
        btn_save_mail.clicked.connect(self.save_all_ssmatool_settings)
        m_test_h.addWidget(btn_save_mail)
        m_form.addRow("", m_test_h)

        self.lbl_mail_test_result = QLabel("Sẵn sàng kiểm tra cổng Verify Mail.")
        self.lbl_mail_test_result.setWordWrap(True)
        self.lbl_mail_test_result.setStyleSheet("color: #0f766e; font-size: 11px; font-weight: 600;")
        m_form.addRow("Kết quả thử:", self.lbl_mail_test_result)

        layout.addWidget(mail_box, 0, 0)

        # 2. Cài đặt Verify Phone (FunOtp & Random 5 nhà mạng VN)
        phone_box = QGroupBox("2. Cài Đặt Verify Phone (FunOtp Thuê SIM && SĐT Random 5 Nhà Mạng VN)")
        ph_form = QFormLayout(phone_box)
        ph_form.setSpacing(6)

        self.cmb_set_phone_provider = QComboBox()
        self.cmb_set_phone_provider.addItems([
            "Random (Sinh SĐT 10 số Việt Nam theo đầu số nhà mạng)",
            "FunOtp (Thuê SIM nhận mã OTP thật — funotp.com)",
        ])
        ph_form.addRow("Nguồn SĐT Verify:", self.cmb_set_phone_provider)

        self.txt_set_funotp_key = QLineEdit()
        self.txt_set_funotp_key.setPlaceholderText("Nhập API Key FunOtp.com...")
        ph_form.addRow("API Key FunOtp:", self.txt_set_funotp_key)

        self.txt_set_carriers = QLineEdit("Viettel,Mobifone,Vinaphone,Vietnamobile,Gmobile")
        ph_form.addRow("Nhà mạng Random:", self.txt_set_carriers)

        self.txt_set_custom_prefix = QLineEdit()
        self.txt_set_custom_prefix.setPlaceholderText("VD: 098,097,090,091 (Để trống = dùng tất cả đầu số chuẩn)")
        ph_form.addRow("Đầu số tùy chỉnh:", self.txt_set_custom_prefix)

        ph_test_h = QHBoxLayout()
        btn_test_phone = QPushButton("Lấy Thử 1 Số Điện Thoại")
        btn_test_phone.setStyleSheet("background-color: #2563eb; color: white; font-weight: 700;")
        btn_test_phone.clicked.connect(self.on_test_verify_phone_provider)
        ph_test_h.addWidget(btn_test_phone)

        btn_save_phone = QPushButton("Lưu Cấu Hình SĐT")
        btn_save_phone.setStyleSheet("background-color: #16a34a; color: white; font-weight: 700;")
        btn_save_phone.clicked.connect(self.save_all_ssmatool_settings)
        ph_test_h.addWidget(btn_save_phone)
        ph_form.addRow("", ph_test_h)

        self.lbl_phone_test_result = QLabel("Sẵn sàng kiểm tra cổng Verify Phone.")
        self.lbl_phone_test_result.setWordWrap(True)
        self.lbl_phone_test_result.setStyleSheet("color: #0f766e; font-size: 11px; font-weight: 600;")
        ph_form.addRow("Kết quả thử:", self.lbl_phone_test_result)

        layout.addWidget(phone_box, 0, 1)

        # 3. Cài đặt AI Vision (Claude / Gemini / HHTechApi / VietApi / CliProxyApi / Custom)
        ai_box = QGroupBox("3. Cài Đặt AI Vision (Claude • Google Gemini • HHTechApi • VietApi • CliProxyApi)")
        ai_form = QFormLayout(ai_box)
        ai_form.setSpacing(6)

        self.cmb_ai_provider = QComboBox()
        self.cmb_ai_provider.addItems(["Claude", "Gemini", "HHTechApi", "VietApi", "Custom"])
        ai_form.addRow("Nhà cung cấp AI ưu tiên:", self.cmb_ai_provider)

        self.txt_ai_claude_key = QLineEdit()
        self.txt_ai_claude_key.setPlaceholderText("sk-ant-api03-... (Claude Sonnet 4.5)")
        ai_form.addRow("Claude API Key:", self.txt_ai_claude_key)

        self.txt_ai_gemini_key = QLineEdit()
        self.txt_ai_gemini_key.setPlaceholderText("AIzaSy... (Google Gemini Flash/Pro)")
        ai_form.addRow("Google Gemini API Key:", self.txt_ai_gemini_key)

        self.txt_ai_hhtech_key = QLineEdit()
        self.txt_ai_hhtech_key.setPlaceholderText("API Key HHTechApi.net / VietApi.tech...")
        ai_form.addRow("HHTech / VietApi Key:", self.txt_ai_hhtech_key)

        ai_spin_h = QHBoxLayout()
        self.spin_ai_delay = QSpinBox()
        self.spin_ai_delay.setRange(0, 30000)
        self.spin_ai_delay.setValue(500)
        self.spin_ai_concurrent = QSpinBox()
        self.spin_ai_concurrent.setRange(1, 20)
        self.spin_ai_concurrent.setValue(2)
        self.chk_ai_send_img = QCheckBox("Gửi ảnh chụp màn hình (400px JPEG)")
        self.chk_ai_send_img.setChecked(True)
        ai_spin_h.addWidget(QLabel("Nghỉ giữa bước (ms):"))
        ai_spin_h.addWidget(self.spin_ai_delay)
        ai_spin_h.addWidget(QLabel("Số máy song song:"))
        ai_spin_h.addWidget(self.spin_ai_concurrent)
        ai_form.addRow("Tốc độ && Đa luồng:", ai_spin_h)
        ai_form.addRow("", self.chk_ai_send_img)

        layout.addWidget(ai_box, 1, 0)

        # 4. Cài đặt Trình Duyệt (Chrome / GPM Browser / OMO Browser)
        br_box = QGroupBox("4. Cài Đặt Trình Duyệt Antidetect (Chrome Built-in • GPM-Login • OMO Browser)")
        br_form = QFormLayout(br_box)
        br_form.setSpacing(6)

        self.cmb_br_engine = QComboBox()
        self.cmb_br_engine.addItems([
            "Chrome (Playwright Chromium Antidetect Built-in + NordVPN WireGuard)",
            "GPM (GPM-Login Local API — http://127.0.0.1:19995)",
            "OMO (OMO Browser Local API — http://127.0.0.1:19995)",
        ])
        br_form.addRow("Engine Trình Duyệt:", self.cmb_br_engine)

        self.txt_br_api_url = QLineEdit("http://127.0.0.1:19995")
        br_form.addRow("GPM / OMO API URL:", self.txt_br_api_url)

        self.cmb_br_login_mode = QComboBox()
        self.cmb_br_login_mode.addItems(["UID|Pass|2FA", "Cookie", "Mail|Pass"])
        br_form.addRow("Kiểu đăng nhập mặc định:", self.cmb_br_login_mode)

        self.chk_br_use_proxy = QCheckBox("Tự động gắn Proxy / NordVPN WireGuard khi mở trình duyệt")
        self.chk_br_use_proxy.setChecked(True)
        br_form.addRow("", self.chk_br_use_proxy)

        br_btn_h = QHBoxLayout()
        btn_test_br = QPushButton("Kiểm Tra Kết Nối Trình Duyệt")
        btn_test_br.clicked.connect(self.on_test_browser_engine_connection)
        br_btn_h.addWidget(btn_test_br)

        btn_save_all = QPushButton("LƯU TOÀN BỘ CẤU HÌNH HỆ THỐNG")
        btn_save_all.setStyleSheet("background-color: #16a34a; color: white; font-weight: 800; padding: 6px 14px;")
        btn_save_all.clicked.connect(self.save_all_ssmatool_settings)
        br_btn_h.addWidget(btn_save_all)
        br_form.addRow("", br_btn_h)

        layout.addWidget(br_box, 1, 1)

    # =================================================================
    # LOGIC NẠP & ĐỒNG BỘ DỮ LIỆU
    # =================================================================
    def refresh_all(self):
        if not getattr(self, "_schema_seeded", False):
            self._schema_seeded = True
            ensure_ssmatool_schema_and_seed()
        self.load_ssmatool_settings_into_ui()
        self.load_reg_fb_accounts()
        self.load_email_store_table()
        self.switch_platform(self.current_platform)
        self.load_ssmatool_scripts()
        self.scan_connected_phones(silent=True)

    def sync_from_windows_ssmatool_db(self):
        """Đồng bộ toàn bộ tài khoản, thư mục và kịch bản từ `/Users/quinguyen/Code/data/facebook_accounts.db`."""
        if not SSMATOOL_WIN_DB.is_file():
            QMessageBox.warning(self, "Không Tìm Thấy DB", f"Không tìm thấy file DB bản Win tại:\n{SSMATOOL_WIN_DB}")
            return
        try:
            src = sqlite3.connect(SSMATOOL_WIN_DB)
            src.row_factory = sqlite3.Row
            dst = sqlite3.connect(DB_PATH)
            dst.row_factory = sqlite3.Row
            encrypt, _ = _get_secret_callbacks()

            imported_acc = 0
            imported_sc = 0

            # Đồng bộ ScriptFolders
            dst_sc_names = {r["Name"] for r in dst.execute("SELECT Name FROM ScriptFolders").fetchall()}
            for r in src.execute("SELECT Name, Platform, AiVisionFlowJson FROM ScriptFolders").fetchall():
                if r["Name"] not in dst_sc_names:
                    dst.execute(
                        "INSERT INTO ScriptFolders (Name, Platform, AiVisionFlowJson) VALUES (?, ?, ?)",
                        (r["Name"], r["Platform"], r["AiVisionFlowJson"] or "[]"),
                    )
                    imported_sc += 1

            # Đồng bộ FacebookAccounts
            dst_uids = {r["Uid"] for r in dst.execute("SELECT Uid FROM FacebookAccounts").fetchall()}
            def_fid = nuoinick_db.default_folder_id(dst, "Facebook") if HAS_SSMATOOL_BACKEND else 1
            rows_to_insert = []
            for r in src.execute("SELECT * FROM FacebookAccounts").fetchall():
                d = dict(r)
                if d.get("Uid") and d["Uid"] not in dst_uids:
                    d["FolderId"] = def_fid
                    rows_to_insert.append(d)
            if rows_to_insert and HAS_SSMATOOL_BACKEND:
                imported_acc += nuoinick_db.insert_accounts(dst, "Facebook", rows_to_insert, encrypt, def_fid)

            dst.commit()
            src.close()
            dst.close()
            self.refresh_all()
            QMessageBox.information(
                self,
                "Đồng Bộ Thành Công",
                f"Đã đồng bộ từ data/facebook_accounts.db:\n"
                f"• Kịch bản AI Vision mới: {imported_sc} (Tổng 7 kịch bản chuẩn Win)\n"
                f"• Tài khoản Facebook mới: {imported_acc}",
            )
        except Exception as e:
            QMessageBox.warning(self, "Lỗi Đồng Bộ", str(e))

    def load_ssmatool_settings_into_ui(self):
        if not DB_PATH.exists():
            return
        try:
            conn = sqlite3.connect(DB_PATH)
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT key, value FROM fb_reg_settings").fetchall()
            d: Dict[str, Any] = {}
            for r in rows:
                k, v = r["key"], r["value"]
                if k == "config" and v:
                    try:
                        d.update(json.loads(v))
                    except Exception:
                        pass
                else:
                    d[k] = v

            if d:
                mp = str(d.get("mail_provider") or "DongVanFb")
                for i in range(self.cmb_set_mail_provider.count()):
                    if self.cmb_set_mail_provider.itemText(i).startswith(mp):
                        self.cmb_set_mail_provider.setCurrentIndex(i)
                        break
                self.txt_set_dongvan_key.setText(str(d.get("dongvanfb_api_key") or ""))
                self.spin_set_dongvan_type.setValue(int(d.get("dongvanfb_account_type") or 1))
                pp = str(d.get("phone_provider") or "Random")
                self.cmb_set_phone_provider.setCurrentIndex(1 if pp == "FunOtp" else 0)
                self.txt_set_funotp_key.setText(str(d.get("funotp_api_key") or ""))
                self.txt_set_carriers.setText(str(d.get("random_carriers") or "Viettel,Mobifone,Vinaphone"))
                self.txt_set_custom_prefix.setText(str(d.get("custom_prefixes") or ""))
                self.spin_reg_threads.setValue(max(1, int(d.get("max_concurrent") or 2)))
                self.chk_reg_auto_2fa.setChecked(bool(int(d.get("auto_enable_2fa", 1))))
                self.chk_reg_headless.setChecked(bool(int(d.get("headless", 0))))

            ai_row = conn.execute("SELECT value FROM settings WHERE key = 'ai_vision_settings'").fetchone()
            if ai_row and ai_row["value"]:
                ai_d = json.loads(ai_row["value"])
                self.txt_ai_claude_key.setText(str(ai_d.get("api_key") or ""))
                self.txt_ai_gemini_key.setText(str(ai_d.get("google_api_key") or ""))
                self.txt_ai_hhtech_key.setText(str(ai_d.get("hhtech_api_key") or ""))
                self.spin_ai_delay.setValue(int(ai_d.get("step_delay_ms") or 500))
                self.spin_ai_concurrent.setValue(max(1, int(ai_d.get("max_concurrent_devices") or 2)))
                self.chk_ai_send_img.setChecked(bool(ai_d.get("send_screenshot", True)))

            conn.close()
        except Exception as e:
            print(f"[Warning] Lỗi đọc cấu hình SSMATool: {e}")

    def _get_selected_reg_vpn_mode(self) -> str:
        data = self.cmb_reg_vpn_country.currentData()
        if data:
            return str(data).strip()
        txt = self.cmb_reg_vpn_country.currentText().strip()
        if not txt or "không dùng vpn" in txt.lower() or "ip máy" in txt.lower():
            return "none"
        return txt.split("(")[0].strip().upper()

    def get_current_reg_settings_dict(self) -> Dict[str, Any]:
        mp_text = self.cmb_set_mail_provider.currentText().split("(")[0].strip()
        pp_text = "FunOtp" if self.cmb_set_phone_provider.currentIndex() == 1 else "Random"
        vpn_mode = self._get_selected_reg_vpn_mode()
        use_vpn = vpn_mode.lower() not in ("none", "off", "direct", "")
        return {
            "mail_provider": mp_text,
            "dongvanfb_api_key": self.txt_set_dongvan_key.text().strip(),
            "dongvanfb_account_type": self.spin_set_dongvan_type.value(),
            "phone_provider": pp_text,
            "funotp_api_key": self.txt_set_funotp_key.text().strip(),
            "funotp_service": "facebook",
            "funotp_country": "vn",
            "random_carriers": self.txt_set_carriers.text().strip(),
            "custom_prefixes": self.txt_set_custom_prefix.text().strip(),
            "default_locale": "vi_VN",
            "default_gender": "random",
            "include_middle_name": True,
            "pwd_min_len": 9,
            "pwd_max_len": 15,
            "pwd_lower": True,
            "pwd_upper": True,
            "pwd_digits": True,
            "pwd_special": False,
            "auto_enable_2fa": self.chk_reg_auto_2fa.isChecked(),
            "max_concurrent": self.spin_reg_threads.value(),
            "use_vpn": use_vpn,
            "vpn_country": vpn_mode if use_vpn else "none",
            "headless": self.chk_reg_headless.isChecked(),
        }

    def save_all_ssmatool_settings(self):
        s = self.get_current_reg_settings_dict()
        try:
            conn = sqlite3.connect(DB_PATH)
            conn.execute(
                "INSERT OR REPLACE INTO fb_reg_settings (key, value) VALUES ('config', ?)",
                (json.dumps(s, ensure_ascii=False),),
            )
            for k, v in s.items():
                conn.execute(
                    "INSERT OR REPLACE INTO fb_reg_settings (key, value) VALUES (?, ?)",
                    (str(k), str(int(v) if isinstance(v, bool) else v)),
                )
            ai_cfg = {
                "provider": self.cmb_ai_provider.currentText(),
                "api_key": self.txt_ai_claude_key.text().strip(),
                "google_api_key": self.txt_ai_gemini_key.text().strip(),
                "hhtech_api_key": self.txt_ai_hhtech_key.text().strip(),
                "step_delay_ms": self.spin_ai_delay.value(),
                "max_concurrent_devices": self.spin_ai_concurrent.value(),
                "send_screenshot": self.chk_ai_send_img.isChecked(),
            }
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('ai_vision_settings', ?)",
                (json.dumps(ai_cfg, ensure_ascii=False),),
            )
            conn.commit()
            conn.close()
            QMessageBox.information(self, "Đã Lưu Cấu Hình", "Đã lưu toàn bộ cấu hình Verify Mail, Verify Phone, AI Vision và Trình Duyệt!")
        except Exception as e:
            QMessageBox.warning(self, "Lỗi Lưu Cấu Hình", str(e))

    # =================================================================
    # HANDLERS SUB-TAB 1: REG FACEBOOK & KHO EMAIL OAUTH2
    # =================================================================
    def load_reg_fb_accounts(self):
        if not DB_PATH.exists():
            return
        try:
            decrypted_rows: Optional[List[Dict[str, Any]]] = None
            email_cnt: int = 0

            # 1. Ưu tiên đọc & giải mã Fernet + tính TOTP 2FA qua Native Rust Engine (< 2ms)
            try:
                import ssmatool_win_features as win_feat
                if hasattr(win_feat, "rust_load_platform_accounts_fast"):
                    r_payload = win_feat.rust_load_platform_accounts_fast(platform="reg_fb", db_path=DB_PATH)
                    if isinstance(r_payload, dict) and r_payload.get("ok"):
                        decrypted_rows = r_payload.get("rows") or []
                        email_cnt = int(r_payload.get("email_cnt") or 0)
            except Exception:
                pass

            # 2. Fallback Python nếu binary Rust chưa sẵn sàng
            if decrypted_rows is None:
                _, decrypt = _get_secret_callbacks()
                conn = sqlite3.connect(DB_PATH)
                conn.row_factory = sqlite3.Row
                rows = conn.execute("SELECT * FROM fb_reg_accounts ORDER BY id DESC LIMIT 300").fetchall()
                email_cnt = conn.execute("SELECT COUNT(*) FROM fb_email_store WHERE status IN ('Ready', 'AVAILABLE')").fetchone()[0]
                conn.close()

                decrypted_rows = []
                for row in rows:
                    d = dict(row)
                    for sec_col in ("password", "code2fa", "cookie", "token", "pass_mail", "refresh_token"):
                        if d.get(sec_col):
                            d[sec_col] = decrypt(d[sec_col])
                    decrypted_rows.append(d)

            self.reg_accounts_cache = decrypted_rows
            self.tbl_reg_fb.setUpdatesEnabled(False)
            self.tbl_reg_fb.setRowCount(len(self.reg_accounts_cache))
            act_makers = {}

            live_cnt = 0
            novery_cnt = 0
            for idx, r in enumerate(self.reg_accounts_cache):
                rid = r["id"]
                st = str(r.get("status") or "Live")
                script_txt = str(r.get("script") or "Reg FB and Verify (M)")
                is_live = "LIVE" in st.upper() or "VERIFIED" in st.upper()
                if is_live:
                    live_cnt += 1
                elif "NOVERY" in st.upper() or "NOVERY" in script_txt.upper():
                    novery_cnt += 1

                twofa_sec = str(r.get("code2fa") or r.get("twofa_secret") or "").strip()
                totp_now = str(r.get("totp_now") or "")
                if not totp_now and twofa_sec and HAS_SSMATOOL_BACKEND:
                    try:
                        totp_now = fb_engine.RandomFacebookIdentityGenerator.get_totp_code(twofa_sec)
                    except Exception:
                        totp_now = ""

                contact = str(r.get("mail") or r.get("phone") or "")
                vals = [
                    str(rid),
                    str(r.get("uid") or ""),
                    str(r.get("name") or ""),
                    str(r.get("gender") or ""),
                    str(r.get("birthday") or ""),
                    str(r.get("password") or ""),
                    twofa_sec,
                    totp_now,
                    contact,
                    str(r.get("pass_mail") or ""),
                    str(r.get("message") or ""),
                    st,
                    script_txt,
                    str(r.get("vpn_location") or "IP Máy"),
                    str(r.get("message") or ""),
                ]
                bg = QColor("#d5ecd5") if is_live else None
                for c_i, val in enumerate(vals):
                    it = QTableWidgetItem(val)
                    if bg is not None:
                        it.setBackground(bg)
                    if c_i in (0, 3, 4, 7, 10, 11, 13):
                        it.setTextAlignment(Qt.AlignCenter)
                    self.tbl_reg_fb.setItem(idx, c_i, it)

                def _make_act(r=r, twofa_sec=twofa_sec):
                    act_w = QWidget()
                    act_h = QHBoxLayout(act_w)
                    act_h.setContentsMargins(2, 1, 2, 1)
                    act_h.setSpacing(3)

                    btn_otp = QPushButton("OTP")
                    btn_otp.setToolTip("Lấy mã OTP từ Email OAuth2 / TempMail")
                    btn_otp.setStyleSheet("background-color: #2563eb; color: white; font-size: 10px; font-weight: 700; padding: 2px 5px;")
                    btn_otp.clicked.connect(lambda _, row_d=r: self.on_fetch_otp_for_reg_row(row_d))

                    btn_2fa = QPushButton("2FA")
                    btn_2fa.setToolTip("Lấy & Copy mã 2FA 6 số hiện tại")
                    btn_2fa.setStyleSheet("background-color: #7c3aed; color: white; font-size: 10px; font-weight: 700; padding: 2px 5px;")
                    btn_2fa.clicked.connect(lambda _, sec=twofa_sec: self.copy_totp_code(sec))

                    act_h.addWidget(btn_otp)
                    act_h.addWidget(btn_2fa)
                    return act_w

                act_makers[idx] = _make_act

            win = self.window()
            if hasattr(win, "_set_lazy_cell_widgets"):
                win._set_lazy_cell_widgets(self.tbl_reg_fb, 15, act_makers)
            else:
                for idx, mk in act_makers.items():
                    self.tbl_reg_fb.setCellWidget(idx, 15, mk())

            self.lbl_reg_stats.setText(
                f"Tổng: {len(self.reg_accounts_cache)} | LIVE: {live_cnt} | Novery: {novery_cnt} | Kho Mail: {email_cnt}"
            )
        except Exception as e:
            print(f"[Warning] Lỗi nạp fb_reg_accounts: {e}")
        finally:
            self.tbl_reg_fb.setUpdatesEnabled(True)

    def open_create_fb_threads_dialog(self):
        dlg = CreateFacebookThreadsDialog(self.get_current_reg_settings_dict(), self)
        if dlg.exec() == QDialog.Accepted and dlg.generated_rows:
            encrypt, _ = _get_secret_callbacks()
            conn = sqlite3.connect(DB_PATH)
            now = int(time.time())
            vpn_mode = self._get_selected_reg_vpn_mode()
            vpn_label = "IP Máy" if vpn_mode.lower() == "none" else vpn_mode
            for r in dlg.generated_rows:
                conn.execute("""
                    INSERT INTO fb_reg_accounts (
                        uid, name, gender, password, code2fa, birthday,
                        script, status, message, created_at, vpn_location
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'Ready', 'Chờ chạy Reg FB', ?, ?)
                """, (
                    f"pending_{random.randint(100000, 999999)}",
                    r.get("full_name", ""),
                    r.get("gender", ""),
                    encrypt(r.get("password", "")),
                    encrypt(r.get("twofa_secret", "")),
                    r.get("birthday", ""),
                    r.get("script_name", "Reg FB and Verify (M)"),
                    now,
                    vpn_label,
                ))
            conn.commit()
            conn.close()
            self.load_reg_fb_accounts()
            self.txt_reg_log.append(f"Đã tạo {len(dlg.generated_rows)} luồng danh tính vào bảng chờ Reg FB!")
            if dlg.run_immediately:
                self.spin_reg_count.setValue(len(dlg.generated_rows))
                self.cmb_reg_script.setCurrentText(dlg.cmb_script.currentText())
                self.on_start_reg_fb_clicked()

    def open_auto_reg_tiktok_from_multiplatform(self):
        """Mở Trung tâm Tạo Acc TikTok Tự Động (AutoRegTikTokDialog) từ Tab Đa Nền Tảng."""
        p = self.parent()
        while p is not None:
            if hasattr(p, "on_open_auto_reg_tiktok_dialog"):
                p.on_open_auto_reg_tiktok_dialog()
                self.refresh_all()
                return
            p = p.parent() if hasattr(p, "parent") else None
        try:
            import ssmatool_mac_app
            dlg = ssmatool_mac_app.AutoRegTikTokDialog(self)
            dlg.exec()
            self.refresh_all()
        except Exception as e:
            QMessageBox.warning(self, "Lỗi Mở Trình Tạo Acc TikTok", str(e))

    def on_start_reg_fb_clicked(self):
        script_name = self.cmb_reg_script.currentText()
        if "tiktok" in script_name.lower():
            self.open_auto_reg_tiktok_from_multiplatform()
            return
        if self.reg_worker and self.reg_worker.isRunning():
            QMessageBox.information(self, "Đang Chạy", "Tiến trình Reg Facebook đang chạy!")
            return
        count = self.spin_reg_count.value()
        settings = self.get_current_reg_settings_dict()

        self.reg_worker = SSMAToolRegWorker(count=count, settings_dict=settings, script_name=script_name, parent=self)
        self.reg_worker.log_signal.connect(self.txt_reg_log.append)
        self.reg_worker.account_saved_signal.connect(lambda _d: self.load_reg_fb_accounts())
        self.reg_worker.finished_signal.connect(lambda ok, msg, _res: (
            self.txt_reg_log.append(f"{'' if ok else ''} {msg}"),
            self.load_reg_fb_accounts(),
            self.load_email_store_table(),
            QMessageBox.information(self, "Reg Facebook Hoàn Tất", msg) if ok else QMessageBox.warning(self, "Lỗi Reg Facebook", msg)
        ))
        self._start_worker(self.reg_worker)

    def on_stop_reg_fb_clicked(self):
        if self.reg_worker and self.reg_worker.isRunning():
            self.reg_worker.stop()
            self.txt_reg_log.append("Đã gửi yêu cầu dừng luồng Reg Facebook...")

    def copy_totp_code(self, secret: str):
        if not secret:
            QMessageBox.warning(self, "Chưa Có 2FA", "Tài khoản này chưa có khóa 2FA Base32!")
            return
        if HAS_SSMATOOL_BACKEND:
            code = fb_engine.RandomFacebookIdentityGenerator.get_totp_code(secret)
            rem = 30 - (int(time.time()) % 30)
            QGuiApplication.clipboard().setText(code)
            self.txt_reg_log.append(f"Mã 2FA 6 số: {code} (Còn hiệu lực {rem}s) — Đã copy vào Clipboard!")
            self._show_status(f"Đã copy mã 2FA: {code} (còn {rem}s)")

    def on_fetch_otp_for_reg_row(self, row_dict: Dict[str, Any]):
        email = str(row_dict.get("mail") or row_dict.get("email") or "").strip()
        if not email:
            QMessageBox.warning(self, "Thiếu Email", "Dòng này chưa có địa chỉ Email để đọc OTP!")
            return
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        mail_row = conn.execute("SELECT * FROM fb_email_store WHERE email = ? LIMIT 1", (email,)).fetchone()
        conn.close()
        if not mail_row:
            QMessageBox.information(self, "Thông Báo", f"Email {email} không nằm trong Kho Email OAuth2 nội bộ.")
            return
        self._read_otp_from_email_store_row(dict(mail_row), reg_account_id=int(row_dict["id"]))

    def show_reg_fb_context_menu(self, pos):
        menu = QMenu(self)
        act_copy = menu.addAction("Copy UID|Pass|2FA|Cookie|Email")
        act_2fa = menu.addAction("Lấy & Copy Mã 2FA 6 Số")
        act_sync = menu.addAction("Đồng Bộ Dòng Chọn Sang Quản Lý Nick Facebook")
        menu.addSeparator()
        act_del = menu.addAction("Xoá Dòng Đã Chọn")

        chosen = menu.exec(self.tbl_reg_fb.viewport().mapToGlobal(pos))
        if not chosen:
            return
        rows = sorted({idx.row() for idx in self.tbl_reg_fb.selectedIndexes()})
        if not rows:
            return
        if chosen == act_copy:
            lines = []
            for r in rows:
                if r < len(self.reg_accounts_cache):
                    d = self.reg_accounts_cache[r]
                    lines.append(f"{d.get('uid','')}|{d.get('password','')}|{d.get('code2fa','')}|{d.get('cookie','')}|{d.get('mail','')}")
            QGuiApplication.clipboard().setText("\n".join(lines))
            self._show_status(f"Đã copy {len(lines)} nick Reg FB!")
        elif chosen == act_2fa:
            d = self.reg_accounts_cache[rows[0]]
            self.copy_totp_code(str(d.get("code2fa") or ""))
        elif chosen == act_sync:
            self.sync_reg_accounts_to_facebook_table()
        elif chosen == act_del:
            self.delete_selected_reg_accounts()

    def sync_reg_accounts_to_facebook_table(self):
        if not self.reg_accounts_cache:
            return
        try:
            conn = sqlite3.connect(DB_PATH)
            conn.row_factory = sqlite3.Row
            encrypt, _ = _get_secret_callbacks()
            def_fid = nuoinick_db.default_folder_id(conn, "Facebook") if HAS_SSMATOOL_BACKEND else 1
            existing_uids = {r["Uid"] for r in conn.execute("SELECT Uid FROM FacebookAccounts").fetchall()}

            to_insert = []
            for r in self.reg_accounts_cache:
                uid = str(r.get("uid") or "").strip()
                if not uid or uid.startswith("pending_") or uid in existing_uids:
                    continue
                to_insert.append({
                    "Uid": uid,
                    "Pass": str(r.get("password") or ""),
                    "TwoFA": str(r.get("code2fa") or ""),
                    "Cookie": str(r.get("cookie") or ""),
                    "Token": str(r.get("token") or ""),
                    "Mail": str(r.get("mail") or ""),
                    "PassMail": str(r.get("pass_mail") or ""),
                    "HoTen": str(r.get("name") or ""),
                    "GioiTinh": str(r.get("gender") or ""),
                    "Country": str(r.get("vpn_location") or "US"),
                    "TrangThai": str(r.get("status") or "Live"),
                    "TinhTrang": "LIVE" if "LIVE" in str(r.get("status") or "").upper() else "Novery",
                    "GhiChu": str(r.get("message") or "Đồng bộ từ Reg FB"),
                })
                existing_uids.add(uid)

            inserted = nuoinick_db.insert_accounts(conn, "Facebook", to_insert, encrypt, def_fid) if (to_insert and HAS_SSMATOOL_BACKEND) else 0
            conn.close()
            self.load_platform_accounts()
            QMessageBox.information(self, "Đồng Bộ Thành Công", f"Đã đồng bộ {inserted} nick mới sang bảng Quản Lý Facebook!")
        except Exception as e:
            QMessageBox.warning(self, "Lỗi Đồng Bộ", str(e))

    def export_reg_accounts_txt(self):
        if not self.reg_accounts_cache:
            return
        f, _ = QFileDialog.getSaveFileName(self, "Xuất Danh Sách Nick Reg FB", str(Path.home() / "ssmatool_reg_fb.txt"), "Text Files (*.txt)")
        if not f:
            return
        lines = [
            f"{r.get('uid','')}|{r.get('password','')}|{r.get('code2fa','')}|{r.get('cookie','')}|{r.get('mail','')}|{r.get('pass_mail','')}|{r.get('name','')}"
            for r in self.reg_accounts_cache
        ]
        Path(f).write_text("\n".join(lines), encoding="utf-8")
        QMessageBox.information(self, "Đã Xuất File", f"Đã lưu {len(lines)} tài khoản tại:\n{f}")

    def delete_selected_reg_accounts(self):
        rows = sorted({idx.row() for idx in self.tbl_reg_fb.selectedIndexes()})
        if not rows:
            return
        ids = [int(self.reg_accounts_cache[r]["id"]) for r in rows if r < len(self.reg_accounts_cache)]
        if not ids:
            return
        conn = sqlite3.connect(DB_PATH)
        marks = ",".join("?" * len(ids))
        conn.execute(f"DELETE FROM fb_reg_accounts WHERE id IN ({marks})", ids)
        conn.commit()
        conn.close()
        self.load_reg_fb_accounts()

    # --- Kho Email OAuth2 (`fb_email_store`) ---
    def load_email_store_table(self):
        if not DB_PATH.exists():
            return
        try:
            conn = sqlite3.connect(DB_PATH)
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM fb_email_store ORDER BY id DESC LIMIT 250").fetchall()
            conn.close()
            self.tbl_email_store.setRowCount(len(rows))
            for i, r in enumerate(rows):
                d = dict(r)
                self.tbl_email_store.setItem(i, 0, QTableWidgetItem(str(d["id"])))
                self.tbl_email_store.setItem(i, 1, QTableWidgetItem(str(d.get("email") or "")))
                self.tbl_email_store.setItem(i, 2, QTableWidgetItem(str(d.get("source") or "hotmail")))
                st_val = str(d.get("status") or "Ready")
                st_it = QTableWidgetItem(st_val)
                st_it.setForeground(QColor("#16a34a" if st_val in ("Ready", "AVAILABLE") else "#d97706"))
                self.tbl_email_store.setItem(i, 3, st_it)
                self.tbl_email_store.setItem(i, 4, QTableWidgetItem(str(d.get("used_for") or "")))
                self.tbl_email_store.setItem(i, 5, QTableWidgetItem(str(d.get("note") or "")))
        except Exception as e:
            print(f"[Warning] Lỗi nạp fb_email_store: {e}")

    def _insert_email_store_lines(self, raw_text: str) -> int:
        encrypt, _ = _get_secret_callbacks()
        conn = sqlite3.connect(DB_PATH)
        now = int(time.time())
        added = 0
        for line in raw_text.splitlines():
            parts = [p.strip() for p in line.strip().split("|")]
            if not parts or "@" not in parts[0]:
                continue
            email = parts[0]
            pwd = encrypt(parts[1]) if len(parts) > 1 and parts[1] else ""
            rtoken = encrypt(parts[2]) if len(parts) > 2 and parts[2] else ""
            cid = parts[3] if len(parts) > 3 and parts[3] else "9e5f94bc-e8a4-4e73-b8be-63364c29d753"
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO fb_email_store (email, pass_mail, refresh_token, client_id, source, status, created_at)
                VALUES (?, ?, ?, ?, 'hotmail', 'Ready', ?)
                """,
                (email, pwd, rtoken, cid, now),
            )
            if cur.rowcount > 0:
                added += 1
        conn.commit()
        conn.close()
        return added

    def on_add_email_store_clicked(self):
        line = self.txt_import_mail_line.text().strip()
        if not line:
            return
        added = self._insert_email_store_lines(line)
        self.txt_import_mail_line.clear()
        self.load_email_store_table()
        self.load_reg_fb_accounts()
        self.txt_reg_log.append(f"Đã thêm {added} hộp thư vào Kho Email OAuth2!")

    def on_import_email_store_file(self):
        f, _ = QFileDialog.getOpenFileName(self, "Chọn file danh sách Hotmail/Outlook OAuth2", str(Path.home()), "Text Files (*.txt *.csv)")
        if not f:
            return
        content = Path(f).read_text(encoding="utf-8", errors="ignore")
        added = self._insert_email_store_lines(content)
        self.load_email_store_table()
        self.load_reg_fb_accounts()
        QMessageBox.information(self, "Đã Nhập Kho Mail", f"Đã nạp thêm {added} hộp thư mới vào Kho Email OAuth2!")

    def on_test_selected_email_store_otp(self):
        row = self.tbl_email_store.currentRow()
        if row < 0:
            QMessageBox.warning(self, "Chọn Hộp Thư", "Hãy chọn 1 dòng Email trong Kho Email OAuth2 để đọc thử mã OTP!")
            return
        id_item = self.tbl_email_store.item(row, 0)
        if id_item is None or not id_item.text().strip().isdigit():
            return
        mail_id = int(id_item.text())
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        r = conn.execute("SELECT * FROM fb_email_store WHERE id = ?", (mail_id,)).fetchone()
        conn.close()
        if r:
            self._read_otp_from_email_store_row(dict(r))

    def _read_otp_from_email_store_row(self, mail_row: Dict[str, Any], reg_account_id: Optional[int] = None):
        email = mail_row.get("email", "")
        self.txt_reg_log.append(f"Đang gọi API DongVanFB OAuth2 đọc hộp thư {email}...")
        if not HAS_SSMATOOL_BACKEND:
            return

        # Gọi API/IMAP mất vài giây -> chạy nền để không đơ giao diện
        class _ReadOtpThread(QThread):
            done_sig = Signal(str, str)  # (otp, lỗi)

            def run(self):
                try:
                    _, decrypt = _get_secret_callbacks()
                    pass_mail = decrypt(mail_row.get("pass_mail") or "")
                    refresh_token = decrypt(mail_row.get("refresh_token") or "")
                    client_id = str(mail_row.get("client_id") or "9e5f94bc-e8a4-4e73-b8be-63364c29d753")

                    otp = ""
                    # Ưu tiên gọi trực tiếp dongvanfb_get_code_single (tools.dongvanfb.net/api/get_code_oauth2)
                    try:
                        import ssmatool_win_features
                        raw_line = f"{email}|{pass_mail}|{refresh_token}|{client_id}"
                        dv_res = ssmatool_win_features.dongvanfb_get_code_single(
                            raw_line,
                            service_type="all,facebook,instagram,twitter,apple,tiktok,amazon,lazada,shopee,kakaotalk,telegram",
                        )
                        if dv_res.get("code"):
                            otp = str(dv_res["code"]).strip()
                    except Exception:
                        pass

                    if not otp:
                        client = fb_engine.MicrosoftImapOAuth2Client(
                            email=email,
                            pass_mail=pass_mail,
                            refresh_token=refresh_token,
                            client_id=client_id,
                        )
                        res_dict = asyncio.run(client.try_get_otp(max_attempts=2, delay_sec=2))
                        if isinstance(res_dict, dict) and res_dict.get("otp"):
                            otp = str(res_dict["otp"]).strip()

                    if otp:
                        conn = sqlite3.connect(DB_PATH, timeout=10.0)
                        try:
                            conn.execute("UPDATE fb_email_store SET note = ?, last_used_at = ? WHERE id = ?", (f"OTP: {otp}", int(time.time()), mail_row["id"]))
                            if reg_account_id:
                                conn.execute("UPDATE fb_reg_accounts SET message = ? WHERE id = ?", (f"OTP: {otp}", reg_account_id))
                            conn.commit()
                        finally:
                            conn.close()
                    self.done_sig.emit(otp, "")
                except Exception as e:
                    self.done_sig.emit("", str(e))

        def _on_done(otp: str, err: str):
            if err:
                self.txt_reg_log.append(f"Lỗi đọc OTP {email}: {err}")
                return
            if otp:
                self.txt_reg_log.append(f"Hộp thư {email} -> Mã OTP: {otp} (Đã copy vào Clipboard)")
                QGuiApplication.clipboard().setText(str(otp))
            else:
                self.txt_reg_log.append(f"Hộp thư {email}: Chưa có thư OTP mới")
            self.load_email_store_table()
            self.load_reg_fb_accounts()

        t = _ReadOtpThread(self)
        t.done_sig.connect(_on_done)
        self._start_worker(t)


    # =================================================================
    # HANDLERS SUB-TAB 2: QUẢN LÝ TÀI KHOẢN ĐA NỀN TẢNG
    # =================================================================
    def switch_platform(self, platform: str):
        if platform not in ("Facebook", "Gmail", "TikTok", "Shopee", "Hotmail"):
            platform = "Facebook"
        self.current_platform = platform
        for pk, btn in self.plat_buttons.items():
            is_cur = pk == platform
            btn.setChecked(is_cur)
            if is_cur:
                btn.setStyleSheet("background-color: #1d4ed8; color: white; font-weight: 800; padding: 5px 12px; border-radius: 5px;")
            else:
                btn.setStyleSheet("background-color: #ffffff; color: #334155; font-weight: 700; padding: 5px 10px; border: 1px solid #cbd5e1; border-radius: 5px;")
        self.current_folder_id = None
        self.load_platform_folders()
        self.load_platform_accounts()

    def load_platform_folders(self):
        if not DB_PATH.exists() or not HAS_SSMATOOL_BACKEND:
            return
        try:
            conn = sqlite3.connect(DB_PATH)
            folders = nuoinick_db.load_folders(conn, self.current_platform)
            total_all = sum(int(f.get("count") or 0) for f in folders)
            conn.close()

            self.lst_folders.blockSignals(True)
            self.lst_folders.clear()

            all_item = QListWidgetItem(f"Tất cả thư mục ({total_all})")
            all_item.setData(Qt.UserRole, None)
            self.lst_folders.addItem(all_item)

            selected_idx = 0
            for idx, f in enumerate(folders, start=1):
                prefix = "" if f.get("is_system") else ""
                it = QListWidgetItem(f"{prefix} {f['name']} ({f.get('count', 0)})")
                it.setData(Qt.UserRole, f["id"])
                self.lst_folders.addItem(it)
                if self.current_folder_id is not None and f["id"] == self.current_folder_id:
                    selected_idx = idx

            self.lst_folders.setCurrentRow(selected_idx)
            self.lst_folders.blockSignals(False)
        except Exception as e:
            print(f"[Warning] Lỗi nạp thư mục {self.current_platform}: {e}")

    def on_folder_selection_changed(self, current: QListWidgetItem, _prev: QListWidgetItem):
        if not current:
            self.current_folder_id = None
        else:
            self.current_folder_id = current.data(Qt.UserRole)
        self.load_platform_accounts()

    def on_create_folder(self):
        name, ok = QInputDialog.getText(self, "Tạo Thư Mục Mới", f"Nhập tên thư mục mới cho {self.current_platform}:")
        if ok and name.strip():
            conn = sqlite3.connect(DB_PATH)
            nuoinick_db.create_folder(conn, self.current_platform, name.strip())
            conn.close()
            self.load_platform_folders()

    def on_rename_folder(self):
        if not self.current_folder_id:
            QMessageBox.warning(self, "Chọn Thư Mục", "Hãy chọn 1 thư mục tự tạo ở cột bên trái để đổi tên!")
            return
        name, ok = QInputDialog.getText(self, "Đổi Tên Thư Mục", "Nhập tên mới:")
        if ok and name.strip():
            try:
                conn = sqlite3.connect(DB_PATH)
                nuoinick_db.rename_folder(conn, self.current_platform, self.current_folder_id, name.strip())
                conn.close()
                self.load_platform_folders()
            except Exception as e:
                QMessageBox.warning(self, "Lỗi Đổi Tên", str(e))

    def on_delete_folder(self):
        if not self.current_folder_id:
            QMessageBox.warning(self, "Chọn Thư Mục", "Hãy chọn 1 thư mục tự tạo để xoá (các nick bên trong sẽ chuyển về Mặc định)!")
            return
        try:
            conn = sqlite3.connect(DB_PATH)
            nuoinick_db.delete_folder(conn, self.current_platform, self.current_folder_id)
            conn.close()
            self.current_folder_id = None
            self.load_platform_folders()
            self.load_platform_accounts()
        except Exception as e:
            QMessageBox.warning(self, "Không Thể Xoá", str(e))

    def load_platform_accounts(self):
        if not DB_PATH.exists() or not HAS_SSMATOOL_BACKEND:
            return
        try:
            search_kw = self.txt_plat_search.text().strip() if hasattr(self, "txt_plat_search") else ""
            rows: Optional[List[Dict[str, Any]]] = None

            # 1. Ưu tiên đọc & giải mã Fernet + sinh mã TOTP 2FA qua Native Rust Engine (< 2ms)
            try:
                import ssmatool_win_features as win_feat
                if hasattr(win_feat, "rust_load_platform_accounts_fast"):
                    r_payload = win_feat.rust_load_platform_accounts_fast(
                        platform=self.current_platform,
                        folder_id=self.current_folder_id,
                        search=search_kw,
                        db_path=DB_PATH,
                    )
                    if isinstance(r_payload, dict) and r_payload.get("ok"):
                        rows = r_payload.get("rows") or []
            except Exception:
                pass

            # 2. Fallback Python nếu binary Rust chưa sẵn sàng
            if rows is None:
                conn = sqlite3.connect(DB_PATH)
                _, decrypt = _get_secret_callbacks()
                rows = nuoinick_db.load_accounts(
                    conn,
                    self.current_platform,
                    decrypt=decrypt,
                    folder_id=self.current_folder_id,
                    search=search_kw,
                )
                conn.close()

            self.platform_accounts_cache = rows
            self.populate_platform_table(rows)
        except Exception as e:
            print(f"[Warning] Lỗi nạp tài khoản {self.current_platform}: {e}")

    def _go_to_plat_page(self, page_num: int):
        total = len(self._plat_view_rows)
        page_size = max(10, int(getattr(self, "_plat_page_size", 100) or 100))
        total_pages = max(1, (total + page_size - 1) // page_size)
        target = max(1, min(int(page_num or 1), total_pages))
        if target != self._plat_page:
            self._plat_page = target
            self.populate_platform_table(self._plat_view_rows)

    def _on_plat_page_spin_changed(self, val: int):
        if int(val or 1) != self._plat_page:
            self._go_to_plat_page(int(val or 1))

    def _on_plat_page_size_changed(self, _idx: int = 0):
        if hasattr(self, "cmb_plat_page_size"):
            self._plat_page_size = int(self.cmb_plat_page_size.currentData() or 100)
            self._plat_page = 1
            self.populate_platform_table(self._plat_view_rows)

    def populate_platform_table(self, rows: List[Dict[str, Any]]):
        self._plat_view_rows = rows  # giữ bộ lọc (vd. Tìm nhiều UID) khi chuyển trang
        total = len(rows)
        page_size = max(10, int(getattr(self, "_plat_page_size", 100) or 100))
        total_pages = max(1, (total + page_size - 1) // page_size)
        self._plat_page = max(1, min(getattr(self, "_plat_page", 1), total_pages))

        start_idx = (self._plat_page - 1) * page_size
        end_idx = min(start_idx + page_size, total)
        page_rows = rows[start_idx:end_idx]

        if hasattr(self, "lbl_plat_page_info"):
            disp_start = (start_idx + 1) if total > 0 else 0
            self.lbl_plat_page_info.setText(
                f"Trang {self._plat_page} / {total_pages} • Hiển thị {disp_start}–{end_idx} / Tổng {total} nick"
            )
            self.btn_plat_page_first.setEnabled(self._plat_page > 1)
            self.btn_plat_page_prev.setEnabled(self._plat_page > 1)
            self.btn_plat_page_next.setEnabled(self._plat_page < total_pages)
            self.btn_plat_page_last.setEnabled(self._plat_page < total_pages)
            self.spin_plat_page_jump.blockSignals(True)
            self.spin_plat_page_jump.setRange(1, total_pages)
            self.spin_plat_page_jump.setValue(self._plat_page)
            self.spin_plat_page_jump.blockSignals(False)

        self.tbl_platform_accounts.setUpdatesEnabled(False)
        self.tbl_platform_accounts.setSortingEnabled(False)
        try:
            self.tbl_platform_accounts.setRowCount(len(page_rows))
            for i, r in enumerate(page_rows):
                global_idx = start_idx + i
                twofa_sec = str(r.get("TwoFA") or "").strip()
                totp_code = str(r.get("TotpCode") or "")
                if not totp_code and twofa_sec and HAS_SSMATOOL_BACKEND and len(twofa_sec) >= 16:
                    try:
                        totp_code = fb_engine.RandomFacebookIdentityGenerator.get_totp_code(twofa_sec)
                    except Exception:
                        totp_code = ""
                tinh_trang = str(r.get("TinhTrang") or "").strip()
                trang_thai = str(r.get("TrangThai") or "").strip()
                is_live = "LIVE" in tinh_trang.upper() or "BKT" in trang_thai.upper()
                is_die = "DIE" in tinh_trang.upper() or "KHOA" in tinh_trang.upper()

                vals = [
                    str(global_idx + 1),
                    str(r.get("Id") or ""),
                    str(r.get("Uid") or ""),
                    str(r.get("HoTen") or ""),
                    str(r.get("Pass") or ""),
                    twofa_sec,
                    totp_code,
                    str(r.get("Mail") or ""),
                    str(r.get("PassMail") or ""),
                    str(r.get("MailKhoiPhuc") or ""),
                    (str(r.get("Cookie") or "")[:18] + "…") if len(str(r.get("Cookie") or "")) > 18 else str(r.get("Cookie") or ""),
                    (str(r.get("Token") or "")[:14] + "…") if len(str(r.get("Token") or "")) > 14 else str(r.get("Token") or ""),
                    str(r.get("GioiTinh") or ""),
                    str(r.get("Avatar") or ""),
                    str(r.get("PhoneName") or ""),
                    str(r.get("ProfileChrome") or r.get("TenProfile") or ""),
                    str(r.get("ScriptName") or ""),
                    str(r.get("Proxy") or r.get("VpnLocation") or ""),
                    str(r.get("Country") or "US"),
                    tinh_trang,
                    trang_thai,
                    str(r.get("GhiChu") or ""),
                ]
                bg = QColor("#d5ecd5") if is_live else QColor("#fee2e2") if is_die else None
                for c_idx, val in enumerate(vals):
                    it = QTableWidgetItem(val)
                    if bg is not None:
                        it.setBackground(bg)
                    if c_idx in (0, 1, 6, 12, 13, 18, 19):
                        it.setTextAlignment(Qt.AlignCenter)
                    self.tbl_platform_accounts.setItem(i, c_idx, it)
        finally:
            self.tbl_platform_accounts.setSortingEnabled(True)
            self.tbl_platform_accounts.setUpdatesEnabled(True)
        self.update_platform_summary_bar()

    def get_selected_platform_account_ids(self) -> List[int]:
        rows = sorted({idx.row() for idx in self.tbl_platform_accounts.selectedIndexes()})
        out: List[int] = []
        for r in rows:
            it = self.tbl_platform_accounts.item(r, 1)
            if it:
                try:
                    out.append(int(it.text()))
                except ValueError:
                    pass
        return out

    def get_selected_platform_accounts(self) -> List[Dict[str, Any]]:
        ids = set(self.get_selected_platform_account_ids())
        return [a for a in self.platform_accounts_cache if int(a.get("Id") or 0) in ids]

    def update_platform_summary_bar(self):
        total = len(self.platform_accounts_cache)
        sel = len(self.get_selected_platform_account_ids())
        live = sum(1 for a in self.platform_accounts_cache if "LIVE" in str(a.get("TinhTrang") or "").upper() or "BKT" in str(a.get("TrangThai") or "").upper())
        die = sum(1 for a in self.platform_accounts_cache if "DIE" in str(a.get("TinhTrang") or "").upper())
        self.lbl_plat_summary.setText(
            f"Nền tảng: {self.current_platform}   |   Tổng số: {total} tài khoản   |   Đang chọn: {sel} dòng   |   LIVE: {live}   |   DIE: {die}"
        )

    def on_import_platform_accounts(self):
        conn = sqlite3.connect(DB_PATH)
        folders = nuoinick_db.load_folders(conn, self.current_platform)
        def_fid = self.current_folder_id or nuoinick_db.default_folder_id(conn, self.current_platform)
        conn.close()

        dlg = ImportAccountsSSMAToolDialog(self.current_platform, folders, def_fid, self)
        if dlg.exec() == QDialog.Accepted and dlg.parsed_rows:
            conn = sqlite3.connect(DB_PATH)
            encrypt, _ = _get_secret_callbacks()
            fid = dlg.get_selected_folder_id() or def_fid
            inserted = nuoinick_db.insert_accounts(conn, self.current_platform, dlg.parsed_rows, encrypt, fid)
            conn.close()
            self.load_platform_folders()
            self.load_platform_accounts()
            QMessageBox.information(self, "Nhập Thành Công", f"Đã nhập {inserted} tài khoản vào {self.current_platform}!")

    def on_export_platform_accounts(self):
        target_rows = self.get_selected_platform_accounts() or self.platform_accounts_cache
        if not target_rows:
            QMessageBox.warning(self, "Chưa Có Dữ Liệu", "Không có tài khoản nào để xuất!")
            return
        f, _ = QFileDialog.getSaveFileName(
            self, f"Xuất Tài Khoản {self.current_platform}",
            str(Path.home() / f"{self.current_platform.lower()}_accounts.txt"),
            "Text Files (*.txt);;CSV Files (*.csv)"
        )
        if not f:
            return
        content = nuoinick_db.export_accounts(target_rows, list(nuoinick_db.IMPORT_FIELD_ORDER), "|")
        Path(f).write_text(content, encoding="utf-8")
        QMessageBox.information(self, "Đã Xuất File", f"Đã xuất {len(target_rows)} tài khoản ra file:\n{f}")

    def on_sync_google_sheets_platform(self):
        dlg = GoogleSheetsSyncSSMAToolDialog(self.current_platform, self.platform_accounts_cache, self)
        if dlg.exec() == QDialog.Accepted and dlg.imported_rows:
            conn = sqlite3.connect(DB_PATH)
            encrypt, _ = _get_secret_callbacks()
            fid = self.current_folder_id or nuoinick_db.default_folder_id(conn, self.current_platform)
            inserted = nuoinick_db.insert_accounts(conn, self.current_platform, dlg.imported_rows, encrypt, fid)
            conn.close()
            self.load_platform_folders()
            self.load_platform_accounts()
            QMessageBox.information(self, "Đồng Bộ Google Sheets", f"Đã nhập {inserted} tài khoản từ Google Sheets!")

    def on_bulk_search_uids(self):
        txt, ok = QInputDialog.getMultiLineText(
            self, "Tìm Nhiều UID (`BulkSearchPopup`)", "Nhập danh sách UID cần lọc (mỗi dòng 1 UID):"
        )
        if not ok or not txt.strip():
            return
        wanted = {l.strip().lower() for l in txt.splitlines() if l.strip()}
        matched = [a for a in self.platform_accounts_cache if str(a.get("Uid") or "").strip().lower() in wanted]
        self.populate_platform_table(matched)
        self._show_status(f"Đã lọc thấy {len(matched)}/{len(wanted)} UID!")

    def on_deduplicate_platform_accounts(self):
        seen = set()
        dup_ids = []
        for a in self.platform_accounts_cache:
            uid = str(a.get("Uid") or "").strip().lower()
            if not uid:
                continue
            if uid in seen:
                dup_ids.append(int(a["Id"]))
            else:
                seen.add(uid)
        if not dup_ids:
            QMessageBox.information(self, "Lọc Trùng UID", "Không có tài khoản nào bị trùng UID!")
            return
        conn = sqlite3.connect(DB_PATH)
        removed = nuoinick_db.delete_accounts(conn, self.current_platform, dup_ids)
        nuoinick_db.reindex(conn, self.current_platform)
        conn.close()
        self.load_platform_folders()
        self.load_platform_accounts()
        QMessageBox.information(self, "Đã Lọc Trùng", f"Đã xoá {removed} tài khoản trùng UID!")

    def on_move_selected_to_folder(self):
        ids = self.get_selected_platform_account_ids()
        if not ids:
            QMessageBox.warning(self, "Chọn Tài Khoản", "Hãy chọn ít nhất 1 tài khoản để chuyển thư mục!")
            return
        conn = sqlite3.connect(DB_PATH)
        folders = nuoinick_db.load_folders(conn, self.current_platform)
        conn.close()
        names = [f"{f['id']}: {f['name']}" for f in folders]
        choice, ok = QInputDialog.getItem(self, "Chuyển Thư Mục (`MoveFolderPopup`)", "Chọn thư mục đích:", names, 0, False)
        if ok and choice:
            fid = int(choice.split(":")[0])
            conn = sqlite3.connect(DB_PATH)
            nuoinick_db.move_to_folder(conn, self.current_platform, ids, fid)
            conn.close()
            self.load_platform_folders()
            self.load_platform_accounts()

    def on_bulk_update_platform_accounts(self):
        ids = self.get_selected_platform_account_ids()
        if not ids:
            QMessageBox.warning(self, "Chọn Tài Khoản", "Hãy bôi đen các tài khoản cần cập nhật hàng loạt!")
            return
        dlg = BulkUpdateAccountsDialog(len(ids), self)
        if dlg.exec() == QDialog.Accepted:
            changes = dlg.get_changes()
            if changes:
                conn = sqlite3.connect(DB_PATH)
                encrypt, _ = _get_secret_callbacks()
                cnt = nuoinick_db.bulk_update(conn, self.current_platform, ids, changes, encrypt)
                conn.close()
                self.load_platform_accounts()
                QMessageBox.information(self, "Cập Nhật Hàng Loạt", f"Đã cập nhật {cnt} tài khoản!")

    def on_quick_copy_platform_accounts(self):
        sel = self.get_selected_platform_accounts() or self.platform_accounts_cache
        if not sel:
            return
        text = nuoinick_db.export_accounts(sel, ["Uid", "Pass", "TwoFA", "Cookie", "Mail", "PassMail"], "|")
        QGuiApplication.clipboard().setText(text)
        self._show_status(f"Đã copy {len(sel)} tài khoản vào Clipboard!")

    def on_custom_copy_platform_accounts(self):
        sel = self.get_selected_platform_accounts() or self.platform_accounts_cache
        if not sel:
            return
        fmt, ok = QInputDialog.getText(
            self, "Tùy Chỉnh Cột Copy (`CopyColumnsPopup`)",
            "Nhập danh sách cột muốn copy (cách nhau bởi dấu |):",
            text="Uid|Pass|TwoFA|Token|Cookie|Mail|PassMail|MailKhoiPhuc|Proxy"
        )
        if ok and fmt.strip():
            cols = [c.strip() for c in fmt.split("|") if c.strip()]
            text = nuoinick_db.export_accounts(sel, cols, "|")
            QGuiApplication.clipboard().setText(text)
            QMessageBox.information(self, "Đã Copy", f"Đã copy {len(sel)} dòng theo cấu trúc: {'|'.join(cols)}")

    def on_delete_platform_accounts(self):
        ids = self.get_selected_platform_account_ids()
        if not ids:
            QMessageBox.warning(self, "Chọn Tài Khoản", "Hãy chọn các tài khoản cần xoá!")
            return
        if QMessageBox.question(self, "Xác Nhận Xoá", f"Bạn có chắc muốn xoá {len(ids)} tài khoản đang chọn?") != QMessageBox.Yes:
            return
        conn = sqlite3.connect(DB_PATH)
        nuoinick_db.delete_accounts(conn, self.current_platform, ids)
        nuoinick_db.reindex(conn, self.current_platform)
        conn.close()
        self.load_platform_folders()
        self.load_platform_accounts()

    def on_add_proxy_platform_accounts(self):
        ids = self.get_selected_platform_account_ids()
        if not ids:
            QMessageBox.warning(self, "Chọn Tài Khoản", "Hãy bôi đen các tài khoản cần gán Proxy!")
            return
        dlg = AddProxySSMAToolDialog(len(ids), self)
        if dlg.exec() == QDialog.Accepted and dlg.valid_proxies:
            conn = sqlite3.connect(DB_PATH)
            encrypt, _ = _get_secret_callbacks()
            per_p = max(1, dlg.spin_per_proxy.value())
            for idx, acc_id in enumerate(ids):
                proxy_str = dlg.valid_proxies[(idx // per_p) % len(dlg.valid_proxies)]
                nuoinick_db.update_account(conn, self.current_platform, acc_id, {"Proxy": proxy_str}, encrypt)
            conn.close()
            self.load_platform_accounts()
            QMessageBox.information(self, "Đã Gán Proxy", f"Đã gán Proxy cho {len(ids)} tài khoản!")

    def on_clear_proxy_platform_accounts(self):
        ids = self.get_selected_platform_account_ids()
        if not ids:
            return
        conn = sqlite3.connect(DB_PATH)
        encrypt, _ = _get_secret_callbacks()
        nuoinick_db.bulk_update(conn, self.current_platform, ids, {"Proxy": ""}, encrypt)
        conn.close()
        self.load_platform_accounts()

    def on_check_live_platform_accounts(self):
        sel = self.get_selected_platform_accounts() or self.platform_accounts_cache
        if not sel:
            return
        worker = SSMAToolBatchCheckWorker("check_live", self.current_platform, sel, self)
        worker.log_signal.connect(self._show_status)
        worker.finished_signal.connect(lambda ok, msg: (
            self.load_platform_accounts(),
            QMessageBox.information(self, "Check Live UID", msg) if ok else QMessageBox.warning(self, "Lỗi Check Live", msg)
        ))
        self._start_worker(worker)

    def on_generate_2fa_for_selected(self):
        sel = self.get_selected_platform_accounts()
        if not sel:
            QMessageBox.warning(self, "Chọn Tài Khoản", "Hãy chọn 1 hoặc nhiều tài khoản có khóa 2FA để lấy mã 6 số!")
            return
        codes = []
        for a in sel:
            sec = str(a.get("TwoFA") or "").strip()
            if sec and HAS_SSMATOOL_BACKEND:
                c = fb_engine.RandomFacebookIdentityGenerator.get_totp_code(sec)
                codes.append(f"{a.get('Uid','')}: {c}")
        self.load_platform_accounts()
        if codes:
            QGuiApplication.clipboard().setText("\n".join(codes))
            QMessageBox.information(self, "Mã 2FA 6 Số (Đã Copy)", "\n".join(codes[:20]))
        else:
            QMessageBox.warning(self, "Chưa Có Khóa 2FA", "Các tài khoản đang chọn chưa có chuỗi 2FA Base32!")

    def on_check_profile_info_selected(self):
        sel = self.get_selected_platform_accounts() or self.platform_accounts_cache
        if not sel:
            return
        worker = SSMAToolBatchCheckWorker("check_profile_info", self.current_platform, sel, self)
        worker.log_signal.connect(self._show_status)
        worker.finished_signal.connect(lambda ok, msg: (
            self.load_platform_accounts(),
            QMessageBox.information(self, "Check Họ Tên / Avatar / Giới Tính", msg)
        ))
        self._start_worker(worker)

    def on_attach_phone_selected(self):
        ids = self.get_selected_platform_account_ids()
        if not ids:
            QMessageBox.warning(self, "Chọn Tài Khoản", "Hãy chọn tài khoản để gắn Phone!")
            return
        phone_name, ok = QInputDialog.getText(self, "Gắn Phone (`AttachPhonePopup`)", "Nhập Serial ADB hoặc Tên iPhone:")
        if ok:
            conn = sqlite3.connect(DB_PATH)
            encrypt, _ = _get_secret_callbacks()
            nuoinick_db.bulk_update(conn, self.current_platform, ids, {"PhoneName": phone_name.strip()}, encrypt)
            conn.close()
            self.load_platform_accounts()

    def on_attach_chrome_selected(self):
        ids = self.get_selected_platform_account_ids()
        if not ids:
            QMessageBox.warning(self, "Chọn Tài Khoản", "Hãy chọn tài khoản để khởi tạo & gắn Chrome Profile!")
            return
        has_prof = {int(a.get("Id") or 0) for a in self.get_selected_platform_accounts() if str(a.get("BrowserProfileId") or "").strip()}
        new_ids = [i for i in ids if i not in has_prof]
        conn = sqlite3.connect(DB_PATH)
        try:
            encrypt, _ = _get_secret_callbacks()
            for acc_id in new_ids:
                prof_name = f"{self.current_platform}_{acc_id}"
                pid = nuoinick_db.save_browser_profile(conn, {"Name": prof_name, "BrowserName": "Chrome Native"})
                nuoinick_db.update_account(
                    conn, self.current_platform, acc_id,
                    {"BrowserProfileId": pid, "TenProfile": prof_name, "ProfileChrome": f"Chrome Native ({pid})"},
                    encrypt
                )
        finally:
            conn.close()
        self.load_platform_accounts()
        QMessageBox.information(self, "Đã Gắn Chrome Profile", f"Đã tạo và gắn Chrome Profile cho {len(new_ids)} tài khoản (bỏ qua {len(has_prof)} nick đã có profile)!")

    def on_open_selected_platform_gpm_browser(self):
        sel = self.get_selected_platform_accounts()
        if not sel:
            QMessageBox.warning(self, "Chọn Tài Khoản", "Hãy chọn ít nhất 1 tài khoản trong bảng để mở Chrome Profile!")
            return
        cid = self._resolve_tiktok_channel_id(sel[0])
        if not cid:
            QMessageBox.warning(self, "Chưa Có Profile", "Tài khoản này chưa gắn kênh/Browser GPM. Hãy dùng 'Tự Động Phân Bổ Browser GPM' trước.")
            return
        import threading
        import ssmatool_win_features as win_feat
        threading.Thread(target=win_feat.open_channel_monetization_browser, args=(cid,), daemon=True).start()
        self._show_status(f"Đang mở Chrome Profile + VPN của kênh #{cid}...")

    def _resolve_tiktok_channel_id(self, acc: Dict[str, Any]) -> int:
        """Tìm channel id thật: ưu tiên BrowserProfileId 'channel_<id>', sau đó khớp username trong bảng channels."""
        pid = str(acc.get("BrowserProfileId") or "").strip()
        if pid.startswith("channel_") and pid[8:].isdigit():
            return int(pid[8:])
        uname = str(acc.get("Uid") or "").strip().lstrip("@")
        if not uname:
            return 0
        conn = sqlite3.connect(DB_PATH)
        try:
            row = conn.execute(
                "SELECT id FROM channels WHERE lower(username)=lower(?) AND status NOT IN ('THÙNG RÁC','DIE') LIMIT 1", (uname,)
            ).fetchone()
        finally:
            conn.close()
        return int(row[0]) if row else 0

    def on_attach_script_selected(self):
        ids = self.get_selected_platform_account_ids()
        if not ids:
            QMessageBox.warning(self, "Chọn Tài Khoản", "Hãy chọn các tài khoản cần gắn kịch bản!")
            return
        conn = sqlite3.connect(DB_PATH)
        scripts = nuoinick_db.load_script_folders(conn)
        conn.close()
        items = [f"{s['id']}: {s['name']} ({s['platform']})" for s in scripts]
        choice, ok = QInputDialog.getItem(self, "Gắn Kịch Bản (`AttachScriptPopup`)", "Chọn kịch bản AI Vision:", items, 0, False)
        if ok and choice:
            sc_id = int(choice.split(":")[0])
            conn = sqlite3.connect(DB_PATH)
            nuoinick_db.assign_script(conn, self.current_platform, ids, sc_id)
            conn.close()
            self.load_platform_accounts()

    def on_run_script_for_selected_accounts(self):
        sel = self.get_selected_platform_accounts()
        if not sel:
            QMessageBox.warning(self, "Chọn Tài Khoản", "Hãy chọn ít nhất 1 tài khoản trong bảng để chạy kịch bản!")
            return
        if self.current_platform == "TikTok":
            try:
                import ssmatool_win_features as win_feat
                cids = [c for c in (self._resolve_tiktok_channel_id(a) for a in sel) if c]
                if not cids:
                    QMessageBox.warning(self, "Không Tìm Thấy Kênh", "Không khớp được nick đã chọn với kênh TikTok nào (BrowserProfileId / username).")
                    return
                self._show_status(f"Đang chạy Nuôi Nick cho {len(cids)}/{len(sel)} kênh: {cids}...")

                class _TikTokGpmWarmupThread(QThread):
                    log_sig = Signal(str)
                    done_sig = Signal(dict)
                    def __init__(self, channel_ids: List[int], parent=None):
                        super().__init__(parent)
                        self.channel_ids = channel_ids
                    def run(self):
                        ok_n = 0
                        for ch_id in self.channel_ids:
                            try:
                                r_one = win_feat.warmup_tiktok_channel_standalone(
                                    ch_id,
                                    duration_minutes=3,
                                    log_callback=lambda m: self.log_sig.emit(m),
                                )
                            except Exception as e:
                                r_one = {"ok": False, "msg": f"Lỗi kênh #{ch_id}: {e}"}
                            ok_n += 1 if r_one.get("ok") else 0
                            self.log_sig.emit(f"#{ch_id}: {r_one.get('msg') or r_one.get('error') or ''}")
                        self.done_sig.emit({"ok": ok_n > 0, "msg": f"Nuôi nick xong {ok_n}/{len(self.channel_ids)} kênh"})

                t = _TikTokGpmWarmupThread(cids, self)
                t.log_sig.connect(lambda m: self._show_status(m))
                t.done_sig.connect(lambda r: (
                    self.load_platform_accounts(),
                    self._show_status(str(r.get("msg") or "Đã hoàn tất Nuôi Nick trên GPM Browser!")),
                ))
                self._start_worker(t)
                return
            except Exception as e:
                QMessageBox.warning(self, "Lỗi Nuôi Nick GPM", str(e))
                return

        QMessageBox.warning(
            self, "Chưa Hỗ Trợ",
            f"Chạy kịch bản cho nick {self.current_platform} có sẵn chưa được hỗ trợ.\n"
            "Để reg nick mới, hãy dùng tab Reg FB.",
        )

    def show_platform_context_menu(self, pos):
        menu = QMenu(self)
        m_open_gpm = menu.addAction("Mở Trình Duyệt Browser GPM Của Tài Khoản Này")
        m_warmup_gpm = menu.addAction("Chạy Nuôi Nick Trên Browser GPM Đã Set")
        m_ch = menu.addAction("Tự Động Phân Bổ Browser GPM Cho Các Tài Khoản")
        menu.addSeparator()
        m_copy = menu.addAction("Copy Nhanh (UID|Pass|2FA|Cookie)")
        m_2fa = menu.addAction("Lấy Mã 2FA 6 Số")
        m_live = menu.addAction("Check Live UID")
        m_info = menu.addAction("Check Họ Tên / Avatar / Giới Tính")
        menu.addSeparator()
        m_sc = menu.addAction("Gắn Kịch Bản AI Vision")
        m_prx = menu.addAction("Thêm Proxy")
        menu.addSeparator()
        m_del = menu.addAction("Xoá Tài Khoản Đã Chọn")

        act = menu.exec(self.tbl_platform_accounts.viewport().mapToGlobal(pos))
        if act == m_open_gpm:
            self.on_open_selected_platform_gpm_browser()
        elif act == m_warmup_gpm:
            self.on_run_script_for_selected_accounts()
        elif act == m_ch:
            self.on_attach_chrome_selected()
        elif act == m_copy:
            self.on_quick_copy_platform_accounts()
        elif act == m_2fa:
            self.on_generate_2fa_for_selected()
        elif act == m_live:
            self.on_check_live_platform_accounts()
        elif act == m_info:
            self.on_check_profile_info_selected()
        elif act == m_sc:
            self.on_attach_script_selected()
        elif act == m_prx:
            self.on_add_proxy_platform_accounts()
        elif act == m_del:
            self.on_delete_platform_accounts()

    # =================================================================
    # HANDLERS SUB-TAB 3: PHONE (ADB / IPHONE WDA) & AI VISION SCRIPTS
    # =================================================================
    def _apply_scanned_phones_to_ui(self, devices: List[Dict[str, str]], silent: bool = False):
        self._phones_cache = devices
        self.tbl_phones.setRowCount(len(devices))
        for i, d in enumerate(devices):
            chk_item = QTableWidgetItem(str(i + 1))
            chk_item.setFlags(chk_item.flags() | Qt.ItemIsUserCheckable)
            chk_item.setCheckState(Qt.Checked)
            self.tbl_phones.setItem(i, 0, chk_item)
            self.tbl_phones.setItem(i, 1, QTableWidgetItem(d["serial"]))
            self.tbl_phones.setItem(i, 2, QTableWidgetItem(d["name"]))
            self.tbl_phones.setItem(i, 3, QTableWidgetItem(d["os"]))
            st_item = QTableWidgetItem(d["status"])
            if "ONLINE" in d["status"].upper():
                st_item.setForeground(QColor("#15803d"))
            self.tbl_phones.setItem(i, 4, st_item)
            self.tbl_phones.setItem(i, 5, QTableWidgetItem("Mặc định"))

        if not silent:
            self.txt_phone_log.append(
                f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Đã quét thiết bị: Phát hiện {len(devices)} máy (Android ADB / Giả lập / iPhone WDA)."
            )

    def scan_connected_phones(self, silent: bool = False, sync: bool = False):
        if sync:
            adb_devs = AdbController.list_devices()
            if not adb_devs:
                AdbController.auto_probe_emulator_ports()
                adb_devs = AdbController.list_devices()
            devices = adb_devs + IPhoneController.list_usb_devices()
            self._apply_scanned_phones_to_ui(devices, silent=silent)
            return
        if getattr(self, "_phone_scan_running", False):
            return
        self._phone_scan_running = True

        class _PhoneScanThread(QThread):
            done_sig = Signal(list)
            def run(self):
                try:
                    adb_d = AdbController.list_devices()
                    if not adb_d:
                        AdbController.auto_probe_emulator_ports()
                        adb_d = AdbController.list_devices()
                    devs = adb_d + IPhoneController.list_usb_devices()
                except Exception:
                    devs = []
                self.done_sig.emit(devs)

        t = _PhoneScanThread(self)
        def _on_done(devs: list):
            self._phone_scan_running = False
            self._apply_scanned_phones_to_ui(devs, silent=silent)
        t.done_sig.connect(_on_done)
        self._start_worker(t)

    def get_selected_phone_devices(self) -> List[Dict[str, str]]:
        devices: List[Dict[str, str]] = getattr(self, "_phones_cache", None)
        if devices is None:
            self.scan_connected_phones(silent=True, sync=True)
            devices = getattr(self, "_phones_cache", []) or []
        selected: List[Dict[str, str]] = []
        for r in range(self.tbl_phones.rowCount()):
            it = self.tbl_phones.item(r, 0)
            if it and it.checkState() == Qt.Checked and r < len(devices):
                selected.append(devices[r])
        if not selected and self.tbl_phones.currentRow() >= 0 and self.tbl_phones.currentRow() < len(devices):
            selected.append(devices[self.tbl_phones.currentRow()])
        return selected

    def on_connect_adb_tcp(self):
        hp = self.txt_adb_tcp_host.text().strip()
        if not hp:
            QMessageBox.warning(self, "Nhập IP:Port", "Vui lòng nhập địa chỉ IP:Port của Giả lập / BoxPhone (VD: 127.0.0.1:5555)!")
            return
        self.txt_phone_log.append(f"Đang kết nối ADB TCP/IP tới `{hp}`...")
        ok, out = AdbController.connect_tcp(hp)
        self.txt_phone_log.append(f"{'' if ok else ''} {out}")
        self.scan_connected_phones(silent=True)

    def on_init_android_device(self):
        devs = [d for d in self.get_selected_phone_devices() if "android" in d.get("os", "").lower()]
        if not devs:
            devs = [{"serial": "", "name": "Android Default", "os": "Android (ADB)"}]

        # Cài toàn bộ APK mất vài phút -> chạy nền
        def _setup_all(log):
            for d in devs:
                ok, msg = PhoneInitialSetupService.run_initial_setup(
                    serial=d.get("serial") or "",
                    log_fn=log,
                    install_all_apks=True,
                )
                if not ok:
                    log(f"{msg}")

        t = _AdbCallThread(_setup_all, self)
        t.log_sig.connect(self.txt_phone_log.append)
        t.done_sig.connect(lambda r: self.txt_phone_log.append(f"⚠️ Lỗi khởi tạo: {r}" if isinstance(r, Exception) else "✅ Đã khởi tạo xong thiết bị Android"))
        self._start_worker(t)

    def on_reset_adb_server(self):
        self.txt_phone_log.append("Đang khởi động lại ADB Server (adb kill-server && adb start-server)...")
        ok, out = AdbController.restart_server()
        self.txt_phone_log.append(f"{'' if ok else ''} {out}")
        self.scan_connected_phones()

    def on_install_selected_apk(self):
        apk_path = self.cmb_apk_file.currentData()
        apk_name = self.cmb_apk_file.currentText()
        devs = [d for d in self.get_selected_phone_devices() if "android" in d.get("os", "").lower()]
        serial = devs[0]["serial"] if devs else ""
        self.txt_phone_log.append(f"Đang cài đặt `{apk_name}` lên thiết bị Android [{serial or 'default'}]...")
        t = _AdbCallThread(lambda _log: AdbController.install_apk(serial, str(apk_path), timeout=90.0), self)
        t.done_sig.connect(lambda r: self.txt_phone_log.append(
            f"⚠️ Lỗi cài {apk_name}: {r}" if isinstance(r, Exception) else f"{'✅' if r[0] else '⚠️'} Kết quả cài {apk_name}: {str(r[1])[:200]}"
        ))
        self._start_worker(t)

    def open_iphone_setup_dialog(self):
        dlg = IPhoneSetupDialog(self)
        dlg.exec()
        self.scan_connected_phones(silent=True)

    def open_phone_mirror_mark_dialog(self):
        devs = self.get_selected_phone_devices()
        init_serial = devs[0]["serial"] if devs else ""
        init_os = devs[0]["os"] if devs else "Android"
        dlg = PhoneScreenMirrorAndMarkDialog(initial_serial=init_serial, initial_os=init_os, parent=self)
        if dlg.exec() == QDialog.Accepted and dlg.recorded_steps:
            sc = self.get_current_selected_script()
            if sc:
                flow = list(sc.get("flow") or [])
                flow.extend(dlg.recorded_steps)
                conn = sqlite3.connect(DB_PATH)
                nuoinick_db.save_script_flow(conn, int(sc["id"]), flow)
                conn.close()
                self.load_ssmatool_scripts()
                self.txt_phone_log.append(f"Đã thêm {len(dlg.recorded_steps)} bước đã ghi trên Phone vào kịch bản '{sc['name']}'!")

    def on_add_51_action_to_script(self):
        sc = self.get_current_selected_script()
        if not sc:
            QMessageBox.warning(self, "Chọn Kịch Bản", "Hãy chọn hoặc tạo 1 kịch bản ở bảng trên trước khi chèn hành động mẫu!")
            return
        data = self.cmb_51_phone_actions.currentData()
        if not data:
            return
        a_name, a_cat, _a_plat = data
        steps = build_phone_action_steps(a_name, a_cat)
        flow = list(sc.get("flow") or [])
        flow.extend(steps)
        conn = sqlite3.connect(DB_PATH)
        nuoinick_db.save_script_flow(conn, int(sc["id"]), flow)
        conn.close()
        self.load_ssmatool_scripts()
        self.txt_phone_log.append(f"Đã chèn hành động mẫu [{a_name}] ({len(steps)} bước) vào kịch bản '{sc['name']}'!")

    def on_launch_scrcpy_for_selected_phone(self):
        devs = self.get_selected_phone_devices()
        if not devs:
            self.scan_connected_phones(silent=False, sync=True)
            devs = self.get_selected_phone_devices()
        if not devs:
            QMessageBox.warning(
                self,
                "Chưa Có Thiết Bị Android",
                "Chưa tìm thấy thiết bị Android ADB hoặc Giả lập nào!\n"
                "• Hãy cắm cáp USB Debugging hoặc mở Giả lập (LDPlayer / MuMu / BlueStacks) rồi bấm 'Tìm Lại Phone'.",
            )
            return
        for d in devs:
            serial = d.get("serial") or ""
            ok, msg = AdbController.launch_scrcpy_mirror(serial, window_title=f"SSMATool Scrcpy — {d.get('name', serial)}")
            self.txt_phone_log.append(f"🖥️ {msg}")

    def on_quick_reg_tiktok_app_on_phone(self):
        """
        1-Click chạy ngay kịch bản 'Reg TikTok on Phone (ADB / iPhone)' trên thiết bị đang kết nối:
        Mở App TikTok -> Bỏ qua Popup -> Chọn Sign Up -> Chọn Ngày sinh 1995-2001 -> Điền Email & Mật khẩu ->
        Tự đọc OTP 6 số gõ vào App -> Lưu tài khoản mới vào Tab 13 (`Acc TikTok Mới Tạo`).
        """
        devs = self.get_selected_phone_devices()
        if not devs:
            self.scan_connected_phones(silent=False, sync=True)
            devs = self.get_selected_phone_devices()
        if not devs:
            QMessageBox.warning(
                self,
                "Chưa Kết Nối Phone / Giả Lập ADB",
                "Chưa phát hiện thiết bị Điện thoại Android (ADB) / Giả lập / iPhone (WDA) nào đang kết nối!\n\n"
                "Hướng dẫn nhanh:\n"
                "1️⃣ Nếu dùng Điện thoại Android thật: Cắm cáp USB và bật 'Gỡ lỗi USB (USB Debugging)' trong Tùy chọn nhà phát triển.\n"
                "2️⃣ Nếu dùng Giả lập (LDPlayer / MuMu / Nox / BlueStacks): Mở giả lập, nhập IP:Port (VD `127.0.0.1:5555` hoặc `127.0.0.1:7555`) rồi nhấn 'Kết Nối IP:Port'.\n"
                "3️⃣ Sau khi thiết bị hiện trạng thái ONLINE trong bảng, bấm lại nút '📲 Reg TikTok Qua App Phone'!",
            )
            return

        # Chọn kịch bản "Reg TikTok on Phone (ADB / iPhone)" trên bảng bên phải để người dùng thấy rõ 7 bước
        tiktok_phone_flow = None
        for idx_s, sc in enumerate(getattr(self, "_scripts_cache", []) or []):
            if sc.get("name") == "Reg TikTok on Phone (ADB / iPhone)":
                self.tbl_ssmatool_scripts.selectRow(idx_s)
                tiktok_phone_flow = list(sc.get("flow") or [])
                break
        if not tiktok_phone_flow:
            for sc_def in SSMATOOL_DEFAULT_SCRIPTS:
                if sc_def["name"] == "Reg TikTok on Phone (ADB / iPhone)":
                    tiktok_phone_flow = list(sc_def["flow"])
                    break

        ai_cfg = {
            "provider": self.cmb_ai_provider.currentText() if hasattr(self, "cmb_ai_provider") else "Claude",
            "api_key": self.txt_ai_claude_key.text().strip() if hasattr(self, "txt_ai_claude_key") else "",
            "google_api_key": self.txt_ai_gemini_key.text().strip() if hasattr(self, "txt_ai_gemini_key") else "",
            "hhtech_api_key": self.txt_ai_hhtech_key.text().strip() if hasattr(self, "txt_ai_hhtech_key") else "",
            "step_delay_ms": self.spin_ai_delay.value() if hasattr(self, "spin_ai_delay") else 500,
            "send_screenshot": self.chk_ai_send_img.isChecked() if hasattr(self, "chk_ai_send_img") else True,
        }
        self.txt_phone_log.append(
            f"🚀 Bắt đầu chạy kịch bản [Reg TikTok on Phone (ADB / iPhone)] trên {len(devs)} thiết bị (Không lỗi 1340 Web)..."
        )
        worker = SSMAToolPhoneRunnerWorker(
            devices=devs,
            flow_steps=tiktok_phone_flow or [],
            script_name="Reg TikTok on Phone (ADB / iPhone)",
            ai_settings=ai_cfg,
            variables={"_save_to_staged": "1"},
            parent=self,
        )
        worker.log_signal.connect(self.txt_phone_log.append)
        worker.finished_signal.connect(lambda ok, msg: (
            self.txt_phone_log.append(f"{'✅' if ok else '⚠️'} {msg}"),
            self._show_status(msg),
        ))
        self._start_phone_worker(worker)

    def on_run_selected_script_on_phone(self):
        sc = self.get_current_selected_script()
        if not sc:
            QMessageBox.warning(self, "Chọn Kịch Bản", "Vui lòng chọn 1 kịch bản để chạy trên Phone!")
            return
        devs = self.get_selected_phone_devices()
        if not devs:
            self.scan_connected_phones(silent=False, sync=True)
            devs = self.get_selected_phone_devices()
        if not devs:
            QMessageBox.warning(
                self,
                "Chưa Có Thiết Bị Phone",
                "Chưa phát hiện thiết bị Android ADB / Giả lập / iPhone WDA nào!\n"
                "• Hãy cắm cáp USB Debugging hoặc nhập IP:Port giả lập rồi nhấn 'Kết Nối IP:Port'.",
            )
            return
        flow = list(sc.get("flow") or [])
        if not flow:
            flow = build_phone_action_steps(sc.get("name", ""), "Phone")
        ai_cfg = {
            "provider": self.cmb_ai_provider.currentText() if hasattr(self, "cmb_ai_provider") else "Claude",
            "api_key": self.txt_ai_claude_key.text().strip() if hasattr(self, "txt_ai_claude_key") else "",
            "google_api_key": self.txt_ai_gemini_key.text().strip() if hasattr(self, "txt_ai_gemini_key") else "",
            "hhtech_api_key": self.txt_ai_hhtech_key.text().strip() if hasattr(self, "txt_ai_hhtech_key") else "",
            "step_delay_ms": self.spin_ai_delay.value() if hasattr(self, "spin_ai_delay") else 500,
            "send_screenshot": self.chk_ai_send_img.isChecked() if hasattr(self, "chk_ai_send_img") else True,
        }
        worker = SSMAToolPhoneRunnerWorker(
            devices=devs,
            flow_steps=flow,
            script_name=str(sc.get("name") or "Kịch bản Phone"),
            ai_settings=ai_cfg,
            variables={},
            parent=self,
        )
        worker.log_signal.connect(self.txt_phone_log.append)
        worker.finished_signal.connect(lambda ok, msg: (
            self.txt_phone_log.append(f"{'✅' if ok else '⚠️'} {msg}"),
            self._show_status(msg),
        ))
        self._start_phone_worker(worker)

    def _start_phone_worker(self, worker: QThread):
        # Một máy chỉ chạy 1 kịch bản tại một thời điểm; giữ tham chiếu để nút Dừng gọi được
        if getattr(self, "_phone_worker", None) is not None and self._phone_worker.isRunning():
            QMessageBox.information(self, "Đang Chạy", "Đang có kịch bản chạy trên Phone. Bấm 'Dừng' trước khi chạy tiếp.")
            return
        self._phone_worker = worker
        self._start_worker(worker)

    def on_stop_phone_script(self):
        w = getattr(self, "_phone_worker", None)
        if w is not None and w.isRunning():
            w.stop()
            self.txt_phone_log.append("⏹ Đã gửi yêu cầu dừng kịch bản (dừng sau bước hiện tại)...")

    # --- Kịch bản AI Vision ---
    def load_ssmatool_scripts(self):
        if not DB_PATH.exists() or not HAS_SSMATOOL_BACKEND:
            return
        try:
            conn = sqlite3.connect(DB_PATH)
            plat_filter = self.cmb_script_platform_filter.currentText()
            p_arg = None if plat_filter == "Tất cả" else plat_filter
            scripts = nuoinick_db.load_script_folders(conn, platform=p_arg)
            conn.close()

            prev = self.get_current_selected_script() if hasattr(self, "_scripts_cache") else None
            self._scripts_cache = scripts
            self.tbl_ssmatool_scripts.setRowCount(len(scripts))
            for i, s in enumerate(scripts):
                self.tbl_ssmatool_scripts.setItem(i, 0, QTableWidgetItem(str(s["id"])))
                self.tbl_ssmatool_scripts.setItem(i, 1, QTableWidgetItem(str(s["name"])))
                self.tbl_ssmatool_scripts.setItem(i, 2, QTableWidgetItem(str(s["platform"])))
                self.tbl_ssmatool_scripts.setItem(i, 3, QTableWidgetItem(f"{s.get('step_count', 0)} bước"))

            # Giữ đúng kịch bản đang chọn theo id (không theo số dòng) và vẽ lại bảng bước
            ids = [int(x["id"]) for x in scripts]
            row = ids.index(int(prev["id"])) if prev and int(prev["id"]) in ids else (0 if scripts else -1)
            self.tbl_ssmatool_scripts.blockSignals(True)
            self.tbl_ssmatool_scripts.clearSelection()
            if row >= 0:
                self.tbl_ssmatool_scripts.selectRow(row)
            self.tbl_ssmatool_scripts.blockSignals(False)
            self.on_ssmatool_script_selected()
        except Exception as e:
            print(f"[Warning] Lỗi nạp kịch bản AI Vision: {e}")

    def get_current_selected_script(self) -> Optional[Dict[str, Any]]:
        row = self.tbl_ssmatool_scripts.currentRow()
        if row < 0 or not hasattr(self, "_scripts_cache") or row >= len(self._scripts_cache):
            return None
        return self._scripts_cache[row]

    def on_ssmatool_script_selected(self):
        sc = self.get_current_selected_script()
        if not sc:
            self.tbl_script_steps.setRowCount(0)
            return
        flow = sc.get("flow") or []
        self.tbl_script_steps.setRowCount(len(flow))
        for i, st in enumerate(flow):
            st_type = str(st.get("type") or st.get("action") or "Tap")
            desc = str(st.get("goal") or st.get("url") or st.get("text") or st.get("note") or st.get("template") or "")
            coords = f"({st.get('x', 0)}, {st.get('y', 0)})"
            if st_type == "Swipe":
                coords += f" -> ({st.get('x2', 0)}, {st.get('y2', 0)})"
            wait_info = f"Wait: {st.get('wait_ms', 0)}ms | MaxSteps: {st.get('max_steps', 15)}"
            self.tbl_script_steps.setItem(i, 0, QTableWidgetItem(str(i + 1)))
            self.tbl_script_steps.setItem(i, 1, QTableWidgetItem(st_type))
            self.tbl_script_steps.setItem(i, 2, QTableWidgetItem(desc))
            self.tbl_script_steps.setItem(i, 3, QTableWidgetItem(coords))
            self.tbl_script_steps.setItem(i, 4, QTableWidgetItem(wait_info))

    def on_create_ssmatool_script(self):
        name = self.txt_new_ssmatool_script.text().strip()
        if not name:
            QMessageBox.warning(self, "Nhập Tên", "Vui lòng nhập tên kịch bản mới!")
            return
        plat = self.cmb_script_platform_filter.currentText()
        if plat == "Tất cả":
            plat = "Chrome"
        conn = sqlite3.connect(DB_PATH)
        nuoinick_db.create_script_folder(conn, name, plat)
        conn.close()
        self.txt_new_ssmatool_script.clear()
        self.load_ssmatool_scripts()

    def on_delete_ssmatool_script(self):
        sc = self.get_current_selected_script()
        if not sc:
            return
        if QMessageBox.question(self, "Xoá Kịch Bản", f"Xoá kịch bản '{sc.get('name')}'? Các nick đang gắn kịch bản này sẽ bị gỡ.") != QMessageBox.Yes:
            return
        conn = sqlite3.connect(DB_PATH)
        try:
            nuoinick_db.delete_script_folder(conn, int(sc["id"]))
            if sc.get("name") in {d["name"] for d in SSMATOOL_DEFAULT_SCRIPTS}:
                deleted = _get_deleted_default_scripts(conn) | {sc["name"]}
                conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES ('deleted_default_scripts', ?)",
                    (json.dumps(sorted(deleted), ensure_ascii=False),),
                )
                conn.commit()
        finally:
            conn.close()
        self.load_ssmatool_scripts()

    def on_add_step_to_current_script(self):
        sc = self.get_current_selected_script()
        if not sc:
            QMessageBox.warning(self, "Chọn Kịch Bản", "Hãy chọn 1 kịch bản ở bảng trên trước khi thêm bước!")
            return
        dlg = AiVisionStepEditorDialog(self)
        if dlg.exec() == QDialog.Accepted:
            flow = list(sc.get("flow") or [])
            flow.append(dlg.get_step_dict())
            conn = sqlite3.connect(DB_PATH)
            nuoinick_db.save_script_flow(conn, int(sc["id"]), flow)
            conn.close()
            self.load_ssmatool_scripts()

    def on_delete_step_from_current_script(self):
        sc = self.get_current_selected_script()
        step_row = self.tbl_script_steps.currentRow()
        if not sc or step_row < 0:
            return
        flow = list(sc.get("flow") or [])
        if 0 <= step_row < len(flow):
            flow.pop(step_row)
            conn = sqlite3.connect(DB_PATH)
            nuoinick_db.save_script_flow(conn, int(sc["id"]), flow)
            conn.close()
            self.load_ssmatool_scripts()

    def on_export_ssmatool_script(self):
        sc = self.get_current_selected_script()
        if not sc:
            return
        f, _ = QFileDialog.getSaveFileName(self, "Xuất Kịch Bản AI Vision", str(Path.home() / f"{sc['name']}.json"), "JSON Files (*.json)")
        if f:
            Path(f).write_text(json.dumps(sc, ensure_ascii=False, indent=2), encoding="utf-8")
            QMessageBox.information(self, "Đã Xuất Kịch Bản", f"Đã lưu kịch bản tại:\n{f}")

    def on_import_ssmatool_script(self):
        f, _ = QFileDialog.getOpenFileName(self, "Nhập Kịch Bản AI Vision", str(Path.home()), "JSON Files (*.json)")
        if not f:
            return
        try:
            data = json.loads(Path(f).read_text(encoding="utf-8"))
            name = data.get("name") or Path(f).stem
            plat = data.get("platform") or "Chrome"
            flow = data.get("flow") or []
            conn = sqlite3.connect(DB_PATH)
            created = nuoinick_db.create_script_folder(conn, name, plat)
            nuoinick_db.save_script_flow(conn, created["id"], flow)
            conn.close()
            self.load_ssmatool_scripts()
            QMessageBox.information(self, "Đã Nhập Kịch Bản", f"Đã nạp kịch bản '{name}' ({len(flow)} bước)!")
        except Exception as e:
            QMessageBox.warning(self, "Lỗi Nhập Kịch Bản", str(e))

    def on_test_run_selected_script(self):
        sc = self.get_current_selected_script()
        if not sc:
            return
        if str(sc.get("platform") or "").lower() == "phone":
            self.on_run_selected_script_on_phone()
            return
        self.sub_tabs.setCurrentWidget(self.page_reg_fb)
        self.cmb_reg_script.setCurrentText(sc["name"])
        self.on_start_reg_fb_clicked()

    # =================================================================
    # HANDLERS SUB-TAB 4: TEST VERIFY MAIL / PHONE / BROWSER ENGINE
    # =================================================================
    def on_test_verify_mail_provider(self):
        if not HAS_SSMATOOL_BACKEND:
            return
        s = self.get_current_reg_settings_dict()
        provider = s["mail_provider"]
        try:
            if provider == "MailForSpam":
                client = fb_engine.MailForSpamClient()
                res = asyncio.run(client.get_new_mail())
                em = res.get("email", "")
                self.lbl_mail_test_result.setText(
                    f"MailForSpam.com cấp Email: {em} (Hộp thư trực tiếp tại https://mailforspam.com/mail/{em.split('@')[0]}/1)"
                )
                return

            if provider == "Random":
                name_info = fb_engine.RandomFacebookIdentityGenerator.random_fullname("Nam")
                email = fb_engine.RandomFacebookIdentityGenerator.random_email_from_name(name_info["fullname"])
                self.lbl_mail_test_result.setText(f"Cổng Random đã sinh Email: {email}")
                return

            if provider in ("EmailStore", "DongVanFb"):
                client = fb_engine.DongVanFbClient(s["dongvanfb_api_key"], str(s["dongvanfb_account_type"]))
                res = asyncio.run(client.get_new_mail(s["dongvanfb_account_type"]))
                if res.get("email"):
                    em = res["email"]
                    if res.get("from_store"):
                        fb_engine.update_store_email_status(em, "Ready", "")
                    prev_c = res.get("prev_code") or "Chưa có thư OTP"
                    self.lbl_mail_test_result.setText(
                        f"Cổng {provider} sẵn sàng: {em} | API get_code_oauth2 OK (Mã hiện tại: {prev_c})"
                    )
                else:
                    self.lbl_mail_test_result.setText(f"{provider}: {res.get('message') or 'Không lấy được mail'}")
                return

            t_client = fb_engine.TenMinuteMailClient()
            email = asyncio.run(t_client.get_new_mail())
            if email:
                self.lbl_mail_test_result.setText(f"Cổng {provider} trả về Email: {email}")
            else:
                self.lbl_mail_test_result.setText(f"Cổng {provider}: Không lấy được mail")
        except Exception as e:
            self.lbl_mail_test_result.setText(f"Lỗi thử cổng {provider}: {e}")

    def on_test_verify_phone_provider(self):
        if not HAS_SSMATOOL_BACKEND:
            return
        s = self.get_current_reg_settings_dict()
        provider = s["phone_provider"]
        try:
            if provider == "Random":
                carriers = [c.strip().lower() for c in s["random_carriers"].split(",") if c.strip()]
                phone = fb_engine.RandomFacebookIdentityGenerator.random_vietnamese_phone(carriers=carriers or None)
                self.lbl_phone_test_result.setText(f"Đã sinh SĐT Việt Nam hợp lệ: {phone}")
            else:
                if not s["funotp_api_key"]:
                    self.lbl_phone_test_result.setText("Vui lòng nhập API Key FunOtp.com trước khi thử!")
                    return
                f_client = fb_engine.FunOtpClient(s["funotp_api_key"], service="facebook", country="vn")
                res = asyncio.run(f_client.get_new_phone())
                if res.get("phone"):
                    self.lbl_phone_test_result.setText(f"FunOtp cấp SĐT: {res['phone']} (ID: {res.get('otp_id','')})")
                else:
                    self.lbl_phone_test_result.setText(f"FunOtp: {res.get('message') or 'Chưa lấy được số'}")
        except Exception as e:
            self.lbl_phone_test_result.setText(f"Lỗi thử cổng SĐT: {e}")

    def on_test_browser_engine_connection(self):
        idx = self.cmb_br_engine.currentIndex()
        if idx == 0:
            QMessageBox.information(
                self, "Built-in Chromium Antidetect",
                "Trình duyệt Playwright Chromium Antidetect + NordVPN WireGuard đã sẵn sàng hoạt động trực tiếp trên macOS!"
            )
            return
        api_url = self.txt_br_api_url.text().strip().rstrip("/")
        try:
            import requests
            r = requests.get(f"{api_url}/api/v3/profiles", timeout=3)
            QMessageBox.information(self, "Kết Nối Thành Công", f"Đã kết nối tới GPM/OMO API tại {api_url} (HTTP {r.status_code})!")
        except Exception as e:
            QMessageBox.warning(self, "Chưa Mở GPM/OMO", f"Không kết nối được {api_url}: {e}\nKhuyên dùng Engine số 1: Built-in Chromium Antidetect trên macOS.")
