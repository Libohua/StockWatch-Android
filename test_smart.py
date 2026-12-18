import json
import unittest
from datetime import datetime,timedelta
from unittest.mock import Mock,patch

import app
import market as m
import smart


T = datetime(2026,12,18,15,6,tzinfo=m.CN)


class AnalysisTests(unittest.TestCase):
    def test_extract_and_link(self):
        body = "董事会及全体董事保证本公告内容不存在虚假记载。公司累计回购股份合计达到58.70万股。公司暂未披露后续回购进度。"
        item = smart.story("<b>回购</b>进展","2026-12-02","url","公告",body)
        self.assertEqual(item["topic"],"股本变动")
        self.assertTrue(any("58.70" in s for s in item["excerpts"]))
        self.assertTrue(all(s in body and "虚假记载" not in s for s in item["excerpts"]))

    def test_disclosure_identity(self):
        key="AN202612151832744483"
        row=dict(art_code=key,codes=[{"stock_code":"600410"}],title="异常波动",notice_date="2026-12-16 00:00:00")
        with patch.object(m,"fetch",side_effect=[{"list":[row]}, {"art_code":"other","notice_content":"wrong body"}]):
            self.assertFalse(smart.disclosures("600410")[0]["excerpts"])
        with patch.object(m,"fetch",return_value={"list":[row]}):
            self.assertEqual(smart.disclosures("600330"),[])

    def test_us_reference_dates(self):
        q = {"date":"2026-12-18","pct":-1}
        quotes = {k:{"pct":2,"day":"2026-12-17"} for k in smart.TICKERS}
        self.assertEqual(smart.compare("光通信",q,quotes)["label"],"方向分化")
        quotes["LITE"]["day"]="2026-12-16"
        self.assertIsNone(smart.compare("光通信",q,quotes)["avg"])
        q["date"]="2026-12-17"
        self.assertEqual(smart.compare("",q,quotes)["label"],"交易日未对齐")

    def test_bad_source_preserves_previous_feed(self):
        desk=smart.Desk()
        tag=("news","600330")
        desk.load(tag,lambda:["old"],())
        desk.load(tag,Mock(side_effect=TimeoutError),())
        self.assertTrue(desk.cache[tag]["error"])
        self.assertEqual(desk.cache[tag]["data"],["old"])

    def test_model_input_is_only_public_material(self):
        article=smart.story("业绩预告","2026-12-16","url","公告","公司披露了前三季度营业收入。")
        fake=Mock()
        tags=Mock()
        tags.read.return_value=b'{"models":[{"name":"test:cloud"},{"name":"local"}]}'
        response=Mock()
        response.read.return_value=b'{"response":"ok"}'
        from contextlib import nullcontext
        fake.open.side_effect=[nullcontext(tags), nullcontext(response)]
        with patch.object(smart,"build_opener",return_value=fake):
            result=smart.local_ai([dict(article,cost="SECRET_COST")])
        request=fake.open.call_args.args[0]
        self.assertNotIn("SECRET_COST",json.loads(request.data)["prompt"])
        self.assertEqual(request.full_url,"http://127.0.0.1:11434/api/generate")
        self.assertEqual(result["model"],"local")


class DeskTests(unittest.TestCase):
    def setUp(self):
        w=self.w=app.Watch(":memory:")
        self.addCleanup(w.db.close)
        for pool in (w.history_pool,w.speaker,w.desk.pool,w.desk.push_pool):
            self.addCleanup(pool.shutdown)
        w.items={"600330":dict(name="天通股份",code="600330",shares=100,cost=13)}
        self.quote=dict(price=15,prev=14,open=14,high=16,low=13,volume=300,avg=14.4,
                        pct=7.14,flow=None,ts=T.replace(minute=0).timestamp())
        w.latest["1.600330"]=self.quote

    def test_archive_window_and_idempotence(self):
        w=self.w
        with patch.object(m,"now",return_value=T):
            w.archive(T.replace(minute=1))
            self.assertFalse(w.state()["reports"])
            w.archive(T)
            self.quote["price"]=16
            w.archive(T)
            r=w.action(dict(op="review",day="2026-12-18"))
            self.assertEqual(r["pnl"],100)
            self.assertEqual(w.action(dict(op="review"))["pnl"],200)
            self.assertEqual(w.state()["reports"],["2026-12-18"])
        later=T+timedelta(days=3)
        with patch.object(m,"now",return_value=later):
            w.archive(later)
            self.assertEqual(w.state()["reports"],["2026-12-18"])

    def test_missing_position_not_zero(self):
        w=self.w
        w.items["603256"]=dict(name="宏和科技",code="603256",shares=100,cost=72)
        with patch.object(m,"now",return_value=T):
            w.archive(T)
            self.assertFalse(w.state()["reports"])
            w.archive(T.replace(minute=21))
            r=w.action(dict(op="review",day="2026-12-18"))
            self.assertIsNone(r["pnl"])
            self.assertEqual(r["omitted"],["宏和科技"])

    def test_no_intraday_close(self):
        self.quote["ts"]=T.replace(hour=11,minute=30).timestamp()
        with patch.object(m,"now",return_value=T):
            self.w.archive(T.replace(minute=30))
            self.assertFalse(self.w.state()["reports"])

    def test_phone_opt_in_and_minimal_content(self):
        w=self.w
        token="dummy-token-for-unit-tests"
        w.speaker.submit=Mock()
        w.items["600330"]["upper"]=14.82
        with patch.object(smart,"send_phone",return_value=True) as send,patch.object(m,"history",return_value={}):
            w.desk.push("not enabled")
            send.assert_not_called()
            w.action(dict(op="phone",token=token))
            with w.lock,w.db:
                for _ in range(2):
                    w.record("600330",dict(self.quote),T.replace(minute=0))
            w.desk.push_pool.shutdown()
            send.assert_called_once()
            self.assertNotIn("14.82",send.call_args.args[1])
            self.assertIn("600330",send.call_args.args[1])
            self.assertNotIn(token,json.dumps(w.state()))
            w.cache_feeds()
            self.assertNotIn(token,str(w.db.execute("SELECT * FROM settings").fetchall()))
            w.action(dict(op="phone",token=""))
            self.assertFalse(w.desk.token)


if __name__=="__main__":
    unittest.main()
