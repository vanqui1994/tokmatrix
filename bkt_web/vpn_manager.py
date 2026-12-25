import os
import time
import json
import random
import socket
import tempfile
import subprocess
import re
import sys
import threading
import zlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple
try:
    from curl_cffi import requests as curl_requests
    _HAS_CURL_CFFI = True
except Exception:
    import requests as curl_requests  # type: ignore
    _HAS_CURL_CFFI = False

try:
    from bkt_web.db_utils import connect_db
    from bkt_web.security import SecretStore, safe_child
    from bkt_web import profile_factory
except ImportError:
    from db_utils import connect_db
    from security import SecretStore, safe_child
    import profile_factory

BASE_DIR = Path(__file__).resolve().parent
VPN_CONFIGS_DIR = BASE_DIR / "vpn_configs"
PROFILES_DIR = BASE_DIR / "profiles"
BIN_DIR = BASE_DIR / "bin"


def _popen_no_window_kwargs() -> Dict[str, Any]:
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


if sys.platform == "win32":
    WIREPROXY_BIN = BIN_DIR / "wireproxy.exe"
    if not WIREPROXY_BIN.exists() and (BASE_DIR.parent / "wireproxy.exe").exists():
        WIREPROXY_BIN = BASE_DIR.parent / "wireproxy.exe"
else:
    WIREPROXY_BIN = BIN_DIR / "wireproxy"

if os.environ.get("TOKMATRIX_WIREPROXY_PATH") and Path(os.environ["TOKMATRIX_WIREPROXY_PATH"]).is_file():
    WIREPROXY_BIN = Path(os.environ["TOKMATRIX_WIREPROXY_PATH"])
elif sys.platform.startswith("linux"):
    for _wp_cand in (
        Path("/usr/local/bin/wireproxy"),
        Path("/usr/bin/wireproxy"),
        BASE_DIR / "bin" / "wireproxy-linux",
        Path.home() / "go" / "bin" / "wireproxy",
    ):
        if _wp_cand.is_file():
            WIREPROXY_BIN = _wp_cand
            break
elif not WIREPROXY_BIN.exists():
    for _wp_mac in (
        Path("/opt/homebrew/bin/wireproxy"),
        Path("/usr/local/bin/wireproxy"),
        Path.home() / "go" / "bin" / ("wireproxy.exe" if sys.platform == "win32" else "wireproxy"),
    ):
        if _wp_mac.is_file():
            WIREPROXY_BIN = _wp_mac
            break
    else:
        WIREPROXY_BIN = Path.home() / "go" / "bin" / ("wireproxy.exe" if sys.platform == "win32" else "wireproxy")


def _detect_default_chrome_exec() -> str:
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "")
        prog_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        prog_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        win_candidates = [
            Path(prog_files) / "Google/Chrome/Application/chrome.exe",
            Path(prog_x86) / "Google/Chrome/Application/chrome.exe",
            Path(local_app) / "Google/Chrome/Application/chrome.exe" if local_app else None,
            Path(prog_files) / "BraveSoftware/Brave-Browser/Application/brave.exe",
            Path(prog_x86) / "Microsoft/Edge/Application/msedge.exe",
            Path(prog_files) / "Microsoft/Edge/Application/msedge.exe",
        ]
        for cand in win_candidates:
            if cand and cand.is_file():
                return str(cand)
        return str(Path(prog_files) / "Google/Chrome/Application/chrome.exe")

    if sys.platform.startswith("linux"):
        linux_candidates = [
            Path("/usr/bin/google-chrome-stable"),
            Path("/usr/bin/google-chrome"),
            Path("/usr/bin/chromium-browser"),
            Path("/usr/bin/chromium"),
            Path("/snap/bin/chromium"),
        ]
        pw_linux = Path.home() / ".cache/ms-playwright"
        if pw_linux.is_dir():
            for p in sorted(pw_linux.glob("chromium-*/chrome-linux*/chrome"), reverse=True):
                linux_candidates.append(p)
        for cand in linux_candidates:
            if cand.is_file():
                return str(cand)
        return "/usr/bin/google-chrome"

    mac_chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    if mac_chrome.is_file():
        return str(mac_chrome)
    return "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


CHROME_EXEC_PATH = os.environ.get("TOKMATRIX_CHROME_PATH") or _detect_default_chrome_exec()
DB_PATH = BASE_DIR / "bkt_channels.db"
SECRET_STORE = SecretStore(BASE_DIR / ".secret.key")

# Country mapping to subfolders
COUNTRY_FOLDER_MAP = {
    "GB": "NordVPN_United_Kingdom",
    "UK": "NordVPN_United_Kingdom",
    "US": "NordVPN_United_States",
    "DE": "NordVPN_Germany",
    "FR": "NordVPN_France",
    "JP": "NordVPN_Japan",
    "KR": "NordVPN_South_Korea_Seoul",
}

# In-memory tracking of active tunnels: channel_id -> dict
ACTIVE_TUNNELS: Dict[Any, Dict[str, Any]] = {}
# Cấp cổng và spawn wireproxy phải nối tiếp nhau: FastAPI chạy endpoint sync
# trong threadpool nên hai request song song có thể nhận trùng cổng.
TUNNEL_LOCK = threading.RLock()
# Mọi config NordVPN dùng chung 1–2 khoá của một tài khoản (giới hạn ~4-6 kết nối WireGuard đồng thời). Giữ tổng số tunnel
# dưới ngưỡng đó; tunnel quét/kiểm kênh (có idle_ttl) bị tắt trước để nhường chỗ.
MAX_TUNNELS = max(1, int(os.environ.get("TOKMATRIX_MAX_TUNNELS", "8")))  # Nord ~10 thiết bị, chừa Xeon tải + dư
MAX_SCAN_TUNNELS = max(1, int(os.environ.get("TOKMATRIX_MAX_SCAN_TUNNELS", "4")))
# WireGuard không có gói logout: server NordVPN giữ peer ~10 phút sau khi tắt wireproxy và vẫn tính vào trần 10 thiết bị.
NORD_PEER_TTL_SEC = max(0, int(os.environ.get("TOKMATRIX_NORD_PEER_TTL_SEC", "660")))
_RECENT_NORD_CONFS: Dict[str, float] = {}  # conf_rel_path -> last_active_ts
# Trần tunnel đồng thời theo vùng: cả kho Nord dùng chung 1 key, mở nhiều server KR cùng lúc bị Nord chặn bắt tay.
MAX_REGION_TUNNELS = {"KR": max(1, int(os.environ.get("TOKMATRIX_MAX_KR_TUNNELS", "4")))}
REGION_SLOT_WAIT_SEC = float(os.environ.get("TOKMATRIX_REGION_SLOT_WAIT_SEC", "90"))


class RegionTunnelBusy(RuntimeError):
    """Vùng đã đủ tunnel đồng thời — hoãn, KHÔNG phải lỗi server (không đánh dấu dead, không failover)."""

def get_free_port() -> int:
    """Finds a free local TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def reserve_free_port() -> tuple:
    """
    Như get_free_port nhưng GIỮ socket lại, trả về (socket, cổng).

    get_free_port đóng socket trước khi trả về, nên giữa lúc đó và lúc wireproxy
    bind có một khe thời gian mà một tunnel khác có thể bốc trúng cùng cổng.
    Người gọi phải tự đóng socket ngay trước khi spawn wireproxy.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(('127.0.0.1', 0))
    return s, s.getsockname()[1]


def _wait_for_tunnel(proc: subprocess.Popen, socks_port: int, timeout: float = 4.0) -> bool:
    """
    Chờ wireproxy mở cổng SOCKS5, và chỉ báo thành công khi CHÍNH tiến trình này
    còn sống.

    Dùng proc.wait() thay cho sleep+poll: wait() thu hồi tiến trình ngay nên
    không có độ trễ khiến ta tưởng nó còn sống. Nếu không, một tiến trình khác
    đang nghe trên cùng cổng sẽ làm is_port_listening trả True và thực thể này
    lặng lẽ đi ra bằng IP của thực thể kia.
    """
    deadline = time.time() + timeout
    opened = False
    while time.time() < deadline:
        try:
            proc.wait(timeout=0.2)
            return False  # tiến trình đã thoát
        except subprocess.TimeoutExpired:
            pass
        if is_port_listening(socks_port):
            opened = True
            break
    if not opened:
        return False
    # Cổng đã mở, nhưng nếu tiến trình chết ngay sau đó thì cổng ấy là của người
    # khác. Cho thêm một nhịp để loại hẳn trường hợp này.
    try:
        proc.wait(timeout=0.3)
        return False
    except subprocess.TimeoutExpired:
        return True

def get_vpn_catalog() -> Dict[str, List[Dict[str, str]]]:
    """
    Scans and indexes all WireGuard .conf files grouped by country code.
    Returns: { "GB": [{ "rel_path": "...", "server": "uk2474", "city": "Glasgow", "label": "..." }] }
    """
    catalog: Dict[str, List[Dict[str, str]]] = {
        "GB": [],
        "US": [],
        "DE": [],
        "FR": [],
        "JP": [],
        "KR": [],
        "SG": [],
        "TW": [],
        "HK": [],
        "MY": [],
        "TH": [],
        "ID": [],
        "LU": [],
        "BG": [],
    }
    if not VPN_CONFIGS_DIR.exists():
        return catalog

    nord_live_dir = VPN_CONFIGS_DIR / "NordLive"
    if nord_live_dir.exists():
        prefix_to_code = {
            "uk": "GB",
            "gb": "GB",
            "de": "DE",
            "fr": "FR",
            "jp": "JP",
            "kr": "KR",
            "us": "US",
            "bg": "BG",
            "lu": "LU",
            "id": "ID",
            "th": "TH",
            "vn": "VN",
            "sg": "SG",
            "tw": "TW",
            "hk": "HK",
            "my": "MY",
        }
        city_hint = {
            "GB": "London",
            "DE": "Hamburg",
            "FR": "Paris",
            "JP": "Tokyo",
            "KR": "Seoul",
            "US": "New York",
            "BG": "Sofia",
            "LU": "Luxembourg",
            "ID": "Jakarta",
            "TH": "Bangkok",
            "VN": "Ho Chi Minh",
            "SG": "Singapore",
            "TW": "Taipei",
            "HK": "Hong Kong",
            "MY": "Kuala Lumpur",
        }
        for conf in sorted(nord_live_dir.glob("*.conf")):
            short = conf.stem.split(".")[0].lower()
            prefix = "".join(ch for ch in short if ch.isalpha())
            code = prefix_to_code.get(prefix) or (prefix.upper() if len(prefix) == 2 else None)
            if not code:
                continue
            city = city_hint.get(code, code)
            catalog.setdefault(code, []).append({
                "rel_path": str(conf.relative_to(VPN_CONFIGS_DIR)),
                "server": short,
                "city": city,
                "category": "Nord live",
                "label": f"{code} • {city} • {short} (Nord live)",
                "country": code,
            })

    for code, folder in [("GB", "NordVPN_United_Kingdom"),
                         ("US", "NordVPN_United_States"),
                         ("DE", "NordVPN_Germany"),
                         ("FR", "NordVPN_France"),
                         ("JP", "NordVPN_Japan"),
                         ("KR", "NordVPN_South_Korea_Seoul")]:
        folder_path = VPN_CONFIGS_DIR / folder
        if not folder_path.exists():
            continue

        for conf in folder_path.glob("**/*.conf"):
            rel = conf.relative_to(VPN_CONFIGS_DIR)
            parts = rel.parts
            # parts e.g. ('NordVPN_United_Kingdom', 'Standard_P2P', 'Glasgow', 'uk2474.conf')
            city = parts[-2] if len(parts) >= 3 else "Default"
            server = conf.stem
            category = parts[1] if len(parts) >= 4 else ""
            label = f"{city} • {server} ({category})" if category else f"{city} • {server}"
            catalog[code].append({
                "rel_path": str(rel),
                "server": server,
                "city": city.replace("_", " "),
                "category": category.replace("_", " "),
                "label": label,
                "country": code
            })

    # Merge PIALive/ confs nếu có (generated on-demand bởi pia_gen.py)
    try:
        from bkt_web import pia_gen as _pia
    except ImportError:
        try:
            import pia_gen as _pia  # type: ignore
        except ImportError:
            _pia = None
    if _pia:
        for cc, entries in _pia.catalog_pia_live().items():
            if _pia_blocked_for(cc):
                continue
            catalog.setdefault(cc, []).extend(entries)

    return catalog

def get_vpn_stats() -> Dict[str, Any]:
    """Returns overview statistics of available VPN configs."""
    cat = get_vpn_catalog()
    return {
        "total": sum(len(v) for v in cat.values()),
        "countries": {
            "GB": {"count": len(cat["GB"]), "name": "Vương Quốc Anh (UK)"},
            "US": {"count": len(cat["US"]), "name": "Hoa Kỳ (US)"},
            "DE": {"count": len(cat["DE"]), "name": "Cộng Hòa Liên Bang Đức (DE)"},
            "FR": {"count": len(cat.get("FR", [])), "name": "Cộng Hòa Pháp (FR)"},
            "JP": {"count": len(cat["JP"]), "name": "Nhật Bản (JP)"},
            "KR": {"count": len(cat["KR"]), "name": "Hàn Quốc (KR)"},
        },
        "provider_health": get_provider_health(),
    }

def format_vpn_location(rel_path: str) -> str:
    """Formats relative path into human readable string: 'Glasgow, UK (uk2474)'"""
    if not rel_path:
        return ""
    if rel_path.startswith(DIRECT_PREFIX):
        port = rel_path[len(DIRECT_PREFIX):].split("/")[0]
        return f"IP trực tiếp (cổng {port}, không VPN)"
    if rel_path.startswith(VPNGATE_PREFIX):
        port = rel_path[len(VPNGATE_PREFIX):].split("/")[0]
        return f"VPN Gate (cổng {port})"
    parts = Path(rel_path).parts
    server = Path(rel_path).stem
    city = parts[-2].replace("_", " ") if len(parts) >= 3 else ""
    country_name = parts[0].replace("NordVPN_", "").replace("_", " ") if len(parts) >= 1 else ""
    return f"{city} ({server})" if city else server


def resolve_vpn_config(conf_rel_path: str) -> Path:
    if not conf_rel_path or not conf_rel_path.lower().endswith(".conf"):
        raise ValueError("Tên file VPN không hợp lệ")
    return safe_child(VPN_CONFIGS_DIR, conf_rel_path, must_exist=True)

# --- Phát hiện & thay server VPN đã khai tử ---------------------------------
# NordVPN rút server khỏi hạ tầng nhưng file .conf vẫn nằm lại trong kho, nên
# kênh trỏ vào đó sẽ hỏng lặng lẽ: wireproxy chỉ báo "no such host" và mọi thao
# tác của kênh (quét, dựng profile, mở trình duyệt) đều fail mà không nói vì sao.
_VPN_HOST_ALIVE_CACHE: Dict[str, bool] = {}
_VPN_HOST_CACHE_LOCK = threading.Lock()


def vpn_endpoint_host(conf_rel_path: str) -> str:
    """Đọc hostname trong dòng Endpoint của file config."""
    try:
        conf_path = safe_child(VPN_CONFIGS_DIR, conf_rel_path)
        text = conf_path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""
    m = re.search(r"Endpoint\s*=\s*([^:\s]+)", text)
    return m.group(1).strip() if m else ""


