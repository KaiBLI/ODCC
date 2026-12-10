# Session notes: 2026-12-06 and 2026-12-07

## Branches and commits

Everything up to 0104515 is merged into `main` and pushed. One branch is open: `scheduled-reconfig` (d9536bf, pushed, no PR yet), see below.

| Was branch | Commits | Merged |
| --- | --- | --- |
| `english-ui-and-region-fixes` | ee3d3aa: English UI, full DAB language list, region/ECC from the selected country | With PR #2 |
| `edi-support` | 4ee688a: EDI output, ZMQ output switch, English default ensemble label | PR #2 |
| `scheduled-secondary-components` | a18dc1e, 6669c3d: secondary components and on-air hours. 8af23e8: ODR-DabMux fork brief. 9022059: a duplicate of 4ee688a | PR #3 |

- **PR #3 conflict:** 9022059 and 4ee688a make the same EDI change, but against different code, so GitHub could not merge PR #3. Merging `main` into the branch (32bc434) fixed it. The merged tree was identical to the branch tip, and all 180 tests passed.
- **Committed on `main` on 2026-12-07:**
  - 9806e5b: the About page paragraph on this fork's MP2 and multi-ensemble additions;
  - 9a4492e: these notes;
  - 0104515: `swap-dabmux.sh`.

## Secondary components and on-air hours (PR #3)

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

## ODR-DabMux fork: dynamic services

- **Study:** https://claude.ai/artifact/Mj1AYkK1wBkE8e9afR4Lh6
- **Brief to hand Claude when forking:** `docs/odr-dabmux-dynamic-services-brief.md`
- **Idea:**
  - reserve a CU pool;
  - dynamic services sit on a small placeholder subchannel while off air;
  - an RC command grows a service into its slot, with EN 300 401 reconfiguration signalling (FIG 0/0, next MCI, FIG 0/7, about 6 s ahead).
- **Gate:** test the EasyDABv2 modulators first (restart, then an unannounced ETI splice, then an announced change). Don't use reconfiguration on air if they drop the whole ensemble.
- **The fork now exists:** `KaiBLI/ODR-DynamicDabMux`, checked out at `../ODR-DynamicDabMux`, branch `dynamic-reconfig-experiment` (fca9b72, b8cb4e4).
  - It is the test bed, not the pool design: it only resizes existing sub-channels (bitrate and protection) at runtime, with `splice` or `announce`.
  - Remote control, module `mux`: `reconfig_stage`, `reconfig_clear`, `reconfig_apply`, `reconfig_state`.
  - **Not compiled yet**, and not tested on air. Usage and test plan: `doc/dynamic-reconfig-experiment.md` in that repo.
  - The EasyDABv2 vendor can't be reached, so the modulator behaviour will be found on a test frequency instead.

## Swapping in the experimental ODR-DabMux (`swap-dabmux.sh`)

ODCC starts every ensemble as `/usr/bin/odr-dabmux <conf>`. That path is hard-coded in `ensembles.supervisor_config()`, and `odcc-mux-sync` rewrites `odcc-dabmux.conf` whenever it changes, so hand edits to the supervisor config get overwritten. The script therefore swaps the binary at that path instead.

```bash
sudo ./swap-dabmux.sh experimental [PATH]   # default PATH: /usr/local/bin/odr-dabmux (make install)
sudo ./swap-dabmux.sh stock                 # back to the packaged build
./swap-dabmux.sh status
```

- **Experimental:** `dpkg-divert` moves the packaged binary to `/usr/bin/odr-dabmux.distrib`, and `/usr/bin/odr-dabmux` becomes a symlink to the build. `apt upgrade` updates the `.distrib` file without undoing the swap, and ODCC needs no change.
- **Rebuilding:** after `make install`, restarting the muxes is enough.
- **Checks before swapping:**
  - the build exists;
  - the `odr` user can run it;
  - `ldd` finds no missing libraries.
- **Restart:** it asks first, because every ensemble goes briefly off air. It then waits up to 30 s for the muxes to reach RUNNING and prints `stock -y` to go back if any don't. `--no-restart` and `-y` skip the restart and the question.
- **Not yet run on a real server.**
- **Don't use the fork's own script on an ODCC host.** `huskynet-deployment/swap-dabmux.sh` in ODR-DynamicDabMux swaps `/usr/local/bin/odr-dabmux`, but ODCC always runs `/usr/bin/odr-dabmux`, so that swap would have no effect on ODCC's muxes. Use ODCC's `swap-dabmux.sh`.

## Scheduled runtime reconfiguration (`scheduled-reconfig`, d9536bf)

ODCC drives the fork's resize on a schedule. Operator write-up: `docs/scheduled-reconfiguration.md`.

- **Ensemble (Multiplex page):** "Runtime reconfiguration" switch (tick only where the fork runs), mode announce or splice, announce lead 1-230 CIFs (default 220).
- **Service (edit page, "Bitrate schedule"):**
  - bitrate slots: time slots like the on-air hours, each with a bitrate, profile and level; the first overlapping slot wins;
  - off-air size: for services with on-air hours, the sub-channel shrinks while off air. It overrides the slots.
- **Checks on save:** each size must be a valid bitrate and protection pair for the service's mode, sample rate and channel mode. The ensemble must fit in 864 CU at start and at the peak of the schedules.
- **dabmux.conf:** with reconfiguration on, `reconfig-counter 0` (FIG 0/7), and services with an off-air size are written at that size. So switching it on, or changing an off-air size, restarts the mux once. Bitrate slot edits don't.
- **`odcc-scheduler`:**
  - The fork can't report sizes, so the scheduler tracks them: start sizes when the mux pid changes, then each switch. The tracking is kept in `config/scheduler-state.json`.
  - It stages every change due as one reconfiguration, then polls `reconfig_state` every second until the switch. On a refusal it retries after 60 s.
  - Encoders of services with slots read `-b` from `run/encoder-bitrate/radioN` at start. After the switch, a running encoder whose bitrate changed is restarted, so that service has a few seconds of silence.
- **`install.sh`:** updates no longer delete `config/scheduler-state.json`.
- **Key files:** `app/core/reconfig.py`, `app/scripts/odcc_scheduler.py`, `templates/_service_reconfig.html`, `tests/test_reconfig.py`.
- **Tested:** 28 new tests (208 in all pass), including the scheduler against a fake ODR-DynamicDabMux. The pages and forms were checked with FastAPI's test client in a throwaway venv. **Not yet run against the real fork.**

## EDI output (PR #2)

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

- [x] Merge and push all branches (PRs #2 and #3; branches deleted).
- [ ] Test EDI output on a real host with EDInburgh.
- [ ] Compile ODR-DynamicDabMux on the mux host and fix any build errors.
- [ ] Try `swap-dabmux.sh` on a test server (`experimental`, `status`, `stock`) before using it on a live one.
- [ ] On a test frequency, run the fork's splice and announce tests by hand and record how the EasyDABv2 and the receivers behave.
- [ ] Then try ODCC's scheduled reconfiguration there: one bitrate slot, one off-air size, a mux restart during a slot, and a scheduler restart while a switch is pending.
- [ ] Open a PR for `scheduled-reconfig` once that works.
