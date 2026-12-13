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

function locateNowPlayingCard(){
  const headings=[...document.querySelectorAll("h1,h2,h3,h4,h5,strong,b")]
    .filter(e=>/^\s*♫?\s*Now Playing\s*$/i.test(tx(e)));

  for(const h of headings){
    const card = h.closest(
      "article, section, .card, .panel, .dashboard-card, .odcc31-card, .od33-card, .od34-card"
    );
    if(card && !card.matches("main,body,html") && card.querySelectorAll("h1,h2,h3,h4,h5").length <= 3){
      return {card, heading:h};
    }
  }
  return null;
}

function ensureMount(){
  const found=locateNowPlayingCard();
  if(!found) return null;

  const card=found.card;
  let mount=card.querySelector(":scope > .od39b-nowplaying-mount");

  if(!mount){
    mount=document.createElement("div");
    mount.className="od39b-nowplaying-mount";

    const children=[...card.children];
    for(const ch of children){
      if(ch===found.heading || ch.contains(found.heading)) continue;
      if(ch.classList.contains("od39b-nowplaying-mount")) continue;
      ch.dataset.od39bNative="1";
      ch.style.display="none";
    }
    card.appendChild(mount);
  }
  return mount;
}

function dashboardRow(index,name){
  const candidates=[...document.querySelectorAll(
    "tr,.service-row,.od33-service-row,.service-card,[class*='service-row']"
  )];

  const encRe=new RegExp("\\bEncoder\\s*"+index+"\\b","i");
  let row=candidates.find(r=>encRe.test(tx(r)));
  if(row) return row;

  if(name){
    const low=String(name).toLowerCase();
    row=candidates.find(r=>tx(r).toLowerCase().includes(low));
  }
  return row || null;
}

function onlineState(s,index){
  if(s && s.audio_running === true) return true;

  const row=dashboardRow(index,s && s.name);
  if(row){
    const t=tx(row).toUpperCase();
    if(/\bNO AUDIO\b|\bOFFLINE\b/.test(t)) return false;
    if(/\bAUDIO\b|\bREADY\b|\bRUNNING\b/.test(t)) return true;
  }

  if(s && s.has_metadata === true) return true;
  return false;
}

function display(s){
  const artist=(s.artist||"").trim();
  const title=(s.title||"").trim();
  const dls=(s.dls||"").trim();

  if(artist && title) return {artist,title};
  if(title) return {artist:"",title};
  if(dls){
    if(dls.includes(" - ")){
      const p=dls.split(" - ");
      return {artist:p.shift().trim(),title:p.join(" - ").trim()};
    }
    return {artist:"",title:dls};
  }
  return {artist:"",title:"Waiting for metadata..."};
}

// The song's album art when the station found it (odcc-metadata-engine removes the cover as
// soon as the song changes, so a "found" cover is the one on air); otherwise the station logo.
// Over a cover, the station logo stays as a small badge in the corner.
function artwork(s){
  const art=s.album_art||{};
  const logo=s.logo_data ? `<img src="${s.logo_data}" alt="">` : "";
  if(art.url && art.status==="found"){
    return `<div class="od39b-logo od39b-has-cover"><img class="od39b-cover" src="${esc(art.url)}" alt="Album art"`+
      ` onerror="this.parentNode.classList.remove('od39b-has-cover');this.remove()">`+
      (logo ? `<span class="od39b-badge">${logo}</span>` : "")+`</div>`;
  }
  return `<div class="od39b-logo">${logo || "<span>♪</span>"}</div>`;
}

function render(){
  const mount=ensureMount();
  if(!mount || !services.length) return;

  const s=services[pos % services.length];
  const index=Number(s.id || (pos+1));
  const np=display(s);
  const live=onlineState(s,index);
  const meta=!!s.has_metadata;

  mount.innerHTML=`
    <div class="od39b-top">
      <span class="od39b-count">${pos+1} / ${services.length}</span>
    </div>
    <div class="od39b-body">
      ${artwork(s)}
      <div class="od39b-info">
        <div class="od39b-service">${esc(s.name || ("Radio "+index))}</div>
        <div class="od39b-title">${esc(np.title)}</div>
        <div class="od39b-artist">${esc(np.artist)}</div>
        <div class="od39b-sub">Service ${index} · radio${index}</div>
      </div>
    </div>
    <div class="od39b-status">
      <span class="od39b-dot ${live?"ok":"bad"}"></span>
      <span class="${live?"oktxt":"badtxt"}">${live?"ONLINE":"OFFLINE"}</span>
      <span class="od39b-meta ${meta?"oktxt":"badtxt"}">${meta?"METADATA":"NO METADATA"}</span>
    </div>`;
}

async function refresh(){
  try{
    const r=await fetch("/api/pad/services"+(window.ODCC_MUX?"?mux="+encodeURIComponent(window.ODCC_MUX):""),{cache:"no-store"});
    if(!r.ok) throw new Error("HTTP "+r.status);
    const d=await r.json();
    if(Array.isArray(d)){
      services=d.filter(x=>x && x.id);
      if(pos>=services.length) pos=0;
      render();
    }
  }catch(e){
    console.warn("ODCC v0.39b Now Playing:",e);
  }
}

async function tick(){
  if(services.length) pos=(pos+1)%services.length;
  await refresh();
}

function start(){
  if(location.pathname!=="/") return;
  refresh();
  if(timer) clearInterval(timer);
  timer=setInterval(tick,ROTATE_MS);
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",()=>setTimeout(start,600),{once:true});
}else{
  setTimeout(start,600);
}
})();