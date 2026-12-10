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
   are dropped while off air start at the off-air size. Ticking or unticking that later also changes the
   config, so it restarts the mux as well. Changing bitrate slots doesn't.
3. On a service's edit page, under **Bitrate schedule**:
   - **Bitrate slots**: days, a time range, repeat and dates, like on-air hours, plus the bitrate,
     protection profile and protection level to use during the slot. Outside every slot the service uses
     its normal bitrate and protection. Where slots overlap, the first one wins.
   - **Drop from the ensemble while off air**: only for a service or secondary component with on-air
     hours, and not for a primary service that has secondary components. While it is off air,
     it is removed from the service list (see below) and its sub-channel shrinks to 8 kbps EEP 4-A (4 CU),
     the smallest size there is. When it goes on air it is listed again and grows back to its normal size
     (or its bitrate slot's). The size takes precedence over the slots. There is nothing to choose: the
     size is the same for every service.

     An MP2 service stays an MPEG audio sub-channel while off air; only its size changes. ODR-DynamicDabMux
     can't change a sub-channel's type (MP2 to DAB+), which would also change its FIG 0/2 and the input it
     feeds, and DAB+ would save nothing: 8 kbps EEP 4-A is 4 CU either way. 8 kbps is a valid MPEG Layer II
     bitrate (at 24 kHz), and no audio goes through the sub-channel while its input is disabled.

## Off air: dropped from the service list

With **Drop from the ensemble while off air** ticked, a service is removed from the ensemble's service
list while it is off air, and put back when it goes on air. Radios stop listing it, instead of listing a
service that plays silence. Without it, an off-air service stays listed with its input disabled. It needs
ODR-DynamicDabMux `8e811f2` or later (hidden services and hidden secondary components); with an older
build the scheduler logs `cannot hide` once and carries on as before.

- A service is dropped with `set srv_radioN hidden 1` (FIG 0/2 and the rest of its service information).
- A secondary component is dropped on its own, from under its primary service, with
  `set comp_radioN hidden 1`. The primary service plays on and stays listed.
- **A primary service that has secondary components can't be dropped**: that would take its components
  off the radios' lists too. The box is greyed out on such a service, a save ignores it, and making a
  service a secondary component clears its new primary's box. The primary stays listed, at its size,
  while off air; each of its components can still be dropped on its own.
- The sub-channel itself stays in the ensemble (at 4 CU): only the service information goes.
- Going off air, the service is hidden first, then its input is disabled and its encoder stopped. Going on
  air, the encoder starts, the input is enabled, and then the service is listed again.
- The mux applies the change at the next 20-CIF boundary (at most 480 ms) and adds one to the FIG 0/7
  count. While an announced resize is pending, it waits for the resize's switch and goes with it.
- The mux starts with every service listed. After a mux restart, off-air services are dropped again at the
  scheduler's next check (within 5 s). This isn't written into dabmux.conf (`hidden true`), so that
  changing a service's on-air hours never restarts the mux.

Each slot's bitrate must be one the encoder can produce for the service's mode, sample rate and channel
mode, and the bitrate and protection must make a valid pair (EN 300 401 tables).

ODCC refuses to save a schedule that doesn't fit in 864 CU. It checks two totals:

- **Start:** the sub-channels at their start sizes (the off-air size for services that shrink while off
  air, otherwise the normal size). Over 864 CU, the mux wouldn't start.
- **Peak:** the largest total at any moment of the schedules. The Config page shows the peak and when it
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

The on-air hours work as before, and the resize runs first. A service going on air grows, then its
encoder starts, its input is enabled and it is listed again. A service going off air is dropped from the
service list, has its input disabled and its encoder stopped, then shrinks.

Everything is logged in `logs/odcc-scheduler.log`. The current and target size of each service are in
`config/scheduler-state.json`.

## Limits

- Only bitrate and protection change, and services are hidden or listed. Sub-channels aren't added or
  removed, so every sub-channel is always in the ensemble, even while its service is hidden.
- The mux packs start addresses in config order, so resizing one sub-channel moves every sub-channel after
  it.
- After a mux restart, a service whose start size is wrong for the current time is resized about 6 s later,
  when the scheduler has noticed the restart and the announce has run.
- Some receivers may not handle a reconfiguration well. That is what the ODR-DynamicDabMux tests are for:
  see `doc/dynamic-reconfig-experiment.md` in that repo.
