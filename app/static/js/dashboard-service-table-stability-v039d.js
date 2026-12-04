(function(){
"use strict";

function t(el){
  return (el && el.textContent || "").replace(/\s+/g," ").trim();
}

function markDbValues(box){
  [...box.querySelectorAll("span,div,b,strong")].forEach(el=>{
    if(el.children.length) return;
    const s=t(el);
    if(/^(?:-?\d+(?:\.\d+)?|-∞|∞)\s*dB$/i.test(s)){
      el.classList.add("od39d-db-value");
    }
  });
}

function markRow(row){
  if(!row || row.nodeType!==1) return;

  const txt=t(row);
  if(!/\bEncoder\s*\d+\b/i.test(txt)) return;
  if(!/\bAUDIO\b|\bNO AUDIO\b/i.test(txt)) return;

  row.classList.add("od39d-service-row");

  // Find the smallest element containing Encoder N plus AUDIO/NO AUDIO.
  let candidates=[...row.querySelectorAll("div,section,article")].filter(el=>{
    const s=t(el);
    return /\bEncoder\s*\d+\b/i.test(s) &&
           (/\bAUDIO\b/i.test(s) || /\bNO AUDIO\b/i.test(s)) &&
           s.length < 400;
  });

  candidates.sort((a,b)=>a.querySelectorAll("*").length-b.querySelectorAll("*").length);
  const box=candidates[0];

  if(box){
    box.classList.add("od39d-encoder-box");
    markDbValues(box);
  }

  const buttons=[...row.querySelectorAll("button,a")];
  if(buttons.length){
    const parent=buttons[buttons.length-1].parentElement;
    if(parent) parent.classList.add("od39d-actions");
  }
}

function scan(root=document){
  const candidates=[
    ...root.querySelectorAll?.(
      "tr,.service-row,.od33-service-row,.service-card,[class*='service-row']"
    ) || []
  ];
  candidates.forEach(markRow);
}

/*
 * Dashboard rewrites service rows while updating VU/status.
 * MutationObserver runs immediately after those DOM mutations, before the
 * browser paints the next frame, so the fixed layout classes are restored
 * without the visible 1-2 second jump caused by v0.39c's timer.
 */
function observe(){
  scan(document);

  const main=document.querySelector("main") || document.body;
  if(!main) return;

  const observer=new MutationObserver(mutations=>{
    for(const m of mutations){
      if(m.type==="childList"){
        m.addedNodes.forEach(node=>{
          if(node.nodeType!==1) return;
          markRow(node);
          scan(node);
        });
      }else if(m.type==="characterData"){
        const row=m.target.parentElement &&
          m.target.parentElement.closest(
            "tr,.service-row,.od33-service-row,.service-card,[class*='service-row']"
          );
        if(row) markRow(row);
      }
    }
  });

  observer.observe(main,{
    childList:true,
    subtree:true,
    characterData:true
  });
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",observe,{once:true});
}else{
  observe();
}
})();