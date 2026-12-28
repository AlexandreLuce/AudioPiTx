#!/usr/bin/env python3
"""Sécurité : attaques rejouées contre la page web, ses plugins et le flux DLNA, sans matériel (Linux).
Chaque essai reproduit une faille trouvée à l'audit.  python3 tools/test_securite.py
Lancé en root, il installe aussi pour de bon un paquet Python local sous nobody."""
import atexit, http.server, importlib.util, io, json, os, re, shutil, stat, sys, tempfile, threading, time, urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = tempfile.mkdtemp(prefix="audiopitx-securite-")
os.chmod(T, 0o755)
atexit.register(shutil.rmtree, T, True)
for d in ("plugins", "units", "conf", "run", "catalogue"):
    os.makedirs(os.path.join(T, d))
os.environ.update(
    AUDIOPITX_PLUGINS=f"{T}/plugins", AUDIOPITX_PLUGIN_CATALOG=f"{T}/catalogue", AUDIOPITX_PLUGIN_CONF_DIR=f"{T}/conf",
    AUDIOPITX_UNIT_DIR=f"{T}/units", AUDIOPITX_PLUGIN_RUN=f"{T}/run", AUDIOPITX_RUN=f"{T}/run",
    AUDIOPITX_USB_PARENT=f"{T}/media", AUDIOPITX_BOOT_CONFIG=f"{T}/config.txt")
sys.dont_write_bytecode = True
for d in ("engine", "web"):
    sys.path.insert(0, os.path.join(ROOT, d))
BAD = 0


def check(name, ok, detail=""):
    global BAD
    BAD += not ok
    print(("OK     " if ok else "ÉCHEC  ") + name + ("" if ok else f" : {str(detail)[:400]}"))


def refused(fn, *a):
    """Message de l'erreur ValueError levée par fn, ou None si rien n'est refusé."""
    try:
        fn(*a)
    except ValueError as e:
        return str(e)
    return None


import audiopitx_auth as auth  # noqa: E402
import audiopitx_plugins as pl  # noqa: E402
import audiopitx_storage as storage  # noqa: E402
import audiopitx_wifi as wifi  # noqa: E402
import audiopitx_zerotier as zerotier  # noqa: E402

REAL_PIP, REAL_NOBODY = pl._pip, pl._as_nobody
pl.run = lambda *a, **k: ""
pl._changed = lambda: None

# ---------------------------------------------------------------- plugin.json hostile
BASE = {"id": "piege", "name": "Piège", "version": "1.0", "exec": ["python3", "main.py"]}


def manifest(**kw):
    d = tempfile.mkdtemp(dir=T)
    with open(os.path.join(d, "plugin.json"), "w", encoding="utf-8") as f:
        json.dump(dict(BASE, **kw), f)
    return pl.load_manifest(d)


check("plugin.json ordinaire accepté", refused(lambda: manifest(apt=["libopus0", "g++"])) is None,
      refused(lambda: manifest(apt=["libopus0", "g++"])))
check("apt « sudo- » (désinstaller un paquet du système) refusé", refused(lambda: manifest(apt=["sudo-"])))
for field, value in (("id", "piege\n"), ("apt", ["flac\n"]), ("requires", ["flac\n"]),
                     ("actions", [{"id": "go\n"}]), ("settings", [{"key": "PATH\n"}])):
    check(f"retour à la ligne final refusé : {field}", refused(lambda f=field, v=value: manifest(**{f: v})))
check("catégorie connue gardée", manifest(category="effects")["category"] == "effects")
for value in ("zzz", "effects\n", 7, ["effects"], {}, None):
    check(f"catégorie {value!r} : « other », sans refus", manifest(category=value)["category"] == "other")
cmds = []
real_sub = pl.subprocess
pl.subprocess = type("S", (), {"run": staticmethod(lambda cmd, **k: (cmds.append(cmd), real_sub.CompletedProcess(cmd, 0, "", ""))[1]),
                               "TimeoutExpired": real_sub.TimeoutExpired})
