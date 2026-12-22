// SPDX-License-Identifier: (GPL-2.0 OR MIT)
//
// djmt1_audio - kernel ALSA driver for the Pioneer DJM-T1's built-in soundcard.
//
// The DJM-T1's audio interface (iface 0) is vendor-specific isochronous, not
// USB-Audio-Class, so the generic snd-usb-audio driver does not bind it. This is
// a standalone ALSA card that streams it directly. The wire format was
// reverse-engineered by the userspace tools in ../audio/ and is fixed:
//   iface 0, alt 1; EP 0x01 OUT / 0x82 IN; isochronous; 864-byte OUT packets,
//   IN packets up to 1024 bytes (normally 864);
//   48 kHz, 24-bit, 6 channels; 18 bytes/frame (S24_3LE interleaved).
// Because the device's frame layout is exactly ALSA's S24_3LE 6-channel
// interleaved, the URB payload is copied to/from the PCM ring with no conversion.
//
// STATUS: loaded on a Pi 5 (6.18, aarch64) against real hardware: capture,
// playback and full duplex stream clean at 48 kHz (60 s soak, no xHCI errors).
// Playback verified by ear: USB out 1/2 -> CH1 L/R, 3/4 -> CH2, 5/6 -> master
// L/R (bypassing the channel faders), no clicks. Hot-unplug mid-duplex is clean
// (-ENODEV to userspace, rebinds on replug, rmmod after). The card is
// hw:DJMT1Audio. Capture of a Serato Control CD on CH1 arrives on USB in 1/2 as
// a clean 1 kHz quadrature pair (90.0 deg, no dropouts over 10 s).
// The userspace PipeWire driver in ../audio/ remains the proven path; this is
// the upstream-track kernel tier.
//
// Stream health counters are in /proc/asound/DJMT1Audio/stats.
//
// With monitor=1 the card has a second, capture-only PCM (device 1) that gets
// a copy of whatever the main capture stream receives, for a program that
// wants to listen while another holds device 0. See djmt1_monitor_urb().
//
// Build (out-of-tree): make -C kernel   (needs the running kernel's build tree)

#include <linux/atomic.h>
#include <linux/delay.h>
#include <linux/init.h>
#include <linux/ktime.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/slab.h>
#include <linux/string.h>
#include <linux/timekeeping.h>
#include <linux/usb.h>
#include <linux/spinlock.h>
#include <linux/workqueue.h>
#include <sound/core.h>
#include <sound/info.h>
#include <sound/initval.h>
#include <sound/pcm.h>

#define DRV "djmt1_audio"
#define VID 0x08e4
#define PID 0x015e
#define IFACE 0
#define ALT 1
#define EP_OUT 0x01
#define EP_IN  0x82
#define PKT_OUT_BYTES 864                       /* 48 frames (47 to 49 with implicit_fb) */
#define PKT_IN_BYTES 1024                       /* wMaxPacketSize: IN packets vary, >864 seen */
#define PKT_STRIDE 1024                         /* buffer bytes per packet, both directions */
#define FRAME_BYTES 18                          /* 6 ch * 3 bytes */
#define FRAMES_PER_PKT (PKT_OUT_BYTES / FRAME_BYTES) /* 48 */
#define RATE 48000
#define CHANNELS 6
#define MAX_NPKT 64                             /* iso packets (1 ms each) per URB */
#define MAX_NURB 16                             /* URBs in flight per direction */
#define ZERO_ONSET_PKTS 50U                     /* all-zero capture ms that make a dropout */
#define NR_ONSETS 8                             /* dropout onsets kept for the stats file */
#define RESTART_TRIES 3                         /* restarts in a row with no audio between */
#define MAX_RESTART_GAP_MS 5000U
#define FB_CREDIT_MAX 96                        /* implicit_fb: frames owed either way, at most */
#define DJMT1_SET_CUR 0x01                      /* UAC1 SET_CUR */
#define DJMT1_SAMPLING_FREQ_CONTROL 0x0100      /* UAC1 endpoint control, in wValue */

/*
 * Latency knobs. Each URB carries npkt 1-ms packets, and nurb of them are kept
 * queued per direction, so playback leaves the PCM ring (npkt * nurb) ms before
 * it reaches the wire, and the hw pointer moves in npkt-ms steps. Read once at
 * probe: change them with modprobe options and reload the module.
 */
static unsigned int npkt = 8;
module_param(npkt, uint, 0444);
MODULE_PARM_DESC(npkt, "Iso packets (1 ms each) per URB, 1-64 (default 8)");

static unsigned int nurb = 4;
module_param(nurb, uint, 0444);
MODULE_PARM_DESC(nurb, "URBs in flight per direction, 2-16 (default 4)");

/*
 * Recovery from the mixer sending all-zero capture: after zero_restart_ms of
 * it, kill both directions' URBs, leave the endpoints idle restart_gap_ms,
 * and queue them again. ALSA sees no xrun: both pointers stand still for the
 * gap. Off by default. Gives up after RESTART_TRIES restarts in a row that
 * bring no audio back, until audio returns or the stream is started again.
 */
static unsigned int zero_restart_ms;
module_param(zero_restart_ms, uint, 0644);
MODULE_PARM_DESC(zero_restart_ms,
		 "Restart both streams after this many ms of all-zero capture (0 = off, default)");

static unsigned int restart_gap_ms = 1500;
module_param(restart_gap_ms, uint, 0644);
MODULE_PARM_DESC(restart_gap_ms,
		 "Idle time between stopping and restarting the streams, ms (max 5000, default 1500)");

/*
 * Experiments, off by default. implicit_fb: size each playback packet by the
 * capture packets, as snd-usb-audio does for Pioneer's DJM mixers, so that
 * playback runs at the mixer's clock instead of at exactly 48 frames per USB
 * frame. Read at each playback start. set_rate: send the 48 kHz SET_CUR that
 * snd-usb-audio and Windows send, at each prepare with both directions idle.
 */
static bool implicit_fb;
module_param(implicit_fb, bool, 0644);
MODULE_PARM_DESC(implicit_fb,
		 "Size playback packets by the capture packets (experimental, default off)");

static bool set_rate;
module_param(set_rate, bool, 0644);
MODULE_PARM_DESC(set_rate,
		 "Send SET_CUR 48 kHz to the capture endpoint at prepare (experimental, default off)");

/*
 * A second PCM for listening in: hw:DJMT1Audio,1, capture only, fed a copy of
 * every capture packet the main stream (device 0) takes. Read at probe. Off,
 * the card has its one PCM and nothing else changes.
 */
static bool monitor;
module_param(monitor, bool, 0444);
MODULE_PARM_DESC(monitor,
		 "Add a capture-only PCM (device 1) that copies the main capture stream (default off)");

struct djmt1;

