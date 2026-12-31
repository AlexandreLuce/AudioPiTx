"""Profils des surfaces de contrôle du marché : disposition dessinée par la page, messages MIDI de la configuration
d'usine, fonctions associées par défaut et retour d'état (voyants, anneaux, curseurs motorisés, écran).

Une commande est un dictionnaire : label (texte du dessin), type (cc, note, pb, pc), ch (canal 0-15, -1 : tous),
num (numéro de CC ou de note ; 0 pour le pitch bend), kind (knob, encoder, fader, pad, button) et, au besoin :
  fn     fonction associée par défaut (identifiant de main.FUNCS)
  mode   lecture d'un CC rotatif : abs, rel2c (1 / 127), rel64 (65 / 63), relsm (1 / 65, Mackie), rel (devine)
  led    voyant : {"t": "note" | "cc", "on", "off", "free", "ch", "onch", "offch"}, {"t": "apc2"} (pad couleur de
         l'APC mini mk2), {"t": "lcxl", "i": index} (SysEx du Launch Control XL)
  ring   anneau de LED d'un V-Pot Mackie : numéro du CC
  motor  curseur motorisé (pitch bend renvoyé aussitôt pour qu'il reste où la main l'a laissé)
Les commandes sans « led » ni « ring » reçoivent, si le profil a "echo": True et le retour en marche, leur propre
message (note ou CC à la valeur du réglage), ce que comprennent la plupart des contrôleurs à voyants.
"""
import re

# Associations par défaut, reprises d'un profil à l'autre pour que les habitudes se gardent
KNOB8 = ["b1_gain", "b2_gain", "b3_gain", "b4_gain", "in_gain", "gain", "sel_freq", "sel_q"]
PAD16 = ["b1_kill", "b2_kill", "b3_kill", "b4_kill", "bypass", "rec_split", "rec_toggle", "rec_auto",
         "sel_b1", "sel_b2", "sel_b3", "sel_b4", "flat", None, None, None]
FX8 = ["flt_dj", "flt_res", "echo_level", "echo_time", "echo_fb", "rev_level", "rev_size", "rev_time"]


def C(label, typ, ch, num, kind, fn=None, **kw):
    d = dict(label=label, type=typ, ch=ch, num=num, kind=kind, **kw)
    if fn:
        d["fn"] = fn
    return d


def S(title, cols, controls):
    return {"title": title, "cols": cols, "controls": controls}


def pads_4x2(prefix, notes, ch, fns, first=1):
    """Banque de 8 pads en 2 rangées de 4 (pads 1-4 en bas) : liste dans l'ordre du dessin, rangée du haut d'abord."""
    order = [4, 5, 6, 7, 0, 1, 2, 3]
    return [C(f"{prefix}{i + first}", "note", ch, notes[i], "pad", fns[i] if i < len(fns) else None) for i in order]


# ------------------------------------------------------------------ Akai MPK mini (disposition lue dans le MPK)
def mpk2_sections(layout):
    k, p = layout.get("knobs") or [], layout.get("pads") or []
    knobs = [C(f"K{i + 1}", "cc", ch, cc, "knob", KNOB8[i] if i < 8 else None) for i, (ch, cc) in enumerate(k[:8])]
    order = [4, 5, 6, 7, 0, 1, 2, 3]
    bank = lambda o: [C(f"Pad {i + 1}", "note", p[i + o][0], p[i + o][1], "pad", PAD16[i + o])
                      for i in order if i + o < len(p)]
    return [S("Boutons rotatifs", 4, knobs), S("Pads · banque A", 4, bank(0)), S("Pads · banque B (PAD BANK)", 4, bank(8))]


def mpk2_program(k, ccs, pad_ch):
    """Dessin d'un programme dédié (Synthé, Sirène) : k, sa description (MPK_KINDS de main.py)."""
    knobs = [C(f"K{i + 1}", "cc", k["ch"], cc, "knob", k["knobs"][i]) for i, cc in enumerate(ccs)]
    bank = lambda o: [C(f"Pad {i + 1}", "note", pad_ch, k["pad"] + o + i, "pad", k["pads"][o + i]) for i in (4, 5, 6, 7, 0, 1, 2, 3)]
    n = k["name"]
    return [S(f"Programme {n} · boutons rotatifs", 4, knobs), S(f"Programme {n} · pads, banque A", 4, bank(0)),
            S(f"Programme {n} · pads, banque B (PAD BANK)", 4, bank(8))]


