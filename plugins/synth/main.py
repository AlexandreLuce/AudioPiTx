"""Synthé analogique : un petit synthétiseur monophonique dans l'esprit du Minimoog, joué au clavier d'un contrôleur MIDI
USB (Akai MPK mini…), depuis sa page (port 8944) ou depuis sa carte dans la console d'AudioPiTx.

Le son est calculé par le moteur audio (synth.h, dans ce dossier) : un plugin ne peut pas en ajouter lui-même. Ici : le
clavier, le choix de la note jouée, les molettes, les réglages, les préréglages et la page. La note et les réglages en
cours sont écrits d'un bloc dans RUN_DIR/voice, que le moteur relit à chaque période ; sans signe de vie pendant 2 s, il
relâche la note.

Un périphérique MIDI n'a qu'un lecteur à la fois : si le plugin « Surface de contrôle MIDI » tourne, c'est lui qui tient le
clavier, et il transmet ici les touches, les molettes et la pédale. Sinon ce plugin lit le clavier lui-même.

RUN_DIR/keys.sock (Unix, datagrammes) reçoit du plugin MIDI et de la page web d'AudioPiTx :
    m + octets MIDI          message du clavier
    j + JSON                 commande de la page (voir command())
RUN_DIR/state.json : l'état complet, pour la carte de la console et le plugin MIDI.
"""
import gc, glob, json, math, os, re, select, socket, struct, threading, time, zlib
from http.server import BaseHTTPRequestHandler
import audiopitx_plugin as ap

DEVICE = (ap.setting("DEVICE", "auto") or "auto").strip()
CHANNEL = ap.setting("CHANNEL", "auto")
WEB_PORT = ap.setting("WEB_PORT", 8944, int)
HERE = os.path.dirname(os.path.abspath(__file__))
SAVE_FILE = os.path.join(ap.STATE_DIR, "synth.json")
VOICE = os.path.join(ap.RUN_DIR, "voice")
STATE = os.path.join(ap.RUN_DIR, "state.json")
SOCK = os.path.join(ap.RUN_DIR, "keys.sock")
MIDI_RUN = os.environ.get("AUDIOPITX_MIDI_RUN") or os.path.join(os.path.dirname(ap.RUN_DIR.rstrip("/\\")), "audiopitx-plugin-midi")

# ------------------------------------------------------------------ réglages
# clé -> (minimum, maximum, courbe d'un bouton, pas, valeur de départ) ; courbe : lin, log (géométrique), cub (depuis zéro).
# Les 32 premiers vont au moteur, dans cet ordre (enum de synth.h) ; les autres restent ici.
PARAMS = {
    "level": (-60, -3, "lin", .5, -15), "tune": (-100, 100, "lin", 1, 0), "glide": (0, 5000, "cub", 1, 0),
    "w1": (0, 5, "lin", 1, 2), "o1": (-2, 2, "lin", 1, -1), "l1": (0, 100, "lin", 1, 100),
    "w2": (0, 5, "lin", 1, 2), "o2": (-2, 2, "lin", 1, -1), "d2": (-12, 12, "lin", .01, .06), "l2": (0, 100, "lin", 1, 80),
    "w3": (0, 5, "lin", 1, 3), "o3": (-2, 2, "lin", 1, -2), "d3": (-12, 12, "lin", .01, 0), "l3": (0, 100, "lin", 1, 60),
    "noise": (0, 100, "lin", 1, 0),
    "cut": (20, 18000, "log", 0, 500), "res": (0, 100, "lin", 1, 30), "env": (-7, 7, "lin", .1, 2.5),
    "track": (0, 100, "lin", 1, 33), "drive": (0, 100, "lin", 1, 25),
    "fa": (1, 10000, "log", 0, 2), "fd": (5, 10000, "log", 0, 400), "fs": (0, 100, "lin", 1, 20), "fr": (5, 10000, "log", 0, 200),
    "aa": (1, 10000, "log", 0, 3), "ad": (5, 10000, "log", 0, 500), "as": (0, 100, "lin", 1, 80), "ar": (5, 10000, "log", 0, 150),
    "lw": (0, 3, "lin", 1, 0), "lr": (.05, 40, "log", 0, 5.5), "lp": (0, 12, "lin", .05, .3), "lc": (0, 4, "lin", .05, 0),
    # clavier et molettes
    "mod": (0, 100, "lin", 1, 0), "vel": (0, 100, "lin", 1, 30), "bend": (0, 12, "lin", 1, 2),
    "trig": (0, 1, "lin", 1, 0), "prio": (0, 2, "lin", 1, 0), "oct": (-3, 3, "lin", 1, 0),
}
ENGINE = list(PARAMS)[:32]
GLOBAL = ("level", "tune", "bend", "prio", "oct")        # pas dans les préréglages : l'accord, le niveau et le clavier restent
PATCH = [k for k in PARAMS if k not in GLOBAL]
DEFAULT = {k: p[4] for k, p in PARAMS.items()}


