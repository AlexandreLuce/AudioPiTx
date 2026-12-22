"""Surface de contrôle MIDI : un contrôleur USB (Akai MPK mini…) règle l'égaliseur et le gain d'entrée, et pilote
l'enregistreur (démarrer / arrêter, automatique, nouveau fichier) s'il est installé.

Le MIDI est lu directement sur le périphérique ALSA brut (/dev/snd/midiC*D*, groupe audio), sans bibliothèque.
Chaque commande du contrôleur (CC d'un bouton rotatif, note d'un pad, pitch bend) est associée à une fonction ;
les associations se font par apprentissage depuis la page (port 8942) et sont gardées dans STATE_DIR.
Pour un Akai MPK mini mk2, la page lit ses 4 programmes et peut écrire un préréglage « AudioPiTx » (SysEx).
"""
import errno, glob, json, math, os, re, select, threading, time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import audiopitx_plugin as ap

DEVICE = (ap.setting("DEVICE", "auto") or "auto").strip()
PICKUP = ap.setting("KNOB_MODE", "direct") == "pickup"
WEB_PORT = ap.setting("WEB_PORT", 8942, int)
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
           "flt": ("filter", "Filtre résonant", 3), "fx": ("echo", "Écho et réverbération", 5)}


def _presets(pfx, group, what=""):
    for n in range(1, PRESETS[pfx][2] + 1):
        _f(f"{pfx}_preset{n}", group, f"{what}Préréglage {n} (après « Rec » : y enregistrer le réglage en cours)",
           "button", fxp=n, pre=pfx)
    _f(f"{pfx}_rec", group, f"{what}Rec : le prochain préréglage appuyé enregistre le réglage en cours (8 s pour choisir)",
       "button", arm=pfx)


_f("in_gain", "Niveaux", "Gain d'entrée", "knob", key="in_gain", lo=-24.0, hi=12.0, step=0.5, unit="dB")
_f("gain", "Niveaux", "Gain général (sortie de l'égaliseur)", "knob", key="gain", lo=-24.0, hi=12.0, step=0.5, unit="dB")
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
_presets("flt", FLT_G)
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
              "rev_damp": "Réverb : amortis.", "rev_pre": "Réverb : pré-délai", "fx_rec": "Rec préréglage"})
SHORT.update({f"fx_preset{_n}": f"Préréglage {_n}" for _n in range(1, 6)})
for _p, _s in (("peq", "Égaliseur"), ("geq", "10 bandes"), ("flt", "Filtre")):
    SHORT.update({f"{_p}_preset{_n}": f"{_s} : préréglage {_n}" for _n in range(1, 4)})
    SHORT[f"{_p}_rec"] = f"{_s} : Rec préréglage"
SHORT.update({"flt_freq": "Filtre : fréquence", "flt_res": "Filtre : résonance", "flt_gain": "Filtre : gain",
              "flt_dj": "Filtre DJ", "flt_bypass": "Bypass filtre", "flt_type": "Filtre : type", "flt_slope": "Filtre 24 dB"})
# Balayage DJ : zone neutre au milieu (filtre en bypass) ; passe-bas de 20 kHz à 60 Hz vers la gauche, passe-haut de
# 20 Hz à 10 kHz vers la droite (le moteur passe d'un type à l'autre par un fondu, sans clic)
DJ_DEAD = 0.03
DJ_LP = (20000.0, 60.0)
DJ_HP = (20.0, 10000.0)
for _n, _b in enumerate(BANDS, 1):
    SHORT.update({f"b{_n}_gain": f"{_b} : gain", f"b{_n}_freq": f"{_b} : fréquence", f"b{_n}_q": f"{_b} : Q",
                  f"b{_n}_kill": f"{_b} : kill", f"b{_n}_byp": f"{_b} : hors service", f"sel_b{_n}": f"Bande {_n} ({_b})"})

