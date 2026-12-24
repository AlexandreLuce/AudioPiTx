"""Analyse hors ligne d'une capture du disque de test (generer_bilan.py) : tout le bilan, plage par plage.

Usage : python analyser.py CAPTURE.wav [--ref CAPTURE_BYPASS.wav] [--json RESULTATS.json]
        python analyser.py --silence CAPTURE.wav [--json RESULTATS.json]
CAPTURE.wav : WAV PCM 16, 24 ou 32 bits, de toute fréquence (capture_flux.py, puis flac -d). Il faut au moins un tour
complet du disque, repères de début et de fin compris : sans repère de fin, l'écart d'horloge est pris nul.
Recalage par recaler.py : position de chaque plage à l'échantillon près, écart d'horloge, ordre des voies.

Mesures, à chaque tour :
- silence : bruit de fond (20 Hz – 20 kHz, pondéré A, toute la bande), dynamique, continu, ronflement, raies
  parasites, cohérence du bruit entre les voies ;
- sinus : niveau, gain, équilibre, linéarité, réponse en fréquence, THD (harmoniques 2 à 10, jusqu'à 0,45 fs, et
  jusqu'à 20 kHz seulement), THD+N ; sur les sinus d'une seule voie, diaphonie vers l'autre voie (sous le bruit) ;
- balayages : réponse en fréquence, écart de temps entre les voies, diaphonie selon la fréquence ;
- intermodulation SMPTE et CCIF, J-test (gigue), sinus long (horloge, pleurage), multiton (réponse, TD+N) ;
- impulsions : polarité, échos (temps, niveau, voie) ; salves de bruit rose : traîne (RT60) par octave.
Une valeur sous le bruit est donnée comme limite (« < »). Une harmonique ou une diaphonie qui tombe sur une raie
présente au silence (ronflement, parasite) est signalée (« * ») : la puissance de la raie est retirée de la sienne
(sans lien de phase, leurs puissances s'ajoutent). Valeur moins sûre, les parasites variant dans le temps.
--ref : capture d'un tour en bypass. Donne la réponse du moteur seul (filtre, égaliseurs) : rapport des balayages,
écart de niveau de chaque palier de fréquence ; la chaîne s'annule.
--json : tous les résultats dans un fichier.
--silence : capture sans le disque, entrée de la carte court-circuitée : bruit propre de la carte (mêmes mesures que
le silence du disque : bruit, pondéré A, dynamique, continu, ronflement, raies, cohérence ; 2 s écartées au début).
Il faut numpy et environ 2 Go de mémoire (le disque est recalculé) : sur le PC, pas sur le Pi.
"""
import json, math, os, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generer_bilan as gb  # noqa: E402
import recaler as rc  # noqa: E402
from wavio import open_wav  # noqa: E402

SR = gb.SR
LEAD, TAIL = 1.0, 0.5            # marge au début et à la fin de chaque plage (fondus, recalage)
H_MAX = 10                       # harmoniques 2 à 10
H_BAND = 0.45                    # harmoniques jusqu'à 0,45 fs (bande de l'ADC)
THIRDS = (20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000,
          2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000, 20000)
OCTAVES = (125, 250, 500, 1000, 2000, 4000, 8000)
SIDE = ("G", "D")


def db20(a):
    return 20 * math.log10(a) if a > 1e-15 else -300.0


def db10(p):
    return 10 * math.log10(p) if p > 1e-30 else -300.0


def exact_third(fc):
    """Centre exact d'un tiers d'octave (base 10 : 1 000 × 10^(k/10)) à partir de son nom (31,5 Hz…)."""
    return 1000 * 10 ** (round(10 * math.log10(fc / 1000)) / 10)


# ---------------------------------------------------------------------------------------------------- lecture

def decode(raw, sw):
    if sw == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        return ((b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)) << 8 >> 8) / 8388608.0
    if sw == 4:
        return np.frombuffer(raw, "<i4") / 2147483648.0
    return np.frombuffer(raw, "<i2") / 32768.0


class Capture:
    def __init__(self, path):
        self.path = path
        with open_wav(path) as w:
            self.fs, self.ch, self.sw, self.total = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        self.swap = False

    def read(self, start, n):
        """n trames à partir de start (arrondi) : (n, 2), voies remises dans l'ordre du fichier ; None hors capture."""
        start, n = int(round(start)), int(n)
        if start < 0 or n <= 0 or start + n > self.total:
            return None
        with open_wav(self.path) as w:
            w.setpos(start)
            x = decode(w.readframes(n), self.sw).reshape(-1, self.ch)[:, :2]
        return x[:, ::-1].copy() if self.swap else x


class Lap:
    """Un tour du disque dans la capture : trame du fichier -> trame de la capture."""

    def __init__(self, p0, ratio, fs, info):
        self.p0, self.ratio, self.fs, self.info = p0, ratio, fs, info
        self.k = fs / SR * ratio

    def pos(self, frame):
        return self.p0 + (frame - rc.MARK0) * self.k

    def freq(self, f):
        """Fréquence du fichier -> fréquence lue dans la capture (à sa fréquence nominale)."""
        return f / self.ratio


def layout():
    """Plages du disque : numéro, titre, contrôle, début et longueur (trames du fichier), signal d'origine gardé pour
    les mesures qui comparent au fichier."""
    gb.build()
    out, pos = [], 0
    for i, (title, read, x, check, exact) in enumerate(gb.SEQ):
        if i:
            pos += int(gb.GAP * SR)
        keep = check and check[0] in ("sweep", "bursts", "multitone", "jtest")
        out.append({"n": i + 1, "title": title, "check": check, "start": pos, "len": len(x),
                    "ref": x.copy() if keep else None})
        pos += len(x)
    gb.SEQ.clear()
    return out


def find_laps(cap):
    fs, hits = rc.find(cap.path)
    laps = []
    if not hits:
        return laps
    first = hits[0][2]
    cap.swap = (first[0][0], first[1][0]) == (1, 0)          # voies inversées dans la capture
    left = 1 if cap.swap else 0                               # voie de la capture qui porte la gauche du fichier
    gap = rc.MARK_GAP / SR * fs
    for i, (k, a, res) in enumerate(hits):
        if k != "début":
            continue
        p0 = res[left][1]
        nxt = [h for h in hits[i + 1:] if h[0] == "fin" and h[2][left][1] - p0 < 1.2 * gap]
        ratio = (nxt[0][2][left][1] - p0) / gap if nxt else None
        info = {"start_s": p0 / fs, "ratio_measured": ratio is not None,
                "clock_ppm": (1 / ratio - 1) * 1e6 if ratio else None,
                "order": "inversées" if cap.swap else "dans l'ordre",
                "polarity": ["+" if res[c][2] > 0 else "-" for c in (left, 1 - left)],
                "lr_offset": res[1 - left][1] - res[left][1]}
        laps.append(Lap(p0, ratio or 1.0, fs, info))
    return laps


