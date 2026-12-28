"""Protocoles infrarouges : codage (code -> durées d'impulsions) et décodage (durées -> code), sans bibliothèque.

Un code est un dictionnaire, dans la notation de la base IRDB et d'IrScrutinizer (IRP) :
    {"p": "nec1", "d": 122, "s": -1, "f": 29}        protocole, appareil (D), sous-appareil (S, -1 : valeur par
                                                      défaut du protocole), fonction (F)
    {"p": "raw", "hz": 38000, "t": [9000, 4500, …], "gap": 40000}   relevé brut : durées en µs (impulsion, pause,
                                                      impulsion…), pause après la trame
Les durées sont en microsecondes ; une trame commence et finit par une impulsion (porteuse allumée).
"""
import re

# nom -> libellé, porteuse (Hz), bornes de D, S (None : pas de sous-appareil), F
PROTOCOLS = {
    "nec1": ("NEC", 38400, 255, 255, 255),
    "nec2": ("NEC (trame répétée)", 38400, 255, 255, 255),
    "necx1": ("NECx (Samsung)", 38400, 255, 255, 255),
    "necx2": ("NECx (trame répétée)", 38400, 255, 255, 255),
    "pioneer": ("Pioneer", 40000, 255, 255, 255),
    "sony12": ("Sony 12 bits", 40000, 31, None, 127),
    "sony15": ("Sony 15 bits", 40000, 255, None, 127),
    "sony20": ("Sony 20 bits", 40000, 31, 255, 127),
    "rc5": ("Philips RC5", 36000, 31, None, 127),
    "rc5x": ("Philips RC5 étendu", 36000, 31, 127, 63),
    "rc6": ("Philips RC6", 36000, 255, None, 255),
    "denon": ("Denon / Sharp", 38000, 31, None, 255),
    "denon-k": ("Denon (Kaseikyo)", 37000, 15, 15, 4095),
    "panasonic": ("Panasonic / Technics (Kaseikyo)", 37000, 255, 255, 255),
    "jvc": ("JVC", 38000, 255, None, 255),
}
# Noms de la base IRDB et des fichiers Flipper -> nom ici
ALIASES = {"nec": "nec1", "necext": "nec1", "nec1": "nec1", "nec2": "nec2", "necx": "necx1", "necx1": "necx1",
           "necx2": "necx2", "samsung32": "necx1", "pioneer": "pioneer", "sony12": "sony12", "sirc": "sony12",
           "sony15": "sony15", "sirc15": "sony15", "sony20": "sony20", "sirc20": "sony20", "rc5": "rc5",
           "rc5x": "rc5x", "rc6": "rc6", "denon": "denon", "sharp": "denon", "denon-k": "denon-k",
           "panasonic": "panasonic", "kaseikyo": "panasonic", "jvc": "jvc"}
NEC_FAMILY = ("nec1", "nec2", "necx1", "necx2", "pioneer")    # S par défaut : 255 - D (NEC) ou D (NECx)
MAX_RAW = 400                               # durées dans un relevé brut
MAX_US = 200000


class CodeError(ValueError):
    pass


def check(code):
    """Code vérifié et ramené à sa forme normale ; CodeError sinon."""
    if not isinstance(code, dict):
        raise CodeError("code invalide")
    p = str(code.get("p", "")).lower()
    if p == "raw":
        t = code.get("t")
        if not isinstance(t, list) or not 1 <= len(t) <= MAX_RAW or len(t) % 2 == 0:
            raise CodeError(f"relevé brut : nombre impair de durées attendu (1 à {MAX_RAW})")
        try:
            t = [int(round(float(x))) for x in t]
            hz = int(code.get("hz") or 38000)
            gap = int(code.get("gap") or 40000)
        except (TypeError, ValueError, OverflowError):      # OverflowError : 1e999 en JSON
            raise CodeError("relevé brut : nombres attendus") from None
        if any(not 5 <= x <= MAX_US for x in t):
            raise CodeError("relevé brut : durées entre 5 µs et 200 ms")
        if hz and not 20000 <= hz <= 60000:
            raise CodeError("porteuse entre 20 et 60 kHz (0 : sans porteuse)")
        return {"p": "raw", "hz": hz, "t": t, "gap": max(5000, min(gap, MAX_US))}
    p = ALIASES.get(p, p)
    if p not in PROTOCOLS:
        raise CodeError(f"protocole inconnu : {code.get('p')}")
    _, _, dmax, smax, fmax = PROTOCOLS[p]
    try:
        d = int(code.get("d"))
        f = int(code.get("f"))
        s = int(code.get("s", -1) if code.get("s") not in (None, "") else -1)
    except (TypeError, ValueError, OverflowError):
        raise CodeError("appareil et fonction : nombres attendus") from None
    if not 0 <= d <= dmax:
        raise CodeError(f"appareil (D) entre 0 et {dmax}")
    if not 0 <= f <= fmax:
        raise CodeError(f"fonction (F) entre 0 et {fmax}")
    if smax is None:
        s = -1
    elif not -1 <= s <= smax:
        raise CodeError(f"sous-appareil (S) entre 0 et {smax} (-1 : par défaut)")
    elif s < 0 and p not in NEC_FAMILY:
        s = 0                               # pas de valeur calculée par défaut hors NEC
    elif p in NEC_FAMILY and s == (d if p.startswith("necx") else 255 - d):
        s = -1                              # valeur par défaut : une seule écriture du même code
    return {"p": p, "d": d, "s": s, "f": f}


