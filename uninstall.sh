#!/bin/bash
# Stops and removes the PS5 stock checker LaunchAgent.
LABEL="com.ps5-stock-alert"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
echo "Uninstalled PS5 stock checker."