def _p(name, **kw):
    return name, {k: kw.get("as_" if k == "as" else k, DEFAULT[k]) for k in PATCH}      # « as » est un mot réservé de Python


FACTORY = [
    _p("Basse grasse", w1=2, o1=-1, l1=100, w2=3, o2=-1, d2=.07, l2=75, w3=2, o3=-2, d3=-.05, l3=70, cut=210, res=28, env=3.1,
       track=33, drive=38, fa=1, fd=300, fs=12, fr=160, aa=2, ad=500, as_=75, ar=130, glide=0, vel=35),
    _p("Basse ronde", w1=0, o1=-1, l1=100, w2=1, o2=-2, d2=0, l2=85, w3=0, o3=0, d3=0, l3=0, cut=340, res=10, env=1.4,
       track=40, drive=20, fa=2, fd=380, fs=20, fr=200, aa=4, ad=700, as_=80, ar=180, glide=35, vel=45),
    _p("Basse acide", w1=2, o1=-1, l1=100, w2=2, o2=0, d2=0, l2=0, w3=3, o3=-2, d3=0, l3=0, cut=190, res=84, env=4.3,
       track=40, drive=62, fa=1, fd=230, fs=0, fr=120, aa=1, ad=900, as_=70, ar=60, glide=65, vel=60),
    _p("Lead", w1=2, o1=0, l1=100, w2=2, o2=0, d2=.08, l2=90, w3=2, o3=1, d3=-.06, l3=55, cut=1300, res=32, env=1.8,
       track=60, drive=30, fa=5, fd=700, fs=45, fr=350, aa=6, ad=600, as_=85, ar=280, glide=85, lp=.35, lr=5.6, mod=0, vel=25),
    _p("Lead en quintes", w1=3, o1=0, l1=100, w2=2, o2=0, d2=7, l2=80, w3=5, o3=-1, d3=.05, l3=60, cut=1800, res=22, env=1.5,
       track=60, drive=35, fa=3, fd=500, fs=40, fr=260, aa=3, ad=500, as_=80, ar=220, glide=45, vel=25),
    _p("Cuivre", w1=2, o1=0, l1=100, w2=2, o2=0, d2=-.09, l2=95, w3=2, o3=-1, d3=.05, l3=70, cut=420, res=12, env=3,
       track=50, drive=20, fa=95, fd=650, fs=55, fr=260, aa=45, ad=500, as_=90, ar=230, glide=0, lp=.2, lr=5, vel=50),
    _p("Sifflet", w1=0, o1=1, l1=100, w2=0, o2=1, d2=.04, l2=40, w3=0, o3=0, d3=0, l3=0, noise=4, cut=3600, res=8, env=.6,
       track=80, drive=5, fa=30, fd=600, fs=60, fr=300, aa=35, ad=600, as_=90, ar=320, glide=130, lp=.45, lr=5.2, mod=55, vel=20),
    _p("Bulles", w1=3, o1=0, l1=60, w2=0, o2=0, d2=.05, l2=60, w3=0, o3=-1, d3=0, l3=0, noise=6, cut=520, res=92, env=1.6,
       track=100, drive=30, fa=2, fd=900, fs=30, fr=900, aa=3, ad=900, as_=70, ar=1100, glide=60, lw=3, lr=7.5, lp=0, lc=2.4,
       mod=80, vel=30),
]
# Boutons d'un contrôleur lu directement (CC 70 à 77 : ceux du MPK mini) ; changés par apprentissage
CC_DEFAULT = {"cut": 70, "res": 71, "env": 72, "fd": 73, "aa": 74, "ar": 75, "glide": 76, "level": 77}


