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

Ligne de commande :
  audiopitx_update.py --manifest DOSSIER [FICHIER]  manifeste des sources de DOSSIER (JSON)
  audiopitx_update.py --check-manifest       release.json du dépôt à jour ? (à lancer avant de publier)
  audiopitx_update.py --check                vérification immédiate (root)
  audiopitx_update.py --install | --rollback travail du service audiopitx-update (root)
Bibliothèque standard uniquement.
"""
import glob, json, os, re, shutil, subprocess, sys, tarfile, time, urllib.error, urllib.request

REPO = "AlexandreLuce/AudioPiTx"
API = os.environ.get("AUDIOPITX_UPDATE_API", "https://api.github.com")
RAW = os.environ.get("AUDIOPITX_UPDATE_RAW", "https://raw.githubusercontent.com")
HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL = os.path.join(HERE, "release.json")            # manifeste de l'installation (install.sh)
CONF = "/etc/default/audiopitx-update"
LIB = "/var/lib/audiopitx"
STATE = os.path.join(LIB, "update.json")              # dernière vérification (gardée au redémarrage, 1 écriture / jour)
WORK = os.path.join(LIB, "update")                    # téléchargement et journal de l'installation
SRC = os.path.join(LIB, "src")                        # sources installées (current) et précédentes (previous)
JOB = "/run/audiopitx/update-job.json"                # avancement de l'installation en cours
UNIT = "audiopitx-update"
PERIOD_S = 24 * 3600
UA = {"User-Agent": "AudioPiTx", "Accept": "application/vnd.github+json"}
MAX_TAR = 200 << 20

LABELS = {"page": "page web", "engine": "moteur audio", "vban": "flux VBAN", "sendspin": "passerelle Sendspin",
          "dlna": "flux DLNA", "snapcast": "flux Snapcast", "sdk": "SDK des plugins"}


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


def local_manifest():
    try:
        with open(LOCAL, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):                      # installation d'avant le manifeste : la page seule
        web = os.path.join(HERE, "audiopitx_web.py")
        return {"format": 1, "release": _grep(web, r'^RELEASE = "([^"]+)"'), "repo": REPO,
                "components": {"page": _grep(web, r'^VERSION = "([^"]+)"')}, "names": {"page": LABELS["page"]}}


# ---------------------------------------------------------------- réglage et état

def enabled():
    try:
        with open(CONF) as f:
            m = re.search(r'^UPDATE_CHECK="?([01])"?', f.read(), re.M)
        return m is None or m.group(1) == "1"
    except OSError:
        return True                                    # réglage par défaut : vérification activée


def set_enabled(on):
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    _write(CONF, "# Mises à jour d'AudioPiTx (modifié par la page web) : vérification quotidienne sur GitHub\n"
                 f'UPDATE_CHECK="{1 if on else 0}"\n')


def _write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def read_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def job():
    try:
        with open(JOB, encoding="utf-8") as f:
            j = json.load(f)
    except (OSError, ValueError):
        return None
    if j.get("state") == "running" and _unit_state() not in ("active", "activating"):
        j["state"], j["error"] = "error", j.get("error") or "installation interrompue"
    return j


def _unit_state():
    try:
        return subprocess.run(["systemctl", "is-active", UNIT], capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def summary():
    """Ce que la page affiche : installation, dernière vérification, travail en cours, retour possible."""
    st, loc = read_state(), local_manifest()
    rem = st.get("remote")
    changes = compare(loc, rem) if rem else []
    newer = [c for c in changes if c["kind"] in ("up", "new")]
    release_up = bool(st.get("latest")) and vkey(st["latest"].get("release")) > vkey(loc.get("release"))
    prev = os.path.join(SRC, "previous")
    return {"enabled": enabled(), "installed": loc, "checked": st.get("checked"), "error": st.get("error"),
            "latest": st.get("latest"), "changes": changes, "available": bool(newer) or release_up,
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
        st["latest"] = {"tag": tag, "name": rel.get("name") or tag, "url": rel.get("html_url"),
                        "published": rel.get("published_at"), "prerelease": bool(rel.get("prerelease")),
                        "body": (rel.get("body") or "")[:6000], "tarball": rel.get("tarball_url"),
                        "release": (remote or {}).get("release") or tag.lstrip("v")}
        st["remote"] = remote
    except (OSError, ValueError, KeyError, RuntimeError, urllib.error.URLError) as e:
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
        if not latest.get("tarball"):
            raise RuntimeError("aucune version à installer : vérifier d'abord")
    elif not os.path.isfile(os.path.join(SRC, "previous", "install.sh")):
        raise RuntimeError("pas de version précédente gardée sur ce Pi")
    os.makedirs(os.path.dirname(JOB), exist_ok=True)
    _write(JOB, json.dumps({"state": "running", "action": action, "step": "démarrage", "started": time.time()}))
    subprocess.run(["systemctl", "reset-failed", UNIT], capture_output=True, timeout=10)
    env = [f"--setenv={k}={os.environ[k]}" for k in ("AUDIOPITX_UPDATE_API", "AUDIOPITX_UPDATE_RAW") if k in os.environ]
    r = subprocess.run(["systemd-run", "--unit=" + UNIT, "--collect", "--quiet", "--description",
                        "AudioPiTx : mise à jour", *env, "/usr/bin/python3", os.path.abspath(__file__), "--" + action],
                       capture_output=True, text=True, timeout=20)
    if r.returncode:
        _write(JOB, json.dumps({"state": "error", "action": action, "error": r.stderr.strip()[:300]}))
        raise RuntimeError("lancement impossible : " + (r.stderr.strip() or "systemd-run"))


class Job:
    def __init__(self, action):
        self.j = {"state": "running", "action": action, "step": "", "started": time.time()}
        os.makedirs(WORK, exist_ok=True)
        self.log = open(os.path.join(WORK, "install.log"), "w", encoding="utf-8")

    def step(self, msg):
        self.j["step"] = msg
        self.say(msg)
        self._save()

    def say(self, line):
        self.log.write(line.rstrip("\n") + "\n")
        self.log.flush()

    def _save(self):
        try:
            with open(self.log.name, encoding="utf-8", errors="replace") as f:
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


def _run_install(jb, root):
    jb.step("installation (install.sh) : compilation du moteur, services, page web…")
    p = subprocess.Popen(["/bin/bash", "install.sh"], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, errors="replace", env={**os.environ, "DEBIAN_FRONTEND": "noninteractive"})
    n = 0
    for line in p.stdout:
        jb.say(line)
        n += 1
        if n % 10 == 0:
            jb._save()
    return p.wait()


def do_install():
    jb = Job("install")
    latest = read_state().get("latest") or {}
    try:
        url = latest.get("tarball") or ""
        if not url.startswith(("https://", API)):
            raise RuntimeError("adresse de téléchargement refusée")
        shutil.rmtree(os.path.join(WORK, "new"), ignore_errors=True)
        tgz = os.path.join(WORK, "release.tar.gz")
        jb.step(f"téléchargement de {latest.get('name') or latest.get('tag')}")
        req = urllib.request.Request(url, headers=UA)
        size = 0
        with urllib.request.urlopen(req, timeout=60) as r, open(tgz, "wb") as f:
            while True:
                b = r.read(1 << 16)
                if not b:
                    break
                size += len(b)
                if size > MAX_TAR:
                    raise RuntimeError("archive trop grande")
                f.write(b)
        jb.say(f"{size / 1e6:.1f} Mo reçus")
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
        jb.say("version reçue : " + ", ".join(f"{k} {v}" for k, v in got["components"].items()
                                              if not k.startswith("plugin:")))
        rc = _run_install(jb, root)
        shutil.rmtree(new, ignore_errors=True)          # install.sh en a gardé une copie (src/current)
        if rc:
            return jb.end(f"install.sh a échoué (code {rc}) : voir le journal ; « Réinstaller la version "
                          f"précédente » revient à la version d'avant")
        jb.end(None, installed=got)
    except Exception as e:                              # tout est rapporté à la page
        jb.end(_err(e))


def do_rollback():
    jb = Job("rollback")
    try:
        prev = os.path.join(SRC, "previous")
        got = manifest(prev)
        jb.step("réinstallation de la version précédente : " + ", ".join(
            f"{LABELS.get(k, k)} {v}" for k, v in got["components"].items() if not k.startswith("plugin:")))
        rc = _run_install(jb, prev)
        if rc:
            return jb.end(f"install.sh a échoué (code {rc}) : voir le journal")
        jb.end(None, installed=got)
    except Exception as e:
        jb.end(_err(e))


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
        do_install()
    elif a == ["--rollback"]:
        do_rollback()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
