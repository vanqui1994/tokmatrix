#!/usr/bin/env python3
"""Batch runner trên VPS để đăng ký và sản xuất 40 video > 60s cho 4 quốc gia: Anh (UK), Đức (DE), Hàn (KO), Nhật (JA)."""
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
    registered_by_country: dict[str, list[tuple[str, dict]]] = {"uk": [], "de": [], "ko": [], "ja": []}
    base_ts = int(time.time()) + 2000

    country_order = [("uk", 4000), ("de", 3000), ("ko", 2000), ("ja", 1000)]
    for c_code, offset in country_order:
        topics = folklore_original.COUNTRY_TOPICS.get(c_code) or []
        for idx, tp in enumerate(topics, 1):
            tid = tp["id"]
            lang = tp.get("lang") or c_code
            url = f"https://www.tiktok.com/@original_{c_code}/video/{tid}"
            jid = f"c{tid}"
            existing = by_url.get(url)
            if existing and existing.get("id"):
                jid = existing["id"]
                if existing.get("status") == "queued" and existing.get("title") != tp["title_en"][:90]:
                    existing["title"] = tp["title_en"][:90]
                    existing["source_title"] = tp["title_vi"][:90]
                    source_remake.save(existing)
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
                    "language": lang,
                    "status": "queued",
                    "created": base_ts + offset - idx,
                    "step": f"queued_{c_code}_60s",
                    "error": "",
                    "gaps": [],
                    "lines": [],
                    "output": "",
                }
                source_remake.save(job)
                print(f"[REGISTER-{c_code.upper()}] ({idx}/{len(topics)}) {jid}: {tp['title_en'][:60]}", flush=True)
            registered_by_country[c_code].append((jid, tp))

    # Đan xen thứ tự chạy: uk001 -> de001 -> ko001 -> ja001 -> uk002... (100x4 = 400 video) để cả 4 nước đều có video done sớm nhất
    interleaved: list[tuple[str, dict]] = []
    for i in range(100):
        for c_code in ("uk", "de", "ko", "ja"):
            lst = registered_by_country[c_code]
            if i < len(lst):
                interleaved.append(lst[i])
    return interleaved


def run_one(args: tuple[int, int, str, dict]) -> str:
    idx, total, jid, tp = args
    tid = tp["id"]
    lang = tp.get("lang") or "en"
    job = source_remake.load(jid)
    if job.get("status") == "done" and job.get("output") and Path(job["output"]).is_file():
        return f"[SKIP] ({idx}/{total}) {jid} already done"

    source_remake.process(jid)
    j2 = source_remake.load(jid)
    if j2.get("status") == "done" and j2.get("output") and Path(j2["output"]).is_file():
        preview_dst = PREVIEWS_DIR / f"original_{tid}_{lang}.mp4"
        shutil.copy2(j2["output"], preview_dst)
    return f"[{j2.get('status', '').upper()}] ({idx}/{total}) {jid} [{lang.upper()}] ({j2.get('duration', 0)}s) -> {j2.get('title')}"


def main() -> None:
    interleaved = ensure_registered()
    total = len(interleaved)
    print(f"=== Bắt đầu batch 4 Quốc Gia UK/DE/KO/JA ({total} chủ đề >60s) ===", flush=True)
    tasks = [(idx, total, jid, tp) for idx, (jid, tp) in enumerate(interleaved, 1)]

    with ProcessPoolExecutor(max_workers=2) as ex:
        futs = {ex.submit(run_one, t): t[2] for t in tasks}
        for fut in as_completed(futs):
            try:
                print(fut.result(), flush=True)
            except Exception as exc:
                print(f"[ERR] {futs[fut]}: {exc}", flush=True)


if __name__ == "__main__":
    main()
