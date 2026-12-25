import asyncio
import json
import sqlite3
import sys
import tempfile
import types
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import ssmatool_win_features as wf
from bkt_web import notify, server, tele_commands as tc


class _FakeUrlResp:
    def __init__(self, final_url: str):
        self._url = final_url

    def geturl(self) -> str:
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _FakePage:
    def __init__(self):
        self.url = "about:blank"
        self.visited = []
        self.closed = False

    def on(self, event, cb):
        return None

    async def goto(self, url, **kw):
        self.url = url
        self.visited.append(url)

    async def wait_for_selector(self, *a, **kw):
        return None

    async def wait_for_timeout(self, ms):
        return None

    async def close(self):
        self.closed = True


class _FakeContext:
    def __init__(self, page):
        self._page = page
        self.pages = [page]
        self.init_scripts = []

    async def add_init_script(self, **kw):
        self.init_scripts.append(kw)

    async def new_page(self):
        return self._page

    async def cookies(self, *a, **kw):
        return [{"name": "sessionid", "value": "sid_ok"}]


class _FakeBrowser:
    def __init__(self, ctx):
        self.contexts = [ctx]
        self.closed = False

    async def close(self):
        self.closed = True


class _FakePlaywrightCM:
    def __init__(self, browser):
        self._browser = browser

    async def __aenter__(self):
        b = self._browser

        class _Chromium:
            async def connect_over_cdp(self, url):
                return b

        return types.SimpleNamespace(chromium=_Chromium())

    async def __aexit__(self, *a):
        return False


class TikTokFollowFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "bkt_channels.db"
        with sqlite3.connect(self.db) as c:
            c.execute(
                """
                CREATE TABLE channels (
                    id INTEGER PRIMARY KEY,
                    username TEXT,
                    nickname TEXT DEFAULT '',
                    cookie TEXT DEFAULT '',
                    country TEXT DEFAULT 'DE',
                    vpn_config TEXT DEFAULT '',
                    vpn_location TEXT DEFAULT '',
                    profile_dir TEXT DEFAULT '',
                    status TEXT DEFAULT 'CHƯA BKT'
                )
                """
            )
            c.executemany(
                "INSERT INTO channels (id, username, country, cookie, vpn_config, status) VALUES (?,?,?,?,?,?)",
                [
                    (209, "BeadLover", "DE", "sessionid=abc", "de/de1.conf", "BKT"),
                    (5, "dashuk", "GB", "sessionid=def", "gb/gb1.conf", "CHƯA BKT"),
                    (301, "kr_food", "KR", "sessionid=kr1", "kr/kr1.conf", "CHƯA BKT"),
                    (401, "vn_acc", "VN", "sessionid=vn1", "", "CHƯA BKT"),
                ],
            )
        self.sent = []
        self.ran = []

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_tiktok_target_channel_formats_and_shortlink(self):
        self.assertEqual(
            wf.parse_tiktok_target_channel("@chef.one"),
            {"username": "chef.one", "url": "https://www.tiktok.com/@chef.one"},
        )
        self.assertEqual(
            wf.parse_tiktok_target_channel("https://www.tiktok.com/@chef_two?lang=en"),
            {"username": "chef_two", "url": "https://www.tiktok.com/@chef_two"},
        )
        self.assertEqual(
            wf.parse_tiktok_target_channel("https://www.tiktok.com/@chef-three/video/7701626436037168387"),
            {"username": "chef-three", "url": "https://www.tiktok.com/@chef-three"},
        )
        self.assertEqual(wf.parse_tiktok_target_channel("https://youtube.com/@abc"), {"username": "", "url": ""})

        with mock.patch.object(
            urllib.request,
            "urlopen",
            return_value=_FakeUrlResp("https://www.tiktok.com/@chef_short?_t=8x"),
        ):
            self.assertEqual(
                wf.parse_tiktok_target_channel("https://vt.tiktok.com/ZSF12345/"),
                {"username": "chef_short", "url": "https://www.tiktok.com/@chef_short"},
            )

        with mock.patch.object(
            urllib.request,
            "urlopen",
            return_value=_FakeUrlResp("https://evil.example/@chef_short"),
        ):
            self.assertEqual(
                wf.parse_tiktok_target_channel("https://vt.tiktok.com/ZSF12345/"),
                {"username": "", "url": ""},
            )

    def test_kr_isolation_blocks_vps_chrome_follow(self):
        with mock.patch.object(wf, "DB_PATH", self.db), \
             mock.patch.dict("os.environ", {"TOKMATRIX_DRIVE_ONLY_COUNTRIES": "KR"}):
            res = asyncio.run(wf._async_follow_tiktok_target_single(301, "@target_user", {}))
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "KR_ISOLATED")
        self.assertIn("Xeon Redroid", res["error"])

    def test_vpn_mode_default_channel_for_de_and_explicit_none_guard(self):
        # Explicit vpn_mode='none' on DE still blocked with VPN_ERROR
        with mock.patch.object(wf, "DB_PATH", self.db), \
             mock.patch.object(wf, "HAS_BKT_WEB", False), \
             mock.patch.dict("os.environ", {"TOKMATRIX_DRIVE_ONLY_COUNTRIES": "KR"}):
            res_explicit = asyncio.run(
                wf._async_follow_tiktok_target_single(209, "@target_user", {"vpn_mode": "none"})
            )
        self.assertEqual(res_explicit["status"], "VPN_ERROR")
        self.assertIn("không Follow bằng IP Máy", res_explicit["error"])

        # Omitted vpn_mode on DE defaults to 'channel' (uses channel VPN instead of VPN_ERROR IP Máy)
        with mock.patch.object(wf, "DB_PATH", self.db), \
             mock.patch.object(wf, "HAS_BKT_WEB", True), \
             mock.patch.object(wf.vpn_manager, "SECRET_STORE", types.SimpleNamespace(decrypt=lambda s: s)), \
             mock.patch.object(wf.vpn_manager, "get_active_tunnel", return_value=None) as m_get, \
             mock.patch.object(wf.vpn_manager, "start_verified_wireguard_proxy", side_effect=RuntimeError("no wg")) as m_start, \
             mock.patch.object(wf.vpn_manager, "failover_regional_vpn", return_value=None), \
             mock.patch.dict("os.environ", {"TOKMATRIX_DRIVE_ONLY_COUNTRIES": "KR"}):
            res_default = asyncio.run(wf._async_follow_tiktok_target_single(209, "@target_user", {}))
        m_get.assert_called_once_with(209)
        m_start.assert_called_once_with(209, "de/de1.conf")
        self.assertEqual(res_default["status"], "VPN_ERROR")
        self.assertNotIn("IP Máy", res_default["error"])

    def test_no_captcha_bypass_aborts_cleanly_without_solver(self):
        fake_page = _FakePage()
        fake_ctx = _FakeContext(fake_page)
        fake_browser = _FakeBrowser(fake_ctx)
        fake_pw_mod = types.SimpleNamespace(async_playwright=lambda: _FakePlaywrightCM(fake_browser))

        with mock.patch.object(wf, "DB_PATH", self.db), \
             mock.patch.object(wf, "HAS_BKT_WEB", True), \
             mock.patch.object(wf.vpn_manager, "SECRET_STORE", types.SimpleNamespace(decrypt=lambda s: s)), \
             mock.patch.object(wf.vpn_manager, "get_active_tunnel", return_value={"socks_port": 10888}), \
             mock.patch.object(wf.vpn_manager, "build_persistent_cookie_list", return_value=[{"name": "sessionid", "value": "abc"}]), \
             mock.patch.object(wf.profile_factory, "resolve_profile_config", return_value={}), \
             mock.patch.object(wf.profile_factory, "chrome_launch_args", return_value=[]), \
             mock.patch.object(wf.profile_session, "get_resident_session", return_value={"cdp_port": 9222}), \
             mock.patch.object(wf.profile_session, "write_back", new=mock.AsyncMock()), \
             mock.patch.object(wf, "_has_tiktok_captcha", new=mock.AsyncMock(return_value=True)), \
             mock.patch.object(wf, "_solve_tiktok_slider_if_present", new=mock.AsyncMock()) as m_solver, \
             mock.patch.dict(sys.modules, {"playwright.async_api": fake_pw_mod}), \
             mock.patch.dict("os.environ", {"TOKMATRIX_DRIVE_ONLY_COUNTRIES": "KR"}):
            res = asyncio.run(wf._async_follow_tiktok_target_single(209, "https://www.tiktok.com/@chef_cap", {}))

        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "CAPTCHA_REQUIRED")
        self.assertEqual(res["target_username"], "chef_cap")
        m_solver.assert_not_called()
        self.assertEqual(fake_ctx.init_scripts, [])
        # Direct target navigation (no homepage warmup detour)
        self.assertEqual(fake_page.visited, ["https://www.tiktok.com/@chef_cap"])
        logs = wf.list_channel_follow_logs(channel_id=209, limit=10, db_path=self.db)
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0]["status"], "CAPTCHA_REQUIRED")
        self.assertEqual(logs[0]["target_username"], "chef_cap")

    def test_server_api_enforces_safe_single_follow_and_returns_logs(self):
        captured = {}

        def fake_sync(channel_id, target_input, config=None, log_cb=None):
            captured["channel_id"] = channel_id
            captured["target_input"] = target_input
            captured["config"] = dict(config or {})
            return {"ok": True, "status": "FOLLOWED", "channel_id": channel_id}

        with mock.patch.object(wf, "follow_tiktok_target_single_sync", side_effect=fake_sync):
            out = server.api_ninesnier_tiktok_follow_target(
                {
                    "channel_id": 209,
                    "target_input": "https://www.tiktok.com/@chef_ok",
                    "config": {
                        "no_captcha_bypass": False,
                        "like_video": True,
                        "save_video": True,
                        "comment_video": True,
                        "comments": "spam",
                    },
                }
            )
        self.assertTrue(out["ok"])
        self.assertEqual(captured["channel_id"], 209)
        self.assertTrue(captured["config"]["single_target_only"])
        self.assertTrue(captured["config"]["no_captcha_bypass"])
        self.assertFalse(captured["config"]["like_video"])
        self.assertFalse(captured["config"]["save_video"])
        self.assertFalse(captured["config"]["comment_video"])
        self.assertEqual(captured["config"]["comments"], "")
        self.assertTrue(captured["config"]["headless"])
        self.assertFalse(captured["config"]["watch_before_follow"])

        # Logs API
        wf.ensure_follow_campaign_schema(self.db)
        with sqlite3.connect(self.db) as c:
            c.execute(
                "INSERT INTO channel_follow_logs (channel_id, follower_username, target_username, status, detail, created_at) VALUES (?,?,?,?,?,?)",
                (209, "BeadLover", "chef_ok", "FOLLOWED", "ok", 1700000000),
            )
            c.execute(
                "INSERT INTO channel_follow_logs (channel_id, follower_username, target_username, status, detail, created_at) VALUES (?,?,?,?,?,?)",
                (5, "dashuk", "chef_other", "ALREADY_FOLLOWING", "already", 1700000005),
            )
        with mock.patch.object(wf, "DB_PATH", self.db):
            all_res = server.api_ninesnier_tiktok_follow_logs(channel_id=0, limit=10)
            ch_res = server.api_ninesnier_tiktok_follow_logs(channel_id=209, limit=10)
        self.assertEqual(len(all_res["logs"]), 2)
        self.assertEqual(all_res["logs"][0]["target_username"], "chef_other")
        self.assertEqual(len(ch_res["logs"]), 1)
        self.assertEqual(ch_res["logs"][0]["channel_id"], 209)

    def test_telegram_external_link_picker_callbacks_and_commands(self):
        cfg = {"token": "T", "chats": ["111"]}
        sent_payloads = []
        replies = []
        ran = []

        def handle(u, now=1010):
            return tc.handle_update(u, cfg, now, spawn=lambda f, *a: ran.append(a[2:]))

        with mock.patch.object(notify, "DB_PATH", self.db), \
             mock.patch.object(notify, "send_message", side_effect=lambda tok, ch, txt: replies.append((ch, txt))), \
             mock.patch.object(notify, "_api", return_value={"result": True}), \
             mock.patch.object(tc, "_send", side_effect=lambda tok, ch, pl, edit_id=None: sent_payloads.append((pl, edit_id))), \
             mock.patch.dict("os.environ", {"TOKMATRIX_DRIVE_ONLY_COUNTRIES": "KR"}):
            # 1) Internal channel link still triggers /gay
            u_int = {"update_id": 1, "message": {"text": "https://www.tiktok.com/@BeadLover", "chat": {"id": 111}, "date": 1000}}
            self.assertEqual(handle(u_int), "gay")
            self.assertEqual(ran[-1], ("gay", ["tiktok.com/@BeadLover"]))

            # 2) External channel link triggers follow_pick and excludes KR
            u_ext = {"update_id": 2, "message": {"text": "https://www.tiktok.com/@chef_external?lang=en", "chat": {"id": 111}, "date": 1000}}
            self.assertEqual(handle(u_ext), "follow_pick")
            pl = sent_payloads[-1][0]
            self.assertIn("@chef_external", pl["text"])
            kb_json = pl["reply_markup"]
            self.assertIn("#209", kb_json)
            self.assertNotIn("#301", kb_json)  # KR excluded
            kb = json.loads(kb_json)["inline_keyboard"]
            cb_data = kb[0][0]["callback_data"]
            self.assertTrue(cb_data.startswith("f:"))
            uid = cb_data.split(":")[1]

            # 3) Pick account #209 atomically pops pending and spawns follow; second tap rejected
            cb_pick = {"update_id": 3, "callback_query": {"id": "q1", "data": f"f:{uid}:209", "message": {"chat": {"id": 111}, "message_id": 50}}}
            self.assertEqual(handle(cb_pick), "follow")
            self.assertEqual(ran[-1], ("follow", ["209", "@chef_external"]))
            self.assertIsNone(handle(cb_pick))
            self.assertIn("hết hạn", sent_payloads[-1][0]["text"])

            # 4) /fl @target opens picker, cancel button clears state
            u_fl1 = {"update_id": 4, "message": {"text": "/fl @chef_two", "chat": {"id": 111}, "date": 1000}}
            self.assertEqual(handle(u_fl1), "follow_pick")
            uid2 = json.loads(sent_payloads[-1][0]["reply_markup"])["inline_keyboard"][0][0]["callback_data"].split(":")[1]
            cb_cancel = {"update_id": 5, "callback_query": {"id": "q2", "data": f"fc:{uid2}", "message": {"chat": {"id": 111}, "message_id": 51}}}
            self.assertEqual(handle(cb_cancel), "follow_cancel")
            self.assertIsNone(tc._get_follow_pending(uid2, "111"))

            # 5) /follow 209 <link> dispatches immediately; /follow without args returns follow_err
            u_fl2 = {"update_id": 6, "message": {"text": "/follow 209 https://www.tiktok.com/@chef_three", "chat": {"id": 111}, "date": 1000}}
            self.assertEqual(handle(u_fl2), "follow")
            self.assertEqual(ran[-1], ("follow", ["209", "https://www.tiktok.com/@chef_three"]))

            u_fl0 = {"update_id": 7, "message": {"text": "/follow", "chat": {"id": 111}, "date": 1000}}
            self.assertEqual(handle(u_fl0), "follow_err")

            # 6) cmd_follow formatting
            with mock.patch.object(wf, "follow_tiktok_target_single_sync", return_value={"ok": True, "status": "FOLLOWED", "username": "BeadLover", "target_username": "chef_three"}):
                self.assertIn("thành công", tc.cmd_follow(["209", "@chef_three"]))
            with mock.patch.object(wf, "follow_tiktok_target_single_sync", return_value={"ok": False, "status": "CAPTCHA_REQUIRED", "username": "BeadLover", "target_username": "chef_three"}):
                self.assertIn("CAPTCHA", tc.cmd_follow(["209", "@chef_three"]))

    def test_dedicated_follow_bot_handles_all_links_shorthand_and_logs(self):
        cfg = {"token": "FOLLOW_TOK", "chats": ["111"]}
        sent_payloads = []
        replies = []
        ran = []

        def handle_fb(u, now=1010):
            return tc.handle_follow_bot_update(u, cfg, now, spawn=lambda f, *a: ran.append(a[2:]))

        with mock.patch.object(notify, "DB_PATH", self.db), \
             mock.patch.object(wf, "DB_PATH", self.db), \
             mock.patch.object(notify, "send_message", side_effect=lambda tok, ch, txt: replies.append((ch, txt))), \
             mock.patch.object(notify, "_api", return_value={"result": True}), \
             mock.patch.object(tc, "_send", side_effect=lambda tok, ch, pl, edit_id=None: sent_payloads.append((pl, edit_id))), \
             mock.patch.dict("os.environ", {"TOKMATRIX_DRIVE_ONLY_COUNTRIES": "KR"}):
            # 1) Unknown chat ignored
            u_stranger = {"update_id": 10, "message": {"text": "@chef", "chat": {"id": 999}, "date": 1000}}
            self.assertIsNone(handle_fb(u_stranger))

            # 2) /start replies dedicated help
            u_start = {"update_id": 11, "message": {"text": "/start", "chat": {"id": 111}, "date": 1000}}
            self.assertEqual(handle_fb(u_start), "help")
            self.assertIn("@tok_follow_bot", replies[-1][1])

            # 3) Video link opens follow_pick for @ext_user (NOT dl!) with country filter buttons
            u_vid = {"update_id": 12, "message": {"text": "https://www.tiktok.com/@ext_user/video/7701626436037168387", "chat": {"id": 111}, "date": 1000}}
            self.assertEqual(handle_fb(u_vid), "follow_pick")
            pl = sent_payloads[-1][0]
            self.assertIn("@ext_user", pl["text"])
            self.assertIn(":0:DE", pl["reply_markup"])
            self.assertNotIn("#301", pl["reply_markup"])

            # 4) Internal channel link in follow bot still opens follow_pick (NOT /gay)
            u_int = {"update_id": 13, "message": {"text": "https://www.tiktok.com/@BeadLover", "chat": {"id": 111}, "date": 1000}}
            self.assertEqual(handle_fb(u_int), "follow_pick")
            self.assertIn("@BeadLover", sent_payloads[-1][0]["text"])

            # 5) Bare @username opens follow_pick
            u_bare = {"update_id": 14, "message": {"text": "@chef_bare", "chat": {"id": 111}, "date": 1000}}
            self.assertEqual(handle_fb(u_bare), "follow_pick")
            self.assertIn("@chef_bare", sent_payloads[-1][0]["text"])

            # 6) Shorthand "209 @chef_fast" triggers follow immediately
            u_fast = {"update_id": 15, "message": {"text": "209 @chef_fast", "chat": {"id": 111}, "date": 1000}}
            self.assertEqual(handle_fb(u_fast), "follow")
            self.assertEqual(ran[-1], ("follow", ["209", "@chef_fast"]))

            # 7) /logs dispatches and formats logs
            u_logs = {"update_id": 16, "message": {"text": "/logs", "chat": {"id": 111}, "date": 1000}}
            self.assertEqual(handle_fb(u_logs), "logs")
            self.assertEqual(ran[-1], ("logs", []))

            wf.ensure_follow_campaign_schema(self.db)
            with sqlite3.connect(self.db) as c:
                c.execute(
                    "INSERT INTO channel_follow_logs (channel_id, follower_username, target_username, status, detail, created_at) VALUES (?,?,?,?,?,?)",
                    (209, "BeadLover", "chef_fast", "FOLLOWED", "ok", 1700000010),
                )
            out_logs = tc.cmd_follow_logs([])
            self.assertIn("@chef_fast", out_logs)
            self.assertIn("FOLLOWED", out_logs)


if __name__ == "__main__":
    unittest.main()
