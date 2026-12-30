#!/usr/bin/env python3
"""Mises à jour d'AudioPiTx : vérification de la dernière version publiée sur GitHub, installation d'un clic et
retour à la version d'avant.

La version du projet (RELEASE) peut être republiée sous le même numéro : la comparaison se fait donc composant par
composant (page web, moteur audio, flux, SDK et plugins fournis), d'après le manifeste release.json publié avec
chaque version et celui de l'installation (écrit par install.sh dans /opt/audiopitx-web).

Vérification : au plus une fois par jour (et sur demande), si UPDATE_CHECK=1 (/etc/default/audiopitx-update) ; seule
la requête vers GitHub part du Pi, sans rien d'autre que l'en-tête « User-Agent: AudioPiTx ».
Installation : service systemd à part (audiopitx-update), qui survit au redémarrage de la page par install.sh ;
install.sh garde les sources installées (/var/lib/audiopitx/src/current) et les précédentes (…/previous).
Contrôle après l'installation : la page répond, le son avance, les services qui marchaient avant marchent encore. Sinon,
ou si install.sh échoue, la version en marche jusque-là est réinstallée : à distance, personne ne peut réparer le Pi.
Signature : chaque release porte l'archive AudioPiTx-X.Y.Z.tar.gz et sa signature (.sig, `ssh-keygen -Y sign`, faite
hors de GitHub par tools/signer_release.sh) ; le Pi la vérifie avec la clé publique de release-signers avant de
lancer install.sh. Release sans signature, signature fausse, archive d'une autre version ou plus ancienne : refusée.

Ligne de commande :
  audiopitx_update.py --manifest DOSSIER [FICHIER]  manifeste des sources de DOSSIER (JSON)
  audiopitx_update.py --check-manifest       release.json du dépôt à jour ? (à lancer avant de publier)
  audiopitx_update.py --check                vérification immédiate (root)
  audiopitx_update.py --install | --rollback travail du service audiopitx-update (root)
  audiopitx_update.py --health               état du Pi, pour le contrôle après l'installation (JSON)
Bibliothèque standard uniquement.
"""
import glob, http.client, json, os, re, shutil, subprocess, sys, tarfile, threading, time, urllib.error, urllib.request

REPO = "AlexandreLuce/AudioPiTx"
API = os.environ.get("AUDIOPITX_UPDATE_API", "https://api.github.com")
RAW = os.environ.get("AUDIOPITX_UPDATE_RAW", "https://raw.githubusercontent.com")
HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL = os.path.join(HERE, "release.json")            # manifeste de l'installation (install.sh)
CONF = "/etc/default/audiopitx-update"
LIB = os.environ.get("AUDIOPITX_UPDATE_LIB", "/var/lib/audiopitx")
STATE = os.path.join(LIB, "update.json")              # dernière vérification (gardée au redémarrage, 1 écriture / jour)
WORK = os.path.join(LIB, "update")                    # téléchargement et journal de l'installation
SRC = os.path.join(LIB, "src")                        # sources installées (current) et précédentes (previous)
JOB = os.environ.get("AUDIOPITX_UPDATE_JOB", "/run/audiopitx/update-job.json")   # avancement de l'installation
LOCK = os.path.join(os.environ.get("AUDIOPITX_RUN") or os.path.dirname(JOB), "busy.lock")   # voir claim
SIGNERS = os.environ.get("AUDIOPITX_UPDATE_SIGNERS", os.path.join(HERE, "release-signers"))   # clé publique
SIG_NS = SIG_ID = "audiopitx-release"                 # espace de noms et identité de la signature
DOWNLOAD = os.environ.get("AUDIOPITX_UPDATE_DOWNLOAD", f"https://github.com/{REPO}/releases/download/")
UNIT = "audiopitx-update"
UNITS = tuple("audiopitx-" + n for n in ("engine", "web", "vban", "sendspin", "dlna", "snapcast", "airplay", "wifi"))
CHECK_S = 150                                         # s : délai laissé aux services pour marcher après l'installation
CHECK_EVERY, CHECK_GOOD = 5.0, 4                      # sain : quatre relevés de suite à 5 s, sans redémarrage entre eux
PERIOD_S = 24 * 3600
UA = {"User-Agent": "AudioPiTx", "Accept": "application/vnd.github+json"}
MAX_TAR = 200 << 20

