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
document.addEventListener("DOMContentLoaded", () => {
  const c = document.getElementById("country-pack");
  const ch = document.getElementById("channel-pack");
  if(c){ c.addEventListener("change", updateCountryFields); updateCountryFields(); }
  if(ch){ ch.addEventListener("change", updateChannelFields); updateChannelFields(); }
});
