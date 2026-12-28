#!/usr/bin/env python3
"""Mot de passe de la page web d'AudioPiTx (et des pages des plugins, qui le font vérifier par la page).

Choix gardé dans /etc/default/audiopitx-web-auth, lisible par root seul :
  WEB_AUTH=none                                     page ouverte, par choix de l'utilisateur
  WEB_AUTH=pbkdf2_sha256$ITÉRATIONS$SEL$EMPREINTE   mot de passe (jamais en clair : empreinte PBKDF2-SHA256)
Fichier absent : choix pas encore fait ; la page reste ouverte et propose un mot de passe à chaque affichage.

Ancien réglage : variable AUDIOPITX_WEB_PASSWORD du service audiopitx-web (fichier de `systemctl edit`, lisible par
tous, et montrée à tout utilisateur par `systemctl show`). Reprise une fois sous forme d'empreinte : par la page au
démarrage, et par install.sh (--migrate-dropins), qui retire aussi la ligne du service.

Navigateur et appli envoient le mot de passe à chaque requête (authentification « Basic ») : une requête déjà
vérifiée est reconnue ensuite sans recalcul (0,3 s sur un Pi 3, 0,6 s sur un Pi 2). Après FAIL_MAX échecs en
FAIL_WINDOW secondes, une adresse reçoit 429 sans calcul jusqu'à la fin de la fenêtre.
"""
import base64
import hashlib
import hmac
import os
import re
import secrets
import sys
import threading
import time

PATH = os.environ.get("AUDIOPITX_WEB_AUTH", "/etc/default/audiopitx-web-auth")
ALGO = "pbkdf2_sha256"
ITER = 100_000
MIN_LEN, MAX_LEN = 8, 128
FAIL_MAX, FAIL_WINDOW = 5, 60
VIA_PLUGIN = "plugin:"            # adresse d'un visiteur donnée par la page d'un plugin (voir client_key de la page)
FAIL_MAX_PLUGINS = 30             # échecs admis dans la même fenêtre pour toutes ces adresses réunies
LEGACY_VAR = "AUDIOPITX_WEB_PASSWORD"

_lock = threading.Lock()
_calc = threading.BoundedSemaphore(2)          # au plus deux calculs d'empreinte à la fois : le Pi reste réactif
_st = {"mode": "unset", "hash": "", "gen": 0, "legacy": False}
_ok = {}                                       # empreinte rapide d'un en-tête Authorization vérifié -> génération
_fails = {}                                    # adresse -> instants des derniers échecs


def make_hash(pw, salt=None, it=ITER):
    salt = salt or secrets.token_bytes(16)
    d = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, it)
    return f"{ALGO}${it}${base64.b64encode(salt).decode()}${base64.b64encode(d).decode()}"


def check_hash(pw, stored):
    try:
        algo, it, salt, d = stored.split("$")
        it = int(it)
        if algo != ALGO or not 1000 <= it <= 10_000_000:
            return False
        got = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), base64.b64decode(salt, validate=True), it)
        return hmac.compare_digest(got, base64.b64decode(d, validate=True))
    except (ValueError, TypeError):
        return False


def _read():
    try:
        with open(PATH, encoding="utf-8", errors="replace") as f:
            m = re.search(r'^WEB_AUTH="?([^"\n]*)"?\s*$', f.read(), re.M)
    except FileNotFoundError:
        return None
    except OSError:
        return "error"
    return m.group(1) if m else "error"


def _write(value):
    """Fichier remplacé d'un coup, créé lisible et modifiable par root seul."""
    os.makedirs(os.path.dirname(PATH) or ".", exist_ok=True)
    tmp = PATH + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("# Mot de passe de la page web d'AudioPiTx (modifié par la page) : empreinte PBKDF2, jamais en clair.\n"
                "# none = page ouverte, par choix ; fichier absent = choix à faire au prochain affichage de la page.\n"
                f"WEB_AUTH={value}\n")
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o600)
    os.replace(tmp, PATH)


def _apply(value):
    """Met l'état en mémoire d'après la valeur du fichier (sous _lock)."""
    if value is None:
        _st.update(mode="unset", hash="")
    elif value == "none":
        _st.update(mode="none", hash="")
    elif value.startswith(ALGO + "$"):
        _st.update(mode="password", hash=value)
    else:                                      # fichier abîmé : rien n'est ouvert sans mot de passe
        _st.update(mode="locked", hash="")
    _st["gen"] += 1
    _ok.clear()


def load(legacy=""):
    """À appeler au démarrage de la page. legacy : ancienne variable AUDIOPITX_WEB_PASSWORD (reprise si aucun
    choix n'est encore enregistré)."""
    with _lock:
        value = _read()
        if value is None and legacy:
            value = make_hash(legacy)
            try:
                _write(value)
            except OSError:
                pass                           # en mémoire seulement : la page reste protégée
        _st["legacy"] = bool(legacy)
        _apply(value)


def mode():
    return _st["mode"]


def required():
    return _st["mode"] in ("password", "locked")


def summary():
    return {"mode": _st["mode"], "legacy": _st["legacy"], "min": MIN_LEN, "max": MAX_LEN}


