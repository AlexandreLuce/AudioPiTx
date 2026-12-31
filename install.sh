#!/bin/bash
# Installation et mise à jour d'AudioPiTx (moteur audio + flux VBAN, Sendspin, DLNA, Snapcast, AirPlay + plugins) sur
# Raspberry Pi 2, 3, 4 ou 5 (et Pi 400, 500, Zero 2 W, modules CM3 à CM5), sous Raspberry Pi OS Lite trixie, 32 ou 64 bits.
# Relancer ce script après un « git pull » met à jour le moteur, les flux et la page web ; les réglages
# (/etc/default/audiopitx-emitter, -eq, -sendspin, -dlna, -snapcast, -airplay) sont conservés.
set -e
[ "$(id -u)" = 0 ] || { echo "Lancer avec sudo"; exit 1; }
cd "$(dirname "$0")"

# Matériel et système : avertissement seulement (l'installation continue)
MODEL=""; [ -r /proc/device-tree/model ] && MODEL=$(tr -d '\0' < /proc/device-tree/model)
. /etc/os-release
echo "Matériel : ${MODEL:-inconnu} · système : $PRETTY_NAME ($(dpkg --print-architecture))"
case "$MODEL" in
    "Raspberry Pi "[2345]*|"Raspberry Pi Zero 2"*|"Raspberry Pi Compute Module "[345]*) ;;
    *) echo "ATTENTION : modèle non prévu ; AudioPiTx fonctionne sur Raspberry Pi 2 à 5 (connecteur GPIO à 40 broches, I2S)." ;;
esac
[ "$VERSION_CODENAME" = trixie ] \
    || echo "ATTENTION : système « ${VERSION_CODENAME:-inconnu} » ; AudioPiTx est prévu pour Raspberry Pi OS trixie (Debian 13)."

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
    [ -f /dev/shm/vban-eq ] && [ ! -f /run/audiopitx/eq ] && install -d /run/audiopitx && mv /dev/shm/vban-eq /run/audiopitx/eq
    [ -d /var/lib/vban-sendspin ] && [ ! -d /var/lib/audiopitx-sendspin ] && mv /var/lib/vban-sendspin /var/lib/audiopitx-sendspin
    [ -d /opt/vban-sendspin ] && [ ! -d /opt/audiopitx-sendspin ] && mv /opt/vban-sendspin /opt/audiopitx-sendspin
    rm -rf /opt/vban-web /opt/vban-sendspin /dev/shm/vban-*
    rm -f /etc/systemd/system/vban-emitter.service /etc/systemd/system/vban-web.service \
          /etc/systemd/system/vban-sendspin.service /usr/local/bin/vban_send
    systemctl daemon-reload
    echo "Migration terminée : services audiopitx-engine, audiopitx-vban, audiopitx-web, audiopitx-sendspin ; réglages dans /etc/default/audiopitx-*."
fi

# 1. Dépendances (seulement si elles manquent)
# iw, dnsmasq-base : point d'accès Wi-Fi de secours (clients connectés ; adresses et DNS des appareils connectés)
# Rien pour les plugins : aucun n'est installé par défaut, et chacun apporte ses paquets (bibliothèque Opus de Discord,
# numpy de l'analyse audio, flac de l'enregistreur) quand on l'ajoute depuis la page web
# openssh-client : ssh-keygen vérifie la signature des mises à jour publiées
PKGS="build-essential libasound2-dev alsa-utils device-tree-compiler python3 python3-venv iw dnsmasq-base openssh-client"
dpkg -s $PKGS >/dev/null 2>&1 || { apt-get update; apt-get install -y $PKGS; }
# ffmpeg : formats DLNA FLAC, MP3 et 16 bits / 48 kHz (facultatif : sans lui, WAV et LPCM au format de la source), et
# conversion en 44,1 kHz pour AirPlay
if ! dpkg -s ffmpeg >/dev/null 2>&1; then
    { apt-get update -qq && apt-get install -y --no-install-recommends ffmpeg; } \
        || echo "ATTENTION : ffmpeg non installé (accès internet ?) ; DLNA limité au WAV et au LPCM, AirPlay à une source en 44,1 kHz, relancer plus tard."
