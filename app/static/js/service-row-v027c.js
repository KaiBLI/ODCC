(function(){
"use strict";

const qa=(s,r=document)=>[...r.querySelectorAll(s)];

function text(n){
  return (n?.textContent||"").replace(/\s+/g," ").trim();
}

function looksLikeAudio(el){
  if(!el) return false;
  const c=(el.className||"").toString().toLowerCase();
  const t=text(el);
  return c.includes("audio-meter") ||
         c.includes("dashboard-audio") ||
         (/\bL\b/.test(t) && /\bR\b/.test(t) && /dB/i.test(t));
}

function looksLikeMeta(el){
  if(!el) return false;
  const c=(el.className||"").toString().toLowerCase();
  const t=text(el);
  return c.includes("metadata") ||
         c.includes("dashboard-pad") ||
         /\bAUTO\b|\bMANUAL\b/.test(t) ||
         /\bPAD\b/.test(t) && /\bMETA/i.test(t);
}

function moveCanonical(row, slot, matcher){
  if(!slot) return;

  const candidates = qa(":scope > *", row).filter(el => el !== slot && matcher(el));

  // If slot already contains the correct widget, keep it.
  const existing = qa("*", slot).find(matcher);
  if(existing){
    // hide external duplicates
    candidates.forEach(x=>x.classList.add("odcc-v027c-duplicate"));
    return;
  }

  if(candidates.length){
    const chosen=candidates[0];
    slot.appendChild(chosen);
    candidates.slice(1).forEach(x=>x.classList.add("odcc-v027c-duplicate"));
  }
}

function fixRows(){
  qa(".pro-service-row").forEach(row=>{
    const audioSlot=row.querySelector(".pro-audio-slot");
    const metaSlot=row.querySelector(".pro-meta-slot");

    moveCanonical(row,audioSlot,looksLikeAudio);
    moveCanonical(row,metaSlot,looksLikeMeta);

    // Some older scripts append widgets one wrapper deeper.
    qa(":scope > div",row).forEach(wrapper=>{
      if(wrapper===audioSlot || wrapper===metaSlot) return;

      if(looksLikeAudio(wrapper) && !audioSlot.contains(wrapper)){
        if(!audioSlot.children.length) audioSlot.appendChild(wrapper);
        else wrapper.classList.add("odcc-v027c-duplicate");
      }

      if(looksLikeMeta(wrapper) && !metaSlot.contains(wrapper)){
        if(!metaSlot.children.length) metaSlot.appendChild(wrapper);
        else wrapper.classList.add("odcc-v027c-duplicate");
      }
    });
  });
}

function init(){
  fixRows();
  setTimeout(fixRows,500);
  setTimeout(fixRows,1500);
  setInterval(fixRows,5000);
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",init,{once:true});
}else{
  init();
}
})();