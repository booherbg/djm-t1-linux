// SPDX-License-Identifier: MIT
//
// The musical key of whatever record is playing, for djmt1-bpm --key. This
// file is included by djmt1_bpm.c (one program reads the audio; the build
// stays one compiler command) and uses nothing of the tempo code: main()
// hands it each sample, and once a second says whether the deck is silent or
// playing a control record.
//
//   <deck> key <camelot> <confidence> <cents>
//   1 key 8A 0.74 -12       A minor, sounding 12 cents under A = 440 Hz
//   1 key - 0.00 0          no key it would stand behind
//
// A line is printed when the reading changes, and every KEY_REPEAT seconds.
// The key is the one that sounds: the pitch fader moves it, about 6% to the
// semitone, and cents says how far the record's notes sit from concert pitch
// (-50 to 50, a little further before the reading moves to the next key).
//
// How: each deck is mixed to mono and decimated to 4 kHz. Four 1 s spectra a
// second are averaged; what stands above the spectrum around it (the notes,
// not the drums or the surface noise) is laid on one octave in steps of 5
// cents. Those seconds add up, the old ones fading. The record's tuning is
// where on the semitone the sum is densest; folded to twelve notes at that
// tuning, the sum is compared with the pattern of each major and minor key.
// A key is shown once the best has led for some seconds by enough. A pitch
// change is seen as the last seconds matching the earlier sum best when
// shifted, and the sum is then shifted with them. See README.md.

#ifndef KEY_F_LO
#define KEY_F_LO 65.0           /* Hz: notes below are too close for a 1 s spectrum */
#endif
#ifndef KEY_F_HI
#define KEY_F_HI 1700.0         /* Hz: the decimation filter is clean up to here */
#endif
#define KEY_DECIM 12            /* 48 kHz -> 4 kHz */
#define KEY_RATE (RATE / KEY_DECIM)
#define KEY_TAPS 288
#define KEY_FFT 4096            /* 1.02 s at 4 kHz, bins 0.98 Hz apart */
#define KEY_HOP (KEY_RATE / 4)
#define KEY_FINE 240            /* steps to the octave: 5 cents */
#define KEY_SEMI (KEY_FINE / 12)
#define KEY_RECENT 6            /* seconds compared with what came before */
#define KEY_SHIFT_MAX 36        /* a pitch change looked for: up to 180 cents */

#ifndef KEY_BG_SEMIS
#define KEY_BG_SEMIS 1.5        /* the spectrum around a bin: this far each way */
#endif
#ifndef KEY_BG_GAIN
#define KEY_BG_GAIN 2.0         /* a peak stands this many times above it */
#endif
#ifndef KEY_HALF_LIFE
#define KEY_HALF_LIFE 90.0      /* seconds for what was heard to count half */
#endif
#ifndef KEY_TONAL_MIN
#define KEY_TONAL_MIN 0.05      /* least share of a second's spectrum in peaks */
#endif
#ifndef KEY_MIN_WEIGHT
#define KEY_MIN_WEIGHT 12.0     /* seconds of notes before any key */
#endif
#ifndef KEY_COHERE_MIN
#define KEY_COHERE_MIN 0.20     /* how far the peaks agree on a tuning */
#endif
#ifndef KEY_CORR_SHOW
#define KEY_CORR_SHOW 0.85      /* fit to a key's pattern, to show the key */
#endif
#ifndef KEY_CORR_KEEP
#define KEY_CORR_KEEP 0.80      /* and to go on showing it */
#endif
#ifndef KEY_SHOW_RUN
#define KEY_SHOW_RUN 4          /* seconds a key leads before it is shown */
#endif
#ifndef KEY_SWITCH_RUN
#define KEY_SWITCH_RUN 8        /* seconds another key leads before it replaces one shown */
#endif
#ifndef KEY_HIDE_RUN
#define KEY_HIDE_RUN 10         /* seconds without a key worth showing before "-" */
#endif
#ifndef KEY_SHIFT_CORR
#define KEY_SHIFT_CORR 0.5      /* a pitch change: the shifted fit is this good, */
#endif
#ifndef KEY_SHIFT_MARGIN
#define KEY_SHIFT_MARGIN 0.3    /* this much better than unshifted, */
#endif
#ifndef KEY_SHIFT_RUN
#define KEY_SHIFT_RUN 3         /* this many seconds running */
#endif
#ifndef KEY_SAME_MAX
#define KEY_SAME_MAX 0.9        /* two seconds less alike than this: the music moved */
#endif
#ifndef KEY_MIN_MOVES
#define KEY_MIN_MOVES 6.0        /* such seconds before any key */
#endif
#define KEY_REPEAT 5            /* seconds between lines when nothing changes */

