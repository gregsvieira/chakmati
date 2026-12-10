#!/usr/bin/env bash
# Sets up and runs the local OpenWA server (https://openwa.dev) that Chakmati uses to talk to WhatsApp Web.
#
#   scripts/openwa.sh setup      install OpenWA (+ its own Node.js) into ~/.chakmati-agent/openwa and create an API key
#   scripts/openwa.sh start      start it with a VISIBLE browser window: scan the QR on first use
#   scripts/openwa.sh start-bg   start it without a window (only after the first login was saved)
#   scripts/openwa.sh stop | status | logs | config
#
# WARNING: OpenWA automates WhatsApp Web. WhatsApp's terms do not allow this and the linked number can be banned.
# Use a secondary number, keep volumes low, and never leave it exposed beyond 127.0.0.1.
#
# Why the odd steps in `setup` (each one was needed on a real machine):
#  * private npm cache: ~/.npm may hold root-owned files from an old `sudo npm`, which makes `npx` fail with EACCES;
#  * `overrides`: OpenWA 5.1.0 pins effect@4.0.0-beta.100, but npm hoists a stable 4.0.x for one sub-package and the
#    app crashes with ERR_MODULE_NOT_FOUND; both packages are pinned to the same beta;
#  * a local `node@22`: OpenWA needs Node >= 22.21.1 (22.14 lacks zlib.createZstdDecompress). The system Node is NOT touched
#    (other projects may pin an exact Node version).
set -euo pipefail

# The data folder was ~/.chakmati-agent: it is moved (not copied) to ~/.chakmati-agent, and the WhatsApp session folder is renamed with it, so a login that was already made is kept.
OLD_HOME="$HOME/.lite-agent"; NEW_HOME="$HOME/.chakmati-agent"
if [ -d "$OLD_HOME" ] && [ ! -e "$NEW_HOME" ]; then
  mv "$OLD_HOME" "$NEW_HOME"
  for d in "$NEW_HOME/openwa/run" "$NEW_HOME"/openwa/session-backup-*; do
    if [ -d "$d/_IGNORE_lite-agent" ] && [ ! -e "$d/_IGNORE_chakmati-agent" ]; then mv "$d/_IGNORE_lite-agent" "$d/_IGNORE_chakmati-agent"; fi
  done
fi
DIR="${CHAKMATI_OPENWA_HOME:-${LITEAGENT_OPENWA_HOME:-$HOME/.chakmati-agent/openwa}}"
PORT="${CHAKMATI_OPENWA_PORT:-${LITEAGENT_OPENWA_PORT:-8081}}"
SESSION="${CHAKMATI_OPENWA_SESSION:-${LITEAGENT_OPENWA_SESSION:-chakmati-agent}}"
OPENWA_VERSION="5.1.0"
EFFECT_VERSION="4.0.0-beta.100"
BIN="$DIR/node_modules/.bin"

# The browser's options live in $DIR/run/wa.config.json (created on the first start; older installs get the missing options added, the rest is kept).
#  * authTimeout: OpenWA gives up 60 s after launch if nobody scanned the QR (fatal error); 15 min is plenty
#  * chromiumArgs: a small window, enough for the QR; and --disable-features=OmniboxEverywhere: Chrome for Testing 156+ puts a search icon in the macOS
#    menu bar for EVERY browser it starts, even a headless one, and that icon has no window to open ("Settings..." does nothing); it stays as long as the browser lives
ensure_config() {
  mkdir -p "$DIR/run"
  CONFIG_FILE="$DIR/run/wa.config.json" python3 - <<'END_OF_PYTHON'
import json, os, sys
path = os.environ["CONFIG_FILE"]
OPTIONS = ["--disable-features=OmniboxEverywhere"]
fresh = not os.path.exists(path)
if fresh:
    config = {"authTimeout": 900, "qrTimeout": 900, "chromiumArgs": ["--window-size=470,760", "--window-position=80,60"]}
else:
    try:
        config = json.load(open(path, encoding="utf-8"))
        assert isinstance(config, dict)
    except (ValueError, AssertionError, OSError):
        print(f"warning: {path} is not valid JSON: left as it is", file=sys.stderr)
        sys.exit(0)
args = config.get("chromiumArgs")
args = args if isinstance(args, list) else []
missing = [o for o in OPTIONS if o not in args]
if fresh or missing or "chromiumArgs" not in config:
    config["chromiumArgs"] = args + missing
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(config, handle)
        handle.write("\n")
END_OF_PYTHON
}

