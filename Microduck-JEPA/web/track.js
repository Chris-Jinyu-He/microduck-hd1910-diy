import { receiveCamera } from "./camera.js";
import { trialVideo } from "./trial-video.js";

const el=id=>document.getElementById(id);
const text=(id,s)=>{ el(id).textContent=s; };
const view=el("view"), ctx=view.getContext("2d");
const videoLog=trialVideo(view,el("saveVideo"),el("videoStatus"));
const video=document.createElement("video");
video.muted=true; video.playsInline=true;
function surface(size){
  const canvas=document.createElement("canvas");
  canvas.width=canvas.height=size;
  return canvas.getContext("2d",{willReadFrequently:true});
}
const raw=surface(640), small=surface(128);
const full=surface(640);
let zoom=100, left=0, topEdge=0, choose=false;
function normal(){
  zoom=100;left=topEdge=0;choose=false;
}
let cameraOrigin=null, ready=false, active=false, tracking=false, rotation=270;
let closeVideo=null, callback, watchdog, session=0, generation=0, pending=false;
let opened=0, fresh=0, media=-1, sent=-Infinity, lastMs=-1, seq=0, mark=null;
let serial=Promise.resolve();
let selection=null, peak=0;

function controls(){
  el("camera").disabled=!ready || !cameraOrigin || active;
  el("stop").disabled=!active;
  el("rotate").disabled=el("clear").disabled=!active || !fresh;
  el("zoom").disabled=!active || !fresh;
  text("zoom","倍率 "+zoom/100+"×");
  el("idle").hidden=Boolean(fresh);
  view.classList.toggle("enabled",Boolean(fresh));
  text("angle",rotation+"°");
}
function status(message,warn=false){
  text("status",message);el("status").classList.toggle("alert",warn);
}
function data(d={}){
  const p=d.detection;
  const fmt=(x,y)=>x.toFixed(1)+", "+y.toFixed(1);
  text("center",p?fmt(p.x,p.y):"—");
  text("future",p && d.pred?fmt(2*d.pred[0],2*d.pred[1]):"—");
  text("diameter",p?(2*p.radius).toFixed(1)+" px":"—");
  text("direction",p?d.direction:"—");
  text("hits",d.received_frames?d.hits+" / "+d.received_frames:"—");
  text("cost",Number.isFinite(d.processing_ms)?d.processing_ms.toFixed(1)+" ms":"—");
  const dx=d.frame_xy?d.frame_xy[0]-64:0;
  const ended=d.preview_status?.startsWith("预览结束");
  const stopped=d.preview_status?.startsWith("已停止");
  text("cue",ended?(d.cue||"等待目标"):stopped?"重新点选":d.preview_status||d.cue||"等待目标");
  const a=d.preview_yaw_deg, ok=Number.isFinite(a);
  if(ok && Math.abs(a)>Math.abs(peak))peak=a;
  const peakText=(peak>0?"左 ":peak<0?"右 ":"")+Math.abs(peak).toFixed(2)+"°";
  text("yawState",ended?"预览结束 · 峰值 "+peakText:stopped?d.preview_status:"3 秒偏航预览");
  text("yawValue",ok?(a>0?"左 ":a<0?"右 ":"")+Math.abs(a).toFixed(2)+"°":"—");
  el("yawMark").style.left=(ok?50-50*a/1.9:50)+"%";
  text("side",!p?"—":Math.abs(dx)<2?"居中":dx<0?"左侧":"右侧");
  text("delta",p?"Δx "+(dx>0?"+":"")+dx.toFixed(1)+" px":"—");
}
function paint(){
  ctx.drawImage(raw.canvas,0,0);
  ctx.save();ctx.scale(5,5);ctx.lineWidth=.25;
  ctx.strokeStyle="#ffffffae";ctx.setLineDash([1,1]);
  const mid=choose?64:(64-left)*zoom/100;
  ctx.beginPath();ctx.moveTo(mid,0);ctx.lineTo(mid,128);ctx.stroke();
  ctx.setLineDash([]);ctx.shadowColor="#112831";ctx.shadowBlur=4;
  function circle(x,y,r,color,solid=false){
    ctx.beginPath();ctx.arc(x,y,r,0,2*Math.PI);ctx.strokeStyle=ctx.fillStyle=color;
    ctx.lineWidth=.63;solid?ctx.fill():ctx.stroke();
  }
  circle(mid,choose?64:(64-topEdge)*zoom/100,1.8,"#ffffff");
  if(mark?.detection){
    const p=mark.detection;
    circle(p.x,p.y,p.radius+.9,"#ffae37");
    circle(p.x,p.y,1.1,"#ffa443",true);
    if(mark.pred)circle(2*mark.pred[0],2*mark.pred[1],3.5,"#5bffce");
  }
  ctx.restore();
}
function pixels(){
  small.drawImage(raw.canvas,0,0,128,128);
  const rgba=small.getImageData(0,0,128,128).data;
  const rgb=new Uint8Array(128*128*3);
  for(let i=0,j=0;i<rgba.length;i+=4){
    rgb[j++]=rgba[i];rgb[j++]=rgba[i+1];rgb[j++]=rgba[i+2];
  }
  return rgb;
}
async function query(path,options={}){
  const ctrl=new AbortController(), deadline=setTimeout(()=>ctrl.abort(),4400);
  try{
    const r=await fetch(path,{...options,cache:"no-store",signal:ctrl.signal});
    const body=await r.json();
    if(!r.ok || typeof body.error==="string")throw Error(body.error||"推理服务异常");
    return body;
  }finally{clearTimeout(deadline)}
}
// Serialize resets behind in-flight frames, and drop any queued obsolete selection.
function clear(){
  cancelOwned();
  generation++;selection=null;mark=null;tracking=pending=false;seq=0;sent=-Infinity;peak=0;
  syncButtons();
  data();if(fresh)paint();
  text("stage","仅预览");status("请点击画面中的球心开始跟踪。");
  if(!robot.running || owned)
    serial=serial.then(()=>query("/api/reset",{method:"POST",keepalive:true})).catch(()=>{});
}
function stop(message="已停止视频和跟踪。"){
  if(!active)return;
  active=false;session++;clearInterval(watchdog);
  if(callback!=null)video.cancelVideoFrameCallback(callback);
  callback=null;closeVideo?.();closeVideo=null;
  fresh=0;clear();controls();
  full.clearRect(0,0,640,640);raw.clearRect(0,0,640,640);ctx.clearRect(0,0,640,640);small.clearRect(0,0,128,128);
  text("idleText","将白球放在深色背景前");text("stage","已停止");status(message);
}
function sample(seed){
  if(!active || !tracking || pending || !fresh || document.hidden)return;
  const id=generation, captured=fresh;
  const ms=Math.max(lastMs+1,Math.round(captured));
  lastMs=ms;sent=captured;pending=true;
  // Unix time at browser frame delivery. Keep the worker's monotonic ms unchanged.
  const captured_ms=Math.round(performance.timeOrigin+captured);
  const params=new URLSearchParams({source:"camera",seq:seq++,ms,rotation,zoom,left,top:topEdge,
                                    captured_ms,selection});
  if(seed){params.set("x",seed[0]);params.set("y",seed[1])}
  const body=pixels();
  serial=serial.then(async()=>{
    if(id!==generation)return;
    if(performance.now()-captured>450)throw Error("帧已过期");
    const r=await query("/api/frame?"+params,{method:"POST",body,headers:{"Content-Type":"application/octet-stream"}});
    if(id!==generation)return;
    if(performance.now()-captured>=400)throw Error("画面过期");
    pending=false;mark=r;data(r);paint();
    tracking=Boolean(r.locked);
    if(!tracking || !r.detection || r.missed || r.losses)cancelOwned();
    syncButtons();
    text("stage",r.detection?"追踪中 · 点击可重选":tracking?"暂时丢失 · "+r.missed+" / 5":"等待点选");
    status(r.detection?r.status:r.locked?"暂未看到目标，等待重新捕获。":r.status,!r.detection);
  }).catch(()=>{if(id===generation)stop("推理异常或画面延迟过大，已停止。请检查主板连接。")});
}
function draw(){
  const w=video.videoWidth,h=video.videoHeight,s=Math.min(w,h);
  full.save();full.translate(320,320);full.rotate(rotation*Math.PI/180);
  full.drawImage(video,(w-s)/2,(h-s)/2,s,s,-320,-320,640,640);full.restore();
  raw.fillStyle="#000";raw.fillRect(0,0,640,640);
  if(choose)raw.drawImage(full.canvas,0,0);
  else raw.drawImage(full.canvas,-left*zoom/20,-topEdge*zoom/20,6.4*zoom,6.4*zoom);
  paint();
}
function connect(){
  if(!ready || active || document.hidden)return;
  if(!video.requestVideoFrameCallback)return status("当前浏览器不支持逐帧取景，请使用新版 Chrome。",true);
  normal();active=true;rotation=270;opened=performance.now();media=-1;fresh=0;
  const id=++session;controls();text("idleText","正在连接机器鸭相机…");
  text("stage","连接中");status("等待相机首帧。");
  try{
    // The installation uses 270° rather than the camera metadata's 90°.
    closeVideo=receiveCamera(cameraOrigin,video,()=>{},msg=>{if(id===session)stop(msg.split("，可先")[0])});
    function next(now,meta){
      if(id!==session)return;
      if(meta.mediaTime!==media && video.readyState>=2 && video.videoWidth && video.videoHeight){
        const first=!fresh;
        media=meta.mediaTime;fresh=performance.now();
        if(first){controls();text("stage","仅预览");status("请点击画面中的球心开始跟踪。")}
        draw();
        if(tracking && fresh-sent>=195)sample();
      }
      callback=video.requestVideoFrameCallback(next);
    }
    callback=video.requestVideoFrameCallback(next);
    watchdog=setInterval(()=>{
      if(id!==session)return;
      const now=performance.now();
      if(!el("continuous").checked && now-opened>=180000)return stop("已满 3 分钟，视频和跟踪已停止。");
      if(!fresh && now-opened>12000)return stop("未收到首帧，请检查相机连接。");
      if(fresh && now-fresh>1200)return stop("视频中断，已停止跟踪。");
      if(tracking && (now-fresh>400 || now-sent>500)){
        mark=null;cancelOwned();syncButtons();data();paint();status("画面延迟，已清除预览。",true);
      }
    },150);
  }catch{stop("相机连接失败。")}
}
view.onclick=e=>{
  if(!active || !fresh || performance.now()-fresh>250)return;
  const b=view.getBoundingClientRect();
  const index=x=>Math.max(0,Math.min(127,Math.floor(x*128)));
  const point=[index((e.clientX-b.left)/b.width),index((e.clientY-b.top)/b.height)];
  if(choose){
    const size=12800/zoom;
    const edge=v=>Math.max(0,Math.min(128-size,v-size/2));
    left=edge(point[0]);topEdge=edge(point[1]);choose=false;draw();
    text("stage","已放大");status("点放大后的球心开始跟踪。");return;
  }
  clear();
  if(!window.crypto?.randomUUID)return status("浏览器不支持点选标识，请换用新版 Chrome。",true);
  selection=window.crypto.randomUUID();tracking=true;text("stage","正在点选");status("正在检测选中的小球…");
  sample(point);
};
el("clear").onclick=()=>{clear();normal();controls();draw()};
el("zoom").onclick=()=>{
  clear();zoom=zoom===400?50:zoom*2;
  choose=zoom>100;left=topEdge=zoom===50?-64:0;controls();draw();
  if(choose){text("stage","点选放大区域");status("点击目标附近放大，再点球心。")}
};
el("rotate").onclick=()=>{
  clear();normal();rotation=(rotation+90)%360;controls();draw();
};
el("camera").onclick=connect;
el("stop").onclick=()=>stop();
document.addEventListener("visibilitychange",()=>{if(document.hidden)stop("页面转入后台，已停止视频和跟踪。")});
window.addEventListener("pagehide",()=>stop());

