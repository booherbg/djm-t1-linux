# DJM-T1 kernel ALSA driver

A standalone in-kernel ALSA driver for the Pioneer DJM-T1's built-in soundcard,
the upstream-track alternative to the userspace PipeWire driver in [`../audio/`](../audio/).
The mixer's audio interface (iface 0) is vendor-specific isochronous, not
USB-Audio-Class, so the generic `snd-usb-audio` never binds it; this module does,
and registers a real 6-in/6-out, 48 kHz, 24-bit ALSA card.

The device's frame layout (18 bytes/frame, S24_3LE 6-channel interleaved; 864-byte
OUT packets, IN packets up to 1024 bytes) is exactly ALSA's `S24_3LE` 6-channel
interleaved, so URB payloads are copied to/from the PCM ring with no format
conversion.

## Status

**Validated on hardware at the ALSA level** (Raspberry Pi 5, kernel 6.18,
aarch64, gcc; zero compiler warnings). The card registers as **`hw:DJMT1Audio`**.

| Test | Result |
|---|---|
| Capture | exact 48 kHz frame rate, live data on in 1–4 |
| Playback, by ear | out 1/2 → CH1 L/R, 3/4 → CH2, 5/6 → master L/R (bypasses the channel faders); no clicks |
| Full duplex | 60 s soak: exact byte counts, 0 xHCI errors, capture and playback clocks within 2 ppm |
| Stop / restart | repeated starts are clean |
| Hot-unplug mid-duplex | userspace gets `-ENODEV`, no kernel warnings; rebinds on replug, `rmmod` afterwards |
| Timecode | a Serato Control CD on CH1 arrives on in 1/2 as a clean 1 kHz quadrature pair (90.0°, no dropouts). Forward play shows R leading L; if L leads, the RCAs are swapped. |
| Alongside the MIDI bridge | `djm_midi --no-audio` runs next to this module with Mixxx holding the card open: the full Mixxx mapping responds and its LEDs light, with audio streaming both ways. The bridge re-arms about 4 s after a re-enumeration. See [With the MIDI bridge](#with-the-midi-bridge). |
| Installed via DKMS | builds with zero warnings; after a cold boot udev loads it from `updates/dkms` about 3 s in, with no `modules-load.d` entry, and Mixxx opens the card with no manual step. See [Install](#install). |

In use under Mixxx vinyl control since 21 December 2026: the longest single session so
far ran over four hours without a dropout. Whether the MIDI gate stays open with *no* PCM
open on this card is untested; in practice Mixxx always has it open.

The capture tap is **before the channel trim**, so the trim does not change the
timecode level.

## Build

Match the kernel's toolchain. On a clang-built kernel (Arch, CachyOS, many others):

```sh
make LLVM=1        # this repo's dev kernel was clang-built
```

On a gcc-built kernel:

```sh
make
```

Needs the running kernel's build tree (`linux-headers` / `/lib/modules/$(uname -r)/build`).

## Try it

```sh
sudo insmod djmt1_audio.ko
dmesg | tail                     # expect "Pioneer DJM-T1 ALSA card registered"
arecord -D hw:DJMT1Audio -f S24_3LE -c 6 -r 48000 -t raw -d 5 cap.raw
aplay   -D hw:DJMT1Audio -f S24_3LE -c 6 -r 48000 -t raw -d 5 /dev/zero
sudo rmmod djmt1_audio
```

## Install

`insmod` lasts until the next reboot. To have the card whenever the mixer is
plugged in, install through DKMS, which also rebuilds the module for each new
kernel so an upgrade does not silently take the soundcard away:

```sh
sudo apt install dkms            # plus the headers for your kernel
sudo cp -r . /usr/src/djmt1_audio-0.2   # from this kernel/ directory
sudo dkms install djmt1_audio/0.2
```

Nothing else is needed. The module's USB alias matches only the mixer's
interface 0, so udev loads it when the mixer appears, at boot or on a replug.
Leave it out of `/etc/modules-load.d`. To remove it:
`sudo dkms remove djmt1_audio/0.2 --all`.

The ALSA card *number* can differ between boots, because this module and
`snd-usb-audio` probe the same device in no fixed order. Use `hw:DJMT1Audio`,
never `hw:2`. Mixxx is unaffected: when only one device carries the configured
name, it matches by name and ignores the stored `hw:` index.

`snd-usb-audio` does not bind iface 0 (vendor class 0xFF), so this module owns it
directly. It does bind the MIDI interfaces as its own card, and that card is also
named from "DJM-T1". This module therefore sets an explicit card id
(`DJMT1Audio`); otherwise `hw:DJMT1` and `hw:DJMT1_1` would swap with probe order.

**Do not run the libusb audio tools at the same time** (`djmt1-pipewire`,
`djmt1-capture`, `djmt1-playback`, or `djm_midi` without `--no-audio`). They
auto-detach whatever kernel driver holds iface 0, so they would silently take
the soundcard from this module.

## Module parameters

| Parameter | Default | Meaning |
|---|---|---|
| `npkt` | 8 | 1-ms iso packets per URB, 1 to 64. The hw pointer, and so ALSA's period wakeups, move in `npkt`-ms steps. |
| `nurb` | 4 | URBs in flight per direction, 2 to 16. Playback is copied out of the PCM ring `npkt` x `nurb` ms before it reaches the wire. |
| `monitor` | 0 | 1 adds a second, capture-only PCM that copies the main capture stream (below). |

The period can be no shorter than one URB (`npkt` x 48 frames, 384 at the
default): the pointer moves a whole URB per completion. For Mixxx periods of
128 or 256 frames, load with `npkt=1` (or 2) and keep `nurb` at 3 or more.

Both are read when the module loads. With nothing holding the card open:
`sudo modprobe -r djmt1_audio && sudo modprobe djmt1_audio npkt=2 nurb=4`;
for every boot, put `options djmt1_audio npkt=2 nurb=4` in
`/etc/modprobe.d/djmt1_audio.conf`. The values in effect are in
`/sys/module/djmt1_audio/parameters/` and in the module's probe line in `dmesg`.

## Listening in: the monitor PCM

An application that opens `hw:DJMT1Audio,0` (Mixxx) has it to itself. Loaded
with `monitor=1`, the card gets a second PCM, `hw:DJMT1Audio,1` ("DJM-T1
capture monitor"), capture only, on which another program can read what the
first is capturing: the same six channels, S24_3LE, 48 kHz.

```sh
arecord -D hw:DJMT1Audio,1 -c 6 -f S24_3LE -r 48000 -t raw | ../bpm/djmt1-bpm
```

It is a copy and nothing more: the monitor owns no USB traffic and cannot
start, stop or slow the main streams. Audio arrives on it only while something
is capturing on device 0; otherwise a reader just waits. A reader that falls
behind gets an overrun on the monitor alone. The stats file gains four
`monitor.` lines (`running`, `starts`, `xruns`, `packets`). Without the
parameter the card has its one PCM, as before.

## Stream health

`cat /proc/asound/DJMT1Audio/stats` prints one `name value` line per counter,
per direction (`capture.` and `playback.`). Counts run from module load;
`session_*`, `min_in_flight`, `max_gap_us` and `frames_extra` restart with each
stream start.

| Counter | Meaning |
|---|---|
| `starts`, `ms_since_start`, `start_frame` | stream starts; time since the last; the HCD's (micro)frame number for its first URB. Compare the two directions' `start_frame` to see how they were lined up. |
| `packets`, `packet_errors`, `urb_errors` | iso packets completed, packets with an error status (`-EXDEV` is a missed slot), URBs with an error status |
| `resubmit_errors`, `last_resubmit_error` | URBs the completion handler failed to queue again |
| `urbs_in_flight`, `min_in_flight`, `queue_empty`, `max_gap_us` | URBs queued now; the fewest still queued when one completed; completions that found nothing else queued (the endpoint may have idled); the longest time between two completions |
| `xruns` | stops the ALSA core made on an xrun |
| `zero_packets` | packets whose audio was all zero (playback: as queued) |
| `short_packets`, `long_packets`, `odd_packets` | capture packets under or over 864 bytes, or not whole frames |
| `frames_extra` | frames beyond 48 per packet this session: for capture, the mixer's clock against the USB frame clock; for playback, what `implicit_fb` added |
| `zero_run`, `zero_run_max`, `zero_onsets`, `zero_onset` | all-zero capture runs. A run of 50 packets (50 ms) is an onset; each `zero_onset` line has its wall-clock time, how long after the stream start, `frames_extra` then, and the playback packets and errors of that session |

The mixer's inputs never read exactly zero on all six channels, so an onset
means it stopped sending audio. The driver also logs each onset and its end to
the kernel log (`capture all-zero for 50 ms, ... after start`, `capture audio
back after ... ms of zeros`).

## Recovering from an all-zero capture

Off by default. With `zero_restart_ms` set (1000 is a reasonable start), once
the capture has been all zero that long the driver stops both directions'
URBs, leaves the endpoints idle for `restart_gap_ms` (default 1500, at most
5000), and starts them again: what closing and reopening the PCM does, which
has cleared every such dropout so far. Both can be changed while the module is
loaded, through `/sys/module/djmt1_audio/parameters/` (as root, `echo 1000 >
.../zero_restart_ms`). The stats file shows `restarts`; the kernel log says
`restarting both streams` each time.

The application sees no xrun: both pointers stand still for the gap, then
move on. What to expect:

- `zero_restart_ms` + `restart_gap_ms` of silence in and out (2.5 s at the
  values above) per dropout, instead of silence until the stream restarts.
- It cannot tell a dropout from real digital silence on all six inputs. The
  mixer's analog inputs never give that, but the restart would cut playback
  if they ever did.
- If the cause is in how a stream starts, a restarted stream may go silent
  again a minute later. After three restarts in a row with no audio between
  them, it stops trying until audio comes back or the stream is started anew.
- A prepare, hw_free or unplug that comes during the gap waits for it.

## Following the mixer's clock

Both endpoints are asynchronous: the mixer keeps its own time and expects the computer to
follow. With `implicit_fb` (on by default since 0.2) each playback packet takes its size from
the capture packets, as snd-usb-audio does for Pioneer's other DJM mixers. The mixer now and
then sends 49 frames in a millisecond instead of 48, and gets 49 back.

Without it playback is always 48 frames, the mixer's buffer runs short, and **when it is
5 frames short the firmware mutes its USB audio**: every capture packet still arrives, on
time and without an error, but all zeros, until the streams are started again. Measured on
2026-12-21, sessions of about 100 s that nobody touched:

| | Went silent |
|---|---|
| `implicit_fb=0` | 5 of 6, after 48 to 58 s, each at `frames_extra` 5 |
| `implicit_fb=1` | 0 of 12 |

It can be changed at run time in `/sys/module/djmt1_audio/parameters/` and takes effect at the
next stream start. `playback.frames_extra` follows `capture.frames_extra` (the difference is
`playback.fb_credit`, a few frames at most). About one session in eight also swings between
47- and 49-frame packets for seconds at a time; the sum stays right, and the captured audio
was checked to be intact.

`set_rate=1` is an experiment: at each prepare with both directions idle, send the 48 kHz
request (UAC1 SET_CUR to EP 0x82) that snd-usb-audio and the Windows driver send. It has not
been needed.

## With the MIDI bridge

The mixer sends no MIDI until it is armed and its HID pipe is polled, and this
module does neither. Without the bridge, `snd-usb-audio`'s MIDI port (`PIONEER
DJM-T1 MIDI 1`) shows up in Mixxx but never delivers anything: the kernel's
`/proc/asound/card*/midi0` reports `Rx bytes : 0`. Run `djm_midi --no-audio`
next to this module. The flag matters, because without it the bridge claims
iface 0 for its own audio session and takes the card from this module.

`midi/systemd/djm-midi-kernel.service` is the user service for this setup. Use
it *instead of* the `djmt1-audio` + `djm-midi` pair that `install.sh` installs:

```sh
make -C midi
sudo install -m755 midi/djm_midi /usr/local/bin/djm_midi
install -Dm644 midi/systemd/djm-midi-kernel.service ~/.config/systemd/user/djm-midi-kernel.service
systemctl --user daemon-reload
systemctl --user enable --now djm-midi-kernel.service
```

In Mixxx, enable **`DJM-T1 MIDI 1`**, which is the bridge's port, and leave
`PIONEER DJM-T1 MIDI 1` disabled. Two limits:

- After a replug the service re-arms the mixer by itself, but Mixxx does not
  reopen a MIDI port that disappeared. Restart Mixxx, or disable and re-enable
  the controller.
- The bridge logs to the system journal
  (`sudo journalctl _SYSTEMD_USER_UNIT=djm-midi-kernel.service`), not to
  `journalctl --user`, on systems without a persistent per-user journal.

## Scope

This driver covers **audio only**. MIDI on the DJM-T1 needs the arm plus the HID
gate (see the white paper) and is handled by the userspace bridge `../midi/djm_midi`;
folding that into the kernel is a separate, larger effort.