/* The moment a capture dropout began, for the stats file. */
struct djmt1_onset {
	struct timespec64 when;          /* CLOCK_REALTIME */
	unsigned int stream_ms;          /* since the capture stream started */
	int frames_extra;                /* capture frames beyond 48 per packet so far */
	unsigned int out_pkts;           /* playback packets sent since its start */
	unsigned int out_errs;           /* playback packet errors since its start */
};

/*
 * Stream health, for /proc/asound/<card>/stats. The stream's own completion
 * handler and trigger write it, the proc file reads it unlocked, so a reading
 * can mix neighbouring completions. Only the onset records are kept under
 * chip->lock. "Session" fields restart at every TRIGGER_START.
 */
struct djmt1_stats {
	unsigned int starts;             /* TRIGGER_STARTs */
	unsigned int xruns;              /* stops the ALSA core made on an xrun */
	unsigned int pkts;               /* packets completed without error */
	unsigned int pkt_errs;           /* packets with an iso error status */
	unsigned int urb_errs;           /* URBs completed with an error status */
	unsigned int resubmit_errs;      /* usb_submit_urb() failures on completion */
	int last_resubmit_err;
	unsigned int queue_empty;        /* completions that found no other URB queued */
	unsigned int zero_pkts;          /* packets whose audio was all zero */
	unsigned int sess_pkts;          /* session: packets completed */
	unsigned int sess_errs;          /* session: packet errors */
	unsigned int min_in_flight;      /* session: fewest other URBs queued at a completion */
	unsigned int max_gap_us;         /* session: longest time between completions */
	/* capture only */
	unsigned int short_pkts;         /* shorter than 864 bytes */
	unsigned int long_pkts;          /* longer than 864 bytes */
	unsigned int odd_pkts;           /* not a whole number of frames */
	int frames_extra;                /* session: sum of (frames - 48) per packet */
	unsigned int zero_run;           /* current run of all-zero packets */
	unsigned int zero_run_max;
	unsigned int zero_onsets;        /* runs that reached ZERO_ONSET_PKTS */
	struct djmt1_onset onset[NR_ONSETS]; /* the latest onsets */
};

struct djmt1_stream {
	struct djmt1 *chip;
	struct snd_pcm_substream *substream;
	struct urb *urb[MAX_NURB];
	unsigned int nurb;       /* URBs allocated */
	unsigned int npkt;       /* iso packets per URB */
	unsigned int interval;   /* urb->interval, from the endpoint descriptor */
	unsigned int hwptr;      /* frame offset into the ALSA ring */
	unsigned int period_pos; /* frames since last period elapse */
	atomic_t running;
	atomic_t in_flight;      /* URBs submitted and not yet completed */
	ktime_t start;           /* last TRIGGER_START */
	ktime_t last_cb;         /* last completion of this session, 0 before one */
	int start_frame;         /* the HCD's start frame for the first URB */
	bool ifb;                /* playback: implicit_fb, latched at start */
	struct djmt1_stats st;
};

/*
 * The monitor PCM's stream. It owns no URBs: the main capture stream's
 * completion handler copies into its ring. running, hwptr and period_pos are
 * only touched under the monitor substream's own stream lock, which the ALSA
 * core already holds around trigger and pointer.
 */
struct djmt1_monitor {
	struct snd_pcm_substream *substream; /* NULL unless monitor=1; set at probe */
	bool running;            /* between TRIGGER_START and TRIGGER_STOP */
	unsigned int hwptr;      /* frame offset into the ALSA ring */
	unsigned int period_pos; /* frames since last period elapse */
	unsigned int starts;     /* TRIGGER_STARTs */
	unsigned int xruns;      /* stops the ALSA core made on an xrun */
	unsigned int pkts;       /* packets copied */
};

struct djmt1 {
	struct usb_device *udev;
	struct usb_interface *intf;
	struct snd_card *card;
	struct snd_pcm *pcm;
	struct djmt1_monitor monitor;
	struct djmt1_stream capture; /* device -> host, EP_IN  */
	struct djmt1_stream playback;/* host -> device, EP_OUT */
	spinlock_t lock;
	struct mutex mutex;          /* URB kill/free against unplug */
	bool shutdown;               /* unplugged: the URBs are gone */
	struct work_struct restart_work;
	bool restart_pending;        /* restart_work queued and not yet done */
	unsigned int restart_streak; /* restarts since capture last had audio */
	unsigned int restarts;       /* restarts done */
	atomic_t fb_credit;          /* implicit_fb: frames playback owes the mixer */
};

static const struct snd_pcm_hardware djmt1_hw = {
	.info = SNDRV_PCM_INFO_MMAP | SNDRV_PCM_INFO_INTERLEAVED |
		SNDRV_PCM_INFO_BLOCK_TRANSFER | SNDRV_PCM_INFO_MMAP_VALID |
		SNDRV_PCM_INFO_BATCH,
	.formats = SNDRV_PCM_FMTBIT_S24_3LE,
	.rates = SNDRV_PCM_RATE_48000,
	.rate_min = RATE, .rate_max = RATE,
	.channels_min = CHANNELS, .channels_max = CHANNELS,
	.buffer_bytes_max = 256 * 1024,
	.period_bytes_min = FRAME_BYTES * FRAMES_PER_PKT,
	.period_bytes_max = 64 * 1024,
	.periods_min = 2, .periods_max = 1024,
};

/*
 * Advance the hw pointer by nframes, copying to/from the ALSA ring; elapse a
 * period when we cross a period boundary. Caller holds no lock; runtime is safe
 * inside the URB completion. Returns via snd_pcm_period_elapsed when due.
 */
static void djmt1_transfer(struct djmt1_stream *s, unsigned char *pkt,
			   unsigned int nframes, bool capture)
{
	struct snd_pcm_substream *ss = s->substream;
	struct snd_pcm_runtime *rt = ss->runtime;
	unsigned int buf_frames = rt->buffer_size;
	unsigned int i, off;

	for (i = 0; i < nframes; i++) {
		off = (s->hwptr + i) % buf_frames;
		if (capture)
			memcpy(rt->dma_area + off * FRAME_BYTES,
			       pkt + i * FRAME_BYTES, FRAME_BYTES);
		else
			memcpy(pkt + i * FRAME_BYTES,
			       rt->dma_area + off * FRAME_BYTES, FRAME_BYTES);
	}
	/*
	 * The pointer callback reads hwptr on other CPUs (any PCM ioctl can
	 * call it): order the frames copied above before the pointer that
	 * hands them to the application (capture), or that lets it overwrite
	 * them (playback).
	 */
	smp_store_release(&s->hwptr, (s->hwptr + nframes) % buf_frames);
	s->period_pos += nframes;
	if (s->period_pos >= rt->period_size) {
		s->period_pos %= rt->period_size;
		snd_pcm_period_elapsed(ss);
	}
}

