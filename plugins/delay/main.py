"""Délai analogique : le moteur audio fait le traitement (bande ou BBD) et la console l'affiche tant que ce plugin
est activé. Le plugin publie l'état du délai, garde les 3 préréglages (rappel et enregistrement, depuis la console ou
la carte du plugin) et répond à ses boutons (bypass, bande ou BBD, par défaut)."""
import audiopitx_plugin as ap

MODES = ("Bande", "BBD")
DEFAULT = {"dly_bypass": 1, "dly_mode": 0, "dly_time": 350.0, "dly_fb": 35.0, "dly_mix": 30.0, "dly_tone": 4500.0,
           "dly_low": 80.0, "dly_drive": 20.0, "dly_mod": 20.0}
KEYS = ("dly_mode", "dly_time", "dly_fb", "dly_mix", "dly_tone", "dly_low", "dly_drive", "dly_mod")  # sauf le bypass
# Préréglages d'usine : remplacés par « Rec » puis un numéro
FACTORY = [
    ("Écho à bande", {"dly_mode": 0, "dly_time": 380.0, "dly_fb": 45.0, "dly_mix": 35.0, "dly_tone": 3500.0,
                      "dly_low": 120.0, "dly_drive": 35.0, "dly_mod": 30.0}),
    ("Slapback", {"dly_mode": 0, "dly_time": 110.0, "dly_fb": 10.0, "dly_mix": 40.0, "dly_tone": 5000.0,
                  "dly_low": 100.0, "dly_drive": 25.0, "dly_mod": 15.0}),
    ("Ambiance BBD", {"dly_mode": 1, "dly_time": 450.0, "dly_fb": 55.0, "dly_mix": 30.0, "dly_tone": 3000.0,
                      "dly_low": 150.0, "dly_drive": 20.0, "dly_mod": 45.0}),
]


def hz(f):
    if f >= 1000:
        return f"{f / 1000:.{2 if f < 10000 else 1}f} kHz".replace(".", ",")
    return f"{round(f)} Hz"


def describe(v):
    m = int(v.get("dly_mode", 0))
    return (f"{MODES[m] if 0 <= m < 2 else MODES[0]} {round(v.get('dly_time', 350))} ms, "
            f"répétitions {round(v.get('dly_fb', 0))} %, mélange {round(v.get('dly_mix', 0))} %, "
            f"tonalité {hz(v.get('dly_tone', 4500))}")


PRESETS = ap.Presets(KEYS, FACTORY, DEFAULT, describe, ints=("dly_mode",))


def show(eq):
    data = {"bypass": bool(eq.get("dly_bypass")), "mode": int(eq.get("dly_mode", 0)), **PRESETS.data(eq)}
    ap.status("En bypass" if eq.get("dly_bypass") else "En service", True, data=data, Réglage=describe(eq),
              Préréglage=PRESETS.label(eq))


def bypass(_):
    eq = ap.set_eq(dly_bypass=0 if ap.eq().get("dly_bypass") else 1)
    ap.log("Bypass " + ("activé" if eq.get("dly_bypass") else "désactivé"))


def mode(_):
    eq = ap.set_eq(dly_mode=1 - int(ap.eq().get("dly_mode", 0)))
    ap.log("Mode : " + MODES[int(eq.get("dly_mode", 0))])


def reset(_):
    ap.set_eq(**DEFAULT)
    ap.log("Réglages par défaut")


def main():
    ap.effect(PRESETS, {"bypass": bypass, "mode": mode, "reset": reset}, show)


if __name__ == "__main__":
    main()
