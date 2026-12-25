"""Targeted regression tests for the 2026-11-19 full-codebase audit fixes."""
from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx

from bkt_web import (
    account_pacing,
    ninesnier_parity,
    needs_check_verifier,
    server,
    tiktok_creator_toolkit,
    tiktok_dup_bot,
    transform_script,
    vpn_manager,
)
from bkt_web.autopilot import cleanup, scheduler, store
from bkt_web.routes import stats_routes


class SecurityAuditFixesTest(unittest.IsolatedAsyncioTestCase):
    async def test_nginx_forwarded_request_cannot_bypass_auth(self):
        with mock.patch.object(server.webauth, "has_credentials", return_value=True), \
             mock.patch.dict(os.environ, {"TOKMATRIX_LOCAL_NOAUTH": "1"}):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=server.app),
                base_url="http://tokmatrix.example.com",
            ) as client:
                r1 = await client.get(
                    "/api/v1/profiles",
                    headers={"X-Real-IP": "1.2.3.4", "X-Forwarded-For": "1.2.3.4"},
                )
                r2 = await client.get(
                    "/api/channels",
                    headers={"X-Real-IP": "1.2.3.4", "X-Forwarded-For": "1.2.3.4"},
                )
        self.assertEqual(r1.status_code, 401)
        self.assertEqual(r2.status_code, 401)

    def test_creator_video_path_blocks_traversal_and_secret_key(self):
        from fastapi import HTTPException

        secret_key = str((Path(server.BASE_DIR) / ".secret.key").resolve())
        with self.assertRaises(HTTPException) as ctx1:
            stats_routes._validate_creator_video_path(secret_key)
        self.assertEqual(ctx1.exception.status_code, 400)

        with self.assertRaises(HTTPException) as ctx2:
            stats_routes._validate_creator_video_path("/etc/passwd")
        self.assertEqual(ctx2.exception.status_code, 400)

    def test_autopilot_archive_vps_validation_blocks_injection(self):
        with self.assertRaises(ValueError):
            store.validate_config("archive_vps_host", "-oProxyCommand=id")
        with self.assertRaises(ValueError):
            store.validate_config("archive_vps_host", "host;rm -rf /")
        with self.assertRaises(ValueError):
            store.validate_config("archive_vps_dir", "/tmp/$(id)")
        with self.assertRaises(ValueError):
            store.validate_config("archive_vps_dir", "/tmp/../etc")
        self.assertEqual(store.validate_config("archive_vps_host", "root@1.2.3.4"), "root@1.2.3.4")
        self.assertEqual(store.validate_config("archive_vps_dir", "/opt/archive"), "/opt/archive")
        self.assertFalse(cleanup.backup_to_vps(Path("/tmp/x.mp4"), "slug", "-oProxyCommand=id", "/opt/archive"))

    def test_ninesnier_confine_path_blocks_outside_dirs(self):
        self.assertIsNone(ninesnier_parity._confine_path("/etc/passwd"))
        self.assertEqual(ninesnier_parity.studio_list_videos("/etc"), [])


