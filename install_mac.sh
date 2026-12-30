#!/bin/bash
# Фоновый запуск бота на Mac: стартует при входе в систему, сам перезапускается, окно Терминала не нужно.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
PY="$DIR/venv/bin/python3"
LABEL="com.phonesbot"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

[ -x "$PY" ] || { echo "❌ Не найден $PY — сначала создайте venv и поставьте зависимости (см. README)."; exit 1; }
[ -s "$DIR/token.txt" ] || { echo "❌ Нет файла token.txt рядом с bot.py"; exit 1; }
if pgrep -f "python3 bot.py" >/dev/null; then
  echo "❌ Бот уже запущен вручную (в Терминале). Остановите его (Ctrl+C) и запустите этот скрипт снова."; exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/caffeinate</string><string>-i</string><string>$PY</string><string>bot.py</string>
  </array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>EnvironmentVariables</key><dict>
    <key>SOURCE</key><string>browser</string>
    <key>PATH</key><string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$DIR/bot.log</string>
  <key>StandardErrorPath</key><string>$DIR/bot.log</string>
</dict></plist>
PL

: > "$DIR/bot.log"
chmod 600 "$DIR/token.txt" "$DIR/bot.log"; chmod 700 "$DIR"      # читать может только ваш пользователь
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl kickstart -k "gui/$(id -u)/$LABEL"
sleep 6
echo "✅ Бот запущен в фоне. Последние строки журнала:"
tail -n 8 "$DIR/bot.log"
echo
echo "Журнал:        tail -f $DIR/bot.log"
echo "Остановить:    ./uninstall_mac.sh"
