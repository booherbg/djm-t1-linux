// What the DJM-T1's HID reports say that its MIDI does not. docs/hid-analysis.md has the fields.
//
// SPDX-License-Identifier: MIT
#ifndef DJM_HID_H
#define DJM_HID_H

// SHIFT sends no MIDI of its own, only other numbers for what is moved with it. And two quick
// presses lock it. Returns 1 if this report says that it is on, held down or locked, 0 if it is
// not, and -1 if it is not about that.
static inline int djm_hid_shift(const unsigned char *report, int len) {
    return len > 2 && (report[0] == 0x01 || report[0] == 0x02) ? report[2] & 0x01 : -1;
}

// Whoever listens learns of it as it changes. And while it is on they are told again now and then:
// it can stay on for as long as somebody likes, and Mixxx may have been started since.
#define DJM_SHIFT_AGAIN_MS 2000
static inline int djm_shift_is_due(int is_on, int told, long ms_since) {
    return is_on != told || (is_on == 1 && ms_since >= DJM_SHIFT_AGAIN_MS);
}

#endif
