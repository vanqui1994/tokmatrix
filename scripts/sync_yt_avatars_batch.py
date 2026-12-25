#!/usr/bin/env python3
"""Batch sync TikTok avatars to match each active channel's YouTube source avatar.

Calls the live local tokmatrix-web endpoint `/api/channels/{id}/profile-ops/update-avatar`
with `avatar_data_url` + `apply_live=True`, so it shares `vpn_manager` (5-slot NordVPN cap)
and `profile_session` locks with active upload workers without restarting the server.
"""

from __future__ import annotations

import base64
import io
import json
import os
import signal
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image

from bkt_web import paths, tiktok_profile_ops

API_BASE = os.environ.get("TOKMATRIX_API_BASE", "http://127.0.0.1:8080").rstrip("/")
DB_PATH = Path(os.environ.get("TOKMATRIX_DB_PATH", str(paths.DB_PATH)))
AVATAR_DIR = paths.STATIC_DIR / "channel_avatars"
STORAGE_DIR = paths.BASE_DIR / "storage"
STATE_FILE = STORAGE_DIR / "avatar_sync_state.json"
LOG_FILE = STORAGE_DIR / "avatar_sync_batch.log"
PID_FILE = STORAGE_DIR / "avatar_sync_batch.pid"

# Max Hamming distance (out of 64 bits) to consider live TikTok avatar matched to YouTube PNG.
DHASH_MATCH_MAX = 6
HTTP_TIMEOUT_SEC = 480
BUSY_COOLDOWN_SEC = 60
VPN_SLOT_BACKOFF_SEC = 25
CAPTCHA_MARKERS = ("captcha", "verify", "robot", "puzzle", "chống bot", "xác minh")
BUSY_MARKERS = ("đang bận", "profilebusy", "in_process", "đang chạy")
SLOT_MARKERS = ("slot nordvpn", "chờ nhả", "không kết nối được tiktok", "hoãn lượt này")

_STOP = False


def _handle_signal(signum: int, _frame: Any) -> None:
    global _STOP
    _STOP = True
    _log(f"Received signal {signum}, stopping cleanly after current step...")