fi
# snapserver : serveur Snapcast intégré (flux Snapcast, mode « Intégré au Pi »), lancé par le service audiopitx-snapcast.
# Le service du paquet est désactivé quand c'est ce script qui l'installe (mêmes ports) ; un snapserver déjà en place
# n'est pas touché : AudioPiTx peut alors lui envoyer le son (mode « Serveur existant », adresse 127.0.0.1).
if [ ! -x /usr/bin/snapserver ]; then                   # (dpkg -s réussit encore après « apt-get remove »)
    if { apt-get update -qq && apt-get install -y --no-install-recommends snapserver; }; then
        systemctl disable --now snapserver 2>/dev/null || true
    else
        echo "ATTENTION : snapserver non installé (accès internet ?) ; Snapcast limité à l'envoi vers un serveur existant, relancer plus tard."
    fi
fi

# 2. Moteur audio audiopitx-engine (capture ALSA + gain + égaliseurs -> flux audio commun /run/audiopitx/audio) et
#    flux VBAN audiopitx-vban (lit le flux commun, comme Sendspin, DLNA, l'écoute et les plugins)
#    Raspberry Pi OS 32 bits sur un Pi 2, 3 ou Zero 2 : son compilateur vise l'ARMv6 du premier Pi et laisse NEON de
#    côté ; le moteur s'en sert pour ses indicateurs de bandes (deux fois moins de calcul)
CPU_FLAGS=
if [ "$(uname -m)" = armv7l ] && grep -qw neon /proc/cpuinfo && grep -qw vfpv4 /proc/cpuinfo; then
    CPU_FLAGS="-march=armv7-a -mfpu=neon-vfpv4"
fi
BUILD=$(mktemp -d)                                      # dossier à nous seuls (pas de chemin fixe dans /tmp)
trap 'rm -rf "$BUILD"' EXIT                             # effacé aussi si la compilation échoue
gcc -O2 -Wall $CPU_FLAGS -o "$BUILD/audiopitx-engine" engine/audiopitx_engine.c -pthread -lasound -lm
gcc -O2 -Wall $CPU_FLAGS -o "$BUILD/audiopitx-vban" vban/audiopitx_vban.c -lm
install -m 755 "$BUILD/audiopitx-engine" /usr/local/bin/audiopitx-engine
install -m 755 "$BUILD/audiopitx-vban" /usr/local/bin/audiopitx-vban
rm -rf "$BUILD"
# Passage au moteur audio : l'émetteur (audiopitx-emitter, capture + égaliseurs + VBAN) devient le moteur audio, et VBAN un service à
# part ; ses copies locales du flux (fichiers « monitor ») ne servent plus : chaque flux lit le flux commun
if [ -e /etc/systemd/system/audiopitx-emitter.service ] || [ -e /usr/local/bin/audiopitx-emitter ]; then
    systemctl disable --now audiopitx-emitter 2>/dev/null || true
    rm -f /etc/systemd/system/audiopitx-emitter.service /usr/local/bin/audiopitx-emitter
    rm -f /run/audiopitx/vban /run/audiopitx/monitor /dev/shm/audiopitx-monitor-sendspin /dev/shm/audiopitx-monitor-dlna
    echo "Émetteur remplacé par le moteur audio (audiopitx-engine) et le flux VBAN (audiopitx-vban)."
fi

