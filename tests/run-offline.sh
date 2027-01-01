#!/bin/bash
# run-offline.sh: every check of the DJM-T1 appliance that needs no Pi and no
# mixer. Run it before deploying anything (tests/README.md has the checklist).
#
#   tests/run-offline.sh                 all of them
#   tests/run-offline.sh --list          what there is
#   tests/run-offline.sh --only dvs,skin just these
#   tests/run-offline.sh --skip patches  all but these
#   tests/run-offline.sh -v              show each check's own output
#
# It finds the appliance repository (the one this is a submodule of) and the
# Mixxx checkout beside it by itself; set APPLIANCE_DIR or MIXXX_DIR if they are
# elsewhere. A check whose tools or checkout are missing is skipped, and says
# why. Exit status: 0 nothing failed, 1 something failed, 2 bad usage.
#
# Written for the bash 3.2 that macOS ships, as well as Linux.
# SPDX-License-Identifier: MIT
set -u

HERE=$(cd "$(dirname "$0")" && pwd -P)
DJM_DIR=$(cd "$HERE/.." && pwd -P)
export PYTHONDONTWRITEBYTECODE=1
PY=${PYTHON:-python3}

STEPS="studio harness mapping dvs pitools tcline bpm bridge shell shellcheck skin patches"

describe() {
    case $1 in
        studio)     echo "mapping studio unit tests" ;;
        harness)    echo "mapping scripts run against a mock Mixxx (Node harnesses)" ;;
        mapping)    echo "committed mapping and its button list are what the profile generates" ;;
        dvs)        echo "DVS capture analyser, on synthetic captures" ;;
        pitools)    echo "dvs-health and dvs-golden, their parsers and kiosk handling" ;;
        tcline)     echo "tcline (timecode decoder) compiles cleanly" ;;
        bpm)        echo "djmt1-bpm (tempo and key of a playing record), on synthetic drums, chords, noise and timecode" ;;
        bridge)     echo "djm_midi (MIDI bridge): what it reads from HID reports, and that it compiles cleanly" ;;
        shell)      echo "shell scripts parse (bash -n / sh -n)" ;;
        shellcheck) echo "shellcheck finds no errors" ;;
        skin)       echo "skin colour files are what generate.py makes" ;;
        patches)    echo "skin/patches agree with their README and apply to Mixxx" ;;
    esac
}

usage() { sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; }

only="" skip="" verbose=0
while [ $# -gt 0 ]; do
    case $1 in
        --only) only=${2:-}; shift 2 || { usage; exit 2; } ;;
        --skip) skip=${2:-}; shift 2 || { usage; exit 2; } ;;
        --list) for s in $STEPS; do printf '  %-11s %s\n' "$s" "$(describe "$s")"; done; exit 0 ;;
        -v|--verbose) verbose=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "unknown argument: $1" >&2; usage >&2; exit 2 ;;
    esac
done
for s in $(echo "$only,$skip" | tr ',' ' '); do
    case " $STEPS " in *" $s "*) ;; *) echo "no check called '$s' (try --list)" >&2; exit 2 ;; esac
done

# --- where things are -------------------------------------------------------------
is_appliance() { [ -f "$1/skin/tools/generate.py" ] && [ -d "$1/pi/kiosk" ]; }
is_mixxx() { [ -f "$1/lib/xwax/timecoder.c" ]; }

if [ -z "${APPLIANCE_DIR:-}" ]; then
    d=$DJM_DIR
    while [ "$d" != "/" ] && [ -z "${APPLIANCE_DIR:-}" ]; do
        d=$(dirname "$d")
        is_appliance "$d" && APPLIANCE_DIR=$d
    done
    for d in "$DJM_DIR/../djm-t1-dvs-appliance" "$DJM_DIR/../2026-djm-t1-dvs"; do
        [ -z "${APPLIANCE_DIR:-}" ] && is_appliance "$d" && APPLIANCE_DIR=$(cd "$d" && pwd -P)
    done
fi
APPLIANCE_DIR=${APPLIANCE_DIR:-}
if [ -z "${MIXXX_DIR:-}" ]; then
    for d in ${APPLIANCE_DIR:+"$APPLIANCE_DIR/../mixxx"} "$DJM_DIR/../mixxx"; do
        [ -z "${MIXXX_DIR:-}" ] && is_mixxx "$d" && MIXXX_DIR=$(cd "$d" && pwd -P)
    done
