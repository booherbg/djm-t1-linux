#!/usr/bin/env python3
"""Tests of bpm/djmt1_bpm.c on synthetic audio: a drum pattern at a known
tempo, silence, noise, a control record's tone. No recordings needed.

    python3 -m unittest discover -s tests/bpm          (or tests/run-offline.sh --only bpm)

Builds the detector with $CC (default cc) into a temporary folder. The tests
are skipped when there is no C compiler."""
import array
import math
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "..", "..", "bpm", "djmt1_bpm.c")
RATE = 48000


def db(x):
    return 10 ** (x / 20.0)


def _burst(seconds, tone_hz, decay, rng):
    """One drum hit: a decaying tone (tone_hz) or decaying noise (0)."""
    n = int(seconds * RATE)
    if tone_hz:
        return [math.sin(2 * math.pi * tone_hz * i / RATE) * math.exp(-i / (decay * RATE))
                for i in range(n)]
    return [(rng.random() * 2 - 1) * math.exp(-i / (decay * RATE)) for i in range(n)]


_hiss = []


def on_a_record(mono):
    """With the hiss of a groove, which never stops: that is how the detector knows that the
    needle is down (bpm/djmt1_needle.h)."""
    if not _hiss:
        _hiss.extend(noise(1.7, -76))
    n = len(_hiss)
    return [v + _hiss[i % n] for i, v in enumerate(mono)]


def drums(bpm, seconds, level_db=-12.0, start_beat=0.0, seed=1):
    """A four-on-the-floor bar as mono floats: kick on every beat, snare on
    two and four, hats on the off-beats, a bass note that moves each bar."""
    rng = random.Random(seed)
    kick, snare, hat = _burst(0.18, 55, 0.05, rng), _burst(0.12, 0, 0.03, rng), _burst(0.04, 0, 0.008, rng)
    n = int(seconds * RATE)
    out = [0.0] * n
    beat = 60.0 * RATE / bpm

    def add(at, hit, gain):
        at = int(round(at))
        for i, v in enumerate(hit[:max(0, n - at)]):
            out[at + i] += gain * v

    k = 0
    while (k + start_beat) * beat < n:
        t = (k + start_beat) * beat
        add(t, kick, 0.6)
        if k % 2 == 1:
            add(t, snare, 0.35)
        if t + beat / 2 < n:
            add(t + beat / 2, hat, 0.2)
        k += 1
    notes = (55.0, 65.4, 49.0, 73.4)
    for i in range(n):
        out[i] += 0.12 * math.sin(2 * math.pi * notes[int(i / (4 * beat)) % 4] * i / RATE)
    g = db(level_db) / 0.6
    return on_a_record([v * g for v in out])


# Broken beats, a bar of four beats to a line: x a hit, o a soft one. 16 steps are
# sixteenths, 12 are triplets. Lines are kick, snare, hat, bass; a list of bars repeats.
BREAKS = {
    # the snare off the back beat, and the second bar different (broken beat, "bruk")
    "broken": [("x..x......x.....", "......x.....x...", "x.x.x.x.x.x.x.x.", "x..x......x....."),
               ("x..x.....x......", "......x..o...x..", "x.x.x.x.x.x.x.x.", "x..x.....x......")],
    # kick and bass every five sixteenths under a back beat: five quarters of a beat repeat too
    "fives": [("x....x....x.....", "....x.......x...", "..x...x...x...x.", "x....x....x....x"),
              ("x....x....x.....", "....x..o....x..o", "..x...x...x...x.", "x....x....x....x")],
    # syncopated kicks, ghost snares
    "ghosts": [("x.x.......xx....", "....x..o.o..x..o", "x.x.x.x.x.x.x.x.", "x.........x....."),
               ("x.x.......x.....", "....x..o.o..o.x.", "x.x.x.x.x.x.x.x.", "x.........x.....")],
    "half time": [("x.........o.....", "........x.......", "x.x.x.x.x.x.x.x.", "x.....x.........")],
    # drum and bass, two of its bars to a line: kick on one and the "and" of three
    "two step": [("x....x..x....x..", "..x...x...x...x.", "x.x.x.x.x.x.x.x.", "x....x..x......."),
                 ("x....x..x....x..", "..x...x...x..ox.", "x.x.x.x.x.x.x.x.", "x....x....x.....")],
    "12/8": [("x.....x.....", "...x.....x..", "xoxxoxxoxxox", "x.....x....x")],
    "four": [("x...x...x...x...", "....x.......x...", "..x...x...x...x.", "x.......x.......")],
    "none": [("." * 16,) * 4],
}


def breaks(name, bpm, seconds, level_db=-12.0, swing=0.0, drop=0.0, three=0.0, seed=1):
    """A pattern of BREAKS as mono floats. SWING delays every second sixteenth (in
    sixteenths), DROP is the share of kicks left out, and THREE the gain of a bass
    note every three sixteenths that runs on across the bars (three against four)."""
    rng = random.Random(seed)
    hits = (_burst(0.18, 55, 0.05, rng), _burst(0.12, 0, 0.03, rng), _burst(0.04, 0, 0.008, rng),
            _burst(0.16, 82.4, 0.08, rng))
    gains = (0.6, 0.35, 0.2, 0.3)
    n = int(seconds * RATE)
    out = [0.0] * n
    bar = 4 * 60.0 * RATE / bpm
    start = rng.random() * 0.4 * RATE

    def add(at, hit, gain):
        at = int(round(at))
        for i, v in enumerate(hit[:max(0, n - at)]):
            out[at + i] += gain * v

    for k in range(int((n - start) / bar) + 1):
        for lane, (hit, gain) in zip(BREAKS[name][k % len(BREAKS[name])], zip(hits, gains)):
            for step, c in enumerate(lane):
                if c == "." or (hit is hits[0] and rng.random() < drop):
                    continue
                at = step / len(lane) + (swing / 16 if len(lane) == 16 and step % 2 else 0)
                add(start + (k + at) * bar, hit, gain * (0.4 if c == "o" else 1.0) * (0.8 + 0.4 * rng.random()))
    if three:
        for k in range(int((n - start) / (bar * 3 / 16)) + 1):
            add(start + k * bar * 3 / 16, hits[3], three)
            add(start + k * bar * 3 / 16, hits[2], three)
    g = db(level_db) / 0.6
    return on_a_record([v * g for v in out])


