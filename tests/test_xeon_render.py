import json
import io
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from bkt_web import xeon_render as xr


class XeonRenderTest(unittest.TestCase):
    def setUp(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), xr._Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "v.mp4"
        self.env = mock.patch.dict("os.environ", {"TOKMATRIX_XEON_RENDER_URL": self.url, "TOKMATRIX_XEON_TOKEN": "s3cret"})
        self.env.start()
        self.jobs = []

    def tearDown(self):
        self.env.stop()
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def fake_render(self, job, work):
        self.jobs.append(job)
        p = work / "out.mp4"
        p.write_bytes(b"x" * 60_000)
        return p

    def test_success_returns_file_and_passes_job(self):
        with mock.patch.object(xr, "render_job", self.fake_render):
            got = xr.remote_render("https://www.youtube.com/shorts/abc", "DASHCAM", "DE", "t", 5001, 62, self.out, channel_id=5)
        self.assertEqual(got, self.out)
        self.assertEqual(self.out.stat().st_size, 60_000)
        self.assertEqual((self.jobs[0]["country"], self.jobs[0]["channel_id"], self.jobs[0]["min_total"]), ("DE", 5, 62))
        self.assertFalse(Path(f"{self.out}.part").exists())

    def test_wrong_token_rejected_before_render(self):
        req = urllib.request.Request(f"{self.url}/render", data=json.dumps({"url": "x"}).encode(), method="POST",
                                     headers={"X-Xeon-Token": "sai"})
        with mock.patch.object(xr, "render_job", self.fake_render):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req, timeout=10)
        self.assertEqual(cm.exception.code, 401)
        self.assertEqual(self.jobs, [])

    def test_not_configured_is_noop(self):
        with mock.patch.dict("os.environ", {"TOKMATRIX_XEON_RENDER_URL": ""}):
            self.assertIsNone(xr.remote_render("u", "DASHCAM", "DE", "t", 1, 0, self.out))

    def test_invalid_request_rejected_before_render(self):
        for payload in (b"[]", b"null", b'"text"', b"{}" * 40000):
            with self.subTest(payload=payload[:20]):
                req = urllib.request.Request(f"{self.url}/render", data=payload,
                                             headers={"X-Xeon-Token": "s3cret"})
                with mock.patch.object(xr, "render_job", self.fake_render):
                    with self.assertRaises(urllib.error.HTTPError) as cm:
                        urllib.request.urlopen(req, timeout=5)
                self.assertIn(cm.exception.code, (400, 413))
        self.assertEqual(self.jobs, [])

    def test_truncated_download_preserves_existing_output(self):
        self.out.write_bytes(b"previous video")
        response = io.BytesIO(b"x" * 60000)
        response.headers = {"Content-Length": "100000"}
        with mock.patch.object(xr.urllib.request, "urlopen", return_value=response):
            self.assertIsNone(xr.remote_render("u", "DASHCAM", "DE", "t", 1, 0, self.out))
        self.assertEqual(self.out.read_bytes(), b"previous video")
        self.assertFalse(Path(f"{self.out}.part").exists())

    def test_busy_xeon_answers_fast_so_vps_renders_in_parallel(self):
        import time
        with mock.patch.object(xr, "current_slots", return_value=0), mock.patch.object(xr, "render_job", self.fake_render):
            t = time.time()
            self.assertIsNone(xr.remote_render("u", "DASHCAM", "DE", "t", 1, 0, self.out))
        self.assertLess(time.time() - t, 5)  # không xếp hàng chờ
        self.assertEqual(self.jobs, [])
        self.assertFalse(self.out.exists())

    def test_busy_xeon_waits_for_free_slot_when_configured(self):
        import threading
        free = threading.Event()
        threading.Timer(0.5, free.set).start()  # Xeon rảnh sau 0,5s
        with mock.patch.object(xr, "current_slots", side_effect=lambda: 1 if free.is_set() else 0), \
                mock.patch.object(xr, "BUSY_RETRY_S", 0.2), \
                mock.patch.object(xr, "render_job", self.fake_render), \
                mock.patch.dict("os.environ", {"TOKMATRIX_XEON_WAIT_BUSY_S": "10"}):
            self.assertEqual(xr.remote_render("u", "DASHCAM", "DE", "t", 1, 0, self.out), self.out)
        self.assertEqual(len(self.jobs), 1)

    def test_render_error_returns_none_without_file(self):
        def boom(job, work):
            raise RuntimeError("Gemini hết lượt")
        with mock.patch.object(xr, "render_job", boom):
            self.assertIsNone(xr.remote_render("u", "DASHCAM", "DE", "t", 1, 0, self.out))
        self.assertFalse(self.out.exists())
        self.assertFalse(Path(f"{self.out}.part").exists())


