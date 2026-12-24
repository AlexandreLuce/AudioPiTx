"""Recale une capture du disque de test (generer_bilan.py) sur le fichier d'origine, par ses repères de synchro.

Usage : python recaler.py CAPTURE.wav [PLAN.tsv]
Pour chaque repère trouvé (début ou fin du disque, à chaque tour) : sa position dans la capture à une fraction
d'échantillon près, voie par voie, avec la polarité, l'ordre des voies et le décalage entre elles (trame I2S décalée :
voie droite en avance d'un échantillon). Avec les deux repères d'un même tour : l'écart d'horloge entre le lecteur et
l'ADC. Avec le plan (PLAN.tsv de generer_bilan.py) : l'heure de chaque plage dans la capture, tour par tour.

WAV PCM 16, 24 ou 32 bits, de toute fréquence (ex. capture_flux.py : 96 kHz, 32 bits). Lu par morceaux : une capture
de 20 min tient dans quelques dizaines de Mo de mémoire, sur le Pi comme sur un PC. Il faut numpy.
"""
import os, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generer_bilan as gb  # noqa: E402
from wavio import open_wav  # noqa: E402

# Place des repères dans le fichier, en trames à 44,1 kHz (generer_bilan.py : repère du début à 22 s, après le
# silence ; celui de la fin à 810,4025 s, avant le dernier silence).
MARK0 = 970200
MARK_GAP = 35738752 - 970200
CHUNK_S = 20.0
DEC = 8                              # recherche grossière à fs / 8, puis affinage à pleine fréquence
THRESH = 0.35                        # corrélation normalisée minimale


def read_chunks(path, secs):
    """(trame de départ, bloc float (n, 2)) ; recouvrement de 1,5 s entre blocs."""
    with open_wav(path) as w:
        fs, ch, sw, total = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        step, over = int(secs * fs), int(1.5 * fs)
        pos, carry = 0, None
        while pos < total:
            raw = w.readframes(step)
            if not raw:
                break
            if sw == 3:
                b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
                v = (b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)) << 8 >> 8
                x = v.astype(np.float64) / 8388608.0
            elif sw == 4:
                x = np.frombuffer(raw, "<i4").astype(np.float64) / 2147483648.0
            else:
                x = np.frombuffer(raw, "<i2").astype(np.float64) / 32768.0
            x = x.reshape(-1, ch)[:, :2]
            start = pos - (0 if carry is None else len(carry))
            blk = x if carry is None else np.concatenate([carry, x])
            yield fs, total, start, blk
            carry = blk[-over:]
            pos += len(x)


def resample(x, fs):
    """Repère (44,1 kHz) à la fréquence de la capture, par la FFT (bande limitée à 16 kHz : sans perte)."""
    n = int(round(len(x) * fs / gb.SR))
    return np.fft.irfft(np.fft.rfft(x, axis=0), n, axis=0) * n / len(x)


def decimate(x):
    n = len(x) // DEC * DEC
    return x[:n].reshape(-1, DEC, *x.shape[1:]).mean(axis=1)


def ncc(x, t):
    """Corrélation normalisée de x (1 voie) avec t, pour chaque décalage (valeurs entre -1 et 1)."""
    n = 1 << int(np.ceil(np.log2(len(x) + len(t))))
    c = np.fft.irfft(np.fft.rfft(x, n) * np.conj(np.fft.rfft(t, n)), n)[:len(x) - len(t) + 1]
    e = np.concatenate([[0.0], np.cumsum(x * x)])
    loc = e[len(t):] - e[:-len(t)]
    return c / (np.sqrt(np.maximum(loc, 1e-30)) * np.linalg.norm(t))


def peak(c, i):
    """Sommet parabolique autour de i : (position fractionnaire, valeur)."""
    if 0 < i < len(c) - 1:
        a, b, d = c[i - 1], c[i], c[i + 1]
        den = a - 2 * b + d
        if den:
            off = 0.5 * (a - d) / den
            return i + off, b - 0.25 * (a - d) * off
    return float(i), c[i]


