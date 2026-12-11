#!/bin/bash
# Compare an official Camoufox macOS zip with a self-built one (Camoufox.app layout).
# usage: bundle-diff-mac.sh <official-mac.zip> <self-mac.zip> [workdir]
# A report (the gate is bundle-check.py on $W/off $W/self). Exit 1 when the report itself could not be made:
# unzip refused, a required file missing, an omni.ja unreadable/empty, no font or no Mach-O file seen.
set -uo pipefail
OFF=$1; SELF=$2; W=${3:-$(mktemp -d)}
mkdir -p "$W"
SAFE=$(dirname "$0")/safe-unzip.py      # never `unzip` a container-built zip on the host
A=Camoufox.app/Contents
BAD=0; bad() { echo "ERROR $*"; BAD=$((BAD+1)); }
# each unpack is cached in $W/<off|self>, keyed by the zip it came from (path, size, mtime): a new upstream
# version or a rebuilt self zip must never be compared against a previous unpack
for d in off self; do
  Z=$OFF; [ $d = self ] && Z=$SELF
  STAMP="$(realpath "$Z") $(stat -c %s-%Y "$Z")" || exit 1
  [ -f "$W/$d/$A/MacOS/camoufox" ] && [ "$(cat "$W/$d.src" 2>/dev/null)" = "$STAMP" ] ||
    { rm -rf "${W:?}/$d" "${W:?}/$d.src"; python3 -I "$SAFE" "$Z" "$W/$d" || exit 1; echo "$STAMP" > "$W/$d.src"; }
done
echo "## (a) required files in self-built bundle"
for f in MacOS/camoufox MacOS/XUL Resources/properties.json Resources/omni.ja Resources/browser/omni.ja \
         Resources/application.ini Info.plist; do
  [ -e "$W/self/$A/$f" ] && echo "OK   $f" || { echo "MISS $f"; bad "required file missing: $f"; }
done
echo "## file list (path) diff"
(cd "$W/off" && find . | sort) > "$W/off.list"; (cd "$W/self" && find . | sort) > "$W/self.list"
echo "official=$(wc -l < $W/off.list) self=$(wc -l < $W/self.list)"
[ -s "$W/off.list" ] && [ -s "$W/self.list" ] || bad "empty file list"
diff "$W/off.list" "$W/self.list" && echo "file list IDENTICAL"
echo "## text/config files (must be byte-identical; v159+ ini BuildIDs are set to the official's when packaging)"
for f in Resources/properties.json Resources/camoufox.cfg Resources/distribution/policies.json Resources/chrome.css \
         Resources/application.ini Resources/platform.ini Resources/dependentlibs.list Info.plist PkgInfo; do
  # v159 ships neither distribution/policies.json nor chrome.css: absent from both is not a difference
  if [ ! -e "$W/off/$A/$f" ] && [ ! -e "$W/self/$A/$f" ]; then echo "ABSENT-IN-BOTH $f"; continue; fi
  if cmp -s "$W/off/$A/$f" "$W/self/$A/$f"; then echo "SAME $f"; else echo "DIFF $f"; diff <(cat "$W/off/$A/$f" 2>/dev/null) <(cat "$W/self/$A/$f" 2>/dev/null) | head -8; fi
done
echo "## every non-Mach-O file outside omni.ja and fonts (sha256)"
for d in off self; do (cd "$W/$d" && find . -type f ! -path '*/Contents/MacOS/*' ! -path '*/Frameworks/*' ! -name omni.ja \
   ! -path '*/Resources/fonts/*' -exec sha256sum {} + | sort -k2) > "$W/$d.misc"; done
diff "$W/off.misc" "$W/self.misc" | grep '^[<>]' | awk '{print $3}' | sort | uniq -c | awk '{print "  differs:", $2}'
echo "  ($(wc -l < $W/off.misc) files compared)"
echo "## fonts/ tree"
(cd "$W/off/$A/Resources/fonts" && find . -type f -exec sha256sum {} + | sort -k2) > "$W/off.fonts"
(cd "$W/self/$A/Resources/fonts" && find . -type f -exec sha256sum {} + | sort -k2) > "$W/self.fonts"
[ -s "$W/off.fonts" ] || bad "no font file in the official bundle"
cmp -s "$W/off.fonts" "$W/self.fonts" && echo "fonts IDENTICAL ($(wc -l < $W/off.fonts) files)" || { echo "fonts DIFFER"; diff "$W/off.fonts" "$W/self.fonts" | head; }
echo "## omni.ja / browser/omni.ja entries"
for o in omni.ja browser/omni.ja; do
  python3 -I - "$W/off/$A/Resources/$o" "$W/self/$A/Resources/$o" "$o" "$(cd "$(dirname "$0")" && pwd)" <<'PY'
import sys, hashlib
sys.path.insert(0, sys.argv[4]); from mozjar import open_jar   # v159+ optimized jars
a, b, name = sys.argv[1:4]
def entries(p):
    z = open_jar(p); return {i.filename: hashlib.sha256(z.read(i)).hexdigest() for i in z.infolist()}
ea, eb = entries(a), entries(b)
only_a = sorted(set(ea) - set(eb)); only_b = sorted(set(eb) - set(ea))
changed = sorted(k for k in set(ea) & set(eb) if ea[k] != eb[k])
print(f"{name}: official={len(ea)} self={len(eb)} only_official={len(only_a)} only_self={len(only_b)} content_differs={len(changed)}")
for k in (only_a[:5] + only_b[:5] + changed[:15]): print("   ", k)
sys.exit(0 if ea and eb else 3)
PY
  [ $? -eq 0 ] || bad "$o unreadable or empty"
done
echo "## Mach-O binaries (byte-identical count; sizes of the big ones)"
n=0; same=0
while IFS= read -r f; do
  if file -b "$W/off/$f" | grep -q Mach-O; then n=$((n+1)); cmp -s "$W/off/$f" "$W/self/$f" && same=$((same+1)) || echo "  differs: $f ($(stat -c %s "$W/off/$f") vs $(stat -c %s "$W/self/$f" 2>/dev/null))"; fi
done < <(cd "$W/off" && find . -type f \( -path '*/Contents/MacOS/*' -o -path '*/Frameworks/*' -o -name '*.dylib' \) | sort -u)
echo "  Mach-O files: $n, byte-identical: $same"
[ $n -gt 0 ] || bad "no Mach-O file found in the official bundle"
echo "workdir: $W"
[ $BAD -eq 0 ] || { echo "bundle-diff-mac: $BAD ERROR(s): the report is incomplete"; exit 1; }
