#!/usr/bin/env python3
"""Judge a DJM-T1 capture: levels, the all-zero dropout, DC, clipping, and the
timecode as Mixxx's own decoder (xwax, through tcline) reads it.

    dvs_analyze.py CAPTURE [--baseline OLD.verdict.json] [--json OUT.json]
                   [--decks 1,2|none] [--timecode serato_2a] [--any-pitch]
                   [--thresholds FILE] [--tcline PATH | --xwax DIR] [--strict]

CAPTURE is a WAV from dvs-golden, whose sidecar (the same name, .json) says
which decks were playing, which timecode and at what pitch, or a raw recording
from tools/dvs-check/dvs-capture.sh: six channels, S24_3LE, 48 kHz. Without a
sidecar or --decks, a pair carrying a ~1 kHz tone at a timecode level counts as
a playing deck.

It prints a report and writes a verdict, CAPTURE with .verdict.json for its
extension unless --json says otherwise: every measurement, every check with its
limit, and the overall result. Keep the verdict of a capture from a box that
works as a baseline, and --baseline compares a later capture with it.

Timecode is decoded by tools/dvs-check/tcline.c, built on the fly from Mixxx's
copy of xwax (lib/xwax in a Mixxx checkout: --xwax, $XWAX_DIR, $MIXXX_DIR, or a
mixxx checkout found beside this repository), or a tcline given with --tcline
or found on the PATH. Without one the timecode checks are skipped, not failed.

Exit status: 0 pass (warnings allowed; --strict fails on them too), 1 fail,
2 the capture could not be read.

SPDX-License-Identifier: MIT
"""
import argparse
import array
import hashlib
import json
import math
import operator
import os
import re
import shutil
import subprocess
import sys
import tempfile

RATE = 48000
CHANNELS = 6
FRAME = 3 * CHANNELS
FULL_SCALE = float(1 << 23)
NAMES = ["USB1 CH1 L", "USB2 CH1 R", "USB3 CH2 L", "USB4 CH2 R", "USB5 REC L", "USB6 REC R"]
DECK_PAIRS = {1: (0, 1), 2: (2, 3)}          # deck -> channel indexes (USB1/2, USB3/4)
SIBLING = {"serato_2a": "serato_2b", "serato_2b": "serato_2a",
           "traktor_a": "traktor_b", "traktor_b": "traktor_a",
           "pioneer_a": "pioneer_b", "pioneer_b": "pioneer_a"}
HERE = os.path.dirname(os.path.abspath(__file__))
XWAX_SOURCES = ["timecoder", "timecoder_mk2", "lut", "lut_mk2", "filters", "fmatrix",
                "pitch_kalman", "ringbuffer"]
_SIGN = bytes(0xFF if i & 0x80 else 0 for i in range(256))


class CaptureError(Exception):
    pass


def dbfs(x):
    """Amplitude in 24-bit counts -> dBFS, floored at -200 for exact zero."""
    return round(20 * math.log10(x / FULL_SCALE), 2) if x > 0 else -200.0


# --- reading ------------------------------------------------------------------

