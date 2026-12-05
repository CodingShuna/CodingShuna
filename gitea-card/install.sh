#!/usr/bin/env bash
# Installiert die Gitea-Karte als systemd-User-Service (läuft einmal nach dem Einloggen).
set -euo pipefail
cd "$(dirname "$0")"

install -Dm755 gitea-card.py "$HOME/.local/bin/gitea-card.py"
install -Dm644 gitea-card.service "$HOME/.config/systemd/user/gitea-card.service"

if [[ ! -f "$HOME/.config/gitea-card/config.env" ]]; then
  install -Dm600 config.env.example "$HOME/.config/gitea-card/config.env"
  echo "→ Bitte ~/.config/gitea-card/config.env ausfüllen und install.sh nochmal starten."
  exit 0
fi

systemctl --user daemon-reload
systemctl --user enable gitea-card.service
echo "Installiert. Jetzt einmal testen mit:"
echo "  systemctl --user start gitea-card && journalctl --user -u gitea-card -n 20"
