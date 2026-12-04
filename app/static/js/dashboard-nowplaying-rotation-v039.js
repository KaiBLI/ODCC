(function(){
"use strict";

const ROTATE_MS = 8000;
let services = [];
let pos = 0;
let timer = null;

function text(el){
  return (el && el.textContent || "").replace(/\s+/g," ").trim();
}

function findNowPlayingCard(){
  const heads=[...document.querySelectorAll("h1,h2,h3,h4,b,strong,div,span")]
    .filter(e=>/^Now Playing/i.test(text(e)));

  for(const h of heads){
    let p=h;
    for(let i=0;i<5 && p;i++,p=p.parentElement){
      const t=text(p);
      if(/Now Playing/i.test(t) && t.length < 1000){
        return p;
      }
    }
  }
  return null;
}

function cleanDisplay(s){
  const artist=(s.artist||"").trim();
  const title=(s.title||"").trim();
  const dls=(s.dls||"").trim();

  if(artist && title) return {artist,title};
  if(title) return {artist:"",title};
  if(dls){
    if(dls.includes(" - ")){
      const parts=dls.split(" - ");
      return {artist:parts.shift().trim(),title:parts.join(" - ").trim()};
    }
    return {artist:"",title:dls};
  }
  return {artist:"",title:"Geen metadata"};
}

function render(){
  const card=findNowPlayingCard();
  if(!card || !services.length) return;

  const s=services[pos % services.length];
  const np=cleanDisplay(s);
  const live = !!s.audio_running;
  const meta = !!s.has_metadata;

  card.classList.add("od39-nowplaying-card");
  card.innerHTML = `
    <div class="od39-head">
      <h3>♫ Now Playing</h3>
      <span class="od39-count">${pos+1} / ${services.length}</span>
    </div>
    <div class="od39-body">
      <div class="od39-art">
        ${s.logo_data ? `<img src="${s.logo_data}" alt="">` : `<div class="od39-note">♪</div>`}
      </div>
      <div class="od39-info">
        <div class="od39-service">${escapeHtml(s.name || ("Radio "+s.id))}</div>
        <div class="od39-title">${escapeHtml(np.title)}</div>
        <div class="od39-artist">${escapeHtml(np.artist || "")}</div>
        <div class="od39-sub">Service ${s.id} · radio${s.id}</div>
      </div>
    </div>
    <div class="od39-foot">
      <span class="od39-dot ${live?"ok":"bad"}"></span>
      <span>${live?"LIVE":"OFFLINE"}</span>
      <span class="od39-meta ${meta?"ok":"bad"}">${meta?"METADATA":"NO METADATA"}</span>
    </div>
  `;
}

function escapeHtml(x){
  return String(x||"").replace(/[&<>"']/g,m=>({
    "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#039;"
  }[m]));
}

async function refresh(){
  try{
    const r=await fetch("/api/pad/services",{cache:"no-store"});
    if(!r.ok) throw new Error("HTTP "+r.status);
    const d=await r.json();
    if(Array.isArray(d)){
      services=d.filter(s=>s && s.id);
      if(pos>=services.length) pos=0;
      render();
    }
  }catch(e){
    console.warn("ODCC Now Playing rotation:",e);
  }
}

function next(){
  if(services.length){
    pos=(pos+1)%services.length;
    render();
  }
}

function start(){
  if(location.pathname!=="/") return;
  refresh();
  if(timer) clearInterval(timer);
  timer=setInterval(async()=>{
    await refresh();
    next();
  },ROTATE_MS);
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",()=>setTimeout(start,400),{once:true});
}else{
  setTimeout(start,400);
}
})();