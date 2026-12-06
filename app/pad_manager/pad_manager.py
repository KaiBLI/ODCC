#!/usr/bin/env python3
import base64, json, re, subprocess, sys
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, "/home/odr/opendab-control-center")
from core.project import all_services, read_project, service_number  # noqa: E402

PADROOT=Path("/home/odr/pad")
MUX=Path("/home/odr/config/dabmux.conf")
PROJECT=Path("/home/odr/opendab-control-center/config/project.json")

def sh(*args):
    return subprocess.run(args,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT).stdout.strip()

def parse_dls(path):
    if not path.exists():
        return {"display":"","artist":"","title":"","has_metadata":False}
    lines=[x.strip() for x in path.read_text(errors="ignore").splitlines()]
    visible=[]; in_params=False
    for line in lines:
        if line.startswith("##### parameters {"):
            in_params=True; continue
        if line.startswith("##### parameters }"):
            in_params=False; continue
        if in_params: continue
        if line: visible.append(line)
    display=" ".join(visible).strip()
    artist=title=""
    if " - " in display:
        artist,title=display.split(" - ",1)
        artist=artist.strip(); title=title.strip()
    return {"display":display,"artist":artist,"title":title,"has_metadata":bool(display)}

def service_names():
    """{service number: name}; the number is the N in radioN everywhere on the host."""
    names={}
    try:
        for _,pos,s in all_services(read_project(PROJECT)):
            names[service_number(s)]=s.get("name") or s.get("label") or f"Radio {pos}"
    except Exception:
        pass
    if names: return names
    try:
        txt=MUX.read_text()
        for n,block in re.findall(r'srv_radio(\d+)\s*\{(.*?)\}',txt,re.S):
            m=re.search(r'^\s*label\s+"([^"]+)"',block,re.M)
            names[int(n)]=m.group(1) if m else f"Radio {n}"
    except Exception:
        pass
    return names

def services():
    names=service_names()
    status=sh("/usr/bin/supervisorctl","status")
    idxs=list(names) or sorted({int(x) for x in re.findall(r'odcc-audioenc-radio(\d+)',status)})
    out=[]
    for i in idxs:
        d=PADROOT/f"radio{i}"
        meta={}
        try: meta=json.loads((d/"metadata.json").read_text())
        except Exception: pass
        dls=parse_dls(d/"dls.txt")
        mode="AUTO" if dls["has_metadata"] else "MANUAL"
        artist=dls["artist"] if mode=="AUTO" else meta.get("artist","")
        title=dls["title"] if mode=="AUTO" else meta.get("title","")
        pstat=next((x for x in status.splitlines() if x.startswith(f"odcc-padenc-radio{i} ")), "")
        astat=next((x for x in status.splitlines() if x.startswith(f"odcc-audioenc-radio{i} ")), "")
        out.append({
            "id":i,
            "name":names.get(i) or f"Radio {i}",
            "artist":artist,"title":title,"dls":dls["display"],"mode":mode,
            "has_metadata":dls["has_metadata"],
            "pad_running":"RUNNING" in pstat,
            "audio_running":"RUNNING" in astat,
            "logo":f"/api/logo/{i}" if (d/"slides/station-logo.png").exists() else None
        })
    return out

