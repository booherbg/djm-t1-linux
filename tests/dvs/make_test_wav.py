#!/usr/bin/env python3
"""Write a synthetic DJM-T1 capture, so dvs_analyze.py can be tested without
the mixer.

    make_test_wav.py OUT.wav [--seconds 4] [--decks 1,2] [--pitch 1.0,1.0]
                     [--dropout 1.5:250] [--dead 3] [--dc 1:20000] [--clip 2]

Six channels of S24_3LE at 48 kHz, laid out as the mixer sends them and as
dvs-golden records them:

  USB1/2  CH1 phono (deck 1)  timecode if deck 1 plays, else a noise floor
  USB3/4  CH2 phono (deck 2)  the same for deck 2
  USB5/6  REC OUT             exactly zero: with the appliance's routing the
                              mixer sends nothing there (measured 2026-12-21)

The timecode is the Serato CV02 kind (serato_2a or serato_2b) that xwax, and
so tcline and Mixxx, decode: a quadrature pair, the right channel leading the
left by 90 degrees when the record plays forwards, whose amplitude at each of
the right channel's positive peaks is one bit of the definition's LFSR
sequence. The two amplitudes, 0.18 and 0.135 of full scale, and the noise
floor are those of the real records on the real mixer. Like the real mixer,
the capture starts with 10 ms of all-zero frames.

Faults to put in, for the analyzer's tests:

  --dropout START:MS   all six channels exactly zero from START seconds for MS
                       milliseconds: the mixer's mid-stream mute
  --dead CH            channel CH (1-6) exactly zero throughout
  --dc CH:LSB          a DC offset on channel CH
  --clip CH            5 ms of full-scale samples on channel CH, mid-file
  --swap DECK          that deck's left and right swapped, as with crossed
                       RCA plugs: the decoder hears the record backwards

SPDX-License-Identifier: MIT
"""
import argparse
import array
import math
import random
import struct
import sys

RATE = 48000
CHANNELS = 6
FULL_SCALE = 1 << 23
BIT_HIGH, BIT_LOW = 0.18, 0.135   # of full scale, measured on CV02 side A

# The two Serato CV02 sides, from xwax's timecoder.c (Mixxx's lib/xwax).
DEFINITIONS = {
    "serato_2a": {"bits": 20, "seed": 0x59017, "taps": 0x361E4, "resolution": 1000},
    "serato_2b": {"bits": 20, "seed": 0x8F3C6, "taps": 0x4F0D8, "resolution": 1000},
}


def timecode_bits(definition, start, count):
    """The bits xwax reads, one per carrier cycle, playing forwards from
    position START: xwax's fwd(), new bits entering at the top."""
    d = DEFINITIONS[definition]
    bits, taps, code = d["bits"], d["taps"] | 1, d["seed"]
    out = []
    for n in range(start + count):
        new = bin(code & taps).count("1") & 1
        code = (code >> 1) | (new << (bits - 1))
        if n >= start:
            out.append(new)
    return out


def timecode_pair(definition, pitch, frames, scale, start=10000):
    """Left and right channels (floats, full scale 1.0) of a record playing at
    PITCH (1.0 = 33 1/3 at 0%)."""
    freq = DEFINITIONS[definition]["resolution"] * pitch
    cycles = int(freq * frames / RATE) + 2
    amp = [scale * (BIT_HIGH if b else BIT_LOW)
           for b in timecode_bits(definition, start, cycles)]
    left, right = [0.0] * frames, [0.0] * frames
    for n in range(frames):
        u = freq * n / RATE                  # carrier cycles so far
        k = int(u)
        a = amp[k] + (amp[k + 1] - amp[k]) * (u - k)   # the bit is read at u == k
        left[n] = a * math.sin(2 * math.pi * u)
        right[n] = a * math.cos(2 * math.pi * u)
    return left, right


