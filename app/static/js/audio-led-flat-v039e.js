(function(){
"use strict";

function txt(el){
  return (el && el.textContent || "").replace(/\s+/g," ").trim();
}

function likelyLed(el){
  const r=el.getBoundingClientRect();
  return r.width >= 3 && r.width <= 18 && r.height >= 3 && r.height <= 16;
}

function markMeterRow(row){
  if(!row || row.nodeType!==1) return;

  const text=txt(row);
  if(!/^[LR]\b/.test(text)) return;

  const kids=[...row.querySelectorAll("span,div")];
  const leds=kids.filter(likelyLed);

  // Real VU rows contain many repeated LED blocks.
  if(leds.length < 8) return;

  row.classList.add("od39e-meter-row");

  // Find the smallest common parent holding most LED segments.
  let best=null;
  for(const el of kids){
    const count=[...el.querySelectorAll("span,div")].filter(likelyLed).length;
    if(count >= 8 && (!best || count < best.count)){
      best={el,count};
    }
  }
  if(best){
    best.el.classList.add("od39e-meter-track");
  }

  leds.forEach(el=>{
    // Do not mark text labels as LEDs.
    if(!txt(el)) el.classList.add("od39e-led");
  });

  [...row.querySelectorAll("span,div")].forEach(el=>{
    const t=txt(el);
    if(/^(?:-?\d+(?:\.\d+)?|-∞)\s*dB$/i.test(t)){
      el.classList.add("od39e-db");
    }
  });
}

function scan(root=document){
  const candidates=[...root.querySelectorAll("div,section,td")];
  candidates.forEach(el=>{
    const t=txt(el);
    if(/^[LR]\b/.test(t) && t.length < 180){
      markMeterRow(el);
    }
  });
}

function init(){
  scan(document);

  const target=document.querySelector("main") || document.body;
  if(!target) return;

  const observer=new MutationObserver(ms=>{
    for(const m of ms){
      m.addedNodes.forEach(n=>{
        if(n.nodeType!==1) return;
        markMeterRow(n);
        scan(n);
      });
    }
  });

  observer.observe(target,{childList:true,subtree:true});
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",init,{once:true});
}else{
  init();
}
})();