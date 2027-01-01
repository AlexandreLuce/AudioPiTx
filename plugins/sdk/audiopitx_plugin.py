"""Aide à l'écriture des plugins AudioPiTx (bibliothèque standard uniquement).

Un plugin tourne comme service systemd « audiopitx-plugin-ID », sous un utilisateur sans droits créé pour lui
(DynamicUser). Ce module est dans son PYTHONPATH :

    import audiopitx_plugin as ap

    ap.setting("SEUIL_DB", -50, float)     # réglage saisi dans la page web (variable d'environnement)
    ap.level()                             # niveaux publiés par le moteur audio (20 fois par seconde), ou None
    ap.status("Signal présent", ok=True, Niveau="-12 dBFS")   # état affiché dans la page web
    ap.command()                           # bouton d'action pressé dans la page web, ou None
    ap.eq()  /  ap.set_eq(b1_gain=3.0)     # égaliseur : lu, modifié (manifeste : "api": ["eq"])
    ap.plugins()  /  ap.plugin_command("recorder", "start")   # autres plugins ("api": ["plugins"])
    with ap.Audio() as audio:              # flux audio commun du moteur (après le gain et les égaliseurs)
        for pkt in audio:                  # pkt.pcm : octets PCM stéréo entrelacés (24 bits, petit-boutiste)
            ...                            # ap.Audio(bits=16) : 16 bits ; bits=32 : flux commun tel quel
    ap.stopping                            # threading.Event, levé à l'arrêt du service (SIGTERM)
    ap.web_guard(handler)                  # page du plugin : mêmes noms et même mot de passe que la page web
    ap.web_lang(handler, page)             # la page du plugin dans la langue choisie : dictionnaires lang/en.json, lang/de.json
    ap.Presets(…)  /  ap.effect(…)         # plugin d'effet : préréglages gardés dans un fichier, boucle de ses actions
    ap.Tempo(…)                            # instrument à séquenceur : même tempo et même mesure que les autres
    ap.usb()                               # clé ou disque USB (manifeste : "storage": ["usb"]) : dossier, place

Dossiers : ap.STATE_DIR (données conservées, /var/lib/private/audiopitx-plugin-ID), ap.RUN_DIR (tmpfs).
"""
import _thread, glob, http.client, json, math, os, re, signal, socket, threading, time, urllib.error, urllib.request
from collections import namedtuple

__version__ = "1.8.0"

PLUGIN_ID = os.environ.get("AUDIOPITX_PLUGIN_ID", "dev")
PLUGIN_DIR = os.environ.get("AUDIOPITX_PLUGIN_DIR") or os.getcwd()
STATE_DIR = os.environ.get("STATE_DIRECTORY") or os.path.join(PLUGIN_DIR, ".state")
RUN_DIR = os.environ.get("RUNTIME_DIRECTORY") or os.path.join(PLUGIN_DIR, ".run")
SHM = os.environ.get("AUDIOPITX_SHM", "/dev/shm")
LEVEL = os.path.join(SHM, "audiopitx-level")
# Flux audio commun écrit par le moteur audio (lecture seule), voir audiopitx_bus.py
BUS = os.environ.get("AUDIOPITX_BUS", "/run/audiopitx/audio")
STATUS = os.path.join(RUN_DIR, "status.json")
API = os.environ.get("AUDIOPITX_API", "http://127.0.0.1")
API_TOKEN = os.environ.get("AUDIOPITX_API_TOKEN", "")      # plugins qui déclarent "api" dans plugin.json
CMD = os.path.join(RUN_DIR, "cmd")
# Clé ou disque USB, montée par la page web ; état publié par elle (audiopitx_storage.py)
USB_MOUNT = os.environ.get("AUDIOPITX_USB_MOUNT", "/media/audiopitx/usb")
USB_STATE = os.environ.get("AUDIOPITX_USB_STATE", "/run/audiopitx/usb.json")


class _Stopping(threading.Event):
    """Arrêt demandé. « asked » est posé par le signal, sans verrou : il peut couper le programme au milieu de wait(),
    qui tient le verrou que set() demande ; le plugin restait alors bloqué, et systemd le tuait 90 s plus tard."""
    asked = False

    def is_set(self):
        return self.asked or super().is_set()

    def wait(self, timeout=None):
        try:
            return self.asked or super().wait(timeout) or self.asked
        except RuntimeError:                # verrou rendu à moitié quand le signal est arrivé : arrêt demandé, rien d'autre
            if self.asked:
                raise SystemExit(0) from None
            raise


