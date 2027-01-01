"""Boîte à rythmes Beat88 : seize sons et un séquenceur de seize pas, joués depuis sa page (port
8946), depuis sa carte dans la console d'AudioPiTx, ou aux pads d'un contrôleur MIDI USB (Akai MPK mini…).

Le son et le compte des pas sont dans le moteur audio (beat88.h, dans ce dossier) : un plugin ne peut pas en ajouter
lui-même, et une minuterie Python ne tiendrait pas le tempo. Ici : les programmes, les réglages, les notes et les
changements de programme MIDI, l'enregistrement au vol et la page. L'état en cours est écrit d'un bloc dans RUN_DIR/voice,
que le moteur relit à chaque période ; sans signe de vie pendant 2 s, il s'arrête.

Horloge : un repère (instant « start » du pas « pas », tempo) écrit AHEAD ns à l'avance ; la même forme que la Bass33. Un
changement de tempo est un nouveau repère au pas suivant ; un changement de programme, au début de la mesure suivante.

Synchro (réglage « sync ») : les instruments à séquenceur qui l'ont en service partagent leur tempo et leur mesure (ap.Tempo).

Seize programmes : chacun a son nom, son tempo, ses deux variations A et B et ses réglages de sons. Ce qu'on y change est
gardé tout de suite, comme sur l'original ; « Programmes d'usine » les remet.

Un périphérique MIDI n'a qu'un lecteur à la fois : si le plugin « Surface de contrôle MIDI » tourne, c'est lui qui le tient,
et il transmet ici les pads et les changements de programme. Sinon ce plugin le lit lui-même, sauf si un autre instrument
(synthé, Bass33) en a l'usage.

RUN_DIR/keys.sock (Unix, datagrammes) reçoit du plugin MIDI et de la page web d'AudioPiTx :
    m + octets MIDI          message du contrôleur
    j + JSON                 commande de la page (voir command())
    h                        le tempo commun a changé (voir ap.Tempo)
RUN_DIR/state.json : l'état complet, pour la carte de la console et le plugin MIDI.
"""
import gc, glob, json, math, os, re, select, socket, struct, threading, time, zlib
from http.server import BaseHTTPRequestHandler
import audiopitx_plugin as ap

DEVICE = (ap.setting("DEVICE", "auto") or "auto").strip()
CHANNEL = ap.setting("CHANNEL", "10")
WEB_PORT = ap.setting("WEB_PORT", 8946, int)
HERE = os.path.dirname(os.path.abspath(__file__))
SAVE_FILE = os.path.join(ap.STATE_DIR, "beat88.json")
VOICE = os.path.join(ap.RUN_DIR, "voice")
STATE = os.path.join(ap.RUN_DIR, "state.json")
SOCK = os.path.join(ap.RUN_DIR, "keys.sock")
RUNS = os.path.dirname(ap.RUN_DIR.rstrip("/\\"))
MIDI_RUN = os.environ.get("AUDIOPITX_MIDI_RUN") or os.path.join(RUNS, "audiopitx-plugin-midi")
OTHERS = {"synth": "le synthé", "bass33": "la Bass33"}   # instruments qui lisent eux aussi le contrôleur sans le plugin MIDI

