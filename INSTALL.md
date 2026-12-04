# Installation Guide

## Supported target

The `v0.5.0-beta.3a` portable installer targets Debian 13 (Trixie) on aarch64,
with Raspberry Pi as the primary deployment platform.

A clean or dedicated system is recommended for first-time beta testing.

## Before installation

1. Make sure the machine has working Internet access.
2. Update Debian.
3. Ensure your account has `sudo` access.
4. Back up any existing ODCC and ODR configuration.
5. Do not expose port 8090 to the public Internet.

## Install

```bash
unzip ODCC-v0.5.0-beta.3a-Portable-Debian13-aarch64.zip
cd ODCC-v0.5.0-beta.3a-Portable-Debian13-aarch64
chmod +x install.sh
sudo ./install.sh
```

The installer performs preflight checks before modifying the system.

## Open the GUI

After a successful installation, browse to:

```text
http://<SERVER-IP>:8090
```

## Verify the installation

```bash
sudo ./healthcheck.sh
sudo supervisorctl status
```

The health check verifies important ODCC runtime requirements, including the
web application, ODR tools and FFmpeg limiter capability.

## Upgrade

Always create a backup first:

```bash
sudo ./backup.sh
```

Then use the update helper supplied with the new release:

```bash
sudo ./update.sh
```

Do not replace production configuration with example configuration.

## Troubleshooting

### Web interface is not reachable

```bash
sudo supervisorctl status opendab-control-center
sudo ss -ltnp | grep 8090
```

### Check Supervisor

```bash
sudo supervisorctl status
```

### Check FFmpeg limiter support

```bash
ffmpeg -hide_banner -h filter=alimiter
```

A compatible build reports `Filter alimiter`.

### Encoder problems

Check the corresponding `odcc-audioenc-radioN` Supervisor process and its
stderr/stdout log. Verify that the configured source is reachable and that the
encoder bitrate agrees with the DAB subchannel bitrate.

### DAB multiplex problems

Validate the generated `/home/odr/config/dabmux.conf`, inspect the
`odr-dabmux` process and confirm that all configured encoder inputs are
available.

## Removal

```bash
sudo ./uninstall.sh
```

Keep backups if the system contains production configuration.
