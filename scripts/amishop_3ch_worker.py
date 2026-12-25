"""Resumable batch renderer + scheduler for the 3-channel @amishopus Luma HDR (k=4.8) split."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/opt/tokmatrix")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bkt_web import luma_hdr, multi_downloader, xeon_render  # noqa: E402

DB_PATH = ROOT / "bkt_web" / "bkt_channels.db"
PLAN_PATH = ROOT / "bkt_web" / "storage" / "amishop_3ch_plan.json"
LOCK = threading.Lock()


def _log(msg: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def _save_plan(plan: dict) -> None:
    tmp = PLAN_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(PLAN_PATH)


def _db_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=60.0)
    conn.execute("PRAGMA busy_timeout=60000")
    return conn


def _existing_task_id(video_path: str) -> int | None:
    for attempt in range(5):
        try:
            with _db_connect() as conn:
                row = conn.execute(
                    "SELECT id FROM upload_tasks WHERE video_path=? AND COALESCE(status,'') != 'CANCELLED' ORDER BY id DESC LIMIT 1",
                    (video_path,),
                ).fetchone()
            return int(row[0]) if row else None
        except sqlite3.OperationalError:
            time.sleep(2 * (attempt + 1))
    return None


def _insert_upload_task(job: dict) -> int:
    now = int(time.time())
    for attempt in range(6):
        try:
            with _db_connect() as conn, conn:
                cur = conn.execute(
                    "INSERT INTO upload_tasks (channel_id, video_path, caption, hashtags, schedule_time, status, ai_generated, created_at, run_id) "
                    "VALUES (?, ?, ?, ?, ?, 'PENDING', 0, ?, 'amishop_3ch_k48')",
                    (
                        int(job["channel_id"]),
                        str(job["output_path"]),
                        str(job["caption"]),
                        str(job["hashtags"]),
                        int(job["schedule_time"]),
                        now,
                    ),
                )
                return int(cur.lastrowid)
        except sqlite3.OperationalError:
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("database is locked after 6 retries")


def _wait_for_xeon() -> None:
    url = os.environ.get("TOKMATRIX_XEON_RENDER_URL", "http://127.0.0.1:18790").rstrip("/") + "/health"
    logged = False
    while True:
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                if r.status == 200:
                    if logged:
                        _log("Xeon back online -> resuming amishop_3ch_worker")
                    return
        except Exception:
            pass
        if not logged:
            _log("Xeon offline -> waiting cleanly (0% VPS CPU) for Xeon to return...")
            logged = True
        time.sleep(45)


def _render_one(job: dict) -> str:
    out_p = Path(job["output_path"])
    out_p.parent.mkdir(parents=True, exist_ok=True)
    if out_p.is_file() and out_p.stat().st_size > 100_000:
        out_p.with_name(f"{out_p.name}.antidup_v2").touch()
        return "cached"

    _wait_for_xeon()
    cid = int(job["channel_id"])
    url = str(job["url"])
    k = float(job.get("luma_hdr_k") or 4.8)
    max_s = float(job.get("max_duration_s") or 0.0)

    # Try Xeon QSV up to 3 times (handles transient TikTok 403); fallback to VPS local if Xeon asleep/unavailable
    for attempt in range(1, 4):
        got = xeon_render.remote_render(
            url, "BEAD_ASMR_GB", "GB", str(job["caption"]),
            seed=cid * 1000 + int(job["wave"]), min_total=0.0,
            out_path=out_p, channel_id=cid, transform=False,
            style="luma_hdr", luma_hdr_k=k, max_duration_s=max_s,
        )
        if got and out_p.is_file() and out_p.stat().st_size > 100_000:
            out_p.with_name(f"{out_p.name}.antidup_v2").touch()
            return f"xeon_qsv(try={attempt})"
        time.sleep(8 * attempt)

    # Wait for Xeon QSV rather than melting VPS CPU on 300-600s 1080p bead videos (already >2 days queued ahead).
    raise RuntimeError("xeon_offline_skip_vps_fallback")


def _process_job(plan: dict, job: dict) -> None:
    vid = job["video_id"]
    cid = job["channel_id"]
    ex_id = _existing_task_id(job["output_path"])
    if ex_id:
        with LOCK:
            job["status"] = "DONE"
            job["upload_task_id"] = ex_id
            _save_plan(plan)
        _log(f"SKIP ch#{cid} {vid} (already task #{ex_id})")
        return

    t0 = time.time()
    try:
        via = _render_one(job)
        tid = _insert_upload_task(job)
        sz_mb = Path(job["output_path"]).stat().st_size / (1024 * 1024)
        with LOCK:
            job["status"] = "DONE"
            job["upload_task_id"] = tid
            job["error"] = ""
            _save_plan(plan)
        _log(f"OK ch#{cid} wave={job['wave']:02d} {vid} ({job['duration']}s) -> task #{tid} ({sz_mb:.1f}MB via {via} in {time.time()-t0:.1f}s) sched={job['schedule_vn']} VN")
    except Exception as exc:  # noqa: BLE001
        with LOCK:
            job["status"] = "FAILED"
            job["error"] = str(exc)[:300]
            _save_plan(plan)
        _log(f"FAIL ch#{cid} wave={job['wave']:02d} {vid}: {str(exc)[:200]}")


def main() -> None:
    plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
    pending = [j for j in plan["jobs"] if j.get("status") != "DONE"]
    _log(f"Starting amishop_3ch_worker: {len(pending)}/{len(plan['jobs'])} pending, xeon={os.environ.get('TOKMATRIX_XEON_RENDER_URL')}")
    # Keep wave order: render wave 0 first so all 3 channels post right away, then waves 1..33 with 2 concurrent workers
    wave0 = [j for j in pending if j["wave"] == 0]
    rest = [j for j in pending if j["wave"] > 0]
    for group in (wave0, rest):
        if not group:
            continue
        with ThreadPoolExecutor(max_workers=1) as ex:
            futs = []
            for j in group:
                futs.append(ex.submit(_process_job, plan, j))
                time.sleep(2.5)
            for f in as_completed(futs):
                f.result()
    done = sum(1 for j in plan["jobs"] if j.get("status") == "DONE")
    fail = sum(1 for j in plan["jobs"] if j.get("status") == "FAILED")
    _log(f"Batch complete: DONE={done} FAILED={fail} / {len(plan['jobs'])}")


if __name__ == "__main__":
    main()
