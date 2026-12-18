"""Local dashboard and independent background alert loop (standard library only)."""
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import webbrowser
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

import market as m
import analysis_pro as pro
import screener
import smart
from release import NAME, VERSION

# PyInstaller extracts bundled assets into a temporary folder on each launch.
ROOT = Path(__file__).resolve().parent
PORTABLE = getattr(sys, "frozen", False)
DATA_DIR = Path(sys.executable).resolve().parent if PORTABLE else ROOT
HOST = "127.0.0.1"
PORT = int(os.environ.get("STOCKWATCH_PORT", "18768"))
URL = f"http://{HOST}:{PORT}"
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/screen.js": ("screen.js", "text/javascript"), "/screen.css": ("screen.css", "text/css"),
         "/pro.js": ("pro.js", "text/javascript"), "/pro.css": ("pro.css", "text/css"),
         "/smart.js": ("smart.js", "text/javascript"), "/smart.css": ("smart.css", "text/css"),
         "/style.css": ("style.css", "text/css")}


def notify(message, voice):
    # Text is passed as data, never interpreted by PowerShell.
    if os.name != "nt":
        return
    script = """
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    $icon = New-Object System.Windows.Forms.NotifyIcon
    $icon.Icon = [System.Drawing.SystemIcons]::Information
    $icon.Visible = $true
    try {
        $icon.ShowBalloonTip(5000,'StockWatch',$env:STOCK_MESSAGE,1)
        if ($env:STOCK_VOICE -eq '1') {
            $speaker = New-Object -ComObject SAPI.SpVoice
            foreach ($v in $speaker.GetVoices()) {
                if ($v.GetAttribute('Language') -match '804|^4$') { $speaker.Voice = $v; break }
            }
            [void]$speaker.Speak($env:STOCK_MESSAGE,16)
        }
        [void](New-Object System.Threading.ManualResetEvent($false)).WaitOne(4500)
    } finally { $icon.Dispose() }
    """
    try:
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                       env={**os.environ, "STOCK_MESSAGE": message, "STOCK_VOICE": str(int(voice))},
                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=40, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        print("Windows 通知失败：", exc, flush=True)


