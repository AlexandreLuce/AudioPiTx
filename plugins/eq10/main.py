"""Égaliseur 10 bandes : l'émetteur fait le traitement et la console l'affiche tant que ce plugin est activé.
Le plugin lui-même publie seulement l'état de l'égaliseur, et répond à ses deux boutons (bypass, à plat)."""
import time

import audiopitx_plugin as ap

FREQS = ("31", "63", "125", "250", "500", "1k", "2k", "4k", "8k", "16k")


def show(eq):
    gains = [eq.get(f"geq_{i}", 0) for i in range(1, 11)]
    used = [f"{f} {g:+g}" for f, g in zip(FREQS, gains) if g]
    if eq.get("geq_bypass"):
        text, ok = "En bypass", True
    elif used:
        text, ok = "En service", True
    else:
        text, ok = "À plat (son inchangé)", True
    ap.status(text, ok, data={"bypass": bool(eq.get("geq_bypass"))},
              Bandes=", ".join(used) if used else "toutes à 0 dB")


def main():
    eq, last = None, 0.0
    while not ap.stopping.is_set():
        act = ap.command()
        try:
            if act == "bypass":
                cur = ap.eq()
                eq = ap.set_eq(geq_bypass=0 if cur.get("geq_bypass") else 1)
                ap.log("Bypass " + ("activé" if eq.get("geq_bypass") else "désactivé"))
                last = 0
            elif act == "flat":
                eq = ap.set_eq(**{f"geq_{i}": 0 for i in range(1, 11)})
                ap.log("Bandes remises à plat")
                last = 0
            if time.monotonic() - last >= 2:
                eq = ap.eq()
                last = time.monotonic()
                show(eq)
        except ap.ApiError as e:
            ap.status(f"Page web injoignable : {e}", False)
            last = time.monotonic()
        ap.stopping.wait(0.2)


if __name__ == "__main__":
    main()
