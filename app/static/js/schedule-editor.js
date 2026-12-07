// Service form: secondary component flag + primary, and on-air hours (24/7 or time slots).
// Each slot's fields carry its row number (slot_start_3, slot_days_3, ...); the server reads
// whichever rows are there, so new rows only need a number not used yet.
(function(){
"use strict";

function setDisabled(root, disabled){
  root.querySelectorAll("input,select,button").forEach(el => { el.disabled = disabled; });
  root.style.opacity = disabled ? ".45" : "";
  root.style.pointerEvents = disabled ? "none" : "";
}

function startRole(){
  const toggle = document.querySelector("[data-secondary-toggle]");
  const select = document.querySelector("[data-primary-select]");
  if(!toggle || !select) return;
  const own = [...document.querySelectorAll('[name="service_id"],[name="pty"],[name="language"]')]
    .map(el => el.closest("label") || el);
  const alwaysOn = document.querySelector("[data-always-on]");
  const isNew = alwaysOn && alwaysOn.dataset.newSecondaryOff === "true";

  function apply(fromClick){
    const secondary = toggle.checked && !toggle.disabled;
    select.disabled = !secondary;
    // A secondary component takes its service ID, PTY and language from the primary.
    own.forEach(el => setDisabled(el, secondary));
    // A new secondary component starts off air until it is given on-air hours.
    if(fromClick && secondary && isNew && alwaysOn.checked){
      alwaysOn.checked = false;
      alwaysOn.dispatchEvent(new Event("change"));
    }
  }
  toggle.addEventListener("change", () => apply(true));
  apply(false);
}

function startSchedule(){
  const box = document.querySelector("[data-slots]");
  const add = document.querySelector("[data-add-slot]");
  const area = document.querySelector("[data-slot-area]");
  const alwaysOn = document.querySelector("[data-always-on]");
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
    const row = box.querySelector("[data-slot]").cloneNode(true);
    const n = next++;
    row.querySelectorAll("[name]").forEach(el => { el.name = el.name.replace(/_\d+$/, "_" + n); });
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

  // 24/7 greys the slots out. They are not disabled: disabled fields aren't sent, and the
  // server keeps the slots while 24/7 is ticked, so unticking it brings the hours back.
  function greyOut(){
    const on = alwaysOn && alwaysOn.checked;
    area.style.opacity = on ? ".45" : "";
    area.style.pointerEvents = on ? "none" : "";
    area.setAttribute("aria-disabled", on ? "true" : "false");
  }
  if(alwaysOn && area){
    alwaysOn.addEventListener("change", greyOut);
    greyOut();
  }
}

function start(){ startRole(); startSchedule(); }

if(document.readyState === "loading"){
  document.addEventListener("DOMContentLoaded", start, {once:true});
}else{
  start();
}
})();