# ------------------------------------------------------------------ Mackie Control (MCU)
def mcu_sections():
    strips = range(8)
    vpots = [C(f"V-Pot {i + 1}", "cc", 0, 16 + i, "encoder", None, mode="relsm", ring=48 + i) for i in strips]
    push = [C(f"Appui {i + 1}", "note", 0, 32 + i, "button") for i in strips]
    rec = [C(f"REC {i + 1}", "note", 0, i, "button") for i in strips]
    solo = [C(f"SOLO {i + 1}", "note", 0, 8 + i, "button") for i in strips]
    mute = [C(f"MUTE {i + 1}", "note", 0, 16 + i, "button") for i in strips]
    sel = [C(f"SELECT {i + 1}", "note", 0, 24 + i, "button") for i in strips]
    fad = [C(f"Curseur {i + 1}", "pb", i, 0, "fader", motor=True) for i in strips]
    # voies 1 à 4 : bandes du paramétrique ; 5 : filtre ; 6 : écho ; 7 : réverbération ; 8 : gain du filtre
    for i in range(4):
        n = i + 1
        fad[i]["fn"], vpots[i]["fn"], mute[i]["fn"], solo[i]["fn"], sel[i]["fn"] = \
            f"b{n}_gain", f"b{n}_freq", f"b{n}_kill", f"b{n}_byp", f"sel_b{n}"
    for i, (fd, vp, mu, so, se) in enumerate((("in_gain", "flt_dj", "flt_bypass", "flt_slope", "flt_type"),
                                               ("echo_level", "echo_time", "fx_bypass", "echo_ping", "echo_tap"),
                                               ("rev_level", "rev_time", "bypass", "geq_bypass", "flat"),
                                               ("flt_gain", "flt_res", None, None, None)), 4):
        for lst, fn in ((fad, fd), (vpots, vp), (mute, mu), (solo, so), (sel, se)):
            if fn:
                lst[i]["fn"] = fn
    master = [C("Master", "pb", 8, 0, "fader", "gain", motor=True),
              C("Molette", "cc", 0, 60, "encoder", "sel_freq", mode="relsm")]
    transport = [C("◀◀", "note", 0, 91, "button"), C("▶▶", "note", 0, 92, "button"),
                 C("■", "note", 0, 93, "button"), C("▶", "note", 0, 94, "button", "rec_auto"),
                 C("●", "note", 0, 95, "button", "rec_toggle"),
                 C("BANK ◀", "note", 0, 46, "button", "flt_preset1"), C("BANK ▶", "note", 0, 47, "button", "flt_preset2"),
                 C("CHANNEL ◀", "note", 0, 48, "button", "flt_preset3"), C("CHANNEL ▶", "note", 0, 49, "button", "rec_split")]
    fkeys = [C(f"F{i + 1}", "note", 0, 54 + i, "button", fn) for i, fn in
             enumerate(("peq_preset1", "peq_preset2", "peq_preset3", "peq_rec", "fx_preset1", "fx_preset2", "fx_preset3", "fx_rec"))]
    return [S("V-Pots (rotation)", 8, vpots), S("V-Pots (appui)", 8, push), S("REC", 8, rec), S("SOLO", 8, solo),
            S("MUTE", 8, mute), S("SELECT", 8, sel), S("Curseurs motorisés", 8, fad),
            S("Master et molette", 8, master), S("Transport, banques", 9, transport), S("Touches de fonction", 8, fkeys)]


