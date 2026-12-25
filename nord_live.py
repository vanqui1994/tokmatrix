"""Gán server NordVPN lấy TRỰC TIẾP từ NordVPN API cho từng kênh, server chết thì tự đổi.

Với mỗi kênh: gọi api.nordvpn.com lấy server WireGuard đang online đúng quốc gia của kênh
(tải thấp trước), chọn server chưa kênh nào dùng, kiểm tra tunnel ra được Internet, ghi file
.conf thật vào bkt_web/vpn_configs/NordLive/ rồi gán vào channels.vpn_config. Mọi chỗ đang
dùng vpn_config (quét, mở profile, đăng bài) của backend chạy y như cũ.

Server chết → failover(): bỏ server đó, thử server kế tiếp, tối đa MAX_TRIES lần.

Private key NordLynx lấy từ access token (bkt_web/.nord_token hoặc env NORDVPN_TOKEN).

CLI:
    python nord_live.py 89 222 258        # gán + kiểm tra cho các kênh
    python nord_live.py all [--verify]    # gán cho toàn bộ kênh
"""
from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set

_SELF_DIR = Path(__file__).resolve().parent
_EXT_MAC_DIR = _SELF_DIR.parent / "SSMATool Tiktok"
if sys.platform != "win32" and (_EXT_MAC_DIR / "bkt_web").is_dir():
    PROJECT_DIR = _EXT_MAC_DIR
else:
    PROJECT_DIR = _SELF_DIR
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from bkt_web import nord_api, vpn_manager  # noqa: E402
from bkt_web.db_utils import connect_db  # noqa: E402

BKT_DIR = PROJECT_DIR / "bkt_web"
DB_PATH = BKT_DIR / "bkt_channels.db"
LIVE_DIR_NAME = "NordLive"
LIVE_DIR = vpn_manager.VPN_CONFIGS_DIR / LIVE_DIR_NAME
TOKEN_FILE = BKT_DIR / ".nord_token"
KEY_CACHE = BKT_DIR / ".nord_key"
MAX_TRIES = int(os.environ.get("TOKMATRIX_NORD_FAILOVER_TRIES", "5"))
BAD_TTL = 30 * 60
# Mặc định mỗi kênh dùng 1 server NordLive riêng biệt (chia tải IP chống liên đới).
# Đặt TOKMATRIX_NORD_SHARED=1 nếu muốn gom chung 1 server mỗi quốc gia.
SHARED = os.environ.get("TOKMATRIX_NORD_SHARED", "0") == "1"

_bad_hosts: Dict[str, float] = {}


def save_token(token: str) -> None:
    TOKEN_FILE.write_text(token.strip(), encoding="utf-8")
    try:
        os.chmod(TOKEN_FILE, 0o600)
    except Exception:
        pass


