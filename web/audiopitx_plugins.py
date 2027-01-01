"""Plugins d'AudioPiTx : installation, réglages, service et état, pour la page web (audiopitx_web.py).

Un plugin est un dossier avec un fichier plugin.json (voir le README) :
- installé dans /opt/audiopitx-plugins/ID, en lecture seule pour lui (propriétaire root) ;
- lancé par le service audiopitx-plugin-ID, généré ici : utilisateur sans droits créé par systemd
  (DynamicUser), données dans /var/lib/private/audiopitx-plugin-ID, état dans /run/audiopitx-plugin-ID ;
- réglages déclarés dans plugin.json, saisis dans la page web, enregistrés dans
  /etc/default/audiopitx-plugin-ID et passés en variables d'environnement ;
- dépendances Python éventuelles (requirements.txt) dans un environnement à part (.venv), installées
  sous l'utilisateur nobody : le code téléchargé ne s'exécute jamais en root ;
- paquets Debian éventuels (« apt » dans plugin.json : bibliothèque Opus, numpy, flac…) installés avec le
  plugin depuis les dépôts du système : rien n'est installé pour un plugin tant qu'on ne l'ajoute pas ; seule
  exception, le dépôt officiel de ZeroTier, ajouté pour un plugin qui déclare « hardware » zerotier
  (audiopitx_zerotier.py, clé fournie avec AudioPiTx).

Bibliothèque standard uniquement ; les opérations longues (téléchargement, pip) tournent en tâche de fond.
"""
import hmac, io, ipaddress, json, math, os, re, secrets, shutil, signal, socket, stat, subprocess, tempfile, threading, time
import urllib.error, urllib.parse, urllib.request, zipfile

import audiopitx_hardware as hardware
import audiopitx_systemd as systemd
import audiopitx_update as update
import audiopitx_zerotier as zerotier

ROOT = os.environ.get("AUDIOPITX_PLUGINS", "/opt/audiopitx-plugins")          # plugins installés
LIB = os.path.join(ROOT, "lib")                                                 # audiopitx_plugin.py
CATALOG = os.environ.get("AUDIOPITX_PLUGIN_CATALOG", "/opt/audiopitx-web/plugins")  # fournis avec AudioPiTx
CONF_DIR = os.environ.get("AUDIOPITX_PLUGIN_CONF_DIR", "/etc/default")
UNIT_DIR = os.environ.get("AUDIOPITX_UNIT_DIR", "/etc/systemd/system")
RUN_ROOT = os.environ.get("AUDIOPITX_PLUGIN_RUN", "/run")                       # /run/audiopitx-plugin-ID : état, commandes
PREFIX = "audiopitx-plugin-"

# \Z et non $ : $ accepte aussi un retour à la ligne final, qui irait dans le service et les fichiers de réglages
ID_RX = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}\Z")
KEY_RX = re.compile(r"^[A-Z][A-Z0-9_]{0,39}\Z")
ACT_RX = re.compile(r"^[a-z0-9_-]{1,32}\Z")
CMD_RX = re.compile(r"^[A-Za-z0-9._+-]{1,40}\Z")
# Nom de paquet Debian, sans tiret final : pour apt-get install, « sudo- » veut dire retirer sudo
PKG_RX = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,61}[a-z0-9+.]\Z")
CTRL_RX = re.compile(r"[\x00-\x1f\x7f]")
RESERVED = {"lib", "catalog"}
ENV_RESERVED = {"PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TZ", "PWD", "TERM", "TMPDIR",
                "STATE_DIRECTORY", "RUNTIME_DIRECTORY", "INVOCATION_ID", "JOURNAL_STREAM", "NOTIFY_SOCKET"}
ENV_PREFIXES = ("AUDIOPITX_", "PYTHON", "LD_", "LC_", "SYSTEMD_")
GROUPS = ("audio", "gpio", "i2c", "spi", "dialout", "video")
# Parties de l'API de la page web qu'un plugin peut piloter (champ « api » de plugin.json), avec un jeton à lui
APIS = ("eq", "plugins", "storage")
# Supports où un plugin peut écrire en plus de son dossier (champ « storage » de plugin.json) : clé ou disque USB,
# monté par la page web dans /media/audiopitx/usb (audiopitx_storage.py), ouvert au groupe audiopitx-usb
STORAGE = ("usb",)
USB_GROUP = "audiopitx-usb"
USB_PARENT = "/media/audiopitx"
# Traitements de l'émetteur qu'un plugin met en service tant qu'il est activé (champ « dsp » de plugin.json)
DSP = {"peq": "égaliseur paramétrique", "geq10": "égaliseur 10 bandes", "filter": "filtre résonant",
       "echo": "écho et réverbération", "delay": "délai analogique", "siren": "sirène dub", "mixer": "mixage"}
# Plugins qu'AudioPiTx ne fournit plus (id -> son traitement, retiré du moteur) : désinstallés au démarrage de la page
RETIRED = {"riaa": "riaa"}
# Plugins qui ont changé d'identifiant, ancien -> nouveau : repris au démarrage (rename) et dans les sauvegardes
RENAMED = {"tb303": "bass33", "tr808": "beat88"}
DATA = "/var/lib"                   # données des plugins (StateDirectory de systemd)
# Catégorie d'un plugin (champ « category » de plugin.json), dans l'ordre de l'onglet Plugins : ce à quoi il sert, une seule
# par plugin. Absente ou inconnue (plugin écrit pour une autre version de la page) : OTHER, jamais un refus
CATEGORIES = {"tone": "Correction et égalisation", "effects": "Effets pour le direct", "capture": "Enregistrement et mesure",
              "stream": "Diffusion du son", "control": "Pilotage et domotique", "network": "Réseau et accès à distance",
              "other": "Autres plugins"}
OTHER = "other"
# Matériel du connecteur GPIO qu'un plugin met en service tant qu'il est activé (champ « hardware » de plugin.json) :
# overlays du noyau choisis par audiopitx_hardware.py, jamais par le plugin
HARDWARE = hardware.HARDWARE
ON_CHANGE = None                            # rappelé après installation, activation, désactivation, désinstallation
TYPES = ("text", "password", "number", "bool", "select", "url")
INTERP = {"python3": "/usr/bin/python3", "sh": "/bin/sh", "bash": "/bin/bash"}
MAX_ZIP = 20 << 20                  # archive envoyée ou téléchargée
MAX_UNZIPPED = 64 << 20             # contenu décompressé
MAX_FILES = 2000
MAX_IMAGE = 256 << 10               # illustration d'un plugin (image.svg)
STATUS_MAX_AGE = 30                 # s : au-delà, l'état publié par le plugin est périmé

LOCK = threading.RLock()            # une seule opération d'installation ou de modification à la fois
JOB = {}                            # dernière installation : id, state (running/ok/error), msg, log, t


def run(prog, *args, timeout=30):
    """Sans shell : prog est toujours écrit dans le code, une valeur reçue ne peut être qu'un argument."""
    try:
        return subprocess.run([prog, *args], capture_output=True, text=True, timeout=timeout).stdout
    except Exception as e:
        return str(e)
    finally:
        if prog == "systemctl":       # service activé, désactivé… : activations relues
            systemd.invalidate()


def apt_missing(pkgs):
    """Paquets Debian absents (dpkg : état « install ok installed »)."""
    if not pkgs:
        return []
    out = run("dpkg-query", "-W", "-f=${Package} ${db:Status-Status}\n", *pkgs, timeout=15)
    ok = {l.split()[0] for l in out.splitlines() if l.endswith(" installed")}
    return [p for p in pkgs if p not in ok]


def _apt_get(args, timeout):
    """apt-get dans son propre service passager : la page relancée (mise à jour, install.sh) ne coupe pas dpkg au milieu
    d'un paquet. Sa sortie va dans un fichier : un tube tenu par la page le ferait échouer à la mort de celle-ci. Renvoie
    (code, sortie). Sans systemd (conteneur d'essai) : lancé directement."""
    cmd = ["apt-get", *args]
    env = {"DEBIAN_FRONTEND": "noninteractive", "LANG": "C.UTF-8"}
    if not os.path.isdir("/run/systemd/system"):
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=dict(os.environ, **env))
        return r.returncode, r.stdout + r.stderr
    env.update({k: os.environ[k] for k in ("http_proxy", "https_proxy", "no_proxy") if k in os.environ})
    path = os.path.join(os.path.dirname(update.LOCK), "apt.log")
    t0 = time.monotonic()
    r = subprocess.run(["systemd-run", "--unit=" + update.APT_UNIT, "--wait", "--collect", "--quiet",
                        f"--property=StandardOutput=truncate:{path}", "--property=StandardError=inherit",
                        f"--property=RuntimeMaxSec={timeout}", *(f"--setenv={k}={v}" for k, v in env.items()), "--", *cmd],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout + 120)
    if r.returncode and time.monotonic() - t0 >= timeout:       # arrêté par RuntimeMaxSec
        raise subprocess.TimeoutExpired(cmd, timeout)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return r.returncode, f.read() + r.stderr
    except OSError:                         # service pas lancé : la raison est dans l'erreur de systemd-run
        return r.returncode, r.stderr


def _apt(pkgs):
    """Installe les paquets Debian du plugin qui manquent (dépôts du système, sans paquets recommandés) ; refusé s'il
    fallait pour cela en retirer d'autres (--no-remove) : un plugin ne désinstalle rien du système."""
    todo = apt_missing(pkgs)
    if not todo:
        return
    _job(msg=f"Installation des paquets système : {' '.join(todo)}…")
    args = ["install", "-y", "-q", "--no-install-recommends", "--no-remove", *todo]
    for attempt in (1, 2):
        try:
            rc, out = _apt_get(args, 1800)
        except subprocess.TimeoutExpired:
            raise ValueError("apt : délai dépassé (30 min)") from None
        out = "".join(l + "\n" for l in out.splitlines() if not l.startswith("(Reading database"))
        _job_log(f"$ {' '.join(['apt-get', *args])}\n" + out[-4000:])
        if rc == 0 and not apt_missing(todo):
            return
        if attempt == 1:                    # liste des paquets périmée : mise à jour puis nouvel essai
            _job_log("$ apt-get update\n")
            _job_log(_apt_get(["update", "-q"], 600)[1][-2500:])
    raise ValueError(f"paquets système non installés : {' '.join(apt_missing(todo))} (accès internet ? voir le détail)")


