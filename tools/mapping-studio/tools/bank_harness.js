// Runs a generated mapping script's hot cue banks against a mock of Mixxx's
// engine and checks that the bank is published to, and follows, the skin's
// bank control (banks.py, `bank_control`).
//
//   node tools/bank_harness.js path/to/Mapping-scripts.js [--no-skin | --late-skin | --no-take]
//       [--keep-going]
//
// The mock keeps control values, fires connections when a value changes, runs
// repeating timers one round per tick(), and records every write and every
// MIDI message. With --no-skin the [TerminalWide] controls never exist, as
// under a skin that does not declare them: getValue reads 0 and
// makeConnection returns undefined, as Mixxx does. With --late-skin they
// appear only after the mapping has started, as in a QOpenGL build of Mixxx,
// where the skin loads once the window is on screen. With --no-take it is a Mixxx whose sampler
// buttons do not take from the record: [Wax],take and what goes with it do not exist.
//
// Prints one line per check and exits non-zero on the first failure, or with --keep-going at the
// end.

"use strict";
const fs = require("fs");

const path = process.argv[2];
const noSkin = process.argv.includes("--no-skin");
const lateSkin = process.argv.includes("--late-skin");
const noTake = process.argv.includes("--no-take");
const SKIN = "[TerminalWide]";
let skinLoaded = !noSkin && !lateSkin;

const values = {};
const writes = [];
const connections = [];
const leds = {};

const key = (g, k) => g + "," + k;
const TAKE = /^(take|listen|wax_pad(_\w+)?|wax_parts_of|wax_can_take|wax_listen|wax_mixer_\w+|beats_downbeat_here|beat_count)$/;
// Mixxx starts with four samplers. The others are there once it has read the skin that asks for them.
const LATE = /^\[Sampler[5-8]\]$/;
const missing = (g, k) => (!skinLoaded && g === SKIN) || (lateSkin && !skinLoaded && LATE.test(g)) || (noTake && TAKE.test(k));
// To read such a control or to connect to it is a line in Mixxx's log, each time. To write it is
// not, but nobody hears it.
const complaints = [];
const unheard = [];
let timers = [];
let nextTimer = 1;
function tick() {
    timers.slice().forEach((tm) => {
        tm.fn();
        if (tm.oneShot) {
            timers = timers.filter((x) => x !== tm);
        }
    });
}
const engine = {
    getValue(g, k) {
        if (missing(g, k)) {
            complaints.push(key(g, k));
            return 0;
        }
        return values[key(g, k)] || 0;
    },
    setValue(g, k, v) {
        writes.push([g, k, v]);
        if (missing(g, k)) {
            unheard.push(key(g, k));
            return;
        }
        const changed = (values[key(g, k)] || 0) !== v;
        values[key(g, k)] = v;
        if (changed) {
            connections.filter((c) => c.g === g && c.k === k)
                .forEach((c) => c.fn(v, g, k));
        }
    },
    // A gain: silent at 0, as it is in the middle, 4 at the end.
    getParameter(g, k) {
        const v = engine.getValue(g, k);
        return v <= 1 ? v / 2 : 0.5 + (v - 1) / 6;
    },
    setParameter(g, k, p) { engine.setValue(g, k, p <= 0.5 ? 2 * p : 1 + 6 * (p - 0.5)); },
    makeConnection(g, k, fn) {
        if (missing(g, k)) {
            complaints.push(key(g, k));
            return undefined;
        }
        connections.push({ g, k, fn });
        return { disconnect() {} };
    },
    beginTimer(ms, fn, oneShot) {
        const id = nextTimer++;
        timers.push({ id, fn, oneShot: !!oneShot });
        return id;
    },
    stopTimer(id) { timers = timers.filter((tm) => tm.id !== id); },
    trigger() {},
    connectControl() {},
};
const midi = {
    sendShortMsg(status, note, value) { leds[note] = value; },
    sendSysexMsg() {},
};
const console_ = { log() {}, warn() {} };

// Every message comes so much later than the one before, ms: as fast as a finger is, and no faster.
const clock = { now: 1e12, step: 70 };
const Date_ = { now: () => (clock.now += clock.step) };
const src = fs.readFileSync(path, "utf8");
const load = () => new Function("engine", "midi", "console", "Date", src + "\nreturn DJMT1;")(
    engine, midi, console_, Date_);
const DJMT1 = load();

let checks = 0;
const keepGoing = process.argv.includes("--keep-going");
function check(what, ok) {
    checks++;
    console.log((ok ? "ok   " : "FAIL ") + what);
    if (!ok) {
        process.exitCode = 1;
        if (!keepGoing) {
            process.exit(1);
        }
    }
}
function wrote(g, k) {
    return writes.filter((w) => w[0] === g && w[1] === k);
}
function lastActivated(group) {
    const w = writes.filter((x) => x[0] === group && /^hotcue_\d+_activate$/.test(x[1]));
    return w.length ? w[w.length - 1][1] : null;
}

const A = DJMT1.BANKS[0];
const B = DJMT1.BANKS[1];
check("the profile names a bank control per deck",
    A.bankControl && A.bankControl[1] === "hotcue_bank_1"
    && B.bankControl && B.bankControl[1] === "hotcue_bank_2");

DJMT1.initBanks();

if (noSkin) {
    check("no skin control: nothing written to it at init",
        writes.every((w) => w[0] !== SKIN));
    DJMT1.toggleBank(0, 127);
    check("no skin control: ACTIVE still switches the pads to 5-8",
        (DJMT1.hotcuePress(0, 0, 127), lastActivated(A.group) === "hotcue_5_activate"));
    check("no skin control: nothing written on the toggle either",
        writes.every((w) => w[0] !== SKIN));
    check("no skin control: bank light on", leds[A.bankLed] === 0x7F);
    for (let n = 0; n < 40; n++) {
        tick();
    }
    check("no skin control: the retries give up", timers.length === 0);
    check("no skin control: SAMPLER mode stays the sampler",
        DJMT1.secondMode === "sampler");
    console.log(checks + " checks passed (no skin)");
    process.exit(0);
}

if (lateSkin) {
    const waiting = DJMT1.followSamplers ? 4 : 3;     // the two banks, the pads' mode, the samplers
    check("skin not loaded yet: nothing published at init",
        writes.every((w) => w[0] !== SKIN) && timers.length === waiting);
    DJMT1.toggleBank(0, 127);
    check("skin not loaded yet: ACTIVE A still moves the pads to 5-8",
        (DJMT1.hotcuePress(0, 0, 127), lastActivated(A.group) === "hotcue_5_activate"));
    tick();
    check("a retry before the skin loads changes nothing",
        writes.every((w) => w[0] !== SKIN) && timers.length === waiting);
    values["[Sampler6],track_loaded"] = 1;      // what was in it when Mixxx was closed
    values["[Sampler7],wax_pad_lamp"] = 1;
    skinLoaded = true;
    tick();
    check("once the skin loads, the next retry publishes the bank each deck is on",
        values[key(SKIN, "hotcue_bank_1")] === 1 && wrote(SKIN, "hotcue_bank_2").length === 1
        && values[key(SKIN, "hotcue_bank_2")] === 0);
    check("... and the retries stop", timers.length === 0);
    DJMT1.toggleBank(0, 127);
    check("... and ACTIVE A publishes from then on", values[key(SKIN, "hotcue_bank_1")] === 0);
    engine.setValue(SKIN, "hotcue_bank_2", 1);
    check("... and the mapping follows the control", DJMT1.bank[1] === 1);
    engine.setValue(SKIN, "pad_mode", 2);
    check("... and the pad mode control, once the skin has it",
        DJMT1.secondMode === "looproll");
    engine.setValue(SKIN, "pad_mode", 0);
    if (DJMT1.wax) {
        const light = (pad) => leds[B.samplerPads[pad]];
        check("the samplers that Mixxx has not had before then have their lights too",
            [1, 0].every((on) => [0, 1, 2, 3].every((pad) => {
                engine.setValue(B.samplers[pad], "track_loaded", on);
                return light(pad) === (on ? 0x7F : 0);
            })));
        engine.setValue("[Wax]", "throw", 1);
        engine.setValue("[Wax]", "enabled", 1);
        engine.setValue("[Wax]", "take", 1);
        check("... and Mixxx's own, if it is the one that lights them",
            [1, 0].every((on) => [0, 1, 2, 3].every((pad) => {
                engine.setValue(B.samplers[pad], "wax_pad_lamp", on);
                return light(pad) === (on ? 0x7F : 0);
            })));
        const asked = complaints.length;
        for (let n = 0; n < 40; n++) { tick(); }
        check("... and are not looked for any more", complaints.length === asked && timers.length === 0);
    }
    console.log(checks + " checks passed (late skin)");
    process.exit(0);
}

check("init publishes bank 0 for both decks",
    wrote(SKIN, "hotcue_bank_1").length === 1 && values[key(SKIN, "hotcue_bank_1")] === 0
    && wrote(SKIN, "hotcue_bank_2").length === 1 && values[key(SKIN, "hotcue_bank_2")] === 0);

DJMT1.toggleBank(0, 127);
check("ACTIVE A publishes cues 5-8", values[key(SKIN, "hotcue_bank_1")] === 1);
check("... and leaves deck B's alone", values[key(SKIN, "hotcue_bank_2")] === 0);
DJMT1.hotcuePress(0, 0, 127);
check("... and pad 1 fires hot cue 5", lastActivated(A.group) === "hotcue_5_activate");
check("... and the bank light is on", leds[A.bankLed] === 0x7F);

const before = writes.length;
DJMT1.toggleBank(0, 0);
check("the release does nothing", writes.length === before
    && values[key(SKIN, "hotcue_bank_1")] === 1);

DJMT1.toggleBank(0, 127);
check("a second press publishes cues 1-4 again", values[key(SKIN, "hotcue_bank_1")] === 0);
DJMT1.hotcuePress(0, 0, 127);
check("... and pad 1 fires hot cue 1", lastActivated(A.group) === "hotcue_1_activate");
check("... and the bank light is off", leds[A.bankLed] === 0x00);

engine.setValue(SKIN, "hotcue_bank_2", 1);
check("something else setting deck B's control moves its bank", DJMT1.bank[1] === 1);
DJMT1.hotcuePress(1, 0, 127);
check("... so pad 1 on B fires hot cue 5", lastActivated(B.group) === "hotcue_5_activate");
check("... and B's bank light follows", leds[B.bankLed] === 0x7F);

engine.setValue(SKIN, "hotcue_bank_2", 7);
check("an out-of-range value is ignored", DJMT1.bank[1] === 1);

// The pad's release reaches Mixxx (a paused deck plays the cue only while it
// is held), and goes to the cue the press started.
const G = A.group;
const activations = (n) => wrote(G, "hotcue_" + n + "_activate").map((w) => w[2]);
check("deck A is on cues 1-4", DJMT1.bank[0] === 0);
DJMT1.hotcueA2(0, 0x1F, 0x7F, 0x90);
check("pad 2 holds hot cue 2 down", activations(2).join() === "1");
DJMT1.toggleBank(0, 127);
DJMT1.hotcueA2(0, 0x1F, 0x00, 0x90);
check("the release lets go of hot cue 2, though the bank moved to 5-8",
    activations(2).join() === "1,0" && activations(6).length === 0);
DJMT1.hotcueA2(0, 0x1F, 0x7F, 0x90);
check("in bank 5-8 pad 2 holds hot cue 6", activations(6).join() === "1");
DJMT1.hotcueA2(0, 0x1F, 0x40, 0x80);
check("a note-off releases it, whatever its velocity",
    activations(6).join() === "1,0");
