"""Sampler : 64 pads et un séquenceur dans l'esprit de la MPC1000, joués depuis sa page (port 8947) ou aux pads d'un contrôleur
MIDI USB (Akai MPK mini…).

Le son et le compte du temps sont dans le moteur audio (sampler.h, dans ce dossier) : un plugin ne peut pas en ajouter lui-même,
et une minuterie Python ne tiendrait pas le tempo. Ici : les programmes, les pads, l'enregistrement, le MIDI et la page. Le moteur
lit trois fichiers de RUN_DIR : « voice » (horloge et frappes, à chaque période), « song » (pads et événements) et « bank » (les
sons). Sans signe de vie pendant 1,5 s, il s'arrête.

Les sons viennent de kit.py, qui les calcule : une seule fois, au premier démarrage, puis gardés dans STATE_DIR/kit.bank.

Horloge : la même que celle de la Beat88 et de la Bass33 (instant « start » du pas « pas », en doubles croches, et tempo), écrite AHEAD
ns à l'avance. Un changement de tempo est un nouveau repère au pas suivant ; un changement de programme, à la mesure suivante.

Synchro (réglage « sync ») : les instruments à séquenceur qui l'ont en service partagent leur tempo et leur mesure (ap.Tempo).

Une frappe enregistrée est gardée telle que jouée, au 96e de noire près. Quantification et balancement s'appliquent à la lecture : on
peut en changer après coup sans rien perdre.

Seize programmes : chacun a son nom, ses réglages, ses 64 pads et sa séquence. Ce qu'on y change est gardé tout de suite.

RUN_DIR/keys.sock (Unix, datagrammes) reçoit du plugin MIDI et de la page web d'AudioPiTx :
    m + octets MIDI          message du contrôleur
    j + JSON                 commande de la page (voir command())
    h                        le tempo commun a changé (voir ap.Tempo)
RUN_DIR/state.json : l'état complet, pour la carte de la console et le plugin MIDI.
"""
import gc, glob, json, math, os, re, select, socket, struct, threading, time, zlib
from http.server import BaseHTTPRequestHandler
import audiopitx_plugin as ap
import kit

DEVICE = (ap.setting("DEVICE", "auto") or "auto").strip()
CHANNEL = ap.setting("CHANNEL", "10")
WEB_PORT = ap.setting("WEB_PORT", 8947, int)
HERE = os.path.dirname(os.path.abspath(__file__))
SAVE_FILE = os.path.join(ap.STATE_DIR, "sampler.json")
KIT_FILE = os.path.join(ap.STATE_DIR, "kit.bank")
VOICE = os.path.join(ap.RUN_DIR, "voice")
SONG = os.path.join(ap.RUN_DIR, "song")
BANK = os.path.join(ap.RUN_DIR, "bank")
STATE = os.path.join(ap.RUN_DIR, "state.json")
SOCK = os.path.join(ap.RUN_DIR, "keys.sock")
RUNS = os.path.dirname(ap.RUN_DIR.rstrip("/\\"))
MIDI_RUN = os.environ.get("AUDIOPITX_MIDI_RUN") or os.path.join(RUNS, "audiopitx-plugin-midi")
OTHERS = {"synth": "le synthé", "bass33": "la Bass33", "beat88": "la Beat88"}      # ils lisent eux aussi le contrôleur sans le plugin MIDI

# ------------------------------------------------------------------ réglages : mêmes bornes que sampler.h et panneau.js
NPROG, NPAD, NEVENT, BAR = 16, 64, 512, 384              # BAR : 96es de noire dans une mesure à quatre temps
FRAMES = 4 << 20                                         # trames d'un son, au plus
QUANTS = (0, 12, 16, 24, 32, 48)                         # 96es : libre, triples croches, doubles en triolet, doubles, croches en triolet, croches
# clé -> (minimum, maximum, pas, valeur de départ)
PARAMS = {
    "level": (-60, -3, .5, -12), "keep": (0, 1, 1, 0), "sync": (0, 1, 1, 0),                    # communs aux programmes ; sync : tempo et mesure
    "tempo": (30, 300, .5, 90), "swing": (50, 75, 1, 50), "quant": (0, 48, 1, 24), "bars": (1, 4, 1, 2),
}
GLOBAL = ("level", "keep", "sync")
PATCH = [k for k in PARAMS if k not in GLOBAL]
# Pad : son de la banque (-1 : aucun), volume, demi-tons, tenu, groupe ; début, fin (0 : celle du son) et retour de boucle (-1 : aucune) en trames
PAD = {"sound": (-1, 127, 1, -1), "vol": (0, 100, 1, 80), "tune": (-24, 24, .1, 0), "hold": (0, 1, 1, 0), "group": (0, 16, 1, 0),
       "start": (0, FRAMES, 1, 0), "end": (0, FRAMES, 1, 0), "loop": (-1, FRAMES, 1, -1)}
PK = {k: i for i, k in enumerate(PAD)}
CTRL = {"level": PARAMS["level"], "tempo": PARAMS["tempo"], "swing": PARAMS["swing"], "pvol": PAD["vol"], "ptune": PAD["tune"]}      # réglables par un bouton MIDI
CC_DEFAULT = {"pvol": 70, "ptune": 71, "swing": 72, "tempo": 73, "level": 77}                   # pvol, ptune : le pad choisi
NOTE = 36                                                # note du premier pad ; les 64 se suivent (36 à 99)


def number(v):
    return not isinstance(v, bool) and isinstance(v, (int, float)) and -1e300 < v < 1e300      # sans calcul : un entier de 400 chiffres aussi est refusé


def whole(v, lo, hi, what="valeur invalide"):
    if type(v) is not int or not lo <= v <= hi:
        raise ValueError(what)
    return v


def bound(k, v, spec):
    """Valeur bornée et au pas ; ValueError si ce n'en est pas une."""
    if k not in spec or not number(v):
        raise ValueError(f"réglage invalide : {str(k)[:20]}")
    lo, hi, step, _ = spec[k]
    v = round(round(min(hi, max(lo, v)) / step) * step, 3)
    return int(v) if v == int(v) else v


def clean(k, v):
    v = bound(k, v, PARAMS)
    return min(QUANTS, key=lambda q: abs(q - v)) if k == "quant" else v


def clean_event(e):
    t, p, vel, n = e
    return [whole(t, 0, 4 * BAR - 1), whole(p, 0, NPAD - 1), whole(vel, 1, 127), whole(n, 1, 4 * BAR)]


# ------------------------------------------------------------------ programmes d'usine
KEYS = [k for k, _, _ in kit.recipes()]
NAMES = [n for _, n, _ in kit.recipes()]
LAYOUT = ("kick1 kick2 snare1 snare2 rim clap hat pedal open crash ride tom1 tom2 tom3 shaker tamb "      # banque A
          "bell conga1 conga2 claves snap scratch sub bass piano strings stab chime pluck rise loop").split()      # banque B
VOL = {"kick1": 95, "kick2": 95, "snare1": 85, "snare2": 85, "hat": 55, "pedal": 50, "open": 50, "crash": 55, "ride": 50, "shaker": 50, "tamb": 45, "rim": 65,
       "claves": 55, "strings": 55, "chime": 45, "stab": 65}
HELD = {"bass": kit.BASS * 32, "strings": 12000}         # sons tenus, et le retour de leur boucle (voir kit.py)


def pad(key, **kw):
    d = {k: p[3] for k, p in PAD.items()}
    d.update(sound=KEYS.index(key), vol=VOL.get(key, 80), group=1 if key in ("hat", "pedal", "open") else 0)
    if key in HELD:
        d.update(hold=1, loop=HELD[key])
    return list({**d, **kw}.values())


