# Transmitters (EasyDABv2)

ODCC can manage EasyDABv2 modulator boards: the transmitters that take an ensemble's ETI from
ODR-DabMux over ZMQ. The protocol is ported from [KaiBLI/ha-dabtx](https://github.com/KaiBLI/ha-dabtx)
(`core/transmitters.py`).

## Adding a transmitter

On the **Transmission** page, give a name, the board's DNS name or IP address (a port with
`host:port` if it isn't 80), its web login (default `admin` / `admin`) and the ensemble it carries.
**Assigning is disruptive.** When a transmitter is assigned to an ensemble (added with one, or
moved to a different one), ODCC writes that ensemble's frequency and ETI source (this server's
address and the ensemble's ZMQ output port, as a client) to it at once, with the
transmitter's own saved power, DAC current and TII if it has them, and **the board reboots**
(off air for a few seconds). The page warns in red and asks to confirm. Nothing else writes to a
board on this page: adding one as *Not assigned*, unassigning it, or saving it with the ensemble it
already has leaves it unchanged. If the board can't be reached the assignment is still saved; use
**Save and apply** on the Multiplex page once it can be. **Remove** only removes it from ODCC.

The page reads every transmitter every 20 seconds (**Read now** reads at once):

| Column | From |
|---|---|
| Status | On air, Not broadcasting, RF off or Unreachable (live status block) |
| ETI input | connected / connecting / listening / off, and the input buffer level |
| Frequency | the frequency the board is set to, and its Band III block |
| Transmit power | the output amplitude, 0-255 |
| DAC current | 0-255 |
| TII | Main and Sub Id, or Off |

The board has no RF power meter: "transmit power" is its output amplitude, the digital level into
the DAC. With the DAC current it sets the RF output level.

## Settings, on the Multiplex page

Each transmitter assigned to the ensemble has a panel with:

- **Transmit frequency**: the ensemble's channel, read-only here. Change the channel above:
  saving a new channel writes it at once to every transmitter of the ensemble, with each one's
  saved power, DAC current and TII, and **they reboot** (off air for a few seconds). The page warns
  in red above **Save configuration** and asks to confirm. Saving without a channel change writes
  nothing. A transmitter that can't be reached is named in the message; use **Save and apply** for
  it once it can be.
- **ETI source (ZMQ)**: read-only. The transmitter takes its ETI as a client from this server on the
  ensemble's ZMQ output port. The server address is found automatically (the address this server
  uses to reach that transmitter), or set it under **Server address** on the Transmission page if the
  transmitters reach this server another way (NAT, VPN). Changing the ensemble's ZMQ output port
  writes the new port to its transmitters at once, like a channel change.
- **Transmit power (amplitude)**, 0-255.
- **DAC current**, 0-255.
- **TII**: on or off, Main Id 0-69 and Sub Id 0-23. ODCC warns when two transmitters of one
  ensemble would send the same TII: in a single-frequency network each needs its own Sub Id.

Beside each field is what the board has now, marked **≠ differs** when it isn't what the field
says. A transmitter whose settings were never saved starts with the board's own values.

- **Save** keeps the settings in ODCC only.
- **Save and apply to transmitter** also writes them, and the ensemble's frequency, to the board.
  The board stores its settings in flash and must restart to use them: it is **off air for a few
  seconds**. If the board already has exactly these settings nothing is written and it doesn't
  restart.

How a write is made safe: the board runs on the settings it loaded at boot, so writing its flash
doesn't take it off air until it reboots. ODCC keeps a copy of the board's settings from before the
write in `/home/odr/config/transmitters/<host>.bin`, erases and writes the settings sector (the
write is sent as `application/octet-stream`, with 15 seconds to answer and never re-sent after a
timeout), then reads it back. Only when the read-back matches does it reboot the board. If it
doesn't, it tries the erase and write once more; if that fails too it says so and does **not**
reboot: the board stays on air on its old settings, but its stored settings may be blank, so don't
restart or power-cycle it until a write succeeds. ODCC refuses to write onto a sector that reads as
blank, since the other settings in it would be lost.

Only the frequency, ETI source (address, port, client mode), amplitude, DAC current and TII bytes
are changed; the board's other settings
(ETI source address, connection mode, and so on) are written back as they were.

## Project file

```json
"transmission": {"server_ip": null},
"transmitters": [
  {"id": "tx1", "name": "Hilltop", "host": "192.168.1.50", "username": "admin", "password": "admin",
   "mux": "<ensemble id or null>",
   "settings": {"tii_enabled": true, "tii_main": 4, "tii_sub": 2, "amplitude": 160, "dac_current": 200}}
]
```

The password is stored in the project file as the board needs it, and never sent to the browser.
Deleting an ensemble unassigns its transmitters.
