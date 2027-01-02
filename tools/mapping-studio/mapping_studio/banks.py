"""Bank-switched hot cues, and a sampler bank sharing the same buttons.

Two idioms that Mixxx has no declarative form for, and that a controller with
four cue buttons per deck needs if it is to reach eight hot cues:

  * A *bank* button that shifts which hot cues four buttons address. Mixxx has
    no bank concept, so the offset lives in the mapping's own state and every
    press has to be routed through script.
  * A hardware *mode* that re-addresses the same buttons. This is not state the
    mapping tracks: the firmware sends different notes, so both sets are bound
    at once and whichever arrives is the one the user is looking at. What does
    need tracking is only what Mixxx cannot represent -- whether a sampler pad
    plays while held or toggles.

LED policy. Pad lights are driven from script rather than from an <output>,
because what a pad should show depends on the bank: with cues 5-8 selected, pad
1 must follow `hotcue_5_status`, and an <output> cannot be re-pointed at
runtime. The bank button's own light is pure mapping state and has no Mixxx
control behind it at all.

The profile declares all of this under a `banks` key; nothing here is specific
to one controller beyond the numbers it reads from there.

SPDX-License-Identifier: MIT
"""


def _decks(profile):
    return ((profile.data.get("banks") or {}).get("decks")) or []


def _bank_control(deck):
    """The deck's optional `bank_control`, "[Group],key", as a JS pair or null.

    Where the mapping publishes the deck's current bank (0 = the first) for a
    skin to follow. The control belongs to the skin; see followBankControl."""
    spec = deck.get("bank_control")
    if not spec:
        return "null"
    group, sep, key = spec.partition(",")
    if not (sep and group.startswith("[") and group.endswith("]") and key):
        raise ValueError(
            f'banks: deck {deck.get("deck")}: bank_control {spec!r} is not'
            ' "[Group],key"')
    return f'["{group}", "{key}"]'


def _hex(n):
    return f"0x{n:02X}"


def _second_mode(profile):
    """The profile's optional `banks.second_mode`, validated.

    What the controller's own SAMPLER mode does with the four cue buttons,
    ACTIVE and the AUTO LOOP encoder: `modes` lists what each value of
    `control`, "[Group],key", selects. The control is the skin's; see
    followSecondMode."""
    spec = (profile.data.get("banks") or {}).get("second_mode")
    if not spec:
        return None
    group, sep, key = (spec.get("control") or "").partition(",")
    if not (sep and group.startswith("[") and group.endswith("]") and key):
        raise ValueError(
            f"banks: second_mode control {spec.get('control')!r} is not"
            ' "[Group],key"')
    modes = list(spec.get("modes") or [])
    unknown = [m for m in modes if m not in SECOND_MODES]
    if not modes or unknown or modes[0] != "sampler":
        raise ValueError(
            f"banks: second_mode modes {modes!r} must start with \"sampler\""
            f" and be some of {', '.join(SECOND_MODES)}")
    return group, key, modes


# What SAMPLER mode can be made to do.
SECOND_MODES = ("sampler", "cueloop", "looproll")


def takes(profile):
    """The profile's optional `banks.take`: sampler buttons that take from the record.

    For a Mixxx that can do that (with `thru_wax`). While its switch for it, [Wax],take, is on
    they only tell it that they are pressed; off, or in any other Mixxx, they do what they do
    without this option."""
    return bool(profile.data.get("thru_wax")
                and (profile.data.get("banks") or {}).get("take"))


def _lines_if(wanted, mark, js):
    """JS with the lines that begin with MARK, less the mark itself; without them unless WANTED."""
    return "\n".join(line.removeprefix(mark) for line in js.split("\n")
                     if wanted or not line.startswith(mark))


def _second_mode_table(profile, prefix):
    spec = _second_mode(profile)
    if spec is None:
        control, modes = "null", ["sampler"]
    else:
        group, key, modes = spec
        control = f'["{group}", "{key}"]'
    return [
        "// What the controller's SAMPLER mode does with the cue buttons:",
        "// the mode `control` selects, by index into `modes`.",
        f"{prefix}.SECOND_MODE = {{",
        f"    control: {control},",
        "    modes: [" + ", ".join(f'"{m}"' for m in modes) + "],",
        "};",
        "",
    ]


def _plain_sampler_pads(prefix):
    """The sampler buttons, for samples only. Those that take a loop too: _WAX_SAMPLERS_JS."""
    return [
        f"{prefix}.samplerPlay = function (i, pad, value) {{",
        f"    var d = {prefix}.BANKS[i];",
        "    var s = d.samplers[pad];",
        "    if (s === undefined) {",
        "        return;",
        "    }",
        '    if (engine.getValue(s, "track_loaded") === 0) {',
        "        if (value !== 0) {",
        "            // Nothing in the slot yet, so the press loads rather than",
        "            // plays, which is what the hardware's own manual promises.",
        '            engine.setValue(s, "LoadSelectedTrack", 1);',
        "        }",
        "        return;",
        "    }",
        f"    if ({prefix}.samplerHold[i]) {{",
        "        // Trigger mode: sound for exactly as long as the pad is down.",
        "        if (value !== 0) {",
        '            engine.setValue(s, "cue_gotoandplay", 1);',
        "        } else {",
        '            engine.setValue(s, "play", 0);',
        '            engine.setValue(s, "playposition", 0);',
        "        }",
        "        return;",
        "    }",
        "    if (value === 0) {",
        "        return;",
        "    }",
        '    if (engine.getValue(s, "play") > 0) {',
        '        engine.setValue(s, "play", 0);',
        '        engine.setValue(s, "playposition", 0);',
        "    } else {",
        '        engine.setValue(s, "cue_gotoandplay", 1);',
        "    }",
        "};",
        "",
        f"{prefix}.samplerEjectSlot = function (i, pad, value) {{",
        "    if (value === 0) {",
        "        return;",
        "    }",
        f"    var s = {prefix}.BANKS[i].samplers[pad];",
        "    if (s !== undefined) {",
        '        engine.setValue(s, "eject", 1);',
        '        engine.setValue(s, "eject", 0);',
        "    }",
        "};",
        "",
    ]


def _plain_sampler_repeat(prefix):
    return [
        f"{prefix}.samplerToggleRepeat = function (i, value) {{",
        "    if (value === 0) {",
        "        return;",
        "    }",
        f"    var d = {prefix}.BANKS[i];",
        '    var on = engine.getValue(d.samplers[0], "repeat") ? 0 : 1;',
        "    for (var s = 0; s < d.samplers.length; s++) {",
        '        engine.setValue(d.samplers[s], "repeat", on);',
        "    }",
        "};",
        "",
    ]


