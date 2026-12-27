"""Écho et réverbération : le moteur audio fait le traitement et la console l'affiche tant que ce plugin est activé.
Le plugin publie l'état des effets, garde les 5 préréglages (rappel et enregistrement, depuis la console, la carte du
plugin ou la surface MIDI) et répond à ses boutons (bypass, ping-pong, par défaut)."""
import audiopitx_plugin as ap

KEYS = ("echo_level", "echo_time", "echo_fb", "echo_tone", "echo_ping",
        "rev_level", "rev_size", "rev_time", "rev_damp", "rev_pre")
DEFAULT = {"echo_level": 20.0, "echo_time": 350.0, "echo_fb": 30.0, "echo_tone": 6000.0, "echo_ping": 0,
           "rev_level": 25.0, "rev_size": 60.0, "rev_time": 2.0, "rev_damp": 40.0, "rev_pre": 20.0}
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


PRESETS = ap.Presets(KEYS, FACTORY, DEFAULT, describe, same=lambda k, a, b: abs(a - b) <= TOL.get(k, 0.051))


def show(eq):
    lv, rv = eq.get("echo_level", 0), eq.get("rev_level", 0)
    echo = (f"{round(lv)} %, {ms(eq.get('echo_time', 350))} ({round(60000 / max(eq.get('echo_time', 350), 1))} BPM), "
            f"répétitions {round(eq.get('echo_fb', 0))} %" + (", ping-pong" if eq.get("echo_ping") else "")) if lv else "éteint"
    rev = (f"{round(rv)} %, {fr(eq.get('rev_time', 2), 2)} s, taille {round(eq.get('rev_size', 60))} %, "
           f"pré-délai {round(eq.get('rev_pre', 0))} ms") if rv else "éteinte"
    data = {"bypass": bool(eq.get("fx_bypass")), "echo": lv, "reverb": rv, **PRESETS.data(eq)}
    ap.status("En bypass" if eq.get("fx_bypass") else "En service", True, data=data,
              Écho=echo, Réverbération=rev,
              Préréglage=PRESETS.label(eq))


def bypass(_):
    eq = ap.set_eq(fx_bypass=0 if ap.eq().get("fx_bypass") else 1)
    ap.log("Bypass " + ("activé" if eq.get("fx_bypass") else "désactivé"))


def ping(_):
    eq = ap.set_eq(echo_ping=0 if ap.eq().get("echo_ping") else 1)
    ap.log("Ping-pong " + ("activé" if eq.get("echo_ping") else "désactivé"))


def reset(_):
    ap.set_eq(fx_bypass=1, **DEFAULT)
    ap.log("Réglages par défaut")


def main():
    ap.effect(PRESETS, {"bypass": bypass, "ping": ping, "reset": reset}, show)


if __name__ == "__main__":
    main()
