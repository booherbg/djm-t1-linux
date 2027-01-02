# DJM-T1_Custom - Mixxx mapping

> Pioneer DJM-T1 Operating Instructions (DRB1610), MIDI assignment map, pages 28-29. Note names read with C-1 = 0, which reproduced 114 of the 116 captured bindings exactly. Bindings marked source: manual come from that table and have not been confirmed on the wire.

## What each control does

### Browse

| Control | MIDI | Mixxx |
|---|---|---|
| BROWSE | `CC 0` | `[Library]` `MoveVertical` |
| SHIFT + BROWSE | `CC 64` | `[Playlist]` `SelectPlaylist` |
| BROWSE PUSH | `NOTE 0` | `browsePush` (script) |
| SHIFT + BROWSE PUSH | `NOTE 64` | `browseShiftPush` (script) |

### CH1

| Control | MIDI | Mixxx |
|---|---|---|
| CH1 CUE | `NOTE 47` | `[Channel1]` `pfl` |
| SHIFT + CH1 CUE | `NOTE 111` | `[Channel1]` `bpm_tap` |
| CH1 TRIM | `CC 13` | `mixerA` (script) |
| SHIFT + CH1 TRIM | `CC 77` | `mixerA` (script) |
| CH1 VOLUME | `CC 21` | `mixerA` (script) |
| SHIFT + CH1 VOLUME | `CC 85` | `mixerA` (script) |

### CH2

| Control | MIDI | Mixxx |
|---|---|---|
| CH2 CUE | `NOTE 48` | `[Channel2]` `pfl` |
| SHIFT + CH2 CUE | `NOTE 112` | `[Channel2]` `bpm_tap` |
| CH2 TRIM | `CC 14` | `mixerB` (script) |
| SHIFT + CH2 TRIM | `CC 78` | `mixerB` (script) |
| CH2 VOLUME | `CC 22` | `mixerB` (script) |
| SHIFT + CH2 VOLUME | `CC 86` | `mixerB` (script) |

### Deck A