def generate(profile, prefix):
    """JS for every deck's hot cue bank and sampler bank. [] if none declared."""
    decks = _decks(profile)
    if not decks:
        return []

    out = ["// ---------------------------------------------------------------",
           "// Hot cue banks and the sampler bank behind the same buttons.",
           "// ---------------------------------------------------------------",
           ""]

    wax = bool(profile.data.get("thru_wax"))
    take = takes(profile)

    # The table the handlers read. Keeping it as data rather than baking the
    # numbers into each function means a re-export is a one-line diff.
    out.append(f"{prefix}.BANKS = [")
    for d in decks:
        out.append("    {")
        out.append(f'        deck: "{d["deck"]}", group: "{d["group"]}",')
        out.append(f'        channel: {d.get("channel", 1) - 1},')
        out.append(f'        hotcues: {list(d.get("hotcues") or [])},')
        out.append(f'        perBank: {d.get("per_bank", 4)},'
                   f' banks: {d.get("banks", 2)},')
        out.append(f'        bankLed: {d.get("bank_led", "null")},')
        samplers = d.get("samplers") or []
        out.append("        samplers: ["
                   + ", ".join(f'"{s}"' for s in samplers) + "],")
        out.append(f'        samplerPads: {list(d.get("sampler_buttons") or [])},')
        out.append(f'        samplerModeLed: {d.get("sampler_mode_led", "null")},')
        out.append(f"        bankControl: {_bank_control(d)},")
        if wax:
            out.append(f'        cueLed: {d.get("cue_led", "null")},')
            m = d.get("mixer") or {}
            out.append("        // The channel's TRIM and fader.")
            out.append("        mixer: ["
                       + ", ".join(str(m.get(k, "null")) for k in ("trim", "fader"))
                       + "],")
        out.append("    },")
    out += ["];", ""]
    out += _second_mode_table(profile, prefix)

    out += [
        "// Which four hot cues each deck's buttons currently address, and",
        "// whether its sampler pads play while held. Both are mapping state:",
        "// Mixxx has no control to read them back from. The bank is also",
        "// published to bankControl, when the profile names one and the skin",
        "// has it, so a screen showing four cues can show the same four.",
        f"{prefix}.bank = [];",
        f"{prefix}.samplerHold = [];",
        f"{prefix}.bankPublished = [];",
        "// The hot cue each pad's press started, for its release.",
        f"{prefix}.hotcueHeld = [];",
        "",
        f"{prefix}.initBanks = function () {{",
        f"    for (var i = 0; i < {prefix}.BANKS.length; i++) {{",
        f"        {prefix}.bank[i] = 0;",
        f"        {prefix}.samplerHold[i] = false;",
        f"        {prefix}.hotcueHeld[i] = [];",
        f"        {prefix}.rollSet[i] = 0;",
        f"        {prefix}.rollHeld[i] = [];",
        *([] if not profile.data.get("thru_wax") else [
            f"        {prefix}.mixer[i] = [1, 1];",
            f"        {prefix}.samplerHeld[i] = [];",
            f"        {prefix}.waxHeld[i] = [];",
            f"        {prefix}.waxLetGoAt[i] = [];",
        ]),
        *([f"        {prefix}.padHeld[i] = [];",
           f"        {prefix}.letGoAt[i] = [];",
           f"        {prefix}.sticks[i] = [];",
           f"        {prefix}.isSampler[i] = false;",
           f"        {prefix}.stays[i] = false;"] if take else []),
        f"        {prefix}.connectBank(i);",
        f"        {prefix}.paintBank(i);",
        "    }",
        f"    {prefix}.followSecondMode();",
        *([f"    {prefix}.followTake();", f"    {prefix}.forgetMixer();"] if take else []),
        *([f"    {prefix}.followSamplers();"] if wax else []),
        "};",
        "",
        "// The control is the skin's, so it exists only under a skin that",
        "// declares it, and only once that skin has loaded - which in a",
        "// QOpenGL build of Mixxx is after the controllers have started.",
        "// Connecting doubles as the test for it, so a failed connect is",
        "// retried once a second for a while, and a success publishes the",
        "// bank the deck is on by then. No control at all, and the bank stays",
        "// private to the mapping. Following the control as well as writing",
        "// it keeps the pads right if anything else ever sets it.",
        f"{prefix}.bankRetryMs = 1000;",
        f"{prefix}.bankRetries = 30;",
        "",
        f"{prefix}.connectBankControl = function (i) {{",
        f"    var d = {prefix}.BANKS[i];",
        "    var conn = engine.makeConnection(d.bankControl[0], d.bankControl[1],",
        "        function (value) {",
        "            var b = Math.round(value);",
        f"            if (b >= 0 && b < d.banks && b !== {prefix}.bank[i]) {{",
        f"                {prefix}.bank[i] = b;",
        f"                {prefix}.paintBank(i);",
        "            }",
        "        });",
        f"    {prefix}.bankPublished[i] = conn !== undefined;",
        f"    {prefix}.publishBank(i);",
        f"    return {prefix}.bankPublished[i];",
        "};",
        "",
        f"{prefix}.followBankControl = function (i) {{",
        f"    {prefix}.bankPublished[i] = false;",
        f"    if ({prefix}.BANKS[i].bankControl === null",
        f"            || {prefix}.connectBankControl(i)) {{",
        "        return;",
        "    }",
        "    var tries = 0;",
        f"    var timer = engine.beginTimer({prefix}.bankRetryMs, function () {{",
        "        tries++;",
        f"        if ({prefix}.connectBankControl(i) || tries >= {prefix}.bankRetries) {{",
        "            engine.stopTimer(timer);",
        "        }",
        "    });",
        "};",
        "",
        f"{prefix}.publishBank = function (i) {{",
        f"    var d = {prefix}.BANKS[i];",
        f"    if ({prefix}.bankPublished[i]) {{",
        f"        engine.setValue(d.bankControl[0], d.bankControl[1], {prefix}.bank[i]);",
        "    }",
        "};",
        "",
        f"{prefix}.shutdownBanks = function () {{",
        f"    for (var i = 0; i < {prefix}.BANKS.length; i++) {{",
        f"        var d = {prefix}.BANKS[i];",
        "        for (var p = 0; p < d.hotcues.length; p++) {",
        # A pad that is held now would stay held in Mixxx.
        *_let_go(profile, prefix, "            ", "p"),
        "            midi.sendShortMsg(0x90 | d.channel, d.hotcues[p], 0);",
        "        }",
        "        for (var s = 0; s < d.samplerPads.length; s++) {",
        "            midi.sendShortMsg(0x90 | d.channel, d.samplerPads[s], 0);",
        "        }",
        "        if (d.bankLed !== null) {",
        "            midi.sendShortMsg(0x90 | d.channel, d.bankLed, 0);",
        "        }",
        "        if (d.samplerModeLed !== null) {",
        "            midi.sendShortMsg(0x90 | d.channel, d.samplerModeLed, 0);",
        "        }",
        *([] if not wax else [
            "        if (d.cueLed !== null) {",
            "            midi.sendShortMsg(0x90 | d.channel, d.cueLed, 0);",
            "        }",
        ]),
        "    }",
        *([f"    {prefix}.forgetMixer();"] if take else []),
        "};",
        "",
        "// Every hot cue in every bank is watched, not just the visible four:",
        "// setting a cue in the other bank has to be true the moment the bank",
        "// is switched, not one press later.",
        f"{prefix}.connectBank = function (i) {{",
        f"    var d = {prefix}.BANKS[i];",
        "    var total = d.perBank * d.banks;",
        "    for (var n = 1; n <= total; n++) {",
        '        engine.makeConnection(d.group, "hotcue_" + n + "_status",',
        f"            function () {{ {prefix}.paintBank(i); }});",
        "    }",
        *([] if wax else [
            "    for (var s = 0; s < d.samplers.length; s++) {",
            '        engine.makeConnection(d.samplers[s], "track_loaded",',
            f"            function () {{ {prefix}.paintBank(i); }});",
            '        engine.makeConnection(d.samplers[s], "play",',
            f"            function () {{ {prefix}.paintBank(i); }});",
            "    }",
        ]),
        '    engine.makeConnection(d.group, "loop_enabled",',
        f"        function () {{ {prefix}.paintBank(i); }});",
        *([] if not profile.data.get("thru_wax") else [
            '    ["wax_can_count", "wax_can_slice", "wax_can_cue"].forEach(function (k) {',
            f"        engine.makeConnection(d.group, k, function () {{ {prefix}.paintBank(i); }});",
            "    });",
            '    ["wax_count", "wax_slice"].forEach(function (k) {',
            f"        engine.makeConnection(d.group, k, function () {{ {prefix}.paintCount(i); }});",
            "    });",
            "    d.hotcues.forEach(function (_note, p) {",
            f"        engine.makeConnection(d.group, {prefix}.cueLamp(p), function () {{ {prefix}.paintLamp(i, p); }});",
            "    });",
            "    if (d.cueLed !== null) {",
            f'        engine.makeConnection(d.group, "cue_indicator", function () {{ {prefix}.paintCue(i); }});',
            "    }",
            '    engine.makeConnection(d.group, "wax_throwing",',
            f"        function (n) {{ {prefix}.followThrow(i, n); }});",
        ]),
        f"    {prefix}.followBankControl(i);",
        "};",
        "",
        *([] if not profile.data.get("thru_wax") else [
            "// On thru, which beat of the bar is heard, 1 to 4: the record's, and while a",
            "// loop of it plays, the loop's. -1 if nobody counts.",
            f"{prefix}.beatHeard = function (group) {{",
            f'    if ({prefix}.wax(group, "slice")) {{',
            '        return engine.getValue(group, "wax_slice");',
            "    }",
            f'    return {prefix}.wax(group, "count") ? engine.getValue(group, "wax_count") : -1;',
            "};",
            "",
            "// CUE's light is on at the one, which is what CUE sets on thru. Otherwise it is",
            "// the light that Mixxx has for the track's cue.",
            f"{prefix}.paintCue = function (i) {{",
            f"    var d = {prefix}.BANKS[i];",
            "    if (d.cueLed === null) {",
            "        return;",
            "    }",
            f'    var on = {prefix}.wax(d.group, "count") ? {prefix}.beatHeard(d.group) === 1',
            '        : engine.getValue(d.group, "cue_indicator") > 0;',
            "    midi.sendShortMsg(0x90 | d.channel, d.cueLed, on ? 0x7F : 0x00);",
            "};",
            "",
            "// While the hot cue buttons keep loops, the deck says which of their lights are on.",
            f"{prefix}.cueLamp = function (pad) {{",
            '    return "wax_cue_" + (pad + 1) + "_lamp";',
            "};",
            "",
            f"{prefix}.paintLamp = function (i, pad) {{",
            f"    var d = {prefix}.BANKS[i];",
            *([] if not take else [
                f"    if ({prefix}.stays[i]) {{",
                "        return;         // it is the loops'",
                "    }",
            ]),
            f'    if ({prefix}.wax(d.group, "cue")) {{',
            f"        var on = engine.getValue(d.group, {prefix}.cueLamp(pad)) > 0;",
            "        midi.sendShortMsg(0x90 | d.channel, d.hotcues[pad], on ? 0x7F : 0x00);",
            "    }",
            "};",
            "",
            "// Otherwise they show the beat that is heard. Returns whether they do either.",
            f"{prefix}.paintCount = function (i) {{",
            f"    var d = {prefix}.BANKS[i];",
            f"    var count = {prefix}.beatHeard(d.group);",
            f"    {prefix}.paintCue(i);",
            *([] if not take else [
                f"    if ({prefix}.stays[i]) {{",
                "        return true;    // these lights are the loops'",
                "    }",
            ]),
            f'    if ({prefix}.wax(d.group, "cue")) {{',
            f"        d.hotcues.forEach(function (_note, p) {{ {prefix}.paintLamp(i, p); }});",
            "        return true;",
            "    }",
            "    if (count < 0) {",
            "        return false;",
            "    }",
            "    for (var p = 0; p < d.hotcues.length; p++) {",
            "        midi.sendShortMsg(0x90 | d.channel, d.hotcues[p], count === p + 1 ? 0x7F : 0x00);",
            "    }",
            "    return true;",
            "};",
            "",
        ]),
        f"{prefix}.paintBank = function (i) {{",
        f"    var d = {prefix}.BANKS[i];",
        f"    var base = {prefix}.bank[i] * d.perBank;",
        "    var status = 0x90 | d.channel;",
        *([] if not profile.data.get("thru_wax") else [
            f"    if ({prefix}.paintCount(i)) {{",
            "        base = -1;",
            "    }",
        ]),
        "    for (var p = 0; p < d.hotcues.length" + (" && base >= 0" if profile.data.get("thru_wax") else "") + "; p++) {",
        '        var set = engine.getValue(d.group, "hotcue_" + (base + p + 1)',
        '            + "_status") > 0;',
        "        midi.sendShortMsg(status, d.hotcues[p], set ? 0x7F : 0x00);",
        "    }",
        "    if (d.bankLed !== null) {",
        "        // The light says 'not the first bank', which on a two-bank",
        "        // controller reads as 'cues 5-8'.",
        "        midi.sendShortMsg(status, d.bankLed,",
        f"            {prefix}.bank[i] > 0 ? 0x7F : 0x00);",
        "    }",
        f"    {prefix}.paintSecondLayer(i);",
        "};",
        "",
        *([] if not wax else _lines_if(take, "@TAKE@", _SLICES_JS)
          .replace("@P@", prefix).split("\n")[1:]),
        "// --- hot cue pads ----------------------------------------------",
        "",
        "// Press and release go to Mixxx as they happen, which is what makes",
        "// a hot cue on a paused deck play only while held and stop back on",
        "// the cue when let go; on a playing deck the press jumps and the deck",
        "// plays on. The release goes to the cue the press started, even if",
        "// the bank changed while the pad was held.",
        f"{prefix}.hotcuePress = function (i, pad, value) {{",
        f"    var d = {prefix}.BANKS[i];",
        "    if (value === 0) {",
        *(_let_go(profile, prefix, "        ") if wax else [
            f"        var held = {prefix}.hotcueHeld[i][pad];",
            "        if (held) {",
            f"            {prefix}.hotcueHeld[i][pad] = 0;",
            '            engine.setValue(d.group, "hotcue_" + held + "_activate", 0);',
            "        }",
        ]),
        "        return;",
        "    }",
        *thru_guard(profile, prefix, "d.group", [
            f'if ({prefix}.wax(d.group, "cue")) {{',
            f'    {prefix}.waxHold(i, pad, "wax_cue_");',
            f'}} else if ({prefix}.wax(d.group, "slice")) {{',
            f'    {prefix}.waxHold(i, pad, "wax_slice_");',
            f'}} else if ({prefix}.wax(d.group, "count")) {{',
            "    // This beat is number so and so.",
            '    engine.setValue(d.group, "wax_count_set", pad + 1);',
            "}"]),
        f"    var n = {prefix}.bank[i] * d.perBank + pad + 1;",
        f"    {prefix}.hotcueHeld[i][pad] = n;",
        '    engine.setValue(d.group, "hotcue_" + n + "_activate", 1);',
        "};",
        "",
        *([] if not wax else [
            f"{prefix}.hotcueRelease = function (i, pad) {{",
            f"    var held = {prefix}.hotcueHeld[i][pad];",
            "    if (held) {",
            f"        {prefix}.hotcueHeld[i][pad] = 0;",
            f'        engine.setValue({prefix}.BANKS[i].group, "hotcue_" + held + "_activate", 0);',
            "    }",
            "};",
            "",
        ]),
        f"{prefix}.hotcueClear = function (i, pad, value) {{",
        "    if (value === 0) {",
        *_let_go(profile, prefix, "        "),
        "        return;",
        "    }",
        f"    var d = {prefix}.BANKS[i];",
        *thru_guard(profile, prefix, "d.group", [
            f'if ({prefix}.wax(d.group, "cue")) {{',
            f'    {prefix}.waxHold(i, pad, "wax_cue_shift_");',
            f"}} else if (pad < {prefix}.WAX_FIXES.length) {{",
            f'    {prefix}.waxPress(d.group, "count", {prefix}.WAX_FIXES[pad]);',
            '} else if (engine.getValue(d.group, "wax_live_ready") > 0) {',
            "    // An experiment: the record without its vocals, and all of it again.",
            '    var without = engine.getValue(d.group, "wax_no_vocals") > 0;',
            '    engine.setValue(d.group, "wax_no_vocals", without ? 0 : 1);',
            "}"]),
        f"    var n = {prefix}.bank[i] * d.perBank + pad + 1;",
        '    engine.setValue(d.group, "hotcue_" + n + "_clear", 1);',
        "};",
        "",
        f"{prefix}.toggleBank = function (i, value) {{",
        "    if (value === 0) {",
        "        return;",
        "    }",
        f"    var d = {prefix}.BANKS[i];",
        f"    {prefix}.bank[i] = ({prefix}.bank[i] + 1) % d.banks;",
        f"    {prefix}.publishBank(i);",
        f"    {prefix}.paintBank(i);",
        "};",
        "",
        "// --- sampler pads ----------------------------------------------",
        "",
        *([] if wax else _plain_sampler_pads(prefix)),
        f"{prefix}.samplerToggleHold = function (i, value) {{",
        "    if (value === 0) {",
        "        return;",
        "    }",
        f"    {prefix}.samplerHold[i] = !{prefix}.samplerHold[i];",
        f"    {prefix}.paintBank(i);",
        "};",
        "",
        *([] if wax else _plain_sampler_repeat(prefix)),
        f"{prefix}.samplerGain = function (i, value) {{",
        "    // Signed relative: 1..30 clockwise, 127..98 anticlockwise.",
        "    var delta = (value < 64 ? value : value - 128) / 64;",
        f"    var d = {prefix}.BANKS[i];",
        "    for (var s = 0; s < d.samplers.length; s++) {",
        '        var v = engine.getValue(d.samplers[s], "pregain") + delta;',
        '        engine.setValue(d.samplers[s], "pregain",',
        "            Math.max(0, Math.min(4, v)));",
        "    }",
        "};",
        "",
        f"{prefix}.samplerGainReset = function (i, value) {{",
        "    if (value === 0) {",
        "        return;",
        "    }",
        f"    var d = {prefix}.BANKS[i];",
        "    for (var s = 0; s < d.samplers.length; s++) {",
        '        engine.setValue(d.samplers[s], "pregain", 1);',
        "    }",
        "};",
        "",
    ]

    if wax:
        out += (_lines_if(take, "@TAKE@", _WAX_SAMPLERS_JS + (_TAKE_JS if take else ""))
                .replace("@P@", prefix).split("\n")[1:])

    out += _second_mode_js(profile, prefix)

    # One thin named function per button, because a Mixxx <key> can only name a
    # function, never call one with arguments.
    out.append("// Per-button entry points; a mapping <key> cannot pass arguments.")
    args = "ch, ctrl, value, status" if wax else "ch, ctrl, value"
    for i, d in enumerate(decks):
        deck = d["deck"]
        for pad in range(len(d.get("hotcues") or [])):
            out += [
                f"{prefix}.hotcue{deck}{pad + 1} = function (ch, ctrl, value, status) {{",
                *_says(take, prefix, i, pad, False, False),
                "    // A note-off is a release, whatever its velocity.",
                f"    {prefix}.hotcuePress({i}, {pad}, (status & 0xF0) === 0x80 ? 0 : value);",
                "};",
                f"{prefix}.hotcue{deck}{pad + 1}Clear = function ({args}) {{",
                *_says(take, prefix, i, pad, False, True),
                f"    {prefix}.hotcueClear({i}, {pad}, value);",
                "};",
            ]
        for pad in range(len(d.get("sampler_buttons") or [])):
            out += [
                f"{prefix}.sampler{deck}{pad + 1} = function (ch, ctrl, value, status) {{",
                *_says(take, prefix, i, pad, True, False),
                "    // A note-off is a release, whatever its velocity.",
                f"    {prefix}.samplerPress({i}, {pad}, (status & 0xF0) === 0x80 ? 0 : value);",
                "};",
                f"{prefix}.sampler{deck}{pad + 1}Eject = function ({args}) {{",
                *_says(take, prefix, i, pad, True, True),
                f"    {prefix}.samplerEject({i}, {pad}, value);",
                "};",
            ]
        out += [
            f"{prefix}.bank{deck} = function (ch, ctrl, value) {{",
            *_layer(take, prefix, i, "false"),
            *([] if not take else [
                f"    if ({prefix}.stays[{i}]) {{",
                f"        {prefix}.toggleSamplerHold({i}, value);",
                "        return;",
                "    }",
            ]),
            f"    {prefix}.toggleBank({i}, value);",
            "};",
            f"{prefix}.samplerHold{deck} = function (ch, ctrl, value) {{",
            *_layer(take, prefix, i, "true"),
            f"    {prefix}.toggleSamplerHold({i}, value);",
            "};",
            f"{prefix}.samplerRepeat{deck} = function (ch, ctrl, value) {{",
            *_layer(take, prefix, i, "true"),
            f"    {prefix}.toggleSamplerRepeat({i}, value);",
            "};",
            f"{prefix}.samplerGain{deck} = function (ch, ctrl, value) {{",
            f"    {prefix}.samplerGain({i}, value);",
            "};",
            f"{prefix}.samplerGainReset{deck} = function (ch, ctrl, value) {{",
            f"    {prefix}.samplerGainReset({i}, value);",
            "};",
            *([] if not take else [
                f"{prefix}.select{deck} = function (ch, ctrl, value) {{",
                f"    {prefix}.selectPress({i}, value);",
                "};",
            ]),
            *([] if not (wax and d.get("mixer")) else [
                f"{prefix}.mixer{deck} = function (ch, ctrl, value) {{",
                f"    {prefix}.mixerMoved({i}, ctrl, value);",
                "};",
            ]),
            # The mixer turns its own CUE on and off with every press, and this is the same in Mixxx.
            *([] if not d.get("phones") else [
                f"{prefix}.phones{deck} = function (ch, ctrl, value, status) {{",
                "    var down = value > 0 && (status & 0xF0) !== 0x80;",
                "    if (down) {",
                f"        engine.setValue(\"{d['group']}\", \"pfl\",",
                f"            engine.getValue(\"{d['group']}\", \"pfl\") > 0 ? 0 : 1);",
                "    }",
                *([f"    {prefix}.phonesTold({i}, down);"] if take else []),
                "};",
            ]),
            "",
        ]
    return out


