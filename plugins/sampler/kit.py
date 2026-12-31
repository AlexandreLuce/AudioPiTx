"""Kit d'usine du Sampler : tous ses sons sont calculés ici, aucun ne vient d'un disque, d'une machine ou d'une banque du commerce.

    python3 kit.py DOSSIER      écrit la banque (bank) et chaque son en WAV, à écouter

Python seul, sans numpy : le plugin le lance une fois, à son premier démarrage, et garde le résultat. Même résultat à chaque fois
(tirages au sort à graine fixe). Une voie, 48 kHz, 16 bits ; chaque son est aussi gardé à 24 kHz, pour être joué aigu sans repliement.
Format de la banque : smp_bankf_t de sampler.h."""
import array, itertools, math, random, struct, sys, time, zlib

FS = 48000
VERSION = 1                                              # à changer avec les sons : la banque gardée est alors refaite
MAGIC, SOUNDS_MAX, BYTES_MAX = 0x31424D53, 128, 8 << 20
HEAD = struct.Struct("<4I384I")
TAU = 2 * math.pi


# ------------------------------------------------------------------ ne pas gêner : travailler un peu, dormir autant
WORK = .01                                               # secondes de calcul d'affilée, au plus, à un morceau de boucle près
rest = {"sleep": None, "since": 0.0}


def gentle(sleep):
    """À appeler avant un long calcul fait pendant que le reste joue : sleep(secondes) est appelé souvent, pour la moitié du temps au moins."""
    rest.update(sleep=sleep, since=time.perf_counter())


def flow(x, n=250):
    """Les éléments de x, dans l'ordre ; entre deux morceaux de n, une pause si le calcul a assez duré."""
    def pieces():
        for i in range(0, len(x), n):
            d = time.perf_counter() - rest["since"]
            if rest["sleep"] and d > WORK:
                rest["sleep"](d)
                rest["since"] = time.perf_counter()
            yield x[i:i + n]
    return itertools.chain.from_iterable(pieces())


# ------------------------------------------------------------------ outils : listes de nombres, autour de 1
def count(sec):
    return int(sec * FS)


def noise(sec, seed):
    r = random.Random(seed).random
    return [r() * 2 - 1 for _ in flow(range(count(sec)))]


def decay(x, tau, hold=0.0):
    """Déclin exponentiel, après « hold » secondes."""
    e, k, h, out = 1.0, math.exp(-1 / (tau * FS)), count(hold), []
    for i, v in enumerate(flow(x)):
        out.append(v * e)
        if i >= h:
            e *= k
    return out


def sweep(sec, hi, lo, fall, tau):
    """Sinus dont la hauteur descend de hi à lo (constante de temps fall), et qui s'éteint."""
    p, d, kd, e, ke, out, sin = 0.0, (hi - lo) / FS, math.exp(-1 / (fall * FS)), 1.0, math.exp(-1 / (tau * FS)), [], math.sin
    base = lo / FS
    for _ in flow(range(count(sec))):
        out.append(sin(TAU * p) * e)
        p += base + d
        d *= kd
        e *= ke
    return out


def biquad(x, kind, f, q=0.707):
    w = TAU * f / FS
    c, al = math.cos(w), math.sin(w) / (2 * q)
    b0, b1 = {"lp": ((1 - c) / 2, 1 - c), "hp": ((1 + c) / 2, -1 - c), "bp": (al, 0.0)}[kind]
    a0 = 1 + al
    b0, b1, b2, a1, a2 = b0 / a0, b1 / a0, (-b0 if kind == "bp" else b0) / a0, -2 * c / a0, (1 - al) / a0
    z1 = z2 = 0.0
    out = []
    for v in flow(x):
        y = b0 * v + z1
        z1 = b1 * v - a1 * y + z2
        z2 = b2 * v - a2 * y
        out.append(y)
    return out


def mix(*parts):
    """[(son, niveau, départ en secondes)] additionnés."""
    out = [0.0] * max(len(x) + count(t) for x, _, t in parts)
    for x, g, t in parts:
        o = count(t)
        out[o:o + len(x)] = [a + g * b for a, b in zip(flow(out[o:o + len(x)]), x)]
    return out