EMPTY = [p[3] for p in PAD.values()]
KIT = [pad(k) for k in LAYOUT] + [EMPTY] \
    + [pad("loop", start=i * 16000, end=(i + 1) * 16000, group=2) for i in range(16)] \
    + [pad("bass", tune=i, group=3, vol=70) for i in range(16)]                                 # banque C : la boucle en tranches ; D : la basse par demi-tons


def _p(name, tempo=90, rows=None, notes=(), step=24, **kw):
    """Programme d'usine. rows : {son ou numéro de pad: forces de 1 à 9, une par pas ; répété jusqu'au bout} ; notes : (pas, pad, durée en pas, force)."""
    v = {k: {"tempo": tempo, **kw}.get(k, PARAMS[k][3]) for k in PATCH}
    n, ev = v["bars"] * BAR // step, [[s * step, p, f * 14, d * step] for s, p, d, f in notes]
    for k, s in (rows or {}).items():
        s = s.replace(" ", "")
        ev += [[i * step, k if isinstance(k, int) else LAYOUT.index(k), int(s[i % len(s)]) * 14, step] for i in range(n) if s[i % len(s)] != "."]
    return {"name": name, "values": v, "pads": KIT, "events": sorted(ev)}


C, D = 32, 48                                            # premiers pads des banques C et D
FACTORY = [
    _p("Boom bap", 90, {"kick1": "9..5 .... ..8. .... 9..5 .... .78. ...4", "snare1": ".... 9... .... 9... .... 9... .... 9..3", "hat": "8.5. 8.5. 8.5. 8.54 8.5. 8.5. 8.5. 8...",
                        "open": ".... .... .... .... .... .... .... ..7."},
       [(0, D, 3, 8), (6, D, 2, 6), (10, D + 3, 3, 7), (16, D, 3, 8), (22, D + 7, 2, 6), (26, D + 5, 4, 7), (0, 26, 2, 5), (14, 26, 2, 4)], swing=58),
    _p("Boucle découpée", 96, {C + i: "".join("9" if o == i else "." for x in (0, 1, 2, 3, 0, 1, 10, 3, 8, 8, 2, 11, 12, 5, 14, 15) for o in (x, -1)) for i in range(16)},
       [(0, D, 6, 8), (12, D + 10, 3, 6), (16, D + 8, 6, 8), (28, D + 7, 3, 6)]),
    _p("Trap", 140, {"kick2": "9....... ....7... ........ ........ ..8..... ........ ........ ........", "clap": "........ ........ 9....... ........", "hat": "7.5.7.5. 7.5.7.5. 7.5.7.5. 78787.5. 7.5.7.5. 7.5.7.5. 7.5.7.5. 5.678987",
                     "sub": "9....... ....7... ........ ....6... ..8..... ........ ........ ........"}, step=12, quant=12),
    _p("House", 124, {"kick1": "9...", "clap": ".... 8...", "open": "..7.", "hat": "6.3.", "shaker": "4342"},
       [(2, 26, 1, 6), (7, 26, 1, 5), (18, 26, 1, 6), (23, 26, 1, 5), (28, 26, 1, 6), *((i * 4 + 2, D + (0 if i < 4 else 3), 2, 7) for i in range(8))]),
    _p("Dub", 72, {"kick1": ".... .... 9... ....", "rim": ".... .... 8... ....", "hat": "7.45 7.4.", "pedal": ".... ..5."},
       [(4, 26, 1, 7), (12, 26, 1, 6), (20, 26, 1, 7), (28, 26, 1, 6), (0, D, 3, 9), (6, D, 2, 7), (16, D + 10, 3, 9), (22, D + 7, 2, 7)], swing=60),
    _p("Funk", 104, {"kick1": "9.6. ..7. ..9. .5..", "snare1": ".... 9..3 .3.. 9..3", "hat": "8486 8486", "tamb": ".... 6... .... 6...", "conga1": "..5. ...5 .... ..5.", "conga2": "...5 .... .6.5 ...."},
       [(0, D, 1, 9), (3, D, 1, 6), (6, D + 10, 1, 7), (7, D, 1, 7), (10, D + 3, 2, 8), (14, D + 5, 1, 7), (16, D, 1, 9), (19, D, 1, 6), (22, D + 10, 1, 7), (26, D + 7, 2, 8), (30, D + 3, 1, 7)]),
    _p("Jazz lent", 84, {"ride": "8... 7.5. 8... 7.5.", "pedal": ".... 6... .... 6...", "kick2": "6... .... ..4. ....", "rim": ".... .... .... ..5."},
       [(0, 24, 4, 6), (10, 24, 4, 5), (16, 24, 4, 6), (26, 28, 4, 5), (0, D, 4, 7), (4, D + 3, 4, 6), (8, D + 7, 4, 7), (12, D + 10, 4, 6), (16, D + 8, 4, 7), (20, D + 7, 4, 6), (24, D + 5, 4, 7), (28, D + 2, 4, 6)], swing=66),
    _p("Nappe", 76, {"kick2": "7... .... .... ....", "snap": ".... .... 6... ....", "shaker": "3.4. 3.42"},
       [(0, 25, 60, 7), (0, D, 14, 7), (16, D + 8, 14, 7), (32, D + 5, 14, 7), (48, D + 7, 14, 7), (6, 27, 8, 5), (38, 27, 8, 4), (52, 29, 12, 5)], bars=4),
    *(_p("Vide") for _ in range(8)),
]


def copy(p):
    return {"name": p["name"], "values": dict(p["values"]), "pads": [list(x) for x in p["pads"]], "events": [list(e) for e in p["events"]]}


def stock(n=None):
    return [copy(p) for p in FACTORY] if n is None else copy(FACTORY[n - 1])


# ------------------------------------------------------------------ état
LOCK = threading.RLock()
SAVING = threading.Lock()                                # un enregistrement à la fois
UNSAVED = [""]                                           # l'erreur affichée quand il a échoué
V = {k: p[3] for k, p in PARAMS.items()}                 # réglages en cours : ceux du programme choisi, et les communs
PROGS = []                                               # [{"name", "values", "pads": 64 listes dans l'ordre de PAD, "events": [[96e, pad, force, durée]]}]
CC = dict(CC_DEFAULT)
S = {"prog": 1, "sel": 0, "device": None, "error": "", "learn": None, "engine": "", "hint": "", "dirty": 0.0, "last": "", "rec": False, "fwd": None,
     "busy": None, "taps": [], "undo": None, "kit": 0.0, "rev": 1}
SOUNDS = {"id": 0, "len": [], "peaks": []}               # la banque prête : numéro (0 : pas encore), longueur et contour de chaque son
OUT = {"seq": 0, "nhit": 0, "hit": [0] * 16}
DOWN = {}                                                # pads enfoncés : {pad: relâché d'office à cet instant, ou None (MIDI)}
TAKES = {}                                               # notes tenues en cours d'enregistrement : {pad: (instant, 96e, force, programme)}
CHANGED = threading.Event()                              # état à republier


def kept():
    """Le tempo ne suit pas les programmes : gardé, ou commun à plusieurs instruments."""
    return V["keep"] or V["sync"]


def cur():
    return PROGS[S["prog"] - 1]


def load():
    PROGS[:] = stock()
    try:
        with open(SAVE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        for i, p in enumerate(d["progs"][:NPROG]):
            if len(p["pads"]) != NPAD or len(p["events"]) > NEVENT or any(len(x) != len(PAD) for x in p["pads"]):
                raise ValueError("programme incomplet")
            PROGS[i] = {"name": str(p["name"])[:24], "values": {k: clean(k, p["values"].get(k, PARAMS[k][3])) for k in PATCH},
                        "pads": [[bound(k, v, PAD) for k, v in zip(PAD, x)] for x in p["pads"]], "events": sorted(clean_event(e) for e in p["events"])}
        for k in (*GLOBAL, "tempo"):
            V[k] = clean(k, d["v"].get(k, PARAMS[k][3]))
        S["prog"] = d["prog"] if type(d["prog"]) is int and 1 <= d["prog"] <= NPROG else 1
        S["sel"] = d["sel"] if type(d["sel"]) is int and 0 <= d["sel"] < NPAD else 0
        CC.clear()
        CC.update({k: int(n) for k, n in d["cc"].items() if k in CTRL and 0 <= int(n) <= 127})
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError) as e:
        ap.log("Réglages illisibles, repris en partie :", e)
        CC.update({} if CC else CC_DEFAULT)
    tempo = V["tempo"]
    V.update(cur()["values"])
    if kept():
        V["tempo"] = tempo
    SEQ.show()