def is_vpn_host_alive(host: str, use_cache: bool = True) -> bool:
    """Server còn sống hay không, xét bằng phân giải DNS (có nhớ kết quả)."""
    if not host:
        return False
    if use_cache:
        with _VPN_HOST_CACHE_LOCK:
            if host in _VPN_HOST_ALIVE_CACHE:
                return _VPN_HOST_ALIVE_CACHE[host]
    try:
        socket.getaddrinfo(host, None)
        alive = True
    except Exception:
        alive = False
    with _VPN_HOST_CACHE_LOCK:
        _VPN_HOST_ALIVE_CACHE[host] = alive
    return alive


_DEAD_CONFIGS: Dict[str, float] = {}
_DEAD_CONFIGS_FILE = BASE_DIR / ".dead_vpn_configs.json"
try:
    if _DEAD_CONFIGS_FILE.is_file():
        _raw_dc = json.loads(_DEAD_CONFIGS_FILE.read_text(encoding="utf-8", errors="ignore") or "{}")
        _now_init = time.time()
        _DEAD_CONFIGS = {str(k): float(v) for k, v in _raw_dc.items() if isinstance(v, (int, float)) and float(v) > _now_init}
except Exception:
    pass


def _conf_server_key(conf_rel_path: str) -> str:
    return Path(conf_rel_path).name.split(".")[0].strip().lower() if conf_rel_path else ""


# 6h: Nord chặn bắt tay theo từng server khi bị dựng lại liên tục; nghỉ 30 phút rồi gõ lại chỉ kéo dài lệnh chặn.
def mark_config_dead(conf_rel_path: str, ttl: int = 600) -> None:
    """Đánh dấu file .conf tạm ngưng dùng trong ttl giây sau khi bắt tay WireGuard / kết nối TikTok thất bại."""
    if conf_rel_path:
        exp_ts = time.time() + max(60, ttl)
        srv_key = _conf_server_key(conf_rel_path)
        with _VPN_HOST_CACHE_LOCK:
            _DEAD_CONFIGS[conf_rel_path] = exp_ts
            if srv_key:
                _DEAD_CONFIGS[f"srv:{srv_key}"] = exp_ts
            try:
                _now_s = time.time()
                _clean_dc = {k: v for k, v in _DEAD_CONFIGS.items() if v > _now_s}
                _DEAD_CONFIGS_FILE.write_text(json.dumps(_clean_dc), encoding="utf-8")
            except Exception:
                pass


def is_config_cooled_down(conf_rel_path: str, now: Optional[float] = None) -> bool:
    if not conf_rel_path:
        return False
    now_ts = time.time() if now is None else now
    srv_key = _conf_server_key(conf_rel_path)
    with _VPN_HOST_CACHE_LOCK:
        for k in (conf_rel_path, f"srv:{srv_key}" if srv_key else ""):
            if not k:
                continue
            exp = _DEAD_CONFIGS.get(k, 0.0)
            if exp and exp > now_ts:
                return True
            if exp:
                _DEAD_CONFIGS.pop(k, None)
    return False


def is_vpn_config_alive(conf_rel_path: str) -> bool:
    if is_config_cooled_down(conf_rel_path):
        return False
    conf = str(conf_rel_path or "")
    if conf.startswith((DIRECT_PREFIX, VPNGATE_PREFIX)):
        try:
            pref = DIRECT_PREFIX if conf.startswith(DIRECT_PREFIX) else VPNGATE_PREFIX
            return is_port_listening(int(conf[len(pref):].split("/")[0]))
        except ValueError:
            return False
    return is_vpn_host_alive(vpn_endpoint_host(conf_rel_path))


def find_dead_vpn_assignments() -> List[Dict[str, Any]]:
    """Liệt kê các kênh đang trỏ vào server VPN không còn phân giải được."""
    conn = connect_db(DB_PATH)
    rows = conn.execute(
        """SELECT id, username, note, country, publisher, vpn_config, vpn_location
           FROM channels WHERE trim(coalesce(vpn_config,''))<>'' ORDER BY id"""
    ).fetchall()
    conn.close()

    hosts = {}
    for r in rows:
        if str(r[5] or "").startswith((DIRECT_PREFIX, VPNGATE_PREFIX)):
            continue
        hosts.setdefault(vpn_endpoint_host(r[5]), []).append(r)

    dead = []
    with ThreadPoolExecutor(max_workers=32) as ex:
        results = dict(zip(hosts.keys(), ex.map(lambda h: is_vpn_host_alive(h, use_cache=False), hosts.keys())))
    for host, chans in hosts.items():
        if results.get(host):
            continue
        for r in chans:
            dead.append({
                "channel_id": r[0],
                "username": r[1] or (r[2] or ""),
                "country": (r[3] or "").upper(),
                "publisher": r[4] or "",
                "vpn_config": r[5],
                "vpn_location": r[6] or "",
                "dead_host": host or "(không đọc được Endpoint)",
            })
    return dead


def reassign_dead_vpns(apply: bool = True, refresh_profile_meta: bool = True) -> Dict[str, Any]:
    """Tự chuyển các kênh đang dính server chết sang server còn sống cùng nước.

    apply=False chỉ liệt kê để xem trước. Nếu kênh đã có profile thì cập nhật
    luôn toạ độ/thành phố trong profile_meta.json cho khớp điểm thoát mới
    (múi giờ không đổi vì vẫn cùng quốc gia).
    """
    dead = find_dead_vpn_assignments()
    moved, failed = [], []

    for item in dead:
        ch_id, country = item["channel_id"], item["country"] or "DE"
        if not apply:
            continue
        picked = None
        for _ in range(12):
            cand = pick_random_vpn(country)
            if cand and is_vpn_config_alive(cand["rel_path"]):
                picked = cand
                break
        if not picked:
            failed.append({**item, "error": f"Không tìm được server {country} còn sống"})
            continue

        conn = connect_db(DB_PATH)
        conn.execute("UPDATE channels SET vpn_config=?, vpn_location=? WHERE id=?",
                     (picked["rel_path"], picked["label"], ch_id))
        conn.commit()
        conn.close()

        if refresh_profile_meta:
            p_dir = PROFILES_DIR / f"channel_{ch_id}"
            if (p_dir / profile_factory.META_FILENAME).exists():
                cfg = profile_factory.resolve_profile_config(country, picked["label"])
                profile_factory.write_profile_meta(p_dir, cfg)

        # Tunnel cũ (nếu còn) đang trỏ vào server chết, phải bỏ đi.
        try:
            stop_wireguard_proxy(ch_id)
        except Exception:
            pass

        moved.append({**item, "new_config": picked["rel_path"], "new_location": picked["label"]})

    return {"dead_found": len(dead), "moved": len(moved), "failed": len(failed),
            "details": moved, "errors": failed, "dead": dead}


def refresh_nord_live_for_region(region: str, limit: int = 8) -> List[Dict[str, str]]:
    """Tự động tải danh sách server WireGuard mới nhất từ NordVPN API và ghi vào NordLive/ khi kho rỗng hoặc cần xoay."""
    cc = (region or "DE").strip().upper()
    if cc == "UK":
        cc = "GB"
    try:
        try:
            from bkt_web import nord_api as _napi
        except ImportError:
            import nord_api as _napi  # type: ignore
        key_file = BASE_DIR / ".nord_key"
        priv_key = (
            key_file.read_text(encoding="utf-8").strip()
            if key_file.exists() and key_file.read_text(encoding="utf-8").strip()
            else (_napi.get_nord_private_key() if hasattr(_napi, "get_nord_private_key") else _napi.DEFAULT_WIREGUARD_PRIVATE_KEY.strip())
        )
        if not priv_key:
            raise RuntimeError("Chưa cấu hình NordVPN Private Key / Token (bkt_web/.nord_key)")
        data = _napi.get_nord_servers_for_country(cc, limit=max(20, limit * 3), force_refresh=True)
        live_dir = VPN_CONFIGS_DIR / "NordLive"
        live_dir.mkdir(parents=True, exist_ok=True)
        written: List[Dict[str, str]] = []
        for srv in (data.get("servers") or [])[:limit]:
            host = str(srv.get("hostname") or "").strip().lower()
            pub = str(srv.get("public_key") or "").strip()
            if not host or not pub:
                continue
            conf_path = live_dir / f"{host}.conf"
            conf_path.write_text(
                "[Interface]\n"
                f"PrivateKey = {priv_key}\n"
                "Address = 10.5.0.2/16\n"
                "DNS = 103.86.96.100, 8.8.8.8, 1.1.1.1\n\n"
                "[Peer]\n"
                f"PublicKey = {pub}\n"
                "AllowedIPs = 0.0.0.0/0, ::/0\n"
                f"Endpoint = {host}:51820\n"
                "PersistentKeepalive = 25\n",
                encoding="utf-8",
            )
            try:
                os.chmod(conf_path, 0o600)
            except Exception:
                pass
            short = host.split(".")[0]
            city = srv.get("city") or cc
            rel = f"NordLive/{host}.conf"
            written.append({
                "rel_path": rel,
                "server": short,
                "city": city,
                "category": "Nord live",
                "label": f"{cc} • {city} • {short} (Nord live)",
                "country": cc,
            })
        return written
    except Exception:
        return []


def pick_random_vpn(country: str, require_alive: bool = True, max_tries: int = 12) -> Optional[Dict[str, str]]:
    """Bốc một config VPN theo mã quốc gia (ưu tiên tunnel vùng đang sống và NordLive có PublicKey mới nhất).

    Kho cũ còn lẫn những server NordVPN đã đổi PublicKey hoặc khai tử (dải de731-739, de1158…):
    vì vậy ưu tiên tuyệt đối:
      1. Tunnel cùng vùng đang mở sẵn & lắng nghe (nếu bật SHARE_TUNNEL) để tiết kiệm slot thiết bị NordVPN.
      2. Các file trong NordLive/ (chưa bị đánh dấu cooldown).
      3. Các file Standard_P2P còn phân giải được DNS và chưa bị cooldown.
    """
    c = (country or "DE").strip().upper()
    if c == "UK":
        c = "GB"

    if os.environ.get("TOKMATRIX_SHARE_TUNNEL", "1") != "0":
        with TUNNEL_LOCK:
            for info in ACTIVE_TUNNELS.values():
                conf = info.get("conf_rel_path") or ""
                if (
                    conf
                    and not is_config_cooled_down(conf)
                    and vpn_region_for("", conf) == c
                    and is_port_listening(info.get("socks_port", 0))
                ):
                    return {
                        "rel_path": conf,
                        "label": info.get("location") or format_vpn_location(conf),
                        "country": c,
                    }

    cat = get_vpn_catalog()
    confs = cat.get(c, [])
    if not confs:
        confs = cat.get("GB") or cat.get("US", [])
    if not confs:
        return None

    nord_live = [
        x for x in confs
        if str(x.get("rel_path", "")).startswith("NordLive/")
        and not is_config_cooled_down(x.get("rel_path", ""))
    ]
    if not nord_live:
        nord_live = refresh_nord_live_for_region(c, limit=6)
    p2p = [
        x for x in confs
        if "Standard_P2P" in x.get("rel_path", "")
        and not is_config_cooled_down(x.get("rel_path", ""))
    ]
    # Ưu tiên NordLive (có PublicKey mới nhất từ NordVPN API) trước khi trộn P2P
    pool = nord_live or p2p or confs
    if not require_alive:
        return random.choice(pool)

    for _ in range(min(max_tries, len(pool))):
        cand = random.choice(pool)
        if is_vpn_config_alive(cand.get("rel_path", "")):
            return cand
    if pool is nord_live and p2p:
        for _ in range(min(max_tries, len(p2p))):
            cand = random.choice(p2p)
            if is_vpn_config_alive(cand.get("rel_path", "")):
                return cand
    return random.choice(pool)

def pick_distinct_vpns(country: str, count: int, exclude: Optional[set] = None,
                       require_alive: bool = True) -> List[Dict[str, str]]:
    """
    Bốc `count` config cho cùng một quốc gia, KHÔNG hoàn lại, nên các tài khoản
    không dùng trùng server (và do đó không trùng IP).
    """
    if count <= 0:
        return []
    c = (country or "DE").strip().upper()
    if c == "UK":
        c = "GB"
    cat = get_vpn_catalog()
    confs = cat.get(c, []) or cat.get("GB") or cat.get("US", [])
    if not confs:
        return []
    nord_live = [
        x for x in confs
        if str(x.get("rel_path", "")).startswith("NordLive/")
        and not is_config_cooled_down(x.get("rel_path", ""))
    ]
    p2p = [
        x for x in confs
        if "Standard_P2P" in x.get("rel_path", "")
        and not is_config_cooled_down(x.get("rel_path", ""))
    ]
    pool = nord_live or p2p or confs

    excluded = exclude or set()
    excluded_stems = {_conf_server_key(str(e)) for e in excluded if e}
    preferred = [
        x for x in pool
        if x.get("rel_path") not in excluded
        and _conf_server_key(x.get("rel_path", "")) not in excluded_stems
    ] or pool

    # Ưu tiên các dải de13xx..de16xx và uk6xxx (nhiều /24 sạch, ít bị bão hoà hơn nhóm de11xx/de12xx/uk20xx cũ)
    tier1 = [
        x for x in preferred
        if not _conf_server_key(x.get("rel_path", "")).startswith(("de11", "de12", "uk20"))
    ]
    tier2 = [
        x for x in preferred
        if _conf_server_key(x.get("rel_path", "")).startswith(("de11", "de12", "uk20"))
    ]
    random.shuffle(tier1)
    random.shuffle(tier2)
    bag: List[Dict[str, str]] = list(reversed(tier1 + tier2))

    picked: List[Dict[str, str]] = []
    picked_stems: set = set()
    attempts = 0
    max_attempts = count * 20 + len(pool)
    while len(picked) < count and attempts < max_attempts:
        if not bag:
            fallback = [x for x in pool if _conf_server_key(x.get("rel_path", "")) not in picked_stems]
            if not fallback:  # mọi server đã dùng 1 lượt -> vòng mới, chia đều thay vì trả thiếu
                picked_stems.clear()
                fallback = list(pool)
            random.shuffle(fallback)
            bag = fallback
        cand = bag.pop()
        attempts += 1
        stem = _conf_server_key(cand.get("rel_path", ""))
        if stem in picked_stems:
            continue
        if require_alive and not is_vpn_config_alive(cand.get("rel_path", "")):
            continue
        picked_stems.add(stem)
        picked.append(cand)
    return picked


def vpn_region_for(country: str = "", vpn_config: str = "") -> str:
    """Xác định mã vùng VPN thực tế của kênh (ưu tiên tiền tố server 2 chữ cái trong vpn_config như id/th/jp/kr/de/gb/fr/us)."""
    if vpn_config:
        norm_rel = str(vpn_config).replace("\\", "/")
        stem = Path(norm_rel).stem.split(".")[0].lower()
        if norm_rel.startswith("PIALive/") or Path(norm_rel).parent.name == "PIALive":
            head = re.split(r"[_-]", stem, maxsplit=1)[0]
            if head in ("uk", "gb"):
                return "GB"
            if len(head) == 2 and head.isalpha():
                return head.upper()
        prefix = "".join(ch for ch in stem if ch.isalpha())
        if prefix in ("uk", "gb"):
            return "GB"
        if len(prefix) == 2 and any(ch.isdigit() for ch in stem):
            return prefix.upper()
    c = (country or "").strip().upper()
    if c == "UK":
        return "GB"
    return c or "DE"


