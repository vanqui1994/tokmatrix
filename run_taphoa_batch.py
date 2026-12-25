import json
import shutil
import subprocess
import time
import urllib.request
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from bkt_web import source_remake

UPLOAD_DIR = Path("/opt/tokmatrix/bkt_web/storage/remake_uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def prepare_one_item(it: dict) -> str:
    vid_id = str(it.get('id') or "").strip()
    if not vid_id:
        return ""
    desc = str(it.get("desc") or f"taphoaamduong_{vid_id}").strip()
    url = f"https://www.tiktok.com/@taphoaamduong/photo/{vid_id}"

    existing = [j for j in source_remake.list_jobs() if vid_id in (j.get("source_url") or "") or vid_id in (j.get("source") or "")]
    slides_dir = UPLOAD_DIR / f"tt_{vid_id}_slides"
    slides_dir.mkdir(parents=True, exist_ok=True)
    imgs = ((it.get("imagePost") or {}).get("images")) or []
    for idx, im in enumerate(imgs, start=1):
        sp = slides_dir / f"slide_{idx:02d}.jpg"
        if not sp.is_file() or sp.stat().st_size < 1000:
            urls = ((im.get("imageURL") or {}).get("urlList")) or []
            if urls:
                req = urllib.request.Request(urls[0], headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.tiktok.com/"})
                sp.write_bytes(urllib.request.urlopen(req, timeout=45).read())

    bgm_url = (it.get("music") or {}).get("playUrl")
    bgm_path = slides_dir / "bgm.mp3"
    if bgm_url and (not bgm_path.is_file() or bgm_path.stat().st_size < 1000):
        try:
            req_b = urllib.request.Request(bgm_url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.tiktok.com/"})
            bgm_path.write_bytes(urllib.request.urlopen(req_b, timeout=45).read())
        except Exception:
            pass

    dest_mp4 = UPLOAD_DIR / f"tt_{vid_id}.mp4"
    first_slide = slides_dir / "slide_01.jpg"
    if first_slide.is_file() and (not dest_mp4.is_file() or dest_mp4.stat().st_size < 5000):
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", "3", "-i", str(first_slide),
                "-vf", "scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(dest_mp4),
            ],
            check=False,
        )

    if existing:
        job = existing[0]
        jid = job["id"]
    else:
        job = source_remake.create(str(dest_mp4), "folklore_legends_01", title=desc[:90], source_url=url)
        jid = job["id"]

    if vid_id == "7692459749933108487" and Path("/tmp/taphoaamduong_7692459749933108487_en.mp4").is_file():
        work = source_remake._dir(jid)
        out_dir = work / "vector"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_mp4 = out_dir / f"curio-folklore_legends_01-{jid}.mp4"
        shutil.copy2("/tmp/taphoaamduong_7692459749933108487_en.mp4", out_mp4)
        job = source_remake.load(jid)
        job.update(
            status="done",
            step="",
            error="",
            title="Unveiling Forgotten Farewell Rituals of the Ancients",
            output=str(out_mp4),
            finished=int(time.time()),
        )
        source_remake.save(job)
    return jid


def run_job(jid: str) -> str:
    j = source_remake.load(jid)
    if j.get("status") == "done" and j.get("output") and Path(j["output"]).is_file():
        return f"{jid}: already done"
    source_remake.process(jid)
    j2 = source_remake.load(jid)
    return f"{jid}: {j2.get('status')} ({j2.get('title')})"


def main():
    data = json.loads(Path("/tmp/taphoaamduong_items.json").read_text(encoding="utf-8"))
    items = data.get("items") or []
    print(f"[taphoa-batch] Preparing {len(items)} items...", flush=True)
    jids = []
    for idx, it in enumerate(items, start=1):
        try:
            jid = prepare_one_item(it)
            if jid:
                jids.append(jid)
                print(f"[taphoa-batch] Prepared {idx}/{len(items)}: {jid} ({it.get('id')})", flush=True)
        except Exception as e:
            print(f"[taphoa-batch] Error preparing {it.get('id')}: {e}", flush=True)

    todo = [jid for jid in jids if source_remake.load(jid).get("status") != "done"]
    print(f"[taphoa-batch] Processing {len(todo)} remaining jobs with 3 workers...", flush=True)
    with ProcessPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(run_job, jid): jid for jid in todo}
        for fut in as_completed(futs):
            print("[taphoa-batch]", fut.result(), flush=True)


if __name__ == "__main__":
    main()
