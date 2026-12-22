"""Aide à l'écriture des plugins AudioPiTx (bibliothèque standard uniquement).

Un plugin tourne comme service systemd « audiopitx-plugin-ID », sous un utilisateur sans droits créé pour lui
(DynamicUser). Ce module est dans son PYTHONPATH :

    import audiopitx_plugin as ap

    ap.setting("SEUIL_DB", -50, float)     # réglage saisi dans la page web (variable d'environnement)
    ap.level()                             # niveaux publiés par l'émetteur (20 fois par seconde), ou None
    ap.status("Signal présent", ok=True, Niveau="-12 dBFS")   # état affiché dans la page web
    ap.command()                           # bouton d'action pressé dans la page web, ou None
    ap.eq()  /  ap.set_eq(b1_gain=3.0)     # égaliseur : lu, modifié (manifeste : "api": ["eq"])
    ap.plugins()  /  ap.plugin_command("recorder", "start")   # autres plugins ("api": ["plugins"])
    with ap.Audio() as audio:              # copie du flux audio (après l'égaliseur)
        for pkt in audio:                  # pkt.pcm : octets PCM entrelacés (16 ou 24 bits, petit-boutiste)
            ...
    ap.stopping                            # threading.Event, levé à l'arrêt du service (SIGTERM)
    ap.web_guard(handler)                  # page du plugin : mêmes noms et même mot de passe que la page web
    ap.usb()                               # clé ou disque USB (manifeste : "storage": ["usb"]) : dossier, place

Dossiers : ap.STATE_DIR (données conservées, /var/lib/private/audiopitx-plugin-ID), ap.RUN_DIR (tmpfs).
"""
import json, os, signal, socket, threading, time, urllib.error, urllib.request
from collections import namedtuple

__version__ = "1.3.0"

PLUGIN_ID = os.environ.get("AUDIOPITX_PLUGIN_ID", "dev")
PLUGIN_DIR = os.environ.get("AUDIOPITX_PLUGIN_DIR") or os.getcwd()
STATE_DIR = os.environ.get("STATE_DIRECTORY") or os.path.join(PLUGIN_DIR, ".state")
RUN_DIR = os.environ.get("RUNTIME_DIRECTORY") or os.path.join(PLUGIN_DIR, ".run")
SHM = os.environ.get("AUDIOPITX_SHM", "/dev/shm")
LEVEL = os.path.join(SHM, "audiopitx-level")
# Demande de copie du flux : dans le dossier du plugin, lu par l'émetteur (/dev/shm est en lecture seule ici)
MONITOR = os.path.join(RUN_DIR, "monitor")
STATUS = os.path.join(RUN_DIR, "status.json")
API = os.environ.get("AUDIOPITX_API", "http://127.0.0.1")
API_TOKEN = os.environ.get("AUDIOPITX_API_TOKEN", "")      # plugins qui déclarent "api" dans plugin.json
CMD = os.path.join(RUN_DIR, "cmd")
# Clé ou disque USB, montée par la page web ; état publié par elle (audiopitx_storage.py)
USB_MOUNT = os.environ.get("AUDIOPITX_USB_MOUNT", "/media/audiopitx/usb")
USB_STATE = os.environ.get("AUDIOPITX_USB_STATE", "/run/audiopitx/usb.json")

# Fréquences VBAN (index dans l'en-tête de paquet)
VBAN_RATES = (6000, 12000, 24000, 48000, 96000, 192000, 384000, 8000, 16000, 32000, 64000, 128000,
              256000, 512000, 11025, 22050, 44100, 88200, 176400, 352800, 705600)

stopping = threading.Event()


def _on_term(*_):
    stopping.set()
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


def _write_atomic(path, txt):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:            # état en UTF-8 quelle que soit la langue du système
        f.write(txt)
    os.replace(tmp, path)


def status(text="", ok=True, data=None, **items):
    """État affiché dans la carte du plugin : une phrase, une couleur (ok=True vert, False orange,
    None gris) et des lignes « clé : valeur ». La page le considère périmé au bout de 30 s : le
    republier régulièrement (même inchangé) si le plugin vit longtemps sans changement.
    data : petit dictionnaire (valeurs simples) lisible par les autres plugins, par exemple
    {"recording": True} ; non affiché."""
    st = {"t": time.time(), "text": str(text), "ok": ok,
          "items": [[str(k).replace("_", " "), str(v)] for k, v in items.items()]}
    if data:
        st["data"] = data
    try:
        _write_atomic(STATUS, json.dumps(st, ensure_ascii=False))
    except OSError as e:
        log("État non publié :", e)


def command():
    """Action demandée depuis la page web (identifiant déclaré dans plugin.json « actions »), ou None."""
    try:
        with open(CMD) as f:
            act = f.read().strip()
        os.unlink(CMD)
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
    except (OSError, ValueError) as e:
        raise ApiError(str(e)) from None


_GUARD = {}                                 # (Authorization, nom) -> (code, instant) : 30 s
SEC_HEADERS = (("X-Frame-Options", "DENY"), ("Content-Security-Policy", "frame-ancestors 'none'"),
               ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "same-origin"))