static bool djmt1_urb_unlinked(struct urb *urb)
{
	switch (urb->status) {
	case -ENOENT:
	case -ECONNRESET:
	case -ESHUTDOWN:
	case -ENODEV:
		return true;
	default:
		return false;
	}
}

/* Bookkeeping for both directions, first thing in every completion. */
static void djmt1_note_completion(struct djmt1_stream *s, struct urb *urb)
{
	int left = atomic_dec_return(&s->in_flight);
	ktime_t now;
	s64 gap;

	if (djmt1_urb_unlinked(urb) || !atomic_read(&s->running))
		return;
	if (urb->status)
		s->st.urb_errs++;
	if (left <= 0) {
		/* Nothing else queued: the endpoint may idle before we resubmit. */
		s->st.queue_empty++;
		left = 0;
	}
	if ((unsigned int)left < s->st.min_in_flight)
		s->st.min_in_flight = left;
	now = ktime_get();
	if (s->last_cb) {
		gap = ktime_us_delta(now, s->last_cb);
		if (gap > s->st.max_gap_us)
			s->st.max_gap_us = min_t(s64, gap, UINT_MAX);
	}
	s->last_cb = now;
}

static void djmt1_note_pkt_err(struct djmt1_stream *s)
{
	s->st.pkt_errs++;
	s->st.sess_errs++;
}

static void djmt1_resubmit(struct djmt1_stream *s, struct urb *urb)
{
	int err;

	atomic_inc(&s->in_flight);
	err = usb_submit_urb(urb, GFP_ATOMIC);
	if (!err)
		return;
	atomic_dec(&s->in_flight);
	s->st.resubmit_errs++;
	s->st.last_resubmit_err = err;
	/* Being killed (prepare, hw_free) or unplugged: nothing to report. */
	if (err == -EPERM || err == -ENODEV || err == -ESHUTDOWN)
		return;
	/*
	 * The URB is lost, and each loss shortens the queue until the stream
	 * stops moving while ALSA still thinks it runs. Report an xrun, so
	 * the application restarts the stream through prepare.
	 */
	dev_err_ratelimited(&s->chip->intf->dev,
			    "%s URB resubmit failed (%d), stopping the stream\n",
			    s == &s->chip->capture ? "capture" : "playback", err);
	snd_pcm_stop_xrun(s->substream);
}

/* A capture run of ZERO_ONSET_PKTS all-zero packets: record when, and say so. */
static void djmt1_zero_onset(struct djmt1_stream *s)
{
	struct djmt1 *chip = s->chip;
	struct djmt1_stats *st = &s->st;
	struct djmt1_onset o;
	unsigned long flags;

	ktime_get_real_ts64(&o.when);
	o.stream_ms = ktime_ms_delta(ktime_get(), s->start);
	o.frames_extra = st->frames_extra;
	o.out_pkts = READ_ONCE(chip->playback.st.sess_pkts);
	o.out_errs = READ_ONCE(chip->playback.st.sess_errs);

	spin_lock_irqsave(&chip->lock, flags);
	st->onset[st->zero_onsets % NR_ONSETS] = o;
	st->zero_onsets++;
	spin_unlock_irqrestore(&chip->lock, flags);

	dev_info_ratelimited(&chip->intf->dev,
			     "capture all-zero for %u ms, %u ms after start (frames_extra %d, playback %u packets, %u errors)\n",
			     ZERO_ONSET_PKTS, o.stream_ms, o.frames_extra,
			     o.out_pkts, o.out_errs);
}

/* Queue the restart work once a zero run is long enough, if enabled. */
static void djmt1_maybe_restart(struct djmt1_stream *s)
{
	struct djmt1 *chip = s->chip;
	unsigned int ms = READ_ONCE(zero_restart_ms);

	if (!ms)
		return;
	ms = max(ms, ZERO_ONSET_PKTS);	/* so each restart has its onset record */
	if (s->st.zero_run < ms || READ_ONCE(chip->restart_pending) ||
	    READ_ONCE(chip->restart_streak) >= RESTART_TRIES ||
	    READ_ONCE(chip->shutdown))
		return;
	WRITE_ONCE(chip->restart_pending, true);
	/* The work sleeps restart_gap_ms: keep it off the system_wq. */
	queue_work(system_long_wq, &chip->restart_work);
}

/*
 * implicit_fb: a capture packet of 48 + d frames makes playback owe d frames,
 * paid one per packet (49 or 47 frames instead of 48), so that over time the
 * mixer gets as many frames as it sends. Only while playback runs with it on.
 * Empty capture packets (none seen in steady streaming) are left out, so a
 * slow start cannot leave playback owing the mixer a run of short packets.
 */
static void djmt1_fb_give(struct djmt1 *chip, unsigned int frames)
{
	int d = (int)frames - FRAMES_PER_PKT;
	int c;

	if (!d || !READ_ONCE(chip->playback.ifb) ||
	    !atomic_read(&chip->playback.running))
		return;
	c = atomic_add_return(d, &chip->fb_credit);
	if (c > FB_CREDIT_MAX || c < -FB_CREDIT_MAX)
		atomic_set(&chip->fb_credit,
			   clamp(c, -FB_CREDIT_MAX, FB_CREDIT_MAX));
}

static int djmt1_fb_take(struct djmt1 *chip)
{
	int c = atomic_read(&chip->fb_credit);
	int adj;

	do {
		adj = clamp(c, -1, 1);
		if (!adj)
			return 0;
	} while (!atomic_try_cmpxchg(&chip->fb_credit, &c, c - adj));
	return adj;
}

/*
 * Per-packet capture health: the packet size (and with it the mixer's clock
 * against the USB frame clock: frames_extra is how many frames it has sent
 * beyond 48 per millisecond), and runs of all-zero audio. The mixer's analog
 * inputs never read exactly zero on all six channels, so a long run of zero
 * packets means the mixer stopped sending audio.
 */
static void djmt1_check_in_pkt(struct djmt1_stream *s, const u8 *pkt,
			       unsigned int len)
{
	struct djmt1_stats *st = &s->st;

	st->pkts++;
	st->sess_pkts++;
	if (len < FRAMES_PER_PKT * FRAME_BYTES)
		st->short_pkts++;
	else if (len > FRAMES_PER_PKT * FRAME_BYTES)
		st->long_pkts++;
	if (len % FRAME_BYTES)
		st->odd_pkts++;
	st->frames_extra += (int)(len / FRAME_BYTES) - FRAMES_PER_PKT;
	if (len < FRAME_BYTES)
		return;		/* no audio: neither ends nor extends a run */

	if (memchr_inv(pkt, 0, len)) {
		if (st->zero_run >= ZERO_ONSET_PKTS)
			dev_info_ratelimited(&s->chip->intf->dev,
					     "capture audio back after %u ms of zeros\n",
					     st->zero_run);
		st->zero_run = 0;
		WRITE_ONCE(s->chip->restart_streak, 0);
		return;
	}
	st->zero_pkts++;
	if (++st->zero_run > st->zero_run_max)
		st->zero_run_max = st->zero_run;
	if (st->zero_run == ZERO_ONSET_PKTS)
		djmt1_zero_onset(s);
	djmt1_maybe_restart(s);
}

