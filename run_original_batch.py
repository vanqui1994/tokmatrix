#!/usr/bin/env python3
"""Batch runner trên VPS để tự động nghiên cứu và sản xuất bộ 30 video > 60s (75s–165s) kênh @original_folklore."""
from __future__ import annotations

import shutil
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from bkt_web import folklore_original, source_remake

PREVIEWS_DIR = Path("/opt/tokmatrix/bkt_web/static/remake_Previews")


def ensure_registered() -> list[tuple[str, dict]]:
    PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)
    jobs = source_remake.list_jobs()
    by_url = {str(j.get("source_url") or ""): j for j in jobs if j.get("id")}
    registered: list[tuple[str, dict]] = []
    now = int(time.time()) + 1000  # Đảm bảo original_folklore đứng đầu danh sách kênh trên #/remake

    topics = folklore_original.ORIGINAL_TOPICS
    for idx, tp in enumerate(topics, 1):
        tid = tp["id"]
        url = f"https://www.tiktok.com/@original_folklore/video/{tid}"
        jid = f"of{tid}"
        existing = by_url.get(url)
        if existing and existing.get("id"):
            jid = existing["id"]
        else:
            job = {
                "id": jid,
                "topic_id": tid,
                "source": f"/opt/tokmatrix/bkt_web/storage/remake_uploads/{tid}.mp4",
                "source_url": url,
                "title": tp["title_en"][:90],
                "source_title": tp["title_vi"][:90],
                "channel": "folklore_legends_01",
                "niche": "folklore_legends",
                "language": "en",
                "status": "queued",
                "created": now - idx,
                "step": "queued_original_folklore_60s",
                "error": "",
                "gaps": [],
                "lines": [],
                "output": "",
            }
            source_remake.save(job)
            print(f"[REGISTER-ORIG] ({idx}/{len(topics)}) {jid}: {tp['title_en'][:65]}", flush=True)

        # Nếu đã có bản pre-rendered mẫu của orig001 thì gắn trạng thái done ngay
        pre_mp4 = Path(f"/tmp/original_folklore_{tid}_en.mp4")
        if pre_mp4.is_file() and pre_mp4.stat().st_size > 100_000:
            work = source_remake._dir(jid)
            out_dir = work / "vector"
            out_dir.mkdir(parents=True, exist_ok=True)
            out_mp4 = out_dir / f"orig-folklore_legends_01-{jid}.mp4"
            shutil.copy2(pre_mp4, out_mp4)
            shutil.copy2(pre_mp4, PREVIEWS_DIR / pre_mp4.name)
            j_cur = source_remake.load(jid)
            j_cur.update(
                status="done",
                step="",
                error="",
                output=str(out_mp4),
                duration=165.7,
                finished=int(time.time()),
            )
            source_remake.save(j_cur)

        registered.append((jid, tp))

    return registered


def run_one(args: tuple[int, int, str, dict]) -> str:
    idx, total, jid, tp = args
    tid = tp["id"]
    job = source_remake.load(jid)
    if job.get("status") == "done" and job.get("output") and Path(job["output"]).is_file():
        return f"[SKIP] ({idx}/{total}) {jid} already done"

    source_remake.process(jid)
    j2 = source_remake.load(jid)
    if j2.get("status") == "done" and j2.get("output") and Path(j2["output"]).is_file():
        preview_dst = PREVIEWS_DIR / f"original_folklore_{tid}_en.mp4"
        shutil.copy2(j2["output"], preview_dst)
    return f"[{j2.get('status', '').upper()}] ({idx}/{total}) {jid} ({j2.get('duration', 0)}s) -> {j2.get('title')}"


def main() -> None:
    registered = ensure_registered()
    total = len(registered)
    print(f"=== Bắt đầu batch @original_folklore (>60s, {total} chủ đề tự nghiên cứu) ===", flush=True)
    tasks = [(idx, total, jid, tp) for idx, (jid, tp) in enumerate(registered, 1)]

    with ProcessPoolExecutor(max_workers=2) as ex:
        futs = {ex.submit(run_one, t): t[2] for t in tasks}
        for fut in as_completed(futs):
            try:
                print(fut.result(), flush=True)
            except Exception as exc:
                print(f"[ERR] {futs[fut]}: {exc}", flush=True)


if __name__ == "__main__":
    main()
