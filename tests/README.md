# tests: is an update safe to put on the box, and did it work?

Checks for the DJM-T1 DVS appliance, for every kind of update: the driver
(`kernel/`), the MIDI bridge (`midi/djm_midi.c`), the mapping, the skin and the
Mixxx fork. Three parts:

| Part | Runs on | Answers |
|---|---|---|
| `run-offline.sh` | the Mac (or any computer) | does everything that can be checked without the hardware still pass? |
| `pi/dvs-health` | the Pi, while Mixxx runs | is the box working right now? |
| `pi/dvs-golden` + `dvs/dvs_analyze.py` | records on the Pi, judged on the Mac | does the timecode reach the computer as well as it did before? |

They live in djm-t1-linux because most of what they test is here; from the
appliance repository the runner is `external/djm-t1-linux/tests/run-offline.sh`.

## The update checklist

1. **Before deploying**, on the Mac: `tests/run-offline.sh`. Everything PASS or
   SKIP.
2. **Before the first update** (once), on the Pi, with the box working well:
   record a golden recording and keep its verdict as the baseline (below).
3. **Deploy** as HANDOVER.md says (`pc/deploy.sh ...`, or the debs and a reboot).
4. **After deploying**, on the Pi: `dvs-health`. It must say OK or WARN, and
   no warning about files changed after Mixxx started (that means Mixxx was not
   restarted, so it is still running the old ones).
5. Play both control records for a minute; then record again with `dvs-golden`
   and compare it with the baseline on the Mac. FAIL means do not keep the
   update; WARN means look at what changed.
6. If it all passes and the update is meant to stay, make the new verdict the
   baseline.

## Before deploying: `run-offline.sh`

```sh
tests/run-offline.sh              # all (about 40 s)
tests/run-offline.sh --list       # what each check is
tests/run-offline.sh --only dvs   # one or a few, comma-separated
tests/run-offline.sh -v           # with each check's own output
```

| Check | What it catches |
|---|---|
| `studio` | the mapping studio's unit tests (profile, exporter, generators) |
| `harness` | the generated mapping script run in Node against a mock Mixxx: banks, favorites, FX, page navigation, also with the skin loading late or never |
| `mapping` | `mixxx/DJM-T1_Custom.*` and `docs/mixxx-mapping-custom.md` differ from what the profile generates (a hand edit, or a profile change not exported) |
| `dvs` | the capture analyser's own tests, on synthetic recordings with the faults below put in |
| `pitools` | `dvs-health`'s parsers; `dvs-golden` against a fake kiosk: every way out resumes the supervisor, and the restart flag is left only when Mixxx was asked to close |
| `tcline` | the timecode decoder compiles against the Mixxx checkout's xwax with no warnings |
| `bpm` | `bpm/djmt1_bpm.c` compiles with no warnings and, on synthetic audio, reads a drum pattern's tempo, follows a pitch change, holds through a breakdown, and gives silence, surface noise and a control record's tone no tempo; with `--key`, reads the key and tuning of synthetic chords, follows a pitch change to the next key, and gives silence, noise, drums alone and timecode no key |
| `bridge` | what `djm_midi` reads from the mixer's HID reports; and that it compiles (that only on Linux, with the ALSA and libusb headers) |
| `shell` | every shell script in both repositories parses |
| `shellcheck` | shellcheck finds no errors (skipped if it is not installed: `brew install shellcheck`) |
| `skin` | the skin's generated colour files are what `skin/tools/generate.py` makes |
| `patches` | `skin/patches/` and its README agree, and the patches apply in order to the Mixxx base commit the README names (in a throwaway repository; the Mixxx checkout is not changed) |

It needs Python 3; Node for `harness`; the Mixxx checkout beside the appliance
repository (`../mixxx`) for `tcline`, the timecode half of `dvs` and the
applying half of `patches`. It finds both repositories itself; set
`APPLIANCE_DIR` or `MIXXX_DIR` if they are elsewhere. A check that cannot run
says SKIP and why; only FAIL makes the exit status non-zero.

Not covered offline: the kernel module (it builds only against the Pi's kernel:
`pc/build/build-djm.sh`), how the skin looks (take a screenshot on the Pi, as
AGENTS.md says), and the mapping on the real mixer.

## On the Pi: installing the two tools

```sh
scp tests/pi/dvs-health tests/pi/dvs-golden griz@djm-t1.local:.local/bin/
```

Once `readonly.sh` has run, anything copied into the home folder is gone at the
next reboot: copy them again, or keep them in `/data`.

## After deploying: `dvs-health`

```sh
ssh griz@djm-t1.local .local/bin/dvs-health        # one line per check, then a summary
ssh griz@djm-t1.local .local/bin/dvs-health -v     # with counters, versions and log lines
ssh -t griz@djm-t1.local .local/bin/dvs-health --watch 10   # a line every 10 s until Ctrl-C
```

(A command given to `ssh` does not get `~/.local/bin` on its path, hence the
`.local/bin/`; logged in on the Pi, plain `dvs-health` does.)

