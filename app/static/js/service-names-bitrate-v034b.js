
(function(){
"use strict";

function text(el){
  return (el && el.textContent || "").replace(/\s+/g," ").trim();
}

function directTextCandidates(card){
  return [...card.querySelectorAll("h1,h2,h3,h4,b,strong,span,div,p")]
    .filter(el => el.children.length === 0)
    .map(el => ({el, t:text(el)}))
    .filter(x => x.t);
}

function isJunkName(t){
  return (
    /^\d+$/.test(t) ||
    /^0\d$/.test(t) ||
    /^READY$/i.test(t) ||
    /^NO AUDIO$/i.test(t) ||
    /^CHECKING$/i.test(t) ||
    /^LIVE$/i.test(t) ||
    /^AUDIO$/i.test(t) ||
    /^Edit$/i.test(t) ||
    /^Delete$/i.test(t) ||
    /^(EEP|ZMQ|PTY|LANG)\b/i.test(t) ||
    /\bkbps\b/i.test(t) ||
    /^0x[0-9A-F]+$/i.test(t) ||
    /^Service ID\b/i.test(t) ||
    /^-?\d+(?:\.\d+)?\s*dB$/i.test(t) ||
    /^-?∞\s*dB$/i.test(t)
  );
}

function findName(card){
  // Prefer headings / explicit service-name classes.
  const preferred = card.querySelector(
    ".service-name,.station-name,.service-title,.name,h2,h3,h4"
  );
  if(preferred){
    const t=text(preferred);
    if(t && !isJunkName(t)) return t;
  }

  // Search leaf text, prefer a human-readable string.
  const cands=directTextCandidates(card)
    .map(x=>x.t)
    .filter(t=>!isJunkName(t))
    .filter(t=>/[A-Za-zÀ-ÿ]/.test(t))
    .filter(t=>t.length>=2 && t.length<=48);

  // Avoid likely shortlabels when a longer station name exists.
  cands.sort((a,b)=>{
    const aScore=(a.includes(" ") ? 4:0) + (a.length>8 ? 3:0) + (/[a-z]/.test(a)?2:0);
    const bScore=(b.includes(" ") ? 4:0) + (b.length>8 ? 3:0) + (/[a-z]/.test(b)?2:0);
    return bScore-aScore;
  });

  return cands[0] || "";
}

function findShortLabel(card,name){
  const explicit=card.querySelector(".shortlabel,.service-shortlabel,.station-shortlabel");
  if(explicit){
    const t=text(explicit);
    if(t && t!==name) return t;
  }

  const cands=directTextCandidates(card)
    .map(x=>x.t)
    .filter(t=>t!==name)
    .filter(t=>!isJunkName(t))
    .filter(t=>/^[A-Za-z0-9\-]{2,16}$/.test(t));

  return cands[0] || "";
}

function findBitrate(card){
  const all=[...card.querySelectorAll("*")];
  for(const el of all){
    const t=text(el);
    const m=t.match(/\b(\d{2,3})\s*kbps\b/i);
    if(m) return m[1] + " kbps";
  }

  // Sometimes bitrate is rendered as a number and kbps in nested elements.
  for(const el of all){
    const t=text(el);
    if(/kbps/i.test(t)){
      const parent=text(el.parentElement);
      const m=parent.match(/\b(\d{2,3})\s*kbps\b/i);
      if(m) return m[1] + " kbps";
    }
  }

  return "—";
}

function findChipValue(card,label){
  const all=[...card.querySelectorAll("*")];
  const re=new RegExp("\\b"+label+"\\s*([A-Za-z0-9\\-]+)","i");
  for(const el of all){
    const t=text(el);
    const m=t.match(re);
    if(m) return m[1];
  }
  return "—";
}

function updateRows(){
  document.querySelectorAll(".service-card,.service-row").forEach((card,index)=>{
    if(card.classList.contains("od33-service-row")) return;

    const serviceText=card.querySelector(".od34a-service-text");
    if(!serviceText) return;

    // Preserve detected values once stored.
    if(!card.dataset.od34bName){
      const n=findName(card);
      if(n) card.dataset.od34bName=n;
    }
    if(!card.dataset.od34bShort){
      const s=findShortLabel(card,card.dataset.od34bName||"");
      if(s) card.dataset.od34bShort=s;
    }
    if(!card.dataset.od34bBitrate){
      const b=findBitrate(card);
      if(b && b!=="—") card.dataset.od34bBitrate=b;
    }

    const nameEl=serviceText.querySelector("b");
    const shortEl=serviceText.querySelector("span");

    if(nameEl && card.dataset.od34bName) nameEl.textContent=card.dataset.od34bName;
    if(shortEl) shortEl.textContent=card.dataset.od34bShort || "";

    const cell=card.querySelector(".od34a-col-bitrate") || card.querySelector(".od34a-chip-cell");
    if(cell){
      const chip=cell.querySelector(".od34a-chip");
      if(chip) chip.textContent=card.dataset.od34bBitrate || findBitrate(card);
    }
  });
}

function recoverFromPageBeforeRebuild(){
  // Capture original card values as early as possible.
  document.querySelectorAll(".service-card,.service-row").forEach(card=>{
    if(card.classList.contains("od33-service-row")) return;
    const n=findName(card); if(n) card.dataset.od34bName=n;
    const s=findShortLabel(card,n); if(s) card.dataset.od34bShort=s;
    const b=findBitrate(card); if(b!=="—") card.dataset.od34bBitrate=b;
  });
}

function start(){
  recoverFromPageBeforeRebuild();
  // v0.34a may rebuild just after DOMContentLoaded. Re-apply values after it.
  setTimeout(updateRows,50);
  setTimeout(updateRows,300);
  setTimeout(updateRows,1000);
  setInterval(updateRows,3000);
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",start,{once:true});
}else{
  start();
}
})();
