"""The Pi tools, dvs-health and dvs-golden, tested off the Pi: their parsers on
text captured from the appliance's formats, and dvs-golden's handling of the
kiosk supervisor against a fake one, so that every way out resumes it and the
restart flag is left only when Mixxx was really asked to close.

    python3 -m unittest discover -s tests/pi -v       (from the repository root)

Nothing here sends a real signal or touches /proc.

SPDX-License-Identifier: MIT
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import shutil
import signal
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))


def load(name, filename):
    loader = importlib.machinery.SourceFileLoader(name, os.path.join(HERE, filename))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


health = load("dvs_health", "dvs-health")
golden = load("dvs_golden", "dvs-golden")

STATUS_RUNNING = """state: RUNNING
owner_pid   : 1234
trigger_time: 5313.071848263
tstamp      : 5590.420224916
delay       : 1536
avail       : 512
avail_max   : 1536
-----
hw_ptr      : 13318656
appl_ptr    : 13317120
"""

ACONNECT = """client 0: 'System' [type=kernel]
    0 'Timer           '
\tConnecting To: 142:0
    1 'Announce        '
\tConnecting To: 142:0
client 14: 'Midi Through' [type=kernel]
    0 'Midi Through Port-0'
client 128: 'Pioneer DJM-T1' [type=user,pid=789]
    0 'DJM-T1 MIDI 1   '
\tConnecting To: 129:0[real:0]
\tConnected From: 129:1
client 129: 'PortMidi' [type=user,pid=1234]
    0 'PortMidi in     '
\tConnected From: 128:0[real:0]
"""

STATS = """npkt 8
nurb 4
zero_restart_ms 0
restart_gap_ms 1500
restarts 0
restart_streak 0
implicit_fb 0
set_rate 0
capture.running 1
capture.starts 2
capture.packets 120000
capture.xruns 0
capture.zero_packets 61
capture.zero_run 0
capture.zero_run_max 61
capture.zero_onsets 1
capture.zero_onset 1766329800.123456 stream_ms 48210 frames_extra 3 out_packets 48200 out_errors 0
playback.running 1
playback.xruns 0
"""

MIXXX_CFG = """[Channel1]
vinylcontrol_speed_type 33.3 RPM
vinylcontrol_vinyl_type Serato CV02 Vinyl, Side A

[Channel2]
vinylcontrol_speed_type 45 RPM
vinylcontrol_vinyl_type Serato CV02 Vinyl, Side B