def _layer(take, prefix, i, is_sampler):
    """The line for a button's message that says which of SELECT's two layers the mixer is at."""
    return [f"    {prefix}.at({i}, {is_sampler});"] if take else []


def _says(take, prefix, i, pad, is_sampler, is_shift):
    """The same for the four buttons, which may be done with their message then (padSays)."""
    if not take:
        return []
    js = {True: "true", False: "false"}
    return [f"    if ({prefix}.padSays({i}, {pad}, {js[is_sampler]}, {js[is_shift]}, value, status)) {{",
            "        return;",
            "    }"]


def _let_go(profile, prefix, indent, pad="pad"):
    """The line for a button's release, in the handlers of all of its four messages."""
    return [f"{indent}{prefix}.letGo(i, {pad});"] if profile.data.get("thru_wax") else []


_SLICES_JS = """
// --- letting go ---------------------------------------------------
//
// Which of its four messages a button sends as it is let go of depends on SHIFT and SELECT at that
// moment. So each of them leads here, and what the button has been holding down ends, whatever that
// was. Nothing goes on with no finger on it.
@P@.letGo = function (i, pad) {
    @P@.waxLetGo(i, pad);
@TAKE@    @P@.padRelease(i, pad);
    @P@.samplerRelease(i, pad);
    @P@.hotcueRelease(i, pad);
    @P@.rollPress(i, pad, 0);
};

// --- the loops of a record, and their beats ----------------------
//
// On thru the four hot cue buttons keep the loops of the record and bring them in again, and while
// one plays they are its beats, too. What a press means depends on how long it is, and on what
// there is: so the deck is only told of the button, and Mixxx does the rest. Which of it there is
// is chosen on the options page.
@P@.waxHeld = [];       // per deck: what the deck has been told of those that are held down
@P@.waxLetGoAt = [];    // ... and when they were let go of

// A button that sticks is pressed twice with one finger: again 4 to 44 ms after it was let go of, as
// measured on an evening of playing, when nobody's finger was faster than 63 ms.
@P@.stickyMs = 50;

@P@.waxHold = function (i, pad, what) {
    var sticks = Date.now() - @P@.waxLetGoAt[i][pad] < @P@.stickyMs;
    @P@.waxLetGo(i, pad);
    if (sticks) {
        return;
    }
    @P@.waxHeld[i][pad] = what + (pad + 1);
    engine.setValue(@P@.BANKS[i].group, @P@.waxHeld[i][pad], 1);
};

@P@.waxLetGo = function (i, pad) {
    var held = @P@.waxHeld[i][pad];
    if (held) {
        @P@.waxHeld[i][pad] = "";
        @P@.waxLetGoAt[i][pad] = Date.now();
        engine.setValue(@P@.BANKS[i].group, held, 0);
    }
};
"""

