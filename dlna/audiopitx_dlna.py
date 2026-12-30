#!/usr/bin/env python3
"""Flux DLNA d'AudioPiTx : serveur de médias (DMS) et envoi actif vers des lecteurs DLNA/UPnP.

- Serveur de médias : le Pi s'annonce en SSDP comme « MediaServer ». Il contient une seule entrée,
  « Entrée ligne », proposée en plusieurs formats ; on la choisit depuis une appli de contrôle
  (BubbleUPnP, mconnect, Kodi, appli HEOS…) ou depuis le lecteur lui-même.
- Envoi actif : le service cherche les lecteurs du réseau (SSDP, « MediaRenderer ») ; depuis la page
  web, un clic leur fait lire le flux (SetAVTransportURI puis Play), volume réglable.
- Le son vient du moteur audio (audiopitx-engine) : tant qu'un lecteur écoute, le service lit le flux audio
  commun (/run/audiopitx/audio, après le gain et les égaliseurs), à son rythme, comme les autres protocoles.
- Formats : WAV ou LPCM au format de la source (24 bits, stéréo), sans conversion (Python seul) ; 16 bits jusqu'à
  48 kHz, FLAC et MP3 par ffmpeg s'il est installé (un processus par lecteur).
- Le flux est en direct et sans fin : la taille annoncée se règle par lecteur (sans taille, par
  morceaux, 4 Go, très grande) ; quand un lecteur s'arrête au bout de la taille annoncée, ou que le
  format de la source change, il est relancé. Si le moteur se tait, du silence est envoyé.
- État publié dans /dev/shm/audiopitx-dlna.json (lu par la page web) ; commandes de la page web
  reçues en HTTP, depuis l'adresse locale uniquement (/local/cmd).

Bibliothèque standard uniquement ; ffmpeg en option (FLAC, MP3, rééchantillonnage).
"""
import _thread
import collections
import http.client
import json
import logging
import os
import queue
import random
import re
import secrets
import shutil
import signal
import socket
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.parsers import expat
from xml.sax.saxutils import escape as _xesc

import audiopitx_bus as apbus
import audiopitx_watchdog as watchdog

VERSION = "1.3.8"
CONF = os.environ.get("AUDIOPITX_DLNA_CONF", "/etc/default/audiopitx-dlna")
EMITTER_CONF = os.environ.get("AUDIOPITX_CONF", "/etc/default/audiopitx-emitter")
STATE_DIR = os.environ.get("STATE_DIRECTORY", "/var/lib/audiopitx-dlna").split(":")[0]
SHM = os.environ.get("AUDIOPITX_SHM", "/dev/shm")
BUS_PATH = os.environ.get("AUDIOPITX_BUS", apbus.PATH)   # flux audio commun écrit par le moteur audio
LEVEL = os.path.join(SHM, "audiopitx-level")             # niveaux et format publiés par le moteur audio
STATUS = os.path.join(SHM, "audiopitx-dlna.json")        # état, lu par la page web
ALIVE = os.path.join(os.environ.get("RUNTIME_DIRECTORY", "").split(":")[0] or SHM, "audiopitx-dlna.alive")     # sa date : dernier signe de vie
FFMPEG = shutil.which("ffmpeg")


def _has_soxr():
    """ffmpeg construit avec libsoxr (Raspberry Pi OS : oui) : rééchantillonneur de meilleure qualité, même coût."""
    try:
        return "--enable-libsoxr" in subprocess.run([FFMPEG, "-hide_banner", "-buildconf"], capture_output=True,
                                                    text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return False


SOXR = bool(FFMPEG) and _has_soxr()

SSDP_GROUP, SSDP_PORT = "239.255.255.250", 1900
MAX_AGE = 1800                  # durée de validité des annonces SSDP, s
# Bornes : le réseau (annonces, recherches, lectures) ne peut pas épuiser le Pi
FETCH_MAX, RENDERERS_MAX, ANSWERS_MAX = 8, 64, 16
STREAMS_MAX, FFMPEG_MAX = 16, 6
EVENTS_MAX = 8                  # premiers événements UPnP envoyés à la fois (un par abonnement)
TOTAL_X = 3                     # un échange HTTP avec un lecteur dure au plus trois fois son délai par lecture
RETRY_S = 3600                  # lecteur injoignable ou relance refusée : essais pendant une heure, puis abandon
RESUME_S = 900                  # au redémarrage du service, reprise des lecteurs actifs il y a moins de 15 min
BLOCK_S = 0.02                  # flux commun lu par blocs de 20 ms : peu de travail pour Python
QUEUE_BLOCKS = 185              # retard maximal toléré par lecteur (≈ 3,7 s) avant de perdre des blocs
PREFILL_S = 0.3                 # flux déjà reçu envoyé d'emblée à un nouveau lecteur (démarrage plus rapide)
SILENCE_S = 0.5                 # sans son pendant ce temps (moteur arrêté) : autant de silence
FFMPEG_KEEP_S = 0.1             # ffmpeg lancé : attente ramenée à 0,1 s (le reste du préremplissage est déjà passé)
SERVER = f"Linux/{os.uname().release if hasattr(os, 'uname') else '0'} UPnP/1.0 AudioPiTx-DLNA/{VERSION}"
DEV_MS = "urn:schemas-upnp-org:device:MediaServer:1"
SVC_CD = "urn:schemas-upnp-org:service:ContentDirectory:1"
SVC_CM = "urn:schemas-upnp-org:service:ConnectionManager:1"
RENDERER_RX = re.compile(r"urn:schemas-upnp-org:device:MediaRenderer:\d")

log = logging.getLogger("audiopitx-dlna")
STOP = threading.Event()
CFG = {}
BUS = None
MANAGER = None


def xesc(s):
    return _xesc(str(s), {'"': "&quot;"})


def local(tag):
    return tag.rsplit("}", 1)[-1]


def read_kv(path):
    kv = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"^\s*([A-Z0-9_]+)=(.*)$", line)
                if m:
                    kv[m.group(1)] = m.group(2).strip().strip('"')
    except OSError:
        pass
    return kv


def write_atomic(path, txt):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(txt)
    os.replace(tmp, path)


def unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def read_level():
    try:
        with open(LEVEL, encoding="utf-8") as f:
            d = json.load(f)
        return d if time.time() - d["t"] < 2.5 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def local_ip_for(peer):
    """Adresse de ce Pi vue depuis « peer » (interface de sortie choisie par le système)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((peer, SSDP_PORT))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


# ---------------------------------------------------------------- Réglages

PROFILES = ("wav", "wav16", "lpcm", "l16", "flac", "mp3")
LENGTHS = ("none", "chunked", "u32", "huge")


def load_conf():
    c = read_kv(CONF)
    try:
        port = int(c.get("DLNA_PORT") or 8930)
    except ValueError:
        port = 8930
    return {
        "name": (c.get("DLNA_NAME") or "AudioPiTx")[:64],
        "port": port if 1024 < port < 65536 else 8930,
        "server": c.get("DLNA_SERVER", "1") != "0",
        "profile": c.get("DLNA_PROFILE") if c.get("DLNA_PROFILE") in PROFILES else "wav",
        "length": c.get("DLNA_LENGTH") if c.get("DLNA_LENGTH") in LENGTHS else "none",
    }


# ---------------------------------------------------------------- Formats

MIMES = {"wav": ("audio/wav", "audio/x-wav"), "flac": ("audio/flac", "audio/x-flac"), "mp3": ("audio/mpeg",)}
EXT = {"wav": "wav", "lpcm": "pcm", "flac": "flac", "mp3": "mp3"}
DLNA_FLAGS = "DLNA.ORG_FLAGS=01700000000000000000000000000000"   # flux continu, sans recherche (DLNA 1.5)


def khz(r):
    return f"{r / 1000:g}".replace(".", ",") + " kHz"


def target(key, native):
    """Format envoyé pour le profil « key » quand la source est « native » (fréquence, bits, canaux).

    wav, lpcm : format de la source, sans conversion ; wav16, l16 : 16 bits, 48 ou 44,1 kHz au plus ;
    flac : format de la source, compressé sans perte ; mp3 : 320 kbit/s, 48 ou 44,1 kHz au plus.
    Passage de 24 à 16 bits : par ffmpeg, avec un tramage (dither) triangulaire, qui transforme l'erreur d'arrondi en
    léger souffle à -96 dBFS au lieu d'une distorsion liée au signal (fins de morceaux, passages doux) ; sans ffmpeg,
    par audiopitx_bus, avec le même genre de tramage. None si le profil demande ffmpeg (fréquence divisée, FLAC, MP3) et qu'il n'est pas installé."""
    if not native or key not in PROFILES:
        return None
    rate, bits, ch = native
    low = rate if rate <= 48000 else rate // 2
    cont, r, b = {"wav": ("wav", rate, bits), "wav16": ("wav", low, 16), "lpcm": ("lpcm", rate, bits),
                  "l16": ("lpcm", low, 16), "flac": ("flac", rate, bits), "mp3": ("mp3", low, 16)}[key]
    need = cont in ("flac", "mp3") or r != rate          # impossible sans ffmpeg
    if need and not FFMPEG:
        return None
    ff = need or (b < bits and bool(FFMPEG))              # 24 -> 16 bits : tramé par ffmpeg (sinon ici)
    mimes = (f"audio/L{b};rate={r};channels={ch}",) if cont == "lpcm" else MIMES[cont]
    pn = ("LPCM" if cont == "lpcm" and b == 16 and r in (44100, 48000)
          else "MP3" if cont == "mp3" and r in (32000, 44100, 48000) else None)
    label = {"wav": "WAV", "lpcm": f"LPCM L{b}", "flac": "FLAC", "mp3": "MP3"}[cont] + " · " + khz(r) + " · " \
        + ("320 kbit/s" if cont == "mp3" else f"{b} bits") + ("" if ch == 2 else " · mono")
    if not ff and b == bits:
        label += " · natif"
    return {"key": key, "cont": cont, "rate": r, "bits": b, "ch": ch, "ffmpeg": ff, "mimes": mimes, "pn": pn,
            "ext": EXT[cont], "label": label, "transcoded": ff or b != bits,
            "byterate": r * b // 8 * ch if cont in ("wav", "lpcm") else 40000 if cont == "mp3" else None}


def profiles(native, dedupe=False):
    """Profils disponibles avec la source actuelle (sans doublon si dedupe)."""
    out, seen = [], set()
    for k in PROFILES:
        t = target(k, native)
        if t is None:
            continue
        sig = (t["cont"], t["rate"], t["bits"])
        if dedupe and sig in seen:
            continue
        seen.add(sig)
        out.append(t)
    return out


def features(t):
    return ";".join(([f"DLNA.ORG_PN={t['pn']}"] if t["pn"] else [])
                    + ["DLNA.ORG_OP=00", f"DLNA.ORG_CI={int(t['transcoded'])}", DLNA_FLAGS])


def protocol_info(t, mi=0):
    return f"http-get:*:{t['mimes'][mi]}:{features(t)}"


def wav_header(rate, bits, ch, data_size):
    ba = ch * bits // 8
    riff = 0xFFFFFFFF if data_size == 0xFFFFFFFF else data_size + 36
    return (b"RIFF" + struct.pack("<I", riff) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, ch, rate, rate * ba, ba, bits) + b"data" + struct.pack("<I", data_size))


def convert(pcm, ib, ob, be):
    """PCM petit-boutiste « ib » bits -> « ob » bits (16 depuis 24 : avec tramage, quand ffmpeg manque),
    gros-boutiste si be (LPCM)."""
    if ib == ob and not be:
        return pcm
    w = ib // 8
    n = len(pcm) // w
    pcm = pcm[:n * w]
    out = bytearray(n * ob // 8)
    if ib == 24 and ob == 16:
        lanes = bytearray(n * 4)                          # comme dans le flux commun : 24 bits en haut de 32
        lanes[1::4], lanes[2::4], lanes[3::4] = pcm[0::3], pcm[1::3], pcm[2::3]
        le = apbus.to_s16(lanes)
        if not be:
            return le
        out[0::2], out[1::2] = le[1::2], le[0::2]
    elif ib == 16:
        out[0::2], out[1::2] = pcm[1::2], pcm[0::2]
    else:
        out[0::3], out[1::3], out[2::3] = pcm[2::3], pcm[1::3], pcm[0::3]
    return bytes(out)


def ffmpeg_cmd(t, native):
    rate, bits, ch = native
    # Entrée brute : sans analyse préalable (par défaut ffmpeg lit ~5 s de flux avant de produire quoi que ce
    # soit, retard que le lecteur garde ensuite pendant toute l'écoute)
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-probesize", "32", "-analyzeduration", "0",
           "-fflags", "nobuffer", "-f", "s24le" if bits == 24 else "s16le", "-ar", str(rate), "-ac", str(ch), "-i", "pipe:0"]
    if t["rate"] != rate or t["bits"] != bits:            # 16 bits, avec dither, rééchantillonné si besoin
        # MP3 : le codeur prend le son en virgule flottante, sans l'arrondir d'abord à 16 bits
        af = f"aresample=osr={t['rate']}:" + ("osf=fltp" if t["cont"] == "mp3" else "osf=s16:dither_method=triangular")
        if t["rate"] != rate and SOXR:
            # libsoxr (précision 20 bits) : bande passante plate jusqu'à ~21,9 kHz, repliement sous -120 dB ; même
            # coût que le rééchantillonneur par défaut d'ffmpeg sur un Pi 2 (9 % d'un cœur pour 96 -> 48 kHz)
            af += ":resampler=soxr"
        cmd += ["-af", af]
    cmd += {"wav": ["-f", "s16le"], "lpcm": ["-f", "s16be"],          # en-tête WAV écrit ici
            "flac": ["-c:a", "flac", "-compression_level", "1", "-f", "flac"],
            "mp3": ["-c:a", "libmp3lame", "-b:a", "320k", "-write_xing", "0", "-id3v2_version", "0", "-f", "mp3"],
            }[t["cont"]]
    return cmd + ["-flush_packets", "1", "pipe:1"]


def silence(native, secs):
    rate, bits, ch = native
    return bytes(int(rate * secs) * ch * bits // 8)


# ---------------------------------------------------------------- Lecture du flux commun du moteur

def pcm_secs(fmt, pcm):
    return len(pcm) / (fmt[0] * fmt[1] // 8 * fmt[2])


class Sub:
    def __init__(self):
        self.q = queue.Queue(QUEUE_BLOCKS)
        self.drops = 0
        self.origin = None                      # heure de capture (monotonic) du début du flux envoyé

    def put(self, item):
        try:
            self.q.put_nowait(item)
        except queue.Full:                      # lecteur trop lent (horloge plus lente) : bloc le plus ancien perdu
            try:
                self.q.get_nowait()
            except queue.Empty:
                pass
            self.drops += 1
            try:
                self.q.put_nowait(item)
            except queue.Full:
                pass

    def trim(self, keep_s):
        """Ne garde que les « keep_s » dernières secondes en attente ; renvoie la durée retirée (le début du
        flux avance d'autant)."""
        with self.q.mutex:
            d = self.q.queue
            total = sum(pcm_secs(*it) for it in d)
            cut = 0.0
            while d and total - cut - pcm_secs(*d[0]) >= keep_s:
                cut += pcm_secs(*d.popleft())
            self.q.not_full.notify_all()
        if self.origin is not None:
            self.origin += cut
        return cut


class Bus:
    """Flux audio commun du moteur : lu tant qu'au moins un lecteur écoute (blocs de 20 ms, avec d'emblée les
    PREFILL_S dernières secondes), puis distribué à chaque lecteur (PCM 24 bits petit-boutiste, stéréo entrelacée :
    le format de la source)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.subs = set()
        self.fmt = None                         # (fréquence, bits, canaux) du dernier bloc
        self.last = 0.0
        self.ring = collections.deque(maxlen=64)
        self.wake = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        rd = None
        while not STOP.is_set():
            with self.lock:
                active = bool(self.subs)
            if not active:                      # personne n'écoute : rien n'est lu
                if rd is not None:
                    rd.close()
                    rd = None
                self.wake.wait(1.0)
                self.wake.clear()
                continue
            if rd is None:
                rd = apbus.Reader(BUS_PATH, prefill=PREFILL_S)
            try:
                blk = rd.read(secs=BLOCK_S, timeout=1.0)
            except Exception as e:              # flux commun illisible : nouvel essai
                log.warning("Flux audio commun : %s", e)
                rd.close()
                rd = None
                STOP.wait(1.0)
                continue
            if blk is None:                     # moteur arrêté ou sans signal I2S : le lecteur reçoit du silence
                continue
            if blk.lost:
                log.info("Lecture du flux commun en retard : %.2f s de son sautées", blk.lost / blk.rate)
            # heure de capture de la dernière trame du bloc : comme une publication à l'instant
            self._publish((blk.rate, 24, blk.channels), apbus.to_s24(blk.data), blk.t + blk.frames / blk.rate)

    def _publish(self, fmt, pcm, t_end):
        item = (fmt, pcm)
        with self.lock:
            if fmt != self.fmt and self.fmt:
                log.info("Format de la source : %d Hz, %d bits, %d canal(aux)", *fmt)
            self.fmt, self.last = fmt, time.monotonic()
            self.ring.append((t_end, item))
            subs = list(self.subs)
        for s in subs:
            if s.origin is None:                # premier bloc de ce lecteur : heure de capture de son début
                s.origin = t_end - pcm_secs(*item)
            s.put(item)

    def subscribe(self):
        s = Sub()
        now = time.monotonic()
        with self.lock:
            pre, last = 0.0, None
            for t, item in self.ring:            # flux déjà reçu : le lecteur remplit sa mémoire tampon plus vite
                if now - t < PREFILL_S and item[0] == self.fmt:
                    s.put(item)
                    pre += pcm_secs(*item)
                    last = t
            if last is not None:                 # dernier échantillon du dernier bloc : capturé à sa publication
                s.origin = last - pre
            self.subs.add(s)
        self.wake.set()                          # lecture immédiate du flux commun
        return s

    def unsubscribe(self, s):
        with self.lock:
            self.subs.discard(s)
        self.wake.set()

    def live(self):
        with self.lock:
            return bool(self.fmt) and time.monotonic() - self.last < 2

    def current_format(self):
        """Format de la source : celui du flux commun lu en ce moment, sinon celui annoncé par le moteur en marche,
        sinon sa configuration (le flux commun est toujours en 24 bits, stéréo)."""
        with self.lock:
            if self.fmt and time.monotonic() - self.last < 3:
                return self.fmt
        lv = read_level()
        if lv and lv.get("rate"):
            return int(lv["rate"]), int(lv.get("bits", 24)), int(lv.get("ch", 2))
        c = read_kv(EMITTER_CONF)
        try:
            return int(c.get("VBAN_RATE", 48000)), 24, 2
        except ValueError:
            return None


# ---------------------------------------------------------------- Envoi HTTP vers un lecteur

STREAMS = {}
STREAMS_LOCK = threading.Lock()


class Stream:
    """Une connexion HTTP de lecteur : en-tête, puis flux sans fin jusqu'à la déconnexion."""

    def __init__(self, h, t, native, length, total, wav_data, token):
        self.h, self.t, self.native, self.length = h, t, native, length
        self.total, self.wav_data, self.token = total, wav_data, token
        self.sent = 0
        self.reason = "client"                   # client, format, length, stopped, shutdown, ffmpeg
        self.stop = threading.Event()
        self.fmt_changed = False
        self.sub = None
        self.id = secrets.token_hex(3)
        self.ip = h.client_address[0]
        self.ua = (h.headers.get("User-Agent") or "")[:80]
        self.since = time.time()
        self.t0 = time.monotonic()
        self.synced = False                      # premier bloc au format attendu reçu

    def end(self, reason):
        self.reason = reason
        self.stop.set()

    def out(self, data):
        if self.total is not None:
            room = self.total - self.sent
            if len(data) >= room:                # taille annoncée atteinte : fin, le lecteur sera relancé
                data = data[:room]
                self.end("length")
        if not data:
            return
        if self.length == "chunked":
            self.h.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
        else:
            self.h.wfile.write(data)
        self.sent += len(data)

    def pull(self):
        """Prochains échantillons au format de la source ; silence si le moteur se tait ; None si le format change."""
        if self.fmt_changed:
            self.end("format")
            return None
        while True:
            try:
                fmt, pcm = self.sub.q.get(timeout=SILENCE_S)
            except queue.Empty:
                if self.sub.origin is None:
                    self.sub.origin = time.monotonic() - SILENCE_S
                return silence(self.native, SILENCE_S)
            if fmt == self.native:
                if self.sub.origin is None:      # sans préremplissage : bloc publié à l'instant
                    self.sub.origin = time.monotonic() - pcm_secs(fmt, pcm)
                self.synced = True
                break
            if self.synced or time.monotonic() - self.t0 > 1.0:
                self.end("format")
                return None
            # début du flux pendant un changement de format : le moteur annonce déjà le nouveau format
            # alors que les derniers paquets de l'ancien arrivent encore ; ils sont ignorés
        chunks = [pcm]
        while len(chunks) < 8:                   # regroupe les blocs en attente : moins d'appels système
            try:
                fmt, pcm = self.sub.q.get_nowait()
            except queue.Empty:
                break
            if fmt != self.native:
                self.fmt_changed = True
                break
            chunks.append(pcm)
        return b"".join(chunks)

    def declared(self):
        wav = self.wav_data + 44 if self.t["cont"] == "wav" else None
        if self.total is not None:               # WAV : son en-tête n'annonce jamais plus de 4 Go, le lecteur s'y arrête
            return min(self.total, wav) if wav else self.total
        return wav

    def run(self):
        self.sub = BUS.subscribe()
        who = MANAGER.name_for(self.token, self.ip)
        log.info("Lecture par %s (%s) : %s, taille %s", who, self.ip, self.t["label"], self.length)
        try:
            self.h.connection.settimeout(60)     # lecteur en pause ou disparu : connexion libérée
            # chaque bloc part aussitôt (sans attendre l'accusé de réception du précédent)
            self.h.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if self.t["ffmpeg"]:
                self._run_ffmpeg()
            else:
                self._run_direct()
            if self.length == "chunked" and self.reason != "client":
                self.h.wfile.write(b"0\r\n\r\n")
        except OSError:                          # connexion fermée par le lecteur
            pass
        finally:
            BUS.unsubscribe(self.sub)
            with STREAMS_LOCK:
                STREAMS.pop(self.id, None)
            log.info("Fin de lecture par %s (%s) : %s, %d s, %.1f Mo, %d paquet(s) perdu(s)", who, self.ip,
                     {"client": "arrêt par le lecteur", "format": "format de la source modifié",
                      "length": "taille annoncée atteinte", "stopped": "arrêt demandé",
                      "shutdown": "arrêt du service", "ffmpeg": "erreur ffmpeg"}.get(self.reason, self.reason),
                     time.time() - self.since, self.sent / 1e6, self.sub.drops)
            MANAGER.stream_ended(self.token, self.reason, self.sent, self.declared())

    def _run_direct(self):
        t = self.t
        if t["cont"] == "wav":
            self.out(wav_header(t["rate"], t["bits"], t["ch"], self.wav_data))
        while not self.stop.is_set() and not STOP.is_set():
            pcm = self.pull()
            if pcm is None:
                break
            self.out(convert(pcm, self.native[1], t["bits"], t["cont"] == "lpcm"))
        if STOP.is_set():
            self.reason = "shutdown"

    def _run_ffmpeg(self):
        t = self.t
        p = subprocess.Popen(ffmpeg_cmd(t, self.native), stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        ready = threading.Event()                # premiers octets produits : ffmpeg est lancé

        def feed():
            trimmed = False
            try:
                while not self.stop.is_set() and not STOP.is_set():
                    if not trimmed and ready.is_set():
                        # le lancement d'ffmpeg prend ~1 s sur un Pi 2 : l'audio accumulé entre-temps
                        # retarderait le lecteur d'autant pendant toute l'écoute
                        trimmed = True
                        cut = self.sub.trim(FFMPEG_KEEP_S)
                        if cut > 0.05:
                            log.debug("Démarrage d'ffmpeg : %.2f s d'attente retirées", cut)
                    pcm = self.pull()
                    if pcm is None:
                        break
                    p.stdin.write(pcm)
            except (OSError, ValueError):
                pass
            finally:
                try:
                    p.stdin.close()              # format modifié : ffmpeg termine son flux et s'arrête
                except OSError:
                    pass

        th = threading.Thread(target=feed, daemon=True)
        th.start()
        try:
            if t["cont"] == "wav":
                self.out(wav_header(t["rate"], t["bits"], t["ch"], self.wav_data))
            fd = p.stdout.fileno()
            while not self.stop.is_set():
                data = os.read(fd, 65536)
                if not data:
                    if not self.stop.is_set() and not STOP.is_set():
                        self.reason = "ffmpeg"
                    break
                ready.set()
                self.out(data)
        finally:
            self.stop.set()
            p.kill()
            p.wait()
            th.join(2)
            if STOP.is_set():
                self.reason = "shutdown"


def stop_streams(token=None, reason="stopped"):
    with STREAMS_LOCK:
        for s in STREAMS.values():
            if token is None or s.token == token:
                s.end(reason)


# ---------------------------------------------------------------- Client UPnP (lecteurs)

class SoapError(Exception):
    pass


def parse_xml(data):
    """XML reçu du réseau, en arbre ElementTree ; toute erreur, codage de caractères inconnu compris, devient une
    ET.ParseError. Un document qui déclare des entités est refusé : quelques lignes suffiraient à remplir la mémoire
    (« milliard de rires »), et l'UPnP n'en a pas besoin."""
    tree, p = ET.TreeBuilder(), expat.ParserCreate(namespace_separator="}")

    def name(n):
        return "{" + n if "}" in n else n

    def entity(*a):
        raise ValueError("entité déclarée")
    p.buffer_text = True
    p.StartElementHandler = lambda n, a: tree.start(name(n), {name(k): v for k, v in a.items()})
    p.EndElementHandler = lambda n: tree.end(name(n))
    p.CharacterDataHandler = tree.data
    p.EntityDeclHandler = entity
    try:
        p.Parse(data, True)
        return tree.close()
    except (expat.ExpatError, LookupError, ValueError) as e:
        raise ET.ParseError(str(e)) from None


class _SameHost(urllib.request.HTTPRedirectHandler):
    """Redirections suivies seulement sur la même machine : même règle que same_host."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not same_host(newurl, urllib.parse.urlsplit(req.full_url).hostname):
            raise urllib.error.URLError("redirection vers une autre machine refusée")
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and fp is not None:
            fp.close()                           # urllib lirait sinon tout le corps de la redirection, sans limite
            new.limit = getattr(req, "limit", None)   # même délai global pour toute la chaîne de redirections
        return new


class _DeadlineSocket(socket.socket):
    """Prise dont toutes les lectures d'un échange tiennent dans un délai global. Le délai habituel vaut pour chaque
    lecture : un appareil qui répond un octet toutes les quelques secondes garderait sa place pendant des jours."""
    per = limit = 0.0

    def _left(self):
        left = self.limit - time.monotonic()
        if left <= 0:
            raise TimeoutError("délai global de l'échange dépassé")
        self.settimeout(min(self.per, left))

    def recv_into(self, *a, **k):
        self._left()
        return super().recv_into(*a, **k)

    def recv(self, *a, **k):
        self._left()
        return super().recv(*a, **k)


class _DeadlineConnection(http.client.HTTPConnection):
    """Connexion vers un lecteur : délai « timeout » par lecture, TOTAL_X fois ce délai pour tout l'échange
    (limit : heure limite déjà fixée, pour une redirection)."""
    def __init__(self, *a, limit=None, **k):
        super().__init__(*a, **k)
        self.per = self.timeout if isinstance(self.timeout, (int, float)) and self.timeout > 0 else 5
        self.limit = limit or time.monotonic() + TOTAL_X * self.per

    def connect(self):
        super().connect()
        s = _DeadlineSocket(fileno=self.sock.detach())
        s.per, s.limit = self.per, self.limit
        s.settimeout(self.per)                   # envoi de la requête compris
        self.sock = s


class _Deadline(urllib.request.HTTPHandler):
    def http_open(self, req):
        if not getattr(req, "limit", None):
            per = req.timeout if isinstance(req.timeout, (int, float)) and req.timeout > 0 else 5
            req.limit = time.monotonic() + TOTAL_X * per
        return self.do_open(_DeadlineConnection, req, limit=req.limit)


OPENER = urllib.request.build_opener(_SameHost, _Deadline)


def soap(svc, action, args, timeout=5):
    """Appelle « action » du service svc = (type, adresse de contrôle) ; renvoie les valeurs de la réponse."""
    stype, url = svc
    body = ('<?xml version="1.0" encoding="utf-8"?>\n<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:{action} xmlns:u="{stype}">' + "".join(f"<{k}>{xesc(v)}</{k}>" for k, v in args)
            + f"</u:{action}></s:Body></s:Envelope>")
    req = urllib.request.Request(url, data=body.encode("utf-8"), method="POST", headers={
        "Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{stype}#{action}"', "User-Agent": SERVER})
    try:
        with OPENER.open(req, timeout=timeout) as r:
            data = r.read(1 << 20)
    except urllib.error.HTTPError as e:
        try:
            root = parse_xml(e.read(1 << 16))
            code = next((x.text for x in root.iter() if local(x.tag) == "errorCode"), "")
            desc = next((x.text for x in root.iter() if local(x.tag) == "errorDescription"), "")
            raise SoapError(f"{action} refusé : erreur {code} {desc or ''}".strip()) from None
        except ET.ParseError:
            raise SoapError(f"{action} refusé : HTTP {e.code}") from None
    except (OSError, http.client.HTTPException) as e:       # coupé, ou réponse qui n'est pas du HTTP
        raise SoapError(f"lecteur injoignable ({getattr(e, 'reason', e)})") from None
    try:
        root = parse_xml(data)
    except ET.ParseError:
        raise SoapError(f"{action} : réponse illisible") from None
    resp = next((x for x in root.iter() if local(x.tag) == action + "Response"), None)
    return {local(c.tag): c.text or "" for c in resp} if resp is not None else {}


def child(el, name):
    return next((c for c in el if local(c.tag) == name), None)


def text(el, name):
    c = child(el, name)
    return (c.text or "").strip() if c is not None else ""


def same_host(url, ip):
    """Adresse http:// de la machine ip (ou de la machine de location) : un appareil du réseau ne peut pas faire
    envoyer des requêtes de ce service ailleurs que chez lui (vers la page web locale, par exemple)."""
    try:
        u = urllib.parse.urlsplit(url)
        return u.scheme == "http" and bool(u.hostname) and u.hostname == ip and (u.port or 80) > 0
    except ValueError:
        return False


def parse_description(data, location):
    """Lecteur décrit par « data » (XML de description) : nom, identifiant et services utiles."""
    root = parse_xml(data)
    base = text(root, "URLBase") or location
    dev = next((d for d in root.iter() if local(d.tag) == "device" and "MediaRenderer" in text(d, "deviceType")), None)
    if dev is None:
        return None
    info = {"udn": text(dev, "UDN"), "name": text(dev, "friendlyName") or "Lecteur DLNA",
            "manufacturer": text(dev, "manufacturer"), "model": text(dev, "modelName"),
            "ip": urllib.parse.urlsplit(location).hostname or "", "location": location}
    sl = child(dev, "serviceList")
    for s in (sl if sl is not None else []):
        stype, ctrl = text(s, "serviceType"), text(s, "controlURL")
        if not ctrl:
            continue
        url = urllib.parse.urljoin(base, ctrl)
        if not same_host(url, info["ip"]):
            continue
        for key, word in (("avt", "AVTransport"), ("rc", "RenderingControl"), ("cm", "ConnectionManager")):
            if f":service:{word}:" in stype and key not in info:
                info[key] = (stype, url)
    return info if info["udn"] and "avt" in info else None


def parse_sink(s):
    out = set()
    for e in (s or "").split(","):
        parts = e.strip().split(":")
        if len(parts) >= 3 and parts[0] == "http-get":
            out.add(parts[2].strip())
    return out


def sink_bases(sink):
    return {m.split(";")[0].strip().lower() for m in sink}


# Lecteur Windows Media : retard mesuré 1,3 s en FLAC contre 3,2 s en WAV, 4 à 6 s en L16 et MP3
FLAC_FIRST_RX = re.compile(r"Windows Media", re.I)


def auto_key(sink, native, model=""):
    """Profil choisi d'après les formats annoncés par le lecteur (GetProtocolInfo) : le plus fidèle et,
    à fidélité égale, celui que le lecteur joue avec le moins de retard."""
    b = sink_bases(sink)
    if FFMPEG and FLAC_FIRST_RX.search(model or "") and b & {"audio/flac", "audio/x-flac"}:
        return "flac"
    if not b or b & {"audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave"}:
        return "wav"
    if FFMPEG and b & {"audio/flac", "audio/x-flac"}:
        return "flac"
    if "audio/l16" in b and (FFMPEG or (native and native[0] <= 48000)):
        return "l16"
    if FFMPEG and b & {"audio/mpeg", "audio/mp3"}:
        return "mp3"
    return "wav"


def mime_index(t, sink):
    b = sink_bases(sink)
    return next((i for i, m in enumerate(t["mimes"]) if m.split(";")[0].lower() in b), 0)


def didl(objs):
    return ('<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" xmlns:dlna="urn:schemas-dlna-org:metadata-1-0/">'
            + "".join(objs) + "</DIDL-Lite>")


def didl_item(oid, parent, title, res):
    """Élément audio ; res = liste de (profil, adresse, indice du type MIME)."""
    rs = "".join(
        f'<res protocolInfo="{xesc(protocol_info(t, mi))}" sampleFrequency="{t["rate"]}" bitsPerSample="{t["bits"]}" '
        f'nrAudioChannels="{t["ch"]}"' + (f' bitrate="{t["byterate"]}"' if t["byterate"] else "") + f">{xesc(url)}</res>"
        for t, url, mi in res)
    return (f'<item id="{xesc(oid)}" parentID="{xesc(parent)}" restricted="1"><dc:title>{xesc(title)}</dc:title>'
            f'<upnp:class>object.item.audioItem.musicTrack</upnp:class><upnp:artist>{xesc(CFG["name"])}</upnp:artist>'
            f'<upnp:album>Entrée ligne</upnp:album>{rs}</item>')


def didl_container(oid, parent, title, count):
    return (f'<container id="{xesc(oid)}" parentID="{xesc(parent)}" restricted="1" searchable="0" childCount="{count}">'
            f'<dc:title>{xesc(title)}</dc:title><upnp:class>object.container.storageFolder</upnp:class></container>')


def stream_url(host, t, length, mi, token):
    return f"http://{host}:{CFG['port']}/s/{t['key']}/{length}/{mi}/{token}/entree-ligne.{t['ext']}"


class Renderer:
    def __init__(self, udn):
        self.udn = udn
        self.location = self.name = self.manufacturer = self.model = self.ip = ""
        self.avt = self.rc = self.cm = None
        self.sink = set()
        self.sink_t = 0.0                       # dernière demande des formats acceptés (GetProtocolInfo)
        self.seen = 0.0
        self.max_age = MAX_AGE
        self.state = None                       # état de transport (PLAYING, STOPPED…), None si injoignable
        self.uri = ""
        self.volume = None
        self.desired = False                    # AudioPiTx doit jouer sur ce lecteur
        self.token = None                       # identifiant de l'envoi en cours (dans l'adresse du flux)
        self.key = self.length_used = None
        self.pref = "auto"                      # profil choisi pour ce lecteur, ou « auto »
        self.length = None                      # taille annoncée choisie pour ce lecteur, None = réglage général
        self.error = self.note = ""
        self.cmd_t = self.end_t = 0.0
        self.relaunches = 0
        self.relaunch_pending = False
        self.lost_t = 0.0                       # lecteur perdu ou relance refusée depuis cette heure, 0 = tout va bien
        self.retry_t = 0.0                      # pas de nouvel essai avant cette heure
        self.retry_n = 0
        self.back_t = 0.0                       # première réponse du lecteur après sa perte
        self.ok_t = 0.0                         # dernière réponse du lecteur (GetTransportInfo)
        self.uri_t = 0.0                        # adresse jouée connue depuis cette heure, 0 = pas depuis sa dernière absence
        self.polling = False
        self.lat = collections.deque(maxlen=60)  # retards mesurés (heure, s) : position de lecture / capture
        self.lat_stream = None
        self.latency = None                     # retard estimé entre la capture et la sortie du lecteur, s


class Manager:
    """Lecteurs DLNA du réseau : découverte, lecture, arrêt, volume, relance."""

    def __init__(self):
        self.lock = threading.RLock()
        self.r = {}
        self.fetching = set()
        self.state_file = os.path.join(STATE_DIR, "renderers.json")
        try:
            with open(self.state_file, encoding="utf-8") as f:
                self.saved = json.load(f)
        except (OSError, ValueError, RecursionError):
            self.saved = {}
        self.saved = {k: v for k, v in self.saved.items() if isinstance(v, dict)} if isinstance(self.saved, dict) else {}
        for v in self.saved.values():
            if not isinstance(v.get("t"), (int, float)):
                v["t"] = 0
        try:                                            # service tué net : la date de ce fichier dit quand
            died = os.stat(ALIVE).st_mtime
            for v in self.saved.values():
                if v.get("desired") is True:
                    v["t"] = max(v["t"], died)
        except OSError:
            pass
        self.search_evt = threading.Event()
        self.last_search = 0.0

    def save(self):
        # écrit sous le verrou : deux enregistrements à la fois partageaient le fichier temporaire, et le plus ancien
        # des deux états pouvait être écrit en dernier (un arrêt enregistré comme une lecture en cours)
        with self.lock:
            for r in self.r.values():
                self.saved[r.udn] = {"name": r.name, "pref": r.pref, "length": r.length, "desired": r.desired, "t": time.time()}
            keep = sorted(self.saved.items(), key=lambda kv: -kv[1].get("t", 0))[:50]
            data = json.dumps(dict(keep), ensure_ascii=False)
            try:
                write_atomic(self.state_file, data)
            except OSError as e:
                log.warning("Préférences des lecteurs non enregistrées : %s", e)

    # -------------------------------------------------------- découverte

    def seen(self, location, usn, max_age, sender):
        udn = usn.split("::", 1)[0].strip()
        if not udn.startswith("uuid:") or not same_host(location, sender):
            return                          # description ailleurs que chez l'appareil qui s'annonce : ignorée
        with self.lock:
            r = self.r.get(udn)
            if r and r.location == location:
                r.seen, r.max_age = time.monotonic(), max_age
                return
            if location in self.fetching or len(self.fetching) >= FETCH_MAX or (not r and len(self.r) >= RENDERERS_MAX):
                return                          # avalanche d'annonces : le reste attendra la prochaine recherche
            self.fetching.add(location)
        try:
            threading.Thread(target=self._fetch, args=(location, max_age, udn), daemon=True).start()
        except RuntimeError:                    # plus de fil possible : place rendue, le lecteur s'annoncera de nouveau
            with self.lock:
                self.fetching.discard(location)

    def gone(self, usn):
        udn = usn.split("::", 1)[0].strip()
        with self.lock:
            r = self.r.get(udn)
            if r and not r.desired:
                del self.r[udn]
                log.info("Lecteur DLNA parti : %s", r.name)

    def _fetch(self, location, max_age, udn):
        """Description du lecteur annoncé sous l'identifiant udn. Sa place de recherche est gardée jusqu'au bout,
        demande des formats comprise."""
        try:
            self._describe(location, max_age, udn)
        finally:
            with self.lock:
                self.fetching.discard(location)

    def _describe(self, location, max_age, udn):
        info = None
        try:
            req = urllib.request.Request(location, headers={"User-Agent": SERVER})
            with OPENER.open(req, timeout=5) as f:
                info = parse_description(f.read(1 << 18), location)
        except (OSError, ET.ParseError, ValueError, http.client.HTTPException) as e:
            log.debug("Description %s illisible : %s", location, e)
        if not info:
            return
        if info["udn"].lower() != udn.lower():
            # sinon un appareil créerait des lecteurs sans limite, ou prendrait la place d'un lecteur connu
            log.debug("Description %s : identifiant %s, annoncé %s : ignorée", location, info["udn"][:80], udn[:80])
            return
        info["udn"] = udn
        sink = set()
        if info.get("cm"):
            try:
                sink = parse_sink(soap(info["cm"], "GetProtocolInfo", []).get("Sink", ""))
            except SoapError as e:
                log.debug("%s : formats inconnus (%s)", info["name"], e)
        with self.lock:
            new = info["udn"] not in self.r
            if new and len(self.r) >= RENDERERS_MAX:
                return
            r = self.r.get(info["udn"]) or Renderer(info["udn"])
            for k in ("location", "name", "manufacturer", "model", "ip"):
                setattr(r, k, info[k])
            r.avt, r.rc, r.cm = info["avt"], info.get("rc"), info.get("cm")
            r.sink = sink or r.sink
            r.seen, r.max_age = time.monotonic(), max_age
            s = self.saved.get(r.udn, {})
            resume = False
            if new:
                r.pref = s.get("pref") if s.get("pref") in PROFILES + ("auto",) else "auto"
                r.length = s.get("length") if s.get("length") in LENGTHS else None
                resume = bool(s.get("desired")) and time.time() - s.get("t", 0) < RESUME_S
                if resume:                       # demandée dès maintenant : un arrêt de l'utilisateur l'annule, et le
                    r.desired = r.relaunch_pending = True   # suivi attend la fin de l'échange avant de juger
            self.r[r.udn] = r
        if new:
            log.info("Lecteur DLNA trouvé : %s (%s %s, %s)", r.name, r.manufacturer, r.model, r.ip)
        if resume:
            log.info("Reprise de la lecture sur %s", r.name)
            try:
                threading.Thread(target=self._relaunch, args=(r.udn,), daemon=True).start()
            except RuntimeError:                 # plus de fil possible : le suivi (_check) s'en chargera
                with self.lock:
                    r.relaunch_pending, r.lost_t = False, time.monotonic()

    def search(self):
        self.last_search = time.time()
        self.search_evt.set()

    # -------------------------------------------------------- commandes

    def play(self, udn, pref=None, length=None, after=None, auto=False):
        """Lecture du flux ; after : relance, sans effet si l'envoi portant ce jeton a été arrêté ou remplacé.
        auto : relance ou reprise faite par le service. Si elle échoue, la lecture reste demandée et le suivi (_check)
        réessaie pendant RETRY_S ; une demande de l'utilisateur refusée rend son erreur, sans autre essai."""
        with self.lock:
            r = self.r.get(udn)
            if not r:
                return "lecteur inconnu : relancer la recherche"
            if pref is not None:
                r.pref = pref
            if length is not None:
                r.length = length or None
            native = BUS.current_format()
            key = auto_key(r.sink, native, r.model) if r.pref == "auto" else r.pref
            ln = r.length or CFG["length"]
            avt, ip, name, sink = r.avt, r.ip, r.name, set(r.sink)
        t = target(key, native)
        if not t:
            if auto:                             # moteur en cours de redémarrage, par exemple : nouvel essai ensuite
                with self.lock:
                    if r.desired:
                        r.lost_t = r.lost_t or time.monotonic()
            return f"format {key} indisponible (ffmpeg absent ou format de la source inconnu)"
        mi = mime_index(t, sink)
        token = secrets.token_hex(4)
        url = stream_url(local_ip_for(ip), t, ln, mi, token)
        meta = didl([didl_item("1", "0", "Entrée ligne", [(t, url, mi)])])
        with self.lock:
            if (auto and not r.desired) or (after is not None and r.token != after):
                return ""                        # arrêté ou relancé par l'utilisateur entre-temps
            old = r.token
            r.token, r.desired, r.key, r.length_used = token, True, key, ln
            r.cmd_t = time.monotonic()
            r.error = r.note = ""
            if not auto:                         # demande de l'utilisateur : les essais repartent de zéro
                r.relaunch_pending = False       # (relance du service : levé par _relaunch, une fois l'échange fini)
                r.lost_t, r.retry_t, r.retry_n, r.back_t = 0.0, 0.0, 0, 0.0
        if old:
            stop_streams(old, "stopped")
        try:
            args = [("InstanceID", 0), ("CurrentURI", url), ("CurrentURIMetaData", meta)]
            try:
                soap(avt, "SetAVTransportURI", args)
            except SoapError:                    # certains lecteurs refusent de changer de flux en cours de lecture
                try:
                    soap(avt, "Stop", [("InstanceID", 0)])
                except SoapError:
                    pass
                time.sleep(0.5)
                soap(avt, "SetAVTransportURI", args)
            if r.token != token:                 # arrêté ou relancé autrement pendant l'échange
                return ""
            soap(avt, "Play", [("InstanceID", 0), ("Speed", "1")])
        except SoapError as e:
            retry = False
            with self.lock:
                if r.token == token:
                    now = time.monotonic()
                    # relance ratée (lecteur occupé, redémarré, Wi-Fi coupé) : la lecture reste demandée
                    retry = auto and now - (r.lost_t or now) < RETRY_S
                    if retry:
                        first, r.lost_t = not r.lost_t, r.lost_t or now
                        r.error, r.note = str(e), "nouvel essai"
                    else:
                        r.desired, r.token, r.error = False, None, str(e)
                        r.lost_t, r.retry_t, r.retry_n, r.back_t = 0.0, 0.0, 0, 0.0
            if retry:
                if first:                        # une ligne par panne dans le journal, pas une par essai
                    log.warning("Relance sur %s impossible : %s ; nouveaux essais pendant une heure", name, e)
                return f"{name} : {e}"
            self.save()
            log.warning("Lecture sur %s impossible : %s", name, e)
            return f"{name} : {e}"
        log.info("Lecture demandée à %s : %s (%s), taille %s", name, t["label"], t["mimes"][mi], ln)
        self.save()
        return ""

    def stop(self, udn):
        with self.lock:
            r = self.r.get(udn)
            if not r:
                return "lecteur inconnu"
            token, r.desired, r.token, r.note, r.error = r.token, False, None, "", ""
            r.relaunch_pending = False
            r.lost_t, r.retry_t, r.retry_n, r.back_t = 0.0, 0.0, 0, 0.0
            avt = r.avt
        if token:
            stop_streams(token)
        self.save()
        try:
            soap(avt, "Stop", [("InstanceID", 0)])
        except SoapError as e:
            return str(e)
        return ""

    def stop_all(self):
        with self.lock:
            udns = [r.udn for r in self.r.values() if r.desired]
        for u in udns:
            self.stop(u)

    def set_volume(self, udn, vol):
        with self.lock:
            r = self.r.get(udn)
            if not r or not r.rc:
                return "volume non réglable sur ce lecteur"
            rc = r.rc
        try:
            soap(rc, "SetVolume", [("InstanceID", 0), ("Channel", "Master"), ("DesiredVolume", int(vol))])
        except SoapError as e:
            return str(e)
        with self.lock:
            r.volume = int(vol)
        return ""

    def set_pref(self, udn, pref, length):
        """Nouveau format pour ce lecteur ; s'il joue le flux, il est relancé avec ce format."""
        with self.lock:
            r = self.r.get(udn)
            if not r:
                return "lecteur inconnu"
            r.pref, r.length = pref, length or None
            playing = r.desired and not r.lost_t  # lecteur perdu : le format servira à la prochaine relance
        self.save()
        return self.play(udn) if playing else ""

    def _relaunch(self, udn, token=None):
        """Reprise au démarrage (sans jeton), ou relance de l'envoi « token » une seconde après sa fin : abandonnée si
        l'utilisateur a arrêté ou relancé la lecture entre-temps."""
        with self.lock:
            r = self.r.get(udn)
            if not r or (token is not None and (not r.desired or r.token != token)):
                return
            if token is not None:
                r.relaunches += 1
        err = ""
        try:
            err = self.play(udn, after=token, auto=True)
        finally:
            with self.lock:
                r.relaunch_pending = False
                if r.desired:
                    r.cmd_t = time.monotonic()   # échange parfois long : le lecteur garde 12 s pour venir chercher le flux
                if err:
                    r.error = err

    def stream_ended(self, token, reason, sent, declared):
        with self.lock:
            r = next((x for x in self.r.values() if x.token == token and token), None)
            if not r or not r.desired or STOP.is_set():
                return
            r.end_t = time.monotonic()
            if reason in ("format", "length") or (declared and sent >= declared * 0.98):
                r.relaunch_pending = True
                log.info("Relance de %s (%s)", r.name, "format modifié" if reason == "format" else "fin de la taille annoncée")
                tm = threading.Timer(1.0, self._relaunch, args=(r.udn, token))
                tm.daemon = True
                try:
                    tm.start()
                except RuntimeError:             # plus de fil possible : le suivi (_check) réessaiera
                    r.relaunch_pending, r.lost_t = False, r.lost_t or time.monotonic()

    # -------------------------------------------------------- suivi

    def poll_loop(self):
        tick = 0
        while not STOP.wait(1.0):               # lecteurs en lecture : chaque seconde (retard) ; autres : 3 s
            tick += 1
            now = time.monotonic()
            with self.lock:
                for udn, r in list(self.r.items()):
                    if not r.desired and now - r.seen > r.max_age + 60:
                        del self.r[udn]
                        log.info("Lecteur DLNA disparu : %s", r.name)
                todo = [r for r in self.r.values() if not r.polling and (r.desired or tick % 3 == 0)]
                for r in todo:
                    r.polling = True
            for r in todo:
                try:
                    threading.Thread(target=self._poll, args=(r, tick % 3 == 0), daemon=True).start()
                except RuntimeError:             # plus de fil possible : relevé au prochain tour
                    r.polling = False

    def _measure(self, r):
        """Retard du lecteur : heure de capture de l'échantillon qu'il joue (position de lecture rapportée
        par GetPositionInfo) comparée à l'heure actuelle. La position n'est souvent donnée qu'à la seconde :
        le minimum des mesures récentes (prises à des instants variés) approche le retard réel."""
        with STREAMS_LOCK:
            st = max((s for s in STREAMS.values() if r.token and s.token == r.token),
                     key=lambda s: s.t0, default=None)
        if st is None or st.sub is None or st.sub.origin is None:
            return
        time.sleep(random.uniform(0, 0.4))
        t0 = time.monotonic()
        rel = soap(r.avt, "GetPositionInfo", [("InstanceID", 0)], timeout=2).get("RelTime", "")
        t1 = time.monotonic()
        m = re.match(r"^\s*(\d+):(\d\d):(\d\d)(?:[.,](\d+))?", rel or "")
        if not m:
            return
        pos = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + float("0." + (m.group(4) or "0"))
        with self.lock:
            if r.lat_stream != st.id:
                r.lat.clear()
                r.lat_stream, r.latency = st.id, None
            if pos <= 0:                         # position non suivie par ce lecteur, ou pas encore démarré
                return
            r.lat.append((t1, (t0 + t1) / 2 - st.sub.origin - pos))
            recent = [v for t, v in r.lat if t1 - t < 60]
            r.latency = round(min(recent), 2) if recent else None

    def _poll(self, r, full=True):
        try:
            state, uri, vol = None, "" if full else r.uri, r.volume   # relevé rapide : adresse inchangée
            fresh = False                        # adresse jouée obtenue par ce relevé
            try:
                state = soap(r.avt, "GetTransportInfo", [("InstanceID", 0)], timeout=3).get("CurrentTransportState") or None
                if state:                        # une réponse sans état ne dit rien du lecteur
                    r.ok_t = time.monotonic()
                if full and (r.desired or state in ("PLAYING", "TRANSITIONING", "PAUSED_PLAYBACK")):
                    uri = soap(r.avt, "GetMediaInfo", [("InstanceID", 0)], timeout=3).get("CurrentURI", "")
                    fresh = True
                if full and r.rc and (r.desired or f":{CFG['port']}/s/" in uri):
                    vol = int(soap(r.rc, "GetVolume", [("InstanceID", 0), ("Channel", "Master")], timeout=3)
                              .get("CurrentVolume") or 0)
                if r.desired and state == "PLAYING":
                    self._measure(r)
                if full and not r.sink and r.cm and time.monotonic() - r.sink_t > 60:
                    # formats inconnus (lecteur occupé ou lent lors de sa découverte) : nouvel essai
                    r.sink_t = time.monotonic()
                    sink = parse_sink(soap(r.cm, "GetProtocolInfo", [], timeout=5).get("Sink", ""))
                    if sink:
                        with self.lock:
                            r.sink = sink
                        log.info("%s : formats acceptés connus (%d)", r.name, len(sink))
            except (SoapError, ValueError):
                pass                             # state reste None si GetTransportInfo est sans réponse
            with self.lock:
                if state is None:                # sans réponse : l'adresse jouée n'est plus connue
                    uri, fresh = "", False
                if full or state is None:        # relevé complet sans l'adresse (GetMediaInfo en échec) : inconnue aussi
                    r.uri_t = time.monotonic() if fresh else 0.0
                r.state, r.uri = state, uri or ""
                if vol is not None:
                    r.volume = vol
                if not r.desired:
                    r.latency, r.lat_stream = None, None
                changed = self._check(r, fresh)
            if changed:
                self.save()
        finally:
            r.polling = False

    def _check(self, r, fresh=False):
        """Le lecteur joue-t-il toujours notre flux ? Sinon : arrêté ou réglé sur autre chose par l'utilisateur (lecture
        abandonnée), ou perdu (redémarrage, Wi-Fi coupé, relance refusée : lecture reprise à son retour, essais
        pendant RETRY_S). Appelé après chaque relevé, verrou pris ; fresh : ce relevé a obtenu l'adresse jouée."""
        if not r.desired or r.relaunch_pending:
            return False
        now = time.monotonic()
        if r.state is None and not r.lost_t and now - max(r.ok_t, r.cmd_t) >= 12:
            # sans réponse depuis 12 s (un relevé manqué n'est pas une panne) : redémarrage, Wi-Fi coupé, câble du Pi
            # débranché ; pas un geste de l'utilisateur. Noté même si l'envoi n'est pas encore fini : après une coupure
            # de courant du lecteur, il dure jusqu'au délai d'écriture, souvent plus longtemps que le redémarrage.
            r.lost_t = now
            log.info("%s : lecteur injoignable, lecture reprise à son retour (essais pendant une heure)", r.name)
        with STREAMS_LOCK:
            stream = any(s.token == r.token for s in STREAMS.values())
        if stream:
            if r.state in ("PLAYING", "TRANSITIONING"):   # il répond et lit notre envoi : tout va bien
                r.note = ""
                r.lost_t, r.retry_t, r.retry_n, r.back_t = 0.0, 0.0, 0, 0.0
            return False
        since = max(r.cmd_t, r.end_t)
        if now - since < 12:
            return False
        ours = f":{CFG['port']}/s/" in r.uri    # notre flux, jeton en cours ou jeton d'avant une relance refusée
        active = r.state in ("PLAYING", "TRANSITIONING", "PAUSED_PLAYBACK")
        if not r.lost_t:
            if r.state is None:
                return False                     # pas encore 12 s de silence
            if r.state in ("PLAYING", "TRANSITIONING") and r.token and r.token in r.uri:
                # il annonce notre adresse et se reconnecte peut-être. Resté joignable, il n'est pas relancé : ce peut
                # être une entrée changée sur l'appareil (HDMI, Bluetooth), qu'une relance reprendrait à l'utilisateur
                return False
            if active and not r.uri_t and now - since < 60:
                return False                     # ce qu'il joue n'est pas encore connu : relevé complet à venir
        if r.lost_t and now - r.lost_t < RETRY_S:
            if r.state is None:
                r.back_t, r.note = 0.0, "lecteur injoignable : lecture reprise à son retour"
                return False
            r.back_t = r.back_t or now
            r.note = "nouvel essai"
            if active and not fresh:
                return False                     # ce qu'il joue n'est connu que par un relevé complet : rien sans lui
            if active and ours and now - r.back_t < 20:
                return False                     # il joue encore notre adresse : il se reconnecte peut-être seul
            if not (active and not ours):        # une autre source choisie entre-temps est laissée en place
                if now >= r.retry_t:
                    r.retry_n += 1               # essais de plus en plus espacés : 15 s, 30 s, 1 min, puis 2 min
                    r.retry_t = now + min(15 * 2 ** (r.retry_n - 1), 120)
                    r.relaunch_pending = True
                    try:
                        threading.Thread(target=self._relaunch, args=(r.udn, r.token), daemon=True).start()
                    except RuntimeError:
                        r.relaunch_pending = False
                return False
        r.desired = False
        r.lost_t, r.retry_t, r.retry_n, r.back_t = 0.0, 0.0, 0, 0.0
        r.note = ("lecteur injoignable" if r.state is None
                  else "autre source choisie sur le lecteur" if (r.uri or active) and not ours
                  else "arrêté depuis le lecteur")
        log.info("%s : %s", r.name, r.note)
        r.token = None
        return True

    def name_for(self, token, ip):
        with self.lock:
            r = next((x for x in self.r.values() if token and x.token == token), None) \
                or next((x for x in self.r.values() if x.ip == ip), None)
            return r.name if r else "un lecteur DLNA"

    def status(self, native):
        with self.lock:
            out = []
            for r in sorted(self.r.values(), key=lambda x: x.name.lower()):
                b = sink_bases(r.sink)
                out.append({
                    "udn": r.udn, "name": r.name, "manufacturer": r.manufacturer, "model": r.model, "ip": r.ip,
                    "state": r.state, "volume": r.volume, "can_volume": bool(r.rc), "desired": r.desired,
                    "ours": bool(r.uri) and f":{CFG['port']}/s/" in r.uri,
                    "pref": r.pref, "length": r.length, "auto": auto_key(r.sink, native, r.model),
                    "playing": r.key if r.desired else None, "length_used": r.length_used if r.desired else None,
                    "error": r.error, "note": r.note, "relaunches": r.relaunches,
                    # retard indicatif (position rapportée par le lecteur : biaisée selon les modèles)
                    "latency_upnp": r.latency if r.desired else None,
                    "sink": {"known": bool(b), "wav": bool(b & {"audio/wav", "audio/x-wav", "audio/wave"}),
                             "flac": bool(b & {"audio/flac", "audio/x-flac"}), "l16": "audio/l16" in b,
                             "l24": "audio/l24" in b, "mp3": bool(b & {"audio/mpeg", "audio/mp3"})},
                })
            return out


# ---------------------------------------------------------------- SSDP (annonces et découverte)

class Ssdp:
    def __init__(self, udn):
        self.udn = udn
        self.ip = local_ip_for(SSDP_GROUP)
        self.answers = threading.Semaphore(ANSWERS_MAX)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        self.search_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            # Port ouvert pour l'adresse du groupe seulement (Windows ne le permet pas : adresse du PC)
            self.sock.bind((SSDP_GROUP if os.name == "posix" else self.ip, SSDP_PORT))
            self._join("0.0.0.0")
            for s in (self.sock, self.search_sock):
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
                s.settimeout(1.0)
        except OSError:
            self.sock.close()
            self.search_sock.close()
            raise
        for target_, args in ((self._listen, (self.sock, True)), (self._listen, (self.search_sock, False)),
                              (self._notify_loop, ()), (self._search_loop, ())):
            threading.Thread(target=target_, args=args, daemon=True).start()

    def _join(self, ip):
        self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                             socket.inet_aton(SSDP_GROUP) + socket.inet_aton(ip))

    def follow(self):
        """Adresse du Pi changée (câble branché ou débranché, autre réseau Wi-Fi) : écoute sur la nouvelle interface,
        nouvelle annonce et nouvelle recherche."""
        ip = local_ip_for(SSDP_GROUP)
        if ip == self.ip or ip.startswith("127."):
            return
        log.info("Adresse du Pi : %s (avant : %s), annonce et recherche relancées", ip, self.ip)
        self.ip = ip
        try:
            self._join(ip)
        except OSError as e:                     # interface déjà écoutée
            log.debug("Écoute SSDP sur %s : %s", ip, e)
        self.notify("ssdp:alive")
        MANAGER.search()

    def types(self):
        u = f"uuid:{self.udn}"
        return [("upnp:rootdevice", f"{u}::upnp:rootdevice"), (u, u), (DEV_MS, f"{u}::{DEV_MS}"),
                (SVC_CD, f"{u}::{SVC_CD}"), (SVC_CM, f"{u}::{SVC_CM}")]

    @staticmethod
    def location(ip):
        return f"http://{ip}:{CFG['port']}/description.xml"

    def _send(self, msg, addr, sock=None):
        try:
            (sock or self.sock).sendto(msg.encode(), addr)
        except OSError as e:
            log.debug("SSDP vers %s : %s", addr, e)

    def notify(self, nts):
        if not CFG["server"]:
            return
        ip = local_ip_for(SSDP_GROUP)
        for nt, usn in self.types():
            lines = ["NOTIFY * HTTP/1.1", f"HOST: {SSDP_GROUP}:{SSDP_PORT}", f"NT: {nt}", f"NTS: {nts}", f"USN: {usn}"]
            if nts == "ssdp:alive":
                lines += [f"CACHE-CONTROL: max-age={MAX_AGE}", f"LOCATION: {self.location(ip)}", f"SERVER: {SERVER}"]
            self._send("\r\n".join(lines) + "\r\n\r\n", (SSDP_GROUP, SSDP_PORT))

    def _notify_loop(self):
        for delay in (0.5, 1.5, 3.0):           # annonces répétées au démarrage (UDP peut en perdre)
            if STOP.wait(delay):
                return
            self.notify("ssdp:alive")
        while not STOP.wait(MAX_AGE / 6):
            self.notify("ssdp:alive")

    def _search_loop(self):
        delays = [0.2, 3.0]
        while not STOP.is_set():
            msg = ("M-SEARCH * HTTP/1.1\r\n" f"HOST: {SSDP_GROUP}:{SSDP_PORT}\r\n" 'MAN: "ssdp:discover"\r\n'
                   "MX: 2\r\nST: urn:schemas-upnp-org:device:MediaRenderer:1\r\n" f"USER-AGENT: {SERVER}\r\n\r\n")
            for _ in range(2):
                self._send(msg, (SSDP_GROUP, SSDP_PORT), self.search_sock)
            MANAGER.last_search = time.time()
            MANAGER.search_evt.wait(delays.pop(0) if delays else 120.0)
            MANAGER.search_evt.clear()

    def _listen(self, sock, multicast):
        while not STOP.is_set():
            try:
                data, addr = sock.recvfrom(8192)
            except socket.timeout:
                continue
            except OSError:                      # interface réseau coupée : sans pause, un cœur entier à tourner en rond
                STOP.wait(1.0)
                continue
            try:
                self.handle(data, addr, multicast)
            except Exception as e:               # paquet malformé : l'écoute continue
                log.debug("Message SSDP de %s ignoré : %r", addr[0], e)

    def handle(self, data, addr, multicast):
        """Message SSDP reçu : recherche d'un point de contrôle, annonce ou réponse d'un lecteur."""
        lines = data.decode("utf-8", "replace").split("\r\n")
        first = lines[0].upper()
        h = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                h[k.strip().upper()] = v.strip()
        m = re.search(r"max-age\s*=\s*(\d{1,9})", h.get("CACHE-CONTROL", ""), re.I)
        age = max(60, min(int(m.group(1)), 86400)) if m else MAX_AGE
        if first.startswith("M-SEARCH") and multicast:
            self._answer(h, addr)
        elif first.startswith("NOTIFY") and RENDERER_RX.search(h.get("NT", "")):
            if h.get("NTS") == "ssdp:alive":
                MANAGER.seen(h.get("LOCATION", ""), h.get("USN", ""), age, addr[0])
            elif h.get("NTS") == "ssdp:byebye":
                MANAGER.gone(h.get("USN", ""))
        elif first.startswith("HTTP/1.") and " 200" in first and RENDERER_RX.search(h.get("ST", "")):
            MANAGER.seen(h.get("LOCATION", ""), h.get("USN", ""), age, addr[0])

    def _answer(self, h, addr):
        if not CFG["server"] or h.get("MAN", "").strip('"') != "ssdp:discover":
            return
        st = h.get("ST", "")
        match = self.types() if st == "ssdp:all" else [x for x in self.types() if x[0] == st]
        if not match:
            return
        try:
            mx = max(0, min(int(h.get("MX", "1")), 3))
        except ValueError:
            mx = 1
        if not self.answers.acquire(blocking=False):      # déjà ANSWERS_MAX réponses en attente
            return
        ip = local_ip_for(addr[0])
        msgs = ["\r\n".join(["HTTP/1.1 200 OK", f"CACHE-CONTROL: max-age={MAX_AGE}", f"DATE: {formatdate(usegmt=True)}",
                             "EXT:", f"LOCATION: {self.location(ip)}", f"SERVER: {SERVER}", f"ST: {nt}",
                             f"USN: {usn}"]) + "\r\n\r\n" for nt, usn in match]

        def reply():
            try:
                for m in msgs:
                    self._send(m, addr)
            finally:
                self.answers.release()
        tm = threading.Timer(random.uniform(0, mx * 0.8), reply)
        tm.daemon = True
        try:
            tm.start()
        except RuntimeError:
            self.answers.release()


# ---------------------------------------------------------------- Serveur de médias (UPnP)

def scpd(actions, variables):
    a = "".join(f"<action><name>{n}</name><argumentList>" + "".join(
        f"<argument><name>{an}</name><direction>{d}</direction><relatedStateVariable>{v}</relatedStateVariable></argument>"
        for an, d, v in args) + "</argumentList></action>" for n, args in actions)
    s = "".join(f'<stateVariable sendEvents="{"yes" if ev else "no"}"><name>{n}</name><dataType>{t}</dataType>'
                + (("<allowedValueList>" + "".join(f"<allowedValue>{x}</allowedValue>" for x in allowed)
                    + "</allowedValueList>") if allowed else "") + "</stateVariable>"
                for n, t, ev, allowed in variables)
    return ('<?xml version="1.0" encoding="utf-8"?>\n<scpd xmlns="urn:schemas-upnp-org:service-1-0">'
            f"<specVersion><major>1</major><minor>0</minor></specVersion><actionList>{a}</actionList>"
            f"<serviceStateTable>{s}</serviceStateTable></scpd>")


SCPD_CD = scpd([
    ("Browse", [("ObjectID", "in", "A_ARG_TYPE_ObjectID"), ("BrowseFlag", "in", "A_ARG_TYPE_BrowseFlag"),
                ("Filter", "in", "A_ARG_TYPE_Filter"), ("StartingIndex", "in", "A_ARG_TYPE_Index"),
                ("RequestedCount", "in", "A_ARG_TYPE_Count"), ("SortCriteria", "in", "A_ARG_TYPE_SortCriteria"),
                ("Result", "out", "A_ARG_TYPE_Result"), ("NumberReturned", "out", "A_ARG_TYPE_Count"),
                ("TotalMatches", "out", "A_ARG_TYPE_Count"), ("UpdateID", "out", "A_ARG_TYPE_UpdateID")]),
    ("GetSearchCapabilities", [("SearchCaps", "out", "SearchCapabilities")]),
    ("GetSortCapabilities", [("SortCaps", "out", "SortCapabilities")]),
    ("GetSystemUpdateID", [("Id", "out", "SystemUpdateID")]),
], [("SystemUpdateID", "ui4", True, None), ("SearchCapabilities", "string", False, None),
    ("SortCapabilities", "string", False, None), ("A_ARG_TYPE_ObjectID", "string", False, None),
    ("A_ARG_TYPE_Result", "string", False, None), ("A_ARG_TYPE_Filter", "string", False, None),
    ("A_ARG_TYPE_SortCriteria", "string", False, None), ("A_ARG_TYPE_Index", "ui4", False, None),
    ("A_ARG_TYPE_Count", "ui4", False, None), ("A_ARG_TYPE_UpdateID", "ui4", False, None),
    ("A_ARG_TYPE_BrowseFlag", "string", False, ["BrowseMetadata", "BrowseDirectChildren"])])

SCPD_CM = scpd([
    ("GetProtocolInfo", [("Source", "out", "SourceProtocolInfo"), ("Sink", "out", "SinkProtocolInfo")]),
    ("GetCurrentConnectionIDs", [("ConnectionIDs", "out", "CurrentConnectionIDs")]),
    ("GetCurrentConnectionInfo", [("ConnectionID", "in", "A_ARG_TYPE_ConnectionID"),
                                  ("RcsID", "out", "A_ARG_TYPE_RcsID"), ("AVTransportID", "out", "A_ARG_TYPE_AVTransportID"),
                                  ("ProtocolInfo", "out", "A_ARG_TYPE_ProtocolInfo"),
                                  ("PeerConnectionManager", "out", "A_ARG_TYPE_ConnectionManager"),
                                  ("PeerConnectionID", "out", "A_ARG_TYPE_ConnectionID"),
                                  ("Direction", "out", "A_ARG_TYPE_Direction"),
                                  ("Status", "out", "A_ARG_TYPE_ConnectionStatus")]),
], [("SourceProtocolInfo", "string", True, None), ("SinkProtocolInfo", "string", True, None),
    ("CurrentConnectionIDs", "string", True, None),
    ("A_ARG_TYPE_ConnectionStatus", "string", False, ["OK", "ContentFormatMismatch", "InsufficientBandwidth",
                                                      "UnreliableChannel", "Unknown"]),
    ("A_ARG_TYPE_ConnectionManager", "string", False, None),
    ("A_ARG_TYPE_Direction", "string", False, ["Input", "Output"]),
    ("A_ARG_TYPE_ProtocolInfo", "string", False, None), ("A_ARG_TYPE_ConnectionID", "i4", False, None),
    ("A_ARG_TYPE_AVTransportID", "i4", False, None), ("A_ARG_TYPE_RcsID", "i4", False, None)])


def description(udn, ip):
    svc = "".join(
        f"<service><serviceType>{t}</serviceType><serviceId>urn:upnp-org:serviceId:{i}</serviceId>"
        f"<SCPDURL>/{p}.xml</SCPDURL><controlURL>/ctl/{p}</controlURL><eventSubURL>/evt/{p}</eventSubURL></service>"
        for t, i, p in ((SVC_CD, "ContentDirectory", "cd"), (SVC_CM, "ConnectionManager", "cm")))
    return ('<?xml version="1.0" encoding="utf-8"?>\n<root xmlns="urn:schemas-upnp-org:device-1-0" '
            'xmlns:dlna="urn:schemas-dlna-org:device-1-0"><specVersion><major>1</major><minor>0</minor></specVersion>'
            f"<device><deviceType>{DEV_MS}</deviceType><dlna:X_DLNADOC>DMS-1.50</dlna:X_DLNADOC>"
            f"<friendlyName>{xesc(CFG['name'])}</friendlyName><manufacturer>AudioPiTx</manufacturer>"
            "<manufacturerURL>https://github.com/AlexandreLuce/AudioPiTx</manufacturerURL>"
            "<modelDescription>Entrée ligne réseau (Raspberry Pi + ADC I2S)</modelDescription>"
            f"<modelName>AudioPiTx</modelName><modelNumber>{VERSION}</modelNumber><UDN>uuid:{udn}</UDN>"
            f"<presentationURL>http://{ip}/</presentationURL><serviceList>{svc}</serviceList></device></root>")


UPDATE = {"id": 1, "native": None}


def browse(args, host):
    """ContentDirectory : 0 = racine ; 1 = « Entrée ligne » (tous les formats) ; f = dossier des formats,
    f.<profil> = l'entrée ligne dans un format précis."""
    native = BUS.current_format()
    if native != UPDATE["native"]:              # format de la source modifié : les points de contrôle relisent
        UPDATE["id"] += UPDATE["native"] is not None
        UPDATE["native"] = native
    ps = profiles(native, dedupe=True)
    first = next((t for t in ps if t["key"] == CFG["profile"]), None)
    order = ([first] if first else []) + [t for t in ps if t is not first]

    def res(ts):
        return [(t, stream_url(host, t, CFG["length"], 0, "dms"), 0) for t in ts]

    objs = {
        "0": didl_container("0", "-1", CFG["name"], 2),
        "1": didl_item("1", "0", "Entrée ligne", res(order)),
        "f": didl_container("f", "0", "Entrée ligne · formats", len(ps)),
    }
    for t in ps:
        objs["f." + t["key"]] = didl_item("f." + t["key"], "f", f"Entrée ligne · {t['label']}", res([t]))
    children = {"0": ["1", "f"], "f": ["f." + t["key"] for t in ps]}
    oid, flag = args.get("ObjectID", "0"), args.get("BrowseFlag", "")
    if oid not in objs:
        raise UpnpFault(701, "No such object")
    try:
        start, count = int(args.get("StartingIndex") or 0), int(args.get("RequestedCount") or 0)
    except ValueError:
        raise UpnpFault(402, "Invalid Args") from None
    if flag == "BrowseMetadata":
        sel, total = [oid], 1
    elif flag == "BrowseDirectChildren":
        kids = children.get(oid, [])
        sel, total = kids[start:start + count if count else None], len(kids)
    else:
        raise UpnpFault(402, "Invalid Args")
    return [("Result", didl(objs[k] for k in sel)), ("NumberReturned", len(sel)), ("TotalMatches", total),
            ("UpdateID", UPDATE["id"])]


class UpnpFault(Exception):
    def __init__(self, code, desc):
        super().__init__(desc)
        self.code, self.desc = code, desc


def soap_reply(stype, action, out):
    return ('<?xml version="1.0" encoding="utf-8"?>\n<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:{action}Response xmlns:u="{stype}">' + "".join(f"<{k}>{xesc(v)}</{k}>" for k, v in out)
            + f"</u:{action}Response></s:Body></s:Envelope>")


def soap_fault(code, desc):
    return ('<?xml version="1.0" encoding="utf-8"?>\n<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><s:Fault>'
            "<faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring><detail>"
            f'<UPnPError xmlns="urn:schemas-upnp-org:control-1-0"><errorCode>{code}</errorCode>'
            f"<errorDescription>{xesc(desc)}</errorDescription></UPnPError></detail></s:Fault></s:Body></s:Envelope>")


def source_protocols():
    return ",".join(protocol_info(t, mi) for t in profiles(BUS.current_format(), dedupe=True)
                    for mi in range(len(t["mimes"])))


def send_event(url, sid, props):
    """Premier événement d'un abonnement (valeurs initiales des variables), comme le demande UPnP."""
    time.sleep(0.3)
    body = ('<?xml version="1.0" encoding="utf-8"?>\n<e:propertyset xmlns:e="urn:schemas-upnp-org:event-1-0">'
            + "".join(f"<e:property><{k}>{xesc(v)}</{k}></e:property>" for k, v in props) + "</e:propertyset>")
    try:
        u = urllib.parse.urlsplit(url)
        c = _DeadlineConnection(u.hostname, u.port or 80, timeout=5)
        try:
            c.request("NOTIFY", u.path or "/", body.encode(), {"Content-Type": 'text/xml; charset="utf-8"',
                                                              "NT": "upnp:event", "NTS": "upnp:propchange",
                                                              "SID": sid, "SEQ": "0"})
            c.getresponse()                      # corps jamais lu : un appareil pourrait en envoyer un sans fin
        finally:
            c.close()
    except (OSError, ValueError, http.client.HTTPException) as e:
        log.debug("Événement UPnP vers %s : %s", url, e)


EVENTS = threading.BoundedSemaphore(EVENTS_MAX)


def _event(*a):
    try:
        send_event(*a)
    finally:
        EVENTS.release()


STREAM_RX = re.compile(r"^/s/([a-z0-9]+)/([a-z0-9]+)/(\d)/([A-Za-z0-9]{1,16})/[^/]*$")
# Lecteur Windows Media (Media Foundation) : refuse un WAV sans taille ; il lui faut un Content-Length
WINDOWS_UA_RX = re.compile(r"NSPlayer|WMFSDK|Windows-Media-Player", re.I)


class Server(ThreadingHTTPServer):
    """Au plus MAX_CONN connexions à la fois : au-delà, la nouvelle est fermée aussitôt (comme la page web)."""
    daemon_threads = True
    allow_reuse_address = True
    MAX_CONN = 64

    def __init__(self, *a, **k):
        self.slots = threading.BoundedSemaphore(self.MAX_CONN)
        super().__init__(*a, **k)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except RuntimeError:                    # plus de fil possible
            self.slots.release()
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60                            # connexion muette fermée : chacune gardait un fil pour toujours

    def version_string(self):
        return SERVER

    def log_message(self, *a):
        pass

    def reply(self, code, body, ctype='text/xml; charset="utf-8"', extra=()):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in extra:
            self.send_header(k, str(v).replace("\r", "").replace("\n", ""))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def host(self):
        return self.connection.getsockname()[0]

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/s/"):
            return self.stream()
        if path == "/description.xml":
            return self.reply(200, description(UDN, self.host()))
        if path == "/cd.xml":
            return self.reply(200, SCPD_CD)
        if path == "/cm.xml":
            return self.reply(200, SCPD_CM)
        self.reply(404, "", "text/plain")

    def stream(self):
        m = STREAM_RX.match(urllib.parse.urlsplit(self.path).path)
        native = BUS.current_format()
        t = target(m.group(1), native) if m else None
        if not t or m.group(2) not in LENGTHS:
            return self.reply(404, "Flux indisponible", "text/plain; charset=utf-8")
        length, mi, token = m.group(2), int(m.group(3)), m.group(4)
        mi = mi if mi < len(t["mimes"]) else 0
        if length == "chunked" and self.request_version != "HTTP/1.1":
            length = "none"
        if t["cont"] == "wav" and length in ("none", "chunked") and WINDOWS_UA_RX.search(self.headers.get("User-Agent") or ""):
            length = "u32"
        wav_data, total = 0xFFFFFFFF, None
        if length == "u32":
            if t["cont"] == "wav":
                ba = t["ch"] * t["bits"] // 8
                wav_data = (0xFFFFFFFF - 44) // ba * ba
                total = wav_data + 44
            else:
                total = 0xFFFFFFFF
        elif length == "huge":
            total = 10 ** 12
        if self.command == "HEAD":
            return self.stream_headers(t, mi, length, total)
        s = Stream(self, t, native, length, total, wav_data, token)
        with STREAMS_LOCK:                       # place comptée et prise d'un coup : une rafale ne passe pas la limite
            full = len(STREAMS) >= STREAMS_MAX or (
                t["ffmpeg"] and sum(o.t["ffmpeg"] for o in STREAMS.values()) >= FFMPEG_MAX)
            if not full:
                STREAMS[s.id] = s
        if full:                                 # chaque flux codé occupe un ffmpeg : le son passe avant
            log.warning("Lecture refusée à %s : trop de lecteurs à la fois", self.client_address[0])
            return self.reply(503, "Trop de lecteurs à la fois", "text/plain; charset=utf-8")
        try:
            self.stream_headers(t, mi, length, total)
            s.run()
        finally:
            with STREAMS_LOCK:
                STREAMS.pop(s.id, None)

    def stream_headers(self, t, mi, length, total):
        self.send_response(200)
        self.send_header("Content-Type", t["mimes"][mi])
        self.send_header("transferMode.dlna.org", "Streaming")
        self.send_header("contentFeatures.dlna.org", features(t))
        self.send_header("Cache-Control", "no-cache")
        if total is not None:
            self.send_header("Content-Length", str(total))
        elif length == "chunked":
            self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if not 0 <= n <= 1 << 16 or self.headers.get("Transfer-Encoding"):
            self.close_connection = True         # corps pas lu en entier : la suite n'est pas une nouvelle requête
        body = self.rfile.read(min(n, 1 << 16)) if n > 0 else b""
        if path == "/local/cmd":
            return self.local_cmd(body)
        if path not in ("/ctl/cd", "/ctl/cm"):
            return self.reply(404, "", "text/plain")
        stype = SVC_CD if path == "/ctl/cd" else SVC_CM
        try:
            root = parse_xml(body)
            b = next((c for c in root if local(c.tag) == "Body"), None)
            act = next(iter(b)) if b is not None and len(b) else None
            if act is None:
                raise UpnpFault(401, "Invalid Action")
            action, args = local(act.tag), {local(c.tag): (c.text or "") for c in act}
            out = self.action(path, action, args)
        except UpnpFault as f:
            return self.reply(500, soap_fault(f.code, f.desc), extra=(("EXT", ""),))
        except ET.ParseError:
            return self.reply(500, soap_fault(401, "Invalid Action"), extra=(("EXT", ""),))
        self.reply(200, soap_reply(stype, action, out), extra=(("EXT", ""),))

    def action(self, path, action, args):
        if path == "/ctl/cd":
            if action == "Browse":
                return browse(args, self.host())
            if action == "GetSearchCapabilities":
                return [("SearchCaps", "")]
            if action == "GetSortCapabilities":
                return [("SortCaps", "")]
            if action == "GetSystemUpdateID":
                return [("Id", UPDATE["id"])]
        else:
            if action == "GetProtocolInfo":
                return [("Source", source_protocols()), ("Sink", "")]
            if action == "GetCurrentConnectionIDs":
                return [("ConnectionIDs", "0")]
            if action == "GetCurrentConnectionInfo":
                if args.get("ConnectionID", "0") != "0":
                    raise UpnpFault(706, "Invalid connection reference")
                return [("RcsID", -1), ("AVTransportID", -1), ("ProtocolInfo", ""), ("PeerConnectionManager", ""),
                        ("PeerConnectionID", -1), ("Direction", "Output"), ("Status", "OK")]
        raise UpnpFault(401, "Invalid Action")

    def do_SUBSCRIBE(self):
        path = urllib.parse.urlsplit(self.path).path
        if path not in ("/evt/cd", "/evt/cm"):
            return self.reply(404, "", "text/plain")
        sid = self.headers.get("SID")
        if not sid:
            urls = [u for u in re.findall(r"<(http://[^<>]+)>", self.headers.get("CALLBACK", ""))
                    if same_host(u, self.client_address[0])]  # événements envoyés au demandeur seulement
            if not urls or self.headers.get("NT") != "upnp:event":
                return self.reply(412, "", "text/plain")
            sid = f"uuid:{uuid.uuid4()}"
            props = ([("SystemUpdateID", UPDATE["id"])] if path == "/evt/cd" else
                     [("SourceProtocolInfo", source_protocols()), ("SinkProtocolInfo", ""), ("CurrentConnectionIDs", "0")])
            if EVENTS.acquire(blocking=False):   # rafale d'abonnements : au-delà, pas de premier événement
                try:
                    threading.Thread(target=_event, args=(urls[0], sid, props), daemon=True).start()
                except RuntimeError:
                    EVENTS.release()
        self.reply(200, "", "text/plain", extra=(("SID", sid), ("TIMEOUT", "Second-1800")))

    def do_UNSUBSCRIBE(self):
        self.reply(200, "", "text/plain")

    def local_cmd(self, body):
        """Commandes de la page web (adresse locale uniquement)."""
        if self.client_address[0] != "127.0.0.1":
            return self.reply(403, json.dumps({"error": "interdit"}), "application/json")
        try:
            c = json.loads(body or b"{}")
            if not isinstance(c, dict):
                raise ValueError
        except (ValueError, RecursionError):
            return self.reply(400, json.dumps({"error": "JSON invalide"}), "application/json")
        a, udn = c.get("action"), str(c.get("udn", ""))
        pref, length = c.get("profile"), c.get("length")        # absents : préférences du lecteur conservées
        if (pref is not None and pref not in PROFILES + ("auto",)) or (length and length not in LENGTHS):
            return self.reply(400, json.dumps({"error": "format inconnu"}), "application/json")
        if a == "search":
            MANAGER.search()
            err = ""
        elif a == "play":
            err = MANAGER.play(udn, pref, length)
        elif a == "stop":
            err = MANAGER.stop(udn)
        elif a == "stopall":
            MANAGER.stop_all()
            err = ""
        elif a == "pref":
            err = MANAGER.set_pref(udn, pref or "auto", length or "")
        elif a == "volume":
            try:
                err = MANAGER.set_volume(udn, max(0, min(100, int(c.get("volume")))))
            except (TypeError, ValueError, OverflowError):
                err = "volume invalide"
        else:
            return self.reply(400, json.dumps({"error": "action inconnue"}), "application/json")
        write_status()
        if err:
            return self.reply(409, json.dumps({"error": err}, ensure_ascii=False), "application/json; charset=utf-8")
        self.reply(200, json.dumps({"ok": True}), "application/json")


# ---------------------------------------------------------------- État et démarrage

UDN = ""
SSDP = None
STATUS_LOCK = threading.Lock()


def write_status():
    native = BUS.current_format()
    with STREAMS_LOCK:
        streams = list(STREAMS.values())
    now, wall = time.monotonic(), time.time()
    st = {
        "t": wall, "version": VERSION, "name": CFG["name"], "port": CFG["port"], "server": CFG["server"],
        "ssdp": SSDP is not None, "ip": local_ip_for(SSDP_GROUP), "ffmpeg": bool(FFMPEG), "soxr": SOXR, "uuid": UDN,
        "native": list(native) if native else None, "live": BUS.live(),
        "profile": CFG["profile"], "length": CFG["length"],
        "profiles": [{"key": t["key"], "label": t["label"], "ffmpeg": t["ffmpeg"]} for t in profiles(native)],
        "missing": [k for k in PROFILES if native and target(k, native) is None],
        "renderers": MANAGER.status(native), "last_search": MANAGER.last_search,
        "clients": [{"id": s.id, "ip": s.ip, "ua": s.ua, "who": MANAGER.name_for(s.token, s.ip), "dms": s.token == "dms",
                     "profile": s.t["key"], "label": s.t["label"], "length": s.length, "since": s.since,
                     "bytes": s.sent, "drops": s.sub.drops if s.sub else 0,
                     # durée de flux produite depuis son début (heure de capture) : position de lecture + retard
                     "pos": round(now - s.sub.origin, 3) if s.sub and s.sub.origin is not None else None}
                    for s in streams],
    }
    with STATUS_LOCK:
        try:
            write_atomic(STATUS, json.dumps(st, ensure_ascii=False))
        except OSError:
            pass


def status_loop():
    while True:
        write_status()
        try:
            with open(ALIVE, "w") as f:
                f.write("1")
        except OSError:
            pass
        watchdog.ping()                     # l'état demande les verrous des lecteurs et des flux : bloqués = service figé
        if STOP.wait(1.0):
            return


def load_udn():
    path = os.path.join(STATE_DIR, "uuid")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return str(uuid.UUID(f.read().strip()))
    except (OSError, ValueError):
        u = str(uuid.uuid4())
        try:
            write_atomic(path, u + "\n")
        except OSError as e:
            log.warning("Identifiant UPnP non enregistré : %s", e)
        return u


def on_stop(*_):
    """Signal d'arrêt. STOP est posé par un autre fil : le signal peut couper STOP.wait(), qui tient le verrou que set()
    demande ; le service restait alors bloqué, et systemd le tuait 90 s plus tard."""
    _thread.start_new_thread(STOP.set, ())


SSDP_ERR = ""


def keep_ssdp():
    """Annonces et découverte, démarrées dès que possible : sans réseau au démarrage du Pi, l'abonnement au groupe est
    refusé ; sans nouvel essai, aucun lecteur n'était trouvé jusqu'au redémarrage du service."""
    global SSDP, SSDP_ERR
    if SSDP:
        return SSDP.follow()
    try:
        SSDP = Ssdp(UDN)
    except OSError as e:
        if str(e) != SSDP_ERR:
            log.error("SSDP indisponible (pas encore de réseau, ou port %d occupé par un autre serveur DLNA), nouvel essai "
                      "toutes les 10 s : %s", SSDP_PORT, e)
        SSDP_ERR = str(e)
    else:
        if SSDP_ERR:
            log.info("SSDP disponible")
        SSDP_ERR = ""


def main():
    global CFG, BUS, MANAGER, UDN
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    CFG = load_conf()
    os.makedirs(STATE_DIR, exist_ok=True)
    UDN = load_udn()
    BUS = Bus()
    MANAGER = Manager()
    srv = Server(("0.0.0.0", CFG["port"]), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    keep_ssdp()
    threading.Thread(target=MANAGER.poll_loop, daemon=True).start()
    threading.Thread(target=status_loop, daemon=True).start()
    log.info("Flux DLNA %s : « %s », port %d, serveur de médias %s, ffmpeg %s, identifiant uuid:%s", VERSION,
             CFG["name"], CFG["port"], "visible" if CFG["server"] else "masqué",
             "présent" if FFMPEG else "absent (WAV et LPCM natifs seulement)", UDN)
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, on_stop)
    while not STOP.wait(10.0):
        keep_ssdp()
    log.info("Arrêt du flux DLNA")
    if SSDP:
        SSDP.notify("ssdp:byebye")
    MANAGER.save()
    stop_streams(reason="shutdown")
    time.sleep(0.3)
    srv.shutdown()
    unlink(STATUS)
    unlink(ALIVE)


if __name__ == "__main__":
    main()