// Only a deliberate local click may start one trial. Video, polling and
// reconnecting never grant permission. A lost response is not retried.
let robot={}, robotAt=-Infinity, token="", revision=0, notice="", spent=null;
let joining=false, starting=false, stopping=false, owned=false, stopRequested=false;
function cameraLocked(){
  return !document.hidden && active && fresh && tracking && selection && !choose &&
    performance.now()-fresh<300 && performance.now()-sent<400 &&
    mark?.locked && mark.detection && mark.pred && !mark.missed && !mark.losses &&
    rotation===270 && zoom===100 && robot.selection===selection;
}
function syncButtons(){
  if(el("macPanel").hidden)return;
  const current=token && performance.now()-robotAt<1200;
  const busy=robot.running || starting || stopping || owned;
  el("connectRobot").disabled=!current || busy || joining || robot.connecting || robot.connected;
  el("startFollow").disabled=!(current && !busy && !joining && !robot.connecting &&
    robot.connected && robot.ready===true && !robot.fault && robot.mode==="Walk" &&
    cameraLocked() && spent!==selection && !el("saveVideo").disabled);
  // A stale status never disables cancellation of a potentially active command.
  el("stopFollow").disabled=!token || !busy || stopping;
}
function showConsole(info){
  const online=info.connected===true;
  const ended=info.log && !info.running && ["已结束","已停止","已中止"].includes(info.phase);
  const format=(n,digits,unit)=>online && Number.isFinite(n)?n.toFixed(digits)+unit:"—";
  el("macPanel").classList.toggle("online",online);
  el("macPanel").classList.toggle("running",info.running===true);
  text("linkState",info.connecting || joining?"SSH 连接中":online?"SSH 已连接":ended?"本轮读取已结束":"未收到遥测");
  text("robotMode",online?info.mode||"模式未知":"模式未知");
  text("consolePhase",stopping?"请求停止":starting?"正在提交":info.phase||"状态未知");
  el("consolePhase").classList.toggle("warn",!online || info.fault || info.phase==="已中止");
  text("robotVolts",format(info.volts,2," V"));
  text("yawVolts",format(info.yaw_volts,1," V"));
  for(const [id,v] of [["robotVolts",info.volts],["yawVolts",info.yaw_volts]])
    el(id).classList.toggle("warn",online && Number.isFinite(v) && (v<6.5 || v>8.4));
  text("robotTemp",format(info.max_c,1," °C"));
  text("robotHz",format(info.hz,1," Hz"));
  text("robotErrors",format(info.failed_reads,0,""));
  el("robotErrors").classList.toggle("warn",online && info.failed_reads>0);
  text("robotHead",format(info.head_deg,2,"°"));
  text("robotMeasured",format(info.measured_deg,2,"°"));
  text("trialCounts",info.log || info.running?
    "采样 "+(info.samples??0)+" · 回执 "+(info.replies??0)+" · 指令峰值 "+(info.peak_deg??0).toFixed(2)+"°":
    "单次跟随 · 自动记录");
  text("trialLog",info.log?"本机记录 · "+info.log:"跟随数据自动保存在本机");
  let hint="";
  if(!info.running && !starting && !stopping){
    if(info.fault)hint=info.reason;
    else if(ended)hint="再次跟随前请点击「连接机器鸭」，重新点选白圆。";
    else if(!online && !info.connecting && !joining)
      hint="若尚未登录，请双击「连接机器鸭.command」，保留窗口后再连接。";
    else if(!info.ready)hint=info.reason;
    else if(selection && spent===selection)hint="本轮已结束，请重新点选白圆。";
    else if(!cameraLocked())hint="请连接相机，在 270°、1× 画面点选偏离中线的完整白圆。";
    else hint="已就绪。点击「一键跟随」将执行一次真机测试。";
  }
  const message=[...new Set([notice,info.message,hint].filter(Boolean))].join("　");
  if(el("linkMessage").textContent!==message)text("linkMessage",message);
  el("linkMessage").classList.toggle("warn",Boolean(notice || info.fault));
  syncButtons();
}
async function command(action,body={}){
  const ctrl=new AbortController(), timer=setTimeout(()=>ctrl.abort(),2500);
  try{
    const r=await fetch("/api/control/"+action,{
      method:"POST",mode:"same-origin",redirect:"error",cache:"no-store",
      headers:{"Content-Type":"application/json","X-Microduck-Token":token},
      body:JSON.stringify(body),signal:ctrl.signal,keepalive:action==="stop"
    });
    const result=await r.json();
    if(!r.ok || result.error)throw Object.assign(Error(result.error || "请求被拒绝"),
      {rejected:r.status<500,log:result.log});
    return result;
  }finally{clearTimeout(timer)}
}
function accept(info){
  // POST replies may omit the selection. Only GET can enable another start.
  robot=info;
  if(info.token)token=info.token;
  robotAt=performance.now();
  if(owned && !starting && info.running===false){
    owned=false;videoLog.end();
  }
  showConsole(info);
}
el("connectRobot").onclick=async e=>{
  if(!e.isTrusted || e.currentTarget.disabled || document.hidden)return;
  joining=true;notice="";revision++;showConsole(robot);
  try{accept(await command("connect"))}
  catch(err){notice=err.rejected?err.message:"连接请求未确认，请检查 SSH 窗口。"}
  finally{joining=false;revision++;showConsole(robot)}
};
el("startFollow").onclick=async e=>{
  syncButtons();
  if(!e.isTrusted || e.currentTarget.disabled || document.hidden)return;
  const record_video=el("saveVideo").checked;
  if(!videoLog.begin())return;
  starting=owned=true;stopRequested=false;spent=selection;notice="";revision++;showConsole(robot);
  try{
    const result=await command("start",{selection:spent,confirmed:true,record_video});
    videoLog.bind(result.log);
    starting=false;accept(result);
  }catch(err){
    if(err.log)videoLog.bind(err.log);
    if(err.rejected){owned=false;notice=err.message}
    else{
      notice="启动回执丢失，已请求停止。请现场确认头部和机身。";
      cancelOwned();
    }
    videoLog.end();
  }finally{starting=false;revision++;showConsole(robot)}
};
async function requestStop(){
  if(stopping || !token)return;
  stopRequested=stopping=true;revision++;showConsole(robot);
  try{
    const pendingStop=command("stop");
    videoLog.end();
    accept(await pendingStop);
  }catch{
    notice="未确认停止或回中，请现场接管。";
    if(owned)stop("停止回执缺失，已断开相机并停止发送画面。");
  }finally{stopping=false;revision++;showConsole(robot)}
}
function cancelOwned(){
  if(owned && !stopRequested)requestStop();
}
el("stopFollow").onclick=e=>{if(e.isTrusted)requestStop()};
document.addEventListener("keydown",e=>{
  if(e.key==="Escape" && e.isTrusted && owned)requestStop();
});