def unit_name(pid):
    return f"{PREFIX}{pid}.service"


def conf_path(pid):
    return os.path.join(CONF_DIR, PREFIX + pid)


def token_path(pid):
    """Jeton d'accès à l'API d'un plugin qui déclare « api » : à part des réglages (que /api/plugins renvoie)."""
    return os.path.join(CONF_DIR, PREFIX + pid + ".token")


def zerotier_env_path(pid):
    """Jeton et port de l'API du démon zerotier-one, pour un plugin activé qui déclare « hardware » zerotier."""
    return os.path.join(CONF_DIR, PREFIX + pid + ".zerotier")


def ensure_token(m):
    path = token_path(m["id"])
    if not m["api"]:
        try:
            os.unlink(path)
        except OSError:
            pass
        return
    if not os.path.exists(path):
        write_atomic(path, f"AUDIOPITX_API_TOKEN={secrets.token_hex(24)}\n", 0o600)
    with _TOKENS_LOCK:
        _TOKENS.clear()


_TOKENS = {}                        # jeton -> (id du plugin, droits), relu au plus toutes les 10 s
_TOKENS_T = [0.0]
_TOKENS_LOCK = threading.Lock()     # sans lui, une requête pendant la relecture trouvait la liste vide (jeton refusé)


def token_lookup(tok):
    """(id, droits) du plugin à qui appartient ce jeton, ou None."""
    if not tok or len(tok) > 100:
        return None
    with _TOKENS_LOCK:
        if not _TOKENS or time.monotonic() - _TOKENS_T[0] > 10:
            found = {}
            for pid in installed_ids():
                try:
                    m = manifest_cached(os.path.join(ROOT, pid))
                    with open(token_path(pid), encoding="utf-8", errors="replace") as f:
                        t = f.read().strip().partition("=")[2]
                except (OSError, ValueError):
                    continue
                if m["api"] and t:
                    found[t] = (pid, tuple(m["api"]))
            _TOKENS.clear()
            _TOKENS.update(found)
            _TOKENS_T[0] = time.monotonic()
        known = list(_TOKENS.items())
    tok = tok.encode("utf-8", "surrogateescape")    # en octets : compare_digest refuse un texte non ASCII
    for t, v in known:
        if hmac.compare_digest(t.encode("utf-8", "surrogateescape"), tok):
            return v
    return None


# Échec de pip dû au réseau plutôt qu'au paquet : on peut réessayer
PIP_NET_RX = re.compile(r"Retrying \(|Connection|connection|timed out|Temporary failure|No matching distribution|"
                        r"from versions: none|HTTPSConnectionPool|ReadTimeoutError|IncompleteRead")


