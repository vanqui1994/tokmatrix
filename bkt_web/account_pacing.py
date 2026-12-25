"""Nhịp đăng theo tài khoản (owner 08/10 sau điều tra shadowban: 79/243 video 0 view, 41 acc mọi video 0 view nhưng
TikTok Studio vẫn báo "eligible" — bị bóp phân phối ở cấp tài khoản, không phải phạt nội dung).

- Cho acc nghỉ (`channel_rest`): acc đang nghỉ không được cấp slot đăng (autopilot.scheduler), task của nó tới giờ thì
  bị dời tới hết hạn nghỉ (server.run_upload_scheduler), Autopilot không lập kế hoạch làm video mới cho nó.
- Khởi động chậm: acc dưới WARMUP_FOLLOWERS follower đăng tối đa WARMUP_PER_DAY bài/ngày và cách nhau ít nhất
  WARMUP_GAP_HOURS giờ (ngày 27/09 acc 0 follower đăng 2–3 bài dồn vào 17–20h).

CLI:  python3 -m bkt_web.account_pacing rest --ids 17,18 --days 14 [--reason …] | release --ids … | list
"""
from __future__ import annotations

import argparse
import datetime
import os
import sqlite3
import time
from typing import Dict, Iterable, Optional

from bkt_web import paths, daily_schedule

WARMUP_FOLLOWERS = int(os.environ.get("TOKMATRIX_WARMUP_FOLLOWERS", "0") or 0)
WARMUP_PER_DAY = int(os.environ.get("TOKMATRIX_WARMUP_PER_DAY", "10") or 10)
WARMUP_GAP_HOURS = float(os.environ.get("TOKMATRIX_WARMUP_GAP_HOURS", "0.15") or 0)

SCHEMA = """CREATE TABLE IF NOT EXISTS channel_rest (
    channel_id INTEGER PRIMARY KEY,
    until INTEGER NOT NULL,
    reason TEXT DEFAULT '',
    created_at INTEGER NOT NULL,
    vpn_config TEXT DEFAULT '',
    last_soaked_at INTEGER DEFAULT 0,
    soak_count INTEGER DEFAULT 0
)"""

PACING_SCHEMA = """CREATE TABLE IF NOT EXISTS channel_pacing_prefs (
    channel_id INTEGER PRIMARY KEY,
    mode TEXT DEFAULT 'auto',
    max_per_day INTEGER DEFAULT 0,
    min_gap_hours REAL DEFAULT 0,
    updated_at INTEGER DEFAULT 0
)"""

AUTO_UPLOAD_PAUSE_SCHEMA = """CREATE TABLE IF NOT EXISTS auto_upload_pause (
    channel_id INTEGER PRIMARY KEY CHECK(channel_id >= 0),
    paused INTEGER NOT NULL DEFAULT 1 CHECK(paused IN (0, 1)),
    updated_at INTEGER NOT NULL DEFAULT 0
)"""


PACING_PRESETS = {
    "auto": (0, 0.0, "Tự động theo giai đoạn"),
    "recovery_probe": (1, 30.0, "Hồi sức 0-view · 1 bài mồi / 30h"),
    "warmup_1": (1, 20.0, "Nuôi chậm · 1 bài/ngày (cách 20h)"),
    "steady_2": (2, 8.0, "Xây kênh chuẩn · 2 bài/ngày (cách 8h)"),
    "scale_3": (3, 5.0, "Tăng tốc BKT · 3 bài/ngày (cách 5h)"),
    "turbo_4": (4, 4.0, "Đẩy mạnh · 4 bài/ngày (cách 4h)"),
    "turbo_6": (6, 3.0, "Tăng tốc · 6 bài/ngày (cách 3h, nghỉ 0–7h giờ địa phương)"),
}
# Không đăng 0:00–7:00 giờ địa phương của acc (tránh xả bài xuyên đêm dính trần chống spam)
QUIET_MODES = {"turbo_6", "scale_3", "steady_2"}
QUIET_START, QUIET_END = 0, 7
COUNTRY_TZ = {"DE": "Europe/Berlin", "GB": "Europe/London", "UK": "Europe/London", "KR": "Asia/Seoul", "JP": "Asia/Tokyo",
              "VN": "Asia/Ho_Chi_Minh", "US": "America/New_York", "TH": "Asia/Bangkok", "ID": "Asia/Jakarta"}


def quiet_end(country: str, ts: float) -> int:
    """Giờ ts rơi vào khung nghỉ đêm của nước acc thì trả về 7:00 sáng đó (epoch), không thì 0."""
    import datetime
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(COUNTRY_TZ.get(str(country or "").upper(), "Europe/Berlin"))
    loc = datetime.datetime.fromtimestamp(ts, tz)
    if QUIET_START <= loc.hour < QUIET_END:
        return int(loc.replace(hour=QUIET_END, minute=0, second=0, microsecond=0).timestamp())
    return 0

RECOVERY_WINDOW_SECONDS = 48 * 3600
RECOVERY_GAP_HOURS = 20.0
SOAK_HOURS_DEFAULT = 24.0
SOAK_DAYS_DEFAULT = 1.0
SOAK_INTERVAL_SECONDS = int(os.environ.get("TOKMATRIX_SOAK_INTERVAL_SECONDS", "14400") or 14400)
SOAK_MAX_REST_DAYS = 7  # chỉ ngâm acc nghỉ ngắn 1–7 ngày chuẩn bị đăng lại; bỏ qua acc tạm dừng dài hạn (30d/1y)

COUNTRY_ACCEPT_LANGUAGE = {
    "DE": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
    "GB": "en-GB,en;q=0.9,en-US;q=0.8",
    "UK": "en-GB,en;q=0.9,en-US;q=0.8",
    "JP": "ja-JP,ja;q=0.9,en-US;q=0.8,en;q=0.7",
    "KR": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "US": "en-US,en;q=0.9",
    "TH": "th-TH,th;q=0.9,en-US;q=0.8,en;q=0.7",
    "ID": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
}


def _conn(conn: Optional[sqlite3.Connection] = None) -> sqlite3.Connection:
    c = conn or sqlite3.connect(str(paths.DB_PATH), timeout=30)
    c.execute(SCHEMA)
    c.execute(PACING_SCHEMA)
    cols = {r[1] for r in c.execute("PRAGMA table_info(channel_rest)").fetchall()}
    for col, decl in (
        ("vpn_config", "TEXT DEFAULT ''"),
        ("last_soaked_at", "INTEGER DEFAULT 0"),
        ("soak_count", "INTEGER DEFAULT 0"),
    ):
        if col not in cols:
            c.execute(f"ALTER TABLE channel_rest ADD COLUMN {col} {decl}")
    return c


def ensure_auto_upload_schema(conn: sqlite3.Connection) -> None:
    conn.execute(AUTO_UPLOAD_PAUSE_SCHEMA)


def _auto_pause_rows(sql: str, params: tuple, conn: Optional[sqlite3.Connection]):
    c = conn if conn is not None else sqlite3.connect(str(paths.DB_PATH), timeout=30)
    try:
        return c.execute(sql, params).fetchall()
    except sqlite3.OperationalError as exc:
        if conn is not None and str(exc) == "no such table: auto_upload_pause":
            return []  # Bare legacy/standalone SQLite connections.
        raise
    finally:
        if conn is None:
            c.close()


def is_channel_auto_upload_paused(channel_id: int, conn: Optional[sqlite3.Connection] = None) -> bool:
    return bool(_auto_pause_rows(
        "SELECT 1 FROM auto_upload_pause WHERE paused=1 AND channel_id IN (0, ?) LIMIT 1",
        (channel_id,), conn,
    ))


def is_global_auto_upload_paused(conn: Optional[sqlite3.Connection] = None) -> bool:
    return is_channel_auto_upload_paused(0, conn)


def _paused_auto_upload_ids(conn: sqlite3.Connection) -> set[int]:
    return {row[0] for row in _auto_pause_rows("SELECT channel_id FROM auto_upload_pause WHERE paused=1", (), conn)}


def paused_auto_upload_channels(conn: sqlite3.Connection) -> set[int]:
    return _paused_auto_upload_ids(conn) - {0}


def _set_auto_upload(channel_id: int, enabled: bool, conn: Optional[sqlite3.Connection]) -> bool:
    if type(enabled) is not bool:
        raise ValueError("enabled must be a boolean")
    c = conn if conn is not None else sqlite3.connect(str(paths.DB_PATH), timeout=30)
    try:
        with c:
            ensure_auto_upload_schema(c)
            if enabled:
                c.execute("DELETE FROM auto_upload_pause WHERE channel_id=?", (channel_id,))
            else:
                c.execute(
                    "INSERT INTO auto_upload_pause(channel_id, paused, updated_at) VALUES (?,1,?) "
                    "ON CONFLICT(channel_id) DO UPDATE SET paused=1, updated_at=excluded.updated_at WHERE paused=0",
                    (channel_id, int(time.time())),
                )
    finally:
        if conn is None:
            c.close()
    return enabled


def set_global_auto_upload(enabled: bool, conn: Optional[sqlite3.Connection] = None) -> bool:
    return _set_auto_upload(0, enabled, conn)


def set_channel_auto_upload(channel_id: int, enabled: bool, conn: Optional[sqlite3.Connection] = None) -> bool:
    if type(channel_id) is not int or not 0 < channel_id < 2**63:
        raise ValueError("Invalid channel ID")
    return _set_auto_upload(channel_id, enabled, conn)


def get_auto_upload_status(conn: sqlite3.Connection) -> dict:
    from bkt_web.autopilot import store

    paused = _paused_auto_upload_ids(conn)
    try:
        hold = store.get_int("publish_hold_until")
    except Exception:
        hold = 0
    return {"global_enabled": 0 not in paused, "paused_channel_ids": sorted(paused - {0}),
            "timed_hold_until": hold if hold > int(time.time()) else 0}


def rest_until(channel_id: int, conn: Optional[sqlite3.Connection] = None, now: Optional[float] = None) -> int:
    """Epoch hết nghỉ nếu acc đang nghỉ, 0 nếu không."""
    c = _conn(conn)
    try:
        row = c.execute("SELECT until FROM channel_rest WHERE channel_id=?", (int(channel_id),)).fetchone()
    except sqlite3.OperationalError as exc:
        if str(exc) not in ('no such table: channel_rest', 'no such column: until'):
            raise
        return 0
    finally:
        if conn is None:
            c.close()
    until = int(row[0]) if row else 0
    return until if until > (time.time() if now is None else now) else 0


def resting(conn: Optional[sqlite3.Connection] = None, now: Optional[float] = None) -> Dict[int, int]:
    c = _conn(conn)
    try:
        rows = c.execute("SELECT channel_id, until FROM channel_rest WHERE until > ?", (int(time.time() if now is None else now),)).fetchall()
    finally:
        if conn is None:
            c.close()
    return {int(a): int(b) for a, b in rows}


def is_in_post_soak_recovery(channel_id: int, conn: Optional[sqlite3.Connection] = None, now: Optional[float] = None) -> bool:
    """Kiểm tra kênh vừa hết hạn ngâm VPN trong vòng 48h gần nhất (cần hãm nhịp 1 bài/ngày để thử luồng For You)."""
    now_ts = int(time.time() if now is None else now)
    c = _conn(conn)
    try:
        row = c.execute(
            "SELECT until, COALESCE(soak_count, 0), COALESCE(last_soaked_at, 0) FROM channel_rest WHERE channel_id=?",
            (int(channel_id),),
        ).fetchone()
    except sqlite3.OperationalError as exc:
        if str(exc) not in ('no such table: channel_rest', 'no such column: until', 'no such column: soak_count', 'no such column: last_soaked_at'):
            raise
        return False
    finally:
        if conn is None:
            c.close()
    if not row:
        return False
    until = int(row[0] or 0)
    if until <= 0 or until > now_ts:
        return False
    return (now_ts - until) <= RECOVERY_WINDOW_SECONDS


def get_pacing_pref(channel_id: int, conn: Optional[sqlite3.Connection] = None) -> tuple[str, int, float]:
    """Trả về (mode, max_per_day, min_gap_hours) của kênh."""
    c = _conn(conn)
    try:
        row = c.execute(
            "SELECT COALESCE(mode, 'auto'), COALESCE(max_per_day, 0), COALESCE(min_gap_hours, 0) "
            "FROM channel_pacing_prefs WHERE channel_id=?",
            (int(channel_id),),
        ).fetchone()
    except sqlite3.OperationalError as exc:
        if str(exc) not in ('no such table: channel_pacing_prefs', 'no such column: mode', 'no such column: max_per_day', 'no such column: min_gap_hours'):
            raise
        return ("auto", 0, 0.0)
    finally:
        if conn is None:
            c.close()
    if not row:
        return ("auto", 0, 0.0)
    return (str(row[0] or "auto"), int(row[1] or 0), float(row[2] or 0.0))


def set_pacing(ids: Iterable[int], mode: str = "auto", conn: Optional[sqlite3.Connection] = None) -> int:
    """Đặt chế độ nhịp đăng xây kênh cho danh sách kênh."""
    mode_key = mode if mode in PACING_PRESETS else "auto"
    max_day, gap_h, _ = PACING_PRESETS[mode_key]
    target_ids = [int(i) for i in ids]
    now_ts = int(time.time())
    c = _conn(conn)
    try:
        if mode_key == "auto":
            c.executemany("DELETE FROM channel_pacing_prefs WHERE channel_id=?", [(cid,) for cid in target_ids])
        else:
            c.executemany(
                "INSERT INTO channel_pacing_prefs(channel_id, mode, max_per_day, min_gap_hours, updated_at) "
                "VALUES (?,?,?,?,?) ON CONFLICT(channel_id) DO UPDATE SET "
                "mode=excluded.mode, max_per_day=excluded.max_per_day, min_gap_hours=excluded.min_gap_hours, updated_at=excluded.updated_at",
                [(cid, mode_key, max_day, gap_h, now_ts) for cid in target_ids],
            )
        c.commit()
        return len(target_ids)
    finally:
        if conn is None:
            c.close()


def is_warming(channel_id: int, conn: Optional[sqlite3.Connection] = None) -> bool:
    """Acc mới / ít follower: đăng chậm. Không đọc được follower → coi như đang khởi động (an toàn hơn)."""
    if WARMUP_FOLLOWERS <= 0:
        return False
    c = _conn(conn)
    try:
        row = c.execute("SELECT COALESCE(follower_count, 0) FROM channels WHERE id=?", (int(channel_id),)).fetchone()
    except sqlite3.OperationalError as exc:
        if str(exc) not in ('no such table: channels', 'no such column: follower_count'):
            raise
        return True
    finally:
        if conn is None:
            c.close()
    return int(row[0] if row else 0) < WARMUP_FOLLOWERS


