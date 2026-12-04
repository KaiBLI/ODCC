(function(){
"use strict";
function text(el){return (el&&el.textContent||"").replace(/\s+/g," ").trim();}
function findTable(){
  return [...document.querySelectorAll("table")].find(table=>{
    const h=[...table.querySelectorAll("thead th, tr:first-child th")].map(text).map(x=>x.toLowerCase());
    return h.includes("service")&&h.includes("service id")&&h.includes("bitrate")&&h.includes("encoder")&&h.includes("actions");
  })||null;
}
function apply(){
  if(location.pathname!=="/") return;
  const table=findTable(); if(!table) return;
  table.classList.add("od39f-fixed-services-table");
  [...table.querySelectorAll("tbody tr")].forEach(row=>{
    row.classList.add("od39f-fixed-service-row");
    [...row.children].forEach((c,i)=>c.classList.add("od39f-col-"+(i+1)));
  });
}
function init(){
  apply();
  const main=document.querySelector("main")||document.body;
  if(!main) return;
  new MutationObserver(apply).observe(main,{childList:true,subtree:true});
}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",init,{once:true});else init();
})();