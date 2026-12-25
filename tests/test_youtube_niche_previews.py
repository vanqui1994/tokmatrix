import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bkt_web import ninesnier_parity as np


SAMPLE_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015"
      xmlns:media="http://search.yahoo.com/mrss/"
      xmlns="http://www.w3.org/2005/Atom">
  <title>Test Channel</title>
  <entry>
    <yt:videoId>HOYmE2mI7IQ</yt:videoId>
    <title>Roundabout clip #1</title>
    <media:group>
      <media:thumbnail url="https://i1.ytimg.com/vi/HOYmE2mI7IQ/hqdefault.jpg"/>
      <media:community>
        <media:statistics views="31339"/>
      </media:community>
    </media:group>
  </entry>
  <entry>
    <yt:videoId>pBMlDXdkfpA</yt:videoId>
    <title>Double Roundabout</title>
    <media:group>
      <media:community>
        <media:statistics views="40549"/>
      </media:community>
    </media:group>
  </entry>
</feed>
"""


class _FakeHttpResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class YoutubeNichePreviewsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        self.patch_db = mock.patch.object(np, "PRIMARY_DB", self.db_path)
        self.patch_db.start()
        np.ensure_ninesnier_parity_schema()

    def tearDown(self):
        self.patch_db.stop()
        self.tmp.cleanup()

    def test_clean_sample_videos_validates_ids_dedupes_and_caps(self):
        raw = [
            {"id": "HOYmE2mI7IQ", "title": "A", "views": "1234"},
            {"id": "HOYmE2mI7IQ", "title": "Dup", "views": 9999},
            {"id": "bad/xss<script>", "title": "Bad", "views": 5},
            {"id": "short", "title": "TooShort", "views": 5},
            {"id": "pBMlDXdkfpA", "title": "B" * 200, "views": -10},
        ]
        cleaned = np._clean_sample_videos(raw, limit=6)
        self.assertEqual(len(cleaned), 2)
        self.assertEqual(cleaned[0], {"id": "HOYmE2mI7IQ", "title": "A", "views": 1234})
        self.assertEqual(cleaned[1]["id"], "pBMlDXdkfpA")
        self.assertEqual(len(cleaned[1]["title"]), 120)
        self.assertEqual(cleaned[1]["views"], 0)

    def test_fetch_yt_channel_samples_parses_atom_rss(self):
        with mock.patch.object(np.urllib.request, "urlopen", return_value=_FakeHttpResp(SAMPLE_RSS)):
            got = np._fetch_yt_channel_samples("UCsB3ERjLGFbbATR0f9cB4Yg", limit=6)
        self.assertEqual(
            got,
            [
                {"id": "HOYmE2mI7IQ", "title": "Roundabout clip #1", "views": 31339},
                {"id": "pBMlDXdkfpA", "title": "Double Roundabout", "views": 40549},
            ],
        )

    def test_fetch_cs_candidate_previews_uses_cache_and_persists_missing(self):
        cached_samples = [{"id": "7apQWVbkcyY", "title": "Cached", "views": 181235}]
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                "INSERT INTO cs_candidates (id, yt_channel_id, url, name, sample_videos_json) VALUES (?, ?, ?, ?, ?)",
                ("cs_cached", "UCcached12345678901234", "https://www.youtube.com/@cached/shorts", "Cached", json.dumps(cached_samples)),
            )
            conn.execute(
                "INSERT INTO cs_candidates (id, yt_channel_id, url, name, sample_videos_json) VALUES (?, ?, ?, ?, ?)",
                ("cs_fresh", "UCsB3ERjLGFbbATR0f9cB4Yg", "https://www.youtube.com/@clearviewdriving/shorts", "Fresh", ""),
            )
            conn.commit()
        finally:
            conn.close()

        with mock.patch.object(np.urllib.request, "urlopen", return_value=_FakeHttpResp(SAMPLE_RSS)) as m_open:
            previews = np.fetch_cs_candidate_previews(["cs_cached", "cs_fresh"])

        self.assertEqual(m_open.call_count, 1)  # chỉ fetch kênh chưa có cache
        self.assertEqual(previews["cs_cached"], cached_samples)
        self.assertEqual(len(previews["cs_fresh"]), 2)
        self.assertEqual(previews["cs_fresh"][0]["id"], "HOYmE2mI7IQ")

        # Verify persisted in SQLite so next call hits DB cache with 0 network calls
        with mock.patch.object(np.urllib.request, "urlopen") as m_open2:
            previews2 = np.fetch_cs_candidate_previews(["cs_fresh"])
        m_open2.assert_not_called()
        self.assertEqual(previews2["cs_fresh"][0]["views"], 31339)


if __name__ == "__main__":
    unittest.main()
