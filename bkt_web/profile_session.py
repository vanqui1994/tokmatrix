"""Khoá, mở và lưu phiên Chrome profile của từng kênh TikTok.

Mọi chỗ mở profile (đăng, lưu phiên, CLI) đi qua đây để dùng chung một binary
Chrome, một bộ tham số và một khoá theo kênh. Không bao giờ kill Chrome đang mở
tay, trừ `terminate_external_chrome` do người bấm "Lưu phiên" gọi.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import signal
import sqlite3
import subprocess
import tarfile
import threading
import time
import sys
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Tuple

try:
    from bkt_web.db_utils import connect_db
    from bkt_web import profile_factory, vpn_manager
    from bkt_web.security import SecretStore
except ImportError:
    from db_utils import connect_db
    import profile_factory
    import vpn_manager
    from security import SecretStore

logger = logging.getLogger("profile_session")

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "bkt_channels.db"
BACKUP_DIR = BASE_DIR / "storage" / "profile_backups"
SECRET_STORE = SecretStore(BASE_DIR / ".secret.key")
CACHE_DIRS = ("Cache", "Code Cache", "GPUCache")
SINGLETON_FILES = ("SingletonLock", "SingletonCookie", "SingletonSocket")
# Giá trị cũ của fetch_tiktok_videos_real / fetch_tiktok_notifications_real, giữ nguyên.
LEGACY_SCAN_USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

_locks: Dict[int, threading.Lock] = {}
_guard = threading.Lock()
_busy: Dict[int, Dict[str, Any]] = {}


class ProfileBusy(Exception):
    def __init__(self, reason: str, pid: int = 0):
        self.reason, self.pid = reason, pid
        super().__init__("Profile đang bận: " + reason)


class ProfileMissing(Exception):
    pass


@contextmanager
def _db(db_path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    # `with sqlite3.connect()` chỉ commit/rollback, không đóng kết nối.
    conn = connect_db(db_path or DB_PATH)
    try:
        yield conn
    finally:
        conn.close()


def get_setting(key: str, default: str = "", db_path: Optional[Path] = None) -> str:
    try:
        with _db(db_path) as conn:
            row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default
    except Exception:
        return default


def set_setting(key: str, value: Any, db_path: Optional[Path] = None) -> None:
    with _db(db_path) as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )
        conn.commit()


def _pdir(channel_id: int) -> Optional[Path]:
    try:
        with _db() as conn:
            row = conn.execute("SELECT profile_dir FROM channels WHERE id=?", (channel_id,)).fetchone()
        raw = (row[0] if row and row[0] else "").strip()
        cands = [BASE_DIR / "profiles" / f"channel_{channel_id}"]
        if sys.platform != "win32":
            for mp in (
                Path("/Users/quinguyen/Code/SSMATool Tiktok/bkt_web/profiles") / f"channel_{channel_id}",
                Path("/Users/quinguyen/Code/SSMATool/bkt_web/profiles") / f"channel_{channel_id}",
            ):
                if mp.parent.is_dir() and mp not in cands:
                    cands.insert(0, mp)
        if raw and (sys.platform != "win32" or not raw.startswith("/Users/")):
            p_raw = Path(raw)
            if p_raw.is_dir() or (sys.platform != "win32" and p_raw.parent.is_dir()):
                if p_raw not in cands:
                    cands.insert(0, p_raw)
        # Ưu tiên thư mục profile có sẵn khoá Ticket Guard ECDSA mới nhất trong Local Storage (tránh lỗi 1104 / 3002284)
        best_p = cands[0]
        best_mtime = -1.0
        for cp in cands:
            ldb = cp / "Default" / "Local Storage" / "leveldb"
            if ldb.is_dir():
                try:
                    mt = ldb.stat().st_mtime
                    if mt > best_mtime:
                        best_mtime = mt
                        best_p = cp
                except Exception:
                    pass
        best_p.mkdir(parents=True, exist_ok=True)
        if raw != str(best_p):
            with _db() as conn:
                conn.execute("UPDATE channels SET profile_dir=? WHERE id=?", (str(best_p), channel_id))
                conn.commit()
        return best_p
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Khoá
# ---------------------------------------------------------------------------

def _chrome_cmdline(pid: int) -> str:
    try:
        import psutil
        return " ".join(psutil.Process(pid).cmdline())
    except Exception:
        if sys.platform == "win32":
            return ""
        try:
            return subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout
        except Exception:
            return ""


def get_resident_session(p_dir: Optional[Path]) -> Optional[Dict[str, Any]]:
    """Kiểm tra phiên Chrome CDP + VPN ngầm của kênh còn sống không (giữ tiến trình xuyên suốt, không login lại)."""
    if not p_dir:
        return None
    res_file = Path(p_dir) / "resident_session.json"
    if not res_file.is_file():
        return None
    try:
        info = json.loads(res_file.read_text(encoding="utf-8") or "{}")
        cdp_port = int(info.get("cdp_port") or 0)
        chrome_pid = int(info.get("chrome_pid") or 0)
        socks_port = int(info.get("socks_port") or 0)
        if cdp_port <= 0 or chrome_pid <= 0:
            return None
        if sys.platform != "win32":
            try:
                os.kill(chrome_pid, 0)
            except OSError:
                return None
        if socks_port <= 0 or not vpn_manager.is_port_listening(socks_port):
            return None
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json/version", timeout=1.5) as resp:
            if resp.status == 200:
                return info
    except Exception:
        return None
    return None


def kill_profile_chrome_tree(p_dir: Optional[Path], root_pid: int = 0) -> int:
    """Kill triệt để toàn bộ process tree của Chrome/Helper/Crashpad thuộc profile `p_dir` hoặc `root_pid`."""
    pids_to_grab = set()
    if root_pid > 0:
        pids_to_grab.add(int(root_pid))

    norm_dir = ""
    prof_tail = ""
    res_file = None
    if p_dir:
        p_path = Path(p_dir)
        res_file = p_path / "resident_session.json"
        if res_file.is_file():
            try:
                info = json.loads(res_file.read_text(encoding="utf-8") or "{}")
                cpid = int(info.get("chrome_pid") or 0)
                if cpid > 0:
                    pids_to_grab.add(cpid)
            except Exception:
                pass
        lock = p_path / "SingletonLock"
        if lock.is_symlink():
            try:
                lpid = int(os.readlink(lock).rsplit("-", 1)[1])
                if lpid > 0:
                    pids_to_grab.add(lpid)
            except Exception:
                pass
        try:
            norm_dir = str(p_path.resolve())
        except Exception:
            norm_dir = str(p_path)
        if p_path.name.startswith(("channel_", "staged_")):
            prof_tail = f"/profiles/{p_path.name}"

    def _matches_profile_cmd(cmdline_list: list) -> bool:
        if not cmdline_list:
            return False
        cmd_lower = " ".join(cmdline_list).lower()
        if not any(k in cmd_lower for k in ("chrome", "chromium", "firefox", "crashpad")):
            return False
        for arg in cmdline_list:
            if not arg.startswith("--user-data-dir="):
                continue
            val = arg.split("=", 1)[1].strip()
            if norm_dir and val == norm_dir:
                return True
            if p_dir and val == str(p_dir):
                return True
            if prof_tail and (val.endswith(prof_tail) or val.endswith(f"{prof_tail}_ff")):
                return True
        return False

    killed_count = 0
    try:
        import psutil
        target_procs = {}
        for pid in list(pids_to_grab):
            try:
                pr = psutil.Process(pid)
                cmd_s = " ".join(pr.cmdline()).lower()
                if any(k in cmd_s for k in ("chrome", "chromium", "firefox", "crashpad")):
                    target_procs[pr.pid] = pr
                    for ch in pr.children(recursive=True):
                        target_procs[ch.pid] = ch
            except Exception:
                pass

        if norm_dir or prof_tail:
            for pr in psutil.process_iter(["pid", "cmdline"]):
                try:
                    c_list = pr.info.get("cmdline") or []
                    if _matches_profile_cmd(c_list):
                        target_procs[pr.pid] = pr
                        for ch in pr.children(recursive=True):
                            target_procs[ch.pid] = ch
                except Exception:
                    pass

        if target_procs:
            for pid, pr in list(target_procs.items()):
                if sys.platform != "win32":
                    try:
                        if os.getpgid(pid) == pid:
                            os.killpg(pid, signal.SIGTERM)
                    except Exception:
                        pass
                try:
                    pr.terminate()
                except Exception:
                    pass

            _, alive = psutil.wait_procs(list(target_procs.values()), timeout=1.2)
            for pr in list(alive):
                try:
                    for ch in pr.children(recursive=True):
                        try:
                            ch.kill()
                        except Exception:
                            pass
                except Exception:
                    pass
                if sys.platform != "win32":
                    try:
                        if os.getpgid(pr.pid) == pr.pid:
                            os.killpg(pr.pid, signal.SIGKILL)
                    except Exception:
                        pass
                try:
                    pr.kill()
                except Exception:
                    pass
            killed_count = len(target_procs)
    except Exception:
        for pid in pids_to_grab:
            try:
                if sys.platform != "win32":
                    try:
                        if os.getpgid(pid) == pid:
                            os.killpg(pid, signal.SIGKILL)
                    except Exception:
                        pass
                os.kill(pid, signal.SIGKILL)
                killed_count += 1
            except Exception:
                pass

    if res_file is not None:
        try:
            res_file.unlink(missing_ok=True)
        except Exception:
            pass
    if p_dir:
        for name in (*SINGLETON_FILES, "lockfile"):
            try:
                (Path(p_dir) / name).unlink(missing_ok=True)
            except Exception:
                pass
    return killed_count


def stop_resident_session(p_dir: Optional[Path]) -> None:
    """Đóng triệt để tiến trình Chrome CDP ngầm và toàn bộ process tree của kênh."""
    kill_profile_chrome_tree(p_dir)


def external_chrome_pid(p_dir: Optional[Path]) -> int:
    """PID của Chrome đang giữ profile này, 0 nếu không có (bỏ qua tiến trình resident CDP hợp lệ của chính kênh). Khoá mồ côi thì dọn."""
    if not p_dir:
        return 0
    res_info = get_resident_session(p_dir)
    lock = Path(p_dir) / "SingletonLock"
    if not lock.is_symlink():
        return 0
    try:
        pid = int(os.readlink(lock).rsplit("-", 1)[1])
    except (OSError, ValueError, IndexError):
        return 0
    if res_info and int(res_info.get("chrome_pid") or 0) == pid:
        return 0
    alive = False
    try:
        import psutil
        alive = psutil.pid_exists(pid)
    except Exception:
        if sys.platform != "win32":
            try:
                os.kill(pid, 0)
                alive = True
            except OSError:
                alive = False
    if not alive:
        for name in SINGLETON_FILES:
            try:
                (Path(p_dir) / name).unlink()
            except FileNotFoundError:
                pass
        return 0
    cmd = _chrome_cmdline(pid)
    return pid if str(p_dir) in cmd and "chrome" in cmd.lower() else 0


def terminate_external_chrome(p_dir: Path, timeout: float = 5.0) -> bool:
    """Đóng êm Chrome đang mở tay của đúng profile này; nếu quá hạn thì kill toàn bộ process tree. True nếu profile đã rảnh."""
    pid = external_chrome_pid(p_dir)
    if not pid:
        kill_profile_chrome_tree(p_dir)
        return True
    try:
        import psutil
        psutil.Process(pid).terminate()
    except Exception:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            kill_profile_chrome_tree(p_dir, pid)
            return external_chrome_pid(p_dir) == 0
    deadline = time.time() + timeout
    while time.time() < deadline:
        if external_chrome_pid(p_dir) == 0:
            kill_profile_chrome_tree(p_dir, pid)
            return True
        time.sleep(0.25)
    kill_profile_chrome_tree(p_dir, pid)
    return external_chrome_pid(p_dir) == 0


@contextmanager
def acquire(channel_id: int, owner: str):
    with _guard:
        lock = _locks.setdefault(int(channel_id), threading.Lock())
    if not lock.acquire(blocking=False):
        raise ProfileBusy("in_process")
    try:
        pid = external_chrome_pid(_pdir(channel_id))
        if pid:
            raise ProfileBusy("external_chrome", pid)
        with _guard:
            _busy[int(channel_id)] = {"owner": owner, "started_at": int(time.time())}
        yield
    finally:
        with _guard:
            _busy.pop(int(channel_id), None)
        lock.release()


def busy_channels() -> Dict[int, Dict[str, Any]]:
    with _guard:
        return {k: dict(v) for k, v in _busy.items()}


# ---------------------------------------------------------------------------
# Mở profile, cookie
# ---------------------------------------------------------------------------

def _locale_for(country: str) -> str:
    try:
        from bkt_web.tiktok_publisher import COUNTRY_LOCALES
    except ImportError:
        from tiktok_publisher import COUNTRY_LOCALES
    return COUNTRY_LOCALES.get((country or "").strip().upper(), "en-US")


# Màn hình phổ biến của máy bàn / laptop: mỗi kênh một cấu hình cố định (theo id), để ~250 profile trên cùng một VPS
# không cùng độ phân giải / số nhân / RAM (owner 08/10: 41 acc bị bóp phân phối, TikTok dễ gom các profile giống hệt).
DEVICE_SCREENS = ((1366, 768), (1440, 900), (1536, 864), (1600, 900), (1680, 1050), (1920, 1080), (1280, 800), (1280, 720),
                  (1600, 1000), (1920, 1200))
DEVICE_CORES = (4, 6, 8, 8, 12, 16)
DEVICE_MEMORY = (4, 8, 8, 16)


def device_for(channel_id: Any) -> Dict[str, Any]:
    """Thiết bị cố định của kênh: màn hình, cửa sổ (trừ thanh tab/địa chỉ, thanh tác vụ), số nhân, RAM."""
    import hashlib
    h = hashlib.sha256(f"device|{channel_id}".encode()).digest()
    sw, sh = DEVICE_SCREENS[h[0] % len(DEVICE_SCREENS)]
    return {"screen": {"width": sw, "height": sh}, "viewport": {"width": sw, "height": sh - 85 - (h[1] % 3) * 12},
            "cores": DEVICE_CORES[h[2] % len(DEVICE_CORES)], "memory": DEVICE_MEMORY[h[3] % len(DEVICE_MEMORY)]}


def device_init_script(device: Dict[str, Any]) -> str:
    return ("Object.defineProperty(Navigator.prototype,'hardwareConcurrency',{get:()=>%d,configurable:true});"
            "Object.defineProperty(Navigator.prototype,'deviceMemory',{get:()=>%d,configurable:true});") % (device["cores"], device["memory"])


def linux_user_agent(version: str = "120.0.0.0") -> str:
    """User-Agent khớp máy thật (Chrome trên Linux): trước đây lượt quét khai Mac trong khi lượt đăng là Chrome Linux
    trên cùng cookie + IP — TikTok thấy một phiên đổi thiết bị liên tục."""
    major = (version or "120").split(".")[0]
    return f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36"


def _resolve_channel_gpm(channel_id: Any) -> Dict[str, Any]:
    try:
        from . import browser_engine as _be
        if channel_id is not None:
            return _be.get_or_create_channel_gpm_profile(int(channel_id))
        return _be.resolve_gpm_browser_executable("G-Chromium")
    except Exception:
        try:
            import browser_engine as _be
            if channel_id is not None:
                return _be.get_or_create_channel_gpm_profile(int(channel_id))
            return _be.resolve_gpm_browser_executable("G-Chromium")
        except Exception:
            return {}


def launch_kwargs(cfg: Dict[str, Any], socks_port: Any = None, headless: bool = True,
                  locale: str = "", channel_id: Any = None, engine: str = "chromium", exe_override: str = "",
                  extra_args: Optional[list] = None) -> Dict[str, Any]:
    device = device_for(channel_id) if channel_id is not None else None
    if engine == "firefox":
        kw: Dict[str, Any] = {
            "headless": headless,
            "viewport": device["viewport"] if device else {"width": 1440, "height": 900},
            "firefox_user_prefs": {
                "dom.webdriver.enabled": False,
                "useAutomationExtension": False,
                "media.peerconnection.enabled": False,
            },
        }
    else:
        chr_args = ["--disable-blink-features=AutomationControlled", "--no-sandbox", "--disk-cache-size=52428800"]
        if headless:
            chr_args.extend(["--headless=new", "--hide-scrollbars", "--mute-audio"])
        if extra_args:
            chr_args.extend(extra_args)
        kw = {
            "headless": headless,
            "args": chr_args + profile_factory.chrome_launch_args(cfg),
            "viewport": device["viewport"] if device else {"width": 1440, "height": 900},
        }
    if device:
        kw["screen"] = device["screen"]
    exe = exe_override or getattr(vpn_manager, "CHROME_EXEC_PATH", "")
    if exe and os.path.exists(exe):
        kw["executable_path"] = exe
    if socks_port:
        kw["proxy"] = {"server": f"socks5://127.0.0.1:{socks_port}"}
    if locale:
        kw["locale"] = locale
    if cfg.get("timezone"):
        kw["timezone_id"] = cfg["timezone"]
    if cfg.get("latitude") is not None and cfg.get("longitude") is not None:
        kw["geolocation"] = {
            "latitude": float(cfg["latitude"]),
            "longitude": float(cfg["longitude"]),
            "accuracy": float(cfg.get("accuracy", 60)),
        }
        kw["permissions"] = ["geolocation"]
    return kw


async def open_context(playwright, channel_id: int, socks_port: Any = None, headless: bool = True,
                       inject_db_cookie: bool = True, extra_args: Optional[list] = None) -> Tuple[Any, Dict[str, Any]]:
    """Mở persistent context của kênh bằng đúng GPM Browser đã gán cho kênh.

    inject_db_cookie=False dùng cho "Lưu phiên": profile vừa được đăng nhập tay,
    bơm cookie DB (đã chết) vào sẽ đè mất phiên mới.
    """
    p_dir = _pdir(channel_id)
    if not p_dir or not p_dir.is_dir():
        raise ProfileMissing(channel_id)
    with _db() as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(channels)").fetchall()}
        vc_sel = "vpn_config" if "vpn_config" in cols else "''"
        row = conn.execute(f"SELECT cookie, country, vpn_location, {vc_sel} FROM channels WHERE id=?", (channel_id,)).fetchone()
    if not row:
        raise ProfileMissing(channel_id)
    stored_cookie, country, vpn_location, vpn_config = row
    resolved_meta = profile_factory.resolve_profile_config(country or "", vpn_location or "")
    saved_meta = profile_factory.read_profile_meta(p_dir) or {}
    if saved_meta.get("country") == (country or "").strip().upper() and saved_meta.get("timezone"):
        meta = {**resolved_meta, **{k: v for k, v in saved_meta.items() if v not in (None, "")}}
    else:
        meta = resolved_meta
        try:
            profile_factory.write_profile_meta(p_dir, meta)
        except Exception:
            pass
    backup_once(channel_id, p_dir)

    gpm_info = _resolve_channel_gpm(channel_id)
    gpm_engine = str(gpm_info.get("engine") or "chromium")
    gpm_exe = str(gpm_info.get("executable_path") or "")

    # Riêng Firefox dùng thư mục hậu tố _ff để không xung đột SQLite/LevelDB của Chromium
    eff_dir = Path(f"{p_dir}_ff") if gpm_engine == "firefox" else p_dir
    eff_dir.mkdir(parents=True, exist_ok=True)

    # 1. Nếu tiến trình Chrome CDP ngầm của kênh đang sống -> Gắn trực tiếp vào phiên hiện hành (Xuyên suốt 100%, không login lại)
    if gpm_engine != "firefox":
        res_info = get_resident_session(eff_dir)
        if res_info:
            try:
                browser_cdp = await playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{res_info['cdp_port']}")
                context = browser_cdp.contexts[0] if browser_cdp.contexts else await browser_cdp.new_context()
                return context, {
                    "cookie_source": "resident_profile",
                    "profile_dir": str(eff_dir),
                    "gpm_browser": gpm_info.get("short_label", ""),
                    "resident": True,
                    "browser_cdp": browser_cdp,
                    "cdp_port": res_info["cdp_port"],
                    "chrome_pid": res_info["chrome_pid"],
                    "socks_port": res_info.get("socks_port"),
                }
            except Exception as exc:
                logger.warning("open_context #%s: không gắn được resident CDP (%s), khởi tạo lại", channel_id, exc)

    if not socks_port and (vpn_config or country):
        try:
            import asyncio as _aio
            if hasattr(vpn_manager, "ensure_unique_upload_tunnel"):
                tun = await _aio.to_thread(
                    vpn_manager.ensure_unique_upload_tunnel,
                    channel_id,
                    str(vpn_config or ""),
                    str(country or "KR"),
                )
            else:
                tun = await _aio.to_thread(
                    vpn_manager.start_verified_wireguard_proxy,
                    channel_id,
                    str(vpn_config or ""),
                )
            if tun and tun.get("socks_port"):
                socks_port = int(tun["socks_port"])
        except Exception as exc_v:
            logger.warning("open_context #%s: không tự bật được VPN (%s)", channel_id, exc_v)

    kw = launch_kwargs(meta, socks_port, headless, _locale_for(country or ""), channel_id=channel_id, engine=gpm_engine, exe_override=gpm_exe, extra_args=extra_args)
    is_resident = False
    cdp_port = 0
    chrome_pid = 0
    if gpm_engine == "firefox":
        context = await playwright.firefox.launch_persistent_context(str(eff_dir), **kw)
    else:
        context = await playwright.chromium.launch_persistent_context(str(eff_dir), **kw)

    # Không tiêm Object.defineProperty(Navigator.prototype, ...) bằng arrow function vì webmssdk.js kiểm tra getter.toString() -> gây de-index 0 view.
    source = "profile"
    plain = SECRET_STORE.decrypt(stored_cookie or "")
    # Kiểm tra xem trong Chrome profile đã có sẵn cookie phiên (sessionid / sid_tt) trùng với DB chưa:
    # Nếu đã có sẵn phiên sống trùng khớp -> TUYỆT ĐỐI KHÔNG bơm đè; nếu lệch với DB (do DB vừa cập nhật phiên mới) hoặc trống -> bơm cookie DB.
    has_native_session = False
    try:
        existing_cks = await context.cookies("https://www.tiktok.com")
        prof_sids = {
            c.get("name"): (c.get("value") or "").strip()
            for c in existing_cks
            if c.get("name") in ("sessionid", "sid_tt", "sessionid_ss") and bool((c.get("value") or "").strip())
        }
        has_native_session = bool(prof_sids)
        if has_native_session and inject_db_cookie and plain:
            db_sids = {
                c.get("name"): (c.get("value") or "").strip()
                for c in vpn_manager.build_persistent_cookie_list(plain)
                if c.get("name") in ("sessionid", "sid_tt", "sessionid_ss") and bool((c.get("value") or "").strip())
            }
            if db_sids and any(prof_sids.get(k) != v for k, v in db_sids.items()):
                has_native_session = False
    except Exception:
        has_native_session = False

    if not has_native_session and inject_db_cookie and plain:
        await context.add_cookies(vpn_manager.build_persistent_cookie_list(plain))
        source = "db_seed_once"
    return context, {
        "cookie_source": source,
        "profile_dir": str(eff_dir),
        "gpm_browser": gpm_info.get("short_label", ""),
        "resident": is_resident,
        "cdp_port": cdp_port,
        "chrome_pid": chrome_pid,
        "socks_port": socks_port,
    }


async def write_back(channel_id: int, context, force: bool = False) -> bool:
    """Ghi cookie TikTok hiện tại của profile về DB. Chỉ ghi khi phiên còn đăng nhập hợp lệ."""
    if not force:
        try:
            for pg in list(getattr(context, "pages", []) or []):
                if await is_logged_out(pg):
                    logger.warning("write_back #%s: phát hiện trạng thái đăng xuất/login-modal trên trang, bỏ qua ghi đè cookie", channel_id)
                    return False
        except Exception:
            pass
    raw_cookies = [c for c in await context.cookies() if "tiktok.com" in (c.get("domain") or "")]
    by_name: Dict[str, Dict[str, Any]] = {}
    for c in raw_cookies:
        nm = (c.get("name") or "").strip()
        val = (c.get("value") or "").strip()
        if not nm or not val:
            continue
        dom = (c.get("domain") or "").strip()
        # Với msToken ưu tiên bản host-only mới nhất trên www.tiktok.com; các cookie khác ưu tiên .tiktok.com
        if nm == "msToken":
            if nm not in by_name or dom == "www.tiktok.com":
                by_name[nm] = c
        elif nm not in by_name or dom == ".tiktok.com":
            by_name[nm] = c

    primary_sid = (
        (by_name.get("sessionid") or {}).get("value")
        or (by_name.get("sid_tt") or {}).get("value")
        or (by_name.get("sessionid_ss") or {}).get("value")
        or ""
    )
    if not primary_sid:
        return False

    plain = "; ".join(f"{k}={v.get('value', '')}" for k, v in by_name.items() if v.get("value"))
    with _db() as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(channels)").fetchall()}
        u_sel = "username" if "username" in cols else "''"
        old = conn.execute(f"SELECT cookie, {u_sel} FROM channels WHERE id=?", (channel_id,)).fetchone()
        if old is None:
            return False
        if SECRET_STORE.decrypt(old[0] or "") != plain:
            try:
                conn.execute(
                    "UPDATE channels SET cookie=?, cookie_hash=?, session_state='ok', session_checked_at=? WHERE id=?",
                    (SECRET_STORE.encrypt(plain), SECRET_STORE.fingerprint(plain), int(time.time()), channel_id),
                )
                uname = str(old[1] or "").strip().lstrip("@")
                if uname:
                    try:
                        conn.execute(
                            "UPDATE TikTokAccounts SET Cookie=? WHERE lower(Uid)=lower(?)",
                            (plain, uname),
                        )
                    except sqlite3.OperationalError:
                        pass
                conn.commit()
            except sqlite3.IntegrityError:
                # cookie_hash là khoá duy nhất: cookie này đã thuộc một kênh khác.
                logger.warning("write_back #%s: cookie trùng với kênh khác, không ghi", channel_id)
                return False
    p_dir = _pdir(channel_id) or (BASE_DIR / "profiles" / f"channel_{channel_id}")
    if p_dir and p_dir.is_dir():
        meta = profile_factory.read_profile_meta(p_dir) or {}
        meta.update(cookie_synced_hash=SECRET_STORE.fingerprint(plain), cookie_synced_at=int(time.time()))
        profile_factory.write_profile_meta(p_dir, meta)
        try:
            (p_dir / "cookies.json").write_text(
                json.dumps(list(by_name.values()), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass
    return True


def mark_session(channel_id: int, state: str, source: str) -> None:
    now = int(time.time())
    with _db() as conn:
        old = conn.execute("SELECT session_state FROM channels WHERE id=?", (channel_id,)).fetchone()
        conn.execute("UPDATE channels SET session_state=?, session_checked_at=? WHERE id=?", (state, now, channel_id))
        if not old or old[0] != state:
            conn.execute(
                "INSERT INTO channel_session_events(channel_id, state, source, created_at) VALUES(?,?,?,?)",
                (channel_id, state, source, now),
            )
        conn.commit()


async def is_logged_out(page, verify_passport: bool = False) -> bool:
    url = (getattr(page, "url", "") or "").lower()
    if "/login" in url or "/passport/" in url:
        return True

    # Kiểm tra xem context trình duyệt có còn giữ cookie sessionid / sid_tt không
    has_session_cookie = False
    try:
        cks = await page.context.cookies("https://www.tiktok.com")
        has_session_cookie = any(
            c.get("name") in ("sessionid", "sid_tt", "sessionid_ss") and bool((c.get("value") or "").strip())
            for c in cks
        )
    except Exception:
        has_session_cookie = False

    if not has_session_cookie:
        return True

    dom_login_ui = False
    for sel in (
        '#login-modal',
        '#login-modal-title',
        '[data-e2e="login-modal"]',
        'input[name="username"]',
        '[data-e2e="top-login-button"]',
    ):
        try:
            el = await page.query_selector(sel)
            if el and await el.is_visible():
                dom_login_ui = True
                break
        except Exception:
            pass

    if not dom_login_ui and not verify_passport:
        return False

    # Kiểm tra trực tiếp `/passport/web/account/info/` ngay trong trình duyệt:
    # Lưu ý quan trọng: Khi phiên đã hết hạn (guest), TikTok vẫn trả về `message: 'success'` và `data.user_id` (guest odin_tt),
    # nhưng `odin_user_type === 0`, `user_create_time === 0` và `user_id_str === ""`.
    # Phiên đăng nhập thật bắt buộc phải có `odin_user_type !== 0` hoặc `username`/`screen_name`/`sec_user_id` khác rỗng!
    try:
        passport_alive = await page.evaluate(
            """async () => {
                try {
                    const r = await fetch('/passport/web/account/info/', { credentials: 'include' });
                    if (!r.ok) return true;
                    const j = await r.json();
                    if (j && j.message === 'success' && j.data) {
                        const d = j.data;
                        const isRealUser = (
                            (d.odin_user_type && Number(d.odin_user_type) !== 0) ||
                            Boolean(d.username || d.screen_name || d.sec_user_id || (d.user_id_str && Number(d.user_create_time) > 0))
                        );
                        return isRealUser;
                    }
                    if (j && (j.message === 'error' || (j.data && (j.data.error_code === 13 || j.data.error_code === 10008 || j.data.name === 'session_expired')))) {
                        return false;
                    }
                    return true;
                } catch (e) {
                    return true;
                }
            }"""
        )
        if passport_alive:
            # Đóng nhẹ login modal nếu nó vô tình bật lên trong lúc trang chưa hydrate xong
            if dom_login_ui:
                try:
                    close_btn = await page.query_selector('[data-e2e="modal-close-inner-button"]')
                    if close_btn and await close_btn.is_visible():
                        await close_btn.click()
                except Exception:
                    pass
            return False
    except Exception:
        return False

    return True


# ---------------------------------------------------------------------------
# Trình duyệt cho các lượt quét (video, thông báo, keeper)
# ---------------------------------------------------------------------------

def scan_headless() -> bool:
    """Linux có DISPLAY (Xvfb trên VPS) → hiện hình; Mac → ẩn để không bật cửa sổ lên máy người dùng."""
    forced = os.environ.get("TOKMATRIX_SCAN_HEADLESS", "").strip().lower()
    if forced in {"1", "true", "yes"}:
        return True
    if forced in {"0", "false", "no"}:
        return False
    if sys.platform.startswith("linux"):
        return not bool(os.environ.get("DISPLAY"))
    return True


@asynccontextmanager
async def scan_context(playwright, channel_id: Optional[int], socks_port: Any,
                       cookie_list: Optional[list] = None, owner: str = "scan"):
    """Context cho một lượt quét chỉ đọc. Yield (context, mode) với mode 'profile' | 'clean'.

    Kênh có profile → dùng profile (ném ProfileBusy nếu đang bận, người gọi bỏ qua lượt
    quét), cuối phiên ghi ngược cookie. Không có profile → Chromium sạch + bơm cookie như cũ.
    """
    headless = scan_headless()
    extra_args = None
    p_dir = _pdir(channel_id) if channel_id else None
    if p_dir and p_dir.is_dir():
        with acquire(channel_id, owner):
            context, ctx_info = await open_context(playwright, channel_id, socks_port, headless, extra_args=extra_args)
            try:
                yield context, "profile"
            finally:
                try:
                    await write_back(channel_id, context)
                except Exception as exc:
                    logger.warning("scan #%s: không ghi ngược cookie (%s)", channel_id, exc)
                if ctx_info.get("resident"):
                    # Không đóng/kill Chrome thường trú khi kết thúc lượt quét chỉ đọc — chỉ ngắt kết nối CDP
                    b_cdp = ctx_info.get("browser_cdp")
                    if b_cdp is not None:
                        try:
                            await b_cdp.close()
                        except Exception:
                            pass
                else:
                    try:
                        await context.close()
                    except Exception:
                        pass
                    stop_resident_session(Path(ctx_info.get("profile_dir") or p_dir))
        return

    gpm_info = _resolve_channel_gpm(channel_id)
    gpm_exe = str(gpm_info.get("executable_path") or "") if str(gpm_info.get("engine") or "chromium") != "firefox" else ""
    if not gpm_exe:
        gpm_exe = str(_resolve_channel_gpm(None).get("executable_path") or getattr(vpn_manager, "CHROME_EXEC_PATH", ""))

    kwargs: Dict[str, Any] = {
        "headless": True,
        "args": ["--no-sandbox", "--disable-setuid-sandbox", "--disable-blink-features=AutomationControlled"]
                + profile_factory.chrome_launch_args({}),
    }
    if gpm_exe and os.path.exists(gpm_exe):
        kwargs["executable_path"] = gpm_exe
    browser = await playwright.chromium.launch(**kwargs)
    try:
        device = device_for(channel_id) if channel_id is not None else None
        ctx_kwargs: Dict[str, Any] = {
            # Cùng "máy" với lượt đăng: Chrome Linux đúng phiên bản, màn hình của kênh (trước: UA Mac cố định).
            "user_agent": linux_user_agent(getattr(browser, "version", "120.0.0.0")),
            "viewport": device["viewport"] if device else {"width": 1280, "height": 800},
        }
        if device:
            ctx_kwargs["screen"] = device["screen"]
        if socks_port:
            ctx_kwargs["proxy"] = {"server": f"socks5://127.0.0.1:{socks_port}"}
        context = await browser.new_context(**ctx_kwargs)
        if device and hasattr(context, "add_init_script"):
            await context.add_init_script(device_init_script(device))
        if cookie_list:
            await context.add_cookies(cookie_list)
        yield context, "clean"
    finally:
        try:
            await browser.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Sao lưu, bảo trì
# ---------------------------------------------------------------------------

def _backup_path(channel_id: int) -> Path:
    return BACKUP_DIR / f"channel_{channel_id}.tgz"


def backup_once(channel_id: int, p_dir: Path, force: bool = False) -> Path:
    out = _backup_path(channel_id)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and not force:
        return out
    tmp = out.with_suffix(".tgz.part")
    with tarfile.open(tmp, "w:gz") as tf:
        for root, dirs, files in os.walk(p_dir):
            dirs[:] = [d for d in dirs if d not in CACHE_DIRS]
            for name in files:
                if name.startswith("Singleton"):
                    continue
                full = Path(root) / name
                try:
                    tf.add(full, arcname=str(full.relative_to(p_dir)))
                except (FileNotFoundError, PermissionError):
                    continue  # Chrome xoá file tạm giữa chừng
    tmp.replace(out)
    return out


def _dir_size(path: Path) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                pass
    return total


def clean_caches(p_dir: Path) -> int:
    """Xoá cache của Chrome, trả số byte giải phóng. Không đụng Cookies/Local Storage/IndexedDB."""
    freed = 0
    for name in CACHE_DIRS:
        target = Path(p_dir) / "Default" / name
        if target.is_dir():
            freed += _dir_size(target)
            shutil.rmtree(target, ignore_errors=True)
    return freed


def restore_backup(channel_id: int) -> Path:
    p_dir = _pdir(channel_id)
    backup = _backup_path(channel_id)
    if not p_dir or not backup.exists():
        raise FileNotFoundError("Không có profile hoặc bản sao lưu")
    old = p_dir.with_name(p_dir.name + f".before-restore-{int(time.time())}")
    if p_dir.exists():
        p_dir.rename(old)
    p_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(backup, "r:gz") as tf:
        try:
            tf.extractall(p_dir, filter="data")
        except TypeError:  # Python < 3.12 chưa có filter
            tf.extractall(p_dir)
    return old


def _cli() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Bảo trì Chrome profile TikTok")
    ap.add_argument("--status", nargs="?", const="all", help="id kênh, bỏ trống = tất cả")
    ap.add_argument("--backup", type=int, help="tạo lại bản sao lưu (ghi đè)")
    ap.add_argument("--restore", type=int)
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--clean-caches", help="id kênh hoặc 'all'")
    a = ap.parse_args()

    if a.restore:
        if not a.yes:
            print("Từ chối: --restore cần --yes")
            return 2
        pid = external_chrome_pid(_pdir(a.restore))
        if pid:
            print(f"Profile đang bận bởi PID {pid}")
            return 2
        print(f"Đã khôi phục, giữ bản cũ tại {restore_backup(a.restore)}")
        return 0
    if a.backup:
        p_dir = _pdir(a.backup)
        if not p_dir or not p_dir.is_dir():
            print("Kênh chưa có profile")
            return 2
        if external_chrome_pid(p_dir):
            print("Profile đang mở — đóng Chrome rồi chạy lại")
            return 2
        print(backup_once(a.backup, p_dir, force=True))
        return 0
    if a.clean_caches:
        if a.clean_caches == "all":
            with _db() as conn:
                ids = [r[0] for r in conn.execute("SELECT id FROM channels WHERE COALESCE(profile_dir,'')<>''")]
        else:
            ids = [int(a.clean_caches)]
        total = 0
        for cid in ids:
            p_dir = _pdir(cid)
            if not p_dir or not p_dir.is_dir():
                continue
            if external_chrome_pid(p_dir):
                print(f"Bỏ qua #{cid}: đang mở")
                continue
            freed = clean_caches(p_dir)
            total += freed
            print(f"Đã dọn #{cid}: {freed / 1048576:.1f} MB")
        print(f"Tổng giải phóng {total / 1048576:.1f} MB")
        return 0

    with _db() as conn:
        if a.status and a.status != "all":
            rows = conn.execute("SELECT id, COALESCE(session_state,'') FROM channels WHERE id=?", (int(a.status),)).fetchall()
        else:
            rows = conn.execute("SELECT id, COALESCE(session_state,'') FROM channels ORDER BY id").fetchall()
    for cid, state in rows:
        p_dir = _pdir(cid)
        print(json.dumps({
            "channel_id": cid,
            "profile_dir": str(p_dir or ""),
            "size_mb": round(_dir_size(p_dir) / 1048576, 1) if p_dir and p_dir.is_dir() else 0,
            "session_state": state,
            "busy": bool(external_chrome_pid(p_dir)),
            "backup": _backup_path(cid).exists(),
        }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