LABELS = {"page": "page web", "engine": "moteur audio", "vban": "flux VBAN", "sendspin": "passerelle Sendspin",
          "dlna": "flux DLNA", "snapcast": "flux Snapcast", "airplay": "flux AirPlay",
          "sdk": "SDK des plugins"}


# ---------------------------------------------------------------- manifeste

def _grep(path, rx):
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(rx, f.read(), re.M)
        return m.group(1) if m else None
    except OSError:
        return None


def manifest(root):
    """Versions des composants des sources de root : {"release", "repo", "components", "names"}."""
    j = lambda *p: os.path.join(root, *p)
    comps = {
        "page": _grep(j("web", "audiopitx_web.py"), r'^VERSION = "([^"]+)"'),
        "engine": _grep(j("engine", "audiopitx_engine.c"), r'^#define VERSION\s+"([^"]+)"'),
        "vban": _grep(j("vban", "audiopitx_vban.c"), r'^#define VERSION\s+"([^"]+)"'),
        "sendspin": _grep(j("sendspin", "audiopitx_sendspin.py"), r'^VERSION = "([^"]+)"'),
        "dlna": _grep(j("dlna", "audiopitx_dlna.py"), r'^VERSION = "([^"]+)"'),
        "snapcast": _grep(j("snapcast", "audiopitx_snapcast.py"), r'^VERSION = "([^"]+)"'),
        "airplay": _grep(j("airplay", "audiopitx_airplay.py"), r'^VERSION = "([^"]+)"'),
        "sdk": _grep(j("plugins", "sdk", "audiopitx_plugin.py"), r'^__version__ = "([^"]+)"'),
    }
    names = {k: LABELS[k] for k in comps}
    for pj in sorted(glob.glob(j("plugins", "*", "plugin.json"))):
        try:
            with open(pj, encoding="utf-8") as f:
                d = json.load(f)
            key = "plugin:" + d["id"]
            comps[key], names[key] = str(d["version"]), "plugin " + str(d.get("name") or d["id"])
        except (OSError, ValueError, KeyError):
            pass
    comps = {k: v for k, v in comps.items() if v}
    return {"format": 1, "release": _grep(j("web", "audiopitx_web.py"), r'^RELEASE = "([^"]+)"'), "repo": REPO,
            "components": comps, "names": {k: names[k] for k in comps}}


def vkey(v):
    """Version comparable : « 2.4.1 » -> (2, 4, 1, 0, …) ; les parties non numériques sont ignorées."""
    n = [int(x) for x in re.findall(r"\d+", str(v or ""))][:6]
    return tuple(n + [0] * (6 - len(n)))


def compare(local, remote):
    """Changements de local vers remote : [{"id", "name", "local", "remote", "kind": up|down|new}]."""
    lc, rc = (local or {}).get("components") or {}, (remote or {}).get("components") or {}
    names = {**((local or {}).get("names") or {}), **((remote or {}).get("names") or {})}
    out = []
    for k, rv in rc.items():
        lv = lc.get(k)
        kind = "new" if lv is None else "up" if vkey(rv) > vkey(lv) else "down" if vkey(rv) < vkey(lv) else None
        if kind:
            out.append({"id": k, "name": names.get(k, k), "local": lv, "remote": rv, "kind": kind})
    order = {"page": 0, "engine": 1}
    out.sort(key=lambda c: (c["id"].startswith("plugin:"), order.get(c["id"], 2), c["name"]))
    return out


def lowered(local, remote):
    """Composants d'AudioPiTx (page, moteur, flux, SDK) que remote ferait redescendre. La numérotation des releases est
    repartie de 0.9.0 le 2026-12-25 : d'anciennes releases, bien signées, portent un numéro plus haut (0.9.5 à 0.9.8)
    que des versions plus récentes. Le numéro et la signature ne suffisent donc pas : sans ce contrôle, une ancienne
    archive resservie ramènerait des failles déjà corrigées. Les versions des composants, elles, ne font que monter."""
    return [c for c in compare(local, remote) if c["kind"] == "down" and c["id"] in LABELS]


