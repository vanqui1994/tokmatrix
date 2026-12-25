"""Unit tests cho `bkt_web/tiktok_profile_ops.py` & các API `/api/channels/{id}/profile-ops/*` (không gọi TikTok thật)."""

from __future__ import annotations

import base64
import io
import sqlite3
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from bkt_web import paths, profile_session, tiktok_profile_ops
from bkt_web.routes import stats_routes


class TikTokProfileOpsTest(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        self.db_path = self.tmp_path / "test_profile_ops.db"
        self.avatar_dir = self.tmp_path / "channel_avatars"
        self.avatar_dir.mkdir(parents=True, exist_ok=True)

        conn = sqlite3.connect(self.db_path)
        conn.execute(
            """CREATE TABLE channels (
                id INTEGER PRIMARY KEY,
                username TEXT,
                nickname TEXT,
                country TEXT,
                original_country TEXT,
                note TEXT,
                vpn_config TEXT,
                cookie TEXT
            )"""
        )
        conn.execute(
            """CREATE TABLE channel_videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id INTEGER,
                video_id TEXT,
                category_type INTEGER,
                diversification_id INTEGER,
                view_count INTEGER,
                create_time INTEGER,
                shadowban_status TEXT
            )"""
        )
        conn.execute(
            "INSERT INTO channels VALUES (1, 'wissen_fun40', 'Wissen Fun', 'DE', 'DE', 'acc 1', 'de1.conf', 'enc_cookie_1')"
        )
        conn.execute(
            "INSERT INTO channels VALUES (2, 'korea_daily99', 'Korea Daily', 'KR', 'KR', 'acc 2', 'kr1.conf', 'enc_cookie_2')"
        )
        conn.execute(
            "INSERT INTO channel_videos (channel_id, video_id, category_type, diversification_id, view_count, create_time, shadowban_status) "
            "VALUES (1, 'v1', 116, 10035, 15000, 1700000000, 'NORMAL')"
        )
        conn.commit()
        conn.close()

        self.patcher_db = mock.patch.object(paths, "DB_PATH", self.db_path)
        self.patcher_av = mock.patch.object(tiktok_profile_ops, "AVATAR_DIR", self.avatar_dir)
        self.patcher_db.start()
        self.patcher_av.start()

        app = FastAPI()
        app.include_router(stats_routes.router)
        self.client = TestClient(app)

    def tearDown(self):
        self.patcher_av.stop()
        self.patcher_db.stop()
        self.tmp_dir.cleanup()

    def test_validate_tiktok_username_rules_and_collision(self):
        conn = sqlite3.connect(self.db_path)
        try:
            # Hợp lệ
            ok_res = tiktok_profile_ops.validate_tiktok_username("@wissen.kompass_de", conn=conn, exclude_channel_id=1)
            self.assertTrue(ok_res["ok"])
            self.assertEqual(ok_res["clean_username"], "wissen.kompass_de")

            # Kết thúc bằng dấu chấm -> lỗi
            dot_res = tiktok_profile_ops.validate_tiktok_username("wissen.de.", conn=conn)
            self.assertFalse(dot_res["ok"])

            # Toàn chữ số -> lỗi
            num_res = tiktok_profile_ops.validate_tiktok_username("12345678", conn=conn)
            self.assertFalse(num_res["ok"])

            # Trùng với kênh #2 trong hệ thống
            col_res = tiktok_profile_ops.validate_tiktok_username("korea_daily99", conn=conn, exclude_channel_id=1)
            self.assertFalse(col_res["ok"])
            self.assertEqual(col_res["collision_channel_id"], 2)

            # Chính kênh #2 giữ nguyên username của nó -> hợp lệ
            self_res = tiktok_profile_ops.validate_tiktok_username("korea_daily99", conn=conn, exclude_channel_id=2)
            self.assertTrue(self_res["ok"])
        finally:
            conn.close()

    def test_generate_channel_avatar_png_is_800x800_and_hash_unique(self):
        a1 = tiktok_profile_ops.generate_channel_avatar_png(
            channel_id=1,
            label_text="WissensKompass",
            country="DE",
            category_id=116,
            theme="neon_cyber",
            save_to_static=True,
        )
        a2 = tiktok_profile_ops.generate_channel_avatar_png(
            channel_id=2,
            label_text="WissensKompass",
            country="DE",
            category_id=116,
            theme="neon_cyber",
            save_to_static=True,
        )
        self.assertTrue(a1["ok"])
        self.assertEqual((a1["width"], a1["height"]), (800, 800))
        self.assertNotEqual(a1["sha256"], a2["sha256"])
        self.assertTrue((self.avatar_dir / "ch_1.png").exists())

        img = Image.open(io.BytesIO(a1["png_bytes"]))
        self.assertEqual(img.size, (800, 800))
        self.assertEqual(img.mode, "RGB")

    def test_normalize_uploaded_avatar_crops_square_800(self):
        src = Image.new("RGB", (400, 260), (40, 120, 200))
        buf = io.BytesIO()
        src.save(buf, format="JPEG")
        b64 = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        norm = tiktok_profile_ops.normalize_uploaded_avatar(b64, channel_id=1, save_to_static=True)
        self.assertTrue(norm["ok"])
        self.assertEqual((norm["width"], norm["height"]), (800, 800))
        out_img = Image.open(io.BytesIO(norm["png_bytes"]))
        self.assertEqual(out_img.size, (800, 800))

    def test_suggest_profile_identities_localized(self):
        conn = sqlite3.connect(self.db_path)
        try:
            res = tiktok_profile_ops.suggest_profile_identities(
                country="KR",
                category_id=116,
                current_username="korea_daily99",
                count=8,
                conn=conn,
                exclude_channel_id=2,
            )
            self.assertEqual(res["country"], "KR")
            self.assertEqual(len(res["suggestions"]), 8)
            for s in res["suggestions"]:
                self.assertNotEqual(s["username"], "wissen_fun40")
                self.assertTrue(tiktok_profile_ops.validate_tiktok_username(s["username"], conn=conn, exclude_channel_id=2)["ok"])
        finally:
            conn.close()

    def test_api_profile_ops_endpoints_staged_and_live(self):
        # 1. GET suggestions
        r_sug = self.client.get("/api/channels/1/profile-ops/suggestions")
        self.assertEqual(r_sug.status_code, 200)
        data_sug = r_sug.json()
        self.assertEqual(data_sug["channel_id"], 1)
        self.assertEqual(len(data_sug["suggestions"]), 8)

        # 2. POST generate-avatar
        r_av = self.client.post(
            "/api/channels/1/profile-ops/generate-avatar",
            json={"label_text": "FactLab DE", "theme": "emerald_science", "country": "DE"},
        )
        self.assertEqual(r_av.status_code, 200)
        self.assertTrue(r_av.json()["data_url"].startswith("data:image/png;base64,"))

        # 3. POST update (apply_live=False -> lưu nội bộ 0s)
        r_upd = self.client.post(
            "/api/channels/1/profile-ops/update",
            json={
                "new_username": "factlab.de",
                "new_nickname": "FaktenLabor DE",
                "new_bio": "Khoa học mỗi ngày",
                "avatar_theme": "neon_cyber",
                "apply_live": False,
            },
        )
        self.assertEqual(r_upd.status_code, 200)
        body_upd = r_upd.json()
        self.assertTrue(body_upd["ok"])
        self.assertEqual(body_upd["mode"], "staged_local")
        self.assertEqual(body_upd["username"], "factlab.de")
        self.assertEqual(body_upd["nickname"], "FaktenLabor DE")

        # 4. POST update (apply_live=True -> gọi qua channel_tiktok_session + update_tiktok_profile)
        @asynccontextmanager
        async def fake_session(_ch_id: int):
            yield "sessionid=abc123;", 25001, "DE"

        with mock.patch.object(stats_routes, "channel_tiktok_session", side_effect=fake_session), \
             mock.patch.object(
                 tiktok_profile_ops,
                 "update_tiktok_profile",
                 return_value={
                     "ok": True,
                     "avatar_updated": True,
                     "username_updated": True,
                     "nickname_updated": True,
                     "bio_updated": True,
                     "warnings": [],
                 },
             ) as mock_live:
            r_live = self.client.post(
                "/api/channels/1/profile-ops/update",
                json={
                    "new_username": "wissen.kompass.de",
                    "new_nickname": "WissensKompass DE",
                    "new_bio": "Wissen in 60s",
                    "avatar_theme": "luxury_gold",
                    "apply_live": True,
                },
            )
            self.assertEqual(r_live.status_code, 200)
            self.assertEqual(r_live.json()["mode"], "live_tiktok")
            self.assertEqual(r_live.json()["username"], "wissen.kompass.de")
            mock_live.assert_called_once()

    def test_update_tiktok_profile_handles_profile_busy(self):
        @asynccontextmanager
        async def busy_ctx(*_args, **_kwargs):
            raise profile_session.ProfileBusy("Profile kênh #1 đang mở bởi tay")
            yield

        fake_pw_cm = mock.MagicMock()
        fake_pw_cm.__aenter__ = mock.AsyncMock(return_value=mock.MagicMock())
        fake_pw_cm.__aexit__ = mock.AsyncMock(return_value=False)

        with mock.patch("playwright.async_api.async_playwright", return_value=fake_pw_cm), \
             mock.patch.object(profile_session, "scan_context", side_effect=busy_ctx):
            res = tiktok_profile_ops.update_tiktok_profile(
                channel_id=1,
                cookie="sessionid=test123;",
                socks_port=25001,
                current_username="wissen_fun40",
                new_username="wissen.new",
            )
            self.assertFalse(res["ok"])
            self.assertIn("Profile kênh #1 đang mở", res["error"])

    def test_separated_update_avatar_and_update_username_endpoints(self):
        @asynccontextmanager
        async def fake_session(_ch_id: int):
            yield "sessionid=abc123;", 25001, "DE"

        # Action 1: Chỉ đổi Avatar (không chạm tới Username trong DB)
        with mock.patch.object(stats_routes, "channel_tiktok_session", side_effect=fake_session), \
             mock.patch.object(
                 tiktok_profile_ops,
                 "update_tiktok_avatar",
                 return_value={
                     "ok": True,
                     "action_mode": "avatar",
                     "avatar_updated": True,
                     "username_updated": False,
                     "nickname_updated": False,
                     "bio_updated": False,
                     "warnings": [],
                 },
             ) as mock_av:
            r_av = self.client.post(
                "/api/channels/1/profile-ops/update-avatar",
                json={
                    "avatar_theme": "neon_cyber",
                    "avatar_label": "WF",
                    "avatar_subtitle": "DE STUDIO",
                    "apply_live": True,
                },
            )
            self.assertEqual(r_av.status_code, 200)
            data_av = r_av.json()
            self.assertEqual(data_av["action"], "avatar")
            self.assertEqual(data_av["mode"], "live_tiktok")
            self.assertEqual(data_av["username"], "wissen_fun40")
            mock_av.assert_called_once()

        # Action 2: Chỉ đổi Username, Nickname & Bio (không chạm tới Avatar)
        with mock.patch.object(stats_routes, "channel_tiktok_session", side_effect=fake_session), \
             mock.patch.object(
                 tiktok_profile_ops,
                 "update_tiktok_username",
                 return_value={
                     "ok": True,
                     "action_mode": "username",
                     "avatar_updated": False,
                     "username_updated": True,
                     "nickname_updated": True,
                     "bio_updated": True,
                     "warnings": [],
                 },
             ) as mock_un:
            r_un = self.client.post(
                "/api/channels/1/profile-ops/update-username",
                json={
                    "new_username": "wissen.fokus.de",
                    "new_nickname": "WissensFokus DE",
                    "new_bio": "Khoa học thú vị mỗi ngày",
                    "apply_live": True,
                },
            )
            self.assertEqual(r_un.status_code, 200)
            data_un = r_un.json()
            self.assertEqual(data_un["action"], "username")
            self.assertEqual(data_un["username"], "wissen.fokus.de")
            self.assertEqual(data_un["nickname"], "WissensFokus DE")
            mock_un.assert_called_once()

        # Khi live thất bại -> trả về HTTP 422 (không trả 502 để tránh Cloudflare nuốt lỗi JSON)
        with mock.patch.object(stats_routes, "channel_tiktok_session", side_effect=fake_session), \
             mock.patch.object(
                 tiktok_profile_ops,
                 "update_tiktok_avatar",
                 return_value={"ok": False, "error": "TikTok chưa xác nhận tải xong ảnh đại diện qua VPN."},
             ):
            r_err = self.client.post(
                "/api/channels/1/profile-ops/update-avatar",
                json={"avatar_theme": "neon_cyber", "apply_live": True},
            )
            self.assertEqual(r_err.status_code, 422)
            self.assertIn("TikTok chưa xác nhận", r_err.json()["detail"])


if __name__ == "__main__":
    unittest.main()

