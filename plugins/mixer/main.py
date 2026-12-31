"""Mixage : le moteur audio mélange deux voies, l'entrée son et les instruments, et les retours des effets (filtre résonant,
délai, écho, réverbération), chacun nourri par ses départs, à la place des effets en série ; la console affiche la table
tant que ce plugin est activé. Le plugin publie son état, garde les 3 préréglages (rappel et enregistrement, depuis la
console ou la carte du plugin), applique le routage choisi dans ses réglages et répond à ses boutons (bypass, par défaut)."""
import audiopitx_plugin as ap

# Voie des instruments (sirène dub, sons 8 bits, synthé…) : ses clés gardent leur nom d'origine, « sir », celui du moteur, des
# préréglages enregistrés et des correspondances MIDI
OFF = -40.0                                             # fader tout en bas : fermé
CHANNELS, EFFECTS = ("in", "sir"), ("flt", "dly", "echo", "rev")
MUTES = tuple(f"mix_{x}_mute" for x in CHANNELS + EFFECTS)
# Un préréglage : faders, départs, retours et coupures ; ni le bypass, ni le routage (réglages du plugin)
KEYS = (tuple(f"mix_{c}_level" for c in CHANNELS) + tuple(f"mix_{c}_{e}" for c in CHANNELS for e in EFFECTS)
        + tuple(f"mix_{e}_ret" for e in EFFECTS) + MUTES)
ZERO = {k: 0 if k in MUTES else 0.0 for k in KEYS}
DEFAULT = dict(ZERO, mix_sir_echo=50.0, mix_sir_rev=30.0)
# Préréglages d'usine : remplacés par « Rec » puis un numéro
FACTORY = [
    ("Dub", dict(ZERO, mix_in_dly=25.0, mix_in_rev=10.0, mix_sir_dly=60.0, mix_sir_rev=35.0)),
    ("Sirène dans l'écho", dict(ZERO, mix_sir_level=-3.0, mix_sir_echo=75.0, mix_sir_rev=40.0)),
    ("Ambiance", dict(ZERO, mix_in_echo=10.0, mix_in_rev=30.0, mix_sir_echo=30.0, mix_sir_rev=60.0)),
]
FILTER = {"send": 0, "input": 1, "siren": 2}            # place du filtre résonant
FEEDS = ("flt_dly", "flt_echo", "flt_rev", "dly_echo", "dly_rev", "echo_rev")   # retour d'un effet dans un suivant


def routing():
    """Routage choisi dans les réglages du plugin : réglages du moteur correspondants."""
    r = {"mix_flt_pos": FILTER.get(ap.setting("FILTER", "send"), 0),
         "mix_in_pre": int(ap.setting("IN_SENDS", "post") == "pre"),
         "mix_sir_pre": int(ap.setting("SIREN_SENDS", "post") == "pre")}
    r.update({f"mix_{f}": int(ap.setting(f.upper(), False, bool)) for f in FEEDS})
    return r


ROUTING = routing()


def db(v):
    v = round(v, 1)
    return f"{v:+g}".replace("-", "−").replace(".", ",") if v else "0"


def fader(v, mute, many=False):
    if many:                                            # les instruments
        return "coupés" if mute else "fermés" if v <= OFF else f"{db(v)} dB"
    return "coupée" if mute else "fermée" if v <= OFF else f"{db(v)} dB"


def named(e, x):
    return {"flt": f"filtre {x}", "dly": f"délai {x}", "echo": f"écho {x}", "rev": f"réverb {x}"}[e]


def channel(v, c):
    """« −3 dB, délai 60 %, réverb 35 % » ; voie coupée : rien d'autre à dire."""
    out = [fader(v.get(f"mix_{c}_level", 0), v.get(f"mix_{c}_mute"), c == "sir")]
    if not v.get(f"mix_{c}_mute"):
        out += [named(e, f"{round(v[f'mix_{c}_{e}'])} %") for e in EFFECTS if round(v.get(f"mix_{c}_{e}", 0))]
    return ", ".join(out)


def returns(v):
    """Retours qui ne sont pas à 0 dB (« délai −6 dB, écho coupé »), ou « 0 dB »."""
    out = []
    for e in EFFECTS:
        r = v.get(f"mix_{e}_ret", 0)
        if v.get(f"mix_{e}_mute") or r <= OFF:
            out.append(named(e, "coupé"))
        elif db(r) != "0":
            out.append(named(e, f"{db(r)} dB"))
    return ", ".join(out) or "0 dB"


def describe(v):
    out, r = [f"entrée {channel(v, 'in')}", f"instruments {channel(v, 'sir')}"], returns(v)
    return " ; ".join(out + ([f"retours {r}"] if r != "0 dB" else []))


PRESETS = ap.Presets(KEYS, FACTORY, DEFAULT, describe, ints=MUTES)


def show(eq):
    if "mix_on" not in eq:                              # page mise à jour, moteur pas encore redémarré
        ap.status("Moteur audio à redémarrer : sa version ne connaît pas encore le mixage", False)
        return
    if any(int(eq.get(k, v)) != v for k, v in ROUTING.items()):
        eq = ap.set_eq(**ROUTING)
        ap.log("Routage appliqué")
    data = {"bypass": bool(eq.get("mix_bypass")), **PRESETS.data(eq)}
    ap.status("En bypass : effets en série" if eq.get("mix_bypass") else "En service", True, data=data,
              Entrée=channel(eq, "in"), Instruments=channel(eq, "sir"), Retours=returns(eq), Préréglage=PRESETS.label(eq))


def bypass(_):
    eq = ap.set_eq(mix_bypass=0 if ap.eq().get("mix_bypass") else 1)
    ap.log("Bypass " + ("activé" if eq.get("mix_bypass") else "désactivé"))


def reset(_):
    ap.set_eq(mix_bypass=1, **DEFAULT)
    ap.log("Réglages par défaut")


def main():
    ap.effect(PRESETS, {"bypass": bypass, "reset": reset}, show)


if __name__ == "__main__":
    main()
