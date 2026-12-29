"""Sirène dub et sons 8 bits : le moteur audio les génère (après les filtres, avant le délai et l'écho) et la console les
affiche tant que ce plugin est activé. Le plugin publie son état, garde les 3 préréglages de la sirène et les 8 sons 8 bits
(rappel et enregistrement, depuis la console ou la carte du plugin) et répond à ses boutons (déclencher ou arrêter, jouer,
par défaut). Il ne fait jamais rien sonner de lui-même : seulement sur un geste (console, appli, surface MIDI, bouton de
sa carte)."""
import os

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


def sound(wave, pitch, slide, seq, rate, length, hold):
    return {"chp_wave": wave, "chp_pitch": pitch, "chp_slide": slide, "chp_seq": seq, "chp_rate": rate, "chp_len": length,
            "chp_hold": hold}


# Sons 8 bits d'usine, dans l'esprit des consoles 8 bits (aucun n'est repris d'un jeu). Onde : 0, 1, 2 impulsion 12,5, 25 et
# 50 %, 3 triangle, 4 bruit, 5 bruit métallique ; motif : 0 une note, 1 deux notes, 2 montée, 3 chute, 4 fanfare, 5 arpège,
# 6 octaves, 7 ordinateur. Le niveau est commun à tous : un son rappelé ne le change pas
SOUND_FACTORY = [
    ("Pièce", sound(2, 880.0, 0.0, 1, 14.0, 450.0, 15.0)),
    ("Saut", sound(1, 240.0, 19.0, 0, 14.0, 260.0, 50.0)),
    ("Laser", sound(0, 2400.0, -40.0, 0, 14.0, 280.0, 40.0)),
    ("Explosion", sound(4, 900.0, -30.0, 0, 14.0, 1200.0, 5.0)),
    ("Bonus", sound(2, 330.0, 0.0, 2, 18.0, 600.0, 75.0)),
    ("Victoire", sound(1, 523.0, 0.0, 4, 11.0, 1500.0, 70.0)),
    ("Alarme", sound(2, 700.0, 0.0, 6, 8.0, 1500.0, 95.0)),
    ("Perdu", sound(1, 440.0, -3.0, 3, 4.5, 1500.0, 65.0)),
]
SOUND_DEFAULT = SOUND_FACTORY[0][1]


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


class Sounds(ap.Presets):
    """Les 8 sons 8 bits, gardés comme des préréglages, dans leur propre fichier. Le son choisi est le réglage chp_sel."""

    def __init__(self):
        super().__init__(tuple(SOUND_DEFAULT), SOUND_FACTORY, SOUND_DEFAULT, None, {"chp_wave", "chp_seq"})

    def load(self):
        self.file = os.path.join(ap.STATE_DIR, "sounds.json")
        return super().load()

    def chosen(self, eq):
        n = int(eq.get("chp_sel", 0))
        return n if 1 <= n <= len(self.list) else 0

    def data(self, eq):
        """Un texte par son, « nom|wave=2,pitch=880,… » : la page web le lit pour le jouer, la console pour l'afficher."""
        return {f"s{i}": p["name"].replace("|", " ") + "|" + ",".join(f"{k[4:]}={p['values'][k]:g}" for k in self.keys)
                for i, p in enumerate(self.list, 1)}

    def label(self, eq):
        n = self.chosen(eq)
        return f"{n} ({self.list[n - 1]['name']})" if n else "aucun"

    def store(self, _):
        """Enregistre le son en cours à la place du son choisi."""
        now = ap.eq()
        n = self.chosen(now)
        if not n:
            ap.log("Son 8 bits non enregistré : aucun son choisi")
            return
        self.list[n - 1] = {"name": f"Mon son {n}", "values": {k: float(now.get(k, self.default[k])) for k in self.keys}}
        self.save()
        ap.log(f"Son 8 bits {n} enregistré")

    def restore(self, _):
        self.list = self.stock()
        self.save()
        ap.log("Sons 8 bits d'usine remis")


PRESETS = ap.Presets(KEYS, FACTORY, DEFAULT, describe, INTS)
SOUNDS = Sounds()


def show(eq):
    try:
        st = ap.api("GET", "/api/siren")
    except ap.ApiError:
        st = {}
    gate, held = st.get("gate"), st.get("chip")
    data = {"gate": bool(gate), **PRESETS.data(eq), **SOUNDS.data(eq)}
    ap.status("Sonne" if gate or held else "Prête", True, data=data, Réglage=describe(eq),
              Préréglage=PRESETS.label(eq), **{"Son 8 bits maintenu" if held else "Son 8 bits": SOUNDS.label(eq)})


def trigger(_):
    st = ap.api("POST", "/api/siren", {"toggle": 1})
    ap.log("Sirène " + ("maintenue" if st.get("gate") else "arrêtée"))


def stop(_):
    ap.api("POST", "/api/siren", {"gate": 0})
    ap.api("POST", "/api/siren", {"chip": 0, "mode": "stop"})


def play(_):
    ap.api("POST", "/api/siren", {"chip": 0})


def hold(_):
    ap.api("POST", "/api/siren", {"chip": 0, "mode": "toggle"})


def reset(_):
    ap.set_eq(**DEFAULT)
    ap.log("Réglages par défaut")


def main():
    ap.effect(PRESETS, {"trigger": trigger, "stop": stop, "reset": reset, "chip": play, "chiphold": hold, "chipsave": SOUNDS.store,
                        "chipfactory": SOUNDS.restore}, show, every=1.0)


if __name__ == "__main__":
    main()
