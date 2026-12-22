"""Filtre résonant : le moteur audio fait le traitement et la console l'affiche tant que ce plugin est activé.
Le plugin lui-même publie l'état du filtre, et répond à ses trois boutons (bypass, type suivant, par défaut)."""
import time

import audiopitx_plugin as ap

TYPES = ("Passe-bas", "Passe-haut", "Passe-bande")
DEFAULT = {"flt_bypass": 1, "flt_type": 0, "flt_slope": 0, "flt_freq": 1000.0, "flt_res": 25.0, "flt_gain": 0.0}


def hz(f):
    if f >= 1000:
        return f"{f / 1000:.{2 if f < 10000 else 1}f} kHz".replace(".", ",")
    return f"{round(f)} Hz"


def show(eq):
    t = int(eq.get("flt_type", 0))
    desc = (f"{TYPES[t] if 0 <= t < 3 else TYPES[0]} {hz(eq.get('flt_freq', 1000))}, "
            f"{24 if eq.get('flt_slope') else 12} dB/oct, résonance {round(eq.get('flt_res', 0))} %")
    gain = eq.get("flt_gain", 0)
    if gain:
        desc += f", gain {gain:+g} dB".replace(".", ",")
    ap.status("En bypass" if eq.get("flt_bypass") else "En service", True,
              data={"bypass": bool(eq.get("flt_bypass")), "type": t}, Réglage=desc)


def main():
    last = 0.0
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
            if time.monotonic() - last >= 2:
                show(ap.eq())
                last = time.monotonic()
        except ap.ApiError as e:
            ap.status(f"Page web injoignable : {e}", False)
            last = time.monotonic()
        ap.stopping.wait(0.2)


if __name__ == "__main__":
    main()
