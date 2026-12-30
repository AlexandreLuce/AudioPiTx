#!/usr/bin/env python3
"""Flux Snapcast d'AudioPiTx : lecture synchronisée de l'entrée ligne dans plusieurs pièces.

Deux façons de faire, au choix (SNAPCAST_MODE) :
- « local », serveur intégré : le service lance lui-même snapserver (paquet Debian), avec une configuration
  écrite d'après le format de la source ; les lecteurs Snapcast de la maison (snapclient, Snapdroid, Snapweb)
  se relient au Pi. Le son lui arrive par un tube privé (dossier du service, que les autres utilisateurs ne
  peuvent pas ouvrir). Le flux commun n'est lu que tant qu'un lecteur est connecté.
- « remote », serveur existant : le Pi se connecte à une source TCP (« tcp://…?mode=server ») d'un serveur
  Snapcast déjà en place et lui envoie le son sans arrêt ; la page web indique la ligne à ajouter à sa
  configuration.

Dans les deux cas :
- le son vient du flux audio commun du moteur (/run/audiopitx/audio, déjà égalisé, lu à son rythme comme le
  font VBAN, Sendspin et DLNA) et part en PCM 24 bits stéréo à la fréquence de la source ; Snapcast attend
  chaque échantillon 24 bits sur 4 octets (signe étendu) : conversion sans perte ;
- l'horloge de la carte ADC n'est pas exactement celle du Pi : Snapcast lit sa source au rythme de l'horloge
  du système, une source plus rapide finirait par déborder, une plus lente par manquer. La dérive est mesurée
  sur l'heure de capture de chaque bloc (donnée par le moteur, sans la gigue du réveil de ce service) et
  compensée en gagnant ou en perdant de loin en loin une trame
  (la lecture glisse d'une trame en 2,5 ms, voir slide_frame) : quelques fois par seconde au plus, inaudible ;
- l'état est publié dans /run/audiopitx-snapcast/status.json (lu par la page web), avec les lecteurs du
  flux que donne l'API de contrôle de snapserver (JSON-RPC sur TCP, port 1705).

Bibliothèque standard uniquement.
"""
import _thread
import array
import collections
import fcntl
import json
import logging
import os
import re
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import termios
import threading
import time

import audiopitx_watchdog as watchdog

VERSION = "1.2.1"
CONF = os.environ.get("AUDIOPITX_SNAPCAST_CONF", "/etc/default/audiopitx-snapcast")
EMITTER_CONF = os.environ.get("AUDIOPITX_CONF", "/etc/default/audiopitx-emitter")
RUN_DIR = os.environ.get("RUNTIME_DIRECTORY", "/run/audiopitx-snapcast").split(":")[0]
STATE_DIR = os.environ.get("STATE_DIRECTORY", "/var/lib/audiopitx-snapcast").split(":")[0]
SHM = os.environ.get("AUDIOPITX_SHM", "/dev/shm")
LEVEL = os.path.join(SHM, "audiopitx-level")             # niveaux et format publiés par le moteur audio
BUS_PATH = os.environ.get("AUDIOPITX_BUS", "/run/audiopitx/audio")   # flux audio commun du moteur
STATUS = os.path.join(RUN_DIR, "status.json")            # état, lu par la page web
FIFO = os.path.join(RUN_DIR, "audio")                    # serveur intégré : tube lu par snapserver
SERVER_CONF = os.path.join(RUN_DIR, "snapserver.conf")
SNAPSERVER = shutil.which("snapserver") or "/usr/bin/snapserver"
# Snapweb (interface web de Snapcast) : le paquet Debian n'en livre qu'une page d'attente ; la vraie se met dans
# /opt/audiopitx-snapcast/snapweb (à l'abri des mises à jour du paquet) ou à la place de la page d'attente.
SNAPWEB_DIRS = ("/opt/audiopitx-snapcast/snapweb", "/usr/share/snapserver/snapweb")
CHRT = shutil.which("chrt") or "/usr/bin/chrt"
# Serveur intégré : snapserver lit sa source au rythme de l'horloge et recale le temps de son flux dès qu'un tour
# (lecture, codage FLAC, envoi) dépasse la durée d'un bloc ; sur un Pi 2 chargé, un tour attend parfois son tour de
# processeur. En temps réel (au-dessous du moteur audio, FIFO 20), plus aucun recalage. Droit donné par le service
# (LimitRTPRIO=10).
RT_PRIO = 10