def daily_limit(channel_id: int, default: int, conn: Optional[sqlite3.Connection] = None, now: Optional[float] = None) -> int:
    mode, max_day, _ = get_pacing_pref(channel_id, conn)
    if mode != "auto" and max_day > 0:
        return min(default, max_day)
    if is_in_post_soak_recovery(channel_id, conn, now):
        return min(default, 1)
    if is_warming(channel_id, conn):
        return min(default, WARMUP_PER_DAY)
    return default


def min_gap_seconds(channel_id: int, default: int, conn: Optional[sqlite3.Connection] = None, now: Optional[float] = None) -> int:
    mode, _, gap_h = get_pacing_pref(channel_id, conn)
    if mode != "auto" and gap_h > 0:
        return max(default, int(gap_h * 3600))
    if is_in_post_soak_recovery(channel_id, conn, now):
        return max(default, int(RECOVERY_GAP_HOURS * 3600))
    if is_warming(channel_id, conn):
        return max(default, int(WARMUP_GAP_HOURS * 3600))
    return default


def next_allowed(channel_id: int, conn: sqlite3.Connection, now: Optional[float] = None) -> int:
    """Thời điểm sớm nhất acc được đăng tiếp (0 = ngay): hết nghỉ, và đủ giãn cách theo chế độ nhịp đăng của acc."""
    now = time.time() if now is None else now
    wait = rest_until(channel_id, conn, now)
    mode, _, gap_h = get_pacing_pref(channel_id, conn)
    try:
        fixed = daily_schedule.read(channel_id, conn)
    except ValueError:
        return int(now) + 86400  # Invalid configured schedule must never mean unrestricted posting.
    if mode != "auto" and gap_h > 0:
        eff_gap_h = gap_h
    elif is_in_post_soak_recovery(channel_id, conn, now):
        eff_gap_h = RECOVERY_GAP_HOURS
    elif is_warming(channel_id, conn):
        eff_gap_h = WARMUP_GAP_HOURS
    else:
        eff_gap_h = 0.0
    if fixed:
        eff_gap_h = max(eff_gap_h, fixed[2] / 3600)
    if eff_gap_h > 0:
        try:
            # Tính cả schedule_time để bài hẹn giờ TikTok native không bị chồng sát nhịp với bài kế tiếp
            last = conn.execute(
                "SELECT MAX(MAX(COALESCE(schedule_time, 0), COALESCE(started_at, 0), COALESCE(uploaded_at, 0))) "
                "FROM upload_tasks WHERE channel_id=? AND status IN ('SUCCESS','UPLOADING','NEEDS_CHECK')",
                (int(channel_id),),
            ).fetchone()[0] or 0
        except sqlite3.Error:
            last = 0
        gap_end = int(last + eff_gap_h * 3600)
        if gap_end > now:
            wait = max(wait, gap_end)
    if mode in QUIET_MODES:
        try:
            row_cc = conn.execute("SELECT COALESCE(country, '') FROM channels WHERE id=?", (int(channel_id),)).fetchone()
        except sqlite3.Error:
            row_cc = None
        wait = max(wait, quiet_end(row_cc[0] if row_cc else "", max(now, wait)))
    try:
        pending_ct = conn.execute(
            "SELECT MAX(COALESCE(create_time, 0)) FROM channel_videos WHERE channel_id=? AND meta_action='PENDING_REVIEW'",
            (int(channel_id),),
        ).fetchone()[0] or 0
        if pending_ct and (pending_ct + 6 * 3600) > now:
            wait = max(wait, int(pending_ct + 6 * 3600))
    except sqlite3.Error:
        pass
    if fixed:
        target = max(now, wait)
        try:
            used = [r[0] for r in conn.execute(
                "SELECT MAX(COALESCE(schedule_time,0), COALESCE(started_at,0), COALESCE(uploaded_at,0)) "
                "FROM upload_tasks WHERE channel_id=? AND status IN ('SUCCESS','UPLOADING','NEEDS_CHECK')",
                (int(channel_id),),
            ) if r[0]]
        except sqlite3.Error:
            return int(now) + 86400
        limit = daily_limit(channel_id, 99, conn, now)
        tz = fixed[0]
        for slot in daily_schedule.slots(fixed, target):
            if slot + daily_schedule.GRACE_SECONDS <= target:
                continue
            day = datetime.datetime.fromtimestamp(slot, tz).date()
            if sum(datetime.datetime.fromtimestamp(t, tz).date() == day for t in used) >= limit:
                continue
            if any(slot <= t < slot + daily_schedule.GRACE_SECONDS for t in used):
                continue
            return max(wait, slot) if slot > now or wait > now else 0
        return int(target) + 86400
    return wait


def set_rest(ids: Iterable[int], days: float = SOAK_DAYS_DEFAULT, reason: str = "") -> int:
    ids = [int(i) for i in ids]
    until, now = int(time.time() + days * 86400), int(time.time())
    c = _conn()
    try:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        vpn_map: Dict[int, str] = {}
        pos_ids = [i for i in ids if i > 0]
        neg_ids = [abs(i) for i in ids if i < 0]
        if "channels" in tables and pos_ids:
            ch_cols = {r[1] for r in c.execute("PRAGMA table_info(channels)").fetchall()}
            if "vpn_config" in ch_cols:
                ph = ",".join("?" for _ in pos_ids)
                for cid_r, vconf in c.execute(f"SELECT id, COALESCE(vpn_config, '') FROM channels WHERE id IN ({ph})", pos_ids).fetchall():
                    vpn_map[int(cid_r)] = str(vconf or "")
        if "tiktok_staged_accounts" in tables and neg_ids:
            st_cols = {r[1] for r in c.execute("PRAGMA table_info(tiktok_staged_accounts)").fetchall()}
            if "vpn_config" in st_cols:
                ph = ",".join("?" for _ in neg_ids)
                for sid_r, vconf in c.execute(f"SELECT id, COALESCE(vpn_config, '') FROM tiktok_staged_accounts WHERE id IN ({ph})", neg_ids).fetchall():
                    vpn_map[-int(sid_r)] = str(vconf or "")
        for cid in ids:
            vconf = vpn_map.get(int(cid), "")
            c.execute(
                "INSERT INTO channel_rest(channel_id, until, reason, created_at, vpn_config, last_soaked_at, soak_count) "
                "VALUES (?,?,?,?,?,0,0) "
                "ON CONFLICT(channel_id) DO UPDATE SET until=excluded.until, reason=excluded.reason, "
                "vpn_config=CASE WHEN excluded.vpn_config<>'' THEN excluded.vpn_config ELSE channel_rest.vpn_config END, "
                "last_soaked_at=0, soak_count=0",
                (int(cid), until, reason, now, vconf),
            )
            if "upload_tasks" in tables:
                # Task đang chờ của acc nghỉ dời tới hết hạn nghỉ 24h, giữ đúng giãn cách 20h giữa các bài cùng kênh.
                gap_sec = max(min_gap_seconds(int(cid), 20 * 3600, c), 3600)
                q_rows = c.execute(
                    "SELECT id, schedule_time FROM upload_tasks WHERE channel_id=? AND status IN ('QUEUED','PENDING') ORDER BY schedule_time ASC, id ASC",
                    (int(cid),),
                ).fetchall()
                prev_t = 0
                for idx_t, (tid, old_t) in enumerate(q_rows):
                    min_t = until if idx_t == 0 else (prev_t + gap_sec)
                    new_t = max(int(old_t or 0), min_t)
                    if new_t != int(old_t or 0):
                        c.execute("UPDATE upload_tasks SET schedule_time=? WHERE id=?", (new_t, int(tid)))
                    prev_t = new_t
        c.commit()
        return len(ids)
    finally:
        c.close()


def _reslot_released_channels(c: sqlite3.Connection, ids: Iterable[int], now: Optional[float] = None) -> int:
    """Khi gỡ nghỉ cho các acc, kéo các task QUEUED đang bị dời xa (>24h tới) về khung giờ sớm nhất từ hiện tại."""
    now = time.time() if now is None else now
    moved = 0
    try:
        from bkt_web.autopilot import scheduler
    except Exception:
        return 0
    for cid in [int(i) for i in ids]:
        try:
            rows = c.execute(
                "SELECT id, schedule_time FROM upload_tasks "
                "WHERE channel_id=? AND status='QUEUED' AND schedule_time > ? ORDER BY schedule_time, id",
                (cid, int(now)),
            ).fetchall()
        except sqlite3.Error:
            continue
        if not rows or min(int(r[1]) for r in rows) <= int(now) + 86400:
            continue
        moving_ids = {int(r[0]) for r in rows}
        try:
            assigned: list[int] = []
            cursor = now
            for _ in range(18):
                if len(assigned) >= len(rows):
                    break
                slots = [
                    s for s in scheduler.free_slots(cid, cursor, extra_used=assigned, exclude_task_ids=moving_ids, conn=c)
                    if s not in assigned
                ]
                take = slots[: len(rows) - len(assigned)]
                if take:
                    assigned.extend(take)
                    cursor = max(take)
                else:
                    cursor += 7 * 86400
            for (tid, old_ts), new_ts in zip(rows, assigned):
                if int(new_ts) != int(old_ts):
                    moved += c.execute(
                        "UPDATE upload_tasks SET schedule_time=? WHERE id=? AND status='QUEUED'",
                        (int(new_ts), int(tid)),
                    ).rowcount
        except Exception:
            continue
    return moved


def release(ids: Optional[Iterable[int]] = None, *, reslot: bool = True) -> int:
    c = _conn()
    try:
        if ids is None:
            target_ids = [int(r[0]) for r in c.execute("SELECT channel_id FROM channel_rest").fetchall()]
            c.execute("DELETE FROM channel_rest")
        else:
            target_ids = [int(i) for i in ids]
            c.executemany("DELETE FROM channel_rest WHERE channel_id=?", [(cid,) for cid in target_ids])
        c.commit()
        if reslot and target_ids:
            _reslot_released_channels(c, target_ids)
            c.commit()
        return len(target_ids)
    finally:
        c.close()


def auto_quarantine_shadowbanned(
    days: float = SOAK_DAYS_DEFAULT,
    min_consecutive: int = 2,
    conn: Optional[sqlite3.Connection] = None,
    now: Optional[float] = None,
) -> list[dict]:
    """Tự động đưa kênh vào `channel_rest` để ngâm đúng VPN đó 24h (`days=1.0`) nếu có >= `min_consecutive`
    video gần nhất bị shadowban liên tiếp.

    - Bỏ qua kênh đang nghỉ (`until > now`).
    - Nếu kênh từng được cho nghỉ trong quá khứ (`prev_until <= now`), chỉ xét các bài đăng
      SAU thời điểm hết nghỉ trước đó (`uploaded_at > prev_until`) để không nhốt lặp lại vì bài cũ.
    """
    if os.environ.get("TOKMATRIX_INCLUDE_SHADOWBAN", "").strip().lower() in ("1", "true", "yes"):
        return []
    now_ts = int(time.time() if now is None else now)
    min_streak = max(1, int(min_consecutive or 2))
    c = _conn(conn)
    try:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "video_checks" not in tables:
            return []

        rest_rows = c.execute("SELECT channel_id, until FROM channel_rest").fetchall()
        rest_map = {int(cid): int(u or 0) for cid, u in rest_rows}

        # Đọc username và vpn_config của kênh để ghi log/thông báo và khoá đúng VPN ngâm 24h
        usernames: Dict[int, str] = {}
        vpn_configs: Dict[int, str] = {}
        if "channels" in tables:
            ch_cols = {r[1] for r in c.execute("PRAGMA table_info(channels)").fetchall()}
            if "username" in ch_cols:
                for cid, uname in c.execute("SELECT id, COALESCE(username, '') FROM channels").fetchall():
                    usernames[int(cid)] = str(uname or "")
            if "vpn_config" in ch_cols:
                for cid, vconf in c.execute("SELECT id, COALESCE(vpn_config, '') FROM channels").fetchall():
                    vpn_configs[int(cid)] = str(vconf or "")

        has_upload_tasks = "upload_tasks" in tables
        if has_upload_tasks:
            ut_cols = {r[1] for r in c.execute("PRAGMA table_info(upload_tasks)").fetchall()}
            has_uploaded_at = "uploaded_at" in ut_cols
        else:
            has_uploaded_at = False

        if has_uploaded_at:
            rows = c.execute(
                """SELECT vc.channel_id, vc.task_id, vc.shadowban,
                          COALESCE(NULLIF(ut.uploaded_at, 0), vc.checked_at, 0) AS post_ts
                   FROM video_checks vc
                   LEFT JOIN upload_tasks ut ON ut.id = vc.task_id
                   WHERE vc.shadowban IN (0, 1)
                   ORDER BY vc.channel_id ASC, vc.task_id DESC"""
            ).fetchall()
        else:
            rows = c.execute(
                """SELECT channel_id, task_id, shadowban, COALESCE(checked_at, 0) AS post_ts
                   FROM video_checks
                   WHERE shadowban IN (0, 1)
                   ORDER BY channel_id ASC, task_id DESC"""
            ).fetchall()

        by_channel: Dict[int, list[tuple[int, int]]] = {}
        for cid, _tid, sb, post_ts in rows:
            cid_i = int(cid)
            until_prev = rest_map.get(cid_i, 0)
            if until_prev > now_ts:
                continue  # Đang trong kỳ nghỉ
            if until_prev > 0 and int(post_ts or 0) <= until_prev:
                continue  # Bài từ trước kỳ nghỉ cũ
            by_channel.setdefault(cid_i, []).append((int(sb), int(post_ts or 0)))

        quarantined: list[dict] = []
        until_new = int(now_ts + days * 86400)
        hours_label = f"{int(round(days * 24))}h" if days <= 2 else f"{days:g}d"
        for cid_i, checks in sorted(by_channel.items()):
            if len(checks) < min_streak:
                continue
            streak = 0
            for sb, _ts in checks:
                if sb == 1:
                    streak += 1
                else:
                    break
            if streak >= min_streak:
                vconf = vpn_configs.get(cid_i, "")
                reason = f"auto-quarantine: ngâm đúng VPN {hours_label} ({streak} video shadowban liên tiếp)"
                c.execute(
                    "INSERT INTO channel_rest(channel_id, until, reason, created_at, vpn_config, last_soaked_at, soak_count) "
                    "VALUES (?,?,?,?,?,0,0) "
                    "ON CONFLICT(channel_id) DO UPDATE SET until=excluded.until, reason=excluded.reason, "
                    "vpn_config=excluded.vpn_config, last_soaked_at=0, soak_count=0",
                    (cid_i, until_new, reason, now_ts, vconf),
                )
                if has_upload_tasks:
                    c.execute(
                        "UPDATE upload_tasks SET schedule_time=? WHERE channel_id=? "
                        "AND status IN ('QUEUED','PENDING') AND schedule_time < ?",
                        (until_new, cid_i, until_new),
                    )
                quarantined.append({
                    "channel_id": cid_i,
                    "username": usernames.get(cid_i, ""),
                    "vpn_config": vconf,
                    "consecutive_shadowbans": streak,
                    "until": until_new,
                    "days": days,
                    "reason": reason,
                })
        if quarantined:
            c.commit()
        return quarantined
    finally:
        if conn is None:
            c.close()


