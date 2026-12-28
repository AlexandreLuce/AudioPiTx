#!/usr/bin/env python3
"""Qualité des sorties écrites en Python : passage en 16 bits avec tramage (audiopitx_bus), repli de DLNA sans ffmpeg,
trame gagnée ou perdue pour suivre l'horloge (Snapcast), conversion de Discord par ffmpeg (sautée s'il manque ; -f :
exigée). Quelques secondes, sans carte son ni réseau. Bibliothèque standard seule."""
import array
import importlib.util
import math
import os
import random
import shutil
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, d) for d in ("engine", "plugins/sdk", "snapcast", "dlna")]
random.seed(1)
FAILS = 0


def check(name, ok, info=""):
    global FAILS
    FAILS += not ok
    print(f"{'OK   ' if ok else 'ÉCHEC'} {name}" + (f" : {info}" if info else ""), flush=True)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def tone(x, f, fs):
    """Niveau du son pur de fréquence f dans x (fenêtre de Blackman), dBFS."""
    n, re, im, tot = len(x), 0.0, 0.0, 0.0
    for i, v in enumerate(x):
        a = 2 * math.pi * i / n
        w = 0.42 - 0.5 * math.cos(a) + 0.08 * math.cos(2 * a)
        p = 2 * math.pi * ((f * i / fs) % 1.0)
        re, im, tot = re + w * v * math.cos(p), im + w * v * math.sin(p), tot + w
    return 20 * math.log10(2 * math.hypot(re, im) / tot + 1e-12)


def sine(f, fs, n, amp, full, shift=0):
    """Deux voies identiques, entiers 32 bits ; full : pleine échelle."""
    out = array.array("i")
    for i in range(n):
        v = round(amp * full * math.sin(2 * math.pi * ((f * i / fs) % 1.0))) << shift
        out.extend((v, v))
    return out.tobytes()


def ints(fmt, data, step=2):
    a = array.array(fmt)
    a.frombytes(data)
    return a[::step]


# ---------------------------------------------------------------- 16 bits

def test_16bits():
    import audiopitx_bus as bus
    fs, n = 48000, 24000
    src = sine(1000, fs, n, 1e-4, 8388607, 8)                            # 1 kHz à -80 dBFS
    out = b"".join(bus.to_s16(src[o:o + 3840]) for o in range(0, len(src), 3840))
    x = [v / 32768 for v in ints("h", out)]
    old = [(v >> 16) / 32768 for v in ints("i", src)]                    # troncature, comme avant
    new, was = (max(tone(y, 1000 * k, fs) for k in (2, 3, 5, 7)) for y in (x, old))
    check("16 bits : son faible sans distorsion", new < -118 < -112 < was, f"harmoniques {new:.0f} dBFS (tronqué : {was:.0f})")
    lv, dc = tone(x, 1000, fs), sum(x) / n
    check("  niveau gardé, pas de composante continue", abs(lv + 80) < 0.1 and abs(dc) < 2e-6, f"{lv:.2f} dBFS, {dc:.1e}")
    e = [a - b / 2147483648 for a, b in zip(x, ints("i", src))]
    p = 10 * math.log10(sum(v * v for v in e) / n)
    lag = sum(a * b for a, b in zip(e, e[1:])) / sum(v * v for v in e)
    check("  bruit d'un tramage triangulaire, repoussé vers les aigus", abs(p + 96.33) < 0.15 and -0.40 < lag < -0.27, f"{p:.2f} dBFS, {lag:.2f}")
    full = array.array("i", [0x7FFFFF00, -0x80000000] * 4000).tobytes()
    y = ints("h", bus.to_s16(full), 1)
    check("  pleine échelle : bornée, jamais de tour complet", min(y[::2]) >= 32766 and max(y[1::2]) <= -32766)
    check("  silence numérique : reste nul", bus.to_s16(bytes(4000)) == bytes(2000))
    t0 = time.perf_counter()
    for _ in range(50):
        bus.to_s16(src[:7680])
    print(f"      un bloc de 10 ms à 96 kHz : {(time.perf_counter() - t0) / 50 * 1e6:.0f} µs", flush=True)

    dlna = load("dlna_t", "dlna/audiopitx_dlna.py")
    s24 = bus.to_s24(src)
    le = dlna.convert(s24, 24, 16, False)
    be = array.array("h", dlna.convert(s24, 24, 16, True))
    be.byteswap()
    a, b = (tone([v / 32768 for v in y[::2]], 1000, fs) for y in (ints("h", le, 1), be))
    check("DLNA sans ffmpeg : 24 -> 16 bits, WAV et LPCM", abs(a + 80) < 0.1 and abs(b + 80) < 0.1, f"{a:.2f} et {b:.2f} dBFS")
    check("  24 bits LPCM : octets inversés", dlna.convert(bytes(range(6)), 24, 24, True) == bytes([2, 1, 0, 5, 4, 3]))