def number(x):
    """Un nombre utilisable : ni booléen, ni infini, ni entier démesuré (JSON les laisse passer, les calculs non)."""
    return type(x) is int and abs(x) < 1 << 53 or isinstance(x, float) and math.isfinite(x)


def clean(k, v):
    """Valeur d'un réglage, bornée et au pas ; ValueError si ce n'en est pas une."""
    if k not in PARAMS or not number(v):
        raise ValueError(f"réglage invalide : {str(k)[:20]}")
    lo, hi, curve, step, _ = PARAMS[k]
    v = min(hi, max(lo, v))
    v = round(round(v / step) * step, 3) if step else float(f"{v:.4g}")
    return int(v) if step and step % 1 == 0 else v


def from_pos(k, x):
    """Position d'un bouton (0 à 1) -> valeur."""
    lo, hi, curve, _, _ = PARAMS[k]
    return clean(k, lo * (hi / lo) ** x if curve == "log" else lo + (hi - lo) * (x ** 3 if curve == "cub" else x))


# ------------------------------------------------------------------ état
LOCK = threading.RLock()
SAVING = threading.Lock()                                # un enregistrement à la fois
UNSAVED = [""]                                           # l'erreur affichée quand il a échoué
V = dict(DEFAULT)                                        # réglages en cours
PRESETS = []                                             # [{"name", "values"}]
CC = dict(CC_DEFAULT)
S = {"device": None, "error": "", "learn": None, "engine": "", "hint": "", "preset": 0, "dirty": 0.0, "last": "",
     "wheel": 0.0, "bend": 0.0, "bend_end": 0.0, "pedal": False, "fwd": None}
STACK = []                                               # touches tenues, dans l'ordre d'appui : {"note", "vel", "src", "held"}
OUT = {"seq": 0, "trig": 0, "gate": 0, "note": 60, "vel": .8}
WEB = {}                                                 # pages qui jouent : identifiant -> (échéance, touches)
WEB_S = 3.0                                              # s : une page disparue lâche ses touches
CHANGED = threading.Event()                              # état à republier


def stock():
    return [{"name": n, "values": dict(v)} for n, v in FACTORY]


def load():
    PRESETS[:] = stock()
    try:
        with open(SAVE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        for k, v in d.get("v", {}).items():
            if k in PARAMS:
                V[k] = clean(k, v)
        for i, p in enumerate(d.get("presets", [])[:len(PRESETS)]):
            PRESETS[i] = {"name": str(p["name"])[:24], "values": {k: clean(k, p["values"].get(k, DEFAULT[k])) for k in PATCH}}
        CC.clear()
        CC.update({k: int(n) for k, n in d["cc"].items() if k in PARAMS and 0 <= int(n) <= 127})
    except FileNotFoundError:
        V.update(PRESETS[0]["values"])
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError) as e:
        ap.log("Réglages illisibles, repris en partie :", e)
        CC.update({} if CC else CC_DEFAULT)
    current()


