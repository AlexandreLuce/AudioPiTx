"""Lecture du flux audio commun d'AudioPiTx (bibliothèque standard seule).

Le moteur audio (audiopitx-engine) écrit le son traité (gain, égaliseurs) une seule fois dans un anneau en
mémoire partagée, /run/audiopitx/audio (format : engine/audiobus.h). Chaque protocole ou plugin y lit avec son
propre Reader : il garde sa position, lit à son rythme et convertit dans son format, sans gêner ni le moteur ni
les autres lecteurs. Un lecteur trop lent est rattrapé : il saute le son perdu (compté dans Block.lost).

    import audiopitx_bus as bus
    rd = bus.Reader()                           # départ au son en cours (prefill=0.3 : 0,3 s déjà capturées)
    blk = rd.read(secs=0.02, timeout=1)         # bloc de 20 ms, ou None après 1 s sans son (ou rd.read(960))
    blk.data                                    # stéréo entrelacée, entiers 32 bits petit-boutistes, 24 bits utiles
    bus.to_s24(blk.data), bus.to_s16(blk.data)  # PCM 24 bits (au bit près) ou 16 bits (avec tramage)
    blk.t                                       # heure de capture de la 1re trame (horloge time.monotonic)

Le moteur redémarré (autre fréquence…) crée un nouveau fichier : le Reader le reprend seul, le bloc suivant a
disc=True et son format (rate) peut avoir changé.
"""
import mmap
import os
import random
import stat
import struct
import time
from collections import namedtuple

__version__ = "1.1.0"

PATH = os.environ.get("AUDIOPITX_BUS", "/run/audiopitx/audio")
MAGIC = b"APXBUS1\0"
VERSION = 1
HDR = 4096
STOPPED, RUNNING, STALL = 0, 1, 2
STATES = {STOPPED: "stopped", RUNNING: "running", STALL: "stall"}
M32 = 0xFFFFFFFF

_FIXED = struct.Struct("<8sIIIIIIII")   # 0 : magic, version, en-tête, fréquence, voies, octets, bits utiles, capacité, garde
_VAR = struct.Struct("<IIqqIIII")       # 40 : verrou, position, heure, signe de vie, état, discontinuités, position, pid
_SEQ = struct.Struct("<I")

Snapshot = namedtuple("Snapshot", "wpos t_ns hb_ns state disc disc_pos pid")
# data : octets (stéréo entrelacée, int32 petit-boutiste, 24 bits utiles) ; frames ; rate ; channels ; bits (utiles) ;
# pos : position de la 1re trame (modulo 2^32) ; t : heure de capture de la 1re trame (time.monotonic) ;
# lost : trames sautées juste avant (lecteur rattrapé) ; disc : son discontinu avant ce bloc (capture relancée,
# moteur redémarré, trames sautées)
Block = namedtuple("Block", "data frames rate channels bits pos t lost disc")

_SIGN = bytes(0xFF if i >= 0x80 else 0 for i in range(256))


