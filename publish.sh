#!/bin/bash
# "Publish" = rebuild the frontend and restart the always-on backend service so
# the desktop app (and http://localhost:8000) immediately reflect code changes.
# After running this, just hit Cmd-R in the desktop app.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"

echo "==> Building frontend…"
cd "$HERE/frontend"
npm run build

echo "==> Restarting backend service…"
launchctl kickstart -k "gui/$(id -u)/com.robinhood.tradingengine" 2>/dev/null || {
  echo "   (service not loaded — loading it)"
  launchctl load "$HOME/Library/LaunchAgents/com.robinhood.tradingengine.plist"
}

echo "==> Published. Reload the desktop app (Cmd-R)."
