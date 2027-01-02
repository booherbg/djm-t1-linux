// Presses the same buttons in two mapping scripts and compares all that they ask of Mixxx and send
// to the mixer: every call, also those that only read, and their order.
//
//   node tools/compare_harness.js before.js after.js mapping.midi.xml [--no-take] [--seed N]
//
// For the sampler buttons that take from the record (banks.py, `take`). Switched off they are to do
// what they did without that: BEFORE is a script that does not have it, AFTER one that does. Mixxx
// has the switch, [Wax],take, and it is off; with --no-take it is a Mixxx that does not have it.
//
// A lot is drawn for what is pressed, turned and let go of, by any message that the mapping binds, and
// for what changes in Mixxx meanwhile; the same lot each time, unless --seed says otherwise. Prints
// how much it has compared, and exits non-zero at the first difference.

"use strict";
const fs = require("fs");

const [beforePath, afterPath, xmlPath] = process.argv.slice(2);
const noTake = process.argv.includes("--no-take");
const seedAt = process.argv.indexOf("--seed");
let state = seedAt > 0 ? Number(process.argv[seedAt + 1]) : 20261231;
const STEPS = 30000;

// The controls that only AFTER knows, and a Mixxx whose buttons can take.
const NEW = /,(take|listen|wax_listen|wax_pad(_\w+)?|wax_mixer_\w+)\b/;

