"""Disque de test du bilan des performances sonores (lecteur CD/USB -> entrée ligne AudioPiTx -> plugin Analyse audio).

44,1 kHz, 16 bits, stéréo : WAV (CD audio, avec un fichier .cue : une plage par séquence) ou MP3 CBR 320 kbit/s
(clé USB). Usage : python generer_bilan.py SORTIE.wav|SORTIE.mp3 PLAN.tsv
Il faut numpy, plus lameenc pour le MP3. PLAN.tsv : temps, durée, titre et relevés de chaque séquence.

Version 1 : 71 plages, 13 min 50 s. Reproductible octet pour octet (tirages aléatoires à graine fixe) : une capture
peut toujours être comparée au fichier d'origine (MD5 du WAV : voir la page du wiki).
- silence, repère de synchro, sinus de 1 kHz de −70 à −1 dBFS, une seule voie, bruit rose, 14 fréquences de 20 Hz à
  19 kHz, intermodulation SMPTE, opposition de phase ;
- balayages sinusoïdaux exponentiels, J-test, sinus long de 3 150 Hz, salves de bruit rose, multiton, musique ;
- THD et diaphonie selon la fréquence (une voie à la fois, 13 fréquences de 21 Hz à 20 kHz à −6 dBFS),
  intermodulation CCIF (19 + 20 kHz), impulsions (écho, réverbération, polarité), musique sans réverbération ;
- repère de synchro de fin, silence.
recaler.py retrouve les repères dans une capture. Mode d'emploi : page « Essais de qualité » du wiki.
"""
import os, struct, sys, unicodedata, wave
import numpy as np

SR = 44100
GAP = 2.0          # silence entre deux séquences (s)
FADE = 0.02        # fondu d'entrée et de sortie (s)
SEED = 20261221
VERSION = 1        # version du disque : graine des repères de synchro (recaler.py la reconnaît)
NAME = "Bilan sonore - signaux de test"
rng = np.random.default_rng(SEED)

MARK_S = 1.0                         # repère de synchro : bruit blanc de 40 Hz à 16 kHz, voies indépendantes
SWEEP = (20.0, 20000.0, 10.0, -10)   # balayage : de, à (Hz), durée (s), niveau (dBFS)
SWEEP_TAIL = 5.0                     # silence après chaque balayage (s) : la réponse impulsionnelle y finit
MT_N = 65536                         # période du multiton (trames) : chaque raie tombe sur une raie de FFT
MT_PERIODS = 7

# THD et diaphonie selon la fréquence : une voie à la fois, à fort niveau. Aucune harmonique sous 2 kHz (jusqu'à la
# 10e) ne tombe à moins de 3 Hz d'une raie du secteur (multiples de 50 et de 60 Hz) : le ronflement d'une chaîne
# (−92 dBFS à 50 et 100 Hz pour le bilan WM8782) ne se lit ni comme distorsion ni comme diaphonie.
XT_FREQS = (21, 41, 82, 159, 314, 628, 997, 1997, 4000, 8000, 12500, 16000, 20000)
XT_LEVEL = -6
XT_DUR = 6.0                         # la page du plugin reconnaît un sinus en 5 s environ
CCIF = (19000.0, 20000.0, -12)       # deux sinus de même niveau : crête de la somme à −6 dBFS
IMP_EVERY = 6.0                      # impulsions : une toutes les 6 s (gauche, droite, gauche, droite)
IMP_AT = 0.5                         # première impulsion, après le début de la plage (s)
IMP_HALF = 48                        # demi-longueur de l'impulsion (trames)


def db(x):
    return 10 ** (x / 20)


def fade(x, secs=FADE):
    n = int(secs * SR)
    w = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, n))
    x[:n] *= w[:, None] if x.ndim == 2 else w
    x[-n:] *= w[::-1, None] if x.ndim == 2 else w[::-1]
    return x


def sine(f, dbfs, dur, phase=0.0):
    t = np.arange(int(dur * SR)) / SR
    return db(dbfs) * np.sin(2 * np.pi * f * t + phase)