It only reads, so it is safe at any time, with Mixxx playing. It checks: the
mixer on USB at high speed; the driver loaded, and the same build as the one
installed (if not, the new one needs a reboot); the sound card; both streams
RUNNING and moving; the audio in Mixxx's capture buffer; the driver's counters
(only drivers that have `/proc/asound/DJMT1Audio/stats`); the MIDI bridge and
Mixxx reading it; Mixxx, the kiosk supervisor, and whether the mapping or skin
changed after Mixxx started; this boot's kiosk and driver log lines; under-voltage.

**The known mute.** Now and then the mixer stops sending audio mid-stream: every
sample of all six inputs exactly 0 until the stream restarts. Real silence is
never exactly zero (the inputs idle around -80 dBFS), so exact zero on every
channel is the signature. `dvs-health` reports it as `FAIL capture audio: every
input exactly zero` (and, with the counting driver, `FAIL driver counters`);
`mixxx-kiosk restart` brings the audio back. `--watch` prints a line each time
and marks when it changes, to see when it starts. The analyser reports it in a
recording as `FAIL all-zero dropout`, with where and how long.

The capture levels are read from Mixxx's own memory, which needs root;
`dvs-health` gets it through `sudo -n` (`--no-sudo` skips that check).

## Golden recordings

A golden recording is twenty seconds of all six inputs with both control records
playing normally, plus a JSON sidecar of the conditions: the date, the driver
build, the Mixxx and bridge packages, which deck played which timecode, notes.
The analyser judges it against fixed limits (`dvs/thresholds.json`) and, given
one, against the verdict of an earlier recording.

**Recording**, on the Pi (`-t`, so that it can ask you things):

```sh
ssh -t griz@djm-t1.local .local/bin/dvs-golden --stop-mixxx --notes "before the driver update"
```

The card can be open only once, so Mixxx has to close for the recording. The
script does that the way AGENTS.md's procedure does, without the power-off a
plain Mixxx exit causes: it asks you to stop the turntables (Mixxx will not
close quietly with a deck playing), freezes the kiosk supervisor, closes Mixxx,
asks you to start the records, records, and lets the supervisor go, which starts
Mixxx again. It undoes the freeze whatever happens, Ctrl-C and a dropped SSH
session included. `--dry-run` shows what it would do. Only one deck playing:
`--decks 1`; pitch faders not at 0: `--any-pitch`; `--help` has the rest.

**Judging**, on the Mac, from this folder's repository:

```sh
mkdir -p ~/djm-t1-captures
scp 'griz@djm-t1.local:dvs-captures/dvs-*' ~/djm-t1-captures/
python3 tests/dvs/dvs_analyze.py ~/djm-t1-captures/dvs-djm-t1-20261221-150000.wav
python3 tests/dvs/dvs_analyze.py NEW.wav --baseline tests/dvs/baselines/GOOD.verdict.json
```

It prints one line per check and a verdict, writes `NAME.verdict.json` beside
the recording, and exits 0 for PASS or WARN, 1 for FAIL (`--strict`: WARN too).
It reads raw recordings from `tools/dvs-check/dvs-capture.sh` as well; with no
sidecar it works out from the signal which decks were playing (`--decks 1,2`
says so instead) and assumes Serato side A (`--timecode`).

| Checks | FAIL / WARN when |
|---|---|
| all-zero dropout | every channel exactly zero for 1 ms or more after the start (the 10 ms the mixer always sends first are allowed) |
| each input | stuck at exactly zero for 1 ms or more outside a dropout (FAIL); DC offset, clipped samples (WARN) |
| timecode level | a playing deck below -30 dBFS (FAIL: the mixer is not sending phono, see register `0x8002`), above -10 dBFS, or left and right 3 dB apart (WARN) |
| decoding | Mixxx's own decoder (xwax, via `tcline`) finds no position (FAIL, with a hint: the other side of the record, or left and right swapped) or loses it for more than 50 ms (FAIL), takes over 1 s to lock, or jumps (WARN) |
| pitch | running backwards (FAIL), unsteady, or off 33⅓ by over 1% (WARN) or 3% (FAIL) |
| idle deck | its noise floor outside -140 to -50 dBFS (WARN) |
| against a baseline | decoding worse by over 2 points (FAIL); level 2 dB or noise floor 6 dB away, pitch twice as unsteady, lock 0.5 s slower, start-up zeros 20 ms longer (WARN) |

`tcline` is built on the fly from the Mixxx checkout (`MIXXX_DIR`, or `--xwax`);
without it the decoding checks say SKIP and the rest still run.

**Baselines.** Keep the WAVs out of git (17 MB for 20 s); the verdict JSON holds
every figure a comparison needs. Put the verdict of a recording made with the
box working well in `tests/dvs/baselines/`, named for what it was made before
or after, and commit it.

## Files

- `run-offline.sh`: the offline runner; `lib/` holds two of its checks.
- `dvs/dvs_analyze.py`: the analyser; `dvs/thresholds.json` its limits, with the
  measured values they come from; `dvs/make_test_wav.py` makes synthetic
  recordings (`--dropout 1.5:250`, `--dead 3`, `--swap 2`, ...) for its tests
  and for trying it out.
- `pi/dvs-health`, `pi/dvs-golden`: the Pi tools; `pi/test_pi_tools.py` tests
  them on the Mac.
- `tools/dvs-check/` (beside this folder): the tools these build on, for
  chasing a DVS fault by hand.