def save():
    with SAVING:                                         # jamais appelé avec LOCK : une frappe n'attend pas la carte SD
        write_file()


def write_file():
    with LOCK:
        S["dirty"] = 0.0
        d = {"v": {k: V[k] for k in (*GLOBAL, "tempo")}, "prog": S["prog"], "sel": S["sel"], "progs": [copy(p) for p in PROGS], "cc": dict(CC)}
    txt = json.dumps(d, ensure_ascii=False, separators=(",", ":"))                              # hors du verrou : long sur un Pi
    try:
        with open(SAVE_FILE, encoding="utf-8") as f:
            if f.read() == txt:                          # inchangé : carte SD ménagée
                return saved()
    except (OSError, ValueError):
        pass
    try:
        replace(SAVE_FILE, txt.encode())
        saved()
    except OSError as e:
        S["error"] = UNSAVED[0] = f"réglages non enregistrés : {e.strerror or e}"
        ap.log("Réglages non enregistrés :", e)


def saved():
    if UNSAVED[0] and S["error"] == UNSAVED[0]:          # une autre erreur, plus récente, reste affichée
        S["error"] = ""
    UNSAVED[0] = ""


def replace(path, data):
    """Fichier complet dès qu'il a son nom."""
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)


def touched(heavy=True):
    """Quelque chose a changé ; heavy : les pads ou la séquence, que la page ne redemande que s'ils ont changé."""
    S["rev"] += heavy
    S["dirty"] = S["dirty"] or time.monotonic()
    CHANGED.set()


# ------------------------------------------------------------------ séquenceur : repères donnés au moteur
class Sequencer:
    """Le compte du temps est dans le moteur ; ici, le repère qu'on lui donne et la position qu'on en déduit (recalée sur son relevé),
    pour les voyants, l'enregistrement et le début de la mesure suivante. Positions en doubles croches, comme sur la Beat88."""
    AHEAD = 40_000_000                                   # ns : le moteur l'a lu avant l'échéance

    def __init__(self):
        self.run, self.start, self.pas, self.tempo, self.pat0 = 0, 0, 0, 120.0, 0                # donnés au moteur
        self.pat = int.from_bytes(os.urandom(4), "little")                                      # au hasard : jamais celui d'avant un redémarrage
        self.ref = (0, 0.0, 120.0)                       # suivi : instant, position, tempo
        self.shape = {"pat": self.pat, "pat0": 0, "len": BAR, "prog": 1}                        # séquence qui joue
        self.wait = None                                 # (instant, position, tempo, séquence) : repère à venir

    def want(self, pat0):
        """Séquence demandée par les réglages en cours."""
        return {"pat": self.pat, "pat0": pat0, "len": V["bars"] * BAR, "prog": S["prog"]}

    def follow(self, now):
        if self.wait and now >= self.wait[0]:
            self.ref, self.shape, self.wait = self.wait[:3], self.wait[3], None

    def at(self, now):
        t, pos, tempo = self.ref
        return pos + (now - t) * tempo / 15e9

    def when(self, pos):
        t, p, tempo = self.ref
        return round(t + (pos - p) * 15e9 / tempo)

    def anchor(self, start, pas, shape):
        self.start, self.pas, self.tempo, self.pat0 = start, pas, float(V["tempo"]), shape["pat0"]
        self.wait = start, pas, self.tempo, shape

    def play(self, on):
        now = time.monotonic_ns()
        self.run, self.wait = int(on), None
        TAKES.clear()
        if on:
            at = now + self.AHEAD
            if V["sync"]:
                at, bpm = SYNC.start(V["tempo"], now)
                V["tempo"] = clean("tempo", bpm)
            self.anchor(at, 0, self.want(0))
            self.ref, self.shape, self.wait = self.wait[:3], self.wait[3], None
        else:
            S["rec"] = False
            SYNC.stop()
            self.show()

    def show(self):
        """À l'arrêt : la séquence choisie est tout de suite celle qui joue."""
        if not self.run:
            self.pat0, self.tempo, self.shape = 0, float(V["tempo"]), self.want(0)

    def changed(self, pattern=False):
        """Après un changement de tempo, ou de programme : nouveau repère."""
        if pattern:
            self.pat = self.pat + 1 & 0xFFFFFFFF
        now = time.monotonic_ns()
        if V["sync"] and not pattern:                    # pour tous les instruments : move() donne le repère
            V["tempo"] = clean("tempo", SYNC.set(V["tempo"], now))
            return self.show()
        if not self.run:
            return self.show()
        self.follow(now)
        if self.wait and not pattern:                    # repère déjà en route : même instant, nouveau tempo
            return self.anchor(self.wait[0], self.wait[1], self.wait[3])
        soon, sh, when = self.at(max(now + self.AHEAD, self.ref[0])), self.shape, self.when
        if V["sync"]:                                    # mesure commune, même si un nouveau tempo attend son pas
            pas = max(0, SYNC.bar(now + self.AHEAD) - SYNC.base)
            sh, when = self.want(pas), lambda n: SYNC.when(n + SYNC.base)
        elif pattern:                                    # début de la mesure suivante
            pas = sh["pat0"] + math.ceil((soon - sh["pat0"]) / 16 - 1e-6) * 16
            sh = self.want(pas)
        else:
            pas = math.ceil(soon - 1e-6)
        self.anchor(when(pas), pas, sh)

    def move(self, start, pas, bpm):
        """Tempo commun changé, ici ou sur un autre instrument : le repère de tous."""
        now = time.monotonic_ns()
        V["tempo"] = clean("tempo", bpm)
        touched(heavy=False)
        if not self.run:
            return self.show()
        self.follow(now)
        if self.wait and self.wait[3]["pat"] != self.shape["pat"]:         # séquence en attente : même pas, à son nouvel instant
            p, sh = self.wait[1], self.wait[3]
            return self.anchor(round(start + (p - pas) * 15e9 / bpm), p, sh)
        early = now < self.ref[0]
        self.anchor(start, pas, self.shape)
        if early:                                        # pas encore parti
            self.ref, self.wait = self.wait[:3], None

    def jump(self, t, bpm):
        """Mesure des autres instruments : la séquence reprend du début à cet instant. Renvoie le pas donné à cet instant."""
        now = time.monotonic_ns()
        self.follow(now)
        V["tempo"] = clean("tempo", bpm)
        self.pat = self.pat + 1 & 0xFFFFFFFF
        pas = max(0, math.ceil(self.at(max(t, self.ref[0]))), self.wait[1] if self.wait else 0)
        self.anchor(t, pas, self.want(pas))
        touched(heavy=False)
        return pas

    def clock(self, now):
        """Pour SYNC.join : repère, position relevée, début de la séquence."""
        if not self.run:
            return None
        self.follow(now)
        sh = self.wait[3] if self.wait else self.shape
        return self.start, self.pas, None if self.wait or self.ref[0] < self.start else self.ref[:2], sh["pat0"]

    def reshape(self):
        """Nombre de mesures retouché pendant que ça joue : le moteur le prend aussitôt."""
        (self.wait[3] if self.wait else self.shape).update(len=V["bars"] * BAR)
        self.show()

    def tick(self, now):
        """Position dans la séquence qui joue, en 96es de noire, ou None. Juste avant le départ : la fin, donc le début une fois quantifié."""
        if not self.run or now < self.ref[0] - 150e6:    # en synchro, la mesure des autres peut être loin
            return None
        return (self.at(now) - self.shape["pat0"]) * 24 % self.shape["len"]

    def sync(self, lv):
        """Relevé du moteur : [voix, position ou -1, séquence, instant, son début, banque]. Sa carte son n'a pas l'heure du Pi."""
        x = lv.get("sampler") if isinstance(lv, dict) else None
        if not isinstance(x, list) or len(x) < 5 or not all(number(v) for v in x):
            return
        now = time.monotonic_ns()
        self.follow(now)
        if self.run and x[1] >= 0 and x[2] == self.shape["pat"] and self.ref[0] < x[3] <= now and abs(self.at(x[3]) - x[1]) < 2:
            self.ref = int(x[3]), float(x[1]), self.ref[2]
            if not self.wait:
                SYNC.mark(*self.ref[:2])