def save():
    with SAVING:                                         # jamais appelé avec LOCK : une note n'attend pas la carte SD
        write_file()


def write_file():
    with LOCK:
        S["dirty"] = 0.0
        txt = json.dumps({"v": V, "presets": PRESETS, "cc": CC}, ensure_ascii=False)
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


def current():
    """Numéro du préréglage identique aux réglages en cours, ou 0."""
    S["preset"] = next((i for i, p in enumerate(PRESETS, 1) if all(p["values"][k] == V[k] for k in PATCH)), 0)


# ------------------------------------------------------------------ note jouée -> moteur
class Voice:
    """Le bloc lu par le moteur (syn_msg_t de synth.h) : écrit d'un seul appel, sa somme de contrôle écarte une lecture au
    milieu d'une écriture."""
    FMT = "<IIqIIffff32fI"
    MAGIC = 0x31595341

    def __init__(self):
        self.fd = None

    def block(self):
        OUT["seq"] = OUT["seq"] + 1 & 0xFFFFFFFF
        d = struct.pack(self.FMT, self.MAGIC, OUT["seq"], time.monotonic_ns(), OUT["trig"], OUT["gate"], OUT["note"] + 12 * V["oct"],
                        1 - V["vel"] / 100 * (1 - OUT["vel"]), S["bend"] * V["bend"], min(1.0, V["mod"] / 100 + S["wheel"]),
                        *(V[k] for k in ENGINE), 0)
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
                S["error"] = f"note non transmise au moteur : {e.strerror or e}"


VOICE_OUT = Voice()


def pick():
    """Touche entendue, selon la priorité : la dernière, la plus grave ou la plus aiguë."""
    if not STACK:
        return None
    return STACK[-1] if V["prio"] == 0 else (min if V["prio"] == 1 else max)(STACK, key=lambda k: k["note"])


def sound(new=False):
    """Note à jouer après un changement du clavier. new : une touche vient d'être enfoncée."""
    k = pick()
    if k is None:
        OUT["gate"] = 0
    else:
        if new and (not OUT["gate"] or V["trig"]):       # lié : l'enveloppe ne repart qu'après un silence
            OUT["trig"] = OUT["trig"] + 1 & 0xFFFFFFFF
        if new or k["note"] != OUT["note"]:
            OUT["note"], OUT["vel"] = k["note"], k["vel"]
        OUT["gate"] = 1
    VOICE_OUT.write()
    CHANGED.set()


def key_on(note, vel, src):
    with LOCK:
        STACK[:] = [k for k in STACK if k["held"] and (k["note"], k["src"]) != (note, src)]       # tenues par la pédale : remplacées
        STACK.append({"note": note, "vel": min(1.0, max(0.0, vel)), "src": src, "held": True})
        del STACK[:-32]
        sound(new=pick()["note"] == note)


def key_off(note, src):
    with LOCK:
        n = len(STACK)
        for k in [k for k in STACK if (k["note"], k["src"]) == (note, src)]:
            if S["pedal"] and sum(x["held"] for x in STACK) == 1:                 # pédale : la dernière touche sonne encore
                k["held"] = False
            else:
                STACK.remove(k)
        if len(STACK) != n:
            sound()


def release(src=None):
    """Tout relâcher (src : seulement les touches de cette origine)."""
    with LOCK:
        if src is None:
            WEB.clear()
        if src in (None, "midi"):
            S["pedal"], S["bend"], S["wheel"] = False, 0.0, 0.0
        STACK[:] = [k for k in STACK if src is not None and k["src"] != src]
        sound()


def pedal(on):
    with LOCK:
        S["pedal"] = on
        if not on and any(not k["held"] for k in STACK):
            STACK[:] = [k for k in STACK if k["held"]]
            sound()


