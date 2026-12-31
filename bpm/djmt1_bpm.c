// SPDX-License-Identifier: MIT
//
// djmt1-bpm: the tempo of whatever record is playing, from the DJM-T1's
// capture stream.
//
//   arecord -D hw:DJMT1Audio,1 -c 6 -f S24_3LE -r 48000 -t raw | djmt1-bpm
//
// Reads raw interleaved 48 kHz audio on stdin. Deck 1 is channels 1-2, deck 2
// channels 3-4; any further channels (5-6, the master) are ignored. Once a
// second of audio, one line per deck:
//
//   <deck> <state> <bpm> <confidence> <level>
//   1 locked 124.02 0.71 -17.4
//
// state   silent     the needle is not in a groove that goes round (djmt1_needle.h)
//         timecode   a control record's carrier: never given a tempo
//         listening  audio, but no tempo it would stand behind
//         locked     bpm is the tempo; held through breakdowns for --hold s
// bpm     two decimals; 0.00 unless locked
// confidence  0 to 1: how periodic the last seconds were at that tempo
// level   RMS of the deck's two channels over the second, dB re full scale
//
// With --beats there are lines in between, as the beats go by:
//
//   <deck> beat <seconds>    locked: a beat, at this time in the audio read
//   <deck> hit <seconds>     listening: something struck, no tempo yet
//
// With --key there is also each deck's musical key, when it changes and every
// few seconds (djmt1_key.c):
//
//   <deck> key <camelot> <confidence> <cents>     1 key 8A 0.74 -12, or 1 key - 0.00 0
//
// SIGUSR1 makes deck 1 forget its tempo (and key) and start again, SIGUSR2 deck 2.
//
// How: each deck is mixed to mono, decimated to 12 kHz, and turned into an
// onset curve at 200 frames a second (a log-spectral flux over 17 bands). The
// tempo is the lag at which that curve's autocorrelation, summed over the
// lag's multiples out to four seconds and again at four and eight beats (the
// bar: what a broken beat repeats at), is highest. That gives a tempo only up
// to a factor of two; the factor of two is settled by --range, one octave wide
// by default (75:150), so that every tempo has exactly one reading in it: a
// 174 BPM record reads 87.00. See README.md.
//
// C11 and libm, nothing else. Build: cc -O2 -o djmt1-bpm djmt1_bpm.c -lm
// With -DDJMT1_BPM_LIBRARY it is the library of djmt1_bpm.h instead of a program.

#define _POSIX_C_SOURCE 200809L
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifndef DJMT1_BPM_LIBRARY
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <unistd.h>
#endif
#include "djmt1_bpm.h"

#include "djmt1_needle.h"

/* Working space too big for the stack: one for each thread that feeds a deck. */
#define SCRATCH static _Thread_local

#define RATE 48000
#define DECIM 4                 /* 48 kHz -> 12 kHz */
#define FIR_TAPS 48
#define FFT_N 512               /* 43 ms at 12 kHz */
#define HOP 60                  /* 5 ms */
#define FPS (RATE / DECIM / HOP) /* onset frames per second: 200 */
#define NBANDS 17
#define FLUX_LAG 2              /* frames between the spectra differenced */
#define ODF_N 4096              /* onset curve kept, frames (a power of two) */
#define WIN_LONG (16 * FPS)     /* longest stretch analysed */
#define WIN_SHORT (5 * FPS)     /* the stretch that notices a pitch change */
#define WIN_MIN (6 * FPS)       /* shortest stretch that may lock */
#define LAG_MAX (8 * FPS)       /* autocorrelation lags, at most: 8 beats at 75 BPM, and some */
#define COMB_MAX (4 * FPS)      /* every beat counts out to here */
#define BAR_GAIN 1.0            /* what 4 and 8 beats count for, against all of those together */
#define BAR_FADE 0.2            /* they come in over this part of the lags there are */
#define ALT_SLOW 10             /* s another tempo fits best before it takes over */
#define RIVALS 6                /* the parts of a tempo it gets taken for */
#define LEDGER 40.0             /* s for which it counts that it fitted better than they did */
#define LEDGER_LEFT 1.0         /* so much of that is left after a stop */
#define PROVEN 30               /* s a tempo has to have been heard to be this music's own */
#define AWAY 0.5                /* its beat is away when it fits this little of what is usual, */
#define BACK 0.8                /* and back at this much of it */
#define AWAY_MAX 90             /* s for which no part of it is taken instead */
#define HOME_SHARE 0.75         /* found again when it fits this share of what a part of it does */
#define HINT_SPAN 0.06          /* a hint: look within this fraction of it */
#define HINT_MIN (3 * FPS)      /* and lock on a stretch this short */
#define TAP_S 8                 /* s for which the beat is looked for near where the DJ tapped it, */
#define TAP_HINT 45             /* and for which their tempo is a hint */
#define TAP_WIN (12 * FPS)      /* in as much as this of what has been heard */
#define TAP_TEMPO 2.8           /* frames that a tap is off by: the tempo is as good as that makes it */
#define TAP_PLACE 5.0           /* and all of them together, about */
#define TAP_COST 0.15           /* the price of being so far from the taps */
#define TAP_LOW 0.6             /* LOW_WEIGHT, for this: they are on the beat already */
#define TAP_NEAR 0.12           /* the beat is followed within this part of one from where they put it */
#define TRACK_SPAN 0.08         /* locked: follow within this fraction */
#define GAP 5                   /* s without its beat, and it may be other music that comes: */
#define SAME 0.02               /* then a tempo further away than this is another one */
#define MID_BIN 13              /* 300 Hz: the rumble of a groove is below that */
#define STOP_DB 33              /* a stop: this far below the music's peaks there is the groove alone */
#define STOP_FLOOR 0.0002f      /* -74 dB: nothing that quiet was music */
#define TONE_BIN_LO 11          /* a control record's carrier: 250 Hz... */
#define TONE_BIN_HI 128         /* ...to 3 kHz (1 kHz at 33 rpm, 0% pitch) */
#define ODF_FLOOR 0.02          /* least onset-curve variance worth analysing */
#define REF_FLOOR 0.001         /* -60 dB: music quieter than that is not scaled up */

/* Thresholds on the comb score (README.md says how they were set). */
#define SCORE_LOCK 0.20         /* to lock */
#define SCORE_HOLD 0.10         /* to keep following once locked */
#define FIRST_GAIN 2.0          /* the score is at most this times the fit at one beat */
#define SHIFT_GAIN 1.3          /* a pitch change: the last 5 s fit the new tempo */
#define SHIFT_MARGIN 0.05       /* this much better than the old */

/* Beats (--beats). */
#define PHASE_WIN (6 * FPS)     /* the stretch a beat's place is read from */
#define LOW_BANDS 5             /* up to 190 Hz: the kick says where the beat is */
#define LOW_WEIGHT 2.0          /* against the whole curve, where hats count too */
#define ONSET_LATE 2.2          /* frames from a drum hit to its peak in the curve */
#define HIT_GAP (FPS * 3 / 20)  /* 150 ms between hits */