stopping = _Stopping()


def _on_term(*_):
    stopping.asked = True
    _thread.start_new_thread(stopping.set, ())          # réveille les autres fils qui attendent
    raise SystemExit(0)


try:
    signal.signal(signal.SIGTERM, _on_term)
except ValueError:                          # importé hors du fil principal
    pass

for _d in (STATE_DIR, RUN_DIR):
    try:
        os.makedirs(_d, exist_ok=True)
    except OSError:
        pass


def log(*args):
    """Message dans le journal du plugin (visible dans la page web)."""
    print(*args, flush=True)


def setting(key, default=None, cast=str):
    """Réglage du plugin (déclaré dans plugin.json, saisi dans la page web). cast : str, int, float ou bool."""
    v = os.environ.get(key)
    if v is None or v == "":
        return default
    try:
        if cast is bool:
            return v.strip().lower() in ("1", "true", "yes", "oui", "on")
        return cast(v)
    except (TypeError, ValueError):
        return default


_WRITING = threading.Lock()                 # deux fils qui publient ensemble écrivaient dans le même fichier provisoire


def _write_atomic(path, txt):
    tmp = path + ".tmp"
    # état en UTF-8 quelle que soit la langue du système ; nom de fichier ou d'appareil au codage abîmé : « ? » à sa place
    with _WRITING, open(tmp, "w", encoding="utf-8", errors="replace") as f:
        f.write(txt)
        f.close()                           # avant de prendre son nom, et sous le verrou
        os.replace(tmp, path)


def status(text="", ok=True, data=None, choices=None, **items):
    """État affiché dans la carte du plugin : une phrase, une couleur (ok=True vert, False orange,
    None gris) et des lignes « clé : valeur ». La page le considère périmé au bout de 30 s : le
    republier régulièrement (même inchangé) si le plugin vit longtemps sans changement.
    data : petit dictionnaire (valeurs simples) lisible par les autres plugins, par exemple
    {"recording": True} ; non affiché.
    choices : listes des réglages de type texte qui déclarent "choices": true dans plugin.json, par exemple
    {"DEVICE": [["AA:BB:CC:DD:EE:FF", "Salon · mémorisé"]]} : la page en fait une liste déroulante (50 choix max)."""
    st = {"t": time.time(), "text": str(text), "ok": ok,
          "items": [[str(k).replace("_", " "), str(v)] for k, v in items.items()]}
    if data:
        st["data"] = data
    if choices:
        st["choices"] = choices
    try:
        _write_atomic(STATUS, json.dumps(st, ensure_ascii=False))
    except OSError as e:
        log("État non publié :", e)


def command():
    """Action demandée depuis la page web (identifiant déclaré dans plugin.json « actions »), ou None."""
    mine = CMD + ".lu"
    try:
        os.replace(CMD, mine)               # prise d'un coup : une action qui arrive pendant la lecture n'est pas effacée
        with open(mine, encoding="utf-8", errors="replace") as f:
            act = f.read().strip()
        os.unlink(mine)
        return act or None
    except OSError:
        return None


class ApiError(Exception):
    """Appel refusé ou impossible (page web arrêtée, droit "api" non déclaré, plugin inconnu…)."""


def api(method, path, body=None, timeout=3.0):
    """Appel de l'API de la page web d'AudioPiTx (JSON). Les droits viennent du champ "api" de plugin.json :
    "eq" (GET et POST /api/eq), "plugins" (GET /api/plugins, POST /api/plugins action « command »). Sans mot de
    passe sur la page web, tout est ouvert ; avec, seul ce qui est déclaré passe."""
    hdr = {"X-AudioPiTx": "1", "Content-Type": "application/json"}
    if API_TOKEN:
        hdr["X-AudioPiTx-Token"] = API_TOKEN
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(API + path, data, hdr, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error")
        except Exception:
            msg = None
        raise ApiError(msg or f"HTTP {e.code}") from None
    except (OSError, ValueError, http.client.HTTPException) as e:     # HTTPException : page web qui redémarre
        raise ApiError(str(e) or e.__class__.__name__) from None


_GUARD = {}                                 # (Authorization, nom, état du mot de passe) -> (code, instant) : 30 s
WEB_AUTH = os.environ.get("AUDIOPITX_WEB_AUTH", "/etc/default/audiopitx-web-auth")
SEC_HEADERS = (("X-Frame-Options", "DENY"), ("Content-Security-Policy", "frame-ancestors 'none'"),
               ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "same-origin"))


