"""Basse acid Bass33 : une ligne de basse, avec son séquenceur de 16 pas, jouée depuis sa page (port
8945), depuis sa carte dans la console d'AudioPiTx, ou au clavier d'un contrôleur MIDI USB (Akai MPK mini…).

Le son et le séquenceur sont calculés par le moteur audio (bass33.h, dans ce dossier) : les pas y sont comptés en trames, rien
ici ne peut les faire trembler. Ici : le clavier, les motifs, les réglages, les préréglages et la page. La note, le motif et
les réglages en cours sont écrits d'un bloc dans RUN_DIR/voice, que le moteur relit à chaque période ; sans signe de vie
pendant 2 s, il se tait.

Horloge, la même pour les plugins à séquenceur : un repère (start, pas, tempo), « ce pas tombe à cet instant », écrit un peu
d'avance. Changer le tempo pose un nouveau repère sur un pas à venir. Synchro (réglage « sync ») : les instruments qui l'ont en
service partagent leur tempo et leur mesure (ap.Tempo) ; un motif part alors au début de la mesure des autres.

Un périphérique MIDI n'a qu'un lecteur à la fois : si le plugin « Surface de contrôle MIDI » tourne, c'est lui qui tient le
clavier, et il transmet ici les touches, le joystick et les changements de programme. Sinon ce plugin le lit lui-même.
Changement de programme (Program Change) reçu : 1 à 16, motif ; 17 à 24, préréglage de son.

RUN_DIR/keys.sock (Unix, datagrammes) reçoit du plugin MIDI et de la page web d'AudioPiTx :
    m + octets MIDI          message du clavier
    j + JSON                 commande de la page (voir command())
    h                        le tempo commun a changé (voir ap.Tempo)
RUN_DIR/state.json : l'état complet, pour la carte de la console et le plugin MIDI.
"""
import gc, glob, json, math, os, random, re, select, socket, struct, threading, time, zlib
from http.server import BaseHTTPRequestHandler
import audiopitx_plugin as ap

DEVICE = (ap.setting("DEVICE", "auto") or "auto").strip()
CHANNEL = ap.setting("CHANNEL", "auto")
WEB_PORT = ap.setting("WEB_PORT", 8945, int)
HERE = os.path.dirname(os.path.abspath(__file__))
SAVE_FILE = os.path.join(ap.STATE_DIR, "bass33.json")
VOICE = os.path.join(ap.RUN_DIR, "voice")
STATE = os.path.join(ap.RUN_DIR, "state.json")
SOCK = os.path.join(ap.RUN_DIR, "keys.sock")
MIDI_RUN = os.environ.get("AUDIOPITX_MIDI_RUN") or os.path.join(os.path.dirname(ap.RUN_DIR.rstrip("/\\")), "audiopitx-plugin-midi")

# ------------------------------------------------------------------ réglages
# clé -> (minimum, maximum, courbe d'un bouton, pas, valeur de départ) ; courbe : lin ou log (géométrique).
# Les 11 premiers vont au moteur, dans cet ordre (enum de bass33.h) ; les autres restent ici.
PARAMS = {
    "level": (-60, -3, "lin", .5, -12), "tune": (-1200, 1200, "lin", 5, 0), "wave": (0, 1, "lin", 1, 0),
    "cut": (100, 5000, "log", 0, 420), "res": (0, 100, "lin", 1, 70), "env": (0, 100, "lin", 1, 50),
    "decay": (100, 3000, "log", 0, 400), "acc": (0, 100, "lin", 1, 60),
    "drive": (0, 100, "lin", 1, 10), "slide": (10, 400, "log", 0, 60), "shuf": (50, 75, "lin", 1, 50),
    # séquenceur et clavier
    "tempo": (40, 240, "lin", .5, 128), "trans": (-24, 24, "lin", 1, 0),
    "kb": (0, 1, "lin", 1, 1), "oct": (-3, 3, "lin", 1, -1), "force": (1, 127, "lin", 1, 105),
    "sync": (0, 1, "lin", 1, 0),                         # tempo et mesure communs avec les autres instruments
}
ENGINE = list(PARAMS)[:11]
PATCH = ("wave", "cut", "res", "env", "decay", "acc", "drive", "slide")        # dans un préréglage de son ; le reste ne bouge pas
DEFAULT = {k: p[4] for k, p in PARAMS.items()}
FACTORY = [(n, dict(zip(PATCH, v))) for n, v in (
    ("Acide classique", (0, 420, 72, 50, 400, 65, 10, 60)), ("Carré rond", (1, 380, 45, 35, 600, 50, 5, 70)),
    ("Hurlante", (0, 650, 96, 62, 300, 85, 35, 60)), ("Sous-marine", (0, 160, 20, 25, 900, 40, 0, 80)),
    ("Caoutchouc", (1, 260, 80, 58, 180, 70, 15, 90)), ("Pincée", (0, 300, 60, 75, 110, 75, 5, 45)),
    ("Saturée", (0, 520, 82, 55, 450, 80, 85, 60)), ("Carré acide", (1, 480, 90, 66, 350, 80, 45, 75)))]