# 3. Overlay I2S (mode « carte maître ») : le même pour tous les modèles. Il vise le contrôleur I2S esclave
#    (i2s_clk_consumer) : celui du BCM2835 sur Pi 2 à 4, celui du RP1 sur Pi 5 ; broches GPIO 18 à 21 partout.
BOOT=/boot/firmware; [ -d $BOOT/overlays ] || BOOT=/boot
CFG=$BOOT/config.txt
# empreinte de ce que lit le démarrage : un redémarrage n'est demandé que si elle change
boot_sum() { cat $CFG $BOOT/overlays/i2s-adc-slave.dtbo 2>/dev/null | md5sum; }
BOOT_AVANT=$(boot_sum)
# Fichier du démarrage remplacé d'un coup, écrit jusqu'à la carte avant de prendre la place de l'ancien, et seulement s'il
# change : une coupure de courant pendant ou juste après l'installation ne laisse jamais un fichier vide ou tronqué
put_boot() {
    if cmp -s "$1" "$2"; then
        rm -f "$1"
        return 0
    fi
    sync "$1"
    mv -f "$1" "$2"
    sync "$(dirname "$2")"
}
dtc -q -@ -I dts -O dtb -o $BOOT/overlays/i2s-adc-slave.dtbo.audiopitx-tmp i2s-adc-slave.dts
put_boot $BOOT/overlays/i2s-adc-slave.dtbo.audiopitx-tmp $BOOT/overlays/i2s-adc-slave.dtbo
NEW=$CFG.audiopitx-tmp                                  # copie modifiée, sur la même partition
cp -p $CFG $NEW
# Seconde entrée (deux cartes ADC sur Pi 5, overlay i2s-adc-dual) abandonnée : retour à i2s-adc-slave
sed -i 's/^dtoverlay=i2s-adc-dual$/dtoverlay=i2s-adc-slave/' $NEW
# Ligne ajoutée dans une section [all] : placée après [pi4], [cm5]… elle ne vaudrait que pour ce modèle
add_cfg() {
    grep -Eq "^$1(,|\$)" $NEW && return 0
    [ -z "$(tail -c 1 $NEW)" ] || echo >> $NEW           # dernière ligne sans fin de ligne : la nôtre s'y collerait
    [ "$(grep '^\[' $NEW | tail -n 1)" = "[all]" ] || printf '\n[all]\n' >> $NEW
    echo "$1" >> $NEW
}
add_cfg 'dtparam=i2s=on'
add_cfg 'dtoverlay=i2s-adc-slave'
# désactive l'audio intégré (jack ; il n'existe pas sur Pi 5) : la carte I2S est seule utilisée
sed -i 's/^dtparam=audio=on/#dtparam=audio=on/' $NEW
put_boot $NEW $CFG
rm -f $BOOT/overlays/i2s-adc-dual.dtbo                  # une fois config.txt sûr de ne plus le demander
[ "$(boot_sum)" = "$BOOT_AVANT" ] && REBOOT=0 || REBOOT=1

# 4. Configuration (jamais écrasée)
[ -f /etc/default/audiopitx-emitter ] || cp audiopitx-emitter.conf /etc/default/audiopitx-emitter
# période ALSA indépendante du tampon (avant : tampon / 4) : automatique, 256 trames
grep -q '^VBAN_PERIOD=' /etc/default/audiopitx-emitter || echo 'VBAN_PERIOD=0' >> /etc/default/audiopitx-emitter
# marche / arrêt du flux VBAN (page web) : en marche par défaut
grep -q '^VBAN_ENABLED=' /etc/default/audiopitx-emitter || echo 'VBAN_ENABLED=1' >> /etc/default/audiopitx-emitter
# carte ADC détectée au démarrage : à quartz (WM8782…) ou PCM1802 sans quartz, horloge SCKI fournie par le Pi
grep -q '^ADC_MCLK=' /etc/default/audiopitx-emitter || echo 'ADC_MCLK=auto' >> /etc/default/audiopitx-emitter
# réglage de l'ancien égaliseur 3 bandes (EQ_LOW_..., sans EQ_B1_...) : conservé à côté, puis remis à plat
if [ -f /etc/default/audiopitx-eq ] && ! grep -q '^EQ_B1_' /etc/default/audiopitx-eq; then
    mv /etc/default/audiopitx-eq /etc/default/audiopitx-eq.3bandes
    rm -f /dev/shm/audiopitx-eq /run/audiopitx/eq
    echo "Égaliseur 4 bandes : ancien réglage 3 bandes conservé dans /etc/default/audiopitx-eq.3bandes, égaliseur remis à plat."
