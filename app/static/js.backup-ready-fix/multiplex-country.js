function updateCountryFields(){
  const sel=document.getElementById("country-pack");
  if(!sel) return;
  const p=sel.value.split("|");
  document.getElementById("ecc-field").value=p[2]||"";
  document.getElementById("country-id-field").value=p[3]||"";
  document.getElementById("itu-code-field").value=p[1]||"";
}
document.addEventListener("DOMContentLoaded",()=>{
  const sel=document.getElementById("country-pack");
  if(sel){ sel.addEventListener("change", updateCountryFields); updateCountryFields(); }
});
