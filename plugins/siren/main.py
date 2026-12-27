"""Sirène dub : le moteur audio génère la sirène (après les filtres, avant le délai et l'écho) et la console l'affiche
tant que ce plugin est activé. Le plugin publie son état, garde les 3 préréglages (rappel et enregistrement, depuis la
console ou la carte du plugin) et répond à ses boutons (déclencher ou arrêter, par défaut). Il ne fait jamais sonner
la sirène de lui-même : seulement sur un geste (console, appli, surface MIDI, bouton de sa carte)."""
import audiopitx_plugin as ap

WAVES = ("Sinus", "Triangle", "Carré", "Dent de scie")
LFOS = ("sinus", "triangle", "carré", "rampe montante", "rampe descendante")
DEFAULT = {"sir_wave": 2, "sir_pitch": 600.0, "sir_lfo": 1, "sir_rate": 4.0, "sir_depth": 5.0, "sir_sweep": -12.0,
           "sir_attack": 5.0, "sir_release": 600.0, "sir_tone": 6000.0, "sir_level": -18.0}
KEYS = tuple(DEFAULT)                                    # un préréglage : tous les réglages
INTS = {"sir_wave", "sir_lfo"}
FACTORY = [
    ("Sirène classique", dict(DEFAULT)),
    ("Alerte", {"sir_wave": 0, "sir_pitch": 900.0, "sir_lfo": 0, "sir_rate": 0.6, "sir_depth": 7.0, "sir_sweep": -5.0,
                "sir_attack": 30.0, "sir_release": 400.0, "sir_tone": 8000.0, "sir_level": -18.0}),
    ("Laser", {"sir_wave": 3, "sir_pitch": 1200.0, "sir_lfo": 4, "sir_rate": 9.0, "sir_depth": 12.0, "sir_sweep": -24.0,
               "sir_attack": 2.0, "sir_release": 900.0, "sir_tone": 5000.0, "sir_level": -20.0}),
]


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


PRESETS = ap.Presets(KEYS, FACTORY, DEFAULT, describe, INTS)


def show(eq):
    try:
        gate = ap.api("GET", "/api/siren").get("gate")
    except ap.ApiError:
        gate = False
    data = {"gate": bool(gate), **PRESETS.data(eq)}
    ap.status("Sonne" if gate else "Prête", True, data=data, Réglage=describe(eq),
              Préréglage=PRESETS.label(eq))


def trigger(_):
    st = ap.api("POST", "/api/siren", {"toggle": 1})
    ap.log("Sirène " + ("maintenue" if st.get("gate") else "arrêtée"))


def stop(_):
    ap.api("POST", "/api/siren", {"gate": 0})


def reset(_):
    ap.set_eq(**DEFAULT)
    ap.log("Réglages par défaut")


def main():
    ap.effect(PRESETS, {"trigger": trigger, "stop": stop, "reset": reset}, show, every=1.0)


if __name__ == "__main__":
    main()
