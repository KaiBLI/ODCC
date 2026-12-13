
(function(){
"use strict";

const PTY = {
  0:"No programme type",
  1:"News",
  2:"Current Affairs",
  3:"Information",
  4:"Sport",
  5:"Education",
  6:"Drama",
  7:"Culture",
  8:"Science",
  9:"Varied",
  10:"Pop Music",
  11:"Rock Music",
  12:"Easy Listening",
  13:"Light Classical",
  14:"Serious Classical",
  15:"Other Music",
  16:"Weather",
  17:"Finance",
  18:"Children's",
  19:"Social Affairs",
  20:"Religion",
  21:"Phone In",
  22:"Travel",
  23:"Leisure",
  24:"Jazz",
  25:"Country",
  26:"National Music",
  27:"Oldies",
  28:"Folk",
  29:"Documentary",
  30:"Not used",
  31:"Not used"
};

// Filled from core/languages.py by base.html.
const LANG = Object.fromEntries(window.ODCC_LANGUAGES || []);

function t(el){return (el && el.textContent || "").replace(/\s+/g," ").trim();}

function getCards(){
  return [...document.querySelectorAll(".service-card,.service-row")]
    .filter(c=>!c.classList.contains("od33-service-row"));
}

function removeWaitingUnderName(card){
  const serviceText = card.querySelector(".od34a-service-text");
  if(!serviceText) return;

  // Remove WAITING/CHECKING/READY status accidentally copied under the station name.
  [...serviceText.querySelectorAll("span,small,em,b")].forEach(el=>{
    const v=t(el);
    if(/^(WAITING|CHECKING|READY|NO AUDIO)$/i.test(v)){
      el.remove();
    }
  });

  // If the second text line is literally WAITING, blank it.
  const span=serviceText.querySelector("span");
  if(span && /^(WAITING|CHECKING|READY|NO AUDIO)$/i.test(t(span))){
    span.textContent="";
  }
}

function decorateHeaders(){
  const h=document.querySelector(".od34a-table-head");
  if(!h) return;

  const pty=h.querySelector(".od34a-pty-head"), lang=h.querySelector(".od34a-lang-head");
  if(pty) pty.textContent="PTY / Genre";
  if(lang) lang.textContent="Language";
}

function upgradeCells(card){
  // Names from the server (data-pty-name / data-lang-name) when the card has them.
  const ptyChip=card.querySelector(".od34a-col-pty .od34a-chip");
  const langChip=card.querySelector(".od34a-col-lang .od34a-chip");
  const ds=card.dataset;

  if(ptyChip){
    const raw=(ptyChip.dataset.raw || t(ptyChip)).match(/\d+/);
    const n=raw ? Number(raw[0]) : null;
    if(n !== null && Number.isFinite(n)){
      ptyChip.dataset.raw=String(n);
      ptyChip.classList.add("od34c-pty");
      ptyChip.innerHTML=
        '<span class="od34c-icon">♪</span>'+
        '<span class="od34c-text"><b>'+n+'</b><small>'+(ds.ptyName || PTY[n] || "Unknown")+'</small></span>';
    }
  }

  if(langChip){
    const raw=(langChip.dataset.raw || t(langChip)).match(/\d+/);
    const n=raw ? Number(raw[0]) : null;
    if(n !== null && Number.isFinite(n)){
      langChip.dataset.raw=String(n);
      langChip.classList.add("od34c-lang");
      langChip.innerHTML=
        '<span class="od34c-icon">◎</span>'+
        '<span class="od34c-text"><b>'+n+'</b><small>'+(ds.langName || LANG[n] || "Unknown")+'</small></span>';
    }
  }
}

function run(){
  if(location.pathname !== "/services") return;
  document.body.classList.add("od34c-services");
  decorateHeaders();
  getCards().forEach(card=>{
    removeWaitingUnderName(card);
    upgradeCells(card);
  });
}

function start(){
  run();
  setTimeout(run,100);
  setTimeout(run,500);
  setTimeout(run,1500);
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",start,{once:true});
}else{
  start();
}
})();
