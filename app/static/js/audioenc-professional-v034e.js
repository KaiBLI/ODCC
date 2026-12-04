
(function(){
"use strict";

function txt(el){return (el && el.textContent || "").replace(/\s+/g," ").trim();}

function leafTexts(root){
  return [...root.querySelectorAll("b,strong,span,div,p,a,small")]
    .filter(el=>el.children.length===0)
    .map(el=>({el,t:txt(el)}))
    .filter(x=>x.t);
}

function findCards(){
  let cards=[...document.querySelectorAll(".encoder-card,.audioenc-card,.enc-card")];
  if(cards.length)return cards;

  // fallback: any card/panel containing Edit Config
  const edits=[...document.querySelectorAll("a,button")]
    .filter(el=>/Edit Config/i.test(txt(el)));
  cards=edits.map(e=>e.closest(".card,.panel,.encoder,.audioenc,div")).filter(Boolean);
  return [...new Set(cards)];
}

function findName(card){
  const pref=card.querySelector(".encoder-name,.service-name,.station-name,h2,h3,h4");
  if(pref){
    const t=txt(pref);
    if(t && !/Audio Encoders|Controls|Deploy/i.test(t))return t;
  }

  const cands=leafTexts(card)
    .map(x=>x.t)
    .filter(t=>/[A-Za-zÀ-ÿ]/.test(t))
    .filter(t=>!/(READY|NO AUDIO|Bitrate|Channels|Sample rate|Output|Edit Config|kbps|Stereo|Mono|Hz|tcp:|http)/i.test(t))
    .filter(t=>t.length>=2 && t.length<50);

  return cands[0] || "Service";
}

function findUrl(card){
  const c=leafTexts(card).map(x=>x.t).find(t=>/^(https?|icecast):\/\//i.test(t));
  return c || "—";
}

function findByRegex(card,re){
  const all=[...card.querySelectorAll("*")];
  for(const el of all){
    const t=txt(el);
    const m=t.match(re);
    if(m)return m[1] || m[0];
  }
  return "—";
}

function findOutput(card){
  const all=leafTexts(card).map(x=>x.t);
  return all.find(t=>/^tcp:\/\/127\.0\.0\.1:\d+/i.test(t)) ||
         all.find(t=>/^tcp:\/\//i.test(t)) ||
         "—";
}

function findEdit(card){
  return [...card.querySelectorAll("a,button")]
    .find(e=>/Edit Config/i.test(txt(e)) || /encoders\/edit/i.test(e.getAttribute("href")||""));
}

function findStatus(card){
  const el=[...card.querySelectorAll("span,small,b,div")]
    .find(e=>/^(READY|NO AUDIO|CHECKING)$/i.test(txt(e)));
  if(el)return txt(el).toUpperCase();

  // fallback: if card contains a visible green ready string
  const all=txt(card);
  if(/\bNO AUDIO\b/i.test(all))return "NO AUDIO";
  if(/\bREADY\b/i.test(all))return "READY";
  return "CHECKING";
}

function rebuild(card,index){
  if(card.dataset.od34eDone==="1")return;

  const name=findName(card);
  const url=findUrl(card);
  const bitrate=findByRegex(card,/\b(\d{2,3})\s*kbps\b/i);
  const channels=findByRegex(card,/\b(Stereo|Mono)\b/i);
  const rate=findByRegex(card,/\b(\d{4,6})\s*Hz\b/i);
  const output=findOutput(card);
  const status=findStatus(card);
  const edit=findEdit(card);

  [...card.children].forEach(el=>el.classList.add("od34e-hidden"));

  const num=document.createElement("div");
  num.className="od34e-num";
  num.textContent=String(index).padStart(2,"0");

  const svc=document.createElement("div");
  svc.className="od34e-service";
  const logo=document.createElement("div");
  logo.className="od34e-logo";
  logo.textContent=String(index);
  const st=document.createElement("div");
  st.className="od34e-service-text";
  st.innerHTML="<b></b><span></span>";
  st.querySelector("b").textContent=name;
  st.querySelector("span").textContent="Encoder "+index;
  svc.append(logo,st);

  const source=document.createElement("div");
  source.className="od34e-source";
  source.innerHTML="<small>Source URL</small><b></b>";
  source.querySelector("b").textContent=url;

  function cell(label,value,extra=""){
    const d=document.createElement("div");
    d.className="od34e-cell "+extra;
    d.innerHTML="<small>"+label+"</small><b></b>";
    d.querySelector("b").textContent=value;
    return d;
  }

  const bitrateCell=cell("Bitrate",bitrate==="—"?"—":bitrate+" kbps");
  const channelsCell=cell("Channels",channels);
  const rateCell=cell("Sample rate",rate==="—"?"—":rate+" Hz");
  const outputCell=cell("Output",output,"od34e-output");

  const state=document.createElement("div");
  state.className="od34e-status";
  const badge=document.createElement("span");
  badge.className="od34e-ready"+(status==="NO AUDIO"?" noaudio":"");
  badge.textContent=status;
  state.appendChild(badge);

  const actions=document.createElement("div");
  actions.className="od34e-actions";
  if(edit){
    edit.classList.remove("od34e-hidden");
    actions.appendChild(edit);
  }

  card.classList.add("od34e-row");
  card.append(num,svc,source,bitrateCell,channelsCell,rateCell,outputCell,state,actions);
  card.dataset.od34eDone="1";
}

function addHeader(list){
  if(document.querySelector(".od34e-table-head"))return;
  const h=document.createElement("div");
  h.className="od34e-table-head";
  h.innerHTML="<span>#</span><span>Service / Encoder</span><span>Source URL</span><span>Bitrate</span><span>Channels</span><span>Sample rate</span><span>Output</span><span>Status</span>";
  list.parentNode.insertBefore(h,list);
}

function findMainPanel(cards){
  if(!cards.length)return null;
  let p=cards[0].parentElement;
  while(p && p!==document.body){
    if(p.classList.contains("panel") || p.tagName==="SECTION")return p;
    p=p.parentElement;
  }
  return cards[0].parentElement;
}

function buildTopArea(){
  if(document.querySelector(".od34e-top-grid"))return;

  const main=document.querySelector(".main");
  if(!main)return;

  const allPanels=[...main.querySelectorAll(".panel")];

  const deploy=allPanels.find(p=>/AudioEnc Deploy/i.test(txt(p)));
  const controls=allPanels.find(p=>/Controls/i.test(txt(p)) && /AudioEnc/i.test(txt(p)));

  if(!deploy && !controls)return;

  const top=document.createElement("section");
  top.className="od34e-top-grid";

  const left=document.createElement("div");
  left.className="od34e-top-panel";
  left.innerHTML=`
    <div class="od34e-top-head"><h2>AudioEnc Deployment</h2><span class="od34e-version">PRO</span></div>
    <div class="od34e-check-grid">
      <div class="od34e-check">✓ Source URL per service</div>
      <div class="od34e-check">✓ Bitrate per service</div>
      <div class="od34e-check">✓ Mono / Stereo channels</div>
      <div class="od34e-check">✓ Supervisor programs</div>
    </div>`;

  const right=document.createElement("div");
  right.className="od34e-top-panel";
  right.innerHTML='<div class="od34e-top-head"><h2>Controls</h2></div><div class="od34e-controls"></div>';

  if(controls){
    const buttons=[...controls.querySelectorAll("form,button,a")];
    const ctl=right.querySelector(".od34e-controls");

    // move complete forms first to preserve POST actions
    [...controls.querySelectorAll(":scope > form")].forEach(f=>{
      ctl.appendChild(f);
    });

    // move standalone buttons/links not already in forms
    [...controls.querySelectorAll("button,a")].forEach(el=>{
      if(!el.closest("form"))ctl.appendChild(el);
    });
  }

  const firstRelevant=deploy || controls;
  firstRelevant.parentNode.insertBefore(top,firstRelevant);
  top.append(left,right);

  if(deploy)deploy.style.display="none";
  if(controls)controls.style.display="none";
}

function init(){
  if(location.pathname!=="/encoders")return;
  document.body.classList.add("od34e-encoders");

  buildTopArea();

  const cards=findCards();
  if(!cards.length)return;

  const list=cards[0].parentElement;
  list.classList.add("od34e-list");

  const panel=findMainPanel(cards);
  if(panel){
    panel.classList.add("od34e-manager");

    let head=panel.querySelector(".panel-head,.card-head");
    if(head){
      head.classList.add("od34e-manager-head");
      const h=head.querySelector("h2");
      if(h)h.textContent="Audio Encoders";
      let count=head.querySelector(".tag,.badge");
      if(!count){
        count=document.createElement("span");
        head.appendChild(count);
      }
      count.className="od34e-count";
      count.textContent=cards.length+" services";
    }
  }

  addHeader(list);
  cards.forEach((c,i)=>rebuild(c,i+1));
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",init,{once:true});
}else{
  init();
}
})();
