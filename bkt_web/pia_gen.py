"""
PIA WireGuard conf generator — on-demand, không cần chạy liên tục.

Dùng (trên VPS nên chạy bằng /opt/tokmatrix/venv/bin/python để dùng sẵn curl_cffi):
    python -m bkt_web.pia_gen --region DE
    python -m bkt_web.pia_gen --region DE --count 2
    python -m bkt_web.pia_gen --region GB --refresh-all

Thứ tự HTTP cho token/serverlist (tự fallback nếu 403/timeout):
  1. curl_cffi impersonate Chrome (trực tiếp)
  2. SOCKS5 tunnel đang chạy trên 127.0.0.1 (curl_cffi socks5h hoặc curl --socks5-hostname)
  3. urllib trực tiếp

Credentials: env PIA_USER + PIA_PASS, hoặc bkt_web/.pia_creds (dòng 1 user, dòng 2 pass).
"""

import argparse
import base64
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    _HAS_CRYPTO = True
except ImportError:
    _HAS_CRYPTO = False

try:
    import curl_cffi.requests as _curl
    _HAS_CURL_CFFI = True
except ImportError:
    _HAS_CURL_CFFI = False

BASE_DIR = Path(__file__).resolve().parent
PIA_LIVE_DIR = BASE_DIR / "vpn_configs" / "PIALive"
CREDS_FILE = BASE_DIR / ".pia_creds"
TOKEN_URL = "https://www.privateinternetaccess.com/api/client/v2/token"
SERVERLIST_URL = "https://serverlist.piaservers.net/vpninfo/servers/v4"
CA_CERT = BASE_DIR / "bin" / "pia_ca.crt"

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _norm_cc(code: str) -> str:
    cc = (code or "").strip().upper()
    return "GB" if cc == "UK" else cc


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def _find_active_socks5_ports() -> List[int]:
    """Liệt kê các cổng wireproxy SOCKS5 đang mở trên 127.0.0.1."""
    ports: List[int] = []
    seen = set()

    def _add(p: int) -> None:
        if p > 0 and p not in seen and _port_open(p):
            seen.add(p)
            ports.append(p)

    try:
        if str(BASE_DIR.parent) not in sys.path:
            sys.path.insert(0, str(BASE_DIR.parent))
        from bkt_web import vpn_manager  # type: ignore
        for info in list(vpn_manager.ACTIVE_TUNNELS.values()):
            _add(int(info.get("socks_port") or 0))
    except Exception:
        pass

    try:
        out = subprocess.check_output(
            ["ss", "-tlnp"], stderr=subprocess.DEVNULL, timeout=3
        ).decode("utf-8", errors="ignore")
        for line in out.splitlines():
            if "wireproxy" in line:
                m = re.search(r"127\.0\.0\.1:(\d+)", line)
                if m:
                    _add(int(m.group(1)))
    except Exception:
        pass
    return ports


def _req_curl_cffi(
    url: str,
    data: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    verify: bool = True,
    socks5_port: Optional[int] = None,
) -> bytes:
    h = {"User-Agent": _UA}
    if headers:
        h.update(headers)
    kwargs: Dict[str, Any] = dict(
        headers=h, impersonate="chrome131", verify=verify, timeout=20
    )
    if socks5_port:
        # socks5h để DNS đi qua tunnel, tránh rò DNS của VPS
        proxy = f"socks5h://127.0.0.1:{socks5_port}"
        kwargs["proxies"] = {"http": proxy, "https": proxy}
    resp = _curl.post(url, data=data, **kwargs) if data is not None else _curl.get(url, **kwargs)
    resp.raise_for_status()
    return resp.content


def _req_curl_cli_socks5(
    url: str,
    port: int,
    data: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    verify: bool = True,
) -> bytes:
    """Fallback khi không có curl_cffi: truyền body qua stdin (không lộ pass trên argv)."""
    cmd = [
        "curl", "-fsSL",
        "--socks5-hostname", f"127.0.0.1:{port}",
        "--max-time", "20",
        "-A", _UA,
    ]
    if not verify:
        cmd.append("-k")
    if headers:
        for k, v in headers.items():
            cmd += ["-H", f"{k}: {v}"]
    if data is not None:
        cmd += ["-X", "POST", "--data-binary", "@-"]
    cmd.append(url)
    res = subprocess.run(cmd, input=data, capture_output=True, timeout=25)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="ignore").strip()[:160]
        raise RuntimeError(f"curl socks5 (:{port}) exit {res.returncode}: {err}")
    return res.stdout


