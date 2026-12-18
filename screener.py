"""主板横截面筛选。行情金额沿用量脉的元，评分独立于盯盘强弱分。"""
import json
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, date, timedelta
from statistics import mean, median
from urllib.request import urlopen

import market as m

INDEX = ("1.000001", "0.399001", "1.000300")
RISK = re.compile("减持|立案|被调查|风险提示|业绩预亏|预减|退市|行政处罚|重大诉讼|解禁|解除限售")
EVENT = re.compile("中标|签订.*合同|业绩预增|获得.*批复|回购进展|增持计划")
DEFAULTS = dict(capital=400000, limit=40000, risk=2000, daily=6000, draw=8, goal=10)


def budget(body):
    keys = [*DEFAULTS, "pnl", "loss"]
    values = {k: m.number(body.get(k)) for k in keys}
    if any(n is None or abs(n) > 1e9 for n in values.values()):
        raise ValueError("请完整填写风控数据")
    if not (0 < values["risk"] <= values["limit"] <= values["capital"]
            and 0 < values["daily"] <= values["capital"] and 0 < values["draw"] <= 100
            and 0 <= values["goal"] <= 100 and 0 <= values["loss"] <= 100):
        raise ValueError("请核对本金、试仓、亏损额度和百分比")
    return dict(values, confirmed=str(m.now().date()))


def board(code, name="主板"):
    return bool(re.fullmatch(r"(?:60[0135]|00[0123])[0-9]{3}", code)
                and name and not re.search(r"ST|退|^[NC]", name.upper().replace(" ", "")))


def parallel(fn, keys):
    result = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = {pool.submit(fn, k): k for k in keys}
        for task in as_completed(tasks):
            try:
                result[tasks[task]] = task.result()
            except (OSError, ValueError, TypeError, KeyError, IndexError, EOFError):
                pass  # The caller checks coverage before accepting a partial set.
    return result


def metadata(day):
    with urlopen("https://www.cninfo.com.cn/new/data/szse_stock.json", timeout=10) as r:
        codes = sorted({m.secid(x["code"]) for x in json.load(r)["stockList"]
                        if x["category"] == "A股" and board(x["code"], x["zwjc"])})
    period = (day[:4]+"-09-30" if day[5:] >= "11-01" else
              day[:4]+"-06-30" if day[5:] >= "09-01" else
              day[:4]+"-03-31" if day[5:] >= "05-01" else f"{int(day[:4])-1}-09-30")

    def page(n):
        url = ("https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_LICO_FN_CPD"
               "&columns=SECURITY_CODE,SECURITY_NAME_ABBR,REPORTDATE,PUBLISHNAME,YSTZ,SJLTZ"
               f"&filter=(REPORTDATE=%27{period}%27)&pageNumber={n}&pageSize=500"
               "&sortColumns=SECURITY_CODE&sortTypes=1")
        with urlopen(url, timeout=10) as r:
            return json.load(r)["result"]

    first = page(1)
    pages = parallel(page, range(2, min(first["pages"], 20)+1))
    profiles = {r["SECURITY_CODE"]: [r["PUBLISHNAME"], m.number(r["YSTZ"]), m.number(r["SJLTZ"])]
                for block in [first, *pages.values()] for r in block["data"]
                if r.get("PUBLISHNAME") and r["REPORTDATE"][:10] == period}
    if len(codes) < 2500 or len(profiles) < 3000 or 1+len(pages) != first["pages"]:
        raise ValueError("证券名录或行业财报不完整，请稍后重试")
    return dict(day=day, codes=codes, period=period, profiles=profiles)


def announcements(code):
    rows = m.fetch("https://np-anotice-stock.eastmoney.com/api/security/ann?sr=-1&page_size=10"
                   "&page_index=1&ann_type=A&stock_list="+code)["list"]
    return [(a["notice_date"][:10], a["title"]) for a in rows
            if any(c["stock_code"] == code for c in a["codes"])]


def candles(code):
    today = str(m.now().date())
    return [(d, *bar) for d, bar in sorted(m.bars(code, today, 200).items()) if min(bar) > 0]