# ---------------------------------------------------------------- Snapcast

def test_snapcast():
    if not hasattr(os, "mkfifo"):                                        # modules absents de Windows, sans effet ici
        for m in ("fcntl", "termios"):
            sys.modules.setdefault(m, types.ModuleType(m))
    snap = load("snap_t", "snapcast/audiopitx_snapcast.py")
    fs, blk = 96000, 1920
    for f, limit in ((997.0, -128), (9973.0, -90)):
        for k in (1, -1):
            src = sine(f, fs, 6 * blk, 0.5, 8388607)
            parts = [src[o:o + blk * 8] for o in range(0, len(src), blk * 8)]
            parts[2] = snap.slide_frame(parts[2], 2, k)
            y = ints("i", b"".join(parts))
            a = ints("i", src)
            check(f"Snapcast, {f:.0f} Hz, trame {'perdue' if k > 0 else 'gagnée'} : longueur, reste au bit près",
                  len(y) == 6 * blk - k and y[:2 * blk + 500] == a[:2 * blk + 500] and y[3 * blk:] == a[3 * blk + k:])
            # clic : énergie loin du son (deux octaves plus haut, ou plus bas), avant et après
            far = [f * 4.3, f * 7.7, f * 13.1] if f < 2000 else [f * 0.31, f * 2.2, f * 3.7]
            cut = a[:2 * blk + 960] + a[2 * blk + 960 + k:] if k > 0 else a[:2 * blk + 961] + a[2 * blk + 960:]
            now, was = (max(tone([v / 8388608 for v in z[blk:5 * blk]], g, fs) for g in far) for z in (y, cut))
            check("  pas de clic", now < limit and now < was - 15, f"{now:.0f} dBFS loin du son (trame ôtée d'un coup : {was:.0f})")
    short = bytes(range(80))
    check("Snapcast : bloc très court", len(snap.slide_frame(short, 2, 1)) == 72 and len(snap.slide_frame(short, 2, -1)) == 88)


# ---------------------------------------------------------------- Discord

def test_discord(force):
    if not shutil.which("ffmpeg"):
        check("Discord : ffmpeg absent, essai sauté", not force)
        return
    d = types.ModuleType("discord")                                      # le plugin seul, sans ses modules
    d.AudioSource, d.Client = object, object
    sys.modules["discord"] = d
    try:
        import audioop                                                   # noqa: F401 (retiré de Python 3.13)
    except ImportError:
        sys.modules["audioop"] = types.ModuleType("audioop")
        sys.modules["audioop"].error = ValueError
    m = load("discord_t", "plugins/discord/main.py")
    Pkt = types.SimpleNamespace

    def run(f, fs, secs=1.0):
        st, got = m.Stream(), bytearray()
        st.push = got.extend
        st.active = True
        src = sine(f, fs, int(fs * secs), 0.5, 8388607, 8)
        for o in range(0, len(src), fs // 100 * 8):
            st.feed(Pkt(rate=fs, bits=32, ch=2, pcm=src[o:o + fs // 100 * 8]))
        st.conv.p.stdin.close()                                          # fin du son : tout ce qui reste sort
        st.conv.p.wait(10)
        st.conv.th.join(5)
        st.end()
        return [v / 32768 for v in ints("h", bytes(got))]

    for fs in (96000, 44100):
        for f in (1000, 15000, 20000):
            x = run(f, fs)
            lv = tone(x[9600:33600], f, 48000)
            check(f"Discord, {fs} Hz : {f} Hz gardé", abs(lv + 6.02) < 0.1 and abs(len(x) - 48000) < 100, f"{lv:.2f} dBFS, {len(x)} trames")
    for f, g in ((26000, 22000), (30000, 18000), (38000, 10000)):
        lv = tone(run(f, 96000)[9600:33600], g, 48000)
        check(f"Discord : ultrason de {f} Hz pas replié à {g} Hz", lv < -100, f"{lv:.0f} dBFS")


test_16bits()
test_snapcast()
test_discord("-f" in sys.argv)
print(f"\n{FAILS} échec(s)" if FAILS else "\nTout est bon.")
sys.exit(FAILS != 0)
