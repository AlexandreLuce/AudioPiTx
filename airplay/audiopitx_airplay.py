#!/usr/bin/env python3
"""Flux AirPlay d'AudioPiTx : envoi de l'entrée ligne vers les enceintes, amplis et TV AirPlay du réseau.

- Protocole AirPlay 1 (RAOP) : 44,1 kHz, 16 bits, stéréo, sans perte (ALAC non compressé, ou PCM). Beaucoup d'appareils
  AirPlay 2 l'acceptent aussi ; ceux qui exigent l'appairage d'AirPlay 2 (HomePod, Apple TV récente) sont signalés.
- Les appareils sont cherchés en mDNS (_raop._tcp) ; depuis la page web, un clic lance ou arrête la lecture, volume réglable.
- Un seul flux pour tous : mêmes paquets, même horloge. Les appareils jouent chaque son à l'heure de sa capture plus
  le retard choisi (AIRPLAY_DELAY), donc ensemble d'une pièce à l'autre.
- Le son vient du moteur audio (flux commun /run/audiopitx/audio, après le gain et les égaliseurs), lu tant qu'un
  appareil écoute ; ffmpeg le ramène à 44,1 kHz et 16 bits (sans lui : source à 44,1 kHz seulement). Moteur arrêté :
  du silence est envoyé, l'appareil reste connecté.
- Coupure (Wi-Fi, appareil débranché) : nouveaux essais pendant une heure ; appareil repris par quelqu'un d'autre ou
  arrêté chez lui : la lecture n'est pas relancée.
- État dans /run/audiopitx-airplay/status.json ; commandes de la page web sur 127.0.0.1 seulement (/local/cmd).

Bibliothèque standard uniquement ; ffmpeg pour les sources à une autre fréquence que 44,1 kHz.
"""
import _thread
import collections
import hashlib
import json
import logging
import os
import re
import secrets
import select
import shutil
import signal
import socket
import struct
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import audiopitx_bus as apbus
import audiopitx_watchdog as watchdog

try:
    import fcntl
except ImportError:                             # Windows (essais) : une seule interface, celle de la route par défaut
    fcntl = None

VERSION = "1.0.4"
CONF = os.environ.get("AUDIOPITX_AIRPLAY_CONF", "/etc/default/audiopitx-airplay")
STATE_DIR = os.environ.get("STATE_DIRECTORY", "/var/lib/audiopitx-airplay").split(":")[0]
RUN_DIR = os.environ.get("RUNTIME_DIRECTORY", "/run/audiopitx-airplay").split(":")[0]
STATUS = os.path.join(RUN_DIR, "status.json")   # état, lu par la page web
FFMPEG = shutil.which("ffmpeg")

RATE, SPF = 44100, 352                          # format du protocole : fréquence, trames par paquet (8 ms)
PCM_BYTES = SPF * 4
FIXED_LAT = 11025                               # retard que les appareils ajoutent d'eux-mêmes (0,25 s)
RING = 1024                                     # paquets gardés pour les renvois (≈ 8 s)
RESEND_RATE = 4 * RATE / SPF                    # renvois par seconde et par appareil : 4 fois le débit du son au plus
LEAD = 48                                       # premier paquet annoncé un peu à l'avance (≈ 0,4 s)
BLOCK_S = 0.02                                  # flux commun lu par blocs de 20 ms
GAP_S = 0.03                                    # écart avec l'heure de capture au-delà duquel le flux est recalé
SILENCE_S = 0.5                                 # sans son pendant ce temps (moteur arrêté) : du silence
KEEPALIVE_S = 5.0                               # signe de vie de l'appareil demandé toutes les 5 s
STUCK_S = 30.0                                  # lecture du son bloquée (ffmpeg figé) : le service est relancé
GIVE_UP_S = 3600                                # appareil injoignable : abandon au bout d'une heure
RESUME_S = 900                                  # au redémarrage, reprise des lectures en cours il y a moins de 15 min
SAVE_S = 300                                    # lecture en cours : heure notée sur la carte SD toutes les 5 min
DEVICES_MAX, SEND_MAX = 64, 16                  # bornes : le réseau ne peut pas épuiser le Pi
MDNS = ("224.0.0.251", 5353)
SEARCH_S = 60                                   # recherche périodique ; appareil oublié après trois sans réponse
SERVICE = "_raop._tcp.local"
AGENT = f"AirPlay/550.10 AudioPiTx/{VERSION}"
# Clé publique quelconque (Curve25519) : certains appareils (AirPort Express) veulent cet échange avant tout, et
# répondent sans rien vérifier ; le son circule ensuite en clair, comme pour les autres
AUTH_SETUP = b"\x01" + bytes.fromhex("5902ede90d4ef2bd4cb68a6330038207a94dbd50d8aa465b5d8c012a0c7e1d4e")

log = logging.getLogger("audiopitx-airplay")
STOP = threading.Event()
CFG = {}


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


def write_atomic(path, txt, mode=0o644):
    tmp = path + ".tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "w", encoding="utf-8") as f:
        f.write(txt)
    os.replace(tmp, path)


def load_conf():
    c = read_kv(CONF)

    def num(key, default, lo, hi):
        try:
            v = int(c.get(key) or default)
        except ValueError:
            v = default
        return v if lo <= v <= hi else default
    return {"name": (c.get("AIRPLAY_NAME") or "AudioPiTx")[:64], "delay": num("AIRPLAY_DELAY", 2000, 500, 4000),
            "port": num("AIRPLAY_PORT", 8931, 1025, 65535)}