fi
[ -f /etc/default/audiopitx-eq ] || cp audiopitx-eq.conf /etc/default/audiopitx-eq
[ -f /etc/default/audiopitx-sendspin ] || cp audiopitx-sendspin.conf /etc/default/audiopitx-sendspin
[ -f /etc/default/audiopitx-dlna ] || cp audiopitx-dlna.conf /etc/default/audiopitx-dlna
[ -f /etc/default/audiopitx-snapcast ] || cp audiopitx-snapcast.conf /etc/default/audiopitx-snapcast
[ -f /etc/default/audiopitx-airplay ] || cp audiopitx-airplay.conf /etc/default/audiopitx-airplay
# Seconde entrée abandonnée : services, réglages et noms ALSA retirés ; la carte est relue directement
systemctl disable --now audiopitx-vban2 audiopitx-engine2 2>/dev/null || true
rm -f /etc/systemd/system/audiopitx-engine2.service /etc/systemd/system/audiopitx-vban2.service \
      /etc/default/audiopitx-source2 /etc/default/audiopitx-eq2 /etc/alsa/conf.d/60-audiopitx-adc.conf
rm -rf /run/audiopitx-vban2
rm -f /run/audiopitx/audio2 /run/audiopitx/eq2 /run/audiopitx/bands2 /dev/shm/audiopitx-level2
sed -i 's/^VBAN_DEVICE=audiopitx_adc1$/VBAN_DEVICE=hw:CARD=I2SADC,DEV=0/' /etc/default/audiopitx-emitter
sed -i 's/^SENDSPIN_NAME=Transmetteur VBAN$/SENDSPIN_NAME=AudioPiTx/' /etc/default/audiopitx-sendspin   # ancien nom par défaut

# 5. Ancienne version (vban_emitter + dsnoop) : la carte est maintenant lue directement
if grep -qs "Généré par vban-web" /etc/asound.conf; then
    rm -f /etc/asound.conf
    [ -f /etc/asound.conf.avant-vban ] && mv /etc/asound.conf.avant-vban /etc/asound.conf
    echo "Ancien /etc/asound.conf (dsnoop) retiré."
fi

# 6. Passerelle Sendspin (environnement Python à part, réinstallé seulement si les versions changent)
install -d /opt/audiopitx-sendspin
install -m 644 sendspin/audiopitx_sendspin.py engine/audiopitx_bus.py engine/audiopitx_watchdog.py /opt/audiopitx-sendspin/
rm -f /opt/audiopitx-sendspin/vban_sendspin.py          # ancien nom (vban-pi)
if ! cmp -s sendspin/requirements.txt /opt/audiopitx-sendspin/requirements.txt; then
    # --only-binary : paquets précompilés seulement (tous le sont, en 32 et 64 bits) ; un paquet source exécuterait son
    # programme d'installation en root
    if python3 -m venv /opt/audiopitx-sendspin/venv \
        && /opt/audiopitx-sendspin/venv/bin/python -m pip install -q --disable-pip-version-check --only-binary=:all: \
            -r sendspin/requirements.txt; then
        install -m 644 sendspin/requirements.txt /opt/audiopitx-sendspin/
    else
        echo "ATTENTION : bibliothèque Sendspin non installée (accès internet ?) ; VBAN fonctionne, relancer plus tard."
    fi
fi