SEQ = Sequencer()
SYNC = ap.Tempo(SEQ.move, SEQ.jump)


def grid(q):
    return q or 24                                       # libre : la grille montre des doubles croches


def place(t, v):
    """Instant joué d'un événement enregistré à t : quantifié, puis balancé (croches et doubles croches, une sur deux retardée)."""
    q = v["quant"]
    if not q:
        return t
    k = (2 * t + q) // (2 * q) % (v["bars"] * BAR // q)
    return k * q + (round((v["swing"] - 50) * q / 50) if k & 1 and q in (24, 48) else 0)


def render(p):
    """[(instant, pad, force, durée)] donnés au moteur : dans l'ordre, un seul par pad et par instant (le plus fort)."""
    v, out = p["values"], {}
    for t, n, vel, d in p["events"]:
        if t < v["bars"] * BAR:
            k = place(t, v), n
            if k not in out or out[k][0] < vel:
                out[k] = vel, d
    return [(t, n, vel, d) for (t, n), (vel, d) in sorted(out.items())][:NEVENT]


class Output:
    """Ce que lit le moteur : voice (smp_msg_t de sampler.h), écrit d'un seul appel, et song (smp_songf_t), remplacé en entier quand il
    change. Les sommes de contrôle écartent une lecture au milieu d'une écriture."""
    FMT, MAGIC = "<IIqqIIIIIII16IffI", 0x31504D53
    HEAD, SONG_MAGIC = "<5I", 0x31534D53

    def __init__(self):
        self.fd, self.last, self.song = None, None, int.from_bytes(os.urandom(4), "little")

    def body(self):
        ev = render(cur())
        d = struct.pack("<3I", SEQ.pat, V["bars"] * BAR, len(ev))
        for x in cur()["pads"]:
            snd, vol, tune, hold, group, start, end, loop = x
            d += struct.pack("<6I2f", 0xFFFFFFFF if snd < 0 else snd, start, end, 0xFFFFFFFF if loop < 0 else loop, hold, group, vol, tune)
        return d + b"".join(struct.pack("<HBBHH", *e, 0) for e in ev) + bytes(8 * (NEVENT - len(ev)))

    def write_song(self):
        d = self.body()
        if d == self.last:
            return
        n = self.song + 1 & 0xFFFFFFFF or 1              # jamais 0 : « rien » pour le moteur
        d2 = struct.pack("<2I", self.SONG_MAGIC, n) + d
        replace(SONG, d2 + struct.pack("<I", zlib.crc32(d2)))
        self.song, self.last = n, d

    def block(self):
        OUT["seq"] = OUT["seq"] + 1 & 0xFFFFFFFF
        d = struct.pack(self.FMT[:-1], self.MAGIC, OUT["seq"], time.monotonic_ns(), SEQ.start, SEQ.run, SEQ.pas & 0xFFFFFFFF, SEQ.pat, SEQ.pat0 & 0xFFFFFFFF,
                        self.song, SOUNDS["id"], OUT["nhit"], *OUT["hit"], SEQ.tempo, V["level"])
        return d + struct.pack("<I", zlib.crc32(d))

    def write(self, song=False):
        """song : les pads ou la séquence ont changé ; song d'abord, voice l'annonce ensuite."""
        with LOCK:
            try:
                if song or self.last is None:
                    self.write_song()
                d = self.block()
                if self.fd is None:                      # complet dès qu'il a son nom
                    self.fd = os.open(VOICE + ".tmp", os.O_RDWR | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o644)
                    os.write(self.fd, d)
                    try:
                        os.replace(VOICE + ".tmp", VOICE)
                    except PermissionError:              # Windows (essais) : fichier ouvert
                        pass
                elif hasattr(os, "pwrite"):
                    os.pwrite(self.fd, d, 0)
                else:
                    os.lseek(self.fd, 0, 0)
                    os.write(self.fd, d)
            except OSError as e:
                S["error"] = f"séquence non transmise au moteur : {e.strerror or e}"


ENGINE = Output()


# ------------------------------------------------------------------ sons
def prepare():
    """La banque du kit : gardée d'un démarrage à l'autre, refaite si elle manque, si elle est abîmée ou si le kit a changé."""
    kit.gentle(pause)
    try:
        try:
            with open(KIT_FILE, "rb") as f:
                bank = f.read(kit.BYTES_MAX + 1)
        except OSError:
            bank = b""
        if not kit.check(bank):
            ap.log("Kit d'usine : fabrication des sons")
            t = time.monotonic()
            bank, _ = kit.build(progress)
            ap.log(f"Kit d'usine : prêt en {time.monotonic() - t:.0f} s")
            try:
                replace(KIT_FILE, bank)
            except OSError as e:                         # il sera refait la prochaine fois
                ap.log("Kit d'usine non gardé :", e)
        replace(BANK, bank)
        n, peaks = kit.outline(bank)
        with LOCK:
            if ap.stopping.is_set():                     # l'arrêt a déjà rendu la banque
                return
            SOUNDS.update(id=kit.check(bank), len=n, peaks=peaks)
            S["kit"] = 1.0
            S["rev"] += 1
            ENGINE.write()
        CHANGED.set()
    except (OSError, ValueError, MemoryError) as e:
        S["error"] = f"sons du kit impossibles à préparer : {e}"
        ap.log("Kit d'usine :", e)


def pause(sec):
    """Entre deux morceaux de calcul : les frappes, la page web et les autres plugins passent."""
    if ap.stopping.wait(sec):
        raise SystemExit                                 # ce fil seulement


def progress(part):
    pause(0)
    S["kit"] = min(.99, part)
    CHANGED.set()


# ------------------------------------------------------------------ jeu en direct et enregistrement
def hit(n, vel, limit=None):
    """Pad frappé, ou relâché (force 0). limit : au plus ce temps tenu, pour une page qui perdrait la liaison.
    Toute frappe est suivie de son relâchement, même pour un son joué une fois : le moteur seul sait si celui qui sonne est tenu. Il joue
    encore l'ancien programme jusqu'à la mesure suivante."""
    with LOCK:
        if not vel and n not in DOWN:
            return
        OUT["hit"][OUT["nhit"] % 16] = n | vel << 8
        OUT["nhit"] = OUT["nhit"] + 1 & 0xFFFFFFFF
        DOWN.pop(n, None)
        if vel:
            DOWN[n] = limit and time.monotonic() + limit
        ENGINE.write()
        if S["rec"]:
            record(n, vel)
        CHANGED.set()


def let_go():
    """Le contrôleur n'est plus là : ses pads enfoncés ne seront jamais relâchés. Ceux de la page gardent leur limite."""
    with LOCK:
        for n in [n for n, t in DOWN.items() if t is None]:
            hit(n, 0)


