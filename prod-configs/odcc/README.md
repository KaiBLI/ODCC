# Installing the production configs into ODCC

The ensembles are split over three servers, and each server runs its own ODCC:

| Server | Ensembles | Services | Programs (dabmux / audioenc / padenc) |
|---|---|---|---|
| `BLIHNLDAB01` | BBC National DAB, Digital1 Network, SDL National, MXR West & Wales | radio1–radio44 | 4 / 43 / 44 |
| `BLIHNLDAB02` | KRHK Blaine DAB1 | radio1–radio11 | 1 / 10 / 11 |
| `BLIHNLDAB03` | KRHK Blaine DAB2 | radio1–radio10 | 1 / 10 / 10 |

Each server folder here mirrors that server. Everything was generated from `../mux-configs` and
`../enc-configs` by `../convert_to_odcc.py`, using ODCC's own config generators. The `SERVERS`
list in that script decides which ensemble goes where.

| File in `<server>/` | Goes to | Written by ODCC on the server? |
|---|---|---|
| `home/odr/opendab-control-center/config/project.json` | same path | no: **this is the one file to install** |
| `home/odr/config/dabmux-<ensemble>.conf` | same path | yes, by `odcc-mux-sync` |
| `etc/supervisor/conf.d/odcc-dabmux.conf` | same path | yes, by `odcc-mux-sync` |
| `etc/supervisor/conf.d/odcc-audioenc.conf` | same path | yes, by `odcc-auto-services` |
| `etc/supervisor/conf.d/odcc-padenc.conf` | same path | yes, by `odcc-auto-services` |

ODCC generates everything from `project.json`. The other files are byte-for-byte what its
daemons will write, so you can review them before go-live, or install them by hand.

Each server's `IMPORT-REPORT.md` lists its services and every place where the import differs
from what the old scripts did.

## Steps, on each server

Use only that server's folder. Installing another server's `project.json` would start its
ensembles there too.

1. **Update ODCC on the server to the current `main`** (`update.sh`, or `install.sh`). The import
   needs the Bauer stream key, the ETI TCP and ZMQ metadata outputs, `%` escaping in supervisor
   commands, and the service limit of 96.

2. **Stop the old start scripts and muxes.** ODCC uses the same ports, so nothing from the old
   setup may still be running:

       pkill -f odr-audioenc; pkill -f odr-dabmux

   Also remove whatever started them at boot (cron `@reboot`, rc.local, systemd units).

3. **Install the project**, keeping the old one (here for `BLIHNLDAB01`):

       cd /home/odr/opendab-control-center/config
       cp project.json project.json.before-prod-import
       install -o odr -g odr -m 664 /path/to/odcc/BLIHNLDAB01/home/odr/opendab-control-center/config/project.json project.json

4. **Wait a few seconds.** `odcc-mux-sync` writes the `dabmux-*.conf` files and starts
   `odr-dabmux-<ensemble>`; `odcc-auto-services` writes the encoder and PAD supervisor configs
   and starts all encoders. Check with:

       supervisorctl status | grep -E 'odr-dabmux|odcc-audioenc|odcc-padenc'
       tail /home/odr/opendab-control-center/logs/odcc-auto-services.log /home/odr/opendab-control-center/logs/odcc-mux-sync.log

   Expect the program counts in the table above. Two services have no stream in the old
   scripts, so they have no encoder until you enter a source URL on the Encoders page:
   radio10 (BBC Radio1Anthms) on `BLIHNLDAB01` and radio5 (KMRE-LP) on `BLIHNLDAB02`.

## Before go-live, check

- **Downstream receivers of the mux output.** Each ensemble keeps the ZMQ output port, metadata
  setting and ETI TCP port from its .mux file, now on the server it moved to.
- **The remote control port now listens on all interfaces.** ODCC binds the ZMQ remote control to
  `tcp://*:<port>`; the .mux files used `tcp://lo:<port>`. Firewall the ZMQ remote ports
  (in each `IMPORT-REPORT.md`) if they should stay local.
