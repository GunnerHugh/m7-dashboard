#!/bin/bash
# macOS / Bash 3.2+. Run: chmod +x start.sh && ./start.sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
PYTHON="${PYTHON_BIN:-python3}"
CHROME="${CHROME_BIN:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
if [ "$(uname -s)" != "Darwin" ]; then
  echo "이 실행기는 macOS 전용입니다. 다른 OS에서는 python3 server.py를 사용하세요." >&2
  exit 1
fi
"$PYTHON" -c 'import sys; assert sys.version_info >= (3,9), "Python 3.9 이상 필요"'
if [ ! -x "$CHROME" ]; then echo "Chrome 경로를 확인하세요: $CHROME" >&2; exit 1; fi
if [ ! -f config.json ]; then cp config.example.json config.json; chmod 600 config.json; fi
mkdir -p .run
if ! mkdir .run/launcher.lock 2>/dev/null; then
  echo "이미 실행 중이거나 이전 잠금이 남아 있습니다. README의 종료/재시작 절차를 확인하세요." >&2
  exit 1
fi
echo $$ > .run/launcher.lock/pid
fetch_pid=""; server_pid=""; kiosk_pid=""
cleanup() {
  trap - EXIT INT TERM
  if [ -n "$kiosk_pid" ]; then
    # caffeinate owns only this dedicated Chrome instance.
    /usr/bin/pkill -TERM -P "$kiosk_pid" 2>/dev/null || true
    kill "$kiosk_pid" 2>/dev/null || true
  fi
  for child in "$fetch_pid" "$server_pid"; do
    if [ -n "$child" ]; then kill "$child" 2>/dev/null || true; fi
  done
  wait 2>/dev/null || true
  rm -f .run/launcher.lock/pid
  rmdir .run/launcher.lock 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
URL="$("$PYTHON" -c 'from fetch_data import config; c=config().get("server",{}); h=c.get("host","127.0.0.1"); h="127.0.0.1" if h=="0.0.0.0" else h; print("http://%s:%s" % (h,c.get("port",8000)))')"
# Refuse to attach the kiosk to another process already using this address.
"$PYTHON" -c 'import socket; from fetch_data import config; c=config().get("server",{}); s=socket.socket(); s.bind((c.get("host","127.0.0.1"),int(c.get("port",8000)))); s.close()'
"$PYTHON" -u fetch_data.py --loop >> .run/fetch.log 2>&1 & fetch_pid=$!
"$PYTHON" -u server.py >> .run/server.log 2>&1 & server_pid=$!
ready=0
for attempt in 1 2 3 4 5 6 7 8 9 10; do
  if ! kill -0 "$server_pid" 2>/dev/null; then echo "서버 시작 실패: .run/server.log" >&2; exit 1; fi
  if "$PYTHON" -c 'import json,sys,urllib.request; r=json.load(urllib.request.urlopen(sys.argv[1]+"/api/health",timeout=1)); assert r.get("service")=="m7-dashboard"' "$URL" 2>/dev/null; then ready=1; break; fi
  sleep 1
done
if [ "$ready" != 1 ]; then echo "서버 준비 시간 초과" >&2; exit 1; fi
echo "M7 Dashboard: $URL · 종료: 이 터미널에서 Ctrl+C 또는 Chrome에서 Command+Q"
/usr/bin/caffeinate -dimsu "$CHROME" \
  --user-data-dir="$PWD/.run/chrome-profile" \
  --kiosk --disable-infobars --noerrdialogs --disable-session-crashed-bubble \
  --no-first-run --no-default-browser-check "$URL" & kiosk_pid=$!
wait "$kiosk_pid"
