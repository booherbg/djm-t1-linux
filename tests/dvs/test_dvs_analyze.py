"""dvs_analyze.py against synthetic captures from make_test_wav.py: a clean
recording passes, and each fault the box has had, or could have, is caught.

    python3 -m unittest discover -s tests/dvs -v      (from the repository root)

The timecode tests need tcline. They build it from Mixxx's xwax ($XWAX_DIR,
$MIXXX_DIR, or a mixxx checkout beside the repository) or take $TCLINE; with
neither they are skipped, saying why.

SPDX-License-Identifier: MIT
"""
import argparse
import contextlib
import io
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dvs_analyze as da    # noqa: E402
import make_test_wav as mk  # noqa: E402

with open(os.path.join(HERE, "thresholds.json")) as _f:
    THRESHOLDS = json.load(_f)


def opts(**kw):
    ns = argparse.Namespace(decks=None, timecode=None, expect_pitch=None, any_pitch=False)
    ns.__dict__.update(kw)
    return ns


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="dvs-analyze-test-")
        cls.tcline = os.environ.get("TCLINE") or da.build_tcline(da.find_xwax(), cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def capture(self, name, **kw):
        kw.setdefault("seconds", 2.5)
        path = os.path.join(self.tmp, name)
        mk.generate(path, **kw)
        return path

    def analyze(self, path, a=None, sidecar=None, baseline=None, decode=True):
        return da.analyze(path, a or opts(), THRESHOLDS, sidecar, baseline,
                          self.tcline if decode else None)

    def status(self, result, name):
        found = [c["status"] for c in result["checks"] if c["name"] == name]
        self.assertTrue(found, f"no check named {name!r}: {[c['name'] for c in result['checks']]}")
        return found[0]

    def need_tcline(self):
        if not self.tcline:
            self.skipTest("no tcline: set MIXXX_DIR to a Mixxx checkout (for lib/xwax), or TCLINE")


class TestReading(Base):
    def test_wav_and_raw_read_the_same(self):
        w = self.capture("same.wav")
        r = self.capture("same.raw", raw=True)
        dw, iw = da.read_capture(w)
        dr, ir = da.read_capture(r)
        self.assertEqual(dw, dr)
        self.assertEqual((iw["container"], ir["container"]), ("wav", "raw"))
        self.assertEqual(iw["frames"], int(2.5 * 48000))

    def test_a_header_arecord_never_finished_reads_to_the_end(self):
        path = self.capture("unfinished.wav")
        with open(path, "r+b") as f:
            f.seek(40)
            f.write(struct.pack("<I", 0))
        _, info = da.read_capture(path)
        self.assertEqual(info["frames"], int(2.5 * 48000))

    def test_a_stereo_wav_is_refused(self):
        path = os.path.join(self.tmp, "stereo.wav")
        with open(path, "wb") as f:
            data = b"\x01\x00" * 2 * 4800
            f.write(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE")
            f.write(b"fmt " + struct.pack("<IHHIIHH", 16, 1, 2, 48000, 192000, 4, 16))
            f.write(b"data" + struct.pack("<I", len(data)) + data)
        with self.assertRaises(da.CaptureError):
            da.read_capture(path)

    def test_zero_runs_count_only_whole_units(self):
        # 2 zero frames, but the zero bytes around them spill into neighbours
        buf = b"\x01" * 17 + b"\x00" * (1 + 36 + 5) + b"\x02" * 13
        self.assertEqual(da.zero_runs(buf, 18), [(1, 2)])
        self.assertEqual(da.zero_runs(b"\x00\x00\x00\x01" + b"\x00" * 12, 4, 2), [(1, 3)])

    def test_channels_decode_signed_24_bit(self):
        frame = (b"\xff\xff\x7f" + b"\x00\x00\x80" + b"\x01\x00\x00" + b"\xff\xff\xff"
                 + b"\x00" * 6)
        vals = [da.channel(frame * 2, c)[0][0] for c in range(4)]
        self.assertEqual(vals, [8388607, -8388608, 1, -1])


class TestClean(Base):
    def test_a_clean_capture_passes(self):
        self.need_tcline()
        r = self.analyze(self.capture("clean.wav", pitch=(1.0, 1.02)))
        self.assertEqual(r["verdict"], "pass", r["summary"])
        self.assertEqual(r["zero_frames"]["startup_ms"], 10.0)
        self.assertEqual(r["zero_frames"]["runs"], [])
        d1, d2 = r["decks"]["1"]["decode"], r["decks"]["2"]["decode"]
        self.assertAlmostEqual(d1["pitch_mean"], 1.0, delta=0.002)
        self.assertAlmostEqual(d2["pitch_mean"], 1.02, delta=0.002)
        self.assertGreaterEqual(d1["valid_fraction"], 0.99)
        self.assertLess(d1["lock_s"], 0.5)
        self.assertEqual(d1["position_jumps"], 0)
        for s in r["channels"][:4]:
            self.assertAlmostEqual(s["rms_dbfs"], -19, delta=1.5)
            self.assertAlmostEqual(s["freq_hz"], 1000, delta=30)

    def test_rec_out_is_exactly_zero_and_only_informs(self):
        r = self.analyze(self.capture("rec.wav"), decode=False)
        self.assertEqual(r["channels"][4]["zero_fraction"], 1.0)
        self.assertEqual(self.status(r, "USB5 REC L (REC OUT)"), "info")

    def test_without_tcline_the_decode_is_skipped_not_failed(self):
        r = self.analyze(self.capture("nodecode.wav"), decode=False)
        self.assertEqual(self.status(r, "deck 1 (USB1/2) decode"), "skip")
        self.assertEqual(r["verdict"], "pass")

    def test_an_idle_deck_is_judged_on_its_noise_floor(self):
        r = self.analyze(self.capture("idle.wav", decks=(1,)), decode=False)
        self.assertFalse(r["decks"]["2"]["playing"])
        self.assertEqual(self.status(r, "deck 2 (USB3/4) USB3 CH2 L noise floor"), "pass")
        self.assertAlmostEqual(r["channels"][2]["rms_dbfs"], -83, delta=1)


class TestFaults(Base):
    def test_the_mid_stream_mute_fails(self):
        r = self.analyze(self.capture("mute.wav", dropouts=[(1.5, 250)]), decode=False)
        self.assertEqual(self.status(r, "all-zero dropout"), "fail")
        self.assertEqual(r["zero_frames"]["runs"], [{"start_s": 1.5, "ms": 250.0}])
        self.assertEqual(r["verdict"], "fail")
        self.assertIn("all-zero dropout", r["summary"])
        for s in r["channels"][:4]:     # the mute is reported once, not again as four stuck inputs
            self.assertEqual(self.status(r, f"{s['name']} not stuck"), "pass")
            self.assertEqual(s["longest_zero_ms"], 250.0)

    def test_a_mute_after_the_start_up_zeros_is_still_a_mute(self):
        r = self.analyze(self.capture("early.wav", dropouts=[(0.02, 5)]), decode=False)
        self.assertEqual(r["zero_frames"]["startup_ms"], 10.0)
        self.assertEqual(self.status(r, "all-zero dropout"), "fail")

    def test_a_short_zero_run_warns(self):
        r = self.analyze(self.capture("blip.wav", dropouts=[(1.0, 0.5)]), decode=False)
        self.assertEqual(self.status(r, "short zero runs"), "warn")
        self.assertEqual(self.status(r, "all-zero dropout"), "pass")

    def test_long_start_up_zeros_warn(self):
        r = self.analyze(self.capture("slowstart.wav", startup_ms=200), decode=False)
        self.assertEqual(self.status(r, "start-up zeros"), "warn")

    def test_a_dead_channel_fails(self):
        r = self.analyze(self.capture("dead.wav", dead=[3]), decode=False)
        self.assertEqual(self.status(r, "USB3 CH2 L not stuck"), "fail")
        self.assertEqual(self.status(r, "USB4 CH2 R not stuck"), "pass")

    def test_a_dead_channel_during_a_mute_still_fails(self):
        r = self.analyze(self.capture("deadmute.wav", dead=[2], dropouts=[(1.5, 250)]), decode=False)
        self.assertEqual(self.status(r, "USB2 CH1 R not stuck"), "fail")
        self.assertEqual(self.status(r, "USB1 CH1 L not stuck"), "pass")

    def test_dc_and_clipping_warn(self):
        r = self.analyze(self.capture("dc.wav", dc=[(1, 20000)], clip=[2]), decode=False)
        self.assertEqual(self.status(r, "USB1 CH1 L DC"), "warn")
        self.assertEqual(self.status(r, "USB2 CH1 R clipping"), "warn")
        self.assertEqual(r["verdict"], "warn")

    def test_no_timecode_on_a_playing_deck_fails_and_names_the_phono_routing(self):
        # The sidecar says both decks play, but USB3/4 carry only the noise
        # floor: what a lost PHONO routing (register 0x8002) looks like.
        r = self.analyze(self.capture("nophono.wav", decks=(1,)), opts(decks={1, 2}), decode=False)
        self.assertEqual(self.status(r, "deck 2 (USB3/4) timecode level"), "fail")
        detail = next(c["detail"] for c in r["checks"] if c["name"] == "deck 2 (USB3/4) timecode level")
        self.assertIn("0x8002", detail)

    def test_a_weak_signal_fails(self):
        r = self.analyze(self.capture("weak.wav", level_db=-15), opts(decks={1, 2}), decode=False)
        self.assertEqual(self.status(r, "deck 1 (USB1/2) timecode level"), "fail")

    def test_the_wrong_side_fails_and_says_which_side_it_is(self):
        self.need_tcline()
        r = self.analyze(self.capture("sideb.wav", timecode="serato_2b"), opts(decks={1, 2}))
        self.assertEqual(self.status(r, "deck 1 (USB1/2) decode"), "fail")
        self.assertIn("decodes as serato_2b", r["decks"]["1"]["decode_hint"])

    def test_crossed_plugs_fail_as_backwards(self):
        self.need_tcline()
        r = self.analyze(self.capture("crossed.wav", swap=(2,)), opts(decks={1, 2}))
        self.assertEqual(self.status(r, "deck 1 (USB1/2) decode"), "pass")
        self.assertEqual(self.status(r, "deck 2 (USB3/4) decode"), "fail")
        self.assertIn("swapped", r["decks"]["2"]["decode_hint"])

    def test_the_expected_pitch(self):
        self.need_tcline()
        side = {"decks": {"1": {"playing": True, "timecode": "serato_2a", "expected_pitch": 1.0},
                          "2": {"playing": True, "timecode": "serato_2a", "expected_pitch": 1.0}}}
        r = self.analyze(self.capture("pitch.wav", pitch=(1.02, 1.088)), sidecar=side)
        self.assertEqual(self.status(r, "deck 1 (USB1/2) pitch"), "warn")
        # 48 kHz read as 44.1 kHz, or the other way round: the 8% kind of fault
        self.assertEqual(self.status(r, "deck 2 (USB3/4) pitch"), "fail")
        r = self.analyze(self.capture("pitch.wav", pitch=(1.02, 1.088)), opts(any_pitch=True), sidecar=side)
        self.assertNotIn("deck 1 (USB1/2) pitch", [c["name"] for c in r["checks"]])


class TestBaseline(Base):
    def test_a_quieter_deck_than_the_baseline_warns(self):
        self.need_tcline()
        base = self.analyze(self.capture("base.wav"))
        r = self.analyze(self.capture("quiet.wav", level_db=-4), baseline=base)
        self.assertEqual(self.status(r, "vs baseline: USB1 CH1 L timecode level"), "warn")
        self.assertEqual(self.status(r, "vs baseline: deck 1 decode"), "pass")
        same = self.analyze(self.capture("again.wav", seed=2), baseline=base)
        self.assertEqual(same["verdict"], "pass", same["summary"])


class TestCommandLine(Base):
    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = da.main(list(argv))
        return code, out.getvalue()

    def test_exit_status_and_verdict_file(self):
        good = self.capture("cli-good.wav", decks=(1,))
        bad = self.capture("cli-bad.wav", dropouts=[(1.0, 100)])
        tc = ["--tcline", self.tcline] if self.tcline else ["--tcline", "/nonexistent-tcline"]
        if not self.tcline:
            tc = []
        code, out = self.run_main(good, "--decks", "1", *tc)
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.tmp, "cli-good.verdict.json")) as f:
            self.assertEqual(json.load(f)["verdict"], "pass")
        code, out = self.run_main(bad, "--no-json", "-q", *tc)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL", out)
        code, out = self.run_main(os.path.join(self.tmp, "missing.wav"))
        self.assertEqual(code, 2)

    def test_the_sidecar_beside_the_capture_is_used(self):
        path = self.capture("withside.wav", decks=(1,))
        with open(os.path.join(self.tmp, "withside.json"), "w") as f:
            json.dump({"decks": {"1": {"playing": True}, "2": {"playing": True}}, "notes": "test"}, f)
        code, out = self.run_main(path, "--no-json")
        self.assertEqual(code, 1, out)   # deck 2 was meant to play and did not
        self.assertIn("deck 2 (USB3/4) timecode level", out)


if __name__ == "__main__":
    unittest.main()
