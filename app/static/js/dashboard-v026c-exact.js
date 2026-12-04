(function(){
"use strict";

const q=(s,r=document)=>r.querySelector(s);
const qa=(s,r=document)=>[...r.querySelectorAll(s)];
const clean=n=>(n?.textContent||"").replace(/\s+/g," ").trim();

function root(){
  return q("main") || q(".main") || q(".content") || document.body;
}

function hideLegacyMetrics(){
  const r=root();
  const customTop=q(".odcc-v026-topbar",r);

  qa("div,section",r).forEach(n=>{
    if(customTop && customTop.contains(n)) return;
    if(q(".odcc-v026-status-grid",n) || q(".odcc-v026-main-grid",n)) return;

    const t=clean(n);
    if(t.length>220) return;

    const score=[
      /\bCPU\b/i,
      /\bRAM\b/i,
      /\bSSD\b/i,
      /\bUP\b|UPTIME/i,
      /ONLINE/i
    ].filter(re=>re.test(t)).length;

    if(score>=4){
      n.classList.add("odcc-v026-legacy-hide");
    }
  });
}

function hideDuplicateSupervisor(){
  const r=root();
  const proGrid=q(".odcc-v026-status-grid",r);

  qa("div,section,a",r).forEach(n=>{
    if(proGrid && proGrid.contains(n)) return;
    if(n.classList.contains("odcc-v026-main-grid")) return;
    const t=clean(n);
    if(!/^Supervisor\s+(ONLINE|RUNNING|READY)$/i.test(t)) return;

    let x=n;
    for(let i=0;i<4 && x;i++,x=x.parentElement){
      const tx=clean(x);
      if(tx.length<120 && /Supervisor/i.test(tx)){
        x.classList.add("odcc-v026-legacy-hide");
      }
    }
  });
}

function relocateMainGrid(){
  const r=root();
  const status=q(".odcc-v026-status-grid",r);
  const grid=q(".odcc-v026-main-grid",r);
  if(status && grid){
    status.insertAdjacentElement("afterend",grid);
  }
}

function centerServices(){
  const r=root();
  const heads=qa("h2,h3",r);
  const h=heads.find(x=>clean(x).trim().toLowerCase()==="services");
  if(!h)return;

  let p=h;
  for(let i=0;i<5 && p;i++,p=p.parentElement){
    if(p.classList?.contains("panel") || p.classList?.contains("card") || p.tagName==="SECTION"){
      p.classList.add("odcc-v026-services-centered");
      return;
    }
  }
  if(h.parentElement) h.parentElement.classList.add("odcc-v026-services-centered");
}

function cleanupEmptyWrappers(){
  const r=root();
  qa("div",r).forEach(n=>{
    if(n.children.length===0 && clean(n)==="") return;
    if(n.classList.contains("odcc-v026-legacy-hide")) return;
    const visible=[...n.children].filter(c=>!c.classList.contains("odcc-v026-legacy-hide"));
    if(n.children.length>0 && visible.length===0){
      n.classList.add("odcc-v026-legacy-hide");
    }
  });
}

function run(){
  if(!document.body.classList.contains("odcc-v026")) return;
  relocateMainGrid();
  hideLegacyMetrics();
  hideDuplicateSupervisor();
  centerServices();
  cleanupEmptyWrappers();
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",()=>{run();setTimeout(run,600);},{once:true});
}else{
  run(); setTimeout(run,600);
}
})();