def pick_shared_vpn_for_country(country: str, vpn_config: str = "") -> Optional[Dict[str, str]]:
    """Chọn 1 file .conf dùng chung cho cả nhóm quốc gia/vùng (ưu tiên tunnel đang sống hoặc NordLive đang gán nhiều nhất)."""
    region = vpn_region_for(country, vpn_config)
    catalog_list = get_vpn_catalog().get(region, [])
    has_nord_live = any(c["rel_path"].startswith("NordLive/") for c in catalog_list)
    with TUNNEL_LOCK:
        for info in ACTIVE_TUNNELS.values():
            conf = info.get("conf_rel_path") or ""
            if (
                conf
                and not is_config_cooled_down(conf)
                and vpn_region_for("", conf) == region
                and is_port_listening(info.get("socks_port", 0))
            ):
                return {"rel_path": conf, "label": info.get("location") or format_vpn_location(conf), "country": region}
    try:
        conn = connect_db(DB_PATH)
        try:
            rows = conn.execute(
                """SELECT vpn_config, vpn_location, COUNT(*) AS cnt
                   FROM channels
                   WHERE trim(coalesce(vpn_config,''))<>''
                   GROUP BY vpn_config
                   ORDER BY CASE WHEN vpn_config LIKE 'NordLive/%' THEN 0 ELSE 1 END, cnt DESC"""
            ).fetchall()
        finally:
            conn.close()
        for conf, loc, _cnt in rows:
            if has_nord_live and not conf.startswith("NordLive/"):
                continue
            if vpn_region_for("", conf) != region or is_config_cooled_down(conf):
                continue
            try:
                resolve_vpn_config(conf)
            except Exception:
                continue
            if is_vpn_config_alive(conf):
                return {"rel_path": conf, "label": loc or format_vpn_location(conf), "country": region}
    except Exception:
        pass
    return pick_random_vpn(region, require_alive=True)


def consolidate_shared_vpns() -> Dict[str, Any]:
    """Phân bổ 1 Acc = 1 VPN riêng biệt (chống trùng IP tuyệt đối giữa các tài khoản ở cả Tab 1 và Tab 12/13)."""
    conn = connect_db(DB_PATH)
    try:
        rows = conn.execute("SELECT id, country, COALESCE(vpn_config,'') FROM channels ORDER BY id").fetchall()
        staged_used = set()
        try:
            staged_used = {
                str(r[0])
                for r in conn.execute("SELECT vpn_config FROM tiktok_staged_accounts WHERE trim(coalesce(vpn_config,''))<>''").fetchall()
                if r[0]
            }
        except Exception:
            pass

        by_region: Dict[str, List[int]] = {}
        for ch_id, country, vpn_conf in rows:
            by_region.setdefault(vpn_region_for(country or "", vpn_conf or ""), []).append(int(ch_id))

        updated = 0
        changed_ids: List[int] = []
        assigned: Dict[str, str] = {}
        global_used = set(staged_used)
        for region, ch_ids in by_region.items():
            picks = pick_distinct_vpns(region, len(ch_ids), exclude=global_used, require_alive=True)
            if not picks:
                continue
            assigned[region] = f"{len(picks)} distinct VPNs"
            for idx_c, ch_id in enumerate(ch_ids):
                picked = picks[idx_c % len(picks)]
                global_used.add(picked["rel_path"])
                cur = conn.execute(
                    "UPDATE channels SET vpn_config=?, vpn_location=?, country=? "
                    "WHERE id=? AND (COALESCE(vpn_config,'')!=? OR COALESCE(country,'')!=?)",
                    (picked["rel_path"], picked["label"], region, ch_id, picked["rel_path"], region),
                )
                if cur.rowcount:
                    updated += cur.rowcount
                    changed_ids.append(int(ch_id))
        conn.commit()
    finally:
        conn.close()
    if changed_ids and os.environ.get("TOKMATRIX_AUTO_SOAK_ON_VPN_SWITCH", "0") == "1":
        try:
            from bkt_web import account_pacing
            account_pacing.set_rest(changed_ids, days=1.0, reason="ngâm VPN mới 24h sau khi đổi VPN")
        except Exception:
            pass
    return {
        "total_channels": len(rows),
        "updated": updated,
        "regions": assigned,
        "by_region": assigned,
    }


def failover_regional_vpn(failed_conf: str, country: str = "") -> Optional[Dict[str, str]]:
    """Không còn xoay server: 1 acc = 1 server Nord cố định (12/11/2026). Trước đây hàm này gán server mới cho mọi
    acc đang dùng failed_conf → acc nhảy IP sau mỗi lần tunnel lỗi. Trả None: caller giữ server cũ / hoãn lượt."""
    return None


def assign_unique_vpn(channel_id: int, country: str) -> Optional[str]:
    """Gán cho kênh một config VPN chưa kênh nào dùng (cùng nước), lưu vào channels.vpn_config.

    Mỗi acc phải ra Internet từ MỘT IP riêng cố định: 26/09 lối quét kênh cũ dồn 61 acc vào cùng
    uk6083 (và acc Đức vào IP Anh) → TikTok thấy nhiều acc chung IP.
    """
    conn = connect_db(DB_PATH)
    changed = False
    try:
        used = {r[0] for r in conn.execute("SELECT vpn_config FROM channels WHERE trim(coalesce(vpn_config,''))<>''")}
        picked = pick_distinct_vpns(country or "GB", 1, exclude=used)
        if not picked or picked[0]["rel_path"] in used:
            return None
        rel = picked[0]["rel_path"]
        cur = conn.execute("UPDATE channels SET vpn_config=?, vpn_location=? WHERE id=? AND trim(coalesce(vpn_config,''))=''",
                     (rel, picked[0]["label"], channel_id))
        changed = bool(cur.rowcount)
        conn.commit()
        row = conn.execute("SELECT vpn_config FROM channels WHERE id=?", (channel_id,)).fetchone()
        return (row[0] if row else "") or None
    finally:
        conn.close()
        if changed and os.environ.get("TOKMATRIX_AUTO_SOAK_ON_VPN_SWITCH", "0") == "1":
            try:
                from bkt_web import account_pacing
                account_pacing.set_rest([int(channel_id)], days=1.0, reason="ngâm VPN mới 24h sau khi gán VPN")
            except Exception:
                pass