def local_manifest():
    try:
        with open(LOCAL, encoding="utf-8") as f:
            loc = json.load(f)
        if not isinstance(loc, dict):
            raise ValueError("manifeste abîmé")
        return loc
    except (OSError, ValueError):                      # installation d'avant le manifeste : la page seule
        web = os.path.join(HERE, "audiopitx_web.py")
        return {"format": 1, "release": _grep(web, r'^RELEASE = "([^"]+)"'), "repo": REPO,
                "components": {"page": _grep(web, r'^VERSION = "([^"]+)"')}, "names": {"page": LABELS["page"]}}


# ---------------------------------------------------------------- réglage et état

def enabled():
    try:
        with open(CONF, encoding="utf-8", errors="replace") as f:
            m = re.search(r'^UPDATE_CHECK="?([01])"?', f.read(), re.M)
        return m is None or m.group(1) == "1"
    except OSError:
        return True                                    # réglage par défaut : vérification activée


def set_enabled(on):
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    _write(CONF, "# Mises à jour d'AudioPiTx (modifié par la page web) : vérification quotidienne sur GitHub\n"
                 f'UPDATE_CHECK="{1 if on else 0}"\n')


_WRITE_LOCK = threading.Lock()                        # deux demandes à la fois : même fichier temporaire


def _write(path, text):
    """Fichier remplacé d'un coup, lisible par root seul (le journal d'install.sh peut contenir des réglages)."""
    tmp = path + ".tmp"
    with _WRITE_LOCK:
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)


def read_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(st, dict):
        return {}
    # Fichier abîmé (coupure de courant) : un champ d'un autre type est écarté, la prochaine vérification le réécrit
    for k, kind in (("remote", dict), ("latest", dict), ("checked", (int, float)), ("error", str)):
        if k in st and not isinstance(st[k], kind):
            st[k] = None
    return st


def job():
    try:
        with open(JOB, encoding="utf-8") as f:
            j = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(j, dict):
        return None
    started = j.get("started") if isinstance(j.get("started"), (int, float)) else 0
    # les premières secondes, le service n'est pas encore lancé : pas une interruption
    if j.get("state") == "running" and not 0 <= time.time() - started < 15 \
            and _unit_state() not in ("active", "activating"):
        j["state"], j["error"] = "error", j.get("error") or "installation interrompue"
    return j


