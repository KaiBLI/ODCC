// Time slots of a secondary component's on-air schedule (service editor).
// Each slot's fields carry its row number (slot_start_3, slot_days_3, ...); the server
// reads whichever rows are there, so new rows only need a number not used yet.
(function(){
"use strict";

function start(){
  const box = document.querySelector("[data-slots]");
  const add = document.querySelector("[data-add-slot]");
  if(!box || !add) return;

  let next = box.querySelectorAll("[data-slot]").length;

  function clear(row){
    row.querySelectorAll("input").forEach(el => {
      if(el.type === "checkbox") el.checked = false;
      else el.value = "";
    });
    row.querySelectorAll("select").forEach(el => { el.selectedIndex = 0; });
  }

  add.addEventListener("click", () => {
    const template = box.querySelector("[data-slot]");
    const row = template.cloneNode(true);
    const n = next++;
    row.querySelectorAll("[name]").forEach(el => {
      el.name = el.name.replace(/_\d+$/, "_" + n);
    });
    clear(row);
    box.appendChild(row);
  });

  box.addEventListener("click", e => {
    const btn = e.target.closest("[data-remove-slot]");
    if(!btn) return;
    const row = btn.closest("[data-slot]");
    // Keep one row to copy from: the last one is emptied instead of removed.
    if(box.querySelectorAll("[data-slot]").length > 1) row.remove();
    else clear(row);
  });
}

if(document.readyState === "loading"){
  document.addEventListener("DOMContentLoaded", start, {once:true});
}else{
  start();
}
})();
