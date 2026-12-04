(function(){
const N=24;
function build(el){if(!el||el.dataset.ready)return;for(let i=0;i<N;i++){const s=document.createElement("i");s.className=i<16?"low":(i<21?"mid":"high");el.appendChild(s)}el.dataset.ready="1"}
function dbfs(raw){const a=Math.abs(Number(raw)||0);if(a<=0)return-60;return Math.max(-60,Math.min(0,20*Math.log10(a/32768)))}
function meter(el,raw){if(!el)return;build(el);const db=dbfs(raw),lit=Math.round(Math.max(0,Math.min(1,(db+60)/60))*N);[...el.children].forEach((s,i)=>s.classList.toggle("on",i<lit));const d=el.closest(".meter-line").querySelector(".meter-db");if(d)d.textContent=(db<=-59.9?"−∞":db.toFixed(1))+" dB"}
let inFlight=false;async function update(){if(inFlight)return;inFlight=true;try{const r=await fetch("/api/audio-levels",{cache:"no-store"});if(!r.ok)return;const data=await r.json();document.querySelectorAll(".service-audio-meter").forEach(card=>{const x=data[card.dataset.encoderIndex]||{};meter(card.querySelector('[data-ch="left"]'),x.left||0);meter(card.querySelector('[data-ch="right"]'),x.right||0);const st=card.querySelector(".audio-state .state");if(st){st.classList.toggle("active",!!x.active);st.textContent=x.active?"● AUDIO":"● NO AUDIO"}const pk=card.querySelector(".audio-state .peak");if(pk)pk.textContent=x.active?"LIVE":"WAITING"})}catch(e){}finally{inFlight=false}}
document.addEventListener("DOMContentLoaded",()=>{document.querySelectorAll(".led-segments").forEach(build);update();setInterval(update,100)})
})();
