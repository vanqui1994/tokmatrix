#!/usr/bin/env python3
"""Batch runner trên VPS để tải, đăng ký và render toàn bộ 34 video kênh @khuatmatkytruyen sang tiếng Anh (2D Dark-Folklore Remake)."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from bkt_web import source_remake

ITEMS_PATH = Path("/tmp/khuatmatkytruyen_items.json")
UPLOADS_DIR = Path("/opt/tokmatrix/bkt_web/storage/remake_uploads")
PREVIEWS_DIR = Path("/opt/tokmatrix/bkt_web/static/remake_Previews")


def cleanup_legacy_dirs() -> None:
    if not source_remake.BASE.exists():
        return
    for d in source_remake.BASE.glob("khuatmat_*"):
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)


def ensure_registered(items: list[dict]) -> list[tuple[str, dict]]:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)
    cleanup_legacy_dirs()

    jobs = source_remake.list_jobs()
    by_url = {str(j.get("source_url") or ""): j for j in jobs if j.get("id")}
    registered: list[tuple[str, dict]] = []
    now = int(time.time())

    for idx, it in enumerate(items, 1):
        vid = str(it.get("id") or "").strip()
        if not vid:
            continue
        url = f"https://www.tiktok.com/@khuatmatkytruyen/video/{vid}"
        desc = str(it.get("desc") or "").strip() or f"Khuất Mặt Kỳ Truyện #{vid}"
        mp4_path = UPLOADS_DIR / f"tt_{vid}.mp4"

        existing = by_url.get(url)
        if existing and existing.get("id"):
            registered.append((existing["id"], it))
            continue

        jid = f"km{vid[-8:]}"
        job = {
            "id": jid,
            "source": str(mp4_path),
            "source_url": url,
            "title": desc[:90],
            "source_title": desc[:90],
            "channel": "folklore_legends_01",
            "niche": "folklore_legends",
            "language": "en",
            "status": "queued",
            "created": now - idx,
            "step": "queued_for_remake",
            "error": "",
            "gaps": [],
            "lines": [],
            "output": "",
        }
        source_remake.save(job)
        registered.append((jid, it))
        print(f"[REGISTER] ({idx}/{len(items)}) {jid}: {desc[:60]}", flush=True)

    return registered


def download_video(url: str, dest: Path) -> bool:
    if dest.exists() and dest.stat().st_size > 100_000:
        return True
    for ytdlp_bin in ("/opt/tokmatrix/venv/bin/yt-dlp", "yt-dlp"):
        if shutil.which(ytdlp_bin) or Path(ytdlp_bin).exists():
            cmd = [
                ytdlp_bin,
                "--no-playlist",
                "--no-warnings",
                "-f",
                "mp4/best",
                "-o",
                str(dest),
                url,
            ]
            subprocess.run(cmd, capture_output=True, text=True, timeout=240)
            if dest.exists() and dest.stat().st_size > 100_000:
                return True
    return dest.exists() and dest.stat().st_size > 100_000


def run_one(args: tuple[int, int, str, dict]) -> str:
    idx, total, jid, it = args
    vid = str(it.get("id") or "").strip()
    url = f"https://www.tiktok.com/@khuatmatkytruyen/video/{vid}"
    mp4_path = UPLOADS_DIR / f"tt_{vid}.mp4"

    job = source_remake.load(jid)
    if job.get("status") == "done" and job.get("output") and Path(job["output"]).is_file():
        return f"[SKIP] ({idx}/{total}) {jid} already done"

    job["status"] = "transcribing"
    job["step"] = "downloading_source"
    source_remake.save(job)

    if not download_video(url, mp4_path):
        job["status"] = "error"
        job["error"] = f"Download failed for {url}"
        source_remake.save(job)
        return f"[ERR] ({idx}/{total}) {jid}: download failed"

    source_remake.process(jid)
    j2 = source_remake.load(jid)
    if j2.get("status") == "done" and j2.get("output") and Path(j2["output"]).is_file():
        preview_dst = PREVIEWS_DIR / f"khuatmatkytruyen_{vid}_en.mp4"
        shutil.copy2(j2["output"], preview_dst)
    return f"[{j2.get('status', '').upper()}] ({idx}/{total}) {jid} -> {j2.get('title')}"


def main() -> None:
    raw = json.loads(ITEMS_PATH.read_text(encoding="utf-8"))
    items = raw["items"] if isinstance(raw, dict) else raw
    print(f"=== Bắt đầu batch @khuatmatkytruyen ({len(items)} videos) ===", flush=True)
    registered = ensure_registered(items)
    total = len(registered)
    tasks = [(idx, total, jid, it) for idx, (jid, it) in enumerate(registered, 1)]

    with ProcessPoolExecutor(max_workers=2) as ex:
        futs = {ex.submit(run_one, t): t[2] for t in tasks}
        for fut in as_completed(futs):
            try:
                print(fut.result(), flush=True)
            except Exception as exc:
                print(f"[ERR] {futs[fut]}: {exc}", flush=True)


if __name__ == "__main__":
    main()
