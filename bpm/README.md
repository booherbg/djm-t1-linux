# djmt1-bpm: the tempo of a record that is playing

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
| state | `silent`: level under `--silence`. `timecode`: a control record. `listening`: audio, but no tempo it would stand behind. `locked`: `bpm` is the tempo. |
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
| `--silence DB` | Below this a deck is silent, default -60. The mixer's idle inputs sit near -83. |
| `--hold S` | How long a tempo is kept with no beat to hear, default 30. |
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
autocorrelated out to a lag of 4 s. A tempo's score is the autocorrelation at
one, two, three... beats, averaged; the best-scoring tempo in the range is the
estimate. The far lags are what make it precise: four seconds out, a 0.1%
error in the beat length is 4 ms.

- **Locking**: three estimates in a row within 1% of each other, each scoring
  0.20 or more, on at least 6 s of music. So the first reading comes about 7 s
  after the beat starts.
- **Following**: once locked, only tempos within 8% of the lock are searched.
  The last 5 s are also scored alone; when they fit a tempo more than 0.7%
  away clearly better, twice running, the pitch fader has moved, and the
  analysis starts again from those 5 s.
- **Holding**: when the last 5 s no longer repeat at the tempo (a breakdown)
  the reading stays as it was for `--hold` seconds, then the state goes back
  to listening. Three seconds of silence end it at once: the needle is up.
- **Changing its mind**: a different tempo that scores a quarter better than
  the held one for five seconds takes over (a first lock on a misleading
  intro, or the next record with no gap).
- **Timecode**: a control record is a 1 kHz tone, left and right equally loud
  and a quarter cycle apart. A second in which 60% of the spectra are one tone
  between 250 Hz and 3 kHz, and the two channels are uncorrelated, is
  timecode; the state then lasts until two seconds pass without either.
- **Not a beat**: a score counts only as far as the curve repeats at the beat
  itself and not just at a multiple. The click of a run-out groove, once per
  turn, would otherwise read 100.00 at 33 rpm.

## How well

Measured on a Mac against the tempos Mixxx's analyser gave 117 files of dance,
disco, rock and pop, the first two minutes of each played from the start. 60
were used to set the thresholds, 57 kept back and run once at the end.

| | tuning (60) | held out (57) |
|---|---|---|
| reading within 0.5 BPM of Mixxx (median of the last 30 locked seconds) | 54 (90%) | 46 (81%) |
| the same, counting half and double as right | 54 (90%) | 49 (86%) |
| locked seconds more than 0.5 BPM from Mixxx | 11.2% | 20.5% |
| the same, half and double allowed | 11.2% | 16.2% |
| locked seconds more than 2% from Mixxx, half and double allowed | 4.6% | 9.8% |
| time to the first reading: median, 90th percentile, longest | 7 s, 20 s, 114 s | 7 s, 24 s, 65 s |
| tracks with a reading within 12 s | 52 | 41 |

Where the two disagreed, the tempo was measured a third way (the kick band's
autocorrelation at 16 and 32 beats). Of the 11 held-out tracks not within 0.5:

- 4 are Mixxx's error, by 0.8 to 5 BPM, on steady studio tracks (the third
  measure agrees with `djmt1-bpm` to 0.03 BPM);
- 3 are the octave: Mixxx said 72, 72.5 and 152, the default range says 144,
  145 and 76;
- 2 are live bands whose tempo in the first two minutes is not the average
  over the whole track that Mixxx reports;
- 2 are wrong here, for the whole two minutes: a 146 BPM psytrance track read
  as 97.36 (two thirds) and a 128 BPM breakbeat track read as 102.38 (four
  fifths).

So what fails: rhythms that repeat as strongly at three halves or five
quarters of a beat as at the beat (dotted and broken-beat patterns, and
intros made of them, where a first reading can be wrong until the drums come
in); music in three; and anything played by a drummer reads as it is being
played, a BPM or two around the figure on the sleeve. Long beatless intros
get no reading until the beat arrives.

Degraded to resemble a record (surface noise at -50 dBFS, three clicks a
second, 0.2% wow once per 1.8 s, 12 dB down), the held-out set gives 47 of 57;
30 dB down with noise at -62, 48; 6 dB up into clipping with noise at -45 and
eight clicks a second, 46. A 4% pitch change a minute in was followed to
within 0.5 BPM in a median of 3 s (up) and 4 s (down), 90% within 7 s, and by
all 45 tracks that were right before it; the slowest took 41 s.

Ten minutes each of surface noise from -58 to -30 dBFS with up to 100 clicks a
second, run-out grooves at 33 and 45, and a synthetic control record (clean,
noisy, quiet, scratched, at 45) never locked. None of this has yet been run on
the mixer itself with a real record: the levels, the phono stage's noise and a
real control record are assumptions.

Cost: 0.9 s of CPU for 181 s of six-channel audio with music on both decks on
an Apple M-series core, 0.5% of it. A Pi 5 core should need 1 to 2%.

The tests in `tests/bpm/` (`tests/run-offline.sh --only bpm`) use synthetic
drums, noise and timecode, no recordings.
