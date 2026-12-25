import json
import sqlite3
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from bkt_web import server

SRC = json.dumps({"yt_url": "https://www.youtube.com/@src/shorts", "preset": "keep_content_antidup"})


def make_db(path=":memory:"):
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE channels(id INTEGER PRIMARY KEY, status TEXT, raise_config TEXT, country TEXT);
        CREATE TABLE upload_tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, channel_id INT, status TEXT, created_at INT);
        CREATE TABLE channel_rest(channel_id INTEGER PRIMARY KEY, until INTEGER, reason TEXT, created_at INTEGER);
    """)
    return conn


class PickFeedChannelTest(unittest.TestCase):
    def setUp(self):
        server._POST_SOAK_FEED_INFLIGHT.clear()
        server._POST_SOAK_FEED_COOLDOWN.clear()
        self.now = int(time.time())
        self.conn = make_db()
        day = 86400
        self.conn.executemany("INSERT INTO channels VALUES (?,?,?,?)", [
            (300, "CHƯA BKT", SRC, "KR"),        # id cao, KR, vừa có bài 1 ngày trước
            (12, "CHƯA BKT", SRC, "DE"),         # chưa từng có bài
            (50, "CHƯA BKT", SRC, "GB"),         # có bài 3 ngày trước
            (60, "CHƯA BKT", SRC, "DE"),         # đang có bài QUEUED -> loại
            (70, "CHƯA BKT", "{}", "DE"),        # không có kênh nguồn -> loại
        ])
        self.conn.executemany("INSERT INTO upload_tasks(channel_id, status, created_at) VALUES (?,?,?)", [
            (300, "SUCCESS", self.now - day), (50, "SUCCESS", self.now - 3 * day), (60, "QUEUED", self.now - 3 * day),
        ])

    def pick(self):
        return server._pick_post_soak_feed_channel(self.conn, self.now, set(), threading.Lock())

    def test_never_posted_accounts_come_first_then_the_longest_waiting(self):
        self.assertEqual(self.pick(), 12)          # trước đây: KR id cao (#300) luôn thắng
        server._POST_SOAK_FEED_INFLIGHT.add(12)
        self.assertEqual(self.pick(), 50)
        server._POST_SOAK_FEED_COOLDOWN[50] = self.now + 3600
        self.assertEqual(self.pick(), 300)

    def test_all_zero_view_account_is_hidden_and_pacing_respected(self):
        self.conn.execute("UPDATE channels SET status='HẠN CHẾ ALL 0VIEW' WHERE id=12")
        with mock.patch.object(server.account_pacing, "next_allowed", side_effect=lambda cid, c, now: now + 3600 if cid == 50 else 0):
            self.assertEqual(self.pick(), 300)  # 12 bị ẩn, 50 chưa tới nhịp riêng

    def test_gap_between_posts_is_configurable(self):
        self.conn.execute("DELETE FROM channels WHERE id != 300")
        self.conn.execute("UPDATE upload_tasks SET created_at=? WHERE channel_id=300", (self.now - 13 * 3600,))
        with mock.patch.object(server, "POST_SOAK_FEED_GAP_S", 18 * 3600):
            self.assertEqual(self.pick(), 0)    # bài trước mới 13h: mặc định 18h chưa tới lượt
        with mock.patch.object(server, "POST_SOAK_FEED_GAP_S", 12 * 3600):
            self.assertEqual(self.pick(), 300)  # TOKMATRIX_REUP_FEED_GAP_HOURS=12: đủ 12h là có bài mới

    def test_include_shadowban_and_prioritize_followers_and_daily_cap(self):
        self.conn.execute("ALTER TABLE channels ADD COLUMN follower_count INT DEFAULT 0")
        self.conn.execute("ALTER TABLE channels ADD COLUMN session_state TEXT DEFAULT 'ok'")
        self.conn.execute("UPDATE channels SET status='HẠN CHẾ ALL 0VIEW', follower_count=50 WHERE id=12")
        self.conn.execute("UPDATE channels SET follower_count=17000 WHERE id=50")
        self.conn.execute("UPDATE channels SET follower_count=200 WHERE id=300")
        self.conn.execute("UPDATE upload_tasks SET created_at=? WHERE channel_id=300", (self.now - 7 * 3600,))
        with mock.patch.dict("os.environ", {"TOKMATRIX_INCLUDE_SHADOWBAN": "1", "TOKMATRIX_PRIORITIZE_FOLLOWERS": "1"}), \
                mock.patch.object(server, "POST_SOAK_FEED_GAP_S", 5 * 3600):
            # 300 (200 fl < 10k) đứng trước 12 (50 fl, shadowban vẫn được chọn) và 50 (17k >= 10k)
            self.assertEqual(self.pick(), 300)
            # Khi 300 đã đủ trần 4 bài/24h -> nhảy sang 12 (kênh shadowban đang có 50 fl)
            server.account_pacing.set_pacing([300], "turbo_4", conn=self.conn)
            for h in (10, 15, 20):
                self.conn.execute("INSERT INTO upload_tasks(channel_id, status, created_at) VALUES (300, 'SUCCESS', ?)", (self.now - h * 3600,))
            self.assertEqual(self.pick(), 12)
            # Session chết phải bị loại
            self.conn.execute("UPDATE channels SET session_state='expired' WHERE id=12")
            self.assertEqual(self.pick(), 50)

    def test_priority_turbo6_respects_3h_gap_and_6_per_day_cap(self):
        # 2026-11-30 12:00:00 UTC (ngoài khung nghỉ đêm 0-7h giờ Anh của turbo_6)
        self.now = 1796040000
        self.conn.execute("ALTER TABLE channels ADD COLUMN follower_count INT DEFAULT 0")
        self.conn.execute("ALTER TABLE channels ADD COLUMN session_state TEXT DEFAULT 'ok'")
        self.conn.execute("ALTER TABLE upload_tasks ADD COLUMN schedule_time INT DEFAULT 0")
        self.conn.execute("ALTER TABLE upload_tasks ADD COLUMN started_at INT DEFAULT 0")
        self.conn.execute("ALTER TABLE upload_tasks ADD COLUMN uploaded_at INT DEFAULT 0")
        self.conn.execute("DELETE FROM upload_tasks")
        self.conn.execute("UPDATE channels SET follower_count=17300 WHERE id=50")   # >=10k nhưng ưu tiên
        self.conn.execute("UPDATE channels SET follower_count=200 WHERE id=300")    # <10k turbo_4
        self.conn.execute("UPDATE channels SET follower_count=0 WHERE id=12")
        server.account_pacing.set_pacing([50], "turbo_6", conn=self.conn)
        server.account_pacing.set_pacing([300], "turbo_4", conn=self.conn)
        env = {"TOKMATRIX_PRIORITIZE_FOLLOWERS": "1", "TOKMATRIX_PRIORITY_CHANNELS": "50"}
        with mock.patch.dict("os.environ", env), mock.patch.object(server, "POST_SOAK_FEED_GAP_S", 5 * 3600):
            # 300 mới đăng 4.5h trước -> vẫn bị chặn bởi FEED_GAP 5h (4*5h <= 24h)
            t45 = self.now - int(4.5 * 3600)
            self.conn.execute(
                "INSERT INTO upload_tasks(channel_id, status, created_at, schedule_time, uploaded_at) VALUES (300, 'SUCCESS', ?, ?, ?)",
                (t45, t45, t45),
            )
            # 50 mới đăng 2h trước -> chưa đủ gap 3h của turbo_6 -> nhường cho 12
            t2 = self.now - 2 * 3600
            self.conn.execute(
                "INSERT INTO upload_tasks(channel_id, status, created_at, schedule_time, uploaded_at) VALUES (50, 'SUCCESS', ?, ?, ?)",
                (t2, t2, t2),
            )
            self.assertEqual(self.pick(), 12)
            # Đủ 3.5h -> 50 (turbo_6) được chọn ngay dù nhỏ hơn FEED_GAP 5h toàn cục
            t35 = self.now - int(3.5 * 3600)
            self.conn.execute("UPDATE upload_tasks SET created_at=?, schedule_time=?, uploaded_at=? WHERE channel_id=50", (t35, t35, t35))
            self.assertEqual(self.pick(), 50)
            # Đủ 6 bài trong 24h -> 50 dừng, chuyển sang 12
            for h in (7, 10, 13, 16, 19):
                ts = self.now - h * 3600
                self.conn.execute(
                    "INSERT INTO upload_tasks(channel_id, status, created_at, schedule_time, uploaded_at) VALUES (50, 'SUCCESS', ?, ?, ?)",
                    (ts, ts, ts),
                )
            self.assertEqual(self.pick(), 12)

    def test_seed_accounts_under_10_fl_rotate_fairly_and_ignore_future_terminal_created_at(self):
        self.conn.execute("ALTER TABLE channels ADD COLUMN follower_count INT DEFAULT 0")
        self.conn.execute("ALTER TABLE channels ADD COLUMN session_state TEXT DEFAULT 'ok'")
        self.conn.execute("DELETE FROM upload_tasks WHERE channel_id != 60")
        # 300: 25 FL (traction >= 10), 50: 6 FL (posted 6h ago), 12: 0 FL (starved 8d ago)
        self.conn.execute("UPDATE channels SET follower_count=25 WHERE id=300")
        self.conn.execute("UPDATE channels SET follower_count=6 WHERE id=50")
        self.conn.execute("UPDATE channels SET follower_count=0 WHERE id=12")
        self.conn.executemany(
            "INSERT INTO upload_tasks(channel_id, status, created_at) VALUES (?, 'SUCCESS', ?)",
            [
                (300, self.now + 30 * 86400),  # corrupt future created_at on finished task
                (50, self.now - 6 * 3600),
                (12, self.now - 8 * 86400),
            ],
        )
        with mock.patch.dict("os.environ", {"TOKMATRIX_PRIORITIZE_FOLLOWERS": "1"}), \
                mock.patch.object(server, "POST_SOAK_FEED_GAP_S", 5 * 3600):
            # 300 (>=10 FL) must not be deadlocked by corrupt future created_at on SUCCESS task
            self.assertEqual(self.pick(), 300)
            server._POST_SOAK_FEED_INFLIGHT.add(300)
            # Among <10 FL seed channels, starved 0-FL (#12, 8d ago) must beat 6-FL (#50, 6h ago)
            self.assertEqual(self.pick(), 12)
            server._POST_SOAK_FEED_INFLIGHT.add(12)
            self.assertEqual(self.pick(), 50)

    def test_fixed_schedule_channel_prepares_30m_ahead_of_next_slot(self):
        import datetime as dt
        fixed_rc = json.dumps({
            "yt_url": "https://www.youtube.com/@src/shorts",
            "preset": "keep_content_antidup",
            "daily_slots": ["07:00", "09:00"],
            "schedule_timezone": "Europe/Berlin",
            "min_upload_gap_hours": 2,
        })
        self.conn.execute("DELETE FROM channels")
        self.conn.execute("DELETE FROM upload_tasks")
        self.conn.execute("INSERT INTO channels VALUES (272, 'CHƯA BKT', ?, 'DE')", (fixed_rc,))
        self.conn.execute("INSERT INTO channels VALUES (50, 'CHƯA BKT', ?, 'DE')", (SRC,))
        # Unconfigured #50 still 20m away from pacing limit must wait until next_allowed <= now.
        with mock.patch.object(server.account_pacing, "next_allowed", side_effect=lambda cid, c, n: (
            int(dt.datetime.fromisoformat("2026-12-09T07:00:00+01:00").timestamp()) if cid == 272 else n + 1200
        )):
            self.now = int(dt.datetime.fromisoformat("2026-12-09T06:29:00+01:00").timestamp())
            self.assertEqual(self.pick(), 0)
            self.now = int(dt.datetime.fromisoformat("2026-12-09T06:35:00+01:00").timestamp())
            self.assertEqual(self.pick(), 272)


class FeedCooldownTest(unittest.TestCase):
    def run_feed(self, creates_task):
        server._POST_SOAK_FEED_COOLDOWN.clear()
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "ch.db"
            make_db(str(db)).close()

            def fake_reup(**kw):
                self.assertEqual(kw["videos_per_channel"], 1)
                if creates_task:
                    with sqlite3.connect(db) as c:
                        c.execute("INSERT INTO upload_tasks(channel_id, status, created_at) VALUES (7, 'QUEUED', ?)", (int(time.time()),))

            fake_mod = types.SimpleNamespace(auto_reup_channel_to_accounts_sync=fake_reup)
            with mock.patch.object(server, "DB_PATH", db), mock.patch.dict(sys.modules, {"ssmatool_win_features": fake_mod}):
                server._execute_post_soak_antidup_feed(7, {7}, threading.Lock())
        return server._POST_SOAK_FEED_COOLDOWN.get(7, 0)

    def test_run_without_any_post_rests_the_account(self):
        self.assertGreater(self.run_feed(creates_task=False), time.time() + 5 * 3600)

    def test_run_that_queued_a_post_does_not_rest(self):
        self.assertEqual(self.run_feed(creates_task=True), 0)


if __name__ == "__main__":
    unittest.main()