def segment(cap, lap, tr, lead=LEAD, tail=TAIL):
    a = lap.pos(tr["start"]) + lead * cap.fs
    b = lap.pos(tr["start"] + tr["len"]) - tail * cap.fs
    return cap.read(a, b - a)


# ---------------------------------------------------------------------------------------------------- outils

def fit(x, freqs, fs, dc=True):
    """Moindres carrés : amplitudes complexes A·e^(jφ) des sinus aux fréquences données (temps 0 au début de x),
    et résidu. Équations normales calculées par blocs : peu de mémoire même pour des millions d'échantillons."""
    n, K = len(x), len(freqs)
    m = 2 * K + (1 if dc else 0)
    w = 2 * np.pi * np.asarray(freqs, float) / fs
    G, b = np.zeros((m, m)), np.zeros(m)
    step = 1 << 16

    def block(s):
        t = np.arange(s, min(n, s + step), dtype=float)
        ph = np.outer(t, w)
        M = np.empty((len(t), m))
        M[:, 0:2 * K:2] = np.cos(ph)
        M[:, 1:2 * K:2] = np.sin(ph)
        if dc:
            M[:, -1] = 1.0
        return M

    for s in range(0, n, step):
        M = block(s)
        G += M.T @ M
        b += M.T @ x[s:s + len(M)]
    c = np.linalg.solve(G, b)
    r = x.astype(float).copy()
    for s in range(0, n, step):
        M = block(s)
        r[s:s + len(M)] -= M @ c
    return c[0:2 * K:2] - 1j * c[1:2 * K:2], r


def refine(x, f, fs, it=3):
    """Fréquence exacte d'un sinus : écart de phase entre les deux moitiés du signal."""
    h = len(x) // 2
    for _ in range(it):
        a1, _ = fit(x[:h], [f], fs)
        a2, _ = fit(x[h:2 * h], [f], fs)
        d = np.angle(a2[0] / a1[0] * np.exp(-2j * np.pi * f * h / fs))
        f += d / (2 * np.pi * h / fs)
    return f


def refine_long(x, f, fs):
    """refine() sur des durées croissantes (1, 4, 16 s… puis tout) : sur un long signal, l'écart de phase entre ses
    deux moitiés n'est sans ambiguïté que si f est déjà connue à 1 / durée près ; ici, ±1 Hz suffit au départ."""
    n = int(fs)
    while n < len(x):
        f = refine(x[:n], f, fs, 2)
        n *= 4
    return refine(x, f, fs, 2)


def psd(x, fs, df=3.0):
    """Densité spectrale (Welch, Hann, moitiés recouvertes), une face : somme × df = puissance moyenne."""
    nper = 1 << int(round(math.log2(fs / df)))
    nper = min(nper, 1 << int(math.log2(len(x))))
    w = np.hanning(nper)
    step = nper // 2
    segs = max(1, (len(x) - nper) // step + 1)
    acc = 0.0
    for i in range(segs):
        X = np.fft.rfft(x[i * step:i * step + nper] * w)
        acc = acc + X.real ** 2 + X.imag ** 2
    return np.fft.rfftfreq(nper, 1 / fs), acc / segs * 2 / (fs * (w ** 2).sum())


def noise_amp(fp, S, f, n, fs):
    """Amplitude qu'un ajustement sur n échantillons trouverait dans le bruit seul, à la fréquence f."""
    k = int(np.searchsorted(fp, f))
    lo, hi = max(1, k - 10), min(len(S), k + 11)
    return math.sqrt(2 * float(np.median(S[lo:hi])) * fs / n)


def line_power(fp, S, f, half=3):
    """Puissance d'une raie dans une densité de Welch : somme des cases à ± half autour de f, moins le fond (médiane
    locale) ; et la puissance du fond dans ces cases. Tolère une petite dérive de la fréquence (secteur)."""
    df = fp[1] - fp[0]
    k = int(round(f / df))
    lo, hi = max(1, k - half), min(len(S), k + half + 1)
    bg = float(np.median(S[max(1, k - 60):min(len(S), k + 61)]))
    p = (float(S[lo:hi].sum()) - bg * (hi - lo)) * df
    return max(p, 0.0), bg * (hi - lo) * df


def a_weight(f):
    f2 = np.asarray(f, float) ** 2
    ra = 12194.0 ** 2 * f2 ** 2 / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2))
                                    * (f2 + 12194.0 ** 2))
    return ra * 10 ** (2.0 / 20)


def band_ms(x, fs, lo=20.0, hi=20000.0, weight=None):
    """Puissance moyenne (carré de la valeur efficace) de x entre lo et hi (FFT de tout le signal)."""
    X = np.fft.rfft(x - x.mean())
    f = np.fft.rfftfreq(len(x), 1 / fs)
    P = (X.real ** 2 + X.imag ** 2) * 2 / len(x) ** 2
    if weight is not None:
        P = P * weight(f) ** 2
    m = (f >= lo) & (f <= hi)
    return float(P[m].sum())


def limited(p, pn, ref):
    """Puissance p d'une raie, pn celle que donne le bruit seul : (dB par rapport à ref, sous le bruit ?)."""
    if p < 4 * pn:
        return db10(2 * pn / ref), True
    return db10((p - pn) / ref), False


def fmt(v, below=False, flag=False, n=1):
    if v is None:
        return "—"
    return ("< " if below else "") + f"{v:.{n}f}" + ("*" if flag else "")


# ---------------------------------------------------------------------------------------------------- mesures

