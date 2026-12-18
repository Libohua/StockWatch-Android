"""Offline phone adapter tests. No Android SDK, real portfolio or network access."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from android.app.src.main.python.mobile import Engine
from app import Watch


class MobileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.callback = Mock()
        self.engine = self.create()

    def create(self):
        with patch.object(Watch, "loop"):
            engine = Engine(self.root, self.callback)
        w = engine.watch
        self.addCleanup(w.db.close)
        for pool in (w.speaker, w.history_pool, w.desk.pool, w.desk.push_pool):
            self.addCleanup(pool.shutdown)
        return engine

    def send(self, op, **fields):
        return json.loads(self.engine.request(json.dumps(dict(op=op, **fields))))

    def test_local_database(self):
        self.assertTrue((self.root / "watch.sqlite3").exists())
        self.assertEqual(len(json.loads(self.engine.request(""))["stocks"]), 3)
        self.assertIn("result", self.send("save", code="600330", cost=12, shares=100, upper=15))
        data = json.loads(self.create().request(""))
        cfg = next(s["config"] for s in data["stocks"] if s["config"]["code"] == "600330")
        self.assertEqual((cfg["cost"], cfg["shares"], cfg["upper"]), (12, 100, 15))
        self.assertIn("result", self.send("remove", code="600330"))
        self.assertEqual(len(json.loads(self.engine.request(""))["stocks"]), 2)

    def test_permissions_and_validation(self):
        for op in ("stop", "phone", "testPhone", "analyze", "unknown"):
            self.assertIn("error", self.send(op))
        self.assertIn("error", self.send("save", code="600330", lower=18, upper=15))
        self.assertIn("error", json.loads(self.engine.request("x" * 8193)))
        self.assertIn("error", json.loads(self.engine.request("[]")))
        self.assertIn("error", json.loads(self.engine.request("{")))

    def test_screen_and_review(self):
        self.assertIn("budget", self.send("screen", cmd="load")["result"])
        self.assertIn("rows", self.send("review")["result"])

    def test_lifecycle_and_voice(self):
        self.assertFalse(self.engine.active.is_set())
        self.engine.running(True)
        self.assertTrue(self.engine.active.is_set())
        self.send("test")
        self.engine.watch.speaker.shutdown()
        self.callback.onAlert.assert_called_once_with("量脉提醒，语音预警测试成功。", True)
        self.engine.running(False)
        self.assertFalse(self.engine.active.is_set())


if __name__ == "__main__":
    unittest.main()
