#!/usr/bin/env bash
# Installs the stats card as a systemd user service (runs once after login).
set -euo pipefail
cd "$(dirname "$0")"

install -Dm755 gitea-card.py "$HOME/.local/bin/gitea-card.py"
install -Dm644 gitea-card.service "$HOME/.config/systemd/user/gitea-card.service"

if [[ ! -f "$HOME/.config/gitea-card/config.env" ]]; then
  install -Dm600 config.env.example "$HOME/.config/gitea-card/config.env"
  echo "→ Fill in ~/.config/gitea-card/config.env and run install.sh again."
  exit 0
fi

systemctl --user daemon-reload
systemctl --user enable gitea-card.service
echo "Installed. Test it once with:"
echo "  systemctl --user start gitea-card && journalctl --user -u gitea-card -n 20"