# ------------------------------------------------------------------ Akai APC mini (mk1 et mk2)
APC_GRID = [  # rangées du bas (notes 0-7) vers le haut (56-63)
    ["b1_kill", "b2_kill", "b3_kill", "b4_kill", "bypass", "flat", "flt_bypass", "fx_bypass"],
    ["sel_b1", "sel_b2", "sel_b3", "sel_b4", "b1_byp", "b2_byp", "b3_byp", "b4_byp"],
    ["peq_preset1", "peq_preset2", "peq_preset3", "peq_rec", "geq_preset1", "geq_preset2", "geq_preset3", "geq_rec"],
    ["flt_preset1", "flt_preset2", "flt_preset3", "flt_rec", "flt_type", "flt_slope", "geq_bypass", "geq_flat"],
    ["fx_preset1", "fx_preset2", "fx_preset3", "fx_preset4", "fx_preset5", "fx_rec", "echo_ping", "echo_tap"],
    [None] * 8, [None] * 8,
    ["rec_toggle", "rec_auto", "rec_split", None, None, None, None, None],
]
APC_FADERS = ["b1_gain", "b2_gain", "b3_gain", "b4_gain", "in_gain", "gain", "echo_level", "rev_level", "flt_dj"]


def apc_sections(mk2):
    pad_led = {"t": "apc2"} if mk2 else {"t": "note", "on": 1, "off": 0, "free": 0}
    grid = [C(f"{r * 8 + c}", "note", 0, r * 8 + c, "pad", APC_GRID[r][c], led=pad_led)
            for r in range(7, -1, -1) for c in range(8)]
    trk0, scn0, shift = (100, 112, 122) if mk2 else (64, 82, 98)
    tled = {"t": "note", "on": 1, "off": 0, "free": 0}
    track = [C(f"Piste {i + 1}", "note", 0, trk0 + i, "button", None, led=tled) for i in range(8)]
    scene = [C(f"Scène {i + 1}", "note", 0, scn0 + i, "button", None, led=tled) for i in range(8)]
    fad = [C(f"Curseur {i + 1}" if i < 8 else "Master", "cc", 0, 48 + i, "fader", APC_FADERS[i]) for i in range(9)]
    return [S("Pads (8 × 8)", 8, grid), S("Boutons de piste", 8, track), S("Boutons de scène", 8, scene),
            S("Curseurs", 9, fad), S("Autres", 8, [C("SHIFT", "note", 0, shift, "button")])]


# ------------------------------------------------------------------ Novation Launch Control XL (mk2)
def lcxl_sections():
    rows = (("Rangée Send A", 13, ["b1_freq", "b2_freq", "b3_freq", "b4_freq", "flt_dj", "echo_time", "rev_size", "flt_freq"]),
            ("Rangée Send B", 29, ["b1_q", "b2_q", "b3_q", "b4_q", "flt_res", "echo_fb", "rev_time", "echo_tone"]),
            ("Rangée Pan", 49, ["sel_gain", "sel_freq", "sel_q", "flt_gain", "rev_damp", "rev_pre", None, None]))
    out = []
    for r, (title, cc0, fns) in enumerate(rows):
        out.append(S(title, 8, [C(f"{title[-1] if r < 2 else 'P'}{i + 1}", "cc", -1, cc0 + i, "knob", fns[i],
                                  led={"t": "lcxl", "i": r * 8 + i}) for i in range(8)]))
    out.append(S("Curseurs", 8, [C(f"Curseur {i + 1}", "cc", -1, 77 + i, "fader", fn) for i, fn in
                                 enumerate(["b1_gain", "b2_gain", "b3_gain", "b4_gain", "in_gain", "gain", "echo_level", "rev_level"])]))
    focus = [41, 42, 43, 44, 57, 58, 59, 60]
    ctrl = [73, 74, 75, 76, 89, 90, 91, 92]
    out.append(S("Track Focus", 8, [C(f"Focus {i + 1}", "note", -1, n, "button", fn, led={"t": "lcxl", "i": 24 + i})
                                    for i, (n, fn) in enumerate(zip(focus, ["b1_kill", "b2_kill", "b3_kill", "b4_kill",
                                                                            "bypass", "flt_bypass", "fx_bypass", "geq_bypass"]))]))
    out.append(S("Track Control", 8, [C(f"Control {i + 1}", "note", -1, n, "button", fn, led={"t": "lcxl", "i": 32 + i})
                                      for i, (n, fn) in enumerate(zip(ctrl, ["sel_b1", "sel_b2", "sel_b3", "sel_b4",
                                                                             "flat", "flt_type", "echo_ping", "echo_tap"]))]))
    side = [C("Device", "note", -1, 105, "button", "rec_auto", led={"t": "lcxl", "i": 40}),
            C("Mute", "note", -1, 106, "button", "rec_split", led={"t": "lcxl", "i": 41}),
            C("Solo", "note", -1, 107, "button", None, led={"t": "lcxl", "i": 42}),
            C("Record Arm", "note", -1, 108, "button", "rec_toggle", led={"t": "lcxl", "i": 43}),
            C("▲", "cc", -1, 104, "button", "peq_preset1", led={"t": "lcxl", "i": 44}),
            C("▼", "cc", -1, 105, "button", "peq_preset2", led={"t": "lcxl", "i": 45}),
            C("◀", "cc", -1, 106, "button", "fx_preset1", led={"t": "lcxl", "i": 46}),
            C("▶", "cc", -1, 107, "button", "fx_preset2", led={"t": "lcxl", "i": 47})]
    out.append(S("Boutons de droite", 8, side))
    return out


