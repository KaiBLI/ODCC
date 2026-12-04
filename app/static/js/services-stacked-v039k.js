
(function(){
"use strict";

function txt(el){
    return (el && el.textContent || "").replace(/\s+/g," ").trim();
}

function findServicesTable(){
    return [...document.querySelectorAll("table")].find(t=>{
        const h=[...t.querySelectorAll("thead th, tr:first-child th")]
          .map(txt).map(x=>x.toLowerCase());
        return h.includes("service") &&
               h.includes("service id") &&
               h.includes("bitrate") &&
               h.includes("encoder") &&
               h.includes("actions");
    }) || null;
}

function markServiceNumberBadge(serviceCell){
    if(!serviceCell) return;

    const direct=[...serviceCell.children];
    for(const el of direct){
        const t=txt(el);
        if(/^\d{1,2}$/.test(t)){
            const n=Number(t);
            if(n>=1 && n<=16){
                el.classList.add("od39k-service-number-badge");
            }
        }
    }

    /* Also catch one nested small numeric badge without touching service IDs */
    for(const el of serviceCell.querySelectorAll("div,span")){
        const t=txt(el);
        if(!/^\d{1,2}$/.test(t)) continue;
        const n=Number(t);
        if(n<1 || n>16) continue;

        const r=el.getBoundingClientRect();
        if(r.width>0 && r.width<=70 && r.height>0 && r.height<=70){
            el.classList.add("od39k-service-number-badge");
        }
    }
}

function apply(){
    if(location.pathname!=="/") return;

    const table=findServicesTable();
    if(!table) return;

    document.body.classList.add("od39k-dashboard");
    table.classList.add("od39f-fixed-services-table");

    for(const row of table.querySelectorAll("tbody tr")){
        const cells=[...row.children];
        markServiceNumberBadge(cells[1]);
    }
}

function init(){
    apply();

    const root=document.querySelector("main") || document.body;
    let pending=false;

    new MutationObserver(()=>{
        if(pending) return;
        pending=true;
        requestAnimationFrame(()=>{
            pending=false;
            apply();
        });
    }).observe(root,{childList:true,subtree:true});
}

if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded",init,{once:true});
}else{
    init();
}
})();