def _unit_state():
    try:
        return subprocess.run(["systemctl", "is-active", UNIT], capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


# ---------------------------------------------------------------- une seule opération sur le système à la fois

BUSY = {"update": "mise à jour d'AudioPiTx", "plugin": "installation d'un plugin", "power": "arrêt du Pi"}
APT_UNIT = "audiopitx-apt"                            # apt-get d'un plugin (audiopitx_plugins.py) : survit à la page


def _apt_running():
    try:
        return subprocess.run(["systemctl", "is-active", APT_UNIT], capture_output=True, text=True,
                              timeout=10).stdout.strip() in ("active", "activating", "deactivating")
    except (OSError, subprocess.TimeoutExpired):
        return False


def claim(what, wait=0.0):
    """Réserve le système pour une mise à jour (« update »), l'installation d'un plugin (« plugin ») ou l'arrêt du Pi
    (« power »). Renvoie un objet à fermer (close, ou with) quand c'est fini ; RuntimeError, avec un message pour la page,
    si une autre opération est en cours (attendue wait secondes au plus). Le verrou vaut entre la page et le service de mise
    à jour, et le noyau le rend si le programme meurt."""
    import fcntl                                      # ici : --manifest sert aussi hors de Linux
    try:
        os.makedirs(os.path.dirname(LOCK), exist_ok=True)
        # root seul : un plugin qui pourrait l'ouvrir pourrait aussi le garder
        f = os.fdopen(os.open(LOCK, os.O_RDWR | os.O_CREAT, 0o600), "r+", encoding="utf-8", errors="replace")
    except OSError as e:
        raise RuntimeError(f"verrou du système inaccessible : {e}") from None
    end = time.monotonic() + wait
    try:
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    f.seek(0)
                    by = f.read(20).strip()
                    raise RuntimeError(f"{BUSY.get(by, 'autre opération')} en cours : réessayer quand ce sera fini") from None
                time.sleep(0.2)
        if _apt_running():                            # page relancée pendant l'installation d'un plugin : apt continue
            raise RuntimeError("installation de paquets système en cours : réessayer quand ce sera fini")
        f.seek(0)
        f.truncate()
        f.write(what)
        f.flush()
    except BaseException:
        f.close()
        raise
    return f


def summary():
    """Ce que la page affiche : installation, dernière vérification, travail en cours, retour possible."""
    st, loc = read_state(), local_manifest()
    rem = st.get("remote")
    try:
        changes = compare(loc, rem) if rem else []
        old = lowered(loc, rem) if rem else []
    except (AttributeError, KeyError, TypeError, ValueError):       # contenu abîmé : comme sans vérification
        changes = old = []
    newer = [c for c in changes if c["kind"] in ("up", "new")]
    latest = st.get("latest") or {}
    release_up = bool(latest) and vkey(latest.get("release")) > vkey(loc.get("release"))
    # Release plus ancienne que l'installation (numéro ou composants) : do_install la refuse, elle n'est pas proposée
    older = bool(old) or bool(latest) and vkey(latest.get("release")) < vkey(loc.get("release"))
    prev = os.path.join(SRC, "previous")
    return {"enabled": enabled(), "installed": loc, "checked": st.get("checked"), "error": st.get("error"),
            "latest": st.get("latest"), "changes": changes, "available": (bool(newer) or release_up) and not older,
            "signed": bool(latest.get("archive") and latest.get("signature")),
            "job": job(), "previous": manifest(prev) if os.path.isdir(prev) else None,
            "next_check": (st.get("checked") or 0) + PERIOD_S if enabled() else None}


# ---------------------------------------------------------------- vérification

def _get(url, timeout=20, limit=1 << 20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit)


def check():
    """Interroge GitHub, enregistre et renvoie l'état. Ne lève pas d'exception."""
    st = {"checked": time.time()}
    try:
        rels = json.loads(_get(f"{API}/repos/{REPO}/releases?per_page=10"))
        rel = next((r for r in rels if not r.get("draft")), None)
        if not rel:
            raise RuntimeError("aucune version publiée")
        tag = rel["tag_name"]
        if not re.match(r"^[\w.+-]{1,40}$", tag):
            raise RuntimeError("nom de version inattendu")
        try:
            remote = json.loads(_get(f"{RAW}/{REPO}/{tag}/release.json"))
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            remote = None                              # version publiée avant le manifeste
        release = (remote or {}).get("release") or tag.lstrip("v")
        assets = {a.get("name"): a.get("browser_download_url") or "" for a in rel.get("assets") or []}
        arch = f"AudioPiTx-{release}.tar.gz"
        ok = lambda u: u if u.startswith(DOWNLOAD) else None   # archive et signature : seulement sur la release
        st["latest"] = {"tag": tag, "name": rel.get("name") or tag, "url": rel.get("html_url"),
                        "published": rel.get("published_at"), "prerelease": bool(rel.get("prerelease")),
                        "body": (rel.get("body") or "")[:6000], "release": release,
                        "archive": ok(assets.get(arch, "")), "signature": ok(assets.get(arch + ".sig", ""))}
        st["remote"] = remote
    except (OSError, ValueError, KeyError, RuntimeError, http.client.HTTPException, AttributeError, TypeError) as e:
        old = read_state()                             # on garde la dernière réponse connue
        st.update({k: old[k] for k in ("latest", "remote") if k in old})
        st["error"] = _err(e)
    os.makedirs(LIB, exist_ok=True)
    _write(STATE, json.dumps(st, ensure_ascii=False))
    return st


def _err(e):
    if isinstance(e, urllib.error.HTTPError):
        return f"GitHub a répondu {e.code}" + (" (trop de demandes : réessayer dans une heure)" if e.code in (403, 429)
                                               else "")
    if isinstance(e, urllib.error.URLError):
        return f"GitHub injoignable ({e.reason})"
    return str(e) or e.__class__.__name__


def due():
    return enabled() and time.time() - (read_state().get("checked") or 0) >= PERIOD_S


# ---------------------------------------------------------------- installation (service audiopitx-update)

def start(action):
    """Lance l'installation (« install ») ou le retour en arrière (« rollback ») dans un service à part."""
    if _unit_state() in ("active", "activating"):
        raise RuntimeError("une installation est déjà en cours")
    if action == "install":
        latest = read_state().get("latest") or {}
        if not latest.get("tag"):
            raise RuntimeError("aucune version à installer : vérifier d'abord")
        if not (latest.get("archive") and latest.get("signature")):
            raise RuntimeError("version publiée sans archive signée : installation refusée (mise à jour à la main "
                               "possible, voir le wiki)")
    elif not os.path.isfile(os.path.join(SRC, "previous", "install.sh")):
        raise RuntimeError("pas de version précédente gardée sur ce Pi")
    with claim("update"):                             # repris par le service (_alone), une fois lancé
        os.makedirs(os.path.dirname(JOB), exist_ok=True)
        _write(JOB, json.dumps({"state": "running", "action": action, "step": "démarrage", "started": time.time()}))
        subprocess.run(["systemctl", "reset-failed", UNIT], capture_output=True, timeout=10)
        env = [f"--setenv={k}={os.environ[k]}" for k in ("AUDIOPITX_UPDATE_API", "AUDIOPITX_UPDATE_RAW", "AUDIOPITX_WEB_PORT")
               if k in os.environ]
        r = subprocess.run(["systemd-run", "--unit=" + UNIT, "--collect", "--quiet", "--description",
                            "AudioPiTx : mise à jour", *env, "/usr/bin/python3", os.path.abspath(__file__), "--" + action],
                           capture_output=True, text=True, timeout=20)
        if r.returncode:
            _write(JOB, json.dumps({"state": "error", "action": action, "error": r.stderr.strip()[:300]}))
            raise RuntimeError("lancement impossible : " + (r.stderr.strip() or "systemd-run"))


class Job:
    def __init__(self, action):
        self.j = {"state": "running", "action": action, "step": "", "started": time.time()}
        os.makedirs(WORK, mode=0o700, exist_ok=True)
        os.chmod(WORK, 0o700)                         # téléchargement et journal : root seul
        self.path = os.path.join(WORK, "install.log")
        self.log = os.fdopen(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8")
        os.chmod(self.path, 0o600)

    def step(self, msg):
        self.j["step"] = msg
        self.say(msg)
        self._save()

    def say(self, line):
        self.log.write(line.rstrip("\n") + "\n")
        self.log.flush()

    def _save(self):
        try:
            with open(self.path, encoding="utf-8", errors="replace") as f:
                self.j["log"] = f.read()[-4000:]
        except OSError:
            pass
        _write(JOB, json.dumps(self.j, ensure_ascii=False))

    def end(self, error=None, **extra):
        self.j.update(state="error" if error else "ok", error=error, finished=time.time(), **extra)
        if error:
            self.say("ERREUR : " + error)
        self._save()


def _safe_extract(tar_path, dest):
    with tarfile.open(tar_path) as t:
        try:
            t.extractall(dest, filter="data")         # pas de chemin absolu, de remontée ni de lien sortant
        except TypeError:                             # Python sans filtre (< 3.12) : vérification à la main
            for m in t.getmembers():
                p = os.path.realpath(os.path.join(dest, m.name))
                if not p.startswith(os.path.realpath(dest) + os.sep) or m.isdev() or m.issym() or m.islnk():
                    raise RuntimeError("archive refusée : " + m.name)
            t.extractall(dest)


def verify_signature(path, sig, signers=None):
    """True si sig est une signature valide de path par la clé de release-signers (ssh-keygen -Y verify)."""
    try:
        with open(path, "rb") as f:
            r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", signers or SIGNERS, "-I", SIG_ID, "-n", SIG_NS,
                                "-s", sig], stdin=f, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and r.stdout.startswith("Good ")


def _download(url, dest, limit, timeout=60):
    req = urllib.request.Request(url, headers=UA)
    size = 0
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, "wb") as f:
        while True:
            b = r.read(1 << 16)
            if not b:
                break
            size += len(b)
            if size > limit:
                raise RuntimeError("fichier trop grand")
            f.write(b)
    return size


