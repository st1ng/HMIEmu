#!/bin/sh
# Developer tool: runs one image on the Java FR core (FrTrace.java) and on frcore.c (frtrace.c) and compares the traces.
# usage: compare.sh <image> <base hex> <entry hex|vec> <instructions> [FrTrace/frtrace options, e.g. --irq 63:20:4999]
# Environment:
#   NIKON_TOOLS      folder holding the compiled Java emulator classes (out/) and nikon-firmware-tools/Java/Emulator/lib/
#   JAVA_HOME        a JDK 17 (javac and java are taken from $JAVA_HOME/bin)
#   FRCOMPARE_BUILD  where the tracers are built (default: $TMPDIR/frcompare)
#   FRCOMPARE_HASH   instructions between two hash lines (default 100000)
#   FRCOMPARE_LIMIT  seconds after which each tracer is stopped (default 290)
set -e
here=$(cd "$(dirname "$0")" && pwd)
: "${NIKON_TOOLS:?set NIKON_TOOLS}" "${JAVA_HOME:?set JAVA_HOME}"
build=${FRCOMPARE_BUILD:-${TMPDIR:-/tmp}/frcompare}
every=${FRCOMPARE_HASH:-100000}
limit=${FRCOMPARE_LIMIT:-290}
cp="$build:$NIKON_TOOLS/out:$NIKON_TOOLS/nikon-firmware-tools/Java/Emulator/lib/*"
mkdir -p "$build"
cc -O2 -std=gnu11 -Wall -I"$here/../../run/fr" "$here/../../run/fr/frcore.c" "$here/frtrace.c" -o "$build/frtrace"
"$JAVA_HOME/bin/javac" -nowarn -cp "$cp" -d "$build" "$here/FrTrace.java"

limited() { perl -e 'alarm(shift); exec(@ARGV) or die "exec: $!"' "$limit" "$@"; }
java_run() { limited "$JAVA_HOME/bin/java" -cp "$cp" com.nikonhacker.emu.FrTrace "$@"; }
c_run() { limited "$build/frtrace" "$@"; }

image=$1; base=$2; entry=$3; count=$4; shift 4
java_run "$image" "$base" "$entry" "$count" --hash "$every" "$@" > "$build/java.txt" &
c_run "$image" "$base" "$entry" "$count" --hash "$every" "$@" > "$build/c.txt"
wait
tail -n 1 "$build/java.txt"
tail -n 1 "$build/c.txt"
if cmp -s "$build/java.txt" "$build/c.txt"; then
    echo "SAME: $(grep -c '^H' "$build/c.txt") hash lines and the final state agree"
    exit 0
fi
first=$(diff "$build/java.txt" "$build/c.txt" | sed -n 's/^< H \([0-9]*\) .*/\1/p' | head -n 1)
if [ -z "$first" ]; then echo "DIFFERENT (no hash line differs: see the END lines)"; exit 1; fi
from=$((first - every + 1))
[ "$from" -lt 1 ] && from=1
echo "DIFFERENT: first differing hash at instruction $first; tracing $from..$first"
java_run "$image" "$base" "$entry" "$first" --hash "$every" --trace "$from" "$every" "$@" | grep '^T' > "$build/java_t.txt" || true
c_run "$image" "$base" "$entry" "$first" --hash "$every" --trace "$from" "$every" "$@" | grep '^T' > "$build/c_t.txt" || true
diff "$build/java_t.txt" "$build/c_t.txt" | head -n 4 || true
line=$(diff "$build/java_t.txt" "$build/c_t.txt" | sed -n 's/^< T \([0-9]*\) .*/\1/p' | head -n 1)
if [ -n "$line" ]; then
    echo "state before the first difference:"
    grep "^T $((line - 1)) " "$build/java_t.txt" || true
fi
exit 1
