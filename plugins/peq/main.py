"""Égaliseur paramétrique : le moteur audio fait le traitement et la console l'affiche tant que ce plugin est activé.
Le plugin lui-même publie l'état de l'égaliseur, et répond à ses deux boutons (bypass, remise à zéro)."""
import time

import audiopitx_plugin as ap

NAMES = ("Graves", "Bas-médium", "Haut-médium", "Aigus")


def db(v):
    return f"{v:+.1f} dB".replace(".", ",")


def hz(f):
    if f >= 1000:
        return f"{f / 1000:.{2 if f < 10000 else 1}f} kHz".replace(".", ",")
    return f"{round(f)} Hz"


def show(eq):
    bands = []
    for i, name in enumerate(NAMES, 1):
        p = f"b{i}_"
        if eq.get(p + "byp"):
            continue
        val = "kill" if eq.get(p + "kill") else db(eq.get(p + "gain", 0))
        bands.append(f"{name} {val} à {hz(eq.get(p + 'freq', 0))}")
    ap.status("En bypass" if eq.get("bypass") else "En service", True,
              data={"bypass": bool(eq.get("bypass")), "bands": len(bands)},
              Bandes=" · ".join(bands) or "toutes en bypass", Sortie=db(eq.get("gain", 0)))


def main():
    last = 0.0
    while not ap.stopping.is_set():
        act = ap.command()
        try:
            if act == "bypass":
                eq = ap.set_eq(bypass=0 if ap.eq().get("bypass") else 1)
                ap.log("Bypass " + ("activé" if eq.get("bypass") else "désactivé"))
                last = 0
            elif act == "flat":
                z = {"gain": 0}
                for i in range(1, 5):
                    z.update({f"b{i}_gain": 0, f"b{i}_kill": 0, f"b{i}_byp": 0})
                ap.set_eq(**z)
                ap.log("Remise à zéro")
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
