"""Analyse audio : mesures de l'entrée ligne (flux de l'émetteur, après le gain d'entrée et l'égaliseur), affichées
sur une page dédiée et résumées dans la carte du plugin.

Mesures : niveaux RMS et crête (dBFS), sonie EBU R128 (momentanée, court terme, intégrée, plage LRA) et crête vraie
(dBTP), rapport signal/bruit et plage dynamique (bruit de 20 Hz à 20 kHz et pondéré A, comme AES17), saturation,
déséquilibre gauche/droite, image stéréo (goniomètre, corrélation, écart de temps entre voies), composante continue,
spectre FFT, ronflement secteur (50 ou 60 Hz et harmoniques) et diaphonie entre canaux.

Conventions : valeur efficace (RMS) en dBFS, comme les vumètres d'AudioPiTx (un sinus pleine échelle vaut
−3,01 dBFS RMS) ; spectre et raies (ronflement, sinus de test) en amplitude : un sinus pleine échelle vaut 0 dBFS ;
sonie en LUFS (ITU-R BS.1770-4 : un sinus de 1 kHz à 0 dBFS sur une voie vaut −3,01 LUFS).
"""
import json, math, os, queue, threading, time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import audiopitx_plugin as ap

try:
    import numpy as np
except ImportError:                         # paquet python3-numpy, installé avec le plugin
    np = None

MAINS = 60 if ap.setting("MAINS", "50") == "60" else 50
FFT_SIZE = ap.setting("FFT_SIZE", 8192, int)
THRESHOLD = ap.setting("THRESHOLD_DB", -50.0, float)
DC_ALERT = ap.setting("DC_ALERT_DB", -60.0, float)
HUM_ALERT = ap.setting("HUM_ALERT_DB", -90.0, float)
IMB_ALERT = ap.setting("IMBALANCE_DB", 1.0, float)
TP_ALERT = ap.setting("TP_ALERT_DB", -1.0, float)
WEB_PORT = ap.setting("WEB_PORT", 8941, int)
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "page.html")
STATE_FILE = os.path.join(ap.STATE_DIR, "analyse.json")

BLOCK_S = 0.1                   # bloc de mesure des niveaux
HIST_S = 60                     # historique des niveaux (bruit de fond, signal, déséquilibre)
BAL_S = 30                      # déséquilibre et corrélation : blocs avec du son des 30 dernières secondes
NOISE_REF_S = 5                 # mesure du bruit de fond de référence
XT_GAP_DB = 30                  # diaphonie : l'autre canal au moins 30 dB plus bas que le canal alimenté
CLIP_RUN = 3                    # saturation : au moins 3 échantillons consécutifs à pleine échelle
CLIP_RECENT_S = 10
DC_BLOCKS = 100                 # composante continue : moyenne sur 10 s (sur 1 s, un sinus grave ou du bruit rose
                                # laissaient un faux continu de −60 à −70 dBFS)
N_HARM = 20                     # ronflement : fondamental et harmoniques jusqu'à 20 x 50 Hz = 1 kHz
OCTAVES = (31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
VIEW_S = 20                     # page ouverte : dernière demande il y a moins de 20 s (analyse complète)
FLOOR_DB = -200.0
GONIO_PTS = 400                 # goniomètre : paires d'échantillons envoyées à la page (sur les 100 dernières ms)


def db10(p):
    return 10 * math.log10(p) if p > 1e-20 else FLOOR_DB


def db20(a):
    return 20 * math.log10(a) if a > 1e-10 else FLOOR_DB


def a_weight2(f):
    """Pondération A (CEI 61672) en puissance : |A(f)|², 1 à 1 kHz."""
    f2 = np.asarray(f, float) ** 2
    ra = 12194.0 ** 2 * f2 ** 2 / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2)) * (f2 + 12194.0 ** 2))
    return (ra * 10 ** (2.0 / 20)) ** 2


def r1(x):
    return None if x is None else round(float(x), 1)


def fr(x, n=1, unit=""):
    """Nombre à la française pour la carte du plugin (virgule, vrai signe moins)."""
    if x is None:
        return "—"
    if x <= FLOOR_DB + 1:
        return "< −150" + unit
    s = f"{x:.{n}f}".replace("-", "−").replace(".", ",")
    return s + unit


def since(t):
    if t is None:
        return "jamais"
    d = time.time() - t
    return f"il y a {d:.0f} s" if d < 120 else f"il y a {d / 60:.0f} min" if d < 7200 else time.strftime("%d/%m %H:%M", time.localtime(t))


# ---------------------------------------------------------------- sonie, crête vraie

def k_filter(freqs, rate):
    """Réponse complexe de la pondération K (ITU-R BS.1770-4) : plateau de +4 dB dans l'aigu puis passe-haut RLB.
    Coefficients recalculés pour la fréquence d'échantillonnage, comme libebur128 (à 48 kHz : ceux de la norme)."""
    f0, G, Q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    K = math.tan(math.pi * f0 / rate)
    Vh = 10 ** (G / 20)
    Vb = Vh ** 0.4996667741545416
    a0 = 1 + K / Q + K * K
    pb = ((Vh + Vb * K / Q + K * K) / a0, 2 * (K * K - Vh) / a0, (Vh - Vb * K / Q + K * K) / a0)
    pa = (1.0, 2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0)
    f0, Q = 38.13547087602444, 0.5003270373238773
    K = math.tan(math.pi * f0 / rate)
    a0 = 1 + K / Q + K * K
    rb, ra = (1.0, -2.0, 1.0), (1.0, 2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0)
    z = np.exp(-2j * np.pi * np.asarray(freqs, float) / rate)           # z⁻¹ sur le cercle unité
    ev = lambda c: c[0] + c[1] * z + c[2] * z * z
    return ev(pb) / ev(pa) * ev(rb) / ev(ra)


def lufs(e):
    return -0.691 + 10 * math.log10(e) if e > 1e-20 else FLOOR_DB


