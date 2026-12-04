
(function(){
"use strict";

const PTY = {
  0:"Geen programma type",
  1:"Nieuws",
  2:"Actualiteiten",
  3:"Informatie",
  4:"Sport",
  5:"Educatie",
  6:"Drama",
  7:"Cultuur",
  8:"Wetenschap",
  9:"Varied",
  10:"Popmuziek",
  11:"Rockmuziek",
  12:"Easy Listening",
  13:"Licht Klassiek",
  14:"Klassiek",
  15:"Overige Muziek",
  16:"Weer",
  17:"Financiën",
  18:"Kinderprogramma's",
  19:"Maatschappij",
  20:"Religie",
  21:"Phone In",
  22:"Reizen",
  23:"Vrije Tijd",
  24:"Jazz",
  25:"Country",
  26:"Nationale Muziek",
  27:"Oldies",
  28:"Folk",
  29:"Documentaire",
  30:"Niet gebruikt",
  31:"Niet gebruikt"
};

const LANG = {
  0:"Onbekend",
  1:"Albanees",
  2:"Bretons",
  3:"Catalaans",
  4:"Kroatisch",
  5:"Welsh",
  6:"Tsjechisch",
  7:"Deens",
  8:"Duits",
  9:"Nederlands",
  10:"Engels",
  11:"Spaans",
  12:"Esperanto",
  13:"Ests",
  14:"Baskisch",
  15:"Faeröers",
  16:"Frans",
  17:"Fries",
  18:"Iers",
  19:"Gaelisch",
  20:"Galicisch",
  21:"IJslands",
  22:"Italiaans",
  23:"Laps",
  24:"Latijn",
  25:"Lets",
  26:"Luxemburgs",
  27:"Litouws",
  28:"Hongaars",
  29:"Maltees",
  30:"Nederlands",
  31:"Noors"
};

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

  const cells=[...h.children];
  if(cells[5]) cells[5].textContent="PTY / Genre";
  if(cells[6]) cells[6].textContent="Taal";
}

function upgradeCells(card){
  const chips=[...card.querySelectorAll(".od34a-chip-cell")];
  if(chips.length < 4) return;

  // Order in v0.34a is Bitrate, EEP, PTY, Lang.
  const ptyChip=chips[2].querySelector(".od34a-chip");
  const langChip=chips[3].querySelector(".od34a-chip");

  if(ptyChip){
    const raw=(ptyChip.dataset.raw || t(ptyChip)).match(/\d+/);
    const n=raw ? Number(raw[0]) : null;
    if(n !== null && Number.isFinite(n)){
      ptyChip.dataset.raw=String(n);
      ptyChip.classList.add("od34c-pty");
      ptyChip.innerHTML=
        '<span class="od34c-icon">♪</span>'+
        '<span class="od34c-text"><b>'+n+'</b><small>'+(PTY[n] || "Onbekend")+'</small></span>';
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
        '<span class="od34c-text"><b>'+n+'</b><small>'+(LANG[n] || "Onbekend")+'</small></span>';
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
