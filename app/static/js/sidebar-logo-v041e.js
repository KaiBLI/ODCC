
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

function findSidebar(dash){
    let n=dash;
    while(n && n!==document.body){
        const r=n.getBoundingClientRect();
        const t=text(n);

        if(
            r.left <= 30 &&
            r.width >= 160 &&
            r.width <= 340 &&
            r.height >= 500 &&
            /\bDashboard\b/i.test(t) &&
            /\bMultiplex\b/i.test(t) &&
            /\bServices\b/i.test(t) &&
            /\bAbout\b/i.test(t)
        ){
            return n;
        }
        n=n.parentElement;
    }
    return null;
}

function directChildUnder(parent, el){
    let n=el;
    while(n && n.parentElement!==parent){
        n=n.parentElement;
    }
    return n && n.parentElement===parent ? n : null;
}

function removeOldStuff(sidebar, dash){
    const dashTop=dash.getBoundingClientRect().top;

    // Remove prior logo wrappers anywhere.
    document.querySelectorAll(
        ".od41-logo-wrap,.od41a-sidebar-logo,"+
        "#odcc-sidebar-logo-v041b,#odcc-sidebar-logo-v041c,"+
        "#odcc-sidebar-brand-v041d"
    ).forEach(el=>el.remove());

    // Remove any loose ODCC logo image not inside our definitive wrapper.
    document.querySelectorAll('img[src*="odcc-logo"]').forEach(img=>{
        if(img.closest("#odcc-brand-v041e")) return;
        const wrap=img.closest("div,header,section") || img;
        if(sidebar.contains(wrap)) wrap.remove();
    });

    // Hide/remove every compact visual block above the Dashboard item.
    // This catches the original "OpenDAB / Control Center" branding even
    // when the words are split across nested spans.
    [...sidebar.children].forEach(ch=>{
        if(ch.id==="odcc-brand-v041e") return;

        const r=ch.getBoundingClientRect();
        const t=text(ch);

        if(r.bottom <= dashTop - 8){
            // Keep no legacy branding above Dashboard.
            ch.classList.add("od41e-hide");
        }

        // Extra detection for old branding containers.
        if(
            /Open\s*DAB/i.test(t) &&
            /Control\s*Center/i.test(t) &&
            !/\bDashboard\b/i.test(t)
        ){
            ch.classList.add("od41e-hide");
        }
    });

    // Also hide nested branding elements in the top zone.
    const sr=sidebar.getBoundingClientRect();
    [...sidebar.querySelectorAll("div,header,section")].forEach(el=>{
        if(el.id==="odcc-brand-v041e") return;

        const r=el.getBoundingClientRect();
        const t=text(el);

        const topZone = r.top >= sr.top && r.bottom < dashTop - 6;
        const brandText =
            (/Open/i.test(t) && /DAB/i.test(t) && /Control\s*Center/i.test(t));

        if((topZone && r.height < 180) || (brandText && !/\bDashboard\b/i.test(t))){
            el.classList.add("od41e-hide");
        }
    });
}

function installBrand(sidebar, dash){
    let brand=document.getElementById("odcc-brand-v041e");
    if(!brand){
        brand=document.createElement("div");
        brand.id="odcc-brand-v041e";
        brand.innerHTML=
          '<img src="/static/img/odcc-logo.png?v=041e" '+
          'alt="ODCC OpenDAB Control Center">';
    }

    // Place directly before the top-level child containing Dashboard.
    const menuTop=directChildUnder(sidebar,dash);
    if(menuTop){
        sidebar.insertBefore(brand, menuTop);
    }else{
        sidebar.insertBefore(brand, sidebar.firstChild);
    }
}

function apply(){
    const dash=findDashboardLink();
    if(!dash) return;

    const sidebar=findSidebar(dash);
    if(!sidebar) return;

    removeOldStuff(sidebar,dash);
    installBrand(sidebar,dash);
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
