(function(){
"use strict";

function text(el){
  return (el && el.textContent || "").replace(/\s+/g," ").trim();
}

function findServiceRows(){
  // Prefer the new professional Service Manager rows.
  let rows=[...document.querySelectorAll(".service-card,.service-row")]
    .filter(r=>!r.classList.contains("od33-service-row"));

  if(rows.length) return rows;

  // v0.34a layout fallback: rows inside the service-list/table container.
  const manager=document.querySelector(".service-list,.od34a-manager,.od34a-table-head");
  if(manager){
    const parent=manager.closest(".panel,section,main") || document;
    rows=[...parent.querySelectorAll("tr,.service-card,.service-row")];
  }

  // Last fallback: any container with an Edit and Delete button.
  if(!rows.length){
    const dels=[...document.querySelectorAll("a,button,input[type=button],input[type=submit]")]
      .filter(e=>/^Delete$/i.test(text(e)));
    rows=dels.map(d=>{
      let p=d.parentElement;
      while(p && p!==document.body){
        const t=text(p);
        if(/\bEdit\b/i.test(t) && /\bDelete\b/i.test(t)) return p;
        p=p.parentElement;
      }
      return null;
    }).filter(Boolean);
  }

  return [...new Set(rows)];
}

function serviceName(row,index){
  const preferred=row.querySelector(".od34a-service-text b,.service-name,.station-name,h3,h4,strong");
  if(preferred && text(preferred)) return text(preferred);

  const leaves=[...row.querySelectorAll("b,strong,span,div")]
    .filter(e=>e.children.length===0)
    .map(text)
    .filter(Boolean)
    .filter(t=>!/^(READY|NO AUDIO|CHECKING|WAITING|Edit|Delete)$/i.test(t))
    .filter(t=>!/\b(kbps|EEP|PTY|LANG|Nederlands|Popmuziek|Folk|Oldies)\b/i.test(t))
    .filter(t=>!/^0\d$/.test(t))
    .filter(t=>!/^0x[0-9a-f]+$/i.test(t));

  return leaves[0] || ("service "+index);
}

function postDelete(index,name,button){
  if(!confirm("Service verwijderen?\n\n"+name+"\n\nDit verwijdert service "+index+" uit ODCC.")){
    return;
  }

  button.disabled=true;
  button.style.opacity=".55";

  const form=document.createElement("form");
  form.method="post";
  form.action="/services/delete/"+index;
  form.style.display="none";
  document.body.appendChild(form);
  form.submit();
}

function bind(){
  if(location.pathname!=="/services") return;

  const rows=findServiceRows();

  rows.forEach((row,i)=>{
    const index=i+1;

    const dels=[...row.querySelectorAll("a,button,input[type=button],input[type=submit]")]
      .filter(e=>/^Delete$/i.test(text(e)));

    dels.forEach(btn=>{
      if(btn.dataset.odccDeleteFixed==="1") return;
      btn.dataset.odccDeleteFixed="1";

      // Neutralise old href/form behaviour. We use the real POST route explicitly.
      if(btn.tagName==="A"){
        btn.setAttribute("href","#");
        btn.removeAttribute("target");
      }
      if(btn.tagName==="BUTTON"){
        btn.type="button";
      }

      btn.addEventListener("click",function(ev){
        ev.preventDefault();
        ev.stopImmediatePropagation();
        postDelete(index,serviceName(row,index),btn);
      },true);
    });
  });
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",bind,{once:true});
}else{
  bind();
}
})();
