(function(){
  "use strict";

  function esc(x){
    return String(x||"").replace(/[&<>"]/g,m=>({
      "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"
    }[m]));
  }

  async function fetchPad(){
    const r=await fetch("/api/pad/services",{cache:"no-store"});
    if(!r.ok) throw new Error("PAD API");
    return await r.json();
  }

  function allTextNodes(){
    const out=[];
    const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
    let n;
    while((n=w.nextNode())) out.push(n);
    return out;
  }

  function findServiceRow(port){
    const rx=new RegExp("\\bZMQ\\s+"+port+"\\b","i");
    const node=allTextNodes().find(n=>rx.test(n.nodeValue||""));
    if(!node) return null;

    let el=node.parentElement;
    let candidate=null;

    while(el && el!==document.body){
      const txt=(el.textContent||"").replace(/\s+/g," ").trim();
      const rect=el.getBoundingClientRect();
      const zmqCount=(txt.match(/\bZMQ\s+90\d{2}\b/gi)||[]).length;

      if(
        zmqCount===1 &&
        /Service ID/i.test(txt) &&
        /Bitrate/i.test(txt) &&
        /\bREADY\b/i.test(txt) &&
        rect.width>800 &&
        rect.height>=70 &&
        rect.height<=180
      ){
        candidate=el;
        break;
      }

      if(zmqCount>1) break;
      el=el.parentElement;
    }

    return candidate;
  }

  function directChildContaining(row, selector){
    const target=row.querySelector(selector);
    if(!target) return null;
    let el=target;
    while(el.parentElement && el.parentElement!==row){
      el=el.parentElement;
    }
    return el.parentElement===row ? el : null;
  }

  function directNameChild(row,port){
    const rx=new RegExp("\\bZMQ\\s+"+port+"\\b","i");
    for(const child of row.children){
      const txt=(child.textContent||"").replace(/\s+/g," ").trim();
      if(rx.test(txt) && !/Service ID/i.test(txt) && !/Bitrate/i.test(txt)){
        return child;
      }
    }
    return null;
  }

  function nowPlaying(s){
    if(s.artist && s.title) return s.artist+" - "+s.title;
    if(s.dls) return s.dls;
    if(s.artist) return s.artist;
    if(s.title) return s.title;
    return "Geen metadata";
  }

  function buildMeta(s){
    const auto=s.mode==="AUTO";
    const text=nowPlaying(s);

    const el=document.createElement("div");
    el.className="dashboard-pad-meta";
    el.dataset.padId=String(s.id);
    el.innerHTML=
      `<div class="dashboard-pad-meta-top">`+
      `<span class="pad-mode ${auto?"auto":"manual"}">${esc(s.mode)}</span>`+
      `<span class="pad-now" title="${esc(text)}">${esc(text)}</span>`+
      `</div>`+
      `<div class="dashboard-pad-meta-bottom">`+
      `<span class="pad-state ${s.pad_running?"ok":"bad"}">${s.pad_running?"● PAD":"● PAD OFF"}</span>`+
      `<span class="meta-state ${s.has_metadata?"ok":"bad"}">${s.has_metadata?"● METADATA":"● NO META"}</span>`+
      `</div>`;
    return el;
  }

  async function render(){
    let services;
    try{
      services=await fetchPad();
    }catch(e){
      return;
    }

    document.querySelectorAll(".dashboard-pad-meta").forEach(el=>el.remove());

    for(const s of services){
      const port=9000+Number(s.id);
      const row=findServiceRow(port);
      if(!row) continue;

      const meta=buildMeta(s);

      // Exact requested dashboard placement:
      // service name block | NOW PLAYING metadata | VU meter | Service ID ...
      const vuChild=directChildContaining(row,".dashboard-audio-meter");
      const nameChild=directNameChild(row,port);

      if(vuChild && vuChild.parentElement===row){
        row.insertBefore(meta,vuChild);
      }else if(nameChild && nameChild.parentElement===row){
        nameChild.insertAdjacentElement("afterend",meta);
      }else{
        // Safe fallback inside the confirmed service row.
        const kids=[...row.children];
        row.insertBefore(meta,kids[Math.min(2,kids.length)]||null);
      }
    }
  }

  function start(){
    render();
    setTimeout(render,600);
    setTimeout(render,1500);
    setInterval(render,3000);
  }

  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded",start,{once:true});
  }else{
    start();
  }
})();
