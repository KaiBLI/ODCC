# Changelog

All notable ODCC release changes are documented here.

## [Unreleased]

### Added
- **Loop file** checkbox on the encoder page, for `file:///` sources. The file plays through VLC
  in real time and repeats (`-L --input-repeat=65535`) without restarting the encoder. A looped
  `.wav` goes through VLC too, as odr-audioenc reads a WAV file directly faster than real time,
  which overflows the mux's input and makes the audio stutter.
  - A plain path as the source (such as `/home/odr/encoder-clips/promo.mp2`) is given to VLC as a
    `file:///` URL, as VLC can't open a bare path. A path to anything but a `.wav` or `.raw` file
    now goes through VLC with the File input type too.
  - The command preview on the encoder page now builds the source the same way as the real
    command.
- **BBC metadata workaround**: a per-station checkbox in the DLS rotation settings (PAD / SLS
  page), under the now playing options. BBC streams carry no song titles. With the box ticked, the
  station takes its titles from the BBC's own now-playing service, the one bbc.co.uk and BBC
  Sounds use.
  - The BBC station name (such as `bbc_radio_two`) is read from the stream URL and shown beside
    the checkbox, with the last title found.
  - Each title is held back 30 seconds, so it changes with the stream's audio.
  - DLS, DL+, album art, history and the artist/title swap all work as for other stations.
  - With timeshift on, the recorder saves the BBC titles with the audio they belong to.
  - Speech programmes, and repeats with no track list, have no song title.
  - The BBC service is unofficial, so the BBC may change it.
- **Timeshift** (Audio Encoders → Edit). Records a station's stream and broadcasts it after a
  delay, for example UK stations 8 hours later on Pacific time.
  - Settings: on/off, the delay in hours and minutes, switching at the top of the hour or
    immediately, and the buffer folder (default `/home/odr/timeshift`).
  - The station plays live while the recording builds up, then cuts over to the recording from
    *delay* ago. The encoder keeps running, so there is no break on air.
  - A shorter delay jumps forward. A longer one keeps playing until enough is recorded, then
    jumps back.
  - Gaps in the recording (the source dropped) are filled with live audio while they last; then
    playback goes back to the recording at exactly the delay. They don't hold back the build-up.
  - HLS (BBC) reconnects leave no gap: the recorder carries on from the next segment.
  - After a reboot (the timeshift process down for more than a minute), the station plays live
    until the delay has built up again.
  - Works with Icecast/SHOUTcast and HLS (BBC) streams, and with the Bauer stream key.
  - Song titles are delayed with the audio, so DLS, DL+ and album art match what is on air.
  - The encoder page shows a timeline of the recording and where playback is, how far the delay
    has built up, the next switch, the recorder's state and disk use.
  - Each station runs an `odcc-timeshift-radioN` supervisor program. See `docs/timeshift.md`.