class Silence:
    """Silence numérique du début : bruit, ronflement, raies ; sert aussi à repérer les raies qui tombent sur une
    harmonique ou sur la fréquence d'une mesure de diaphonie."""

    def __init__(self, x, fs):
        self.x, self.fs = x, fs
        self.F = [psd(x[:, c], fs, df=fs / (1 << 18)) for c in (0, 1)]       # cases de 0,37 Hz à 96 kHz

    def line(self, freqs, c, against):
        """Raie présente au silence près de ces fréquences (± 3 cases), au-dessus du fond et d'au moins 30 % de
        l'amplitude mesurée (against) ? Par la densité : une raie du secteur qui dérive un peu est vue quand même.
        Renvoie, pour chaque fréquence, (signalée ?, puissance de la raie à retirer de la mesure : a²)."""
        fp, S = self.F[c]
        out = []
        for f, a in zip(freqs, against):
            p, pn = line_power(fp, S, f)
            flag = bool(p > 2 * pn and math.sqrt(2 * p) > 0.3 * a)
            out.append((flag, 2 * p if flag else 0.0))
        return out

    def report(self):
        x, fs = self.x, self.fs
        out = {"ch": []}
        fp, S0 = self.F[0]
        best = None
        for m in (50, 60):
            sel = np.flatnonzero((fp > m - 0.6) & (fp < m + 0.6))
            if not len(sel):                                        # silence trop court pour la résolution
                continue
            k = int(sel[np.argmax(S0[sel])])
            if best is None or S0[k] > best[1]:
                a, b, c = np.log(S0[k - 1:k + 2] + 1e-40)
                d = a - 2 * b + c                                   # nul sur un silence numérique exact
                best = (fp[k] + (0.5 * (a - c) / d * (fp[1] - fp[0]) if d < 0 else 0.0), S0[k])
        fm = best[0] if best else 50.0
        out["mains_hz"] = fm
        for c in (0, 1):
            y = x[:, c]
            ms = band_ms(y, fs)
            hum = []
            for k in range(1, 7):
                p, pn = line_power(*self.F[c], k * fm)
                below = p <= 2 * pn                                  # amplitude crête : √(2 p)
                hum.append({"db": db10(2 * (2 * pn if below else p)), "below": below})
            fp, S = psd(y, fs, df=fs / 65536)
            med = np.median(np.lib.stride_tricks.sliding_window_view(np.pad(S, 64, mode="edge"), 129), axis=1)
            cand = np.flatnonzero((S > 20 * med) & (fp > 20) & (fp < H_BAND * fs))
            peaks = [i for i in cand if S[i] >= S[max(0, i - 3):i + 4].max()]
            peaks = sorted(peaks, key=lambda i: -S[i])[:12]
            spurs = []
            for i in sorted(peaks):
                fr = fp[i]
                if 0 < i < len(S) - 1:
                    a, b, cc = np.log(S[i - 1:i + 2])
                    fr += 0.5 * (a - cc) / (a - 2 * b + cc) * (fp[1] - fp[0])
                fr = refine_long(y, fr, fs)
                p, _ = line_power(*self.F[c], fr)                   # par la densité : une raie qui erre compte entière
                spurs.append((fr, db10(2 * p), min(abs(fr - k * fm) for k in range(1, 400)) < 1.0))
            out["ch"].append({"rms": db10(ms), "rms_a": db10(band_ms(y, fs, weight=a_weight)),
                              "rms_full": db10(band_ms(y, fs, 1.0, fs / 2)), "dc": db20(abs(float(y.mean()))),
                              "hum": hum, "spurs": spurs,
                              "dr": -3.01 - db10(ms), "dr_a": -3.01 - db10(band_ms(y, fs, weight=a_weight))})
        # cohérence du bruit entre voies, de 2 à 20 kHz
        nper = 1 << 14
        w = np.hanning(nper)
        sxx = syy = sxy = 0
        for i in range(0, len(x) - nper, nper // 2):
            A = np.fft.rfft(x[i:i + nper, 0] * w)
            B = np.fft.rfft(x[i:i + nper, 1] * w)
            sxx, syy, sxy = sxx + np.abs(A) ** 2, syy + np.abs(B) ** 2, sxy + A * np.conj(B)
        ff = np.fft.rfftfreq(nper, 1 / fs)
        m = (ff >= 2000) & (ff <= 20000)
        out["coherence_2_20k"] = float(np.mean(np.abs(sxy[m]) ** 2 / (sxx[m] * syy[m])))
        return out


def sine(cap, lap, tr, sil):
    """Sinus : niveau, THD, THD+N sur chaque voie alimentée ; diaphonie sur une voie muette."""
    fs = cap.fs
    f_file, lv = tr["check"][1], tr["check"][2:4]
    x = segment(cap, lap, tr)
    if x is None:
        return None
    driven = [c for c in (0, 1) if lv[c] is not None]
    f0 = refine(x[:, driven[0]], lap.freq(f_file), fs)
    out = {"f": f_file, "f_meas": f0, "nominal": list(lv), "ch": [None, None]}
    for c in driven:
        hs = [1] + [h for h in range(2, H_MAX + 1) if h * f0 < H_BAND * fs]          # le fondamental toujours
        amp, r = fit(x[:, c], [h * f0 for h in hs], fs)
        fp, S = psd(r, fs)
        n = len(r)
        A = np.abs(amp)
        An = np.array([noise_amp(fp, S, h * f0, n, fs) for h in hs])
        sl = [(False, 0.0)] + sil.line([h * f0 for h in hs[1:]], c, A[1:])
        flags = [f for f, _ in sl]
        P = np.array([max(A[i] ** 2 - sl[i][1], 0.0) for i in range(len(hs))])   # moins la raie du silence
        A1 = A[0]
        harm = []
        for i, h in enumerate(hs[1:], 1):
            v, below = limited(P[i], An[i] ** 2, A1 ** 2)
            harm.append({"h": h, "db": v, "below": below, "spur": flags[i]})

        def thd(lim_f):
            idx = [i for i, h in enumerate(hs[1:], 1) if h * f0 <= lim_f]
            if not idx:
                return None, False
            p = sum(P[i] for i in idx)
            pn = sum(An[i] ** 2 for i in idx)
            return limited(p, pn, A1 ** 2)
        a1, r1 = fit(x[:, c], [f0], fs)
        thdn = db10(band_ms(r1, fs) / (A1 ** 2 / 2))
        t_all, t_all_b = thd(H_BAND * fs)
        t20, t20_b = thd(20000.0)
        out["ch"][c] = {"level": db20(A1), "gain": db20(A1) - lv[c], "phase": float(np.angle(amp[0])),
                        "thd": t_all, "thd_below": t_all_b, "thd20": t20, "thd20_below": t20_b, "thdn": thdn,
                        "harm": harm, "spur_corrected": [h["h"] for h in harm if h["spur"]]}
    for c in (0, 1):
        if lv[c] is None:
            d = driven[0]
            a, r = fit(x[:, c], [f0], fs)
            fp, S = psd(r, fs)
            an = noise_amp(fp, S, f0, len(r), fs)
            A1 = 10 ** (out["ch"][d]["level"] / 20)
            spur, ps = sil.line([f0], c, [abs(a[0])])[0]
            v, below = limited(max(abs(a[0]) ** 2 - ps, 0.0), an ** 2, A1 ** 2)
            out["xt"] = {"from": SIDE[d], "to": SIDE[c], "db": v, "below": below, "spur": spur,
                         "phase_deg": math.degrees(float(np.angle(a[0]))) - math.degrees(out["ch"][d]["phase"])}
    if len(driven) == 2:
        out["corr"] = float(np.corrcoef(x[:, 0], x[:, 1])[0, 1])
    return out


IR_LEAD = 0.25                   # fenêtre de la réponse impulsionnelle : 0,25 s avant le pic (le grave s'y étale)


def sweep_ir(cap, lap, tr):
    """Réponse impulsionnelle de la chaîne par déconvolution du balayage (filtre inverse limité à sa bande).
    Renvoie (h (N, 2), indice où le son direct est attendu, h_ref (N,)) ; h_ref : la même déconvolution du balayage
    du fichier lui-même, qui sert d'étalon (bords de bande, fondus, fenêtre)."""
    fs = cap.fs
    ref = tr["ref"]
    src = ref[:, 0] if np.any(ref[:, 0]) else ref[:, 1]
    nout = int(round(len(src) * fs / SR * lap.ratio))
    r = np.fft.irfft(np.fft.rfft(src), nout) * nout / len(src)
    pre = int(0.5 * fs)
    y = cap.read(lap.pos(tr["start"]) - pre, nout + pre + int(0.5 * fs))
    if y is None:
        return None, None, None
    N = 1 << int(math.ceil(math.log2(len(y) + nout)))
    R = np.fft.rfft(r, N)
    f = np.fft.rfftfreq(N, 1 / fs)
    f1, f2 = tr["check"][1], tr["check"][2]
    g = np.clip((f - f1) / (0.2 * f1), 0, 1) * np.clip((f2 - f) / (0.05 * f2), 0, 1)
    g = 0.5 - 0.5 * np.cos(np.pi * g)
    inv = np.where(g > 0, g * np.conj(R) / np.maximum(np.abs(R) ** 2, 1e-30), 0)
    h = np.fft.irfft(np.fft.rfft(y, N, axis=0) * inv[:, None], N, axis=0)
    rr = np.zeros(N)
    rr[pre:pre + nout] = r
    h_ref = np.fft.irfft(np.fft.rfft(rr) * inv, N)
    return h, pre, h_ref


def ir_spec(h, pk, W, fs, lead=IR_LEAD):
    """Spectre d'une fenêtre de la réponse impulsionnelle autour du pic pk : de lead s avant à W s après, fondu
    d'entrée sur 80 % de lead, de sortie sur 40 % de W."""
    a, n = pk - int(lead * fs), int((lead + W) * fs)
    s = h[a:a + n].copy()
    fi, fo = int(0.8 * lead * fs), int(0.4 * W * fs)
    shape = (-1,) + (1,) * (s.ndim - 1)
    s[:fi] *= (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, fi))).reshape(shape)
    s[-fo:] *= (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, fo))).reshape(shape)
    nfft = 1 << int(math.ceil(math.log2(4 * n)))
    return np.fft.rfftfreq(nfft, 1 / fs), np.fft.rfft(s, nfft, axis=0)