def pink(dur, rms_dbfs):
    n = int(dur * SR)
    X = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    g = np.zeros_like(f)
    band = (f >= 20) & (f <= 20000)
    g[band] = 1 / np.sqrt(f[band])
    x = np.fft.irfft(X * g, n)
    return x * db(rms_dbfs) / np.sqrt(np.mean(x ** 2))


def st(l, r=None):
    """Stéréo (N, 2) ; r=None : même signal sur les deux canaux ; r=0 : canal droit muet."""
    if r is None:
        r = l
    elif np.isscalar(r):
        r = np.zeros_like(l)
    if np.isscalar(l):
        l = np.zeros_like(r)
    return np.stack([l, r], axis=1)


# ---------------------------------------------------------------------------------------------------- signaux

def marker(end=False, version=VERSION):
    """Repère de synchro : 1 s de bruit blanc (40 Hz à 16 kHz, -20 dBFS RMS), voies indépendantes, tiré d'une graine
    propre à la version et à sa place (début ou fin du disque). L'intercorrélation avec la capture donne sa position
    à l'échantillon près, voie par voie (ordre et décalage des voies, polarité), et dit quelle version tourne ;
    l'écart entre les repères du début et de la fin donne l'écart d'horloge entre le lecteur et l'ADC."""
    r = np.random.default_rng([SEED, version, int(end)])
    n = int(MARK_S * SR)
    f = np.fft.rfftfreq(n, 1 / SR)
    out = []
    for _ in range(2):
        X = np.fft.rfft(r.standard_normal(n))
        X[(f < 40) | (f > 16000)] = 0
        x = np.fft.irfft(X, n)
        out.append(x * db(-20) / np.sqrt(np.mean(x ** 2)))
    return fade(np.stack(out, axis=1), 0.005)


def mark_track(m):
    """Repère suivi de 2 s de silence : une plage de CD dure au moins 4 s (avec l'intervalle de 2 s)."""
    return np.concatenate([m, np.zeros((int(2 * SR), 2))])


def ess(f1, f2, dur, dbfs):
    """Balayage sinusoïdal exponentiel (Farina) : la déconvolution par son filtre inverse donne la réponse
    impulsionnelle, harmoniques de distorsion séparées en avance sur la réponse linéaire."""
    t = np.arange(int(dur * SR)) / SR
    L = dur / np.log(f2 / f1)
    return db(dbfs) * np.sin(2 * np.pi * f1 * L * (np.exp(t / L) - 1))


def with_tail(x, tail):
    """Fondus sur le signal, puis silence numérique (le fondu de add() est alors sauté : quiet=True)."""
    return np.concatenate([fade(x), np.zeros((int(tail * SR), x.shape[1]))])


