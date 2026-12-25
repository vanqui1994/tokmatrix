"""Immediate 1-video-per-channel Luma HDR (k=4.6) Xeon QSV render + instant upload for all 59 newly pivoted 5-genre channels, plus immediate Wave-0 publish for #233/#226/#238 (@amishopus)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/opt/tokmatrix")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bkt_web import luma_hdr, multi_downloader, xeon_render  # noqa: E402

DB_PATH = ROOT / "bkt_web" / "bkt_channels.db"
PLAN_PATH = ROOT / "bkt_web" / "storage" / "weak61_new_topics_plan.json"
STATE_PATH = ROOT / "bkt_web" / "storage" / "genre5_now_state.json"
LOCK = threading.Lock()
VPS_FALLBACK_SEM = threading.Semaphore(1)  # Never run >1 local libx264 encode on VPS at once


def _log(msg: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def _db_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=60.0)
    conn.execute("PRAGMA busy_timeout=60000")
    return conn


def _publish_amishop_wave0() -> None:
    """Publish Wave-0 already-rendered @amishopus tasks (#18586 ch233, #18585 ch226, #18587 ch238) via /api/upload/publish-now."""
    for tid in (18586, 18585, 18587):
        with _db_connect() as conn:
            row = conn.execute(
                "SELECT id, channel_id, video_path, caption, hashtags, status FROM upload_tasks WHERE id=?",
                (tid,),
            ).fetchone()
        if not row:
            continue
        _tid, cid, vpath, cap, tags, st = row
        if str(st or "").upper() in ("SUCCESS", "UPLOADING", "NEEDS_CHECK"):
            _log(f"[AMISHOP-NOW] task #{tid} ch#{cid} already {st}")
            continue
        if not vpath or not Path(vpath).is_file():
            _log(f"[AMISHOP-NOW] task #{tid} ch#{cid} missing file {vpath}")
            continue
        payload = json.dumps({
            "channel_id": int(cid),
            "task_id": int(tid),
            "video_path": str(vpath),
            "caption": str(cap or ""),
            "hashtags": str(tags or ""),
            "ai_generated": False,
        }).encode("utf-8")
        # Wait if UPLOAD_LOCK is busy (HTTP 409)
        for attempt in range(30):
            req = urllib.request.Request(
                "http://127.0.0.1:8080/api/upload/publish-now",
                data=payload,
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    _log(f"[AMISHOP-NOW] Triggered publish-now task #{tid} ch#{cid}: HTTP {resp.status}")
                break
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="replace")[:160]
                if e.code == 409:
                    time.sleep(10)
                    continue
                _log(f"[AMISHOP-NOW] Error task #{tid} ch#{cid}: HTTP {e.code} {body}")
                break
            except Exception as e:
                _log(f"[AMISHOP-NOW] Error task #{tid} ch#{cid}: {e}")
                time.sleep(10)
        # Wait for this manual publish-now run to finish releasing UPLOAD_LOCK before next channel
        for _ in range(45):
            time.sleep(6)
            with _db_connect() as conn:
                st_now = conn.execute("SELECT status FROM upload_tasks WHERE id=?", (tid,)).fetchone()
            if st_now and str(st_now[0] or "").upper() != "UPLOADING":
                _log(f"[AMISHOP-NOW] task #{tid} ch#{cid} finished -> {st_now[0]}")
                time.sleep(6)  # Yield UPLOAD_LOCK briefly so scheduler picks up tg:genre5_now tasks
                break


def _pick_first_short(yt_url: str, cid: int) -> tuple[str, str, str]:
    """Return (video_id, url, clean_title) for the newest unused Short on yt_url."""
    out = subprocess.check_output(
        ["/opt/tokmatrix/venv/bin/yt-dlp", "--flat-playlist", "--dump-json", "--no-warnings", "--playlist-end", "8", yt_url],
        stderr=subprocess.DEVNULL, timeout=30,
    ).decode("utf-8", errors="replace")
    with _db_connect() as conn:
        used_ids = {str(r[0]) for r in conn.execute("SELECT source_video_id FROM used_video_ledger WHERE source_video_id != ''")}
    for line in out.splitlines():
        if not line.startswith("{"):
            continue
        d = json.loads(line)
        if d.get("live_status") in ("is_upcoming", "is_live"):
            continue
        vid = str(d.get("id") or "").strip()
        if not vid or vid in used_ids:
            continue
        u = str(d.get("url") or f"https://www.youtube.com/shorts/{vid}")
        if not u.startswith("http"):
            u = f"https://www.youtube.com/shorts/{vid}"
        raw_t = str(d.get("title") or "").strip()
        clean_t = re.sub(r"\s+", " ", re.sub(r"#\S+", "", raw_t)).strip() or raw_t or "Watch until the end"
        return vid, u, clean_t[:140]
    raise RuntimeError(f"No unused Shorts found at {yt_url}")


def _process_genre5_channel(item: dict, state: dict) -> None:
    cid = int(item["channel_id"])
    cc = str(item["country"]).upper()
    if cid in (330, 19):
        return  # #330 already posted SUCCESS at 10:52; #19 is manually paused
    if state.get(str(cid), {}).get("status") == "DONE":
        return

    slug = re.sub(r"[^A-Za-z0-9_]+", "_", item["handle"].lstrip("@"))[:28]
    t0 = time.time()
    try:
        vid, url, title = _pick_first_short(item["yt_url"], cid)
        out_dir = ROOT / "bkt_web" / "uploads" / f"{cc}_ch{cid}_{slug}"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_p = out_dir / f"ch{cid}_{slug}_{vid}.mp4"
        k = float(item.get("luma_hdr_k") or 4.6)

        via = ""
        for attempt in range(1, 3):
            got = xeon_render.remote_render(
                url, item["topic_group"], cc, title,
                seed=cid * 1000 + 1, min_total=0.0,
                out_path=out_p, channel_id=cid, transform=False,
                style="luma_hdr", luma_hdr_k=k,
            )
            if got and out_p.is_file() and out_p.stat().st_size > 50_000:
                via = f"xeon_qsv(try={attempt})"
                break
            time.sleep(5)
        if not via:
            with VPS_FALLBACK_SEM:
                with tempfile.TemporaryDirectory(prefix="g5_fb_") as td:
                    dl = multi_downloader.download_video_engine(url, "youtube", Path(td) / "src", prefer_engine="yt-dlp", country=cc)
                    luma_hdr.apply(dl["path"], out_p, k=k, timeout_s=600)
            via = "vps_fallback"

        out_p.with_name(f"{out_p.name}.antidup_v2").touch()
        h = hashlib.sha1()
        with out_p.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        file_sha1 = h.hexdigest()
        cap = f"{title} — {item['cta_follow_hook']}" if item.get("cta_follow_hook") else title
        tags = str(item.get("default_hashtags") or "#fyp #viral")
        now = int(time.time())
        tid = 0
        for db_try in range(6):
            try:
                with _db_connect() as conn, conn:
                    cur = conn.execute(
                        "INSERT INTO upload_tasks (channel_id, video_path, caption, hashtags, schedule_time, status, ai_generated, created_at, run_id) "
                        "VALUES (?, ?, ?, ?, ?, 'PENDING', 0, ?, 'tg:genre5_now')",
                        (cid, str(out_p), cap[:220], tags, now, now),
                    )
                    tid = int(cur.lastrowid)
                break
            except sqlite3.OperationalError:
                time.sleep(2 * (db_try + 1))

        sz_mb = out_p.stat().st_size / (1024 * 1024)
        with LOCK:
            state[str(cid)] = {
                "status": "DONE",
                "task_id": tid,
                "video_id": vid,
                "sha1": file_sha1,
                "title": title,
                "video_path": str(out_p),
                "via": via,
                "size_mb": round(sz_mb, 1),
                "ledger_recorded": False,
            }
            STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
        _log(f"OK ch#{cid:3d} [{cc}] {item['topic_group']:10s} {item['handle']:24s} -> task #{tid} ({sz_mb:.1f}MB via {via} in {time.time()-t0:.1f}s)")
    except Exception as exc:  # noqa: BLE001
        with LOCK:
            state[str(cid)] = {"status": "FAILED", "error": str(exc)[:220]}
            STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
        _log(f"FAIL ch#{cid:3d} [{cc}] {item['handle']}: {str(exc)[:180]}")


def main() -> None:
    plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
    state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.is_file() else {}
    # Order so the very first 5 channels cover all 5 genres (UFC, 3D Chess, Robot Fight, Court, Cops)!
    by_g = {}
    for x in plan:
        g = x["topic_group"].split("_")[0]
        by_g.setdefault(g, []).append(x)
    ordered = []
    # Put newly swapped topics first, then round-robin all remaining groups so no group can ever starve
    priority = ["PRESS", "HOOF", "WILDLIFE", "MACHINES", "LUXURY", "UFC", "ROBOT", "COURT", "COPS"]
    groups = [g for g in priority if g in by_g] + [g for g in by_g if g not in priority]
    while any(by_g.values()):
        for g in groups:
            if by_g.get(g):
                ordered.append(by_g[g].pop(0))

    _log(f"Starting genre5_now_worker: {len(ordered)} channels (max_workers=2)")
    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(_process_genre5_channel, item, state) for item in ordered]
        for f in as_completed(futs):
            f.result()

    # Sync all SUCCESS tg:genre5_now uploads into used_video_ledger so daytime auto-feed never re-picks the same Short.
    _sync_published_ledger(state)
    done = sum(1 for v in state.values() if v.get("status") == "DONE")
    fail = sum(1 for v in state.values() if v.get("status") == "FAILED")
    _log(f"genre5_now_worker complete: DONE={done} FAILED={fail}")


