(function(){
"use strict";

function el(tag, cls, text){
  const n=document.createElement(tag);
  if(cls)n.className=cls;
  if(text!==undefined)n.textContent=text;
  return n;
}

function findSidebar(){
  return document.querySelector(".sidebar") || document.querySelector("aside") || document.querySelector("nav");
}

async function systemInfo(){
  const box=el("div","odcc-pro-system-box");
  box.innerHTML="<h4>System Information</h4><div class='odcc-pro-kv'><span>Status</span><b>Loading…</b></div>";

  try{
    const r=await fetch("/api/system",{cache:"no-store"});
    const d=await r.json();
    const host=d.hostname || d.host || "DABMUX";
    const cpu=d.cpu_percent ?? d.cpu ?? "—";
    const ram=d.ram_percent ?? d.ram ?? "—";
    const temp=d.temperature ?? d.temp ?? "—";
    const uptime=d.uptime || "—";

    box.innerHTML=
      "<h4>System Information</h4>"+
      "<div class='odcc-pro-kv'><span>Hostname</span><b>"+host+"</b></div>"+
      "<div class='odcc-pro-kv'><span>OS</span><b>Debian 13</b></div>"+
      "<div class='odcc-pro-kv'><span>CPU</span><b>"+cpu+"%</b></div>"+
      "<div class='odcc-pro-kv'><span>RAM</span><b>"+ram+"%</b></div>"+
      "<div class='odcc-pro-kv'><span>Temp</span><b>"+temp+"°C</b></div>"+
      "<div class='odcc-pro-kv load'><span>Uptime</span><b>"+uptime+"</b></div>";
  }catch(e){
    box.innerHTML="<h4>System Information</h4><div class='odcc-pro-kv'><span>Server</span><b>DABMUX</b></div>";
  }
  return box;
}

function footer(){
  const f=el("div","odcc-pro-footer");
  f.innerHTML="<div><strong>OpenDAB Control Center</strong> &nbsp;·&nbsp; Professional DAB+ Broadcasting Management</div>"+
              "<div>ODCC Professional UI v0.25</div>";
  return f;
}

async function init(){
  document.body.classList.add("odcc-pro-ui");

  const sidebar=findSidebar();
  if(sidebar && !document.querySelector(".odcc-pro-system-box")){
    const box=await systemInfo();
    sidebar.appendChild(box);
  }

  const main=document.querySelector("main") || document.querySelector(".main") || document.querySelector(".content");
  if(main && !document.querySelector(".odcc-pro-footer")){
    main.appendChild(footer());
  }
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",init,{once:true});
}else{
  init();
}
})();