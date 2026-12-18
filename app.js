"use strict";
const $ = id => document.getElementById(id);
const icons = {
  sound: "M11 4 5 9H2v6h3l6 5z M15 8q4 4 0 8 M18 5q7 7 0 14",
  bell: "M5 10a7 7 0 0 1 14 0v4l2 3H3l2-3z M10 20q2 3 4 0",
  settings: "M3 6h4m4 0h10M3 18h10m4 0h4M3 12h12m4 0h2 M7 4v4h4V4z M15 10v4h4v-4z M13 16v4h4v-4z",
  plus: "M12 4v16M4 12h16",
  close: "M5 5l14 14M5 19 19 5"
};
function icon(key) {
  return `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${icons[key]}"/></svg>`;
}
document.querySelectorAll("[data-icon]").forEach(el => el.innerHTML = icon(el.dataset.icon));
const text = s => String(s ?? "").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;");
const valid = Number.isFinite;
const color = n => n > 0 ? "up" : n < 0 ? "down" : "";
function fmt(n, digits=2, sign=false) {
  return valid(n) ? (sign && n > 0 ? "+" : "") + n.toLocaleString("zh-CN", {
    maximumFractionDigits: digits, minimumFractionDigits: digits
  }) : "—";
}
const pct = n => valid(n) ? fmt(n,2,true)+"%" : "—";
function money(n, sign=true) {
  if (!valid(n)) return "—";
  const a = Math.abs(n);
  if (a >= 1e8) return fmt(n/1e8,2,sign)+"亿";
  if (a >= 1e4) return fmt(n/1e4,2,sign)+"万";
  return fmt(n,0,sign);
}
const metric = (name, value, cls="", type="metric") =>
  `<div class="${type}"><span>${name}</span><b class="${cls}">${value}</b></div>`;
const stat = (name, value, cls) => metric(name, value, cls, "stat");
let state, selected, mode = "k", lastId, timer, requestId = 0;
function toast(message) {
  $("toast").textContent = message;
  $("toast").hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => $("toast").hidden = true, 6000);
}
async function action(data) {
  if (window.mobileWatch) return window.mobileWatch.request(data);
  const response = await fetch("/api/action", {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)
  });
  const body = await response.json();
  if (!response.ok) throw Error(body.error || "操作失败");
  return body.result;
}

function summary() {
  const rows = state.stocks.filter(s => s.config.shares);
  const complete = rows.length && rows.every(s => valid(s.q.price)) && new Set(rows.map(s=>s.q.date)).size === 1;
  const total = calc => complete ? rows.reduce((sum,{config:c,q}) => sum + c.shares*calc(q,c),0) : null;
  const value = total(q => q.price);
  const pnl = total((q,c) => q.price - c.cost);
  const change = rows.every(s => valid(s.q.prev)) ? total(q => q.price - q.prev) : null;
  const base = total((q,c) => c.cost);
  $("summary").innerHTML = [
    metric(`持仓市值（元） · ${rows.length} 只`, fmt(value)),
    metric("当日涨跌估算（元）", fmt(change,2,true), color(change)),
    metric("持仓浮盈亏（元）", fmt(pnl,2,true), color(pnl)),
    metric("持仓收益率", pct(base ? pnl/base*100 : null), color(pnl))
  ].join("");
}

function spark(stock) {
  const series = stock.points.map(p => p[1]).filter(valid);
  if (series.length < 2) return "—";
  const min = Math.min(...series), span = Math.max(...series)-min || 1;
  const points = series.map((n,i)=>`${i*116/(series.length-1)},${29-(n-min)/span*26}`).join(" ");
  return `<svg viewBox="0 0 116 32" class="spark ${color(stock.q.pct)}" aria-label="分时走势">
    <polyline points="${points}" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>`;
}