CC_DEFAULT = {"cut": 70, "res": 71, "env": 72, "decay": 73, "acc": 74, "drive": 75, "tempo": 76, "level": 77}      # ceux du MPK mini

# ------------------------------------------------------------------ motifs
# Un pas, comme dans bass33.h : note MIDI, sorte << 8 (0 silence, 1 note, 2 note d'avant prolongée), accent 1024, glissé 2048
NOTE, TIE, ACC, SLIDE = 1 << 8, 2 << 8, 1 << 10, 1 << 11
LOW, HIGH, NPAT = 24, 72, 16                             # do 1 à do 5
STEP0 = 36                                               # note d'un pas jamais réglé


def motif(txt):
    """« 33A 33 45g - ~ » : note, puis A accent, g glissé vers la suivante, B les deux ; - silence ; ~ note d'avant prolongée."""
    out, last = [], STEP0
    for w in txt.split():
        m = re.fullmatch(r"(\d+)([AgB]?)", w)
        last = int(m[1]) if m else last
        out.append(last | (NOTE | ACC * (m[2] in ("A", "B")) | SLIDE * (m[2] in ("g", "B")) if m else TIE if w == "~" else 0))
    return {"len": len(out), "steps": out + [STEP0] * (16 - len(out))}


STOCK = [motif(t) for t in (
    "33A 33 45g 33 - 33A 36g 33 45 - 33A 33g 31 33 - 43A",
    "36 - 36A 48g 36 - 39g 36 36A - 34 36g 48 36 - 34A",
    "33 33 33A 33 45g 33 33A 40 33 33g 45A 33 43g 45 33A 31",
    "38A - - 38 - 50g 38 - 41A - 38 - 36g 38 - 50A",
    "31 31A - 43g 31 34 - 31A 46g 43 31 - 31A 29g 31 -",
    "40A 40g 52 - 40 43A - 40g 47 40 - 40A 38 40g 52A -",
    "36 ~ 36A - 36g 43 ~ - 36A ~ 48g 46 43 - 36 -",
    "33A - 33 33g 45 - 44g 45A - 33 - 33A 40g 41 40 -",
    "29A 29 - 41g 29 - 32A 29 - 29g 36 - 34A 29 41g 29",
    "35 35A 47g 35 35 38g 35A - 35 47A 35g 45 47 - 35A 42",
    "33A - - 33 - - 33A - - 45g 33 - 36A - 38 -",
    "36g 48A 36g 48 36g 46A 36g 46 36g 43A 36g 43 36g 41A 36g 39",
    "- 33 - 33A - 33 - 45A - 33 - 33A - 36 - 43B",
    "38A 38g 50 38 53g 50A 38 - 38 48g 50A 38 45 - 38B 41",
    "33A 45g 33 40A 45g 33 43A 45g 33 40A 45g 33",
    "- - - - - - - - - - - - - - - -")]
SCALES = ((0, 3, 5, 7, 10), (0, 1, 3, 5, 7, 8, 10), (0, 2, 3, 5, 7, 8, 10))


def alea():
    """Motif tiré au sort : une gamme mineure, surtout la tonique, des octaves, quelques accents et glissés."""
    root, scale, out = random.choice((31, 33, 34, 36, 38)), random.choice(SCALES), []
    for i in range(16):
        r = random.random()
        n = root + (0 if r < .45 else random.choice(scale)) + 12 * (random.random() < .28)
        kind = NOTE if i == 0 or random.random() < .78 else 0
        out.append(n | kind | (kind and ACC * (random.random() < .3) | SLIDE * (random.random() < .24)))
    return {"len": 16, "steps": out}


