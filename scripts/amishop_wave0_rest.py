import json, sqlite3, time, urllib.error, urllib.request

DB = "/opt/tokmatrix/bkt_web/bkt_channels.db"

def log(m):
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {m}", flush=True)

def get_task(tid):
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA busy_timeout=60000")
    row = conn.execute("SELECT channel_id, video_path, caption, hashtags, status, coalesce(result_url,'') FROM upload_tasks WHERE id=?", (tid,)).fetchone()
    conn.close()
    return row

for tid in (18585, 18587):
    row = get_task(tid)
    if not row or str(row[4]).upper() in ("SUCCESS", "UPLOADING", "NEEDS_CHECK"):
        log(f"Skip #{tid}: status={row[4] if row else None}")
        continue
    cid, vpath, cap, tags, _, _ = row
    payload = json.dumps({
        "channel_id": int(cid), "task_id": int(tid),
        "video_path": str(vpath), "caption": str(cap or ""),
        "hashtags": str(tags or ""), "ai_generated": False,
    }).encode("utf-8")
    triggered = False
    for attempt in range(60):
        req = urllib.request.Request(
            "http://127.0.0.1:8080/api/upload/publish-now",
            data=payload, method="POST", headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                log(f"Triggered publish-now #{tid} ch#{cid}: HTTP {resp.status}")
                triggered = True
            break
        except urllib.error.HTTPError as e:
            if e.code == 409:
                time.sleep(15)
                continue
            log(f"Error #{tid} ch#{cid}: HTTP {e.code} {e.read().decode(errors='replace')[:140]}")
            break
        except Exception as e:
            log(f"Error #{tid} ch#{cid}: {e}")
            time.sleep(15)
    if not triggered:
        continue
    # Wait for task status to leave UPLOADING (up to 15 min for 200-300MB bead video)
    for _ in range(150):
        time.sleep(6)
        r2 = get_task(tid)
        if r2 and str(r2[4]).upper() != "UPLOADING":
            log(f"Task #{tid} ch#{cid} -> {r2[4]} {r2[5]}")
            break
    # Wait 80s for 1-min verification + scheduler pickup of newly rendered tg:genre5_now tasks
    log(f"Waiting 80s for post-upload verify & scheduler slot pickup...")
    time.sleep(80)
log("Finished remaining @amishopus Wave-0 tasks.")