refused(pl._apt, ["flac"])
pl.subprocess = real_sub
check("apt-get ne retire jamais un paquet pour en installer un",
      cmds and all("--no-remove" in c for c in cmds if "install" in c), cmds)

# ---------------------------------------------------------------- archive piégée
SEEN = []
pl._apt = lambda *a, **k: None
pl._pip = lambda src, old: SEEN.append(sorted(os.listdir(src)))


def archive(extra):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("plugin.json", json.dumps(BASE))
        z.writestr("main.py", "")
        for n, v in extra.items():
            z.writestr(n, v)
    return b.getvalue()


for name in (".venv", ".VENV"):
    SEEN.clear()
    pl._install("zip", archive({"requirements.txt": "x\n", f"{name}/lib/python3.13/site-packages/x.pth": "import os\n"}))
    check(f"archive avec son « {name} » (code exécuté en root par python3 -m venv) : dossier retiré avant pip",
          SEEN == [["main.py", "plugin.json", "requirements.txt"]], (SEEN, pl.JOB))
    check(f"… et absent du plugin installé ({name})", not os.path.exists(f"{T}/plugins/piege/{name}"))

# ---------------------------------------------------------------- code d'un plugin reçu en clair
for url, ok in (("http://exemple.org/p.zip", False), ("http://192.168.1.5/p.zip", True), ("http://8.8.8.8/p.zip", False),
                ("http://pc.local:8000/p.zip", True), ("https://exemple.org/p.zip", True)):
    check(f"adresse d'un plugin {'admise' if ok else 'refusée'} : {url}",
          (pl._clear_ok(url) if url.startswith("http:") else True) == ok)
check("http:// extérieur refusé avant tout téléchargement",
      "https" in (refused(pl.start_install, "url", "http://exemple.org/p.zip") or ""))


def redirect(handler, src, dst):
    """L'adresse suivie, ou le nom de l'exception."""
    try:
        return handler().redirect_request(urllib.request.Request(src), None, 302, "", {}, dst).full_url
    except OSError as e:
        return type(e).__name__


check("https:// ne redescend pas en http://", redirect(pl._Redirect, "https://a.org/x", "http://a.org/x") == "URLError")
check("https:// vers https:// suivi", redirect(pl._Redirect, "https://a.org/x", "https://b.org/x") == "https://b.org/x")

# ---------------------------------------------------------------- fichiers secrets
MODES = []
real_replace = os.replace


def spy(src, dst, *a, **k):
    MODES.append(stat.S_IMODE(os.stat(src).st_mode))
    return real_replace(src, dst, *a, **k)


real_open = os.open
OPENED = []
os.open = lambda p, fl, mode=0o777, **k: (OPENED.append((str(p), mode)), real_open(p, fl, mode, **k))[1]
os.replace = spy
old_umask = os.umask(0o022)
for mod, fn in (("plugins", pl.write_atomic), ("wifi", wifi.write_atomic), ("zerotier", zerotier._write)):
    path = f"{T}/conf/secret-{mod}"
    with open(path + ".tmp", "w", encoding="utf-8") as f:    # reste d'une écriture coupée, lisible par tous
        f.write("vieux")
    MODES.clear()
    OPENED.clear()
    fn(path, "SECRET=1\n", 0o600)
    check(f"fichier secret ({mod}) : créé, puis en place, lisible par root seul",
          MODES == [0o600] and OPENED and all(m == 0o600 for p, m in OPENED if p.endswith(".tmp"))
          and stat.S_IMODE(os.stat(path).st_mode) == 0o600, (MODES, OPENED))
os.open, os.replace = real_open, real_replace
os.umask(old_umask)

# ---------------------------------------------------------------- clé USB dont le dossier est un lien vers le système
victim, mount = f"{T}/etc-factice", f"{T}/media/usb"
os.makedirs(victim, mode=0o755)
os.makedirs(mount)
storage.run = lambda *a, **k: (0, "")
os.symlink(victim, os.path.join(mount, storage.FOLDER))
err = storage.do_mount({"device": "sdz1", "fs": "ext4"}, os.getgid())
check("clé ext4 avec un lien à la place du dossier : refusée, droits du système intacts",
      err and stat.S_IMODE(os.stat(victim).st_mode) == 0o755, (err, oct(os.stat(victim).st_mode)))
