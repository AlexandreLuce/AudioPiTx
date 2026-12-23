#!/bin/sh
# AudioPiTx : seconde entrée audio et son flux VBAN (expérimental). À lancer en root (sudo).
#
#   sudo tools/entree2.sh activer              Raspberry Pi 5 : seconde carte ADC I2S (deux PCM1802, données sur
#                                              GPIO22) ; overlay i2s-adc-dual, puis redémarrage du Pi
#   sudo tools/entree2.sh activer hw:CARD=X,DEV=0
#                                              toute autre carte de capture (carte son USB…), sans redémarrage
#   sudo tools/entree2.sh desactiver           seconde entrée arrêtée ; Pi 5 : retour à l'overlay i2s-adc-slave
#   tools/entree2.sh etat                      services, cartes, réglages
#
# Réglages du second flux (destination, nom, format) : /etc/default/audiopitx-source2 ; branchement :
# docs/img/branchement-pi5-2-pcm1802.svg. Les deux moteurs lisent alors la carte I2SADC à 4 voies par
# /etc/alsa/conf.d/60-audiopitx-adc.conf (audiopitx_adc1 et audiopitx_adc2).
set -e

EMIT=/etc/default/audiopitx-emitter
SRC2=/etc/default/audiopitx-source2
BOOT=/boot/firmware; [ -d $BOOT/overlays ] || BOOT=/boot
CFG=$BOOT/config.txt
I2S_DEV='hw:CARD=I2SADC,DEV=0'

is_pi5() { tr -d '\0' < /proc/device-tree/compatible 2>/dev/null | grep -q 'brcm,bcm2712'; }
dual_loaded() { [ -d /proc/device-tree/audiopitx-adc ]; }
need_root() { [ "$(id -u)" = 0 ] || { echo "À lancer en root : sudo $0 $*" >&2; exit 1; }; }
set_key() {   # set_key FICHIER CLÉ VALEUR : remplace la ligne CLÉ=…, ou l'ajoute
    if grep -q "^$2=" "$1"; then sed -i "s|^$2=.*|$2=$3|" "$1"; else echo "$2=$3" >> "$1"; fi
}
get_key() { sed -n "s/^$2=//p" "$1" 2>/dev/null | tail -n 1; }