def _has_soxr():
    """ffmpeg construit avec libsoxr (Raspberry Pi OS : oui) : rééchantillonneur de meilleure qualité, même coût."""
    try:
        return "--enable-libsoxr" in subprocess.run([FFMPEG, "-hide_banner", "-buildconf"], capture_output=True,
                                                    text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------- Horloge et paquets

# Heure donnée aux appareils : horloge monotone (celle des heures de capture), décalée une fois pour toutes. L'heure du
# Pi peut sauter (pas de pile : mise à l'heure par le réseau après le démarrage), pas celle-ci.
NTP_OFFSET = time.time() - time.monotonic() + 0x83AA7E80


def ntp(mono):
    """Heure monotone -> heure NTP (secondes, fraction)."""
    v = int((mono + NTP_OFFSET) * (1 << 32))
    return (v >> 32) & 0xFFFFFFFF, v & 0xFFFFFFFF


def swap16(pcm):
    """PCM 16 bits petit-boutiste <-> gros-boutiste."""
    out = bytearray(len(pcm))
    out[0::2], out[1::2] = pcm[1::2], pcm[0::2]
    return bytes(out)


def alac_frame(be):
    """Trame ALAC « non compressée » : 23 bits d'en-tête (stéréo, taille par défaut, sans compression), les
    échantillons gros-boutistes tels quels, 3 bits de fin."""
    bits = 23 + len(be) * 8 + 3
    pad = -bits % 8
    v = (((0x100001 << (len(be) * 8)) | int.from_bytes(be, "big")) << 3 | 7) << pad
    return v.to_bytes((bits + pad) // 8, "big")


def sync_packet(first, frame, mono, latency):
    """À l'heure « mono », la trame « frame » vient d'être captée ; l'appareil la jouera « latency » trames plus tard."""
    return struct.pack(">BBHIIII", 0x90 if first else 0x80, 0xD4, 7, (frame - latency) & 0xFFFFFFFF, *ntp(mono),
                       frame & 0xFFFFFFFF)


def timing_reply(req, received):
    """Réponse à une demande d'heure de l'appareil (32 octets)."""
    return b"\x80\xd3\x00\x07\x00\x00\x00\x00" + req[24:32] + struct.pack(">IIII", *ntp(received), *ntp(time.monotonic()))


# ---------------------------------------------------------------- Conversion en 44,1 kHz, 16 bits

class Converter:
    """PCM du flux commun -> 44,1 kHz, 16 bits, petit-boutiste, remis à out(octets) ; ffmpeg s'il est là (tramage,
    rééchantillonnage), sinon une source à 44,1 kHz réduite à 16 bits par audiopitx_bus (tramage aussi)."""

    def __init__(self, rate, out):
        self.rate, self.out = rate, out
        self.p = self.th = None
        if FFMPEG:
            af = f"aresample=osr={RATE}:osf=s16:dither_method=triangular"
            if rate != RATE and SOXR:
                af += ":resampler=soxr"
            # pas de « -fflags nobuffer » : il jette le premier paquet (85 ms), et tout serait joué trop tôt d'autant
            self.p = subprocess.Popen(
                [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-probesize", "32", "-analyzeduration", "0",
                 "-f", "s32le", "-ar", str(rate), "-ac", "2", "-i", "pipe:0", "-af", af,
                 "-f", "s16le", "-flush_packets", "1", "pipe:1"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
            self.th = threading.Thread(target=self._drain, daemon=True)
            self.th.start()
        elif rate != RATE:
            raise RuntimeError(f"ffmpeg nécessaire pour une source à {rate} Hz")

    def _drain(self):
        fd = self.p.stdout.fileno()
        while True:
            data = os.read(fd, 65536)
            if not data:
                return
            self.out(data)

    def write(self, data):
        """data : flux commun (stéréo, 32 bits)."""
        if self.p:
            self.p.stdin.write(data)
        else:
            self.out(apbus.to_s16(data))

    def close(self):
        """Fin de l'entrée : tout ce qui reste est converti et remis avant le retour."""
        if not self.p:
            return
        try:
            self.p.stdin.close()
        except OSError:
            pass
        self.th.join(3)
        if self.p.poll() is None:
            self.p.kill()
        self.p.wait()
        self.th.join(1)
        self.p.stdout.close()


class Stream:
    """Le flux commun mis en paquets AirPlay, une seule fois pour tous les appareils.

    La trame n du flux a été captée à l'heure origin + n / 44100. Cette origine suit doucement l'horloge de la carte
    ADC ; un trou dans la capture (moteur relancé, son sauté) est rempli de silence pour que l'heure reste juste."""

    def __init__(self):
        self.lock = threading.RLock()
        self.subs = []
        self.wake = threading.Event()
        self.ready = threading.Event()              # origine connue, paquets en cours
        self.origin = 0.0
        self.count = 0                              # paquets faits depuis le début
        self.rest = bytearray()
        self.ring = [None] * RING
        self.seq0, self.ts0, self.ssrc = secrets.randbelow(1 << 16), secrets.randbelow(1 << 32), secrets.randbits(32)
        self.native = None                          # fréquence de la source
        self.live = False
        self.error = ""
        self.lost = self.gaps = 0
        self.beat = time.monotonic()                # dernier tour de la boucle du son
        self.tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.tx.setblocking(False)
        self.ports = {}                             # adresse du Pi vue par l'appareil : (contrôle, heure)
        for fn in (self._feed, self._sync):
            threading.Thread(target=self._forever, args=(fn,), daemon=True).start()

    def open_ports(self, local):
        """Ports du contrôle et de l'heure, ouverts sur la seule adresse du Pi que l'appareil connaît (câble ou Wi-Fi),
        pas sur toutes ; gardés pour les appareils suivants. OSError : cette adresse n'est plus celle du Pi."""
        with self.lock:
            if local not in self.ports:
                pair = []
                try:
                    for _ in range(2):
                        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                        pair.append(s)
                        s.bind((local, 0))
                        s.setblocking(False)
                except OSError:
                    for s in pair:
                        s.close()
                    raise
                self.ports[local] = tuple(pair)
                threading.Thread(target=self._forever, args=(self._answer, *pair), daemon=True).start()
            return self.ports[local]

    @staticmethod
    def _forever(fn, *args):
        while not STOP.is_set():
            try:
                fn(*args)
            except Exception as e:
                log.exception("Flux AirPlay : %s", e)
                STOP.wait(1.0)

    # ------------------------------------------------------------ appareils

    def hold(self, sub):
        """Le flux tourne tant qu'un appareil le demande ; attend qu'il soit prêt."""
        with self.lock:
            if sub not in self.subs:
                self.subs.append(sub)
        self.wake.set()
        if not self.ready.wait(5):
            raise RtspError(self.error or "flux audio indisponible")

    def drop(self, sub):
        with self.lock:
            if sub in self.subs:
                self.subs.remove(sub)
        self.wake.set()

    def begin(self, sub):
        """Premier paquet d'un nouvel appareil : (numéro, numéro RTP, heure RTP)."""
        with self.lock:
            sub.begun = True
            k = self.count + LEAD
            return k, (self.seq0 + k) & 0xFFFF, (self.ts0 + k * SPF) & 0xFFFFFFFF

    def attach(self, sub, k):
        """L'appareil est prêt : son horloge, puis les paquets déjà faits depuis le numéro k, puis la suite."""
        with self.lock:
            if sub.broken:                              # numéros repartis d'ailleurs depuis begin()
                raise RtspError(sub.broken)
            sub.next = k
            sub.synced = False
            self._sync_one(sub, time.monotonic())
            for i in range(max(k, self.count - RING), self.count):
                self._send(sub, i)

    def _send(self, sub, k):
        slot = self.ring[k % RING]
        if sub.next is None or k < sub.next or slot is None or slot[0] != k:
            return
        pkt = self._packet(slot, sub.codec)
        if k == sub.next and not sub.sent:              # premier paquet : marqué
            pkt = pkt[:1] + b"\xe0" + pkt[2:]
        sub.next = k + 1
        try:
            self.tx.sendto(pkt, sub.audio)
            sub.sent += 1
        except OSError:                                 # réseau coupé, ou tampon plein : l'appareil le redemandera
            sub.errors += 1

    def _packet(self, slot, codec):
        k, pkts = slot
        if codec not in pkts:
            head = struct.pack(">BBHII", 0x80, 0x60, (self.seq0 + k) & 0xFFFF, (self.ts0 + k * SPF) & 0xFFFFFFFF, self.ssrc)
            pkts[codec] = head + (alac_frame(pkts["be"]) if codec == "alac" else pkts["be"])
        return pkts[codec]

    # ------------------------------------------------------------ son

    def _out(self, data):
        with self.lock:
            self.rest += data
            while len(self.rest) >= PCM_BYTES:
                be = swap16(self.rest[:PCM_BYTES])
                del self.rest[:PCM_BYTES]
                k, self.count = self.count, self.count + 1
                self.ring[k % RING] = (k, {"be": be})
                for s in self.subs:
                    self._send(s, k)

    def _made(self):
        """Durée de flux produite, en secondes depuis l'origine."""
        with self.lock:
            return (self.count * SPF + len(self.rest) // 4) / RATE

    def _feed(self):
        self.ready.clear()
        self.live = False
        while not self.subs:                            # personne n'écoute : rien n'est lu
            if STOP.is_set():
                return
            self.wake.wait(1.0)
            self.wake.clear()
            self.beat = time.monotonic()
        with self.lock:                                 # nouvelle origine : numéros et heures repartent d'ailleurs
            self.seq0, self.ts0 = secrets.randbelow(1 << 16), secrets.randbelow(1 << 32)
            self.count, self.ring = 0, [None] * RING
            self.rest.clear()
            self.gaps = 0
            for s in self.subs:                         # conversion arrêtée : ces appareils suivent les anciens numéros
                if s.begun:
                    s.next = None
                    s.lost("conversion du son interrompue")
        rd, conv, fed, n, origin = apbus.Reader(), None, 0.0, 0, None
        tol = GAP_S                                     # écart toléré ; 1 ms au raccord, où le son est coupé de toute façon
        last = time.monotonic()
        try:
            while True:
                self.beat = time.monotonic()
                with self.lock:                         # plus personne : un appareil arrivé après attendra la suite
                    if not self.subs or STOP.is_set():
                        self.ready.clear()
                        return
                blk = rd.read(secs=BLOCK_S, timeout=0.1)
                now = time.monotonic()
                if blk is None:
                    self.live = self.live and now - last < 1
                    if now - last < SILENCE_S:
                        continue
                    rate, data, t = (conv.rate if conv else RATE), None, now - SILENCE_S / 2
                else:
                    last, self.live = now, True
                    if blk.lost:
                        self.lost += blk.lost
                        log.info("Lecture du flux commun en retard : %.2f s de son sautées", blk.lost / blk.rate)
                    rate, data, t = blk.rate, blk.data, blk.t
                    if blk.disc:                        # son discontinu : heure reprise exactement, pas peu à peu
                        tol = 0.001
                if conv is None or conv.rate != rate:
                    if conv:                            # autre fréquence : la suite repart juste après ce qui est fait
                        conv.close()
                        conv = None
                        fed = self._made()
                        tol = 0.001
                    self.native = rate if data else self.native
                    try:
                        conv = Converter(rate, self._out)
                    except (OSError, RuntimeError) as e:
                        if str(e) != self.error:
                            log.error("Conversion impossible : %s", e)
                        self.error = str(e)
                        return STOP.wait(1.0)
                    self.error = ""
                if data:
                    self.native = rate
                if origin is None:
                    origin = t
                err = t - (origin + fed)                # heure de capture, comparée à celle qu'on attendait
                if abs(err) > STUCK_S:
                    raise OSError(f"heure de capture décalée de {err:.0f} s")
                if err > tol:                           # trou : silence jusqu'à cette heure
                    if data and err > GAP_S:
                        self.gaps += 1
                        log.info("Trou de %.0f ms dans le son : silence", err * 1000)
                    k = int(err * rate)
                    for i in range(0, k, rate // 10):
                        conv.write(bytes(min(rate // 10, k - i) * 8))
                    fed += k / rate
                    err -= k / rate
                elif err < -tol and data:               # son déjà remplacé par du silence : sauté
                    k = min(int(-err * rate), len(data) // 8)
                    data = data[k * 8:]
                    err += k / rate
                if data:
                    conv.write(data)
                    fed += len(data) // 8 / rate
                    n += 1
                    tol = GAP_S
                    origin += err / min(n, 500) if abs(err) < GAP_S else 0      # suit l'horloge de la carte (≈ 10 s)
                    self.origin = origin
                elif not self.ready.is_set():
                    self.origin = origin
                if self.count and not self.ready.is_set():
                    self.ready.set()
        except OSError as e:                            # ffmpeg arrêté net : tout repart
            log.warning("Conversion interrompue : %s", e)
        finally:
            self.ready.clear()
            self.live = False
            rd.close()
            if conv:
                conv.close()

    # ------------------------------------------------------------ horloge et renvois

    def _sync_one(self, sub, now):
        n = int((now - self.origin) * RATE)
        pkt = sync_packet(not sub.synced, self.ts0 + n, self.origin + n / RATE, int(CFG["delay"] * RATE / 1000) - FIXED_LAT)
        sub.synced = True
        try:
            sub.ctrl.sendto(pkt, sub.control)
        except OSError:
            sub.errors += 1

    def _sync(self):
        while not STOP.wait(1.0):
            with self.lock:
                now = time.monotonic()
                for s in self.subs:
                    if s.next is not None and self.ready.is_set():
                        self._sync_one(s, now)

    def _answer(self, ctrl, timing):
        """Demandes des appareils : heure du Pi, paquets perdus à renvoyer. Seuls les appareils en cours sont écoutés."""
        while not STOP.is_set():
            for s in select.select([ctrl, timing], [], [], 1.0)[0]:
                try:
                    data, addr = s.recvfrom(2048)
                except OSError:                         # Windows : port fermé chez l'appareil
                    continue
                now = time.monotonic()
                with self.lock:
                    subs = [x for x in self.subs if x.control and x.control[0] == addr[0]]
                if not subs or len(data) < 8:
                    continue
                kind = data[1] & 0x7F
                try:
                    if s is timing and kind == 0x52 and len(data) >= 32:
                        s.sendto(timing_reply(data, now), addr)
                    elif s is ctrl and kind == 0x55:
                        self._resend(next((x for x in subs if x.control == addr), subs[0]), addr, *struct.unpack_from(">HH", data, 4))
                except OSError:
                    pass

    def _resend(self, sub, addr, seq, n):
        with self.lock:
            last = self.count - 1
            k = last - ((self.seq0 + last - seq) & 0xFFFF)      # numéro complet du paquet demandé
            # Une demande de 8 octets, à l'adresse d'expéditeur facile à imiter, vaut jusqu'à 1,4 Mo de renvois : réserve
            # d'un tampon entier (longue coupure Wi-Fi), regarnie à RESEND_RATE ; au-delà, rien n'est envoyé
            now = time.monotonic()
            sub.credit = min(RING, sub.credit + (now - sub.credit_t) * RESEND_RATE)
            sub.credit_t = now
            n = min(n, int(sub.credit))
            sub.credit -= n
            for i in range(k, k + n):
                slot = self.ring[i % RING] if i >= 0 else None
                if slot is None or slot[0] != i:
                    sub.missed += 1
                    continue
                pkt = self._packet(slot, sub.codec)
                sub.ctrl.sendto(b"\x80\xd6" + pkt[2:4] + pkt, addr)
                sub.resent += 1


# ---------------------------------------------------------------- RTSP

class RtspError(Exception):
    """Refus ou panne ; code : réponse de l'appareil (0 : pas de réponse), closed : fermé par lui, proprement."""

    def __init__(self, msg, code=0, closed=False):
        super().__init__(msg)
        self.code, self.closed = code, closed


class Rtsp:
    MAX_BODY = 1 << 16

    def __init__(self, ip, port, password="", timeout=6):
        try:
            self.s = socket.create_connection((ip, port), timeout=timeout)
        except OSError as e:
            raise RtspError(f"appareil injoignable ({e.strerror or e})") from None
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        # Appareil débranché : connexion coupée par le noyau au bout de 20 s, même s'il ne répond pas à OPTIONS (skip)
        self.s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for opt, v in (("TCP_KEEPIDLE", 5), ("TCP_KEEPINTVL", 5), ("TCP_KEEPCNT", 3)):
            if hasattr(socket, opt):
                self.s.setsockopt(socket.IPPROTO_TCP, getattr(socket, opt), v)
        self.local, self.remote = self.s.getsockname()[0], ip
        self.sid = secrets.randbits(32)
        self.uri = f"rtsp://{self.local}/{self.sid}"
        self.cseq = 0
        self.buf = b""
        self.timeout = timeout
        self.end = 0.0                                  # la réponse entière doit arriver avant
        self.password = password
        self.digest = None                              # (domaine, valeur) demandés par un appareil à mot de passe
        self.session = ""
        inst = f"{secrets.randbits(64):016X}"
        self.common = {"User-Agent": AGENT, "Client-Instance": inst, "DACP-ID": inst, "Active-Remote": str(secrets.randbits(32))}

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass

    def _auth(self, method, uri):
        realm, nonce = self.digest

        def h(s):
            return hashlib.md5(s.encode(), usedforsecurity=False).hexdigest()
        r = h(f"{h(f'iTunes:{realm}:{self.password}')}:{nonce}:{h(f'{method}:{uri}')}")
        return f'Digest username="iTunes", realm="{realm}", nonce="{nonce}", uri="{uri}", response="{r}"'

    def _exchange(self, method, uri, headers, body):
        self.cseq += 1
        h = {"CSeq": self.cseq, **self.common, **headers}
        if self.session:
            h["Session"] = self.session
        if self.digest:
            h["Authorization"] = self._auth(method, uri)
        if body:
            h["Content-Length"] = len(body)
        self.end = time.monotonic() + 2 * self.timeout
        try:
            self.s.sendall((f"{method} {uri} RTSP/1.0\r\n" + "".join(f"{k}: {v}\r\n" for k, v in h.items()) + "\r\n").encode() + body)
            while b"\r\n\r\n" not in self.buf:
                self._more()
            head, self.buf = self.buf.split(b"\r\n\r\n", 1)
            lines = head.decode("utf-8", "replace").split("\r\n")
            m = re.match(r"^(?:RTSP|HTTP)/1\.[01] (\d{3})", lines[0])
            hd = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in lines[1:])}
            size = hd.get("content-length", "0")
            if not m or not size.isdecimal() or len(size) > 6 or int(size) > self.MAX_BODY:
                raise RtspError("réponse illisible")
            while len(self.buf) < int(size):
                self._more()
            data, self.buf = self.buf[:int(size)], self.buf[int(size):]
        except TimeoutError:
            raise RtspError("l'appareil ne répond plus") from None
        except OSError as e:
            raise RtspError(f"connexion coupée ({e.strerror or e})") from None
        return int(m.group(1)), hd, data

    def _more(self):
        d = self.s.recv(65536)
        if not d:
            raise RtspError("connexion fermée par l'appareil", closed=True)
        self.buf += d
        if time.monotonic() > self.end:                 # réponse au compte-gouttes
            raise TimeoutError
        if len(self.buf) > 2 * self.MAX_BODY:
            raise RtspError("réponse illisible")

    def request(self, method, headers=None, body=b"", uri=None, ok=False):
        """Demande et réponse (en-têtes, corps) ; mot de passe donné si l'appareil le demande ; ok : refus toléré."""
        uri = uri or self.uri
        code, hd, data = self._exchange(method, uri, headers or {}, body)
        if code == 401:
            ask = [re.search(rf'\b{k}="([^"\r\n]*)"', hd.get("www-authenticate", ""), re.I) for k in ("realm", "nonce")]
            new = tuple(m.group(1) for m in ask) if all(ask) else None
            if new and self.password and new != self.digest:        # première demande, ou valeur changée en cours de route
                self.digest = new
                code, hd, data = self._exchange(method, uri, headers or {}, body)
            if code == 401:
                raise RtspError("mot de passe refusé" if self.password else "mot de passe demandé par l'appareil", 401)
        if code >= 400 and not ok:
            raise RtspError({403: "refusé par l'appareil (accès réservé, ou AirPlay 2 obligatoire)",
                             453: "appareil occupé par une autre source"}.get(code, f"{method} refusé (code {code})"), code)
        return code, hd, data

    def parameter(self, text):
        """Refus toléré : un ampli au volume fixe joue quand même."""
        return self.request("SET_PARAMETER", {"Content-Type": "text/parameters"}, (text + "\r\n").encode(), ok=True)[0]

    def check(self):
        """Lève une RtspError si l'appareil a fermé la connexion (closed), ou si elle est coupée."""
        try:
            if not select.select([self.s], [], [], 0)[0] or self.s.recv(1, socket.MSG_PEEK):
                return
        except OSError as e:
            raise RtspError(f"connexion coupée ({e.strerror or e})") from None
        raise RtspError("connexion fermée par l'appareil", closed=True)


def dmap(tag, data):
    return tag + struct.pack(">I", len(data)) + data


def to_db(pct):
    return -144.0 if pct <= 0 else round(-30 + 0.3 * min(pct, 100), 2)


def to_pct(db):
    return 0 if db < -30 else min(100, round((db + 30) / 0.3))


# ---------------------------------------------------------------- Appareils

class Device:
    def __init__(self, did):
        self.id = did
        self.name = self.model = self.ip = ""
        self.port = 0
        self.txt = {}
        self.seen = self.seen_ip = 0.0                  # dernière réponse, et dernière à cette adresse
        self.desired = False                            # AudioPiTx doit jouer sur cet appareil
        self.state = "idle"                             # idle, connecting, playing, retry
        self.error = self.note = ""
        self.password = ""
        self.volume = None
        self.relaunches = 0
        self.since = None
        self.thread = None
        self.gen = 0                                    # essai en cours : un ancien fil s'arrête de lui-même
        self.wake = threading.Event()
        self.skip = set()                               # étapes facultatives qu'il refuse
        self.silent = set()                             # celles restées sans réponse une fois : refus, ou réseau coupé
        self.sent_volume = None
        self.resent = self.missed = 0
        self.credit, self.credit_t = RING, time.monotonic()     # renvois encore permis, et heure de ce compte
        self.reset()

    def reset(self):
        """Envoi en cours (lu par Stream) : adresses, prochain paquet, compteurs."""
        self.next = None
        self.begun = False                          # premier paquet annoncé (Stream.begin)
        self.synced = False
        self.audio = self.control = None
        self.ctrl = None                            # port de contrôle du Pi pour cet appareil
        self.codec = "alac"
        self.latency = None
        self.sent = self.errors = 0
        self.broken = ""

    def optional(self, step, fn):
        """Étape dont on peut se passer : un appareil qui ferme la connexion à cette demande, ou se tait deux fois de
        suite, ne la verra plus aux essais suivants. Un seul silence peut venir d'une coupure du réseau."""
        if step in self.skip:
            return None
        try:
            res = fn()
        except RtspError as e:
            if e.closed or step in self.silent:
                self.skip.add(step)
            elif not e.code:                            # refus clair (mot de passe) : l'étape n'y est pour rien
                self.silent.add(step)
            raise
        self.silent.discard(step)
        return res

    def lost(self, why):
        self.broken = why
        self.wake.set()

    def codes(self, key):
        return {x.strip() for x in self.txt.get(key, "").split(",") if x.strip()}

    def flags(self):
        try:
            return int(self.txt.get("sf") or self.txt.get("flags") or "0", 16)
        except ValueError:
            return 0

    def unsupported(self):
        """Raison pour laquelle cet appareil ne peut pas recevoir le flux, ou ''."""
        if self.model.startswith("AudioAccessory"):
            return "HomePod : AirPlay 2 obligatoire, pas encore pris en charge"
        if self.flags() & 0x208:
            return "appairage par code obligatoire (AirPlay 2), pas encore pris en charge"
        tp = self.codes("tp")
        if tp and "UDP" not in {x.upper() for x in tp}:
            return "transport non pris en charge (TCP seulement)"
        return ""

    def locked(self):
        return self.txt.get("pw", "").lower() in ("true", "1") or bool(self.flags() & 0x80)


class Manager:
    """Appareils AirPlay du réseau : lecture, arrêt, volume, reprise."""

    def __init__(self):
        self.lock = threading.RLock()
        self.d = {}
        self.file = os.path.join(STATE_DIR, "devices.json")
        try:
            with open(self.file, encoding="utf-8") as f:
                self.saved = json.load(f)
        except (OSError, ValueError, RecursionError):
            self.saved = {}
        self.saved = {k: v for k, v in self.saved.items() if isinstance(v, dict)} if isinstance(self.saved, dict) else {}
        try:                                            # service tué net : le dernier état publié dit quand
            died = os.stat(STATUS).st_mtime
            for v in self.saved.values():
                if v.get("desired") is True:
                    v["t"] = max(num(v.get("t")), died)
        except OSError:
            pass
        self.search_evt = threading.Event()
        self.last_search = 0.0
        self.save_t = time.monotonic()

    def still_playing(self):
        """Lecture en cours : heure notée de temps en temps sur la carte SD. L'état publié, dans /run, disparaît avec
        une coupure de courant ; sans cette heure, la lecture ne reprenait pas."""
        with self.lock:
            due = time.monotonic() - self.save_t >= SAVE_S and any(d.desired for d in self.d.values())
        if due:
            self.save()

    def save(self):
        with self.lock:
            self.save_t = time.monotonic()
            for d in self.d.values():
                self.saved[d.id] = {"name": d.name, "volume": d.volume, "password": d.password, "desired": d.desired, "t": time.time()}
            keep = sorted(self.saved.items(), key=lambda kv: -num(kv[1].get("t")))[:50]
            data = json.dumps(dict(keep), ensure_ascii=False)
            try:
                write_atomic(self.file, data, 0o600)        # mots de passe des appareils
            except OSError as e:
                log.warning("Préférences des appareils non enregistrées : %s", e)

    # ------------------------------------------------------------ découverte

    def seen(self, did, name, ip, port, txt):
        with self.lock:
            d = self.d.get(did)
            new = d is None
            if new:
                if len(self.d) >= DEVICES_MAX:
                    return
                d = self.d[did] = Device(did)
                s = self.saved.get(did, {})
                d.volume = max(0, min(100, int(num(s.get("volume"))))) if isinstance(s.get("volume"), (int, float)) else None
                d.password = s["password"] if isinstance(s.get("password"), str) else ""
            now = time.monotonic()
            # appareil à deux adresses (câble et Wi-Fi) : la première sert tant qu'elle répond, sauf s'il ne joue plus
            if ip == d.ip or not d.ip or d.state == "retry" or now - d.seen_ip > 2.5 * SEARCH_S:
                d.ip, d.port, d.seen_ip = ip, port, now
            d.name, d.txt, d.seen = name, txt, now
            d.model = clean(txt.get("am", ""))
            resume = new and s.get("desired") is True and 0 <= time.time() - num(s.get("t")) < RESUME_S
        if new:
            log.info("Appareil AirPlay trouvé : %s (%s, %s)", d.name, d.model or "modèle inconnu", d.ip)
            if resume:
                log.info("Reprise de la lecture sur %s", d.name)
                self.play(did)

    def gone(self, did, ip=None):
        """Appareil parti ; ip : adresse d'où vient l'adieu (il peut en avoir une autre, qui répond toujours)."""
        with self.lock:
            d = self.d.get(did)
            if d and not d.desired and ip in (None, d.ip):
                del self.d[did]
                log.info("Appareil AirPlay parti : %s", d.name)

    def expire(self):
        with self.lock:
            old = [d.id for d in self.d.values() if not d.desired and time.monotonic() - d.seen > 3.5 * SEARCH_S]
        for did in old:
            self.gone(did)

    def search(self):
        self.last_search = time.time()
        self.search_evt.set()

    # ------------------------------------------------------------ commandes : renvoient l'erreur, ou ''

    def play(self, did, password=None):
        with self.lock:
            d = self.d.get(did)
            if not d:
                return "appareil inconnu : relancer la recherche"
            if d.unsupported():
                return d.unsupported()
            if password is not None:
                d.password = password
            if d.locked() and not d.password:
                return "mot de passe demandé par l'appareil"
            if not d.desired and sum(x.desired for x in self.d.values()) >= SEND_MAX:
                return f"{SEND_MAX} appareils au plus à la fois"
            if d.desired and d.state == "playing":
                return ""
            d.desired, d.error, d.note, d.state = True, "", "", "connecting"
            d.relaunches = d.resent = d.missed = 0
            d.gen += 1
            old = d.thread
            d.wake.set()
            d.thread = threading.Thread(target=self._run, args=(d, d.gen, old), daemon=True)
            d.thread.start()
        self.save()
        return ""

    def stop(self, did):
        with self.lock:
            d = self.d.get(did)
            if not d:
                return "appareil inconnu"
            d.desired, d.error, d.note = False, "", ""
            d.wake.set()
            th = d.thread
        self.save()
        if th:
            th.join(4)
        return ""

    def stop_all(self):
        with self.lock:
            ids = [d.id for d in self.d.values() if d.desired]
        ths = [threading.Thread(target=self.stop, args=(i,), daemon=True) for i in ids]
        for t in ths:
            t.start()
        for t in ths:
            t.join(6)

    def set_volume(self, did, vol):
        with self.lock:
            d = self.d.get(did)
            if not d:
                return "appareil inconnu"
            d.volume = vol
            d.wake.set()
        self.save()
        return ""

    # ------------------------------------------------------------ envoi

    def _run(self, d, gen, old):
        """Fil d'un appareil : connexion, envoi, et reprise après une coupure."""
        if old:
            old.join()                                  # fini à coup sûr : chaque échange a une durée limitée
        fails, t0 = 0, time.monotonic()

        def wanted():
            return d.desired and d.gen == gen and not STOP.is_set()
        while wanted():
            played = time.monotonic()
            try:
                self._session(d, wanted)
                break
            except RtspError as e:
                err = e
            except Exception as e:                      # jamais arrêté par un appareil qui répond n'importe quoi
                log.exception("%s : %s", d.name, e)
                err = RtspError(str(e))
            streamed = d.since is not None
            d.since = None
            if not wanted():
                break
            if streamed:                                # le son passait : nouvelle coupure
                fails, t0 = 0, time.monotonic()
            log.info("%s : %s", d.name, err)
            with self.lock:
                if err.closed and streamed:
                    d.desired, d.note = False, "arrêté par l'appareil, ou repris par une autre source"
                elif not err.closed and 400 <= err.code < 500 and err.code != 453 or time.monotonic() - t0 > GIVE_UP_S:
                    d.desired, d.error = False, str(err)
                elif err.closed and fails >= 3:         # ferme dès le début de l'échange : ne parle pas ce protocole
                    d.desired, d.error = False, "connexion refusée par l'appareil (AirPlay 2 obligatoire ?)"
                else:
                    d.state, d.error = "retry", str(err)
            if not d.desired:
                self.save()
                break
            d.wake.clear()
            wait = min(30, 2 * 2 ** min(fails, 4)) if err.code != 453 else 30
            end = time.monotonic() + max(0, wait - (time.monotonic() - played) / 2)
            while wanted() and time.monotonic() < end:
                d.wake.wait(max(0.05, min(1.0, end - time.monotonic())))
                d.wake.clear()
            fails += 1
            d.relaunches += streamed
        with self.lock:
            if d.gen == gen:
                d.state, d.since = "idle", None

    def _session(self, d, wanted):
        """Une connexion, jusqu'à l'arrêt demandé (retour) ou une panne (RtspError)."""
        d.reset()
        d.state = "connecting"
        try:
            r = Rtsp(d.ip, d.port, d.password)
        except RtspError:                               # réseau coupé : les silences d'avant ne prouvent rien
            d.silent.clear()
            raise
        try:
            d.optional("options", lambda: r.request("OPTIONS", uri="*", ok=True))
            if "4" in d.codes("et"):
                d.optional("auth-setup", lambda: r.request("POST", {"Content-Type": "application/octet-stream"}, AUTH_SETUP,
                                                           uri="/auth-setup", ok=True))
            cn = d.codes("cn")
            d.codec = "pcm" if cn and "1" not in cn else "alac"
            fmt = ("a=rtpmap:96 L16/44100/2\r\n" if d.codec == "pcm" else
                   f"a=rtpmap:96 AppleLossless\r\na=fmtp:96 {SPF} 0 16 40 10 14 2 255 0 0 {RATE}\r\n")
            r.request("ANNOUNCE", {"Content-Type": "application/sdp"}, (
                f"v=0\r\no=iTunes {r.sid} 0 IN IP4 {r.local}\r\ns=iTunes\r\nc=IN IP4 {r.remote}\r\nt=0 0\r\n"
                f"m=audio 0 RTP/AVP 96\r\n{fmt}").encode())
            try:
                d.ctrl, timing = STREAM.open_ports(r.local)
            except OSError as e:
                raise RtspError(f"port UDP impossible à ouvrir ({e.strerror or e})") from None
            _, hd, _ = r.request("SETUP", {"Transport": "RTP/AVP/UDP;unicast;interleaved=0-1;mode=record;"
                                           f"control_port={d.ctrl.getsockname()[1]};timing_port={timing.getsockname()[1]}"})
            opt = dict(x.strip().split("=", 1) for x in hd.get("transport", "").split(";") if "=" in x)
            try:
                audio, control = int(opt["server_port"]), int(opt.get("control_port") or 0)
            except (KeyError, ValueError):
                raise RtspError("réponse illisible") from None
            if not (0 < audio < 65536 and 0 <= control < 65536):
                raise RtspError("réponse illisible")
            r.session = hd.get("session", "").split(";")[0].strip() or "1"
            d.audio, d.control = (d.ip, audio), (d.ip, control or audio)
            STREAM.hold(d)
            k, seq, ts = STREAM.begin(d)
            info = {"RTP-Info": f"seq={seq};rtptime={ts}"}
            _, hd, _ = r.request("RECORD", {"Range": "npt=0-", **info})
            if hd.get("audio-latency", "").isdecimal() and len(hd["audio-latency"]) < 8:
                d.latency = int(hd["audio-latency"])
            self._first_volume(d, r)
            if "0" in d.codes("md"):                    # afficheur : nom de la source
                body = dmap(b"minm", "Entrée ligne".encode()) + dmap(b"asar", CFG["name"].encode())
                d.optional("titre", lambda: r.request("SET_PARAMETER", {"Content-Type": "application/x-dmap-tagged", **info},
                                                      dmap(b"mlit", body), ok=True))
            STREAM.attach(d, k)
            with self.lock:
                d.state, d.error, d.note, d.since = "playing", "", "", time.time()
            log.info("Envoi vers %s (%s:%d, %s)", d.name, d.ip, d.port, d.codec.upper())
            self._watch(d, r, wanted)
        finally:
            STREAM.drop(d)
            d.next = None
            try:
                if r.session:
                    r.check()
                    r.s.settimeout(2)
                    r.request("TEARDOWN", ok=True)
            except (RtspError, OSError):
                pass
            r.close()

    def _first_volume(self, d, r):
        """Volume : celui de la page s'il a été réglé, sinon celui de l'appareil ; inconnu : 30 %, pour ne pas surprendre."""
        if d.volume is None:
            got = d.optional("volume", lambda: r.request("GET_PARAMETER", {"Content-Type": "text/parameters"}, b"volume\r\n", ok=True))
            m = re.search(rb"volume:\s*(-?\d{1,3}(?:\.\d+)?)", got[2] if got else b"")
            d.volume = to_pct(float(m.group(1))) if m else 30
        if r.parameter(f"volume: {to_db(d.volume):.6f}") >= 400:
            log.info("%s : volume non réglable d'ici", d.name)
        d.sent_volume = d.volume

    def _watch(self, d, r, wanted):
        """Envoi en cours : volume demandé par la page, signe de vie, coupures."""
        alive = time.monotonic()
        while True:
            d.wake.wait(0.5)
            d.wake.clear()
            if not wanted():
                return
            if d.broken:
                raise RtspError(d.broken)
            r.check()
            if d.volume != d.sent_volume:
                v = d.volume
                r.parameter(f"volume: {to_db(v):.6f}")
                d.sent_volume = v
                alive = time.monotonic()
            elif time.monotonic() - alive >= KEEPALIVE_S:
                if "options" not in d.skip:
                    r.request("OPTIONS", uri="*", ok=True)
                alive = time.monotonic()

    def status(self):
        with self.lock:
            return [{"id": d.id, "name": d.name, "model": d.model, "ip": d.ip, "desired": d.desired, "state": d.state,
                     "volume": d.volume, "locked": d.locked(), "password": bool(d.password), "error": d.error, "note": d.note,
                     "unsupported": d.unsupported(), "since": d.since, "codec": d.codec if d.since else None,
                     "sent": d.sent, "resent": d.resent, "missed": d.missed, "relaunches": d.relaunches}
                    for d in sorted(self.d.values(), key=lambda x: (x.name.lower(), x.id))]


def num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e12 else 0


# ---------------------------------------------------------------- Recherche des appareils (mDNS)

def dns_name(data, pos):
    """Nom DNS (compression comprise) à la position pos : (étiquettes, position suivante)."""
    labels, after, hops = [], None, 0
    while True:
        n = data[pos]
        if n & 0xC0 == 0xC0:
            after = after or pos + 2
            pos = (n & 0x3F) << 8 | data[pos + 1]
            hops += 1
            if hops > 20:
                raise ValueError("boucle")
        elif n == 0:
            return labels, after or pos + 1
        elif n > 63 or len(labels) > 40 or pos + 1 + n > len(data):
            raise ValueError("nom")
        else:
            labels.append(data[pos + 1:pos + 1 + n].decode("utf-8", "replace"))
            pos += 1 + n


def dns_records(data):
    """Réponses d'un message DNS : (nom, type, durée, position des données, longueur) ; [] si ce n'est pas une réponse."""
    _, flags, qd, *counts = struct.unpack_from(">HHHHHH", data)
    if not flags & 0x8000:
        return []
    pos, out = 12, []
    for _ in range(min(qd, 32)):
        pos = dns_name(data, pos)[1] + 4
    for _ in range(min(sum(counts), 256)):
        name, pos = dns_name(data, pos)
        rtype, _, ttl, size = struct.unpack_from(">HHIH", data, pos)
        pos += 10
        if pos + size > len(data):
            raise ValueError("enregistrement")
        out.append((name, rtype, ttl, pos, size))
        pos += size
    return out


def parse_answer(data):
    """Services _raop._tcp d'un message mDNS : {nom complet: {"port", "txt", "ttl"}} (port et txt s'ils y sont)."""
    found = {}
    try:
        for name, rtype, ttl, pos, size in dns_records(data):
            if rtype == 12 and ".".join(name).lower() == SERVICE:           # PTR
                name = dns_name(data, pos)[0]
            if ".".join(name[-3:]).lower() != SERVICE or len(name) != 4:
                continue
            e = found.setdefault(name[0], {"ttl": ttl})
            if rtype == 12:
                e["ttl"] = ttl
            elif rtype == 33:
                e["port"] = struct.unpack_from(">H", data, pos + 4)[0]
            elif rtype == 16:
                txt, p = {}, pos
                while p < pos + size:
                    n = data[p]
                    k, _, v = data[p + 1:min(p + 1 + n, pos + size)].decode("utf-8", "replace").partition("=")
                    if k:
                        txt.setdefault(k.lower(), v)
                    p += 1 + n
                e["txt"] = txt
    except (IndexError, ValueError, struct.error):
        return {}
    return found


def query(name, rtype):
    labels = [name] if isinstance(name, str) else name
    return (struct.pack(">HHHHHH", 0, 0, 1, 0, 0, 0) + b"".join(bytes([len(x)]) + x for x in (s.encode()[:63] for s in labels))
            + b"\0" + struct.pack(">HH", rtype, 1))


def clean(s):
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", " ", s).strip()[:64]


def interfaces():
    """(numéro d'interface, adresse IPv4) du Pi, hors boucle locale : une recherche part de chacune (Ethernet et Wi-Fi à la
    fois). Le numéro change quand l'interface est recréée (clé Wi-Fi rebranchée), même si l'adresse revient."""
    out = []
    if fcntl:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            for num_if, name in socket.if_nameindex():
                try:
                    ip = socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", name.encode()[:15]))[20:24])
                except OSError:
                    continue
                if not ip.startswith("127."):
                    out.append((num_if, ip))
        return out
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(MDNS)
            return [(0, s.getsockname()[0])]
        except OSError:
            return []


class Browser:
    """Recherche mDNS. Les demandes partent d'un port quelconque : chaque appareil répond directement au Pi, sans
    prendre la place d'avahi. L'adresse d'un appareil est celle d'où vient sa réponse, jamais une adresse annoncée."""

    def __init__(self):
        self.socks = {}                                 # (interface, adresse du Pi) -> prise des demandes
        self.group = None                               # prise du groupe : annonces et départs spontanés
        self.joined = set()
        self.partial = collections.OrderedDict()        # réponses incomplètes : (nom, adresse) -> infos
        self.error = ""

    def refresh(self):
        ifs = interfaces()
        for key in [x for x in self.socks if x not in ifs]:    # partie, ou recréée : l'ancienne prise n'y envoie plus rien
            self.socks.pop(key).close()
        for key in ifs:
            if key not in self.socks:
                ip, s = key[1], socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
                    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
                    s.bind((ip, 0))
                    s.setblocking(False)
                    self.socks[key] = s
                except OSError as e:
                    log.debug("Recherche impossible depuis %s : %s", ip, e)
                    s.close()
        if self.group is None and fcntl:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(MDNS)                            # ce que le groupe reçoit, pas les réponses destinées à avahi
                s.setblocking(False)
                self.group, self.joined = s, set()
            except OSError as e:
                log.debug("Annonces mDNS non suivies : %s", e)
                s.close()
        if self.group:
            for key in ifs:
                if key not in self.joined:
                    try:
                        self.group.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(MDNS[0]) + socket.inet_aton(key[1]))
                    except OSError:
                        pass                            # déjà abonné (adresse revenue)
            self.joined = set(ifs)

    def ask(self, name=None, rtype=12):
        for (_, ip), s in self.socks.items():
            try:
                s.sendto(query(name or SERVICE.split("."), rtype), MDNS)
            except OSError as e:
                log.debug("Recherche depuis %s : %s", ip, e)

    def handle(self, data, ip):
        for inst, e in parse_answer(data).items():
            did, _, name = inst.partition("@")
            did = re.sub(r"[^0-9A-Za-z:._-]", "", did)[:64] or hashlib.sha256(inst.encode()).hexdigest()[:12]
            if e["ttl"] == 0:
                self.partial.pop((inst, ip), None)
                MANAGER.gone(did, ip)
                continue
            cur = self.partial.pop((inst, ip), {})
            asked = cur.get("asked", 0)
            cur.update(e)
            if cur.get("port") and "txt" in cur:
                MANAGER.seen(did, clean(name or inst) or did, ip, cur["port"], cur["txt"])
            elif asked < 3:                             # port ou description absents de la réponse : demandés
                cur["asked"] = asked + 1
                self.partial[(inst, ip)] = cur
                while len(self.partial) > DEVICES_MAX:
                    self.partial.popitem(last=False)
                self.ask([inst, *SERVICE.split(".")], 33 if not cur.get("port") else 16)

    def loop(self):
        due = [0.0, 1.0, 3.0]                           # au départ, trois demandes rapprochées
        t0, nxt = time.monotonic(), 0.0
        while not STOP.is_set():
            now = time.monotonic()
            if MANAGER.search_evt.is_set():
                MANAGER.search_evt.clear()
                due, t0 = [0.0, 1.0, 3.0], now
            if (due and now - t0 >= due[0]) or now >= nxt:
                if due:
                    due.pop(0)
                nxt = now + SEARCH_S
                self.refresh()
                self.ask()
                MANAGER.expire()
            rl = [*self.socks.values(), *([self.group] if self.group else [])]
            if not rl:
                STOP.wait(0.5)
                continue
            for s in select.select(rl, [], [], 0.5)[0]:
                try:
                    data, addr = s.recvfrom(9000)
                except OSError:
                    continue
                self.handle(data, addr[0])

    def run(self):
        while not STOP.is_set():
            try:
                self.loop()
            except Exception as e:
                log.exception("Recherche des appareils : %s", e)
                STOP.wait(5)


# ---------------------------------------------------------------- Commandes de la page web

class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"
    MAX_CONN = 16

    def __init__(self, *a, **k):
        self.slots = threading.BoundedSemaphore(self.MAX_CONN)
        super().__init__(*a, **k)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except RuntimeError:                            # plus de fil possible
            self.slots.release()
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30                                        # connexion muette fermée

    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        self.wfile.write(data)

    def do_GET(self):
        self.reply(404, {"error": "introuvable"})

    def do_POST(self):
        n = self.headers.get("Content-Length", "0")
        if self.path != "/local/cmd" or not n.isdecimal() or len(n) > 5 or int(n) > 4096:
            return self.reply(404 if self.path != "/local/cmd" else 413, {"error": "demande refusée"})
        try:
            c = json.loads(self.rfile.read(int(n)) or b"{}")
            if not isinstance(c, dict):
                raise ValueError
        except (ValueError, RecursionError):
            return self.reply(400, {"error": "JSON invalide"})
        a, did = c.get("action"), str(c.get("id", ""))
        if a == "search":
            err = MANAGER.search() or ""
        elif a == "play":
            pw = c.get("password")
            if pw is not None and (not isinstance(pw, str) or len(pw) > 64 or re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", pw)):
                return self.reply(400, {"error": "mot de passe invalide"})
            err = MANAGER.play(did, pw)
        elif a == "stop":
            err = MANAGER.stop(did)
        elif a == "stopall":
            err = MANAGER.stop_all() or ""
        elif a == "volume":
            v = c.get("volume")
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 100:
                return self.reply(400, {"error": "volume invalide"})
            err = MANAGER.set_volume(did, v)
        else:
            return self.reply(400, {"error": "action inconnue"})
        write_status()
        self.reply(409 if err else 200, {"error": err} if err else {"ok": True})


# ---------------------------------------------------------------- État et démarrage

STREAM = None
MANAGER = None
SOXR = False
STATUS_LOCK = threading.Lock()


def write_status():
    devices = MANAGER.status()
    st = {"t": time.time(), "version": VERSION, "name": CFG["name"], "delay": CFG["delay"], "ffmpeg": bool(FFMPEG), "soxr": SOXR,
          "native": STREAM.native, "live": STREAM.live, "error": STREAM.error, "lost": STREAM.lost, "gaps": STREAM.gaps,
          "playing": sum(d["state"] == "playing" for d in devices), "devices": devices, "last_search": MANAGER.last_search}
    with STATUS_LOCK:
        try:
            write_atomic(STATUS, json.dumps(st, ensure_ascii=False))
        except OSError:
            pass


def status_loop():
    while True:
        with STREAM.lock:                               # flux ou appareils bloqués = service figé, relancé par systemd
            pass
        write_status()
        MANAGER.still_playing()
        if time.monotonic() - STREAM.beat < STUCK_S:
            watchdog.ping()
        if STOP.wait(1.0):
            return


def on_stop(*_):
    """Signal d'arrêt. STOP est posé par un autre fil : le signal peut couper STOP.wait(), qui tient le verrou que set()
    demande ; le service restait alors bloqué, et systemd le tuait 90 s plus tard."""
    _thread.start_new_thread(STOP.set, ())


def main():
    global CFG, STREAM, MANAGER, SOXR
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    CFG = load_conf()
    SOXR = bool(FFMPEG) and _has_soxr()
    for p in (STATE_DIR, RUN_DIR):
        os.makedirs(p, exist_ok=True)
    STREAM = Stream()
    MANAGER = Manager()
    srv = Server(("127.0.0.1", CFG["port"]), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=Browser().run, daemon=True).start()
    threading.Thread(target=status_loop, daemon=True).start()
    log.info("Flux AirPlay %s : « %s », retard %d ms, ffmpeg %s", VERSION, CFG["name"], CFG["delay"],
             "présent" if FFMPEG else "absent (source à 44,1 kHz seulement)")
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, on_stop)
    while not STOP.wait(10.0):
        pass
    log.info("Arrêt du flux AirPlay")
    MANAGER.save()                                      # lectures en cours : reprises au prochain démarrage
    end = time.monotonic() + 4
    for d in list(MANAGER.d.values()):                  # adieu à chaque appareil : il se libère tout de suite
        d.wake.set()
        if d.thread:
            d.thread.join(max(0, end - time.monotonic()))
    srv.shutdown()
    try:
        os.unlink(STATUS)
    except OSError:
        pass


if __name__ == "__main__":
    main()