def describe(code):
    """Texte court : « NEC 122.29 », « NEC 122.109.5 », « relevé brut, 67 durées »."""
    if code["p"] == "raw":
        return f"relevé brut, {len(code['t'])} durées, {code['hz'] / 1000:g} kHz"
    name = PROTOCOLS[code["p"]][0]
    s = f".{code['s']}" if code.get("s", -1) >= 0 else ""
    return f"{name} {code['d']}{s}.{code['f']}"


# ------------------------------------------------------------------ codage

def _lsb(v, n):
    return [(v >> i) & 1 for i in range(n)]


def _msb(v, n):
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


def _distance(bits, u, zero, one):
    """Codage par la durée des pauses : impulsion u puis pause zero·u ou one·u (NEC, Denon, Kaseikyo, JVC)."""
    out = []
    for b in bits:
        out += [u, (one if b else zero) * u]
    return out


def _manchester(halves):
    """Demi-bits signés (+ impulsion, - pause) -> durées : demi-bits voisins de même signe fusionnés, pause du début
    retirée. Renvoie (durées, pause de fin)."""
    out = []
    for h in halves:
        if out and (out[-1] > 0) == (h > 0):
            out[-1] += h
        else:
            out.append(h)
    while out and out[0] < 0:
        out.pop(0)
    tail = 0
    while out and out[-1] < 0:
        tail -= out.pop()
    return [abs(x) for x in out], tail


TOGGLE = {}                                 # (protocole, appareil) -> bit T de RC5 / RC6, inversé à chaque appui


def _toggle(p, d):
    TOGGLE[(p, d)] = t = 1 - TOGGLE.get((p, d), 1)
    return t


