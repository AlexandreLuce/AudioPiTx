"""Règle le volume de la source avant un bilan sonore : gain de la chaîne lu en direct sur les sinus du disque de test.

Usage : python3 regler_niveau.py ADRESSE_DU_PI [NIVEAU_DU_DISQUE|auto] [CIBLE]
        python3 regler_niveau.py --wav CAPTURE.wav [NIVEAU_DU_DISQUE|auto] [CIBLE]
  Sans NIVEAU_DU_DISQUE (ou « auto ») : chaque sinus du disque de test (generer_bilan.py, version 1) est reconnu
    d'après sa fréquence, ses voies et sa phase ; son niveau gravé est connu. Le disque se lit normalement, en
    répétition du disque entier (le disque gravé n'a qu'une plage). Le gain se lit sur les sinus de 400 Hz à 5 kHz,
    où la réponse de la chaîne est plate :
    - 1 kHz −20 dBFS sur les deux voies : plage 3 (passé 11 s de son) et plage en opposition de phase ;
    - 1 kHz −10 dBFS sur une voie, 500 Hz, 2 et 4 kHz et 3 150 Hz −10 dBFS sur les deux voies ;
    - 628, 997, 1 997 et 4 000 Hz −6 dBFS sur une voie ;
    soit une lecture au moins toutes les deux minutes. Les autres sinus (20 Hz à 19 kHz, J-test à 11 025 Hz)
    donnent la réponse de la chaîne par rapport à ce gain. Le 1 kHz des deux voies de l'escalier (−70 à −1 dBFS) et
    de la réponse en fréquence (−10 dBFS) n'est pas lu : son niveau gravé est ambigu.
  NIVEAU_DU_DISQUE : niveau d'un sinus en dBFS (crête), pour une autre source (générateur, autre disque) : tout
    sinus stable, sur une voie ou les deux, est pris à ce niveau.
  CIBLE : gain visé, en dB. Défaut −2,5 : le 0 dBFS du CD arrive à −2,5 dBFS sur la carte. Le disque monte jusqu'à
    −1 dBFS (escalier, musiques) : il reste 1,5 dB de marge avant la saturation, et les bilans restent comparables.
  --wav : lit une capture (capture_flux.py, WAV 16 ou 24 bits) au lieu du flux du Pi ; temps = position dans le
    fichier.
Une ligne par seconde : sinus reconnu, gain de chaque voie (niveau RMS du sinus + 3,01 dB − niveau gravé), écart à la
cible et sens où tourner le volume ; SATURATION dès qu'un échantillon touche la pleine échelle.
Un sinus est reconnu à ses périodes régulières (passages par zéro) et à son niveau stable dans la seconde : musique,
bruit, balayages et sons à deux raies (intermodulation, multiton) ne sont pas pris pour des sinus.
Lit le flux d'écoute du Pi (/api/listen, comme capture_flux.py) : 4,6 Mbit/s en 96 kHz / 24 bits stéréo ; sur un
Wi-Fi faible, le lancer sur le Pi lui-même (ADRESSE 127.0.0.1). Python 3 seul, sans module à installer.
"""
import math, operator, os, re, sys, time, urllib.request
from array import array

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from capture_flux import RATES  # noqa: E402
from wavio import open_wav  # noqa: E402

TOL = 0.2          # dB : écart à la cible jugé bon
BAND = (400.0, 5000.0)   # Hz : sinus qui donnent le gain (réponse plate) ; hors bande : réponse de la chaîne
MIN_DB = -60.0     # dBFS RMS : niveau minimal d'un sinus lu
SOLO_DB = 30.0     # dB : sinus d'une seule voie si l'autre voie est au moins aussi bas en dessous
REG = 0.02         # écart type relatif des périodes d'un sinus pur (passages par zéro)
STAB = 0.1         # dB : un niveau qui bouge davantage dans la seconde n'est pas lu (fondu, volume qu'on tourne)
LONG_S = 11        # s : un 1 kHz des deux voies en phase qui dure plus que les marches de l'escalier (10 s) : plage 3
KEEP_S = 120       # s : âge maximal du gain de l'autre voie, rappelé pendant un sinus d'une seule voie
STRIDE = {192000: 8, 96000: 4, 88200: 3, 48000: 2}     # puissance sur un échantillon sur n (44,1 kHz : tous)

# Sinus du disque de test, version 1 (generer_bilan.build()) : fréquence -> niveau gravé (dBFS crête)
BOTH = {f: -10.0 for f in (20, 31.5, 63, 125, 250, 500, 2000, 4000, 8000, 12500, 16000, 18000, 19000, 3150)}
BOTH[11025] = -3.0                 # J-test : Fs/4 à −3 dBFS (échantillons ±16 384, à 45° du sommet)
SOLO = {f: -6.0 for f in (21, 41, 82, 159, 314, 628, 997, 1997, 4000, 8000, 12500, 16000, 20000)}
SOLO[1000] = -10.0                 # 1 kHz sur une voie (câblage)
AMBIG = 1000                       # 1 kHz des deux voies : −20 (plage 3, opposition de phase), −10, escalier
SIDE = "GD"