def private_key(refresh: bool = False) -> str:
    """Key NordLynx lấy từ token, cache vào .nord_key (quyền 600)."""
    if not refresh and KEY_CACHE.exists():
        k = KEY_CACHE.read_text(encoding="utf-8", errors="ignore").strip()
        if k:
            return k
    token = os.environ.get("NORDVPN_TOKEN", "").strip()
    if not token and TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text(encoding="utf-8", errors="ignore").strip()
    if token:
        auth = base64.b64encode(f"token:{token}".encode()).decode()
        req = urllib.request.Request(
            "https://api.nordvpn.com/v1/users/services/credentials",
            headers={"Authorization": f"Basic {auth}", "User-Agent": "TokMatrix-Workstation/3.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as r:
                key = json.loads(r.read().decode()).get("nordlynx_private_key", "").strip()
            if key:
                KEY_CACHE.write_text(key, encoding="utf-8")
                try:
                    os.chmod(KEY_CACHE, 0o600)
                except Exception:
                    pass
                return key
        except Exception as exc:
            print(f"[NordLive] Không lấy được key từ token: {exc}")
    return (nord_api.get_nord_private_key() if hasattr(nord_api, "get_nord_private_key") else nord_api.DEFAULT_WIREGUARD_PRIVATE_KEY).strip()


COUNTRY_REMAP = {"UK": "GB", "LU": "DE", "BG": "DE"}  # LU/BG gộp vào server DE chung


def _norm_cc(country: str) -> str:
    cc = (country or "").strip().upper() or "DE"
    return COUNTRY_REMAP.get(cc, cc)


def _used_hosts(exclude_ch: int) -> Set[str]:
    conn = connect_db(DB_PATH)
    try:
        rows = conn.execute(
            "SELECT vpn_config FROM channels WHERE id != ? AND vpn_config LIKE ?",
            (exclude_ch, f"{LIVE_DIR_NAME}/%"),
        ).fetchall()
    finally:
        conn.close()
    return {Path(r[0]).stem.lower() for r in rows if r[0]}


def _shared_conf_for_country(cc: str, exclude_ch: int) -> Optional[tuple]:
    """Server live mà các kênh cùng quốc gia đang dùng chung (nếu có và chưa bị đánh dấu hỏng)."""
    conn = connect_db(DB_PATH)
    try:
        rows = conn.execute(
            "SELECT vpn_config, vpn_location, country, COUNT(*) n FROM channels "
            "WHERE id != ? AND vpn_config LIKE ? GROUP BY vpn_config ORDER BY n DESC",
            (exclude_ch, f"{LIVE_DIR_NAME}/%"),
        ).fetchall()
    finally:
        conn.close()
    now = time.time()
    for conf, loc, country, _n in rows:
        host = Path(conf).stem.lower()
        if _norm_cc(country) != cc or now - _bad_hosts.get(host, 0) < BAD_TTL:
            continue
        if (vpn_manager.VPN_CONFIGS_DIR / conf).exists():
            return conf, loc, host
    return None


def _write_conf(srv: Dict[str, Any], key: str) -> str:
    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    host = srv["hostname"].lower()
    path = LIVE_DIR / f"{host}.conf"
    path.write_text(
        "[Interface]\n"
        f"PrivateKey = {key}\n"
        "Address = 10.5.0.2/16\n"
        "DNS = 103.86.96.100\n\n"
        "[Peer]\n"
        f"PublicKey = {srv['public_key']}\n"
        "AllowedIPs = 0.0.0.0/0, ::/0\n"
        f"Endpoint = {host}:51820\n"
        "PersistentKeepalive = 25\n",
        encoding="utf-8",
    )
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass
    return f"{LIVE_DIR_NAME}/{host}.conf"


def _label(srv: Dict[str, Any]) -> str:
    name = srv["hostname"].split(".")[0]
    return f"{srv.get('country_code', '')} • {srv.get('city', '')} • {name} (Nord live)"


def _candidates(cc: str, exclude: Set[str]) -> List[Dict[str, Any]]:
    data = nord_api.get_nord_servers_for_country(cc, limit=200, force_refresh=True)
    now = time.time()
    out = []
    fallback = []
    for s in data.get("servers", []):
        h = s["hostname"].lower()
        if any("dedicated" in str(g).lower() for g in s.get("groups", [])):
            continue
        if now - _bad_hosts.get(h, 0) < BAD_TTL:
            continue
        if str(s.get("status", "online")).lower() != "online":
            continue
        fallback.append(s)
        if h not in exclude:
            out.append(s)
    return out if out else fallback


def test_conf(rel_conf: str, probe_id: int = 999999) -> bool:
    """Tunnel của config này có thật sự ra được Internet không."""
    try:
        t = vpn_manager.start_wireguard_proxy(probe_id, rel_conf)
        time.sleep(1.5)
        return vpn_manager.tunnel_reaches(t["socks_port"], timeout=10)
    except Exception:
        return False
    finally:
        try:
            vpn_manager.stop_wireguard_proxy(probe_id)
        except Exception:
            pass


def assign_live(ch_id: int, verify: bool = True, skip_host: str = "") -> Dict[str, Any]:
    """Chọn server Nord live chưa ai dùng cho kênh, kiểm tra kết nối, ghi vào DB."""
    conn = connect_db(DB_PATH)
    try:
        row = conn.execute("SELECT country, COALESCE(raise_config, '') FROM channels WHERE id=?", (ch_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        return {"ok": False, "error": f"Không có kênh #{ch_id}"}
    try:
        _rc_nl = json.loads(row[1]) if str(row[1] or "").strip().startswith("{") else {}
    except Exception:
        _rc_nl = {}
    cc = _norm_cc(str(_rc_nl.get("vpn_country_override") or "").strip() or row[0])
    if SHARED:
        shared = _shared_conf_for_country(cc, ch_id)
        if shared and shared[2] != skip_host.lower() and (not verify or test_conf(shared[0], 900000 + ch_id)):
            conf, label, host = shared
            conn = connect_db(DB_PATH)
            try:
                conn.execute("UPDATE channels SET vpn_config=?, vpn_location=?, nord_host=? WHERE id=?",
                             (conf, label, host, ch_id))
                conn.commit()
            finally:
                conn.close()
            return {"ok": True, "vpn_config": conf, "vpn_location": label, "tried": [host], "shared": True}
    key = private_key()
    exclude = set() if SHARED else _used_hosts(ch_id)
    if skip_host:
        exclude.add(skip_host.lower())
        _bad_hosts[skip_host.lower()] = time.time()

    tried: List[str] = []
    try:
        cands = _candidates(cc, exclude)
    except Exception as exc:
        return {"ok": False, "error": f"Lỗi gọi NordVPN API: {exc}"}
    for srv in cands[: (MAX_TRIES if verify else 1)]:
        rel = _write_conf(srv, key)
        tried.append(srv["hostname"])
        if verify and not test_conf(rel, 900000 + ch_id):
            _bad_hosts[srv["hostname"].lower()] = time.time()
            continue
        label = _label(srv)
        conn = connect_db(DB_PATH)
        try:
            if SHARED and skip_host:
                # Server chung của quốc gia chết → chuyển CẢ nhóm sang server mới.
                conn.execute(
                    "UPDATE channels SET vpn_config=?, vpn_location=?, nord_host=? WHERE vpn_config=?",
                    (rel, label, srv["hostname"].lower(), f"{LIVE_DIR_NAME}/{skip_host.lower()}.conf"),
                )
            conn.execute(
                "UPDATE channels SET vpn_config=?, vpn_location=?, nord_host=? WHERE id=?",
                (rel, label, srv["hostname"].lower(), ch_id),
            )
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, "vpn_config": rel, "vpn_location": label, "tried": tried}
    return {"ok": False, "tried": tried,
            "error": f"Không server Nord {cc} nào kết nối được (đã thử: {', '.join(tried) or 'không có'})"}


def current_conf(ch_id: int) -> str:
    conn = connect_db(DB_PATH)
    try:
        row = conn.execute("SELECT vpn_config FROM channels WHERE id=?", (ch_id,)).fetchone()
    finally:
        conn.close()
    return (row[0] if row else "") or ""


_alive_cache: Dict[str, float] = {}
ALIVE_TTL = 5 * 60


def ensure_alive(ch_id: int) -> Dict[str, Any]:
    """Server hiện tại còn sống thì giữ; chết hoặc chưa phải Nord live thì đổi server live khác."""
    conf = current_conf(ch_id)
    if conf.startswith(LIVE_DIR_NAME + "/"):
        if time.time() - _alive_cache.get(conf, 0) < ALIVE_TTL:
            return {"ok": True, "vpn_config": conf, "switched": False, "cached": True}
        if test_conf(conf, 900000 + ch_id):
            _alive_cache[conf] = time.time()
            return {"ok": True, "vpn_config": conf, "switched": False}
    _alive_cache.pop(conf, None)
    res = assign_live(ch_id, skip_host=Path(conf).stem if conf.startswith(LIVE_DIR_NAME) else "")
    if res.get("ok"):
        _alive_cache[res["vpn_config"]] = time.time()
    res["switched"] = True
    res["old"] = conf
    return res


def assign_all(verify: bool = False, progress: Optional[Callable] = None) -> Dict[str, Any]:
    conn = connect_db(DB_PATH)
    try:
        ids = [r[0] for r in conn.execute("SELECT id FROM channels ORDER BY id").fetchall()]
    finally:
        conn.close()
    ok = fail = 0
    for i, ch_id in enumerate(ids, 1):
        res = assign_live(ch_id, verify=verify)
        if res.get("ok"):
            ok += 1
        else:
            fail += 1
        if progress:
            progress(i, len(ids), ch_id, res)
    return {"ok": ok, "failed": fail, "total": len(ids)}


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "all":
        print(assign_all(verify="--verify" in args,
                         progress=lambda i, n, c, r: print(f"[{i}/{n}] #{c}: {r.get('vpn_location') or r.get('error')}")))
    else:
        for a in args:
            print(a, ensure_alive(int(a)))