def drive(x, g):
    tanh = math.tanh
    return [tanh(v * g) for v in flow(x)]


def room(x, sec, g=0.25):
    """Quelques premiers échos d'une petite pièce."""
    return mix((x, 1, 0), *((x, g * (0.8 - 0.13 * i) * (-1) ** i, t) for i, t in enumerate((0.0113, 0.0197, 0.0291, 0.0407))))[:count(sec)]


def done(x, peak=0.9, fade=0.004, keep=False):
    """Crête à peak, fin en fondu (sauf keep : la fin est dans une boucle), en 16 bits."""
    g = peak * 32767 / max(max(flow(x)), -min(flow(x)), 1e-9)
    n = 0 if keep else min(count(fade), len(x))
    k = len(x) - n
    return array.array("h", itertools.chain((round(v * g) for v in flow(x[:k])), (round(v * g * (n - i) / n) for i, v in enumerate(flow(x[k:])))))


def table(harmonics):
    """Une période sur 2048 valeurs, d'après le niveau de chaque harmonique."""
    return [sum(a * math.sin(TAU * h * i / 2048) for h, a in enumerate(harmonics, 1)) for i in flow(range(2048))]


def chord(sec, freqs, tab):
    """Plusieurs oscillateurs à fréquences entières : le tout se répète exactement chaque seconde."""
    out = [0.0] * count(sec)
    for n, f in enumerate(freqs):
        s, o = f * 2048 / FS, n * 397
        out = [v + tab[int(o + i * s) & 2047] for i, v in enumerate(flow(out))]
    return out


# ------------------------------------------------------------------ sons
def metal(sec):
    """Six carrés désaccordés : la matière des cymbales."""
    st = [f / FS for f in (263.0, 400.0, 421.0, 474.0, 587.0, 845.0)]
    a, b, c, d, e, f = st
    return [(i * a % 1 < .5) + (i * b % 1 < .5) + (i * c % 1 < .5) + (i * d % 1 < .5) + (i * e % 1 < .5) + (i * f % 1 < .5) - 3.0 for i in flow(range(count(sec)))]


def pluck(sec, f, seed):
    """Corde pincée (Karplus-Strong)."""
    n = round(FS / f)
    line, out, k = biquad(noise(n / FS + 1e-6, seed), "lp", 5000), [], 0
    line = line[:n]
    last = 0.0
    for _ in flow(range(count(sec))):
        v = line[k]
        out.append(v)
        line[k] = 0.497 * (v + last)
        last = v
        k = k + 1 if k + 1 < n else 0
    return out


def fm(sec, f, ratio, index, tau, fall):
    sin, out, e, i, ke, ki, a, b = math.sin, [], 1.0, index, math.exp(-1 / (tau * FS)), math.exp(-1 / (fall * FS)), TAU * f / FS, TAU * f * ratio / FS
    for n in flow(range(count(sec))):
        out.append(sin(a * n + i * sin(b * n)) * e)
        e *= ke
        i *= ki
    return out


BASS = 734                                               # période de la basse : 65,4 Hz, un do


def bass():
    """Basse tenue : l'attaque brillante s'assombrit, puis huit périodes identiques, à boucler."""
    def one(top):
        return [sum(math.sin(TAU * h * i / BASS) / h / (1 + (h / top) ** 4) for h in range(1, 40)) for i in flow(range(BASS), 50)]
    bright, dark = one(16), one(4)
    n, k, e, out = BASS * 40, math.exp(-1 / (.09 * FS)), 1.0, []
    for i in flow(range(n)):
        j = i % BASS
        if i >= n - BASS * 9:                            # fin de l'attaque ramenée exactement à zéro avant la boucle
            e *= max(0.0, 1 - (i - n + BASS * 9) / BASS)
        out.append(dark[j] + (bright[j] - dark[j]) * e + .5 * e * dark[j])
        e *= k
    return out


