(function(){
async function u(){
 try{
  const r=await fetch("/api/capacity",{cache:"no-store"}); if(!r.ok)return;
  const c=await r.json();
  const set=(id,v)=>{const e=document.getElementById(id);if(e)e.textContent=v};
  set("odcc-capacity-used",c.used);
  set("odcc-capacity-total",c.total);
  set("odcc-capacity-percent",Math.round(c.percent)+"%");
  set("odcc-capacity-free",c.free+" CU");
  set("odcc-capacity-services",c.services);
  // Scheduled services: CU carrying audio now, and the busiest time ahead.
  set("odcc-capacity-onair",c.on_air_cu+" CU");
  set("odcc-capacity-offair",c.off_air_cu+" CU");
  set("odcc-capacity-peak",c.peak_on_air_cu+" CU"+(c.peak_on_air_at?" ("+c.peak_on_air_at+")":""));
 }catch(e){}
}
document.addEventListener("DOMContentLoaded",()=>{u();setInterval(u,5000)});
})();