# ------------------------------------------------------------------ Korg nanoKONTROL2
def nk2_sections():
    knobs = [C(f"Bouton {i + 1}", "cc", 0, 16 + i, "knob", fn) for i, fn in
             enumerate(["b1_freq", "b2_freq", "b3_freq", "b4_freq", "flt_dj", "flt_res", "echo_time", "rev_time"])]
    s = [C(f"S{i + 1}", "cc", 0, 32 + i, "button", fn) for i, fn in
         enumerate(["sel_b1", "sel_b2", "sel_b3", "sel_b4", "flt_bypass", "bypass", "fx_bypass", "echo_tap"])]
    m = [C(f"M{i + 1}", "cc", 0, 48 + i, "button", fn) for i, fn in
         enumerate(["b1_kill", "b2_kill", "b3_kill", "b4_kill", "flt_type", "flat", "echo_ping", "geq_bypass"])]
    r = [C(f"R{i + 1}", "cc", 0, 64 + i, "button", fn) for i, fn in
         enumerate(["b1_byp", "b2_byp", "b3_byp", "b4_byp", "flt_slope", None, None, None])]
    fad = [C(f"Curseur {i + 1}", "cc", 0, i, "fader", fn) for i, fn in
           enumerate(["b1_gain", "b2_gain", "b3_gain", "b4_gain", "in_gain", "gain", "echo_level", "rev_level"])]
    tr = [C("TRACK ◀", "cc", 0, 58, "button", "peq_preset1"), C("TRACK ▶", "cc", 0, 59, "button", "peq_preset2"),
          C("CYCLE", "cc", 0, 46, "button", "rec_split"), C("SET", "cc", 0, 60, "button", "peq_rec"),
          C("MARKER ◀", "cc", 0, 61, "button", "flt_preset1"), C("MARKER ▶", "cc", 0, 62, "button", "flt_preset2"),
          C("◀◀", "cc", 0, 43, "button", "fx_preset1"), C("▶▶", "cc", 0, 44, "button", "fx_preset2"),
          C("■", "cc", 0, 42, "button"), C("▶", "cc", 0, 41, "button", "rec_auto"),
          C("●", "cc", 0, 45, "button", "rec_toggle")]
    return [S("Boutons rotatifs", 8, knobs), S("Boutons S", 8, s), S("Boutons M", 8, m), S("Boutons R", 8, r),
            S("Curseurs", 8, fad), S("Transport", 11, tr)]


