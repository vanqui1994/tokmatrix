"""Nhịp đăng theo acc (owner 08/10): acc nghỉ không đăng, acc khởi động 1 bài/ngày cách ≥ 20 giờ; thiết bị riêng mỗi profile."""
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from bkt_web import account_pacing as ap, paths, profile_session


class PacingTest(unittest.TestCase):
    def setUp(self):
        self.db = Path(tempfile.mkdtemp()) / "c.db"
        c = sqlite3.connect(self.db)
        c.execute("CREATE TABLE channels(id INTEGER PRIMARY KEY, follower_count INT)")
        c.execute("CREATE TABLE upload_tasks(id INTEGER PRIMARY KEY, channel_id INT, status TEXT, schedule_time INT, started_at INT, uploaded_at INT)")
        c.executemany("INSERT INTO channels VALUES (?,?)", [(1, 0), (2, 5000)])
        c.commit(); c.close()
        p = mock.patch.object(paths, "DB_PATH", self.db); p.start(); self.addCleanup(p.stop)

    def test_rest_moves_queued_tasks_and_blocks_until_released(self):
        c = sqlite3.connect(self.db)
        c.execute("INSERT INTO upload_tasks VALUES (10, 2, 'QUEUED', ?, NULL, NULL)", (int(time.time()) + 60,)); c.commit()
        ap.set_rest([2], 14, "0 view")
        self.assertGreater(ap.rest_until(2), time.time() + 13 * 86400)
        self.assertGreater(c.execute("SELECT schedule_time FROM upload_tasks WHERE id=10").fetchone()[0], time.time() + 13 * 86400)
        self.assertGreater(ap.next_allowed(2, c), time.time())
        ap.release([2])
        self.assertEqual(ap.next_allowed(2, c), 0)

    def test_warming_account_posts_once_a_day_with_a_long_gap(self):
        c = sqlite3.connect(self.db)
        now = time.time()
        c.execute("INSERT INTO upload_tasks VALUES (11, 1, 'SUCCESS', 0, ?, ?)", (int(now - 3600), int(now - 3600))); c.commit()
        self.assertTrue(ap.is_warming(1)); self.assertFalse(ap.is_warming(2))
        self.assertEqual(ap.daily_limit(1, 6), 1); self.assertEqual(ap.daily_limit(2, 6), 6)
        self.assertGreaterEqual(ap.next_allowed(1, c, now), now + 18 * 3600)
        self.assertEqual(ap.next_allowed(2, c, now), 0)

    def test_auto_quarantine_shadowbanned_and_respects_post_rest_recovery(self):
        c = sqlite3.connect(self.db)
        c.execute("ALTER TABLE channels ADD COLUMN username TEXT DEFAULT ''")
        c.execute("UPDATE channels SET username='de_acc_1' WHERE id=1")
        c.execute("UPDATE channels SET username='de_acc_2' WHERE id=2")
        c.execute(
            "CREATE TABLE video_checks(task_id INT PRIMARY KEY, channel_id INT, status TEXT, shadowban INT, checked_at INT)"
        )
        now = int(time.time())
        # Channel 1: 2 consecutive shadowbanned videos + 1 queued task
        c.execute("INSERT INTO upload_tasks VALUES (21, 1, 'SUCCESS', 0, ?, ?)", (now - 7200, now - 7200))
        c.execute("INSERT INTO upload_tasks VALUES (22, 1, 'SUCCESS', 0, ?, ?)", (now - 3600, now - 3600))
        c.execute("INSERT INTO upload_tasks VALUES (23, 1, 'QUEUED', ?, 0, 0)", (now + 600,))
        c.execute("INSERT INTO video_checks VALUES (21, 1, 'OK', 1, ?)", (now - 7000,))
        c.execute("INSERT INTO video_checks VALUES (22, 1, 'OK', 1, ?)", (now - 3500,))
        # Channel 2: 1 shadowbanned followed by 1 clean video -> not quarantined
        c.execute("INSERT INTO upload_tasks VALUES (31, 2, 'SUCCESS', 0, ?, ?)", (now - 7200, now - 7200))
        c.execute("INSERT INTO upload_tasks VALUES (32, 2, 'SUCCESS', 0, ?, ?)", (now - 3600, now - 3600))
        c.execute("INSERT INTO video_checks VALUES (31, 2, 'OK', 1, ?)", (now - 7000,))
        c.execute("INSERT INTO video_checks VALUES (32, 2, 'OK', 0, ?)", (now - 3500,))
        c.commit()

        quarantined = ap.auto_quarantine_shadowbanned(min_consecutive=2, conn=c, now=now)
        self.assertEqual([q["channel_id"] for q in quarantined], [1])
        self.assertEqual(quarantined[0]["username"], "de_acc_1")
        self.assertEqual(quarantined[0]["days"], 1.0)
        self.assertEqual(ap.rest_until(1, c, now), now + 86400)
        self.assertEqual(ap.rest_until(2, c, now), 0)
        # Queued task 23 was shifted to after rest_until (24h)
        new_sched = c.execute("SELECT schedule_time FROM upload_tasks WHERE id=23").fetchone()[0]
        self.assertGreaterEqual(new_sched, quarantined[0]["until"])

        # Calling again while still resting does not re-quarantine
        self.assertEqual(ap.auto_quarantine_shadowbanned(min_consecutive=2, conn=c, now=now + 60), [])

        # After the 24h rest expires, old videos before `until` do not trigger re-quarantine
        after_rest = quarantined[0]["until"] + 3600
        self.assertEqual(ap.auto_quarantine_shadowbanned(min_consecutive=2, conn=c, now=after_rest), [])

    def test_soak_due_channels_uses_exact_vpn_and_resets_24h_on_vpn_change(self):
        from bkt_web import vpn_manager
        from bkt_web.security import SecretStore

        c = sqlite3.connect(self.db)
        c.execute("ALTER TABLE channels ADD COLUMN username TEXT DEFAULT ''")
        c.execute("ALTER TABLE channels ADD COLUMN country TEXT DEFAULT 'DE'")
        c.execute("ALTER TABLE channels ADD COLUMN vpn_config TEXT DEFAULT ''")
        c.execute("ALTER TABLE channels ADD COLUMN vpn_location TEXT DEFAULT ''")
        c.execute("ALTER TABLE channels ADD COLUMN cookie TEXT DEFAULT ''")
        enc_cookie = SecretStore(paths.SECRET_KEY_PATH).encrypt("sessionid=abc123456; store-country-code=de")
        c.execute(
            "UPDATE channels SET username='de_soak_1', country='DE', "
            "vpn_config='NordLive/de1544.nordvpn.com.conf', cookie=? WHERE id=1",
            (enc_cookie,),
        )
        c.commit()

        now = int(time.time())
        ap.set_rest([1], days=1.0, reason="shadowban 24h")

        class FakeResp:
            def __init__(self, status_code=200, payload=None):
                self.status_code = status_code
                self._payload = payload or {"message": "success", "data": {"username": "de_soak_1"}}

            def json(self):
                return self._payload

        class FakeSession:
            def __init__(self, port):
                self.port = port
                self.headers = {}
                self.cookies = {}
                self.urls = []

            def get(self, url, **kwargs):
                self.urls.append(url)
                return FakeResp(200)

            def close(self):
                pass

        sessions = []

        def make_sess(port):
            s = FakeSession(port)
            sessions.append(s)
            return s

        with mock.patch.object(
            vpn_manager,
            "start_wireguard_proxy",
            return_value={"socks_port": 19154, "socks5_url": "socks5://127.0.0.1:19154"},
        ) as start_vpn:
            res = ap.soak_due_channels(conn=c, now=now + 120, session_factory=make_sess)
            self.assertEqual(res["due"], 1)
            self.assertEqual(res["soaked"], 1)
            start_vpn.assert_called_once_with(1, "NordLive/de1544.nordvpn.com.conf", idle_ttl=600)
            self.assertTrue(res["details"][0]["cookie_live"])
            self.assertEqual(res["details"][0]["soak_count"], 1)

            # Calling again within 1h interval does not re-soak unless VPN changed
            res_skip = ap.soak_due_channels(conn=c, now=now + 300, session_factory=make_sess)
            self.assertEqual(res_skip["due"], 0)

            # If VPN config changes mid-soak, it immediately triggers a soak and extends until to now + 24h
            c.execute("UPDATE channels SET vpn_config='NordLive/de1085.nordvpn.com.conf' WHERE id=1")
            c.commit()
            later = now + 40000
            res_changed = ap.soak_due_channels(conn=c, now=later, session_factory=make_sess)
            self.assertEqual(res_changed["due"], 1)
            self.assertTrue(res_changed["details"][0]["vpn_changed_reset_24h"])
            self.assertEqual(ap.rest_until(1, c, later), later + 86400)

    def test_post_soak_recovery_and_channel_growth_readiness(self):
        c = sqlite3.connect(self.db)
        c.execute("ALTER TABLE channels ADD COLUMN status TEXT DEFAULT 'LIVE'")
        c.execute("ALTER TABLE channels ADD COLUMN country TEXT DEFAULT 'DE'")
        c.execute("ALTER TABLE channels ADD COLUMN original_country TEXT DEFAULT 'DE'")
        c.execute("ALTER TABLE channels ADD COLUMN vpn_config TEXT DEFAULT 'NordLive/de1544.nordvpn.com.conf'")
        c.execute("ALTER TABLE channels ADD COLUMN cookie_injected_at INT DEFAULT 1700000000")
        c.execute("ALTER TABLE channels ADD COLUMN view_count INT DEFAULT 25000")
        c.execute("ALTER TABLE channels ADD COLUMN video_count INT DEFAULT 12")
        c.commit()

        now = int(time.time())
        # Channel 2 (5000 followers) just finished 24h soak 2 hours ago -> in 48h post-soak recovery (1/day limit)
        c.execute(ap.SCHEMA)
        c.execute(
            "INSERT OR REPLACE INTO channel_rest(channel_id, until, reason, created_at) VALUES (2, ?, 'shadowban 24h', ?)",
            (now - 7200, now - 93600),
        )
        c.commit()
        self.assertTrue(ap.is_in_post_soak_recovery(2, c, now))
        self.assertEqual(ap.daily_limit(2, 6, c), 1)

        # Custom pacing override on channel 1
        ap.set_pacing([1], "steady_2", conn=c)
        self.assertEqual(ap.daily_limit(1, 6, c), 2)

        hmap = ap.channel_health_map(conn=c, now=now)
        self.assertEqual(hmap[2]["growth_stage"], "recovery")
        self.assertTrue(hmap[2]["is_starved"])
        self.assertIn("readiness_score", hmap[2])
        self.assertIn("home_hour_local", hmap[2])

    def test_vpn_schedule_collisions_and_fleet_build_audit(self):
        c = sqlite3.connect(self.db)
        c.execute("ALTER TABLE channels ADD COLUMN username TEXT DEFAULT ''")
        c.execute("ALTER TABLE channels ADD COLUMN status TEXT DEFAULT 'LIVE'")
        c.execute("ALTER TABLE channels ADD COLUMN country TEXT DEFAULT 'DE'")
        c.execute("ALTER TABLE channels ADD COLUMN original_country TEXT DEFAULT 'DE'")
        c.execute("ALTER TABLE channels ADD COLUMN vpn_config TEXT DEFAULT 'NordLive/de1544.nordvpn.com.conf'")
        c.execute("UPDATE channels SET username='de_acc_1', follower_count=6800 WHERE id=1")
        c.execute("UPDATE channels SET username='de_acc_2', follower_count=8200 WHERE id=2")
        now = int(time.time())
        # Two queued tasks sharing the same VPN config within 5 minutes of each other
        c.execute("INSERT INTO upload_tasks VALUES (101, 1, 'QUEUED', ?, 0, 0)", (now + 3600,))
        c.execute("INSERT INTO upload_tasks VALUES (102, 2, 'QUEUED', ?, 0, 0)", (now + 3900,))
        c.commit()

        cols = ap.detect_vpn_schedule_collisions(conn=c, min_gap_minutes=20)
        self.assertEqual(len(cols), 1)
        self.assertEqual(cols[0]["vpn_config"], "NordLive/de1544.nordvpn.com.conf")
        self.assertEqual(cols[0]["gap_minutes"], 5.0)

        res = ap.resolve_vpn_schedule_collisions(conn=c, min_gap_minutes=25)
        self.assertEqual(res["resolved_count"], 1)
        self.assertEqual(ap.detect_vpn_schedule_collisions(conn=c, min_gap_minutes=20), [])

        audit = ap.fleet_cache_and_build_audit(conn=c, now=now)
        self.assertEqual(audit["vpn_collision_count"], 0)
        self.assertEqual(len(audit["bkt_sprint_candidates"]), 2)
        self.assertGreaterEqual(audit["bkt_sprint_candidates"][0]["trust_score"], 50)

    def test_analyze_fleet_viral_dna_extracts_goldmines_and_duplicates(self):
        c = sqlite3.connect(self.db)
        c.execute("ALTER TABLE channels ADD COLUMN username TEXT DEFAULT ''")
        c.execute("ALTER TABLE channels ADD COLUMN status TEXT DEFAULT 'LIVE'")
        c.execute("ALTER TABLE channels ADD COLUMN country TEXT DEFAULT 'DE'")
        c.execute("ALTER TABLE channels ADD COLUMN original_country TEXT DEFAULT 'DE'")
        c.execute("ALTER TABLE channels ADD COLUMN vpn_config TEXT DEFAULT 'NordLive/de1.conf'")
        c.execute("UPDATE channels SET username='de_edu_1', follower_count=5500, vpn_config='NordLive/de1.conf' WHERE id=1")
        c.execute("UPDATE channels SET username='de_edu_2', follower_count=7200, vpn_config='NordLive/de2.conf' WHERE id=2")
        c.execute(
            "CREATE TABLE channel_videos(channel_id INT, video_id TEXT, title TEXT, view_count INT, "
            "like_count INT, comment_count INT, share_count INT, duration INT, create_time INT, "
            "category_type INT, diversification_id INT, meta_action TEXT, shadowban_status TEXT)"
        )
        now = int(time.time())
        c.execute(
            "INSERT INTO channel_videos VALUES (1, 'v1', 'Warum schlafen Menschen 8 Stunden am Tag? 3 Fakten #wissen', 12000, 900, 45, 30, 68, ?, 116, 10035, 'QUALIFIED_NORMAL', 'NORMAL')",
            (now - 86400,),
        )
        c.execute(
            "INSERT INTO channel_videos VALUES (2, 'v2', 'Warum schlafen Menschen 8 Stunden am Tag? 3 Fakten #lernen', 4500, 300, 12, 10, 42, ?, 116, 10035, 'QUALIFIED_NORMAL', 'NORMAL')",
            (now - 43200,),
        )
        c.commit()

        lab = ap.analyze_fleet_viral_dna(conn=c, now=now)
        self.assertEqual(lab["viral_dna"]["viral_videos_count"], 2)
        self.assertEqual(lab["viral_dna"]["viral_traits"]["question_hook_pct"], 100)
        self.assertEqual(len(lab["untapped_goldmines"]), 1)
        self.assertEqual(lab["anti_cannibalization"]["duplicate_captions_count"], 1)
        self.assertGreater(lab["rpm_simulator"]["estimated_earned_usd"], 0)
        self.assertGreater(lab["rpm_simulator"]["missed_short_video_usd"], 0)



    def test_drive_only_channel_respects_channel_rest_in_feed_picker(self):
        import threading
        from unittest import mock
        c = sqlite3.connect(self.db)
        c.execute("DROP TABLE channels"); c.execute("DROP TABLE upload_tasks")
        c.commit()
        from bkt_web import server as srv
        srv.DB_PATH = self.db
        srv.init_db()
        c.execute("ALTER TABLE channels ADD COLUMN raise_config TEXT DEFAULT ''")

        rc = '{"yt_url":"https://www.youtube.com/@1mincook/shorts","edit_preset":"keep_content_antidup"}'
        c.execute("INSERT INTO channels(id, cookie, country, status, raise_config) VALUES (1, 'c1', 'KR', 'BKT', ?)", (rc,))
        c.execute("INSERT INTO channels(id, cookie, country, status, raise_config) VALUES (2, 'c2', 'JP', 'CHƯA BKT', ?)", (rc,))
        c.commit()

        now = int(time.time())
        ap.set_rest([1], days=7, reason="paused_shadowban_audit")
        with mock.patch.object(srv, "_DRIVE_CC", ",KR,JP,"), \
             mock.patch.dict("os.environ", {"TOKMATRIX_PRIORITY_CHANNELS": "1"}, clear=False):
            picked = srv._pick_post_soak_feed_channel(c, now, set(), threading.Lock(), ahead=False)
            self.assertEqual(picked, 2)  # ch 1 (KR in channel_rest) skipped despite priority; ch 2 (JP clean) picked
            for i in range(10):
                c.execute("INSERT INTO upload_tasks(channel_id, video_path, status, created_at) VALUES (2, ?, 'DRIVE', ?)", (f"v{i}.mp4", now - 86400))
            c.commit()
            self.assertEqual(srv._pick_post_soak_feed_channel(c, now, set(), threading.Lock(), ahead=False), 0)  # ch 2 capped at 10 DRIVE backlog
        c.close()


class DeviceTest(unittest.TestCase):
    def test_each_channel_has_a_stable_device_and_profiles_differ(self):
        self.assertEqual(profile_session.device_for(7), profile_session.device_for(7))
        devices = {str(profile_session.device_for(i)) for i in range(60)}
        self.assertGreater(len(devices), 30)
        kw = profile_session.launch_kwargs({}, channel_id=7)
        self.assertEqual(kw["screen"], profile_session.device_for(7)["screen"])
        self.assertIn("Linux", profile_session.linux_user_agent("129.0.6668.58"))
        self.assertIn("Chrome/129.0.0.0", profile_session.linux_user_agent("129.0.6668.58"))


if __name__ == "__main__":
    unittest.main()


