(function(){
  "use strict";

  const ITEMS = [
    {match:/ODR-DabMux/i, href:"/multiplex", key:"dabmux"},
    {match:/AudioEnc/i, href:"/encoders", key:"audioenc"},
    {match:/PAD\s*\/\s*SLS/i, href:"/pad", key:"pad"},
    {match:/Supervisor/i, href:null, key:"supervisor"}
  ];

  function findCard(regex){
    const cards=[...document.querySelectorAll(".status-card")];
    return cards.find(c=>regex.test((c.textContent||"").replace(/\s+/g," ").trim())) || null;
  }

  function unwrapBadAnchor(card){
    let a=card.parentElement;
    if(!a || a.tagName!=="A") return card;

    // If this anchor accidentally contains several status cards, remove the
    // shared anchor while preserving every card in-place.
    const n=a.querySelectorAll(".status-card").length;
    if(n>1){
      const parent=a.parentNode;
      while(a.firstChild) parent.insertBefore(a.firstChild,a);
      parent.removeChild(a);
    }
    return card;
  }

  function ensureLink(card, href, key){
    unwrapBadAnchor(card);

    let parent=card.parentElement;
    if(href){
      if(parent && parent.tagName==="A"){
        parent.href=href;
        parent.classList.add("odcc-top-status-link");
        parent.dataset.odccStatus=key;
        return parent;
      }

      const a=document.createElement("a");
      a.href=href;
      a.className="odcc-top-status-link";
      a.dataset.odccStatus=key;
      card.parentNode.insertBefore(a,card);
      a.appendChild(card);
      return a;
    }else{
      // Supervisor should not inherit an accidental /pad link.
      if(parent && parent.tagName==="A"){
        const gp=parent.parentNode;
        gp.insertBefore(card,parent);
        if(parent.children.length===0) parent.remove();
      }
      card.dataset.odccStatus=key;
      return card;
    }
  }

  function repair(){
    const found={};

    for(const item of ITEMS){
      const card=findCard(item.match);
      if(card) found[item.key]=ensureLink(card,item.href,item.key);
    }

    const nodes=["dabmux","audioenc","pad","supervisor"]
      .map(k=>found[k])
      .filter(Boolean);

    if(nodes.length < 2) return;

    // Put the four top status items into one clean row.
    // Use the common parent if possible; otherwise create a dedicated grid
    // exactly where the first status item currently lives.
    let parents=nodes.map(n=>n.parentElement);
    let common=parents.every(p=>p===parents[0]) ? parents[0] : null;

    if(common){
      common.classList.add("odcc-top-status-grid");
    }else{
      const first=nodes[0];
      const grid=document.createElement("div");
      grid.className="odcc-top-status-grid odcc-top-status-grid-generated";
      first.parentNode.insertBefore(grid,first);

      for(const n of nodes){
        // After the previous anchor bug, individual nodes can live in
        // different wrappers. Moving only the status items is intentional.
        grid.appendChild(n);
      }
    }
  }

  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded",repair,{once:true});
  }else{
    repair();
  }
})();