- The **Service Manager** table has a **Service ID** column, next to the service name, as on the
  dashboard (a dash for a secondary component, which shares its primary's ID). The line under
  the name shows the short label. To make room, the audio meter and the PTY / language chips
  fit their columns; below 1500px wide the Language column is left out.
- **Swap artist and title**: a per-station checkbox in the DLS rotation settings (PAD / SLS page)
  for streams whose song info reads `Title - Artist`. The engine swaps the two as it reads the
  stream, so the DLS text, DL+ tags, album art lookups and Now Playing history all get them the
  right way round. Free text with no ` - ` in it is left alone, and stations in MANUAL mode are
  not affected.
- **Only show now playing when album art was found**: a per-station checkbox in the DLS rotation
  settings. The stream's song goes on the DLS only once album art was found for it, so programme
  names, adverts and other non-music titles stay off. Until then (and while the lookup runs) the
  station's other DLS lines rotate as usual. Needs album art lookup on for the station; MANUAL
  mode is not affected.
- The dashboard's **Now Playing** card shows the song's **album art** when the station found it
  (album art lookup on, on the PAD / SLS page), with the station logo as a small badge in the
  corner. Otherwise, or if the cover can't be loaded, it shows the station logo as before.
- **Service tables** (dashboard and Service Manager): secondary components are listed under their
  primary service and numbered from it. The 8th primary service is **8**, or **8.1** once it has a
  secondary component, which is **8.2** (then 8.3 and so on). Primary services are numbered without
  their secondaries. A secondary whose primary is missing is listed last as **?**. The numbering
  is for display only: the edit, encoder, delete and audio meter links still follow each service's
  place in the ensemble.
- Both tables have a **Type** column (DAB or DAB+). The protection column is headed **EEP/UEP**
  and shows the configured protection (`UEP 3`, `EEP 3-A`); the Service Manager used to show
  nothing for UEP. The dashboard now shows each service's **CU**, and its **PTY** and **language**
  with their names, as the Service Manager does.
- **Station art in the dashboard's service list**: each service's tile shows its station art in
  place of its number. The tile keeps its look: the theme's gradient as a thin frame and a bevel
  over the picture. Logos of any shape are centred on a dark backing. A service without station art,
  or whose picture fails to load, keeps its numbered tile.
- **Now playing prefix** in each station's DLS rotation (PAD / SLS page): text such as
  `Now playing:` shown before the artist and song, followed by a space, up to 40 characters. The
  DL Plus artist and title tags still mark only the artist and the title. It applies to the stream's
  title and to a manual artist and title, but not to manual free text, which is shown as typed.
  The song history and album art lookup are unaffected.
- **Album art** on the PAD / SLS page. Each station has two switches: **Look up album art** and
  **Add to slideshow**. odcc-metadata-engine looks up the cover of each song as its artist and title
  change (only those two are sent), from the source chosen on the page: iTunes Search (default), Deezer,
  or MusicBrainz + Cover Art Archive. The old song's cover leaves the slideshow at once. Free radio text
  and songs with no cover found show none. Files go in `pad/radio<N>/art/album.jpg` and `album.json`;
  the slide is `slides/album-art.jpg`, there only while Add to slideshow is on.
- **Station art** has its own place, `pad/radio<N>/art/station.png` (up to 1024 px), apart from its
  320x240 slideshow copy `slides/station-logo.png`. Other pages use it through `/api/station-art/<N>`
  (Now Playing already does). Uploads are converted with ffmpeg, which ODCC already installs, instead
  of ImageMagick, and now accept WebP and GIF as well. Stations uploaded before this keep working from
  their slide until their art is next uploaded.
- **Encoder** choice per service, which replaces the port fields: each service has a drop-down choosing
  its encoder. **ODCC encoder** is the built-in one, which ODCC now always points at the service's
  input. **External encoder** means an encoder outside ODCC: ODCC deploys no program for it, and the
  service and Encoders pages show the address to send to (`tcp://<server>:<port>`). The ZMQ/TCP input
  port and Output URL fields are gone. ODCC picks a free port for a new service and keeps existing ones.
  An external encoder can't follow scheduled bitrate changes, so a service with bitrate slots can't
  use one. ODCC's DLS and slideshow don't reach an external encoder.
- **Listen** on the Now Playing page: a Listen button on each station plays it in the browser as it
  goes on air, with a player bar (volume, stop). The ensemble's EDI output is decoded by EDInbark's
  stream server and relayed by ODCC (`/api/listen/<ensemble>/<station>/stream.aac`). Install it with
  `sudo ./install-edinbark.sh`, and switch on the ensemble's EDI TCP output. See `docs/listening.md`.
- **Theme** on the Settings page: choose the interface's highlight colour from predefined gradients (Ember,
  ODCC's orange, by default; Sunset, Rose, Violet, Ocean, Lagoon, Aurora, Steel). The stylesheets'
  accent oranges are recoloured as they are served, and the active menu entry and orange buttons get the
  theme's gradient. Status colours (green, amber, red) stay as they are. Kept in `config/branding/theme.json`.
- **Logo** on the Settings page: upload a PNG, JPEG, WebP or GIF (up to 2 MB) to replace the logo at the top
  left of every page, or go back to the ODCC logo. Kept in `config/branding/`.
- **Now Playing** page (sidebar; it used to open the dashboard): every station of the ensemble selected at
  the top as a card with its logo, the song or programme on air and for how long, the DLS text actually on
  air when the rotation shows something else, AUTO/manual, and its state (on air, no metadata, encoder
  stopped, off air with when it is back). Each card lists the recently played songs, which
  odcc-metadata-engine now records per station (`/home/odr/pad/radio<N>/history.json`, also manual updates).
  Refreshes every 10 seconds, with a filter box. The dashboard's Now Playing rotation likewise cycles only
  through the selected ensemble's stations.
- The **PAD / SLS** page has the ensemble drop-down and shows only the selected ensemble's stations. DLS
  Sources (RSS feeds, weather/clock) stay shared by all ensembles.
- **Transmission** page (sidebar) for EasyDABv2 transmitters: add each one by DNS name or IP address (with
  its web login) and assign it to an ensemble. The page reads every transmitter every 20 seconds: on-air
  state, ETI input, the frequency it transmits on, transmit power (output amplitude, 0-255), DAC current
  and TII. On the **Multiplex** page each assigned transmitter has its TII (Main/Sub Id), transmit power
  and DAC current, with the live value beside each field; the frequency is the ensemble's channel.
  **Save and apply** writes them to the transmitter, which restarts (a few seconds off air). Assigning a
  transmitter to an ensemble (or to a different one) applies that ensemble's settings to it at once, which
  also restarts it; unassigned transmitters and unchanged assignments are left alone. Changing an
  ensemble's channel or ZMQ output port writes it to its transmitters the same way. Each write also points
  the transmitter's ETI input at this server's address (found automatically, or set on the Transmission page)
  and the ensemble's ZMQ output port, as a client. Every write is read back
  before the transmitter is rebooted, and its previous settings are kept in
  `/home/odr/config/transmitters/`. See
  `docs/transmitters.md`.
- **Visuals** page (sidebar), for the ensemble selected at the top: a pie of the capacity in use now (free
  capacity in white) and a stacked chart of each sub-channel's size over the next 24 hours, following bitrate
  slots and off-air sizes, with a table of the same figures. With runtime reconfiguration the sizes now come
  from odcc-scheduler's tracking of the running mux. Each primary service gets its own colour, and its
  secondary components a lighter tone of it.
- DLS rotation per station (PAD page, **DLS rotation** button): now playing, custom
  lines, a weather/clock line and RSS headlines rotate at a set interval, with an
  optional top-of-hour line. Now playing can also be set to always-on or off.
- Central **DLS Sources** on the PAD page: RSS/Atom feeds and weather/clock
  locations (Open-Meteo, no API key). Each station picks any number of feeds, with
  its own headline count per feed, and one weather location.
- DL+ artist/title tags for now playing are written by the metadata engine.
- **Bauer stream key** per encoder: `tools/odcc_streamkey.sh` adds a fresh skey (UNIX
  timestamp) to the stream URL every time supervisor starts the encoder.
- Per-ensemble **ETI TCP output port** and **ZMQ output metadata** (`allowmetadata`) on the
  multiplex page.
- **EDI output** per ensemble (multiplex page): tick "EDI output" and give a TCP port that
  EDI receivers connect to, a UDP destination address and port, or both.
- **ZMQ output** can be switched off per ensemble (on by default). Its port is then free. ODCC
  refuses a config with ZMQ and EDI both off and no ETI TCP port.
- United States and Canada in the multiplex page's country list.
- **Secondary service components**: tick "This is a secondary component" on a service and
  pick its primary. Radios list it under the primary service (like BBC Radio 4's Daily
  Service), which gives it its service ID, PTY and language; it has its own label (FIG 1/4),
  subchannel, encoder and PAD. It is written after the primary's component in dabmux.conf.
- **On-air hours** for every service: 24/7 (the default), or time slots by weekday and time
  range, repeating every N weeks, with optional start and end dates. A new secondary
  component starts off air until it is given hours.
- New `odcc-scheduler` daemon: off air, it disables the service's subchannel input over
  ODR-DabMux's telnet remote control (`set sub_radioN enable 0`) and stops its encoder; on
  air, it starts the encoder and enables the input. The service stays in the ensemble, so
  radios still list it, and the mux is never restarted. Scheduled encoders no longer start
  on their own.
- Capacity: CU on air now, off air now, and the peak on air at once by the schedules, on
  the dashboard and the config page. Off-air services keep their subchannel, so the
  allocated total stays what ODR-DabMux reserves and checks.
- **Scheduled runtime reconfiguration** (experimental, needs ODR-DynamicDabMux): tick
  "Runtime reconfiguration" on the multiplex page, then give services **bitrate slots** (time
  slots with their own bitrate and protection) and, for services with on-air hours,
  **drop from the ensemble while off air** (below). `odcc-scheduler` resizes the sub-channels over the mux's remote control
  (`reconfig_stage` / `reconfig_apply`, announce or splice) without restarting the mux, and
  restarts each changed encoder at its new bitrate once the mux has switched. ODCC refuses a
  schedule that needs more than 864 CU at any moment. See `docs/scheduled-reconfiguration.md`.
- **Drop from the ensemble while off air** (service page, Bitrate schedule; replaces "Shrink the
  sub-channel while off air"): while a service or secondary component with on-air hours is off air, it
  is taken out of the ensemble, service and sub-channel, so radios stop listing it and its CU are free
  (`set srv_radioN dropped 1`, or `set comp_radioN dropped 1` for a component on its own;
  ODR-DynamicDabMux `4779af2` or later). Such services start dropped (`dropped true` in dabmux.conf).
  Going on air, the sub-channel is resized to its slot first, the service is restored, and then its
  encoder and input start; going off air, the input and encoder stop first. The start check counts only
  the services that start in the ensemble, and the peak only those on air, so the dropped services may
  add up to more than 864 CU. Greyed out on a primary service that has secondary components.

### Fixed
- The **Volume / Gain** slider and the **Audio Limiter** switch had gone from the Audio Encoders
  page. They found each card by its "Output" row, which became "Input port" when ODCC started
  managing the ports. They now look for the encoder card itself.
- **Runtime reconfiguration**: an encoder could run at a different bitrate from its resized
  sub-channel. Its bitrate file was written as soon as a resize was staged, so an encoder that
  started or restarted itself before the mux switched took the new bitrate while the mux still
  carried the old one. Then nothing corrected it.
  - odcc-scheduler now keeps each encoder at the size its sub-channel actually has in the mux. The
    file is written only once the mux has switched.
  - Every few seconds it reads the bitrate each running encoder was started with (from `/proc`). An
    encoder that doesn't match is restarted, whatever caused the mismatch, at most every 30 s.
  - An encoder due to start while its sub-channel is switching waits for the switch.
  - Every encoder in an ensemble with runtime reconfiguration on now reads its bitrate file, not
    only those with bitrate slots, so deleting a slot mid-slot is handled too. Those encoders
    restart once when this version is deployed.
- Updating ODCC (`install.sh`, and so a redeploy) no longer deletes what ODCC saves in its `config/`
  folder: the uploaded **logo** and **theme** (`config/branding/`) and the **audio gains**
  (`config/audio-gain.json`) were lost on every update. The whole folder is now kept.
- The dashboard's **Edit** (✎) and **Encoder** (↻) buttons opened the service below the one
  clicked.
- The dashboard's column headings drifted to the right of their columns.
- **Bauer stream key**: the key is now harvested from a playlist, as the old encoder scripts did,
  instead of being the current UNIX time, which Bauer refuses. Each time an encoder with the option
  on starts, `tools/odcc_streamkey.sh -H <harvest URL>` takes the skey from the playlist's stream URL.
  If the playlist can't be fetched, it uses the last key it got. The metadata engine uses the same key
  to read these stations' song titles. The harvest URL is set on the Settings page (**Bauer stream key**,
  with a **Test** button) and defaults to
  `http://www.radiofeeds.net/playlists/bauer.pls?station=kissnational-mp3`. radiofeeds.net leaves the
  key out for `curl`'s own User-Agent, so ODCC sends its own.
- **Peak on air** (Settings and the dashboard) now counts bitrate slots when runtime reconfiguration
  is on: a station in a slot counts at the slot's size, smaller or larger. Before, every station
  counted at its normal size. **On air now** does the same, and its "off air" figure is now what
  the sub-channels hold at the moment, not the start sizes. A dropped station counts 0 CU on the
  Visuals page and in these figures.
- Updating ODCC (`install.sh`) no longer deletes `config/scheduler-state.json`.
- Stream URLs containing `%` (such as BBC `...audio%3d96000...`) broke the supervisor config;
  they are now escaped as `%%`.

### Changed
- `odcc-metadata-engine` is now the only writer of `radioN/dls.txt`.
- ODR-AudioEnc no longer gets `-w`/`-W`: it would overwrite the rotation with the
  stream title. Every encoder restarts once when this version is deployed.
- Short labels are kept as typed: spaces stay in dabmux.conf (`BBC R1` was written as
  `BBCR1`), and saving a service or ensemble no longer turns them into capitals.
- Services per host raised from 16 to 96 (`odcc-auto-services`, metadata engine).

## [0.5.0-beta.3] - 2026-09-08

### Fixed
- Debian 13 installer now enables the official `non-free` component when
  `odr-audioenc` has no APT installation candidate.
- ODR-AudioEnc 3.6.0 can therefore be installed on Debian 13 amd64/arm64
  systems whose initial APT configuration only contains `main`.

## [0.5.0-beta.2] - 2026-09-08
### Added
- Universal Debian 13 installer for amd64 and arm64.
### Fixed
- Intel/AMD servers are no longer rejected by the ARM64-only preflight.

## [0.5.0-beta.1] - 2026-09-08

### Added
- Portable Debian 13 / aarch64 installation package.
- Preflight, health-check, backup, update and uninstall workflow.
- Dynamic DAB/DAB+ service management.
- Dynamic ODR-AudioEnc and ODR-PadEnc provisioning.
- Multiplex/service management GUI.
- Professional dashboard and service READY indication.
- Dashboard Now Playing/metadata display.
- Audio VU/level presentation.
- Per-service audio gain.
- Per-service optional audio limiter using FFmpeg `alimiter`.
- PAD/DLS/SLS and metadata management.
- Automatic project-to-DabMux synchronisation.
- About/credits information.

### Changed
- GUI evolved to the current dark broadcast-control layout.
- Service and encoder handling is no longer limited to a small fixed set.
- Limiter architecture is per-service and configuration-driven.

### Removed
- Legacy/cancelled polling-based `odcc-audio-limiter-manager`.
- Legacy fixed-service assumptions from current supported workflows.

### Beta notes
- Intended for trusted-LAN deployment.
- Fresh-machine and long-duration field testing is still required before a
  stable 1.0 release.
