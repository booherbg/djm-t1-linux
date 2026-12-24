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
void djmt1_beats_feed(struct djmt1_beats *b, const float *stereo, int frames);
void djmt1_beats_get(const struct djmt1_beats *b, struct djmt1_beats_state *state);

#ifdef __cplusplus
}
#endif
#endif
