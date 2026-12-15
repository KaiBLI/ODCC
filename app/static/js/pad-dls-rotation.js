// DLS rotation: central RSS feeds / weather locations, and each station's rotation editor.
(function(){
"use strict";
let cfg={central:{feeds:[],weather:[]},stations:[],dls_max:128};

function esc(x){return String(x??"").replace(/[&<>"']/g,m=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[m]))}
async function api(url,body){
  const r=await fetch(url,body===undefined?{cache:"no-store"}:{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify(body)});
  const j=await r.json().catch(()=>({}));
  if(!r.ok||j.ok===false)throw new Error(j.error||("HTTP "+r.status));
  return j;
}
async function load(){cfg=await api("/api/dls/config");}
function station(id){return cfg.stations.find(s=>s.id===id)}

// ---------- summary shown on each PAD card ----------
window.padDlsSummary=function(id){
  const s=station(id);if(!s)return"";
  const st=s.settings,parts=[];
  if(st.now_playing!=="off")parts.push(st.now_playing==="priority"?"now playing (priority)":"now playing");
  if(st.lines.length)parts.push(st.lines.length+" line"+(st.lines.length>1?"s":""));
  const w=cfg.central.weather.find(x=>x.id===st.weather);if(w)parts.push("weather: "+w.name);
  st.feeds.forEach(f=>{const feed=cfg.central.feeds.find(x=>x.id===f.id);if(feed)parts.push(feed.name+" ×"+f.count)});
  if(st.top_of_hour_text)parts.push("top of hour");
  return `<b>Rotation:</b> ${esc(parts.join(" · ")||"none")} <span class="dlsr-dim">every ${st.rotate_interval}s</span>`;
};

// ---------- central sources panel ----------
function feedRow(f){return `<div class="dlsr-row dlsr-feed" data-id="${esc(f.id||"")}">
  <input class="f-name" placeholder="Name" value="${esc(f.name||"")}">
  <input class="f-url" placeholder="https://example.com/rss.xml" value="${esc(f.url||"")}">
  <input class="f-prefix" placeholder="Prefix" title="Text before each headline; {n} = number, {total} = count" value="${esc(f.prefix??"News: ")}">
  <input class="f-poll" type="number" min="1" max="1440" title="Refresh every N minutes" value="${Math.round((f.poll_interval||600)/60)}">
  <button class="pad-btn dlsr-del" title="Remove">✕</button></div>`}
function wxRow(w){return `<div class="dlsr-row dlsr-wx" data-id="${esc(w.id||"")}">
  <input class="w-name" placeholder="Name" value="${esc(w.name||"")}">
  <input class="w-lat" type="number" step="any" placeholder="Latitude" value="${esc(w.latitude??"")}">
  <input class="w-lon" type="number" step="any" placeholder="Longitude" value="${esc(w.longitude??"")}">
  <input class="w-tz" placeholder="Europe/Amsterdam" value="${esc(w.timezone||"")}">
  <select class="w-units"><option value="metric"${w.units!=="imperial"?" selected":""}>°C</option><option value="imperial"${w.units==="imperial"?" selected":""}>°F</option></select>
  <label class="dlsr-chk"><input class="w-h12" type="checkbox"${w.hour12?" checked":""}>12h</label>
  <input class="w-tpl" placeholder="Template" title="Fields: {date} {time} {tz} {temp}{unit} {conditions} {wind} {humidity} {place}" value="${esc(w.template||"")}">
  <button class="pad-btn dlsr-del" title="Remove">✕</button></div>`}

function renderCentral(){
  const box=document.getElementById("dls-sources");if(!box)return;
  box.innerHTML=`<div class="panel-head"><h2>DLS Sources</h2><span class="tag orange">ALL ENSEMBLES</span></div>
  <div class="pad-help">RSS feeds and weather/clock locations that stations of every ensemble can add to their DLS rotation (button <b>DLS rotation</b> on each station). They are shared: a change here applies to all ensembles.</div>
  <h3 class="dlsr-h">RSS feeds</h3><div class="dlsr-head dlsr-feed"><span>Name</span><span>URL</span><span>Prefix</span><span>Min.</span><span></span></div>
  <div id="dlsr-feeds">${cfg.central.feeds.map(feedRow).join("")}</div>
  <button class="pad-btn dlsr-add" data-add="feed">+ Add feed</button>
  <h3 class="dlsr-h">Weather / clock locations</h3><div class="dlsr-head dlsr-wx"><span>Name</span><span>Lat</span><span>Lon</span><span>Time zone</span><span>Units</span><span></span><span>Template (optional)</span><span></span></div>
  <div id="dlsr-wx">${cfg.central.weather.map(wxRow).join("")}</div>
  <button class="pad-btn dlsr-add" data-add="wx">+ Add location</button>
  <div class="pad-actions"><button class="pad-btn orange" id="dlsr-save-central">Save sources</button><span class="dlsr-msg" id="dlsr-central-msg"></span></div>`;
  box.querySelectorAll(".dlsr-add").forEach(b=>b.onclick=()=>{
    const list=document.getElementById(b.dataset.add==="feed"?"dlsr-feeds":"dlsr-wx");
    list.insertAdjacentHTML("beforeend",b.dataset.add==="feed"?feedRow({}):wxRow({units:"metric"}));
  });
  box.onclick=e=>{if(e.target.classList.contains("dlsr-del"))e.target.closest(".dlsr-row").remove()};
  document.getElementById("dlsr-save-central").onclick=saveCentral;
}

async function saveCentral(){
  const msg=document.getElementById("dlsr-central-msg");
  const v=(r,c)=>r.querySelector(c).value.trim();
  const body={
    feeds:[...document.querySelectorAll("#dlsr-feeds .dlsr-row")].map(r=>({
      id:r.dataset.id,name:v(r,".f-name"),url:v(r,".f-url"),prefix:r.querySelector(".f-prefix").value,
      poll_interval:Math.max(1,Number(v(r,".f-poll"))||10)*60})),
    weather:[...document.querySelectorAll("#dlsr-wx .dlsr-row")].map(r=>({
      id:r.dataset.id,name:v(r,".w-name"),latitude:v(r,".w-lat"),longitude:v(r,".w-lon"),
      timezone:v(r,".w-tz")||"UTC",units:r.querySelector(".w-units").value,
      hour12:r.querySelector(".w-h12").checked,template:v(r,".w-tpl")})),
  };
  try{await api("/api/dls/central",body);await load();renderCentral();
    const m=document.getElementById("dlsr-central-msg");m.className="dlsr-msg ok";m.textContent="Saved";}
  catch(e){msg.className="dlsr-msg bad";msg.textContent=e.message}
}

// ---------- per-station editor ----------
// BBC streams carry no song titles: this takes them from the BBC's own now-playing service.
function bbcBox(b){
  let note;
  if(!b.service_id)note=b.enabled?'<span class="dlsr-warn">No BBC station name (such as bbc_radio_two) in the stream URL</span>'
    :'<span class="dlsr-dim">for BBC streams, which carry no song titles</span>';
  else note=`<span class="dlsr-dim">${esc(b.service_id)}${b.enabled&&b.last?" · "+esc(b.last):""}</span>`;
  return `<label class="dlsr-chk dlsr-wrap" title="Song titles from the BBC's own now-playing service (as on bbc.co.uk), held back 30 s to match the stream. Unofficial: the BBC may change it."><input type="checkbox" name="bbc_metadata"${b.enabled?" checked":""}> BBC metadata workaround ${note}</label>`;
}
function dialog(){
  let d=document.getElementById("dlsr-dialog");
  if(!d){d=document.createElement("dialog");d.id="dlsr-dialog";d.className="dlsr-dialog";document.body.appendChild(d)}
  return d;
}
function counter(ta){
  const max=cfg.dls_max,box=ta.parentElement.querySelector(".dlsr-count");
  const long=ta.value.split("\n").map((l,i)=>[i+1,l.trim().length]).filter(([,n])=>n>max);
  box.className="dlsr-count"+(long.length?" bad":"");
  box.textContent=long.length?long.map(([i,n])=>`line ${i}: ${n}/${max}`).join(", "):`max ${max} characters per line`;
}

window.padDlsEdit=async function(id){
  try{await load()}catch(e){alert("Cannot load DLS settings: "+e.message);return}
  const s=station(id);if(!s)return;
  const st=s.settings,d=dialog();
  const feedSel=new Map(st.feeds.map(f=>[f.id,f.count]));
  d.innerHTML=`<form method="dialog" class="dlsr-form">
  <h2>DLS rotation · ${esc(s.name)} <span class="dlsr-dim">radio${s.id}</span></h2>
  <div class="dlsr-grid">
    <label>Rotate every (s)<input name="rotate_interval" type="number" min="5" max="3600" value="${st.rotate_interval}"></label>
    <label>Now playing<select name="now_playing">
      <option value="rotate"${st.now_playing==="rotate"?" selected":""}>One slot in the rotation</option>
      <option value="priority"${st.now_playing==="priority"?" selected":""}>Always on while available</option>
      <option value="off"${st.now_playing==="off"?" selected":""}>Off</option></select></label>
    <label>Now playing prefix<input name="now_playing_prefix" maxlength="40" placeholder="e.g. Now playing:" title="Shown before the artist and song, followed by a space. Empty = none." value="${esc(st.now_playing_prefix||"")}"></label>
  </div>
  <label class="dlsr-chk" title="For streams whose song info reads Title - Artist. Fixes the DLS text, DL+ tags, album art lookups and history."><input type="checkbox" name="swap_artist_title"${st.swap_artist_title?" checked":""}> Swap artist and title (this stream sends Title - Artist)</label>
  <label class="dlsr-chk" title="Shows the stream's song only after album art was found for it, so programme names and adverts stay off the DLS. Needs album art lookup on for this station. MANUAL mode is not affected."><input type="checkbox" name="now_playing_needs_art"${st.now_playing_needs_art?" checked":""}> Only show now playing when album art was found (needs album art lookup on)</label>
  ${bbcBox(s.bbc||{})}
  <label>Custom lines (one per line)<textarea name="lines" rows="5">${esc(st.lines.join("\n"))}</textarea><span class="dlsr-count"></span></label>
  <label>Weather / clock<select name="weather"><option value="">None</option>${cfg.central.weather.map(w=>
    `<option value="${esc(w.id)}"${w.id===st.weather?" selected":""}>${esc(w.name)}</option>`).join("")}</select></label>
  <div class="dlsr-label">RSS headlines</div>
  <div class="dlsr-feeds">${cfg.central.feeds.length?cfg.central.feeds.map(f=>`<div class="dlsr-feedpick" data-id="${esc(f.id)}">
    <label class="dlsr-chk"><input type="checkbox"${feedSel.has(f.id)?" checked":""}> ${esc(f.name)}</label>
    <label class="dlsr-inline">top <input type="number" min="1" max="20" value="${feedSel.get(f.id)||3}"></label></div>`).join("")
    :`<div class="pad-help">No feeds yet: add them under DLS Sources.</div>`}</div>
  <div class="dlsr-grid">
    <label>Top-of-hour text<input name="top_of_hour_text" maxlength="${cfg.dls_max}" placeholder="Empty = off" value="${esc(st.top_of_hour_text)}"></label>
    <label>Shown for (s) from :00<input name="top_of_hour_duration" type="number" min="5" max="3599" value="${st.top_of_hour_duration}"></label>
  </div>
  <div class="pad-actions"><button class="pad-btn orange" value="save" id="dlsr-save">Save</button><button class="pad-btn restart" value="cancel" formnovalidate>Cancel</button><span class="dlsr-msg" id="dlsr-msg"></span></div>
  </form>`;
  const f=d.querySelector("form"),ta=f.elements.lines;
  ta.oninput=()=>counter(ta);counter(ta);
  d.querySelector("#dlsr-save").onclick=async ev=>{
    ev.preventDefault();
    const body={
      rotate_interval:Number(f.elements.rotate_interval.value),
      now_playing:f.elements.now_playing.value,
      now_playing_prefix:f.elements.now_playing_prefix.value.trim(),
      swap_artist_title:f.elements.swap_artist_title.checked,
      now_playing_needs_art:f.elements.now_playing_needs_art.checked,
      bbc_metadata:f.elements.bbc_metadata.checked,
      lines:ta.value.split("\n").map(x=>x.trim()).filter(Boolean),
      weather:f.elements.weather.value,
      feeds:[...d.querySelectorAll(".dlsr-feedpick")].filter(r=>r.querySelector("input[type=checkbox]").checked)
        .map(r=>({id:r.dataset.id,count:Number(r.querySelector("input[type=number]").value)||3})),
      top_of_hour_text:f.elements.top_of_hour_text.value.trim(),
      top_of_hour_duration:Number(f.elements.top_of_hour_duration.value),
    };
    const msg=d.querySelector("#dlsr-msg");
    try{const r=await api("/api/dls/station/"+id,body);s.settings=r.settings;s.bbc=r.bbc;d.close()}
    catch(e){msg.className="dlsr-msg bad";msg.textContent=e.message}
  };
  d.showModal();
};

document.addEventListener("DOMContentLoaded",async()=>{
  try{await load();renderCentral()}catch(e){console.warn("DLS rotation:",e)}
});
})();