def jtest(dur):
    """J-test 16 bits (Dunn) : Fs/4 (11 025 Hz) à -3 dBFS, échantillons +16384, +16384, -16384, -16384, plus un
    carré de 1 LSB (0 / -1) à Fs/192 (229,7 Hz). Valeurs entières exactes, sans dither : la gigue de l'horloge
    de l'ADC sort en raies de part et d'autre de 11 025 Hz, espacées de 229,7 Hz."""
    n = int(dur * SR)
    i = np.arange(n)
    tone = np.array([1, 1, -1, -1])[i % 4] * 16384.0
    env = np.ones(n)
    k = int(FADE * SR)
    env[:k] = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, k))
    env[-k:] = env[:k][::-1]
    v = np.round(tone * env) - ((i // 96) % 2)
    return st(v / 32767)


def bursts(n, on, off, rms_dbfs):
    """n salves de bruit rose de on s (fondus de 5 ms), chacune suivie de off s de silence numérique."""
    parts = []
    for _ in range(n):
        b = fade(pink(on, rms_dbfs), 0.005)
        parts += [st(b), np.zeros((int(off * SR), 2))]
    return np.concatenate(parts)


def multitone(rms_dbfs):
    """31 raies au tiers d'octave (20 Hz à 20 kHz), sur des raies impaires d'une FFT de MT_N points (une
    harmonique 2 ne tombe jamais sur une autre raie), phases de Schroeder (facteur de crête bas). Périodique :
    une FFT de MT_N points sur n'importe quelle période entière donne réponse, bruit et distorsion d'un coup."""
    centres = [1000 * 2 ** (k / 3) for k in range(-17, 14)]          # 19,7 Hz … 20,2 kHz
    bins = sorted({int(round(c * MT_N / SR)) | 1 for c in centres if c * MT_N / SR < MT_N / 2 - 1})
    X = np.zeros(MT_N // 2 + 1, complex)
    K = len(bins)
    for i, b in enumerate(bins):
        X[b] = np.exp(1j * np.pi * i * i / K)
    x = np.fft.irfft(X, MT_N)
    x = np.tile(x * db(rms_dbfs) / np.sqrt(np.mean(x ** 2)), MT_PERIODS)
    return st(x), [b * SR / MT_N for b in bins]


def impulse(peak_dbfs=-3.0):
    """Impulsion à bande limitée : sinus cardinal coupé à 20 kHz, fenêtre de Kaiser, 2,2 ms, positive. Sa réponse
    donne celle de la chaîne et du moteur dans le temps : son direct, échos, traîne ; et la polarité absolue."""
    n = np.arange(-IMP_HALF, IMP_HALF + 1)
    fc = 20000.0 / SR
    h = 2 * fc * np.sinc(2 * fc * n) * np.kaiser(len(n), 8.0)
    return h * db(peak_dbfs) / h.max()


def impulses():
    """Quatre impulsions, une toutes les IMP_EVERY s, sur une voie à la fois : gauche, droite, gauche, droite."""
    p, n = impulse(), int(IMP_EVERY * SR)
    out = np.zeros((4 * n, 2))
    for k, ch in enumerate((0, 1, 0, 1)):
        i = k * n + int(IMP_AT * SR)
        out[i - IMP_HALF:i + IMP_HALF + 1, ch] = p
    return out


def music(dur, reverb=True):
    """Musique synthétisée, déterministe : 16 mesures à 128 BPM (La mineur : Am, F, C, G), batterie, basse, nappe,
    mélodie pincée, réverbération ; crête à -1 dBFS. Pour écouter les effets, les codecs et le rééchantillonnage.
    reverb=False : les mêmes notes, sans réverbération (on n'entend alors que celle du moteur)."""
    r = np.random.default_rng([SEED, 7])
    beat = 60 / 128
    bar = 4 * beat
    n = int(dur * SR)
    L, R = np.zeros(n), np.zeros(n)

    def hz(m):
        return 440.0 * 2 ** ((m - 69) / 12)

    def place(sig, t, pan=0.0, gain=1.0):
        i = int(round(t * SR))
        m = min(len(sig), n - i)
        if m > 0:
            L[i:i + m] += gain * np.cos((pan + 1) * np.pi / 4) * sig[:m]
            R[i:i + m] += gain * np.sin((pan + 1) * np.pi / 4) * sig[:m]

    def tt(secs):
        return np.arange(int(secs * SR)) / SR

    def kick():
        t = tt(0.4)
        f = 45 + 75 * np.exp(-t / 0.04)
        s = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.13)
        s[:132] += 0.3 * r.standard_normal(132) * np.exp(-np.arange(132) / 30)
        return s

    def snare():
        t = tt(0.25)
        nz = np.diff(r.standard_normal(len(t) + 1)) * np.exp(-t / 0.05) * 0.5
        return nz + 0.6 * np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.07)

    def hat(open_):
        t = tt(0.25 if open_ else 0.06)
        nz = np.diff(r.standard_normal(len(t) + 2), 2) / 2
        return nz * np.exp(-t / (0.09 if open_ else 0.015))

    def saw(f, secs, bright, decay):
        t = tt(secs)
        s = np.zeros_like(t)
        k = 1
        while k * f < min(SR / 2 - 1000, 8000 * bright):
            s += np.sin(2 * np.pi * k * f * t) / k * np.exp(-t * decay * (k - 1))
            k += 1
        a = np.minimum(1, t / 0.005) * np.minimum(1, (secs - t) / 0.03)
        return s * a

    def pad(f, secs, cents):
        t = tt(secs)
        ff = f * 2 ** (cents / 1200)
        s = sum(np.sin(2 * np.pi * k * ff * t + k) / k ** 2 for k in range(1, 7))
        return s * np.minimum(1, t / 0.35) * np.minimum(1, (secs - t) / 0.45)

    def pluck(f, secs):
        t = tt(secs)
        s = np.zeros_like(t)
        for k in range(1, 13):
            if k * f < SR / 2 - 1000:
                s += np.sin(2 * np.pi * k * f * t) / k * np.exp(-t * (2.0 + 1.4 * k))
        return s * np.minimum(1, t / 0.002) * np.minimum(1, (secs - t) / 0.01)

    chords = [(45, (57, 60, 64)), (41, (53, 57, 60)), (48, (55, 60, 64)), (43, (55, 59, 62))]
    scale = [57, 60, 62, 64, 67, 69, 72, 74, 76]                     # La mineur pentatonique
    riff = [r.choice(len(scale), 8) for _ in range(4)]               # quatre motifs, rejoués
    for b in range(16):
        t0 = b * bar
        root, notes = chords[b % 4]
        for m in notes:                                              # nappe : deux voix désaccordées, G et D
            place(pad(hz(m), bar + 0.4, -4), t0, -0.6, 0.07)
            place(pad(hz(m), bar + 0.4, +4), t0, +0.6, 0.07)
        if 2 <= b < 14:                                              # basse en croches
            for i, o in enumerate((0, 0, 12, 0, 0, 0, 12, 0)):
                place(saw(hz(root - 12 + o), beat / 2 * 0.9, 0.6, 3.0), t0 + i * beat / 2, 0.0, 0.22)
            for i in range(8):                                       # charleston
                place(hat(i == 7 and b % 2), t0 + i * beat / 2, 0.45, 0.12 if i % 2 else 0.18)
        if 4 <= b < 14:
            for i in range(4):
                place(kick(), t0 + i * beat, 0.0, 0.8)
            for i in (1, 3):
                place(snare(), t0 + i * beat, -0.1, 0.35)
        if 4 <= b < 16:                                              # mélodie pincée
            for i, k in enumerate(riff[b % 4]):
                if (i + b) % 3 != 2:
                    place(pluck(hz(scale[k]), beat * 0.9), t0 + i * beat / 2, -0.35, 0.2)
    dry = np.stack([L, R], axis=1)
    if not reverb:
        return dry * db(-1) / np.max(np.abs(dry))
    t = np.arange(int(2.0 * SR)) / SR                               # réverbération : bruit qui décroît, 1,4 s
    ir = r.standard_normal((len(t), 2)) * np.exp(-6.9 * t / 1.4)[:, None]
    ir[:int(0.015 * SR)] = 0
    m = 1 << int(np.ceil(np.log2(n + len(t))))
    wet = np.fft.irfft(np.fft.rfft(dry, m, axis=0) * np.fft.rfft(ir, m, axis=0), m, axis=0)[:n]
    wet *= db(-12) * np.sqrt(np.mean(dry ** 2) / np.mean(wet ** 2))
    y = dry + wet
    return y * db(-1) / np.max(np.abs(y))


# ---------------------------------------------------------------------------------------------------- séquences

# (titre, à lire sur la page Analyse audio, signal stéréo float, contrôle, valeurs entières exactes)
SEQ = []


def add(title, read, x, check=None, quiet=False, exact=False):
    SEQ.append((title, read, x if quiet or exact else fade(x.copy()), check, exact))


def build():
    """Séquences du disque, dans l'ordre des plages."""
    global rng
    rng = np.random.default_rng(SEED)
    SEQ.clear()
    add("Silence numérique", "Bruit de fond (dBFS RMS) G/D, ronflement 50 Hz et harmoniques, composante continue. "
        "Référence de bruit : rien ne sort du lecteur.", np.zeros((int(20 * SR), 2)), ("silence",), quiet=True)
    # après le silence : un lecteur coupe souvent le début de la plage 1
    add("Repère de synchro : début", "Bruit blanc de 1 s, voies indépendantes : sert à recaler une capture "
        "(recaler.py), rien à lire sur la page.", mark_track(marker()), ("marker", VERSION, "début"), quiet=True)
    add("1 kHz −20 dBFS, deux canaux en phase", "Niveau de référence ; déséquilibre G/D ; THD, THD+N, rapport "
        "signal/bruit du sinus ; corrélation proche de +1.", st(sine(1000, -20, 20)), ("tone", 1000, -20, -20))
    for lv in (-70, -60, -40, -30, -20, -12, -6, -3, -1):
        add(f"Escalier de niveau : 1 kHz {lv} dBFS", "Niveau mesuré (linéarité : écart constant avec la valeur du "
            "fichier) ; THD+N ; à −1 et −3 dBFS : voyant de saturation (sinon : marge avant écrêtage de l'ADC).",
            st(sine(1000, lv, 10)), ("tone", 1000, lv, lv))
    add("Gauche seul : 1 kHz −10 dBFS", "Le son doit être à GAUCHE (câblage) ; diaphonie G→D à 1 kHz.",
        st(sine(1000, -10, 15), 0), ("tone", 1000, -10, None))
    add("Droite seul : 1 kHz −10 dBFS", "Le son doit être à DROITE ; diaphonie D→G à 1 kHz.",
        st(0, sine(1000, -10, 15)), ("tone", 1000, None, -10))
    add("Gauche seul : bruit rose −20 dBFS RMS", "Diaphonie G→D par octave (31,5 Hz à 16 kHz).",
        st(pink(15, -20), 0), ("noise", -20, None))
    add("Droite seul : bruit rose −20 dBFS RMS", "Diaphonie D→G par octave.",
        st(0, pink(15, -20)), ("noise", None, -20))
    for f in (20, 31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 12500, 16000, 18000, 19000):
        add(f"Réponse en fréquence : {f:g} Hz −10 dBFS", "Niveau du sinus (écart avec 1 kHz = réponse en fréquence "
            "de la chaîne) ; THD au-dessus de 165 Hz.", st(sine(f, -10, 6)), ("tone", f, -10, -10))
    smpte = (0.4 * np.sin(2 * np.pi * 60 * np.arange(15 * SR) / SR)
             + 0.1 * np.sin(2 * np.pi * 7000 * np.arange(15 * SR) / SR))
    add("Intermodulation SMPTE : 60 Hz + 7 kHz (4:1), crête −6 dBFS", "Spectre autour de 7 kHz : raies à 7 kHz ± 60, "
        "± 120 Hz… (intermodulation) ; elles doivent rester très basses.", st(smpte), ("peak", -6))
    add("1 kHz −20 dBFS en opposition de phase", "Corrélation proche de −1 (un canal inversé ici est normal) ; "
        "si la corrélation reste à +1, une voie inverse la phase.",
        st(sine(1000, -20, 15), -sine(1000, -20, 15)), ("tone", 1000, -20, -20))
    f1, f2, dur, lv = SWEEP
    sw = ess(f1, f2, dur, lv)
    for name, x, where in (("deux canaux", st(sw), "G et D"), ("gauche seul", st(sw, 0), "G"),
                           ("droite seul", st(0, sw), "D")):
        add(f"Balayage 20 Hz → 20 kHz {lv} dBFS, {name}", "Balayage sinusoïdal exponentiel de 10 s puis 5 s de "
            "silence : réponse impulsionnelle hors ligne (réponse en fréquence et phase, harmoniques, "
            "diaphonie, retard, réverbération) ; sur la page : niveau qui reste à peu près constant.",
            with_tail(x, SWEEP_TAIL), ("sweep", f1, f2, dur, lv, where), quiet=True)
    add("J-test 16 bits : 11 025 Hz −3 dBFS + 1 LSB à 229,7 Hz", "Gigue de l'horloge de l'ADC : raies de part et "
        "d'autre de 11 025 Hz, espacées de 229,7 Hz (hors ligne). Valeurs exactes, sans dither ; crête lue −6 dBFS "
        "(les échantillons tombent à 45° du sommet du sinus).",
        jtest(15), ("jtest", 11025, -3), exact=True)
    add("Sinus long : 3 150 Hz −10 dBFS", "Stabilité de l'horloge : fréquence mesurée (écart en ppm), pleurage "
        "et scintillement (variations lentes de la fréquence), hors ligne.",
        st(sine(3150, -10, 30)), ("tone", 3150, -10, -10))
    add("Salves de bruit rose : 1 s −20 dBFS RMS, 4 s de silence, cinq fois", "Temps de réponse des indicateurs ; "
        "retard de bout en bout ; traîne d'une réverbération (RT60 par octave, hors ligne).",
        bursts(5, 1.0, 4.0, -20), ("bursts", 5, 1.0, 4.0, -20), quiet=True)
    x, freqs = multitone(-20)
    add(f"Multiton : {len(freqs)} raies au tiers d'octave, −20 dBFS RMS", "Spectre : raies de même niveau de 20 Hz "
        "à 20 kHz ; entre les raies : bruit et distorsion du signal complet (TD+N), hors ligne.",
        x, ("multitone", MT_N, len(freqs), -20))
    add("Musique synthétisée (30 s)", "À écouter : effets, codecs, rééchantillonnage ; crête −1 dBFS.",
        music(30.0), ("music",))
    for ch, side in ((0, "gauche"), (1, "droite")):
        arrow = "G → D" if ch == 0 else "D → G"
        for f in XT_FREQS:
            s = sine(f, XT_LEVEL, XT_DUR)
            add(f"THD et diaphonie : {side} seul, {f:g} Hz {XT_LEVEL} dBFS", f"Le son doit être à {side.upper()}. "
                f"THD de cette voie (page : de 165 Hz à 10 kHz ; hors ligne en 96 kHz : jusqu'à 20 kHz) ; "
                f"diaphonie {arrow} à {f:g} Hz (page : au-dessus de 70 Hz).",
                st(s, 0) if ch == 0 else st(0, s),
                ("tone", f, XT_LEVEL, None) if ch == 0 else ("tone", f, None, XT_LEVEL))
    f1, f2, lv = CCIF
    add(f"Intermodulation CCIF : {f1 / 1000:g} kHz + {f2 / 1000:g} kHz (1:1), crête {lv + 6} dBFS",
        "Distorsion dans l'aigu, là où les harmoniques sortent de la bande : raies à 1 kHz (f2 − f1) et à 18 et "
        "21 kHz (2f1 − f2, 2f2 − f1) sur le spectre ; elles doivent rester très basses.",
        st(sine(f1, lv, 10) + sine(f2, lv, 10)), ("ccif", f1, f2, lv))
    add("Impulsions : gauche, droite, gauche, droite (une toutes les 6 s)", "Réponse dans le temps (hors ligne) : "
        "temps et niveau de chaque écho, ping-pong, traîne de la réverbération ; polarité absolue (impulsions "
        "positives) ; sur la page : crête à −3 dBFS.", impulses(), ("impulses", IMP_AT, IMP_EVERY, -3), quiet=True)
    add("Musique synthétisée sans réverbération (20 s)", "À écouter avec l'écho et la réverbération du moteur : "
        "le fichier n'a pas de réverbération, la traîne entendue est celle du moteur ; crête −1 dBFS.",
        music(20.0, reverb=False), ("music", "sèche"))
    add("Repère de synchro : fin", "Bruit blanc de 1 s (autre tirage que celui du début) : avec le premier, donne "
        "l'écart d'horloge entre le lecteur et l'ADC (recaler.py).", mark_track(marker(True)),
        ("marker", VERSION, "fin"), quiet=True)
    add("Silence numérique (fin)", "Retour au bruit de fond : comparer avec le début (dérive, bruit du lecteur en "
        "marche).", np.zeros((int(15 * SR), 2)), ("silence",), quiet=True)


# ---------------------------------------------------------------------------------------------------- sortie

def id3(title, artist, album):
    def frame(fid, txt):
        b = b"\x00" + txt.encode("latin-1")        # ISO-8859-1 : lu par les lecteurs anciens
        return fid.encode() + struct.pack(">I", len(b)) + b"\x00\x00" + b
    body = frame("TIT2", title) + frame("TPE1", artist) + frame("TALB", album) + frame("TRCK", "1")
    n = len(body)
    size = bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])
    return b"ID3\x03\x00\x00" + size + body