def record(n, vel):
    now = time.monotonic_ns()
    SEQ.follow(now)
    x = SEQ.tick(now)
    if x is None or SEQ.shape["prog"] != S["prog"]:      # le programme choisi ne joue pas encore
        return
    if vel:
        t = int(x + .5) % SEQ.shape["len"]
        if cur()["pads"][n][PK["hold"]]:
            TAKES[n] = now, t, vel, S["prog"]            # durée connue au relâchement
        else:
            insert(S["prog"], [t, n, vel, grid(V["quant"])], x)
    elif n in TAKES:
        t0, t, vel, prog = TAKES.pop(n)
        if prog == S["prog"]:
            insert(prog, [t, n, vel, min(SEQ.shape["len"], max(1, round((now - t0) * SEQ.ref[2] * 24 / 15e9)))], x)


def insert(prog, e, x):
    """Inscrit la frappe une fois son instant passé : en avance, elle serait jouée deux fois."""
    v = PROGS[prog - 1]["values"]
    size = v["bars"] * BAR
    late = (place(e[0], v) - x + size / 2) % size - size / 2

    def write():
        with LOCK:
            ev = PROGS[prog - 1]["events"]
            if e in ev:
                return
            if len(ev) >= NEVENT:
                S["last"] = f"Séquence pleine : {NEVENT} frappes"
                return CHANGED.set()
            ev.append(e)
            ev.sort()
            if prog == S["prog"]:
                ENGINE.write(song=True)
            touched()
    if late > -1:
        t = threading.Timer((late + 6) * 60 / (96 * SEQ.ref[2]), write)
        t.daemon = True
        t.start()
    else:
        write()


# ------------------------------------------------------------------ commandes : page, console, plugin MIDI
def mark(n=None):
    """Avant ce qui efface ou remplace : le programme est gardé pour « Annuler »."""
    n = n or S["prog"]
    S["undo"] = n, copy(PROGS[n - 1])


def swap(p, what):
    """Le programme en cours remplacé en entier."""
    old = V["bars"]
    PROGS[S["prog"] - 1] = p
    V.update({k: v for k, v in p["values"].items() if not (k == "tempo" and kept())})
    if V["bars"] != old:
        SEQ.reshape()
    SEQ.changed()
    TAKES.clear()
    S["last"] = what


def link(on):
    """Synchro mise ou coupée."""
    now = time.monotonic_ns()
    if on:
        SYNC.join(V["tempo"], now, SEQ.clock(now))
    else:
        SYNC.leave()
    S["last"] = "Synchro coupée" if not on else "Synchro : avec les autres instruments" if SYNC.others else "Synchro : aucun autre instrument pour l'instant"


def put(patch):
    with LOCK:
        new = {k: v for k, v in ((k, clean(k, v)) for k, v in patch.items()) if V[k] != v}
        if not new:
            return
        V.update(new)
        if "sync" in new:
            link(new["sync"])
        cur()["values"].update({k: v for k, v in new.items() if k in PATCH and not (k == "tempo" and kept())})
        if "bars" in new:
            SEQ.reshape()
        if "tempo" in new:
            SEQ.changed()
        ENGINE.write(song=True)
        touched(heavy=False)


def put_pad(n, patch):
    if not isinstance(patch, dict):
        raise ValueError("réglages invalides")
    new = {PK[k]: bound(k, v, PAD) for k, v in patch.items() if k in PAD or bound(k, v, PAD)}
    with LOCK:
        p = cur()["pads"][n]
        if "sound" in patch and new[0] != p[0]:          # autre son : ses propres bornes ; tenu et en boucle s'il est fait pour
            own = pad(KEYS[new[0]]) if 0 <= new[0] < len(KEYS) else EMPTY
            for k in ("start", "end", "loop", "hold"):
                p[PK[k]] = own[PK[k]]
        for i, v in new.items():
            p[i] = v
        ENGINE.write(song=True)
        touched()


def program(n):
    """Choisit un programme : tout de suite à l'arrêt, à la mesure suivante quand ça joue."""
    whole(n, 1, NPROG, f"programme : 1 à {NPROG}")
    with LOCK:
        S["last"] = f"Programme {n} : {PROGS[n - 1]['name']}"
        if n == S["prog"]:
            return
        S["prog"] = n
        V.update({k: v for k, v in PROGS[n - 1]["values"].items() if not (k == "tempo" and kept())})
        TAKES.clear()
        SEQ.changed(pattern=True)
        ENGINE.write(song=True)
        touched()


def edit(what, n):
    """Programme choisi, en entier ou en partie."""
    with LOCK:
        p = cur()
        if what == "clear":
            mark()
            p["events"].clear()
            S["last"] = "Séquence vidée"
        elif what == "erase":                            # un pad, dans toute la séquence
            whole(n, 0, NPAD - 1, "pad inconnu")
            mark()
            p["events"][:] = [e for e in p["events"] if e[1] != n]
            S["last"] = "Pad retiré de la séquence"
        elif what == "double":
            b = V["bars"]
            ev = [e for e in p["events"] if e[0] < b * BAR]
            if b > 2 or len(ev) * 2 > NEVENT:
                raise ValueError("séquence trop longue pour être doublée")
            mark()
            p["events"][:] = sorted(ev + [[t + b * BAR, *r] for t, *r in ev])
            put({"bars": b * 2})
            S["last"] = "Séquence doublée"
        elif what == "undo":
            if not S["undo"] or S["undo"][0] != S["prog"]:
                raise ValueError("rien à annuler dans ce programme")
            back = S["undo"][1]
            mark()                                       # un second appui rétablit
            swap(back, "Annulé")
        elif what == "copy":
            whole(n, 1, NPROG, f"programme : 1 à {NPROG}")
            if n != S["prog"]:
                mark(n)
                PROGS[n - 1] = copy(p)
            S["last"] = f"Programme copié dans le {n}"
        elif what == "padcopy":
            if not isinstance(n, list) or len(n) != 2:
                raise ValueError("pad inconnu")
            a, b = (whole(x, 0, NPAD - 1, "pad inconnu") for x in n)
            mark()
            p["pads"][b] = list(p["pads"][a])
            S["last"] = "Pad copié"
        elif what == "restore":
            mark()
            swap(stock(S["prog"]), f"Programme {S['prog']} remis comme à l'usine")
        else:
            S["undo"] = None
            PROGS[:] = stock()
            swap(cur(), "Programmes d'usine remis")
        ENGINE.write(song=True)
        touched()
    ap.log(S["last"])


