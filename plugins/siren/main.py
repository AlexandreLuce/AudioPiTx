"""Sirène dub : le moteur audio génère la sirène (après les filtres, avant le délai et l'écho) et la console l'affiche
tant que ce plugin est activé. Le plugin publie son état, garde les 3 préréglages (rappel et enregistrement, depuis la
console ou la carte du plugin) et répond à ses boutons (déclencher ou arrêter, par défaut). Il ne fait jamais sonner
la sirène de lui-même : seulement sur un geste (console, appli, surface MIDI, bouton de sa carte)."""
import json
import os
import time

import audiopitx_plugin as ap

WAVES = ("Sinus", "Triangle", "Carré", "Dent de scie")
LFOS = ("sinus", "triangle", "carré", "rampe montante", "rampe descendante")
DEFAULT = {"sir_wave": 2, "sir_pitch": 600.0, "sir_lfo": 1, "sir_rate": 4.0, "sir_depth": 5.0, "sir_sweep": -12.0,
           "sir_attack": 5.0, "sir_release": 600.0, "sir_tone": 6000.0, "sir_level": -18.0}
KEYS = tuple(DEFAULT)                                    # un préréglage : tous les réglages
INTS = {"sir_wave", "sir_lfo"}
NP = 3
FACTORY = [
    ("Sirène classique", dict(DEFAULT)),
    ("Alerte", {"sir_wave": 0, "sir_pitch": 900.0, "sir_lfo": 0, "sir_rate": 0.6, "sir_depth": 7.0, "sir_sweep": -5.0,
                "sir_attack": 30.0, "sir_release": 400.0, "sir_tone": 8000.0, "sir_level": -18.0}),
    ("Laser", {"sir_wave": 3, "sir_pitch": 1200.0, "sir_lfo": 4, "sir_rate": 9.0, "sir_depth": 12.0, "sir_sweep": -24.0,
               "sir_attack": 2.0, "sir_release": 900.0, "sir_tone": 5000.0, "sir_level": -20.0}),
]
FILE = os.path.join(ap.STATE_DIR, "presets.json")


def hz(f):
    if f >= 1000:
        return f"{f / 1000:.{2 if f < 10000 else 1}f} kHz".replace(".", ",")
    return f"{round(f)} Hz"


def num(v):
    return f"{v:g}".replace(".", ",")


def describe(v):
    w, m = int(v.get("sir_wave", 2)), int(v.get("sir_lfo", 1))
    return (f"{WAVES[w] if 0 <= w < 4 else WAVES[2]} {hz(v.get('sir_pitch', 600))}, modulation "
            f"{LFOS[m] if 0 <= m < 5 else LFOS[1]} {num(round(v.get('sir_rate', 4), 2))} Hz ± "
            f"{num(round(v.get('sir_depth', 5), 1))} dt, glissé {num(round(v.get('sir_sweep', 0), 1))} dt")


def load():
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
    for i, p in enumerate(presets):
        if all(abs(float(eq.get(k, DEFAULT[k])) - float(p["values"][k])) <= 0.06 for k in KEYS):
            return i + 1
    return 0


def show(eq, presets, gate):
    cur = current(eq, presets)
    data = {"gate": bool(gate), "preset": cur}
    for i, p in enumerate(presets, 1):
        data[f"p{i}"], data[f"p{i}d"] = p["name"], describe(p["values"])
    ap.status("Sonne" if gate else "Prête", True, data=data, Réglage=describe(eq),
              Préréglage=f"{cur} ({presets[cur - 1]['name']})" if cur else "aucun (réglage modifié)")


def main():
    last = 0.0
    presets = load()
    while not ap.stopping.is_set():
        act = ap.command()
        try:
            if act == "trigger":
                st = ap.api("POST", "/api/siren", {"toggle": 1})
                ap.log("Sirène " + ("maintenue" if st.get("gate") else "arrêtée"))
                last = 0
            elif act == "stop":
                ap.api("POST", "/api/siren", {"gate": 0})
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
            if time.monotonic() - last >= 1:
                gate = False
                try:
                    gate = ap.api("GET", "/api/siren").get("gate")
                except ap.ApiError:
                    pass
                show(ap.eq(), presets, gate)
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
