// What djm_midi reads from the mixer's HID reports (midi/djm_hid.h), on reports as the mixer sent
// them on 1 January 2027.
//
//   cc -Wall -Wextra -o /tmp/test_hid tests/midi/test_hid.c && /tmp/test_hid
//
// SPDX-License-Identifier: MIT
#include "../../midi/djm_hid.h"

#include <stdio.h>
#include <string.h>

static int failed = 0;

static void says(int expected, const char *what, const char *hex) {
    unsigned char report[16];
    int len = 0;
    for (const char *p = hex; *p; p++) {
        if (*p == ' ') continue;
        unsigned byte;
        sscanf(p++, "%2x", &byte);
        report[len++] = (unsigned char)byte;
    }
    int said = djm_hid_shift(report, len);
    if (said != expected) {
        printf("FAIL %s: %d, not %d (%s)\n", what, said, expected, hex);
        failed = 1;
    }
}

// Is this the moment to say so, if that was said so long ago?
static void is_due(int expected, const char *what, int is_on, int told, long ms) {
    if (djm_shift_is_due(is_on, told, ms) != expected) {
        printf("FAIL %s: it is%s to be told\n", what, expected ? "" : " not");
        failed = 1;
    }
}

int main(void) {
    // SHIFT is pressed: three reports within 2 ms, and the same three as it goes off.
    says(1, "SHIFT on", "01008100 00000000 00000000 00000000");
    says(1, "SHIFT on", "02008100 00000000 00000000 00000000");
    says(0, "SHIFT off", "01008000 00000000 00000000 00000000");
    says(0, "SHIFT off", "02008000 00000000 00000000 00000000");
    // The second one comes for other buttons too, and has it all the same.
    says(0, "HOT CUE 1 B", "02008000 00800000 17000000 00000000");
    says(0, "a button", "02008040 00000000 17000000 00000000");
    // The others do not say: 6 has it as well, but whatever knob moves 7 has the byte for itself.
    says(-1, "6", "06000100 00000000 00000014 00000000");
    says(-1, "a knob", "07000000 71000000 00000000 00000000");
    says(-1, "a fader", "09000000 00000900 00000000 00000000");
    says(-1, "a pad", "0b004000 80000000 00000000 00000000");
    says(-1, "SELECT B", "80004000 00000000 00000000 00000000");
    says(-1, "half a report", "0100");
    says(-1, "nothing", "");

    is_due(0, "nothing is known yet", -1, -1, 0);
    is_due(1, "the first report: off", 0, -1, 0);
    is_due(1, "it goes on", 1, 0, 0);
    is_due(1, "it goes off", 0, 1, 0);
    is_due(0, "still on, a moment later", 1, 1, 30);
    // It is locked, and somebody who listens was not there yet: Mixxx takes 20 s to start.
    is_due(1, "still on, a while later", 1, 1, 2000);
    is_due(0, "still off, hours later", 0, 0, 10000000);
    if (!failed) printf("what the HID reports say about SHIFT: ok\n");
    return failed;
}
