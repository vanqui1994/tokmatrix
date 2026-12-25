"""Nguồn/chủ đề gán 1-1 cho từng kênh phải cố định."""
import contextlib
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import ssmatool_win_features as wf
from bkt_web import ninesnier_parity as np
from bkt_web.routes import media_routes

A = "https://www.youtube.com/@Nguon-A/shorts"
B = "https://www.youtube.com/@NguonB/shorts"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.db = self.dir / "bkt_channels.db"
        with contextlib.closing(sqlite3.connect(self.db)) as c, c:
            c.execute("CREATE TABLE channels (id INTEGER PRIMARY KEY, username TEXT, country TEXT, status TEXT DEFAULT '', session_state TEXT DEFAULT '', "
                      "vpn_config TEXT DEFAULT 'NordLive/de1.conf', vpn_location TEXT DEFAULT '', nord_host TEXT DEFAULT '', upload_folder TEXT DEFAULT 'cu', "
                      "note TEXT DEFAULT 'ghi chu', raise_config TEXT DEFAULT '')")
            c.execute("CREATE TABLE upload_tasks (id INTEGER PRIMARY KEY, channel_id INT, status TEXT)")

    def add(self, cid, config, country="DE"):
        with contextlib.closing(sqlite3.connect(self.db)) as c, c:
            c.execute("INSERT INTO channels (id, username, country, raise_config) VALUES (?,?,?,?)", (cid, f"u{cid}", country, json.dumps(config)))

    def row(self, cid):
        with contextlib.closing(sqlite3.connect(self.db)) as c:
            rc, note, folder = c.execute("SELECT raise_config, note, upload_folder FROM channels WHERE id=?", (cid,)).fetchone()
        return json.loads(rc), note, folder


class ReupKeepsSource(Base):
    def run_reup(self, source, ids, during=None, info=None, **kw):
        def fetch(*_a, **_k):
            if during:
                during()
            return info or {}
        with mock.patch.object(wf, "DB_PATH", self.db), mock.patch.object(wf, "WORKSPACE_DIR", self.dir), \
                mock.patch.dict(os.environ, {"ALLOW_MAC_LOCAL_REUP": "1", "TOKMATRIX_DL_PROXY": "0", "TOKMATRIX_XEON_RENDER_URL": ""}), \
                mock.patch.object(wf, "gv_add_channel") as gv, mock.patch.object(wf.time, "sleep", lambda _s: None), \
                mock.patch("bkt_web.vpn_manager.start_wireguard_proxy", side_effect=AssertionError("test không được mở VPN")), \
                mock.patch.object(np, "_yt_search_via_ytdlp", return_value=[]), \
                mock.patch.object(media_routes, "scan_tiktok_profile_videos", return_value=kw.pop("videos", [])), \
                mock.patch.object(wf, "run_direct_channel_upload") as post, \
                mock.patch.object(media_routes, "download_single_video", return_value={}), \
                mock.patch.object(np, "fetch_youtube_channel_avatar_and_info", side_effect=fetch):
            wf.auto_reup_channel_to_accounts_sync(source, ids, videos_per_channel=1, run_warmup=False,
                                                  check_tiktok_existence=False, log_cb=lambda _m: None, **kw)
        post.assert_not_called()
        return gv

    def test_one_off_link_does_not_replace_assigned_source(self):
        cfg = {"yt_url": A, "yt_handle": "@Nguon-A", "topic_group": "STORY_DE"}
        self.add(1, cfg)
        gv = self.run_reup(B, [1], one_source_per_channel=True)
        self.assertEqual(self.row(1), (cfg, "ghi chu", "cu"))
        gv.assert_not_called()

    def test_source_reassigned_during_run_is_not_reverted(self):
        self.add(1, {"yt_url": A, "topic_group": "STORY_DE"})
        new = {"yt_url": B, "topic_group": "PRESS_DE"}

        def reassign():
            with contextlib.closing(sqlite3.connect(self.db)) as c, c:
                c.execute("UPDATE channels SET raise_config=? WHERE id=1", (json.dumps(new),))
        self.run_reup("[AUTO_BY_ASSIGNED]", [1], during=reassign)
        self.assertEqual(self.row(1)[0], new)

    def test_assigned_run_keeps_real_handle(self):
        self.add(1, {"yt_url": A, "yt_handle": "@Nguon-A", "source_channel": "@Nguon-A", "topic_group": "STORY_DE"})
        self.run_reup("[AUTO_BY_ASSIGNED]", [1])
        rc = self.row(1)[0]
        self.assertEqual((rc["yt_url"], rc["yt_handle"], rc["source_channel"], rc["topic_group"]), (A, "@Nguon-A", "@Nguon-A", "STORY_DE"))

    def test_unassigned_channel_gets_first_source(self):
        self.add(1, {})
        self.run_reup(A, [1], one_source_per_channel=True)
        self.assertEqual(self.row(1)[0]["yt_url"], A)

    def test_one_link_for_many_channels_is_not_saved_as_their_source(self):
        self.add(1, {})
        self.add(2, {})
        vids = [{"id": f"vid{i}", "url": f"https://www.youtube.com/shorts/vid{i}", "title": f"Tieu de {i}", "duration": 90} for i in range(2)]
        self.run_reup(A, [1, 2], videos=vids)
        self.assertEqual((self.row(1)[0], self.row(2)[0]), ({}, {}))


class AssignOneToOne(Base):
    def assign(self, topics, **kw):
        cands = [{"yt_channel_id": f"UC{i}", "url": f"https://www.youtube.com/@s{i}/shorts", "handle": f"@s{i}", "name": f"s{i}",
                  "country": "DE", "topic_group": t} for i, t in enumerate(topics)]
        with mock.patch.object(np.paths, "DB_PATH", self.db), mock.patch.object(np, "PRIMARY_DB", self.db), \
                mock.patch.object(np, "REPO_ROOT", self.dir):
            np.ensure_ninesnier_parity_schema(self.db)
            with mock.patch.object(np, "list_cs_candidates", return_value=cands):
                return np.assign_youtube_channels_by_country_one_to_one(fetch_avatar=False, **kw)

    def test_bulk_overwrite_leaves_assigned_channels(self):
        self.add(1, {"yt_url": A, "topic_group": "STORY_DE"})
        self.add(2, {"source_channel": "@tiktoker", "topic_group": "STORY_DE"})
        self.assertEqual(self.assign(["CHESS_DE"] * 3, overwrite_existing=True)["assigned_count"], 0)
        self.assertEqual(self.row(1)[0]["yt_url"], A)

    def test_overwrite_only_named_channel(self):
        self.add(1, {"yt_url": A, "topic_group": "STORY_DE"})
        self.add(2, {"yt_url": B, "topic_group": "STORY_DE"})
        self.assertEqual(self.assign(["PRESS_DE"], overwrite_existing=True, target_channel_ids=[2])["assigned_count"], 1)
        self.assertEqual(self.row(1)[0]["yt_url"], A)
        self.assertEqual(self.row(2)[0]["topic_group"], "PRESS_DE")

    def test_empty_source_only_takes_same_topic(self):
        self.add(1, {"topic_group": "STORY_DE"})
        self.assertEqual(self.assign(["CHESS_DE"])["assigned_count"], 0)
        self.assign(["CHESS_DE", "STORY_DE"])
        self.assertEqual(self.row(1)[0]["yt_handle"], "@s1")

    def test_placeholder_topic_takes_any(self):
        self.add(1, {"topic_group": "AUTO_DE"})
        self.assertEqual(self.assign(["CHESS_DE"])["assigned_count"], 1)


if __name__ == "__main__":
    unittest.main()
