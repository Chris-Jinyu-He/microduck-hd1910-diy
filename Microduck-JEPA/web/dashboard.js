"use strict";

// The server supplies the learned forecasts. No prediction is made by the chart.
const $ = id => document.getElementById(id);
const fmt = (n, places=2) => Number.isFinite(n) ? n.toFixed(places) : "—";
const count = n => Number.isFinite(n) ? n.toLocaleString("en-US") : "—";
const point = p => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite);
const distance = (a,b) => point(a) && point(b) ? Math.hypot(a[0]-b[0],a[1]-b[1]) : null;
const visible = f => f.visible ? [f.x, f.y] : null;

let frames=[], frame=0, mode="bounce", seed=42, timer, job, historyRows=[];
const controls = ["play","timeline","forward","back","restart"];
function select(id, key, value) {
  for (const b of $(id).querySelectorAll("button")) {
    b.setAttribute("aria-pressed", String(b.dataset[key] === value));
  }
}
async function request(path, signal) {
  const r = await fetch(path, {signal, cache:"no-store"});
  if (!r.ok) throw new Error("HTTP "+r.status);
  return r.json();
}
function svg(parent, name, attrs, text) {
  const shape=document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [k,v] of Object.entries(attrs)) shape.setAttribute(k,v);
  if (text != null) shape.textContent=text;
  parent.append(shape);
  return shape;
}
function toggle(run) {
  clearInterval(timer);
  timer=null;
  if (run && frames.length) {
    if (frame===frames.length-1) render(0);
    timer=setInterval(()=>render((frame+1)%frames.length),200);
  }
  // The SVG root has no HTML hidden property on some browsers.
  $("play-icon").toggleAttribute("hidden",Boolean(timer));
  $("pause-icon").toggleAttribute("hidden",!timer);
  $("play").setAttribute("aria-label",timer?"暂停":"播放");
}
function seek(n) {
  if (!frames.length) return;
  toggle(false);
  render(Math.min(Math.max(n,0),frames.length-1));
}
function coords(id, pair, err) {
  const cells=$(id).querySelectorAll("td");
  cells[0].textContent=fmt(pair?.[0],1);
  cells[1].textContent=fmt(pair?.[1],1);
  cells[2].textContent=fmt(err);
}
function drawField(f) {
  const layer=$("marks");
  layer.replaceChildren();
  const trail=svg(layer,"g",{"clip-path":"url(#square)"});
  // Draw previous observations for context. Always break the trail at a hidden frame.
  for (let i=Math.max(0,frame-11);i<=frame;i++) {
    const p=frames[i];
    if (!p.visible) continue;
    const opacity=1-(frame-i)/12;
    const prev=frames[i-1];
    if (prev?.visible) svg(trail,"line",{x1:prev.x,y1:prev.y,x2:p.x,y2:p.y,
      stroke:"#FFB269","stroke-width":.24,opacity:opacity*.8});
    if (i<frame) svg(trail,"circle",{cx:p.x,cy:p.y,r:i>=frame-2 ? .8 : .45,fill:"#FFB269",opacity});
  }
  if (f.visible) {
    svg(layer,"circle",{cx:f.x,cy:f.y,r:3,fill:"url(#ball)"});
  }
  // A hidden present frame has no anchor. Do not draw a vector from its unseen coordinates.
  function ray(to,color) {
    if (f.visible && point(to)) svg(layer,"line",{x1:f.x,y1:f.y,x2:to[0],y2:to[1],
      stroke:color,"stroke-width":.28,"stroke-dasharray":"1.1 .85",opacity:.9});
  }
  ray(f.linear,"#cca7ff");
  ray(f.jepa,"#66f4d4");
  if (point(f.linear)) {
    const [x,y]=f.linear;
    svg(layer,"path",{d:"M-2.7 -2.7L2.7 2.7M-2.7 2.7L2.7 -2.7",
      transform:"translate("+x+" "+y+")",stroke:"#c69afa","stroke-width":.52});
  }
  if (point(f.jepa)) {
    const [cx,cy]=f.jepa;
    svg(layer,"circle",{cx,cy,r:2.45,stroke:"#66f4d4","stroke-width":.55,fill:"#66f4d418"});
  }
  if (point(f.truth)) {
    const [x,y]=f.truth;
    svg(layer,"path",{d:"M0 -1.4L1.4 0L0 1.4L-1.4 0Z",transform:"translate("+x+" "+y+")",
      stroke:"#142C36","stroke-width":.25,fill:"#fff"});
  }
}
function sparkline() {
  const box=$("spark");
  box.replaceChildren();
  const data=frames.slice(Math.max(0,frame-21),frame+1).map(f=>distance(f.jepa,f.truth)).filter(Number.isFinite);
  if (data.length < 2) return;
  const peak=Math.max(.1,...data);
  const xy=data.map((v,i)=>[3+133*i/(data.length-1),44-v/peak*37]);
  const d="M"+xy.join("L");
  svg(box,"path",{d:d+"L136 46H3Z",fill:"#e5f6f1"});
  svg(box,"path",{d,fill:"none",stroke:"#178e7f","stroke-width":1.8,"stroke-linejoin":"round"});
  svg(box,"circle",{cx:136,cy:xy[xy.length-1][1],r:3,fill:"#087c72"});
}
function render(index) {
  frame=index;
  const f=frames[frame],err=distance(f.jepa,f.truth);
  $("clock").textContent=fmt(frame*.2,1)+" s";
  $("timeline").value=frame;
  $("count").textContent=(frame+1)+" / "+frames.length;
  $("covered").hidden=f.visible;
  $("error").textContent=fmt(err);
  $("time-span").textContent=fmt(frame*.2,1)+" → "+fmt((frame+2)*.2,1)+" s";
  $("back").disabled=frame===0;
  $("forward").disabled=frame===frames.length-1;
  coords("current",visible(f));
  coords("truth",f.truth);
  coords("linear",f.linear,distance(f.linear,f.truth));
  coords("jepa",f.jepa,err);
  drawField(f);
  sparkline();
  const messages={
    straight:"小球水平匀速运动，撞墙后折返。紫色叉表示沿原方向外推的位置。",
    bounce:"小球碰壁会反弹。匀速外推到边界就停，观察两种预测在反弹时的差别。",
    occluded:"画面每隔 6 帧遮挡一次。预测时只能使用最近 3 帧中可见的信息。"
  };
  $("explanation").textContent=frame<2?"等待 3 帧输入。播放或点按下一帧后查看预测。":
    frame>=frames.length-2?"已到序列末尾，剩余画面不足以对照 400 毫秒后的结果。":messages[mode];
}
function firstExample() {
  // A reproducible first collision, independent of the model's result.
  if (mode==="bounce") {
    for(let i=2;i<frames.length-2;i++) {
      const a=frames[i-1], b=frames[i], c=frames[i+2];
      if(Math.hypot(c.x-b.x-2*(b.x-a.x),c.y-b.y-2*(b.y-a.y))>.1) return i;
    }
  }
  return Math.min(frames.length-3,mode==="occluded"?6:7);
}
async function loadDemo() {
  toggle(false);
  job?.abort();
  const call=job=new AbortController();
  select("modes","mode",mode);
  frames=[];
  for(const id of controls) $(id).disabled=true;
  $("covered").hidden=true;
  $("load").hidden=false;
  $("load").textContent="正在读取本次模拟…";
  $("marks").replaceChildren();
  $("spark").replaceChildren();
  $("timeline").value=0;
  for(const id of ["error","engine","latency","clock","time-span","count","explanation"]) $(id).textContent="—";
  for(const id of ["current","jepa","truth","linear"]) coords(id,null);
  $("seed").textContent="SEED "+String(seed).padStart(5,"0");
  try {
    const data=await request("/api/demo?mode="+mode+"&seed="+seed,call.signal);
    if(call.signal.aborted) return;
    if (!Array.isArray(data.frames)||data.frames.length<5) throw new Error("序列数据不完整");
    frames=data.frames;
    $("engine").textContent=data.backend || "—";
    $("latency").textContent="推理中位数 "+fmt(data.inference_ms,2)+" ms";
    $("timeline").max=frames.length-1;
    for(const id of controls) $(id).disabled=false;
    $("load").hidden=true;
    render(firstExample());
  } catch(e) {
    if(call.signal.aborted) return;
    frames=[];
    $("load").textContent="无法载入预测，请检查本机服务和模型。点「换一条」重试。";
    $("explanation").textContent=e.message;
  }
}
$("play").onclick=()=>toggle(!timer);
$("back").onclick=()=>seek(frame-1);
$("forward").onclick=()=>seek(frame+1);
$("restart").onclick=()=>{seek(0);toggle(true);};
$("timeline").oninput=e=>seek(+e.target.value);
$("new-seed").onclick=()=>{seed=(seed+1+Math.floor(Math.random()*99999))%100000;loadDemo();};
$("modes").onclick=e=>{
  if(e.target.dataset.mode){mode=e.target.dataset.mode;loadDemo();}
};
document.addEventListener("keydown",e=>{
  if(e.ctrlKey||e.altKey||e.metaKey||!frames.length) return;
  if(e.code==="Space"&&!e.target.closest("button,a")) toggle(!timer);
  else if(e.key==="ArrowLeft") seek(frame-1);
  else if(e.key==="ArrowRight") seek(frame+1);
  else return;
  e.preventDefault();
});
document.addEventListener("visibilitychange",()=>{if(document.hidden) toggle(false);});

