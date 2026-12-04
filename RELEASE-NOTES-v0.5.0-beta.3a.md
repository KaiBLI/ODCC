# ODCC v0.5.0-beta.3a — Installer Permission Fix

This maintenance release fixes executable permissions in the ZIP archive.
All shell scripts, including `preflight.sh`, are stored with mode `0755`,
so a normal `unzip` on Linux produces directly executable installer scripts.

Install:

```bash
unzip ODCC-v0.5.0-beta.3a-Universal-Server.zip
cd ODCC-v0.5.0-beta.3a-Universal-Server
sudo ./install.sh
```
