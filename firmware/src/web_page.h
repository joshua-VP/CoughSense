// The device's web page (served at https://192.168.4.1). Self-contained: the phone has
// no internet on the ESP32 hotspot, so no external fonts, scripts or images.
#pragma once

static const char kWebPage[] = R"HTML(<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CoughSense device</title>
<style>
:root{--bg:#DCEFFC;--card:#fff;--line:#C9DFF0;--inset:#EEF6FD;--ink:#0B2540;--muted:#4A6380;--accent:#0B6FC4;--warn:#C2410C}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1100px;margin:0 auto;padding:16px}
header{display:flex;align-items:center;gap:12px;margin:4px 0 14px}
header h1{font-size:22px;margin:0;font-weight:600}
header p{margin:0;color:var(--muted);font-size:13px}
.pills{display:flex;gap:6px;flex-wrap:wrap;margin-left:auto}
.pill{background:#fff;border:1px solid var(--line);border-radius:99px;padding:2px 10px;font-size:12px;color:var(--muted)}
.grid{display:grid;grid-template-columns:340px 1fr;gap:16px;align-items:start}
.two{display:grid;grid-template-columns:1fr 1fr;gap:16px}
@media(max-width:860px){.grid{grid-template-columns:1fr;gap:16px}.pills{margin-left:0}header{flex-wrap:wrap}
 .col{display:contents}.grid .card,.grid .stats{margin:0}.two{grid-template-columns:1fr}
 #cardMic{order:1}.stats{order:2}#cardChart{order:3}.two{order:4}#cardOled{order:5}#cardSettings{order:6}}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin-bottom:16px}
.card h2{font-size:15px;margin:0 0 10px;font-weight:600}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:16px}
@media(max-width:560px){.stats{grid-template-columns:1fr 1fr}.flag{grid-column:1/-1}}
.stat{background:#fff;border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.stat .k{font-size:12px;color:var(--muted)}.stat .v{font-size:30px;font-weight:600;line-height:1.2}
.stat .s{font-size:12px;color:var(--muted)}
.flag{border-radius:12px;padding:12px 14px;border:1px solid var(--line);background:#E3F0FB}
.flag .v{font-size:19px;font-weight:600;color:var(--accent)}
.flag.refer{background:#FFF2EA;border-color:#F6C9AE}.flag.refer .v{color:var(--warn)}
.flag .s{font-size:12px;color:var(--muted)}
.seg{display:flex;border:1px solid var(--line);border-radius:9px;overflow:hidden;margin:4px 0 6px}
.seg button{flex:1;border:0;background:#fff;color:var(--ink);padding:8px 4px;font:inherit;font-size:13px;cursor:pointer}
.seg button+button{border-left:1px solid var(--line)}
.seg button.on{background:var(--accent);color:#fff}
.note{font-size:12.5px;color:var(--muted);margin:2px 0 10px}
.note.bad{color:var(--warn)}
.row{display:flex;justify-content:space-between;font-size:13.5px;margin-top:10px}
input[type=range]{width:100%;accent-color:var(--accent)}
.btn{display:block;width:100%;border:0;border-radius:9px;padding:11px;font:inherit;font-weight:600;cursor:pointer;background:var(--accent);color:#fff}
.btn.ghost{background:var(--inset);color:var(--accent);border:1px solid var(--line)}
.btn:disabled{opacity:.45;cursor:default}
.meter{height:8px;background:var(--inset);border-radius:9px;overflow:hidden;margin:10px 0 2px}
.meter div{height:100%;width:0;background:var(--accent);transition:width .15s}
canvas{width:100%;height:220px;display:block}
.legend{display:flex;gap:14px;font-size:12px;color:var(--muted);margin-top:6px;flex-wrap:wrap}
.legend i{display:inline-block;width:14px;height:3px;vertical-align:middle;margin-right:5px}
table{width:100%;border-collapse:collapse;font-size:13.5px}
td{padding:5px 2px;border-bottom:1px solid var(--inset)}td:last-child{text-align:right;color:var(--muted)}
.kv{display:grid;grid-template-columns:1fr auto;gap:4px 10px;font-size:13.5px}.kv span:nth-child(odd){color:var(--muted)}
.banner{background:#FFF2EA;border:1px solid #F6C9AE;color:#7C2D12;border-radius:10px;padding:10px 12px;margin-bottom:16px;font-size:13.5px;display:none}
.dot{display:inline-block;width:9px;height:9px;border-radius:9px;background:#9CC7EA;margin-right:6px}
.dot.live{background:#1A9E55}
footer{color:var(--muted);font-size:12px;text-align:center;margin:8px 0 18px}
</style></head><body><main>
<header>
 <svg width="40" height="40" viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" rx="10" fill="#0B6FC4"/><path d="M8 21h4l3-8 4 16 4-12 3 4h6" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
 <div><h1>CoughSense device</h1><p id="sub">Connecting to the device&hellip;</p></div>
 <div class="pills"><span class="pill">Offline</span><span class="pill">Audio never stored</span><span class="pill">Screening aid, not a diagnosis</span></div>
</header>
<div class="banner" id="banner"></div>
<div class="grid">
<div class="col">
 <div class="card" id="cardMic">
  <h2>Microphone</h2>
  <div class="seg" id="segMic">
   <button data-v="auto">Auto</button><button data-v="external">External</button><button data-v="phone">Phone</button><button data-v="usb">Laptop USB</button>
  </div>
  <div class="note" id="micNote">&ndash;</div>
  <button class="btn" id="micBtn" disabled>Start phone microphone</button>
  <div class="meter"><div id="meter"></div></div>
  <div class="note" id="streamNote"><span class="dot" id="rxDot"></span><span id="rxText">No audio yet</span></div>
 </div>
 <div class="card" id="cardOled">
  <h2>OLED screen</h2>
  <div class="seg" id="segOled"><button data-v="auto">Auto</button><button data-v="on">On</button><button data-v="off">Off</button></div>
  <div class="note" id="oledNote">&ndash;</div>
  <h2 style="margin-top:14px">Built-in LED</h2>
  <div class="note">Always on: 3 quick blinks per counted cough, a short flash every 2 s while listening, a double flash while waiting for audio, rapid blinking when the referral limit is reached.</div>
 </div>
 <div class="card" id="cardSettings">
  <h2>Detection settings</h2>
  <div class="row"><span>Detection threshold</span><b id="thrV">&ndash;</b></div>
  <input type="range" id="thr" min="0.5" max="0.95" step="0.01">
  <div class="row"><span>Refer if coughs &ge;</span><b id="referV">&ndash;</b></div>
  <input type="range" id="refer" min="1" max="30" step="1">
  <div class="row"><span>Debounce</span><b id="debV">&ndash;</b></div>
  <input type="range" id="deb" min="0" max="1" step="0.05">
  <div style="height:12px"></div>
  <button class="btn ghost" id="resetBtn">Start a new session</button>
 </div>
</div>
<div class="col">
 <div class="stats">
  <div class="stat"><div class="k">Coughs counted</div><div class="v" id="count">&ndash;</div><div class="s" id="rate">&ndash; per minute</div></div>
  <div class="stat"><div class="k">Session length</div><div class="v" id="dur">&ndash;</div><div class="s" id="windows">&ndash;</div></div>
  <div class="flag" id="flag"><div class="s">Screening result</div><div class="v" id="flagV">&ndash;</div><div class="s" id="flagS">&ndash;</div></div>
 </div>
 <div class="card" id="cardChart">
  <h2>Cough score, last 60 s</h2>
  <canvas id="chart"></canvas>
  <div class="legend"><span><i style="background:#0B6FC4"></i>smoothed score</span><span><i style="background:#9CC7EA"></i>raw score</span><span><i style="background:#4A6380"></i>threshold</span><span><i style="background:#C2410C;height:8px;width:8px;border-radius:8px"></i>counted cough</span></div>
 </div>
 <div class="two">
  <div class="card"><h2>Detection log</h2><table id="log"><tr><td>No coughs yet</td><td></td></tr></table></div>
  <div class="card"><h2>On the device</h2><div class="kv" id="dev"></div></div>
 </div>
</div>
</div>
<footer>CoughSense is a screening aid for rural clinics, not a diagnostic tool. Audio is processed on the device and never stored or sent anywhere.</footer>
</main>
<script>
"use strict";
const $=id=>document.getElementById(id);
let ws=null,st=null,hist=new Map(),lastWin=0,streaming=false,audio=null,sliding=false;
const mmss=s=>{s=Math.max(0,Math.floor(s));return Math.floor(s/60)+":"+String(s%60).padStart(2,"0")};
function api(path){return fetch(path).then(r=>r.json()).catch(()=>({ok:false}))}
// Settings go over the open web socket (one TLS connection = less RAM on the ESP32).
function setKey(k,v){if(ws&&ws.readyState===1)ws.send("set "+k+" "+v);
 else api("/api/set?key="+k+"&value="+encodeURIComponent(v)).then(r=>{if(!r.ok&&r.error)alert(r.error)})}
document.querySelectorAll(".seg").forEach(seg=>seg.addEventListener("click",e=>{
 const b=e.target.closest("button");if(!b)return;
 seg.querySelectorAll("button").forEach(x=>x.classList.toggle("on",x===b));
 setKey(seg.id==="segMic"?"mic":"oled",b.dataset.v)}));
[["thr","threshold",v=>(+v).toFixed(2)],["refer","refer",v=>v],["deb","debounce",v=>(+v).toFixed(2)+" s"]].forEach(([id,key,fmt])=>{
 const el=$(id);
 el.addEventListener("input",()=>{sliding=true;$(id+"V").textContent=fmt(el.value)});
 el.addEventListener("change",()=>{sliding=false;setKey(key,el.value)})});
$("resetBtn").onclick=()=>{hist.clear();lastWin=0;if(ws&&ws.readyState===1)ws.send("reset");else api("/api/reset")};

function connect(){
 ws=new WebSocket((location.protocol==="https:"?"wss://":"ws://")+location.host+"/ws");
 ws.binaryType="arraybuffer";
 ws.onopen=()=>{$("sub").textContent="Connected to the device"};
 ws.onmessage=e=>{if(typeof e.data==="string"){try{update(JSON.parse(e.data))}catch(x){}}};
 ws.onclose=()=>{$("sub").textContent="Disconnected - reconnecting…";setTimeout(connect,1500)};
}
setInterval(()=>{if(ws&&ws.readyState===1&&ws.bufferedAmount<64000)ws.send("s "+lastWin)},500);

function update(s){
 st=s;
 if(s.win<lastWin){hist.clear();lastWin=0}          // the device started a new session
 if(s.w&&s.w.length){s.w.forEach((v,i)=>hist.set(s.w0+i,v));lastWin=s.w0+s.w.length;
  for(const k of hist.keys())if(k<s.win-240)hist.delete(k)}
 $("sub").textContent=s.board+" · firmware "+s.v+" · "+(s.https?"secure page":"plain http page");
 $("count").textContent=s.n;
 $("rate").textContent=s.t>=10?s.rate.toFixed(1)+" per minute":"– per minute (after 10 s)";
 $("dur").textContent=mmss(s.t);
 $("windows").textContent=s.win+" windows analysed";
 $("flag").classList.toggle("refer",s.refer);
 $("flagV").textContent=s.refer?"Refer for check-up":"Clear";
 $("flagS").textContent=s.refer?s.n+" coughs ≥ limit of "+s.referN:"below the limit of "+s.referN+" coughs";
 for(const [seg,val] of [["segMic",s.mic],["segOled",s.oled]])
  $(seg).querySelectorAll("button").forEach(b=>b.classList.toggle("on",b.dataset.v===val));
 if(!sliding){$("thr").value=s.thr;$("thrV").textContent=s.thr.toFixed(2);$("refer").value=s.referN;
  $("referV").textContent=s.referN;$("deb").value=s.deb;$("debV").textContent=s.deb.toFixed(2)+" s"}
 const srcName={external:"external microphone (INMP441)",phone:"this phone's microphone",usb:"audio from the laptop over USB",none:"nothing"}[s.src];
 let note="Listening to: "+srcName+".";
 if(s.mic==="auto")note+=" (Auto: external mic "+(s.ext==="ok"?"found":"not found")+")";
 $("micNote").textContent=note;
 const canPhone=s.src==="phone";
 $("micBtn").disabled=!canPhone||!window.isSecureContext;
 if(!canPhone&&streaming)stopMic();
 $("micBtn").textContent=streaming?"Stop phone microphone":canPhone?"Start phone microphone":"Phone microphone not in use";
 $("meter").style.width=Math.min(100,Math.round(Math.sqrt(s.lvl)*100))+"%";
 $("rxDot").classList.toggle("live",s.rx);
 $("rxText").textContent=s.rx?"Receiving audio ("+s.src+")":(s.src==="phone"?"Waiting for phone audio – press Start":"No audio yet");
 $("oledNote").textContent=s.oledOn?"OLED in use.":s.oledFound?"OLED found but switched off.":(s.oled==="on"?"OLED not found – check the wiring (SDA/SCL, 3V3, GND).":"No OLED found – that's fine, the LED and this page still work.");
 $("oledNote").classList.toggle("bad",s.oled==="on"&&!s.oledFound);
 const warn=[];
 if(s.warn)warn.push(s.warn);
 if(!window.isSecureContext)warn.push("This page is not secure (http), so the phone microphone is blocked. Open https://"+location.hostname+" instead.");
 $("banner").style.display=warn.length?"block":"none";$("banner").textContent=warn.join(" ");
 const rows=s.c.map(([t,sc],i)=>"<tr><td>#"+(s.n-i)+" at "+mmss(t)+"</td><td>score "+sc.toFixed(2)+"</td></tr>");
 $("log").innerHTML=rows.length?rows.join(""):"<tr><td>No coughs yet</td><td></td></tr>";
 const dev=[["Model","int8 TFLite, "+s.model.toFixed(1)+" KB"],["Tensor arena",(s.arena/1024).toFixed(1)+" KB"],
  ["Features / window",s.fms.toFixed(1)+" ms"],["Model / window",s.mms.toFixed(1)+" ms"],
  ["Free RAM",(s.heap/1024).toFixed(0)+" KB"],["Skipped windows",s.over],["Wi-Fi clients",s.clients]];
 $("dev").innerHTML=dev.map(([k,v])=>"<span>"+k+"</span><span>"+v+"</span>").join("");
 draw();
}

function draw(){
 const c=$("chart"),dpr=window.devicePixelRatio||1,W=c.clientWidth,H=c.clientHeight;
 if(c.width!==W*dpr){c.width=W*dpr;c.height=H*dpr}
 const g=c.getContext("2d");g.setTransform(dpr,0,0,dpr,0,0);g.clearRect(0,0,W,H);
 if(!st)return;
 const L=30,R=8,T=8,B=22,end=Math.max(60,st.win*0.25+0.5),start=end-60;
 const X=t=>L+(t-start)/60*(W-L-R),Y=p=>T+(1-p)*(H-T-B);
 g.font="11px system-ui";g.fillStyle="#4A6380";g.strokeStyle="#EEF6FD";g.lineWidth=1;
 for(const p of [0,0.5,1]){g.beginPath();g.moveTo(L,Y(p));g.lineTo(W-R,Y(p));g.stroke();g.fillText(p.toFixed(1),4,Y(p)+4)}
 for(let t=Math.ceil(start/10)*10;t<=end;t+=10)g.fillText(mmss(t),X(t)-12,H-6);
 const keys=[...hist.keys()].sort((a,b)=>a-b),pts=[];
 for(const k of keys){const raw=hist.get(k)/256;let s=0,n=0;for(let j=k-2;j<=k;j++)if(hist.has(j)){s+=hist.get(j)/256;n++}
  pts.push([k*0.25+0.5,raw,s/n])}
 const line=(i,col,w)=>{g.strokeStyle=col;g.lineWidth=w;g.beginPath();let first=true;
  for(const p of pts){if(p[0]<start)continue;const x=X(p[0]),y=Y(p[i]);first?g.moveTo(x,y):g.lineTo(x,y);first=false}g.stroke()};
 line(1,"#9CC7EA",1.2);line(2,"#0B6FC4",2);
 g.setLineDash([5,4]);g.strokeStyle="#4A6380";g.lineWidth=1;g.beginPath();g.moveTo(L,Y(st.thr));g.lineTo(W-R,Y(st.thr));g.stroke();g.setLineDash([]);
 g.fillStyle="#C2410C";for(const [t,s] of st.c){if(t<start)continue;g.beginPath();g.arc(X(t),Y(s),4.5,0,7);g.fill()}
}
window.addEventListener("resize",draw);

// ---- phone microphone: capture, resample to 16 kHz, send int16 frames over the web socket
class Resampler{
 constructor(rate){this.r=rate/16000;this.buf=new Float32Array(0);this.pos=0;this.half=16;this.fc=0.46/this.r}
 process(x){
  if(this.r===1)return x;
  const b=new Float32Array(this.buf.length+x.length);b.set(this.buf);b.set(x,this.buf.length);
  const out=[],h=this.half,fc=this.fc;
  while(this.pos+h+1<b.length){
   const i0=Math.floor(this.pos),fr=this.pos-i0;let acc=0;
   for(let k=-h+1;k<=h;k++){const i=i0+k;if(i<0)continue;const t=k-fr;
    const s=t===0?2*fc:Math.sin(2*Math.PI*fc*t)/(Math.PI*t);acc+=b[i]*s*(0.5+0.5*Math.cos(Math.PI*t/h))}
   out.push(acc);this.pos+=this.r}
  const keep=Math.max(0,Math.floor(this.pos)-h);this.buf=b.slice(keep);this.pos-=keep;
  return Float32Array.from(out)}
}
async function startMic(){
 try{
  const stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:false,noiseSuppression:false,autoGainControl:false,channelCount:1}});
  let ctx;try{ctx=new AudioContext({sampleRate:16000})}catch(e){ctx=new AudioContext()}
  const src=ctx.createMediaStreamSource(stream),node=ctx.createScriptProcessor(4096,1,1),rs=new Resampler(ctx.sampleRate);
  let pend=new Int16Array(0);
  node.onaudioprocess=e=>{
   const y=rs.process(e.inputBuffer.getChannelData(0)),q=new Int16Array(pend.length+y.length);q.set(pend);
   for(let i=0;i<y.length;i++)q[pend.length+i]=Math.max(-32768,Math.min(32767,Math.round(y[i]*32767)));
   pend=q;
   while(pend.length>=1600){if(ws&&ws.readyState===1&&ws.bufferedAmount<32000)ws.send(pend.slice(0,1600).buffer);pend=pend.slice(1600)}};
  src.connect(node);node.connect(ctx.destination);
  let lock=null;try{lock=await navigator.wakeLock.request("screen")}catch(e){}
  audio={stream,ctx,node,lock};streaming=true;$("micBtn").textContent="Stop phone microphone";
 }catch(e){alert("Could not start the microphone: "+e.message)}
}
function stopMic(){
 if(audio){audio.node.disconnect();audio.stream.getTracks().forEach(t=>t.stop());audio.ctx.close();if(audio.lock)audio.lock.release()}
 audio=null;streaming=false;$("micBtn").textContent="Start phone microphone";
}
$("micBtn").onclick=()=>streaming?stopMic():startMic();
connect();
</script></body></html>)HTML";
