"""Strict opt-in daily wall-clock slots, shared by planning and execution."""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import sqlite3
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bkt_web.profile_factory import COUNTRY_TIMEZONES, FALLBACK_TIMEZONE

GRACE_SECONDS = 15 * 60


def read(channel_id, conn):
    """None means legacy scheduling; malformed fixed schedules raise ValueError."""
    try:
        row = conn.execute('SELECT raise_config FROM channels WHERE id=?', (channel_id,)).fetchone()
    except sqlite3.OperationalError as exc:
        if str(exc) == 'no such column: raise_config':
            return None  # Legacy standalone schemas have no per-channel schedule.
        raise
    raw = row[0] if row and row[0] else '{}'
    try:
        config = json.loads(raw)
    except (ValueError, TypeError):
        if 'daily_slots' in str(raw):
            raise ValueError('Invalid fixed schedule JSON')
        return None
    if not isinstance(config, dict):
        return None
    key = 'daily_slots' if 'daily_slots' in config else 'daily_slots_jst'
    if key not in config:
        return None
    values = config[key]
    if not isinstance(values, list) or not values or any(
        not isinstance(v, str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', v) for v in values
    ):
        raise ValueError('daily_slots must be a nonempty list of HH:MM')
    if key == 'daily_slots_jst':
        zone = 'Asia/Tokyo'
    elif 'schedule_timezone' in config:
        zone = config['schedule_timezone']
    else:
        row = conn.execute('SELECT country FROM channels WHERE id=?', (channel_id,)).fetchone()
        zone = COUNTRY_TIMEZONES.get(str(row[0] or '').upper(), FALLBACK_TIMEZONE)
    try:
        tz = ZoneInfo(zone)
        gap = float(config.get('min_upload_gap_hours', 0))
        if not math.isfinite(gap) or gap < 0:
            raise ValueError('Invalid min_upload_gap_hours')
    except (ZoneInfoNotFoundError, TypeError, ValueError) as exc:
        raise ValueError('Invalid fixed schedule timezone or gap') from exc
    return tz, sorted({dt.time.fromisoformat(v) for v in values}), int(gap * 3600)


def slots(config, timestamp, days=8):
    tz, times, _ = config
    today = dt.datetime.fromtimestamp(timestamp, tz).date()
    for offset in range(days):
        day = today + dt.timedelta(days=offset)
        for clock in times:
            local = dt.datetime.combine(day, clock, tz)
            candidate = int(local.timestamp())
            # Skip nonexistent spring-forward times; fold=0 gives one slot on fall-back days.
            if dt.datetime.fromtimestamp(candidate, tz).replace(tzinfo=None) == local.replace(tzinfo=None):
                yield candidate


def align(config, timestamp):
    """Ceiling on the slot grid, with no jitter and no late/grace adjustment."""
    return next(t for t in slots(config, timestamp) if t >= timestamp)
