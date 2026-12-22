#!/usr/bin/env python3
"""Tests of djmt1-bpm --key (bpm/djmt1_key.c) on synthetic audio: chords in a
known key, and the things that have no key (silence, surface noise, a control
record, drums). No recordings needed.

    python3 -m unittest discover -s tests/bpm          (or tests/run-offline.sh --only bpm)

Skipped when there is no C compiler."""
import math
import os
import random
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

import test_bpm as tb

RATE = tb.RATE
NOTES = {"C": 0, "C#": 1, "D": 2, "Eb": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "Ab": 8, "A": 9, "Bb": 10, "B": 11}


def hz(semitones_from_c, octave, tuning=1.0):
    return 440.0 * tuning * 2 ** ((semitones_from_c - 9) / 12.0 + octave - 4)


def song(tonic, minor, seconds, tuning=1.0, level_db=-14.0, bar=1.5):
    """A four-chord loop in a key, as mono floats: one, four, five, one, each
    a bass note, a triad and a tune note from the scale, every note with
    three overtones. TUNING scales every pitch (1.04: the platter 4% fast)."""
    third, sixth, seventh = (3, 8, 10) if minor else (4, 9, 11)
    scale = (0, 2, third, 5, 7, sixth, seventh)
    chords = ((0, 2, 4, 4), (3, 5, 0, 5), (4, 6, 1, 6), (0, 2, 4, 2))   # degrees: root, third, fifth, tune
    n = int(bar * RATE)
    loop = []
    for root, mid, top, tune in chords:
        freqs = [(hz(tonic + scale[root], 2, tuning), 1.0)]
        freqs += [(hz(tonic + scale[d], 3, tuning), 0.6) for d in (root, mid, top)]
        freqs += [(hz(tonic + scale[tune], 4, tuning), 0.5)]
        partials = [(2 * math.pi * f * h / RATE, a / h) for f, a in freqs for h in (1, 2, 3, 4)]
        loop += [sum(a * math.sin(w * i) for w, a in partials) * (0.4 + 0.6 * math.exp(-i / (0.5 * RATE)))
                 for i in range(n)]
    g = tb.db(level_db) / max(abs(v) for v in loop)
    loop = [v * g for v in loop]
    return (loop * (int(seconds * RATE) // len(loop) + 1))[:int(seconds * RATE)]


def kit(bpm, seconds, level_db=-12.0, seed=4):
    """Drums and nothing else: a kick that falls in pitch, a snare and hats of
    noise, no two hits alike."""
    rng = random.Random(seed)
    n = int(seconds * RATE)
    out = [0.0] * n
    beat = 60.0 * RATE / bpm
    k = 0
    while k * beat < n:
        at = int(k * beat)
        ph = 0.0
        for i in range(min(int(0.2 * RATE), n - at)):
            ph += 2 * math.pi * (45 + (110 + 20 * rng.random()) * math.exp(-i / (0.03 * RATE))) / RATE
            out[at + i] += 0.7 * math.sin(ph) * math.exp(-i / (0.07 * RATE))
        if k % 2 == 1:
            for i in range(min(int(0.15 * RATE), n - at)):
                out[at + i] += 0.4 * (rng.random() * 2 - 1) * math.exp(-i / (0.04 * RATE))
        at = int((k + 0.5) * beat)
        for i in range(max(0, min(int(0.04 * RATE), n - at))):
            out[at + i] += 0.2 * (rng.random() * 2 - 1) * math.exp(-i / (0.008 * RATE))
        k += 1
    g = tb.db(level_db) / 0.7
    return [v * g for v in out]


@unittest.skipUnless(shutil.which(os.environ.get("CC", "cc")), "no C compiler")
class Key(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="key-test.")
        cls.exe = os.path.join(cls.tmp, "djmt1-bpm")
        r = subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-O2", "-Wall", "-Wextra", "-o", cls.exe,
                            tb.SOURCE, "-lm"], capture_output=True, text=True)
        if r.returncode or r.stderr.strip():
            shutil.rmtree(cls.tmp)
            raise AssertionError("djmt1_bpm.c with djmt1_key.c does not compile cleanly:\n" + r.stderr)
        cls.a_minor = song(NOTES["A"], True, 50)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_raw(self, audio, *args):
        r = subprocess.run([self.exe] + list(args), input=audio, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        return r.stdout.decode().splitlines()

    def keys(self, lines, deck=1):
        """[(second, camelot, confidence, cents)] for a deck: the second is
        the number of that deck's once-a-second lines before the key line."""
        out, second = [], 0
        for line in lines:
            p = line.split()
            if int(p[0]) != deck:
                continue
            if p[1] == "key":
                self.assertEqual(len(p), 5, line)
                self.assertRegex(p[2], r"^(-|([1-9]|1[0-2])[AB])$", line)
                self.assertRegex(p[3], r"^[01]\.\d\d$", line)
                self.assertRegex(p[4], r"^-?\d+$", line)
                if p[2] == "-":
                    self.assertEqual(p[3:], ["0.00", "0"], line)
                out.append((second, p[2], float(p[3]), int(p[4])))
            elif p[1] in ("silent", "timecode", "listening", "locked"):
                second += 1
        return out

    def stereo(self, mono_or_pair, *args):
        pair = mono_or_pair if isinstance(mono_or_pair, tuple) else (mono_or_pair, mono_or_pair)
        return self.keys(self.run_raw(tb.s16(*pair), "--key", "--channels", "2", "--format", "s16", *args))

    def assert_key(self, keys, camelot, cents=0, by=30, tol=6):
        shown = [k for k in keys if k[1] != "-"]
        self.assertTrue(shown, "no key shown")
        self.assertLessEqual(shown[0][0], by, "the key came late")
        self.assertEqual({k[1] for k in shown}, {camelot})
        for second, _, conf, c in shown:
            self.assertAlmostEqual(c, cents, delta=tol, msg="cents at second %d" % second)
            self.assertGreater(conf, 0)

    def assert_no_key(self, keys):
        self.assertTrue(keys, "no key lines at all")
        self.assertEqual({k[1] for k in keys}, {"-"})

    def test_keys(self):
        self.assert_key(self.stereo(self.a_minor), "8A")
        for tonic, minor, camelot in (("C", False, "8B"), ("F#", True, "11A"), ("Eb", False, "5B")):
            with self.subTest(key=camelot):
                self.assert_key(self.stereo(song(NOTES[tonic], minor, 40)), camelot)

    def test_a_line_every_few_seconds_and_none_without_the_option(self):
        audio = tb.s16(self.a_minor, self.a_minor)
        with_key = self.run_raw(audio, "--key", "--channels", "2", "--format", "s16")
        without = self.run_raw(audio, "--channels", "2", "--format", "s16")
        self.assertEqual([l for l in with_key if l.split()[1] != "key"], without)
        self.assertFalse([l for l in without if "key" in l])
        seconds = [k[0] for k in self.keys(with_key)]
        self.assertEqual(seconds[0], 1)
        for a, b in zip(seconds, seconds[1:]):
            self.assertLessEqual(b - a, 5)

    def test_cents_is_the_tuning(self):
        # A = 448 Hz is 31 cents sharp; A = 432 Hz, 32 flat.
        self.assert_key(self.stereo(song(NOTES["A"], True, 40, tuning=448 / 440.0)), "8A", cents=31)
        self.assert_key(self.stereo(song(NOTES["A"], True, 40, tuning=432 / 440.0)), "8A", cents=-32)

    def test_follows_the_pitch_fader(self):
        # 4% up is 68 cents: nearer B flat than A. 8% down is 144: nearer G sharp than G.
        for ratio, camelot, cents in ((1.04, "3A", -32), (0.92, "1A", -44)):
            with self.subTest(ratio=ratio):
                keys = self.stereo(self.a_minor[:40 * RATE] + song(NOTES["A"], True, 40, tuning=ratio))
                self.assert_key([k for k in keys if k[0] <= 40], "8A")
                self.assert_key([k for k in keys if k[0] > 55], camelot, cents=cents, by=60)

    def test_quiet_noisy_record(self):
        audio = tb.mix([v * tb.db(-24) for v in self.a_minor], tb.noise(50, -52, crackle_per_s=3))
        self.assert_key(self.stereo(audio), "8A")

    def test_with_drums(self):
        self.assert_key(self.stereo(tb.mix(self.a_minor, kit(120, 50, level_db=-12))), "8A")

    def test_no_key_from_silence_or_noise(self):
        for name, audio in (("silence", [0.0] * (30 * RATE)), ("idle input", tb.noise(30, -83)),
                            ("surface noise", tb.noise(90, -48, crackle_per_s=4)),
                            ("loud crackle", tb.noise(60, -35, crackle_per_s=40))):
            with self.subTest(name):
                self.assert_no_key(self.stereo(audio))

    def test_no_key_from_drums_alone(self):
        self.assert_no_key(self.stereo(kit(124, 90)))

    def test_no_key_from_timecode(self):
        for pitch in (1.0, 0.92, 1.35):
            with self.subTest(pitch=pitch):
                self.assert_no_key(self.stereo(tb.timecode(40, pitch)))
        left, _ = tb.timecode(60)
        self.assert_no_key(self.stereo((left, [0.0] * len(left))))      # one channel dead
        self.assert_no_key(self.stereo((left, left)))                   # the two shorted

    def test_starts_again_after_the_needle_is_lifted(self):
        gap = [0.0] * (5 * RATE)
        keys = self.stereo(self.a_minor[:35 * RATE] + gap + song(NOTES["E"], True, 40))
        self.assert_key([k for k in keys if k[0] <= 35], "8A")
        between = [k for k in keys if 38 <= k[0] <= 45]
        self.assertTrue(between)
        self.assertEqual({k[1] for k in between}, {"-"})
        self.assert_key([k for k in keys if k[0] > 45], "9A", by=75)

    def test_timecode_after_music_ends_the_key(self):
        left, right = tb.timecode(15)
        keys = self.stereo((self.a_minor[:35 * RATE] + left, self.a_minor[:35 * RATE] + right))
        self.assert_key([k for k in keys if k[0] <= 35], "8A")
        self.assertEqual({k[1] for k in keys if k[0] >= 38}, {"-"})

    def test_six_channels_two_decks(self):
        tl, tr = tb.timecode(40)
        music, other = self.a_minor[:40 * RATE], song(NOTES["D"], False, 40)
        lines = self.run_raw(tb.s24(music, music, tl, tr, other, other), "--key")
        self.assert_key(self.keys(lines, 1), "8A")
        self.assert_no_key(self.keys(lines, 2))

    def test_a_signal_starts_the_deck_again(self):
        pcm = tb.s16(self.a_minor[:35 * RATE], self.a_minor[:35 * RATE])
        proc = subprocess.Popen([self.exe, "--key", "--channels", "2", "--format", "s16"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            proc.stdin.write(pcm)
            proc.stdin.flush()
            last, second = None, 0
            while second < 35:
                p = proc.stdout.readline().split()
                if p[1] == b"key":
                    last = p[2]
                else:
                    second += 1
            self.assertEqual(last, b"8A")
            proc.send_signal(signal.SIGUSR1)
            time.sleep(0.2)
            proc.stdin.write(pcm[:RATE * 4 * 3])
            proc.stdin.flush()
            self.assertEqual(proc.stdout.readline().split()[1], b"listening")
            self.assertEqual(proc.stdout.readline().split()[1:], [b"key", b"-", b"0.00", b"0"])
        finally:
            proc.stdin.close()
            proc.wait()
            proc.stdout.close()


if __name__ == "__main__":
    unittest.main()