# ------------------------------------------------------------------ sons et réglages
ROWS = ("bd", "sd", "lt", "mt", "ht", "rs", "cp", "cb", "cy", "oh", "ch", "ac")          # voies d'un motif ; ac : accent
SOUNDS = ROWS[:11] + ("lc", "mc", "hc", "cl", "ma")                                      # ordre de beat88.h
ALT = {"lc": ("lt", "ltc"), "mc": ("mt", "mtc"), "hc": ("ht", "htc"), "cl": ("rs", "rsc"), "ma": ("cp", "cpc")}
# clé -> (minimum, maximum, courbe d'un bouton, pas, valeur de départ). Les 29 premiers vont au moteur, dans cet ordre
# (enum de beat88.h) ; les autres restent ici.
PARAMS = {
    "level": (-60, -3, "lin", .5, -12), "acc": (0, 100, "lin", 1, 60), "swing": (50, 75, "lin", 1, 50),
    "bdl": (0, 100, "lin", 1, 90), "bdt": (0, 100, "lin", 1, 40), "bdd": (0, 100, "lin", 1, 50),
    "sdl": (0, 100, "lin", 1, 80), "sdt": (0, 100, "lin", 1, 45), "sds": (0, 100, "lin", 1, 55),
    "ltl": (0, 100, "lin", 1, 80), "ltt": (0, 100, "lin", 1, 50), "mtl": (0, 100, "lin", 1, 80), "mtt": (0, 100, "lin", 1, 50),
    "htl": (0, 100, "lin", 1, 80), "htt": (0, 100, "lin", 1, 50),
    "rsl": (0, 100, "lin", 1, 70), "cpl": (0, 100, "lin", 1, 80), "cbl": (0, 100, "lin", 1, 60),
    "cyl": (0, 100, "lin", 1, 65), "cyt": (0, 100, "lin", 1, 50), "cyd": (0, 100, "lin", 1, 50),
    "ohl": (0, 100, "lin", 1, 65), "ohd": (0, 100, "lin", 1, 50), "chl": (0, 100, "lin", 1, 65),
    "ltc": (0, 1, "lin", 1, 0), "mtc": (0, 1, "lin", 1, 0), "htc": (0, 1, "lin", 1, 0), "rsc": (0, 1, "lin", 1, 0), "cpc": (0, 1, "lin", 1, 0),
    "tempo": (30, 300, "lin", .5, 120),
    "bar": (1, 16, "lin", 1, 16), "div": (3, 8, "lin", 1, 4), "var": (0, 2, "lin", 1, 0),      # pas par mesure, par noire ; A, B, A puis B
    "keep": (0, 1, "lin", 1, 0),                                                            # le tempo reste d'un programme à l'autre
    "sync": (0, 1, "lin", 1, 0),                                                            # tempo et mesure communs avec les autres instruments
}
ENGINE = list(PARAMS)[:29]
GLOBAL = ("level", "keep", "sync")                               # pas dans les programmes
PATCH = [k for k in PARAMS if k not in GLOBAL]
DEFAULT = {k: p[4] for k, p in PARAMS.items()}
DIVS = (3, 4, 6, 8)                                      # croches en triolet, doubles croches, doubles en triolet, triples croches
NPROG = 16


def _bits(s):
    s = s.replace(" ", "")
    return sum(1 << i for i, c in enumerate(s) if c != ".")


def _p(name, tempo, a, b=None, **kw):
    """Programme d'usine : a et b, {voie: seize pas, « 1 » frappé} ; b complète a."""
    rows = [{**a}, {**a, **(b or {})}]
    return {"name": name, "values": {k: {"tempo": tempo, **kw}.get(k, DEFAULT[k]) for k in PATCH}, "steps": [[_bits(r.get(k, "")) for k in ROWS] for r in rows]}