HTML=r'''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>ODCC PAD / DLS / SLS Manager</title><style>
body{margin:0;background:#0c121a;color:#e9eef5;font:14px Arial,sans-serif}.top{padding:18px 28px;border-bottom:1px solid #243140;background:#111923}
h1{margin:0;font-size:20px}.sub{color:#8fa1b5;margin-top:5px}.wrap{padding:22px 28px}.grid{display:grid;gap:16px}
.card{background:#121b25;border:1px solid #263444;border-radius:12px;padding:18px}.head{display:flex;justify-content:space-between;align-items:center;margin-bottom:15px}
.name{font-size:18px;font-weight:700}.ok{color:#55e879}.bad{color:#ff6570}.mode{padding:4px 8px;border-radius:6px;font-size:11px;font-weight:700;margin-left:8px}
.mode.auto{background:#123a22;color:#55e879}.mode.manual{background:#403214;color:#ffd25a}.cols{display:grid;grid-template-columns:1fr 1fr 220px;gap:14px}
label{display:block;color:#8fa1b5;font-size:11px;margin-bottom:5px}input{width:100%;box-sizing:border-box;background:#0c131c;color:#fff;border:1px solid #334355;border-radius:7px;padding:10px}
input:disabled{opacity:.7;background:#101820}.preview{background:#0a1017;border:1px solid #263444;border-radius:8px;padding:12px;margin-top:12px;color:#dfe8f2}
button{border:0;border-radius:7px;padding:9px 13px;background:#1473e6;color:white;font-weight:700;cursor:pointer}.secondary{background:#273444}
.logo{height:76px;width:150px;object-fit:contain;background:#080d12;border:1px solid #263444;border-radius:7px}.actions{display:flex;gap:8px;margin-top:12px}
.note{margin-top:8px;color:#8194aa;font-size:11px}@media(max-width:900px){.cols{grid-template-columns:1fr}}
</style></head><body><div class="top"><h1>PAD / DLS / SLS Manager</h1><div class="sub">OpenDAB Control Center · Auto ICY metadata · Manual fallback · station logo</div></div>
<div class="wrap"><div id="grid" class="grid"></div></div>
<script>
function esc(x){return String(x||'').replace(/[&<>"]/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[m]))}
async function load(){const a=await (await fetch('/api/services',{cache:'no-store'})).json(),g=document.getElementById('grid');g.innerHTML='';
for(const s of a){const auto=s.mode==='AUTO';let c=document.createElement('div');c.className='card';c.innerHTML=`<div class="head"><div class="name">${esc(s.name)} <span style="color:#71849a">radio${s.id}</span><span class="mode ${auto?'auto':'manual'}">${s.mode}</span></div>
<div><span class="${s.audio_running?'ok':'bad'}">● AUDIO</span>&nbsp;&nbsp;<span class="${s.pad_running?'ok':'bad'}">● PAD</span>&nbsp;&nbsp;<span class="${s.has_metadata?'ok':'bad'}">● METADATA</span></div></div>
<div class="cols"><div><label>ARTIST</label><input id="a${s.id}" ${auto?'disabled':''} value="${esc(s.artist)}"></div>
<div><label>TITLE</label><input id="t${s.id}" ${auto?'disabled':''} value="${esc(s.title)}"></div>
<div><label>STATION LOGO / SLS</label>${s.logo?`<img class="logo" src="${s.logo}?x=${Date.now()}">`:'<div class="logo"></div>'}
<input style="margin-top:6px" type="file" accept="image/png,image/jpeg" onchange="logo(${s.id},this)"></div></div>
<div class="preview"><b>DLS:</b> ${esc(s.dls||'—')}</div>
<div class="note">${auto?'AUTO: Artist/Title komen live uit de streammetadata.':'MANUAL: deze stream levert geen metadata; vul Artist/Title zelf in.'}</div>
<div class="actions">${auto?'':'<button onclick="save('+s.id+')">Update Manual DLS</button>'}<button class="secondary" onclick="restart(${s.id})">Restart PAD</button></div>`;g.appendChild(c)}}
async function save(i){let artist=document.getElementById('a'+i).value,title=document.getElementById('t'+i).value;await fetch('/api/metadata/'+i,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({artist,title})});await load()}
async function restart(i){await fetch('/api/restart/'+i,{method:'POST'});setTimeout(load,800)}
function logo(i,inp){let f=inp.files[0];if(!f)return;let r=new FileReader();r.onload=async()=>{await fetch('/api/logo/'+i,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({data:r.result.split(',')[1]})});await load()};r.readAsDataURL(f)}
load();setInterval(load,3000);
</script></body></html>'''

class H(BaseHTTPRequestHandler):
    def sendj(self,obj,code=200):
        b=json.dumps(obj).encode();self.send_response(code);self.send_header("content-type","application/json");self.send_header("content-length",str(len(b)));self.end_headers();self.wfile.write(b)
    def body(self):
        n=int(self.headers.get("content-length","0"));return json.loads(self.rfile.read(n) or b"{}")
    def do_GET(self):
        p=urlparse(self.path).path
        if p in ("/","/pad-manager"):
            b=HTML.encode();self.send_response(200);self.send_header("content-type","text/html; charset=utf-8");self.send_header("content-length",str(len(b)));self.end_headers();self.wfile.write(b);return
        if p=="/api/services": return self.sendj(services())
        m=re.fullmatch(r"/api/logo/(\d+)",p)
        if m:
            f=PADROOT/f"radio{m.group(1)}/slides/station-logo.png"
            if f.exists():
                b=f.read_bytes();self.send_response(200);self.send_header("content-type","image/png");self.send_header("content-length",str(len(b)));self.end_headers();self.wfile.write(b);return
        self.send_error(404)
    def do_POST(self):
        p=urlparse(self.path).path
        m=re.fullmatch(r"/api/metadata/(\d+)",p)
        if m:
            i=int(m.group(1));d=PADROOT/f"radio{i}";d.mkdir(parents=True,exist_ok=True);x=self.body()
            artist=str(x.get("artist","")).strip();title=str(x.get("title","")).strip()
            (d/"metadata.json").write_text(json.dumps({"artist":artist,"title":title},indent=2))
            dls=" - ".join(v for v in (artist,title) if v) or " "
            (d/"dls.txt").write_text(dls+"\n");sh("/usr/bin/supervisorctl","restart",f"odcc-padenc-radio{i}")
            return self.sendj({"ok":True,"dls":dls})
        m=re.fullmatch(r"/api/restart/(\d+)",p)
        if m:return self.sendj({"result":sh("/usr/bin/supervisorctl","restart",f"odcc-padenc-radio{m.group(1)}")})
        m=re.fullmatch(r"/api/logo/(\d+)",p)
        if m:
            i=int(m.group(1));x=self.body();raw=base64.b64decode(x.get("data",""));d=PADROOT/f"radio{i}/slides";d.mkdir(parents=True,exist_ok=True)
            src=d/"upload";src.write_bytes(raw)
            cmd=["/usr/bin/convert",str(src),"-resize","320x240>","-gravity","center","-background","black","-extent","320x240",str(d/"station-logo.png")]
            r=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT);src.unlink(missing_ok=True);sh("/usr/bin/supervisorctl","restart",f"odcc-padenc-radio{i}")
            return self.sendj({"ok":r.returncode==0})
        self.send_error(404)
    def log_message(self,fmt,*args): pass

ThreadingHTTPServer(("0.0.0.0",8091),H).serve_forever()