CODECS = ("flac", "pcm", "opus")
BLOCK_S = 0.02                  # paquets regroupés en blocs de 20 ms (le « chunk » de snapserver)
GAP_S = 0.5                     # sans son pendant ce temps : fin de la séance (moteur arrêté ou lecture finie)
PIPE_SIZE = 1 << 18             # tube du serveur intégré : 256 Kio (≈ 0,33 s à 96 kHz, 24 bits)
PENDING_MAX_S = 0.25            # sortie bloquée plus longtemps : blocs abandonnés
# Réserve au début de chaque flux : snapserver lit sa source au rythme de l'horloge du Pi et, au moindre bloc
# en retard, recale le temps de son flux (à-coup chez les lecteurs). Quelques blocs d'avance l'évitent.
PREFILL_LOCAL_S = 0.08
PREFILL_REMOTE_S = 0.2          # réseau entre le Pi et le serveur : marge plus grande
LINGER_S = 15                   # serveur intégré : copie gardée encore 15 s après le départ du dernier lecteur
FROZEN_S = 30                   # serveur intégré : sans réponse, ou son tube plein, pendant ce temps : figé, relancé
WARMUP_S = 10                   # dérive : mesure de référence après 10 s de flux
DEADBAND_S = 0.0005             # écart toléré avant correction (0,5 ms)
JUMP_S = 0.005                  # écart soudain de plus de 5 ms (débordement du moteur…) : accepté tel quel

log = logging.getLogger("audiopitx-snapcast")
STOP = threading.Event()


def read_kv(path):
    kv = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"^\s*([A-Z][A-Z0-9_]*)=(.*)$", line)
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


def source_format():
    """Format envoyé : fréquence du moteur en marche (sinon de sa configuration), 24 bits stéréo (flux commun ;
    la résolution et les canaux de VBAN ne concernent que VBAN)."""
    lv = read_level()
    if lv and lv.get("rate"):
        return int(lv["rate"]), 24, 2
    try:
        return int(read_kv(EMITTER_CONF).get("VBAN_RATE", 48000)), 24, 2
    except ValueError:
        return 48000, 24, 2


def sampleformat(fmt):
    return "%d:%d:%d" % fmt


def load_conf():
    c = read_kv(CONF)

    def num(key, default, lo, hi):
        try:
            v = int(c.get(key, default))
        except ValueError:
            return default
        return v if lo <= v <= hi else default

    name = c.get("SNAPCAST_NAME", "")
    return {
        "mode": "remote" if c.get("SNAPCAST_MODE") == "remote" else "local",
        "name": name if re.match(r"^[A-Za-z0-9_.\-]{1,32}$", name) else "AudioPiTx",
        "codec": c.get("SNAPCAST_CODEC") if c.get("SNAPCAST_CODEC") in CODECS else "flac",
        "buffer": num("SNAPCAST_BUFFER", 1000, 100, 5000),
        "control": c.get("SNAPCAST_CONTROL", "1") != "0",
        "host": c.get("SNAPCAST_HOST", "").strip(),
        "port": num("SNAPCAST_PORT", 4953, 1, 65535),
        "stream_port": num("SNAPCAST_STREAM_PORT", 1704, 1, 65535),
        "rpc_port": num("SNAPCAST_RPC_PORT", 1705, 0, 65535),
        "http_port": num("SNAPCAST_HTTP_PORT", 1780, 1, 65535),
    }


# ---------------------------------------------------------------- Conversion et horloge

SLIDE = 240                                     # trames du glissement (2,5 ms à 96 kHz)


def slide_frame(block, ch, k):
    """Bloc (24 bits sur 4 octets) raccourci (k > 0) ou allongé (k < 0) d'une trame, sans marche dans la forme d'onde.

    Au milieu du bloc, la lecture glisse peu à peu d'une trame, sur SLIDE trames : une vitesse à peine différente pendant
    2,5 ms, au lieu d'une trame retirée ou doublée d'un coup, qui faisait un petit clic sur les sons purs et les aigus.
    Interpolation de Lagrange sur 6 trames. Tout le reste du bloc garde ses échantillons, au bit près."""
    s = array.array("i")
    s.frombytes(block)
    if sys.byteorder != "little":
        s.byteswap()
    n = len(s) // ch
    w = min(SLIDE, n - 8)
    if w < 16:                                  # bloc trop court pour glisser : trame retirée ou doublée
        return block[:-4 * ch] if k > 0 else block + block[-4 * ch:]
    k = 1 if k > 0 else -1
    a = (n - w) // 2                            # première trame du glissement
    m = w - k                                   # trames écrites pour w trames lues
    out = array.array("i", bytes(4 * m * ch))
    for i in range(m):
        x = (i + 1) / (m + 1)
        p = a + i + k * x * x * (3 - 2 * x)     # position lue : a + i, puis a + i + k ; vitesse continue
        j = int(p)
        t = p - j
        t1, t2, t3, t4, t5 = t + 2, t + 1, t - 1, t - 2, t - 3
        c = (-t2 * t * t3 * t4 * t5 / 120, t1 * t * t3 * t4 * t5 / 24, -t1 * t2 * t3 * t4 * t5 / 12,
             t1 * t2 * t * t4 * t5 / 12, -t1 * t2 * t * t3 * t5 / 24, t1 * t2 * t * t3 * t4 / 120)
        for q in range(ch):
            o = (j - 2) * ch + q
            v = round(c[0] * s[o] + c[1] * s[o + ch] + c[2] * s[o + 2 * ch] + c[3] * s[o + 3 * ch]
                      + c[4] * s[o + 4 * ch] + c[5] * s[o + 5 * ch])
            out[i * ch + q] = max(-8388608, min(8388607, v))
    if sys.byteorder != "little":
        out.byteswap()
    fs = 4 * ch
    return block[:a * fs] + out.tobytes() + block[(a + w) * fs:]