def write_into_plugin(d, name, txt):
    """Écrit d/name dans un dossier qui appartient au plugin (/run/audiopitx-plugin-ID) : le plugin peut y avoir
    préparé un lien symbolique, que root suivrait. Fichier temporaire au nom imprévisible, créé sans suivre de
    lien (O_EXCL, O_NOFOLLOW), puis renommé : un lien à la place de name est remplacé, jamais suivi."""
    tmp = os.path.join(d, f".{name}.{secrets.token_hex(8)}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    try:
        os.write(fd, txt.encode())
        os.fchmod(fd, 0o644)
    finally:
        os.close(fd)
    try:
        os.replace(tmp, os.path.join(d, name))
    except OSError:
        os.unlink(tmp)
        raise


def read_from_plugin(path, limit=1 << 16):
    """Contenu d'un fichier écrit par un plugin, ou None : fichier ordinaire seulement (ni lien, ni tube nommé
    qui bloquerait la lecture), taille bornée."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        return os.read(fd, limit)
    except OSError:
        return None
    finally:
        os.close(fd)


def write_atomic(path, txt, mode=0o644):
    """Fichier remplacé d'un coup, créé d'emblée avec ses droits : un mot de passe ou un jeton n'est à aucun moment
    lisible par les autres programmes du Pi."""
    tmp = path + ".tmp"
    try:
        os.unlink(tmp)                      # reste d'une écriture coupée : ses anciens droits seraient gardés
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        os.fchmod(f.fileno(), mode)
        f.write(txt)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


# ---------------------------------------------------------------- plugin.json

def _txt(m, key, n, required=False):
    v = m.get(key)
    if v is None or v == "":
        if required:
            raise ValueError(f"plugin.json : « {key} » manquant")
        return ""
    if not isinstance(v, str) or len(v) > n or CTRL_RX.search(v):
        raise ValueError(f"plugin.json : « {key} » invalide ({n} caractères max, sans retour à la ligne)")
    return v


def _num(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"plugin.json : {what} doit être un nombre")
    return v


def clean_value(spec, v):
    """Valeur d'un réglage, vérifiée et mise sous forme de texte ; ValueError si elle est invalide."""
    t, label = spec["type"], spec["label"]
    if v is None:
        v = ""
    if t == "bool":
        s = str(v).strip().lower()
        if s in ("1", "true", "on", "oui", "yes"):
            return "1"
        if s in ("0", "false", "off", "non", "no", ""):
            return "0"
        raise ValueError(f"{label} : oui ou non")
    s = str(v).strip() if not isinstance(v, bool) else ""
    if s == "":
        if spec.get("required"):
            raise ValueError(f"{label} : obligatoire")
        return ""
    if t == "number":
        try:
            x = float(s.replace(",", "."))
        except ValueError:
            raise ValueError(f"{label} : nombre attendu") from None
        if x != x or x in (float("inf"), float("-inf")):
            raise ValueError(f"{label} : nombre attendu")
        if "min" in spec and x < spec["min"] or "max" in spec and x > spec["max"]:
            raise ValueError(f"{label} : entre {spec.get('min', '…')} et {spec.get('max', '…')}")
        if float(spec.get("step", 1)).is_integer():
            if not x.is_integer():
                raise ValueError(f"{label} : nombre entier attendu")
            return str(int(x))
        return repr(x)
    if t == "select":
        if s not in [o[0] for o in spec["options"]]:
            raise ValueError(f"{label} : choix inconnu")
        return s
    if len(s) > spec.get("maxlength", 200) or CTRL_RX.search(s):
        raise ValueError(f"{label} : {spec.get('maxlength', 200)} caractères max, sans retour à la ligne")
    if t == "url" and not re.match(r"^https?://[^\s\"'<>\\]+$", s):
        raise ValueError(f"{label} : adresse http:// ou https:// attendue")
    return s


MASK = "••••••••"                   # à la place d'une valeur secrète, dans tout ce que la page reçoit


def masked(spec, v):
    """Valeur d'un réglage telle que la page la reçoit : mot de passe caché ; adresse sans son chemin, qui contient souvent
    un jeton (webhook), ni nom et mot de passe. La page renvoie ce texte tel quel quand rien n'a été saisi à la place :
    save_settings garde alors la valeur enregistrée."""
    if not v or spec["type"] not in ("password", "url"):
        return v
    if spec["type"] == "password":
        return MASK
    try:
        u = urllib.parse.urlsplit(v)
    except ValueError:
        return f"https://adresse/{MASK}"
    if "@" not in u.netloc and u.path in ("", "/") and not u.query and not u.fragment:
        return v
    return f"{u.scheme}://{u.netloc.rpartition('@')[2]}/{MASK}"     # reste une adresse valable pour le formulaire


def _settings(raw):
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 40:
        raise ValueError("plugin.json : « settings » doit être une liste (40 réglages max)")
    out, seen = [], set()
    for i, s in enumerate(raw, 1):
        if not isinstance(s, dict):
            raise ValueError(f"plugin.json : réglage n° {i} invalide")
        key = s.get("key")
        if not isinstance(key, str) or not KEY_RX.match(key) or key in seen:
            raise ValueError(f"plugin.json : clé de réglage « {key} » invalide (MAJUSCULES_ET_CHIFFRES, unique)")
        if key in ENV_RESERVED or key.startswith(ENV_PREFIXES):
            raise ValueError(f"plugin.json : clé de réglage « {key} » réservée au système")
        seen.add(key)
        spec = {"key": key, "label": _txt(s, "label", 80) or key, "help": _txt(s, "help", 300),
                "type": s.get("type", "text"), "required": bool(s.get("required"))}
        if spec["type"] not in TYPES:
            raise ValueError(f"plugin.json : type « {spec['type']} » inconnu ({', '.join(TYPES)})")
        if spec["type"] == "number":
            for k in ("min", "max", "step"):
                if k in s:
                    spec[k] = _num(s[k], f"« {k} » de {key}")
            if spec.get("step", 1) <= 0:
                raise ValueError(f"plugin.json : « step » de {key} doit être positif")
        if spec["type"] in ("text", "password", "url"):
            spec["maxlength"] = min(1000, max(1, int(_num(s.get("maxlength", 500 if spec["type"] == "url" else 200),
                                                          f"« maxlength » de {key}"))))
        if spec["type"] == "text" and s.get("choices") is True:     # liste publiée par le plugin en marche (son état)
            spec["choices"] = True
        if spec["type"] == "select":
            opts = s.get("options")
            if not isinstance(opts, list) or not 1 <= len(opts) <= 50:
                raise ValueError(f"plugin.json : « options » de {key} : liste de 1 à 50 choix")
            spec["options"] = []
            for o in opts:
                val, lab = (o, o) if isinstance(o, (str, int, float)) and not isinstance(o, bool) else \
                    (o[0], o[1]) if isinstance(o, list) and len(o) == 2 else (None, None)
                if val is None or CTRL_RX.search(str(val)) or CTRL_RX.search(str(lab)):
                    raise ValueError(f"plugin.json : choix de {key} invalide (texte, ou [valeur, libellé])")
                spec["options"].append([str(val)[:100], str(lab)[:100]])
        default = s.get("default", spec["options"][0][0] if spec["type"] == "select" else "")
        try:
            spec["default"] = clean_value(dict(spec, required=False), default)
        except ValueError as e:
            raise ValueError(f"plugin.json : valeur par défaut de {key} : {e}") from None
        out.append(spec)
    return out


def load_manifest(d):
    """plugin.json du dossier d, vérifié ; ValueError avec un message lisible sinon."""
    try:
        with open(os.path.join(d, "plugin.json"), encoding="utf-8") as f:
            m = json.load(f)
    except FileNotFoundError:
        raise ValueError("plugin.json absent") from None
    except (OSError, ValueError) as e:
        raise ValueError(f"plugin.json illisible : {e}") from None
    if not isinstance(m, dict):
        raise ValueError("plugin.json : objet JSON attendu")
    pid = m.get("id")
    if not isinstance(pid, str) or not ID_RX.match(pid) or pid in RESERVED:
        raise ValueError("plugin.json : « id » invalide (2 à 32 caractères : a-z, 0-9, tiret)")
    out = {"id": pid, "name": _txt(m, "name", 64, True), "version": _txt(m, "version", 32) or "0",
           "description": _txt(m, "description", 500), "author": _txt(m, "author", 100),
           "homepage": _txt(m, "homepage", 300)}
    if out["homepage"] and not re.match(r"^https?://\S+$", out["homepage"]):
        raise ValueError("plugin.json : « homepage » doit commencer par http:// ou https://")
    cat = m.get("category")
    out["category"] = cat if isinstance(cat, str) and cat in CATEGORIES else OTHER

    exe = m.get("exec")
    if isinstance(exe, str):
        exe = [exe]
    if not isinstance(exe, list) or not 1 <= len(exe) <= 16 \
            or any(not isinstance(a, str) or not a or len(a) > 200 or CTRL_RX.search(a) for a in exe):
        raise ValueError("plugin.json : « exec » invalide, par exemple [\"python3\", \"main.py\"]")
    if exe[0] not in INTERP:
        p = os.path.normpath(exe[0])
        if os.path.isabs(p) or p.startswith("..") or not os.path.isfile(os.path.join(d, p)):
            raise ValueError(f"plugin.json : programme « {exe[0]} » absent du plugin "
                             f"(ou interpréteur : {', '.join(INTERP)})")
    out["exec"] = exe

    groups = m.get("groups") or []
    if not isinstance(groups, list) or any(g not in GROUPS for g in groups):
        raise ValueError(f"plugin.json : « groups » possibles : {', '.join(GROUPS)}")
    out["groups"] = sorted(set(groups))
    req = m.get("requires") or []
    if not isinstance(req, list) or len(req) > 10 or any(not isinstance(c, str) or not CMD_RX.match(c) for c in req):
        raise ValueError("plugin.json : « requires » : liste de commandes système (10 max)")
    out["requires"] = req
    pkgs = m.get("apt") or []
    if not isinstance(pkgs, list) or len(pkgs) > 10 or any(not isinstance(p, str) or not PKG_RX.match(p) for p in pkgs):
        raise ValueError("plugin.json : « apt » : liste de paquets Debian (10 max)")
    out["apt"] = pkgs
    apis = m.get("api") or []
    if not isinstance(apis, list) or any(a not in APIS for a in apis):
        raise ValueError(f"plugin.json : « api » possibles : {', '.join(APIS)}")
    out["api"] = sorted(set(apis))
    dsp = m.get("dsp") or []
    if not isinstance(dsp, list) or any(x not in DSP for x in dsp):
        raise ValueError(f"plugin.json : « dsp » possibles : {', '.join(DSP)}")
    out["dsp"] = sorted(set(dsp))
    storage = m.get("storage") or []
    if not isinstance(storage, list) or any(x not in STORAGE for x in storage):
        raise ValueError(f"plugin.json : « storage » possibles : {', '.join(STORAGE)}")
    out["storage"] = sorted(set(storage))
    out["settings"] = _settings(m.get("settings"))
    # « hardware » : {"ir-tx": {}, "ir-rx": {"pin": "RÉGLAGE"}, "bluetooth": {"setting": "RÉGLAGE"}} ; la broche du
    # récepteur infrarouge, la qualité SBC du Bluetooth viennent d'un réglage du plugin
    hw = m.get("hardware") or {}
    if isinstance(hw, list):
        hw = {k: {} for k in hw if isinstance(k, str)}
    if not isinstance(hw, dict) or any(k not in HARDWARE or not isinstance(v, dict) for k, v in hw.items()):
        raise ValueError(f"plugin.json : « hardware » possibles : {', '.join(HARDWARE)}")
    keys = [s["key"] for s in out["settings"]]
    out["hardware"] = {}
    for k, v in sorted(hw.items()):
        out["hardware"][k] = {}
        for field in ("pin", "setting"):
            ref = v.get(field)
            if ref is not None and ref not in keys:
                raise ValueError(f"plugin.json : « {field} » de {k} : clé d'un réglage du plugin attendue")
            if ref:
                out["hardware"][k][field] = ref

    acts = m.get("actions") or []
    if not isinstance(acts, list) or len(acts) > 32:
        raise ValueError("plugin.json : « actions » : liste de 32 boutons max")
    out["actions"] = []
    for a in acts:
        if not isinstance(a, dict) or not isinstance(a.get("id"), str) or not ACT_RX.match(a["id"]):
            raise ValueError("plugin.json : action invalide (id : a-z, 0-9, _ et -)")
        out["actions"].append({"id": a["id"], "label": _txt(a, "label", 40) or a["id"],
                               "confirm": _txt(a, "confirm", 200)})

    wp = m.get("web_port")
    if wp is not None and not (isinstance(wp, int) and not isinstance(wp, bool) and 1 <= wp <= 65535
                               or isinstance(wp, str) and wp in [s["key"] for s in out["settings"]]):
        raise ValueError("plugin.json : « web_port » : numéro de port, ou clé d'un réglage qui le contient")
    out["web_port"] = wp
    return out


# ---------------------------------------------------------------- réglages (fichier d'environnement)

def _esc(v):
    return '"' + re.sub(r'([\\"`$])', r"\\\1", v) + '"'


def read_conf(pid):
    kv = {}
    try:
        with open(conf_path(pid), encoding="utf-8", errors="replace") as f:
            for line in f:
                mt = re.match(r'^([A-Z][A-Z0-9_]*)=(?:"((?:[^"\\]|\\.)*)"|(.*))\s*$', line.rstrip("\n"))
                if mt:
                    kv[mt.group(1)] = re.sub(r"\\(.)", r"\1", mt.group(2)) if mt.group(2) is not None \
                        else mt.group(3).strip()
    except OSError:
        pass
    return kv


def write_conf(m, values):
    lines = [f"# Réglages du plugin {m['name']} (AudioPiTx), modifiés par la page web\n"]
    lines += [f"{s['key']}={_esc(values.get(s['key'], s['default']))}\n" for s in m["settings"]]
    write_atomic(conf_path(m["id"]), "".join(lines), 0o600)     # mots de passe éventuels : root seul


def merged_conf(m):
    """Réglages enregistrés encore valides, complétés par les valeurs par défaut (nouveaux réglages)."""
    old, out = read_conf(m["id"]), {}
    for s in m["settings"]:
        try:
            out[s["key"]] = clean_value(s, old[s["key"]]) if s["key"] in old else s["default"]
        except ValueError:
            out[s["key"]] = s["default"]
    return out


# ---------------------------------------------------------------- service systemd

def _q(a):
    """Argument de ExecStart : entre guillemets, % et $ doublés (spécificateurs et variables systemd)."""
    return '"' + a.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def _groups_present(groups):
    out = []
    for g in groups:
        try:
            import grp
            grp.getgrnam(g)
            out.append(g)
        except (ImportError, KeyError):
            pass
    return out


INSTRUMENTS = {"synth": "Synthé", "bass33": "Basse acid", "beat88": "Boîte à rythmes Beat88", "sampler": "Sampler"}  # joués par le moteur audio, une carte chacun dans la console
INSTRUMENT_API = {f"/api/{k}": k for k in INSTRUMENTS}
LIVE = ("midi", *INSTRUMENTS)                            # plugins joués en direct


def unit_text(m):
    d = os.path.join(ROOT, m["id"])
    exe = list(m["exec"])
    if exe[0] == "python3" and os.path.exists(os.path.join(d, ".venv", "bin", "python")):
        exe[0] = os.path.join(d, ".venv", "bin", "python")
    elif exe[0] in INTERP:
        exe[0] = INTERP[exe[0]]
    else:
        exe[0] = os.path.join(d, os.path.normpath(exe[0]))
    groups = _groups_present(m["groups"])
    usb = "usb" in m["storage"]
    sup = groups + _groups_present([USB_GROUP] if usb else [])
    # sans groupe de périphériques (audio, gpio…) : aucun accès à /dev
    grp_lines = ("SupplementaryGroups=" + " ".join(sup) + "\n" if sup else "") + ("" if groups else "PrivateDevices=yes\n")
    # Clé ou disque USB : son dossier seul en écriture ; fichiers et dossiers créés lisibles et modifiables par le
    # groupe (l'utilisateur créé par systemd peut changer d'un démarrage à l'autre), rien pour les autres
    usb_lines = ("# Clé ou disque USB (« storage » de plugin.json) : monté par la page web dans "
                 f"{USB_PARENT}/usb\nReadWritePaths=-{USB_PARENT}\nUMask=0007\n") if usb else ""
    name = m["name"].replace("%", "%%")
    # Réseau privé ZeroTier : le démon (root) démarre avec le plugin, au démarrage du Pi compris
    zt = " zerotier-one.service" if "zerotier" in m["hardware"] else ""
    # Familles de sockets : réseau IP, local et netlink (adresses des interfaces) ; Bluetooth seulement s'il est déclaré
    fam = "AF_UNIX AF_INET AF_INET6 AF_NETLINK" + (" AF_BLUETOOTH" if "bluetooth" in m["hardware"] else "")
    port = os.environ.get("AUDIOPITX_WEB_PORT", "80")
    api = f"Environment=AUDIOPITX_API=http://127.0.0.1:{port}\n" if port.isdecimal() and port != "80" else ""   # port changé
    # Clavier et pads : une note n'attend pas la page ni un autre plugin (le moteur audio, en temps réel, passe toujours avant)
    nice = "# Joué en direct : passe avant la page et les autres plugins\nNice=-5\n" if m["id"] in LIVE else "# Moins prioritaire que l'émetteur et les flux\nNice=5\n"
    return f"""# Généré par la page web d'AudioPiTx à l'installation du plugin : ne pas modifier.
[Unit]
Description=AudioPiTx, plugin : {name}
After=network-online.target audiopitx-engine.service{zt}
Wants=network-online.target{zt}
# Relancé tant qu'il s'arrête sur une erreur (réseau ou appareil absent un moment), de plus en plus lentement
StartLimitIntervalSec=0

[Service]
Environment=AUDIOPITX_PLUGIN_ID={m['id']}
Environment=AUDIOPITX_PLUGIN_DIR={d}
Environment=PYTHONPATH={LIB}
Environment=PYTHONUNBUFFERED=1
Environment=PYTHONDONTWRITEBYTECODE=1
{api}EnvironmentFile=-{conf_path(m['id'])}
{"EnvironmentFile=-" + token_path(m['id']) if m["api"] else "# Pas d'accès à l'API de la page web (champ « api » de plugin.json)"}
{"EnvironmentFile=-" + zerotier_env_path(m['id']) + chr(10) if "zerotier" in m["hardware"] else ""}WorkingDirectory={d}
ExecStart={' '.join(_q(a) for a in exe)}
# Utilisateur sans droits créé par systemd, système en lecture seule sauf ses dossiers
DynamicUser=yes
StateDirectory={PREFIX}{m['id']}
RuntimeDirectory={PREFIX}{m['id']}
{grp_lines}# /dev/shm : niveaux du moteur audio lisibles, rien d'écrit (fichiers des autres services) ; flux audio commun
# lu dans /run/audiopitx/audio (lecture seule) ; état du plugin dans son propre dossier /run/{PREFIX}{m['id']}
ReadOnlyPaths=/dev/shm
{usb_lines}ProtectHome=yes
ProtectProc=invisible
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
RestrictNamespaces=yes
RestrictRealtime=yes
LockPersonality=yes
# Appels système d'un service ordinaire seulement ; un appel hors liste échoue (EPERM) au lieu de tuer le plugin
SystemCallFilter=@system-service
SystemCallErrorNumber=EPERM
RestrictAddressFamilies={fam}
MemoryMax=300M
# Un plugin qui s'emballe ne prend pas plus de 80 % d'un cœur (le plus gourmand, Discord, en prend 43 % sur un Pi 2) :
# la page, les flux et le moteur gardent de quoi tourner
CPUQuota=80%
{nice}Restart=on-failure
RestartSec=5
RestartSteps=5
RestartMaxDelaySec=60
# Arrêt demandé au plugin seul : il termine lui-même les programmes qu'il a lancés (flac finit son fichier) ; ceux qui
# restent après lui sont tués
KillMode=mixed

[Install]
WantedBy=multi-user.target
"""


USER_TAG = "AudioPiTx, plugin (bus D-Bus)"


def needs_bus_user(m):
    """Plugin qui parle au bus D-Bus du système (BlueZ, bluez-alsa : « hardware » bluetooth). Le bus ne connaît pas
    les utilisateurs créés à la volée par systemd (dbus-daemon tourne avec SYSTEMD_NSS_DYNAMIC_BYPASS=1) et coupe
    leur connexion. Un utilisateur système du nom du service (audiopitx-plugin-ID) est donc créé : systemd le prend
    à la place d'un utilisateur dynamique, avec le même bac à sable (DynamicUser=yes reste)."""
    return "bluetooth" in m["hardware"]


def ensure_bus_user(m):
    name = PREFIX + m["id"]
    if not needs_bus_user(m) or len(name) > 32 or run("getent", "passwd", name).strip():
        return
    run("useradd", "--system", "--user-group", "--no-create-home", "--home-dir", "/nonexistent",
        "--shell", "/usr/sbin/nologin", "--comment", USER_TAG, name)


def remove_bus_user(pid):
    """Utilisateur système d'un plugin désinstallé, s'il a été créé ici."""
    name = PREFIX + pid
    if USER_TAG in run("getent", "passwd", name):
        run("userdel", name)


def write_unit(m):
    """Écrit le service s'il a changé ; renvoie True dans ce cas (daemon-reload à faire)."""
    ensure_token(m)
    ensure_bus_user(m)
    path = os.path.join(UNIT_DIR, unit_name(m["id"]))
    txt = unit_text(m)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            if f.read() == txt:
                return False
    except OSError:
        pass
    write_atomic(path, txt)
    return True


def _folders(base):
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    return [n for n in names if ID_RX.match(n) and n not in RESERVED
            and os.path.isfile(os.path.join(base, n, "plugin.json"))]


def installed_ids():
    return _folders(ROOT)


def _on_disk(pid, names):
    """Nom demandé, repris de la liste des dossiers présents : jamais un chemin composé par le demandeur."""
    for n in names:
        if n == pid:
            return n
    raise KeyError(pid)


def _clean_stages():
    """Dossiers de travail (.new-…) laissés par une installation coupée (courant, page relancée), retirés au démarrage de la
    page. Coupée entre les deux renommages, la version d'avant n'est plus que là : elle est d'abord remise en place."""
    try:
        names = [n for n in os.listdir(ROOT) if n.startswith(".new-")]
    except OSError:
        return
    for n in names:
        stage = os.path.join(ROOT, n)
        old = os.path.join(stage, "old")
        try:
            if os.path.isdir(old):
                pid = load_manifest(old)["id"]
                if not os.path.exists(os.path.join(ROOT, pid)):
                    os.rename(old, os.path.join(ROOT, pid))
                    print(f"Plugin {pid} : installation coupée, version d'avant remise en place", flush=True)
        except (OSError, ValueError) as e:
            print(f"Plugins, {n} : {e}", flush=True)
            continue                        # peut-être la seule copie : gardée
        shutil.rmtree(stage, ignore_errors=True)


def refresh_units():
    """Au démarrage de la page web : services à jour (après une mise à jour d'AudioPiTx)."""
    changed = []
    with LOCK:
        _clean_stages()
        for pid in installed_ids():
            try:
                if write_unit(load_manifest(os.path.join(ROOT, pid))):
                    changed.append(unit_name(pid))
            except (ValueError, OSError):
                pass
        if changed:
            run("systemctl", "daemon-reload")
            run("systemctl", "try-restart", *changed)     # plugins en marche : nouveau service appliqué
    # À part : Bluetooth et ZeroTier peuvent se faire attendre (plus de 10 s si zerotier-one est en panne), et la page
    # n'ouvrait son port qu'ensuite
    threading.Thread(target=hardware_sync, daemon=True, name="materiel").start()


SVC_PROPS = "Id,ActiveState,SubState,UnitFileState,NRestarts,Result,ActiveEnterTimestamp"


def unit_states(ids):
    """État des services des plugins, demandé directement à systemd (audiopitx_systemd, sans lancer systemctl)."""
    if not ids:
        return {}
    out = {}
    for kv in systemd.show([unit_name(i) for i in ids], SVC_PROPS.split(",")).values():
        if kv.get("Id", "").startswith(PREFIX):
            out[kv["Id"][len(PREFIX):-len(".service")]] = kv
    return out


# ---------------------------------------------------------------- liste pour la page web

_MCACHE = {}


def manifest_cached(d):
    """plugin.json relu seulement s'il a changé (la page interroge la liste toutes les 2 s)."""
    p = os.path.join(d, "plugin.json")
    try:
        mt = os.stat(p).st_mtime_ns
    except OSError:
        mt = None
    hit = _MCACHE.get(p)
    if hit and hit[0] == mt:
        if isinstance(hit[1], Exception):
            raise ValueError(str(hit[1]))       # neuve à chaque fois : la même grossirait de sa trace à chaque levée
        return hit[1]
    try:
        m = load_manifest(d)
    except ValueError as e:
        _MCACHE[p] = (mt, e)
        raise
    _MCACHE[p] = (mt, m)
    return m


_ACACHE = {}


def cached_apt_missing(pkgs):
    """Paquets absents, revérifiés au plus toutes les 30 s (la liste est demandée toutes les 2,5 s)."""
    key = tuple(pkgs)
    hit = _ACACHE.get(key)
    if hit and time.monotonic() - hit[0] < 30:
        return hit[1]
    val = apt_missing(pkgs)
    _ACACHE[key] = (time.monotonic(), val)
    return val


def _finite(s):
    v = float(s)
    return v if math.isfinite(v) else None


def parse_state(txt):
    """État JSON publié par un service ou un plugin : dictionnaire, ou None s'il est illisible (vide, tronqué, imbriqué
    trop profond). NaN et infinis, que les navigateurs refusent, deviennent null : une seule valeur abîmée rendait
    toute la réponse de la page illisible."""
    try:
        st = json.loads(txt, parse_float=_finite, parse_constant=lambda _: None)
    except (ValueError, RecursionError):
        return None
    return st if isinstance(st, dict) else None


def state_age(st):
    """Âge en secondes d'un état publié (clé « t », heure du Pi) ; infini s'il n'est pas daté, ou daté du futur."""
    t = st.get("t")
    if isinstance(t, bool) or not isinstance(t, (int, float)):
        return math.inf
    try:
        age = time.time() - t
    except OverflowError:                    # entier démesuré
        return math.inf
    return age if age > -60 else math.inf


def read_status(pid):
    raw = read_from_plugin(f"{RUN_ROOT}/{PREFIX}{pid}/status.json")
    st = parse_state(raw.decode("utf-8", "replace")) if raw else None
    if st is None:
        return None
    age = state_age(st)                      # écrit par le plugin
    items = st.get("items") if isinstance(st.get("items"), list) else []
    data = st.get("data") if isinstance(st.get("data"), dict) else {}
    data = {str(k)[:40]: (v[:200] if isinstance(v, str) else v) for k, v in list(data.items())[:20]
            if v is None or isinstance(v, (bool, int, float, str))}
    lists = st.get("choices") if isinstance(st.get("choices"), dict) else {}
    choices = {k: [[c[0], c[1][:120]] for c in v[:50] if isinstance(c, list) and len(c) == 2
                   and all(isinstance(x, str) for x in c) and 0 < len(c[0]) <= 200 and not CTRL_RX.search(c[0] + c[1])]
               for k, v in list(lists.items())[:5] if KEY_RX.match(k) and isinstance(v, list)}
    return {"text": str(st.get("text", ""))[:300], "ok": st.get("ok") if st.get("ok") in (True, False, None) else None,
            "items": [[str(i[0])[:60], str(i[1])[:300]] for i in items[:20] if isinstance(i, list) and len(i) == 2],
            "data": data, "choices": choices, "stale": age > STATUS_MAX_AGE}


def _image(pid):
    """Illustration du plugin (image.svg à côté de plugin.json) : (chemin, stat), ou None. Celle du plugin installé, sinon
    celle du catalogue (plugin installé avant que le sien n'en ait une)."""
    if not isinstance(pid, str) or not ID_RX.match(pid) or pid in RESERVED:
        return None
    for d in (ROOT, CATALOG):
        p = os.path.join(d, pid, "image.svg")
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode) and 0 < st.st_size <= MAX_IMAGE:
            return p, st
    return None


