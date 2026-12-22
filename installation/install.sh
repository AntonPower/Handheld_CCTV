#!/bin/bash
# Handheld-CCTV auf einem frischen Raspberry Pi OS Lite (32 Bit, trixie) einrichten.
# Aufruf im Projektordner auf dem Pi:  sudo bash installation/install.sh
# Der Benutzer auf dem Pi muss "admin" heißen (steht so in Diensten und Pfaden).
set -e
if [ "$(id -u)" -ne 0 ]; then echo "Bitte mit sudo starten"; exit 1; fi
id admin >/dev/null 2>&1 || { echo "Der Benutzer 'admin' fehlt"; exit 1; }
HIER=$(cd "$(dirname "$0")/.." && pwd)
CFG=/boot/firmware/config.txt
CMD=/boot/firmware/cmdline.txt
TREIBER=/boot/firmware/overlays/waveshare35a.dtbo

if [ ! -e "$TREIBER" ]; then
  echo "Display-Treiber fehlt: $TREIBER"
  echo "Bitte zuerst installieren, siehe README, Abschnitt Installation."
  exit 1
fi

HOTSPOT_PW=${HOTSPOT_PW:-}
while [ "${#HOTSPOT_PW}" -lt 8 ]; do
  read -rsp "Eigenes Passwort für den Hotspot (mindestens 8 Zeichen): " HOTSPOT_PW; echo
done

echo "== Pakete"
apt-get update
apt-get install -y --no-install-recommends \
  v4l-utils alsa-utils fonts-dejavu-core avahi-daemon \
  gstreamer1.0-tools gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad gstreamer1.0-alsa \
  python3-gi gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 \
  python3-pygame python3-numpy python3-evdev python3-pil \
  python3-gpiozero python3-lgpio \
  dnsmasq-base nftables

echo "== Programm"
install -d -o admin -g admin /home/admin/cctv /home/admin/aufnahmen
install -o admin -g admin -m 644 "$HIER/programm/kamera.py" "$HIER/programm/web.py" /home/admin/cctv/
install -o admin -g admin -m 755 "$HIER/programm/hotspot.sh" /home/admin/cctv/
usermod -aG video,audio,input,gpio,render admin

echo "== Display einschalten"
cp -n "$CFG" "$CFG.orig" || true
sed -i '/# >>> handheld-cctv/,/# <<< handheld-cctv/d' "$CFG"
cat >> "$CFG" <<'CONF'
# >>> handheld-cctv
[all]
dtparam=spi=on
dtoverlay=waveshare35a,rotate=90
disable_splash=1
# Pin 37 (GPIO 26) dauerhaft 3,3 V: Strom für das Mikrofonmodul MAX9814
gpio=26=op,dh
# <<< handheld-cctv
CONF
cp -n "$CMD" "$CMD.orig" || true
grep -q "loglevel=3" "$CMD" || sed -i '1 s/$/ quiet loglevel=3/' "$CMD"
grep -q "cpufreq.default_governor" "$CMD" || sed -i '1 s/$/ cpufreq.default_governor=performance/' "$CMD"
systemctl disable getty@tty1.service || true

echo "== Rechte: Ausschalten und WLAN verwalten"
echo "admin ALL=(root) NOPASSWD: /usr/sbin/poweroff" > /etc/sudoers.d/kamera-poweroff
echo "admin ALL=(root) NOPASSWD: /usr/bin/nmcli" > /etc/sudoers.d/kamera-nmcli
chmod 440 /etc/sudoers.d/kamera-poweroff /etc/sudoers.d/kamera-nmcli
visudo -c -q

echo "== Hotspot"
nmcli connection delete Handheld-Hotspot >/dev/null 2>&1 || true
nmcli connection add type wifi con-name Handheld-Hotspot autoconnect no ssid Handheld-CCTV \
  802-11-wireless.mode ap 802-11-wireless.band bg 802-11-wireless.powersave 2 \
  ipv4.method shared ipv4.addresses 10.42.0.1/24 \
  wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$HOTSPOT_PW"

echo "== Dienste"
install -m 644 "$HIER"/installation/dienste/*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable kamera.service kamera-web.service kamera-hotspot.service

echo
echo "Fertig. Jetzt neu starten: sudo reboot"
echo "Beim ersten Start die drei Kreuze auf dem Display antippen (Touch-Kalibrierung)."
