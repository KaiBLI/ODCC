import json,time
from pathlib import Path
F=Path("/home/odr/opendab-control-center/run/audiolevels.json")
def read_audio_levels():
    try: data=json.loads(F.read_text())
    except Exception: data={}
    now=time.time(); out={}
    for k,v in data.items():
        ts=float(v.get("updated",0) or 0)
        out[str(k)]={
            "left":int(v.get("left",0) or 0),
            "right":int(v.get("right",0) or 0),
            "age":max(0,now-ts) if ts else 9999,
            "active":bool(ts and now-ts<2.5)
        }
    return out