FACTORY = [
    _p("Electro", 118, {"bd": "1..1 ..1. ..1. ....", "sd": ".... 1... .... 1...", "ch": "1.1. 1.1. 1.1. 1.1.", "cb": "..1. .1.. ..1. .1.1", "ac": "1... 1... 1... 1..."},
       {"bd": "1..1 ..1. ..1. .1..", "cp": ".... 1... .... 1..1", "oh": ".... .... .... ..1."}),
    _p("Hip-hop lent", 88, {"bd": "1... ...1 ..1. ....", "sd": ".... 1... .... 1...", "ch": "1.1. 1.1. 1.11 1.1.", "ac": "1... 1... 1... 1..."},
       {"bd": "1... ..11 ..1. .1..", "oh": ".... .... .... ..1."}, swing=58, bdd=75),
    _p("Grosse basse", 140, {"bd": "1... ..1. .... 1...", "cp": ".... .... 1... ....", "ch": "1.1. 1.1. 1.1. 1111", "ac": "1... .... 1... ...."},
       {"bd": "1... ..1. ..1. ..1.", "ch": "1.11 1.1. 1111 1.1.", "oh": ".... .... ..1. ...."}, bdd=100, bdt=55),
    _p("House", 124, {"bd": "1... 1... 1... 1...", "cp": ".... 1... .... 1...", "oh": "..1. ..1. ..1. ..1.", "ch": "11.1 11.1 11.1 11.1", "ac": "1... 1... 1... 1..."},
       {"rs": "...1 ..1. ...1 ..1.", "cy": "1... .... .... ...."}, bdd=35),
    _p("Techno", 132, {"bd": "1... 1... 1... 1...", "oh": "..1. ..1. ..1. ..1.", "lt": "...1 ..1. .1.. ..1.", "cp": ".... .... .... 1...", "ac": "1... 1... 1... 1..."},
       {"ch": "1111 1111 1111 1111", "rs": ".1.. 1..1 ..1. .1.."}, bdd=30, bdt=65),
    _p("Soul lente", 96, {"bd": "1... .... 1.1. ....", "rs": "...1 ..1. ...1 ..1.", "cp": "1.1. 1.1. 1.1. 1.1.", "ac": "1... 1... 1... 1..."},
       {"sd": ".... 1... .... 1...", "mt": ".... .... ..1. 1..1"}, rsc=1, cpc=1, htc=1),
    _p("Dub", 72, {"bd": ".... .... 1... ....", "rs": ".... .... 1... ....", "ch": "1.11 1.1. 1.11 1.1.", "ac": ".... .... 1... ...."},
       {"oh": ".... ..1. .... ..1.", "ht": ".... .... .... 1.11", "lt": "...1 .... .... ...."}, swing=62, bdd=70),
    _p("Steppers", 140, {"bd": "1... 1... 1... 1...", "rs": "...1 ..1. ...1 ..1.", "ch": "1.1. 1.1. 1.1. 1.1.", "ac": "1... .... 1... ...."},
       {"oh": "..1. ..1. ..1. ..1.", "cp": ".... .... .... 1..1"}, bdd=60),
    _p("Bossa", 120, {"bd": "1..1 1..1 1..1 1..1", "rs": "1..1 ..1. ..1. .1..", "cp": "1111 1111 1111 1111", "ac": "1... .... 1... ...."},
       {"lt": ".... ..1. .... ..11"}, rsc=1, cpc=1, ltc=1, bdd=20, bdl=65, cpl=45),
    _p("Samba", 112, {"bd": "1..1 1..1 1..1 1..1", "cp": "1.11 1.11 1.11 1.11", "lt": "1... ...1 1... ...1", "ht": "..1. 1.1. ..1. 1.1.", "ac": "1... 1... 1... 1..."},
       {"cb": "1.1. .1.1 1.1. .1.1"}, cpc=1, ltc=1, htc=1, bdd=20),
    _p("Congas", 104, {"bd": "1... ..1. 1... ....", "lt": "1..1 ..1. .... ..11", "mt": "..1. .1.. 1..1 ....", "ht": ".1.. 1..1 ..1. 11..", "cb": "1... 1... 1... 1...", "ac": "1..1 ..1. ..1. 1..."},
       {"rs": "1..1 ..1. ..1. 1..."}, ltc=1, mtc=1, htc=1, rsc=1, bdd=30, cbl=45),
    _p("Afro", 108, {"bd": "1... 1... 1... 1...", "rs": "1..1 ..1. ..1. 1...", "ch": "..11 ..11 ..11 ..11", "mt": ".... ..11 .... ..1.", "ac": "1..1 ..1. ..1. 1..."},
       {"cb": "1.1. 11.1 .1.1 1.1."}, rsc=1, mtc=1, bdd=35, swing=55),
    _p("Rock", 112, {"bd": "1... ..1. 1.1. ....", "sd": ".... 1... .... 1...", "ch": "1.1. 1.1. 1.1. 1.1.", "ac": "1... 1... 1... 1..."},
       {"ht": ".... .... .... 11..", "mt": ".... .... .... ..1.", "lt": ".... .... .... ...1", "cy": "1... .... .... ...."}),
    _p("Triolets", 96, {"bd": "1.. ... 1.1 ...", "sd": "... 1.. ... 1..", "ch": "1.1 1.1 1.1 1.1", "ac": "1.. 1.. 1.. 1.."},
       {"oh": "... ... ... ..1", "ht": "... ... ... .1."}, bar=12, div=3),
    _p("Valse", 90, {"bd": "1... .... ....", "sd": ".... 1... 1...", "ch": "1.1. 1.1. 1.1.", "ac": "1... .... ...."}, {"oh": ".... .... ..1."}, bar=12),
    _p("Vide", 120, {}),
]
# Boutons d'un contrôleur lu directement (CC 70 à 77 : ceux du MPK mini) ; changés par apprentissage
CC_DEFAULT = {"bdd": 70, "bdt": 71, "sds": 72, "ohd": 73, "cyd": 74, "swing": 75, "tempo": 76, "level": 77}
# Notes : batterie General MIDI, puis les pads du programme « Bass33 + Beat88 » du MPK mini (100 à 115, ordre de SOUNDS)
NOTES = {35: "bd", 36: "bd", 37: "rs", 38: "sd", 39: "cp", 40: "sd", 41: "lt", 42: "ch", 43: "lt", 44: "ch", 45: "mt", 46: "oh", 47: "mt", 48: "ht",
         49: "cy", 50: "ht", 51: "cy", 55: "cy", 56: "cb", 57: "cy", 59: "cy", 62: "hc", 63: "mc", 64: "lc", 70: "ma", 75: "cl",
         **{100 + i: s for i, s in enumerate(SOUNDS)}}


def number(v):
    return not isinstance(v, bool) and isinstance(v, (int, float)) and -1e300 < v < 1e300      # sans calcul : un entier de 400 chiffres aussi est refusé


def clean(k, v):
    """Valeur d'un réglage, bornée et au pas ; ValueError si ce n'en est pas une."""
    if k not in PARAMS or not number(v):
        raise ValueError(f"réglage invalide : {str(k)[:20]}")
    lo, hi, _, step, _ = PARAMS[k]
    v = round(round(min(hi, max(lo, v)) / step) * step, 3)
    if k == "div":
        v = min(DIVS, key=lambda d: abs(d - v))
    return int(v) if v == int(v) else v


