(function(){
"use strict";

async function updateDonut(){
  try{
    const r=await fetch("/api/capacity",{cache:"no-store"});
    if(!r.ok)return;
    const c=await r.json();

    const donut=document.getElementById("pro-capacity-donut");
    if(donut)donut.style.setProperty("--pct",Math.min(100,Number(c.percent)||0));

    const set=(id,v)=>{
      const e=document.getElementById(id);
      if(e)e.textContent=v;
    };

    set("odcc-capacity-used",c.used);
    set("odcc-capacity-total",c.total);
    set("odcc-capacity-percent",Math.round(c.percent)+"%");
    set("odcc-capacity-services",c.services);
    set("odcc-capacity-free",c.free+" CU");
  }catch(e){}
}

document.addEventListener("DOMContentLoaded",()=>{
  updateDonut();
  setInterval(updateDonut,5000);
});
})();