# ODCC v0.5.0-beta.1 — Beta Release Notes

This is the first portable beta release of **OpenDAB Control Center (ODCC)**.

ODCC provides a web-based management layer for a DAB/DAB+ multiplex using
ODR-mmbTools. This beta brings the current dashboard, service manager, audio
encoder management, PAD/DLS/SLS workflow, metadata, monitoring and maintenance
tools into a portable Debian 13 / Raspberry Pi package.

## Installation

```bash
unzip ODCC-v0.5.0-beta.1-Portable-Debian13-aarch64.zip
cd ODCC-v0.5.0-beta.1-Portable-Debian13-aarch64
sudo ./install.sh
```

## Important

This is a beta. Test it on a secondary Raspberry Pi or other non-critical
system before using it for an important multiplex.

The web interface is intended for a trusted private LAN and should not be
directly exposed to the Internet.

## Feedback requested

Testing is especially welcome for:
- clean Raspberry Pi installations;
- 8+ service configurations;
- long-duration encoder operation;
- DLS/SLS and metadata sources;
- stream loss/recovery;
- audio gain and limiter operation;
- backup/update/restore behaviour.
