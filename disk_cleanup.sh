#!/bin/bash
# Dọn đĩa VPS (cron mỗi 6h): MP4 nháp TikTok Studio trong profile Chrome, nguồn tải cũ, video đã đăng, ảnh debug.
cd /opt/tokmatrix/bkt_web || exit 1
before=$(df --output=avail -BG / | tail -1)

# 1) MP4 nháp TikTok Studio lưu trong IndexedDB — bỏ profile đang mở, chỉ xoá file cũ hơn 2h (tránh bài đang tải lên)
running=$(pgrep -af "user-data-dir" | grep -o "profiles/channel_[0-9]\+" | sort -u | sed "s#profiles/##")
for p in profiles/channel_*; do
  echo "$running" | grep -qx "$(basename "$p")" && continue
  d="$p/Default/IndexedDB/https_www.tiktok.com_0.indexeddb.blob"
  [ -d "$d" ] && find "$d" -type f -mmin +120 -delete
done

# 2) ảnh debug lúc đăng > 3 ngày
find storage/publish_debug -type f -mtime +3 -delete 2>/dev/null

# 3) nguồn tải > 2 ngày, video uploads > 3 ngày — trừ file bài QUEUED/PENDING/UPLOADING/NEEDS_CHECK còn dùng
python3 - <<'EOF'
import os, sqlite3, time
from pathlib import Path
c = sqlite3.connect("file:bkt_channels.db?mode=ro", uri=True)
keep = {os.path.realpath(r[0]) for r in c.execute(
    "SELECT video_path FROM upload_tasks WHERE status IN ('QUEUED','PENDING','UPLOADING','NEEDS_CHECK') AND video_path IS NOT NULL")}
now = time.time()
for root, days in (("storage/downloads", 2), ("uploads", 3)):
    for f in Path(root).rglob("*"):
        if f.is_file() and now - f.stat().st_mtime > days * 86400 and os.path.realpath(f) not in keep:
            f.unlink(missing_ok=True)
EOF

echo "$(date '+%F %T') trống $before -> $(df --output=avail -BG / | tail -1)"