def shortlist(stocks, profiles):
    groups = defaultdict(list)
    for s in stocks:
        if s["code"] in profiles:
            s["sector"], s["sales"], s["profit"] = profiles[s["code"]]
            groups[s["sector"]].append(s["pct"])
    if sum(map(len, groups.values())) < len(stocks)*.85:
        raise ValueError("行业匹配不足，已暂停评分")
    heat = {k: (median(v), mean(x > 0 for x in v)) for k,v in groups.items() if len(v) >= 5}
    pool = []
    for s in stocks:
        if (s.get("sector") not in heat or not .2 <= s["pct"] <= 5 or s["amount"] < 1e8
                or any(s.get(k) is None for k in ("low","high","avg","turn","ratio","buy","sell"))
                or not .3 <= s["turn"] <= 15 or s["ratio"] <= 0 or s["low"] == s["high"]
                or not 0 < s["low"] <= s["avg"] <= s["price"] <= s["high"]):
            continue
        mid, breadth = heat[s["sector"]]
        s["mid"], s["breadth"] = mid, round(100*breadth)
        s["sectorScore"] = round(min(10,max(0,5+3*mid))+10*breadth)
        s["active"] = s["buy"]/max(1,s["buy"]+s["sell"])
        priority = s["sectorScore"] + min(2,s["ratio"])*3 + s["active"]*10 + min(3,s["pct"])
        pool.append((priority, s))
    selected, counts = [], Counter()
    for _, s in sorted(pool, key=lambda pair: (-pair[0],pair[1]["code"])):
        if counts[s["sector"]] < 3:
            counts[s["sector"]] += 1
            selected.append(s)
        if len(selected) == 18:
            break
    leaders = sorted(heat.items(), key=lambda pair: (-pair[1][0],pair[0]))[:6]
    return selected, [[k,v[0]] for k,v in leaders]


def evaluate(s, day, rows, events, market):
    prior = [r for r in rows if r[0] < day]
    if len(prior) < 20 or abs(prior[-1][2]/s["prev"]-1) > .015:
        return None
    closes = [r[2] for r in prior]
    ma5, ma10, ma20 = [mean(closes[-n:]) for n in (5,10,20)]
    p = s["price"]
    high = max(r[3] for r in prior[-5:])
    since = str(date.fromisoformat(day)-timedelta(days=14))
    news = [title for d,title in events or [] if since <= d <= day]
    danger = next((t for t in news if RISK.search(t)), "")
    event = next((t for t in news if EVENT.search(t)), "")
    positive = sum((s[k] or 0)>0 for k in ("sales","profit"))
    parts = {
        "大盘":round(market/10), "行业":s["sectorScore"],
        "买卖活跃度":min(15,round(10*s["active"])+(5 if s["amount"]>=3e8 else 3)),
        "趋势":5*sum([p>=ma5,ma5>=ma10,ma10>=ma20,p>=high*.98]),
        "量价":(10 if 1.2<=s["ratio"]<=3 else 5)+(5 if p<=s["avg"]*1.02 else 2),
        "公告":0 if danger or events is None else (10 if event else 5),
        "财务与波动":positive*3+(4 if s["high"]/s["low"]<=1.05 else 1)
    }
    score = sum(parts.values())
    top, bottom = round(s["avg"]*1.005,2), round(s["avg"]*.995,2)
    stop = round(max(top*.95, min(bottom*.985,s["low"]*.995)),2)
    flags = []
    if market < 40: flags.append("大盘偏弱")
    if events is None: flags.append("公告未核实")
    if danger: flags.append("风险公告待核查")
    if score < 80: flags.append("未到 80 分")
    if p < ma5 or ma5 < ma10: flags.append("趋势未确认")
    if s["pct"] > 3 or p > top: flags.append("等回踩，不追涨")
    if stop <= 0 or stop >= bottom: flags.append("价差不足")
    return dict(s, score=score, parts=parts, ma=[ma5,ma10,ma20], flags=flags,
                eligible=not danger and events is not None and score>=70,
                news=danger or event or (news[0] if news else ""),
                bottom=bottom, top=top, stop=stop, target=round(top+2*(top-stop),2))