_WAX_SAMPLERS_JS = """
// --- loops in the samplers ---------------------------------------
//
// An empty button takes the loop that the deck makes of a record: Mixxx puts it
// into the slot, and the sampler goes on with it in place of the deck. The loop
// stays there, and the button starts and stops it. That it starts in time with
// what plays then, and stays so, is Mixxx's doing as well (docs/live-loop.md of
// the appliance).

@P@.samplerHeld = [];       // per deck: the buttons that are held down to play
@P@.blinkMs = 120;
@P@.blinkTimer = [];
@P@.blinkOn = [];
@P@.levels = {};    // per sampler: how loud its loop was when it was thrown

@P@.samplerNumber = function (s) {
    return parseInt(s.replace(/^\\D+/, ""), 10);
};

// Mixxx starts with four samplers. The others are there once it has read the skin that asks for
// them, which may be after the controllers have started. So they are looked for again for a while.
@P@.connectSampler = function (i, pad) {
    var s = @P@.BANKS[i].samplers[pad];
    var paint = function () { @P@.paintBank(i); };
    if (engine.makeConnection(s, "track_loaded", paint) === undefined) {
        return false;
    }
    engine.makeConnection(s, "play", paint);
    engine.makeConnection(s, "wax_loop", function (beats) { @P@.followLoop(s, beats); });
@TAKE@    if (@P@.hasTake) {
@TAKE@        engine.makeConnection(s, "wax_pad_lamp", function (on) { @P@.followLamp(i, pad, on); });
@TAKE@    }
    return true;
};

@P@.followSamplers = function () {
    var missing = [];
    @P@.BANKS.forEach(function (d, i) {
        d.samplers.forEach(function (s, pad) { missing.push([i, pad]); });
    });
    var look = function () {
        missing = missing.filter(function (m) { return !@P@.connectSampler(m[0], m[1]); });
        return missing.length === 0;
    };
    if (look()) {
        return;
    }
    var tries = 0;
    var timer = engine.beginTimer(@P@.bankRetryMs, function () {
        tries++;
        if (look() || tries >= @P@.bankRetries) {
            engine.stopTimer(timer);
            for (var i = 0; i < @P@.BANKS.length; i++) {
                @P@.paintSecondLayer(i);
            }
        }
    });
};

@P@.isLoop = function (s) {
    return engine.getValue(s, "wax_loop") > 0;
};

// Whether Mixxx makes more of a loop than of a sample. That can be switched off.
@P@.canThrow = function () {
    return engine.getValue("[Wax]", "throw") > 0 && engine.getValue("[Wax]", "enabled") > 0;
};

// Whether the loop is on its way into that slot.
@P@.isComing = function (i, s) {
    return engine.getValue(@P@.BANKS[i].group, "wax_throwing") === @P@.samplerNumber(s);
};

@P@.samplerPlay = function (i, pad, value) {
    var s = @P@.BANKS[i].samplers[pad];
    if (s === undefined) {
        return;
    }
    if (value === 0) {
        @P@.samplerRelease(i, pad);
@TAKE@    } else if (@P@.takes() && (!@P@.samplerHold[i] || @P@.isPart(i) || @P@.isListening()
@TAKE@            || !(engine.getValue(s, "track_loaded") > 0))) {
@TAKE@        // With ACTIVE lit a full one sounds for as long as it is held, as below.
@TAKE@        @P@.padPress(i, pad, "wax_pad");
    } else if (@P@.isComing(i, s)) {
        return;
    } else if (!(engine.getValue(s, "track_loaded") > 0)) {
        @P@.samplerFill(i, s);
    } else if (@P@.samplerHold[i]) {
        // Trigger mode: sound for exactly as long as the pad is down.
        @P@.samplerHeld[i][pad] = true;
        @P@.samplerStart(s);
    } else if (engine.getValue(s, "play") > 0 && !@P@.isSilent(s)) {
        @P@.samplerStop(s);
    } else {
        @P@.samplerStart(s);
    }
};

// Only what a press has started ends with it: not the loop that it has thrown, for one.
@P@.samplerRelease = function (i, pad) {
    if (@P@.samplerHeld[i][pad]) {
        @P@.samplerHeld[i][pad] = false;
        @P@.samplerStop(@P@.BANKS[i].samplers[pad]);
    }
};

// An empty slot takes the deck's loop, or else the track that is selected in the library.
@P@.samplerFill = function (i, s) {
    var deck = @P@.BANKS[i].group;
    if (engine.getValue(deck, "wax_can_throw") > 0) {
        engine.setValue(deck, "wax_throw_level", @P@.mixerLevel(i));
        engine.setValue(deck, "wax_throw", @P@.samplerNumber(s));
    } else if (!(engine.getValue(deck, "wax_loop_state") > 0) || !@P@.canThrow()) {
        // With a loop that is not ready yet, or has gone to a sampler already, that is not
        // what was meant.
        engine.setValue(s, "LoadSelectedTrack", 1);
    }
};

// SHIFT + button.
@P@.samplerEjectSlot = function (i, pad, value) {
    var s = @P@.BANKS[i].samplers[pad];
    if (s === undefined) {
        return;
    }
    if (value === 0) {
        @P@.samplerRelease(i, pad);
        return;
    }
@TAKE@    if (@P@.takes()) {
@TAKE@        @P@.padPress(i, pad, "wax_pad_shift");      // it is held until the sampler is empty
@TAKE@        return;
@TAKE@    }
    if (@P@.isComing(i, s)) {
        return;     // Mixxx would load what was in it before
    }
    if (@P@.isLoop(s) && engine.getValue(s, "play") > 0) {
        if (@P@.isSilent(s)) {
            @P@.samplerStop(s);     // Mixxx does not take out what plays
        } else if (@P@.canThrow()) {
            // It came back between the beats of what else plays.
            engine.setValue(s, "wax_beats_half", engine.getValue(s, "wax_beats_half") > 0 ? 0 : 1);
            return;
        }
    }
    engine.setValue(s, "eject", 1);
    engine.setValue(s, "eject", 0);
};

@P@.samplerToggleRepeat = function (i, value) {
    if (value === 0) {
        return;
    }
    // Not those with a loop, which goes round without that.
    var samplers = @P@.BANKS[i].samplers.filter(function (s) {
        return !@P@.isLoop(s);
    });
    var on = samplers.some(function (s) {
        return engine.getValue(s, "repeat") > 0;
    }) ? 0 : 1;
    samplers.forEach(function (s) {
        engine.setValue(s, "repeat", on);
    });
};

// The button blinks while its loop is on the way.
@P@.followThrow = function (i, n) {
    if (@P@.blinkTimer[i]) {
        engine.stopTimer(@P@.blinkTimer[i]);
    }
@TAKE@    if (@P@.takes()) {
@TAKE@        n = 0;      // Mixxx does the blinking
@TAKE@    }
    @P@.blinkTimer[i] = n > 0 ? engine.beginTimer(@P@.blinkMs, function () {
        @P@.blinkOn[i] = !@P@.blinkOn[i];
        @P@.paintSecondLayer(i);
    }) : 0;
    @P@.paintSecondLayer(i);
};

@P@.followLoop = function (s, beats) {
    @P@.levels[s] = beats > 0 && !@P@.isSilent(s) ? engine.getValue(s, "pregain") : 1;
};

@P@.isSilent = function (s) {
    return engine.getParameter(s, "pregain") < 1 / 64;
};

@P@.resetLevel = function (s) {
    engine.setValue(s, "pregain", @P@.levels[s] || 1);
};

@P@.samplerStart = function (s) {
    if (@P@.isSilent(s)) {
        // It has been turned down to nothing, and is to be heard now.
        @P@.resetLevel(s);
    }
    engine.setValue(s, "cue_gotoandplay", 1);
};

@P@.samplerStop = function (s) {
    engine.setValue(s, "play", 0);
    if (@P@.isLoop(s)) {
        // The file starts before the loop, and going there would end it.
        engine.setValue(s, "cue_gotoandstop", 1);
    } else {
        engine.setValue(s, "playposition", 0);
    }
};

// -- how loud --

// SHIFT + AUTO LOOP. In the middle a sampler is as loud as it was made.
@P@.samplerTurn = function (i, value) {
    // Signed relative: 1..30 clockwise, 127..98 anticlockwise.
    var delta = (value < 64 ? value : value - 128) / 64;
    @P@.BANKS[i].samplers.forEach(function (s) {
        var p = engine.getParameter(s, "pregain") + delta;
        engine.setParameter(s, "pregain", Math.max(0, Math.min(1, p)));
    });
};

@P@.samplerTurnBack = function (i) {
    @P@.BANKS[i].samplers.forEach(@P@.resetLevel);
};

// The samplers come into the mixer after its faders. To be as loud as it was, a loop has to be
// told what those did to it: the mixer says so if CH 1 or CH 2 is lit, and only once they are
// moved. Until then they are taken to be up. The curves are a guess between their ends. Not the
// crossfader: which end of it is whose is to be measured first.
@P@.mixer = [];
@P@.mixerMoved = function (i, control, value) {
    var which = @P@.BANKS[i].mixer.indexOf(control & 0x3F);     // SHIFT adds 64
    if (which < 0) {
        return;
    }
    var up = value / 127;
    @P@.mixer[i][which] = which === 1 ? up * up
        : value > 64 ? Math.pow(10, 9 / 20 * (value - 64) / 63)     // TRIM: up to 9 dB
        : Math.pow(value / 64, 2);
@TAKE@    if (@P@.hasTake) {
@TAKE@        // Whether pads take or not: the mixer says where they are only as they are moved.
@TAKE@        engine.setValue(@P@.BANKS[i].group, which === 1 ? "wax_mixer_fader" : "wax_mixer_trim",
@TAKE@            @P@.mixer[i][which]);
@TAKE@    }
};

@TAKE@// Where the faders are nobody knows yet, or any more: split cue would go on believing that one is
@TAKE@// down. Nor does anybody hold a headphone CUE.
@TAKE@@P@.forgetMixer = function () {
@TAKE@    @P@.phonesHeld = [];
@TAKE@    if (@P@.hasTake) {
@TAKE@        @P@.BANKS.forEach(function (d) {
@TAKE@            engine.setValue(d.group, "wax_mixer_fader", -1);
@TAKE@            engine.setValue(d.group, "wax_listen", 0);
@TAKE@        });
@TAKE@    }
@TAKE@};

@P@.mixerLevel = function (i) {
    return @P@.mixer[i][0] * @P@.mixer[i][1];
};

"""