class MediaAndPipelineFixesTest(unittest.TestCase):
    def test_photos_json_passes_through_fingerprint_mutator(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "album.mp4"
            p.write_bytes(b"placeholder")
            Path(f"{p}.photos.json").write_text('{"images": ["a.jpg"]}', encoding="utf-8")
            with mock.patch("subprocess.run", side_effect=AssertionError("must not invoke ffprobe/ffmpeg for photo pack")):
                res = tiktok_creator_toolkit.mutate_video_fingerprint_for_channel(str(p), channel_id=267)
        self.assertTrue(res["ok"])
        self.assertEqual(res.get("mode"), "photo_pack_passthrough")
        self.assertEqual(res["output_path"], str(p))

    def test_transform_validate_handles_null_at_and_narrow_blur_band(self):
        raw = {
            "content_box": [0, 0, 100, 100],
            "text_bands": [[96.9, 1.0], [15.0, 6.0]],  # 1st clamps below 4px (skipped), 2nd even >= 4
            "title": "Test",
            "segments": [
                {"type": "hero", "start": 0.0, "end": 2.0, "say": "intro"},
                {"type": "freeze", "at": None, "hold": 2.0, "say": "freeze with null at"},
                {"type": "step", "start": 2.0, "end": 5.0, "say": "step one"},
                {"type": "outro", "start": 5.0, "end": 8.0, "say": "done"},
            ],
        }
        info = {"w": 1080, "h": 1920, "duration": 10.0}
        out = transform_script.to_engine(raw, genre="cooking", country="KR", info=info)
        for py, bh in out["blur_bands"]:
            self.assertGreaterEqual(bh, 4)
            self.assertEqual(bh % 2, 0)
        self.assertGreaterEqual(len(out["segments"]), 4)

    def test_nord_conf_public_key_refresh_preserves_host(self):
        with tempfile.TemporaryDirectory() as td:
            conf = Path(td) / "de1018.nordvpn.com.udp.conf"
            conf.write_text(
                "[Interface]\nPrivateKey = AAAA\n[Peer]\nPublicKey = OLD_KEY=\nEndpoint = 1.2.3.4:51820\n",
                encoding="utf-8",
            )
            fake_payload = [
                {
                    "hostname": "de1018.nordvpn.com",
                    "station": "5.6.7.8",
                    "technologies": [
                        {"identifier": "wireguard_udp", "metadata": [{"name": "public_key", "value": "NEW_KEY="}]}
                    ],
                },
                {
                    "hostname": "de9999.nordvpn.com",
                    "station": "9.9.9.9",
                    "technologies": [
                        {"identifier": "wireguard_udp", "metadata": [{"name": "public_key", "value": "OTHER="}]}
                    ],
                },
            ]
            fake_resp = mock.Mock(status_code=200)
            fake_resp.json.return_value = fake_payload
            vpn_manager._NORD_WG_PK_CACHE.clear()
            with mock.patch.object(vpn_manager, "resolve_vpn_config", return_value=conf), \
                 mock.patch.object(vpn_manager.curl_requests, "get", return_value=fake_resp):
                st = vpn_manager._refresh_nord_conf_public_key("NordVPN_Germany/de1018.nordvpn.com.udp.conf")
            self.assertEqual(st, "refreshed")
            txt = conf.read_text(encoding="utf-8")
            self.assertIn("PublicKey = NEW_KEY=", txt)
            self.assertIn("PrivateKey = AAAA", txt)

            vpn_manager._NORD_WG_PK_CACHE.clear()
            fake_resp.json.return_value = [fake_payload[1]]  # de1018 retired
            with mock.patch.object(vpn_manager, "resolve_vpn_config", return_value=conf), \
                 mock.patch.object(vpn_manager.curl_requests, "get", return_value=fake_resp):
                st2 = vpn_manager._refresh_nord_conf_public_key("NordVPN_Germany/de1018.nordvpn.com.udp.conf")
            self.assertEqual(st2, "retired")

    def test_web_logout_two_channels_does_not_violate_unique_cookie(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "ch.db"
            c = sqlite3.connect(db)
            c.execute("CREATE TABLE channels (id INTEGER PRIMARY KEY, username TEXT, cookie TEXT UNIQUE, cookie_hash TEXT, session_state TEXT)")
            c.execute("INSERT INTO channels VALUES (1, 'u1', 'enc1', 'h1', 'ok')")
            c.execute("INSERT INTO channels VALUES (2, 'u2', 'enc2', 'h2', 'ok')")
            c.commit()
            c.close()
            r1 = ninesnier_parity.web_logout_channel(1, db_path=db)
            r2 = ninesnier_parity.web_logout_channel(2, db_path=db)
            self.assertTrue(r1["ok"] and r2["ok"])
            c = sqlite3.connect(db)
            rows = c.execute("SELECT id, cookie, session_state FROM channels ORDER BY id").fetchall()
            c.close()
            self.assertEqual(rows, [(1, None, "expired"), (2, None, "expired")])

    def test_reslot_does_not_monkey_patch_scheduler_used_times(self):
        orig = scheduler._used_times
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "ch.db"
            c = sqlite3.connect(db)
            c.execute("CREATE TABLE channels (id INTEGER PRIMARY KEY, country TEXT, follower_count INT DEFAULT 5000, status TEXT DEFAULT 'LIVE')")
            c.execute("CREATE TABLE upload_tasks (id INTEGER PRIMARY KEY, channel_id INT, status TEXT, schedule_time INT, started_at INT DEFAULT 0, uploaded_at INT DEFAULT 0)")
            c.execute("INSERT INTO channels VALUES (1, 'DE', 5000, 'LIVE')")
            c.execute("INSERT INTO upload_tasks VALUES (10, 1, 'QUEUED', 1900000000, 0, 0)")
            c.commit()
            with mock.patch.object(scheduler, "free_slots", wraps=scheduler.free_slots) as spy:
                with mock.patch.object(scheduler, "account_timezone", return_value=(scheduler.ZoneInfo("Europe/Berlin"), "DE", False)), \
                     mock.patch.object(account_pacing, "rest_until", return_value=0), \
                     mock.patch.object(account_pacing, "daily_limit", return_value=6), \
                     mock.patch.object(account_pacing, "min_gap_seconds", return_value=7200), \
                     mock.patch.object(store, "get_config", side_effect=lambda k, d="": d), \
                     mock.patch.object(store, "get_int", return_value=0):
                    account_pacing.reslot_channels([1], conn=c, now=1800000000)
                self.assertIs(scheduler._used_times, orig)
                self.assertTrue(spy.called)
                self.assertIn("exclude_task_ids", spy.call_args.kwargs)
            c.close()

    def test_kr_isolation_in_dup_bot_and_needs_check(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "ch.db"
            c = sqlite3.connect(db)
            c.executescript("""
                CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE channels (id INTEGER PRIMARY KEY, username TEXT, country TEXT);
                CREATE TABLE upload_tasks (id INTEGER PRIMARY KEY, channel_id INT, status TEXT, result_url TEXT,
                    uploaded_at INT, started_at INT DEFAULT 0, caption TEXT DEFAULT '', hashtags TEXT DEFAULT '',
                    clicked_post_at INT DEFAULT 1800000000, verify_attempts INT DEFAULT 0, next_verify_at INT DEFAULT 0,
                    verify_note TEXT DEFAULT '', published_video_id TEXT DEFAULT '');
            """)
            c.execute("INSERT INTO channels VALUES (1, 'kr_u', 'KR'), (2, 'de_u', 'DE')")
            c.execute("INSERT INTO upload_tasks (id, channel_id, status, result_url, uploaded_at) VALUES (1, 1, 'SUCCESS', 'https://www.tiktok.com/@kr_u/video/1', 100)")
            c.execute("INSERT INTO upload_tasks (id, channel_id, status, result_url, uploaded_at) VALUES (2, 2, 'SUCCESS', 'https://www.tiktok.com/@de_u/video/2', 100)")
            c.execute("INSERT INTO upload_tasks (id, channel_id, status, result_url, uploaded_at) VALUES (3, 1, 'NEEDS_CHECK', '', 0)")
            c.commit()
            with mock.patch.dict(os.environ, {"TOKMATRIX_DRIVE_ONLY_COUNTRIES": "KR"}):
                due = tiktok_dup_bot.due_tasks(c, now=100000)
                ch_due = tiktok_dup_bot.channels_due(c, now=100000)
                self.assertEqual([t["channel_id"] for t in due], [2])
                self.assertEqual([t["channel_id"] for t in ch_due], [2])
                with mock.patch.object(needs_check_verifier, "fetch_guest_fallback", side_effect=AssertionError("KR must not call guest fallback")):
                    needs_check_verifier.verify_once(3, db_path=db)
            c.close()

    def test_multi_downloader_failed_tunnel_blacklists_without_set_typeerror(self):
        from bkt_web import multi_downloader as md
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            pia = base / "bkt_web" / "vpn_configs" / "PIALive"
            pia.mkdir(parents=True)
            (pia / "gb_test.conf").write_text("[Interface]\n", encoding="utf-8")
            md._bad_dl_confs.clear()
            md._bad_dl_confs_ts.clear()
            md._tunnel["url"] = None
            md._tunnel["conf"] = None
            with mock.patch.object(md, "REPO", base), \
                 mock.patch.object(md, "ON_VPS", False), \
                 mock.patch("bkt_web.vpn_manager.start_wireguard_proxy", side_effect=RuntimeError("boom")):
                got = md._open_or_rotate_dl_vpn(force_rotate=False)
            self.assertIsNone(got)
            self.assertIn("PIALive/gb_test.conf", md._bad_dl_confs)
            self.assertIn("PIALive/gb_test.conf", md._bad_dl_confs_ts)


if __name__ == "__main__":
    unittest.main()
