(function(){
"use strict";

const ROTATE_MS = 8000;
let services = [];
let pos = 0;
let timer = null;

function tx(el){
  return (el && el.textContent || "").replace(/\s+/g," ").trim();
}

function esc(x){
  return String(x||"").replace(/[&<>"']/g,m=>({
    "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#039;"
  }[m]));
}

function findNowPlayingCard(){
  const heads=[...document.querySelectorAll("h1,h2,h3,h4,b,strong,div,span")]
    .filter(e=>/^♫?\s*Now Playing/i.test(tx(e)));

  for(const h of heads){
    let p=h;
    let best=null;
    for(let i=0;i<7 && p && p!==document.body;i++,p=p.parentElement){
      const t=tx(p);
      if(/Now Playing/i.test(t) && /\bLive\b/i.test(t) && t.length<1400){
        best=p;
      }
    }
    if(best) return best;
  }
  return null;
}

function dashboardRows(){
  const all=[...document.querySelectorAll("tr,.service-row,.od33-service-row,.service-card")];
  return all.filter(r=>{
    const t=tx(r);
    return /Encoder\s*\d+/i.test(t) || /\bAUDIO\b/i.test(t) || /\bNO AUDIO\b/i.test(t);
  });
}

function rowForService(index, name){
  const rows=dashboardRows();
  const reEnc=new RegExp("\\bEncoder\\s*"+index+"\\b","i");

  let r=rows.find(x=>reEnc.test(tx(x)));
  if(r) return r;

  if(name){
    const low=String(name).toLowerCase();
    r=rows.find(x=>tx(x).toLowerCase().includes(low));
    if(r) return r;
  }
  return null;
}

function isActuallyOnline(s,index){
  if(s && s.audio_running === true) return true;

  const row=rowForService(index,s && s.name);
  if(row){
    const t=tx(row).toUpperCase();
    if(t.includes("NO AUDIO") || t.includes("OFFLINE")) return false;
    if(t.includes("AUDIO") || t.includes("READY") || t.includes("RUNNING")) return true;

    // Fallback: active VU bars in the dashboard row.
    const lit=row.querySelectorAll(
      '.vu-bar.active,.meter-segment.active,[class*="vu"] [class*="on"],[class*="meter"] [class*="active"]'
    );
    if(lit.length>0) return true;
  }

  // Metadata arriving from a stream is also strong evidence that the source is reachable.
  if(s && s.has_metadata === true) return true;

  return false;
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
  const index=Number(s.id || (pos+1));
  const live=isActuallyOnline(s,index);
  const meta=!!s.has_metadata;

  card.classList.add("od39a-nowplaying-card");
  card.innerHTML=`
    <div class="od39a-head">
      <h3>♫ Now Playing</h3>
      <span class="od39a-count">${pos+1} / ${services.length}</span>
    </div>

    <div class="od39a-body">
      <div class="od39a-art">
        ${s.logo_data ? `<img src="${s.logo_data}" alt="">` : `<div class="od39a-note">♪</div>`}
      </div>

      <div class="od39a-info">
        <div class="od39a-service">${esc(s.name || ("Radio "+index))}</div>
        <div class="od39a-title">${esc(np.title)}</div>
        <div class="od39a-artist">${esc(np.artist)}</div>
        <div class="od39a-sub">Service ${index} · radio${index}</div>
      </div>
    </div>

    <div class="od39a-foot">
      <span class="od39a-dot ${live?"ok":"bad"}"></span>
      <span class="${live?"od39a-online":"od39a-offline"}">${live?"ONLINE":"OFFLINE"}</span>
      <span class="od39a-meta ${meta?"ok":"bad"}">${meta?"METADATA":"NO METADATA"}</span>
    </div>
  `;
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
    console.warn("ODCC Now Playing v0.39a:",e);
  }
}

async function tick(){
  await refresh();
  if(services.length){
    pos=(pos+1)%services.length;
    render();
  }
}

function start(){
  if(location.pathname!=="/") return;

  refresh();
  if(timer) clearInterval(timer);
  timer=setInterval(tick,ROTATE_MS);
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",()=>setTimeout(start,500),{once:true});
}else{
  setTimeout(start,500);
}
})();