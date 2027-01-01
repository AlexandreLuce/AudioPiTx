"""Surface de contrôle MIDI : un contrôleur USB (Akai MPK mini, APC mini, Launch Control XL, nanoKONTROL2,
X-Touch Mini, surfaces Mackie Control…) règle les égaliseurs, les deux filtres résonants (et leurs kills), le délai
analogique, l'écho et la réverbération, joue la sirène dub (pad tenu ou maintenu), rappelle les préréglages et pilote
l'enregistreur (démarrer / arrêter, automatique, nouveau fichier) s'il est installé.

Le MIDI est lu directement sur le périphérique ALSA brut (/dev/snd/midiC*D*, groupe audio), sans bibliothèque.
Chaque commande du contrôleur (CC d'un bouton rotatif absolu ou relatif, CC 14 bits, note d'un pad, pitch bend,
changement de programme) est associée à une fonction. Un profil par contrôleur connu (profiles.py) donne sa
disposition d'usine et ses associations par défaut ; l'apprentissage depuis la page (port 8942) les change, et le
tout est gardé dans STATE_DIR, un jeu d'associations par profil. Le retour vers le contrôleur (voyants, anneaux,
curseurs motorisés, écran Mackie) montre l'état des réglages, même changés ailleurs (page web, appli).
Les touches du clavier (hors pads et commandes associées), ses molettes et sa pédale partent vers le plugin « Synthé
analogique » ou « Basse acid » s'il tourne, les pads sans fonction (canal 10) vers « Boîte à rythmes Beat88 » (table INSTR) : un
périphérique MIDI n'a qu'un lecteur à la fois. Les changements de programme (Program Change) non associés choisissent les
programmes de la boîte à rythmes (canal 10), ou les motifs et les sons de la basse.
Pour un Akai MPK mini (premier modèle, 2010), la page lit ses 4 programmes et peut écrire un préréglage « AudioPiTx » (SysEx).
Le contrôleur peut aussi être branché sur un PC ou une tablette : la page, ouverte là-bas en HTTPS (réglage FAR, éteint
d'origine, port FAR_PORT), envoie son MIDI ici (distance.py) ; il passe alors devant un contrôleur branché sur le Pi.
« Jouer avec » (LAYER) donne au contrôleur les fonctions d'un programme dédié, sans rien y écrire.
"""
import errno, gc, glob, json, math, os, queue, re, select, socket, struct, threading, time, unicodedata, urllib.parse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import audiopitx_plugin as ap
import profiles as PR

DEVICE = (ap.setting("DEVICE", "auto") or "auto").strip()
PICKUP = ap.setting("KNOB_MODE", "direct") == "pickup"
WEB_PORT = ap.setting("WEB_PORT", 8942, int)
FAR_ON = ap.setting("FAR", False, bool)
FAR_PORT = ap.setting("FAR_PORT", 8948, int)            # la même page en HTTPS, pour un contrôleur branché ailleurs
MAP_FILE = os.path.join(ap.STATE_DIR, "mapping.json")
BACKUP_FILE = os.path.join(ap.STATE_DIR, "mpk-sauvegarde.json")
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "page.html")
REC_ID = "recorder"

# ------------------------------------------------------------------ fonctions pilotables
BANDS = ("Graves", "Bas-médium", "Haut-médium", "Aigus")
BAND_F = ((20, 2000), (40, 8000), (200, 16000), (1000, 20000))      # bornes de fréquence de l'émetteur
FUNCS = {}          # id -> label, groupe, type (knob : valeur continue ; toggle / button : déclenché par un appui)


def _f(fid, group, label, kind, **kw):
    FUNCS[fid] = dict(id=fid, group=group, label=label, kind=kind, **kw)


# Préréglages gardés par un plugin de traitement (actions presetN / saveN) : un pad par numéro et un « Rec » par plugin.
# Préfixe des identifiants -> (plugin, nom pour les messages, nombre de préréglages)
PRESETS = {"peq": ("peq", "Égaliseur paramétrique", 3), "geq": ("eq10", "Égaliseur 10 bandes", 3),
           "flt": ("filter", "Filtre résonant", 3), "fx": ("echo", "Écho et réverbération", 5),
           "dly": ("delay", "Délai analogique", 3), "sir": ("siren", "Sirène dub", 3), "mix": ("mixer", "Mixage", 3)}


def _presets(pfx, group, what=""):
    for n in range(1, PRESETS[pfx][2] + 1):
        _f(f"{pfx}_preset{n}", group, f"{what}Préréglage {n} (après « Rec » : y enregistrer le réglage en cours)",
           "button", fxp=n, pre=pfx)
    _f(f"{pfx}_rec", group, f"{what}Rec : le prochain préréglage appuyé enregistre le réglage en cours (8 s pour choisir)",
       "button", arm=pfx)


_f("in_gain", "Niveaux", "Gain d'entrée", "knob", key="in_gain", lo=-24.0, hi=12.0, step=0.5, unit="dB")
_f("gain", "Niveaux", "Gain général (sortie, en fin de chaîne)", "knob", key="gain", lo=-24.0, hi=12.0, step=0.5, unit="dB")
_f("bypass", "Niveaux", "Égaliseur en bypass (marche / arrêt)", "toggle", key="bypass")
_f("flat", "Niveaux", "Égaliseur à plat : 4 bandes à 0 dB, sans kill ni bande hors service", "button")
_presets("peq", "Niveaux", "Égaliseur paramétrique : ")
for _n, _b in enumerate(BANDS, 1):
    _g = f"Bande {_n} · {_b}"
    _f(f"b{_n}_gain", _g, "Gain", "knob", key=f"b{_n}_gain", lo=-12.0, hi=12.0, step=0.5, unit="dB")
    _f(f"b{_n}_freq", _g, "Fréquence", "knob", key=f"b{_n}_freq", lo=float(BAND_F[_n - 1][0]), hi=float(BAND_F[_n - 1][1]),
       log=True, unit="Hz")
    _f(f"b{_n}_q", _g, "Largeur (Q)", "knob", key=f"b{_n}_q", lo=0.3, hi=5.0, log=True, unit="")
    _f(f"b{_n}_kill", _g, "Kill (marche / arrêt)", "toggle", key=f"b{_n}_kill")
    _f(f"b{_n}_byp", _g, "Hors service (marche / arrêt)", "toggle", key=f"b{_n}_byp")
for _n, _b in enumerate(BANDS, 1):
    _f(f"sel_b{_n}", "Bande choisie", f"Choisir la bande {_n} ({_b})", "button", sel=_n)