def is_port_listening(port: int) -> bool:
    """Checks if a local TCP port is accepting connections."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            return s.connect_ex(('127.0.0.1', port)) == 0
    except Exception:
        return False

def build_sanitized_wireproxy_config(conf_rel_path: str, socks_port: int, http_port: int = 0) -> str:
    """
    Reads a WireGuard .conf file, sanitizes malformed keys,
    adds reliable global DNS servers, and sets up [Socks5].
    """
    full_path = resolve_vpn_config(conf_rel_path)

    with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    sanitized_lines = []
    dns_written = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if stripped.lower().startswith("privatekey"):
            parts = line.split("=", 1)
            val = parts[1].strip()
            if not val:
                key_file = BASE_DIR / ".nord_key"
                if key_file.exists():
                    val = key_file.read_text(encoding="utf-8", errors="ignore").strip()
                if not val:
                    try:
                        from bkt_web import nord_api as _napi
                        val = _napi.get_nord_private_key()
                    except Exception:
                        val = os.environ.get("NORDVPN_WIREGUARD_PRIVATE_KEY", "").strip()
            if not val:
                raise RuntimeError("Chưa cấu hình NordVPN Private Key / Token (bkt_web/.nord_key)")
            # WireGuard base64 key is exactly 44 characters ending with '='
            if len(val) > 44:
                val = val[:44]
            sanitized_lines.append(f"PrivateKey = {val}\n")
        elif stripped.lower().startswith("dns"):
            # Giữ DNS nội bộ PIA cho PIALive/ kèm fallback công khai; Nord dùng 103.86.96.100
            if str(conf_rel_path).replace("\\", "/").startswith("PIALive/"):
                raw_dns = line.split("=", 1)[1].strip() if "=" in line else ""
                sanitized_lines.append(f"DNS = {raw_dns}, 1.1.1.1, 8.8.8.8\n" if raw_dns else "DNS = 1.1.1.1, 8.8.8.8\n")
            else:
                sanitized_lines.append("DNS = 103.86.96.100, 8.8.8.8, 1.1.1.1\n")
            dns_written = True
        else:
            sanitized_lines.append(line)

    if not dns_written:
        # File .conf không khai DNS thì tự chèn, nếu không tunnel sẽ đi theo
        # resolver của máy và lộ vùng thật khi phân giải tên miền.
        for idx, line in enumerate(sanitized_lines):
            if line.strip().lower().startswith("[interface]"):
                sanitized_lines.insert(idx + 1, "DNS = 103.86.96.100, 8.8.8.8, 1.1.1.1\n")
                break

    sanitized_lines.append("\n[Socks5]\n")
    sanitized_lines.append(f"BindAddress = 127.0.0.1:{socks_port}\n")

    return "".join(sanitized_lines)

def _public_tunnel(info: Dict[str, Any]) -> Dict[str, Any]:
    """Bản sao không kèm đối tượng Popen, để trả ra ngoài thì JSON hoá được."""
    return {k: v for k, v in info.items() if k != "proc"}


def _discard_tunnel(active: Dict[str, Any]) -> None:
    """Kết thúc tiến trình và xoá file config tạm của một tunnel đã bỏ."""
    conf_rel = str(active.get("conf_rel_path") or "")
    if conf_rel:
        _record_nord_peer(conf_rel)
    proc = active.get("proc")
    if proc:
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=1)
            except Exception:
                pass
        conf_file = active.get("conf_file")
        if conf_file:
            # File này chứa PrivateKey của WireGuard, không được để lại trong /tmp.
            Path(conf_file).unlink(missing_ok=True)
    # Tunnel "adopt" từ tiến trình khác (proc=None) thuộc về tiến trình đó: không kill, không xoá conf của nó.


_reaper_started = False


def _ensure_reaper() -> None:
    """Luồng nền tắt tunnel quét/kiểm kênh hết hạn, kể cả khi không còn ai mở tunnel mới."""
    global _reaper_started
    with TUNNEL_LOCK:
        if _reaper_started:
            return
        _reaper_started = True

    def loop() -> None:
        while True:
            time.sleep(60)
            try:
                reap_idle_tunnels()
            except Exception:
                pass

    threading.Thread(target=loop, name="vpn-tunnel-reaper", daemon=True).start()


def _is_pia_conf(conf_rel_path: str) -> bool:
    return str(conf_rel_path or "").replace("\\", "/").startswith("PIALive/")


def _pia_blocked_for(region: str) -> bool:
    """Chặn PIA cho các nước khai báo qua TOKMATRIX_PIA_BLOCK_COUNTRIES (mặc định mở tất cả, kể cả GB)."""
    reg = vpn_region_for(region, "")
    raw = os.environ.get("TOKMATRIX_PIA_BLOCK_COUNTRIES", "")
    blocked = {vpn_region_for(x.strip(), "") for x in raw.split(",") if x.strip()}
    return bool(reg and reg in blocked)


def _pick_stable_pia_conf(channel_id: Any, region: str) -> Optional[str]:
    """Chọn 1 file PIALive/ cố định theo channel_id trong cùng nước để mỗi acc giữ cùng 1 region PIA."""
    reg = vpn_region_for(region, "")
    if _pia_blocked_for(reg):
        return None
    confs = sorted(
        c["rel_path"]
        for c in get_vpn_catalog().get(reg, [])
        if _is_pia_conf(c.get("rel_path", "")) and not is_config_cooled_down(c.get("rel_path", ""))
    )
    if not confs:
        return None
    cid_s = str(channel_id or "0")
    idx = abs(int(cid_s)) if cid_s.lstrip("-").isdigit() else sum(ord(ch) for ch in cid_s)
    return confs[idx % len(confs)]


def _ensure_pia_conf_fresh(conf_rel_path: str, force: bool = False) -> None:
    """Tự đăng ký lại key PIA khi file cũ (>2h) hoặc vừa lỗi handshake."""
    if not _is_pia_conf(conf_rel_path):
        return
    try:
        from bkt_web import pia_gen as _pia
    except ImportError:
        try:
            import pia_gen as _pia  # type: ignore
        except ImportError:
            return
    _pia.ensure_fresh_conf(conf_rel_path, max_age_sec=7200, force=force)


_PROVIDER_HEALTH_WINDOW_SEC = 1800.0  # cửa sổ trượt 30 phút
_PROVIDER_HEALTH_MAXLEN = 120
_PROVIDER_HEALTH: Dict[str, deque] = {
    "nord": deque(maxlen=_PROVIDER_HEALTH_MAXLEN),
    "pia": deque(maxlen=_PROVIDER_HEALTH_MAXLEN),
}


def _record_provider_result(provider: str, ok: bool) -> None:
    if provider not in _PROVIDER_HEALTH:
        return
    now = time.time()
    cutoff = now - _PROVIDER_HEALTH_WINDOW_SEC
    with TUNNEL_LOCK:
        dq = _PROVIDER_HEALTH[provider]
        dq.append((now, bool(ok)))
        while dq and dq[0][0] < cutoff:
            dq.popleft()


def _provider_stats_locked(provider: str, now: float) -> Tuple[int, int, float]:
    cutoff = now - _PROVIDER_HEALTH_WINDOW_SEC
    dq = _PROVIDER_HEALTH[provider]
    while dq and dq[0][0] < cutoff:
        dq.popleft()
    total = len(dq)
    ok_cnt = sum(1 for _, ok in dq if ok)
    fail_cnt = total - ok_cnt
    err_rate = (fail_cnt / total) if total else 0.0
    return ok_cnt, fail_cnt, err_rate


def _pia_share_ratio() -> float:
    """Tỷ lệ [0.05..0.95] phiên ưu tiên đi PIA dựa trên tỷ lệ lỗi 30 phút gần nhất của Nord vs PIA."""
    now = time.time()
    with TUNNEL_LOCK:
        n_ok, n_fail, n_err = _provider_stats_locked("nord", now)
        p_ok, p_fail, p_err = _provider_stats_locked("pia", now)
    n_tot, p_tot = n_ok + n_fail, p_ok + p_fail
    # Chưa đủ 3 mẫu thì chấm 0.85 để chia cân bằng ~50/50 và thu thập mẫu đều cả 2 bên
    n_score = max(0.05, 1.0 - n_err) if n_tot >= 3 else 0.85
    p_score = max(0.05, 1.0 - p_err) if p_tot >= 3 else 0.85
    # Bình phương để nghiêng nhanh về bên ít connect lỗi hơn (vd 50% vs 10% lỗi -> 76% sang bên khỏe)
    raw = (p_score * p_score) / (n_score * n_score + p_score * p_score)
    # Bên nào gãy nặng (>=70% lỗi sau >=4 mẫu) thì cho phép dồn tới 95% sang bên khỏe, vẫn giữ 5% probe tự hồi phục
    severe = (n_tot >= 4 and n_err >= 0.70) or (p_tot >= 4 and p_err >= 0.70)
    lo, hi = (0.05, 0.95) if severe else (0.15, 0.85)
    return max(lo, min(hi, raw))


def _choose_primary_provider(channel_id: Any) -> str:
    """Chọn 'pia' hay 'nord' ổn định theo channel_id với trọng số nghiêng về bên ít lỗi hơn."""
    bucket = zlib.crc32(str(channel_id or "0").encode("utf-8")) % 100
    return "pia" if bucket < round(_pia_share_ratio() * 100) else "nord"


def get_provider_health() -> Dict[str, Any]:
    now = time.time()
    with TUNNEL_LOCK:
        n_ok, n_fail, n_err = _provider_stats_locked("nord", now)
        p_ok, p_fail, p_err = _provider_stats_locked("pia", now)
    pia_pct = round(_pia_share_ratio() * 100)
    return {
        "mode": os.environ.get("TOKMATRIX_VPN_PROVIDER", "").strip().lower() or "nord",
        "fallback": os.environ.get("TOKMATRIX_PIA_FALLBACK", "0") == "1",
        "window_sec": int(_PROVIDER_HEALTH_WINDOW_SEC),
        "pia_share_pct": pia_pct,
        "nord_share_pct": 100 - pia_pct,
        "nord": {"ok": n_ok, "fail": n_fail, "total": n_ok + n_fail, "err_rate": round(n_err, 3)},
        "pia": {"ok": p_ok, "fail": p_fail, "total": p_ok + p_fail, "err_rate": round(p_err, 3)},
    }


def _make_room_locked(scan: bool) -> List[Any]:
    """Gọi khi đang giữ TUNNEL_LOCK, trước khi dựng tunnel mới: tắt tunnel quét dùng lâu nhất nếu vượt
    MAX_SCAN_TUNNELS (tunnel quét mới) hoặc MAX_TUNNELS (mọi tunnel Nord; tunnel PIA không tính vào giới hạn Nord)."""
    evicted: List[Any] = []
    while True:
        nord_items = [
            (key, info) for key, info in ACTIVE_TUNNELS.items()
            if not _is_pia_conf(info.get("conf_rel_path") or "")
        ]
        scans = sorted(((info["expires_at"], key) for key, info in nord_items if info.get("expires_at")),
                       key=lambda item: item[0])
        over = len(nord_items) >= MAX_TUNNELS or (scan and len(scans) >= MAX_SCAN_TUNNELS)
        if not over:
            return evicted
        if scans:
            key = scans[0][1]
        elif len(nord_items) >= MAX_TUNNELS:
            # chỉ tắt tunnel bỏ quên (không acc nào giữ, đã > 10 phút); tunnel đang có acc giữ thì không bao giờ
            # tắt, kể cả đăng lâu > 10 phút — tắt giữa chừng làm hỏng lượt đăng
            now_s = time.time()
            stale_pub = sorted(
                (info.get("started_at", 0), k)
                for k, info in nord_items
                if not any(h != "os_shared" and not (isinstance(h, str) and h.startswith("conf:")) for h in (_TUNNEL_HOLDERS.get(str(k)) or ()))
                and (now_s - float(info.get("started_at") or 0)) > 600
            )
            if not stale_pub:
                return evicted
            key = stale_pub[0][1]
        else:
            return evicted
        _discard_tunnel(ACTIVE_TUNNELS.pop(key))
        _drop_aliases_for_key(key)
        evicted.append(key)


GLOBAL_SLOT_WAIT_SEC = {"upload": 300.0, "scan": 30.0}


def _is_nord_counted_conf(conf_rel_path: str) -> bool:
    conf = str(conf_rel_path or "").strip()
    return bool(conf) and not _is_pia_conf(conf) and not conf.startswith((DIRECT_PREFIX, VPNGATE_PREFIX))


def _record_nord_peer(conf_rel_path: str) -> None:
    if NORD_PEER_TTL_SEC <= 0 or not _is_nord_counted_conf(conf_rel_path):
        return
    with TUNNEL_LOCK:
        _RECENT_NORD_CONFS[str(conf_rel_path).strip()] = time.time()


def _occupied_nord_confs_locked(now: Optional[float] = None) -> set:
    """Tập server NordVPN đang chiếm suất phía Nord (gồm tunnel đang mở + peer vừa tắt còn trong NORD_PEER_TTL_SEC)."""
    now_s = time.time() if now is None else now
    occupied = set()
    for k, info in ACTIVE_TUNNELS.items():
        c = str(info.get("conf_rel_path") or "").strip()
        if not c:
            occupied.add(f"__key:{k}")
        elif _is_nord_counted_conf(c):
            occupied.add(c)
    if NORD_PEER_TTL_SEC > 0:
        cutoff = now_s - NORD_PEER_TTL_SEC
        for c in [k for k, ts in list(_RECENT_NORD_CONFS.items()) if ts < cutoff]:
            _RECENT_NORD_CONFS.pop(c, None)
        occupied.update(_RECENT_NORD_CONFS.keys())
    return occupied


def _wait_global_slot(channel_id: Any, conf_rel_path: str, scan: bool) -> None:
    """Trần cứng MAX_TUNNELS gồm cả peer Nord vừa tắt chưa hết TTL phía NordLynx (PIA/DIRECT/VPNGATE bỏ qua).
    shortcut: kiểm tra rồi mới dựng nên 2 lượt cùng lúc có thể vượt trần 1 tunnel; cần chính xác thì giữ chỗ trong lock."""
    if not _is_nord_counted_conf(conf_rel_path):
        return
    deadline = time.time() + GLOBAL_SLOT_WAIT_SEC["scan" if scan else "upload"]
    while True:
        with TUNNEL_LOCK:
            existing = ACTIVE_TUNNELS.get(channel_id)
            if existing and existing.get("conf_rel_path") == conf_rel_path:
                return
            _make_room_locked(scan=scan)
            occupied = _occupied_nord_confs_locked()
            if str(conf_rel_path).strip() in occupied or len(occupied) < MAX_TUNNELS:
                return
        if time.time() >= deadline:
            raise RegionTunnelBusy(f"Đang dùng đủ {MAX_TUNNELS} slot NordVPN (gồm peer chờ nhả) — hoãn lượt này")
        time.sleep(3)


def _proc_start_ticks(pid: int) -> Optional[int]:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return int(stat.rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def _discover_os_wireproxy_tunnels() -> List[Dict[str, Any]]:
    """Quét toàn bộ tiến trình wireproxy đang chạy trên hệ điều hành (Windows, macOS & Linux) cùng cổng SOCKS5 và vùng của chúng."""
    found: List[Dict[str, Any]] = []

    def _parse_conf(conf_file: str) -> Tuple[int, str, str]:
        socks_port = 0
        endpoint_host = ""
        if conf_file and os.path.exists(conf_file):
            try:
                txt = Path(conf_file).read_text(encoding="utf-8", errors="ignore")
                m_bind = re.search(r"BindAddress\s*=\s*127\.0\.0\.1:(\d+)", txt)
                if m_bind:
                    socks_port = int(m_bind.group(1))
                m_ep = re.search(r"Endpoint\s*=\s*([^:\s]+)", txt)
                if m_ep:
                    endpoint_host = m_ep.group(1).strip().lower()
            except Exception:
                pass
        if not endpoint_host and conf_file:
            m_stem = re.search(r"([a-z]{2}\d+)", Path(conf_file).name.lower())
            if m_stem:
                endpoint_host = f"{m_stem.group(1)}.nordvpn.com"
        region = vpn_region_for("", endpoint_host) if endpoint_host else ""
        return socks_port, endpoint_host, region

    try:
        import psutil
        for proc in psutil.process_iter(["pid", "ppid", "name", "cmdline"]):
            try:
                info = proc.info
                name_low = str(info.get("name") or "").lower()
                cmdline = info.get("cmdline") or []
                cmd_str = " ".join(str(x) for x in cmdline)
                # Chỉ đúng tiến trình wireproxy: shell/script có chữ "wireproxy" trong dòng lệnh từng bị coi là tunnel chết và bị giết.
                exe = os.path.basename(str(cmdline[0])).lower() if cmdline else ""
                if name_low.removesuffix(".exe") != "wireproxy" and exe.removesuffix(".exe") != "wireproxy":
                    continue
                conf_file = ""
                for idx, arg in enumerate(cmdline):
                    if arg == "-c" and idx + 1 < len(cmdline):
                        conf_file = str(cmdline[idx + 1]).strip()
                        break
                if not conf_file:
                    m_conf = re.search(r"-c\s+([^\s]+)", cmd_str)
                    conf_file = m_conf.group(1).strip() if m_conf else ""
                socks_port, endpoint_host, region = _parse_conf(conf_file)
                found.append({
                    "pid": int(info["pid"]),
                    "ppid": int(info.get("ppid") or 0),
                    "conf_file": conf_file,
                    "socks_port": socks_port,
                    "endpoint_host": endpoint_host,
                    "region": region,
                })
            except Exception:
                continue
        return found
    except Exception:
        pass

    if sys.platform == "win32":
        return found

    try:
        out = subprocess.run(
            ["ps", "-axo", "pid,ppid,command"],
            capture_output=True,
            text=True,
            timeout=3,
        ).stdout
    except Exception:
        return found

    for line in (out or "").splitlines():
        s = line.strip()
        if "wireproxy" not in s or "python" in s or "grep" in s:
            continue
        parts = s.split(None, 2)
        if len(parts) < 3 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        pid = int(parts[0])
        ppid = int(parts[1])
        cmd = parts[2]
        exe_bin = os.path.basename(cmd.split()[0]).lower() if cmd.split() else ""
        if exe_bin.removesuffix(".exe") != "wireproxy":
            continue
        m_conf = re.search(r"-c\s+([^\s]+)", cmd)
        conf_file = m_conf.group(1).strip() if m_conf else ""
        socks_port, endpoint_host, region = _parse_conf(conf_file)
        if not socks_port:
            try:
                lsof_bin = "/usr/sbin/lsof" if os.path.isfile("/usr/sbin/lsof") else "lsof"
                lsof_out = subprocess.run(
                    [lsof_bin, "-Pan", "-p", str(pid), "-iTCP", "-sTCP:LISTEN"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                ).stdout
                m_port = re.search(r"127\.0\.0\.1:(\d+)", lsof_out or "")
                if m_port:
                    socks_port = int(m_port.group(1))
            except Exception:
                pass
        found.append({
            "pid": pid,
            "ppid": ppid,
            "conf_file": conf_file,
            "socks_port": socks_port,
            "endpoint_host": endpoint_host,
            "region": region,
        })
    return found


def _pid_exists_cross_platform(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        import psutil
        return psutil.pid_exists(pid)
    except Exception:
        if sys.platform == "win32":
            return False
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def _kill_pid_cross_platform(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        import psutil
        p = psutil.Process(pid)
        p.terminate()
        try:
            p.wait(timeout=1.5)
        except Exception:
            p.kill()
        return True
    except Exception:
        if sys.platform == "win32":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(pid)],
                    capture_output=True,
                    timeout=3,
                    **_popen_no_window_kwargs(),
                )
                return True
            except Exception:
                return False
        try:
            os.kill(pid, 15)
            return True
        except OSError:
            return False


def cleanup_orphan_tunnels(force_trim: bool = False, keep_region: str = "") -> List[int]:
    """Dọn tiến trình wireproxy mồ côi hoặc dư thừa trên Windows, macOS và Linux để giải phóng slot NordVPN."""
    with TUNNEL_LOCK:
        managed = {info.get("pid") for info in ACTIVE_TUNNELS.values() if info.get("pid")}
    try:
        from bkt_web import nord_api as _na
        for _ninfo in list(getattr(_na, "ACTIVE_NORD_TUNNELS", {}).values()):
            _np = _ninfo.get("proc")
            if _np and getattr(_np, "pid", None):
                managed.add(_np.pid)
    except Exception:
        pass
    resident_ports: set = set()
    try:
        for res_f in PROFILES_DIR.glob("channel_*/resident_session.json"):
            try:
                r_info = json.loads(res_f.read_text(encoding="utf-8") or "{}")
                c_pid = int(r_info.get("chrome_pid") or 0)
                s_port = int(r_info.get("socks_port") or 0)
                if s_port > 0 and c_pid > 0 and _pid_exists_cross_platform(c_pid):
                    resident_ports.add(s_port)
            except Exception:
                pass
    except Exception:
        pass
    active_chrome_ports: set = set()
    try:
        import psutil
        for proc in psutil.process_iter(["name", "cmdline"]):
            try:
                cmd_s = " ".join(str(x) for x in (proc.info.get("cmdline") or []))
                if "chrome" in cmd_s.lower() or "chromium" in cmd_s.lower():
                    for m_p in re.findall(r"127\.0\.0\.1:(\d+)", cmd_s):
                        active_chrome_ports.add(int(m_p))
            except Exception:
                continue
    except Exception:
        if sys.platform != "win32":
            try:
                ps_out = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True, timeout=3).stdout or ""
                for cmd_s in ps_out.splitlines():
                    if "chrome" in cmd_s.lower() or "chromium" in cmd_s.lower():
                        for m_p in re.findall(r"127\.0\.0\.1:(\d+)", cmd_s):
                            active_chrome_ports.add(int(m_p))
            except Exception:
                pass
    killed: List[int] = []
    my_pid = os.getpid()
    tmp_dirs = {Path(tempfile.gettempdir()).resolve()}
    if sys.platform != "win32":
        tmp_dirs.add(Path("/tmp").resolve())
    kept_working_for_region = False

    for item in _discover_os_wireproxy_tunnels():
        pid = item["pid"]
        if pid in managed:
            continue
        ppid = item["ppid"]
        port = item["socks_port"]
        if port and (port in resident_ports or port in active_chrome_ports) and is_port_listening(port):
            continue
        region = item["region"]
        conf_file = item["conf_file"]

        # Tunnel còn sống của tiến trình KHÁC (worker relogin, script đăng tay...) là của nó — không kill chéo.
        parent_alive = ppid > 1 and _pid_exists_cross_platform(ppid)
        # Kể cả khi đang khởi động (cổng SOCKS chưa mở): giết lúc đó làm tunnel của worker relogin / web chết lẫn nhau.
        if parent_alive and ppid != my_pid:
            continue

        is_orphan = ppid <= 1 or not parent_alive
        port_dead = not port or not is_port_listening(port)
        if not is_orphan and not port_dead and not force_trim:
            continue

        if (
            keep_region
            and region == keep_region
            and not kept_working_for_region
            and not port_dead
            and tunnel_reaches(port, timeout=4)
        ):
            kept_working_for_region = True
            continue

        if _kill_pid_cross_platform(pid):
            killed.append(pid)
        if conf_file:
            cp = Path(conf_file)
            try:
                if cp.suffix == ".conf" and cp.parent.resolve() in tmp_dirs:
                    cp.unlink(missing_ok=True)
            except Exception:
                pass
    return killed


def _reuse_or_adopt_working_region_tunnel(channel_id: Any, conf_rel_path: str, probe) -> Optional[Dict[str, Any]]:
    """Tái sử dụng tunnel đang mở NHƯNG bắt buộc phải khớp đúng server (`want_srv`) đã gán cho tài khoản để giữ nguyên IP VPN cố định."""
    if not os.environ.get("TOKMATRIX_SHARE_TUNNEL", "1") != "0":
        return None
    region = vpn_region_for("", conf_rel_path)
    want_srv = _conf_server_key(conf_rel_path)
    if not region:
        return None

    # 1. Kiểm tra trong ACTIVE_TUNNELS của tiến trình hiện tại (chỉ dùng lại khi trùng đúng server want_srv)
    with TUNNEL_LOCK:
        candidates = [
            (k, dict(info))
            for k, info in ACTIVE_TUNNELS.items()
            if vpn_region_for("", info.get("conf_rel_path") or "") == region
            and (not want_srv or _conf_server_key(info.get("conf_rel_path") or "") == want_srv)
            and is_port_listening(info.get("socks_port", 0))
        ]
    for key, info in candidates:
        port = int(info.get("socks_port") or 0)
        if port and probe(port):
            with TUNNEL_LOCK:
                if key in ACTIVE_TUNNELS:
                    _TUNNEL_ALIAS[channel_id] = str(key)
                    holders = _TUNNEL_HOLDERS.setdefault(str(key), set())
                    holders.add(channel_id)
                    ACTIVE_TUNNELS[key].pop("expires_at", None)
                    pub = _public_tunnel(ACTIVE_TUNNELS[key])
                    pub["channel_id"] = channel_id
                    return pub

    # 2. Kiểm tra tiến trình wireproxy đang chạy sẵn ở tầng OS (chỉ nhận khi trùng đúng server want_srv)
    for os_tun in _discover_os_wireproxy_tunnels():
        port = int(os_tun.get("socks_port") or 0)
        host = os_tun.get("endpoint_host") or ""
        short = host.split(".")[0].lower() if host else ""
        if (
            os_tun.get("region") == region
            and (not want_srv or short == want_srv)
            and port
            and is_port_listening(port)
            and probe(port)
        ):
            adopted_conf = conf_rel_path
            if host and (VPN_CONFIGS_DIR / "NordLive" / f"{host}.conf").exists():
                adopted_conf = f"NordLive/{host}.conf"
            key = _shared_key(adopted_conf)
            with TUNNEL_LOCK:
                tunnel_info = {
                    "channel_id": key,
                    "conf_rel_path": adopted_conf,
                    "socks_port": port,
                    "socks5_url": f"socks5://127.0.0.1:{port}",
                    "proc": None,
                    "pid": os_tun.get("pid"),
                    "conf_file": os_tun.get("conf_file") or "",
                    "started_at": int(time.time()),
                    "location": format_vpn_location(adopted_conf) or f"{region} ({short})",
                }
                ACTIVE_TUNNELS[key] = tunnel_info
                _TUNNEL_ALIAS[channel_id] = key
                holders = _TUNNEL_HOLDERS.setdefault(key, set())
                holders.add("os_shared")
                holders.add(channel_id)
                pub = _public_tunnel(tunnel_info)
                pub["channel_id"] = channel_id
                return pub
    return None


def tunnel_count() -> Dict[str, int]:
    with TUNNEL_LOCK:
        scan = sum(1 for info in ACTIVE_TUNNELS.values() if info.get("expires_at"))
        return {"total": len(ACTIVE_TUNNELS), "scan": scan, "publish": len(ACTIVE_TUNNELS) - scan}


def reap_idle_tunnels(now: Optional[float] = None) -> int:
    """Tắt tunnel mở với idle_ttl (quét/kiểm kênh) đã quá hạn. Tunnel không có hạn (đăng bài) không bị đụng."""
    now = time.time() if now is None else now
    with TUNNEL_LOCK:
        expired = [key for key, info in ACTIVE_TUNNELS.items()
                   if info.get("expires_at") and info["expires_at"] < now]
    for key in expired:
        stop_wireguard_proxy(key)
    return len(expired)


VPNGATE_PREFIX = "VPNGATE/"


def _vpngate_tunnel(channel_id: Any, conf_rel_path: str) -> Dict[str, Any]:
    """vpn_config "VPNGATE/<cổng>": VPN Gate (OpenVPN tình nguyện) chạy sẵn trong container của root, mở SOCKS5 ở
    127.0.0.1:<cổng>. Web không điều khiển Docker; chỉ kiểm tra cổng còn sống và đi được ra ngoài."""
    try:
        port = int(conf_rel_path[len(VPNGATE_PREFIX):].split("/")[0])
    except ValueError:
        raise RuntimeError(f"vpn_config VPN Gate sai dạng: {conf_rel_path}")
    if not is_port_listening(port) or not tunnel_reaches(port):
        raise RuntimeError(f"Cổng VPN Gate {port} không chạy hoặc không ra được mạng")
    return {"channel_id": channel_id, "conf_rel_path": conf_rel_path, "socks_port": port,
            "socks5_url": f"socks5://127.0.0.1:{port}", "pid": 0, "started_at": int(time.time()),
            "location": f"VPN Gate (cổng {port})"}


DIRECT_PREFIX = "DIRECT/"


def _direct_tunnel(channel_id: Any, conf_rel_path: str) -> Dict[str, Any]:
    """vpn_config "DIRECT/<cổng>": không VPN, đi thẳng IP của VPS qua SOCKS5 127.0.0.1:<cổng> (container
    microsocks `direct-<cổng>` do root chạy). Nhiều acc dùng chung IP này là chủ ý (acc DE từ 11/2026)."""
    try:
        port = int(conf_rel_path[len(DIRECT_PREFIX):].split("/")[0])
    except ValueError:
        raise RuntimeError(f"vpn_config DIRECT sai dạng: {conf_rel_path}")
    if not is_port_listening(port) or not tunnel_reaches(port):
        raise RuntimeError(f"Cổng đi thẳng {port} không chạy hoặc không ra được mạng")
    return {"channel_id": channel_id, "conf_rel_path": conf_rel_path, "socks_port": port,
            "socks5_url": f"socks5://127.0.0.1:{port}", "pid": 0, "started_at": int(time.time()),
            "location": f"IP trực tiếp (cổng {port}, không VPN)"}


def _fixed_socks_tunnel(channel_id: Any, conf_rel_path: str) -> Optional[Dict[str, Any]]:
    """Cổng SOCKS cố định (VPN Gate / đi thẳng): không dựng wireproxy, không xoay server Nord. Khác → None."""
    conf = str(conf_rel_path or "")
    if conf.startswith(VPNGATE_PREFIX):
        return _vpngate_tunnel(channel_id, conf)
    if conf.startswith(DIRECT_PREFIX):
        return _direct_tunnel(channel_id, conf)
    return None


def start_wireguard_proxy(channel_id: Any, conf_rel_path: str, idle_ttl: Optional[int] = None) -> Dict[str, Any]:
    """
    Bật hoặc dùng lại một tiến trình wireproxy nền cho một thực thể, trên một
    cổng SOCKS5 cục bộ riêng.

    idle_ttl (giây): tunnel tự tắt khi quá hạn kể từ lần dùng cuối (reap_idle_tunnels). Gọi không có
    idle_ttl (đăng bài, tự dừng tunnel khi xong) thì bỏ hạn của tunnel đang dùng lại, để không bị tắt giữa chừng.
    """
    fixed = _fixed_socks_tunnel(channel_id, conf_rel_path)
    if fixed:
        return fixed
    reap_idle_tunnels()
    _wait_region_slot(channel_id, conf_rel_path)
    _wait_global_slot(channel_id, conf_rel_path, scan=bool(idle_ttl))
    with TUNNEL_LOCK:
        existing = ACTIVE_TUNNELS.get(channel_id)

        if existing:
            proc_alive = existing.get("proc") is None or existing["proc"].poll() is None
            same_conf = existing.get("conf_rel_path") == conf_rel_path
            if same_conf and proc_alive and is_port_listening(existing.get("socks_port", 0)):
                if idle_ttl is None:
                    existing.pop("expires_at", None)
                elif existing.get("expires_at"):
                    existing["expires_at"] = max(existing["expires_at"], time.time() + idle_ttl)
                return _public_tunnel(existing)
            # Đổi config, hoặc tiến trình đã chết: dọn hẳn tiến trình và file
            # config cũ trước khi dựng lại, nếu không sẽ bỏ lại tiến trình mồ côi
            # và file .conf chứa private key trong /tmp.
            ACTIVE_TUNNELS.pop(channel_id, None)
            _discard_tunnel(existing)

        if not _is_pia_conf(conf_rel_path):
            _make_room_locked(scan=bool(idle_ttl))

        wireproxy_exec = str(WIREPROXY_BIN)
        if not os.path.exists(wireproxy_exec):
            raise RuntimeError(f"wireproxy binary not found at {wireproxy_exec}")

        if _is_pia_conf(conf_rel_path):
            try:
                _ensure_pia_conf_fresh(conf_rel_path, force=False)
            except Exception:
                pass  # nếu không refresh được vẫn thử dựng với conf hiện có

        # Giữ cổng cho tới sát lúc spawn để không tunnel nào bốc trùng.
        # Làm sạch channel_id để không chứa dấu ':' (ví dụ 'conf:...') gây lỗi tên file NTFS trên Windows.
        safe_cid = re.sub(r"[^A-Za-z0-9._-]", "_", str(channel_id))
        reservation, socks_port = reserve_free_port()
        try:
            conf_content = build_sanitized_wireproxy_config(conf_rel_path, socks_port)
            tmp_conf = tempfile.NamedTemporaryFile("w", suffix=f"_{safe_cid}.conf", delete=False, encoding="utf-8")
            tmp_conf.write(conf_content)
            tmp_conf.flush()
            tmp_conf.close()
        finally:
            reservation.close()

        try:
            proc = subprocess.Popen(
                [wireproxy_exec, "-s", "-c", tmp_conf.name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=(sys.platform != "win32"),
                **_popen_no_window_kwargs(),
            )
        except Exception:
            Path(tmp_conf.name).unlink(missing_ok=True)
            raise

        if not _wait_for_tunnel(proc, socks_port):
            _discard_tunnel({"proc": proc, "conf_file": tmp_conf.name, "conf_rel_path": conf_rel_path})
            raise RuntimeError(f"Không thể khởi động WireGuard tunnel trên cổng {socks_port}")

        _record_nord_peer(conf_rel_path)

        tunnel_info = {
            "channel_id": channel_id,
            "conf_rel_path": conf_rel_path,
            "socks_port": socks_port,
            "socks5_url": f"socks5://127.0.0.1:{socks_port}",
            "proc": proc,
            "pid": proc.pid,
            "conf_file": tmp_conf.name,
            "started_at": int(time.time()),
            "location": format_vpn_location(conf_rel_path)
        }
        if idle_ttl:
            tunnel_info["expires_at"] = time.time() + idle_ttl
            _ensure_reaper()

        ACTIVE_TUNNELS[channel_id] = tunnel_info
        if not (isinstance(channel_id, str) and channel_id.startswith("conf:")):
            _TUNNEL_HOLDERS.setdefault(str(channel_id), set()).add(channel_id)
        return _public_tunnel(tunnel_info)


def _region_tunnel_count(region: str, exclude: Any = None) -> int:
    return sum(1 for k, info in ACTIVE_TUNNELS.items()
               if k != exclude and vpn_region_for("", info.get("conf_rel_path") or "") == region)


def _wait_region_slot(channel_id: Any, conf_rel_path: str) -> None:
    """Chờ tới REGION_SLOT_WAIT_SEC cho tới khi vùng còn chỗ; hết giờ thì RegionTunnelBusy. Dùng lại tunnel sẵn có thì không chờ."""
    if _is_pia_conf(conf_rel_path):
        return
    region = vpn_region_for("", conf_rel_path)
    cap = MAX_REGION_TUNNELS.get(region)
    if not cap:
        return
    deadline = time.time() + REGION_SLOT_WAIT_SEC
    while True:
        with TUNNEL_LOCK:
            existing = ACTIVE_TUNNELS.get(channel_id)
            if existing and existing.get("conf_rel_path") == conf_rel_path:
                return
            if _region_tunnel_count(region, exclude=channel_id) < cap:
                return
        if time.time() >= deadline:
            raise RegionTunnelBusy(f"Đang mở đủ {cap} tunnel {region} cùng lúc — hoãn lượt này")
        time.sleep(3)


TUNNEL_PROBE_URL = "https://www.tiktok.com/"


def tunnel_reaches(socks_port: int, url: str = TUNNEL_PROBE_URL, timeout: int = 5) -> bool:
    """Tunnel đã thật sự ra được Internet chưa: gọi url qua SOCKS5 (hỗ trợ cả Windows & macOS)."""
    try:
        r = curl_requests.get(
            url,
            impersonate="chrome120",
            proxies={"http": f"socks5h://127.0.0.1:{socks_port}", "https": f"socks5h://127.0.0.1:{socks_port}"},
            timeout=timeout,
            allow_redirects=False,
        )
        return r.status_code > 0
    except Exception:
        return False


_NORD_WG_PK_CACHE: Dict[str, tuple] = {}
_NORD_CC_TO_ID = {
    "de": 81, "uk": 227, "gb": 227, "us": 228, "fr": 74, "jp": 108, "kr": 114,
    "nl": 153, "sg": 195, "ca": 38, "au": 13, "it": 106, "es": 202, "pl": 174,
    "se": 208, "ch": 209, "id": 100, "vn": 234, "th": 214, "tw": 211, "br": 30,
}


def _refresh_nord_conf_public_key(conf_rel_path: str) -> str:
    """Làm mới PublicKey WireGuard cho ĐÚNG hostname NordVPN đang gán (giữ nguyên 1 acc = 1 server/IP cố định).

    Trả về 'refreshed' nếu đã cập nhật PublicKey mới trên đĩa, 'retired' nếu server đã bị NordVPN gỡ khỏi wireguard_udp,
    hoặc 'unchanged' nếu không áp dụng / key vẫn khớp / API không phản hồi.
    """
    m = re.search(r"([a-z]{2})(\d+)\.nordvpn\.com", (conf_rel_path or "").lower())
    if not m:
        return "unchanged"
    cc_prefix, hostname = m.group(1), m.group(0)
    cid = _NORD_CC_TO_ID.get(cc_prefix)
    if not cid:
        return "unchanged"
    try:
        conf_path = resolve_vpn_config(conf_rel_path)
    except Exception:
        return "unchanged"
    if not conf_path.is_file():
        return "unchanged"

    now = time.time()
    cached = _NORD_WG_PK_CACHE.get(cc_prefix)
    if cached and (now - cached[0]) < 600:
        host_map = cached[1]
    else:
        try:
            url = (
                f"https://api.nordvpn.com/v1/servers?filters[country_id]={cid}"
                "&filters[servers_technologies][identifier]=wireguard_udp&limit=1000"
            )
            r = curl_requests.get(url, timeout=12)
            if r.status_code != 200:
                return "unchanged"
            data = r.json()
            if not isinstance(data, list) or not data:
                return "unchanged"
            host_map = {}
            for srv in data:
                h = str(srv.get("hostname") or "").strip().lower()
                if not h:
                    continue
                pk = ""
                for tech in (srv.get("technologies") or []):
                    if tech.get("identifier") == "wireguard_udp":
                        for md in (tech.get("metadata") or []):
                            if md.get("name") == "public_key":
                                pk = str(md.get("value") or "").strip()
                                break
                if pk:
                    host_map[h] = pk
            if not host_map:
                return "unchanged"
            _NORD_WG_PK_CACHE[cc_prefix] = (now, host_map)
        except Exception:
            return "unchanged"

    new_pk = host_map.get(hostname)
    if not new_pk:
        return "retired"
    raw = conf_path.read_text(encoding="utf-8", errors="ignore")
    m_pk = re.search(r"(?im)^(\s*PublicKey\s*=\s*)([^\s#]+)", raw)
    if not m_pk or m_pk.group(2).strip() == new_pk:
        return "unchanged"
    updated = re.sub(r"(?im)^(\s*PublicKey\s*=\s*)([^\s#]+)", rf"\g<1>{new_pk}", raw, count=1)
    conf_path.write_text(updated, encoding="utf-8")
    return "refreshed"


def start_verified_wireguard_proxy(channel_id: Any, conf_rel_path: str, tunnels: int = 3, checks: int = 2,
                                   check_gap: float = 1.5, probe=None, log=None) -> Dict[str, Any]:
    """start_wireguard_proxy + chỉ trả tunnel khi gọi được TikTok qua nó.

    1. Ưu tiên tái sử dụng tunnel cùng quốc gia đang thông sẵn tới TikTok (trong ACTIVE_TUNNELS hoặc tiến trình OS)
       để tránh chạm giới hạn thiết bị đồng thời của NordVPN.
    2. Nếu dựng tunnel mới thất bại ở bất kỳ lượt nào, tự động dọn wireproxy mồ côi/dư thừa và làm mới PublicKey
       cho ĐÚNG server NordVPN đang gán (giữ nguyên 1 acc = 1 server cố định).
    """
    fixed = _fixed_socks_tunnel(channel_id, conf_rel_path)  # không đi tìm/thay bằng tunnel Nord cùng vùng
    if fixed:
        return fixed
    probe = probe or tunnel_reaches
    tunnels = max(1, int(tunnels or 3))
    checks = max(1, int(checks or 2))
    check_gap = max(0.4, min(float(check_gap or 1.5), 4.0))
    region = vpn_region_for("", conf_rel_path)
    mode = os.environ.get("TOKMATRIX_VPN_PROVIDER", "").strip().lower()
    pia_fallback = os.environ.get("TOKMATRIX_PIA_FALLBACK", "0") == "1"
    pia_conf = None if _is_pia_conf(conf_rel_path) else _pick_stable_pia_conf(channel_id, region)

    # Xây danh sách (conf, số lần thử) theo chế độ: auto chia 2 bên ưu tiên bên ít lỗi + failover 2 chiều
    if mode == "auto" and pia_conf:
        primary = _choose_primary_provider(channel_id)
        per_side = min(tunnels, 2)
        if primary == "pia":
            plan = [(pia_conf, per_side), (conf_rel_path, per_side)]
            if log:
                log(f"⚖️ Tự động chia VPN (PIA {round(_pia_share_ratio() * 100)}%): ưu tiên PIA {format_vpn_location(pia_conf)}")
        else:
            plan = [(conf_rel_path, per_side), (pia_conf, per_side)]
    elif mode == "pia" and pia_conf:
        if log:
            log(f"🛡️ PIA VPN chính: dùng {format_vpn_location(pia_conf)} ({region}) thay {format_vpn_location(conf_rel_path)}")
        plan = [(pia_conf, min(tunnels, 2)), (conf_rel_path, 1)] if pia_fallback else [(pia_conf, tunnels)]
    else:
        plan = [(conf_rel_path, tunnels)]
        if pia_fallback and pia_conf:
            plan.append((pia_conf, 2))

    last_error = ""
    busy_exc: Optional[RegionTunnelBusy] = None

    for step_idx, (target_conf, max_attempts) in enumerate(plan):
        is_pia = _is_pia_conf(target_conf)
        provider = "pia" if is_pia else "nord"
        if step_idx > 0 and log:
            log(
                f"🛡️ Bên chính lỗi ({last_error}) — tự chuyển sang {provider.upper()} {format_vpn_location(target_conf)}",
                "warning",
            )

        adopted = _reuse_or_adopt_working_region_tunnel(channel_id, target_conf, probe)
        if adopted:
            _record_provider_result(provider, True)
            if step_idx > 0 and is_pia:
                adopted["pia_fallback"] = True
            return adopted

        cleanup_orphan_tunnels(force_trim=False, keep_region=region)

        pk_checked = False
        side_failed_error = ""
        for attempt in range(1, max_attempts + 1):
            if attempt > 1:
                adopted = _reuse_or_adopt_working_region_tunnel(channel_id, target_conf, probe)
                if adopted:
                    _record_provider_result(provider, True)
                    if step_idx > 0 and is_pia:
                        adopted["pia_fallback"] = True
                    return adopted
                cleanup_orphan_tunnels(force_trim=True, keep_region=region)

            try:
                tunnel = start_wireguard_proxy(channel_id, target_conf)
            except RegionTunnelBusy as exc:
                busy_exc = exc
                side_failed_error = str(exc)
                _record_provider_result(provider, False)
                break
            except Exception as exc:
                side_failed_error = str(exc)
                tunnel = None
            if tunnel:
                if int(time.time()) - int(tunnel.get("started_at") or 0) <= 2:
                    time.sleep(0.6)
                for check in range(checks):
                    if probe(tunnel["socks_port"]):
                        _record_provider_result(provider, True)
                        if step_idx > 0 and is_pia:
                            tunnel["pia_fallback"] = True
                        return tunnel
                    if check + 1 < checks:
                        time.sleep(check_gap)
                side_failed_error = f"tunnel {format_vpn_location(target_conf)} không gọi được TikTok"
            stop_wireguard_proxy(channel_id)
            _record_provider_result(provider, False)
            if is_pia and attempt < max_attempts:
                try:
                    _ensure_pia_conf_fresh(target_conf, force=True)
                    if log:
                        log(f"🔑 Đã đăng ký lại key PIA mới cho {format_vpn_location(target_conf)}, thử kết nối lại...")
                except Exception as exc:
                    side_failed_error = f"{side_failed_error}; refresh PIA lỗi: {exc}"
            elif not is_pia and not pk_checked and attempt < max_attempts:
                pk_checked = True
                pk_status = _refresh_nord_conf_public_key(target_conf)
                if pk_status == "refreshed" and log:
                    log(f"🔑 Đã cập nhật PublicKey WireGuard mới cho {format_vpn_location(target_conf)}, thử kết nối lại...")
                elif pk_status == "retired":
                    side_failed_error = f"server {format_vpn_location(target_conf)} đã ngừng hỗ trợ WireGuard trên NordVPN (retired)"
                    if log:
                        log(f"⚠️ {side_failed_error}")
                    break
            # 1 acc = 1 server cố định: lỗi thì dựng lại ĐÚNG server đó, không xoay lung tung trong cùng nhà cung cấp
            if attempt < max_attempts:
                time.sleep(5)
                if log:
                    log(f"🛡️ VPN chưa thông ({side_failed_error}) — dựng lại đúng server này lần {attempt + 1}/{max_attempts}", "warning")
        last_error = f"{last_error}; {side_failed_error}".strip("; ") if (step_idx > 0 and last_error) else side_failed_error

    if busy_exc is not None and len(plan) == 1:
        raise busy_exc
    raise RuntimeError(f"VPN không kết nối được tới TikTok sau {tunnels} lần dựng tunnel: {last_error}")


def get_tunnel_exit_ip(socks_port: int, timeout: int = 6) -> str:
    """Lấy địa chỉ IP công khai thực tế của tunnel SOCKS5."""
    for url in ("https://api.ipify.org?format=json", "http://ip-api.com/json/?fields=query"):
        try:
            r = curl_requests.get(
                url,
                proxies={"http": f"socks5h://127.0.0.1:{socks_port}", "https": f"socks5h://127.0.0.1:{socks_port}"},
                timeout=timeout,
            )
            if r.status_code == 200:
                d = r.json()
                ip = str(d.get("ip") or d.get("query") or "").strip()
                if ip:
                    return ip
        except Exception:
            pass
    try:
        out = subprocess.run(
            ["curl", "-s", "--max-time", str(timeout), "--socks5-hostname", f"127.0.0.1:{socks_port}", "https://api.ipify.org"],
            capture_output=True,
            text=True,
            timeout=timeout + 2,
            **_popen_no_window_kwargs(),
        )
        ip = (out.stdout or "").strip()
        if re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", ip):
            return ip
    except Exception:
        pass
    return ""


def ensure_unique_upload_tunnel(
    channel_id: Any,
    conf_rel_path: str,
    country: str = "",
    cooldown_sec: int = 14400,
    log=None,
) -> Dict[str, Any]:
    """Mở tunnel đăng bài trên ĐÚNG server cố định của acc: 1 acc = 1 server = 1 IP (12/11/2026).
    - Không xoay server khi tunnel lỗi: raise để caller hoãn lượt (xoay = acc nhảy IP mỗi bài → 0 view).
    - Chỉ gán server mới khi acc chưa có server hoặc server khác nước với acc (dữ liệu cũ sai).
    - Exit IP trùng acc khác trong cooldown_sec: chỉ cảnh báo, không xoay.
    """
    if str(conf_rel_path or "").startswith(DIRECT_PREFIX):  # Cổng đi thẳng (không VPN): giữ nguyên, không xoay sang Nord
        dt = _direct_tunnel(channel_id, conf_rel_path)
        return {**dt, "exit_ip": get_tunnel_exit_ip(int(dt["socks_port"])) or "", "vpn_switched": False}
    cid_int = int(channel_id) if str(channel_id).lstrip("-").isdigit() else 0
    conf = str(conf_rel_path or "")
    switched = False
    want = vpn_region_for(country, "") if country else ""
    pia_bad = _is_pia_conf(conf) and _pia_blocked_for(want or vpn_region_for("", conf))
    if cid_int > 0 and want and not conf.startswith(VPNGATE_PREFIX) and (not conf or vpn_region_for("", conf) != want or pia_bad):
        conn = connect_db(DB_PATH)
        try:
            conn.execute("UPDATE channels SET vpn_config='', vpn_location='' WHERE id=?", (cid_int,))
            conn.commit()
        finally:
            conn.close()
        new_conf = assign_unique_vpn(cid_int, want)
        if not new_conf:
            raise RuntimeError(f"Kênh #{cid_int} chưa có server {want} cùng nước và không còn server trống để gán")
        if log:
            log(f"🛡️ Server cũ ({conf or 'trống'}) không cùng nước {want} — gán cố định {new_conf}", "warning")
        conf, switched = new_conf, True

    tunnel = start_verified_wireguard_proxy(channel_id, conf, log=log)
    exit_ip = get_tunnel_exit_ip(int(tunnel["socks_port"]))
    if exit_ip:
        try:
            conn = connect_db(DB_PATH)
            try:
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS upload_ip_ledger (
                        exit_ip TEXT PRIMARY KEY, last_channel_id INTEGER, last_used_at INTEGER, vpn_config TEXT)"""
                )
                other = conn.execute(
                    "SELECT last_channel_id FROM upload_ip_ledger WHERE exit_ip=? AND last_channel_id!=? AND last_used_at>=?",
                    (exit_ip, cid_int, int(time.time()) - cooldown_sec),
                ).fetchone()
                if other and log:
                    log(f"⚠️ Exit IP {exit_ip} vừa dùng bởi kênh #{other[0]} — vẫn giữ server cố định {conf}", "warning")
                conn.execute(
                    """INSERT INTO upload_ip_ledger (exit_ip, last_channel_id, last_used_at, vpn_config) VALUES (?, ?, ?, ?)
                       ON CONFLICT(exit_ip) DO UPDATE SET last_channel_id=excluded.last_channel_id,
                       last_used_at=excluded.last_used_at, vpn_config=excluded.vpn_config""",
                    (exit_ip, cid_int, int(time.time()), conf),
                )
                conn.commit()
            finally:
                conn.close()
        except Exception:
            pass
    tunnel["exit_ip"] = exit_ip
    tunnel["conf_rel_path"] = conf
    tunnel["vpn_switched"] = switched
    return tunnel