function stockRow(stock) {
  const {config:c,q} = stock;
  const profit = c.cost && valid(q.price) ? (q.price-c.cost)*c.shares : null;
  const rules = ["upper","lower","out","drop","profit","draw"].filter(k=>c[k]).length;
  const delay = q.time ? `${q.date===state.today ? "" : q.date.slice(5)+" "}${q.time}` : "待更新";
  return `<tr data-code="${c.code}" class="${c.code===selected ? "selected" : ""}">
    <td><button class="stock">${text(q.name || c.name)}</button><small>${c.code}</small></td>
    <td><b class="price ${color(q.pct)}">${fmt(q.price)}</b>
      <small class="${!q.live && state.session ? "warning" : ""}">${delay}</small></td>
    <td><span class="badge ${color(q.pct)}">${pct(q.pct)}</span></td>
    <td class="center">${spark(stock)}</td>
    <td class="${color(q.flow)}">${money(q.flow)}${q.snapshot?"<small>日快照</small>":""}</td>
    <td class="${color(q.flow5)}">${money(q.flow5)}</td>
    <td>${scoreBadge(stock.rating)}</td>
    <td>${c.shares ? `${fmt(c.cost,4)}<small>${fmt(c.shares,0)} 股</small>` : `<button class="edit">录入持仓</button>`}</td>
    <td class="${color(profit)}">${fmt(profit,2,true)}${valid(profit)?`<small class="${color(profit)}">${pct(profit/c.shares/c.cost*100)}</small>`:""}</td>
    <td><button class="edit ${rules?"on":""}">${icon("bell")}${rules ? rules+" 项" : "设置"}</button></td>
  </tr>`;
}

function funds({q, daily}) {
  const bins = [["超大单", q.xl], ["大单", q.large], ["中单", q.medium], ["小单", q.small]];
  const max = Math.max(1,...bins.map(b => Math.abs(b[1] || 0)));
  const bars = bins.map(([name,v]) => {
    const size = Math.abs(v || 0)/max*50;
    return `<div class="bar"><span>${name}</span><div class="track">
      <div class="${color(v)}" style="left:${v<0 ? 50-size : 50}%;width:${size}%"></div>
      </div><b class="${color(v)}">${money(v)}</b></div>`;
  }).join("");
  const totals = [3,5,10].map(count => {
    const segment = daily.slice(-count);
    const net = segment.length===count && segment.every(p=>valid(p[1])) ? segment.reduce((s,p)=>s+p[1],0) : null;
    return stat(`近 ${count} 日净额`, money(net), color(net));
  }).join("");
  const delta = [5,15].map(n => {
    const v = q["flow"+n];
    return `<span>近 ${n} 分钟 <b class="${color(v)}">${valid(v)?money(v):q.live && valid(q.flow) && !q.snapshot?"积累中":"—"}</b></span>`;
  }).join("");
  $("flow").innerHTML = `<div class="mainFlow"><span class="muted">主力净额</span>
    <b class="${color(q.flow)}">${money(q.flow)}</b></div>${bars}
    <div class="periods">${totals}</div><div class="mini">${delta}</div>`;
  $("cashNote").textContent = q.snapshot ? `东方财富日快照 · ${q.snapshot} 读取，无分时戳，不参与资金预警及评分`
    : valid(q.flow) ? `东方财富 · ${q.date} ${q.time} ${q.live?"":"· 最近报价"}` : "资金源暂无数据 · 资金预警暂停，不影响价格监控";
}