def from_pos(k, x):
    """Position d'un bouton (0 à 1) -> valeur."""
    lo, hi = PARAMS[k][:2]
    return clean(k, lo + (hi - lo) * x)


# ------------------------------------------------------------------ état
LOCK = threading.RLock()
SAVING = threading.Lock()                                # un enregistrement à la fois
UNSAVED = [""]                                           # l'erreur affichée quand il a échoué
V = dict(DEFAULT)                                        # réglages en cours : ceux du programme choisi, et les communs
PROGS = []                                               # [{"name", "values", "steps": [A, B], une valeur de 16 bits par voie}]
CC = dict(CC_DEFAULT)
S = {"prog": 1, "device": None, "error": "", "learn": None, "engine": "", "hint": "", "dirty": 0.0, "last": "", "rec": False, "fwd": None, "busy": None,
     "taps": []}
OUT = {"seq": 0, "trig": [0] * len(SOUNDS), "vel": [0.0] * len(SOUNDS)}
CHANGED = threading.Event()                              # état à republier


def kept():
    """Le tempo ne suit pas les programmes : gardé, ou commun à plusieurs instruments."""
    return V["keep"] or V["sync"]


def stock(n=None):
    ps = [{"name": p["name"], "values": dict(p["values"]), "steps": [list(r) for r in p["steps"]]} for p in FACTORY]
    return ps if n is None else ps[n - 1]


def load():
    PROGS[:] = stock()
    try:
        with open(SAVE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        for i, p in enumerate(d["progs"][:NPROG]):
            steps = [[int(m) & 0xFFFF for m in r] for r in p["steps"]]
            if [len(r) for r in steps] != [len(ROWS)] * 2:
                raise ValueError("motif incomplet")
            PROGS[i] = {"name": str(p["name"])[:24], "values": {k: clean(k, p["values"].get(k, DEFAULT[k])) for k in PATCH}, "steps": steps}
        for k in (*GLOBAL, "tempo"):
            V[k] = clean(k, d["v"].get(k, DEFAULT[k]))
        S["prog"] = d["prog"] if type(d["prog"]) is int and 1 <= d["prog"] <= NPROG else 1
        CC.clear()
        CC.update({k: int(n) for k, n in d["cc"].items() if k in PARAMS and 0 <= int(n) <= 127})
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError) as e:
        ap.log("Réglages illisibles, repris en partie :", e)
        CC.update({} if CC else CC_DEFAULT)
    tempo = V["tempo"]
    V.update(PROGS[S["prog"] - 1]["values"])
    if kept():
        V["tempo"] = tempo
    SEQ.show()


def save():
    with SAVING:                                         # jamais appelé avec LOCK : une frappe n'attend pas la carte SD
        write_file()


def write_file():
    with LOCK:
        S["dirty"] = 0.0
        txt = json.dumps({"v": {k: V[k] for k in (*GLOBAL, "tempo")}, "prog": S["prog"], "progs": PROGS, "cc": CC}, ensure_ascii=False)
    try:
        with open(SAVE_FILE, encoding="utf-8") as f:
            if f.read() == txt:                          # inchangé : carte SD ménagée
                return saved()
    except (OSError, ValueError):
        pass
    try:
        with open(SAVE_FILE + ".tmp", "w", encoding="utf-8") as f:
            f.write(txt)
        os.replace(SAVE_FILE + ".tmp", SAVE_FILE)
        saved()
    except OSError as e:
        S["error"] = UNSAVED[0] = f"réglages non enregistrés : {e.strerror or e}"
        ap.log("Réglages non enregistrés :", e)


def saved():
    if UNSAVED[0] and S["error"] == UNSAVED[0]:          # une autre erreur, plus récente, reste affichée
        S["error"] = ""
    UNSAVED[0] = ""


def touched():
    S["dirty"] = S["dirty"] or time.monotonic()
    CHANGED.set()