| Control | MIDI | Mixxx |
|---|---|---|
| ACTIVE A | `NOTE 43` | `bankA` (script) |
| SHIFT + ACTIVE A | `NOTE 107` | `downbeatA` (script) |
| SAMPLER mode ACTIVE A | `NOTE 44` | `samplerHoldA` (script) |
| SAMPLER mode, SHIFT + ACTIVE A | `NOTE 108` | `samplerRepeatA` (script) |
| AUTO LOOP A | `CC 9` | `[Channel1]` `beatloop_size` |
| SHIFT + AUTO LOOP A | `CC 73` | `[Channel1]` `beatjump` by `beatjump_size` |
| SAMPLER mode AUTO LOOP A | `CC 10` | `[Channel1]` `beatloop_size` |
| SAMPLER mode, SHIFT + AUTO LOOP A | `CC 74` | `[Channel1]` `beatjump` by `beatjump_size` |
| AUTO LOOP A Push | `NOTE 21` | `loopA` (script) |
| SHIFT + AUTO LOOP A Push | `NOTE 85` | `[Channel1]` `beatjump_size` through 1, 2, 4, 8, 16, 32 |
| SAMPLER mode AUTO LOOP A Push | `NOTE 22` | `loopA` (script) |
| SAMPLER mode, SHIFT + AUTO LOOP A Push | `NOTE 86` | `[Channel1]` `beatjump_size` through 1, 2, 4, 8, 16, 32 |
| Cue A | `NOTE 11` | `[Channel1]` `cue_default` |
| SHIFT + Cue A | `NOTE 75` | `absoluteA` (script) |
| FX1 Assign A | `NOTE 7` | `fx1Select1` (script) |
| SHIFT + FX1 Assign A | `NOTE 71` | `[Channel1]` `rate_temp_down` |
| FX2 Assign A | `NOTE 9` | `fx1Select2` (script) |
| SHIFT + FX2 Assign A | `NOTE 73` | `[Channel1]` `rate_temp_up` |
| Hot Cue 1 A | `NOTE 27` | `hotcueA1` (script) |
| SHIFT + Hot Cue 1 A | `NOTE 91` | `hotcueA1Clear` (script) |
| SAMPLER mode Hot Cue 1 A | `NOTE 28` | `samplerA1` (script) |
| SAMPLER mode, SHIFT + Hot Cue 1 A | `NOTE 92` | `samplerA1Eject` (script) |
| Hot Cue 2 A | `NOTE 31` | `hotcueA2` (script) |
| SHIFT + Hot Cue 2 A | `NOTE 95` | `hotcueA2Clear` (script) |
| SAMPLER mode Hot Cue 2 A | `NOTE 32` | `samplerA2` (script) |
| SAMPLER mode, SHIFT + Hot Cue 2 A | `NOTE 96` | `samplerA2Eject` (script) |
| Hot Cue 3 A | `NOTE 35` | `hotcueA3` (script) |
| SHIFT + Hot Cue 3 A | `NOTE 99` | `hotcueA3Clear` (script) |
| SAMPLER mode Hot Cue 3 A | `NOTE 36` | `samplerA3` (script) |
| SAMPLER mode, SHIFT + Hot Cue 3 A | `NOTE 100` | `samplerA3Eject` (script) |
| Hot Cue 4 A | `NOTE 39` | `hotcueA4` (script) |
| SHIFT + Hot Cue 4 A | `NOTE 103` | `hotcueA4Clear` (script) |
| SAMPLER mode Hot Cue 4 A | `NOTE 40` | `samplerA4` (script) |
| SAMPLER mode, SHIFT + Hot Cue 4 A | `NOTE 104` | `samplerA4Eject` (script) |
| LOAD A | `NOTE 1` | `loadA` (script) |
| SHIFT + LOAD A | `NOTE 65` | `cloneFromB` (script) |
| Mode Select A | `NOTE 25` | `selectA` (script) |
| Play A | `NOTE 3` | `[Channel1]` `play` |
| SHIFT + Play A | `NOTE 67` | `relativeA` (script) |
| SYNC A | `NOTE 5` | `[Channel1]` `sync_enabled` |
| SHIFT + SYNC A | `NOTE 69` | `[Channel1]` `sync_leader` |

### Deck B