def encode(code, repeats=0):
    """(porteuse Hz, trames) : chaque trame est (durées, pause après en µs). repeats : répétitions en plus de la
    première trame (touche maintenue). Les trames s'envoient une par une, la pause se fait en attendant."""
    code = check(code)
    p = code["p"]
    if p == "raw":
        return code["hz"], [(code["t"], code["gap"])] * (1 + repeats)
    d, s, f = code["d"], code["s"], code["f"]
    hz = PROTOCOLS[p][1]
    frames = []

    def period(t, total):                  # trame suivie de la pause qui complète la période voulue
        return t, max(total - sum(t), 5000)

    if p in NEC_FAMILY:
        u = 564
        if s < 0:
            s = d if p.startswith("necx") else 255 - d
        head = [8 * u, 8 * u] if p.startswith("necx") else [16 * u, 8 * u]
        bits = _lsb(d, 8) + _lsb(s, 8) + _lsb(f, 8) + _lsb(f ^ 0xFF, 8)
        main = period(head + _distance(bits, u, 1, 3) + [u], 108000)
        if p == "nec1":
            rep = period([16 * u, 4 * u, u], 108000)
        elif p == "necx1":
            rep = period([8 * u, 8 * u, u, (3 if d & 1 else 1) * u, u], 108000)
        else:
            rep = main
        frames = [main] + [rep] * repeats
    elif p.startswith("sony"):
        u = 600
        bits = _lsb(f, 7) + (_lsb(d, 5) if p == "sony12" else _lsb(d, 8) if p == "sony15" else _lsb(d, 5) + _lsb(s, 8))
        t = [4 * u, u]
        for b in bits:
            t += [(2 if b else 1) * u, u]
        frame = period(t[:-1], 45000)
        frames = [frame] * max(3, 1 + repeats)     # au moins trois trames : les appareils Sony attendent la répétition
    elif p in ("rc5", "rc5x"):
        u = 889
        tg = _toggle(p, d)
        if p == "rc5":
            bits = [1, 1 - (f >> 6 & 1), tg] + _msb(d, 5) + _msb(f & 63, 6)
            halves = [h for b in bits for h in ((-u, u) if b else (u, -u))]
        else:
            first = [1, 1 - (s >> 6 & 1), tg] + _msb(d, 5)
            halves = [h for b in first for h in ((-u, u) if b else (u, -u))] + [-4 * u]
            halves += [h for b in _msb(s & 63, 6) + _msb(f, 6) for h in ((-u, u) if b else (u, -u))]
        t, _ = _manchester(halves)
        frames = [period(t, 114000)] * (1 + repeats)
    elif p == "rc6":
        u = 444
        tg = _toggle(p, d)
        halves = [6 * u, -2 * u, u, -u] + [-u, u] * 3                    # en-tête, bit de départ, mode 0
        halves += [2 * u, -2 * u] if tg else [-2 * u, 2 * u]            # bit de basculement, double largeur
        halves += [h for b in _msb(d, 8) + _msb(f, 8) for h in ((u, -u) if b else (-u, u))]
        t, _ = _manchester(halves)
        frames = [period(t, 107000)] * (1 + repeats)
    elif p == "denon":
        u = 264
        a = _distance(_lsb(d, 5) + _lsb(f, 8) + [0, 0], u, 3, 7) + [u]
        b = _distance(_lsb(d, 5) + _lsb(f ^ 0xFF, 8) + [1, 1], u, 3, 7) + [u]
        frames = [(a, 165 * u), (b, 165 * u)] * (1 + repeats)
    elif p in ("denon-k", "panasonic"):
        u = 432
        if p == "panasonic":
            data = _lsb(2, 8) + _lsb(32, 8) + _lsb(d, 8) + _lsb(s, 8) + _lsb(f, 8) + _lsb(d ^ s ^ f, 8)
        else:
            chk = ((d << 4) ^ s ^ (f << 4) ^ (f >> 4)) & 0xFF
            data = _lsb(84, 8) + _lsb(50, 8) + _lsb(0, 4) + _lsb(d, 4) + _lsb(s, 4) + _lsb(f, 12) + _lsb(chk, 8)
        frames = [([8 * u, 4 * u] + _distance(data, u, 1, 3) + [u], 173 * u)] * (1 + repeats)
    elif p == "jvc":
        u = 525
        body = _distance(_lsb(d, 8) + _lsb(f, 8), u, 1, 3) + [u]
        frames = [([16 * u, 8 * u] + body, 45 * u)] + [(body, 45 * u)] * repeats
    return hz, frames


# ------------------------------------------------------------------ décodage

def _near(x, ref, tol=0.35):
    return abs(x - ref) <= ref * tol


def split_frames(durations, gap=5500):
    """Durées reçues (impulsion, pause, impulsion…) -> trames séparées par une pause de plus de gap µs : liste de
    (durées de la trame, pause qui la suit ou None). 5,5 ms : plus que la plus longue pause dans une trame (en-tête
    NEC 4,5 ms, RC5 étendu 5,3 ms), moins que la plus courte entre deux trames (Sony 20 bits : 6 ms)."""
    frames, cur = [], []
    for i, x in enumerate(durations):
        if i % 2 == 1 and x > gap:
            if cur:
                frames.append((cur, x))
            cur = []
        elif cur or i % 2 == 0:
            cur.append(x)
    if cur:
        if len(cur) % 2 == 0:
            cur.pop()
        frames.append((cur, None))
    return [(f, g) for f, g in frames if f]


def _bits_distance(t, u, zero, one, n):
    """n bits codés par la longueur des pauses (lsb en premier) à partir de t[0] (impulsion) ; None sinon."""
    if len(t) < 2 * n + 1:
        return None
    v = 0
    for i in range(n):
        m, sp = t[2 * i], t[2 * i + 1]
        if not _near(m, u, 0.45):
            return None
        if _near(sp, one * u, 0.3):
            v |= 1 << i
        elif not _near(sp, zero * u, 0.45):
            return None
    if not _near(t[2 * n], u, 0.45):
        return None
    return v


def _halves(t, u, maxk=6):
    """Durées -> demi-bits (+1 impulsion, -1 pause) pour le codage Manchester ; None si une durée ne tombe pas sur
    un multiple de u."""
    out = []
    for i, x in enumerate(t):
        k = round(x / u)
        if not 1 <= k <= maxk or abs(x - k * u) > 0.35 * u * max(1, k / 2):
            return None
        out += [1 if i % 2 == 0 else -1] * k
    return out