def _req_via_socks5(
    url: str,
    data: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    proxy_port: Optional[int] = None,
    verify: bool = True,
) -> bytes:
    ports = [proxy_port] if proxy_port else _find_active_socks5_ports()
    if not ports:
        raise RuntimeError("Không tìm được SOCKS5 tunnel đang chạy")
    last_err: Optional[Exception] = None
    for port in ports:
        try:
            if _HAS_CURL_CFFI:
                return _req_curl_cffi(url, data, headers, verify=verify, socks5_port=port)
            return _req_curl_cli_socks5(url, port, data, headers, verify=verify)
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"SOCKS5 tunnel thất bại: {last_err}")


def _req_urllib(
    url: str,
    data: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    verify: bool = True,
) -> bytes:
    ctx = ssl.create_default_context()
    if CA_CERT.exists():
        ctx.load_verify_locations(str(CA_CERT))
    if not verify:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    h = {"User-Agent": _UA}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, context=ctx, timeout=20) as r:
        return r.read()


def _request(
    url: str,
    data: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    verify: bool = True,
    proxy_port: Optional[int] = None,
) -> bytes:
    methods = []
    if proxy_port:
        methods.append(("socks5_tunnel", lambda: _req_via_socks5(url, data, headers, proxy_port, verify)))
    if _HAS_CURL_CFFI:
        methods.append(("curl_cffi", lambda: _req_curl_cffi(url, data, headers, verify)))
    if not proxy_port:
        methods.append(("socks5_tunnel", lambda: _req_via_socks5(url, data, headers, None, verify)))
    methods.append(("urllib", lambda: _req_urllib(url, data, headers, verify)))

    last_err: Optional[Exception] = None
    for name, fn in methods:
        try:
            return fn()
        except Exception as e:
            last_err = e
    raise RuntimeError(f"Tất cả phương thức HTTP đều thất bại ({url}): {last_err}")


# ---------------------------------------------------------------------------
# PIA API
# ---------------------------------------------------------------------------

