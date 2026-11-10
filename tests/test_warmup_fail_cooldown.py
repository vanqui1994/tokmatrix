import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import ssmatool_win_features as wf


class WarmupFailCooldownTest(unittest.TestCase):
    def test_recent_failure_waits_even_after_earlier_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "t.db"
            c = sqlite3.connect(db)
            c.execute("CREATE TABLE channels (id INTEGER PRIMARY KEY, country TEXT, status TEXT, session_state TEXT)")
            c.executemany("INSERT INTO channels VALUES (?, 'DE', 'OK', '')", [(1,), (2,)])
            wf._ensure_warmup_runs_table(c)
            now = int(time.time())
            c.executemany("INSERT INTO channel_warmup_runs (channel_id, phase, started_at, ok) VALUES (?, 'new', ?, ?)",
                          [(1, now - 3 * 3600, 1), (1, now - 300, 0), (2, now - 3 * 3600, 1)])
            c.commit()
            c.close()
            plan = lambda cid, _db: {"channel_id": cid, "phase": "new", "config": {}}
            with mock.patch.object(wf, "warmup_plan_for_channel", plan), mock.patch.object(wf, "_local_hour", lambda _c: 12):
                due = [p["channel_id"] for p in wf.pick_due_warmup_channels(10, db_path=db)]
        self.assertEqual(due, [2])


if __name__ == "__main__":
    unittest.main()