SYSTEMD = "/etc/systemd/system"


def _run_install(jb, root, step="installation (install.sh) : compilation du moteur, services, page web…"):
    jb.step(step)
    for u in UNITS:                                   # retour à une version qui ne connaît pas ce flux : rien ne l'arrêterait
        if not os.path.exists(os.path.join(root, u + ".service")) and os.path.exists(os.path.join(SYSTEMD, u + ".service")):
            jb.say(f"{u} : absent de cette version, arrêté")
            try:
                subprocess.run(["systemctl", "disable", "--now", u], capture_output=True, timeout=60)
            except (OSError, subprocess.TimeoutExpired) as e:
                jb.say(f"{u} : {e}")
    p = subprocess.Popen(["/bin/bash", "install.sh"], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, errors="replace", env={**os.environ, "DEBIAN_FRONTEND": "noninteractive"})
    n = 0
    jb.j["reboot"] = False
    for line in p.stdout:
        jb.say(line)
        if "redémarrez (sudo reboot)" in line:        # overlay ou config.txt changé : lu au prochain démarrage
            jb.j["reboot"] = True
        n += 1
        if n % 10 == 0:
            jb._save()
    return p.wait()


# ---------------------------------------------------------------- contrôle après l'installation

def _page_ok():
    """La page web répond-elle à une vraie demande ? Protégée par un mot de passe, elle répond 401 (ou 429)."""
    try:
        c = http.client.HTTPConnection("127.0.0.1", int(os.environ.get("AUDIOPITX_WEB_PORT") or 80), timeout=10)
        try:
            c.request("GET", "/api/status?log=0")
            r = c.getresponse()
            body = r.read(1 << 20)
        finally:
            c.close()
        return r.status in (401, 429) or r.status == 200 and "version" in json.loads(body)
    except (OSError, ValueError, TypeError, http.client.HTTPException):
        return False