/*
 * Copy a completed capture URB's packets to the monitor PCM, if it is there
 * and running. The main stream has had them already and is not touched.
 *
 * Everything happens under the monitor substream's stream lock. The ALSA core
 * calls the monitor's trigger with that lock held, so "running" cannot change
 * while we copy, and it stops a stream (TRIGGER_STOP) before any hw_params,
 * hw_free, close or disconnect takes its buffer or runtime away. Once STOP has
 * returned, no completion gets past the test below, and one that was in here
 * has finished, because STOP waited for the lock. The lock is a spinlock held
 * for short stretches by the monitor's reader, so the wait here is bounded
 * whatever that reader does; a reader that falls behind gets an xrun from
 * snd_pcm_period_elapsed_under_stream_lock(), which stops the monitor alone.
 *
 * The substream itself, like the chip, lives until the card is freed, and
 * disconnect kills the URBs before that.
 */
static void djmt1_monitor_urb(struct djmt1 *chip, struct urb *urb)
{
	struct djmt1_monitor *m = &chip->monitor;
	struct snd_pcm_substream *ss = m->substream;
	unsigned long flags;
	int i;

	/* Unlocked look, to stay out of the way when nobody listens. */
	if (!ss || !READ_ONCE(m->running))
		return;
	snd_pcm_stream_lock_irqsave(ss, flags);
	for (i = 0; i < urb->number_of_packets && m->running; i++) {
		struct snd_pcm_runtime *rt = ss->runtime;
		unsigned char *pkt = urb->transfer_buffer + urb->iso_frame_desc[i].offset;
		unsigned int n = urb->iso_frame_desc[i].actual_length / FRAME_BYTES;
		unsigned int buf_frames = rt->buffer_size;
		unsigned int first;

		if (urb->iso_frame_desc[i].status || !n)
			continue;
		/* A packet (56 frames at most) is shorter than any buffer. */
		first = min(n, buf_frames - m->hwptr);
		memcpy(rt->dma_area + m->hwptr * FRAME_BYTES, pkt,
		       first * FRAME_BYTES);
		memcpy(rt->dma_area, pkt + first * FRAME_BYTES,
		       (n - first) * FRAME_BYTES);
		m->hwptr = (m->hwptr + n) % buf_frames;
		m->pkts++;
		m->period_pos += n;
		if (m->period_pos >= rt->period_size) {
			m->period_pos %= rt->period_size;
			/* May stop the monitor on an xrun: the loop then ends. */
			snd_pcm_period_elapsed_under_stream_lock(ss);
		}
	}
	snd_pcm_stream_unlock_irqrestore(ss, flags);
}

static void djmt1_in_complete(struct urb *urb)
{
	struct djmt1_stream *s = urb->context;
	int i;

	djmt1_note_completion(s, urb);
	if (djmt1_urb_unlinked(urb))
		return;
	if (!atomic_read(&s->running) || urb->status)
		goto resubmit;
	for (i = 0; i < urb->number_of_packets; i++) {
		unsigned char *pkt = urb->transfer_buffer + urb->iso_frame_desc[i].offset;
		unsigned int len = urb->iso_frame_desc[i].actual_length;

		if (urb->iso_frame_desc[i].status) {
			djmt1_note_pkt_err(s);
			continue;
		}
		djmt1_check_in_pkt(s, pkt, len);
		if (len < FRAME_BYTES)
			continue;
		djmt1_fb_give(s->chip, len / FRAME_BYTES);
		djmt1_transfer(s, pkt, len / FRAME_BYTES, true);
	}
	djmt1_monitor_urb(s->chip, urb);
resubmit:
	if (atomic_read(&s->running)) {
		for (i = 0; i < urb->number_of_packets; i++) {
			urb->iso_frame_desc[i].offset = i * PKT_STRIDE;
			urb->iso_frame_desc[i].length = PKT_IN_BYTES;
		}
		djmt1_resubmit(s, urb);
	}
}

static void djmt1_out_complete(struct urb *urb)
{
	struct djmt1_stream *s = urb->context;
	int i;

	djmt1_note_completion(s, urb);
	if (djmt1_urb_unlinked(urb) || !atomic_read(&s->running))
		return;
	for (i = 0; i < urb->number_of_packets; i++) {
		unsigned char *pkt = urb->transfer_buffer + i * PKT_STRIDE;
		int adj = s->ifb ? djmt1_fb_take(s->chip) : 0;
		unsigned int n = FRAMES_PER_PKT + adj;

		if (urb->iso_frame_desc[i].status) {
			djmt1_note_pkt_err(s);
		} else {
			s->st.pkts++;
			s->st.sess_pkts++;
		}
		s->st.frames_extra += adj;
		urb->iso_frame_desc[i].offset = i * PKT_STRIDE;
		urb->iso_frame_desc[i].length = n * FRAME_BYTES;
		djmt1_transfer(s, pkt, n, false);
		if (!memchr_inv(pkt, 0, n * FRAME_BYTES))
			s->st.zero_pkts++;
	}
	/* An xrun inside djmt1_transfer() may have stopped the stream. */
	if (atomic_read(&s->running))
		djmt1_resubmit(s, urb);
}

static int djmt1_alloc_urbs(struct djmt1 *chip, struct djmt1_stream *s,
			    unsigned int ep, usb_complete_t complete)
{
	unsigned int pkt = (ep & USB_DIR_IN) ? PKT_IN_BYTES : PKT_OUT_BYTES;
	unsigned int u, p;

	/*
	 * Each packet gets PKT_STRIDE bytes of buffer, so that a playback packet
	 * can grow past 48 frames (implicit_fb) up to wMaxPacketSize.
	 */
	for (u = 0; u < s->nurb; u++) {
		struct urb *urb = usb_alloc_urb(s->npkt, GFP_KERNEL);

		if (!urb)
			return -ENOMEM;
		s->urb[u] = urb;
		urb->dev = chip->udev;
		urb->pipe = (ep & USB_DIR_IN) ?
			usb_rcvisocpipe(chip->udev, ep & 0x0f) :
			usb_sndisocpipe(chip->udev, ep & 0x0f);
		urb->interval = s->interval;
		urb->transfer_flags = URB_ISO_ASAP;
		urb->number_of_packets = s->npkt;
		urb->transfer_buffer_length = PKT_STRIDE * s->npkt;
		urb->context = s;
		urb->complete = complete;
		urb->transfer_buffer = kzalloc(PKT_STRIDE * s->npkt, GFP_KERNEL);
		if (!urb->transfer_buffer)
			return -ENOMEM;
		for (p = 0; p < s->npkt; p++) {
			urb->iso_frame_desc[p].offset = p * PKT_STRIDE;
			urb->iso_frame_desc[p].length = pkt;
		}
	}
	return 0;
}

