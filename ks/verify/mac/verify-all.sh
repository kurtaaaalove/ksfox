#!/bin/bash
# Mac-side verification run (nohup'd): engine setup (self + official of the same version) -> fingerprint A/B gate
# (fp-check.py) -> 9378 outbound, official and self alternating -> 9378 left up with the self-built engine for the
# ksic smoke test, auto-stopped after 25 min as a safety net.
# usage: verify-all.sh <self.zip> <self-sha256> <official.zip> <official-sha256>
# Ends with "VERIFY-ALL: PASS" only if both engines were set up and both fp-check runs passed; anything else
# (a step erroring, fp-check FAIL or not run) ends with "VERIFY-ALL: FAIL ..." and exit 1. The outbound lists are a
# report: compare self-* hosts.txt against the official-* ones by hand (no tcpdump without sudo on this Mac).
set -uo pipefail
cd ~/engines/ksfox-verify || exit 1
Z=$1; SHA=$2; OZ=$3; OSHA=$4; TH=~/engines/ksfox-test-home
FAILS=()
fail() { echo "FAIL $*"; FAILS+=("$*"); }
idle() { curl -s -m5 http://127.0.0.1:9377/health | grep -q '"activeTabs":0,"activeSessions":0'; }
waitidle() { for i in $(seq 1 60); do idle && return 0; echo "9377 busy, waiting ($i)"; sleep 30; done; return 1; }
echo "@@ $(date +%T) setup"
./setup-engine.sh "$OZ" "$OSHA" official || { echo "VERIFY-ALL: FAIL official engine setup"; exit 1; }
./setup-engine.sh "$Z" "$SHA" self || { echo "VERIFY-ALL: FAIL self engine setup"; exit 1; }
APP=$(cat "$TH/engine-self")/Camoufox.app; OFFAPP=$(cat "$TH/engine-official")/Camoufox.app
pgrep -f 'http.server 9395' >/dev/null || ( exec /usr/bin/python3 -m http.server 9395 --bind 127.0.0.1 ) > http.log 2>&1 < /dev/null &
sleep 1
for run in fp-default fp-nornd; do
  echo "@@ $(date +%T) $run"; waitidle || { fail "$run: 9377 never idle"; continue; }
  rm -rf "./$run"
  if [ $run = fp-nornd ]; then export FP_EXTRA_PREFS='{"privacy.fingerprintingProtection":false,"privacy.baselineFingerprintingProtection":false}'; else unset FP_EXTRA_PREFS; fi
  /opt/homebrew/bin/node fp-compare-mac.mjs "$run" "$APP" http://127.0.0.1:9395/fp.html "$OFFAPP" || fail "$run: fp-compare-mac.mjs exit $?"
  /usr/bin/python3 -I fp-diff.py "$run"/official-1.json "$run"/official-2.json "$run"/self-1.json "$run"/self-2.json | tail -12
  /usr/bin/python3 -I fp-check.py "$run" | tail -6; [ "${PIPESTATUS[0]}" -eq 0 ] || fail "$run: fp-check"
done
unset FP_EXTRA_PREFS
# outbound: the official needs its own baseline for every new version (ECH outer SNI etc. show up only on some
# cold starts), so official x3 and self x2, alternating
for l in official-a self-a official-b self-b official-c; do
  echo "@@ $(date +%T) 9378 ${l%-*} outbound $l"; waitidle || { fail "outbound $l: 9377 never idle"; continue; }
  ./run9378.sh start "${l%-*}" "$l" | cut -c1-400; ./outbound-mac.sh "$l"
done
echo "@@ $(date +%T) 9378 up for smoke"; ./run9378.sh start self smoke | cut -c1-300
( sleep 1500; ./run9378.sh stop; pkill -f 'http.server 9395' ) > autostop.log 2>&1 < /dev/null &
echo "@@ $(date +%T) done"
if [ ${#FAILS[@]} -eq 0 ]; then echo "VERIFY-ALL: PASS (fingerprint gate; outbound lists are for review)"
else echo "VERIFY-ALL: FAIL (${#FAILS[@]}): ${FAILS[*]}"; exit 1; fi