def clean_pattern(d):
    """Motif vérifié ; ValueError s'il est mal fait."""
    if not isinstance(d, dict) or type(d.get("len")) is not int or not 1 <= d["len"] <= 16 or not isinstance(d.get("steps"), list) \
            or len(d["steps"]) != 16 or not all(type(x) is int and LOW <= x & 127 <= HIGH and x >> 8 & 3 < 3 and not x & ~0xF7F for x in d["steps"]):
        raise ValueError("motif invalide")
    return {"len": d["len"], "steps": list(d["steps"])}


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
    return clean(k, lo * (hi / lo) ** x if curve == "log" else lo + (hi - lo) * x)


# ------------------------------------------------------------------ état
LOCK = threading.RLock()
SAVING = threading.Lock()                                # un enregistrement à la fois
UNSAVED = [""]                                           # l'erreur affichée quand il a échoué
V = dict(DEFAULT)                                        # réglages en cours
PRESETS = []                                             # sons : [{"name", "values"}]
PATS = []                                                # motifs : [{"len", "steps"}]
CC = dict(CC_DEFAULT)
S = {"device": None, "error": "", "learn": None, "engine": "", "hint": "", "preset": 0, "pat": 1, "dirty": 0.0, "last": "",
     "wheel": 0.0, "bend": 0.0, "fwd": None}
STACK = []                                               # touches tenues, dans l'ordre d'appui : {"note", "vel", "src"}
OUT = {"seq": 0, "trig": 0, "gate": 0, "note": 36, "acc": 0}
WEB = {}                                                 # pages qui jouent : identifiant -> (échéance, touches)
WEB_S = 3.0                                              # s : une page disparue lâche ses touches
CHANGED = threading.Event()                              # état à republier


def stock():
    return [{"name": n, "values": dict(v)} for n, v in FACTORY]


