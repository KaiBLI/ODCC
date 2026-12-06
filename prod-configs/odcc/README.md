# Installing the production configs into ODCC

This folder mirrors the server. Everything here was generated from `../mux-configs` and
`../enc-configs` by `../convert_to_odcc.py`, using ODCC's own config generators.

| File here | Goes to | Written by ODCC on the server? |
|---|---|---|
| `home/odr/opendab-control-center/config/project.json` | same path | no: **this is the one file to install** |
| `home/odr/config/dabmux-<ensemble>.conf` (6) | same path | yes, by `odcc-mux-sync` |
| `etc/supervisor/conf.d/odcc-dabmux.conf` | same path | yes, by `odcc-mux-sync` |
| `etc/supervisor/conf.d/odcc-audioenc.conf` | same path | yes, by `odcc-auto-services` |
| `etc/supervisor/conf.d/odcc-padenc.conf` | same path | yes, by `odcc-auto-services` |

ODCC generates everything from `project.json`. The other files are byte-for-byte what its
daemons will write, so you can review them before go-live, or install them by hand.

`IMPORT-REPORT.md` lists every service and every place where the import differs from what the
old scripts did.

## Steps

1. **Update ODCC on the server to this branch** (`update.sh`, or `install.sh`). The import
   needs the changes made alongside it: the Bauer stream key, the ETI TCP and ZMQ metadata
   outputs, `%` escaping in supervisor commands, and the service limit raised from 16 to 96.

2. **Stop the old start scripts and muxes.** ODCC uses the same ports (9001…, 10001…, 10201…,
   12721…), so nothing from the old setup may still be running:

       pkill -f odr-audioenc; pkill -f odr-dabmux

   Also remove whatever started them at boot (cron `@reboot`, rc.local, systemd units).

3. **Install the project**, keeping the old one:

       cd /home/odr/opendab-control-center/config
       cp project.json project.json.before-prod-import
       install -o odr -g odr -m 664 /path/to/odcc/home/odr/opendab-control-center/config/project.json project.json

4. **Wait a few seconds.** `odcc-mux-sync` writes the six `dabmux-*.conf` files and starts
   `odr-dabmux-<ensemble>`; `odcc-auto-services` writes the encoder and PAD supervisor configs
   and starts all encoders. Check with:

       supervisorctl status | grep -E 'odr-dabmux|odcc-audioenc|odcc-padenc'
       tail /home/odr/opendab-control-center/logs/odcc-auto-services.log /home/odr/opendab-control-center/logs/odcc-mux-sync.log

   Expect 6 `odr-dabmux-*`, 63 `odcc-audioenc-radio*` and 65 `odcc-padenc-radio*` programs.
   radio10 (BBC Radio1Anthms) and radio49 (KMRE-LP) have no stream in the old scripts, so they
   have no encoder until you enter a source URL on the Encoders page.

## Before go-live, check

- **Downstream receivers of the mux output.** The ZMQ output ports (10201–10206), metadata
  setting and ETI TCP ports (9203–9206) are the same as in the .mux files.
- **The remote control port now listens on all interfaces.** ODCC binds the ZMQ remote control to
  `tcp://*:<port>`; the .mux files used `tcp://lo:<port>`. Firewall 14721–14726 if they should
  stay local.
