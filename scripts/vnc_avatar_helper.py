#!/usr/bin/env python3
"""Human-in-the-loop VNC helper for updating TikTok avatars on DISPLAY=:1.

For each pending active channel (prioritizing the 63 STORY_* Reddit/2ch channels first):
1. Runs a 0-VPN public dHash pre-check and skips channels already displaying their YouTube avatar.
2. Opens visible Chrome on DISPLAY=:1 using the channel's own persistent profile and VPN tunnel.
3. Opens Edit Profile, loads the prepared 800x800 PNG (ch_<id>.png), and clicks Save once.
4. NEVER touches, clicks, or automates any CAPTCHA. If TikTok prompts a puzzle CAPTCHA,
   pauses cleanly and waits for the user to solve it manually on VNC (https://5phut.online/vnc/).
5. Detects completion (POST /api/update/profile/ status_code=0, or avatar asset path change,
   or public dHash match), saves DB sync state, closes the window, and moves to the next channel.
   Closing the browser window manually skips the current channel and advances to the next.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import re
import signal
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image

from bkt_web import paths, profile_session, tiktok_profile_ops, vpn_manager

API_BASE = os.environ.get("TOKMATRIX_API_BASE", "http://127.0.0.1:8080").rstrip("/")
DB_PATH = Path(os.environ.get("TOKMATRIX_DB_PATH", str(paths.DB_PATH)))
AVATAR_DIR = paths.STATIC_DIR / "channel_avatars"
STORAGE_DIR = paths.BASE_DIR / "storage"
LOG_FILE = STORAGE_DIR / "vnc_avatar_helper.log"
PID_FILE = STORAGE_DIR / "vnc_avatar_helper.pid"
DHASH_MATCH_MAX = 6

_STOP = False


def _handle_sig(signum: int, _frame: Any) -> None:
    global _STOP
    _STOP = True
    _log(f"Signal {signum} received — stopping cleanly after current step.")


def _log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def avatar_asset_path(url_or_html: str) -> str:
    """Extract TikTok avatar asset path ignoring CDN edge host (e.g. p16 vs p19)."""
    s = url_or_html or ""
    if not s.startswith("http"):
        m = re.search(r'"avatarLarger":"([^"]+)"', s)
        if not m:
            return ""
        s = m.group(1).replace("\\u002F", "/")
    try:
        return urllib.parse.urlparse(s).path.split("~")[0].strip("/")
    except Exception:
        return ""


def hamming_hex(h1: str, h2: str) -> int:
    if len(h1) != 16 or len(h2) != 16:
        return 64
    return bin(int(h1, 16) ^ int(h2, 16)).count("1")


def check_live_dhash(username: str, png_path: Path) -> tuple[bool, int]:
    if not username or not png_path.is_file():
        return False, 64
    try:
        loc_dh = tiktok_profile_ops._dhash_hex(Image.open(png_path))
        pub = tiktok_profile_ops.fetch_public_user(username, timeout=10)
        av = (pub.get("user") or {}).get("avatarLarger") or (pub.get("user") or {}).get("avatarMedium") or ""
        if not av:
            return False, 64
        raw = urllib.request.urlopen(urllib.request.Request(av, headers={"User-Agent": "Mozilla/5.0"}), timeout=10).read()
        tt_dh = tiktok_profile_ops._dhash_hex(Image.open(io.BytesIO(raw)))
        dist = hamming_hex(loc_dh, tt_dh)
        return dist <= DHASH_MATCH_MAX, dist
    except Exception:
        return False, 64


def get_active_nord_tunnels() -> dict[str, int]:
    """Return {conf_rel_path: socks_port} for currently open Nord tunnels inside tokmatrix-web."""
    try:
        data = json.loads(urllib.request.urlopen(f"{API_BASE}/api/vpn/active-tunnels", timeout=5).read())
        out: dict[str, int] = {}
        for t in data.get("tunnels") or []:
            conf = str(t.get("conf_rel_path") or "").strip()
            port = int(t.get("socks_port") or 0)
            if conf and port and "NordLive" in conf:
                out[conf] = port
        return out
    except Exception:
        return {}


def load_pending_targets(only_story: bool = False, only_ids: set[int] | None = None) -> list[dict[str, Any]]:
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        paused = {r[0] for r in conn.execute("SELECT channel_id FROM manual_fix_accounts").fetchall()}
        rows = conn.execute(
            "SELECT id, username, country, status, vpn_config, cookie, raise_config FROM channels ORDER BY id"
        ).fetchall()
    finally:
        conn.close()

    items: list[dict[str, Any]] = []
    for r in rows:
        cid = int(r["id"])
        if only_ids and cid not in only_ids:
            continue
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
        if not only_ids and (cid in paused or bool(rc.get("auto_upload_pause"))):
            continue
        tg = str(rc.get("topic_group") or "")
        is_story = tg.startswith("STORY_")
        if only_story and not is_story:
            continue
        yt_src = str(rc.get("yt_url") or rc.get("source_channel") or "").strip()
        yt_av = str(rc.get("yt_avatar_url") or "").strip()
        png_path = AVATAR_DIR / f"ch_{cid}.png"
        if not yt_src or not png_path.is_file() or not (r["vpn_config"] or "").strip() or not (r["cookie"] or "").strip():
            continue
        if yt_av and rc.get("tiktok_avatar_synced_yt_url") == yt_av:
            continue
        items.append({
            "id": cid,
            "username": (r["username"] or "").strip().lstrip("@"),
            "country": cc,
            "topic_group": tg,
            "is_story": is_story,
            "yt_label": str(rc.get("yt_handle") or rc.get("yt_name") or yt_src)[:40],
            "yt_avatar_url": yt_av,
            "vpn_config": (r["vpn_config"] or "").strip(),
            "png_path": str(png_path),
        })

    items.sort(key=lambda x: (0 if x["is_story"] else 1, x["vpn_config"], x["id"]))
    return items


def mark_db_synced(cid: int, yt_av: str, method: str) -> None:
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    try:
        row = conn.execute("SELECT COALESCE(raise_config, '{}') FROM channels WHERE id=?", (cid,)).fetchone()
        rc = json.loads(row[0] or "{}") if row else {}
        rc["tiktok_avatar_synced_yt_url"] = yt_av or rc.get("yt_avatar_url") or "synced"
        rc["tiktok_avatar_synced_at"] = int(time.time())
        rc["tiktok_avatar_sync_method"] = method
        conn.execute("UPDATE channels SET raise_config=? WHERE id=?", (json.dumps(rc, ensure_ascii=False), cid))
        conn.commit()
    finally:
        conn.close()


async def _inject_hud(page: Any, text: str) -> None:
    """Small read-only status strip at top-left so the human on VNC sees which channel is active."""
    try:
        await page.evaluate(
            """(msg) => {
                let el = document.getElementById("__tm_vnc_avatar_hud");
                if (!el) {
                    el = document.createElement("div");
                    el.id = "__tm_vnc_avatar_hud";
                    Object.assign(el.style, {
                        position: "fixed", top: "8px", left: "8px", zIndex: "2147483647",
                        background: "#111827", color: "#f9fafb", padding: "8px 14px",
                        borderRadius: "8px", fontFamily: "system-ui, sans-serif", fontSize: "13px",
                        fontWeight: "600", boxShadow: "0 4px 14px rgba(0,0,0,0.45)",
                        border: "2px solid #f59e0b", pointerEvents: "none", maxWidth: "680px"
                    });
                    document.body.appendChild(el);
                }
                el.textContent = msg;
            }""",
            text,
        )
    except Exception:
        pass


async def process_one_channel(ch: dict[str, Any], idx: int, total: int, wait_timeout: int) -> str:
    from playwright.async_api import async_playwright

    cid = ch["id"]
    uname = ch["username"]
    png_path = Path(ch["png_path"])
    conf = ch["vpn_config"]

    matched, dist = check_live_dhash(uname, png_path)
    if matched:
        mark_db_synced(cid, ch["yt_avatar_url"], f"already_matched_dhash_{dist}")
        _log(f"[{idx}/{total}] SKIP_MATCHED #{cid} @{uname} (dist={dist}/64)")
        return "already_matched"

    # Wait until at least 1 NordVPN slot is free (keep total Nord tunnels <= 4 alongside tokmatrix-web).
    socks_port = 0
    started_local_tunnel = False
    while not _STOP:
        active_nord = get_active_nord_tunnels()
        if conf in active_nord:
            socks_port = active_nord[conf]
            _log(f"[{idx}/{total}] Reusing open tunnel {conf} (:{socks_port}) for #{cid} @{uname}")
            break
        if len(active_nord) < 4:
            try:
                t_info = vpn_manager.start_wireguard_proxy(cid, conf, idle_ttl=max(300, wait_timeout + 60))
                socks_port = int(t_info["socks_port"])
                started_local_tunnel = True
                _log(f"[{idx}/{total}] Opened temp tunnel {conf} (:{socks_port}) for #{cid} @{uname}")
                break
            except Exception as exc:
                _log(f"[{idx}/{total}] VPN start retry for #{cid} ({conf}): {exc}")
        else:
            _log(f"[{idx}/{total}] Waiting for NordVPN slot ({len(active_nord)}/4 active) before opening #{cid}...")
        await asyncio.sleep(10)

    if _STOP or not socks_port:
        return "stopped"

    png_bytes = png_path.read_bytes()
    result_status = "skipped"
    try:
        with profile_session.acquire(cid, "vnc-avatar"):
            async with async_playwright() as p:
                context, _info = await profile_session.open_context(
                    p,
                    cid,
                    socks_port=socks_port,
                    headless=False,
                    extra_args=["--window-position=60,30", "--window-size=1280,940"],
                )
                try:
                    page = context.pages[0] if context.pages else await context.new_page()
                    save_confirmed = False
                    captcha_seen = False

                    async def on_resp(resp: Any) -> None:
                        nonlocal save_confirmed, captcha_seen
                        u = resp.url or ""
                        if "captcha/get" in u or "verify_center" in u:
                            captcha_seen = True
                        if resp.request.method == "POST" and ("/update/profile" in u or "/update_profile" in u):
                            try:
                                body = await resp.json()
                            except Exception:
                                body = None
                            if isinstance(body, dict) and body.get("status_code") == 0:
                                save_confirmed = True

                    page.on("response", on_resp)

                    ok_open, real_u, err_open = await tiktok_profile_ops._open_edit_profile_modal(page, uname)
                    if not ok_open:
                        _log(f"[{idx}/{total}] OPEN_FAIL #{cid} @{uname}: {err_open}")
                        return "open_failed"

                    before_asset = avatar_asset_path(await page.content())
                    save_btn = page.locator(
                        '[data-e2e="edit-profile-save"], button:has-text("Save"), button:has-text("Speichern"), '
                        'button:has-text("저장"), button:has-text("保存"), button:has-text("Lưu")'
                    ).first

                    warns: list[str] = []
                    ok_av, err_av = await tiktok_profile_ops._apply_avatar_in_modal(page, png_bytes, save_btn, warns)
                    if not ok_av:
                        _log(f"[{idx}/{total}] UPLOAD_FAIL #{cid} @{uname}: {err_av}")
                        return "upload_failed"

                    for _ in range(12):
                        if not await save_btn.is_disabled():
                            break
                        await page.wait_for_timeout(500)

                    if not await save_btn.is_disabled():
                        await tiktok_profile_ops._remove_cookie_banner(page)
                        try:
                            await save_btn.click(timeout=6000)
                        except Exception:
                            await page.evaluate('() => { const b = document.querySelector("[data-e2e=\\"edit-profile-save\\"]"); if (b) b.click(); }')

                    await page.wait_for_timeout(2500)
                    hud_msg = f"[{idx}/{total}] #{cid} @{real_u} ({ch['country']} {ch['yt_label']}) — Kéo CAPTCHA trên VNC (nếu có); xong tự chuyển kênh. Đóng tab để bỏ qua."
                    await _inject_hud(page, hud_msg)
                    _log(f"[{idx}/{total}] WAITING_HUMAN #{cid} @{real_u} (captcha_seen={captcha_seen}, timeout={wait_timeout}s)...")

                    deadline = time.time() + wait_timeout if wait_timeout > 0 else float("inf")
                    while time.time() < deadline and not _STOP:
                        if page.is_closed():
                            _log(f"[{idx}/{total}] USER_CLOSED_TAB #{cid} @{real_u} -> skip")
                            return "user_skipped"

                        if save_confirmed:
                            await page.wait_for_timeout(2000)
                            mark_db_synced(cid, ch["yt_avatar_url"], "vnc_human_confirmed")
                            _log(f"[{idx}/{total}] DONE #{cid} @{real_u} (API status_code=0)")
                            return "done"

                        # Read-only check if Edit Profile modal closed (user solved CAPTCHA and TikTok saved).
                        try:
                            modal_open = await page.evaluate('() => !!document.querySelector("[data-e2e=\\"edit-profile-popup\\"]")')
                        except Exception:
                            modal_open = True

                        if not modal_open:
                            await page.wait_for_timeout(2000)
                            try:
                                after_asset = avatar_asset_path(await page.content())
                            except Exception:
                                after_asset = ""
                            if after_asset and after_asset != before_asset:
                                mark_db_synced(cid, ch["yt_avatar_url"], "vnc_human_asset_changed")
                                _log(f"[{idx}/{total}] DONE #{cid} @{real_u} (asset changed: {after_asset[-36:]})")
                                return "done"
                            m2, d2 = check_live_dhash(real_u or uname, png_path)
                            if m2:
                                mark_db_synced(cid, ch["yt_avatar_url"], f"vnc_human_dhash_{d2}")
                                _log(f"[{idx}/{total}] DONE #{cid} @{real_u} (public dHash={d2}/64)")
                                return "done"

                        await asyncio.sleep(2)

                    _log(f"[{idx}/{total}] TIMEOUT #{cid} @{real_u} after {wait_timeout}s -> closing cleanly")
                    result_status = "timeout"
                finally:
                    try:
                        await profile_session.write_back(cid, context)
                    except Exception:
                        pass
                    try:
                        await context.close()
                    except Exception:
                        pass
    except profile_session.ProfileBusy as exc:
        _log(f"[{idx}/{total}] BUSY #{cid} @{uname}: {exc}")
        return "busy"
    finally:
        if started_local_tunnel:
            try:
                vpn_manager.stop_wireguard_proxy(cid)
            except Exception:
                pass
    return result_status


def _self_check() -> int:
    u1 = "https://p16-common-sign.tiktokcdn-eu.com/musically-maliva-obj/1594805258216454~tplv-tiktokx.jpeg?x=1"
    u2 = "https://p19-common-sign.tiktokcdn-eu.com/musically-maliva-obj/1594805258216454~tplv-tiktokx.jpeg?x=2"
    u3 = "https://p16-common-sign.tiktokcdn-eu.com/tos-useast2a-avt-0068-euttp/884b35ea~tplv-tiktokx.jpeg"
    assert avatar_asset_path(u1) == avatar_asset_path(u2) == "musically-maliva-obj/1594805258216454"
    assert avatar_asset_path(u1) != avatar_asset_path(u3)
    assert hamming_hex("e4f0eacadb9ae4e0", "e4f0eacadb9ae4e0") == 0
    assert hamming_hex("e4f0eacadb9ae4e0", "e4f0eacadb9ae4ef") == 4
    print("self-check OK")
    return 0


def _acquire_pid() -> bool:
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    if PID_FILE.is_file():
        try:
            old = int(PID_FILE.read_text().strip())
            os.kill(old, 0)
            _log(f"vnc_avatar_helper already running (PID {old}).")
            return False
        except (ValueError, ProcessLookupError, PermissionError):
            pass
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    return True


async def _run_all(args: argparse.Namespace) -> int:
    only_ids = {int(x) for x in args.ids.split(",") if x.strip().isdigit()} if args.ids else None
    targets = load_pending_targets(only_story=args.only_story, only_ids=only_ids)
    _log(f"VNC Avatar Helper started: {len(targets)} pending channels (only_story={args.only_story}, wait_timeout={args.wait_timeout}s)")
    done = skipped = 0
    for idx, ch in enumerate(targets, 1):
        if _STOP:
            break
        st = await process_one_channel(ch, idx, len(targets), args.wait_timeout)
        if st in ("done", "already_matched"):
            done += 1
        else:
            skipped += 1
        if st == "timeout" and args.stop_on_timeout:
            _log("Stopping after idle timeout so no VPN slots stay occupied while unattended.")
            break
    _log(f"VNC Avatar Helper finished: done={done}, skipped={skipped}, stopped={_STOP}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Human-in-the-loop VNC TikTok avatar updater")
    parser.add_argument("--self-check", action="store_true")
    parser.add_argument("--only-story", action="store_true", help="Only process the 63 STORY_* channels")
    parser.add_argument("--ids", default="", help="Comma-separated channel IDs")
    parser.add_argument("--wait-timeout", type=int, default=600, help="Seconds to wait per channel for manual CAPTCHA (0=unlimited)")
    parser.add_argument("--stop-on-timeout", action="store_true", help="Exit cleanly if a channel hits idle timeout")
    args = parser.parse_args()

    if args.self_check:
        return _self_check()
    if not os.environ.get("DISPLAY"):
        os.environ["DISPLAY"] = ":1"
    if not _acquire_pid():
        return 1

    signal.signal(signal.SIGTERM, _handle_sig)
    signal.signal(signal.SIGINT, _handle_sig)
    try:
        return asyncio.run(_run_all(args))
    finally:
        try:
            if PID_FILE.is_file() and PID_FILE.read_text().strip() == str(os.getpid()):
                PID_FILE.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
