#!/bin/sh
# Install from the extracted offline bundle, as the recorder account.
set -eu
start=--now
case "${1:-}" in
    --prepare-only) start= ;;
    '') ;;
    *) echo "Usage: install.sh [--prepare-only]" >&2; exit 2 ;;
esac
cd "$(dirname "$0")"
user=$(id -un)
kit="$HOME/birdnet-pi-test"
oled=/opt/birdnet-oled
test "$HOME" = "/home/$user"
test "$(dpkg --print-architecture)" = arm64
test -x "$kit/bin/birdnet-go"
test -f "$kit/retention.py"
sha256sum --quiet -c SHA256SUMS
# Check ownership and free space before installing peripheral components. The
# policy only stages the next boot; active swap is never changed here.
sudo python3 memory_policy.py plan >/dev/null

set --
for deb in debs/*.deb; do
    pkg=$(dpkg-deb -f "$deb" Package)
    version=$(dpkg-deb -f "$deb" Version)
    installed=$(dpkg-query -W -f='${db:Status-Status} ${Version}' "$pkg" 2>/dev/null || true)
    case "$installed" in
        installed\ *) dpkg --compare-versions "${installed#installed }" ge "$version" && continue ;;
    esac
    set -- "$@" "$deb"
done
if [ "$#" -gt 0 ]; then
    sudo env DEBIAN_FRONTEND=noninteractive dpkg -i "$@"
fi
sudo install -d "$oled"
sudo tar --no-same-owner -mxzf birdnet-oled.tar.gz -C /opt
if [ ! -x "$oled/venv/bin/python" ]; then
    sudo python3 -m venv --system-site-packages "$oled/venv"
fi
sudo "$oled/venv/bin/python" -m pip install --disable-pip-version-check --no-cache-dir --no-index \
    --find-links "$PWD/wheels" adafruit-circuitpython-ssd1305==1.4.6 gpiod==2.3.0
"$oled/venv/bin/python" -c 'import adafruit_ssd1305, board, busio, digitalio, numpy, PIL'

install -d "$kit/codec-zero"
mkdir -p "$HOME/.local/share/bird-atlas/clips"
install -m 644 auto_capture.py recorder_config.py recorder_lifecycle.py "$kit/"
install -m 644 portal_presence.py "$kit/"
install -m 644 codec-zero/* "$kit/codec-zero/"
sudo install -m 644 "$oled/station-oled/birdnet-oled@.service" units/bird-atlas-* /etc/systemd/system/
cfg=/etc/birdnet-oled.conf
if ! sudo test -e "$cfg"; then
    sed "s|/home/birdnet/|$HOME/|g" "$oled/station-oled/birdnet-oled.conf.example" | sudo tee "$cfg" >/dev/null
fi
for setting in "DATABASE=$HOME/.local/share/bird-atlas/observations.db" "CLIPS=$HOME/.local/share/bird-atlas/clips"; do
    if ! grep -Fxq "$setting" "$cfg"; then
        echo "Existing $cfg has different storage settings. Align it with $setting before starting the services." >&2
        exit 1
    fi
done
sudo install -d "/etc/systemd/system/birdnet-oled@$user.service.d"
printf '[Service]\nEnvironment=BIRD_ATLAS_CAPTURE_CARD_FILE=/run/bird-atlas-recorder-%s/card\n' "$user" |
    sudo tee "/etc/systemd/system/birdnet-oled@$user.service.d/50-atlas-recorder.conf" >/dev/null
printf 'ACTION=="add", SUBSYSTEM=="sound", KERNEL=="pcmC*D*c", TAG+="systemd", ENV{SYSTEMD_READY}="1", ENV{SYSTEMD_WANTS}+="bird-atlas-capture-refresh@%s.service"\n' "$user" |
    sudo tee /etc/udev/rules.d/80-bird-atlas-capture.rules >/dev/null
sudo udevadm control --reload

sudo cp -n /boot/firmware/config.txt /boot/firmware/config.txt.before-atlas-i2c
sudo raspi-config nonint do_i2c 0
if [ ! -e /sys/bus/i2c/devices/i2c-1 ]; then sudo dtparam i2c_arm=on; fi
sudo /usr/sbin/modprobe i2c-dev
sudo systemctl daemon-reload
memory_backup="$HOME/.local/share/bird-atlas-site/backups/memory-before-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$(dirname "$memory_backup")"
sudo python3 memory_policy.py install --backup "$memory_backup"
priority_backup="$HOME/.local/share/bird-atlas-site/backups/portal-priority-before-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$(dirname "$priority_backup")"
sudo python3 portal_priority.py install --user "$user" --source "$PWD" --backup "$priority_backup"
thermal_backup="$HOME/.local/share/bird-atlas-site/backups/thermal-before-$(date -u +%Y%m%dT%H%M%SZ)"
sudo python3 thermal_control.py install --user "$user" --source "$PWD" --backup "$thermal_backup"
# The atlas website runs as a user service on this headless station.
if systemctl --user is-enabled --quiet bird-atlas-settings.service; then
    sudo loginctl enable-linger "$user"
fi
sudo systemctl enable $start "bird-atlas-recorder@$user.service" "birdnet-oled@$user.service" "bird-atlas-retention@$user.timer"