def _log(msg: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def hamming_hex(h1: str, h2: str) -> int:
    if len(h1) != 16 or len(h2) != 16:
        return 64
    return bin(int(h1, 16) ^ int(h2, 16)).count("1")


def check_live_dhash(username: str, local_png: Path) -> tuple[bool, int, str]:
    """Compare live public TikTok avatar (0 VPN, 0 cookie) with local normalized YouTube PNG."""
    if not username or not local_png.is_file():
        return False, 64, "missing_input"
    try:
        loc_dh = tiktok_profile_ops._dhash_hex(Image.open(local_png))
        pub = tiktok_profile_ops.fetch_public_user(username, timeout=10)
        av_url = (pub.get("user") or {}).get("avatarLarger") or (pub.get("user") or {}).get("avatarMedium") or ""
        if not av_url:
            return False, 64, f"no_public_avatar(sc={pub.get('status_code')})"
        raw = urllib.request.urlopen(
            urllib.request.Request(av_url, headers={"User-Agent": "Mozilla/5.0"}),
            timeout=10,
        ).read()
        tt_dh = tiktok_profile_ops._dhash_hex(Image.open(io.BytesIO(raw)))
        dist = hamming_hex(loc_dh, tt_dh)
        return dist <= DHASH_MATCH_MAX, dist, tt_dh
    except Exception as exc:
        return False, 64, f"err:{exc}"


def get_open_nord_confs() -> set[str]:
    try:
        data = json.loads(urllib.request.urlopen(f"{API_BASE}/api/vpn/active-tunnels", timeout=5).read())
        return {
            str(t.get("conf_rel_path") or "").strip()
            for t in data.get("tunnels") or []
            if "NordLive" in str(t.get("conf_rel_path") or "")
        }
    except Exception:
        return set()


def load_targets() -> list[dict[str, Any]]:
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        paused = {r[0] for r in conn.execute("SELECT channel_id FROM manual_fix_accounts").fetchall()}
        rows = conn.execute(
            "SELECT id, username, country, status, vpn_config, cookie, raise_config "
            "FROM channels ORDER BY id"
        ).fetchall()
    finally:
        conn.close()

    targets: list[dict[str, Any]] = []
    for r in rows:
        st = (r["status"] or "").upper()
        if any(k in st for k in ("DIE", "SUSPEND", "LOCK")) or st == "THÙNG RÁC":
            continue
        cc = (r["country"] or "").upper()
        if cc == "KR":
            continue
        rc = {}
        try:
            rc = json.loads(r["raise_config"] or "{}")
        except Exception:
            pass
        cid = int(r["id"])
        if cid in paused or bool(rc.get("auto_upload_pause")):
            continue
        yt_src = str(rc.get("yt_url") or rc.get("source_channel") or "").strip()
        if not yt_src:
            continue
        png_path = AVATAR_DIR / f"ch_{cid}.png"
        if not png_path.is_file() or not (r["vpn_config"] or "").strip() or not (r["cookie"] or "").strip():
            continue
        yt_av_url = str(rc.get("yt_avatar_url") or "").strip()
        already_synced = bool(yt_av_url and rc.get("tiktok_avatar_synced_yt_url") == yt_av_url)
        tg = str(rc.get("topic_group") or "")
        targets.append({
            "id": cid,
            "username": (r["username"] or "").strip().lstrip("@"),
            "country": cc,
            "topic_group": tg,
            "is_story": tg.startswith("STORY_"),
            "vpn_config": (r["vpn_config"] or "").strip(),
            "yt_avatar_url": yt_av_url,
            "png_path": str(png_path),
            "already_synced": already_synced,
        })

    # Prioritize STORY_* first, grouped by vpn_config so shared servers run back-to-back.
    targets.sort(key=lambda x: (0 if x["is_story"] else 1, x["vpn_config"], x["id"]))
    return targets


def mark_db_synced(cid: int, yt_avatar_url: str, method: str) -> None:
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    try:
        row = conn.execute("SELECT COALESCE(raise_config, '{}') FROM channels WHERE id=?", (cid,)).fetchone()
        rc = json.loads(row[0] or "{}") if row else {}
        rc["tiktok_avatar_synced_yt_url"] = yt_avatar_url or rc.get("yt_avatar_url") or "synced"
        rc["tiktok_avatar_synced_at"] = int(time.time())
        rc["tiktok_avatar_sync_method"] = method
        conn.execute("UPDATE channels SET raise_config=? WHERE id=?", (json.dumps(rc, ensure_ascii=False), cid))
        conn.commit()
    finally:
        conn.close()


def call_update_avatar_api(cid: int, png_path: Path) -> tuple[int, str]:
    # Send avatar_data_url explicitly to avoid cached-file path bugs in older stats_routes.
    data_url = "data:image/png;base64," + base64.b64encode(png_path.read_bytes()).decode("ascii")
    payload = json.dumps({"avatar_data_url": data_url, "apply_live": True}).encode("utf-8")
    req = urllib.request.Request(
        f"{API_BASE}/api/channels/{cid}/profile-ops/update-avatar",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SEC) as resp:
            return resp.status, resp.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")
    except Exception as exc:
        return 0, str(exc)


def pick_next_channel(
    pending: list[dict[str, Any]],
    open_confs: set[str],
    cooldown_until: dict[int, float],
    now: float,
) -> dict[str, Any] | None:
    ready = [c for c in pending if cooldown_until.get(c["id"], 0) <= now]
    if not ready:
        return None
    # Reuse any already-open NordVPN tunnel first (0 extra Nord slots).
    warm = [c for c in ready if c["vpn_config"] in open_confs]
    if warm:
        warm.sort(key=lambda x: (0 if x["is_story"] else 1, x["id"]))
        return warm[0]
    return ready[0]


def save_state(state: dict[str, Any]) -> None:
    state["updated_at"] = int(time.time())
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE_FILE)


def _acquire_pid_lock() -> bool:
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    if PID_FILE.is_file():
        try:
            old_pid = int(PID_FILE.read_text().strip())
            os.kill(old_pid, 0)
            _log(f"Another avatar sync batch is already running (PID {old_pid}). Exiting.")
            return False
        except (ValueError, ProcessLookupError, PermissionError):
            pass
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    return True


