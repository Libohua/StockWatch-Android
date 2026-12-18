// Offline smoke test of the deferred scripts, with DOM stand-ins and synthetic data.
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const path = require("node:path");
const source = name => fs.readFileSync(path.join(__dirname, name),"utf8");
const element = () => ({
  setAttribute(){}, replaceChildren(){}, classList:{toggle(){}}, style:{}, querySelector:element,
  getBoundingClientRect:()=>({left:0}),querySelectorAll:()=>[],clientWidth:680
});
const nodes = Object.fromEntries([...source("index.html").matchAll(/id="([^"]+)"/g)].map(m=>[m[1],element()]));
const ctx = vm.createContext({
  document:{getElementById:id=>nodes[id],querySelectorAll:()=>[],addEventListener(){}},
  window:{addEventListener(){}}, console, setInterval(){}, setTimeout(){}, clearTimeout(){}, AbortSignal,
  fetch:()=>new Promise(()=>{})
});
for(const file of ["pro.js","smart.js","screen.js","app.js"]) vm.runInContext(source(file),ctx,{filename:file});
const q = {name:"测试股票",date:"2026-12-18",time:"10:00:00",price:20,pct:1,flow:12000};
const stock = {q,config:{name:q.name,code:"603256",shares:100,cost:19},
  points:[["09:30",18,18,9000],["09:31",20,19,12000]],
  daily:[["2026-12-16",-500],["2026-12-17",null],[q.date,12000]],
  candles:Array.from({length:120},(_,i)=>({day:q.date,o:20,c:19,h:21,l:18,
    ma5:19,ma10:20,ma20:19,ma60:20,vol:3000,dif:.5,dea:.3,macd:.4,rsi:50,mfi:i%90})),
  board:{members:[],total:0},rating:{coverage:65,value:55,label:"震荡",parts:[]}};
ctx.fixture={version:5,stocks:[stock],indices:[],alerts:[],voice:false,today:q.date};
vm.runInContext("state=fixture;render()",ctx);
assert.equal(nodes.versionTag.textContent,"智能版 V5");
assert.equal(ctx.document.title,"量脉智能版_V5");
assert.match(nodes.summary.innerHTML,/\+100.00/);
assert.match(nodes.rating.innerHTML,/65%/);
const click=(id,dataset)=>nodes[id].onclick({target:{dataset}});
stock.desk={observations:["规则解读"],market:{day:"2026-12-17",rows:[],avg:null,label:"仅供参考"},
  ann:{data:[{title:"<测试公告>",url:"javascript:alert(1)",hint:"注意",excerpts:["摘录"]}]},news:{error:true}};
click("deskTabs",{desk:"ann"});
assert.match(nodes.deskContent.innerHTML,/&lt;测试公告&gt;/);
assert.doesNotMatch(nodes.deskContent.innerHTML,/javascript:/);
click("deskTabs",{desk:"news"});
assert.match(nodes.deskContent.innerHTML,/暂不可用/);
click("deskTabs",{desk:"overview"});
assert.match(nodes.deskContent.innerHTML,/规则解读/);
assert.match(vm.runInContext("reportText({rows:[],alerts:[],omitted:['停牌'],closing:true})",ctx),/收盘复盘/);
for (const width of [305,680]) {
  nodes.chart.clientWidth=width;
  for (const mode of ["price","flow","days","k"]) {
    click("tabs",{mode});
    for (const indicator of ["macd","vol","rsi","mfi"]) {
      click("indicator",{indicator});
      assert.match(nodes.chart.innerHTML,/<svg/);
      assert.doesNotMatch(nodes.chart.innerHTML,/NaN|undefined|Infinity/);
      nodes.chart.onpointermove({clientX:240});
      nodes.chart.onpointerleave();
    }
  }
}
stock.candles=[];
stock.daily=[];
stock.q={};
vm.runInContext("render()",ctx);
assert.match(nodes.chart.innerHTML,/等待日线/);
console.log("Charts, hover handlers, P/L, data gaps and empty state OK");
async function checkScreen(){
  const stamp=Date.now()/1000;
  const candidate={code:"600011",name:"测试选股",sector:"电力",score:88,ts:stamp,
    flags:[],top:10,bottom:9.9,stop:9.5,target:11,ma:[10,9,8],parts:{},price:10,pct:1};
  const snapshot={day:q.date,stamp,time:"10:05",picks:[candidate.code],ranked:[candidate],
    indices:[{},{},{pct:1}],sectors:[],score:60};
  const budget={confirmed:q.date,pnl:0,loss:0,capital:400000,limit:40000,risk:2000,draw:8,daily:6000,goal:10};
  const status={revision:1,cached:false};
  Object.assign(ctx.fixture,{screen:status,session:true});
  ctx.fetch=async()=>({ok:true,json:async()=>({result:{budget,history:[],snapshot,status:{...status}}})});
  const run=async()=>{
    vm.runInContext("render()",ctx);
    await new Promise(resolve=>setImmediate(resolve));
  };
  await run();
  nodes.screenTab.onclick();
  assert.equal(nodes.watchView.hidden,true);
  assert.match(nodes.picks.innerHTML,/4000 股/);
  assert.match(nodes.picks.innerHTML,/加入盯盘/);
  budget.pnl=-6000;status.revision++;
  await run();
  assert.match(nodes.gate.textContent,/暂停线/);
  assert.doesNotMatch(nodes.picks.innerHTML,/4000 股/);
  budget.pnl=0;budget.loss=8;status.revision++;
  await run();
  assert.match(nodes.gate.textContent,/暂停线/);
  budget.loss=0;status.revision++;candidate.code=stock.config.code;snapshot.picks=[candidate.code];
  await run();
  assert.match(nodes.picks.innerHTML,/已有持仓/);
  assert.match(nodes.picks.innerHTML,/查看盯盘/);
  nodes.watchTab.onclick();
  assert.equal(nodes.screenView.hidden,true);
  console.log("Integrated workspace, position sizing and risk pauses OK");
}
checkScreen().catch(e=>{console.error(e);process.exitCode=1;});
