(function(){
  async function updatePadStatus(){
    try{
      const r = await fetch("/api/pad/services", {cache:"no-store"});
      if(!r.ok) throw new Error("PAD API");
      const services = await r.json();

      const el = document.getElementById("odcc-pad-top-status");
      if(!el) return;

      const total = services.length;
      const running = services.filter(s => s.pad_running).length;

      el.classList.remove("pad-status-ready","pad-status-warning","pad-status-off");

      if(total > 0 && running === total){
        el.textContent = "READY";
        el.classList.add("pad-status-ready");
      }else if(running > 0){
        el.textContent = "PARTIAL " + running + "/" + total;
        el.classList.add("pad-status-warning");
      }else{
        el.textContent = "OFFLINE";
        el.classList.add("pad-status-off");
      }
    }catch(e){
      const el = document.getElementById("odcc-pad-top-status");
      if(el){
        el.textContent = "OFFLINE";
        el.classList.remove("pad-status-ready","pad-status-warning");
        el.classList.add("pad-status-off");
      }
    }
  }

  document.addEventListener("DOMContentLoaded", ()=>{
    updatePadStatus();
    setInterval(updatePadStatus, 5000);
  });
})();