def decode_frame(t):
    """Code reconnu dans une trame (durées commençant par une impulsion), ou None."""
    n = len(t)
    if n < 3:
        return None
    m0, s0 = t[0], t[1]
    # NEC : en-tête 9 ms / 4,5 ms, 32 bits ; NECx : 4,5 ms / 4,5 ms
    for head, p in ((16, "nec1"), (8, "necx1")):
        if _near(m0, head * 564, 0.2) and _near(s0, 8 * 564, 0.2) and n >= 67:
            v = _bits_distance(t[2:], 564, 1, 3, 32)
            if v is None:
                continue
            d, s, f, nf = v & 0xFF, v >> 8 & 0xFF, v >> 16 & 0xFF, v >> 24 & 0xFF
            if nf != f ^ 0xFF:
                return None
            default = d if p == "necx1" else 255 - d
            return {"p": p, "d": d, "s": -1 if s == default else s, "f": f}
    # JVC : en-tête 8,4 ms / 4,2 ms, 16 bits
    if _near(m0, 16 * 525, 0.12) and _near(s0, 8 * 525, 0.2) and 33 <= n < 67:
        v = _bits_distance(t[2:], 525, 1, 3, 16)
        if v is not None:
            return {"p": "jvc", "d": v & 0xFF, "s": -1, "f": v >> 8}
    # Kaseikyo (Panasonic, Technics, Denon récents) : 3,5 ms / 1,7 ms, 48 bits
    if _near(m0, 8 * 432, 0.2) and _near(s0, 4 * 432, 0.25) and n >= 99:
        v = _bits_distance(t[2:], 432, 1, 3, 48)
        if v is not None:
            b = [(v >> (8 * i)) & 0xFF for i in range(6)]
            if b[0] == 2 and b[1] == 32 and b[5] == b[2] ^ b[3] ^ b[4]:
                return {"p": "panasonic", "d": b[2], "s": b[3], "f": b[4]}
            if b[0] == 84 and b[1] == 50:
                d, s, f = v >> 20 & 15, v >> 24 & 15, v >> 28 & 4095
                if (v >> 40 & 0xFF) == ((d << 4) ^ s ^ (f << 4) ^ (f >> 4)) & 0xFF:
                    return {"p": "denon-k", "d": d, "s": s, "f": f}
    # RC6 mode 0 : en-tête 2,7 ms / 0,9 ms, Manchester à 444 µs
    if _near(m0, 6 * 444, 0.2) and _near(s0, 2 * 444, 0.3):
        h = _halves(t[2:], 444)
        if h is not None:
            h += [-1] * (44 - len(h)) if len(h) < 44 else []
            if len(h) == 44 and h[0:2] == [1, -1] and h[2:8] == [-1, 1] * 3 and h[8:12] in ([1, 1, -1, -1], [-1, -1, 1, 1]):
                v = 0
                for i in range(16):
                    a, b = h[12 + 2 * i], h[13 + 2 * i]
                    if a == b:
                        return None
                    v = v << 1 | (1 if a > 0 else 0)
                return {"p": "rc6", "d": v >> 8, "s": -1, "f": v & 0xFF}
    # Sony : en-tête 2,4 ms / 0,6 ms, 12, 15 ou 20 bits codés par la longueur des impulsions
    # (en-tête plus court que celui de RC6, 2,7 ms : tolérance réduite)
    if _near(m0, 2400, 0.13) and _near(s0, 600, 0.4) and n in (25, 31, 41) \
            and all(_near(t[i], 600, 0.45) for i in range(3, n, 2)):
        bits = []
        for i in range(2, n, 2):
            if _near(t[i], 1200, 0.3):
                bits.append(1)
            elif _near(t[i], 600, 0.45):
                bits.append(0)
            else:
                return None
        v = sum(b << i for i, b in enumerate(bits))
        f = v & 127
        if len(bits) == 12:
            return {"p": "sony12", "d": v >> 7, "s": -1, "f": f}
        if len(bits) == 15:
            return {"p": "sony15", "d": v >> 7, "s": -1, "f": f}
        return {"p": "sony20", "d": v >> 7 & 31, "s": v >> 12, "f": f}
    # Denon / Sharp : sans en-tête, 15 bits, impulsions de 264 µs
    if n == 31 and _near(m0, 264, 0.45):
        v = _bits_distance(t, 264, 3, 7, 15)
        if v is not None and (v >> 13) in (0, 3):
            d, f = v & 31, v >> 5 & 0xFF
            return {"p": "denon", "d": d, "s": -1, "f": f if (v >> 13) == 0 else f ^ 0xFF, "_second": (v >> 13) == 3}
    # RC5 : Manchester à 889 µs, 14 bits (le premier demi-bit, une pause, est invisible)
    if _near(m0, 889, 0.35) or _near(m0, 1778, 0.25):
        h = _halves(t, 889, 2)
        if h is not None:
            h = [-1] + h
            if len(h) == 27:
                h.append(-1)
            if len(h) == 28:
                bits = []
                for i in range(14):
                    a, b = h[2 * i], h[2 * i + 1]
                    if a == b:
                        return None
                    bits.append(1 if b > 0 else 0)
                if bits[0] == 1:
                    d = sum(b << (4 - i) for i, b in enumerate(bits[3:8]))
                    f = sum(b << (5 - i) for i, b in enumerate(bits[8:14])) | ((1 - bits[1]) << 6)
                    return {"p": "rc5", "d": d, "s": -1, "f": f}
    return None


