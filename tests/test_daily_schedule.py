"""Fixed slots must gate execution, not merely suggest render times."""
import datetime as dt
import json
import sqlite3
import unittest
import tempfile
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from bkt_web import account_pacing as ap, paths

# server initializes its DB at import; never let tests migrate the local application DB.
with tempfile.TemporaryDirectory() as _import_db, mock.patch.object(paths, "DB_PATH", Path(_import_db) / "import.db"):
    from bkt_web import server
from bkt_web.autopilot import scheduler

SLOTS = ['07:00', '09:00', '12:00', '15:00', '19:00', '21:00']


def ts(value):
    return int(dt.datetime.fromisoformat(value).timestamp())


class ScheduleFixture(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(':memory:')
        self.addCleanup(self.c.close)
        self.c.executescript('''
            CREATE TABLE channels(id INTEGER PRIMARY KEY, country TEXT, raise_config TEXT, status TEXT);
            CREATE TABLE upload_tasks(id INTEGER PRIMARY KEY, channel_id INT, status TEXT,
                schedule_time INT DEFAULT 0, started_at INT DEFAULT 0, uploaded_at INT DEFAULT 0,
                created_at INT DEFAULT 0);
            CREATE TABLE channel_videos(channel_id INT, create_time INT, meta_action TEXT);
        ''')
        self.c.execute('INSERT INTO channels VALUES (272, "DE", ?, "LIVE")', (json.dumps({
            'daily_slots': SLOTS, 'schedule_timezone': 'Europe/Berlin', 'min_upload_gap_hours': 2}),))
        ap.set_pacing([272], 'turbo_6', conn=self.c)
        self.c.execute('UPDATE channel_pacing_prefs SET max_per_day=6,min_gap_hours=2')

    def check(self, current, expected):
        now = ts(current)
        got = ap.next_allowed(272, self.c, now)
        self.assertEqual(max(now, got), ts(expected))

    @staticmethod
    def config(key, default=None):
        return {'posting_hours': '[8,10,12,14,17,19]', 'gap_between_posts_minutes': '120',
                'videos_per_day_per_channel': '6', 'spread_posting_hours': 'true',
                'slot_jitter_minutes': '45'}.get(key, default)


class DailyScheduleTest(ScheduleFixture):
    def test_all_six_slots_allow_execution_within_fifteen_minutes(self):
        for hour in ('07', '09', '12', '15', '19', '21'):
            with self.subTest(hour=hour):
                self.check(f'2026-12-09T{hour}:00:00+01:00', f'2026-12-09T{hour}:00:00+01:00')
                self.check(f'2026-12-09T{hour}:14:59+01:00', f'2026-12-09T{hour}:14:59+01:00')

    def test_between_slots_skips_missed_without_catchup_and_rolls_next_day(self):
        for current, expected in [('07:15', '09:00'), ('08:30', '09:00'), ('10:00', '12:00'),
                                  ('13:00', '15:00'), ('16:00', '19:00'), ('20:00', '21:00')]:
            self.check(f'2026-12-09T{current}:00+01:00', f'2026-12-09T{expected}:00+01:00')
        self.check('2026-12-09T21:15:00+01:00', '2026-12-10T07:00:00+01:00')

    def test_occupied_slot_is_not_reused_but_queued_render_does_not_block_itself(self):
        self.c.execute('UPDATE channel_pacing_prefs SET min_gap_hours=0')
        self.c.execute('UPDATE channels SET raise_config=?', (json.dumps({'daily_slots': SLOTS}),))
        now = ts('2026-12-09T07:00:00+01:00')
        for status in ('SUCCESS', 'UPLOADING', 'NEEDS_CHECK', 'QUEUED', 'PENDING', 'FAILED'):
            with self.subTest(status=status):
                self.c.execute('DELETE FROM upload_tasks')
                self.c.execute('INSERT INTO upload_tasks(id,channel_id,status,schedule_time) VALUES (1,272,?,?)', (status, now))
                self.check('2026-12-09T07:00:00+01:00', '2026-12-09T09:00:00+01:00'
                           if status in ('SUCCESS', 'UPLOADING', 'NEEDS_CHECK') else '2026-12-09T07:00:00+01:00')

    def test_gap_and_rest_and_pending_review_are_aligned_not_bypassed(self):
        now = ts('2026-12-09T07:00:00+01:00')
        self.c.execute('INSERT INTO channel_rest(channel_id,until,created_at) VALUES (272,?,?)', (now+4*3600, now))
        self.check('2026-12-09T07:00:00+01:00', '2026-12-09T12:00:00+01:00')
        self.c.execute('DELETE FROM channel_rest')
        self.c.execute("INSERT INTO channel_videos VALUES (272,?, 'PENDING_REVIEW')", (now,))
        self.check('2026-12-09T07:00:00+01:00', '2026-12-09T15:00:00+01:00')
        self.c.execute('DELETE FROM channel_videos')
        self.c.execute("INSERT INTO upload_tasks(id,channel_id,status,uploaded_at) VALUES (1,272,'SUCCESS',?)", (now+30*60,))
        self.check('2026-12-09T09:00:00+01:00', '2026-12-09T12:00:00+01:00')

    def test_daily_cap_prevents_extra_uploads(self):
        self.c.execute('UPDATE channel_pacing_prefs SET max_per_day=1')
        now = ts('2026-12-09T07:00:00+01:00')
        self.c.execute("INSERT INTO upload_tasks(id,channel_id,status,uploaded_at) VALUES (1,272,'SUCCESS',?)", (now,))
        self.check('2026-12-09T12:00:00+01:00', '2026-12-10T07:00:00+01:00')

    def test_berlin_winter_summer_and_dst_days_use_local_clock(self):
        for current, expected in [('2026-12-09T05:59:00+00:00', '2026-12-09T06:00:00+00:00'),
                                  ('2026-07-09T04:59:00+00:00', '2026-07-09T05:00:00+00:00'),
                                  ('2026-03-29T04:59:00+00:00', '2026-03-29T05:00:00+00:00'),
                                  ('2026-10-25T05:59:00+00:00', '2026-10-25T06:00:00+00:00')]:
            self.check(current, expected)

    def test_invalid_config_fails_closed(self):
        for config in ({'daily_slots': []}, {'daily_slots': ['25:00']}, {'daily_slots': '07:00'},
                       {'daily_slots': ['7:00']}, {'daily_slots': SLOTS, 'schedule_timezone': 'Invalid/Zone'},
                       {'daily_slots': [None]}, {'daily_slots': SLOTS, 'min_upload_gap_hours': 'bad'}):
            with self.subTest(config=config):
                self.c.execute('UPDATE channels SET raise_config=?', (json.dumps(config),))
                now = ts('2026-12-09T07:00:00+01:00')
                self.assertGreater(ap.next_allowed(272, self.c, now), now)
                with mock.patch.object(scheduler.store, 'get_config', side_effect=self.config), mock.patch.object(scheduler.store, 'get_int', return_value=0):
                    self.assertEqual(scheduler.free_slots(272, now=now, conn=self.c), [])

    def test_scheduler_uses_exact_fixed_slots_no_jitter_and_reserves_queued(self):
        now = ts('2026-12-09T06:00:00+01:00')
        with mock.patch.object(scheduler.store, 'get_config', side_effect=self.config), mock.patch.object(scheduler.store, 'get_int', return_value=0):
            got = scheduler.free_slots(272, now=now, conn=self.c)
            self.assertEqual(got[:6], [ts(f'2026-12-09T{s}:00+01:00') for s in SLOTS])
            self.c.execute("INSERT INTO upload_tasks(id,channel_id,status,schedule_time) VALUES (1,272,'QUEUED',?)", (got[0],))
            self.assertEqual(scheduler.free_slots(272, now=now, conn=self.c)[0], ts('2026-12-09T09:00:00+01:00'))

    def test_country_timezone_fallback_and_no_config_regression(self):
        self.c.execute('UPDATE channels SET raise_config=?', (json.dumps({'daily_slots': SLOTS}),))
        self.check('2026-07-09T04:59:00+00:00', '2026-07-09T05:00:00+00:00')
        self.c.execute("UPDATE channels SET raise_config='{}'")
        self.assertEqual(ap.next_allowed(272, self.c, ts('2026-12-09T10:00:00+01:00')), 0)


class ServerFixedScheduleTest(ScheduleFixture):
    def setUp(self):
        super().setUp()
        import tempfile
        from pathlib import Path
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'test.db'
        self.c.commit()
        with sqlite3.connect(self.db) as dest:
            self.c.backup(dest)
        patch = mock.patch.object(ap.paths, 'DB_PATH', self.db)
        patch.start()
        self.addCleanup(patch.stop)

    def test_prerender_aligns_after_channel_gap_not_global_gap(self):
        import sys
        import threading
        import types
        from bkt_web import server
        now = ts('2026-12-09T09:30:00+01:00')
        last = ts('2026-12-09T09:00:00+01:00')
        for existing, expected in [('10:17', '12:00'), ('15:17', '19:00')]:
            with self.subTest(existing=existing):
                with sqlite3.connect(self.db) as c:
                    c.execute('DELETE FROM upload_tasks')
                    c.execute("INSERT INTO upload_tasks(id,channel_id,status,schedule_time,uploaded_at) VALUES (1,272,'SUCCESS',?,?)", (last,last))
                def render(**kwargs):
                    with sqlite3.connect(self.db) as c:
                        c.execute("INSERT INTO upload_tasks(id,channel_id,status,schedule_time,created_at) VALUES (2,272,'QUEUED',?,?)",
                                  (ts(f'2026-12-09T{existing}:00+01:00'),now))
                with mock.patch.object(server, 'DB_PATH', self.db), mock.patch.object(server.time, 'time', return_value=now), \
                        mock.patch.object(server, 'POST_SOAK_FEED_GAP_S', 5*3600), \
                        mock.patch.dict(sys.modules, {'ssmatool_win_features': types.SimpleNamespace(auto_reup_channel_to_accounts_sync=render)}):
                    server._execute_xeon_prerender(272, threading.Lock())
                with sqlite3.connect(self.db) as c:
                    got = c.execute('SELECT schedule_time, created_at FROM upload_tasks WHERE id=2').fetchone()
                want = ts(f'2026-12-09T{expected}:00+01:00')
                self.assertEqual(got, (want, want))

    def test_fixed_feed_defers_long_render_to_scheduler_and_preserves_queue(self):
        import sys
        import threading
        import types
        now = ts('2026-12-09T07:00:00+01:00')
        for config, immediate in [({'daily_slots': SLOTS}, False), ({}, True),
                                  ({'daily_slots_jst': ['07:00']}, False)]:
            with self.subTest(config=config):
                with sqlite3.connect(self.db) as c:
                    c.execute('UPDATE channels SET raise_config=?', (json.dumps(config),))
                    c.execute('DELETE FROM upload_tasks')
                    c.execute("INSERT INTO upload_tasks(id,channel_id,status,created_at) VALUES (1,272,'QUEUED',?)", (now-3600,))
                def render(**options):
                    with sqlite3.connect(self.db) as c:
                        if not options.get('keep_existing_queued'):
                            c.execute("UPDATE upload_tasks SET status='CANCELLED' WHERE id=1")
                        # Renderer finishes outside grace; only scheduler-owned work is safe.
                        c.execute('INSERT INTO upload_tasks(id,channel_id,status,created_at) VALUES (2,272,?,?)',
                                  ('SUCCESS' if options['publish_first_immediately'] else 'QUEUED',now+1800))
                    return {}
                with mock.patch.object(server, 'DB_PATH', self.db), mock.patch.object(server.time, 'time', return_value=now), \
                        mock.patch.dict(sys.modules, {'ssmatool_win_features': types.SimpleNamespace(auto_reup_channel_to_accounts_sync=render)}):
                    server._execute_post_soak_antidup_feed(272, {272}, threading.Lock())
                with sqlite3.connect(self.db) as c:
                    self.assertEqual(c.execute('SELECT status FROM upload_tasks WHERE id=2').fetchone()[0],
                                     'SUCCESS' if immediate else 'QUEUED')
                    if not immediate:
                        self.assertEqual(c.execute('SELECT status FROM upload_tasks WHERE id=1').fetchone()[0], 'QUEUED')

    def scheduler_once(self, now):
        import contextlib
        from bkt_web import server
        with contextlib.ExitStack() as stack:
            for obj, attr, kwargs in [
                (server, 'DB_PATH', {'new': self.db}),
                (server.time, 'time', {'return_value': now}),
                (server.SCHEDULER_STOP, 'wait', {'side_effect': [False, True]}),
                (server, 'upload_hold_active', {'return_value': False}),
                (server, '_due_daily_redroid_slot_channel', {'return_value': 0}),
                (server, '_xeon_prerender_room', {'return_value': 0}),
                (server, '_pick_post_soak_feed_channel', {'return_value': 0}),
            ]:
                stack.enter_context(mock.patch.object(obj, attr, **kwargs))
            stack.enter_context(mock.patch('concurrent.futures.ThreadPoolExecutor'))
            server.run_upload_scheduler()

    def queue_native(self, when="2026-12-09T10:17:00+01:00"):
        from pathlib import Path
        video = Path(self.tmp.name) / 'clip.mp4'
        video.write_bytes(b'test')
        with sqlite3.connect(self.db) as c:
            for decl in ['video_path TEXT', 'caption TEXT', 'hashtags TEXT', 'attempt_count INT DEFAULT 0',
                         'ai_generated INT DEFAULT 1', 'run_id TEXT', 'clicked_post_at INT DEFAULT 0', 'next_retry_at INT']:
                c.execute('ALTER TABLE upload_tasks ADD COLUMN ' + decl)
            ap.ensure_auto_upload_schema(c)
            c.execute("INSERT INTO upload_tasks(id,channel_id,status,schedule_time,video_path) VALUES (1,272,'QUEUED',?,?)",
                      (ts(when),str(video)))
    def test_native_future_off_grid_is_aligned_and_correct_slot_is_stable(self):
        self.queue_native()
        now = ts('2026-12-09T08:00:00+01:00')
        self.scheduler_once(now)
        with sqlite3.connect(self.db) as c:
            self.assertEqual(c.execute('SELECT status,schedule_time FROM upload_tasks WHERE id=1').fetchone(),
                             ('QUEUED', ts('2026-12-09T12:00:00+01:00')))
        for tick in [now, ts('2026-12-09T11:39:59+01:00'), ts('2026-12-09T11:40:01+01:00')]:
            self.scheduler_once(tick)
            with sqlite3.connect(self.db) as c:
                self.assertEqual(c.execute('SELECT status,schedule_time FROM upload_tasks WHERE id=1').fetchone(),
                                 ('QUEUED', ts('2026-12-09T12:00:00+01:00')))
        self.scheduler_once(ts('2026-12-09T12:00:00+01:00'))
        with sqlite3.connect(self.db) as c:
            self.assertEqual(c.execute('SELECT status,schedule_time FROM upload_tasks WHERE id=1').fetchone(),
                             ('UPLOADING', ts('2026-12-09T12:00:00+01:00')))

    def test_paused_channel_is_not_claimed_by_scheduler(self):
        self.queue_native("2026-12-09T07:00:00+01:00")
        with sqlite3.connect(self.db) as c:
            ap.set_channel_auto_upload(272, False, c)
        self.scheduler_once(ts('2026-12-09T07:00:00+01:00'))
        with sqlite3.connect(self.db) as c:
            self.assertTrue(ap.is_channel_auto_upload_paused(272, c))
            self.assertEqual(c.execute("SELECT status FROM upload_tasks WHERE id=1").fetchone()[0], "QUEUED")

    def test_deferred_vpn_retries_shortly_for_fixed_slots_and_keeps_25m_for_unconfigured(self):
        from bkt_web import server
        now = ts('2026-12-09T07:05:00+01:00')
        with sqlite3.connect(self.db) as c:
            c.execute("INSERT INTO channels VALUES (999, 'DE', '{}', 'LIVE')")
            fixed_retry, fixed_msg = server._deferred_vpn_retry(272, "Đang dùng đủ 5 slot NordVPN", conn=c, now=now)
            legacy_retry, legacy_msg = server._deferred_vpn_retry(999, "Đang dùng đủ 5 slot NordVPN", conn=c, now=now)
        self.assertEqual(fixed_retry, now + 30)
        self.assertIn("Hoãn 30 giây", fixed_msg)
        self.assertEqual(legacy_retry, now + 1500)
        self.assertIn("Hoãn 25 phút", legacy_msg)

    def test_scheduler_deferred_vpn_stays_within_fixed_slot_grace_and_retries(self):
        import contextlib
        import sys
        import threading
        import types
        from bkt_web import server, tiktok_creator_toolkit, tiktok_publisher
        self.queue_native("2026-12-09T07:00:00+01:00")
        t0 = ts('2026-12-09T07:00:00+01:00')
        t1 = ts('2026-12-09T07:05:00+01:00')

        async def fake_publish(**kwargs):
            return {"success": False, "deferred_vpn": True, "error": "Đang dùng đủ 5 slot NordVPN"}

        fake_wf = types.SimpleNamespace(
            is_video_already_published_guard=lambda **kw: {"is_duplicate": False},
            ensure_video_antidup_v2=lambda p, **kw: p,
            format_cliffhanger_follow_caption=lambda cap, ctry, part=1: cap,
        )
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(server, 'DB_PATH', self.db))
            stack.enter_context(mock.patch.object(server, 'BASE_DIR', Path(self.tmp.name)))
            stack.enter_context(mock.patch.object(tiktok_publisher, 'publish_tiktok_video', side_effect=fake_publish))
            stack.enter_context(mock.patch.object(tiktok_creator_toolkit, 'mutate_video_fingerprint_for_channel', return_value={"ok": False}))
            stack.enter_context(mock.patch.dict(sys.modules, {'ssmatool_win_features': fake_wf}))
            stack.enter_context(mock.patch.object(server.time, 'time', return_value=t1))
            task = (1, 272, str(Path(self.tmp.name) / 'clip.mp4'), 'cap', '#tag', 0, 1, t0, '')
            with sqlite3.connect(self.db) as c:
                c.execute("ALTER TABLE upload_tasks ADD COLUMN error_message TEXT DEFAULT ''")
                c.execute("UPDATE upload_tasks SET status='UPLOADING', attempt_count=1 WHERE id=1")
            server._execute_single_upload_task(task, set(), threading.Lock())

        with sqlite3.connect(self.db) as c:
            st, sched, retry_at, attempts = c.execute(
                "SELECT status, schedule_time, next_retry_at, attempt_count FROM upload_tasks WHERE id=1"
            ).fetchone()
        self.assertEqual((st, sched, retry_at, attempts), ('QUEUED', t0, t1 + 30, 0))
        # At 07:05:30 (inside [07:00, 07:15) grace), scheduler claims the retried task instead of skipping to 09:00.
        self.scheduler_once(t1 + 30)
        with sqlite3.connect(self.db) as c:
            self.assertEqual(
                c.execute("SELECT status, schedule_time FROM upload_tasks WHERE id=1").fetchone(),
                ('UPLOADING', t0),
            )


if __name__ == '__main__':
    unittest.main()