class Clock:
    """Dérive de l'horloge de la carte ADC par rapport à celle du Pi (CLOCK_MONOTONIC, celle de snapserver).

    À chaque paquet : avance = trames reçues / fréquence - temps écoulé. Un paquet ne peut qu'arriver en retard
    (attente du processus, réseau local chargé), jamais en avance : le maximum de l'avance sur quelques secondes
    suit donc l'horloge de la carte sans la gigue. Ce maximum dérive lentement (quelques dizaines de ppm) : on
    retire une trame quand la carte est en avance, on en double une quand elle est en retard, pour que le flux
    envoyé suive exactement l'horloge du Pi."""

    def __init__(self, rate):
        self.rate = rate
        self.t0 = None
        self.frames = 0
        self.win = collections.deque()          # (seconde, avance maximale dans cette seconde)
        self.e0 = None                          # avance de référence (fin du préchauffage)
        self.t_ref = None
        self.corr = 0                           # trames retirées (positif) ou doublées (négatif) depuis le début
        self.jumps = 0
        self.ppm = None

    def packet(self, ns, now):
        if self.t0 is None:
            self.t0 = now
        self.frames += ns
        off = self.frames / self.rate - (now - self.t0)
        sec = int(now - self.t0)
        if self.win and self.win[-1][0] == sec:
            if off > self.win[-1][1]:
                self.win[-1] = (sec, off)
        else:
            self.win.append((sec, off))
            while self.win[0][0] < sec - 6:
                self.win.popleft()

    def wanted(self, now):
        """Trames à corriger maintenant : > 0 à retirer, < 0 à doubler, 0 rien."""
        if self.t0 is None or now - self.t0 < WARMUP_S or not self.win:
            return 0
        e = max(o for _, o in self.win)
        if self.e0 is None:
            self.e0, self.t_ref = e, now
            return 0
        err = (e - self.e0) - self.corr / self.rate        # avance qui reste à rattraper, s
        if abs(err) > JUMP_S:                              # trames perdues par le moteur : nouvelle référence
            self.e0 += err
            self.jumps += 1
            return 0
        if now - self.t_ref >= 60:
            self.ppm = (e - self.e0) / (now - self.t_ref) * 1e6
        if abs(err) <= DEADBAND_S:
            return 0
        return 1 if err > 0 else -1


# ---------------------------------------------------------------- Sorties