# ------------------------------------------------------------------ Behringer X-Touch Mini (mode standard)
def xtm_sections():
    ch = 10                                        # canal 11 des préréglages d'usine
    out = []
    for layer, cc0, push0, btn0, fcc, kf, pf, tf, bf, ff in (
            ("A", 1, 0, 8, 9, KNOB8, ["b1_byp", "b2_byp", "b3_byp", "b4_byp", None, None, None, None],
             ["b1_kill", "b2_kill", "b3_kill", "b4_kill", "bypass", "flat", "flt_bypass", "fx_bypass"],
             ["sel_b1", "sel_b2", "sel_b3", "sel_b4", "rec_split", "rec_toggle", "rec_auto", "echo_tap"], "flt_dj"),
            ("B", 11, 24, 32, 10, ["flt_freq"] + FX8[1:], [None] * 8,
             ["peq_preset1", "peq_preset2", "peq_preset3", "peq_rec", "fx_preset1", "fx_preset2", "fx_preset3", "fx_rec"],
             ["flt_preset1", "flt_preset2", "flt_preset3", "flt_rec", "flt_type", "flt_slope", "echo_ping", "geq_bypass"],
             "echo_tone")):
        out.append(S(f"Couche {layer} · encodeurs", 8,
                     [C(f"{layer}{i + 1}", "cc", ch, cc0 + i, "encoder", kf[i]) for i in range(8)]))
        out.append(S(f"Couche {layer} · appui des encodeurs", 8,
                     [C(f"Appui {layer}{i + 1}", "note", ch, push0 + i, "button", pf[i]) for i in range(8)]))
        out.append(S(f"Couche {layer} · boutons", 8,
                     [C(f"{layer}{i + 1}", "note", ch, btn0 + i, "button", tf[i]) for i in range(8)] +
                     [C(f"{layer}{i + 9}", "note", ch, btn0 + 8 + i, "button", bf[i]) for i in range(8)] +
                     [C(f"Curseur {layer}", "cc", ch, fcc, "fader", ff)]))
    return out


# ------------------------------------------------------------------ claviers maîtres
def mpk3_sections():
    knobs = [C(f"K{i + 1}", "cc", 0, 70 + i, "knob", KNOB8[i]) for i in range(8)]
    return [S("Boutons rotatifs", 4, knobs), S("Pads · banque A", 4, pads_4x2("Pad ", list(range(36, 44)), 9, PAD16[:8])),
            S("Pads · banque B (PAD BANK)", 4, pads_4x2("Pad ", list(range(44, 52)), 9, PAD16[8:]))]


def lkm3_sections():
    pots = [C(f"Pot {i + 1}", "cc", 0, 21 + i, "knob", KNOB8[i]) for i in range(8)]
    top, bottom = [40, 41, 42, 43, 48, 49, 50, 51], [36, 37, 38, 39, 44, 45, 46, 47]
    pads = [C(f"Pad {i + 9}", "note", 9, n, "pad", PAD16[8 + i]) for i, n in enumerate(top)] + \
           [C(f"Pad {i + 1}", "note", 9, n, "pad", PAD16[i]) for i, n in enumerate(bottom)]
    return [S("Potentiomètres", 8, pots), S("Pads (mode Drum)", 8, pads)]


def ml3_sections():
    enc = [C(f"Encodeur {i + 1}", "cc", 0, cc, "knob", fn) for i, (cc, fn) in
           enumerate(zip([74, 71, 76, 77, 93, 18, 19, 16],
                         ["in_gain", "gain", "sel_freq", "sel_q", "flt_dj", "flt_res", "echo_level", "rev_level"]))]
    fad = [C(f"Curseur {i + 1}", "cc", 0, cc, "fader", f"b{i + 1}_gain") for i, cc in enumerate([82, 83, 85, 17])]
    pads = [C(f"Pad {i + 1}", "note", 9, 36 + i, "pad", PAD16[i]) for i in range(8)]
    return [S("Encodeurs", 4, enc), S("Curseurs", 4, fad), S("Pads · banque A", 8, pads)]


