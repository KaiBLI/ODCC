(function(){
"use strict";

const q=(s,r=document)=>r.querySelector(s);
const qa=(s,r=document)=>[...r.querySelectorAll(s)];
const t=n=>(n?.textContent||"").replace(/\s+/g," ").trim();

function root(){
  return q("main") || q(".main") || q(".content") || document.body;
}

function hideDuplicateSupervisor(){
  const r=root();
  const proGrid=q(".odcc-v026-status-grid",r);
  if(!proGrid)return;

  qa(".status-card, .panel, .card, section, div",r).forEach(n=>{
    if(proGrid.contains(n))return;
    if(n.closest(".odcc-v026-main-grid"))return;

    const tx=t(n);

    if(
      /^Supervisor\s+(ONLINE|RUNNING|READY)$/i.test(tx) ||
      /^Supervisor\s+ONLINE$/i.test(tx)
    ){
      n.classList.add("odcc-v026-legacy-hide");
      let p=n.parentElement;
      if(p && p.children.length===1 && t(p).length<80){
        p.classList.add("odcc-v026-legacy-hide");
      }
    }
  });
}

function forceLeftAlignment(){
  const r=root();
  r.style.maxWidth="none";
  r.style.width="100%";
  r.style.marginLeft="0";
  r.style.marginRight="0";

  [
    ".odcc-v026-topbar",
    ".odcc-v026-status-grid",
    ".odcc-v026-main-grid",
    ".odcc-v026-footer",
    ".odcc-v026-services-centered"
  ].forEach(sel=>{
    const n=q(sel,r);
    if(!n)return;
    n.style.maxWidth="none";
    n.style.width="100%";
    n.style.marginLeft="0";
    n.style.marginRight="0";
  });
}

function cleanup(){
  if(!document.body.classList.contains("odcc-v026"))return;
  forceLeftAlignment();
  hideDuplicateSupervisor();
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",()=>{
    cleanup();
    setTimeout(cleanup,500);
    setTimeout(cleanup,1500);
  },{once:true});
}else{
  cleanup();
  setTimeout(cleanup,500);
}
})();