def groove(s):
    """Boucle de deux mesures à 90 à la noire, jouée avec les sons du kit : 256000 trames, seize croches de 16000."""
    step, out = 8000, [0.0] * (256000 + FS * 2)
    score = {"kick1": "1..1 .... ..1. .... 1..1 .... .11. ...1", "snare1": ".... 1... .... 1... .... 1... .... 1..1", "hat": "1.1. 1.1. 1.1. 1.11 1.1. 1.1. 1.1. 1...",
             "open": ".... .... .... .... .... .... .... ..1.", "shaker": "1111 1111 1111 1111 1111 1111 1111 1111", "rim": ".... ...1 .1.. .... .... ...1 .... ...."}
    gain = {"kick1": 1.0, "snare1": .8, "hat": .28, "open": .25, "shaker": .12, "rim": .3}
    for name, bits in score.items():
        x = s[name]
        for k, c in enumerate(bits.replace(" ", "")):
            if c == "1":
                o = k * step + (k & 1) * 900             # léger balancement
                g = gain[name] * (1 if k % 4 == 0 or name in ("kick1", "snare1") else .7) / 32768
                out[o:o + len(x)] = [a + g * b for a, b in zip(flow(out[o:o + len(x)]), x)]
    tail = out[256000:]                                  # ce qui dépasse revient au début : la boucle tourne sans trou
    out = out[:256000]
    out[:len(tail)] = [a + b for a, b in zip(out, flow(tail))]
    return drive(out, 1.15)


