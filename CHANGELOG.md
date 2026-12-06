# Changelog

All notable ODCC release changes are documented here.

## [Unreleased]

### Added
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
- United States and Canada in the multiplex page's country list.
- **Secondary service components** (Services page, **+ Secondary** on a service): a
  second audio component with its own label, subchannel and stream, listed by radios
  under its primary service. It is written after the primary's component in
  dabmux.conf, with its label sent as FIG 1/4.
- **On-air schedules** for secondary components: time slots by weekday and time range,
  repeating every N weeks, with optional start and end dates. The component stays in
  the ensemble all the time, so a scan always finds it; outside its schedule its
  encoder carries a fallback stream and the DLS says it is off air (custom text with
  `{label}` and `{next}`). New `odcc-scheduler` daemon switches the encoder at slot
  boundaries, through `tools/odcc_schedule_exec.py`.

### Fixed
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