def bands(f, P, centres=THIRDS, width=1 / 3):
    """Moyenne de P (|H|²) sur chaque bande autour des centres donnés."""
    out = []
    for fc in centres:
        e = exact_third(fc)
        m = (f >= e * 2 ** (-width / 2)) & (f < e * 2 ** (width / 2))
        out.append(float(P[m].mean()) if m.any() else float("nan"))
    return np.array(out)


def sweeps(cap, lap, trs):
    """Balayage deux voies : réponse et écart de temps ; balayages d'une voie : diaphonie selon la fréquence."""
    fs = cap.fs
    out = {"centres": list(THIRDS)}
    for tr in trs:
        where = tr["check"][5]
        h, pre, h_ref = sweep_ir(cap, lap, tr)
        if h is None:
            continue
        c = 1 if where == "D" else 0
        lo, hi = max(0, pre - int(0.02 * fs)), pre + int(0.2 * fs)
        pk = lo + int(np.argmax(np.abs(h[lo:hi, c])))
        f, H = ir_spec(h, pk, 0.5, fs)
        P = np.abs(H) ** 2
        if where == "G et D":
            _, Hr = ir_spec(h_ref, pre + int(np.argmax(np.abs(h_ref[pre:pre + int(0.01 * fs)]))), 0.5, fs)
            cal = bands(f, np.abs(Hr) ** 2)
            b = [bands(f, P[:, k]) / cal for k in (0, 1)]
            k1 = THIRDS.index(1000)
            out["response"] = [list(10 * np.log10(b[k] / b[k][k1])) for k in (0, 1)]
            out["polarity"] = ["+" if h[pk, k] > 0 else "-" for k in (0, 1)]
            m = (f >= 1000) & (f <= 10000)
            ph = np.unwrap(np.angle(H[m, 1] / H[m, 0]))
            slope = np.polyfit(f[m], ph, 1)[0]
            out["delay_us"] = -slope / (2 * np.pi) * 1e6           # droite par rapport à gauche
            fw, Hw = ir_spec(h, pk, 1.0, fs)
            out["_H1s"] = (fw, Hw)
        else:
            o = 1 - c
            _, Hn = ir_spec(h, pk + int(2.5 * fs), 0.5, fs)
            Pd, Po, Pn = bands(f, P[:, c]), bands(f, P[:, o]), bands(f, np.abs(Hn[:, o]) ** 2)
            xt = [limited(Po[i], Pn[i], Pd[i]) for i in range(len(THIRDS))]
            out["xt_" + SIDE[c]] = [{"db": v, "below": b} for v, b in xt]
    return out


def lines(cap, lap, tr, freqs_file):
    """Amplitudes (dBFS) et bruit des raies données, sur les deux voies."""
    x = segment(cap, lap, tr)
    if x is None:
        return None
    fr = [lap.freq(f) for f in freqs_file]
    out = []
    for c in (0, 1):
        a, r = fit(x[:, c], fr, cap.fs)
        fp, S = psd(r, cap.fs)
        an = [noise_amp(fp, S, f, len(r), cap.fs) for f in fr]
        out.append((np.abs(a), np.array(an), r))
    return out


def imd(cap, lap, tr):
    kind = tr["check"][0]
    if kind == "peak":                                            # SMPTE : 60 Hz + 7 kHz
        fl, fh = 60.0, 7000.0
        fq = [fh] + [fh + s * k * fl for k in (1, 2, 3) for s in (-1, 1)]
    else:                                                         # CCIF : 19 + 20 kHz
        f1, f2 = tr["check"][1], tr["check"][2]
        named = [("f1", f1), ("f2", f2), ("d2", f2 - f1), ("d3_bas", 2 * f1 - f2), ("d3_haut", 2 * f2 - f1),
                 ("d5_bas", 3 * f1 - 2 * f2), ("d2_2k", 2 * (f2 - f1))]
        named = [(k, f) for k, f in named if f < H_BAND * cap.fs]
        fq = [f for k, f in named]
    L = lines(cap, lap, tr, fq)
    if L is None:
        return None
    out = []
    for A, An, _ in L:
        if kind == "peak":
            p = sum(A[i] ** 2 for i in range(1, 7))
            pn = sum(An[i] ** 2 for i in range(1, 7))
            v, b = limited(p, pn, A[0] ** 2)
            out.append({"imd": v, "below": b, "pct": 100 * 10 ** (v / 20)})
        else:
            d = {}
            for i, (name, _) in enumerate(named):
                if name not in ("f1", "f2"):
                    v, b = limited(A[i] ** 2, An[i] ** 2, A[0] ** 2)
                    d[name] = {"db": v, "below": b}
            d["level_f1"] = db20(A[0])
            out.append(d)
    return out