class Watch:
    def __init__(self, path, notifier=notify):
        self.notifier = notifier
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.history_pool = ThreadPoolExecutor(max_workers=3)
        self.speaker = ThreadPoolExecutor(max_workers=1)
        self.desk = smart.Desk()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY, day TEXT, stamp TEXT, code TEXT, rule TEXT, message TEXT,
                UNIQUE(day, code, rule));
            CREATE TABLE IF NOT EXISTS minutes (
                code TEXT, day TEXT, hm TEXT, price REAL, avg REAL, flow REAL, PRIMARY KEY(code,day,hm));
            CREATE TABLE IF NOT EXISTS daily_cache (
                code TEXT, day TEXT, value REAL, PRIMARY KEY(code,day));
            CREATE TABLE IF NOT EXISTS reviews (day TEXT PRIMARY KEY, payload TEXT NOT NULL);
        """)
        settings = {k: json.loads(v) for k, v in self.db.execute("SELECT key,value FROM settings")}
        self.screen_data = settings.get("screen", {})
        self.screen_history = settings.get("screenHistory", [])
        self.budget = settings.get("screenBudget", screener.DEFAULTS.copy())
        self.screen_cache = {}
        self.screen_due = 0
        self.screen = dict(auto=False, progress="", error="", revision=0, cached=True)
        self.items = settings.get("items", {k: dict(code=k, name=v) for k, v in m.DEFAULTS.items()})
        self.voice = settings.get("voice", False)
        self.latest = settings.get("latest", {})
        self.saved_feeds = settings.get("feeds", [])
        for kind, code, item in self.saved_feeds:
            self.desk.cache[kind,code] = dict(item,error=True)
        self.buffers = {}
        self.plots = {}
        self.pending = set()
        self.retry = {}
        self.retry_quotes = 0
        self.failed = set()
        self.status = "正在连接行情源"
        self.attempt = None

    def save(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value, ensure_ascii=False)))

    def start_scan(self):
        with self.lock:
            if self.screen["progress"]:
                return
            self.screen_due = time.monotonic()+900
            self.screen.update(progress="准备扫描", error="")
            threading.Thread(target=self.run_scan, daemon=True).start()

    def run_scan(self):
        def report(message):
            with self.lock:
                self.screen["progress"] = message
        try:
            # Network requests must not hold the watch lock or delay alert sampling.
            data, cache = screener.scan(self.screen_cache, report)
            with self.lock:
                if data["stamp"] < self.screen_data.get("stamp", 0):
                    raise ValueError("报价早于上次扫描，保留旧快照")
                history = self.screen_history
                day = data["day"]
                if day == str(m.now().date()) and not any(h["day"] == day for h in history):
                    items = [{k:s[k] for k in ("code","name","price","score","flags")}
                             for s in data["ranked"] if s["code"] in data["picks"]]
                    history = [dict(day=day,time=data["time"],items=items), *history[:119]]
                with self.db:
                    self.save("screen", data)
                    self.save("screenHistory", history)
                self.screen_data, self.screen_cache, self.screen_history = data, cache, history
                self.screen.update(cached=False, error="")
        except Exception as exc:
            with self.lock:
                message = str(exc) if type(exc) is ValueError else "选股源或本地存储不可用，请稍后重试"
                self.screen.update(error=message,cached=True)
        finally:
            with self.lock:
                self.screen["progress"] = ""
                self.screen["revision"] += 1

    def screen_action(self, body):
        cmd = body.get("cmd")
        if cmd in ("backtest", "review"):
            hold = body.get("hold")
            if type(hold) is not int or not 3 <= hold <= 10:
                raise ValueError("模拟持有期为 3～10 个交易日")
            try:
                if cmd == "review":
                    return screener.review(self.screen_history, hold)
                return screener.backtest(str(body.get("code","")), hold)
            except (OSError, KeyError, IndexError) as exc:
                raise ValueError("暂时无法读取历史日线") from exc
        with self.lock:
            if cmd == "scan":
                self.start_scan()
            elif cmd == "auto":
                self.screen["auto"] = body.get("enabled") is True
                self.wake.set()
            elif cmd == "budget":
                values = screener.budget(body)
                with self.db:
                    self.save("screenBudget", values)
                self.budget = values
                self.screen["revision"] += 1
            elif cmd == "track":
                code = str(body.get("code",""))
                row = next((s for s in self.screen_data.get("ranked",[]) if s["code"] == code), None)
                if not row or not screener.board(code,row["name"]):
                    raise ValueError("候选已变更，请重新查看")
                if code not in self.items:
                    if len(self.items) >= 20:
                        raise ValueError("最多监控 20 只股票")
                    items = {**self.items,code:dict(code=code,name=row["name"])}
                    with self.db:
                        self.save("items",items)
                    self.items = items
                    self.wake.set()
                return {"code":code}
            elif cmd != "load":
                raise ValueError("未知选股操作")
            return dict(snapshot=self.screen_data,history=self.screen_history,
                        budget=self.budget,status=self.screen.copy())

    def action(self, body):
        op = body.get("op")
        if op == "screen":
            return self.screen_action(body)
        if op == "analyze":
            code = str(body.get("code",""))
            with self.lock:
                if code not in self.items:
                    raise ValueError("股票已移除")
            return self.desk.analyze(code)
        if op == "phone":
            self.desk.configure(body.get("token"))
            return
        if op == "testPhone":
            if not self.desk.token:
                raise ValueError("请先开启本次运行的手机推送")
            self.desk.push("这是一条量脉提醒测试消息，不包含持仓数据。")
            return
        if op == "review":
            day = str(body.get("day",""))
            if not day:
                return smart.review(self.state())
            with self.lock:
                row = self.db.execute("SELECT payload FROM reviews WHERE day=?", (day,)).fetchone()
            if not row:
                raise ValueError("该日未归档")
            return json.loads(row[0])
        if op == "save":
            row = m.validate(body)
            code = row["code"]
            row.update(pro.settings(body, code, m.now().date().isoformat()))
            with self.lock:
                name = self.items.get(code, {}).get("name")
            if not name:
                key = m.secid(code)
                try:
                    name = m.quotes([key])[key]["name"]
                except Exception as exc:
                    raise ValueError("未获取到该代码的行情，请核对代码或稍后重试") from exc
        with self.lock, self.db:
            if op == "save":
                if len(self.items) >= 20 and code not in self.items:
                    raise ValueError("最多监控 20 只股票")
                self.items[code] = dict(row, name=name)
                self.save("items", self.items)
                self.wake.set()
            elif op == "remove":
                code = body.get("code")
                if code not in self.items:
                    raise ValueError("自选股不存在")
                del self.items[code]
                self.latest.pop(m.secid(code), None)
                self.buffers.pop(code, None)
                self.plots.pop(code, None)
                self.save("items", self.items)
                self.save("latest", self.latest)
            elif op == "voice":
                self.voice = body.get("enabled") is True
                self.save("voice", self.voice)
            elif op == "test":
                self.speaker.submit(self.notifier, "量脉提醒，语音预警测试成功。", True)
            else:
                raise ValueError("未知操作")

    def load_history(self, code, day, kind):
        tag = (code, day, kind)
        try:
            series = m.history(*tag)
            with self.lock:
                plot = self.plots.get(code)
                if plot and plot["day"] == day and series:
                    plot[kind].update(series)
                    plot[kind + "_ready"] = True
                    if kind == "daily":
                        plot["daily_time"] = m.now().strftime("%H:%M:%S")
                        # Persist only dated, completed trading days; never reuse today's partial amount.
                        with self.db:
                            self.db.executemany("INSERT OR REPLACE INTO daily_cache VALUES (?,?,?)",
                                [(code,d,row["flow"]) for d,row in series.items()
                                 if d < day and row["flow"] is not None])
                            self.db.execute("DELETE FROM daily_cache WHERE code=? AND day NOT IN "
                                            "(SELECT day FROM daily_cache WHERE code=? ORDER BY day DESC LIMIT 12)",
                                            (code,code))
        except Exception as exc:
            print(f"{code} {kind}: {exc}", flush=True)
        finally:
            with self.lock:
                self.pending.discard(tag)
                self.retry[tag] = time.monotonic() + 120

    def record(self, code, q, t):
        stamp = datetime.fromtimestamp(q["ts"], m.CN)
        day, hm = stamp.strftime("%Y-%m-%d %H:%M").split()
        plot = self.plots.get(code)
        if not plot or plot["day"] != day:
            plot = self.plots[code] = dict(day=day, prices={}, daily={}, local={}, bars={})
            for d, value in self.db.execute("SELECT day,value FROM daily_cache WHERE code=? AND day<?",(code,day)):
                plot["daily"][d] = {"flow":value}
            for minute, p, avg, flow in self.db.execute(
                    "SELECT hm,price,avg,flow FROM minutes WHERE code=? AND day=?", (code, day)):
                plot["local"][minute] = [p, avg, flow]
            self.buffers[code] = deque(maxlen=1200)
            self.db.execute("DELETE FROM minutes WHERE code=? AND day<?", (code, day))
        for kind in ("bars", "prices", "daily"):
            tag = (code, day, kind)
            needs_snapshot = kind == "daily" and q.get("flow") is None
            if ((needs_snapshot or not plot.get(kind + "_ready")) and tag not in self.pending
                    and time.monotonic() >= self.retry.get(tag, 0)):
                self.pending.add(tag)
                self.history_pool.submit(self.load_history, *tag)
        if not m.fresh(q, t):
            return
        buf = self.buffers[code]
        if not buf or buf[-1][0] < q["ts"]:
            buf.append((q["ts"], q["price"], q["flow"]))
        previous = plot["local"].get(hm)
        flow = q["flow"] if q["flow"] is not None or not previous else previous[2]
        plot["local"][hm] = [q["price"], q["avg"], flow]
        self.db.execute("INSERT OR REPLACE INTO minutes VALUES (?,?,?,?,?,?)",
                        (code, day, hm, *plot["local"][hm]))
        q.update(m.rolling(q, buf))
        for rule, text in m.signals(self.items[code], q):
            inserted = self.db.execute(
                "INSERT OR IGNORE INTO alerts(day,stamp,code,rule,message) VALUES (?,?,?,?,?)",
                (day, stamp.strftime("%H:%M:%S"), code, rule, text))
            if inserted.rowcount:
                self.speaker.submit(self.notifier, text, self.voice)
                self.desk.push(f"{code} · {m.RULES[rule]}，请查看本地监控面板。")

    def poll(self):
        with self.lock:
            keys = [m.secid(code) for code in self.items] + m.INDICES
            peers = {m.secid(s) for c in self.items.values() for s in pro.group_of(c)[1]} - set(keys)
        fallback = time.monotonic() < self.retry_quotes
        updates = m.quotes(keys, peers=sorted(peers), fallback=fallback)
        if not fallback and not any(r.get("source")=="东方财富" for r in updates.values()):
            self.retry_quotes = time.monotonic()+60
        t = m.now()
        with self.lock, self.db:
            self.attempt = t.strftime("%H:%M:%S")
            self.failed = set(keys) - set(updates)
            self.status = "部分报价缺失" if self.failed else ""
            self.failed.update(peers-set(updates))
            self.latest = {k:v for k,v in self.latest.items() if k in keys or k in peers}
            for key, q in updates.items():
                if key in peers:
                    self.latest[key] = q
                    continue
                if key not in m.INDICES and key[2:] not in self.items:
                    continue
                if q["ts"] < self.latest.get(key, {}).get("ts", 0):
                    self.failed.add(key)
                    self.status = "报价时间异常"
                    continue
                if key not in m.INDICES:
                    self.record(key[2:], q, t)
                self.latest[key] = q
            self.save("latest", self.latest)

    def archive(self, t):
        if t.weekday()>=5 or t.strftime("%H:%M")<"15:05":
            return
        day = t.date().isoformat()
        with self.lock, self.db:
            if self.db.execute("SELECT 1 FROM reviews WHERE day=?", (day,)).fetchone():
                return
            state = self.state()
            if state["today"]!=day:
                return
            report = smart.review(state,closing=True)
            if not report["rows"] or (report["omitted"] and t.strftime("%H:%M")<"15:20"):
                return
            report["alerts"] = [row[0] for row in self.db.execute(
                "SELECT message FROM alerts WHERE day=? ORDER BY id DESC", (day,))]
            self.db.execute("INSERT INTO reviews VALUES (?,?)", (day,json.dumps(report,ensure_ascii=False)))
            self.db.execute("DELETE FROM reviews WHERE day NOT IN (SELECT day FROM reviews ORDER BY day DESC LIMIT 60)")

    def cache_feeds(self):
        with self.lock, self.desk.lock, self.db:
            feeds = [[kind,code,item] for (kind,code),item in self.desk.cache.items()
                     if (not code or code in self.items) and item.get("stamp")]
            if feeds!=self.saved_feeds:
                self.save("feeds",feeds)
                self.saved_feeds=feeds

    def loop(self, active=None):
        while True:
            if active is not None:
                active.wait()
            start = time.monotonic()
            with self.lock:
                self.desk.tick(self.items.copy())
            try:
                self.poll()
            except Exception as exc:
                print("行情获取异常：", exc, flush=True)
                with self.lock:
                    self.status = "行情连接异常，保留上次数据"
                    self.failed = set(self.latest)
                    self.attempt = m.now().strftime("%H:%M:%S")
            t = m.now()
            if (self.screen["auto"] and m.session(t) and time.monotonic() >= self.screen_due):
                self.start_scan()
            try:
                self.cache_feeds()
                self.archive(t)
            except Exception as exc:
                print("复盘归档异常：",exc,flush=True)
            interval = 5 if m.session(t) else 300
            if self.desk.busy:
                interval = min(interval,15)
            if t.weekday() < 5 and t.strftime("%H:%M") in ("09:29", "12:59"):
                interval = 5
            if t.weekday() < 5:
                for h, minute in [(9, 30), (13, 0)]:
                    remaining = (t.replace(hour=h, minute=minute, second=0, microsecond=0) - t).total_seconds()
                    if remaining > 0:
                        interval = min(interval, remaining)
            self.wake.wait(max(1, interval - (time.monotonic() - start)))
            self.wake.clear()

    def state(self):
        t = m.now()

        def quote(key):
            q = self.latest.get(key)
            if not q:
                return {}
            stamp = datetime.fromtimestamp(q["ts"], m.CN)
            return dict(q, live=key not in self.failed and m.fresh(q, t),
                        date=stamp.strftime("%Y-%m-%d"), time=stamp.strftime("%H:%M:%S"))

        with self.lock:
            stocks = []
            indices = [quote(k) for k in m.INDICES]
            trading = m.session(t)
            for code, config in self.items.items():
                q = quote(m.secid(code))
                plot = self.plots.get(code, {})
                prices = {**plot.get("prices", {}), **plot.get("local", {})}
                history = plot.get("daily", {})
                daily = {date:row["flow"] for date,row in history.items() if date < q.get("date","")}
                if q:
                    # Date-only snapshots are display-only, never feed alerts or intraday sampling.
                    snapshot = history.get(q["date"])
                    if q.get("flow") is None and snapshot and snapshot["flow"] is not None:
                        q.update(snapshot, snapshot=plot["daily_time"])
                    daily[q["date"]] = q["flow"]
                board = pro.linkage(config,q,quote,trading)
                candles = pro.indicators(plot.get("bars"),q)
                if candles:
                    # Leave holes in the chart if a date is absent from the local cache.
                    daily = {bar["day"]:daily.get(bar["day"]) for bar in candles[-10:]}
                rating = pro.score(config,q,candles,board,indices,trading)
                stock = dict(config=config, q=q, board=board, candles=candles, rating=rating,
                                   points=[[hm, *prices[hm]] for hm in sorted(prices) if hm <= q.get("time", "")[:5]],
                                   daily=sorted(daily.items())[-10:])
                stock["desk"] = self.desk.snapshot(stock,trading)
                stocks.append(stock)
            alerts = self.db.execute("SELECT id,day,stamp,message FROM alerts ORDER BY id DESC LIMIT 50").fetchall()
            reports = [r[0] for r in self.db.execute("SELECT day FROM reviews ORDER BY day DESC")]
            return dict(app="StockWatch", version=VERSION, groups=list(pro.GROUPS), reports=reports,
                        screen=self.screen.copy(),
                        phone=self.desk.push_status,
                        voice=self.voice, stocks=stocks, alerts=alerts, indices=indices,
                        status=self.status, attempt=self.attempt, session=trading,
                        today=t.strftime("%Y-%m-%d"), now=t.strftime("%H:%M:%S"))


class LocalServer(ThreadingHTTPServer):
    # Windows SO_REUSEADDR allows a second active listener on the same port.
    allow_reuse_address = False

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data, status=200, mime="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Host") != f"{HOST}:{self.server.server_port}":
            return self.reply({}, 403)
        if self.path == "/api/state":
            return self.reply(self.server.watch.state())
        if self.path in FILES:
            file, mime = FILES[self.path]
            return self.reply((ROOT / file).read_bytes(), mime=mime)
        self.reply({}, 404)

    def do_POST(self):
        host = f"{HOST}:{self.server.server_port}"
        if (self.path != "/api/action" or self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or self.headers.get_content_type() != "application/json"):
            return self.reply({}, 403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size < 8192:
                raise ValueError("请求大小异常")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("请求格式错误")
            if body.get("op") == "stop":
                self.reply({"ok": True})
                self.server.shutdown()
                return
            result = self.server.watch.action(body)
        except (TypeError, ValueError) as exc:
            return self.reply({"error": str(exc)}, 400)
        self.reply({"ok": True, "result":result})


def show_panel():
    if "--no-browser" not in sys.argv and not webbrowser.open(URL):
        if PORTABLE:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f"监控已启动，请在浏览器中打开：\n{URL}", NAME, 64)


def main():
    try:
        server = LocalServer((HOST, PORT), Handler)
    except OSError:
        try:
            with urlopen(URL + "/api/state", timeout=2) as response:
                running = json.load(response)
                if running.get("app") != "StockWatch":
                    raise ValueError("不是量脉服务")
                if running.get("version") != VERSION:
                    raise RuntimeError(f"其他版本正在运行，请先打开原面板，选择设置 → 停止监控，再启动{NAME}。")
        except (ValueError, OSError, AttributeError) as exc:
            raise RuntimeError(f"无法使用本地端口 {PORT}，请检查是否被其他程序占用。") from exc
        print(f"{NAME} 已运行，复用现有服务：{URL}", flush=True)
        show_panel()
        return
    try:
        try:
            server.watch = Watch(DATA_DIR / "watch.sqlite3")
        except sqlite3.Error as exc:
            raise RuntimeError(f"无法打开本地数据库：{exc}\n请将程序放在有写权限的文件夹中：\n{DATA_DIR}") from exc
        threading.Thread(target=server.watch.loop, daemon=True).start()
        print(f"{NAME} {URL}  请保留此窗口，关闭窗口或按 Ctrl+C 停止监控。", flush=True)
        show_panel()
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if PORTABLE and "--no-browser" not in sys.argv:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, str(exc), NAME + " · 启动失败", 16)
        else:
            raise