def scan(cache, progress):
    progress("核对指数与交易日")
    quotes = m.tencent_quotes(INDEX)
    if any(k not in quotes or quotes[k]["pct"] is None for k in INDEX):
        raise ValueError("指数行情缺失")
    indices = [quotes[k] for k in INDEX]
    stamp = min(q["ts"] for q in indices)
    when = datetime.fromtimestamp(stamp, m.CN)
    now = m.now()
    day = str(when.date())
    if when.date()>now.date() or when.strftime("%H:%M")<"09:30" or max(q["ts"] for q in indices)-stamp>900:
        raise ValueError("指数时间异常或尚未开盘")
    if m.session(now) and not -120 <= now.timestamp()-stamp <= 900:
        raise ValueError("交易时段未收到当日有效指数，暂停选股")
    if cache.get("day") != day:
        progress("读取主板名录、行业和财报")
        cache = metadata(day)
    codes = cache["codes"]
    progress(f"批量扫描 {len(codes)} 个代码")
    batches = [tuple(codes[i:i+160]) for i in range(0,len(codes),160)]
    pages = parallel(m.tencent_quotes, batches)
    stocks = [dict(s,code=k[2:]) for page in pages.values() for k,s in page.items()
              if abs(s["ts"]-stamp)<=900 and board(k[2:],s["name"]) and s["pct"] is not None
              and all((s[f] or 0)>0 for f in ("amount","volume","prev","price"))]
    if len(stocks)<max(2300,len(codes)*.80) or len(pages)!=len(batches):
        raise ValueError(f"有效行情不足（{len(stocks)}/{len(codes)}），未更新名单")
    up = sum(s["pct"]>0 for s in stocks)
    down = sum(s["pct"]<0 for s in stocks)
    score = sum(20 for q in indices if q["pct"]>0) + round(40*up/len(stocks))
    pool, sectors = shortlist(stocks, cache["profiles"])
    keys = [s["code"] for s in pool]
    progress(f"核对 {len(keys)} 只初筛股的日线与公告")
    history = parallel(candles, keys)
    news = parallel(announcements, keys)
    ranked = [evaluate(s,day,history[s["code"]],news.get(s["code"]),score)
              for s in pool if s["code"] in history]
    ranked = [s for s in ranked if s]
    if keys and (not news or len(ranked)<.75*len(keys)):
        raise ValueError("日线或公告覆盖不足，未更新名单")
    ranked.sort(key=lambda s: (bool(s["flags"]),-s["score"],s["code"]))
    picks, seen = [], set()
    for s in ranked:
        if s["eligible"] and s["sector"] not in seen:
            picks.append(s["code"])
            seen.add(s["sector"])
        if len(picks)==3:
            break
    return dict(day=day,time=when.strftime("%H:%M"),stamp=stamp,indices=indices,score=score,
                up=up,down=down,total=len(codes),count=len(stocks),sectors=sectors,ranked=ranked,
                initial=len(keys),verified=len(news),picks=picks,period=cache["period"]), cache


def completed(code):
    now = m.now()
    return [r for r in candles(code) if r[0]<str(now.date()) or (r[0]==str(now.date()) and now.hour>=15)]


def backtest(code, hold):
    if not board(code):
        raise ValueError("请输入沪深主板代码")
    rows = completed(code)
    if len(rows)<30:
        raise ValueError("完整日线不足")
    trades, i = [], 19
    while i+hold < len(rows):
        closes = [r[2] for r in rows[i-19:i+1]]
        price, entry = closes[-1], rows[i+1][1]
        if (price >= mean(closes[-5:]) >= mean(closes[-10:]) >= mean(closes)
                and 1.002 <= price/closes[-2] <= 1.03 and entry/price < 1.095):
            end = i+hold
            while end<len(rows) and rows[end][2]/rows[end-1][2]<=.905:
                end += 1
            if end == len(rows):
                break
            trades.append([rows[i+1][0],rows[end][0],round((rows[end][2]/entry-1)*100-.15,2)])
            i = end
        else:
            i += 1
    return dict(first=rows[0][0],last=rows[-1][0],trades=trades)


def review(history, hold):
    codes = {s["code"] for h in history[:10] for s in h["items"]}
    data = parallel(completed,codes)
    results = []
    for h in history[:10]:
        for s in h["items"]:
            rows = data.get(s["code"],[])
            days = [r for r in rows if r[0]>h["day"]]
            first = next((r for r in rows if r[0]==h["day"]),None)
            note, gain = "未到期或缺数据", None
            if first and len(days)>=hold:
                if days[0][1]/first[2]>=1.095 or days[hold-1][2]/days[hold-2][2]<=.905:
                    note = "疑似涨跌停，未计"
                else:
                    gain = round((days[hold-1][2]/days[0][1]-1)*100-.15,2)
                    note = days[hold-1][0]
            results.append([h["day"],s["name"],s["code"],gain,note])
    return results
