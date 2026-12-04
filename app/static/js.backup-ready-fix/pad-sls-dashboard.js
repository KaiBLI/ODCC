(function(){
function esc(x){return String(x||"").replace(/[&<>"]/g,m=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[m]))}
function initials(name){const p=String(name||"").trim().split(/\s+/);return p.slice(0,2).map(x=>x[0]||"").join("").toUpperCase().slice(0,4)||"DAB"}
async function getServices(){const r=await fetch("/api/pad/services",{cache:"no-store"});if(!r.ok)throw new Error("PAD API fout");return await r.json()}
function card(s){const auto=s.mode==="AUTO";const logo=s.logo_data?`<img class="pad-logo-preview" src="${s.logo_data}">`:`<div class="pad-logo-preview"></div>`;
return `<article class="pad-service-card"><div class="pad-card-head"><div class="pad-name-row"><div class="pad-logo-badge">${esc(initials(s.name))}</div><div><div class="pad-service-name">${esc(s.name)} <span class="pad-mode ${auto?"auto":"manual"}">${esc(s.mode)}</span></div><div class="pad-radio-id">radio${s.id}</div></div></div>
<div class="pad-statuses"><span class="pad-status ${s.audio_running?"ok":"bad"}">● AUDIO</span><span class="pad-status ${s.pad_running?"ok":"bad"}">● PAD</span><span class="pad-status ${s.has_metadata?"ok":"bad"}">● METADATA</span></div></div>
<div class="pad-fields"><div class="pad-field"><label>ARTIST</label><input id="pad-artist-${s.id}" ${auto?"disabled":""} value="${esc(s.artist)}"></div><div class="pad-field"><label>TITLE</label><input id="pad-title-${s.id}" ${auto?"disabled":""} value="${esc(s.title)}"></div>
<div class="pad-field"><label>STATION LOGO / SLS</label>${logo}<input style="margin-top:6px" type="file" accept="image/png,image/jpeg" onchange="window.padUploadLogo(${s.id},this)"></div></div>
<div class="pad-dls-preview"><b>DLS:</b> ${esc(s.dls||"—")}</div><div class="pad-help">${auto?"AUTO: Artist en Title komen live uit de streammetadata.":"MANUAL: geen geldige streammetadata; Artist en Title kunnen handmatig worden ingevuld."}</div>
<div class="pad-actions">${auto?"":`<button class="pad-btn orange" onclick="window.padSave(${s.id})">Update Manual DLS</button>`}<button class="pad-btn restart" onclick="window.padRestart(${s.id})">Restart PAD</button></div></article>`}
async function render(){const s=await getServices();document.getElementById("pad-services").innerHTML=s.map(card).join("");document.getElementById("pad-count").textContent=s.length;document.getElementById("pad-auto").textContent=s.filter(x=>x.mode==="AUTO").length;document.getElementById("pad-manual").textContent=s.filter(x=>x.mode==="MANUAL").length;document.getElementById("pad-running").textContent=s.filter(x=>x.pad_running).length}
window.padSave=async function(id){const artist=document.getElementById("pad-artist-"+id).value,title=document.getElementById("pad-title-"+id).value;await fetch("/api/pad/metadata/"+id,{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({artist,title})});await render()}
window.padRestart=async function(id){await fetch("/api/pad/restart/"+id,{method:"POST"});setTimeout(render,700)}
window.padUploadLogo=function(id,input){const f=input.files[0];if(!f)return;const r=new FileReader();r.onload=async()=>{await fetch("/api/pad/logo/"+id,{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({data:r.result.split(",")[1]})});await render()};r.readAsDataURL(f)}
document.addEventListener("DOMContentLoaded",()=>{render();setInterval(render,3000)})
})();
