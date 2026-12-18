"use strict";
const kOptions = {period:60,indicator:"macd"};
const averages = ["ma5","ma10","ma20","ma60"];
const palette = ["#efc46c","#65b2ff","#cc93ff","#62dbc7"];

function scoreBadge(r) {
  if (!valid(r.value)) return `<span class="note">—</span>`;
  const tone = r.value>=60?"up":r.value<40?"down":"";
  return `<span class="ratingBadge ${tone}" title="有效权重 ${r.coverage}%">${r.value} ${text(r.label)}</span>`;
}

function drawAnalysis({config, q, rating, candles, board}) {
  $("scoreHeading").textContent = `${q.name || config.name} · 短线强弱`;
  $("rating").innerHTML = `<div class="scoreTotal">
    <strong>${rating.value??"—"}<small>/ 100</small></strong><b>${text(rating.label)}</b>
    <span class="note">有效权重 ${rating.coverage}%</span></div>`+
    rating.parts.map(p=>`<div class="part">
      <div><b>${text(p.label)}</b><span>${p.points??"—"} / ${p.weight}</span></div>
      <div class="gauge"><i style="width:${(p.points||0)*100/p.weight}%"></i></div>
      <span class="note">${text(p.reason)}</span></div>`).join("");

  const {members,avg,spread,total}=board;
  const peers = members.map(p=>`<div title="${text(p.code)} · ${text(p.time)}">
    <span>${text(p.name)}</span><b class="${color(p.pct)}">${pct(p.pct)}</b></div>`).join("");
  const status = !valid(spread)?"样本不足":q.pct*avg<0?"走势分化":q.pct*avg>0?"同向波动":"涨跌持平";
  $("linkage").innerHTML = `<div class="panelHead"><h2>板块联动</h2>
    <span class="note">${text(board.name || "待选择")} · ${members.length}/${total}</span></div>` +
    (total ? `<div class="compare">
      ${stat("样本等权涨幅",pct(avg),color(avg))}
      ${stat("相对强弱",valid(spread)?fmt(spread,2,true)+" 点":"—",color(spread))}
      ${stat("个股与板块",status)}
    </div><div class="peers">${peers}</div><div class="note">剔除本股 · 对比样本并非官方行业指数</div>` :
    `<p class="note">点击股票的设置按钮，选择板块或添加对比股票。</p>`);

  const last=candles.at(-1), prev=candles.at(-2);
  if (!last) {
    $("technical").textContent="技术指标等待日线数据";
    return;
  }
  const trend= !valid(last.ma20)?"均线样本不足": last.ma5>last.ma10 && last.ma10>last.ma20 ? "短均线多头排列":
    last.ma5<last.ma10 && last.ma10<last.ma20 ? "短均线空头排列":"短均线交错";
  const cross= !valid(last.macd)?"样本不足":
    valid(prev?.macd) && prev.macd<=0 && last.macd>0?"金叉":
    valid(prev?.macd) && prev.macd>=0 && last.macd<0?"死叉":
    last.macd>0?"红柱":last.macd<0?"绿柱":"零轴";
  const rsi=last.rsi;
  $("technical").innerHTML = `<div class="note">技术观察 · ${text(last.day)} · 盘中日线未收盘</div>
    <div class="compare">${stat("MA 5 / 10 / 20",trend)}
    ${stat("MACD 12 / 26 / 9",cross+" "+fmt(last.macd,3),color(last.macd))}
    ${stat("RSI 14",fmt(rsi,1)+(valid(rsi)?rsi>=70?" 高位":rsi<=30?" 低位":" 中间区":""))}</div>`;
}

