
(function(){
"use strict";

const POLL_MS=1000;
const AUDIO_THRESHOLD_DB=-58;

function clamp(v,a,b){return Math.max(a,Math.min(b,v));}

function dbFromValue(v){
  if(v===null || v===undefined || v==="") return -60;
  let n=Number(v);
  if(!Number.isFinite(n)) return -60;

  if(n<=6 && n>=-120) return clamp(n,-60,0);

  const a=Math.abs(n);
  if(a===0) return -60;
  if(a<=32768) return clamp(20*Math.log10(a/32768),-60,0);
  return clamp(20*Math.log10(a/2147483647),-60,0);
}

function getEntry(data,index){
  const keys=[
    String(index),
    index,
    "radio"+index,
    "odcc-audioenc-radio"+index
  ];

  for(const k of keys){
    if(data && data[k]!==undefined) return data[k];
  }

  if(Array.isArray(data)) return data[index-1] || null;
  if(data && Array.isArray(data.services)) return data.services[index-1] || null;
  if(data && data.levels) return getEntry(data.levels,index);
  return null;
}

function channel(obj,names){
  if(!obj) return null;

  for(const n of names){
    if(obj[n]!==undefined) return obj[n];
  }

  if(obj.audiolevels){
    for(const n of names){
      if(obj.audiolevels[n]!==undefined) return obj.audiolevels[n];
    }
  }

  return null;
}

function directCardsByStructure(){
  const path=location.pathname;

  if(path.startsWith("/encoders")){
    // Prefer known / likely encoder card classes.
    let cards=[
      ...document.querySelectorAll(
        ".encoder-card,.audioenc-card,.audio-encoder-card,.enc-card"
      )
    ];

    // Fallback: cards containing Edit Config.
    if(!cards.length){
      const buttons=[...document.querySelectorAll("a,button")]
        .filter(el=>/Edit Config/i.test((el.textContent||"").trim()));
      cards=buttons
        .map(btn=>btn.closest(".card,.panel,.encoder,.audioenc,div"))
        .filter(Boolean);
    }

    return [...new Set(cards)];
  }

  if(path.startsWith("/services")){
    let cards=[
      ...document.querySelectorAll(
        ".service-card,.service-row,.services-card,.service-item"
      )
    ];

    // Ignore dashboard service rows.
    cards=cards.filter(c =>
      !c.classList.contains("pro-service-row") &&
      !c.classList.contains("odcc31-service-row")
    );

    return [...new Set(cards)];
  }

  return [];
}

function findOrangeBadge(card){
  const known=card.querySelector(
    ".service-logo,.encoder-logo,.station-logo,.logo,.badge-logo"
  );
  if(known) return known;

  // Fallback: a small orange-ish block near the start of the card.
  const els=[...card.querySelectorAll("div,span")];
  return els.find(el=>{
    const r=el.getBoundingClientRect();
    if(r.width<30 || r.width>90 || r.height<30 || r.height>90) return false;
    const bg=getComputedStyle(el).backgroundColor;
    return /rgb\(\s*255\s*,\s*(?:9\d|1[0-4]\d)\s*,\s*0\s*\)/.test(bg) ||
           /rgb\(\s*255\s*,\s*1(?:0\d|1\d|2\d)\s*,\s*\d+\s*\)/.test(bg);
  }) || null;
}

function findReady(card){
  const els=[...card.querySelectorAll("span,small,b,em,div")];

  let el=els.find(x=>
    /^\s*[●•]?\s*READY\s*$/i.test((x.textContent||"").trim())
  );

  if(!el){
    el=els.find(x=>
      /\bREADY\b/i.test((x.textContent||"").trim()) &&
      (x.textContent||"").trim().length<25
    );
  }

  return el || null;
}

function install(){
  const cards=directCardsByStructure();

  cards.forEach((card,zero)=>{
    // data-pos: the service's place in the ensemble (rows are in display order, secondaries
    // under their primary); data-label: its number as shown (8.1, 8.2).
    const index=Number(card.dataset.pos)||zero+1;
    const label=card.dataset.label||String(index);
    card.dataset.odccServiceIndex=String(index);

    const badge=findOrangeBadge(card);
    if(badge){
      badge.classList.add("odcc31f-number-badge");
      badge.textContent=label;
      badge.title="Service "+label;
    }

    const ready=findReady(card);
    if(ready){
      if(!ready.classList.contains("odcc31f-ready")){
        ready.classList.add("odcc31f-ready","is-checking");
        ready.dataset.odccServiceIndex=String(index);
        ready.textContent="CHECKING";
      }
    }
  });
}

function setState(el,state){
  el.classList.remove("is-ready","is-noaudio","is-checking");
  el.classList.add(state);

  if(state==="is-ready"){
    el.textContent="READY";
    el.title="Live audio present";
  }else if(state==="is-noaudio"){
    el.textContent="NO AUDIO";
    el.title="No live audio received";
  }else{
    el.textContent="CHECKING";
    el.title="Checking status";
  }
}

async function update(){
  install();

  try{
    const r=await fetch("/api/audio-levels",{cache:"no-store"});
    if(!r.ok) throw new Error("HTTP "+r.status);
    const data=await r.json();

    document.querySelectorAll(".odcc31f-ready").forEach(el=>{
      const index=Number(el.dataset.odccServiceIndex);
      const x=getEntry(data,index);

      if(!x){
        setState(el,"is-noaudio");
        return;
      }

      const l=dbFromValue(channel(x,[
        "left","l","L","level_left","left_db","db_left"
      ]));
      const rr=dbFromValue(channel(x,[
        "right","r","R","level_right","right_db","db_right"
      ]));

      let live;
      if(x.active!==undefined){
        live=!!x.active;
      }else{
        live=(l>AUDIO_THRESHOLD_DB || rr>AUDIO_THRESHOLD_DB);
      }

      setState(el,live ? "is-ready" : "is-noaudio");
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