_TAKE_JS = """\
// -- buttons that take from the record --

// With "pads take" on (the options page) an empty button takes 4, 8 or 16 beats of the record from
// the nearest 1, unheard, and a full one starts on the next 1 and stops at the end of the bar
// (docs/live-loop.md of the appliance). Mixxx does all of it, so that a touch on the screen is the
// same as a press: it is only told that a button is pressed, and that it is let go of, and it says
// what the light shows. Switched off, or in a Mixxx that does not have it, the buttons do what is
// said above.
//
// With SHIFT a button stops what plays. What does not play has to be held for 0.8 s to be gone, and
// held once more it is back: that is Mixxx's doing too.
@P@.hasTake = false;    // whether this Mixxx has it
@P@.isTaking = false;   // whether it is switched on
@P@.padHeld = [];       // per deck: the buttons that Mixxx has been told are down, and as what

@P@.takes = function () {
    return @P@.isTaking;
};

// Asked once, as the mapping starts: a Mixxx that does not have it writes a line into its log each
// time it is asked.
@P@.followTake = function () {
    @P@.hasTake = engine.makeConnection("[Wax]", "take", @P@.takeSwitched) !== undefined;
    if (!@P@.hasTake) {
        return;
    }
    engine.makeConnection("[Wax]", "throw", @P@.takeSwitched);
    engine.makeConnection("[Wax]", "enabled", @P@.takeSwitched);
    @P@.takeSwitched();
};

// What a button takes gets into its sampler the way a loop is thrown there, so that has to be on too.
@P@.takeSwitched = function () {
    var on = ["take", "throw", "enabled"].every(function (k) {
        return engine.getValue("[Wax]", k) > 0;
    });
    if (on === @P@.isTaking) {
        return;
    }
    @P@.isTaking = on;
    // From now on the lights are Mixxx's, or the mapping's again.
    for (var i = 0; i < @P@.BANKS.length; i++) {
        @P@.stay(i, false);
        @P@.followThrow(i, engine.getValue(@P@.BANKS[i].group, "wax_throwing"));
    }
};

// Held, a button leads to the parts of its loop: the deck's four stand for its drums, its bass, its
// vocals and the rest from then on, and for as long as [ChannelN],wax_parts_of is not 0. That is
// Mixxx's doing as well. ACTIVE leads back to the loops, and so does SELECT. But with SELECT the mixer
// goes to its hot cues, by itself, and nobody can tell it not to. So its messages from there are the
// loops' from then on, and the lights of there too, until SELECT brings it back to the samplers. The
// mixer does not say which of the two it is at, but every message of these buttons does.
@P@.isSampler = [];     // per deck: whether the mixer is at the samplers
@P@.stays = [];         // ... whether it is not, and its buttons are the loops' still

@P@.at = function (i, isSampler) {
    @P@.isSampler[i] = isSampler;
    if (isSampler) {
        @P@.stay(i, false);
    }
};

@P@.stay = function (i, on) {
    if (on !== @P@.stays[i]) {
        @P@.stays[i] = on;
        @P@.paintBank(i);
    }
};

// Whether the deck's four stand for the parts of a loop.
@P@.isPart = function (i) {
    return @P@.takes() && @P@.secondMode === "sampler"
        && engine.getValue(@P@.BANKS[i].group, "wax_parts_of") > 0;
};

@P@.leaveParts = function (i, value) {
    if (value !== 0) {
        engine.setValue(@P@.BANKS[i].group, "wax_parts_of", 0);
    }
};

@P@.selectPress = function (i, value) {
    if (value === 0) {
        return;
    }
    var leaves = @P@.isPart(i) && (@P@.isSampler[i] || @P@.stays[i]);
    if (leaves) {
        @P@.leaveParts(i, value);
    }
    @P@.isSampler[i] = !@P@.isSampler[i];
    @P@.stay(i, leaves && !@P@.isSampler[i]);
};

@P@.letGoAt = [];       // per deck: when each button was
@P@.sticks = [];        // ... and those that are down for that reason, which is nobody's press

// Every message of the four buttons comes by here first. Returns whether there is nothing left to do:
// it was no press, or it was the loops' though the mixer is at its hot cues.
@P@.padSays = function (i, pad, isSampler, isShift, value, status) {
    var down = value > 0 && (status & 0xF0) !== 0x80;
    @P@.at(i, isSampler);
    if (!@P@.takes()) {
        return false;
    }
    var now = Date.now();
    var sticks = down ? now - @P@.letGoAt[i][pad] < @P@.stickyMs : @P@.sticks[i][pad];
    @P@.sticks[i][pad] = down && sticks;
    if (!down) {
        @P@.letGoAt[i][pad] = now;
    }
    if (sticks) {
        return true;
    }
    if (isSampler || !@P@.stays[i]) {
        return false;
    }
    if (isShift) {
        @P@.samplerEject(i, pad, down ? value : 0);
    } else {
        @P@.samplerPress(i, pad, down ? value : 0);
    }
    return true;
};

@P@.followLamp = function (i, pad, on) {
    if (@P@.takes() && @P@.secondMode === "sampler") {
        var d = @P@.BANKS[i];
        midi.sendShortMsg(0x90 | d.channel, d.samplerPads[pad], on > 0 ? 0x7F : 0x00);
        if (@P@.stays[i]) {
            midi.sendShortMsg(0x90 | d.channel, d.hotcues[pad], on > 0 ? 0x7F : 0x00);
        }
    }
};

// With the headphone CUE of a channel held the buttons are for listening: only the DJ hears what they
// play (docs/live-loop.md of the appliance). Mixxx does that, and is told that it is held.
@P@.phonesHeld = [];    // per deck

@P@.phonesTold = function (i, isHeld) {
    @P@.phonesHeld[i] = isHeld;
    if (@P@.hasTake) {
        engine.setValue(@P@.BANKS[i].group, "wax_listen", isHeld ? 1 : 0);
    }
};

@P@.isListening = function () {
    return (@P@.phonesHeld[0] || @P@.phonesHeld[1]) && engine.getValue("[Wax]", "listen") > 0;
};

// As "wax_pad", or with SHIFT as "wax_pad_shift".
@P@.padPress = function (i, pad, as) {
    // Should its last release have got lost, Mixxx would take it to be down still.
    @P@.padRelease(i, pad);
    @P@.padHeld[i][pad] = as;
    engine.setValue(@P@.BANKS[i].samplers[pad], as, 1);
};

// Whatever SHIFT, ACTIVE and the switch say by now: the sampler that was told of the press is told of
// the release.
@P@.padRelease = function (i, pad) {
    var as = @P@.padHeld[i][pad];
    if (as) {
        @P@.padHeld[i][pad] = "";
        engine.setValue(@P@.BANKS[i].samplers[pad], as, 0);
    }
};

"""

