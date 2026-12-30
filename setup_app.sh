#!/bin/bash
# Скачивает cloudflared (бесплатный туннель Cloudflare) для мини-приложения и перезапускает бота.
set -e
cd "$(dirname "$0")"
case "$(uname -m)" in arm64) A=arm64;; *) A=amd64;; esac
curl -fL "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-darwin-$A.tgz" -o cloudflared.tgz
tar -xzf cloudflared.tgz && rm cloudflared.tgz
chmod +x cloudflared
./cloudflared --version
if launchctl print "gui/$(id -u)/com.phonesbot" >/dev/null 2>&1; then
  launchctl kickstart -k "gui/$(id -u)/com.phonesbot"
  sleep 20; tail -n 6 bot.log
else
  echo "Бот не установлен как служба — запустите ./install_mac.sh"
fi