function minute(hm) {
  const [h,m] = hm.split(":").map(Number);
  return h*60+m-570-(h>=13 ? 90 : 0);
}
function chart(stock) {
  const {q,points,daily} = stock;
  const el = $("chart");
  $("ktools").hidden=mode!=="k";
  el.classList.toggle("candles",mode==="k");
  if (mode==="k") return drawCandles(stock);
  const price = mode==="price", days = mode==="days";
  const rows = days ? daily : points.map(p=>[p[0],price?p[1]:p[3],p[2]]);
  const data = days ? rows : rows.filter(p=>valid(p[1]));
  $("legend").innerHTML = price ? `<i></i>成交价 <i class="avg"></i>均价` :
    days ? "主力净额 · 含最新交易日" : "当日累计主力净额 · 本机采样";
  el.onpointermove = el.onpointerleave = null;
  if (!data.some(p=>valid(p[1])) || (!days && data.length < 2)) {
    el.innerHTML = `<div class="empty">${days?"暂无可用的日资金数据":mode==="flow"?"等待本机积累分钟资金数据":"暂无足够分时数据"}</div>`;
    return;
  }
  const w = Math.max(260,el.clientWidth), l = price ? 55 : 70, r = w-16, top = 13, bottom = 176;
  const values = data.flatMap(p=>price?[p[1],p[2]]:[p[1]]).filter(valid);
  const base = price ? (q.prev || values[0]) : 0;
  const max = Math.max(...values,base), min = Math.min(...values,base);
  const pad = (max-min || 1)*.09;
  const y = n => top + (max+pad-n)/(max-min+2*pad)*(bottom-top);
  const x = i => days ? l+(r-l)*(i+.5)/data.length : l+(r-l)*minute(data[i][0])/240;
  let svg = `<svg viewBox="0 0 ${w} 204" role="img" aria-label="行情图">
    <defs><linearGradient id="shade" x1="0" x2="0" y1="0" y2="1">
    <stop stop-color="#63a9ff" stop-opacity=".24"/><stop offset="1" stop-color="#63a9ff" stop-opacity="0"/>
    </linearGradient></defs>`;
  for (let i=0;i<=4;i++) {
    const n = max+pad-(max-min+2*pad)*i/4;
    svg += `<path d="M${l} ${y(n)}H${r}" stroke="#263444" stroke-dasharray="3 4"/>
      <text x="0" y="${y(n)+4}">${price?fmt(n):money(n,false)}</text>`;
  }
  svg += `<path d="M${l} ${y(base)}H${r}" stroke="#637080" stroke-dasharray="4 4"/>`;
  if (days) {
    const bw = (r-l)/data.length*.53;
    let previous;
    data.forEach(([day,n],i) => {
      if (valid(n)) {
        svg += `<rect x="${x(i)-bw/2}" width="${bw}" y="${Math.min(y(0),y(n))}" height="${Math.abs(y(0)-y(n))}" fill="var(--${n>0?"up":"down"})" rx="2" opacity=".78"/>`;
        if (valid(previous)) svg += `<path d="M${x(i-1)} ${y(previous)}L${x(i)} ${y(n)}" stroke="var(--blue)" stroke-width="1.5"/>`;
        svg += `<circle cx="${x(i)}" cy="${y(n)}" r="2.5" fill="var(--blue)"/>`;
      } else svg+=`<text x="${x(i)}" y="${y(0)-4}" text-anchor="middle">—</text>`;
      previous=n;
      if (w>550 || i%2===0) svg += `<text x="${x(i)}" y="198" text-anchor="middle">${text(day.slice(5))}</text>`;
    });
  } else {
    const groups = [];
    data.forEach((p,i) => {
      if (!i || minute(p[0])-minute(data[i-1][0]) > 1) groups.push([]);
      groups.at(-1).push(i);
    });
    for (const group of groups) {
      const path = col => group.filter(i => valid(data[i][col])).map(i=>`${x(i)},${y(data[i][col])}`).join(" ");
      svg += `<polygon points="${x(group[0])},${bottom} ${path(1)} ${x(group.at(-1))},${bottom}" fill="url(#shade)"/>
        <polyline points="${path(1)}" fill="none" stroke="var(--blue)" stroke-width="1.8" stroke-linejoin="round"/>`;
      if (price) svg += `<polyline points="${path(2)}" fill="none" stroke="var(--gold)" stroke-width="1.3"/>`;
    }
    svg += `<circle cx="${x(data.length-1)}" cy="${y(data.at(-1)[1])}" r="3.5" fill="var(--blue)"/>`;
    if (!price) $("legend").textContent=`当日累计主力净额 · 本机采样至 ${data.at(-1)[0]}`;
    ["09:30","10:30","11:30/13:00","14:00","15:00"].forEach((s,i)=>{
      if (w>420 || i%2===0) svg+=`<text x="${l+(r-l)*i/4}" y="198" text-anchor="middle">${s}</text>`;
    });
  }
  el.innerHTML = svg + `</svg><div class="cursor" hidden></div><div class="tip" hidden></div>`;
  const tip = el.querySelector(".tip"), cursor = el.querySelector(".cursor");
  el.onpointermove = event => {
    const pos = event.clientX - el.getBoundingClientRect().left;
    let i = 0;
    for (let j=1;j<data.length;j++) if (Math.abs(pos-x(j))<Math.abs(pos-x(i))) i=j;
    const [label,value,avg] = data[i];
    tip.hidden = cursor.hidden = false;
    cursor.style.left = x(i)+"px";
    tip.innerHTML = `${text(label)}<br>${price?`成交 ${fmt(value)}<br>均价 ${fmt(avg)}`:`主力 ${money(value)}`}`;
    tip.style.left = Math.max(0, x(i)+tip.offsetWidth+14>w ? x(i)-tip.offsetWidth-10 : x(i)+10)+"px";
  };
  el.onpointerleave = () => tip.hidden = cursor.hidden = true;
}