def jtest(cap, lap, tr):
    """Raies de part et d'autre de 11 025 Hz. Le carré de 1 LSB du signal a lui-même des harmoniques impaires
    sur fc ± k·fm (k impair, vers −120 dBc) : chaque raie est comparée à celle du fichier, seule une raie d'au
    moins 6 dB plus forte que celle du disque compte comme gigue."""
    fc, fm = 11025.0, 11025.0 / 48
    fq = [fc] + [fc + s * k * fm for k in range(1, 13) for s in (-1, 1)]
    L = lines(cap, lap, tr, fq)
    if L is None:
        return None
    ref = tr["ref"][int(LEAD * SR):len(tr["ref"]) - int(TAIL * SR), 0]
    ar, _ = fit(ref, fq, SR)
    disc = [db20(abs(ar[i]) / abs(ar[0])) for i in range(len(fq))]
    out = []
    fcap = lap.freq(fc)
    for A, An, _ in L:
        sb = []
        for i in range(1, len(fq)):
            v, b = limited(A[i] ** 2, An[i] ** 2, A[0] ** 2)
            sb.append({"f": fq[i], "db": v, "below": b, "disc": disc[i], "excess": not b and v > disc[i] + 6})
        meas = [s for s in sb if s["excess"]]
        worst = max(meas or sb, key=lambda s: s["db"])
        jit = 10 ** (worst["db"] / 20) / (math.pi * fcap) * 1e12
        out.append({"carrier": db20(A[0]), "worst": worst, "jitter_ps": jit, "below": not meas,
                    "disc_worst": max(disc[1:])})
    return out


def long_sine(cap, lap, tr):
    x = segment(cap, lap, tr)
    if x is None:
        return None
    fs = cap.fs
    f0 = refine(x[:, 0], lap.freq(tr["check"][1]), fs, 4)
    out = {"clock_ppm": (f0 / tr["check"][1] - 1) * 1e6}       # fréquence lue = vraie × (1 + écart)
    nb = int(0.1 * fs)
    ph = []
    for s in range(0, len(x) - nb, nb):
        a, _ = fit(x[s:s + nb, 0], [f0], fs)
        ph.append(float(np.angle(a[0])) + 2 * np.pi * f0 * s / fs)
    d = np.angle(np.exp(1j * np.diff(ph)))                       # écart de phase d'un bloc au suivant
    dev = d / (2 * np.pi * nb / fs) / f0 * 1e6                   # écart de fréquence, ppm
    dev -= dev.mean()
    out["wow_rms_ppm"] = float(np.sqrt(np.mean(dev ** 2)))
    out["wow_peak_ppm"] = float(np.max(np.abs(dev)))
    return out


def multitone(cap, lap, tr):
    fs = cap.fs
    N = tr["check"][1]
    ref = tr["ref"][:, 0]
    X = np.fft.rfft(ref[N:2 * N])                                 # une période entière, hors du fondu d'entrée
    bins = np.flatnonzero(np.abs(X) > 1e-3 * np.abs(X).max())
    fq = list(bins * SR / N)
    L = lines(cap, lap, tr, fq)
    if L is None:
        return None
    aref = np.abs(X[bins]) * 2 / N
    k1 = int(np.argmin(np.abs(np.array(fq) - 1000)))
    out = {"freqs": fq, "ch": []}
    for A, An, r in L:
        resp = 20 * np.log10(A / aref)
        tdn = db10(band_ms(r, fs) / float(np.sum(A ** 2) / 2))
        out["ch"].append({"response": list(resp - resp[k1]), "tdn": tdn})
    return out


def impulses(cap, lap, tr):
    """Impulsions : son direct (niveau, polarité), puis chaque écho au-dessus du bruit (temps, niveau, voie)."""
    fs = cap.fs
    at, every = tr["check"][1], tr["check"][2]
    p44 = np.zeros(8192)
    p = gb.impulse()
    p44[4096 - gb.IMP_HALF:4096 + gb.IMP_HALF + 1] = p
    n2 = int(round(8192 * fs / SR * lap.ratio))
    pc = np.fft.irfft(np.fft.rfft(p44), n2) * n2 / 8192
    ctr = int(round(4096 * n2 / 8192))
    half = int(round((gb.IMP_HALF + 40) * fs / SR))
    pk = pc[ctr - half:ctr + half + 1]
    out = []
    for k, ch in enumerate((0, 1, 0, 1)):
        centre = lap.pos(tr["start"] + int(at * SR) + int(k * every * SR))
        a0 = int(round(centre - 0.5 * fs))
        y = cap.read(a0, int(5.9 * fs))
        if y is None:
            continue
        N = 1 << int(math.ceil(math.log2(len(y) + len(pk))))
        f = np.fft.rfftfreq(N, 1 / fs)
        # filtre adapté passe-haut (300 Hz) : la traîne du passe-haut de la chaîne et le ronflement ne passent pas
        hp = np.clip(np.log2(np.maximum(f, 1.0) / 150.0), 0, 1)
        Pk = np.fft.rfft(pk, N)
        F = np.conj(Pk) * (0.5 - 0.5 * np.cos(np.pi * hp))
        e = float(np.fft.irfft(Pk * F, N)[0])                       # sortie du filtre pour l'impulsion seule
        Z = [np.fft.rfft(y[:, c], N) * F / e for c in (0, 1)]
        ah = [np.fft.irfft(z, N)[:len(y) - len(pk) + 1] for z in Z]
        exp_i = int(round(centre - a0)) - half
        w = int(0.02 * fs)
        i0 = exp_i - w + int(np.argmax(np.abs(ah[ch][exp_i - w:exp_i + w])))
        kk = np.arange(len(Z[0]))
        wk = np.full(len(kk), 2.0)
        wk[0] = wk[-1] = 1.0

        def peak(c, i):
            """Valeur crête entre deux échantillons : sortie du filtre recalculée à des retards fractionnaires
            (interpolation exacte du signal à bande limitée), sur une grille de 0,1 échantillon."""
            ts = i + np.linspace(-0.6, 0.6, 13)
            v = np.array([float(np.sum(wk * (Z[c] * np.exp(2j * np.pi * kk * t / N)).real) / N) for t in ts])
            j = int(np.argmax(np.abs(v)))
            if 0 < j < len(v) - 1:
                a, b, cc = v[j - 1], v[j], v[j + 1]
                den = a - 2 * b + cc
                return b - (a - cc) ** 2 / (8 * den) if den != 0 else b
            return v[j]
        d = peak(ch, i0)
        echoes = []
        g = int(0.001 * fs)
        for c in (0, 1):
            v = np.abs(ah[c])
            sig = float(np.std(ah[c][:int(0.4 * fs)]))
            thr = max(6 * sig, abs(d) * 10 ** (-80 / 20))
            for i in np.flatnonzero(v > thr):
                if abs(i - i0) < 3 * g or v[i] < v[max(0, i - g):i + g + 1].max():
                    continue
                # un écho ressort de son voisinage (± 5 ms) : pas une ondulation de la traîne du son direct
                if v[i] < 4 * float(np.median(v[max(0, i - 5 * g):i + 5 * g + 1])) + 3 * sig:
                    continue
                a = peak(c, i)
                echoes.append({"ms": (i - i0) / fs * 1000, "db": db20(abs(a) / abs(d)), "ch": SIDE[c],
                               "sign": "+" if a * d > 0 else "-"})
        echoes.sort(key=lambda q: q["ms"])
        out.append({"ch": SIDE[ch], "gain": db20(abs(d)), "polarity": "+" if d > 0 else "-",
                    "echoes": echoes[:12], "n_echoes": len(echoes),
                    "floor_db": db20(6 * sig / abs(d))})
    return out


