# Scheduled runtime reconfiguration

ODCC can resize an ensemble's sub-channels on a schedule without restarting the mux. This only works
with **ODR-DynamicDabMux** (`KaiBLI/ODR-DynamicDabMux`, branch `dynamic-reconfig-experiment`), our fork
of ODR-DabMux. Stock ODR-DabMux has no runtime resize. The fork is experimental and untested on air, so
try this on a test frequency first.

## Setting it up

1. Build ODR-DynamicDabMux on the mux host and put it in place of the packaged build:
   `sudo ./swap-dabmux.sh experimental /path/to/odr-dabmux`.
2. On the **Multiplex** page, tick **Runtime reconfiguration** and choose the mode:
   - **Announce** (default): the change is signalled to receivers (FIG 0/0, the next FIG 0/1, FIG 0/7)
     and the mux switches about 5 s later. The lead is set in CIFs of 24 ms: 1 to 230, default 220.
   - **Splice**: the mux switches at the next 20-CIF boundary, with no signalling.

   Saving restarts the mux once: its config gains `reconfig-counter 0` (FIG 0/7), and services that
   are dropped while off air start dropped (`dropped true`). Ticking or unticking **Drop from the
   ensemble while off air** later also changes the config, so it restarts the mux as well.
   Changing bitrate slots doesn't.
3. On a service's edit page, under **Bitrate schedule**:
   - **Bitrate slots**: days, a time range, repeat and dates, like on-air hours, plus the bitrate,
     protection profile and protection level to use during the slot. Outside every slot the service uses
     its normal bitrate and protection. Where slots overlap, the first one wins.
   - **Drop from the ensemble while off air**: only for a service or secondary component with on-air
     hours, and not for a primary service that has secondary components. While it is off air, the
     service and its sub-channel are taken out of the ensemble (see below) and use no CU. When it goes
     on air it is put back at its normal size (or its bitrate slot's).

## Off air: dropped from the ensemble

With **Drop from the ensemble while off air** ticked, a service is taken out of the ensemble while it is
off air, and put back when it goes on air. Radios stop listing it, and its sub-channel's CU are free for
the others. Without it, an off-air service stays in the ensemble, at its size, with its input disabled.
It needs ODR-DynamicDabMux `4779af2` or later (the `dropped` parameter); with an older build the
scheduler logs `cannot drop` once and the service stays in the ensemble, silent.

- A service is dropped with `set srv_radioN dropped 1`: it leaves the service list (FIG 0/2 and the rest
  of its service information) and its sub-channel leaves FIG 0/1, 0/14, 0/19 and the ETI frame. The
  sub-channels after it move up at the next 20-CIF boundary (at most 480 ms).
- A secondary component is dropped on its own, from under its primary service, with
  `set comp_radioN dropped 1`. The primary service plays on and stays in.
- **A primary service that has secondary components can't be dropped** in ODCC. ODR-DynamicDabMux only
  allows it once every component is dropped, and it would take the components off the radios' lists
  too. The box is greyed out on such a service, a save ignores it, and making a service a secondary
  component clears its new primary's box. Each of its components can still be dropped on its own.
- The mux starts with these services dropped (`dropped true` in dabmux.conf), their sub-channels at
  their normal size. The 864 CU limit counts only the sub-channels in the ensemble, so the services
  dropped while off air may add up to more than 864 CU, as long as those on air at once fit.
- Going off air, the service's input is disabled, its encoder stopped, and then it is dropped.
- Going on air, its sub-channel is first resized to its bitrate slot's size if it has one (a dropped
  sub-channel resizes without using CU). Then it is restored with `set srv_radioN dropped 0`, and once
  `get srv_radioN dropped` reports `0`, its encoder starts and its input is enabled.
- The mux refuses to restore a service that doesn't fit in 864 CU with the services already in. The
  scheduler logs it once, keeps the encoder stopped and tries again every 5 s. ODCC's peak check (below)
  should prevent this.
- While an announced resize is pending, the mux refuses drops and restores; the scheduler tries again
  after the switch.
- After a mux restart, every such service starts dropped again, and those on air are restored at the
  scheduler's next check (within 5 s).

Each slot's bitrate must be one the encoder can produce for the service's mode, sample rate and channel
mode, and the bitrate and protection must make a valid pair (EN 300 401 tables).