def _classify_error(status: int, detail: str) -> str:
    low = detail.lower()
    if any(m in low for m in CAPTCHA_MARKERS):
        return "captcha"
    if any(m in low for m in BUSY_MARKERS):
        return "busy"
    if status == 503 or any(m in low for m in SLOT_MARKERS):
        return "slot"
    if "3002284" in low or "slow down" in low or "editing too fast" in low:
        return "rate_limit"
    if "vẫn ảnh cũ" in low or status == 0:
        return "verify_after"
    return "error"


def main() -> int:
    if "--self-check" in sys.argv:
        assert hamming_hex("0000000000000000", "000000000000000f") == 4
        assert _classify_error(422, '{"detail":"Profile đang bận: in_process"}') == "busy"
        assert _classify_error(503, '{"detail":"VPN của kênh không kết nối được TikTok"}') == "slot"
        assert _classify_error(422, '{"detail":"TikTok captcha verify required"}') == "captcha"
        assert _classify_error(422, '{"detail":"3002284 Slow down"}') == "rate_limit"
        assert _classify_error(422, '{"detail":"trang hồ sơ vẫn ảnh cũ"}') == "verify_after"
        picked = pick_next_channel(
            [
                {"id": 1, "is_story": True, "vpn_config": "NordLive/de1.conf"},
                {"id": 2, "is_story": False, "vpn_config": "NordLive/uk1.conf"},
            ],
            {"NordLive/uk1.conf"},
            {},
            100.0,
        )
        assert picked and picked["id"] == 2
        print("self-check OK")
        return 0

    if not _acquire_pid_lock():
        return 1

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    try:
        all_targets = load_targets()
        pending: list[dict[str, Any]] = []
        results: dict[str, dict[str, Any]] = {}
        if STATE_FILE.is_file():
            try:
                prev = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                results = prev.get("results") or {}
            except Exception:
                results = {}

        for t in all_targets:
            k = str(t["id"])
            if t["already_synced"]:
                results.setdefault(k, {
                    "id": t["id"], "username": t["username"], "country": t["country"],
                    "status": "already_matched", "detail": "previously_synced",
                })
            else:
                pending.append(t)

        def write_progress(running: bool = True) -> None:
            counts = {"done": 0, "already_matched": 0, "captcha_blocked": 0, "rate_limited": 0, "failed": 0}
            for r in results.values():
                st = r.get("status", "failed")
                counts[st] = counts.get(st, 0) + 1
            save_state({
                "pid": os.getpid(),
                "running": running,
                "total": len(all_targets),
                "pending": len(pending),
                "counts": counts,
                "results": results,
            })

        _log(f"Starting YouTube->TikTok avatar sync: total={len(all_targets)}, pending={len(pending)}, already={len(all_targets)-len(pending)}")
        write_progress(True)

        cooldown_until: dict[int, float] = {}
        attempts: dict[int, int] = {}
        slot_retries: dict[int, int] = {}

        while pending and not _STOP:
            now = time.time()
            open_confs = get_open_nord_confs()
            ch = pick_next_channel(pending, open_confs, cooldown_until, now)
            if ch is None:
                wait_s = max(5.0, min(cooldown_until.get(c["id"], now + 5.0) for c in pending) - now)
                _log(f"All {len(pending)} remaining channels on cooldown; sleeping {wait_s:.0f}s...")
                for _ in range(int(wait_s)):
                    if _STOP:
                        break
                    time.sleep(1)
                continue

            cid = ch["id"]
            uname = ch["username"]
            png_path = Path(ch["png_path"])
            is_warm = ch["vpn_config"] in open_confs

            # 1. Zero-VPN pre-check: skip if live TikTok avatar already matches YouTube avatar.
            matched, dist, info = check_live_dhash(uname, png_path)
            if matched:
                _log(f"SKIP_MATCHED #{cid} @{uname} ({ch['country']} {ch['topic_group']}) dist={dist}/64")
                mark_db_synced(cid, ch["yt_avatar_url"], f"already_matched_dhash_{dist}")
                results[str(cid)] = {
                    "id": cid, "username": uname, "country": ch["country"],
                    "status": "already_matched", "dist": dist, "at": int(time.time()),
                }
                pending = [x for x in pending if x["id"] != cid]
                write_progress(True)
                continue

            # 2. Call live API (reuses server's NordVPN slot manager & Chrome profile lock).
            t0 = time.time()
            _log(f"SYNC #{cid} @{uname} ({ch['country']} {ch['topic_group']}, warm={is_warm}, pre_dist={dist})...")
            status, body = call_update_avatar_api(cid, png_path)
            elapsed = time.time() - t0
            detail = body[:300]
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict) and parsed.get("detail"):
                    detail = str(parsed["detail"])
            except Exception:
                pass

            if status == 200:
                _log(f"DONE #{cid} @{uname} OK in {elapsed:.1f}s")
                mark_db_synced(cid, ch["yt_avatar_url"], "api_live_200")
                results[str(cid)] = {
                    "id": cid, "username": uname, "country": ch["country"],
                    "status": "done", "elapsed": round(elapsed, 1), "at": int(time.time()),
                }
                pending = [x for x in pending if x["id"] != cid]
                write_progress(True)
                time.sleep(2)
                continue

            kind = _classify_error(status, detail)

            if kind == "verify_after":
                time.sleep(6)
                matched2, dist2, _ = check_live_dhash(uname, png_path)
                if matched2:
                    _log(f"DONE_VERIFIED #{cid} @{uname} (post-check dist={dist2}/64 after {status} in {elapsed:.1f}s)")
                    mark_db_synced(cid, ch["yt_avatar_url"], f"verified_dhash_{dist2}")
                    results[str(cid)] = {
                        "id": cid, "username": uname, "country": ch["country"],
                        "status": "done", "dist": dist2, "elapsed": round(elapsed, 1), "at": int(time.time()),
                    }
                    pending = [x for x in pending if x["id"] != cid]
                    write_progress(True)
                    continue

            if kind == "captcha":
                _log(f"CAPTCHA_BLOCKED #{cid} @{uname} — stopping immediately for this account: {detail[:180]}")
                results[str(cid)] = {
                    "id": cid, "username": uname, "country": ch["country"],
                    "status": "captcha_blocked", "detail": detail[:240], "at": int(time.time()),
                }
                pending = [x for x in pending if x["id"] != cid]
                write_progress(True)
                continue

            if kind == "rate_limit":
                _log(f"RATE_LIMITED #{cid} @{uname} (3002284, not purged): {detail[:180]}")
                results[str(cid)] = {
                    "id": cid, "username": uname, "country": ch["country"],
                    "status": "rate_limited", "detail": detail[:240], "at": int(time.time()),
                }
                pending = [x for x in pending if x["id"] != cid]
                write_progress(True)
                continue

            if kind == "busy":
                slot_retries[cid] = slot_retries.get(cid, 0) + 1
                if slot_retries[cid] <= 8:
                    cooldown_until[cid] = time.time() + BUSY_COOLDOWN_SEC
                    _log(f"BUSY #{cid} @{uname} (try {slot_retries[cid]}/8), cooldown {BUSY_COOLDOWN_SEC}s")
                    continue

            if kind == "slot":
                slot_retries[cid] = slot_retries.get(cid, 0) + 1
                if slot_retries[cid] <= 40:
                    cooldown_until[cid] = time.time() + VPN_SLOT_BACKOFF_SEC
                    _log(f"VPN_BUSY #{cid} @{uname} ({status}, try {slot_retries[cid]}/40), backoff {VPN_SLOT_BACKOFF_SEC}s: {detail[:120]}")
                    time.sleep(VPN_SLOT_BACKOFF_SEC)
                    continue

            attempts[cid] = attempts.get(cid, 0) + 1
            if attempts[cid] < 2:
                cooldown_until[cid] = time.time() + 120
                _log(f"RETRY_LATER #{cid} @{uname} (HTTP {status}, {elapsed:.1f}s): {detail[:180]}")
                continue

            _log(f"FAILED #{cid} @{uname} (HTTP {status}, {elapsed:.1f}s): {detail[:200]}")
            results[str(cid)] = {
                "id": cid, "username": uname, "country": ch["country"],
                "status": "failed", "http_status": status, "detail": detail[:240], "at": int(time.time()),
            }
            pending = [x for x in pending if x["id"] != cid]
            write_progress(True)

        write_progress(False)
        _log(f"Finished batch run (stopped={_STOP}). Remaining pending={len(pending)}.")
        return 0
    finally:
        try:
            if PID_FILE.is_file() and PID_FILE.read_text().strip() == str(os.getpid()):
                PID_FILE.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