def _sync_published_ledger(state: dict, max_wait_s: int = 1800) -> None:
    deadline = time.time() + max_wait_s
    while True:
        pending_ids = [
            (cid_s, info)
            for cid_s, info in state.items()
            if info.get("status") == "DONE" and info.get("task_id") and not info.get("ledger_recorded")
        ]
        if not pending_ids:
            return
        still_running = 0
        try:
            with _db_connect() as conn, conn:
                for cid_s, info in pending_ids:
                    row = conn.execute(
                        "SELECT status, published_video_id, result_url FROM upload_tasks WHERE id=?",
                        (int(info["task_id"]),),
                    ).fetchone()
                    if not row:
                        continue
                    st = str(row[0] or "").upper()
                    if st == "SUCCESS":
                        pub_id = str(row[1] or "").strip()
                        if not pub_id and row[2] and "/video/" in str(row[2]):
                            pub_id = str(row[2]).rstrip("/").split("/video/")[-1].split("?")[0]
                        norm = re.sub(r"\s+", " ", str(info.get("title") or "").strip().lower())
                        exists = conn.execute(
                            "SELECT 1 FROM used_video_ledger WHERE source_video_id=? AND channel_id=? LIMIT 1",
                            (str(info.get("video_id") or ""), int(cid_s)),
                        ).fetchone()
                        if not exists:
                            conn.execute(
                                "INSERT INTO used_video_ledger (source_video_id, file_sha1, normalized_title, channel_id, video_path, status, published_video_id, created_at) "
                                "VALUES (?, ?, ?, ?, ?, 'PUBLISHED', ?, ?)",
                                (
                                    str(info.get("video_id") or ""),
                                    str(info.get("sha1") or ""),
                                    norm[:160],
                                    int(cid_s),
                                    str(info.get("video_path") or ""),
                                    pub_id,
                                    int(time.time()),
                                ),
                            )
                        info["ledger_recorded"] = True
                    elif st in ("PENDING", "QUEUED", "UPLOADING", "NEEDS_CHECK"):
                        still_running += 1
                    else:
                        info["ledger_recorded"] = True  # terminal error; don't mark published
            STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
        except sqlite3.OperationalError:
            still_running = max(still_running, 1)
        if still_running == 0 or time.time() >= deadline:
            return
        time.sleep(20)


if __name__ == "__main__":
    main()
