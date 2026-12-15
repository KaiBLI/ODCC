import base64, json, re, urllib.request
from pathlib import Path

from .project import all_services, read_project, service_number
from . import album_art, bbc_metadata, station_art

PADROOT=Path("/home/odr/pad")
PROJECT=Path("/home/odr/opendab-control-center/config/project.json")
MUX=Path("/home/odr/config/dabmux.conf")
HELPER="http://127.0.0.1:8092"
INVALID_META={"","-","--","unknown","unknown artist","unknown title","stream","radio","ui","uu","n/a","none"}

def _helper_get(path):
    try:
        with urllib.request.urlopen(HELPER+path,timeout=2) as r:
            return json.loads(r.read().decode())
    except Exception:
        return {"ok":False,"programs":{}}

def _helper_post(path):
    try:
        req=urllib.request.Request(HELPER+path,data=b"",method="POST")
        with urllib.request.urlopen(req,timeout=4) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        return {"ok":False,"result":str(e)}

def _services_by_number():
    try:
        return {service_number(s):s for _,_,s in all_services(read_project(PROJECT))}
    except Exception:
        return {}

def _names(services=None):
    """{service number: name} for every service, from project.json, else from dabmux.conf."""
    names={}
    try:
        project=read_project(PROJECT)
        for _,pos,s in all_services(project):
            names[service_number(s)]=s.get("name") or s.get("label") or f"Radio {pos}"
    except Exception: pass
    if names:return names
    try:
        txt=MUX.read_text()
        for n,block in re.findall(r'srv_radio(\d+)\s*\{(.*?)\}',txt,re.S):
            m=re.search(r'^\s*label\s+"([^"]+)"',block,re.M)
            names[int(n)]=m.group(1) if m else f"Radio {n}"
    except Exception: pass
    return names

def _parse_dls(path):
    if not path.exists():
        return {"display":"","artist":"","title":"","valid":False}

    lines=[x.strip() for x in path.read_text(errors="ignore").splitlines()]
    visible=[]
    inp=False
    for line in lines:
        if line.startswith("##### parameters {"):
            inp=True
            continue
        if line.startswith("##### parameters }"):
            inp=False
            continue
        if inp:
            continue
        if line:
            visible.append(line)

    display=" ".join(visible).strip()
    if not display:
        return {"display":"","artist":"","title":"","valid":False}

    artist=""
    title=""
    if " - " in display:
        artist,title=[x.strip() for x in display.split(" - ",1)]
        bad=lambda v:v.strip().lower() in INVALID_META
        if artist and title and not bad(artist) and not bad(title):
            return {"display":display,"artist":artist,"title":title,"valid":True}

    # Free-form DLS / programme text is valid metadata too.
    bad=lambda v:v.strip().lower() in INVALID_META
    if not bad(display):
        return {"display":display,"artist":"","title":display,"valid":True}

    return {"display":"","artist":"","title":"","valid":False}

def _logo_data(path):
    if not path or not path.exists(): return None
    try:return "data:image/png;base64,"+base64.b64encode(path.read_bytes()).decode()
    except Exception:return None

def station_now(i):
    """What station i is playing: {"artist", "title", "dls" (the text on air now), "mode", "has_metadata",
    "updated" (when the metadata engine last read the stream, AUTO only), "ok"}."""
    d=PADROOT/f"radio{i}"
    meta={}
    try: meta=json.loads((d/"metadata.json").read_text())
    except Exception: pass
    dls=_parse_dls(d/"dls.txt")
    forced=""
    try: forced=(d/"metadata_mode.txt").read_text(errors="ignore").strip().upper()
    except Exception: pass
    mode="MANUAL" if forced=="MANUAL" else "AUTO"
    auto={}
    if mode=="AUTO":
        # dls.txt may be showing another line of the rotation: take now playing from the
        # metadata engine's last ICY result instead.
        try: auto=json.loads((d/"auto_metadata.json").read_text())
        except Exception: pass
        if auto.get("ok"):
            artist,title=auto.get("artist",""),auto.get("title","")
        elif auto:
            artist=title=""
        else:
            artist,title=(dls["artist"],dls["title"]) if dls["valid"] else ("","")
        has_meta=bool(artist or title)
    else:
        artist,title=meta.get("artist",""),meta.get("title","")
        has_meta=dls["valid"]
    return {"artist":artist,"title":title,"dls":dls["display"] if dls["valid"] else "","mode":mode,
            "has_metadata":has_meta,"updated":auto.get("updated"),"ok":auto.get("ok") if auto else None}

