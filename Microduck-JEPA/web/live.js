import { receiveCamera } from "./camera.js";

const el = id => document.getElementById(id);
const view = el("view"), ctx = view.getContext("2d"), chart = el("crop").getContext("2d");
const video = document.createElement("video");
video.muted = video.playsInline = true;
function surface(w, h) {
  const node = document.createElement("canvas");
  node.width = w; node.height = h;
  return node.getContext("2d", {willReadFrequently:true});
}
// Neither annotations nor the predicted position can enter the model input.
const W = view.width, H = view.height, raw = surface(W,H), gray = surface(128,128);
const STEP = 200;
let source = "", ready = false, running = false, streamClose, cameraSession = 0;
let rotation = 0, manual = false, frameNo = 0, freshAt = 0, opened = 0, alreadySent = -1;
let requestId, watchdog, demoLoop, generation = 0, timer, busy = false, seq = 0, last = -Infinity;
let bounds, box, drag, trail = [];
let backendInfo, summary;
const initialNote = el("coverage").textContent;
const fmt = n => Number.isFinite(n) ? n.toFixed(2) : "—";
const position = p => p ? p.map(v => v.toFixed(1)).join(", ") : "—";
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
function status(text, alert=false) {
  el("status").textContent = text;
  el("status").classList.toggle("alert", alert);
}
function controls() {
  const active = Boolean(source && frameNo);
  el("camera").disabled = !ready || !backendInfo?.camera_origin || source === "camera";
  el("demo").disabled = !ready || source === "demo";
  el("stop").disabled = !source;
  el("rotate").disabled = !active || source === "demo";
  el("center").disabled = el("predict").disabled = !active;
  el("predict").textContent = running ? "暂停预测" : "开始预测";
  el("idle").hidden = active;
  view.classList.toggle("enabled", active);
  el("source").textContent = source === "camera" ? "机器鸭相机" : source ? "合成输入 · 未取相机" : "未选择输入";
  el("sampling").textContent = active ? (running ? "5 Hz 采样" : "仅预览") + "　" + rotation + "°" : source ? "等待首帧…" : "等待画面";
}
function stats(d={}) {
  for (const [id,pt] of [["point",d.current],["future",d.pred],["prior",d.past_pred]]) el(id).textContent = position(pt);
  el("error").textContent = fmt(d.error);
  if (d.keepTotals) return;
  summary = d.n > 0 ? {
    source, backend:backendInfo.backend, model_sha256:backendInfo.model_sha256,
    sampled_frames:seq, scored_pairs:d.n, grid_size:64, horizon_ms:400,
    mean_error_px:d.mean, linear_mean_error_px:d.linear_mean,
    last_inference_ms:d.ms, rotation_deg:rotation, recorded_at:new Date().toISOString()
  } : null;
  el("export").disabled = !summary;
  el("coverage").textContent = summary
    ? (source === "camera" ? "相机" : "合成") + " · 采样 " + seq + " 帧，完成 " + d.n + " 次配对。只导出统计，不含图像。"
    : initialNote;
  el("samples").textContent = d.n ?? 0;
  el("mean").textContent = fmt(d.mean);
  el("linear").textContent = fmt(d.linear_mean);
  el("latency").textContent = fmt(d.ms);
}
function drawCrop(data={}) {
  chart.fillStyle = "#10252e"; chart.fillRect(0,0,448,448);
  if (source && frameNo) chart.drawImage(gray.canvas,0,0,448,448);
  chart.save(); chart.scale(7,7); chart.lineCap = "round";
  chart.lineWidth = .13; chart.strokeStyle = "#7e9aa952";
  for (let i=8; i<64; i+=8) {
    chart.beginPath(); chart.moveTo(0,i); chart.lineTo(64,i);
    chart.moveTo(i,0); chart.lineTo(i,64); chart.stroke();
  }
  chart.lineWidth = .44; chart.strokeStyle = "#ffaf58b3"; chart.beginPath();
  let pen = false;
  for (const p of trail) {
    if (p) pen ? chart.lineTo(...p) : chart.moveTo(...p);
    pen = !!p;
  }
  chart.stroke();
  if (data.current) {
    chart.fillStyle = "#ffa443"; chart.beginPath(); chart.arc(...data.current,1.65,0,2*Math.PI); chart.fill();
  }
  if (data.pred) {
    chart.lineWidth = .86; chart.strokeStyle = "#65f9cc";
    chart.beginPath(); chart.arc(...data.pred,3.35,0,2*Math.PI); chart.stroke();
  }
  if (data.past_pred) {
    const [x,y] = data.past_pred;
    chart.lineWidth = .8; chart.strokeStyle = "#b585ff"; chart.beginPath();
    chart.moveTo(x-2,y-2); chart.lineTo(x+2,y+2); chart.moveTo(x+2,y-2); chart.lineTo(x-2,y+2); chart.stroke();
  }
  chart.restore();
}
function cut() {
  gray.drawImage(raw.canvas,box.x,box.y,box.side,box.side,0,0,128,128);
  const image = gray.getImageData(0,0,128,128), d = image.data, bytes = new Uint8Array(128*128);
  for (let i=0,j=0; i<d.length; i+=4,j++) {
    const v = (77*d[i]+150*d[i+1]+29*d[i+2]+128)>>8;
    d[i]=d[i+1]=d[i+2]=bytes[j]=v;
  }
  gray.putImageData(image,0,0);
  return bytes;
}
function paint() {
  const {x,y,side:s} = box;
  ctx.drawImage(raw.canvas,0,0);
  ctx.fillStyle = "#0a1b2699"; ctx.beginPath(); ctx.rect(0,0,W,H);
  ctx.rect(x,y,s,s); ctx.fill("evenodd");
  ctx.strokeStyle="#72fad3"; ctx.lineWidth=2; ctx.strokeRect(x,y,s,s);
  ctx.fillStyle=ctx.strokeStyle;
  for (const i of [x,x+s]) for (const j of [y,y+s]) ctx.fillRect(i-5,j-5,10,10);
  if (!running) { cut(); drawCrop(); }
}
function fit(x,y,size) {
  const s = clamp(size, Math.min(64,bounds.w,bounds.h), Math.min(bounds.w,bounds.h));
  box = {x:clamp(x-s/2,bounds.x,bounds.x+bounds.w-s),
         y:clamp(y-s/2,bounds.y,bounds.y+bounds.h-s), side:s};
}
function center() { fit(W/2,H/2,source==="demo" ? 480 : Math.min(bounds.w,bounds.h)*.8); }
function pause(keepTotals=false) {
  running=false; generation++; clearTimeout(timer); trail=[];
  controls(); stats({keepTotals});
  if (frameNo) paint();
  status("仅本地预览。框住整个黑色方块，点击「开始预测」重新计分。");
}
function stop(message, alert=false) {
  source=""; frameNo=0; drag=null; cameraSession++;
  clearInterval(watchdog); cancelAnimationFrame(demoLoop);
  if (requestId !== undefined) video.cancelVideoFrameCallback?.(requestId);
  streamClose?.(); streamClose=null;
  rotation=0; manual=false; pause(Boolean(message)); drawCrop();
  ctx.clearRect(0,0,W,H);
  el("idleLabel").textContent="将黑底白球实验屏正对鸭子镜头";
  status(message + (Number(el("samples").textContent)>0 ? " 下方保留上一轮统计。" : ""),alert);
}
async function query(path,options={}) {
  const controller = new AbortController();
  const timeout = setTimeout(()=>controller.abort(),5000);
  try {
    const r = await fetch(path,{...options,signal:controller.signal,cache:"no-store"});
    const body = r.status===204 ? {} : await r.json();
    if (!r.ok) throw new Error(body.error || "推理服务异常");
    return body;
  } catch (err) {
    if (controller.signal.aborted) throw new Error("推理服务响应超时，请核对终端连接。");
    throw err;
  } finally { clearTimeout(timeout); }
}
function schedule(id, reset=false) {
  if (running && id===generation) {
    timer=setTimeout(()=>sample(id,reset),Math.max(8,last+STEP-performance.now()));
  }
}
async function sample(id, reset) {
  if (id!==generation || !running) return;
  if (busy || performance.now()-last<STEP) return schedule(id,reset);
  if (reset) {
    busy=true;
    try { await query("/api/reset",{method:"POST"}); }
    catch (e) { if(id===generation) stop(e.message,true); return; }
    finally { busy=false; }
    if (id!==generation) return;
  }
  const now = performance.now();
  if (source==="camera" && (alreadySent===frameNo || now-freshAt>STEP)) {
    if (now-freshAt>500) {
      pause(); status("视频暂时中断，已暂停预测。等新画面恢复后再开始。",true); return;
    }
    return schedule(id);
  }
  if (source==="demo") renderDemo(now);
  const bytes = cut();
  alreadySent=frameNo; last=now; busy=true;
  const args = new URLSearchParams({seq:seq++,ms:Math.round(now),source});
  try {
    const d=await query("/api/frame?"+args,{method:"POST",headers:{"Content-Type":"application/octet-stream"},body:bytes});
    if (id!==generation) return;
    trail.push(d.current); if (trail.length>16) trail.shift();
    stats(d); drawCrop(d); status(d.status);
  } catch (e) { if (id===generation) stop(e.message,true); }
  finally { busy=false; schedule(id); }
}
function start() {
  if (!source || !frameNo || drag) return;
  running=true; seq=0; trail=[]; controls(); stats();
  status("正在采集连续图像…");
  schedule(++generation,true);
}
function renderDemo(now) {
  const t=(now-opened)/STEP;
  const reflect=q => 3+Math.min((q-3)%116,116-(q-3)%116);
  raw.fillStyle="#1a3540"; raw.fillRect(0,0,W,H);
  raw.fillStyle="black"; raw.fillRect(240,60,480,480);
  raw.fillStyle="white"; raw.beginPath();
  raw.arc(240+7.5*reflect(19+6.6*t),60+7.5*reflect(21+4.2*t),22.5,0,2*Math.PI);
  raw.fill(); frameNo++; paint();
}
function demo() {
  stop(""); source="demo"; bounds={x:0,y:0,w:W,h:H}; center();
  opened=performance.now(); renderDemo(opened); start();
  function next(t) {
    if(source!=="demo") return;
    if (t-opened>60000) {stop("合成自测已结束，可重新开始。");return;}
    renderDemo(t); demoLoop=requestAnimationFrame(next);
  }
  demoLoop=requestAnimationFrame(next);
}
function cameraFrame() {
  if(!video.videoWidth || !video.videoHeight || video.readyState<2) return;
  const swap = rotation%180!==0;
  const w0=video.videoWidth, h0=video.videoHeight;
  const scale=Math.min(W/(swap?h0:w0),H/(swap?w0:h0));
  const w=(swap?h0:w0)*scale, h=(swap?w0:h0)*scale;
  raw.fillStyle="#0b1f28"; raw.fillRect(0,0,W,H);
  raw.save(); raw.translate(W/2,H/2); raw.rotate(rotation*Math.PI/180);
  raw.scale(scale,scale); raw.drawImage(video,-w0/2,-h0/2); raw.restore();
  const resized=!frameNo || w!==bounds.w || h!==bounds.h;
  bounds={x:(W-w)/2,y:(H-h)/2,w,h};
  frameNo++; freshAt=performance.now();
  if (resized) {center(); pause();}
  else paint();
}
function rotate(degrees) {
  if(rotation===degrees) return;
  rotation=degrees; drag=null;
  if (frameNo) {
    frameNo=0; pause(); controls();
    el("idleLabel").textContent="正在校正画面方向…";
  }
}
function camera() {
  stop("");
  if (!video.requestVideoFrameCallback) return stop("浏览器无法确认新视频帧，请使用新版 Chrome。",true);
  source="camera"; const sid=cameraSession;
  el("idleLabel").textContent="正在连接机器鸭视频…"; controls();
  status("尚未收到视频帧，请确认 Mac 和机器鸭在同一局域网。");
  opened=performance.now(); freshAt=opened; alreadySent=-1;
  try {
    streamClose=receiveCamera(backendInfo.camera_origin,video,
      angle=>{ if (sid===cameraSession && !manual) rotate(angle); },
      msg=>{ if(sid===cameraSession) stop(msg,true); });
    let lastVideoTime=-1;
    function next(_,metadata) {
      if (sid!==cameraSession) return;
      if (metadata.mediaTime!==lastVideoTime) {
        cameraFrame();
        lastVideoTime=metadata.mediaTime;
      }
      requestId=video.requestVideoFrameCallback(next);
    }
    requestId=video.requestVideoFrameCallback(next);
    watchdog=setInterval(()=>{
      if (sid!==cameraSession) return;
      const wait=performance.now()-freshAt;
      if (!frameNo && wait>12000) stop("12 秒未收到相机首帧。请在 Studio 检查相机，再重新连接。",true);
      else if (frameNo && wait>3000) stop("已超过 3 秒没有新视频帧，连接已停止。",true);
    },500);
  } catch(e) { stop(e.message,true); }
}