function random() {     // mulberry32
    state = (state + 0x6D2B79F5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
}
const pick = (list) => list[Math.floor(random() * list.length)];

let now = 0;    // the clock of both of them

// A mapping script with a Mixxx of its own.
function world(path) {
    const values = {};
    const connections = [];
    let calls = [];
    let timers = [];
    let nextTimer = 1;
    const key = (g, k) => g + "," + k;
    const missing = (g, k) => noTake && NEW.test(key(g, k));
    const get = (g, k) => (missing(g, k) ? 0 : values[key(g, k)] || 0);
    const change = (g, k, v) => {
        if (missing(g, k) || get(g, k) === v) {
            return;
        }
        values[key(g, k)] = v;
        connections.filter((c) => c.g === g && c.k === k).forEach((c) => c.fn(v, g, k));
    };
    const engine = {
        getValue(g, k) { calls.push("get " + key(g, k)); return get(g, k); },
        setValue(g, k, v) { calls.push("set " + key(g, k) + " " + v); change(g, k, v); },
        // A gain: silent at 0, as it is in the middle, 4 at the end.
        getParameter(g, k) {
            calls.push("get as parameter " + key(g, k));
            const v = get(g, k);
            return v <= 1 ? v / 2 : 0.5 + (v - 1) / 6;
        },
        setParameter(g, k, p) {
            calls.push("set as parameter " + key(g, k) + " " + p);
            change(g, k, p <= 0.5 ? 2 * p : 1 + 6 * (p - 0.5));
        },
        makeConnection(g, k, fn) {
            calls.push("connect " + key(g, k));
            if (missing(g, k)) {
                return undefined;
            }
            connections.push({ g, k, fn });
            return { disconnect() {}, trigger() {} };
        },
        softTakeover(g, k, on) { calls.push("soft takeover " + key(g, k) + " " + on); },
        trigger(g, k) { calls.push("trigger " + key(g, k)); },
        beginTimer(ms, fn, oneShot) {
            const id = nextTimer++;
            calls.push("timer " + id + " " + ms + " " + !!oneShot);
            timers.push({ id, fn, oneShot });
            return id;
        },
        stopTimer(id) {
            calls.push("no timer " + id);
            timers = timers.filter((tm) => tm.id !== id);
        },
    };
    const midi = { sendShortMsg(...bytes) { calls.push("light " + bytes.join(" ")); } };
    const warnings = { log() {}, warn(text) { calls.push("warning " + text); } };
    const script = new Function("engine", "midi", "console", "Date",
        fs.readFileSync(path, "utf8") + "\nreturn DJMT1;")(engine, midi, warnings, { now: () => now });
    return {
        script,
        change,
        tick() {
            timers.slice().forEach((tm) => {
                if (timers.includes(tm)) {
                    if (tm.oneShot) {
                        timers = timers.filter((x) => x !== tm);
                    }
                    tm.fn();
                }
            });
        },
        // What it has called since this was asked last.
        said() {
            const all = calls;
            calls = [];
            return all;
        },
    };
}

const before = world(beforePath);
const after = world(afterPath);
let compared = 0;
const seen = {};

function differ(what, one, other) {
    let at = 0;
    while (at < one.length && one[at] === other[at]) {
        at++;
    }
    const around = (calls) => calls.slice(Math.max(0, at - 3), at + 4).map((c) => "    " + c).join("\n");
    console.log("FAIL " + what + ": from call " + (at + 1) + " on\n  before:\n" + around(one) + "\n  after:\n" + around(other));
    process.exit(1);
}

// The same happens to both, and they call the same. Only what AFTER tells or asks the new controls of
// a Mixxx that has them does not count: BEFORE cannot do that.
function both(what, fn) {
    fn(before);
    fn(after);
    const one = before.said();
    const other = after.said().filter((c) => noTake || !NEW.test(c));
    if (one.length !== other.length || one.some((c, i) => c !== other[i])) {
        differ(what, one, other);
    }
    compared += one.length;
    one.filter((c) => c.startsWith("set ")).forEach((c) => { seen[c.split(",")[1].split(" ")[0]] = true; });
}

// As it starts AFTER asks for the switch as well, and follows it if there is one. And it says that it
// does not know where the mixer's faders are, and that nobody holds a headphone CUE. That is all.
before.script.init("compare", false);
after.script.init("compare", false);
{
    const one = before.said();
    const other = after.said();
    const more = [];
    let at = 0;
    for (const c of other) {
        if (c === one[at]) {
            at++;
        } else {
            more.push(c);
        }
    }
    if (at < one.length) {
        differ("the start", one, other);
    }
    const expected = noTake ? ["connect [Wax],take", "connect [Wax],filter_loop"]
        : ["connect [Wax],take", "connect [Wax],throw", "connect [Wax],enabled"]
            .concat([1, 2, 3, 4, 5, 6, 7, 8].map((n) => "connect [Sampler" + n + "],wax_pad_lamp"))
            .concat([1, 2].map((n) => "set [Channel" + n + "],wax_mixer_fader -1"))
            .concat([1, 2].map((n) => "set [Channel" + n + "],wax_listen 0"))
            .concat("get [Wax],take", "connect [Wax],filter_loop");
    if (more.slice().sort().join() !== expected.slice().sort().join()) {
        console.log("FAIL the start: it should ask for\n    " + expected.join("\n    ") + "\n  more than before, and does so for\n    " + more.join("\n    "));
        process.exit(1);
    }
    compared += one.length;
}

// Every message that the mapping binds to a function of the script.
const bound = fs.readFileSync(xmlPath, "utf8").split("<control>").slice(1).map((c) => {
    const is = (tag) => (new RegExp("<" + tag + ">(.*?)</" + tag + ">").exec(c) || [])[1];
    return { group: is("group"), name: (is("key") || "").replace(/^DJMT1\./, ""), key: is("key"), status: Number(is("status")), number: Number(is("midino")) };
}).filter((b) => /^DJMT1\./.test(b.key));
const known = bound.filter((b) => before.script[b.name]);
const others = [...new Set(bound.filter((b) => !before.script[b.name]).map((b) => b.name))];
const pads = known.filter((b) => /^(hotcue|sampler|bank|mixer|auto_loop|loop|cue|tap|phones)/.test(b.name));

// What changes in Mixxx by itself, or on the screen.
const changes = [
    ["[TerminalWide],pad_mode", [0, 0, 0, 0, 1, 2]], ["[TerminalWide],hotcue_bank_1", [0, 1]], ["[TerminalWide],hotcue_bank_2", [0, 1]],
    ["[Wax],throw", [0, 1, 1]], ["[Wax],enabled", [0, 1, 1]],
];
for (const deck of ["[Channel1]", "[Channel2]"]) {
    for (const k of ["track_loaded", "passthrough", "wax_can_loop", "wax_can_count", "wax_can_slice", "wax_can_cue", "wax_can_throw", "cue_indicator", "loop_enabled"]) {
        changes.push([deck + "," + k, [0, 1, 1]]);
    }
    changes.push([deck + ",wax_throwing", [0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8]], [deck + ",wax_loop_state", [0, 1, 2, 5]],
        [deck + ",wax_count", [1, 2, 3, 4]], [deck + ",wax_slice", [0, 1, 2, 3, 4]]);
    for (let n = 1; n <= 8; n++) {
        changes.push([deck + ",hotcue_" + n + "_status", [0, 1]]);
    }
    for (let n = 1; n <= 4; n++) {
        changes.push([deck + ",wax_cue_" + n + "_lamp", [0, 1]]);
    }
}
for (let n = 1; n <= 8; n++) {
    changes.push(["[Sampler" + n + "],track_loaded", [0, 1]], ["[Sampler" + n + "],play", [0, 1]], ["[Sampler" + n + "],wax_loop", [0, 4, 16]],
        ["[Sampler" + n + "],pregain", [0, 0.01, 0.7, 1, 4]], ["[Sampler" + n + "],wax_pad_lamp", [0, 1]], ["[Sampler" + n + "],wax_pad_state", [0, 1, 2, 4]]);
}

const presses = {};
for (let step = 1; step <= STEPS; step++) {
    const lot = random();
    now += Math.floor(random() * 400);
    if (lot < 0.7) {
        const b = pick(random() < 0.7 ? pads : known);
        const value = (b.status & 0xF0) === 0xB0 ? pick([0, 1, 2, 64, 126, 127, Math.floor(random() * 128)])
            : (b.status & 0xF0) === 0x80 ? pick([0, 64]) : pick([0, 127, 127]);
        presses[b.name] = true;
        both("step " + step + ", " + b.name + "(" + [0, b.number, value, "0x" + b.status.toString(16), b.group].join(", ") + ")",
            (w) => w.script[b.name](0, b.number, value, b.status, b.group));
    } else if (lot < 0.96) {
        const [what, values] = pick(changes);
        const value = pick(values);
        const [g, k] = what.split(",");
        both("step " + step + ", " + what + " becomes " + value, (w) => w.change(g, k, value));
    } else {
        both("step " + step + ", the timers", (w) => w.tick());
    }
}
both("the end", (w) => w.script.shutdown());

// Whether there has been enough to compare.
const wanted = ["LoadSelectedTrack", "cue_gotoandplay", "cue_gotoandstop", "play", "playposition", "eject", "wax_throw", "wax_throw_level",
    "wax_beats_half", "repeat", "wax_slice_1", "wax_cue_1", "wax_cue_shift_1", "wax_count_set", "hotcue_1_activate", "hotcue_1_cueloop", "beatlooproll_0.25_activate"];
const never = wanted.filter((k) => !seen[k]);
if (never.length) {
    console.log("FAIL never written, so not compared: " + never.join(", "));
    process.exit(1);
}
console.log("ok   " + STEPS + " steps with " + Object.keys(presses).length + " functions, " + compared + " calls: the same"
    + (noTake ? " (a Mixxx without [Wax],take)" : " ([Wax],take is 0)")
    + (others.length ? "; not in the one before: " + others.join(", ") : ""));
