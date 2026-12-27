"""Égaliseur paramétrique : le moteur audio fait le traitement et la console l'affiche tant que ce plugin est activé.
Le plugin publie l'état de l'égaliseur, garde les 3 préréglages (rappel et enregistrement, depuis la console ou la
carte du plugin) et répond à ses boutons (bypass, remise à zéro)."""
import audiopitx_plugin as ap

NAMES = ("Graves", "Bas-médium", "Haut-médium", "Aigus")
SHORT = ("graves", "bas-médium", "haut-médium", "aigus")
SHELF = (1, 4)                                           # bandes qui peuvent être en plateau
# Un préréglage garde tout l'égaliseur sauf son bypass : pour chaque bande forme, gain, fréquence, largeur, kill et
# bypass de bande. Le gain général n'en fait plus partie (1.2.0) : c'est le gain de sortie de la carte Niveaux,
# appliqué par le moteur avec ou sans égaliseur ; un ancien préréglage qui le contient le garde sans le rappeler.
KEYS = tuple(f"b{i}_{k}" for i in range(1, 5)
             for k in (("shelf",) if i in SHELF else ()) + ("gain", "freq", "q", "kill", "byp"))
FLAT = {"b1_shelf": 1, "b1_gain": 0.0, "b1_freq": 100.0, "b1_q": 0.71, "b1_kill": 0, "b1_byp": 0,
        "b2_gain": 0.0, "b2_freq": 400.0, "b2_q": 1.0, "b2_kill": 0, "b2_byp": 0,
        "b3_gain": 0.0, "b3_freq": 2500.0, "b3_q": 1.0, "b3_kill": 0, "b3_byp": 0,
        "b4_shelf": 1, "b4_gain": 0.0, "b4_freq": 8000.0, "b4_q": 0.71, "b4_kill": 0, "b4_byp": 0}
# Préréglages d'usine : remplacés par « Rec » puis un numéro
FACTORY = [
    ("Loudness", dict(FLAT, b1_gain=5, b1_freq=90, b4_gain=4, b4_freq=9000)),
    ("Voix", dict(FLAT, b1_gain=-4, b1_freq=120, b2_gain=-2, b2_freq=300, b2_q=1.2, b3_gain=3, b3_q=0.9, b4_gain=1)),
    ("Chaleur", dict(FLAT, b1_gain=3, b1_freq=150, b2_gain=1.5, b2_freq=350, b2_q=0.8, b3_gain=-1.5,
                     b3_freq=3000, b4_gain=-2, b4_freq=7000)),
]


def db(v):
    return f"{v:+.1f} dB".replace(".", ",")


def hz(f):
    if f >= 1000:
        return f"{f / 1000:.{2 if f < 10000 else 1}f} kHz".replace(".", ",")
    return f"{round(f)} Hz"


def describe(v):
    parts = []
    for i, name in enumerate(SHORT, 1):
        p = f"b{i}_"
        if v.get(p + "byp"):
            continue
        if v.get(p + "kill"):
            parts.append(f"{name} kill")
        elif abs(v.get(p + "gain", 0)) >= 0.05:
            parts.append(f"{name} {db(v[p + 'gain'])} à {hz(v.get(p + 'freq', 0))}")
    return ", ".join(parts) or "à plat"


def same(k, a, b):
    """Le relevé du moteur arrondit (gain 0,01 dB, fréquence 0,1 Hz, Q 0,001)."""
    if k.endswith("_freq"):
        return abs(a - b) <= max(0.06, b * 0.002)
    return abs(a - b) <= (0.002 if k.endswith("_q") else 0.051)


PRESETS = ap.Presets(KEYS, FACTORY, FLAT, describe, same=same)


def show(eq):
    bands = []
    for i, name in enumerate(NAMES, 1):
        p = f"b{i}_"
        if eq.get(p + "byp"):
            continue
        val = "kill" if eq.get(p + "kill") else db(eq.get(p + "gain", 0))
        bands.append(f"{name} {val} à {hz(eq.get(p + 'freq', 0))}")
    data = {"bypass": bool(eq.get("bypass")), "bands": len(bands), **PRESETS.data(eq)}
    ap.status("En bypass" if eq.get("bypass") else "En service", True, data=data,
              Bandes=" · ".join(bands) or "toutes en bypass",
              Préréglage=PRESETS.label(eq))


def bypass(_):
    eq = ap.set_eq(bypass=0 if ap.eq().get("bypass") else 1)
    ap.log("Bypass " + ("activé" if eq.get("bypass") else "désactivé"))


def flat(_):
    ap.set_eq(**{f"b{i}_{k}": 0 for i in range(1, 5) for k in ("gain", "kill", "byp")})
    ap.log("Remise à zéro")


def main():
    ap.effect(PRESETS, {"bypass": bypass, "flat": flat}, show)


if __name__ == "__main__":
    main()