class NightSlotsTest(unittest.TestCase):
    def slots(self, hour, night="19-8:3", base="4"):
        with mock.patch.dict("os.environ", {"TOKMATRIX_XEON_SLOTS": base, "TOKMATRIX_XEON_NIGHT": night}):
            return xr.current_slots(hour)

    def test_night_window_crosses_midnight(self):
        self.assertEqual([self.slots(h) for h in (7, 8, 18, 19, 23, 0)], [3, 4, 4, 3, 3, 3])

    def test_unset_or_broken_spec_keeps_day_slots(self):
        self.assertEqual((self.slots(22, night=""), self.slots(22, night="đêm")), (4, 4))
        self.assertEqual(self.slots(10, night="0-6:2"), 4)
        self.assertEqual(self.slots(3, night="0-6:2"), 2)

    def test_slot_counter_respects_current_limit(self):
        with mock.patch.object(xr, "current_slots", return_value=1):
            self.assertTrue(xr._try_take_slot())
            self.assertFalse(xr._try_take_slot())  # đủ việc
            xr._free_slot()
            self.assertTrue(xr._try_take_slot())
            xr._free_slot()

    def test_dynamic_slot_yield_when_redroid_phones_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            ldir = Path(tmp)
            with mock.patch.object(xr, "REDROID_LOCK_DIR", ldir):
                self.assertEqual(self.slots(12, night="19-8:5", base="6"), 6)
                (ldir / "warmup__auto_batch.lock").write_text(json.dumps({"pid": 1, "ts": xr.time.time()}))
                self.assertEqual(self.slots(12, night="19-8:5", base="6"), 6)
                for i in (1, 2, 3):
                    (ldir / f"warmup_kr_mod_{i}.lock").write_text(json.dumps({"pid": i, "ts": xr.time.time()}))
                self.assertEqual(self.slots(12, night="19-8:5", base="6"), 4)
                self.assertEqual(self.slots(22, night="19-8:5", base="6"), 3)


class RenderJobFallbackTest(unittest.TestCase):
    """render_job: chỉ dựng công thức mới; lỗi thì thử lại 1 lần, vẫn lỗi thì báo lỗi (VPS bỏ video) — không chia 2 khung."""

    def run_job(self, job, fails=0):
        calls = {"tf": 0, "kw": None, "seeds": []}

        def fake_tf(src, out, *a, **k):
            calls["tf"] += 1
            calls["kw"] = (k.get("transcript"), k.get("extend_s"), k.get("layout"))
            calls["seeds"].append(k.get("seed"))
            if calls["tf"] <= fails:
                raise RuntimeError("Gemini lỗi")
            Path(out).write_bytes(b"t")

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            src = work / "src.mp4"
            src.write_bytes(b"x")
            from bkt_web import multi_downloader, transform_script
            with mock.patch.object(multi_downloader, "download_video_engine", return_value={"path": src}), \
                    mock.patch.object(transform_script, "make_transformed", fake_tf), \
                    mock.patch.object(xr, "_source_subs", return_value="[3] Hallo"):
                out = xr.render_job(dict({"url": "https://www.youtube.com/shorts/abc", "topic_group": "DOKU_DE",
                                          "country": "DE", "channel_id": 5, "seed": 5001}, **job), work)
                return out.read_bytes(), calls

    def test_transform_ok(self):
        data, calls = self.run_job({})
        self.assertEqual((data, calls["tf"], calls["kw"]), (b"t", 1, ("[3] Hallo", (5, 10), "ghost")))

    def test_retry_once_with_new_seed(self):
        data, calls = self.run_job({}, fails=1)
        self.assertEqual((data, calls["tf"]), (b"t", 2))
        self.assertNotEqual(calls["seeds"][0], calls["seeds"][1])

    def test_two_failures_raise_no_split(self):
        with self.assertRaises(RuntimeError):
            self.run_job({}, fails=2)

    def test_unknown_topic_uses_general_template(self):
        from bkt_web import transform_script
        self.assertEqual(transform_script.genre_for("DIY_DE"), "general")
        self.assertEqual(transform_script.genre_for("EAT_KR"), "cooking")


class RedroidUploadBridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.redroid_dir = Path(self.tmp.name) / "redroid"
        self.redroid_dir.mkdir()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), xr._Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.env = mock.patch.dict("os.environ", {"TOKMATRIX_XEON_RENDER_URL": self.url, "TOKMATRIX_XEON_TOKEN": "s3cret"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def test_find_redroid_phone_by_note_and_username(self):
        phones = [
            {"name": "kr_mod_1", "account_label": "@natalia.maya15 (KR #324)"},
            {"name": "kr_mod_10", "account_label": "@1mincook.kr265 (KR #265 - BKT 10.2K)"},
        ]
        p_file = Path(self.tmp.name) / "phones.json"
        p_file.write_text(json.dumps(phones), encoding="utf-8")
        with mock.patch.object(xr.sys, "platform", "linux"), \
             mock.patch.object(xr, "Path", side_effect=lambda *a: p_file if a == ("/var/lib/redroid_phones/phones.json",) else Path(*a)):
            self.assertEqual(xr.find_redroid_phone(265), "kr_mod_10")
            self.assertEqual(xr.find_redroid_phone(999, "1mincook.kr265"), "kr_mod_10")
            self.assertIsNone(xr.find_redroid_phone(26, "nobody"))

    def test_remote_redroid_upload_streams_and_runs_handler(self):
        mp4 = Path(self.tmp.name) / "clip.mp4"
        mp4.write_bytes(b"MP4_STREAM_DATA" * 100)
        captured = {}

        def fake_run(cid, mpath, tpath, phone, job_id):
            captured.update(cid=cid, data=mpath.read_bytes(), cap=tpath.read_text(encoding="utf-8"), phone=phone, job_id=job_id)
            return {"ok": True, "phone": phone, "job_id": job_id, "status": "POSTED_CLEAN", "verify_result": "CLEAN", "error": "", "posted_at": 12345}

        with mock.patch.object(xr, "REDROID_DIR", self.redroid_dir), \
             mock.patch.object(xr, "find_redroid_phone", return_value="kr_mod_10"), \
             mock.patch.object(xr, "_run_redroid_upload", side_effect=fake_run):
            res = xr.remote_redroid_upload(265, mp4, caption="Mon ngon #fyp\nDong 2", username="1mincook.kr265", uid="abc123")

        self.assertEqual(res["status"], "POSTED_CLEAN")
        self.assertEqual(captured["cid"], 265)
        self.assertEqual(captured["phone"], "kr_mod_10")
        self.assertEqual(captured["data"], mp4.read_bytes())
        self.assertEqual(captured["cap"], "Mon ngon #fyp\nDong 2")

    def test_remote_redroid_upload_auth_rejected_and_missing_phone_404(self):
        mp4 = Path(self.tmp.name) / "clip.mp4"
        mp4.write_bytes(b"MP4")
        with mock.patch.object(xr, "_token", side_effect=["wrong", "s3cret"]):
            res_401 = xr.remote_redroid_upload(265, mp4)
        self.assertEqual(res_401["status_code"], 401)
        self.assertFalse(res_401["ok"])

        with mock.patch.object(xr, "find_redroid_phone", return_value=None):
            res_404 = xr.remote_redroid_upload(999, mp4)
        self.assertEqual(res_404["status_code"], 404)
        self.assertFalse(res_404["ok"])


if __name__ == "__main__":
    unittest.main()
