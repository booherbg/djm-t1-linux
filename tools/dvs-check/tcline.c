/* Timeline of Mixxx's xwax decoder over a DJM-T1 capture: 6 channels S24_3LE at
   48 kHz, raw as dvs-capture.sh records it or a WAV as tests/pi/dvs-golden
   records it. See README.md.
   usage: tcline [-m] file pair(0|1|2) [serato_2a|serato_2b|...]  -> every 0.5 s:
   time, level, pitch, position (ms or -1), valid share of the half-second.
   With -m, for programs (tests/dvs/dvs_analyze.py): a "#" header line, then one
   line per 10 ms block, "time dB pitch position", position -1 where unknown.
   SPDX-License-Identifier: GPL-3.0-only (it links xwax, GPL v3; the rest of
   this repository is MIT) */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "timecoder.h"

static unsigned long le16(const unsigned char *p) { return p[0] | p[1] << 8; }
static unsigned long le32(const unsigned char *p) { return le16(p) | le16(p + 2) << 16; }

/* Where the samples start: 0 for a raw file; the data chunk of a WAV, which
   must hold 6 channels of 24-bit samples at 48 kHz (-1 if not). */
static long wav_data(const unsigned char *b, long n, long *len)
{
    int fmt_ok = 0;
    *len = n;
    if (n < 12 || memcmp(b, "RIFF", 4) || memcmp(b + 8, "WAVE", 4))
        return 0;
    for (long o = 12; o + 8 <= n;) {
        unsigned long sz = le32(b + o + 4);
        if (!memcmp(b + o, "fmt ", 4) && o + 24 <= n)
            fmt_ok = le16(b + o + 10) == 6 && le32(b + o + 12) == 48000 &&
                     le16(b + o + 20) == 18 && le16(b + o + 22) == 24;
        if (!memcmp(b + o, "data", 4)) {
            *len = n - o - 8;           /* a header never finished counts as "to the end" */
            if (sz && sz < (unsigned long)*len)
                *len = (long)sz;
            return fmt_ok ? o + 8 : -1;
        }
        o += 8 + (long)sz + (long)(sz & 1);
    }
    return -1;
}

int main(int argc, char **argv) {
    int machine = argc > 1 && !strcmp(argv[1], "-m");
    if (machine) { argv++; argc--; }
    if (argc < 3) {
        fprintf(stderr, "usage: tcline [-m] capture.raw|capture.wav pair(0|1|2) [serato_2a|serato_2b|...]\n");
        return 2;
    }
    int pair = atoi(argv[2]); const char *def = argc > 3 ? argv[3] : "serato_2a";
    if (pair < 0 || pair > 2) { fprintf(stderr, "pair must be 0 (USB 1/2), 1 (USB 3/4) or 2 (USB 5/6)\n"); return 2; }
    FILE *fp = fopen(argv[1], "rb"); if (!fp) { perror(argv[1]); return 1; }
    fseek(fp, 0, SEEK_END); long n = ftell(fp); fseek(fp, 0, SEEK_SET);
    unsigned char *b = malloc(n > 0 ? n : 1);
    if (!b || n < 0 || fread(b, 1, n, fp) != (size_t)n) { perror(argv[1]); return 1; }
    fclose(fp);
    long len, off = wav_data(b, n, &len);
    if (off < 0) { fprintf(stderr, "%s: not a 6-channel 24-bit 48 kHz WAV\n", argv[1]); return 1; }
    size_t frames = len / 18; short *s = malloc(frames * 4 + 4);
    if (!s) { perror("malloc"); return 1; }
    for (size_t i = 0; i < frames; i++) for (int c = 0; c < 2; c++) {
        unsigned char *p = b + off + i * 18 + 3 * (pair * 2 + c);
        int v = p[0] | p[1] << 8 | p[2] << 16; if (v & 0x800000) v -= 0x1000000;
        s[i * 2 + c] = (short)(v >> 8);
    }
    struct timecode_def *d = timecoder_find_definition(def, "/tmp");
    if (!d) { fprintf(stderr, "unknown timecode %s (try serato_2a, serato_2b, traktor_a, ...)\n", def); return 2; }
    struct timecoder tc;
    timecoder_init(&tc, d, 1.0, 48000, false, false);
    const int blk = 480; int per = 50, k = 0, valid = 0; double e = 0; int lastpos = -1;
    if (machine)
        printf("# tcline pair %d timecode %s resolution %d block 480 rate 48000\n", pair, def, d->resolution);
    for (size_t i = 0; i + blk <= frames; i += blk) {
        timecoder_submit(&tc, s + i * 2, blk);
        double eb = 0;
        for (int j = 0; j < blk * 2; j++) eb += (double)s[i*2+j] * s[i*2+j];
        e += eb;
        int pos = timecoder_get_position(&tc, NULL);
        if (machine) {
            printf("%.2f %.1f %.5f %d\n", (i + blk) / 48000.0,
                   10 * log10(eb / (blk * 2) / (32768.0 * 32768.0) + 1e-12), timecoder_get_pitch(&tc), pos);
            continue;
        }
        if (pos != -1) { valid++; lastpos = pos; }
        if (++k == per) {
            double db = 10 * log10(e / (per * blk * 2) / (32768.0 * 32768.0) + 1e-12);
            printf("%5.1fs  %6.1f dB  pitch %+6.3f  pos %7d  valid %2d/%d\n",
                   (i + blk) / 48000.0, db, timecoder_get_pitch(&tc), lastpos, valid, per);
            k = 0; valid = 0; e = 0; lastpos = -1;
        }
    }
    return 0;
}