def near(f, g):
    return abs(f - g) <= max(0.4, g * 0.0015)    # 997 et 1 000 Hz restent distincts (0,3 %)


def lookup(f, table):
    for g, lv in table.items():
        if near(f, g):
            return g, lv
    return None, None


# ---------------------------------------------------------------------------------------------------- mesure

def to16(raw, bits):
    """Échantillons entrelacés en 16 bits (les 16 bits de poids fort, petit-boutiste) : tranches d'octets faites en
    C, rapides en Python pur, même sur un Pi 2. 16 bits suffisent : un sinus lu est au-dessus de −60 dBFS."""
    if bits == 16:
        return bytes(raw)
    b = bytearray(len(raw) // 3 * 2)
    b[0::2], b[1::2] = raw[1::3], raw[2::3]
    return bytes(b)


def samples(b16):
    a = array("h")
    a.frombytes(b16)
    if sys.byteorder == "big":
        a.byteswap()
    return a


_SIGN = {}


def sign_table(hh):
    """Octet de poids fort -> « L » sous −hh, « m » de −hh à 0, « p » à partir de 0 (passages par zéro en C)."""
    if hh not in _SIGN:
        _SIGN[hh] = bytes(ord("L") if (b - 256 if b > 127 else b) < -hh else ord("m") if b > 127 else ord("p")
                          for b in range(256))
    return _SIGN[hh]


CROSS = re.compile(rb"Lm*p")


def period(x, hi, h, rate):
    """Fréquence d'un sinus pur d'après ses passages par zéro montants (hystérésis h, interpolation linéaire), None si
    les périodes ne sont pas régulières (bruit, musique, balayage, deux raies). hi : octets de poids fort de x."""
    if h >= 100:      # crête au-dessus de 1 000 (−30 dBFS) : passages trouvés par une expression régulière sur l'octet
        # de poids fort, hystérésis d'au moins un pas de cet octet (256, soit 10 à 25 % de la crête vers −30 dBFS)
        idx = [m.end() - 1 for m in CROSS.finditer(hi.translate(sign_table(max(1, int(h / 256)))))]
    else:             # sinus faible : boucle en Python (plus lente, rare)
        idx, armed = [], False
        for i in range(len(x)):
            v = x[i]
            if v < -h:
                armed = True
            elif armed and v >= 0:
                idx.append(i)
                armed = False
    idx = [i for i in idx if i > 0]
    if len(idx) < 7:
        return None
    # périodes régulières au début et à la fin de la fenêtre (300 passages au plus de chaque côté), et même
    # fréquence aux deux bouts : un balayage paraît régulier sur quelques dizaines de millisecondes, pas sur 0,5 s
    k = min(300, len(idx) // 2 + 1)
    # instant exact du zéro d'un sinus entre deux échantillons x0 < 0 <= x1, de pas de phase θ (fréquence d'après les
    # indices des passages) : x0 = A sin φ, x1 = A sin(φ + θ) -> φ = atan2(x0 sin θ, x1 − x0 cos θ), zéro à −φ/θ
    # après x0. L'interpolation linéaire se trompe de 2 à 4 % de période à 3 ou 4 échantillons par période.
    th = 2 * math.pi * (len(idx) - 1) / (idx[-1] - idx[0])
    s, c = math.sin(th), math.cos(th)
    freqs = []
    for part in (idx[:k], idx[-k:]):
        ts = [i - 1 - math.atan2(x[i - 1] * s, x[i] - x[i - 1] * c) / th for i in part]
        p = (ts[-1] - ts[0]) / (len(ts) - 1)
        if math.sqrt(sum((b - a - p) ** 2 for a, b in zip(ts, ts[1:])) / (len(ts) - 1)) > REG * p:
            return None
        freqs.append((ts[0], ts[-1], rate / p))
    if not near(freqs[0][2], freqs[1][2]):
        return None
    return rate * (len(idx) - 1) / (freqs[1][1] - freqs[0][0])


def channel(x, hi, rate):
    """(niveau RMS en dBFS, fréquence si sinus pur stable sinon None) sur une seconde d'une voie. Puissance sur un
    échantillon sur STRIDE : aucun sinus du disque ne s'y replie près de 0 ou de la moitié de la fréquence réduite
    (ex. 96 kHz / 4 = 24 kHz : 12,5 kHz se replie à 11,5 kHz, 500 Hz de 12 kHz)."""
    d = x[::STRIDE.get(rate, 1)]
    q = len(d) // 4
    m = sum(d) / len(d)
    pw = []
    for i in range(4):
        s = d[i * q:(i + 1) * q]
        pw.append(max(sum(map(operator.mul, s, s)) / q - m * m, 1e-9))
    full = 32768.0 ** 2
    dbs = [10 * math.log10(p / full) for p in pw]
    db = 10 * math.log10(sum(pw) / 4 / full)
    f = None
    if db > MIN_DB:
        half = len(x) // 2         # dernière demi-seconde : 10 périodes à 20 Hz
        f = period(x[half:], hi[half:], 0.1 * math.sqrt(2 * pw[3]), rate)
        # un quart de seconde qui ne contient pas un nombre entier de périodes : puissance du sinus pur juste à
        # 1/(2π c) près (c périodes) ; écart toléré entre deux quarts : STAB + 1,38/c dB (0,26 dB à 21 Hz)
        if f and max(dbs) - min(dbs) > STAB + 1.38 / (f * q * STRIDE.get(rate, 1) / rate):
            f = None
    return db, f


def analyse(b16, ch, rate):
    """Une seconde de son : voies (niveau, fréquence), sens de la corrélation entre voies, saturation (un
    échantillon à moins de 0,07 dB de la pleine échelle : octet de poids fort 0x7F ou 0x80)."""
    a = samples(b16)
    hi = b16[1::2]
    clip = b"\x7f" in hi or b"\x80" in hi
    k = min(ch, 2)
    x = [a[c::ch] for c in range(k)]
    h = [hi[c::ch] for c in range(k)]
    if k == 1:
        x, h = x * 2, h * 2
    v = [channel(x[c], h[c], rate) for c in range(2)]
    l, r = x[0][::8], x[1][::8]          # le signe suffit : en phase ou en opposition
    corr = sum(map(operator.mul, l, r))
    return v, corr, clip


def identify(v, corr):
    """Ce que joue le disque : (voies « GD », « G » ou « D », fréquence, en phase) ou None."""
    (dl, fl), (dr, fr) = v
    if fl and fr and near(fl, fr) and abs(dl - dr) < 6:
        return "GD", (fl + fr) / 2, corr >= 0
    if fl and dr < dl - SOLO_DB:
        return "G", fl, True
    if fr and dl < dr - SOLO_DB:
        return "D", fr, True
    return None


# ---------------------------------------------------------------------------------------------------- sources

def from_pi(host):
    """Secondes de son du flux d'écoute du Pi : (heure, échantillons 16 bits, voies, fréquence)."""
    r = urllib.request.urlopen(f"http://{host}/api/listen", timeout=10)
    buf, acc, n, fmt = b"", [], 0, None
    while True:
        data = r.read1(65536)
        if not data:
            sys.exit("flux interrompu par le Pi")
        buf += data
        o = 0
        while len(buf) - o >= 28:
            if buf[o:o + 4] != b"VBAN":
                j = buf.find(b"VBAN", o + 1)
                o = j if j >= 0 else len(buf)
                continue
            if buf[o + 4] & 0xE0:                # paquet de service
                o += 28
                continue
            nbs, ch, code = buf[o + 5] + 1, buf[o + 6] + 1, buf[o + 7] & 7
            bits = {1: 16, 2: 24}.get(code)
            if bits is None:
                sys.exit(f"format VBAN {code} non pris en charge (16I ou 24I attendus)")
            size = 28 + nbs * ch * bits // 8
            if len(buf) - o < size:
                break
            f = (RATES[buf[o + 4] & 0x1F], ch, bits)
            if f != fmt:
                fmt, acc, n = f, [], 0
            acc.append(buf[o + 28:o + size])
            n += nbs
            o += size
            if n >= fmt[0]:
                raw = b"".join(acc)
                k = fmt[0] * ch * bits // 8
                yield time.strftime("%H:%M:%S"), to16(raw[:k], bits), ch, fmt[0]
                acc, n = [raw[k:]], n - fmt[0]
        buf = buf[o:]


def from_wav(path):
    with open_wav(path) as w:
        rate, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
        if sw not in (2, 3):
            sys.exit(f"{path} : WAV 16 ou 24 bits attendu")
        t = 0
        while True:
            raw = w.readframes(rate)
            if len(raw) < rate * ch * sw:
                return
            yield f"{t // 60:02d}:{t % 60:02d}", to16(raw, sw * 8), ch, rate
            t += 1


# ---------------------------------------------------------------------------------------------------- réglage

def advice(gains, target):
    e = sum(gains) / len(gains) - target
    return "bon" if abs(e) <= TOL else (f"baisser de {e:.1f} dB" if e > 0 else f"monter de {-e:.1f} dB")


def main():
    args = sys.argv[1:]
    wav = None
    if "--wav" in args:
        i = args.index("--wav")
        if i + 1 >= len(args):
            sys.exit(__doc__)
        wav = args.pop(i + 1)
        args.pop(i)
    elif not args:
        sys.exit(__doc__)
    else:
        host = args.pop(0)
    disc = None if not args or args[0].lower() == "auto" else float(args[0])
    target = float(args[1]) if len(args) > 1 else -2.5
    tty = sys.stdout.isatty()
    if not tty and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")        # sortie redirigée sous Windows : pas de page de code 1252
    what = "sinus du disque de test reconnus" if disc is None else f"tout sinus stable pris à {disc:g} dBFS"
    print(f"{what}, gain visé {target:+.1f} dB (± {TOL:.1f}) ; Ctrl+C pour finir", flush=True)

    last = [None, None]          # dernier gain lu de chaque voie : (gain, instant)
    seg, seg_len, width = None, 0, 0
    for tick, (stamp, a, ch, rate) in enumerate(from_wav(wav) if wav else from_pi(host)):
        now = tick                   # secondes de son reçues : les âges restent justes même si le flux prend du retard
        v, corr, clip = analyse(a, ch, rate)
        it = identify(v, corr)
        nominal = lv = None
        if it is not None:
            where, f, inphase = it
            if disc is not None:
                lv = disc
            elif where == "GD" and near(f, AMBIG):
                nominal = AMBIG
            else:
                nominal, lv = lookup(f, BOTH if where == "GD" else SOLO)
        # plage en cours : voies, fréquence gravée (ou mesurée, au demi-hertz), phase
        key = None if it is None else (where, nominal or round(2 * f) / 2, inphase)
        seg_len = seg_len + 1 if key is not None and key == seg else 1
        new_seg, seg = key != seg, key
        sides = [] if it is None else ([0, 1] if where == "GD" else [SIDE.index(where)])
        txt, gains = "", None
        if it is None:
            txt = "pas de sinus stable (musique, bruit, balayage, silence)"
        else:
            fl = f"{nominal:g}" if nominal else (f"{f:.1f}" if f < 100 else f"{f:.0f}")
            lab = f"{fl} Hz {'G+D' if where == 'GD' else where + ' seul'}" + ("" if inphase else " opposés")
            if disc is not None:
                nominal = f
            elif nominal == AMBIG and where == "GD":
                lv = -20.0 if not inphase or seg_len >= LONG_S else None
                if lv is None:
                    txt = f"{lab} : niveau gravé ambigu (escalier, réponse) ; plage 3 lue après {LONG_S} s de son"
            elif lv is None:
                txt = f"{lab} : sinus absent du disque de test (autre source : donner son niveau)"
            if lv is not None and seg_len < 2:
                txt, lv = f"{lab} : sinus reconnu, mesure à la seconde suivante", None
            if lv is not None:
                gains = {c: v[c][0] + 3.01 - lv for c in sides}
                txt = f"{lab} ({lv:g} dBFS) : " + "  ".join(f"{SIDE[c]} {g:+6.2f} dB" for c, g in gains.items())
                if len(gains) == 2:
                    txt += f"  (écart G/D {abs(gains[0] - gains[1]):.2f} dB)"
                inband = disc is not None or BAND[0] <= nominal <= BAND[1]
                if inband:
                    for c, g in gains.items():
                        last[c] = (g, now)
                    other = [c for c in (0, 1) if c not in gains and last[c] and now - last[c][1] <= KEEP_S]
                    for c in other:
                        txt += f"  ({SIDE[c]} {last[c][0]:+.2f} dB il y a {now - last[c][1]:.0f} s)"
                    txt += f"  →  {advice(list(gains.values()), target)}"
                else:         # réponse de la chaîne : écart au gain de la même voie (sinon de l'autre), lu il y a 15 min au plus
                    ref = [last[c][0] if last[c] and now - last[c][1] <= 900 else None for c in (0, 1)]
                    ref = [r if r is not None else ref[1 - c] for c, r in enumerate(ref)]
                    if any(r is not None for r in ref):
                        txt += "  →  réponse " + "  ".join(f"{SIDE[c]} {g - ref[c]:+.1f} dB" for c, g in gains.items())
                    txt += f"  (hors de {BAND[0]:.0f} Hz – {BAND[1] / 1000:g} kHz : pas de réglage)"
        if clip:
            txt += "  ⚠ SATURATION : baisser le volume"
        line = f"{stamp}  {txt}"
        if tty:       # une ligne par plage : réécrite chaque seconde, la suivante commence sous elle
            if new_seg and tick:
                print(flush=True)
                width = 0
            print("\r" + line.ljust(width), end="", flush=True)
            width = len(line)
        else:
            print(line, flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