def rt60(cap, lap, tr):
    """Salves de bruit rose : décroissance après chaque salve, par octave (moyenne des cinq), RT60 par la pente
    entre −5 et −25 dB (ou −15 dB si le bruit de fond est trop proche). La même mesure sur le fichier donne la
    limite : la décroissance propre au filtre d'octave."""
    fs = cap.fs
    nb, on, off = tr["check"][1], tr["check"][2], tr["check"][3]
    a = lap.pos(tr["start"])
    x = cap.read(a, lap.pos(tr["start"] + tr["len"]) - a)
    if x is None:
        return None
    ends = [(k * (on + off) + on) for k in range(nb)]

    def curve(sig, rate, k_scale, fc):
        Y = np.fft.rfft(sig, axis=0)
        f = np.fft.rfftfreq(len(sig), 1 / rate)
        lg = np.log2(np.maximum(f, 1e-9) / fc)
        g = np.where(np.abs(lg) < 1, np.cos(np.pi / 2 * lg), 0)
        y = np.fft.irfft(Y * g[:, None], len(sig), axis=0)
        en = (y ** 2).sum(axis=1)
        m = max(1, int(0.01 * rate))                                   # lissage centré de 10 ms
        cs = np.concatenate([[0], np.cumsum(en)])
        sm = (cs[m:] - cs[:-m]) / m                                    # sm[j] : moyenne de en[j:j + m]
        pre, post = int(0.4 * rate), int(3.8 * rate)
        acc = 0
        for t in ends:
            i = int(round(t * rate * k_scale)) - m // 2
            acc = acc + sm[i - pre:i + post]
        acc = acc / len(ends)
        steady = acc[pre - int(0.35 * rate):pre - int(0.05 * rate)].mean()
        L = 10 * np.log10(np.maximum(acc[pre - int(0.1 * rate):], 1e-30) / steady)   # de 0,1 s avant la fin
        floor = float(np.mean(L[-int(0.5 * rate):]))
        return L, floor

    def slope(L, rate, floor):
        lo = -25.0 if floor < -35 else -15.0
        i5 = int(np.argmax(L <= -5))
        il = i5 + int(np.argmax(L[i5:] <= lo))
        if L[i5] > -5 or L[il] > lo:
            return None, lo
        il = max(il, i5 + 3)
        t = np.arange(i5, il) / rate
        s = np.polyfit(t, L[i5:il], 1)[0]
        return (-60 / s if s < 0 else None), lo

    out = []
    for fc in OCTAVES:
        L, fl = curve(x, fs, lap.k * SR / fs, fc)
        Lr, flr = curve(tr["ref"], SR, 1.0, fc)
        t, lo = slope(L, fs, fl)
        tl, _ = slope(Lr, SR, -100)
        out.append({"fc": fc, "rt60": t, "limit": tl, "floor": fl, "range": lo,
                    "below": t is not None and tl is not None and t <= 1.3 * tl + 0.005})
    return out


# ---------------------------------------------------------------------------------------------------- bilan

def analyse(cap, lap, trs):
    fs = cap.fs
    by = {t["n"]: t for t in trs}
    sil_tr = [t for t in trs if t["check"][0] == "silence"]
    xs = segment(cap, lap, sil_tr[0], 1.0, 0.5)
    sil = Silence(xs, fs)
    res = {"lap": lap.info, "fs": fs, "silence": sil.report()}
    xe = segment(cap, lap, sil_tr[-1], 1.0, 0.5)
    if xe is not None and len(xe) > 2 * fs:
        res["silence_end"] = Silence(xe, fs).report()
    res["tones"] = {}
    for t in trs:
        k = t["check"][0]
        if k == "tone":
            res["tones"][t["n"]] = sine(cap, lap, t, sil)
    sw = [t for t in trs if t["check"][0] == "sweep"]
    res["sweeps"] = sweeps(cap, lap, sw)
    for t in trs:
        k = t["check"][0]
        if k == "peak":
            res["smpte"] = imd(cap, lap, t)
        elif k == "ccif":
            res["ccif"] = imd(cap, lap, t)
        elif k == "jtest":
            res["jtest"] = jtest(cap, lap, t)
        elif k == "multitone":
            res["multitone"] = multitone(cap, lap, t)
        elif k == "impulses":
            res["impulses"] = impulses(cap, lap, t)
        elif k == "bursts":
            res["rt60"] = rt60(cap, lap, t)
    res["long_sine"] = long_sine(cap, lap, by[[t["n"] for t in trs if t["check"][:2] == ("tone", 3150)][0]])
    return res


def show_silence(s, s_end=None):
    P = print
    for c in (0, 1):
        v = s["ch"][c]
        e = s_end["ch"][c] if s_end else None
        P(f"  {SIDE[c]} : bruit {v['rms']:.1f} dBFS RMS (fin {e['rms']:.1f})" if e else f"  {SIDE[c]} : bruit "
          f"{v['rms']:.1f} dBFS RMS", end="")
        P(f", pondéré A {v['rms_a']:.1f}, toute la bande {v['rms_full']:.1f} ; dynamique {v['dr']:.1f} dB "
          f"({v['dr_a']:.1f} dB A) ; continu {v['dc']:.0f} dBFS")
        P(f"      ronflement ({s['mains_hz']:.2f} Hz) : " + " / ".join(fmt(h["db"], h["below"]) for h in v["hum"][:4])
          + " dBFS crête (×1 à ×4)")
        sp = [f"{f:.1f} Hz {a:.1f}" for f, a, mains in v["spurs"] if not mains][:8]
        P("      autres raies : " + (" ; ".join(sp) + " dBFS crête" if sp else "aucune"))
    P(f"  cohérence du bruit entre voies (2 à 20 kHz) : {s['coherence_2_20k']:.3f}")