DJMT1.hotcueA2(0, 0x1F, 0x00, 0x90);
check("a second release sends nothing", activations(6).join() === "1,0");

// SAMPLER mode: what the SELECT button's second layer does is the skin's
// pad_mode, 0 sampler, 1 cue loop, 2 loop roll.
const S1 = A.samplers[0];
const pad1 = (v) => DJMT1.samplerA1(0, A.samplerPads[0], v, 0x90);
const pad2 = (v) => DJMT1.samplerA2(0, A.samplerPads[1], v, 0x90);
check("pad mode 0 at start: SAMPLER mode is the sampler", DJMT1.secondMode === "sampler");
pad1(127);
check("... an empty sampler button loads the selected track",
    wrote(S1, "LoadSelectedTrack").length === 1);

engine.setValue(SKIN, "pad_mode", 1);
check("pad mode 1: cue loop", DJMT1.secondMode === "cueloop");
check("deck A is on cues 5-8 from before", DJMT1.bank[0] === 1);
engine.setValue(G, "hotcue_5_status", 1);
check("... button 1 is lit for its hot cue, 5", leds[A.samplerPads[0]] === 0x7F
    && leds[A.samplerPads[1]] === 0x00);
check("... and ACTIVE's SAMPLER-mode light says cues 5-8", leds[A.samplerModeLed] === 0x7F);
engine.setValue(G, "hotcue_5_position", 96000);
pad1(127);
check("... button 1 jumps to hot cue 5 and loops from it",
    wrote(G, "hotcue_5_goto").map((w) => w[2]).join() === "1,0"
    && wrote(G, "hotcue_5_cueloop").map((w) => w[2]).join() === "1,0"
    && wrote(S1, "LoadSelectedTrack").length === 1);
check("... jumping before the loop is set", writes.findIndex((w) => w[1] === "hotcue_5_goto")
    < writes.findIndex((w) => w[1] === "hotcue_5_cueloop"));
pad1(0);
check("... its release does nothing more", wrote(G, "hotcue_5_cueloop").length === 2);
engine.setValue(G, "loop_enabled", 1);
engine.setValue(G, "loop_start_position", 96000);
pad1(127);
check("... pressed again in its own loop, it leaves the loop without jumping",
    wrote(G, "hotcue_5_cueloop").length === 4 && wrote(G, "hotcue_5_goto").length === 2);
engine.setValue(G, "loop_enabled", 0);
engine.setValue(G, "hotcue_6_status", 0);
DJMT1.samplerA2(0, A.samplerPads[1], 127, 0x90);
check("... an empty button sets its cue and loop with no jump",
    wrote(G, "hotcue_6_goto").length === 0 && wrote(G, "hotcue_6_cueloop").length === 2);
DJMT1.samplerHoldA(0, A.samplerModeLed, 127);
check("... ACTIVE switches to cues 1-4, and the skin's row follows",
    DJMT1.bank[0] === 0 && values[key(SKIN, "hotcue_bank_1")] === 0);
DJMT1.samplerA2Eject(0, 0, 127);
check("... SHIFT + button 2 clears hot cue 2", wrote(G, "hotcue_2_clear").length === 1);

engine.setValue(SKIN, "pad_mode", 2);
check("pad mode 2: loop roll", DJMT1.secondMode === "looproll");
pad2(127);
check("... button 2 rolls 1/4 beat while held",
    wrote(G, "beatlooproll_0.25_activate").map((w) => w[2]).join() === "1"
    && leds[A.samplerPads[1]] === 0x7F);
DJMT1.samplerHoldA(0, A.samplerModeLed, 127);
check("... ACTIVE switches to the short lengths, and lights", DJMT1.rollSet[0] === 1
    && leds[A.samplerModeLed] === 0x7F);
DJMT1.samplerA2(0, A.samplerPads[1], 0x40, 0x80);
check("... the release ends the 1/4 roll it started, whatever the set now",
    wrote(G, "beatlooproll_0.25_activate").map((w) => w[2]).join() === "1,0"
    && leds[A.samplerPads[1]] === 0x00);
pad1(127);
check("... in the short set button 1 rolls 1/32",
    wrote(G, "beatlooproll_0.03125_activate").map((w) => w[2]).join() === "1");
engine.setValue(SKIN, "pad_mode", 0);
check("switching mode mid-roll ends the roll",
    wrote(G, "beatlooproll_0.03125_activate").map((w) => w[2]).join() === "1,0");
pad1(0);
check("... and the late release does not reach the sampler",
    wrote(G, "beatlooproll_0.03125_activate").length === 2 && wrote(S1, "play").length === 0);
engine.setValue(SKIN, "pad_mode", 7);
check("an unknown pad mode is ignored", DJMT1.secondMode === "sampler");

// A deck on thru: whatever is pressed, the loaded track is left alone.
if (DJMT1.onThru) {
    engine.setValue(G, "track_loaded", 1);
    engine.setValue(G, "passthrough", 1);
    const everything = () => {
        for (const mode of [0, 1, 2]) {
            engine.setValue(SKIN, "pad_mode", mode);
            for (let pad = 0; pad < A.samplerPads.length; pad++) {
                DJMT1.hotcuePress(0, pad, 127);
                DJMT1.hotcuePress(0, pad, 0);
                DJMT1.hotcueClear(0, pad, 127);
                if (mode > 0) {
                    DJMT1.samplerPress(0, pad, 127);
                    DJMT1.samplerPress(0, pad, 0);
                    DJMT1.samplerEject(0, pad, 127);
                }
            }
        }
        engine.setValue(SKIN, "pad_mode", 0);
        DJMT1.loopA(0, 0, 127, 0x90);
        DJMT1.cueA(0, 0, 127, 0x90);
        for (let i = 0; i < 5; i++) {
            DJMT1.tapA(0, 0, 127, 0x90);
            DJMT1.tapA(0, 0, 0, 0x90);
        }
        Object.keys(DJMT1).filter((f) => /auto_loop_a.*shift/i.test(f))
            .forEach((f) => DJMT1[f](0, 0, 1, 0xB0, G));
    };
    const touched = () => writes.filter((w) => w[0] === G && w[1] !== "passthrough" && w[2] !== 0
        && !/^(beatloop_size|beatjump_size)$/.test(w[1])).map((w) => w[1]);
    writes.length = 0;
    everything();
    check("on thru, no button writes to the track (" + touched().join() + ")", touched().length === 0);
    check("... and TAP starts the record's tempo again", wrote(SKIN, "wax_tap_1").length === 5);
    engine.setValue(G, "passthrough", 0);
    writes.length = 0;
    everything();
    for (const k of ["hotcue_1_activate", "hotcue_1_clear", "hotcue_1_cueloop", "cue_default", "bpm_tap", "beatloop_activate"]) {
        check("... off thru, " + k + " works again", touched().includes(k));
    }
    check("... with TAP back on the track", wrote(SKIN, "wax_tap_1").length === 0);
    writes.length = 0;
    engine.setValue(G, "track_loaded", 0);
    DJMT1.tapA(0, 0, 127, 0x90);
    check("with no track, TAP is the record's too", wrote(SKIN, "wax_tap_1").length === 1 && wrote(G, "bpm_tap").length === 0);
}

// ... and with the live-loop Mixxx and its switches on: they are for the record.
if (DJMT1.wax) {
    // What that Mixxx says of the deck: which of the two are switched on, on thru.
    const can = (loop, count) => { engine.setValue(G, "wax_can_loop", loop); engine.setValue(G, "wax_can_count", count); };
    engine.setValue(G, "track_loaded", 1);
    engine.setValue(G, "passthrough", 1);
    can(1, 1);
    engine.setValue(G, "wax_loop_size", 4);
    const last = (k) => { const w = wrote(G, k); return w.length ? w[w.length - 1][2] : undefined; };
    const toTrack = () => writes.filter((w) => w[0] === G && w[2] !== 0 && !/^(wax_|passthrough$)/.test(w[1])).map((w) => w[1]);
    const touchedBy = (k) => wrote(G, k).filter((w) => w[2] !== 0).map((w) => w[1]).join();
    const fn = (re) => Object.keys(DJMT1).filter((f) => re.test(f) && typeof DJMT1[f] === "function");
    const knob = fn(/^auto_loop_a(_base)?$/i), jump = fn(/^auto_loop_a.*shift$/i), push = fn(/^auto_loop_a_push.*shift$/i);
    check("the loop encoder's functions are found (" + [knob, jump, push].join(" | ") + ")", knob.length && push.length);
    writes.length = 0;
    DJMT1.loopA(0, 0, 127, 0x90);
    check("on thru the loop button loops the record", wrote(G, "wax_loop_from_here").map((w) => w[2]).join() === "1,0");
    push.forEach((f) => { writes.length = 0; DJMT1[f](0, 0, 127, 0x90, G); check("... " + f + " what just played", wrote(G, "wax_loop_last").length === 2 && wrote(G, "beatjump_size").length === 0); });
    writes.length = 0;
    knob.forEach((f) => DJMT1[f](0, 0, 1, 0xB0, G));
    check("... the knob its length", last("wax_loop_size") === 4 * Math.pow(2, knob.length) && wrote(G, "beatloop_size").length === 0);
    for (let i = 0; i < 9; i++) { DJMT1[knob[0]](0, 0, 127, 0xB0, G); }
    check("... down to 1 beat", last("wax_loop_size") === 1);
    for (let i = 0; i < 9; i++) { DJMT1[knob[0]](0, 0, 1, 0xB0, G); }
    check("... and up to 16", last("wax_loop_size") === 16);
    writes.length = 0;
    DJMT1.hotcuePress(0, 2, 127);
    DJMT1.hotcuePress(0, 2, 0);
    check("... hot cue 3 says this beat is three", wrote(G, "wax_count_set").map((w) => w[2]).join() === "3");
    writes.length = 0;
    DJMT1.cueA(0, 0, 127, 0x90);
    DJMT1.cueA(0, 0, 0, 0x90);
    check("... CUE says this beat is the one", writes.filter((w) => w[0] === G).map((w) => w[1] + " " + w[2]).join() === "wax_count_set 1,cue_default 0");
    DJMT1.hotcueClear(0, 0, 127);
    DJMT1.hotcueClear(0, 1, 127);
    DJMT1.hotcueClear(0, 2, 127);
    DJMT1.hotcueClear(0, 3, 127);
    check("... SHIFT + 1, 2, 3 correct the beat", ["half", "halve", "double"].every((k) => wrote(G, "wax_beats_" + k).length === 2));
    jump.forEach((f) => DJMT1[f](0, 0, 127, 0xB0, G));
    check("... SHIFT + knob nudges it", !jump.length || last("wax_beats_nudge") === -2);
    for (const n of [1, 2, 3, 4, 1]) {
        engine.setValue(G, "wax_count", n);
        check("... the lights count " + n, A.hotcues.every((note, p) => leds[note] === (p + 1 === n ? 0x7F : 0)));
        check("... and CUE's is on at the one", leds[A.cueLed] === (n === 1 ? 0x7F : 0));
    }
    check("... and nothing reaches the track (" + toTrack().join() + ")", toTrack().length === 0);
    engine.setValue(G, "wax_count", 2);
    engine.setValue(G, "cue_indicator", 1);
    check("... CUE's light does not follow what Mixxx blinks for the track", leds[A.cueLed] === 0);

    for (const [off, loop, count] of [["the loop", 0, 1], ["the count", 1, 0], ["both", 0, 0]]) {
        can(loop, count);
        writes.length = 0;
        if (!loop) {
            DJMT1.loopA(0, 0, 127, 0x90);
            check(off + " off: the loop button does nothing on thru", writes.length === 0);
            push.forEach((f) => DJMT1[f](0, 0, 127, 0x90, G));
            check("... SHIFT + push sets the beatjump, as before", wrote(G, "beatjump_size").length === push.length && wrote(G, "wax_loop_last").length === 0);
        }
        if (!count) {
            writes.length = 0;
            DJMT1.hotcuePress(0, 1, 127);
            DJMT1.hotcueClear(0, 1, 127);
            check(off + " off: the hot cues do nothing on thru", writes.length === 0);
            DJMT1.cueA(0, 0, 127, 0x90);
            check("... nor does CUE", touchedBy("cue_default") === "" && wrote(G, "wax_count_set").length === 0);
            check("... and its light is Mixxx's", leds[A.cueLed] === 0x7F);
            engine.setValue(G, "cue_indicator", 0);
            check("... as it blinks", leds[A.cueLed] === 0);
            engine.setValue(G, "cue_indicator", 1);
        }
    }
    // Whichever way the count ends, the lights are the hot cues' again at once.
    engine.setValue(G, "hotcue_1_status", 0);
    engine.setValue(G, "hotcue_2_status", 1);
    can(1, 1);
    engine.setValue(G, "wax_count", 1);
    check("the count has the lights", leds[A.hotcues[0]] === 0x7F && leds[A.hotcues[1]] === 0);
    can(1, 0);
    check("switched off, they show the hot cues", leds[A.hotcues[0]] === 0 && leds[A.hotcues[1]] === 0x7F);
    engine.setValue(G, "wax_count", 1);
    check("... and no count changes that", leds[A.hotcues[0]] === 0 && leds[A.hotcues[1]] === 0x7F);
    can(0, 0);
    engine.setValue(G, "passthrough", 0);
    engine.setValue(G, "track_loaded", 0);
}

