# OpenDAB Control Center (ODCC) - KaiBLI Enhanced Edition (tm)

## AI Disclosure
Yes, I used AI for a lot of the enhancements. Honestly, I've been torn about this stuff because this was mostly a project to have a tool for my own needs. As this work extended functionality and could be useful for others, I didn't want to vault it and keep the repo private. I don't believe in gatekeeping stuff, so it's here. Use it or don't. Don't @ me over it. Accordingly, I won't be doing any pull requests with the original project as I don't want to contaminate other FOSS projects with AI. I don't know the level of AI usage, if any, in the original repo, and I'm not responsible for it. I'm also not responsible if someone decides to lift stuff from this repo and do their own pull requests. This project by Jeffrey Mackay (JMK) is released under a Source Available - Non-Commercial license. It permits derivative works provided original crepitation to Jeffrey and the continued maintenance of the SA-NC license. I'm not a programmer, I don't know how to code and I didn't write this code outside of minor tweaks. I cannot attest for its quality and it is provided without warranty. Use it at your own risk - While Jeffrey may permit this repo for commercial use, I personally do not advise it even with permission as I do not warrant this code for safe use for commercial broadcasts. NOT FOR COMMERCIAL USE. USAGE OF THIS REPO OR JMK'S REPO FOR COMMERCIAL USE REQUIRES PERMISSION FROM JEFFREY MACKAY. 


**A web-based control center for DAB/DAB+ multiplexing built around the ODR-mmbTools ecosystem.**

> **Current release:** `v0.5.0-beta.3a`  
> **Status:** Beta / testing release  
> **Platform:** Debian 13 (Trixie), amd64 or arm64 — PC, server or Raspberry Pi  
> **License:** Source Available – Non-Commercial Use  
> **Author:** Jeffrey Mackay (JMK)

OpenDAB Control Center (ODCC) provides a single browser-based interface for configuring, operating and monitoring a small-scale DAB/DAB+ multiplex. It brings service configuration, audio encoders, PAD/DLS/SLS metadata, multiplex control, status information and operational tooling together in one interface.

ODCC is an independent project. It is **not an official Open Digital Radio / ODR-mmbTools product**.

## Highlights

- Dark professional web dashboard designed for continuous broadcast operation
- Multiplex and ensemble configuration
- Dynamic service management
- Per-service DAB+ audio encoder configuration
- AAC-LC, HE-AAC/SBR, HE-AAC v2/PS and MPEG Layer II modes supported by the configured ODR encoder
- Audio level monitoring and VU meters
- Per-service audio gain
- Optional per-service audio limiter
- PAD encoder management
- Dynamic Label Segment (DLS)
- Slideshow / MOT support
- Stream metadata / Now Playing integration
- Service status and READY indication
- Supervisor-based process management
- Automatic project-to-ODR-DabMux configuration synchronisation
- Backup, update, health-check and uninstall utilities
- Portable Debian 13 / Raspberry Pi installer

## Architecture

ODCC acts as the management layer around ODR-mmbTools.

```text
Audio / Internet streams
          |
          v
   ODR-AudioEnc
          |
      DAB/DAB+
          |
          +---- ODR-PadEnc <---- DLS / SLS / Metadata
          |
          v
     ODR-DabMux
          |
          v
   ZMQ / DAB ensemble output

          ^
          |
 OpenDAB Control Center
 FastAPI + Web GUI + Supervisor
```

The project configuration is used as ODCC's management source of truth. ODCC generates and synchronises the required runtime configuration and uses Supervisor to manage the broadcast processes.

## Supported ODR components

The beta has been developed and tested around:

| Component | Version |
| --- | --- |
| ODR-DabMux | 5.1.0 |
| ODR-AudioEnc | 3.6.0 |
| ODR-PadEnc | 3.0.0 |
| FFmpeg | Debian 13 package with `alimiter` support |
| Python | Python 3 on Debian 13 |
| Supervisor | Debian 13 package |

ODR-mmbTools are developed by the Open Digital Radio community and have their own upstream licenses. They are not relicensed by ODCC.

## Requirements

Recommended target:

- Raspberry Pi 4 or newer, or another Debian 13 aarch64 system
- Debian 13 / Trixie
- Network connection during installation
- Sufficient CPU capacity for the number and bitrate of audio encoders in use
- Browser on the same trusted LAN
- `sudo`/root access for installation

Supported: `amd64` Intel/AMD PCs and servers, and `arm64` ARM servers/Raspberry Pi. Architecture is detected automatically.

## Quick installation

Download or clone the repository, then run:

```bash
chmod +x install.sh
sudo ./install.sh
```

The installer performs preflight checks, installs/validates dependencies, configures the ODCC application and Supervisor integration, and performs post-install health checks.

The default ODCC web interface is available on:

```text
http://<DAB-MUX-IP>:8090
```

### Existing installation

Before modifying an existing ODCC installation, the installer creates a timestamped backup. Existing production configuration should still be backed up separately before beta upgrades.

## Main areas of the GUI

