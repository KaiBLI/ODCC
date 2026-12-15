# Timeshift

Timeshift records a station's stream and broadcasts it after a delay, so a UK station can be
heard at UK times in another time zone (for example, 8 hours later in the Pacific time zone).

## Turning it on

On the station's **Audio Encoders → Edit** page, in the **Timeshift** section:

| Setting | What it does |
|---|---|
| Timeshift | On or Off. |
| Delay | Hours and minutes, from 1 minute to 72 hours. Required while it is on. |
| Switch to the timeshift | **At the top of the hour** or **Immediately**. This setting decides when the station cuts over from live to the recording. It also decides when a changed delay takes effect. |
| Buffer folder | Where the recording is kept. Leave it empty to use `/home/odr/timeshift`. The station's files go in `radioN/` inside the folder. The `odr` user must be able to write there. |

Save the page. ODCC applies the new encoder configuration within a few seconds; the
**Deploy AudioEnc Config** button does the same. Turning the timeshift on briefly restarts the
station's encoder, because the encoder now reads the timeshift player instead of the source.

The source must be an HTTP(S) stream: Icecast, SHOUTcast or HLS, such as the BBC's `.m3u8`
streams. If the **Bauer stream key** option is on, the recorder fetches a fresh key each time it
connects.

## What happens

1. **Building up.** The station plays live, a few seconds behind the source, while the
   recording grows.
2. **Cut-over.** Once the recording covers the whole delay, the station switches
   to the recording from *delay* ago. Depending on the setting, it switches straight away or at
   the next top of the hour. The encoder keeps running, so there is no break on air.
3. **Timeshifted.** The station plays the recording, *delay* behind the source.

**Changing the delay** while it runs:
- **Shorter:** playback jumps forward, straight away or at the top of the hour.
- **Longer:** playback carries on at the old delay until enough is recorded, then jumps back.

**Gaps in the recording.** The timeshift keeps to the delay set. If the recording has a gap
at the playback point, for example because the source dropped for a minute, the station plays
live for as long as the gap lasts. It then goes back to the recording at exactly the delay, so
the gap doesn't shorten or lengthen the delay.
- **Gaps don't hold back the build-up:** reconnect gaps are filled live when they're played.
- **HLS streams (BBC) leave no gap on a reconnect.** The recorder carries on from the next
  segment after the last one it saved, as long as the playlist still has it. The log says
  `HLS carried on from segment …`. If it was down too long and the segment is gone, the log
  says so and that stretch is a gap.

**After a reboot**, or any time the timeshift process was down for more than a minute, the
station plays live until the recording since then covers the delay again. These breaks are
kept in `breaks.json` in the station's folder. A quicker restart, such as a redeploy, carries
on with the timeshift straight away.

**Song titles.** The recorder saves each song title with the time it came in. The DLS text, DL+
tags, album art and Now Playing history all follow the delayed audio. BBC HLS streams carry no
song titles. For BBC stations, tick **BBC metadata workaround** in the station's DLS rotation settings (PAD / SLS page): the recorder
then saves the BBC's own now-playing titles with the audio they belong to.

## Status

The **Timeshift** panel on the encoder page updates every 5 seconds. It shows:
- a timeline of what is recorded, where playback is, and the delay point;
- whether the station is live or timeshifted, and why;
- how far the recording has built up, and when it will be enough;
- the next switch, if one is waiting;
- the recorder's state, and whether the encoder is connected;
- disk use and free space.

When the timeshift is off, **Delete recording** removes the station's recording.

## Resizing (runtime reconfiguration)

A bitrate slot or any other resize changes only the encoder's DAB bitrate. odcc-scheduler restarts
the encoder at the new bitrate once the mux has switched. The timeshift process is not touched.

- The recording is the source stream as received, so a resize doesn't change it, its disk use or
  the delay.
- Playback runs on its own clock whether or not the encoder is connected. While the encoder
  restarts, the audio of those few seconds is missed on air, as for a live station. Playback
  doesn't pause or fall further behind.
- A reconnecting encoder is first sent the last 3 seconds of audio, so it refills quickly.
- The stream key (Bauer) belongs to the recorder, so an encoder restart doesn't fetch a new key.

## Disk space

The recording is saved exactly as the source sends it, so its size follows the stream's bitrate.
ODCC keeps the delay plus one hour:

| Stream | 8 h delay (9 h kept) |
|---|---|
| 96 kbps | ~390 MB |
| 128 kbps | ~520 MB |
| 320 kbps | ~1.3 GB |

If free space on the disk falls below 2 GB, the recorder stops saving. Live playback still works.

## Behind the scenes

- **Program.** Each timeshifted station has a supervisor program, `odcc-timeshift-radioN`, that
  runs `scripts/odcc_timeshift.py N`. The program keeps recording when the encoder is stopped or
  the station is off air. The station's encoder reads `http://127.0.0.1:<19000+N>/radioN`.
- **Logs.** The program writes to `logs/odcc-timeshift-radioN.log`.
- **Files in the station's folder:**
  - `<start ms>-<length ms>.mp3|.aac`: the recording, in chunks of about 10 seconds;
  - `titles.jsonl`: song titles, with the time each came in;
  - `now.json`: what is playing now, which the metadata engine reads;
  - `status.json`: the encoder page's status;
  - `state.json`: lets a quick restart resume the timeshift.
- **Code.** See `core/timeshift.py`.
