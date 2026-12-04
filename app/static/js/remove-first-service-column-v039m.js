
(function(){
"use strict";

function norm(s){
    return (s || "").replace(/\s+/g, " ").trim().toLowerCase();
}

function findServicesTable(){
    const tables = [...document.querySelectorAll("table")];
    return tables.find(table => {
        const headers = [...table.querySelectorAll("thead th")]
            .map(th => norm(th.textContent));
        return headers.includes("service") &&
               headers.includes("service id") &&
               headers.includes("bitrate") &&
               headers.includes("encoder") &&
               headers.includes("actions");
    }) || null;
}

function removeFirstColumn(){
    if(location.pathname !== "/") return;

    const table = findServicesTable();
    if(!table) return;

    table.classList.add("od39m-first-column-removed");

    // Remove first header cell (#)
    const headerRow = table.querySelector("thead tr");
    if(headerRow && headerRow.children.length >= 10){
        const first = headerRow.children[0];
        if(first && (norm(first.textContent) === "#" || norm(first.textContent) === "")){
            first.remove();
        }
    }

    // Remove ONLY first cell of each row: 01 / 02 / 03 ...
    // Orange service-number badge is in the next Service cell and is untouched.
    table.querySelectorAll("tbody tr").forEach(row => {
        if(row.children.length >= 10){
            const first = row.children[0];
            const t = (first.textContent || "").replace(/\s+/g,"").trim();

            if(/^\d{1,2}$/.test(t)){
                first.remove();
            }
        }
    });

    // Remove old classes that can force stale 10-column geometry.
    table.querySelectorAll("tbody tr").forEach(row => {
        [...row.children].forEach(cell => {
            for(let i=1;i<=10;i++){
                cell.classList.remove("od39f-col-"+i);
            }
        });
    });
}

function init(){
    removeFirstColumn();

    const root = document.querySelector("main") || document.body;
    let queued = false;

    const obs = new MutationObserver(() => {
        if(queued) return;
        queued = true;
        requestAnimationFrame(() => {
            queued = false;
            removeFirstColumn();
        });
    });

    obs.observe(root, {childList:true, subtree:true});
}

if(document.readyState === "loading"){
    document.addEventListener("DOMContentLoaded", init, {once:true});
}else{
    init();
}
})();