async function watchConsole(){
  if(document.hidden || joining || starting || stopping){
    setTimeout(watchConsole,250);return;
  }
  const rev=revision, ctrl=new AbortController();
  const timeout=setTimeout(()=>ctrl.abort(),1000);
  try{
    const r=await fetch("/api/console",{cache:"no-store",mode:"same-origin",
                                        redirect:"error",signal:ctrl.signal});
    if(!r.ok)throw Error("status");
    const info=await r.json();
    if(rev===revision)accept(info);
  }catch{
    if(rev===revision){
      robotAt=-Infinity;
      cancelOwned();
      showConsole({message:"无法读取本机控制台，真机状态未知。请检查 Mac 终端。"});
    }
  }finally{
    clearTimeout(timeout);
    setTimeout(watchConsole,owned || robot.running?200:450);
  }
}
query("/api/live").then(r=>{
  cameraOrigin=r.camera_origin;
  if(r.camera_error)status(r.camera_error,true);
  ready=r.ready;controls();text("backend",r.backend);
  el("backend").classList.toggle("on",ready);
  if(r.mac_console===true){
    text("viewIntro","点选白圆只做预览，点击「一键跟随」才会控制真机。");
    text("stop","停止视频");
    el("macPanel").hidden=false;
    watchConsole();
  }
  if(!ready)status("推理进程未就绪，请检查终端。",true);
}).catch(()=>{text("backend","推理服务未连接");status("请检查启动终端。",true)});
