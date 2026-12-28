"""Essais du module irproto du plugin Télécommande infrarouge : codage puis décodage de chaque protocole, avec et
sans erreur de mesure, et codes Pronto. Lancer : python3 tools/ir/test_irproto.py"""
import os, random, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "plugins", "ir"))
import irproto as ir  # noqa: E402

random.seed(1)
fails = 0


def jitter(t, amount):
    """Erreur de mesure d'un récepteur : impulsions allongées, pauses raccourcies, bruit."""
    out = []
    for i, x in enumerate(t):
        x = x + (60 if i % 2 == 0 else -60) * amount + random.uniform(-0.08, 0.08) * x * amount
        out.append(max(10, int(x)))
    return out


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"ÉCHEC {name} : {got} au lieu de {want}")


def flat(frames):
    out = []
    for t, gap in frames:
        out += [*t, gap]
    return out[:-1]                 # la pause après la dernière trame n'est pas relevée


for p, (label, hz, dmax, smax, fmax) in ir.PROTOCOLS.items():
    for k in range(200):
        d = random.randint(0, dmax)
        f = random.randint(0, fmax)
        s = random.randint(0, smax) if smax is not None and random.random() < 0.6 else -1
        code = ir.check({"p": p, "d": d, "s": s, "f": f})
        if p in ("rc5x",):
            continue                                       # codé seulement (relevé brut à l'apprentissage)
        for amount in (0, 1):
            hz2, frames = ir.encode(code, repeats=2)
            got = ir.decode(jitter(flat(frames), amount))
            want = dict(code)
            # S par défaut : rendu en -1 au décodage
            if p == "pioneer":                              # même trame que NEC à 40 kHz, trame répétée
                want["p"] = "nec2"
            check(f"{p} {code} écart {amount}", got, want)

# Trames : bornes du pilote (impulsion en premier et en dernier, durées positives)
for p in ir.PROTOCOLS:
    for t, gap in ir.encode({"p": p, "d": 1, "s": 1, "f": 1})[1]:
        assert len(t) % 2 == 1 and all(x > 0 for x in t) and gap >= 5000, (p, t, gap)

# Pronto : RC5 (notice Marantz), relevé brut NEC
check("pronto 5000", ir.parse_pronto("5000 0073 0000 0001 0010 000C"), {"p": "rc5", "d": 16, "s": -1, "f": 12})
hz, frames = ir.encode({"p": "nec1", "d": 122, "f": 29})
unit = 1e6 / 38400
seq = [round(x / unit) for x in frames[0][0]] + [round(frames[0][1] / unit)]
pr = "0000 %04X %04X 0000 " % (round(1e6 / 38400 / 0.241246), len(seq) // 2) + " ".join("%04X" % x for x in seq)
check("pronto 0000 NEC", ir.parse_pronto(pr), {"p": "nec1", "d": 122, "s": -1, "f": 29})

# Relevé inconnu : gardé brut
raw = ir.raw_from([3000, 1000, 500, 1000, 500, 30000, 3000, 1000, 500, 1000, 500])
check("brut", (raw["t"], raw["gap"]), ([3000, 1000, 500, 1000, 500], 30000))

# Nombres infinis (« 1e999 » en JSON) : refusés comme un code faux, pas une erreur du plugin
for bad in ({"p": "raw", "t": [float("inf")]}, {"p": "raw", "t": [500], "hz": float("inf")}, {"p": "nec1", "d": float("inf"), "f": 1}):
    try:
        res = ir.check(bad)
    except ir.CodeError:
        res = "refusé"
    check(f"nombre infini {bad}", res, "refusé")

print("irproto :", "tout est bon" if not fails else f"{fails} échec(s)")
sys.exit(1 if fails else 0)