struct config {
	double bpm_lo, bpm_hi;
	int hold_s;
	int channels;
	int bytes;              /* per sample: 2 or 3 */
	int debug;
	int beats;              /* follow the beats, and print beat and hit lines */
	int quiet;              /* print nothing at all (the library) */
	int key;                /* print key lines (djmt1_key.c) */
	double lead;            /* print them this many frames early */
};

struct estimate {
	double bpm;
	double score;           /* mean autocorrelation at the beat's multiples */
};

struct deck {
	/* 48 kHz -> 12 kHz */
	float fir_hist[FIR_TAPS];
	int fir_pos, fir_phase;
	/* 12 kHz -> spectra */
	float frame[FFT_N];
	int frame_pos, hop_fill;
	float feat[FLUX_LAG + 1][NBANDS];
	int feat_pos;
	float ref;              /* slow peak of the frame RMS: the level 0 dB means */
	float mid;              /* the same of what is above the rumble */
	/* the onset curve */
	float odf[ODF_N];
	float low[ODF_N];       /* the same from the lowest bands only */
	long odf_count;         /* frames written since the start */
	long odf_from;          /* first frame of the present stretch of music */
	/* this second */
	double sum_l2, sum_r2, sum_lr;
	int frames, tonal;
	int empty;              /* frames with nothing in them but the groove */
	/* decisions */
	struct djmt1_needle needle;
	int up;                 /* frames of this second for which it was up */
	int silent_run, tc_run;
	int locked;
	double bpm, conf;
	int hold;               /* seconds the lock has gone without support */
	int stopped;            /* locked, but the music has stopped since, and may be other music now */
	long anchor;            /* locked: analyse from this frame on */
	double cand[3];         /* the last free estimates, newest first */
	double cand_score[3];
	int shift_run, alt_run, alt_clear;
	double alt_bpm;
	double ledger[RIVALS];  /* locked: how much better the tempo held has fitted, summed */
	int heard;              /* locked: seconds in which the tempo held was there to be heard */
	double home;            /* the tempo this music has shown for PROVEN seconds; 0: none yet */
	double usual;           /* how well it fits five seconds, as a rule */
	int away;               /* seconds since it last did; below 0: back, and that many to go */
	double hint;            /* the tempo is near this, says the DJ; 0: not said */
	int tapped;             /* seconds left of TAP_S */
	int tap_hint;           /* and of TAP_HINT; 0: the hint is no tap */
	int said;               /* the DJ has said where the beat is: it stays there */
	double tap_period, tap_place, tap_sure; /* what the DJ tapped: frames of the onset curve, and a share */
	/* beats: positions are frames of the onset curve, where a hit peaks */
	int phased;
	double next_beat, told_beat;
	double jump;            /* a different place seen last time, frames away */
	int jump_run;
	int listening;          /* the last second was music without a tempo */
	int hears;              /* what the last second was, for the library */
	double level;
	double odf_mean;
	long last_hit;
};

static double stop_share;       /* STOP_DB */
static float fir[FIR_TAPS];
static float hann[FFT_N];
static float tw_re[FFT_N / 2], tw_im[FFT_N / 2];
static int bitrev[FFT_N];
static const int band_edge[NBANDS + 1] = {
	1, 2, 3, 4, 6, 8, 11, 15, 20, 27, 36, 48, 64, 85, 113, 150, 200, 256
};

static void tables_init(void)
{
	const double pi = acos(-1.0);
	const double fc = 5000.0 / RATE;   /* cutoff, cycles per sample */
	double sum = 0;
	int i, j, bits = 0;

	stop_share = pow(10, -STOP_DB / 20.0);
	for (i = 0; i < FIR_TAPS; i++) {
		double t = i - (FIR_TAPS - 1) / 2.0;
		double s = t == 0 ? 2 * fc : sin(2 * pi * fc * t) / (pi * t);
		double w = 0.54 - 0.46 * cos(2 * pi * i / (FIR_TAPS - 1));

		fir[i] = (float)(s * w);
		sum += s * w;
	}
	for (i = 0; i < FIR_TAPS; i++)
		fir[i] /= (float)sum;
	for (i = 0; i < FFT_N; i++)
		hann[i] = (float)(0.5 - 0.5 * cos(2 * pi * i / FFT_N));
	for (i = 0; i < FFT_N / 2; i++) {
		tw_re[i] = (float)cos(2 * pi * i / FFT_N);
		tw_im[i] = (float)-sin(2 * pi * i / FFT_N);
	}
	while ((1 << bits) < FFT_N)
		bits++;
	for (i = 0; i < FFT_N; i++) {
		int r = 0;

		for (j = 0; j < bits; j++)
			if (i & (1 << j))
				r |= 1 << (bits - 1 - j);
		bitrev[i] = r;
	}
}

/* In-place radix-2 FFT of FFT_N complex points. */
static void fft(float *re, float *im)
{
	int len, i, j;

	for (i = 0; i < FFT_N; i++) {
		j = bitrev[i];
		if (j > i) {
			float t = re[i]; re[i] = re[j]; re[j] = t;
			t = im[i]; im[i] = im[j]; im[j] = t;
		}
	}
	for (len = 2; len <= FFT_N; len <<= 1) {
		int half = len / 2, step = FFT_N / len;

		for (i = 0; i < FFT_N; i += len) {
			for (j = 0; j < half; j++) {
				float wr = tw_re[j * step], wi = tw_im[j * step];
				float xr = re[i + j + half] * wr - im[i + j + half] * wi;
				float xi = re[i + j + half] * wi + im[i + j + half] * wr;

				re[i + j + half] = re[i + j] - xr;
				im[i + j + half] = im[i + j] - xi;
				re[i + j] += xr;
				im[i + j] += xi;
			}
		}
	}
}

/* One frame on: is it time for the next beat, or was something struck? */
static void deck_beats(struct deck *d, int number, const struct config *cfg, double flux)
{
	double at = d->odf_count - 1;           /* the frame just added */

	if (d->locked && d->phased) {
		double due = d->next_beat - ONSET_LATE;

		if (at >= due - cfg->lead) {
			if (!cfg->quiet)
				printf("%d beat %.3f\n", number, due / FPS);
			d->told_beat = d->next_beat;
			d->next_beat += 60.0 * FPS / d->bpm;
		}
	} else if (d->listening && !d->locked && flux > 3 * d->odf_mean + 0.5 &&
		   d->odf_count - d->last_hit > HIT_GAP) {
		if (!cfg->quiet)
			printf("%d hit %.3f\n", number, (at - ONSET_LATE) / FPS);
		d->last_hit = d->odf_count;
	}
	d->odf_mean += (flux - d->odf_mean) / FPS;
}

/*
 * One 43 ms spectrum, every 5 ms: add a point to the onset curve, and note
 * whether the frame was a single tone (a control record's carrier).
 */
