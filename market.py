"""沪深 A 股行情。金额统一使用元，时间使用北京时间。"""
import json
import math
import re
from datetime import datetime, timedelta, timezone
from urllib.request import Request, urlopen

CN = timezone(timedelta(hours=8))
DEFAULTS = {"603256": "宏和科技", "600330": "天通股份", "600410": "华胜天成"}
INDICES = ["1.000001", "0.399001", "0.399006", "1.000688"]
RULES = {
    "upper": "价格达到上限",
    "lower": "价格达到下限",
    "drop": "5 分钟跌幅达到",
    "out": "当日主力净流出达到",
    "profit": "持仓浮盈达到",
    "draw": "距日内高点回撤达到",
}


def now():
    return datetime.now(CN)


def session(t):
    """Only a time window; a fresh quote is also mandatory (e.g. holidays)."""
    if t.weekday() >= 5:
        return False
    hm = t.strftime("%H:%M")
    return "09:30" <= hm <= "11:30" or "13:00" <= hm <= "15:00"


def fresh(q, t):
    stamp = datetime.fromtimestamp(q["ts"], CN)
    return (session(t) and session(stamp) and -5 <= t.timestamp() - q["ts"] <= 45
            and (q["volume"] or 0) > 0)


def secid(code):
    if not re.fullmatch(r"(?:60[0135]|688|00[0123]|30[01])[0-9]{3}", code):
        raise ValueError("请输入沪深 A 股六位代码")
    return ("1." if code.startswith("6") else "0.") + code


def fetch(url):
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"})
    with urlopen(request, timeout=4) as reply:
        return json.load(reply)["data"]


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def east_quotes(ids):
    data = fetch("https://push2.eastmoney.com/api/qt/ulist.np/get?secids=" + ",".join(ids)
                 + "&fields=f12,f13,f14,f2,f3,f5,f6,f8,f10,f15,f16,f17,f18,f62,f66,f72,f78,f84,f124&fltt=2")
    result = {}
    for row in (data or {}).get("diff", []):
        key = f"{row['f13']}.{row['f12']}"
        if key not in ids:
            continue
        q = {name: number(row.get("f" + str(i))) for i, name in [
            (2, "price"), (3, "pct"), (5, "volume"), (6, "amount"), (8, "turn"), (10, "ratio"),
            (15, "high"), (16, "low"), (17, "open"), (18, "prev"), (62, "flow"), (66, "xl"),
            (72, "large"), (78, "medium"), (84, "small"), (124, "ts")]}
        if not q["ts"] or not q["price"] or q["price"] <= 0:
            continue
        q["name"] = row["f14"]
        q["source"] = "东方财富"
        q["avg"] = q["amount"] / (q["volume"] * 100) if q["volume"] and q["amount"] else None
        result[key] = q
    return result


def symbol(key):
    return ("sh" if key.startswith("1.") else "sz") + key[2:]


def tencent_quotes(ids):
    if not ids:
        return {}
    names = {symbol(key): key for key in ids}
    with urlopen("https://qt.gtimg.cn/q=" + ",".join(names), timeout=4) as reply:
        raw = reply.read().decode("gbk", "replace")
    result = {}
    for name, value in re.findall(r'v_((?:sh|sz)\d{6})="([^"]+)"', raw):
        f = value.split("~")
        if name not in names or len(f) <= 51 or name[2:] != f[2]:
            continue
        try:
            ts = datetime.strptime(f[30], "%Y%m%d%H%M%S").replace(tzinfo=CN)
        except ValueError:
            continue
        q = {key: number(f[i]) for i, key in [(3,"price"), (4,"prev"), (5,"open"), (6,"volume"),
             (7,"buy"), (8,"sell"),
             (32,"pct"), (33,"high"), (34,"low"), (38,"turn"), (49,"ratio"), (51,"avg")]}
        if (q["price"] or 0) <= 0:
            continue
        amount = number(f[35].split("/")[-1]) if "/" in f[35] else None
        if amount is None and number(f[37]) is not None:
            amount = number(f[37])*10000
        result[names[name]] = dict(q, name=f[1], ts=int(ts.timestamp()), amount=amount, source="腾讯",
                                   flow=None, xl=None, large=None, medium=None, small=None)
    return result


def quotes(ids, *, peers=(), fallback=False):
    try:
        data = {} if fallback else east_quotes(ids)
    except (OSError, ValueError, KeyError, TypeError):
        data = {}
    missing = [k for k in dict.fromkeys([*ids, *peers]) if k not in data]
    if missing:
        try:
            data.update(tencent_quotes(missing))
        except (OSError, ValueError, KeyError, TypeError):
            if not data:
                raise
    return data