# 7. Services, page web (port 80), flux DLNA (Python standard, port 8930 et SSDP 1900), flux Snapcast (Python
#    standard ; serveur intégré : ports 1704, 1705 et 1780) et flux AirPlay (Python standard)
install -d /opt/audiopitx-web /opt/audiopitx-dlna /opt/audiopitx-snapcast /opt/audiopitx-airplay
install -m 644 web/audiopitx_web.py web/audiopitx_plugins.py web/audiopitx_wifi.py web/audiopitx_backup.py \
    web/audiopitx_storage.py web/audiopitx_hardware.py web/audiopitx_systemd.py web/audiopitx_update.py \
    web/audiopitx_report.py web/audiopitx_zerotier.py web/audiopitx_auth.py web/zerotier-archive-key.asc \
    web/audiopitx_page.py web/audiopitx_events.py web/release-signers engine/audiopitx_bus.py engine/audiopitx_watchdog.py /opt/audiopitx-web/
# La page, en un seul fichier rassemblé à partir de web/page
python3 web/audiopitx_page.py /opt/audiopitx-web/index.html
chmod 644 /opt/audiopitx-web/index.html
# Langues de la page (anglais, allemand) : dictionnaires et programme qui traduit la page dans le navigateur
install -d /opt/audiopitx-web/lang
install -m 644 web/lang/lang.js web/lang/en.json web/lang/de.json /opt/audiopitx-web/lang/
# Versions des composants installés (page web, moteur, flux, plugins fournis) : comparées à la dernière version
# publiée par la vérification des mises à jour (onglet Système)
python3 web/audiopitx_update.py --manifest . /opt/audiopitx-web/release.json
# Clé ou disque USB des plugins (Enregistreur) : montée par la page web dans /media/audiopitx/usb, dossier ouvert
# au seul groupe audiopitx-usb (plugins qui déclarent « storage » dans leur plugin.json)
getent group audiopitx-usb >/dev/null || groupadd --system audiopitx-usb
install -d -m 750 -g audiopitx-usb /media/audiopitx
[ -d /media/audiopitx/usb ] || install -d -m 755 /media/audiopitx/usb    # jamais touché s'il est monté
install -m 644 dlna/audiopitx_dlna.py engine/audiopitx_bus.py engine/audiopitx_watchdog.py /opt/audiopitx-dlna/
install -m 644 snapcast/audiopitx_snapcast.py engine/audiopitx_bus.py engine/audiopitx_watchdog.py /opt/audiopitx-snapcast/
install -m 644 airplay/audiopitx_airplay.py engine/audiopitx_bus.py engine/audiopitx_watchdog.py /opt/audiopitx-airplay/
# Snapcast : utilisateur système sans droits (pas DynamicUser : snapserver annonce le serveur par Avahi, sur le bus
# D-Bus du système, que les utilisateurs dynamiques ne peuvent pas joindre sur Raspberry Pi OS)
getent passwd audiopitx-snapcast >/dev/null || useradd --system --no-create-home --home-dir /nonexistent \
    --shell /usr/sbin/nologin --user-group audiopitx-snapcast