static void deck_frame(struct deck *d, int number, const struct config *cfg)
{
	SCRATCH float re[FFT_N], im[FFT_N];
	float power[FFT_N / 2];
	float *now, *then;
	double total = 0, peak = 0, near = 0, flux = 0, low = 0, rms, mid = 0;
	int i, b, k, kpeak = 0;

	for (i = 0; i < FFT_N; i++) {
		re[i] = d->frame[(d->frame_pos + i) % FFT_N] * hann[i];
		im[i] = 0;
	}
	fft(re, im);
	for (k = 1; k < FFT_N / 2; k++) {
		power[k] = re[k] * re[k] + im[k] * im[k];
		total += power[k];
		if (k >= MID_BIN)
			mid += power[k];
		if (power[k] > peak) {
			peak = power[k];
			kpeak = k;
		}
	}
	/* Mean square of the frame, by Parseval (0.375 is the Hann window's). */
	rms = sqrt(2 * total / ((double)FFT_N * FFT_N * 0.375));

	/* Is there anything but the groove? What the music was like is remembered for longer then. */
	mid = sqrt(2 * mid / ((double)FFT_N * FFT_N * 0.375));
	if (d->mid > STOP_FLOOR && mid < d->mid * stop_share) {
		d->empty++;
		d->mid *= 0.999988f;    /* by half in 5 minutes; the run-out groove is not music */
	} else {
		d->mid *= 0.9995f;
		if (mid > d->mid)
			d->mid = (float)mid;
	}

	/* A lone tone has all its power in the window's main lobe. */
	for (k = kpeak - 2; k <= kpeak + 2; k++)
		if (k >= 1 && k < FFT_N / 2)
			near += power[k];
	d->frames++;
	if (total > 0 && near > 0.85 * total && kpeak >= TONE_BIN_LO && kpeak <= TONE_BIN_HI)
		d->tonal++;

	/*
	 * Band amplitudes against the recent peak level, so that a quiet
	 * pressing and a loud one give the same curve, then compressed: an
	 * onset is a rise in a band's log amplitude. The floor keeps the
	 * noise of an idle input from being scaled up into onsets.
	 */
	d->ref *= 0.9995f;      /* falls by half in 7 s */
	if (rms > d->ref)
		d->ref = (float)rms;
	if (d->ref < REF_FLOOR)
		d->ref = REF_FLOOR;
	now = d->feat[d->feat_pos];
	then = d->feat[(d->feat_pos + 1) % (FLUX_LAG + 1)];
	for (b = 0; b < NBANDS; b++) {
		double e = 0;

		for (k = band_edge[b]; k < band_edge[b + 1]; k++)
			e += power[k];
		e = sqrt(2 * e / ((double)FFT_N * FFT_N * 0.375));
		now[b] = (float)log1p(100.0 * e / d->ref);
		if (now[b] > then[b]) {
			flux += now[b] - then[b];
			if (b < LOW_BANDS)
				low += now[b] - then[b];
		}
	}
	d->feat_pos = (d->feat_pos + 1) % (FLUX_LAG + 1);
	d->low[d->odf_count & (ODF_N - 1)] = (float)low;
	d->odf[d->odf_count++ & (ODF_N - 1)] = (float)flux;
	if (cfg->beats)
		deck_beats(d, number, cfg, flux);
}

static void deck_sample(struct deck *d, int number, const struct config *cfg,
			float l, float r)
{
	const float frame[2] = { l, r };

	d->up += djmt1_needle_feed(&d->needle, frame, 1);
	d->sum_l2 += (double)l * l;
	d->sum_r2 += (double)r * r;
	d->sum_lr += (double)l * r;

	d->fir_hist[d->fir_pos] = 0.5f * (l + r);
	d->fir_pos = (d->fir_pos + 1) % FIR_TAPS;
	if (++d->fir_phase < DECIM)
		return;
	d->fir_phase = 0;
	{
		float acc = 0;
		int i, p = d->fir_pos;

		for (i = 0; i < FIR_TAPS; i++) {
			acc += fir[i] * d->fir_hist[p];
			if (++p == FIR_TAPS)
				p = 0;
		}
		d->frame[d->frame_pos] = acc;
		d->frame_pos = (d->frame_pos + 1) % FFT_N;
	}
	if (++d->hop_fill < HOP)
		return;
	d->hop_fill = 0;
	deck_frame(d, number, cfg);
}

/*
 * Normalised autocorrelation of the last n frames of the onset curve, lags 0
 * to lmax, in r[]. The curve first loses its local average (0.8 s) and what
 * is left below zero, which leaves the onsets and drops the slow swell of a
 * build-up. Returns 0 if the stretch has no onsets to speak of (a held chord:
 * music measures 0.06 and up), where the normalised figure would be noise.
 */
static int odf_autocorr(const struct deck *d, int n, int lmax, float *r)
{
	SCRATCH float x[WIN_LONG], y[WIN_LONG];
	SCRATCH double cum[WIN_LONG + 1];
	const int half = 2 * FPS / 5;
	double mean = 0, r0 = 0;
	int i, l;

	for (i = 0; i < n; i++)
		x[i] = d->odf[(d->odf_count - n + i) & (ODF_N - 1)];
	cum[0] = 0;
	for (i = 0; i < n; i++)
		cum[i + 1] = cum[i] + x[i];
	for (i = 0; i < n; i++) {
		int a = i - half < 0 ? 0 : i - half;
		int b = i + half + 1 > n ? n : i + half + 1;
		double v = x[i] - (cum[b] - cum[a]) / (b - a);

		y[i] = v > 0 ? (float)v : 0;
		mean += y[i];
	}
	mean /= n;
	for (i = 0; i < n; i++) {
		y[i] -= (float)mean;
		r0 += (double)y[i] * y[i];
	}
	r0 /= n;
	if (r0 < ODF_FLOOR)
		return 0;
	r[0] = 1;
	for (l = 1; l <= lmax; l++) {
		/* Eight sums side by side: this loop is most of what a second costs. */
		float a[8] = { 0 };
		const float *z = y + l;
		int m = n - l, k;
		double acc = 0;

		for (i = 0; i + 8 <= m; i += 8)
			for (k = 0; k < 8; k++)
				a[k] += y[i + k] * z[i + k];
		for (; i < m; i++)
			acc += y[i] * z[i];
		for (k = 0; k < 8; k++)
			acc += a[k];
		r[l] = (float)(acc / m / r0);
	}
	return 1;
}

/* r at a fractional lag: Catmull-Rom through the four lags around it. */
static double lag_value(const float *r, int lmax, double lag)
{
	int i = (int)lag;
	double t = lag - i;
	double p0, p1, p2, p3;

	if (i < 1 || i + 2 > lmax)
		return 0;
	p0 = r[i - 1]; p1 = r[i]; p2 = r[i + 1]; p3 = r[i + 2];
	return p1 + 0.5 * t * (p2 - p0 + t * (2 * p0 - 5 * p1 + 4 * p2 - p3 +
					      t * (3 * (p1 - p2) + p3 - p0)));
}

/*
 * How well a beat of this length fits: the autocorrelation at one, two,
 * three... beats out to four seconds, averaged, the far lags fading out so
 * that the count of multiples does not jump as the beat length changes.
 *
 * Then the bar. A broken beat hardly repeats from one beat to the next, and as
 * well at five quarters or three halves of a beat as at one; but it does
 * repeat after four beats and after eight. Those two lags count again, as much
 * as all the others together, once the stretch is long enough to have the lag
 * of eight beats (so a first reading, on six or seven seconds, is made without
 * them: on so little the two lags are noise, and sent some records to two
 * thirds of their tempo).
 */