| Control | MIDI | Mixxx |
|---|---|---|
| ACTIVE B | `NOTE 45` | `bankB` (script) |
| SHIFT + ACTIVE B | `NOTE 109` | `downbeatB` (script) |
| SAMPLER mode ACTIVE B | `NOTE 46` | `samplerHoldB` (script) |
| SAMPLER mode, SHIFT + ACTIVE B | `NOTE 110` | `samplerRepeatB` (script) |
| AUTO LOOP B | `CC 11` | `[Channel2]` `beatloop_size` |
| SHIFT + AUTO LOOP B | `CC 75` | `[Channel2]` `beatjump` by `beatjump_size` |
| SAMPLER mode AUTO LOOP B | `CC 12` | `[Channel2]` `beatloop_size` |
| SAMPLER mode, SHIFT + AUTO LOOP B | `CC 76` | `[Channel2]` `beatjump` by `beatjump_size` |
| AUTO LOOP B Push | `NOTE 23` | `loopB` (script) |
| SHIFT + AUTO LOOP B Push | `NOTE 87` | `[Channel2]` `beatjump_size` through 1, 2, 4, 8, 16, 32 |
| SAMPLER mode AUTO LOOP B Push | `NOTE 24` | `loopB` (script) |
| SAMPLER mode, SHIFT + AUTO LOOP B Push | `NOTE 88` | `[Channel2]` `beatjump_size` through 1, 2, 4, 8, 16, 32 |
| CUE B | `NOTE 12` | `[Channel2]` `cue_default` |
| SHIFT + CUE B | `NOTE 76` | `absoluteB` (script) |
| FX1 Assign B | `NOTE 8` | `fx2Select1` (script) |
| SHIFT + FX1 Assign B | `NOTE 72` | `[Channel2]` `rate_temp_down` |
| FX2 Assign B | `NOTE 10` | `fx2Select2` (script) |
| SHIFT + FX2 Assign B | `NOTE 74` | `[Channel2]` `rate_temp_up` |
| Hot Cue 1 B | `NOTE 29` | `hotcueB1` (script) |
| SHIFT + Hot Cue 1 B | `NOTE 93` | `hotcueB1Clear` (script) |
| SAMPLER mode Hot Cue 1 B | `NOTE 30` | `samplerB1` (script) |
| SAMPLER mode, SHIFT + Hot Cue 1 B | `NOTE 94` | `samplerB1Eject` (script) |
| Hot Cue 2 B | `NOTE 33` | `hotcueB2` (script) |
| SHIFT + Hot Cue 2 B | `NOTE 97` | `hotcueB2Clear` (script) |
| SAMPLER mode Hot Cue 2 B | `NOTE 34` | `samplerB2` (script) |
| SAMPLER mode, SHIFT + Hot Cue 2 B | `NOTE 98` | `samplerB2Eject` (script) |
| Hot Cue 3 B | `NOTE 37` | `hotcueB3` (script) |
| SHIFT + Hot Cue 3 B | `NOTE 101` | `hotcueB3Clear` (script) |
| SAMPLER mode Hot Cue 3 B | `NOTE 38` | `samplerB3` (script) |
| SAMPLER mode, SHIFT + Hot Cue 3 B | `NOTE 102` | `samplerB3Eject` (script) |
| Hot Cue 4 B | `NOTE 41` | `hotcueB4` (script) |
| SHIFT + Hot Cue 4 B | `NOTE 105` | `hotcueB4Clear` (script) |
| SAMPLER mode Hot Cue 4 B | `NOTE 42` | `samplerB4` (script) |
| SAMPLER mode, SHIFT + Hot Cue 4 B | `NOTE 106` | `samplerB4Eject` (script) |
| LOAD B | `NOTE 2` | `loadB` (script) |
| SHIFT + LOAD B | `NOTE 66` | `cloneFromA` (script) |
| Mode Select B | `NOTE 26` | `selectB` (script) |
| Play B | `NOTE 4` | `[Channel2]` `play` |
| SHIFT + Play B | `NOTE 68` | `relativeB` (script) |
| SYNC B | `NOTE 6` | `[Channel2]` `sync_enabled` |
| SHIFT + SYNC B | `NOTE 70` | `[Channel2]` `sync_leader` |

### FX1

| Control | MIDI | Mixxx |
|---|---|---|
| FX1_1 Level | `CC 3` | `fx1Level1` (script) |
| FX1_1 On | `NOTE 15` | `fx1Slot1` (script) |
| SHIFT + FX1_1 On | `NOTE 79` | `favorite1` (script) |
| FX1_2 Level | `CC 5` | `fx1Level2` (script) |
| FX1_2 On | `NOTE 17` | `fx1Slot2` (script) |
| SHIFT + FX1_2 On | `NOTE 81` | `favorite2` (script) |
| FX1_3 Level | `CC 7` | `fx1Level3` (script) |
| FX1_3 On | `NOTE 19` | `fx1Slot3` (script) |
| SHIFT + FX1_3 On | `NOTE 83` | `favorite3` (script) |
| FX1 DRY/ WET | `CC 1` | `fx1Mix` (script) |
| FX1 ON | `NOTE 13` | `fx1On` (script) |
| SHIFT + FX1 ON | `NOTE 77` | `fx1NextChain` (script) |

### FX2