# Plugins : bibliothèque des plugins, et catalogue des plugins fournis. Aucun n'est installé ni activé ici : on les
# ajoute depuis la page web (onglet Plugins). Les plugins déjà installés (/opt/audiopitx-plugins/ID) ne sont pas touchés.
install -d /opt/audiopitx-plugins/lib
# lecture du flux audio commun (ap.Audio) : module à côté de la bibliothèque
install -m 644 plugins/sdk/audiopitx_plugin.py engine/audiopitx_bus.py web/lang/lang.js /opt/audiopitx-plugins/lib/
rm -rf /opt/audiopitx-web/plugins
install -d /opt/audiopitx-web/plugins
for d in plugins/*/; do
    [ -f "${d}plugin.json" ] && cp -R "${d%/}" /opt/audiopitx-web/plugins/
done
find /opt/audiopitx-web/plugins -name __pycache__ -prune -exec rm -rf {} +
chmod -R u=rwX,go=rX /opt/audiopitx-web/plugins
cp audiopitx-engine.service audiopitx-vban.service audiopitx-web.service audiopitx-sendspin.service \
   audiopitx-dlna.service audiopitx-snapcast.service audiopitx-airplay.service audiopitx-wifi.service /etc/systemd/system/
# Mot de passe de la page réglé à l'ancienne (variable AUDIOPITX_WEB_PASSWORD de `systemctl edit`, lisible par tous) :
# repris sous forme d'empreinte (/etc/default/audiopitx-web-auth, root seul), ligne retirée du service
python3 /opt/audiopitx-web/audiopitx_auth.py --migrate-dropins /etc/systemd/system/audiopitx-web.service.d
systemctl daemon-reload
# 0.9.0 : Sendspin tourne sans droits : ses anciens fichiers (écrits en root) sont retirés avant qu'elle reparte
systemctl stop audiopitx-sendspin 2>/dev/null || true
rm -f /dev/shm/audiopitx-sendspin.json /dev/shm/audiopitx-monitor-sendspin /dev/shm/audiopitx-sendspin-cmd
systemctl enable audiopitx-engine audiopitx-web
systemctl restart audiopitx-engine audiopitx-web
# VBAN : actif sauf s'il a été arrêté (page web, onglet Flux & réglages : VBAN_ENABLED=0)
if grep -q '^VBAN_ENABLED=0' /etc/default/audiopitx-emitter; then
    systemctl disable --now audiopitx-vban 2>/dev/null || true
else
    systemctl enable audiopitx-vban
    systemctl restart audiopitx-vban
fi
# Sendspin : actif seulement si activé (page web, onglet Flux & réglages)
if grep -q '^SENDSPIN_ENABLED=1' /etc/default/audiopitx-sendspin && [ -x /opt/audiopitx-sendspin/venv/bin/python ]; then
    systemctl enable audiopitx-sendspin
    systemctl restart audiopitx-sendspin
else
    systemctl disable --now audiopitx-sendspin 2>/dev/null || true
fi
# DLNA : actif seulement si activé (page web, onglet Flux & réglages)
if grep -q '^DLNA_ENABLED=1' /etc/default/audiopitx-dlna; then
    systemctl enable audiopitx-dlna
    systemctl restart audiopitx-dlna
else
    systemctl disable --now audiopitx-dlna 2>/dev/null || true
fi
# Snapcast : actif seulement si activé (page web, onglet Flux & réglages)
if grep -q '^SNAPCAST_ENABLED=1' /etc/default/audiopitx-snapcast; then
    systemctl enable audiopitx-snapcast
    systemctl restart audiopitx-snapcast
else
    systemctl disable --now audiopitx-snapcast 2>/dev/null || true
fi
# AirPlay : actif seulement si activé (page web, onglet Flux & réglages)
if grep -q '^AIRPLAY_ENABLED=1' /etc/default/audiopitx-airplay; then
    systemctl enable audiopitx-airplay
    systemctl restart audiopitx-airplay
else
    systemctl disable --now audiopitx-airplay 2>/dev/null || true
fi

# Wi-Fi (Pi 3, 4, 5, Zero 2 W ; NetworkManager) : point d'accès de secours quand le Pi n'a plus de réseau.
# Réglages propres à chaque Pi (nom, mot de passe tiré au hasard) créés une fois dans /etc/default/audiopitx-wifi.
# Portail captif : sur le point d'accès, toute adresse mène à la page (DNS du point d'accès).
if systemctl is-active -q NetworkManager; then
    python3 /opt/audiopitx-web/audiopitx_wifi.py --init
    if [ -d /etc/NetworkManager ]; then
        install -d /etc/NetworkManager/dnsmasq-shared.d
        echo "address=/#/10.42.0.1" > /etc/NetworkManager/dnsmasq-shared.d/audiopitx.conf
        # Économie d'énergie du Wi-Fi coupée par défaut, pour tout réseau ajouté plus tard (les réseaux déjà
        # connus sont corrigés par « --init » ci-dessus et à chaque démarrage du service audiopitx-wifi)
        install -d /etc/NetworkManager/conf.d
        printf '# AudioPiTx : le son arrive par rafales si la carte Wi-Fi s'"'"'endort entre deux trames\n[connection]\nwifi.powersave = 2\n' \
            > /etc/NetworkManager/conf.d/audiopitx-wifi-powersave.conf
    fi
    systemctl enable audiopitx-wifi
    systemctl restart audiopitx-wifi
else
    systemctl disable --now audiopitx-wifi 2>/dev/null || true
fi

# 0.9.0 : fichiers de commande des services root (égaliseur en cours, VBAN, écoute, Wi-Fi) passés de /dev/shm, partagé
# avec les services sans droits, à /run/audiopitx : anciens fichiers retirés une fois tous les services
# redémarrés (l'ancien service Wi-Fi réécrivait le sien jusqu'à son redémarrage)
rm -f /dev/shm/audiopitx-eq /dev/shm/audiopitx-eq.tmp /dev/shm/audiopitx-vban /dev/shm/audiopitx-bands \
      /dev/shm/audiopitx-monitor /dev/shm/audiopitx-wifi.json /dev/shm/audiopitx-wifi-cmd /dev/shm/audiopitx-monitor-plugin-*

# 8. Sources installées gardées pour « Réinstaller la version précédente » (onglet Système) : la version installée
#    (current) et la précédente (previous). Un retour en arrière lance install.sh depuis previous : les deux s'échangent.
KEEP=/var/lib/audiopitx/src
HERE=$(pwd -P)
install -d -m 755 /var/lib/audiopitx
install -d -m 700 "$KEEP"
if [ "$HERE" = "$KEEP/previous" ]; then
    rm -rf "$KEEP/swap"
    [ -d "$KEEP/current" ] && mv "$KEEP/current" "$KEEP/swap"
    mv "$KEEP/previous" "$KEEP/current"
    [ -d "$KEEP/swap" ] && mv "$KEEP/swap" "$KEEP/previous"
elif [ "$HERE" != "$KEEP/current" ]; then
    rm -rf "$KEEP/next"
    install -d "$KEEP/next"
    tar -C "$HERE" --exclude=./.git --exclude=./docs --exclude=__pycache__ -cf - . | tar -C "$KEEP/next" --no-same-owner -xf -
    rm -rf "$KEEP/previous"
    [ -d "$KEEP/current" ] && mv "$KEEP/current" "$KEEP/previous"
    mv "$KEEP/next" "$KEEP/current"
fi

echo
if [ -f /etc/default/audiopitx-wifi ]; then
    . /etc/default/audiopitx-wifi
    # Mot de passe affiché seulement dans un terminal : lancé par la mise à jour d'un clic, ce texte va dans un journal
    if [ -t 1 ]; then
        echo "Point d'accès Wi-Fi de secours : « $WIFI_AP_SSID », mot de passe « $WIFI_AP_PASSWORD » (page : http://10.42.0.1)."
        echo "Notez-les : le Pi l'ouvre s'il n'a plus de réseau (réglages : page web, onglet Système)."
    else
        echo "Point d'accès Wi-Fi de secours : « $WIFI_AP_SSID » (mot de passe : page web, onglet Système, zone Wi-Fi)."
    fi
fi
if [ "$REBOOT" = 1 ]; then
    echo "OK. Configuration de démarrage modifiée : redémarrez (sudo reboot)."
else
    echo "OK. Pas besoin de redémarrer."
fi
echo "Page web : http://$(hostname -I | cut -d' ' -f1)"