static double comb(const float *r, int lmax, double bpm)
{
	double period = 60.0 * FPS / bpm, sum = 0, wsum = 0, bar, lag;
	const int span = lmax > COMB_MAX ? COMB_MAX : lmax;
	const double fade = 0.6 * span;

	for (lag = period; lag < span - 2; lag += period) {
		double w = lag < fade ? 1 : 0.5 + 0.5 * cos(acos(-1.0) * (lag - fade) / (span - fade));

		sum += w * lag_value(r, lmax, lag);
		wsum += w;
	}
	if (wsum <= 0)
		return 0;
	sum /= wsum;
	bar = (lmax - 2 - 8 * period) / (BAR_FADE * lmax);
	if (bar > 0) {
		if (bar > 1)
			bar = 1;
		bar *= BAR_GAIN;
		sum = (sum + bar * 0.5 * (lag_value(r, lmax, 4 * period) + lag_value(r, lmax, 8 * period))) /
		      (1 + bar);
	}
	return sum;
}

/*
 * The best-fitting tempo between lo and hi. Its score is cut down if the curve
 * does not repeat at the beat itself, only at some multiple: that is not a
 * beat but, say, a click once per turn in a run-out groove (1.8 s, which
 * would otherwise read 100.00).
 */
static struct estimate comb_search(const float *r, int lmax, double lo, double hi)
{
	struct estimate e = { 0, -1 };
	double bpm, s, from, to, first, half, twice;

	for (bpm = lo; bpm < hi; bpm += 0.2) {
		s = comb(r, lmax, bpm);
		if (s > e.score) {
			e.score = s;
			e.bpm = bpm;
		}
	}
	from = e.bpm - 0.2 < lo ? lo : e.bpm - 0.2;
	to = e.bpm + 0.2 > hi ? hi : e.bpm + 0.2;
	for (bpm = from; bpm <= to; bpm += 0.01) {
		s = comb(r, lmax, bpm);
		if (s > e.score) {
			e.score = s;
			e.bpm = bpm;
		}
	}
	/*
	 * In drum and bass next to nothing repeats after one beat, but then it does after a
	 * half and after two. In a run-out groove nothing does but the turn, four or three beats.
	 */
	first = lag_value(r, lmax, 60.0 * FPS / e.bpm);
	half = lag_value(r, lmax, 30.0 * FPS / e.bpm);
	twice = lag_value(r, lmax, 120.0 * FPS / e.bpm);
	if (half > twice)
		half = twice;
	first = FIRST_GAIN * (half > first ? half : first);
	if (first < e.score)
		e.score = first > 0 ? first : 0;
	return e;
}

static const double rival[RIVALS] = { 2.0 / 3, 3.0 / 4, 4.0 / 5, 5.0 / 4, 4.0 / 3, 3.0 / 2 };

/* The best fit within half a percent of BPM. */
static double comb_near(const float *r, int lmax, double bpm)
{
	double best = -1, s;
	int k;

	for (k = -5; k <= 5; k++) {
		s = comb(r, lmax, bpm * (1 + 0.001 * k));
		if (s > best)
			best = s;
	}
	return best;
}

/*
 * A beat and two thirds of it, or four fifths, often fit about equally, and a
 * passage where the other is a little ahead says nothing against a minute in
 * which it was behind. So that is kept count of, once the bars can be heard.
 */
static void ledger_add(struct deck *d, const float *r, int lmax)
{
	double held = comb_near(r, lmax, d->bpm);
	int i;

	for (i = 0; i < RIVALS; i++)
		d->ledger[i] += held - comb_near(r, lmax, d->bpm * rival[i]) - d->ledger[i] / LEDGER;
}

/* Which part of the tempo OF this is, as an index into rival, or -1. */
static int part_of(double bpm, double of)
{
	int i;

	for (i = 0; i < RIVALS; i++)
		if (of > 0 && fabs(bpm / (of * rival[i]) - 1) < 0.02)
			return i;
	return -1;
}

/*
 * A tempo that has proven itself is not up for discussion while its beat is
 * away. What plays on in a breakdown is a line in threes, the echo of a dotted
 * note, and that is a beat of its own at two thirds or four thirds of the tempo.
 */
static int home_away(const struct deck *d)
{
	return d->home > 0 && d->away > 0 && d->away <= AWAY_MAX;
}

/* Whether the tempo held is still owed more than another one has shown. */
static int ledger_holds(const struct deck *d, double bpm)
{
	int i = part_of(bpm, d->bpm);

	return i >= 0 && (d->ledger[i] > 0 || home_away(d));
}

/* The tempo is lost, but the music goes on: what it was is still known. */
static void deck_lose(struct deck *d)
{
	d->locked = 0;
	d->hold = 0;
	d->shift_run = d->alt_run = d->alt_clear = 0;
	d->heard = 0;
	d->cand[0] = d->cand[1] = d->cand[2] = 0;
	d->odf_from = d->odf_count;
	d->phased = 0;
	d->jump_run = 0;
	d->stopped = 0;
	d->tapped = 0;
	d->said = 0;
}

/* What the DJ has tapped was said of what they heard then. */
static void tap_over(struct deck *d)
{
	d->tapped = 0;
	if (d->tap_hint)
		d->hint = 0;
	d->tap_hint = 0;
}

/* What comes next has nothing to do with what was. */
static void deck_forget(struct deck *d)
{
	deck_lose(d);
	d->home = 0;
	tap_over(d);
}

/*
 * There is nothing but the groove, or the needle is up for a moment. It can be a stop in the
 * music, a hand on the record, the gap before the next track or the needle's way to it. The
 * tempo is held, and is the first to be tried when there is music again. But what it has proven
 * it has proven for this track, and against another tempo that counts no more.
 */
static void deck_stop(struct deck *d)
{
	int i;

	d->home = 0;
	d->heard = d->away = 0;
	tap_over(d);
	if (!d->locked)
		return;
	d->stopped = 1;
	d->odf_from = d->anchor = d->odf_count;
	d->shift_run = d->alt_run = d->alt_clear = 0;
	d->cand_score[0] = d->cand_score[1] = d->cand_score[2] = 0;
	for (i = 0; i < RIVALS; i++)
		if (d->ledger[i] > LEDGER_LEFT)
			d->ledger[i] = LEDGER_LEFT;
}

/* The last N frames of the onset curve, the lowest bands counting extra, without their local average. */
static void hits(const struct deck *d, float *y, int n, double low)
{
	SCRATCH double cum[TAP_WIN + 1];
	const int half = 2 * FPS / 5;
	int i;

	for (i = 0; i < n; i++) {
		long f = d->odf_count - n + i;

		y[i] = (float)(d->odf[f & (ODF_N - 1)] + low * d->low[f & (ODF_N - 1)]);
	}
	for (cum[0] = 0, i = 0; i < n; i++)
		cum[i + 1] = cum[i] + y[i];
	for (i = 0; i < n; i++) {
		int a = i < half ? 0 : i - half, e = i + half + 1 > n ? n : i + half + 1;
		double v = y[i] - (cum[e] - cum[a]) / (e - a);

		y[i] = v > 0 ? (float)v : 0;
	}
}

