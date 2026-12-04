
(function(){
"use strict";

function text(el){
    return ((el && (el.innerText || el.textContent)) || "")
        .replace(/\s+/g," ").trim();
}

function findDashboardLink(){
    return [...document.querySelectorAll("a")]
        .find(a => /\bDashboard\b/i.test(text(a))) || null;
}

function findSidebar(){
    const dash=findDashboardLink();
    if(!dash) return null;

    let el=dash.parentElement;
    while(el && el!==document.body){
        const t=text(el);
        const r=el.getBoundingClientRect();

        if(
            /\bDashboard\b/i.test(t) &&
            /\bMultiplex\b/i.test(t) &&
            /\bServices\b/i.test(t) &&
            /\bAbout\b/i.test(t) &&
            r.left < 40 &&
            r.width >= 150 &&
            r.width <= 330 &&
            r.height > 400
        ){
            return el;
        }
        el=el.parentElement;
    }
    return null;
}

function removeOldLogoInstances(sidebar){
    // Remove older wrapper elements completely.
    document.querySelectorAll(
        ".od41-logo-wrap,.od41a-sidebar-logo,#odcc-sidebar-logo-v041b"
    ).forEach(el => el.remove());

    // Remove loose old logo images outside the active sidebar logo.
    document.querySelectorAll('img[src*="odcc-logo"]').forEach(img=>{
        if(img.closest("#odcc-sidebar-logo-v041c")) return;
        const wrap=img.closest("div,header,section") || img;
        wrap.remove();
    });
}

function hideOldTextBrand(sidebar){
    if(!sidebar) return;

    const nodes=[...sidebar.querySelectorAll("div,header,section")];

    for(const el of nodes){
        if(el.id==="odcc-sidebar-logo-v041c") continue;

        const t=text(el);
        if(!t) continue;

        const brand =
            /Open\s*DAB/i.test(t) &&
            /Control\s*Center/i.test(t);

        const menu =
            /\bDashboard\b/i.test(t) ||
            /\bMultiplex\b/i.test(t) ||
            /\bServices\b/i.test(t);

        // This targets only the compact old logo/text block above the menu.
        if(brand && !menu && t.length < 120){
            el.classList.add("od41c-old-brand-hidden");
        }
    }
}

function addLogo(sidebar){
    if(!sidebar) return;

    let wrap=document.getElementById("odcc-sidebar-logo-v041c");

    if(!wrap){
        wrap=document.createElement("div");
        wrap.id="odcc-sidebar-logo-v041c";
        wrap.innerHTML=
          '<img src="/static/img/odcc-logo-transparent.png?v=041c" ' +
          'alt="ODCC OpenDAB Control Center">';
    }

    // Always place at the very top of the sidebar.
    if(sidebar.firstElementChild !== wrap){
        sidebar.insertBefore(wrap, sidebar.firstChild);
    }
}

function apply(){
    const sidebar=findSidebar();
    if(!sidebar) return;

    removeOldLogoInstances(sidebar);
    hideOldTextBrand(sidebar);
    addLogo(sidebar);
}

function init(){
    apply();
    [100,250,500,1000,2000].forEach(ms=>setTimeout(apply,ms));

    let busy=false;
    new MutationObserver(()=>{
        if(busy) return;
        busy=true;
        requestAnimationFrame(()=>{
            busy=false;
            apply();
        });
    }).observe(document.body,{childList:true,subtree:true});
}

if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded",init,{once:true});
}else{
    init();
}
})();