static void djmt1_free_urbs(struct djmt1_stream *s)
{
	unsigned int u;

	for (u = 0; u < MAX_NURB; u++) {
		if (s->urb[u]) {
			usb_kill_urb(s->urb[u]);
			kfree(s->urb[u]->transfer_buffer);
			usb_free_urb(s->urb[u]);
			s->urb[u] = NULL;
		}
	}
}

static void djmt1_kill_queued(struct djmt1_stream *s)
{
	unsigned int u;

	for (u = 0; u < s->nurb; u++)
		usb_kill_urb(s->urb[u]);
}

/*
 * TRIGGER_STOP runs in atomic context and cannot wait for URBs, so it only
 * clears the running flag; the URBs are reaped here, from prepare and hw_free.
 */
static void djmt1_kill_urbs(struct djmt1_stream *s)
{
	atomic_set(&s->running, 0);
	djmt1_kill_queued(s);
}

/* Idle URB back to its first-submission state: nominal sizes, silent playback. */
static void djmt1_reset_urb(struct djmt1_stream *s, struct urb *urb)
{
	bool capture = s == &s->chip->capture;
	unsigned int p;

	if (!capture)
		memset(urb->transfer_buffer, 0, PKT_STRIDE * s->npkt);
	for (p = 0; p < s->npkt; p++) {
		urb->iso_frame_desc[p].offset = p * PKT_STRIDE;
		urb->iso_frame_desc[p].length = capture ? PKT_IN_BYTES : PKT_OUT_BYTES;
	}
}

/* Queue a running stream's URBs again, after the restart work killed them. */
static void djmt1_requeue(struct djmt1_stream *s)
{
	bool capture = s == &s->chip->capture;
	unsigned int u;
	int err;

	s->last_cb = 0;
	for (u = 0; u < s->nurb; u++) {
		struct urb *urb = s->urb[u];

		djmt1_reset_urb(s, urb);
		atomic_inc(&s->in_flight);
		err = usb_submit_urb(urb, GFP_KERNEL);
		if (err) {
			atomic_dec(&s->in_flight);
			dev_err(&s->chip->intf->dev,
				"restart: %s URB submit failed (%d)\n",
				capture ? "capture" : "playback", err);
			snd_pcm_stop_xrun(s->substream);
			return;
		}
	}
	s->start_frame = s->urb[0]->start_frame;
}

/*
 * Stop both directions together, as closing and reopening the PCM does
 * (which is what has cleared an all-zero capture so far), and start them
 * again after restart_gap_ms. The PCMs stay RUNNING throughout, so the
 * application sees a stall, not an xrun. Holding the mutex keeps prepare,
 * hw_free and unplug out until the URBs are back in a known state: they wait
 * out the gap. A stream the application stops meanwhile stays stopped.
 */
static void djmt1_restart_work(struct work_struct *work)
{
	struct djmt1 *chip = container_of(work, struct djmt1, restart_work);
	struct djmt1_stream *cap = &chip->capture, *play = &chip->playback;
	unsigned int gap = min(READ_ONCE(restart_gap_ms), MAX_RESTART_GAP_MS);

	mutex_lock(&chip->mutex);
	if (chip->shutdown || !atomic_read(&cap->running))
		goto out;
	chip->restarts++;
	WRITE_ONCE(chip->restart_streak, chip->restart_streak + 1);
	dev_warn(&chip->intf->dev,
		 "capture all-zero for %u ms: restarting both streams after %u ms idle (restart %u, %u in a row)\n",
		 cap->st.zero_run, gap, chip->restarts, chip->restart_streak);
	djmt1_kill_queued(play);
	djmt1_kill_queued(cap);
	cap->st.zero_run = 0;	/* no completion runs until the requeue */
	atomic_set(&chip->fb_credit, 0);
	msleep(gap);
	if (atomic_read(&play->running))
		djmt1_requeue(play);
	if (atomic_read(&cap->running))
		djmt1_requeue(cap);
out:
	WRITE_ONCE(chip->restart_pending, false);
	mutex_unlock(&chip->mutex);
}

static struct djmt1_stream *djmt1_stream_of(struct snd_pcm_substream *ss)
{
	struct djmt1 *chip = snd_pcm_substream_chip(ss);

	return (ss->stream == SNDRV_PCM_STREAM_CAPTURE) ?
		&chip->capture : &chip->playback;
}

static int djmt1_open(struct snd_pcm_substream *ss)
{
	struct djmt1_stream *s = djmt1_stream_of(ss);
	int err;

	ss->runtime->hw = djmt1_hw;
	/*
	 * The hw pointer moves a whole URB (npkt ms) per completion. A shorter
	 * period would elapse several at a time, and a buffer of two such
	 * periods overruns on the first completion.
	 */
	err = snd_pcm_hw_constraint_minmax(ss->runtime,
					   SNDRV_PCM_HW_PARAM_PERIOD_SIZE,
					   s->npkt * FRAMES_PER_PKT, UINT_MAX);
	return err < 0 ? err : 0;
}

static int djmt1_close(struct snd_pcm_substream *ss)
{
	return 0;
}

static int djmt1_hw_free(struct snd_pcm_substream *ss)
{
	struct djmt1 *chip = snd_pcm_substream_chip(ss);

	mutex_lock(&chip->mutex);
	if (!chip->shutdown)
		djmt1_kill_urbs(djmt1_stream_of(ss));
	mutex_unlock(&chip->mutex);
	return 0;
}

/* The sample-rate request snd-usb-audio sends Pioneer's DJM mixers. */
static void djmt1_send_rate(struct djmt1 *chip)
{
	static const u8 rate[3] = { RATE & 0xff, (RATE >> 8) & 0xff, RATE >> 16 };
	int err;

	err = usb_control_msg_send(chip->udev, 0, DJMT1_SET_CUR,
				   USB_DIR_OUT | USB_TYPE_CLASS | USB_RECIP_ENDPOINT,
				   DJMT1_SAMPLING_FREQ_CONTROL, EP_IN, rate,
				   sizeof(rate), 1000, GFP_KERNEL);
	if (err)
		dev_warn(&chip->intf->dev, "SET_CUR 48 kHz failed (%d)\n", err);
}