function drawCandles({candles}) {
  const el=$("chart"), bars=candles.slice(-kOptions.period), kind=kOptions.indicator;
  el.onpointermove=el.onpointerleave=null;
  if (!bars.length) {
    $("legend").textContent="前复权日 K";
    el.innerHTML=`<div class="empty">等待日线数据 · 可切换至分时查看报价</div>`;
    return;
  }
  const w=Math.max(260, el.clientWidth), left=54, right=w-10, dx=(right-left)/bars.length;
  const x=i=>left+(i+.5)*dx;
  const bw=Math.max(1,Math.min(16,dx*.66));
  const values=bars.flatMap(b=>[b.h,b.l,...averages.map(k=>b[k])]).filter(valid);
  const lo=Math.min(...values),hi=Math.max(...values),pad=(hi-lo||1)*.05;
  const y=n=>10+181*(hi+pad-n)/(hi-lo+2*pad);
  const aux=kind==="macd"?["dif","dea","macd"]:[kind];
  const range=bars.flatMap(b=>aux.map(k=>b[k])).filter(valid);
  const oscillator=kind==="rsi" || kind==="mfi";
  const floor=oscillator?0:Math.min(0,...range);
  const ceil=oscillator?100:Math.max(0,...range);
  const y2=n=>232+72*(ceil-n)/(ceil-floor||1);
  const line=(x1,y1,x2,yEnd,stroke,extra="")=>`<path d="M${x1},${y1} L${x2},${yEnd}" stroke="${stroke}" ${extra}/>`;
  const grid=(v,label)=>line(left,v,right,v,"#293748",'stroke-dasharray="3 3"')+
    `<text x="${left-6}" y="${v+4}" text-anchor="end">${label}</text>`;
  const curve=(key,scale,stroke)=>{
    const points=bars.map((b,i)=>valid(b[key])?`${x(i)},${scale(b[key])}`:"").filter(Boolean);
    if (!points.length) return "";
    return `<polyline points="${points.join(" ")}" fill="none" stroke="${stroke}" stroke-width="1.4" stroke-linejoin="round"/>`;
  };
  let svg=`<svg viewBox="0 0 ${w} 334" role="img" aria-label="前复权日 K 线和技术指标">`;
  for (let i=0;i<5;i++) {
    const n=hi+pad-i*(hi-lo+2*pad)/4;
    svg+=grid(y(n),fmt(n));
  }
  for (const n of kind==="rsi"?[30,70]:kind==="mfi"?[20,80]:[floor,ceil]) {
    svg+=grid(y2(n),kind==="vol"?money(n,false):fmt(n,oscillator?0:2));
  }
  if(kind==="macd") svg+=line(left,y2(0),right,y2(0),"#556575");
  const ticks=Math.min(bars.length,w>480?5:3);
  const dates=new Set(Array.from({length:ticks},(_,i)=>Math.round(i*(bars.length-1)/Math.max(1,ticks-1))));
  bars.forEach((b,i)=>{
    const tone=b.c>=b.o?"var(--up)":"var(--down)";
    svg+=line(x(i),y(b.h),x(i),y(b.l),tone);
    svg+=`<rect x="${x(i)-bw/2}" y="${Math.min(y(b.o),y(b.c))}" width="${bw}" height="${Math.max(1,Math.abs(y(b.o)-y(b.c)))}" fill="${tone}"/>`;
    if(!oscillator && valid(b[kind])) {
      const stroke=kind==="vol"?tone:b.macd>0?"var(--up)":"var(--down)";
      svg+=line(x(i),y2(0),x(i),y2(b[kind]),stroke,`stroke-width="${bw}" opacity=".72"`);
    }
    if(dates.has(i)) svg+=`<text x="${x(i)}" y="325" text-anchor="${i===0?"start":i===bars.length-1?"end":"middle"}">${text(b.day.slice(5))}</text>`;
  });
  averages.forEach((key,i)=>svg+=curve(key,y,palette[i]));
  if(kind==="macd") svg+=curve("dif",y2,palette[0])+curve("dea",y2,palette[1]);
  if(oscillator) svg+=curve(kind,y2,palette[2]);
  if(!range.length) svg+=`<text x="${w/2}" y="268" text-anchor="middle">指标样本不足</text>`;
  el.innerHTML=svg+`</svg><div class="subCaption"></div><div class="cursor" hidden></div><div class="tip" hidden></div>`;
  const tip=el.querySelector(".tip"),cursor=el.querySelector(".cursor");
  function labels(b) {
    $("legend").innerHTML=`前复权 · ${text(b.day)} `+averages.map((key,i)=>
      `<span style="color:${palette[i]}">${key.toUpperCase()} ${fmt(b[key])}</span>`).join(" ");
    el.querySelector(".subCaption").innerHTML=kind==="vol"?`成交量 ${money(b.vol,false)} 手`:
      kind==="rsi"?`RSI(14) ${fmt(b.rsi)}`:
      kind==="mfi"?`MFI(14) ${fmt(b.mfi)} · 量价指标，非主力净额`:
      `<span style="color:${palette[0]}">DIF ${fmt(b.dif,3)}</span>　<span style="color:${palette[1]}">DEA ${fmt(b.dea,3)}</span>　MACD ${fmt(b.macd,3)}`;
  }
  labels(bars.at(-1));
  el.onpointermove=e=>{
    const i=Math.max(0,Math.min(bars.length-1,Math.floor((e.clientX-el.getBoundingClientRect().left-left)/dx)));
    const b=bars[i];
    labels(b);
    tip.hidden=cursor.hidden=false;
    cursor.style.left=x(i)+"px";
    tip.innerHTML=`${text(b.day)}<br>开 ${fmt(b.o)}　收 ${fmt(b.c)}<br>高 ${fmt(b.h)}　低 ${fmt(b.l)}<br>成交 ${money(b.vol,false)} 手`;
    tip.style.left=Math.max(0,x(i)+tip.offsetWidth+14>w?x(i)-tip.offsetWidth-10:x(i)+10)+"px";
  };
  el.onpointerleave=()=>{tip.hidden=cursor.hidden=true;labels(bars.at(-1));};
}