def _parse_basic(h):
    if not h.startswith("Basic "):
        return None
    try:
        raw = base64.b64decode(h[6:].strip(), validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None
    return raw.split(":", 1)[1] if ":" in raw else None


def _blocked(addr, now):
    """Trop d'échecs récents (sous _lock) : de cette adresse, ou de tous les visiteurs des pages de plugins réunis.
    Un plugin donne lui-même l'adresse de son visiteur : en en inventant une par essai, il devinerait le mot de passe
    sans limite."""
    if len([t for t in _fails.get(addr, ()) if now - t < FAIL_WINDOW]) >= FAIL_MAX:
        return True
    return addr.startswith(VIA_PLUGIN) and FAIL_MAX_PLUGINS <= sum(
        now - t < FAIL_WINDOW for a, f in _fails.items() if a.startswith(VIA_PLUGIN) for t in f)


def verify(header, addr):
    """True : accès permis ; False : mot de passe absent ou faux (401) ; None : trop d'essais (429)."""
    with _lock:                                # changement en cours : attendre l'état qui correspond au fichier
        if not required():
            return True
    if not header:
        return False                           # premier affichage : le navigateur demande le mot de passe
    key = hashlib.sha256(header.encode("utf-8", "surrogateescape")).digest()
    now = time.monotonic()
    with _lock:
        gen, stored = _st["gen"], _st["hash"]
        if _ok.get(key) == gen:
            return True
        if _blocked(addr, now):
            return None
    pw = _parse_basic(header)
    if pw is None or not stored:
        _count(False, key, addr, gen)
        return False
    with _calc:
        # d'autres essais ont pu finir pendant l'attente du calcul : sans ce second contrôle, une rafale d'essais
        # envoyés à la fois passait tout entière avant la limite
        now = time.monotonic()
        with _lock:
            if _ok.get(key) == gen:
                return True
            if _blocked(addr, now):
                return None
        good = check_hash(pw, stored)
        _count(good, key, addr, gen)
    return good


def _count(good, key, addr, gen):
    """Résultat d'un essai : en-tête gardé comme vérifié, ou échec compté pour cette adresse."""
    now = time.monotonic()
    with _lock:
        if good and _st["gen"] == gen:
            if len(_ok) >= 64:
                _ok.clear()
            _ok[key] = gen
        elif not good:
            if len(_fails) > 1000:             # adresses sans échec récent oubliées ; les autres restent comptées
                for a in [a for a, f in _fails.items() if now - f[-1] >= FAIL_WINDOW]:
                    del _fails[a]
            _fails[addr] = [t for t in _fails.get(addr, ()) if now - t < FAIL_WINDOW] + [now]


def retry_after(addr):
    """Secondes avant qu'une adresse bloquée puisse réessayer."""
    with _lock:
        f = _fails.get(addr) or [time.monotonic()]
    return max(1, int(FAIL_WINDOW - (time.monotonic() - f[0])) + 1)


def set_password(pw):
    if not isinstance(pw, str) or not MIN_LEN <= len(pw) <= MAX_LEN:
        raise ValueError(f"mot de passe de {MIN_LEN} à {MAX_LEN} caractères")
    if any(ord(c) < 32 or ord(c) == 127 for c in pw):
        raise ValueError("caractère de contrôle refusé dans le mot de passe")
    value = make_hash(pw)
    with _lock:
        _write(value)
        _apply(value)
        _fails.clear()


def set_open():
    with _lock:
        _write("none")
        _apply("none")


# ---------------------------------------------------------------- reprise de l'ancien réglage (install.sh)

DROPIN_RX = re.compile(r'^\s*Environment\s*=\s*(.*)$')


def _split_line(line):
    """(valeur de AUDIOPITX_WEB_PASSWORD ou None, ligne sans elle ou None si plus rien) pour une ligne Environment=
    d'un service, avec ou sans guillemets ; (None, line) pour toute autre ligne."""
    m = DROPIN_RX.match(line)
    if not m:
        return None, line
    found, rest = None, []
    for q, w in re.findall(r'"([^"]*)"|(\S+)', m.group(1)):
        a = q or w
        if a.startswith(LEGACY_VAR + "="):
            found = a.split("=", 1)[1]
        else:
            rest.append(f'"{a}"' if q else a)
    if found is None:
        return None, line
    return found, ("Environment=" + " ".join(rest) + "\n") if rest else None


def migrate_dropins(d):
    """Reprend le mot de passe des fichiers de `systemctl edit audiopitx-web` (dossier d) sous forme d'empreinte,
    puis retire ces lignes. Renvoie le nombre de lignes retirées."""
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".conf"))
    except OSError:
        return 0
    found, removed = "", 0
    for n in names:
        p = os.path.join(d, n)
        with open(p, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        keep, changed = [], False
        for line in lines:
            v, rest = _split_line(line)
            if v is None:
                keep.append(line)
                continue
            changed, removed, found = True, removed + 1, v or found
            if rest:
                keep.append(rest)
        if changed:
            if _read() is None and found:
                _write(make_hash(found))
            st = os.stat(p)
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                f.writelines(keep)
            os.chmod(p + ".tmp", st.st_mode & 0o777)
            os.replace(p + ".tmp", p)
    return removed


def main():
    a = sys.argv[1:]
    if len(a) == 2 and a[0] == "--migrate-dropins":
        n = migrate_dropins(a[1])
        if n:
            print(f"Mot de passe de la page repris sous forme d'empreinte ({PATH}), {n} ligne(s) retirée(s) du service.")
    else:
        sys.exit("usage : audiopitx_auth.py --migrate-dropins DOSSIER")


if __name__ == "__main__":
    main()