_SECOND_MODE_JS = """
// --- what SAMPLER mode does --------------------------------------
//
// The firmware's SAMPLER mode (the SELECT button) re-addresses the four cue
// buttons, ACTIVE and the AUTO LOOP encoder, so their presses arrive here.
// What they do is picked on the skin's options page:
//
//   sampler    the deck's four samplers, as always
//   cueloop    each button loops from its hot cue, for beatloop_size beats:
//              the length AUTO LOOP sets. Pressing it again leaves the loop,
//              ACTIVE switches cues 1-4 and 5-8, SHIFT + button clears the cue.
//   looproll   each button rolls a loop while it is held, with slip on, so
//              the track carries on underneath and comes back where it would
//              have been. The buttons roll 1/8, 1/4, 1/2 and 1 beat, and ACTIVE
//              (lit) switches them to 1/32, 1/16, 1/8 and 1/4.
//
// AUTO LOOP is not part of this: the profile binds its SAMPLER-mode addresses
// to the same loop and beatjump controls as in hot cue mode@VOLUME@.
// Until the skin's control exists, or under a skin without it, it is sampler.
@P@.secondMode = "sampler";
@P@.secondModeRetryMs = 1000;
@P@.secondModeRetries = 30;

// Loop roll lengths in beats, one per button: ACTIVE picks the set.
@P@.ROLL_SETS = [
    [0.125, 0.25, 0.5, 1],
    [0.03125, 0.0625, 0.125, 0.25],
];
@P@.rollSet = [];
// The length each button's press started rolling, for its release.
@P@.rollHeld = [];

@P@.setSecondMode = function (value) {
    var mode = @P@.SECOND_MODE.modes[Math.round(value)];
    if (mode === undefined || mode === @P@.secondMode) {
        return;
    }
    // A roll still held would never get its release.
    @P@.endRolls();
    @P@.secondMode = mode;
    for (var i = 0; i < @P@.BANKS.length; i++) {
@TAKE@        @P@.stays[i] = false;
        @P@.paintBank(i);
    }
};

// The control is the skin's, so like the bank controls it may only appear
// after the controllers have started: connecting is retried for a while.
@P@.connectSecondMode = function () {
    var c = @P@.SECOND_MODE.control;
    var conn = engine.makeConnection(c[0], c[1], @P@.setSecondMode);
    if (conn === undefined) {
        return false;
    }
    @P@.setSecondMode(engine.getValue(c[0], c[1]));
    return true;
};

@P@.followSecondMode = function () {
    if (@P@.SECOND_MODE.control === null || @P@.connectSecondMode()) {
        return;
    }
    var tries = 0;
    var timer = engine.beginTimer(@P@.secondModeRetryMs, function () {
        tries++;
        if (@P@.connectSecondMode() || tries >= @P@.secondModeRetries) {
            engine.stopTimer(timer);
        }
    });
};

@P@.endRolls = function () {
    for (var i = 0; i < @P@.BANKS.length; i++) {
        for (var pad = 0; pad < @P@.BANKS[i].samplerPads.length; pad++) {
            @P@.rollPress(i, pad, 0);
        }
    }
};

// SAMPLER-mode lights: what is loaded, which cues exist, what is rolling.
@P@.paintSecondLayer = function (i) {
    var d = @P@.BANKS[i];
    var status = 0x90 | d.channel;
    var mode = @P@.secondMode;
    var base = @P@.bank[i] * d.perBank;
    for (var p = 0; p < d.samplerPads.length; p++) {
        var lit;
        if (mode === "cueloop") {
            lit = engine.getValue(d.group, "hotcue_" + (base + p + 1) + "_status") > 0;
        } else if (mode === "looproll") {
            lit = !!@P@.rollHeld[i][p];
@TAKE@        } else if (@P@.takes()) {
@TAKE@            lit = p < d.samplers.length && engine.getValue(d.samplers[p], "wax_pad_lamp") > 0;
        } else {
            // Lit when it holds something; there is no brighter level, so
            // playing and loaded look the same.
            lit = p < d.samplers.length
                && engine.getValue(d.samplers[p], "track_loaded") > 0;
@BLINK@
        }
        midi.sendShortMsg(status, d.samplerPads[p], lit ? 0x7F : 0x00);
@TAKE@        if (@P@.stays[i]) {
@TAKE@            midi.sendShortMsg(status, d.hotcues[p], lit ? 0x7F : 0x00);
@TAKE@        }
    }
    if (d.samplerModeLed !== null) {
        var on = (mode === "cueloop") ? @P@.bank[i] > 0
            : (mode === "looproll") ? @P@.rollSet[i] > 0
            : @P@.samplerHold[i];
        midi.sendShortMsg(status, d.samplerModeLed, on ? 0x7F : 0x00);
@TAKE@        if (@P@.stays[i] && d.bankLed !== null) {
@TAKE@            midi.sendShortMsg(status, d.bankLed, on ? 0x7F : 0x00);
@TAKE@        }
    }
};

// -- the buttons --

@P@.cueLoopPress = function (i, pad, value) {
    if (value === 0) {
        return;
    }
    var d = @P@.BANKS[i];
@THRU@
    var n = @P@.bank[i] * d.perBank + pad + 1;
    var cue = "hotcue_" + n;
    // Mixxx's own cue loop: a loop of beatloop_size beats from the cue, left
    // again by a second press. An empty button sets a cue here first. It
    // only sets the loop, though: from before the cue the deck plays on to
    // it, so the button jumps there first, the jump a hot cue press makes -
    // unless this press is the one that leaves the loop.
    var leaving = engine.getValue(d.group, "loop_enabled") > 0
        && Math.abs(engine.getValue(d.group, "loop_start_position")
            - engine.getValue(d.group, cue + "_position")) < 1;
    if (!leaving && engine.getValue(d.group, cue + "_status") > 0) {
        engine.setValue(d.group, cue + "_goto", 1);
        engine.setValue(d.group, cue + "_goto", 0);
    }
    engine.setValue(d.group, cue + "_cueloop", 1);
    engine.setValue(d.group, cue + "_cueloop", 0);
};

@P@.rollPress = function (i, pad, value) {
    var d = @P@.BANKS[i];
    if (value === 0) {
        var held = @P@.rollHeld[i][pad];
        if (held) {
            @P@.rollHeld[i][pad] = 0;
            engine.setValue(d.group, "beatlooproll_" + held + "_activate", 0);
            @P@.paintBank(i);
        }
        return;
    }
@THRU@
    var size = @P@.ROLL_SETS[@P@.rollSet[i]][pad];
    if (size === undefined) {
        return;
    }
    @P@.rollHeld[i][pad] = size;
    engine.setValue(d.group, "beatlooproll_" + size + "_activate", 1);
    @P@.paintBank(i);
};

@P@.samplerPress = function (i, pad, value) {
@RELEASE@
    if (@P@.secondMode === "cueloop") {
        @P@.cueLoopPress(i, pad, value);
    } else if (@P@.secondMode === "looproll") {
        @P@.rollPress(i, pad, value);
    } else {
        @P@.samplerPlay(i, pad, value);
    }
};

// SHIFT + button.
@P@.samplerEject = function (i, pad, value) {
@RELEASE@
    if (@P@.secondMode === "cueloop") {
        @P@.hotcueClear(i, pad, value);
    } else if (@P@.secondMode === "sampler") {
        @P@.samplerEjectSlot(i, pad, value);
    }
};

// ACTIVE.
@P@.toggleSamplerHold = function (i, value) {
    if (@P@.secondMode === "cueloop") {
        @P@.toggleBank(i, value);
    } else if (@P@.secondMode === "looproll") {
        @P@.toggleRollSet(i, value);
@TAKE@    } else if (@P@.isPart(i)) {
@TAKE@        @P@.leaveParts(i, value);
    } else {
        @P@.samplerToggleHold(i, value);
    }
};

@P@.toggleRollSet = function (i, value) {
    if (value === 0) {
        return;
    }
    // A roll held across the switch still ends on its own length.
    @P@.rollSet[i] = (@P@.rollSet[i] + 1) % @P@.ROLL_SETS.length;
    @P@.paintBank(i);
};

// SHIFT + ACTIVE.
@P@.toggleSamplerRepeat = function (i, value) {
    if (@P@.secondMode === "sampler") {
        @P@.samplerToggleRepeat(i, value);
    }
};

"""


