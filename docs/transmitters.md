# Transmitters (EasyDABv2)

ODCC can manage EasyDABv2 modulator boards: the transmitters that take an ensemble's ETI from
ODR-DabMux over ZMQ. The protocol is ported from [KaiBLI/ha-dabtx](https://github.com/KaiBLI/ha-dabtx)
(`core/transmitters.py`).

## Adding a transmitter

On the **Transmission** page, give a name, the board's DNS name or IP address (a port with
`host:port` if it isn't 80), its web login (default `admin` / `admin`) and the ensemble it carries.
Adding a transmitter changes nothing on the board. **Remove** only removes it from ODCC.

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

- **Transmit frequency**: the ensemble's channel, read-only here. Change the channel above.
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

Only the frequency, amplitude, DAC current and TII bytes are changed; the board's other settings
(ETI source address, connection mode, and so on) are written back as they were.

## Project file

```json
"transmitters": [
  {"id": "tx1", "name": "Hilltop", "host": "192.168.1.50", "username": "admin", "password": "admin",
   "mux": "<ensemble id or null>",
   "settings": {"tii_enabled": true, "tii_main": 4, "tii_sub": 2, "amplitude": 160, "dac_current": 200}}
]
```

The password is stored in the project file as the board needs it, and never sent to the browser.
Deleting an ensemble unassigns its transmitters.