case "$1" in
activer)
    need_root "$@"
    [ -f $SRC2 ] && [ -f /etc/systemd/system/audiopitx-engine2.service ] || {
        echo "Seconde entrée pas installée : relancer sudo ./install.sh" >&2; exit 1; }
    if [ -n "$2" ]; then
        # carte de capture choisie (USB…) : rien d'autre à changer
        case "$2" in *[!A-Za-z0-9:=,_.-]*) echo "Nom de carte invalide : $2" >&2; exit 1 ;; esac
        [ "$2" = "$(get_key $EMIT VBAN_DEVICE)" ] && { echo "$2 est déjà la première entrée" >&2; exit 1; }
        set_key $SRC2 SRC2_DEVICE "$2"
        systemctl enable --now audiopitx-engine2 audiopitx-vban2
        echo "Seconde entrée en marche : $2 -> flux VBAN « $(get_key $SRC2 VBAN2_STREAM) » vers $(get_key $SRC2 VBAN2_IP)"
        echo "Journal : journalctl -u audiopitx-engine2 -f"
        exit 0
    fi
    is_pi5 || { echo "Seconde carte ADC I2S : Raspberry Pi 5 seulement (Pi 2 à 4 : une seule entrée de données I2S)."
                echo "Avec une carte son USB : sudo $0 activer hw:CARD=<nom>,DEV=0   (noms : arecord -l)"; exit 1; } >&2
    [ -f $BOOT/overlays/i2s-adc-dual.dtbo ] || { echo "Overlay i2s-adc-dual absent : relancer sudo ./install.sh" >&2; exit 1; }
    if grep -Eq '^dtoverlay=gpio-ir,gpio_pin=22(,|$)' $CFG; then
        echo "GPIO22 est pris par le récepteur infrarouge (plugin Télécommande) : choisir une autre broche dans le plugin" >&2
        exit 1
    fi
    cur=$(get_key $EMIT VBAN_DEVICE)
    if [ "$cur" != "$I2S_DEV" ] && [ "$cur" != audiopitx_adc1 ]; then
        echo "Première entrée réglée sur « $cur » (pas la carte I2S) : seconde carte I2S impossible" >&2; exit 1
    fi
    sed -i 's/^dtoverlay=i2s-adc-slave$/dtoverlay=i2s-adc-dual/' $CFG
    grep -q '^dtoverlay=i2s-adc-dual$' $CFG || { echo "Ligne dtoverlay=i2s-adc-slave introuvable dans $CFG" >&2; exit 1; }
    set_key $EMIT VBAN_DEVICE audiopitx_adc1
    set_key $SRC2 SRC2_DEVICE audiopitx_adc2
    set_key $SRC2 SRC2_RATE ''
    systemctl enable audiopitx-engine2 audiopitx-vban2
    if dual_loaded; then
        systemctl restart audiopitx-engine
        systemctl restart audiopitx-engine2 audiopitx-vban2
        echo "Deux cartes ADC en service : flux VBAN « $(get_key $SRC2 VBAN2_STREAM) » vers $(get_key $SRC2 VBAN2_IP)"
    else
        echo "Overlay i2s-adc-dual choisi : redémarrer le Pi (sudo reboot). Les deux entrées partiront ensuite seules."
        echo "Avant : seconde PCM1802 en esclave (MD0 et MD1 à 0), BCK et LRCK reliés à ceux de la première,"
        echo "DOUT sur GPIO22 (broche 15), SCKI de l'oscillateur commun (docs/img/branchement-pi5-2-pcm1802.svg)."
    fi
    ;;
desactiver|désactiver)
    need_root "$@"
    systemctl disable --now audiopitx-engine2 audiopitx-vban2 2>/dev/null || true
    rm -f /run/audiopitx/audio2 /dev/shm/audiopitx-level2
    if [ "$(get_key $EMIT VBAN_DEVICE)" = audiopitx_adc1 ]; then
        set_key $EMIT VBAN_DEVICE "$I2S_DEV"
        systemctl restart audiopitx-engine
    fi
    if grep -q '^dtoverlay=i2s-adc-dual$' $CFG; then
        sed -i 's/^dtoverlay=i2s-adc-dual$/dtoverlay=i2s-adc-slave/' $CFG
        echo "Overlay i2s-adc-slave rétabli : il vaudra au prochain démarrage (GPIO22 libéré)."
    fi
    echo "Seconde entrée arrêtée."
    ;;
etat|état)
    for u in audiopitx-engine audiopitx-engine2 audiopitx-vban audiopitx-vban2; do
        printf '%-20s %s / %s\n' "$u" "$(systemctl is-enabled $u 2>/dev/null || true)" "$(systemctl is-active $u 2>/dev/null || true)"
    done
    echo "Première entrée : $(get_key $EMIT VBAN_DEVICE) à $(get_key $EMIT VBAN_RATE) Hz"
    r2=$(get_key $SRC2 SRC2_RATE)
    echo "Seconde entrée  : $(get_key $SRC2 SRC2_DEVICE) à ${r2:-$(get_key $EMIT VBAN_RATE)} Hz -> VBAN « $(get_key $SRC2 VBAN2_STREAM) » vers $(get_key $SRC2 VBAN2_IP):$(get_key $SRC2 VBAN2_PORT)"
    if dual_loaded; then echo "Overlay i2s-adc-dual chargé (carte I2SADC à 4 voies)"; fi
    grep -E '^dtoverlay=i2s-adc' $CFG 2>/dev/null || true
    arecord -l 2>/dev/null | grep '^carte\|^card' || true
    ;;
*)
    sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
