# Session notes: 2026-12-06

## Branches and commits

| Branch | Commits | Pushed |
| --- | --- | --- |
| `english-ui-and-region-fixes` | ee3d3aa: English UI, full DAB language list, region/ECC from the selected country | Yes |
| `scheduled-secondary-components` (off ee3d3aa) | a18dc1e, 6669c3d: secondary components and on-air hours. 8af23e8: ODR-DabMux fork brief. 9022059: EDI/ZMQ outputs (duplicate of `edi-support`) | Up to 6669c3d only |
| `edi-support` (off ee3d3aa) | 4ee688a: EDI output, ZMQ output switch, English default ensemble label | Yes |

Uncommitted: `app/templates/about.html`, the user's own change. Leave it alone.

## Secondary components and on-air hours (`scheduled-secondary-components`)

Follows the BBC Radio 4 Daily Service model.

- **Role:** a service can be a secondary component of a primary. It has its own label (FIG 1/4), subchannel, encoder and PAD, and takes the primary's SID, PTY and language.
- **Schedule:** each service is 24/7 (the default), or has slots by weekday, every N weeks, with optional dates. A new secondary starts off air.
- **`odcc-scheduler`:** checks every 5 s.
  - Off air: `set sub_radioN enable 0` over telnet RC, then stop the encoder.
  - On air: start the encoder, then `enable 1`.
  - The label never changes, and the mux is never restarted.
- **Capacity:** shows CU on air, off air, and the peak on air from the schedules. Off-air CU stay allocated; ODR-DabMux can't release them at runtime.
- **Key files:**
  - `app/core/schedule.py`, `components.py`, `dabmux_rc.py`, `capacity.py`;
  - `app/scripts/odcc_scheduler.py`, `supervisor/odcc-scheduler.conf`;
  - `templates/_service_role_schedule.html`, `static/js/schedule-editor.js`;
  - `tests/test_secondary_components.py`.

## ODR-DabMux fork: dynamic services (study only, no code)

- **Study:** https://claude.ai/artifact/Mj1AYkK1wBkE8e9afR4Lh6
- **Brief to hand Claude when forking:** `docs/odr-dabmux-dynamic-services-brief.md`
- **Idea:**
  - reserve a CU pool;
  - dynamic services sit on a small placeholder subchannel while off air;
  - an RC command grows a service into its slot, with EN 300 401 reconfiguration signalling (FIG 0/0, next MCI, FIG 0/7, about 6 s ahead).
- **Gate:** test the EasyDABv2 modulators first (restart, then an unannounced ETI splice, then an announced change). Don't fork if they drop the whole ensemble on a reconfiguration.

## EDI output (`edi-support`)

- **Multiplex page:**
  - "ZMQ output" checkbox, on by default;
  - "EDI output" checkbox, with an EDI TCP listen port (EDInburgh connects here), a UDP destination and a UDP port.
- **Written to `dabmux.conf` as:** `outputs { edi { destinations { edi_tcp { protocol tcp; listenport N } edi_udp { protocol udp; destination "…"; port N } } } }`.
- **Checks:**
  - the EDI TCP port is included in the host port clash check;
  - an incomplete UDP setting is refused;
  - EDI with no destination is refused;
  - ZMQ off, EDI off and no ETI TCP port together is refused.
- **Display:** the Dashboard and Config pages show whether ZMQ and EDI are on or off.
- **Default label:** the fallback ensemble label changed from "DAB Lokaal 35" / "Lokaal35" to "DAB Ensemble" / "DAB Ens".
- **Not yet verified:**
  - that ODR-DabMux accepts the generated `edi` block on a real host;
  - that EDInburgh connects to the TCP port.
- **PFT:** not enabled for UDP (EDI's own splitting of large packets). Add a switch if EDInburgh or a WAN link needs it.

## Other notes

- **VS Code errors** on `{{ … }}` inside `<script>` in templates (e.g. `encoder_edit.html:110`) are false positives. Fix them with the Better Jinja extension and `"files.associations": {"**/templates/*.html": "jinja-html"}`.
- **Setup:** ODR-DabMux ZMQ feeds the EasyDABv2 modulators directly; ODR-DabMod is not used.

## Open items

- [ ] Drop 9022059 from `scheduled-secondary-components` so the EDI change lives only on `edi-support`.
- [ ] Push `scheduled-secondary-components` (8af23e8 and later are local only).
- [ ] Test EDI output on a real host with EDInburgh.
- [ ] Send the EasyDABv2 vendor questions (see the brief), and run the modulator restart test.