ODCC refuses to save a schedule that doesn't fit in 864 CU. It checks two totals:

- **Start:** the sub-channels that start in the ensemble, at their normal size: every service except
  those dropped while off air. Over 864 CU, the mux wouldn't start.
- **Peak:** the largest total at any moment of the schedules, counting only the services on air (plus
  the services that are never dropped, on air or not). The Config page shows the peak and when it
  first happens, next to the size now.

## What odcc-scheduler does

Every 5 seconds, for each ensemble with reconfiguration on:

1. It works out each service's size now, and compares it with the size the mux has. ODR-DynamicDabMux
   can't report sizes, so the scheduler tracks them. The tracking starts from the start sizes when the
   mux starts, which it detects by the mux's process ID changing, and follows every switch from there.
2. It stages every change due and applies them together:
   `set mux reconfig_stage sub_radioN:<bitrate>:<UEP|EEP_A|EEP_B>:<level>`, then
   `set mux reconfig_apply announce:<lead>` or `splice`.
3. It polls `get mux reconfig_state` every second until the mux reports `switched`. If the mux refuses
   a change, the scheduler logs it and tries again after 60 s.
4. A service with bitrate slots has its encoder bitrate in
   `/home/odr/opendab-control-center/run/encoder-bitrate/radioN`, read each time the encoder starts. The
   scheduler writes the new bitrate when a slot starts or ends. If the encoder is running, the scheduler
   restarts it once the mux has switched. The service is silent for a few seconds around each change.

The on-air hours work as before, and the resize runs first. A service going on air is resized if
needed, restored to the ensemble, then its encoder starts and its input is enabled. A service going off
air has its input disabled and its encoder stopped, then is dropped from the ensemble.

Everything is logged in `logs/odcc-scheduler.log`. The current and target size of each service are in
`config/scheduler-state.json`.

## Limits

- Only bitrate and protection change, and services are dropped or restored. Sub-channels aren't added
  or removed from the config: a dropped one is still in dabmux.conf, out of the ensemble.
- The mux packs start addresses in config order, so resizing one sub-channel moves every sub-channel after
  it.
- After a mux restart, a service whose start size is wrong for the current time is resized about 6 s later,
  when the scheduler has noticed the restart and the announce has run.
- Some receivers may not handle a reconfiguration well. That is what the ODR-DynamicDabMux tests are for:
  see `doc/dynamic-reconfig-experiment.md` in that repo.

## Troubleshooting

**`cannot drop srv_radioN` / `comp_radioN: … Parameter 'dropped' is not exported`** in
`logs/odcc-scheduler.log`: the mux is older than ODR-DynamicDabMux `4779af2`. It ignores `dropped true` in
dabmux.conf, so an off-air service stays in the ensemble at its full size, silent and still listed. Its
encoder and input still follow the on-air hours. To fix, build and install `4779af2` or later on the mux host:

```
cd /path/to/ODR-DynamicDabMux
git checkout dynamic-reconfig-experiment && git pull
make -j"$(nproc)" && sudo make install          # /usr/local/bin/odr-dabmux
sudo ./swap-dabmux.sh experimental /usr/local/bin/odr-dabmux   # in the ODCC checkout; restarts the muxes
```

To find which build is running:

- `./swap-dabmux.sh status` shows whether `/usr/bin/odr-dabmux` is the packaged build or the experimental one.
- `sudo readlink -f /proc/$(pgrep -f 'odr-dabmux .*<ensemble>')/exe` shows the binary the running mux started
  from. If it ends in `(deleted)`, the binary was replaced and the mux hasn't been restarted since.

**`ODR-DabMux closed the remote control`** in the scheduler log: the mux stopped, and supervisor restarted it.
If it keeps happening, check whether the uptime in `sudo supervisorctl status` keeps going back to seconds, and
read `logs/dabmux-<ensemble>.err`.

**Radios lose lock after a service is dropped or restored, but still show the station list:** first check
whether the mux is restarting (see above). A drop or restore changes the number of sub-channels in the ETI
frame, which a resize never does. A modulator that doesn't handle that change could lose sync, so test the
modulators with a single drop and restore before relying on it. To stop dropping, untick **Drop from the
ensemble while off air** on the service; this restarts the mux once.
