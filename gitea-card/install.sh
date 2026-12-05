#!/usr/bin/env bash
# Installs the stats card as a systemd user service (runs once after login).
set -euo pipefail
cd "$(dirname "$0")"

install -Dm755 gitea-card.py "$HOME/.local/bin/gitea-card.py"
install -Dm644 gitea-card.service "$HOME/.config/systemd/user/gitea-card.service"

# Snake renderer: bundle our entry against a pinned Platane/snk release (kept local, not in this repo)
SNK_TAG=v3.5.0
SHARE="$HOME/.local/share/gitea-card"
SNK="$SHARE/snk-$SNK_TAG"
if [[ ! -d "$SNK" ]]; then
  git -c advice.detachedHead=false clone -q --depth 1 --branch "$SNK_TAG" https://github.com/Platane/snk.git "$SNK"
fi
cp snake/entry.ts "$SNK/packages/generate-snake-animation/_gitea_card_entry.ts"
P="$SNK/packages"
npx --yes esbuild@0.27 "$P/generate-snake-animation/_gitea_card_entry.ts" \
  --bundle --platform=node --format=esm --log-level=warning \
  --alias:@snk/solver="$P/solver" --alias:@snk/svg-creator="$P/svg-creator" --alias:@snk/types="$P/types" \
  --outfile="$SHARE/snake.mjs"

if [[ ! -f "$HOME/.config/gitea-card/config.env" ]]; then
  install -Dm600 config.env.example "$HOME/.config/gitea-card/config.env"
  echo "→ Fill in ~/.config/gitea-card/config.env and run install.sh again."
  exit 0
fi

systemctl --user daemon-reload
systemctl --user enable gitea-card.service
echo "Installed. Test it once with:"
echo "  systemctl --user start gitea-card && journalctl --user -u gitea-card -n 20"
