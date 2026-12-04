
(function(){
"use strict";

function visibleText(el){
    return (el && (el.innerText || el.textContent) || "")
        .replace(/\s+/g," ").trim();
}

function findDashboardLink(){
    const links=[...document.querySelectorAll("a")];
    return links.find(a => /\bDashboard\b/i.test(visibleText(a))) || null;
}

function findSidebar(){
    const dash=findDashboardLink();
    if(!dash) return null;

    let node=dash.parentElement;
    while(node && node !== document.body){
        const text=visibleText(node);
        const rect=node.getBoundingClientRect();

        const hasMenu =
            /\bDashboard\b/i.test(text) &&
            /\bMultiplex\b/i.test(text) &&
            /\bServices\b/i.test(text) &&
            /\bAbout\b/i.test(text);

        const looksLeft =
            rect.left < 40 &&
            rect.width >= 150 &&
            rect.width <= 330 &&
            rect.height > 400;

        if(hasMenu && looksLeft) return node;
        node=node.parentElement;
    }
    return null;
}

function removeAccidentalOldLogos(sidebar){
    document.querySelectorAll(
        ".od41-logo-wrap,.od41a-sidebar-logo,#odcc-sidebar-logo-v041b"
    ).forEach(el=>{
        if(el.id==="odcc-sidebar-logo-v041b" && sidebar && sidebar.contains(el)) return;
        el.remove();
    });

    // Also remove loose logo IMG elements created by earlier fixes
    document.querySelectorAll('img[src*="odcc-logo.png"]').forEach(img=>{
        if(sidebar && sidebar.contains(img)) return;
        const wrap=img.closest("div,header,section") || img;
        wrap.remove();
    });
}

function removeOldTextBrand(sidebar){
    if(!sidebar) return;

    const candidates=[...sidebar.querySelectorAll("div,header,section")];
    for(const el of candidates){
        if(el.id==="odcc-sidebar-logo-v041b") continue;

        const txt=visibleText(el);
        if(!txt) continue;

        // Only a compact branding block; don't touch the whole sidebar.
        const hasBrand =
            /Open\s*DAB/i.test(txt) &&
            /Control\s*Center/i.test(txt);

        const hasMenuWords =
            /\bDashboard\b/i.test(txt) ||
            /\bMultiplex\b/i.test(txt) ||
            /\bServices\b/i.test(txt);

        if(hasBrand && !hasMenuWords && txt.length < 100){
            el.remove();
            break;
        }
    }
}

function insertLogo(sidebar){
    if(!sidebar) return;

    let logo=document.getElementById("odcc-sidebar-logo-v041b");
    if(!logo){
        logo=document.createElement("div");
        logo.id="odcc-sidebar-logo-v041b";
        logo.innerHTML='<img src="/static/img/odcc-logo.png?v=041b" alt="ODCC OpenDAB Control Center">';
    }

    // Put it at the very top of the sidebar.
    if(sidebar.firstElementChild !== logo){
        sidebar.insertBefore(logo, sidebar.firstChild);
    }
}

function apply(){
    const sidebar=findSidebar();
    if(!sidebar) return;

    removeAccidentalOldLogos(sidebar);
    removeOldTextBrand(sidebar);
    insertLogo(sidebar);
}

function init(){
    apply();

    [100,300,700,1500].forEach(ms=>setTimeout(apply,ms));

    let queued=false;
    new MutationObserver(()=>{
        if(queued) return;
        queued=true;
        requestAnimationFrame(()=>{
            queued=false;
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