def to_s24(data):
    """Flux commun -> PCM 24 bits petit-boutiste, 3 octets par échantillon (WAV, LPCM, VBAN 24I, Sendspin)."""
    out = bytearray(len(data) // 4 * 3)
    out[0::3] = data[1::4]
    out[1::3] = data[2::4]
    out[2::3] = data[3::4]
    return bytes(out)


_FLIP = bytes(i ^ 0x80 for i in range(256))      # signe inversé : entier signé <-> entier décalé, toujours positif
_NOT = bytes(255 - i for i in range(256))


def to_s16(data):
    """Flux commun -> PCM 16 bits petit-boutiste, arrondi avec un tramage (dither) triangulaire : un son faible ne se change
    pas en distorsion. Même tramage que bus_to_pcm (audiobus.h) : chaque tirage sert deux fois, + puis - à la trame
    suivante, ce qui pousse le bruit vers les hautes fréquences. Un son qui tient déjà dans 16 bits (carte 16 bits,
    silence numérique) reste au bit près.

    Tout le bloc est additionné d'un coup, comme un seul grand entier dont chaque case de 32 bits porte un échantillon :
    une douzaine de fois plus vite qu'une boucle en Python."""
    n = len(data) // 4
    out = bytearray(n * 2)
    low = data[1:n * 4:4]
    if low.count(0) == n:
        out[0::2] = data[2:n * 4:4]
        out[1::2] = data[3:n * 4:4]
        return bytes(out)
    v, a, b = bytearray(n * 4), bytearray(n * 4), bytearray(n * 4)
    v[0::4], v[1::4], v[2::4] = low, data[2:n * 4:4], data[3:n * 4:4].translate(_FLIP)
    r = random.randbytes(n + 2)                  # un tirage de 8 bits par échantillon ; stéréo : la trame d'avant est à -2
    a[0::4] = r[2:]
    b[0::4] = r[:n].translate(_NOT)
    # case = son + 128 (arrondi) + tirage - tirage d'avant, + 2^25 : jamais négative, jamais de retenue vers la suivante
    bias = int.from_bytes((0x2000000 + 128 - 255).to_bytes(4, "little") * n, "little")
    s = (int.from_bytes(v, "little") + int.from_bytes(a, "little") + int.from_bytes(b, "little") + bias).to_bytes(n * 4, "little")
    lo, hi, top = bytearray(s[1::4]), bytearray(s[2::4].translate(_FLIP)), s[3::4]
    if top.count(2) != n:                        # pleine échelle dépassée par le tramage : échantillons bornés
        for i, t in enumerate(top):
            if t != 2:
                lo[i], hi[i] = (255, 0x7F) if t > 2 else (0, 0x80)
    out[0::2], out[1::2] = lo, hi
    return bytes(out)


def to_s24_32(data):
    """Flux commun -> 24 bits dans 4 octets, aligné à droite et signé (format 24 bits de Snapcast, ALSA S24_LE)."""
    out = bytearray(len(data))
    out[0::4] = data[1::4]
    out[1::4] = data[2::4]
    out[2::4] = data[3::4]
    out[3::4] = data[3::4].translate(_SIGN)
    return bytes(out)


def convert(data, bits):
    """PCM petit-boutiste de `bits` bits (16, 24 ; 32 : tel quel) depuis le flux commun."""
    return to_s16(data) if bits == 16 else to_s24(data) if bits == 24 else bytes(data)


class Reader:
    """Lecteur du flux commun, avec sa propre position. Ouvre le flux à la première lecture, et le rouvre seul si
    le moteur redémarre. Pas de fil d'exécution : read() dort le temps qu'il faut, read_nowait() jamais."""

    def __init__(self, path=PATH, prefill=0.0):
        self.path = path
        self.prefill = float(prefill)
        self.rate = self.channels = self.bits = None
        self.lost = 0                       # total des trames sautées
        self.reopens = 0
        self._mm = None
        self._id = None
        self._pos = 0
        self._disc = 0
        self._fresh = False
        self._skipped = 0
        self._retry = 0.0
        self._check = 0.0

    # ------------------------------------------------------------ ouverture

    def _open(self):
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
        try:
            fd = os.open(self.path, flags | getattr(os, "O_BINARY", 0))
        except OSError:
            return False
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size < HDR:
                return False
            head = os.read(fd, _FIXED.size)
            if len(head) < _FIXED.size:
                return False
            magic, ver, hdr, rate, ch, sb, vb, cap, guard = _FIXED.unpack(head)
            size = HDR + cap * ch * 4
            if (magic != MAGIC or ver != VERSION or hdr != HDR or sb != 4 or not 1 <= ch <= 8 or not rate
                    or not cap or cap & (cap - 1) or guard >= cap or st.st_size < size):
                return False
            mm = mmap.mmap(fd, size, access=mmap.ACCESS_READ)
        except (OSError, ValueError):
            return False
        finally:
            os.close(fd)
        self._mm, self._id = mm, (st.st_dev, st.st_ino)
        self.rate, self.channels, self.bits, self.capacity, self.guard = rate, ch, vb, cap, guard
        self._fb = ch * 4
        sn = self.snapshot()
        if sn is None or sn.state == STOPPED:
            self.close()
            return False
        back = min(int(self.prefill * rate), (cap - guard) * 3 // 4)    # marge avant d'être rattrapé
        if sn.wpos < back:                      # moteur qui vient de démarrer : tout ce qu'il a écrit
            back = sn.wpos
        self._pos = (sn.wpos - max(back, 0)) & M32
        self._disc = sn.disc
        self._fresh = True
        return True

    def close(self):
        if self._mm is not None:
            try:
                self._mm.close()
            except (BufferError, ValueError):
                pass
        self._mm = self._id = None

    def _replaced(self):
        try:
            st = os.stat(self.path)
        except OSError:
            return True
        return (st.st_dev, st.st_ino) != self._id

    def _ensure(self):
        now = time.monotonic()
        if self._mm is None:
            if now < self._retry:
                return False
            if not self._open():
                self._retry = now + 0.2
                return False
            self.reopens += 1
        elif now >= self._check:
            self._check = now + 0.5
            if self._replaced():
                self.close()
                return self._ensure()
        return True

    # ------------------------------------------------------------ lecture

    def snapshot(self):
        """Position, heure, état du flux, lus de façon cohérente (verrou de séquence) ; None s'il n'est pas ouvert, ou
        si le verrou ne se libère pas (moteur tué net au milieu d'une mise à jour)."""
        mm = self._mm
        if mm is None:
            return None
        for i in range(2000):
            s1 = _SEQ.unpack_from(mm, 40)[0]
            if s1 & 1:
                if i > 100:
                    time.sleep(0.0001)
                continue
            v = _VAR.unpack_from(mm, 40)
            if v[0] == s1 == _SEQ.unpack_from(mm, 40)[0]:
                return Snapshot(*v[1:])
        return None

    def state(self):
        """'running' (son reçu), 'stall' (moteur en marche, pas d'horloge de la carte), 'stopped', ou None (pas
        de flux commun : moteur arrêté)."""
        if not self._ensure():
            return None
        sn = self.snapshot()
        if sn is None:
            return "stopped"
        if sn.state != STOPPED and time.monotonic() - sn.hb_ns / 1e9 > 5:
            return "stopped"                    # moteur arrêté net (plus de signe de vie)
        return STATES.get(sn.state, "stopped")

    def format(self):
        """(fréquence, voies, bits utiles) du flux ouvert, ou None."""
        return (self.rate, self.channels, self.bits) if self._ensure() else None

    def frames(self, secs):
        """Nombre de trames pour une durée, au format du flux (0 si pas de flux)."""
        return int(round(secs * self.rate)) if self._ensure() else 0

    def available(self):
        if not self._ensure():
            return 0
        sn = self.snapshot()
        return (sn.wpos - self._pos) & M32 if sn else 0

    def skip_to_live(self):
        """Repart au son en cours (le son en attente pour ce lecteur est abandonné, sans être compté perdu)."""
        if self._ensure():
            sn = self.snapshot()
            if sn:
                self._pos = sn.wpos

    def read_nowait(self, frames=None, max_frames=None, secs=None):
        """Bloc de `frames` trames, ou de `secs` secondes au format du flux (ou de tout ce qui est disponible,
        jusqu'à max_frames, s'il y en a au moins autant), sans attendre ; None s'il n'y en a pas assez."""
        if not self._ensure():
            return None
        if secs is not None:
            frames = max(1, int(round(secs * self.rate)))
            if max_frames is not None and max_frames < frames:
                max_frames = frames
        sn = self.snapshot()
        if sn is None or sn.state == STOPPED:   # moteur arrêté : flux rouvert plus tard, sans boucler dessus
            self.close()
            self._retry = time.monotonic() + 0.2
            return None
        cap, fb = self.capacity, self._fb
        avail = (sn.wpos - self._pos) & M32
        if avail > cap - self.guard:            # rattrapé par le moteur : reprise au son en cours
            self._skipped += avail
            self.lost += avail
            self._pos = sn.wpos
            return None
        if frames <= 0 or avail < frames:
            return None
        n = frames if max_frames is None else max(frames, min(avail, max_frames))
        pos = self._pos
        off = pos & (cap - 1)
        first = min(n, cap - off)
        mm = self._mm
        data = mm[HDR + off * fb:HDR + (off + first) * fb]
        if first < n:
            data += mm[HDR:HDR + (n - first) * fb]
        w2 = _SEQ.unpack_from(mm, 44)[0]
        if ((w2 - pos) & M32) > cap - self.guard:   # écrasé pendant la copie
            self._skipped += n
            self.lost += n
            self._pos = w2
            return None
        disc = self._fresh or self._skipped > 0 or sn.disc != self._disc
        blk = Block(data, n, self.rate, self.channels, self.bits, pos,
                    sn.t_ns / 1e9 - ((sn.wpos - pos) & M32) / self.rate, self._skipped, disc)
        self._fresh, self._skipped, self._disc = False, 0, sn.disc
        self._pos = (pos + n) & M32
        return blk

    def wait_hint(self, frames=None, secs=None):
        """Temps à dormir avant que `frames` trames (ou `secs` secondes) soient disponibles (s)."""
        if self._mm is None:
            return 0.2
        if secs is not None:
            frames = max(1, int(round(secs * self.rate)))
        missing = frames - self.available()
        if missing <= 0:
            return 0.0
        return min(0.05, max(0.001, missing / self.rate + 0.0005))

    def read(self, frames=None, timeout=1.0, max_frames=None, secs=None):
        """Comme read_nowait, mais attend jusqu'à `timeout` s ; None si le son n'arrive pas (moteur arrêté, pas
        d'horloge de la carte)."""
        end = time.monotonic() + timeout
        while True:
            blk = self.read_nowait(frames, max_frames, secs)
            if blk is not None:
                return blk
            now = time.monotonic()
            if now >= end:
                return None
            time.sleep(min(self.wait_hint(frames, secs), end - now))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