def _audio_ok():
    """Le son avance-t-il dans le flux commun du moteur ? None : lecteur du flux absent (sources, hors du Pi)."""
    try:
        import audiopitx_bus as bus
    except ImportError:
        return None
    rd = bus.Reader()
    try:
        return rd.read(secs=0.02, timeout=2) is not None
    except (OSError, ValueError):
        return False
    finally:
        rd.close()


def health():
    """État du Pi : page, son, services. Lu avant l'installation, puis comparé après (_problems)."""
    units = {}
    try:
        out = subprocess.run(["systemctl", "show", "-p", "Id,LoadState,ActiveState,UnitFileState,MainPID,NRestarts",
                              *(u + ".service" for u in UNITS)], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    for block in out.split("\n\n"):
        kv = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        name = kv.get("Id", "").removesuffix(".service")
        if name in UNITS:
            units[name] = {"load": kv.get("LoadState"), "state": kv.get("ActiveState"), "enabled": kv.get("UnitFileState"),
                           "run": f"{kv.get('MainPID')}/{kv.get('NRestarts')}"}
    return {"page": _page_ok(), "audio": _audio_ok(), "units": units}


def _health_new():
    """État relevé par la version qui vient d'être installée (son flux commun peut avoir changé de format) ; version
    ancienne, sans --health : relevé d'ici, sans juger le son."""
    try:
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--health"], capture_output=True, text=True, timeout=60)
        h = json.loads(r.stdout)
        if isinstance(h, dict) and isinstance(h.get("units"), dict):
            return h
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return dict(health(), audio=None)


def _problems(before, now, reboot=False):
    """Ce qui marchait avant l'installation et ne marche plus. Un service déjà arrêté, une carte ADC débranchée avant
    ne sont pas la faute de la version. reboot : le moteur attend peut-être le redémarrage, il n'est pas jugé."""
    out = []
    if before["page"] and not now.get("page"):
        out.append("la page web ne répond pas")
    if before["audio"] and now.get("audio") is False and not reboot:
        out.append("le moteur audio ne livre plus de son")
    for u, b in before["units"].items():
        n = now["units"].get(u) or {}
        if not n and now["units"]:                    # version plus ancienne, qui ne connaît pas ce service
            continue
        if b["state"] != "active" or (reboot and u == UNITS[0]) or n.get("load") == "not-found" \
                or n.get("enabled") == "disabled":    # service retiré par la nouvelle version, ou arrêté dans la page
            continue
        if n.get("state") != "active":
            out.append(f"service {u} arrêté")
    return out


def _check_after(jb, before):
    """Contrôle du Pi après une installation : « » s'il marche comme avant, sinon ce qui ne va pas."""
    reboot, good, runs, end = jb.j.get("reboot"), 0, None, time.monotonic() + CHECK_S
    jb.step("contrôle : la page répond, le son avance, les services tournent…")
    while True:
        now = _health_new()
        bad = _problems(before, now, reboot)
        cur = {u: n.get("run") for u, n in now["units"].items() if n.get("state") == "active" and not (reboot and u == UNITS[0])}
        moved = not bad and runs is not None and cur != runs   # un service a redémarré depuis le relevé sain d'avant
        good = 0 if bad else 1 if moved else good + 1
        runs = None if bad else cur
        if good >= CHECK_GOOD:
            jb.say("contrôle : tout marche comme avant l'installation")
            return ""
        if time.monotonic() > end and (bad or moved):  # relevés sains en cours : ils vont à leur terme
            return " ; ".join(bad) or "un service redémarre sans cesse"
        time.sleep(CHECK_EVERY)


def _source(name):
    """Repère d'un dossier de sources gardé (« current », « previous ») : il le suit quand install.sh le renomme."""
    try:
        return os.stat(os.path.join(SRC, name, "install.sh")).st_ino
    except OSError:
        return None


def _apply(jb, root, got):
    """install.sh de root, puis contrôle du Pi. Échec de l'un ou de l'autre : version en marche jusque-là réinstallée
    (dans « current » si install.sh a échoué en route, dans « previous » s'il est allé au bout)."""
    before, was = health(), _source("current")
    rc = _run_install(jb, root)
    why = f"install.sh a échoué (code {rc})" if rc else _check_after(jb, before)
    if not why:
        return jb.end(None, installed=got)
    if not rc:
        why = "la version installée ne marche pas sur ce Pi : " + why
        try:                                          # ce que disaient les services, avant de les remplacer
            jb.say(subprocess.run(["journalctl", *(a for u in UNITS for a in ("-u", u)), "--since", "-3min", "-n", "25",
                                   "--no-pager", "-o", "short-iso"], capture_output=True, text=True, timeout=30).stdout)
        except (OSError, subprocess.TimeoutExpired):
            pass
    keep = next((d for d in ("current", "previous") if was and _source(d) == was), None)
    if not keep:
        return jb.end(why + " ; pas de version d'avant gardée sur ce Pi : voir le journal")
    with open(jb.path, encoding="utf-8", errors="replace") as f:
        tail = f.read()[-2500:]
    jb.say("ERREUR : " + why)
    back = _run_install(jb, os.path.join(SRC, keep), "retour à la version en marche avant l'essai (install.sh)…")
    still = "" if back else _check_after(jb, before)
    if keep == "previous" and not back and not still:  # version fautive : plus proposée comme « version précédente »
        shutil.rmtree(os.path.join(SRC, "previous"), ignore_errors=True)
    jb.say(f"---- fin du journal de l'installation ratée ----\n{tail}")
    if back:
        return jb.end(f"{why}, et la remise en place de la version d'avant aussi (code {back}) : voir le journal, puis "
                      "relancer sudo ./install.sh sur le Pi")
    jb.end(f"{why}. Version d'avant remise en place" + (f", mais le Pi ne marche toujours pas comme avant : {still}" if still
                                                       else " et vérifiée : le Pi marche comme avant. Voir le journal"))


def do_install():
    jb = Job("install")
    latest = read_state().get("latest") or {}
    try:
        url, sig_url = latest.get("archive") or "", latest.get("signature") or ""
        if not (url.startswith(DOWNLOAD) and sig_url.startswith(DOWNLOAD)):
            raise RuntimeError("version publiée sans archive signée : installation refusée")
        shutil.rmtree(os.path.join(WORK, "new"), ignore_errors=True)
        tgz, sig = os.path.join(WORK, "release.tar.gz"), os.path.join(WORK, "release.tar.gz.sig")
        jb.step(f"téléchargement de {latest.get('name') or latest.get('tag')}")
        size = _download(url, tgz, MAX_TAR)
        _download(sig_url, sig, 16 << 10, timeout=20)
        jb.say(f"{size / 1e6:.1f} Mo reçus")
        jb.step("vérification de la signature")
        if not verify_signature(tgz, sig):
            raise RuntimeError("signature de l'archive invalide : mise à jour refusée (archive modifiée, ou pas "
                               "signée par la clé d'AudioPiTx)")
        os.unlink(sig)
        jb.say("signature valide (clé de release-signers)")
        jb.step("décompression")
        new = os.path.join(WORK, "new")
        os.makedirs(new)
        _safe_extract(tgz, new)
        os.unlink(tgz)
        tops = [d for d in glob.glob(os.path.join(new, "*", "install.sh"))] or glob.glob(os.path.join(new, "install.sh"))
        if len(tops) != 1:
            raise RuntimeError("archive inattendue : install.sh introuvable")
        root = os.path.dirname(tops[0])
        got = manifest(root)
        if got.get("release") != latest.get("release"):
            raise RuntimeError(f"archive de la version {got.get('release')} au lieu de {latest.get('release')} : refusée")
        if vkey(got.get("release")) < vkey(local_manifest().get("release")):
            raise RuntimeError(f"version {got.get('release')} plus ancienne que celle installée : refusée "
                               "(« Réinstaller la version précédente » sert à revenir en arrière)")
        old = lowered(local_manifest(), got)
        if old:
            diff = ", ".join(f"{c['name']} {c['remote']} < {c['local']}" for c in old)
            raise RuntimeError(f"archive plus ancienne que l'installation, malgré son numéro ({diff}) : refusée")
        jb.say("version reçue : " + ", ".join(f"{k} {v}" for k, v in got["components"].items()
                                              if not k.startswith("plugin:")))
        _apply(jb, root, got)
    except Exception as e:                              # tout est rapporté à la page
        jb.end(_err(e))
    finally:
        shutil.rmtree(os.path.join(WORK, "new"), ignore_errors=True)   # install.sh en a gardé une copie (src/current)


def do_rollback():
    jb = Job("rollback")
    try:
        prev = os.path.join(SRC, "previous")
        got = manifest(prev)
        jb.step("réinstallation de la version précédente : " + ", ".join(
            f"{LABELS.get(k, k)} {v}" for k, v in got["components"].items() if not k.startswith("plugin:")))
        _apply(jb, prev, got)
    except Exception as e:
        jb.end(_err(e))


def _alone(action, work):
    """Travail du service audiopitx-update, système réservé jusqu'au bout (contrôle et retour en arrière compris) ; la page,
    qui l'a lancé, tient encore le verrou un instant."""
    try:
        held = claim("update", wait=15)
    except RuntimeError as e:
        return Job(action).end(str(e))
    with held:
        work()


def main():
    a = sys.argv[1:]
    if a[:1] == ["--manifest"] and len(a) in (2, 3):
        text = json.dumps(manifest(a[1]), ensure_ascii=False, indent=1) + "\n"
        if len(a) == 3:
            with open(a[2], "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        else:
            sys.stdout.buffer.write(text.encode())
    elif a == ["--check-manifest"]:
        root = os.path.dirname(HERE)
        want = manifest(root)
        try:
            with open(os.path.join(root, "release.json"), encoding="utf-8") as f:
                have = json.load(f)
        except (OSError, ValueError):
            have = None
        if have != want:
            sys.exit("release.json n'est pas à jour : python3 web/audiopitx_update.py --manifest . release.json")
        print("release.json à jour")
    elif a == ["--check"]:
        print(json.dumps(check(), ensure_ascii=False, indent=1))
    elif a == ["--install"]:
        _alone("install", do_install)
    elif a == ["--rollback"]:
        _alone("rollback", do_rollback)
    elif a == ["--health"]:
        print(json.dumps(health()))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