### Dashboard

Provides a broadcast-oriented overview of the multiplex, configured services, encoder state, service READY state, metadata and audio level activity.

### Multiplex

Used to manage ensemble/multiplex parameters and the ODR-DabMux configuration generated by ODCC.

### Service Manager

Creates and manages DAB/DAB+ services. ODCC supports a dynamic service list rather than a fixed number of hard-coded stations.

### Audio Encoders

Each service has its own encoder configuration, including source, bitrate, codec/mode and operational controls.

Audio gain is configurable per service. The current beta also contains an optional per-service limiter. The limiter uses FFmpeg's look-ahead `alimiter` processing before audio is passed to ODR-AudioEnc. It is disabled by default.

### PAD / DLS / SLS

ODCC manages PAD encoders and provides facilities for text and visual programme-associated data, including DLS and slideshow/MOT content.

### Metadata / Now Playing

Metadata helpers can obtain programme metadata from supported audio/metadata sources and feed the current title/artist information into the ODCC/PAD workflow.

## Process management

Supervisor is used to manage ODCC and the ODR processes. Depending on the configured services, programs include:

```text
opendab-control-center
odr-dabmux
odcc-audioenc-radioN
odcc-padenc-radioN
odcc-audio-stats
odcc-auto-services
odcc-pad-helper
odcc-pad-manager
odcc-metadata-engine
odcc-audio-gain-manager
odcc-mux-sync
```

The cancelled legacy `odcc-audio-limiter-manager` is **not** part of the supported beta architecture.

## Important paths

Typical installed locations:

```text
/home/odr/opendab-control-center/    ODCC application
/home/odr/config/dabmux.conf         ODR-DabMux configuration
/home/odr/pad/                       PAD/DLS/slideshow runtime data
/etc/supervisor/conf.d/              Supervisor configuration
/home/odr/backups/                   ODCC backups
```

## Maintenance

### Health check

```bash
sudo ./healthcheck.sh
```

### Backup

```bash
sudo ./backup.sh
```

### Update

```bash
sudo ./update.sh
```

### Uninstall

```bash
sudo ./uninstall.sh
```

Read the scripts before using them on an important broadcast system and keep an independent backup of production configuration.

## Network and security

`v0.5.0-beta.3a` is intended for use on a **trusted private LAN**. Do not expose the ODCC web interface directly to the public Internet.

The beta should be treated as an operator/control interface, not as a hardened public web application. Internet-facing deployment should be placed behind appropriate authentication, TLS, firewalling and access control.

See [SECURITY.md](SECURITY.md).

## Beta status

This release is intentionally labelled beta. It should be tested on a secondary system before replacing an existing production installation.

Areas that still require broader field testing include:

- clean installation on additional Raspberry Pi models
- upgrades from older ODCC builds
- long-duration operation with many simultaneous services
- metadata edge cases across different stream providers
- limiter behaviour with different audio sources
- recovery after interrupted network streams and process failures

Please include the ODCC version, Debian version, Raspberry Pi/model, relevant logs and reproduction steps when reporting a problem.

## Repository layout

```text
app/ / application files       ODCC runtime source and assets
installer/                     installation helpers
supervisor/                    Supervisor templates/configuration
tests/                         release and installer checks
install.sh                     complete installation
preflight.sh                   platform checks
healthcheck.sh                 installation/runtime checks
backup.sh                      configuration backup
update.sh                      update helper
uninstall.sh                   removal helper
requirements.txt               Python dependencies
VERSION                        release version
README.md                      project overview
INSTALL.md                     detailed installation guide
SECURITY.md                    security policy
CONTRIBUTING.md                contribution guidelines
CHANGELOG.md                   release history
LICENSE                        ODCC non-commercial source license
```

Some directory names in the portable package can differ slightly while the beta packaging is being finalised.

## Upstream project and credits

ODCC is built to operate with **ODR-mmbTools**, the free/open-source digital radio broadcasting toolset developed by the Open Digital Radio community.

Upstream resources:

- Open Digital Radio: https://www.opendigitalradio.org/
- ODR-mmbTools GitHub organisation: https://github.com/Opendigitalradio

ODR-DabMux, ODR-AudioEnc, ODR-PadEnc and other upstream components retain their respective copyrights and licenses.

Special thanks to the Open Digital Radio developers and contributors whose work makes accessible DAB/DAB+ experimentation and small-scale broadcasting possible.

## Author

**OpenDAB Control Center (ODCC)**  
Created and developed by **Jeffrey Mackay (JMK)**

Copyright © 2026 Jeffrey Mackay.

## License

ODCC is **source-available software for non-commercial use**.

The ODCC source may be studied, used and modified under the conditions in [LICENSE](LICENSE). Commercial use, commercial redistribution, paid services based on ODCC, or incorporation into a commercial product requires separate written permission from the copyright holder.

This ODCC license does not replace or modify the licenses of ODR-mmbTools, FFmpeg, Debian packages or other third-party dependencies.

**This is not an OSI-approved open-source license.**