| Control | MIDI | Mixxx |
|---|---|---|
| FX2_1 Level | `CC 4` | `fx2Level1` (script) |
| FX2_1 On | `NOTE 16` | `fx2Slot1` (script) |
| SHIFT + FX2_1 On | `NOTE 80` | `favorite4` (script) |
| FX2_2 Level | `CC 6` | `fx2Level2` (script) |
| FX2_2 On | `NOTE 18` | `fx2Slot2` (script) |
| SHIFT + FX2_2 On | `NOTE 82` | `favorite5` (script) |
| FX2_3 Level | `CC 8` | `fx2Level3` (script) |
| FX2_3 On | `NOTE 20` | `fx2Slot3` (script) |
| SHIFT + FX2_3 On | `NOTE 84` | `favorite6` (script) |
| FX2 DRY/ WET | `CC 2` | `fx2Mix` (script) |
| FX2 On | `NOTE 14` | `fx2On` (script) |
| SHIFT + FX2 On | `NOTE 78` | `fx2NextChain` (script) |

### Global

| Control | MIDI | Mixxx |
|---|---|---|
| SHIFT | `NOTE 127` | `[Wax]` `shift` |

### Other

| Control | MIDI | Mixxx |
|---|---|---|
| SNAP | `NOTE 49` | `quantizeAll` (script) |
| SHIFT + SNAP | `NOTE 113` | `slipAll` (script) |

## Where this departs from the TRAKTOR mapping

The panel was designed around TRAKTOR, and a few of its
functions have no Mixxx counterpart. Each one below is a
deliberate substitution, not an oversight.

- Each FX section plays two effect units on one deck: FX1 units 1 and 2 on deck 1, FX2 units 3 and 4 on deck 2. The mapping sets that routing every time it starts. The ASSIGN buttons are grouped by deck, and each deck's pair picks which of its two units the FX section controls: under deck A, FX1 ASSIGN picks unit 1 and FX2 ASSIGN unit 2; under deck B, FX1 ASSIGN picks unit 3 and FX2 ASSIGN unit 4. The lit button says which. The section's ON, DRY/WET, level knobs and effect buttons all follow it. What DRY/WET turns is picked for each unit by a button on the fx page, which remembers it: 'knob: filter' (units 1 and 3 to begin with), 'knob: super', the unit's super knob, which moves every effect's meta knob at once (units 2 and 4), or 'knob: d/w', its dry/wet mix. Super and d/w are picked up where they stand, with no jump. SHIFT + ASSIGN keeps the stock pitch bend.
- Picking a unit changes only what the section controls. Each unit keeps its own on/off state, so both of a deck's units can run at once and one left on keeps playing while the other is adjusted. After a switch the knobs pick up the new unit's settings by soft takeover: a knob does nothing until it passes the value the unit already has.
- The filter on DRY/WET is Mixxx's own for the deck (its quick effect), not one of the units' effects: it takes up no slot, FX ON does not switch it, and a record on thru goes through it too. Left of the middle it takes the highs away, right of it the lows, and in the middle it is off. How it sounds is not the mapping's: Mixxx's own is silent at both ends, and a live-loop Mixxx also has the filter of a DJ mixer, which leaves the kick or the hats there ([Wax],filter; options > controller > 'split cue, filter'). It is where the knob is, with nothing to pick up; the mixer does not say where its knobs stand until they move, so after a start it is off until the first turn. Selecting the other unit leaves it as it is. A live-loop Mixxx has such a filter for each sampler as well: with [Wax],filter_loop on (options > sampler pads > filter knob in the stems) the knob is for a loop while the four buttons are its stems, and then it has to come by where that filter was left before it turns it.
- The CH1/CH2 faders, TRIM, HI/MID/LOW and the crossfader do not move Mixxx's, since the analog mixer already does them and mapping them would apply them twice. Mixer-section MIDI (the CH1/CH2 buttons) can stay off. If a channel's button is lit, the script notes where TRIM and the fader are, for three things only: how loud a loop of a record is in the sampler that it goes to, split cue, and a sampler that is heard in the headphones only (below). A Mixxx whose SELECT buttons take from the record is told as well ([ChannelN],wax_mixer_trim and wax_mixer_fader: what each of them does, as a factor). It goes by where they were last if the button is switched off again.
  With split cue on (options > controller, off to begin with), a deck whose fader is all the way down has itself on the left and what the room hears on the right. Leave both buttons lit then: with one switched off Mixxx does not learn that the fader opens, and the room would hear the split.