static int djmt1_prepare(struct snd_pcm_substream *ss)
{
	struct djmt1 *chip = snd_pcm_substream_chip(ss);
	struct djmt1_stream *s = djmt1_stream_of(ss);
	unsigned int u;

	mutex_lock(&chip->mutex);
	if (chip->shutdown) {
		mutex_unlock(&chip->mutex);
		return -ENODEV;
	}
	/*
	 * No usb_set_interface() here: probe already selected alt 1, and
	 * re-selecting it resets both endpoints, killing the other direction's
	 * stream mid-flight.
	 */
	djmt1_kill_urbs(s);
	s->hwptr = 0;
	s->period_pos = 0;
	for (u = 0; u < s->nurb; u++)
		djmt1_reset_urb(s, s->urb[u]);
	if (READ_ONCE(set_rate) && !atomic_read(&chip->capture.in_flight) &&
	    !atomic_read(&chip->playback.in_flight))
		djmt1_send_rate(chip);
	mutex_unlock(&chip->mutex);
	return 0;
}

static void djmt1_begin_session(struct djmt1_stream *s)
{
	struct djmt1_stats *st = &s->st;

	st->starts++;
	st->sess_pkts = 0;
	st->sess_errs = 0;
	st->min_in_flight = s->nurb - 1;
	st->max_gap_us = 0;
	st->frames_extra = 0;
	st->zero_run = 0;
	s->start = ktime_get();
	s->last_cb = 0;
	if (s == &s->chip->capture) {
		WRITE_ONCE(s->chip->restart_streak, 0);
	} else {
		atomic_set(&s->chip->fb_credit, 0);
		WRITE_ONCE(s->ifb, READ_ONCE(implicit_fb));
	}
}

/*
 * The ALSA core stops a stream on an xrun through this same trigger. Tell
 * that apart from an application's stop by the test the core uses
 * (snd_pcm_update_state() in pcm_lib.c).
 */
static bool djmt1_stop_is_xrun(struct snd_pcm_substream *ss)
{
	struct snd_pcm_runtime *rt = ss->runtime;
	snd_pcm_uframes_t avail;

	if (rt->state == SNDRV_PCM_STATE_DRAINING)
		return false;
	avail = (ss->stream == SNDRV_PCM_STREAM_PLAYBACK) ?
		snd_pcm_playback_avail(rt) : snd_pcm_capture_avail(rt);
	return avail >= rt->stop_threshold;
}

static int djmt1_trigger(struct snd_pcm_substream *ss, int cmd)
{
	struct djmt1_stream *s = djmt1_stream_of(ss);
	unsigned int u;
	int ret;

	switch (cmd) {
	case SNDRV_PCM_TRIGGER_START:
		/*
		 * A START that failed part way leaves the stream PREPARED, so it
		 * can be retried without a prepare to reap what it queued.
		 * Resubmitting a queued URB would trip usb_submit_urb()'s
		 * "submitted while active" warning.
		 */
		if (atomic_read(&s->in_flight))
			return -EBUSY;
		djmt1_begin_session(s);
		atomic_set(&s->running, 1);
		for (u = 0; u < s->nurb; u++) {
			atomic_inc(&s->in_flight);
			ret = usb_submit_urb(s->urb[u], GFP_ATOMIC);
			if (ret) {
				atomic_dec(&s->in_flight);
				atomic_set(&s->running, 0);
				while (u--)
					usb_unlink_urb(s->urb[u]);
				return ret;
			}
		}
		s->start_frame = s->urb[0]->start_frame;
		return 0;
	case SNDRV_PCM_TRIGGER_STOP:
		atomic_set(&s->running, 0);
		if (djmt1_stop_is_xrun(ss))
			s->st.xruns++;
		return 0;
	default:
		return -EINVAL;
	}
}

static snd_pcm_uframes_t djmt1_pointer(struct snd_pcm_substream *ss)
{
	/* Pairs with the release in djmt1_transfer(). */
	return smp_load_acquire(&djmt1_stream_of(ss)->hwptr);
}

static const struct snd_pcm_ops djmt1_ops = {
	.open = djmt1_open,
	.close = djmt1_close,
	.hw_free = djmt1_hw_free,
	.prepare = djmt1_prepare,
	.trigger = djmt1_trigger,
	.pointer = djmt1_pointer,
};

/*
 * The monitor PCM (monitor=1). No URBs, so no hw_free and nothing to reap:
 * the core calls trigger and pointer under the stream lock, which is also
 * what djmt1_monitor_urb() copies under.
 */
static int djmt1_monitor_open(struct snd_pcm_substream *ss)
{
	struct djmt1 *chip = snd_pcm_substream_chip(ss);
	int err;

	ss->runtime->hw = djmt1_hw;
	/* The pointer moves a whole URB at a time, as the main stream's does. */
	err = snd_pcm_hw_constraint_minmax(ss->runtime,
					   SNDRV_PCM_HW_PARAM_PERIOD_SIZE,
					   chip->capture.npkt * FRAMES_PER_PKT,
					   UINT_MAX);
	return err < 0 ? err : 0;
}

static int djmt1_monitor_prepare(struct snd_pcm_substream *ss)
{
	struct djmt1 *chip = snd_pcm_substream_chip(ss);
	struct djmt1_monitor *m = &chip->monitor;

	/* Not running here (the core refuses prepare then); locked all the same. */
	snd_pcm_stream_lock_irq(ss);
	m->hwptr = 0;
	m->period_pos = 0;
	snd_pcm_stream_unlock_irq(ss);
	return 0;
}

static int djmt1_monitor_trigger(struct snd_pcm_substream *ss, int cmd)
{
	struct djmt1 *chip = snd_pcm_substream_chip(ss);
	struct djmt1_monitor *m = &chip->monitor;

	switch (cmd) {
	case SNDRV_PCM_TRIGGER_START:
		m->starts++;
		WRITE_ONCE(m->running, true);
		return 0;
	case SNDRV_PCM_TRIGGER_STOP:
		WRITE_ONCE(m->running, false);
		if (djmt1_stop_is_xrun(ss))
			m->xruns++;
		return 0;
	default:
		return -EINVAL;
	}
}

static snd_pcm_uframes_t djmt1_monitor_pointer(struct snd_pcm_substream *ss)
{
	struct djmt1 *chip = snd_pcm_substream_chip(ss);

	return chip->monitor.hwptr;
}

static const struct snd_pcm_ops djmt1_monitor_ops = {
	.open = djmt1_monitor_open,
	.close = djmt1_close,
	.prepare = djmt1_monitor_prepare,
	.trigger = djmt1_monitor_trigger,
	.pointer = djmt1_monitor_pointer,
};