# Disposition d'un MPK mini avec le préréglage AudioPiTx : 8 boutons (CC 70 à 77) sur le canal du clavier,
# 16 pads (notes 36 à 51, banque A puis B) sur le canal 10. Rangée du haut K1-K4, du bas K5-K8 ; pads 1-4 en bas.
KNOB_FUNCS = ["b1_gain", "b2_gain", "b3_gain", "b4_gain", "in_gain", "gain", "sel_freq", "sel_q"]
PAD_FUNCS = ["b1_kill", "b2_kill", "b3_kill", "b4_kill", "bypass", "rec_split", "rec_toggle", "rec_auto",
             "sel_b1", "sel_b2", "sel_b3", "sel_b4", "flat", None, None, None]
PRESET_KNOB_CC = list(range(70, 78))
PRESET_PAD_NOTES = list(range(36, 52))
PRESET_PAD_CH = 9                      # canal 10


def layout_mapping(knobs, pads):
    """Correspondances par défaut pour une disposition : knobs [(canal, cc)] x 8, pads [(canal, note)] x 16."""
    out = []
    for (ch, cc), fn in zip(knobs, KNOB_FUNCS):
        out.append({"fn": fn, "type": "cc", "ch": ch, "num": cc})
    for (ch, note), fn in zip(pads, PAD_FUNCS):
        if fn:
            out.append({"fn": fn, "type": "note", "ch": ch, "num": note})
    return out


def default_layout(key_ch=0):
    return {"knobs": [[key_ch, c] for c in PRESET_KNOB_CC], "pads": [[PRESET_PAD_CH, n] for n in PRESET_PAD_NOTES],
            "source": "préréglage AudioPiTx"}


# ------------------------------------------------------------------ Akai MPK mini mk2 (SysEx)
MPK_HEAD = [0x47, 0x7F, 0x7C]           # Akai, tous appareils, MPK mini mk2
MPK_LEN = 0x66                           # 102 octets : programme, canaux, arpégiateur, 16 pads, 8 boutons


