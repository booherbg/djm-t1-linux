// SPDX-License-Identifier: MIT
//
// Is the needle in a groove that goes round?
//
// How loud it is does not say so. A hand on the tone arm makes the needle rumble as loud
// as quiet music, and click; a stop in the music on a clean record is quieter than that.
// But a groove hisses, all the time: also between two tracks, in the run-out, and while the
// music stops. In the air, or while a hand holds the record, only the clicks are left.
//
// So this listens above 4 kHz, 10 ms at a time. Measured on a DJM-T1 with the owner's
// records and two styli, one of them worn (dB below full scale):
//
//   in the groove, its quietest places      -80 to -92, the lowest 10 ms of 55 minutes -96
//   in the air, on the arm rest, held       -95 to -105, and clicks up to -50
//   the input by itself                     -103 to -105
//
// Of the last 0.34 s, 0.24 have to say the other thing before it changes its mind. In
// those 55 minutes there were never more than 0.01 s that did, and 11 times out of 11 it
// noticed that the needle was gone, after 0.22 to 0.36 s.
//
// C11, or C++; no library. It allocates nothing and is fit for an audio callback.
#ifndef DJMT1_NEEDLE_H
#define DJMT1_NEEDLE_H

#include <math.h>
#include <stdint.h>
#include <string.h>

#define DJMT1_NEEDLE_HZ 4000.0
#define DJMT1_NEEDLE_DB -95.0
#define DJMT1_NEEDLE_BLOCKS 34          /* of 10 ms: so many are looked at, */
#define DJMT1_NEEDLE_ENOUGH 24          /* and so many are enough */

struct djmt1_needle {
	double b0[2], a1[2], a2[2];     /* a high-pass of the fourth order, in two sections */
	double z1[2][2], z2[2][2];      /* [section][channel] */
	double power, least;            /* of this block, and what makes it one with a hiss */
	int block, in_block;            /* frames */
	uint64_t quiet;                 /* a bit for each of the last blocks: no hiss */
	int quiet_blocks;               /* of the DJMT1_NEEDLE_BLOCKS last ones */
	int up;
	int since;                      /* blocks since then, the one it was noticed in too */
};

/* Taken to be in the groove until it is known better. */
static inline void djmt1_needle_start(struct djmt1_needle *n, double rate)
{
	static const double q[2] = { 0.54119610, 1.30656296 };  /* Butterworth */
	const double w = 2 * 3.14159265358979323846 * DJMT1_NEEDLE_HZ / rate;
	int s;

	memset(n, 0, sizeof(*n));
	for (s = 0; s < 2; s++) {
		const double alpha = sin(w) / (2 * q[s]), a0 = 1 + alpha;

		n->b0[s] = (1 + cos(w)) / 2 / a0;
		n->a1[s] = -2 * cos(w) / a0;
		n->a2[s] = (1 - alpha) / a0;
	}
	n->block = (int)(rate / 100);
	n->least = pow(10, DJMT1_NEEDLE_DB / 10) * 2 * n->block;
}

static inline void djmt1_needle_block(struct djmt1_needle *n)
{
	const int quiet = n->power < n->least;
	int i;

	n->quiet_blocks += quiet - (int)(n->quiet >> (DJMT1_NEEDLE_BLOCKS - 1) & 1);
	n->quiet = n->quiet << 1 | (uint64_t)quiet;
	n->power = 0;
	n->in_block = 0;
	if (n->since < 1 << 20)
		n->since++;
	if ((n->up ? DJMT1_NEEDLE_BLOCKS - n->quiet_blocks : n->quiet_blocks) < DJMT1_NEEDLE_ENOUGH)
		return;
	n->up = !n->up;
	/* It began with the first of the blocks that say so. */
	for (i = DJMT1_NEEDLE_BLOCKS - 1; (int)(n->quiet >> i & 1) != n->up; i--)
		;
	n->since = i + 1;
}

/* Returns whether it is up. */
static inline int djmt1_needle_feed(struct djmt1_needle *n, const float *stereo, int frames)
{
	int i, c, s;

	for (i = 0; i < frames; i++) {
		for (c = 0; c < 2; c++) {
			double x = stereo[2 * i + c];

			for (s = 0; s < 2; s++) {
				const double y = n->b0[s] * x + n->z1[s][c];

				n->z1[s][c] = -2 * n->b0[s] * x - n->a1[s] * y + n->z2[s][c];
				n->z2[s][c] = n->b0[s] * x - n->a2[s] * y;
				x = y;
			}
			n->power += x * x;
		}
		if (++n->in_block == n->block)
			djmt1_needle_block(n);
	}
	return n->up;
}

/* So many frames ago it was lifted, or put down: whichever was last. */
static inline int djmt1_needle_since(const struct djmt1_needle *n)
{
	return n->since * n->block + n->in_block;
}

#endif