def _album_art(i,service):
    settings=album_art.station_settings(service)
    state=album_art.read_state(i) if settings["lookup"] else {}
    url=None
    try:
        url=f"/api/pad/album-art/{i}/image?v={int(album_art.display_path(i).stat().st_mtime)}"
    except OSError: pass
    return {"lookup":settings["lookup"],"slideshow":settings["slideshow"],"status":state.get("status",""),
            "artist":state.get("artist",""),"title":state.get("title",""),"provider":state.get("provider",""),
            "error":state.get("error",""),"url":url if settings["lookup"] else None}

def _bbc(i,service):
    """The BBC metadata workaround's checkbox, the BBC name found in the stream URL, and the
    last result the metadata engine recorded (auto_metadata.json)."""
    s=bbc_metadata.station_settings(service)
    last=""
    if s["enabled"]:
        try:
            auto=json.loads((PADROOT/f"radio{i}"/"auto_metadata.json").read_text(errors="ignore"))
            if str(auto.get("source_url","")).startswith("bbc:"):
                last=auto.get("display","") if auto.get("ok") else auto.get("reason","")
        except Exception: pass
    return {**s,"last":last}

def list_pad_services():
    names=_names()
    services=_services_by_number()
    stat=_helper_get("/status")
    programs=stat.get("programs",{})
    numbers=list(names) or sorted(int(k[len("odcc-audioenc-radio"):]) for k in programs
                                    if re.fullmatch(r"odcc-audioenc-radio\d+",k))
    out=[]
    # "id" is the service's permanent number: /api/pad/*/{id} and /home/odr/pad/radio{id}.
    for i in numbers:
        d=PADROOT/f"radio{i}"
        now=station_now(i)
        artist,title,dls,mode,has_meta=now["artist"],now["title"],now["dls"],now["mode"],now["has_metadata"]
        out.append({
            "id":i,
            "name":names.get(i) or f"Radio {i}",
            "artist":artist,
            "title":title,
            "dls":dls,
            "mode":mode,
            "has_metadata":has_meta,
            "pad_running":programs.get(f"odcc-padenc-radio{i}",{}).get("state")=="RUNNING",
            "audio_running":programs.get(f"odcc-audioenc-radio{i}",{}).get("state")=="RUNNING",
            "logo_data":_logo_data(station_art.current(i)),
            "album_art":_album_art(i,services.get(i) or {}),
            "bbc":_bbc(i,services.get(i) or {}),
        })
    return out

def set_manual_metadata(index,artist,title):
    d=PADROOT/f"radio{index}"; d.mkdir(parents=True,exist_ok=True)
    artist=(artist or "").strip(); title=(title or "").strip()
    (d/"metadata_mode.txt").write_text("MANUAL\n")
    (d/"metadata.json").write_text(json.dumps({"artist":artist,"title":title},indent=2))
    dls=" - ".join(v for v in (artist,title) if v) or " "
    (d/"dls.txt").write_text(dls+"\n")
    from .now_playing import record
    record(index,artist,title)
    _helper_post(f"/restart/pad/{index}")
    return {"ok":True,"dls":dls}

def set_auto_mode(index):
    d=PADROOT/f"radio{index}"; d.mkdir(parents=True,exist_ok=True)
    (d/"metadata_mode.txt").write_text("AUTO\n")
    return {"ok":True,"mode":"AUTO"}

def restart_pad(index):
    return _helper_post(f"/restart/pad/{index}")

def save_logo(index,b64data):
    """New station art (core/station_art.py), and its slide."""
    try:
        station_art.save(index,base64.b64decode(b64data or ""))
    except Exception as e:
        return {"ok":False,"message":str(e)}
    _helper_post(f"/restart/pad/{index}")
    return {"ok":True,"message":""}
