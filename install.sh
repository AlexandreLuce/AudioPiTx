#!/bin/bash
# Installation et mise à jour d'AudioPiTx (émetteur audio réseau VBAN + Sendspin) sur Raspberry Pi (Raspberry Pi OS Lite).
# Relancer ce script après un « git pull » met à jour l'émetteur et la page web ; les réglages
# (/etc/default/audiopitx-emitter, /etc/default/audiopitx-eq, /etc/default/audiopitx-sendspin) sont conservés.
set -e
[ "$(id -u)" = 0 ] || { echo "Lancer avec sudo"; exit 1; }
cd "$(dirname "$0")"

# 0. Migration depuis vban-pi (ancien nom du projet, services vban-*) : réglages, égaliseur en cours,
#    identité Sendspin et environnement Python repris sous les noms audiopitx-*
if [ -e /etc/systemd/system/vban-emitter.service ] || [ -d /opt/vban-web ] || [ -f /etc/default/vban-emitter ]; then
    echo "Migration vban-pi -> AudioPiTx…"
    systemctl disable --now vban-emitter vban-web vban-sendspin 2>/dev/null || true
    for f in emitter eq eq.3bandes sendspin; do
        if [ -f /etc/default/vban-$f ] && [ ! -f /etc/default/audiopitx-$f ]; then
            sed 's#/etc/default/vban-#/etc/default/audiopitx-#; s#vban-pi#AudioPiTx#' /etc/default/vban-$f > /etc/default/audiopitx-$f
            rm -f /etc/default/vban-$f
        fi
    done
    [ -f /dev/shm/vban-eq ] && [ ! -f /dev/shm/audiopitx-eq ] && mv /dev/shm/vban-eq /dev/shm/audiopitx-eq
    [ -d /var/lib/vban-sendspin ] && [ ! -d /var/lib/audiopitx-sendspin ] && mv /var/lib/vban-sendspin /var/lib/audiopitx-sendspin
    [ -d /opt/vban-sendspin ] && [ ! -d /opt/audiopitx-sendspin ] && mv /opt/vban-sendspin /opt/audiopitx-sendspin
    rm -rf /opt/vban-web /opt/vban-sendspin /dev/shm/vban-*
    rm -f /etc/systemd/system/vban-emitter.service /etc/systemd/system/vban-web.service \
          /etc/systemd/system/vban-sendspin.service /usr/local/bin/vban_send
    systemctl daemon-reload
    echo "Migration terminée : services audiopitx-emitter, audiopitx-web, audiopitx-sendspin ; réglages dans /etc/default/audiopitx-*."
fi

# 1. Dépendances (seulement si elles manquent)
PKGS="build-essential libasound2-dev alsa-utils device-tree-compiler python3 python3-venv"
dpkg -s $PKGS >/dev/null 2>&1 || { apt-get update; apt-get install -y $PKGS; }

# 2. Émetteur audiopitx-emitter (capture ALSA + égaliseur + VBAN)
gcc -O2 -Wall -o /tmp/audiopitx-emitter emitter/audiopitx_emitter.c -lasound -lm
install -m 755 /tmp/audiopitx-emitter /usr/local/bin/audiopitx-emitter
rm -f /tmp/audiopitx-emitter

# 3. Overlay I2S (mode « carte maître »)
BOOT=/boot/firmware; [ -d $BOOT/overlays ] || BOOT=/boot
dtc -@ -I dts -O dtb -o $BOOT/overlays/i2s-adc-slave.dtbo i2s-adc-slave.dts
grep -q '^dtparam=i2s=on' $BOOT/config.txt || echo 'dtparam=i2s=on' >> $BOOT/config.txt
grep -q 'i2s-adc' $BOOT/config.txt || echo 'dtoverlay=i2s-adc-slave' >> $BOOT/config.txt
# désactive l'audio jack/HDMI intégré pour que la carte I2S soit seule
sed -i 's/^dtparam=audio=on/#dtparam=audio=on/' $BOOT/config.txt

# 4. Configuration (jamais écrasée)
[ -f /etc/default/audiopitx-emitter ] || cp audiopitx-emitter.conf /etc/default/audiopitx-emitter
# réglage de l'ancien égaliseur 3 bandes (EQ_LOW_..., sans EQ_B1_...) : conservé à côté, puis remis à plat
if [ -f /etc/default/audiopitx-eq ] && ! grep -q '^EQ_B1_' /etc/default/audiopitx-eq; then
    mv /etc/default/audiopitx-eq /etc/default/audiopitx-eq.3bandes
    rm -f /dev/shm/audiopitx-eq
    echo "Égaliseur 4 bandes : ancien réglage 3 bandes conservé dans /etc/default/audiopitx-eq.3bandes, égaliseur remis à plat."
fi
[ -f /etc/default/audiopitx-eq ] || cp audiopitx-eq.conf /etc/default/audiopitx-eq
[ -f /etc/default/audiopitx-sendspin ] || cp audiopitx-sendspin.conf /etc/default/audiopitx-sendspin
sed -i 's/^SENDSPIN_NAME=Transmetteur VBAN$/SENDSPIN_NAME=AudioPiTx/' /etc/default/audiopitx-sendspin   # ancien nom par défaut

# 5. Ancienne version (vban_emitter + dsnoop) : la carte est maintenant lue directement
if grep -qs "Généré par vban-web" /etc/asound.conf; then
    rm -f /etc/asound.conf
    [ -f /etc/asound.conf.avant-vban ] && mv /etc/asound.conf.avant-vban /etc/asound.conf
    echo "Ancien /etc/asound.conf (dsnoop) retiré."
fi

# 6. Passerelle Sendspin (environnement Python à part, réinstallé seulement si les versions changent)
install -d /opt/audiopitx-sendspin
install -m 644 sendspin/audiopitx_sendspin.py /opt/audiopitx-sendspin/
if ! cmp -s sendspin/requirements.txt /opt/audiopitx-sendspin/requirements.txt; then
    if python3 -m venv /opt/audiopitx-sendspin/venv \
        && /opt/audiopitx-sendspin/venv/bin/python -m pip install -q --disable-pip-version-check -r sendspin/requirements.txt; then
        install -m 644 sendspin/requirements.txt /opt/audiopitx-sendspin/
    else
        echo "ATTENTION : bibliothèque Sendspin non installée (accès internet ?) ; VBAN fonctionne, relancer plus tard."
    fi
fi

# 7. Services et page web (port 80)
install -d /opt/audiopitx-web
install -m 644 web/audiopitx_web.py web/index.html /opt/audiopitx-web/
cp audiopitx-emitter.service audiopitx-web.service audiopitx-sendspin.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable audiopitx-emitter audiopitx-web
systemctl restart audiopitx-emitter audiopitx-web
# Sendspin : actif seulement si activé (page web, onglet Flux & réglages)
if grep -q '^SENDSPIN_ENABLED=1' /etc/default/audiopitx-sendspin && [ -x /opt/audiopitx-sendspin/venv/bin/python ]; then
    systemctl enable audiopitx-sendspin
    systemctl restart audiopitx-sendspin
else
    systemctl disable --now audiopitx-sendspin 2>/dev/null || true
fi

echo
echo "OK. Première installation : redémarrez (sudo reboot)."
echo "Page web : http://$(hostname -I | cut -d' ' -f1)"