def web_server(port, handler, max_conn=48):
    """Serveur HTTP de la page d'un plugin (toutes les interfaces) : au plus max_conn connexions à la fois, la nouvelle
    est fermée au-delà. À lancer par .serve_forever() dans un fil. OSError si le port est pris."""
    from http.server import ThreadingHTTPServer     # ici : inutile en mémoire aux plugins sans page
    slots = threading.BoundedSemaphore(max_conn)

    class Server(ThreadingHTTPServer):
        daemon_threads = True

        def process_request(self, request, client_address):
            if not slots.acquire(blocking=False):
                return self.shutdown_request(request)
            try:
                super().process_request(request, client_address)
            except RuntimeError:                    # plus de fil possible
                slots.release()
                self.shutdown_request(request)

        def process_request_thread(self, request, client_address):
            try:
                super().process_request_thread(request, client_address)
            finally:
                slots.release()
    return Server(("0.0.0.0", port), handler)


def _auth_stamp():
    """Change dès que le mot de passe de la page est posé, changé ou retiré : son fichier, illisible d'ici, est alors
    remplacé d'un coup."""
    try:
        s = os.stat(WEB_AUTH)
        return s.st_mtime_ns, s.st_ino
    except OSError:                         # choix pas encore fait
        return None


def web_guard(handler):
    """À appeler au début de do_GET / do_POST de la page du plugin (http.server). Vérifie, auprès de la page web
    d'AudioPiTx, le nom sous lequel la page est ouverte (protection contre le DNS rebinding) et son mot de passe
    s'il y en a un (choisi dans la page, onglet Système). Renvoie True si la requête peut être servie ; sinon la réponse
    (401, 421 ou 503) est déjà envoyée."""
    auth = handler.headers.get("Authorization", "")
    host = handler.headers.get("Host", "")
    # état du mot de passe lu avant de demander à la page : une réponse gardée ne survit pas à un changement
    key, now = (auth, host, _auth_stamp()), time.monotonic()
    hit = _GUARD.get(key)
    if hit and now - hit[1] < 30:
        code = hit[0]
    else:
        # adresse du visiteur : la limite des essais de mot de passe compte par visiteur, pas pour tous à la fois
        hdr = {"X-AudioPiTx-Host": host, "X-AudioPiTx-Client": str(handler.client_address[0])}
        if auth:
            hdr["Authorization"] = auth
        try:
            with urllib.request.urlopen(urllib.request.Request(API + "/api/auth", headers=hdr), timeout=3) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        except (OSError, http.client.HTTPException, ValueError):
            code = 503                      # page web arrêtée : rien n'est servi sans elle
        if code not in (429, 503):          # trop d'essais : pas gardé, la page web dit quand réessayer
            if len(_GUARD) > 200:
                _GUARD.clear()
            _GUARD[key] = (code, now)
    if code == 200:
        return True
    msg = {401: "Mot de passe requis", 421: "Nom d'hôte non reconnu : ouvrir la page par l'adresse IP ou le nom du Pi",
           429: "Trop d'essais de mot de passe : réessayer dans une minute",
           503: "Page web d'AudioPiTx injoignable"}.get(code, "Accès refusé")
    body = msg.encode()
    handler.close_connection = True
    handler.send_response(code if code in (401, 421, 429, 503) else 403)
    if code == 401:
        handler.send_header("WWW-Authenticate", 'Basic realm="AudioPiTx"')
    if code == 429:
        handler.send_header("Retry-After", "60")
    handler.send_header("Content-Type", "text/plain; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    for k, v in SEC_HEADERS:
        handler.send_header(k, v)
    handler.end_headers()
    if handler.command != "HEAD":
        handler.wfile.write(body)
    return False


_LANGS = {}                                 # langue -> (dates des fichiers, balises à mettre dans la page)


def web_lang(handler, page):
    """La page du plugin (octets HTML, avec un <title>), écrite en français, dans la langue du visiteur : celle choisie dans
    la page web d'AudioPiTx (cookie apx_lang), sinon celle de son navigateur. Les traductions sont dans le dossier du
    plugin, lang/en.json, lang/de.json : {"texte affiché": "traduction"}, {0}, {1}… pour ce qui varie. Le programme de
    la page web (lang.js) les pose dans le navigateur ; sans traduction, la page part telle quelle."""
    folder = os.path.join(PLUGIN_DIR, "lang")
    try:
        known = {f[:2] for f in os.listdir(folder) if re.fullmatch(r"[a-z]{2}\.json", f)}
    except OSError:
        return page
    m = re.search(r"(?:^|;)\s*apx_lang=([a-z]{2})\s*(?:;|$)", handler.headers.get("Cookie") or "")
    lang = m.group(1) if m else ""
    if lang != "fr" and lang not in known:
        wanted = []
        for i, part in enumerate((handler.headers.get("Accept-Language") or "").split(",")[:20]):
            tag, _, q = part.strip().partition(";")
            try:
                weight = float(q.strip().removeprefix("q=")) if q else 1.0
            except ValueError:
                weight = 0.0
            if tag and weight > 0:
                wanted.append((-weight, i, tag[:2].lower()))
        lang = next((t for _, _, t in sorted(wanted) if t == "fr" or t in known), "en" if wanted else "fr")
    if lang not in known:
        return page
    here = os.path.dirname(os.path.abspath(__file__))
    js = next((p for p in (os.path.join(here, "lang.js"), os.path.join(here, "..", "..", "web", "lang", "lang.js"))
               if os.path.isfile(p)), "")       # installé à côté de ce module, ou lancé depuis le dépôt
    words = os.path.join(folder, lang + ".json")
    try:
        key = (os.stat(js).st_mtime_ns, os.stat(words).st_mtime_ns)
        if _LANGS.get(lang, (None,))[0] != key:
            with open(words, encoding="utf-8") as f:
                t = json.dumps({"lang": lang, "t": json.load(f)}, ensure_ascii=False, separators=(",", ":"))
            with open(js, encoding="utf-8") as f:
                prog = f.read()
            _LANGS[lang] = (key, ("<script>window.APX_LANG=" + t.replace("<", "\\u003c") + ";</script>\n<script>" + prog
                                  + '\naddEventListener("DOMContentLoaded", window.APX_LANG.start);</script>\n').encode())
    except (OSError, ValueError) as e:              # fichier abîmé : page en français
        log(f"Langue « {lang} » indisponible : {e}")
        return page
    return page.replace(b"<title", _LANGS[lang][1] + b"<title", 1)


def eq():
    """Réglages de l'égaliseur et du gain d'entrée (dictionnaire : bypass, gain, in_gain, b1_gain, b1_freq, b1_q,
    b1_kill, b1_byp, b1_shelf… b4_*). Lus dans le relevé du moteur audio (sans appel réseau) s'il tourne."""
    lv = level()
    if lv and isinstance(lv.get("eq"), dict):
        return dict(lv["eq"])
    return api("GET", "/api/eq")


def set_eq(**patch):
    """Change des réglages de l'égaliseur (mêmes clés que eq()), appliqués en direct et sans clic ; renvoie les
    réglages complets (bornés par la page web). Pas plus de 20 appels par seconde."""
    return api("POST", "/api/eq", patch)


class Presets:
    """Préréglages d'un plugin d'effet (égaliseurs, filtre, délai, écho, sirène), gardés dans presets.json :
    [{"name", "values"}]. Actions « presetN » (rappel), « saveN » (enregistrement), « factory » (retour à ceux d'usine).

    keys : réglages gardés ; factory : [(nom, {réglage: valeur})], leur nombre est celui des préréglages ;
    default : valeur d'un réglage que la page ne donne pas ; describe(valeurs) : résumé affiché ;
    ints : réglages entiers ; same(réglage, a, b) : même valeur, à l'arrondi du moteur près ;
    migrate(valeurs) : valeurs d'une version précédente du plugin, complétées."""

    def __init__(self, keys, factory, default, describe, ints=(), same=lambda k, a, b: abs(a - b) <= 0.06,
                 migrate=lambda v: v):
        self.keys, self.factory, self.default, self.describe = keys, factory, default, describe
        self.ints, self.same, self.migrate = ints, same, migrate
        self.file = os.path.join(STATE_DIR, "presets.json")
        self.list = self.load()

    def stock(self):
        return [{"name": n, "values": dict(v)} for n, v in self.factory]

    def load(self):
        """Ceux du fichier ; d'usine s'il manque ou s'il est abîmé, en entier ou pour un seul préréglage."""
        out = self.stock()
        try:
            with open(self.file, encoding="utf-8") as f:
                saved = json.load(f)
            if not isinstance(saved, list):
                raise ValueError("fichier abîmé")
            for i, p in enumerate(saved[:len(out)]):
                if isinstance(p, dict) and isinstance(p.get("values"), dict):
                    src = self.migrate(p["values"])
                    vals = {k: float(src[k]) for k in self.keys if isinstance(src.get(k), (int, float)) and math.isfinite(src[k])}
                    if len(vals) == len(self.keys):
                        out[i] = {"name": str(p.get("name") or f"Préréglage {i + 1}")[:40], "values": vals}
        except (OSError, ValueError, TypeError, OverflowError, RecursionError):       # nombre démesuré, imbrication sans fin
            pass
        return out

    def save(self):
        _write_atomic(self.file, json.dumps(self.list, ensure_ascii=False, indent=1))

    def current(self, eq):
        """Numéro (à partir de 1) du préréglage identique au réglage en cours, ou 0."""
        for i, p in enumerate(self.list, 1):
            if all(self.same(k, float(eq.get(k, self.default[k])), float(p["values"][k])) for k in self.keys):
                return i
        return 0

    def data(self, eq):
        """Pour le statut du plugin, qui n'admet que des valeurs simples : numéro en cours, noms et résumés."""
        out = {"preset": self.current(eq)}
        for i, p in enumerate(self.list, 1):
            out[f"p{i}"], out[f"p{i}d"] = p["name"], self.describe(p["values"])
        return out

    def label(self, eq):
        cur = self.current(eq)
        return f"{cur} ({self.list[cur - 1]['name']})" if cur else "aucun (réglage modifié)"

    def command(self, act):
        """Fait l'action si c'en est une des préréglages ; dit si c'était le cas."""
        n = next((int(act[len(w):]) for w in ("preset", "save") if act.startswith(w) and act[len(w):].isdecimal()), 0)
        if act == "factory":
            self.list = self.stock()
            self.save()
            log("Préréglages d'usine remis")
        elif not 1 <= n <= len(self.list):
            return False
        elif act.startswith("preset"):
            p = self.list[n - 1]
            v = {k: int(x) if k in self.ints else x for k, x in p["values"].items()}
            set_eq(**v)
            log(f"Préréglage {n} rappelé : {p['name']} ({self.describe(v)})")
        else:
            now = eq()
            self.list[n - 1] = {"name": f"Préréglage {n}", "values": {k: float(now.get(k, self.default[k])) for k in self.keys}}
            self.save()
            log(f"Préréglage {n} enregistré : {self.describe(self.list[n - 1]['values'])}")
        return True


def effect(presets, actions, show, every=2.0):
    """Boucle d'un plugin d'effet, jusqu'à l'arrêt du service : ses actions ({nom: fonction}, appelée avec le nom),
    celles des préréglages, et show(réglage du son) toutes les « every » secondes et après chaque action."""
    last = 0.0
    while not stopping.is_set():
        act = command()
        try:
            if act in actions:
                actions[act](act)
                last = 0.0
            elif act and presets.command(act):
                last = 0.0
            if time.monotonic() - last >= every:
                show(eq())
                last = time.monotonic()
        except ApiError as e:
            status(f"Page web injoignable : {e}", False)
            last = time.monotonic()
        except OSError as e:
            status(f"Préréglage non enregistré : {e}", False)
            last = time.monotonic()
        stopping.wait(0.2)


class Tempo:
    """Tempo et mesure communs aux instruments à séquenceur qui le veulent bien. Chacun garde sa lecture et son arrêt ; ceux qui
    sont calés partagent un tempo et une ligne de temps, et l'un part au début de la mesure (16 doubles croches) des autres.

    La ligne de temps est un repère : « le pas commun pas tombe à l'instant start (CLOCK_MONOTONIC, ns), au tempo bpm ». Chacun
    la publie dans RUN_DIR/tempo.json, effacé quand il n'est plus calé, et prévient les autres (« h » dans leur keys.sock). La
    dernière écrite gagne : n, un de plus que tout ce qui a été vu, puis by, l'auteur, s'il y a égalité. L'horloge de la carte son
    n'est pas celle du Pi : ref est la position relevée par le moteur, le même pour tous ; les repères suivants en partent.

    Un instrument compte ses pas depuis son propre départ : base est le pas commun de son pas 0. Il donne
      move(start, pas, bpm)   nouveau repère, en pas à lui : même ligne, autre tempo ; à l'arrêt, start est None
      jump(instant, bpm)      autre ligne de temps : reprendre un motif du début à cet instant ; renvoie le pas, à lui, qui y tombera
    et appelle le reste sous son propre verrou."""
    LOW, HIGH, BAR = 40, 240, 16            # bornes que tous les instruments acceptent ; une mesure
    LEAD = 40_000_000                       # ns : un repère est lu par le moteur avant son échéance
    FIRST = 80_000_000                      # départ du premier : un autre lancé avec lui a le temps de prendre la même mesure

    def __init__(self, move, jump):
        self.move, self.jump = move, jump
        self.file, self.me = os.path.join(RUN_DIR, "tempo.json"), int.from_bytes(os.urandom(6), "little")
        self.on, self.run, self.base, self.ref, self.others = False, 0, 0, None, 0
        self.line = {"n": 0, "by": self.me, "bpm": 120.0, "id": 0, "start": 0, "pas": 0}          # id : 0, personne ne joue
        self._unlink()                      # reste d'un arrêt brutal

    # ---- fichiers
    def _unlink(self):
        try:
            os.unlink(self.file)
        except OSError:
            pass

    @staticmethod
    def _valid(d):
        ok = isinstance(d, dict) and all(type(d.get(k)) is int and abs(d[k]) < 1 << 62 for k in ("n", "by", "id", "start", "pas", "run"))
        ref = d.get("ref") if ok else None
        return ok and type(d.get("bpm")) in (int, float) and Tempo.LOW <= d["bpm"] <= Tempo.HIGH and abs(d["pas"]) < 1 << 40 \
            and (ref is None or isinstance(ref, list) and len(ref) == 2 and type(ref[0]) is int and abs(ref[0]) < 1 << 62
                 and type(ref[1]) in (int, float) and abs(ref[1]) < 1 << 40)

    def peers(self):
        """Ce que publient les autres instruments calés."""
        out = []
        for p in glob.glob(os.path.join(glob.escape(os.path.dirname(RUN_DIR.rstrip("/\\"))), "audiopitx-plugin-*", "tempo.json")):
            if os.path.abspath(p) == os.path.abspath(self.file):
                continue
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.loads(f.read(2000))
                if self._valid(d):
                    out.append(d)
            except (OSError, ValueError, RecursionError):
                pass
        self.others = len(out)
        return out

    def _publish(self, tell=True):
        try:
            _write_atomic(self.file, json.dumps({**self.line, "run": self.run, "ref": self.ref}))
        except OSError as e:
            return log("Tempo commun non publié :", e)
        if tell and hasattr(socket, "AF_UNIX"):
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
                s.setblocking(False)
                for p in glob.glob(os.path.join(glob.escape(os.path.dirname(RUN_DIR.rstrip("/"))), "audiopitx-plugin-*", "tempo.json")):
                    if p != self.file:
                        try:
                            s.sendto(b"h", os.path.join(os.path.dirname(p), "keys.sock"))
                        except OSError:     # arrêté, ou pas encore à l'écoute : il relit les fichiers deux fois par seconde
                            pass

    # ---- ligne de temps, en pas communs
    @staticmethod
    def _key(d):
        return d["n"], d["by"]

    def _take(self, d):
        """La ligne d'un autre devient la nôtre ; sa position relevée avec."""
        self.line = {k: d[k] for k in self.line}
        self.ref = d.get("ref")

    def _new(self, bpm, seen, **line):
        self.line.update(line, n=max([d["n"] for d in seen] + [self.line["n"]]) + 1, by=self.me, bpm=float(bpm))

    def _from(self):
        x = self.line
        return self.ref if self.ref and self.ref[0] >= x["start"] else (x["start"], x["pas"])

    def at(self, t):
        t0, p = self._from()
        return p + (t - t0) * self.line["bpm"] / 15e9

    def when(self, pas):
        t0, p = self._from()
        return round(t0 + (pas - p) * 15e9 / self.line["bpm"])

    def bar(self, t):
        """Première mesure qui commence à cet instant ou après."""
        return math.ceil(self.at(max(t, self.line["start"])) / self.BAR - 1e-6) * self.BAR

    def _apply(self):
        """Le repère commun, donné à l'instrument."""
        x = self.line
        if not self.run:
            return self.move(None, 0, x["bpm"])
        pas = x["pas"] - self.base
        self.move(*((x["start"], pas) if pas >= 0 else (self.when(self.base), 0)), x["bpm"])          # pas encore parti : son départ

    def again(self, now):
        """Son motif reprend à la prochaine mesure commune."""
        p = self.bar(now + self.LEAD)
        self.base = p - self.jump(self.when(p), self.line["bpm"])

    # ---- appelé par l'instrument
    def join(self, bpm, now, clock=None):
        """Se caler. clock, s'il joue : (start, pas, position relevée [instant, pas] ou None, pas où son motif commence), en pas à lui."""
        self.on, self.run = True, int(clock is not None)
        seen = self.peers()
        playing = [d for d in seen if d["run"]]
        if playing:                         # eux jouent : on les suit
            self._take(max(playing, key=self._key))
            if clock:
                self.again(now)
            else:
                self._apply()
        elif clock:                         # seul à jouer : les autres suivront cette mesure-ci
            start, pas, ref, self.base = clock[0], clock[1], clock[2], -clock[3]
            self._new(bpm, seen, id=start, start=start, pas=pas + self.base)
            self.ref = [ref[0], ref[1] + self.base] if ref else None
            self.set(bpm, now)              # hors des bornes communes : ramené dedans au pas suivant
        elif seen:
            self._take(max(seen, key=self._key))
            self._apply()
        else:
            self._new(min(self.HIGH, max(self.LOW, bpm)), seen, id=0, start=0, pas=0)
            self.ref = None
            self._apply()
        self._publish()

    def leave(self):
        """Ne plus se caler : ce qui joue continue tout seul."""
        if self.on:
            self.on = False
            self._unlink()

    def start(self, bpm, now):
        """Départ : (instant de son pas 0, tempo)."""
        seen = self.peers()
        playing = [d for d in seen if d["run"]]
        if playing:
            self._take(max(playing, key=self._key))
            self.base = self.bar(now + self.LEAD)
        else:
            self._new(min(self.HIGH, max(self.LOW, bpm)), seen, id=now, start=now + self.FIRST, pas=0)
            self.base, self.ref = 0, None
        self.run = 1
        self._publish()
        return self.when(self.base), self.line["bpm"]

    def stop(self):
        if self.on and self.run:
            self.run = 0
            self._publish(tell=False)

    def mark(self, t, pas):
        """Position relevée par le moteur à l'instant t, en pas à lui. Pas pendant qu'un repère attend son heure."""
        if self.on and self.run and t >= self.line["start"]:
            self.ref = [int(t), pas + self.base]
            self._publish(tell=False)

    def set(self, bpm, now):
        """Tempo choisi sur cet instrument, pour tous : au pas suivant, le même pour chacun. Renvoie celui retenu."""
        bpm = min(self.HIGH, max(self.LOW, float(bpm)))
        self.follow(now)
        seen = self.peers()
        playing = [d for d in seen if d["run"]]
        if not self.run and playing:
            self._take(max(playing, key=self._key))
        if bpm != self.line["bpm"]:
            if not self.run and not playing:
                self._new(bpm, seen, id=0, start=0, pas=0)
                self.ref = None
            elif self.line["start"] - now > self.LEAD / 3:       # repère pas encore atteint : le même pas, à ce tempo
                self._new(bpm, seen)
            else:
                pas = math.ceil(self.at(max(now + self.LEAD, self.line["start"])) - 1e-6)
                self._new(bpm, seen, start=self.when(pas), pas=pas)
                self.ref = None             # relevée avant ce repère
            self._publish()
            self._apply()
        return self.line["bpm"]

    def follow(self, now):
        """Ce que les autres ont changé : à un « h » reçu, et deux fois par seconde."""
        if not self.on:
            return
        seen = self.peers()
        top = max(seen, key=self._key, default=None)
        if not top or self._key(top) <= self._key(self.line):
            return
        mine = self.line["id"]
        if self.run and top["id"] != mine and not top["run"]:    # tempo choisi par quelqu'un qui ne nous avait pas vus partir
            self.line["n"] = top["n"] + 1
            self.set(top["bpm"], now)
            return
        ref = self.ref
        self._take(top)
        if self.run and top["id"] != mine:  # partis en même temps, chacun de son côté : la mesure de l'autre
            self.again(now)
        else:
            if self.run and ref and ref[0] >= self.line["start"]:
                self.ref = ref
            self._apply()
        self._publish(tell=False)


def plugins():
    """Plugins installés : liste de dictionnaires id, name, version, active (bool), actions (identifiants),
    status (text, ok, items, data : l'état publié par le plugin, ou None)."""
    return api("GET", "/api/plugins").get("plugins", [])


def plugin_command(pid, action):
    """Déclenche une action d'un autre plugin (identifiant déclaré dans son plugin.json « actions »)."""
    return api("POST", "/api/plugins", {"action": "command", "id": pid, "command": action})


def level():
    """Dernier relevé du moteur audio (None s'il est arrêté). Champs utiles : rate, bits, ch, stall
    (1 = pas de signal I2S), « in » et « out » : [[crête dBFS, efficace dBFS, saturation], [canal droit]]."""
    try:
        with open(LEVEL) as f:
            d = json.load(f)
        return d if time.time() - d["t"] <= 2.5 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def peak_db(lv=None, which="out"):
    """Crête des deux canaux en dBFS (-120 sans signal ou moteur arrêté)."""
    lv = level() if lv is None else lv
    try:
        return -120.0 if lv.get("stall") else max(lv[which][0][0], lv[which][1][0])
    except (AttributeError, IndexError, KeyError, TypeError):
        return -120.0


def usb():
    """Clé ou disque USB branché sur le Pi, pour un plugin qui déclare "storage": ["usb"] dans plugin.json.
    Dictionnaire : state (none : rien de branché ; mounted ; ejecting : éjection demandée, fermer ses fichiers
    tout de suite ; ejected ; removed : retirée sans éjecter ; unsupported, error, busy : inutilisable, msg dit
    pourquoi), label, fs_name, model, msg, et quand elle est utilisable : dir (dossier AudioPiTx du support,
    où créer ses fichiers), total et free (octets). Lecture en mémoire, sans appel réseau : 4 fois par seconde
    au plus. Éjecter depuis le plugin : api("POST", "/api/storage", {"action": "eject"}) ("api": ["storage"])."""
    try:
        with open(USB_STATE, encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError
    except (OSError, ValueError):
        d = {"state": "none"}
    d.setdefault("fs_name", {"vfat": "FAT32", "exfat": "exFAT"}.get(d.get("fs"), d.get("fs")))
    ready = d.get("state") == "mounted" and os.path.ismount(USB_MOUNT) and bool(d.get("dir")) \
        and os.access(d["dir"], os.W_OK | os.X_OK)
    if d.get("state") == "mounted" and not ready:      # montée, mais pas pour ce plugin (droit non déclaré)
        d["state"], d["msg"] = "error", "dossier inaccessible : « storage » absent du plugin.json ?"
    if ready:
        try:
            st = os.statvfs(d["dir"])
            d["total"], d["free"] = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
        except OSError:
            ready = False
    if not ready:
        d["dir"] = None
    return d


# pcm : octets PCM entrelacés ; seq : numéro du bloc (+1 à chaque bloc, plus si du son a été perdu entre deux) ;
# t : heure de capture de la 1re trame (horloge time.monotonic) ; lost : trames perdues juste avant ce bloc
Packet = namedtuple("Packet", "pcm rate bits ch frames seq t lost", defaults=(None, 0))


class Audio:
    """Flux audio commun du moteur (après le gain et les égaliseurs), lu à son rythme : un plugin lent ne gêne ni
    le moteur, ni les flux, ni les autres plugins ; s'il prend trop de retard (plus de 2 s environ), il saute le son
    perdu (Packet.lost, et seq avance d'autant de blocs).

    Itérer donne des Packet d'environ block_ms millisecondes, stéréo, en `bits` bits (24 par défaut ; 16 ; 32 :
    flux commun tel quel, 24 bits utiles dans des entiers 32 bits). Quand le moteur est arrêté ou sans signal I2S,
    l'itération attend : elle renvoie None toutes les `timeout` secondes pour laisser le plugin faire autre chose.
    prefill : secondes de son déjà capturées, fournies d'emblée (préenregistrement)."""

    def __init__(self, timeout=1.0, bits=24, block_ms=10, prefill=0.0):
        import audiopitx_bus as _bus        # installé avec ce module ; importé ici (plugin essayé hors du Pi)
        self._bus = _bus
        self.timeout, self.bits, self.block_s = timeout, bits if bits in (16, 24, 32) else 24, block_ms / 1000
        self.reader = _bus.Reader(BUS, prefill=prefill)
        self.seq = 0
        self.closed = threading.Event()

    def read(self):
        """Prochain bloc, ou None au bout de `timeout` secondes sans son."""
        blk = self.reader.read(secs=self.block_s, timeout=self.timeout)
        if blk is None:
            return None
        if blk.lost:
            self.seq += max(1, round(blk.lost / blk.frames))
        pkt = Packet(self._bus.convert(blk.data, self.bits), blk.rate, self.bits, blk.channels, blk.frames,
                     self.seq & 0xFFFFFFFF, blk.t, blk.lost)
        self.seq += 1
        return pkt

    def __iter__(self):
        while not self.closed.is_set():
            yield self.read()

    def close(self):
        self.closed.set()
        self.reader.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