// ... and while a loop of it plays, they play its beats out of turn.
if (DJMT1.wax) {
    const can = (loop, count, slice) => {
        engine.setValue(G, "wax_can_loop", loop);
        engine.setValue(G, "wax_can_count", count);
        engine.setValue(G, "wax_can_slice", slice);
    };
    const all = () => writes.filter((w) => w[0] === G).map((w) => w[1] + " " + w[2]).join();
    const lit = () => A.hotcues.map((note) => (leds[note] ? 1 : 0)).join("");
    const cue = (n, v) => DJMT1["hotcueA" + n](0, A.hotcues[n - 1], v, 0x90);
    engine.setValue(G, "track_loaded", 1);
    engine.setValue(G, "passthrough", 1);
    engine.setValue(G, "wax_count", 2);
    engine.setValue(G, "wax_slice", 0);
    can(1, 1, 0);
    check("a record and no loop: the lights count", lit() === "0100");
    can(1, 1, 1);
    engine.setValue(G, "wax_slice", 3);
    check("a loop plays: they show which of its beats is heard", lit() === "0010");
    engine.setValue(G, "wax_count", 3);
    engine.setValue(G, "wax_count", 4);
    check("... and not which one the record is at", lit() === "0010" && leds[A.cueLed] === 0);
    engine.setValue(G, "wax_slice", 1);
    check("... CUE's light is at the loop's one", leds[A.cueLed] === 0x7F);
    writes.length = 0;
    DJMT1.cueA(0, 0, 127, 0x90);
    DJMT1.cueA(0, 0, 0, 0x90);
    check("... and CUE says so of what is heard", all() === "wax_count_set 1,cue_default 0");
    engine.setValue(G, "wax_slice", 3);
    writes.length = 0;
    cue(3, 127);
    check("hot cue 3 plays the loop's third beat, and does not count", all() === "wax_slice_3 1");
    cue(3, 0);
    check("... until it is let go of", all() === "wax_slice_3 1,wax_slice_3 0");
    writes.length = 0;
    cue(1, 127);
    cue(4, 127);
    cue(1, 0);
    cue(4, 0);
    check("... two of them at once", all() === "wax_slice_1 1,wax_slice_4 1,wax_slice_1 0,wax_slice_4 0");
    // What the mixer sends as a button is let go of depends on SHIFT, and on SELECT.
    for (const mode of [0, 1, 2]) {
        engine.setValue(SKIN, "pad_mode", mode);
        for (const [how, note, fn] of [["", A.hotcues[1], "hotcueA2"], ["with SHIFT", A.hotcues[1] + 64, "hotcueA2Clear"],
            ["after SELECT", A.samplerPads[1], "samplerA2"], ["after SELECT, with SHIFT", A.samplerPads[1] + 64, "samplerA2Eject"]]) {
            writes.length = 0;
            cue(2, 127);
            DJMT1[fn](0, note, 0, 0x90);
            DJMT1[fn](0, note, 0, 0x90);
            check("... let go of " + (how || "as it was pressed") + " (" + DJMT1.secondMode + "), and once", all() === "wax_slice_2 1,wax_slice_2 0");
        }
    }
    engine.setValue(SKIN, "pad_mode", 0);
    for (const [what, end] of [["the loop ends", () => can(1, 1, 0)], ["thru ends", () => { can(0, 0, 0); engine.setValue(G, "passthrough", 0); }]]) {
        cue(2, 127);
        end();
        writes.length = 0;
        cue(2, 0);
        check(what + " while it is held: it is let go of like any other", all() === "wax_slice_2 0");
        engine.setValue(G, "passthrough", 1);
        can(1, 1, 1);
    }
    writes.length = 0;
    DJMT1.hotcueA1Clear(0, 0, 127);
    DJMT1.hotcueA1Clear(0, 0, 0);
    check("SHIFT + hot cue 1 corrects the beat, as without a loop", all() === "wax_beats_half 1,wax_beats_half 0");
    writes.length = 0;
    const fourth = () => { writes.length = 0; DJMT1.hotcueA4Clear(0, 0, 127); DJMT1.hotcueA4Clear(0, 0, 0); return all(); };
    check("SHIFT + hot cue 4 does nothing in a Mixxx that cannot leave out the vocals", fourth() === "");
    engine.setValue(G, "wax_live_ready", 1);
    check("... and in one that can, it does", fourth() === "wax_no_vocals 1");
    check("... and brings them back", fourth() === "wax_no_vocals 0");
    engine.setValue(G, "passthrough", 0);
    check("... and not on thru it clears that hot cue, as ever", fourth() === "hotcue_4_clear 1");
    engine.setValue(G, "passthrough", 1);
    engine.setValue(G, "wax_live_ready", 0);
    can(1, 1, 0);
    check("the loop is over: the lights count again", lit() === "0001");
    writes.length = 0;
    cue(2, 127);
    cue(2, 0);
    check("... and the buttons do", all() === "wax_count_set 2");
    // Either can be switched off without the other.
    engine.setValue(G, "hotcue_1_status", 0);
    engine.setValue(G, "hotcue_2_status", 1);
    can(1, 0, 1);
    check("the count is off, and a loop plays: the lights are the loop's", lit() === "0010");
    writes.length = 0;
    cue(4, 127);
    cue(4, 0);
    check("... and so are the buttons", all() === "wax_slice_4 1,wax_slice_4 0");
    can(1, 0, 0);
    check("... after that the lights are the hot cues'", lit() === "0100");
    writes.length = 0;
    cue(4, 127);
    cue(4, 0);
    check("... and the buttons do nothing", all() === "");
    // The mapping is loaded again, or the mixer is unplugged: nobody will let go of them then.
    can(1, 1, 1);
    cue(1, 127);
    cue(3, 127);
    cue(3, 0);
    cue(4, 127);
    writes.length = 0;
    const slices = () => writes.filter((w) => w[1].startsWith("wax_slice")).map((w) => w[1] + " " + w[2]).join();
    DJMT1.shutdownBanks();
    check("the mapping ends while two are held: they are let go of", slices() === "wax_slice_1 0,wax_slice_4 0");
    writes.length = 0;
    DJMT1.shutdownBanks();
    check("... once", slices() === "");
    can(0, 0, 0);
    engine.setValue(G, "passthrough", 0);
    writes.length = 0;
    cue(2, 127);
    cue(2, 0);
    check("off thru they are the track's hot cues", all() === "hotcue_2_activate 1,hotcue_2_activate 0");
    writes.length = 0;
    DJMT1.cueA(0, 0, 127, 0x90);
    DJMT1.cueA(0, 0, 0, 0x90);
    check("... and CUE is the track's", all() === "cue_default 1,cue_default 0");
    engine.setValue(G, "cue_indicator", 0);
    engine.setValue(G, "cue_indicator", 1);
    check("... with its light", leds[A.cueLed] === 0x7F);
    engine.setValue(G, "cue_indicator", 0);
    engine.setValue(G, "track_loaded", 0);
}

// ... and they keep such loops, if the deck says so: then it decides what a press means.
if (DJMT1.wax) {
    const can = (cue, slice) => {
        engine.setValue(G, "wax_can_loop", 1);
        engine.setValue(G, "wax_can_count", 1);
        engine.setValue(G, "wax_can_slice", slice);
        engine.setValue(G, "wax_can_cue", cue);
    };
    const all = () => writes.filter((w) => w[0] === G).map((w) => w[1] + " " + w[2]).join();
    const lit = () => A.hotcues.map((note) => (leds[note] ? 1 : 0)).join("");
    const cue = (n, v) => DJMT1["hotcueA" + n](0, A.hotcues[n - 1], v, 0x90);
    const shifted = (n, v) => DJMT1["hotcueA" + n + "Clear"](0, A.hotcues[n - 1] + 64, v, 0x90);
    const lamps = (on) => [1, 2, 3, 4].forEach((n) => engine.setValue(G, "wax_cue_" + n + "_lamp", +on[n - 1]));
    engine.setValue(G, "track_loaded", 1);
    engine.setValue(G, "passthrough", 1);
    engine.setValue(G, "wax_live_ready", 1);
    lamps("1011");
    engine.setValue(G, "wax_count", 2);
    can(0, 0);
    check("the cue buttons keep no loops: the lights count", lit() === "0100");
    for (const slice of [0, 1]) {
        can(1, slice);
        check("they do: the lights are what the deck says", lit() === "1011");
        engine.setValue(G, "wax_count", 1);
        check("... and not which beat it is", lit() === "1011");
        check("... which CUE's still says", leds[A.cueLed] === (slice ? 0 : 0x7F));
        engine.setValue(G, "wax_count", 2);
        lamps("1101");
        check("... and they change as that does", lit() === "1101");
        lamps("1011");
        for (const n of [1, 2, 3, 4]) {
            writes.length = 0;
            cue(n, 127);
            check("a press on " + n + " is for the deck, and nothing else happens", all() === "wax_cue_" + n + " 1");
            cue(n, 0);
            check("... and so is letting go", all() === "wax_cue_" + n + " 1,wax_cue_" + n + " 0");
            writes.length = 0;
            shifted(n, 127);
            shifted(n, 0);
            check("... and with SHIFT", all() === "wax_cue_shift_" + n + " 1,wax_cue_shift_" + n + " 0");
        }
    }
    // SHIFT comes or goes, or SELECT, while a button is held: that button is let go of.
    for (const [how, note, fn] of [["with SHIFT", A.hotcues[1] + 64, "hotcueA2Clear"],
        ["after SELECT", A.samplerPads[1], "samplerA2"], ["after SELECT, with SHIFT", A.samplerPads[1] + 64, "samplerA2Eject"]]) {
        writes.length = 0;
        cue(2, 127);
        DJMT1[fn](0, note, 0, 0x90);
        DJMT1[fn](0, note, 0, 0x90);
        check("... let go of " + how + ", and once", all() === "wax_cue_2 1,wax_cue_2 0");
    }
    writes.length = 0;
    shifted(2, 127);
    cue(2, 0);
    check("... pressed with SHIFT and let go of without", all() === "wax_cue_shift_2 1,wax_cue_shift_2 0");
    // Switched off, or off thru, while it is held.
    cue(2, 127);
    can(0, 1);
    writes.length = 0;
    cue(2, 0);
    check("switched off while one is held: that one is let go of", all() === "wax_cue_2 0");
    engine.setValue(G, "wax_slice", 3);
    check("... and the lights are the loop's beats again", lit() === "0010");
    writes.length = 0;
    cue(2, 127);
    cue(2, 0);
    check("... and the buttons play them", all() === "wax_slice_2 1,wax_slice_2 0");
    can(1, 1);
    cue(1, 127);
    shifted(3, 127);
    writes.length = 0;
    DJMT1.shutdownBanks();
    check("the mapping ends while two are held: they are let go of",
        writes.filter((w) => w[1].startsWith("wax_cue")).map((w) => w[1] + " " + w[2]).join() === "wax_cue_1 0,wax_cue_shift_3 0");
    can(0, 0);
    engine.setValue(G, "passthrough", 0);
    writes.length = 0;
    cue(2, 127);
    cue(2, 0);
    check("off thru they are the track's hot cues", all() === "hotcue_2_activate 1,hotcue_2_activate 0");
    lamps("0000");
    engine.setValue(G, "wax_slice", 0);
    engine.setValue(G, "wax_count", 0);
    engine.setValue(G, "wax_live_ready", 0);
    engine.setValue(G, "track_loaded", 0);
}

