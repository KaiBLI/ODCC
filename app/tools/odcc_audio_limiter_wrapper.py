#!/usr/bin/env python3
import signal, subprocess, sys
LIMIT_DBFS=-1.0
LIMIT_LINEAR=10.0**(LIMIT_DBFS/20.0)

def _take_arg(args, flag, default=None):
    if flag in args:
        i=args.index(flag)
        if i+1<len(args): return args[i+1]
    for item in args:
        if item.startswith(flag+'='): return item.split('=',1)[1]
    return default

def _remove_pair(args, flag):
    out=[]; i=0
    while i<len(args):
        if args[i]==flag and i+1<len(args): i+=2
        elif args[i].startswith(flag+'='): i+=1
        else: out.append(args[i]); i+=1
    return out

def build_commands(odr):
    if not odr or odr[0]!='/usr/bin/odr-audioenc':
        raise ValueError('expected /usr/bin/odr-audioenc command')
    channels=int(_take_arg(odr,'-c','2')); rate=int(_take_arg(odr,'-r','48000'))
    gain_raw=_take_arg(odr,'--audio-gain',None)
    if gain_raw is None: gain_raw=_take_arg(odr,'-g','0.0')
    try: gain=max(-20.0,min(6.0,float(gain_raw)))
    except Exception: gain=0.0
    enc=list(odr)
    enc=_remove_pair(enc,'--audio-gain'); enc=_remove_pair(enc,'-g')
    ff=['/usr/bin/ffmpeg','-hide_banner','-loglevel','warning','-nostdin']
    if '-v' in enc:
        uri=_take_arg(enc,'-v')
        if not uri: raise ValueError('missing -v input')
        enc=_remove_pair(enc,'-v'); enc=_remove_pair(enc,'-C')
        ff += ['-i',uri,'-vn']
    elif '-i' in enc:
        source=_take_arg(enc,'-i'); fmt=str(_take_arg(enc,'-f','wav')).lower()
        if not source: raise ValueError('missing -i input')
        enc=_remove_pair(enc,'-i'); enc=_remove_pair(enc,'-f')
        if fmt=='raw': ff += ['-f','s16le','-ar',str(rate),'-ac',str(channels),'-i',source]
        else: ff += ['-i',source]
        ff += ['-vn']
    else:
        raise ValueError('unsupported input: expected -v or -i')
    filters=[]
    if abs(gain)>0.0001: filters.append(f'volume={gain:.1f}dB')
    filters.append(f'alimiter=limit={LIMIT_LINEAR:.6f}:attack=5:release=50:level=false')
    ff += ['-af',','.join(filters),'-ac',str(channels),'-ar',str(rate),'-f','wav','pipe:1']
    enc += ['-i','-','-f','wav','--audio-gain','0.0']
    return ff,enc,gain

def main():
    if len(sys.argv)<5 or sys.argv[1]!='--radio' or '--' not in sys.argv:
        print('usage: wrapper --radio N -- /usr/bin/odr-audioenc ...',file=sys.stderr); return 2
    radio=int(sys.argv[2]); sep=sys.argv.index('--'); odr=sys.argv[sep+1:]
    try: ff,enc,gain=build_commands(odr)
    except Exception as exc:
        print(f'ODCC limiter radio{radio}: {exc}',file=sys.stderr); return 2
    print(f'ODCC radio{radio}: LIMITER ON {LIMIT_DBFS:.1f} dBFS | pre-limiter gain {gain:+.1f} dB',file=sys.stderr,flush=True)
    ffmpeg=subprocess.Popen(ff,stdout=subprocess.PIPE)
    encoder=subprocess.Popen(enc,stdin=ffmpeg.stdout)
    if ffmpeg.stdout: ffmpeg.stdout.close()
    def stop(*_):
        for p in (encoder,ffmpeg):
            try: p.terminate()
            except Exception: pass
    signal.signal(signal.SIGTERM,stop); signal.signal(signal.SIGINT,stop)
    rc=encoder.wait()
    try: ffmpeg.terminate()
    except Exception: pass
    try: ffmpeg.wait(timeout=3)
    except Exception:
        try: ffmpeg.kill()
        except Exception: pass
    return rc
if __name__=='__main__': raise SystemExit(main())
