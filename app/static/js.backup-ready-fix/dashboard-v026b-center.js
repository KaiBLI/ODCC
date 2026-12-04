(function(){
"use strict";

function text(n){return (n?.textContent||"").replace(/\s+/g," ").trim();}

function hideStrayOldTopCards(){
  const proGrid=document.querySelector(".odcc-v026-status-grid");
  if(!proGrid)return;

  const root=document.querySelector("main") || document.querySelector(".main") || document.querySelector(".content");
  if(!root)return;

  const names=[/ODR-DabMux/i,/AudioEnc/i,/PAD\s*\/\s*SLS/i,/Supervisor/i];

  [...root.querySelectorAll(".status-card")].forEach(card=>{
    if(proGrid.contains(card))return;
    const t=text(card);
    if(names.some(r=>r.test(t))){
      let wrap=card.parentElement;
      if(wrap && wrap.tagName==="A") wrap.classList.add("odcc-v026-old-top-hidden");
      else card.classList.add("odcc-v026-old-top-hidden");
    }
  });
}

function normalizeRoot(){
  const root=document.querySelector("main") || document.querySelector(".main") || document.querySelector(".content");
  if(!root)return;
  root.style.maxWidth="none";
  root.style.width="100%";
  root.style.minWidth="0";
  root.style.boxSizing="border-box";
}

function init(){
  if(!document.body.classList.contains("odcc-v026"))return;
  normalizeRoot();
  hideStrayOldTopCards();
  setTimeout(hideStrayOldTopCards,500);
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",init,{once:true});
}else{
  init();
}
})();