def slices(a):
    """[pad, nombre, premier pad où ranger, 1 pour écrire aussi la séquence] : le son du pad, coupé en parts égales."""
    if not isinstance(a, list) or len(a) not in (3, 4):
        raise ValueError("découpe invalide")
    src, n, first = whole(a[0], 0, NPAD - 1, "pad inconnu"), whole(a[1], 2, 16, "découpe : 2 à 16 tranches"), whole(a[2], 0, NPAD - 1, "pad inconnu")
    with LOCK:
        p = cur()
        x = list(p["pads"][src])
        size = SOUNDS["len"][x[0]] if 0 <= x[0] < len(SOUNDS["len"]) else 0
        if not size:
            raise ValueError("ce pad n'a pas de son à découper")
        lo, hi = x[PK["start"]], x[PK["end"]]
        hi = hi if 0 < hi < size else size
        if hi - lo < n * 480:                            # 10 ms par tranche
            raise ValueError("son trop court pour être découpé ainsi")
        if first + n > NPAD:
            raise ValueError("pas assez de pads à partir de celui-ci")
        mark()
        used = {q[PK["group"]] for i, q in enumerate(p["pads"]) if not first <= i < first + n}
        x[PK["group"]] = next((g for g in range(16, 0, -1) if g not in used), 16)                # chaque tranche coupe la précédente
        x[PK["hold"]], x[PK["loop"]] = 0, -1
        for i in range(n):
            y = list(x)
            y[PK["start"]], y[PK["end"]] = lo + (hi - lo) * i // n, lo + (hi - lo) * (i + 1) // n
            p["pads"][first + i] = y
        if len(a) == 4 and a[3]:                         # la boucle entière, à son tempo, sur le nombre de mesures le plus naturel
            sec = (hi - lo) / 48000 / 2 ** (x[PK["tune"]] / 12)
            bars = min((1, 2, 4), key=lambda b: abs(math.log2(240 * b / sec / 100)))
            size = bars * BAR // n
            p["events"][:] = [[bars * BAR * i // n, first + i, 112, size] for i in range(n)]
            put({"bars": bars, "tempo": min(300, max(30, 240 * bars / sec)), "swing": 50, "quant": 0 if bars * BAR % (n * 24) else 24})
        S["last"] = f"Son découpé en {n}"
        ENGINE.write(song=True)
        touched()


def cell(a):
    """[pad, case de la grille, force (0 : retirée), longueur en cases] : une case, posée ou vidée."""
    if not isinstance(a, list) or len(a) not in (3, 4):
        raise ValueError("case invalide")
    with LOCK:
        g, ev = grid(V["quant"]), cur()["events"]
        n = V["bars"] * BAR // g
        k, i, vel, d = whole(a[0], 0, NPAD - 1), whole(a[1], 0, n - 1), whole(a[2], 0, 127), whole(a[3] if len(a) == 4 else 1, 1, n)
        rest = [e for e in ev if e[1] != k or e[0] >= n * g or (2 * e[0] + g) // (2 * g) % n != i]
        if vel:
            if len(rest) >= NEVENT:
                raise ValueError(f"séquence pleine : {NEVENT} frappes")
            rest.append([i * g, k, vel, d * g])
            rest.sort()
        ev[:] = rest
        ENGINE.write(song=True)
        touched()


def tap():
    """Tap tempo : moyenne des derniers appuis."""
    t = time.monotonic()
    taps = S["taps"] = [x for x in S["taps"][-7:] if S["taps"] and t - S["taps"][-1] < 2.5] + [t]
    if len(taps) > 1:
        put({"tempo": min(300, max(30, 60 * (len(taps) - 1) / (taps[-1] - taps[0] or 1)))})


def play(on):
    with LOCK:
        if on == -1:
            on = 1 - SEQ.run
        if on != SEQ.run:
            SEQ.play(on)
            ENGINE.write()
        elif not on:                                     # second arrêt : les sons tenus aussi
            for n in list(DOWN):
                hit(n, 0)
        CHANGED.set()


def rec(on):
    with LOCK:
        on = not S["rec"] if on == -1 else bool(on)
        if on and not S["rec"]:
            mark()
        S["rec"] = on
        TAKES.clear()
        if on:
            play(1)
        CHANGED.set()


def command(d):
    """Commande JSON. {"hit": [pad 0 à 63, force 0 à 127]} (0 : relâché) ; {"set": {réglage: valeur}} ; {"pad": [pad, {réglage: valeur}]} ; {"sel": pad} ;
    {"cell": [pad, case, force, longueur]} ; {"run": 0, 1 ou -1 (bascule)} ; {"rec": 0, 1 ou -1} ; {"prog": 1 à 16} ; {"step": ±1} ; {"tap": 1} ;
    {"name": nom} ; {"clear": 1} ; {"erase": pad} ; {"double": 1} ; {"undo": 1} ; {"copy": n} ; {"padcopy": [de, vers]} ;
    {"slice": [pad, nombre, premier pad, 1 : séquence aussi]} ; {"restore": 1} (ce programme) ; {"factory": 1} (tous) ;
    {"learn": réglage ou null} ; {"cc": {réglage: numéro ou null}}. ValueError si elle est mal faite."""
    if not isinstance(d, dict):
        raise ValueError("commande invalide")
    for k in ("run", "rec"):
        if k in d:
            whole(d[k], -1, 1, "commande invalide")
    if "hit" in d:
        h = d["hit"]
        if not isinstance(h, list) or len(h) != 2:
            raise ValueError("frappe invalide")
        hit(whole(h[0], 0, NPAD - 1, "pad inconnu"), whole(h[1], 0, 127, "force : 0 à 127"), limit=20)
    if "sel" in d:
        S["sel"] = whole(d["sel"], 0, NPAD - 1, "pad inconnu")
    if "set" in d:
        if not isinstance(d["set"], dict):
            raise ValueError("réglages invalides")
        own = {k: bound(k[1:], v, PAD) for k, v in d["set"].items() if k in ("pvol", "ptune")}      # ceux du pad choisi, pour un bouton du plugin MIDI
        put({k: v for k, v in d["set"].items() if k not in own})
        if own:
            put_pad(S["sel"], {k[1:]: v for k, v in own.items()})
    if "pad" in d:
        x = d["pad"]
        if not isinstance(x, list) or len(x) != 2:
            raise ValueError("pad invalide")
        put_pad(whole(x[0], 0, NPAD - 1, "pad inconnu"), x[1])
    if "cell" in d:
        cell(d["cell"])
    if d.get("prog") is not None:
        program(d["prog"])
    if type(d.get("step")) is int and d["step"] in (1, -1):
        program((S["prog"] - 1 + d["step"]) % NPROG + 1)
    if "run" in d:
        play(d["run"])
    if "rec" in d:
        rec(d["rec"])
    if d.get("tap"):
        tap()
    if d.get("name") is not None:
        with LOCK:
            cur()["name"] = str(d["name"]).strip()[:24] or f"Programme {S['prog']}"
            touched(heavy=False)
    if "slice" in d:
        slices(d["slice"])
    if "erase" in d:
        edit("erase", d["erase"])
    for k in ("clear", "double", "undo", "copy", "padcopy", "restore", "factory"):
        if d.get(k):
            edit(k, d[k])
    if "learn" in d:
        if d["learn"] is not None and (not isinstance(d["learn"], str) or d["learn"] not in CTRL):
            raise ValueError("réglage inconnu")
        S["learn"] = d["learn"]
    if "cc" in d:
        if not isinstance(d["cc"], dict) or not all(k in CTRL and (n is None or type(n) is int and 0 <= n <= 127)
                                                    for k, n in d["cc"].items()):
            raise ValueError("association invalide")
        for k, n in d["cc"].items():
            assign(k, n)
    CHANGED.set()


def assign(k, n):
    with LOCK:
        for x in [x for x, c in CC.items() if x == k or c == n]:
            del CC[x]
        if n is not None:
            CC[k] = n
        touched(heavy=False)


def turn(k, x):
    """Bouton d'un contrôleur, de 0 à 1."""
    lo, hi = CTRL[k][:2]
    v = lo + (hi - lo) * x
    if k in PARAMS:
        put({k: v})
    else:
        put_pad(S["sel"], {k[1:]: v})


# ------------------------------------------------------------------ MIDI
LEN = {0x80: 2, 0x90: 2, 0xA0: 2, 0xB0: 2, 0xC0: 1, 0xD0: 1, 0xE0: 2}


class Parser:
    """Flux MIDI -> messages de canal (statut courant ; SysEx et messages temps réel sautés)."""

    def __init__(self):
        self.status, self.data = None, []

    def feed(self, buf):
        out = []
        for b in buf:
            if b >= 0xF8:
                continue
            if b >= 0x80:
                self.status, self.data = (b if b < 0xF0 else None), []
                continue
            if self.status is None:
                continue
            self.data.append(b)
            if len(self.data) == LEN[self.status & 0xF0]:
                out.append((self.status & 0xF0, self.status & 0x0F, *self.data))
                self.data = []
        return out


def midi(ev, direct=True):
    """Message du contrôleur. direct : lu ici ; sinon transmis par le plugin MIDI, qui a déjà fait le tri et garde les boutons."""
    typ, ch, a = ev[:3]
    b = ev[3] if len(ev) > 3 else 0
    if typ == 0xB0 and direct:                           # boutons : tous les canaux (le MPK en change avec ses programmes)
        if S["learn"] and a not in (120, 121, 123):
            S["last"] = f"CC {a} associé"
            assign(S["learn"], a)
            S["learn"] = None
        k = next((k for k, n in list(CC.items()) if n == a), None)
        if k:
            turn(k, b / 127)
        return
    if direct and CHANNEL not in ("0", str(ch + 1)):
        return
    if typ in (0x80, 0x90) and 0 <= a - NOTE < NPAD:
        if typ == 0x90 and b:
            S["sel"] = a - NOTE                          # le dernier pad frappé est le pad choisi : volume et hauteur le suivent
        hit(a - NOTE, b if typ == 0x90 else 0)
    elif typ == 0xC0 and a < NPROG:                      # Program Change : le programme, à la mesure suivante
        program(a + 1)
    elif typ == 0xB0 and a in (120, 123):                # tout relâcher : le plugin MIDI a perdu son contrôleur, ou un message
        let_go()


def devices():
    """Contrôleurs MIDI branchés : [(chemin, nom)]."""
    names = {}
    try:
        with open("/proc/asound/cards", encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"\s*(\d+)\s+\[[^\]]*\]:\s*(.*)$", line)
                if m:
                    names[int(m.group(1))] = m.group(2).split(" - ", 1)[-1].strip()
    except OSError:
        pass
    out = []
    for p in sorted(glob.glob("/dev/snd/midiC*D*")):
        m = re.search(r"midiC(\d+)D\d+$", p)
        if m:
            out.append((p, names.get(int(m.group(1)), f"carte {m.group(1)}")))
    return out


def midi_plugin():
    """Le plugin « Surface de contrôle MIDI » tourne-t-il ? None, ou ce qu'il publie : contrôleur branché, transmission."""
    if not os.path.isdir(MIDI_RUN):                      # dossier de /run : n'existe que pendant qu'il tourne
        return None
    try:
        with open(os.path.join(MIDI_RUN, "status.json"), encoding="utf-8") as f:
            d = json.load(f).get("data")
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def reader():
    """Lit le contrôleur tant que personne d'autre n'en a l'usage : il n'a qu'un lecteur à la fois."""
    fd, parser, t = None, None, 0.0
    while not ap.stopping.is_set():
        if time.monotonic() - t >= 1:
            t = time.monotonic()
            was, S["fwd"] = S["fwd"], midi_plugin()
            if was is not None and S["fwd"] is None or was and was.get("connected") and S["fwd"].get("connected") is False:
                let_go()                                 # plugin MIDI arrêté, ou son contrôleur débranché
            S["busy"] = next((n for p, n in OTHERS.items() if os.path.isdir(os.path.join(RUNS, "audiopitx-plugin-" + p))), None)
            free = S["fwd"] is None and S["busy"] is None
            if not free and fd is not None:
                os.close(fd)
                fd, S["device"] = None, None
                let_go()
                ap.log("Contrôleur laissé à", S["busy"] or "la Surface de contrôle MIDI")
            if free and fd is None:
                d = next((d for d in devices() if DEVICE.lower() in ("auto", "") or DEVICE.lower() in d[1].lower()), None)
                if d:
                    try:
                        fd, parser = os.open(d[0], os.O_RDONLY | os.O_NONBLOCK), Parser()
                        S["device"], S["error"] = d[1], ""
                        CHANGED.set()
                        ap.log(f"Contrôleur MIDI : {d[1]} ({d[0]})")
                    except OSError as e:
                        S["error"] = f"{d[1]} : utilisé par un autre programme ({e.strerror})"
        if fd is None:
            ap.stopping.wait(.5)
            continue
        try:
            if not select.select([fd], [], [], .5)[0]:
                continue
            buf = os.read(fd, 512)
            if not buf:
                raise OSError("débranché")
        except (BlockingIOError, InterruptedError):
            continue
        except OSError as e:
            ap.log(f"Contrôleur MIDI perdu ({S['device']} : {e.strerror or e})")
            os.close(fd)
            fd, S["device"] = None, None
            let_go()
            continue
        for ev in parser.feed(buf):
            try:
                midi(ev)
            except Exception as e:                       # un message mal venu ne doit pas arrêter la lecture
                ap.log("Message MIDI non traité :", ev, e)


def datagram(buf):
    if buf[:1] == b"m":
        for ev in Parser().feed(buf[1:]):
            midi(ev, direct=False)
    elif buf[:1] == b"j":
        command(json.loads(buf[1:]))
    elif buf == b"h":
        together()


def together():
    """Ce que les autres instruments calés ont changé."""
    with LOCK:
        if V["sync"]:
            was = SEQ.start, SEQ.pas, SEQ.tempo, V["tempo"]
            SYNC.follow(time.monotonic_ns())
            if was != (SEQ.start, SEQ.pas, SEQ.tempo, V["tempo"]):
                ENGINE.write(song=True)


def listener():
    if not hasattr(socket, "AF_UNIX"):                   # Windows (essais)
        return
    try:
        os.unlink(SOCK)
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        s.bind(SOCK)
        os.chmod(SOCK, 0o666)                            # le plugin MIDI est un autre utilisateur
    except OSError as e:
        S["error"] = f"liaison avec la console impossible : {e}"
        return ap.log("Liaison avec la console impossible :", e)
    while not ap.stopping.is_set():
        try:
            datagram(s.recv(4096))
        except OSError as e:
            ap.log("Liaison avec la console :", e)
            ap.stopping.wait(1)
        except Exception as e:                           # une commande mal faite ne doit pas arrêter la réception
            ap.log("Commande ignorée :", e)


# ------------------------------------------------------------------ état publié
def engine(lv):
    """Moteur audio : (état, conseil affiché)."""
    if lv is None:
        return "off", "Moteur audio arrêté"
    if "sampler" not in lv:
        return "old", "Moteur audio trop ancien : il ne connaît pas le sampler, le mettre à jour"
    proto = lv.get("proto")                              # version du bloc attendue
    n = proto.get("sampler") if isinstance(proto, dict) else None
    if isinstance(n, int) and n != ENGINE.MAGIC:         # bloc refusé sans un mot : muet. Le chiffre de version est l'octet de poids fort
        return ("old", "Moteur audio à mettre à jour : il attend un plugin plus ancien") if n < ENGINE.MAGIC else ("plugin", "Plugin à mettre à jour : le moteur audio en attend un plus récent")
    if lv.get("stall"):
        return "stall", "Moteur sans horloge de la carte son : le sampler reste muet"
    zones = lv.get("zones")
    if isinstance(zones, list) and zones and not any(z.get("eq") for z in zones if isinstance(z, dict)):
        return "zones", "Aucune zone n'a ses traitements allumés : le sampler ne s'entendra pas"
    return "ok", ""


def pads():
    """D'où viennent les pads : texte affiché, et s'il y a un contrôleur."""
    mp = S["fwd"]
    if S["device"]:
        return S["device"], True
    if mp is None:
        return (f"Contrôleur pris par {S['busy']} : activer la Surface de contrôle MIDI pour le partager", False) if S["busy"] \
            else ("Aucun contrôleur MIDI branché", False)
    if not mp.get("sampler"):
        return "Mettre à jour le plugin Surface de contrôle MIDI : il ne transmet pas les pads", False
    return ("Par la surface de contrôle MIDI", True) if mp.get("connected") else ("Aucun contrôleur MIDI branché", False)


def hint():
    return S["error"] or S["hint"] or ("" if S["kit"] == 1 else f"Fabrication des sons, une seule fois : {100 * S['kit']:.0f} %")


HEAVY = {"rev": 0, "txt": ""}


def state(rev=None):
    """L'état en JSON. rev : ce que la page a déjà ; les pads, la séquence et la liste des sons ne sont joints que s'ils ont changé depuis."""
    with LOCK:
        now = time.monotonic_ns()
        SEQ.follow(now)
        text, on = pads()
        x, sh, p = SEQ.tick(now), SEQ.shape, cur()["pads"][S["sel"]]
        snd = p[0]
        d = {"t": time.time(), "rev": S["rev"], "v": {**V, "pvol": p[PK["vol"]], "ptune": p[PK["tune"]]}, "prog": S["prog"], "names": [p["name"] for p in PROGS], "sel": S["sel"],
             "run": SEQ.run, "rec": S["rec"], "hit": [OUT["nhit"], *OUT["hit"]], "undo": bool(S["undo"]) and S["undo"][0] == S["prog"],
             "seq": None if x is None or now < SEQ.ref[0] else {"x": round(x, 2), "rate": round(SEQ.ref[2] * 1.6, 3), "len": sh["len"], "prog": sh["prog"]},
             "wave": SOUNDS["peaks"][snd] if 0 <= snd < len(SOUNDS["peaks"]) else [],
             "engine": S["engine"], "hint": hint(), "kbd": text, "kbd_on": on, "own": S["device"] is not None, "cc": dict(CC), "learn": S["learn"], "last": S["last"]}
        if rev == S["rev"]:
            return json.dumps(d, ensure_ascii=False)
        if HEAVY["rev"] != S["rev"]:
            HEAVY.update(rev=S["rev"], txt=json.dumps({"pads": cur()["pads"], "events": cur()["events"], "sounds": list(zip(NAMES, SOUNDS["len"] or [0] * len(NAMES)))},
                                                      ensure_ascii=False, separators=(",", ":")))
        return json.dumps(d, ensure_ascii=False)[:-1] + "," + HEAVY["txt"][1:]


def publish():
    try:
        replace(STATE, state().encode())
    except OSError as e:
        if time.monotonic() - publish.t > 60:
            publish.t = time.monotonic()
            ap.log("État non publié :", e)


publish.t = -60.0


def beat():
    """Signe de vie pour le moteur, pads oubliés, enregistrement différé."""
    while not ap.stopping.wait(.5):
        with LOCK:
            for n in [n for n, t in DOWN.items() if t and time.monotonic() > t]:
                hit(n, 0)
        together()
        ENGINE.write()
        if S["dirty"] and time.monotonic() - S["dirty"] > 5:
            save()


def publisher():
    while not ap.stopping.is_set():
        w = SEQ.wait
        CHANGED.wait(min(1, max(.02, (w[0] - time.monotonic_ns()) / 1e9 + .01)) if w else 1)      # séquence suivante : dite dès qu'elle joue
        CHANGED.clear()
        publish()
        ap.stopping.wait(.1)                             # au plus 10 fois par seconde (mémoire vive)


# ------------------------------------------------------------------ page
def page():
    """page.html, avec la façade (panneau.css, panneau.js), faite pour servir aussi à une carte de la console."""
    def read(name):
        with open(os.path.join(HERE, name), "rb") as f:
            return f.read()
    return read("page.html").replace(b"/* panneau.css */", read("panneau.css")).replace(b"/* panneau.js */", read("panneau.js"))


class Page(BaseHTTPRequestHandler):
    timeout = 30
    protocol_version = "HTTP/1.1"                        # connexion gardée : les frappes partent sans attendre

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in ap.SEC_HEADERS:
            self.send_header(k, v)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def rev(self):
        """« ?rev=N » : ce que la page a déjà reçu."""
        m = re.search(r"[?&]rev=(\d{1,12})(&|$)", self.path)
        return int(m.group(1)) if m else None

    def do_GET(self):
        if not ap.web_guard(self):
            return
        path = self.path.split("?", 1)[0]
        if path == "/":
            try:
                pg = page()
            except OSError:
                return self.send(500, b"page absente", "text/plain")
            return self.send(200, ap.web_lang(self, pg) if hasattr(ap, "web_lang") else pg, "text/html")
        if path == "/api/sampler":
            return self.send(200, state(self.rev()))
        self.send(404, {"error": "introuvable"})

    def do_POST(self):
        self.close_connection = True                     # rouverte si le corps a bien été lu en entier
        if not ap.web_guard(self):
            return
        try:                                             # corps lu en entier avant de répondre : la réponse arrive, même un refus
            n = int(self.headers.get("Content-Length", 0) or 0)
            raw = self.rfile.read(min(max(n, 0), 1 << 16))
            self.close_connection = n > 1 << 16 or self.headers.get("Connection", "").lower() == "close"
        except (ValueError, OSError):
            raw = b""
        if self.path.split("?", 1)[0] != "/api/sampler":
            return self.send(404, {"error": "introuvable"})
        if self.headers.get("X-SAMPLER") != "1":         # requête venue d'un autre site
            return self.send(403, {"error": "en-tête X-SAMPLER manquant"})
        try:
            if not 0 < len(raw) <= 4096:
                raise ValueError("commande vide ou trop longue")
            command(json.loads(raw))
            return self.send(200, state(self.rev()))
        except (TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            return self.send(400, {"error": "requête invalide"})
        except ValueError as e:
            return self.send(400, {"error": str(e)})


def serve():
    try:
        ap.web_server(WEB_PORT, Page).serve_forever()
    except OSError as e:
        ap.log(f"Page impossible sur le port {WEB_PORT} : {e}")


ACTIONS = {"play": {"run": -1}, "rec": {"rec": -1}, "next": {"step": 1}, "prev": {"step": -1}, "tap": {"tap": 1}, "undo": {"undo": 1}, "factory": {"factory": 1}}


def main():
    load()
    with LOCK:
        if V["sync"]:
            SYNC.join(V["tempo"], time.monotonic_ns())
    ENGINE.write(song=True)
    ap.log(f"Sampler : contrôleur {DEVICE}, canal {CHANNEL}, page sur le port {WEB_PORT}")
    gc.collect()
    gc.freeze()                                          # objets du démarrage : plus relus à chaque ramassage (une frappe attendrait)
    for f in (beat, publisher, listener, reader, serve, prepare):
        threading.Thread(target=f, daemon=True).start()
    last = -9.0
    try:
        while not ap.stopping.wait(.2):
            act = ap.command()
            if act:
                try:
                    command({"prog": int(act[4:])} if re.fullmatch(r"prog\d{1,2}", act) else ACTIONS.get(act, {}))
                except ValueError as e:
                    ap.log("Action refusée :", e)
                last = -9.0
            if time.monotonic() - last < 2:
                continue
            last = time.monotonic()
            was, lv = (S["engine"], S["hint"]), ap.level()
            S["engine"], S["hint"] = engine(lv)
            with LOCK:
                SEQ.sync(lv)
            if (S["engine"], S["hint"]) != was:
                CHANGED.set()
            h = hint()
            ap.status(h or ("Enregistre" if S["rec"] else "Joue" if SEQ.run else "Prêt"), not h or (None if S["engine"] == "off" or S["kit"] < 1 and not S["error"] else False),
                      data={"preset": S["prog"], "run": SEQ.run}, Programme=f"{S['prog']}. {cur()['name']}", Tempo=f"{V['tempo']} BPM",
                      Pads=pads()[0])
    finally:
        with LOCK:
            SEQ.play(0)
            SYNC.leave()
            for n in list(DOWN):
                hit(n, 0)
            SOUNDS["id"] = 0                             # le moteur rend la mémoire de la banque, s'il lit encore ce bloc
            ENGINE.write()
        if S["dirty"]:
            save()


if __name__ == "__main__":
    main()