def load():
    PRESETS[:], PATS[:] = stock(), [clean_pattern(p) for p in STOCK]
    try:
        with open(SAVE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        for k, v in d.get("v", {}).items():
            if k in PARAMS:
                V[k] = clean(k, v)
        for i, p in enumerate(d.get("presets", [])[:len(PRESETS)]):
            PRESETS[i] = {"name": str(p["name"])[:24], "values": {k: clean(k, p["values"].get(k, DEFAULT[k])) for k in PATCH}}
        for i, p in enumerate(d.get("pats", [])[:NPAT]):
            PATS[i] = clean_pattern(p)
        S["pat"] = min(NPAT, max(1, int(d.get("pat", 1))))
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
        txt = json.dumps({"v": V, "presets": PRESETS, "pats": PATS, "pat": S["pat"], "cc": CC}, ensure_ascii=False)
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


# ------------------------------------------------------------------ horloge : le repère du séquenceur
LEAD = 40_000_000                                        # ns : avance d'un repère sur ce qu'il annonce
CLOCK = {"run": 0, "ref": (0, 0, 120.0), "next": None, "eng": None}        # repères : (start, pas, tempo) ; eng : relevé du moteur
RETIME = threading.Event()                               # tempo changé en jouant


def rate(ref):
    return ref[2] * 4 / 60e9                             # pas par ns


def position(now):
    """Pas en cours, fractionnaire. L'horloge de la carte son n'est pas tout à fait celle du Pi : le relevé du moteur fait foi."""
    n = CLOCK["next"]
    if n and now >= n[0]:
        CLOCK["ref"], CLOCK["next"] = n, None
    ref, e = CLOCK["ref"], CLOCK["eng"]
    if e and e[1] >= 0 and ref[0] <= e[3] <= now < e[3] + 5e9 and abs(e[1] - ref[1] - (e[3] - ref[0]) * rate(ref)) < 2:
        return e[1] + (now - e[3]) * rate(ref)
    return ref[1] + (now - ref[0]) * rate(ref)


def start():
    with LOCK:
        now = time.monotonic_ns()
        at = now + LEAD
        if V["sync"]:
            at, bpm = SYNC.start(V["tempo"], now)
            V["tempo"] = clean("tempo", bpm)
        CLOCK.update(run=1, ref=(at, 0, V["tempo"]), next=None, eng=None)
        VOICE_OUT.write()
        CHANGED.set()


def stop():
    with LOCK:
        CLOCK.update(run=0, next=None, eng=None)
        SYNC.stop()
        VOICE_OUT.write()
        CHANGED.set()


def retime():
    """Nouveau tempo en jouant : un repère sur un pas à venir. Renvoie False s'il faut y revenir : le précédent va être atteint."""
    with LOCK:
        now, t = time.monotonic_ns(), V["tempo"]
        p, n = position(now), CLOCK["next"]              # position() a pris le repère annoncé s'il est passé
        if not CLOCK["run"] or (n or CLOCK["ref"])[2] == t:
            return True
        n, ref = CLOCK["next"], CLOCK["ref"]
        if n:                                            # pas encore atteint : le même pas, au dernier tempo voulu
            if n[0] - now < LEAD / 3:
                return False
            CLOCK["next"] = (n[0], n[1], t)
        elif now < ref[0]:                               # pas encore parti
            return False
        else:
            k = math.ceil(p + LEAD * rate(ref))
            CLOCK["next"] = (now + round((k - p) / rate(ref)), k, t)
        VOICE_OUT.write()
        return True


def move(at, pas, bpm):
    """Tempo commun changé, ici ou sur un autre instrument : le repère de tous."""
    V["tempo"] = clean("tempo", bpm)
    touched()
    if CLOCK["run"]:
        now = time.monotonic_ns()
        position(now)
        CLOCK["next" if now >= CLOCK["ref"][0] else "ref"] = (at, pas, V["tempo"])


def jump(at, bpm):
    """Mesure des autres instruments : le motif reprend au pas 1 à cet instant. Renvoie le pas donné à cet instant, assez loin pour
    que le moteur y voie un autre départ (tb3_run)."""
    now, n = time.monotonic_ns(), PATS[S["pat"] - 1]["len"]
    p = max(0, position(now) + max(0, at - now) * rate(CLOCK["ref"]), CLOCK["next"][1] if CLOCK["next"] else 0)
    k = (math.floor(p / n) + 3) * n
    V["tempo"] = clean("tempo", bpm)
    CLOCK["next"] = (at, k, V["tempo"])
    touched()
    return k


def clock(now):
    """Pour SYNC.join : repère, position relevée, début du motif."""
    if not CLOCK["run"]:
        return None
    pos, n, e = position(now), PATS[S["pat"] - 1]["len"], CLOCK["eng"]
    at, pas, _ = CLOCK["next"] or CLOCK["ref"]
    first = int(e[4]) if e and e[1] >= 0 else 0
    return at, pas, None if CLOCK["next"] or now < at else (now, pos), first + math.floor(max(0, pos - first) / n) * n


SYNC = ap.Tempo(move, jump)


def pacer():
    while not ap.stopping.is_set():
        if RETIME.wait(1):
            RETIME.clear()
            while not retime() and not ap.stopping.wait(.01):
                pass


# ------------------------------------------------------------------ note et motif joués -> moteur
class Voice:
    """Le bloc lu par le moteur (tb3_msg_t de bass33.h) : écrit d'un seul appel, sa somme de contrôle écarte une lecture au
    milieu d'une écriture."""
    FMT = "<IIqqIIfIIIIffI11f16I"
    MAGIC = 0x31334254

    def __init__(self):
        self.fd = None

    def block(self):
        OUT["seq"] = OUT["seq"] + 1 & 0xFFFFFFFF
        at, pas, tempo = CLOCK["next"] or CLOCK["ref"]
        p, v = PATS[S["pat"] - 1], dict(V)
        x = 3 * S["wheel"] + 2 * S["bend"]               # joystick : ouvre ou ferme le filtre, en octaves
        if x:
            v["cut"] = min(5000.0, max(100.0, V["cut"] * 2 ** x))
        steps = [x & ~127 | min(127, max(0, (x & 127) + V["trans"])) for x in p["steps"]]
        d = struct.pack(self.FMT, self.MAGIC, OUT["seq"], time.monotonic_ns(), at, pas, CLOCK["run"], tempo, S["pat"], p["len"],
                        OUT["trig"], OUT["gate"], min(127, max(0, OUT["note"] + 12 * V["oct"])), OUT["acc"], 0, *(v[k] for k in ENGINE), *steps)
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


def sound(new=False):
    """Note à jouer après un changement du clavier : la dernière touche. new : une touche vient d'être enfoncée."""
    if not STACK:
        OUT["gate"] = 0
    else:
        k = STACK[-1]
        if new and not OUT["gate"]:                      # liée à une touche tenue : elle glisse, sans départ
            OUT["trig"] = OUT["trig"] + 1 & 0xFFFFFFFF
            OUT["acc"] = int(k["vel"] * 127 >= V["force"])
        OUT["note"], OUT["gate"] = k["note"], 1
    VOICE_OUT.write()
    CHANGED.set()


def key_on(note, vel, src):
    with LOCK:
        if CLOCK["run"] and V["kb"]:                     # le motif tourne : la touche le transpose (do 3 : tel quel)
            return put({"trans": note - 48})
        STACK[:] = [k for k in STACK if (k["note"], k["src"]) != (note, src)]
        STACK.append({"note": note, "vel": min(1.0, max(0.0, vel)), "src": src})
        del STACK[:-32]
        sound(new=True)


def key_off(note, src):
    with LOCK:
        n = len(STACK)
        STACK[:] = [k for k in STACK if (k["note"], k["src"]) != (note, src)]
        if len(STACK) != n:
            sound()


def release(src=None):
    """Tout relâcher (src : seulement les touches de cette origine)."""
    with LOCK:
        if src is None:
            WEB.clear()
        if src in (None, "midi"):
            S["bend"], S["wheel"] = 0.0, 0.0
        STACK[:] = [k for k in STACK if src is not None and k["src"] != src]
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
def link(on):
    """Synchro mise ou coupée."""
    now = time.monotonic_ns()
    if on:
        SYNC.join(V["tempo"], now, clock(now))
    else:
        SYNC.leave()
    S["last"] = "Synchro coupée" if not on else "Synchro : avec les autres instruments" if SYNC.others else "Synchro : aucun autre instrument pour l'instant"


def put(patch):
    with LOCK:
        new = {k: clean(k, v) for k, v in patch.items()}
        if all(V[k] == v for k, v in new.items()):
            return
        V.update(new)
        current()
        if "sync" in new:
            link(new["sync"])
        if "tempo" in new:
            if V["sync"]:                                # pour tous les instruments : move() donne le repère
                V["tempo"] = clean("tempo", SYNC.set(V["tempo"], time.monotonic_ns()))
            else:
                RETIME.set()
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


def pattern(n):
    """Motif joué ; en marche, le moteur attend la fin de celui en cours."""
    if type(n) is not int or not 1 <= n <= NPAT:
        raise ValueError(f"motif : 1 à {NPAT}")
    with LOCK:
        S["pat"], S["last"] = n, f"Motif {n}"
        VOICE_OUT.write()
        touched()


def edit(n, p):
    if type(n) is not int or not 1 <= n <= NPAT:
        raise ValueError(f"motif : 1 à {NPAT}")
    p = clean_pattern(p)
    with LOCK:
        PATS[n - 1] = p
        VOICE_OUT.write()
        touched()


def command(d):
    """Commande JSON. {"set": {réglage: valeur}} ; {"run": 1, 0 ou "toggle"} ; {"pattern": n} ; {"pstep": ±1} (motif suivant) ;
    {"edit": {"n": motif, "len": pas, "steps": [16 pas]}} ; {"alea": motif} (tiré au sort) ; {"copy": n} (motif en cours vers n) ;
    {"keys": [notes tenues], "vel": 0 à 1, "id": page} ; {"preset": n} ; {"save": n, "name": nom} ; {"step": ±1} (préréglage
    suivant) ; {"wave": "toggle"} (dent de scie ou carré) ; {"panic": 1} ; {"reset": 1} ; {"factory": 1} ; {"learn": réglage ou null} ; {"cc": {réglage: numéro ou null}}.
    ValueError si elle est mal faite."""
    if not isinstance(d, dict):
        raise ValueError("commande invalide")
    if "keys" in d:
        notes, who, vel = d["keys"], d.get("id"), d.get("vel", .8)
        if not isinstance(notes, list) or len(notes) > 16 or not all(type(n) is int and 0 <= n <= 127 for n in notes) \
                or not isinstance(who, str) or not re.fullmatch(r"[\w-]{1,24}", who) or who == "midi" \
                or not number(vel):
            raise ValueError("touches invalides")
        web_keys(who, notes, vel)
    if "set" in d:
        if not isinstance(d["set"], dict):
            raise ValueError("réglages invalides")
        put(d["set"])
    if d.get("edit") is not None:
        if not isinstance(d["edit"], dict):
            raise ValueError("motif invalide")
        edit(d["edit"].get("n"), d["edit"])
    if d.get("alea") is not None:
        edit(d["alea"], alea())
        S["last"] = f"Motif {d['alea']} tiré au sort"
    if d.get("copy") is not None:
        edit(d["copy"], PATS[S["pat"] - 1])
        pattern(d["copy"])
        S["last"] = f"Copié dans le motif {d['copy']}"
    if d.get("pattern") is not None:
        pattern(d["pattern"])
    if d.get("pstep") in (1, -1):
        pattern((S["pat"] - 1 + d["pstep"]) % NPAT + 1)
    if d.get("run") is not None:
        if d["run"] not in (0, 1, "toggle"):
            raise ValueError("commande invalide")
        (start if (not CLOCK["run"] if d["run"] == "toggle" else d["run"]) else stop)()
    if d.get("preset") is not None:
        preset(d["preset"])
    if d.get("save") is not None:
        preset(d["save"], True, str(d.get("name") or ""))
    if d.get("step") in (1, -1):
        n = len(PRESETS)
        preset((S["preset"] - 1 + d["step"]) % n + 1 if S["preset"] else 1 if d["step"] > 0 else n)
    if d.get("wave") == "toggle":
        put({"wave": 1 - V["wave"]})
    if d.get("panic"):
        stop()
        release()
        S["last"] = "Tout arrêté"
    if d.get("reset"):
        put({k: DEFAULT[k] for k in PARAMS if k not in ("level", "tempo", "sync")})
        S["last"] = "Réglages par défaut"
    if d.get("factory"):
        with LOCK:
            PRESETS[:], PATS[:] = stock(), [clean_pattern(p) for p in STOCK]
            current()
            VOICE_OUT.write()
        S["last"] = "Sons et motifs d'usine remis"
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
    if typ == 0xC0:                                      # changement de programme, tous canaux : motif, puis son
        if a < NPAT:
            pattern(a + 1)
        elif a - NPAT < len(PRESETS):
            preset(a - NPAT + 1)
        return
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
    elif typ == 0xE0 or typ == 0xB0 and a == 1:          # joystick
        x = (a | b << 7) - 8192
        with LOCK:
            S["bend" if typ == 0xE0 else "wheel"] = x / 8192 if typ == 0xE0 else b / 127
            VOICE_OUT.write()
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
    elif buf == b"h":
        together()


def together():
    """Ce que les autres instruments calés ont changé."""
    with LOCK:
        if V["sync"]:
            was = CLOCK["ref"], CLOCK["next"], V["tempo"]
            SYNC.follow(time.monotonic_ns())
            if was != (CLOCK["ref"], CLOCK["next"], V["tempo"]):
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
        except Exception as e:                           # aucun message ne doit arrêter ce fil : plus de carte ni de touches
            ap.log("Commande ignorée :", e)


# ------------------------------------------------------------------ état publié
def engine():
    """Moteur audio : (état, conseil affiché)."""
    lv = ap.level()
    if lv is None:
        return "off", "Moteur audio arrêté"
    if "bass33" not in lv:
        return "old", "Moteur audio trop ancien : il ne connaît pas la basse acid, le mettre à jour"
    proto = lv.get("proto")                              # version du bloc attendue ; sans elle : moteur d'avant ce relevé
    n = proto.get("bass33") if isinstance(proto, dict) else None
    if isinstance(n, int) and n != VOICE_OUT.MAGIC:      # bloc refusé sans un mot : muet. Le chiffre de version est l'octet de poids fort
        return ("old", "Moteur audio à mettre à jour : il attend un plugin plus ancien") if n < VOICE_OUT.MAGIC else ("plugin", "Plugin à mettre à jour : le moteur audio en attend un plus récent")
    if lv.get("stall"):
        return "stall", "Moteur sans horloge de la carte son : la basse reste muette"
    zones = lv.get("zones")
    if isinstance(zones, list) and zones and not any(z.get("eq") for z in zones if isinstance(z, dict)):
        return "zones", "Aucune zone n'a ses traitements allumés : la basse ne s'entendra pas"
    return "ok", ""


def listen():
    """Position relevée par le moteur, pendant que le motif tourne : [sonne, pas, motif joué, instant, pas où il a commencé]."""
    x = (ap.level() or {}).get("bass33")
    if isinstance(x, list) and len(x) == 5 and all(number(v) for v in x):
        with LOCK:
            CLOCK["eng"] = x if CLOCK["run"] else None
            position(time.monotonic_ns())                # repère atteint : il n'attend plus
            if CLOCK["run"] and not CLOCK["next"] and x[1] >= 0 and CLOCK["ref"][0] <= x[3] \
                    and abs(x[1] - CLOCK["ref"][1] - (x[3] - CLOCK["ref"][0]) * rate(CLOCK["ref"])) < 2:
                SYNC.mark(x[3], x[1])
                n = PATS[S["pat"] - 1]["len"]
                if V["sync"] and x[2] == S["pat"] and 16 % n == 0 and (x[4] + SYNC.base) % n:
                    SYNC.again(time.monotonic_ns())      # suivait un motif d'une autre longueur : remis sur la mesure des autres
                    VOICE_OUT.write()


def keyboard():
    """D'où viennent les touches : texte affiché, et s'il y a un clavier."""
    mp = S["fwd"]
    if S["device"]:
        return S["device"], True
    if mp is None:
        return "Aucun clavier MIDI branché", False
    if not mp.get("bass33"):
        return "Mettre à jour le plugin Surface de contrôle MIDI : il ne transmet pas les touches", False
    return ("Par la surface de contrôle MIDI", True) if mp.get("connected") else ("Aucun clavier MIDI branché", False)


def state():
    with LOCK:
        text, on = keyboard()
        e, p = CLOCK["eng"], PATS[S["pat"] - 1]
        pos = position(time.monotonic_ns()) if CLOCK["run"] else -1
        play, first = (int(e[2]), int(e[4])) if e and e[1] >= 0 and 1 <= e[2] <= NPAT else (S["pat"], 0)
        return {"t": time.time(), "v": dict(V), "preset": S["preset"], "names": [x["name"] for x in PRESETS],
                "run": CLOCK["run"], "pat": S["pat"], "len": p["len"], "steps": list(p["steps"]),
                "used": [int(any(x >> 8 & 3 for x in q["steps"][:q["len"]])) for q in PATS],
                "play": play, "plen": PATS[play - 1]["len"], "at": round(pos - first, 3) if pos >= 0 else -1,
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
        if CLOCK["run"]:
            listen()
            CHANGED.set()
        together()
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
        if path == "/api/bass33":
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
        if self.path.split("?", 1)[0] != "/api/bass33":
            return self.send(404, {"error": "introuvable"})
        if self.headers.get("X-Bass33") != "1":           # requête venue d'un autre site
            return self.send(403, {"error": "en-tête X-Bass33 manquant"})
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


def main():
    load()
    with LOCK:
        if V["sync"]:
            SYNC.join(V["tempo"], time.monotonic_ns())
    VOICE_OUT.write()
    ap.log(f"Basse acid : clavier {DEVICE}, canal {CHANNEL}, page sur le port {WEB_PORT}")
    gc.collect()
    gc.freeze()                                          # objets du démarrage : plus relus à chaque ramassage (une note attendrait)
    for f in (beat, pacer, publisher, listener, reader, serve):
        threading.Thread(target=f, daemon=True).start()
    acts = {"run": {"run": "toggle"}, "next": {"pstep": 1}, "prev": {"pstep": -1}, "panic": {"panic": 1}, "factory": {"factory": 1}}
    last = -9.0
    try:
        while not ap.stopping.wait(.2):
            act = ap.command()
            if act:
                try:
                    command({"preset": int(act[6:])} if re.fullmatch(r"preset\d", act) else acts.get(act, {}))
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
            ap.status(hint or (f"Motif {S['pat']} en marche, {V['tempo']:g} BPM" if CLOCK["run"] else "Prêt"),
                      not hint or (None if S["engine"] == "off" else False),
                      data={"preset": S["preset"], "pattern": S["pat"], "run": CLOCK["run"]}, Clavier=text, Motif=S["pat"],
                      Son=f"{S['preset']}. {PRESETS[S['preset'] - 1]['name']}" if S["preset"] else "réglage modifié")
    finally:
        CLOCK["run"] = 0
        with LOCK:
            SYNC.leave()
            STACK.clear()
            sound()
        if S["dirty"]:
            save()


if __name__ == "__main__":
    main()
