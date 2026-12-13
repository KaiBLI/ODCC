
(function(){
"use strict";

const POLL_MS = 40;  // the receiver's 60 ms peak window covers the gap between polls
let inFlight = false;
const STALE_MS = 5000;
let timer = null;

function clamp(v,a,b){ return Math.max(a,Math.min(b,v)); }

function dbFromValue(v){
  if(v === null || v === undefined || v === "") return -60;

  let n = Number(v);
  if(!Number.isFinite(n)) return -60;

  // Already dBFS
  if(n <= 6 && n >= -120) return clamp(n,-60,0);

  // ODR stats often use signed 16-bit-ish linear peak values.
  // Convert absolute linear amplitude to dBFS.
  const a = Math.abs(n);
  if(a === 0) return -60;

  if(a <= 32768){
    return clamp(20*Math.log10(a/32768),-60,0);
  }

  // Last resort: treat larger values as 32-bit-ish.
  return clamp(20*Math.log10(a/2147483647),-60,0);
}

function extractEntry(data,index){
  const keys = [
    String(index),
    index,
    "radio"+index,
    "odcc-audioenc-radio"+index
  ];

  for(const k of keys){
    if(data && data[k] !== undefined) return data[k];
  }

  if(Array.isArray(data)){
    return data[index-1] || null;
  }

  if(data && Array.isArray(data.services)){
    return data.services[index-1] || null;
  }

  if(data && data.levels){
    return extractEntry(data.levels,index);
  }

  return null;
}

function extractChannel(obj,names){
  if(!obj) return null;
  for(const n of names){
    if(obj[n] !== undefined) return obj[n];
  }
  if(obj.audiolevels){
    for(const n of names){
      if(obj.audiolevels[n] !== undefined) return obj.audiolevels[n];
    }
  }
  return null;
}

function makeSegments(){
  let s="";
  for(let i=0;i<20;i++){
    const cls = i < 14 ? "green" : (i < 18 ? "yellow" : "red");
    s += '<i class="odcc31-vu-seg '+cls+'" data-seg="'+i+'"></i>';
  }
  return s;
}

function makeMeter(index){
  const el=document.createElement("div");
  el.className="odcc31-vu";
  el.dataset.index=String(index);
  el.innerHTML=
    '<div class="odcc31-vu-row">'+
      '<span class="odcc31-vu-label">L</span>'+
      '<div class="odcc31-vu-segments" data-side="L">'+makeSegments()+'</div>'+
      '<span class="odcc31-vu-db" data-db="L">-60.0 dB</span>'+
    '</div>'+
    '<div class="odcc31-vu-row">'+
      '<span class="odcc31-vu-label">R</span>'+
      '<div class="odcc31-vu-segments" data-side="R">'+makeSegments()+'</div>'+
      '<span class="odcc31-vu-db" data-db="R">-60.0 dB</span>'+
    '</div>'+
    '<div class="odcc31-vu-state">● NO AUDIO</div>';
  return el;
}

function install(){
  document.querySelectorAll(".pro-service-row").forEach((row,zero)=>{
    const slot=row.querySelector(".pro-audio-slot");
    if(!slot) return;

    // Remove legacy meter widgets from this slot.
    slot.querySelectorAll(
      ".dashboard-audio-meter,.odcc31-vu,[class*='audio-meter']"
    ).forEach(x=>x.remove());

    slot.appendChild(makeMeter(Number(row.dataset.pos)||zero+1));   // data-pos: place in the ensemble
  });
}

function renderBar(meter,side,db){
  // -60 -> 0 segments, 0 -> 20 segments
  const count = Math.round(((clamp(db,-60,0)+60)/60)*20);
  meter.querySelectorAll('[data-side="'+side+'"] .odcc31-vu-seg').forEach((seg,i)=>{
    seg.classList.toggle("on", i < count);
  });

  const text=meter.querySelector('[data-db="'+side+'"]');
  if(text) text.textContent=(db <= -59.95 ? "-60.0" : db.toFixed(1))+" dB";
}

async function update(){
  if(inFlight) return;  // don't stack requests if the server is slow
  inFlight=true;
  try{
    const r=await fetch("/api/audio-levels",{cache:"no-store"});
    if(!r.ok) throw new Error("HTTP "+r.status);
    const data=await r.json();

    document.querySelectorAll(".odcc31-vu").forEach(meter=>{
      const index=Number(meter.dataset.index);
      const x=extractEntry(data,index);

      const rawL=extractChannel(x,["left","l","L","level_left","left_db","db_left"]);
      const rawR=extractChannel(x,["right","r","R","level_right","right_db","db_right"]);

      const l=dbFromValue(rawL);
      const rr=dbFromValue(rawR);

      renderBar(meter,"L",l);
      renderBar(meter,"R",rr);

      let active=false;
      if(x){
        if(x.active !== undefined) active=!!x.active;
        else active=(l > -58 || rr > -58);
      }

      const st=meter.querySelector(".odcc31-vu-state");
      if(st){
        st.classList.remove("stale");
        st.classList.toggle("active",active);
        st.textContent=active ? "● AUDIO" : "● NO AUDIO";
      }
    });
  }catch(e){
    document.querySelectorAll(".odcc31-vu-state").forEach(st=>{
      st.classList.remove("active");
      st.classList.add("stale");
      st.textContent="● WAITING FOR AUDIO API";
    });
  }finally{
    inFlight=false;
  }
}

function start(){
  install();
  update();

  setTimeout(()=>{ install(); update(); },700);

  if(timer) clearInterval(timer);
  timer=setInterval(update,POLL_MS);
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",start,{once:true});
}else{
  start();
}
})();