// ... and its samplers: an empty button takes the loop that the deck makes of the record.
if (DJMT1.wax) {
    const [S1, S2, S3] = A.samplers;
    const pads = [1, 2, 3, 4].map((n) => (v) => DJMT1["samplerA" + n](0, A.samplerPads[n - 1], v, 0x90));
    const [press1, press2, press3, press4] = pads;
    const tap = (pad) => { pad(127); pad(0); };
    const sent = (g, k) => wrote(g, k).map((w) => w[2]).join();
    const order = (...what) => what.map(([g, k]) => writes.findIndex((w) => w[0] === g && w[1] === k))
        .every((at, i, all) => at >= 0 && (i === 0 || at > all[i - 1]));
    const set = (g, all) => Object.keys(all).forEach((k) => engine.setValue(g, k, all[k]));
    // Mixxx says itself that there is a record to loop: on thru only.
    const thru = (on) => set(G, { passthrough: on, wax_can_loop: on, wax_can_count: on });
    // What Mixxx does once it has been thrown: it is on its way, it is loaded, it plays.
    const isComing = (n) => set(G, { wax_throwing: n, wax_can_throw: 0 });
    const arrives = (s, n) => {
        set(s, { pregain: 0.7, wax_loop: 4, track_loaded: 1 });
        set(s, { play: 1 });
        set(G, { wax_throwing: 0, wax_thrown: n, wax_loop_state: 5 });
    };

    const all = () => writes.map((w) => w[0] + w[1] + w[2]).join();

    engine.setValue(SKIN, "pad_mode", 0);
    set("[Wax]", { enabled: 1, throw: 1 });
    A.samplers.forEach((s) => set(s, { track_loaded: 0, play: 0, wax_loop: 0, pregain: 1 }));
    thru(1);
    set(G, { track_loaded: 1, wax_loop_state: 0, wax_can_throw: 0 });

    writes.length = 0;
    tap(press2);
    check("a record and no loop: an empty button loads the selected track, as ever", sent(S2, "LoadSelectedTrack") === "1"
        && wrote(G, "wax_throw").length === 0);
    set(G, { wax_loop_state: 1 });
    writes.length = 0;
    tap(press2);
    check("a loop that cannot be thrown yet: the button does nothing", writes.length === 0);
    set("[Wax]", { throw: 0 });
    writes.length = 0;
    tap(press2);
    check("... with the throw switched off it loads the selected track, as ever", all() === S2 + "LoadSelectedTrack1");
    set("[Wax]", { throw: 1 });
    set(G, { wax_loop_state: 2, wax_can_throw: 1 });
    writes.length = 0;
    press2(127);
    check("a loop: the empty button takes it", sent(G, "wax_throw") === "2" && wrote(S2, "LoadSelectedTrack").length === 0);
    isComing(2);
    writes.length = 0;
    press2(0);
    tap(press2);
    check("... and is not pressed again while it is on its way", writes.length === 0);
    DJMT1.samplerA2Eject(0, 0, 127, 0x90);
    check("... nor is an empty slot emptied, which to Mixxx means to bring back what was in it", writes.length === 0);
    DJMT1.samplerA3Eject(0, 0, 127, 0x90);
    check("... another one is Mixxx's", sent(S3, "eject") === "1,0");
    const blinks = (pad) => {
        const lights = [];
        for (let i = 0; i < 6; i++) { lights.push(leds[A.samplerPads[pad]]); tick(); }
        return lights.includes(0x7F) && lights.includes(0);
    };
    check("... when it blinks", blinks(1) && !blinks(2) && leds[A.samplerPads[2]] === 0);
    arrives(S2, 2);
    for (let i = 0; i < 3; i++) { tick(); }
    check("... until it is there", leds[A.samplerPads[1]] === 0x7F && timers.length === 0);
    writes.length = 0;
    tap(press3);
    check("the loop is in the sampler now: another empty button does nothing", writes.length === 0);

    writes.length = 0;
    tap(press2);
    check("pressed again, it stops, and stays inside of the loop", sent(S2, "play") === "0" && sent(S2, "cue_gotoandstop") === "1"
        && wrote(S2, "playposition").length === 0);
    set(G, { wax_loop_state: 0, wax_thrown: 0, wax_bpm: 0 });
    writes.length = 0;
    tap(press2);
    check("... and starts", writes.map((w) => w[0] + w[1] + w[2]).join() === S2 + "cue_gotoandplay1");
    set(S2, { play: 1 });
    writes.length = 0;
    DJMT1.samplerRepeatA(0, 0, 127);
    check("SHIFT + ACTIVE leaves loops alone", wrote(S2, "repeat").length === 0 && sent(S3, "repeat") === "1");
    DJMT1.samplerRepeatA(0, 0, 0);
    DJMT1.samplerRepeatA(0, 0, 127);
    check("... and again: the others as they were", wrote(S2, "repeat").length === 0 && sent(S3, "repeat") === "1,0");
    // It can come back between the beats of what else plays: that is heard, and put right.
    const shift = (n, v) => DJMT1["samplerA" + n + "Eject"](0, 0, v, 0x90);
    writes.length = 0;
    shift(2, 127);
    check("SHIFT + the button of a loop that plays: half a beat over", writes.map((w) => w[0] + w[1] + w[2]).join() === S2 + "wax_beats_half1");
    shift(2, 0);
    check("... when it is pressed, not when it is let go of", writes.length === 1);
    shift(2, 127);
    check("... and back", sent(S2, "wax_beats_half") === "1,0" && wrote(S2, "eject").length === 0);
    for (const k of ["throw", "enabled"]) {
        set("[Wax]", { [k]: 0 });
        writes.length = 0;
        shift(2, 127);
        check("... with [Wax]," + k + " off it is a sample like any other", all() === S2 + "eject1," + S2 + "eject0");
        set("[Wax]", { [k]: 1 });
    }
    set(S2, { pregain: 0.01 });
    writes.length = 0;
    shift(2, 127);
    check("... turned down to nothing it is taken out, and stopped for that", order([S2, "play"], [S2, "eject"])
        && sent(S2, "play") === "0" && sent(S2, "eject") === "1,0" && wrote(S2, "wax_beats_half").length === 0);
    set(S2, { pregain: 0.7, play: 1 });
    set(S2, { play: 0 });
    writes.length = 0;
    shift(2, 127);
    check("... if it is stopped it is taken out, as a sample is", writes.map((w) => w[0] + w[1] + w[2]).join() === S2 + "eject1," + S2 + "eject0");
    set(S1, { track_loaded: 1, play: 1 });
    writes.length = 0;
    shift(1, 127);
    check("... and a sample that plays is Mixxx's to refuse", sent(S1, "eject") === "1,0" && wrote(S1, "wax_beats_half").length === 0);
    set(S1, { track_loaded: 0, play: 0 });

    // Held down to play: the press that throws it is not one of those.
    set(S2, { play: 0 });
    DJMT1.samplerHoldA(0, 0, 127);
    set(G, { wax_loop_state: 2, wax_can_throw: 1 });
    press3(127);
    isComing(3);
    arrives(S3, 3);
    writes.length = 0;
    press3(0);
    check("play while held: letting go of the button that has thrown it does not stop it", writes.length === 0);
    set(S3, { play: 0 });
    press3(127);
    check("... but from then on it plays while held", sent(S3, "cue_gotoandplay") === "1");
    set(S3, { play: 1 });
    press3(0);
    check("... and no longer", sent(S3, "cue_gotoandstop") === "1");
    // What the mixer sends as a button is let go of depends on SHIFT, and on SELECT.
    set(S3, { play: 1 });
    writes.length = 0;
    shift(3, 127);
    press3(0);
    check("... SHIFT let go of before the button: that does not stop it", all() === S3 + "wax_beats_half1");
    set(S3, { play: 0 });
    press3(127);
    set(S3, { play: 1 });
    writes.length = 0;
    shift(3, 0);
    check("... SHIFT pressed after the button: that does", all() === S3 + "play0," + S3 + "cue_gotoandstop1");
    set(S3, { play: 1 });
    writes.length = 0;
    press3(0);
    check("... once", writes.length === 0);
    thru(0);
    DJMT1.hotcuePress(0, 2, 127);
    writes.length = 0;
    press3(0);
    check("... and a hot cue that is held across SELECT does not: that ends itself", all() === G + "hotcue_3_activate0");
    DJMT1.hotcuePress(0, 2, 0);
    thru(1);
    set(S3, { track_loaded: 0, play: 0, wax_loop: 0 });
    set(G, { wax_loop_state: 2, wax_can_throw: 1, wax_thrown: 0 });
    press3(127);
    isComing(3);
    shift(3, 0);
    arrives(S3, 3);
    set(S3, { play: 0 });
    press3(127);
    set(S3, { play: 1 });
    writes.length = 0;
    press3(0);
    check("... thrown, SHIFT pressed and both let go of: the next press is one like any other", all() === S3 + "play0," + S3 + "cue_gotoandstop1");
    set(S3, { play: 0 });
    DJMT1.samplerHoldA(0, 0, 127);
    set(G, { wax_loop_state: 0, wax_can_throw: 0, wax_thrown: 0 });

    // How loud: SHIFT + AUTO LOOP, in this mode only.
    const turn = (v) => DJMT1.auto_loop_a_sampler_shift(0, 0, v, 0xB0, G);
    const push = () => DJMT1.auto_loop_a_push_sampler_shift(0, 0, 127, 0x90, G);
    set(S1, { track_loaded: 1, pregain: 1 });
    set(S2, { pregain: 0.7 });
    thru(0);
    writes.length = 0;
    turn(127);
    turn(126);
    check("SHIFT + AUTO LOOP turns the four samplers down", A.samplers.every((s) => wrote(s, "pregain").length === 2)
        && values[key(S1, "pregain")] < 1 && values[key(S1, "pregain")] > 0.8
        && values[key(S2, "pregain")] < 0.7 && wrote(G, "beatjump").length === 0);
    for (let i = 0; i < 80; i++) { turn(127); }
    check("... to nothing", A.samplers.every((s) => values[key(s, "pregain")] === 0));
    turn(1);
    check("... and up", A.samplers.every((s) => values[key(s, "pregain")] > 0));
    push();
    check("SHIFT + push: as they were", values[key(S1, "pregain")] === 1 && values[key(S2, "pregain")] === 0.7
        && wrote(G, "beatjump_size").length === 0);
    for (let i = 0; i < 80; i++) { turn(127); }
    set(S2, { play: 1 });
    writes.length = 0;
    tap(press2);
    check("turned down to nothing, a press on the button is to hear it again", sent(S2, "cue_gotoandplay") === "1"
        && values[key(S2, "pregain")] === 0.7 && wrote(S2, "play").length === 0);
    set(S1, { play: 0 });
    tap(press1);
    check("... also with a sample", sent(S1, "cue_gotoandplay") === "1" && values[key(S1, "pregain")] === 1);
    thru(1);
    writes.length = 0;
    push();
    check("on thru SHIFT + push loops what just played, in this mode too", wrote(G, "wax_loop_last").length === 2
        && A.samplers.every((s) => wrote(s, "pregain").length === 0));
    turn(1);
    check("... and the turn is the samplers' there as well", wrote(S1, "pregain").length === 1 && wrote(G, "wax_beats_nudge").length === 0);
    thru(0);
    set(G, { beatjump_size: 4 });
    engine.setValue(SKIN, "pad_mode", 1);
    writes.length = 0;
    turn(1);
    push();
    check("with other buttons than the samplers' it is the beatjump, as in hot cue mode", sent(G, "beatjump") === "4"
        && wrote(G, "beatjump_size").length === 1 && wrote(S1, "pregain").length === 0);
    engine.setValue(SKIN, "pad_mode", 0);

    // To start it in time with whatever plays is Mixxx's business, and nobody else's clock.
    const GB = B.group;
    set(GB, { track_loaded: 1, play: 1, bpm: 126 });
    set(S2, { play: 0, pregain: 0.7 });
    writes.length = 0;
    tap(press2);
    check("a loop starts as a sample does, over a track as well", writes.map((w) => w[0] + w[1] + w[2]).join() === S2 + "cue_gotoandplay1");
    set(GB, { track_loaded: 0, play: 0 });
    set(S1, { play: 1 });
    writes.length = 0;
    tap(press1);
    check("a sample that is no loop stops at its beginning", writes.map((w) => w[1] + w[2]).join() === "play0,playposition0");

    // The mixer's own controls, if CH 1 is lit: how loud the loop is at the moment.
    const thrownAt = () => {
        set(S3, { track_loaded: 0, play: 0, wax_loop: 0 });
        thru(1);
        set(G, { wax_loop_state: 2, wax_can_throw: 1, wax_throwing: 0 });
        writes.length = 0;
        tap(press3);
        return wrote(G, "wax_throw_level").map((w) => w[2]);
    };
    check("thrown with nothing known of the mixer's fader: as loud as the deck", thrownAt().join() === "1"
        && order([G, "wax_throw_level"], [G, "wax_throw"]));
    DJMT1.mixerA(0, 21, 127, 0xB0);
    check("... with the fader up: the same", thrownAt().join() === "1");
    DJMT1.mixerA(0, 21, 64, 0xB0);
    const half = thrownAt()[0];
    check("... halfway: softer", half > 0.1 && half < 0.6);
    DJMT1.mixerA(0, 21, 127, 0xB0);
    DJMT1.mixerA(0, 13, 127, 0xB0);
    const up = thrownAt()[0];
    check("... TRIM up: louder", up > 1.5 && up < 4);
    DJMT1.mixerA(0, 13, 64, 0xB0);
    check("... and back", thrownAt().join() === "1" && writes.every((w) => !/volume|crossfader|parameter/.test(w[1])));
    DJMT1.mixerA(0, 85, 0, 0xB0);
    check("... with SHIFT it is the same fader", thrownAt().join() === "0");
    DJMT1.mixerA(0, 21, 127, 0xB0);
    // Which end of it is whose has not been measured, and a loop that starts silent is the worst.
    DJMT1.mixerA(0, 23, 0, 0xB0);
    DJMT1.mixerA(0, 24, 0, 0xB0);
    check("... the crossfader is not asked", thrownAt().join() === "1" && !/crossfader/i.test(src.slice(src.indexOf("DJMT1.BANKS"), src.indexOf("DJMT1.bank = "))));
    DJMT1.mixerB(0, 22, 0, 0xB0);
    DJMT1.mixerB(0, 21, 0, 0xB0);
    check("... the other channel's fader does nothing here", thrownAt().join() === "1" && DJMT1.mixerLevel(1) === 0);
    isComing(3);
    check("a second loop blinks as well", blinks(2) && timers.length === 1);
    set(S3, { pregain: 0.01, wax_loop: 4, track_loaded: 1 });
    set(S3, { play: 1 });
    set(G, { wax_throwing: 0, wax_thrown: 3, wax_loop_state: 5 });
    check("... until it is there", !blinks(2) && leds[A.samplerPads[2]] === 0x7F && timers.length === 0);
    tap(press3);
    check("... thrown when it was not to be heard, a press on the button is to hear it", values[key(S3, "pregain")] === 1);
    thru(0);
    set(G, { track_loaded: 0, wax_loop_state: 0, wax_can_throw: 0 });
}