[Library]
RescanOnStartup 1
"""


class TestHealthParsers(unittest.TestCase):
    def test_pcm_status(self):
        st = health.parse_kv(STATUS_RUNNING)
        self.assertEqual((st["state"], st["owner_pid"], st["hw_ptr"]), ("RUNNING", "1234", "13318656"))
        self.assertEqual(health.parse_kv("closed\n")["state"], "closed")

    def test_proc_stat_with_awkward_names(self):
        fields = " ".join(str(i) for i in range(5, 25))     # fields 5..24; 22 is the start time
        comm, state, ppid, start = health.parse_proc_stat(f"77 (a (b) c) S 812 {fields}")
        self.assertEqual((comm, state, ppid), ("a (b) c", "S", 812))
        self.assertEqual(start, 22)

    def test_aconnect(self):
        c = health.parse_aconnect(ACONNECT)
        self.assertEqual(c[128]["name"], "Pioneer DJM-T1")
        self.assertEqual(c[128]["pid"], 789)
        self.assertEqual(c[128]["ports"][0]["to"], ["129:0[real:0]"])
        self.assertIsNone(c[0]["pid"])

    def test_driver_stats(self):
        kv, onsets = health.parse_stats(STATS)
        self.assertEqual(kv["capture.zero_onsets"], 1)
        self.assertEqual(len(onsets), 1)
        self.assertTrue(onsets[0].startswith("capture 1766329800.123456"))

    def test_ring_levels_and_the_zero_signature(self):
        zero = health.ring_stats(bytes(18 * 2048))
        self.assertEqual(zero["zero_frames"], 2048)
        self.assertEqual(zero["channels"][0]["dbfs"], -200.0)
        up = (1000).to_bytes(3, "little", signed=True) * 4 + bytes(6)
        down = (-1000).to_bytes(3, "little", signed=True) * 4 + bytes(6)
        live = health.ring_stats((up + down) * 1024)
        self.assertEqual(live["zero_frames"], 0)
        self.assertAlmostEqual(live["channels"][0]["dbfs"], -78.5, delta=0.1)

    def test_throttled_bits(self):
        self.assertEqual(health.throttled_text(0x50005),
                         ["under-voltage now", "throttled now", "under-voltage since boot", "throttled since boot"])
        self.assertEqual(health.throttled_text(0), [])


class TestHealthChecks(unittest.TestCase):
    def report(self):
        return health.Report()

    def test_counters(self):
        for text, status in ((STATS, "warn"),
                             (STATS.replace("capture.zero_run 0", "capture.zero_run 1200"), "fail"),
                             (STATS.replace("capture.zero_onsets 1", "capture.zero_onsets 0"), "ok"),
                             (None, "info")):
            r = self.report()
            with mock.patch.object(health, "read", lambda p, d=None, t=text: t):
                health.check_counters(r)
            self.assertEqual(r.items[0]["status"], status, r.items[0]["detail"])

    def test_capture_audio(self):
        mixxx = mock.Mock(pid=1234)
        pair = ((1 << 20).to_bytes(3, "little", signed=True) * 4 + bytes(6)
                + (-1 << 20).to_bytes(3, "little", signed=True) * 4 + bytes(6))
        loud = health.ring_stats(pair * 32)
        zero = health.ring_stats(bytes(18 * 64))
        part = health.ring_stats(pair * 30 + bytes(18 * 4))
        for snaps, status in (([loud] * 3, "ok"), ([zero] * 3, "fail"), ([loud, part, loud], "warn")):
            r = self.report()
            with mock.patch.object(health, "ring_snapshots", return_value={"snapshots": snaps, "bytes": 18 * 64}):
                health.check_capture_audio(r, 0, mixxx, use_sudo=False)
            self.assertEqual(r.items[0]["status"], status, r.items[0]["detail"])
        r = self.report()
        with mock.patch.object(health, "ring_snapshots", side_effect=PermissionError):
            health.check_capture_audio(r, 0, mixxx, use_sudo=False)
        self.assertEqual(r.items[0]["status"], "skip")

    def test_streams(self):
        mixxx = mock.Mock(pid=1234)
        ptr = {"c": 1000, "p": 2000}

        def status(card, d, moving=True):
            if moving:
                ptr[d] += 12000
            return {"state": "RUNNING", "owner_pid": "1234", "hw_ptr": str(ptr[d]), "hw_params": {}}

        for fn, want in ((status, "ok"), (lambda c, d: status(c, d, moving=False), "fail"),
                         (lambda c, d: {"state": "XRUN", "hw_params": {}}, "fail")):
            r = self.report()
            with mock.patch.object(health, "pcm_status", fn), mock.patch.object(health.time, "sleep"):
                health.check_streams(r, 0, mixxx)
            self.assertEqual(r.items[0]["status"], want, r.items[0]["detail"])

    def test_summary_names_the_failure(self):
        r = self.report()
        r.add("ok", "card", "fine")
        r.add("fail", "capture audio", "every input exactly zero")
        self.assertTrue(r.summary().startswith("dvs-health: FAIL: capture audio: every input exactly zero"))
        self.assertEqual(r.worst(), 2)


class TestGoldenParsers(unittest.TestCase):
    def test_mixxx_settings_give_the_timecode_and_pitch(self):
        cfg = golden.parse_mixxx_cfg(MIXXX_CFG)
        plan = golden.deck_plan({1, 2}, None, False, cfg)
        self.assertEqual((plan["1"]["timecode"], plan["2"]["timecode"]), ("serato_2a", "serato_2b"))
        self.assertEqual((plan["1"]["expected_pitch"], plan["2"]["expected_pitch"]), (1.0, 1.35))
        self.assertEqual(plan["1"]["channels"], [1, 2])
        plan = golden.deck_plan({2}, "traktor_a", True, {})
        self.assertFalse(plan["1"]["playing"])
        self.assertEqual(plan["2"]["timecode"], "traktor_a")
        self.assertIsNone(plan["2"]["expected_pitch"])

    def test_stats(self):
        st = golden.parse_stats(STATS)
        self.assertEqual(st["capture.zero_run_max"], 61)
        self.assertEqual(len(st["capture.zero_onset"]), 1)
        self.assertIsNone(golden.parse_stats(None))


class FakePi:
    """A supervisor (pid 812) and its Mixxx (pid 1234), as dvs-golden sees them."""

    def __init__(self, runtime, closes_on_request=True, dies_on_term=True):
        self.runtime = runtime
        self.mixxx_state = "S"
        self.sup_state = "S"
        self.closes, self.dies_on_term = closes_on_request, dies_on_term
        self.signals = []
        self.wlrctl = []

    def proc_stat(self, pid):
        if pid == 1234:
            return ("mixxx", self.mixxx_state, 812, 5000)
        if pid == 812:
            return ("mixxx-kiosk", self.sup_state, 700, 100)
        return None

    def kill(self, pid, sig):
        self.signals.append((pid, sig))
        if pid == 812:
            self.sup_state = {signal.SIGSTOP: "T", signal.SIGCONT: "S"}.get(sig, self.sup_state)
        if pid == 1234 and sig in (signal.SIGTERM, signal.SIGKILL) and (self.dies_on_term or sig == signal.SIGKILL):
            self.mixxx_state = "Z"

    def run(self, cmd, timeout=10, env=None):
        if cmd[0] == "wlrctl":
            self.wlrctl.append(env.get("WAYLAND_DISPLAY"))
            if self.closes:
                self.mixxx_state = "Z"
        return 0, ""

    @contextlib.contextmanager
    def installed(self):
        watchdog = mock.Mock()
        watchdog.poll.return_value = None
        with mock.patch.object(golden, "proc_stat", self.proc_stat), \
                mock.patch.object(golden.os, "kill", self.kill), \
                mock.patch.object(golden.os, "killpg"), \
                mock.patch.object(golden, "run", self.run), \
                mock.patch.object(golden, "environ_of",
                                  lambda pid: {"XDG_RUNTIME_DIR": self.runtime, "WAYLAND_DISPLAY": "wayland-0"}), \
                mock.patch.object(golden.Kiosk, "start_watchdog", lambda k, d: watchdog), \
                mock.patch.object(golden, "CLOSE_GRACE", 0.05), \
                mock.patch.object(golden, "TERM_GRACE", 0.05), \
                mock.patch.object(golden.time, "sleep"), \
                contextlib.redirect_stdout(io.StringIO()):
            yield


class TestKiosk(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dvs-golden-test-")
        self.flag = os.path.join(self.tmp, "mixxx-kiosk.restart")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_clean_close_keeps_the_flag_and_resumes(self):
        pi = FakePi(self.tmp)
        with pi.installed():
            k = golden.Kiosk(812, 1234)
            k.freeze(60)
            self.assertEqual(pi.sup_state, "T")
            self.assertTrue(os.path.exists(self.flag))
            k.close_mixxx()
            k.resume()
        self.assertEqual(pi.sup_state, "S")
        self.assertTrue(os.path.exists(self.flag), "the supervisor needs the flag to restart Mixxx")
        self.assertNotIn((1234, signal.SIGTERM), pi.signals)
        self.assertEqual(pi.wlrctl, ["wayland-0"])

    def test_a_mixxx_that_will_not_close_gets_sigterm_like_the_kiosk_gives_it(self):
        pi = FakePi(self.tmp, closes_on_request=False)
        with pi.installed():
            k = golden.Kiosk(812, 1234)
            k.freeze(60)
            k.close_mixxx()
            k.resume()
        self.assertIn((1234, signal.SIGTERM), pi.signals)
        self.assertNotIn((1234, signal.SIGKILL), pi.signals)
        self.assertEqual(pi.sup_state, "S")

    def test_one_that_survives_sigterm_too_is_killed_or_given_up_on(self):
        pi = FakePi(self.tmp, closes_on_request=False, dies_on_term=False)
        with pi.installed():
            k = golden.Kiosk(812, 1234)
            k.freeze(60)
            k.close_mixxx()
            k.resume()
        self.assertIn((1234, signal.SIGKILL), pi.signals)
        self.assertEqual(pi.sup_state, "S")

    def test_stopped_before_mixxx_was_asked_the_flag_goes_again(self):
        pi = FakePi(self.tmp)
        with pi.installed():
            k = golden.Kiosk(812, 1234)
            k.freeze(60)
            k.resume()            # e.g. Ctrl-C between freezing and closing
        self.assertFalse(os.path.exists(self.flag), "a stale flag would turn the next shutdown into a restart")
        self.assertEqual(pi.sup_state, "S")
        self.assertEqual(pi.mixxx_state, "S")

    def test_resume_twice_is_harmless(self):
        pi = FakePi(self.tmp)
        with pi.installed():
            k = golden.Kiosk(812, 1234)
            k.freeze(60)
            k.close_mixxx()
            k.resume()
            k.resume()
        self.assertEqual([s for p, s in pi.signals if p == 812], [signal.SIGSTOP, signal.SIGCONT])


class TestGoldenRefusals(unittest.TestCase):
    """main() must refuse, and touch nothing, in each of these."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dvs-golden-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def main(self, *argv, mixxx=(1234,), sup_state="S", euid=501, tty=False, answer=True, card="RUNNING",
             record=None):
        pi = FakePi(self.tmp)
        pi.sup_state = sup_state
        out = io.StringIO()
        seen = []

        def pids(comm):      # after the recording a new Mixxx (1300) has started
            seen.append(comm)
            return list(mixxx) if len(seen) == 1 else [1300]

        with pi.installed(), \
                mock.patch.object(golden.sys, "stdin", mock.Mock(isatty=lambda: tty)), \
                mock.patch.object(golden, "ask", return_value=answer), \
                mock.patch.object(golden, "record", record or (lambda path, secs, duplex: (1, "no device"))), \
                mock.patch.object(golden, "versions", return_value={"djmt1_audio_srcversion": "ABC"}), \
                mock.patch.object(golden, "bridge_pid", return_value=789), \
                mock.patch.object(golden.os, "geteuid", return_value=euid), \
                mock.patch.object(golden, "card_index", return_value=0), \
                mock.patch.object(golden.os.path, "exists",
                                  lambda p: True if p == golden.CARD_DIR else os.path.lexists(p)), \
                mock.patch.object(golden.shutil, "which", return_value="/usr/bin/true"), \
                mock.patch.object(golden, "pids_named", pids), \
                mock.patch.object(golden, "supervisors", return_value=[812]), \
                mock.patch.object(golden, "is_supervisor", lambda pid: pid == 812), \
                mock.patch.object(golden, "pcm_state", return_value=(card, "1234")), \
                mock.patch.object(golden, "config_mode_running", return_value=False), \
                contextlib.redirect_stdout(out):
            code = golden.main(list(argv) + ["--out", self.tmp])
        return code, out.getvalue(), pi

    def test_root_is_refused(self):
        code, out, pi = self.main("--stop-mixxx", euid=0)
        self.assertEqual(code, 1)
        self.assertIn("not root", out)
        self.assertEqual(pi.signals, [])

    def test_mixxx_running_needs_stop_mixxx(self):
        code, out, pi = self.main()
        self.assertEqual(code, 1)
        self.assertIn("--stop-mixxx", out)
        self.assertEqual(pi.signals, [])

    def test_an_already_frozen_supervisor_is_left_alone(self):
        code, out, pi = self.main("--stop-mixxx", sup_state="T")
        self.assertEqual(code, 1)
        self.assertIn("already frozen", out)
        self.assertEqual(pi.signals, [])

    def test_a_starting_kiosk_is_not_raced(self):
        code, out, pi = self.main("--stop-mixxx", mixxx=())
        self.assertEqual(code, 1)
        self.assertIn("may be starting", out)

    def test_no_answer_at_the_terminal_changes_nothing(self):
        code, out, pi = self.main("--stop-mixxx", tty=True, answer=False)
        self.assertEqual(code, 1)
        self.assertIn("no answer", out)
        self.assertEqual(pi.signals, [])

    def test_a_recording_end_to_end(self):
        def record(path, secs, duplex):
            with open(path, "wb") as f:
                f.write(b"RIFF")
            return 0, ""

        code, out, pi = self.main("--stop-mixxx", "--name", "t", "--notes", "bench", card="closed", record=record)
        self.assertEqual(code, 0, out)
        self.assertEqual(pi.sup_state, "S")
        self.assertEqual([s for p, s in pi.signals if p == 812], [signal.SIGSTOP, signal.SIGCONT])
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "mixxx-kiosk.restart")))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "t.wav")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "t.wav.part")))
        import json
        with open(os.path.join(self.tmp, "t.json")) as f:
            side = json.load(f)
        self.assertEqual(side["notes"], "bench")
        self.assertTrue(side["decks"]["1"]["playing"])
        self.assertEqual(side["decks"]["2"]["expected_pitch"], 1.0)
        self.assertEqual(side["versions"]["djmt1_audio_srcversion"], "ABC")
        self.assertIn("Mixxx is starting again (pid 1300)", out)

    def test_a_failed_recording_still_restarts_mixxx(self):
        code, out, pi = self.main("--stop-mixxx", "--name", "t", card="closed")
        self.assertEqual(code, 1)
        self.assertIn("arecord failed", out)
        self.assertEqual(pi.sup_state, "S")
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "mixxx-kiosk.restart")))
        self.assertEqual([f for f in os.listdir(self.tmp) if f.startswith("t.")], [], "no half-written recording")

    def test_a_card_that_stays_open_is_not_recorded_over(self):
        code, out, pi = self.main("--stop-mixxx", card="RUNNING")
        self.assertEqual(code, 1)
        self.assertIn("still open", out)
        self.assertEqual(pi.sup_state, "S")

    def test_dry_run_touches_nothing(self):
        code, out, pi = self.main("--stop-mixxx", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("would freeze the supervisor (pid 812)", out)
        self.assertEqual(pi.signals, [])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "mixxx-kiosk.restart")))


if __name__ == "__main__":
    unittest.main()