def _parse_cookie_dict(cookie_raw: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for item in (cookie_raw or "").split(";"):
        if "=" in item:
            k, v = item.strip().split("=", 1)
            if k.strip():
                out[k.strip()] = v.strip()
    return out


def soak_channel_on_vpn(
    channel_id: int,
    conn: Optional[sqlite3.Connection] = None,
    now: Optional[float] = None,
    session_factory=None,
) -> dict:
    """Ngâm 1 kênh trên ĐÚNG VPN (`channels.vpn_config`) đã gán cho kênh đó:
    - Mở/tái sử dụng tunnel WireGuard của đúng `vpn_config` đó (không đổi sang server khác).
    - Nếu phát hiện `vpn_config` của kênh bị đổi khác với `channel_rest.vpn_config`, tự động
      gia hạn thời gian ngâm đủ 24h kể từ hiện tại trên VPN mới trước khi cho phép đăng.
    - Gửi request giữ phiên có xác thực cookie (trang chủ TikTok + passport account/info + Studio)
      với đúng User-Agent Linux Chrome 120 và Accept-Language theo quốc gia kênh để TikTok ghi nhận
      phiên hoạt động ổn định trên đúng IP VPN đó trong suốt 24h.
    """
    now_ts = int(time.time() if now is None else now)
    cid = int(channel_id)
    c = _conn(conn)
    try:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        target_tbl = "tiktok_staged_accounts" if cid < 0 else "channels"
        if target_tbl not in tables:
            return {"ok": False, "channel_id": cid, "error": f"no_{target_tbl}_table"}
        ch_cols = {r[1] for r in c.execute(f"PRAGMA table_info({target_tbl})").fetchall()}
        select_exprs = [
            "cookie" if "cookie" in ch_cols else "''",
            "COALESCE(country, 'DE')" if "country" in ch_cols else "'DE'",
            "COALESCE(vpn_config, '')" if "vpn_config" in ch_cols else "''",
            "COALESCE(vpn_location, '')" if "vpn_location" in ch_cols else "''",
            "COALESCE(username, '')" if "username" in ch_cols else "''",
        ]
        row = c.execute(f"SELECT {', '.join(select_exprs)} FROM {target_tbl} WHERE id=?", (abs(cid),)).fetchone()
        if not row:
            return {"ok": False, "channel_id": cid, "error": "channel_not_found"}
        stored_cookie, country, vpn_config, vpn_location, username = row
        country = str(country or "DE").strip().upper()
        vpn_config = str(vpn_config or "").strip()
        if not vpn_config:
            return {"ok": False, "channel_id": cid, "error": "missing_vpn_config"}

        # Kiểm tra nếu kênh đổi VPN giữa chừng -> buộc ngâm lại đủ 24h trên VPN hiện tại
        rest_row = c.execute(
            "SELECT until, COALESCE(vpn_config, ''), COALESCE(soak_count, 0) FROM channel_rest WHERE channel_id=?",
            (cid,),
        ).fetchone()
        vpn_changed = False
        if rest_row:
            prev_until, prev_vpn, _prev_cnt = int(rest_row[0] or 0), str(rest_row[1] or "").strip(), int(rest_row[2] or 0)
            if prev_vpn and prev_vpn != vpn_config and prev_until > now_ts:
                vpn_changed = True
                new_until = max(prev_until, now_ts + int(SOAK_DAYS_DEFAULT * 86400))
                c.execute(
                    "UPDATE channel_rest SET until=?, vpn_config=?, soak_count=0, "
                    "reason='ngâm đúng VPN 24h (đổi VPN)' WHERE channel_id=?",
                    (new_until, vpn_config, cid),
                )
                if "upload_tasks" in tables:
                    c.execute(
                        "UPDATE upload_tasks SET schedule_time=? WHERE channel_id=? "
                        "AND status IN ('QUEUED','PENDING') AND schedule_time < ?",
                        (new_until, cid, new_until),
                    )
                c.commit()

        drive_only = {x.strip().upper() for x in os.environ.get("TOKMATRIX_DRIVE_ONLY_COUNTRIES", "").split(",") if x.strip()}
        if country in drive_only:
            return {"ok": False, "channel_id": cid, "skipped": True, "error": f"drive_only_{country}"}
        if vpn_config.startswith("DIRECT/"):
            return {"ok": False, "channel_id": cid, "skipped": True, "error": "direct_shared_ip"}

        from bkt_web import vpn_manager
        from bkt_web.security import SecretStore

        plain_cookie = SecretStore(paths.SECRET_KEY_PATH).decrypt(stored_cookie or "") if stored_cookie else ""
        cookie_dict = _parse_cookie_dict(plain_cookie)
        if not cookie_dict:
            return {"ok": False, "channel_id": cid, "vpn_config": vpn_config, "error": "empty_cookie"}

        had_tunnel = False
        try:
            had_tunnel = vpn_manager.get_active_tunnel(cid) is not None
        except Exception:
            pass
        try:
            tunnel = vpn_manager.start_wireguard_proxy(cid, vpn_config, idle_ttl=600)
            socks_port = int(tunnel["socks_port"])
        except Exception as exc:
            return {"ok": False, "channel_id": cid, "vpn_config": vpn_config, "error": f"vpn_error: {exc}"}

        accept_lang = COUNTRY_ACCEPT_LANGUAGE.get(country, "en-US,en;q=0.9")
        cookie_live = False
        http_status = 0

        try:
            if session_factory is not None:
                sess = session_factory(socks_port)
            else:
                from curl_cffi import requests as curl_requests
                proxy_url = f"socks5h://127.0.0.1:{socks_port}"
                sess = curl_requests.Session(
                    impersonate="chrome120",
                    proxies={"http": proxy_url, "https": proxy_url},
                )
            try:
                sess.headers.update({
                    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                    "Referer": "https://www.tiktok.com/",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
                    "Accept-Language": accept_lang,
                })
                sess.cookies.update(cookie_dict)
                r_home = sess.get("https://www.tiktok.com/", timeout=12)
                http_status = int(getattr(r_home, "status_code", 0) or 0)
                r_acc = sess.get(
                    "https://www.tiktok.com/passport/web/account/info/",
                    headers={"Accept": "application/json, text/plain, */*"},
                    timeout=10,
                )
                if getattr(r_acc, "status_code", 0) == 200:
                    data = r_acc.json()
                    if isinstance(data, dict) and data.get("message") == "success":
                        cookie_live = True
            finally:
                if hasattr(sess, "close"):
                    try:
                        sess.close()
                    except Exception:
                        pass
        except Exception as exc:
            return {
                "ok": False,
                "channel_id": cid,
                "vpn_config": vpn_config,
                "socks_port": socks_port,
                "error": f"request_error: {exc}",
            }
        finally:
            if session_factory is None and not had_tunnel:
                try:
                    vpn_manager.stop_wireguard_proxy(cid)
                except Exception:
                    pass

        # Đồng bộ profile_meta.json nếu thư mục profile đã tồn tại
        try:
            from bkt_web import profile_factory
            p_dir = vpn_manager.PROFILES_DIR / f"channel_{cid}"
            if (p_dir / profile_factory.META_FILENAME).exists():
                meta = profile_factory.read_profile_meta(p_dir) or {}
                if meta.get("country") != country or (vpn_location and meta.get("vpn_location") != vpn_location):
                    cfg = profile_factory.resolve_profile_config(country, vpn_location or "")
                    meta.update(cfg)
                    profile_factory.write_profile_meta(p_dir, meta)
        except Exception:
            pass

        c.execute(
            "UPDATE channel_rest SET vpn_config=?, last_soaked_at=?, soak_count=COALESCE(soak_count, 0) + 1 "
            "WHERE channel_id=?",
            (vpn_config, now_ts, cid),
        )
        c.commit()
        row_after = c.execute(
            "SELECT COALESCE(soak_count, 0), until FROM channel_rest WHERE channel_id=?",
            (cid,),
        ).fetchone()
        return {
            "ok": http_status == 200,
            "channel_id": cid,
            "username": username,
            "country": country,
            "vpn_config": vpn_config,
            "socks_port": socks_port,
            "http_status": http_status,
            "cookie_live": cookie_live,
            "vpn_changed_reset_24h": vpn_changed,
            "soak_count": int(row_after[0]) if row_after else 1,
            "until": int(row_after[1]) if row_after else 0,
        }
    finally:
        if conn is None:
            c.close()


def soak_due_channels(
    max_channels: int = 35,
    min_interval_sec: int = SOAK_INTERVAL_SECONDS,
    conn: Optional[sqlite3.Connection] = None,
    now: Optional[float] = None,
    session_factory=None,
) -> dict:
    """Ngâm định kỳ tất cả các kênh đang trong thời gian nghỉ (`channel_rest.until > now`)
    mà đã cách lần ngâm trước ít nhất `min_interval_sec` giây (hoặc vừa bị đổi VPN).
    Gom theo `vpn_config` để các kênh cùng cụm dùng chung đúng 1 tunnel WireGuard của file `.conf` đó.
    """
    now_ts = int(time.time() if now is None else now)
    c = _conn(conn)
    try:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "channels" not in tables:
            return {"due": 0, "soaked": 0, "errors": 0, "details": []}
        ch_cols = {r[1] for r in c.execute("PRAGMA table_info(channels)").fetchall()}
        vpn_expr = "COALESCE(ch.vpn_config, '')" if "vpn_config" in ch_cols else "''"
        extra_filters = []
        if "vpn_config" in ch_cols:
            extra_filters.append(f"{vpn_expr} <> '' AND {vpn_expr} NOT LIKE 'DIRECT/%'")
        if "status" in ch_cols:
            extra_filters.append("UPPER(COALESCE(ch.status, '')) NOT LIKE '%DIE%' "
                                 "AND NOT (UPPER(COALESCE(ch.status, '')) LIKE '%THÙNG RÁC%' OR LOWER(COALESCE(ch.status, '')) LIKE '%thùng rác%') "
                                 "AND COALESCE(ch.status, '') != 'CHƯA CHECK'")
        if "session_state" in ch_cols:
            extra_filters.append("COALESCE(ch.session_state, '') NOT IN ('expired','logged_out','dead','NOT_EXIST','SUSPENDED','NEED_OTP_MAIL')")
        drive_only = sorted({x.strip().upper() for x in os.environ.get("TOKMATRIX_DRIVE_ONLY_COUNTRIES", "").split(",") if x.strip()})
        params_extra: list = []
        if drive_only and "country" in ch_cols:
            ph = ",".join("?" for _ in drive_only)
            extra_filters.append(f"UPPER(COALESCE(ch.country, '')) NOT IN ({ph})")
            params_extra.extend(drive_only)
        where_extra = (" AND " + " AND ".join(extra_filters)) if extra_filters else ""
        rows = c.execute(
            f"""SELECT cr.channel_id, {vpn_expr} AS ch_vpn, COALESCE(cr.vpn_config, '') AS rest_vpn,
                       COALESCE(cr.last_soaked_at, 0) AS last_soak
                FROM channel_rest cr
                JOIN channels ch ON ch.id = cr.channel_id
                WHERE cr.until > ? AND cr.until <= ?{where_extra}
                  AND (
                      ? - COALESCE(cr.last_soaked_at, 0) >= ?
                      OR (COALESCE(cr.vpn_config, '') <> '' AND COALESCE(cr.vpn_config, '') <> {vpn_expr})
                  )
                ORDER BY COALESCE(cr.last_soaked_at, 0) ASC, cr.channel_id ASC
                LIMIT ?""",
            (now_ts, now_ts + SOAK_MAX_REST_DAYS * 86400, *params_extra, now_ts, int(min_interval_sec), int(max_channels)),
        ).fetchall()
        # Sắp xếp gom theo vpn_config để tận dụng chung tunnel
        due_rows = sorted(rows, key=lambda r: (str(r[1] or ""), int(r[0])))
        details = []
        soaked = 0
        errors = 0
        for cid, _ch_vpn, _rest_vpn, _last_soak in due_rows:
            if is_channel_inactive(cid, c):
                continue
            res = soak_channel_on_vpn(int(cid), conn=c, now=now_ts, session_factory=session_factory)
            details.append(res)
            if res.get("ok"):
                soaked += 1
            else:
                errors += 1
                err_s = str(res.get("error") or "")
                if "slot NordVPN" in err_s or "cùng lúc" in err_s:
                    break
            if session_factory is None:
                time.sleep(1.5)
        return {
            "due": len(due_rows),
            "soaked": soaked,
            "errors": errors,
            "details": details,
        }
    finally:
        try:
            export_health_snapshot(conn=c, now=now_ts)
        except Exception:
            pass
        if conn is None:
            c.close()


def evaluate_recovery_probes(conn: Optional[sqlite3.Connection] = None, now: Optional[float] = None) -> dict:
    """Đo kết quả bài mồi sau khi kênh thoát `channel_rest`:
    - Bài mồi đạt >= 80 view -> tốt nghiệp về `auto` (nhóm steady).
    - Bài mồi đủ >= 30h mà vẫn <= 5 view -> lần 1 tự xoay VPN `NordLive` sạch + ngâm 48h thử mồi #2;
      quá 2 bài mồi vẫn <= 5 view -> tạm dừng 30 ngày để chuyển Android hoặc bỏ phôi."""
    if os.environ.get("TOKMATRIX_INCLUDE_SHADOWBAN", "").strip().lower() in ("1", "true", "yes"):
        return {"graduated": [], "retried": [], "paused": []}
    now_ts = int(time.time() if now is None else now)
    c = _conn(conn)
    graduated, retried, paused = [], [], []
    try:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if not {"channel_pacing_prefs", "channel_videos", "channels"}.issubset(tables):
            return {"graduated": [], "retried": [], "paused": []}
        rows = c.execute(
            """SELECT p.channel_id, COALESCE(p.updated_at, 0), COALESCE(r.until, 0), COALESCE(r.reason, ''),
                      COALESCE(ch.country, 'DE'), COALESCE(ch.vpn_config, '')
               FROM channel_pacing_prefs p
               JOIN channels ch ON ch.id = p.channel_id
               LEFT JOIN channel_rest r ON r.channel_id = p.channel_id
               WHERE p.mode = 'recovery_probe' AND COALESCE(r.until, 0) <= ?""",
            (now_ts,),
        ).fetchall()
        drive_only = {x.strip().upper() for x in os.environ.get("TOKMATRIX_DRIVE_ONLY_COUNTRIES", "").split(",") if x.strip()}
        for cid, pref_ts, rest_u, prev_reason, country, vpn_conf in rows:
            if str(country or "").strip().upper() in drive_only:
                continue
            cid = int(cid)
            baseline_ts = int(rest_u) if int(rest_u or 0) > 0 else int(pref_ts or 0)
            vrows = c.execute(
                "SELECT COALESCE(view_count, 0), COALESCE(create_time, 0) FROM channel_videos "
                "WHERE channel_id=? AND COALESCE(create_time, 0) > ? ORDER BY create_time DESC LIMIT 5",
                (cid, baseline_ts),
            ).fetchall()
            if not vrows:
                continue
            if any(int(v[0]) >= 80 for v in vrows):
                set_pacing([cid], "auto", conn=c)
                c.execute("DELETE FROM channel_rest WHERE channel_id=?", (cid,))
                graduated.append(cid)
                continue
            mature = [int(v[0]) for v in vrows if (now_ts - int(v[1] or 0)) >= 30 * 3600]
            if not mature or max(mature) > 5:
                continue
            if "recovery_probe_2:" not in str(prev_reason or ""):
                new_vpn = str(vpn_conf or "")
                try:
                    from bkt_web import vpn_manager
                    alt = vpn_manager.failover_regional_vpn(new_vpn, str(country or "DE"))
                    if alt and alt.get("rel_path"):
                        new_vpn = str(alt["rel_path"])
                        c.execute("UPDATE channels SET vpn_config=? WHERE id=?", (new_vpn, cid))
                except Exception:
                    pass
                until_48h = now_ts + 48 * 3600
                c.execute(
                    "INSERT INTO channel_rest(channel_id, until, reason, created_at, vpn_config, last_soaked_at, soak_count) "
                    "VALUES (?,?,?,?,?,0,0) ON CONFLICT(channel_id) DO UPDATE SET "
                    "until=excluded.until, reason=excluded.reason, vpn_config=excluded.vpn_config, last_soaked_at=0, soak_count=0",
                    (cid, until_48h, "recovery_probe_2: đổi VPN sạch thử bài mồi #2", now_ts, new_vpn),
                )
                c.execute("UPDATE channel_pacing_prefs SET updated_at=? WHERE channel_id=?", (until_48h, cid))
                retried.append(cid)
            else:
                until_30d = now_ts + 30 * 86400
                c.execute(
                    "UPDATE channel_rest SET until=?, reason='paused_after_2_probes_0view: chờ chuyển Android hoặc bỏ phôi' WHERE channel_id=?",
                    (until_30d, cid),
                )
                paused.append(cid)
        c.commit()
        return {"graduated": graduated, "retried": retried, "paused": paused}
    finally:
        if conn is None:
            c.close()


def reslot_channels(ids: Iterable[int], conn: Optional[sqlite3.Connection] = None, now: Optional[float] = None) -> int:
    """Rải lại toàn bộ các task QUEUED của danh sách kênh về khung giờ vàng bản địa theo đúng nhịp độ xây kênh."""
    now_ts = float(time.time() if now is None else now)
    c = _conn(conn)
    moved = 0
    try:
        from bkt_web.autopilot import scheduler
    except Exception:
        if conn is None:
            c.close()
        return 0
    try:
        for cid in [int(i) for i in ids]:
            if is_channel_inactive(cid, c):
                continue
            try:
                rows = c.execute(
                    "SELECT id, schedule_time FROM upload_tasks "
                    "WHERE channel_id=? AND status='QUEUED' ORDER BY schedule_time, id",
                    (cid,),
                ).fetchall()
            except sqlite3.Error:
                continue
            if not rows:
                continue
            moving_ids = {int(r[0]) for r in rows}
            try:
                assigned: list[int] = []
                cursor = now_ts
                for _ in range(18):
                    if len(assigned) >= len(rows):
                        break
                    slots = [
                        s for s in scheduler.free_slots(cid, cursor, extra_used=assigned, exclude_task_ids=moving_ids, conn=c)
                        if s not in assigned
                    ]
                    take = slots[: len(rows) - len(assigned)]
                    if take:
                        assigned.extend(take)
                        cursor = max(take)
                    else:
                        cursor += 7 * 86400
                for (tid, old_ts), new_ts in zip(rows, assigned):
                    if int(new_ts) != int(old_ts or 0):
                        moved += c.execute(
                            "UPDATE upload_tasks SET schedule_time=? WHERE id=? AND status='QUEUED'",
                            (int(new_ts), int(tid)),
                        ).rowcount
            except Exception:
                continue
        c.commit()
        return moved
    finally:
        if conn is None:
            c.close()


def _is_inactive_status(status: str) -> bool:
    u = str(status or "").upper()
    return "DIE" in u or "THÙNG RÁC" in u


TRASH_LOG_SCHEMA = """CREATE TABLE IF NOT EXISTS channel_trash_log (
    channel_id INTEGER PRIMARY KEY,
    previous_status TEXT NOT NULL,
    trashed_at INTEGER NOT NULL
)"""
_DIE_PREFIXES = ("DIE -", "DIE –", "DIE —", "DIE:", "DIE :", "DIE /", "DIE/", "DIE (")


class TrashBatchMismatchError(ValueError):
    def __init__(self, actual_ids, expected_ids):
        super().__init__("Danh sách kênh DIE vừa thay đổi")
        self.actual_ids, self.expected_ids = actual_ids, expected_ids


def ensure_trash_log_schema(conn):
    conn.execute(TRASH_LOG_SCHEMA)


def _normalize_channel_status(status):
    return " ".join(str(status or "").upper().split())


def is_trash_status(status):
    return "THÙNG RÁC" in _normalize_channel_status(status)


def is_die_status(status):
    normalized = _normalize_channel_status(status)
    return not is_trash_status(normalized) and (normalized == "DIE" or normalized.startswith(_DIE_PREFIXES))


def channel_status(channel_id, conn=None):
    c = _conn(conn)
    try:
        row = c.execute("SELECT status FROM channels WHERE id=?", (int(channel_id),)).fetchone()
        return (row[0] or "") if row else ""
    except sqlite3.OperationalError as exc:
        if str(exc) not in ("no such table: channels", "no such column: status"):
            raise
        return ""
    finally:
        if conn is None:
            c.close()


def is_channel_inactive(channel_id, conn=None):
    status = channel_status(channel_id, conn)
    return _is_inactive_status(status) or is_trash_status(status)


def trash_dead_channels(conn=None, expected_channel_ids=None):
    c = _conn(conn)
    started_tx = not c.in_transaction
    try:
        if started_tx:
            c.execute("BEGIN IMMEDIATE")
        rows = c.execute("SELECT id, status FROM channels ORDER BY id").fetchall()
        candidates = [(cid, status) for cid, status in rows if is_die_status(status)]
        ids = [cid for cid, _ in candidates]
        if expected_channel_ids is not None:
            expected = sorted(set(expected_channel_ids))
            if ids != expected:
                raise TrashBatchMismatchError(ids, expected)
        if candidates:
            ensure_trash_log_schema(c)
            now = int(time.time())
            for cid, status in candidates:
                changed = c.execute("UPDATE channels SET status='THÙNG RÁC' WHERE id=? AND COALESCE(status, '')=?", (cid, str(status or "")))
                if changed.rowcount != 1:
                    raise RuntimeError("Không cập nhật được trạng thái kênh DIE")
                c.execute("INSERT INTO channel_trash_log(channel_id, previous_status, trashed_at) VALUES(?,?,?) "
                          "ON CONFLICT(channel_id) DO UPDATE SET previous_status=excluded.previous_status, "
                          "trashed_at=excluded.trashed_at", (cid, status, now))
        if started_tx:
            c.commit()
        _HEALTH_MEM_CACHE.pop(str(paths.DB_PATH), None)
        return {"trashed_count": len(ids), "trashed_channel_ids": ids}
    except Exception:
        if started_tx:
            c.rollback()
        raise
    finally:
        if conn is None:
            c.close()


def channel_health_map(
    conn: Optional[sqlite3.Connection] = None,
    now: Optional[float] = None,
) -> Dict[int, Dict[str, object]]:
    """Tổng hợp trạng thái Shadowban / Ngâm VPN / Sống ổn & Chỉ số Xây Kênh cho toàn bộ kênh trong DB."""
    now_ts = int(time.time() if now is None else now)
    c = _conn(conn)
    try:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "channels" not in tables:
            return {}
        ch_cols = {r[1] for r in c.execute("PRAGMA table_info(channels)").fetchall()}
        col_expr = lambda name, default: f"COALESCE({name}, {default})" if name in ch_cols else str(default)
        col_str = lambda name: col_expr(name, "''")
        ch_rows = c.execute(
            f"SELECT id, {col_str('status')}, {col_expr('view_count', 0)}, {col_expr('video_count', 0)}, "
            f"{col_expr('cookie_injected_at', 0)}, {col_expr('follower_count', 0)}, {col_str('country')}, "
            f"{col_str('original_country')}, {col_str('vpn_config')}, {col_str('session_state')} "
            "FROM channels"
        ).fetchall()

        rest_map: Dict[int, dict] = {}
        if "channel_rest" in tables:
            for cid, until, reason, vconf, last_s, scnt in c.execute(
                "SELECT channel_id, COALESCE(until, 0), COALESCE(reason, ''), COALESCE(vpn_config, ''), "
                "COALESCE(last_soaked_at, 0), COALESCE(soak_count, 0) FROM channel_rest"
            ).fetchall():
                rest_map[int(cid)] = {
                    "until": int(until or 0),
                    "reason": str(reason or ""),
                    "vpn_config": str(vconf or ""),
                    "last_soaked_at": int(last_s or 0),
                    "soak_count": int(scnt or 0),
                }

        pacing_map: Dict[int, tuple[str, int, float]] = {}
        if "channel_pacing_prefs" in tables:
            for cid, mode, m_day, g_hr in c.execute(
                "SELECT channel_id, COALESCE(mode, 'auto'), COALESCE(max_per_day, 0), COALESCE(min_gap_hours, 0) "
                "FROM channel_pacing_prefs"
            ).fetchall():
                pacing_map[int(cid)] = (str(mode or "auto"), int(m_day or 0), float(g_hr or 0.0))

        vc_by_ch: Dict[int, list[dict]] = {}
        if "video_checks" in tables:
            for cid, _tid, sb, dup, views, cat in c.execute(
                "SELECT channel_id, task_id, shadowban, COALESCE(duplicate, 0), views, COALESCE(checked_at, 0) "
                "FROM video_checks WHERE shadowban IN (0, 1) ORDER BY channel_id ASC, task_id DESC"
            ).fetchall():
                if cid is not None:
                    vc_by_ch.setdefault(int(cid), []).append({
                        "shadowban": int(sb),
                        "duplicate": int(dup or 0),
                        "views": views,
                        "checked_at": int(cat or 0),
                    })

        cvc_by_ch: Dict[int, list[dict]] = {}
        if "channel_video_checks" in tables:
            for cid, _vid, sb, dup, views, cat in c.execute(
                "SELECT channel_id, video_id, shadowban, COALESCE(duplicate, 0), views, COALESCE(checked_at, 0) "
                "FROM channel_video_checks WHERE shadowban IN (0, 1) ORDER BY channel_id ASC, checked_at DESC, video_id DESC"
            ).fetchall():
                if cid is not None:
                    cvc_by_ch.setdefault(int(cid), []).append({
                        "shadowban": int(sb),
                        "duplicate": int(dup or 0),
                        "views": views,
                        "checked_at": int(cat or 0),
                    })

        import json as _json
        from bkt_web import tiktok_metadata

        cv_by_ch: Dict[int, list[str]] = {}
        cv_stats_by_ch: Dict[int, dict] = {}
        cv_meta_by_ch: Dict[int, list[dict]] = {}
        if "channel_videos" in tables:
            cut_30d = int(now_ts) - 30 * 86400
            cv_cols = {r[1] for r in c.execute("PRAGMA table_info(channel_videos)").fetchall()}
            vw_col = "COALESCE(view_count, 0)" if "view_count" in cv_cols else "0"
            ct_col = "COALESCE(create_time, 0)" if "create_time" in cv_cols else "0"
            cat_col = "category_type" if "category_type" in cv_cols else "NULL"
            div_col = "diversification_id" if "diversification_id" in cv_cols else "NULL"
            act_col = "COALESCE(meta_action, '')" if "meta_action" in cv_cols else "''"
            pen_col = "COALESCE(penalty_context, '')" if "penalty_context" in cv_cols else "''"
            for cid, sbs, v_views, v_ct, v_cat, v_div, v_act, v_pen in c.execute(
                f"SELECT channel_id, COALESCE(shadowban_status, ''), {vw_col}, {ct_col}, "
                f"{cat_col}, {div_col}, {act_col}, {pen_col} "
                "FROM channel_videos ORDER BY channel_id ASC, create_time DESC"
            ).fetchall():
                if cid is None:
                    continue
                icid = int(cid)
                cv_by_ch.setdefault(icid, []).append(str(sbs or ""))
                st = cv_stats_by_ch.setdefault(icid, {"views": [], "max_v": 0, "v1k": 0, "v10k": 0, "last_ct": 0, "v30_count": 0, "v30_views": 0})
                vv = int(v_views or 0)
                ct_i = int(v_ct or 0)
                if len(st["views"]) < 15:
                    st["views"].append(vv)
                if vv > st["max_v"]:
                    st["max_v"] = vv
                if vv >= 1000:
                    st["v1k"] += 1
                if vv >= 10000:
                    st["v10k"] += 1
                if ct_i > st["last_ct"]:
                    st["last_ct"] = ct_i
                if ct_i == 0 or ct_i >= cut_30d:
                    st["v30_count"] += 1
                    st["v30_views"] += vv
                try:
                    pen_dict = _json.loads(v_pen) if v_pen else {}
                except Exception:
                    pen_dict = {}
                cv_meta_by_ch.setdefault(icid, []).append({
                    "view_count": vv,
                    "create_time": int(v_ct or 0),
                    "category_type": v_cat,
                    "diversification_id": v_div,
                    "meta_action": str(v_act or "") or "NO_PENALTY_DATA",
                    "penalty_context": pen_dict if isinstance(pen_dict, dict) else {},
                })

        task_stats_by_ch: Dict[int, dict] = {}
        if "upload_tasks" in tables:
            ut_cols = {r[1] for r in c.execute("PRAGMA table_info(upload_tasks)").fetchall()}
            if {"channel_id", "status", "schedule_time"}.issubset(ut_cols):
                up_expr = "COALESCE(NULLIF(uploaded_at, 0), NULLIF(started_at, 0), 0)" if "uploaded_at" in ut_cols else "0"
                for cid, st_name, sched_t, up_t in c.execute(
                    f"SELECT channel_id, COALESCE(status, ''), COALESCE(schedule_time, 0), {up_expr} FROM upload_tasks"
                ).fetchall():
                    if cid is None:
                        continue
                    icid = int(cid)
                    info = task_stats_by_ch.setdefault(icid, {"queued": 0, "next_at": 0, "last_up": 0, "today_up": 0})
                    s_up = str(st_name or "").upper()
                    sched_i = int(sched_t or 0)
                    up_i = int(up_t or 0)
                    if s_up in ("QUEUED", "PENDING", "WAITING_RENDER"):
                        info["queued"] += 1
                        if sched_i > now_ts and (info["next_at"] == 0 or sched_i < info["next_at"]):
                            info["next_at"] = sched_i
                    elif s_up in ("SUCCESS", "NEEDS_CHECK", "UPLOADING"):
                        t_ref = up_i or sched_i
                        if t_ref > info["last_up"]:
                            info["last_up"] = t_ref
                        if t_ref >= now_ts - 86400:
                            info["today_up"] += 1

        hist_7d_by_ch: Dict[int, tuple[int, int]] = {}
        hist_tbl = "channel_metrics_history" if "channel_metrics_history" in tables else ("account_history" if "account_history" in tables else "")
        if hist_tbl:
            ah_cols = {r[1] for r in c.execute(f"PRAGMA table_info({hist_tbl})").fetchall()}
            ts_col = "captured_ts" if "captured_ts" in ah_cols else ("recorded_at" if "recorded_at" in ah_cols else "")
            if ts_col and {"channel_id", "follower_count", "view_count"}.issubset(ah_cols):
                cutoff_7d = now_ts - 7 * 86400
                for cid, min_fl, max_fl, min_vw, max_vw in c.execute(
                    f"SELECT channel_id, MIN(follower_count), MAX(follower_count), MIN(view_count), MAX(view_count) "
                    f"FROM {hist_tbl} WHERE {ts_col} >= ? GROUP BY channel_id",
                    (cutoff_7d,),
                ).fetchall():
                    if cid is not None:
                        hist_7d_by_ch[int(cid)] = (
                            max(0, int(max_fl or 0) - int(min_fl or 0)),
                            max(0, int(max_vw or 0) - int(min_vw or 0)),
                        )

        posting_hours = [8, 10, 12, 14, 17, 19]
        out: Dict[int, Dict[str, object]] = {}
        for cid_raw, status, vw, vid_cnt, cookie_inj, fl_raw, ctry, orig_ctry, vconf, sess_st in ch_rows:
            cid = int(cid_raw)
            status_str = str(status or "")
            fl = int(fl_raw or 0)
            vw_i = int(vw or 0)
            vid_i = int(vid_cnt or 0)
            cc = str(orig_ctry or ctry or "DE").upper()
            has_vpn = bool(str(vconf or "").strip())
            sess_str = str(sess_st or "").strip().upper()

            is_trashed = is_trash_status(status_str)
            is_dead = _is_inactive_status(status_str) or is_trashed
            rest = rest_map.get(cid)
            rest_until_ts = int(rest["until"]) if rest and int(rest["until"]) > now_ts else 0
            in_recovery = bool(
                rest
                and rest_until_ts == 0
                and int(rest["until"]) > 0
                and (now_ts - int(rest["until"])) <= RECOVERY_WINDOW_SECONDS
            )
            vcs = vc_by_ch.get(cid) or cvc_by_ch.get(cid) or []
            cvs = cv_by_ch.get(cid) or []
            cv_metas = cv_meta_by_ch.get(cid) or []
            meta_strategy = tiktok_metadata.analyze_channel_strategy(cv_metas)
            meta_pen = meta_strategy["penalty_breakdown"]
            latest_meta_act = cv_metas[0]["meta_action"] if cv_metas else "NO_PENALTY_DATA"

            streak = 0
            for item in vcs:
                if item["shadowban"] == 1:
                    streak += 1
                else:
                    break
            sb_videos = sum(1 for x in vcs if x["shadowban"] == 1) + int(meta_pen["fyp_shadowban"])
            clean_videos = sum(1 for x in vcs if x["shadowban"] == 0) + int(meta_pen["qualified_normal"])
            dup_videos = sum(1 for x in vcs if x["duplicate"] == 1) + int(meta_pen["reup_suppressed"])
            latest_sb = (
                1 if latest_meta_act == "FLAG_FYP_SHADOWBAN"
                else (vcs[0]["shadowban"] if vcs else (0 if latest_meta_act == "QUALIFIED_NORMAL" else None))
            )
            last_bot_at = max((x["checked_at"] for x in vcs), default=0)

            flop_videos = sum(1 for s in cvs if s in ("FLOP_0VIEW", "UNORIGINAL_RESTRICTED", "BANNED"))
            normal_videos = sum(1 for s in cvs if s == "NORMAL")

            if is_dead:
                health_state = "dead"
            elif rest_until_ts > now_ts:
                health_state = "shadowban_soaking"
            elif latest_sb == 1 or (not vcs and flop_videos > 0 and normal_videos == 0):
                health_state = "shadowban"
            else:
                health_state = "healthy"

            verified_clean = bool(latest_sb == 0 or clean_videos > 0 or normal_videos > 0 or vw_i > 0)
            recent_streak: list[str] = []
            if vcs:
                for item in vcs[:6]:
                    if item["shadowban"] == 1:
                        recent_streak.append("dup" if item.get("duplicate") == 1 else "sb")
                    else:
                        recent_streak.append("clean")
            elif cv_metas and any(m["meta_action"] != "NO_PENALTY_DATA" for m in cv_metas[:6]):
                for m in cv_metas[:6]:
                    act_m = m["meta_action"]
                    if act_m == "QUALIFIED_NORMAL":
                        recent_streak.append("clean")
                    elif act_m == "FLAG_REUP_SUPPRESSED":
                        recent_streak.append("dup")
                    elif act_m in ("FLAG_FYP_SHADOWBAN", "FLAG_POLICY_VIOLATION"):
                        recent_streak.append("sb")
                    else:
                        recent_streak.append("flop")
            elif cvs:
                for s in cvs[:6]:
                    if s in ("FLOP_0VIEW", "UNORIGINAL_RESTRICTED", "BANNED"):
                        recent_streak.append("flop")
                    elif s == "NORMAL":
                        recent_streak.append("clean")
                    else:
                        recent_streak.append("unknown")

            if is_dead:
                health_score = 0
            elif health_state == "shadowban_soaking":
                health_score = max(12, 38 - streak * 8 - dup_videos * 5)
            elif health_state == "shadowban":
                health_score = max(25, 52 - streak * 10 - dup_videos * 5 - flop_videos * 3)
            elif not verified_clean:
                health_score = 78
            else:
                health_score = min(100, max(65, 86 + min(14, clean_videos * 3 + normal_videos) - min(18, sb_videos * 2 + dup_videos * 4)))

            # Giai đoạn Xây Kênh & Nhịp đăng
            p_mode, p_max, p_gap = pacing_map.get(cid, ("auto", 0, 0.0))
            if is_dead:
                growth_stage = "dead"
                daily_quota, min_gap_h = 0, 0.0
            elif health_state == "shadowban_soaking":
                growth_stage = "soaking"
                daily_quota, min_gap_h = 0, 24.0
            elif in_recovery:
                growth_stage = "recovery"
                daily_quota, min_gap_h = (p_max, p_gap) if (p_mode != "auto" and p_max > 0) else (1, 20.0)
            elif fl < WARMUP_FOLLOWERS:
                growth_stage = "warmup"
                daily_quota, min_gap_h = (p_max, p_gap) if (p_mode != "auto" and p_max > 0) else (WARMUP_PER_DAY, WARMUP_GAP_HOURS)
            elif status_str in ("BKT", "ĐÃ BKT") or fl >= 1000 or vw_i >= 30000:
                growth_stage = "scale_bkt"
                daily_quota, min_gap_h = (p_max, p_gap) if (p_mode != "auto" and p_max > 0) else (3, 5.0)
            else:
                growth_stage = "ramp_up"
                daily_quota, min_gap_h = (p_max, p_gap) if (p_mode != "auto" and p_max > 0) else (2, 8.0)

            home_h = posting_hours[cid % len(posting_hours)]
            home_m = (cid * 7919) % 46
            home_hour_local = f"{home_h:02d}:{home_m:02d} ({cc})"

            t_info = task_stats_by_ch.get(cid, {"queued": 0, "next_at": 0, "last_up": 0, "today_up": 0})
            cv_info = cv_stats_by_ch.get(cid, {"views": [], "max_v": 0, "v1k": 0, "v10k": 0, "last_ct": 0})
            last_post_ts = max(int(t_info["last_up"]), int(cv_info["last_ct"]))
            queued_tasks = int(t_info["queued"])
            next_sched_ts = int(t_info["next_at"])
            is_starved = bool(
                health_state == "healthy"
                and not is_dead
                and queued_tasks == 0
                and (last_post_ts == 0 or (now_ts - last_post_ts) > 36 * 3600)
            )

            avg_views = int(round(sum(cv_info["views"]) / len(cv_info["views"]))) if cv_info["views"] else (int(vw_i // vid_i) if vid_i > 0 else 0)
            total_checked = clean_videos + sb_videos
            clean_rate = int(round((clean_videos / total_checked) * 100)) if total_checked > 0 else (100 if normal_videos > 0 else None)

            d_fl_7d, d_vw_7d = hist_7d_by_ch.get(cid, (0, 0))
            est_days_bkt = None
            if status_str not in ("BKT", "ĐÃ BKT") and not is_dead:
                rem_fl = max(0, 10000 - fl)
                rem_vw = max(0, 100000 - vw_i)
                if rem_fl == 0 and rem_vw == 0:
                    est_days_bkt = 0
                elif d_fl_7d > 0 or d_vw_7d > 0:
                    days_fl = int(rem_fl / (d_fl_7d / 7.0)) if d_fl_7d > 0 else 999
                    days_vw = int(rem_vw / (d_vw_7d / 7.0)) if d_vw_7d > 0 else 999
                    est_days_bkt = min(365, max(days_fl, days_vw))

            # Checklist 5 trụ cột xây kênh
            chk_vpn = has_vpn
            chk_session = not is_dead and sess_str in ("OK", "")
            chk_clean = health_state == "healthy" and int(meta_pen["reup_suppressed"]) == 0 and int(meta_pen["policy_violation"]) == 0
            chk_cadence = queued_tasks > 0 or (last_post_ts > 0 and (now_ts - last_post_ts) <= 36 * 3600)
            chk_traction = int(cv_info["v1k"]) > 0 or clean_videos >= 3 or fl >= 100 or meta_strategy["niche_status"] == "FOCUSED"
            readiness_score = int(chk_vpn) + int(chk_session) + int(chk_clean) + int(chk_cadence) + int(chk_traction)

            dom_cat = meta_strategy["dominant_category"]
            niche_tag = f" [Ngách: {dom_cat['name']} {meta_strategy['niche_purity_pct']}%]" if dom_cat else ""

            if is_dead:
                recommendation = (
                    "Kênh đã gán THÙNG RÁC — Ngừng xếp lịch, thu hồi tài nguyên"
                    if "THÙNG RÁC" in status_str.upper()
                    else "Kênh DIE — Ngừng xếp lịch, thu hồi tài nguyên"
                )
            elif int(meta_pen["fyp_shadowban"]) > 0 and health_state != "shadowban_soaking":
                recommendation = f"🚫 Chặn FYP (display=3 trên {meta_pen['fyp_shadowban']} bài) — Bấm 'Ngâm 24h' ngay và hạ nhịp 1 bài/ngày"
            elif int(meta_pen["reup_suppressed"]) > 0:
                recommendation = f"♻️ Bắt Reup/Trùng Hash (arb=301/302 trên {meta_pen['reup_suppressed']} bài) — Bật Remake biến đổi sâu & xoá bài trùng"
            elif int(meta_pen["policy_violation"]) > 0:
                recommendation = f"🚨 Vi phạm T&S ({meta_pen['policy_violation']} bài tns=2xx/3xx) — Gỡ ngay bài vi phạm và ghim 1 bài/ngày"
            elif int(meta_pen["audio_copyright"]) > 0:
                recommendation = f"🔇 Cờ bản quyền nhạc ({meta_pen['audio_copyright']} bài arb=200–204) — Đổi sang nhạc thương mại / TTS gốc"
            elif int(meta_pen["pending_review"]) > 0:
                recommendation = f"⏳ Có {meta_pen['pending_review']} bài đang chờ quét sâu T&S (tns=101/103) — Hoãn đăng dồn 6h"
            elif health_state == "shadowban":
                recommendation = f"Bị cờ Shadowban ({streak or 1} bài) — Bấm 'Ngâm 24h' ngay để đảo feed qua đúng VPN"
            elif health_state == "shadowban_soaking":
                recommendation = "Đang ngâm VPN 24h — Tuyệt đối không đổi VPN, hết 24h hệ thống tự mở nhịp 1 bài/ngày"
            elif not chk_vpn:
                recommendation = "Thiếu VPN cố định — Cần gán server WireGuard đúng quốc gia trước khi đăng"
            elif meta_strategy["niche_status"] == "DRIFTING" and dom_cat:
                recommendation = f"🌀 Loãng ngách ({meta_strategy['niche_purity_pct']}%) — Cần gom ≥70% nội dung về '{dom_cat['name']}'"
            elif meta_strategy["niche_status"] == "UNCLASSIFIED":
                recommendation = "🏷️ Nhiều bài bị categoryType=0 — Cần thêm từ khoá & hashtag ngách vào Caption"
            elif in_recovery:
                recommendation = f"Mới thoát ngâm — Đang khoá an toàn 1 bài/ngày ({home_hour_local}) trong 48h để test For You"
            elif is_starved:
                recommendation = f"Kênh sạch nhưng rỗng hàng đợi — Cần bơm bài vào khung giờ vàng {home_hour_local}{niche_tag}"
            elif growth_stage == "scale_bkt":
                recommendation = f"Đà BKT tốt — Duy trì {daily_quota} bài/ngày khung {home_hour_local}{niche_tag}"
            elif growth_stage == "ramp_up":
                recommendation = f"Đang tăng tốc — Nên giữ nhịp {daily_quota} bài/ngày quanh khung {home_hour_local}{niche_tag}"
            else:
                recommendation = f"Giai đoạn nuôi nick (<100 fl) — Đăng chậm 1 bài/ngày đúng khung {home_hour_local}{niche_tag}"

            shop_ready = bool(int(meta_pen["shop_eligible_count"]) > 0 and int(meta_pen["shop_rejected_count"]) == 0)

            out[cid] = {
                "channel_id": cid,
                "health_state": health_state,
                "is_trashed": is_trashed,
                "health_score": health_score,
                "is_shadowbanned": health_state in ("shadowban_soaking", "shadowban"),
                "is_healthy": health_state == "healthy",
                "verified_clean": verified_clean,
                "rest_until": rest_until_ts,
                "rest_reason": rest["reason"] if rest_until_ts else "",
                "soak_count": int(rest["soak_count"]) if rest else 0,
                "last_soaked_at": int(rest["last_soaked_at"]) if rest else 0,
                "latest_shadowban": latest_sb,
                "consecutive_shadowbans": streak,
                "shadowban_videos": sb_videos,
                "clean_videos": clean_videos,
                "duplicate_videos": dup_videos,
                "flop_videos": flop_videos,
                "normal_videos": normal_videos,
                "recent_streak": recent_streak,
                "last_bot_checked_at": last_bot_at,
                "cookie_injected_at": int(cookie_inj or 0),
                # Chỉ số Xây Kênh Tối Ưu (Growth & Pacing Telemetry)
                "growth_stage": growth_stage,
                "pacing_mode": p_mode,
                "daily_quota": daily_quota,
                "min_gap_hours": min_gap_h,
                "home_hour_local": home_hour_local,
                "queued_tasks": queued_tasks,
                "today_posted": int(t_info["today_up"]),
                "next_scheduled_at": next_sched_ts,
                "last_posted_at": last_post_ts,
                "is_starved": is_starved,
                "avg_views": avg_views,
                "max_video_views": int(cv_info["max_v"]),
                "viral_1k_videos": int(cv_info["v1k"]),
                "viral_10k_videos": int(cv_info["v10k"]),
                "videos_30d": int(cv_info.get("v30_count", 0)),
                "views_30d": int(cv_info.get("v30_views", 0)),
                "clean_rate": clean_rate,
                "delta_fl_7d": d_fl_7d,
                "delta_views_7d": d_vw_7d,
                "est_days_to_bkt": est_days_bkt,
                "readiness_score": readiness_score,
                "readiness_checks": {
                    "vpn": chk_vpn,
                    "session": chk_session,
                    "clean": chk_clean,
                    "cadence": chk_cadence,
                    "traction": chk_traction,
                },
                "recommendation": recommendation,
                # Chỉ số Metadata TikTok (categoryType, diversificationId, penaltyContext)
                "niche_status": meta_strategy["niche_status"],
                "niche_purity_pct": meta_strategy["niche_purity_pct"],
                "dominant_category": dom_cat,
                "winning_category": meta_strategy["winning_category"],
                "dominant_sub_niche": meta_strategy["dominant_sub_niche"],
                "meta_penalty": meta_pen,
                "meta_playbook": meta_strategy["playbook"],
                "shop_ready": shop_ready,
                "avatar_url": (
                    f"/static/channel_avatars/ch_{cid}.png?v={int((paths.STATIC_DIR / 'channel_avatars' / f'ch_{cid}.png').stat().st_mtime)}"
                    if (paths.STATIC_DIR / "channel_avatars" / f"ch_{cid}.png").exists()
                    else None
                ),
            }
        return out
    finally:
        if conn is None:
            c.close()


def optimize_fleet(conn: Optional[sqlite3.Connection] = None, now: Optional[float] = None) -> dict:
    """Tối ưu toàn đội kênh 1-Click:
    1. Đưa các kênh đang bị cờ Shadowban chưa ngâm vào chế độ Ngâm VPN 24h.
    2. Đặt nhịp độ Hồi phục / Chuẩn cho các kênh và rải lại lịch (reslot) các video chờ đăng về khung giờ vàng bản địa.
    3. Xuất lại snapshot sức khoẻ & lộ trình xây kênh.
    """
    now_ts = int(time.time() if now is None else now)
    c = _conn(conn)
    try:
        hmap = channel_health_map(conn=c, now=now_ts)
        unsoaked_sb = [cid for cid, h in hmap.items() if h.get("health_state") == "shadowban"]
        if unsoaked_sb:
            set_rest(unsoaked_sb, days=1.0, reason="ngâm đúng VPN 24h (Tối ưu đội kênh tự động)")
        healthy_queued = [cid for cid, h in hmap.items() if h.get("is_healthy") and int(h.get("queued_tasks") or 0) > 0]
        reslotted = reslot_channels(healthy_queued, conn=c, now=now_ts) if healthy_queued else 0
        summary = export_health_snapshot(conn=c, now=now_ts)
        return {
            "ok": True,
            "quarantined_sb": len(unsoaked_sb),
            "reslotted_tasks": reslotted,
            "starved_channels": summary.get("starved_total", 0),
            "recovery_channels": summary.get("recovery_total", 0),
            "summary": summary,
        }
    finally:
        if conn is None:
            c.close()


_HEALTH_MEM_CACHE: dict[str, tuple[float, dict]] = {}


def get_cached_health_snapshot(
    conn: Optional[sqlite3.Connection] = None,
    max_age_sec: float = 25.0,
) -> dict:
    """Đọc nhanh snapshot sức khoẻ từ RAM (TTL 25s) hoặc file JSON có sẵn để hạn chế quét lại DB liên tục."""
    import json
    from pathlib import Path

    key = str(paths.DB_PATH)
    now_f = time.time()
    cached = _HEALTH_MEM_CACHE.get(key)
    if cached and (now_f - cached[0]) <= max_age_sec:
        return cached[1]

    target = Path(__file__).resolve().parent / "static" / "admin" / "data" / "channel_health.json"
    if conn is None and target.exists():
        try:
            st = target.stat()
            if (now_f - st.st_mtime) <= max_age_sec:
                data = json.loads(target.read_text(encoding="utf-8"))
                if isinstance(data, dict) and "channels" in data:
                    _HEALTH_MEM_CACHE[key] = (now_f, data)
                    return data
        except Exception:
            pass

    return export_health_snapshot(conn=conn)


def detect_vpn_schedule_collisions(
    conn: Optional[sqlite3.Connection] = None,
    now: Optional[float] = None,
    min_gap_minutes: int = 20,
) -> list[dict]:
    """Phát hiện các task QUEUED của nhiều kênh dùng chung 1 vpn_config nhưng đặt lịch cách nhau < min_gap_minutes phút (nguy cơ trùng IP đăng bài cùng lúc)."""
    now_ts = int(time.time() if now is None else now)
    gap_sec = max(60, int(min_gap_minutes) * 60)
    c = _conn(conn)
    try:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if not {"channels", "upload_tasks"}.issubset(tables):
            return []
        ch_cols = {r[1] for r in c.execute("PRAGMA table_info(channels)").fetchall()}
        if "vpn_config" not in ch_cols:
            return []
        col_ch = lambda k: f"COALESCE(ch.{k}, '')" if k in ch_cols else "''"
        rows = c.execute(
            f"""SELECT ut.id, ut.channel_id, COALESCE(ut.schedule_time, 0),
                      {col_ch('vpn_config')}, {col_ch('username')}, {col_ch('note')}, {col_ch('country')}
               FROM upload_tasks ut
               JOIN channels ch ON ch.id = ut.channel_id
               WHERE ut.status IN ('QUEUED', 'PENDING', 'WAITING_RENDER')
                 AND COALESCE(ut.schedule_time, 0) >= ?
                 AND TRIM({col_ch('vpn_config')}) <> ''
               ORDER BY {col_ch('vpn_config')} ASC, ut.schedule_time ASC, ut.id ASC""",
            (now_ts - 3600,),
        ).fetchall()
        by_vpn: dict[str, list[tuple]] = {}
        for r in rows:
            if not is_channel_inactive(r[1], c):
                by_vpn.setdefault(str(r[3]).strip(), []).append(r)

        collisions: list[dict] = []
        for vpn_conf, tasks in by_vpn.items():
            for idx in range(1, len(tasks)):
                prev = tasks[idx - 1]
                curr = tasks[idx]
                diff = abs(int(curr[2]) - int(prev[2]))
                if diff < gap_sec:
                    u1 = str(prev[4] or prev[5] or f"ch_{prev[1]}").strip()
                    u2 = str(curr[4] or curr[5] or f"ch_{curr[1]}").strip()
                    t1_str = time.strftime("%H:%M %d/%m", time.localtime(int(prev[2])))
                    t2_str = time.strftime("%H:%M %d/%m", time.localtime(int(curr[2])))
                    collisions.append({
                        "vpn_config": vpn_conf,
                        "gap_seconds": diff,
                        "gap_minutes": round(diff / 60.0, 1),
                        "first_task_id": int(prev[0]),
                        "first_channel_id": int(prev[1]),
                        "first_username": u1,
                        "first_time": t1_str,
                        "second_task_id": int(curr[0]),
                        "second_channel_id": int(curr[1]),
                        "second_username": u2,
                        "second_time": t2_str,
                        "task_a": {"task_id": int(prev[0]), "channel_id": int(prev[1]), "username": u1, "schedule_time": int(prev[2])},
                        "task_b": {"task_id": int(curr[0]), "channel_id": int(curr[1]), "username": u2, "schedule_time": int(curr[2])},
                        "country": curr[6] or prev[6] or "",
                    })
        return collisions
    finally:
        if conn is None:
            c.close()


def resolve_vpn_schedule_collisions(
    conn: Optional[sqlite3.Connection] = None,
    now: Optional[float] = None,
    min_gap_minutes: int = 25,
) -> dict:
    """Tự động giãn cách các lịch đăng QUEUED dùng chung 1 vpn_config tối thiểu min_gap_minutes phút để không bao giờ 2 kênh cùng IP đăng bài sát giờ nhau."""
    now_ts = int(time.time() if now is None else now)
    gap_sec = max(300, int(min_gap_minutes) * 60)
    c = _conn(conn)
    try:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if not {"channels", "upload_tasks"}.issubset(tables):
            return {"moved_tasks": 0, "resolved_count": 0, "vpns_adjusted": 0}
        ch_cols = {r[1] for r in c.execute("PRAGMA table_info(channels)").fetchall()}
        if "vpn_config" not in ch_cols:
            return {"moved_tasks": 0, "resolved_count": 0, "vpns_adjusted": 0}
        rows = c.execute(
            """SELECT ut.id, ut.channel_id, COALESCE(ut.schedule_time, 0), COALESCE(ch.vpn_config, '')
               FROM upload_tasks ut
               JOIN channels ch ON ch.id = ut.channel_id
               WHERE ut.status = 'QUEUED'
                 AND COALESCE(ut.schedule_time, 0) >= ?
                 AND TRIM(COALESCE(ch.vpn_config, '')) <> ''
               ORDER BY ch.vpn_config ASC, ut.schedule_time ASC, ut.id ASC""",
            (now_ts - 3600,),
        ).fetchall()
        by_vpn: dict[str, list[tuple]] = {}
        for r in rows:
            if not is_channel_inactive(r[1], c):
                by_vpn.setdefault(str(r[3]).strip(), []).append(r)

        moved = 0
        vpns_adjusted = 0
        for vpn_conf, tasks in by_vpn.items():
            if len(tasks) < 2:
                continue
            last_ts = int(tasks[0][2])
            vpn_moved = False
            for tid, cid, sched_ts, _vc in tasks[1:]:
                sched_i = int(sched_ts)
                jitter = ((int(cid) * 37 + int(tid) * 13) % 7) * 60
                min_allowed = last_ts + gap_sec + jitter
                if sched_i < min_allowed:
                    c.execute("UPDATE upload_tasks SET schedule_time=? WHERE id=? AND status='QUEUED'", (min_allowed, int(tid)))
                    last_ts = min_allowed
                    moved += 1
                    vpn_moved = True
                else:
                    last_ts = sched_i
            if vpn_moved:
                vpns_adjusted += 1
        c.commit()
        export_health_snapshot(conn=c, now=now_ts)
        return {"moved_tasks": moved, "resolved_count": moved, "vpns_adjusted": vpns_adjusted}
    finally:
        if conn is None:
            c.close()


def fleet_cache_and_build_audit(
    conn: Optional[sqlite3.Connection] = None,
    now: Optional[float] = None,
) -> dict:
    """Kiểm toán toàn diện Đội Kênh & Độ phủ Cache (100% đọc SQLite nội bộ — 0 gọi API ngoài):
    - Độ phủ Cache Video & Metadata (bao nhiêu kênh đã có cache, bao nhiêu kênh chưa có cache để quét thông minh tiết kiệm quota).
    - Xung đột lịch đăng cùng VPN (VPN Collision Detector).
    - Top kênh tiệm cận BKT kèm Điểm Tín Nhiệm (Trust Score 0-100).
    """
    now_ts = int(time.time() if now is None else now)
    c = _conn(conn)
    try:
        h_snap = get_cached_health_snapshot(conn=c, max_age_sec=30.0)
        h_channels = h_snap.get("channels") or {}
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "channels" not in tables:
            return {"cache_coverage": {}, "vpn_collisions": [], "bkt_sprint": [], "bkt_sprint_candidates": []}

        ch_cols = {r[1] for r in c.execute("PRAGMA table_info(channels)").fetchall()}
        col_s = lambda k: f"COALESCE({k}, '')" if k in ch_cols else "''"
        col_i = lambda k: f"COALESCE({k}, 0)" if k in ch_cols else "0"

        ch_rows = c.execute(
            f"SELECT id, {col_s('username')}, {col_s('note')}, {col_s('country')}, {col_s('status')}, "
            f"{col_i('follower_count')}, {col_i('view_count')}, {col_i('video_count')}, {col_i('last_checked')}, {col_s('vpn_config')} "
            "FROM channels ORDER BY id ASC"
        ).fetchall()

        cv_counts: dict[int, tuple[int, int]] = {}
        total_cached_videos = 0
        if "channel_videos" in tables:
            cv_cols = {r[1] for r in c.execute("PRAGMA table_info(channel_videos)").fetchall()}
            meta_expr = (
                "SUM(CASE WHEN category_type IS NOT NULL OR (COALESCE(meta_action,'')<>'' AND COALESCE(meta_action,'')<>'NO_PENALTY_DATA') THEN 1 ELSE 0 END)"
                if "category_type" in cv_cols
                else "0"
            )
            for cid, cnt, m_cnt in c.execute(
                f"SELECT channel_id, COUNT(*), {meta_expr} FROM channel_videos GROUP BY channel_id"
            ).fetchall():
                if cid is not None:
                    cv_counts[int(cid)] = (int(cnt or 0), int(m_cnt or 0))
                    total_cached_videos += int(cnt or 0)

        cached_video_channels = 0
        metadata_enriched_channels = 0
        alive_channels = 0
        missing_cache_list: list[dict] = []
        stale_24h_list: list[dict] = []
        bkt_sprint: list[dict] = []

        for r in ch_rows:
            cid = int(r[0])
            uname = (r[1] or "").strip() or (r[2] or "").split(" ")[0].split("(")[0].strip().lstrip("@")
            country = (r[3] or "DE").strip().upper()
            status = (r[4] or "").strip()
            fl = int(r[5] or 0)
            vw = int(r[6] or 0)
            last_chk = int(r[8] or 0)
            v_cnt, m_cnt = cv_counts.get(cid, (0, 0))
            h = h_channels.get(str(cid)) or {}
            if not _is_inactive_status(status):
                alive_channels += 1

            if v_cnt > 0:
                cached_video_channels += 1
            else:
                missing_cache_list.append({"id": cid, "username": uname, "country": country})

            if m_cnt > 0:
                metadata_enriched_channels += 1

            if last_chk == 0 or (now_ts - last_chk) > 86400:
                stale_24h_list.append({"id": cid, "username": uname, "hours_ago": round((now_ts - last_chk) / 3600.0, 1) if last_chk else None})

            # Tính Trust Score (0-100) từ 5 trụ cột xây kênh
            rc = h.get("readiness_checks") or {}
            purity = int(h.get("niche_purity_pct") or 0)
            n_stat = h.get("niche_status") or "NO_DATA"
            trust = 20  # điểm sàn cho kênh sống
            if rc.get("vpn") or str(r[9] or "").strip():
                trust += 15
            if rc.get("session"):
                trust += 15
            if rc.get("clean", True):
                trust += 25
            if n_stat == "FOCUSED":
                trust += 15
            elif n_stat == "MODERATE":
                trust += 10
            elif purity > 0:
                trust += 5
            if rc.get("cadence") or int(h.get("queued_tasks") or 0) > 0:
                trust += 10
            trust = min(100, trust)

            if not _is_inactive_status(status) and status not in ("BKT", "ĐÃ BKT") and (fl >= 1000 or vw >= 10000):
                f_pct = min(100.0, round(fl / 10000.0 * 100, 1))
                v_pct = min(100.0, round(vw / 100000.0 * 100, 1))
                bkt_prog = round((f_pct + v_pct) / 2.0, 1)
                dom_cat = h.get("dominant_category")
                niche_lbl = dom_cat.get("name") if isinstance(dom_cat, dict) else ""
                bkt_sprint.append({
                    "id": cid,
                    "username": uname,
                    "country": country,
                    "followers": fl,
                    "views": vw,
                    "remaining_followers": max(0, 10000 - fl),
                    "progress_pct": int(round(f_pct)),
                    "bkt_progress_pct": bkt_prog,
                    "trust_score": trust,
                    "niche_status": n_stat,
                    "niche_label": niche_lbl,
                    "dominant_category": dom_cat,
                    "queued_tasks": int(h.get("queued_tasks") or 0),
                    "est_days_to_bkt": h.get("est_days_to_bkt"),
                    "recommendation": h.get("recommendation") or "",
                })

        bkt_sprint.sort(key=lambda x: (x["bkt_progress_pct"], x["trust_score"]), reverse=True)
        collisions = detect_vpn_schedule_collisions(conn=c, now=now_ts)
        denom = max(1, alive_channels or len(ch_rows))
        cov_pct = min(100, int(round(cached_video_channels * 100.0 / denom)))
        saved_calls = cached_video_channels * 31

        return {
            "updated_at": now_ts,
            "alive_channels": alive_channels,
            "channels_with_video_cache": cached_video_channels,
            "video_cache_coverage_pct": cov_pct,
            "estimated_api_calls_saved_by_cache": saved_calls,
            "cache_coverage": {
                "total_channels": len(ch_rows),
                "cached_video_channels": cached_video_channels,
                "missing_video_channels_count": len(missing_cache_list),
                "missing_video_channels": missing_cache_list[:30],
                "metadata_enriched_channels": metadata_enriched_channels,
                "stale_24h_count": len(stale_24h_list),
                "total_cached_videos": total_cached_videos,
                "estimated_api_calls_saved": saved_calls,
            },
            "vpn_collision_count": len(collisions),
            "vpn_collisions_count": len(collisions),
            "vpn_collisions": collisions[:25],
            "bkt_sprint": bkt_sprint[:12],
            "bkt_sprint_candidates": bkt_sprint[:12],
        }
    finally:
        if conn is None:
            c.close()


_VIRAL_DNA_CACHE: dict[str, tuple[float, dict]] = {}

COUNTRY_BASE_RPM_USD: dict[str, float] = {
    "US": 1.05,
    "DE": 0.95,
    "GB": 0.90,
    "FR": 0.82,
    "JP": 0.78,
    "KR": 0.72,
    "VN": 0.18,
}

CATEGORY_RPM_MULTIPLIER: dict[int, float] = {
    118: 1.30,  # TECHNOLOGY
    116: 1.25,  # EDUCATION
    117: 1.20,  # FITNESS_HEALTH
    115: 1.18,  # CAR
    114: 1.12,  # SOCIETY
    102: 1.10,  # BEAUTY_CARE
    106: 1.05,  # FAMILY
    111: 1.00,  # FOOD
    103: 0.92,  # GAME
    113: 0.90,  # ANIMALS
    108: 0.88,  # DRAMA
    105: 0.85,  # DAILY_LIFE
    104: 0.78,  # COMEDY
}


def analyze_fleet_viral_dna(
    conn: Optional[sqlite3.Connection] = None,
    now: Optional[float] = None,
    force_refresh: bool = False,
) -> dict:
    """Phòng Lab Độc Lạ (100% SQLite Cache — 0 gọi API ngoài):
    1. Giải phẫu 'DNA Viral' từ các video nổ view trong hệ thống + Gợi ý Kênh Anh Em nhân bản chéo (Cross-Channel Cloning).
    2. Bảng xếp hạng 'Mỏ Vàng Ngách Con' (Sub-Niche Alpha Matrix) & Phát hiện Ngách Độc đang bỏ trống.
    3. Radar Chống Tự Dẫm Chân Nhau (Phát hiện trùng lặp Caption chéo kênh & Cụm VPN trùng ngách).
    4. Máy Mô Phỏng Doanh Thu BKT (Creator Rewards RPM Simulator & Tiền rơi do video < 60s).
    """
    import re
    from bkt_web import tiktok_metadata as tm

    db_key = str(paths.DB_PATH)
    now_f = time.time() if now is None else float(now)
    if not force_refresh and conn is None:
        cached = _VIRAL_DNA_CACHE.get(db_key)
        if cached and (now_f - cached[0]) < 60.0:
            return {**cached[1], "cached": True, "cache_age_sec": round(now_f - cached[0], 1)}

    c = _conn(conn)
    try:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "channels" not in tables:
            return {"viral_dna": {}, "sub_niche_matrix": [], "anti_cannibalization": {}, "rpm_simulator": {}}

        h_snap = get_cached_health_snapshot(conn=c, max_age_sec=30.0)
        h_channels = h_snap.get("channels") or {}

        ch_cols = {r[1] for r in c.execute("PRAGMA table_info(channels)").fetchall()}
        col_s = lambda k: f"COALESCE({k}, '')" if k in ch_cols else "''"
        col_i = lambda k: f"COALESCE({k}, 0)" if k in ch_cols else "0"

        ch_rows = c.execute(
            f"SELECT id, {col_s('username')}, {col_s('note')}, {col_s('country')}, {col_s('original_country')}, "
            f"{col_s('status')}, {col_i('follower_count')}, {col_i('view_count')}, {col_s('vpn_config')} "
            "FROM channels ORDER BY id ASC"
        ).fetchall()

        ch_map: dict[int, dict] = {}
        for r in ch_rows:
            cid = int(r[0])
            uname = (r[1] or "").strip() or (r[2] or "").split(" ")[0].split("(")[0].strip().lstrip("@") or f"ch_{cid}"
            country = ((r[4] or r[3] or "DE").strip().upper())[:2] or "DE"
            ch_map[cid] = {
                "id": cid,
                "username": uname,
                "country": country,
                "status": (r[5] or "").strip(),
                "followers": int(r[6] or 0),
                "views": int(r[7] or 0),
                "vpn_config": (r[8] or "").strip(),
                "health": h_channels.get(str(cid)) or {},
            }

        videos: list[dict] = []
        if "channel_videos" in tables:
            cv_cols = {r[1] for r in c.execute("PRAGMA table_info(channel_videos)").fetchall()}
            cv_s = lambda k: f"COALESCE({k}, '')" if k in cv_cols else "''"
            cv_i = lambda k: f"COALESCE({k}, 0)" if k in cv_cols else "0"
            cat_col = "category_type" if "category_type" in cv_cols else "NULL"
            div_col = "diversification_id" if "diversification_id" in cv_cols else "NULL"
            act_col = cv_s("meta_action")
            title_col = cv_s("desc") if "desc" in cv_cols else cv_s("title")
            for vr in c.execute(
                f"SELECT channel_id, {cv_s('video_id')}, {title_col}, {cv_i('view_count')}, "
                f"{cv_i('like_count')}, {cv_i('comment_count')}, {cv_i('share_count')}, "
                f"{cv_i('duration')}, {cv_i('create_time')}, {cat_col}, {div_col}, {act_col} "
                "FROM channel_videos ORDER BY view_count DESC"
            ).fetchall():
                cid = int(vr[0] or 0)
                if cid not in ch_map:
                    continue
                title = (vr[2] or "").strip()
                cat_id = int(vr[9]) if vr[9] is not None else None
                if not cat_id and title:
                    inferred = tm.validate_caption_for_niche(title, country=ch_map[cid]["country"])
                    cat_id = int((inferred.get("inferred_category") or {}).get("id") or 0) or None
                videos.append({
                    "channel_id": cid,
                    "username": ch_map[cid]["username"],
                    "country": ch_map[cid]["country"],
                    "video_id": str(vr[1] or ""),
                    "title": title,
                    "view_count": int(vr[3] or 0),
                    "like_count": int(vr[4] or 0),
                    "comment_count": int(vr[5] or 0),
                    "share_count": int(vr[6] or 0),
                    "duration": int(vr[7] or 0),
                    "create_time": int(vr[8] or 0),
                    "category_type": cat_id,
                    "diversification_id": int(vr[10]) if vr[10] is not None else None,
                    "meta_action": str(vr[11] or ""),
                })

        # 1. Giải phẫu DNA Viral
        viral_vids = [v for v in videos if v["view_count"] >= 1000]
        normal_vids = [v for v in videos if 0 <= v["view_count"] < 1000]

        def _trait_stats(vlist: list[dict]) -> dict:
            if not vlist:
                return {"count": 0, "question_hook_pct": 0, "number_hook_pct": 0, "bkt_60s_pct": 0, "avg_words": 0, "avg_hashtags": 0, "avg_engagement_pct": 0.0}
            q_cnt = 0
            num_cnt = 0
            bkt_cnt = 0
            words_sum = 0
            tags_sum = 0
            eng_sum = 0.0
            for v in vlist:
                t = v["title"]
                if "?" in t or "？" in t:
                    q_cnt += 1
                if re.search(r"\b(\d+|top\s*\d+|#\d+)\b", t.lower()):
                    num_cnt += 1
                if v["duration"] >= 60:
                    bkt_cnt += 1
                tags = re.findall(r"#\S+", t)
                plain = re.sub(r"#\S+", "", t).strip().split()
                tags_sum += len(tags)
                words_sum += len(plain)
                if v["view_count"] > 0:
                    eng_sum += ((v["like_count"] + v["comment_count"] * 2 + v["share_count"] * 3) * 100.0) / v["view_count"]
            n = len(vlist)
            return {
                "count": n,
                "question_hook_pct": int(round(q_cnt * 100.0 / n)),
                "number_hook_pct": int(round(num_cnt * 100.0 / n)),
                "bkt_60s_pct": int(round(bkt_cnt * 100.0 / n)),
                "avg_words": int(round(words_sum / float(n))),
                "avg_hashtags": round(tags_sum / float(n), 1),
                "avg_engagement_pct": round(eng_sum / float(n), 2),
            }

        viral_traits = _trait_stats(viral_vids)
        normal_traits = _trait_stats(normal_vids)

        # Khung giờ thực tế tạo ra nhiều video >=1000 view nhất (quy đổi theo múi giờ bản địa của kênh)
        hour_buckets: dict[int, list[int]] = {}
        tz_offsets = {"DE": 2, "FR": 2, "GB": 1, "US": -4, "JP": 9, "KR": 9, "VN": 7}
        for v in viral_vids:
            if v["create_time"] > 1000000000:
                tz_off = tz_offsets.get(v["country"], 2)
                local_hour = int(((v["create_time"] + tz_off * 3600) // 3600) % 24)
                hour_buckets.setdefault(local_hour, []).append(v["view_count"])
        winning_hours = sorted(
            [
                {"hour_local": f"{hr:02d}:00", "viral_count": len(vws), "avg_views": int(round(sum(vws) / len(vws)))}
                for hr, vws in hour_buckets.items()
            ],
            key=lambda x: (x["viral_count"], x["avg_views"]),
            reverse=True,
        )[:4]

        # Tìm Kênh Anh Em Song Sinh (Clone Targets) cho Top 10 video nổ view
        alive_clean_channels = [
            ch for ch in ch_map.values()
            if not _is_inactive_status(ch["status"]) and not ch["health"].get("is_shadowbanned")
        ]
        seed_videos: list[dict] = []
        for v in videos[:10]:
            if v["view_count"] <= 0:
                continue
            v_cat = v["category_type"] or 116
            v_vpn = ch_map[v["channel_id"]]["vpn_config"]
            candidates = []
            for cand in alive_clean_channels:
                if cand["id"] == v["channel_id"]:
                    continue
                if v_vpn and cand["vpn_config"] == v_vpn:
                    continue  # Không bao giờ gợi ý nhân bản sang kênh dùng chung IP VPN
                cand_dom = (cand["health"].get("dominant_category") or {}).get("id")
                score_match = 0
                reason_parts = []
                if cand_dom and int(cand_dom) == int(v_cat):
                    score_match += 50
                    reason_parts.append("Cùng ngách AI")
                if cand["country"] != v["country"]:
                    score_match += 25
                    reason_parts.append(f"Dịch chéo sang {cand['country']}")
                if cand["health"].get("is_starved"):
                    score_match += 30
                    reason_parts.append("Đang đói bài")
                if score_match >= 30:
                    candidates.append({
                        "channel_id": cand["id"],
                        "username": cand["username"],
                        "country": cand["country"],
                        "match_score": score_match,
                        "reason": " · ".join(reason_parts),
                    })
            candidates.sort(key=lambda x: x["match_score"], reverse=True)
            seed_videos.append({
                "channel_id": v["channel_id"],
                "username": v["username"],
                "country": v["country"],
                "video_id": v["video_id"],
                "title": v["title"] or f"Video #{v['video_id']}",
                "view_count": v["view_count"],
                "like_count": v["like_count"],
                "duration": v["duration"],
                "category": tm.category_label(v_cat),
                "clone_targets": candidates[:3],
            })

        # 2. Bảng xếp hạng Mỏ Vàng Ngách Con (Sub-Niche Alpha Matrix)
        niche_groups: dict[int, dict] = {}
        for v in videos:
            cid_cat = v["category_type"] or 0
            if cid_cat <= 0:
                continue
            g = niche_groups.setdefault(cid_cat, {"channels": set(), "videos": 0, "views": 0, "viral": 0, "bkt_60s": 0})
            g["channels"].add(v["channel_id"])
            g["videos"] += 1
            g["views"] += v["view_count"]
            if v["view_count"] >= 1000:
                g["viral"] += 1
            if v["duration"] >= 60:
                g["bkt_60s"] += 1

        sub_niche_matrix: list[dict] = []
        untapped_goldmines: list[dict] = []
        for cat_id, g in niche_groups.items():
            v_cnt = max(1, g["videos"])
            ch_cnt = len(g["channels"])
            avg_vw = int(round(g["views"] / float(v_cnt)))
            viral_rate = round(g["viral"] * 100.0 / float(v_cnt), 1)
            est_rpm = round(0.95 * CATEGORY_RPM_MULTIPLIER.get(cat_id, 1.0), 2)
            row_item = {
                "category": tm.category_label(cat_id),
                "channel_count": ch_cnt,
                "video_count": g["videos"],
                "total_views": g["views"],
                "avg_views": avg_vw,
                "viral_rate_pct": viral_rate,
                "est_rpm_de_usd": est_rpm,
                "is_goldmine": ch_cnt <= 3 and (avg_vw >= 500 or viral_rate >= 20.0),
            }
            sub_niche_matrix.append(row_item)
            if row_item["is_goldmine"]:
                untapped_goldmines.append(row_item)

        sub_niche_matrix.sort(key=lambda x: (x["avg_views"], x["viral_rate_pct"]), reverse=True)

        # 3. Radar Chống Tự Dẫm Chân Nhau (Anti-Cannibalization)
        # 3a. So sánh trùng lặp Caption giữa các kênh khác nhau (lấy tối đa 180 video có chữ để chạy < 5ms)
        titled_vids = [v for v in videos if len(v["title"]) >= 18][:180]
        shingle_cache = [(v, tm.caption_shingles(v["title"])) for v in titled_vids]
        duplicate_captions: list[dict] = []
        seen_pairs: set[tuple[int, int]] = set()
        for i in range(len(shingle_cache)):
            va, sa = shingle_cache[i]
            if len(sa) < 3:
                continue
            for j in range(i + 1, len(shingle_cache)):
                vb, sb = shingle_cache[j]
                if va["channel_id"] == vb["channel_id"] or len(sb) < 3:
                    continue
                pair_key = (min(va["channel_id"], vb["channel_id"]), max(va["channel_id"], vb["channel_id"]))
                if pair_key in seen_pairs:
                    continue
                sim = len(sa & sb) / float(len(sa | sb))
                if sim >= 0.62:
                    seen_pairs.add(pair_key)
                    duplicate_captions.append({
                        "similarity_pct": int(round(sim * 100)),
                        "channel_a": {"id": va["channel_id"], "username": va["username"], "country": va["country"], "title": va["title"][:90]},
                        "channel_b": {"id": vb["channel_id"], "username": vb["username"], "country": vb["country"], "title": vb["title"][:90]},
                    })
                    if len(duplicate_captions) >= 12:
                        break
            if len(duplicate_captions) >= 12:
                break

        # 3b. Phát hiện Bão Cụm VPN Cùng Ngách (Nhiều kênh cùng categoryType dùng chung 1 vpn_config)
        vpn_niche_map: dict[tuple[str, int], list[dict]] = {}
        for ch in ch_map.values():
            if not ch["vpn_config"] or _is_inactive_status(ch["status"]):
                continue
            dom_cat = (ch["health"].get("dominant_category") or {}).get("id")
            if dom_cat and int(dom_cat) > 0:
                vpn_niche_map.setdefault((ch["vpn_config"], int(dom_cat)), []).append(ch)

        vpn_topic_clusters: list[dict] = []
        for (v_conf, cat_id), ch_list in vpn_niche_map.items():
            if len(ch_list) >= 2:
                vpn_topic_clusters.append({
                    "vpn_config": v_conf,
                    "category": tm.category_label(cat_id),
                    "channel_count": len(ch_list),
                    "channels": [{"id": x["id"], "username": x["username"], "country": x["country"]} for x in ch_list],
                    "advice": "Đổi chéo VPN với kênh khác ngách cùng quốc gia để mỗi IP chỉ nuôi 1 kênh/ngách (Stealth Topic-IP Isolation).",
                })
        vpn_topic_clusters.sort(key=lambda x: x["channel_count"], reverse=True)

        # 4. Máy Mô Phỏng Doanh Thu BKT (Creator Rewards RPM Simulator)
        qualified_views_ratio = 0.45  # Trung bình 45% tổng view của video >=60s là Qualified Views (>5s, không tua, từ FYP)
        est_earned_usd = 0.0
        missed_short_usd = 0.0
        short_viral_videos_count = 0

        for v in videos:
            if v["view_count"] < 1000:
                continue
            base_rpm = COUNTRY_BASE_RPM_USD.get(v["country"], 0.80)
            mult = CATEGORY_RPM_MULTIPLIER.get(v["category_type"] or 116, 1.0)
            eff_rpm = base_rpm * mult
            qual_views = v["view_count"] * qualified_views_ratio
            rev = (qual_views / 1000.0) * eff_rpm
            if v["duration"] >= 60:
                est_earned_usd += rev
            elif 0 < v["duration"] < 60:
                missed_short_usd += rev
                short_viral_videos_count += 1

        bkt_ready_count = sum(1 for ch in ch_map.values() if ch["status"] in ("BKT", "ĐÃ BKT") or ch["followers"] >= 10000)
        bkt_sprint_count = sum(1 for ch in ch_map.values() if 3000 <= ch["followers"] < 10000 and not _is_inactive_status(ch["status"]))
        monthly_projected_current = round(max(est_earned_usd, bkt_ready_count * 45.0), 2)
        monthly_projected_optimized = round(monthly_projected_current + missed_short_usd + (bkt_sprint_count * 65.0), 2)

        result = {
            "updated_at": int(now_f),
            "cached": False,
            "cache_age_sec": 0.0,
            "viral_dna": {
                "total_analyzed_videos": len(videos),
                "viral_videos_count": len(viral_vids),
                "viral_traits": viral_traits,
                "normal_traits": normal_traits,
                "winning_hours": winning_hours,
                "seed_videos": seed_videos,
            },
            "sub_niche_matrix": sub_niche_matrix[:12],
            "untapped_goldmines": untapped_goldmines[:6],
            "anti_cannibalization": {
                "duplicate_captions_count": len(duplicate_captions),
                "duplicate_captions": duplicate_captions,
                "vpn_topic_clusters_count": len(vpn_topic_clusters),
                "vpn_topic_clusters": vpn_topic_clusters[:10],
            },
            "rpm_simulator": {
                "bkt_ready_channels": bkt_ready_count,
                "bkt_sprint_channels": bkt_sprint_count,
                "estimated_earned_usd": round(est_earned_usd, 2),
                "missed_short_video_usd": round(missed_short_usd, 2),
                "short_viral_videos_count": short_viral_videos_count,
                "monthly_projected_current_usd": monthly_projected_current,
                "monthly_projected_optimized_usd": monthly_projected_optimized,
                "country_rpm_table": [
                    {"country": k, "base_rpm_usd": v, "tech_edu_rpm_usd": round(v * 1.25, 2)}
                    for k, v in COUNTRY_BASE_RPM_USD.items()
                ],
            },
        }
        if conn is None:
            _VIRAL_DNA_CACHE[db_key] = (now_f, result)
        return result
    finally:
        if conn is None:
            c.close()




def export_health_snapshot(
    conn: Optional[sqlite3.Connection] = None,
    now: Optional[float] = None,
) -> dict:
    """Ghi snapshot sức khoẻ / shadowban / xây kênh ra static/admin/data/channel_health.json để UI đọc tức thì."""
    import json
    from pathlib import Path

    now_ts = int(time.time() if now is None else now)
    hmap = channel_health_map(conn=conn, now=now_ts)
    summary = {
        "updated_at": now_ts,
        "total": len(hmap),
        "shadowban_total": sum(1 for v in hmap.values() if v.get("is_shadowbanned")),
        "shadowban_soaking": sum(1 for v in hmap.values() if v.get("health_state") == "shadowban_soaking"),
        "shadowban_active": sum(1 for v in hmap.values() if v.get("health_state") == "shadowban"),
        "healthy_total": sum(1 for v in hmap.values() if v.get("is_healthy")),
        "healthy_verified": sum(1 for v in hmap.values() if v.get("is_healthy") and v.get("verified_clean")),
        "healthy_new": sum(1 for v in hmap.values() if v.get("is_healthy") and not v.get("verified_clean")),
        "dead_total": sum(1 for v in hmap.values() if v.get("health_state") == "dead"),
        "trashed_total": sum(1 for v in hmap.values() if v.get("is_trashed")),
        "starved_total": sum(1 for v in hmap.values() if v.get("is_starved")),
        "recovery_total": sum(1 for v in hmap.values() if v.get("growth_stage") == "recovery"),
        "warmup_total": sum(1 for v in hmap.values() if v.get("growth_stage") == "warmup"),
        "ramp_up_total": sum(1 for v in hmap.values() if v.get("growth_stage") == "ramp_up"),
        "scale_bkt_total": sum(1 for v in hmap.values() if v.get("growth_stage") == "scale_bkt"),
        "viral_channels_total": sum(1 for v in hmap.values() if int(v.get("viral_1k_videos") or 0) > 0),
        "focused_niche_total": sum(1 for v in hmap.values() if v.get("niche_status") == "FOCUSED"),
        "drifting_niche_total": sum(1 for v in hmap.values() if v.get("niche_status") in ("DRIFTING", "UNCLASSIFIED")),
        "shop_ready_total": sum(1 for v in hmap.values() if v.get("shop_ready")),
        "reup_flagged_total": sum(1 for v in hmap.values() if int((v.get("meta_penalty") or {}).get("reup_suppressed") or 0) > 0),
        "audio_flagged_total": sum(1 for v in hmap.values() if int((v.get("meta_penalty") or {}).get("audio_copyright") or 0) > 0),
        "channels": {str(k): v for k, v in hmap.items()},
    }
    _HEALTH_MEM_CACHE[str(paths.DB_PATH)] = (time.time(), summary)
    target = Path(__file__).resolve().parent / "static" / "admin" / "data" / "channel_health.json"
    try:
        import tempfile
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=str(target.parent), prefix=".channel_health.", suffix=".tmp", delete=False) as tf:
            tf.write(json.dumps(summary, ensure_ascii=False))
            tmp_path = Path(tf.name)
        tmp_path.replace(target)
    except OSError:
        pass
    try:
        from bkt_web import channel_roles
        channel_roles.roles()
    except Exception:
        pass
    return summary


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python3 -m bkt_web.account_pacing")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("rest"); r.add_argument("--ids", required=True); r.add_argument("--days", type=float, default=SOAK_DAYS_DEFAULT); r.add_argument("--reason", default="")
    rl = sub.add_parser("release"); rl.add_argument("--ids", default=""); rl.add_argument("--all", action="store_true")
    q = sub.add_parser("quarantine"); q.add_argument("--days", type=float, default=SOAK_DAYS_DEFAULT); q.add_argument("--min-consecutive", type=int, default=2)
    sk = sub.add_parser("soak"); sk.add_argument("--ids", default=""); sk.add_argument("--max", type=int, default=50); sk.add_argument("--force", action="store_true")
    pc = sub.add_parser("pacing"); pc.add_argument("--ids", required=True); pc.add_argument("--mode", default="auto")
    sub.add_parser("optimize")
    sub.add_parser("export-health")
    sub.add_parser("list")
    a = ap.parse_args(argv)
    if a.cmd == "rest":
        ids = [int(x) for x in a.ids.split(",") if x.strip()]
        set_rest(ids, a.days, a.reason)
        export_health_snapshot()
        print(f"{len(ids)} acc nghỉ {a.days:g} ngày")
    elif a.cmd == "release":
        if a.all or not a.ids.strip():
            n = release(None, reslot=True)
        else:
            n = release([int(x) for x in a.ids.split(",") if x.strip()], reslot=True)
        export_health_snapshot()
        print(f"ok ({n} acc)")
    elif a.cmd == "quarantine":
        items = auto_quarantine_shadowbanned(days=a.days, min_consecutive=a.min_consecutive)
        export_health_snapshot()
        print(f"auto-quarantined {len(items)} acc ({a.days:g} ngày)")
    elif a.cmd == "soak":
        if a.ids.strip():
            ids = [int(x) for x in a.ids.split(",") if x.strip()]
            ok = sum(1 for cid in ids if soak_channel_on_vpn(cid).get("ok"))
            export_health_snapshot()
            print(f"soaked {ok}/{len(ids)} acc")
        else:
            res = soak_due_channels(max_channels=a.max, min_interval_sec=0 if a.force else SOAK_INTERVAL_SECONDS)
            print(f"due={res['due']} soaked={res['soaked']} errors={res['errors']}")
    elif a.cmd == "pacing":
        ids = [int(x) for x in a.ids.split(",") if x.strip()]
        set_pacing(ids, a.mode)
        export_health_snapshot()
        print(f"set pacing={a.mode} for {len(ids)} acc")
    elif a.cmd == "optimize":
        res = optimize_fleet()
        print(f"quarantined={res['quarantined_sb']} reslotted={res['reslotted_tasks']} starved={res['starved_channels']}")
    elif a.cmd == "export-health":
        s = export_health_snapshot()
        print(f"exported {s['total']} channels (shadowban={s['shadowban_total']}, healthy={s['healthy_total']}, starved={s['starved_total']})")
    else:
        c = _conn()
        try:
            now_ts = int(time.time())
            for cid, until, vconf, cnt, last_s in c.execute(
                "SELECT channel_id, until, COALESCE(vpn_config,''), COALESCE(soak_count,0), COALESCE(last_soaked_at,0) "
                "FROM channel_rest WHERE until > ? ORDER BY channel_id",
                (now_ts,),
            ).fetchall():
                print(cid, time.strftime("%Y-%m-%d %H:%M", time.localtime(until)), vconf, f"soaks={cnt}", f"last={last_s}")
        finally:
            c.close()


if __name__ == "__main__":
    main()