- FX ON switches the selected effect unit on and off through its master enable, and its light shows that enable. SHIFT+FX ON steps that unit's chain preset, which nothing else on this panel reaches.
- SNAP is TRAKTOR's snap-to-grid and SHIFT+SNAP its quantize. Mixxx has only quantize, so SNAP drives quantize on both decks and SHIFT+SNAP drives slip.
- SHIFT + the six effect buttons are library favorites (they need Mixxx patch 0014): FX1-1 to FX1-3 are favorites 1-3 and FX2-1 to FX2-3 favorites 4-6. Select anything in the library's sidebar - a Rekordbox or Serato playlist on a DJ's drive, a crate, a playlist, a folder - and hold SHIFT + a button for a second: its light flashes and SNAP blinks three times, and letting go then stores it. A tap of SHIFT + that button then jumps to it from any page, on the library page with the track list focused. A favorite on a drive that is not plugged in does nothing. When the same drive comes back it works again once the drive has been opened in the sidebar, since favorites are kept by the drive's mount path; a different drive never matches. Let go of the button before SHIFT. Effects are chosen on the fx page's selectors instead of by SHIFT + effect button, and SHIFT + an effect knob still does nothing: these are absolute knobs, so choosing by knob would make the effect depend on where the knob sits.
- ACTIVE A/B, which switches that deck's four cue buttons between hot cues 1-4 and 5-8, also publishes the deck's bank as [TerminalWide],hotcue_bank_1 and _2 (0 = cues 1-4, 1 = 5-8). The Terminal-wide skin's four-cue row follows it, so the screen shows the four cues the buttons address. With a skin that has no such control the bank stays private to the mapping, as before.
- SELECT's CROSS FADER CONTROL shift function is not mapped. What SELECT itself does is the firmware's: it re-addresses the section, so both of its layers are bound at once and Mixxx never needs to know which is showing. The mapping is told of SELECT only for the way back from the parts of a loop (below). What the second layer does is the Terminal-wide skin's choice: options > controller > 'select: hot cues and' sets [TerminalWide],pad_mode to sampler (0), cue loop (1) or loop roll (2), and the mapping follows it from the moment the skin loads. Under a skin without that control it stays the sampler.
- In SELECT's second layer: as the sampler, a button plays or stops its sampler (an empty one loads the selected track), SHIFT + button ejects, ACTIVE switches between play-while-held and toggle, SHIFT + ACTIVE switches repeat; what more the live-loop Mixxx makes of these buttons is said below. As cue loop, a button starts a loop at its hot cue, as long as the deck's loop length, and pressing it again leaves the loop; an empty button sets a hot cue there first. ACTIVE switches cues 1-4 and 5-8 as in hot cue mode, and SHIFT + button clears the cue. As loop roll, a button rolls 1/8, 1/4, 1/2 or 1 beat while held, with slip, so on release the track carries on from where it would have been; ACTIVE (lit) switches the buttons to 1/32, 1/16, 1/8 and 1/4. Each button's light shows a sampler that holds something, a hot cue that exists, or a roll that is running. AUTO LOOP does the same in both layers: loop length, loop on/off, and with SHIFT the beatjump and its length. Except for the sampler: there SHIFT + AUTO LOOP is the volume of the side's four samplers, as printed on the panel (SAMPLE VOLUME), and SHIFT + push puts it back (not on thru, where that push loops the beats that just played).
- BROWSE PUSH moves between the Terminal-wide skin's pages: off the library page it opens the library, and in the library's track list it goes back to the decks. In the tree it still expands a folder or opens a crate. SHIFT + BROWSE PUSH opens the library on the tree, or swaps focus between the tree and the track list. LOAD A/B go back to the decks once the deck has actually taken the track; a rejected load stays put. With a skin that has no [Tab] pages, all of these behave as before.
- SHIFT + AUTO LOOP is beatjump: SHIFT + turn jumps back or forward by the deck's beatjump length, one jump per detent, and SHIFT + push steps that length through 1, 2, 4, 8, 16 and 32 beats and round again. The length shows on the deck's beatjump row when the options page shows it. While the SELECT buttons are the samplers' it is their volume instead. The stock mapping's SHIFT + turn moved the loop instead.
- The decks are kept in Mixxx's Main mix at every start ([ChannelN],main_mix 1), because Mixxx applies effect units (and its own deck volume and crossfader) only to channels in Main: with main_mix 0 a deck reaches its output dry, and every effect is silent. They reach the mixer on their own USB outputs (1/2 and 3/4). Main itself is left unassigned in Sound Hardware, so the decks are not heard twice; the samplers, which sit in the centre of the crossfader, go to USB 5/6 (the DJM-T1's master return) through the centre bus output instead. Mixxx's crossfader is unmapped and stays centred, where its additive curve passes both decks at full level.
- While a deck is on thru its CUE, hot cue, loop, roll and beatjump controls do nothing: the record is playing, and the track still loaded is not to be touched. SHIFT + CH CUE (TAP), which would rewrite that track's beatgrid, starts the record's tempo again instead, as it does on a deck with no track (the bpm box says wax).
- With the live-loop Mixxx those controls work on the record instead, each with its switch on the options page: AUTO LOOP turns the loop's length (1 to 16 beats), a push loops the record from the nearest beat, SHIFT + push loops the beats that just played; while it loops, a push goes back to the record at the end of the bar and SHIFT + push on the next beat. The four hot cue lights count the beats 1-2-3-4, and pressing one says that this beat is that number. While a loop plays, the four are the beats of its bar instead (of a loop of 2 or 1, its quarters), and the lights show which one is heard: what a press does is chosen with 'hot cue pads' on the options page. Repeat: held, that beat plays again and again. Jump: the loop goes on from there, up to the end of the bar. Chop: like repeat, in halves, quarters and eighths after a beat each. Let go of, the loop is where it would have been. SHIFT + hot cue 1 moves the beats over by half a beat, 2 halves the tempo, 3 doubles it; 4 takes the vocals out of the record and brings them back, an experiment that is off to begin with ([ChannelN],wax_no_vocals, while wax_live_ready is 1); SHIFT + AUTO LOOP nudges the beats by 2 ms (not while the SELECT buttons are the samplers').
- With 'keep loops in them, too' on (options > sampler pads > how they work; it is on to begin with), the four hot cue buttons of a deck on thru also keep its loops. Mixxx does all of it: the mapping only tells it that a button is pressed and that it is let go of ([ChannelN],wax_cue_1 to _4, and with SHIFT wax_cue_shift_1 to _4, while wax_can_cue is 1), and its light is what Mixxx says (wax_cue_N_lamp). Tapped while a loop plays, an empty one keeps that loop. A full one brings its loop in on the next 1, in place of the record or of the loop that plays, and tapped while it plays it lets go of it at the end of the bar. Held for 0.3 s while a loop plays, any of them plays its beat as described above. Empty, and without a loop, they count as described above. SHIFT + tap is what it was; with SHIFT held for 0.8 s a full one is emptied, and an empty one gets back what was in it last. A full button's light is on but for its beat; off for a moment on every beat while its loop is heard; and blinks fast while that is about to come in. A button that is pressed again within 50 ms of being let go of sticks: that is no press.
- With 'pads: loops' on (options > controller; it is on to begin with, and needs 'record tools' and 'throw' under records), the SELECT buttons as the samplers collect loops of the record on thru and play them. The four on the left are for deck 1, the four on the right for deck 2, and AUTO LOOP says how many beats a button takes. Mixxx does all of it, and the same for a touch on the screen: the mapping only tells it that a button is pressed and that it is let go of ([SamplerN],wax_pad, and with SHIFT wax_pad_shift).

  | The sampler | a press | SHIFT + press |
  |---|---|---|
  | is empty, and the deck is on thru | takes 4, 8 or 16 beats from the nearest 1, unheard | held for 0.8 s: what was in it last is back |
  | is taking | that is enough: it ends with the nearest of 1, 2 or 4 bars | drops it |
  | is ready | starts on the next 1 | held for 0.8 s: empties it |
  | is about to start | does not start | does not start |
  | plays | stops at once | stops at once |

  SHIFT can be on without anybody meaning it: two quick presses lock it, and then it is on until the next one. So a tap with SHIFT never empties anything, and while SHIFT is on every field on the screen says what a press would do. That needs a djm_midi that reads SHIFT from the mixer ([Wax],shift). A button that is pressed again within 50 ms after it was let go of sticks, and that press does not count.

  'pads start' and 'pads stop' on the options page make a loop start at once, in step and where it would be had it been playing all along, and stop at the end of its bar. The loop that has taken the place of the record always stops at the end of the bar, for there the record is back; pressed once more, at once.

  With 1 or 2 on AUTO LOOP a button takes that many beats, from the nearest beat. If nobody has said where the 1 is since the needle came down, the press says it. A press that is up to a quarter of a beat late starts the loop at once, and in step. While the deck itself loops the record, a tap on an empty button hands that loop over and the record is quiet; held for 0.4 s, it takes a silent copy and the deck loops on. If the deck is not on thru, an empty button loads the track that is selected in the library. A sample that is no loop starts and stops at once.

  The light is Mixxx's as well ([SamplerN],wax_pad_lamp): it blinks fast while the sampler takes, or is about to start or stop; it is on when the sampler is ready, and goes off for a moment on every beat while it plays; three blinks say that nothing could be taken, because there is no beat yet, for example.

  With ACTIVE lit a button that has something in it plays it for as long as it is held, at once, a loop from its 1 on the nearest beat; an empty one takes, as it does without. SHIFT + ACTIVE (repeat, for samples that are no loops) and SHIFT + AUTO LOOP (how loud the four are) stay what they are.