/* What there is at every PERIOD frames of y, one of them at AT: the sum, and how many. */
static double at_beats(const float *y, int n, double at, double period, int *beats)
{
	double sum = 0, t;

	*beats = 0;
	for (t = at + ceil((1 - at) / period) * period; t < n - 2; t += period, ++*beats) {
		int k = (int)t;

		sum += y[k] + (t - k) * (y[k + 1] - y[k]);
	}
	return sum;
}

/*
 * The DJ has tapped along. The taps are off by 20 ms or so each, and all of them by about as much
 * again, but the beats that are meant are near them: of all that are, those with the most in them.
 */
static void tap_fit(struct deck *d)
{
	SCRATCH float y[TAP_WIN];
	long have = d->odf_count - d->odf_from;
	int n = have < TAP_WIN ? (int)have : TAP_WIN, i, k, beats;
	double from = d->odf_count - n, best = -HUGE_VAL, period = d->tap_period, place = d->tap_place, rms = 0;

	hits(d, y, n, TAP_LOW);
	for (i = 0; i < n; i++)
		rms += y[i] * y[i];
	rms = n > 0 ? sqrt(rms / n) : 0;
	for (i = -30; i <= 30 && rms > 0; i++) {
		double p = d->tap_period * (1 + 0.1 * i * d->tap_sure);

		for (k = -30; k <= 30; k++) {
			double a = d->tap_place + 0.1 * k * TAP_PLACE;
			double s = at_beats(y, n, a - from, p, &beats) / rms;

			if (beats < 2)
				continue;
			/* So many hits say as much as their number, but noise adds up to its root. */
			s = s / sqrt(6.0 * beats) - TAP_COST * 0.01 * (i * i + k * k);
			if (s > best) {
				best = s;
				period = p;
				place = a;
			}
		}
	}
	d->bpm = 60.0 * FPS / period;
	d->next_beat = place;
	while (d->next_beat - ONSET_LATE < d->odf_count)
		d->next_beat += period;
}

/* How far this is from the nearest of beats that are PERIOD apart, one of them at 0. */
static double from_beat(double at, double period)
{
	return at - period * floor(at / period + 0.5);
}

/*
 * Where in the beat the hits fall: lay the last seconds over themselves one beat
 * at a time, recent beats counting most, and take the place where the most lands.
 * The lowest bands count extra, or the hats between the beats would win at times.
 * If the DJ has said where the beat is, only near there: of a drum on the beat and a
 * louder one between the beats they know which is which.
 * Returns the last beat's position, in frames, or -1.
 */
static double beat_place(const struct deck *d)
{
	SCRATCH float y[PHASE_WIN];
	double period = 60.0 * FPS / d->bpm, best = 0, at = -1, prev = 0, cur = 0, next;
	long have = d->odf_count - d->odf_from;
	int n = have < PHASE_WIN ? (int)have : PHASE_WIN, b, p, steps = (int)ceil(period);

	if (n < 3 * period)
		return -1;
	hits(d, y, n, LOW_WEIGHT);
	/* p frames before the newest; one step past either end, to interpolate */
	for (p = -1; p <= steps; p++) {
		double w = 1;

		next = 0;
		for (b = 0; ; b++, w *= 0.9) {
			double t = n - 2 - (p + 1) - b * period;
			int k = (int)floor(t);

			if (k < 1)
				break;
			if (k + 1 < n)
				next += w * (y[k] + (t - k) * (y[k + 1] - y[k]));
		}
		if (p >= 1 && cur > best && cur >= prev && cur >= next &&
		    (!d->said || fabs(from_beat(d->odf_count - 2 - p - d->next_beat, period)) < TAP_NEAR * period)) {
			double curve = prev - 2 * cur + next;

			best = cur;
			at = p + (curve < 0 ? 0.5 * (prev - next) / curve : 0);
		}
		prev = cur;
		cur = next;
	}
	return at < 0 ? -1 : d->odf_count - 2 - at;
}

/* Once a second while the beat can be heard: keep next_beat on it. */
static void beat_follow(struct deck *d, const struct config *cfg)
{
	double period = 60.0 * FPS / d->bpm, place = beat_place(d), off;

	if (place < 0)
		return;
	if (!d->phased) {
		d->next_beat = place;
		d->phased = 1;
		d->jump_run = 0;
	} else {
		off = from_beat(place - d->next_beat, period);
		if (fabs(off) < 0.12 * period) {
			d->next_beat += 0.5 * off;
			d->jump_run = 0;
		} else if (d->jump_run && fabs(off - d->jump) < 0.08 * period) {
			/* Somewhere else, three seconds running: that is the beat. */
			if (++d->jump_run >= 3) {
				d->next_beat += off;
				d->jump_run = 0;
			}
		} else {
			d->jump = off;
			d->jump_run = 1;
		}
	}
	/* On to the next one: not the beat just told, nor one long past. */
	while (d->next_beat < d->told_beat + 0.6 * period ||
	       d->next_beat - ONSET_LATE - cfg->lead < d->odf_count - 0.2 * period)
		d->next_beat += period;
}

static double score_conf(double score)
{
	double c = (score - 0.05) / 0.45;

	return c < 0 ? 0 : c > 1 ? 1 : c;
}

static int close_to(double a, double b, double tol)
{
	return a > 0 && b > 0 && fabs(a - b) <= tol * b;
}

/* A second of music has arrived: lock, follow, hold or give up. */
/* Whether the tempo found over everything has been the same for long enough to be believed. */
static int settled(const struct deck *d, int n)
{
	/* With a hint there is little left to get wrong: twice running will do. */
	return d->cand_score[0] >= SCORE_LOCK && d->cand_score[1] >= SCORE_LOCK &&
		close_to(d->cand[1], d->cand[0], 0.01) &&
		(d->hint > 0 || (n >= WIN_MIN && d->cand_score[2] >= SCORE_LOCK &&
				 close_to(d->cand[2], d->cand[0], 0.01)));
}

