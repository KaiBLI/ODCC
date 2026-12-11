#!/usr/bin/env python3
import json, subprocess
from pathlib import Path
APP=Path('/home/odr/opendab-control-center'); PROJECT=APP/'config/project.json'

def clean_label(v,fallback):
    s=str(v or fallback or '').strip() or fallback
    return s[:16]

def is_subsequence(short,full):
    pos=0
    for c in short:
        pos=full.find(c,pos)
        if pos<0:return False
        pos+=1
    return True

def valid_short(short,full):
    short=str(short or '')
    return 1<=len(short)<=8 and is_subsequence(short,full)

def derive_short(full): return full[:8]

def num_ok(v):
    try:int(str(v),0);return True
    except:return False

def main():
    d=json.loads(PROJECT.read_text()); muxes=d.get('multiplexes') or []
    if not muxes: raise SystemExit('FOUT: geen multiplex in project.json')
    mux=muxes[0]; changes=[]; errors=[]; warnings=[]
    label=clean_label(mux.get('label'),'OpenDAB')
    if label!=mux.get('label'): changes.append(f'Ensemble label -> {label!r}'); mux['label']=label
    sl=str(mux.get('shortlabel') or '')
    if not valid_short(sl,label):
        fixed=derive_short(label); mux['shortlabel']=fixed; changes.append(f'Ensemble shortlabel {sl!r} -> {fixed!r}')
    if not num_ok(mux.get('ensemble_id','0x0')): errors.append('Ongeldige Ensemble ID')
    seen_sid={}; seen_ports={}
    for i,s in enumerate(mux.get('services',[]),1):
        name=clean_label(s.get('name'),f'Service{i}')
        if name!=s.get('name'): changes.append(f'Service {i} label {s.get("name")!r} -> {name!r}'); s['name']=name
        sl=str(s.get('shortlabel') or '')
        if not valid_short(sl,name):
            fixed=derive_short(name); s['shortlabel']=fixed; changes.append(f'Service {i} shortlabel {sl!r} -> {fixed!r}')
        sid=str(s.get('service_id') or '')
        if not num_ok(sid): errors.append(f'Service {i}: ongeldige Service ID {sid!r}')
        elif sid in seen_sid: errors.append(f'Duplicate Service ID {sid}: {seen_sid[sid]} en {i}')
        else: seen_sid[sid]=i
        try:
            port=int(s.get('zmq_port'))
            if port in seen_ports: errors.append(f'Duplicate input port {port}: {seen_ports[port]} en {i}')
            else: seen_ports[port]=i
        except: errors.append(f'Service {i}: ongeldige input port')
        try:
            if int(s.get('bitrate',0) or 0)<=0: errors.append(f'Service {i}: ongeldige bitrate')
        except: errors.append(f'Service {i}: ongeldige bitrate')
        src=str((s.get('encoder') or {}).get('source_url') or '').strip()
        if not src and not (s.get('encoder') or {}).get('external'): warnings.append(f'Service {i} {name}: AudioEnc source_url is leeg')
    if changes:
        tmp=PROJECT.with_name(PROJECT.name+'.v031.tmp'); tmp.write_text(json.dumps(d,indent=4,ensure_ascii=False)+'\n'); tmp.replace(PROJECT)
    print('=== ODCC v0.31 PRE-FLIGHT ==='); print('Services:',len(mux.get('services',[])))
    for x in changes: print(' FIX:',x)
    for x in warnings: print(' WARN:',x)
    for x in errors: print(' ERROR:',x)
    try:
        ntp=subprocess.check_output(['timedatectl','show','-p','NTPSynchronized','--value'],text=True).strip(); print('NTP synchronised:',ntp)
        if ntp.lower()!='yes': warnings.append('NTP is niet gesynchroniseerd')
    except: print('NTP synchronisation: onbekend')
    if errors: raise SystemExit(2)
    print('PRE-FLIGHT: OK')
if __name__=='__main__':main()
