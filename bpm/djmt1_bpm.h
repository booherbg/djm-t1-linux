// SPDX-License-Identifier: MIT
//
// djmt1-bpm as a library: the tempo and the beats of one record, for a program that has
// its sound already (Mixxx's live loop). It is djmt1_bpm.c compiled with
// -DDJMT1_BPM_LIBRARY, which leaves out main() and prints nothing.
//
// An object belongs to one thread at a time; two objects may be fed from two threads.
// Make them all before the first is fed. Feeding allocates nothing, but once a second
// it takes a millisecond or more: not for an audio callback.
#ifndef DJMT1_BPM_H
#define DJMT1_BPM_H

#ifdef __cplusplus
extern "C" {
#endif

enum { DJMT1_SILENCE, DJMT1_TIMECODE, DJMT1_MUSIC };

struct djmt1_beats_state {
	int hears;                      /* one of the above */
	int locked;                     /* there is a tempo, and a place for its beats */
	int held;                       /* seconds it has been kept with no beat to hear */
	double bpm;                     /* taking the sound to be at 48 kHz */
	double frames_per_beat;
	double beat;                    /* the frame of a beat, from the first one fed */
	double confidence;              /* 0 to 1 */
	double level_db;                /* of the last second, dB re full scale */
};

struct djmt1_beats;
struct djmt1_beats *djmt1_beats_new(void);
void djmt1_beats_free(struct djmt1_beats *b);
void djmt1_beats_reset(struct djmt1_beats *b);  /* forget the tempo; frames count on */
/*
 * The DJ says the tempo is about BPM (the detector had it wrong, or had none):
 * from now on only tempos within 6% of that are looked for, also outside the
 * 75 to 150 it reads by itself. What has been heard already counts, so with
 * five seconds of music behind it the tempo is there within two or three
 * seconds. Until djmt1_beats_reset(), or a hint of 0, which lets the search
 * go free again and keeps the tempo held. A record with no tempo near the
 * hint gets none at all: reset, or hint 0, when the record changes.
 */
void djmt1_beats_hint(struct djmt1_beats *b, double bpm);
/*
 * The DJ has tapped along with the beat: TAPS times, three or more, about so
 * fast, and one of the beats was at this frame (from the first one fed). Nobody
 * taps to the millisecond, so what has been heard already is searched for the
 * beats that are about there. The tempo and the beat are there at once, from
 * then on better every second, and after eight seconds followed as any other.
 * Another tempo is not looked for until the music has stopped, or for 45 s.
 * If there is nothing to go by they are as tapped.
 */
void djmt1_beats_tap(struct djmt1_beats *b, double bpm, double beat, int taps);
void djmt1_beats_feed(struct djmt1_beats *b, const float *stereo, int frames);
void djmt1_beats_get(const struct djmt1_beats *b, struct djmt1_beats_state *state);

#ifdef __cplusplus
}
#endif
#endif
