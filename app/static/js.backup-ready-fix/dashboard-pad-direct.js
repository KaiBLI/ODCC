(function(){
  "use strict";

  function esc(x){
    return String(x||"").replace(/[&<>"]/g,m=>({
      "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"
    }[m]));
  }

  function textFor(s){
    if(s.artist && s.title) return s.artist+" - "+s.title;
    if(s.dls) return s.dls;
    if(s.artist) return s.artist;
    if(s.title) return s.title;
    return "Geen metadata";
  }

  async function render(){
    try{
      const r=await fetch("/api/pad/services",{cache:"no-store"});
      if(!r.ok) return;
      const services=await r.json();

      document.querySelectorAll(".dashboard-pad-direct[data-pad-id]").forEach(box=>{
        const id=Number(box.dataset.padId);
        const s=services.find(x=>Number(x.id)===id);
        if(!s){
          box.innerHTML='<div class="dashboard-pad-direct-top"><span class="pad-now">Geen PAD data</span></div>';
          return;
        }

        const auto=s.mode==="AUTO";
        const np=textFor(s);

        box.innerHTML=
          `<div class="dashboard-pad-direct-top">`+
            `<span class="pad-mode ${auto?"auto":"manual"}">${esc(s.mode)}</span>`+
            `<span class="pad-now" title="${esc(np)}">${esc(np)}</span>`+
          `</div>`+
          `<div class="dashboard-pad-direct-bottom">`+
            `<span class="${s.pad_running?"ok":"bad"}">${s.pad_running?"● PAD":"● PAD OFF"}</span>`+
            `<span class="${s.has_metadata?"ok":"bad"}">${s.has_metadata?"● METADATA":"● NO META"}</span>`+
          `</div>`;
      });
    }catch(e){}
  }

  document.addEventListener("DOMContentLoaded",()=>{
    render();
    setInterval(render,3000);
  });
})();
