#!/bin/bash
# Installs a macOS LaunchAgent that runs the PS5 stock checker every N seconds
# (default 300 = 5 min) while you're logged in. Re-run to change the interval.
#   ./install.sh          # every 5 minutes
#   ./install.sh 180      # every 3 minutes
set -euo pipefail

INTERVAL="${1:-300}"
if [ "$INTERVAL" -lt 120 ]; then echo "Interval must be >= 120 seconds"; exit 1; fi

DIR="$(cd "$(dirname "$0")" && pwd)"
LABEL="com.ps5-stock-alert"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PY="$(command -v python3)"
mkdir -p "$DIR/logs" "$HOME/Library/LaunchAgents"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY</string>
    <string>$DIR/ps5_stock_alert.py</string>
  </array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>StartInterval</key><integer>$INTERVAL</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$DIR/logs/checker.log</string>
  <key>StandardErrorPath</key><string>$DIR/logs/checker.log</string>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Installed: checks every ${INTERVAL}s. Log: $DIR/logs/checker.log"
echo "Stop with: $DIR/uninstall.sh"
