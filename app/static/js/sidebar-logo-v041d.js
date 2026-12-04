
(function(){
"use strict";

function txt(el){
    return ((el && (el.innerText || el.textContent)) || "")
        .replace(/\s+/g," ").trim();
}

function findDashboardLink(){
    return [...document.querySelectorAll("a")]
        .find(a => /\bDashboard\b/i.test(txt(a))) || null;
}

function findSidebar(){
    const dash=findDashboardLink();
    if(!dash) return null;

    let n=dash;
    while(n && n!==document.body){
        const r=n.getBoundingClientRect();
        const t=txt(n);

        if(
            r.left <= 30 &&
            r.width >= 160 &&
            r.width <= 330 &&
            r.height >= 500 &&
            /\bDashboard\b/i.test(t) &&
            /\bMultiplex\b/i.test(t) &&
            /\bServices\b/i.test(t)
        ){
            return n;
        }
        n=n.parentElement;
    }
    return null;
}

function hideOldBrand(sidebar){
    if(!sidebar) return;

    // Remove all old logo wrappers.
    sidebar.querySelectorAll(
        ".od41-logo-wrap,.od41a-sidebar-logo,#odcc-sidebar-logo-v041b,#odcc-sidebar-logo-v041c"
    ).forEach(el => el.remove());

    // Hide any compact element in the upper sidebar containing old text branding.
    const sr=sidebar.getBoundingClientRect();

    [...sidebar.querySelectorAll("*")].forEach(el=>{
        if(el.id==="odcc-sidebar-brand-v041d") return;

        const r=el.getBoundingClientRect();
        const t=txt(el);

        const isTopArea =
            r.top >= sr.top &&
            r.top < sr.top + 180 &&
            r.left >= sr.left &&
            r.right <= sr.right + 5;

        const isOldBrand =
            /Open\s*DAB/i.test(t) &&
            /Control\s*Center/i.test(t);

        const containsMenu =
            /\bDashboard\b/i.test(t) ||
            /\bMultiplex\b/i.test(t) ||
            /\bServices\b/i.test(t);

        if(isTopArea && isOldBrand && !containsMenu){
            el.classList.add("od41d-remove-old-brand");
        }
    });

    // If text is split into separate elements, hide the nearest compact common parent.
    const leaves=[...sidebar.querySelectorAll("*")].filter(el=>el.children.length===0);
    const openLeaf=leaves.find(el=>/Open\s*DAB/i.test(txt(el)));
    const ccLeaf=leaves.find(el=>/Control\s*Center/i.test(txt(el)));

    if(openLeaf && ccLeaf){
        let p=openLeaf.parentElement;
        while(p && p!==sidebar){
            if(p.contains(ccLeaf)){
                const r=p.getBoundingClientRect();
                if(r.height < 160){
                    p.classList.add("od41d-remove-old-brand");
                }
                break;
            }
            p=p.parentElement;
        }
    }
}

function removeLooseLogoImages(sidebar){
    document.querySelectorAll('img[src*="odcc-logo"]').forEach(img=>{
        if(img.closest("#odcc-sidebar-brand-v041d")) return;

        // Remove accidental images outside the definitive wrapper.
        const p=img.closest("div,header,section") || img;
        p.remove();
    });
}

function installLogo(sidebar){
    if(!sidebar) return;

    let wrap=document.getElementById("odcc-sidebar-brand-v041d");
    if(!wrap){
        wrap=document.createElement("div");
        wrap.id="odcc-sidebar-brand-v041d";
        wrap.innerHTML=
          '<img src="/static/img/odcc-logo-transparent.png?v=041d" ' +
          'alt="ODCC OpenDAB Control Center">';
    }

    // Put logo at top of sidebar, exactly where old branding was.
    if(sidebar.firstElementChild !== wrap){
        sidebar.insertBefore(wrap, sidebar.firstChild);
    }
}

function apply(){
    const sidebar=findSidebar();
    if(!sidebar) return;

    hideOldBrand(sidebar);
    removeLooseLogoImages(sidebar);
    installLogo(sidebar);
}

function init(){
    apply();

    [80,200,500,1000,2000].forEach(ms=>setTimeout(apply,ms));

    let pending=false;
    const obs=new MutationObserver(()=>{
        if(pending) return;
        pending=true;
        requestAnimationFrame(()=>{
            pending=false;
            apply();
        });
    });

    obs.observe(document.body,{childList:true,subtree:true});
}

if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded",init,{once:true});
}else{
    init();
}
})();
