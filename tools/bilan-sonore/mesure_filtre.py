"""Mesure du filtre résonant en conditions réelles, sur le disque de signaux de test (pistes « Réponse en
fréquence », sinus de 20 Hz à 19 kHz) : écart entre le niveau d'entrée et le niveau de sortie du moteur audio,
comparé à la réponse théorique du filtre.

Usage, sur le Pi, pendant que le disque tourne (plugin « Filtre résonant » activé, égaliseurs en bypass, gain
d'entrée à 0) :
    python3 mesure_filtre.py [DUREE_S]        disque v1 (défaut 470 : un tour de 7 min 40 s)
    python3 mesure_filtre.py --v2 [DUREE_S]   disque v2 (paliers de 6 s ; défaut 1130 : deux tours de 9 min 25 s)

Le script fait tourner quatre réglages du filtre, 3 s chacun (1,5 s avec le disque v2), pendant toute la durée, et relève toutes les 0,25 s
les niveaux RMS d'entrée et de sortie publiés par le moteur, ainsi que la fréquence du signal (lue dans le flux
commun). À la fin : tableau mesure / théorie par réglage et par fréquence, et réglage du filtre d'avant remis.
Python 3 et numpy (paquet python3-numpy), lecteur du flux commun (/opt/audiopitx-plugins/lib/audiopitx_bus.py).
"""
import json
import math
import sys
import time
import urllib.request

import numpy as np

sys.path.insert(0, "/opt/audiopitx-plugins/lib")
import audiopitx_bus as bus  # noqa: E402

LEVEL = "/dev/shm/audiopitx-level"
TONES = (20, 31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 12500, 16000, 18000, 19000)
QMAX = 12.0
CONFIGS = [
    ("passe-bas 12 dB 1 kHz, résonance 0 %", dict(flt_type=0, flt_slope=0, flt_freq=1000, flt_res=0, flt_gain=0)),
    ("passe-haut 24 dB 1 kHz, résonance 50 %, -12 dB", dict(flt_type=1, flt_slope=1, flt_freq=1000, flt_res=50, flt_gain=-12)),
    ("passe-bande 12 dB 2 kHz, résonance 50 %", dict(flt_type=2, flt_slope=0, flt_freq=2000, flt_res=50, flt_gain=0)),
    ("passe-bas 24 dB 4 kHz, résonance 100 %, -24 dB", dict(flt_type=0, flt_slope=1, flt_freq=4000, flt_res=100, flt_gain=-24)),
]
SLOT, SETTLE = 3.0, 1.2           # durée de chaque réglage ; relevés ignorés après un changement (filtre établi)
SLOT2, SETTLE2 = 1.5, 0.5         # disque v2 (paliers de 6 s) : les quatre réglages passent sur chaque palier
KEYS = ("flt_bypass", "flt_type", "flt_slope", "flt_freq", "flt_res", "flt_gain")


def api(path, body=None):
    req = urllib.request.Request("http://127.0.0.1" + path, data=json.dumps(body).encode() if body else None,
                                 headers={"X-AudioPiTx": "1", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.load(r)


def qs(t, slope, r):
    x = r / 100.0
    if t != 2 and slope:
        return [0.5411961, 1.306563 * (QMAX / 1.306563) ** x]
    q = math.sqrt(0.5) * (QMAX / math.sqrt(0.5)) ** x
    return [q, q] if slope else [q]


def theory(c, f, fs):
    """Réponse théorique (dB) : filtres du « Audio EQ Cookbook », comme le moteur."""
    db = c["flt_gain"]
    w0 = 2 * math.pi * min(c["flt_freq"], 0.45 * fs) / fs
    cw, z = math.cos(w0), np.exp(-1j * 2 * math.pi * f / fs)
    for q in qs(c["flt_type"], c["flt_slope"], c["flt_res"]):
        al = math.sin(w0) / (2 * q)
        b = [(1 - cw) / 2, 1 - cw, (1 - cw) / 2] if c["flt_type"] == 0 else \
            [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2] if c["flt_type"] == 1 else [al, 0, -al]
        a = [1 + al, -2 * cw, 1 - al]
        h = (b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)
        db += 20 * math.log10(abs(h))
    return db


def main():
    global SLOT, SETTLE
    v2 = "--v2" in sys.argv
    args = [a for a in sys.argv[1:] if a != "--v2"]
    if v2:
        SLOT, SETTLE = SLOT2, SETTLE2
    dur = float(args[0]) if args else (1130 if v2 else 470)
    before = {k: v for k, v in api("/api/eq").items() if k in KEYS}
    if not api("/api/eq").get("flt_on"):
        sys.exit("Plugin « Filtre résonant » non activé")
    rd = bus.Reader()
    rows, t0, cur, t_set = [], time.monotonic(), -1, 0.0
    try:
        while time.monotonic() - t0 < dur:
            now = time.monotonic()
            k = int((now - t0) // SLOT) % len(CONFIGS)
            if k != cur:
                cur, t_set = k, now
                api("/api/eq", dict(CONFIGS[k][1], flt_bypass=0))
            blk = rd.read(secs=0.1, timeout=1)
            rd.skip_to_live()
            if not blk:
                continue
            x = np.frombuffer(blk.data, dtype="<i4").reshape(-1, 2)[:, 0].astype(np.float64)
            sp = np.abs(np.fft.rfft(x * np.hanning(len(x))))
            i = int(np.argmax(sp[1:])) + 1
            if 1 < i < len(sp) - 1:                   # sommet interpolé (parabole sur le logarithme)
                a, b, c = np.log(sp[i - 1:i + 2] + 1e-9)
                i += 0.5 * (a - c) / (a - 2 * b + c)
            freq = i * blk.rate / len(x)
            lv = json.load(open(LEVEL))
            if now - t_set >= SETTLE:
                rows.append((k, freq, lv["in"][0][1], lv["in"][1][1], lv["out"][0][1], lv["out"][1][1], blk.rate))
            time.sleep(0.15)
    finally:
        api("/api/eq", before)
    print(f"{len(rows)} relevés en {dur:.0f} s ; réglage d'avant remis : {before}")
    worst = 0.0
    for k, (name, c) in enumerate(CONFIGS):
        print(f"\n{name}")
        print("   fréquence   mesure    théorie   écart   (relevés)")
        for f in TONES:
            sel = [r for r in rows if r[0] == k and abs(r[1] - f) < 0.03 * f + 1 and r[2] > -30]
            if len(sel) < 3:
                continue
            d = [((r[4] - r[2]) + (r[5] - r[3])) / 2 for r in sel]
            m, th = float(np.median(d)), theory(c, f, sel[0][6])
            floor = max(r[2] for r in sel) - 65          # sortie sous -78 dBFS environ : bruit du préampli
            mark = "" if th > floor else "  (sous le bruit)"
            if not mark:
                worst = max(worst, abs(m - th))
            print(f"   {f:>8g} Hz {m:+8.2f} {th:+9.2f} {m - th:+7.2f}   ({len(sel)}){mark}")
    print(f"\nPlus grand écart à la théorie (hors bruit) : {worst:.2f} dB")


if __name__ == "__main__":
    main()