def pad(seconds, level_db=-18.0):
    """A held chord: music with no beat in it."""
    n = int(seconds * RATE)
    g = db(level_db) / 3
    return on_a_record([g * (math.sin(2 * math.pi * 220.0 * i / RATE) + math.sin(2 * math.pi * 277.2 * i / RATE) +
                 math.sin(2 * math.pi * 329.6 * i / RATE)) for i in range(n)])


def noise(seconds, level_db, seed=2, crackle_per_s=0.0):
    """White noise at an RMS level, with a record's clicks if asked."""
    rng = random.Random(seed)
    n = int(seconds * RATE)
    a = db(level_db) * math.sqrt(3.0)
    out = [(rng.random() * 2 - 1) * a for _ in range(n)]
    for _ in range(int(crackle_per_s * seconds)):
        at, amp = rng.randrange(n - 8), (0.05 + 0.4 * rng.random() ** 2) * rng.choice((-1, 1))
        for i in range(8):
            out[at + i] += amp * (-0.7) ** i
    return out


def groove(seconds, level_db=-76.0, seed=4):
    """A record with nothing on it: the hiss, quieter for a third of every turn,
    and the rumble. Levels as measured on the owner's records on a T1."""
    rng = random.Random(seed)
    a, r = db(level_db) * math.sqrt(3.0), db(-47) * math.sqrt(2.0)
    return [(rng.random() * 2 - 1) * a * (0.35 if i % 86400 < 28800 else 1) +
            r * math.sin(2 * math.pi * 11 * i / RATE) for i in range(int(seconds * RATE))]


