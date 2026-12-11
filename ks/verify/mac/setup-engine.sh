#!/bin/bash
# Unpack a macOS Camoufox zip to ~/engines/<ksfox|official>-<Version> and record it for the 9378 test instance,
# which runs with its own HOME (camoufox-js resolves its engine as $HOME/Library/Caches/camoufox/Camoufox.app).
# usage: setup-engine.sh <zip> <expected-sha256> <self|official>
#   self      -> ~/engines/ksfox-<Version>, also linked as the test HOME's camoufox-js engine
#   official  -> ~/engines/official-<Version>  (the A/B baseline; NOT ~/Library/Caches/camoufox/Camoufox.app, which
#                on the Mac mini has been a symlink to the self-built engine since 2026-10-20)
#   <Version> is the Version= line of Contents/Resources/application.ini (e.g. 159.0-beta.43).
# The engine dir is written to ~/engines/ksfox-test-home/engine-<self|official>; run9378.sh and verify-all.sh read it.
set -euo pipefail
Z=$1; WANT=$2; KIND=$3
case "$KIND" in self|official) ;; *) echo "kind must be self|official"; exit 2 ;; esac
TH=$HOME/engines/ksfox-test-home; C=$TH/Library/Caches/camoufox
GOT=$(shasum -a 256 "$Z" | cut -d' ' -f1)
[ -n "$WANT" ] && [ "$GOT" = "$WANT" ] || { echo "sha256 mismatch: got $GOT want '$WANT'"; exit 1; }
VER=$(/usr/bin/unzip -p "$Z" Camoufox.app/Contents/Resources/application.ini | sed -n 's/^Version=//p' | tr -d '\r')
[[ "$VER" =~ ^[0-9]+(\.[0-9]+)*-[a-z]+\.[0-9]+$ ]] || { echo "cannot read Version= from the zip ('$VER')"; exit 1; }
PFX=ksfox; [ "$KIND" = official ] && PFX=official
E=$HOME/engines/$PFX-$VER
rm -rf "${E:?}.tmp"; mkdir -p "$E.tmp"; /usr/bin/unzip -q "$Z" -d "$E.tmp"
[ -x "$E.tmp/Camoufox.app/Contents/MacOS/camoufox" ] || { echo "no Camoufox.app in zip"; exit 1; }
rm -rf "${E:?}"; mv "$E.tmp" "$E"
printf '{"version":"%s","release":"%s"}\n' "${VER%%-*}" "${VER#*-}" > "$E/version.json"
# uBO: v159+ bundles ship it (Contents/Resources/addons/UBO). Older bundles do not: camoufox-js installs it into
# <cache>/Camoufox.app/Contents/Resources/addons/UBO, so copy that one in.
U=$E/Camoufox.app/Contents/Resources/addons/UBO
if [ -d "$U" ]; then echo "uBO: bundled $(grep -o '"version": *"[^"]*"' "$U/manifest.json" | head -1)"
else mkdir -p "$(dirname "$U")"; cp -R "$HOME/Library/Caches/camoufox/Camoufox.app/Contents/Resources/addons/UBO" "$U"
     echo "uBO: copied from the camoufox-js cache"; fi
mkdir -p "$TH"; echo "$E" > "$TH/engine-$KIND"
if [ "$KIND" = self ]; then mkdir -p "$C"; ln -sfn "$E/Camoufox.app" "$C/Camoufox.app"; cp "$E/version.json" "$C/version.json"; fi
echo "engine[$KIND]=$E version=$VER files=$(find "$E" -type f | wc -l | tr -d ' ') size=$(du -sh "$E" | cut -f1)"
xattr -l "$E/Camoufox.app/Contents/MacOS/camoufox" | head -3 || true
echo "== codesign $E/Camoufox.app"
codesign -dv "$E/Camoufox.app/Contents/MacOS/camoufox" 2>&1 | grep -E 'Signature|flags|TeamIdentifier|CDHash' || true
