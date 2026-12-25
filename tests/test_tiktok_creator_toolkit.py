"""Unit tests cho `bkt_web/tiktok_creator_toolkit.py` & các API `/api/creator/*` (bao gồm 5 chốt bảo vệ BKT)."""

from __future__ import annotations

import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from bkt_web import paths, tiktok_creator_toolkit
from bkt_web.routes import stats_routes


def _make_fake_mp4_with_mvhd(path: Path, duration_sec: float = 65.0, timescale: int = 1000) -> Path:
    """Tạo file MP4 giả lập có atom `mvhd` chuẩn ISO-BMFF để test `probe_mp4_duration_sec` và đột biến Hash."""
    dur_units = int(round(duration_sec * timescale))
    # ftyp box (16 bytes) + moov/mvhd box
    ftyp = struct.pack(">I4s4sI", 16, b"ftyp", b"isom", 512)
    mvhd_body = (
        b"\x00\x00\x00\x00"  # version 0 + flags
        + struct.pack(">IIII", 0, 0, timescale, dur_units)
        + b"\x00" * 80
    )
    mvhd_box = struct.pack(">I4s", 8 + len(mvhd_body), b"mvhd") + mvhd_body
    path.write_bytes(ftyp + mvhd_box)
    return path


class TestTikTokCreatorToolkit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)
        self.db_path = self.tmp_dir / "test_creator.db"
        self.sample_mp4 = _make_fake_mp4_with_mvhd(self.tmp_dir / "sample_65s.mp4", duration_sec=65.0)
        self.short_mp4 = _make_fake_mp4_with_mvhd(self.tmp_dir / "short_42s.mp4", duration_sec=42.0)

        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                """CREATE TABLE channels (
                    id INTEGER PRIMARY KEY,
                    username TEXT,
                    nickname TEXT,
                    country TEXT,
                    original_country TEXT,
                    status TEXT,
                    follower_count INTEGER,
                    view_count INTEGER,
                    vpn_config TEXT,
                    publisher TEXT
                )"""
            )
            conn.execute(
                """CREATE TABLE channel_videos (
                    video_id TEXT PRIMARY KEY,
                    channel_id INTEGER,
                    desc TEXT,
                    view_count INTEGER,
                    like_count INTEGER,
                    comment_count INTEGER,
                    share_count INTEGER,
                    duration INTEGER,
                    create_time INTEGER,
                    shadowban_status TEXT,
                    is_original INTEGER,
                    category_type INTEGER,
                    diversification_id INTEGER,
                    meta_action TEXT
                )"""
            )
            conn.execute(
                """CREATE TABLE upload_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id INTEGER,
                    video_path TEXT,
                    caption TEXT,
                    hashtags TEXT,
                    schedule_time INTEGER,
                    status TEXT DEFAULT 'QUEUED',
                    created_at INTEGER DEFAULT 0,
                    run_id TEXT DEFAULT '',
                    error_log TEXT DEFAULT '',
                    retry_count INTEGER DEFAULT 0,
                    ai_generated INTEGER DEFAULT 0,
                    video_slug TEXT DEFAULT ''
                )"""
            )
            conn.execute(
                """INSERT INTO channels (id, username, nickname, country, original_country, status, follower_count, view_count, vpn_config, publisher)
                   VALUES
                   (1, 'gesundheit_de1', 'Gesund DE 1', 'DE', 'DE', 'BKT', 12500, 480000, 'de-fra-01.conf', 'studio'),
                   (2, 'gesundheit_de2', 'Gesund DE 2', 'DE', 'DE', 'CHƯA BKT', 800, 35000, 'de-fra-01.conf', 'studio'),
                   (3, 'health_kr1', 'Health KR 1', 'KR', 'KR', 'CHƯA BKT', 14000, 150000, 'kr-seo-01.conf', 'studio'),
                   (4, 'ready_dirty_de', 'Ready Dirty', 'DE', 'DE', 'CHƯA BKT', 11000, 120000, 'de-ber-02.conf', 'studio')"""
            )
            # Kênh 1 có 3 video thuộc ngách 117 -> đã khóa ngách 117
            # Kênh 4 đủ 10K flw & 100K view nhưng dính 1 video FLAG_REUP_SUPPRESSED -> READY_BUT_MUST_CLEAN
            conn.execute(
                """INSERT INTO channel_videos (video_id, channel_id, desc, view_count, like_count, comment_count, share_count, duration, create_time, shadowban_status, is_original, category_type, diversification_id, meta_action)
                   VALUES
                   ('v1', 1, 'Warum 90% müde sind? #gesundheit #wissen', 15000, 900, 120, 85, 65, 1760000000, 'NORMAL', 1, 117, 10035, 'QUALIFIED_NORMAL'),
                   ('v1b', 1, 'Autophagie Geheimnis #gesundheit', 8000, 500, 40, 20, 64, 1760001000, 'NORMAL', 1, 117, 10035, 'QUALIFIED_NORMAL'),
                   ('v1c', 1, 'Zucker 24h Verzicht #gesundheit', 12000, 700, 60, 30, 66, 1760002000, 'NORMAL', 1, 117, 10035, 'QUALIFIED_NORMAL'),
                   ('v2', 3, '90%가 모르는 건강 비밀? #건강 #꿀팁', 28000, 1900, 240, 190, 68, 1760003600, 'NORMAL', 1, 117, 10035, 'QUALIFIED_NORMAL'),
                   ('v4_bad', 4, 'Reup Video #test', 200, 5, 0, 0, 45, 1760004000, 'UNORIGINAL_RESTRICTED', 0, 117, 10035, 'FLAG_REUP_SUPPRESSED')"""
            )
            conn.commit()
        finally:
            conn.close()

        app = FastAPI()
        app.include_router(stats_routes.router)
        self.client = TestClient(app)

    def tearDown(self):
        self.tmp.cleanup()

    def test_market_wave_clock_returns_5_markets(self):
        clocks = tiktok_creator_toolkit.compute_market_wave_clock(now_ts=1760000000)
        self.assertEqual(len(clocks), 5)
        countries = [c["country"] for c in clocks]
        self.assertEqual(countries, ["DE", "KR", "JP", "US", "VN"])
        for c in clocks:
            self.assertIn(c["wave_state"], ("GOLDEN_LAUNCH_WINDOW", "IN_PEAK_WAVE", "UPCOMING_WAVE"))
            self.assertGreaterEqual(c["recommended_post_ts"], 1760000000)

    def test_probe_mp4_duration_and_mutate_video_fingerprint_unique_per_channel(self):
        self.assertEqual(tiktok_creator_toolkit.probe_mp4_duration_sec(self.sample_mp4), 65.0)
        self.assertEqual(tiktok_creator_toolkit.probe_mp4_duration_sec(self.short_mp4), 42.0)

        out_dir = self.tmp_dir / "variants"
        r1 = tiktok_creator_toolkit.mutate_video_fingerprint_for_channel(
            self.sample_mp4, channel_id=1, country="DE", output_dir=out_dir, now_ts=1760000000
        )
        r2 = tiktok_creator_toolkit.mutate_video_fingerprint_for_channel(
            self.sample_mp4, channel_id=2, country="DE", output_dir=out_dir, now_ts=1760000000
        )
        r3 = tiktok_creator_toolkit.mutate_video_fingerprint_for_channel(
            self.sample_mp4, channel_id=3, country="KR", output_dir=out_dir, now_ts=1760000000
        )
        self.assertTrue(r1["ok"] and r2["ok"] and r3["ok"])
        self.assertEqual(len({r1["sha256"], r2["sha256"], r3["sha256"]}), 3)
        self.assertEqual(len({r1["output_path"], r2["output_path"], r3["output_path"]}), 3)

    def test_generate_viral_script_blueprint_65s_6_beats_and_loop(self):
        bp = tiktok_creator_toolkit.generate_viral_script_blueprint(
            topic="Autophagie nach 16 Stunden Fasten",
            country="DE",
            category_id=117,
            framework_id="reverse_ranking",
            duration_sec=65,
        )
        self.assertTrue(bp["ok"])
        self.assertEqual(bp["country"], "DE")
        self.assertEqual(bp["duration_sec"], 65)
        self.assertTrue(bp["bkt_qualified"])
        self.assertEqual(len(bp["beats"]), 6)
        self.assertEqual(len(bp["hook_variants"]), 6)
        self.assertIn("#gesundheit", bp["recommended_hashtags"].lower())
        self.assertEqual(bp["beats"][-1]["time_range"], "00:57–01:05")
        self.assertTrue(len(bp["full_voiceover_script"]) > 80)

    def test_score_fyp_preflight_probes_mp4_and_auto_boosts_to_grade_s(self):
        conn = sqlite3.connect(self.db_path)
        try:
            short_eval = tiktok_creator_toolkit.score_fyp_preflight(
                caption="mein neues video",
                hashtags="#test",
                video_path=str(self.short_mp4),
                country="DE",
                target_category_id=117,
                auto_boost=False,
                conn=conn,
            )
            self.assertEqual(short_eval["probed_duration_sec"], 42.0)
            self.assertFalse(short_eval["bkt_eligible"])
            self.assertLess(short_eval["total_score"], 65)

            boosted = tiktok_creator_toolkit.score_fyp_preflight(
                caption="mein neues video",
                hashtags="#test",
                video_path=str(self.sample_mp4),
                country="DE",
                target_category_id=117,
                auto_boost=True,
                conn=conn,
            )
            self.assertTrue(boosted["boosted"])
            self.assertTrue(boosted["bkt_eligible"])
            self.assertGreaterEqual(boosted["total_score"], 90)
            self.assertEqual(boosted["grade"], "S")
        finally:
            conn.close()

    def test_dispatch_trend_wave_mutates_mp4_enforces_niche_guard_and_defaults_aigc_false(self):
        conn = sqlite3.connect(self.db_path)
        try:
            with mock.patch.object(paths, "STORAGE_DIR", self.tmp_dir):
                # Channel 1 has 3 videos in category 117. If we dispatch category 118 with enforce_niche_guard=True,
                # Channel 1 is skipped while Channel 2 (new/untyped) is dispatched!
                res_guarded = tiktok_creator_toolkit.dispatch_trend_wave_tasks(
                    video_path=str(self.sample_mp4),
                    channel_ids=[1, 2],
                    base_caption="Smartphone Akku Geheimnis",
                    base_hashtags="#technik #wissen #fyp",
                    topic="Smartphone Akku",
                    target_category_id=118,
                    schedule_mode="prime_wave",
                    enforce_niche_guard=True,
                    conn=conn,
                    now_ts=1760000000,
                )
                self.assertTrue(res_guarded["ok"])
                self.assertEqual(res_guarded["dispatched_count"], 1)
                self.assertEqual(res_guarded["dispatched"][0]["channel_id"], 2)
                self.assertEqual(len(res_guarded["skipped_niche_channels"]), 1)
                self.assertEqual(res_guarded["ai_generated"], 0)

                # Now dispatch category 117 across channels 1, 2, 3 -> all 3 match or are new!
                res_all = tiktok_creator_toolkit.dispatch_trend_wave_tasks(
                    video_path=str(self.sample_mp4),
                    channel_ids=[1, 2, 3],
                    base_caption="Warum 90% bei Autophagie falsch liegen?",
                    base_hashtags="#gesundheit #wissen #fyp #viral",
                    topic="Autophagie Fasten",
                    target_category_id=117,
                    schedule_mode="prime_wave",
                    stagger_minutes=18,
                    mutate_per_channel=True,
                    mutate_video_hash=True,
                    enforce_niche_guard=True,
                    conn=conn,
                    now_ts=1760000000,
                )
                self.assertTrue(res_all["ok"])
                self.assertEqual(res_all["dispatched_count"], 3)
                dispatched = res_all["dispatched"]
                ch1_slot = next(d for d in dispatched if d["channel_id"] == 1)["schedule_time"]
                ch2_slot = next(d for d in dispatched if d["channel_id"] == 2)["schedule_time"]
                self.assertGreaterEqual(abs(ch2_slot - ch1_slot), 960)
                self.assertEqual(len({d["caption"] for d in dispatched}), 3)
                self.assertEqual(len({d["video_path"] for d in dispatched}), 3)
        finally:
            conn.close()

    def test_audit_bkt_readiness_detects_clean_and_dirty_candidates(self):
        conn = sqlite3.connect(self.db_path)
        try:
            audit = tiktok_creator_toolkit.audit_bkt_readiness(country="ALL", conn=conn, now_ts=1760005000)
            self.assertTrue(audit["ok"])
            by_ch = {c["channel_id"]: c for c in audit["channels"]}
            self.assertEqual(by_ch[1]["verdict"], "BKT_ACTIVE_SAFE")
            self.assertEqual(by_ch[3]["verdict"], "READY_TO_APPLY_CLEAN")
            self.assertEqual(by_ch[4]["verdict"], "READY_BUT_MUST_CLEAN")
            self.assertIn("v4_bad", by_ch[4]["toxic_video_ids"])
        finally:
            conn.close()

    def test_fastapi_creator_endpoints(self):
        with mock.patch.object(paths, "DB_PATH", self.db_path), \
             mock.patch.object(paths, "STORAGE_DIR", self.tmp_dir):
            r_radar = self.client.get("/api/creator/radar?country=ALL")
            self.assertEqual(r_radar.status_code, 200)
            j_radar = r_radar.json()
            self.assertTrue(j_radar["ok"])
            self.assertGreaterEqual(len(j_radar["wave_clock"]), 5)
            self.assertGreaterEqual(len(j_radar["viral_followup_triggers"]), 1)

            r_bkt = self.client.get("/api/creator/bkt-audit?country=ALL")
            self.assertEqual(r_bkt.status_code, 200)
            self.assertTrue(r_bkt.json()["ok"])
            self.assertGreaterEqual(r_bkt.json()["summary"]["ready_to_apply_clean"], 1)

            r_script = self.client.post(
                "/api/creator/script-blueprint",
                json={
                    "topic": "Autophagy 16h",
                    "country": "DE",
                    "category_id": 117,
                    "framework_id": "myth_buster",
                    "duration_sec": 65,
                },
            )
            self.assertEqual(r_script.status_code, 200)
            self.assertEqual(len(r_script.json()["beats"]), 6)

            r_score = self.client.post(
                "/api/creator/preflight-score",
                json={
                    "caption": "Test caption",
                    "hashtags": "#gesundheit",
                    "video_path": str(self.sample_mp4),
                    "country": "DE",
                    "target_category_id": 117,
                    "auto_boost": True,
                },
            )
            self.assertEqual(r_score.status_code, 200)
            self.assertEqual(r_score.json()["grade"], "S")

            r_disp = self.client.post(
                "/api/creator/dispatch-wave",
                json={
                    "video_path": str(self.sample_mp4),
                    "channel_ids": [1, 3],
                    "base_caption": r_score.json()["caption"],
                    "base_hashtags": r_score.json()["hashtags"],
                    "topic": "Autophagy 16h",
                    "target_category_id": 117,
                    "schedule_mode": "immediate_stagger",
                    "stagger_minutes": 18,
                    "mutate_per_channel": True,
                    "mutate_video_hash": True,
                    "enforce_niche_guard": True,
                },
            )
            self.assertEqual(r_disp.status_code, 200)
            self.assertEqual(r_disp.json()["dispatched_count"], 2)
            self.assertEqual(r_disp.json()["ai_generated"], 0)


if __name__ == "__main__":
    unittest.main()