function pointer(e) {
  const b=view.getBoundingClientRect();
  return [clamp((e.clientX-b.left)*W/b.width,bounds.x,bounds.x+bounds.w),
          clamp((e.clientY-b.top)*H/b.height,bounds.y,bounds.y+bounds.h)];
}
view.onpointerdown=e=>{
  if(!frameNo || !e.isPrimary || e.button!==0) return;
  pause(); view.setPointerCapture(e.pointerId); drag=pointer(e);
};
view.onpointermove=e=>{
  if(!drag || !e.isPrimary) return;
  const [x,y]=pointer(e),[a,b]=drag;
  const s=Math.max(Math.abs(x-a),Math.abs(y-b));
  if (s>=8) {fit(a+Math.sign(x-a)*s/2,b+Math.sign(y-b)*s/2,s); paint();}
};
view.onpointerup=e=>{
  if(!drag || !e.isPrimary) return;
  const [x,y]=pointer(e);
  if (Math.hypot(x-drag[0],y-drag[1])<8) fit(x,y,box.side);
  drag=null; paint();
};
view.onlostpointercapture=view.onpointercancel=()=>{drag=null;};
view.onkeydown=e=>{
  const step=e.shiftKey?10:2;
  if (!frameNo || !["ArrowLeft","ArrowRight","ArrowDown","ArrowUp","=","+","-"].includes(e.key)) return;
  e.preventDefault(); pause();
  const dx=(e.key==="ArrowRight")-(e.key==="ArrowLeft"), dy=(e.key==="ArrowDown")-(e.key==="ArrowUp");
  const ds=dx||dy?0:e.key==="-"?-1:1;
  fit(box.x+box.side/2+dx*step,box.y+box.side/2+dy*step,box.side+ds*step); paint();
};
el("rotate").onclick=()=>{manual=true; rotate((rotation+90)%360);};
el("center").onclick=()=>{pause(); center(); paint();};
el("predict").onclick=()=>running?pause():start();
el("camera").onclick=camera;
el("demo").onclick=demo;
el("stop").onclick=()=>stop("已停止视频和预测。");
el("export").onclick=()=>{
  if (!summary) return;
  const link=document.createElement("a");
  const file=new Blob([JSON.stringify(summary,null,2)+"\n"],{type:"application/json"});
  link.href=URL.createObjectURL(file);
  link.download="tiny-jepa-"+summary.source+"-"+Date.now()+".json";
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),30000);
};
document.addEventListener("visibilitychange",()=>{if (document.hidden && source) stop("页面转入后台，已停止视频和预测。");});
window.addEventListener("pagehide",()=>stop("已停止视频和预测。"));
drawCrop();
query("/api/live").then(info=>{
  backendInfo=info;
  ready=info.ready;
  el("backend").textContent="推理设备 · "+info.backend;
  el("backend").classList.toggle("on",ready);
  controls();
  if(info.camera_error) status(info.camera_error+" 仍可使用合成自测。",true);
  if(!ready) status("推理服务尚未就绪，请检查启动终端后刷新。",true);
}).catch(e=>{el("backend").textContent="推理环境未连接";status(e.message,true);});