def show(res, trs):
    by = {t["n"]: t for t in trs}
    li = res["lap"]
    T = res["tones"]
    P = print
    P(f"\n=== Tour commencé à {li['start_s']:.3f} s (repère du début), capture à {res['fs']} Hz")
    P(f"écart d'horloge (repères) : " + (f"{li['clock_ppm']:+.2f} ppm" if li["ratio_measured"] else "non mesuré "
      "(pas de repère de fin) : pris nul") + f" ; voies {li['order']} ; polarité G {li['polarity'][0]} D "
      f"{li['polarity'][1]} ; droite − gauche : {li['lr_offset']:+.3f} trame(s)")
    P("\n-- Silence (plage 1)" + (" et fin" if "silence_end" in res else ""))
    show_silence(res["silence"], res.get("silence_end"))

    def lv(n, c):
        t = T.get(n)
        return t["ch"][c]["level"] if t and t["ch"][c] else None
    n_ref = [t["n"] for t in trs if t["check"] == ("tone", 1000, -20, -20)]
    P("\n-- Gain, équilibre, linéarité (1 kHz)")
    if n_ref and T.get(n_ref[0]):
        t = T[n_ref[0]]
        P(f"  plage {n_ref[0]} (−20 dBFS) : gain G {t['ch'][0]['gain']:+.2f} dB, D {t['ch'][1]['gain']:+.2f} dB ; "
          f"écart G − D {t['ch'][0]['level'] - t['ch'][1]['level']:+.2f} dB ; corrélation {t['corr']:+.4f}")
    opp = [t["n"] for t in trs if "opposition" in t["title"]]
    if opp and T.get(opp[0]):
        P(f"  plage {opp[0]} (opposition de phase) : corrélation {T[opp[0]]['corr']:+.4f}")
    stair = [t for t in trs if t["title"].startswith("Escalier")]
    g20 = [None, None]
    for t in stair:
        if t["check"][2] == -20 and T.get(t["n"]):
            g20 = [T[t["n"]]["ch"][c]["gain"] for c in (0, 1)]
    P("  plage   niveau   écart (G / D)      THD G      THD D     THD+N G   THD+N D")
    for t in stair:
        r = T.get(t["n"])
        if not r:
            continue
        a = [r["ch"][c] for c in (0, 1)]
        P(f"  {t['n']:>4}  {t['check'][2]:>4} dBFS  {a[0]['gain'] - g20[0]:+7.3f} / {a[1]['gain'] - g20[1]:+7.3f}  "
          f"{fmt(a[0]['thd20'], a[0]['thd20_below']):>9}  {fmt(a[1]['thd20'], a[1]['thd20_below']):>9}  "
          f"{a[0]['thdn']:8.1f}  {a[1]['thdn']:8.1f}")
    P("\n-- Réponse en fréquence (paliers à −10 dBFS, écart à 1 kHz) et THD")
    steps = [t for t in trs if t["title"].startswith("Réponse en fréquence")]
    k1 = [t["n"] for t in steps if t["check"][1] == 1000]
    ref1 = [lv(k1[0], c) for c in (0, 1)] if k1 else [0, 0]
    P("     fréquence   réponse G   réponse D     THD G     THD D   (THD jusqu'à 20 kHz)")
    for t in steps:
        r = T.get(t["n"])
        if not r:
            continue
        a = [r["ch"][c] for c in (0, 1)]
        P(f"  {t['check'][1]:>9g} Hz  {a[0]['level'] - ref1[0]:+8.2f}   {a[1]['level'] - ref1[1]:+8.2f}   "
          f"{fmt(a[0]['thd20'], a[0]['thd20_below'], bool(a[0]['spur_corrected'])):>8}  "
          f"{fmt(a[1]['thd20'], a[1]['thd20_below'], bool(a[1]['spur_corrected'])):>8}")
    P("\n-- THD et diaphonie selon la fréquence (une voie à la fois)")
    P("  fréquence | THD G (bande ADC / 20 kHz)  H2     H3   | diaphonie G→D | THD D (bande ADC / 20 kHz)  H2     H3   "
      "| diaphonie D→G")
    one = [t for t in trs if t["check"][0] == "tone" and None in t["check"][2:4]]
    freqs = sorted({t["check"][1] for t in one}, key=float)
    for lvl in sorted({t["check"][2] if t["check"][2] is not None else t["check"][3] for t in one}, reverse=True):
        P(f"  ({lvl} dBFS)")
        for f in freqs:
            row = []
            for c in (0, 1):
                ts = [t for t in one if t["check"][1] == f and t["check"][2 + c] == lvl]
                r = T.get(ts[0]["n"]) if ts else None
                if not r:
                    row.append(None)
                    continue
                a = r["ch"][c]
                hh = {h["h"]: h for h in a["harm"]}
                hs = [fmt(hh[k]["db"], hh[k]["below"], hh[k]["spur"]) if k in hh else "—" for k in (2, 3)]
                x = r.get("xt")
                row.append(f"{fmt(a['thd'], a['thd_below'], bool(a['spur_corrected'])):>8} / "
                           f"{fmt(a['thd20'], a['thd20_below']):>8}  {hs[0]:>7} {hs[1]:>7} | "
                           f"{fmt(x['db'], x['below'], x['spur']):>11}")
            if any(row):
                P(f"  {f:>7g} Hz | " + " | ".join(r_ or " " * 50 for r_ in row))
    sw = res["sweeps"]
    if "response" in sw or "xt_G" in sw:
        P("\n-- Balayages : réponse (écart à 1 kHz) et diaphonie, par tiers d'octave")
        if "delay_us" in sw:
            P(f"  écart de temps entre voies : {sw['delay_us']:+.3f} µs (droite par rapport à gauche) ; polarité "
              f"G {sw['polarity'][0]} D {sw['polarity'][1]}")
        P("     fréquence   rép. G   rép. D   diaph. G→D   diaph. D→G")
        for i, fc in enumerate(THIRDS):
            rg = sw["response"][0][i] if "response" in sw else None
            rd = sw["response"][1][i] if "response" in sw else None
            xg = sw.get("xt_G", [None] * 31)[i]
            xd = sw.get("xt_D", [None] * 31)[i]
            P(f"  {fc:>9g} Hz  {fmt(rg, n=2):>7}  {fmt(rd, n=2):>7}  "
              f"{fmt(xg['db'], xg['below']) if xg else '—':>11}  {fmt(xd['db'], xd['below']) if xd else '—':>11}")
    if res.get("smpte"):
        P("\n-- Intermodulation SMPTE (plage 31) : " + " ; ".join(
            f"{SIDE[c]} {fmt(v['imd'], v['below'])} dB ({v['pct']:.4f} %)" for c, v in enumerate(res["smpte"])))
    if res.get("ccif"):
        P("-- Intermodulation CCIF 19 + 20 kHz (par rapport à l'un des deux sinus) :")
        for c, v in enumerate(res["ccif"]):
            P(f"  {SIDE[c]} : d2 (1 kHz) {fmt(v['d2']['db'], v['d2']['below'])} dB ; d3 18 kHz "
              f"{fmt(v['d3_bas']['db'], v['d3_bas']['below'])} dB, 21 kHz "
              + (fmt(v['d3_haut']['db'], v['d3_haut']['below']) if "d3_haut" in v else "—") + " dB")
    if res.get("jtest"):
        P("-- J-test (raies de part et d'autre de 11 025 Hz) :")
        for c, v in enumerate(res["jtest"]):
            w = v["worst"]
            P(f"  {SIDE[c]} : " + (f"plus forte raie {w['db']:.1f} dBc à {w['f']:.1f} Hz (disque : "
                                   f"{w['disc']:.1f} dBc), soit une gigue de {v['jitter_ps']:.0f} ps crête"
                                   if not v["below"] else
                                   f"aucune raie au-dessus du bruit ni de celles du disque (≤ {w['db']:.1f} dBc, "
                                   f"disque jusqu'à {v['disc_worst']:.1f} dBc) : gigue < {v['jitter_ps']:.0f} ps "
                                   f"crête"))
    if res.get("long_sine"):
        v = res["long_sine"]
        P(f"-- Sinus long 3 150 Hz : écart d'horloge {v['clock_ppm']:+.2f} ppm ; pleurage (écart de fréquence sur "
          f"0,1 s) {v['wow_rms_ppm']:.3f} ppm RMS, {v['wow_peak_ppm']:.3f} ppm crête")
    if res.get("multitone"):
        m = res["multitone"]
        P("-- Multiton : TD+N " + " ; ".join(f"{SIDE[c]} {v['tdn']:.1f} dB" for c, v in enumerate(m["ch"]))
          + " ; réponse de " + " ; ".join(f"{SIDE[c]} {min(v['response']):+.2f} à {max(v['response']):+.2f} dB"
                                         for c, v in enumerate(m["ch"])))
    if res.get("impulses"):
        P("-- Impulsions :")
        for v in res["impulses"]:
            ec = ", ".join(f"{e['ms']:+.1f} ms {e['db']:.1f} dB {e['ch']}" for e in v["echoes"][:6])
            P(f"  {v['ch']} : son direct, gain {v['gain']:+.2f} dB, polarité {v['polarity']} ; "
              + (f"{v['n_echoes']} écho(s) : {ec}" if v["echoes"] else
                 f"aucun écho au-dessus du bruit ({max(v['floor_db'], -80):.0f} dB)"))
    if res.get("rt60"):
        P("-- Traîne après les salves de bruit rose (RT60 par octave) :")
        P("  " + " ; ".join(f"{v['fc']:g} Hz " + ("—" if v["rt60"] is None else f"< {v['limit']:.3f} s"
                                                 if v["below"] else f"{v['rt60']:.2f} s") for v in res["rt60"]))
        P("  (« < » : pas plus long que la décroissance du filtre d'octave seul, mesurée sur le fichier)")


