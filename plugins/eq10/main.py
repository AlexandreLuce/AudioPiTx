"""Égaliseur 10 bandes : l'émetteur fait le traitement et la console l'affiche tant que ce plugin est activé.
Le plugin publie l'état de l'égaliseur, garde les 3 préréglages (rappel et enregistrement, depuis la console ou la
carte du plugin) et répond à ses boutons (bypass, à plat)."""
import json
import os
import time

import audiopitx_plugin as ap

FREQS = ("31", "63", "125", "250", "500", "1k", "2k", "4k", "8k", "16k")
KEYS = tuple(f"geq_{i}" for i in range(1, 11))          # un préréglage : les 10 gains (pas le bypass)
NP = 3
# Préréglages d'usine : remplacés par « Rec » puis un numéro
FACTORY = [
    ("Loudness", (6, 5, 3, 1, 0, 0, 0, 1, 3, 4)),
    ("Voix", (-4, -3, -1, 0, 1, 2, 3, 2, 0, -1)),
    ("Rock", (4, 3, 1, -1, -2, -1, 1, 3, 4, 3)),
]
FILE = os.path.join(ap.STATE_DIR, "presets.json")


def factory():
    return [{"name": n, "values": {k: float(g) for k, g in zip(KEYS, gains)}} for n, gains in FACTORY]


def describe(v):
    used = [f"{f} {v[k]:+g}".replace(".", ",") for f, k in zip(FREQS, KEYS) if v.get(k)]
    return ", ".join(used) + " dB" if used else "à plat"


def load():
    """Les 3 préréglages : [{"name", "values"}] ; d'usine si le fichier manque ou est abîmé."""
    out = factory()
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
        if all(abs(float(eq.get(k, 0)) - p["values"][k]) <= 0.051 for k in KEYS):
            return i + 1
    return 0


def show(eq, presets):
    gains = [eq.get(k, 0) for k in KEYS]
    used = [f"{f} {g:+g}" for f, g in zip(FREQS, gains) if g]
    if eq.get("geq_bypass"):
        text = "En bypass"
    elif used:
        text = "En service"
    else:
        text = "À plat (son inchangé)"
    cur = current(eq, presets)
    data = {"bypass": bool(eq.get("geq_bypass")), "preset": cur}
    for i, p in enumerate(presets, 1):                   # le statut n'admet que des valeurs simples
        data[f"p{i}"], data[f"p{i}d"] = p["name"], describe(p["values"])
    ap.status(text, True, data=data, Bandes=", ".join(used) if used else "toutes à 0 dB",
              Préréglage=f"{cur} ({presets[cur - 1]['name']})" if cur else "aucun (réglage modifié)")


def main():
    last = 0.0
    presets = load()
    while not ap.stopping.is_set():
        act = ap.command()
        try:
            if act == "bypass":
                cur = ap.eq()
                eq = ap.set_eq(geq_bypass=0 if cur.get("geq_bypass") else 1)
                ap.log("Bypass " + ("activé" if eq.get("geq_bypass") else "désactivé"))
                last = 0
            elif act == "flat":
                ap.set_eq(**{k: 0 for k in KEYS})
                ap.log("Bandes remises à plat")
                last = 0
            elif act and act.startswith("preset") and act[6:].isdigit() and 1 <= int(act[6:]) <= NP:
                p = presets[int(act[6:]) - 1]
                ap.set_eq(**p["values"])
                ap.log(f"Préréglage {act[6:]} rappelé : {p['name']} ({describe(p['values'])})")
                last = 0
            elif act and act.startswith("save") and act[4:].isdigit() and 1 <= int(act[4:]) <= NP:
                n = int(act[4:])
                eq = ap.eq()
                presets[n - 1] = {"name": f"Préréglage {n}", "values": {k: float(eq.get(k, 0)) for k in KEYS}}
                save(presets)
                ap.log(f"Préréglage {n} enregistré : {describe(presets[n - 1]['values'])}")
                last = 0
            elif act == "factory":
                presets = factory()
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
