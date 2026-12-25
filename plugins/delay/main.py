"""Délai analogique : le moteur audio fait le traitement (bande ou BBD) et la console l'affiche tant que ce plugin
est activé. Le plugin publie l'état du délai, garde les 3 préréglages (rappel et enregistrement, depuis la console ou
la carte du plugin) et répond à ses boutons (bypass, bande ou BBD, par défaut)."""
import json
import os
import time

import audiopitx_plugin as ap

MODES = ("Bande", "BBD")
DEFAULT = {"dly_bypass": 1, "dly_mode": 0, "dly_time": 350.0, "dly_fb": 35.0, "dly_mix": 30.0, "dly_tone": 4500.0,
           "dly_low": 80.0, "dly_drive": 20.0, "dly_mod": 20.0}
KEYS = ("dly_mode", "dly_time", "dly_fb", "dly_mix", "dly_tone", "dly_low", "dly_drive", "dly_mod")  # sauf le bypass
NP = 3
# Préréglages d'usine : remplacés par « Rec » puis un numéro
FACTORY = [
    ("Écho à bande", {"dly_mode": 0, "dly_time": 380.0, "dly_fb": 45.0, "dly_mix": 35.0, "dly_tone": 3500.0,
                      "dly_low": 120.0, "dly_drive": 35.0, "dly_mod": 30.0}),
    ("Slapback", {"dly_mode": 0, "dly_time": 110.0, "dly_fb": 10.0, "dly_mix": 40.0, "dly_tone": 5000.0,
                  "dly_low": 100.0, "dly_drive": 25.0, "dly_mod": 15.0}),
    ("Ambiance BBD", {"dly_mode": 1, "dly_time": 450.0, "dly_fb": 55.0, "dly_mix": 30.0, "dly_tone": 3000.0,
                      "dly_low": 150.0, "dly_drive": 20.0, "dly_mod": 45.0}),
]
FILE = os.path.join(ap.STATE_DIR, "presets.json")


def hz(f):
    if f >= 1000:
        return f"{f / 1000:.{2 if f < 10000 else 1}f} kHz".replace(".", ",")
    return f"{round(f)} Hz"


def describe(v):
    m = int(v.get("dly_mode", 0))
    return (f"{MODES[m] if 0 <= m < 2 else MODES[0]} {round(v.get('dly_time', 350))} ms, "
            f"répétitions {round(v.get('dly_fb', 0))} %, mélange {round(v.get('dly_mix', 0))} %, "
            f"tonalité {hz(v.get('dly_tone', 4500))}")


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


def current(eq, presets):
    """Numéro (1 à 3) du préréglage identique au réglage en cours, ou 0."""
    for i, p in enumerate(presets):
        if all(abs(float(eq.get(k, DEFAULT[k])) - float(p["values"][k])) <= 0.06 for k in KEYS):
            return i + 1
    return 0


def show(eq, presets):
    cur = current(eq, presets)
    data = {"bypass": bool(eq.get("dly_bypass")), "mode": int(eq.get("dly_mode", 0)), "preset": cur}
    for i, p in enumerate(presets, 1):                   # le statut n'admet que des valeurs simples
        data[f"p{i}"], data[f"p{i}d"] = p["name"], describe(p["values"])
    ap.status("En bypass" if eq.get("dly_bypass") else "En service", True, data=data, Réglage=describe(eq),
              Préréglage=f"{cur} ({presets[cur - 1]['name']})" if cur else "aucun (réglage modifié)")


def main():
    last = 0.0
    presets = load()
    while not ap.stopping.is_set():
        act = ap.command()
        try:
            if act == "bypass":
                eq = ap.set_eq(dly_bypass=0 if ap.eq().get("dly_bypass") else 1)
                ap.log("Bypass " + ("activé" if eq.get("dly_bypass") else "désactivé"))
                last = 0
            elif act == "mode":
                eq = ap.set_eq(dly_mode=1 - int(ap.eq().get("dly_mode", 0)))
                ap.log("Mode : " + MODES[int(eq.get("dly_mode", 0))])
                last = 0
            elif act == "reset":
                ap.set_eq(**DEFAULT)
                ap.log("Réglages par défaut")
                last = 0
            elif act and act.startswith("preset") and act[6:].isdigit() and 1 <= int(act[6:]) <= NP:
                p = presets[int(act[6:]) - 1]
                v = dict(p["values"], dly_mode=int(p["values"]["dly_mode"]))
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