# ------------------------------------------------------------------ catalogue
# match : expression cherchée dans le nom ALSA du contrôleur, en minuscules sans espaces ni tirets.
# checked : disposition essayée avec le vrai contrôleur (sinon : d'après la documentation du fabricant).
PROFILES = {
    # « mpk2 » : clé des associations déjà enregistrées, à ne pas renommer ; le contrôleur est le premier MPK mini (2010).
    "mpk2": dict(name="Akai MPK mini", match=r"mpkmini2|mpkminimk2|^mpkmini$", sections=None, echo=False, checked=True,
                 note="Disposition lue dans le programme du MPK mini (bloc « Akai MPK mini » plus bas)."),
    "mpk3": dict(name="Akai MPK mini mk3", match=r"mpkmini3|mpkminimk3", sections=mpk3_sections, echo=False,
                 note="Programme d'usine : boutons rotatifs en CC 70 à 77 (canal 1), pads sur le canal 10 (notes 36 à 51)."),
    "apc2": dict(name="Akai APC mini mk2", match=r"apcminimk2", sections=lambda: apc_sections(True), echo=False,
                 feedback=True, note="Pads en couleur : allumés quand la fonction est en marche, en veilleuse sinon."),
    "apc1": dict(name="Akai APC mini", match=r"apcmini(?!mk2)", sections=lambda: apc_sections(False), echo=False,
                 feedback=True, note="Pads allumés (vert) quand la fonction est en marche."),
    "lcxl": dict(name="Novation Launch Control XL", match=r"launchcontrolxl(?!3)", sections=lcxl_sections, echo=False,
                 feedback=True,
                 note="Templates d'usine ou utilisateur (tous les canaux sont acceptés). Voyants pilotés par SysEx : vert "
                      "en marche, ambre en veilleuse."),
    "nk2": dict(name="Korg nanoKONTROL2", match=r"nanokontrol2", sections=nk2_sections, echo=True, feedback=True,
                note="Scène d'usine en mode CC. Les voyants suivent les réglages si le « LED Mode » est sur External "
                     "(KORG KONTROL Editor) ; en Internal, le contrôleur les gère lui-même."),
    "xtm": dict(name="Behringer X-Touch Mini", match=r"xtouchmini", sections=xtm_sections, echo=True, feedback=True,
                note="Mode standard, préréglages A et B d'usine (canal 11). Les anneaux et les voyants suivent les "
                     "réglages. Pour le mode Mackie Control, choisir le profil Mackie Control."),
    "lkm3": dict(name="Novation Launchkey Mini mk3", match=r"launchkeyminimk3", sections=lkm3_sections, echo=False,
                 note="Hors mode DAW : potentiomètres en CC 21 à 28, pads en mode Drum (canal 10). Port MIDI (pas DAW)."),
    "ml3": dict(name="Arturia MiniLab 3", match=r"minilab3", sections=ml3_sections, echo=False,
                note="Programme utilisateur d'usine (colonne « Arturia » de la MIDI Config)."),
    "mcu": dict(name="Mackie Control (MCU)", match=r"xtouch(?!mini)|mackie|qcon|platformm", sections=mcu_sections,
                echo=True, feedback=True, lcd=True,
                note="Surfaces en mode Mackie Control : Behringer X-Touch, X-Touch One, X-Touch Extender, iCON "
                     "Platform M+, QCon… Curseurs motorisés, anneaux des V-Pots, voyants et écran suivent les "
                     "réglages."),
    "generic": dict(name="Autre contrôleur (générique)", match=None, sections=lambda: [], echo=True, feedback=False,
                    checked=True,
                    note="Chaque commande touchée apparaît dans le dessin : cliquer dessus pour lui donner une "
                         "fonction. « Retour vers le contrôleur » renvoie l'état (note ou CC) pour ses voyants."),
}
# commandes reçues mais sans rôle (toucher des curseurs motorisés Mackie) : pas d'apprentissage ni d'affichage
IGNORED = {"mcu": {("note", 0, n) for n in range(104, 113)}}


# claviers à boutons rotatifs et pads : ceux que « Jouer avec » peut confier à un instrument
KEYBOARDS = ("mpk2", "mpk3", "lkm3", "ml3")


def norm(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def detect(name):
    """Nom ALSA du contrôleur -> identifiant du profil (« generic » si aucun ne correspond)."""
    n = norm(name)
    for pid, p in PROFILES.items():
        if p.get("match") and re.search(p["match"], n):
            return pid
    return "generic"


def known(name):
    return detect(name) != "generic"
