
(function(){
"use strict";
function txt(el){return (el&&el.textContent||"").replace(/\s+/g," ").trim();}
function findTable(){
  return [...document.querySelectorAll("table")].find(t=>{
    const h=[...t.querySelectorAll("thead th, tr:first-child th")].map(txt).map(x=>x.toLowerCase());
    return h.includes("service") && h.includes("encoder") && h.includes("actions");
  }) || null;
}
function tagMeterRows(box){
  for(const el of box.querySelectorAll("div")){
    const t=txt(el);
    if(/^L\b/.test(t)||/^R\b/.test(t)){
      const bars=el.querySelectorAll('[class*="segment"],[class*="bar"],.od39e-led');
      if(bars.length>=3) el.classList.add("od39h-meter-row");
    }
    if(/^(READY|AUDIO|NO AUDIO|OFFLINE|ONLINE)\b/i.test(t) && t.length<60){
      el.classList.add("od39h-status-line");
    }
  }
}
function apply(){
  if(location.pathname!=="/") return;
  const table=findTable(); if(!table) return;
  table.classList.add("od39f-fixed-services-table");
  for(const row of table.querySelectorAll("tbody tr")){
    const cells=[...row.children];
    const encoder=cells[8];
    if(!encoder) continue;
    let box=[...encoder.children].find(el=>/READY|NO AUDIO|AUDIO|-?\d+(?:\.\d+)?\s*dB/i.test(txt(el)));
    if(!box) box=encoder.firstElementChild;
    if(!box) continue;
    box.classList.add("od39h-vu-box");
    tagMeterRows(box);
  }
}
function init(){
  apply();
  const main=document.querySelector("main")||document.body;
  let q=false;
  new MutationObserver(()=>{
    if(q) return;
    q=true;
    requestAnimationFrame(()=>{q=false;apply();});
  }).observe(main,{childList:true,subtree:true,characterData:true});
}
if(document.readyState==="loading") document.addEventListener("DOMContentLoaded",init,{once:true}); else init();
})();
