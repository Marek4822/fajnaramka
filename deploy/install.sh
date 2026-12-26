#!/bin/bash
# One-time setup on the Raspberry Pi:  ./deploy/install.sh
set -euo pipefail
if [ "$(id -u)" = 0 ]; then echo "Run this without sudo; it asks when needed."; exit 1; fi
root="$(cd "$(dirname "$0")/.." && pwd)"
if [[ "$root" =~ [[:space:]] ]]; then echo "Please use a folder without spaces."; exit 1; fi

echo "== System packages"
sudo apt-get update
sudo apt-get install -y git python3-venv python3-pip python3-pil python3-flask python3-waitress \
    python3-spidev python3-gpiozero python3-lgpio fonts-dejavu-core gcc libc6-dev

echo "== SPI and permissions"
sudo raspi-config nonint do_spi 0
sudo usermod -aG spi,gpio "$USER"

echo "== Python environment"
python3 -m venv --system-site-packages "$root/.venv"

echo "== Service"
sudo tee /etc/systemd/system/fajnaramka.service >/dev/null <<UNIT
[Unit]
Description=fajnaramka e-ink frame
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=0

[Service]
User=$USER
WorkingDirectory=$root
Environment=LG_WD=/tmp PYTHONUNBUFFERED=1
ExecStart=/bin/bash $root/deploy/start.sh
Restart=always
RestartSec=3
# A running refresh gets time to finish.
TimeoutStopSec=120
KillMode=mixed

[Install]
WantedBy=multi-user.target
UNIT
# Lets the website's Reboot and Shut down buttons work, and nothing else.
rule="$(mktemp)"
echo "$USER ALL=(root) NOPASSWD: /usr/bin/systemctl reboot, /usr/bin/systemctl poweroff" > "$rule"
sudo visudo -cf "$rule" >/dev/null
sudo install -m 440 -o root -g root "$rule" /etc/sudoers.d/fajnaramka
rm -f "$rule"
sudo systemctl daemon-reload
sudo systemctl enable fajnaramka
sudo systemctl restart fajnaramka

echo
echo "Done. Open http://$(hostname).local:8080"
[ -e /dev/spidev0.0 ] || echo "SPI was just switched on: please reboot once (sudo reboot)."
