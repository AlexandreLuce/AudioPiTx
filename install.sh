#!/bin/bash
# Installation et mise à jour du transmetteur VBAN sur Raspberry Pi (Raspberry Pi OS Lite).
# Relancer ce script après un « git pull » met à jour l'émetteur et la page web ; les réglages
# (/etc/default/vban-emitter, /etc/default/vban-eq) sont conservés.
set -e
[ "$(id -u)" = 0 ] || { echo "Lancer avec sudo"; exit 1; }
cd "$(dirname "$0")"

# 1. Dépendances (seulement si elles manquent)
PKGS="build-essential libasound2-dev alsa-utils device-tree-compiler python3"
dpkg -s $PKGS >/dev/null 2>&1 || { apt-get update; apt-get install -y $PKGS; }

# 2. Émetteur vban_send (capture ALSA + égaliseur + VBAN)
gcc -O2 -Wall -o /tmp/vban_send emitter/vban_send.c -lasound -lm
install -m 755 /tmp/vban_send /usr/local/bin/vban_send
rm -f /tmp/vban_send

# 3. Overlay I2S (mode « carte maître »)
BOOT=/boot/firmware; [ -d $BOOT/overlays ] || BOOT=/boot
dtc -@ -I dts -O dtb -o $BOOT/overlays/i2s-adc-slave.dtbo i2s-adc-slave.dts
grep -q '^dtparam=i2s=on' $BOOT/config.txt || echo 'dtparam=i2s=on' >> $BOOT/config.txt
grep -q 'i2s-adc' $BOOT/config.txt || echo 'dtoverlay=i2s-adc-slave' >> $BOOT/config.txt
# désactive l'audio jack/HDMI intégré pour que la carte I2S soit seule
sed -i 's/^dtparam=audio=on/#dtparam=audio=on/' $BOOT/config.txt

# 4. Configuration (jamais écrasée)
[ -f /etc/default/vban-emitter ] || cp vban-emitter.conf /etc/default/vban-emitter
[ -f /etc/default/vban-eq ] || cp vban-eq.conf /etc/default/vban-eq

# 5. Ancienne version (vban_emitter + dsnoop) : la carte est maintenant lue directement
if grep -qs "Généré par vban-web" /etc/asound.conf; then
    rm -f /etc/asound.conf
    [ -f /etc/asound.conf.avant-vban ] && mv /etc/asound.conf.avant-vban /etc/asound.conf
    echo "Ancien /etc/asound.conf (dsnoop) retiré."
fi

# 6. Services et page web (port 8080)
install -d /opt/vban-web
install -m 644 web/vban_web.py web/index.html /opt/vban-web/
cp vban-emitter.service vban-web.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable vban-emitter vban-web
systemctl restart vban-emitter vban-web

echo
echo "OK. Première installation : redémarrez (sudo reboot)."
echo "Page web : http://$(hostname -I | cut -d' ' -f1):8080"
