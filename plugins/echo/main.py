"""Écho et réverbération : le moteur audio fait le traitement et la console l'affiche tant que ce plugin est activé.
Le plugin publie l'état des effets, garde les 5 préréglages (rappel et enregistrement, depuis la console, la carte du
plugin ou la surface MIDI) et répond à ses boutons (bypass, ping-pong, par défaut)."""
import json
import os
import time

import audiopitx_plugin as ap

KEYS = ("echo_level", "echo_time", "echo_fb", "echo_tone", "echo_ping",
        "rev_level", "rev_size", "rev_time", "rev_damp", "rev_pre")
DEFAULT = {"echo_level": 20.0, "echo_time": 350.0, "echo_fb": 30.0, "echo_tone": 6000.0, "echo_ping": 0,
           "rev_level": 25.0, "rev_size": 60.0, "rev_time": 2.0, "rev_damp": 40.0, "rev_pre": 20.0}
NP = 5
# Préréglages d'usine : remplacés par « Rec » puis un numéro (le bypass n'en fait pas partie)
FACTORY = [
    ("Petite pièce", dict(DEFAULT, echo_level=0, rev_level=30, rev_size=15, rev_time=0.6, rev_damp=55, rev_pre=5)),
    ("Grande salle", dict(DEFAULT, echo_level=0, rev_level=30, rev_size=70, rev_time=2.4, rev_damp=40, rev_pre=25)),
    ("Cathédrale", dict(DEFAULT, echo_level=0, rev_level=40, rev_size=100, rev_time=7.0, rev_damp=30, rev_pre=60)),
    ("Écho à bande", dict(DEFAULT, echo_level=35, echo_time=330, echo_fb=45, echo_tone=3500, rev_level=15,
                          rev_size=40, rev_time=1.2)),
    ("Ping-pong", dict(DEFAULT, echo_level=40, echo_time=375, echo_fb=55, echo_tone=8000, echo_ping=1, rev_level=20,
                       rev_size=60, rev_time=1.8)),
]
FILE = os.path.join(ap.STATE_DIR, "presets.json")
TOL = {"echo_tone": 1.0, "echo_time": 0.6}               # écart toléré pour dire « préréglage en cours »


def fr(v, d=1):
    return f"{v:.{d}f}".rstrip("0").rstrip(".").replace(".", ",")


def ms(v):
    return f"{fr(v / 1000, 2)} s" if v >= 1000 else f"{round(v)} ms"


def describe(v):
    parts = []
    if v.get("echo_level"):
        parts.append(f"écho {round(v['echo_level'])} %, {ms(v['echo_time'])}" + (", ping-pong" if v.get("echo_ping") else ""))
    if v.get("rev_level"):
        parts.append(f"réverbération {round(v['rev_level'])} %, {fr(v['rev_time'], 2)} s")
    return " ; ".join(parts) or "effets à 0 %"


def load():
    """Les 5 préréglages : [{"name", "values"}] ; d'usine si le fichier manque ou est abîmé."""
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
    """Numéro (1 à 5) du préréglage identique au réglage en cours, ou 0."""
    for i, p in enumerate(presets):
        if all(abs(float(eq.get(k, 0)) - float(p["values"][k])) <= TOL.get(k, 0.051) for k in KEYS):
            return i + 1
    return 0


def show(eq, presets):
    lv, rv = eq.get("echo_level", 0), eq.get("rev_level", 0)
    echo = (f"{round(lv)} %, {ms(eq.get('echo_time', 350))} ({round(60000 / max(eq.get('echo_time', 350), 1))} BPM), "
            f"répétitions {round(eq.get('echo_fb', 0))} %" + (", ping-pong" if eq.get("echo_ping") else "")) if lv else "éteint"
    rev = (f"{round(rv)} %, {fr(eq.get('rev_time', 2), 2)} s, taille {round(eq.get('rev_size', 60))} %, "
           f"pré-délai {round(eq.get('rev_pre', 0))} ms") if rv else "éteinte"
    cur = current(eq, presets)
    data = {"bypass": bool(eq.get("fx_bypass")), "echo": lv, "reverb": rv, "preset": cur}
    for i, p in enumerate(presets, 1):                   # le statut n'admet que des valeurs simples
        data[f"p{i}"], data[f"p{i}d"] = p["name"], describe(p["values"])
    ap.status("En bypass" if eq.get("fx_bypass") else "En service", True, data=data,
              Écho=echo, Réverbération=rev,
              Préréglage=f"{cur} ({presets[cur - 1]['name']})" if cur else "aucun (réglage modifié)")


def main():
    last = 0.0
    presets = load()
    while not ap.stopping.is_set():
        act = ap.command()
        try:
            if act == "bypass":
                eq = ap.set_eq(fx_bypass=0 if ap.eq().get("fx_bypass") else 1)
                ap.log("Bypass " + ("activé" if eq.get("fx_bypass") else "désactivé"))
                last = 0
            elif act == "ping":
                eq = ap.set_eq(echo_ping=0 if ap.eq().get("echo_ping") else 1)
                ap.log("Ping-pong " + ("activé" if eq.get("echo_ping") else "désactivé"))
                last = 0
            elif act == "reset":
                ap.set_eq(fx_bypass=1, **DEFAULT)
                ap.log("Réglages par défaut")
                last = 0
            elif act and act.startswith("preset") and act[6:].isdigit() and 1 <= int(act[6:]) <= NP:
                p = presets[int(act[6:]) - 1]
                ap.set_eq(**p["values"])
                ap.log(f"Préréglage {act[6:]} rappelé : {p['name']} ({describe(p['values'])})")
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