struct key_deck {
	/* 48 kHz -> 4 kHz */
	float hist[KEY_TAPS];
	int hist_pos, phase;
	float ring[KEY_FFT];
	int ring_pos, hop_fill;
	/* this second */
	float power[KEY_FFT / 2];
	int frames;
	/* what was heard, on one octave */
	float recent[KEY_RECENT][KEY_FINE];
	float recent_w[KEY_RECENT];
	int recent_pos;
	float old[KEY_FINE];            /* everything before the recent seconds */
	double old_w;                   /* seconds of notes in it, faded */
	float ref;                      /* slow peak of a second's sum */
	double last[KEY_FINE];          /* the second before, smoothed */
	double same;                    /* how alike the last two seconds were, -1 to 1 */
	double moves;                   /* seconds that differed from the one before, faded */
	double grid;                    /* tuning, in fine steps from A = 440 */
	int tuned;
	int shift, shift_run;
	/* decisions */
	int cand, cand_run;             /* the key leading, 0 to 23, or -1 */
	int shown, weak_run;            /* the key printed, or -1 */
	double conf;
	int cents;
	int since_line;
	int told;                       /* a line has been printed since the start */
};

static float key_fir[KEY_TAPS];
static float key_win[KEY_FFT];
static float key_cos[KEY_FFT / 2], key_sin[KEY_FFT / 2];
static unsigned short key_rev[KEY_FFT];
static int key_lo, key_hi;              /* bins analysed */

/*
 * How much each note of the scale is heard in a key, tonic first: major, then
 * minor. Measured through this very analysis on the 59 tuning tracks (see
 * README.md), which is why they fit it better than the profiles in the
 * literature: a spectrum's overtones put more into the fifth and less into
 * the notes outside the scale than a listener's judgement does.
 */
static const double key_profile[2][12] = {
	{ 0.200, 0.025, 0.106, 0.033, 0.127, 0.066, 0.030, 0.174, 0.033, 0.087, 0.054, 0.065 },
	{ 0.225, 0.025, 0.090, 0.099, 0.041, 0.095, 0.017, 0.205, 0.036, 0.032, 0.110, 0.024 },
};

static void key_tables_init(void)
{
	const double pi = acos(-1.0);
	const double fc = (double)KEY_RATE / 2 / RATE;  /* cycles per sample */
	double sum = 0;
	int i, j, bits = 0;

	for (i = 0; i < KEY_TAPS; i++) {
		double t = i - (KEY_TAPS - 1) / 2.0;
		double s = sin(2 * pi * fc * t) / (pi * t);
		double w = 0.54 - 0.46 * cos(2 * pi * i / (KEY_TAPS - 1));

		key_fir[i] = (float)(s * w);
		sum += s * w;
	}
	for (i = 0; i < KEY_TAPS; i++)
		key_fir[i] /= (float)sum;
	for (i = 0; i < KEY_FFT; i++)
		key_win[i] = (float)(0.5 - 0.5 * cos(2 * pi * i / KEY_FFT));
	for (i = 0; i < KEY_FFT / 2; i++) {
		key_cos[i] = (float)cos(2 * pi * i / KEY_FFT);
		key_sin[i] = (float)-sin(2 * pi * i / KEY_FFT);
	}
	while ((1 << bits) < KEY_FFT)
		bits++;
	for (i = 0; i < KEY_FFT; i++) {
		int r = 0;

		for (j = 0; j < bits; j++)
			if (i & (1 << j))
				r |= 1 << (bits - 1 - j);
		key_rev[i] = (unsigned short)r;
	}
	key_lo = (int)ceil(KEY_F_LO * KEY_FFT / KEY_RATE);
	key_hi = (int)floor(KEY_F_HI * KEY_FFT / KEY_RATE);
}