def show_diff(res, ref, trs):
    """Réponse du moteur seul : capture comparée à une capture en bypass."""
    print("\n=== Réponse du moteur (capture / capture en bypass)")
    steps = [t for t in trs if t["title"].startswith("Réponse en fréquence")]
    print("  paliers :  fréquence   G (dB)   D (dB)")
    for t in steps:
        a, b = res["tones"].get(t["n"]), ref["tones"].get(t["n"])
        if a and b:
            print(f"            {t['check'][1]:>8g} Hz {a['ch'][0]['level'] - b['ch'][0]['level']:+8.2f} "
                  f"{a['ch'][1]['level'] - b['ch'][1]['level']:+8.2f}")
    if "_H1s" in res["sweeps"] and "_H1s" in ref["sweeps"]:
        f, H = res["sweeps"]["_H1s"]
        fr, Hr = ref["sweeps"]["_H1s"]
        print("  balayage (tiers d'octave) :")
        out = []
        for c in (0, 1):
            out.append(10 * np.log10(bands(f, np.abs(H[:, c]) ** 2) / bands(fr, np.abs(Hr[:, c]) ** 2)))
        for i, fc in enumerate(THIRDS):
            print(f"            {fc:>8g} Hz {out[0][i]:+8.2f} {out[1][i]:+8.2f}")
        res["dsp_response"] = [list(o) for o in out]


def clean(o):
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items() if not str(k).startswith("_")}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, (np.floating, np.integer)):
        o = o.item()
    if isinstance(o, float) and not math.isfinite(o):
        return None
    return o


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    opt = {}
    for k in ("--ref", "--json"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    if "--silence" in args:
        args.remove("--silence")
        if len(args) != 1:
            sys.exit(__doc__)
        cap = Capture(args[0])
        x = cap.read(2 * cap.fs, cap.total - 2 * cap.fs)
        if x is None or len(x) < 10 * cap.fs:
            sys.exit(f"{args[0]} : au moins 12 s de capture")
        r = Silence(x, cap.fs).report()
        print(f"\n=== {args[0]} : {len(x) / cap.fs:.1f} s à {cap.fs} Hz, entrée court-circuitée")
        show_silence(r)
        if "--json" in opt:
            with open(opt["--json"], "w", encoding="utf-8") as f:
                json.dump(clean({"file": args[0], "kind": "silence", "fs": cap.fs, "silence": r}), f,
                          ensure_ascii=False, indent=1)
        return
    if len(args) != 1:
        sys.exit(__doc__)
    print("disque recalculé…", file=sys.stderr)
    trs = layout()
    results = []
    caps = [("capture", args[0])] + ([("bypass", opt["--ref"])] if "--ref" in opt else [])
    for name, path in caps:
        cap = Capture(path)
        print(f"{path} : recalage…", file=sys.stderr)
        laps = find_laps(cap)
        if not laps:
            sys.exit(f"{path} : aucun repère du disque de test")
        for lap in laps:
            if lap.pos(trs[-1]["start"]) > cap.total:
                print(f"tour à {lap.info['start_s']:.1f} s incomplet : analysé jusqu'à la fin de la capture",
                      file=sys.stderr)
            print(f"{path} : tour à {lap.info['start_s']:.1f} s, mesures…", file=sys.stderr)
            r = analyse(cap, lap, trs)
            r["file"], r["kind"] = path, name
            results.append(r)
            if name == "capture":
                show(r, trs)
            if name == "bypass":
                break
    if "--ref" in opt:
        ref = [r for r in results if r["kind"] == "bypass"][0]
        for r in results:
            if r["kind"] == "capture":
                show_diff(r, ref, trs)
    if "--json" in opt:
        with open(opt["--json"], "w", encoding="utf-8") as f:
            json.dump(clean(results), f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