static void deck_track(struct deck *d, const struct config *cfg)
{
	SCRATCH float r[LAG_MAX + 1], rs[LAG_MAX + 1];
	struct estimate free_e, trk, sh;
	double now = 0;         /* how well the last five seconds fit the tempo held */
	double range_lo = d->hint > 0 ? d->hint * (1 - HINT_SPAN) : cfg->bpm_lo;
	double range_hi = d->hint > 0 ? d->hint * (1 + HINT_SPAN) : cfg->bpm_hi;
	long have = d->odf_count - d->odf_from;
	int n, lmax;

	if (d->tapped) {
		d->tapped--;
		tap_fit(d);
		return;
	}
	if (d->tap_hint && !--d->tap_hint)
		d->hint = 0;
	if (d->stopped) {
		d->conf *= 0.9;
		if (++d->hold > cfg->hold_s) {
			deck_forget(d);
			d->conf = 0;
			return;
		}
	}
	n = have > WIN_LONG ? WIN_LONG : (int)have;
	if (n < (d->hint > 0 ? HINT_MIN : WIN_SHORT)) {
		if (!d->locked)
			d->conf = 0;
		return;
	}
	lmax = n / 2 > LAG_MAX ? LAG_MAX : n / 2;
	if (!odf_autocorr(d, n, lmax, r)) {
		free_e.bpm = 0;
		free_e.score = 0;
	} else {
		free_e = comb_search(r, lmax, range_lo, range_hi);
	}
	d->cand[2] = d->cand[1]; d->cand_score[2] = d->cand_score[1];
	d->cand[1] = d->cand[0]; d->cand_score[1] = d->cand_score[0];
	d->cand[0] = free_e.bpm; d->cand_score[0] = free_e.score;

	/* After a stop. The same track goes on, or else this is as good as a new record. */
	if (d->stopped) {
		struct estimate own = { 0, 0 };

		if (free_e.bpm > 0)
			own = comb_search(r, lmax, d->bpm * (1 - SAME), d->bpm * (1 + SAME));
		if (own.score < SCORE_LOCK || own.score < HOME_SHARE * free_e.score) {
			if (!settled(d, n))
				return;
			own = free_e;
			memset(d->ledger, 0, sizeof(d->ledger));
			d->phased = d->said = 0;        /* its beats are somewhere else, too */
		}
		d->stopped = 0;
		d->bpm = own.bpm;
		d->conf = score_conf(own.score);
		d->hold = 0;
		return;
	}

	if (!d->locked) {
		/* After a long breakdown: the music's own tempo again, not a part of it. */
		d->away++;
		if (home_away(d) && free_e.score >= SCORE_LOCK && part_of(free_e.bpm, d->home) >= 0) {
			struct estimate own = comb_search(r, lmax, d->home * 0.98, d->home * 1.02);

			if (own.score < SCORE_LOCK || own.score < HOME_SHARE * free_e.score) {
				d->conf = 0;
				return;
			}
			free_e = own;
			d->cand[0] = own.bpm;
			d->cand_score[0] = own.score;
		}
		d->conf = score_conf(free_e.score);
		if (settled(d, n)) {
			d->locked = 1;
			d->bpm = free_e.bpm;
			d->hold = 0;
			d->anchor = d->odf_from;
			d->shift_run = d->alt_run = d->alt_clear = 0;
			d->heard = d->away = 0;
			if (!close_to(d->bpm, d->home, TRACK_SPAN))
				d->home = 0;
			memset(d->ledger, 0, sizeof(d->ledger));
		}
		return;
	}

	/* Locked. The tempo near the lock, over everything since the anchor... */
	{
		long since = d->odf_count - d->anchor;
		int nt = since > n ? n : (int)since;
		int lt = nt / 2 > LAG_MAX ? LAG_MAX : nt / 2;
		double lo = d->bpm * (1 - TRACK_SPAN), hi = d->bpm * (1 + TRACK_SPAN);

		if (d->hint > 0) {
			lo = lo < range_lo ? range_lo : lo;
			hi = hi > range_hi ? range_hi : hi;
		}
		trk.bpm = d->bpm;
		trk.score = 0;
		if (nt == n && free_e.bpm > 0)
			trk = comb_search(r, lmax, lo, hi);
		else if (nt >= WIN_SHORT && odf_autocorr(d, nt, lt, rs))
			trk = comb_search(rs, lt, lo, hi);
		/*
		 * One track can run into the next, whose tempo is its own, and a part of that
		 * can be near this one. So far away only the best fit of all will do.
		 */
		if (d->hold >= GAP && !close_to(trk.bpm, d->bpm, SAME) &&
		    !close_to(trk.bpm, free_e.bpm, 0.01)) {
			trk.bpm = d->bpm;
			trk.score = 0;
		}

		/* ...and over the last five seconds alone, to catch the pitch fader. */
		sh.bpm = 0;
		sh.score = 0;
		if (odf_autocorr(d, WIN_SHORT, WIN_SHORT / 2, rs))
			sh = comb_search(rs, WIN_SHORT / 2, lo, hi);
		if (nt > WIN_SHORT && sh.score >= SCORE_LOCK &&
		    !close_to(sh.bpm, trk.bpm, 0.007) &&
		    sh.score > SHIFT_GAIN * comb(rs, WIN_SHORT / 2, trk.bpm) + SHIFT_MARGIN) {
			if (++d->shift_run >= 2) {
				d->anchor = d->odf_count - WIN_SHORT;
				trk = sh;
				d->shift_run = 0;
			}
		} else {
			d->shift_run = 0;
		}
		if (sh.bpm > 0)
			now = comb(rs, WIN_SHORT / 2, trk.bpm);
	}

	/*
	 * Follow only while the beat is still there: in a breakdown the long
	 * stretch goes on fitting for many seconds on what came before.
	 */
	if (trk.score >= SCORE_HOLD && now >= SCORE_HOLD) {
		/*
		 * Small moves are eased, so the last digits do not dance: the more so in
		 * a breakdown and just after it, when there is little to go by.
		 */
		if (close_to(trk.bpm, d->bpm, 0.004))
			d->bpm += (d->away ? 0.1 : 0.5) * (trk.bpm - d->bpm);
		else
			d->bpm = trk.bpm;
		d->conf = score_conf(now < trk.score ? now : trk.score);
		d->hold = 0;
		if (++d->heard == PROVEN)
			d->usual = now;
		if (d->heard >= PROVEN)
			d->home = d->bpm;
	} else {
		d->conf *= 0.9;
		if (++d->hold > cfg->hold_s) {
			deck_lose(d);
			d->conf = 0;
			return;
		}
	}

	if (d->home > 0) {
		if (now >= (d->away > 0 ? BACK : AWAY) * d->usual) {
			d->usual += 0.05 * (now - d->usual);
			/* Back again. What was heard without it says nothing. */
			if (d->away >= WIN_SHORT / FPS) {
				d->odf_from = d->anchor = d->odf_count - WIN_SHORT;
				d->alt_run = d->alt_clear = d->shift_run = 0;
				d->away = (WIN_SHORT - WIN_LONG) / FPS;
				return;
			}
			d->away = d->away < 0 ? d->away + 1 : 0;
		} else {
			d->away = d->away < 0 ? 1 : d->away + 1;
			if (d->away > AWAY_MAX) {
				d->usual = now;         /* this is how the music goes now */
				d->away = 0;
			}
		}
	}

	/*
	 * A different tempo altogether (another record with no gap, or a
	 * first lock on a misleading intro): move to it once it has fitted
	 * clearly better than the one held for five seconds, or has been the
	 * best fit of all for ten. The second is how a broken beat gets from
	 * a first reading at two thirds or four fifths to its tempo, once
	 * the bars have been heard: the two fit about equally. The same ten
	 * seconds are not enough against a tempo that has long fitted better,
	 * nor five against one that has proven itself, if it is a part of it.
	 */
	if (n == WIN_LONG && free_e.bpm > 0 && !home_away(d))
		ledger_add(d, r, lmax);
	if (free_e.score >= SCORE_LOCK && !close_to(free_e.bpm, d->bpm, 0.04) &&
	    (d->alt_run == 0 || close_to(free_e.bpm, d->alt_bpm, 0.01))) {
		if (d->alt_run == 0)
			d->alt_bpm = free_e.bpm;
		d->alt_run++;
		d->alt_clear = free_e.score > 1.25 * trk.score ? d->alt_clear + 1 : 0;
		/* Not to the octave below a record pitched out of the range, though. */
		if ((d->alt_clear >= 5 && !(home_away(d) && ledger_holds(d, free_e.bpm))) ||
		    (d->alt_run >= ALT_SLOW && !close_to(2 * free_e.bpm, d->bpm, 0.04) &&
		     !close_to(free_e.bpm, 2 * d->bpm, 0.04) && !ledger_holds(d, free_e.bpm))) {
			d->bpm = free_e.bpm;
			d->phased = 0;
			d->heard = 0;
			d->home = 0;
			d->conf = score_conf(free_e.score);
			d->anchor = d->odf_count - (n < 8 * FPS ? n : 8 * FPS);
			d->hold = 0;
			d->alt_run = d->alt_clear = d->shift_run = 0;
			memset(d->ledger, 0, sizeof(d->ledger));
		}
	} else {
		d->alt_run = d->alt_clear = 0;
	}
}

