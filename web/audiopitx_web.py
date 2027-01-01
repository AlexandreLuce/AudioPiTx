#!/usr/bin/env python3
"""Page web d'AudioPiTx (moteur audio + flux VBAN, Sendspin, DLNA, Snapcast, AirPlay) : configuration, égaliseur, vumètre,
écoute, Sendspin, DLNA, Snapcast, plugins, Wi-Fi (point d'accès de secours), sauvegarde de la configuration, statut,
extinction.

Bibliothèque standard uniquement. Le service tourne en root (systemctl, écriture de /etc).
"""
import gzip, hashlib, ipaddress, json, math, os, queue, re, shutil, signal, socket, stat, subprocess, sys, threading, time, traceback
import urllib.error, urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import audiopitx_auth as auth
import audiopitx_backup as backup
import audiopitx_bus as bus
import audiopitx_events as events
import audiopitx_page as web_page
import audiopitx_plugins as plugins
import audiopitx_report as report
import audiopitx_storage as storage
import audiopitx_systemd as systemd
import audiopitx_update as update
import audiopitx_watchdog as watchdog
import audiopitx_wifi as wifi

RELEASE = "0.9.7"   # version du projet (tags GitHub) ; VERSION est celle de la page web
VERSION = "2.57.1"
CONF = os.environ.get("AUDIOPITX_CONF", "/etc/default/audiopitx-emitter")
# Fichiers de commande lus par des services root (émetteur, Wi-Fi) : dans un dossier où seul root écrit. Dans
# /dev/shm, partagé avec les services sans droits (plugins, DLNA, Sendspin), ils pourraient être créés par eux.
RUN = os.environ.get("AUDIOPITX_RUN", "/run/audiopitx")
BANDS_FLAG = os.path.join(RUN, "bands")         # rafraîchi tant qu'une page affiche les indicateurs du 10 bandes
EQ_LIVE = os.environ.get("AUDIOPITX_EQ_LIVE", os.path.join(RUN, "eq"))          # réglage en cours (tmpfs)
EQ_SAVED = os.environ.get("AUDIOPITX_EQ_SAVED", "/etc/default/audiopitx-eq")    # réglage conservé au redémarrage
LEVEL = os.environ.get("AUDIOPITX_LEVEL", "/dev/shm/audiopitx-level")           # niveaux publiés par le moteur audio
BUS = os.environ.get("AUDIOPITX_BUS", bus.PATH)          # flux audio commun écrit par le moteur, lu par l'écoute
SERVICE = "audiopitx-engine"                            # moteur audio : capture, gain, égaliseurs -> flux commun
VB_SERVICE = "audiopitx-vban"                           # flux VBAN : un protocole parmi d'autres
VB_STATUS = os.environ.get("AUDIOPITX_VBAN_STATUS", "/run/audiopitx-vban/status.json")   # état publié par le service VBAN (sans droits)
# Réglages du fichier CONF propres au moteur (source audio) : les autres sont ceux du flux VBAN. Chacun ne redémarre
# que son service : changer la destination VBAN ne coupe ni la capture ni les autres flux.
ENGINE_KEYS = ("VBAN_DEVICE", "VBAN_RATE", "VBAN_BUFSIZE", "VBAN_PERIOD", "ADC_MCLK")
SS_SERVICE = "audiopitx-sendspin"
SS_CONF = os.environ.get("AUDIOPITX_SENDSPIN_CONF", "/etc/default/audiopitx-sendspin")
SS_STATUS = os.environ.get("AUDIOPITX_SENDSPIN_STATUS", "/dev/shm/audiopitx-sendspin.json")   # état publié par la passerelle Sendspin
SS_CMD = os.path.join(RUN, "sendspin-cmd")              # demandes à la passerelle (appairage), lues sans droits
SS_PYTHON = "/opt/audiopitx-sendspin/venv/bin/python"   # présent si la bibliothèque Sendspin est installée
SS_FIELDS = {
    "SENDSPIN_ENABLED":   r"^(0|1)$",
    "SENDSPIN_NAME":      r'^[^\x00-\x1f\x7f-\x9f\u2028\u2029"\\=]{1,64}$',
    "SENDSPIN_SIGNAL_DB": r"^-[0-9]{1,2}$",
    "SENDSPIN_UNPAIRED":  r"^(0|1)$",
}
DL_SERVICE = "audiopitx-dlna"
DL_CONF = os.environ.get("AUDIOPITX_DLNA_CONF", "/etc/default/audiopitx-dlna")
DL_STATUS = os.environ.get("AUDIOPITX_DLNA_STATUS", "/dev/shm/audiopitx-dlna.json")   # état publié par le service DLNA
DL_SCRIPT = "/opt/audiopitx-dlna/audiopitx_dlna.py"
DL_PROFILES = ("wav", "wav16", "lpcm", "l16", "flac", "mp3")
DL_LENGTHS = ("none", "chunked", "u32", "huge")
DL_FIELDS = {
    "DLNA_ENABLED": r"^(0|1)$",
    "DLNA_NAME":    r'^[^\x00-\x1f\x7f-\x9f\u2028\u2029"\\=<>&]{1,64}$',
    "DLNA_SERVER":  r"^(0|1)$",
    "DLNA_PROFILE": r"^(" + "|".join(DL_PROFILES) + r")$",
    "DLNA_LENGTH":  r"^(" + "|".join(DL_LENGTHS) + r")$",
}
AP_SERVICE = "audiopitx-airplay"
AP_CONF = os.environ.get("AUDIOPITX_AIRPLAY_CONF", "/etc/default/audiopitx-airplay")
AP_STATUS = os.environ.get("AUDIOPITX_AIRPLAY_STATUS", "/run/audiopitx-airplay/status.json")      # état publié par le service AirPlay
AP_SCRIPT = "/opt/audiopitx-airplay/audiopitx_airplay.py"
AP_FIELDS = {
    "AIRPLAY_ENABLED": r"^(0|1)$",
    "AIRPLAY_NAME":    DL_FIELDS["DLNA_NAME"],
    "AIRPLAY_DELAY":   r"^([5-9][0-9]{2}|[1-3][0-9]{3}|4000)$",
}
SC_SERVICE = "audiopitx-snapcast"
SC_CONF = os.environ.get("AUDIOPITX_SNAPCAST_CONF", "/etc/default/audiopitx-snapcast")
SC_STATUS = os.environ.get("AUDIOPITX_SNAPCAST_STATUS", "/run/audiopitx-snapcast/status.json")   # état publié par le service Snapcast (dossier du service)
SC_SCRIPT = "/opt/audiopitx-snapcast/audiopitx_snapcast.py"
SC_SERVER = "/usr/bin/snapserver"                       # paquet Debian, lancé par le service (serveur intégré)
SC_DEBIAN = "snapserver"                                # service du paquet, mêmes ports que le serveur intégré
SC_FIELDS = {
    "SNAPCAST_ENABLED": r"^(0|1)$",
    "SNAPCAST_MODE":    r"^(local|remote)$",
    "SNAPCAST_NAME":    r"^[A-Za-z0-9_.\-]{1,32}$",
    "SNAPCAST_CODEC":   r"^(flac|pcm|opus)$",
    "SNAPCAST_BUFFER":  r"^[1-9][0-9]{2,3}$",
    "SNAPCAST_CONTROL": r"^(0|1)$",
    "SNAPCAST_HOST":    r"^([A-Za-z0-9][A-Za-z0-9.\-]{0,252}|[0-9A-Fa-f:]{2,39})?$",
    "SNAPCAST_PORT":    r"^[1-9][0-9]{0,4}$",
}
HTML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
LANG_DIR = os.path.join(os.path.dirname(HTML), "lang")
LANGS = ("fr", "en", "de")      # langues de la page : le français est dans le code, les autres dans lang/<langue>.json
PORT = int(os.environ.get("AUDIOPITX_WEB_PORT", "80"))
# Ancien réglage du mot de passe (variable du service, lisible par tous) : repris une fois sous forme d'empreinte
# par audiopitx_auth.py, qui garde le choix de l'utilisateur dans un fichier lisible par root seul
PASSWORD = os.environ.get("AUDIOPITX_WEB_PASSWORD", "")
# Noms sous lesquels la page est jointe, en plus de son adresse IP, de « nom-du-pi », « nom-du-pi.local »… :
# séparés par des virgules (nom donné par la box, alias DNS). Tout autre nom est refusé (DNS rebinding).
EXTRA_HOSTS = {h.strip().lower().rstrip(".") for h in os.environ.get("AUDIOPITX_WEB_HOSTS", "").split(",") if h.strip()}
# « .box » seul n'y est plus : c'est aussi un domaine public, qu'un site pourrait faire pointer vers le Pi (un nom donné
# par une box en « .box » se déclare dans AUDIOPITX_WEB_HOSTS)
HOST_SUFFIXES = ("", ".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain", ".fritz.box")
IP_HOST_RX = re.compile(r"^(\d{1,3}(\.\d{1,3}){3}|\[[0-9a-f:.]+(%[\w.-]+)?\])$")
# Le navigateur ne charge rien d'ailleurs que du Pi et n'envoie rien ailleurs : un texte piégé (nom d'un lecteur, d'un
# réseau Wi-Fi…) qui passerait à travers l'échappement ne pourrait ni prendre un script, ni transmettre des réglages
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
# Illustration d'un plugin (SVG venu peut-être d'une archive) : ouverte seule dans un onglet, elle n'exécute rien
SVG_CSP = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
SEC_HEADERS = (("X-Frame-Options", "DENY"), ("Content-Security-Policy", CSP),
               ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "same-origin"))
CLK_TCK = os.sysconf("SC_CLK_TCK")

FIELDS = {
    "VBAN_IP":       r"^[A-Za-z0-9.\-]{1,253}$",
    "VBAN_PORT":     r"^[0-9]{1,5}$",
    "VBAN_STREAM":   r"^[A-Za-z0-9_\-]{1,16}$",
    # ni « file: » ni « tee: », même au milieu du nom : ces entrées d'ALSA écrivent un fichier, et le moteur est root ;
    # ni « null » : lue sans jamais attendre, elle ferait tourner le moteur en boucle à priorité temps réel
    "VBAN_DEVICE":   r"^(?!(?:.*[:=,])?(?:file|tee|null)(?:[:,]|$))[A-Za-z0-9:=,_.\-]{1,100}$",
    "VBAN_RATE":     r"^(44100|48000|88200|96000)$",
    "VBAN_CHANNELS": r"^(1|2)$",
    "VBAN_FORMAT":   r"^(16I|24I)$",
    "VBAN_BUFSIZE":  r"^(256|512|1024|2048|4096)$",
    "VBAN_PERIOD":   r"^(0|64|128|256|512|1024)$",
    "ADC_MCLK":      r"^(auto|0|1)$",
}

# Égaliseur paramétrique 4 bandes, mêmes bornes que audiopitx-engine.
# (fmin, fmax, plateau possible, plateau par défaut, fréquence par défaut, Q par défaut)
EQ_BANDS = [(20, 2000, True, 1, 100.0, 0.71), (40, 8000, False, 0, 400.0, 1.0),
            (200, 16000, False, 0, 2500.0, 1.0), (1000, 20000, True, 1, 8000.0, 0.71)]
EQ_FLAGS = {"bypass"}                       # clés 0/1
# clé JSON -> (clé du fichier, min, max, défaut)
# in_gain : gain d'entrée (avant l'égaliseur et les vumètres d'entrée, appliqué aussi en bypass), même fichier
# que l'égaliseur : appliqué en direct, enregistré 2 s après le dernier changement
EQ = {"bypass": ("EQ_BYPASS", 0, 1, 0), "gain": ("EQ_GAIN", -24, 12, 0.0), "in_gain": ("IN_GAIN", -24, 12, 0.0)}
for _i, (_lo, _hi, _can, _sh, _f, _q) in enumerate(EQ_BANDS, 1):
    if _can:
        EQ[f"b{_i}_shelf"] = (f"EQ_B{_i}_SHELF", 0, 1, _sh)       # 1 = plateau, 0 = cloche
    EQ[f"b{_i}_gain"] = (f"EQ_B{_i}_GAIN", -12, 12, 0.0)
    EQ[f"b{_i}_freq"] = (f"EQ_B{_i}_FREQ", _lo, _hi, _f)
    EQ[f"b{_i}_q"] = (f"EQ_B{_i}_Q", 0.3, 5, _q)
    EQ[f"b{_i}_kill"] = (f"EQ_B{_i}_KILL", 0, 1, 0)                # 1 = bande coupée (-40 dB)
    EQ[f"b{_i}_byp"] = (f"EQ_B{_i}_BYPASS", 0, 1, 0)               # 1 = bande neutre (0 dB)
    EQ_FLAGS |= {f"b{_i}_shelf", f"b{_i}_kill", f"b{_i}_byp"}