# ------------------------------------------------------------------ séquenceur : repères donnés au moteur
class Sequencer:
    """Le compte des pas est dans le moteur ; ici, le repère qu'on lui donne et la position qu'on en déduit (recalée sur son
    relevé), pour les voyants, l'enregistrement au vol et le début de la mesure suivante. Positions en doubles croches."""
    AHEAD = 40_000_000                                   # ns : le moteur l'a lu avant l'échéance

    def __init__(self):
        self.run, self.start, self.pas, self.tempo, self.pat, self.pat0 = 0, 0, 0, 120.0, 1, 0      # donnés au moteur
        self.ref = (0, 0.0, 120.0)                       # suivi : instant, position, tempo
        self.shape = {"pat": 1, "pat0": 0, "bar": 16, "parts": 1, "div": 4, "prog": 1, "var": 0}    # motif qui joue
        self.wait = None                                 # (instant, position, tempo, motif) : repère à venir

    def want(self, pat0):
        """Motif demandé par les réglages en cours."""
        return {"pat": self.pat, "pat0": pat0, "bar": V["bar"], "parts": 2 if V["var"] == 2 else 1, "div": V["div"], "prog": S["prog"], "var": V["var"]}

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
        """À l'arrêt : le motif choisi est tout de suite celui qui joue."""
        if not self.run:
            self.pat0, self.tempo, self.shape = 0, float(V["tempo"]), self.want(0)

    def changed(self, pattern=False):
        """Après un changement de tempo, ou de motif (programme, variation) : nouveau repère."""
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
        elif pattern:                                    # début de la mesure suivante, sur la grille des doubles croches
            bar = sh["bar"] * 4 / sh["div"]
            pas = math.ceil(sh["pat0"] + math.ceil((soon - sh["pat0"]) / bar - 1e-6) * bar - 1e-6)
            sh = self.want(pas)
        else:
            pas = math.ceil(soon - 1e-6)
        self.anchor(when(pas), pas, sh)

    def move(self, start, pas, bpm):
        """Tempo commun changé, ici ou sur un autre instrument : le repère de tous."""
        now = time.monotonic_ns()
        V["tempo"] = clean("tempo", bpm)
        touched()
        if not self.run:
            return self.show()
        self.follow(now)
        if self.wait and self.wait[3]["pat"] != self.shape["pat"]:         # motif en attente : même pas, à son nouvel instant
            p, sh = self.wait[1], self.wait[3]
            return self.anchor(round(start + (p - pas) * 15e9 / bpm), p, sh)
        early = now < self.ref[0]
        self.anchor(start, pas, self.shape)
        if early:                                        # pas encore parti
            self.ref, self.wait = self.wait[:3], None

    def jump(self, t, bpm):
        """Mesure des autres instruments : le motif reprend du début à cet instant. Renvoie le pas donné à cet instant."""
        now = time.monotonic_ns()
        self.follow(now)
        V["tempo"] = clean("tempo", bpm)
        self.pat = self.pat + 1 & 0xFFFFFFFF
        pas = max(0, math.ceil(self.at(max(t, self.ref[0]))), self.wait[1] if self.wait else 0)
        self.anchor(t, pas, self.want(pas))
        touched()
        return pas

    def clock(self, now):
        """Pour SYNC.join : repère, position relevée, début du motif."""
        if not self.run:
            return None
        self.follow(now)
        sh = self.wait[3] if self.wait else self.shape
        return self.start, self.pas, None if self.wait or self.ref[0] < self.start else self.ref[:2], sh["pat0"]

    def reshape(self):
        """Longueur ou découpage du motif retouchés pendant qu'il joue : le moteur les prend aussitôt."""
        sh = self.wait[3] if self.wait else self.shape
        sh.update(bar=V["bar"], div=V["div"])
        self.show()

    def index(self, now):
        """Position dans le motif qui joue, en pas (0 à sa longueur), ou None."""
        if not self.run or now < self.ref[0] - 2e6 and self.ref[1] == 0:
            return None
        sh = self.shape
        return (self.at(now) - sh["pat0"]) * sh["div"] / 4 % (sh["bar"] * sh["parts"])

    def sync(self, lv):
        """Relevé du moteur : [sonne, position ou -1, motif, instant, début du motif]. Sa carte son n'a pas l'heure du Pi."""
        x = lv.get("beat88") if isinstance(lv, dict) else None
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


class Voice:
    """Le bloc lu par le moteur (tr8_msg_t de beat88.h) : écrit d'un seul appel, sa somme de contrôle écarte une lecture au
    milieu d'une écriture."""
    FMT = "<IIqq35I46f"
    MAGIC = 0x31385254

    def __init__(self):
        self.fd = None

    def block(self):
        OUT["seq"] = OUT["seq"] + 1 & 0xFFFFFFFF
        a, b = PROGS[S["prog"] - 1]["steps"]
        two, bar = V["var"] == 2, V["bar"]
        full = (1 << bar) - 1
        mask = [(x & full) | (y & full) << bar if two else (y if V["var"] else x) & full for x, y in zip(a, b)]
        d = struct.pack(self.FMT, self.MAGIC, OUT["seq"], time.monotonic_ns(), SEQ.start, SEQ.run, SEQ.pas & 0xFFFFFFFF, SEQ.pat, SEQ.pat0 & 0xFFFFFFFF,
                        bar, 2 if two else 1, V["div"], *mask, *OUT["trig"], *OUT["vel"], SEQ.tempo, *(V[k] for k in ENGINE))
        return d + struct.pack("<I", zlib.crc32(d))

    def write(self):
        with LOCK:
            d = self.block()
            try:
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
                S["error"] = f"motif non transmis au moteur : {e.strerror or e}"


