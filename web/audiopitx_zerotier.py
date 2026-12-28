"""Réseau privé ZeroTier pour un plugin (« hardware » zerotier de plugin.json), pour la page web (root).

ZeroTier relie le Pi à un réseau privé virtuel : la page web, l'appli Companion et SSH deviennent joignables depuis
un téléphone ou un PC du même réseau ZeroTier, hors de la maison, sans ouvrir de port sur la box.

Le démon zerotier-one tourne en root (interface réseau virtuelle) : il est géré ici, jamais par le plugin.
- Paquet : zerotier-one n'est dans aucune version de Debian. Le dépôt officiel de ZeroTier est ajouté à
  l'installation du plugin (fichier SOURCES), signé par la clé de ZeroTier fournie avec AudioPiTx (KEY_FILE,
  empreinte KEY_FINGERPRINT) et valable pour ce seul dépôt (Signed-By) ; rien n'est ajouté si zerotier-one est déjà
  installé, ou si un dépôt ZeroTier est déjà déclaré (installation faite à la main avec le script de ZeroTier).
- Service : le service du plugin réclame zerotier-one (Wants=, voir audiopitx_plugins.unit_text) : le démon
  démarre avec lui, au démarrage du Pi compris. Plugin désactivé ou désinstallé : zerotier-one est arrêté, et ne
  démarre plus seul avec le Pi, seulement si le dépôt a été ajouté ici (« géré ») ; une installation faite à la main
  n'est jamais arrêtée. Jamais de systemctl enable / disable en marche normale : le paquet a aussi un script SysV, et
  chacun prend 10 à 12 s sur un Pi 3 (mesuré), contre 0,1 s pour start. Paquet, dépôt et identité du Pi (/var/lib/zerotier-one) restent :
  réinstallé, le plugin retrouve la même adresse de nœud et les réseaux déjà autorisés.
- Accès du plugin : l'API locale du démon (http://127.0.0.1:9993) demande le jeton authtoken.secret, lisible par
  root seul. Il est passé au plugin dans un fichier d'environnement à part (EnvironmentFile, root seul), comme le
  jeton de l'API de la page web.

Bibliothèque standard uniquement.
"""
import os, re, subprocess, threading, time

KEY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "zerotier-archive-key.asc")
KEY_FINGERPRINT = "74A5 E9C4 58E1 A431 F1DA  57A7 1657 1988 23E5 2A61"
KEYRING = os.environ.get("AUDIOPITX_ZT_KEYRING", "/usr/share/keyrings/audiopitx-zerotier.asc")
SOURCES = os.environ.get("AUDIOPITX_ZT_SOURCES", "/etc/apt/sources.list.d/audiopitx-zerotier.sources")
APT_DIR = "/etc/apt"
BASE_URL = "https://download.zerotier.com/debian/"
SUITES = ("bookworm", "trixie")                 # Raspberry Pi OS (Debian 12 et 13), armhf et arm64 dans le dépôt
HOME = os.environ.get("AUDIOPITX_ZT_HOME", "/var/lib/zerotier-one")
DAEMON = "/usr/sbin/zerotier-one"
UNIT = "zerotier-one.service"
PACKAGE = "zerotier-one"
# Ligne de apt qui déclare le dépôt officiel (pas un commentaire, ni ce nom au milieu d'une autre adresse)
REPO_RX = re.compile(r"^[^#\n]*\bhttps?://download\.zerotier\.com/", re.M)


def run(*cmd, timeout=30, env=None):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:
        return 1, str(e)


def _write(path, txt, mode=0o644):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)     # jeton : jamais lisible par tous, même un instant
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        os.fchmod(f.fileno(), mode)
        f.write(txt)
    os.replace(tmp, path)