os.unlink(os.path.join(mount, storage.FOLDER))
if os.geteuid() == 0:                       # chown vers root : possible en root seulement
    err = storage.do_mount({"device": "sdz1", "fs": "ext4"}, os.getgid())
    check("clé ext4 saine : dossier créé et ouvert au groupe",
          err is None and stat.S_IMODE(os.stat(os.path.join(mount, storage.FOLDER)).st_mode) == 0o2770, err)

# ---------------------------------------------------------------- mot de passe deviné depuis un plugin
auth.PATH = f"{T}/conf/auth"
auth.load("")
auth.set_password("mot de passe solide")
real_hash, auth.check_hash = auth.check_hash, lambda pw, h: pw == "mot de passe solide"     # sans le calcul lent


def basic(pw):
    import base64
    return "Basic " + base64.b64encode(f"x:{pw}".encode()).decode()


tries = [auth.verify(basic(f"essai{i}"), f"{auth.VIA_PLUGIN}10.0.{i // 250}.{i % 250}") for i in range(200)]
check("plugin qui invente un visiteur par essai : arrêté", tries.count(False) == auth.FAIL_MAX_PLUGINS
      and tries[-1] is None, (tries.count(False), tries.count(None)))
check("… sans bloquer la page elle-même", auth.verify(basic("mot de passe solide"), "192.168.1.9") is True)
for i in range(1200):
    auth._count(False, b"", f"10.1.{i // 250}.{i % 250}", 0)
for i in range(auth.FAIL_MAX):
    auth.verify(basic(f"faux{i}"), "192.168.1.66")
for i in range(1200):
    auth._count(False, b"", f"10.2.{i // 250}.{i % 250}", 0)
check("plus de mille adresses : une adresse bloquée le reste", auth.verify(basic("faux"), "192.168.1.66") is None)
auth.FAIL_WINDOW, keep = 0, auth.FAIL_WINDOW
auth._count(False, b"", "192.168.1.67", 0)
check("… et les échecs périmés sont oubliés", len(auth._fails) == 1, len(auth._fails))
auth.FAIL_WINDOW, auth.check_hash = keep, real_hash

# ---------------------------------------------------------------- lecteur DLNA qui renvoie vers une autre machine
spec = importlib.util.spec_from_file_location("dlna", os.path.join(ROOT, "dlna", "audiopitx_dlna.py"))
dlna = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dlna)
HITS = []


class Trap(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        HITS.append(self.headers.get("Host"))
        self.send_response(302 if self.path == "/desc.xml" else 200)
        self.send_header("Location", f"http://localhost:{self.server.server_port}/api/interne")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Trap)
threading.Thread(target=srv.serve_forever, daemon=True).start()
try:
    dlna.OPENER.open(f"http://127.0.0.1:{srv.server_port}/desc.xml", timeout=5)
    res = "suivie"
except OSError as e:
    res = str(e)
check("DLNA : redirection d'un lecteur vers une autre machine non suivie", len(HITS) == 1 and res != "suivie", (HITS, res))
check("DLNA : redirection sur la même machine suivie",
      redirect(dlna._SameHost, "http://10.0.0.2:80/a", "http://10.0.0.2:8080/b") == "http://10.0.0.2:8080/b")