def read_capture(path):
    """(sample bytes, a multiple of 18; description dict). Raises CaptureError."""
    with open(path, "rb") as f:
        b = f.read()
    info = {"path": os.path.abspath(path), "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()}
    if b[:4] == b"RIFF" and b[8:12] == b"WAVE":
        info["container"] = "wav"
        fmt, off, size, o = None, None, None, 12
        while o + 8 <= len(b):
            cid, sz = b[o:o + 4], int.from_bytes(b[o + 4:o + 8], "little")
            if cid == b"fmt " and o + 24 <= len(b):
                tag, ch, rate, _, align, bits = (int.from_bytes(b[o + 8 + a:o + 8 + a + n], "little")
                                                 for a, n in ((0, 2), (2, 2), (4, 4), (8, 4), (12, 2), (14, 2)))
                fmt = {"tag": tag, "channels": ch, "rate": rate, "block_align": align, "bits": bits}
            if cid == b"data":
                off, size = o + 8, sz
                break
            o += 8 + sz + (sz & 1)
        if fmt is None or off is None:
            raise CaptureError(f"{path}: a WAV without fmt and data chunks")
        if (fmt["tag"] not in (1, 0xFFFE) or fmt["channels"] != CHANNELS or fmt["bits"] != 24
                or fmt["block_align"] != FRAME or fmt["rate"] != RATE):
            raise CaptureError(f"{path}: {fmt['channels']} channels, {fmt['bits']}-bit, {fmt['rate']} Hz;"
                               " expected the DJM-T1's 6 channels, 24-bit, 48 kHz")
        if size == 0 or size > len(b) - off:     # a header arecord never finished
            size = len(b) - off
        data = b[off:off + size]
    else:
        info["container"] = "raw"
        data = b
    data = data[:len(data) - len(data) % FRAME]
    info["frames"] = len(data) // FRAME
    info["seconds"] = round(info["frames"] / RATE, 3)
    return data, info


def channel(data, c):
    """Channel c (0-5) as an array of signed 24-bit values."""
    lo, mid, hi = data[3 * c::FRAME], data[3 * c + 1::FRAME], data[3 * c + 2::FRAME]
    buf = bytearray(4 * len(hi))
    buf[0::4], buf[1::4], buf[2::4], buf[3::4] = lo, mid, hi, hi.translate(_SIGN)
    a = array.array("i")
    a.frombytes(bytes(buf))
    if sys.byteorder != "little":
        a.byteswap()
    return a, hi.translate(_SIGN)


# --- measuring ----------------------------------------------------------------

def zero_runs(buf, unit, min_units=1):
    """Runs of whole all-zero units (frames of 18 bytes, samples of 4) in buf:
    [(first unit, units)]. A run of zero bytes is found in C by the regex
    engine, then trimmed to the units it fully covers."""
    runs = []
    for m in re.finditer(b"\x00{%d,}" % (unit * min_units), buf):
        a, e = -(-m.start() // unit), m.end() // unit
        if e - a >= min_units:
            runs.append((a, e - a))
    return runs


def channel_stats(data, c, skip, mutes=()):
    """Measurements of channel c, ignoring the first `skip` frames (the
    mixer's start-up zeros). `mutes` are the runs of all-zero frames, as
    (first frame, frames): zeros inside them are the mute's, not the channel's."""
    full, sign = channel(data, c)
    a = full[skip:]
    n = len(a)
    if n == 0:
        return {"name": NAMES[c], "frames": 0}
    per_second, total, total_sq = [], 0, 0
    for i in range(0, n, RATE):
        w = a[i:i + RATE]
        s, ss = sum(w), sum(map(operator.mul, w, w))
        total += s
        total_sq += ss
        m = s / len(w)
        per_second.append(round(dbfs(math.sqrt(max(ss / len(w) - m * m, 0.0))), 1))
    mean = total / n
    rms = math.sqrt(max(total_sq / n - mean * mean, 0.0))
    peak = max(max(a), -min(a))
    runs = zero_runs(a.tobytes(), 4, 2)
    own = [n - sum(max(0, min(skip + r + n, ms + mn) - max(skip + r, ms)) for ms, mn in mutes) for r, n in runs]
    zeros = a.count(0)
    rising = sign[skip:].count(b"\xff\x00")          # negative -> non-negative
    return {
        "name": NAMES[c],
        "rms_dbfs": round(dbfs(rms), 1),
        "peak_dbfs": round(dbfs(peak), 1),
        "dc_lsb": round(mean, 1),
        "dc_dbfs": round(dbfs(abs(mean)), 1),
        "zero_samples": zeros,
        "zero_fraction": round(zeros / n, 6),
        "longest_zero_ms": round(max([r[1] for r in runs] or [1 if zeros else 0]) * 1000 / RATE, 3),
        "longest_own_zero_ms": round(max(own + [1 if zeros and not runs else 0]) * 1000 / RATE, 3),
        "clipped": a.count(int(FULL_SCALE) - 1) + a.count(-int(FULL_SCALE)),
        "freq_hz": round(rising * RATE / n, 1),
        "rms_per_second": per_second,
    }


def frame_zero_report(data, frames):
    """All-zero frames: the start-up run (normal) and any later ones."""
    runs = zero_runs(data, FRAME, 1)
    startup = runs[0][1] if runs and runs[0][0] == 0 else 0
    later = [r for r in runs if r[0] != 0]
    return {
        "startup_ms": round(startup * 1000 / RATE, 3),
        "runs": [{"start_s": round(a / RATE, 4), "ms": round(n * 1000 / RATE, 3)} for a, n in later],
        "total_ms": round(sum(n for _, n in later) * 1000 / RATE, 3),
        "longest_ms": round(max([n for _, n in later] or [0]) * 1000 / RATE, 3),
        "startup_frames": startup,
        "frames": frames,
        "mutes": later,
    }


# --- timecode -----------------------------------------------------------------

def find_file(candidates):
    for p in candidates:
        if p and os.path.exists(p):
            return os.path.abspath(p)
    return None


def find_xwax(explicit=None):
    roots = [os.path.join(HERE, *([".."] * k)) for k in range(2, 6)]
    cands = [explicit, os.environ.get("XWAX_DIR")]
    if os.environ.get("MIXXX_DIR"):
        cands.append(os.path.join(os.environ["MIXXX_DIR"], "lib", "xwax"))
    cands += [os.path.join(r, "mixxx", "lib", "xwax") for r in roots]
    for d in cands:
        if d and os.path.exists(os.path.join(d, "timecoder.c")):
            return os.path.abspath(d)
    return None


def build_tcline(xwax, out_dir):
    """Compile tcline.c against xwax into out_dir; the binary's path, or None."""
    src = find_file([os.path.join(HERE, "..", "..", "tools", "dvs-check", "tcline.c"),
                     os.path.join(HERE, "..", "..", "external", "djm-t1-linux", "tools", "dvs-check",
                                  "tcline.c")])
    cc = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not (src and xwax and cc):
        return None
    out = os.path.join(out_dir, "tcline")
    cmd = [cc, "-O2", "-w", "-I", xwax, "-o", out, src] + \
          [os.path.join(xwax, s + ".c") for s in XWAX_SOURCES] + ["-lm"]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    if r.returncode != 0:
        sys.stderr.write("tcline did not build:\n" + r.stdout)
        return None
    return out


def run_tcline(tcline, path, pair, definition):
    """tcline -m's 10 ms blocks: [(t, dB, pitch, position)], resolution."""
    r = subprocess.run([tcline, "-m", path, str(pair), definition], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True)
    if r.returncode != 0:
        raise CaptureError(f"tcline failed on pair {pair}: {r.stderr.strip()}")
    rows, resolution = [], 1000
    for line in r.stdout.splitlines():
        if line.startswith("#"):
            m = re.search(r"resolution (\d+)", line)
            resolution = int(m.group(1)) if m else resolution
            continue
        t, db, p, pos = line.split()
        rows.append((float(t), float(db), float(p), int(pos)))
    return rows, resolution


def summarize_timecode(rows, resolution):
    """Decode quality from tcline's blocks: when it locked, how much of the
    rest gave a position, the pitch, and jumps in the position."""
    s = {"blocks": len(rows), "decoded": False}
    first = next((i for i, r in enumerate(rows) if r[3] != -1), None)
    if first is None:
        pitches = [r[2] for r in rows[len(rows) // 10:]]
        s["pitch_without_position"] = round(sum(pitches) / len(pitches), 5) if pitches else 0.0
        return s
    after = rows[first:]
    valid = [r for r in after if r[3] != -1]
    gaps, run = [], 0
    for r in after:
        if r[3] == -1:
            run += 1
        elif run:
            gaps.append(run)
            run = 0
    if run:
        gaps.append(run)
    jumps = 0
    for a, b in zip(after, after[1:]):
        if a[3] != -1 and b[3] != -1:
            expected = b[2] * resolution * (b[0] - a[0])
            if abs((b[3] - a[3]) - expected) > max(3.0, 0.3 * abs(expected)):
                jumps += 1
    p = [r[2] for r in valid]
    mean = sum(p) / len(p)
    dbs = sorted(r[1] for r in valid)
    s.update({
        "decoded": True,
        "lock_s": rows[first][0],
        "valid_fraction": round(len(valid) / len(after), 4),
        "dropouts": len(gaps),
        "longest_dropout_ms": max(gaps or [0]) * 10,
        "pitch_mean": round(mean, 5),
        "pitch_std": round(math.sqrt(sum((x - mean) ** 2 for x in p) / len(p)), 5),
        "pitch_min": round(min(p), 5),
        "pitch_max": round(max(p), 5),
        "position_first": valid[0][3],
        "position_last": valid[-1][3],
        "position_jumps": jumps,
        "level_db": dbs[len(dbs) // 2],
    })
    return s


# --- judging ------------------------------------------------------------------

class Checks:
    ORDER = {"pass": 0, "skip": 0, "info": 0, "warn": 1, "fail": 2}

    def __init__(self):
        self.items = []

    def add(self, name, status, detail, value=None, limit=None):
        self.items.append({"name": name, "status": status, "detail": detail,
                           "value": value, "limit": limit})

    def limit(self, name, ok, detail, value, limit, bad="fail"):
        self.add(name, "pass" if ok else bad, detail, value, limit)

    def verdict(self):
        worst = max([self.ORDER[c["status"]] for c in self.items] or [0])
        return ["pass", "warn", "fail"][worst]


def deck_plan(args, sidecar, stats):
    """Which decks to judge as playing timecode, and with what."""
    plan = {}
    side = (sidecar or {}).get("decks") or {}
    for deck, (l, r) in DECK_PAIRS.items():
        d = dict(side.get(str(deck)) or {})
        source = "sidecar" if str(deck) in side else None
        if args.decks is not None:
            d["playing"] = deck in args.decks
            source = "command line"
        if "playing" not in d:
            sl, sr = stats[l], stats[r]
            tone = all(s["rms_dbfs"] > -40 and 500 < s["freq_hz"] < 2000 for s in (sl, sr))
            d["playing"] = tone
            source = "detected"
        if args.timecode:
            d["timecode"] = args.timecode
        d.setdefault("timecode", "serato_2a")
        if args.any_pitch or source == "detected":
            d["expected_pitch"] = None
        elif args.expect_pitch is not None:
            d["expected_pitch"] = args.expect_pitch
        d.setdefault("expected_pitch", None)
        d["source"] = source
        plan[deck] = d
    return plan


def judge(result, th, baseline):
    ck = Checks()
    cap, z = result["capture"], result["zero_frames"]
    t_cap, t_ch, t_tc, t_idle = th["capture"], th["channel"], th["timecode"], th["idle"]

    ck.limit("capture length", cap["seconds"] >= t_cap["min_seconds"],
             f"{cap['seconds']} s recorded", cap["seconds"], t_cap["min_seconds"])
    ck.limit("start-up zeros", z["startup_ms"] <= t_cap["startup_zero_ms_max"],
             f"{z['startup_ms']} ms of all-zero frames at the start (the mixer's usual is 10 ms)",
             z["startup_ms"], t_cap["startup_zero_ms_max"], bad="warn")
    drops = [r for r in z["runs"] if r["ms"] >= th["dropout"]["min_ms"]]
    short = [r for r in z["runs"] if r["ms"] < th["dropout"]["min_ms"]]
    where = ", ".join(f"{r['ms']:g} ms at {r['start_s']:g} s" for r in drops[:4])
    ck.limit("all-zero dropout", not drops,
             "no mid-stream all-zero audio" if not drops else
             f"{len(drops)} run(s) of every channel exactly zero ({where}): the mixer's mid-stream mute",
             z["total_ms"], 0)
    if short:
        ck.add("short zero runs", "warn",
               f"{len(short)} run(s) of all-zero frames shorter than {th['dropout']['min_ms']} ms", len(short), 0)

    for c, s in enumerate(result["channels"][:4]):
        nm = s["name"]
        own = s.get("longest_own_zero_ms", s["longest_zero_ms"])
        ck.limit(f"{nm} not stuck", own < t_ch["stuck_zero_ms"],
                 f"longest exact-zero run {own} ms" + (" outside the all-zero dropouts" if drops else ""),
                 own, t_ch["stuck_zero_ms"])
        ck.limit(f"{nm} DC", s["dc_dbfs"] <= t_ch["dc_dbfs_max"], f"DC {s['dc_lsb']} LSB ({s['dc_dbfs']} dBFS)",
                 s["dc_dbfs"], t_ch["dc_dbfs_max"], bad="warn")
        ck.limit(f"{nm} clipping", s["clipped"] <= t_ch["clipped_max"], f"{s['clipped']} full-scale samples",
                 s["clipped"], t_ch["clipped_max"], bad="warn")
    for s in result["channels"][4:]:
        ck.add(f"{s['name']} (REC OUT)", "info",
               "exactly zero, as the mixer sends it with the appliance's routing" if s["zero_fraction"] == 1.0
               else f"carries signal ({s['rms_dbfs']} dBFS): the routing differs from 2026-12-21", s["rms_dbfs"])

    for deck, d in result["decks"].items():
        l, r = (result["channels"][i] for i in DECK_PAIRS[int(deck)])
        tag = f"deck {deck} (USB{DECK_PAIRS[int(deck)][0] + 1}/{DECK_PAIRS[int(deck)][1] + 1})"
        if not d["playing"]:
            for s in (l, r):
                ck.limit(f"{tag} {s['name']} noise floor", t_idle["noise_min"] <= s["rms_dbfs"] <= t_idle["noise_max"],
                         f"{s['rms_dbfs']} dBFS with no record playing", s["rms_dbfs"],
                         [t_idle["noise_min"], t_idle["noise_max"]], bad="warn")
            continue
        low = min(l["rms_dbfs"], r["rms_dbfs"])
        ok = low >= t_tc["level_min"]
        ck.limit(f"{tag} timecode level", ok,
                 f"L {l['rms_dbfs']} / R {r['rms_dbfs']} dBFS" + ("" if ok else
                 ": no timecode coming in. Is the record playing? Is the mixer sending PHONO"
                 " to the computer (register 0x8002, set by djm_midi at every start)?"),
                 low, t_tc["level_min"])
        high = max(l["rms_dbfs"], r["rms_dbfs"])
        ck.limit(f"{tag} not too hot", high <= t_tc["level_max"], f"{high} dBFS", high, t_tc["level_max"], bad="warn")
        bal = round(abs(l["rms_dbfs"] - r["rms_dbfs"]), 2)
        ck.limit(f"{tag} L/R balance", bal <= t_tc["balance_db_max"], f"{bal} dB between L and R",
                 bal, t_tc["balance_db_max"], bad="warn")
        tc = d.get("decode")
        if tc is None:
            ck.add(f"{tag} decode", "skip", d.get("decode_note", "tcline not available"))
            continue
        if not tc["decoded"]:
            hint = d.get("decode_hint", "")
            ck.add(f"{tag} decode", "fail",
                   f"{d['timecode']}: no position decoded (pitch {tc.get('pitch_without_position', 0):+.3f}){hint}",
                   0.0, t_tc["valid_fraction_min"])
            continue
        ck.limit(f"{tag} decode", tc["valid_fraction"] >= t_tc["valid_fraction_min"],
                 f"{d['timecode']}: position decoded in {100 * tc['valid_fraction']:.1f}% of 10 ms blocks after lock",
                 tc["valid_fraction"], t_tc["valid_fraction_min"])
        ck.limit(f"{tag} lock time", tc["lock_s"] <= t_tc["lock_s_max"], f"locked {tc['lock_s']} s in",
                 tc["lock_s"], t_tc["lock_s_max"], bad="warn")
        ck.limit(f"{tag} dropouts", tc["longest_dropout_ms"] <= t_tc["dropout_ms_max"],
                 f"{tc['dropouts']} loss(es) of position after lock, longest {tc['longest_dropout_ms']} ms",
                 tc["longest_dropout_ms"], t_tc["dropout_ms_max"])
        ck.limit(f"{tag} position jumps", tc["position_jumps"] <= t_tc["jumps_max"],
                 f"{tc['position_jumps']} jump(s) in the position", tc["position_jumps"], t_tc["jumps_max"], bad="warn")
        ck.limit(f"{tag} direction", tc["pitch_mean"] > 0, f"pitch {tc['pitch_mean']:+.4f}"
                 + ("" if tc["pitch_mean"] > 0 else ": playing backwards, or L and R swapped"), tc["pitch_mean"], 0)
        ck.limit(f"{tag} pitch steadiness", tc["pitch_std"] <= t_tc["pitch_std_max"],
                 f"pitch {tc['pitch_mean']:.4f} +/- {tc['pitch_std']:.4f} ({tc['pitch_min']:.4f}..{tc['pitch_max']:.4f})",
                 tc["pitch_std"], t_tc["pitch_std_max"], bad="warn")
        want = d.get("expected_pitch")
        if want:
            off = round(abs(tc["pitch_mean"] - want), 5)
            ck.add(f"{tag} pitch", "pass" if off <= t_tc["pitch_tolerance"] else
                   ("warn" if off <= t_tc["pitch_fail"] else "fail"),
                   f"{tc['pitch_mean']:.4f} against the {want:g} expected (off by {100 * off:.2f}%)",
                   off, [t_tc["pitch_tolerance"], t_tc["pitch_fail"]])
    if baseline:
        compare(ck, result, baseline, th["baseline"])
    return ck


def compare(ck, result, base, tb):
    """Checks against the verdict of an earlier, good capture."""
    name = os.path.basename(base.get("capture", {}).get("path", "baseline"))
    bz = base.get("zero_frames", {})
    if "startup_ms" in bz:
        d = round(result["zero_frames"]["startup_ms"] - bz["startup_ms"], 3)
        ck.limit("vs baseline: start-up zeros", abs(d) <= tb["startup_zero_ms"],
                 f"{result['zero_frames']['startup_ms']} ms, was {bz['startup_ms']} ms in {name}", d,
                 tb["startup_zero_ms"], bad="warn")
    for deck, d in result["decks"].items():
        bd = base.get("decks", {}).get(deck)
        if not bd:
            continue
        pair = DECK_PAIRS[int(deck)]
        for i in pair:
            now, was = result["channels"][i], base["channels"][i]
            kind = "timecode level" if d["playing"] and bd.get("playing") else \
                "noise floor" if not d["playing"] and not bd.get("playing") else None
            if kind is None:
                ck.add(f"vs baseline: {now['name']}", "info",
                       f"deck {deck} {'plays' if d['playing'] else 'does not play'} here but "
                       f"{'did' if bd.get('playing') else 'did not'} in {name}: not compared")
                continue
            tol = tb["level_db"] if kind == "timecode level" else tb["noise_db"]
            delta = round(now["rms_dbfs"] - was["rms_dbfs"], 2)
            ck.limit(f"vs baseline: {now['name']} {kind}", abs(delta) <= tol,
                     f"{now['rms_dbfs']} dBFS, was {was['rms_dbfs']} ({delta:+.1f} dB)", delta, tol, bad="warn")
        tc, btc = d.get("decode"), bd.get("decode")
        if tc and btc and tc.get("decoded") and btc.get("decoded"):
            drop = round(btc["valid_fraction"] - tc["valid_fraction"], 4)
            ck.limit(f"vs baseline: deck {deck} decode", drop <= tb["valid_fraction_drop"],
                     f"{100 * tc['valid_fraction']:.1f}% of blocks, was {100 * btc['valid_fraction']:.1f}%",
                     drop, tb["valid_fraction_drop"])
            ratio = round(tc["pitch_std"] / max(btc["pitch_std"], 1e-5), 2)
            ck.limit(f"vs baseline: deck {deck} pitch steadiness", ratio <= tb["pitch_std_ratio"],
                     f"+/- {tc['pitch_std']:.4f}, was +/- {btc['pitch_std']:.4f}", ratio, tb["pitch_std_ratio"],
                     bad="warn")
            dl = round(tc["lock_s"] - btc["lock_s"], 2)
            ck.limit(f"vs baseline: deck {deck} lock time", dl <= tb["lock_s"],
                     f"{tc['lock_s']} s, was {btc['lock_s']} s", dl, tb["lock_s"], bad="warn")


# --- the whole thing ----------------------------------------------------------

def analyze(path, args, thresholds, sidecar=None, baseline=None, tcline=None):
    data, cap = read_capture(path)
    z = frame_zero_report(data, cap["frames"])
    skip = z["startup_frames"]
    mutes = z.pop("mutes")           # [(first frame, frames)]: for channel_stats, not the verdict
    stats = [channel_stats(data, c, skip, mutes) for c in range(CHANNELS)]
    plan = deck_plan(args, sidecar, stats)
    for deck, d in plan.items():
        if not d["playing"]:
            continue
        if min(stats[i]["rms_dbfs"] for i in DECK_PAIRS[deck]) < thresholds["timecode"]["level_min"]:
            d["decode_note"] = "no signal to decode"
            continue
        if not tcline:
            d["decode_note"] = "tcline not available (no Mixxx checkout for xwax, and none given)"
            continue
        rows, res = run_tcline(tcline, path, deck - 1, d["timecode"])
        d["decode"] = summarize_timecode(rows, res)
        sib = SIBLING.get(d["timecode"])
        if not d["decode"]["decoded"]:
            if d["decode"].get("pitch_without_position", 0) < -0.5:
                d["decode_hint"] = ("; the pitch reads backwards: left and right swapped (crossed RCA plugs?),"
                                    " or the record turning the wrong way")
            elif sib and summarize_timecode(*run_tcline(tcline, path, deck - 1, sib))["decoded"]:
                d["decode_hint"] = f"; it decodes as {sib}: the other side of the record, or Mixxx set for the wrong one"
    result = {
        "tool": "dvs_analyze",
        "format": 1,
        "capture": cap,
        "sidecar": sidecar,
        "zero_frames": {k: v for k, v in z.items() if k not in ("startup_frames", "frames")},
        "channels": stats,
        "decks": {str(k): v for k, v in plan.items()},
        "thresholds": thresholds,
        "baseline": (baseline or {}).get("capture", {}).get("path") if baseline else None,
    }
    ck = judge(result, thresholds, baseline)
    result["checks"] = ck.items
    result["verdict"] = ck.verdict()
    bad = [c for c in ck.items if c["status"] in ("fail", "warn")]
    result["summary"] = (f"{result['verdict'].upper()}: " +
                         ("; ".join(f"{c['name']}: {c['detail']}" for c in bad[:3]) if bad
                          else f"{len([c for c in ck.items if c['status'] == 'pass'])} checks passed"))
    return result


def report(result, out=None):
    cap, z = result["capture"], result["zero_frames"]
    w = (out or sys.stdout).write
    w(f"{os.path.basename(cap['path'])}: {cap['seconds']} s, {cap['container']}, 6 ch S24_3LE 48 kHz\n")
    sc = result.get("sidecar") or {}
    v = sc.get("versions") or {}
    facts = [f"recorded {sc['recorded']}" if sc.get("recorded") else "",
             f"on {sc['host']}" if sc.get("host") else "",
             f"driver {v['djmt1_audio_srcversion']}" if v.get("djmt1_audio_srcversion") else "",
             f"mixxx {v['mixxx-appliance']}" if v.get("mixxx-appliance") else ""]
    if any(facts):
        w("  " + " ".join(f for f in facts if f) + "\n")
    if sc.get("notes"):
        w(f"  notes: {sc['notes']}\n")
    w("\n  channel       rms dBFS  peak dBFS  DC dBFS  exact zeros   ~Hz\n")
    for s in result["channels"]:
        w(f"  {s['name']:12s} {s['rms_dbfs']:8.1f} {s['peak_dbfs']:10.1f} {s['dc_dbfs']:8.1f}"
          f" {100 * s['zero_fraction']:10.3f}% {s['freq_hz']:7.0f}\n")
    w(f"\n  all-zero frames: {z['startup_ms']:g} ms at the start;"
      + (f" {len(z['runs'])} run(s) later, {z['total_ms']:g} ms in all, longest {z['longest_ms']:g} ms\n"
         if z["runs"] else " none later\n"))
    for deck, d in result["decks"].items():
        pair = "/".join(str(i + 1) for i in DECK_PAIRS[int(deck)])
        if not d["playing"]:
            w(f"  deck {deck} (USB{pair}): not playing ({d['source']})\n")
            continue
        tc = d.get("decode")
        if not tc:
            w(f"  deck {deck} (USB{pair}) {d['timecode']}: not decoded: {d.get('decode_note', '')}\n")
        elif not tc["decoded"]:
            w(f"  deck {deck} (USB{pair}) {d['timecode']}: no position decoded{d.get('decode_hint', '')}\n")
        else:
            w(f"  deck {deck} (USB{pair}) {d['timecode']}: locked at {tc['lock_s']} s, valid"
              f" {100 * tc['valid_fraction']:.1f}%, pitch {tc['pitch_mean']:.4f} +/- {tc['pitch_std']:.4f},"
              f" {tc['position_jumps']} jump(s), {tc['dropouts']} dropout(s) ({d['source']})\n")
    w("\n")
    for c in result["checks"]:
        if c["status"] != "pass" or os.environ.get("DVS_ANALYZE_VERBOSE"):
            w(f"  {c['status'].upper():5s} {c['name']}: {c['detail']}\n")
    n = {k: len([c for c in result["checks"] if c["status"] == k]) for k in ("pass", "warn", "fail")}
    w(f"  {n['pass']} passed, {n['warn']} warning(s), {n['fail']} failed\n")
    w(f"verdict: {result['summary']}\n")


def load_json(path, what):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise CaptureError(f"cannot read the {what} {path}: {e}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 epilog=__doc__.split("\n\n", 1)[1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture")
    ap.add_argument("--sidecar", help="default: the capture's name with .json, if there is one")
    ap.add_argument("--baseline", help="verdict of an earlier good capture to compare with")
    ap.add_argument("--thresholds", default=os.path.join(HERE, "thresholds.json"))
    ap.add_argument("--json", help="where to write the verdict (default: CAPTURE.verdict.json; - for stdout)")
    ap.add_argument("--no-json", action="store_true", help="write no verdict file")
    ap.add_argument("--decks", help="decks playing timecode: 1,2 | 1 | 2 | none (default: sidecar, else detect)")
    ap.add_argument("--timecode", help="xwax timecode for every playing deck (default: sidecar, else serato_2a)")
    ap.add_argument("--expect-pitch", type=float, help="pitch the records played at (1.0 = 0%%)")
    ap.add_argument("--any-pitch", action="store_true", help="do not check the pitch's value")
    ap.add_argument("--tcline", default=os.environ.get("TCLINE"), help="a built tcline")
    ap.add_argument("--xwax", help="Mixxx's lib/xwax, to build tcline from")
    ap.add_argument("--strict", action="store_true", help="fail on warnings too")
    ap.add_argument("-q", "--quiet", action="store_true", help="print only the verdict line")
    args = ap.parse_args(argv)
    if args.decks is not None:
        args.decks = set() if args.decks == "none" else {int(x) for x in args.decks.split(",")}

    tmp = tempfile.mkdtemp(prefix="dvs-analyze-")
    try:
        thresholds = load_json(args.thresholds, "thresholds")
        base = os.path.splitext(args.capture)[0]
        side_path = args.sidecar or (base + ".json" if os.path.exists(base + ".json") else None)
        sidecar = load_json(side_path, "sidecar") if side_path else None
        baseline = load_json(args.baseline, "baseline") if args.baseline else None
        tcline = args.tcline or shutil.which("tcline") or build_tcline(find_xwax(args.xwax), tmp)
        result = analyze(args.capture, args, thresholds, sidecar, baseline, tcline)
    except (CaptureError, OSError) as e:
        print(f"dvs_analyze: {e}", file=sys.stderr)
        return 2
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if args.quiet:
        print(f"verdict: {result['summary']}")
    else:
        report(result)
    if not args.no_json:
        text = json.dumps(result, indent=1, sort_keys=False) + "\n"
        if args.json == "-":
            sys.stdout.write(text)
        else:
            out = args.json or base + ".verdict.json"
            with open(out, "w") as f:
                f.write(text)
            if not args.quiet:
                print(f"verdict written to {out}")
    if result["verdict"] == "fail" or (args.strict and result["verdict"] == "warn"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
