
(function(){
"use strict";
function findCards(){
  const editButtons=[...document.querySelectorAll("a,button")].filter(e=>/Edit Config/i.test((e.textContent||"").trim()));
  const cards=[];
  editButtons.forEach(btn=>{
    let el=btn.parentElement;
    while(el&&el!==document.body){
      const t=(el.textContent||"");
      if(/Bitrate/i.test(t)&&/Sample rate/i.test(t)&&/Output/i.test(t)){cards.push(el);break}
      el=el.parentElement;
    }
  });
  return [...new Set(cards)];
}
function init(){
  if(location.pathname!=="/encoders")return;
  document.body.classList.add("od34f-encoders");
  const cards=findCards();
  cards.forEach(c=>c.classList.add("od34f-encoder-card"));
  if(cards.length){
    const parent=cards[0].parentElement;
    if(cards.every(c=>c.parentElement===parent))parent.classList.add("od34f-card-grid");
  }
}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",init,{once:true});else init();
})();