def codename():
    try:
        with open("/etc/os-release", encoding="utf-8") as f:
            m = re.search(r'^VERSION_CODENAME="?([a-z]+)"?\s*$', f.read(), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


def managed():
    """zerotier-one installé depuis le dépôt ajouté ici : la page web l'arrête quand aucun plugin n'en veut."""
    return os.path.exists(SOURCES)


def installed():
    return os.path.exists(DAEMON)


def _other_source():
    """Fichier de apt qui déclare déjà un dépôt ZeroTier (installation à la main), ou None."""
    files = [os.path.join(APT_DIR, "sources.list")]
    try:
        d = os.path.join(APT_DIR, "sources.list.d")
        files += [os.path.join(d, n) for n in sorted(os.listdir(d)) if n.endswith((".list", ".sources"))]
    except OSError:
        pass
    for p in files:
        if p == SOURCES:
            continue
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                if REPO_RX.search(f.read()):
                    return p
        except OSError:
            pass
    return None


def ensure_repo(log=print):
    """Dépôt officiel de ZeroTier prêt pour apt (installation d'un plugin qui déclare zerotier). ValueError avec un
    message lisible si le système n'est pas prévu ou si la liste du dépôt ne se télécharge pas."""
    if installed():
        return
    other = _other_source()
    if other:
        log(f"Dépôt ZeroTier déjà déclaré dans {other} : gardé tel quel.\n")
        return
    suite = codename()
    if suite not in SUITES:
        raise ValueError(f"ZeroTier : système « {suite or 'inconnu'} » non prévu (Raspberry Pi OS {' ou '.join(SUITES)})")
    try:
        with open(KEY_FILE, encoding="ascii") as f:
            key = f.read()
    except OSError as e:
        raise ValueError(f"ZeroTier : clé du dépôt absente ({e}) : réinstaller AudioPiTx") from None
    if "BEGIN PGP PUBLIC KEY BLOCK" not in key:
        raise ValueError("ZeroTier : clé du dépôt illisible : réinstaller AudioPiTx")
    os.makedirs(os.path.dirname(KEYRING), exist_ok=True)
    _write(KEYRING, key)
    _write(SOURCES, f"""# AudioPiTx : dépôt officiel de ZeroTier, ajouté par la page web pour le plugin ZeroTier.
# Signé par la clé de ZeroTier, Inc. (empreinte {KEY_FINGERPRINT}), valable pour ce dépôt seul.
# Retirer ce fichier rend zerotier-one à son propriétaire : la page web ne l'arrête plus.
Types: deb
URIs: {BASE_URL}{suite}
Suites: {suite}
Components: main
Signed-By: {KEYRING}
""")
    # Liste de ce seul dépôt : rapide, et une panne d'un autre dépôt ne bloque pas l'installation
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive", LANG="C.UTF-8")
    cmd = ["apt-get", "update", "-q", "-o", f"Dir::Etc::sourcelist={SOURCES}", "-o", "Dir::Etc::sourceparts=-",
           "-o", "APT::Get::List-Cleanup=0"]
    code, out = run(*cmd, timeout=600, env=env)
    log(f"$ {' '.join(cmd)}\n{out[-2000:]}\n")
    if code:
        raise ValueError("ZeroTier : liste du dépôt non téléchargée (accès internet ? voir le détail)")


def _state():
    _, en = run("systemctl", "is-enabled", UNIT)
    _, act = run("systemctl", "is-active", UNIT)
    return en.strip(), act.strip()


_FAILED = threading.Event()              # jeton introuvable la dernière fois


def apply(wanted):
    """Service zerotier-one démarré (wanted=True) ou arrêté s'il est géré ici. Renvoie (env, erreurs) : env, les
    lignes du fichier d'environnement du plugin (jeton et port de l'API du démon), vide s'il n'y en a pas."""
    err = []
    if not wanted:
        if managed() and installed():
            en, act = _state()
            if act in ("active", "activating", "reloading"):
                code, out = run("systemctl", "stop", UNIT)
                if code:
                    err.append(f"zerotier-one : {out[-200:]}")
            if en == "enabled":             # activé par l'installation du paquet : une fois, lent (script SysV)
                run("systemctl", "disable", UNIT, timeout=60)
        return "", err
    if not installed():
        return "", ["zerotier-one absent : réinstaller le plugin ZeroTier depuis la page"]
    if _state()[1] != "active":
        code, out = run("systemctl", "start", UNIT)
        if code:
            return "", [f"zerotier-one : {out[-200:]}"]
    token = ""
    # Premier démarrage : le démon crée son identité et son jeton (10 s au plus). Démon en panne : attendu une seule
    # fois, sinon chaque action sur n'importe quel plugin durerait 10 s de plus.
    for _ in range(4 if _FAILED.is_set() else 40):
        try:
            with open(os.path.join(HOME, "authtoken.secret"), encoding="ascii") as f:
                token = f.read().strip()
        except (OSError, ValueError):
            token = ""
        if token:
            break
        time.sleep(0.25)
    if not re.match(r"^[A-Za-z0-9]{8,128}$", token):
        _FAILED.set()
        return "", ["zerotier-one : jeton de l'API introuvable (service en panne ? voir journalctl -u zerotier-one)"]
    _FAILED.clear()
    port = "9993"
    try:
        with open(os.path.join(HOME, "zerotier-one.port"), encoding="ascii") as f:
            p = f.read().strip()
        if p.isdigit() and 0 < int(p) < 65536:
            port = p
    except OSError:
        pass
    return f"AUDIOPITX_ZT_TOKEN={token}\nAUDIOPITX_ZT_PORT={port}\n", err