def web_keys(who, notes, vel):
    """Touches tenues par une page : la liste entière à chaque fois, renouvelée chaque seconde ; page disparue : relâchées."""
    with LOCK:
        old = WEB.get(who, (0, []))[1]
        if notes:
            if who not in WEB and len(WEB) >= 16:
                raise ValueError("trop de pages jouent en même temps")
            WEB[who] = time.monotonic() + WEB_S, notes
        else:
            WEB.pop(who, None)
        for n in notes:
            if n not in old:
                key_on(n, vel, who)
        for n in old:
            if n not in notes:
                key_off(n, who)


# ------------------------------------------------------------------ commandes : page, console, plugin MIDI
def put(patch):
    with LOCK:
        new = {k: clean(k, v) for k, v in patch.items()}
        if all(V[k] == v for k, v in new.items()):
            return
        V.update(new)
        if "prio" in new and STACK:
            sound()
        current()
        VOICE_OUT.write()
        touched()


def preset(n, store=False, name=""):
    if type(n) is not int or not 1 <= n <= len(PRESETS):
        raise ValueError(f"préréglage : 1 à {len(PRESETS)}")
    with LOCK:
        if store:
            PRESETS[n - 1] = {"name": name.strip()[:24] or f"Préréglage {n}", "values": {k: V[k] for k in PATCH}}
            S["last"] = f"Préréglage {n} enregistré"
        else:
            V.update(PRESETS[n - 1]["values"])
            S["last"] = f"Préréglage {n} : {PRESETS[n - 1]['name']}"
        current()
        VOICE_OUT.write()
        touched()
    if store:
        save()
    ap.log(S["last"])


def command(d):
    """Commande JSON. {"set": {réglage: valeur}} ; {"keys": [notes tenues], "vel": 0 à 1, "id": page} ; {"bend": -1 à 1} ;
    {"preset": n} ; {"save": n, "name": nom} ; {"step": ±1} (préréglage suivant) ; {"panic": 1} ; {"reset": 1} ; {"factory": 1} ;
    {"learn": réglage ou null} ; {"cc": {réglage: numéro ou null}}. ValueError si elle est mal faite."""
    if not isinstance(d, dict):
        raise ValueError("commande invalide")
    if "keys" in d:
        notes, who, vel = d["keys"], d.get("id"), d.get("vel", .8)
        if not isinstance(notes, list) or len(notes) > 16 or not all(type(n) is int and 0 <= n <= 127 for n in notes) \
                or not isinstance(who, str) or not re.fullmatch(r"[\w-]{1,24}", who) or who == "midi" \
                or not number(vel):
            raise ValueError("touches invalides")
        web_keys(who, notes, vel)
    if "bend" in d:
        x = d["bend"]
        if not number(x):
            raise ValueError("molette invalide")
        with LOCK:
            S["bend"], S["bend_end"] = min(1.0, max(-1.0, x)), time.monotonic() + WEB_S if x else 0.0
            VOICE_OUT.write()
    if "set" in d:
        if not isinstance(d["set"], dict):
            raise ValueError("réglages invalides")
        put(d["set"])
    if d.get("preset") is not None:
        preset(d["preset"])
    if d.get("save") is not None:
        preset(d["save"], True, str(d.get("name") or ""))
    if d.get("step") in (1, -1):
        n = len(PRESETS)
        preset((S["preset"] - 1 + d["step"]) % n + 1 if S["preset"] else 1 if d["step"] > 0 else n)
    if d.get("panic"):
        release()
        S["last"] = "Tout relâché"
    if d.get("reset"):
        put({k: DEFAULT[k] for k in PARAMS if k != "level"})
        S["last"] = "Réglages par défaut"
    if d.get("factory"):
        with LOCK:
            PRESETS[:] = stock()
            current()
        S["last"] = "Préréglages d'usine remis"
        save()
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


def listens(ch):
    if CHANNEL == "auto":
        return ch != 9
    return CHANNEL in ("0", str(ch + 1))