def _second_mode_js(profile, prefix):
    """The SAMPLER-mode dispatch, and the cue loop and loop roll modes."""
    guard = "".join(line + "\n" for line in thru_guard(profile, prefix, "d.group"))
    blink = """\
            if (p < d.samplers.length && @P@.blinkTimer[i]
                    && engine.getValue(d.group, "wax_throwing") === @P@.samplerNumber(d.samplers[p])) {
                lit = @P@.blinkOn[i];
            }
""" if profile.data.get("thru_wax") else ""
    volume = """, but for SHIFT + AUTO
// LOOP while the buttons are the samplers': that is how loud those are""" if (
        profile.data.get("thru_wax")) else ""
    held = "".join(line + "\n" for line in _let_go(profile, prefix, "        "))
    release = f"    if (value === 0) {{\n{held}    }}\n" if held else ""
    return (_lines_if(takes(profile), "@TAKE@", _SECOND_MODE_JS)
            .replace("@THRU@\n", guard).replace("@BLINK@\n", blink)
            .replace("@RELEASE@\n", release)
            .replace("@VOLUME@", volume)
            .replace("@P@", prefix).split("\n")[1:])


def generate_gangs(profile, prefix):
    """One button driving the same control on several groups at once.

    A mixer's global buttons -- quantize, slip -- are per deck in Mixxx but
    single on the panel. Binding one of them declaratively would silently make
    it a deck A button.
    """
    gangs = profile.data.get("gangs") or []
    if not gangs:
        return []
    out = ["// One button, same control on several decks.", ""]
    lit = [g for g in gangs if g.get("led") is not None]
    for g in gangs:
        groups = ", ".join(f'"{x}"' for x in g["groups"])
        out += [
            f"{prefix}.{g['id']} = function (ch, ctrl, value) {{",
            "    if (value === 0) {",
            "        return;",
            "    }",
            f"    var groups = [{groups}];",
            f'    var on = engine.getValue(groups[0], "{g["key"]}") ? 0 : 1;',
            "    for (var i = 0; i < groups.length; i++) {",
            f'        engine.setValue(groups[i], "{g["key"]}", on);',
            "    }",
            "};",
            "",
        ]
    if not lit:
        return out

    # A ganged button needs its lamp driven from here rather than by an
    # <output>: the button stands for several controls, and an <output> can
    # only follow one. Following the first deck is the honest reading, since
    # the button always sets them together.
    out += ["// Their lamps, which no <output> can drive: the button stands for",
            "// several controls at once.", ""]
    out.append(f"{prefix}.paintGangs = function () {{")
    for g in lit:
        ch = g.get("channel", 1) - 1
        out += [
            f'    midi.sendShortMsg(0x90 | {ch}, {g["led"]},',
            f'        engine.getValue("{g["groups"][0]}", "{g["key"]}")'
            " ? 0x7F : 0x00);",
        ]
    out += ["};", ""]
    out.append(f"{prefix}.connectGangs = function () {{")
    for g in lit:
        out += [
            f'    engine.makeConnection("{g["groups"][0]}", "{g["key"]}",',
            f"        function () {{ {prefix}.paintGangs(); }});",
        ]
    out += ["};", ""]
    out.append(f"{prefix}.gangLedsOff = function () {{")
    for g in lit:
        ch = g.get("channel", 1) - 1
        out.append(f'    midi.sendShortMsg(0x90 | {ch}, {g["led"]}, 0);')
    out += ["};", ""]
    return out