_f("sel_gain", "Bande choisie", "Gain de la bande choisie", "knob", part="gain", lo=-12.0, hi=12.0, step=0.5, unit="dB")
_f("sel_freq", "Bande choisie", "Fréquence de la bande choisie", "knob", part="freq", lo=20.0, hi=20000.0, log=True, unit="Hz")
_f("sel_q", "Bande choisie", "Largeur (Q) de la bande choisie", "knob", part="q", lo=0.3, hi=5.0, log=True, unit="")
_f("sel_kill", "Bande choisie", "Kill de la bande choisie", "toggle", part="kill")
GEQ = (31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
GEQ_NAMES = [f"{round(f)} Hz" if f < 1000 else f"{f // 1000:g} kHz" for f in GEQ]
for _n, _name in enumerate(GEQ_NAMES, 1):
    _f(f"geq_{_n}", "Égaliseur 10 bandes (plugin)", f"Bande {_name}", "knob", key=f"geq_{_n}", lo=-12.0, hi=12.0, step=0.5, unit="dB")
_f("geq_bypass", "Égaliseur 10 bandes (plugin)", "Bypass du 10 bandes (marche / arrêt)", "toggle", key="geq_bypass")
_f("geq_flat", "Égaliseur 10 bandes (plugin)", "10 bandes à plat (toutes à 0 dB)", "button")
_presets("geq", "Égaliseur 10 bandes (plugin)")
FLT_G = "Filtre résonant (plugin)"
FLT_TYPES = ("passe-bas", "passe-haut", "passe-bande")
_f("flt_freq", FLT_G, "Fréquence du filtre", "knob", key="flt_freq", lo=20.0, hi=20000.0, log=True, unit="Hz")
_f("flt_res", FLT_G, "Résonance", "knob", key="flt_res", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("flt_gain", FLT_G, "Gain du filtre", "knob", key="flt_gain", lo=-24.0, hi=12.0, step=0.5, unit="dB")
_f("flt_dj", FLT_G, "Balayage DJ : passe-bas à gauche, filtre neutre au milieu, passe-haut à droite", "knob", dj=True)
_f("flt_bypass", FLT_G, "Bypass du filtre (marche / arrêt)", "toggle", key="flt_bypass")
_f("flt_type", FLT_G, "Type suivant (passe-bas, passe-haut, passe-bande)", "button")
_f("flt_slope", FLT_G, "Pente 24 dB par octave (marche / arrêt ; arrêt : 12 dB)", "toggle", key="flt_slope")
_f("flt_kill", FLT_G, "Kill du filtre 1 (retire la bande qu'il laisse passer)", "toggle", key="flt_kill")
_f("flt2_freq", FLT_G, "Filtre 2 : fréquence", "knob", key="flt2_freq", lo=20.0, hi=20000.0, log=True, unit="Hz")
_f("flt2_res", FLT_G, "Filtre 2 : résonance", "knob", key="flt2_res", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("flt2_gain", FLT_G, "Filtre 2 : gain", "knob", key="flt2_gain", lo=-24.0, hi=12.0, step=0.5, unit="dB")
_f("flt2_bypass", FLT_G, "Filtre 2 : bypass (marche / arrêt)", "toggle", key="flt2_bypass")
_f("flt2_type", FLT_G, "Filtre 2 : type suivant", "button")
_f("flt2_slope", FLT_G, "Filtre 2 : pente 24 dB (marche / arrêt)", "toggle", key="flt2_slope")
_f("flt2_kill", FLT_G, "Kill du filtre 2 (retire la bande qu'il laisse passer)", "toggle", key="flt2_kill")
_presets("flt", FLT_G)
SIR_G = "Sirène dub (plugin)"
SIR_WAVES = ("sinus", "triangle", "carré", "dent de scie")
SIR_LFOS = ("sinus", "triangle", "carré", "rampe montante", "rampe descendante")
_f("sir_play", SIR_G, "Sirène : sonne tant que la commande est tenue", "button")
_f("sir_latch", SIR_G, "Sirène maintenue (marche / arrêt)", "button")
_f("sir_pitch", SIR_G, "Sirène : hauteur", "knob", key="sir_pitch", lo=30.0, hi=5000.0, log=True, unit="Hz")
_f("sir_rate", SIR_G, "Sirène : vitesse de la modulation", "knob", key="sir_rate", lo=0.05, hi=40.0, log=True, unit="Hz")
_f("sir_depth", SIR_G, "Sirène : profondeur de la modulation", "knob", key="sir_depth", lo=0.0, hi=24.0, step=0.5, unit="dt")
_f("sir_sweep", SIR_G, "Sirène : glissé au relâchement", "knob", key="sir_sweep", lo=-36.0, hi=36.0, step=1.0, unit="dt")
_f("sir_release", SIR_G, "Sirène : relâchement", "knob", key="sir_release", lo=5.0, hi=8000.0, log=True, unit="ms")
_f("sir_tone", SIR_G, "Sirène : tonalité", "knob", key="sir_tone", lo=200.0, hi=20000.0, log=True, unit="Hz")
_f("sir_level", SIR_G, "Sirène : niveau", "knob", key="sir_level", lo=-60.0, hi=-3.0, step=0.5, unit="dB")
_f("sir_wave", SIR_G, "Sirène : forme suivante (sinus, triangle, carré, dent de scie)", "button")
_f("sir_lfo", SIR_G, "Sirène : modulation suivante", "button")
_presets("sir", SIR_G)
CHP_G = "Sons 8 bits (plugin Sirène dub)"
for _n in range(1, 9):
    _f(f"chip_{_n}", CHP_G, f"Jouer le son 8 bits {_n} (maintenu : il prend la place du son en cours, ou s'arrête si c'est lui)",
       "button", chip=_n)
_f("chip_hold", CHP_G, "Maintenir le son 8 bits choisi (marche / arrêt)", "button")
_f("chp_level", CHP_G, "Sons 8 bits : niveau", "knob", key="chp_level", lo=-60.0, hi=-3.0, step=0.5, unit="dB")
_f("chp_pitch", CHP_G, "Son 8 bits en cours : hauteur", "knob", key="chp_pitch", lo=30.0, hi=5000.0, log=True, unit="Hz")
_f("chp_rate", CHP_G, "Son 8 bits en cours : vitesse du motif", "knob", key="chp_rate", lo=1.0, hi=40.0, step=0.5, unit="/s")
DLY_G = "Délai analogique (plugin)"
_f("dly_bypass", DLY_G, "Bypass du délai (marche / arrêt ; les répétitions s'éteignent d'elles-mêmes)", "toggle", key="dly_bypass")
_f("dly_mix", DLY_G, "Délai : mélange (0 % son direct seul, 100 % répétitions seules)", "knob", key="dly_mix", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("dly_time", DLY_G, "Délai : temps", "knob", key="dly_time", lo=10.0, hi=2000.0, log=True, unit="ms")
_f("dly_fb", DLY_G, "Délai : répétitions (au-delà de 100 % : auto-oscillation)", "knob", key="dly_fb", lo=0.0, hi=110.0, step=1.0, unit="%")
_f("dly_tone", DLY_G, "Délai : tonalité", "knob", key="dly_tone", lo=500.0, hi=20000.0, log=True, unit="Hz")
_f("dly_low", DLY_G, "Délai : coupe-bas", "knob", key="dly_low", lo=20.0, hi=1000.0, log=True, unit="Hz")
_f("dly_drive", DLY_G, "Délai : saturation", "knob", key="dly_drive", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("dly_mod", DLY_G, "Délai : modulation", "knob", key="dly_mod", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("dly_mode", DLY_G, "Délai : BBD (marche ; arrêt : bande)", "toggle", key="dly_mode")
_f("dly_tap", DLY_G, "Délai : tap tempo (taper au rythme, deux fois ou plus)", "button")
_presets("dly", DLY_G)
MIX_G = "Mixage (plugin)"
MIX_CH = (("in", "Entrée"), ("sir", "Instruments"))
MIX_FX = (("flt", "filtre"), ("dly", "délai"), ("echo", "écho"), ("rev", "réverbération"))
_FAD = dict(lo=-40.0, hi=6.0, step=0.5, unit="dB", pow=1.6, off=True)   # même course que les faders de la console ; tout en bas : fermé
for _c, _b in MIX_CH:
    _f(f"mix_{_c}_level", MIX_G, f"{_b} : fader", "knob", key=f"mix_{_c}_level", **_FAD)
    _f(f"mix_{_c}_mute", MIX_G, f"{_b} : coupure (marche / arrêt)", "toggle", key=f"mix_{_c}_mute")
    for _e, _b2 in MIX_FX:
        _f(f"mix_{_c}_{_e}", MIX_G, f"{_b} : départ vers {_b2}", "knob", key=f"mix_{_c}_{_e}", lo=0.0, hi=100.0, step=1.0, unit="%")
for _e, _b in MIX_FX:
    _f(f"mix_{_e}_ret", MIX_G, f"Retour {_b}", "knob", key=f"mix_{_e}_ret", **_FAD)
    _f(f"mix_{_e}_mute", MIX_G, f"Retour {_b} : coupure (marche / arrêt)", "toggle", key=f"mix_{_e}_mute")
_f("mix_bypass", MIX_G, "Bypass du mixage : effets en série (marche / arrêt)", "toggle", key="mix_bypass")
_presets("mix", MIX_G)
FX_G = "Écho et réverbération (plugin)"
_f("fx_bypass", FX_G, "Bypass de l'écho et de la réverbération (marche / arrêt ; la traîne s'éteint d'elle-même)", "toggle", key="fx_bypass")
_f("echo_level", FX_G, "Écho : niveau (envoi)", "knob", key="echo_level", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("echo_time", FX_G, "Écho : temps", "knob", key="echo_time", lo=10.0, hi=2000.0, log=True, unit="ms")
_f("echo_fb", FX_G, "Écho : répétitions", "knob", key="echo_fb", lo=0.0, hi=95.0, step=1.0, unit="%")
_f("echo_tone", FX_G, "Écho : tonalité", "knob", key="echo_tone", lo=500.0, hi=20000.0, log=True, unit="Hz")
_f("echo_ping", FX_G, "Écho : ping-pong (marche / arrêt)", "toggle", key="echo_ping")
_f("echo_tap", FX_G, "Écho : tap tempo (taper au rythme, deux fois ou plus)", "button")
_f("rev_level", FX_G, "Réverbération : niveau (envoi)", "knob", key="rev_level", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("rev_size", FX_G, "Réverbération : taille", "knob", key="rev_size", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("rev_time", FX_G, "Réverbération : durée", "knob", key="rev_time", lo=0.2, hi=10.0, log=True, unit="s")
_f("rev_damp", FX_G, "Réverbération : amortissement", "knob", key="rev_damp", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("rev_pre", FX_G, "Réverbération : pré-délai", "knob", key="rev_pre", lo=0.0, hi=250.0, step=1.0, unit="ms")
_presets("fx", FX_G)
SYN_G = "Synthé (plugin)"
_f("syn_cut", SYN_G, "Synthé : coupure du filtre", "knob", key="syn_cut", lo=20.0, hi=18000.0, log=True, unit="Hz")
_f("syn_res", SYN_G, "Synthé : résonance", "knob", key="syn_res", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("syn_env", SYN_G, "Synthé : ouverture du filtre par son enveloppe", "knob", key="syn_env", lo=-7.0, hi=7.0, step=0.1, unit="oct")
_f("syn_fd", SYN_G, "Synthé : déclin du filtre", "knob", key="syn_fd", lo=5.0, hi=10000.0, log=True, unit="ms")
_f("syn_aa", SYN_G, "Synthé : attaque", "knob", key="syn_aa", lo=1.0, hi=10000.0, log=True, unit="ms")
_f("syn_ar", SYN_G, "Synthé : relâchement", "knob", key="syn_ar", lo=5.0, hi=10000.0, log=True, unit="ms")
_f("syn_glide", SYN_G, "Synthé : glissé", "knob", key="syn_glide", lo=0.0, hi=5000.0, step=1.0, pow=1 / 3, unit="ms")
_f("syn_drive", SYN_G, "Synthé : saturation", "knob", key="syn_drive", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("syn_lr", SYN_G, "Synthé : vitesse de l'oscillateur lent", "knob", key="syn_lr", lo=0.05, hi=40.0, log=True, unit="Hz")
_f("syn_mod", SYN_G, "Synthé : dose de l'oscillateur lent", "knob", key="syn_mod", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("syn_level", SYN_G, "Synthé : niveau", "knob", key="syn_level", lo=-60.0, hi=-3.0, step=0.5, unit="dB")
for _n in range(1, 9):
    _f(f"syn_preset{_n}", SYN_G, f"Synthé : préréglage {_n}", "button", to=("synth", {"preset": _n}))
_f("syn_prev", SYN_G, "Synthé : préréglage précédent", "button", to=("synth", {"step": -1}))
_f("syn_next", SYN_G, "Synthé : préréglage suivant", "button", to=("synth", {"step": 1}))
_f("syn_panic", SYN_G, "Synthé : tout relâcher", "button", to=("synth", {"panic": 1}))
TB_G = "Basse acid (plugin)"
_f("tb_cut", TB_G, "Basse acid : coupure du filtre", "knob", key="tb_cut", lo=100.0, hi=5000.0, log=True, unit="Hz")
_f("tb_res", TB_G, "Basse acid : résonance", "knob", key="tb_res", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("tb_env", TB_G, "Basse acid : ouverture du filtre par l'enveloppe", "knob", key="tb_env", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("tb_decay", TB_G, "Basse acid : déclin", "knob", key="tb_decay", lo=100.0, hi=3000.0, log=True, unit="ms")
_f("tb_acc", TB_G, "Basse acid : force des accents", "knob", key="tb_acc", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("tb_drive", TB_G, "Basse acid : saturation", "knob", key="tb_drive", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("tb_slide", TB_G, "Basse acid : durée du glissé", "knob", key="tb_slide", lo=10.0, hi=400.0, log=True, unit="ms")
_f("tb_tempo", TB_G, "Basse acid : tempo", "knob", key="tb_tempo", lo=40.0, hi=240.0, step=0.5, unit="BPM")
_f("tb_shuf", TB_G, "Basse acid : shuffle", "knob", key="tb_shuf", lo=50.0, hi=75.0, step=1.0, unit="%")
_f("tb_trans", TB_G, "Basse acid : transposition du motif", "knob", key="tb_trans", lo=-24.0, hi=24.0, step=1.0, unit="dt")
_f("tb_level", TB_G, "Basse acid : volume", "knob", key="tb_level", lo=-60.0, hi=-3.0, step=0.5, unit="dB")
_f("tb_run", TB_G, "Basse acid : marche / arrêt du motif", "button", to=("bass33", {"run": "toggle"}))
_f("tb_prev", TB_G, "Basse acid : motif précédent", "button", to=("bass33", {"pstep": -1}))
_f("tb_next", TB_G, "Basse acid : motif suivant", "button", to=("bass33", {"pstep": 1}))
for _n in range(1, 17):
    _f(f"tb_pat{_n}", TB_G, f"Basse acid : motif {_n}", "button", to=("bass33", {"pattern": _n}))
for _n in range(1, 9):
    _f(f"tb_preset{_n}", TB_G, f"Basse acid : son {_n}", "button", to=("bass33", {"preset": _n}))
_f("tb_wave", TB_G, "Basse acid : dent de scie / carré", "button", to=("bass33", {"wave": "toggle"}))
_f("tb_panic", TB_G, "Basse acid : tout arrêter", "button", to=("bass33", {"panic": 1}))
TR_G = "Boîte à rythmes Beat88 (plugin)"
TR_KNOBS = (("tempo", "Beat88 : tempo", "BPM"), ("swing", "Beat88 : balancement", "Bal"), ("level", "Beat88 : volume", "Niv"),
            ("acc", "Beat88 : force des accents", "Acc"), ("bdl", "Beat88 : grosse caisse, niveau", "BDn"),
            ("bdt", "Beat88 : grosse caisse, tonalité", "BDt"), ("bdd", "Beat88 : grosse caisse, déclin", "BDd"),
            ("sdl", "Beat88 : caisse claire, niveau", "SDn"), ("sdt", "Beat88 : caisse claire, tonalité", "SDt"),
            ("sds", "Beat88 : caisse claire, timbre", "SDs"), ("ltl", "Beat88 : tom grave, niveau", "LTn"),
            ("ltt", "Beat88 : tom grave, accord", "LTa"), ("mtl", "Beat88 : tom médium, niveau", "MTn"),
            ("mtt", "Beat88 : tom médium, accord", "MTa"), ("htl", "Beat88 : tom aigu, niveau", "HTn"),
            ("htt", "Beat88 : tom aigu, accord", "HTa"), ("rsl", "Beat88 : rimshot, niveau", "RSn"), ("cpl", "Beat88 : clap, niveau", "CPn"),
            ("cbl", "Beat88 : cloche, niveau", "CBn"), ("cyl", "Beat88 : cymbale, niveau", "CYn"),
            ("cyt", "Beat88 : cymbale, tonalité", "CYt"), ("cyd", "Beat88 : cymbale, déclin", "CYd"),
            ("ohl", "Beat88 : charleston ouvert, niveau", "OHn"), ("ohd", "Beat88 : charleston ouvert, déclin", "OHd"),
            ("chl", "Beat88 : charleston fermé, niveau", "CHn"))
TR_RANGE = {"tempo": (30.0, 300.0, 0.5, "BPM"), "swing": (50.0, 75.0, 1.0, "%"), "level": (-60.0, -3.0, 0.5, "dB")}
for _k, _b, _ in TR_KNOBS:
    _lo, _hi, _st, _u = TR_RANGE.get(_k, (0.0, 100.0, 1.0, ""))
    _f(f"tr_{_k}", TR_G, _b, "knob", key=f"tr_{_k}", lo=_lo, hi=_hi, step=_st, unit=_u)
_f("tr_run", TR_G, "Beat88 : lecture / arrêt", "button", to=("beat88", {"run": -1}))
_f("tr_rec", TR_G, "Beat88 : enregistrer les frappes (marche / arrêt)", "button", to=("beat88", {"rec": -1}))
_f("tr_tap", TR_G, "Beat88 : tap tempo", "button", to=("beat88", {"tap": 1}))
_f("tr_prev", TR_G, "Beat88 : programme précédent", "button", to=("beat88", {"step": -1}))
_f("tr_next", TR_G, "Beat88 : programme suivant", "button", to=("beat88", {"step": 1}))
for _n in range(1, 17):
    _f(f"tr_prog{_n}", TR_G, f"Beat88 : programme {_n}", "button", to=("beat88", {"prog": _n}))
# Sons, dans l'ordre des seize pads du programme commun ; joués avec la force de la frappe
TR_HITS = (("bd", "Beat88 : grosse caisse"), ("sd", "Beat88 : caisse claire"), ("lt", "Beat88 : tom grave"), ("mt", "Beat88 : tom médium"),
           ("ht", "Beat88 : tom aigu"), ("rs", "Beat88 : rimshot"), ("cp", "Beat88 : clap"), ("cb", "Beat88 : cloche"), ("cy", "Beat88 : cymbale"),
           ("oh", "Beat88 : charleston ouvert"), ("ch", "Beat88 : charleston fermé"), ("lc", "Beat88 : conga grave"),
           ("mc", "Beat88 : conga médium"), ("hc", "Beat88 : conga aigu"), ("cl", "Beat88 : claves"), ("ma", "Beat88 : maracas"))
for _k, _b in TR_HITS:
    _f(f"tr_hit_{_k}", TR_G, _b, "button", to=("beat88", {"hit": _k}))
SMP_G = "Sampler (plugin)"
_f("smp_pvol", SMP_G, "Sampler : volume du dernier pad frappé", "knob", key="smp_pvol", lo=0.0, hi=100.0, step=1.0, unit="%")
_f("smp_ptune", SMP_G, "Sampler : hauteur du dernier pad frappé", "knob", key="smp_ptune", lo=-24.0, hi=24.0, step=1.0, unit="dt")
_f("smp_swing", SMP_G, "Sampler : balancement", "knob", key="smp_swing", lo=50.0, hi=75.0, step=1.0, unit="%")
_f("smp_tempo", SMP_G, "Sampler : tempo", "knob", key="smp_tempo", lo=30.0, hi=300.0, step=0.5, unit="BPM")
_f("smp_quant", SMP_G, "Sampler : quantification", "knob", key="smp_quant", lo=0.0, hi=48.0, step=1.0)
_f("smp_bars", SMP_G, "Sampler : nombre de mesures", "knob", key="smp_bars", lo=1.0, hi=4.0, step=1.0)
_f("smp_level", SMP_G, "Sampler : volume", "knob", key="smp_level", lo=-60.0, hi=-3.0, step=0.5, unit="dB")
_f("smp_run", SMP_G, "Sampler : lecture / arrêt", "button", to=("sampler", {"run": -1}))
_f("smp_rec", SMP_G, "Sampler : enregistrer les frappes (marche / arrêt)", "button", to=("sampler", {"rec": -1}))
_f("smp_undo", SMP_G, "Sampler : annuler (un second appui rétablit)", "button", to=("sampler", {"undo": 1}))
_f("smp_tap", SMP_G, "Sampler : tap tempo", "button", to=("sampler", {"tap": 1}))
_f("smp_prev", SMP_G, "Sampler : programme précédent", "button", to=("sampler", {"step": -1}))
_f("smp_next", SMP_G, "Sampler : programme suivant", "button", to=("sampler", {"step": 1}))
for _n in range(1, 17):                                  # pads de sa banque A : frappés et relâchés, avec leur force
    _f(f"smp_pad{_n}", SMP_G, f"Sampler : pad {_n}", "button", to=("sampler", {}), pad=35 + _n)
MPK_G = "Programmes du MPK mini"
_f("mpk_synth", MPK_G, "MPK mini : programme Synthé", "button", mpk="synth")
_f("mpk_siren", MPK_G, "MPK mini : programme Sirène", "button", mpk="siren")
_f("mpk_acid", MPK_G, "MPK mini : programme Bass33 + Beat88", "button", mpk="acid")
_f("mpk_sampler", MPK_G, "MPK mini : programme Sampler", "button", mpk="sampler")
_f("mpk_main", MPK_G, "MPK mini : programme principal", "button", mpk="main")
_f("rec_toggle", "Enregistreur", "Enregistrement : démarrer / arrêter", "button", rec=True)
_f("rec_auto", "Enregistreur", "Démarrage automatique : marche / arrêt", "button", rec=True)
_f("rec_split", "Enregistreur", "Nouveau fichier (coupure sans perte)", "button", rec=True)

# Étiquettes courtes pour le dessin du contrôleur
SHORT = {"in_gain": "Gain d'entrée", "gain": "Gain général", "bypass": "Bypass égaliseur", "flat": "Égaliseur à plat",
         "sel_gain": "Gain (bande choisie)", "sel_freq": "Fréquence (bande choisie)", "sel_q": "Q (bande choisie)",
         "sel_kill": "Kill (bande choisie)", "rec_toggle": "Enregistrer / arrêter", "rec_auto": "Automatique",
         "rec_split": "Nouveau fichier", "geq_bypass": "Bypass 10 bandes", "geq_flat": "10 bandes à plat"}
SHORT.update({f"geq_{_n}": f"10 bandes : {_name}" for _n, _name in enumerate(GEQ_NAMES, 1)})
SHORT.update({"fx_bypass": "Bypass effets", "echo_level": "Écho : niveau", "echo_time": "Écho : temps",
              "echo_fb": "Écho : répétitions", "echo_tone": "Écho : tonalité", "echo_ping": "Ping-pong", "echo_tap": "Tap tempo",
              "rev_level": "Réverb : niveau", "rev_size": "Réverb : taille", "rev_time": "Réverb : durée",
              "rev_damp": "Réverb : amortis.", "rev_pre": "Réverb : pré-délai", "fx_rec": "Effets : Rec préréglage"})
SHORT.update({f"fx_preset{_n}": f"Effets : préréglage {_n}" for _n in range(1, 6)})
for _p, _s in (("peq", "Égaliseur"), ("geq", "10 bandes"), ("flt", "Filtre"), ("dly", "Délai"), ("sir", "Sirène"), ("mix", "Mixage")):
    SHORT.update({f"{_p}_preset{_n}": f"{_s} : préréglage {_n}" for _n in range(1, 4)})
    SHORT[f"{_p}_rec"] = f"{_s} : Rec préréglage"
SHORT.update({"flt_freq": "Filtre : fréquence", "flt_res": "Filtre : résonance", "flt_gain": "Filtre : gain",
              "flt_dj": "Filtre DJ", "flt_bypass": "Bypass filtre", "flt_type": "Filtre : type", "flt_slope": "Filtre 24 dB"})
SHORT.update({"dly_bypass": "Bypass délai", "dly_mix": "Délai : mélange", "dly_time": "Délai : temps",
              "dly_fb": "Délai : répétitions", "dly_tone": "Délai : tonalité", "dly_low": "Délai : coupe-bas",
              "dly_drive": "Délai : saturation", "dly_mod": "Délai : modulation", "dly_mode": "Délai BBD",
              "dly_tap": "Délai : tap tempo"})
SHORT.update({"flt_kill": "Kill filtre 1", "flt2_freq": "Filtre 2 : fréquence", "flt2_res": "Filtre 2 : résonance",
              "flt2_gain": "Filtre 2 : gain", "flt2_bypass": "Bypass filtre 2", "flt2_type": "Filtre 2 : type",
              "flt2_slope": "Filtre 2 : 24 dB", "flt2_kill": "Kill filtre 2", "sir_play": "Sirène (tenir)",
              "sir_latch": "Sirène maintenue", "sir_pitch": "Sirène : hauteur", "sir_rate": "Sirène : vitesse",
              "sir_depth": "Sirène : profondeur", "sir_sweep": "Sirène : glissé", "sir_release": "Sirène : relâchement",
              "sir_tone": "Sirène : tonalité", "sir_level": "Sirène : niveau", "sir_wave": "Sirène : forme",
              "sir_lfo": "Sirène : modulation"})
SHORT.update({f"syn_preset{_n}": f"Synthé : préréglage {_n}" for _n in range(1, 9)})
SHORT.update({"syn_cut": "Synthé : coupure", "syn_res": "Synthé : résonance", "syn_env": "Synthé : enveloppe", "syn_fd": "Synthé : déclin",
              "syn_aa": "Synthé : attaque", "syn_ar": "Synthé : relâche", "syn_glide": "Synthé : glissé", "syn_drive": "Synthé : saturation",
              "syn_lr": "Synthé : vitesse", "syn_mod": "Synthé : modulation", "syn_level": "Synthé : niveau", "syn_prev": "Synthé : précédent",
              "syn_next": "Synthé : suivant", "syn_panic": "Synthé : relâcher"})
SHORT.update({f"tb_pat{_n}": f"Basse : motif {_n}" for _n in range(1, 17)})
SHORT.update({f"tb_preset{_n}": f"Basse : son {_n}" for _n in range(1, 9)})
SHORT.update({"tb_cut": "Basse : coupure", "tb_res": "Basse : résonance", "tb_env": "Basse : enveloppe", "tb_decay": "Basse : déclin",
              "tb_acc": "Basse : accent", "tb_drive": "Basse : saturation", "tb_slide": "Basse : glissé", "tb_tempo": "Basse : tempo",
              "tb_shuf": "Basse : shuffle", "tb_trans": "Basse : transposer", "tb_level": "Basse : volume", "tb_run": "Basse : marche",
              "tb_prev": "Basse : précédent", "tb_next": "Basse : suivant", "tb_wave": "Basse : onde", "tb_panic": "Basse : arrêter"})
SHORT.update({f"tr_{_k}": _b for _k, _b, _ in TR_KNOBS})
SHORT.update({f"tr_prog{_n}": f"Beat88 : programme {_n}" for _n in range(1, 17)})
SHORT.update({f"tr_hit_{_k}": _b for _k, _b in TR_HITS})
SHORT.update({"tr_run": "Beat88 : lecture", "tr_rec": "Beat88 : enregistrer", "tr_tap": "Beat88 : tap tempo", "tr_prev": "Beat88 : précédent",
              "tr_next": "Beat88 : suivant"})
SHORT.update({f"smp_pad{_n}": f"Sampler : pad {_n}" for _n in range(1, 17)})
SHORT.update({"smp_pvol": "Sampler : vol. du pad", "smp_ptune": "Sampler : haut. du pad", "smp_swing": "Sampler : balanc.", "smp_tempo": "Sampler : tempo",
              "smp_quant": "Sampler : quantif.", "smp_bars": "Sampler : mesures", "smp_level": "Sampler : volume", "smp_run": "Sampler : lecture",
              "smp_rec": "Sampler : enregistrer", "smp_undo": "Sampler : annuler", "smp_tap": "Sampler : tap tempo", "smp_prev": "Sampler : précédent",
              "smp_next": "Sampler : suivant"})
SHORT.update({"mpk_synth": "MPK : Synthé", "mpk_siren": "MPK : Sirène", "mpk_acid": "MPK : Bass33 + Beat88", "mpk_sampler": "MPK : Sampler", "mpk_main": "MPK : principal"})
SHORT.update({f"chip_{_n}": f"Son 8 bits {_n}" for _n in range(1, 9)})
SHORT.update({"chip_hold": "Son 8 bits maintenu", "chp_level": "Sons 8 bits : niveau", "chp_pitch": "Son 8 bits : hauteur",
              "chp_rate": "Son 8 bits : vitesse", "mix_bypass": "Bypass mixage"})
for _c, _b in MIX_CH:
    SHORT.update({f"mix_{_c}_level": f"{_b} : fader", f"mix_{_c}_mute": f"{_b} : coupure"})
    SHORT.update({f"mix_{_c}_{_e}": f"{_b} vers {_b2}" for _e, _b2 in MIX_FX})
for _e, _b in MIX_FX:
    SHORT.update({f"mix_{_e}_ret": f"Retour {_b}", f"mix_{_e}_mute": f"Retour {_b} coupé"})
# Balayage DJ : zone neutre au milieu (filtre en bypass) ; passe-bas de 20 kHz à 60 Hz vers la gauche, passe-haut de
# 20 Hz à 10 kHz vers la droite (le moteur passe d'un type à l'autre par un fondu, sans clic)
DJ_DEAD = 0.03
DJ_LP = (20000.0, 60.0)
DJ_HP = (20.0, 10000.0)
for _n, _b in enumerate(BANDS, 1):
    SHORT.update({f"b{_n}_gain": f"{_b} : gain", f"b{_n}_freq": f"{_b} : fréquence", f"b{_n}_q": f"{_b} : Q",
                  f"b{_n}_kill": f"{_b} : kill", f"b{_n}_byp": f"{_b} : hors service", f"sel_b{_n}": f"Bande {_n} ({_b})"})

# Noms de 6 caractères pour l'écran des surfaces Mackie Control (ASCII)
ABBR = {"in_gain": "Entree", "gain": "Gain", "sel_gain": "Sel dB", "sel_freq": "Sel Hz", "sel_q": "Sel Q",
        "flt_freq": "Flt Hz", "flt_res": "Reso", "flt_gain": "Flt dB", "flt_dj": "DJ", "echo_level": "Echo",
        "echo_time": "Temps", "echo_fb": "Repet", "echo_tone": "Tonal", "rev_level": "Reverb", "rev_size": "Taille",
        "rev_time": "Duree", "rev_damp": "Amorti", "rev_pre": "PreDel", "dly_mix": "DlyMix", "dly_time": "DlyTps",
        "dly_fb": "DlyRep", "dly_tone": "DlyTon", "dly_low": "DlyBas", "dly_drive": "DlySat", "dly_mod": "DlyMod",
        "flt2_freq": "F2 Hz", "flt2_res": "F2 Res", "flt2_gain": "F2 dB", "sir_pitch": "SirHz", "sir_rate": "SirVit",
        "sir_depth": "SirPrf", "sir_sweep": "SirGli", "sir_release": "SirRel", "sir_tone": "SirTon", "sir_level": "SirNiv",
        "syn_cut": "SynHz", "syn_res": "SynRes", "syn_env": "SynEnv", "syn_fd": "SynDec", "syn_aa": "SynAtt", "syn_ar": "SynRel",
        "syn_glide": "SynGli", "syn_drive": "SynSat", "syn_lr": "SynVit", "syn_mod": "SynMod", "syn_level": "SynNiv",
        "smp_pvol": "SmpPad", "smp_ptune": "SmpTun", "smp_swing": "SmpSwg", "smp_tempo": "SmpBPM", "smp_quant": "SmpQtz", "smp_bars": "SmpMes",
        "smp_level": "SmpNiv",
        "tb_cut": "BasHz", "tb_res": "BasRes", "tb_env": "BasEnv", "tb_decay": "BasDec", "tb_acc": "BasAcc", "tb_drive": "BasSat",
        "tb_slide": "BasGli", "tb_tempo": "BasBPM", "tb_shuf": "BasShu", "tb_trans": "BasTrp", "tb_level": "BasNiv",
        **{f"tr_{_k}": "B88" + _s for _k, _, _s in TR_KNOBS}}
ABBR.update({"chp_level": "8bNiv", "chp_pitch": "8bHz", "chp_rate": "8bVit", "mix_in_level": "Entree", "mix_sir_level": "Instru",
             "mix_flt_ret": "RetFlt", "mix_dly_ret": "RetDly", "mix_echo_ret": "RetEch", "mix_rev_ret": "RetRev"})
ABBR.update({f"mix_{_c}_{_e}": f"{_a}>{_b}" for _c, _a in (("in", "En"), ("sir", "Is"))
             for _e, _b in (("flt", "Flt"), ("dly", "Dly"), ("echo", "Ech"), ("rev", "Rev"))})
ABBR.update({f"b{_n}_{_k}": f"B{_n} {_u}" for _n in range(1, 5) for _k, _u in (("gain", "dB"), ("freq", "Hz"), ("q", "Q"))})
ABBR.update({f"geq_{_n}": "G" + _name.replace(" Hz", "").replace(" kHz", "k").replace(",", ".")
             for _n, _name in enumerate(GEQ_NAMES, 1)})

# Lecture d'un CC rotatif : absolu (0 à 127) ou relatif (encodeur sans fin : chaque message dit de combien tourner)
MODES = {"auto": "Auto (relatif reconnu seul)", "abs": "Absolu", "rel": "Relatif (codage reconnu seul)",
         "rel2c": "Relatif 1 / 127", "rel64": "Relatif 65 / 63", "relsm": "Relatif 1 / 65 (Mackie)"}
BTN_MODES = {"toggle": "Appui : bascule", "follow": "Suit la commande (maintien)"}
REL_TRIG = {1, 2, 3, 61, 62, 63, 65, 66, 67, 125, 126}   # valeurs répétées par un encodeur relatif, jamais par un absolu

# Disposition d'un MPK mini avec le préréglage AudioPiTx : 8 boutons (CC 70 à 77) sur le canal du clavier,
# 16 pads (notes 36 à 51, banque A puis B) sur le canal 10. Rangée du haut K1-K4, du bas K5-K8 ; pads 1-4 en bas.
PRESET_KNOB_CC = list(range(70, 78))
PRESET_PAD_NOTES = list(range(36, 52))
PRESET_PAD_CH = 9                      # canal 10


def default_layout(key_ch=0):
    return {"knobs": [[key_ch, c] for c in PRESET_KNOB_CC], "pads": [[PRESET_PAD_CH, n] for n in PRESET_PAD_NOTES],
            "source": "préréglage AudioPiTx"}


# ------------------------------------------------------------------ Akai MPK mini, premier modèle (SysEx)
MPK = "Akai MPK mini mk1"                # famille 7C ; essayé avec le vrai (2010) ; aucun mk2 essayé
MPK_HEAD = [0x47, 0x7F, 0x7C]           # Akai, tous appareils, MPK mini
MPK_LEN = 0x66                           # 102 octets : programme, canaux, arpégiateur, 16 pads, 8 boutons

MPK_DIV = ("1/4", "1/4T", "1/8", "1/8T", "1/16", "1/16T", "1/32", "1/32T")      # arpégiateur, dans l'ordre de ses octets
MPK_ARP = ("UP", "DOWN", "EXCL", "INCL", "RAND", "ORDER")      # d'après une source non officielle ; sur les touches, ORDER est avant RAND


def mpk_decode(d):
    """Programme du MPK mini (102 octets) -> dictionnaire lisible."""
    pads = [{"note": d[14 + 4 * i], "cc": d[15 + 4 * i], "pc": d[16 + 4 * i], "toggle": d[17 + 4 * i]} for i in range(16)]
    knobs = [{"cc": d[78 + 3 * i], "min": d[79 + 3 * i], "max": d[80 + 3 * i]} for i in range(8)]
    return {"prog": d[0], "pad_ch": d[1], "key_ch": d[2], "octave": d[3] - 4, "transpose": d[4] - 12 if d[4] <= 24 else "?", "tempo": d[11] * 128 + d[12],
            "arp": [MPK_DIV[d[6]] if d[6] < 8 else "?", MPK_ARP[d[7]] if d[7] < 6 else "?", d[13] if d[13] < 4 else "?"],
            "arp_ext": bool(d[5]) if d[5] < 2 else "?",               # « ? » : octet hors de ce que la notice prévoit
            "pads": pads, "knobs": knobs}


def mpk_layout(d):
    p = mpk_decode(d)
    return {"knobs": [[p["key_ch"], k["cc"]] for k in p["knobs"]],
            "pads": [[p["pad_ch"], x["note"]] for x in p["pads"]], "source": f"programme {p['prog']} du MPK mini"}


def mpk_preset(base):
    """Préréglage AudioPiTx tiré d'un programme existant : pads sur le canal 10 (notes 36 à 51, sans maintien),
    boutons CC 70 à 77 sur toute leur course ; le reste (canal et octave du clavier, arpégiateur) est gardé."""
    d = list(base)
    d[1] = PRESET_PAD_CH
    if d[2] == PRESET_PAD_CH:
        d[2] = 0
    for i, n in enumerate(PRESET_PAD_NOTES):
        d[14 + 4 * i] = n
        d[17 + 4 * i] = 0
    for i, c in enumerate(PRESET_KNOB_CC):
        d[78 + 3 * i: 81 + 3 * i] = [c, 0, 127]
    return d


# Programmes dédiés du MPK mini. Chacun a son canal (clavier et boutons) et ses notes de pads (canal 10) : ses commandes
# sont reconnues sans demander au MPK quel programme est choisi, et ne touchent pas aux associations des autres programmes.
# Clavier : canal 13, les 64 pads du sampler ; 14, la basse ; 15, la sirène joue la note ; 16, le synthé. slot : emplacement proposé pour l'écrire.
MPK_KINDS = {
    "synth": {"name": "Synthé", "slot": 2, "ch": 15, "pad": 52,
              "knobs": ["syn_cut", "syn_res", "syn_env", "syn_fd", "syn_aa", "syn_ar", "syn_glide", "syn_level"],
              "pads": [*(f"syn_preset{n}" for n in range(1, 9)),
                       "syn_prev", "syn_next", "syn_panic", "echo_tap", "dly_bypass", "fx_bypass", "mpk_siren", "mpk_main"]},
    "siren": {"name": "Sirène", "slot": 3, "ch": 14, "pad": 68,
              "knobs": ["sir_pitch", "sir_rate", "sir_depth", "sir_sweep", "sir_release", "sir_tone", "mix_sir_echo", "sir_level"],
              "pads": [*(f"chip_{n}" for n in range(1, 9)),
                       "sir_play", "sir_latch", "sir_wave", "sir_lfo", "chip_hold", "echo_tap", "mpk_synth", "mpk_main"]},
    # commun à la basse (clavier et boutons) et à la boîte à rythmes Beat88 (pads)
    "acid": {"name": "Bass33 + Beat88", "slot": 1, "ch": 13, "pad": 100,
             "knobs": ["tb_cut", "tb_res", "tb_env", "tb_decay", "tb_acc", "tb_drive", "tb_tempo", "tb_level"],
             "pads": [f"tr_hit_{k}" for k, _ in TR_HITS]},
    # pads A : ses huit premiers sons ; pads B : enregistrer sans toucher à l'écran ; clavier : ses 64 pads, note 36 pour le premier
    # play : appelé sans être dans le MPK mini, il est joué par « Jouer avec » ; l'écrire se demande sur la page du plugin
    "sampler": {"name": "Sampler", "slot": 1, "ch": 12, "pad": 84, "play": True,
                "knobs": ["smp_pvol", "smp_ptune", "smp_swing", "smp_tempo", "smp_quant", "smp_bars", "mix_sir_echo", "smp_level"],
                "pads": [*(f"smp_pad{n}" for n in range(1, 9)),
                         "smp_run", "smp_rec", "smp_undo", "smp_tap", "smp_prev", "smp_next", "mpk_acid", "mpk_main"]},
}


def mpk_program(kind, base):
    """Programme dédié (clé de MPK_KINDS) tiré d'un programme existant (octave et arpégiateur gardés)."""
    k, d = MPK_KINDS[kind], mpk_preset(base)
    d[2] = k["ch"]
    for i in range(16):
        d[14 + 4 * i] = k["pad"] + i
    return d


def mpk_kind(g):
    """Programme dédié reconnu à ses canaux, notes et CC (dictionnaire de mpk_decode), ou None."""
    return next((n for n, k in MPK_KINDS.items() if g["pad_ch"] == PRESET_PAD_CH and g["key_ch"] == k["ch"]
                 and [x["cc"] for x in g["knobs"]] == PRESET_KNOB_CC
                 and [x["note"] for x in g["pads"]] == list(range(k["pad"], k["pad"] + 16))), None)


# ------------------------------------------------------------------ état partagé
LOCK = threading.RLock()
S = {
    "device": None, "devices": [], "error": "", "model": "", "learn": None, "sel": 1,
    "monitor": deque(maxlen=40), "last": None, "flash": {}, "programs": {}, "busy": "",
    "active": "mpk2", "detected": None, "tpl": None, "sections": [],
    "far": None,                                         # contrôleur à distance : d'où il est joué
    "slots": {}, "prog": 0, "main": 0, "evt": 0.0,       # MPK mini : emplacement des programmes dédiés, programme choisi, le principal
}
# Associations, un jeu par profil : {"profile": "auto" ou identifiant, "last": dernier profil actif,
# "entries": {profil: {"mapping": [...], "feedback": None/bool, "seen": [...], "layout" (mpk2)}}}
# "layer" : programme dédié joué sans être écrit dans le contrôleur, ou None
MAP = {"profile": "auto", "last": "mpk2", "entries": {}, "legacy": False, "layer": None}
CTL = {}                                  # (type, canal, numéro) -> commande du profil actif
MIDX = {}                                 # (type, canal, numéro) -> association du profil actif
OVER = {}                                 # celles du programme joué par « Jouer avec » : elles passent devant
SEEN = {}                                 # commandes reçues : (type, canal, numéro) -> {"mid": valeur entre 1 et 126 vue}
EQC = {"eq": {}, "t": 0.0}               # derniers réglages connus de l'égaliseur
REC = {"t": 0.0, "installed": False, "active": False, "data": {}, "until": 0.0, "error": ""}
PLUG = {}                                 # état publié par les autres plugins (préréglage en cours…)


def parse_key(s):
    mt = re.match(r"^(cc|note|pb|pc):(-1|\d{1,2}):(\d{1,3})$", str(s or ""))
    if not mt or int(mt.group(2)) > 15 or int(mt.group(3)) > 127:
        return None
    return mt.group(1), int(mt.group(2)), int(mt.group(3))


def kstr(k):
    return f"{k[0]}:{k[1]}:{k[2]}"


def mkey(m):
    return m["type"], m["ch"], m["num"]


def find(key, idx):
    """Association ou commande d'une clé reçue ; le canal -1 veut dire « tous les canaux »."""
    return idx.get(key) or idx.get((key[0], -1, key[2]))


def profile():
    return PR.PROFILES[S["active"]]


def sections(pid, e):
    return PR.mpk2_sections(e["layout"]) if pid == "mpk2" else PR.PROFILES[pid]["sections"]()


def default_mapping(pid, e):
    out = []
    for s in sections(pid, e):
        for c in s["controls"]:
            if c.get("fn"):
                m = {"fn": c["fn"], "type": c["type"], "ch": c["ch"], "num": c["num"]}
                if c.get("mode"):
                    m["mode"] = c["mode"]
                out.append(m)
    return out


def valid_map(m):
    return isinstance(m, dict) and m.get("fn") in FUNCS and parse_key(f"{m.get('type')}:{m.get('ch')}:{m.get('num')}") \
        and (m.get("mode") in (None, *MODES)) and (m.get("btn") in (None, *BTN_MODES))


def entry(pid=None):
    pid = pid or S["active"]
    e = MAP["entries"].get(pid)
    if e is None:
        e = {"mapping": [], "feedback": None, "seen": []}
        if pid == "mpk2":
            e["layout"] = default_layout()
        e["mapping"] = default_mapping(pid, e)
        MAP["entries"][pid] = e
    return e


def phys():
    """Boutons rotatifs et pads du contrôleur, dans leur ordre : {"knobs": [clé…], "pads": [clé…]}. Ceux du programme choisi sur
    un MPK mini, quel que soit le profil ; sinon ceux du profil d'un clavier connu ; None pour les autres."""
    g = S["programs"].get(S["prog"]) if is_mpk() else None
    if g:
        return {"knobs": [("cc", g["key_ch"], x["cc"]) for x in g["knobs"]], "pads": [("note", g["pad_ch"], x["note"]) for x in g["pads"]]}
    if S["active"] not in PR.KEYBOARDS:
        return None
    out = {"knobs": [], "pads": []}
    for sec in sections(S["active"], entry()):
        for c in sorted(sec["controls"], key=lambda c: int(re.sub(r"\D", "", c["label"]) or 0)):
            if c["kind"] in ("knob", "pad"):
                out[c["kind"] + "s"].append((c["type"], c["ch"], c["num"]))
    return out


def set_layer(kind):
    """« Jouer avec » : le clavier, les boutons et les pads prennent les fonctions d'un programme dédié (MPK_KINDS), sans rien
    écrire dans le contrôleur ; None : retour aux associations. Les touches tenues sont relâchées."""
    with LOCK:
        if kind == MAP["layer"]:
            return
        MAP["layer"] = kind
        save_map()
    let_go()
    S["last"] = (time.time(), f"Jouer avec : {MPK_KINDS[kind]['name'] if kind else 'mes associations'}")


def let_go():
    """Touches encore tenues : relâchées partout (la commande qui les relâchera n'aura plus le même rôle)."""
    SIREN["keys"].clear()
    if SIREN["key"] == KEYB:
        siren_hold(False)
    for x in INSTR.values():
        x.release()


def rebuild():
    """Index du profil actif, après un changement de profil ou d'associations."""
    global CTL, MIDX, OVER
    e = entry()
    S["sections"] = sections(S["active"], e)
    ctl = {(c["type"], c["ch"], c["num"]): c for s in S["sections"] for c in s["controls"]}
    ded = {}                                                 # commandes des programmes dédiés présents dans le MPK mini
    for kind, slot in S["slots"].items():                    # quel que soit le profil : ils ont leurs propres canaux
        secs = PR.mpk2_program(MPK_KINDS[kind], PRESET_KNOB_CC, PRESET_PAD_CH)
        for c in (c for s in secs for c in s["controls"]):
            k = (c["type"], c["ch"], c["num"])
            ctl[k] = c
            if c.get("fn") in FUNCS:
                ded[k] = {"fn": c["fn"], "type": k[0], "ch": k[1], "num": k[2]}
        if slot == S["prog"]:                                # le dessin montre le programme choisi
            S["sections"] = secs
    CTL = ctl
    over, ph = {}, phys() if MAP["layer"] else None
    if ph:
        k = MPK_KINDS[MAP["layer"]]
        for key, fn in (*zip(ph["knobs"], k["knobs"]), *zip(ph["pads"], k["pads"])):
            if fn in FUNCS:
                over[key] = {"fn": fn, "type": key[0], "ch": key[1], "num": key[2], "mode": "abs"}
    OVER = over
    MIDX = {**ded, **{mkey(m): m for m in e["mapping"]}, **over}     # une association faite à la main passe devant un programme
    FB_SENT.clear()
    if SIREN["held"] and SIREN["key"] != KEYB and MIDX.get(SIREN["key"], {}).get("fn") != "sir_play":   # associée ailleurs pendant l'appui :
        siren_hold(False)                                    # son relâchement ne serait plus reconnu


def load_map():
    try:
        with open(MAP_FILE, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d.get("entries"), dict):
            MAP["profile"] = d.get("profile") if d.get("profile") in (*PR.PROFILES, "auto") else "auto"
            MAP["last"] = d.get("last") if d.get("last") in PR.PROFILES else "mpk2"
            MAP["legacy"] = bool(d.get("legacy"))
            MAP["layer"] = d.get("layer") if d.get("layer") in tuple(MPK_KINDS) else None
            for pid, e in d["entries"].items():
                if pid in PR.PROFILES and isinstance(e, dict):
                    ne = {"mapping": [m for m in e.get("mapping") or [] if valid_map(m)],
                          "feedback": e.get("feedback") if e.get("feedback") in (None, True, False) else None,
                          "seen": [x for x in e.get("seen") or [] if isinstance(x, list) and len(x) == 4]}
                    if pid == "mpk2":
                        ne["layout"] = e.get("layout") or default_layout()
                    MAP["entries"][pid] = ne
        elif isinstance(d.get("mapping"), list):            # fichier de la version 1.4 : un seul jeu (MPK mini)
            MAP["entries"]["mpk2"] = {"mapping": [m for m in d["mapping"] if valid_map(m)], "feedback": None,
                                      "seen": [], "layout": d.get("layout") or default_layout()}
            MAP["legacy"] = True
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    S["active"] = MAP["profile"] if MAP["profile"] != "auto" else MAP["last"]
    load_seen()
    rebuild()


def save_map():
    """Enregistre les associations (appelé sous LOCK) et remet à jour les index."""
    rebuild()
    entry()["seen"] = [[k[0], k[1], k[2], int(v["mid"])] for k, v in list(SEEN.items())[-64:]]
    tmp = MAP_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(MAP, f, ensure_ascii=False)
    os.replace(tmp, MAP_FILE)


def load_seen():
    SEEN.clear()
    for t, ch, num, mid in entry().get("seen") or []:
        if parse_key(f"{t}:{ch}:{num}"):
            SEEN[(t, ch, num)] = {"mid": bool(mid)}


def choose_profile():
    if MAP["profile"] != "auto":
        return MAP["profile"]
    return S["detected"] or MAP["last"]


def activate(pid, from_device=False):
    """Rend un profil actif (contrôleur branché, ou choix dans la page)."""
    with LOCK:
        if from_device and MAP.get("legacy"):
            # première connexion après la version 1.4 : les associations apprises suivent le contrôleur branché
            MAP["legacy"] = False
            old = MAP["entries"].get("mpk2")
            if pid != "mpk2" and old and pid not in MAP["entries"]:
                learned = {(m["fn"], *mkey(m)) for m in old["mapping"]}
                if learned != {(m["fn"], *mkey(m)) for m in default_mapping("mpk2", old)}:
                    MAP["entries"][pid] = {"mapping": [dict(m) for m in old["mapping"]], "feedback": None, "seen": []}
        changed = pid != S["active"]
        S["active"] = pid
        MAP["last"] = pid
        entry(pid)
        if changed:
            load_seen()
            S["learn"] = None
        for d in (CTLST, VPOS, CAUGHT, LASTX, CC_STATE):
            d.clear()
        try:
            save_map()
        except OSError as e:
            ap.log("Associations non enregistrées :", e)
    if changed:
        ap.log(f"Profil : {PR.PROFILES[pid]['name']}")


def fr(x, n=1):
    s = f"{x:.{n}f}".replace(".", ",").replace("-", "−")
    return s


def fmt_value(fn, v):
    f = FUNCS[fn]
    if v is None:
        return "—"
    if f["kind"] != "knob":
        return "oui" if v else "non"
    if f.get("off") and v <= f["lo"]:
        return "fermé"
    if f.get("unit") == "/s":
        return fr(v, 1 if v % 1 else 0) + " /s"
    if f.get("unit") == "dB":
        return ("+" if v > 0 else "") + fr(v) + " dB"
    if f.get("unit") == "Hz":
        if v >= 1000:
            return fr(v / 1000, 2 if v < 10000 else 1) + " kHz"
        return (fr(v, 2 if v < 10 else 1) if f["hi"] <= 100 else str(round(v))) + " Hz"
    if f.get("unit") == "%":
        return f"{round(v)} %"
    if f.get("unit") == "oct":
        return ("+" if v > 0 else "") + fr(v) + " oct"
    if f.get("unit") == "ms":
        return fr(v / 1000, 2) + " s" if v >= 1000 else f"{round(v)} ms"
    if f.get("unit") == "s":
        return fr(v, 2) + " s"
    if f.get("unit") == "BPM":
        return fr(v, 1 if v % 1 else 0) + " BPM"
    if f.get("unit") == "dt":
        return ("+" if v > 0 else "") + f"{round(v)} dt"
    return fr(v, 2)


def ctl_text(m):
    chs = "tous canaux" if m["ch"] < 0 else f"canal {m['ch'] + 1}"
    if m["type"] == "cc":
        return f"CC {m['num']} · {chs}"
    if m["type"] == "note":
        return f"note {m['num']} · {chs}"
    if m["type"] == "pc":
        return f"programme {m['num'] + 1} · {chs}"
    return f"pitch bend · {chs}"


def ascii6(s, n=6):
    s = unicodedata.normalize("NFKD", str(s).replace("−", "-"))
    return "".join(c for c in s if 32 <= ord(c) < 127)[:n]


def short_value(fn, e):
    """Valeur en 6 caractères pour l'écran Mackie."""
    f = FUNCS[fn]
    if f.get("dj"):
        if e.get("flt_bypass"):
            return "neutre"
        fq = e.get("flt_freq") or 0
        return ("LP " if not e.get("flt_type") else "HP ") + (f"{fq / 1000:.0f}k" if fq >= 1000 else f"{fq:.0f}")
    key, f = target(fn, e)
    v = e.get(key)
    if v is None:
        return ""
    if f["kind"] != "knob":
        return "on" if v else "off"
    if f.get("off") and v <= f["lo"]:
        return "ferme"
    u = f.get("unit")
    if u in ("dB", "oct"):
        return f"{v:+.1f}"
    if u == "Hz":
        if f["hi"] <= 100:
            return f"{v:.2f}" if v < 10 else f"{v:.1f}"
        return f"{v / 1000:.1f}k" if v >= 1000 else f"{v:.0f}"
    if u == "%":
        return f"{v:.0f}%"
    if u == "ms":
        return f"{v / 1000:.2f}s" if v >= 1000 else f"{v:.0f}ms"
    if u == "s":
        return f"{v:.1f}s"
    return f"{v:.2f}"


# ------------------------------------------------------------------ égaliseur
PENDING = {}
SENT = {}                                 # clé -> valeur envoyée, pour le rattrapage
CAUGHT = {}                               # commande -> bouton « accroché » à la valeur actuelle (rattrapage)
LASTX = {}


# ------------------------------------------------------------------ instruments (autres plugins : synthé, basse acid, boîte à rythmes)
class Instrument:
    """Plugin qui joue des notes : il les reçoit, avec ses réglages, par sa prise locale, et publie son état en mémoire vive.
    pre : début du nom de ses réglages ici ; kind : son programme du MPK mini ; pads : prend les notes du canal 10 et les
    changements de programme de ce canal ; progs : prend ceux des autres canaux."""

    def __init__(self, pid, pre, name, kind=None, pads=False, progs=False):
        self.pid, self.pre, self.name, self.kind, self.pads, self.progs = pid, pre, name, kind, pads, progs
        self.run = os.path.join(os.path.dirname(ap.RUN_DIR.rstrip("/\\")), "audiopitx-plugin-" + pid)
        self.v, self.state, self.t, self.set_t, self.alive, self.look = {}, {}, 0.0, 0.0, False, 0.0
        self.sock, self.lost, self.held = None, False, set()
        self.lock = threading.Lock()                     # à part : une touche n'attend ni un enregistrement ni la page

    def on(self):
        """Tourne-t-il ? (sa prise, regardée une fois par seconde)"""
        now = time.monotonic()
        if now - self.look >= 1:
            self.look, self.alive = now, hasattr(socket, "AF_UNIX") and os.path.exists(os.path.join(self.run, "keys.sock"))
        return self.alive

    def send(self, data):
        """Un datagramme ; False s'il ne l'a pas eu. Un message perdu était peut-être un relâchement : tout est relâché avant
        le suivant, aucune note ne reste bloquée."""
        try:
            with self.lock:
                if self.sock is None:
                    self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
                    # file pleine (accord et boutons à la fois) : le temps qu'elle se vide, 50 ms au plus
                    self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("ll", 0, 50000))
                to = os.path.join(self.run, "keys.sock")
                if self.lost:
                    self.sock.sendto(b"m\xb0\x7b\x00", to)
                    self.lost = False
                self.sock.sendto(data, to)
            return True
        except (OSError, AttributeError):                # AttributeError : Windows (essais)
            self.alive, self.lost = False, True
            return False

    def ask(self, body):
        return self.send(b"j" + json.dumps(body).encode())

    def now(self):
        """Ses réglages (clés précédées de pre), lus dans l'état qu'il publie ; vide s'il ne tourne pas."""
        now = time.monotonic()
        if now - self.t >= 0.15 and now - self.set_t >= 0.4:       # juste après un envoi : son état n'est pas encore à jour
            self.t = now
            try:
                with open(os.path.join(self.run, "state.json"), encoding="utf-8") as f:
                    d = json.load(f)
                self.v, self.state = {self.pre + k: v for k, v in d["v"].items()}, d
            except (OSError, ValueError, KeyError, AttributeError, TypeError):
                self.v, self.state = {}, {}
        return self.v

    def set(self, patch):
        self.v, self.set_t = {**self.v, **patch}, time.monotonic()
        if not self.ask({"set": {k[len(self.pre):]: v for k, v in patch.items()}}):
            S["last"] = (time.time(), f"{self.name} : plugin arrêté")

    def release(self):
        """Touches encore tenues : relâchées une à une."""
        for key in list(self.held):
            self.held.discard(key)
            self.send(b"m" + bytes((0x80 | key[1], key[2], 0)))


INSTR = {x.pid: x for x in (Instrument("synth", "syn_", "Synthé", "synth"),        # dans l'ordre où ils prennent un clavier
                            Instrument("bass33", "tb_", "Basse acid", "acid", progs=True),
                            Instrument("beat88", "tr_", "Boîte à rythmes", pads=True),
                            Instrument("sampler", "smp_", "Sampler", "sampler", pads=True))}


def player(key):
    """L'instrument à qui revient ce message du clavier, ou None. Le canal d'un programme dédié va au sien, même arrêté ;
    les autres canaux, au premier qui tourne ; la boîte à rythmes ne prend que le canal 10."""
    typ, ch, num = key
    if typ == "pc":
        return next((x for x in INSTR.values() if (x.pads if ch == 9 else x.progs) and x.on()), None) \
            or next((x for x in INSTR.values() if x.progs and x.on()), None)
    if typ == "note" and ch == 9:
        return next((x for x in INSTR.values() if x.pads and x.on()), None)
    if not (typ in ("note", "pb") or typ == "cc" and num in (1, 64, 120, 123)):
        return None
    if MAP["layer"]:                                     # « Jouer avec » : le clavier est à ce programme, quel que soit son canal
        x = next((x for x in INSTR.values() if x.kind == MAP["layer"]), None)
        return x if x and x.on() else None
    own = next((x for x in INSTR.values() if x.kind and ch == MPK_KINDS[x.kind]["ch"] and S["slots"].get(x.kind)), None)
    if own:
        return own if own.on() else None
    return next((x for x in INSTR.values() if not x.pads and x.on()), None)


def ins_key(key, ev):
    """Message pour un instrument : touche, molettes, pédale, changement de programme, ni dans la disposition du contrôleur,
    ni associé. Une touche transmise enfoncée l'est toujours relâchée. Renvoie l'instrument qui l'a eu, ou None."""
    typ, ch, num = key
    x = next((x for x in INSTR.values() if key in x.held), None) if ev[0] in (0x80, 0x90) else None
    if x:
        if ev[0] == 0x80 or not ev[3]:
            x.held.discard(key)
    else:
        x = player(key)
        pad = typ == "pc" or typ == "note" and ch == 9   # pad sans fonction, même dessiné : à l'instrument
        if x is None or find(key, MIDX) or not pad and (find(key, CTL) or sir_ch(ch)):
            return None
        if ev[0] == 0x90 and ev[3]:
            x.held.add(key)
    if ev[0] == "cc14":
        ev = (0xB0, ch, num, ev[3] >> 7)
    return x if x.send(b"m" + bytes((ev[0] | ch, *ev[2:]))) else None


def eq_now():
    out = eq_read()
    for x in INSTR.values():
        out.update(x.now())
    return out


def eq_read():
    """Réglages de l'égaliseur : relevé de l'émetteur, sauf juste après un envoi (relevé pas encore à jour)."""
    with LOCK:
        fresh = time.monotonic() - EQC["t"] < 0.6 or PENDING
        if fresh and EQC["eq"]:
            return dict(EQC["eq"], **PENDING)
    try:
        e = ap.eq()
        if S["error"].startswith("égaliseur illisible"):     # page web redémarrée (mise à jour) : erreur passée
            S["error"] = ""
    except ap.ApiError as ex:
        S["error"] = f"égaliseur illisible : {ex}"
        e = {}
    with LOCK:
        if e and not (time.monotonic() - EQC["t"] < 0.6):
            EQC["eq"] = e
        return dict(EQC["eq"] or e, **PENDING)


def eq_set(patch):
    with LOCK:
        for x in INSTR.values():
            own = {k: patch.pop(k) for k in list(patch) if k.startswith(x.pre)}
            if own:
                x.set(own)
        if not patch:
            return
        PENDING.update(patch)
        EQC["t"] = time.monotonic()


def eq_flusher():
    """Au plus 20 envois par seconde : un bouton tourné vite envoie la dernière valeur."""
    while not ap.stopping.wait(0.05):
        with LOCK:
            patch = dict(PENDING)
        if not patch:
            continue
        try:
            res = ap.set_eq(**patch)
            with LOCK:
                for k, v in patch.items():
                    if PENDING.get(k) == v:
                        del PENDING[k]
                if isinstance(res, dict):
                    EQC["eq"], EQC["t"] = res, time.monotonic()
                if S["error"].startswith("égaliseur"):
                    S["error"] = ""
        except ap.ApiError as e:
            with LOCK:
                PENDING.clear()
                S["error"] = f"égaliseur : {e}"
            ap.log("Égaliseur non modifié :", e)


def to_value(f, x):
    lo, hi = f["lo"], f["hi"]
    if f.get("log"):
        v = lo * (hi / lo) ** x
        if f.get("unit") != "Hz":
            return round(v, 2)
        if v < 100 and hi <= 100:                        # oscillateur lent (0,05 à 40 Hz) : l'entier serait trop grossier
            return round(v, 3 if v < 1 else 2 if v < 10 else 1)
        return round(v) if v < 1000 else round(v / 10) * 10
    v = lo + x ** (1 / f.get("pow", 1)) * (hi - lo)
    return round(v / f["step"]) * f["step"]


def to_pos(f, v):
    lo, hi = f["lo"], f["hi"]
    v = min(max(v, lo), hi)
    return math.log(v / lo) / math.log(hi / lo) if f.get("log") else ((v - lo) / (hi - lo)) ** f.get("pow", 1)


def dj_patch(x):
    """Position du bouton (0 à 1) -> réglage du filtre : passe-bas à gauche, bypass au milieu, passe-haut à droite."""
    if abs(x - 0.5) <= DJ_DEAD:
        return {"flt_bypass": 1}
    t = (abs(x - 0.5) - DJ_DEAD) / (0.5 - DJ_DEAD)
    lo, hi = DJ_LP if x < 0.5 else DJ_HP
    v = lo * (hi / lo) ** t
    v = round(v) if v < 1000 else round(v / 10) * 10
    return {"flt_bypass": 0, "flt_type": 0 if x < 0.5 else 1, "flt_freq": v}


def dj_pos(e):
    """Réglage du filtre -> position du balayage DJ (0 à 1), l'inverse de dj_patch."""
    if e.get("flt_bypass") or e.get("flt_type") not in (0, 1):
        return 0.5
    fq = float(e.get("flt_freq") or 1000.0)
    lo, hi = DJ_LP if e.get("flt_type") == 0 else DJ_HP
    t = min(1.0, max(0.0, math.log(max(fq, 1.0) / lo) / math.log(hi / lo)))
    d = DJ_DEAD + t * (0.5 - DJ_DEAD)
    return 0.5 - d if e.get("flt_type") == 0 else 0.5 + d


def dj_state(e):
    return int(bool(e.get("flt_bypass"))), int(e.get("flt_type") or 0), round(float(e.get("flt_freq") or 0))


def apply_dj(fn, patch):
    cur = eq_now()
    if all(cur.get(k) == v for k, v in patch.items()):
        return
    eq_set(patch)
    if patch["flt_bypass"]:
        note(fn, "neutre (bypass)")
    else:
        note(fn, f"{FLT_TYPES[patch['flt_type']]} {fmt_value('flt_freq', patch['flt_freq'])}")


def target(fn, e=None):
    """Clé de l'égaliseur réglée par une fonction, et ses bornes (bande choisie, plateau)."""
    f = FUNCS[fn]
    key = f"b{S['sel']}_{f['part']}" if "part" in f else f.get("key")
    if f.get("part") == "freq":
        f = dict(f, lo=float(BAND_F[S["sel"] - 1][0]), hi=float(BAND_F[S["sel"] - 1][1]))
    if key and key.endswith("_q") and (eq_now() if e is None else e).get(key[:3] + "shelf"):   # plateau : Q limité à 2
        f = dict(f, hi=2.0)
    return key, f


VPOS = {}                                 # encodeur relatif : clé -> (position 0 à 1, valeur produite)


def knob_rel(fn, d):
    """Encodeur relatif : d crans (signé ; plus de crans quand il tourne vite)."""
    f = FUNCS[fn]
    if f.get("dj"):
        cur = eq_now()
        vp = VPOS.get("flt_dj")
        pos = vp[0] if vp and vp[1] == dj_state(cur) else dj_pos(cur)
        pos = min(1.0, max(0.0, pos + d / 100))
        patch = dj_patch(pos)
        VPOS["flt_dj"] = (pos, dj_state(dict(cur, **patch)))
        apply_dj(fn, patch)
        return
    key, f = target(fn)
    cur = eq_now().get(key)
    if cur is None:
        return
    vp = VPOS.get(key)
    pos = vp[0] if vp and abs(vp[1] - cur) <= 1e-3 * max(1.0, abs(cur)) else to_pos(f, cur)
    tick = f["step"] / (f["hi"] - f["lo"]) if f.get("step") and not f.get("log") and not f.get("pow") else 1 / 120
    pos = min(1.0, max(0.0, pos + d * tick))
    v = to_value(f, pos)
    VPOS[key] = (pos, v)
    if abs(v - cur) < 1e-9:
        return
    SENT[key] = v
    eq_set({key: v})
    note(fn, fmt_value(fn, v), key=key)


def knob(fn, key_id, x):
    f = FUNCS[fn]
    if f.get("dj"):                                   # balayage DJ : toujours direct (pas de rattrapage)
        apply_dj(fn, dj_patch(x))
        return
    key, f = target(fn)
    cur = eq_now().get(key)
    if PICKUP and cur is not None and not synced(key_id):
        y = to_pos(f, cur)
        moved = key in SENT and abs(SENT[key] - cur) > 1e-6       # changé ailleurs (page, appli)
        if moved or not CAUGHT.get(key_id):
            last = LASTX.get(key_id)
            crossed = last is not None and (last - y) * (x - y) <= 0
            CAUGHT[key_id] = abs(x - y) < 0.03 or crossed
        LASTX[key_id] = x
        if not CAUGHT[key_id]:
            note(fn, f"{fmt_value(fn, cur)} : tourner jusqu'à la valeur actuelle", key=key)
            return
    v = to_value(f, x)
    if cur is not None and abs(v - cur) < 1e-9:
        return
    SENT[key] = v
    eq_set({key: v})
    note(fn, fmt_value(fn, v), key=key)


def synced(key_id):
    """Commande remise à la valeur actuelle par le retour (curseur motorisé, bouton à anneau) : pas de rattrapage."""
    c = find(key_id, CTL)
    return fb_on() and bool((c and c.get("motor")) or (key_id[0] == "cc" and profile().get("echo")))


def press(fn):
    f = FUNCS[fn]
    if "mpk" in f:                                       # échange avec le MPK : pas dans le fil qui lit ses messages
        threading.Thread(target=mpk_press, args=(f["mpk"],), daemon=True).start()
        return
    if "to" in f:
        x = INSTR[f["to"][0]]
        x.set_t = 0.0
        note(fn, "envoyé" if x.ask(f["to"][1]) else "plugin arrêté")
        return
    if f.get("rec"):
        threading.Thread(target=rec_press, args=(fn,), daemon=True).start()
        return
    if "arm" in f:                                       # Rec : un seul plugin armé à la fois
        on = time.monotonic() >= ARM.get(f["arm"], 0)    # délai de choix passé : armé de nouveau, pas « annulé »
        ARM.clear()
        if on:
            ARM[f["arm"]] = time.monotonic() + 8.0
        S["last"] = (time.time(), f"{PRESETS[f['arm']][1]} : Rec, " + ("choisir le préréglage où enregistrer (8 s)" if on else "annulé"))
        return
    if "fxp" in f:
        save = time.monotonic() < ARM.get(f["pre"], 0)
        ARM.clear()
        threading.Thread(target=fx_preset, args=(fn, f["pre"], f["fxp"], save), daemon=True).start()
        return
    if fn in ("echo_tap", "dly_tap"):
        t, key, taps = time.monotonic(), fn.replace("_tap", "_time"), FXP[fn]
        if taps and t - taps[-1] > 2.5:
            taps.clear()
        taps.append(t)
        if len(taps) >= 2:
            iv = (taps[-1] - taps[0]) / (len(taps) - 1) * 1000
            v = min(2000, max(10, round(iv)))
            eq_set({key: v})
            note(fn, f"{fmt_value(key, v)} ({round(60000 / v)} BPM)")
        else:
            note(fn, "encore une fois…")
        return
    if "sel" in f:
        S["sel"] = f["sel"]
        note(fn, f"bande {f['sel']} ({BANDS[f['sel'] - 1]}) sur les boutons « bande choisie »")
        return
    if fn == "geq_flat":
        eq_set({f"geq_{n}": 0 for n in range(1, len(GEQ) + 1)})
        note(fn, "10 bandes à 0 dB")
        return
    if fn in ("flt_type", "flt2_type"):
        t = (int(eq_now().get(fn) or 0) + 1) % 3
        eq_set({fn: t})
        note(fn, FLT_TYPES[t])
        return
    if fn in ("sir_wave", "sir_lfo"):
        names = SIR_WAVES if fn == "sir_wave" else SIR_LFOS
        t = (int(eq_now().get(fn) or 0) + 1) % len(names)
        eq_set({fn: t})
        note(fn, names[t])
        return
    if fn == "sir_latch":
        SIREN_Q.put((time.monotonic(), {"toggle": 1}))
        return
    if "chip" in f or fn == "chip_hold":                 # maintenu ou non : le Pi le sait, et fait comme les touches de la console
        SIREN_Q.put((time.monotonic(), {"chip": f.get("chip", 0), "mode": "pad" if "chip" in f else "toggle"}))
        return
    if fn == "flat":
        eq_set({f"b{n}_{k}": 0 for n in range(1, 5) for k in ("gain", "kill", "byp")})
        note(fn, "bandes à 0 dB")
        return
    key = f["key"] if "key" in f else f"b{S['sel']}_{f['part']}"
    v = 0 if eq_now().get(key) else 1
    eq_set({key: v})
    note(fn, "oui" if v else "non", key=key)


def button(m, fn, pressed):
    """Pad ou bouton : appui (pressed True) ou relâchement. En mode « suit la commande », une fonction marche / arrêt
    est en marche tant que la commande est enfoncée (ou que l'interrupteur du contrôleur est sur marche)."""
    f = FUNCS[fn]
    if fn == "sir_play":                                 # sirène : sonne tant que le pad est tenu
        if not pressed and SIREN["keys"]:                # le clavier la tient encore
            return
        # Changement de programme : aucun message au relâchement ; la sirène sonnerait sans fin, donc un coup bref
        siren_hold(pressed, mkey(m), TAP_S if m["type"] == "pc" else 0)
        return
    if f["kind"] == "toggle" and m.get("btn") == "follow" and m["type"] != "pc":   # sans relâchement : bascule
        key = f["key"] if "key" in f else f"b{S['sel']}_{f['part']}"
        v = 1 if pressed else 0
        if bool(eq_now().get(key)) != bool(v):
            eq_set({key: v})
            note(fn, "oui" if v else "non", key=key)
        return
    if pressed:
        press(fn)


def note(fn, text, key=None):
    lab = FUNCS[fn]["label"]
    if key and key[:1] == "b" and key[1:2].isdigit() and FUNCS[fn]["group"] == "Bande choisie":
        lab = f"Bande {key[1]} · {BANDS[int(key[1]) - 1]} : {lab.split(' de la bande')[0].lower()}"
    elif FUNCS[fn]["group"].startswith("Bande "):
        lab = f"{FUNCS[fn]['group']} : {lab.lower()}"
    S["last"] = (time.time(), f"{lab} : {text}")


# ------------------------------------------------------------------ sirène dub (autre plugin)
SIREN = {"held": False, "gate": False, "key": None, "end": 0.0, "chip": False,
         "keys": [], "pitch": None}                      # touches tenues du programme Sirène, hauteur à envoyer
# key : commande qui la tient ; end : fin d'un coup bref ; chip : son 8 bits maintenu
TAP_S = 0.5                                              # s : coup de sirène d'une commande sans relâchement
SIREN_Q = queue.SimpleQueue()                            # (instant, demande), envoyées dans l'ordre par siren_keeper


def chip_name(n):
    """« 3 (Laser) » : nom publié par le plugin Sirène dub, s'il est connu."""
    name = str((PLUG.get("siren") or {}).get(f"s{n}") or "").rpartition("|")[0]
    return f"{n} ({name})" if name else str(n)


def siren(body):
    was = SIREN["chip"]
    try:
        r = ap.api("POST", "/api/siren", body)
        if "chip" in body:                               # réponse : les réglages du son, repris tout de suite (voyants)
            with LOCK:
                EQC["eq"].update({k: v for k, v in r.items() if k in EQC["eq"]})
            SIREN["chip"] = bool(ap.api("GET", "/api/siren").get("chip"))
            n = chip_name(r.get("chp_sel") or body["chip"])
            S["last"] = (time.time(), f"Son 8 bits {n} maintenu" if SIREN["chip"] else f"Son 8 bits {n} arrêté" if was
                         else f"Son 8 bits {n}")
            return
        SIREN["gate"] = bool(r.get("gate"))
        if "toggle" in body:
            S["last"] = (time.time(), "Sirène " + ("maintenue" if SIREN["gate"] else "arrêtée"))
    except ap.ApiError as e:
        S["last"] = (time.time(), f"Sirène refusée : {e} (plugin « Sirène dub » installé et activé ?)")


def siren_hold(on, key=None, tap=0):
    """Pad tenu : déclenchement renouvelé chaque seconde (siren_keeper) ; le Pi la relâche seul 2,5 s après le dernier
    renouvellement si ce plugin s'arrête. tap : relâchée d'elle-même après ce temps (s), compté du dernier appui."""
    SIREN["end"] = time.monotonic() + tap if on and tap else 0.0
    if on == SIREN["held"]:
        return
    SIREN["held"], SIREN["key"] = on, key
    SIREN_Q.put((time.monotonic(), {"gate": 1, "mode": "hold"} if on else {"gate": 0}))


KEYB = ("clavier", 0, 0)                                 # SIREN["key"] : la sirène est tenue par le clavier


def sir_ch(ch):
    """Canal du clavier du programme Sirène, si le MPK mini l'a ; « Jouer avec » : tous, sauf celui des pads."""
    if MAP["layer"]:
        return MAP["layer"] == "siren" and ch != PRESET_PAD_CH
    return ch == MPK_KINDS["siren"]["ch"] and bool(S["slots"].get("siren"))


def sir_key(key, ev):
    """Clavier du programme Sirène : la sirène sonne à la hauteur de la touche tant qu'elle est tenue (la dernière touche
    l'emporte). Renvoie True si le message a été joué."""
    typ, ch, num = key
    keys, on = SIREN["keys"], ev[0] == 0x90 and ev[3] > 0
    if typ != "note" or not on and num not in keys or on and (S["learn"] or not sir_ch(ch) or find(key, MIDX)):
        return False
    if not on and not sir_ch(ch):
        return False
    last = keys[-1:]
    if num in keys:
        keys.remove(num)
    if on:
        keys.append(num)
    if keys and keys[-1:] != last:
        f = FUNCS["sir_pitch"]
        SIREN["pitch"] = round(min(f["hi"], max(f["lo"], 440.0 * 2 ** ((keys[-1] - 69) / 12))), 1)
        SIREN_Q.put((time.monotonic(), {"pitch": 1}))        # avant le déclenchement
    if keys:
        siren_hold(True, KEYB)
    elif SIREN["key"] == KEYB:
        siren_hold(False)
    return True


def sir_pitch():
    """Hauteur de la dernière touche, envoyée une fois même si plusieurs demandes attendaient."""
    v, SIREN["pitch"] = SIREN["pitch"], None
    if v is None:
        return
    try:
        ap.set_eq(sir_pitch=v)
        with LOCK:
            PENDING.pop("sir_pitch", None)
            EQC["eq"]["sir_pitch"], EQC["t"] = v, time.monotonic()
        note("sir_pitch", fmt_value("sir_pitch", v))
    except ap.ApiError as e:
        S["last"] = (time.time(), f"Sirène refusée : {e} (plugin « Sirène dub » installé et activé ?)")


def siren_keeper():
    """Seul fil qui commande la sirène : un relâchement part toujours après l'appui et son dernier renouvellement
    (un fil par demande pouvait les inverser, et la sirène restait en marche)."""
    n, tick = 0, time.monotonic() + 1
    while not ap.stopping.is_set():
        try:
            end = SIREN["end"]
            t, body = SIREN_Q.get(timeout=max(0.0, (min(tick, end) if end else tick) - time.monotonic()))
            if "pitch" in body:
                sir_pitch()
            elif "gate" in body and not body["gate"] or time.monotonic() - t < 2:   # appui en retard (page web lente) : oublié
                siren(body)
        except queue.Empty:
            pass
        if SIREN["end"] and time.monotonic() >= SIREN["end"]:
            siren_hold(False)
        if time.monotonic() < tick:
            continue
        tick = time.monotonic() + 1
        n += 1
        if SIREN["held"]:
            siren({"gate": 1, "mode": "hold"})
        elif n % 2 == 0 and any(m["fn"] == "sir_latch" or m["fn"].startswith("chip_") for m in list(MIDX.values())):   # voyants du maintien
            try:
                r = ap.api("GET", "/api/siren")
                SIREN["gate"], SIREN["chip"] = bool(r.get("gate")), bool(r.get("chip"))
            except ap.ApiError:
                pass


# ------------------------------------------------------------------ préréglages (égaliseurs, filtre, écho)
FXP = {"echo_tap": deque(maxlen=6), "dly_tap": deque(maxlen=6)}   # tap tempo de l'écho et du délai
ARM = {}                                                 # préfixe armé par « Rec » -> fin du délai de choix


def fx_preset(fn, pfx, n, save):
    pid, name = PRESETS[pfx][:2]
    try:
        ap.plugin_command(pid, f"save{n}" if save else f"preset{n}")
        PLUG.setdefault(pid, {})["preset"] = n           # voyant du pad allumé sans attendre le relevé suivant
        S["last"] = (time.time(), f"{name} : préréglage {n} " + ("enregistré" if save else "rappelé"))
        ap.log(f"{name} : préréglage {n} {'enregistré' if save else 'rappelé'}")
    except ap.ApiError as e:
        S["last"] = (time.time(), f"{name} : préréglage {n} refusé : {e} (plugin installé, en marche"
                     + (", version 1.1.0 ou plus récente ?)" if pfx not in ("fx", "dly") else " ?)"))


# ------------------------------------------------------------------ enregistreur (autre plugin)
def rec_refresh(force=False):
    if not force and time.monotonic() - REC["t"] < 2:
        return
    REC["t"] = time.monotonic()
    try:
        lst = ap.plugins()
        r = next((p for p in lst if p["id"] == REC_ID), None)
        REC.update(installed=r is not None, active=bool(r and r["active"]), error="",
                   data=((r or {}).get("status") or {}).get("data") or {} if time.monotonic() > REC["until"] else REC["data"])
        for p in lst:
            PLUG[p["id"]] = (((p.get("status") or {}).get("data") or {}) if p.get("active") else {})
    except ap.ApiError as e:
        REC["error"] = str(e)


def rec_press(fn):
    rec_refresh(force=True)
    if not REC["installed"]:
        note(fn, "plugin Enregistreur non installé")
        return
    if not REC["active"]:
        note(fn, "plugin Enregistreur arrêté (le mettre en marche dans la page web)")
        return
    d = REC["data"]
    if fn == "rec_toggle":
        act = "stop" if d.get("recording") or d.get("forced") else "start"
        d["recording"] = d["forced"] = act == "start"
        text = "démarrage" if act == "start" else "arrêt" + (" (reprise automatique après un silence)" if d.get("auto") else "")
    elif fn == "rec_auto":
        act = "auto_off" if d.get("auto") else "auto_on"
        d["auto"] = act == "auto_on"
        text = "automatique en marche" if d["auto"] else "automatique suspendu"
    else:
        act, text = "split", "nouveau fichier"
    try:
        ap.plugin_command(REC_ID, act)
        REC["until"] = time.monotonic() + 2.0           # l'enregistreur publie son état au plus 1 s plus tard
        note(fn, text)
        ap.log(f"Enregistreur : {act}")
    except ap.ApiError as e:
        note(fn, f"refusé : {e}")


# ------------------------------------------------------------------ MIDI
LIVE = {"n": int(time.time() * 1000), "ev": deque(maxlen=200), "v": {}}       # pour le dessin de la page, aussitôt
LIVE_CV = threading.Condition()


def live(key, val):
    """Commande reçue : montrée tout de suite par les pages qui attendent (/api/live)."""
    with LIVE_CV:
        LIVE["n"] += 1
        LIVE["ev"].append((LIVE["n"], kstr(key), val))
        if key[0] in ("cc", "pb") and (key in LIVE["v"] or len(LIVE["v"]) < 256):
            LIVE["v"][key] = val
        LIVE_CV.notify_all()


def live_since(n, wait=10.0):
    """{"n": repère, "ev": [[commande, valeur 0 à 127]…]} depuis le repère n ; attend le prochain message. Repère inconnu : la
    position des boutons."""
    with LIVE_CV:
        if n > LIVE["n"] or n < LIVE["n"] - LIVE["ev"].maxlen:
            return {"n": LIVE["n"], "ev": [[kstr(k), v] for k, v in LIVE["v"].items()]}
        if n == LIVE["n"]:
            LIVE_CV.wait(wait)
        return {"n": LIVE["n"], "ev": [[k, v] for i, k, v in LIVE["ev"] if i > n]}


def list_devices():
    """Périphériques MIDI bruts : [(chemin, numéro de carte, nom)]."""
    names = {}
    try:
        with open("/proc/asound/cards", encoding="utf-8", errors="replace") as f:
            for line in f:
                mt = re.match(r"\s*(\d+)\s+\[[^\]]*\]:\s*(.*)$", line)
                if mt:
                    names[int(mt.group(1))] = mt.group(2).split(" - ", 1)[-1].strip()
    except OSError:
        pass
    out = []
    for p in sorted(glob.glob("/dev/snd/midiC*D*")):
        mt = re.search(r"midiC(\d+)D(\d+)$", p)
        if mt:
            c = int(mt.group(1))
            out.append((p, c, names.get(c, f"carte {c}") + (f" (port {mt.group(2)})" if mt.group(2) != "0" else "")))
    return out


def pick(devs):
    if not devs:
        return None
    if DEVICE.lower() != "auto":
        return next((d for d in devs if DEVICE.lower() in d[2].lower()), None)
    return next((d for d in devs if PR.known(d[2])), devs[0])      # un contrôleur connu en priorité


class Parser:
    """Flux MIDI -> messages (statut courant, SysEx, messages temps réel intercalés)."""
    LEN = {0x80: 2, 0x90: 2, 0xA0: 2, 0xB0: 2, 0xC0: 1, 0xD0: 1, 0xE0: 2}

    def __init__(self):
        self.status, self.data, self.sysex = None, [], None

    SYSEX_MAX = 4096                      # octets : au-delà, message sans fin (appareil défaillant), abandonné

    def feed(self, buf):
        out = []
        for b in buf:
            if b >= 0xF8:
                continue
            if self.sysex is not None:
                if b == 0xF7:
                    out.append(("sysex", self.sysex))
                    self.sysex = None
                    continue
                if b < 0x80 and len(self.sysex) < self.SYSEX_MAX:
                    self.sysex.append(b)
                    continue
                self.sysex = None
            if b == 0xF0:
                self.sysex, self.status = [], None
                continue
            if b >= 0x80:
                self.status, self.data = (b if b < 0xF0 else None), []
                continue
            if self.status is None:
                continue
            self.data.append(b)
            if len(self.data) == self.LEN[self.status & 0xF0]:
                out.append((self.status & 0xF0, self.status & 0x0F, *self.data))
                self.data = []
        return out


HI14 = set()                              # (canal, CC 0-31) vus avec leur octet de poids faible (CC + 32)
MSB14 = {}


def own_cc(ch, cc):
    """Ce CC est-il une commande à part entière (profil actif ou association) ? Celui d'un bouton S du nanoKONTROL2
    (32 à 39) n'est pas l'octet de poids faible du curseur (0 à 7) bougé en même temps."""
    return bool(find(("cc", ch, cc), CTL) or find(("cc", ch, cc), MIDX))


def pair14(evs):
    """CC 14 bits : un CC 0-31 suivi aussitôt (même lecture) du CC + 32 sur le même canal -> ("cc14", canal, CC,
    valeur 0-16383). Ensuite, un octet de poids faible seul garde le dernier octet de poids fort. Un CC + 32 qui est une
    commande de la surface n'est jamais réuni à un autre."""
    out, i = [], 0
    while i < len(evs):
        e = evs[i]
        if e[0] == 0xB0:
            ch, cc, v = e[1], e[2], e[3]
            nx = evs[i + 1] if i + 1 < len(evs) else None
            if cc < 32 and nx and nx[0] == 0xB0 and nx[1] == ch and nx[2] == cc + 32 and not own_cc(ch, cc + 32):
                HI14.add((ch, cc))
                MSB14[(ch, cc)] = v
                out.append(("cc14", ch, cc, v << 7 | nx[3]))
                i += 2
                continue
            if 32 <= cc < 64 and (ch, cc - 32) in HI14 and not own_cc(ch, cc):
                out.append(("cc14", ch, cc - 32, MSB14.get((ch, cc - 32), 0) << 7 | v))
                i += 1
                continue
            if cc < 32 and (ch, cc) in HI14:
                MSB14[(ch, cc)] = v
        out.append(e)
        i += 1
    return out


class Midi:
    def __init__(self):
        # fd : descripteur ALSA, ou liaison d'un contrôleur à distance (distance.Link) ; next : liaison qui vient d'arriver
        self.fd, self.dev, self.wlock, self.sysq = None, None, threading.Lock(), deque(maxlen=8)
        self.next, self.turn = None, 0               # turn : numéro du branchement en cours
        self.sysev = threading.Event()
        self.xlock = threading.RLock()        # un échange SysEx à la fois

    def send(self, data):
        with self.wlock:
            if self.fd is None:
                raise OSError("contrôleur non branché")
            if not isinstance(self.fd, int):
                return self.fd.send(data)
            data, t0 = bytes(data), time.monotonic()
            while data:
                try:
                    data = data[os.write(self.fd, data):]
                except BlockingIOError:
                    if time.monotonic() - t0 > 2:
                        raise OSError("envoi MIDI bloqué")
                    time.sleep(0.005)

    def sysex(self, msg, match, timeout=1.5):
        """Envoie un SysEx et attend la réponse qui commence par `match` (liste d'octets après F0)."""
        with self.xlock:
            self.sysq.clear()
            self.sysev.clear()
            self.send([0xF0, *msg, 0xF7])
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                self.sysev.wait(0.1)
                self.sysev.clear()
                for s in list(self.sysq):
                    if s[:len(match)] == match:
                        return s
            return None

    def attach(self, link):
        """Contrôleur à distance : il prend la place du contrôleur en cours, sur le Pi ou ailleurs."""
        with self.wlock:
            old, self.next = self.next, link
        if old:
            old.free()

    def run(self):
        last_scan = 0.0
        while not ap.stopping.is_set():
            if self.fd is None:
                if self.next is None and time.monotonic() - last_scan < 2:
                    time.sleep(0.2)
                    continue
                last_scan = time.monotonic()
                devs = list_devices()
                S["devices"] = [d[2] for d in devs]
                with self.wlock:
                    fd, self.next = self.next, None
                if fd:
                    d = ("à distance", -1, fd.name)
                else:
                    d = pick(devs)
                    if not d:
                        S["device"], S["model"] = None, ""
                        continue
                    try:
                        fd = os.open(d[0], os.O_RDWR | os.O_NONBLOCK)
                    except OSError as e:
                        S["error"] = f"{d[2]} : " + ("utilisé par un autre programme" if e.errno == errno.EBUSY else e.strerror)
                        continue
                with self.wlock:
                    self.fd = fd
                    self.turn += 1
                self.dev, S["device"], S["error"], S["tpl"] = d, d[2], "", None
                S["far"] = None if isinstance(fd, int) else fd.where
                S["detected"] = PR.detect(d[2])
                ap.log(f"Contrôleur MIDI : {d[2]} ({d[0]}), profil d'après son nom : {PR.PROFILES[S['detected']]['name']}")
                parser = Parser()                         # profil choisi après l'identification (identify)
                threading.Thread(target=self.identify, args=(self.turn,), daemon=True).start()
            try:
                if self.next is not None:
                    raise OSError(errno.ENODEV, "remplacé par un contrôleur à distance")
                r, _, _ = select.select([self.fd], [], [], 0.5)
                if not r:
                    continue
                buf = os.read(self.fd, 512) if isinstance(self.fd, int) else self.fd.recv(512)
                if not buf:
                    raise OSError(errno.ENODEV, "débranché")
            except OSError as e:
                if e.errno in (errno.EAGAIN, errno.EINTR):
                    continue
                ap.log(f"Contrôleur MIDI perdu ({self.dev[2]} : {e.strerror or e})")
                with self.wlock:
                    try:
                        os.close(self.fd) if isinstance(self.fd, int) else self.fd.free("remplacé par un autre contrôleur" if self.next else "")
                    except OSError:
                        pass
                    self.fd = None
                last_scan = 0.0
                S["device"], S["model"], S["programs"], S["slots"], S["prog"], S["far"] = None, "", {}, {}, 0, None
                SIREN["keys"].clear()
                siren_hold(False)                         # débranché pendant l'appui : relâchement jamais reçu
                for x in INSTR.values():
                    x.held.clear()
                    if x.on():
                        x.send(b"m\xb0\x7b\x00")
                continue
            for ev in pair14(parser.feed(buf)):
                if ev[0] == "sysex":
                    if ev[1][:6] == [0x00, 0x20, 0x29, 0x02, 0x11, 0x77] and len(ev[1]) > 6:   # template du Launch Control XL
                        S["tpl"] = ev[1][6]
                        FB_SENT.clear()
                    self.sysq.append(ev[1])
                    self.sysev.set()
                else:
                    try:
                        handle(ev)
                    except Exception as e:            # un message mal venu ne doit pas arrêter la lecture
                        ap.log("Message MIDI non traité :", ev, e)

    def identify(self, turn):
        """Demande d'identité (SysEx universel), puis choix du profil : le nom ALSA ne suffit pas toujours
        (« MPK mini », sans le modèle). Sans réponse au bout de 1,5 s, le profil d'après le nom est gardé."""
        time.sleep(0.3)
        if self.turn != turn or self.fd is None:              # débranché entre-temps : la suite est à un autre contrôleur
            return
        try:
            r = self.sysex([0x7E, 0x7F, 0x06, 0x01], [0x7E])
        except OSError:
            r = None
        if self.turn != turn:
            return
        if r and len(r) >= 8 and r[2:4] == [0x06, 0x02]:
            maker, fam = r[4], r[5:7]
            S["model"] = MPK if maker == 0x47 and fam == [0x7C, 0x00] else \
                "Akai " + " ".join(f"{b:02X}" for b in fam) if maker == 0x47 else ""
            if S["model"]:
                ap.log(f"Modèle reconnu : {S['model']}")
            if is_mpk():
                S["detected"] = "mpk2"
        if self.fd is not None:
            activate(choose_profile(), from_device=True)
        if is_mpk():
            try:                                              # quels programmes contient-il, et lequel est choisi ?
                for p in range(1, 5):
                    self.read_prog(p)
                self.read_active()
            except OSError as e:
                ap.log(f"Programmes du MPK mini non lus : {e}")

    # -------- programmes du MPK mini
    def read_prog(self, p):
        r = self.sysex([*MPK_HEAD, 0x63, 0x00, 0x01, p], [*MPK_HEAD, 0x63, 0x00, MPK_LEN, p])
        if not r or len(r) != 6 + MPK_LEN:
            raise OSError(f"programme {p} : pas de réponse du MPK mini")
        d = r[6:]
        S["programs"][p] = mpk_decode(d)
        mpk_changed()
        return d

    def read_active(self, timeout=1.5):
        """Programme choisi sur le MPK mini (1 à 4), 0 s'il ne répond pas."""
        r = self.sysex([*MPK_HEAD, 0x64, 0x00, 0x00], [*MPK_HEAD, 0x64, 0x00, 0x01], timeout)
        p = r[6] if r and len(r) == 7 and 1 <= r[6] <= 4 else 0
        if p:
            mpk_changed(p)
        return p

    def select(self, p):
        """Choisit un programme du MPK mini, comme PROGRAM et sa touche."""
        with self.xlock:
            self.send([0xF0, *MPK_HEAD, 0x62, 0x00, 0x01, p, 0xF7])
            if self.read_active() != p:
                raise OSError(f"programme {p} : le MPK mini ne l'a pas choisi")

    def write_prog(self, p, d):
        d = list(d)
        d[0] = p
        self.send([0xF0, *MPK_HEAD, 0x61, 0x00, MPK_LEN, *d, 0xF7])
        time.sleep(0.3)
        back = self.read_prog(p)
        if back != d:
            raise OSError(f"programme {p} : relu différent de ce qui a été écrit")
        return back


MIDI = Midi()


# ------------------------------------------------------------------ programmes dédiés du MPK mini (Synthé, Sirène, Bass33 + Beat88, Sampler)
MPK_GUESS = ("Ce modèle de MPK mini n'a pas été essayé : sa disposition est supposée, celle du préréglage AudioPiTx. Ses programmes "
             "ne sont ni lus ni écrits.")


def is_mpk():
    return S["model"] == MPK


def mpk_changed(prog=None):
    """Programme lu, écrit ou choisi : emplacements des programmes dédiés, programme principal, index des commandes. Au
    changement de programme, les touches encore tenues sur l'ancien sont relâchées : le MPK relâche sur le nouveau canal."""
    with LOCK:
        kinds = {p: mpk_kind(g) for p, g in S["programs"].items()}
        now = S["prog"] if prog is None else prog
        slots = {}
        for p in sorted(kinds, key=lambda p: (p != now, p)):       # en double : celui qui est choisi, sinon le premier
            if kinds[p]:
                slots.setdefault(kinds[p], p)
        if now and now in kinds and not kinds[now]:
            S["main"] = now
        elif kinds.get(S["main"]):
            S["main"] = 0
        moved = now != S["prog"]
        if not moved and slots == S["slots"]:
            return
        S["slots"], S["prog"] = slots, now
        rebuild()
        if moved and kinds.get(now) and MAP["layer"]:        # programme dédié choisi sur le MPK : il l'emporte
            MAP["layer"] = None
            try:
                save_map()
            except OSError as e:
                ap.log("Associations non enregistrées :", e)
    if moved:
        let_go()


def mpk_main():
    """Programme principal : le dernier choisi qui n'est pas dédié ; sinon celui que suivent les associations, ou le premier."""
    if S["main"]:
        return S["main"]
    free = [p for p in range(1, 5) if p not in S["slots"].values()]
    mt = re.search(r"programme (\d) du MPK", str(entry("mpk2")["layout"].get("source") or ""))
    return int(mt[1]) if mt and int(mt[1]) in free else free[0]


def mpk_free(kind):
    """Emplacement où écrire un programme dédié, 0 s'il n'y en a plus : ni le programme choisi, ni le principal, ni un autre
    programme dédié, et jamais le 4 (à écrire à la main, si on y tient)."""
    keep = {S["prog"], mpk_main(), *(p for k, p in S["slots"].items() if k != kind)}
    return next((p for p in (MPK_KINDS[kind]["slot"], 2, 3, 1) if p not in keep), 0)


def mpk_save(p, d):
    """Garde l'original d'un programme avant la première écriture."""
    bk = read_backup()
    if str(p) not in bk:
        bk[str(p)] = d
        write_backup(bk)


def mpk_write(kind, p):
    with MIDI.xlock:
        d = MIDI.read_prog(p)
        mpk_save(p, d)
        MIDI.write_prog(p, mpk_program(kind, d))
    ap.log(f"Programme {MPK_KINDS[kind]['name']} écrit dans le programme {p} (original sauvegardé)")


def mpk_call(kind, write=False):
    """Choisit sur le MPK mini un programme dédié (MPK_KINDS) ou le principal (« main »). write : l'écrit s'il n'y est pas."""
    if not is_mpk():
        raise ValueError("fonction réservée à l'Akai MPK mini de 2010 (pas reconnu)")
    with MIDI.xlock:
        if len(S["programs"]) < 4:
            for p in range(1, 5):
                MIDI.read_prog(p)
        if not S["prog"]:
            MIDI.read_active()
        p = mpk_main() if kind == "main" else S["slots"].get(kind, 0)
        if not p:
            if not write:
                raise ValueError(f"programme {MPK_KINDS[kind]['name']} pas encore écrit dans le MPK mini (à faire depuis la console)")
            p = mpk_free(kind)
            if not p:
                raise ValueError(f"pas d'emplacement libre pour le programme {MPK_KINDS[kind]['name']} : choisir d'abord son programme "
                                 "principal sur le MPK mini (PROGRAM + PROG 1 à 4), ou remettre un original (page du plugin)")
            mpk_write(kind, p)
        MIDI.select(p)
    set_layer(None)                                          # demandé sur le MPK : il l'emporte, même s'il y était déjà
    S["last"] = (time.time(), f"MPK mini : programme {p} ({MPK_KINDS[kind]['name'] if kind in MPK_KINDS else 'principal'})")
    return p


def mpk_press(kind, write=False):
    """Depuis un pad ou la console : le refus est montré, pas levé. Pendant « Jouer avec », un pad en change, sans toucher au MPK."""
    if MAP["layer"] and not write:
        return set_layer(kind if kind in MPK_KINDS else None)
    if is_mpk() and MPK_KINDS.get(kind, {}).get("play") and not S["slots"].get(kind):
        return set_layer(None if MAP["layer"] == kind else kind)            # rien n'est écrit ; un second appui l'arrête
    try:
        mpk_call(kind, write)
    except (ValueError, OSError) as e:
        S["last"] = (time.time(), f"MPK mini : {e}")
        ap.log(f"MPK mini : {e}")


def mpk_poll():
    """Programme changé à la main (PROGRAM + touche) : relevé de temps en temps, jamais pendant qu'on joue."""
    if not is_mpk() or S["busy"] or time.monotonic() - S["evt"] < 1 \
            or not MIDI.xlock.acquire(blocking=False):
        return
    try:
        MIDI.read_active(0.5)
    except OSError:
        pass
    finally:
        MIDI.xlock.release()


def mpk_data():
    """Pour les cartes de la console : programme choisi, principal, et emplacement des dédiés (négatif : pas encore écrit,
    emplacement où il le serait ; 0 : plus de place) ; mpk_play : celui que joue « Jouer avec », ou rien."""
    if not is_mpk() or len(S["programs"]) < 4 or not S["prog"]:
        return {}
    return {"mpk_prog": S["prog"], "mpk_main": mpk_main(), "mpk_play": MAP["layer"] or "", **{f"mpk_{k}": S["slots"].get(k) or -mpk_free(k) for k in MPK_KINDS}}


CC_STATE = {}
CTLST = {}                                # état d'une commande : dernière valeur, répétitions, codage relatif vu
LEARNW = {}                               # commande apprise -> fin de la fenêtre où ses messages servent à la reconnaître
USER_T = {}                               # commande -> dernier instant où la main l'a bougée


def auto_mode(m, key, val):
    """Mode « auto » : absolu, sauf si la commande répète une valeur typique d'un encodeur relatif (1, 127…), ce qu'un
    bouton absolu ne fait jamais. Renvoie le mode à appliquer, ou None : message retenu le temps de décider."""
    st = CTLST.setdefault(key, {"last": None, "rep": 0})
    learning = LEARNW.get(key, 0) > time.monotonic()
    if val in REL_TRIG and (st["last"] is None or st["last"] == val):
        st["rep"] = st["rep"] + 1 if st["last"] == val else 0
        st["last"] = val
        if st["rep"] >= 2:
            m["mode"] = "rel"
            S["monitor"].appendleft((time.time(), f"{ctl_text(m)} : encodeur relatif reconnu", FUNCS[m["fn"]]["label"]))
            ap.log(f"Encodeur relatif reconnu : {ctl_text(m)}")
            with LOCK:
                save_map()
            return "rel"
        return None
    st["last"], st["rep"] = val, 0
    return None if learning else "abs"


def rel_delta(mode, v, key):
    if mode == "rel2c":
        return v if v < 64 else v - 128
    if mode == "rel64":
        return v - 64
    if mode == "relsm":
        return -(v & 0x3F) if v & 0x40 else v & 0x3F
    st = CTLST.setdefault(key, {"last": None, "rep": 0})     # « rel » : codage deviné d'après les valeurs vues
    if 1 <= v <= 15:
        st["small"] = True
        return v
    if v >= 113:
        return v - 128
    if 49 <= v <= 63:
        st["low"] = True
        return v - 64
    if 65 <= v <= 79:
        return 64 - v if st.get("small") and not st.get("low") else v - 64
    return 0


def seen_add(key, val):
    s = SEEN.get(key)
    mid = 0 < val < 127 and key[0] == "cc"
    if s is None:
        SEEN[key] = {"mid": mid}
        if len(SEEN) > 64:
            # clavier de plus de 64 touches : chaque appui en chasse une autre ; liste à jour en mémoire seulement, sinon
            # la carte SD était réécrite à chaque note
            SEEN.pop(next(iter(SEEN)))
            return
        with LOCK:
            try:
                save_map()
            except OSError:
                pass
    elif mid and not s["mid"]:
        s["mid"] = True


def handle(ev):
    typ, ch = ev[0], ev[1]
    v14 = None
    if typ == "cc14":
        key, v14 = ("cc", ch, ev[2]), ev[3]
        val, desc = v14 >> 7, f"CC {ev[2]} = {v14} (14 bits)"
    elif typ == 0xB0:
        key, val, desc = ("cc", ch, ev[2]), ev[3], f"CC {ev[2]} = {ev[3]}"
    elif typ == 0x90 and ev[3] > 0:
        key, val, desc = ("note", ch, ev[2]), 127, f"note {ev[2]} appuyée (vélocité {ev[3]})"
    elif typ in (0x80, 0x90):
        key, val, desc = ("note", ch, ev[2]), 0, f"note {ev[2]} relâchée"
    elif typ == 0xE0:
        key, v14 = ("pb", ch, 0), ev[2] | ev[3] << 7
        val, desc = v14 >> 7, f"pitch bend = {v14 - 8192}"
    elif typ == 0xC0:
        key, val, desc = ("pc", ch, ev[2]), 127, f"changement de programme {ev[2] + 1}"
    else:
        return
    pid = S["active"]
    if key in PR.IGNORED.get(pid, ()):
        return
    if pid == "lcxl" and S["tpl"] != ch and key[0] != "pc":        # template en cours = canal de ses messages
        S["tpl"] = ch
        FB_SENT.clear()
    S["evt"] = time.monotonic()
    live(key, val if key[0] != "note" else ev[3] if typ == 0x90 else 0)
    release = key[0] == "note" and val == 0
    if sir_key(key, ev):
        S["monitor"].appendleft((time.time(), f"canal {ch + 1} · {desc}", "joué par la sirène"))
        return
    if not S["learn"] or any(key in x.held for x in INSTR.values()):         # sans passer par seen_add : pas une commande à associer
        x = ins_key(key, ev)
        if x:
            S["monitor"].appendleft((time.time(), f"canal {ch + 1} · {desc}", f"joué par : {x.name}"))
            return
    if not release:
        seen_add(key, val)
    with LOCK:
        learn = S["learn"]
        if learn and not release:
            knobf = FUNCS[learn]["kind"] == "knob"
            if key in OVER:
                S["monitor"].appendleft((time.time(), f"canal {ch + 1} · {desc}", "ignoré : commande prise par « Jouer avec »"))
                return
            if (key[0] in ("cc", "pb")) if knobf else (key[0] in ("note", "pc", "cc")):
                if not knobf and key[0] == "cc" and val < 64:      # relâchement d'un bouton en CC
                    return
                ctl = find(key, CTL)
                m = {"fn": learn, "type": key[0], "ch": ctl["ch"] if ctl else ch, "num": key[2]}
                if knobf and key[0] == "cc":
                    m["mode"] = (ctl or {}).get("mode") or "auto"
                    if m["mode"] == "auto":
                        LEARNW[key] = time.monotonic() + 1.0          # le temps de reconnaître un encodeur relatif
                        CTLST.pop(key, None)
                e = entry()
                e["mapping"] = [x for x in e["mapping"] if x["fn"] != learn and mkey(x) != mkey(m)]
                e["mapping"].append(m)
                S["learn"] = None
                save_map()
                S["monitor"].appendleft((time.time(), f"canal {ch + 1} · {desc}", f"associé : {FUNCS[learn]['label']}"))
                g = FUNCS[learn]["group"]
                S["last"] = (time.time(), (f"{g} · " if g.startswith("Bande") else "") +
                             f"{FUNCS[learn]['label']} : associé à {ctl_text(m)}")
                CC_STATE[key] = val
                if knobf and key[0] == "cc":
                    auto_mode(m, key, val)
                return
            S["monitor"].appendleft((time.time(), f"canal {ch + 1} · {desc}",
                                     "ignoré : " + ("un bouton rotatif ou un curseur est attendu" if knobf
                                                    else "un pad ou un bouton est attendu")))
            return
        m = find(key, MIDX)
    fn = m["fn"] if m else None
    extra = "" if fn else ("envoyé par les pads (mode PROG CHANGE) : ne change pas le programme du MPK"
                           if key[0] == "pc" and pid == "mpk2" else "")
    S["monitor"].appendleft((time.time(), f"canal {ch + 1} · {desc}", FUNCS[fn]["label"] if fn else extra))
    t = time.time()
    S["flash"][kstr(key)] = t
    S["flash"][kstr((key[0], -1, key[2]))] = t
    if not fn:
        return
    f = FUNCS[fn]
    USER_T[key] = time.monotonic()
    if f["kind"] == "knob":
        if key[0] in ("note", "pc"):
            return
        if key[0] == "pb":
            c = find(key, CTL)
            if c and c.get("motor") and fb_on():               # le moteur garde le curseur où la main le laisse
                msg = [0xE0 | ch, v14 & 0x7F, v14 >> 7]
                try:
                    MIDI.send(msg)
                    FB_SENT[("pb", ch)] = tuple(msg)
                except OSError:
                    pass
            knob(fn, key, v14 / 16383)
            return
        mode = m.get("mode") or "abs"
        if mode == "auto":
            mode = auto_mode(m, key, val)
            if mode is None:
                return
        if mode.startswith("rel"):
            d = rel_delta(mode, val, key)
            if d:
                knob_rel(fn, d)
        else:
            knob(fn, key, v14 / 16383 if v14 is not None else val / 127)
        return
    if key[0] == "pb":
        return
    if key[0] == "note" and "hit" in f.get("to", ("", ""))[1]:       # son de la boîte à rythmes : avec la force de la frappe
        if val:
            INSTR[f["to"][0]].ask({**f["to"][1], "vel": round(ev[3] / 127, 3)})
        return
    if "pad" in f:                                       # pad du sampler : relâché aussi (sons tenus)
        x, k = INSTR["sampler"], ("note", 9, f["pad"])
        (x.held.add if val else x.held.discard)(k)
        x.send(b"m" + bytes((0x99 if val else 0x89, f["pad"], ev[3] if val else 0)))
        return
    prev = CC_STATE.get(key, 0)
    CC_STATE[key] = val
    if key[0] == "cc":
        if val >= 64 > prev:
            pressed = True
        elif val < 64 <= prev:
            pressed = False
        else:
            return
    else:
        pressed = key[0] == "pc" or val > 0
    if pressed:
        FLASH_FN[fn] = time.monotonic() + 0.25
    fid = FB_KEY.get(key) or FB_KEY.get((key[0], -1, key[2]))
    if fid:
        FB_SENT.pop(fid, None)            # le contrôleur a peut-être changé son voyant lui-même : le renvoyer
    button(m, fn, pressed)


# ------------------------------------------------------------------ retour vers le contrôleur
FB_SENT = {}                              # voyant, anneau, moteur ou ligne d'écran -> dernier message envoyé
FB_KEY = {}                               # commande -> identifiant de son voyant
FLASH_FN = {}                             # fonction sans état -> allumée jusqu'à (appui visible)
APC_COLORS = {"red": 72, "green": 87, "blue": 41, "yellow": 74, "cyan": 78, "orange": 61, "purple": 67,
              "white": 3, "pink": 95, "amber": 96}


def fb_on():
    e = entry()
    return bool(profile().get("feedback", False) if e.get("feedback") is None else e["feedback"])


def fb_able(pid=None):
    p = PR.PROFILES[pid or S["active"]]
    return bool(p.get("echo") or p.get("lcd") or any(c.get("led") or c.get("ring") or c.get("motor")
                                                     for s in S["sections"] for c in s["controls"]))


def fn_pos(fn, e):
    if FUNCS[fn].get("dj"):
        return dj_pos(e)
    key, f = target(fn, e)
    v = e.get(key)
    return None if v is None else to_pos(f, v)


def fn_state(fn, e):
    """Fonction à appui -> allumée (True), éteinte (False), ou None si elle n'a pas d'état."""
    f = FUNCS[fn]
    if f["kind"] == "toggle":
        return bool(e.get(f["key"] if "key" in f else f"b{S['sel']}_{f['part']}"))
    if "sel" in f:
        return S["sel"] == f["sel"]
    if "mpk" in f:
        return bool(S["prog"]) and S["prog"] == (S["main"] if f["mpk"] == "main" else S["slots"].get(f["mpk"]))
    if fn == "sir_play":
        return SIREN["held"]
    if fn == "sir_latch":
        return bool(e.get("sir_gate")) if "sir_gate" in e else SIREN["gate"]
    if fn == "chip_hold" or "chip" in f:                 # touche d'un son : allumée tant qu'il est maintenu, sinon le temps de l'appui
        held = bool(e.get("chp_gate")) if "chp_gate" in e else SIREN["chip"]
        return held if fn == "chip_hold" else (held and e.get("chp_sel") == f["chip"]) or None
    if fn == "rec_toggle":
        return bool(REC["active"] and REC["data"].get("recording"))
    if fn == "rec_auto":
        return bool(REC["active"] and REC["data"].get("auto"))
    if "to" in f:
        st, want = INSTR[f["to"][0]].state, f["to"][1]
        return bool(st.get("run")) if "run" in want else st.get("preset") == want["preset"] if "preset" in want \
            else st.get("pat") == want["pattern"] if "pattern" in want else st.get("prog") == want["prog"] if "prog" in want \
            else bool(st.get("rec")) if "rec" in want else None
    if "arm" in f:
        return time.monotonic() < ARM.get(f["arm"], 0)
    if "fxp" in f:
        return (PLUG.get(PRESETS[f["pre"]][0]) or {}).get("preset") == f["fxp"]
    return None


def fn_color(fn):
    """Couleur d'un pad de l'APC mini mk2 selon la famille de la fonction."""
    if fn.endswith(("_kill", "_mute")) or fn == "rec_toggle":
        return APC_COLORS["red"]
    if fn.endswith("bypass") or fn.endswith("_byp"):
        return APC_COLORS["amber"]
    if fn.startswith("sel_"):
        return APC_COLORS["cyan"]
    if "_preset" in fn:
        return APC_COLORS["blue"]
    if fn.endswith("_rec"):
        return APC_COLORS["pink"]
    if fn in ("rec_auto", "rec_split"):
        return APC_COLORS["yellow"]
    if fn in ("flat", "geq_flat"):
        return APC_COLORS["white"]
    if fn in ("sir_play", "sir_latch"):
        return APC_COLORS["red"]
    if fn.startswith("chip_"):
        return APC_COLORS["pink"]
    return APC_COLORS["purple"] if fn.startswith(("flt_", "flt2_", "echo_", "dly_", "sir_", "syn_", "tb_", "tr_")) else APC_COLORS["green"]


def centred(fn):
    f = FUNCS[fn]
    return bool(f.get("dj") or (f.get("lo", 0) < 0 < f.get("hi", 0)))


def fb_messages(e):
    """[(identifiant, message)] : ce que le contrôleur doit montrer, d'après les réglages en cours."""
    p = profile()
    now = time.monotonic()
    ctls = [c for s in S["sections"] for c in s["controls"]]
    ctls += [{"type": m["type"], "ch": m["ch"], "num": m["num"], "kind": "fader" if m["type"] == "pb" else "knob"}
             for m in entry()["mapping"] if find(mkey(m), CTL) is None]          # commandes apprises hors dessin
    out, done = [], set()
    for c in ctls:
        key = (c["type"], c["ch"], c["num"])
        if key in done:
            continue
        done.add(key)
        ch = c["ch"] if c["ch"] >= 0 else (S["tpl"] if S["tpl"] is not None else 8)
        real = (c["type"], ch, c["num"])
        m = find(real, MIDX) if c["ch"] >= 0 else MIDX.get(key) or MIDX.get(real)
        fn = m["fn"] if m else None
        led = c.get("led")
        if fn and FUNCS[fn]["kind"] == "knob":
            x = fn_pos(fn, e)
            if x is None:
                continue
            if c["type"] == "pb":
                if USER_T.get(real, 0) > now - 0.4:
                    continue
                v = round(x * 16383)
                out.append((("pb", ch), [0xE0 | ch, v & 0x7F, v >> 7]))
            elif c.get("ring") is not None:
                v = (1 if centred(fn) else 2) << 4 | (1 + round(x * 10))
                out.append((("ring", c["ring"]), [0xB0, c["ring"], v]))
            elif led and led["t"] == "lcxl":
                out.append(lcxl_led(led["i"], 29))
            elif p.get("echo") and c["type"] == "cc" and not (m.get("mode") or "").startswith("rel"):
                if USER_T.get(real, 0) > now - 0.4:
                    continue
                out.append((("echo", c["type"], ch, c["num"]), [0xB0 | ch, c["num"], round(x * 127)]))
            continue
        st = None
        if fn:
            st = fn_state(fn, e)
            if st is None:
                st = FLASH_FN.get(fn, 0) > now
        if led:
            msg = led_msg(led, c, ch, fn, st)
        elif fn and p.get("echo") and c["type"] in ("note", "cc"):
            msg = (("echo", c["type"], ch, c["num"]), [(0x90 if c["type"] == "note" else 0xB0) | ch, c["num"], 127 if st else 0])
        else:
            continue
        FB_KEY[key] = msg[0]
        out.append(msg)
    return out


def lcxl_led(i, val):
    tpl = S["tpl"] if S["tpl"] is not None else 8
    return ("lcxl", tpl, i), [0xF0, 0x00, 0x20, 0x29, 0x02, 0x11, 0x78, tpl, i, val, 0xF7]


def led_msg(led, c, ch, fn, st):
    t = led["t"]
    if t == "lcxl":
        return lcxl_led(led["i"], (62 if led["i"] >= 40 else 60) if st else 29 if fn else 12)
    if t == "apc2":                       # canal 7 : pleine luminosité ; canal 1 : 10 % (veilleuse)
        vel = fn_color(fn) if fn else 0
        return ("led", c["num"]), [0x90 | (6 if st else 0), c["num"], vel]
    vel = led["on"] if st else (led["off"] if fn else led.get("free", led["off"]))
    chn = led.get("onch" if st else "offch", led.get("ch", ch))
    return ("led", t, c["num"]), [(0x90 if t == "note" else 0xB0) | chn, c["num"], vel]


def lcd_messages(e):
    """Écran des surfaces Mackie Control : nom et valeur de la fonction de chaque voie (curseur, ou V-Pot tourné)."""
    if not profile().get("lcd"):
        return []
    dev = 0x15 if "ext" in PR.norm(S["device"] or "") else 0x14
    now = time.monotonic()
    top = bot = ""
    for i in range(8):
        fk, vk = ("pb", i, 0), ("cc", 0, 16 + i)
        fm, vm = MIDX.get(fk), MIDX.get(vk)
        recent = USER_T.get(vk, 0) > now - 2.5 and USER_T.get(vk, 0) >= USER_T.get(fk, 0)
        m = vm if vm and (recent or not fm) else fm
        name = ascii6(ABBR.get(m["fn"]) or SHORT[m["fn"]]) if m else ""
        val = ascii6(short_value(m["fn"], e)) if m else ""
        top += name.ljust(6) + " "
        bot += val.ljust(6) + " "
    return [(("lcd", off), [0xF0, 0x00, 0x00, 0x66, dev, 0x12, off, *line.encode("ascii"), 0xF7])
            for off, line in ((0, top), (56, bot))]


def feedback_loop():
    """10 fois par seconde : envoie au contrôleur ce qui a changé (voyants, anneaux, moteurs, écran)."""
    last_err = 0.0
    while not ap.stopping.wait(0.1):
        if MIDI.fd is None or not fb_on():
            continue
        try:
            e = eq_now()
            if not e:
                continue
            with LOCK:
                msgs = fb_messages(e) + lcd_messages(e)
            for ident, msg in msgs:
                if FB_SENT.get(ident) != tuple(msg):
                    MIDI.send(msg)
                    FB_SENT[ident] = tuple(msg)
        except OSError:
            pass
        except Exception as ex:                       # un défaut du retour ne doit pas arrêter le plugin
            if time.monotonic() - last_err > 60:
                last_err = time.monotonic()
                ap.log("Retour vers le contrôleur :", repr(ex))


# ------------------------------------------------------------------ page de configuration
def accept(t):
    return "knob" if t == "pb" else "button" if t in ("note", "pc") else "both"


def fn_text(fn, e):
    """Valeur d'une fonction pour la page (texte vide si elle n'en a pas)."""
    if FUNCS[fn].get("dj"):
        return "neutre" if e.get("flt_bypass") else \
            f"{FLT_TYPES[int(e.get('flt_type') or 0)]} {fmt_value('flt_freq', e.get('flt_freq') or 0)}"
    k, _ = target(fn, e)
    v = e.get(k) if k else None
    return fmt_value(fn, v) if v is not None else ""


def surface(e, now):
    """Dessin du contrôleur : sections du profil, puis les commandes reçues ou apprises qu'il ne connaît pas."""
    flash = {k: now - t for k, t in list(S["flash"].items()) if now - t < 1.5}

    def item(key, label, kind):
        m = find(key, MIDX) if key[1] >= 0 else MIDX.get(key)
        fn = m["fn"] if m else None
        return {"key": kstr(key), "label": label, "kind": kind, "accept": accept(key[0]), "fn": fn,
                "short": SHORT[fn] if fn else "", "value": fn_text(fn, e) if fn else "",
                "mode": (m.get("mode") if m.get("mode") not in (None, "abs", "auto") else "") if m else "",
                "hot": kstr(key) in flash}

    out = [{"title": s["title"], "cols": s["cols"],
            "items": [item((c["type"], c["ch"], c["num"]), c["label"], c["kind"]) for c in s["controls"]]}
           for s in S["sections"]]
    other = []
    keys = list(SEEN) + [mkey(m) for m in entry()["mapping"]]
    done = set()
    for k in keys:
        if k in done or find(k, CTL) is not None or (k[1] >= 0 and (k[0], -1, k[2]) in MIDX):
            continue
        done.add(k)
        sk = SEEN.get(k, {"mid": True})
        kind = "fader" if k[0] == "pb" else "pad" if k[0] in ("note", "pc") else "knob" if sk["mid"] else "button"
        lab = {"cc": f"CC {k[2]}", "note": f"Note {k[2]}", "pb": "Pitch bend", "pc": f"Prog. {k[2] + 1}"}[k[0]]
        other.append(item(k, f"{lab} · c.{k[1] + 1}" if k[1] >= 0 else lab, kind))
    if other:
        other.sort(key=lambda x: (x["accept"] == "button", x["key"]))
        out.append({"title": "Autres commandes reçues" if S["sections"] else "Commandes reçues", "cols": 8, "items": other})
    return out


def board(e):
    """Reproduction du MPK mini dans la page : ce que commande chaque élément, avec le programme choisi. None : autre contrôleur."""
    if not is_mpk() and S["active"] != "mpk3" or S["active"] in PR.KEYBOARDS and S["active"] not in ("mpk2", "mpk3"):
        return None
    ph, g = phys(), S["programs"].get(S["prog"]) if is_mpk() else None
    if not ph or len(ph["knobs"]) < 8 or len(ph["pads"]) < 16:
        return None
    kch = g["key_ch"] if g else 0

    def item(key, label, kind):
        m = find(key, MIDX)
        fn = m["fn"] if m else None
        return {"key": kstr(key), "label": label, "kind": kind, "accept": accept(key[0]), "fn": fn, "fixed": key in OVER,
                "short": SHORT[fn] if fn else "", "value": fn_text(fn, e) if fn else "", "v": LIVE["v"].get(key)}
    ins = next((x.name for x in INSTR.values() if x is player(("note", kch, 0))), "") if not sir_ch(kch) else "Sirène"
    return {"model": "mk1" if is_mpk() else "mk3", "prog": S["prog"], "ch": kch, "pad_ch": ph["pads"][0][1], "low": 48 + (12 * g["octave"] + (g["transpose"] if g["transpose"] != "?" else 0) if g else 0),
            "pad_cc": [x["cc"] for x in g["pads"]] if g else [],
            "plays": ins, "knobs": [item(k, f"K{i + 1}", "knob") for i, k in enumerate(ph["knobs"][:8])],
            "pads": [item(k, f"Pad {i + 1}", "pad") for i, k in enumerate(ph["pads"][:16])],
            "bend": item(("pb", kch, 0), "Manette ◀ ▶", "fader") if not is_mpk() else None,       # le premier modèle n'a pas de manette
            "mod": item(("cc", kch, 1), "Manette ▲ ▼", "knob") if not is_mpk() else None,
            "sustain": item(("cc", kch, 64), "Pédale", "button")}


def state_json():
    rec_refresh()
    e = eq_now()
    with LOCK:
        mp = {m["fn"]: m for m in entry()["mapping"]}
        rows = []
        for fid, f in FUNCS.items():
            if "mpk" in f and not is_mpk():
                continue
            m = mp.get(fid)
            mk = None
            if m and f["kind"] == "knob" and m["type"] == "cc":
                mk = "knob"
            elif m and f["kind"] == "toggle" and m["type"] in ("cc", "note"):
                mk = "button"
            rows.append({"id": fid, "group": f["group"], "label": f["label"], "short": SHORT[fid], "kind": f["kind"],
                         "ctl": ctl_text(m) if m else None, "key": kstr(mkey(m)) if m else None,
                         "value": fn_text(fid, e),
                         "modekind": mk, "mode": (m.get("mode") or "abs") if mk == "knob" else (m.get("btn") or "toggle") if mk else None})
        now = time.time()
        recent = [x for x in list(S["monitor"]) if now - x[0] < 60 and "relâchée" not in x[1]]
        hint = ""
        pid, p = S["active"], profile()
        guess = pid == "mpk2" and S["device"] is not None and not is_mpk()        # un autre MPK mini, pris d'après son nom
        if len(recent) >= 3 and not any(x[2] for x in recent) and pid != "generic":
            chans = sorted({x[1].split(" · ")[0] for x in recent})
            hint = f"Le contrôleur envoie sur le {', '.join(chans)}, mais rien n'y est associé"
            if pid == "mpk2" and is_mpk():
                hint += (" : il est sans doute sur un autre programme que la disposition retenue. Choisir « Utiliser ce "
                         "programme » ou « Écrire le préréglage AudioPiTx » ci-dessous, ou associer les commandes une à une.")
            else:
                hint += (f" : est-il dans sa configuration d'usine (profil {p['name']}) ? Sinon, choisir le profil "
                         "« Autre contrôleur (générique) », ou associer les commandes une à une (« Apprendre »).")
        return {
            "hint": hint,
            "device": S["device"], "devices": S["devices"], "model": S["model"], "error": S["error"],
            "setting": DEVICE, "pickup": PICKUP, "learn": S["learn"], "sel": S["sel"], "bands": BANDS,
            "last": [round(now - S["last"][0]), S["last"][1]] if S["last"] else None,
            "monitor": [[round(now - t, 1), a, b] for t, a, b in list(S["monitor"])[:25]],
            "surface": surface(e, now), "board": board(e), "layer": MAP["layer"],
            "layers": [[k, v["name"]] for k, v in MPK_KINDS.items()],
            "far": {"port": FAR_PORT, "on": FAR_ON, "error": FAR["error"], "name": FAR["name"], "from": S["far"]},
            "profile": MAP["profile"], "active": pid, "detected": S["detected"],
            "profiles": [[k, v["name"], bool(v.get("checked"))] for k, v in PR.PROFILES.items()],
            "pname": p["name"], "pnote": MPK_GUESS if guess else p.get("note", ""), "checked": bool(p.get("checked")) and not guess, "guess": guess,
            "feedback": fb_on(), "fbable": fb_able(), "modes": MODES, "btnmodes": BTN_MODES,
            "rows": rows, "layout": entry("mpk2")["layout"] if pid == "mpk2" else None,
            "funcs": {k: v["label"] for k, v in FUNCS.items()},
            "programs": {p: {**g, "own": mpk_kind(g)} for p, g in S["programs"].items()}, "busy": S["busy"], "prog": S["prog"],
            "backup": sorted(int(k) for k in read_backup()),
            "rec": {"installed": REC["installed"], "active": REC["active"], "error": REC["error"],
                    "recording": bool(REC["data"].get("recording")), "auto": bool(REC["data"].get("auto")),
                    "hold": bool(REC["data"].get("hold")), "file": REC["data"].get("file")},
            "eq_bypass": bool(e.get("bypass")),
        }


def read_backup():
    try:
        with open(BACKUP_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write_backup(bk):
    tmp = BACKUP_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(bk, f)
    os.replace(tmp, BACKUP_FILE)


def mpk_follow(layout):
    """Disposition du MPK mini changée : associations par défaut sur cette disposition."""
    e = entry("mpk2")
    e["layout"] = layout
    e["mapping"] = default_mapping("mpk2", e)
    save_map()


def do_action(body):
    act = body.get("action")
    p = body.get("prog")
    if act == "layer":
        if body.get("kind") not in (*MPK_KINDS, None):
            raise ValueError("programme inconnu")
        set_layer(body.get("kind"))
        return {"ok": True}
    if act == "call":
        if body.get("kind") not in (*MPK_KINDS, "main"):
            raise ValueError("programme inconnu")
        return {"ok": True, "prog": mpk_call(body["kind"], True)}
    if act in ("read", "adapt", "write", "restore"):
        if not isinstance(p, int) or not 1 <= p <= 4:
            raise ValueError("programme 1 à 4")
        if not is_mpk():
            raise ValueError("fonction réservée à l'Akai MPK mini de 2010 (pas reconnu)")
        if S["active"] != "mpk2" and (act == "adapt" or act == "write" and body.get("kind") is None):   # suivis par ses associations
            raise ValueError("choisir d'abord le profil Akai MPK mini")
    if act == "profile":
        pid = body.get("id")
        if pid not in (*PR.PROFILES, "auto"):
            raise ValueError("profil inconnu")
        with LOCK:
            MAP["profile"] = pid
        activate(choose_profile())
        S["last"] = (time.time(), f"Profil : {profile()['name']}" + (" (reconnu seul)" if pid == "auto" else ""))
        return {"ok": True}
    with LOCK:
        if act == "learn":
            fn = body.get("fn")
            S["learn"] = fn if fn in FUNCS else None
            return {"ok": True}
        if act == "assign":                                     # depuis le dessin du contrôleur
            key = parse_key(body.get("key"))
            fn = body.get("fn") or None
            if not key or (fn and fn not in FUNCS):
                raise ValueError("commande ou fonction inconnue")
            if key in OVER:
                raise ValueError("commande prise par « Jouer avec » : choisir d'abord « Mes associations »")
            if fn and (FUNCS[fn]["kind"] == "knob") != (key[0] in ("cc", "pb")) and key[0] != "cc":
                raise ValueError("cette commande ne peut pas régler cette fonction")
            e = entry()
            e["mapping"] = [m for m in e["mapping"] if mkey(m) != key and m["fn"] != fn]
            if fn:
                m = {"fn": fn, "type": key[0], "ch": key[1], "num": key[2]}
                c = find(key, CTL)
                if FUNCS[fn]["kind"] == "knob" and key[0] == "cc":
                    m["mode"] = (c or {}).get("mode") or ("abs" if c else "auto")
                e["mapping"].append(m)
            CTLST.pop(key, None)
            save_map()
            return {"ok": True}
        if act == "mode":
            m = next((m for m in entry()["mapping"] if m["fn"] == body.get("fn")), None)
            mode = body.get("mode")
            if not m:
                raise ValueError("fonction non associée")
            if mode in MODES and FUNCS[m["fn"]]["kind"] == "knob" and m["type"] == "cc":
                m["mode"] = mode
            elif mode in BTN_MODES and FUNCS[m["fn"]]["kind"] == "toggle":
                m["btn"] = mode
            else:
                raise ValueError("mode inconnu")
            CTLST.pop(mkey(m), None)
            save_map()
            return {"ok": True}
        if act == "feedback":
            entry()["feedback"] = bool(body.get("on"))
            save_map()
            return {"ok": True}
        if act == "clear":
            e = entry()
            e["mapping"] = [m for m in e["mapping"] if m["fn"] != body.get("fn")]
            save_map()
            return {"ok": True}
        if act == "forget":                                     # oublier les commandes reçues
            SEEN.clear()
            save_map()
            return {"ok": True}
        if act == "default":
            e = entry()
            if S["active"] == "mpk2":
                e["layout"] = default_layout()
            e["mapping"] = default_mapping(S["active"], e)
            e["feedback"] = None
            save_map()
            return {"ok": True}
    if act == "read":
        return {"ok": True, "program": mpk_decode(MIDI.read_prog(p))}
    if act == "adapt":
        d = MIDI.read_prog(p)
        if mpk_kind(mpk_decode(d)):
            raise ValueError("programme dédié : ses fonctions sont déjà en place")
        with LOCK:
            mpk_follow(mpk_layout(d))
        S["last"] = (time.time(), f"Correspondances adaptées au programme {p} du MPK mini")
        return {"ok": True}
    if act == "write":
        kind = body.get("kind")
        if kind is not None:                                     # programme dédié : les associations ne changent pas
            if kind not in MPK_KINDS:
                raise ValueError("programme inconnu")
            mpk_write(kind, p)
            MIDI.select(p)
            S["last"] = (time.time(), f"Programme {MPK_KINDS[kind]['name']} écrit dans le programme {p} du MPK mini")
            return {"ok": True}
        d = MIDI.read_prog(p)
        mpk_save(p, d)
        new = MIDI.write_prog(p, mpk_preset(d))
        with LOCK:
            lay = mpk_layout(new)
            lay["source"] = f"préréglage AudioPiTx (programme {p} du MPK mini)"
            mpk_follow(lay)
        S["last"] = (time.time(), f"Préréglage AudioPiTx écrit dans le programme {p} du MPK mini")
        ap.log(f"Préréglage AudioPiTx écrit dans le programme {p} (original sauvegardé)")
        return {"ok": True}
    if act == "restore":
        bk = read_backup()
        if str(p) not in bk:
            raise ValueError(f"pas de sauvegarde du programme {p}")
        back = MIDI.write_prog(p, bk.pop(str(p)))
        write_backup(bk)                                         # remis et relu : la prochaine écriture gardera celui-ci
        with LOCK:
            if entry("mpk2")["layout"].get("source", "").endswith(f"(programme {p} du MPK mini)"):   # suivait le préréglage
                mpk_follow(mpk_layout(back))
        S["last"] = (time.time(), f"Programme {p} du MPK mini remis comme avant")
        ap.log(f"Programme {p} du MPK mini restauré")
        return {"ok": True}
    raise ValueError("action inconnue")


class Page(BaseHTTPRequestHandler):
    timeout = 30                            # connexion muette : fermée, sans garder un fil occupé

    def log_message(self, *a):
        pass

    def handle(self):
        try:
            super().handle()
        except OSError:                     # visiteur parti avant la réponse ; en HTTPS : certificat refusé, ou pas de TLS
            pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if code >= 400:                     # corps de la requête peut-être pas lu : la connexion ne peut plus servir
            self.send_header("Connection", "close")
            self.close_connection = True
        for k, v in ap.SEC_HEADERS:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not ap.web_guard(self):          # même mot de passe et mêmes noms d'hôte que la page web
            return
        path = self.path.split("?", 1)[0]
        if path == "/":
            try:
                with open(PAGE, "rb") as f:
                    pg = ap.web_lang(self, f.read()) if hasattr(ap, "web_lang") else f.read()      # SDK d'avant 1.7
                return self.send(200, pg, "text/html")
            except OSError:
                return self.send(500, b"page absente", "text/plain")
        if path == "/api/state":
            return self.send(200, state_json())
        if path == "/api/live":
            mt = re.search(r"[?&]n=(\d{1,15})\b", self.path)
            return self.send(200, live_since(int(mt[1]) if mt else 0))
        self.send(404, {"error": "introuvable"})

    def do_POST(self):
        if not ap.web_guard(self):
            return
        if self.path.split("?", 1)[0] != "/api/cmd":
            return self.send(404, {"error": "introuvable"})
        if self.headers.get("X-Midi") != "1":                 # requêtes venues d'un autre site
            return self.send(403, {"error": "en-tête X-Midi manquant"})
        try:
            n = int(self.headers.get("Content-Length", 0) or 0)
            body = json.loads(self.rfile.read(min(max(n, 0), 4096)) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("JSON invalide")
            if body.get("action") in ("read", "adapt", "write", "restore", "call"):
                if S["busy"]:
                    return self.send(409, {"error": "une opération sur le MPK mini est en cours"})
                S["busy"] = body["action"]
                try:
                    return self.send(200, do_action(body))
                finally:
                    S["busy"] = ""
            return self.send(200, do_action(body))
        except RecursionError:                                # JSON imbriqué à l'excès
            return self.send(400, {"error": "JSON invalide"})
        except (TypeError, KeyError):                         # champ d'un type inattendu (liste au lieu d'un nom…)
            return self.send(400, {"error": "requête invalide"})
        except (ValueError, OSError) as e:
            return self.send(400, {"error": str(e)})


FAR = {"error": "", "name": ""}                 # name : nom du Pi sur le réseau ; Firefox refuse le MIDI à une adresse IP


class FarPage(Page):
    """La même page en HTTPS : un navigateur ne donne le MIDI qu'à une page sûre. Et la liaison WebSocket du contrôleur.
    L'accès est vérifié à l'ouverture de la liaison : ouverte, elle dure jusqu'à sa coupure, même si le mot de passe change."""
    timeout = 15                            # négociation TLS et requête : un visiteur muet est renvoyé, sans gêner les autres
    protocol_version = "HTTP/1.1"           # connexion gardée : pas une négociation TLS à chaque relevé
    disable_nagle_algorithm = True          # une note part aussitôt

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/ws":
            return self.link(query)
        if path == "/" and query != "r" and self.headers.get("Sec-Fetch-Site") == "cross-site":
            # venu de la page en HTTP : le navigateur n'envoie pas la session d'AudioPiTx ; la page se redemande elle-même
            return self.send(200, b'<!DOCTYPE html><title>MIDI</title><script>location.replace("/?r")</script>', "text/html")
        super().do_GET()

    def link(self, query):
        import distance
        if not ap.web_guard(self):
            return
        h = self.headers
        if h.get("Upgrade", "").lower() != "websocket" or h.get("Sec-WebSocket-Version") != "13" or not h.get("Sec-WebSocket-Key") \
                or h.get("Origin") != "https://" + h.get("Host", ""):          # requête venue d'un autre site
            return self.send(403, {"error": "liaison refusée"})
        q = urllib.parse.parse_qs(query[:600])
        name, where = ("".join(c for c in q.get(k, [""])[0] if c.isprintable()).strip()[:60] for k in ("name", "by"))
        self.close_connection = True
        self.send_response(101)
        for k, v in (("Upgrade", "websocket"), ("Connection", "Upgrade"), ("Sec-WebSocket-Accept", distance.accept_key(h["Sec-WebSocket-Key"]))):
            self.send_header(k, v)
        self.end_headers()
        ln = distance.Link(self.connection, name or "Contrôleur MIDI", where or "un autre appareil")
        ap.log(f"Contrôleur à distance : {ln.name} ({ln.where}, {self.client_address[0]})")
        MIDI.attach(ln)
        ln.run()
        ap.log(f"Contrôleur à distance parti : {ln.name}" + (f" ({ln.why})" if ln.why else ""))


def far_name(find):
    """Le nom est cherché hors du fil de la page : la réponse peut tarder. Au démarrage, le réseau n'est pas toujours prêt."""
    while True:
        FAR["name"] = find()
        if ap.stopping.wait(600 if FAR["name"] else 30):
            return


def serve_far():
    try:
        import distance                              # ssl : en mémoire seulement si on s'en sert
        srv = distance.secure(ap.web_server(FAR_PORT, FarPage, 16), ap.STATE_DIR)
    except (OSError, AttributeError) as e:           # AttributeError : SDK d'avant 1.4.2
        FAR["error"] = f"Port {FAR_PORT} impossible : {e}"
        return ap.log(f"Contrôleur à distance : port {FAR_PORT} impossible : {e}")
    ap.log(f"Contrôleur à distance : page HTTPS sur le port {FAR_PORT}")
    threading.Thread(target=far_name, args=(distance.lan_name,), daemon=True).start()
    srv.serve_forever()


def serve():
    try:
        if hasattr(ap, "web_server"):
            srv = ap.web_server(WEB_PORT, Page)
        else:                               # SDK d'avant 1.4.2
            srv = ThreadingHTTPServer(("0.0.0.0", WEB_PORT), Page)
    except OSError as e:
        ap.log(f"Page de configuration impossible sur le port {WEB_PORT} : {e}")
        return
    srv.daemon_threads = True
    srv.serve_forever()


def main():
    load_map()
    ap.log(f"Contrôleur : {DEVICE}, boutons rotatifs en mode {'rattrapage' if PICKUP else 'direct'}, profil "
           f"{profile()['name']} ({len(entry()['mapping'])} commandes associées), page sur le port {WEB_PORT}")
    gc.collect()
    gc.freeze()                              # objets du démarrage : plus relus à chaque ramassage (une touche attendrait)
    threading.Thread(target=MIDI.run, daemon=True).start()
    threading.Thread(target=eq_flusher, daemon=True).start()
    threading.Thread(target=siren_keeper, daemon=True).start()
    threading.Thread(target=feedback_loop, daemon=True).start()
    threading.Thread(target=serve, daemon=True).start()
    if FAR_ON:
        threading.Thread(target=serve_far, daemon=True).start()
    beat = shown = 0
    while not ap.stopping.wait(0.2):
        act, beat = ap.command(), (beat + 1) % 10        # appui dans la console : pris en 0,2 s, état publié aussitôt
        if act in ("mpk_main", *(f"mpk_{k}" for k in MPK_KINDS)):
            mpk_press(act[4:], write=True)
        elif beat:
            if (S["prog"], MAP["layer"]) == shown:
                continue
        else:
            mpk_poll()
        rec_refresh()
        if S["error"].startswith("égaliseur illisible"):          # réessaie : l'erreur s'efface d'elle-même
            eq_now()
        with LOCK:
            n = len(entry()["mapping"])
        items = {"Contrôleur": S["device"] or "aucun", "Profil": profile()["name"],
                 "Commandes associées": n}
        if S["model"]:
            items["Modèle"] = S["model"]
        if S["far"]:
            items["Branché sur"] = S["far"]
        if MAP["layer"]:
            items["Jouer avec"] = MPK_KINDS[MAP["layer"]]["name"]
        if S["last"]:
            items["Dernière commande"] = f"{S['last'][1]} (il y a {round(time.time() - S['last'][0])} s)"
        items["Enregistreur"] = ("non installé" if not REC["installed"] else "arrêté" if not REC["active"] else
                                 ("enregistre" if REC["data"].get("recording") else "à l'arrêt") +
                                 (" · automatique en marche" if REC["data"].get("auto") else " · automatique suspendu"))
        if S["error"]:
            text, ok = S["error"], False
        elif S["device"]:
            text, ok = f"{S['model'] or S['device']} prêt" + (" : apprentissage en cours" if S["learn"] else ""), True
        else:
            text, ok = "Aucun contrôleur MIDI : brancher un contrôleur USB (MPK mini, APC mini, nanoKONTROL2…)", None
        shown = S["prog"], MAP["layer"]
        ap.status(text, ok, data={"connected": bool(S["device"]), **dict.fromkeys(INSTR, True), **mpk_data()}, **items)


if __name__ == "__main__":
    main()
