"use strict";
const $=id=>document.getElementById(id);
const run=JSON.parse($("run").textContent), images=JSON.parse($("images").textContent);
$("images").remove(); $("run").remove();
const det=run.detection, perf=run.timing, scores=run.scores;
const num=(v,d=2)=>Number.isFinite(v)?v.toFixed(d):"—";
const pt=p=>p?p.map(x=>num(x,1)).join(", "):"—";
const text=(el,value)=>{$(el).textContent=value;};
const tags={bounce:"触边反弹",straight:"匀速直线",occluded:"短暂遮挡",long_loss:"长时丢失",stationary:"静止"};
const angles={"向右":0,"右下":45,"向下":90,"左下":135,"向左":180,"左上":225,"向上":270,"右上":315};
const choices=Object.keys(tags).map(k=>[k,run.traces.map((t,i)=>t.kind===k?i:-1).filter(i=>i>=0)]).filter(a=>a[1].length);
let kind,clips,clip=0,rows,index=0,rate=1,timer=0,bitmaps=[],renderID=0;
const canvas=$("field"),c=canvas.getContext("2d");
function summaries(){
  text("device",run.backend==="local"?"本机计算 · 离线回放":"机器鸭 · 主板回放");
  text("scope",run.clips+" 段 / "+run.frames+" 帧");
  for(const [id,items] of [
    ["metrics", [["可跟踪帧命中",det.true_positives+" / "+det.eligible_visible_frames],["方向正确率",num(run.direction.accuracy*100,1)+"%"],["单帧耗时 P95",num(perf.processing.p95_ms)+" ms"]]],
    ["safety", [["短遮挡后立即找回",det.immediate_reacquisitions+" / "+det.short_gaps+" 次"],["遮挡时误检",det.hidden_false_positives+" / "+det.hidden_frames+" 帧"],["解除后自动锁定",det.locked_out_detections+" / "+det.locked_out_visible_frames+" 帧"],["沿用失效预测",det.stale_predictions+" 次"]]]
  ]){
    for(const [title,value] of items){
      const box=document.createElement("div"),val=document.createElement(id==="metrics"?"output":"b");
      val.textContent=value;box.append(title,val);$(id).append(box);
    }
  }
  const keys=[["all","总体"],["straight","直线"],["bounce","反弹"],["stationary","静止"]];
  const max=Math.max(.001,...keys.flatMap(([k])=>[scores[k].mean_error_px,scores[k].linear_mean_error_px]));
  for(const [k,label] of keys){
    const row=document.createElement("div"),labelEl=document.createElement("span");
    row.className="bars";labelEl.textContent=label;row.title=scores[k].n+" 次有效配对";row.append(labelEl);
    for(const score of [scores[k].mean_error_px,scores[k].linear_mean_error_px]){
      const bar=document.createElement("i"),fill=document.createElement("b"),val=document.createElement("output");
      fill.style.width=(100*score/max)+"%";bar.append(fill);val.textContent=num(score);row.append(bar,val);
    }
    $("chart").append(row);
  }
  const a=scores.all;
  const gain=a.linear_mean_error_px>0?(1-a.mean_error_px/a.linear_mean_error_px)*100:null;
  text("finding",a.n+" 次有效配对，"+(gain===null?"基线误差为零。":"模型平均误差较匀速外推"+(gain>=0?"低 ":"高 ")+num(Math.abs(gain),1)+"%。")+
    (scores.stationary.linear_mean_error_px<scores.stationary.mean_error_px?"静止时匀速外推更准。":""));
  text("details","命中容差 "+det.tolerance_px+" px，方向判断 "+run.direction.correct+" / "+run.direction.n+"。处理时间含检测、预测和在线评分，不含绘制、图像编码及网络。"+run.hardware+" · "+run.os+" · Python "+run.python+" · ORT "+run.onnxruntime+" · CPU × "+run.threads+" · 种子 "+run.seed+" · "+run.created);
  text("model","ONNX SHA-256　"+run.model_sha256);
}
function path(points,color,width=0.35,dash=[]){
  if(points.length<2)return;
  c.beginPath(); c.setLineDash(dash);c.strokeStyle=color;c.lineWidth=width;
  c.moveTo(...points[0]);for(const p of points.slice(1))c.lineTo(...p);
  c.stroke();c.setLineDash([]);
}
function ring(p,r,color,width){
  c.beginPath();c.arc(p[0],p[1],r,0,2*Math.PI);c.strokeStyle=color;c.lineWidth=width;c.stroke();
}
function paint(img,row,truth,trail){
  c.save();c.scale(12,12);c.drawImage(img,0,0,64,64);
  c.lineCap="round";c.lineJoin="round";
  c.shadowColor="#102330bb";c.shadowBlur=4;
  if(row.current){
    path(trail,"#ffcd61",.37);
    for(const [x,y] of trail){c.fillStyle="#ffc659";c.beginPath();c.arc(x,y,.46,0,Math.PI*2);c.fill()}
    const [x,y]=row.current;
    ring([x,y],(row.detection?.radius||6)/2+.7,"#ffcf61",.32);
    c.fillStyle="#ffc659";c.beginPath();c.arc(x,y,.77,0,Math.PI*2);c.fill();
    if(row.pred){
      path([[x,y],row.pred],"#8affd4",.35,[.8,.74]);
      ring(row.pred,2.24,"#69ffd0",.56);
    }
    if(row.linear){
      const [u,v]=row.linear.map(x=>Math.max(.25,Math.min(63.75,x)));
      for(const j of [-1,1])path([[u-1.22,v-j*1.22],[u+1.22,v+j*1.22]],"#d9bcff",.56);
    }
  }
  if(truth){
    const [x,y]=truth;
    c.fillStyle="white";c.beginPath();c.moveTo(x,y-1.1);c.lineTo(x+1.1,y);c.lineTo(x,y+1.1);c.lineTo(x-1.1,y);c.closePath();c.fill();
  }
  c.restore();
}
function show(i){
  index=Math.max(0,Math.min(i,rows.length-1));$("frame").value=index;
  const row=rows[index],future=rows[index+2];
  const target=(future?.truth_error_px!=null && row.pred)?future.truth:null;
  const trail=[];
  for(let j=index;j>=0 && j>index-9 && rows[j].current;j--)trail.unshift(rows[j].current);
  const id=++renderID,img=bitmaps[index];
  const draw=()=>{if(renderID===id)paint(img,row,target,trail)};
  if(img.complete && img.naturalWidth)draw();else img.onload=draw;
  text("frameNum",String(i+1).padStart(2,"0")+" / "+rows.length);
  const retired=!row.current&&row.visible&&kind==="long_loss";
  text("heading",retired?"等待点选":row.direction);
  text("velocity",row.speed==null?"—":num(row.speed,1)+" px/s");
  const a=angles[row.direction];
  $("arrow").style.display=a==null?"none":"";
  $("arrow").setAttribute("transform","rotate("+(a??0)+" 22 22)");
  text("state",!row.visible?"目标被遮挡":retired?"已解除跟踪":row.status);
  $("state").classList.toggle("warn",!row.current);
  text("current",pt(row.current));text("pred",pt(row.pred));text("truth",pt(target));
  let note="跟踪只使用当前和过去的 RGB 画面。";
  if(retired)note="小球已重现。连续丢失 5 帧后，需要重新指定目标。";
  else if(!row.visible)note="小球消失，跟踪器停止预测，避免把旁边的干扰物当成目标。";
  else if(!row.current)note="暂未识别目标，当前帧不参与预测。";
  else if(!row.pred)note=index===0?"首帧模拟点选球心。后续帧由检测器自动定位。":"还在收集连续观测，满三帧开始预测。";
  else if(target)note="本次预测误差　模型 "+num(future.truth_error_px)+" px　/　匀速 "+num(future.truth_linear_error_px)+" px";
  else if(!future)note="本段剩余画面不足 400 毫秒，预测未计分。";
  else note="接下来的两帧有中断，本次预测未计分。";
  text("note",note);
}
function playback(on){
  clearInterval(timer);timer=0;
  if(on){
    if(index===rows.length-1)show(0);
    timer=setInterval(()=>{show(index+1);if(index===rows.length-1)playback(false)},run.step_ms/rate);
  }
  $("play").setAttribute("aria-label",on?"暂停":"播放");
  $("play").innerHTML='<svg width="19" height="19" viewBox="0 0 20 20" fill="currentColor">'+(on?'<path d="M4 3h4v14H4zm8 0h4v14h-4z"/>':'<path d="M5 2l13 8-13 8z"/>')+'</svg>';
}
function select(k,n=0){
  playback(false);kind=k;clips=choices.find(pair=>pair[0]===k)[1];clip=n;
  for(const button of $("scenes").children)button.setAttribute("aria-pressed",String(button.dataset.kind===k));
  const ix=clips[n];rows=run.traces[ix].frames;
  bitmaps=images[ix].map(uri=>{const img=new Image();img.src=uri;return img});
  $("frame").max=rows.length-1;
  text("next",clips.length>1?"轨迹 "+(n+1)+" / "+clips.length+"　换一条 ↻":"单条轨迹");
  $("next").disabled=clips.length===1;
  show(({bounce:6,straight:4,occluded:9,long_loss:13,stationary:4})[k]);
}
for(const [k] of choices){
  const button=document.createElement("button");button.textContent=tags[k];button.dataset.kind=k;
  button.onclick=()=>select(k);$("scenes").append(button);
}
$("play").onclick=()=>playback(!timer);
$("frame").oninput=()=>{playback(false);show(Number($("frame").value))};
$("speed").onclick=()=>{rate=rate===1?.5:rate===.5?2:1;text("speed",rate+"×");if(timer)playback(true)};
$("next").onclick=()=>select(kind,(clip+1)%clips.length);
$("save").onclick=()=>{
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([JSON.stringify(run,null,2)],{type:"application/json"}));
  a.download="microduck-ball-"+run.backend+".json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),15000)
};
document.addEventListener("keydown",e=>{
  if(e.altKey||e.ctrlKey||e.metaKey||e.target.tagName==="SUMMARY")return;
  if(e.code==="Space" && e.target.tagName!=="BUTTON"){e.preventDefault();playback(!timer)}
  if(e.key==="ArrowLeft"||e.key==="ArrowRight"){e.preventDefault();playback(false);show(Math.max(0,Math.min(rows.length-1,index+(e.key==="ArrowRight"?1:-1))))}
});
document.addEventListener("visibilitychange",()=>{if(document.hidden)playback(false)});
summaries();select("bounce");

