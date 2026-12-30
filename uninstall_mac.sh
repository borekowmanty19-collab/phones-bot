#!/bin/bash
# Остановить фоновый бот и убрать автозапуск.
LABEL="com.phonesbot"; PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
rm -f "$PLIST"
echo "✅ Фоновый бот остановлен, автозапуск убран."