VOICE_OUT = Voice()


# ------------------------------------------------------------------ jeu en direct
def hit(sound, vel):
    """Frappe d'un son ; pendant l'enregistrement, elle s'inscrit aussi au pas le plus proche du motif."""
    with LOCK:
        i = SOUNDS.index(sound)
        OUT["trig"][i], OUT["vel"][i] = OUT["trig"][i] + 1 & 0xFFFFFFFF, min(1.0, max(0.0, vel))
        if S["rec"]:
            record(sound, vel)
        VOICE_OUT.write()
        CHANGED.set()


def record(sound, vel):
    now = time.monotonic_ns()
    SEQ.follow(now)
    x, sh = SEQ.index(now), SEQ.shape
    if x is None or sh["prog"] != S["prog"]:             # le programme choisi ne joue pas encore
        return
    row, sw = ALT.get(sound, (sound, sound + "c"))
    n = round(x)
    part, k = divmod(n % (sh["bar"] * sh["parts"]), sh["bar"])
    if sh["var"] == 1:
        part = 1

    def write():
        with LOCK:
            r = PROGS[sh["prog"] - 1]["steps"][part]
            r[ROWS.index(row)] |= 1 << k
            if vel > .9:
                r[ROWS.index("ac")] |= 1 << k
            if sw in PARAMS and S["prog"] == sh["prog"]:
                V[sw] = PROGS[sh["prog"] - 1]["values"][sw] = int(sound in ALT)
            VOICE_OUT.write()
            touched()
    if n > x:                                            # un peu en avance : inscrite une fois le pas passé, sinon il la doublerait
        t = threading.Timer((n - x + .75) * 60 / (SEQ.ref[2] * sh["div"]), write)
        t.daemon = True
        t.start()
    else:
        write()


# ------------------------------------------------------------------ commandes : page, console, plugin MIDI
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
        own = PROGS[S["prog"] - 1]["values"]
        own.update({k: v for k, v in new.items() if k in PATCH and not (k == "tempo" and kept())})
        if "var" in new:
            SEQ.changed(pattern=True)
        elif "bar" in new or "div" in new:
            SEQ.reshape()
        if "tempo" in new:
            SEQ.changed()
        VOICE_OUT.write()
        touched()


def program(n):
    """Choisit un programme : tout de suite à l'arrêt, au début de la mesure suivante quand ça joue."""
    if type(n) is not int or not 1 <= n <= NPROG:
        raise ValueError(f"programme : 1 à {NPROG}")
    with LOCK:
        S["last"] = f"Programme {n} : {PROGS[n - 1]['name']}"
        if n == S["prog"]:
            return
        S["prog"] = n
        V.update({k: v for k, v in PROGS[n - 1]["values"].items() if not (k == "tempo" and kept())})
        SEQ.changed(pattern=True)
        VOICE_OUT.write()
        touched()


def edit(what, n=0):
    """Programme choisi, en entier : vidé, remis comme à l'usine, copié, A copié dans B."""
    with LOCK:
        p = PROGS[S["prog"] - 1]
        if what == "clear":
            for part in ((0, 1) if V["var"] == 2 else (V["var"],)):
                p["steps"][part] = [0] * len(ROWS)
            S["last"] = "Motif vidé"
        elif what == "dup":
            p["steps"][1] = list(p["steps"][0])
            S["last"] = "Variation A copiée dans B"
        elif what == "copy":
            if type(n) is not int or not 1 <= n <= NPROG:
                raise ValueError(f"programme : 1 à {NPROG}")
            PROGS[n - 1] = {"name": p["name"], "values": dict(p["values"]), "steps": [list(r) for r in p["steps"]]}
            S["last"] = f"Programme copié dans le {n}"
        else:
            if what == "factory":
                PROGS[:] = stock()
                S["last"] = "Programmes d'usine remis"
            else:
                PROGS[S["prog"] - 1] = stock(S["prog"])
                S["last"] = f"Programme {S['prog']} remis comme à l'usine"
            V.update({k: v for k, v in PROGS[S["prog"] - 1]["values"].items() if not (k == "tempo" and kept())})
            SEQ.changed(pattern=True)
        VOICE_OUT.write()
        touched()
    ap.log(S["last"])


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
            VOICE_OUT.write()
        CHANGED.set()


