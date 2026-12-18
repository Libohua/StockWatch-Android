import unittest
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch

import analysis_pro as pro
import app
import market as m


def series(n=90, delta=1):
    data = {}
    for i in range(n):
        p = 100+i*delta
        data[(date(2026,1,1)+timedelta(days=i)).isoformat()] = [p,p,p,p,100]
    return data


class Professional(unittest.TestCase):
    def test_indicators(self):
        bars = pro.indicators(series(), {})
        last = bars[-1]
        self.assertEqual(last["ma5"],187)
        self.assertEqual(last["ma60"],159.5)
        self.assertAlmostEqual(last["dif"],7,delta=.05)
        self.assertEqual((last["rsi"],last["mfi"]),(100,100))
        falling = pro.indicators(series(delta=-1),{})[-1]
        self.assertEqual((falling["rsi"],falling["mfi"]),(0,0))
        flat = pro.indicators(series(delta=0),{})[-1]
        self.assertEqual(flat["rsi"],50)
        self.assertEqual(flat["macd"],0)
        self.assertIsNone(bars[13]["rsi"])
        self.assertIsNone(bars[32]["macd"])

    def test_replace_candle_without_duplicate(self):
        data = series(5)
        q = dict(date="2026-01-05", price=105, open=104, high=106, low=103, volume=20)
        bars = pro.indicators(data,q)
        self.assertEqual(len(bars),5)
        self.assertEqual(bars[-1]["ma5"],102.2)
        self.assertEqual(data[q["date"]][1],104)
        q["date"]="2026-01-06"
        self.assertEqual(len(pro.indicators(data,q)),6)

    def test_peer_basket(self):
        cfg = pro.settings(dict(group="自定义",peers="600330 300308，300502 300308"), "600330","2026-12-18")
        cfg["code"]="600330"
        self.assertEqual(cfg["peers"],"300308 300502")
        lookup = {"0.300308":dict(name="A",date="d",time="t",pct=3,volume=10,live=True),
                  "0.300502":dict(name="B",date="d",time="t",pct=-1,volume=20,live=True)}
        q = dict(pct=2,date="d")
        links = pro.linkage(cfg,q,lookup.get,True)
        self.assertEqual((links["avg"],links["spread"]),(1,1))
        lookup["0.300502"]["live"]=False
        self.assertIsNone(pro.linkage(cfg,q,lookup.get,True)["avg"])
        with self.assertRaises(ValueError):
            pro.settings(dict(group="自定义",peers="600330 000001"),"600330","d")

    def test_score_and_coverage(self):
        bars = pro.indicators(series(),{})
        day = bars[-1]["day"]
        q = dict(date=day, flow=100, amount=1000, pct=5, ratio=2, live=True, volume=20)
        inputs = [dict(newsDay=day,news="利好"),q,bars,dict(avg=5,spread=0),[q]*4,True]
        self.assertEqual(pro.score(*inputs)["value"],100)
        q.update(snapshot="11:30")
        inputs[0]["newsDay"]="old"
        self.assertEqual(pro.score(*inputs)["coverage"],65)
        inputs[2]=[]
        self.assertIsNone(pro.score(*inputs)["value"])
        q.update(live=False)
        self.assertEqual(pro.score(*inputs)["coverage"],0)

    def test_fallback_and_amount(self):
        fields = [""]*52
        for i,n in ((1,"天通股份"),(2,"600330"),(3,"14.81"),(30,"20261218103000"),
                    (35,"14.81/288394/437073776"),(49,"1.86")):
            fields[i]=n
        response=Mock()
        response.read.return_value=('v_sh600330="'+'~'.join(fields)+'";').encode("gbk")
        with patch.object(m,"east_quotes",side_effect=ConnectionError()), patch.object(m,"urlopen") as get:
            get.return_value.__enter__.return_value=response
            q=m.quotes(["1.600330"])["1.600330"]
        self.assertEqual(q["amount"],437073776)
        self.assertEqual(q["ratio"],1.86)
        self.assertIsNone(q["flow"])

    def test_snapshot_cannot_trigger_or_score(self):
        w=app.Watch(":memory:")
        self.addCleanup(w.db.close)
        self.addCleanup(w.history_pool.shutdown)
        self.addCleanup(w.speaker.shutdown)
        w.speaker.submit=Mock()
        t=datetime(2026,12,18,10,30,tzinfo=m.CN)
        w.action(dict(op="save", code="600330", out=1))
        quote=dict(ts=t.timestamp(),name="天通股份",open=15,price=15,high=15,low=15,volume=20,avg=15,flow=None)
        def load(code,day,kind):
            return {day:dict(flow=-1230000)} if kind=="daily" else {}
        with patch.object(m,"now",return_value=t), patch.object(m,"quotes",return_value={"1.600330":quote}), patch.object(m,"history",side_effect=load):
            w.poll()
            w.history_pool.shutdown()
            w.poll()
            result=w.state()["stocks"][1]
        self.assertTrue(result["q"]["snapshot"])
        self.assertEqual(result["q"]["flow"],-1230000)
        self.assertIsNone(result["rating"]["parts"][0]["points"])
        self.assertIsNone(quote["flow"])
        self.assertFalse(w.speaker.submit.called)

    def test_flow_column_mapping(self):
        with patch.object(m,"fetch",return_value={"klines":["2026-12-18,10,-4,-6,3,7"]}):
            row=m.daily_flows("603256")["2026-12-18"]
        self.assertEqual(row,dict(flow=10,small=-4,medium=-6,large=3,xl=7))
