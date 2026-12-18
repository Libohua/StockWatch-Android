"use strict";
let deskMode="overview", currentReport=null, reportSequence=0;

function storyLink(item) {
  const url=String(item.url);
  const safe=/^https:\/\/(?:finance\.eastmoney\.com\/a\/\d+|data\.eastmoney\.com\/notices\/detail\/\d{6}\/AN\d+)\.html$/.test(url);
  return safe?`<a href="${url}" target="_blank" rel="noopener noreferrer">${text(item.title)} ↗</a>`:text(item.title);
}

function drawDesk(stock) {
  const {config,desk,q}=stock;
  $("deskTitle").textContent=`${config.name} · 智能观察`;
  if (!desk) return;
  const el=$("deskContent");
  if (deskMode==="overview") {
    const market=desk.market;
    const refs=market.rows.map(r=>`<div class="usItem">
      <span>${text(r.name)}</span><b class="${color(r.pct)}">${pct(r.pct)}</b></div>`).join("");
    el.innerHTML=`<div class="deskGrid"><div>
      <div class="deskMeta">本机规则解读 · ${q.date?text(q.date+" "+q.time):"等待报价"}</div>
      ${desk.observations.map(note=>`<p class="observation">${text(note)}</p>`).join("")}</div>
      <div><div class="deskMeta">美股参考 · ${market.day?text(market.day)+" 美东收盘":"等待确认收盘"}
        ${desk.usError?" · 更新失败":""}</div>
      <div class="usRow">${refs}</div>
      <div class="note">${valid(market.avg)?`${market.symbols.map(text).join(" / ")} 等权 ${pct(market.avg)} · ${text(market.label)}`:
        text(market.label)} · 主题对照，不表示因果</div></div></div>`;
    return;
  }
  const source=desk[deskMode];
  const summary=deskMode==="ann"?"公司公告 · 最新一条尝试提取正文首页":"媒体检索 · 仅基于新闻摘要，按返回日期排序";
  const cards=(source.data||[]).map(item=>`<article>
    <div class="deskMeta"><span class="tag">${text(item.topic)}</span> ${text(item.stamp)} · ${text(item.source)}</div>
    ${storyLink(item)}
    ${item.excerpts.length?`<div class="quotes">${item.excerpts.map(s=>`<p>${text(s)}</p>`).join("")}</div>`:
      `<div class="note">仅标题，未获取可用摘录</div>`}
    <p class="hint">核对要点 · ${text(item.hint)}</p></article>`).join("");
  const html=`<div class="deskMeta">${summary} · ${source.stamp?"上次获取 "+text(source.stamp):"尚未获取"}
    ${source.error?" · 更新失败，请核对来源时间":""} · 不计入评分</div>
    ${cards?`<div class="feedGrid">${cards}</div>`:`<div class="empty">${source.error?"数据源暂不可用":source.data?"没有匹配结果":"正在获取公开资料…"}</div>`}`;
  if (el.innerHTML!==html) el.innerHTML=html;
}

function reportText(r) {
  const lines=[`量脉 · ${r.closing?"收盘复盘":"即时预览"}　${r.day} ${r.stamp}`,
    `当日持仓涨跌估算：${valid(r.pnl)?fmt(r.pnl,2,true)+" 元":"未录入持仓或缺少报价"}`,
    `有效行情 ${r.rows.length} 只 · 上涨 ${r.rows.filter(x=>x.pct>0).length} 只 · 下跌 ${r.rows.filter(x=>x.pct<0).length} 只`];
  if (r.omitted.length) lines.push(`缺少有效${r.closing?"收盘":""}行情，未纳入：${r.omitted.join("、")}`);
  for (const row of r.rows) {
    lines.push("",`${row.name}  ${row.code}  ${row.time}  ${fmt(row.price)} 元  ${pct(row.pct)}`,
      `当日涨跌估算 ${valid(row.pnl)?fmt(row.pnl,2,true)+" 元":"—"}　主力净额 ${money(row.flow)}　评分 ${row.score??"—"}`,
      ...row.notes);
  }
  lines.push("",`预警记录（${r.alerts.length}）`,...r.alerts,"",
    "按当前股数估算，不计日内交易与税费；— 表示未提供或数据缺失。仅供复核，不代表收益预测。");
  return lines.join("\n");
}

