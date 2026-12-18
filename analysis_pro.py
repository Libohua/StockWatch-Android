"""Transparent short-term indicators. No price prediction or trading instructions."""
from statistics import mean
import re

import market as m

GROUPS = {
    "电子布与覆铜板": "600176 002080 605006 600183 688519 603256",
    "光通信": "300308 300502 300394 300570 600487 600330",
    "国产算力与服务": "000977 000034 002261 603019 600850 600410",
    "半导体设备": "002371 688012 688072 688120 688082",
    "芯片设计": "688256 688041 603986 688008 603501",
    "机器人": "300124 002472 688017 002050 601689",
    "新能源电池": "300750 300014 002074 002466 002460",
    "银行": "600036 601398 601288 601166 000001",
}
DEFAULT_GROUP = {"603256": "电子布与覆铜板", "600330": "光通信", "600410": "国产算力与服务"}


def settings(body, code, today):
    group = body.get("group", "") or DEFAULT_GROUP.get(code, "")
    if group not in (*GROUPS, "", "自定义"):
        raise ValueError("请选择有效的对比板块")
    result = {"group": group}
    if group == "自定义":
        raw = re.split(r"[,，、\s]+", str(body.get("peers", "")).strip())
        peers = list(dict.fromkeys(s for s in raw if s and s != code))
        if not 2 <= len(peers) <= 6:
            raise ValueError("请提供 2 至 6 个不同的对比代码，不含本股")
        for peer in peers:
            m.secid(peer)
        result["peers"] = " ".join(peers)
    news = body.get("news", "")
    if news in ("利好", "中性", "利空"):
        result.update(news=news, newsDay=today)
    return result


def group_of(c):
    group = c.get("group") or DEFAULT_GROUP.get(c["code"], "")
    codes = GROUPS.get(group, c.get("peers", ""))
    return group, [code for code in codes.split() if code != c["code"]]


def linkage(config, q, get_quote, trading):
    name, codes = group_of(config)
    members = []
    for code in codes:
        peer = get_quote(m.secid(code))
        if (peer.get("pct") is not None and peer.get("date") == q.get("date")
                and (not trading or peer["live"]) and (peer.get("volume") or 0) > 0):
            members.append(dict(code=code, name=peer["name"], pct=peer["pct"], time=peer["time"]))
    members.sort(key=lambda x:x["pct"], reverse=True)
    avg = mean(p["pct"] for p in members) if len(members) >= 2 and len(members)*2 >= len(codes) else None
    spread = q["pct"] - avg if avg is not None and q.get("pct") is not None else None
    return dict(name=name, members=members, total=len(codes), avg=avg, spread=spread)


def indicators(raw, q):
    """Daily items are [open, close, high, low, volume in lots]; replace partial last candle."""
    if not raw:
        return []
    data = dict(raw)
    values = [q.get(k) for k in ("open","price","high","low","volume")]
    if q.get("date") and all(v is not None and v > 0 for v in values):
        data[q["date"]] = values
    out, closes, money_flow = [], [], []
    prior_typical = None
    fast = slow = signal = gains = losses = 0
    for i, (day, (o,c,h,l,vol)) in enumerate(sorted(data.items())):
        typical = (h+l+c)/3
        if prior_typical is not None:
            sign = (typical > prior_typical) - (typical < prior_typical)
            money_flow.append(sign * typical * vol)
        prior_typical = typical
        positive = sum(max(0,v) for v in money_flow[-14:])
        gross = sum(abs(v) for v in money_flow[-14:])
        mfi = round(100*positive/gross, 2) if gross and i>=14 else None
        if not i:
            fast = slow = c
        fast += (c - fast)*2/13
        slow += (c - slow)*2/27
        dif = fast-slow
        signal += (dif-signal)*2/10
        if i:
            delta = c - closes[-1]
            if i <= 14:
                gains += max(delta,0)/14
                losses += max(-delta,0)/14
            else:
                gains = (gains*13+max(delta,0))/14
                losses = (losses*13+max(-delta,0))/14
        rsi = 100*gains/(gains+losses) if gains+losses else 50
        closes.append(c)
        ma = {f"ma{n}":round(sum(closes[-n:])/n,4) if len(closes)>=n else None for n in (5,10,20,60)}
        out.append(dict(day=day, o=o, c=c, h=h, l=l, vol=vol, mfi=mfi, **ma,
                        dif=round(dif,5) if i>=25 else None, dea=round(signal,5) if i>=33 else None,
                        macd=round(2*(dif-signal),5) if i>=33 else None,
                        rsi=round(rsi,2) if i>=14 else None))
    return out[-120:]


def score(c, q, bars, peers, indices, trading):
    parts = []

    def add(label, weight, rate, reason):
        points = round(weight*max(0,min(1,rate)), 1) if rate is not None else None
        parts.append(dict(label=label, weight=weight, points=points, reason=reason))

    if not q or (trading and not q["live"]) or not q.get("volume"):
        return dict(parts=[], coverage=0, value=None, label="等待有效报价")

    flow, amount = q.get("flow"), q.get("amount")
    if flow is not None and amount and amount > 0 and not q.get("snapshot"):
        share = flow / amount * 100
        add("资金",30,.5+share/20,f"主力净额占成交 {share:+.2f}%")
    else:
        add("资金",30,None,"缺少同步分档资金")

    latest = bars[-1] if bars else {}
    if latest.get("day") == q["date"] and latest.get("macd") is not None:
        checks = (latest["c"] >= latest["ma5"], latest["ma5"] >= latest["ma10"],
                  latest["ma10"] >= latest["ma20"], latest["macd"] >= 0, latest["rsi"] >= 50)
        add("技术",25,sum(checks)/5, f"均线、MACD、RSI 满足 {sum(checks)}/5 项")
    else:
        add("技术",25,None,"需至少 34 根有效日 K")

    ratio, pct = q.get("ratio"), q.get("pct")
    if ratio and ratio > 0 and pct is not None:
        add("量价",15,.5+max(-1,min(1,pct/3))*min(ratio,2)/4,f"量比 {ratio:.2f} · 涨跌 {pct:+.2f}%")
    else:
        add("量价",15,None,"缺少量比或涨跌幅")
    avg, spread = peers["avg"], peers["spread"]
    if spread is not None:
        add("板块",15,.5+avg/8+spread/12,f"板块样本 {avg:+.2f}% · 相对 {spread:+.2f} 点")
    else:
        add("板块",15,None,"未设置或有效样本不足")
    moves = [r["pct"] for r in indices if r.get("date")==q["date"] and r.get("pct") is not None
             and (not trading or r["live"])]
    if len(moves) >= 3:
        add("大盘",10,.5+mean(moves)/4,f"{len(moves)} 个指数平均 {mean(moves):+.2f}%")
    else:
        add("大盘",10,None,"缺少同日指数")
    news = c.get("news") if c.get("newsDay")==q["date"] else None
    add("消息",5,{"利好":1,"中性":.5,"利空":0}.get(news),f"个人标记：{news}" if news else "未手动标记")
    coverage = sum(p["weight"] for p in parts if p["points"] is not None)
    value = round(sum(p["points"] or 0 for p in parts)*100/coverage) if coverage >= 60 else None
    label = ("样本不足" if value is None else "强势" if value>=80 else "偏强" if value>=60
             else "震荡" if value>=40 else "偏弱" if value>=20 else "高风险")
    return dict(parts=parts, coverage=coverage, value=value, label=label)