/* The monitor PCM, device 1: capture only, and named unlike device 0. */
static int djmt1_monitor_new(struct djmt1 *chip)
{
	struct snd_pcm *pcm;
	int err;

	err = snd_pcm_new(chip->card, "DJM-T1 monitor", 1, 0, 1, &pcm);
	if (err < 0)
		return err;
	pcm->private_data = chip;
	strscpy(pcm->name, "DJM-T1 capture monitor", sizeof(pcm->name));
	snd_pcm_set_ops(pcm, SNDRV_PCM_STREAM_CAPTURE, &djmt1_monitor_ops);
	snd_pcm_set_managed_buffer_all(pcm, SNDRV_DMA_TYPE_VMALLOC, NULL, 0, 0);
	chip->monitor.substream = pcm->streams[SNDRV_PCM_STREAM_CAPTURE].substream;
	return 0;
}

static void djmt1_proc_stream(struct snd_info_buffer *buf, const char *dir,
			      struct djmt1_stream *s, bool capture)
{
	struct djmt1_stats *st = &s->st;
	struct djmt1_onset o[NR_ONSETS];
	unsigned int i, n, first;
	unsigned long flags;

	snd_iprintf(buf, "%s.running %d\n", dir, atomic_read(&s->running));
	snd_iprintf(buf, "%s.starts %u\n", dir, st->starts);
	if (st->starts)
		snd_iprintf(buf, "%s.ms_since_start %lld\n", dir,
			    (long long)ktime_ms_delta(ktime_get(), s->start));
	snd_iprintf(buf, "%s.start_frame %d\n", dir, s->start_frame);
	snd_iprintf(buf, "%s.urbs_in_flight %d\n", dir,
		    atomic_read(&s->in_flight));
	snd_iprintf(buf, "%s.min_in_flight %u\n", dir, st->min_in_flight);
	snd_iprintf(buf, "%s.max_gap_us %u\n", dir, st->max_gap_us);
	snd_iprintf(buf, "%s.queue_empty %u\n", dir, st->queue_empty);
	snd_iprintf(buf, "%s.packets %u\n", dir, st->pkts);
	snd_iprintf(buf, "%s.session_packets %u\n", dir, st->sess_pkts);
	snd_iprintf(buf, "%s.packet_errors %u\n", dir, st->pkt_errs);
	snd_iprintf(buf, "%s.session_packet_errors %u\n", dir, st->sess_errs);
	snd_iprintf(buf, "%s.urb_errors %u\n", dir, st->urb_errs);
	snd_iprintf(buf, "%s.resubmit_errors %u\n", dir, st->resubmit_errs);
	snd_iprintf(buf, "%s.last_resubmit_error %d\n", dir,
		    st->last_resubmit_err);
	snd_iprintf(buf, "%s.xruns %u\n", dir, st->xruns);
	snd_iprintf(buf, "%s.zero_packets %u\n", dir, st->zero_pkts);
	snd_iprintf(buf, "%s.frames_extra %d\n", dir, st->frames_extra);
	if (!capture) {
		snd_iprintf(buf, "%s.implicit_fb %d\n", dir, READ_ONCE(s->ifb));
		snd_iprintf(buf, "%s.fb_credit %d\n", dir,
			    atomic_read(&s->chip->fb_credit));
		return;
	}

	snd_iprintf(buf, "%s.short_packets %u\n", dir, st->short_pkts);
	snd_iprintf(buf, "%s.long_packets %u\n", dir, st->long_pkts);
	snd_iprintf(buf, "%s.odd_packets %u\n", dir, st->odd_pkts);
	snd_iprintf(buf, "%s.zero_run %u\n", dir, st->zero_run);
	snd_iprintf(buf, "%s.zero_run_max %u\n", dir, st->zero_run_max);
	snd_iprintf(buf, "%s.zero_onsets %u\n", dir, st->zero_onsets);

	spin_lock_irqsave(&s->chip->lock, flags);
	n = min_t(unsigned int, st->zero_onsets, NR_ONSETS);
	first = st->zero_onsets - n;
	for (i = 0; i < n; i++)
		o[i] = st->onset[(first + i) % NR_ONSETS];
	spin_unlock_irqrestore(&s->chip->lock, flags);
	for (i = 0; i < n; i++)
		snd_iprintf(buf,
			    "%s.zero_onset %lld.%06ld stream_ms %u frames_extra %d out_packets %u out_errors %u\n",
			    dir, (long long)o[i].when.tv_sec,
			    o[i].when.tv_nsec / 1000, o[i].stream_ms,
			    o[i].frames_extra, o[i].out_pkts, o[i].out_errs);
}

static void djmt1_proc_read(struct snd_info_entry *entry,
			    struct snd_info_buffer *buf)
{
	struct djmt1 *chip = entry->private_data;

	snd_iprintf(buf, "npkt %u\nnurb %u\n",
		    chip->playback.npkt, chip->playback.nurb);
	snd_iprintf(buf, "zero_restart_ms %u\nrestart_gap_ms %u\n",
		    READ_ONCE(zero_restart_ms), READ_ONCE(restart_gap_ms));
	snd_iprintf(buf, "restarts %u\nrestart_streak %u\n",
		    chip->restarts, chip->restart_streak);
	snd_iprintf(buf, "implicit_fb %d\nset_rate %d\n",
		    READ_ONCE(implicit_fb), READ_ONCE(set_rate));
	djmt1_proc_stream(buf, "capture", &chip->capture, true);
	djmt1_proc_stream(buf, "playback", &chip->playback, false);
	if (chip->monitor.substream) {
		struct djmt1_monitor *m = &chip->monitor;

		snd_iprintf(buf, "monitor.running %d\n", READ_ONCE(m->running));
		snd_iprintf(buf, "monitor.starts %u\n", m->starts);
		snd_iprintf(buf, "monitor.xruns %u\n", m->xruns);
		snd_iprintf(buf, "monitor.packets %u\n", m->pkts);
	}
}

static const char * const djmt1_sync_names[] = {
	"no sync", "async", "adaptive", "sync",
};

static const char * const djmt1_usage_names[] = {
	"data", "feedback", "implicit feedback data", "reserved usage",
};

/*
 * Look up one endpoint of alt 1, log how it describes itself, and return its
 * service interval in urb->interval units: 2^(bInterval-1) microframes at
 * high speed, frames at full speed. The driver assumes one packet per 1 ms.
 */