static void deck_second(struct deck *d, int number, const struct config *cfg)
{
	double ms = (d->sum_l2 + d->sum_r2) / (2.0 * RATE);
	double level = ms > 1e-12 ? 10 * log10(ms) : -120;
	double share = d->frames ? (double)d->tonal / d->frames : 0;
	double corr = d->sum_l2 > 0 && d->sum_r2 > 0 ?
		d->sum_lr / sqrt(d->sum_l2 * d->sum_r2) : 1;
	double balance = d->sum_l2 > 0 && d->sum_r2 > 0 ?
		fabs(10 * log10(d->sum_l2 / d->sum_r2)) : 99;
	int quadrature = fabs(corr) < 0.3 && balance < 6;
	int silent = d->up > RATE / 2;
	int stop = d->up > 0 || (d->frames && d->empty > 0.9 * d->frames);
	const char *state;

	d->sum_l2 = d->sum_r2 = d->sum_lr = 0;
	d->frames = d->tonal = d->empty = d->up = 0;
	if (stop)
		deck_stop(d);

	if (silent) {
		/* A record that is held for a second or two is the same one afterwards. */
		if (++d->silent_run >= 3) {
			deck_forget(d);
			d->mid = 0;
			d->tc_run = 0;
			d->conf = 0;
		}
		state = d->locked ? "locked" : "silent";
	} else {
		d->silent_run = 0;
		/*
		 * A control record is one tone (1 kHz at 33 rpm, moving with
		 * the platter), left and right equally loud and a quarter
		 * cycle apart, so uncorrelated. Both together start the
		 * timecode state: a whistled solo is a tone too, but not that
		 * kind of stereo. A scratch smears the tone, so once started
		 * the state needs less of it, and outlasts two seconds without.
		 */
		if (quadrature && share >= (d->tc_run ? 0.15 : 0.6))
			d->tc_run = 3;
		else if (d->tc_run)
			d->tc_run--;
		if (d->tc_run) {
			deck_forget(d);
			d->conf = 0;
			state = "timecode";
		} else {
			if (stop && !d->locked)
				d->conf = 0;
			else
				deck_track(d, cfg);
			state = d->locked ? "locked" : "listening";
			/* In a breakdown the count goes on by itself. */
			if (cfg->beats && d->locked && d->hold == 0 && !d->tapped)
				beat_follow(d, cfg);
		}
	}
	d->listening = !strcmp(state, "listening");
	d->hears = silent ? DJMT1_SILENCE : d->tc_run ? DJMT1_TIMECODE : DJMT1_MUSIC;
	d->level = level;
	if (cfg->quiet)
		return;
	printf("%d %s %.2f %.2f %.1f", number, state, d->locked ? d->bpm : 0.0,
	       d->conf, level);
	if (cfg->debug)
		printf(" free=%.2f/%.3f tonal=%.2f corr=%.2f hold=%d",
		       d->cand[0], d->cand_score[0], share, corr, d->hold);
	putchar('\n');
}

#ifdef DJMT1_BPM_LIBRARY

struct djmt1_beats {
	struct config cfg;
	struct deck deck;
	int in_second;
};

struct djmt1_beats *djmt1_beats_new(void)
{
	static int ready;
	struct djmt1_beats *b = calloc(1, sizeof(*b));

	if (!b)
		return NULL;
	if (!ready)
		tables_init();
	ready = 1;
	b->cfg = (struct config){ .bpm_lo = 75, .bpm_hi = 150, .hold_s = 30,
				  .channels = 2, .beats = 1, .quiet = 1 };
	djmt1_needle_start(&b->deck.needle, RATE);
	b->deck.level = -120;
	return b;
}

void djmt1_beats_free(struct djmt1_beats *b)
{
	free(b);
}

void djmt1_beats_reset(struct djmt1_beats *b)
{
	deck_forget(&b->deck);
	b->deck.tc_run = 0;
	b->deck.conf = 0;
	b->deck.hint = 0;
	b->deck.tap_hint = 0;
}

/* On what has been heard: deck_forget() would drop that. */
static void start_again(struct deck *d)
{
	d->locked = 0;
	d->hold = 0;
	d->shift_run = d->alt_run = d->alt_clear = 0;
	d->heard = 0;
	d->home = 0;
	d->cand[0] = d->cand[1] = d->cand[2] = 0;
	d->phased = 0;
	d->jump_run = 0;
	d->stopped = 0;
	d->conf = 0;
}

void djmt1_beats_hint(struct djmt1_beats *b, double bpm)
{
	struct deck *d = &b->deck;

	d->tapped = d->tap_hint = 0;
	if (!(bpm > 0)) {
		d->hint = 0;            /* the tempo held stays; the search is free again */
		return;
	}
	d->hint = bpm < 30 ? 30 : bpm > 300 ? 300 : bpm;
	if (d->locked && close_to(d->bpm, d->hint, HINT_SPAN))
		return;
	start_again(d);
}

void djmt1_beats_tap(struct djmt1_beats *b, double bpm, double beat, int taps)
{
	struct deck *d = &b->deck;

	if (!(bpm > 0) || taps < 3)
		return;
	djmt1_beats_hint(b, bpm);
	start_again(d);
	d->tap_period = 60.0 * FPS / d->hint;
	d->tap_place = beat / (HOP * DECIM) + ONSET_LATE;
	/* The slope of a line through so many points, each that far off it. */
	d->tap_sure = TAP_TEMPO / d->tap_period / sqrt(taps * (taps * (double)taps - 1) / 12);
	d->tapped = TAP_S;
	d->tap_hint = TAP_HINT;
	d->locked = d->phased = d->said = 1;
	d->anchor = d->odf_from;
	memset(d->ledger, 0, sizeof(d->ledger));
	tap_fit(d);
}

void djmt1_beats_feed(struct djmt1_beats *b, const float *stereo, int frames)
{
	int i;

	for (i = 0; i < frames; i++) {
		deck_sample(&b->deck, 1, &b->cfg, stereo[2 * i], stereo[2 * i + 1]);
		if (++b->in_second == RATE) {
			b->in_second = 0;
			deck_second(&b->deck, 1, &b->cfg);
		}
	}
}

void djmt1_beats_get(const struct djmt1_beats *b, struct djmt1_beats_state *s)
{
	const struct deck *d = &b->deck;

	s->hears = d->hears;
	s->locked = d->locked && d->phased;
	s->held = d->hold;
	s->bpm = d->locked ? d->bpm : 0;
	s->frames_per_beat = d->locked ? 60.0 * RATE / d->bpm : 0;
	s->beat = (d->next_beat - ONSET_LATE) * HOP * DECIM;
	s->confidence = d->conf;
	s->level_db = d->level;
}