fi
MIXXX_DIR=${MIXXX_DIR:-}
# A directory given that is not what it should be is reported, then left out.
appliance_shown=${APPLIANCE_DIR:-"(not found: set APPLIANCE_DIR)"}
mixxx_shown=${MIXXX_DIR:-"(not found: set MIXXX_DIR)"}
if [ -n "$APPLIANCE_DIR" ] && ! is_appliance "$APPLIANCE_DIR"; then
    appliance_shown="$APPLIANCE_DIR (ignored: no skin/tools/generate.py there)"; APPLIANCE_DIR=""
fi
if [ -n "$MIXXX_DIR" ] && ! is_mixxx "$MIXXX_DIR"; then
    mixxx_shown="$MIXXX_DIR (ignored: no lib/xwax/timecoder.c there)"; MIXXX_DIR=""
fi
export MIXXX_DIR APPLIANCE_DIR

TMP=$(mktemp -d "${TMPDIR:-/tmp}/run-offline.XXXXXX") || exit 1
trap 'rm -rf "$TMP"' EXIT

have() { command -v "$1" >/dev/null 2>&1; }
skip_because() { echo "$*"; return 77; }

# --- the checks: each prints what it did; 0 pass, 77 skip (last line says why) ---
step_studio() {
    cd "$DJM_DIR/tools/mapping-studio" && "$PY" -m unittest discover -s . -p 'test_*.py' 2>&1
}

step_harness() {
    have node || { skip_because "node is not installed (brew install node)"; return; }
    local js="$DJM_DIR/mixxx/DJM-T1_Custom-scripts.js" rc=0 h
    cd "$DJM_DIR/tools/mapping-studio" || return 1
    for h in "bank" "bank --no-skin" "bank --late-skin" "favorites" "fx" "pagenav" "pagenav --no-tabs"; do
        set -- $h
        echo "== $h"
        node "tools/$1_harness.js" "$js" ${2:+"$2"} 2>&1 || { echo "FAILED: $h"; rc=1; }
    done
    return $rc
}

step_mapping() { "$PY" "$HERE/lib/check_mapping_export.py" 2>&1; }

step_dvs() {
    [ -n "$MIXXX_DIR" ] || echo "(no Mixxx checkout: the timecode tests skip themselves; set MIXXX_DIR)"
    cd "$HERE/dvs" && "$PY" -m unittest discover -s . -p 'test_*.py' 2>&1
}

step_pitools() { cd "$HERE/pi" && "$PY" -m unittest discover -s . -p 'test_*.py' 2>&1; }

step_tcline() {
    [ -n "$MIXXX_DIR" ] || { skip_because "needs Mixxx's lib/xwax: no Mixxx checkout found (set MIXXX_DIR)"; return; }
    local cc=${CC:-cc} x=$MIXXX_DIR/lib/xwax f objs=""
    for f in timecoder timecoder_mk2 lut lut_mk2 filters fmatrix pitch_kalman ringbuffer; do
        [ -f "$x/$f.c" ] || continue
        $cc -O2 -w -c "$x/$f.c" -I"$x" -o "$TMP/$f.o" 2>&1 || return 1
        objs="$objs $TMP/$f.o"
    done
    $cc -std=c11 -O2 -Wall -Wextra -c "$DJM_DIR/tools/dvs-check/tcline.c" -I"$x" -o "$TMP/tcline.o" \
        2>"$TMP/tcline.warn" || { cat "$TMP/tcline.warn"; return 1; }
    cat "$TMP/tcline.warn"
    $cc -o "$TMP/tcline" "$TMP/tcline.o" $objs -lm 2>&1 || return 1
    "$TMP/tcline" >/dev/null 2>&1; [ $? = 2 ] || { echo "tcline without arguments should exit 2"; return 1; }
    if [ -s "$TMP/tcline.warn" ]; then echo "tcline.c compiles, with the warnings above"; return 1; fi
    echo "tcline.c compiles with -Wall -Wextra and no warnings"
}

step_bpm() {
    have "${CC:-cc}" || { skip_because "needs a C compiler (${CC:-cc})"; return; }
    cd "$HERE/bpm" && "$PY" -m unittest discover -s . -p 'test_*.py' 2>&1
}

step_bridge() {
    local cc=${CC:-cc} flags
    $cc -O2 -Wall -Wextra -o "$TMP/test_hid" "$HERE/midi/test_hid.c" 2>&1 && "$TMP/test_hid" || return 1
    if have pkg-config && pkg-config --exists alsa libusb-1.0 2>/dev/null; then
        flags=$(pkg-config --cflags alsa libusb-1.0)
    elif [ -f /usr/include/alsa/asoundlib.h ] && [ -f /usr/include/libusb-1.0/libusb.h ]; then
        flags=""
    else
        echo "(djm_midi.c itself is not compiled: that needs the ALSA and libusb headers, libasound2-dev and libusb-1.0-0-dev)"; return
    fi
    $cc -O2 -Wall -Wextra -fsyntax-only $flags "$DJM_DIR/midi/djm_midi.c" 2>&1 || return 1
    echo "djm_midi.c compiles (with midi/Makefile's flags)"
}

