(function(){
"use strict";
function text(el){return (el&&el.textContent||"").replace(/\s+/g," ").trim();}
function rows(){
  let r=[...document.querySelectorAll(".service-card,.service-row")].filter(x=>!x.classList.contains("od33-service-row"));
  if(r.length)return r;
  const d=[...document.querySelectorAll("a,button")].filter(e=>/^Delete$/i.test(text(e)));
  return [...new Set(d.map(btn=>{
    let p=btn.parentElement;
    while(p&&p!==document.body){
      if(/\bEdit\b/i.test(text(p))&&/\bDelete\b/i.test(text(p)))return p;
      p=p.parentElement;
    }
    return null;
  }).filter(Boolean))];
}
function name(row,n){
  const e=row.querySelector(".od34a-service-text b,.service-name,.station-name,h3,h4,strong");
  return e&&text(e)?text(e):"service "+n;
}
function bind(){
  if(location.pathname!=="/services")return;
  rows().forEach((row,i)=>{
    // data-pos0: the service's place in the ensemble; rows are in display order.
    const zero=row.dataset.pos0!==undefined?Number(row.dataset.pos0):i, human=row.dataset.label||String(i+1);
    [...row.querySelectorAll("a,button")].filter(e=>/^Delete$/i.test(text(e))).forEach(btn=>{
      const clone=btn.cloneNode(true);
      if(clone.tagName==="A")clone.href="#";
      if(clone.tagName==="BUTTON")clone.type="button";
      btn.parentNode.replaceChild(clone,btn);
      clone.addEventListener("click",ev=>{
        ev.preventDefault(); ev.stopPropagation();
        if(!confirm("Delete service?\n\n"+name(row,human)+"\n\nThis removes service "+human+" from ODCC."))return;
        const f=document.createElement("form");
        f.method="post";
        f.action="/services/delete/"+zero;
        f.style.display="none";
        document.body.appendChild(f);
        f.submit();
      },true);
    });
  });
}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",bind,{once:true});else bind();
})();