#else   /* the program */

#include "djmt1_key.c"

static volatile sig_atomic_t begin_again[2];

static void on_signal(int sig)
{
	begin_again[sig == SIGUSR1 ? 0 : 1] = 1;
}

static void usage(FILE *f)
{
	fputs("usage: djmt1-bpm [options] < raw 48 kHz audio\n"
	      "  --range LO:HI   tempos reported, BPM (default 75:150). HI is at most twice\n"
	      "                  LO: at exactly twice, every tempo has one reading in range\n"
	      "                  (174 reads 87.00); narrower, some tempos have none.\n"
	      "  --channels N    interleaved channels on stdin (default 6: deck 1 is\n"
	      "                  channels 1-2, deck 2 is 3-4). 2 is one deck, for tests.\n"
	      "  --format F      s24 (3 bytes, little-endian; default) or s16\n"
	      "  --hold S        seconds a tempo is kept with no beat to hear (default 30)\n"
	      "  --beats         also print each beat (and, before there is a tempo, each hit)\n"
	      "  --beat-lead MS  print a beat this long before it is heard (default 0)\n"
	      "  --key           also print each deck's musical key: deck key camelot\n"
	      "                  confidence cents (8A 0.74 -12), or - 0.00 0 for none\n"
	      "  --debug         more fields on each line\n"
	      "One line per deck per second of audio: deck state bpm confidence level.\n", f);
}

int main(int argc, char **argv)
{
	struct config cfg = { .bpm_lo = 75, .bpm_hi = 150, .hold_s = 30, .channels = 6, .bytes = 3 };
	static struct deck deck[2];
	static struct key_deck keys[2];
	static unsigned char buf[65536];
	size_t have = 0, frame_bytes;
	long in_second = 0;
	int ndecks, i, idle = 0;

	for (i = 1; i < argc; i++) {
		const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : NULL;

		if (!strcmp(a, "--debug")) {
			cfg.debug = 1;
		} else if (!strcmp(a, "--beats")) {
			cfg.beats = 1;
		} else if (!strcmp(a, "--key")) {
			cfg.key = 1;
		} else if (!strcmp(a, "-h") || !strcmp(a, "--help")) {
			usage(stdout);
			return 0;
		} else if (!v) {
			usage(stderr);
			return 2;
		} else if (!strcmp(a, "--range")) {
			if (sscanf(v, "%lf:%lf", &cfg.bpm_lo, &cfg.bpm_hi) != 2 ||
			    cfg.bpm_lo < 30 || cfg.bpm_hi > 300 ||
			    cfg.bpm_hi < cfg.bpm_lo * 1.2 ||
			    cfg.bpm_hi > cfg.bpm_lo * 2.0001) {
				fputs("djmt1-bpm: --range wants LO:HI within 30:300, HI from 1.2 to 2 times LO\n", stderr);
				return 2;
			}
			i++;
		} else if (!strcmp(a, "--channels")) {
			cfg.channels = atoi(v);
			i++;
		} else if (!strcmp(a, "--format")) {
			cfg.bytes = !strcmp(v, "s16") ? 2 : !strcmp(v, "s24") ? 3 : 0;
			i++;
		} else if (!strcmp(a, "--beat-lead")) {
			cfg.lead = atof(v) * FPS / 1000;
			i++;
		} else if (!strcmp(a, "--hold")) {
			cfg.hold_s = atoi(v);
			i++;
		} else {
			usage(stderr);
			return 2;
		}
	}
	if (cfg.channels < 2 || cfg.channels > 32 || !cfg.bytes || cfg.hold_s < 0) {
		usage(stderr);
		return 2;
	}
	ndecks = cfg.channels >= 4 ? 2 : 1;
	frame_bytes = (size_t)cfg.channels * cfg.bytes;
	tables_init();
	for (i = 0; i < ndecks; i++)
		djmt1_needle_start(&deck[i].needle, RATE);
	if (cfg.key)
		key_tables_init();
	setvbuf(stdout, NULL, _IOLBF, 0);
	{
		struct sigaction sa;

		memset(&sa, 0, sizeof(sa));
		sa.sa_handler = on_signal;
		sigemptyset(&sa.sa_mask);
		sigaction(SIGUSR1, &sa, NULL);
		sigaction(SIGUSR2, &sa, NULL);
	}

	for (;;) {
		struct pollfd pfd = { 0, POLLIN, 0 };
		ssize_t got;
		size_t off;
		int rc = poll(&pfd, 1, 1000);

		for (i = 0; i < ndecks; i++) {
			if (begin_again[i]) {
				begin_again[i] = 0;
				deck_forget(&deck[i]);
				deck[i].tc_run = 0;
				deck[i].conf = 0;
				key_forget(&keys[i]);
			}
		}

		if (rc < 0 && errno == EINTR)
			continue;
		if (rc == 0) {
			/*
			 * No audio is arriving (nothing is capturing on the
			 * main device): after two seconds of that, say silent.
			 */
			if (++idle >= 2) {
				for (i = 0; i < ndecks; i++) {
					deck_forget(&deck[i]);
					deck[i].tc_run = 0;
					printf("%d silent 0.00 0.00 -120.0\n", i + 1);
					if (cfg.key)
						key_second(&keys[i], i + 1, 1, 1, 0);
				}
			}
			continue;
		}
		got = read(0, buf + have, sizeof(buf) - have);
		if (got < 0 && errno == EINTR)
			continue;
		if (got <= 0)
			break;
		idle = 0;
		have += (size_t)got;
		for (off = 0; off + frame_bytes <= have; off += frame_bytes) {
			const unsigned char *p = buf + off;

			for (i = 0; i < ndecks; i++) {
				const unsigned char *q = p + (size_t)i * 2 * cfg.bytes;
				float l, r;

				if (cfg.bytes == 3) {
					l = (float)((int32_t)((uint32_t)q[0] << 8 | (uint32_t)q[1] << 16 | (uint32_t)q[2] << 24) >> 8) / 8388608.0f;
					r = (float)((int32_t)((uint32_t)q[3] << 8 | (uint32_t)q[4] << 16 | (uint32_t)q[5] << 24) >> 8) / 8388608.0f;
				} else {
					l = (float)(int16_t)(q[0] | q[1] << 8) / 32768.0f;
					r = (float)(int16_t)(q[2] | q[3] << 8) / 32768.0f;
				}
				deck_sample(&deck[i], i + 1, &cfg, l, r);
				if (cfg.key)
					key_sample(&keys[i], l, r);
			}
			if (++in_second == RATE) {
				in_second = 0;
				for (i = 0; i < ndecks; i++) {
					deck_second(&deck[i], i + 1, &cfg);
					if (cfg.key)
						key_second(&keys[i], i + 1, deck[i].silent_run > 0,
							   deck[i].silent_run >= 3 || deck[i].tc_run > 0,
							   cfg.debug);
				}
				fflush(stdout);
			}
		}
		have -= off;
		memmove(buf, buf + off, have);
	}
	return 0;
}

#endif  /* DJMT1_BPM_LIBRARY */
