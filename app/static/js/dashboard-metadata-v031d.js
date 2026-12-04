
(function(){
"use strict";

const POLL_MS = 2000;

function esc(s){
  return String(s ?? "")
    .replaceAll("&","&amp;")
    .replaceAll("<","&lt;")
    .replaceAll(">","&gt;")
    .replaceAll('"',"&quot;");
}

function normalizeService(x,index){
  x=x||{};
  const artist=String(x.artist||"").trim();
  const title=String(x.title||"").trim();
  const dls=String(x.dls||"").trim();
  const mode=String(x.mode||"AUTO").toUpperCase();

  let now="";
  if(artist && title) now=artist+" - "+title;
  else if(title) now=title;
  else if(artist) now=artist;
  else if(dls) now=dls;
  else now="Geen metadata";

  return {
    id:x.id ?? index,
    now,
    mode,
    hasMeta:!!x.has_metadata || !!artist || !!title || !!dls,
    padRunning:!!x.pad_running,
    audioRunning:!!x.audio_running
  };
}

function render(slot,item){
  const modeClass=item.mode==="MANUAL" ? " manual" : "";
  const noMeta=item.hasMeta ? "" : " odcc31-meta-empty";

  // PAD running state is useful, but older API versions may report false while
  // metadata itself is still valid. Therefore metadata validity is shown independently.
  const padClass=item.padRunning ? "" : " off";
  const metaClass=item.hasMeta ? "" : " off";
  const padText=item.padRunning ? "PAD" : "PAD OFF";
  const metaText=item.hasMeta ? "METADATA" : "NO META";

  slot.innerHTML=
    '<div class="odcc31-meta">'+
      '<div class="odcc31-meta-top">'+
        '<span class="odcc31-meta-mode'+modeClass+'">'+esc(item.mode)+'</span>'+
        '<span class="odcc31-meta-now'+noMeta+'" title="'+esc(item.now)+'">'+esc(item.now)+'</span>'+
      '</div>'+
      '<div class="odcc31-meta-bottom">'+
        '<span class="odcc31-meta-indicator'+padClass+'">'+padText+'</span>'+
        '<span class="odcc31-meta-indicator'+metaClass+'">'+metaText+'</span>'+
      '</div>'+
    '</div>';
}

function slots(){
  return [...document.querySelectorAll(".pro-meta-slot")];
}

async function update(){
  try{
    const r=await fetch("/api/pad/services",{cache:"no-store"});
    if(!r.ok) throw new Error("HTTP "+r.status);
    const data=await r.json();

    const byId=new Map();
    if(Array.isArray(data)){
      data.forEach((x,i)=>byId.set(Number(x.id ?? i+1),x));
    }

    slots().forEach((slot,zero)=>{
      const index=zero+1;
      const explicit=Number(slot.dataset.padId || index);
      const raw=byId.get(explicit) || (Array.isArray(data)?data[zero]:null) || {};
      render(slot,normalizeService(raw,index));
    });
  }catch(e){
    slots().forEach((slot)=>{
      slot.innerHTML=
        '<div class="odcc31-meta">'+
          '<div class="odcc31-meta-top">'+
            '<span class="odcc31-meta-mode">AUTO</span>'+
            '<span class="odcc31-meta-now odcc31-meta-empty">Metadata API niet bereikbaar</span>'+
          '</div>'+
          '<div class="odcc31-meta-bottom">'+
            '<span class="odcc31-meta-indicator off">NO META</span>'+
          '</div>'+
        '</div>';
    });
  }
}

function start(){
  update();
  setInterval(update,POLL_MS);
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",start,{once:true});
}else{
  start();
}
})();
