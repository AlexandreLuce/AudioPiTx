"""Filtre résonant double : le moteur audio fait le traitement (deux filtres en série, chacun avec son kill) et la
console l'affiche tant que ce plugin est activé. Le plugin publie l'état des filtres, garde les 3 préréglages (les
deux filtres ensemble ; rappel et enregistrement, depuis la console ou la carte du plugin) et répond à ses boutons
(bypass et kill de chaque filtre, type suivant, par défaut)."""
import json
import os
import time

import audiopitx_plugin as ap

TYPES = ("Passe-bas", "Passe-haut", "Passe-bande")
DEFAULT = {"flt_bypass": 1, "flt_type": 0, "flt_slope": 0, "flt_freq": 1000.0, "flt_res": 25.0, "flt_gain": 0.0,
           "flt_kill": 0, "flt2_bypass": 1, "flt2_type": 1, "flt2_slope": 0, "flt2_freq": 150.0, "flt2_res": 25.0,
           "flt2_gain": 0.0, "flt2_kill": 0}
# Un préréglage : les deux filtres, bypass de chacun compris (rappeler un préréglage donne exactement son son) ; pas
# les kills, gestes du direct
KEYS = tuple(f"{p}_{k}" for p in ("flt", "flt2") for k in ("bypass", "type", "slope", "freq", "res", "gain"))
INTS = {k for k in KEYS if k.endswith(("_bypass", "_type", "_slope"))}
NP = 3
# Préréglages d'usine : remplacés par « Rec » puis un numéro
FACTORY = [
    ("Sourdine", {"flt_bypass": 0, "flt_type": 0, "flt_slope": 1, "flt_freq": 700.0, "flt_res": 15.0, "flt_gain": 0.0,
                  "flt2_bypass": 1, "flt2_type": 1, "flt2_slope": 0, "flt2_freq": 150.0, "flt2_res": 25.0, "flt2_gain": 0.0}),
    ("Téléphone", {"flt_bypass": 0, "flt_type": 0, "flt_slope": 1, "flt_freq": 3200.0, "flt_res": 35.0, "flt_gain": 2.0,
                   "flt2_bypass": 0, "flt2_type": 1, "flt2_slope": 1, "flt2_freq": 400.0, "flt2_res": 35.0, "flt2_gain": 0.0}),
    ("Fenêtre DJ", {"flt_bypass": 0, "flt_type": 0, "flt_slope": 1, "flt_freq": 6000.0, "flt_res": 55.0, "flt_gain": -2.0,
                    "flt2_bypass": 0, "flt2_type": 1, "flt2_slope": 1, "flt2_freq": 120.0, "flt2_res": 55.0, "flt2_gain": 0.0}),
]
FILE = os.path.join(ap.STATE_DIR, "presets.json")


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


def load():
    """Les 3 préréglages : [{"name", "values"}] ; d'usine si le fichier manque ou est abîmé. Préréglage d'une version
    1.x (un seul filtre, sans bypass) : filtre 1 en service, filtre 2 en bypass."""
    out = [{"name": n, "values": dict(v)} for n, v in FACTORY]
    try:
        with open(FILE, encoding="utf-8") as f:
            saved = json.load(f)
        if not isinstance(saved, list):
            raise ValueError("fichier abîmé")
        for i, p in enumerate(saved[:NP]):
            if isinstance(p, dict) and isinstance(p.get("values"), dict):
                src = p["values"]
                if "flt2_type" not in src:
                    src = dict(src, flt_bypass=0, **{k: DEFAULT[k] for k in KEYS if k.startswith("flt2_")})
                vals = {k: float(src[k]) for k in KEYS if isinstance(src.get(k), (int, float))}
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
    data = {"bypass": bool(eq.get("flt_bypass")), "bypass2": bool(eq.get("flt2_bypass")),
            "kill": bool(eq.get("flt_kill")), "kill2": bool(eq.get("flt2_kill")),
            "type": int(eq.get("flt_type", 0)), "type2": int(eq.get("flt2_type", 1)), "preset": cur}
    for i, p in enumerate(presets, 1):                   # le statut n'admet que des valeurs simples
        data[f"p{i}"], data[f"p{i}d"] = p["name"], describe(p["values"])
    on = [n for n, p in (("1", "flt"), ("2", "flt2")) if not eq.get(f"{p}_bypass")]
    ap.status("En bypass" if not on else "Filtre " + " et ".join(on) + " en service", True, data=data,
              Réglage=describe(eq), Préréglage=f"{cur} ({presets[cur - 1]['name']})" if cur else "aucun (réglage modifié)")


def main():
    last = 0.0
    presets = load()
    while not ap.stopping.is_set():
        act = ap.command()
        try:
            if act in ("bypass", "bypass2", "kill", "kill2"):
                key = ("flt2_" if act.endswith("2") else "flt_") + act.rstrip("2")
                eq = ap.set_eq(**{key: 0 if ap.eq().get(key) else 1})
                ap.log(f"Filtre {2 if act.endswith('2') else 1} : {act.rstrip('2')} "
                       + ("enclenché" if eq.get(key) else "relâché"))
                last = 0
            elif act in ("type", "type2"):
                key = "flt2_type" if act == "type2" else "flt_type"
                eq = ap.set_eq(**{key: (int(ap.eq().get(key, 0)) + 1) % 3})
                ap.log(f"Filtre {2 if act == 'type2' else 1} : " + TYPES[int(eq.get(key, 0))])
                last = 0
            elif act == "reset":
                ap.set_eq(**DEFAULT)
                ap.log("Réglages par défaut")
                last = 0
            elif act and act.startswith("preset") and act[6:].isdigit() and 1 <= int(act[6:]) <= NP:
                p = presets[int(act[6:]) - 1]
                v = {k: int(x) if k in INTS else x for k, x in p["values"].items()}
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
