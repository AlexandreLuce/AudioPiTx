"""Fichier MP3 de bilan des performances sonores (lecteur CD/USB -> entrée ligne AudioPiTx -> plugin Analyse audio).

44,1 kHz, 16 bits, stéréo : MP3 CBR 320 kbit/s (clé USB) ou WAV (CD audio, avec un fichier .cue : une plage par
séquence). Usage : python generer_bilan.py SORTIE.mp3|SORTIE.wav PLAN.tsv
Il faut numpy, plus lameenc pour le MP3. PLAN.tsv : temps, durée, titre et relevés de chaque séquence.

Tirage aléatoire à graine fixe : le WAV est le même à chaque fois, octet pour octet (MD5 du WAV de 7 min 37 s :
e083f4dc093932ca957016cb2e91db44). Une capture peut donc toujours être comparée au fichier d'origine.
Mode d'emploi : page « Essais de qualité » du wiki.
"""
import os, struct, sys, unicodedata, wave
import numpy as np

SR = 44100
GAP = 2.0          # silence entre deux séquences (s)
FADE = 0.02        # fondu d'entrée et de sortie (s)
rng = np.random.default_rng(20261221)


def db(x):
    return 10 ** (x / 20)


def fade(x):
    n = int(FADE * SR)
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


# (titre, à lire sur la page Analyse audio, signal stéréo float, gain nominal pour le contrôle)
SEQ = []


def add(title, read, x, check=None, quiet=False):
    SEQ.append((title, read, x if quiet else fade(x.copy()), check))


add("Silence numérique", "Bruit de fond (dBFS RMS) G/D, ronflement 50 Hz et harmoniques, composante continue. "
    "Référence de bruit : rien ne sort du lecteur.", np.zeros((int(20 * SR), 2)), ("silence",), quiet=True)
add("1 kHz −20 dBFS, deux canaux en phase", "Niveau de référence ; déséquilibre G/D ; THD, THD+N, rapport signal/bruit "
    "du sinus ; corrélation proche de +1.", st(sine(1000, -20, 20)), ("tone", 1000, -20, -20))
for lv in (-70, -60, -40, -30, -20, -12, -6, -3, -1):
    add(f"Escalier de niveau : 1 kHz {lv} dBFS", "Niveau mesuré (linéarité : écart constant avec la valeur du fichier) ; "
        "THD+N ; à −1 et −3 dBFS : voyant de saturation (sinon : marge avant écrêtage de l'ADC).",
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
    add(f"Réponse en fréquence : {f:g} Hz −10 dBFS", "Niveau du sinus (écart avec 1 kHz = réponse en fréquence de "
        "la chaîne) ; THD au-dessus de 165 Hz.", st(sine(f, -10, 10)), ("tone", f, -10, -10))
smpte = 0.4 * np.sin(2 * np.pi * 60 * np.arange(15 * SR) / SR) + 0.1 * np.sin(2 * np.pi * 7000 * np.arange(15 * SR) / SR)
add("Intermodulation SMPTE : 60 Hz + 7 kHz (4:1), crête −6 dBFS", "Spectre autour de 7 kHz : raies à 7 kHz ± 60, "
    "± 120 Hz… (intermodulation) ; elles doivent rester très basses.", st(smpte), ("peak", -6))
add("1 kHz −20 dBFS en opposition de phase", "Corrélation proche de −1 (un canal inversé ici est normal) ; "
    "si la corrélation reste à +1, une voie inverse la phase.",
    st(sine(1000, -20, 35), -sine(1000, -20, 35)), ("tone", 1000, -20, -20))
add("Silence numérique (fin)", "Retour au bruit de fond : comparer avec le début (dérive, bruit du lecteur en marche).",
    np.zeros((int(15 * SR), 2)), ("silence",), quiet=True)


def id3(title, artist, album):
    def frame(fid, txt):
        b = b"\x00" + txt.encode("latin-1")        # ISO-8859-1 : lu par les lecteurs anciens
        return fid.encode() + struct.pack(">I", len(b)) + b"\x00\x00" + b
    body = frame("TIT2", title) + frame("TPE1", artist) + frame("TALB", album) + frame("TRCK", "1")
    n = len(body)
    size = bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])
    return b"ID3\x03\x00\x00" + size + body


def main(out, plan):
    parts, rows, t = [], [], 0.0
    gap = np.zeros((int(GAP * SR), 2))
    for i, (title, read, x, check) in enumerate(SEQ):
        if i:
            parts.append(gap)
            t += GAP
        rows.append((t, len(x) / SR, title, read, check))
        parts.append(x)
        t += len(x) / SR
    y = np.concatenate(parts)
    # 16 bits avec dither triangulaire (TPDF), sauf sur un canal muet, laissé à zéro numérique (silence, diaphonie)
    d = (rng.random(y.shape) - rng.random(y.shape))
    d[y == 0] = 0
    pcm = np.clip(np.round(y * 32767 + d), -32768, 32767).astype("<i2")
    if out.lower().endswith(".wav"):
        with wave.open(out, "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(pcm.tobytes())
        write_cue(out, rows)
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
        f.write(id3("Bilan sonore - signaux de test", "AudioPiTx", "Bilan sonore"))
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


def write_cue(wav, rows):
    """Une plage par séquence (le silence qui suit reste dans la plage) ; titres en ASCII pour le CD-Text."""
    lines = ['PERFORMER "AudioPiTx"', 'TITLE "Bilan sonore - signaux de test"',
             f'FILE "{os.path.basename(wav)}" WAVE']
    for i, (t0, dur, title, read, check) in enumerate(rows, 1):
        fr = int(round(t0 * 75))                        # secteurs de 1/75 s
        lines += [f"  TRACK {i:02d} AUDIO", f'    TITLE "{ascii_txt(title)}"', '    PERFORMER "AudioPiTx"',
                  f"    INDEX 01 {fr // 4500:02d}:{fr // 75 % 60:02d}:{fr % 75:02d}"]
    with open(os.path.splitext(wav)[0] + ".cue", "w", encoding="ascii", newline="\r\n") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
