(function(){
"use strict";

const q=(s,r=document)=>r.querySelector(s);
const qa=(s,r=document)=>[...r.querySelectorAll(s)];
const txt=(n)=>(n?.textContent||"").replace(/\s+/g," ").trim();

function onDashboard(){
  const h1=q("h1");
  return location.pathname==="/" || /Dashboard/i.test(txt(h1));
}

function sidebar(){
  return q(".sidebar") || q("aside") || q("nav.sidebar");
}

function mainRoot(){
  return q("main") || q(".main") || q(".content") || document.body;
}

function findByHeading(name){
  const heads=qa("h1,h2,h3,.panel-head");
  const h=heads.find(x=>txt(x).toLowerCase().includes(name.toLowerCase()));
  if(!h)return null;
  return h.closest(".panel,.card,.box,section,div");
}

function findStatusCards(){
  const cards=qa(".status-card");
  const find=(re)=>cards.find(c=>re.test(txt(c)));
  return {
    dab:find(/ODR-DabMux/i),
    audio:find(/AudioEnc/i),
    pad:find(/PAD\s*\/\s*SLS/i),
    supervisor:find(/Supervisor/i)
  };
}

function hideOriginalTop(cards){
  Object.values(cards).filter(Boolean).forEach(c=>{
    let p=c.parentElement;
    if(p && p.tagName==="A") p.classList.add("odcc-v026-hide");
    else c.classList.add("odcc-v026-hide");
  });
}

function statusFromCard(card, fallback){
  if(!card)return fallback;
  const t=txt(card);
  if(/OFFLINE|STOPPED|ERROR|FAILED/i.test(t))return "OFFLINE";
  if(/RUNNING|READY|ONLINE|CONTROLLED/i.test(t))return "RUNNING";
  return fallback;
}

function card(name,state,meta,href,color,icon){
  const a=document.createElement(href?"a":"div");
  if(href)a.href=href;
  a.className="odcc-v026-status-card "+color;
  a.innerHTML=
    `<div class="icon">${icon}</div>`+
    `<div><div class="name">${name}</div>`+
    `<div class="state">${state}</div>`+
    `<div class="meta">${meta||""}</div></div>`;
  return a;
}

function makeBrand(){
  const sb=sidebar();
  if(!sb || q(".odcc-v026-brand",sb))return;

  const oldLogo=qa("div,a",sb).find(n=>/OpenDAB/i.test(txt(n)) && txt(n).length<60);
  if(oldLogo)oldLogo.classList.add("odcc-v026-hide");

  const b=document.createElement("div");
  b.className="odcc-v026-brand";
  b.innerHTML=`<div class="mark">≋</div>
  <div><div class="title">ODCC</div><div class="sub">OpenDAB Control Center</div></div>`;
  sb.insertBefore(b,sb.firstChild);
}

async function makeSystemBox(){
  const sb=sidebar();
  if(!sb || q(".odcc-v026-system-box",sb))return;
  const box=document.createElement("div");
  box.className="odcc-v026-system-box";
  box.innerHTML="<h4>System Info</h4><div class='odcc-v026-kv'><span>Status</span><b>Loading</b></div>";
  sb.appendChild(box);

  try{
    const r=await fetch("/api/system",{cache:"no-store"});
    const d=await r.json();
    const host=d.hostname||d.host||"DABMUX";
    const cpu=d.cpu_percent??d.cpu??"—";
    const ram=d.ram_percent??d.ram??"—";
    const temp=d.temperature??d.temp??"—";
    const up=d.uptime||"—";
    box.innerHTML=
      `<h4>System Info</h4>
       <div class="odcc-v026-kv"><span>Hostname</span><b>${host}</b></div>
       <div class="odcc-v026-kv"><span>OS</span><b>Debian 13</b></div>
       <div class="odcc-v026-kv"><span>CPU</span><b>${cpu}%</b></div>
       <div class="odcc-v026-kv"><span>RAM</span><b>${ram}%</b></div>
       <div class="odcc-v026-kv"><span>Temp</span><b>${temp}°C</b></div>
       <div class="odcc-v026-kv load"><span>Uptime</span><b>${up}</b></div>`;
  }catch(e){}
}

function makeTopbar(root){
  const oldH1=qa("h1").find(h=>/Dashboard/i.test(txt(h)));
  const oldParent=oldH1?.parentElement;
  if(oldParent)oldParent.classList.add("odcc-v026-hide");

  const bar=document.createElement("div");
  bar.className="odcc-v026-topbar";

  let subtitle="";
  const candidates=qa("body *").filter(n=>n.children.length===0 && /Block|Kanaal|RegioMiddenNH/i.test(txt(n)));
  if(candidates.length)subtitle=txt(candidates[0]);

  bar.innerHTML=`<div class="left"><h1>Dashboard</h1><div class="sub">${subtitle||"OpenDAB Control Center"}</div></div>
    <div class="odcc-v026-metrics">
      <div class="odcc-v026-metric"><span>Time</span><b id="v026-time">--:--:--</b></div>
      <div class="odcc-v026-metric"><span>CPU</span><b id="v026-cpu">--</b></div>
      <div class="odcc-v026-metric"><span>RAM</span><b id="v026-ram">--</b></div>
      <div class="odcc-v026-metric"><span>Temp</span><b id="v026-temp">--</b></div>
      <div class="odcc-v026-metric"><span>Uptime</span><b id="v026-up">--</b></div>
      <div class="odcc-v026-metric online"><span>Status</span><b>● ONLINE</b></div>
    </div>`;
  root.insertBefore(bar,root.firstChild);

  function clock(){
    const n=q("#v026-time"); if(n)n.textContent=new Date().toLocaleTimeString("nl-NL");
  }
  clock();setInterval(clock,1000);

  async function sys(){
    try{
      const r=await fetch("/api/system",{cache:"no-store"});const d=await r.json();
      const set=(id,v)=>{const n=q(id);if(n)n.textContent=v};
      set("#v026-cpu",(d.cpu_percent??d.cpu??"—")+"%");
      set("#v026-ram",(d.ram_percent??d.ram??"—")+"%");
      set("#v026-temp",(d.temperature??d.temp??"—")+"°C");
      set("#v026-up",d.uptime||"—");
    }catch(e){}
  }
  sys();setInterval(sys,5000);
}

async function makeStatusGrid(root){
  const old=findStatusCards();
  hideOriginalTop(old);

  let padState=statusFromCard(old.pad,"READY");
  let padMeta="PAD / SLS available";
  try{
    const r=await fetch("/api/pad/services",{cache:"no-store"});
    const s=await r.json();
    const running=s.filter(x=>x.pad_running).length;
    padState=(s.length && running===s.length)?"RUNNING":running?"PARTIAL":"OFFLINE";
    padMeta=`PAD: ${running}/${s.length} services`;
  }catch(e){}

  const grid=document.createElement("div");
  grid.className="odcc-v026-status-grid";
  grid.append(
    card("ODR-DabMux",statusFromCard(old.dab,"RUNNING"),"Supervisor controlled","/multiplex","green","◉"),
    card("AudioEnc",statusFromCard(old.audio,"READY"),"Live audio encoders","/encoders","blue","≋"),
    card("PAD / SLS",padState,padMeta,"/pad","purple","▤"),
    card("Supervisor",statusFromCard(old.supervisor,"ONLINE"),"Process supervision",null,"orange","⚙")
  );

  const topbar=q(".odcc-v026-topbar",root);
  topbar.insertAdjacentElement("afterend",grid);
}

function findPanelExact(title){
  const hs=qa("h2,h3,.panel-head");
  const h=hs.find(x=>txt(x).trim().toLowerCase()===title.toLowerCase());
  if(!h)return null;
  let n=h;
  for(let i=0;i<5 && n;i++,n=n.parentElement){
    if(n.classList?.contains("panel") || n.classList?.contains("card") || n.tagName==="SECTION")return n;
  }
  return h.parentElement?.parentElement || h.parentElement;
}

async function buildCapacity(){
  const old=findPanelExact("Capacity");
  if(old)old.classList.add("odcc-v026-hide");

  const c=document.createElement("section");
  c.className="odcc-v026-capacity-card";
  c.innerHTML=`<h2>Capacity</h2>
    <div class="odcc-v026-donut-wrap">
      <div class="odcc-v026-donut" id="v026-donut">
        <div class="inner">
          <div class="used" id="v026-used">--</div>
          <div class="total">/ <span id="v026-total">864</span> CU</div>
          <div class="pct" id="v026-pct">--%</div>
        </div>
      </div>
    </div>
    <div class="odcc-v026-capacity-stats">
      <div class="row"><span>Services</span><b id="v026-services">--</b></div>
      <div class="row"><span>Free</span><b id="v026-free">-- CU</b></div>
    </div>`;
  try{
    const r=await fetch("/api/capacity",{cache:"no-store"});const d=await r.json();
    q("#v026-used",c).textContent=d.used;
    q("#v026-total",c).textContent=d.total;
    q("#v026-pct",c).textContent=Math.round(d.percent)+"%";
    q("#v026-services",c).textContent=d.services;
    q("#v026-free",c).textContent=d.free+" CU";
    q("#v026-donut",c).style.setProperty("--pct",Math.min(100,d.percent));
  }catch(e){}
  return c;
}

async function layoutMain(root){
  const mux=findPanelExact("Multiplex Overview");
  const control=findPanelExact("Control");
  if(!mux || !control)return;
  control.classList.add("odcc-v026-control");

  const cap=await buildCapacity();
  const grid=document.createElement("div");
  grid.className="odcc-v026-main-grid";

  const insertBefore=mux;
  insertBefore.parentNode.insertBefore(grid,insertBefore);
  grid.appendChild(mux);
  grid.appendChild(cap);
  grid.appendChild(control);
}

function footer(root){
  if(q(".odcc-v026-footer",root))return;
  const f=document.createElement("div");
  f.className="odcc-v026-footer";
  f.innerHTML="<div>© OpenDAB Project · Professional DAB+ Broadcasting Management</div><div>ODCC v0.26 Professional UI</div>";
  root.appendChild(f);
}

async function init(){
  if(!onDashboard())return;
  document.body.classList.add("odcc-v026");

  makeBrand();
  await makeSystemBox();

  const root=mainRoot();
  makeTopbar(root);
  await makeStatusGrid(root);
  await layoutMain(root);
  footer(root);
}

if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",init,{once:true});
else init();
})();