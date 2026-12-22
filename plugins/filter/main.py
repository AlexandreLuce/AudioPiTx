"""Filtre résonant : le moteur audio fait le traitement et la console l'affiche tant que ce plugin est activé.
Le plugin publie l'état du filtre, garde les 3 préréglages (rappel et enregistrement, depuis la console ou la carte
du plugin) et répond à ses boutons (bypass, type suivant, par défaut)."""
import json
import os
import time

import audiopitx_plugin as ap

TYPES = ("Passe-bas", "Passe-haut", "Passe-bande")
DEFAULT = {"flt_bypass": 1, "flt_type": 0, "flt_slope": 0, "flt_freq": 1000.0, "flt_res": 25.0, "flt_gain": 0.0}
KEYS = ("flt_type", "flt_slope", "flt_freq", "flt_res", "flt_gain")   # un préréglage : tout sauf le bypass
NP = 3
# Préréglages d'usine : remplacés par « Rec » puis un numéro
FACTORY = [
    ("Sourdine", {"flt_type": 0, "flt_slope": 1, "flt_freq": 700.0, "flt_res": 15.0, "flt_gain": 0.0}),
    ("Téléphone", {"flt_type": 2, "flt_slope": 0, "flt_freq": 1500.0, "flt_res": 35.0, "flt_gain": 3.0}),
    ("Coupe-graves", {"flt_type": 1, "flt_slope": 1, "flt_freq": 200.0, "flt_res": 10.0, "flt_gain": 0.0}),
]
FILE = os.path.join(ap.STATE_DIR, "presets.json")


def hz(f):
    if f >= 1000:
        return f"{f / 1000:.{2 if f < 10000 else 1}f} kHz".replace(".", ",")
    return f"{round(f)} Hz"


def describe(v):
    t = int(v.get("flt_type", 0))
    desc = (f"{TYPES[t] if 0 <= t < 3 else TYPES[0]} {hz(v.get('flt_freq', 1000))}, "
            f"{24 if v.get('flt_slope') else 12} dB/oct, résonance {round(v.get('flt_res', 0))} %")
    gain = v.get("flt_gain", 0)
    if gain:
        desc += f", gain {gain:+g} dB".replace(".", ",")
    return desc


def load():
    """Les 3 préréglages : [{"name", "values"}] ; d'usine si le fichier manque ou est abîmé."""
    out = [{"name": n, "values": dict(v)} for n, v in FACTORY]
    try:
        with open(FILE, encoding="utf-8") as f:
            saved = json.load(f)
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


def current(eq, presets):
    """Numéro (1 à 3) du préréglage identique au réglage en cours, ou 0 (relevé du moteur : fréquence et
    résonance à 0,1 près)."""
    for i, p in enumerate(presets):
        if all(abs(float(eq.get(k, DEFAULT[k])) - float(p["values"][k])) <= 0.06 for k in KEYS):
            return i + 1
    return 0


def show(eq, presets):
    cur = current(eq, presets)
    data = {"bypass": bool(eq.get("flt_bypass")), "type": int(eq.get("flt_type", 0)), "preset": cur}
    for i, p in enumerate(presets, 1):                   # le statut n'admet que des valeurs simples
        data[f"p{i}"], data[f"p{i}d"] = p["name"], describe(p["values"])
    ap.status("En bypass" if eq.get("flt_bypass") else "En service", True, data=data, Réglage=describe(eq),
              Préréglage=f"{cur} ({presets[cur - 1]['name']})" if cur else "aucun (réglage modifié)")


def main():
    last = 0.0
    presets = load()
    while not ap.stopping.is_set():
        act = ap.command()
        try:
            if act == "bypass":
                eq = ap.set_eq(flt_bypass=0 if ap.eq().get("flt_bypass") else 1)
                ap.log("Bypass " + ("activé" if eq.get("flt_bypass") else "désactivé"))
                last = 0
            elif act == "type":
                eq = ap.set_eq(flt_type=(int(ap.eq().get("flt_type", 0)) + 1) % 3)
                ap.log("Type : " + TYPES[int(eq.get("flt_type", 0))])
                last = 0
            elif act == "reset":
                ap.set_eq(**DEFAULT)
                ap.log("Réglages par défaut")
                last = 0
            elif act and act.startswith("preset") and act[6:].isdigit() and 1 <= int(act[6:]) <= NP:
                p = presets[int(act[6:]) - 1]
                v = dict(p["values"], flt_type=int(p["values"]["flt_type"]), flt_slope=int(p["values"]["flt_slope"]))
                ap.set_eq(**v)
                ap.log(f"Préréglage {act[6:]} rappelé : {p['name']} ({describe(v)})")
                last = 0
            elif act and act.startswith("save") and act[4:].isdigit() and 1 <= int(act[4:]) <= NP:
                n = int(act[4:])
                eq = ap.eq()
                presets[n - 1] = {"name": f"Préréglage {n}", "values": {k: float(eq.get(k, DEFAULT[k])) for k in KEYS}}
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
