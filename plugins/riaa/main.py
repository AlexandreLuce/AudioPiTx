"""Correction RIAA pour une platine vinyle : le moteur audio la calcule (premier traitement, juste après le gain
d'entrée) et la console l'affiche tant que ce plugin est activé. Le plugin publie son état, garde les 3 préréglages
(rappel et enregistrement, depuis la console ou la carte du plugin) et répond à ses boutons (bypass, filtre
subsonique, par défaut). Un préréglage ne touche pas au bypass."""
import audiopitx_plugin as ap

DEFAULT = {"ria_bypass": 1, "ria_sub": 1, "ria_gain": 0.0, "ria_freq": 20.0}
KEYS = ("ria_sub", "ria_gain", "ria_freq")               # un préréglage : tout sauf le bypass
# Préréglages d'usine : remplacés par « Rec » puis un numéro
FACTORY = [
    ("Préampli sans correction", {"ria_sub": 1, "ria_gain": 0.0, "ria_freq": 20.0}),
    ("Cellule en direct", {"ria_sub": 1, "ria_gain": 40.0, "ria_freq": 20.0}),
    ("Disque voilé", {"ria_sub": 1, "ria_gain": 40.0, "ria_freq": 32.0}),
]


def describe(v):
    sub = f"filtre subsonique {round(v.get('ria_freq', 20))} Hz" if v.get("ria_sub", 1) else "sans filtre subsonique"
    return f"gain {round(v.get('ria_gain', 0), 1):g} dB, {sub}".replace(".", ",")


PRESETS = ap.Presets(KEYS, FACTORY, DEFAULT, describe, ints=("ria_sub",))


def show(eq):
    data = {"bypass": bool(eq.get("ria_bypass")), **PRESETS.data(eq)}
    ap.status("En bypass" if eq.get("ria_bypass") else "En service", True, data=data, Réglage=describe(eq),
              Préréglage=PRESETS.label(eq))


def bypass(_):
    eq = ap.set_eq(ria_bypass=0 if ap.eq().get("ria_bypass") else 1)
    ap.log("Bypass " + ("activé" if eq.get("ria_bypass") else "désactivé"))


def sub(_):
    eq = ap.set_eq(ria_sub=0 if ap.eq().get("ria_sub") else 1)
    ap.log("Filtre subsonique " + ("activé" if eq.get("ria_sub") else "désactivé"))


def reset(_):
    ap.set_eq(**DEFAULT)
    ap.log("Réglages par défaut")


def main():
    ap.effect(PRESETS, {"bypass": bypass, "sub": sub, "reset": reset}, show)


if __name__ == "__main__":
    main()
