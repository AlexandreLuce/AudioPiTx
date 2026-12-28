"""Tests du lecteur Python du flux commun (audiopitx_bus.py), avec un faux moteur qui écrit le même format que
audiobus.h. Sans carte son, sur le Pi ou un PC :  python3 engine/test_bus.py"""
import atexit, shutil
import mmap
import os
import struct
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audiopitx_bus as bus  # noqa: E402

FAILS = 0


def check(name, ok):
    global FAILS
    print(f"{name:<62} {'OK' if ok else 'ÉCHEC'}")
    FAILS += not ok


def val(pos, ch):
    """Échantillon de la trame pos (24 bits utiles), comme test_bus.c."""
    v = (((pos * 2654435761) & 0xFFFFFFFF) ^ (0x5A5A5A if ch else 0x0F0F0F)) << 8 & 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


class FakeEngine:
    def __init__(self, path, rate=96000, cap=4096, guard=512):
        self.path, self.rate, self.cap, self.guard = path, rate, cap, guard
        size = bus.HDR + cap * 2 * 4
        tmp = path + ".tmp" if os.name == "posix" else path   # Windows : fichier ouvert pas renommable
        with open(tmp, "wb") as f:
            f.truncate(size)
        self.f = open(tmp, "r+b")
        self.mm = mmap.mmap(self.f.fileno(), size, access=mmap.ACCESS_WRITE)
        struct.pack_into("<8sIIIIIIII", self.mm, 0, bus.MAGIC, 1, bus.HDR, rate, 2, 4, 24, cap, guard)
        self.seq, self.wpos, self.disc = 0, 0, 0
        self._update(0, bus.STALL)
        if tmp != path:
            os.replace(tmp, path)

    def _update(self, n, state, disc=False, t_ns=None):
        self.seq += 1
        struct.pack_into("<I", self.mm, 40, self.seq)
        if disc:
            self.disc += 1
        self.wpos = (self.wpos + n) & bus.M32
        now = time.monotonic_ns()
        struct.pack_into("<IqqIIII", self.mm, 44, self.wpos, t_ns if t_ns is not None else now, now, state,
                         self.disc, self.wpos, os.getpid())
        self.seq += 1
        struct.pack_into("<I", self.mm, 40, self.seq)

    def write(self, n, t_ns=None):
        for i in range(n):
            p = (self.wpos + i) & bus.M32
            struct.pack_into("<ii", self.mm, bus.HDR + (p % self.cap) * 8, val(p, 0), val(p, 1))
        self._update(n, bus.RUNNING, t_ns=t_ns)

    def stop(self):
        self._update(0, bus.STOPPED)

    def close(self):
        self.mm.close()
        self.f.close()


def frames_ok(blk):
    s = struct.unpack(f"<{blk.frames * 2}i", blk.data)
    return all(s[2 * i] == val((blk.pos + i) & bus.M32, 0) and s[2 * i + 1] == val((blk.pos + i) & bus.M32, 1)
               for i in range(blk.frames))