def stop_wireguard_proxy(channel_id: Any):
    """Gracefully terminates wireproxy process for a channel unless another active channel shares it."""
    active = None
    with TUNNEL_LOCK:
        root_key = _TUNNEL_ALIAS.pop(channel_id, None) or channel_id
        holders = _TUNNEL_HOLDERS.get(str(root_key))
        if holders is not None:
            holders.discard(channel_id)
            real_holders = {
                h for h in holders
                if h not in ("os_shared", root_key) and not (isinstance(h, str) and h.startswith("conf:"))
            }
            if real_holders:
                return
            _TUNNEL_HOLDERS.pop(str(root_key), None)
        active = ACTIVE_TUNNELS.pop(root_key, None) or ACTIVE_TUNNELS.pop(channel_id, None)
        if active:
            _drop_aliases_for_key(root_key)
    if active:
        _discard_tunnel(active)


def stop_all_wireguard_proxies() -> None:
    with TUNNEL_LOCK:
        keys = list(ACTIVE_TUNNELS)
    for channel_id in keys:
        stop_wireguard_proxy(channel_id)

def check_vpn_ip_and_tiktok(
    conf_rel_path: str,
    channel_id: Optional[int] = None,
    cookie_str: Optional[str] = None,
    target_country: Optional[str] = None
) -> Dict[str, Any]:
    """
    Toàn diện: Kiểm tra IP WireGuard VPN qua IP API & kiểm tra nhận diện vùng / kết nối từ TikTok.
    1. Tái sử dụng tunnel đang chạy của kênh nếu có, hoặc khởi tạo tunnel tạm thời.
    2. Chạy đồng thời:
       - Tra cứu IP công khai, Quốc gia, Thành phố, ISP, Latency từ IP Geolocation API.
       - Kết nối TikTok (curl_cffi Chrome impersonation) kiểm tra WAF, Region, Cluster, Latency & Cookie.
    3. Đánh giá độ trùng khớp vùng giữa Quốc Gia Kênh - IP API - TikTok.
    """
    target_country = (target_country or "").strip().upper()
    if target_country == "UK":
        target_country = "GB"

    reused_tunnel = False
    proc = None
    tmp_conf_path = None
    socks_port = 0

    active = get_active_tunnel(channel_id, conf_rel_path)
    if active:
        candidate_port = active.get("socks_port", 0)
        if candidate_port and is_port_listening(candidate_port):
            socks_port = candidate_port
            reused_tunnel = True

    if not reused_tunnel and str(conf_rel_path or "").startswith((DIRECT_PREFIX, VPNGATE_PREFIX)):
        try:
            fixed = _fixed_socks_tunnel(channel_id, conf_rel_path)
            socks_port = int(fixed["socks_port"])
            reused_tunnel = True
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    if not reused_tunnel:
        socks_port = reserve_free_port()
        conf_content = build_sanitized_wireproxy_config(conf_rel_path, socks_port)
        tmp = tempfile.NamedTemporaryFile("w", suffix=f"_check_{socks_port}.conf", delete=False, encoding="utf-8")
        tmp.write(conf_content)
        tmp.flush()
        tmp.close()
        tmp_conf_path = tmp.name

        wireproxy_exec = str(WIREPROXY_BIN)
        if not os.path.exists(wireproxy_exec):
            Path(tmp_conf_path).unlink(missing_ok=True)
            return {
                "success": False,
                "error": f"Không tìm thấy binary wireproxy tại {wireproxy_exec}"
            }

        try:
            proc = subprocess.Popen(
                [wireproxy_exec, "-s", "-c", tmp_conf_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **_popen_no_window_kwargs(),
            )
        except Exception as exc:
            Path(tmp_conf_path).unlink(missing_ok=True)
            return {"success": False, "error": f"Không thể chạy wireproxy: {exc}"}

        opened = False
        for _ in range(25):
            time.sleep(0.12)
            if is_port_listening(socks_port):
                opened = True
                break
            if proc.poll() is not None:
                break

        if not opened:
            _discard_tunnel({"proc": proc, "conf_file": tmp_conf_path})
            return {
                "success": False,
                "error": f"Không thể khởi động WireGuard tunnel trên cổng {socks_port}. Vui lòng thử lại hoặc đổi server VPN khác."
            }

    api_result: Dict[str, Any] = {"success": False}
    tiktok_result: Dict[str, Any] = {"success": False}

    def run_api_check():
        t0 = time.time()
        try:
            resp = curl_requests.get(
                "http://ip-api.com/json/?fields=status,message,country,countryCode,region,regionName,city,zip,timezone,isp,org,as,query",
                proxies={"http": f"socks5h://127.0.0.1:{socks_port}", "https": f"socks5h://127.0.0.1:{socks_port}"},
                timeout=7,
            )
            elapsed = int((time.time() - t0) * 1000)
            if resp.status_code == 200:
                d = resp.json()
                if d.get("status") == "success":
                    return {
                        "success": True,
                        "ip": d.get("query"),
                        "country": d.get("country"),
                        "country_code": (d.get("countryCode") or "").upper(),
                        "city": d.get("city"),
                        "region_name": d.get("regionName"),
                        "isp": d.get("isp"),
                        "org": d.get("org"),
                        "timezone": d.get("timezone"),
                        "latency_ms": elapsed
                    }
        except Exception:
            pass

        try:
            r = subprocess.run(
                [
                    "curl", "-s", "--connect-timeout", "6",
                    "--socks5-hostname", f"127.0.0.1:{socks_port}",
                    "http://ip-api.com/json/?fields=status,message,country,countryCode,region,regionName,city,zip,timezone,isp,org,as,query"
                ],
                capture_output=True,
                text=True,
                timeout=8,
                **_popen_no_window_kwargs(),
            )
            elapsed = int((time.time() - t0) * 1000)
            if r.returncode == 0 and r.stdout:
                d = json.loads(r.stdout)
                if d.get("status") == "success":
                    return {
                        "success": True,
                        "ip": d.get("query"),
                        "country": d.get("country"),
                        "country_code": (d.get("countryCode") or "").upper(),
                        "city": d.get("city"),
                        "region_name": d.get("regionName"),
                        "isp": d.get("isp"),
                        "org": d.get("org"),
                        "timezone": d.get("timezone"),
                        "latency_ms": elapsed
                    }
        except Exception:
            pass

        # Fallback to ipify
        try:
            t0 = time.time()
            resp2 = curl_requests.get(
                "https://api.ipify.org?format=json",
                proxies={"http": f"socks5h://127.0.0.1:{socks_port}", "https": f"socks5h://127.0.0.1:{socks_port}"},
                timeout=7,
            )
            elapsed = int((time.time() - t0) * 1000)
            if resp2.status_code == 200:
                d = resp2.json()
                return {
                    "success": True,
                    "ip": d.get("ip"),
                    "country": "Đang nhận diện",
                    "country_code": target_country or "",
                    "city": "",
                    "isp": "WireGuard Server",
                    "latency_ms": elapsed
                }
        except Exception as e:
            return {"success": False, "error": f"Lỗi truy vấn IP API: {e}"}

        return {"success": False, "error": "Không nhận được phản hồi từ máy chủ kiểm tra IP"}

    def run_tiktok_check():
        t0 = time.time()
        try:
            s = curl_requests.Session(
                impersonate="chrome120",
                proxies={"http": f"socks5h://127.0.0.1:{socks_port}", "https": f"socks5h://127.0.0.1:{socks_port}"}
            )
            s.headers.update({
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                "Referer": "https://www.tiktok.com/",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            })

            cookie_dict = {}
            if cookie_str:
                for item in cookie_str.split(";"):
                    if "=" in item:
                        k, v = item.strip().split("=", 1)
                        cookie_dict[k.strip()] = v.strip()
                if cookie_dict:
                    s.cookies.update(cookie_dict)

            r = s.get("https://www.tiktok.com/", timeout=10)
            elapsed = int((time.time() - t0) * 1000)

            tt_region = None
            cluster = None
            lang = None

            m = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', r.text)
            if m:
                try:
                    d = json.loads(m.group(1))
                    app_ctx = d.get("__DEFAULT_SCOPE__", {}).get("webapp.app-context", {})
                    tt_region = app_ctx.get("region")
                    cluster = app_ctx.get("clusterRegion")
                    lang = app_ctx.get("language")
                except Exception:
                    pass

            waf_passed = (r.status_code == 200) and ("_wafchallengeid" not in r.text)

            res = {
                "success": True,
                "status_code": r.status_code,
                "region": (tt_region or "").upper() if tt_region else None,
                "cluster": cluster,
                "language": lang,
                "waf_passed": waf_passed,
                "latency_ms": elapsed,
                "cookie_status": "N/A",
                "account_username": None
            }

            if cookie_dict and r.status_code == 200:
                try:
                    acc_r = s.get("https://www.tiktok.com/passport/web/account/info/", timeout=6)
                    if acc_r.status_code == 200:
                        acc_d = acc_r.json()
                        if acc_d.get("message") == "success" and "data" in acc_d:
                            res["cookie_status"] = "LIVE"
                            res["account_username"] = acc_d["data"].get("username")
                        else:
                            res["cookie_status"] = "EXPIRED"
                except Exception:
                    pass

            return res
        except Exception as e:
            return {"success": False, "error": f"Lỗi kết nối TikTok: {e}"}

    try:
        with ThreadPoolExecutor(max_workers=2) as ex:
            f_api = ex.submit(run_api_check)
            f_tt = ex.submit(run_tiktok_check)
            api_result = f_api.result()
            tiktok_result = f_tt.result()
    finally:
        if not reused_tunnel:
            _discard_tunnel({"proc": proc, "conf_file": tmp_conf_path})

    # Match analysis
    api_cc = (api_result.get("country_code") or "").upper()
    tt_reg = (tiktok_result.get("region") or "").upper()
    target_c = target_country.upper() if target_country else ""

    match_status = "UNKNOWN"
    match_msg = ""
    is_match = False

    if api_result.get("success") and tiktok_result.get("success"):
        if target_c and api_cc and tt_reg:
            if target_c == api_cc and target_c == tt_reg:
                match_status = "PERFECT"
                is_match = True
                match_msg = f"Hoàn toàn trùng khớp 100%: Kênh ({target_c}) ⟷ IP ({api_cc}) ⟷ TikTok ({tt_reg})"
            elif api_cc == tt_reg:
                match_status = "VPN_TIKTOK_MATCH"
                is_match = (api_cc == target_c)
                match_msg = f"IP & TikTok đều nhận diện {api_cc}, nhưng kênh đăng ký là {target_c}"
            else:
                match_status = "MISMATCH"
                is_match = False
                match_msg = f"Lệch vùng: Kênh ({target_c}) ⟷ IP ({api_cc}) ⟷ TikTok ({tt_reg})"
        elif api_cc and tt_reg:
            if api_cc == tt_reg:
                match_status = "PERFECT"
                is_match = True
                match_msg = f"IP API và TikTok đều nhận diện chuẩn vùng {api_cc}"
            else:
                match_status = "MISMATCH"
                is_match = False
                match_msg = f"IP API ({api_cc}) khác vùng TikTok nhận diện ({tt_reg})"
    elif api_result.get("success"):
        match_msg = f"Chỉ kiểm tra được IP API ({api_cc})"
    else:
        match_msg = "Không thể kết nối qua VPN"

    return {
        "success": True,
        "conf_path": conf_rel_path,
        "location": format_vpn_location(conf_rel_path),
        "target_country": target_c,
        "reused_tunnel": reused_tunnel,
        "api": api_result,
        "tiktok": tiktok_result,
        "match": {
            "is_match": is_match,
            "status": match_status,
            "message": match_msg
        }
    }

def test_vpn_exit_ip(conf_rel_path: str) -> Dict[str, Any]:
    """
    Backwards-compatible test function.
    Returns: { "success": True, "ip": "84.247.42.61", "time_ms": 250, "location": "Glasgow (uk2474)" }
    """
    full_res = check_vpn_ip_and_tiktok(conf_rel_path)
    if full_res.get("success") and full_res.get("api", {}).get("success"):
        api = full_res["api"]
        return {
            "success": True,
            "ip": api.get("ip"),
            "time_ms": api.get("latency_ms", 0),
            "location": full_res.get("location"),
            "full": full_res
        }
    return {
        "success": False,
        "error": full_res.get("error") or full_res.get("api", {}).get("error") or "Không thể kiểm tra VPN"
    }

def ensure_profile_dir(channel_id: int) -> Path:
    """Creates and returns the persistent profile directory for a channel."""
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    p_dir = PROFILES_DIR / f"channel_{channel_id}"
    p_dir.mkdir(parents=True, exist_ok=True)
    return p_dir

async def sync_cookies_to_profile(channel_id: int, cookie_str: str, socks_port: int) -> bool:
    """
    Uses a temporary headless Playwright persistent context to inject cookies
    directly into the Chrome user-data-dir profile SQLite store.
    """
    from playwright.async_api import async_playwright
    p_dir = ensure_profile_dir(channel_id)

    # Cookie phải có hạn dùng, nếu không Chrome coi là session cookie và xoá
    # hết ở lần mở sau — xem build_persistent_cookie_list().
    cookie_list = build_persistent_cookie_list(cookie_str)

    if not cookie_list:
        return False

    try:
        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                str(p_dir),
                executable_path=CHROME_EXEC_PATH if os.path.exists(CHROME_EXEC_PATH) else None,
                headless=True,
                proxy={"server": f"socks5://127.0.0.1:{socks_port}"},
                args=["--no-sandbox", "--disable-blink-features=AutomationControlled"] + profile_factory.chrome_launch_args({})
            )
            await context.add_cookies(cookie_list)
            # Brief check
            page = await context.new_page()
            try:
                await page.goto("https://www.tiktok.com/", wait_until="commit", timeout=5000)
            except Exception:
                pass
            await context.close()
            return True
    except Exception as e:
        print(f"[VPN/Profile] Error syncing cookies for channel #{channel_id}: {e}")
        return False

