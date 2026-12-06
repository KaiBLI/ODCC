
(function(){
"use strict";

function clean(s){return (s||"").replace(/\s+/g," ").trim();}

function byLabel(labelText){
  const labels=[...document.querySelectorAll("label")];
  const l=labels.find(x=>clean(x.textContent).toLowerCase()===labelText.toLowerCase());
  if(!l)return null;
  if(l.htmlFor)return document.getElementById(l.htmlFor);
  return l.querySelector("input,select,textarea") || l.parentElement.querySelector("input,select,textarea");
}

function findField(names){
  for(const n of names){
    const byName=document.querySelector(`[name="${n}"]`);
    if(byName)return byName;
    const byId=document.getElementById(n);
    if(byId)return byId;
  }
  return null;
}

function valueOf(el,fallback="—"){
  if(!el)return fallback;
  if(el.tagName==="SELECT"){
    return clean(el.options[el.selectedIndex]?.text || el.value) || fallback;
  }
  return clean(el.value || el.textContent) || fallback;
}

function getValue(labelNames,fieldNames,fallback="—"){
  for(const l of labelNames){
    const e=byLabel(l);
    if(e)return valueOf(e,fallback);
  }
  const f=findField(fieldNames);
  return valueOf(f,fallback);
}

function buildSummary(){
  if(document.querySelector(".od34d-mux-summary"))return;

  const label=getValue(["Label","Ensemble Label"],["label","ensemble_label"],"Multiplex");
  const shortlabel=getValue(["Short label","Shortlabel"],["shortlabel","short_label"],"—");
  const channel=getValue(["Channel","DAB Channel / Frequency","DAB Channel"],["channel"],"—");
  const freq=getValue(["Frequency"],["frequency"],"—");
  const ecc=getValue(["ECC"],["ecc"],"—");
  // The Country / ECC dropdown's value is "Country|ITU code|ECC|Country ID".
  const pack=(document.getElementById("country-pack")?.value || "").split("|");
  const country=pack[0] || "—";
  const itu=pack[1] || "ECC";
  const mode=getValue(["Transmission Mode"],["transmission_mode","mode"],"Mode I");

  const s=document.createElement("section");
  s.className="od34d-mux-summary";
  s.innerHTML=`
    <div class="od34d-mux-summary-card">
      <div class="od34d-mux-summary-icon">MUX</div>
      <div><small>Ensemble</small><b>${label}</b><span>Shortlabel: ${shortlabel}</span></div>
    </div>
    <div class="od34d-mux-summary-card">
      <div class="od34d-mux-summary-icon">CH</div>
      <div><small>DAB Channel</small><b>${channel}</b><span>${freq !== "—" ? freq+" MHz" : ""}</span></div>
    </div>
    <div class="od34d-mux-summary-card">
      <div class="od34d-mux-summary-icon">${itu}</div>
      <div><small>Region / ECC</small><b>${ecc}</b><span>${country}</span></div>
    </div>
    <div class="od34d-mux-summary-card">
      <div class="od34d-mux-summary-icon">TX</div>
      <div><small>Transmission</small><b>${mode}</b><span>ODR-DabMux configuration</span></div>
    </div>`;

  const main=document.querySelector(".main");
  const header=main?.querySelector(".topbar");
  if(header && header.nextSibling){
    header.parentNode.insertBefore(s,header.nextSibling);
  }else if(main){
    main.insertBefore(s,main.firstChild);
  }
}

function professionalizeFields(){
  // Find the main multiplex form.
  const form=[...document.querySelectorAll("form")].find(f=>
    f.querySelector('input,select') &&
    /save|multiplex|configuration/i.test(clean(f.textContent))
  ) || document.querySelector("form");

  if(!form)return;

  // Don't destroy known layout containers. If there is no explicit grid,
  // wrap direct field blocks into our professional grid.
  let grid=form.querySelector(".form-grid,.editor-grid,.two-col");
  if(!grid){
    const candidates=[...form.children].filter(el=>{
      if(el.matches("button,input[type='submit'],.notice,.info-box,.hint"))return false;
      return !!el.querySelector?.("input,select,textarea");
    });

    if(candidates.length>=4){
      grid=document.createElement("div");
      grid.className="od34d-field-grid";
      candidates[0].parentNode.insertBefore(grid,candidates[0]);
      candidates.forEach(el=>{
        el.classList.add("od34d-field");
        grid.appendChild(el);
      });
    }
  }

  // accent readonly informational values
  form.querySelectorAll("input[readonly],input:disabled").forEach(x=>x.classList.add("od34d-accent-value"));

  // Save button into professional footer bar
  const submit=form.querySelector('button[type="submit"],input[type="submit"]');
  if(submit && !submit.closest(".od34d-savebar")){
    const bar=document.createElement("div");
    bar.className="od34d-savebar";
    const text=document.createElement("div");
    text.className="od34d-savebar-text";
    text.innerHTML="<b>Multiplex configuration</b><span>Changes are saved in ODCC and then synchronised with the mux config.</span>";
    submit.parentNode.insertBefore(bar,submit);
    bar.append(text,submit);
  }
}

function refreshSummary(){
  const old=document.querySelector(".od34d-mux-summary");
  if(old)old.remove();
  buildSummary();
}

function start(){
  if(location.pathname!=="/multiplex")return;
  document.body.classList.add("od34d-multiplex");
  buildSummary();
  professionalizeFields();

  document.querySelectorAll("input,select").forEach(el=>{
    el.addEventListener("change",refreshSummary);
  });
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",start,{once:true});
}else{
  start();
}
})();
