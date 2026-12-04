(function(){
"use strict";
async function post(url,data){let r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data||{})});if(!r.ok)throw 0;return r.json()}
function t(e){return(e&&e.textContent||"").replace(/\s+/g," ").trim()}
function cards(){let a=[...document.querySelectorAll("article,.card,section,div")].filter(e=>/ARTIST/i.test(t(e))&&/TITLE/i.test(t(e))&&/Restart PAD/i.test(t(e)));return a.filter(e=>!a.some(o=>o!==e&&e.contains(o)))}
function idx(c){let m=t(c).match(/\bradio(\d+)\b/i);return m?Number(m[1]):null}
function add(c){
 if(c.querySelector(".od37a-controls"))return;
 let i=idx(c);if(!i)return;
 let ins=[...c.querySelectorAll("input")].filter(x=>x.type==="text"||!x.type);
 let artist=ins[0],title=ins[1];
 let box=document.createElement("div");box.className="od37a-controls";
 box.innerHTML='<div class="od37a-mode"><button class="a">AUTO</button><button class="m">MANUAL</button></div><div class="od37a-rt"><input class="rt" placeholder="Radio Text"><button class="srt">Update Radio Text</button></div><button class="smeta">Update Artist / Title</button><span class="st"></span>';
 c.appendChild(box);
 let a=box.querySelector(".a"),m=box.querySelector(".m"),rt=box.querySelector(".rt"),srt=box.querySelector(".srt"),sm=box.querySelector(".smeta"),st=box.querySelector(".st");
 function mode(x){let man=x==="MANUAL";if(artist)artist.disabled=!man;if(title)title.disabled=!man;rt.disabled=!man;srt.disabled=!man;sm.disabled=!man;a.classList.toggle("on",!man);m.classList.toggle("on",man)}
 mode(!(artist&&artist.disabled)?"MANUAL":"AUTO");
 a.onclick=async()=>{await post("/api/pad/mode/"+i,{mode:"AUTO"});mode("AUTO");st.textContent="AUTO"};
 m.onclick=async()=>{await post("/api/pad/mode/"+i,{mode:"MANUAL"});mode("MANUAL");st.textContent="MANUAL"};
 sm.onclick=async()=>{await post("/api/pad/metadata/"+i,{artist:artist?artist.value:"",title:title?title.value:""});st.textContent="DLS updated"};
 srt.onclick=async()=>{await post("/api/pad/radiotext/"+i,{text:rt.value});st.textContent="Radio Text updated"};
}
function init(){if(location.pathname!=="/pad")return;cards().forEach(add)}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",()=>setTimeout(init,300),{once:true});else setTimeout(init,300);
setInterval(init,2000);
})();