def mpk_decode(d):
    """Programme du MPK mini mk2 (102 octets) -> dictionnaire lisible."""
    pads = [{"note": d[14 + 4 * i], "cc": d[15 + 4 * i], "pc": d[16 + 4 * i], "toggle": d[17 + 4 * i]} for i in range(16)]
    knobs = [{"cc": d[78 + 3 * i], "min": d[79 + 3 * i], "max": d[80 + 3 * i]} for i in range(8)]
    return {"prog": d[0], "pad_ch": d[1], "key_ch": d[2], "octave": d[3] - 4, "tempo": d[11] * 128 + d[12],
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


# ------------------------------------------------------------------ état partagé
LOCK = threading.RLock()
S = {
    "device": None, "devices": [], "error": "", "model": "", "learn": None, "sel": 1,
    "monitor": deque(maxlen=40), "last": None, "flash": {}, "programs": {}, "busy": "",
}
MAP = {"mapping": [], "layout": default_layout()}
EQC = {"eq": {}, "t": 0.0}               # derniers réglages connus de l'égaliseur
REC = {"t": 0.0, "installed": False, "active": False, "data": {}, "until": 0.0, "error": ""}


def load_map():
    try:
        with open(MAP_FILE, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d.get("mapping"), list):
            MAP["mapping"] = [m for m in d["mapping"] if isinstance(m, dict) and m.get("fn") in FUNCS]
            MAP["layout"] = d.get("layout") or default_layout()
            return
    except (OSError, ValueError, AttributeError):
        pass
    MAP["layout"] = default_layout()
    MAP["mapping"] = layout_mapping(MAP["layout"]["knobs"], MAP["layout"]["pads"])


def save_map():
    tmp = MAP_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(MAP, f, ensure_ascii=False)
    os.replace(tmp, MAP_FILE)


def fr(x, n=1):
    s = f"{x:.{n}f}".replace(".", ",").replace("-", "−")
    return s


def fmt_value(fn, v):
    f = FUNCS[fn]
    if v is None:
        return "—"
    if f["kind"] != "knob":
        return "oui" if v else "non"
    if f.get("unit") == "dB":
        return ("+" if v > 0 else "") + fr(v) + " dB"
    if f.get("unit") == "Hz":
        return fr(v / 1000, 2 if v < 10000 else 1) + " kHz" if v >= 1000 else f"{round(v)} Hz"
    if f.get("unit") == "%":
        return f"{round(v)} %"
    if f.get("unit") == "ms":
        return fr(v / 1000, 2) + " s" if v >= 1000 else f"{round(v)} ms"
    if f.get("unit") == "s":
        return fr(v, 2) + " s"
    return fr(v, 2)


def ctl_text(m):
    if m["type"] == "cc":
        return f"CC {m['num']} · canal {m['ch'] + 1}"
    if m["type"] == "note":
        return f"note {m['num']} · canal {m['ch'] + 1}"
    return f"pitch bend · canal {m['ch'] + 1}"


# ------------------------------------------------------------------ égaliseur
PENDING = {}
SENT = {}                                 # clé -> valeur envoyée, pour le rattrapage
CAUGHT = {}                               # commande -> bouton « accroché » à la valeur actuelle (rattrapage)
LASTX = {}


def eq_now():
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
        return round(v) if v < 1000 else round(v / 10) * 10
    v = lo + x * (hi - lo)
    return round(v / f["step"]) * f["step"]


def to_pos(f, v):
    lo, hi = f["lo"], f["hi"]
    v = min(max(v, lo), hi)
    return math.log(v / lo) / math.log(hi / lo) if f.get("log") else (v - lo) / (hi - lo)


def dj_patch(x):
    """Position du bouton (0 à 1) -> réglage du filtre : passe-bas à gauche, bypass au milieu, passe-haut à droite."""
    if abs(x - 0.5) <= DJ_DEAD:
        return {"flt_bypass": 1}
    t = (abs(x - 0.5) - DJ_DEAD) / (0.5 - DJ_DEAD)
    lo, hi = DJ_LP if x < 0.5 else DJ_HP
    v = lo * (hi / lo) ** t
    v = round(v) if v < 1000 else round(v / 10) * 10
    return {"flt_bypass": 0, "flt_type": 0 if x < 0.5 else 1, "flt_freq": v}


def knob(fn, key_id, x):
    f = FUNCS[fn]
    if f.get("dj"):                                   # balayage DJ : toujours direct (pas de rattrapage)
        patch = dj_patch(x)
        cur = eq_now()
        if all(cur.get(k) == v for k, v in patch.items()):
            return
        eq_set(patch)
        if patch["flt_bypass"]:
            note(fn, "neutre (bypass)")
        else:
            note(fn, f"{FLT_TYPES[patch['flt_type']]} {fmt_value('flt_freq', patch['flt_freq'])}")
        return
    key = f"b{S['sel']}_{f['part']}" if "part" in f else f["key"]
    if "part" in f and f["part"] == "freq":
        f = dict(f, lo=float(BAND_F[S["sel"] - 1][0]), hi=float(BAND_F[S["sel"] - 1][1]))
    if key.endswith("_q") and eq_now().get(key[:3] + "shelf"):           # plateau : Q limité à 2
        f = dict(f, hi=2.0)
    cur = eq_now().get(key)
    if PICKUP and cur is not None:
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


def press(fn):
    f = FUNCS[fn]
    if f.get("rec"):
        threading.Thread(target=rec_press, args=(fn,), daemon=True).start()
        return
    if "arm" in f:                                       # Rec : un seul plugin armé à la fois
        on = not ARM.get(f["arm"])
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
    if fn == "echo_tap":
        t = time.monotonic()
        if FXP["taps"] and t - FXP["taps"][-1] > 2.5:
            FXP["taps"].clear()
        FXP["taps"].append(t)
        if len(FXP["taps"]) >= 2:
            iv = (FXP["taps"][-1] - FXP["taps"][0]) / (len(FXP["taps"]) - 1) * 1000
            v = min(2000, max(10, round(iv)))
            eq_set({"echo_time": v})
            note(fn, f"{fmt_value('echo_time', v)} ({round(60000 / v)} BPM)")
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
    if fn == "flt_type":
        t = (int(eq_now().get("flt_type") or 0) + 1) % 3
        eq_set({"flt_type": t})
        note(fn, FLT_TYPES[t])
        return
    if fn == "flat":
        eq_set({f"b{n}_{k}": 0 for n in range(1, 5) for k in ("gain", "kill", "byp")})
        note(fn, "bandes à 0 dB")
        return
    key = f["key"] if "key" in f else f"b{S['sel']}_{f['part']}"
    v = 0 if eq_now().get(key) else 1
    eq_set({key: v})
    note(fn, "oui" if v else "non", key=key)


def note(fn, text, key=None):
    lab = FUNCS[fn]["label"]
    if key and key[:1] == "b" and key[1:2].isdigit() and FUNCS[fn]["group"] == "Bande choisie":
        lab = f"Bande {key[1]} · {BANDS[int(key[1]) - 1]} : {lab.split(' de la bande')[0].lower()}"
    elif FUNCS[fn]["group"].startswith("Bande "):
        lab = f"{FUNCS[fn]['group']} : {lab.lower()}"
    S["last"] = (time.time(), f"{lab} : {text}")


# ------------------------------------------------------------------ préréglages (égaliseurs, filtre, écho)
FXP = {"taps": deque(maxlen=6)}                         # tap tempo de l'écho
ARM = {}                                                 # préfixe armé par « Rec » -> fin du délai de choix


def fx_preset(fn, pfx, n, save):
    pid, name = PRESETS[pfx][:2]
    try:
        ap.plugin_command(pid, f"save{n}" if save else f"preset{n}")
        S["last"] = (time.time(), f"{name} : préréglage {n} " + ("enregistré" if save else "rappelé"))
        ap.log(f"{name} : préréglage {n} {'enregistré' if save else 'rappelé'}")
    except ap.ApiError as e:
        S["last"] = (time.time(), f"{name} : préréglage {n} refusé : {e} (plugin installé, en marche"
                     + (", version 1.1.0 ou plus récente ?)" if pfx != "fx" else " ?)"))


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
    return next((d for d in devs if "mpk" in d[2].lower()), devs[0])


class Parser:
    """Flux MIDI -> messages (statut courant, SysEx, messages temps réel intercalés)."""
    LEN = {0x80: 2, 0x90: 2, 0xA0: 2, 0xB0: 2, 0xC0: 1, 0xD0: 1, 0xE0: 2}

    def __init__(self):
        self.status, self.data, self.sysex = None, [], None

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
                if b < 0x80:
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


class Midi:
    def __init__(self):
        self.fd, self.dev, self.wlock, self.sysq = None, None, threading.Lock(), deque(maxlen=8)
        self.sysev = threading.Event()

    def send(self, data):
        with self.wlock:
            if self.fd is None:
                raise OSError("contrôleur non branché")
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

    def run(self):
        last_scan = 0.0
        while not ap.stopping.is_set():
            if self.fd is None:
                if time.monotonic() - last_scan < 2:
                    time.sleep(0.2)
                    continue
                last_scan = time.monotonic()
                devs = list_devices()
                S["devices"] = [d[2] for d in devs]
                d = pick(devs)
                if not d:
                    S["device"], S["model"] = None, ""
                    continue
                try:
                    self.fd = os.open(d[0], os.O_RDWR | os.O_NONBLOCK)
                except OSError as e:
                    S["error"] = f"{d[2]} : " + ("utilisé par un autre programme" if e.errno == errno.EBUSY else e.strerror)
                    continue
                self.dev, S["device"], S["error"] = d, d[2], ""
                ap.log(f"Contrôleur MIDI : {d[2]} ({d[0]})")
                parser = Parser()
                threading.Thread(target=self.identify, daemon=True).start()
            try:
                r, _, _ = select.select([self.fd], [], [], 1.0)
                if not r:
                    continue
                buf = os.read(self.fd, 512)
                if not buf:
                    raise OSError(errno.ENODEV, "débranché")
            except OSError as e:
                if e.errno in (errno.EAGAIN, errno.EINTR):
                    continue
                ap.log(f"Contrôleur MIDI perdu ({self.dev[2]} : {e.strerror or e})")
                with self.wlock:
                    try:
                        os.close(self.fd)
                    except OSError:
                        pass
                    self.fd = None
                S["device"], S["model"], S["programs"] = None, "", {}
                continue
            for ev in parser.feed(buf):
                if ev[0] == "sysex":
                    self.sysq.append(ev[1])
                    self.sysev.set()
                else:
                    try:
                        handle(ev)
                    except Exception as e:            # un message mal venu ne doit pas arrêter la lecture
                        ap.log("Message MIDI non traité :", ev, e)

    def identify(self):
        time.sleep(0.3)
        try:
            r = self.sysex([0x7E, 0x7F, 0x06, 0x01], [0x7E])
        except OSError:
            return
        if r and len(r) >= 8 and r[2:4] == [0x06, 0x02]:
            maker, fam = r[4], r[5:7]
            S["model"] = "Akai MPK mini mk2" if maker == 0x47 and fam == [0x7C, 0x00] else \
                "Akai " + " ".join(f"{b:02X}" for b in fam) if maker == 0x47 else ""
            if S["model"]:
                ap.log(f"Modèle reconnu : {S['model']}")

    # -------- programmes du MPK mini mk2
    def read_prog(self, p):
        r = self.sysex([*MPK_HEAD, 0x63, 0x00, 0x01, p], [*MPK_HEAD, 0x63, 0x00, MPK_LEN, p])
        if not r or len(r) != 6 + MPK_LEN:
            raise OSError(f"programme {p} : pas de réponse du MPK mini")
        d = r[6:]
        S["programs"][p] = mpk_decode(d)
        return d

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
CC_STATE = {}


def handle(ev):
    typ, ch = ev[0], ev[1]
    if typ == 0xB0:
        key, val, desc = ("cc", ch, ev[2]), ev[3], f"CC {ev[2]} = {ev[3]}"
    elif typ == 0x90 and ev[3] > 0:
        key, val, desc = ("note", ch, ev[2]), ev[3], f"note {ev[2]} appuyée (vélocité {ev[3]})"
    elif typ in (0x80, 0x90):
        S["monitor"].appendleft((time.time(), f"canal {ch + 1} · note {ev[2]} relâchée", ""))
        return
    elif typ == 0xE0:
        key, val, desc = ("pb", ch, 0), ev[2] | ev[3] << 7, f"pitch bend = {(ev[2] | ev[3] << 7) - 8192}"
    elif typ == 0xC0:
        S["monitor"].appendleft((time.time(), f"canal {ch + 1} · changement de programme {ev[2] + 1}",
                                 "envoyé par les pads (mode PROG CHANGE) : ne change pas le programme du MPK"))
        return
    else:
        return
    with LOCK:
        learn = S["learn"]
        if learn and (FUNCS[learn]["kind"] == "knob") != (key[0] != "note"):
            S["monitor"].appendleft((time.time(), f"canal {ch + 1} · {desc}",
                                     "ignoré : " + ("un bouton rotatif est attendu" if FUNCS[learn]["kind"] == "knob"
                                                    else "un pad ou un bouton est attendu")))
            return
        if learn:
            MAP["mapping"] = [m for m in MAP["mapping"] if m["fn"] != learn and (m["type"], m["ch"], m["num"]) != key]
            MAP["mapping"].append({"fn": learn, "type": key[0], "ch": ch, "num": key[2]})
            S["learn"] = None
            save_map()
            S["monitor"].appendleft((time.time(), f"canal {ch + 1} · {desc}", f"associé : {FUNCS[learn]['label']}"))
            g = FUNCS[learn]["group"]
            S["last"] = (time.time(), (f"{g} · " if g.startswith("Bande") else "") +
                         f"{FUNCS[learn]['label']} : associé à {ctl_text(MAP['mapping'][-1])}")
            CC_STATE[key] = val
            return
        m = next((m for m in MAP["mapping"] if (m["type"], m["ch"], m["num"]) == key), None)
    fn = m["fn"] if m else None
    S["monitor"].appendleft((time.time(), f"canal {ch + 1} · {desc}", FUNCS[fn]["label"] if fn else ""))
    S["flash"][f"{key[0]}:{ch}:{key[2]}"] = time.time()
    if not fn:
        return
    f = FUNCS[fn]
    if f["kind"] == "knob":
        if key[0] == "note":
            return
        knob(fn, key, val / 16383 if key[0] == "pb" else val / 127)
    else:
        prev = CC_STATE.get(key, 0)
        CC_STATE[key] = val
        if key[0] == "cc" and not (val >= 64 > prev):       # bouton en CC : front montant seulement
            return
        if key[0] == "pb":
            return
        press(fn)


# ------------------------------------------------------------------ page de configuration
def state_json():
    rec_refresh()
    e = eq_now()
    with LOCK:
        mp = {m["fn"]: m for m in MAP["mapping"]}
        rows = []
        for fid, f in FUNCS.items():
            if "key" in f:
                v = e.get(f["key"])
            elif "part" in f:
                v = e.get(f"b{S['sel']}_{f['part']}")
            else:
                v = None
            m = mp.get(fid)
            rows.append({"id": fid, "group": f["group"], "label": f["label"], "short": SHORT[fid], "kind": f["kind"],
                         "ctl": ctl_text(m) if m else None, "key": f"{m['type']}:{m['ch']}:{m['num']}" if m else None,
                         "value": fmt_value(fid, v) if v is not None else ""})
        now = time.time()
        recent = [x for x in S["monitor"] if now - x[0] < 60 and "relâchée" not in x[1]]
        hint = ""
        if len(recent) >= 3 and not any(x[2] for x in recent):
            chans = sorted({x[1].split(" · ")[0] for x in recent})
            hint = (f"Le contrôleur envoie sur le {', '.join(chans)}, mais rien n'y est associé"
                    + (" : il est sans doute sur un autre programme que la disposition retenue. Choisir « Utiliser ce "
                       "programme » ou « Écrire le préréglage AudioPiTx » ci-dessous, ou associer les commandes une à une."
                       if S["model"].startswith("Akai MPK mini mk2") else " : associer les commandes une à une."))
        return {
            "hint": hint,
            "device": S["device"], "devices": S["devices"], "model": S["model"], "error": S["error"],
            "setting": DEVICE, "pickup": PICKUP, "learn": S["learn"], "sel": S["sel"], "bands": BANDS,
            "last": [round(now - S["last"][0]), S["last"][1]] if S["last"] else None,
            "monitor": [[round(now - t, 1), a, b] for t, a, b in list(S["monitor"])[:25]],
            "flash": {k: round(now - t, 2) for k, t in S["flash"].items() if now - t < 1.5},
            "rows": rows, "layout": MAP["layout"], "funcs": {k: v["label"] for k, v in FUNCS.items()},
            "programs": S["programs"], "busy": S["busy"],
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


def do_action(body):
    act = body.get("action")
    p = body.get("prog")
    if act in ("read", "adapt", "write", "restore"):
        if not isinstance(p, int) or not 1 <= p <= 4:
            raise ValueError("programme 1 à 4")
        if not S["model"].startswith("Akai MPK mini mk2"):
            raise ValueError("fonction réservée à l'Akai MPK mini mk2 (pas reconnu)")
    with LOCK:
        if act == "learn":
            fn = body.get("fn")
            S["learn"] = fn if fn in FUNCS else None
            return {"ok": True}
        if act == "assign":                                     # depuis le dessin du contrôleur
            mt = re.match(r"^(cc|note|pb):(\d{1,2}):(\d{1,3})$", str(body.get("key", "")))
            fn = body.get("fn") or None
            if not mt or (fn and fn not in FUNCS):
                raise ValueError("commande ou fonction inconnue")
            key = (mt.group(1), int(mt.group(2)), int(mt.group(3)))
            MAP["mapping"] = [m for m in MAP["mapping"] if (m["type"], m["ch"], m["num"]) != key and m["fn"] != fn]
            if fn:
                MAP["mapping"].append({"fn": fn, "type": key[0], "ch": key[1], "num": key[2]})
            save_map()
            return {"ok": True}
        if act == "clear":
            MAP["mapping"] = [m for m in MAP["mapping"] if m["fn"] != body.get("fn")]
            save_map()
            return {"ok": True}
        if act == "default":
            MAP["layout"] = default_layout()
            MAP["mapping"] = layout_mapping(MAP["layout"]["knobs"], MAP["layout"]["pads"])
            save_map()
            return {"ok": True}
    if act == "read":
        return {"ok": True, "program": mpk_decode(MIDI.read_prog(p))}
    if act == "adapt":
        d = MIDI.read_prog(p)
        with LOCK:
            MAP["layout"] = mpk_layout(d)
            MAP["mapping"] = layout_mapping(MAP["layout"]["knobs"], MAP["layout"]["pads"])
            save_map()
        S["last"] = (time.time(), f"Correspondances adaptées au programme {p} du MPK mini")
        return {"ok": True}
    if act == "write":
        d = MIDI.read_prog(p)
        bk = read_backup()
        if str(p) not in bk:                                     # l'original, une seule fois
            bk[str(p)] = d
            tmp = BACKUP_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(bk, f)
            os.replace(tmp, BACKUP_FILE)
        new = MIDI.write_prog(p, mpk_preset(d))
        with LOCK:
            MAP["layout"] = mpk_layout(new)
            MAP["layout"]["source"] = f"préréglage AudioPiTx (programme {p} du MPK mini)"
            MAP["mapping"] = layout_mapping(MAP["layout"]["knobs"], MAP["layout"]["pads"])
            save_map()
        S["last"] = (time.time(), f"Préréglage AudioPiTx écrit dans le programme {p} du MPK mini")
        ap.log(f"Préréglage AudioPiTx écrit dans le programme {p} (original sauvegardé)")
        return {"ok": True}
    if act == "restore":
        bk = read_backup()
        if str(p) not in bk:
            raise ValueError(f"pas de sauvegarde du programme {p}")
        back = MIDI.write_prog(p, bk[str(p)])
        with LOCK:
            if MAP["layout"].get("source", "").endswith(f"(programme {p} du MPK mini)"):   # suivait le préréglage
                MAP["layout"] = mpk_layout(back)
                MAP["mapping"] = layout_mapping(MAP["layout"]["knobs"], MAP["layout"]["pads"])
                save_map()
        S["last"] = (time.time(), f"Programme {p} du MPK mini remis comme avant")
        ap.log(f"Programme {p} du MPK mini restauré")
        return {"ok": True}
    raise ValueError("action inconnue")


class Page(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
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
                    return self.send(200, f.read(), "text/html")
            except OSError:
                return self.send(500, b"page absente", "text/plain")
        if path == "/api/state":
            return self.send(200, state_json())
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
            if body.get("action") in ("read", "adapt", "write", "restore"):
                if S["busy"]:
                    return self.send(409, {"error": "une opération sur le MPK mini est en cours"})
                S["busy"] = body["action"]
                try:
                    return self.send(200, do_action(body))
                finally:
                    S["busy"] = ""
            return self.send(200, do_action(body))
        except (ValueError, OSError) as e:
            return self.send(400, {"error": str(e)})


def serve():
    try:
        srv = ThreadingHTTPServer(("0.0.0.0", WEB_PORT), Page)
    except OSError as e:
        ap.log(f"Page de configuration impossible sur le port {WEB_PORT} : {e}")
        return
    srv.daemon_threads = True
    srv.serve_forever()


def main():
    load_map()
    ap.log(f"Contrôleur : {DEVICE}, boutons rotatifs en mode {'rattrapage' if PICKUP else 'direct'}, "
           f"{len(MAP['mapping'])} commandes associées, page sur le port {WEB_PORT}")
    threading.Thread(target=MIDI.run, daemon=True).start()
    threading.Thread(target=eq_flusher, daemon=True).start()
    threading.Thread(target=serve, daemon=True).start()
    while not ap.stopping.wait(2):
        rec_refresh()
        if S["error"].startswith("égaliseur illisible"):          # réessaie : l'erreur s'efface d'elle-même
            eq_now()
        with LOCK:
            n = len(MAP["mapping"])
        items = {"Contrôleur": S["device"] or "aucun",
                 "Commandes associées": n}
        if S["model"]:
            items["Modèle"] = S["model"]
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
            text, ok = "Aucun contrôleur MIDI : brancher un MPK mini (ou un autre contrôleur USB)", None
        ap.status(text, ok, data={"connected": bool(S["device"])}, **items)


if __name__ == "__main__":
    main()
