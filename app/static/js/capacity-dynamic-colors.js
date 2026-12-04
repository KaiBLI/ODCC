
(function(){
"use strict";
function applyColor(p){
  const d=document.getElementById("pro-capacity-donut");
  if(!d)return;
  d.classList.remove("capacity-green","capacity-orange","capacity-red");
  if(p>=99)d.classList.add("capacity-red");
  else if(p>=90)d.classList.add("capacity-orange");
  else d.classList.add("capacity-green");
}
async function refresh(){
  try{
    const r=await fetch("/api/capacity",{cache:"no-store"});
    if(!r.ok)return;
    const c=await r.json();
    const p=Number(c.percent)||0;
    applyColor(p);
    const d=document.getElementById("pro-capacity-donut");
    if(d)d.style.setProperty("--pct",Math.min(100,p));
    const set=(id,v)=>{const e=document.getElementById(id);if(e)e.textContent=v};
    set("odcc-capacity-used",c.used);
    set("odcc-capacity-total",c.total);
    set("odcc-capacity-percent",Math.round(p)+"%");
    set("odcc-capacity-services",c.services);
    set("odcc-capacity-free",c.free+" CU");
  }catch(e){}
}
document.addEventListener("DOMContentLoaded",()=>{refresh();setInterval(refresh,5000)});
})();
