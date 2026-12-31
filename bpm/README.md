# djmt1-bpm: the tempo, and the key, of a record that is playing

Mixxx knows the tempo of a file because it analysed the file beforehand. It
knows nothing about an ordinary record on a deck switched to thru.
`djmt1-bpm` listens to the mixer's capture stream and says, once a second per
deck, what tempo it hears.

```sh
make -C bpm                      # C11 and libm only: cc -std=c11 -O2 -o djmt1-bpm djmt1_bpm.c -lm
arecord -q -D hw:DJMT1Audio,1 -c 6 -f S24_3LE -r 48000 -t raw | bpm/djmt1-bpm
```

`hw:DJMT1Audio,1` is the kernel driver's monitor PCM (load `djmt1_audio` with
`monitor=1`, see [../kernel/README.md](../kernel/README.md)): a copy of what
Mixxx is capturing on device 0, so audio arrives only while Mixxx has the card
open. Deck 1 is channels 1-2, deck 2 is channels 3-4; channels 5-6 (the
master) are ignored.

## Output

One line per deck per second of audio, flushed:

```
<deck> <state> <bpm> <confidence> <level>
1 locked 124.02 0.71 -17.4
2 timecode 0.00 0.00 -15.9
```

| Field | |
|---|---|
| state | `silent`: the needle is not in a groove that goes round ([how it knows](#is-the-needle-down)). `timecode`: a control record. `listening`: audio, but no tempo it would stand behind. `locked`: `bpm` is the tempo. |
| bpm | two decimals; `0.00` unless locked |
| confidence | 0 to 1: how well the last five seconds repeat at that tempo. It falls in a breakdown while the tempo is held. |
| level | RMS of the deck's two channels over the second, dB below full scale (a full-scale sine reads -3.0) |

When no audio arrives at all for two seconds (nothing is capturing on device
0), both decks read `silent` at -120.0, once a second.

## Options

| | |
|---|---|
| `--range LO:HI` | The tempos reported, default `75:150`. See below. |
| `--channels N` | Interleaved channels on stdin, default 6. With 2 there is one deck: `ffmpeg -i x.mp3 -ac 2 -ar 48000 -f s16le - \| djmt1-bpm --channels 2 --format s16`. |
| `--format s24\|s16` | 3-byte or 2-byte little-endian samples, default `s24`. The rate is always 48 kHz. |
| `--hold S` | How long a tempo is kept with no beat to hear, default 30. |
| `--beats` | Also a line per beat (`1 beat 12.345`) and, before there is a tempo, per hit. |
| `--key` | Also each deck's musical key. See [Key](#key) below. |
| `--debug` | Adds the unconstrained estimate and its score, and the timecode measures, to each line. |

## Half or double

A beat detector finds how often the music repeats, which fixes the tempo only
up to a factor of two: 87 and 174 fit a drum and bass record equally well.
`--range` settles it. The default, 75 to 150, is exactly one octave, so every
tempo has exactly one reading in it and the choice never flickers: 174 reads
87.00, 70 reads 140.00. A hip hop DJ might prefer `--range 60:120`, a drum and
bass DJ `--range 90:180`. A narrower range (`--range 110:140`) is allowed, but
a record with no octave inside it then gets a wrong reading or none.

The range applies when a tempo is first found. After that the reading follows
the record, also across the edge: a 148 BPM record pitched up reads 151, not
75.5.

## How it works

Each deck is mixed to mono and decimated to 12 kHz. Every 5 ms a 43 ms
spectrum is taken, gathered into 17 bands, scaled by the recent peak level (so
a quiet pressing and a loud one look alike) and log-compressed; the rises
since 10 ms before, summed over the bands, make an onset curve at 200 points
a second.

Once a second the curve's last 16 s (less, just after the music starts) are
autocorrelated out to a lag of 8 s. A tempo's score is the autocorrelation at
one, two, three... beats out to 4 s, averaged, and that average averaged
again with the autocorrelation at four and at eight beats: the bar. The
best-scoring tempo in the range is the estimate. The far lags are what make
it precise: four seconds out, a 0.1% error in the beat length is 4 ms.

The bar is for broken beats. A breakbeat's kicks and snares do not fall the
same from one beat to the next, so its curve repeats about as well after five
quarters or three halves of a beat as after one, and the beats alone can make
128 read as 102.4 or 146 as 97.3. It does repeat after four beats and after
eight. The bar counts once the stretch is long enough to hold the lag of
eight beats, from 8 s of music at 150 BPM to 16 s at 75: on less, those two
lags are noise.

- **Locking**: three estimates in a row within 1% of each other, each scoring
  0.20 or more, on at least 6 s of music. So the first reading comes about 7 s
  after the beat starts.
- **Following**: once locked, only tempos within 8% of the lock are searched.
  The last 5 s are also scored alone; when they fit a tempo more than 0.7%
  away clearly better, twice running, the pitch fader has moved, and the
  analysis starts again from those 5 s.
- **Holding**: when the last 5 s no longer repeat at the tempo (a breakdown)
  the reading stays as it was for `--hold` seconds, then the state goes back
  to listening. Three seconds with the needle up end it at once: what comes
  next is another record. A stop in the music does not, however quiet it is.
- **Changing its mind**: a different tempo that scores a quarter better than
  the held one for five seconds takes over (a first lock on a misleading
  intro, or the next record with no gap). So does one that has been the best
  fit of all for ten seconds, by however little: that is how a broken beat
  gets from a first reading of two thirds of its tempo to its tempo once the
  bars have been heard, 15 to 30 s in. The octave of the held tempo does not
  count (a record pitched out of the range). Ten seconds are not enough
  against a tempo that has long fitted better: for the usual mix-ups (two
  thirds, three and four fifths... of the tempo) how much better the held
  one fitted is added up, the last 40 s counting most, and only when the
  other has made up for it does it take over.
- **In a breakdown**: a tempo that was heard for 30 s is this music's own. Once
  its beat fits half as well as it usually does, none of the usual mix-ups
  takes over, however well it fits: the echo of a dotted note, with no drums
  over it, is a beat of its own at two thirds of the tempo. While the beat is
  away the tempo hardly moves. When it is back the analysis starts again from
  its last 5 s, and when it was away for longer than `--hold`, the same tempo
  is looked for first. After 90 s the music may have changed for good, and all
  of this ends, or as soon as the music stops.
- **A stop**: a second with nothing in it but the groove, 33 dB below the music's
  peaks above 300 Hz (the rumble is below that), or a moment with the needle up.
  The same track can go on after it, or the next one. So the tempo is still held,
  and is the first to be tried when there is music again, on what comes from then
  on alone. If it does not fit, or another fits a third better, the other is taken
  as soon as it would be on a new record. A second like that never gets a tempo of
  its own, so the run-out groove has none.
- **One track running into the next**, with no stop: after 5 s without its beat
  the tempo is followed no more than 2% up or down, unless what is there is the
  best fit of all. A part of the next track's tempo can be near the old one.
- **Timecode**: a control record is a 1 kHz tone, left and right equally loud
  and a quarter cycle apart. A second in which 60% of the spectra are one tone
  between 250 Hz and 3 kHz, and the two channels are uncorrelated, is
  timecode; the state then lasts until two seconds pass without either.
- **Not a beat**: a score counts only as far as the curve repeats at the beat
  itself and not just at a multiple. The click of a run-out groove, once per
  turn, would otherwise read 100.00 at 33 rpm. In drum and bass next to nothing
  repeats after one beat, but it does after a half and after two, and those two
  together count as well. In a run-out groove they do not repeat either.

## Is the needle down?

How loud it is does not say so. A hand on the tone arm makes the needle rumble
as loud as quiet music, and click, and a stop in the music on a clean record
is quieter than that. The first version went by the level, three seconds below
-60 dB, and got both wrong: when the owner had the needle in the hand for six
seconds, to change the stylus, it took that for music.

But a groove hisses, all the time, also between two tracks and in the run-out.
So `djmt1_needle.h` listens above 4 kHz, 10 ms at a time. On the owner's
records, with a worn stylus and with a good one:

| above 4 kHz, dB below full scale | |
|---|---|
| in the groove, in the quietest places of 55 minutes | -80 to -92, for 10 ms once -96 |
| in the air, in the hand, or with the record held | -95 to -105, and clicks |
| the mixer's input by itself | -103 to -105 |

When there is no hiss for 0.24 of the last 0.34 s, the needle is up. That noticed
the owner lifting the needle or holding the record eleven times out of eleven,
after 0.22 to 0.36 s, and in the groove there were never two such blocks in a row. Mixxx's live loop goes by the same file.

It takes a record. A player that makes no noise of its own, on a line input,
sounds like a needle in the air wherever its music has nothing above 4 kHz.

## How well

Measured on a Mac against the tempos Mixxx's analyser gave 117 files of dance,
disco, rock and pop, the first two minutes of each played from the start. 60
were used to set the thresholds, 57 kept back and run once at the end. "Before"
is the detector without the bar (the first version), on the same runs.

| | tuning (60), before | now | held out (57), before | now |
|---|---|---|---|---|
| reading within 0.5 BPM of Mixxx (median of the last 30 locked seconds) | 54 (90%) | 54 (90%) | 46 (81%) | 48 (84%) |
| the same, counting half and double as right | 54 (90%) | 54 (90%) | 49 (86%) | 51 (89%) |
| locked seconds more than 0.5 BPM from Mixxx | 11.2% | 10.9% | 20.5% | 16.9% |
| the same, half and double allowed | 11.2% | 10.9% | 16.2% | 12.6% |
| locked seconds more than 2% from Mixxx, half and double allowed | 4.6% | 4.6% | 9.8% | 6.1% |
| time to the first reading: median, 90th percentile, longest | 7, 20, 114 s | 7, 20, 101 s | 7, 24, 65 s | 7, 24, 65 s |
| tracks with a reading within 12 s | 52 | 52 | 41 | 40 |

The two held-out tracks that gained are the two the first version had wrong
for the whole two minutes: a 146 BPM psytrance track that read 97.36 (two
thirds), now 146.0 from second 33, and a 128 BPM breakbeat track that read
128 for half a minute and then 102.38 (four fifths), now 128.0 throughout.
Both were known when the bar was added, so they are not an unseen test of it.
Unseen: two more held-out tracks lost a wrong stretch (28 and 23 wrong
seconds, now 8 and 0), and no track of either set has over five wrong seconds
more than before.

That is from the start of each file. A needle lands anywhere, so the same
files were also played for 100 s from six places each (from 0 to 140 s in;
610 runs of 108 files, without the nine whose tempo in Mixxx is itself in
doubt):

| | all, before | now | breaks and big beat (80 runs, 14 files), before | now |
|---|---|---|---|---|
| seconds within 1% of Mixxx, of all seconds | 84.6% | 85.9% | 86.0% | 89.8% |
| no tempo yet, or none | 9.3% | 9.0% | 9.2% | 9.0% |
| another tempo altogether (more than 5% off, octaves allowed), of the seconds with one | 2.0% | 0.8% | 5.3% | 1.4% |
| times it went from the right tempo to such a one | 14 | 7 | 5 | 0 |

One file got worse: an acid track with a line of three sixteenths, at 127,
has a passage of 50 s in which 84.7 fits a little better. It loses the tempo
there if it has not been held for a minute by then; the first version never
did.

Staying put in a breakdown came later (31 December 2026), after a house record
at 119.6 had read 79.8 on the box for 46 s, and for 101 s on its second time
round, each time while the kick was away. Now neither, and while the beat is
there or not the tempo stays within 0.06 BPM (before: 0.10). The other side of
that record, not known when it was written, reads the same as before. So do
these 610 runs, but for one passage of an acid track that is no longer lost
(times it went from the right tempo to another, octaves counted: 32, now 31).

Where the reading and Mixxx still disagree, the tempo was measured a third
way (the kick band's autocorrelation at 16 and 32 beats). Of the 9 held-out
tracks not within 0.5:

- 4 are Mixxx's error, by 0.8 to 5 BPM, on steady studio tracks (the third
  measure agrees with `djmt1-bpm` to 0.03 BPM);
- 3 are the octave: Mixxx said 72, 72.5 and 152, the default range says 144,
  145 and 76;
- 2 are live bands whose tempo in the first two minutes is not the average
  over the whole track that Mixxx reports.

### Broken beats

The library has few, so the bar was worked out on synthetic ones: 19 drum
patterns (four on the floor, syncopated kicks with ghost snares, two-step,
half time, a snare off the back beat, kicks every five sixteenths, a 3-3-3-3-4
bass, 12/8, dembow, electro, dropped kicks, three against four), each at 11
tempos from 78 to 147, straight and swung with the hits 4 ms loose, 45 s
each. A second set with other tempos (76.5 to 149), seeds, swing and
looseness was run once at the end.

| | first set (418), before | now | second set (418), before | now |
|---|---|---|---|---|
| right at the end (within 0.5 BPM; half time either octave) | 359 (86%) | 392 (94%) | 358 (86%) | 384 (92%) |
| locked seconds more than 0.5 BPM off | 13.5% | 7.7% | 13.0% | 9.3% |
| never a reading | 3 | 0 | 7 | 0 |
| first reading: median, 90th percentile | 7, 8 s | 7, 9 s | 7, 8 s | 7, 8 s |

Right in every run now: the broken beat with the snare off the back beat
(before: 10 and 6 of 22, read at two thirds or four thirds), kicks every five
sixteenths (15 and 16 of 22, read at four fifths), the sparse two-bar pattern
and the one with snare rolls.

What still fails, and what got worse:

- **A line that never starts again with the bar.** A bass note every three
  sixteenths under four on the floor, louder than the drums, reads four
  thirds of the tempo (0 of 22 right; before 1 of 22), and a bass every five
  sixteenths over a two-step reads four fifths in many runs (18 and 10 of 22
  right, before 16 and 10). Such a record does repeat every three beats,
  or five. The bar makes this worse where the line is quiet: three against
  four now takes the reading when the line is within about 10 dB of the kick,
  before within about 6 dB, unless the tempo has been held for long.
- **The first half minute of a broken beat** can still read two thirds or
  four fifths, until the bars have been heard and the better tempo has led
  for ten seconds.
- Music in three; anything played by a drummer reads as it is being played, a
  BPM or two around the figure on the sleeve; long beatless intros get no
  reading until the beat arrives.

For these there is the hint (below).

### The next track, and a stop in the music

The box's owner, on 31 December 2026: a drum and bass track after a house
track, on the same side with the needle down in between, "coming in at half
step but then the loops are all a bit off". It read 116.5 for as long as it was
watched; the track is 87.4, and 116.5 is four thirds of that, near the 122.7
of the track before.

So 523 tracks of 93 genres (Free Music Archive) were each played after another
one, with the hiss of the owner's groove under them, up to 4% faster or slower
than they are, in seven situations. What is right was measured a third way,
from the beats that a neural network (beat_this) heard. These are the 139
with the steadiest beat; half and double count as right. The seconds are the
75 after the change, those before the first reading among them.

| what comes | seconds right, before | now | first right reading, half and 80% of the tracks, before | now | never right, before | now |
|---|---|---|---|---|---|---|
| another record, the needle up for 3 s | 82.0% | 83.3% | 6, 18 s | 6, 17 s | 5 | 3 |
| the next track, 5 to 20 s of groove between | 66.8% | 83.1% | 11, 48 s | 6, 14 s | 23 | 2 |
| the next track, 1.8 to 4 s of groove between | 71.2% | 81.2% | 12, 23 s | 6, 16 s | 14 | 3 |
| the needle moved to another track within 2.2 s | 66.3% | 83.7% | 13, 54 s | 7, 12 s | 23 | 3 |
| the next track with nothing between | 66.3% | 69.8% | 14, 40 s | 13, 29 s | 20 | 17 |
| the same track, after a stop of 2 to 6 s in it | 93.3% | 94.3% | 0 s | 0 s | 5 | 3 |
| the same track, after the record was held | 93.5% | 94.5% | 0 s | 0 s | 4 | 3 |

- **One track running into the next** is still slow: nothing says that there is
  another one. On a record that is rare, but for a mix that was pressed on one.
- **A tempo that wanders** is read no better than it is played: 167 tracks that
  are steady for more than half of their length had 48 to 62% of these seconds
  right with another track before them, 217 that are steady for less 18 to 23%.
- The owner's own music (117 songs, 675 starts from six places each) reads as
  before: 86.4% of all seconds right (86.2), 1.1% wrong (1.0).
- In 2 h 15 min of the owner's records on the mixer, side ends and needle lifts
  and all, the two differ in the places where they should, and no run-out groove
  gets a tempo. The first try at drum and bass gave some of them 133.33: the
  click of a turn has an echo in it, half a beat later.

### Worn records, the pitch fader, and what is not music

Degraded to resemble a record, the held-out set gives, before and now:

| | within 0.5 BPM | locked seconds over 0.5 off | over 2% off, octaves allowed |
|---|---|---|---|
| noise at -50 dBFS, three clicks a second, 0.2% wow once per 1.8 s, 12 dB down | 47, 48 of 57 | 20.2%, 17.1% | 9.3%, 6.1% |
| 30 dB down, noise at -62, the same clicks and wow | 46, 48 | 19.8%, 16.3% | 8.8%, 5.4% |
| 6 dB up into clipping, noise at -45, eight clicks a second | 46, 48 | 19.7%, 16.4% | 8.7%, 5.5% |

Time to the first reading on those: median 7 s and 90th percentile 24, 32 and
29 s before; 7 s and 24, 31 and 29 s now.

A 4% pitch change a minute in (on a record 6 dB down with noise at -55, two
clicks a second and the wow) was followed to within 0.5 BPM in a median of
3 s up and 3 s down (before: 3 and 4), 90% within 7 s, by all 47 tracks that
were right before it (before: 45); the slowest took 27 s up and 29 s down
(before: 37 and 41).

Ten minutes each of surface noise from -58 to -30 dBFS with up to 100 clicks a
second, run-out grooves at 33 and 45, and a synthetic control record (clean,
noisy, quiet, scratched, at 45) never locked, before or now. The levels were
guesses then. Real records and run-out grooves have been recorded on the mixer
since (above); a real control record has not.

Cost: 0.47 s of CPU for 181 s of six-channel audio with music on both decks on
an Apple M5 core, 0.26% of it; the first version took 0.79 s on the same core
the same hour (0.44%), and 1.1% of a Pi 5 core. Twice the lags are computed
now, eight sums side by side, which the compiler turns into vector
instructions. That was not measured on the Pi.

## A hint (the library)

`djmt1_bpm.h` is the same detector as a library (compile `djmt1_bpm.c` with
`-DDJMT1_BPM_LIBRARY`), for a program that has the sound already. It has one
thing the program has not: `djmt1_beats_hint(b, bpm)`, for when the DJ knows
better. From then on only tempos within 6% of the hint are looked for, also
outside 75 to 150, until `djmt1_beats_reset()` or a hint of 0 (which keeps
the tempo held and lets the search go free again).

What was heard before the hint counts. With Mixxx's tempo given as a hint 20 s
into each of the 57 held-out tracks, 52 had a tempo within 3 s (1 s in the
median). Four got one 7 to 36 s later: three have no beat yet at 20 s, and one
is a slow record whose hint was the double, 152. One has no reading in its
first minute with or without a hint. Given before the music, it
gives a tempo 4 s into the music in the median, when there is a beat by then.
Every reading stayed within 6% of the hint, and 12% of the seconds were more
than 0.5 BPM from it: the tracks where Mixxx's figure is off, which read as
they do without a hint.

A hint is believed: a steady 120 BPM record with a hint of 100 gets no tempo
at all, and a broken beat with a hint at four fifths of its tempo reads four
fifths. It does not make a tempo out of noise, a run-out groove or a control
record (the material above, with hints of 100 and 128).

## Tapped along (the library)

`djmt1_beats_tap(b, bpm, beat, taps)` is for a DJ who hears the beat before the
detector does and taps along with it: three taps or more, about so fast, and
one of the beats about there. The tempo and the beat are there at once. Nobody
taps to the millisecond, so in what has been heard already the beats are looked
for that are near the taps and have the most in them, for eight seconds once a
second. From then on the tempo is followed as any other, for 45 s within 6% of
what was tapped. Where the beat is, the DJ has said: it is followed near there
only, until the music stops or another tempo is found, for of a drum on the
beat and a louder one between the beats they know which is which.

In a trial the needle came down in the middle of 514 tracks of some 90 genres, and
somebody tapped along who is off by 18 ms each time, and by up to 30 ms always.
For the 139 of them with one steady tempo:

| | tempo right after (median) | in 8 of 10 after | never within 30 s | beat within 30 ms |
|---|---|---|---|---|
| not tapped | 8 s | 17 s | 8 | 80% of the time |
| 3 taps | 3.1 s | 5 s | 2 | 88 to 94% |
| 4 taps | 3.6 s, 0.2 s after the last one | 4.4 s | 1 | " |
| 6 taps | 4.5 s | | 0 | " |

Over all 514, many of them played by hand or with a tempo that changes, the
right tempo was there for 56% of the first 30 s instead of 37%.

## Key

With `--key` there are further lines, when a deck's reading changes and every
five seconds:

```
<deck> key <camelot> <confidence> <cents>
1 key 8A 0.74 -12
2 key - 0.00 0
```

| Field | |
|---|---|
| camelot | `1A` to `12A` (minor) and `1B` to `12B` (major), or `-`: no key it would stand behind |
| confidence | 0 to 1: how well what was heard fits that key's pattern |
| cents | where the record's notes sit against A = 440 Hz, about -50 to 50 |

It is the key that sounds now, not the one on the sleeve. The pitch fader
moves it, 6% to the semitone: an A minor record (8A) at +4% is 68 cents sharp,
nearer B flat minor, and reads `3A -32`. Two records mix in key when their
readings are the same or neighbours on the wheel, and best when their cents
are close as well. Half way between two semitones either name is right; the
one shown stays until the tuning is 65 cents from it.

Without `--key` nothing is computed and the output is as before. A program
that reads the lines must tell them apart by the second field: a key line has
five fields, like the once-a-second line.

### How it works

In [djmt1_key.c](djmt1_key.c), which `djmt1_bpm.c` includes. Each deck is
mixed to mono and decimated to 4 kHz. Four 1 s spectra a second are averaged,
and the peaks from 65 to 1700 Hz that stand at least twice above the spectrum
around them (notes, not drums or surface noise) are laid on one octave in
steps of 5 cents, each counting by the root of its height. The seconds add
up, older ones fading with a half-life of 90 s.

- **Tuning**: where on the semitone the sum is densest. That gives `cents`,
  and the twelve notes are read off at that tuning.
- **Key**: the twelve notes are correlated with the pattern of each of the 24
  keys. The patterns were measured through this same analysis on the tuning
  tracks below; the ones in the literature (Krumhansl, Temperley, Sha'ath,
  Faraldo) fit it worse, because a spectrum's overtones add to the fifth.
- **Showing**: a key is shown when its fit is 0.85 or more for four seconds
  running, on at least 12 s of notes; it stays while it leads with 0.80;
  another key replaces it after leading for eight seconds; ten seconds of
  neither gives `-`.
- **The pitch fader**: each second the last 6 s are compared with everything
  before, shifted by up to 180 cents either way. When a shift of 15 cents or
  more fits clearly better than none, three seconds running, everything
  before is moved by that much, and the key shown moves with it. A record
  that changes key by itself is followed the same way.
- **No key**: from silence and from a control record (the tempo code's own
  judgement; three seconds of either also forget everything heard, as do
  SIGUSR1 and SIGUSR2); from noise and drums, which have no peaks that agree
  on a tuning or fit a key; and from a hum or one held note, whose overtones
  alone would pass for a major chord: music has to change from second to
  second, six times at least, before a key is shown.
- **The next record with no gap** takes over as the old one fades from the
  sum, in a minute or two. The tempo changing does not start the key again.

### How well

The 117 files of the tempo measurements, up to seven minutes of each from the
start, against the key Mixxx's analyser gave the whole file. 59 were used to
measure the patterns and set the thresholds, 58 kept back and run once at the
end. A track's reading is the key shown for the longest.

| | tuning (59) | held out (58) |
|---|---|---|
| the same key as Mixxx | 31 (53%) | 34 (59%) |
| the same, relative, or a step along the wheel (would mix) | 39 (66%) | 43 (74%) |
| of which relative major or minor / a fifth away | 3 / 5 | 4 / 5 |
| parallel (A major for A minor) | 7 | 3 |
| another key | 6 | 6 |
| never showed a key | 7 | 6 |
| seconds showing a key | 66% | 62% |
| of those: Mixxx's key / would mix / would not | 60% / 75% / 25% | 64% / 82% / 18% |
| time to the first reading: median, 90th percentile, longest | 49 s, 104 s, 241 s | 56 s, 107 s, 193 s |
| changes of key in a track: mean; tracks with none | 0.42; 43 | 0.40; 42 |

Always answering the most common key in Mixxx's list (A minor) would be right
for 9 of the held-out 58 (16%) and would mix for 18 (31%).

Mixxx's key is not the truth. It calls 136 of its 147 files minor, among them
"Always Be My Baby" (E major), "September" (A major), "Love On Top" (C major)
and "Peg" (G major). Essentia's key extractor (`edma` profile, whole file)
was run as a third opinion: it agrees with Mixxx on 29 of the held-out 58 and
with `djmt1-bpm` on 41. Of the 18 held-out tracks where a key was shown that
is not Mixxx's, Essentia has the key shown here for 15, Mixxx's for 1 and a
third key for 2. That is less independent than it looks: the patterns here
were measured using Essentia's keys for the tuning tracks. On the 29 held-out
tracks where Mixxx and Essentia agree, the reading is that key for 26, its
relative for 1, and nothing for 2.

So what fails: the first minute, where an intro of drums and a bass note is
no key yet (most first readings take 30 to 100 s, and one track in ten never
gets one in seven minutes); music whose third is ambiguous (blues, funk on a
seventh chord), read major where a listener says minor or the reverse; and
the dominant taken for the tonic, a step along the wheel, which still mixes.

Degraded to resemble a record (noise at -50 dBFS, three clicks a second, 0.2%
wow once per 1.8 s, 12 dB down), the held-out set gives the same key as Mixxx
for 32 and one that mixes for 43, and the same reading as the clean file for
51 of 58; 30 dB down with noise at -62: 32, 44 and 50; 6 dB up into clipping
with noise at -45 and eight clicks a second: 32, 46 and 50.

A pitch change two minutes in, on the held-out tracks showing a key by then
(35 or 36 of 58): the reading moved to the same key transposed, within 30
cents, for 32 at +4% and +8% and 33 at -4% and -8%, in a median of 7 s (90%
within 8 s up, 15 s down; slowest 48 s); the other 3 each time did not
follow within 90 s. Until it follows, the old key is still shown, 6 s in the
median. On the unchanged files a pitch change was seen in 3 of 58: one is
"Love On Top", which does go up a semitone four times, and two were shifts of
25 cents and back.

Ten minutes each of white noise from -58 to -30 dBFS with up to 100 clicks a
second, run-out grooves at 33 and 45, brown noise, mains hum at 50 and 60 Hz
with eight overtones from -55 to -35 dBFS (with and without surface noise),
a 1 kHz tone, held notes with overtones, and the synthetic control record and
drums of the tests never showed a key. Not tried: a real drum solo with tuned
toms, a real control record, and the mixer itself with a real record.

Cost, both decks, 181 s of six-channel audio on an Apple M5 core that was
busy with other work: 1.47 s without `--key`, 1.75 s with (medians of six),
so the key adds about 0.15% of that core to the tempo's 0.8% (measured before
the tempo's autocorrelation was made cheaper).

The tests in `tests/bpm/` (`tests/run-offline.sh --only bpm`) use synthetic
drums, broken beats, noise and timecode, no recordings.
