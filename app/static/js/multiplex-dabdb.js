function updateCountryFields(){
  const sel = document.getElementById("country-pack");
  if(!sel) return;
  const p = sel.value.split("|");
  document.getElementById("itu-code-field").value = p[1] || "";
  document.getElementById("ecc-field").value = p[2] || "";
  document.getElementById("country-id-field").value = p[3] || "";
}
function updateChannelFields(){
  const sel = document.getElementById("channel-pack");
  if(!sel) return;
  const p = sel.value.split("|");
  document.getElementById("channel-field").value = p[0] || "";
  document.getElementById("frequency-field").value = p[1] || "";
}
// ITU region from the ECC's table: 0xA_ = Americas, 0xD_/0xE_ = Africa/Europe.
// 0xF_ (Asia/Pacific) mixes regions 1 and 3, so no region is shown for it.
function ituRegion(ecc){
  const d = (ecc || "").toUpperCase().replace(/^0X/, "").charAt(0);
  if(d === "A") return 2;
  if(d === "D" || d === "E") return 1;
  return null;
}
function esc(s){
  return String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
}
function updateRegionInfo(){
  const val = id => (document.getElementById(id)?.value || "").trim() || "—";
  const country = (document.getElementById("country-pack")?.value || "").split("|")[0] || "—";
  const ecc = val("ecc-field");
  const region = ituRegion(ecc);
  const tag = document.getElementById("itu-region-tag");
  if(tag) tag.textContent = "WorldDAB" + (region ? " / ITU Region " + region : "");
  const help = document.getElementById("country-help");
  if(help) help.innerHTML =
    "<b>" + esc(country) + "</b><br>" +
    (region ? "ITU Region " + region + ": " : "") +
    "<b>ECC " + esc(ecc) + "</b>, <b>Country ID " + esc(val("country-id-field")) + "</b>, <b>ITU " + esc(val("itu-code-field")) + "</b>.<br>" +
    "DAB block <b>" + esc(val("channel-field")) + "</b> = <b>" + esc(val("frequency-field")) + " MHz</b>.";
}
document.addEventListener("DOMContentLoaded", () => {
  const c = document.getElementById("country-pack");
  const ch = document.getElementById("channel-pack");
  if(c){ c.addEventListener("change", updateCountryFields); updateCountryFields(); }
  if(ch){ ch.addEventListener("change", updateChannelFields); updateChannelFields(); }
  [c, ch].forEach(el => el && el.addEventListener("change", updateRegionInfo));
  updateRegionInfo();
});
