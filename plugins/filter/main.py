"""Filtre résonant double : le moteur audio fait le traitement (deux filtres en série, chacun avec son kill) et la
console l'affiche tant que ce plugin est activé. Le plugin publie l'état des filtres, garde les 3 préréglages (les
deux filtres ensemble ; rappel et enregistrement, depuis la console ou la carte du plugin) et répond à ses boutons
(bypass et kill de chaque filtre, type suivant, par défaut)."""
import audiopitx_plugin as ap

TYPES = ("Passe-bas", "Passe-haut", "Passe-bande")
DEFAULT = {"flt_bypass": 1, "flt_type": 0, "flt_slope": 0, "flt_freq": 1000.0, "flt_res": 25.0, "flt_gain": 0.0,
           "flt_kill": 0, "flt2_bypass": 1, "flt2_type": 1, "flt2_slope": 0, "flt2_freq": 150.0, "flt2_res": 25.0,
           "flt2_gain": 0.0, "flt2_kill": 0}
# Un préréglage : les deux filtres, bypass de chacun compris (rappeler un préréglage donne exactement son son) ; pas
# les kills, gestes du direct
KEYS = tuple(f"{p}_{k}" for p in ("flt", "flt2") for k in ("bypass", "type", "slope", "freq", "res", "gain"))
INTS = {k for k in KEYS if k.endswith(("_bypass", "_type", "_slope"))}
# Préréglages d'usine : remplacés par « Rec » puis un numéro
FACTORY = [
    ("Sourdine", {"flt_bypass": 0, "flt_type": 0, "flt_slope": 1, "flt_freq": 700.0, "flt_res": 15.0, "flt_gain": 0.0,
                  "flt2_bypass": 1, "flt2_type": 1, "flt2_slope": 0, "flt2_freq": 150.0, "flt2_res": 25.0, "flt2_gain": 0.0}),
    ("Téléphone", {"flt_bypass": 0, "flt_type": 0, "flt_slope": 1, "flt_freq": 3200.0, "flt_res": 35.0, "flt_gain": 2.0,
                   "flt2_bypass": 0, "flt2_type": 1, "flt2_slope": 1, "flt2_freq": 400.0, "flt2_res": 35.0, "flt2_gain": 0.0}),
    ("Fenêtre DJ", {"flt_bypass": 0, "flt_type": 0, "flt_slope": 1, "flt_freq": 6000.0, "flt_res": 55.0, "flt_gain": -2.0,
                    "flt2_bypass": 0, "flt2_type": 1, "flt2_slope": 1, "flt2_freq": 120.0, "flt2_res": 55.0, "flt2_gain": 0.0}),
]


def hz(f):
    if f >= 1000:
        return f"{f / 1000:.{2 if f < 10000 else 1}f} kHz".replace(".", ",")
    return f"{round(f)} Hz"


def describe1(v, p):
    if v.get(f"{p}_bypass"):
        return "bypass"
    t = int(v.get(f"{p}_type", 0))
    desc = (f"{TYPES[t] if 0 <= t < 3 else TYPES[0]} {hz(v.get(f'{p}_freq', 1000))} "
            f"{24 if v.get(f'{p}_slope') else 12} dB, résonance {round(v.get(f'{p}_res', 0))} %")
    gain = v.get(f"{p}_gain", 0)
    if gain:
        desc += f", {gain:+g} dB".replace(".", ",")
    return desc


def describe(v):
    return f"1 : {describe1(v, 'flt')} · 2 : {describe1(v, 'flt2')}"


def migrate(v):
    """Préréglage d'une version 1.x (un seul filtre, sans bypass) : filtre 1 en service, filtre 2 en bypass."""
    return v if "flt2_type" in v else dict(v, flt_bypass=0, **{k: DEFAULT[k] for k in KEYS if k.startswith("flt2_")})


PRESETS = ap.Presets(KEYS, FACTORY, DEFAULT, describe, INTS, migrate=migrate)


def show(eq):
    data = {"bypass": bool(eq.get("flt_bypass")), "bypass2": bool(eq.get("flt2_bypass")),
            "kill": bool(eq.get("flt_kill")), "kill2": bool(eq.get("flt2_kill")),
            "type": int(eq.get("flt_type", 0)), "type2": int(eq.get("flt2_type", 1)), **PRESETS.data(eq)}
    on = [n for n, p in (("1", "flt"), ("2", "flt2")) if not eq.get(f"{p}_bypass")]
    ap.status("En bypass" if not on else "Filtre " + " et ".join(on) + " en service", True, data=data,
              Réglage=describe(eq), Préréglage=PRESETS.label(eq))


def switch(act):
    """Bypass ou kill d'un des deux filtres : « bypass », « bypass2 », « kill », « kill2 »."""
    key = ("flt2_" if act.endswith("2") else "flt_") + act.rstrip("2")
    eq = ap.set_eq(**{key: 0 if ap.eq().get(key) else 1})
    ap.log(f"Filtre {2 if act.endswith('2') else 1} : {act.rstrip('2')} " + ("enclenché" if eq.get(key) else "relâché"))


def next_type(act):
    key = "flt2_type" if act == "type2" else "flt_type"
    eq = ap.set_eq(**{key: (int(ap.eq().get(key, 0)) + 1) % 3})
    ap.log(f"Filtre {2 if act == 'type2' else 1} : " + TYPES[int(eq.get(key, 0))])


def reset(_):
    ap.set_eq(**DEFAULT)
    ap.log("Réglages par défaut")


def main():
    ap.effect(PRESETS, {"bypass": switch, "bypass2": switch, "kill": switch, "kill2": switch, "type": next_type,
                        "type2": next_type, "reset": reset}, show)


if __name__ == "__main__":
    main()
