
(function(){
"use strict";

function txt(el){return (el && el.textContent || "").trim();}

function firstMatch(root,selectors){
  for(const s of selectors){
    const el=root.querySelector(s);
    if(el) return el;
  }
  return null;
}

function findServiceCards(){
  let cards=[...document.querySelectorAll(".service-card")];
  if(!cards.length) cards=[...document.querySelectorAll(".service-row")];
  return cards.filter(c=>!c.classList.contains("od33-service-row"));
}

function parseService(card,index){
  const logo=firstMatch(card,[
    ".service-logo",".odcc31f-number-badge",".logo",".station-logo"
  ]);

  const meter=firstMatch(card,[
    ".service-vu",".odcc31-vu",".service-audio-meter",
    "[class*='audio-meter']","[class*='vu']"
  ]);

  const ready=firstMatch(card,[
    ".odcc31f-ready",".odcc-ready-live",".ready-dot",".encoder-state"
  ]) || [...card.querySelectorAll("span,div,small,b")].find(
    e=>/\b(READY|NO AUDIO|CHECKING)\b/i.test(txt(e)) && txt(e).length<30
  );

  const edit=[...card.querySelectorAll("a,button")].find(e=>/^Edit$/i.test(txt(e)) || /edit/i.test(e.getAttribute("href")||""));
  const del=[...card.querySelectorAll("a,button")].find(e=>/^Delete$/i.test(txt(e)) || /delete/i.test(e.getAttribute("href")||""));

  const texts=[...card.querySelectorAll("b,span,div")].filter(e=>{
    const t=txt(e);
    return t && e.children.length===0;
  });

  const name=texts.find(e=>{
    const t=txt(e);
    return t &&
      !/READY|NO AUDIO|CHECKING|kbps|EEP|ZMQ|PTY|LANG|Service ID|LIVE|AUDIO/i.test(t) &&
      t.length<40;
  });

  const sid=texts.find(e=>/0x[0-9a-f]+/i.test(txt(e)));
  const bitrate=texts.find(e=>/\b\d+\s*kbps\b/i.test(txt(e)));
  const eep=texts.find(e=>/\bEEP\s*\d/i.test(txt(e)));
  const zmq=texts.find(e=>/\bZMQ\s*\d+/i.test(txt(e)));
  const pty=texts.find(e=>/\bPTY\s*\d+/i.test(txt(e)));
  const lang=texts.find(e=>/\bLANG\s*\d+/i.test(txt(e)));

  // A line marked data-component-role (secondary component, or on-air hours) replaces
  // the plain service ID under the name.
  const role=card.querySelector("[data-component-role]");

  return {logo,meter,ready,edit,del,name,sid,bitrate,eep,zmq,pty,lang,index,role};
}

function cell(cls){
  const d=document.createElement("div");
  d.className=cls;
  return d;
}

function move(el,parent){
  if(el) parent.appendChild(el);
}

function rebuildCard(card,index){
  if(card.dataset.od34aDone==="1") return;
  const d=parseService(card,index);

  // keep original elements, just rearrange; this preserves live VU/READY scripts
  const all=[...card.children];
  all.forEach(e=>e.classList.add("od34a-hidden"));

  // The server's number (8, 8.1, 8.2 for a secondary): see core/service_list.py.
  const num=cell("od34a-num"); num.textContent=card.dataset.label || String(index).padStart(2,"0");

  const svc=cell("od34a-service-cell");
  if(d.logo){d.logo.classList.remove("od34a-hidden");svc.appendChild(d.logo);}
  const serviceText=cell("od34a-service-text");
  const nb=document.createElement("b");
  nb.textContent=d.name ? txt(d.name) : "Service "+index;
  const ns=document.createElement("span");
  // The service ID has its own column; the plain line under the name is the short label.
  ns.textContent=d.role ? txt(d.role) : ("sid" in card.dataset ? card.dataset.shortlabel || "" : (d.sid ? txt(d.sid) : ""));
  serviceText.append(nb,ns);
  svc.appendChild(serviceText);

  const vu=cell("od34a-vu-cell");
  if(d.meter){d.meter.classList.remove("od34a-hidden");vu.appendChild(d.meter);}
  else vu.textContent="—";

  function chip(el,fallback,col,value){
    const c=cell("od34a-chip-cell od34a-col-"+col);
    const b=document.createElement("span");
    b.className="od34a-chip";
    b.textContent=value!==undefined && value!=="" ? value
      : (el ? txt(el).replace(/^.*?\s+(?=\d|[A-Za-z])/,"") : fallback);
    c.appendChild(b);return c;
  }

  // Values the server put on the card (data-*) come first; the scraped text is the fallback.
  const ds=card.dataset;
  // A secondary component shares its primary's service ID: a dash, as on the dashboard.
  const sid=chip(null,"—","sid",ds.sid);
  const bitrate=chip(d.bitrate,"—","bitrate");
  const mode=chip(null,"—","mode",ds.mode);
  if(ds.mode) mode.firstChild.classList.add("od-mode","od-mode-"+(ds.mode==="DAB"?"dab":"dabplus"));
  const eep=chip(d.eep,"—","protection",ds.protection);
  const pty=chip(ds.pos ? null : d.pty,"—","pty",ds.pty);
  const lang=chip(ds.pos ? null : d.lang,"—","lang",ds.lang); lang.classList.add("od34a-lang-cell");

  const state=cell("od34a-state");
  if(d.ready){d.ready.classList.remove("od34a-hidden");state.appendChild(d.ready);}
  else state.textContent="—";

  const actions=cell("od34a-actions");
  [d.edit,d.del].forEach(el=>{
    if(el){el.classList.remove("od34a-hidden");actions.appendChild(el);}
  });

  card.append(num,svc,sid,vu,bitrate,mode,eep,pty,lang,state,actions);
  card.dataset.od34aDone="1";
}

function makeHeader(list){
  if(document.querySelector(".od34a-table-head")) return;
  const h=document.createElement("div");
  h.className="od34a-table-head";
  h.innerHTML="<span>#</span><span>Service</span><span class='od34a-sid-head'>Service ID</span><span>Audio</span><span>Bitrate</span><span>Type</span><span>EEP/UEP</span><span class='od34a-pty-head'>PTY</span><span class='od34a-lang-head'>Lang</span><span>Status</span><span>Actions</span>";
  list.parentNode.insertBefore(h,list);
}

function findList(cards){
  if(!cards.length)return null;
  return cards[0].parentElement;
}

function findManager(list){
  if(!list)return null;
  let p=list.parentElement;
  while(p && p!==document.body){
    if(p.classList.contains("panel") || p.classList.contains("card") || p.tagName==="SECTION") return p;
    p=p.parentElement;
  }
  return list.parentElement;
}

function init(){
  if(location.pathname!=="/services") return;
  document.body.classList.add("od34a-services");

  const cards=findServiceCards();
  if(!cards.length)return;

  const list=findList(cards);
  list.classList.add("service-list");

  const manager=findManager(list);
  if(manager){
    manager.classList.add("od34a-manager");
    const head=manager.querySelector(".panel-head,.card-head,h2");
    if(head){
      if(head.tagName==="H2"){
        const wrap=document.createElement("div");
        wrap.className="od34a-manager-head";
        head.parentNode.insertBefore(wrap,head);
        wrap.appendChild(head);
        const add=[...manager.querySelectorAll("a,button")].find(e=>/Add Service/i.test(txt(e)));
        if(add)wrap.appendChild(add);
      }else head.classList.add("od34a-manager-head");
    }
  }

  makeHeader(list);
  cards.forEach((c,i)=>rebuildCard(c,i+1));
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",init,{once:true});
}else init();
})();