def cleanup_profile_locks(p_dir: Path, target_socks_port: int):
    """
    Cleans up stale Chrome SingletonLock symlinks.
    If an existing Chrome is running with an old/dead proxy port, terminates it
    so the fresh Chrome instance can bind to the new active WireGuard tunnel.
    """
    lock_file = p_dir / "SingletonLock"
    if lock_file.exists() or lock_file.is_symlink():
        try:
            target = os.readlink(str(lock_file))
            pid_str = target.split("-")[-1]
            pid = int(pid_str)
            if _pid_exists_cross_platform(pid):
                cmd_out = ""
                try:
                    import psutil
                    cmd_out = " ".join(psutil.Process(pid).cmdline())
                except Exception:
                    if sys.platform != "win32":
                        cmd_out = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout
                owns_profile = str(p_dir) in cmd_out
                is_chrome = "chrome" in cmd_out.lower()
                if owns_profile and is_chrome and f":{target_socks_port}" not in cmd_out:
                    _kill_pid_cross_platform(pid)
                    time.sleep(0.5)
        except Exception:
            pass

        for fname in ["SingletonLock", "SingletonSocket", "SingletonCookie", "lockfile"]:
            fpath = p_dir / fname
            if fpath.exists() or fpath.is_symlink():
                try:
                    fpath.unlink()
                except Exception:
                    pass