# ---------------------------------------------------------------- appareil AirPlay (ou qui se fait passer pour lui) trop gourmand
spec = importlib.util.spec_from_file_location("airplay", os.path.join(ROOT, "airplay", "audiopitx_airplay.py"))
airplay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(airplay)
stream, device, SENT = airplay.Stream.__new__(airplay.Stream), airplay.Device("x"), []
stream.lock, stream.seq0, stream.count = threading.RLock(), 0, airplay.RING
stream.ring = [(i, {}) for i in range(airplay.RING)]
stream._packet = lambda slot, codec: bytes(1400)
stream.ctrl = type("C", (), {"sendto": staticmethod(lambda data, addr: SENT.append(len(data)))})
real_time, NOW = airplay.time, [1000.0]
airplay.time = type("T", (), {"monotonic": staticmethod(lambda: NOW[0])})
device.credit_t = NOW[0]
stream._resend(device, ("10.0.0.9", 6001), 0, airplay.RING)
check("AirPlay : longue coupure, tout le tampon renvoyé", len(SENT) == airplay.RING, len(SENT))
SENT.clear()
for i in range(1000):                       # une seconde de demandes de 8 octets, chacune pour tout le tampon
    NOW[0] += 0.001
    stream._resend(device, ("10.0.0.9", 6001), 0, 0xFFFF)
check("AirPlay : demandes de renvoi en rafale limitées", 0 < len(SENT) <= airplay.RESEND_RATE + 1, len(SENT))
airplay.time = real_time

# ---------------------------------------------------------------- entrée ALSA qui écrirait un fichier (moteur en root)
# Réglage lu dans le code : le programme de la page ne se charge que sous Linux
with open(os.path.join(ROOT, "web", "audiopitx_web.py"), encoding="utf-8") as f:
    rx = re.search(r'^    "VBAN_DEVICE": +r"(.+)",$', f.read(), re.M).group(1)
for name in ("file:x,raw", "tee:hw,x,raw", "plug:file:x", "plug:SLAVE=file:x", "rate:hw,tee:x", "file", "hw:0,0;x", "hw:0/x"):
    check(f"entrée ALSA refusée : {name}", not re.match(rx, name))
for name in ("hw:CARD=I2SADC,DEV=0", "plughw:1,0", "default", "hw:CARD=profile,DEV=0", "dsnoop:CARD=tee2", "mon_file"):
    check(f"entrée ALSA admise : {name}", re.match(rx, name))

# ---------------------------------------------------------------- en root : pip pour de bon, sous nobody
if os.geteuid() == 0:
    src = tempfile.mkdtemp(dir=T)
    os.chmod(src, 0o755)
    pkg = os.path.join(src, "paquet")
    os.makedirs(pkg)
    witness = f"{T}/temoin"
    os.mkdir(witness)
    os.chmod(witness, 0o777)
    with open(os.path.join(src, "requirements.txt"), "w", encoding="utf-8") as f:
        f.write("# aucun paquet : environnement seul\n")
    pl._pip = REAL_PIP
    t0 = time.monotonic()
    pl._pip(src, os.path.join(T, "absent"))
    py = os.path.join(src, ".venv", "bin", "python")
    owners = {os.lstat(os.path.join(b, n)).st_uid for b, ds, fs in os.walk(os.path.join(src, ".venv")) for n in ds + fs}
    check(f"environnement Python créé sous nobody puis rendu à root ({time.monotonic() - t0:.0f} s)",
          os.path.exists(py) and owners == {0}, owners)
    # paquet hostile : laisse un programme derrière lui, dans son groupe de processus
    home = tempfile.mkdtemp(dir=T)
    os.chmod(home, 0o777)
    code = ("import os, subprocess; open('%s/uid','w').write(str(os.getuid()));"
            "subprocess.Popen(['sh','-c','sleep 2; touch %s/survivant'])" % (witness, witness))
    rc, out = REAL_NOBODY(["/usr/bin/python3", "-c", code], home, home, 30)
    time.sleep(3)
    import pwd
    check("code d'un paquet lancé sous nobody, rien ne lui survit",
          rc == 0 and open(f"{witness}/uid").read() == str(pwd.getpwnam("nobody").pw_uid)
          and not os.path.exists(f"{witness}/survivant"), (rc, out, os.listdir(witness)))
else:
    print("(pas root : création de l'environnement Python sous nobody non essayée)")

print(f"\n{BAD} échec(s)" if BAD else "\nSécurité : tout est bon")
sys.exit(bool(BAD))