def midi(ev, direct=True):
    """Message du clavier. direct : lu ici ; sinon transmis par le plugin MIDI, qui a déjà fait le tri et garde les boutons."""
    typ, ch, a = ev[:3]
    b = ev[3] if len(ev) > 3 else 0
    if typ == 0xB0 and direct:                           # boutons : tous les canaux (le MPK en change avec ses programmes)
        if S["learn"] and a not in (120, 121, 123):
            S["last"] = f"CC {a} associé"
            assign(S["learn"], a)
            S["learn"] = None
        k = next((k for k, n in list(CC.items()) if n == a), None)
        if k:
            return put({k: from_pos(k, b / 127)})
    if direct and not listens(ch):
        return
    if typ == 0x90 and b:
        key_on(a, b / 127, "midi")
    elif typ in (0x80, 0x90):
        key_off(a, "midi")
    elif typ == 0xE0:
        x = (a | b << 7) - 8192
        with LOCK:
            S["bend"], S["bend_end"] = x / (8191 if x > 0 else 8192), 0.0
            VOICE_OUT.write()
    elif typ == 0xB0 and a == 1:
        with LOCK:
            S["wheel"] = b / 127
            VOICE_OUT.write()
    elif typ == 0xB0 and a == 64:
        pedal(b >= 64)
    elif typ == 0xB0 and a in (120, 123):
        release("midi")


def devices():
    """Claviers MIDI branchés : [(chemin, nom)]."""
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
    """Lit le clavier tant que le plugin MIDI ne tourne pas : il en a l'usage exclusif, et transmet alors les touches."""
    fd, parser, t = None, None, 0.0
    while not ap.stopping.is_set():
        if time.monotonic() - t >= 1:
            t = time.monotonic()
            mp = midi_plugin()
            if mp is not None and fd is not None:
                os.close(fd)
                fd, S["device"] = None, None
                release("midi")
                ap.log("Clavier laissé au plugin Surface de contrôle MIDI")
            if mp is None and S["fwd"] is not None:           # plugin MIDI arrêté : ses touches aussi
                release("midi")
            S["fwd"] = mp
            if mp is None and fd is None:
                devs = devices()
                d = next((d for d in devs if DEVICE.lower() in ("auto", "") or DEVICE.lower() in d[1].lower()), None)
                if d:
                    try:
                        fd, parser = os.open(d[0], os.O_RDONLY | os.O_NONBLOCK), Parser()
                        S["device"], S["error"] = d[1], ""
                        CHANGED.set()
                        ap.log(f"Clavier MIDI : {d[1]} ({d[0]})")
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
            ap.log(f"Clavier MIDI perdu ({S['device']} : {e.strerror or e})")
            os.close(fd)
            fd, S["device"] = None, None
            release("midi")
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
        except Exception as e:                           # aucun message ne doit arrêter ce fil : plus de carte ni de touches
            ap.log("Commande ignorée :", e)


# ------------------------------------------------------------------ état publié
def engine():
    """Moteur audio : (état, conseil affiché)."""
    lv = ap.level()
    if lv is None:
        return "off", "Moteur audio arrêté"
    if "synth" not in lv:
        return "old", "Moteur audio trop ancien : il ne connaît pas le synthé, le mettre à jour"
    proto = lv.get("proto")                              # version du bloc attendue ; sans elle : moteur d'avant ce relevé
    n = proto.get("synth") if isinstance(proto, dict) else None
    if isinstance(n, int) and n != VOICE_OUT.MAGIC:      # bloc refusé sans un mot : muet. Le chiffre de version est l'octet de poids fort
        return ("old", "Moteur audio à mettre à jour : il attend un plugin plus ancien") if n < VOICE_OUT.MAGIC else ("plugin", "Plugin à mettre à jour : le moteur audio en attend un plus récent")
    if lv.get("stall"):
        return "stall", "Moteur sans horloge de la carte son : le synthé reste muet"
    zones = lv.get("zones")
    if isinstance(zones, list) and zones and not any(z.get("eq") for z in zones if isinstance(z, dict)):
        return "zones", "Aucune zone n'a ses traitements allumés : le synthé ne s'entendra pas"
    return "ok", ""