# --- Dựng sẵn profile theo quốc gia -----------------------------------------

COOKIE_TTL_SECONDS = 365 * 24 * 3600


def build_persistent_cookie_list(cookie_str: str, ttl: int = COOKIE_TTL_SECONDS) -> List[Dict[str, Any]]:
    """Tách chuỗi cookie thành danh sách cho Playwright, CÓ hạn dùng và khử trùng lặp tên cookie.

    Nếu không đặt `expires`, Chrome xếp chúng vào loại session cookie
    (is_persistent=0) và xoá sạch ngay lần khởi động sau — profile vừa dựng
    xong mở ra là mất đăng nhập. Đồng thời khử trùng lặp theo `name` (ưu tiên
    giá trị khác rỗng cuối cùng) để tránh gửi trùng 2 cookie cùng tên (`msToken`,
    `ttwid`, `sessionid`) làm TikTok huỷ phiên (`session_expired`).
    """
    expires = int(time.time()) + ttl
    by_name: Dict[str, str] = {}
    for item in (cookie_str or "").split(";"):
        item = item.strip()
        if "=" not in item:
            continue
        k, v = item.split("=", 1)
        k = k.strip()
        v = v.strip()
        if not k:
            continue
        if v or k not in by_name:
            by_name[k] = v

    # Đồng bộ bộ 3 cookie định danh phiên nếu thiếu 1 trong 3
    primary_sid = by_name.get("sessionid") or by_name.get("sid_tt") or by_name.get("sessionid_ss") or ""
    if primary_sid:
        by_name.setdefault("sessionid", primary_sid)
        by_name.setdefault("sessionid_ss", primary_sid)
        by_name.setdefault("sid_tt", primary_sid)

    out: List[Dict[str, Any]] = []
    for k, v in by_name.items():
        if not v:
            continue
        out.append({
            "name": k,
            "value": v,
            "domain": ".tiktok.com",
            "path": "/",
            "expires": expires,
            "secure": True,
        })
    return out


async def build_channel_profile(channel_id: int, inject_cookie: bool = True) -> Dict[str, Any]:
    """Dựng sẵn một Chrome profile khớp quốc gia cho kênh, KHÔNG mở cửa sổ.

    Chạy tunnel WireGuard đúng vùng, tạo user-data-dir bằng một phiên Chrome ẩn
    đã đặt múi giờ / toạ độ / chặn WebRTC, tiêm cookie, rồi ghi profile_meta.json
    và cột channels.profile_dir. Tunnel được tắt sau khi xong để không bỏ lại
    hàng trăm tiến trình wireproxy khi chạy cả dàn kênh.
    """
    from playwright.async_api import async_playwright

    conn = connect_db(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT username, cookie, country, vpn_config, vpn_location, note FROM channels WHERE id=?", (channel_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        raise ValueError(f"Không tìm thấy kênh ID #{channel_id}")

    username, stored_cookie, country, vpn_conf, vpn_loc, note = row
    cookie_str = SECRET_STORE.decrypt(stored_cookie)
    country = (country or "KR").upper()

    if not vpn_conf:
        picked = pick_random_vpn(country)
        if not picked:
            conn.close()
            raise ValueError(f"Không có cấu hình VPN cho quốc gia {country}")
        vpn_conf, vpn_loc = picked["rel_path"], picked["label"]
        c.execute("UPDATE channels SET vpn_config=?, vpn_location=? WHERE id=?", (vpn_conf, vpn_loc, channel_id))
        conn.commit()
    conn.close()

    cfg = profile_factory.resolve_profile_config(country, vpn_loc or "")
    p_dir = ensure_profile_dir(channel_id)

    tunnel = start_wireguard_proxy(channel_id, vpn_conf)
    socks_port = tunnel["socks_port"]
    cleanup_profile_locks(p_dir, socks_port)

    cookie_list = build_persistent_cookie_list(cookie_str)

    cookies_ok = False
    try:
        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                str(p_dir),
                executable_path=CHROME_EXEC_PATH,
                headless=True,
                proxy={"server": f"socks5://127.0.0.1:{socks_port}"},
                timezone_id=cfg["timezone"],
                geolocation={
                    "latitude": cfg["latitude"],
                    "longitude": cfg["longitude"],
                    "accuracy": cfg["accuracy"],
                },
                permissions=["geolocation"],
                args=["--no-sandbox", "--disable-blink-features=AutomationControlled"]
                     + profile_factory.chrome_launch_args(cfg),
            )
            if inject_cookie and cookie_list:
                await context.add_cookies(cookie_list)
                cookies_ok = True
            page = await context.new_page()
            try:
                await page.goto("https://www.tiktok.com/", wait_until="commit", timeout=8000)
            except Exception:
                pass
            await context.close()
    finally:
        # Tunnel chỉ cần trong lúc dựng; giữ lại sẽ tốn cổng và tiến trình.
        stop_wireguard_proxy(channel_id)

    profile_factory.pregrant_geolocation(p_dir)
    profile_factory.write_profile_meta(p_dir, cfg)

    conn = connect_db(DB_PATH)
    conn.execute("UPDATE channels SET profile_dir=? WHERE id=?", (str(p_dir), channel_id))
    conn.commit()
    conn.close()

    return {
        "success": True,
        "channel_id": channel_id,
        "username": username or (note or ""),
        "country": country,
        "timezone": cfg["timezone"],
        "city": cfg["city"],
        "vpn_location": vpn_loc or "",
        "profile_dir": str(p_dir),
        "cookies_injected": cookies_ok,
    }


