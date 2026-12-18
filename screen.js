"use strict";
const screenDesk = (() => {
  let data, status, loading=false, online=false, lastPositions="", formDate="", lastDay="";
  const call = (cmd,body={})=>action({op:"screen",cmd,...body});
  const positions = ()=>state.stocks.filter(s=>s.config.shares>0);
  const occupied = ()=>positions().reduce((n,s)=>n+s.config.shares*s.config.cost,0);
  const price = n=>fmt(n,2);
  const percent = n=>`<span class="${color(n)}">${pct(n)}</span>`;
  const empty = msg=>`<p class="empty">${text(msg)}</p>`;
  const table = (headers,rows)=>`<div class="scroll"><table><thead><tr>${headers.map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(v=>`<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;

  function gate(){
    const d=data?.snapshot, b=data?.budget;
    if(!online || stopped) return "本机服务不可用";
    if(!d?.day || !status || status.cached || status.error || status.progress || data.status.revision!==status.revision)
      return "等待有效新快照";
    if(!state.session || d.day!==state.today || (d.time>"11:30" && d.time<"13:00") ||
       (state.now>="13:00" && d.time<"13:00")) return "非当前交易时段快照，仅供复盘";
    if(!fresh(d.stamp)) return "行情过期，请重新扫描";
    if(b.confirmed!==state.today) return "请在持仓风控确认今日数据";
    if(b.pnl<=-b.daily || b.loss>=b.draw) return "触达风控暂停线";
    if(positions().length>=3) return "已有 3 只或更多持仓";
    return "";
  }
  function fresh(ts){
    const diff=Date.now()/1000-ts;
    return diff>=-120 && diff<=900;
  }
  function size(s){
    if(gate()) return "暂停试仓测算";
    if(!fresh(s.ts)) return "个股报价已过期";
    if(positions().some(row=>row.config.code===s.code)) return "已有持仓，不做加仓测算";
    if(s.flags.length) return "仅观察";
    const b=data.budget, risk=Math.min(b.risk,b.daily+Math.min(b.pnl,0));
    const max=Math.min(b.limit,b.capital-occupied())/s.top;
    const shares=Math.floor(Math.min(max,risk/(s.top-s.stop))/100)*100;
    return shares>0?`试仓上限 ${shares} 股 · 约 ${price(shares*s.top)} 元`:"剩余预算不足一手";
  }
  function watchButton(code){
    const tracked=state.stocks.some(row=>row.config.code===code);
    return `<button data-track="${code}">${tracked?"查看盯盘":"加入盯盘"}</button>`;
  }
  function card(s){
    return `<article class="panel pick">
      <div class="panelHead"><h2>${text(s.name)} <small>${s.code}</small></h2><strong>${s.score} <small>/ 100</small></strong></div>
      <div class="panelHead"><b>${price(s.price)} 元　${percent(s.pct)}</b><span class="note">${text(s.sector)} · ${new Date(s.ts*1000).toLocaleTimeString("zh-CN",{timeZone:"Asia/Shanghai",hour12:false})}</span></div>
      <div class="${s.flags.length?"warning":"down"}">${text(s.flags.join(" · ")||"量价达标，待复核")}</div>
      <div class="bands"><div class="panelHead"><span>观察区间</span><b>${price(s.bottom)} – ${price(s.top)}</b></div>
      <div class="panelHead"><span>失效参考 / 2R 情景</span><b>${price(s.stop)} / ${price(s.target)}</b></div></div>
      <b data-lots="${s.code}">${size(s)}</b>
      <details><summary>查看分项与风险核查</summary>
        <p>${Object.entries(s.parts).map(([k,v])=>`${text(k)} ${v}`).join(" · ")}</p>
        <p>行业中位涨幅 ${percent(s.mid)}，${s.breadth}% 上涨。外盘占比 ${fmt(100*s.active,1)}%，成交额 ${fmt(s.amount/1e8)} 亿，量比 ${fmt(s.ratio)}。</p>
        <p>前 5/10/20 日均价：${s.ma.map(price).join(" / ")}。营收同比 ${percent(s.sales)}，归母净利同比 ${percent(s.profit)}。</p>
        <p>${text(s.news||"近期未匹配到公告标题，请另行核实")}</p>
      </details><div class="screenTools">${watchButton(s.code)}<button data-sim="${s.code}">趋势回测</button></div>
    </article>`;
  }
  function draw(){
    if(!data)return;
    const d=data.snapshot;
    $("breadth").innerHTML=d.day?`<div class="panel" id="screenMetrics">
      ${metric(`市场分 · ${d.score>=70?"偏强":d.score>=40?"分化":"偏弱"}`,d.score+" / 100")}
      ${metric("主板上涨 / 下跌",d.up+" / "+d.down)}
      ${metric("有效样本 / 名录",d.count+" / "+d.total)}
      ${metric("沪深 300",percent(d.indices[2].pct))}</div>
      <div class="screenTools sectorStrip"><span class="note">行业中位涨幅</span>${d.sectors.map(([name,p])=>`<span>${text(name)} ${percent(p)}</span>`).join("")}</div>`:"";
    const candidates=d.ranked?.filter(s=>d.picks.includes(s.code))||[];
    $("picks").innerHTML=candidates.map(card).join("")||empty(d.day?"本轮没有通过观察条件的股票。":"点击“扫描主板”，读取行情、行业财报和公告。扫描不会暂停持仓盯盘。");
    $("coverage").textContent=d.day?`初筛 ${d.initial} · 已评分 ${d.ranked.length} · 公告请求成功 ${d.verified} · 财报 ${d.period}`:"";
    $("ranked").innerHTML=d.ranked?.length?table(["证券","行业","现价","涨幅","量比","选股分","筛选结果","操作"],
      d.ranked.map(s=>[`${text(s.name)} <small>${s.code}</small>`,text(s.sector),price(s.price),percent(s.pct),
        fmt(s.ratio),s.score,`${text(s.flags.join(" · ")||"量价达标，待复核")}${s.flags.some(f=>f.includes("风险公告"))?`<small>${text(s.news)}</small>`:""}`,
        `${watchButton(s.code)} <button data-sim="${s.code}">回测</button>`])):empty("暂无深度评分");
    $("pickHistory").innerHTML=data.history.length?table(["首次扫描","观察股 · 分数 · 快照价（元）"],
      data.history.map(h=>[`${text(h.day)} ${text(h.time)}`,h.items.map(s=>`${text(s.name)} ${s.code} · ${s.score} 分 · ${price(s.price)}`).join("<br>")||"无候选"])):empty("当日首次成功扫描后自动记录");
    if(formDate!==state.today){
      for(const field of $("budgetForm").querySelectorAll("input")){
        const daily=["pnl","loss"].includes(field.name);
        field.value=daily && data.budget.confirmed!==state.today?"":data.budget[field.name]??"";
      }
      formDate=state.today;
    }
  }
  function update(){
    const d=data?.snapshot, b=data?.budget;
    $("screenScan").disabled=!online||!!status?.progress;
    $("screenAuto").checked=!!status?.auto;
    $("screenAuto").disabled=!online;
    $("screenBrief").textContent=status?.progress||status?.error||(d?.day?`${status.cached?"缓存 · ":""}${d.day} ${d.time} · ${d.picks.length} 只观察`:"");
    $("screenStatus").textContent=(!online?"本地服务连接异常":status.progress||status.error||"")+
      (d?.day?`　${status.cached||status.progress?"历史快照":"行情快照"} ${d.day} ${d.time} 北京时间 · 选股分与盯盘强弱分独立`:"");
    $("gate").textContent=gate();
    if(!data)return;
    $("riskSummary").textContent=`已持有 ${positions().length} 只，成本合计 ${price(occupied())} 元。月目标 ${price(b.capital*b.goal/100)} 元（不参与选股）。${b.confirmed===state.today?"已确认今日数据":"今日尚未确认"}。${gate()}`;
    for(const el of $("picks").querySelectorAll("[data-lots]")){
      el.textContent=size(d.ranked.find(s=>s.code===el.dataset.lots));
    }
  }
  async function request(cmd,params){
    if(loading)return;
    loading=true;
    try{
      const next=await call(cmd,params);
      if(stopped)return;
      if(data?.snapshot.stamp!==next.snapshot.stamp)$("replayed").replaceChildren();
      data=next; status=next.status;
      if(cmd==="budget"){formDate="";toast("已保存今日风险预算");}
      draw();update();
    }catch(err){toast(err.message);$("screenStatus").textContent=err.message;}
    finally{loading=false;}
  }
  function sync(next){
    if(!next.screen)return;
    online=true;status=next.screen;
    const key=JSON.stringify(next.stocks.map(({config:c})=>[c.code,c.shares,c.cost]));
    if(data?.status.revision!==status.revision) request("load");
    if(lastPositions!==key||lastDay!==next.today){lastPositions=key;lastDay=next.today;draw();}
    update();
  }
  function switchView(screen){
    $("watchView").hidden=screen;
    $("screenView").hidden=!screen;
    for(const [id,active] of [["watchTab",!screen],["screenTab",screen]]){
      $(id).classList.toggle("active",active);$(id).setAttribute("aria-pressed",String(active));
    }
    if(screen && !data && state)request("load");
    if(!screen && state)drawDetail();
  }
  function page(name){
    for(const el of $("screenTabs").querySelectorAll("button")){
      const active=el.dataset.page===name;
      $(el.dataset.page).hidden=!active;el.classList.toggle("active",active);
    }
  }
  function stats(values){
    if(!values.length)return "暂无已完成的有效样本";
    return `${values.length} 笔 · 胜率 ${fmt(100*values.filter(x=>x>0).length/values.length,1)}% · 平均单笔 ${percent(values.reduce((a,b)=>a+b,0)/values.length)} · 最差 ${percent(Math.min(...values))}`;
  }
  async function test(code){
    const hold=Number($("holdDays").value);
    const target=$(code?"simResults":"replayed");
    const button=code?$("simForm").querySelector("button"):$("replay");
    if(button.disabled)return;
    button.disabled=true;target.textContent="正在读取完整交易日…";
    try{
      if(code){
        const {first,last,trades}=await call("backtest",{code,hold});
        target.innerHTML=`<p>${text(code)} · ${hold} 日 · ${text(first)} 至 ${text(last)} · ${stats(trades.map(t=>t[2]))}</p>`+
          (trades.length?table(["模拟买入","模拟退出","收益"],trades.map(([a,b,n])=>[text(a),text(b),percent(n)])):"");
      }else{
        const rows=await call("review",{hold});
        target.innerHTML=`<p>${hold} 日 · ${stats(rows.map(r=>r[3]).filter(valid))}</p>`+
          (rows.length?table(["记录日","观察股","模拟收益","退出日 / 备注"],rows.map(([d,n,c,g,r])=>[text(d),`${text(n)} ${c}`,percent(g),text(r)])):"");
      }
    }catch(err){target.textContent=err.message;}
    finally{button.disabled=false;}
  }
  function setup(){
    $("screenTab").onclick=()=>switchView(true);
    $("watchTab").onclick=()=>switchView(false);
    $("screenScan").onclick=()=>request("scan");
    $("screenAuto").onchange=e=>request("auto",{enabled:e.target.checked});
    $("screenTabs").onclick=e=>{if(e.target.dataset.page)page(e.target.dataset.page);};
    $("budgetForm").onsubmit=e=>{
      e.preventDefault();
      request("budget",Object.fromEntries(new FormData(e.target)));
    };
    $("simForm").onsubmit=e=>{e.preventDefault();test(e.target.elements.code.value);};
    $("replay").onclick=()=>test("");
    $("candidates").onclick=async e=>{
      const {track,sim}=e.target.dataset;
      if(sim){page("simulation");$("simForm").elements.code.value=sim;test(sim);$("simForm").scrollIntoView();}
      if(!track)return;
      try{
        if(!state.stocks.some(s=>s.config.code===track)){
          await call("track",{code:track});
          toast("已加入盯盘，不改变持仓或预警");
        }
        selected=track;
        await refresh();
        switchView(false);
        $("workspace").scrollIntoView();
      }catch(err){toast(err.message);}
    };
  }
  return {setup,sync,offline(){online=false;update();}};
})();