def _load_creds() -> Tuple[str, str]:
    user = os.environ.get("PIA_USER", "").strip()
    pw = os.environ.get("PIA_PASS", "").strip()
    if (not user or not pw) and CREDS_FILE.exists():
        lines = [ln.strip() for ln in CREDS_FILE.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if len(lines) >= 2:
            user = user or lines[0]
            pw = pw or lines[1]
    if not user or not pw:
        raise RuntimeError(
            "Thiếu PIA_USER/PIA_PASS. Đặt biến môi trường hoặc tạo bkt_web/.pia_creds (dòng 1 user, dòng 2 pass)."
        )
    return user, pw


def get_token(user: str, pw: str, proxy_port: Optional[int] = None) -> str:
    body = urllib.parse.urlencode({"username": user, "password": pw}).encode("utf-8")
    raw = _request(
        TOKEN_URL,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        proxy_port=proxy_port,
    )
    resp = json.loads(raw)
    token = resp.get("token") or resp.get("api_token")
    if not token:
        raise RuntimeError(f"Không lấy được token PIA: {resp}")
    return str(token)


def get_server_list(proxy_port: Optional[int] = None) -> List[Dict[str, Any]]:
    raw = _request(SERVERLIST_URL, proxy_port=proxy_port)
    return json.loads(raw.split(b"\n", 1)[0]).get("regions", [])


def find_regions(
    regions: List[Dict[str, Any]],
    country_code: str,
    region_id: str = "",
) -> List[Dict[str, Any]]:
    """Tìm tất cả region PIA có WireGuard theo mã ISO country (vd DE/GB/KR/JP/FR/US)."""
    cc = _norm_cc(country_code)
    matches = [
        r for r in regions
        if _norm_cc(r.get("country", "")) == cc and r.get("servers", {}).get("wg")
    ]
    if region_id:
        rid = region_id.strip().lower()
        exact = [r for r in matches if str(r.get("id", "")).lower() == rid]
        if exact:
            return exact
        raise RuntimeError(
            f"Không tìm thấy region_id={region_id!r} trong {cc}. Có sẵn: {[r['id'] for r in matches]}"
        )
    if not matches:
        avail = sorted({_norm_cc(r.get("country", "")) for r in regions if r.get("country")})
        raise RuntimeError(f"Không tìm thấy PIA WG region cho {cc}. Mã nước có sẵn: {', '.join(avail[:20])}")
    # Ưu tiên region có port_forward, giữ thứ tự ổn định theo id
    matches.sort(key=lambda r: (0 if r.get("port_forward") else 1, str(r.get("id", ""))))
    return matches


def find_region(regions: List[Dict[str, Any]], country_code: str) -> Dict[str, Any]:
    return find_regions(regions, country_code)[0]


def gen_wg_keypair() -> Tuple[str, str]:
    if _HAS_CRYPTO:
        from cryptography.hazmat.primitives.serialization import (
            Encoding, NoEncryption, PrivateFormat, PublicFormat,
        )
        priv = X25519PrivateKey.generate()
        priv_b = priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
        pub_b = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        return base64.b64encode(priv_b).decode("ascii"), base64.b64encode(pub_b).decode("ascii")
    priv = subprocess.check_output(["wg", "genkey"]).decode("ascii").strip()
    pub = subprocess.check_output(["wg", "pubkey"], input=priv.encode("ascii")).decode("ascii").strip()
    return priv, pub


def register_key(
    token: str,
    server_ip: str,
    pubkey: str,
    proxy_port: Optional[int] = None,
) -> Dict[str, Any]:
    """Đăng ký WireGuard public key lên cổng 1337/addKey của server PIA."""
    query = urllib.parse.urlencode({"pt": token, "pubkey": pubkey})
    url = f"https://{server_ip}:1337/addKey?{query}"
    # shortcut: gọi trực tiếp IP:1337 không verify cert vì cert ký theo CN hostname của PIA; nâng cấp nếu có pia_ca.crt + SNI
    if proxy_port:
        raw = _req_via_socks5(url, proxy_port=proxy_port, verify=False)
    else:
        raw = _req_urllib(url, verify=False)
    resp = json.loads(raw)
    if resp.get("status") != "OK":
        raise RuntimeError(f"addKey failed ({server_ip}): {resp}")
    return resp


def build_conf(
    priv_key: str,
    peer_ip: str,
    server_pubkey: str,
    endpoint_ip: str,
    dns: str = "10.0.0.242",
    region_id: str = "",
) -> str:
    header = f"# pia_region_id = {region_id}\n" if region_id else ""
    return (
        f"{header}"
        f"[Interface]\n"
        f"PrivateKey = {priv_key}\n"
        f"Address = {peer_ip}\n"
        f"DNS = {dns}\n\n"
        f"[Peer]\n"
        f"PublicKey = {server_pubkey}\n"
        f"AllowedIPs = 0.0.0.0/0, ::/0\n"
        f"Endpoint = {endpoint_ip}:1337\n"
        f"PersistentKeepalive = 25\n"
    )


def _conf_filename(country_code: str, region_id: str, suffix: str = "") -> str:
    """Luôn bắt đầu bằng <cc>_ để vpn_region_for() và catalog_pia_live() nhận đúng quốc gia."""
    cc = _norm_cc(country_code).lower()
    slug = re.sub(r"[^a-z0-9]+", "_", region_id.lower()).strip("_")
    # Bỏ prefix trùng nước nếu đã có (vd de_berlin -> berlin, uk_manchester -> manchester)
    for pref in (f"{cc}_", "uk_" if cc == "gb" else ""):
        if pref and slug.startswith(pref):
            slug = slug[len(pref):]
            break
    base = f"{cc}_{slug}" if slug and slug != cc else cc
    return f"{base}{suffix}.conf"


def _write_secret_file(out_path: Path, content: str) -> None:
    """Ghi atomic với quyền 0600 (chứa WireGuard PrivateKey), giữ owner theo thư mục cha khi chạy bằng root."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".pia_", suffix=".tmp", dir=str(out_path.parent))
    try:
        os.chmod(tmp_name, 0o600)
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            pstat = os.stat(out_path.parent)
            if pstat.st_uid != 0 or pstat.st_gid != 0:
                os.chown(tmp_name, pstat.st_uid, pstat.st_gid)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(tmp_name, out_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_REFRESH_LOCK = threading.Lock()
_CACHE: Dict[str, Any] = {"token": "", "token_exp": 0.0, "regions": [], "regions_exp": 0.0}


def _cached_token_and_regions(
    proxy_port: Optional[int] = None,
    force_token: bool = False,
) -> Tuple[str, List[Dict[str, Any]]]:
    now = time.time()
    token = _CACHE["token"] if (not force_token and now < _CACHE["token_exp"]) else ""
    if not token:
        user, pw = _load_creds()
        token = get_token(user, pw, proxy_port=proxy_port)
        _CACHE["token"] = token
        _CACHE["token_exp"] = now + 1200.0  # 20 phút
    regions = _CACHE["regions"] if now < _CACHE["regions_exp"] else []
    if not regions:
        regions = get_server_list(proxy_port=proxy_port)
        _CACHE["regions"] = regions
        _CACHE["regions_exp"] = now + 1800.0  # 30 phút
    return token, regions


def _read_region_id_from_conf(conf_path: Path) -> str:
    if not conf_path.is_file():
        return ""
    try:
        for line in conf_path.read_text(encoding="utf-8", errors="ignore").splitlines()[:5]:
            m = re.match(r"^\s*#\s*pia_region_id\s*=\s*(\S+)", line)
            if m:
                return m.group(1).strip()
    except Exception:
        pass
    return ""


def _gen_for_region(
    token: str,
    region: Dict[str, Any],
    out_path: Path,
    proxy_port: Optional[int] = None,
) -> Path:
    wg_servers = region.get("servers", {}).get("wg", [])
    if not wg_servers:
        raise RuntimeError(f"Region {region['id']} không có WireGuard server")
    srv_ip = wg_servers[0]["ip"]

    priv, pub = gen_wg_keypair()
    info = register_key(token, srv_ip, pub, proxy_port=proxy_port)
    dns_list = info.get("dns_servers") or ["10.0.0.242"]
    conf = build_conf(
        priv, info["peer_ip"], info["server_key"], srv_ip, dns_list[0], region_id=str(region["id"])
    )
    _write_secret_file(out_path, conf)
    print(f"[PIA] {region['id']} ({srv_ip}) -> {out_path}", flush=True)
    return out_path


def ensure_fresh_conf(
    conf_rel_path: str,
    max_age_sec: int = 7200,
    force: bool = False,
    proxy_port: Optional[int] = None,
) -> Path:
    """Tự đăng ký lại key WireGuard cho file PIALive/*.conf nếu đã cũ quá max_age_sec hoặc force=True."""
    norm = str(conf_rel_path or "").replace("\\", "/")
    target = (BASE_DIR / "vpn_configs" / norm).resolve()
    if not norm.startswith("PIALive/"):
        return target
    if not force and target.is_file() and (time.time() - target.stat().st_mtime) < max_age_sec:
        return target
    cc = parse_pia_country(target.name)
    if not cc:
        return target
    with _REFRESH_LOCK:
        if not force and target.is_file() and (time.time() - target.stat().st_mtime) < max_age_sec:
            return target
        rid = _read_region_id_from_conf(target)
        token, regions = _cached_token_and_regions(proxy_port=proxy_port)
        region = find_regions(regions, cc, region_id=rid)[0]
        try:
            return _gen_for_region(token, region, target, proxy_port=proxy_port)
        except Exception:
            # Token cache có thể vừa hết hạn: lấy token mới thử lại 1 lần
            token, regions = _cached_token_and_regions(proxy_port=proxy_port, force_token=True)
            region = find_regions(regions, cc, region_id=rid)[0]
            return _gen_for_region(token, region, target, proxy_port=proxy_port)


def gen_one(
    country: str,
    out_path: Optional[Path] = None,
    proxy_port: Optional[int] = None,
    region_id: str = "",
) -> Path:
    user, pw = _load_creds()
    token = get_token(user, pw, proxy_port=proxy_port)
    regions = get_server_list(proxy_port=proxy_port)
    region = find_regions(regions, country, region_id=region_id)[0]
    target = out_path or (PIA_LIVE_DIR / _conf_filename(country, region["id"]))
    return _gen_for_region(token, region, target, proxy_port=proxy_port)


def refresh_all(
    country: str,
    proxy_port: Optional[int] = None,
    limit: int = 0,
) -> List[Path]:
    """Làm mới conf cho các region của quốc gia (mặc định toàn bộ region WG của nước đó, hoặc giới hạn bởi limit)."""
    user, pw = _load_creds()
    token = get_token(user, pw, proxy_port=proxy_port)
    regions = find_regions(get_server_list(proxy_port=proxy_port), country)
    if limit > 0:
        regions = regions[:limit]
    written: List[Path] = []
    for idx, region in enumerate(regions):
        out = PIA_LIVE_DIR / _conf_filename(country, region["id"])
        written.append(_gen_for_region(token, region, out, proxy_port=proxy_port))
        if idx + 1 < len(regions):
            time.sleep(1.5)
    return written


def parse_pia_country(filename_or_rel: str) -> str:
    """Lấy mã nước 2 chữ cái chuẩn (DE/GB/KR/JP/US/FR...) từ tên file trong PIALive/."""
    stem = Path(filename_or_rel).stem.lower()
    head = re.split(r"[_.-]", stem, maxsplit=1)[0]
    if head in ("uk", "gb"):
        return "GB"
    if len(head) == 2 and head.isalpha():
        return head.upper()
    return ""


def catalog_pia_live() -> Dict[str, List[Dict[str, str]]]:
    """Scan PIALive/*.conf -> dict country_code -> list entry (gọi từ vpn_manager)."""
    result: Dict[str, List[Dict[str, str]]] = {}
    if not PIA_LIVE_DIR.exists():
        return result
    for conf in sorted(PIA_LIVE_DIR.glob("*.conf")):
        cc = parse_pia_country(conf.name)
        if not cc:
            continue
        stem = conf.stem.lower()
        parts = stem.split("_", 1)
        city = parts[1].replace("_", " ").title() if len(parts) > 1 else cc
        result.setdefault(cc, []).append({
            "rel_path": str(conf.relative_to(BASE_DIR / "vpn_configs")),
            "server": stem,
            "city": city,
            "category": "PIA live",
            "label": f"{cc} • {city} • {stem} (PIA live)",
            "country": cc,
        })
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(description="Generate PIA WireGuard .conf on-demand")
    ap.add_argument("--region", default="DE", help="Mã quốc gia ISO: DE, GB, US, KR, JP, FR...")
    ap.add_argument("--region-id", default="", help="Chọn đích danh region id của PIA (vd de-frankfurt)")
    ap.add_argument("--out", help="Output .conf path (chỉ dùng khi --count 1 và không --refresh-all)")
    ap.add_argument("--count", type=int, default=1, help="Số conf cần sinh (tự xoay vòng các region khác nhau của nước đó)")
    ap.add_argument("--refresh-all", action="store_true", help="Sinh/làm mới conf cho mọi region của quốc gia (giới hạn bởi --limit)")
    ap.add_argument("--limit", type=int, default=0, help="Giới hạn số region khi dùng --refresh-all (0 = tất cả)")
    ap.add_argument("--proxy-port", type=int, default=0, help="Chỉ định SOCKS5 port (0 = tự chọn)")
    args = ap.parse_args()

    proxy_port = args.proxy_port or None

    if args.refresh_all:
        paths = refresh_all(args.region, proxy_port=proxy_port, limit=args.limit)
        print(f"[PIA] Đã refresh {len(paths)} conf(s)")
        return

    count = max(1, args.count)
    user, pw = _load_creds()
    token = get_token(user, pw, proxy_port=proxy_port)
    regions = find_regions(get_server_list(proxy_port=proxy_port), args.region, region_id=args.region_id)

    for i in range(count):
        region = regions[i % len(regions)]
        if args.out and count == 1:
            out = Path(args.out)
        else:
            # Nếu count vượt số region sẵn có thì mới đánh số hậu tố
            dup_idx = i // len(regions)
            suffix = f"_{dup_idx + 1:02d}" if dup_idx > 0 else ""
            out = PIA_LIVE_DIR / _conf_filename(args.region, region["id"], suffix=suffix)
        _gen_for_region(token, region, out, proxy_port=proxy_port)
        if i + 1 < count:
            time.sleep(1.5)


if __name__ == "__main__":
    main()