class Sink:
    """Sortie non bloquante (tube local ou connexion TCP) : un bloc est écrit en entier ou pas du tout ; le
    reste d'une écriture partielle part en premier la fois suivante (alignement des trames conservé)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.fd = None                          # tube
        self.sock = None                        # TCP
        self.pending = b""
        self.since = None
        self.error = ""
        self.gen = 0                            # numéro de l'ouverture en cours

    @property
    def open(self):
        return self.fd is not None or self.sock is not None

    def _send(self, data):
        if self.fd is not None:
            return os.write(self.fd, data)
        return self.sock.send(data)

    def write(self, data, max_pending):
        """Renvoie le nombre d'octets abandonnés (sortie pleine), ou -1 si la sortie s'est fermée."""
        with self.lock:
            if not self.open:
                return len(data)
            try:
                if self.pending:
                    n = self._send(self.pending)
                    self.pending = self.pending[n:]
                    if self.pending:
                        return len(data)
                n = self._send(data)
                if n < len(data):
                    self.pending = bytes(data[n:])
                    if len(self.pending) > max_pending:      # ne devrait pas arriver : sortie quasi bloquée
                        self.pending = b""
                return 0
            except (BlockingIOError, InterruptedError):
                return len(data)
            except OSError as e:
                self._close(f"{e.strerror or e}")
                return -1

    def _close(self, why=""):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
        self.pending = b""
        self.since = None
        if why:
            self.error = why

    def close(self, why=""):
        with self.lock:
            self._close(why)

    def open_fifo(self, path):
        """Ouvre le tube avant de lancer snapserver, en lecture et écriture (Linux : sans attendre de lecteur), et
        le garde ouvert tant que snapserver tourne, même sans son : snapserver, qui rouvre son tube toutes les
        100 ms tant qu'il n'y trouve pas d'écrivain, ne voit ainsi jamais de fin de fichier."""
        try:
            fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except OSError as e:
            self.error = f"tube : {e.strerror}"
            return False
        try:
            fcntl.fcntl(fd, getattr(fcntl, "F_SETPIPE_SZ", 1031), PIPE_SIZE)
        except OSError:
            pass
        with self.lock:
            self._close()
            self.fd, self.since, self.error = fd, time.time(), ""
            self.gen += 1
        return True

    def connect(self, host, port):
        try:
            s = socket.create_connection((host, port), timeout=3)
        except OSError as e:
            self.error = f"{host}:{port} : {e.strerror or e}"
            return False
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, "TCP_USER_TIMEOUT"):           # serveur disparu sans fermer : erreur au bout de 10 s
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT, 10_000)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 18)
        s.setblocking(False)
        with self.lock:
            self._close()
            self.sock, self.since, self.error = s, time.time(), ""
            self.gen += 1
        return True

    def queued(self):
        """Octets écrits pas encore lus par snapserver (tube) ou pas encore acquittés par le serveur (TCP)."""
        with self.lock:
            fd = self.fd if self.fd is not None else self.sock.fileno() if self.sock is not None else None
            if fd is None:
                return None
            try:
                req = termios.FIONREAD if self.fd is not None else termios.TIOCOUTQ
                n = struct.unpack("i", fcntl.ioctl(fd, req, b"\0\0\0\0"))[0]
            except OSError:
                return None
            return n + len(self.pending)

    def peer_closed(self):
        """TCP : snapserver n'envoie jamais rien sur la connexion d'une source ; lisible = fermée."""
        with self.lock:
            s = self.sock
            if s is None:
                return False
            try:
                r, _, _ = select.select([s], [], [], 0)
                if not r:
                    return False
                if s.recv(4096):
                    return False
            except BlockingIOError:
                return False
            except OSError:
                pass
            self._close("connexion fermée par le serveur")
            return True


# ---------------------------------------------------------------- Contrôle de snapserver (JSON-RPC)

class Rpc:
    """Connexion durable à l'API de contrôle (JSON-RPC sur TCP, une ligne par message) : une seule connexion,
    pas une par relevé (snapserver note chaque nouvelle connexion dans son journal). Les notifications
    reçues entre deux demandes sont ignorées."""

    def __init__(self):
        self.sock = None
        self.addr = None
        self.buf = b""
        self.n = 0

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock, self.buf = None, b""

    def call(self, host, port, method, params=None, timeout=2.0):
        if self.sock is None or self.addr != (host, port):
            self.close()
            self.sock = socket.create_connection((host, port), timeout=timeout)
            self.addr = (host, port)
        self.n += 1
        req = {"id": self.n, "jsonrpc": "2.0", "method": method}
        if params is not None:
            req["params"] = params
        try:
            self.sock.settimeout(timeout)
            self.sock.sendall(json.dumps(req).encode() + b"\r\n")
            end = time.monotonic() + timeout
            while True:
                while b"\n" in self.buf:
                    line, self.buf = self.buf.split(b"\n", 1)
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(msg, dict) and msg.get("id") == self.n:
                        if "error" in msg:
                            raise RuntimeError(str(msg["error"].get("message", msg["error"])))
                        return msg.get("result")
                if time.monotonic() > end:
                    raise TimeoutError("pas de réponse")
                data = self.sock.recv(65536)
                if not data:
                    raise ConnectionError("connexion fermée")
                self.buf += data
                if len(self.buf) > 4 << 20:
                    raise ConnectionError("réponse trop longue")
        except (OSError, RuntimeError):
            self.close()
            raise


def snapweb_dir():
    """Dossier de Snapweb s'il est installé (pas la page d'attente du paquet Debian), sinon None."""
    for d in SNAPWEB_DIRS:
        try:
            with open(os.path.join(d, "index.html"), "rb") as f:
                if b"Snapweb Placeholder" not in f.read(4096):
                    return d
        except OSError:
            pass
    return None