def image_path(pid):
    """Fichier de l'illustration ; KeyError si le plugin n'en a pas."""
    hit = _image(_on_disk(pid, _folders(ROOT) + _folders(CATALOG)))
    if not hit:
        raise KeyError(pid)
    return hit[0]


def image_tag(pid):
    """Version de l'illustration, mise dans son adresse : elle change avec le fichier (mise à jour) ; None sans image."""
    hit = _image(pid)
    return hit and f"{hit[1].st_mtime_ns:x}-{hit[1].st_size:x}"


def catalog():
    out = []
    try:
        names = sorted(os.listdir(CATALOG))
    except OSError:
        return out
    for n in names:
        d = os.path.join(CATALOG, n)
        try:
            m = manifest_cached(d)
        except ValueError:
            continue
        out.append(dict({k: m[k] for k in ("id", "name", "version", "category", "description", "author", "apt", "api", "dsp",
                                           "storage", "hardware")}, image=image_tag(m["id"])))
    return out


def web_port(m, conf):
    """Port de la page du plugin : un nombre, ou le nom du réglage qui le donne."""
    wp = m["web_port"]
    if isinstance(wp, str):
        try:
            wp = int(conf.get(wp) or 0) or None
        except ValueError:
            wp = None
    return wp


def instrument_state(pid):
    """État d'un instrument (INSTRUMENTS), tel qu'il le publie, pour sa carte dans la console ; None s'il ne tourne pas. age :
    ancienneté de cet état, en secondes (l'heure du navigateur n'est pas celle du Pi)."""
    raw = read_from_plugin(f"{RUN_ROOT}/{PREFIX}{pid}/state.json")
    st = parse_state(raw.decode("utf-8", "replace")) if raw else None
    age = state_age(st) if st else math.inf
    return {**st, "age": max(0.0, age)} if age < 5 else None