def generate(path, seconds=4.0, decks=(1, 2), timecode="serato_2a", pitch=(1.0, 1.0),
             level_db=0.0, noise_dbfs=-83.0, startup_ms=10.0, dropouts=(), dead=(),
             dc=(), clip=(), swap=(), raw=False, seed=1):
    """Write the capture; return its frame count. dropouts: (start_s, ms)
    pairs; dead and clip: channel numbers 1-6; dc: (channel, lsb) pairs;
    swap: deck numbers."""
    rng = random.Random(seed)
    frames = int(round(seconds * RATE))
    noise = FULL_SCALE * 10 ** (noise_dbfs / 20)
    scale = 10 ** (level_db / 20)
    chans = []
    for deck in (1, 2):
        if deck in decks:
            p = pitch[deck - 1] if len(pitch) >= deck else pitch[0]
            pair = timecode_pair(timecode, p, frames, scale)
            pair = [[v * FULL_SCALE for v in ch] for ch in pair]
        else:
            pair = [[0.0] * frames, [0.0] * frames]
        if deck in swap:
            pair.reverse()
        for ch in pair:
            chans.append([v + rng.gauss(0.0, noise) for v in ch])
    chans += [[0.0] * frames, [0.0] * frames]           # USB5/6: digital silence

    for ch, lsb in dc:
        chans[ch - 1] = [v + lsb for v in chans[ch - 1]]
    for ch in clip:
        mid = frames // 2
        for n in range(mid, min(frames, mid + RATE // 200)):
            chans[ch - 1][n] = FULL_SCALE if n % 2 else -FULL_SCALE
    zero = [(0, int(RATE * startup_ms / 1000))]
    zero += [(int(s * RATE), int(s * RATE) + int(ms * RATE / 1000)) for s, ms in dropouts]
    for a, b in zero:
        for ch in chans:
            ch[a:b] = [0.0] * (min(b, frames) - a)
    for ch in dead:
        chans[ch - 1] = [0.0] * frames

    data = bytearray(frames * 3 * CHANNELS)
    for c, ch in enumerate(chans):
        ints = array.array("i", (max(-FULL_SCALE, min(FULL_SCALE - 1, int(round(v)))) for v in ch))
        if sys.byteorder != "little":
            ints.byteswap()
        b4 = ints.tobytes()
        for k in range(3):                  # the low three bytes of each 32-bit value
            data[3 * c + k::3 * CHANNELS] = b4[k::4]
    with open(path, "wb") as f:
        if not raw:
            f.write(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE")
            f.write(b"fmt " + struct.pack("<IHHIIHH", 16, 1, CHANNELS, RATE,
                                          RATE * 3 * CHANNELS, 3 * CHANNELS, 24))
            f.write(b"data" + struct.pack("<I", len(data)))
        f.write(data)
    return frames


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("--seconds", type=float, default=4.0)
    ap.add_argument("--decks", default="1,2", help="decks playing timecode: 1,2 | 1 | 2 | none")
    ap.add_argument("--timecode", default="serato_2a", choices=sorted(DEFINITIONS))
    ap.add_argument("--pitch", default="1.0", help="per deck, e.g. 1.0,1.043")
    ap.add_argument("--level", type=float, default=0.0, help="timecode level in dB relative to a real record")
    ap.add_argument("--noise", type=float, default=-83.0, help="noise floor of USB1-4, dBFS RMS")
    ap.add_argument("--startup-ms", type=float, default=10.0)
    ap.add_argument("--dropout", action="append", default=[], metavar="START:MS")
    ap.add_argument("--dead", action="append", type=int, default=[], metavar="CH")
    ap.add_argument("--dc", action="append", default=[], metavar="CH:LSB")
    ap.add_argument("--clip", action="append", type=int, default=[], metavar="CH")
    ap.add_argument("--swap", action="append", type=int, default=[], metavar="DECK")
    ap.add_argument("--raw", action="store_true", help="no WAV header, as dvs-capture.sh records")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    decks = () if a.decks == "none" else tuple(int(x) for x in a.decks.split(","))
    pair = lambda s, f: tuple(f(x) for x in s.split(":"))  # noqa: E731
    n = generate(a.out, a.seconds, decks, a.timecode, tuple(float(x) for x in a.pitch.split(",")),
                 a.level, a.noise, a.startup_ms, [pair(d, float) for d in a.dropout], a.dead,
                 [pair(d, int) for d in a.dc], a.clip, a.swap, a.raw, a.seed)
    print(f"{a.out}: {n} frames, {n / RATE:.2f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
