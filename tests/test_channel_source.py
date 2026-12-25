"""Tìm + đổi nguồn từng kênh (bkt_web/channel_source.py). Không gọi mạng."""
import contextlib
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from bkt_web import channel_source as cs, ninesnier_parity as np

PROBE = np._probe_tiktok_handle_match
DE_TITLES = json.dumps([{"id": "abcdefgh1", "title": "Die Polizei ist mit der Streife auf dem Weg", "views": 5},
                        {"id": "abcdefgh2", "title": "Blaulicht und die Verfolgungsjagd", "views": 5}])
KIDS = json.dumps([{"id": "abcdefgh1", "title": "Das ist ein Ratespiel für die Kinder", "views": 5}, {"id": "abcdefgh2", "title": "Was ist das und wie geht es", "views": 5}])


class ChannelSourceTest(unittest.TestCase):
    def probe(self, handle):
        if handle in self.probe_fails:
            return {"matched": False, "checked": False}
        return {"matched": handle in self.on_tiktok, "checked": True, "tiktok_handle": handle}

    def setUp(self):
        self.probe_fails, self.on_tiktok = set(), set()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.db = self.dir / "bkt_channels.db"
        with contextlib.closing(sqlite3.connect(self.db)) as c, c:
            c.execute("CREATE TABLE channels (id INTEGER PRIMARY KEY, username TEXT, country TEXT, status TEXT DEFAULT '', note TEXT DEFAULT '', "
                      "upload_folder TEXT DEFAULT '', raise_config TEXT DEFAULT '')")
            c.execute("CREATE TABLE upload_tasks (id INTEGER PRIMARY KEY, channel_id INT, status TEXT)")
            c.execute("INSERT INTO upload_tasks (channel_id, status) VALUES (1,'QUEUED'),(1,'SUCCESS')")
        for p in (mock.patch.object(cs.paths, "DB_PATH", self.db), mock.patch.object(np, "PRIMARY_DB", self.db),
                  mock.patch.object(np, "REPO_ROOT", self.dir),
                  mock.patch.object(np, "fetch_cs_candidate_previews", return_value={}),
                  mock.patch.object(np, "_probe_tiktok_handle_match", side_effect=self.probe)):
            p.start()
            self.addCleanup(p.stop)
        np.ensure_ninesnier_parity_schema(self.db)
        cs._JOBS.clear()
        app = FastAPI()
        app.include_router(cs.router)
        self.api = TestClient(app)
        self.add(1, {"yt_url": "https://www.youtube.com/@Alt/shorts", "yt_handle": "@Alt", "topic_group": "POLICE_DE",
                     "transform_style": "police_dossier", "niche": "x", "email": "giu@lai", "backup_yt_urls": ["u"]}, "mail|pass (Reup @Alt • DE • YT: Alt)")
        self.add(2, {"yt_url": "https://www.youtube.com/@Belegt/shorts", "prev_source_channel": "@Frueher", "topic_group": "POLICE_DE"})

    def add(self, cid, rc, note=""):
        with contextlib.closing(sqlite3.connect(self.db)) as c, c:
            c.execute("INSERT INTO channels (id, username, country, note, raise_config) VALUES (?,?,?,?,?)", (cid, f"u{cid}", "DE", note, json.dumps(rc)))

    def cand(self, handle, views=50000, status="UNCLAIMED_GOLDMINE", samples=DE_TITLES, owner=0):
        yid = "UC" + handle.ljust(22, "0")
        with contextlib.closing(sqlite3.connect(self.db)) as c, c:
            c.execute("INSERT INTO cs_candidates (id, yt_channel_id, url, name, handle, avg_views, shorts_ratio, tiktok_status, country, topic_group, "
                      "sample_videos_json, assigned_channel_id) VALUES (?,?,?,?,?,?,1,?,'DE','POLICE_DE',?,?)",
                      (handle, yid, f"https://www.youtube.com/@{handle}/shorts", handle, f"@{handle}", views, status, samples, owner))
        return yid

    def rc(self, cid=1):
        with contextlib.closing(sqlite3.connect(self.db)) as c:
            return json.loads(c.execute("SELECT raise_config FROM channels WHERE id=?", (cid,)).fetchone()[0])

    def find(self, **body):
        with mock.patch.object(np, "search_youtube_niche_channels", return_value={"ok": True, "candidates": body.pop("found", [])}) as search:
            self.assertEqual(self.api.post("/api/channels/1/source/find", json=body).status_code, 200)
            for _ in range(200):
                job = self.api.get("/api/channels/1/source").json()["job"]
                if job["state"] != "running":
                    return job, search
                time.sleep(0.01)
        self.fail("không xong")

    def test_auto_changes_only_this_channel_to_best_unused_source(self):
        self.cand("Belegt", 900000)
        self.cand("frueher", 800000)
        self.cand("Alt", 700000, owner=1)
        self.cand("AufTikTok", 600000, status="MATCHED_ON_TIKTOK")
        self.cand("English", 500000, samples=json.dumps([{"id": "abcdefgh1", "title": "the police and the car in this video"}]))
        self.cand("CheckerWelt", 450000, samples=KIDS)  # kho gắn nhãn POLICE_DE nhưng nội dung khác chủ đề
        yid = self.cand("Gut.Kanal", 40000)
        self.cand("Klein", 20000)
        other = self.rc(2)
        job, search = self.find(apply=True)
        self.assertEqual(job["assigned"]["handle"], "@Gut.Kanal", job)
        self.assertEqual(job["assigned"]["queued_old"], 1)
        self.assertEqual([c.args[0] for c in search.call_args_list], cs.keywords_for("POLICE_DE", "DE")[:2])
        rc = self.rc()
        self.assertEqual((rc["yt_channel_id"], rc["yt_handle"], rc["source_channel"], rc["topic_group"], rc["transform_style"], rc["email"]),
                         (yid, "@Gut.Kanal", "@Gut.Kanal", "POLICE_DE", "police_dossier", "giu@lai"))
        self.assertEqual(rc["prev_yt_url"], "https://www.youtube.com/@Alt/shorts")
        self.assertNotIn("backup_yt_urls", rc)
        self.assertEqual(self.rc(2), other)
        with contextlib.closing(sqlite3.connect(self.db)) as c:
            self.assertEqual(c.execute("SELECT note FROM channels WHERE id=1").fetchone()[0], "mail|pass (Reup @Gut.Kanal • POLICE_DE • YT: Gut.Kanal)")
            self.assertEqual(c.execute("SELECT handle FROM cs_candidates WHERE assigned_channel_id=1").fetchall(), [("@Gut.Kanal",)])

    def test_auto_keeps_old_source_when_nothing_qualifies(self):
        self.cand("AufTikTok", status="MATCHED_ON_TIKTOK")
        before = self.rc()
        job, _ = self.find(apply=True)
        self.assertIn("giữ nguyên", job["message"])
        self.assertEqual(len(job["candidates"]), 1)
        self.assertEqual(self.rc(), before)

    def test_find_only_does_not_change_anything(self):
        self.cand("Gut")
        before = self.rc()
        job, _ = self.find(keyword="Streife")
        self.assertEqual((job["keywords"], job["candidates"]), (["Streife"], []))
        self.assertEqual(self.rc(), before)

    def test_source_in_use_is_refused_even_if_ui_is_stale(self):
        yid = self.cand("belegt")
        before = self.rc()
        self.assertEqual(self.api.post("/api/channels/1/source", json={"yt_channel_id": yid}).status_code, 409)
        self.assertEqual(self.rc(), before)

    def test_change_topic_updates_style_and_can_go_back(self):
        yid, old = self.cand("Auto"), self.cand("Alt")
        self.assertEqual(self.api.post("/api/channels/1/source", json={"yt_channel_id": yid, "topic": "AUTO_DE"}).status_code, 200)
        self.assertEqual((self.rc()["topic_group"], self.rc()["transform_style"], "niche" in self.rc()), ("AUTO_DE", "auto_telemetry", False))
        self.assertEqual(self.api.post("/api/channels/1/source", json={"yt_channel_id": old, "topic": "POLICE_DE"}).status_code, 200)
        self.assertEqual(self.rc()["yt_handle"], "@Alt")

    def test_bad_topic_and_trash(self):
        self.assertEqual(self.api.post("/api/channels/1/source/find", json={"topic": "XYZ"}).status_code, 400)
        with contextlib.closing(sqlite3.connect(self.db)) as c, c:
            c.execute("UPDATE channels SET status='THÙNG RÁC' WHERE id=1")
        self.assertEqual(self.api.get("/api/channels/1/source").status_code, 409)

    def test_stale_pool_label_is_reprobed(self):
        self.cand("CuSai", 90000)
        self.cand("DoLoi", 80000)
        self.on_tiktok, self.probe_fails = {"@CuSai"}, {"@DoLoi"}
        before = self.rc()
        job, _ = self.find(apply=True)
        self.assertNotIn("assigned", job)
        self.assertEqual({c["handle"]: c["warnings"] for c in job["candidates"]}, {"@CuSai": ["Đã có trên TikTok"], "@DoLoi": ["Chưa dò TikTok"]})
        self.assertEqual(self.rc(), before)

    def test_probe_only_confirms_absence_on_tiktok_code(self):
        real = PROBE
        for page, code, checked in (('{"statusCode":10221}', 200, True), ("captcha", 200, False), ("", 403, False)):
            sess = mock.MagicMock()
            sess.get.side_effect = [mock.Mock(status_code=400, text=""), mock.Mock(status_code=code, text=page)]
            with mock.patch.object(np.cffi_requests, "Session", return_value=sess):
                res = real("@irgendwer")
            self.assertEqual((res["matched"], res["checked"]), (False, checked))

    def test_suggest_is_instant_and_only_on_topic(self):
        self.cand("Kinder", samples=KIDS)
        self.cand("Belegt")
        self.cand("Gut")
        yid = self.cand("OhneLabel", 90000)
        with contextlib.closing(sqlite3.connect(self.db)) as c, c:
            c.execute("UPDATE cs_candidates SET country='', topic_group='' WHERE yt_channel_id=?", (yid,))
        before = self.rc()
        with mock.patch.object(np, "search_youtube_niche_channels", side_effect=AssertionError("gợi ý không tìm YouTube")):
            res = self.api.get("/api/channels/1/source/suggest").json()
        self.assertEqual([r["handle"] for r in res["candidates"]], ["@OhneLabel", "@Gut"])
        self.assertEqual(self.rc(), before)

    def test_list_sources_has_no_credentials(self):
        res = self.api.get("/api/channel-sources").json()["sources"]
        self.assertEqual(res["1"], {"source": "https://www.youtube.com/@Alt/shorts", "name": "", "topic": "POLICE_DE"})

    def test_foreign_channel_with_translated_titles_is_not_local(self):
        row = {"name": "Polizei", "sample_videos_json": DE_TITLES}
        self.assertTrue(cs.language_ok(row, "DE"))
        self.assertFalse(cs.language_ok({**row, "name": "블박재판소"}, "DE"))

    def test_topic_ok(self):
        row = {"name": "RTL Polizei Storys", "sample_videos_json": KIDS}
        self.assertTrue(cs.topic_ok(row, "POLICE_DE", [], False))
        self.assertFalse(cs.topic_ok({**row, "name": "CHECKER WELT"}, "POLICE_DE", [], False))
        self.assertTrue(cs.topic_ok({**row, "name": "x"}, "POLICE_DE", ["Ratespiel Kinder", "geht"], True))
        self.assertEqual(set(cs.TERMS), set(cs.KEYWORDS))

    def test_source_keys_encoded_handle(self):
        self.assertEqual(cs.source_keys("https://www.youtube.com/@%ED%95%9C%EA%B5%AD/shorts"), cs.source_keys("@한국"))


if __name__ == "__main__":
    unittest.main()