def keyboard():
    """D'où viennent les touches : texte affiché, et s'il y a un clavier."""
    mp = S["fwd"]
    if S["device"]:
        return S["device"], True
    if mp is None:
        return "Aucun clavier MIDI branché", False
    if not mp.get("synth"):
        return "Mettre à jour le plugin Surface de contrôle MIDI : il ne transmet pas les touches", False
    return ("Par la surface de contrôle MIDI", True) if mp.get("connected") else ("Aucun clavier MIDI branché", False)


def state():
    with LOCK:
        text, on = keyboard()
        return {"t": time.time(), "v": dict(V), "preset": S["preset"], "names": [p["name"] for p in PRESETS],
                "note": OUT["note"] if OUT["gate"] else None, "keys": sorted({k["note"] for k in STACK if k["src"] == "midi"}),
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
    """Signe de vie pour le moteur, touches des pages disparues relâchées, enregistrement différé."""
    while not ap.stopping.wait(.5):
        now = time.monotonic()
        for who in [w for w, (end, _) in list(WEB.items()) if now > end]:
            web_keys(who, [], 0)
        if S["bend_end"] and now > S["bend_end"]:
            S["bend"], S["bend_end"] = 0.0, 0.0
        VOICE_OUT.write()
        if S["dirty"] and now - S["dirty"] > 5:
            save()


def publisher():
    while not ap.stopping.is_set():
        CHANGED.wait(1)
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
    protocol_version = "HTTP/1.1"                        # connexion gardée : les notes partent sans attendre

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
        if path == "/api/synth":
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
        if self.path.split("?", 1)[0] != "/api/synth":
            return self.send(404, {"error": "introuvable"})
        if self.headers.get("X-Synth") != "1":           # requête venue d'un autre site
            return self.send(403, {"error": "en-tête X-Synth manquant"})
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


NOTES = "C C♯ D D♯ E F F♯ G G♯ A A♯ B".split()


def main():
    load()
    VOICE_OUT.write()
    ap.log(f"Synthé : clavier {DEVICE}, canal {CHANNEL}, page sur le port {WEB_PORT}")
    gc.collect()
    gc.freeze()                                          # objets du démarrage : plus relus à chaque ramassage (une note attendrait)
    for f in (beat, publisher, listener, reader, serve):
        threading.Thread(target=f, daemon=True).start()
    last = -9.0
    try:
        while not ap.stopping.wait(.2):
            act = ap.command()
            if act:
                try:
                    command({"preset": int(act[6:])} if re.fullmatch(r"preset\d", act) else {act: 1} if act in ("panic", "factory") else {})
                except ValueError as e:
                    ap.log("Action refusée :", e)
                last = -9.0
            if time.monotonic() - last < 2:
                continue
            last = time.monotonic()
            was = S["engine"], S["hint"]
            S["engine"], S["hint"] = engine()
            if (S["engine"], S["hint"]) != was:
                CHANGED.set()
            text, on = keyboard()
            hint = S["error"] or S["hint"]
            n = OUT["note"] + 12 * V["oct"]
            name = NOTES[n % 12] + str(n // 12 - 1)              # do du milieu : C4
            ap.status(hint or (f"Joue la note {name}" if OUT["gate"] else "Prêt"), not hint or (None if S["engine"] == "off" else False),
                      data={"preset": S["preset"]}, Clavier=text,
                      Préréglage=f"{S['preset']}. {PRESETS[S['preset'] - 1]['name']}" if S["preset"] else "réglage modifié")
    finally:
        with LOCK:
            STACK.clear()
            sound()
        if S["dirty"]:
            save()


if __name__ == "__main__":
    main()