def find(path):
    tm = {k: gb.marker(k == "fin") for k in ("début", "fin")}
    hits, fs, T = [], None, None
    for fs, total, start, blk in read_chunks(path, CHUNK_S):
        if T is None:
            T = {k: resample(v, fs) for k, v in tm.items()}
        m = decimate(blk)
        for k, t in T.items():
            td = decimate(t)
            if len(m) <= len(td):
                continue
            # chaque voie de la capture contre chaque voie du repère : voies inversées ou à l'envers comprises
            c = np.max([np.abs(ncc(m[:, i], td[:, j])) for i in (0, 1) for j in (0, 1)], axis=0)
            for i in np.flatnonzero(c > THRESH):
                if c[i] < c[max(0, i - 50):i + 51].max():
                    continue
                a = start + i * DEC                          # affinage, voie par voie, à pleine fréquence
                lo, hi = max(0, i * DEC - 4 * DEC), min(len(blk), i * DEC + len(t) + 4 * DEC)
                res = {}
                for ch in (0, 1):
                    best = None
                    for tc in (0, 1):
                        cc = ncc(blk[lo:hi, ch], t[:, tc])
                        j = int(np.argmax(np.abs(cc)))
                        p, v = peak(cc, j)
                        if best is None or abs(v) > abs(best[2]):
                            best = (tc, start + lo + p, v)
                    res[ch] = best
                hits.append((k, a, res))
    # un même repère vu dans deux blocs qui se recouvrent : garder le premier
    out = []
    for h in sorted(hits, key=lambda h: h[1]):
        if not out or h[1] - out[-1][1] > 2 * fs:
            out.append(h)
    return fs, out


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")         # titres du plan (−, →) sur une console Windows
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    fs, hits = find(sys.argv[1])
    if not hits:
        sys.exit("Aucun repère : ce n'est pas une capture de ce disque de test (ou le signal est trop faible ou trop "
                 "abîmé).")
    print(f"capture à {fs} Hz : {len(hits)} repère(s)")
    names = ("gauche", "droite")
    for k, a, res in hits:
        (tl, pl, vl), (tr, pr, vr) = res[0], res[1]
        order = "voies dans l'ordre" if (tl, tr) == (0, 1) else ("VOIES INVERSÉES" if (tl, tr) == (1, 0)
                                                                 else f"voies : {names[tl]} et {names[tr]}")
        pol = " ".join(f"{names[c]} {'+' if res[c][2] > 0 else 'INVERSÉE'}" for c in (0, 1))
        print(f"repère {k:5s} à {pl / fs:9.4f} s (trame {pl:.2f}) ; corrélation G {abs(vl):.3f}, D {abs(vr):.3f} ; "
              f"{order} ; polarité {pol} ; droite - gauche : {pr - pl:+.3f} trame(s)")
    laps = []
    for i, (k, a, res) in enumerate(hits):
        if k != "début":
            continue
        p0 = res[0][1]
        nxt = [h for h in hits[i + 1:] if h[0] == "fin"]
        if nxt and nxt[0][2][0][1] - p0 < 1.2 * MARK_GAP / gb.SR * fs:
            p1 = nxt[0][2][0][1]
            ratio = (p1 - p0) / (MARK_GAP / gb.SR * fs)
            print(f"tour à {p0 / fs:.3f} s : écart d'horloge {(1 / ratio - 1) * 1e6:+.2f} ppm "
                  f"(fréquence lue = vraie × (1 + écart), comme dans le wiki)")
        laps.append(p0 - MARK0 / gb.SR * fs)
    if len(sys.argv) > 2 and laps:
        rows = [l.rstrip("\n").split("\t") for l in open(sys.argv[2], encoding="utf-8") if l.strip()]
        for lap in laps:
            print(f"\ntour commencé à {lap / fs:.3f} s de la capture (plages au plan, à la seconde près) :")
            for r in rows:
                mm, ss = r[0].split(":")
                t = int(mm) * 60 + int(ss)
                print(f"  {lap / fs + t:9.1f} s  {r[1].strip():>5}  {r[2]}")


if __name__ == "__main__":
    main()