def instrument_send(pid, body):
    """Commande de la carte, remise à l'instrument par sa prise locale ; il la vérifie lui-même. OSError : pas remise."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
        s.setblocking(False)                 # plugin figé, file pleine : refusé tout de suite
        s.sendto(b"j" + json.dumps(body).encode(), f"{RUN_ROOT}/{PREFIX}{pid}/keys.sock")


def running(pid):
    """Plugin installé et en marche, pour la console : son état publié et le port de sa page, sinon None.
    Sans systemd : le dossier /run du plugin n'existe que pendant qu'il tourne, et un état périmé veut dire
    qu'il ne répond plus. Assez léger pour être relu chaque seconde."""
    d = os.path.join(ROOT, pid)
    if not ID_RX.match(pid) or pid in RESERVED:
        return None
    st = read_status(pid)
    if not st or st["stale"]:
        return None
    try:
        m = manifest_cached(d)
    except ValueError:
        return None
    return {"id": pid, "name": m["name"], "version": m["version"], "status": st,
            "actions": [a["id"] for a in m["actions"]], "web_port": web_port(m, merged_conf(m))}


def listing(only="", secret=False):
    """Plugins installés et catalogue ; only : ce plugin seul, sans le catalogue (carte de l'onglet Flux & réglages).
    Mots de passe et adresses à jeton cachés (masked), sauf secret=True : jamais pour une réponse de la page."""
    ids = [i for i in installed_ids() if not only or i == only]
    states = unit_states(ids)
    cat = [] if only else catalog()
    known = {c["id"]: c["category"] for c in cat}       # plugin installé avant les catégories : celle du catalogue
    plugins = []
    for pid in ids:
        d = os.path.join(ROOT, pid)
        try:
            m = manifest_cached(d)
        except ValueError as e:
            plugins.append({"id": pid, "name": pid, "category": known.get(pid, OTHER), "error": str(e),
                            "service": states.get(pid, {})})
            continue
        conf = merged_conf(m)
        wp = web_port(m, conf)
        if not secret:
            conf = {s["key"]: masked(s, conf[s["key"]]) for s in m["settings"]}
        plugins.append(dict(m, conf=conf, web_port=wp, service=states.get(pid, {}),
                            category=known.get(pid, OTHER) if m["category"] == OTHER else m["category"],
                            status=read_status(pid), image=image_tag(pid),
                            missing=[c for c in m["requires"] if not shutil.which(c)],
                            missing_apt=cached_apt_missing(m["apt"]),
                            venv=os.path.isdir(os.path.join(d, ".venv"))))
    if only:
        return {"plugins": plugins}
    with LOCK:
        job = dict(JOB)
    return {"plugins": plugins, "catalog": cat, "categories": [list(c) for c in CATEGORIES.items()], "job": job or None}


def listing_for_plugins():
    """Ce qu'un plugin voit des autres (jeton « plugins ») : ni réglages (mots de passe) ni journal."""
    ids = installed_ids()
    states = unit_states(ids)
    out = []
    for pid in ids:
        try:
            m = manifest_cached(os.path.join(ROOT, pid))
        except ValueError:
            continue
        sv = states.get(pid, {})
        out.append({"id": pid, "name": m["name"], "version": m["version"], "actions": [a["id"] for a in m["actions"]],
                    "active": sv.get("ActiveState") == "active", "enabled": sv.get("UnitFileState") == "enabled",
                    "status": read_status(pid) if sv.get("ActiveState") == "active" else None})
    return {"plugins": out}


def log(pid, n=80):
    pid = _on_disk(pid, installed_ids())
    return run("journalctl", "-u", unit_name(pid), "-n", str(n), "--no-pager", "-o", "short-iso", timeout=10)


# ---------------------------------------------------------------- installation

def _job(**kw):
    with LOCK:
        JOB.update(kw, t=time.time())


def _job_log(txt):
    with LOCK:
        JOB["log"] = (JOB.get("log", "") + txt)[-6000:]


def _unzip(data, dest):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("archive ZIP illisible") from None
    infos = z.infolist()
    if len(infos) > MAX_FILES:
        raise ValueError(f"archive trop grande ({MAX_FILES} fichiers max)")
    total = 0
    for i in infos:
        name = i.filename.replace("\\", "/")
        parts = [p for p in name.split("/") if p not in ("", ".")]
        if not parts or parts[0] == "__MACOSX":
            continue
        if name.startswith("/") or ".." in parts or ":" in parts[0]:
            raise ValueError(f"chemin refusé dans l'archive : {i.filename}")
        mode = i.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise ValueError(f"lien symbolique refusé dans l'archive : {i.filename}")
        path = os.path.join(dest, *parts)
        if i.is_dir() or name.endswith("/"):
            os.makedirs(path, exist_ok=True)
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with z.open(i) as src, open(path, "wb") as out:
            while True:
                buf = src.read(1 << 16)
                if not buf:
                    break
                total += len(buf)
                if total > MAX_UNZIPPED:
                    raise ValueError(f"contenu trop grand ({MAX_UNZIPPED >> 20} Mo max décompressé)")
                out.write(buf)
        os.chmod(path, 0o755 if mode & 0o111 else 0o644)