function drawDetail() {
  const stock = state.stocks.find(s=>s.config.code===selected);
  $("details").hidden = !stock;
  if (!stock) return;
  const {config:c,q} = stock;
  $("name").textContent = q.name || c.name;
  $("asof").textContent = q.date ? `${c.code} · ${q.source || "缓存"} ${q.date.slice(5)} ${q.time}` : c.code;
  $("stats").innerHTML = [["今开",q.open],["最高",q.high],["最低",q.low],["成交额",q.amount],["换手",q.turn],["量比",q.ratio]]
    .map(([k,v],i)=>stat(k, i===3 ? money(v,false) : fmt(v)+(i===4 && valid(v)?"%":""),i<3?color(v-q.prev):"")).join("");
  chart(stock);
  funds(stock);
  drawAnalysis(stock);
  drawDesk(stock);
}
function render() {
  const {stocks,indices,alerts,voice,session,status} = state;
  if (Number.isInteger(state.version)) {
    $("versionTag").textContent=`${window.mobileWatch?"安卓":"智能"}版 V${state.version}`;
    document.title=`量脉智能版_V${state.version}`;
  }
  if (!stocks.some(s=>s.config.code===selected)) selected=stocks[0]?.config.code;
  const delayed = stocks.filter(s=>!s.q.live).map(s=>s.config.name);
  const live = session && !delayed.length && !status && indices.every(q=>q.live);
  $("status").className = live?"live":session?"":"closed";
  $("status").textContent = status || (live?"监控中":session?"报价延迟":"非交易时段");
  $("clock").textContent = `${state.today}  ${state.now}`;
  $("update").textContent = `北京时间 ${state.now} · ${session ? "约 5 秒刷新" : "休市低频更新"}`;
  $("voice").setAttribute("aria-pressed",String(voice));
  $("voice").querySelector("span").textContent = voice?"语音开":"语音关";
  if (!window.mobileWatch) {
    $("phoneState").textContent=state.phone || "尚未开启";
    $("phoneTest").disabled=$("phoneOff").disabled=!state.phone;
  }
  $("indices").innerHTML = indices.map((q,i)=>`<div class="index">
    ${text(q.name || ["上证指数","深证成指","创业板指","科创50"][i])}
    <b class="${color(q.pct)}">${fmt(q.price)}</b><strong class="${color(q.pct)}">${pct(q.pct)}</strong></div>`).join("");
  $("warning").hidden = !status && (!session || !delayed.length);
  $("warning").textContent = status || `暂无新鲜报价：${delayed.join("、")}。这些股票暂停触发预警，请核对报价时间。`;
  $("count").textContent = `${stocks.length} 只`;
  summary();
  $("empty").hidden = !!stocks.length;
  $("list").innerHTML = stocks.map(stockRow).join("");
  drawDetail();
  $("events").innerHTML = alerts.length ? alerts.map(([,d,t,msg])=>
    `<p><time>${d} ${t}</time>${text(msg)}</p>`).join("") :
    `<div class="empty">暂无预警记录 · 点击股票右侧的铃铛设置提醒</div>`;
  if (alerts.length && lastId!=null && alerts[0][0]>lastId) toast(alerts[0][3]);
  lastId = alerts[0]?.[0] || 0;
  screenDesk.sync(state);
  window.mobileWatch?.update();
}

