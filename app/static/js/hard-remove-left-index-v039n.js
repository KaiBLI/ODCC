
(function(){
"use strict";

function clean(s){
  return (s || "").replace(/\s+/g," ").trim().toLowerCase();
}

function findServicesTable(){
  for(const table of document.querySelectorAll("table")){
    const headers=[...table.querySelectorAll("thead th")].map(th=>clean(th.textContent));
    if(headers.includes("service") &&
       headers.includes("service id") &&
       headers.includes("bitrate") &&
       headers.includes("encoder") &&
       headers.includes("actions")){
      return table;
    }
  }
  return null;
}

function hardRemove(){
  const table=findServicesTable();
  if(!table) return;

  table.classList.add("od39n-services-table");
  table.dataset.od39n="1";

  // HEADER: physically remove the first "#" column.
  const hr=table.querySelector("thead tr");
  if(hr){
    const first=hr.firstElementChild;
    if(first && (clean(first.textContent)==="#" || clean(first.textContent)==="")){
      first.remove();
    }
  }

  // ROWS: physically remove first cell, but ONLY when it is the little
  // 01/02/03... index cell. Orange number remains because it is in Service cell.
  for(const row of table.querySelectorAll("tbody tr")){
    const first=row.firstElementChild;
    if(!first) continue;

    const value=(first.textContent || "").replace(/\s+/g,"").trim();

    // Strong recognition of the unwanted index cell:
    // 01, 02 ... 16 or 1..16. It must also be visually narrow.
    const n=parseInt(value,10);
    const looksIndex=/^\d{1,2}$/.test(value) && n>=1 && n<=16;

    if(looksIndex){
      first.remove();
    }
  }

  // Clear old fixed-column classes because column indexes have changed.
  for(const row of table.querySelectorAll("tbody tr")){
    [...row.children].forEach(cell=>{
      for(let i=1;i<=12;i++) cell.classList.remove("od39f-col-"+i);
    });
  }
}

function install(){
  hardRemove();

  // Multiple passes cover scripts that rebuild the table after page load.
  [50,150,300,600,1000,2000].forEach(ms=>setTimeout(hardRemove,ms));

  const root=document.body;
  let queued=false;
  new MutationObserver(()=>{
    if(queued) return;
    queued=true;
    requestAnimationFrame(()=>{
      queued=false;
      hardRemove();
    });
  }).observe(root,{childList:true,subtree:true});
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",install,{once:true});
}else{
  install();
}
})();