async function openReview() {
  const seq=++reportSequence;
  currentReport=null;
  $("exportReport").disabled=true;
  $("reportBody").textContent="正在读取…";
  try {
    const r=await action({op:"review",day:$("reportDay").value});
    if (seq!==reportSequence) return;
    currentReport=r;
    $("reportBody").textContent=reportText(r);
    $("exportReport").disabled=false;
  } catch(err) {
    if (seq===reportSequence) $("reportBody").textContent=err.message;
  }
}

async function askModel() {
  const stock=state?.stocks.find(s=>s.config.code===selected);
  if (!stock) return;
  $("aiTitle").textContent=stock.config.name+" · 本地 AI 解读";
  $("aiDialog").showModal();
  $("aiBtn").disabled=true;
  $("aiBody").textContent="正在请求本机 Ollama，最长约 90 秒…";
  try {
    const result=await action({op:"analyze",code:stock.config.code});
    $("aiBody").innerHTML=`<div class="deskMeta">模型：${text(result.model)} · 生成内容，需核对</div>
      <div class="generated">${text(result.answer)}</div>`+result.sources.map((s,i)=>
        `<p>[${i+1}] ${text(s.stamp)} ${storyLink(s)}</p>`).join("");
  } catch(err) {
    $("aiBody").textContent=err.message+" 可在“公告解读”和“个股资讯”中查看摘录及原文。";
  } finally { $("aiBtn").disabled=false; }
}

async function phoneAction(body) {
  $("phoneError").textContent="";
  try {
    await action(body);
    $("phoneToken").value="";
    await refresh();
    if (body.op==="testPhone") $("phoneState").textContent="测试已排队，请稍后查看受理状态";
  } catch(err) { $("phoneError").textContent=err.message; }
}

function setupSmart() {
  $("deskTabs").onclick=e=>{
    if (!e.target.dataset.desk) return;
    deskMode=e.target.dataset.desk;
    $("deskTabs").querySelectorAll("button").forEach(b=>b.classList.toggle("active",b===e.target));
    drawDetail();
  };
  $("aiBtn").onclick=askModel;
  $("reviewBtn").onclick=()=>{
    $("reportDay").innerHTML='<option value="">今日 · 即时预览</option>'+
      (state?.reports||[]).map(day=>`<option value="${day}">${day} · 收盘归档</option>`).join("");
    $("reviewDialog").showModal();
    openReview();
  };
  $("reportDay").onchange=openReview;
  $("exportReport").onclick=()=>{
    if (!currentReport) return;
    if (window.mobileWatch) {
      if (confirm("复盘包含个人盈亏与预警，确定打开系统分享面板？"))
        window.mobileWatch.share(reportText(currentReport));
      return;
    }
    const file=new Blob(["\ufeff",reportText(currentReport)],{type:"text/plain;charset=utf-8"});
    const a=document.createElement("a");
    a.href=URL.createObjectURL(file);
    a.download=`量脉-${currentReport.closing?"复盘":"预览"}-${currentReport.day}.txt`;
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  };
  $("prefs").onclose=()=>{ $("phoneToken").value=""; $("phoneError").textContent=""; };
  $("phoneSet").onclick=()=>{
    const token=$("phoneToken").value.trim();
    if (!token) { $("phoneError").textContent="请先输入 Token。";return; }
    phoneAction({op:"phone",token});
  };
  $("phoneOff").onclick=()=>phoneAction({op:"phone",token:""});
  $("phoneTest").onclick=()=>phoneAction({op:"testPhone"});
}
