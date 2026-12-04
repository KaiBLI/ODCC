(function(){
"use strict";

function text(el){
  return (el && el.textContent || "").replace(/\s+/g," ").trim();
}

function findRows(){
  const candidates=[...document.querySelectorAll(
    "tr,.service-row,.od33-service-row,.service-card,[class*='service-row']"
  )];

  return candidates.filter(row=>{
    const t=text(row);
    return /\bEncoder\s*\d+\b/i.test(t) &&
           (/\bREADY\b/i.test(t) || /\bNO AUDIO\b/i.test(t) || /\bAUDIO\b/i.test(t));
  });
}

function normaliseEncoderBox(row){
  row.classList.add("od39c-service-row");

  const nodes=[...row.querySelectorAll("div,section,article")];
  const box=nodes.find(el=>{
    const t=text(el);
    return /^Encoder\s*\d+/i.test(t) &&
           (/\bAUDIO\b/i.test(t) || /\bNO AUDIO\b/i.test(t)) &&
           t.length < 350;
  });

  if(box){
    box.classList.add("od39c-encoder-box");

    // Mark likely dB readouts to prevent -60.0 dB from wrapping into 2 lines.
    [...box.querySelectorAll("span,div,b,strong")].forEach(el=>{
      const t=text(el);
      if(/^-?\d+(?:\.\d+)?\s*dB$/i.test(t) || /^-∞\s*dB$/i.test(t)){
        el.classList.add("od39c-db");
      }
    });
  }

  // Keep action area vertically centered.
  const buttons=[...row.querySelectorAll("button,a")];
  const actionParent=buttons.length ? buttons[buttons.length-1].parentElement : null;
  if(actionParent) actionParent.classList.add("od39c-actions");
}

function init(){
  if(location.pathname!=="/") return;
  findRows().forEach(normaliseEncoderBox);
}

if(document.readyState==="loading"){
  document.addEventListener("DOMContentLoaded",()=>setTimeout(init,350),{once:true});
}else{
  setTimeout(init,350);
}

// Dashboard meter/status scripts update the DOM repeatedly.
// Re-apply classes without changing the content.
setInterval(init,2000);
})();