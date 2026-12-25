#!/usr/bin/env python3
"""Daemon treo cố định 1 tài khoản TikTok trên VPN Mỹ (PIALive) + Chrome hiện hình 24/7 đúng 60 ngày.

- Chạy dưới systemd (`User=tokmatrix`, `DISPLAY=:1`, `TZ=America/New_York`).
- Tự giữ `wireproxy` (cổng SOCKS5 cố định) + `google-chrome` (CDP cố định, fail-closed không rò IP VPS)
  làm tiến trình con trực tiếp (ppid > 1) kèm `resident_session.json` để các worker khác không tắt nhầm.
- Tự đồng bộ cookie sang DB khi phát hiện phiên đăng nhập hợp lệ (`sessionid`) và lướt nhẹ FYP Mỹ
  mỗi ~3.5 giờ mà không đóng trình duyệt; tự dừng sạch khi đủ chính xác `days` (mặc định 60 ngày).
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import os
import random
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bkt_web import paths, profile_factory, vpn_manager
from bkt_web.security import SecretStore

FALLBACK_US_PIA_CONFS = (
    "PIALive/us_baltimore.conf",
    "PIALive/us_brooklyn.conf",
    "PIALive/us_indiana.conf",
    "PIALive/us_honolulu.conf",
)
STATE_FILE = "soak_60d_state.json"
COMPLETED_FLAG = "soak_60d_completed.flag"
RESIDENT_FILE = "resident_session.json"
WIREPROXY_CONF_FILE = "wireproxy_us_60d.conf"
SINGLETON_LOCKS = ("SingletonLock", "SingletonCookie", "SingletonSocket")


def _log(msg: str) -> None:
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] [us-soak-60d] {msg}", flush=True)


def _atomic_write_json(path: Path, data: Dict[str, Any], mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, mode)
    except OSError:
        pass
    tmp.replace(path)


def load_or_init_state(
    profile_dir: Path,
    channel_id: int,
    username: str,
    vpn_config: str,
    socks_port: int,
    cdp_port: int,
    days: float = 60.0,
    now: Optional[int] = None,
) -> Dict[str, Any]:
    """Đọc hoặc khởi tạo mốc 60 ngày — giữ nguyên started_at/until_at qua các lần khởi động lại VPS."""
    now_ts = int(time.time() if now is None else now)
    sf = profile_dir / STATE_FILE
    state: Dict[str, Any] = {}
    if sf.is_file():
        try:
            state = json.loads(sf.read_text(encoding="utf-8") or "{}")
        except ValueError:
            state = {}
    if not state.get("started_at") or not state.get("until_at"):
        state["started_at"] = now_ts
        state["until_at"] = now_ts + int(round(days * 86400))
    state["channel_id"] = int(channel_id)
    if username:
        state["username"] = username
    state.setdefault("vpn_config", vpn_config)
    state["socks_port"] = int(socks_port)
    state["cdp_port"] = int(cdp_port)
    state["duration_days"] = float(days)
    state.setdefault("heartbeat_count", 0)
    state.setdefault("last_heartbeat_at", 0)
    state.setdefault("session_logged_in", False)
    state.setdefault("completed", False)
    _atomic_write_json(sf, state)
    return state


def is_soak_expired(state: Dict[str, Any], now: Optional[float] = None) -> bool:
    now_f = time.time() if now is None else float(now)
    return bool(state.get("completed")) or now_f >= float(state.get("until_at") or 0)


def mark_completed(profile_dir: Path, state: Dict[str, Any], now: Optional[int] = None) -> None:
    now_ts = int(time.time() if now is None else now)
    state["completed"] = True
    state["completed_at"] = now_ts
    _atomic_write_json(profile_dir / STATE_FILE, state)
    (profile_dir / COMPLETED_FLAG).write_text(f"completed_at={now_ts}\n", encoding="utf-8")


def write_resident_session(
    profile_dir: Path,
    channel_id: int,
    chrome_pid: int,
    cdp_port: int,
    socks_port: int,
    vpn_config: str,
    until_at: int,
) -> None:
    info = {
        "channel_id": int(channel_id),
        "chrome_pid": int(chrome_pid),
        "cdp_port": int(cdp_port),
        "socks_port": int(socks_port),
        "vpn_config": vpn_config,
        "resident_60d": True,
        "until": int(until_at),
        "updated_at": int(time.time()),
    }
    _atomic_write_json(profile_dir / RESIDENT_FILE, info)


def _port_open(port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _probe_us_exit(socks_port: int, timeout: int = 10) -> Tuple[bool, Dict[str, str]]:
    try:
        from curl_cffi import requests as curl_req
        px = f"socks5h://127.0.0.1:{socks_port}"
        resp = curl_req.get("https://ipinfo.io/json", proxies={"http": px, "https": px}, timeout=timeout)
        if resp.status_code != 200:
            return False, {}
        data = resp.json()
        cc = str(data.get("country") or "").upper()
        info = {
            "country": cc,
            "region": str(data.get("region") or ""),
            "city": str(data.get("city") or ""),
            "ip": str(data.get("ip") or ""),
        }
        return cc == "US", info
    except Exception:
        return False, {}


def _cdp_alive(cdp_port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json/version", timeout=2.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def _stop_proc(proc: Optional[subprocess.Popen], name: str) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=8)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=3)
        except Exception:
            pass
    _log(f"Đã dừng tiến trình con {name} (pid={proc.pid}).")


def _clean_stale_chrome_locks(profile_dir: Path) -> None:
    for sub in ("", "Default"):
        base = (profile_dir / sub) if sub else profile_dir
        for name in SINGLETON_LOCKS:
            target = base / name
            try:
                if target.exists() or target.is_symlink():
                    target.unlink(missing_ok=True)
            except OSError:
                pass


def _load_channel_username(channel_id: int) -> str:
    try:
        conn = sqlite3.connect(str(paths.DB_PATH), timeout=15)
        try:
            row = conn.execute("SELECT COALESCE(username,'') FROM channels WHERE id=?", (int(channel_id),)).fetchone()
            return str(row[0] or "").strip().lstrip("@") if row else ""
        finally:
            conn.close()
    except Exception:
        return ""


def _save_cookies_to_db(channel_id: int, cookies: List[Dict[str, Any]]) -> bool:
    if not cookies:
        return False
    raw = json.dumps(cookies, ensure_ascii=False)
    store = SecretStore(paths.SECRET_KEY_PATH)
    enc = store.encrypt(raw)
    fp = store.fingerprint(raw)
    now_ts = int(time.time())
    conn = sqlite3.connect(str(paths.DB_PATH), timeout=30)
    try:
        conn.execute(
            "UPDATE channels SET cookie=?, cookie_hash=?, cookie_injected_at=?, session_state='OK', session_checked_at=? WHERE id=?",
            (enc, fp, now_ts, now_ts, int(channel_id)),
        )
        conn.commit()
        return True
    finally:
        conn.close()


async def _cdp_sync_and_heartbeat(
    channel_id: int,
    username: str,
    cdp_port: int,
    do_heartbeat: bool,
    already_synced: bool,
) -> Tuple[bool, bool]:
    """Đọc cookie phiên từ Chrome đang mở (không đóng Chrome) và lướt nhẹ FYP Mỹ khi tới chu kỳ."""
    from playwright.async_api import async_playwright

    logged_in = False
    did_hb = False
    async with async_playwright() as p:
        browser = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
        try:
            if not browser.contexts:
                return False, False
            ctx = browser.contexts[0]
            cookies = await ctx.cookies(["https://www.tiktok.com"])
            names = {str(c.get("name") or "") for c in cookies if c.get("value")}
            logged_in = bool(names & {"sessionid", "sessionid_ss"})
            if logged_in and (not already_synced or do_heartbeat):
                _save_cookies_to_db(channel_id, cookies)

            if logged_in and do_heartbeat:
                pages = ctx.pages
                page = pages[0] if pages else await ctx.new_page()
                cur_url = str(page.url or "").lower()
                if "/login" not in cur_url:
                    await page.goto("https://www.tiktok.com/foryou", wait_until="domcontentloaded", timeout=45000)
                    await asyncio.sleep(random.uniform(8.0, 12.0))
                    for _ in range(random.randint(3, 5)):
                        await page.keyboard.press("ArrowDown")
                        await asyncio.sleep(random.uniform(12.0, 18.0))
                    if username:
                        await page.goto(
                            f"https://www.tiktok.com/@{username}",
                            wait_until="domcontentloaded",
                            timeout=45000,
                        )
                    fresh_cookies = await ctx.cookies(["https://www.tiktok.com"])
                    if any(c.get("name") in ("sessionid", "sessionid_ss") and c.get("value") for c in fresh_cookies):
                        _save_cookies_to_db(channel_id, fresh_cookies)
                    did_hb = True
        finally:
            # connect_over_cdp: close() chỉ ngắt kết nối CDP, giữ nguyên Chrome & tab đang mở
            await browser.close()
    return logged_in, did_hb


class UsSoak60dDaemon:
    def __init__(self, args: argparse.Namespace) -> None:
        self.channel_id = int(args.channel_id)
        self.socks_port = int(args.socks_port)
        self.cdp_port = int(args.cdp_port)
        self.days = float(args.days)
        self.preferred_vpn = str(args.vpn_config or FALLBACK_US_PIA_CONFS[0])
        self.display = str(args.display or os.environ.get("DISPLAY") or ":1")
        self.check_interval = max(15, int(args.check_interval))
        self.heartbeat_interval = max(900, int(args.heartbeat_interval))
        self.profile_dir = (paths.BASE_DIR / "profiles" / f"channel_{self.channel_id}").resolve()
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.username = _load_channel_username(self.channel_id)
        self.state = load_or_init_state(
            self.profile_dir,
            self.channel_id,
            self.username,
            self.preferred_vpn,
            self.socks_port,
            self.cdp_port,
            self.days,
        )
        self.wp_proc: Optional[subprocess.Popen] = None
        self.chrome_proc: Optional[subprocess.Popen] = None
        self.stop_requested = False
        self.vpn_fail_streak = 0
        self.cookie_synced_once = False
        self.next_heartbeat_ts = time.time() + random.randint(1800, 3600)

    def _other_resident_vpns(self) -> set[str]:
        """Tránh lấy trùng region PIA với kênh soak 60 ngày khác đang chạy."""
        used: set[str] = set()
        profiles_root = self.profile_dir.parent
        for res_f in profiles_root.glob("channel_*/resident_session.json"):
            if res_f.parent.resolve() == self.profile_dir:
                continue
            try:
                info = json.loads(res_f.read_text(encoding="utf-8") or "{}")
                pid = int(info.get("chrome_pid") or 0)
                if pid > 0:
                    os.kill(pid, 0)
                    vc = str(info.get("vpn_config") or "").strip()
                    if vc:
                        used.add(vc)
            except Exception:
                pass
        return used

    def _candidate_vpns(self) -> List[str]:
        cur = str(self.state.get("vpn_config") or self.preferred_vpn)
        used = self._other_resident_vpns()
        free: List[str] = []
        busy: List[str] = []
        for cand in (cur, *FALLBACK_US_PIA_CONFS):
            if cand in free or cand in busy:
                continue
            if not (vpn_manager.VPN_CONFIGS_DIR / cand).is_file():
                continue
            (busy if (cand in used and cand != cur) else free).append(cand)
        return free + busy

    def _start_wireproxy(self, vpn_conf: str, allow_refresh: bool = True) -> Tuple[bool, Dict[str, str]]:
        _stop_proc(self.wp_proc, "wireproxy")
        self.wp_proc = None
        wp_bin = str(vpn_manager.WIREPROXY_BIN)
        if not os.path.exists(wp_bin):
            raise RuntimeError(f"Không tìm thấy wireproxy tại {wp_bin}")
        conf_text = vpn_manager.build_sanitized_wireproxy_config(vpn_conf, self.socks_port)
        conf_path = self.profile_dir / WIREPROXY_CONF_FILE
        conf_path.write_text(conf_text, encoding="utf-8")
        try:
            os.chmod(conf_path, 0o600)
        except OSError:
            pass
        self.wp_proc = subprocess.Popen(
            [wp_bin, "-s", "-c", str(conf_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(20):
            if self.wp_proc.poll() is not None:
                return False, {}
            if _port_open(self.socks_port, timeout=0.5):
                break
            time.sleep(0.5)
        ok_us, info = _probe_us_exit(self.socks_port, timeout=12)
        if ok_us:
            self.state["vpn_config"] = vpn_conf
            self.state["last_us_ip"] = info.get("ip", "")
            self.state["last_us_region"] = f"{info.get('city', '')}, {info.get('region', '')}".strip(", ")
            self.state["vpn_checked_at"] = int(time.time())
            _atomic_write_json(self.profile_dir / STATE_FILE, self.state)
            try:
                c_vpn = sqlite3.connect(str(paths.DB_PATH), timeout=15)
                try:
                    c_vpn.execute(
                        "UPDATE channels SET vpn_config=?, vpn_location=? WHERE id=?",
                        (vpn_conf, f"US • {self.state['last_us_region'] or Path(vpn_conf).stem}", int(self.channel_id)),
                    )
                    c_vpn.commit()
                finally:
                    c_vpn.close()
            except Exception:
                pass
            _log(f"wireproxy US sẵn sàng ({vpn_conf} -> 127.0.0.1:{self.socks_port}, {self.state['last_us_region']}).")
            return True, info
        _stop_proc(self.wp_proc, "wireproxy")
        self.wp_proc = None
        if allow_refresh and vpn_conf.startswith("PIALive/") and vpn_conf not in self._other_resident_vpns():
            try:
                vpn_manager._ensure_pia_conf_fresh(vpn_conf, force=True)
                return self._start_wireproxy(vpn_conf, allow_refresh=False)
            except Exception as exc:
                _log(f"Làm mới key PIA {vpn_conf} thất bại: {exc}")
        return False, info

    def ensure_wireproxy(self) -> bool:
        if self.wp_proc is not None and self.wp_proc.poll() is None and _port_open(self.socks_port, timeout=1.0):
            ok_us, info = _probe_us_exit(self.socks_port, timeout=10)
            if ok_us:
                self.vpn_fail_streak = 0
                self.state["last_us_ip"] = info.get("ip", "")
                self.state["vpn_checked_at"] = int(time.time())
                _atomic_write_json(self.profile_dir / STATE_FILE, self.state)
                return True
            self.vpn_fail_streak += 1
            if self.vpn_fail_streak < 3:
                _log(f"Cảnh báo kiểm tra US exit thất bại lần {self.vpn_fail_streak}/3 — giữ nguyên tunnel hiện tại.")
                return True
        cands = self._candidate_vpns()
        if not cands:
            _log("LỖI: Không tìm thấy file cấu hình PIALive US nào.")
            return False
        # Ưu tiên khởi động lại đúng cấu hình chính trước; chỉ đổi dự phòng nếu chính thất bại
        for vpn_conf in cands:
            ok, _ = self._start_wireproxy(vpn_conf)
            if ok:
                self.vpn_fail_streak = 0
                return True
        return False

    def ensure_chrome(self) -> bool:
        if self.chrome_proc is not None and self.chrome_proc.poll() is None and _cdp_alive(self.cdp_port):
            write_resident_session(
                self.profile_dir,
                self.channel_id,
                self.chrome_proc.pid,
                self.cdp_port,
                self.socks_port,
                str(self.state.get("vpn_config") or self.preferred_vpn),
                int(self.state["until_at"]),
            )
            return True

        _stop_proc(self.chrome_proc, "google-chrome")
        self.chrome_proc = None
        _clean_stale_chrome_locks(self.profile_dir)

        cfg = profile_factory.resolve_profile_config("US", f"US • {self.state.get('last_us_region') or 'Virginia'}")
        profile_factory.write_profile_meta(self.profile_dir, cfg)

        chrome_bin = "/usr/bin/google-chrome"
        if not os.path.exists(chrome_bin):
            chrome_bin = "/usr/bin/google-chrome-stable"
        start_url = f"https://www.tiktok.com/@{self.username}" if self.username else "https://www.tiktok.com/"
        env = dict(os.environ)
        env.update({
            "DISPLAY": self.display,
            "TZ": "America/New_York",
            "LANG": "en_US.UTF-8",
            "LC_ALL": "en_US.UTF-8",
        })
        cmd = [
            chrome_bin,
            f"--user-data-dir={self.profile_dir}",
            f"--proxy-server=socks5://127.0.0.1:{self.socks_port}",
            "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
            f"--remote-debugging-port={self.cdp_port}",
            "--remote-debugging-address=127.0.0.1",
            "--lang=en-US",
            "--window-size=1366,900",
            "--window-position=40,40",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-dev-shm-usage",
            "--password-store=basic",
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows",
            "--disable-blink-features=AutomationControlled",
            start_url,
        ]
        self.chrome_proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(30):
            if self.chrome_proc.poll() is not None:
                _log("LỖI: Chrome thoát sớm ngay khi mở.")
                return False
            if _cdp_alive(self.cdp_port):
                write_resident_session(
                    self.profile_dir,
                    self.channel_id,
                    self.chrome_proc.pid,
                    self.cdp_port,
                    self.socks_port,
                    str(self.state.get("vpn_config") or self.preferred_vpn),
                    int(self.state["until_at"]),
                )
                _log(f"Chrome thường trú đã mở trên DISPLAY={self.display} (pid={self.chrome_proc.pid}, cdp={self.cdp_port}).")
                return True
            time.sleep(0.5)
        _log("Cảnh báo: Chưa thấy cổng CDP phản hồi sau 15s.")
        return False

    def run(self) -> int:
        def _handle_sig(_signum: int, _frame: Any) -> None:
            self.stop_requested = True

        signal.signal(signal.SIGTERM, _handle_sig)
        signal.signal(signal.SIGINT, _handle_sig)

        until_dt = datetime.datetime.fromtimestamp(int(self.state["until_at"])).strftime("%Y-%m-%d %H:%M:%S")
        _log(f"Bắt đầu treo 60 ngày cho kênh #{self.channel_id} (@{self.username}) tới {until_dt}.")

        try:
            while not self.stop_requested:
                if is_soak_expired(self.state):
                    _log(f"Đã hoàn thành đủ {self.days} ngày treo VPN US cho kênh #{self.channel_id}!")
                    mark_completed(self.profile_dir, self.state)
                    return 0

                if not self.ensure_wireproxy():
                    time.sleep(15)
                    continue
                if not self.ensure_chrome():
                    time.sleep(15)
                    continue

                now_f = time.time()
                do_hb = now_f >= self.next_heartbeat_ts
                if not self.cookie_synced_once or do_hb:
                    try:
                        logged_in, did_hb = asyncio.run(
                            _cdp_sync_and_heartbeat(
                                self.channel_id,
                                self.username,
                                self.cdp_port,
                                do_heartbeat=do_hb,
                                already_synced=self.cookie_synced_once,
                            )
                        )
                        self.state["session_logged_in"] = logged_in
                        if logged_in:
                            if not self.cookie_synced_once:
                                _log(f"Phát hiện phiên đăng nhập hợp lệ cho #{self.channel_id} — đã lưu cookie vào DB.")
                            self.cookie_synced_once = True
                        if did_hb:
                            self.state["heartbeat_count"] = int(self.state.get("heartbeat_count") or 0) + 1
                            self.state["last_heartbeat_at"] = int(now_f)
                            _log(f"Heartbeat US #{self.state['heartbeat_count']} hoàn tất cho @{self.username}.")
                        if do_hb:
                            self.next_heartbeat_ts = now_f + self.heartbeat_interval + random.randint(0, 900)
                        _atomic_write_json(self.profile_dir / STATE_FILE, self.state)
                    except Exception as exc:
                        _log(f"Cảnh báo đồng bộ CDP/heartbeat: {exc}")
                        if do_hb:
                            self.next_heartbeat_ts = now_f + 1800

                # Ngủ theo từng giây để phản hồi SIGTERM tức thì
                for _ in range(self.check_interval):
                    if self.stop_requested or is_soak_expired(self.state):
                        break
                    time.sleep(1)
            return 0
        finally:
            _stop_proc(self.chrome_proc, "google-chrome")
            _stop_proc(self.wp_proc, "wireproxy")
            try:
                (self.profile_dir / RESIDENT_FILE).unlink(missing_ok=True)
            except OSError:
                pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Daemon treo VPN US + Chrome 60 ngày trên VPS")
    parser.add_argument("--channel-id", type=int, required=True)
    parser.add_argument("--socks-port", type=int, default=25360)
    parser.add_argument("--cdp-port", type=int, default=29360)
    parser.add_argument("--days", type=float, default=60.0)
    parser.add_argument("--vpn-config", type=str, default=FALLBACK_US_PIA_CONFS[0])
    parser.add_argument("--display", type=str, default=os.environ.get("DISPLAY", ":1"))
    parser.add_argument("--check-interval", type=int, default=45)
    parser.add_argument("--heartbeat-interval", type=int, default=12600)
    args = parser.parse_args()
    return UsSoak60dDaemon(args).run()


if __name__ == "__main__":
    raise SystemExit(main())