def _plugin_root(d):
    """Dossier qui contient plugin.json : la racine de l'archive, ou son unique sous-dossier (archives GitHub)."""
    if os.path.isfile(os.path.join(d, "plugin.json")):
        return d
    subs = [e for e in os.listdir(d) if not e.startswith(".") and e != "__MACOSX"]
    if len(subs) == 1 and os.path.isfile(os.path.join(d, subs[0], "plugin.json")):
        return os.path.join(d, subs[0])
    raise ValueError("plugin.json introuvable à la racine de l'archive")


class _Redirect(urllib.request.HTTPRedirectHandler):
    """Une adresse https:// ne redescend pas en http:// en suivant une redirection."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.full_url.startswith("https://") and not newurl.startswith("https://"):
            raise urllib.error.URLError("redirection vers une adresse non chiffrée refusée")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _clear_ok(url):
    """http:// : le code reçu peut être remplacé en route ; admis seulement depuis une machine du réseau local
    (adresse IP privée, ou nom en .local), pour qui met au point un plugin."""
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
    except ValueError:
        return False
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return host.endswith(".local")


def _download(url):
    mt = re.match(r"^https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url)
    if mt:                                  # adresse d'un dépôt GitHub : archive de sa branche principale
        url = f"https://github.com/{mt.group(1)}/{mt.group(2)}/archive/HEAD.zip"
    _job_log(f"Téléchargement de {url}\n")
    req = urllib.request.Request(url, headers={"User-Agent": "AudioPiTx"})
    try:
        with urllib.request.build_opener(_Redirect).open(req, timeout=30) as r:
            data = r.read(MAX_ZIP + 1)
    except (OSError, ValueError) as e:
        raise ValueError(f"téléchargement impossible : {getattr(e, 'reason', e)}") from None
    if len(data) > MAX_ZIP:
        raise ValueError(f"archive trop grande ({MAX_ZIP >> 20} Mo max)")
    return data


def _fix_perms(d):
    """Code du plugin : root, non modifiable par le plugin lui-même."""
    for base, dirs, files in os.walk(d):
        for n in dirs:
            p = os.path.join(base, n)
            if os.path.islink(p):
                raise ValueError(f"lien symbolique refusé : {n}")
            os.chmod(p, 0o755)
        for n in files:
            p = os.path.join(base, n)
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                raise ValueError(f"fichier spécial refusé : {n}")
            os.chmod(p, 0o755 if st.st_mode & 0o111 else 0o644)
    os.chmod(d, 0o755)


def _drop_venv(src):
    """Retire un « .venv » livré dans l'archive : Python y exécute des fichiers (.pth) dès son démarrage, et
    « python3 -m venv » lancé dessus les aurait donc exécutés avec les droits de la page web."""
    for n in os.listdir(src):
        if n.lower() == ".venv":
            p = os.path.join(src, n)
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p)
            else:
                os.unlink(p)


def _nobody_unit(cmd, home, timeout, writable):
    """La même commande dans un service passager de systemd : droits d'écriture réduits à « writable », et arrêt de
    tout ce que la commande a lancé, même détaché (setsid), par le groupe de contrôle du service."""
    import pwd
    nobody = pwd.getpwnam("nobody")
    paths = " ".join('"' + re.sub(r'(["\\])', r"\\\1", p) + '"' for p in writable)
    props = (f"User={nobody.pw_uid}", f"Group={nobody.pw_gid}", f"WorkingDirectory={home}", f"RuntimeMaxSec={timeout}",
             "KillSignal=SIGKILL", "PartOf=audiopitx-web.service", "ProtectSystem=strict", f"ReadWritePaths={paths}",
             "ProtectHome=yes", "PrivateDevices=yes", "ProtectProc=invisible", "ProtectKernelTunables=yes",
             "ProtectKernelModules=yes", "ProtectKernelLogs=yes", "ProtectControlGroups=yes", "NoNewPrivileges=yes",
             "RestrictNamespaces=yes", "RestrictSUIDSGID=yes")
    env = (f"HOME={home}", f"TMPDIR={home}", "PATH=/usr/bin:/bin", "LANG=C.UTF-8", "PYTHONNOUSERSITE=1")
    return ["systemd-run", "--wait", "--pipe", "--collect", "--quiet", "--description=audiopitx-pip",
            *(f"--property={p}" for p in props), *(f"--setenv={e}" for e in env), "--",
            # systemd remplace « $NOM » par une variable, sauf dans le chemin du programme : lancé par sh, le chemin de
            # la commande (dossier choisi par l'auteur du plugin) est protégé comme le reste
            "/bin/sh", "-c", 'exec "$$@"', "sh", *(a.replace("$", "$$") for a in cmd)]


def _as_nobody(cmd, home, timeout, writable):
    """Commande lancée sous nobody ; rien de ce qu'elle a lancé ne lui survit, pour qu'un programme laissé derrière par
    un paquet ne touche plus aux fichiers rendus ensuite à root. Sans systemd (conteneur d'essai), seul son groupe de
    processus est arrêté."""
    if os.path.isdir("/run/systemd/system"):
        t0 = time.monotonic()
        with tempfile.TemporaryFile() as out:
            rc = subprocess.run(_nobody_unit(cmd, home, timeout, writable), stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, timeout=timeout + 60).returncode
            if rc and time.monotonic() - t0 >= timeout:         # arrêtée par RuntimeMaxSec
                raise subprocess.TimeoutExpired(cmd, timeout)
            return rc, _tail(out)
    import pwd
    nobody = pwd.getpwnam("nobody")
    with tempfile.TemporaryFile() as out:   # sans nom : rien que nobody puisse remplacer par un lien
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, user=nobody.pw_uid,
                             group=nobody.pw_gid, extra_groups=[], cwd=home, start_new_session=True,
                             env={"HOME": home, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONNOUSERSITE": "1"})
        try:
            rc = p.wait(timeout)
        finally:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:                 # groupe déjà vide
                pass
            p.wait()
        return rc, _tail(out)


def _tail(f):
    f.seek(max(0, f.seek(0, os.SEEK_END) - 5000))
    return f.read().decode("utf-8", "replace")


def _pip(src, old):
    """Dépendances Python : environnement repris de la version installée si requirements.txt n'a pas changé,
    sinon recréé ; création et pip tournent sous nobody (le code des paquets n'est jamais exécuté en root)."""
    req = os.path.join(src, "requirements.txt")
    venv = os.path.join(src, ".venv")
    if not os.path.isfile(req):
        return
    oreq, ovenv = os.path.join(old, "requirements.txt"), os.path.join(old, ".venv")
    if os.path.isdir(ovenv) and os.path.isfile(oreq):
        with open(req, "rb") as a, open(oreq, "rb") as b:
            if a.read() == b.read():
                _job_log("Dépendances Python inchangées : environnement conservé.\n")
                shutil.copytree(ovenv, venv, symlinks=True)
                return
    _job(msg="Installation des dépendances Python (plusieurs minutes sur un Pi 2)…")
    import pwd
    nobody = pwd.getpwnam("nobody")
    home = tempfile.mkdtemp(prefix="audiopitx-pip-")
    os.chmod(req, 0o644)
    try:
        os.mkdir(venv)
        for p in (venv, home):
            os.chown(p, nobody.pw_uid, nobody.pw_gid)
        try:
            rc, out = _as_nobody(["/usr/bin/python3", "-m", "venv", "--system-site-packages", venv], home, 600,
                                 (venv, home))
        except subprocess.TimeoutExpired:   # sans délai, l'installation restait « en cours » pour toujours
            raise ValueError("environnement Python : délai dépassé (10 min)") from None
        if rc:
            raise ValueError("environnement Python impossible à créer : " + out[-300:])
        # PyPI et piwheels coupent parfois une connexion ; pip la retente, mais une liste de versions perdue
        # donne « No matching distribution found » : l'installation est alors relancée (3 essais en tout)
        for attempt in range(3):
            rc, out = _as_nobody([os.path.join(venv, "bin", "python"), "-m", "pip", "install", "--no-cache-dir",
                                  "--disable-pip-version-check", "--no-input", "--retries", "10", "--timeout", "30",
                                  "-r", req], home, 1800, (venv, home))
            _job_log(out if not attempt else f"(essai {attempt + 1})\n{out}")
            if not rc or attempt == 2 or not PIP_NET_RX.search(out):
                break
            time.sleep(10)
        if rc:
            raise ValueError("pip a échoué (accès internet ? voir le détail)")
    except subprocess.TimeoutExpired:
        raise ValueError("pip : délai dépassé (30 min)") from None
    finally:
        shutil.rmtree(home, ignore_errors=True)
        for base, dirs, files in os.walk(venv):          # code installé : de nouveau à root, en lecture seule
            for n in dirs + files:
                os.lchown(os.path.join(base, n), 0, 0)
        if os.path.isdir(venv):
            os.chown(venv, 0, 0)


def _replaced(d):
    """Nom et version du plugin installé qu'une archive reçue remplace : elle a pris son identifiant, et reçoit ses réglages
    (mots de passe compris) ; la page le dit."""
    try:
        old = load_manifest(d)
        return f"{old['name']} {old['version']}"
    except ValueError:
        return os.path.basename(d)


def _install(kind, payload, held=None):
    """held : système réservé (update.claim), rendu avant d'annoncer la fin : l'installation suivante peut alors partir."""
    def end(**kw):
        if held:
            held.close()
        _job(**kw)
    os.makedirs(ROOT, exist_ok=True)
    stage = tempfile.mkdtemp(dir=ROOT, prefix=".new-")
    os.chmod(stage, 0o755)                  # pip (utilisateur nobody) doit pouvoir y entrer
    try:
        if kind == "catalog":
            src = os.path.join(CATALOG, _on_disk(payload, _folders(CATALOG)))
            shutil.copytree(src, os.path.join(stage, "p"), symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__", ".venv", ".state", ".run"))
            base = os.path.join(stage, "p")
        else:
            data = _download(payload) if kind == "url" else payload
            _unzip(data, os.path.join(stage, "p"))
            base = _plugin_root(os.path.join(stage, "p"))
        _drop_venv(base)
        m = load_manifest(base)
        _job(id=m["id"], msg=f"Installation de {m['name']} {m['version']}…")
        _fix_perms(base)
        dest = os.path.join(ROOT, m["id"])
        if "zerotier" in m["hardware"]:
            _job(msg="Dépôt officiel de ZeroTier…")
            zerotier.ensure_repo(_job_log)
        _apt(m["apt"])
        _ACACHE.clear()
        _pip(base, dest)
        unit = unit_name(m["id"])
        with LOCK:
            newer = os.path.isdir(dest)
            over = _replaced(dest) if newer and kind != "catalog" else ""
            was_active = newer and run("systemctl", "is-active", unit).strip() == "active"
            if was_active:
                run("systemctl", "stop", unit)
            try:
                if newer:
                    os.rename(dest, os.path.join(stage, "old"))
                os.rename(base, dest)
                write_conf(m, merged_conf(m))
                write_unit(m)
            except Exception:               # carte SD pleine… : la version d'avant est remise en place
                _put_back(m["id"], stage, newer, was_active)
                raise
            run("systemctl", "daemon-reload")
            if was_active:
                run("systemctl", "reset-failed", unit)
                run("systemctl", "restart", unit)
        end(state="ok", msg=f"{m['name']} {m['version']} remplace {over}, ses réglages sont gardés." if over else
            f"{m['name']} {m['version']} {'mis à jour' if newer else 'installé'}"
            + ("" if newer else " : réglez-le puis activez-le."))
        _changed()
    except ValueError as e:
        end(state="error", msg=str(e))
    except Exception as e:                  # erreur inattendue : affichée plutôt que perdue
        end(state="error", msg=f"erreur : {e!r}")
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _put_back(pid, stage, update, was_active):
    """Installation manquée au moment du remplacement (LOCK tenu) : version d'avant remise, service relancé s'il
    marchait ; plugin nouveau : retiré."""
    dest, old, unit = os.path.join(ROOT, pid), os.path.join(stage, "old"), unit_name(pid)
    try:
        if os.path.isdir(dest) and (os.path.isdir(old) or not update):     # nouvelle version déjà en place : écartée
            os.rename(dest, os.path.join(stage, "failed"))
        if os.path.isdir(old):
            os.rename(old, dest)
        if update:
            write_unit(load_manifest(dest))
        elif os.path.exists(os.path.join(UNIT_DIR, unit)):
            os.unlink(os.path.join(UNIT_DIR, unit))
    except (OSError, ValueError) as e:
        print(f"Plugin {pid} : version d'avant non rétablie : {e}", flush=True)
    run("systemctl", "daemon-reload")
    if was_active:
        run("systemctl", "restart", unit)


def version_cmp(a, b):
    """-1, 0 ou 1 (« 1.10.0 » > « 1.9.2 », 1.5 = 1.5.0) ; None si l'une ne commence pas par des chiffres."""
    def key(s):
        m = re.match(r"\s*v?(\d+(?:\.\d+)*)", str(s), re.I)
        return m and [int(x) for x in m.group(1).split(".")]
    x, y = key(a), key(b)
    if not x or not y:
        return None
    n = max(len(x), len(y))
    x, y = x + [0] * (n - len(x)), y + [0] * (n - len(y))
    return (x > y) - (x < y)


def start_install(kind, payload, downgrade=False):
    """kind : catalog (payload : id), url (adresse d'une archive ZIP ou d'un dépôt GitHub), zip (octets).
    Depuis le catalogue, revenir à une version plus ancienne que celle installée (envoyée par ZIP ou adresse)
    demande downgrade=True : sinon un clic sur « Mettre à jour » pourrait défaire une mise à jour."""
    with LOCK:
        if JOB.get("state") == "running":
            raise RuntimeError("une installation est déjà en cours")
        if kind == "catalog":
            try:
                name = _on_disk(payload, _folders(CATALOG))
            except KeyError:
                raise ValueError("plugin inconnu") from None
            try:
                new = manifest_cached(os.path.join(CATALOG, name))["version"]
                cur = load_manifest(os.path.join(ROOT, name))["version"] if name in installed_ids() else None
            except (ValueError, OSError):
                new = cur = None
            if not downgrade and version_cmp(new, cur) == -1:
                raise ValueError(f"la version installée ({cur}) est plus récente que celle du catalogue ({new})")
        if kind == "url" and (not isinstance(payload, str) or len(payload) > 500
                              or not re.match(r"^https?://[^\s\"'<>\\]+$", payload)):
            raise ValueError("adresse http:// ou https:// attendue")
        if kind == "url" and payload.startswith("http://") and not _clear_ok(payload):
            raise ValueError("adresse https:// attendue (http:// : seulement depuis une machine du réseau local)")
        held = update.claim("plugin")       # ni mise à jour ni arrêt du Pi pendant ce temps
        JOB.clear()
        JOB.update(id=None, state="running", msg="Préparation…", log="", t=time.time())
    threading.Thread(target=_install, args=(kind, payload, held), daemon=True).start()


# ---------------------------------------------------------------- gestion

def _manifest(pid):
    """(dossier, plugin.json) d'un plugin installé ; KeyError sinon."""
    pid = _on_disk(pid, installed_ids())
    return pid, load_manifest(os.path.join(ROOT, pid))


def dsp_state(block):
    """(installé, activé) : un plugin installé déclare ce traitement de l'émetteur ; l'un d'eux est activé."""
    ids = []
    for pid in installed_ids():
        try:
            if block in manifest_cached(os.path.join(ROOT, pid))["dsp"]:
                ids.append(pid)
        except ValueError:
            pass
    states = unit_states(ids)
    return bool(ids), any(states.get(i, {}).get("UnitFileState") == "enabled" for i in ids)


def hardware_wanted():
    """Overlays voulus par les plugins installés et activés (démarrés avec le Pi)."""
    return [o for m in _hardware_enabled() for o in hardware.overlays_for(m["hardware"], merged_conf(m))]


def _hardware_enabled():
    """Manifestes des plugins installés et activés qui déclarent du matériel."""
    ids, out = [], []
    for pid in installed_ids():
        try:
            if manifest_cached(os.path.join(ROOT, pid))["hardware"]:
                ids.append(pid)
        except ValueError:
            pass
    states = unit_states(ids)
    for pid in ids:
        if states.get(pid, {}).get("UnitFileState") != "enabled":
            continue
        out.append(manifest_cached(os.path.join(ROOT, pid)))
    return out


_HW_LOCK = threading.Lock()         # une mise en place du matériel à la fois (démarrage de la page, activation…)


def hardware_sync():
    """config.txt et overlays chargés à jour, Bluetooth prêt ou rendu (activation, réglage, désinstallation,
    démarrage de la page)."""
    with _HW_LOCK:
        try:
            enabled = _hardware_enabled()
            bt = [m for m in enabled if "bluetooth" in m["hardware"]]
            sbc = merged_conf(bt[0]).get(bt[0]["hardware"]["bluetooth"].get("setting") or "", "") if bt else ""
            bt_err = hardware.bluetooth_apply(bool(bt), sbc=str(sbc))
            zt_err = _zerotier_sync([m["id"] for m in enabled if "zerotier" in m["hardware"]])
            st = hardware.apply([o for m in enabled for o in hardware.overlays_for(m["hardware"], merged_conf(m))])
            if bt_err or zt_err:
                st["error"] = "; ".join(filter(None, [st.get("error"), *bt_err, *zt_err]))
            return st
        except Exception as e:              # la gestion des plugins ne doit pas échouer pour autant
            print("Matériel des plugins :", e, flush=True)
            return None


def _zerotier_sync(wanted_ids):
    """zerotier-one démarré tant qu'un plugin ZeroTier est activé ; son jeton remis à ces plugins seuls (redémarrés
    s'il change : premier démarrage du démon), retiré aux autres. Renvoie la liste des erreurs."""
    env, err = zerotier.apply(bool(wanted_ids))
    for pid in installed_ids():
        try:
            if "zerotier" not in manifest_cached(os.path.join(ROOT, pid))["hardware"]:
                continue
        except ValueError:
            continue
        path = zerotier_env_path(pid)
        want = env if pid in wanted_ids else ""
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                old = f.read()
        except OSError:
            old = None
        if want and old != want:
            write_atomic(path, want, 0o600)
            run("systemctl", "try-restart", unit_name(pid))
        elif not want and old is not None:
            os.unlink(path)
    if err:
        print("ZeroTier des plugins :", "; ".join(err), flush=True)
    return err


def _changed():
    hardware_sync()
    if ON_CHANGE:
        try:
            ON_CHANGE()
        except Exception as e:              # la gestion des plugins ne doit pas échouer pour autant
            print("Plugins, rappel :", e, flush=True)


def set_enabled(pid, on):
    _set_enabled(pid, on)
    _changed()


def _set_enabled(pid, on):
    with LOCK:
        pid, m = _manifest(pid)
        unit = unit_name(pid)
        if on:
            missing = [c for c in m["requires"] if not shutil.which(c)]
            if missing:
                raise ValueError("programme(s) système manquant(s) : " + ", ".join(missing)
                                 + " (à installer avec apt)")
            missing = apt_missing(m["apt"])
            if missing:
                raise ValueError("paquet(s) système manquant(s) : " + ", ".join(missing)
                                 + " (réinstaller le plugin depuis la page, ou sudo apt install " + " ".join(missing) + ")")
            for s in m["settings"]:
                if s["required"] and not merged_conf(m).get(s["key"]):
                    raise ValueError(f"réglage obligatoire : {s['label']}")
            write_unit(m) and run("systemctl", "daemon-reload")
            if "zerotier" in m["hardware"]:     # démon et jeton prêts avant le premier démarrage du plugin
                _zerotier_sync(sorted({pid, *[x["id"] for x in _hardware_enabled() if "zerotier" in x["hardware"]]}))
            run("systemctl", "reset-failed", unit)
            run("systemctl", "enable", "--now", unit)
        else:
            run("systemctl", "disable", "--now", unit)


def restart(pid):
    with LOCK:
        pid, _ = _manifest(pid)
        unit = unit_name(pid)
        # Désactivé, il démarrait sans son matériel ni ses traitements (Bluetooth : bluez-alsa plus réglé en émetteur)
        if run("systemctl", "is-enabled", unit).strip() == "disabled":
            raise ValueError("plugin à l'arrêt : le mettre sur « Marche »")
        run("systemctl", "reset-failed", unit)
        run("systemctl", "restart", unit)


def save_settings(pid, values):
    """Enregistre les réglages (tous vérifiés avant d'écrire) ; redémarre le plugin s'il tourne."""
    if not isinstance(values, dict):
        raise ValueError("réglages invalides")
    with LOCK:
        pid, m = _manifest(pid)
        cur, errors = merged_conf(m), []
        for s in m["settings"]:
            if s["key"] in values:
                v = values[s["key"]]
                if v and v == masked(s, cur[s["key"]]):      # secret renvoyé tel que la page l'a reçu : inchangé
                    continue
                try:
                    if s["type"] in ("password", "url") and MASK in str(v):
                        raise ValueError(f"{s['label']} : valeur cachée modifiée en partie, la saisir en entier")
                    cur[s["key"]] = clean_value(s, v)
                except ValueError as e:
                    errors.append(str(e))
        if errors:
            raise ValueError(" ; ".join(errors))
        write_conf(m, cur)
        if m["hardware"]:
            hardware_sync()                 # broche du récepteur changée : overlays à jour avant le redémarrage
        unit = unit_name(pid)
        active = run("systemctl", "is-active", unit).strip() == "active"
        if active:
            # redémarrage voulu : le compte des relances, qui les espace pour un plugin qui plante en boucle, repart de zéro
            run("systemctl", "reset-failed", unit)
            run("systemctl", "restart", unit)
        return active


def send_action(pid, act):
    pid, m = _manifest(pid)
    if act not in [a["id"] for a in m["actions"]]:
        raise ValueError("action inconnue")
    d = f"{RUN_ROOT}/{PREFIX}{pid}"
    if not os.path.isdir(d):
        raise ValueError("plugin arrêté")
    write_into_plugin(d, "cmd", act + "\n")


def uninstall(pid):
    name = _uninstall(pid)
    _changed()
    return name


def _remove(p):
    """Fichier, lien ou dossier retiré, s'il existe."""
    if os.path.isdir(p) and not os.path.islink(p):
        shutil.rmtree(p, ignore_errors=True)
        return
    try:
        os.unlink(p)
    except OSError:
        pass


def _forget(pid):
    """Réglages et données d'un plugin."""
    for p in (conf_path(pid), f"{DATA}/{PREFIX}{pid}", f"{DATA}/private/{PREFIX}{pid}"):
        _remove(p)


def _uninstall(pid, keep=False):
    """keep : réglages et données laissés sur la carte (plugin remplacé, voir rename)."""
    with LOCK:
        pid = _on_disk(pid, installed_ids())
        try:
            name = load_manifest(os.path.join(ROOT, pid))["name"]
        except ValueError:                      # plugin.json abîmé, ou d'une autre version de la page : retiré quand même
            name = pid
        unit = unit_name(pid)
        run("systemctl", "disable", "--now", unit)
        for p in (os.path.join(UNIT_DIR, unit), token_path(pid), zerotier_env_path(pid),
                  f"/dev/shm/audiopitx-monitor-plugin-{pid}"):
            try:
                os.unlink(p)
            except OSError:
                pass
        run("systemctl", "daemon-reload")
        run("systemctl", "reset-failed", unit)
        shutil.rmtree(os.path.join(ROOT, pid), ignore_errors=True)
        if not keep:
            _forget(pid)
            for old, new in RENAMED.items():                  # et ce que son remplacement avait laissé
                if new == pid and old not in installed_ids():
                    _forget(old)
        remove_bus_user(pid)
        _MCACHE.pop(os.path.join(ROOT, pid, "plugin.json"), None)
        return name


def retire():
    """Au démarrage de la page : désinstalle les plugins retirés d'AudioPiTx. Un plugin d'un autre auteur qui porterait le
    même nom n'a pas ce traitement dans « dsp » : il n'est pas touché."""
    for pid, block in RETIRED.items():
        try:
            with open(os.path.join(ROOT, pid, "plugin.json"), encoding="utf-8") as f:
                dsp = json.load(f).get("dsp")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(dsp, list) and block in dsp:
            _uninstall(pid)
            print(f"Plugin {pid} : retiré d'AudioPiTx, désinstallé", flush=True)


def _enabled(pid):
    return run("systemctl", "is-enabled", unit_name(pid)).strip() == "enabled"


def _renaming(new):
    """Note d'un remplacement commencé : {"on": à remettre en marche, "had": ce que le nouveau plugin avait déjà}."""
    return os.path.join(ROOT, f".reprise-{new}.json")


def rename():
    """Un plugin maintenant fourni sous un autre identifiant (RENAMED) est remplacé par le nouveau, qui reçoit une copie de ses réglages
    et de ses données, et son état marche / arrêt. Coupé en route, le travail reprend au démarrage suivant ; raté, l'ancien repart.
    Les réglages et les données de l'ancien restent sur la carte : revenir à une version d'avant les retrouve. Vrai si un plugin a changé."""
    done = False
    for old, new in RENAMED.items():
        try:
            if old in installed_ids() or os.path.exists(_renaming(new)):
                done = _rename(old, new) or done
        except Exception as e:                                # l'ancien reste, avec ses données
            print(f"Plugin {old} : remplacement par {new} impossible : {e}", flush=True)
    return done


def rename_later(busy):
    """rename, une fois la page ouverte et hors d'une mise à jour (busy) : tant qu'elle peut encore être annulée, rien n'est remplacé, et un
    plugin long à s'arrêter ne retarde pas la réponse de la page."""
    if not any(old in installed_ids() or os.path.exists(_renaming(new)) for old, new in RENAMED.items()):
        return
    while busy() or JOB.get("state") == "running":
        time.sleep(2)
    if rename():
        _changed()


def _rename(old, new):
    note, unit = _renaming(new), unit_name(new)
    with LOCK:
        try:
            with open(note, encoding="utf-8") as f:
                st = json.load(f)
            st = {"on": st["on"] is True, "had": list(st["had"])}
        except (OSError, ValueError, KeyError, TypeError):
            st = None
        if old in installed_ids():
            m = load_manifest(os.path.join(CATALOG, new))
            if load_manifest(os.path.join(ROOT, old))["author"] != m["author"]:
                return False                # plugin d'un autre auteur, du même nom
            was, data = (os.path.join(DATA, "private", PREFIX + pid) for pid in (old, new))
            made = {"program": os.path.join(ROOT, new), "conf": conf_path(new), "unit": os.path.join(UNIT_DIR, unit), "data": data}
            if st is None:
                if os.path.isdir(was) and os.path.isdir(data):
                    raise ValueError("les deux ont des données ; désinstaller celui qui ne sert pas")
                st = {"on": _enabled(old) or _enabled(new), "had": [k for k, p in made.items() if os.path.lexists(p)]}
                write_atomic(note, json.dumps(st))
            run("systemctl", "stop", unit_name(old), unit)
            try:
                _take_over(m, old, was, made, st["had"])
            except Exception:               # carte pleine… : rien n'a bougé chez l'ancien, il repart
                for k, p in made.items():
                    if k not in st["had"]:
                        _remove(p)
                _remove(note)
                run("systemctl", "daemon-reload")
                if _enabled(old):
                    run("systemctl", "start", unit_name(old))
                raise
            getattr(os, "sync", lambda: None)()               # la copie est sur la carte avant le retrait de l'ancien
            _uninstall(old, keep=True)
        if st is None:
            return False
        if st["on"] and new in installed_ids():
            run("systemctl", "enable", unit)
            run("systemctl", "start", unit)
        _remove(note)
    print(f"Plugin {old} : remplacé par {new}, réglages et données copiés", flush=True)
    return True


def _take_over(m, old, was, made, had):
    """Installe le nouveau plugin, avec les réglages et les données de l'ancien, sans rien changer à ceux-ci."""
    new, dest, data = m["id"], made["program"], made["data"]
    if not os.path.isdir(dest):
        stage = tempfile.mkdtemp(dir=ROOT, prefix=".new-")
        try:
            shutil.copytree(os.path.join(CATALOG, new), os.path.join(stage, "p"), ignore=shutil.ignore_patterns("__pycache__"))
            _fix_perms(os.path.join(stage, "p"))
            os.rename(os.path.join(stage, "p"), dest)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
    if "conf" not in had and os.path.exists(conf_path(old)):
        with open(conf_path(old), encoding="utf-8") as f:
            write_atomic(made["conf"], f.read(), 0o600)
    write_conf(m, merged_conf(m))
    write_unit(m)
    if "data" not in had and os.path.isdir(was):
        part = data + ".reprise"            # copie coupée en route : jamais prise pour la bonne
        _remove(part)
        _remove(data)
        try:
            shutil.copytree(was, part, symlinks=True)         # systemd le donne à l'utilisateur du nouveau service
            if os.path.lexists(os.path.join(part, old + ".json")):
                os.rename(os.path.join(part, old + ".json"), os.path.join(part, new + ".json"))
            os.rename(part, data)
        finally:
            _remove(part)
    run("systemctl", "daemon-reload")