// Which of its four messages a button sends as it is let go of depends on SHIFT and SELECT at that
// moment. Whichever it is, what the button was holding down ends, once.
if (DJMT1.wax) {
    const on = (g, all) => Object.keys(all).forEach((k) => engine.setValue(g, k, all[k]));
    const s2 = A.samplers[1];
    on(G, { track_loaded: 1, passthrough: 0, wax_throwing: 0, wax_can_throw: 0, wax_loop_state: 0 });
    for (let n = 1; n <= 8; n++) { engine.setValue(G, "hotcue_" + n + "_status", 1); }
    if (!noTake) { engine.setValue("[Wax]", "take", 0); }
    on("[Wax]", { throw: 1, enabled: 1 });
    on(s2, { track_loaded: 1, play: 0, wax_loop: 16, pregain: 1 });
    DJMT1.bank[0] = 0;
    DJMT1.rollSet[0] = 0;
    const messages = {
        "hot cue": ["hotcueA2", A.hotcues[1]],
        "hot cue with SHIFT": ["hotcueA2Clear", A.hotcues[1] + 64],
        "sampler": ["samplerA2", A.samplerPads[1]],
        "sampler with SHIFT": ["samplerA2Eject", A.samplerPads[1] + 64],
    };
    const say = (what, v) => DJMT1[messages[what][0]](0, messages[what][1], v, 0x90);
    const ends = (what, press, end, meanwhile) => {
        for (const how of Object.keys(messages)) {
            const mode = values[key(SKIN, "pad_mode")] || 0;
            say(press, 127);
            meanwhile();
            writes.length = 0;
            say(how, 0);
            const said = writes.filter((w) => w[0] !== SKIN).map((w) => w.join("")).join();
            say(how, 0);
            check(what + " ends when its button is let go of as " + how + ", and once (" + said + ")",
                said === end && writes.filter((w) => w[0] !== SKIN).length === end.split(",").length);
            engine.setValue(SKIN, "pad_mode", mode);
        }
    };
    const nothing = () => {};
    for (const [mode, name] of [[0, "samplers"], [1, "cue loops"], [2, "loop rolls"]]) {
        engine.setValue(SKIN, "pad_mode", mode);
        ends("a hot cue that is held (SELECT leads to the " + name + ")", "hot cue", G + "hotcue_2_activate0", nothing);
    }
    ends("a loop roll", "sampler", G + "beatlooproll_0.25_activate0", nothing);
    engine.setValue(SKIN, "pad_mode", 0);
    DJMT1.samplerHoldA(0, A.samplerModeLed, 127);
    check("ACTIVE is lit", DJMT1.samplerHold[0] === true);
    ends("a loop that sounds while its button is held", "sampler", s2 + "play0," + s2 + "cue_gotoandstop1", nothing);
    ends("... also if the buttons are for something else by then,", "sampler", s2 + "play0," + s2 + "cue_gotoandstop1",
        () => engine.setValue(SKIN, "pad_mode", 1));
    DJMT1.samplerHoldA(0, A.samplerModeLed, 127);
    check("ACTIVE is off again", DJMT1.samplerHold[0] === false);
    on(s2, { track_loaded: 0, wax_loop: 0 });
}

// An older Mixxx, whose pads cannot take from the record: all that is above went as ever, and its
// log is not filled with questions for what it does not have.
if (DJMT1.wax && noTake) {
    engine.setValue("[Wax]", "enabled", 1);
    engine.setValue("[Wax]", "throw", 1);
    for (const thru of [1, 0]) {
        engine.setValue(G, "track_loaded", 1);
        engine.setValue(G, "passthrough", thru);
        for (const n of [1, 0]) {
            engine.setValue(G, "wax_throwing", n);
            for (let pad = 0; pad < 4; pad++) {
                DJMT1.samplerPress(0, pad, 127);
                DJMT1.samplerPress(0, pad, 0);
                DJMT1.samplerEject(0, pad, 127);
                DJMT1.samplerEject(0, pad, 0);
            }
        }
        for (const cc of [13, 21, 77, 85]) { DJMT1.mixerA(0, cc, 90, 0xB0); }
        DJMT1.phonesA(0, 47, 127, 0x90);
        DJMT1.samplerPress(0, 0, 127);
        DJMT1.samplerPress(0, 0, 0);
        DJMT1.phonesA(0, 47, 0, 0x90);
        DJMT1.tapA(0, 111, 0, 0x90);
        DJMT1.samplerHoldA(0, A.samplerModeLed, 127);
        DJMT1.selectA(0, 25, 127);
        DJMT1.selectA(0, 25, 0);
    }
    DJMT1.shutdownBanks();
    check("a Mixxx whose pads do not take is asked for that once, as the mapping starts (" + complaints.join(" ") + ")",
        complaints.join() === "[Wax],take");
    check("... and is told nothing that it does not know (" + unheard.join(" ") + ")", unheard.length === 0);
}

