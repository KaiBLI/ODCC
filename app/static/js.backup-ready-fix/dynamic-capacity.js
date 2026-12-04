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
 }catch(e){}
}
document.addEventListener("DOMContentLoaded",()=>{u();setInterval(u,5000)});
})();