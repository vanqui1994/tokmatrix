"""Unit tests cho tối ưu hoá video chống shadowban & tăng tương tác:
1. `bkt_web/video_sanitizer.py`: khử tag `hyperframes_*` / `Lavf` và chuẩn hoá tên file / `creation_time`.
2. `bkt_web/publish_kit.py`: câu hỏi CTA theo thể loại × ngôn ngữ, hashtag từ khoá chủ đề, và nhãn AI thông minh (`is_realistic_ai_video`).
3. `bkt_web/autopilot/captions.py`: ghép hashtag động từ chủ đề mà không lọt tiếng Việt sang acc ngoại.
"""
import asyncio
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bkt_web import compare_native as cn
from bkt_web import publish_kit as pk
from bkt_web import video_sanitizer as vs
from bkt_web.autopilot import captions


class VideoSanitizerTest(unittest.TestCase):
    def test_strips_hyperframes_and_lavf_tags_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "raw.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-f", "lavfi", "-i", "color=c=black:s=64x64:d=0.5",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                    "-shortest",
                    "-movflags", "+use_metadata_tags",
                    "-metadata", "hyperframes_renderer=hyperframes",
                    "-metadata", "hyperframes_version=0.8.152",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac",
                    str(src),
                ],
                check=True,
                timeout=30,
            )
            has_fp, leaked = vs.has_automation_fingerprint(src)
            self.assertTrue(has_fp)
            self.assertTrue(any("hyperframes" in t for t in leaked), f"Tags: {vs.inspect_metadata_tags(src)}")

            cleaned = vs.sanitize_mp4_for_channel(src, channel_id=63, now=1_760_000_000)
            self.assertNotEqual(cleaned.resolve(), src.resolve())
            self.assertTrue(cleaned.is_file())
            self.assertRegex(cleaned.name, r"^(IMG_\d+|VID_\d+_\d+|lv_0_\d+_\d+)\.mp4$")

            has_fp_after, leaked_after = vs.has_automation_fingerprint(cleaned)
            self.assertFalse(has_fp_after, f"Still leaked tags: {leaked_after}")
            tags_after = vs.inspect_metadata_tags(cleaned)
            self.assertIn("format.creation_time", tags_after)

            vs.cleanup_sanitized_mp4(cleaned, src)
            self.assertFalse(cleaned.exists())
            self.assertTrue(src.is_file())


class PublishKitOptimizationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.videos = Path(self._tmp.name) / "videos"
        self.videos.mkdir()
        self._patch = mock.patch.object(cn, "VIDEOS_DIR", self.videos)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        self._tmp.cleanup()

    def test_cta_question_and_topic_hashtags_in_publish_kit(self):
        slug = "compare-sparta-vs-athens-de"
        d = self.videos / slug
        d.mkdir()
        (d / "meta.json").write_text(json.dumps({"name": "Sparta vs Athen", "lang": "de"}), encoding="utf-8")
        (d / "spec.json").write_text(
            json.dumps({"labelLeft": "Sparta", "labelRight": "Athen", "lang": "de"}),
            encoding="utf-8",
        )
        fake_detail = {
            "type": "compare",
            "lang": "de",
            "spec": {"labelLeft": "Sparta", "labelRight": "Athen"},
            "script": [{"spoken": "Zwei antike Supermächte im direkten Vergleich."}],
            "duration": 45.0,
        }
        with mock.patch.object(cn, "video_detail", return_value=fake_detail):
            kit = asyncio.run(pk.build_publish_kit(slug))

        self.assertIn("Team Sparta oder Team Athen?", kit["ctaQuestion"])
        self.assertIn("Team Sparta oder Team Athen?", kit["caption"])
        self.assertIn("#sparta", kit["topicHashtags"])
        self.assertIn("#athen", kit["topicHashtags"])
        self.assertFalse(kit["aiGenerated"], "2D compare graphic video should not force AIGC label")

    def test_smart_aigc_flag_distinguishes_2d_graphics_from_realistic_ai(self):
        # 1. Science / Chalk without scene photos -> False
        sci = self.videos / "science-black-hole-en"
        sci.mkdir()
        self.assertFalse(pk.is_realistic_ai_video("science-black-hole-en", "science"))

        # 2. Vox with only cut-out sticker -> False
        vox = self.videos / "vox-coffee-en"
        vox.mkdir()
        (vox / "images.json").write_text(
            json.dumps({"items": {"sticker-1": {"source": "antigravity", "dest": "assets/s1.png"}}}),
            encoding="utf-8",
        )
        self.assertFalse(pk.is_realistic_ai_video("vox-coffee-en", "vox"))

        # 3. Mystery / Folklore with realistic AI scene images -> True
        mys = self.videos / "mystery-dyatlov-de"
        mys.mkdir()
        (mys / "images.json").write_text(
            json.dumps({"items": {"scene-1": {"source": "antigravity", "dest": "assets/scene1.jpg"}}}),
            encoding="utf-8",
        )
        self.assertTrue(pk.is_realistic_ai_video("mystery-dyatlov-de", "mystery"))

    def test_autopilot_captions_merges_topic_tags_and_blocks_vietnamese_on_foreign_acc(self):
        tags_de = captions.hashtags_for("deep_space", "de", extra_tags=["#schwarzesloch", "#hố_đen"])
        self.assertIn("#schwarzesloch", tags_de)
        self.assertNotIn("#hố_đen", tags_de)
        self.assertIn("#fürdich", tags_de)


if __name__ == "__main__":
    unittest.main()