# Égaliseur graphique 10 bandes (31 Hz à 16 kHz), avec son propre bypass : indépendant du paramétrique
GEQ_FREQS = (31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
EQ["geq_bypass"] = ("GEQ_BYPASS", 0, 1, 0)
for _i in range(1, len(GEQ_FREQS) + 1):
    EQ[f"geq_{_i}"] = (f"GEQ_{_i}", -12, 12, 0.0)
EQ["geq_on"] = ("GEQ_ON", 0, 1, 0)          # plugin « Égaliseur 10 bandes » activé : écrit par la page seule
EQ_FLAGS |= {"geq_bypass", "geq_on"}
# Filtre résonant (plugin « Filtre résonant »), après le 10 bandes : type 0 passe-bas, 1 passe-haut, 2 passe-bande ;
# pente 0 = 12 dB par octave, 1 = 24 ; résonance 0 à 100 % ; bypass par défaut : activer le plugin ne change rien
EQ["flt_on"] = ("FLT_ON", 0, 1, 0)          # plugin activé : écrit par la page seule
EQ["flt_bypass"] = ("FLT_BYPASS", 0, 1, 1)
EQ["flt_type"] = ("FLT_TYPE", 0, 2, 0)
EQ["flt_slope"] = ("FLT_SLOPE", 0, 1, 0)
EQ["flt_freq"] = ("FLT_FREQ", 20, 20000, 1000.0)
EQ["flt_res"] = ("FLT_RES", 0, 100, 25.0)
EQ["flt_gain"] = ("FLT_GAIN", -24, 12, 0.0)
EQ_FLAGS |= {"flt_on", "flt_bypass", "flt_slope"}
# Filtre 2, en série après le filtre 1 (plugin « Filtre résonant » 2.0) : mêmes réglages ; kill de chaque filtre (la
# bande qu'il laisse passer est retirée : passe-bas -> passe-haut, passe-haut -> passe-bas, passe-bande -> réjecteur)
EQ["flt_kill"] = ("FLT_KILL", 0, 1, 0)
EQ["flt2_bypass"] = ("FLT2_BYPASS", 0, 1, 1)
EQ["flt2_type"] = ("FLT2_TYPE", 0, 2, 1)
EQ["flt2_slope"] = ("FLT2_SLOPE", 0, 1, 0)
EQ["flt2_freq"] = ("FLT2_FREQ", 20, 20000, 150.0)
EQ["flt2_res"] = ("FLT2_RES", 0, 100, 25.0)
EQ["flt2_gain"] = ("FLT2_GAIN", -24, 12, 0.0)
EQ["flt2_kill"] = ("FLT2_KILL", 0, 1, 0)
EQ_FLAGS |= {"flt_kill", "flt2_bypass", "flt2_slope", "flt2_kill"}
# Égaliseur paramétrique (bypass, gain, b1_ à b4_) : en service tant que le plugin « Égaliseur paramétrique » est activé
EQ["eq_on"] = ("EQ_ON", 0, 1, 0)            # plugin activé : écrit par la page seule
EQ_FLAGS |= {"eq_on"}
# Écho et réverbération (plugin « Écho et réverbération »), après le filtre : niveaux = envois (0 à 100 %) ; écho :
# temps (ms), répétitions (%), tonalité (Hz), ping-pong ; réverbération : taille et amortissement (%), durée RT60 (s),
# pré-délai (ms) ; bypass commun, par défaut : activer le plugin ne change rien
EQ["fx_on"] = ("FX_ON", 0, 1, 0)            # plugin activé : écrit par la page seule
EQ["fx_bypass"] = ("FX_BYPASS", 0, 1, 1)
EQ["echo_level"] = ("ECHO_LEVEL", 0, 100, 20.0)
EQ["echo_time"] = ("ECHO_TIME", 10, 2000, 350.0)
EQ["echo_fb"] = ("ECHO_FB", 0, 95, 30.0)
EQ["echo_tone"] = ("ECHO_TONE", 500, 20000, 6000.0)
EQ["echo_ping"] = ("ECHO_PING", 0, 1, 0)
EQ["rev_level"] = ("REV_LEVEL", 0, 100, 25.0)
EQ["rev_size"] = ("REV_SIZE", 0, 100, 60.0)
EQ["rev_time"] = ("REV_TIME", 0.2, 10, 2.0)
EQ["rev_damp"] = ("REV_DAMP", 0, 100, 40.0)
EQ["rev_pre"] = ("REV_PRE", 0, 250, 20.0)
EQ_FLAGS |= {"fx_on", "fx_bypass", "echo_ping"}
# Délai analogique (plugin « Délai analogique »), avant l'écho : bande (0) ou BBD (1), temps (ms), répétitions (%, au-delà
# de 100 : auto-oscillation tenue par la saturation), mélange (%, 0 = son direct seul, 100 = répétitions seules),
# tonalité et coupe-bas des répétitions (Hz), saturation et modulation (%) ; en bypass par défaut
EQ["dly_on"] = ("DLY_ON", 0, 1, 0)          # plugin activé : écrit par la page seule
EQ["dly_bypass"] = ("DLY_BYPASS", 0, 1, 1)
EQ["dly_mode"] = ("DLY_MODE", 0, 1, 0)
EQ["dly_time"] = ("DLY_TIME", 10, 2000, 350.0)
EQ["dly_fb"] = ("DLY_FB", 0, 110, 35.0)
EQ["dly_mix"] = ("DLY_MIX", 0, 100, 30.0)
EQ["dly_tone"] = ("DLY_TONE", 500, 20000, 4500.0)
EQ["dly_low"] = ("DLY_LOW", 20, 1000, 80.0)
EQ["dly_drive"] = ("DLY_DRIVE", 0, 100, 20.0)
EQ["dly_mod"] = ("DLY_MOD", 0, 100, 20.0)
EQ_FLAGS |= {"dly_on", "dly_bypass"}
# Sirène dub (plugin « Sirène dub »), après les filtres, avant le délai : oscillateur (0 sinus, 1 triangle, 2 carré,
# 3 dent de scie), hauteur (Hz), modulation (0 sinus, 1 triangle, 2 carré, 3 rampe montante, 4 descendante ; vitesse
# en Hz, profondeur en demi-tons), glissé pendant le relâchement (demi-tons), attaque et relâchement (ms), tonalité
# (Hz), niveau (dBFS). Le déclenchement passe par /api/siren, jamais par ce fichier
EQ["sir_on"] = ("SIR_ON", 0, 1, 0)          # plugin activé : écrit par la page seule
EQ["sir_wave"] = ("SIR_WAVE", 0, 3, 2)
EQ["sir_pitch"] = ("SIR_PITCH", 30, 5000, 600.0)
EQ["sir_lfo"] = ("SIR_LFO", 0, 4, 1)
EQ["sir_rate"] = ("SIR_RATE", 0.05, 40, 4.0)
EQ["sir_depth"] = ("SIR_DEPTH", 0, 24, 5.0)
EQ["sir_sweep"] = ("SIR_SWEEP", -36, 36, -12.0)
EQ["sir_attack"] = ("SIR_ATTACK", 1, 2000, 5.0)
EQ["sir_release"] = ("SIR_RELEASE", 5, 8000, 600.0)
EQ["sir_tone"] = ("SIR_TONE", 200, 20000, 6000.0)
EQ["sir_level"] = ("SIR_LEVEL", -60, -3, -18.0)
EQ_FLAGS |= {"sir_on"}
# Sons 8 bits (même plugin), réglages du son en cours : onde (0, 1, 2 impulsion 12,5, 25, 50 % ; 3 triangle ; 4 bruit ; 5 bruit
# métallique), hauteur de départ (Hz), glissé jusqu'à la fin (demi-tons), motif (0 à 7) et sa vitesse (notes par seconde), durée
# (ms), tenue avant la descente (%) ; niveau (dBFS) commun à tous ; numéro du son choisi (0 : aucun). Joués par /api/siren
EQ["chp_wave"] = ("CHP_WAVE", 0, 5, 2)
EQ["chp_pitch"] = ("CHP_PITCH", 30, 5000, 880.0)
EQ["chp_slide"] = ("CHP_SLIDE", -48, 48, 0.0)
EQ["chp_seq"] = ("CHP_SEQ", 0, 7, 1)
EQ["chp_rate"] = ("CHP_RATE", 1, 40, 14.0)
EQ["chp_len"] = ("CHP_LEN", 20, 3000, 450.0)
EQ["chp_hold"] = ("CHP_HOLD", 0, 100, 15.0)
EQ["chp_level"] = ("CHP_LEVEL", -60, -3, -18.0)
EQ["chp_sel"] = ("CHP_SEL", 0, 8, 1)
CHIP_KEYS = ("chp_wave", "chp_pitch", "chp_slide", "chp_seq", "chp_rate", "chp_len", "chp_hold")   # gardés pour chaque son
# Limiteur de sortie, dernier traitement, après le gain général : les crêtes vraies sont retenues à -1 dBTP au lieu d'être coupées
EQ["lim_on"] = ("LIM_ON", 0, 1, 0)
EQ_FLAGS |= {"lim_on"}
# Mixage (plugin « Mixage »), à la place des effets en série : deux voies (in : l'entrée son, sir : la sirène) avec fader
# (dB, -40 = fermé), coupure et un départ par effet (%, après le fader, ou avant : pre) ; un retour par effet (fader et
# coupure). Routage : filtre en départ (0), en série sur l'entrée (1) ou sur la sirène (2) ; retour d'un effet envoyé dans
# un effet suivant, jamais dans un précédent (pas de boucle). En bypass par défaut : activer le plugin ne change rien
MIX_FX = ("flt", "dly", "echo", "rev")      # dans l'ordre de la chaîne
EQ["mix_on"] = ("MIX_ON", 0, 1, 0)          # plugin activé : écrit par la page seule
EQ["mix_bypass"] = ("MIX_BYPASS", 0, 1, 1)
EQ["mix_flt_pos"] = ("MIX_FLT_POS", 0, 2, 0)
EQ_FLAGS |= {"mix_on", "mix_bypass"}
for _c, _s in (("in", {}), ("sir", {"echo": 50.0, "rev": 30.0})):
    EQ[f"mix_{_c}_level"] = (f"MIX_{_c.upper()}_LEVEL", -40, 6, 0.0)
    for _k in ("mute", "pre"):
        EQ[f"mix_{_c}_{_k}"] = (f"MIX_{_c.upper()}_{_k.upper()}", 0, 1, 0)
        EQ_FLAGS |= {f"mix_{_c}_{_k}"}
    for _k in MIX_FX:
        EQ[f"mix_{_c}_{_k}"] = (f"MIX_{_c.upper()}_{_k.upper()}", 0, 100, _s.get(_k, 0.0))
for _i, _c in enumerate(MIX_FX):
    EQ[f"mix_{_c}_ret"] = (f"MIX_{_c.upper()}_RET", -40, 6, 0.0)
    for _k in ("mute",) + MIX_FX[_i + 1:]:
        EQ[f"mix_{_c}_{_k}"] = (f"MIX_{_c.upper()}_{_k.upper()}", 0, 1, 0)
        EQ_FLAGS |= {f"mix_{_c}_{_k}"}
EQ_INTS = {"flt_type", "flt2_type", "dly_mode", "sir_wave", "sir_lfo", "chp_wave", "chp_seq", "chp_sel", "mix_flt_pos"}   # valeurs entières (choix)
EQ_SERVER = {"eq_on", "geq_on", "flt_on", "fx_on", "dly_on", "sir_on", "mix_on"}   # jamais pris d'une requête ni d'une sauvegarde
# Traitements du moteur mis en service par un plugin (« dsp » de plugin.json) : clé d'activation, et réglages remis
# à leur valeur par défaut quand plus aucun plugin installé ne le déclare
DSP_KEYS = {"peq": ("eq_on", ["bypass"] + [k for k in EQ if re.match(r"b\d_", k)]),   # gain : gain de sortie, à part
            "geq10": ("geq_on", [k for k in EQ if k.startswith("geq_") and k != "geq_on"]),
            "filter": ("flt_on", [k for k in EQ if k.startswith(("flt_", "flt2_")) and k != "flt_on"]),
            "echo": ("fx_on", ["fx_bypass"] + [k for k in EQ if k.startswith(("echo_", "rev_"))]),
            "delay": ("dly_on", [k for k in EQ if k.startswith("dly_") and k != "dly_on"]),
            "siren": ("sir_on", [k for k in EQ if k.startswith(("sir_", "chp_")) and k != "sir_on"]),
            "mixer": ("mix_on", [k for k in EQ if k.startswith("mix_") and k != "mix_on"])}


def host_allowed(host):
    """Nom de la requête (en-tête Host, port retiré) : adresse IP, nom du Pi (seul ou avec un suffixe de réseau
    local), localhost ou nom déclaré dans AUDIOPITX_WEB_HOSTS. Un site extérieur qui ferait pointer son propre
    nom vers le Pi (DNS rebinding) est ainsi refusé : il ne peut ni lire ni piloter la page."""
    h = (host or "").strip().lower()
    if not h:
        return True                         # client HTTP/1.0 sans Host (pas un navigateur)
    if not h.startswith("["):
        h = h.rsplit(":", 1)[0]
    elif "]:" in h:
        h = h.rsplit(":", 1)[0]
    h = h.rstrip(".")
    if IP_HOST_RX.match(h) or h == "localhost" or h in EXTRA_HOSTS:
        return True
    me = os.uname().nodename.lower()
    return any(h == me + s for s in HOST_SUFFIXES)


def run(*cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except Exception as e:
        return str(e)
    finally:
        if cmd and cmd[0] == "systemctl":       # service activé, désactivé… : activations relues
            systemd.invalidate()


_CACHE = {}


def update_hint():
    """Mise à jour publiée ? (pour l'en-tête de la page et l'appli : lu toutes les 30 s au plus)"""
    try:
        u = update.summary()
    except Exception:
        return None
    j = u.get("job") or {}
    return {"available": u["available"], "name": (u.get("latest") or {}).get("name"),
            "job": j.get("state") if j.get("state") == "running" else None}


def update_loop():
    """Vérification des mises à jour : 2 min après le démarrage, puis au plus une fois par jour."""
    time.sleep(120)
    while True:
        try:
            if update.due():
                update.check()
                _CACHE.pop("update", None)
        except Exception as e:
            print("Mises à jour :", e, flush=True)
        time.sleep(600)


def cached(key, ttl, fn):
    """Résultat de fn() gardé ttl secondes : la page interroge le statut toutes les 2 s, et chaque
    commande lancée coûte des dizaines de ms de processeur sur un Pi 2."""
    now = time.monotonic()
    hit = _CACHE.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    val = fn()
    _CACHE[key] = (now, val)
    return val


SVC_PROPS = "ActiveState,SubState,UnitFileState,MainPID,NRestarts,ActiveEnterTimestamp,ActiveEnterTimestampMonotonic"


def services():
    """État des services, demandé directement à systemd (audiopitx_systemd : sans lancer systemctl, qui coûtait
    ~0,3 s de processeur par relevé sur un Pi 2) ; mêmes propriétés et mêmes textes que `systemctl show`."""
    return systemd.show((SERVICE, VB_SERVICE, SS_SERVICE, DL_SERVICE, SC_SERVICE, AP_SERVICE, SC_DEBIAN), SVC_PROPS.split(","))


def read_file(path, default=""):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return default


def read_shared(path, limit=256 * 1024):
    """Fichier publié dans /dev/shm par un service sans droits : fichier ordinaire seulement (pas de lien vers un
    fichier de root, pas de tube qui bloquerait la page), taille bornée."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return ""
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return ""
        return os.read(fd, limit).decode("utf-8", "replace")
    except OSError:
        return ""
    finally:
        os.close(fd)


KV_RX = re.compile(r"^\s*([A-Z][A-Z0-9_]*)=(.*)$", re.M)     # chiffres compris : EQ_B1_GAIN…
_KV = {}


def read_kv(path):
    """Fichier KEY=VALUE ; relu seulement s'il a changé (le statut en lit cinq toutes les 2 s)."""
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        key = None
    hit = _KV.get(path)
    if key and hit and hit[0] == key:
        return dict(hit[1])
    kv = {m.group(1): m.group(2).strip().strip('"') for m in KV_RX.finditer(read_file(path))}
    if key:
        _KV[path] = (key, kv)
    return dict(kv)


_WRITE_LOCK = threading.Lock()             # deux demandes à la fois : même fichier temporaire


def write_atomic(path, txt):
    if os.path.dirname(path) == RUN:
        os.makedirs(RUN, mode=0o755, exist_ok=True)
    tmp = path + ".tmp"
    with _WRITE_LOCK:
        with open(tmp, "w") as f:
            f.write(txt)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)


def mclk_supported():
    """Horloge SCKI fournie par le Pi (PCM1802 sans quartz) : périphériques BCM2835 à 0x7e000000, donc Pi 2, 3
    et 4 (et Zero 2 W, CM3, CM4) ; pas le Pi 5, dont les horloges et GPIO sont sur le RP1."""
    try:
        with open("/proc/device-tree/soc/ranges", "rb") as f:
            return f.read(4) == b"\x7e\x00\x00\x00"
    except OSError:
        return False


def read_conf():
    return read_kv(CONF)


_CONF_LOCK = threading.Lock()              # deux enregistrements à la fois (page et appli) : aucun perdu


def write_conf(new, path=CONF):
    with _CONF_LOCK:
        lines, seen = [], set()
        txt = read_file(path)
        # « \n » seulement : splitlines couperait aussi un nom contenant U+0085 ou U+2028, et doublerait sa ligne
        for line in txt.removesuffix("\n").split("\n") if txt else ():
            m = re.match(r"^\s*([A-Z][A-Z0-9_]*)=", line)
            if m and m.group(1) in new:
                lines.append(f"{m.group(1)}={new[m.group(1)]}\n")
                seen.add(m.group(1))
            else:
                lines.append(line + "\n")
        lines += [f"{k}={v}\n" for k, v in new.items() if k not in seen]
        write_atomic(path, "".join(lines))


def read_state(path, max_age, limit=256 * 1024):
    """État JSON publié par un service, ou None s'il est absent, abîmé ou daté de plus de max_age secondes."""
    d = plugins.parse_state(read_shared(path, limit))
    return d if d is not None and plugins.state_age(d) <= max_age else None


def sendspin_info(svc):
    """Réglages, service et état de la passerelle Sendspin."""
    return {"installed": os.path.exists(SS_PYTHON), "conf": read_kv(SS_CONF),
            "service": svc.get("ActiveState", "inactive"), "status": read_state(SS_STATUS, 4)}


def dlna_info(svc):
    """Réglages, service et état du flux DLNA."""
    return {"installed": os.path.exists(DL_SCRIPT), "conf": read_kv(DL_CONF),
            "service": svc.get("ActiveState", "inactive"), "status": read_state(DL_STATUS, 4)}


def airplay_info(svc):
    """Réglages, service et état du flux AirPlay."""
    return {"installed": os.path.exists(AP_SCRIPT), "conf": read_kv(AP_CONF),
            "service": svc.get("ActiveState", "inactive"), "status": read_state(AP_STATUS, 4)}


def dlna_cmd(cmd, timeout=20):
    return flow_cmd("DLNA", DL_CONF, 8930, cmd, timeout)


def airplay_cmd(cmd, timeout=20):
    return flow_cmd("AirPlay", AP_CONF, 8931, cmd, timeout)


def flow_cmd(name, conf, default, cmd, timeout):
    """Commande au service d'un flux (lecture, arrêt, volume, recherche) ; renvoie (code HTTP, réponse)."""
    try:
        port = int(read_kv(conf).get(name.upper() + "_PORT") or default)
    except ValueError:
        port = default
    req = urllib.request.Request(f"http://127.0.0.1:{port}/local/cmd", data=json.dumps(cmd).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {"error": f"HTTP {e.code}"}
    except (OSError, ValueError) as e:
        return 503, {"error": f"service {name} injoignable ({getattr(e, 'reason', e)})"}


def sc_fields(body):
    """Réglages Snapcast vérifiés : (valeurs, champs refusés)."""
    new, errors = {}, []
    for k, rx in SC_FIELDS.items():
        v = body.get(k, "")
        v = "" if isinstance(v, bool) or not isinstance(v, (str, int)) else str(v).strip()
        (new.__setitem__(k, v) if re.match(rx, v) and len(v) <= 253 else errors.append(k))
    if "SNAPCAST_BUFFER" in new and not 100 <= int(new["SNAPCAST_BUFFER"]) <= 5000:
        errors.append(new.pop("SNAPCAST_BUFFER") and "SNAPCAST_BUFFER")
    if "SNAPCAST_PORT" in new and int(new["SNAPCAST_PORT"]) > 65535:
        errors.append(new.pop("SNAPCAST_PORT") and "SNAPCAST_PORT")
    return new, errors


def snapcast_info(svc, debian):
    """Réglages, service et état du flux Snapcast (serveur intégré ou envoi vers un serveur existant)."""
    return {"installed": os.path.exists(SC_SCRIPT), "server_installed": os.path.exists(SC_SERVER),
            "conf": read_kv(SC_CONF), "service": svc.get("ActiveState", "inactive"),
            "debian_server": debian.get("ActiveState") == "active", "status": read_state(SC_STATUS, 4)}


def snapcast_rpc(method, params, timeout=3.0):
    """Appel à l'API de contrôle de snapserver (JSON-RPC sur TCP, une ligne par message) : serveur intégré sur le
    Pi, ou serveur existant. Les notifications reçues avant la réponse sont ignorées."""
    c = read_kv(SC_CONF)
    remote = c.get("SNAPCAST_MODE") == "remote"
    host = c.get("SNAPCAST_HOST", "") if remote else "127.0.0.1"
    try:
        port = int(c.get("SNAPCAST_RPC_PORT") or 1705)
    except ValueError:
        port = 1705
    if not host or not port:
        raise RuntimeError("API de contrôle du serveur Snapcast non renseignée")
    msg = json.dumps({"id": 1, "jsonrpc": "2.0", "method": method, "params": params}) + "\n"
    end = time.monotonic() + timeout
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.sendall(msg.encode())
        buf = b""
        while time.monotonic() < end:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("id") == 1:
                    if "error" in r:
                        e = r["error"]
                        raise RuntimeError(e.get("message", "erreur") if isinstance(e, dict) else str(e))
                    return r.get("result")
            if len(buf) > 1 << 20:
                break
    raise RuntimeError("pas de réponse du serveur Snapcast")


# ---------------------------------------------------------------- Égaliseur

def eq_clean(src):
    """Valeurs bornées ; une valeur absente ou invalide reprend sa valeur par défaut."""
    out = {}
    for k, (_, lo, hi, d) in EQ.items():
        try:
            v = float(src.get(k, d))
        except (TypeError, ValueError):
            v = d
        if not math.isfinite(v):
            v = d
        v = min(hi, max(lo, v))
        out[k] = int(v != 0) if k in EQ_FLAGS else int(round(v)) if k in EQ_INTS else round(v, 3)
    for i in range(1, len(EQ_BANDS) + 1):
        if out.get(f"b{i}_shelf"):          # plateau : Q limité à 2 (au-delà, bosse excessive)
            out[f"b{i}_q"] = min(out[f"b{i}_q"], 2.0)
    return out


_EQ_READ = {}                               # réglage nettoyé du dernier fichier lu, tant qu'il ne change pas


def read_eq():
    """Réglage en cours (tmpfs), sinon enregistré, sinon par défaut ; nettoyé seulement quand le fichier change :
    chaque réglage reçu (bouton tourné, MIDI) le relit, et le moteur l'applique dès qu'il est écrit."""
    for path in (EQ_LIVE, EQ_SAVED):
        try:
            st = os.stat(path)
        except OSError:
            continue
        key = (path, st.st_mtime_ns, st.st_size, st.st_ino)
        hit = _EQ_READ.get("eq")
        if hit and hit[0] == key:
            return dict(hit[1])
        kv = read_kv(path)
        eq = eq_clean({k: kv[f] for k, (f, *_) in EQ.items() if f in kv})
        _EQ_READ["eq"] = (key, dict(eq))
        return eq
    return eq_clean({})


def eq_text(eq):
    return ("# Gain d'entrée et égaliseur d'AudioPiTx (modifiés par la page web)\n"
            + "".join(f"{EQ[k][0]}={eq[k]}\n" for k in EQ))


class EqStore:
    """Applique tout de suite (tmpfs, lu par le moteur audio en moins de 5 ms) et n'écrit sur la
    carte SD que 2 s après le dernier changement : tourner un bouton ne l'use pas."""
    DELAY = 2.0

    def __init__(self):
        self.lock = threading.Lock()
        self.cond = threading.Condition()
        self.due = None                     # échéance de l'écriture sur la carte SD (time.monotonic), ou None
        threading.Thread(target=self._writer, daemon=True, name="eq-store").start()

    def set(self, eq, save=True):
        with self.lock:
            write_atomic(EQ_LIVE, eq_text(eq))
        if not save:                        # son 8 bits joué : seulement enregistré avec le prochain vrai réglage
            return
        with self.cond:                     # un seul fil pour l'écriture différée, pas un nouveau à chaque réglage
            self.due = time.monotonic() + self.DELAY
            self.cond.notify()

    def _writer(self):
        while True:
            with self.cond:
                while self.due is None or time.monotonic() < self.due:
                    self.cond.wait(None if self.due is None else max(0.0, self.due - time.monotonic()))
                self.due = None
            try:
                self.flush()
            except Exception as e:          # carte SD pleine ou en lecture seule : le réglage reste appliqué
                print("Égaliseur : enregistrement impossible :", e, flush=True)

    def flush(self):
        with self.cond:
            self.due = None
        with self.lock:
            if not os.path.exists(EQ_LIVE):
                return
            txt = eq_text(read_eq())
            if read_file(EQ_SAVED) != txt:
                write_atomic(EQ_SAVED, txt)


EQSTORE = EqStore()
EQ_LOCK = threading.Lock()                  # lecture + modification + écriture d'un changement partiel


def dsp_sync():
    """L'égaliseur paramétrique (« dsp » : peq), l'égaliseur 10 bandes (geq10), le filtre résonant (filter), l'écho avec
    la réverbération (echo), le délai analogique (delay) et le mixage (mixer) sont en service
    tant qu'un plugin qui les déclare est activé ; plugin désinstallé : leurs réglages repartent par défaut (bandes à
    0 dB, filtre, effets et mixage en bypass), comme ceux de tout plugin."""
    with EQ_LOCK:
        eq = read_eq()
        new = dict(eq)
        for block, (on_key, keys) in DSP_KEYS.items():
            installed, on = plugins.dsp_state(block)
            new[on_key] = int(on)
            if not installed:
                new.update({k: EQ[k][3] for k in keys})
        if new != eq:
            EQSTORE.set(eq_clean(new))
            EQSTORE.flush()
        if not new.get("sir_on"):
            SIREN.quiet()


class Siren:
    """Déclenchement de la sirène dub (plugin « Sirène dub ») : fichier RUN/siren lu par le moteur à chaque période,
    jamais enregistré. « Tenue » : la sirène sonne tant que le client renouvelle sa demande (au plus HOLD_S s sans
    nouvelle : client disparu, elle se relâche seule) ; « maintenue » : jusqu'à l'arrêt, LATCH_S s au plus."""
    HOLD_S = 2.5
    LATCH_S = 600
    PATH = os.path.join(RUN, "siren")
    CHIP = os.path.join(RUN, "chip")

    def __init__(self):
        self.lock = threading.Lock()
        self.mode, self.until = None, 0.0

    def _write(self, txt):
        write_atomic(self.PATH, txt)

    def state(self):
        with self.lock:
            if self.mode and time.monotonic() >= self.until:
                self.mode = None
            return {"gate": bool(self.mode), "mode": self.mode,
                    "left": round(max(0.0, self.until - time.monotonic()), 1) if self.mode else 0, "chip": self.chip_held()}

    def set(self, gate, mode="hold"):
        with self.lock:
            if not gate:
                self.mode, self.until = None, 0.0
                self._write("0\n")
            else:
                self.mode = "latch" if mode == "latch" else "hold"
                self.until = time.monotonic() + (self.LATCH_S if self.mode == "latch" else self.HOLD_S)
                self._write(f"1 {int(self.until * 1e9)}\n")
        return self.state()

    def toggle(self):
        return self.set(0) if self.state()["gate"] else self.set(1, "latch")

    def quiet(self):
        """Plus rien ne sonne : plugin désactivé."""
        self.set(0)
        if os.path.exists(self.CHIP):
            write_atomic(self.CHIP, "0\n")

    def chip_held(self):
        """Un son 8 bits est-il maintenu ? D'après la dernière demande : reste juste si la page a redémarré depuis."""
        try:
            return int(read_file(self.CHIP, "").split()[1]) > time.monotonic_ns()
        except (IndexError, ValueError):
            return False

    def chip(self, n, mode="once"):
        """Joue un son 8 bits : n de 1 à 8, son mémorisé par le plugin, qui devient le son en cours ; 0, le son en cours.
        mode : « once », une fois ; « latch », maintenu (rejoué sans fin, LATCH_S s au plus) ; « toggle », maintenu, ou arrêté
        s'il l'était ; « stop », arrêté ; « pad », comme un appui sur une touche de la console : joué une fois, ou, si un son
        est maintenu, mis à sa place (le même : arrêté). Ses réglages sont écrits d'abord : le moteur les relit dès qu'il voit la demande
        (fichier RUN/chip : son instant, et l'échéance d'un son maintenu). Renvoie les réglages du son ; ValueError si le
        plugin ne publie pas ce son."""
        with EQ_LOCK:
            eq = read_eq()
            if mode == "toggle":
                mode = "stop" if self.chip_held() else "latch"
            elif mode == "pad":
                mode = "once" if not self.chip_held() else "stop" if n in (0, eq.get("chp_sel")) else "latch"
            if mode == "stop":
                write_atomic(self.CHIP, "0\n")
                return {k: v for k, v in eq.items() if k.startswith("chp_")}
            if n:
                eq = eq_clean({**eq, **chip_sound(n), "chp_sel": n})
                EQSTORE.set(eq, save=False)
            now = time.monotonic_ns()
            write_atomic(self.CHIP, f"{now} {now + self.LATCH_S * 10**9}\n" if mode == "latch" else f"{now}\n")
        return {k: v for k, v in eq.items() if k.startswith("chp_")}


SIREN = Siren()


def chip_sound(n):
    """Son 8 bits n tel que le plugin « Sirène dub » le publie dans son état : « nom|wave=2,pitch=880,… »."""
    st = (plugins.running("siren") or {}).get("status") or {}
    vals = dict(v.split("=", 1) for v in str(st.get("data", {}).get(f"s{n}", "")).rpartition("|")[2].split(",") if "=" in v)
    out = {k: vals.get(k[4:]) for k in CHIP_KEYS}
    if None in out.values():
        raise ValueError("son 8 bits indisponible : plugin « Sirène dub » arrêté ou à mettre à jour")
    return out


def peq_migrate():
    """Mise à jour d'une version où l'égaliseur paramétrique faisait partie de la console : réglage
    enregistré sans EQ_ON, donc d'avant le plugin. Le plugin « Égaliseur paramétrique » est installé et activé, pour
    que l'égaliseur et ses réglages restent en place ; ensuite, EQ_ON est écrit et cela ne se refait plus (plugin
    désinstallé ou désactivé : il le reste). Installation neuve : aucun plugin, comme les autres."""
    kv = read_kv(EQ_SAVED) if os.path.exists(EQ_SAVED) else {}
    if not kv or "EQ_ON" in kv or "peq" in plugins.installed_ids():
        return
    plugins._install("catalog", "peq")
    if "peq" in plugins.installed_ids():
        plugins._set_enabled("peq", True)
        print("Égaliseur paramétrique : devenu un plugin, installé et activé (réglages conservés)", flush=True)


# ---------------------------------------------------------------- Écoute

class Monitor:
    """Écoute dans le navigateur et dans l'appli : tant qu'au moins un auditeur écoute, le flux audio commun du
    moteur est lu (par blocs d'environ 10 ms) et remis en paquets VBAN, le format de /api/listen : stéréo, 24 bits
    (toute la résolution du flux commun, pour les mesures) ou 16 bits (?bits=16). Sans auditeur, rien n'est lu."""
    KEEPALIVE = b"VBAN\x60" + bytes(23)        # paquet « service » de 28 octets, ignoré par la page
    RATES = (6000, 12000, 24000, 48000, 96000, 192000, 384000, 8000, 16000, 32000, 64000, 128000,
             256000, 512000, 11025, 22050, 44100, 88200, 176400, 352800, 705600)

    def __init__(self):
        self.subs = {}                          # file d'attente -> bits demandés
        self.lock = threading.Lock()
        self.wake = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        rd, nu, rest = None, {16: 0, 24: 0}, {16: b"", 24: b""}   # rest : début du prochain paquet
        while True:
            with self.lock:
                subs = dict(self.subs)
            if not subs:
                if rd is not None:
                    rd.close()
                    rd = None
                self.wake.wait(1.0)
                self.wake.clear()
                continue
            if rd is None:
                rd = bus.Reader(BUS)            # départ au son en cours
                rest = {16: b"", 24: b""}
            try:
                blk = rd.read(secs=0.01, timeout=0.5, max_frames=8192)
            except Exception as e:              # flux commun illisible : nouvel essai, la page continue
                print("Écoute :", e, flush=True)
                rd.close()
                rd = None
                time.sleep(1.0)
                continue
            if blk is None or blk.channels != 2 or blk.rate not in self.RATES:
                continue
            sr = self.RATES.index(blk.rate)
            for bits in rest:
                if bits not in subs.values():
                    rest[bits] = b""            # plus d'auditeur à ce format : rien de périmé pour le suivant
            for bits in set(subs.values()):
                fb = 2 * bits // 8
                fpp = min(256, 1436 // fb)
                # paquets pleins (comme ceux du flux VBAN) ; le reste attend le bloc suivant (<= 2,7 ms à 96 kHz)
                pcm = (b"" if blk.disc else rest[bits]) + bus.convert(blk.data, bits)
                full = len(pcm) // (fpp * fb) * fpp
                rest[bits] = pcm[full * fb:]
                pkts = []
                for o in range(0, full, fpp):
                    pkts.append(b"VBAN" + bytes((sr, fpp - 1, 1, 1 if bits == 16 else 2)) + b"AudioPiTx".ljust(16, b"\0")
                                + (nu[bits] & 0xFFFFFFFF).to_bytes(4, "little") + pcm[o * fb:(o + fpp) * fb])
                    nu[bits] += 1
                for q, b in subs.items():
                    if b != bits:
                        continue
                    for pk in pkts:
                        try:
                            q.put_nowait(pk)
                        except queue.Full:      # navigateur trop lent : paquet perdu pour lui seul
                            break

    def subscribe(self, bits=24):
        q = queue.Queue(maxsize=800)            # ~2 s de paquets à 96 kHz
        with self.lock:
            self.subs[q] = 16 if bits == 16 else 24
        self.wake.set()                         # lecture immédiate : le son arrive en < 0,1 s
        return q

    def unsubscribe(self, q):
        with self.lock:
            self.subs.pop(q, None)

    def listeners(self):
        with self.lock:
            return len(self.subs)

    def close(self):
        pass


MONITOR_HUB = None


# ---------------------------------------------------------------- Mesures

def vban_status():
    """État publié par le service VBAN (format transmis, compteurs), ou None s'il est arrêté."""
    return read_state(VB_STATUS, 2.5, 4096)


def read_level(vban=True):
    """Dernier relevé du moteur audio, ou None s'il est absent ou périmé (moteur arrêté). rate, bits, ch : format
    du flux commun. vban : compteurs du flux VBAN ajoutés (pk, err, drop, vban), comme avant la séparation."""
    d = read_state(LEVEL, 2.5)
    if d and vban:
        vb = vban_status() or {}
        d.update(vban=1 if vb else 0, pk=vb.get("pk", 0), err=vb.get("err", 0), drop=vb.get("drop", 0))
    return d


NO_LEVEL = '{"ok":false,"error":"Aucune mesure : moteur audio arrêté ou en démarrage"}'
LEVEL_T_RX = re.compile(r'^\{"t":([0-9.]+),')
_LVL = {"t": -1.0, "msg": NO_LEVEL, "vb_t": -1.0, "vb": ""}
_LVL_LOCK = threading.Lock()


def level_message():
    """Message des niveaux envoyé aux pages (SSE), 20 fois par seconde : le relevé du moteur tel quel, compteurs du
    flux VBAN ajoutés à la fin (mêmes clés que read_level), sans relire ni réécrire tout le JSON : dix fois moins de
    processeur. Partagé par les pages ouvertes : relu au plus toutes les 25 ms."""
    now = time.monotonic()
    with _LVL_LOCK:
        if now - _LVL["t"] < 0.025:
            return _LVL["msg"]
        if now - _LVL["vb_t"] >= 0.5:                # le service VBAN publie son état toutes les 0,5 s
            vb = vban_status() or {}
            _LVL["vb"] = ',"vban":%d,"pk":%s,"err":%s,"drop":%s}' % (
                1 if vb else 0, json.dumps(vb.get("pk", 0)), json.dumps(vb.get("err", 0)), json.dumps(vb.get("drop", 0)))
            _LVL["vb_t"] = now
        raw = read_shared(LEVEL).rstrip()
        m = LEVEL_T_RX.match(raw)
        if m and raw.endswith("}"):
            msg = raw[:-1] + _LVL["vb"] if time.time() - float(m.group(1)) <= 2.5 else NO_LEVEL
        else:                                        # relevé d'un autre format : relu en entier
            lv = read_level()
            msg = json.dumps(lv, separators=(",", ":")) if lv else NO_LEVEL
        _LVL.update(t=now, msg=msg)
        return msg


def vban_apply(restart=False):
    """Service VBAN en marche si VBAN_ENABLED vaut 1 (réglage enregistré), arrêté sinon ; restart : réglages
    relus. Le moteur et les autres flux ne sont pas touchés."""
    if read_conf().get("VBAN_ENABLED", "1") != "0":
        run("systemctl", "enable", VB_SERVICE)
        run("systemctl", "restart" if restart else "start", VB_SERVICE)
        return True
    run("systemctl", "disable", "--now", VB_SERVICE)
    return False


def proc_ticks(pid):
    try:
        f = read_file(f"/proc/{pid}/stat").rsplit(")", 1)[1].split()
        return int(f[11]) + int(f[12])
    except (IndexError, ValueError):
        return None


def udp_sndbuf_errors():
    rows = [l.split() for l in read_file("/proc/net/snmp").splitlines() if l.startswith("Udp:")]
    try:
        return int(dict(zip(rows[0][1:], rows[1][1:])).get("SndbufErrors", 0))
    except (IndexError, ValueError):
        return None


def capture_params():
    """Paramètres réels du flux de capture ALSA en cours."""
    out = []
    base = "/proc/asound"
    if os.path.isdir(base):
        for card in sorted(os.listdir(base)):
            p = os.path.join(base, card, "pcm0c", "sub0", "hw_params")
            if card.startswith("card") and os.path.exists(p):
                out.append({"card": read_file(os.path.join(base, card, "id")).strip(),
                            "hw_params": read_file(p).strip()})
    return out


_STATIC = {}
_SD = {"stat": None, "samples": deque(maxlen=289), "lock": threading.Lock()}     # relevés toutes les 5 min (24 h)


def sd_stat_path():
    """Compteurs du disque qui porte / (carte SD, ou disque USB si le Pi démarre dessus) : disque entier."""
    if _SD["stat"] is None:
        st = os.stat("/")
        part = os.path.realpath(f"/sys/dev/block/{os.major(st.st_dev)}:{os.minor(st.st_dev)}")
        disk = os.path.dirname(part) if os.path.exists(os.path.join(part, "partition")) else part
        _SD["stat"] = os.path.join(disk, "stat") if os.path.exists(os.path.join(disk, "stat")) else ""
    return _SD["stat"]


def sd_writes():
    """Écritures sur la carte : depuis le démarrage, et débit sur les dernières 24 h (relevés de la page web ;
    depuis le démarrage tant que la page tourne depuis moins de 10 min)."""
    path = sd_stat_path()
    f = read_file(path).split() if path else []
    if len(f) < 7:
        return None
    mib = int(f[6]) * 512 / 1048576                     # 7e champ : secteurs de 512 octets écrits
    now = time.monotonic()
    with _SD["lock"]:
        sm = _SD["samples"]
        if not sm or now - sm[-1][0] >= 300:
            sm.append((now, mib))
        t0, m0 = sm[0]
    up = float(read_file("/proc/uptime", "0").split()[0])
    if now - t0 >= 600:
        span, per_day = now - t0, (mib - m0) * 86400 / (now - t0)
    else:
        span, per_day = up, mib * 86400 / up if up > 0 else None
    return {"boot_mb": round(mib, 1), "day_mb": None if per_day is None else round(per_day, 1),
            "span_h": round(span / 3600, 1), "since_boot": now - t0 < 600}


def host_info():
    if not _STATIC:
        osr = dict(re.findall(r'^(\w+)="?([^"\n]*)"?$', read_file("/etc/os-release"), re.M))
        _STATIC.update(model=read_file("/proc/device-tree/model").strip("\x00\n ") or "Raspberry Pi",
                       os=osr.get("PRETTY_NAME", "Linux"), kernel=os.uname().release, hostname=os.uname().nodename,
                       machine=os.uname().machine)
    mem = dict(re.findall(r"^(\w+):\s+(\d+)", read_file("/proc/meminfo"), re.M))
    du = shutil.disk_usage("/")
    thr = re.search(r"0x([0-9a-fA-F]+)", cached("throttled", 10, lambda: run("vcgencmd", "get_throttled", timeout=3)))
    try:
        temp = round(int(read_file("/sys/class/thermal/thermal_zone0/temp", "0")) / 1000, 1)
    except ValueError:
        temp = None
    return dict(_STATIC,
                ip=(cached("ip", 30, lambda: run("hostname", "-I")).split() or [""])[0],
                uptime_s=int(float(read_file("/proc/uptime", "0").split()[0])),
                mem_total_mb=int(mem.get("MemTotal", 0)) // 1024,
                mem_avail_mb=int(mem.get("MemAvailable", 0)) // 1024,
                disk_total_gb=round(du.total / 1e9, 1), disk_free_gb=round(du.free / 1e9, 1),
                throttled=int(thr.group(1), 16) if thr else None,
                load=read_file("/proc/loadavg").split()[:3], temp_c=temp, sd=sd_writes(), usb=storage.info())


# ---------------------------------------------------------------- Santé des flux, qualité de la connexion

# Boîte noire : redémarrages, coupures de courant, services relancés… gardés d'un démarrage à l'autre
EVENTS = events.Events(os.path.join(update.LIB, "events.json"), os.path.join(RUN, "events-run.json"),
                       lambda path, txt: write_atomic(path, txt))
UNIT_NAMES = {SERVICE: "Moteur audio", VB_SERVICE: "Flux VBAN", "audiopitx-web": "Page web", SS_SERVICE: "Sendspin",
              DL_SERVICE: "DLNA", SC_SERVICE: "Snapcast", AP_SERVICE: "AirPlay"}


def events_read():
    units = [*UNIT_NAMES, *map(plugins.unit_name, plugins.installed_ids())]
    st = systemd.show(units, ("ActiveState", "NRestarts"))
    thr = re.search(r"0x([0-9a-fA-F]+)", cached("throttled", 10, lambda: run("vcgencmd", "get_throttled", timeout=3)))
    return ({u: (d.get("ActiveState"), int(d.get("NRestarts") or 0)) for u, d in st.items()},
            int(thr.group(1), 16) if thr else 0, RELEASE)


def unit_label(unit):
    """Nom affiché d'un service : le flux, ou le plugin (son nom, gardé même s'il a été retiré depuis)."""
    if unit in UNIT_NAMES:
        return UNIT_NAMES[unit]
    pid = unit.removeprefix(plugins.PREFIX).removesuffix(".service")
    try:
        return plugins.manifest_cached(os.path.join(plugins.ROOT, pid))["name"]
    except Exception:
        return pid


HEALTH_WINDOW = 60                          # s : les incidents comptent pendant une minute
_health = deque()                           # (instant, compteurs) relevés à chaque /api/status
_health_lock = threading.Lock()
SILENT_S = 15                               # s : flux en marche qui ne publie plus son état (service figé)
_silent = {}                                # flux -> (muet depuis, dernier relevé où il l'était)


def silent(fid, mute, now):
    """Flux dont le service tourne sans publier d'état depuis plus de SILENT_S ? (démarrage : quelques secondes)"""
    since, last = _silent.pop(fid, (now, now))
    if not mute:
        return False
    if now - last > SILENT_S:               # page fermée entre-temps : ce qui s'est passé depuis n'est pas connu
        since = now
    _silent[fid] = since, now
    return now - since > SILENT_S


def _health_counters(st):
    """Compteurs cumulés d'incidents, par flux (une hausse = un incident depuis le relevé précédent)."""
    em = st.get("emitter") or {}
    c = {"engine": {"xrun": em.get("xrun") or 0, "blown": em.get("blown") or 0}}
    if em.get("vban"):
        c["vban"] = {k: em.get(k) or 0 for k in ("lost", "err", "drop")}
        c["vban"]["sndbuf"] = st.get("udp_sndbuf_errors") or 0
    sc = (st.get("snapcast") or {}).get("status") or {}
    if sc:
        c["snapcast"] = {k: sc.get(k) or 0 for k in ("overflows", "lost", "jumps", "wrong_format")}
    ss = (st.get("sendspin") or {}).get("status") or {}
    if ss:
        c["sendspin"] = {k: ss.get(k) or 0 for k in ("dropped", "resyncs")}
    dl = (st.get("dlna") or {}).get("status") or {}
    if dl:
        c["dlna"] = {"relaunches": sum(r.get("relaunches") or 0 for r in dl.get("renderers") or [])}
    ap = (st.get("airplay") or {}).get("status") or {}
    if ap:
        c["airplay"] = {"relaunches": sum(d.get("relaunches") or 0 for d in ap.get("devices") or []),
                        "missed": sum(d.get("missed") or 0 for d in ap.get("devices") or []), "gaps": ap.get("gaps") or 0}
    return c


HEALTH_TXT = {"xrun": "débordement de la capture", "blown": "calcul instable, traitements remis à zéro", "lost": "son perdu", "err": "erreur d'envoi", "drop": "paquet sauté",
              "sndbuf": "tampon d'envoi UDP plein", "overflows": "serveur en retard (son sauté)",
              "jumps": "saut dans le flux", "wrong_format": "format refusé", "dropped": "bloc sauté",
              "resyncs": "recalage", "relaunches": "lecteur relancé", "missed": "paquet perdu", "gaps": "trou dans le son"}
FLOW_NAMES = {"engine": "Moteur audio", "vban": "VBAN", "snapcast": "Snapcast", "sendspin": "Sendspin", "dlna": "DLNA",
              "airplay": "AirPlay"}


def flow_health(st):
    """État de chaque flux en marche : ok, warn (incident dans la dernière minute, ou état dégradé) ou bad (arrêt,
    pas de signal). Les compteurs remis à zéro (service redémarré) ne comptent pas comme des incidents."""
    now = time.monotonic()
    cur = _health_counters(st)
    with _health_lock:
        _health.append((now, cur))
        while len(_health) > 1 and now - _health[1][0] >= HEALTH_WINDOW:
            _health.popleft()
        t0, base = _health[0]
    flows = []
    em, sv = st.get("emitter") or {}, st.get("service") or {}

    def add(fid, state, issues):
        flows.append({"id": fid, "name": FLOW_NAMES[fid], "state": state, "issues": issues})

    def incidents(fid):
        out = []
        for k, v in cur.get(fid, {}).items():
            d = v - base.get(fid, {}).get(k, v)
            if d > 0:
                out.append(f"{d} × {HEALTH_TXT[k]}")
        return out

    if sv.get("ActiveState") != "active" or not em:
        add("engine", "bad", ["moteur audio arrêté"])
    elif em.get("stall"):
        add("engine", "bad", ["pas de signal I2S (carte ADC)"])
    else:
        add("engine", "warn" if incidents("engine") else "ok", incidents("engine"))
    if em.get("vban"):
        iss = incidents("vban")
        exp, pps = em.get("expected_pps"), st.get("pps")
        if em.get("resolved") == 0:
            iss.append("destination introuvable")
        if exp and pps is not None and (st.get("pps_span_s") or 0) <= PPS_MAX_SPAN and pps < exp * 0.97:
            iss.append(f"débit {pps:.0f} paquets/s au lieu de {exp:.0f}")
        add("vban", "warn" if iss else "ok", iss)
    elif (st.get("conf") or {}).get("VBAN_ENABLED") != "0":
        add("vban", "bad", ["service VBAN arrêté"])
    for fid in ("snapcast", "sendspin", "dlna", "airplay"):
        info = st.get(fid) or {}
        conf = info.get("conf") or {}
        if conf.get(f"{fid.upper()}_ENABLED") != "1":
            continue
        stat_ = info.get("status")
        if info.get("service") not in ("active", None) and not stat_:
            add(fid, "bad", ["service arrêté"])
            continue
        iss = incidents(fid)
        if silent(fid, not stat_, now):
            iss.append(f"état non publié depuis plus de {SILENT_S} s")
        if fid == "snapcast" and stat_:
            ctl = stat_.get("control") or {}
            if ctl and not ctl.get("ok", True):
                iss.append("serveur Snapcast injoignable")
        if fid == "dlna" and stat_:
            iss += [f"{r.get('name')} : {r['error']}" for r in stat_.get("renderers") or [] if r.get("error") and r.get("desired")]
        if fid == "airplay" and stat_:
            iss += [f"{d.get('name')} : {d['error']}" for d in stat_.get("devices") or [] if d.get("error") and d.get("desired")]
        add(fid, "warn" if iss else "ok", iss)
    worst = "bad" if any(f["state"] == "bad" for f in flows) else "warn" if any(f["state"] == "warn" for f in flows) else "ok"
    return {"state": worst, "window_s": round(now - t0), "flows": flows}


class NetProbe:
    """Qualité de la connexion du Pi : liaison (Ethernet, Wi-Fi et son signal, point d'accès) et ping vers la box
    (passerelle par défaut) toutes les 10 s : perte et temps d'aller-retour sur les 30 dernières tentatives."""
    def __init__(self):
        self.lock = threading.Lock()
        self.pings = deque(maxlen=30)       # temps d'aller-retour, ms ; None = perdu
        self.gateway = None
        self.started = False

    @staticmethod
    def route():
        """(passerelle, interface) de la route par défaut."""
        try:
            with open("/proc/net/route") as f:
                for line in f.readlines()[1:]:
                    p = line.split()
                    if len(p) > 3 and p[1] == "00000000" and int(p[3], 16) & 2:
                        gw = socket.inet_ntoa(int(p[2], 16).to_bytes(4, "little"))
                        return gw, p[0]
        except (OSError, ValueError):
            pass
        return None, None

    def loop(self):
        while True:
            gw, _ = self.route()
            res = []
            if gw:
                out = run("ping", "-n", "-q", "-c", "3", "-i", "0.3", "-W", "1", gw, timeout=6)
                m = re.search(r"(\d+) packets transmitted, (\d+) received", out)
                avg = re.search(r"= [\d.]+/([\d.]+)/", out)
                if m:
                    sent, got = int(m.group(1)), int(m.group(2))
                    res = [float(avg.group(1)) if avg else None] * got + [None] * (sent - got)
            with self.lock:
                self.gateway = gw
                self.pings.extend(res)
            time.sleep(10)

    def info(self):
        if not self.started:
            self.started = True
            threading.Thread(target=self.loop, daemon=True).start()
        gw, dev = self.route()
        out = {"interface": dev, "gateway": gw}
        if not dev:
            ap = os.path.exists("/sys/class/net/wlan0") and wifi.AP_ADDR in cached("addrs", 5, lambda: run("hostname", "-I")).split()
            out["link"] = "ap" if ap else "none"
        elif dev.startswith(("eth", "en")):
            out["link"] = "ethernet"
        else:
            out["link"] = "wifi"
            try:
                for line in read_file("/proc/net/wireless").splitlines()[2:]:
                    p = line.split()
                    if p and p[0].rstrip(":") == dev:
                        out["signal"] = min(100, round(float(p[2]) / 70 * 100))   # qualité, sur 70 (pilote brcmfmac)
                        out["level_dbm"] = round(float(p[3]))
                        out["retries"] = int(p[8])
            except (ValueError, IndexError):
                pass
        with self.lock:
            pings = list(self.pings)
        ok = [v for v in pings if v is not None]
        out["ping"] = {"count": len(pings), "loss_pct": round(100 * (len(pings) - len(ok)) / len(pings)) if pings else None,
                       "avg_ms": round(sum(ok) / len(ok), 1) if ok else None, "max_ms": round(max(ok), 1) if ok else None}
        loss, avg, sig = out["ping"]["loss_pct"], out["ping"]["avg_ms"], out.get("signal")
        if out["link"] == "none" or (loss is not None and loss >= 30):
            q = "bad"
        elif (loss or 0) > 0 or (avg or 0) > 30 or (sig is not None and sig < 40):
            q = "warn"
        else:
            q = "ok"
        out["state"] = q
        return out


NET = NetProbe()


_rates = {"t": None, "ticks": {}, "cpu": {}}
_rates_lock = threading.Lock()
PPS_WINDOW = 5.0                            # s : le débit VBAN est mesuré sur les 5 dernières secondes
PPS_MAX_SPAN = 30.0                         # s : au-delà (page restée fermée), moyenne affichée mais pas jugée
_pps = deque()                              # relevés du service VBAN : (heure publiée, paquets, PID, heure de lecture)


def vban_pps(vb, now, samples):
    """(paquets par seconde, durée de la mesure en s) du flux VBAN, ou (None, None) tant qu'il n'y a pas 1 s de mesure.
    Le service publie son compteur toutes les 0,5 s : il est rapporté à l'heure publiée avec lui, pas à celle de la
    lecture (sur 2 s, le débit paraissait varier de ±20 % et donnait de fausses alertes). La mesure repart de zéro
    quand le service redémarre, que l'horloge du Pi est remise à l'heure ou que le flux n'est pas en cours."""
    if not vb or vb.get("state", "running") != "running" or vb.get("resolved") == 0:
        samples.clear()
        return None, None
    t, pk, pid = vb["t"], vb.get("pk") or 0, vb.get("pid")
    if samples:
        t1, pk1, pid1, now1 = samples[-1]
        if pid != pid1 or pk < pk1 or t < t1 or abs((t - t1) - (now - now1)) > 1.0:
            samples.clear()
    if not samples or t > samples[-1][0]:
        samples.append((t, pk, pid, now))
    while len(samples) > 1 and t - samples[1][0] >= PPS_WINDOW:
        samples.popleft()
    if len(samples) > 2 and t - samples[0][0] > PPS_MAX_SPAN:      # page rouverte : l'ancien relevé ne sert plus
        samples.popleft()
    span = samples[-1][0] - samples[0][0]
    if span < 1.0:
        return None, None
    return round((samples[-1][1] - samples[0][1]) / span, 1), round(span, 1)


def status(log=True):
    """État complet pour la page et l'appli Companion. log=False : sans le journal du moteur (journalctl coûte
    ~40 ms de processeur sur un Pi 2 ; la page ne l'affiche que dans l'onglet Système)."""
    allsvc = services()
    svc = {k: v for k, v in allsvc[SERVICE].items() if k != "UnitFileState"}
    vsvc = allsvc[VB_SERVICE]
    lv = read_level(vban=False)
    pids = {"engine": int(svc.get("MainPID") or 0), "vban": int(vsvc.get("MainPID") or 0)}
    with _rates_lock:                       # relevé VBAN lu sous le verrou : toujours dans l'ordre ; CPU sur au moins 1 s
        vb = vban_status()
        now = time.monotonic()
        pps, pps_span = vban_pps(vb, now, _pps)
        r = _rates
        if r["t"] is None or now - r["t"] >= 1.0:
            ticks = {k: (p, proc_ticks(p)) for k, p in pids.items() if p}
            if r["t"] is not None:
                dt = now - r["t"]
                r["cpu"] = {k: round((t - r["ticks"][k][1]) / CLK_TCK / dt * 100, 1) for k, (p, t) in ticks.items()
                            if t is not None and k in r["ticks"] and r["ticks"][k][0] == p
                            and r["ticks"][k][1] is not None}
            r.update(t=now, ticks=ticks)
        cpus = dict(r["cpu"])
    # CPU du moteur et du flux VBAN ensemble : comparable à l'ancien émetteur, qui faisait les deux
    cpu = round(sum(cpus.values()), 1) if "engine" in cpus else None
    host = host_info()
    since = None
    try:
        mono = int(svc.get("ActiveEnterTimestampMonotonic") or 0)
        if svc.get("ActiveState") == "active" and mono:
            since = max(0, int(float(read_file("/proc/uptime", "0").split()[0]) - mono / 1e6))
    except ValueError:
        pass
    emitter = None
    if lv:
        # Moteur (source, flux commun) et flux VBAN réunis sous « emitter », comme avant la séparation (page,
        # appli Companion) : bits, ch, fpp, compteurs = flux VBAN ; bus_bits, bus_ch = flux commun
        conf = read_conf()
        emitter = {k: lv.get(k) for k in ("version", "rate", "period", "buffer", "fmt", "xrun", "blown", "stall", "eq_src",
                                          "mclk", "adc", "lr_fix", "lr_switches", "bus", "frames", "bitperfect")}
        emitter.update(bus_bits=lv.get("bits"), bus_ch=lv.get("ch"), vban=1 if vb else 0,
                       vban_version=vb.get("version") if vb else None)
        bits = vb.get("bits") if vb else (24 if conf.get("VBAN_FORMAT") == "24I" else 16)
        ch = vb.get("ch") if vb else (1 if conf.get("VBAN_CHANNELS") == "1" else 2)
        fpp = vb.get("fpp") if vb else min(256, 1436 // (ch * bits // 8))
        emitter.update(bits=bits, ch=ch, fpp=fpp, pk=vb.get("pk", 0) if vb else 0, err=vb.get("err", 0) if vb else 0,
                       drop=vb.get("drop", 0) if vb else 0, lost=vb.get("lost", 0) if vb else 0,
                       resolved=vb.get("resolved") if vb else None)
        emitter["expected_pps"] = round(lv["rate"] / fpp, 1) if fpp and lv.get("rate") else None
        emitter["packet_bytes"] = 28 + fpp * ch * bits // 8
    out = {
        "version": VERSION,
        "release": RELEASE,
        "update": cached("update", 30, update_hint),
        "auth": auth.summary(),
        "service": svc,
        "vban_service": {k: v for k, v in vsvc.items() if k in ("ActiveState", "SubState", "UnitFileState",
                                                                "NRestarts")},
        "since_s": since,
        "emitter": emitter,
        "pps": pps,
        "pps_span_s": pps_span,
        "cpu": cpu,
        "cpu_detail": cpus,
        "udp_sndbuf_errors": udp_sndbuf_errors(),
        "listeners": MONITOR_HUB.listeners() if MONITOR_HUB else 0,
        "sendspin": sendspin_info(allsvc[SS_SERVICE]),
        "dlna": dlna_info(allsvc[DL_SERVICE]),
        "airplay": airplay_info(allsvc[AP_SERVICE]),
        "snapcast": snapcast_info(allsvc[SC_SERVICE], allsvc[SC_DEBIAN]),
        "conf": read_conf(),
        "host": host,
        "capture": capture_params(),
        "cards": read_file("/proc/asound/cards"),
        "devices": cached("devices", 60, lambda: [l for l in run("arecord", "-L").splitlines()
                                                  if re.match(r"^(plug)?hw:", l)]),
    }
    if log:
        out["log"] = cached("log", 3, lambda: run("journalctl", "-u", SERVICE, "-u", VB_SERVICE, "-n", "30", "--no-pager",
                                                  "-o", "short-iso"))
    out["health"] = flow_health(out)
    out["network"] = NET.info()
    out["events"] = EVENTS.summary()
    return out


_PAGE = {}


def packed(name, files, build):
    """Contenu fait à partir de fichiers, et sa version compressée : refait seulement si l'un d'eux change (mise à jour)."""
    key = tuple((st.st_mtime_ns, st.st_size) for st in map(os.stat, files))
    pg = _PAGE.get(name)
    if not pg or pg["key"] != key:
        raw = build().encode()
        pg = {"key": key, "raw": raw, "gz": gzip.compress(raw, 9, mtime=0),
              "etag": '"%s"' % hashlib.sha256(raw).hexdigest()[:32]}
        _PAGE[name] = pg
    return pg


def page():
    if os.path.exists(HTML):                # rassemblée par install.sh
        return packed("page", [HTML], lambda: read_file(HTML))
    return packed("page", web_page.files(), web_page.build)      # lancée depuis le dépôt, sans installation


def plugin_image(pid):
    """Illustration d'un plugin, prête à envoyer ; KeyError s'il n'en a pas."""
    path = plugins.image_path(pid)
    return packed("image-" + pid, [path], lambda: read_file(path))


def language(cookie, accept):
    """Langue de la page : celle choisie (cookie apx_lang), sinon la première du navigateur que la page connaît, sinon
    l'anglais. Sans en-tête Accept-Language (programme, pas un navigateur) : le français."""
    m = re.search(r"(?:^|;)\s*apx_lang=([a-z]{2})\s*(?:;|$)", cookie or "")
    if m and m.group(1) in LANGS:
        return m.group(1)
    wanted = []
    for i, part in enumerate((accept or "").split(",")[:20]):
        tag, _, q = part.strip().partition(";")
        try:
            weight = float(q.strip().removeprefix("q=")) if q else 1.0
        except ValueError:
            weight = 0.0
        if tag and weight > 0:
            wanted.append((-weight, i, tag[:2].lower()))
    return next((t for _, _, t in sorted(wanted) if t in LANGS), "en" if wanted else "fr")


def lang_js(lang):
    """/lang.js : rien à faire en français ; sinon le dictionnaire, puis le programme qui traduit la page."""
    if lang != "fr":
        files = [os.path.join(LANG_DIR, f"{lang}.json"), os.path.join(LANG_DIR, "lang.js")]
        try:
            return packed(lang, files, lambda: "window.APX_LANG=" + json.dumps(
                {"lang": lang, "t": json.loads(read_file(files[0]))}, ensure_ascii=False, separators=(",", ":"))
                + ";\n" + read_file(files[1]))
        except (OSError, ValueError) as e:             # fichier absent ou abîmé : page en français
            print(f"Langue « {lang} » indisponible : {e}", flush=True)
    return packed("fr", [], lambda: 'window.APX_LANG={"lang":"fr"};\n')


def power_later(action, held=None):
    def go():
        time.sleep(1.0)                     # laisse partir la réponse HTTP
        run("systemctl", action)
        if held:                            # arrêt refusé par systemd : le système est rendu aux autres opérations
            time.sleep(60)
            held.close()
    threading.Thread(target=go, daemon=True).start()


# ---------------------------------------------------------------- HTTP

UPLOAD = threading.BoundedSemaphore(1)       # envoi d'une archive de plugin : un seul à la fois


class Server(ThreadingHTTPServer):
    """Au plus MAX_CONN connexions servies en même temps : au-delà, la nouvelle est fermée aussitôt (la page et le
    son ne souffrent pas d'une avalanche de connexions ; chacune est de toute façon fermée après H.timeout muette)."""
    daemon_threads = True
    MAX_CONN = 200
    # Une seule adresse ne prend pas toutes les places : 200 connexions lentes d'un appareil bloquaient la page pour
    # tous (une page ouverte en tient une dizaine). Le Pi lui-même n'est pas compté : pages des plugins, contrôle de
    # santé d'une mise à jour.
    MAX_PER_ADDR = 48
    UNCOUNTED = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}

    def __init__(self, *a, **k):
        self.slots = threading.BoundedSemaphore(self.MAX_CONN)
        self.per_addr, self.addr_lock = {}, threading.Lock()
        super().__init__(*a, **k)

    def addr_take(self, addr):
        if addr in self.UNCOUNTED:
            return True
        with self.addr_lock:
            if self.per_addr.get(addr, 0) >= self.MAX_PER_ADDR:
                return False
            self.per_addr[addr] = self.per_addr.get(addr, 0) + 1
            return True

    def addr_free(self, addr):
        if addr in self.UNCOUNTED:
            return
        with self.addr_lock:
            n = self.per_addr.get(addr, 0) - 1
            if n > 0:
                self.per_addr[addr] = n
            else:
                self.per_addr.pop(addr, None)

    def service_actions(self):              # appelé par la boucle d'accueil, au plus tard toutes les 0,5 s
        watchdog.ping()

    def process_request(self, request, client_address):
        if not self.addr_take(client_address[0]):
            self.shutdown_request(request)
            return
        if not self.slots.acquire(blocking=False):
            self.addr_free(client_address[0])
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except RuntimeError:                # plus de fil possible : connexion refusée, la page continue
            self.slots.release()
            self.addr_free(client_address[0])
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()
            self.addr_free(client_address[0])


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True          # écoute et vumètres : chaque envoi part aussitôt
    # Connexion muette (rien reçu, requête jamais finie, écoute qui ne lit plus) fermée après 30 s : sans ce délai,
    # chacune gardait un fil pour toujours, et vers 250 connexions la page ne répondait plus (essais de robustesse)
    timeout = 30

    def log_message(self, *a):
        pass

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):   # navigateur ou appli parti avant la réponse : sans suite
            pass
        except TimeoutError:                # corps de requête jamais arrivé (délai « timeout ») : connexion fermée
            self.close_connection = True

    def client_key(self):
        """Adresse comptée pour la limite des essais de mot de passe. Les pages des plugins vérifient le mot de passe
        par 127.0.0.1 en donnant l'adresse de leur visiteur : sans cela, un visiteur qui se trompe bloquerait
        les pages de tous les plugins pour tout le monde."""
        addr = self.client_address[0]
        via = self.headers.get("X-AudioPiTx-Client")
        if via and addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            try:
                return auth.VIA_PLUGIN + str(ipaddress.ip_address(via.strip()))
            except ValueError:
                pass
        return addr

    def auth_ok(self):
        """True, False (401) ou None (trop d'essais depuis cette adresse : 429)."""
        return auth.verify(self.headers.get("Authorization", ""), self.client_key())

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:           # prévenu, le client n'envoie pas la requête suivante sur cette connexion
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def send_response(self, code, message=None):
        self.replied = True
        super().send_response(code, message)

    def answer(self, fn):
        """Sert une requête ; erreur inattendue : notée dans le journal et rendue en JSON (500), au lieu d'une
        connexion coupée sans explication."""
        self.replied = False
        try:
            fn()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            raise                           # client parti ou muet : voir handle()
        except Exception as e:
            traceback.print_exc()
            self.close_connection = True
            if not self.replied:
                self.send(500, {"error": f"erreur interne : {e}"})

    def drain(self):
        """Corps d'une requête refusée, lu et jeté : resté dans la connexion, il serait pris pour la requête suivante.
        Trop grand (ou de taille inconnue) : la connexion est fermée après la réponse."""
        try:
            n = int(self.headers.get("Content-Length", 0) or 0)
        except ValueError:
            n = -1
        if 0 <= n <= 1 << 16 and not self.headers.get("Transfer-Encoding"):
            self.rfile.read(n)
        else:
            self.close_connection = True

    def send_page(self, pg, ctype="text/html", vary="Accept-Encoding", csp=None):
        """La page (ou /lang.js) compressée (gzip : 50 Ko au lieu de 210), gardée en mémoire tant que le fichier ne change
        pas ; le navigateur la garde aussi et vérifie seulement qu'elle n'a pas changé (ETag, réponse 304 sans contenu)."""
        if self.headers.get("If-None-Match") == pg["etag"]:
            self.send_response(304)
            self.send_header("ETag", pg["etag"])
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Vary", vary)
            self.end_headers()
            return
        gz = "gzip" in (self.headers.get("Accept-Encoding") or "")
        data = pg["gz"] if gz else pg["raw"]
        self.send_response(200)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("ETag", pg["etag"])
        self.send_header("Vary", vary)
        if gz:
            self.send_header("Content-Encoding", "gzip")
        if csp:                             # s'ajoute à celle de la page (end_headers) : les deux s'appliquent
            self.send_header("Content-Security-Policy", csp)
        self.end_headers()
        self.wfile.write(data)

    def end_headers(self):
        for k, v in SEC_HEADERS:            # la page ne s'affiche pas dans le cadre d'un autre site (clics piégés)
            self.send_header(k, v)
        super().end_headers()

    # Ce qu'un plugin peut faire avec son jeton (champ « api » de son plugin.json) : méthode, chemin -> droit
    PLUGIN_API = {("GET", "/api/eq"): "eq", ("POST", "/api/eq"): "eq",
                  ("GET", "/api/siren"): "eq", ("POST", "/api/siren"): "eq",
                  ("GET", "/api/plugins"): "plugins", ("POST", "/api/plugins"): "plugins",
                  ("GET", "/api/storage"): "storage", ("POST", "/api/storage"): "storage"}

    def guard(self):
        self.plugin_api = None
        if self.headers.get("Transfer-Encoding"):        # corps par morceaux, pas lu ici : il serait pris pour la requête
            self.close_connection = True                 # suivante de la connexion
            self.send(411, {"error": "Content-Length obligatoire"})
            return False
        if not host_allowed(self.headers.get("Host")):
            self.close_connection = True
            self.drain()
            self.send(421, {"error": "nom d'hôte non reconnu : ouvrir la page par l'adresse IP ou le nom du Pi "
                                     "(autre nom : variable AUDIOPITX_WEB_HOSTS)"})
            return False
        tok = self.headers.get("X-AudioPiTx-Token")
        if tok:
            # Appel d'un plugin : son jeton seul compte (mot de passe de la page ou non), limité à ce qu'il a déclaré
            who = plugins.token_lookup(tok)
            need = self.PLUGIN_API.get((self.command, self.path.split("?", 1)[0]))
            if who and need in who[1]:
                self.plugin_api = who
                return True
            self.close_connection = True
            self.drain()
            self.send(403, {"error": "jeton de plugin invalide, ou droit non déclaré dans son plugin.json (« api »)"})
            return False
        ok = self.auth_ok()
        if ok:
            return True
        if ok is None:
            self.close_connection = True
            self.drain()
            data = json.dumps({"error": "trop d'essais de mot de passe : réessayer dans une minute"}).encode()
            self.send_response(429)
            self.send_header("Retry-After", str(auth.retry_after(self.client_key())))
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
            return False
        self.drain()
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="AudioPiTx"')
        self.send_header("Content-Length", "0")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        return False

    def captive(self):
        """Point d'accès de secours ouvert : toute adresse inconnue (test de connexion des téléphones, site
        quelconque) est renvoyée vers la page, qui s'ouvre alors seule (portail captif)."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        me = os.uname().nodename.lower()
        if not host or ":" in host or not host.strip("0123456789.") or host in (me, me + ".local", "localhost"):
            return False
        if cached("apmode", 3, lambda: wifi.read_state().get("mode")) != "ap":
            return False
        self.send_response(302)
        self.send_header("Location", f"http://{wifi.AP_ADDR}/")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def do_GET(self):
        self.answer(self.serve_get)

    def serve_get(self):
        if self.captive() or not self.guard():
            return
        path = self.path.split("?", 1)[0]
        query = dict(p.split("=", 1) for p in self.path.partition("?")[2].split("&") if "=" in p)
        if path == "/":
            self.send_page(page())
        elif path == "/lang.js":
            self.send_page(lang_js(language(self.headers.get("Cookie"), self.headers.get("Accept-Language"))),
                           "text/javascript", "Accept-Encoding, Accept-Language, Cookie")
        elif path == "/api/status":
            try:
                self.send(200, status(log=query.get("log") != "0"))
            except Exception as e:
                self.send(500, {"error": str(e)})
        elif path == "/api/auth":
            # Pages des plugins : elles transmettent l'en-tête Authorization et le nom (Host) de la requête reçue ;
            # même mot de passe et mêmes noms admis que la page
            if not host_allowed(self.headers.get("X-AudioPiTx-Host")):
                self.send(421, {"error": "nom d'hôte non reconnu"})
            else:
                self.send(200, {"ok": True, "password": auth.required()})
        elif path == "/api/config":
            self.send(200, read_conf())
        elif path == "/api/eq":
            self.send(200, read_eq())
        elif path == "/api/siren":
            self.send(200, SIREN.state())
        elif path in plugins.INSTRUMENT_API:      # carte d'un instrument (plugin) : son état, tel qu'il le publie
            pid = plugins.INSTRUMENT_API[path]
            st = plugins.instrument_state(pid)
            self.send(200 if st else 409, st or {"error": f"plugin « {plugins.INSTRUMENTS[pid]} » non activé"})
        elif path == "/api/level":
            self.stream_level()
        elif path == "/api/listen":
            self.stream_audio(16 if query.get("bits") == "16" else 24)
        elif path == "/api/report":
            # rapport anonyme : construit à la demande, jamais envoyé par le Pi (la page le montre et le copie)
            r = report.build(status(log=False), plugins.listing_for_plugins(), update.local_manifest())
            txt = report.text(r)
            self.send(200, {"data": r, "text": txt, "issue_url": report.issue_url(r, txt)})
        elif path == "/api/events":
            self.send(200, {"events": EVENTS.listing(unit_label)})
        elif path == "/api/update":
            self.send(200, update.summary())
        elif path == "/api/plugins":
            try:
                self.send(200, plugins.listing_for_plugins() if self.plugin_api else plugins.listing(query.get("id", "")))
            except Exception as e:
                self.send(500, {"error": str(e)})
        elif path == "/api/console":              # plugins qui ont une carte dans la console, s'ils sont en marche
            self.send(200, {k: plugins.running(k) for k in ("recorder", "echo", "peq", "eq10", "filter", "delay", "siren", *plugins.INSTRUMENTS, "mixer", "midi")})
        elif path == "/api/storage":              # clé ou disque USB des plugins (Enregistreur)
            self.send(200, storage.info())
        elif path == "/api/plugins/image":
            try:
                pg = plugin_image(query.get("id", ""))
            except (KeyError, OSError):
                self.send(404, {"error": "plugin inconnu"})
            else:
                self.send_page(pg, "image/svg+xml", csp=SVG_CSP)
        elif path == "/api/plugins/log":
            try:
                self.send(200, {"log": plugins.log(query.get("id", ""))})
            except KeyError:
                self.send(404, {"error": "plugin inconnu"})
        elif path == "/api/wifi":
            try:
                self.send(200, wifi.status())
            except Exception as e:
                self.send(500, {"error": str(e)})
        elif path == "/api/wifi/scan":
            try:
                self.send(200, {"networks": wifi.scan()})
            except (ValueError, RuntimeError) as e:
                self.send(409, {"error": str(e)})
        elif path == "/api/backup":
            with backup._LOCK:
                self.send(200, dict(backup.JOB) or {})
        elif path == "/api/backup/export":
            data = backup.export(sys.modules[__name__], query.get("secrets") == "1")
            name = f"audiopitx-{os.uname().nodename}-{time.strftime('%Y%m%d-%H%M')}.json"
            body = json.dumps(data, ensure_ascii=False, indent=1).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send(404, {"error": "introuvable"})

    def stream_level(self):
        """Niveaux en continu (Server-Sent Events), 20 fois par seconde."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        last, last_t = None, 0.0
        bands = "bands=1" in self.path.partition("?")[2].split("&")     # page web : indicateurs du 10 bandes
        flag_t = 0.0
        try:
            while True:
                if bands and time.monotonic() - flag_t >= 1:
                    flag_t = time.monotonic()
                    try:                    # le moteur ne calcule les niveaux par bande que si ce fichier est récent
                        with open(BANDS_FLAG, "w"):
                            pass
                        os.utime(BANDS_FLAG)
                    except OSError:
                        pass
                msg = level_message()
                now = time.monotonic()
                if msg != last or now - last_t > 5:
                    self.wfile.write(b"data: " + msg.encode() + b"\n\n")
                    self.wfile.flush()
                    last, last_t = msg, now
                time.sleep(0.05)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def stream_audio(self, bits=24):
        """Flux VBAN brut (paquets mis bout à bout) pour l'écoute dans le navigateur et l'appli : flux audio
        commun remis en paquets VBAN, stéréo, 24 bits (ou 16 bits : ?bits=16)."""
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        q = MONITOR_HUB.subscribe(bits)
        try:
            while True:
                try:
                    chunk = [q.get(timeout=1.0)]   # les paquets d'un bloc de 10 ms arrivent ensemble
                except queue.Empty:             # moteur arrêté : garde la connexion vivante
                    chunk = [Monitor.KEEPALIVE]
                while len(chunk) < 64:          # regroupe les paquets en attente
                    try:
                        chunk.append(q.get_nowait())
                    except queue.Empty:
                        break
                self.wfile.write(b"".join(chunk))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            MONITOR_HUB.unsubscribe(q)

    def do_POST(self):
        self.answer(self.serve_post)

    def serve_post(self):
        if not self.guard():
            return
        if self.headers.get("X-AudioPiTx") != "1":       # bloque les requêtes venues d'un autre site
            self.close_connection = True
            self.drain()
            return self.send(403, {"error": "en-tête X-AudioPiTx manquant"})
        if self.path == "/api/plugins/upload":           # archive ZIP d'un plugin, envoyée telle quelle
            return self.plugin_upload()
        try:
            length = int(self.headers.get("Content-Length", 0) or 0)
            limit = 1 << 19 if self.path == "/api/backup/import" else 1 << 16   # sauvegarde : 512 Ko
            if length > limit:              # le reste du corps serait lu comme une autre requête : connexion fermée
                self.close_connection = True
                return self.send(413, {"error": f"requête trop grande ({limit >> 10} Ko au plus)"})
            body = json.loads(self.rfile.read(max(length, 0)) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
            json.dumps(body, ensure_ascii=False, allow_nan=False).encode()   # ni moitié de caractère, ni NaN, ni infini
        except (ValueError, RecursionError):            # RecursionError : JSON imbriqué trop profond
            self.close_connection = True                # Content-Length illisible : corps peut-être pas lu
            return self.send(400, {"error": "JSON invalide"})

        if self.path == "/api/config":
            # Enregistrement partiel : chaque zone de la page (source audio, flux VBAN) n'envoie que ses champs.
            new, errors = {}, []
            for k, rx in FIELDS.items():
                if k not in body:
                    continue
                v = str(body[k]).strip()
                if re.match(rx, v):
                    new[k] = v
                else:
                    errors.append(k)
            if "VBAN_PORT" in new and not 1 <= int(new["VBAN_PORT"]) <= 65535:
                errors.append("VBAN_PORT")
            if new.get("ADC_MCLK") == "1" and not mclk_supported():
                return self.send(400, {"error": "PCM1802 sans quartz : Raspberry Pi 2, 3 ou 4 seulement (horloge GPCLK0)"})
            if not new and not errors:
                return self.send(400, {"error": "Aucun réglage reçu"})
            if errors:
                return self.send(400, {"error": "Valeurs invalides : " + ", ".join(errors)})
            write_conf(new)
            # chacun son service : la source audio redémarre le moteur (coupure d'une à deux secondes pour tous les
            # flux, qui le reprennent seuls) ; les réglages VBAN ne redémarrent que le flux VBAN
            engine = any(k in ENGINE_KEYS for k in new)
            vban = any(k not in ENGINE_KEYS for k in new)
            if engine:
                run("systemctl", "restart", SERVICE)
            if vban:
                run("systemctl", "try-restart", VB_SERVICE)
            return self.send(200, {"ok": True, "restarted": [u for u, f in ((SERVICE, engine), (VB_SERVICE, vban)) if f]})

        if self.path == "/api/siren":
            # {"gate": 1, "mode": "hold"} (renouvelé chaque seconde tant que le bouton est tenu), {"gate": 1, "mode":
            # "latch"} (maintenue), {"gate": 0}, ou {"toggle": 1} (pad MIDI, raccourci) ; {"chip": 1 à 8} : son 8 bits
            # mémorisé, {"chip": 0} : celui des réglages en cours ; avec "mode" : "once" (par défaut), "latch" (maintenu),
            # "toggle", "stop" ou "pad" (appui sur une touche : voir Siren.chip)
            if not read_eq().get("sir_on"):
                SIREN.quiet()
                return self.send(409, {"error": "plugin « Sirène dub » non activé"})
            if "chip" in body:
                n = body["chip"]
                if type(n) is not int or not 0 <= n <= EQ["chp_sel"][2]:
                    return self.send(400, {"error": "chip : 0 à 8"})
                mode = body.get("mode", "once")
                if mode not in ("once", "latch", "toggle", "stop", "pad"):
                    return self.send(400, {"error": "mode : once, latch, toggle, stop ou pad"})
                try:
                    return self.send(200, SIREN.chip(n, mode))
                except ValueError as e:
                    return self.send(409, {"error": str(e)})
            if body.get("toggle"):
                return self.send(200, SIREN.toggle())
            gate = body.get("gate")
            if gate not in (0, 1, True, False):
                return self.send(400, {"error": "gate : 0 ou 1"})
            return self.send(200, SIREN.set(int(gate), body.get("mode", "hold")))

        if self.path in plugins.INSTRUMENT_API:
            # réglages, touches, préréglages, motifs : voir command() dans plugins/ID/main.py ; un datagramme par commande
            pid = plugins.INSTRUMENT_API[self.path]
            if len(json.dumps(body)) > 3000:
                return self.send(400, {"error": "commande trop longue"})
            try:
                plugins.instrument_send(pid, body)
            except OSError:
                return self.send(409, {"error": f"plugin « {plugins.INSTRUMENTS[pid]} » non activé"})
            return self.send(200, {"ok": True})

        if self.path == "/api/eq":
            with EQ_LOCK:                   # page, appli et plugins à la fois : aucun changement perdu
                eq = read_eq()
                eq.update({k: v for k, v in body.items() if k in EQ and k not in EQ_SERVER})
                eq = eq_clean(eq)
                EQSTORE.set(eq)
            return self.send(200, eq)

        if self.path == "/api/vban":
            # Marche / arrêt du flux VBAN : son service démarre ou s'arrête (enregistré pour le prochain démarrage) ;
            # le moteur, l'écoute et les autres flux continuent
            on = body.get("enabled")
            if on not in (0, 1, True, False, "0", "1"):
                return self.send(400, {"error": "enabled : 0 ou 1"})
            v = "1" if str(int(on)) == "1" else "0"
            write_conf({"VBAN_ENABLED": v})
            vban_apply()
            return self.send(200, {"ok": True, "enabled": v == "1"})

        if self.path == "/api/service":
            action = body.get("action")
            if action not in ("start", "stop", "restart"):
                return self.send(400, {"error": "action inconnue"})
            run("systemctl", action, SERVICE)
            return self.send(200, {"ok": True})

        if self.path == "/api/sendspin":
            new, errors = {}, []
            for k, rx in SS_FIELDS.items():
                v = str(body.get(k, "")).strip()
                if re.match(rx, v) and len(v.encode()) <= 64:
                    new[k] = v
                else:
                    errors.append(k)
            if not errors and not -90 <= int(new["SENDSPIN_SIGNAL_DB"]) <= -10:
                errors.append("SENDSPIN_SIGNAL_DB")
            if errors:
                return self.send(400, {"error": "Valeurs invalides : " + ", ".join(errors)})
            if new["SENDSPIN_ENABLED"] == "1" and not os.path.exists(SS_PYTHON):
                return self.send(400, {"error": "Bibliothèque Sendspin non installée : relancer install.sh"})
            write_conf(new, SS_CONF)
            if new["SENDSPIN_ENABLED"] == "1":
                run("systemctl", "enable", SS_SERVICE)
                run("systemctl", "restart", SS_SERVICE)
            else:
                run("systemctl", "disable", "--now", SS_SERVICE)
            return self.send(200, {"ok": True})

        if self.path == "/api/sendspin/pair":
            action = body.get("action")
            if action not in ("pair", "cancel"):
                return self.send(400, {"error": "action inconnue"})
            write_atomic(SS_CMD, action + "\n")
            return self.send(200, {"ok": True})

        if self.path == "/api/dlna":
            new, errors = {}, []
            for k, rx in DL_FIELDS.items():
                v = str(body.get(k, "")).strip()
                if re.match(rx, v) and len(v.encode()) <= 64:
                    new[k] = v
                else:
                    errors.append(k)
            if errors:
                return self.send(400, {"error": "Valeurs invalides : " + ", ".join(errors)})
            if new["DLNA_ENABLED"] == "1" and not os.path.exists(DL_SCRIPT):
                return self.send(400, {"error": "Service DLNA non installé : relancer install.sh"})
            was_on = read_kv(DL_CONF).get("DLNA_ENABLED") == "1"
            if new["DLNA_ENABLED"] == "0" and was_on:
                dlna_cmd({"action": "stopall"}, timeout=10)      # désactivé : les lecteurs s'arrêtent, sans reprise
            write_conf(new, DL_CONF)
            if new["DLNA_ENABLED"] == "1":
                run("systemctl", "enable", DL_SERVICE)
                run("systemctl", "restart", DL_SERVICE)
            else:
                run("systemctl", "disable", "--now", DL_SERVICE)
            return self.send(200, {"ok": True})

        if self.path == "/api/dlna/cmd":
            action = body.get("action")
            if action not in ("search", "play", "stop", "pref", "volume"):
                return self.send(400, {"error": "action inconnue"})
            cmd = {"action": action, "udn": str(body.get("udn", ""))[:200]}
            if body.get("profile", "auto") not in DL_PROFILES + ("auto",) or body.get("length", "") not in DL_LENGTHS + ("",):
                return self.send(400, {"error": "format inconnu"})
            for k in ("profile", "length"):              # absents : préférences du lecteur conservées
                if k in body:
                    cmd[k] = body[k]
            if action == "volume":
                try:
                    cmd["volume"] = max(0, min(100, int(body.get("volume"))))
                except (TypeError, ValueError):
                    return self.send(400, {"error": "volume invalide"})
            code, res = dlna_cmd(cmd)
            return self.send(code, res)

        if self.path == "/api/airplay":
            new = {k: str(body.get(k, "")).strip() for k in AP_FIELDS}
            errors = [k for k, rx in AP_FIELDS.items() if not re.match(rx, new[k]) or len(new[k].encode()) > 64]
            if errors:
                return self.send(400, {"error": "Valeurs invalides : " + ", ".join(errors)})
            if new["AIRPLAY_ENABLED"] == "1" and not os.path.exists(AP_SCRIPT):
                return self.send(400, {"error": "Service AirPlay non installé : relancer install.sh"})
            if new["AIRPLAY_ENABLED"] == "0" and read_kv(AP_CONF).get("AIRPLAY_ENABLED") == "1":
                airplay_cmd({"action": "stopall"}, timeout=10)   # désactivé : les appareils s'arrêtent, sans reprise
            write_conf(new, AP_CONF)
            if new["AIRPLAY_ENABLED"] == "1":
                run("systemctl", "enable", AP_SERVICE)
                run("systemctl", "restart", AP_SERVICE)
            else:
                run("systemctl", "disable", "--now", AP_SERVICE)
            return self.send(200, {"ok": True})

        if self.path == "/api/airplay/cmd":
            action = body.get("action")
            if action not in ("search", "play", "stop", "volume"):
                return self.send(400, {"error": "action inconnue"})
            cmd = {"action": action, "id": str(body.get("id", ""))[:64]}
            if action == "volume":
                try:
                    cmd["volume"] = max(0, min(100, int(body.get("volume"))))
                except (TypeError, ValueError, OverflowError):
                    return self.send(400, {"error": "volume invalide"})
            if action == "play" and "password" in body:          # absent : mot de passe déjà donné
                if not isinstance(body["password"], str) or not re.match(r"^[^\x00-\x1f\x7f\ud800-\udfff]{0,64}\Z", body["password"]):
                    return self.send(400, {"error": "mot de passe invalide"})
                cmd["password"] = body["password"]
            code, res = airplay_cmd(cmd)
            return self.send(code, res)

        if self.path == "/api/snapcast":
            new, errors = sc_fields(body)
            if errors:
                return self.send(400, {"error": "Valeurs invalides : " + ", ".join(errors)})
            if new["SNAPCAST_ENABLED"] == "1":
                if not os.path.exists(SC_SCRIPT):
                    return self.send(400, {"error": "Service Snapcast non installé : relancer install.sh"})
                if new["SNAPCAST_MODE"] == "remote" and not new["SNAPCAST_HOST"]:
                    return self.send(400, {"error": "Adresse du serveur Snapcast à renseigner"})
                if new["SNAPCAST_MODE"] == "local" and not os.path.exists(SC_SERVER):
                    return self.send(400, {"error": "snapserver non installé : relancer install.sh"})
                if new["SNAPCAST_MODE"] == "local" and services()[SC_DEBIAN].get("ActiveState") == "active":
                    return self.send(409, {"error": "Le service snapserver du paquet Debian tourne déjà sur ce Pi "
                                           "(mêmes ports) : choisir « Serveur existant » avec l'adresse 127.0.0.1, "
                                           "ou l'arrêter (sudo systemctl disable --now snapserver)"})
            write_conf(new, SC_CONF)
            if new["SNAPCAST_ENABLED"] == "1":
                run("systemctl", "enable", SC_SERVICE)
                run("systemctl", "restart", SC_SERVICE)
            else:
                run("systemctl", "disable", "--now", SC_SERVICE)
            return self.send(200, {"ok": True})

        if self.path == "/api/snapcast/client":
            # Lecteur Snapcast : volume et coupure, ou retard propre (compensation de l'ampli, du DAC…)
            cid = body.get("id")
            if not isinstance(cid, str) or not re.match(r"^[^\x00-\x1f]{1,128}$", cid):
                return self.send(400, {"error": "lecteur inconnu"})
            try:
                if "latency" in body:
                    lat = body["latency"]
                    if isinstance(lat, bool) or not isinstance(lat, int) or not 0 <= lat <= 1000:
                        return self.send(400, {"error": "retard : 0 à 1000 ms"})
                    snapcast_rpc("Client.SetLatency", {"id": cid, "latency": lat})
                else:
                    vol, muted = body.get("volume"), body.get("muted")
                    if isinstance(vol, bool) or not isinstance(vol, int) or not 0 <= vol <= 100 \
                            or not isinstance(muted, bool):
                        return self.send(400, {"error": "volume : 0 à 100, muted : true ou false"})
                    snapcast_rpc("Client.SetVolume", {"id": cid, "volume": {"percent": vol, "muted": muted}})
            except (OSError, RuntimeError, ValueError) as e:
                return self.send(502, {"error": f"serveur Snapcast : {e}"})
            return self.send(200, {"ok": True})

        if self.path == "/api/plugins":
            return self.plugin_cmd(body)

        if self.path == "/api/wifi":
            return self.wifi_cmd(body)

        if self.path == "/api/storage":
            # Éjecter : les plugins ferment leurs fichiers, puis démontage (15 s au plus) ; monter de nouveau un
            # support éjecté resté branché
            action = body.get("action")
            try:
                if action == "eject":
                    storage.eject()
                elif action == "mount":
                    storage.remount()
                else:
                    return self.send(400, {"error": "action inconnue"})
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            except RuntimeError as e:
                return self.send(409, {"error": str(e)})
            return self.send(200, storage.info())

        if self.path == "/api/backup/import":
            try:
                return self.send(200, {"ok": True, "report": backup.restore(sys.modules[__name__], body)})
            except ValueError as e:
                return self.send(400, {"error": str(e)})

        if self.path == "/api/update":
            action = body.get("action")
            try:
                if action == "check":
                    update.check()
                elif action == "settings":
                    update.set_enabled(bool(body.get("enabled")))
                elif action in ("install", "rollback"):
                    EQSTORE.flush()
                    update.start(action)
                else:
                    return self.send(400, {"error": "action inconnue"})
            except (RuntimeError, OSError) as e:
                return self.send(409, {"error": str(e)})
            _CACHE.pop("update", None)
            return self.send(200, update.summary())

        if self.path == "/api/password":
            # Mot de passe de la page : choisi au premier affichage ou dans l'onglet Système. Quand il y en a un, la
            # requête a déjà été vérifiée (guard) : seul quelqu'un qui le connaît peut le changer ou le retirer.
            action = body.get("action")
            try:
                if action == "set":
                    auth.set_password(body.get("password"))
                elif action == "open":
                    auth.set_open()
                else:
                    return self.send(400, {"error": "action inconnue"})
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            except OSError as e:
                return self.send(500, {"error": f"enregistrement impossible : {e}"})
            return self.send(200, auth.summary())

        if self.path == "/api/power":
            action = body.get("action")
            if action not in ("poweroff", "reboot"):
                return self.send(400, {"error": "action inconnue"})
            try:                            # ni mise à jour ni installation de plugin en cours (dpkg coupé en pleine transaction)
                held = update.claim("power")
            except RuntimeError as e:
                return self.send(409, {"error": str(e)})
            EQSTORE.flush()
            self.send(200, {"ok": True})
            power_later(action, held)
            return

        self.send(404, {"error": "introuvable"})

    def plugin_upload(self):
        try:
            length = int(self.headers.get("Content-Length", 0) or 0)
        except ValueError:
            length = -1
        if not 0 < length <= plugins.MAX_ZIP:
            self.close_connection = True
            return self.send(413, {"error": f"archive vide ou trop grande ({plugins.MAX_ZIP >> 20} Mo max)"})
        # une archive en mémoire à la fois : vingt envois de 20 Mo ensemble prenaient 400 Mo avant tout contrôle
        if not UPLOAD.acquire(blocking=False):
            self.close_connection = True
            return self.send(409, {"error": "un autre envoi de plugin est en cours"})
        try:
            data, left = [], length
            while left > 0:
                buf = self.rfile.read(min(left, 1 << 16))
                if not buf:
                    break
                data.append(buf)
                left -= len(buf)
            if left:
                self.close_connection = True
                return self.send(400, {"error": "envoi interrompu"})
            try:
                plugins.start_install("zip", b"".join(data))
            except (ValueError, RuntimeError) as e:
                return self.send(409 if isinstance(e, RuntimeError) else 400, {"error": str(e)})
            self.send(202, {"ok": True})
        finally:
            UPLOAD.release()

    def wifi_cmd(self, body):
        """Wi-Fi : réseaux connus, connexion, pays, point d'accès de secours."""
        action = body.get("action")
        try:
            if not wifi.wifi_device():
                return self.send(409, {"error": "ce Pi n'a pas de Wi-Fi"})
            if action == "save":
                return self.send(200, wifi.save_network(body.get("ssid"), body.get("psk"), bool(body.get("hidden")),
                                                        bool(body.get("connect"))))
            if action == "connect":
                wifi.connect(str(body.get("uuid", "")))
                return self.send(202, {"ok": True})
            if action == "forget":
                return self.send(200, {"ok": True, "ssid": wifi.forget(str(body.get("uuid", "")))})
            if action == "country":
                wifi.set_country(body.get("country"))
                return self.send(200, {"ok": True})
            if action == "ap":
                wifi.save_ap(body)
                return self.send(200, {"ok": True})
            if action == "radio":                  # Wi-Fi allumé ou coupé (minutes : coupé pour un temps)
                on = body.get("on")
                if on not in (0, 1, True, False):
                    return self.send(400, {"error": "on : 0 ou 1"})
                try:
                    minutes = int(body.get("minutes") or 0)
                except (TypeError, ValueError, OverflowError):
                    return self.send(400, {"error": "minutes : nombre entier attendu"})
                wifi.set_radio(bool(on), minutes)
                return self.send(202, {"ok": True})
            if action in ("ap_up", "ap_down", "retry"):
                wifi.request(action)
                return self.send(202, {"ok": True})
        except KeyError:
            return self.send(404, {"error": "réseau inconnu"})
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        except RuntimeError as e:
            return self.send(409, {"error": str(e)})
        return self.send(400, {"error": "action inconnue"})

    def plugin_cmd(self, body):
        """Gestion des plugins : installation (catalogue, adresse), activation, réglages, actions, désinstallation."""
        action, pid = body.get("action"), body.get("id")
        if self.plugin_api and action != "command":
            return self.send(403, {"error": "un plugin peut seulement déclencher les actions des autres plugins"})
        try:
            if action == "install":
                if body.get("url"):
                    plugins.start_install("url", str(body["url"]).strip())
                else:
                    plugins.start_install("catalog", pid, downgrade=body.get("downgrade") is True)
                return self.send(202, {"ok": True})
            if action in ("enable", "disable"):
                plugins.set_enabled(pid, action == "enable")
                return self.send(200, {"ok": True})
            if action == "restart":
                plugins.restart(pid)
                return self.send(200, {"ok": True})
            if action == "settings":
                return self.send(200, {"ok": True, "restarted": plugins.save_settings(pid, body.get("values"))})
            if action == "command":
                plugins.send_action(pid, body.get("command"))
                return self.send(200, {"ok": True})
            if action == "uninstall":
                return self.send(200, {"ok": True, "name": plugins.uninstall(pid)})
        except KeyError:
            return self.send(404, {"error": "plugin inconnu"})
        except RuntimeError as e:
            return self.send(409, {"error": str(e)})
        except (ValueError, OSError) as e:
            return self.send(400, {"error": str(e)})
        return self.send(400, {"error": "action inconnue"})


if __name__ == "__main__":
    print(f"AudioPiTx {RELEASE}, page web {VERSION} sur le port {PORT}", flush=True)
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))   # arrêt du service : enregistre l'égaliseur
    os.makedirs(RUN, mode=0o755, exist_ok=True)
    auth.load(PASSWORD)                     # avant d'ouvrir le port : jamais un instant ouverte par erreur
    if PASSWORD:
        print("Mot de passe : la variable AUDIOPITX_WEB_PASSWORD est lisible par tous sur le Pi ; il est maintenant "
              "gardé sous forme d'empreinte (onglet Système) : retirer la variable (sudo systemctl edit audiopitx-web)",
              flush=True)
    ThreadingHTTPServer.daemon_threads = True
    # Un fil par connexion : pile de 4 Mo au lieu de 8 Mo (sur un Pi 2, système 32 bits, l'espace d'adressage
    # manquait vers 250 fils : « can't start new thread »). Pas moins : un JSON imbriqué 10 000 fois (limite de
    # récursion de Python) faisait planter la page (SEGV) avec 512 Ko sur un Pi 2 et 1 Mo sur un Pi 3 (64 bits)
    threading.stack_size(4 << 20)

    def sd_sampler():                       # relevé des écritures sur la carte toutes les 5 min, page ouverte ou non
        while True:
            try:
                sd_writes()
            except Exception:
                pass
            time.sleep(300)
    threading.Thread(target=sd_sampler, daemon=True).start()
    threading.Thread(target=update_loop, daemon=True).start()
    threading.Thread(target=EVENTS.loop, args=(events_read,), daemon=True).start()
    MONITOR_HUB = Monitor()
    storage.start()                         # clé ou disque USB : montage automatique pour les plugins
    try:
        plugins.retire()                    # plugins qu'AudioPiTx ne fournit plus
    except Exception as e:
        print("Plugins retirés :", e, flush=True)
    try:
        plugins.refresh_units()
    except Exception as e:                  # la page web doit démarrer même si un plugin est abîmé
        print("Plugins :", e, flush=True)
    try:
        peq_migrate()
    except Exception as e:
        print("Égaliseur paramétrique :", e, flush=True)
    plugins.ON_CHANGE = dsp_sync
    try:
        dsp_sync()
    except Exception as e:
        print("Égaliseurs et filtre :", e, flush=True)
    try:
        wifi.ensure_conf()
    except Exception as e:
        print("Wi-Fi :", e, flush=True)
    srv = Server(("0.0.0.0", PORT), H)
    # Plugins qui ont changé d'identifiant : page ouverte, mise à jour finie (elle peut encore être annulée)
    threading.Thread(target=plugins.rename_later, args=(lambda: (update.job() or {}).get("state") == "running",), daemon=True).start()
    try:
        srv.serve_forever()
    finally:
        MONITOR_HUB.close()
        EQSTORE.flush()
        EVENTS.close()                      # arrêt normal : le contraire d'une coupure de courant
