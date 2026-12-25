"""Égaliseur paramétrique : le moteur audio fait le traitement et la console l'affiche tant que ce plugin est activé.
Le plugin publie l'état de l'égaliseur, garde les 3 préréglages (rappel et enregistrement, depuis la console ou la
carte du plugin) et répond à ses boutons (bypass, remise à zéro)."""
import json
import os
import time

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
NP = 3
# Préréglages d'usine : remplacés par « Rec » puis un numéro
FACTORY = [
    ("Loudness", dict(FLAT, b1_gain=5, b1_freq=90, b4_gain=4, b4_freq=9000)),
    ("Voix", dict(FLAT, b1_gain=-4, b1_freq=120, b2_gain=-2, b2_freq=300, b2_q=1.2, b3_gain=3, b3_q=0.9, b4_gain=1)),
    ("Chaleur", dict(FLAT, b1_gain=3, b1_freq=150, b2_gain=1.5, b2_freq=350, b2_q=0.8, b3_gain=-1.5,
                     b3_freq=3000, b4_gain=-2, b4_freq=7000)),
]
FILE = os.path.join(ap.STATE_DIR, "presets.json")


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


def load():
    """Les 3 préréglages : [{"name", "values"}] ; d'usine si le fichier manque ou est abîmé."""
    out = [{"name": n, "values": dict(v)} for n, v in FACTORY]
    try:
        with open(FILE, encoding="utf-8") as f:
            saved = json.load(f)
        if not isinstance(saved, list):
            raise ValueError("fichier abîmé")
        for i, p in enumerate(saved[:NP]):
            if isinstance(p, dict) and isinstance(p.get("values"), dict):
                vals = {k: float(p["values"][k]) for k in KEYS if isinstance(p["values"].get(k), (int, float))}
                if len(vals) == len(KEYS):
                    out[i] = {"name": str(p.get("name") or f"Préréglage {i + 1}")[:40], "values": vals}
    except (OSError, ValueError, TypeError):
        pass
    return out


def save(presets):
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(presets, f, ensure_ascii=False, indent=1)
    os.replace(tmp, FILE)


def same(k, a, b):
    """Le relevé du moteur arrondit (gain 0,01 dB, fréquence 0,1 Hz, Q 0,001)."""
    if k.endswith("_freq"):
        return abs(a - b) <= max(0.06, b * 0.002)
    return abs(a - b) <= (0.002 if k.endswith("_q") else 0.051)


def current(eq, presets):
    """Numéro (1 à 3) du préréglage identique au réglage en cours, ou 0."""
    for i, p in enumerate(presets):
        if all(same(k, float(eq.get(k, FLAT[k])), float(p["values"][k])) for k in KEYS):
            return i + 1
    return 0


def show(eq, presets):
    bands = []
    for i, name in enumerate(NAMES, 1):
        p = f"b{i}_"
        if eq.get(p + "byp"):
            continue
        val = "kill" if eq.get(p + "kill") else db(eq.get(p + "gain", 0))
        bands.append(f"{name} {val} à {hz(eq.get(p + 'freq', 0))}")
    cur = current(eq, presets)
    data = {"bypass": bool(eq.get("bypass")), "bands": len(bands), "preset": cur}
    for i, p in enumerate(presets, 1):                   # le statut n'admet que des valeurs simples
        data[f"p{i}"], data[f"p{i}d"] = p["name"], describe(p["values"])
    ap.status("En bypass" if eq.get("bypass") else "En service", True, data=data,
              Bandes=" · ".join(bands) or "toutes en bypass",
              Préréglage=f"{cur} ({presets[cur - 1]['name']})" if cur else "aucun (réglage modifié)")


def main():
    last = 0.0
    presets = load()
    while not ap.stopping.is_set():
        act = ap.command()
        try:
            if act == "bypass":
                eq = ap.set_eq(bypass=0 if ap.eq().get("bypass") else 1)
                ap.log("Bypass " + ("activé" if eq.get("bypass") else "désactivé"))
                last = 0
            elif act == "flat":
                z = {}
                for i in range(1, 5):
                    z.update({f"b{i}_gain": 0, f"b{i}_kill": 0, f"b{i}_byp": 0})
                ap.set_eq(**z)
                ap.log("Remise à zéro")
                last = 0
            elif act and act.startswith("preset") and act[6:].isdigit() and 1 <= int(act[6:]) <= NP:
                p = presets[int(act[6:]) - 1]
                ap.set_eq(**p["values"])
                ap.log(f"Préréglage {act[6:]} rappelé : {p['name']} ({describe(p['values'])})")
                last = 0
            elif act and act.startswith("save") and act[4:].isdigit() and 1 <= int(act[4:]) <= NP:
                n = int(act[4:])
                eq = ap.eq()
                presets[n - 1] = {"name": f"Préréglage {n}", "values": {k: float(eq.get(k, FLAT[k])) for k in KEYS}}
                save(presets)
                ap.log(f"Préréglage {n} enregistré : {describe(presets[n - 1]['values'])}")
                last = 0
            elif act == "factory":
                presets = [{"name": n, "values": dict(v)} for n, v in FACTORY]
                save(presets)
                ap.log("Préréglages d'usine remis")
                last = 0
            if time.monotonic() - last >= 2:
                show(ap.eq(), presets)
                last = time.monotonic()
        except ap.ApiError as e:
            ap.status(f"Page web injoignable : {e}", False)
            last = time.monotonic()
        except OSError as e:
            ap.status(f"Préréglage non enregistré : {e}", False)
            last = time.monotonic()
        ap.stopping.wait(0.2)


if __name__ == "__main__":
    main()