def hand(seconds, seed=6):
    """The needle in the air with a hand on it, as measured: it rumbles as loud
    as quiet music and clicks, over what the mixer's input makes by itself."""
    rng = random.Random(seed)
    a, r = db(-103) * math.sqrt(3.0), db(-34) * math.sqrt(2.0)
    out = [(rng.random() * 2 - 1) * a + r * math.sin(2 * math.pi * 7 * i / RATE)
           for i in range(int(seconds * RATE))]
    for at in range(0, len(out) - 480, RATE // 4):
        for i in range(480):
            out[at + i] += 0.02 * (rng.random() * 2 - 1) * math.exp(-i / 96.0)
    return out


def timecode(seconds, pitch=1.0, seed=3):
    """Left and right of a Serato control record: a 1 kHz carrier (times
    PITCH) whose cycles take one of two heights, the channels a quarter cycle
    apart. Levels as measured on CV02 (tests/dvs/make_test_wav.py)."""
    rng = random.Random(seed)
    n = int(seconds * RATE)
    freq = 1000.0 * pitch
    amp = [0.18 if rng.getrandbits(1) else 0.135 for _ in range(int(freq * seconds) + 3)]
    left, right = [0.0] * n, [0.0] * n
    for i in range(n):
        u = freq * i / RATE
        k = int(u)
        a = amp[k] + (amp[k + 1] - amp[k]) * (u - k)
        left[i] = a * math.sin(2 * math.pi * u)
        right[i] = a * math.cos(2 * math.pi * u)
    return left, right


def mix(*signals):
    n = min(len(s) for s in signals)
    return [sum(s[i] for s in signals) for i in range(n)]


def s16(*channels):
    """Interleave float channels (full scale 1.0) as S16_LE bytes."""
    n = min(len(c) for c in channels)
    out = array.array("h", bytes(2 * n * len(channels)))
    for c, ch in enumerate(channels):
        out[c::len(channels)] = array.array(
            "h", [max(-32768, min(32767, int(round(v * 32767)))) for v in ch[:n]])
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


def s24(*channels):
    """Interleave float channels as S24_3LE bytes, the mixer's own format."""
    n = min(len(c) for c in channels)
    out = bytearray(3 * n * len(channels))
    for c, ch in enumerate(channels):
        for i in range(n):
            v = max(-8388608, min(8388607, int(round(ch[i] * 8388607)))) & 0xFFFFFF
            o = 3 * (i * len(channels) + c)
            out[o] = v & 0xFF
            out[o + 1] = (v >> 8) & 0xFF
            out[o + 2] = v >> 16
    return bytes(out)


class Detector(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = os.environ.get("CC", "cc")
        if not shutil.which(cc):
            raise unittest.SkipTest("no C compiler (%s)" % cc)
        cls.tmp = tempfile.mkdtemp(prefix="bpm-test.")
        cls.exe = os.path.join(cls.tmp, "djmt1-bpm")
        r = subprocess.run([cc, "-std=c11", "-O2", "-Wall", "-Wextra", "-o", cls.exe, SOURCE, "-lm"],
                           capture_output=True, text=True)
        if r.returncode or r.stderr.strip():
            shutil.rmtree(cls.tmp)
            raise AssertionError("djmt1_bpm.c does not compile cleanly:\n" + r.stderr)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_detector(self, audio, *args):
        """Feed bytes; return {deck: [(state, bpm, confidence, level), ...]}."""
        r = subprocess.run([self.exe] + list(args), input=audio, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        decks = {}
        for line in r.stdout.decode().splitlines():
            deck, state, bpm, conf, level = line.split()
            self.assertRegex(bpm, r"^\d+\.\d\d$")
            self.assertTrue(0 <= float(conf) <= 1, line)
            decks.setdefault(int(deck), []).append((state, float(bpm), float(conf), float(level)))
        return decks

    def stereo(self, mono_or_pair, *args):
        pair = mono_or_pair if isinstance(mono_or_pair, tuple) else (mono_or_pair, mono_or_pair)
        return self.run_detector(s16(*pair), "--channels", "2", "--format", "s16", *args)[1]

    def stereo24(self, mono, *args):
        """The mixer's own format: 16 bits are not enough for its quietest."""
        return self.run_detector(s24(mono, mono), "--channels", "2", *args)[1]

    def assert_tempo(self, lines, bpm, lock_by=12, tol=0.3):
        """Locked by LOCK_BY seconds, never unlocked after, and every locked
        reading within TOL of BPM."""
        states = [s for s, _, _, _ in lines]
        self.assertIn("locked", states, "never locked")
        first = states.index("locked")
        self.assertLessEqual(first + 1, lock_by, "locked late")
        self.assertEqual(set(states[first:]), {"locked"}, "lost the lock")
        for i, (s, b, _, _) in enumerate(lines):
            if s == "locked":
                self.assertAlmostEqual(b, bpm, delta=tol, msg="second %d" % (i + 1))
            else:
                self.assertEqual(b, 0.0, "a tempo shown while not locked")

    def assert_never_locks(self, lines, state):
        self.assertTrue(lines)
        for i, (s, b, _, _) in enumerate(lines):
            self.assertEqual(s, state, "second %d" % (i + 1))
            self.assertEqual(b, 0.0)

    def test_steady_tempos(self):
        for bpm in (120.0, 97.3, 133.33):
            with self.subTest(bpm=bpm):
                self.assert_tempo(self.stereo(drums(bpm, 25)), bpm)

    def assert_settles(self, lines, bpm, by=30, lock_by=12, tol=0.3):
        """A reading by LOCK_BY seconds, and the right one from BY seconds on:
        the first may be wrong until the bars have been heard."""
        states = [s for s, _, _, _ in lines]
        self.assertIn("locked", states, "never locked")
        self.assertLessEqual(states.index("locked") + 1, lock_by, "locked late")
        for i, (s, b, _, _) in enumerate(lines[by:]):
            self.assertEqual(s, "locked", "second %d" % (by + i + 1))
            self.assertAlmostEqual(b, bpm, delta=tol, msg="second %d" % (by + i + 1))

    def test_broken_beats(self):
        # The first two read two thirds or four fifths of their tempo before the
        # bar counted (85.1 and 100.0).
        for name, bpm, how in (("broken", 128.0, {}), ("fives", 125.0, {}),
                               ("ghosts", 133.0, {"swing": 0.15}), ("half time", 140.0, {}),
                               ("12/8", 110.0, {}), ("four", 122.0, {"drop": 0.35}),
                               ("four", 96.0, {"three": 0.15})):
            with self.subTest(pattern=name, bpm=bpm):
                self.assert_settles(self.stereo(breaks(name, bpm, 40, **how)), bpm)

    def test_a_long_held_tempo_outlasts_a_doubtful_passage(self):
        # After a minute a bass line of three against four comes in: four thirds fits a
        # little better from then on, and would have taken over after some 20 s.
        audio = breaks("four", 96.0, 60) + breaks("four", 96.0, 25, three=0.25)
        self.assert_tempo(self.stereo(audio), 96.0)

    def test_a_line_in_threes_does_not_take_over_when_the_drums_stop(self):
        # House at 119.6 with a line every three sixteenths, as an echo of a dotted
        # eighth makes it. For 25 s that line is all there is, and by itself it is a
        # beat at two thirds of the tempo (79.73).
        line = breaks("none", 119.6, 115, three=0.12)
        beat = breaks("four", 119.6, 115)
        beat[60 * RATE:85 * RATE] = [0.0] * (25 * RATE)
        self.assert_tempo(self.stereo(mix(line, beat)), 119.6)

    def test_two_thirds_of_the_tempo_from_the_next_record(self):
        # The same two tempos, but as two records, the second let in without a gap:
        # it is found as well, though later than any other tempo would be.
        audio = drums(120.0, 40) + drums(80.0, 112, seed=5)
        lines = self.stereo(audio)
        self.assert_tempo(lines[:40], 120.0)
        self.assert_tempo(lines[40 + 100:], 80.0, lock_by=1)
        self.assertNotIn(80.0, [round(b) for _, b, _, _ in lines[:40 + 60]], "taken for a breakdown")

    def test_another_tempo_from_the_next_record(self):
        # Any other tempo is as quick to be found as ever, after however long.
        audio = drums(120.0, 60) + drums(133.0, 25, seed=5)
        lines = self.stereo(audio)
        self.assert_tempo(lines[:60], 120.0)
        self.assert_tempo(lines[78:], 133.0, lock_by=1)

    def test_the_next_track_on_the_same_side(self):
        # House, the groove between two tracks, and drum and bass at 174.9. The needle stays
        # down. Four thirds of what that reads fit it as well, and they are nearer to the
        # house: it went on with 116.6, for as long as the owner's record played.
        for old in (122.7, 118.0):
            for gap in (3, 18):
                with self.subTest(before=old, gap=gap):
                    audio = drums(old, 40) + groove(gap) + breaks("two step", 87.45, 30)
                    lines = self.stereo(audio)
                    self.assert_tempo(lines[:40 + gap], old)
                    told = {round(b) for s, b, _, _ in lines[40 + gap:] if s == "locked"}
                    self.assertEqual(told, {round(old), 87})
                    self.assert_tempo(lines[40 + gap + 10:], 87.45, lock_by=1)

    def test_a_part_of_the_tempo_before(self):
        # A tempo that has proven itself is not given up for three quarters of it. But that is
        # said of one track, and here comes another: after the groove between two, and after
        # the needle was moved, as quickly as a DJ does that.
        for name, between in (("gap", groove(4)), ("lifted", hand(1.5))):
            for share in (3 / 4, 4 / 5, 2 / 3):
                with self.subTest(name, share=share):
                    lines = self.stereo(drums(130.0, 45) + between + drums(130.0 * share, 30, seed=5))
                    start = 45 + len(between) // RATE + 1
                    self.assert_tempo(lines[start + 10:], 130.0 * share, lock_by=1)

    def test_a_stop_in_the_music_keeps_the_tempo(self):
        # The same track goes on after three seconds of nothing, or of a hand on the record.
        for name, between in (("stop", groove(3)), ("held", hand(1.5))):
            with self.subTest(name):
                lines = self.stereo(drums(128.0, 40) + between + drums(128.0, 25, seed=5))
                self.assertEqual({s for s, *_ in lines[12:]}, {"locked"})
                self.assert_tempo(lines[12:], 128.0, lock_by=1)

    def test_a_line_in_threes_after_a_stop(self):
        # ... and goes on with a figure that fits two thirds of its tempo somewhat better.
        audio = drums(128.0, 40) + groove(3) + breaks("four", 128.0, 12, three=0.2) + drums(128.0, 15)
        self.assert_tempo(self.stereo(audio)[12:], 128.0, lock_by=1)

    def test_the_run_out_groove_has_no_tempo(self):
        lines = self.stereo(drums(128.0, 30) + groove(45))
        self.assertEqual([s for s, *_ in lines[-10:]], ["listening"] * 10)

    def test_the_pitch_fader_in_a_long_breakdown(self):
        # Twelve seconds without a beat, and somebody has touched the fader meanwhile.
        for share in (1.012, 1.045, 0.95):
            with self.subTest(share=share):
                audio = drums(128.0, 40) + pad(12) + drums(128.0 * share, 20, seed=7)
                lines = self.stereo(audio)
                self.assert_tempo(lines[:52], 128.0)
                self.assert_tempo(lines[59:], 128.0 * share, lock_by=1, tol=0.5)

    def test_quiet_noisy_record(self):
        audio = mix(drums(126.0, 25, level_db=-36), noise(25, -62, crackle_per_s=2))
        self.assert_tempo(self.stereo(audio), 126.0)

    def test_loud_clipped_record(self):
        self.assert_tempo(self.stereo(drums(110.0, 25, level_db=3)), 110.0)

    def test_range_decides_half_or_double(self):
        audio = drums(174.0, 25)
        self.assert_tempo(self.stereo(audio), 87.0)
        self.assert_tempo(self.stereo(audio, "--range", "100:200"), 174.0)
        self.assert_tempo(self.stereo(drums(70.0, 25)), 140.0)
        self.assert_tempo(self.stereo(drums(70.0, 25), "--range", "60:120"), 70.0)

    def test_follows_the_pitch_fader(self):
        # 124 BPM, then the platter 4% faster from second 20 on.
        audio = drums(124.0, 20) + drums(124.0 * 1.04, 20, seed=5)
        lines = self.stereo(audio)
        self.assert_tempo(lines[:20], 124.0)
        self.assert_tempo(lines[27:], 124.0 * 1.04, lock_by=1, tol=0.5)
        self.assertEqual({s for s, _, _, _ in lines[20:27]} - {"locked", "listening"}, set())

    def test_follows_across_the_edge_of_the_range(self):
        # 148 BPM pitched up 4% reads 153.92, not its octave inside 75 to 150.
        audio = drums(148.0, 20) + drums(148.0 * 1.04, 30, seed=5)
        lines = self.stereo(audio)
        self.assert_tempo(lines[:20], 148.0)
        self.assert_tempo(lines[27:], 148.0 * 1.04, lock_by=1, tol=0.5)

    def test_holds_through_a_breakdown(self):
        audio = drums(128.0, 20) + pad(12) + drums(128.0, 15, seed=7)
        lines = self.stereo(audio)
        self.assert_tempo(lines, 128.0)
        self.assertLess(lines[28][2], lines[18][2], "confidence should fall in the breakdown")

    def test_silence(self):
        self.assert_never_locks(self.stereo([0.0] * (20 * RATE)), "silent")

    def test_noise_floor_is_silent(self):
        # The mixer's idle inputs, as measured: hum, and next to no hiss.
        hum = [db(-88) * math.sqrt(2.0) * math.sin(2 * math.pi * 60 * i / RATE) for i in range(40 * RATE)]
        self.assert_never_locks(self.stereo24(mix(hum, noise(40, -102))), "silent")

    def test_the_needle_in_the_hand_is_silence(self):
        # Loud enough for music, and no groove under it: another record is coming.
        audio = mix(drums(120.0, 40), groove(40)) + hand(6) + mix(drums(133.0, 25, seed=5), groove(25))
        lines = self.stereo24(audio)
        self.assert_tempo(lines[:40], 120.0)
        self.assertEqual([s for s, _, _, _ in lines[42:46]], ["silent"] * 4)
        self.assertGreater(min(level for _, _, _, level in lines[41:46]), -40)
        self.assertEqual({s for s, _, _, _ in lines[46:52]}, {"listening"})
        self.assert_tempo(lines[46:], 133.0, lock_by=14)

    def test_a_stop_in_the_music_is_not_silence(self):
        # Five seconds of nothing but groove, quieter than -60 dB: it is the same record.
        quiet = [v - r for v, r in zip(groove(5), groove(5, level_db=-200))]
        audio = mix(drums(120.0, 40), groove(40)) + quiet + mix(drums(120.0, 15, seed=5), groove(15))
        lines = self.stereo24(audio)
        self.assertLess(max(level for _, _, _, level in lines[41:44]), -70)
        self.assert_tempo(lines, 120.0)

    def test_surface_noise_never_locks(self):
        self.assert_never_locks(self.stereo(noise(90, -48, crackle_per_s=4)), "listening")

    def test_a_run_out_groove_never_gets_a_tempo(self):
        # It repeats with every turn, and nothing else in it does, but for a second tick an
        # eighth of a turn after the first. On the owner's records that read 133.33.
        for turn in (1.8, 60 / 45):
            with self.subTest(turn=turn):
                rng = random.Random(8)
                audio = groove(75)
                for k in range(int(75 / turn)):
                    for part, amp in ((0, 0.02), (1 / 8, 0.011)):
                        at = int((k + part) * turn * RATE)
                        for i in range(min(240, len(audio) - at)):
                            audio[at + i] += amp * (rng.random() * 2 - 1) * math.exp(-i / 60.0)
                self.assert_never_locks(self.stereo(audio), "listening")

    def test_timecode_never_gets_a_tempo(self):
        for pitch in (1.0, 0.92, 1.08, 1.35):
            with self.subTest(pitch=pitch):
                lines = self.stereo(timecode(30, pitch))
                # The first second may be judged before the tone has filled it.
                self.assert_never_locks(lines[1:], "timecode")
                self.assertEqual(lines[0][1], 0.0)

    def test_one_channel_of_timecode_gets_no_tempo(self):
        # A dead cartridge channel: not usable timecode, but still no music.
        left, _ = timecode(40)
        for s, b, _, _ in self.stereo((left, [0.0] * len(left))):
            self.assertNotEqual(s, "locked")
            self.assertEqual(b, 0.0)

    def test_a_mono_tone_is_not_timecode(self):
        # A solo whistle over the beat: a pure tone, but the same in both channels.
        n = 25 * RATE
        tone = [0.25 * math.sin(2 * math.pi * 1000.0 * i / RATE) if 12 * RATE <= i < 16 * RATE else 0.0
                for i in range(n)]
        self.assert_tempo(self.stereo(mix(drums(120.0, 25, level_db=-20), tone)), 120.0)

    def test_music_after_timecode(self):
        left, right = timecode(10)
        beat = drums(120.0, 25)
        lines = self.stereo((left + beat, right + beat))
        self.assert_never_locks(lines[1:10], "timecode")
        self.assert_tempo(lines[10:], 120.0, lock_by=15)

    def test_six_channels_two_decks(self):
        # Deck 1 plays a record, deck 2 a control record, and the master
        # (channels 5-6), which must be ignored, something else again.
        beat, (tl, tr), master = drums(118.0, 22), timecode(22), drums(140.0, 22, seed=9)
        decks = self.run_detector(s24(beat, beat, tl, tr, master, master))
        self.assertEqual(sorted(decks), [1, 2])
        self.assert_tempo(decks[1], 118.0)
        self.assert_never_locks(decks[2][1:], "timecode")
        rms = 10 * math.log10(sum(v * v for v in beat[-RATE:]) / RATE)
        self.assertAlmostEqual(decks[1][-1][3], rms, delta=0.2)

    def test_bad_arguments(self):
        for args in (["--range", "100"], ["--range", "60:200"], ["--format", "u8"], ["--nonsense"], ["--channels", "1"]):
            r = subprocess.run([self.exe] + args, input=b"", capture_output=True)
            self.assertEqual(r.returncode, 2, args)


def run_beats(mono, *args):
    pcm = array.array("h", (v for x in mono for v in [max(-32768, min(32767, int(x * 32767)))] * 2))
    if sys.byteorder == "big":
        pcm.byteswap()
    out = subprocess.run([Detector.binary, "--channels", "2", "--format", "s16", "--beats", *args],
                         input=pcm.tobytes(), stdout=subprocess.PIPE, check=True).stdout
    return [line.split() for line in out.decode().splitlines()]


def l_is_state(line):
    return line[1] not in ("beat", "hit", "key")


@unittest.skipUnless(shutil.which(os.environ.get("CC", "cc")), "no C compiler")
class Beats(unittest.TestCase):
    """--beats: where the beats fall, and starting again on a signal."""

    @classmethod
    def setUpClass(cls):
        if not getattr(Detector, "binary", None):
            cls.tmp = tempfile.TemporaryDirectory()
            Detector.binary = os.path.join(cls.tmp.name, "djmt1-bpm")
            subprocess.run([os.environ.get("CC", "cc"), "-O2", "-o", Detector.binary, SOURCE, "-lm"], check=True)

    def test_beats_land_on_the_kick(self):
        for bpm in (80, 97.3, 128, 149):
            lines = run_beats(drums(bpm, 30, start_beat=0.3))
            at = [float(l[2]) for l in lines if l[1] == "beat"]
            self.assertGreater(len(at), 15 * bpm / 60)
            for t in at:
                err = ((t * bpm / 60 - 0.3 + 0.5) % 1 - 0.5) * 60000 / bpm
                self.assertLess(abs(err), 6, f"{bpm} BPM: a beat {err:.1f} ms off the kick")
            for a, b in zip(at, at[1:]):
                self.assertLess(abs((b - a) * bpm / 60 - 1), 0.05)

    def test_beats_land_on_the_next_track_s_kick(self):
        # The needle stays down. From the first beat at the new tempo on, not some seconds later.
        for old, new in ((122.7, 97.5), (100.0, 128.0)):
            for start in (0.2, 0.7):
                with self.subTest(old=old, new=new, start=start):
                    audio = drums(old, 25) + groove(4) + drums(new, 25, start_beat=start, seed=5)
                    lines = run_beats(audio)
                    from_s = next(i for i, l in enumerate(x for x in lines if l_is_state(x))
                                  if i > 29 and abs(float(l[2]) - new) < 0.3) + 1
                    self.assertLess(from_s, 29 + 12)
                    at = [float(l[2]) - 29 for l in lines if l[1] == "beat" and float(l[2]) > from_s]
                    self.assertGreater(len(at), 12 * new / 60)
                    for t in at:
                        err = ((t * new / 60 - start + 0.5) % 1 - 0.5) * 60000 / new
                        self.assertLess(abs(err), 12, f"a beat {err:.1f} ms off the kick, {t:.1f} s into it")

    def test_lead_moves_the_line_not_the_time(self):
        audio = drums(120, 20)
        plain, early = (run_beats(audio, *a) for a in ((), ("--beat-lead", "60")))
        t = [[l[2] for l in x if l[1] == "beat"] for x in (plain, early)]
        self.assertTrue(set(t[0]) <= set(t[1]) or set(t[1]) <= set(t[0]) or
                        abs(float(t[0][0]) - float(t[1][0])) < 0.01)

    def test_hits_only_before_there_is_a_tempo(self):
        kinds = [l[1] for l in run_beats(drums(120, 20)) if l[1] in ("hit", "beat")]
        self.assertIn("hit", kinds)
        self.assertNotIn("hit", kinds[kinds.index("beat"):])

    def test_no_beats_from_noise_or_silence(self):
        for audio in (noise(15, -60), [0.0] * (10 * RATE)):
            self.assertFalse([l for l in run_beats(audio) if l[1] == "beat"])

    def test_a_signal_starts_the_deck_again(self):
        mono = drums(120, 14)
        pcm = array.array("h", (v for x in mono for v in [int(x * 32767)] * 2)).tobytes()
        proc = subprocess.Popen([Detector.binary, "--channels", "2", "--format", "s16"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=False)
        try:
            proc.stdin.write(pcm)
            proc.stdin.flush()
            for _ in range(14):
                line = proc.stdout.readline().split()
            self.assertEqual(line[1], b"locked")
            proc.send_signal(signal.SIGUSR1)
            time.sleep(0.2)
            proc.stdin.write(pcm[:RATE * 4 * 2])
            proc.stdin.flush()
            self.assertEqual(proc.stdout.readline().split()[1], b"listening")
        finally:
            proc.stdin.close()
            proc.wait()
            proc.stdout.close()


DRIVER = r"""
#include <stdio.h>
#include "djmt1_bpm.h"
int main(void)
{
	short s[2 * 700]; float f[2 * 700]; long n = 0; size_t got; int block = 1;
	struct djmt1_beats *b = djmt1_beats_new(), *idle = djmt1_beats_new();
	struct djmt1_beats_state st;
	while ((got = fread(s, 4, block, stdin)) > 0) {
		for (size_t i = 0; i < 2 * got; i++) f[i] = s[i] / 32768.0f;
		djmt1_beats_feed(b, f, (int)got); n += got; block = block * 7 % 691 + 1;
		djmt1_beats_get(b, &st);
		if (n / 48000 != (n - (long)got) / 48000) printf("%ld %d %d %.2f %.3f\n", n / 48000, st.hears, st.locked, st.bpm, st.beat);
	}
	djmt1_beats_get(idle, &st); printf("idle %d %d\n", st.hears, st.locked);
	djmt1_beats_reset(b); djmt1_beats_get(b, &st); printf("reset %d\n", st.locked);
	djmt1_beats_free(b); djmt1_beats_free(idle); return 0;
}
"""


@unittest.skipUnless(shutil.which(os.environ.get("CC", "cc")), "no C compiler")
class Library(unittest.TestCase):
    """djmt1_bpm.h: the same tempo and beats as the program, whatever the block sizes."""

    def test_the_same_as_the_program(self):
        cc = os.environ.get("CC", "cc")
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "driver.c")
            with open(src, "w") as f:
                f.write(DRIVER)
            exe, prog = os.path.join(d, "driver"), os.path.join(d, "djmt1-bpm")
            subprocess.run([cc, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-DDJMT1_BPM_LIBRARY",
                            "-I", os.path.dirname(SOURCE), "-o", exe, src, SOURCE, "-lm"], check=True)
            subprocess.run([cc, "-O2", "-o", prog, SOURCE, "-lm"], check=True)
            for bpm in (97.3, 128):
                pcm = array.array("h", (v for x in drums(bpm, 25, start_beat=0.3) for v in [int(x * 32767)] * 2)).tobytes()
                lib = subprocess.run([exe], input=pcm, stdout=subprocess.PIPE, check=True).stdout.decode().split("\n")
                out = subprocess.run([prog, "--beats", "--channels", "2", "--format", "s16"], input=pcm,
                                     stdout=subprocess.PIPE, check=True).stdout.decode().split("\n")
                states = [l.split() for l in out if len(l.split()) == 5]
                for l in lib[:len(states)]:
                    sec, hears, locked, tempo, _ = l.split()
                    self.assertEqual(states[int(sec) - 1][1] == "locked", locked == "1")
                    self.assertEqual(states[int(sec) - 1][2], tempo)
                    self.assertEqual(hears, "2")
                beat, tempo = float(lib[len(states) - 1].split()[4]), float(lib[len(states) - 1].split()[3])
                for t in [float(l.split()[2]) for l in out if " beat " in l][-6:]:
                    off = (beat - t * RATE) * tempo / 60 / RATE
                    self.assertLess(abs(off - round(off)) * 60000 / tempo, 1.0)
                self.assertEqual(lib[len(states):len(states) + 2], ["idle 0 0", "reset 0"])


HINTS = r"""
#include <stdio.h>
#include <stdlib.h>
#include "djmt1_bpm.h"
int main(int argc, char **argv)     /* [second bpm]...: a hint at that second; -1 is a reset */
{
	short s[2 * 480]; float f[2 * 480]; long n = 0; int a;
	struct djmt1_beats *b = djmt1_beats_new();
	struct djmt1_beats_state st;
	while (fread(s, 4, 480, stdin) == 480) {
		for (int i = 0; i < 960; i++) f[i] = s[i] / 32768.0f;
		for (a = 1; a + 1 < argc; a += 2)
			if (atol(argv[a]) * 48000 == n) {
				if (atof(argv[a + 1]) < 0) djmt1_beats_reset(b);
				else djmt1_beats_hint(b, atof(argv[a + 1]));
			}
		djmt1_beats_feed(b, f, 480); n += 480;
		djmt1_beats_get(b, &st);
		if (n % 48000 == 0) printf("%d %.2f\n", st.locked, st.bpm);
	}
	djmt1_beats_free(b); return 0;
}
"""


@unittest.skipUnless(shutil.which(os.environ.get("CC", "cc")), "no C compiler")
class Hint(unittest.TestCase):
    """djmt1_beats_hint(): the DJ says about where the tempo is."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        src = os.path.join(cls.tmp.name, "hints.c")
        with open(src, "w") as f:
            f.write(HINTS)
        cls.exe = os.path.join(cls.tmp.name, "hints")
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-DDJMT1_BPM_LIBRARY", "-I", os.path.dirname(SOURCE), "-o", cls.exe, src, SOURCE, "-lm"],
                       check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_hints(self, mono, *hints):
        """[bpm or None for each second], with hints (second, bpm) given on the way."""
        out = subprocess.run([self.exe] + [str(v) for h in hints for v in h], input=s16(mono, mono),
                             stdout=subprocess.PIPE, check=True).stdout.decode().split("\n")
        return [float(l.split()[1]) if l.split()[0] == "1" else None for l in out if l]

    def assert_reads(self, seconds, bpm, tol=0.3):
        self.assertTrue(seconds)
        for b in seconds:
            self.assertIsNotNone(b, "no tempo")
            self.assertAlmostEqual(b, bpm, delta=tol)

    def test_outside_the_range_then_free_then_reset(self):
        got = self.run_hints(drums(174.0, 45), (14, 174), (24, 0), (32, -1))
        self.assert_reads(got[9:14], 87.0)          # by itself: the octave inside 75 to 150
        self.assert_reads(got[17:24], 174.0)        # three seconds after the hint
        self.assert_reads(got[24:32], 174.0)        # hint 0: the tempo held stays
        self.assertIsNone(got[32])                  # reset: starts again, and by itself
        self.assert_reads(got[41:], 87.0)

    def test_corrects_a_wrong_reading(self):
        # Three against four, loud: read as four thirds of the tempo.
        audio = breaks("four", 96.0, 34, three=0.8)
        self.assert_reads(self.run_hints(audio)[20:], 128.0)
        got = self.run_hints(audio, (20, 96))
        self.assert_reads(got[23:], 96.0)

    def test_a_hint_near_enough(self):
        # 5% off is still a hint; the tempo read is the record's, not the hint's.
        self.assert_reads(self.run_hints(drums(160.0, 24), (10, 152))[13:], 160.0)

    def test_given_before_the_music(self):
        got = self.run_hints([0.0] * (3 * RATE) + breaks("broken", 128.0, 20), (1, 128))
        self.assert_reads(got[8:], 128.0)           # five seconds into the music

    def test_no_tempo_from_noise(self):
        got = self.run_hints(noise(60, -45, crackle_per_s=6), (5, 128))
        self.assertEqual(set(got), {None})

    def test_no_tempo_far_from_the_hint(self):
        # The hint is believed: a 100 BPM hint on a steady 120 gives nothing, not 120.
        got = self.run_hints(drums(120.0, 30), (10, 100))
        self.assert_reads(got[7:10], 120.0)
        self.assertEqual(set(got[11:]), {None})


TAPS = r"""
#include <stdio.h>
#include <stdlib.h>
#include "djmt1_bpm.h"
int main(int argc, char **argv)     /* AT BPM BEAT TAPS: at this second the DJ has tapped so */
{
	short s[2 * 480]; float f[2 * 480]; long n = 0, at = 0;
	struct djmt1_beats *b = djmt1_beats_new();
	struct djmt1_beats_state st;
	if (argc > 1) at = (long)(atof(argv[1]) * 48000);
	while (fread(s, 4, 480, stdin) == 480) {
		int say = 0;
		for (int i = 0; i < 960; i++) f[i] = s[i] / 32768.0f;
		djmt1_beats_feed(b, f, 480); n += 480;
		if (at > 0 && n >= at) {
			djmt1_beats_tap(b, atof(argv[2]), atof(argv[3]) * 48000, atoi(argv[4]));
			at = 0; say = 1;
		}
		djmt1_beats_get(b, &st);
		if (say || n % 48000 == 0) printf("%.2f %d %.4f %.1f\n", n / 48000.0, st.locked, st.bpm, st.beat);
	}
	djmt1_beats_free(b); return 0;
}
"""


@unittest.skipUnless(shutil.which(os.environ.get("CC", "cc")), "no C compiler")
class Tapped(unittest.TestCase):
    """djmt1_beats_tap(): the DJ taps along with the beat."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        src = os.path.join(cls.tmp.name, "taps.c")
        with open(src, "w") as f:
            f.write(TAPS)
        cls.exe = os.path.join(cls.tmp.name, "taps")
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-DDJMT1_BPM_LIBRARY", "-I", os.path.dirname(SOURCE), "-o", cls.exe, src, SOURCE, "-lm"],
                       check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def tap(self, mono, at, bpm, beat, taps=4):
        """{second: (bpm or None, the frame of a beat)}: from the tap on, which is the first."""
        out = subprocess.run([self.exe] + [str(v) for v in (at, bpm, beat, taps)], input=s16(mono, mono),
                             stdout=subprocess.PIPE, check=True).stdout.decode().split("\n")
        rows = [l.split() for l in out if l]
        return {float(r[0]): (float(r[2]) if r[1] == "1" else None, float(r[3])) for r in rows if float(r[0]) >= at}

    def assert_beats(self, got, bpm, first_kick, tempo_tol, ms):
        self.assertTrue(got)
        for second, (tempo, beat) in got.items():
            self.assertIsNotNone(tempo, "no tempo at %.2f s" % second)
            self.assertLess(abs(tempo / bpm - 1), tempo_tol, "%.2f bpm at %.2f s" % (tempo, second))
            off = (beat / RATE - first_kick) * bpm / 60
            self.assertLess(abs(off - round(off)) * 60000 / bpm, ms, "the beat at %.2f s" % second)

    def test_the_beat_is_there_at_the_last_tap(self):
        # Four taps, the first after a second: 1.5% too fast, and 22 ms late.
        kick = 0.4 * 60 / 124
        got = self.tap(drums(124.0, 30, start_beat=0.4), 2.7, 125.9, kick + 4 * 60 / 124 + 0.022)
        self.assert_beats(got, 124.0, kick, 0.006, 8)
        self.assert_beats({s: v for s, v in got.items() if s > 6}, 124.0, kick, 0.001, 6)

    def test_three_taps_are_enough(self):
        kick = 0.4 * 60 / 97.3
        got = self.tap(drums(97.3, 20, start_beat=0.4), 2.6, 94.0, kick + 2 * 60 / 97.3 - 0.03, 3)
        self.assert_beats(got, 97.3, kick, 0.008, 10)

    def test_it_stays_with_the_dj_where_the_music_is_ambiguous(self):
        # By itself it reads this one as 128, four thirds of its tempo.
        audio = breaks("four", 96.0, 40, three=0.8)
        rng = random.Random(1)      # breaks() makes its hits with these numbers, and then this one
        _burst(0.12, 0, 0.03, rng), _burst(0.04, 0, 0.008, rng)
        start = rng.random() * 0.4
        got = self.tap(audio, start + 2.7, 97.0, start + 2 * 60 / 96.0 + 0.01)
        for second, (tempo, _) in got.items():
            self.assertAlmostEqual(tempo, 96.0, delta=0.7, msg="at %.2f s" % second)

    def test_the_beat_stays_where_the_dj_has_it(self):
        # Between the kicks, where there is only a hat: by itself it goes to the kicks.
        beat = 60 / 124
        hat = 0.4 * beat + beat / 2
        got = self.tap(drums(124.0, 30, start_beat=0.4), 2.7, 124.5, hat + 3 * beat + 0.015)
        self.assert_beats(got, 124.0, hat, 0.02, 15)
        self.assert_beats({s: v for s, v in got.items() if s > 6}, 124.0, hat, 0.001, 8)

    def test_until_there_is_another_record(self):
        beat = 60 / 124
        first = drums(124.0, 16, start_beat=0.4)
        silence = 7
        got = self.tap(first + [0.0] * (silence * RATE) + drums(124.0, 22, start_beat=0.3), 2.7, 124.0,
                       0.4 * beat + beat / 2 + 3 * beat)
        later = {s: v for s, v in got.items() if s > 16 + silence + 10}
        self.assert_beats(later, 124.0, 16 + silence + 0.3 * beat, 0.004, 8)

    def test_outside_the_range(self):
        kick = 0.4 * 60 / 174
        got = self.tap(drums(174.0, 30, start_beat=0.4), 2.4, 171.5, kick + 3 * 60 / 174 + 0.01)
        self.assert_beats(got, 174.0, kick, 0.008, 10)

    def test_the_next_track_is_free_again(self):
        first = drums(124.0, 16, start_beat=0.4)
        audio = first + on_a_record([0.0] * (7 * RATE)) + drums(100.0, 22)
        got = self.tap(audio, 2.7, 124.0, 0.4 * 60 / 124 + 4 * 60 / 124)
        for second, (tempo, _) in got.items():
            if second > 16 + 7 + 9:
                self.assertAlmostEqual(tempo, 100.0, delta=0.3, msg="at %.2f s" % second)

    def test_without_anything_to_go_by_it_is_as_tapped(self):
        got = self.tap(noise(12, -45, crackle_per_s=6), 4.0, 120.0, 3.0, 8)
        self.assertAlmostEqual(got[4.0][0], 120.0, delta=1.5)


if __name__ == "__main__":
    unittest.main()