shell_scripts() {   # every file whose #! line names sh or bash, outside .git, .claude and submodules
    local root=$1 f
    grep -rIlE --exclude-dir=.git --exclude-dir=.claude --exclude-dir=external --exclude-dir=node_modules \
        '^#!.*sh' "$root" 2>/dev/null | sort |
    while IFS= read -r f; do
        case $(head -n 1 "$f" 2>/dev/null) in
            '#!'*bash*) echo "bash $f" ;;
            '#!/bin/sh'*|'#!/usr/bin/env sh'*) echo "sh $f" ;;
        esac
    done
}

step_shell() {
    local root shell f n=0 bad=0
    for root in "$DJM_DIR" ${APPLIANCE_DIR:+"$APPLIANCE_DIR"}; do
        shell_scripts "$root" > "$TMP/scripts"
        while read -r shell f; do
            n=$((n + 1))
            if [ "$shell" = sh ]; then sh -n "$f" 2>"$TMP/err"; else bash -n "$f" 2>"$TMP/err"; fi ||
                { bad=$((bad + 1)); echo "does not parse: $f"; cat "$TMP/err"; }
        done < "$TMP/scripts"
    done
    echo "$n scripts, $bad that do not parse (with $(bash --version | head -n 1 | sed 's/GNU bash, version //'))"
    [ $bad = 0 ]
}

step_shellcheck() {
    have shellcheck || { skip_because "shellcheck is not installed (brew install shellcheck)"; return; }
    local root shell f bad=0 n=0
    for root in "$DJM_DIR" ${APPLIANCE_DIR:+"$APPLIANCE_DIR"}; do
        shell_scripts "$root" > "$TMP/scripts"
        while read -r shell f; do
            n=$((n + 1))
            shellcheck -S error -s "$shell" "$f" 2>&1 || bad=$((bad + 1))
        done < "$TMP/scripts"
    done
    echo "$n scripts, $bad with shellcheck errors (warnings not counted: run shellcheck on one to see them)"
    [ $bad = 0 ]
}

step_skin() {
    [ -n "$APPLIANCE_DIR" ] || { skip_because "the appliance repository was not found (set APPLIANCE_DIR)"; return; }
    cd "$APPLIANCE_DIR/skin" && "$PY" tools/generate.py --check 2>&1 && echo "generated skin files are current"
}

step_patches() {
    [ -n "$APPLIANCE_DIR" ] || { skip_because "the appliance repository was not found (set APPLIANCE_DIR)"; return; }
    bash "$HERE/lib/check-patches.sh" "$APPLIANCE_DIR" "$MIXXX_DIR"
}

# --- running them -------------------------------------------------------------------
wanted() {
    case ",$skip," in *",$1,"*) return 1 ;; esac
    [ -z "$only" ] && return 0
    case ",$only," in *",$1,"*) return 0 ;; esac
    return 1
}

echo "djm-t1-linux  $DJM_DIR"
echo "appliance     $appliance_shown"
echo "mixxx         $mixxx_shown"
echo
passed=0 failed=0 skipped=0 failures=""
for s in $STEPS; do
    wanted "$s" || continue
    start=$SECONDS
    ( step_$s ) > "$TMP/$s.log" 2>&1
    rc=$?
    took=$((SECONDS - start))
    last=$(grep -v '^[[:space:]]*$' "$TMP/$s.log" | tail -n 1 | sed 's/^[[:space:]]*//')
    case $rc in
        0)  passed=$((passed + 1)); printf 'PASS  %-11s %s (%ds)\n' "$s" "$(describe "$s")" "$took" ;;
        77) skipped=$((skipped + 1)); printf 'SKIP  %-11s %s: %s\n' "$s" "$(describe "$s")" "$last" ;;
        *)  failed=$((failed + 1)); failures="$failures $s"
            printf 'FAIL  %-11s %s (%ds)\n' "$s" "$(describe "$s")" "$took"
            [ $verbose = 1 ] || tail -n 40 "$TMP/$s.log" | sed 's/^/      /' ;;
    esac
    [ $verbose = 1 ] && sed 's/^/      /' "$TMP/$s.log"
done
echo
echo "$passed passed, $failed failed, $skipped skipped${failures:+ (failed:$failures)}"
[ $failed = 0 ]
