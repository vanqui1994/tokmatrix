import json
import sqlite3
import sys
import tempfile
import types
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from bkt_web import notify, tele_commands as tc

CFG = {"token": "T", "chats": ["111"]}


def upd(text, chat=111, date=1000):
    return {"update_id": 1, "message": {"text": text, "chat": {"id": chat}, "date": date}}


class TeleCommandsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db = Path(self.tmp.name) / "ch.db"
        with sqlite3.connect(db) as c:
            c.execute("CREATE TABLE channels(id INTEGER PRIMARY KEY, username TEXT)")
            c.executemany("INSERT INTO channels VALUES (?,?)", [(209, "BeadLover"), (5, "dashuk")])
        self.patches = [mock.patch.object(notify, "DB_PATH", db),
                        mock.patch.object(notify, "send_message", lambda tok, chat, text: self.sent.append((chat, text)))]
        for p in self.patches:
            p.start()
        self.sent, self.ran = [], []

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def handle(self, u, now=1010):
        return tc.handle_update(u, CFG, now, spawn=lambda f, *a: self.ran.append(a[2:]))

    def test_unknown_chat_and_old_message_ignored(self):
        self.assertIsNone(self.handle(upd("/gay 209", chat=999)))
        self.assertIsNone(self.handle(upd("/gay 209"), now=1000 + tc.MAX_AGE_S + 1))
        self.assertEqual((self.sent, self.ran), ([], []))

    def test_command_dispatched_with_args_and_bot_suffix(self):
        self.assertEqual(self.handle(upd("/gayvideo@MyBot 209 https://www.tiktok.com/@a/video/7701626436037168387")),
                         "gayvideo")
        self.assertEqual(self.ran, [("gayvideo", ["209", "https://www.tiktok.com/@a/video/7701626436037168387"])])
        self.assertIn("Đang chạy", self.sent[0][1])

    def test_pasted_links_run_channel_or_video_check(self):
        self.assertEqual(self.handle(upd("xem giúp https://www.tiktok.com/@BeadLover")), "gay")
        self.assertEqual(self.handle(upd("https://www.tiktok.com/@dashuk/video/7701626436037168387?lang=en")), "dl")
        self.assertEqual(self.handle(upd("/gayvideo https://www.tiktok.com/@dashuk/video/7701626436037168387")), "gayvideo")
        self.assertEqual(self.ran[0], ("gay", ["tiktok.com/@BeadLover"]))
        self.assertEqual(self.ran[1][1], "tiktok")
        self.assertEqual(self.ran[2][1][0], "tiktok.com/@dashuk")
        self.assertIsNone(self.handle(upd("chào bot")))
        self.assertEqual(tc.resolve_channel("https://www.tiktok.com/@beadlover?lang=de")["id"], 209)

    def test_acc_list_buttons_and_paging(self):
        with sqlite3.connect(notify.DB_PATH) as c:
            c.execute("ALTER TABLE channels ADD COLUMN country TEXT")
            c.execute("ALTER TABLE channels ADD COLUMN status TEXT")
            c.execute("UPDATE channels SET country='DE', status='BKT' WHERE id=209")
            c.execute("UPDATE channels SET country='GB', status='CHƯA BKT' WHERE id=5")
            c.executemany("INSERT INTO channels VALUES (?,?,?,?)",
                          [(900 + i, f"u{i}", "DE", "CHƯA BKT") for i in range(25)] + [(999, "dead", "DE", "DIE"), (998, "zero", "DE", "HẠN CHẾ ALL 0VIEW")])
        p = tc.acc_page()
        kb = json.loads(p["reply_markup"])["inline_keyboard"]
        self.assertIn("Acc hiện có: 27", p["text"])                       # DIE, all 0 view bị ẩn
        self.assertEqual(sum(len(r) for r in kb[:-1]), tc.PAGE)
        self.assertEqual(kb[-1], [{"text": "▶", "callback_data": "a:1:"}])
        self.assertIn("🎉#209 DE @BeadLover", json.dumps(kb, ensure_ascii=False))
        self.assertIn("Acc hiện có: 1", tc.acc_page("gb")["text"])
        cb = {"update_id": 2, "callback_query": {"id": "q", "data": "g:209", "message": {"chat": {"id": 111}, "message_id": 7}}}
        with mock.patch.object(notify, "_api", return_value={"result": True}):
            self.assertEqual(self.handle(cb), "gay")
            cb["callback_query"]["message"]["chat"]["id"] = 999                # nút bấm từ chat lạ: bỏ
            self.assertIsNone(self.handle(cb))
        self.assertEqual(self.ran, [("gay", ["209"])])

    def test_unknown_command_gets_help(self):
        self.assertEqual(self.handle(upd("/abc")), "help")
        self.assertIn("/checkid", self.sent[0][1])

    def test_resolve_channel_by_id_or_username(self):
        self.assertEqual(tc.resolve_channel("209")["username"], "BeadLover")
        self.assertEqual(tc.resolve_channel("@beadlover")["id"], 209)
        self.assertIsNone(tc.resolve_channel("@nobody"))

    def test_gay_formats_counts_and_items(self):
        fake = types.SimpleNamespace(scan_account_moderation_penalties=lambda cid: {
            "ok": True, "username": "BeadLover", "status_code": 0, "views_30d": 1234, "exit_ip": "1.2.3.4",
            "account_penalties": [], "posts_with_penalties": [
                {"item_id": "77", "reason": "Unoriginal <content>"},
                {"itemId": "88", "post_metadata": {"create_time": "11/10/2026 10:36 PM", "title": "Teil 1", "thumbnail": "x"}}]})
        studio = {"88": {"item_id": "88", "desc": "Teil 1 <b>", "create_time": "1000", "visibility": 1,
                         "play_count": "0", "like_count": "3", "comment_count": "0", "favorite_count": "1", "share_count": "0"}}
        with mock.patch.dict(sys.modules, {"bkt_web.ninesnier_parity": fake}), \
                mock.patch("bkt_web.ninesnier_parity", fake, create=True), \
                mock.patch.object(tc, "_studio_items", return_value=studio), \
                mock.patch.object(tc, "_channel_country", return_value="DE"):
            out = tc.cmd_gay(["209"])
        self.assertIn("Bài dính gậy: <b>2</b>", out)
        self.assertIn("77 · Unoriginal &lt;content&gt;", out)
        self.assertIn('href="https://www.tiktok.com/@BeadLover/video/88">Teil 1 &lt;b&gt;</a>', out)  # thẻ bài mới
        self.assertIn("🎯 <b>FYP Eligibility:</b> ❌ Not eligible", out)
        self.assertIn("└ 📊 👁 0 • ❤️ 3", out)
        self.assertIn("77 · Unoriginal &lt;content&gt;", out)      # bài cũ ngoài Studio: dòng gọn
        self.assertNotIn("thumbnail", out)

    def test_card_shadowban_only_for_public_zero_view_after_2h(self):
        base = {"create_time": "1000", "visibility": 1, "play_count": "0"}
        ch = {"username": "u"}
        with mock.patch.object(tc, "_dup_channels", return_value=0):
            self.assertIn("Shadow ban:</b> ⚠️ Yes", tc.card(ch, "1", base, False, "DE", now=1000 + 3 * 3600))
            self.assertIn("Shadow ban:</b> ✅ No", tc.card(ch, "1", base, False, "DE", now=1000 + 3600))
            self.assertIn("Shadow ban:</b> ✅ No", tc.card(ch, "1", {**base, "play_count": "5"}, False, "DE", now=9e9))
            self.assertIn("Đang duyệt", tc.card(ch, "1", {**base, "in_review": True}, False, "DE", now=9e9))
            self.assertIn("DE - Germany", tc.card(ch, "1", base, False, "DE", now=0))

    def test_dup_channels_counts_other_channels_with_same_source(self):
        with sqlite3.connect(notify.DB_PATH) as c:
            c.execute("CREATE TABLE used_video_ledger(source_video_id TEXT, channel_id INT, status TEXT, published_video_id TEXT)")
            c.executemany("INSERT INTO used_video_ledger VALUES (?,?,?,?)", [
                ("src", 209, "PUBLISHED", "900"), ("src", 5, "PUBLISHED", "901"), ("src", 6, "QUEUED", ""), ("x", 7, "PUBLISHED", "902")])
        self.assertEqual((tc._dup_channels("900"), tc._dup_channels("902"), tc._dup_channels("nope")), (1, 0, 0))

    def test_checkid_flags_own_channel_duplicate(self):
        fake = types.SimpleNamespace(check_tiktok_username_availability=lambda uid, cid: {
            "ok": True, "available": False, "source": "public_profile_probe", "existing_followers": 50})
        with mock.patch.dict(sys.modules, {"bkt_web.ninesnier_parity": fake}), \
                mock.patch("bkt_web.ninesnier_parity", fake, create=True):
            out = tc.cmd_checkid(["@dashuk"])
        self.assertIn("đã có người dùng", out)
        self.assertIn("Trùng kênh trong hệ thống: #5", out)

    def _setup_upload_db(self):
        with sqlite3.connect(notify.DB_PATH) as c:
            c.execute("ALTER TABLE channels ADD COLUMN country TEXT DEFAULT 'DE'")
            c.execute("ALTER TABLE channels ADD COLUMN status TEXT DEFAULT 'CHƯA BKT'")
            c.execute("ALTER TABLE channels ADD COLUMN cookie TEXT DEFAULT 'sessionid=abc'")
            c.execute("INSERT INTO channels (id, username, country, status, cookie) VALUES (301, 'kr_food', 'KR', 'CHƯA BKT', '')")
            c.execute("INSERT INTO channels (id, username, country, status, cookie) VALUES (302, 'nocookie', 'DE', 'CHƯA BKT', '')")
            c.execute("INSERT INTO channels (id, username, country, status, cookie) VALUES (303, 'deadch', 'DE', 'DIE', 'ck')")
            c.execute("""
                CREATE TABLE upload_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id INTEGER,
                    video_path TEXT,
                    caption TEXT DEFAULT '',
                    hashtags TEXT DEFAULT '',
                    schedule_time INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'PENDING',
                    result_url TEXT DEFAULT '',
                    error_message TEXT DEFAULT '',
                    created_at INTEGER DEFAULT 0,
                    uploaded_at INTEGER DEFAULT 0,
                    attempt_count INTEGER DEFAULT 0,
                    next_retry_at INTEGER DEFAULT 0,
                    started_at INTEGER DEFAULT 0,
                    ai_generated INTEGER DEFAULT 1,
                    run_id TEXT DEFAULT '',
                    video_slug TEXT DEFAULT ''
                )
            """)

    def test_video_caption_target_routing_and_exact_caption(self):
        self._setup_upload_db()
        # #209 + multi-line caption with hashtags preserved
        u1 = {
            "update_id": 10,
            "message": {
                "chat": {"id": 111},
                "date": 1000,
                "video": {"file_id": "fid1", "file_size": 1024},
                "caption": "#209 Mon ngon moi ngay #fyp #viral\nDong thu hai",
            },
        }
        self.assertEqual(self.handle(u1), "upload")
        self.assertEqual(self.ran[-1][0], 209)
        self.assertEqual(self.ran[-1][2], "Mon ngon moi ngay #fyp #viral\nDong thu hai")

        # Non-numeric #fyp must NOT be parsed as channel ID -> opens picker
        with mock.patch.object(tc, "_send") as m_send:
            u_hash = {
                "update_id": 11,
                "message": {
                    "chat": {"id": 111},
                    "date": 1000,
                    "video": {"file_id": "fid2", "file_size": 1024},
                    "caption": "#fyp #viral Hay qua",
                },
            }
            self.assertEqual(self.handle(u_hash), "upload_pick")
            self.assertIn("u:", m_send.call_args[0][2]["reply_markup"])

        # /up 209, @beadlover, bare 209, unknown /up 999, unknown @nobody
        for text, expected_cap in [
            ("/up 209 Hello #x", "Hello #x"),
            ("@beadlover Xin chao", "Xin chao"),
            ("209", ""),
            ("#209", ""),
            ("Mon ngon #fyp #209", "Mon ngon #fyp"),
            ("Dong 1\n#209\nDong 2", "Dong 1\nDong 2"),
        ]:
            u = {"update_id": 12, "message": {"chat": {"id": 111}, "date": 1000, "video": {"file_id": "f"}, "caption": text}}
            self.assertEqual(self.handle(u), "upload")
            self.assertEqual((self.ran[-1][0], self.ran[-1][2]), (209, expected_cap))

        with mock.patch.object(tc, "_send") as m_send:
            u_year = {"update_id": 15, "message": {"chat": {"id": 111}, "date": 1000, "video": {"file_id": "f"}, "caption": "Top 10 #2026"}}
            self.assertEqual(self.handle(u_year), "upload_pick")
            m_send.assert_called_once()

        u_bad = {"update_id": 13, "message": {"chat": {"id": 111}, "date": 1000, "video": {"file_id": "f"}, "caption": "/up 999 test"}}
        self.assertEqual(self.handle(u_bad), "upload_err")
        self.assertIn("Không thấy kênh", self.sent[-1][1])

        with mock.patch.object(tc, "_send") as m_send:
            u_mention = {"update_id": 14, "message": {"chat": {"id": 111}, "date": 1000, "video": {"file_id": "f"}, "caption": "@nobody hello"}}
            self.assertEqual(self.handle(u_mention), "upload_pick")
            m_send.assert_called_once()

    def test_video_picker_callbacks_atomic_pop_and_cancel(self):
        with sqlite3.connect(notify.DB_PATH) as c:
            c.execute("ALTER TABLE channels ADD COLUMN country TEXT DEFAULT 'DE'")
            c.execute("ALTER TABLE channels ADD COLUMN status TEXT DEFAULT 'CHƯA BKT'")
            c.executemany("INSERT INTO channels VALUES (?,?,?,?)", [(800 + i, f"v{i}", "DE", "CHƯA BKT") for i in range(25)])

        sent_payloads = []
        with mock.patch.object(tc, "_send", side_effect=lambda tok, ch, pl, edit_id=None: sent_payloads.append((pl, edit_id))), \
             mock.patch.object(notify, "_api", return_value={"result": True}):
            u_no_ch = {
                "update_id": 20,
                "message": {"chat": {"id": 111}, "date": 1000, "video": {"file_id": "fid_pick", "file_size": 2048}, "caption": "Clip hay"},
            }
            self.assertEqual(self.handle(u_no_ch), "upload_pick")
            kb = json.loads(sent_payloads[-1][0]["reply_markup"])["inline_keyboard"]
            first_cb = kb[0][0]["callback_data"]
            uid = first_cb.split(":")[1]
            self.assertEqual(kb[-1], [{"text": "❌ Huỷ", "callback_data": f"uc:{uid}"}])
            self.assertEqual(kb[-2], [{"text": "▶", "callback_data": f"up:{uid}:1:"}])

            # Pagination callback
            cb_page = {"update_id": 21, "callback_query": {"id": "q1", "data": f"up:{uid}:1:", "message": {"chat": {"id": 111}, "message_id": 9}}}
            self.assertEqual(self.handle(cb_page), "upload_page")
            self.assertEqual(sent_payloads[-1][1], 9)

            # First pick pops atomically; second click is rejected
            cb_pick = {"update_id": 22, "callback_query": {"id": "q2", "data": f"u:{uid}:209", "message": {"chat": {"id": 111}, "message_id": 9}}}
            self.assertEqual(self.handle(cb_pick), "upload")
            self.assertEqual(self.ran[-1][0], 209)
            self.assertEqual(self.ran[-1][2], "Clip hay")
            self.assertIsNone(self.handle(cb_pick))
            self.assertIn("hết hạn", sent_payloads[-1][0]["text"])

            # Cancel flow
            self.assertEqual(self.handle(u_no_ch), "upload_pick")
            uid2 = json.loads(sent_payloads[-1][0]["reply_markup"])["inline_keyboard"][0][0]["callback_data"].split(":")[1]
            cb_cancel = {"update_id": 23, "callback_query": {"id": "q3", "data": f"uc:{uid2}", "message": {"chat": {"id": 111}, "message_id": 10}}}
            self.assertEqual(self.handle(cb_cancel), "upload_cancel")
            self.assertIsNone(tc._get_pending(uid2, "111"))

    def test_reply_to_video_and_document_filtering(self):
        u_reply_keep = {
            "update_id": 30,
            "message": {
                "chat": {"id": 111},
                "date": 1000,
                "text": "#209",
                "reply_to_message": {"video": {"file_id": "f_rep"}, "caption": "Original #fyp"},
            },
        }
        self.assertEqual(self.handle(u_reply_keep), "upload")
        self.assertEqual((self.ran[-1][0], self.ran[-1][1]["file_id"], self.ran[-1][2]), (209, "f_rep", "Original #fyp"))

        u_reply_override = {
            "update_id": 31,
            "message": {
                "chat": {"id": 111},
                "date": 1000,
                "text": "#209 New cap",
                "reply_to_message": {"document": {"file_id": "f_mov", "file_name": "clip.mov", "mime_type": "application/octet-stream"}, "caption": "Old"},
            },
        }
        self.assertEqual(self.handle(u_reply_override), "upload")
        self.assertEqual((self.ran[-1][0], self.ran[-1][1]["file_id"], self.ran[-1][2]), (209, "f_mov", "New cap"))

        u_pdf = {
            "update_id": 32,
            "message": {"chat": {"id": 111}, "date": 1000, "document": {"file_id": "f_pdf", "file_name": "doc.pdf", "mime_type": "application/pdf"}, "caption": "#209"},
        }
        self.assertIsNone(self.handle(u_pdf))

    def test_download_tg_video_local_http_and_too_big(self):
        up_dir = Path(self.tmp.name) / "tele_uploads"
        with mock.patch.object(tc, "UPLOAD_DIR", up_dir):
            # 1. Local Bot API (--local) absolute file_path
            src_local = Path(self.tmp.name) / "bot_local.mp4"
            src_local.write_bytes(b"LOCAL_MP4_BYTES")
            with mock.patch.object(notify, "_api", return_value={"ok": True, "result": {"file_path": str(src_local)}}):
                out = tc._download_tg_video("T", {"file_id": "f1", "file_size": 15, "mime_type": "video/mp4"}, "aaaaaa")
            self.assertTrue(out.is_file())
            self.assertEqual(out.read_bytes(), b"LOCAL_MP4_BYTES")

            # 2. Cloud Bot API relative file_path -> HTTP streaming
            class _FakeResp:
                def __init__(self, data):
                    self._pos = 0
                    self._data = data
                def read(self, n=-1):
                    if n < 0:
                        chunk, self._pos = self._data[self._pos:], len(self._data)
                        return chunk
                    chunk = self._data[self._pos:self._pos + n]
                    self._pos += len(chunk)
                    return chunk
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    return False

            with mock.patch.object(notify, "_api", return_value={"ok": True, "result": {"file_path": "videos/file_0.mp4"}}), \
                 mock.patch.object(urllib.request, "urlopen", return_value=_FakeResp(b"HTTP_MP4_BYTES")):
                out2 = tc._download_tg_video("T", {"file_id": "f2", "file_size": 14, "mime_type": "video/mp4"}, "bbbbbb")
            self.assertEqual(out2.read_bytes(), b"HTTP_MP4_BYTES")

            # 3. File > 20 MB on cloud Bot API
            with mock.patch.object(notify, "_api", side_effect=notify.TelegramError("400 Bad Request: file is too big", permanent=True)):
                with self.assertRaises(RuntimeError) as ctx:
                    tc._download_tg_video("T", {"file_id": "f3", "file_size": 50_000_000}, "cccccc")
            self.assertIn("setup_telegram_local_api.sh", str(ctx.exception))

    def test_enqueue_telegram_video_vps_drive_and_validation(self):
        self._setup_upload_db()
        up_dir = Path(self.tmp.name) / "tele_uploads"
        up_dir.mkdir()
        dl_file = up_dir / "tg_raw.mp4"
        dl_file.write_bytes(b"RAW_VIDEO_DATA")

        with mock.patch.object(tc, "UPLOAD_DIR", up_dir), \
             mock.patch.object(tc, "_download_tg_video", return_value=dl_file) as m_dl, \
             mock.patch.dict("os.environ", {"TOKMATRIX_DRIVE_ONLY_COUNTRIES": "KR"}):
            # Missing cookie / DIE fail fast before downloading
            res_nocookie = tc.enqueue_telegram_video("T", 302, {"file_id": "x"}, "cap", "u1")
            self.assertIn("chưa có cookie", res_nocookie)
            res_die = tc.enqueue_telegram_video("T", 303, {"file_id": "x"}, "cap", "u2")
            self.assertIn("DIE", res_die)
            m_dl.assert_not_called()

            # Normal VPS channel (DE) -> QUEUED with exact caption, hashtags='', ai_generated=0, run_id='tg:...'
            res_de = tc.enqueue_telegram_video("T", 209, {"file_id": "x"}, "Line1\n#fyp #de", "abc111")
            self.assertIn("xếp đăng ngay", res_de)
            with sqlite3.connect(notify.DB_PATH) as c:
                row = c.execute("SELECT channel_id, video_path, caption, hashtags, status, ai_generated, run_id FROM upload_tasks WHERE run_id='tg:abc111'").fetchone()
            self.assertEqual(row, (209, str(dl_file), "Line1\n#fyp #de", "", "QUEUED", 0, "tg:abc111"))

            # Drive-only KR channel:
            # 1) Xeon Redroid returns POSTED_CLEAN -> SUCCESS, deletes local file, skips Drive
            fake_xr = types.SimpleNamespace(
                remote_redroid_upload=mock.MagicMock(return_value={
                    "ok": True, "phone": "kr_mod_10", "status": "POSTED_CLEAN", "verify_result": "CLEAN", "error": "", "posted_at": 1795589000,
                })
            )
            fake_wf = types.SimpleNamespace(push_video_to_drive=mock.MagicMock(return_value=True))
            with mock.patch.dict(sys.modules, {"bkt_web.xeon_render": fake_xr, "ssmatool_win_features": fake_wf}), \
                 mock.patch("bkt_web.xeon_render", fake_xr, create=True):
                res_kr_ok = tc.enqueue_telegram_video("T", 301, {"file_id": "x"}, "KR cap #food", "kr1111")
            self.assertIn("kr_mod_10", res_kr_ok)
            self.assertIn("CLEAN", res_kr_ok)
            fake_wf.push_video_to_drive.assert_not_called()
            self.assertFalse(dl_file.exists())
            with sqlite3.connect(notify.DB_PATH) as c:
                row_ok = c.execute("SELECT channel_id, caption, status, uploaded_at, run_id FROM upload_tasks WHERE run_id='tg:kr1111'").fetchone()
            self.assertEqual(row_ok, (301, "KR cap #food", "SUCCESS", 1795589000, "tg:kr1111"))

            # 2) Xeon Redroid hits CAPTCHA (PAUSED_VERIFY) -> NEEDS_CHECK
            dl_file.write_bytes(b"RAW_VIDEO_DATA")
            fake_xr_cap = types.SimpleNamespace(
                remote_redroid_upload=mock.MagicMock(return_value={
                    "ok": True, "phone": "kr_mod_10", "status": "PAUSED_VERIFY", "verify_result": "", "error": "CAPTCHA/Verify detected", "posted_at": 0,
                })
            )
            with mock.patch.dict(sys.modules, {"bkt_web.xeon_render": fake_xr_cap, "ssmatool_win_features": fake_wf}), \
                 mock.patch("bkt_web.xeon_render", fake_xr_cap, create=True):
                res_kr_cap = tc.enqueue_telegram_video("T", 301, {"file_id": "x"}, "KR cap", "kr3333")
            self.assertIn("CAPTCHA", res_kr_cap)
            with sqlite3.connect(notify.DB_PATH) as c:
                row_cap = c.execute("SELECT status FROM upload_tasks WHERE run_id='tg:kr3333'").fetchone()
            self.assertEqual(row_cap, ("NEEDS_CHECK",))
            self.assertTrue(dl_file.exists())

            # 3) Proven pre-send Xeon refusal -> KR Drive fallback; None is uncertain.
            dl_file.write_bytes(b"RAW_VIDEO_DATA")
            fake_xr_off = types.SimpleNamespace(remote_redroid_upload=mock.MagicMock(return_value={"ok": False, "safe_to_fallback": True, "status": "UNAVAILABLE"}))
            with mock.patch.dict(sys.modules, {"bkt_web.xeon_render": fake_xr_off, "ssmatool_win_features": fake_wf}), \
                 mock.patch("bkt_web.xeon_render", fake_xr_off, create=True):
                res_kr = tc.enqueue_telegram_video("T", 301, {"file_id": "x"}, "KR cap #food", "kr2222")
            self.assertIn("lên Drive", res_kr)
            fake_wf.push_video_to_drive.assert_called_once_with(301, str(dl_file), "KR cap #food", "")
            with sqlite3.connect(notify.DB_PATH) as c:
                row_kr = c.execute("SELECT channel_id, caption, hashtags, status, ai_generated, run_id FROM upload_tasks WHERE run_id='tg:kr2222'").fetchone()
            self.assertEqual(row_kr, (301, "KR cap #food", "", "DRIVE", 0, "tg:kr2222"))

    def test_server_execute_single_upload_task_tg_raw_skips_antidup_and_verify(self):
        import threading
        from bkt_web import server, tiktok_publisher

        raw_mp4 = Path(self.tmp.name) / "tg_clip.mp4"
        raw_mp4.write_bytes(b"EXACT_USER_BYTES")
        called = {}

        async def fake_publish(**kwargs):
            called.update(kwargs)
            return {"success": True, "result_url": "https://www.tiktok.com/@u/video/123456"}

        fake_wf = types.SimpleNamespace(
            is_video_already_published_guard=mock.MagicMock(),
            ensure_video_antidup_v2=mock.MagicMock(),
            format_cliffhanger_follow_caption=mock.MagicMock(),
            post_upload_wait_1min_verify_and_act=mock.MagicMock(),
            delete_uploaded_video_file=mock.MagicMock(side_effect=lambda p: Path(p).unlink(missing_ok=True)),
        )
        active = {209}
        lock = threading.Lock()
        task = (77, 209, str(raw_mp4), "Keep #exact\nCaption", "", 0, 0, 1000, "tg:abc123")
        with mock.patch.object(tiktok_publisher, "publish_tiktok_video", side_effect=fake_publish), \
             mock.patch.dict(sys.modules, {"ssmatool_win_features": fake_wf}):
            server._execute_single_upload_task(task, active, lock)

        self.assertEqual(called["video_path"], str(raw_mp4))
        self.assertEqual(called["caption"], "Keep #exact\nCaption")
        self.assertEqual(called["hashtags"], "")
        self.assertFalse(called["ai_generated"])
        fake_wf.is_video_already_published_guard.assert_not_called()
        fake_wf.ensure_video_antidup_v2.assert_not_called()
        fake_wf.format_cliffhanger_follow_caption.assert_not_called()
        fake_wf.post_upload_wait_1min_verify_and_act.assert_not_called()
        fake_wf.delete_uploaded_video_file.assert_called_once_with(str(raw_mp4))
        self.assertFalse(raw_mp4.exists())
        self.assertNotIn(209, active)

    def test_download_link_routing_for_yt_fb_ig_tiktok(self):
        # YouTube Shorts/long, Facebook, Instagram, short TikTok, external TikTok video -> auto "dl"
        for msg_text, exp_plat in [
            ("https://www.youtube.com/shorts/abcDEF12345", "youtube"),
            ("tải giúp https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube"),
            ("https://youtu.be/dQw4w9WgXcQ?t=5", "youtube"),
            ("https://www.facebook.com/reel/1234567890/", "facebook"),
            ("https://fb.watch/xyz123/", "facebook"),
            ("https://www.instagram.com/reel/Cx123456/", "instagram"),
            ("https://www.instagram.com/p/Cy987654/", "instagram"),
            ("https://vt.tiktok.com/ZSF12345/", "tiktok"),
            ("https://www.tiktok.com/@external_creator/video/7701626436037168387", "tiktok"),
        ]:
            self.assertEqual(self.handle(upd(msg_text)), "dl", msg_text)
            self.assertEqual(self.ran[-1][1], exp_plat, msg_text)

        # Own channel TikTok video pasted bare -> downloads directly without command; scheme-less link also works
        self.assertEqual(self.handle(upd("https://www.tiktok.com/@dashuk/video/7701626436037168387")), "dl")
        self.assertEqual(self.ran[-1][1], "tiktok")
        self.assertEqual(self.handle(upd("youtu.be/dQw4w9WgXcQ")), "dl")
        self.assertEqual(self.ran[-1][1], "youtube")

        # Bare YouTube channel URL (not a video) is ignored; /dl with invalid link replies usage
        self.assertIsNone(self.handle(upd("https://www.youtube.com/@BoredOfLunch")))
        self.assertEqual(self.handle(upd("/dl not-a-link")), "dl_err")

    def test_run_download_sends_video_with_1080p_and_cleans_temp_dir(self):
        dl_root = Path(self.tmp.name) / "tele_downloads"
        sent_vids = []

        def fake_dl_ytdlp(url, platform, out_dir, **kw):
            self.assertIn("height=1080", kw["fmt"])
            self.assertIn("height=720", kw["fmt"])
            out_dir.mkdir(parents=True, exist_ok=True)
            f = out_dir / "youtube_abc.mp4"
            f.write_bytes(b"0000ftypmp42" + b"X" * 1024)
            return {"provider": "yt-dlp", "id": "abc", "title": "Test <Clip>", "width": 1080, "height": 1920, "duration": 42, "path": f}

        with mock.patch.object(tc, "DL_DIR", dl_root), \
                mock.patch("bkt_web.multi_downloader.download_ytdlp", side_effect=fake_dl_ytdlp), \
                mock.patch.object(tc, "_ensure_tg_playable_mp4", side_effect=lambda p, wd: (p, {"width": 1080, "height": 1920, "duration": 42, "vcodec": "h264", "acodec": "aac"})), \
                mock.patch.object(notify, "send_video", side_effect=lambda tok, ch, p, **kw: sent_vids.append((ch, Path(p).is_file(), kw))):
            tc._run_download("T", "111", "https://www.youtube.com/shorts/abcDEF12345", "youtube")

        self.assertEqual(len(sent_vids), 1)
        ch_sent, existed_during_send, kw_sent = sent_vids[0]
        self.assertEqual(ch_sent, "111")
        self.assertTrue(existed_during_send)
        self.assertEqual((kw_sent["width"], kw_sent["height"], kw_sent["duration"]), (1080, 1920, 42))
        self.assertIn("1080p (1080×1920)", kw_sent["caption"])
        # Temp folder must be deleted after sending
        self.assertEqual(list(dl_root.glob("dl_*")), [])

    def test_notify_send_video_streams_multipart_over_http(self):
        import http.server
        import threading

        received = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                received["path"] = self.path
                received["ctype"] = self.headers.get("Content-Type", "")
                received["body"] = self.rfile.read(length)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok":true,"result":{"message_id":42}}')

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.handle_request, daemon=True)
        t.start()
        try:
            mp4 = Path(self.tmp.name) / "demo.mp4"
            mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42DEMO_BYTES")
            with mock.patch.object(notify, "API_BASE", f"http://127.0.0.1:{port}"):
                res = notify.send_video("TOK", "111", mp4, caption="1080p clip", width=1920, height=1080, duration=15)
            t.join(timeout=3)
        finally:
            srv.server_close()

        self.assertTrue(res.get("ok"))
        self.assertEqual(received["path"], "/botTOK/sendVideo")
        self.assertIn("multipart/form-data; boundary=", received["ctype"])
        self.assertIn(b"DEMO_BYTES", received["body"])
        self.assertIn(b'name="width"\r\n\r\n1920', received["body"])
        self.assertIn(b'name="height"\r\n\r\n1080', received["body"])
        self.assertIn(b'name="supports_streaming"\r\n\r\ntrue', received["body"])

    def test_parse_split_minutes_valid_and_invalid(self):
        for raw, expected in [
            ("3", 3.0), ("1.5", 1.5), ("2,5", 2.5), ("5p", 5.0),
            ("10 phút", 10.0), ("0.5m", 0.5), ("1.25 min", 1.25), ("180", 180.0),
        ]:
            with self.subTest(raw=raw):
                self.assertAlmostEqual(tc.parse_split_minutes(raw), expected)
        for bad in ["", "0", "-2", "0.05", "181", "abc", "nan", "inf", "@user", "3 5"]:
            with self.subTest(bad=bad):
                self.assertIsNone(tc.parse_split_minutes(bad))

    def test_plan_split_ranges_exact_tail_merge_short_and_cap(self):
        self.assertEqual(
            tc.plan_split_ranges(600, 180),
            [(0.0, 180.0), (180.0, 360.0), (360.0, 540.0), (540.0, 600.0)],
        )
        # Tail < 5s merges into previous part
        self.assertEqual(tc.plan_split_ranges(183, 180), [(0.0, 183.0)])
        self.assertEqual(tc.plan_split_ranges(364, 180), [(0.0, 180.0), (180.0, 364.0)])
        # Tail >= 5s stays its own part
        self.assertEqual(tc.plan_split_ranges(186, 180), [(0.0, 180.0), (180.0, 186.0)])
        # Video shorter than chunk -> 1 part
        self.assertEqual(tc.plan_split_ranges(90, 180), [(0.0, 90.0)])
        # Exceeds MAX_SPLIT_PARTS -> raises ValueError
        with self.assertRaises(ValueError):
            tc.plan_split_ranges(6000, 60)

    def test_split_video_into_parts_real_ffmpeg_and_size_limit(self):
        import subprocess
        src = Path(self.tmp.name) / "sample_9s.mp4"
        proc = subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=9:size=320x180:rate=15",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=9",
                "-c:v", "libx264", "-g", "15", "-keyint_min", "15", "-sc_threshold", "0",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src),
            ],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-300:])

        out_dir = Path(self.tmp.name) / "split_out"
        parts = tc.split_video_into_parts(src, out_dir, part_sec=3.0, min_tail_sec=1.0)
        self.assertEqual(len(parts), 3)
        for idx, part in enumerate(parts, 1):
            self.assertEqual(part["index"], idx)
            self.assertEqual(part["total"], 3)
            self.assertTrue(Path(part["path"]).is_file())
            self.assertEqual((part["width"], part["height"]), (320, 180))
            self.assertGreaterEqual(part["duration"], 2)
            self.assertGreater(part["size_bytes"], 1000)

        with self.assertRaises(RuntimeError):
            tc.split_video_into_parts(src, Path(self.tmp.name) / "split_small", part_sec=3.0, min_tail_sec=1.0, max_part_bytes=100)

    def test_follow_bot_youtube_split_one_line_and_slash_split(self):
        spawned = []
        sent = []
        f_spawn = lambda f, *a: spawned.append((f.__name__, a))
        with mock.patch.object(notify, "send_message", side_effect=lambda t, c, txt: sent.append(txt)):
            self.assertEqual(
                tc.handle_follow_bot_update(upd("https://www.youtube.com/watch?v=dQw4w9WgXcQ 3"), CFG, 1010, spawn=f_spawn),
                "yt_split",
            )
            self.assertEqual(spawned[-1], ("_run_yt_split", ("T", "111", "https://www.youtube.com/watch?v=dQw4w9WgXcQ", 3.0)))

            self.assertEqual(
                tc.handle_follow_bot_update(upd("1.5 https://youtu.be/dQw4w9WgXcQ"), CFG, 1010, spawn=f_spawn),
                "yt_split",
            )
            self.assertEqual(spawned[-1], ("_run_yt_split", ("T", "111", "https://youtu.be/dQw4w9WgXcQ", 1.5)))

            self.assertEqual(
                tc.handle_follow_bot_update(upd("/split https://youtu.be/dQw4w9WgXcQ 2,5p"), CFG, 1010, spawn=f_spawn),
                "yt_split",
            )
            self.assertEqual(spawned[-1], ("_run_yt_split", ("T", "111", "https://youtu.be/dQw4w9WgXcQ", 2.5)))

            before = len(spawned)
            self.assertEqual(
                tc.handle_follow_bot_update(upd("/split https://youtu.be/dQw4w9WgXcQ 0"), CFG, 1010, spawn=f_spawn),
                "yt_split_err",
            )
            self.assertEqual(
                tc.handle_follow_bot_update(upd("https://youtu.be/dQw4w9WgXcQ 999"), CFG, 1010, spawn=f_spawn),
                "yt_split_err",
            )
            self.assertEqual(len(spawned), before)

    def test_follow_bot_youtube_split_two_step_buttons_cancel_and_typed_minutes(self):
        spawned = []
        sent_payloads = []
        f_spawn = lambda f, *a: spawned.append((f.__name__, a))
        cb_upd = lambda data: {"update_id": 2, "callback_query": {"id": "cb1", "data": data, "message": {"chat": {"id": 111}, "message_id": 99}}}
        with mock.patch.object(tc, "_send", side_effect=lambda t, c, p, edit_id=None: sent_payloads.append((p, edit_id))), \
                mock.patch.object(notify, "send_message"), \
                mock.patch.object(notify, "_api"):
            # 1) Bare YouTube link -> shows preset minute buttons
            self.assertEqual(
                tc.handle_follow_bot_update(upd("https://youtu.be/dQw4w9WgXcQ"), CFG, 1010, spawn=f_spawn),
                "yt_split_pick",
            )
            kb = sent_payloads[-1][0]["reply_markup"]["inline_keyboard"]
            cb_datas = [btn["callback_data"] for row in kb for btn in row]
            btn_3m = next(d for d in cb_datas if d.startswith("ys:") and d.endswith(":3"))

            # 2) Clicking button starts job once; duplicate click is rejected
            self.assertEqual(
                tc.handle_follow_bot_update(cb_upd(btn_3m), CFG, 1012, spawn=f_spawn),
                "yt_split",
            )
            self.assertEqual(spawned[-1], ("_run_yt_split", ("T", "111", "https://youtu.be/dQw4w9WgXcQ", 3.0)))
            self.assertIsNone(tc.handle_follow_bot_update(cb_upd(btn_3m), CFG, 1013, spawn=f_spawn))
            self.assertEqual(len(spawned), 1)

            # 3) Cancel clears pending state
            self.assertEqual(
                tc.handle_follow_bot_update(upd("https://youtu.be/dQw4w9WgXcQ"), CFG, 1020, spawn=f_spawn),
                "yt_split_pick",
            )
            uid2 = next(
                btn["callback_data"].split(":")[1]
                for row in sent_payloads[-1][0]["reply_markup"]["inline_keyboard"]
                for btn in row if btn["callback_data"].startswith("yc:")
            )
            self.assertEqual(tc.handle_follow_bot_update(cb_upd(f"yc:{uid2}"), CFG, 1021, spawn=f_spawn), "yt_split_cancel")
            after_cancel = tc.handle_follow_bot_update(upd("4"), CFG, 1022, spawn=f_spawn)
            self.assertNotEqual(after_cancel, "yt_split")
            self.assertEqual(len(spawned), 1)

            # 4) Bare link -> TikTok link still routes to follow_pick; then typed minutes still works for pending split
            self.assertEqual(
                tc.handle_follow_bot_update(upd("https://youtu.be/abcDEF12345"), CFG, 1030, spawn=f_spawn),
                "yt_split_pick",
            )
            self.assertEqual(
                tc.handle_follow_bot_update(upd("https://www.tiktok.com/@creator99"), CFG, 1031, spawn=f_spawn),
                "follow_pick",
            )
            self.assertEqual(
                tc.handle_follow_bot_update(upd("2.5"), CFG, 1032, spawn=f_spawn),
                "yt_split",
            )
            self.assertEqual(spawned[-1], ("_run_yt_split", ("T", "111", "https://youtu.be/abcDEF12345", 2.5)))

    def test_run_yt_split_downloads_splits_sends_parts_and_cleans_up(self):
        import subprocess
        dl_root = Path(self.tmp.name) / "tele_downloads"
        sample = Path(self.tmp.name) / "sample_12s.mp4"
        proc = subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=12:size=320x180:rate=15",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=12",
                "-c:v", "libx264", "-g", "15", "-keyint_min", "15", "-sc_threshold", "0",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(sample),
            ],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-300:])

        sent_vids = []
        replies = []

        def fake_dl_ytdlp(url, platform, out_dir, **kw):
            self.assertEqual(platform, "youtube")
            out_dir.mkdir(parents=True, exist_ok=True)
            dst = out_dir / "src.mp4"
            dst.write_bytes(sample.read_bytes())
            return {"provider": "yt-dlp", "id": "abc", "title": "Long <Demo>", "width": 320, "height": 180, "duration": 12, "path": dst}

        with mock.patch.object(tc, "DL_DIR", dl_root), \
                mock.patch("bkt_web.multi_downloader.download_ytdlp", side_effect=fake_dl_ytdlp), \
                mock.patch.object(notify, "send_video", side_effect=lambda tok, ch, p, **kw: sent_vids.append((ch, Path(p).is_file(), kw))), \
                mock.patch.object(notify, "send_message", side_effect=lambda tok, ch, txt: replies.append(txt)), \
                mock.patch.object(tc.time, "sleep"):
            tc._run_yt_split("T", "111", "https://youtu.be/dQw4w9WgXcQ", 0.1)

        self.assertEqual(len(sent_vids), 2)
        self.assertTrue(all(ch == "111" and existed for ch, existed, _ in sent_vids))
        self.assertIn("Part 1/2", sent_vids[0][2]["caption"])
        self.assertIn("00:00–00:06", sent_vids[0][2]["caption"])
        self.assertIn("Part 2/2", sent_vids[1][2]["caption"])
        self.assertIn("00:06–00:12", sent_vids[1][2]["caption"])
        self.assertTrue(any("2/2 part" in r for r in replies))
        self.assertEqual(list(dl_root.glob("split_*")), [])

        # Error path replies cleanly and cleans temp folder
        replies.clear()
        with mock.patch.object(tc, "DL_DIR", dl_root), \
                mock.patch("bkt_web.multi_downloader.download_ytdlp", side_effect=RuntimeError("yt failed")), \
                mock.patch.object(notify, "send_message", side_effect=lambda tok, ch, txt: replies.append(txt)):
            tc._run_yt_split("T", "111", "https://youtu.be/dQw4w9WgXcQ", 3.0)
        self.assertTrue(any("yt failed" in r for r in replies))
        self.assertEqual(list(dl_root.glob("split_*")), [])

    def test_eu_pia_prioritized_and_fast_ytdlp_flags(self):
        from bkt_web import multi_downloader as md
        confs = [
            Path("PIALive/us_honolulu.conf"),
            Path("PIALive/jp_japan.conf"),
            Path("PIALive/de_frankfurt.conf"),
            Path("PIALive/fr_france.conf"),
            Path("PIALive/gb_tottenham.conf"),
            Path("PIALive/us_brooklyn.conf"),
        ]
        ordered = md._prioritize_pia_confs(confs)
        self.assertEqual(len(ordered), len(confs))
        # First 3 must all be near-EU (de/fr/gb) before US/JP
        self.assertTrue(all(p.stem.startswith(("de_", "fr_", "gb_")) for p in ordered[:3]), ordered)
        self.assertTrue(all(p.stem.startswith(("us_", "jp_")) for p in ordered[3:]), ordered)
        self.assertIn("height=720", md.FMT_720_FAST)
        self.assertNotIn("height=1080", md.FMT_720_FAST)

    def test_parse_split_spec_and_720p_flow(self):
        for raw, expected in [
            ("3", (3.0, "1080")),
            ("3 720p", (3.0, "720")),
            ("720p 2.5", (2.5, "720")),
            ("2,5p 720", (2.5, "720")),
            ("4 fast", (4.0, "720")),
            ("5 1080p", (5.0, "1080")),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(tc.parse_split_spec(raw), expected)
        for bad in ["", "0 720p", "3 4k", "720p", "abc"]:
            with self.subTest(bad=bad):
                self.assertIsNone(tc.parse_split_spec(bad))

        spawned = []
        sent_payloads = []
        f_spawn = lambda f, *a: spawned.append((f.__name__, a))
        cb_upd = lambda data: {"update_id": 2, "callback_query": {"id": "cb1", "data": data, "message": {"chat": {"id": 111}, "message_id": 99}}}
        with mock.patch.object(tc, "_send", side_effect=lambda t, c, p, edit_id=None: sent_payloads.append((p, edit_id))), \
                mock.patch.object(notify, "send_message"), \
                mock.patch.object(notify, "_api"):
            self.assertEqual(
                tc.handle_follow_bot_update(upd("https://youtu.be/dQw4w9WgXcQ 3 720p"), CFG, 1010, spawn=f_spawn),
                "yt_split",
            )
            self.assertEqual(spawned[-1], ("_run_yt_split", ("T", "111", "https://youtu.be/dQw4w9WgXcQ", 3.0, "720")))

            self.assertEqual(
                tc.handle_follow_bot_update(upd("https://youtu.be/dQw4w9WgXcQ"), CFG, 1015, spawn=f_spawn),
                "yt_split_pick",
            )
            kb = sent_payloads[-1][0]["reply_markup"]["inline_keyboard"]
            cb_datas = [btn["callback_data"] for row in kb for btn in row]
            btn_3m_720 = next(d for d in cb_datas if d.startswith("ys:") and d.endswith(":3:720"))
            self.assertEqual(tc.handle_follow_bot_update(cb_upd(btn_3m_720), CFG, 1016, spawn=f_spawn), "yt_split")
            self.assertEqual(spawned[-1], ("_run_yt_split", ("T", "111", "https://youtu.be/dQw4w9WgXcQ", 3.0, "720")))

            self.assertEqual(
                tc.handle_follow_bot_update(upd("https://youtu.be/abcDEF12345"), CFG, 1020, spawn=f_spawn),
                "yt_split_pick",
            )
            self.assertEqual(
                tc.handle_follow_bot_update(upd("2.5 720p"), CFG, 1021, spawn=f_spawn),
                "yt_split",
            )
            self.assertEqual(spawned[-1], ("_run_yt_split", ("T", "111", "https://youtu.be/abcDEF12345", 2.5, "720")))

    def test_run_yt_split_streams_each_part_and_supports_720p_fmt(self):
        import subprocess
        from bkt_web import multi_downloader as md
        dl_root = Path(self.tmp.name) / "tele_downloads"
        sample = Path(self.tmp.name) / "sample_12s_stream.mp4"
        proc = subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=12:size=320x180:rate=15",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=12",
                "-c:v", "libx264", "-g", "15", "-keyint_min", "15", "-sc_threshold", "0",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(sample),
            ],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-300:])

        used_fmts = []
        disk_snapshots = []

        def fake_dl_ytdlp(url, platform, out_dir, **kw):
            used_fmts.append(kw.get("fmt"))
            out_dir.mkdir(parents=True, exist_ok=True)
            dst = out_dir / "src.mp4"
            dst.write_bytes(sample.read_bytes())
            return {"provider": "yt-dlp", "id": "abc", "title": "Stream Demo", "width": 320, "height": 180, "duration": 12, "path": dst}

        def fake_send_video(tok, ch, p, **kw):
            parts_dir = Path(p).parent
            disk_snapshots.append(sorted(f.name for f in parts_dir.glob("part_*.mp4")))

        with mock.patch.object(tc, "DL_DIR", dl_root), \
                mock.patch("bkt_web.multi_downloader.download_ytdlp", side_effect=fake_dl_ytdlp), \
                mock.patch.object(notify, "send_video", side_effect=fake_send_video), \
                mock.patch.object(notify, "send_message"), \
                mock.patch.object(tc.time, "sleep"):
            tc._run_yt_split("T", "111", "https://youtu.be/dQw4w9WgXcQ", 0.1, "720")

        self.assertEqual(used_fmts, [md.FMT_720_FAST])
        # Streaming: Part 1 cut+sent before Part 2 exists; Part 1 deleted before Part 2 is sent
        self.assertEqual(disk_snapshots, [["part_01_of_02.mp4"], ["part_02_of_02.mp4"]])
        self.assertEqual(list(dl_root.glob("split_*")), [])

    def test_eu_pia_interleaves_distinct_countries_first(self):
        from bkt_web import multi_downloader as md
        confs = [
            Path("PIALive/gb_uk.conf"),
            Path("PIALive/gb_tottenham.conf"),
            Path("PIALive/gb_manchester.conf"),
            Path("PIALive/gb_southampton.conf"),
            Path("PIALive/de_frankfurt.conf"),
            Path("PIALive/de_berlin.conf"),
            Path("PIALive/fr_france.conf"),
            Path("PIALive/us_honolulu.conf"),
            Path("PIALive/jp_japan.conf"),
        ]
        for _ in range(10):
            ordered = md._prioritize_pia_confs(confs)
            first3_cc = {p.stem.split("_", 1)[0] for p in ordered[:3]}
            self.assertEqual(first3_cc, {"de", "fr", "gb"}, ordered[:4])

    def test_ensure_tg_playable_mp4_skips_copy_when_already_faststart(self):
        import subprocess
        fast_mp4 = Path(self.tmp.name) / "fast.mp4"
        slow_mp4 = Path(self.tmp.name) / "slow.mp4"
        base = [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=2:size=320x180:rate=15",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        ]
        self.assertEqual(subprocess.run(base + ["-movflags", "+faststart", str(fast_mp4)], capture_output=True).returncode, 0)
        self.assertEqual(subprocess.run(base + [str(slow_mp4)], capture_output=True).returncode, 0)

        self.assertTrue(tc._mp4_has_faststart(fast_mp4))
        self.assertFalse(tc._mp4_has_faststart(slow_mp4))

        real_run = subprocess.run
        ffmpeg_calls = []
        def spy_run(cmd, *a, **kw):
            if cmd and cmd[0] == "ffmpeg":
                ffmpeg_calls.append(cmd)
            return real_run(cmd, *a, **kw)

        with mock.patch.object(tc.subprocess, "run", side_effect=spy_run):
            out_fast, meta_fast = tc._ensure_tg_playable_mp4(fast_mp4, Path(self.tmp.name) / "w1")
            self.assertEqual(out_fast, fast_mp4)
            self.assertEqual(meta_fast["width"], 320)
            self.assertEqual(ffmpeg_calls, [])

            w2 = Path(self.tmp.name) / "w2"
            w2.mkdir()
            out_slow, meta_slow = tc._ensure_tg_playable_mp4(slow_mp4, w2)
            self.assertEqual(len(ffmpeg_calls), 1)
            self.assertTrue(tc._mp4_has_faststart(out_slow))
            self.assertEqual(meta_slow["width"], 320)

    def test_main_bot_download_supports_720p_fast_mode(self):
        from bkt_web import multi_downloader as md
        self.assertEqual(self.handle(upd("https://youtu.be/dQw4w9WgXcQ 720p")), "dl")
        self.assertEqual(self.ran[-1], ("https://youtu.be/dQw4w9WgXcQ", "youtube", "720"))

        self.assertEqual(self.handle(upd("/dl https://youtu.be/dQw4w9WgXcQ fast")), "dl")
        self.assertEqual(self.ran[-1], ("https://youtu.be/dQw4w9WgXcQ", "youtube", "720"))

        self.assertEqual(self.handle(upd("https://youtu.be/dQw4w9WgXcQ")), "dl")
        self.assertEqual(self.ran[-1], ("https://youtu.be/dQw4w9WgXcQ", "youtube"))

        used_fmts = []
        def fake_dl(url, platform, out_dir, **kw):
            used_fmts.append(kw.get("fmt"))
            out_dir.mkdir(parents=True, exist_ok=True)
            f = out_dir / "yt.mp4"
            f.write_bytes(b"0000ftypmp42" + b"X" * 512)
            return {"provider": "yt-dlp", "id": "abc", "title": "Fast 720", "width": 1280, "height": 720, "duration": 20, "path": f}

        with mock.patch("bkt_web.multi_downloader.download_ytdlp", side_effect=fake_dl), \
                mock.patch.object(tc, "_ensure_tg_playable_mp4", side_effect=lambda p, wd: (p, {"width": 1280, "height": 720, "duration": 20, "vcodec": "h264", "acodec": "aac"})):
            res = tc.download_media_for_telegram("https://youtu.be/dQw4w9WgXcQ", "youtube", Path(self.tmp.name) / "dl720", quality="720")
        self.assertEqual(used_fmts, [md.FMT_720_FAST])
        self.assertEqual(res["quality"], "720p")


if __name__ == "__main__":
    unittest.main()