run_cmd() {  # $1 = extra flags
  [ -x "$BIN/wa-automate" ] || { echo "OpenWA is not installed: run '$0 setup' first" >&2; exit 1; }
  if curl -s -m 2 -o /dev/null "http://127.0.0.1:$PORT/health"; then echo "already running on :$PORT"; exit 0; fi
  mkdir -p "$DIR/run" && cd "$DIR/run"
  ensure_config
  # shellcheck disable=SC2086
  PATH="$BIN:$PATH" nohup "$BIN/wa-automate" --session-id "$SESSION" --host 127.0.0.1 --port "$PORT" \
      --api-key "$(cat "$DIR/api_key.txt")" --config "$DIR/run/wa.config.json" $1 > "$DIR/openwa.log" 2>&1 &
  echo "started (pid $!). Waiting for it to be ready..."
  for _ in $(seq 1 40); do
    sleep 3
    state=$(curl -s -m 2 "http://127.0.0.1:$PORT/health" | python3 -c 'import sys,json;h=json.load(sys.stdin);print(h["session"]["state"])' 2>/dev/null || echo down)
    echo "  state: $state"
    [ "$state" = "READY" ] && { echo "WhatsApp is linked and ready."; exit 0; }
  done
  echo "Not ready yet. If a window shows a QR code: WhatsApp > Linked devices > Link a device. See '$0 logs'." >&2
}

case "${1:-}" in
  setup)
    command -v node >/dev/null && command -v npm >/dev/null || { echo "Node.js and npm are required" >&2; exit 1; }
    mkdir -p "$DIR" && cd "$DIR"
    export npm_config_cache="$HOME/.chakmati-agent/npm-cache"
    [ -f package.json ] || npm init -y >/dev/null
    node -e '
      const fs = require("fs"); const p = JSON.parse(fs.readFileSync("package.json"));
      p.dependencies = { ...p.dependencies, "effect": process.argv[1] };
      p.overrides = { "effect": process.argv[1], "@effect/platform-node-shared": process.argv[1] };
      fs.writeFileSync("package.json", JSON.stringify(p, null, 2));' "$EFFECT_VERSION"
    npm install "@open-wa/wa-automate@$OPENWA_VERSION" node@22 --no-audit --no-fund
    if [ ! -f api_key.txt ]; then
      python3 -c 'import secrets;print(secrets.token_urlsafe(24))' > api_key.txt; chmod 600 api_key.txt
    fi
    echo "Installed. Local Node: $("$BIN/node" --version). Next: $0 start"
    ;;
  start)    run_cmd "--headful --qr-timeout 900" ;;
  start-bg) run_cmd "" ;;
  config)   ensure_config ;;   # only writes the browser options (what start does first); used by the tests
  stop)
    pkill -f "wa-automate" || { echo "was not running"; exit 0; }
    # SIGTERM is not always enough (a leftover process keeps the port and a later start says "already running")
    for _ in 1 2 3 4 5 6; do pgrep -f "wa-automate" >/dev/null || break; sleep 1; done
    pgrep -f "wa-automate" >/dev/null && { pkill -9 -f "wa-automate"; sleep 1; }
    echo "stopped" ;;
  status)   curl -s -m 3 "http://127.0.0.1:$PORT/health" | python3 -c 'import sys,json;h=json.load(sys.stdin);print("connected:",h["connected"],"| state:",h["session"]["state"])' 2>/dev/null || echo "not running" ;;
  logs)     tail -n 40 "$DIR/openwa.log" ;;
  *)        sed -n '2,10p' "$0"; exit 2 ;;
esac