static int djmt1_check_ep(struct djmt1 *chip, unsigned int addr)
{
	struct usb_device *udev = chip->udev;
	struct usb_host_endpoint *ep;
	unsigned int interval;
	u8 attr, b;

	ep = usb_pipe_endpoint(udev, (addr & USB_DIR_IN) ?
			       usb_rcvisocpipe(udev, addr & 0x0f) :
			       usb_sndisocpipe(udev, addr & 0x0f));
	if (!ep || !usb_endpoint_xfer_isoc(&ep->desc)) {
		dev_err(&chip->intf->dev,
			"EP 0x%02x is missing or not isochronous\n", addr);
		return -ENODEV;
	}
	attr = ep->desc.bmAttributes;
	b = clamp_val(ep->desc.bInterval, 1, 16);
	interval = 1U << (b - 1);
	dev_info(&chip->intf->dev,
		 "EP 0x%02x: iso, %s, %s, wMaxPacketSize %d, bInterval %u\n",
		 addr, djmt1_sync_names[(attr & USB_ENDPOINT_SYNCTYPE) >> 2],
		 djmt1_usage_names[(attr & USB_ENDPOINT_USAGE_MASK) >> 4],
		 usb_endpoint_maxp(&ep->desc), ep->desc.bInterval);
	if (interval != (udev->speed >= USB_SPEED_HIGH ? 8U : 1U))
		dev_warn(&chip->intf->dev,
			 "EP 0x%02x is not serviced every 1 ms, which the 48-frame packets assume\n",
			 addr);
	return interval;
}

static int djmt1_probe(struct usb_interface *intf,
		       const struct usb_device_id *id)
{
	struct usb_device *udev = interface_to_usbdev(intf);
	struct snd_card *card;
	struct djmt1 *chip;
	int err;

	/* Only bind the vendor iso audio interface (iface 0). */
	if (intf->cur_altsetting->desc.bInterfaceNumber != IFACE)
		return -ENODEV;

	/*
	 * Explicit id: left NULL, ALSA derives "DJMT1" from the shortname, the same
	 * id snd-usb-audio derives for the MIDI interfaces, so hw:DJMT1 vs
	 * hw:DJMT1_1 would depend on probe order and swap across replugs.
	 */
	err = snd_card_new(&intf->dev, SNDRV_DEFAULT_IDX1, "DJMT1Audio",
			   THIS_MODULE, sizeof(*chip), &card);
	if (err < 0)
		return err;
	chip = card->private_data;
	chip->udev = udev;
	chip->intf = intf;
	chip->card = card;
	spin_lock_init(&chip->lock);
	mutex_init(&chip->mutex);
	INIT_WORK(&chip->restart_work, djmt1_restart_work);

	strscpy(card->driver, DRV, sizeof(card->driver));
	strscpy(card->shortname, "Pioneer DJM-T1", sizeof(card->shortname));
	snprintf(card->longname, sizeof(card->longname),
		 "Pioneer DJM-T1 at %s", dev_name(&udev->dev));

	err = snd_pcm_new(card, "DJM-T1", 0, 1, 1, &chip->pcm);
	if (err < 0)
		goto fail;
	chip->pcm->private_data = chip;
	strscpy(chip->pcm->name, "Pioneer DJM-T1", sizeof(chip->pcm->name));
	snd_pcm_set_ops(chip->pcm, SNDRV_PCM_STREAM_PLAYBACK, &djmt1_ops);
	snd_pcm_set_ops(chip->pcm, SNDRV_PCM_STREAM_CAPTURE, &djmt1_ops);
	snd_pcm_set_managed_buffer_all(chip->pcm, SNDRV_DMA_TYPE_VMALLOC,
				       NULL, 0, 0);

	if (monitor) {
		err = djmt1_monitor_new(chip);
		if (err < 0)
			goto fail;
	}

	chip->capture.substream = chip->pcm->streams[SNDRV_PCM_STREAM_CAPTURE].substream;
	chip->playback.substream = chip->pcm->streams[SNDRV_PCM_STREAM_PLAYBACK].substream;
	chip->capture.chip = chip;
	chip->playback.chip = chip;
	chip->capture.npkt = clamp_val(npkt, 1, MAX_NPKT);
	chip->capture.nurb = clamp_val(nurb, 2, MAX_NURB);
	chip->playback.npkt = chip->capture.npkt;
	chip->playback.nurb = chip->capture.nurb;

	err = usb_set_interface(udev, IFACE, ALT);
	if (err < 0)
		goto fail;
	err = djmt1_check_ep(chip, EP_IN);
	if (err < 0)
		goto fail;
	chip->capture.interval = err;
	err = djmt1_check_ep(chip, EP_OUT);
	if (err < 0)
		goto fail;
	chip->playback.interval = err;
	err = djmt1_alloc_urbs(chip, &chip->capture, EP_IN, djmt1_in_complete);
	if (err < 0)
		goto fail_urbs;
	err = djmt1_alloc_urbs(chip, &chip->playback, EP_OUT, djmt1_out_complete);
	if (err < 0)
		goto fail_urbs;

	/* Not fatal: the card works without its stats file. */
	snd_card_ro_proc_new(card, "stats", chip, djmt1_proc_read);

	err = snd_card_register(card);
	if (err < 0)
		goto fail_urbs;

	usb_set_intfdata(intf, chip);
	dev_info(&intf->dev,
		 "%s: Pioneer DJM-T1 ALSA card registered (%u URBs x %u ms per direction)\n",
		 DRV, chip->playback.nurb, chip->playback.npkt);
	return 0;

fail_urbs:
	djmt1_free_urbs(&chip->capture);
	djmt1_free_urbs(&chip->playback);
fail:
	snd_card_free(card);
	return err;
}

static void djmt1_disconnect(struct usb_interface *intf)
{
	struct djmt1 *chip = usb_get_intfdata(intf);

	if (!chip)
		return;
	/*
	 * After this no new PCM ioctl reaches the driver, but a prepare or
	 * hw_free already inside it may still be walking the URBs: free them
	 * under the mutex those hold, and make the next one a no-op. It has
	 * also stopped the monitor PCM, and freeing the capture URBs waits out
	 * the last completion that could copy to it.
	 */
	snd_card_disconnect(chip->card);
	mutex_lock(&chip->mutex);
	chip->shutdown = true;
	atomic_set(&chip->capture.running, 0);
	atomic_set(&chip->playback.running, 0);
	djmt1_free_urbs(&chip->capture);
	djmt1_free_urbs(&chip->playback);
	mutex_unlock(&chip->mutex);
	/* A restart queued before the kill finds shutdown set and returns. */
	cancel_work_sync(&chip->restart_work);
	snd_card_free_when_closed(chip->card);
	usb_set_intfdata(intf, NULL);
}

static const struct usb_device_id djmt1_ids[] = {
	{ USB_DEVICE_INTERFACE_NUMBER(VID, PID, IFACE) },
	{ }
};
MODULE_DEVICE_TABLE(usb, djmt1_ids);

static struct usb_driver djmt1_driver = {
	.name = DRV,
	.probe = djmt1_probe,
	.disconnect = djmt1_disconnect,
	.id_table = djmt1_ids,
};
module_usb_driver(djmt1_driver);

MODULE_AUTHOR("Aaron Landis");
MODULE_DESCRIPTION("Pioneer DJM-T1 built-in soundcard (vendor iso audio) ALSA driver");
MODULE_LICENSE("Dual MIT/GPL");