// With "pads take" on, the samplers' buttons only say that they are pressed, and when they are let
// go of. What comes of it, and what their lights show, is Mixxx's.
if (DJMT1.wax && !noTake) {
    const GB = B.group;
    const set = (g, all) => Object.keys(all).forEach((k) => engine.setValue(g, k, all[k]));
    const all = () => writes.map((w) => w[0] + w[1] + w[2]).join();
    const did = (fn) => {
        writes.length = 0;
        fn();
        return all();
    };
    // Which lights the mixer is sent something for.
    const painted = (fn) => {
        Object.keys(leds).forEach((note) => { delete leds[note]; });
        fn();
        return Object.keys(leds).map(Number).sort((a, b) => a - b).join();
    };
    // The four messages that one button of the mixer has: hot cues and SELECT's second layer, each
    // without and with SHIFT.
    const buttonOf = (d, n) => {
        const say = (name, note) => (v, status) => DJMT1[name](0, note, v, status || 0x90);
        return {
            s: d.samplers[n - 1],
            light: () => leds[d.samplerPads[n - 1]],
            pad: say("sampler" + d.deck + n, d.samplerPads[n - 1]),
            padShift: say("sampler" + d.deck + n + "Eject", d.samplerPads[n - 1] + 64),
            cue: say("hotcue" + d.deck + n, d.hotcues[n - 1]),
            cueShift: say("hotcue" + d.deck + n + "Clear", d.hotcues[n - 1] + 64),
        };
    };
    const ofA = [1, 2, 3, 4].map((n) => buttonOf(A, n));
    const ofB = [1, 2, 3, 4].map((n) => buttonOf(B, n));
    const eight = ofA.concat(ofB);
    const [b1, b2, b3] = ofA;
    const tap = (b) => { b.pad(127); b.pad(0); };
    const nothingIn = { track_loaded: 0, play: 0, wax_loop: 0, pregain: 1 };
    const aLoop = { track_loaded: 1, play: 0, wax_loop: 16, pregain: 1 };
    const aSample = { track_loaded: 1, play: 0, wax_loop: 0, pregain: 1 };
    const quiet = { wax_throwing: 0, wax_can_throw: 0, wax_loop_state: 0 };
    const thru = (on) => [G, GB].forEach((g) => set(g, { track_loaded: 1, passthrough: on, wax_can_loop: on, wax_can_count: on }));
    // SHIFT + ACTIVE in hot cue mode: this is the 1.
    const thisIsTheOne = (deck, v, status) => DJMT1["downbeat" + deck](0, deck === "A" ? 107 : 109, v, status || 0x90);

    engine.setValue(SKIN, "pad_mode", 0);
    eight.forEach((b) => set(b.s, nothingIn));
    [G, GB].forEach((g) => set(g, quiet));
    set("[Wax]", { take: 1, throw: 1, enabled: 1 });

    for (const [what, sampler, deck, on] of [
        ["empty", nothingIn, quiet, 1],
        ["empty, while the deck loops", nothingIn, { wax_loop_state: 2, wax_can_throw: 1 }, 1],
        ["empty, and the loop cannot be thrown yet", nothingIn, { wax_loop_state: 1, wax_can_throw: 0 }, 1],
        ["with a loop", aLoop, quiet, 1],
        ["with a loop that plays", { play: 1 }, quiet, 1],
        ["with a loop that plays and is turned down to nothing", { pregain: 0 }, quiet, 1],
        ["with a sample", aSample, quiet, 0],
        ["with a sample that plays", { play: 1 }, quiet, 0],
        ["empty, on a deck that is not on thru", nothingIn, quiet, 0],
    ]) {
        thru(on);
        [G, GB].forEach((g) => set(g, deck));
        eight.forEach((b) => set(b.s, sampler));
        check("pads take: one that is " + what + " says that it is pressed, and that it is let go of",
            eight.every((b) => did(() => b.pad(127)) === b.s + "wax_pad1" && did(() => b.pad(0)) === b.s + "wax_pad0"));
        check("... SHIFT + button as well, for that is held until it is empty", eight.every((b) =>
            did(() => b.padShift(127)) === b.s + "wax_pad_shift1" && did(() => b.padShift(0)) === b.s + "wax_pad_shift0"));
    }
    eight.forEach((b) => set(b.s, nothingIn));
    thru(1);
    set(G, { wax_throwing: 2 });
    const tapShift = (b) => { b.padShift(127); b.padShift(0); };
    const shiftTold = (b) => b.s + "wax_pad_shift1," + b.s + "wax_pad_shift0";
    check("... one that a loop is on its way to, too", did(() => tap(b2)) === b2.s + "wax_pad1," + b2.s + "wax_pad0"
        && did(() => tapShift(b2)) === shiftTold(b2));
    set(G, { wax_throwing: 0 });
    check("... SHIFT let go of before the button is no other press, and ends with it", did(() => { b2.padShift(127); b2.pad(0); })
        === shiftTold(b2));
    check("... SHIFT pressed while it is held changes nothing until the next press", did(() => { b2.pad(127); b2.padShift(0); })
        === b2.s + "wax_pad1," + b2.s + "wax_pad0");
    check("... two at once are two", did(() => { b1.pad(127); b3.pad(127); b1.pad(0); b3.pad(0); })
        === b1.s + "wax_pad1," + b3.s + "wax_pad1," + b1.s + "wax_pad0," + b3.s + "wax_pad0");
    b1.pad(127);
    check("... should the mixer's word that it was let go of have got lost, the next press is one still",
        did(() => b1.pad(127)) === b1.s + "wax_pad0," + b1.s + "wax_pad1");
    b1.pad(0);

    // Whatever has become of it, of SHIFT, SELECT, ACTIVE and the options until it is let go of.
    const none = () => {};
    const active = () => DJMT1.samplerHoldA(0, A.samplerModeLed, 127);
    for (const [how, meanwhile, letGo, after] of [
        ["as it was pressed", none, "pad", none],
        ["with SHIFT", none, "padShift", none],
        ["after SELECT", none, "cue", none],
        ["after SELECT, with SHIFT", none, "cueShift", none],
        ["after ACTIVE", active, "pad", active],
        ["after ACTIVE, with a loop in it by now", () => { active(); set(b2.s, aLoop); }, "pad", active],
        ["after ACTIVE and SELECT, with a loop in it by now", () => { active(); set(b2.s, aLoop); }, "cue", active],
        ["with a loop in it that plays by now", () => { set(b2.s, aLoop); set(b2.s, { play: 1 }); }, "pad", none],
        ["when the buttons are for cue loops", () => set(SKIN, { pad_mode: 1 }), "pad", () => set(SKIN, { pad_mode: 0 })],
        ["when they are for loop rolls, with SHIFT", () => set(SKIN, { pad_mode: 2 }), "padShift", () => set(SKIN, { pad_mode: 0 })],
        ["when pads do not take any more", () => set("[Wax]", { take: 0 }), "pad", () => set("[Wax]", { take: 1 })],
        ["when pads do not take any more, after SELECT", () => set("[Wax]", { enabled: 0 }), "cue", () => set("[Wax]", { enabled: 1 })],
        ["when thru is off", () => thru(0), "cue", () => thru(1)],
    ]) {
        for (const [press, name] of [["pad", "wax_pad"], ["padShift", "wax_pad_shift"]]) {
            b2[press](127);
            meanwhile();
            const said = did(() => { b2[letGo](0); b2[letGo](0); });
            after();
            set(b2.s, nothingIn);
            check("... " + press + " let go of " + how + ": the sampler that was told of the press is told, and once (" + said + ")", said === b2.s + name + "0");
        }
    }
    b2.pad(127);
    check("... a note-off lets go of it, whatever its velocity", did(() => b2.pad(0x40, 0x80)) === b2.s + "wax_pad0");
    b1.pad(127);
    b3.pad(127);
    const pressed = (fn) => did(fn).split(",").filter((c) => /wax_pad/.test(c)).join();
    check("... the mapping ends while two are held: they are let go of", pressed(() => DJMT1.shutdownBanks()) === b1.s + "wax_pad0," + b3.s + "wax_pad0");
    check("... once", pressed(() => { DJMT1.shutdownBanks(); b1.pad(0); b3.pad(0); }) === "");
    set(G, { wax_can_slice: 1 });
    check("... in hot cue mode the same button is still the loop's beat", did(() => { b2.cue(127); b2.pad(0); }) === G + "wax_slice_21," + G + "wax_slice_20");
    set(G, { wax_can_slice: 0 });
    for (const mode of [1, 2]) {
        engine.setValue(SKIN, "pad_mode", mode);
        thru(0);
        const said = did(() => { tap(b1); b1.padShift(127); });
        check("... for " + ["cue loops", "loop rolls"][mode - 1] + " they are the track's, as ever", !/wax_pad/.test(said) && said.length > 0);
        thru(1);
    }
    engine.setValue(SKIN, "pad_mode", 0);

    // ACTIVE lit: what is in there sounds for as long as the button is held.
    check("ACTIVE is off to begin with", DJMT1.samplerHold[0] === false);
    active();
    set(b1.s, nothingIn);
    set(b2.s, aLoop);
    set(b3.s, aSample);
    check("ACTIVE lit: a loop sounds for as long as its button is held", did(() => b2.pad(127)) === b2.s + "cue_gotoandplay1"
        && did(() => b2.pad(0)) === b2.s + "play0," + b2.s + "cue_gotoandstop1");
    check("... a sample too", did(() => tap(b3)) === b3.s + "cue_gotoandplay1," + b3.s + "play0," + b3.s + "playposition0");
    check("... also if SHIFT is pressed before it is let go of", did(() => { b2.pad(127); b2.padShift(0); })
        === b2.s + "cue_gotoandplay1," + b2.s + "play0," + b2.s + "cue_gotoandstop1");
    check("... or ACTIVE", did(() => { b2.pad(127); active(); b2.pad(0); active(); })
        === b2.s + "cue_gotoandplay1," + b2.s + "play0," + b2.s + "cue_gotoandstop1");
    set(b2.s, { pregain: 0 });
    check("... turned down to nothing it is to be heard", did(() => tap(b2)).startsWith(b2.s + "pregain"));
    check("... an empty one takes", did(() => b1.pad(127)) === b1.s + "wax_pad1");
    set(b1.s, aLoop);
    check("... and letting go of it does not stop what has come", did(() => b1.pad(0)) === b1.s + "wax_pad0");
    check("... from then on it sounds while it is held", did(() => b1.pad(127)) === b1.s + "cue_gotoandplay1");
    b1.pad(0);
    check("... SHIFT + button is what it is without ACTIVE", did(() => tapShift(b2)) === shiftTold(b2));
    set(b2.s, { wax_pad_lamp: 1 });
    const lampOn = b2.light();
    set(b2.s, { wax_pad_lamp: 0 });
    check("... and its light is Mixxx's there as well", lampOn === 0x7F && b2.light() === 0);
    active();
    set(b2.s, { pregain: 1 });
    check("ACTIVE off: a press is Mixxx's again", did(() => tap(b2)) === b2.s + "wax_pad1," + b2.s + "wax_pad0");

    // Held, a button leads to the parts of its loop: from then on the four stand for those. That is
    // Mixxx's doing too; what is left for the mapping is to lead back.
    const parts = (g) => values[key(g, "wax_parts_of")];
    const select = (deck) => { DJMT1["select" + deck](0, deck === "A" ? 25 : 26, 127); DJMT1["select" + deck](0, deck === "A" ? 25 : 26, 0); };
    const back = G + "wax_parts_of0";
    eight.forEach((b) => set(b.s, aLoop));
    check("SELECT has something to do", typeof DJMT1.selectA === "function" && typeof DJMT1.selectB === "function");
    tap(b1);
    check("nothing is open: SELECT says nothing, there and back", did(() => { select("A"); select("A"); }) === "");
    set(G, { wax_parts_of: 1 });
    set(GB, { wax_parts_of: 6 });
    check("the parts of a loop are open: the buttons say that they are pressed, and let go of", did(() => tap(b3)) === b3.s + "wax_pad1," + b3.s + "wax_pad0");
    check("... SELECT leads back", did(() => select("A")) === back && parts(G) === 0);
    check("... and the other deck's stay open", parts(GB) === 6);
    select("A");
    select("A");        // the mixer is at its hot cues, and so are the buttons
    set(G, { wax_parts_of: 2 });
    check("... opened on the screen while the mixer's are hot cues, they stay open as SELECT leads to them", did(() => select("A")) === "" && parts(G) === 2);
    check("... and once more leads back", did(() => select("A")) === back);
    select("A");
    set(G, { wax_parts_of: 2 });
    b1.pad(0);
    check("... which of the two the mixer is at, each of its messages says: the samplers", did(() => select("A")) === back);
    const atHotCues = () => { tap(b1); select("A"); };      // for it says so: one of the samplers' first
    atHotCues();
    set(G, { wax_parts_of: 2 });
    b1.cue(0);
    check("... the hot cues", did(() => select("A")) === "");
    b1.cueShift(0);
    check("... also with SHIFT", did(() => select("A")) === "");
    b1.padShift(0);
    check("... the samplers with SHIFT", did(() => select("A")) === back);
    atHotCues();
    DJMT1.bankA(0, A.bankLed, 0);
    set(G, { wax_parts_of: 2 });
    check("... and by ACTIVE, the hot cues", did(() => select("A")) === "");
    DJMT1.samplerHoldA(0, A.samplerModeLed, 0);
    check("... and the samplers", did(() => select("A")) === back);
    tap(b1);

    // It leads to where they came from, the loops, and not past them to the hot cues. But the mixer
    // goes there by itself, and nobody can tell it not to. So from then on what it says from there is
    // about the loops, until SELECT brings it back to them.
    const openedAndLeft = () => { tap(b1); set(G, { wax_parts_of: 2 }); select("A"); };
    const cueTap = (b) => { b.cue(127); b.cue(0); };
    const told = (b) => b.s + "wax_pad1," + b.s + "wax_pad0";
    const light = (on) => (on ? 0x7F : 0);
    eight.forEach((b) => set(b.s, aLoop));
    thru(1);
    set(G, { wax_count: 3 });
    openedAndLeft();
    check("SELECT out of the parts is back at the loops, though the mixer is at its hot cues: a press is the loop's", did(() => cueTap(b2)) === told(b2));
    check("... SHIFT + button too", did(() => { b2.cueShift(127); b2.cueShift(0); }) === shiftTold(b2));
    check("... ACTIVE is theirs", did(() => { DJMT1.bankA(0, A.bankLed, 127); DJMT1.bankA(0, A.bankLed, 0); }) === "" && DJMT1.samplerHold[0] === true && DJMT1.bank[0] === 0
        && leds[A.bankLed] === 0x7F);
    DJMT1.bankA(0, A.bankLed, 127);
    check("... and off", DJMT1.samplerHold[0] === false && leds[A.bankLed] === 0);
    check("... SHIFT + AUTO LOOP is how loud they are", did(() => DJMT1.auto_loop_a_shift(0, 73, 1, 0xB0, G)) !== ""
        && writes.map((w) => w[0] + w[1]).join() === A.samplers.map((s) => s + "pregain").join());
    thru(0);
    check("... and its push as loud as they were", did(() => DJMT1.auto_loop_a_push_shift(0, 85, 127, 0x90, G)) === A.samplers.map((s) => s + "pregain1").join());
    thru(1);
    check("... the other deck's are its own", did(() => cueTap(ofB[1])) === GB + "wax_count_set2");
    for (const on of [1, 0]) {
        ofA.forEach((b) => set(b.s, { wax_pad_lamp: on }));
        check("... the lights that one sees are the loops' as well, " + (on ? "on" : "off"), A.hotcues.every((note) => leds[note] === light(on)) && ofA.every((b) => b.light() === light(on)));
    }
    check("... and not the record's beat", painted(() => { set(G, { wax_count: 1 }); set(G, { wax_count: 4 }); }) === (A.cueLed === null ? "" : String(A.cueLed)));
    set(G, { wax_parts_of: 2 });
    check("... one that is held there opens its parts again, and SELECT leads back again", did(() => select("A")) === back);
    check("... with that the mixer is at the samplers': they are the loops'", did(() => tap(b2)) === told(b2));
    check("... and the other lights are the beat's again", A.hotcues.every((note, n) => leds[note] === light(n === 3)));
    check("... the next one leads to the hot cues", did(() => { select("A"); cueTap(b2); }) === G + "wax_count_set2");
    openedAndLeft();
    check("SELECT twice: still the loops, and the mixer is at them too", did(() => select("A")) === "" && did(() => tap(b2)) === told(b2)
        && A.hotcues.every((note, n) => leds[note] === light(n === 3)));
    check("... and three times: the hot cues", did(() => { select("A"); cueTap(b2); }) === G + "wax_count_set2");
    openedAndLeft();
    b1.pad(127);
    b1.pad(0);
    check("... a message of the samplers' says that it is there again, whatever has been missed", did(() => { select("A"); cueTap(b2); }) === G + "wax_count_set2");
    openedAndLeft();
    b2.cue(127);
    check("... what is pressed there and let go of elsewhere is let go of", did(() => { select("A"); b2.pad(0); }) === b2.s + "wax_pad0");
    for (const [what, off, on] of [
        ["for cue loops", () => set(SKIN, { pad_mode: 1 }), () => set(SKIN, { pad_mode: 0 })],
        ["for samples only", () => set("[Wax]", { take: 0 }), () => set("[Wax]", { take: 1 })],
    ]) {
        openedAndLeft();
        off();
        check("... switched to " + what + " meanwhile: the hot cues are the hot cues", did(() => cueTap(b2)) === G + "wax_count_set2"
            && A.hotcues.every((note, n) => leds[note] === light(n === 3)));
        on();
        check("... and back: they still are", did(() => cueTap(b2)) === G + "wax_count_set2");
    }
    thru(0);
    tap(b1);

    // A button that sticks is pressed twice, with one finger: the second one came 4 to 44 ms after the
    // first was let go of. Nobody's finger was faster than 63.
    const at = (ms, fn) => { clock.step = 0; clock.now += ms; fn(); clock.step = 70; };
    const sticky = (gap, second = "pad", b = b2) => did(() => {
        at(500, () => b.pad(127));
        at(90, () => b.pad(0));
        at(gap, () => b[second](127));
        at(70, () => b[second](0));
    });
    check("a button that sticks is one press", sticky(4) === told(b2) && sticky(44) === told(b2));
    check("... as fast as a finger is it is two", sticky(63) === told(b2) + "," + told(b2));
    check("... also if SHIFT has come in between, or SELECT", sticky(20, "padShift") === told(b2) && sticky(20, "cue") === told(b2) && sticky(20, "cueShift") === told(b2));
    b2.pad(127); b2.pad(0);
    check("... three times as well", did(() => {
        at(500, () => b2.pad(127)); at(90, () => b2.pad(0));
        at(10, () => b2.pad(127)); at(5, () => b2.pad(0));
        at(40, () => b2.pad(127)); at(60, () => b2.pad(0));
    }) === told(b2));
    check("... two buttons are two", did(() => {
        at(500, () => b2.pad(127)); at(90, () => b2.pad(0));
        at(10, () => b3.pad(127)); at(60, () => b3.pad(0));
        at(10, () => ofB[1].pad(127)); at(60, () => ofB[1].pad(0));
    }) === [b2, b3, ofB[1]].map(told).join());
    check("... and the next press is one", did(() => tap(b2)) === told(b2));
    // Also where the samplers' buttons take nothing: a loop that a hot cue button has kept would be let
    // go of by the second one.
    thru(1);
    set(G, { wax_can_cue: 1 });
    const cues = () => writes.filter((w) => w[1].startsWith("wax_cue_")).map((w) => w[1] + " " + w[2]).join();
    for (const take of [1, 0]) {
        set("[Wax]", { take });
        writes.length = 0;
        at(500, () => b2.cue(127)); at(90, () => b2.cue(0));
        at(20, () => b2.cue(127)); at(60, () => b2.cue(0));
        check("... and so it is on a hot cue button, the samplers' " + (take ? "taking" : "not") + " loops",
            cues() === "wax_cue_2 1,wax_cue_2 0");
        writes.length = 0;
        at(500, () => b2.cue(127)); at(300, () => b2.cue(127)); at(60, () => b2.cue(0));
        check("... if nobody has heard that it was let go of, the next press is one all the same",
            cues() === "wax_cue_2 1,wax_cue_2 0,wax_cue_2 1,wax_cue_2 0");
    }
    set("[Wax]", { take: 1 });
    set(G, { wax_can_cue: 0 });
    thru(0);
    thru(1);
    check("... so it is for the hot cues", did(() => {
        at(500, () => b2.cue(127)); at(90, () => b2.cue(0));
        at(30, () => b2.cue(127)); at(60, () => b2.cue(0));
    }) === G + "wax_count_set2");
    thru(0);
    tap(b1);

    set(G, { wax_parts_of: 3 });
    const holdLight = () => leds[A.samplerModeLed];
    check("ACTIVE leads back as well, and is not switched by that", did(() => { active(); DJMT1.samplerHoldA(0, A.samplerModeLed, 0); }) === back
        && DJMT1.samplerHold[0] === false && holdLight() === 0);
    active();
    check("... after that it is ACTIVE again", DJMT1.samplerHold[0] === true && holdLight() === 0x7F);
    set(G, { wax_parts_of: 3 });
    check("... lit, the buttons are the parts' all the same", did(() => tap(b2)) === b2.s + "wax_pad1," + b2.s + "wax_pad0"
        && did(() => tapShift(b2)) === shiftTold(b2));
    check("... and lit it stays as it leads back", did(active) === back && DJMT1.samplerHold[0] === true && holdLight() === 0x7F);
    check("... back there a loop sounds while its button is held", did(() => b2.pad(127)) === b2.s + "cue_gotoandplay1");
    set(G, { wax_parts_of: 3 });
    check("... one that was held down for that is let go of like any other", did(() => b2.pad(0)) === b2.s + "play0," + b2.s + "cue_gotoandstop1");
    check("... the other deck's ACTIVE is its own", did(() => DJMT1.samplerHoldB(0, B.samplerModeLed, 127)) === GB + "wax_parts_of0" && parts(G) === 3);
    set(G, { wax_parts_of: 0 });
    active();
    for (const [what, off, on] of [
        ["for cue loops", () => set(SKIN, { pad_mode: 1 }), () => set(SKIN, { pad_mode: 0 })],
        ["for loop rolls", () => set(SKIN, { pad_mode: 2 }), () => set(SKIN, { pad_mode: 0 })],
        ["for samples only", () => set("[Wax]", { take: 0 }), () => set("[Wax]", { take: 1 })],
    ]) {
        tap(b1);
        off();
        set(G, { wax_parts_of: 1 });
        check("the buttons are " + what + ": neither SELECT nor ACTIVE is about parts", !/wax_parts_of/.test(did(() => { select("A"); select("A"); active(); active(); })));
        on();
        set(G, { wax_parts_of: 0 });
    }
    check("... and ACTIVE is off again", DJMT1.samplerHold[0] === false);

    // The lights.
    const lamps = (g, on) => g.forEach((b) => set(b.s, { wax_pad_lamp: on }));
    eight.forEach((b) => set(b.s, aLoop));
    lamps(eight, 0);
    check("the light is the one that Mixxx has for it: off, though it holds a loop", eight.every((b) => b.light() === 0));
    lamps(eight, 1);
    check("... on", eight.every((b) => b.light() === 0x7F));
    eight.forEach((b) => set(b.s, nothingIn));
    check("... on, though it is empty", eight.every((b) => b.light() === 0x7F));
    check("... each by itself, and nothing else is painted for it",
        eight.every((b, i) => painted(() => lamps([b], 0)) === String(DJMT1.BANKS[i >> 2].samplerPads[i % 4])));
    set(G, { wax_throwing: 2 });
    check("... nothing blinks by the mapping's own clock", timers.length === 0 && b2.light() === 0);
    set(b2.s, { wax_pad_lamp: 1 });
    tick();
    check("... only as Mixxx says", b2.light() === 0x7F);
    set("[Wax]", { take: 0 });
    check("pads take is switched off while a loop is on its way: the button blinks by itself, as ever", timers.length === 1);
    const seen = [0, 1, 2, 3].map(() => { tick(); return b2.light(); });
    check("... on and off", seen.join() === "0,127,0,127" || seen.join() === "127,0,127,0");
    set("[Wax]", { take: 1 });
    set(b2.s, { wax_pad_lamp: 0 });
    tick();
    check("... and on: the light is Mixxx's again", timers.length === 0 && b2.light() === 0);
    set(G, { wax_throwing: 0 });
    for (const mode of [1, 2]) {
        engine.setValue(SKIN, "pad_mode", mode);
        check("for " + ["cue loops", "loop rolls"][mode - 1] + " the lights are not the samplers'", painted(() => { lamps(eight, 1); lamps(eight, 0); }) === "");
    }
    lamps([b1], 1);
    engine.setValue(SKIN, "pad_mode", 0);
    check("... and when they are, they are as Mixxx has them by then", b1.light() === 0x7F && b2.light() === 0);

    // The switch, and the two it needs: at any time.
    eight.forEach((b) => set(b.s, aLoop));
    lamps(eight, 0);
    set(b1.s, nothingIn);
    set(ofB[0].s, nothingIn);
    for (const k of ["take", "throw", "enabled"]) {
        set("[Wax]", { [k]: 0 });
        check("[Wax]," + k + " off: the lights say what holds something, at once and on both decks",
            eight.every((b) => b.light() === (b === b1 || b === ofB[0] ? 0 : 0x7F)));
        check("... whatever Mixxx's lamps do", painted(() => { lamps(eight, 1); lamps(eight, 0); }) === "");
        check("... an empty button loads the selected track", did(() => tap(b1)) === b1.s + "LoadSelectedTrack1");
        check("... one with a loop plays it", did(() => tap(b2)) === b2.s + "cue_gotoandplay1");
        check("... SHIFT + button takes it out", did(() => b2.padShift(127)) === b2.s + "eject1," + b2.s + "eject0");
        b1.pad(127);
        set("[Wax]", { [k]: 1 });
        check("... on again: the lights are Mixxx's, at once and on both decks", eight.every((b) => b.light() === 0));
        check("... and a button that was pressed before that is let go of like any other", did(() => b1.pad(0)) === "");
        check("... the next press is Mixxx's", did(() => tap(b1)) === b1.s + "wax_pad1," + b1.s + "wax_pad0");
    }
    set("[Wax]", { take: 0 });
    check("while it is off, the other two change nothing", painted(() => { set("[Wax]", { throw: 0 }); set("[Wax]", { throw: 1, enabled: 0 }); set("[Wax]", { enabled: 1 }); }) === "");
    active();
    b2.pad(127);
    set("[Wax]", { take: 1 });
    check("held down to play as it is switched on: it plays until it is let go of", did(() => b2.pad(0)) === b2.s + "play0," + b2.s + "cue_gotoandstop1");
    active();

    // What the channel's TRIM and fader do, for how loud a pad is to be: whether pads take or not.
    for (const take of [1, 0]) {
        set("[Wax]", { take });
        const moved = (fn) => { did(fn); return writes.length === 1 ? writes[0] : [all()]; };
        const says = (fn, g, k, from, to) => { const [wg, wk, v] = moved(fn); return wg === g && wk === k && v >= from && v <= to; };
        const which = take ? "pads take: " : "they do not: ";
        check(which + "the channel's fader is told to Mixxx, up", says(() => DJMT1.mixerA(0, 21, 127, 0xB0), G, "wax_mixer_fader", 1, 1));
        check("... half way", says(() => DJMT1.mixerA(0, 21, 64, 0xB0), G, "wax_mixer_fader", 0.1, 0.6));
        check("... as it is used for a loop that is thrown", DJMT1.mixerLevel(0) === values[key(G, "wax_mixer_fader")]);
        check("... down, with SHIFT", says(() => DJMT1.mixerA(0, 85, 0, 0xB0), G, "wax_mixer_fader", 0, 0));
        check("... TRIM, in the middle", says(() => DJMT1.mixerA(0, 13, 64, 0xB0), G, "wax_mixer_trim", 1, 1));
        check("... up, as a factor", says(() => DJMT1.mixerA(0, 13, 127, 0xB0), G, "wax_mixer_trim", 2.8, 2.85));
        check("... down, with SHIFT", says(() => DJMT1.mixerA(0, 77, 0, 0xB0), G, "wax_mixer_trim", 0, 0));
        check("... those of the other channel are the other deck's", says(() => DJMT1.mixerB(0, 22, 127, 0xB0), GB, "wax_mixer_fader", 1, 1)
            && says(() => DJMT1.mixerB(0, 14, 64, 0xB0), GB, "wax_mixer_trim", 1, 1));
        check("... and nothing else of the mixer is", did(() => { for (const cc of [14, 15, 17, 19, 22, 23, 24]) { DJMT1.mixerA(0, cc, 50, 0xB0); } }) === "");
        DJMT1.mixerA(0, 13, 64, 0xB0);
        DJMT1.mixerA(0, 21, 127, 0xB0);
    }

    // The headphone CUE of a channel, held: then the buttons are for listening. Mixxx does that, and
    // is told that it is held. The mixer turns its own CUE on and off with every press.
    set("[Wax]", { take: 1, listen: 1 });
    eight.forEach((b) => set(b.s, aLoop));
    for (const [deck, g, note] of [["A", G, 47], ["B", GB, 48]]) {
        const phones = (v, status) => DJMT1["phones" + deck](0, note, v, status || 0x90);
        set(g, { pfl: 0, wax_listen: 0 });
        check("deck " + deck + ": its headphone CUE goes on in Mixxx as ever, and is held", did(() => phones(127)) === g + "pfl1," + g + "wax_listen1");
        check("... with it held, a pad says no more than that it is pressed", did(() => tap(b2)) === b2.s + "wax_pad1," + b2.s + "wax_pad0");
        check("... and then let go of", did(() => phones(0)) === g + "wax_listen0");
        check("... pressed again it goes off", did(() => phones(127)) === g + "pfl0," + g + "wax_listen1");
        check("... a note-off is a release too", did(() => phones(0x40, 0x80)) === g + "wax_listen0");
        phones(127);
        check("... and so is the one of SHIFT + CUE", did(() => DJMT1["tap" + deck](0, note + 64, 0, 0x90)).split(",").includes(g + "wax_listen0"));
        check("... SHIFT + CUE itself is none", !did(() => { DJMT1["tap" + deck](0, note + 64, 127, 0x90); }).includes("wax_listen1"));
    }
    active();
    check("with ACTIVE lit a pad plays for as long as it is held", did(() => b1.pad(127)).includes(b1.s + "cue_gotoandplay1"));
    b1.pad(0);
    DJMT1.phonesB(0, 48, 127, 0x90);
    check("... but not with a headphone CUE held: that is for listening as well", did(() => tap(b1)) === b1.s + "wax_pad1," + b1.s + "wax_pad0");
    set("[Wax]", { listen: 0 });
    check("... unless that is switched off", did(() => b1.pad(127)).includes(b1.s + "cue_gotoandplay1"));
    b1.pad(0);
    set("[Wax]", { listen: 1 });
    DJMT1.phonesB(0, 48, 0, 0x90);
    check("... nor after it was let go of", did(() => b1.pad(127)).includes(b1.s + "cue_gotoandplay1"));
    b1.pad(0);
    active();

    // SHIFT + AUTO LOOP and SHIFT + ACTIVE among the samplers stay what they are.
    set("[Wax]", { take: 1 });
    eight.forEach((b) => set(b.s, nothingIn));
    check("pads take: SHIFT + AUTO LOOP is how loud the deck's four are", did(() => DJMT1.auto_loop_a_sampler_shift(0, 0, 127, 0xB0, G)) !== ""
        && writes.map((w) => w[0] + w[1]).join() === A.samplers.map((s) => s + "pregain").join());
    thru(0);
    check("... and its push as loud as they were", did(() => DJMT1.auto_loop_a_push_sampler_shift(0, 0, 127, 0x90, G)) === A.samplers.map((s) => s + "pregain1").join());
    check("... SHIFT + ACTIVE is repeat", did(() => DJMT1.samplerRepeatA(0, 0, 127)) === A.samplers.map((s) => s + "repeat1").join());
    DJMT1.samplerRepeatA(0, 0, 127);

    // SHIFT + ACTIVE in hot cue mode, which did nothing: this is the 1.
    check("SHIFT + ACTIVE in hot cue mode has something to do", typeof DJMT1.downbeatA === "function" && typeof DJMT1.downbeatB === "function");
    if (DJMT1.downbeatA) {
        for (const [deck, g] of [["A", G], ["B", GB]]) {
            const press = () => { thisIsTheOne(deck, 127); thisIsTheOne(deck, 0); thisIsTheOne(deck, 0x40, 0x80); };
            thru(0);
            check("deck " + deck + ": the beat that is nearest in the track is the first of a bar, said once",
                did(press) === g + "beats_downbeat_here1," + g + "beats_downbeat_here0");
            set("[Wax]", { take: 0 });
            check("... whether pads take or not", did(press) === g + "beats_downbeat_here1," + g + "beats_downbeat_here0");
            set("[Wax]", { take: 1 });
            thru(1);
            check("... on thru it is the record's, as with CUE, and the track that is loaded is left alone", did(press) === g + "wax_count_set1");
            set(g, { wax_can_count: 0 });
            check("... or nothing, if nobody counts", did(press) === "");
            thru(0);
            set(g, { track_loaded: 0 });
            check("... nor without a track", did(press) === "");
        }
    }

    // The next start of Mixxx: it is on already.
    set(G, { wax_mixer_fader: 0 });
    set(GB, { wax_mixer_fader: 0 });
    DJMT1.phonesA(0, 47, 127, 0x90);
    DJMT1.shutdownBanks();
    check("a mapping that ends lets go of the headphone CUE", values[key(G, "wax_listen")] === 0);
    check("a mapping that ends takes back where the faders are: nobody says any more when they are moved",
        values[key(G, "wax_mixer_fader")] === -1 && values[key(GB, "wax_mixer_fader")] === -1);
    connections.length = 0;
    timers = [];
    eight.forEach((b) => set(b.s, aLoop));
    lamps(eight, 0);
    lamps([b2], 1);
    const next = load();
    set(G, { wax_mixer_fader: 0, wax_listen: 1 });
    set(GB, { wax_mixer_fader: 0.5 });
    const said = did(() => next.initBanks());
    check("... and one that starts does not take it to be held", values[key(G, "wax_listen")] === 0);
    check("a mapping that starts does not know where the mixer's faders are, and says so: one was down, for split cue",
        values[key(G, "wax_mixer_fader")] === -1 && values[key(GB, "wax_mixer_fader")] === -1);
    check("... and nothing else of the mixer, nor presses a button", !/wax_mixer_trim|wax_pad/.test(said));
    check("... and the lights are Mixxx's at once", eight.every((b) => b.light() === (b === b2 ? 0x7F : 0)));
    check("... as the presses are", did(() => { next.samplerPress(0, 0, 127); next.samplerPress(0, 0, 0); }) === b1.s + "wax_pad1," + b1.s + "wax_pad0");
}

console.log(checks + (process.exitCode ? " checks, not all passed" : " checks passed")
    + (noTake ? " (pads that do not take)" : ""));
