"""Offline checks: python -B -m unittest -v"""
import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch, Mock
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import app
import market as m


T = datetime(2026, 12, 18, 10, 30, tzinfo=m.CN)


def sample(t=T):
    return dict(price=15, high=16, flow=-300000, avg=15.1, volume=18000, ts=int(t.timestamp()))


class Quotes(unittest.TestCase):
    def test_validate(self):
        self.assertEqual(m.secid("000001"), "0.000001")
        self.assertEqual(m.secid("603256"), "1.603256")
        for values in (dict(code="invalid"), dict(shares=1.2, cost=3), dict(cost=1),
                       dict(upper=10, lower=11), dict(out="nan"), dict(profit=10)):
            with self.assertRaises(ValueError):
                m.validate({"code": "600330", **values})

    def test_session(self):
        self.assertTrue(m.fresh(sample(), T))
        self.assertFalse(m.fresh(sample(), T+timedelta(seconds=46)))
        self.assertFalse(m.fresh(sample(), T-timedelta(days=1)))
        for clock in (T.replace(hour=12), T.replace(hour=16), T+timedelta(days=1)):
            self.assertFalse(m.fresh(sample(clock), clock))
        self.assertFalse(m.fresh(dict(sample(), volume=0), T))

    def test_fields(self):
        row = dict(f12="600330", f13=1, f14="天通股份", f124=T.timestamp(),
                   f2=15, f5=100, f6=145000, f62="-", f66=0, f72="-")
        with patch.object(m, "fetch", return_value={"diff":[row]}):
            q = m.quotes(["1.600330"])["1.600330"]
        self.assertEqual(q["avg"], 14.5)
        self.assertEqual(q["xl"], 0)
        self.assertIsNone(q["flow"])
        self.assertFalse(list(m.signals(dict(out=10), q)))

    def test_windows(self):
        q = sample()
        data = [(q["ts"]-n,16,q["flow"]+n*100) for n in range(900,0,-5)]
        result = m.rolling(q, data)
        self.assertAlmostEqual(result["pct5"], -6.25)
        self.assertEqual(result["flow5"], -30000)
        self.assertEqual(result["flow15"], -90000)
        self.assertIsNone(m.rolling(q, data[:-16])["flow5"])
        self.assertIsNone(m.rolling(q, data[-10:])["pct5"])

    def test_conditions(self):
        config = dict(name="天通股份", lower=15, upper=17, drop=2, out=30, profit=50, draw=6.25, cost=10)
        hits = dict(m.signals(config, dict(sample(), pct5=-2)))
        self.assertEqual(set(hits), {"lower", "drop", "out", "profit", "draw"})
        self.assertIn("upper", dict(m.signals(config, dict(sample(), price=17))))


class Service(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"test.sqlite3"
        patcher = patch.object(m, "history", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.watch = self.open_db()

    def open_db(self):
        w = app.Watch(self.path)
        w.speaker.submit = Mock()
        self.addCleanup(w.db.close)
        self.addCleanup(w.history_pool.shutdown)
        return w

    def test_alarm_once_even_on_restart(self):
        w = self.watch
        w.action(dict(op="save",code="600330",cost=12,shares=100,lower=15))
        w.action(dict(op="voice",enabled=True))
        for t in (T, T+timedelta(seconds=5)):
            with w.lock, w.db:
                w.record("600330", sample(t), t)
        self.assertEqual(w.speaker.submit.call_count, 1)
        w2 = self.open_db()
        self.assertTrue(w2.voice)
        self.assertEqual(w2.items["600330"]["shares"], 100)
        with w2.lock, w2.db:
            w2.record("600330", sample(), T)
            self.assertFalse(w2.speaker.submit.called)
            next_day = T + timedelta(days=3)
            w2.record("600330", sample(next_day), next_day)
        self.assertEqual(len(w2.state()["alerts"]), 2)

    def test_stale_no_alert(self):
        w = self.watch
        w.action(dict(op="save",code="600330",upper=10))
        with patch.object(m, "now", return_value=T), patch.object(m, "quotes", return_value={
                "1.600330": sample(T-timedelta(minutes=3))}):
            w.poll()
            self.assertFalse(w.state()["stocks"][1]["q"]["live"])
        self.assertFalse(w.speaker.submit.called)
        self.assertFalse(w.state()["alerts"])

    def test_single_instance(self):
        with app.LocalServer((app.HOST, 0), app.Handler) as server:
            with self.assertRaises(OSError):
                app.LocalServer(server.server_address, app.Handler).server_close()

    def test_http(self):
        server = app.LocalServer((app.HOST, 0), app.Handler)
        server.watch = self.watch
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://{app.HOST}:{server.server_port}"
        for path in app.FILES:
            with urlopen(url+path) as r:
                self.assertGreater(len(r.read()), 100)
        def post(body, origin=url):
            req = Request(url+"/api/action", json.dumps(body).encode(),
                          {"Content-Type":"application/json","Origin":origin})
            with urlopen(req) as r:
                self.assertTrue(json.load(r)["ok"])
        with self.assertRaises(HTTPError) as e:
            post(dict(op="remove",code="603256"), "http://example.org")
        self.assertEqual(e.exception.code, 403)
        with patch.object(m, "quotes", return_value={"0.000001":{"name":"平安银行"}}):
            post(dict(op="save",code="000001"))
        with urlopen(url+"/api/state") as r:
            self.assertEqual(len(json.load(r)["stocks"]), 4)
        post(dict(op="remove",code="000001"))
        self.assertEqual(set(self.watch.items), set(m.DEFAULTS))
        post(dict(op="stop"))
        worker.join(timeout=3)
        self.assertFalse(worker.is_alive())


if __name__ == "__main__":
    unittest.main()
