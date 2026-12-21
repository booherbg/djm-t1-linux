#!/bin/bash
# check-patches.sh APPLIANCE_DIR [MIXXX_DIR]
#
# The appliance's Mixxx changes also live as numbered patches in
# skin/patches/, against the plain Mixxx commit skin/patches/README.md names.
# This checks that every patch has a row in that README's table and every row a
# patch, and, given a Mixxx checkout, that the patches still apply to that base
# commit, in order, as `git am` would apply them.
#
# The applying is done in a throwaway repository under $TMPDIR that borrows the
# checkout's objects (objects/info/alternates) and an index of its own: nothing
# is written to the Mixxx checkout, its branches or its working tree.
#
# Exit status: 0 all good, 1 a problem, 77 the applying could not be checked
# (no Mixxx checkout given, or it does not have the base commit: run
# `git fetch https://github.com/mixxxdj/mixxx.git main` in it).
#
# SPDX-License-Identifier: MIT
set -u

appliance=${1:?usage: check-patches.sh APPLIANCE_DIR [MIXXX_DIR]}
mixxx=${2:-}
patches=$appliance/skin/patches
readme=$patches/README.md
status=0

[ -f "$readme" ] || { echo "no $readme"; exit 1; }

# --- the README's table and the patch files agree ---------------------------
files=$(cd "$patches" && ls [0-9][0-9][0-9][0-9]-*.patch 2>/dev/null | cut -c1-4 | sort -u)
rows=$(sed -n 's/^| \([0-9][0-9][0-9][0-9]\) .*/\1/p' "$readme" | sort -u)
missing_rows=$(comm -23 <(echo "$files") <(echo "$rows") | tr '\n' ' ')
missing_files=$(comm -13 <(echo "$files") <(echo "$rows") | tr '\n' ' ')
n=$(echo "$files" | grep -c .)
if [ -n "${missing_rows// /}" ]; then
    echo "  patches with no row in skin/patches/README.md: $missing_rows"; status=1
fi
if [ -n "${missing_files// /}" ]; then
    echo "  README rows with no patch file: $missing_files"; status=1
fi
dups=$(cd "$patches" && ls [0-9][0-9][0-9][0-9]-*.patch | cut -c1-4 | uniq -d | tr '\n' ' ')
if [ -n "${dups// /}" ]; then
    echo "  two patches share a number: $dups"; status=1
fi
[ $status = 0 ] && echo "  $n patches, each with a row in the README"

# --- they apply to the base commit -------------------------------------------
base=$(grep -oE '[0-9a-f]{40}' "$readme" | head -1)
if [ -z "$base" ]; then
    echo "  no 40-digit base commit in $readme"; exit 1
fi
if [ -z "$mixxx" ] || [ ! -e "$mixxx/.git" ]; then
    echo "  not checking that they apply: no Mixxx checkout (set MIXXX_DIR)"
    [ $status = 0 ] && exit 77 || exit $status
fi
if ! git -C "$mixxx" cat-file -e "$base^{commit}" 2>/dev/null; then
    echo "  not checking that they apply: $mixxx has no commit ${base:0:12} (the base);"
    echo "  fetch it there: git fetch https://github.com/mixxxdj/mixxx.git main"
    [ $status = 0 ] && exit 77 || exit $status
fi
objects=$(cd "$mixxx" && cd "$(git rev-parse --git-common-dir)/objects" && pwd -P) || exit 1

tmp=$(mktemp -d "${TMPDIR:-/tmp}/check-patches.XXXXXX") || exit 1
trap 'rm -rf "$tmp"' EXIT
git init -q "$tmp/repo" || exit 1
echo "$objects" > "$tmp/repo/.git/objects/info/alternates"
export GIT_DIR=$tmp/repo/.git GIT_INDEX_FILE=$tmp/index
git read-tree "$base" || exit 1

applied=0
for p in "$patches"/[0-9][0-9][0-9][0-9]-*.patch; do
    if git apply --cached --whitespace=nowarn "$p" 2>"$tmp/err"; then
        applied=$((applied + 1))
    else
        echo "  $(basename "$p") does not apply to ${base:0:12} after the ones before it:"
        sed -e 's/^/      /' "$tmp/err" | head -8
        status=1
    fi
done
echo "  $applied of $n apply in order to Mixxx ${base:0:12}"
exit $status
