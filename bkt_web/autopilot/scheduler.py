"""Chọn giờ đăng kế tiếp cho một TikTok acc theo giờ địa phương của acc."""
from __future__ import annotations

import datetime
import json
import time
from typing import Iterable, List, Optional
from zoneinfo import ZoneInfo

from . import store

try:
    from bkt_web.profile_factory import COUNTRY_TIMEZONES, FALLBACK_TIMEZONE
except ImportError:
    from profile_factory import COUNTRY_TIMEZONES, FALLBACK_TIMEZONE

# Task đã chiếm một lượt đăng của acc (đang chờ, đang đăng hoặc đã đăng).
SCHEDULE_COUNTED_STATUSES = ("QUEUED", "PENDING", "UPLOADING", "WAITING_RENDER", "SUCCESS", "NEEDS_CHECK")
LOOKAHEAD_DAYS = 7
MIN_LEAD_SECONDS = 300


def account_timezone(tiktok_id: int, conn=None) -> tuple:
    """(ZoneInfo, country, dùng_fallback) của acc theo quốc gia."""
    c = conn if conn is not None else store.channels_db()
    try:
        row = c.execute("SELECT country FROM channels WHERE id=?", (tiktok_id,)).fetchone()
    finally:
        if conn is None:
            c.close()
    country = (row[0] if row and row[0] else "").upper()
    return ZoneInfo(COUNTRY_TIMEZONES.get(country, FALLBACK_TIMEZONE)), country, country not in COUNTRY_TIMEZONES


def slot_offset_seconds(tiktok_id: int) -> int:
    """Lệch cố định theo acc (0..slot_jitter_minutes phút) để các acc không cùng đăng đúng HH:00.

    Cố định theo id nên mỗi acc luôn đăng vào cùng phút lẻ quen thuộc; worker đăng chạy tuần tự
    nên giãn ra còn giúp bài không dồn cục chờ nhau.
    """
    jitter = int(store.get_config("slot_jitter_minutes", "45") or 0)
    return ((int(tiktok_id) * 7919) % (jitter + 1)) * 60 if jitter > 0 else 0


def _used_times(
    tiktok_id: int,
    now: float,
    exclude_task_ids: Iterable[int] = (),
    conn=None,
) -> list:
    placeholders = ",".join("?" for _ in SCHEDULE_COUNTED_STATUSES)
    ex = {int(tid) for tid in exclude_task_ids}
    c = conn or store.channels_db()
    try:
        rows = c.execute(
            f"SELECT id, schedule_time FROM upload_tasks WHERE channel_id=? AND status IN ({placeholders}) "
            "AND schedule_time > ?",
            (tiktok_id, *SCHEDULE_COUNTED_STATUSES, int(now) - 2 * 86400),
        ).fetchall()
    finally:
        if conn is None:
            c.close()
    return [int(r[1]) for r in rows if r[1] and int(r[0]) not in ex]


def free_slots(
    tiktok_id: int,
    now: Optional[float] = None,
    extra_used: Iterable[int] = (),
    *,
    exclude_task_ids: Iterable[int] = (),
    conn=None,
) -> List[int]:
    """Mọi giờ đăng còn trống trong LOOKAHEAD_DAYS ngày tới, theo giờ địa phương của acc.

    `extra_used` là các slot đã giữ tạm (vd khi chạy thử nhiều job cho cùng một acc).
    """
    from bkt_web import account_pacing, daily_schedule
    if conn is None:
        from contextlib import closing
        with closing(store.channels_db()) as c:
            return free_slots(tiktok_id, now, extra_used, exclude_task_ids=exclude_task_ids, conn=c)
    if account_pacing.is_channel_inactive(tiktok_id, conn):
        return []
    try:
        fixed = daily_schedule.read(tiktok_id, conn)
    except ValueError:
        return []
    posting_hours = sorted(json.loads(store.get_config("posting_hours", "[8,10,12,14,17,19]")))
    gap_seconds = int(store.get_config("gap_between_posts_minutes", "120")) * 60
    max_videos = int(store.get_config("videos_per_day_per_channel", "6"))
    now = float(time.time() if now is None else now)
    # Đang giữ đăng (publish_hold_until): không cấp slot trước mốc, nếu không các task remake xếp trong lúc giữ
    # (Story Remake, Kuaishou) đều quá hạn và đăng dồn một lúc khi mốc hết.
    now = max(now, float(store.get_int("publish_hold_until")))
    # Nhịp theo acc (account_pacing): acc đang nghỉ không có slot trước khi hết nghỉ; acc khởi động (ít follower)
    # tối đa 1 bài/ngày, cách nhau ≥ 20 giờ.
    now = max(now, float(account_pacing.rest_until(tiktok_id, conn=conn)))
    max_videos = account_pacing.daily_limit(tiktok_id, max_videos, conn=conn)
    gap_seconds = account_pacing.min_gap_seconds(tiktok_id, gap_seconds, conn=conn)
    tz = fixed[0] if fixed else account_timezone(tiktok_id, conn=conn)[0]
    if fixed:
        gap_seconds = max(gap_seconds, fixed[2])
    used = _used_times(tiktok_id, now, exclude_task_ids=exclude_task_ids, conn=conn) + [int(t) for t in extra_used]
    offset = 0 if fixed else slot_offset_seconds(tiktok_id)

    hours = fixed[1] if fixed else posting_hours
    if not fixed and store.get_config("spread_posting_hours", "true") == "true" and hours:
        k = int(tiktok_id) % len(hours)  # "giờ nhà" của acc: các acc chia đều các khung thay vì dồn vào khung sớm nhất
        hours = hours[k:] + hours[:k]

    result: List[int] = []
    today = datetime.datetime.fromtimestamp(now, tz).date()
    for day_offset in range(LOOKAHEAD_DAYS):
        day = today + datetime.timedelta(days=day_offset)
        day_start = datetime.datetime.combine(day, datetime.time(0), tz).timestamp()
        day_end = datetime.datetime.combine(day + datetime.timedelta(days=1), datetime.time(0), tz).timestamp()
        taken = sum(1 for t in used if day_start <= t < day_end)
        for hour in hours:
            if taken >= max_videos:
                break
            clock = hour if fixed else datetime.time(int(hour) % 24)
            local = datetime.datetime.combine(day, clock, tz)
            candidate = int(local.timestamp()) + offset
            if fixed and datetime.datetime.fromtimestamp(candidate, tz).replace(tzinfo=None) != local.replace(tzinfo=None):
                continue
            if candidate <= now + MIN_LEAD_SECONDS or any(abs(candidate - t) < gap_seconds for t in used):
                continue
            result.append(candidate)
            used.append(candidate)  # các slot trả về cũng phải cách nhau đủ gap
            taken += 1
    return result  # theo thứ tự ưu tiên của acc (ngày tăng dần, trong ngày bắt đầu từ "giờ nhà")


def next_slot(tiktok_id: int, now: Optional[float] = None, extra_used: Iterable[int] = (), *, conn=None) -> Optional[int]:
    """Giờ đăng kế tiếp theo giờ địa phương của acc; None nếu 7 ngày tới đã kín.

    Tính bằng múi giờ IANA của quốc gia nên không phụ thuộc múi giờ của VPS và
    tự theo giờ mùa hè. Không bao giờ trả 0: publish_flow hiểu 0 là "đăng ngay".
    """
    slots = free_slots(tiktok_id, now, extra_used, conn=conn)
    return slots[0] if slots else None