def daily_flows(code):
    data = fetch("https://push2his.eastmoney.com/api/qt/stock/fflow/kline/get?secid=" + secid(code) +
                 "&klt=101&lmt=12&fields1=f1,f2,f3,f7&fields2=f51,f52,f53,f54,f55,f56")
    # Eastmoney daily rows: date, main, small, medium, large, extra-large.
    rows = [line.split(",") for line in data["klines"]]
    return {r[0]: dict(zip(("flow","small","medium","large","xl"), map(number,r[1:6])))
            for r in rows if len(r) >= 6 and re.fullmatch(r"\d{4}-\d\d-\d\d", r[0])}


def bars(code, day, limit=180):
    key = symbol(secid(code))
    try:
        with urlopen("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=" +
                     key + f",day,,,{limit},qfq", timeout=5) as reply:
            data = json.load(reply)["data"][key]
            rows = data.get("qfqday") or data["day"]
            if not rows:
                raise ValueError("日线为空")
    except (OSError, ValueError, KeyError, TypeError):
        data = fetch("https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=" + secid(code) +
                     f"&klt=101&fqt=1&end=20500101&lmt={limit}&fields1=f1,f2,f3,f4,f5,f6"
                     "&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61")
        rows = [line.split(",") for line in data["klines"]]
    result = {}
    for r in rows:
        if len(r) < 6 or not re.fullmatch(r"\d{4}-\d\d-\d\d", r[0]) or r[0] > day:
            continue
        values = list(map(number, r[1:6]))
        if None not in values:
            result[r[0]] = values
    return result


def history(code, day, kind):
    if kind == "bars":
        return bars(code, day)
    if kind == "daily":
        return daily_flows(code)
    key = symbol(secid(code))
    try:
        with urlopen("https://web.ifzq.gtimg.cn/appstock/app/minute/query?code=" + key, timeout=4) as reply:
            data = json.load(reply)["data"][key]["data"]
        if data["date"] == day.replace("-", ""):
            result = {}
            for item in data["data"]:
                hm, price, lots, amount = item.split()[:4]
                if "0930" <= hm <= "1500" and float(price) > 0:
                    result[hm[:2]+":"+hm[2:]] = [float(price), float(amount)/float(lots)/100 if float(lots) else None]
            if result:
                return result
    except (OSError, ValueError, KeyError, TypeError):
        pass
    base = "https://push2his.eastmoney.com/api/qt/stock/"
    data = fetch(base + "trends2/get?secid=" + secid(code) +
                 "&ndays=1&fields1=f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11&fields2=f51,f52,f53,f54,f55,f56,f57,f58")
    rows = [line.split(",") for line in data["trends"]]
    return {r[0][11:16]: [number(r[2]), number(r[7])] for r in rows
            if r[0][:10] == day and "09:30" <= r[0][11:16] <= "15:00" and (number(r[2]) or 0) > 0}


def rolling(q, samples):
    """Use only nearly continuous local samples, never bridge lunch or a long outage."""
    values = {"flow5": None, "flow15": None, "pct5": None}
    end = q["ts"]
    last = end
    for ts, price, flow in reversed(samples):
        if last - ts > 45:
            break
        last = ts
        age = end - ts
        if 300 <= age <= 320 and values["pct5"] is None:
            values["pct5"] = (q["price"] / price - 1) * 100
            if q["flow"] is not None and flow is not None:
                values["flow5"] = q["flow"] - flow
        if age >= 900:
            if age <= 920 and q["flow"] is not None and flow is not None:
                values["flow15"] = q["flow"] - flow
            break
    return values


def validate(body):
    code = str(body.get("code", "")).strip()
    secid(code)
    fields = {"code": code}
    for key in ("cost", "shares", *RULES):
        raw = body.get(key)
        n = number(raw)
        if raw not in (None, "") and (n is None or not 0 < n <= 1e9):
            raise ValueError("请填写正数，或将未使用的项目留空")
        if key == "shares" and n and not n.is_integer():
            raise ValueError("股数必须为整数")
        if n:
            fields[key] = n
    if ("cost" in fields) != ("shares" in fields):
        raise ValueError("成本和股数需同时填写，或同时留空")
    if "profit" in fields and "cost" not in fields:
        raise ValueError("浮盈预警需要先填写持仓")
    if fields.get("lower", 0) >= fields.get("upper", math.inf):
        raise ValueError("下限需低于上限")
    return fields


def signals(config, q):
    p = q["price"]
    high = q["high"]
    # For the lower limit negate both sides, so all comparisons are inclusive.
    metrics = {
        "upper": p, "lower": -p,
        "drop": -q["pct5"] if q.get("pct5") is not None else None,
        "out": -q["flow"] / 10000 if q["flow"] is not None else None,
        "profit": (p / config["cost"] - 1) * 100 if config.get("cost") else None,
        "draw": (1 - p / high) * 100 if high and high > 0 else None,
    }
    for key, label in RULES.items():
        value = config.get(key)
        actual = metrics[key]
        if value and actual is not None and actual + 1e-9 >= (-value if key == "lower" else value):
            unit = "元" if key in ("upper", "lower") else "万元" if key == "out" else "%"
            yield key, f"{config['name']}，{label} {value:g}{unit}，现价 {p:.2f} 元"
