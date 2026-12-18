#!/bin/bash
# Installation du transmetteur VBAN sur Raspberry Pi (Raspberry Pi OS Lite)
set -e
[ "$(id -u)" = 0 ] || { echo "Lancer avec sudo"; exit 1; }
cd "$(dirname "$0")"

apt-get update
apt-get install -y git build-essential autoconf automake libasound2-dev alsa-utils device-tree-compiler python3

# 1. Compilation de vban_emitter (sans pulseaudio/jack)
rm -rf /tmp/vban && git clone --depth 1 https://github.com/quiniouben/vban.git /tmp/vban
# Correctif : en 24 bits, VBAN transporte 3 octets/échantillon, mais vban demande à ALSA du S24_LE
# (4 octets). On demande S24_3LE pour que le 24 bits soit correct.
sed -i 's/return SND_PCM_FORMAT_S24;/return SND_PCM_FORMAT_S24_3LE;/' /tmp/vban/src/common/backend/alsa_backend.c
(cd /tmp/vban && ./autogen.sh && ./configure --disable-pulseaudio --disable-jack && make -j2 && make install)

# 2. Overlay I2S (mode "carte maître")
BOOT=/boot/firmware; [ -d $BOOT/overlays ] || BOOT=/boot
dtc -@ -I dts -O dtb -o $BOOT/overlays/i2s-adc-slave.dtbo i2s-adc-slave.dts
grep -q '^dtparam=i2s=on' $BOOT/config.txt || echo 'dtparam=i2s=on' >> $BOOT/config.txt
grep -q 'i2s-adc' $BOOT/config.txt || echo 'dtoverlay=i2s-adc-slave' >> $BOOT/config.txt
# désactive l'audio jack/HDMI intégré pour que la carte I2S soit seule
sed -i 's/^dtparam=audio=on/#dtparam=audio=on/' $BOOT/config.txt

# 3. Service systemd
[ -f /etc/default/vban-emitter ] || cp vban-emitter.conf /etc/default/vban-emitter
cp vban-emitter.service /etc/systemd/system/
# 4. Page web (config + statut) sur le port 8080
install -d /opt/vban-web
install -m 644 web/vban_web.py web/index.html /opt/vban-web/
cp vban-web.service /etc/systemd/system/

systemctl daemon-reload
systemctl enable vban-emitter vban-web
systemctl restart vban-web

echo
echo "OK. Redémarrez (sudo reboot), puis ouvrez http://$(hostname -I | cut -d' ' -f1):8080 pour régler l'IP de Music Assistant."
