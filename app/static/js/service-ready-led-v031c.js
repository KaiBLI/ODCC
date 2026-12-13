
(function(){
"use strict";

const POLL_MS = 1000;
const AUDIO_THRESHOLD_DB = -58;

function dbFromValue(v){
  if(v === null || v === undefined || v === "") return -60;
  let n=Number(v);
  if(!Number.isFinite(n)) return -60;

  // already dBFS
  if(n <= 6 && n >= -120) return Math.max(-60,Math.min(0,n));

  const a=Math.abs(n);
  if(a===0) return -60;
  if(a<=32768) return Math.max(-60,Math.min(0,20*Math.log10(a/32768)));
  return Math.max(-60,Math.min(0,20*Math.log10(a/2147483647)));
}

function getEntry(data,index){
  const keys=[
    String(index),
    index,
    "radio"+index,
    "odcc-audioenc-radio"+index
  ];

  for(const k of keys){
    if(data && data[k] !== undefined) return data[k];
  }

  if(Array.isArray(data)) return data[index-1] || null;
  if(data && Array.isArray(data.services)) return data.services[index-1] || null;
  if(data && data.levels) return getEntry(data.levels,index);
  return null;
}

function channel(obj,names){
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

function serviceRows(){
  // services.html historically uses .service-card; newer layout may use .service-row.
  let rows=[...document.querySelectorAll(".service-card")];
  if(!rows.length) rows=[...document.querySelectorAll(".service-row")];

  // avoid dashboard rows
  return rows.filter(r=>!r.classList.contains("pro-service-row") && !r.classList.contains("odcc31-service-row"));
}

function findReady(row){
  // Prefer the existing READY label.
  const candidates=[...row.querySelectorAll("span,small,div,b")];
  let ready=candidates.find(el => (el.textContent||"").trim().toUpperCase()==="READY");

  // Sometimes READY is prefixed with a bullet.
  if(!ready){
    ready=candidates.find(el => /READY/i.test((el.textContent||"").trim()) &&
      (el.textContent||"").trim().length < 20);
  }
  return ready || null;
}

function install(){
  serviceRows().forEach((row,zero)=>{
    const ready=findReady(row);
    if(!ready) return;

    if(!ready.classList.contains("odcc-ready-live")){
      ready.classList.add("odcc-ready-live","is-checking");
      ready.dataset.serviceIndex=String(Number(row.dataset.pos)||zero+1);   // data-pos: place in the ensemble
      ready.textContent="CHECKING";
    }
  });
}

function setState(el,state){
  el.classList.remove("is-live","is-offline","is-checking");
  el.classList.add(state);

  if(state==="is-live"){
    el.textContent="READY";
    el.title="Internet stream / AudioEnc is delivering live audio";
  }else if(state==="is-offline"){
    el.textContent="NO AUDIO";
    el.title="No live audio received from this encoder/stream";
  }else{
    el.textContent="CHECKING";
    el.title="Checking audio status";
  }
}

async function update(){
  install();

  try{
    const r=await fetch("/api/audio-levels",{cache:"no-store"});
    if(!r.ok) throw new Error("HTTP "+r.status);
    const data=await r.json();

    document.querySelectorAll(".odcc-ready-live").forEach(el=>{
      const index=Number(el.dataset.serviceIndex);
      const x=getEntry(data,index);

      if(!x){
        setState(el,"is-offline");
        return;
      }

      const l=dbFromValue(channel(x,["left","l","L","level_left","left_db","db_left"]));
      const rr=dbFromValue(channel(x,["right","r","R","level_right","right_db","db_right"]));

      let live=false;

      if(x.active !== undefined){
        live=!!x.active;
      }else{
        live=(l > AUDIO_THRESHOLD_DB || rr > AUDIO_THRESHOLD_DB);
      }

      setState(el,live ? "is-live" : "is-offline");
    });
  }catch(e){
    /* ODCC stable READY: keep previous state while polling */
  }
}

function start(){
  install();
  update();
  setInterval(update,POLL_MS);
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",start,{once:true});
}else{
  start();
}
})();
