# Listening on the Now Playing page

Each station card on **Now Playing** has a **Listen** button. You hear what ODR-DabMux puts on air:
the ensemble's EDI output is decoded on the server by EDInbark's stream server
(https://github.com/KaiBLI/Edinbark) and relayed by ODCC to the browser as AAC.

```
ODR-DabMux --EDI TCP--> edinbark-stream-server (127.0.0.1:5991) --AAC--> ODCC /api/listen/... --> browser
```

## Setup

1. Install the stream server (once; run again to update it):

   ```shell
   sudo ./install-edinbark.sh
   ```

   It installs Rust in `/opt/edinbark` if needed, builds `edinbark-stream-server` from source there
   (a few minutes the first time), installs it in `/usr/local/bin` and runs it under supervisor as
   `edinbark-stream-server`, listening on 127.0.0.1:5991 only and allowed to read EDI from
   127.0.0.1 only. `sudo ./install-edinbark.sh --remove` takes it away.

2. On the **Multiplex** page of each ensemble to listen to, switch on the **EDI output** with a
   TCP port, then on **Settings** use **Generate all ensemble configs** and **Restart** that
   ensemble's ODR-DabMux (off air for a few seconds) for it to take effect.

Until both are done the Listen buttons are greyed out, and the page says which one is missing.

## Notes

- One station at a time. **Stop** (or leaving the page) closes the stream; the stream server stops
  decoding a station when nobody listens to it.
- Secondary components can't be listened to on their own: the stream server finds a station's audio
  by service ID, and a secondary component shares its primary's.
- Expect a delay of a few seconds behind the air.
- The audio is re-encoded to AAC for the browser, so it is a monitor, not a bit-exact copy.
- Logs: `/home/odr/opendab-control-center/logs/edinbark-stream-server.std{out,err}.log`.
