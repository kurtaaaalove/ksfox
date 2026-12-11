#!/bin/bash
# start|stop the 9378 TEST instance of ~/ksfox (never touches the launchd 9377 one).
# usage: run9378.sh start <self|official> [label]   |   run9378.sh stop
# start: points the test HOME's camoufox cache at the chosen Camoufox.app, MOZ_LOG host resolution to a file.
# The engines are the ones setup-engine.sh recorded in $TH/engine-<self|official>; none recorded = refuse to start.
set -uo pipefail
TH=$HOME/engines/ksfox-test-home; ST=$HOME/engines/ksfox-test-state
C=$TH/Library/Caches/camoufox; PIDF=$ST/ksfox.pid
# bind ONLY the Tailscale IP, never 0.0.0.0: the Mac mini sits on a home LAN with the macOS firewall off
TSIP=${KSFOX_TEST_IP:-100.106.157.19}
stop() {
  [ -f "$PIDF" ] && kill "$(cat "$PIDF")" 2>/dev/null
  for i in $(seq 1 40); do lsof -nP -iTCP:9378 -sTCP:LISTEN >/dev/null 2>&1 || break; sleep 0.5; done
  # the test instance's browser runs with TMPDIR=$ST/tmp -> its profile path contains $ST; kill leftovers only
  pkill -f "$ST/tmp" 2>/dev/null; rm -f "$PIDF"; echo stopped
}
case "${1:-}" in
  stop) stop ;;
  start)
    stop >/dev/null
    case "$2" in self|official) ;; *) echo "self|official"; exit 2 ;; esac
    E=$(cat "$TH/engine-$2" 2>/dev/null); APP=$E/Camoufox.app
    [ -n "$E" ] && [ -x "$APP/Contents/MacOS/camoufox" ] && [ -s "$E/version.json" ] ||
      { echo "no $2 engine recorded in $TH/engine-$2: run setup-engine.sh <zip> <sha256> $2 first"; exit 1; }
    L=${3:-$2}; mkdir -p "$ST/profiles" "$ST/tmp" "$ST/logs" "$C"; ln -sfn "$APP" "$C/Camoufox.app"; cp "$E/version.json" "$C/version.json"
    rm -rf "$ST/tmp/"* "$ST/profiles/"*
    cd "$HOME/ksfox" || exit 1
    ( exec env -i HOME="$TH" PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin NODE_ENV=production \
        KSFOX_HOST="$TSIP" KSFOX_PORT=9378 KSFOX_ALLOWED_HOSTS=100.106.157.19,127.0.0.1,localhost \
        KSFOX_HOME="$ST" KSFOX_PROFILES_DIR="$ST/profiles" KSFOX_LOG="$ST/logs/requests.log" TMPDIR="$ST/tmp/" \
        MOZ_LOG="nsHostResolver:3,timestamp" MOZ_LOG_FILE="$ST/logs/moz-$L.log" \
        /opt/homebrew/bin/node src/server.js ) > "$ST/logs/ksfox-$L.log" 2>&1 < /dev/null &
    echo $! > "$PIDF"
    for i in $(seq 1 40); do curl -s -m2 http://$TSIP:9378/health >/dev/null && break; sleep 0.5; done
    curl -s -m5 http://$TSIP:9378/health; echo; echo "app=$(readlink "$C/Camoufox.app")" ;;
  *) echo "usage: $0 start <self|official> [label] | stop"; exit 2 ;;
esac