def thru_guard(profile, prefix, group, instead=()):
    """The lines that end a deck button's function while the deck is on thru, or
    none if the profile does not ask for it (`thru_guard`). GROUP is JavaScript.

    With `thru_wax` in the profile the lines INSTEAD come first: what the button
    does for the record that is playing."""
    if not profile.data.get("thru_guard"):
        return []
    if not profile.data.get("thru_wax"):
        instead = ()
    return [f"    if ({prefix}.onThru({group})) {{",
            *("        " + line for line in instead),
            "        return;",
            "    }"]


def thru_wax(profile, prefix, group, what, lines):
    """Lines for a function that goes on as usual on thru, unless Mixxx can do
    something with the record: "loop" it, or "count" its beats."""
    if not (profile.data.get("thru_guard") and profile.data.get("thru_wax")):
        return []
    return [f'    if ({prefix}.wax({group}, "{what}")) {{',
            *("        " + line for line in lines),
            "        return;",
            "    }"]


def sampler_volume(profile, prefix, target, call):
    """Lines for a function in SAMPLER mode that is about the samplers' volume as long as the
    buttons are the samplers' (`sampler_volume` in the target). CALL is what it does, {i} the
    deck. SHIFT + push (samplerTurnBack) on thru stays what it is for the record. In hot cue
    mode `sampler_volume` is "stays": only while those buttons are the loops' there too."""
    wanted = target.get("sampler_volume")
    if not (wanted and profile.data.get("thru_wax")) or (wanted == "stays" and not takes(profile)):
        return []
    i = next(n for n, d in enumerate(_decks(profile)) if d["group"] == target["group"])
    thru = f' && !{prefix}.onThru("{target["group"]}")' if "TurnBack" in call else ""
    when = f"{prefix}.stays[{i}]" if wanted == "stays" else f'{prefix}.secondMode === "sampler"'
    return [f"    if ({when}{thru}) {{",
            f"        {prefix}.{call.format(i=i)};",
            "        return;",
            "    }"]


def generate_thru_guard(profile, prefix):
    if not profile.data.get("thru_guard"):
        return []
    return [
        "// A deck on thru plays the record on it. The track still loaded is out of",
        "// sight, and Mixxx would go on setting its cues, loops and beatgrid: buttons",
        "// that would do so leave it alone until thru is off again.",
        f"{prefix}.onThru = function (group) {{",
        '    return engine.getValue(group, "passthrough") > 0;',
        "};",
        "",
        *([] if not profile.data.get("thru_wax") else [
            "// What those buttons do instead, in a Mixxx that can loop a record that is",
            "// playing and count its beats (docs/live-loop.md of the appliance): it says so",
            "// itself, deck by deck, on thru and while the switches for it are on. Any",
            "// other Mixxx has no such control, and that reads 0.",
            f"{prefix}.wax = function (group, what) {{",
            '    return engine.getValue(group, "wax_can_" + what) > 0;',
            "};",
            "",
            f"{prefix}.waxPress = function (group, what, key) {{",
            f"    if ({prefix}.wax(group, what)) {{",
            "        engine.setValue(group, key, 1);",
            "        engine.setValue(group, key, 0);",
            "    }",
            "};",
            "",
            "// SHIFT + hot cue 1 to 3: the beat is half a beat over, twice too fast, twice",
            "// too slow.",
            f"{prefix}.WAX_FIXES = [\"wax_beats_half\", \"wax_beats_halve\", \"wax_beats_double\"];",
            "",
        ]),
    ]


def generate_loops(profile, prefix):
    """A loop button that starts a new loop rather than recalling the old one.

    `reloop_toggle` alone re-enters the loop that was last set, which is wrong
    for a button the user presses wherever they happen to be: leave a loop,
    press again, and the deck jumps backwards to where the last one started.
    `beatloop_activate` alone cannot switch a loop off. Together they give the
    behaviour the panel implies -- press to loop here, press again to leave.
    """
    loops = profile.data.get("loop_buttons") or []
    if not loops:
        return []
    out = ["// Loop on/off, where 'on' means here and not where it was last time.",
           ""]
    for lp in loops:
        g = lp["group"]
        out += [
            f"{prefix}.{lp['id']} = function (ch, ctrl, value) {{",
            "    if (value === 0) {",
            "        return;",
            "    }",
            *thru_guard(profile, prefix, f'"{g}"',
                        [f'{prefix}.waxPress("{g}", "loop", "wax_loop_from_here");']),
            f'    if (engine.getValue("{g}", "loop_enabled") > 0) {{',
            f'        engine.setValue("{g}", "reloop_toggle", 1);',
            "    } else {",
            "        // Takes its length from beatloop_size, which the encoder",
            "        // sets, and its start from the play position.",
            f'        engine.setValue("{g}", "beatloop_activate", 1);',
            f'        engine.setValue("{g}", "beatloop_activate", 0);',
            "    }",
            "};",
            "",
        ]
    return out


def generate_actions(profile, prefix):
    """A button that writes one fixed value to one control.

    Needed whenever the value itself carries the meaning rather than just
    saying "pressed": `CloneFromDeck` takes the deck number to copy from, so a
    declarative binding would send it 127 and clone from a deck that does not
    exist.

    With `momentary` the press and the release go through as they are, for a
    button that is only here because of the thru guard. `on_thru` names a control
    that a press flips instead while the deck is on thru or has no track, `wax` what
    a press does for the record there: [what Mixxx has to be able to, control, value].

    With `pulse` a press on a deck with a track writes 1 and 0, for a SHIFT function:
    SHIFT may be let go of first, and then the release is another button's.

    `phones` is the deck whose headphone CUE the button is without SHIFT. If SHIFT is
    pressed while that is held, its release comes here.
    """
    actions = profile.data.get("actions") or []
    if not actions:
        return []
    out = ["// Buttons whose value means something other than 'pressed'.", ""]
    for a in actions:
        if a.get("momentary") or a.get("pulse"):
            g, k = a["group"], a["key"]
            out += [f"{prefix}.{a['id']} = function (ch, ctrl, value, status) {{",
                    "    var down = value > 0 && (status & 0xF0) !== 0x80;"]
            if a.get("phones") and takes(profile):
                i = [d["deck"] for d in _decks(profile)].index(a["phones"])
                out += ["    if (!down) {", f"        {prefix}.phonesTold({i}, false);", "    }"]
            instead = a.get("on_thru")
            if instead:
                tg, tk = instead
                out += [f'    if (down && ({prefix}.onThru("{g}") || !engine.getValue("{g}", "track_loaded"))) {{',
                        f'        engine.setValue("{tg}", "{tk}",',
                        f'            engine.getValue("{tg}", "{tk}") > 0 ? 0 : 1);',
                        "        return;", "    }"]
            else:
                record = a.get("wax") if profile.data.get("thru_wax") else None
                out += [f'    if (down && {prefix}.onThru("{g}")) {{',
                        *([] if not record else [
                            f'        if ({prefix}.wax("{g}", "{record[0]}")) {{',
                            f'            engine.setValue("{g}", "{record[1]}", {record[2]});',
                            "        }"]),
                        "        return;", "    }"]
            if a.get("pulse"):
                out += [f'    if (down && engine.getValue("{g}", "track_loaded") > 0) {{',
                        f'        engine.setValue("{g}", "{k}", 1);',
                        f'        engine.setValue("{g}", "{k}", 0);',
                        "    }"]
            else:
                out.append(f'    engine.setValue("{g}", "{k}", down ? 1 : 0);')
            out += ["};", ""]
            continue
        out += [
            f"{prefix}.{a['id']} = function (ch, ctrl, value) {{",
            "    if (value === 0) {",
            "        return;",
            "    }",
            f'    engine.setValue("{a["group"]}", "{a["key"]}", {a["value"]});',
            "};",
            "",
        ]
    return out


def generate_focus(profile, prefix):
    """Move library focus straight to the track list, and back.

    `GoToItem` only enters the track list from a leaf node in the tree; on a
    parent folder it expands instead, which leaves no way to reach the tracks
    without walking to the bottom. `[Library],focused_widget` is writable and
    goes there from anywhere.
    """
    spec = profile.data.get("library_focus")
    if not spec:
        return []
    a, b = spec.get("between", [2, 3])
    return [
        "// Library focus: straight to the track list from wherever the tree is.",
        "",
        f"{prefix}.{spec['id']} = function (ch, ctrl, value) {{",
        "    if (value === 0) {",
        "        return;",
        "    }",
        '    var now = engine.getValue("[Library]", "focused_widget");',
        f'    engine.setValue("[Library]", "focused_widget",',
        f"        now === {b} ? {a} : {b});",
        "};",
        "",
    ]
