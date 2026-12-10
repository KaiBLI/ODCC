(function(){
"use strict";
function setText(id,v){const e=document.getElementById(id);if(e)e.textContent=v}
async function capacity(){
  try{
    const r=await fetch("/api/capacity",{cache:"no-store"});if(!r.ok)return;
    const c=await r.json(),p=Math.max(0,Math.min(100,Number(c.percent)||0)),g=document.getElementById("pro-capacity-donut");
    if(g){g.style.setProperty("--pct",p);if(p>=90)g.style.setProperty("--ring",p>=99?"#ff4c4c":"#ff9b17");else g.style.removeProperty("--ring")}
    setText("odcc-capacity-used",c.used);setText("odcc-capacity-used-side",c.used);setText("odcc-capacity-total",c.total);setText("odcc-capacity-percent",Math.round(p)+"%");setText("od33-capacity-bigpct",Math.round(p)+"%");setText("odcc-capacity-services",c.services);setText("odcc-capacity-free",c.free+" CU");
  }catch(e){}
}
async function nowPlaying(){
  try{
    const r=await fetch("/api/pad/services"+(window.ODCC_MUX?"?mux="+encodeURIComponent(window.ODCC_MUX):""),{cache:"no-store"});if(!r.ok)return;
    const x=await r.json();if(!Array.isArray(x)||!x.length)return;
    const best=x.find(s=>s.has_metadata&&(s.artist||s.title||s.dls))||x[0];
    const artist=(best.artist||"").trim(),title=(best.title||"").trim(),dls=(best.dls||"").trim();
    setText("od33-now-artist",artist||best.name||"Now Playing");setText("od33-now-title",title||dls||"No metadata");setText("od33-now-service",best.name||("Service "+(best.id||"")));
  }catch(e){}
}
function clocks(){const t=new Date().toLocaleTimeString("nl-NL");setText("od33-now-time",t);setText("od33-quality-time",t);for(let i=1;i<=5;i++)setText("od33-log-time"+i,t)}
function start(){capacity();nowPlaying();clocks();setInterval(capacity,5000);setInterval(nowPlaying,3000);setInterval(clocks,1000)}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",start,{once:true});else start();
})();