def can_realtime():
    """Le service a-t-il le droit de lancer snapserver en temps réel (SCHED_RR, priorité RT_PRIO) ?"""
    try:
        return subprocess.run([CHRT, "-r", str(RT_PRIO), "true"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def clients_of(status, stream):
    """Lecteurs du flux « stream » d'après Server.GetStatus (groupes reliés à ce flux)."""
    out = []
    for g in status.get("groups") or []:
        if g.get("stream_id") != stream:
            continue
        for c in g.get("clients") or []:
            cfg, host, vol = c.get("config") or {}, c.get("host") or {}, (c.get("config") or {}).get("volume") or {}
            seen = c.get("lastSeen") or {}
            out.append({
                "id": c.get("id"), "name": cfg.get("name") or host.get("name") or c.get("id"),
                "host": host.get("name"), "ip": (host.get("ip") or "").replace("::ffff:", ""),
                "connected": bool(c.get("connected")), "volume": vol.get("percent"), "muted": bool(vol.get("muted")),
                "latency": cfg.get("latency"), "group": g.get("id"), "group_muted": bool(g.get("muted")),
                "last_seen": seen.get("sec"), "version": (c.get("snapclient") or {}).get("version"),
                "os": host.get("os"),
            })
    out.sort(key=lambda c: (not c["connected"], (c["name"] or "").lower()))
    return out


# ---------------------------------------------------------------- Passerelle

class Gateway:
    def __init__(self, cfg):
        self.cfg = cfg
        self.local = cfg["mode"] == "local"
        self.sink = Sink()
        self.rpc = Rpc()
        self.feeding = False                    # flux commun lu (un lecteur écoute, ou serveur existant)
        self.linger_until = 0.0
        self.server = None                      # processus snapserver (serveur intégré)
        self.server_fmt = None
        self.server_since = None
        self.server_restarts = 0
        self.server_web = None                  # dossier de Snapweb servi par snapserver
        self.rt = None                          # snapserver en temps réel (vérifié au premier lancement)
        self.server_error = ""
        self.answer_t = 0.0                     # dernière réponse de snapserver, ou son lancement (monotonic)
        self.full_t = 0.0                       # sortie pleine sans interruption depuis cette heure, 0 = elle se vide
        self.next_start = 0.0
        self.backoff = 2.0
        self.rpc_state = {"ok": False, "error": "", "version": None, "clients": [], "stream": None,
                          "expected": None, "t": 0.0}
        self.rpc_logged = False
        self.connect_logged = False
        self.next_connect = 0.0
        self.mismatch = None
        self.stats = {"bytes": 0, "blocks": 0, "overflows": 0, "lost": 0, "dropped_frames": 0, "inserted_frames": 0,
                      "sessions": 0, "jumps": 0, "wrong_format": 0}
        self.session = None                     # {"fmt", "since", "clock"}
        self.last_t = 0.0                       # arrivée du dernier bloc (monotonic)
        self.hold = None
        self.hold_n = max(1, round((PREFILL_LOCAL_S if self.local else PREFILL_REMOTE_S) / BLOCK_S))
        self.sent_gen = 0                       # sortie (re)ouverte depuis le dernier bloc : nouvelle réserve
        self.dry_t = 0.0                        # heure à laquelle snapserver aura lu tout ce qui a été envoyé
        self.lock = threading.Lock()
        self.wake = threading.Event()           # lecture demandée

    # ------------------------------------------------------------ réception et envoi

    def _recv(self):
        """Lecture du flux commun par blocs de 20 ms, tant qu'elle est voulue (set_feeding). Un lecteur lent ne
        gêne ni le moteur ni les autres flux : s'il prend plus de 2 s de retard, il saute le son perdu (remplacé
        ici par du silence s'il est court, pour que la durée du flux reste juste)."""
        import audiopitx_bus as apbus           # installé à côté de ce script
        reader = None
        fmt = clock = sess = None
        while not STOP.is_set():
            if not self.feeding:
                if reader is not None:
                    reader.close()
                    reader = None
                self.wake.wait(0.5)
                self.wake.clear()
                continue
            if reader is None:
                reader = apbus.Reader(BUS_PATH)
            try:
                blk = reader.read(secs=BLOCK_S, timeout=0.25)
            except Exception as e:              # flux commun illisible : rouvert, ce fil ne s'arrête jamais
                log.warning("Flux commun illisible : %s", e)
                reader.close()
                reader = None
                STOP.wait(1)
                continue
            if blk is None:
                continue                        # moteur arrêté ou sans horloge : fin de séance vue par run()
            now = time.monotonic()
            f = (blk.rate, 24, blk.channels)
            lost = blk.lost
            if (self.session is None or self.session is not sess or f != fmt or now - self.last_t > GAP_S
                    or lost > blk.rate * GAP_S):
                if self.session:
                    self._end_session()
                fmt, clock = f, Clock(f[0])
                sess = self._begin_session(fmt, clock)
                lost = 0
            self.last_t = now
            pcm, n = apbus.to_s24_32(blk.data), blk.frames
            if lost:                            # son sauté (service trop lent) : silence à sa place
                self.stats["lost"] += max(1, round(lost / (blk.rate * BLOCK_S)))
                pcm, n = bytes(lost * 4 * blk.channels) + pcm, n + lost
            clock.packet(n, blk.t + blk.frames / blk.rate)   # heure de capture de la dernière trame
            self._send_block(fmt, clock, pcm, now)
        if reader is not None:
            reader.close()

    def _begin_session(self, fmt, clock):
        with self.lock:
            self.session = {"fmt": fmt, "since": time.time(), "clock": clock}
            self.hold = []                      # blocs gardés jusqu'à la réserve de départ
            self.full_t = 0.0
            self.stats["sessions"] += 1
            sess = self.session
        log.info("Flux commun lu : %d Hz, %d bits, %d canal(aux)", *fmt)
        return sess

    def _end_session(self):
        with self.lock:
            s, self.session = self.session, None
        if s:
            c = s["clock"]
            self.stats["jumps"] += c.jumps
            log.info("Fin du flux lu (%s)%s", "lecture terminée" if not self.feeding else "moteur audio muet",
                     f", dérive de la carte {c.ppm:+.1f} ppm" if c.ppm is not None else "")

    def _send_block(self, fmt, clock, pcm, now):
        rate, _bits, ch = fmt
        if self.local and self.server_fmt and fmt != self.server_fmt:
            self.stats["wrong_format"] += 1     # snapserver relancé au nouveau format sous peu
            return
        if not self.local and self.mismatch:
            self.stats["wrong_format"] += 1     # format attendu par le serveur différent : rien n'est envoyé
            return
        if not self.sink.open:
            return
        out = pcm                               # déjà au format de Snapcast (24 bits sur 4 octets)
        fs = 4 * ch
        k = clock.wanted(now)
        if k > 0:
            out = slide_frame(out, ch, 1)
            clock.corr += 1
            self.stats["dropped_frames"] += 1
        elif k < 0:
            out = slide_frame(out, ch, -1)
            clock.corr -= 1
            self.stats["inserted_frames"] += 1
        if self.sink.gen != self.sent_gen:
            self.sent_gen, self.hold = self.sink.gen, []
        elif self.hold is None and now > self.dry_t:
            self.hold = []                      # trou dans le son : réserve épuisée, refaite
        if self.hold is not None:               # début du flux : réserve, puis tout part d'un coup
            self.hold.append(out)
            if len(self.hold) < self.hold_n:
                return
            out, self.hold = b"".join(self.hold), None
        lost = self.sink.write(out, int(rate * fs * PENDING_MAX_S) + len(out))
        self.dry_t = max(self.dry_t, now) + len(out) / (rate * fs)      # refusé : sortie pleine, réserve intacte
        if lost > 0:
            self.stats["overflows"] += 1
            self.full_t = self.full_t or now
        elif lost == 0:
            self.full_t = 0.0
            self.stats["bytes"] += len(out)
            self.stats["blocks"] += 1
        else:
            log.warning("Sortie fermée : %s", self.sink.error)

    def set_feeding(self, on):
        if on != self.feeding:
            self.feeding = on
            log.info("Lecture du flux commun %s", "commencée" if on else "arrêtée")
            self.wake.set()

    # ------------------------------------------------------------ serveur intégré

    def server_config(self, fmt):
        c = self.cfg
        ctl = "0.0.0.0" if c["control"] else "127.0.0.1"
        query = f"name={c['name']}&mode=read&sampleformat={sampleformat(fmt)}"      # nom : caractères sûrs seulement
        web = self.server_web = snapweb_dir()
        return (
            "# Écrit par audiopitx-snapcast à chaque démarrage : ne pas modifier (réglages : page web d'AudioPiTx)\n"
            "[server]\n"
            f"datadir = {STATE_DIR}\n"
            "[http]\n"
            "enabled = true\n"
            f"bind_to_address = {ctl}\n"
            f"port = {c['http_port']}\n"
            + (f"doc_root = {web}\n" if web else "") +
            "[tcp]\n"
            "enabled = true\n"
            f"bind_to_address = {ctl}\n"
            f"port = {c['rpc_port'] or 1705}\n"
            "[stream]\n"
            "bind_to_address = 0.0.0.0\n"
            f"port = {c['stream_port']}\n"
            f"source = pipe://{FIFO}?{query}\n"
            f"codec = {c['codec']}\n"
            "chunk_ms = 20\n"
            f"buffer = {c['buffer']}\n"
            "send_to_muted = false\n"
            "[streaming_client]\n"
            "initial_volume = 100\n"
            "[logging]\n"
            "sink = stdout\n"
            "filter = *:info\n"
        )

    def start_server(self, fmt):
        self.stop_server()
        if not os.path.exists(SNAPSERVER):
            self.server_error = "snapserver absent : relancer sudo ./install.sh"
            self.next_start = time.monotonic() + 30
            return
        try:
            if not os.path.exists(FIFO):
                os.mkfifo(FIFO, 0o600)
            write_atomic(SERVER_CONF, self.server_config(fmt))
            self.sink.open_fifo(FIFO)
            if self.rt is None:
                self.rt = can_realtime()
                if not self.rt:
                    log.warning("snapserver sans priorité temps réel (LimitRTPRIO absent du service ?) : recalages "
                                "possibles sur un Pi chargé")
            cmd = [SNAPSERVER, "-c", SERVER_CONF]
            self.server = subprocess.Popen([CHRT, "-r", str(RT_PRIO)] + cmd if self.rt else cmd,
                                           stdin=subprocess.DEVNULL)
        except OSError as e:
            self.server_error = f"snapserver non lancé : {e}"
            self.next_start = time.monotonic() + self.backoff
            self.backoff = min(30.0, self.backoff * 2)
            return
        self.server_fmt, self.server_since, self.server_error = fmt, time.time(), ""
        self.answer_t, self.full_t = time.monotonic(), 0.0
        log.info("Serveur Snapcast intégré : flux « %s » %s, codec %s, retard %d ms, contrôle %s%s",
                 self.cfg["name"], sampleformat(fmt), self.cfg["codec"], self.cfg["buffer"],
                 "ouvert au réseau" if self.cfg["control"] else "réservé au Pi",
                 ", priorité temps réel" if self.rt else "")

    def stop_server(self):
        self.sink.close()
        self.rpc.close()
        p, self.server = self.server, None
        self.server_fmt = None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()

    def supervise_local(self, now):
        fmt = source_format()
        if self.server is not None and self.server.poll() is not None:
            code = self.server.returncode
            self.server = None
            self.sink.close()
            self.rpc.close()
            self.server_restarts += 1
            self.server_error = f"snapserver arrêté (code {code}) : ports {self.cfg['stream_port']}, " \
                                f"{self.cfg['rpc_port']} ou {self.cfg['http_port']} déjà pris ?"
            log.warning("%s ; nouvel essai dans %.0f s", self.server_error, self.backoff)
            self.next_start = now + self.backoff
            self.backoff = min(30.0, self.backoff * 2)
        if self.server is None:
            if now >= self.next_start:
                self.start_server(fmt)
            return
        if fmt != self.server_fmt:
            log.info("Format de la source changé (%s) : snapserver relancé", sampleformat(fmt))
            self.start_server(fmt)
            return
        if self.server_since and time.time() - self.server_since > 60:
            self.backoff = 2.0                   # serveur stable : délai de relance remis à zéro
        if now - self.rpc_state["t"] >= 1.0:
            self.poll_rpc("127.0.0.1", self.cfg["rpc_port"] or 1705)
        full = self.full_t if self.session else 0.0
        if now - self.answer_t > FROZEN_S or full and now - full > FROZEN_S:
            # programme figé mais vivant : poll() ne le voit pas, et sans réponse aucun lecteur n'est plus compté
            self.stop_server()
            self.server_restarts += 1
            self.server_error = "snapserver ne répond plus : relancé"
            log.warning("%s dans %.0f s", self.server_error, self.backoff)
            self.next_start = now + self.backoff
            self.backoff = min(30.0, self.backoff * 2)
            return
        listening = any(c["connected"] for c in self.rpc_state["clients"])
        if listening:
            self.linger_until = now + LINGER_S
        self.set_feeding(self.sink.open and (listening or now < self.linger_until))

    # ------------------------------------------------------------ serveur existant

    def supervise_remote(self, now):
        c = self.cfg
        if not c["host"]:
            self.sink.error = "adresse du serveur Snapcast non renseignée"
            self.set_feeding(False)
            return
        self.sink.peer_closed()
        if not self.sink.open and now >= self.next_connect:
            if self.sink.connect(c["host"], c["port"]):
                log.info("Connecté à la source TCP du serveur Snapcast %s:%d", c["host"], c["port"])
                self.backoff = 2.0
                self.connect_logged = False
            else:
                if not self.connect_logged:
                    log.warning("Serveur Snapcast injoignable : %s (nouvel essai toutes les 30 s au plus)",
                                self.sink.error)
                    self.connect_logged = True
                self.next_connect = now + self.backoff
                self.backoff = min(30.0, self.backoff * 2)
        if c["rpc_port"] and now - self.rpc_state["t"] >= 5.0:
            self.poll_rpc(c["host"], c["rpc_port"])
        exp = self.rpc_state.get("expected")
        fmt = sampleformat(source_format())
        mm = exp if exp and exp != fmt else None
        if mm != self.mismatch:
            self.mismatch = mm
            if mm:
                log.warning("Le serveur attend %s, la source est en %s : envoi suspendu (configuration du serveur "
                            "à corriger)", mm, fmt)
        self.set_feeding(self.sink.open)

    # ------------------------------------------------------------ état

    def poll_rpc(self, host, port):
        st = self.rpc_state
        st["t"] = time.monotonic()
        try:
            res = self.rpc.call(host, port, "Server.GetStatus")
            srv = (res or {}).get("server") or {}
            stream = next((s for s in srv.get("streams") or [] if s.get("id") == self.cfg["name"]), None)
            q = ((stream or {}).get("uri") or {}).get("query") or {}
            st.update(ok=True, error="", clients=clients_of(srv, self.cfg["name"]),
                      version=((srv.get("server") or {}).get("snapserver") or {}).get("version"),
                      stream=stream.get("status") if stream else None, found=stream is not None,
                      expected=q.get("sampleformat") if stream else None)
            self.answer_t = st["t"]
            if self.rpc_logged:
                log.info("API de contrôle Snapcast de nouveau joignable (%s:%d)", host, port)
                self.rpc_logged = False
        except (OSError, RuntimeError, ValueError, AttributeError, TypeError) as e:    # réponse inattendue comprise
            st.update(ok=False, error=str(e) or e.__class__.__name__, clients=[], stream=None, found=None,
                      expected=None)
            if not self.rpc_logged and (not self.local or self.server_since and time.time() - self.server_since > 5):
                log.warning("API de contrôle Snapcast injoignable (%s:%d) : %s", host, port, st["error"])
                self.rpc_logged = True

    def queued_ms(self, fmt):
        n = self.sink.queued()
        if n is None:
            return None
        rate, bits, ch = fmt
        return round(n / (rate * ch * (4 if bits == 24 else 2)) * 1000, 1)

    def write_status(self):
        c = self.cfg
        with self.lock:
            s = self.session
            sess = None
            if s:
                ck = s["clock"]
                sess = {"format": list(s["fmt"]), "since": s["since"], "drift_ppm": None if ck.ppm is None else round(ck.ppm, 1),
                        "correction": ck.corr}
        fmt = source_format()
        r = self.rpc_state
        st = {
            "t": time.time(), "version": VERSION, "mode": c["mode"], "name": c["name"],
            "format": list(fmt), "sampleformat": sampleformat(fmt), "feeding": self.feeding, "session": sess,
            "sink": {"open": self.sink.open, "since": self.sink.since, "error": "" if self.sink.open else self.sink.error,
                     "queued_ms": self.queued_ms(fmt)},
            "control": {"ok": r["ok"], "error": r["error"], "version": r["version"], "stream": r["stream"],
                        "found": r.get("found"), "expected": r.get("expected")},
            "clients": r["clients"], "mismatch": self.mismatch, **self.stats,
        }
        if self.local:
            st["server"] = {"running": self.server is not None and self.server.poll() is None,
                            "pid": self.server.pid if self.server else None, "since": self.server_since if self.server else None,
                            "format": sampleformat(self.server_fmt) if self.server_fmt else None,
                            "restarts": self.server_restarts, "error": self.server_error, "realtime": bool(self.rt),
                            "codec": c["codec"], "buffer": c["buffer"], "control_lan": c["control"],
                            "stream_port": c["stream_port"], "rpc_port": c["rpc_port"], "http_port": c["http_port"],
                            "snapweb": bool(self.server_web)}
        else:
            st["remote"] = {"host": c["host"], "port": c["port"], "rpc_port": c["rpc_port"],
                            "source": f"tcp://0.0.0.0:{c['port']}?name={c['name']}&mode=server&sampleformat={sampleformat(fmt)}"}
        try:
            write_atomic(STATUS, json.dumps(st, ensure_ascii=False))
        except OSError:
            pass

    def run(self):
        os.makedirs(RUN_DIR, exist_ok=True)
        os.makedirs(STATE_DIR, exist_ok=True)
        threading.Thread(target=self._recv, daemon=True).start()
        c = self.cfg
        if self.local:
            log.info("Flux Snapcast %s : serveur intégré, flux « %s » (lecteurs sur le port %d)", VERSION, c["name"],
                     c["stream_port"])
        else:
            log.info("Flux Snapcast %s : envoi vers le serveur %s, port %d, flux « %s »", VERSION, c["host"] or "?",
                     c["port"], c["name"])
        last_status = 0.0
        while not STOP.is_set():
            now = time.monotonic()
            if self.session and now - self.last_t > GAP_S:
                self._end_session()              # plus de son : moteur arrêté ou lecture terminée
            try:
                self.supervise_local(now) if self.local else self.supervise_remote(now)
            except Exception:                    # erreur inattendue : notée, le service continue
                log.exception("Erreur de supervision")
            if now - last_status >= 1.0:
                self.write_status()
                watchdog.ping()
                last_status = now
            STOP.wait(0.25)
        self.set_feeding(False)
        if self.local:
            self.stop_server()
        self.sink.close()
        unlink(STATUS)


def on_stop(*_):
    """Signal d'arrêt. STOP est posé par un autre fil : le signal peut couper STOP.wait(), qui tient le verrou que set()
    demande ; le service restait alors bloqué, et systemd le tuait 90 s plus tard."""
    _thread.start_new_thread(STOP.set, ())


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, on_stop)
    gw = Gateway(load_conf())
    gw.run()
    log.info("Arrêt du flux Snapcast")


if __name__ == "__main__":
    main()