static void key_fft(float *re, float *im)
{
	int len, i, j;

	for (i = 0; i < KEY_FFT; i++) {
		j = key_rev[i];
		if (j > i) {
			float t = re[i]; re[i] = re[j]; re[j] = t;
			t = im[i]; im[i] = im[j]; im[j] = t;
		}
	}
	for (len = 2; len <= KEY_FFT; len <<= 1) {
		int half = len / 2, step = KEY_FFT / len;

		for (i = 0; i < KEY_FFT; i += len) {
			for (j = 0; j < half; j++) {
				float wr = key_cos[j * step], wi = key_sin[j * step];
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

/* Nothing heard yet. The key shown stays as it is. */
static void key_clear(struct key_deck *k)
{
	memset(k->recent, 0, sizeof(k->recent));
	memset(k->recent_w, 0, sizeof(k->recent_w));
	memset(k->old, 0, sizeof(k->old));
	memset(k->power, 0, sizeof(k->power));
	k->frames = 0;
	k->old_w = 0;
	k->ref = 0;
	memset(k->last, 0, sizeof(k->last));
	k->same = 0;
	k->moves = 0;
	k->grid = 0;
	k->tuned = 0;
	k->shift_run = 0;
	k->cand = -1;
	k->cand_run = 0;
	k->weak_run = 0;
	k->conf = 0;
	k->cents = 0;
}

/* Start again (a signal): no key, and a line to say so at the next second. */
static void key_forget(struct key_deck *k)
{
	key_clear(k);
	k->shown = -1;
	k->told = 0;
}

static void key_sample(struct key_deck *k, float l, float r)
{
	static float re[KEY_FFT], im[KEY_FFT];
	int i, p, n;
	float acc = 0;
	const float *c = key_fir;

	k->hist[k->hist_pos] = 0.5f * (l + r);
	if (++k->hist_pos == KEY_TAPS)
		k->hist_pos = 0;
	if (++k->phase < KEY_DECIM)
		return;
	k->phase = 0;
	p = k->hist_pos;
	n = KEY_TAPS - p;
	for (i = 0; i < n; i++)
		acc += c[i] * k->hist[p + i];
	c += n;
	for (i = 0; i < p; i++)
		acc += c[i] * k->hist[i];
	k->ring[k->ring_pos] = acc;
	k->ring_pos = (k->ring_pos + 1) % KEY_FFT;
	if (++k->hop_fill < KEY_HOP)
		return;
	k->hop_fill = 0;
	for (i = 0; i < KEY_FFT; i++) {
		re[i] = k->ring[(k->ring_pos + i) % KEY_FFT] * key_win[i];
		im[i] = 0;
	}
	key_fft(re, im);
	for (i = key_lo - 2; i <= key_hi + 2; i++)
		k->power[i] += re[i] * re[i] + im[i] * im[i];
	k->frames++;
}

/*
 * The second's notes: the peaks of its averaged spectrum that stand clear of
 * the spectrum around them, each put at its place on the octave in out[].
 * Returns the share of the spectrum that was in such peaks.
 */
static double key_peaks(struct key_deck *k, float *out)
{
	static float amp[KEY_FFT / 2];
	static double cum[KEY_FFT / 2 + 1];
	double total = 0, peaks = 0;
	int i;

	memset(out, 0, KEY_FINE * sizeof(*out));
	if (!k->frames)
		return 0;
	/* The spectrum around a bin: the mean of the log, which a peak hardly moves. */
	cum[0] = 0;
	for (i = 1; i < KEY_FFT / 2; i++) {
		amp[i] = i >= key_lo - 2 && i <= key_hi + 2 ?
			sqrtf(k->power[i] / k->frames) : 0;
		cum[i + 1] = cum[i] + log(amp[i] + 1e-9);
	}
	for (i = key_lo; i <= key_hi; i++) {
		int w = (int)(i * (pow(2, KEY_BG_SEMIS / 12.0) - 1) + 0.5);
		int a, b;
		double bg, over, d, y0, y1, y2, at, wgt;
		int f0;

		total += amp[i];
		if (amp[i] < amp[i - 1] || amp[i] <= amp[i + 1])
			continue;
		if (w < 8)
			w = 8;
		a = i - w < key_lo - 2 ? key_lo - 2 : i - w;
		b = i + w > key_hi + 2 ? key_hi + 2 : i + w;
		bg = exp((cum[b + 1] - cum[a]) / (b + 1 - a));
		over = amp[i] - KEY_BG_GAIN * bg;
		if (over <= 0)
			continue;
		/* The top of a parabola through the three log amplitudes. */
		y0 = log(amp[i - 1] + 1e-12);
		y1 = log(amp[i] + 1e-12);
		y2 = log(amp[i + 1] + 1e-12);
		d = y0 - 2 * y1 + y2;
		d = d < 0 ? 0.5 * (y0 - y2) / d : 0;
		at = KEY_FINE * log2((i + d) * KEY_RATE / KEY_FFT / 16.351597831287414);
		at -= KEY_FINE * floor(at / KEY_FINE);
		peaks += amp[i];
		wgt = sqrt(over);
		f0 = (int)at;
		out[f0 % KEY_FINE] += (float)(wgt * (1 - (at - f0)));
		out[(f0 + 1) % KEY_FINE] += (float)(wgt * (at - f0));
	}
	memset(k->power, 0, sizeof(k->power));
	k->frames = 0;
	return total > 0 ? peaks / total : 0;
}

/* in[], each step taking in its neighbours two either side, less its mean. */
static void key_smooth(const float *in, double *out)
{
	double mean = 0;
	int i;

	for (i = 0; i < KEY_FINE; i++) {
		out[i] = in[i] * 3.0 +
			2.0 * (in[(i + 1) % KEY_FINE] + in[(i + KEY_FINE - 1) % KEY_FINE]) +
			in[(i + 2) % KEY_FINE] + in[(i + KEY_FINE - 2) % KEY_FINE];
		mean += out[i];
	}
	mean /= KEY_FINE;
	for (i = 0; i < KEY_FINE; i++)
		out[i] -= mean;
}

/*
 * Has the pitch moved? The steps by which the recent seconds match the older
 * sum best, if that is clearly better than not shifted at all; else 0.
 */
static int key_shifted(const float *recent, const float *old)
{
	static double a[KEY_FINE], b[KEY_FINE];
	double aa = 0, bb = 0, best = -2, zero = 0, c;
	int i, s, at = 0;

	key_smooth(recent, a);
	key_smooth(old, b);
	for (i = 0; i < KEY_FINE; i++) {
		aa += a[i] * a[i];
		bb += b[i] * b[i];
	}
	if (aa <= 0 || bb <= 0)
		return 0;
	for (s = -KEY_SHIFT_MAX; s <= KEY_SHIFT_MAX; s++) {
		c = 0;
		for (i = 0; i < KEY_FINE; i++)
			c += a[i] * b[(i - s + KEY_FINE) % KEY_FINE];
		c /= sqrt(aa * bb);
		if (s == 0)
			zero = c;
		if (c > best) {
			best = c;
			at = s;
		}
	}
	if (abs(at) < 3 || abs(at) == KEY_SHIFT_MAX || best < KEY_SHIFT_CORR || best - zero < KEY_SHIFT_MARGIN)
		return 0;
	return at;
}

struct key_fit {
	int key;                /* 0 to 11 major from C, 12 to 23 minor; -1 none */
	double corr;            /* its fit, -1 to 1 */
	double margin;          /* over the best key that is not next to it on the wheel */
	double cohere;          /* 0 to 1: the peaks agree where the semitones are */
	int notes;              /* notes of the twelve with a real share */
};

/* The Camelot number of a key, 1 to 12. */
static int key_number(int key)
{
	int major = key < 12 ? key : (key - 12 + 3) % 12;

	return (major * 7 + 7) % 12 + 1;
}

/* Would the two mix: the same number, or the same letter one number apart. */
static int key_mixes(int a, int b)
{
	int na = key_number(a), nb = key_number(b), d = (na - nb + 12) % 12;

	if (na == nb)
		return 1;
	return (a < 12) == (b < 12) && (d == 1 || d == 11);
}

static struct key_fit key_estimate(struct key_deck *k, const float *sum)
{
	const double pi = acos(-1.0);
	struct key_fit fit = { -1, 0, 0, 0, 0 };
	double zr = 0, zi = 0, total = 0, raw, chroma[12] = { 0 }, cmean = 0, cmax = 0;
	double corr[24];
	int i, m, t;

	for (i = 0; i < KEY_FINE; i++) {
		double ph = 2 * pi * i / KEY_SEMI;

		zr += sum[i] * cos(ph);
		zi += sum[i] * sin(ph);
		total += sum[i];
	}
	if (total <= 0)
		return fit;
	fit.cohere = sqrt(zr * zr + zi * zi) / total;
	/*
	 * Where on the semitone the notes sit. Half way between two semitones
	 * either name is right: keep the one held, a little past half way,
	 * so that the reading does not flicker there.
	 */
	raw = atan2(zi, zr) / (2 * pi) * KEY_SEMI;
	if (k->tuned) {
		raw += KEY_SEMI * floor((k->grid - raw) / KEY_SEMI + 0.5);
		if (raw > 0.65 * KEY_SEMI)
			raw -= KEY_SEMI;
		if (raw < -0.65 * KEY_SEMI)
			raw += KEY_SEMI;
	}
	k->grid = raw;
	k->tuned = 1;

	for (i = 0; i < KEY_FINE; i++) {
		double p = (i - k->grid) / KEY_SEMI;
		double n = floor(p + 0.5), c = cos(pi * (p - n));

		chroma[((int)n % 12 + 12) % 12] += sum[i] * c * c;
	}
	for (i = 0; i < 12; i++) {
		cmean += chroma[i] / 12;
		if (chroma[i] > cmax)
			cmax = chroma[i];
	}
	for (i = 0; i < 12; i++)
		if (chroma[i] > 0.25 * cmax)
			fit.notes++;
	for (m = 0; m < 2; m++) {
		const double *prof = key_profile[m];
		double pmean = 0;

		for (i = 0; i < 12; i++)
			pmean += prof[i] / 12;
		for (t = 0; t < 12; t++) {
			double xy = 0, xx = 0, yy = 0;

			for (i = 0; i < 12; i++) {
				double x = chroma[(t + i) % 12] - cmean, y = prof[i] - pmean;

				xy += x * y;
				xx += x * x;
				yy += y * y;
			}
			corr[m * 12 + t] = xx > 0 ? xy / sqrt(xx * yy) : 0;
		}
	}
	for (i = 0; i < 24; i++)
		if (fit.key < 0 || corr[i] > fit.corr) {
			fit.key = i;
			fit.corr = corr[i];
		}
	fit.margin = 2;
	for (i = 0; i < 24; i++)
		if (!key_mixes(i, fit.key) && fit.corr - corr[i] < fit.margin)
			fit.margin = fit.corr - corr[i];
	return fit;
}

static void key_line(struct key_deck *k, int number)
{
	if (k->shown < 0)
		printf("%d key - 0.00 0\n", number);
	else
		printf("%d key %d%c %.2f %d\n", number, key_number(k->shown),
		       k->shown < 12 ? 'B' : 'A', k->conf, k->cents);
	k->since_line = 0;
	k->told = 1;
}

/*
 * A second has gone by. quiet: the deck is under the silence level this
 * second; gone: there is no record to speak of (silence for seconds, or a
 * control record), and whatever was heard is forgotten.
 */
static void key_second(struct key_deck *k, int number, int quiet, int gone, int debug)
{
	static float now[KEY_FINE], sum[KEY_FINE];
	struct key_fit fit = { -1, 0, 0, 0, 0 };
	const double fade = pow(0.5, 1.0 / KEY_HALF_LIFE);
	double tonal, total = 0, w = 0, weight = 0;
	int was, i, j, ok, shifted = 0;

	if (!k->told)
		k->shown = -1;
	was = k->shown;
	tonal = key_peaks(k, now);
	if (gone) {
		key_clear(k);
		k->shown = -1;
	} else if (!quiet) {
		float *slot = k->recent[k->recent_pos];

		/* The second leaving the recent ones joins the older sum. */
		for (i = 0; i < KEY_FINE; i++)
			k->old[i] = (float)(k->old[i] * fade + slot[i]);
		k->old_w = k->old_w * fade + k->recent_w[k->recent_pos];

		for (i = 0; i < KEY_FINE; i++)
			total += now[i];
		if (tonal >= KEY_TONAL_MIN && total > 0) {
			/* Loud seconds count for more than quiet ones, up to a point. */
			k->ref *= 0.99f;
			if (total > k->ref)
				k->ref = (float)total;
			w = total / k->ref;
			w = w < 0.05 ? 0 : sqrt(w);
		}
		for (i = 0; i < KEY_FINE; i++)
			slot[i] = total > 0 ? (float)(now[i] * w / total) : 0;
		/*
		 * Music moves: a hum or a held note is the same second after
		 * second, and its overtones alone would pass for a major key.
		 */
		k->moves *= fade;
		if (w > 0) {
			static double sm[KEY_FINE];
			double xy = 0, xx = 0, yy = 0;

			key_smooth(now, sm);
			for (i = 0; i < KEY_FINE; i++) {
				xy += sm[i] * k->last[i];
				xx += sm[i] * sm[i];
				yy += k->last[i] * k->last[i];
			}
			k->same = xx > 0 && yy > 0 ? xy / sqrt(xx * yy) : 0;
			if (k->same < KEY_SAME_MAX)
				k->moves += 1;
			memcpy(k->last, sm, sizeof(sm));
		}
		k->recent_w[k->recent_pos] = (float)w;
		k->recent_pos = (k->recent_pos + 1) % KEY_RECENT;

		memset(sum, 0, sizeof(sum));
		for (j = 0; j < KEY_RECENT; j++) {
			for (i = 0; i < KEY_FINE; i++)
				sum[i] += k->recent[j][i];
			weight += k->recent_w[j];
		}
		/* The pitch fader: move what came before to where the notes are now. */
		if (k->old_w >= KEY_MIN_WEIGHT && weight >= 0.5 * KEY_RECENT) {
			int s = key_shifted(sum, k->old);

			if (s && k->shift_run && abs(s - k->shift) <= 1)
				k->shift_run++;
			else
				k->shift_run = s ? 1 : 0;
			k->shift = s;
			if (k->shift_run >= KEY_SHIFT_RUN) {
				static float moved[KEY_FINE];
				int n;

				for (i = 0; i < KEY_FINE; i++)
					moved[(i + s + KEY_FINE) % KEY_FINE] = k->old[i];
				memcpy(k->old, moved, sizeof(moved));
				/* The key shown moves with it, by whole semitones. */
				k->grid += s;
				n = (int)floor(k->grid / KEY_SEMI + 0.5);
				k->grid -= KEY_SEMI * n;
				if (k->shown >= 0)
					k->shown = k->shown / 12 * 12 + ((k->shown + n) % 12 + 12) % 12;
				if (k->cand >= 0)
					k->cand = k->cand / 12 * 12 + ((k->cand + n) % 12 + 12) % 12;
				k->shift_run = 0;
				shifted = s;
			}
		} else {
			k->shift_run = 0;
		}
		for (i = 0; i < KEY_FINE; i++)
			sum[i] += k->old[i];
		weight += k->old_w;
		if (weight > 0)
			fit = key_estimate(k, sum);
	} else {
		weight = k->old_w;
		for (j = 0; j < KEY_RECENT; j++)
			weight += k->recent_w[j];
	}

	if (!gone && !quiet) {
		ok = fit.key >= 0 && weight >= KEY_MIN_WEIGHT && fit.cohere >= KEY_COHERE_MIN &&
			fit.notes >= 3 && fit.corr >= KEY_CORR_SHOW && k->moves >= KEY_MIN_MOVES;
		if (ok && fit.key == k->cand) {
			k->cand_run++;
		} else {
			k->cand = ok ? fit.key : -1;
			k->cand_run = ok ? 1 : 0;
		}
		if (fit.key == k->shown && fit.key >= 0 && fit.corr >= KEY_CORR_KEEP &&
		    fit.cohere >= KEY_COHERE_MIN) {
			k->weak_run = 0;
		} else if (k->cand >= 0 && k->cand_run >= (k->shown < 0 ? KEY_SHOW_RUN : KEY_SWITCH_RUN)) {
			k->shown = k->cand;
			k->weak_run = 0;
		} else if (k->shown >= 0 && ++k->weak_run >= KEY_HIDE_RUN) {
			k->shown = -1;
		}
		if (k->shown >= 0 && fit.key == k->shown) {
			double c = (fit.corr - KEY_CORR_KEEP) / (0.97 - KEY_CORR_KEEP);

			k->conf = c < 0 ? 0 : c > 1 ? 1 : c;
		} else if (k->shown >= 0) {
			k->conf *= 0.9;
		}
		k->cents = (int)floor(k->grid * (1200.0 / KEY_FINE) + 0.5);
	}
	if (debug) {
		printf("%d keydbg %d corr=%.3f margin=%.3f cohere=%.3f notes=%d tonal=%.3f weight=%.1f grid=%.1f shift=%d/%d same=%.3f moves=%.1f\n",
		       number, fit.key, fit.corr, fit.margin, fit.cohere, fit.notes, tonal,
		       weight, k->grid, shifted ? shifted : k->shift, shifted ? 9 : k->shift_run, k->same, k->moves);
	}
	if (k->shown != was || !k->told || ++k->since_line >= KEY_REPEAT)
		key_line(k, number);
}