class Loudness:
    """Sonie ITU-R BS.1770-4 / EBU R128 : momentanée (400 ms), court terme (3 s), intégrée (blocs de 400 ms tous
    les 100 ms ; portes absolue −70 LUFS et relative −10 LU), plage de sonie LRA (EBU Tech 3342 : valeurs court terme,
    portes −70 LUFS et −20 LU, du 10e au 95e centile). Intégrée et LRA par histogrammes de 0,1 LU : mémoire fixe
    quelle que soit la durée.

    Pondération K dans le domaine fréquentiel, en deux parts complémentaires (en puissance) qui se raccordent entre
    150 et 400 Hz. Au-dessus, une FFT du bloc de 100 ms (sans sa droite de tendance) : la pondération y est assez
    douce pour que le spectre du bloc donne la puissance filtrée ; il est pris sur la différence première du signal,
    où le grave, atténué de 60 dB, ne déborde plus sur l'aigu. En dessous, là où le passe-haut RLB la fait varier
    vite, le grave est décimé vers ~3 kHz (filtre polyphase) puis filtré exactement, avec les 100 ms qui
    précèdent. Un tiers du calcul d'un filtrage exact sur toute la bande (une FFT de 100 ms par bloc)."""
    LO, BIN, NB = -70.0, 0.1, 800          # de −70 à +10 LUFS

    @staticmethod
    def _xover(f):
        """Part du grave (en puissance) : 1 sous 150 Hz, 0 au-dessus de 400 Hz, raccord en cosinus (échelle log)."""
        u = np.clip(np.log(np.maximum(f, 1e-9) / 150.0) / math.log(400 / 150), 0, 1)
        return 0.5 + 0.5 * np.cos(np.pi * u)

    def __init__(self, rate, block, mono):
        self.ch = 1 if mono else 2
        self.n = block
        f = np.fft.rfftfreq(block, 1.0 / rate)
        # l'aigu est lu sur la différence première du signal (x[n] − x[n−1]) : le grave y est atténué de 60 dB et ne
        # déborde plus sur les cases de l'aigu (fenêtre rectangulaire) ; les poids la compensent exactement
        dif = np.abs(1 - np.exp(-2j * np.pi * f / rate)) ** 2
        w = np.abs(k_filter(f, rate)) ** 2 * (1 - self._xover(f)) * 2 / block ** 2 / np.maximum(dif, 1e-30)
        w[0] = 0.0
        if block % 2 == 0:
            w[-1] /= 2
        self.w_hi = w
        # grave : décimation par D vers ~3 kHz, filtre polyphase (Kaiser, plat jusqu'à 400 Hz, tout ce qui se
        # replierait sous 400 Hz atténué de plus de 70 dB)
        D = self.D = max(d for d in range(1, max(1, int(rate // 3000)) + 1) if block % d == 0)
        self.m = block // D                                       # échantillons du grave par bloc
        self.p = self.m                                           # contexte : 100 ms
        stop = rate / D - 400.0
        taps = int(math.ceil((70 - 8) / (2.285 * 2 * math.pi * (stop - 400.0) / rate) / D)) * D if D > 1 else D
        t = np.arange(taps) - (taps - 1) / 2
        fc = (400.0 + stop) / 2 / rate
        h = 2 * fc * np.sinc(2 * fc * t) * np.kaiser(taps, 6.8) if D > 1 else np.ones(1)
        h /= h.sum()
        self.taps = taps
        self.hp = h.reshape(-1, D)                                # filtre polyphase : (K, D)
        fl = np.fft.rfftfreq(self.m + self.p, D / rate)
        Hd = (np.exp(-2j * np.pi * np.outer(fl / rate, np.arange(taps))) @ h) * np.exp(2j * np.pi * fl / rate * (taps - 1) / 2)
        # le raccord est à phase nulle : retardé de 10 ms, sa réponse devient causale et ne se replie pas dans le bloc ;
        # l'aigu est retardé d'autant (plus le retard du filtre de décimation) : les deux parts lisent le même instant
        self.dly = int(round(0.01 * rate + (taps - 1) / 2))
        tau = self.dly - (taps - 1) / 2                           # retard à ajouter au grave (en échantillons)
        self.H_lo = k_filter(fl, rate) * np.sqrt(self._xover(fl)) / Hd.real * np.exp(-2j * np.pi * fl * tau / rate)
        self.w2 = np.repeat(self.w_hi, 2)                         # poids sur la vue réelle du spectre (ré, im)
        self.reset()

    def reset(self):
        self.ctx = None                        # derniers échantillons (moyennes glissantes du grave)
        self.prev = None                       # grave décimé du bloc précédent (contexte du filtrage exact)
        self.was_quiet = False                 # bloc précédent sous −75 LUFS (calcul sauté)
        self.z = np.zeros(30)                  # puissance pondérée de chaque bloc de 100 ms (somme des voies)
        self.nz = 0
        self.hi = np.zeros((2, self.NB))       # intégrée : nombre de blocs de 400 ms, somme de leurs puissances
        self.hs = np.zeros((2, self.NB))       # LRA : de même pour les valeurs court terme
        self.m_max = self.s_max = None
        self.hist = deque(maxlen=120)          # (momentanée, court terme) toutes les 0,5 s : 60 s
        self.t0 = time.time()

    def _bin(self, h, e):
        v = lufs(e)
        if v < self.LO:
            return
        k = min(self.NB - 1, int((v - self.LO) / self.BIN))
        h[0, k] += 1
        h[1, k] += e

    def add(self, x, ms):
        """x : bloc (voies, n) ; ms : sa puissance par voie (déjà calculée pour les niveaux)."""
        c, D = self.ch, self.D
        x = x[:c]
        T = self.taps
        if self.ctx is None:
            self.ctx = np.zeros((c, T - D))
            self.prev = np.zeros((c, self.p))
            self.hbuf = np.zeros((c, self.dly + 1))
        e0 = 2.6 * float(sum(ms[:c]))                            # la pondération K ne gagne pas plus de 4,1 dB
        quiet = lufs(e0) < self.LO - 5
        skip, self.was_quiet = quiet and self.was_quiet, quiet  # le bloc d'après porte encore le retard du précédent
        if skip:
            # silence (bruit de fond) : sonie sous la porte absolue, pas de calcul ; contextes tenus à jour
            self.hbuf = x[:, -(self.dly + 1):].copy()
            if T > D:
                self.ctx = x[:, x.shape[1] - (T - D):].copy()
            self.prev[:] = 0.0
            self._push(e0)
            return
        # aigu : spectre de la différence première du bloc, retardé comme le grave
        xa = np.concatenate((self.hbuf, x), axis=1)
        self.hbuf = xa[:, -(self.dly + 1):]
        X = np.fft.rfft(np.diff(xa[:, :self.n + 1], axis=1), axis=1)
        Xv = X.view(np.float64)
        e = float(((Xv * Xv) @ self.w2).sum())
        # grave : décimé (u[m] = somme h[j] · x[m·D + j], filtre polyphase), puis filtrage exact avec 100 ms de
        # contexte
        K = self.hp.shape[0]
        v = np.concatenate((self.ctx, x), axis=1) if T > D else x
        if T > D:
            self.ctx = x[:, x.shape[1] - (T - D):].copy()
        V = np.lib.stride_tricks.sliding_window_view(v.reshape(c, self.m + K - 1, D), K, axis=1)   # (c, m, D, K)
        u = np.einsum("cmdk,kd->cm", V, self.hp)
        seg = np.concatenate((self.prev, u), axis=1)
        self.prev = u[:, -self.p:]
        y = np.fft.irfft(np.fft.rfft(seg, axis=1) * self.H_lo, self.m + self.p, axis=1)[:, self.p:]
        e += float(np.einsum("ij,ij->", y, y)) / self.m
        self._push(e)

    def _push(self, e):
        self.z[self.nz % 30] = e
        self.nz += 1
        m = self.momentary_e()
        if m is not None:
            self._bin(self.hi, m)
            self.m_max = max(self.m_max or FLOOR_DB, lufs(m))
        s = self.short_e()
        if s is not None:
            self._bin(self.hs, s)
            self.s_max = max(self.s_max or FLOOR_DB, lufs(s))
        if self.nz % 5 == 0:
            self.hist.append((r1(lufs(m)) if m is not None else None, r1(lufs(s)) if s is not None else None))

    def momentary_e(self):
        if self.nz < 4:
            return None
        i = np.arange(self.nz - 4, self.nz) % 30
        return float(self.z[i].mean())

    def short_e(self):
        return float(self.z.mean()) if self.nz >= 30 else None

    def _gated(self, h, rel):
        """Moyenne des blocs au-dessus de la porte relative (rel LU sous la moyenne des blocs au-dessus de −70 LUFS) :
        (premier compartiment gardé, énergie moyenne) ou None."""
        n = h[0].sum()
        if n <= 0:
            return None, None
        thr = lufs(h[1].sum() / n) + rel
        k0 = max(0, int(math.floor((thr - self.LO) / self.BIN - 0.5)) + 1)   # compartiments dont le centre dépasse
        nn = h[0, k0:].sum()
        return (k0, h[1, k0:].sum() / nn) if nn > 0 else (None, None)

    def integrated(self):
        _, e = self._gated(self.hi, -10.0)
        return lufs(e) if e else None

    def lra(self):
        k0, e = self._gated(self.hs, -20.0)
        if k0 is None:
            return None
        c = np.cumsum(self.hs[0, k0:])
        lo = k0 + int(np.searchsorted(c, 0.10 * c[-1]))
        hi = k0 + int(np.searchsorted(c, 0.95 * c[-1]))
        return (hi - lo) * self.BIN

    def summary(self):
        m, s = self.momentary_e(), self.short_e()
        return {"m": r1(lufs(m)) if m is not None else None, "s": r1(lufs(s)) if s is not None else None,
                "i": r1(self.integrated()), "lra": r1(self.lra()), "m_max": r1(self.m_max), "s_max": r1(self.s_max),
                "since": self.t0}


class TruePeak:
    """Crête vraie (ITU-R BS.1770-4, annexe 2) : le signal entre les échantillons, interpolé (sinus cardinal à fenêtre
    de Kaiser, 24 points) à 4 fois la fréquence d'échantillonnage à 44,1 et 48 kHz, 2 fois à 88,2 et 96 kHz (au moins
    176 kHz). Calculée seulement autour des sommets du signal (maxima locaux à moins de 4 dB de la crête du bloc), et
    seulement quand la crête échantillon du bloc dépasse le seuil d'alerte moins 6 dB (−7 dBFS par défaut) : au-dessous,
    la crête vraie ne peut pas atteindre le seuil et la crête échantillon est donnée. Un bloc de retard (il faut les
    échantillons qui suivent)."""
    T = 24

    def __init__(self, rate, mono):
        self.gate = 10 ** (min(TP_ALERT - 6.0, -6.0) / 20)      # au-dessous, crête vraie < seuil d'alerte
        self.ch = 1 if mono else 2
        self.os = 4 if rate < 80000 else 2 if rate < 160000 else 1
        T = self.T
        mu = np.arange(1, self.os) / self.os
        t = mu[:, None] - np.arange(-T // 2 + 1, T // 2 + 1)[None, :]
        w = np.i0(7.0 * np.sqrt(np.clip(1 - (t / (T / 2)) ** 2, 0, None))) / np.i0(7.0)
        C = np.sinc(t) * w
        self.C = (C / C.sum(axis=1, keepdims=True)).T          # (T, os − 1)
        self.prev = self.prev_pk = None
        self.reset()

    def reset(self):
        self.max, self.max_t = 0.0, None
        self.recent = deque(maxlen=10)                          # crête vraie des dix derniers blocs (1 s)
        self.over, self.over_t, self.over_db = 0, None, None

    def add(self, x, pk, now):
        """x : bloc (voies, n) ; pk : sa crête échantillon par voie. Traite le bloc précédent (il faut les T
        échantillons qui le suivent)."""
        c, T = self.ch, self.T
        prev, ppk = self.prev, self.prev_pk
        self.prev, self.prev_pk = x[:c], pk[:c].copy()
        if prev is None:
            self.tail = np.zeros((c, T))
            return
        tp = ppk.astype(float)
        if self.os > 1 and ppk.max() >= self.gate:
            Y = np.concatenate((self.tail, prev, x[:c, :T]), axis=1)    # [T d'avant, bloc, T d'après]
            n = prev.shape[1]
            for k in range(c):
                if ppk[k] < self.gate:
                    continue
                a = np.abs(Y[k])
                i = np.flatnonzero(a[T:T + n] >= 0.63 * ppk[k]) + T     # près de la crête (4 dB)
                i = i[(a[i] >= a[i - 1]) & (a[i] >= a[i + 1])]          # sommets
                if not len(i):
                    continue
                bases = np.concatenate((i - 1, i)) - (T // 2 - 1)
                W = np.lib.stride_tricks.sliding_window_view(Y[k], T)[bases]
                tp[k] = max(ppk[k], float(np.abs(W @ self.C).max()))
        self.tail = prev[:, -T:]
        v = float(tp.max())
        if c == 1:
            tp = np.array([v, v])
        self.recent.append(tp)
        if v > self.max:
            self.max, self.max_t = v, now
        if db20(v) >= TP_ALERT:
            self.over += 1
            if self.over_t is None or now - self.over_t >= CLIP_RECENT_S or db20(v) > self.over_db:
                self.over_db = db20(v)
            self.over_t = now

    def summary(self, now):
        r = np.max(np.array(self.recent), axis=0) if self.recent else None
        return {"now": [r1(db20(v)) for v in r] if r is not None else None, "max": r1(db20(self.max)),
                "max_t": self.max_t, "over": self.over, "over_t": self.over_t, "over_db": r1(self.over_db),
                "os": self.os,
                "recent_over": self.over_t is not None and now - self.over_t < CLIP_RECENT_S}


# ---------------------------------------------------------------- diaphonie

class Crosstalk:
    """Diaphonie d'un canal alimenté vers l'autre : interspectres moyennés (oubli exponentiel). Seule la part de
    l'autre canal cohérente avec le canal alimenté compte : le bruit de fond de l'autre canal s'annule en moyenne
    (son biais, a·b / M, est retranché). Valable quand un seul canal reçoit du son (l'autre au moins 30 dB plus bas)."""
    LAMBDA = 0.96                   # ~25 trames de mémoire

    def __init__(self):
        self.a = None
        self.t = None
        self.frames = 0

    def add(self, xd, xo, level):
        now = time.time()
        if self.a is None or now - self.t > 15:      # nouvelle mesure après une pause
            self.a = np.zeros(len(xd))
            self.b = np.zeros(len(xd))
            self.c = np.zeros(len(xd), complex)
            self.w1 = self.w2 = 0.0
            self.frames = 0
        lam = self.LAMBDA
        self.a = lam * self.a + (xd.real ** 2 + xd.imag ** 2)
        self.b = lam * self.b + (xo.real ** 2 + xo.imag ** 2)
        self.c = lam * self.c + xo * np.conj(xd)
        self.w1 = lam * self.w1 + 1
        self.w2 = lam * lam * self.w2 + 1
        self.frames += 1
        self.t = now
        self.level = level

    def result(self, freqs, fmin, fmax):
        if self.a is None or self.frames < 8:
            return None
        a, b, c = self.a / self.w1, self.b / self.w1, self.c / self.w1
        m = self.w1 * self.w1 / self.w2                 # nombre effectif de trames moyennées
        coh = np.maximum(c.real ** 2 + c.imag ** 2 - a * b / m, 0.0)
        band = (freqs >= fmin) & (freqs <= fmax)
        if not band.any() or a[band].max() <= 0:
            return None
        sel = band & (a > a[band].max() * 1e-9)          # bins où le canal alimenté a de l'énergie (90 dB)
        sa = a[sel].sum()

        def ratio(mask):
            s = a[mask].sum()
            if s <= 0:
                return None, None
            return db10((coh[mask] / a[mask]).sum() / s), db10(b[mask].sum() / (m * s))

        broad, broad_lim = ratio(sel)
        k0 = int(np.flatnonzero(band)[np.argmax(a[band])])
        lobe = slice(max(k0 - 7, 1), k0 + 8)
        a2 = (a[lobe] ** 2).sum()
        tone = db10(coh[lobe].sum() / a2) if a2 > 0 else None
        tone_lim = db10(b[lobe].sum() / m * a[lobe].sum() / a2) if a2 > 0 else None
        bands = []
        for fc in OCTAVES:
            mk = sel & (freqs >= fc / 2 ** 0.5) & (freqs < fc * 2 ** 0.5)
            if fc * 2 ** 0.5 > fmax * 1.2 or not mk.any() or a[mk].sum() < sa * 1e-6:
                bands.append(None)
                continue
            v, lim = ratio(mk)
            bands.append([r1(max(v, lim)), r1(lim), v <= lim])
        return {"db": r1(max(broad, broad_lim)), "limit": r1(broad_lim), "below": broad <= broad_lim,
                "tone_f": round(Analyzer._interp(a, k0) * (freqs[1] - freqs[0]), 1), "tone_db": r1(max(tone, tone_lim)) if tone is not None else None,
                "tone_below": tone is not None and tone <= tone_lim,
                "bands": bands, "frames": self.frames, "age": round(time.time() - self.t, 1), "level": r1(self.level)}


# ---------------------------------------------------------------- analyse

class Analyzer:
    def __init__(self, rate, bits, ch):
        self.rate, self.bits, self.ch = rate, bits, ch
        self.mono = ch == 1
        self.block = int(rate * BLOCK_S)
        self.full = (2 ** (bits - 1) - 1) / 2 ** (bits - 1)       # plus grand échantillon positif
        self.fmax = min(20000.0, rate / 2 * 0.96)
        self.fmin = None                                           # bas de la bande d'analyse, fixé avec la FFT
        n = FFT_SIZE
        while n > rate // 2:
            n //= 2
        self.n = n
        self.win = np.kaiser(n, 14.0)                              # lobes secondaires < −110 dB
        self.amp_k = 4.0 / self.win.sum() ** 2                     # |X|² -> amplitude² (sinus)
        self.pow_k = 2.0 / (n * (self.win ** 2).sum())             # |X|² -> puissance (somme = moyenne quadratique)
        self.freqs = np.fft.rfftfreq(n, 1.0 / rate)
        self.fmin = max(20.0, 6 * rate / n)                        # au-dessus du lobe principal du continu
        self.band_k = (int(np.searchsorted(self.freqs, self.fmin)), int(np.searchsorted(self.freqs, self.fmax, "right")))
        # Ronflement : raies jusqu'à 20 x 60 Hz, donc signal décimé vers ~12 kHz (filtre polyphase : la FFT de 1 s
        # coûte 15 fois moins qu'à 96 kHz). Passe-bande plat jusqu'à 1,3 kHz ; tout ce qui se replierait sur les
        # raies (au-delà de fs/D − 1,3 kHz) est atténué de plus de 120 dB.
        self.dec = max(1, rate // 12000)
        self.rate_h = rate / self.dec
        if self.dec > 1:
            fc = (1300 + (self.rate_h - 1300)) / 2 / rate              # milieu de la transition, en fraction de fs
            taps = int(math.ceil(112 / (2.285 * 2 * math.pi * (self.rate_h - 2600) / rate) / self.dec)) * self.dec
            t = np.arange(taps) - (taps - 1) / 2
            h = 2 * fc * np.sinc(2 * fc * t) * np.kaiser(taps, 12.3)
            self.hfir = h / h.sum()                                # symétrique
        else:
            self.hfir = np.ones(1)
        self.hpoly = self.hfir.reshape(-1, self.dec)                # filtre polyphase : une ligne par pas de D
        self.nh = int(round(self.rate_h))                          # 1 s, résolution 1 Hz
        self.winh = np.kaiser(self.nh, 10.0)
        self.powh_k = 2.0 / (self.nh * (self.winh ** 2).sum())
        pts = np.unique(np.round(np.geomspace(10, rate / 2, 520) / (rate / n)).astype(int))
        self.grid = pts[(pts >= 1) & (pts < len(self.freqs))]      # points du spectre envoyés à la page
        self.grid_f = np.round(self.freqs[self.grid], 1).tolist()
        self.keep = max(n, self.nh * self.dec + len(self.hfir)) + self.block
        self.pending, self.pending_bytes = [], 0
        self.frame_bytes = ch * bits // 8
        self.rest = None
        self.ring, self.ring_frames = deque(), 0
        self.pos, self.gap_pos = 0, -10 ** 12                     # trames analysées ; position du dernier trou
        self.noise_ref = None
        self.loud = Loudness(rate, self.block, self.mono)
        self.tp = TruePeak(rate, self.mono)
        # bruit de 20 Hz à 20 kHz et pondéré A (AES17), sur le spectre : poids de chaque case (puissance)
        f = self.freqs
        self.w20 = ((f >= 20) & (f <= 20000)) * self.pow_k
        self.wA = self.w20 * a_weight2(f)
        self.reset()

    def reset(self):
        self.t0 = time.time()
        self.blocks = 0
        self.hist = np.zeros((int(HIST_S / BLOCK_S), 6))   # anneau : t, ms G, ms D, crête G, crête D, son (0/1)
        self.hist_n = 0
        self.peak_max, self.peak_max_t = [0.0, 0.0], [None, None]
        self.clip_samples, self.clip_events, self.clip_last, self.run = [0, 0], [0, 0], [None, None], [0, 0]
        self.dc = deque(maxlen=DC_BLOCKS)
        self.corr = deque(maxlen=int(BAL_S / BLOCK_S))
        self.single_t = None
        self.spec_fast = self.spec_slow = None
        self.tone_seen = [None, None]                   # sinus de test : (fréquence, niveau, depuis) par canal
        self.hum_seen = None                            # ronflement : (fréquence, {raie: depuis}, depuis)
        self.hum_avg = None
        self.hum = None
        self.xt = [Crosstalk(), Crosstalk()]
        self.noise_meas = None
        self.last = None
        self.lost = 0
        self.corr_t = None
        self.loud.reset()
        self.tp.reset()
        self.quiet = None                               # spectre moyen des silences (bruit de fond, AES17)
        self.quiet_n, self.quiet_t, self.floor_c = 0, None, None
        self.cross = None                               # interspectre G/D moyen (écart de temps entre voies)
        self.delay = None

    # ------------------------------------------------ réception
    def gap(self, packets):
        """Paquets perdus : les fenêtres qui contiennent le trou sont exclues des mesures fines (sinus de test,
        diaphonie, ronflement) : la discontinuité étalerait de l'énergie sur tout le spectre."""
        self.lost += packets
        self.gap_pos = self.pos + self.pending_bytes // self.frame_bytes + (self.rest.shape[1] if self.rest is not None else 0)

    def feed(self, pcm):
        self.pending.append(pcm)
        self.pending_bytes += len(pcm)
        if self.pending_bytes >= self.block * self.frame_bytes:
            self._decode()

    def _decode(self):
        raw = b"".join(self.pending)
        self.pending, self.pending_bytes = [], 0
        nf = len(raw) // self.frame_bytes
        if self.bits == 16:
            v, scale = np.frombuffer(raw, "<i2", nf * self.ch), 1 / 32768
        else:
            # lecture de 4 octets tous les 3 (le 4e appartient à l'échantillon suivant), puis signe sur 24 bits
            v = np.ndarray((nf * self.ch,), "<i4", raw + b"\0", 0, (3,)).copy()
            v <<= 8
            v >>= 8
            scale = 1 / 8388608
        # canaux d'abord (2, N) : les calculs par canal portent sur des données contiguës (5 à 10 fois plus
        # rapide sur un Raspberry Pi qu'avec des trames entrelacées)
        x = np.empty((self.ch, nf))
        np.multiply(v.reshape(-1, self.ch).T, scale, out=x)
        if self.mono:
            x = np.concatenate((x, x))
        if self.rest is not None:
            x = np.concatenate((self.rest, x), axis=1)
        nb = x.shape[1] // self.block
        for i in range(nb):
            self._block(x[:, i * self.block:(i + 1) * self.block])
        self.rest = x[:, nb * self.block:] if x.shape[1] % self.block else None

    # ------------------------------------------------ bloc de 100 ms
    def _block(self, x):
        now = time.time()
        n = x.shape[1]
        ms = np.array([x[0] @ x[0], x[1] @ x[1]]) / n
        pk = np.maximum(x.max(axis=1), -x.min(axis=1))
        self.dc.append(x.sum(axis=1) / n)
        for c in range(1 if self.mono else 2):
            if pk[c] >= self.full:
                self._clips(np.abs(x[c]) >= self.full, c, now)
            else:
                self.run[c] = 0
            if pk[c] > self.peak_max[c]:
                self.peak_max[c], self.peak_max_t[c] = float(pk[c]), now
        if self.mono:
            self.clip_samples[1], self.clip_events[1], self.clip_last[1] = self.clip_samples[0], self.clip_events[0], self.clip_last[0]
            self.peak_max[1], self.peak_max_t[1] = self.peak_max[0], self.peak_max_t[0]
        active = db10(max(ms)) >= THRESHOLD
        self.hist[self.hist_n % len(self.hist)] = (now, ms[0], ms[1], pk[0], pk[1], active)
        self.hist_n += 1
        if active and not self.mono:
            if min(ms) <= max(ms) * 10 ** (-XT_GAP_DB / 10):
                # un seul canal reçoit du son (mesure de diaphonie) : le déséquilibre n'a pas de sens, et des blocs
                # « gauche seule » puis « droite seule » mêlés sur 30 s donnaient une fausse alerte
                self.corr.clear()
                self.single_t = now
            else:
                self.corr.append((float(x[0] @ x[1]) / n, float(ms[0]), float(ms[1])))
                self.corr_t = now
        self.loud.add(x, ms)
        self.tp.add(x, pk, now)
        self.last = (ms, pk)
        if self.noise_meas is not None:
            nm = self.noise_meas
            nm["sum"] += ms
            nm["n"] += 1
            if nm["n"] >= NOISE_REF_S / BLOCK_S:
                v = nm["sum"] / nm["n"]
                self.noise_ref = {"ms": [float(v[0]), float(v[1])], "t": now,
                                  "fmt": [self.rate, self.bits, self.ch]}
                if nm["k"]:
                    S = nm["psd"] / nm["k"]
                    self.noise_ref["ms20"] = (S @ self.w20).tolist()
                    self.noise_ref["msA"] = (S @ self.wA).tolist()
                self.noise_meas = None
                save_state(self)
                ap.log(f"Bruit de fond de référence : G {db10(v[0]):.1f} · D {db10(v[1]):.1f} dBFS RMS")
        self.ring.append(x)
        self.ring_frames += x.shape[1]
        self.pos += x.shape[1]
        while self.ring_frames - self.ring[0].shape[1] >= self.keep:
            self.ring_frames -= self.ring.popleft().shape[1]
        self.blocks += 1
        full = time.monotonic() - STATE["viewed"] < VIEW_S
        if full or self.blocks % 10 == 5:                  # page fermée : spectre une fois par seconde (il sert
            self._fft()                                    # aussi à écarter les harmoniques d'un sinus de test)
        if self.blocks % (10 if full else 50) == 0:        # ronflement : chaque seconde (page fermée : 5 s)
            self._hum()

    def _decimated(self, nout):
        """Les nout derniers échantillons filtrés et décimés (ronflement) : y[m] = somme h[j] · x[m·D + j]."""
        K, D = self.hpoly.shape
        if D == 1:
            return self._tail(nout)
        B = self._tail((nout + K - 1) * D).reshape(2, nout + K - 1, D)
        y = B[:, :nout] @ self.hpoly[0]
        for k in range(1, K):
            y += B[:, k:k + nout] @ self.hpoly[k]
        return y

    def _clips(self, m, c, now):
        """Échantillons à pleine échelle, et événements de saturation (au moins CLIP_RUN consécutifs, y compris
        à cheval sur deux blocs)."""
        self.clip_samples[c] += int(m.sum())
        d = np.diff(np.concatenate(([0], m.view(np.int8), [0])))
        starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
        lens = ends - starts
        ev = 0
        carry = self.run[c]
        if carry and starts[0] == 0:
            if carry < CLIP_RUN <= carry + lens[0]:
                ev += 1
            lens = lens.copy()
            lens[0] += carry
            ev += int((lens[1:] >= CLIP_RUN).sum())
        else:
            ev += int((lens >= CLIP_RUN).sum())
        self.run[c] = int(lens[-1]) if ends[-1] == len(m) else 0
        if ev:
            self.clip_events[c] += ev
            self.clip_last[c] = now

    def dc_now(self):
        """Composante continue : moyenne sur les 10 dernières secondes (une fenêtre courte laisse passer une part
        des graves : 31,5 Hz à −10 dBFS donnait −63 dBFS de faux continu sur 1 s)."""
        return np.mean(np.array(self.dc), axis=0)[:, None] if self.dc else np.zeros((2, 1))

    def _tail(self, n):
        out, got = [], 0
        for blk in reversed(self.ring):
            out.append(blk)
            got += blk.shape[1]
            if got >= n:
                break
        return np.concatenate(out[::-1], axis=1)[:, -n:]

    # ------------------------------------------------ spectre, sinus de test, diaphonie
    def _fft(self):
        if self.ring_frames < self.n:
            return
        seg = self._tail(self.n) - self.dc_now()         # continu mesuré à part : il masquerait les graves
        X = np.fft.rfft(seg * self.win, axis=1)
        m2 = X.real ** 2 + X.imag ** 2
        if self.spec_fast is None:
            self.spec_fast = m2.copy()
        else:
            self.spec_fast += 0.4 * (m2 - self.spec_fast)
        if self.pos - self.gap_pos < self.n:           # trou dans la fenêtre : affichage seulement
            return
        if self.spec_slow is None:
            self.spec_slow = m2.copy()
        else:
            # Signal changé (autre fréquence, autre niveau, silence) : la moyenne lente repart de zéro. Sinon elle
            # gardait la trace du sinus précédent (THD+N faussé, vers −42 dB, pendant plus de 10 s).
            for c in range(2):
                if self._changed(m2[c], self.spec_slow[c]):
                    self.spec_slow[c] = m2[c]
            self.spec_slow += 0.08 * (m2 - self.spec_slow)
        ms = (seg * seg).mean(axis=1)
        lv = [db10(ms[0]), db10(ms[1])]
        self._noise_spec(m2, lv)
        if not self.mono:
            for d in (0, 1):
                if lv[d] >= THRESHOLD and lv[1 - d] <= lv[d] - XT_GAP_DB:
                    self.xt[d].add(X[d], X[1 - d], lv[d])
            if min(lv) >= THRESHOLD and abs(lv[0] - lv[1]) < XT_GAP_DB:
                self._cross(X)

    # ------------------------------------------------ bruit de fond (AES17), écart de temps entre voies
    def _floor_est(self):
        """Bruit de fond estimé (dBFS RMS par voie) : 5 % des blocs de silence les plus calmes de la dernière minute
        (recalculé une fois par seconde)."""
        if self.floor_c is not None and self.hist_n - self.floor_c[0] < 10:
            return self.floor_c[1]
        h = self.hist[:min(self.hist_n, len(self.hist))]
        q = h[h[:, 5] == 0]
        v = [db10(float(np.percentile(q[:, 1 + c], 5))) for c in (0, 1)] if len(q) >= 2 / BLOCK_S else None
        self.floor_c = (self.hist_n, v)
        return v

    def _noise_spec(self, m2, lv):
        """Spectre du bruit de fond : pendant la mesure de référence, ou sur les trames de silence pas plus fortes de
        2 dB que le bruit estimé (un passage calme de la musique ne compte pas). Donne le bruit de 20 Hz à 20 kHz et
        pondéré A, sans le bruit au-delà de 20 kHz qui compte dans le RMS du bloc à 96 kHz."""
        nm = self.noise_meas
        if nm is not None:
            nm["psd"] = nm["psd"] + m2
            nm["k"] += 1
            return
        if max(lv) >= THRESHOLD:
            return
        fl = self._floor_est()
        if fl is None or max(lv[c] - fl[c] for c in (0, 1)) > 2.0:
            return
        self.quiet = m2.copy() if self.quiet is None else self.quiet + 0.1 * (m2 - self.quiet)
        self.quiet_n += 1
        self.quiet_t = time.time()

    def _cross(self, X):
        """Interspectre moyen D/G (oubli exponentiel, ~10 trames), quand les deux voies ont du son."""
        now = time.time()
        if self.cross is None or now - self.cross_t > 15:
            k = len(self.freqs)
            self.cross = [np.zeros(k, complex), np.zeros(k), np.zeros(k)]
            self.cross_n = 0
        c, lam = self.cross, 0.9
        c[0] = lam * c[0] + X[1] * np.conj(X[0])
        c[1] = lam * c[1] + (X[0].real ** 2 + X[0].imag ** 2)
        c[2] = lam * c[2] + (X[1].real ** 2 + X[1].imag ** 2)
        self.cross_n += 1
        self.cross_t = now

    def delay_now(self):
        """Écart de temps de la voie droite sur la gauche, sur le son commun aux deux : retard entier par le pic de
        l'intercorrélation (GCC-PHAT, ± 2 ms), puis fraction d'échantillon par la pente de la phase de l'interspectre,
        pondérée par la cohérence (cases de 200 Hz à 16 kHz où elle dépasse 0,6). Le décalage d'un échantillon d'une
        trame I2S se voit ainsi sur la musique : 10,4 µs à 96 kHz."""
        if self.cross is None or self.cross_n < 8:
            return None
        sxy, sxx, syy = self.cross
        f = self.freqs
        band = (f >= 200) & (f <= min(16000.0, self.fmax))
        den = sxx * syy
        coh = np.where(den > 0, (sxy.real ** 2 + sxy.imag ** 2) / np.maximum(den, 1e-300), 0.0)
        good = band & (coh >= 0.6)
        out = {"coh": round(float(coh[band].mean()), 3), "us": None, "samples": None, "inverted": False,
               "age": round(time.time() - self.cross_t, 1)}
        if good.sum() < 30:
            return out
        G = np.zeros(len(f), complex)
        G[good] = sxy[good] / np.abs(sxy[good])
        r = np.fft.irfft(G, self.n)
        L = int(0.002 * self.rate)
        rr = np.concatenate((r[-L:], r[:L + 1]))
        i = int(np.argmax(np.abs(rr)))
        lag, inv = i - L, rr[i] < 0
        ph = np.angle(sxy[good] * np.exp(2j * np.pi * f[good] * lag / self.rate) * (-1 if inv else 1))
        w = coh[good] / np.maximum(1 - coh[good], 1e-3)
        frac = -float((w * f[good] * ph).sum() / (2 * np.pi * (w * f[good] ** 2).sum())) * self.rate
        tau = lag + frac
        out.update(us=round(tau / self.rate * 1e6, 2), samples=round(tau, 3), inverted=bool(inv))
        return out

    def _changed(self, now, slow, band=None, ratio=2.0, peak=True):
        """Le spectre de cette trame diffère-t-il nettement de la moyenne lente : puissance dans la bande changée de
        plus de `ratio` (2 : 3 dB), ou raie dominante déplacée de plus de 3 cases (si `peak`) ?"""
        b0, b1 = band or self.band_k
        pn, ps = now[b0:b1].sum(), slow[b0:b1].sum()
        if pn <= 0 or ps <= 0:
            return pn != ps
        if not 1 / ratio < pn / ps < ratio:
            return True
        return peak and abs(int(np.argmax(now[b0:b1])) - int(np.argmax(slow[b0:b1]))) > 3

    def tone(self, c):
        """Sinus de test dominant (plus de la moitié de la puissance entre 20 Hz et 20 kHz) : fréquence, niveau,
        THD, THD+N et rapport signal/bruit mesurés sur le spectre moyenné."""
        if self.spec_slow is None:
            return None
        P = self.spec_slow[c] * self.pow_k
        f, df = self.freqs, self.rate / self.n
        band = (f >= self.fmin) & (f <= self.fmax)
        tot = P[band].sum()
        if tot <= 1e-20:
            return None
        k0 = int(np.flatnonzero(band)[np.argmax(P[band])])
        # vrai sommet seulement : en bord de bande, le maximum est le flanc d'une raie plus grave (un sinus de 20 Hz
        # était annoncé à 76 Hz)
        if k0 <= 1 or k0 >= len(P) - 1 or P[k0 - 1] > P[k0] or P[k0 + 1] > P[k0]:
            self.tone_seen[c] = None
            return None
        L = 7
        lobe = lambda k: slice(max(k - L, 1), k + L + 1)
        tone = P[lobe(k0)].sum()
        # un sinus de test porte presque toute la puissance (THD+N meilleur que −20 dB), à fréquence et niveau
        # constants depuis 3 s : la musique, même sur une note de basse tenue, n'est pas prise pour un sinus
        if tone < 0.99 * tot or db10(tone) < -80:
            self.tone_seen[c] = None
            return None
        f0 = self._interp(self.spec_slow[c], k0) * df
        now, seen = self.pos / self.rate, self.tone_seen[c]
        if seen is None or abs(f0 - seen[0]) > max(0.5, 0.002 * f0) or abs(db10(tone) - seen[1]) > 1:
            seen = self.tone_seen[c] = (f0, db10(tone), now)     # écarts mesurés depuis le début du sinus
        if now - seen[2] < 3:
            return None
        # chaque raie comptée une fois : aux basses fréquences, les lobes des harmoniques se chevauchent
        used = np.zeros(len(P), bool)
        used[lobe(k0)] = True
        hm = np.zeros(len(P), bool)
        for h in range(2, 11):
            k = int(round(h * f0 / df))
            if h * f0 > self.fmax:
                break
            hm[lobe(k)] = True
        hm &= ~used & band
        has_h = bool(hm.any())                          # pas d'harmonique sous 20 kHz (sinus aigu) : pas de THD
        harm = P[hm].sum()
        nmask = band & ~used & ~hm
        noise = P[nmask].sum()
        if noise <= 0:
            return None
        # Les cases des harmoniques contiennent aussi du bruit (9 lobes de 15 cases : environ 11 dB sous le bruit
        # total) : retranché, sinon la THD affichée suit le THD+N (−70 dB lus pour −85 dB à −20 dBFS sur une
        # WM8782). Des harmoniques plus faibles que le quart de ce bruit ne se mesurent pas : THD donnée comme
        # limite (« < »).
        exp_h = noise / max(int(nmask.sum()), 1) * int(hm.sum())
        lim = 0.25 * exp_h
        below = harm - exp_h < lim
        thd = db10(max(harm - exp_h, lim) / tone)
        # sous 2 × 7 cases (165 Hz avec la FFT de 8192 points à 96 kHz), la 2e harmonique tombe dans le lobe du
        # fondamental : pas de THD plutôt qu'une valeur fausse
        sep = f0 / df > 2 * L
        return {"f": round(f0, 1), "level": r1(db10(2 * tone)), "thd": r1(thd) if sep and has_h else None,
                "thd_below": bool(below) if sep and has_h else False,
                "thdn": r1(db10((harm + noise) / tone)) if sep else None, "snr": r1(db10(tone / noise))}

    @staticmethod
    def _interp(p, k):
        """Fréquence (en bins) du sommet par interpolation parabolique sur les décibels."""
        if k <= 0 or k >= len(p) - 1 or min(p[k - 1], p[k], p[k + 1]) <= 0:
            return float(k)
        a, b, c = math.log(p[k - 1]), math.log(p[k]), math.log(p[k + 1])
        den = a - 2 * b + c
        return k + (0.5 * (a - c) / den if den else 0.0)

    # ------------------------------------------------ ronflement secteur
    def _hum(self):
        need = self.nh * self.dec + len(self.hfir)
        if self.ring_frames < need or self.pos - self.gap_pos < need:
            return
        seg = self._decimated(self.nh) - self.dc_now()
        X = np.fft.rfft(seg * self.winh, axis=1)
        m2 = X.real ** 2 + X.imag ** 2
        if self.hum_avg is None:
            self.hum_avg = m2
        else:
            # fin d'un sinus, silence : la trace de l'ancien signal ne compte plus (seulement sur un changement de plus
            # de 10 dB : pendant la musique, la moyenne aide à voir un ronflement faible)
            for c in range(2):
                if self._changed(m2[c], self.hum_avg[c], (1, len(m2[c])), ratio=10.0, peak=False):
                    self.hum_avg[c] = m2[c]
            self.hum_avg += 0.35 * (m2 - self.hum_avg)
        H, df = self.hum_avg, self.rate_h / self.nh
        tones = [t["f"] for t in (self.tone(0), self.tone(1)) if t]
        seg_ms = float((seg * seg).mean())
        during = db10(seg_ms) >= THRESHOLD
        rows, cand = [], []
        for k in range(1, N_HARM + 1):
            f = k * MAINS
            if f > min(1300, self.rate_h / 2) - 30:
                break
            masked = any(abs(f - h * t) < 4 for t in tones for h in range(1, 11))
            row = [f]
            for c in range(2):
                Hc = H[c]
                w = max(1.5, 0.12 * k)                          # écart possible du secteur (±0,2 %)
                lo, hi = int((f - w) / df), int((f + w) / df) + 1
                p = lo + int(np.argmax(Hc[lo:hi]))
                lvl = db10(2 * Hc[max(p - 4, 1):p + 5].sum() * self.powh_k)
                ring = np.concatenate((Hc[max(int((f - 25) / df), 1):max(p - 8, 1)], Hc[p + 9:int((f + 25) / df)]))
                med = float(np.partition(ring, len(ring) // 2)[len(ring) // 2]) if len(ring) else 0.0
                prom = 10 * math.log10(Hc[p] / max(med, 1e-30)) if med > 0 and Hc[p] > 0 else 0.0
                if not masked and prom >= 10 and lvl >= (HUM_ALERT if during else -140):   # faibles : au silence
                    cand.append((k, c, lvl, prom, self._interp(Hc, p) * df))
                row += [r1(lvl), r1(prom), False]
            row.append(masked)
            rows.append(row)
        # Un vrai ronflement : des raies aux multiples exacts d'une même fréquence (celle du secteur, qui varie un
        # peu). Une raie isolée ou décalée (note de musique, raie repliée d'un signal saturé) ne compte pas ; pendant
        # le son, il faut au moins deux raies cohérentes.
        # une raie plus forte de 12 dB que les trois premières, au-delà de la 6e (sinus de 1 kHz trop faible pour être
        # reconnu comme sinus de test : 1 kHz = 20 × 50 Hz) n'est pas du ronflement
        for c in range(2):
            low = max([e[2] for e in cand if e[1] == c and e[0] <= 3] + [-200.0])
            cand = [e for e in cand if e[1] != c or e[0] <= 6 or e[2] <= low + 12]
        total, fm, ok = [0.0, 0.0], None, []
        if cand:
            fm = float(np.median([fp / k for k, _, _, _, fp in cand]))
            ok = [e for e in cand if abs(e[4] - e[0] * fm) <= 0.15 + 0.003 * e[0] * fm]
            # pendant le son : au moins deux raies, dont une des trois premières (un ronflement, boucle de masse ou
            # alimentation, en a toujours de fortes ; une note de musique qui tombe près de 350 ou 700 Hz, non)
            if during and (len({e[0] for e in ok}) < 2 or not {e[0] for e in ok} & {1, 2, 3}):
                ok = []
            # le secteur reste à ±0,2 Hz de sa valeur : une série plus loin est une note de musique (sol grave à
            # 49,0 Hz, la dièse à 58,3 Hz… aucune note accordée sur le la 440 ne tombe à 0,2 Hz de 50 ou 60 Hz)
            if abs(fm - MAINS) > 0.2:
                ok = []
        # des partiels de la musique (fondus de fin de morceau compris) tombent parfois près de multiples de 50 Hz,
        # chaque fois d'autres : un ronflement garde les mêmes raies ; il doit durer 10 s pour être annoncé
        # Une raie qui rejoint une série déjà reconnue doit elle aussi durer 5 s : le début d'un sinus de 1 kHz
        # (20 × 50 Hz), encore trop court pour être reconnu comme sinus de test, donnait une alerte d'une seconde.
        if ok:
            ks, now, seen = {e[0] for e in ok}, self.pos / self.rate, self.hum_seen
            if seen is None or abs(fm - seen[0]) > 0.1 or not ks & seen[1].keys():
                seen = (fm, {}, now)
            since = {k: seen[1].get(k, now) for k in ks}
            self.hum_seen = (seen[0], since, seen[2])
            ok = [] if now - seen[2] < 10 else [e for e in ok if now - since[e[0]] >= 5]
        else:
            self.hum_seen = None
        for k, c, lvl, _, _ in ok:
            rows[k - 1][3 + 3 * c] = True
            total[c] += 10 ** (lvl / 10) / 2
        self.hum = {"rows": rows, "total": [r1(db10(t)) if t else None for t in total],
                    "freq": round(fm, 2) if ok else None, "detected": bool(ok),
                    "alert": any(e[2] >= HUM_ALERT for e in ok),
                    "during_signal": during, "t": time.time()}

    # ------------------------------------------------ synthèse
    def summary(self, light=False):
        now = time.time()
        out = {"fmt": {"rate": self.rate, "bits": self.bits, "ch": self.ch, "mono": self.mono},
               "uptime": round(now - self.t0), "lost": self.lost}
        if self.last is None:
            return out
        ms, pk = self.last
        i, H = self.hist_n % len(self.hist), self.hist
        h = np.concatenate((H[i:], H[:i])) if self.hist_n >= len(H) else H[:self.hist_n]   # dans l'ordre
        recent = h[-10:]
        ms1 = recent[:, 1:3].mean(axis=0).tolist()
        pk1 = recent[:, 3:5].max(axis=0).tolist()
        out["level"] = {"rms": [r1(db10(ms[0])), r1(db10(ms[1]))], "peak": [r1(db20(pk[0])), r1(db20(pk[1]))],
                        "rms1": [r1(db10(v)) for v in ms1], "peak1": [r1(db20(v)) for v in pk1],
                        "crest": [r1(db20(pk1[c]) - db10(ms1[c])) if ms1[c] > 1e-20 else None for c in (0, 1)],
                        "max": [r1(db20(v)) for v in self.peak_max], "max_t": self.peak_max_t}

        # rapport signal/bruit : bruit de fond (référence mesurée, sinon 5 % des moments de silence les plus calmes
        # de la dernière minute : il en faut au moins 2 s) et signal (moyenne des blocs au-dessus du seuil)
        snr = {"signal": [None, None], "noise": [None, None], "snr": [None, None], "dyn": [None, None],
               "src": None, "ref_t": None, "measuring": None, "silence": False, "tone": [None, None],
               "noise20": [None, None], "noiseA": [None, None], "dyn20": [None, None], "dynA": [None, None],
               "band_t": None}
        if self.noise_meas is not None:
            snr["measuring"] = round(self.noise_meas["n"] * BLOCK_S / NOISE_REF_S, 2)
        ref = self.noise_ref if self.noise_ref and self.noise_ref.get("fmt") == [self.rate, self.bits, self.ch] else None
        # bruit de 20 Hz à 20 kHz et pondéré A : référence mesurée, sinon spectre des derniers silences
        n20 = nA = None
        if ref and ref.get("ms20"):
            n20, nA = ref["ms20"], ref["msA"]
            snr["band_t"] = ref["t"]
        elif self.quiet is not None and self.quiet_n >= 5:
            n20, nA = (self.quiet @ self.w20).tolist(), (self.quiet @ self.wA).tolist()
            snr["band_t"] = self.quiet_t
        act = h[:, 5] > 0
        nquiet = len(h) - int(act.sum())
        for c in (0, 1):
            if ref:
                noise = ref["ms"][c]
            elif nquiet >= 2 / BLOCK_S:
                noise = float(np.percentile(h[~act, 1 + c], 5))
            else:
                noise = None
            sig = float(h[act, 1 + c].mean()) if act.any() else None
            snr["noise"][c] = r1(db10(noise)) if noise is not None else None
            snr["signal"][c] = r1(db10(sig)) if sig else None
            if n20 and n20[c] > 0:
                snr["noise20"][c], snr["noiseA"][c] = r1(db10(n20[c])), r1(db10(nA[c]))
                snr["dyn20"][c], snr["dynA"][c] = r1(-3.01 - db10(n20[c])), r1(-3.01 - db10(nA[c]))
            nb = n20[c] if n20 and n20[c] > 0 else noise              # signal/bruit : bruit dans la bande audio
            if nb and sig:
                snr["snr"][c] = r1(db10(sig) - db10(nb))
            if noise:
                snr["dyn"][c] = r1(-3.01 - db10(noise))          # sinus pleine échelle / bruit de fond
            if not light:
                snr["tone"][c] = self.tone(c)
        snr["src"] = "ref" if ref else "auto"
        snr["ref_t"] = ref["t"] if ref else None
        snr["silence"] = nquiet >= 2 / BLOCK_S                 # au moins 2 s de silence dans la minute
        out["snr"] = snr

        out["clip"] = {"samples": self.clip_samples, "events": self.clip_events, "last": self.clip_last,
                       "recent": [t is not None and now - t < CLIP_RECENT_S for t in self.clip_last]}

        bal = {"db": None, "corr": None, "active_s": round(len(self.corr) * BLOCK_S, 1),
               "single": self.single_t is not None and now - self.single_t < 2 and not self.corr, "fast": None}
        if self.corr and self.corr_t and now - self.corr_t < 0.5:
            fx, fxx, fyy = np.sum(list(self.corr)[-3:], axis=0).tolist()      # 300 ms : corrélateur de phase
            if fxx > 0 and fyy > 0:
                bal["fast"] = round(fx / math.sqrt(fxx * fyy), 3)
        if self.corr and not self.mono:
            sxy, sxx, syy = np.sum(self.corr, axis=0).tolist()
            if sxx > 0 and syy > 0:
                bal["db"] = r1(db10(sxx) - db10(syy))
                bal["corr"] = round(sxy / math.sqrt(sxx * syy), 3)
                bal["single"] = bal["single"] or abs(bal["db"]) >= XT_GAP_DB
        out["balance"] = bal

        dc = self.dc_now()[:, 0]
        out["dc"] = {"v": [round(float(v), 7) for v in dc], "db": [r1(db20(abs(v))) for v in dc],
                     "alert": [db20(abs(v)) >= DC_ALERT for v in dc]}
        out["hum"] = self.hum
        out["xt"] = [None, None] if self.mono else [x.result(self.freqs, self.fmin, self.fmax) for x in self.xt]
        out["loud"] = self.loud.summary()
        out["tp"] = self.tp.summary(now)
        if light:
            return out
        out["loud"]["hist"] = list(self.loud.hist)
        if not self.mono:
            if self.delay is None or now - self.delay[0] >= 1:
                self.delay = (now, self.delay_now())
            out["delay"] = self.delay[1]
            seg = self._tail(self.block)
            p = seg[:, np.linspace(0, seg.shape[1] - 1, GONIO_PTS).astype(int)]
            sc = float(np.abs(p).max())
            out["gonio"] = {"scale": r1(db20(sc)),
                            "p": np.round(p / sc * 1000).astype(int).ravel().tolist() if sc > 1e-7 else []}

        # spectre (maximum de chaque intervalle de fréquence, amplitude en dBFS) et historique des niveaux
        sp = self.spec_fast
        if sp is not None:
            red = np.maximum.reduceat(sp, self.grid, axis=1) * self.amp_k
            red = np.round(10 * np.log10(np.maximum(red, 1e-20)), 1)
            k = int(np.argmax(sp[0, 1:] + sp[1, 1:])) + 1
            out["spec"] = {"f": self.grid_f, "l": red[0].tolist(), "r": red[1].tolist(),
                           "res": round(self.rate / self.n, 2), "n": self.n,
                           "peak": {"f": round(self._interp(sp[0] + sp[1], k) * self.rate / self.n, 1),
                                    "db": [r1(db10(sp[c, k] * self.amp_k)) for c in (0, 1)]}}
        step = 5                                                   # historique : un point par 0,5 s
        g = h[len(h) % step:].reshape(-1, step, 6)
        msg = np.maximum(g[:, :, 1:3].mean(axis=1), 1e-20)
        pkg = np.maximum(g[:, :, 3:5].max(axis=1), 1e-10)
        hl = np.round(np.maximum(10 * np.log10(msg), FLOOR_DB), 1)
        hp = np.round(np.maximum(20 * np.log10(pkg), FLOOR_DB), 1)
        hist = {"dt": step * BLOCK_S, "l": hl[:, 0].tolist(), "r": hl[:, 1].tolist(),
                "pl": hp[:, 0].tolist(), "pr": hp[:, 1].tolist()}
        out["hist"] = hist
        return out


# ---------------------------------------------------------------- état partagé, alertes

STATE = {"viewed": -1e9, "snap": b"{}", "an": None, "emitter": None, "want": False}
CMDS = queue.Queue()
EMIT = {"in_clip": [0, 0], "in_last": [None, None], "prev": [0, 0], "lv": None}


def save_state(an):
    try:
        with open(STATE_FILE + ".tmp", "w") as f:
            json.dump({"noise_ref": an.noise_ref}, f)
        os.replace(STATE_FILE + ".tmp", STATE_FILE)
    except OSError as e:
        ap.log("État non enregistré :", e)


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f).get("noise_ref")
    except (OSError, ValueError, AttributeError):
        return None


def watch_emitter():
    """Niveaux publiés par l'émetteur (20 fois par seconde) : saturation à l'entrée (carte ADC, ou gain d'entrée
    trop fort), avant l'égaliseur ; le flux reçu par le plugin est celui de la sortie."""
    while not ap.stopping.is_set():
        lv = ap.level()
        EMIT["lv"] = lv
        if lv and not lv.get("stall"):
            for c in (0, 1):
                try:
                    clip = bool(lv["in"][c][2])
                except (KeyError, IndexError, TypeError):
                    clip = False
                if clip and not EMIT["prev"][c]:
                    EMIT["in_clip"][c] += 1
                    EMIT["in_last"][c] = time.time()
                EMIT["prev"][c] = clip
        time.sleep(0.05)


def alerts(s):
    out = []
    now = time.time()
    names = ("gauche", "droite")
    cl = s.get("clip")
    if cl:
        for c in (0, 1):
            if cl["recent"][c]:
                out.append(["bad", f"Saturation sur la voie {names[c]} ({since(cl['last'][c])})"])
    em = s.get("emitter") or {}
    for c in (0, 1):
        t = (em.get("in_last") or [None, None])[c]
        if t and now - t < CLIP_RECENT_S:
            out.append(["bad", f"Entrée saturée, voie {names[c]} : carte ADC ou gain d'entrée trop fort ({since(t)})"])
    dc = s.get("dc")
    if dc:
        for c in (0, 1):
            if dc["alert"][c]:
                out.append(["warn", f"Composante continue sur la voie {names[c]} : {fr(dc['db'][c])} dBFS"])
    lvl = s.get("level") or {}
    sound = bool(lvl.get("rms1")) and None not in lvl["rms1"] and max(lvl["rms1"]) >= THRESHOLD
    b = (s.get("balance") or {}) if sound else {}       # au silence : rien de neuf depuis le dernier son
    if b.get("db") is not None and not b.get("single") and abs(b["db"]) >= IMB_ALERT:
        out.append(["warn", f"Déséquilibre : voie {'gauche' if b['db'] > 0 else 'droite'} plus forte de {fr(abs(b['db']))} dB"])
    if b.get("corr") is not None and b["corr"] < -0.3 and not b.get("single"):
        out.append(["warn", f"Canaux en opposition de phase ? (corrélation {fr(b['corr'], 2)})"])
    tp = s.get("tp")
    if tp and tp.get("recent_over"):
        out.append(["warn", f"Crête vraie à {fr(tp['over_db'])} dBTP (au-dessus de {fr(TP_ALERT)} dBTP) : risque de "
                            "saturation à l'encodage (MP3) et dans les convertisseurs ; baisser le gain d'entrée"])
    hm = s.get("hum")
    if hm and hm.get("alert"):
        lv = max(v for v in hm["total"] if v is not None)
        out.append(["warn", f"Ronflement secteur : {fr(lv)} dBFS" + (" (mesuré pendant le son)" if hm.get("during_signal") else "")])
    return out


def snapshot(an, light=False):
    s = an.summary(light) if an else {}
    lv = EMIT["lv"]
    s["emitter"] = {"running": lv is not None, "stall": bool(lv and lv.get("stall")),
                    "in_clip": EMIT["in_clip"], "in_last": EMIT["in_last"],
                    "in_peak": [lv["in"][c][0] for c in (0, 1)] if lv and lv.get("in") else None,
                    "in_gain": (lv.get("eq") or {}).get("in_gain") if lv else None,
                    "eq_bypass": (lv.get("eq") or {}).get("bypass") if lv else None,
                    "lr_fix": bool(lv.get("lr_fix")) if lv else False}
    s["settings"] = {"threshold": THRESHOLD, "dc_alert": DC_ALERT, "hum_alert": HUM_ALERT, "imb_alert": IMB_ALERT,
                     "tp_alert": TP_ALERT,
                     "mains": MAINS, "fft": an.n if an else FFT_SIZE, "xt_gap": XT_GAP_DB}
    s["alerts"] = alerts(s)
    s["t"] = time.time()
    return s


def to_json(s):
    try:
        return json.dumps(s, separators=(",", ":"), allow_nan=False).encode()
    except ValueError:                      # valeur non finie (ne devrait pas arriver) : remplacée par null
        txt = json.dumps(s, separators=(",", ":"))
        for tok in ("-Infinity", "Infinity", "NaN"):
            txt = txt.replace(tok, "null")
        return txt.encode()


def publish_status(s):
    em = s["emitter"]
    lvl = s.get("level")
    if not em["running"]:
        return ap.status("Émetteur arrêté", False)
    if em["stall"] or not lvl:
        return ap.status("En attente du son de l'émetteur", None)
    items = {"RMS": f"G {fr(lvl['rms1'][0])} · D {fr(lvl['rms1'][1])} dBFS",
             "Crête": f"G {fr(lvl['peak1'][0])} · D {fr(lvl['peak1'][1])} dBFS (max {fr(max(lvl['max']))})"}
    ld, tp = s.get("loud") or {}, s.get("tp") or {}
    if ld.get("i") is not None:
        items["Sonie"] = f"intégrée {fr(ld['i'])} LUFS" + (f" · LRA {fr(ld['lra'])} LU" if ld.get("lra") is not None else "")
    elif ld.get("s") is not None and ld["s"] > FLOOR_DB:
        items["Sonie"] = f"court terme {fr(ld['s'])} LUFS"
    if tp.get("max") is not None and tp["max"] > FLOOR_DB:
        items["Crête vraie"] = f"max {fr(tp['max'])} dBTP" + (f" ({tp['over']} bloc(s) au-dessus de {fr(TP_ALERT)})"
                                                              if tp.get("over") else "")
    sn = s["snr"]
    if sn["snr"][0] is not None:
        items["Signal/bruit"] = f"G {fr(sn['snr'][0])} · D {fr(sn['snr'][1])} dB" + (" (bruit de référence)" if sn["src"] == "ref" else "")
    elif sn["noise"][0] is not None:
        items["Bruit de fond"] = f"G {fr(sn['noise'][0])} · D {fr(sn['noise'][1])} dBFS"
    elif sn["signal"][0] is not None:
        items["Signal/bruit"] = "pas de silence récent (bouton « Mesurer le bruit de fond »)"
    cl = s["clip"]
    n = cl["events"][0] + (0 if s["fmt"]["mono"] else cl["events"][1])
    items["Saturations"] = "aucune" if not n else f"{n} (dernière {since(max(t for t in cl['last'] if t))})"
    b = s["balance"]
    if b["db"] is not None:
        items["Déséquilibre G/D"] = f"{fr(b['db'])} dB · corrélation {fr(b['corr'], 2)}"
    items["Continu"] = f"G {fr(s['dc']['db'][0])} · D {fr(s['dc']['db'][1])} dBFS"
    hm = s.get("hum")
    if hm:
        items["Ronflement"] = (("détecté : " if hm["alert"] else "faible : ")
                               + " · ".join(f"{'GD'[c]} {fr(v)}" for c, v in enumerate(hm["total"]) if v is not None)
                               + f" dBFS ({fr(hm['freq'], 2)} Hz)") if hm["detected"] else "non détecté"
    if em.get("lr_fix"):
        items["Trame I2S"] = "décalée par le Pi, remise en ordre par l'émetteur"
    for d, xt in enumerate(s.get("xt") or []):
        if xt:
            items["Diaphonie " + ("G → D" if d == 0 else "D → G")] = (("< " if xt["below"] else "") + f"{fr(xt['db'])} dB"
                                                                     + f" ({since(time.time() - xt['age'])})")
    al = s["alerts"]
    text = al[0][1] if al else ("Son présent" if lvl["rms1"][0] is not None and max(lvl["rms1"]) >= THRESHOLD else "Silence")
    if len(al) > 1:
        text += f" (+{len(al) - 1} alerte{'s' if len(al) > 2 else ''})"
    ap.status(text, False if al else (True if max(lvl["rms1"]) >= THRESHOLD else None), **items)


# ---------------------------------------------------------------- page dédiée

class Page(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    timeout = 30                            # connexion muette : fermée, sans garder un fil occupé

    def log_message(self, *a):
        pass

    def do_GET(self):
        if not ap.web_guard(self):          # même mot de passe et mêmes noms d'hôte que la page web
            return
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            try:
                with open(PAGE, "rb") as f:
                    pg = ap.web_lang(self, f.read()) if hasattr(ap, "web_lang") else f.read()      # SDK d'avant 1.7
                return self._send(200, pg, "text/html; charset=utf-8")
            except OSError:
                return self._send(500, b"page.html absent", "text/plain")
        if path == "/api/data":
            STATE["viewed"] = time.monotonic()
            STATE["want"] = True                       # données suivantes préparées seulement si redemandées
            return self._send(200, STATE["snap"], "application/json")
        self._send(404, b"introuvable", "text/plain")

    def do_POST(self):
        if not ap.web_guard(self):
            return
        if self.headers.get("X-Analyzer") != "1" or self.path != "/api/cmd":
            self.close_connection = True                     # corps pas lu : il serait pris pour la requête suivante
            return self._send(403, b'{"error":"refus"}', "application/json")
        try:
            n = max(0, int(self.headers.get("Content-Length") or 0))
            if n > 1000:
                self.close_connection = True
            cmd = json.loads(self.rfile.read(min(n, 1000)) or b"{}").get("cmd")
        except (ValueError, AttributeError, RecursionError):   # JSON abîmé, ou imbriqué à l'excès
            self.close_connection = True
            cmd = None
        if cmd not in ("reset", "noise", "noise_auto"):
            return self._send(400, b'{"error":"commande inconnue"}', "application/json")
        CMDS.put(cmd)
        self._send(200, b'{"ok":true}', "application/json")

    def _send(self, code, data, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        for k, v in ap.SEC_HEADERS:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)


def serve():
    try:
        if hasattr(ap, "web_server"):
            srv = ap.web_server(WEB_PORT, Page)
        else:                               # SDK d'avant 1.4.2
            srv = ThreadingHTTPServer(("0.0.0.0", WEB_PORT), Page)
    except OSError as e:
        ap.log(f"Page d'analyse impossible sur le port {WEB_PORT} : {e}")
        return
    srv.daemon_threads = True
    srv.serve_forever()


# ---------------------------------------------------------------- boucle principale

def run_cmd(an, cmd):
    if an is None:
        return
    if cmd == "reset":
        ref = an.noise_ref
        an.reset()
        an.noise_ref = ref
        EMIT["in_clip"], EMIT["in_last"] = [0, 0], [None, None]
        ap.log("Compteurs remis à zéro")
    elif cmd == "noise":
        an.noise_meas = {"sum": np.zeros(2), "n": 0, "psd": 0.0, "k": 0}
        ap.log(f"Mesure du bruit de fond de référence ({NOISE_REF_S} s)")
    elif cmd == "noise_auto":
        an.noise_ref = None
        save_state(an)
        ap.log("Bruit de fond : estimation automatique")


def main():
    if np is None:
        ap.log("numpy absent : réinstaller le plugin depuis la page (ou sudo apt install python3-numpy)")
        while not ap.stopping.wait(5):
            ap.status("numpy absent : réinstaller le plugin (paquet python3-numpy)", False)
        return
    threading.Thread(target=serve, daemon=True).start()
    threading.Thread(target=watch_emitter, daemon=True).start()
    ap.log(f"Secteur {MAINS} Hz, FFT {FFT_SIZE} points, seuil {THRESHOLD:g} dBFS, page sur le port {WEB_PORT}")
    an, next_seq = None, None
    ref = load_state()
    snap_t = status_t = cmd_t = 0.0
    with ap.Audio(timeout=0.5) as audio:
        while not ap.stopping.is_set():
            pkt = audio.read()
            now = time.monotonic()
            if pkt is not None:
                if an is None or (an.rate, an.bits, an.ch) != (pkt.rate, pkt.bits, pkt.ch):
                    an = Analyzer(pkt.rate, pkt.bits, pkt.ch)
                    an.noise_ref = ref
                    next_seq = None
                    STATE["an"] = an
                    ap.log(f"Analyse de {pkt.rate} Hz, {pkt.bits} bits, {pkt.ch} canal(aux) ; FFT {an.n} points "
                           f"({pkt.rate / an.n:.1f} Hz)")
                if next_seq is not None and pkt.seq != next_seq:
                    # paquets perdus ; un écart négatif ou de plus de 10 s : émetteur redémarré (numéros repartis
                    # de 0) ou paquet en retard, une discontinuité sans perte à compter
                    miss = (pkt.seq - next_seq) & 0xFFFFFFFF
                    an.gap(miss if miss * pkt.frames < 10 * pkt.rate else 0)
                next_seq = (pkt.seq + 1) & 0xFFFFFFFF
                an.feed(pkt.pcm)
            if now - cmd_t >= 0.2:
                cmd_t = now
                act = ap.command()
                if act:
                    CMDS.put(act)
                while not CMDS.empty():
                    run_cmd(an, CMDS.get())
                    if an is not None:
                        ref = an.noise_ref
                viewed = now - STATE["viewed"] < VIEW_S
                fresh = viewed and STATE["want"] and now - snap_t >= 0.2
                if fresh or now - status_t >= 2:
                    s = snapshot(an, light=not viewed)
                    if fresh:
                        snap_t = now
                        STATE["want"] = False
                        STATE["snap"] = to_json(s)
                    if now - status_t >= 2:
                        status_t = now
                        publish_status(s)


if __name__ == "__main__":
    main()