def is_nec_repeat(t):
    return len(t) == 3 and _near(t[0], 9024, 0.2) and _near(t[1], 2256, 0.3)


def decode(durations):
    """Code reconnu dans un relevé (plusieurs trames possibles), ou None. Pour NEC, distingue la répétition courte
    (nec1) de la trame répétée (nec2)."""
    frames = split_frames(durations)
    for i, (t, _) in enumerate(frames):
        c = decode_frame(t)
        if c is None:
            continue
        if c.pop("_second", False):
            continue                         # Denon : seconde moitié (fonction inversée), la première suffit
        if c["p"] in ("nec1", "necx1") and i + 1 < len(frames):
            nxt = decode_frame(frames[i + 1][0])
            if nxt and nxt.get("f") == c["f"] and nxt.get("d") == c["d"]:
                c["p"] = "nec2" if c["p"] == "nec1" else "necx2"
        return c
    return None


def raw_from(durations, hz=38000):
    """Relevé brut d'une touche inconnue : première trame, durées arrondies à 10 µs, pause mesurée."""
    frames = split_frames(durations)
    if not frames:
        return None
    t, gap = frames[0]
    t = [max(10, int(round(x / 10.0)) * 10) for x in t][:MAX_RAW]
    if len(t) % 2 == 0:
        t.pop()
    return check({"p": "raw", "hz": hz, "t": t, "gap": gap or 40000})


# ------------------------------------------------------------------ Pronto

def parse_pronto(text):
    """Code Pronto (hexadécimal, comme dans les notices et sur Remote Central) -> code. Formats 0000 (relevé brut),
    5000 (RC5), 5001 (RC5 étendu), 6000 (RC6), 900A (NEC)."""
    words = re.findall(r"[0-9A-Fa-f]{4}", text or "")
    if len(words) < 4 or len(re.sub(r"[\s0-9A-Fa-f]", "", text)) > 0:
        raise CodeError("code Pronto : groupes de 4 chiffres hexadécimaux attendus")
    w = [int(x, 16) for x in words]
    kind, fcode, n1, n2 = w[:4]
    body = w[4:]
    if kind == 0x0000:
        if not fcode or len(body) != 2 * (n1 + n2) or not n1 + n2:
            raise CodeError("code Pronto 0000 : longueur incohérente")
        unit = fcode * 0.241246                 # µs par période de porteuse
        hz = int(round(1e6 / unit))
        once, rep = body[:2 * n1], body[2 * n1:]
        seq = once or rep
        t = [max(5, int(round(x * unit))) for x in seq]
        c = decode(t)
        if c:
            return check(c)
        gap = t.pop()                            # dernière pause : jusqu'à la trame suivante
        return check({"p": "raw", "hz": hz, "t": t, "gap": gap})
    if kind in (0x5000, 0x5001, 0x6000) and len(body) >= 2:
        if kind == 0x5000:
            return check({"p": "rc5", "d": body[0], "f": body[1]})
        if kind == 0x5001 and len(body) >= 3:
            return check({"p": "rc5x", "d": body[0], "s": body[1], "f": body[2]})
        return check({"p": "rc6", "d": body[0], "f": body[1]})
    if kind == 0x900A and len(body) >= 2:
        return check({"p": "nec1", "d": body[0] >> 8, "s": body[0] & 0xFF, "f": body[1] >> 8})
    raise CodeError("code Pronto : format non pris en charge (0000, 5000, 5001, 6000, 900A)")
