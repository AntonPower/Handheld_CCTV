#!/bin/sh
# Beim Start: ist nach 40 s kein WLAN verbunden, eigenen Hotspot "Handheld-CCTV" öffnen.
WIFI=$(nmcli -t -f DEVICE,TYPE device | awk -F: '$2=="wifi"{print $1; exit}')
[ -z "$WIFI" ] && exit 0
i=0
while [ $i -lt 40 ]; do
  nmcli -t -f DEVICE,STATE device | grep -q "^$WIFI:connected" && exit 0
  sleep 1; i=$((i+1))
done
# WLAN-Liste merken, damit die Webseite sie im Hotspot-Modus anzeigen kann
nmcli device wifi rescan ifname "$WIFI" >/dev/null 2>&1; sleep 4
nmcli connection up Handheld-Hotspot