def recipes():
    """[(clé, nom, fabrication)] dans l'ordre de la banque. Une fabrication reçoit les sons déjà faits."""
    saw = [1 / h for h in range(1, 9)]
    soft = [1, .45, .3, .12, .08, .05]
    minor = (131, 156, 196, 233)                         # do mineur 7
    ring = {}

    def cym(sec, *f):
        """Métal filtré, une fois le filtre établi : sans cela, son premier à-coup couvrirait le son."""
        ring.setdefault("m", metal(1.55))
        return biquad(ring["m"][:count(sec + .03)], *f)[count(.03):]
    return [
        ("kick1", "Grosse caisse", lambda s: done(drive(mix((sweep(.5, 190, 52, .018, .11), 1, 0), (decay(biquad(noise(.02, 1), "lp", 3500), .003), .5, 0)), 1.8))),
        ("kick2", "Grosse caisse sourde", lambda s: done(drive(sweep(.65, 130, 44, .03, .17), 1.3))),
        ("snare1", "Caisse claire", lambda s: done(room(mix((sweep(.16, 260, 185, .01, .045), .7, 0), (sweep(.12, 400, 330, .01, .03), .35, 0),
                                                            (decay(biquad(noise(.3, 2), "hp", 1500), .06), .75, 0)), .36))),
        ("snare2", "Caisse claire sèche", lambda s: done(drive(mix((sweep(.1, 330, 220, .008, .03), .8, 0), (decay(biquad(noise(.18, 3), "bp", 3800, .6), .035), 1.6, 0)), 1.5))),
        ("rim", "Bord de caisse", lambda s: done(mix((sweep(.06, 1750, 1700, .01, .006), 1, 0), (sweep(.06, 520, 480, .01, .012), .6, 0)))),
        ("clap", "Claquement de mains", lambda s: done(room(mix(*((decay(biquad(noise(.03, 10 + i), "bp", 1250, 1.1), .005), 1, t) for i, t in enumerate((0, .011, .022))),
                                                                (decay(biquad(noise(.28, 14), "bp", 1150, .9), .055), .8, .031)), .38, .2))),
        ("hat", "Charleston fermé", lambda s: done(decay(cym(.09, "hp", 7500, .9), .016), .7)),
        ("pedal", "Charleston au pied", lambda s: done(decay(cym(.12, "hp", 6000, .8), .028), .55)),
        ("open", "Charleston ouvert", lambda s: done(decay(cym(.65, "hp", 7000, .8), .16), .7, .03)),
        ("crash", "Cymbale", lambda s: done(decay(mix((cym(1.5, "hp", 4500), .7, 0), (biquad(noise(1.5, 4), "hp", 5500), .5, 0)), .38), .8, .1)),
        ("ride", "Cymbale ride", lambda s: done(mix((decay(cym(1.1, "bp", 5200, 1.2), .3), .8, 0), (fm(.5, 2960, 1.41, .8, .12, .05), .25, 0)), .7, .08)),
        ("tom1", "Tom grave", lambda s: done(mix((sweep(.55, 140, 82, .04, .14), 1, 0), (decay(biquad(noise(.2, 5), "lp", 900), .04), .3, 0)))),
        ("tom2", "Tom médium", lambda s: done(mix((sweep(.48, 200, 120, .035, .12), 1, 0), (decay(biquad(noise(.2, 6), "lp", 1100), .04), .3, 0)))),
        ("tom3", "Tom aigu", lambda s: done(mix((sweep(.4, 280, 172, .03, .1), 1, 0), (decay(biquad(noise(.2, 7), "lp", 1400), .035), .3, 0)))),
        ("shaker", "Shaker", lambda s: done([v * min(1, i / 1400) for i, v in enumerate(flow(decay(biquad(noise(.13, 8), "bp", 7800, 1.1), .02, .03)))], .6)),
        ("tamb", "Tambourin", lambda s: done(mix((decay(biquad(noise(.28, 9), "hp", 8000), .03), .6, 0), (decay(cym(.28, "bp", 9200, 4), .06), 1.6, 0)), .7)),
        ("bell", "Cloche à vache", lambda s: done(decay(biquad([(i * 540 / FS % 1 < .5) + (i * 800 / FS % 1 < .5) - 1.0 for i in flow(range(count(.4)))], "bp", 1700, .8), .07), .7)),
        ("conga1", "Conga grave", lambda s: done(sweep(.35, 235, 190, .012, .08))),
        ("conga2", "Conga aiguë", lambda s: done(mix((sweep(.28, 400, 330, .01, .06), 1, 0), (decay(biquad(noise(.03, 15), "bp", 2200), .004), .6, 0)))),
        ("claves", "Claves", lambda s: done(sweep(.1, 2550, 2500, .01, .014), .8)),
        ("snap", "Claquement de doigts", lambda s: done(room(decay(biquad(noise(.12, 16), "bp", 2300, 2.2), .014), .18, .3))),
        ("scratch", "Scratch", lambda s: done([v * math.sin(math.pi * i / count(.24)) * (.55 + .45 * math.sin(TAU * (6 + 40 * abs(i / count(.24) - .4)) * i / count(.24)))
                                               for i, v in enumerate(flow(biquad(noise(.24, 17), "bp", 1500, 1.3)))])),
        ("sub", "Basse 808 longue", lambda s: done(drive(sweep(1.3, 130, 65.4, .012, .42), 1.25), .9, .05)),
        ("bass", "Basse tenue", lambda s: done(bass(), .8, keep=True)),
        ("piano", "Piano électrique", lambda s: done(mix((fm(1.6, 261.63, 1, 1.1, .5, .35), 1, 0), (fm(1.6, 261.63, 14, .35, .16, .05), .4, 0)), .8, .1)),
        ("strings", "Cordes tenues", lambda s: done([v * min(1, i / 9600) for i, v in enumerate(flow(chord(1.25, [f + d for f in minor for d in (-1, 0, 1)], table(soft))))], .7, keep=True)),
        ("stab", "Accord court", lambda s: done(decay(biquad(chord(.7, [2 * f + d for f in minor for d in (0, 2)], table(saw)), "lp", 3200, 1.2), .14), .8, .03)),
        ("chime", "Carillon", lambda s: done(fm(1.4, 1046.5, 3.51, 2.2, .35, .3), .6, .08)),
        ("pluck", "Corde pincée", lambda s: done(biquad(pluck(1.1, 261.63, 18), "hp", 60), .8, .05)),
        ("rise", "Souffle montant", lambda s: done([v * (i / FS) ** 2 for i, v in enumerate(flow(biquad(noise(1, 19), "bp", 4200, .8)))], .7)),
        ("loop", "Boucle 90", lambda s: done(groove(s), .9, keep=True)),
    ]


