
(function(){
"use strict";

function ensureStereoMeters(){
  document.querySelectorAll(".od33-service-row").forEach((row,index)=>{
    const slot=row.querySelector(".pro-audio-slot");
    if(!slot) return;

    // If the canonical meter already exists, keep it.
    if(slot.querySelector(".odcc31-vu")) return;

    // If an old/partial meter exists, clear the slot so v0.31a can rebuild it.
    slot.innerHTML="";
  });

  // The existing dashboard-vu-v031a.js owns data polling and rendering.
  // Trigger one harmless DOMContentLoaded-style refresh by reloading only if needed.
}

function start(){
  ensureStereoMeters();
  setTimeout(ensureStereoMeters,500);
  setTimeout(ensureStereoMeters,1500);
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",start,{once:true});
}else{
  start();
}
})();
