import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
import market as m
import screener as sc


class ScreenerTests(unittest.TestCase):
    def test_board_and_budget(self):
        self.assertTrue(sc.board("600011", "正常"))
        for code in ("688001", "300001", "301001", "920001", "200010"):
            self.assertFalse(sc.board(code))
        for name in ("*ST测试", "S T 测试", "测试退", "N新股"):
            self.assertFalse(sc.board("600011",name))
        self.assertEqual(sc.budget(dict(sc.DEFAULTS,pnl=-250,loss=1))["capital"],400000)
        with self.assertRaises(ValueError):
            sc.budget(dict(sc.DEFAULTS,pnl=0,loss=8,limit=500000))

    def test_risk_excludes_candidate(self):
        s = dict(price=10.2,prev=10,low=9.99,high=10.3,avg=10.17,pct=2,amount=6e8,
                 active=.6,sales=10,profit=20,sectorScore=19,ratio=1.8)
        rows = [("2026-10-10",10,10,10,10,200)]*20
        day = "2026-12-18"
        clean = sc.evaluate(s,day,rows,[],80)
        self.assertEqual(clean["flags"],[])
        self.assertTrue(clean["eligible"])
        self.assertLess(clean["stop"],clean["bottom"])
        self.assertFalse(sc.evaluate(s,day,rows,None,80)["eligible"])
        self.assertFalse(sc.evaluate(s,day,rows,[(day,"减持计划")],80)["eligible"])
        self.assertIn("大盘偏弱",sc.evaluate(s,day,rows,[],35)["flags"])

    def test_no_same_day_entry(self):
        rows = [(str(i),100+i,100+i,101+i,99+i,100) for i in range(30)]
        with patch.object(sc,"completed",return_value=rows):
            trades = sc.backtest("600011",5)["trades"]
            self.assertEqual(trades,[["20","24",round(100*4/120-.15,2)],
                                     ["25","29",round(100*4/125-.15,2)]])

    def test_cache_and_non_destructive_tracking(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"watch.sqlite3"
            w = app.Watch(path)
            code = next(iter(w.items))
            w.action(dict(op="save",code=code,shares=200,cost=10,lower=8))
            new = "600011"
            rows = [dict(code=c,name="示例",score=90,price=10,flags=[]) for c in (code,new)]
            snap = dict(stamp=100,day=str(m.now().date()),time="10:00",ranked=rows,picks=[code,new])
            with patch.object(sc,"scan",return_value=(snap,{})):
                w.run_scan()
                w.run_scan()
            self.assertEqual(len(w.screen_history),1)
            for c in (code,new,new):
                w.action(dict(op="screen",cmd="track",code=c))
            self.assertEqual(w.items[code]["shares"],200)
            self.assertEqual(w.items[code]["lower"],8)
            self.assertEqual(set(w.items[new]),{"code","name"})
            with patch.object(sc,"scan",side_effect=OSError("offline")):
                w.run_scan()
            self.assertTrue(w.screen["cached"])
            self.assertTrue(w.screen["error"])
            self.assertEqual(w.screen_data,snap)
            w.db.close()
            reopened = app.Watch(path)
            self.assertTrue(reopened.screen["cached"])
            self.assertEqual(reopened.screen_data,snap)
            self.assertEqual(reopened.items,w.items)
            reopened.db.close()
