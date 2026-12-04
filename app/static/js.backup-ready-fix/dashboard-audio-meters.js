(function(){
"use strict";

let timer = null;

function pct(db){
  const min=-60, max=0;
  const x=Math.max(min,Math.min(max,Number(db)||min));
  return ((x-min)/(max-min))*100;
}

function makeMeter(index){
  const card=document.createElement("div");
  card.className="dashboard-audio-meter";
  card.dataset.encoderIndex=String(index);
  card.innerHTML=
    '<div class="dashboard-audio-line">'+
      '<span>L</span><div class="dashboard-audio-track"><i data-ch="left"></i></div>'+
    '</div>'+
    '<div class="dashboard-audio-line">'+
      '<span>R</span><div class="dashboard-audio-track"><i data-ch="right"></i></div>'+
    '</div>'+
    '<div class="dashboard-audio-state">● NO AUDIO</div>';
  return card;
}

function installMeters(){
  document.querySelectorAll(".dashboard-audio-meter").forEach(x=>x.remove());

  const proRows=[...document.querySelectorAll(".pro-service-row")];

  if(proRows.length){
    proRows.forEach((row,zero)=>{
      const slot=row.querySelector(".pro-audio-slot");
      if(slot) slot.appendChild(makeMeter(zero+1));
    });
    return;
  }

  // Legacy dashboard fallback.
  [...document.querySelectorAll(".service-row")].forEach((row,zero)=>{
    const kids=[...row.children];
    const meter=makeMeter(zero+1);
    row.insertBefore(meter,kids[Math.min(2,kids.length)]||null);
  });
}

function setLevel(card,ch,val){
  const line=card.querySelector('[data-ch="'+ch+'"]');
  if(line) line.style.width=pct(val)+"%";
}

async function update(){
  try{
    const r=await fetch("/api/audio-levels",{cache:"no-store"});
    if(!r.ok)return;
    const data=await r.json();

    document.querySelectorAll(".dashboard-audio-meter").forEach(card=>{
      const x=data[card.dataset.encoderIndex]||{};
      setLevel(card,"left",x.left||-60);
      setLevel(card,"right",x.right||-60);

      const st=card.querySelector(".dashboard-audio-state");
      if(st){
        st.classList.toggle("active",!!x.active);
        st.textContent=x.active?"● AUDIO":"● NO AUDIO";
      }
    });
  }catch(e){}
}

function start(){
  installMeters();
  update();
  setTimeout(()=>{installMeters();update()},500);
  if(timer)clearInterval(timer);
  timer=setInterval(update,300);
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",start,{once:true});
}else{
  start();
}
})();