def web_guard(handler):
    """À appeler au début de do_GET / do_POST de la page du plugin (http.server). Vérifie, auprès de la page web
    d'AudioPiTx, le nom sous lequel la page est ouverte (protection contre le DNS rebinding) et son mot de passe
    s'il y en a un (AUDIOPITX_WEB_PASSWORD). Renvoie True si la requête peut être servie ; sinon la réponse
    (401, 421 ou 503) est déjà envoyée."""
    auth = handler.headers.get("Authorization", "")
    host = handler.headers.get("Host", "")
    key, now = (auth, host), time.monotonic()
    hit = _GUARD.get(key)
    if hit and now - hit[1] < 30:
        code = hit[0]
    else:
        hdr = {"X-AudioPiTx-Host": host}
        if auth:
            hdr["Authorization"] = auth
        try:
            with urllib.request.urlopen(urllib.request.Request(API + "/api/auth", headers=hdr), timeout=3) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        except OSError:
            code = 503                      # page web arrêtée : rien n'est servi sans elle
        if code != 503:
            if len(_GUARD) > 200:
                _GUARD.clear()
            _GUARD[key] = (code, now)
    if code == 200:
        return True
    msg = {401: "Mot de passe requis", 421: "Nom d'hôte non reconnu : ouvrir la page par l'adresse IP ou le nom du Pi",
           503: "Page web d'AudioPiTx injoignable"}.get(code, "Accès refusé")
    body = msg.encode()
    handler.close_connection = True
    handler.send_response(401 if code == 401 else 421 if code == 421 else 503 if code == 503 else 403)
    if code == 401:
        handler.send_header("WWW-Authenticate", 'Basic realm="AudioPiTx"')
    handler.send_header("Content-Type", "text/plain; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    for k, v in SEC_HEADERS:
        handler.send_header(k, v)
    handler.end_headers()
    if handler.command != "HEAD":
        handler.wfile.write(body)
    return False


def eq():
    """Réglages de l'égaliseur et du gain d'entrée (dictionnaire : bypass, gain, in_gain, b1_gain, b1_freq, b1_q,
    b1_kill, b1_byp, b1_shelf… b4_*). Lus dans le relevé de l'émetteur (sans appel réseau) s'il tourne."""
    lv = level()
    if lv and isinstance(lv.get("eq"), dict):
        return dict(lv["eq"])
    return api("GET", "/api/eq")


def set_eq(**patch):
    """Change des réglages de l'égaliseur (mêmes clés que eq()), appliqués en direct et sans clic ; renvoie les
    réglages complets (bornés par la page web). Pas plus de 20 appels par seconde."""
    return api("POST", "/api/eq", patch)


def plugins():
    """Plugins installés : liste de dictionnaires id, name, version, active (bool), actions (identifiants),
    status (text, ok, items, data : l'état publié par le plugin, ou None)."""
    return api("GET", "/api/plugins").get("plugins", [])


def plugin_command(pid, action):
    """Déclenche une action d'un autre plugin (identifiant déclaré dans son plugin.json « actions »)."""
    return api("POST", "/api/plugins", {"action": "command", "id": pid, "command": action})


def level():
    """Dernier relevé de l'émetteur (None s'il est arrêté). Champs utiles : rate, bits, ch, stall
    (1 = pas de signal I2S), « in » et « out » : [[crête dBFS, efficace dBFS, saturation], [canal droit]]."""
    try:
        with open(LEVEL) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or time.time() - d.get("t", 0) > 2.5:
        return None
    return d


def peak_db(lv=None, which="out"):
    """Crête des deux canaux en dBFS (-120 sans signal ou émetteur arrêté)."""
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


Packet = namedtuple("Packet", "pcm rate bits ch frames seq")


class Audio:
    """Copie du flux de l'émetteur (paquets VBAN déjà égalisés, ~2,5 ms chacun à 96 kHz).

    Itérer donne des Packet ; quand l'émetteur est arrêté, l'itération attend (timeout : renvoie None
    toutes les `timeout` secondes pour laisser le plugin faire autre chose)."""

    def __init__(self, timeout=1.0):
        self.timeout = timeout
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 19)
        self.sock.settimeout(timeout)
        self.port = self.sock.getsockname()[1]
        self.closed = threading.Event()
        self._announce()
        threading.Thread(target=self._keep, daemon=True).start()

    def _announce(self):
        try:
            _write_atomic(MONITOR, f"{self.port}\n")
        except OSError as e:
            log("Demande de flux impossible :", e)

    def _keep(self):                        # l'émetteur coupe la copie si le fichier a plus de 3 s
        while not self.closed.wait(1.0):
            self._announce()

    def read(self):
        """Prochain paquet, ou None au bout de `timeout` secondes sans son."""
        while True:
            try:
                data = self.sock.recv(2048)
            except socket.timeout:
                return None
            if len(data) < 28 or data[:4] != b"VBAN" or data[4] & 0xE0:   # protocole audio seulement
                continue
            sr = data[4] & 0x1F
            ch = data[6] + 1
            bits = {1: 16, 2: 24}.get(data[7] & 0x07)
            if bits is None or sr >= len(VBAN_RATES):
                continue
            pcm = data[28:]
            return Packet(pcm, VBAN_RATES[sr], bits, ch, len(pcm) // (ch * bits // 8),
                          int.from_bytes(data[24:28], "little"))

    def __iter__(self):
        while not self.closed.is_set():
            yield self.read()

    def close(self):
        self.closed.set()
        try:
            os.unlink(MONITOR)
        except OSError:
            pass
        self.sock.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