function scores(data) {
  const body=$("scores").tBodies[0];body.replaceChildren();
  const titles={all:"全部",straight:"匀速段",bounce:"反弹段",occluded:"含遮挡"};
  for(const id in titles) {
    const row=data[id];
    if(!row) continue;
    const tr=body.insertRow();
    const label=document.createElement("th"); label.textContent=titles[id];tr.append(label);
    tr.insertCell().textContent=count(row.n);
    const values=[row.jepa,row.linear,row.still];
    const min=Math.min(...values.filter(Number.isFinite));
    for(const value of values) {
      const td=tr.insertCell();
      td.textContent=fmt(value,3);
      if(Number.isFinite(value)&&value===min) {
        td.className="best";td.title="本行最低误差";
      }
    }
  }
}
function trend(stat) {
  select("history","stat",stat);
  const box=$("curve");box.replaceChildren();
  const rows=historyRows.filter(row=>Number.isFinite(row[stat]));
  if (!rows.length) {$("trend").textContent="此项暂无训练记录。";return;}
  const ys=rows.map(row=>row[stat]);
  const scale=Math.max(.001,Math.max(...ys)*1.1);
  const values=ys.map((y,i)=>[48+380*i/Math.max(1,ys.length-1),123-y/scale*113]);
  const labels={fill:"#586f77","font-size":11,"font-family":"monospace"};
  for(let g=0;g<=3;g++) {
    const y=123-113*g/3;
    svg(box,"path",{d:"M48 "+y+"H428",stroke:"#e0e9e8"});
    svg(box,"text",{...labels,x:42,y:y+4,"text-anchor":"end"},fmt(scale*g/3,scale<.1?3:2));
  }
  const d="M"+values.join("L");
  svg(box,"path",{d:d+"L"+values[values.length-1][0]+" 123H48Z",fill:"#ddf3ed","fill-opacity":.7});
  svg(box,"path",{d,stroke:"#117d71","stroke-width":2.2,"stroke-linejoin":"round",fill:"none"});
  for(const [i,[cx,cy]] of values.entries()) {
    const c=svg(box,"circle",{cx,cy,r:i===values.length-1?3.7:2.1,fill:"#117d71"});
    svg(c,"title",{},"第 "+rows[i].epoch+" 轮　"+fmt(ys[i],4));
    if(i===0||i===values.length-1||i===Math.floor(values.length/2)&&values.length>3) {
      svg(box,"text",{...labels,x:cx,y:143,"text-anchor":i===values.length-1?"end":"middle"},"第 "+rows[i].epoch+" 轮");
    }
  }
  const decimals=stat==="loss"?5:3;
  $("trend").textContent=(stat==="loss"?"训练损失":"验证集位置误差")+"　"+fmt(ys[0],decimals)+" → "+fmt(ys[ys.length-1],decimals)+(stat==="loss"?"":" px");
}
$("history").onclick=e=>{if(e.target.dataset.stat) trend(e.target.dataset.stat);};
async function loadMetrics() {
  try {
    const data=await request("/api/metrics");
    scores(data.scores);
    $("dataset").textContent=count(data.n_test)+" 条序列";
    historyRows=data.history || [];
    trend("loss");
    const items=["训练设备 "+String(data.device).toUpperCase(), count(data.parameters)+" 个参数",
      "ONNX "+fmt(data.onnx_bytes/1048576,2)+" MiB",
      "导出最大绝对差 "+(Number.isFinite(data.parity_max_abs)?data.parity_max_abs.toExponential(2):"—")];
    for (const text of items) {
      const span=document.createElement("span"); span.textContent=text;$("meta").append(span);
    }
  } catch(e) {
    $("scores").tBodies[0].replaceChildren();
    $("trend").textContent="暂无训练记录";
    $("metric-problem").hidden=false;
    $("metric-problem").textContent="实验报告暂不可用，请检查本地训练和评估结果。"+e.message;
  }
}
loadDemo();
loadMetrics();