async function refresh() {
  const id = ++requestId;
  try {
    let next;
    if (window.mobileWatch) next=await window.mobileWatch.request();
    else {
      const response = await fetch("/api/state",{signal:AbortSignal.timeout(4000)});
      if (!response.ok) throw Error();
      next = await response.json();
    }
    if (requestId!==id) return;
    state = next;
    render();
  } catch (err) {
    if (requestId!==id) return;
    $("status").className = "";
    $("status").textContent = "更新失败";
    $("warning").hidden = false;
    $("warning").textContent = "页面未能更新，请检查本地程序。已显示的行情可能过期。";
    screenDesk.offline();
    console.error(err);
  }
}
const form = $("editForm");
function edit(c) {
  form.reset();
  for (const input of form.querySelectorAll("input")) input.value = c?.[input.name] ?? "";
  $("group").innerHTML = `<option value="">默认匹配</option>`+
    [...(state?.groups || []),"自定义"].map(name=>`<option>${text(name)}</option>`).join("");
  $("group").value = c?.group || "";
  $("group").onchange();
  form.elements.news.value = c?.newsDay===state?.today && c?.news ? c.news : "";
  form.elements.code.readOnly = !!c;
  $("remove").hidden = !c;
  $("editTitle").textContent = c ? c.name+" · 持仓与预警" : "添加股票";
  $("error").textContent = "";
  $("editor").showModal();
}
$("list").onclick = e => {
  const code = e.target.closest("tr")?.dataset.code;
  if (!code) return;
  selected = code;
  if (e.target.closest(".edit")) edit(state.stocks.find(s=>s.config.code===code).config);
  render();
};
$("group").onchange = () => $("peerField").hidden = $("group").value !== "自定义";
$("explain").onclick = () => $("method").showModal();
for (const id of ["period","indicator"]) {
  $(id).onclick = e => {
    const value = e.target.dataset[id];
    if (!value) return;
    kOptions[id] = id === "period" ? Number(value) : value;
    $(id).querySelectorAll("button").forEach(b=>b.classList.toggle("active",b===e.target));
    drawDetail();
  };
}
$("add").onclick = () => edit();
$("settings").onclick = () => $("prefs").showModal();
document.querySelectorAll("[data-close]").forEach(b=>b.onclick=()=>b.closest("dialog").close());
$("tabs").onclick = e => {
  if (!e.target.dataset.mode) return;
  mode=e.target.dataset.mode;
  $("tabs").querySelectorAll("button").forEach(b=>b.classList.toggle("active",b.dataset.mode===mode));
  drawDetail();
};
form.onsubmit = async e => {
  e.preventDefault();
  const values = Object.fromEntries(new FormData(form));
  if (!form.elements.code.readOnly && state?.stocks.some(s=>s.config.code===values.code)) {
    $("error").textContent = "已在列表中，请点击对应股票的设置按钮。";
    return;
  }
  $("save").disabled=true;
  try {
    await action({op:"save",...values});
    selected=values.code;
    $("editor").close();
    await refresh();
    toast("设置已保存在本机");
  } catch(err) { $("error").textContent=err.message; }
  finally { $("save").disabled=false; }
};
$("remove").onclick = async () => {
  if (!confirm("从本机监控列表移除这只股票及其持仓与预警设置？")) return;
  try {
    await action({op:"remove",code:form.elements.code.value});
    $("editor").close();
    await refresh();
  } catch(err) { $("error").textContent=err.message; }
};
$("voice").onclick = async () => {
  if (!state) return;
  try {
    const enabled=!state.voice;
    await action({op:"voice",enabled});
    await refresh();
    toast(enabled?"已开启语音 · 可在右上角设置中测试":"已关闭语音，保留桌面通知");
  } catch(err) { toast(err.message); }
};
$("test").onclick = async () => {
  try {
    await action({op:"test"});
    $("prefs").close();
    toast("已发送测试，请检查系统通知与扬声器");
  } catch(err) { alert(err.message); }
};
let stopped=false;
$("stop").onclick = async () => {
  if (!confirm("停止本机行情更新和全部预警？设置会保留，下次双击程序可重新启动。")) return;
  try {
    await action({op:"stop"});
    stopped=true;
    screenDesk.offline();
    requestId++;
    clearInterval(pollTimer);
    $("prefs").close();
    $("status").className="closed";
    $("status").textContent="已停止";
    $("update").textContent="历史快照";
    $("warning").hidden=false;
    $("warning").textContent="后台服务已停止，以下是最后一次行情。请双击量脉盯盘程序重新打开。";
    document.querySelectorAll("button").forEach(b=>b.disabled=true);
    $("list").onclick=null;
  } catch(err) { alert(err.message); }
};
window.addEventListener("resize",()=>{ if (state) drawDetail(); });
document.addEventListener("visibilitychange",()=>{if (!stopped && !document.hidden) refresh();});
screenDesk.setup();
setupSmart();
window.mobileWatch?.setup();
refresh();
const pollTimer = setInterval(()=>{if (!window.mobileWatch || !document.hidden) refresh();},5000);
