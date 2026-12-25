import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from bkt_web import server
from bkt_web.db_utils import connect_db


class SchedulerIndexTest(unittest.TestCase):
    def test_per_channel_task_lookup_uses_an_index(self):
        """Scheduler tra upload_tasks theo kênh khi đang giữ khoá ghi; quét cả bảng làm "database is locked"."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "t.db"
            with mock.patch.object(server, "DB_PATH", db):
                server.init_db()
            with closing(connect_db(db)) as conn:
                plan = " ".join(r[3] for r in conn.execute(
                    "EXPLAIN QUERY PLAN SELECT MAX(created_at) FROM upload_tasks WHERE channel_id=1"))
        self.assertIn("idx_upload_tasks_channel", plan)

    def test_scheduler_can_name_sqlite3_errors(self):
        self.assertTrue(hasattr(server, "sqlite3"))


if __name__ == "__main__":
    unittest.main()