def halve(x):
    """Le même son à 24 kHz : passe-bas demi-bande à phase nulle (47 points), une trame sur deux, à la même place."""
    ks = range(1, 24, 2)
    h = [math.sin(math.pi * k / 2) / (math.pi * k) * (.54 + .46 * math.cos(math.pi * k / 24)) for k in ks]
    g = 1 / (.5 + 2 * sum(h))
    n, z = len(x) // 2, [0] * 24
    y = z + list(flow(x)) + z + [0, 0]
    out = [.5 * v for v in flow(y[24:24 + 2 * n:2])]
    for k, c in zip(ks, h):
        out = [o + c * (a + b) for o, a, b in zip(flow(out), y[24 - k:24 - k + 2 * n:2], y[24 + k:24 + k + 2 * n:2])]
    return array.array("h", (max(-32768, min(32767, round(v * g))) for v in flow(out)))


def build(progress=lambda part: None):
    """(banque, [(clé, nom, longueur)]) ; progress reçoit l'avancement, de 0 à 1."""
    made, out, r = {}, [], recipes()
    pcm, table_ = array.array("h", [0, 0]), []
    for i, (key, name, f) in enumerate(r):
        progress(i / len(r))
        x = made[key] = f(made)
        at = len(pcm)
        pcm.extend(x)
        pcm.extend([0] * 5)
        half = len(pcm)
        pcm.extend(halve(x))
        pcm.extend([0] * 5)
        table_ += [at, len(x), half]
        out.append((key, name, len(x)))
    if sys.byteorder == "big":
        pcm.byteswap()
    data = pcm.tobytes()
    ident = zlib.crc32(data, VERSION) or 1               # le même kit garde son numéro : le moteur ne le relit pas
    head = HEAD.pack(MAGIC, ident, len(pcm), len(r), *table_, *[0] * (3 * (SOUNDS_MAX - len(r))))
    bank = head + struct.pack("<I", zlib.crc32(data, zlib.crc32(head))) + data
    if len(r) > SOUNDS_MAX or len(bank) > BYTES_MAX:
        raise ValueError("banque trop grande")
    progress(1)
    return bank, out


def check(bank):
    """Le numéro de cette banque, ou 0 si elle est abîmée ou faite par une autre version de ce programme."""
    if not HEAD.size + 4 < len(bank) <= BYTES_MAX:
        return 0
    v, data = HEAD.unpack_from(bank), memoryview(bank)[HEAD.size + 4:]
    good = v[0] == MAGIC and v[2] * 2 == len(data) and v[3] == len(recipes()) and struct.unpack_from("<I", bank, HEAD.size)[0] == zlib.crc32(data, zlib.crc32(bank[:HEAD.size]))
    return v[1] if good and v[1] == (zlib.crc32(data, VERSION) or 1) else 0


def outline(bank, n=160):
    """([longueur de chaque son], [son contour : n crêtes de 0 à 99])."""
    s = sounds(bank)
    return [len(x) for x in s], [[max(max(y), -min(y)) * 99 >> 15 for y in (x[i * len(x) // n:max(i * len(x) // n + 1, (i + 1) * len(x) // n)] for i in flow(range(n), 8))] for x in s]


def sounds(bank):
    """Les trames de chaque son d'une banque."""
    v = HEAD.unpack_from(bank)
    pcm = array.array("h", bank[HEAD.size + 4:])
    return [pcm[v[4 + 3 * i]:v[4 + 3 * i] + v[5 + 3 * i]] for i in range(v[3])]


if __name__ == "__main__":
    import os, time, wave
    t0 = time.process_time()
    bank_, list_ = build()
    print(f"{len(list_)} sons, {len(bank_) / 1e6:.2f} Mo, fabriqués en {time.process_time() - t0:.1f} s, numéro {struct.unpack_from('<I', bank_, 4)[0]:08x}")
    if len(sys.argv) > 1:
        os.makedirs(sys.argv[1], exist_ok=True)
        with open(os.path.join(sys.argv[1], "bank"), "wb") as f_:
            f_.write(bank_)
        for (key_, name_, n_), x_ in zip(list_, sounds(bank_)):
            with wave.open(os.path.join(sys.argv[1], key_ + ".wav"), "wb") as w_:
                w_.setparams((1, 2, FS, 0, "NONE", ""))
                w_.writeframes(x_.tobytes())
