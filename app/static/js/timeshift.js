/* Timeshift panel on the encoder page: the recording on a time line (left = oldest kept,
   right = now), where playback is, the delay point, and the recorder's state and disk use.
   Data: GET /api/timeshift/<number> (core/timeshift.py read_status). */
(function(){
"use strict";
const panel=document.querySelector("[data-ts-status]");
if(!panel)return;
const number=panel.dataset.tsStatus;
const $=s=>panel.querySelector(s);
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

function dur(sec){
  if(sec==null||!isFinite(sec))return "—";
  sec=Math.max(0,Math.round(sec));
  const h=Math.floor(sec/3600),m=Math.floor(sec%3600/60),s=sec%60;
  if(h)return `${h} h ${String(m).padStart(2,"0")} min`;
  if(m)return `${m} min ${String(s).padStart(2,"0")} s`;
  return `${s} s`;
}
function clock(t){
  if(!t)return "—";
  const d=new Date(t*1000),now=new Date();
  const hm=d.toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"});
  return d.toDateString()===now.toDateString()?hm:d.toLocaleDateString([], {weekday:"short"})+" "+hm;
}
function bytes(n){
  if(n==null)return "—";
  const u=["B","KB","MB","GB","TB"];let i=0;
  while(n>=1024&&i<u.length-1){n/=1024;i++}
  return (i?n.toFixed(n<10?2:1):n)+" "+u[i];
}

function draw(d){
  const now=d.now, target=d.delay_target||d.settings.delay_minutes*60||0;
  const oldest=d.oldest||now;
  // The window: the delay plus a margin, or everything kept if that is longer.
  const span=Math.max(target*1.15, now-oldest, 3600);
  const left=now-span, x=t=>Math.min(100,Math.max(0,(t-left)/span*100));
  const tl=$("[data-ts-timeline]");
  let html="";
  for(const [a,b] of d.runs||[]){
    html+=`<span class="ts-run" style="left:${x(a)}%;width:${Math.max(.3,x(b)-x(a))}%" title="Recorded ${esc(clock(a))} – ${esc(clock(b))}"></span>`;
  }
  if(target&&d.settings.enabled)html+=`<span class="ts-target" style="left:${x(now-target)}%" title="Delay point: now − ${esc(dur(target))}"></span>`;
  if(d.running&&d.position)html+=`<span class="ts-play" style="left:${x(d.position)}%" title="Playing audio from ${esc(clock(d.position))}"><b>${d.mode==="timeshift"?"▶ "+esc(dur(now-d.position))+" ago":d.mode==="fill"?"▶ live (gap)":"▶ live"}</b></span>`;
  tl.innerHTML=html;
  // Axis: a tick every hour (every 6 h for a long window)
  const step=span>36*3600?6*3600:span>12*3600?2*3600:3600;
  let ax="";
  const first=Math.ceil(left/step)*step;
  for(let t=first;t<=now;t+=step){
    const p=x(t);if(p>3&&p<94)ax+=`<span style="left:${p}%">${esc(clock(t))}</span>`;
  }
  ax+=`<span class="ts-now" style="left:100%">now</span>`;
  $("[data-ts-axis]").innerHTML=ax;
}

function facts(d){
  const s=d.settings, rows=[];
  const target=s.delay_minutes*60;
  if(!s.enabled){
    rows.push(["Status","Off: the encoder reads the source directly"]);
  }else if(!d.running){
    rows.push(["Status",d.active?`Not running yet: deploy the AudioEnc config (program ${esc(d.program)})`
      :"On, but the source isn't an HTTP(S) stream, so there is nothing to record"]);
  }else{
    const mode=d.mode==="timeshift"?`Timeshifted: ${dur(d.delay_now)} behind`
      :d.mode==="fill"?"Live, filling a gap in the recording":"Live";
    rows.push(["Playing",`<b>${esc(mode)}</b> · ${esc(d.reason||"")}`]);
    const built=d.covered_since?now()-d.covered_since:0;
    if(d.mode==="live"||(d.delay_now&&target>d.delay_now+60)){
      const pct=target?Math.min(100,built/target*100):0;
      rows.push(["Built up",`${dur(built)} of ${dur(target)} (${pct.toFixed(0)}%)`
        +(d.ready_at&&d.ready_at>now()?` · enough at ${esc(clock(d.ready_at))}`:"")]);
    }
    if(d.pending_switch)rows.push(["Next switch",`${esc(clock(d.pending_switch))} (${esc(d.pending_reason)}, ${s.switch==="immediate"?"immediately":"top of the hour"})`]);
    const r=d.recorder||{};
    const src=[r.kind&&r.kind.toUpperCase(),d.codec&&d.codec.toUpperCase()].filter(Boolean).join(" · ");
    rows.push(["Recorder",`${esc(r.state||"—")}${src?" · "+esc(src):""}${r.message?` · <span class="ts-warn">${esc(r.message)}</span>`:""}`]);
    rows.push(["Encoder",d.clients?"connected":"<span class=\"ts-warn\">not connected</span>"]);
    if(d.title)rows.push(["Song now",esc(d.title)]);
  }
  rows.push(["Recording",d.oldest?`${esc(clock(d.oldest))} – ${esc(clock(d.head))} · ${d.chunks||0} files`:"nothing recorded"]);
  rows.push(["Disk",`${bytes(d.bytes)} used · ${bytes(d.disk_free)} free${d.disk_low?' · <span class="ts-warn">below the 2 GB minimum: recording paused</span>':""}`]);
  rows.push(["Folder",`<code>${esc(d.dir)}</code>`]);
  $("[data-ts-facts]").innerHTML=rows.map(([k,v])=>`<dt>${k}</dt><dd>${v}</dd>`).join("");
  $("[data-ts-tag]").textContent=!s.enabled?"Off":d.mode==="timeshift"?"Timeshifted":d.mode==="fill"?"Timeshifted · gap":"Live";
  $("[data-ts-actions]").hidden=!(!s.enabled&&d.bytes>0);
}

let offset=0;   // server clock − browser clock
const now=()=>Date.now()/1000+offset;

async function refresh(){
  try{
    const r=await fetch(`/api/timeshift/${number}`,{cache:"no-store"});
    const d=await r.json();
    if(!d.ok)throw new Error(d.error||r.status);
    offset=d.now-Date.now()/1000;
    draw(d);facts(d);
  }catch(e){
    $("[data-ts-facts]").innerHTML=`<dt>Status</dt><dd class="ts-warn">Cannot read the timeshift status: ${esc(e.message)}</dd>`;
  }
}

$("[data-ts-clear]").addEventListener("click",async()=>{
  if(!confirm("Delete this station's timeshift recording?"))return;
  const msg=$("[data-ts-msg]");
  try{
    const r=await fetch(`/api/timeshift/${number}/clear`,{method:"POST"});
    const d=await r.json();
    if(!d.ok)throw new Error(d.error);
    msg.textContent=`Deleted ${bytes(d.freed)}.`;
  }catch(e){msg.textContent=e.message}
  refresh();
});

// The delay is required while the timeshift is on.
const form=document.querySelector("form[action^='/encoders/save']");
const on=form&&form.querySelector("[data-ts-enabled]");
if(on){
  const hours=form.querySelector("[name=timeshift_hours]"),mins=form.querySelector("[name=timeshift_minutes]");
  const check=()=>{
    const total=(+hours.value||0)*60+(+mins.value||0);
    hours.setCustomValidity(on.value==="true"&&total<1?"Set the delay (hours and/or minutes) to use the timeshift.":"");
  };
  [on,hours,mins].forEach(el=>el.addEventListener("input",check));
  on.addEventListener("change",check);check();
}

refresh();setInterval(refresh,5000);
})();
