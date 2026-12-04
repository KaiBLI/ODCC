async function updateSystem(){
  try{
    const r = await fetch('/api/system');
    const d = await r.json();
    const set = (id, val) => {
      const el = document.getElementById(id);
      if(el) el.textContent = val;
    };
    set('sys-time', String(d.time).slice(0,5));
    set('sys-cpu', d.cpu_load + '%');
    set('sys-ram', d.ram_percent + '%');
    set('sys-disk', d.disk_percent + '%');
    set('sys-temp', d.temperature === null ? 'n/a' : Math.round(d.temperature) + '°C');
    set('sys-uptime', d.uptime);
  }catch(e){}
}
setInterval(updateSystem, 2000);
updateSystem();