def command(d):
    """Commande JSON. {"set": {réglage: valeur}} ; {"row": [variation 0 ou 1, voie, 16 bits de pas]} ; {"hit": son, "vel": 0 à 1} ;
    {"run": 0, 1 ou -1 (bascule)} ; {"rec": 0, 1 ou -1} ; {"prog": 1 à 16} ; {"step": ±1} (programme suivant) ; {"tap": 1} ;
    {"name": nom} ; {"clear": 1} ; {"dup": 1} (A dans B) ; {"copy": n} ; {"restore": 1} (ce programme) ; {"factory": 1} (tous) ;
    {"learn": réglage ou null} ; {"cc": {réglage: numéro ou null}}. ValueError si elle est mal faite."""
    if not isinstance(d, dict):
        raise ValueError("commande invalide")
    for k in ("run", "rec"):
        if k in d and (type(d[k]) is not int or d[k] not in (0, 1, -1)):
            raise ValueError("commande invalide")
    if "hit" in d:
        if d["hit"] not in SOUNDS or not number(d.get("vel", .8)):
            raise ValueError("son inconnu")
        hit(d["hit"], d.get("vel", .8))
    if "set" in d:
        if not isinstance(d["set"], dict):
            raise ValueError("réglages invalides")
        put(d["set"])
    if "row" in d:
        r = d["row"]
        if not isinstance(r, list) or len(r) != 3 or type(r[0]) is not int or r[0] not in (0, 1) or r[1] not in ROWS or type(r[2]) is not int \
                or not 0 <= r[2] <= 0xFFFF:
            raise ValueError("pas invalides")
        with LOCK:
            PROGS[S["prog"] - 1]["steps"][r[0]][ROWS.index(r[1])] = r[2]
            VOICE_OUT.write()
            touched()
    if d.get("prog") is not None:
        program(d["prog"])
    if d.get("step") in (1, -1):
        program((S["prog"] - 1 + d["step"]) % NPROG + 1)
    if "run" in d:
        play(d["run"])
    if "rec" in d:
        with LOCK:
            S["rec"] = not S["rec"] if d["rec"] == -1 else bool(d["rec"])
            if S["rec"]:
                play(1)
    if d.get("tap"):
        tap()
    if d.get("name") is not None:
        with LOCK:
            PROGS[S["prog"] - 1]["name"] = str(d["name"]).strip()[:24] or f"Programme {S['prog']}"
            touched()
    for k in ("clear", "dup", "copy", "restore", "factory"):
        if d.get(k):
            edit(k, d[k])
    if "learn" in d:
        if d["learn"] is not None and d["learn"] not in PARAMS:
            raise ValueError("réglage inconnu")
        S["learn"] = d["learn"]
    if "cc" in d:
        if not isinstance(d["cc"], dict) or not all(k in PARAMS and (n is None or type(n) is int and 0 <= n <= 127)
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
        touched()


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
            put({k: from_pos(k, b / 127)})
        return
    if direct and CHANNEL not in ("0", str(ch + 1)):
        return
    if typ == 0x90 and b and a in NOTES:
        hit(NOTES[a], b / 127)
    elif typ == 0xC0 and a < NPROG:                      # Program Change : le programme, au début de la mesure suivante
        program(a + 1)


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
            S["fwd"] = midi_plugin()
            S["busy"] = next((n for p, n in OTHERS.items() if os.path.isdir(os.path.join(RUNS, "audiopitx-plugin-" + p))), None)
            free = S["fwd"] is None and S["busy"] is None
            if not free and fd is not None:
                os.close(fd)
                fd, S["device"] = None, None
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
                VOICE_OUT.write()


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
    if "beat88" not in lv:
        return "old", "Moteur audio trop ancien : il ne connaît pas la boîte à rythmes, le mettre à jour"
    proto = lv.get("proto")                              # version du bloc attendue ; sans elle : moteur d'avant ce relevé
    n = proto.get("beat88") if isinstance(proto, dict) else None
    if isinstance(n, int) and n != VOICE_OUT.MAGIC:      # bloc refusé sans un mot : muet. Le chiffre de version est l'octet de poids fort
        return ("old", "Moteur audio à mettre à jour : il attend un plugin plus ancien") if n < VOICE_OUT.MAGIC else ("plugin", "Plugin à mettre à jour : le moteur audio en attend un plus récent")
    if lv.get("stall"):
        return "stall", "Moteur sans horloge de la carte son : la boîte à rythmes reste muette"
    zones = lv.get("zones")
    if isinstance(zones, list) and zones and not any(z.get("eq") for z in zones if isinstance(z, dict)):
        return "zones", "Aucune zone n'a ses traitements allumés : la boîte à rythmes ne s'entendra pas"
    return "ok", ""


def pads():
    """D'où viennent les pads : texte affiché, et s'il y a un contrôleur."""
    mp = S["fwd"]
    if S["device"]:
        return S["device"], True
    if mp is None:
        return (f"Contrôleur pris par {S['busy']} : activer la Surface de contrôle MIDI pour le partager", False) if S["busy"] \
            else ("Aucun contrôleur MIDI branché", False)
    if not mp.get("beat88"):
        return "Mettre à jour le plugin Surface de contrôle MIDI : il ne transmet pas les pads", False
    return ("Par la surface de contrôle MIDI", True) if mp.get("connected") else ("Aucun contrôleur MIDI branché", False)


def state():
    with LOCK:
        now = time.monotonic_ns()
        SEQ.follow(now)
        text, on = pads()
        x, sh = SEQ.index(now), SEQ.shape
        return {"t": time.time(), "v": dict(V), "prog": S["prog"], "names": [p["name"] for p in PROGS], "steps": PROGS[S["prog"] - 1]["steps"],
                "run": SEQ.run, "rec": S["rec"], "hits": list(OUT["trig"]),
                "seq": None if x is None else {"x": round(x, 3), "rate": round(SEQ.ref[2] / 60 * sh["div"], 4), "bar": sh["bar"], "parts": sh["parts"],
                                               "prog": sh["prog"], "var": sh["var"]},
                "engine": S["engine"], "hint": S["error"] or S["hint"], "kbd": text, "kbd_on": on, "own": S["device"] is not None,
                "cc": dict(CC), "learn": S["learn"], "last": S["last"]}


def publish():
    try:
        with open(STATE + ".tmp", "w", encoding="utf-8") as f:
            json.dump(state(), f, ensure_ascii=False)
        os.replace(STATE + ".tmp", STATE)
    except OSError as e:
        if time.monotonic() - publish.t > 60:
            publish.t = time.monotonic()
            ap.log("État non publié :", e)


publish.t = -60.0


def beat():
    """Signe de vie pour le moteur, enregistrement différé."""
    while not ap.stopping.wait(.5):
        together()
        VOICE_OUT.write()
        if S["dirty"] and time.monotonic() - S["dirty"] > 5:
            save()


def publisher():
    while not ap.stopping.is_set():
        w = SEQ.wait
        CHANGED.wait(min(1, max(.02, (w[0] - time.monotonic_ns()) / 1e9 + .01)) if w else 1)      # motif suivant : dit dès qu'il joue
        CHANGED.clear()
        publish()
        ap.stopping.wait(.05)                            # au plus 20 fois par seconde (mémoire vive)


# ------------------------------------------------------------------ page
def page():
    """page.html, avec la façade (panneau.css, panneau.js) : la même que celle de la carte de la console."""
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
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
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
        if path == "/api/beat88":
            return self.send(200, state())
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
        if self.path.split("?", 1)[0] != "/api/beat88":
            return self.send(404, {"error": "introuvable"})
        if self.headers.get("X-Beat88") != "1":           # requête venue d'un autre site
            return self.send(403, {"error": "en-tête X-Beat88 manquant"})
        try:
            if not 0 < len(raw) <= 4096:
                raise ValueError("commande vide ou trop longue")
            command(json.loads(raw))
            return self.send(200, state())
        except (TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            return self.send(400, {"error": "requête invalide"})
        except ValueError as e:
            return self.send(400, {"error": str(e)})


def serve():
    try:
        ap.web_server(WEB_PORT, Page).serve_forever()
    except OSError as e:
        ap.log(f"Page impossible sur le port {WEB_PORT} : {e}")


ACTIONS = {"play": {"run": -1}, "next": {"step": 1}, "prev": {"step": -1}, "tap": {"tap": 1}, "factory": {"factory": 1}}


def main():
    load()
    with LOCK:
        if V["sync"]:
            SYNC.join(V["tempo"], time.monotonic_ns())
    VOICE_OUT.write()
    ap.log(f"Boîte à rythmes : contrôleur {DEVICE}, canal {CHANNEL}, page sur le port {WEB_PORT}")
    gc.collect()
    gc.freeze()                                          # objets du démarrage : plus relus à chaque ramassage (une frappe attendrait)
    for f in (beat, publisher, listener, reader, serve):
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
            hint = S["error"] or S["hint"]
            ap.status(hint or ("Joue" if SEQ.run else "Prêt"), not hint or (None if S["engine"] == "off" else False),
                      data={"preset": S["prog"], "run": SEQ.run}, Programme=f"{S['prog']}. {PROGS[S['prog'] - 1]['name']}", Tempo=f"{V['tempo']} BPM",
                      Pads=pads()[0])
    finally:
        with LOCK:
            SEQ.play(0)
            SYNC.leave()
            VOICE_OUT.write()
        if S["dirty"]:
            save()


if __name__ == "__main__":
    main()
