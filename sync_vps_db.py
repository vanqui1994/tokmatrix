#!/usr/bin/env python3
"""
Đồng bộ 2 chiều (Smart Merge) cơ sở dữ liệu `bkt_channels.db` giữa:
  [Máy Mac]  <--->  [VPS Trung tâm: 75.119.143.83 / vmi3600163.contaboserver.net]  <--->  [Máy Windows]

Chạy được trên cả Windows và macOS:
  python sync_vps_db.py
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

VPS_SSH_HOST = os.environ.get("TOKMATRIX_HOST", "tokmatrix")
VPS_IP_HOST = os.environ.get("TOKMATRIX_VPS_IP", "root@75.119.143.83")
VPS_WEB_URL = os.environ.get("TOKMATRIX_WEB_URL", "https://vmi3600163.contaboserver.net").rstrip("/")
SYNC_TOKEN = os.environ.get("TOKMATRIX_SYNC_TOKEN", "ssmatool-vps-sync-2026")
REMOTE_DB = "/opt/tokmatrix/bkt_web/bkt_channels.db"


def _local_db_paths() -> list[Path]:
    here = Path(__file__).resolve().parent
    cands = [here / "bkt_web" / "bkt_channels.db"]
    mac_mirror = Path("/Users/quinguyen/Code/SSMATool Tiktok/bkt_web/bkt_channels.db")
    mac_main = Path("/Users/quinguyen/Code/SSMATool/bkt_web/bkt_channels.db")
    for p in (mac_main, mac_mirror):
        if p.parent.exists() and p not in cands:
            cands.append(p)
    return [p for p in cands if p.exists()]


def merge_sqlite_dbs(dst_path: str | Path, src_path: str | Path) -> dict[str, int]:
    """Gộp thông minh dữ liệu từ `src_path` vào `dst_path` mà không làm mất kênh, cookie mới, view hay lịch sử."""
    stats = {
        "channels_added": 0,
        "channels_updated": 0,
        "videos_merged": 0,
        "ledger_merged": 0,
        "warmup_merged": 0,
        "staged_merged": 0,
    }
    conn = sqlite3.connect(str(dst_path), timeout=30)
    try:
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute(f"ATTACH DATABASE ? AS src", (str(src_path),))

        # 1. Đảm bảo các bảng cốt lõi tồn tại ở dst
        for tbl in ("used_video_ledger", "channel_warmup_runs", "channel_videos", "tiktok_staged_accounts", "cs_candidates", "gv_channels"):
            row_sql = conn.execute(
                "SELECT sql FROM src.sqlite_master WHERE type='table' AND name=?", (tbl,)
            ).fetchone()
            if row_sql and row_sql[0]:
                create_stmt = row_sql[0].replace(f"CREATE TABLE {tbl}", f"CREATE TABLE IF NOT EXISTS {tbl}", 1)
                create_stmt = create_stmt.replace(f'CREATE TABLE "{tbl}"', f'CREATE TABLE IF NOT EXISTS "{tbl}"', 1)
                try:
                    conn.execute(create_stmt)
                except Exception:
                    pass

        # 2. Hợp nhất bảng `channels`
        dst_cols = [r[1] for r in conn.execute("PRAGMA main.table_info(channels)").fetchall()]
        src_cols = [r[1] for r in conn.execute("PRAGMA src.table_info(channels)").fetchall()]
        common_cols = [c for c in dst_cols if c in src_cols]
        col_list = ", ".join(common_cols)

        # Thêm các kênh mới có ở src nhưng chưa có ở dst (theo id và không trùng username/cookie_hash)
        cur = conn.execute(
            f"""INSERT OR IGNORE INTO main.channels ({col_list})
                SELECT {col_list} FROM src.channels s
                WHERE NOT EXISTS (SELECT 1 FROM main.channels m WHERE m.id = s.id)
                  AND (COALESCE(s.username, '') = '' OR NOT EXISTS (
                      SELECT 1 FROM main.channels m WHERE lower(m.username) = lower(s.username) AND COALESCE(m.username, '') != ''
                  ))"""
        )
        stats["channels_added"] = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0

        # Cập nhật số liệu view/video/like/follower lớn nhất & cookie/status/raise_config/vpn mới hơn
        cur_u = conn.execute(
            """UPDATE main.channels
               SET video_count = MAX(COALESCE(main.channels.video_count, 0), COALESCE((SELECT s.video_count FROM src.channels s WHERE s.id = main.channels.id), 0)),
                   view_count = MAX(COALESCE(main.channels.view_count, 0), COALESCE((SELECT s.view_count FROM src.channels s WHERE s.id = main.channels.id), 0)),
                   like_count = MAX(COALESCE(main.channels.like_count, 0), COALESCE((SELECT s.like_count FROM src.channels s WHERE s.id = main.channels.id), 0)),
                   follower_count = MAX(COALESCE(main.channels.follower_count, 0), COALESCE((SELECT s.follower_count FROM src.channels s WHERE s.id = main.channels.id), 0)),
                   last_checked = MAX(COALESCE(main.channels.last_checked, 0), COALESCE((SELECT s.last_checked FROM src.channels s WHERE s.id = main.channels.id), 0)),
                   raise_config = CASE
                       WHEN COALESCE(main.channels.raise_config, '') = '' OR (
                           COALESCE((SELECT s.session_checked_at FROM src.channels s WHERE s.id = main.channels.id), 0) >= COALESCE(main.channels.session_checked_at, 0)
                           AND COALESCE((SELECT s.raise_config FROM src.channels s WHERE s.id = main.channels.id), '') != ''
                       )
                       THEN COALESCE((SELECT s.raise_config FROM src.channels s WHERE s.id = main.channels.id), main.channels.raise_config)
                       ELSE main.channels.raise_config
                   END,
                   vpn_config = CASE
                       WHEN COALESCE(main.channels.vpn_config, '') = '' AND COALESCE((SELECT s.vpn_config FROM src.channels s WHERE s.id = main.channels.id), '') != ''
                       THEN (SELECT s.vpn_config FROM src.channels s WHERE s.id = main.channels.id)
                       ELSE main.channels.vpn_config
                   END,
                   vpn_location = CASE
                       WHEN COALESCE(main.channels.vpn_location, '') = '' AND COALESCE((SELECT s.vpn_location FROM src.channels s WHERE s.id = main.channels.id), '') != ''
                       THEN (SELECT s.vpn_location FROM src.channels s WHERE s.id = main.channels.id)
                       ELSE main.channels.vpn_location
                   END,
                   status = CASE
                       WHEN UPPER(COALESCE((SELECT s.status FROM src.channels s WHERE s.id = main.channels.id), '')) = 'DIE'
                            AND LOWER(COALESCE((SELECT s.session_state FROM src.channels s WHERE s.id = main.channels.id), '')) IN ('not_exist', 'suspended')
                       THEN 'DIE'
                       ELSE main.channels.status
                   END,
                   cookie = CASE
                       WHEN COALESCE((SELECT s.cookie_injected_at FROM src.channels s WHERE s.id = main.channels.id), 0) > COALESCE(main.channels.cookie_injected_at, 0)
                            AND length(COALESCE((SELECT s.cookie FROM src.channels s WHERE s.id = main.channels.id), '')) > 50
                       THEN (SELECT s.cookie FROM src.channels s WHERE s.id = main.channels.id)
                       ELSE main.channels.cookie
                   END,
                   cookie_injected_at = MAX(COALESCE(main.channels.cookie_injected_at, 0), COALESCE((SELECT s.cookie_injected_at FROM src.channels s WHERE s.id = main.channels.id), 0)),
                   session_state = CASE
                       WHEN COALESCE((SELECT s.session_checked_at FROM src.channels s WHERE s.id = main.channels.id), 0) > COALESCE(main.channels.session_checked_at, 0)
                            AND COALESCE((SELECT s.session_state FROM src.channels s WHERE s.id = main.channels.id), '') != ''
                       THEN (SELECT s.session_state FROM src.channels s WHERE s.id = main.channels.id)
                       ELSE main.channels.session_state
                   END,
                   session_checked_at = MAX(COALESCE(main.channels.session_checked_at, 0), COALESCE((SELECT s.session_checked_at FROM src.channels s WHERE s.id = main.channels.id), 0))
               WHERE EXISTS (SELECT 1 FROM src.channels s WHERE s.id = main.channels.id)"""
        )
        stats["channels_updated"] = cur_u.rowcount if cur_u.rowcount and cur_u.rowcount > 0 else 0

        # 3. Hợp nhất `channel_videos`
        if conn.execute("SELECT 1 FROM src.sqlite_master WHERE type='table' AND name='channel_videos'").fetchone():
            v_dst = [r[1] for r in conn.execute("PRAGMA main.table_info(channel_videos)").fetchall() if r[1] != "id"]
            v_src = [r[1] for r in conn.execute("PRAGMA src.table_info(channel_videos)").fetchall() if r[1] != "id"]
            v_cols = [c for c in v_dst if c in v_src]
            if v_cols:
                v_list = ", ".join(v_cols)
                cur_v = conn.execute(
                    f"""INSERT INTO main.channel_videos ({v_list})
                        SELECT {v_list} FROM src.channel_videos WHERE true
                        ON CONFLICT(channel_id, video_id) DO UPDATE SET
                            view_count = MAX(COALESCE(main.channel_videos.view_count, 0), COALESCE(excluded.view_count, 0)),
                            like_count = MAX(COALESCE(main.channel_videos.like_count, 0), COALESCE(excluded.like_count, 0)),
                            comment_count = MAX(COALESCE(main.channel_videos.comment_count, 0), COALESCE(excluded.comment_count, 0)),
                            share_count = MAX(COALESCE(main.channel_videos.share_count, 0), COALESCE(excluded.share_count, 0))"""
                )
                stats["videos_merged"] = cur_v.rowcount if cur_v.rowcount and cur_v.rowcount > 0 else 0

        # 4. Hợp nhất `used_video_ledger` (Sổ cái chống trùng video giữa Win và Mac)
        if conn.execute("SELECT 1 FROM src.sqlite_master WHERE type='table' AND name='used_video_ledger'").fetchone():
            l_dst = [r[1] for r in conn.execute("PRAGMA main.table_info(used_video_ledger)").fetchall() if r[1] != "id"]
            l_src = [r[1] for r in conn.execute("PRAGMA src.table_info(used_video_ledger)").fetchall() if r[1] != "id"]
            l_cols = [c for c in l_dst if c in l_src]
            if l_cols:
                l_list = ", ".join(l_cols)
                s_list = ", ".join(f"s.{c}" for c in l_cols)
                cur_l = conn.execute(
                    f"""INSERT OR IGNORE INTO main.used_video_ledger ({l_list})
                        SELECT {s_list} FROM src.used_video_ledger s
                        WHERE NOT EXISTS (
                            SELECT 1 FROM main.used_video_ledger m
                            WHERE COALESCE(m.source_video_id, '') = COALESCE(s.source_video_id, '')
                              AND COALESCE(m.channel_id, 0) = COALESCE(s.channel_id, 0)
                              AND COALESCE(m.file_sha1, '') = COALESCE(s.file_sha1, '')
                        )"""
                )
                stats["ledger_merged"] = cur_l.rowcount if cur_l.rowcount and cur_l.rowcount > 0 else 0

        # 5. Hợp nhất `channel_warmup_runs` (Tiến độ nuôi kênh Đợt 1, Đợt 2...)
        if conn.execute("SELECT 1 FROM src.sqlite_master WHERE type='table' AND name='channel_warmup_runs'").fetchone():
            cur_w = conn.execute(
                """INSERT INTO main.channel_warmup_runs (channel_id, phase, started_at, finished_at, ok, msg, stats)
                   SELECT s.channel_id, s.phase, s.started_at, s.finished_at, s.ok, s.msg, s.stats
                   FROM src.channel_warmup_runs s
                   WHERE NOT EXISTS (
                       SELECT 1 FROM main.channel_warmup_runs m
                       WHERE m.channel_id = s.channel_id AND ABS(COALESCE(m.started_at, 0) - COALESCE(s.started_at, 0)) < 5
                   )"""
            )
            stats["warmup_merged"] = cur_w.rowcount if cur_w.rowcount and cur_w.rowcount > 0 else 0

        # 6. Hợp nhất `tiktok_staged_accounts`
        if conn.execute("SELECT 1 FROM src.sqlite_master WHERE type='table' AND name='tiktok_staged_accounts'").fetchone():
            st_dst = [r[1] for r in conn.execute("PRAGMA main.table_info(tiktok_staged_accounts)").fetchall() if r[1] != "id"]
            st_src = [r[1] for r in conn.execute("PRAGMA src.table_info(tiktok_staged_accounts)").fetchall() if r[1] != "id"]
            st_cols = [c for c in st_dst if c in st_src]
            if st_cols:
                st_list = ", ".join(st_cols)
                cur_st = conn.execute(
                    f"""INSERT INTO main.tiktok_staged_accounts ({st_list})
                        SELECT {st_list} FROM src.tiktok_staged_accounts s
                        WHERE COALESCE(s.username, '') != ''
                          AND NOT EXISTS (
                              SELECT 1 FROM main.tiktok_staged_accounts m
                              WHERE lower(m.username) = lower(s.username)
                          )"""
                )
                stats["staged_merged"] = cur_st.rowcount if cur_st.rowcount and cur_st.rowcount > 0 else 0

        conn.commit()
        conn.execute("DETACH DATABASE src")
    finally:
        conn.close()
    return stats


def sync_via_http(local_db: Path) -> bool:
    """Đồng bộ 2 chiều qua HTTPS API của VPS (dành cho máy Windows không cần cài SSH key)."""
    pull_url = f"{VPS_WEB_URL}/api/db-sync/pull"
    push_url = f"{VPS_WEB_URL}/api/db-sync/push"
    tmp_pull = Path(tempfile.gettempdir()) / "tokmatrix_vps_pull_http.db"
    try:
        req = urllib.request.Request(pull_url, headers={"X-TokMatrix-Sync-Token": SYNC_TOKEN})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
            if len(data) < 4096 or not data.startswith(b"SQLite format 3"):
                return False
            tmp_pull.write_bytes(data)

        st = merge_sqlite_dbs(local_db, tmp_pull)
        print(f"📥 [HTTP Pull & Merge] Đã gộp từ VPS về máy: {st}")

        # Snapshot sạch rồi đẩy ngược lên VPS để VPS tự merge
        tmp_push = Path(tempfile.gettempdir()) / "tokmatrix_local_push_http.db"
        with sqlite3.connect(str(local_db), timeout=30) as c_src, sqlite3.connect(str(tmp_push), timeout=30) as c_bak:
            c_src.backup(c_bak)
        push_req = urllib.request.Request(
            push_url,
            data=tmp_push.read_bytes(),
            method="POST",
            headers={
                "X-TokMatrix-Sync-Token": SYNC_TOKEN,
                "Content-Type": "application/octet-stream",
            },
        )
        with urllib.request.urlopen(push_req, timeout=45) as p_resp:
            print(f"☁️ [HTTP Push & Merge] Kết quả trên VPS: {p_resp.read().decode('utf-8', 'ignore')}")
        return True
    except Exception as e:
        print(f"ℹ️ [HTTP Sync] Chưa kết nối qua HTTPS ({e}), chuyển sang SSH...")
        return False
    finally:
        for f in (tmp_pull, Path(tempfile.gettempdir()) / "tokmatrix_local_push_http.db"):
            try:
                f.unlink(missing_ok=True)
            except Exception:
                pass


def sync_via_ssh(local_dbs: list[Path]) -> bool:
    """Đồng bộ 2 chiều qua SSH (`tokmatrix` hoặc `root@75.119.143.83`)."""
    primary_db = local_dbs[0]
    tmp_vps = Path(tempfile.gettempdir()) / "tokmatrix_vps_pull_ssh.db"
    tmp_clean = Path(tempfile.gettempdir()) / "tokmatrix_merged_clean.db"
    host = VPS_SSH_HOST
    for candidate in (VPS_SSH_HOST, VPS_IP_HOST):
        r = subprocess.run(
            ["ssh", "-o", "ConnectTimeout=6", candidate, f"sqlite3 {REMOTE_DB} \".timeout 15000\" \".backup '/tmp/vps_sync_snap.db'\""],
            capture_output=True,
            text=True,
        )
        if r.returncode == 0:
            host = candidate
            break
    else:
        return False

    subprocess.run(["scp", "-q", f"{host}:/tmp/vps_sync_snap.db", str(tmp_vps)], check=True)
    subprocess.run(["ssh", host, "rm -f /tmp/vps_sync_snap.db"], check=False)

    # 1. Gộp VPS -> Local DB
    st_vps = merge_sqlite_dbs(primary_db, tmp_vps)
    print(f"📥 [1/3] Đã gộp dữ liệu từ VPS ({host}) về Local DB: {st_vps}")

    # Nếu có nhiều bản DB local (Mac + Mac Mirror), gộp 2 chiều giữa các bản local
    for extra_db in local_dbs[1:]:
        merge_sqlite_dbs(primary_db, extra_db)
        merge_sqlite_dbs(extra_db, primary_db)

    # 2. Tạo bản backup sạch đã hợp nhất và đẩy ngược lên VPS
    tmp_clean.unlink(missing_ok=True)
    with sqlite3.connect(str(primary_db), timeout=30) as c_src, sqlite3.connect(str(tmp_clean), timeout=30) as c_bak:
        c_src.backup(c_bak)

    subprocess.run(["scp", "-q", str(tmp_clean), f"{host}:/tmp/mac_merged_incoming.db"], check=True)
    subprocess.run(
        [
            "ssh",
            host,
            f"cd /opt/tokmatrix && /opt/tokmatrix/venv/bin/python -c \"import sync_vps_db; sync_vps_db.merge_sqlite_dbs('{REMOTE_DB}', '/tmp/mac_merged_incoming.db')\" && "
            f"sqlite3 {REMOTE_DB} \".timeout 15000\" \"UPDATE channels SET profile_dir='/opt/tokmatrix/bkt_web/profiles/channel_' || id WHERE COALESCE(profile_dir,'') LIKE '/Users/%'; UPDATE channels SET session_state='OK' WHERE lower(COALESCE(session_state,''))='ok';\" && "
            f"rm -f /tmp/mac_merged_incoming.db && chown tokmatrix:tokmatrix {REMOTE_DB}* 2>/dev/null || true",
        ],
        check=True,
    )
    print(f"☁️ [2/3] Đã đồng bộ DB hợp nhất lên VPS ({host}:{REMOTE_DB}) thành công!")
    local_profiles = primary_db.parent / "profiles"
    if local_profiles.is_dir():
        subprocess.run(
            [
                "rsync", "-az", "--include=channel_*/", "--include=channel_*/profile_meta.json",
                "--include=channel_*/Local State", "--include=channel_*/Default/",
                "--include=channel_*/Default/Cookies", "--include=channel_*/Default/Preferences",
                "--exclude=*", f"{local_profiles}/", f"{host}:/opt/tokmatrix/bkt_web/profiles/",
            ],
            check=False,
        )
        subprocess.run(["ssh", host, "chown -R tokmatrix:tokmatrix /opt/tokmatrix/bkt_web/profiles 2>/dev/null || true"], check=False)
        print(f"🗂️ [3/3] Đã đồng bộ thư mục profiles (profile_meta.json & Cookies) lên VPS ({host}:/opt/tokmatrix/bkt_web/profiles/)!")
    tmp_vps.unlink(missing_ok=True)
    tmp_clean.unlink(missing_ok=True)
    return True


def main() -> int:
    dbs = _local_db_paths()
    if not dbs:
        print("❌ Không tìm thấy file bkt_web/bkt_channels.db tại thư mục hiện tại!")
        return 1
    try:
        ok_ssh = sync_via_ssh(dbs)
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"⚠️ SSH lỗi ({exc}) — chuyển sang HTTPS")
        ok_ssh = False
    if ok_ssh:
        print("✅ Hoàn tất đồng bộ DB & Profiles 2 chiều qua SSH VPS Hub!")
        return 0
    if sync_via_http(dbs[0]):
        for extra in dbs[1:]:
            merge_sqlite_dbs(extra, dbs[0])
        print("✅ Hoàn tất đồng bộ DB 2 chiều qua HTTPS VPS Hub!")
        return 0
    print("❌ Không thể kết nối tới VPS qua cả HTTPS lẫn SSH.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
