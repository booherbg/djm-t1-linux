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

#endif
