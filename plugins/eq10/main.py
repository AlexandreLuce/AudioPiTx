"""Égaliseur 10 bandes : l'émetteur fait le traitement et la console l'affiche tant que ce plugin est activé.
Le plugin publie l'état de l'égaliseur, garde les 3 préréglages (rappel et enregistrement, depuis la console ou la
carte du plugin) et répond à ses boutons (bypass, à plat)."""
import audiopitx_plugin as ap

FREQS = ("31", "63", "125", "250", "500", "1k", "2k", "4k", "8k", "16k")
KEYS = tuple(f"geq_{i}" for i in range(1, 11))          # un préréglage : les 10 gains (pas le bypass)
# Préréglages d'usine : remplacés par « Rec » puis un numéro
FACTORY = [(name, dict(zip(KEYS, map(float, gains)))) for name, gains in (
    ("Loudness", (6, 5, 3, 1, 0, 0, 0, 1, 3, 4)),
    ("Voix", (-4, -3, -1, 0, 1, 2, 3, 2, 0, -1)),
    ("Rock", (4, 3, 1, -1, -2, -1, 1, 3, 4, 3)),
)]


def describe(v):
    used = [f"{f} {v[k]:+g}".replace(".", ",") for f, k in zip(FREQS, KEYS) if v.get(k)]
    return ", ".join(used) + " dB" if used else "à plat"


PRESETS = ap.Presets(KEYS, FACTORY, dict.fromkeys(KEYS, 0), describe, same=lambda k, a, b: abs(a - b) <= 0.051)


def show(eq):
    gains = [eq.get(k, 0) for k in KEYS]
    used = [f"{f} {g:+g}" for f, g in zip(FREQS, gains) if g]
    if eq.get("geq_bypass"):
        text = "En bypass"
    elif used:
        text = "En service"
    else:
        text = "À plat (son inchangé)"
    data = {"bypass": bool(eq.get("geq_bypass")), **PRESETS.data(eq)}
    ap.status(text, True, data=data, Bandes=", ".join(used) if used else "toutes à 0 dB",
              Préréglage=PRESETS.label(eq))


def bypass(_):
    eq = ap.set_eq(geq_bypass=0 if ap.eq().get("geq_bypass") else 1)
    ap.log("Bypass " + ("activé" if eq.get("geq_bypass") else "désactivé"))


def flat(_):
    ap.set_eq(**{k: 0 for k in KEYS})
    ap.log("Bandes remises à plat")


def main():
    ap.effect(PRESETS, {"bypass": bypass, "flat": flat}, show)


if __name__ == "__main__":
    main()
