(function(){
"use strict";
function tx(e){return(e&&e.textContent||"").replace(/\s+/g," ").trim()}
function cards(){
  const btn=[...document.querySelectorAll("a,button")].filter(e=>/Edit Config/i.test(tx(e))),out=[];
  btn.forEach(b=>{let p=b.parentElement;while(p&&p!==document.body){let t=tx(p);if(/Bitrate/i.test(t)&&/Sample rate/i.test(t)&&/Output/i.test(t)){out.push(p);break}p=p.parentElement}});
  return [...new Set(out)]
}
function fmt(v){v=Number(v);return(v>0?"+":"")+v.toFixed(1)+" dB"}
async function load(){try{let r=await fetch("/api/audioenc/gains",{cache:"no-store"});return r.ok?await r.json():{}}catch(e){return {}}}
async function save(i,g,s){s.textContent="Saving…";try{let r=await fetch("/api/audioenc/gain/"+i,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({gain:Number(g)})});let j=await r.json();if(!r.ok||!j.ok)throw 0;s.textContent="Applied";s.className="od35-gain-state ok";setTimeout(()=>s.textContent="",1500)}catch(e){s.textContent="Error";s.className="od35-gain-state error"}}
function add(c,i,g){
  if(c.querySelector(".od35-gain-control"))return;
  let box=document.createElement("div");box.className="od35-gain-control";
  box.innerHTML=`<div class="od35-gain-head"><span>VOLUME / GAIN</span><b>${fmt(g)}</b></div><div class="od35-gain-row"><span>-20</span><input type="range" min="-20" max="6" step="0.5" value="${g}"><span>+6</span><button type="button">0 dB</button></div><div class="od35-gain-note">ODR-AudioEnc --audio-gain</div><span class="od35-gain-state"></span>`;
  let sl=box.querySelector("input"),val=box.querySelector(".od35-gain-head b"),reset=box.querySelector("button"),st=box.querySelector(".od35-gain-state");
  sl.oninput=()=>val.textContent=fmt(sl.value);
  sl.onchange=()=>save(i,sl.value,st);
  reset.onclick=()=>{sl.value=0;val.textContent=fmt(0);save(i,0,st)};
  let edit=[...c.querySelectorAll("a,button")].find(e=>/Edit Config/i.test(tx(e)));
  if(edit){let host=edit.parentElement||c;host.parentNode.insertBefore(box,host)}else c.appendChild(box)
}
async function init(){if(location.pathname!=="/encoders")return;let g=await load();cards().forEach((c,n)=>add(c,n+1,g[String(n+1)]??0))}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",init,{once:true});else init();
})();