def main(out, plan):
    build()
    name = NAME
    parts, rows, t, keep = [], [], 0.0, []
    gap = np.zeros((int(GAP * SR), 2))
    for i, (title, read, x, check, exact) in enumerate(SEQ):
        if i:
            parts.append(gap)
            t += GAP
        rows.append((t, len(x) / SR, title, read, check))
        parts.append(x)
        if exact:
            keep.append((sum(len(p) for p in parts) - len(x), len(x)))
        t += len(x) / SR
    y = np.concatenate(parts)
    # 16 bits avec dither triangulaire (TPDF), sauf sur un canal muet, laissé à zéro numérique (silence, diaphonie),
    # et sur les valeurs entières exactes (J-test)
    d = (rng.random(y.shape) - rng.random(y.shape))
    d[y == 0] = 0
    for a, n in keep:
        d[a:a + n] = 0
    pcm = np.clip(np.round(y * 32767 + d), -32768, 32767).astype("<i2")
    if out.lower().endswith(".wav"):
        with wave.open(out, "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(pcm.tobytes())
        write_cue(out, rows, name)
        write_plan(plan, rows)
        print(f"{out} : {t / 60:.1f} min, {os.path.getsize(out) / 1e6:.1f} Mo, {len(rows)} plages")
        return
    import lameenc
    enc = lameenc.Encoder()
    enc.set_bit_rate(320)
    enc.set_in_sample_rate(SR)
    enc.set_channels(2)
    enc.set_quality(0)                      # meilleure qualité de l'encodeur
    mp3 = enc.encode(pcm.tobytes()) + enc.flush()
    with open(out, "wb") as f:
        f.write(id3(name, "AudioPiTx", "Bilan sonore"))
        f.write(mp3)
    write_plan(plan, rows)
    print(f"{out} : {t / 60:.1f} min, {len(mp3) / 1e6:.1f} Mo, {len(rows)} séquences")


def write_plan(plan, rows):
    with open(plan, "w", encoding="utf-8") as f:
        for t0, dur, title, read, check in rows:
            f.write(f"{int(t0 // 60):02d}:{int(t0 % 60):02d}\t{dur:4.0f} s\t{title}\t{read}\t{check}\n")


def ascii_txt(s):
    s = s.replace("\u2212", "-").replace("\u2192", "->")
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().replace('"', "'")[:80]


def write_cue(wav, rows, name=NAME):
    """Une plage par séquence (le silence qui suit reste dans la plage) ; titres en ASCII pour le CD-Text."""
    lines = ['PERFORMER "AudioPiTx"', f'TITLE "{name}"', f'FILE "{os.path.basename(wav)}" WAVE']
    for i, (t0, dur, title, read, check) in enumerate(rows, 1):
        fr = int(round(t0 * 75))                        # secteurs de 1/75 s
        lines += [f"  TRACK {i:02d} AUDIO", f'    TITLE "{ascii_txt(title)}"', '    PERFORMER "AudioPiTx"',
                  f"    INDEX 01 {fr // 4500:02d}:{fr // 75 % 60:02d}:{fr % 75:02d}"]
    with open(os.path.splitext(wav)[0] + ".cue", "w", encoding="ascii", newline="\r\n") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