def main():
    d = tempfile.mkdtemp(prefix="audiopitx-bus-")
    atexit.register(shutil.rmtree, d, True)
    path = os.path.join(d, "audio")
    check("pas de flux : read renvoie None, état None", bus.Reader(path).read(100, timeout=0.05) is None
          and bus.Reader(path).state() is None)

    eng = FakeEngine(path)
    rd = bus.Reader(path)
    check("flux sans horloge : état 'stall', format lu", rd.state() == "stall" and rd.format() == (96000, 2, 24))
    good, pos = True, None
    for k in range(40):                         # 40 périodes de 256 : plusieurs tours de l'anneau (4096)
        eng.write(256)
        while True:
            blk = rd.read_nowait(200)
            if blk is None:
                break
            good &= frames_ok(blk)
            if pos is not None:
                good &= blk.pos == pos and not blk.disc and blk.lost == 0
            pos = (blk.pos + blk.frames) & bus.M32
    check("contenu juste et continu sur plusieurs tours de l'anneau", good and pos is not None)

    eng.write(256, t_ns=10_000_000_000)          # dernière trame capturée à t = 10 s
    blk = rd.read_nowait(1, max_frames=10000)
    check("heure de capture de la 1re trame", blk is not None
          and abs(blk.t - (10.0 - (eng.wpos - blk.pos) / 96000)) < 1e-9)
    check("max_frames : tout le disponible d'un coup", blk is not None and rd.available() == 0)

    for k in range(30):                          # lecteur endormi : 7680 trames > 4096 - 512
        eng.write(256)
    first = rd.read_nowait(100)
    eng.write(256)
    nxt = rd.read_nowait(100)
    check("lecteur rattrapé : bloc refusé, son perdu compté", first is None and rd.lost >= 7680)
    check("  reprise au son en cours, bloc suivant marqué discontinu", nxt is not None and nxt.disc
          and nxt.lost >= 7680 and frames_ok(nxt))

    pre = bus.Reader(path, prefill=0.02)        # 1920 trames de son déjà écrit
    blk = pre.read_nowait(1, max_frames=100000)
    check("prefill : son déjà capturé fourni d'emblée", blk is not None and blk.frames == 1920 and frames_ok(blk))

    t0 = time.monotonic()
    blk = rd.read(500, timeout=0.15)
    check("read : attend puis renvoie None (pas assez de son)", blk is None and 0.14 < time.monotonic() - t0 < 0.4)
    eng.write(300)
    eng.write(300)
    blk = rd.read(secs=0.005)                    # 480 trames
    check("read(secs=…) : bloc à la durée demandée", blk is not None and blk.frames == 480 and frames_ok(blk))

    data = struct.pack("<4i", 0x12345600, -0x01234600, 0x7FFFFF00, -0x80000000)
    check("to_s24", bus.to_s24(data) == bytes([0x56, 0x34, 0x12, 0xBA, 0xDC, 0xFE, 0xFF, 0xFF, 0x7F, 0, 0, 0x80]))
    d16 = struct.pack("<4i", 0x12340000, -0x01240000, 0x7FFF0000, -0x80000000)
    check("to_s16 : son de 16 bits rendu au bit près", bus.to_s16(d16) == struct.pack("<4h", 0x1234, -0x0124, 0x7FFF, -0x8000))
    check("to_s24_32 (signé, aligné à droite)", struct.unpack("<4i", bus.to_s24_32(data))
          == (0x123456, -0x012346, 0x7FFFFF, -0x800000))

    eng.stop()
    check("moteur arrêté : plus de bloc, état 'stopped' puis flux fermé", rd.read_nowait(1) is None
          and rd._mm is None)

    if os.name == "posix":                       # remplacement d'un fichier ouvert : Linux seulement
        eng.close()
        eng = FakeEngine(path, rate=48000)
        eng.write(1000)
        rd2 = bus.Reader(path)
        rd2.read_nowait(1)
        eng.write(1000)
        old = eng
        eng = FakeEngine(path, rate=44100)       # moteur redémarré à une autre fréquence
        old.close()
        rd2._check = 0
        eng.write(500)
        rd2.read_nowait(1)                        # voit le nouveau fichier, repart au son en cours
        eng.write(500)
        blk = rd2.read_nowait(400)
        check("moteur redémarré : nouveau flux repris, nouveau format", blk is not None and blk.rate == 44100
              and blk.disc and rd2.reopens == 2)
    # moteur tué net au milieu d'une mise à jour (verrou de séquence resté impair)
    eng.close()
    eng = FakeEngine(path, rate=48000)
    eng.write(500)
    rd3 = bus.Reader(path)
    rd3.read_nowait(1)
    struct.pack_into("<I", eng.mm, 40, eng.seq + 1)
    try:
        got = (rd3.available(), rd3.state(), rd3.skip_to_live(), rd3.read_nowait(1), rd3._mm)
    except Exception as e:
        got = repr(e)
    check("moteur tué en pleine mise à jour : pas d'exception, flux refermé", got == (0, "stopped", None, None, None))
    struct.pack_into("<I", eng.mm, 40, eng.seq)
    rd3._retry = 0
    rd3.read_nowait(1)
    eng.write(500)
    check("flux de nouveau cohérent : relu par le même lecteur", rd3.read_nowait(400) is not None)
    rd3.close()
    eng.close()
    for r in (rd, pre):
        r.close()
    print("\n" + ("*** ÉCHECS ***" if FAILS else "Tous les tests passent."))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
