// Service form: secondary component flag + primary, on-air hours (24/7 or time slots), and
// bitrate slots and off-air size (runtime reconfiguration).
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

// A list of time-slot rows with add/remove buttons, inside root (on-air hours or bitrate slots).
function startSlots(root){
  const box = root && root.querySelector("[data-slots]");
  const add = root && root.querySelector("[data-add-slot]");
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
}

function startSchedule(){
  const root = document.querySelector("[data-schedule]");
  const area = document.querySelector("[data-slot-area]");
  const alwaysOn = document.querySelector("[data-always-on]");
  startSlots(root);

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

function startReconfig(){
  const root = document.querySelector("[data-reconfig]");
  if(!root) return;
  startSlots(root);
  const toggle = root.querySelector("[data-offair-toggle]");
  const fields = root.querySelector("[data-offair-fields]");
  if(!toggle || !fields) return;
  function apply(){ setDisabled(fields, !toggle.checked); }
  toggle.addEventListener("change", apply);
  apply();
}

function start(){ startRole(); startSchedule(); startReconfig(); }

if(document.readyState === "loading"){
  document.addEventListener("DOMContentLoaded", start, {once:true});
}else{
  start();
}
})();