- With 'pads: parts' on as well (options > controller, on to begin with; it needs the appliance's djm-stems), a loop that is in a sampler is taken apart in the background into drums, bass, vocals and other. Its button held for 0.4 s leads to them: from then on the deck's four buttons are the drums, bass, vocals and the rest of that loop, each lit while that part is heard. While they are still on their way all four are lit for a moment every second and do nothing, and then they are there. On the screen the four are lamps in the loop's field: a light goes round them until they are there.

  | While they are its parts | |
  |---|---|
  | a press | the part is off, or on again: it rings out, or comes back within half a beat |
  | held for longer | the part is off (or on) until it is let go of |
  | SHIFT + press | only this part; once more, all four |
  | SELECT, ACTIVE, or a touch on the loop's name | back to the loops |

  With SELECT the mixer itself goes to its hot cues, and nobody can tell it not to. So from then on those are the loops' buttons, with the lights of there (green), until SELECT is pressed once more; the press after that leads to the hot cues. 'stems on/off' on the options page is what turning a part off sounds like: cut, fade or echo.

  What was turned off stays off, back among the loops as well. With 'pads: parts' on a loop starts and stops as its button is let go of, and not as it is pressed, so that holding it changes nothing. If it has no parts, a hold says so and does nothing else. What counts for being a little late is when it was pressed. With ACTIVE lit a button plays its loop for as long as it is held, so there the way to the parts is the loop's field on the screen, held. It is [ChannelN],wax_parts_of, the number of the sampler, and [SamplerN],wax_part_1 to 4.
- With 'pads: loops' off, or in a live-loop Mixxx that does not have it, an empty button of the samplers takes only the loop that the deck is playing just then: it blinks until the loop is there, the sampler goes on with it from the next beat, and the deck is quiet until the needle is lifted or AUTO LOOP is pushed, which brings the record back. The loop stays in the slot. The button stops it and plays it again, in time with whatever is playing then, and a new record on the deck does not stop it. If its beats come between those of what else plays, SHIFT + button moves it over by half a beat, and once more moves it back. Turned down to nothing it counts as stopped: the button starts it again, SHIFT + button empties the slot. The four buttons on the left take the loop of deck 1 only, those on the right that of deck 2.
- SHIFT + ACTIVE in hot cue mode says: this is the 1. The numbered bar lines of the track on the deck move to the nearest beat; pressed between two lines, more than a third of a beat from both, the lines move by half a beat too. That is saved with the track. It is [ChannelN],beats_downbeat_here; in a Mixxx without that nothing happens. On thru it does what CUE does there: this beat of the record is the 1, and the track that is still loaded is left alone.
- The headphone CUE buttons turn Mixxx's headphone CUE of the deck on and off, as the mixer does its own with the same press. Mixxx is also told for how long one is held ([ChannelN],wax_listen). Meanwhile the buttons of the samplers are for listening: if the fader of that channel is all the way down, the sampler starts at once, in the place of that deck, and only the DJ hears it. That is so with ACTIVE lit too. It ends with the next press, as CUE is let go of, or as soon as the fader opens. Like split cue it needs CH1 and CH2 lit, and options > controller switches it off ([Wax],listen). In a Mixxx without it CUE is what it was.

## Set at every start

State the mapping depends on, asserted each time it loads. If a
required value does not take, nothing below it is applied.

| Mixxx | Value | |
|---|---|---|
| `[EffectRack1_EffectUnit1]` `group_[Channel1]_enable` | 1 |  |
| `[EffectRack1_EffectUnit1]` `group_[Channel2]_enable` | 0 |  |
| `[EffectRack1_EffectUnit2]` `group_[Channel1]_enable` | 1 |  |
| `[EffectRack1_EffectUnit2]` `group_[Channel2]_enable` | 0 |  |
| `[EffectRack1_EffectUnit3]` `group_[Channel1]_enable` | 0 |  |
| `[EffectRack1_EffectUnit3]` `group_[Channel2]_enable` | 1 |  |
| `[EffectRack1_EffectUnit4]` `group_[Channel1]_enable` | 0 |  |
| `[EffectRack1_EffectUnit4]` `group_[Channel2]_enable` | 1 |  |
| `[Channel1]` `main_mix` | 1 |  |
| `[Channel2]` `main_mix` | 1 |  |

## Sends MIDI, deliberately unmapped

Mostly addresses the hardware emits for a TRAKTOR function
that does not exist here, or that the manual lists as having
no function at all. They are left free on purpose.

- CH1 HI (`CC 15`)
- CH1 LOW (`CC 19`)
- CH1 MID (`CC 17`)
- CH2 HI (`CC 16`)
- CH2 LOW (`CC 20`)
- CH2 MID (`CC 18`)
- CROSSFADER (`CC 23`)
- SHIFT + CH1 HI (`CC 79`)
- SHIFT + CH1 LOW (`CC 83`)
- SHIFT + CH1 MID (`CC 81`)
- SHIFT + CH2 HI (`CC 80`)
- SHIFT + CH2 LOW (`CC 84`)
- SHIFT + CH2 MID (`CC 82`)
- SHIFT + CROSSFADER (`CC 87`)
- SHIFT + FX1 DRY/ WET (`CC 65`)
- SHIFT + FX1_1 Level (`CC 67`)
- SHIFT + FX1_2 Level (`CC 69`)
- SHIFT + FX1_3 Level (`CC 71`)
- SHIFT + FX2 DRY/ WET (`CC 66`)
- SHIFT + FX2_1 Level (`CC 68`)
- SHIFT + FX2_2 Level (`CC 70`)
- SHIFT + FX2_3 Level (`CC 72`)
- SHIFT + Mode Select A (`NOTE 89`)
- SHIFT + Mode Select B (`NOTE 90`)

## Analog, sends nothing

Verified silent during calibration, so correctly absent:

Booth, CF Curve, CF Reverse, CH1 Midi, CH2 Midi, HP Level, HP Mix, Master, Mic Aux High, Mic Aux Low, Mic Aux Select, Mic Aux Volume, UTILITY.
