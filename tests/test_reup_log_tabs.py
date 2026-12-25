import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from bkt_web import server


class FeedLogTabTest(unittest.TestCase):
    def test_feed_lines_land_in_channel_tab(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "storage").mkdir()
            log = base / "storage" / "reup_live.log"

            def fake_reup(**kw):
                # giống _log của reup: tự ghi "[giờ] msg" rồi gọi log_cb
                for msg in ("🔗 Chế độ Gán 1-1: Đã nạp 1 kênh", "⬇️ [1/1] Đang tải video ID abc"):
                    with open(log, "a", encoding="utf-8") as f:
                        f.write(f"[10:00:00] {msg}\n")
                    kw["log_cb"](msg)

            fake_mod = types.SimpleNamespace(auto_reup_channel_to_accounts_sync=fake_reup)
            conn = mock.MagicMock()
            conn.execute.return_value.fetchone.return_value = [1]
            with mock.patch.object(server, "BASE_DIR", base), \
                    mock.patch.dict(sys.modules, {"ssmatool_win_features": fake_mod}), \
                    mock.patch.object(server, "connect_db", return_value=conn):
                server._execute_post_soak_antidup_feed(199, {199}, threading.Lock())  # 199 % 6 + 1 = 2
                res = server.api_ninesnier_reup_live_log(lines=50)
        self.assertEqual(len(res["tabs"]["2"]), 2)
        self.assertTrue(res["tabs"]["2"][1].startswith("[10:00:00] ⬇️"))
        self.assertEqual(res["tabs"]["1"], [])


if __name__ == "__main__":
    unittest.main()