def build_profiles_for_channels(
    channel_ids: List[int],
    inject_cookie: bool = True,
    progress_cb: Optional[Any] = None,
) -> Dict[str, Any]:
    """Dựng profile tuần tự cho một danh sách kênh, trả về tổng kết."""
    import asyncio

    done, failed = [], []
    for idx, ch_id in enumerate(channel_ids, 1):
        try:
            res = asyncio.run(build_channel_profile(ch_id, inject_cookie=inject_cookie))
            done.append(res)
        except Exception as exc:
            failed.append({"channel_id": ch_id, "error": str(exc)})
            try:
                stop_wireguard_proxy(ch_id)
            except Exception:
                pass
        if progress_cb:
            try:
                progress_cb(idx, len(channel_ids), done, failed)
            except Exception:
                pass
    return {"total": len(channel_ids), "ok": len(done), "failed": len(failed),
            "done": done, "errors": failed}


def launch_channel_browser_profile(channel_id: int, start_url: str = "https://www.tiktok.com/",
                                   sync_cookie: bool = True, mobile_mode: bool = False,
                                   mobile_os: str = "ios") -> Dict[str, Any]:
    """
    1-Click GPM Browser Launcher:
    1. Fetches channel cookie, country, vpn_config, and assigned GPM Browser from DB.
    2. Starts WireGuard tunnel on a dedicated SOCKS5 port (or uses direct connection if country=='VN' and no vpn_conf).
    3. Launches the channel's assigned GPM Browser (G-Firefox / Brave / Opera / Microsoft Edge / G-Chromium)
       via browser_engine.start_native_profile_sync with full GPM fingerprint & cookies.
    """
    import asyncio

    conn = connect_db(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT username, cookie, country, vpn_config, vpn_location FROM channels WHERE id=?", (channel_id,))
    row = c.fetchone()
    if not row:
        conn.close()
        raise ValueError(f"Không tìm thấy kênh ID #{channel_id}")

    username, stored_cookie, country, vpn_conf, vpn_loc_hint = row
    vpn_loc_hint = vpn_loc_hint or ""
    cookie_str = SECRET_STORE.decrypt(stored_cookie)
    country = (country or "KR").upper()

    # Auto assign VPN if missing (except when intentionally using direct IP)
    if not vpn_conf and country not in ("VN", "NONE", "DIRECT") and vpn_loc_hint != "IP Máy":
        picked = pick_random_vpn(country)
        if picked:
            vpn_conf = picked["rel_path"]
            vpn_loc_hint = picked["label"]
            c.execute("UPDATE channels SET vpn_config=?, vpn_location=? WHERE id=?", (vpn_conf, vpn_loc_hint, channel_id))
            conn.commit()
    conn.close()

    socks_port = 0
    tunnel = {"location": vpn_loc_hint or "IP Máy", "socks5_url": "direct://"}
    if vpn_conf:
        tunnel = start_wireguard_proxy(channel_id, vpn_conf)
        socks_port = int(tunnel.get("socks_port") or 0)

    # Profile directory
    p_dir = ensure_profile_dir(channel_id)
    cleanup_profile_locks(p_dir, socks_port)

    # Ưu tiên khởi chạy đúng trình duyệt GPM đã cấu hình cho kênh (G-Firefox, Brave, Opera, Edge, G-Chromium)
    assigned_browser_name = "G-Chromium"
    try:
        try:
            from bkt_web import browser_engine
        except ImportError:
            import browser_engine  # type: ignore

        gpm_prof = browser_engine.get_or_create_channel_gpm_profile(channel_id)
        assigned_browser_name = str(gpm_prof.get("BrowserName") or "G-Chromium").strip()
        if start_url:
            gpm_prof["StartupUrls"] = start_url
        if socks_port > 0:
            gpm_prof["RawProxy"] = f"socks5://127.0.0.1:{socks_port}"
        if mobile_mode:
            gpm_prof["OsType"] = 4 if str(mobile_os).lower() == "android" else 6

        gpm_res = browser_engine.start_native_profile_sync(
            gpm_prof,
            profiles_dir=p_dir.parent,
            headless=False,
        )
        if gpm_res.get("ok") or gpm_res.get("success"):
            bname = gpm_res.get("browser_name") or assigned_browser_name
            bver = gpm_prof.get("BrowserVersion") or "157"
            return {
                "success": True,
                "channel_id": channel_id,
                "username": username,
                "country": country,
                "timezone": gpm_prof.get("Timezone", ""),
                "vpn_location": tunnel["location"],
                "socks5": tunnel["socks5_url"],
                "profile_dir": str(p_dir),
                "browser_name": bname,
                "mobile_mode": mobile_mode,
                "message": f"Đã mở [{bname} v{bver}] ({'Mobile' if mobile_mode else 'Desktop'}) qua {tunnel['location']}, múi giờ {gpm_prof.get('Timezone', '')}",
            }
    except Exception as gpm_err:
        print(f"[vpn_manager] Fallback launch after GPM error: {gpm_err}")

    cfg = profile_factory.read_profile_meta(p_dir) or profile_factory.resolve_profile_config(country, vpn_loc_hint)
    chrome_env = profile_factory.chrome_launch_env(cfg)

    try:
        from bkt_web import browser_engine as _be
        resolved_info = _be.resolve_gpm_browser_executable(assigned_browser_name)
        resolved_exe = resolved_info.get("executable_path") or CHROME_EXEC_PATH
        resolved_engine = resolved_info.get("engine") or "chromium"
    except Exception:
        resolved_exe = CHROME_EXEC_PATH
        resolved_engine = "chromium"

    chrome_exec = Path(resolved_exe)
    if resolved_engine == "firefox":
        gecko_dir = p_dir / "gecko_profile"
        gecko_dir.mkdir(parents=True, exist_ok=True)
        ff_cmd = [str(chrome_exec), "-profile", str(gecko_dir), start_url]
        subprocess.Popen(ff_cmd, env=chrome_env)
        return {
            "success": True,
            "channel_id": channel_id,
            "username": username,
            "country": country,
            "timezone": cfg.get("timezone", ""),
            "vpn_location": tunnel["location"],
            "socks5": tunnel["socks5_url"],
            "profile_dir": str(p_dir),
            "browser_name": assigned_browser_name,
            "mobile_mode": mobile_mode,
            "message": f"Đã mở [{assigned_browser_name}] qua {tunnel['location']}, múi giờ {cfg.get('timezone', '')}",
        }

    extra_flags: List[str] = [
        f"--user-data-dir={str(p_dir)}",
        "--no-first-run",
        "--no-default-browser-check",
        "--test-type",
        "--disable-infobars",
        "--disable-blink-features=AutomationControlled",
    ]
    if socks_port > 0:
        extra_flags.append(f"--proxy-server=socks5://127.0.0.1:{socks_port}")
    if mobile_mode:
        if str(mobile_os).lower() == "android":
            mob_ua = (
                "Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.6778.200 Mobile Safari/537.36"
            )
            extra_flags.extend([
                f"--user-agent={mob_ua}",
                "--window-size=412,915",
                "--touch-events=enabled",
            ])
        else:
            mob_ua = (
                "Mozilla/5.0 (iPhone; CPU iPhone OS 17_6_1 like Mac OS X) "
                "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Mobile/15E148 Safari/604.1"
            )
            extra_flags.extend([
                f"--user-agent={mob_ua}",
                "--window-size=414,896",
                "--touch-events=enabled",
            ])

    chrome_cmd = (
        [str(chrome_exec)]
        + extra_flags
        + (["--use-mock-keychain"] if sys.platform == "darwin" else [])
        + profile_factory.chrome_launch_args(cfg)
        + [start_url]
    )

    try:
        subprocess.Popen(chrome_cmd, env=chrome_env)
        return {
            "success": True,
            "channel_id": channel_id,
            "username": username,
            "country": country,
            "timezone": cfg.get("timezone", ""),
            "vpn_location": tunnel["location"],
            "socks5": tunnel["socks5_url"],
            "profile_dir": str(p_dir),
            "browser_name": assigned_browser_name,
            "mobile_mode": mobile_mode,
            "message": f"Đã mở [{assigned_browser_name}] ({'Mobile' if mobile_mode else 'Desktop'}) qua {tunnel['location']}, múi giờ {cfg.get('timezone', '')}"
        }
    except Exception as e:
        return {
            "success": False,
            "error": f"Lỗi khởi chạy trình duyệt: {e}"
        }


launch_profile_browser = launch_channel_browser_profile


# ---------------------------------------------------------------------------
# 1 VPN -> nhiều proxy (12/10): các kênh cùng một file .conf dùng CHUNG một
# tunnel wireproxy (một cổng SOCKS5, một IP) để chỉ tốn 1 slot thiết bị Nord.
# Tắt bằng TOKMATRIX_SHARE_TUNNEL=0.
# ---------------------------------------------------------------------------
SHARE_TUNNEL = os.environ.get("TOKMATRIX_SHARE_TUNNEL", "1") != "0"
_TUNNEL_ALIAS: Dict[Any, str] = {}
_TUNNEL_HOLDERS: Dict[str, set] = {}
_raw_start_wireguard_proxy = start_wireguard_proxy
_raw_stop_wireguard_proxy = stop_wireguard_proxy


def _shared_key(conf_rel_path: str) -> str:
    # Không được chứa "/" vì key được dùng làm hậu tố tên file tạm của wireproxy.
    return "conf:" + re.sub(r"[^A-Za-z0-9._-]", "_", conf_rel_path)


def _drop_aliases_for_key(key: Any) -> None:
    _TUNNEL_HOLDERS.pop(key, None)
    _TUNNEL_HOLDERS.pop(str(key), None)
    for cid in [c for c, k in list(_TUNNEL_ALIAS.items()) if k == key]:
        _TUNNEL_ALIAS.pop(cid, None)


def get_active_tunnel(channel_id: Any = None, conf_rel_path: str = "") -> Optional[Dict[str, Any]]:
    """Tìm tunnel đang chạy của kênh hoặc của file .conf dùng chung."""
    if channel_id is not None:
        if channel_id in ACTIVE_TUNNELS:
            return ACTIVE_TUNNELS[channel_id]
        alias = _TUNNEL_ALIAS.get(channel_id)
        if alias and alias in ACTIVE_TUNNELS:
            return ACTIVE_TUNNELS[alias]
    if SHARE_TUNNEL and conf_rel_path:
        return ACTIVE_TUNNELS.get(_shared_key(conf_rel_path))
    return None


def mark_scan_tunnel(channel_id: Any, idle_ttl: int, conf_rel_path: str = "", prior_expiry: float = 0) -> None:
    """Chuyển tunnel vừa mở qua start_verified_wireguard_proxy sang chế độ quét có hạn tự tắt (nếu không có kênh nào đang giữ để đăng bài)."""
    with TUNNEL_LOCK:
        key = _TUNNEL_ALIAS.get(channel_id) or (
            _shared_key(conf_rel_path) if (SHARE_TUNNEL and conf_rel_path and channel_id not in ACTIVE_TUNNELS) else channel_id
        )
        hkey = str(key)
        holders = _TUNNEL_HOLDERS.get(hkey)
        if holders:
            holders.discard(channel_id)
            if not holders:
                _TUNNEL_HOLDERS.pop(hkey, None)
        info = ACTIVE_TUNNELS.get(key) or ACTIVE_TUNNELS.get(channel_id)
        if isinstance(info, dict) and not _TUNNEL_HOLDERS.get(hkey) and not info.get("expires_at"):
            info["expires_at"] = max(prior_expiry or 0, time.time() + idle_ttl)
            _ensure_reaper()


def start_wireguard_proxy(channel_id: Any, conf_rel_path: str, idle_ttl: Optional[int] = None) -> Dict[str, Any]:  # noqa: F811
    if not SHARE_TUNNEL or not conf_rel_path or channel_id in ACTIVE_TUNNELS:
        return _raw_start_wireguard_proxy(channel_id, conf_rel_path, idle_ttl=idle_ttl)
    key = _shared_key(conf_rel_path)
    hkey = str(key)
    with TUNNEL_LOCK:
        old = _TUNNEL_ALIAS.get(channel_id)
        _TUNNEL_ALIAS[channel_id] = key
        if idle_ttl is None:
            _TUNNEL_HOLDERS.setdefault(hkey, set()).add(channel_id)
        effective_ttl = None if _TUNNEL_HOLDERS.get(hkey) else idle_ttl
    if old and old != key:
        _release_channel_from_key(channel_id, old)
    try:
        info = dict(_raw_start_wireguard_proxy(key, conf_rel_path, idle_ttl=effective_ttl))
    except Exception:
        _release_channel_from_key(channel_id, key)
        raise
    info["channel_id"] = channel_id
    info["shared_users"] = sum(1 for v in _TUNNEL_ALIAS.values() if v == key)
    return info


def _release_channel_from_key(channel_id: Any, key: str) -> None:
    with TUNNEL_LOCK:
        hkey = str(key)
        if _TUNNEL_ALIAS.get(channel_id) == key:
            _TUNNEL_ALIAS.pop(channel_id, None)
        holders = _TUNNEL_HOLDERS.get(hkey)
        if holders:
            holders.discard(channel_id)
            real_holders = {
                h for h in holders
                if h not in ("os_shared", key) and not (isinstance(h, str) and h.startswith("conf:"))
            }
            if real_holders:
                return
            _TUNNEL_HOLDERS.pop(hkey, None)
        _drop_aliases_for_key(key)
    _raw_stop_wireguard_proxy(key)


def stop_wireguard_proxy(channel_id: Any):  # noqa: F811
    if isinstance(channel_id, str) and channel_id.startswith("conf:"):
        with TUNNEL_LOCK:
            _drop_aliases_for_key(channel_id)
        return _raw_stop_wireguard_proxy(channel_id)
    with TUNNEL_LOCK:
        key = _TUNNEL_ALIAS.pop(channel_id, None)
    if key:
        return _release_channel_from_key(channel_id, key)
    return _raw_stop_wireguard_proxy(channel_id)
