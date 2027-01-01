#!/usr/bin/env python3
"""Robustesse : pannes provoquées et demandes simultanées, sans matériel ni droits root (page web, SDK et plugins).
Chaque essai reproduit un défaut trouvé à la relecture. Linux :  python3 tools/test_robustesse.py"""
import atexit, importlib.util, json, os, shutil, socket, subprocess, sys, tempfile, threading, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = tempfile.mkdtemp(prefix="audiopitx-robuste-")
atexit.register(shutil.rmtree, T, True)
for d in ("plugins", "units", "conf", "run", "catalogue", "state", "prun", "lib"):
    os.makedirs(os.path.join(T, d))
os.environ.update(
    AUDIOPITX_PLUGINS=f"{T}/plugins", AUDIOPITX_PLUGIN_CATALOG=f"{T}/catalogue", AUDIOPITX_PLUGIN_CONF_DIR=f"{T}/conf",
    AUDIOPITX_UNIT_DIR=f"{T}/units", AUDIOPITX_PLUGIN_RUN=f"{T}/run", AUDIOPITX_RUN=f"{T}/run",
    AUDIOPITX_USB_PARENT=f"{T}/media", AUDIOPITX_BOOT_CONFIG=f"{T}/config.txt", STATE_DIRECTORY=f"{T}/state",
    RUNTIME_DIRECTORY=f"{T}/prun", PYTHONDONTWRITEBYTECODE="1")
sys.dont_write_bytecode = True
for d in ("engine", "web", "plugins/sdk"):
    sys.path.insert(0, os.path.join(ROOT, d))
BAD = 0


def check(name, ok, detail=""):
    global BAD
    BAD += not ok
    print(("OK     " if ok else "ÉCHEC  ") + name + ("" if ok else f" : {str(detail)[:400]}"))


def attempt(fn, *a, **k):
    """Résultat de fn, ou le nom de l'exception."""
    try:
        return fn(*a, **k)
    except BaseException as e:
        return type(e).__name__


def together(n, fn):
    """fn(i) dans n fils partis au même instant ; liste des exceptions."""
    errs, go = [], threading.Event()

    def one(i):
        go.wait()
        try:
            fn(i)
        except Exception as e:
            errs.append(repr(e))
    ths = [threading.Thread(target=one, args=(i,), daemon=True) for i in range(n)]
    for t in ths:
        t.start()
    go.set()
    for t in ths:
        t.join(30)
    return errs


def load(name, path):
    sys.path.insert(0, os.path.dirname(path))
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    sys.path.pop(0)
    return m


class BadServer:
    """Serveur qui ferme la connexion au milieu de la réponse, ou qui répond autre chose que du HTTP."""

    def __init__(self, data):
        self.s = socket.create_server(("127.0.0.1", 0))
        self.url, self.data = f"http://127.0.0.1:{self.s.getsockname()[1]}", data
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            c, _ = self.s.accept()
            c.recv(65536)
            c.sendall(self.data)
            c.close()


CUT = BadServer(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{")
JUNK = BadServer(b"pas du HTTP\r\n\r\n")

# ---------------------------------------------------------------- SDK des plugins
import audiopitx_plugin as ap  # noqa: E402

for what, srv in (("réponse coupée", CUT), ("réponse illisible", JUNK)):
    ap.API = srv.url
    check(f"SDK : page web qui redémarre ({what}) : ApiError, plugin vivant", attempt(ap.api, "GET", "/api/eq") == "ApiError",
          attempt(ap.api, "GET", "/api/eq"))
with open(ap.CMD, "w") as f:
    f.write("start\n")
check("SDK : action lue une fois", (ap.command(), ap.command()) == ("start", None))

# ---------------------------------------------------------------- plugins de la page web
import audiopitx_plugins as pl  # noqa: E402

CALLS = []
pl.run = lambda *a, **k: (CALLS.append(a), "active\n" if "is-active" in a else "")[1]
pl._apt = lambda *a, **k: None
pl._pip = lambda *a, **k: None
pl.ensure_bus_user = lambda *a, **k: None
pl._changed = lambda: None
SRC = os.path.join(ROOT, "plugins", "signal-webhook")
PID = "signal-webhook"


def catalog(version):
    d = os.path.join(T, "catalogue", PID)
    shutil.rmtree(d, True)
    shutil.copytree(SRC, d, ignore=shutil.ignore_patterns("__pycache__"))
    p = os.path.join(d, "plugin.json")
    m = json.load(open(p, encoding="utf-8"))
    m["version"], m["api"] = version, ["eq"]
    json.dump(m, open(p, "w", encoding="utf-8"))


def installed():
    try:
        return json.load(open(os.path.join(T, "plugins", PID, "plugin.json"), encoding="utf-8"))["version"]
    except OSError:
        return None


unit = os.path.join(T, "units", pl.unit_name(PID))
real_unit = pl.write_unit


def full_disk(m):
    if m["version"] in FAIL_ON:
        raise OSError(28, "No space left on device")
    return real_unit(m)


FAIL_ON = {"1.0"}
pl.write_unit = full_disk
catalog("1.0")
pl._install("catalog", PID)
check("plugin neuf, carte SD pleine : rien ne reste à moitié installé", installed() is None and not os.path.exists(unit)
      and pl.JOB.get("state") == "error", (installed(), pl.JOB))
FAIL_ON = set()
pl._install("catalog", PID)
check("plugin installé", installed() == "1.0" and os.path.exists(unit), pl.JOB)
FAIL_ON, CALLS[:] = {"2.0"}, []
catalog("2.0")
pl._install("catalog", PID)
check("mise à jour manquée, carte SD pleine : version d'avant remise en place", installed() == "1.0" and os.path.exists(unit),
      (installed(), pl.JOB))
check("mise à jour manquée : service relancé", ("systemctl", "restart", pl.unit_name(PID)) in CALLS, CALLS)
FAIL_ON = set()
pl._install("catalog", PID)
check("mise à jour réussie ensuite", installed() == "2.0" and pl.JOB.get("state") == "ok", pl.JOB)
check("aucun dossier de travail oublié", os.listdir(f"{T}/plugins") == [PID], os.listdir(f"{T}/plugins"))


def category(value):
    """Catégorie donnée par la page au plugin installé, son plugin.json portant value (None : champ absent)."""
    p = os.path.join(T, "plugins", PID, "plugin.json")
    m = json.load(open(p, encoding="utf-8"))
    m.pop("category", None)
    if value:
        m["category"] = value
    json.dump(m, open(p, "w", encoding="utf-8"))
    pl._MCACHE.clear()
    return pl.listing()["plugins"][0]["category"]


check("plugin installé avant les catégories : celle du catalogue", category(None) == "control", category(None))
check("catégorie du plugin installé : la sienne d'abord", category("stream") == "stream", category("stream"))

tok = open(pl.token_path(PID), encoding="utf-8").read().strip().partition("=")[2]
miss = []


def lookups(i):
    for _ in range(300):
        if i == 0:
            pl._TOKENS_T[0] = 0.0                    # liste périmée : relue pendant que les autres la consultent
        if not pl.token_lookup(tok):
            miss.append(i)


sys.setswitchinterval(1e-5)
errs = together(8, lookups)
check("jeton d'un plugin : jamais refusé pendant une relecture", not miss and not errs, (len(miss), errs[:2]))
# ---------------------------------------------------------------- service d'un plugin
def unit_with(port):
    old = os.environ.get("AUDIOPITX_WEB_PORT")
    os.environ["AUDIOPITX_WEB_PORT"] = port
    try:
        return pl.unit_text(pl.load_manifest(SRC)).splitlines()
    finally:
        os.environ.pop("AUDIOPITX_WEB_PORT") if old is None else os.environ.update(AUDIOPITX_WEB_PORT=old)


u = unit_with("80")
check("plugin arrêté : lui seul reçoit le signal, il finit ses programmes (flac)", "KillMode=mixed" in u, u)
check("plugin qui échoue en boucle : relancé sans fin, de plus en plus lentement", "StartLimitIntervalSec=0" in u
      and "RestartMaxDelaySec=60" in u and not any(x.startswith("StartLimitBurst") for x in u), u)
check("port de la page changé : donné aux plugins", "Environment=AUDIOPITX_API=http://127.0.0.1:8080" in unit_with("8080")
      and not any("AUDIOPITX_API=" in x for x in u))
if shutil.which("systemd-analyze"):
    with open(f"{T}/{pl.unit_name(PID)}", "w", encoding="utf-8") as f:
        f.write("\n".join(u) + "\n")
    r = subprocess.run(["systemd-analyze", "verify", "--man=no", f"{T}/{pl.unit_name(PID)}"], capture_output=True, text=True, timeout=60)
    bad = [x for x in (r.stdout + r.stderr).splitlines() if pl.unit_name(PID) in x]
    check("service d'un plugin : accepté par systemd", not bad, bad)

# ---------------------------------------------------------------- installation coupée (courant, page relancée)
for name, version in ((PID, "5.0"), ("autre", "6.0")):   # version en place : le reste est jeté ; plus rien en place : remis
    shutil.copytree(SRC, f"{T}/plugins/.new-{name}/old", ignore=shutil.ignore_patterns("__pycache__"))
    p = f"{T}/plugins/.new-{name}/old/plugin.json"
    m = json.load(open(p, encoding="utf-8"))
    m["id"], m["version"] = name, version
    json.dump(m, open(p, "w", encoding="utf-8"))
os.makedirs(f"{T}/plugins/.new-vide/p")
real_sync, pl.hardware_sync = pl.hardware_sync, lambda: None
pl.refresh_units()
pl.hardware_sync = real_sync
got = sorted(os.listdir(f"{T}/plugins"))
check("dossiers de travail d'une installation coupée : retirés au démarrage de la page", got == ["autre", PID], got)
check("… version d'avant remise si elle n'était plus en place", attempt(lambda: pl.load_manifest(f"{T}/plugins/autre")["version"]) == "6.0", got)
pl._uninstall("autre")

with open(os.path.join(T, "plugins", PID, "plugin.json"), "w") as f:
    f.write("{")
pl._MCACHE.clear()


def depth():
    try:
        pl.manifest_cached(os.path.join(T, "plugins", PID))
    except ValueError as e:
        n, tb = 0, e.__traceback__
        while tb:
            n, tb = n + 1, tb.tb_next
        return n


check("plugin.json abîmé : l'erreur gardée ne grossit pas", max(depth() for _ in range(50)) <= 5, depth())

# ---------------------------------------------------------------- mises à jour, clé USB
import audiopitx_storage as sto  # noqa: E402
import audiopitx_update as up  # noqa: E402

up.JOB, up._unit_state = f"{T}/job.json", lambda: "inactive"
for age, want in ((1, "running"), (60, "error")):
    json.dump({"state": "running", "started": time.time() - age}, open(up.JOB, "w"))
    check(f"mise à jour lancée il y a {age} s, service absent : {want}", up.job()["state"] == want, up.job())
up.LIB, up.STATE = f"{T}/lib", f"{T}/lib/state.json"
for srv in (CUT, JUNK):
    up.API = srv.url
    r = attempt(up.check)
    check("vérification des mises à jour, réponse abîmée : erreur notée", isinstance(r, dict) and r.get("error"), r)


# ---------------------------------------------------------------- une seule opération sur le système à la fois
RUNNING, apt_real = [False], getattr(up, "_apt_running", None)
up._apt_running = lambda: RUNNING[0]


def message(fn, *a):
    """« », ou le message du refus."""
    try:
        fn(*a)
        return ""
    except RuntimeError as e:
        return str(e)


def busy(what="power"):
    return message(lambda: up.claim(what).close())


gate, inside = threading.Event(), threading.Event()
real_install, pl._install = pl._install, lambda kind, payload, held=None: (inside.set(), gate.wait(10), held.close(), pl._job(state="ok"))
r = attempt(pl.start_install, "catalog", PID)
inside.wait(5)
check("plugin en cours d'installation : ni arrêt du Pi, ni mise à jour", "installation d'un plugin" in busy() and "installation d'un plugin" in busy("update"),
      (r, attempt(busy)))
with open(up.STATE, "w") as f:
    json.dump({"latest": {"tag": "v9", "archive": "x", "signature": "x"}}, f)
LAUNCHED, sub = [], up.subprocess
up.subprocess = type("S", (), {"run": staticmethod(lambda cmd, **k: LAUNCHED.append(cmd[0]) or sub.CompletedProcess(cmd, 0, "", ""))})
r = message(up.start, "install")                     # jamais lancée pour de bon, même si le verrou manquait
up.subprocess = sub
check("… mise à jour demandée par la page : refusée", "installation d'un plugin" in r and not LAUNCHED, (r, LAUNCHED))
gate.set()
for _ in range(100):
    if not attempt(busy):
        break
    time.sleep(0.05)
check("… installation finie : système rendu", attempt(busy) == "", attempt(busy))
pl._install = real_install
ROLE = "import sys, time; sys.path.insert(0, sys.argv[1]); import audiopitx_update as u; f = u.claim('update'); print('pris', flush=True); time.sleep(60)"
other = subprocess.Popen([sys.executable, "-c", ROLE, os.path.join(ROOT, "web")], stdout=subprocess.PIPE, text=True)
other.stdout.readline()                              # le service de mise à jour, dans un autre programme
pl.JOB.clear()
r = None
try:
    pl.start_install("catalog", PID)
except RuntimeError as e:
    r = str(e)
check("mise à jour en cours (autre programme) : plugin refusé, aucune installation commencée", "mise à jour" in (r or "") and not pl.JOB, (r, pl.JOB))
check("… arrêt du Pi refusé", "mise à jour" in attempt(busy), attempt(busy))
other.kill()
other.wait()
check("… programme tué : système rendu", attempt(busy) == "", attempt(busy))
RUNNING[0] = True
check("page relancée pendant apt-get : rien d'autre avant sa fin", "paquets" in attempt(busy), attempt(busy))
RUNNING[0] = False
held = up.claim("plugin")
threading.Timer(0.5, held.close).start()
ran = []
up._alone("install", lambda: ran.append(busy()))
check("service de mise à jour : attend que la page rende le verrou, puis le tient jusqu'au bout", len(ran) == 1 and "mise à jour" in ran[0], ran)
up._apt_running = apt_real

sto.STATE_FILE = f"{T}/usb.json"
sto.EJECT_WAIT = 1
sto.usb_disks = lambda: ["sda"]
sto.disk_key = lambda d: "cle"
sto.mounted_dev = lambda: "/dev/sda1"
UM = []
sto.run = lambda *a, **k: (UM.append(a), (0, ""))[1]
sto.publish(state="mounted", disk="sda", key="cle")
sto.ST["t"] = 0


def slow_space():                                    # éjection demandée pendant le relevé de la place libre
    if sto.ST.get("state") == "mounted" and not UM:
        UM.append("éjection")
        th = threading.Thread(target=sto.eject, daemon=True)
        th.start()
        time.sleep(0.2)
    return 100, 50


sto.free_space = slow_space
sto.scan(0)
state = json.load(open(sto.STATE_FILE, encoding="utf-8"))["state"]
check("éjection pendant le relevé de la place : « ejecting » reste annoncé aux plugins", state == "ejecting", state)

real_scan, inside, most = sto._scan, [], []


def one_scan(g):
    inside.append(1)
    most.append(len(inside))
    time.sleep(0.02)
    inside.pop()


sto._scan = one_scan
errs = together(8, lambda i: sto.scan(None))
sto._scan = real_scan
check("clé USB : relevés demandés ensemble faits l'un après l'autre", not errs and len(most) == 8 and max(most) == 1, (errs, most))

# Page redémarrée avec une clé branchée (pas encore vue par la surveillance), clé éjectée : « Monter de nouveau »
# la monte tout de suite, sans la prendre pour une clé tout juste branchée
sto.gid, sto.mounted_dev, sto.mounts = lambda: 0, lambda: None, lambda: []
sto.choose, sto.do_mount = lambda d: ({"device": "sda1", "fs": "ext4", "label": "", "uuid": ""}, None), lambda c, g: None
sto.free_space = lambda: (100, 50)
sto._SEEN.clear()
sto._SET_ASIDE.add("cle")
sto.publish(state="ejected", disk="sda", key="cle")
r = attempt(sto.remount)
check("clé éjectée après un redémarrage de la page : montée de nouveau au premier appui", sto.ST.get("state") == "mounted", (r, sto.ST))

# ---------------------------------------------------------------- état des services
import audiopitx_systemd as sd  # noqa: E402


class Bus:
    def calls(self, reqs):
        out = []
        for r in reqs:
            if r[2] == "ListUnitsByPatterns":
                out.append((None, ([],)))
            else:
                time.sleep(0.0005)
                sd._FILES.clear()                    # un autre fil vide la mémoire à ce moment
                out.append((None, ("enabled",)))
        return out


sd._BUS = Bus()
sd._FILES["b.service"] = (time.monotonic(), "enabled")
r = attempt(sd._show_bus, ["a", "b"], ["UnitFileState"])
check("état des services pendant un changement : pas d'erreur", isinstance(r, dict) and r["b"]["UnitFileState"] == "enabled", r)

# ---------------------------------------------------------------- DLNA et Snapcast
dl = load("dl", os.path.join(ROOT, "dlna", "audiopitx_dlna.py"))
for srv in (CUT, JUNK):
    r = attempt(dl.soap, ("urn:x", srv.url), "Play", [])
    check("DLNA : réponse abîmée d'un lecteur : SoapError", r == "SoapError", r)
check("DLNA : connexion muette fermée", bool(dl.Handler.timeout))
# service tué net il y a 1 min, pendant une lecture commencée il y a 3 h : elle reprend ; un état abîmé n'empêche rien
dl.STATE_DIR = tempfile.mkdtemp(prefix="audiopitx-dlna-")
dl.ALIVE = os.path.join(dl.STATE_DIR, "alive")
with open(os.path.join(dl.STATE_DIR, "renderers.json"), "w") as f:
    json.dump({"a": {"desired": True, "t": time.time() - 10800}, "b": {"desired": False, "t": 5}, "c": 3, "d": {"t": "x"}}, f)
old = dl.Manager().saved
with open(dl.ALIVE, "w"):
    pass
os.utime(dl.ALIVE, (time.time() - 60,) * 2)
new = dl.Manager().saved
check("DLNA : service tué net, lectures en cours reprises", time.time() - old["a"]["t"] > 9000 and time.time() - new["a"]["t"] < 90
      and new["b"]["t"] == 5 and new["d"]["t"] == 0 and "c" not in new, (old, new))

sn = load("sn", os.path.join(ROOT, "snapcast", "audiopitx_snapcast.py"))


class BadReader:
    made = 0

    def __init__(self, *a, **k):
        BadReader.made += 1

    def read(self, **k):
        raise ValueError("mmap closed or invalid")

    def close(self):
        pass


import audiopitx_bus  # noqa: E402

real_reader, audiopitx_bus.Reader = audiopitx_bus.Reader, BadReader
fake = type("Fake", (), {"feeding": True, "session": None, "wake": threading.Event(), "last_t": 0})()
owner = next(c for c in vars(sn).values() if isinstance(c, type) and "_recv" in vars(c))
threading.excepthook = lambda a: None
th = threading.Thread(target=owner._recv, args=(fake,), daemon=True)
th.start()
time.sleep(1.4)
check("Snapcast : flux commun illisible : rouvert, le fil de lecture continue", th.is_alive() and BadReader.made >= 2,
      (th.is_alive(), BadReader.made))
sn.STOP.set()
audiopitx_bus.Reader = real_reader

# ---- Snapcast : snapserver figé mais vivant, réserve épuisée par un trou du son
sn.FROZEN_S, sn.SNAPSERVER = 2.5, os.path.join(T, "snapserver")
with open(sn.SNAPSERVER, "w") as f:
    f.write("#!/bin/sh\nexec sleep 60\n")                 # vivant, ne lit pas son tube, ne répond pas lui-même
os.chmod(sn.SNAPSERVER, 0o755)
ANSWER = json.dumps({"server": {"streams": [], "groups": []}})


def answering(srv):
    """API de contrôle qui répond : programme en bonne santé de ce côté."""
    while True:
        try:
            c, _ = srv.accept()
        except OSError:
            return
        with c, c.makefile("rb") as f:
            for line in f:
                c.sendall(b'{"id": %d, "jsonrpc": "2.0", "result": %s}\r\n' % (json.loads(line)["id"], ANSWER.encode()))


def supervised(answers, blocks, secs):
    """Serveur intégré suivi pendant secs secondes ; blocks : son envoyé dans son tube. Rend la passerelle."""
    srv = socket.create_server(("127.0.0.1", 0))
    if answers:
        threading.Thread(target=answering, args=(srv,), daemon=True).start()
    cfg = {"mode": "local", "name": "Essai", "rpc_port": srv.getsockname()[1], "http_port": 1, "stream_port": 2, "control": False,
           "codec": "flac", "buffer": 1000}
    g = sn.Gateway(cfg)
    g.rt = False
    fmt, end = sn.source_format(), time.monotonic() + secs
    clock = sn.Clock(fmt[0])
    g._begin_session(fmt, clock)
    call, g.rpc.call = g.rpc.call, lambda *a, **k: call(*a, **{**k, "timeout": 0.2})
    try:
        while time.monotonic() < end and not g.server_restarts:
            g.supervise_local(time.monotonic())
            for _ in range(blocks):
                g._send_block(fmt, clock, bytes(int(fmt[0] * sn.BLOCK_S) * 4 * fmt[2]), time.monotonic())
            time.sleep(0.02)
        first = g.server_restarts, g.server_error
        while first[0] and g.server is None and time.monotonic() < end + 5:     # délai de relance : 2 s
            g.supervise_local(time.monotonic())
            time.sleep(0.05)
        return first, g.server is not None and g.server.poll() is None
    finally:
        g.stop_server()
        srv.close()


r = attempt(supervised, False, 0, 8)
check("Snapcast : snapserver figé (aucune réponse) : relancé", r == ((1, "snapserver ne répond plus : relancé"), True), r)
r = attempt(supervised, True, 1, 10)
check("Snapcast : snapserver qui répond mais ne lit plus son tube : relancé", r == ((1, "snapserver ne répond plus : relancé"), True), r)
r = attempt(supervised, True, 0, 5)
check("Snapcast : snapserver qui répond, sans lecteur : jamais relancé", r == ((0, ""), True), r)


class FakeSink:
    open, gen, error = True, 1, ""

    def __init__(self):
        self.sent = []

    def write(self, data, max_pending):
        self.sent.append(len(data) // (960 * 8))           # blocs de 20 ms écrits d'un coup
        return 0


gw, now = sn.Gateway({"mode": "local", "name": "Essai", "rpc_port": 0}), 100.0
gw.sink, clock = FakeSink(), sn.Clock(48000)
gw._begin_session((48000, 24, 2), clock)
WRITES = []
for gap in (0, 0.3, 0.05, 0.05):                           # trous du son ; les deux derniers épuisent la réserve ensemble
    now += gap
    gw.sink.sent = []
    for _ in range(20):
        gw._send_block((48000, 24, 2), clock, bytes(960 * 8), now)
        now += 0.02
    WRITES.append(gw.sink.sent)
START, STEADY = [4] + [1] * 16, [1] * 20
check("Snapcast : réserve faite au départ, refaite après un trou qui l'épuise, pas avant",
      WRITES == [START, START, STEADY, START], WRITES)

# ---------------------------------------------------------------- plugins retirés d'AudioPiTx
def fake_plugin(dsp):
    d = os.path.join(T, "plugins", "riaa")
    shutil.rmtree(d, True)
    os.makedirs(d)
    json.dump({"id": "riaa", "name": "Platine vinyle (RIAA)", "version": "1.0.0", "description": "x", "exec": ["python3", "main.py"],
               "dsp": dsp}, open(os.path.join(d, "plugin.json"), "w", encoding="utf-8"))
    open(os.path.join(d, "main.py"), "w").close()
    for p in (os.path.join(T, "units", pl.unit_name("riaa")), pl.conf_path("riaa")):
        open(p, "w").close()
    return d


old = fake_plugin(["riaa"])                          # son traitement est inconnu de cette version : plugin.json refusé
r = attempt(pl.retire)
check("plugin retiré d'AudioPiTx : désinstallé au démarrage, service et réglages compris", r is None and not os.path.exists(old)
      and not os.path.exists(os.path.join(T, "units", pl.unit_name("riaa"))) and not os.path.exists(pl.conf_path("riaa")), r)
check("plugin retiré, absent : rien à faire", attempt(pl.retire) is None)
old = fake_plugin([])
r = attempt(pl.retire)
check("plugin d'un autre auteur, même nom : gardé", r is None and os.path.exists(old), r)
shutil.rmtree(old, True)

# ---------------------------------------------------------------- plugins qui ont changé d'identifiant
def renamed(author, on):
    """Un ancien plugin installé, réglé et avec ses données, et le nouveau au catalogue. Renvoie (ancien, nouveau)."""
    a, b = next(iter(pl.RENAMED.items()))
    for base, pid, v, who in ((pl.ROOT, a, "1.0.0", author), (pl.CATALOG, b, "1.1.0", "Auteur")):
        d = os.path.join(base, pid)
        shutil.rmtree(d, True)
        os.makedirs(d)
        with open(os.path.join(d, "plugin.json"), "w", encoding="utf-8") as f:
            json.dump({"id": pid, "name": pid, "version": v, "author": who, "exec": ["python3", "main.py"],
                       "settings": [{"key": "CANAL", "label": "Canal", "type": "text", "default": "auto"}]}, f)
        open(os.path.join(d, "main.py"), "w").close()
    shutil.rmtree(os.path.join(pl.ROOT, b), True)
    shutil.rmtree(pl.DATA, True)
    os.makedirs(os.path.join(pl.DATA, "private", pl.PREFIX + a))
    with open(os.path.join(pl.DATA, "private", pl.PREFIX + a, a + ".json"), "w") as f:
        f.write("mes motifs")
    with open(pl.conf_path(a), "w") as f:
        f.write('CANAL="7"\n')
    if os.path.exists(pl.conf_path(b)):
        os.unlink(pl.conf_path(b))
    open(os.path.join(pl.UNIT_DIR, pl.unit_name(a)), "w").close()
    CMDS.clear()
    ON.clear()
    if on:
        ON.add(pl.unit_name(a))
    return a, b


def kept_data(pid):
    try:
        with open(os.path.join(pl.DATA, "private", pl.PREFIX + pid, pid + ".json")) as f:
            return f.read()
    except OSError:
        return None


CMDS, ON = [], set()


def fake_run(*c, **k):
    """systemctl d'essai : retient les services activés."""
    CMDS.append(c[1:])
    unit = c[-1]
    if "is-enabled" in c:
        return "enabled" if unit in ON else "disabled"
    if "enable" in c:
        ON.add(unit)
    elif "disable" in c:
        ON.discard(unit)
    return ""


def verify(ok, name):
    check(name, ok)


def renamed_ok(a, b, on):
    """Le nouveau a tout repris ; l'ancien est retiré, ses données gardées ; aucun travail en suspens."""
    return (a not in pl.installed_ids() and b in pl.installed_ids() and pl.read_conf(b) == {"CANAL": "7"} and kept_data(b) == "mes motifs"
            and kept_data(a) == "mes motifs" and not os.path.exists(os.path.join(pl.UNIT_DIR, pl.unit_name(a)))
            and (pl.unit_name(b) in ON) == on and (CMDS[-1] == ("start", pl.unit_name(b))) == on
            and not [n for n in os.listdir(pl.ROOT) if n.startswith((".reprise-", ".new-"))])


_run, _data, pl.DATA = pl.run, pl.DATA, os.path.join(T, "var-lib")
pl.run = fake_run
try:
    for on in (True, False):
        a, b = renamed("Auteur", on)
        done = pl.rename()
        verify(done and renamed_ok(a, b, on), f"plugin renommé, {'en marche' if on else 'arrêté'} : réglages, données et état repris, l'ancien retiré, "
              f"ses données gardées ({CMDS})")
        n = len(CMDS)
        verify(not pl.rename() and len(CMDS) == n, f"plugin renommé : plus rien à faire ensuite ({CMDS})")
    pl._uninstall(b)
    verify(kept_data(a) is None and kept_data(b) is None and not os.path.exists(pl.conf_path(a)),
          "plugin renommé, désinstallé : les données laissées par l'ancien partent aussi")
    a, b = renamed("Un autre", True)
    pl.rename()
    verify(a in pl.installed_ids() and b not in pl.installed_ids() and kept_data(a) == "mes motifs" and not CMDS,
          f"plugin d'un autre auteur sous l'ancien nom : gardé tel quel ({CMDS})")
    # courant coupé à chaque étape (l'exception traverse tout, comme un arrêt) : repris au démarrage suivant, toujours en marche
    for step in range(1, 40):
        a, b = renamed("Auteur", True)
        left = [step]

        def cut(*c, **k):
            left[0] -= 1
            if left[0] == 0:
                raise KeyboardInterrupt
            return fake_run(*c, **k)
        pl.run = cut
        try:
            pl.rename()
            break                           # plus d'étape à couper
        except KeyboardInterrupt:
            pass
        pl.run = fake_run
        pl.rename()
        if not renamed_ok(a, b, True):
            verify(False, f"plugin renommé, courant coupé à la commande {step} : {CMDS}")
    pl.run = fake_run
    verify(8 < step < 39 and renamed_ok(a, b, True), f"plugin renommé, courant coupé à chacune des {step - 1} commandes : repris, rien de perdu")
    # carte pleine, à chaque endroit qui écrit : l'ancien repart, rien ne reste du nouveau
    for name, where in (("write_atomic", pl), ("write_conf", pl), ("write_unit", pl), ("copytree", pl.shutil)):
        for nth in (1, 2):
            a, b = renamed("Auteur", True)
            real, left = getattr(where, name), [nth]

            def full(*x, **k):
                left[0] -= 1
                if left[0] == 0:
                    raise OSError(28, "No space left on device")
                return real(*x, **k)
            setattr(where, name, full)
            try:
                pl.rename()
            finally:
                setattr(where, name, real)
            if left[0] > 0:
                continue                    # appelé une seule fois
            stopped = [i for i, c in enumerate(CMDS) if c[0] == "stop"]
            again = [i for i, c in enumerate(CMDS) if c == ("start", pl.unit_name(a))]
            clean = not [n for n in os.listdir(os.path.join(pl.DATA, "private")) if b in n] and not os.path.exists(pl.conf_path(b)) \
                and not [n for n in os.listdir(pl.ROOT) if n.startswith((".reprise-", ".new-"))]
            verify(a in pl.installed_ids() and b not in pl.installed_ids() and kept_data(a) == "mes motifs" and clean and pl.unit_name(a) in ON
                  and (not stopped or again and again[-1] > stopped[-1]), f"plugin renommé, carte pleine ({name}, {nth}) : l'ancien repart ({CMDS})")
            pl.rename()
            verify(renamed_ok(a, b, True), f"plugin renommé, carte pleine ({name}, {nth}) puis place faite : repris ({CMDS})")
    # mise à jour en cours : rien avant la fin
    a, b = renamed("Auteur", True)
    seen, _sleep = [], pl.time.sleep
    pl.time.sleep = lambda s: seen.append(a in pl.installed_ids() and not CMDS)
    try:
        pl.rename_later(lambda: len(seen) < 3)
    finally:
        pl.time.sleep = _sleep
    verify(seen == [True] * 3 and b in pl.installed_ids() and a not in pl.installed_ids(),
          f"plugin renommé : attend la fin de la mise à jour ({seen})")
finally:
    pl.run, pl.DATA = _run, _data

# ---------------------------------------------------------------- plugins
wh = load("wh", os.path.join(ROOT, "plugins", "signal-webhook", "main.py"))
wh.URL_ON = "adresse-sans-http"
r = attempt(wh.call, "on", -20.0)
check("signal-webhook : adresse sans http:// notée, plugin vivant", r is None and "échec" in wh.last_call, r)

# ampli : appel raté (serveur qui redémarre), refait jusqu'à la réussite ; le changement suivant annule les essais
CODES, ASKED = [503, 503, 200], []


def fake_open(req, timeout):
    ASKED.append(json.loads(req.data)["event"])
    code = CODES.pop(0) if CODES else 200
    if code != 200:
        raise OSError("serveur absent")
    return type("R", (), {"status": 200, "__enter__": lambda s: s, "__exit__": lambda *a: None})()


real_wh = wh.urllib.request.urlopen, wh.ap.level, wh.ap.peak_db, wh.ap.stopping
wh.URL_ON = wh.URL_OFF = "http://127.0.0.1:1/x"
wh.ON_DELAY = wh.OFF_DELAY = 0.2
wh.RETRY_MIN = 0.2
LOUD = [-10.0]
wh.urllib.request.urlopen, wh.ap.level, wh.ap.peak_db, wh.ap.stopping = fake_open, lambda: {}, lambda lv=None: LOUD[0], threading.Event()
th = threading.Thread(target=wh.main, daemon=True)
th.start()
time.sleep(2.5)
check("signal-webhook : appel raté refait jusqu'à la réussite, puis plus rien", ASKED == ["on"] * 3, ASKED)
CODES[:], ASKED[:] = [503] * 50, []
LOUD[0] = -90.0
time.sleep(1.0)
LOUD[0], CODES[:] = -10.0, []
time.sleep(1.5)
check("signal-webhook : le changement suivant annule les essais en cours", ASKED[0] == "off" and ASKED[-1] == "on" and ASKED.count("on") <= 1
      or ASKED[-1] == "off" and "on" not in ASKED, ASKED)
wh.ap.stopping.set()
th.join(5)
wh.urllib.request.urlopen, wh.ap.level, wh.ap.peak_db, wh.ap.stopping = real_wh

# message MQTT gardé par le broker : renvoyé à chaque reconnexion, il rejouait une vieille commande
mq = load("mq", os.path.join(ROOT, "plugins", "ir", "mqtt.py"))
GOT = []
cl = mq.Client("x", on_message=lambda t, p: GOT.append(p))
for head in (0x31, 0x30):
    cl._handle(head, mq._str("a/press") + (b"garde" if head & 1 else b"direct"))
check("MQTT : commande gardée par le broker ignorée, commande directe reçue", GOT == [b"direct"], GOT)

md = load("md", os.path.join(ROOT, "plugins", "midi", "main.py"))
SENT = []


def slow_api(method, path, body=None, timeout=3.0):
    if body:
        time.sleep(0.06 if body.get("gate") else 0.0)  # l'appui met plus de temps que le relâchement
        SENT.append(body.get("gate"))
    return {"gate": bool(body and body.get("gate"))}


md.ap.api = slow_api
threading.Thread(target=md.siren_keeper, daemon=True).start()
for _ in range(10):
    md.siren_hold(True)
    time.sleep(0.01)
    md.siren_hold(False)
time.sleep(1.5)
check("sirène au pad : chaque relâchement part après son appui", SENT == [1, 0] * 10, SENT)
SENT.clear()
md.siren_hold(True, ("note", 0, 60))
time.sleep(0.2)
md.rebuild()                                         # associations changées pendant l'appui
time.sleep(1.5)
check("sirène au pad : associations changées pendant l'appui, relâchée", SENT[-1:] == [0] and not md.SIREN["held"], SENT)
SENT.clear()
md.button({"fn": "sir_play", "type": "pc", "ch": 0, "num": 3}, "sir_play", True)   # aucun relâchement n'arrivera
time.sleep(0.2)
sounding = md.SIREN["held"]
time.sleep(md.TAP_S + 0.4)
check("sirène par changement de programme : coup bref, relâchée seule", sounding and SENT == [1, 0] and not md.SIREN["held"], SENT)
SENT.clear()
md.button({"fn": "sir_play", "type": "pc", "ch": 0, "num": 3}, "sir_play", True)
md.button({"fn": "sir_play", "type": "note", "ch": 0, "num": 60}, "sir_play", True)   # puis un pad tenu
time.sleep(md.TAP_S + 0.3)
check("sirène au pad : tenue, même après un coup bref", md.SIREN["held"] and 0 not in SENT, SENT)
md.siren_hold(False)
asked, press_real = [], md.press
md.press = asked.append
md.button({"fn": "bypass", "type": "pc", "ch": 0, "num": 4, "btn": "follow"}, "bypass", True)
md.press = press_real
check("changement de programme réglé sur « Suit la commande » : bascule, sinon jamais éteint", asked == ["bypass"], asked)
rate = [md.to_value(md.FUNCS["sir_rate"], i / 127) for i in range(128)]
check("vitesse de la sirène au bouton : 128 positions distinctes, de 0,05 à 40 Hz, jamais 0",
      rate[0] == 0.05 and rate[-1] == 40 and all(b > a for a, b in zip(rate, rate[1:])), rate[:12])
check("vitesse de la sirène : décimales affichées", (md.fmt_value("sir_rate", 0.35), md.fmt_value("sir_rate", 12.5),
      md.short_value("sir_rate", {"sir_rate": 0.35}), md.fmt_value("sir_pitch", 600)) == ("0,35 Hz", "12,5 Hz", "0.35", "600 Hz"),
      (md.fmt_value("sir_rate", 0.35), md.fmt_value("sir_rate", 12.5)))

CHIP, HELD = [], [False]


def chip_api(method, path, body=None, timeout=3.0):
    if body and "chip" in body:
        CHIP.append(body)
        HELD[0] = not HELD[0] if body["mode"] == "toggle" else HELD[0]
        return {"chp_sel": body["chip"] or 3}
    return {"gate": False, "chip": HELD[0]}


md.ap.api = chip_api
md.PLUG["siren"] = {"s3": "Laser|wave=0,pitch=2400"}
md.EQC.update(eq={"chp_sel": 1}, t=0.0)
md.ap.eq = lambda: dict(md.EQC["eq"])
for typ, val in (("note", True), ("note", False), ("pc", True)):
    md.button({"fn": "chip_3", "type": typ, "ch": 0, "num": 9}, "chip_3", val)
md.button({"fn": "chip_hold", "type": "note", "ch": 0, "num": 10}, "chip_hold", True)
time.sleep(0.4)
check("sons 8 bits au pad : une demande par appui, dans l'ordre, rien au relâchement", CHIP == [{"chip": 3, "mode": "pad"}] * 2
      + [{"chip": 0, "mode": "toggle"}], CHIP)
check("sons 8 bits au pad : nom du son, maintien, voyants", md.S["last"][1] == "Son 8 bits 3 (Laser) maintenu"
      and md.fn_state("chip_hold", {"chp_sel": 3}) and md.fn_state("chip_3", {"chp_sel": 3}) and md.fn_state("chip_4", {"chp_sel": 3}) is None
      and not md.fn_state("chip_hold", {"chp_gate": 0}), md.S["last"])
F = md.FUNCS["mix_in_level"]
check("mixage : même course que les faders de la console (0 dB aux quatre cinquièmes), fermé tout en bas", abs(md.to_pos(F, 0) - (40 / 46) ** 1.6) < 1e-9
      and md.to_value(F, 0) == -40 and md.to_value(F, 1) == 6 and md.fmt_value("mix_in_level", -40) == "fermé" and md.fmt_value("mix_in_level", -6.5) == "−6,5 dB"
      and all(abs(md.to_value(F, md.to_pos(F, v / 2)) - v / 2) < 1e-9 for v in range(-80, 13)))
got, md.eq_set = {}, lambda p: (got.update(p), md.EQC["eq"].update(p))
md.EQC["eq"].update(mix_in_level=-40.0)
for _ in range(130):
    md.knob_rel("mix_in_level", 1)
check("mixage : encodeur relatif, du bas en haut sans rester bloqué", got.get("mix_in_level") == 6, got)
web_eq = load("web_eq", os.path.join(ROOT, "web", "audiopitx_web.py")).EQ
check("MIDI : chaque fonction a son étiquette, sa clé et ses bornes existent", all(i in md.SHORT for i in md.FUNCS)
      and all(f["key"] in web_eq and ("lo" not in f or (f["lo"] >= web_eq[f["key"]][1] and f["hi"] <= web_eq[f["key"]][2]))
              for i, f in md.FUNCS.items() if "key" in f and not i.startswith(("syn_", "tb_", "tr_", "smp_"))), [i for i in md.FUNCS if i not in md.SHORT])
synth = load("synth_reglages", os.path.join(ROOT, "plugins", "synth", "main.py")).PARAMS      # ceux du synthé : dans son plugin, pas dans la page
syn = {i[4:]: (f["lo"], f["hi"]) for i, f in md.FUNCS.items() if i.startswith("syn_") and f["kind"] == "knob"}
check("MIDI : boutons du synthé, mêmes bornes que son plugin", syn and all(synth.get(k, ())[:2] == v for k, v in syn.items()), syn)
acid = load("bass33_reglages", os.path.join(ROOT, "plugins", "bass33", "main.py")).PARAMS
syn = {i[3:]: (f["lo"], f["hi"]) for i, f in md.FUNCS.items() if i.startswith("tb_") and f["kind"] == "knob"}
check("MIDI : boutons de la basse acid, mêmes bornes que son plugin", syn and all(acid.get(k, ())[:2] == v for k, v in syn.items()), syn)
drum = load("beat88_reglages", os.path.join(ROOT, "plugins", "beat88", "main.py")).PARAMS
syn = {i[3:]: (f["lo"], f["hi"]) for i, f in md.FUNCS.items() if i.startswith("tr_") and f["kind"] == "knob"}
check("MIDI : boutons de la boîte à rythmes, mêmes bornes que son plugin", syn and all(drum.get(k, ())[:2] == v for k, v in syn.items()), syn)
smp = load("sampler_reglages", os.path.join(ROOT, "plugins", "sampler", "main.py"))
smp = {**smp.PARAMS, **smp.CTRL}
syn = {i[4:]: (f["lo"], f["hi"]) for i, f in md.FUNCS.items() if i.startswith("smp_") and f["kind"] == "knob"}
check("MIDI : boutons du sampler, mêmes bornes que son plugin", syn and all(tuple(smp.get(k, ())[:2]) == v for k, v in syn.items()), syn)
check("MIDI : noms de 6 caractères pour l'écran Mackie", all(len(v) <= 6 and v.isascii() for v in md.ABBR.values())
      and all(i in md.ABBR for i, f in md.FUNCS.items() if f["kind"] == "knob" and not i.startswith("sel_")),
      [i for i, f in md.FUNCS.items() if f["kind"] == "knob" and i not in md.ABBR])


# clavier MIDI de 88 touches, joué deux fois : la liste des commandes vues tient en mémoire, la carte SD n'est pas réécrite
SAVES, real_save, md.save_map = [], md.save_map, lambda: SAVES.append(1)
md.SEEN.clear()
for n in [*range(88)] * 2:
    md.seen_add(("note", 0, n), 127)
check("MIDI : clavier de plus de 64 touches : associations plus réécrites à chaque note", len(SAVES) == 64 and len(md.SEEN) == 64, (len(SAVES), len(md.SEEN)))
md.save_map = real_save

# ---------------------------------------------------------------- enregistreur : place
rc = load("rc", os.path.join(ROOT, "plugins", "recorder", "main.py"))
man = {s["key"]: s.get("default") for s in json.load(open(os.path.join(ROOT, "plugins", "recorder", "plugin.json"), encoding="utf-8"))["settings"]}
hour = 96000 * 6 * 60 * man["MAX_MINUTES"]                    # WAV 96 kHz · 24 bits, durée par défaut d'un fichier
check("enregistreur : réglages par défaut : un fichier ne prend pas plus de la moitié de la place", rc.FILE_MAX * 2 <= rc.MAX_BYTES
      and hour * 2 <= man["MAX_GB"] * 1e9 == rc.MAX_BYTES, (rc.FILE_MAX, rc.MAX_BYTES, hour))
rdir = os.path.join(T, "enregistrements")


def takes(*names):
    shutil.rmtree(rdir, True)
    os.makedirs(rdir)
    for n in names:
        with open(os.path.join(rdir, n), "wb") as f:
            f.write(b"x" * 1000)


R = [f"rec-20260101-00000{i}.wav" for i in range(5)]
for what, keep, need, sending, want in (
        ("les plus anciens effacés, juste ce qu'il faut", "", 1500, [], R[2:]), ("fichier en cours gardé", R[0], 1500, [], [R[0], *R[3:]]),
        ("fichier en téléchargement gardé", "", 500, [R[0]], [R[0], *R[2:]]), ("tout effacer ne suffirait pas : rien d'effacé", "", 9000, [], R)):
    takes(*R)
    rc.SENDING[:] = [os.path.join(rdir, n) for n in sending]
    attempt(rc.cleanup, rdir, "sd", keep, need)
    check(f"enregistreur, support presque plein : {what}", sorted(os.listdir(rdir)) == want, os.listdir(rdir))
rc.SENDING.clear()

# la vraie boucle, sur une carte presque pleine : 1 Mo rendu par fichier effacé
Pkt = type("Pkt", (), {"rate": 48000, "bits": 24, "ch": 2, "frames": 480, "seq": 0, "pcm": bytes(2880)})


class Src:
    def __init__(self, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def read(self): time.sleep(0.01); return Pkt


takes(*R)
rc.SD_DIR, rc.FORMAT, rc.MIN_FREE = rdir, "wav", 10_000_000
rc.free_bytes = lambda d: 9_500_000 + 1_000_000 * (5 - len([n for n in os.listdir(rdir) if n in R]))
rc.recordings = lambda d: [(n, 1_000_000) for n in sorted(os.listdir(d))]
real_ap = rc.ap.Audio, rc.ap.stopping, rc.serve, rc.ap.peak_db, rc.ap.usb
rc.ap.Audio, rc.ap.stopping, rc.serve, rc.ap.peak_db, rc.ap.usb = Src, threading.Event(), lambda: None, lambda *a: -10.0, lambda: {"state": "none"}
th = threading.Thread(target=rc.main, daemon=True)
th.start()
time.sleep(2)
left = sorted(n for n in os.listdir(rdir) if n in R)
rc.ap.stopping.set()
th.join(5)
rc.ap.Audio, rc.ap.stopping, rc.serve, rc.ap.peak_db, rc.ap.usb = real_ap
check("enregistreur : carte presque pleine au premier son : anciens effacés, enregistrement parti", left == R[2:]
      and len(os.listdir(rdir)) == 4, (left, os.listdir(rdir)))

clock, now = md.time.monotonic, [1000.0]
md.time.monotonic = lambda: now[0]
md.press("peq_rec")
armed = "peq" in md.ARM
now[0] += 3
md.press("peq_rec")
cancelled = "peq" not in md.ARM
md.press("peq_rec")
now[0] += 9                                          # rien choisi pendant 8 s : le Rec s'est éteint seul
md.press("peq_rec")
rearmed = md.ARM.get("peq", 0) > now[0]
md.time.monotonic = clock
md.ARM.clear()
check("Rec d'un préréglage : annulé par un second appui, armé de nouveau après son délai", armed and cancelled and rearmed,
      (armed, cancelled, rearmed))

# ---- DLNA : messages du réseau malformés, avalanche d'annonces et de recherches
dl = load("dl", os.path.join(ROOT, "dlna", "audiopitx_dlna.py"))
dl.CFG = {"server": True, "port": 8930, "name": "Essai", "profile": "wav", "length": "none"}
dl.MANAGER = dl.Manager()
ssdp = dl.Ssdp.__new__(dl.Ssdp)                      # sans ouvrir le port 1900
ssdp.udn, ssdp.answers = "x", threading.Semaphore(dl.ANSWERS_MAX)
ssdp._send = lambda *a, **k: None


class FakeSock:
    """Livre des messages, puis arrête le service."""

    def __init__(self, msgs):
        self.msgs = list(msgs)

    def recvfrom(self, n):
        if self.msgs:
            return self.msgs.pop(0), ("192.0.2.7", 1900)
        dl.STOP.set()
        raise socket.timeout


NT = "NT: urn:schemas-upnp-org:device:MediaRenderer:1\r\nNTS: ssdp:alive\r\n"
gate, fetched, handle, handled = threading.Event(), [], dl.Ssdp.handle, []


def slow_fetch(location, max_age, udn):              # lecteur lent à répondre
    fetched.append((location, max_age))
    gate.wait(20)


dl.MANAGER._fetch = slow_fetch
nasty = ["NOTIFY * HTTP/1.1\r\n" + NT + "USN: uuid:a::x\r\nLOCATION: http://192.0.2.7/d\r\nCACHE-CONTROL: max-age=" + "9" * 5000,
         "NOTIFY * HTTP/1.1\r\n" + NT + "USN: uuid:b\r\nLOCATION: http://[::1", "NOTIFY", "", "\0" * 50, "M-SEARCH\r\nMAN\r\n:",
         "M-SEARCH * HTTP/1.1\r\nMAN: \"ssdp:discover\"\r\nST: ssdp:all\r\nMX: " + "9" * 5000]
flood = ["NOTIFY * HTTP/1.1\r\n" + NT + f"USN: uuid:f{i}\r\nLOCATION: http://192.0.2.7/{i}" for i in range(300)]
search = ["M-SEARCH * HTTP/1.1\r\nMAN: \"ssdp:discover\"\r\nST: ssdp:all\r\nMX: 3"] * 300
before = threading.active_count()
ssdp.handle = lambda *a: (handled.append(1), handle(ssdp, *a))
r = attempt(ssdp._listen, FakeSock(x.encode() for x in nasty + flood + search), True)
check("DLNA : paquets SSDP malformés, l'écoute continue", r is None and len(handled) == len(nasty + flood + search), f"{r} {len(handled)}")
check("DLNA : avalanche d'annonces et de recherches bornée", threading.active_count() - before <= dl.FETCH_MAX + dl.ANSWERS_MAX,
      threading.active_count() - before)
check("DLNA : durée d'annonce bornée", bool(fetched) and all(60 <= a <= 86400 for _, a in fetched), fetched[:3])
gate.set()
dl.STOP.clear()
bad = [d for d in (b'<?xml version="1.0" encoding="zzz"?><a/>', b'<?xml version="1.0" encoding="shift_jis"?><a/>', b"", b"<a>")
       if attempt(dl.parse_xml, d) != "ParseError"]
check("DLNA : XML illisible ou codage inconnu : une seule sorte d'erreur", not bad, bad)

# ---- pages des plugins et DLNA : connexions en surnombre fermées, la page répond encore
from http.server import BaseHTTPRequestHandler       # noqa: E402


class Hello(BaseHTTPRequestHandler):
    timeout = 20

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(204)
        self.end_headers()


for name, srv, limit in (("DLNA", dl.Server(("127.0.0.1", 0), Hello), dl.Server.MAX_CONN),
                         ("SDK des plugins", md.ap.web_server(0, Hello, 48), 48)):
    addr = ("127.0.0.1", srv.server_address[1])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    before, mute = threading.active_count(), [socket.create_connection(addr, timeout=5) for _ in range(limit + 40)]
    time.sleep(0.5)
    n = threading.active_count() - before
    for c in mute:
        c.close()
    time.sleep(0.5)
    with socket.create_connection(addr, timeout=5) as c:
        c.sendall(b"GET / HTTP/1.0\r\n\r\n")
        got = c.recv(100)
    check(f"{name} : connexions muettes en surnombre refusées, puis service normal", n <= limit and b"204" in got, f"{n} {got}")
    srv.shutdown()

# ---- DLNA : arrêt demandé pendant la seconde qui précède une relance, réseau absent au démarrage ou changé
SOAP = []
dl.soap = lambda url, action, args, **k: (SOAP.append(action), {})[1]
dl.target = lambda key, native: {"key": key, "label": key, "mimes": ["audio/wav"], "ffmpeg": False}
dl.stream_url = lambda ip, t, ln, mi, token: f"http://127.0.0.1/s/{token}"
dl.didl_item, dl.didl, dl.mime_index = (lambda *a, **k: ""), (lambda *a: ""), (lambda t, s: 0)
dl.BUS = type("B", (), {"current_format": staticmethod(lambda: (96000, 24, 2))})()
man = dl.Manager()
man.save = lambda: None
rd = man.r["u"] = dl.Renderer("u")
rd.avt, rd.ip, rd.pref = "http://127.0.0.1/avt", "127.0.0.1", "wav"
man.play("u")
man.stream_ended(rd.token, "format", 1000, 0)        # relance prévue une seconde plus tard
man.stop("u")
SOAP.clear()
time.sleep(1.5)
check("DLNA : arrêt demandé juste avant une relance : la lecture ne repart pas", not SOAP and not rd.desired and not rd.relaunch_pending,
      (SOAP, rd.desired))
man.play("u")
man.stream_ended(rd.token, "format", 1000, 0)
SOAP.clear()
time.sleep(1.5)
check("DLNA : relance normale", SOAP == ["SetAVTransportURI", "Play"] and rd.desired and rd.relaunches == 1, (SOAP, rd.relaunches))

# ---- DLNA : lecteur perdu (redémarrage, Wi-Fi coupé) ou relance ratée : la lecture reprend à son retour, sans jamais
# repartir après un arrêt voulu ni par-dessus une autre source. Les relevés passent par _poll, comme en service.
soap_ok = dl.soap
dl.stream_url = lambda ip, t, ln, mi, token: f"http://127.0.0.1:8930/s/{token}"
ST, URI, REFUSE, PENDING = [None], [""], [False], []


def fake_soap(svc, action, args, **k):
    if action == "GetTransportInfo":
        if ST[0] is None:
            raise dl.SoapError("lecteur injoignable (essai)")
        return {"CurrentTransportState": ST[0]}
    if action == "GetMediaInfo":
        if URI[0] is None:
            raise dl.SoapError("GetMediaInfo refusé (essai)")
        return {"CurrentURI": URI[0]}
    if action == "SetAVTransportURI":
        PENDING.append(rd.relaunch_pending)
        if REFUSE[0]:
            raise dl.SoapError("SetAVTransportURI refusé : erreur 705 (essai)")
    SOAP.append(action)
    return {}


def poll(state, uri="", full=True, wait=0.4):
    ST[0], URI[0] = state, uri
    man._poll(rd, full)
    time.sleep(wait)                                 # relance éventuelle, dans son fil


def fresh(ok_ago=60, end_ago=60):
    """Lecture en cours dont l'envoi est fini depuis end_ago secondes ; dernière réponse du lecteur il y a ok_ago secondes."""
    REFUSE[0] = False
    man.stop("u")
    man.play("u")
    rd.cmd_t = rd.end_t = time.monotonic() - end_ago
    rd.ok_t = time.monotonic() - ok_ago
    SOAP.clear()
    PENDING.clear()
    return f"http://127.0.0.1:8930/s/{rd.token}"


def aged():                                          # le temps passe : attentes et délais entre essais écoulés
    rd.cmd_t = rd.end_t = time.monotonic() - 60
    rd.retry_t = 0.0
    if rd.back_t:
        rd.back_t -= 60


dl.soap = fake_soap
fresh()
poll(None)
kept = rd.desired and bool(rd.lost_t) and not SOAP
poll("STOPPED", full=False)
check("DLNA : lecteur injoignable puis revenu à l'arrêt : lecture gardée, puis relancée", kept and rd.desired
      and SOAP == ["SetAVTransportURI", "Play"] and PENDING == [True], (kept, rd.desired, SOAP, PENDING, rd.note))
mine = fresh()
poll(None)
poll("PLAYING", mine)                                # il n'a pas vu la coupure et annonce toujours notre adresse
waited = rd.desired and not SOAP
aged()
poll("PLAYING", mine)
check("DLNA : lecteur revenu, toujours sur notre adresse sans la lire : relancé après une attente", waited and rd.desired
      and SOAP == ["SetAVTransportURI", "Play"], (waited, rd.desired, SOAP))
fresh()
poll(None)
poll("PLAYING", full=False)                          # relevé rapide : ce qu'il joue n'est pas encore connu
unknown = rd.desired and not SOAP
poll("PLAYING", "http://192.0.2.9/autre.mp3")
check("DLNA : lecteur revenu sur une autre source : laissée en place, lecture abandonnée", unknown and not rd.desired and not SOAP
      and rd.note == "autre source choisie sur le lecteur", (unknown, rd.desired, SOAP, rd.note))
mine = fresh(ok_ago=2)
poll(None)                                           # un seul relevé manqué, lecteur vu il y a 2 s
missed = rd.desired and not rd.lost_t
poll("STOPPED", mine)
check("DLNA : arrêt depuis le lecteur, un relevé manqué : pas de relance", missed and not rd.desired and not SOAP
      and rd.note == "arrêté depuis le lecteur", (missed, rd.desired, SOAP, rd.note))
mine = fresh()
REFUSE[0] = True
man._relaunch("u", rd.token)                         # relance refusée : le lecteur garde notre ancienne adresse
refused = rd.desired and bool(rd.lost_t) and not rd.relaunch_pending
REFUSE[0] = False
aged()
SOAP.clear()
poll("PLAYING", mine)
aged()
poll("PLAYING", mine)
check("DLNA : relance refusée, lecteur encore sur notre ancienne adresse : nouvel essai, pas un abandon", refused and rd.desired
      and SOAP == ["SetAVTransportURI", "Play"], (refused, rd.desired, SOAP, rd.note))
fresh()
poll(None)
rd.lost_t = time.monotonic() - dl.RETRY_S - 5
poll(None)
check("DLNA : lecteur injoignable depuis plus d'une heure : abandon", not rd.desired and rd.note == "lecteur injoignable",
      (rd.desired, rd.note))
man.stop("u")
rd.desired, rd.relaunch_pending, rd.token = True, True, None   # comme à la découverte d'un lecteur à reprendre
REFUSE[0] = True
man._relaunch("u")                                   # reprise au démarrage du service, refusée une fois
resumed = rd.desired and bool(rd.lost_t)
REFUSE[0] = False
aged()
SOAP.clear()
poll("STOPPED")
check("DLNA : reprise au démarrage refusée une fois : nouvel essai ensuite", resumed and rd.desired
      and SOAP == ["SetAVTransportURI", "Play"], (resumed, rd.desired, SOAP))
fresh()
poll(None)
err = man.set_pref("u", "wav", None)
check("DLNA : format changé pendant l'absence du lecteur : les essais continuent", err == "" and rd.desired and bool(rd.lost_t),
      (err, rd.desired, rd.lost_t))
fresh()
REFUSE[0] = True
gave_up = man.play("u")
check("DLNA : lecture demandée par l'utilisateur et refusée : erreur rendue, pas d'essais sans fin", bool(gave_up) and not rd.desired
      and not rd.lost_t, (gave_up, rd.desired))
REFUSE[0] = False
fresh()
dl.STREAMS["essai"] = type("S", (), {"token": rd.token, "t0": 0.0, "sub": None})()   # envoi pas encore fini :
poll(None)                                           # coupure de courant du lecteur, la connexion ne se ferme pas
lost = bool(rd.lost_t) and rd.desired
del dl.STREAMS["essai"]
aged()
poll("STOPPED")                                      # redémarré en moins d'une minute, l'envoi finit seulement alors
check("DLNA : lecteur redémarré avant la fin de l'envoi : perte notée, lecture relancée", lost and rd.desired
      and SOAP == ["SetAVTransportURI", "Play"], (lost, rd.desired, SOAP, rd.note))
mine = fresh(ok_ago=2, end_ago=30)
poll("PLAYING", mine)
poll(None)                                           # un relevé manqué : l'adresse jouée n'est plus connue
poll("PLAYING", full=False)
check("DLNA : lecteur sur notre adresse, un relevé manqué puis un relevé rapide : lecture gardée", rd.desired and not SOAP,
      (rd.desired, SOAP, rd.note))
mine = fresh(ok_ago=2, end_ago=30)
poll("PLAYING", mine)
poll("PLAYING", None)                                # relevé complet dont GetMediaInfo échoue une fois
poll("PLAYING", full=False)
check("DLNA : lecteur sur notre adresse, GetMediaInfo en échec une fois : lecture gardée", rd.desired and not SOAP,
      (rd.desired, SOAP, rd.note))
fresh()
poll(None)
poll("PLAYING", "http://192.0.2.9/autre.mp3")
man.save = real_save = dl.Manager.save.__get__(man)  # enregistrements simultanés : jamais d'erreur de fichier temporaire
errs, real_warn = [], dl.log.warning
dl.log.warning = lambda *a, **k: errs.append(a)
ths = [threading.Thread(target=real_save) for _ in range(20)]
[t.start() for t in ths]
[t.join() for t in ths]
dl.log.warning, man.save = real_warn, lambda: None
check("DLNA : vingt enregistrements des préférences à la fois : aucun ne se perd", not errs, errs[:2])
fresh()
ST[0] = ""                                           # réponse sans état : ni perdu ni revenu, à ne pas attendre sans fin
man._poll(rd, True)
check("DLNA : réponses sans état de transport : lecteur compté comme perdu", rd.desired and bool(rd.lost_t), (rd.desired, rd.lost_t))
fresh()
rd.desired, rd.relaunch_pending = False, False       # arrêt de l'utilisateur juste avant une relance du service
man.play("u", auto=True)
check("DLNA : relance du service après un arrêt de l'utilisateur : sans effet", not rd.desired and not SOAP, (rd.desired, SOAP))
man3 = dl.Manager()
man3.save = lambda: None
man3.saved = {"uuid:known": {"desired": True, "t": time.time(), "pref": "wav"}}
SEEN, real_opener0, real_thread0 = [], dl.OPENER, threading.Thread


class Later:                                         # fil de reprise : état du lecteur au moment où il est lancé
    def __init__(self, target=None, args=(), **k):
        pass

    def start(self):
        SEEN.extend((x.desired, x.relaunch_pending) for x in man3.r.values())


dl.OPENER = type("O", (), {"open": lambda self, req, timeout=None: self, "__enter__": lambda self: self,
                           "__exit__": lambda self, *a: False, "read": lambda self, n: (
    '<root><device><deviceType>urn:schemas-upnp-org:device:MediaRenderer:1</deviceType><UDN>uuid:known</UDN>'
    '<serviceList><service><serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType>'
    '<controlURL>/avt</controlURL></service></serviceList></device></root>').encode()})()
threading.Thread = Later
try:
    man3._fetch("http://192.0.2.7/d", 1800, "uuid:known")
finally:
    threading.Thread, dl.OPENER = real_thread0, real_opener0
check("DLNA : reprise au démarrage : demandée et en cours dès la découverte du lecteur", SEEN == [(True, True)], SEEN)
dl.soap = soap_ok

# ---- DLNA : réponses sans fin ou au compte-gouttes d'un appareil du réseau
SENT_B = [0]


def endless(conn, cap=64 << 20):                     # corps sans Content-Length, qui ne finit pas
    conn.recv(65536)
    conn.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
    try:
        while SENT_B[0] < cap:
            conn.sendall(b"x" * 65536)
            SENT_B[0] += 65536
    except OSError:
        pass
    conn.close()


def drip(conn, cap_s=15):                            # un octet toutes les 0,5 s : chaque lecture tient dans son délai
    conn.recv(65536)
    try:
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n")
        t0 = time.monotonic()
        while time.monotonic() - t0 < cap_s:
            conn.sendall(b"x")
            time.sleep(0.5)
    except OSError:
        pass
    conn.close()


def one_shot(fn):
    s = socket.create_server(("127.0.0.1", 0))

    def run():
        c, _ = s.accept()
        s.close()
        fn(c)
    threading.Thread(target=run, daemon=True).start()
    return f"http://127.0.0.1:{s.getsockname()[1]}/"


th = threading.Thread(target=dl.send_event, args=(one_shot(endless), "uuid:x", [("a", 1)]), daemon=True)
t0 = time.monotonic()
th.start()
th.join(20)
check("DLNA : réponse sans fin à un événement UPnP : non lue", not th.is_alive() and SENT_B[0] < (16 << 20),
      (th.is_alive(), SENT_B[0], round(time.monotonic() - t0, 1)))
t0 = time.monotonic()
r = attempt(lambda: dl.OPENER.open(dl.urllib.request.Request(one_shot(drip)), timeout=1).read(1 << 18))
check("DLNA : réponse au compte-gouttes : délai global, pas seulement par lecture", time.monotonic() - t0 < 8 and isinstance(r, str),
      (round(time.monotonic() - t0, 1), str(r)[:60]))


def small(conn):
    conn.recv(65536)
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
    conn.close()


def redirect(to, body):
    def fn(conn):
        conn.recv(65536)
        try:
            for c in b"HTTP/1.1 302 Found\r\nLocation: " + to.encode() + b"\r\n\r\n" if body == "slow" else [None]:
                if c is None:
                    conn.sendall(b"HTTP/1.1 302 Found\r\nLocation: " + to.encode() + b"\r\n\r\n")
                else:
                    conn.sendall(bytes([c]))
                    time.sleep(0.03)                 # en-tête en 2 s environ, chaque lecture dans son délai
            while body == "endless" and SENT_B[0] < (64 << 20):
                conn.sendall(b"x" * 65536)
                SENT_B[0] += 65536
        except OSError:
            pass
        conn.close()
    return fn


SENT_B[0] = 0
r = attempt(lambda: dl.OPENER.open(dl.urllib.request.Request(one_shot(redirect(one_shot(small), "endless"))), timeout=5).read(100))
check("DLNA : redirection au corps sans fin : corps non lu, redirection suivie", r == b"ok" and SENT_B[0] < (16 << 20), (r, SENT_B[0]))
t0 = time.monotonic()
r = attempt(lambda: dl.OPENER.open(dl.urllib.request.Request(one_shot(redirect(one_shot(drip), "slow"))), timeout=1).read(1 << 18))
check("DLNA : redirection lente puis réponse au compte-gouttes : un seul délai global pour la chaîne",
      time.monotonic() - t0 < 4.3 and isinstance(r, str), (round(time.monotonic() - t0, 1), str(r)[:60]))

# ---- DLNA : place de recherche rendue quoi qu'il arrive, identifiant annoncé et identifiant décrit comparés
DESC = ('<root><device><deviceType>urn:schemas-upnp-org:device:MediaRenderer:1</deviceType><UDN>%s</UDN>'
        '<friendlyName>Essai</friendlyName><serviceList>'
        '<service><serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType><controlURL>/avt</controlURL></service>'
        '<service><serviceType>urn:schemas-upnp-org:service:ConnectionManager:1</serviceType><controlURL>/cm</controlURL></service>'
        '</serviceList></device></root>')


class FakeOpener:
    def __init__(self, udn):
        self.data = (DESC % udn).encode()

    def open(self, req, timeout=None):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        return self.data


man2, real_opener, real_thread = dl.Manager(), dl.OPENER, threading.Thread
man2.save = lambda: None
HELD = []
dl.soap = lambda svc, action, args, **k: (HELD.append("http://192.0.2.7/d" in man2.fetching), {})[1]


class NoThread:
    def __init__(self, *a, **k):
        pass

    def start(self):
        raise RuntimeError("can't start new thread")


threading.Thread = NoThread
try:
    r = attempt(man2.seen, "http://192.0.2.7/d", "uuid:known::x", 1800, "192.0.2.7")
finally:
    threading.Thread = real_thread
check("DLNA : plus de fil possible : place de recherche rendue", r is None and not man2.fetching, (r, man2.fetching))


class Inline:                                        # recherche faite sur place, pour voir l'état pendant l'appel
    def __init__(self, target=None, args=(), **k):
        self.run = lambda: target(*args)

    def start(self):
        self.run()


threading.Thread = Inline
try:
    dl.OPENER = FakeOpener("uuid:other")
    man2.seen("http://192.0.2.7/d", "uuid:known::x", 1800, "192.0.2.7")
    refused = not man2.r
    dl.OPENER = FakeOpener("uuid:known")
    man2.seen("http://192.0.2.7/d", "uuid:known::x", 1800, "192.0.2.7")
finally:
    threading.Thread, dl.OPENER = real_thread, real_opener
check("DLNA : description d'un autre identifiant que celui annoncé : ignorée", refused and list(man2.r) == ["uuid:known"],
      (refused, list(man2.r)))
check("DLNA : place de recherche gardée pendant la demande des formats, rendue ensuite", HELD == [True] and not man2.fetching,
      (HELD, man2.fetching))
dl.soap = soap_ok
st = dl.Stream.__new__(dl.Stream)
st.total, st.wav_data, st.t = 10 ** 12, 0xFFFFFFFF, {"cont": "wav"}
check("DLNA : WAV de taille « huge » : relance à la fin de la taille de l'en-tête (4 Go)", st.declared() == 0xFFFFFFFF + 44, st.declared())


class NoNet:
    """Interface absente au démarrage, puis présente."""
    tries, followed = 0, 0

    def __init__(self, udn):
        NoNet.tries += 1
        if NoNet.tries < 3:
            raise OSError(19, "No such device")

    def follow(self):
        NoNet.followed += 1


real_ssdp, dl.Ssdp = dl.Ssdp, NoNet
for _ in range(4):
    dl.keep_ssdp()
check("DLNA : sans réseau au démarrage, annonces et découverte reprises ensuite", isinstance(dl.SSDP, NoNet) and NoNet.followed == 1,
      (dl.SSDP, NoNet.tries))
dl.Ssdp, dl.SSDP = real_ssdp, None
JOINED, SENT_S = [], []
ssdp.ip, ssdp._join = "192.0.2.1", JOINED.append
ssdp.notify = SENT_S.append
dl.MANAGER.search_evt.clear()
local_ip, dl.local_ip_for = dl.local_ip_for, lambda peer: "192.0.2.9"
ssdp.follow()
ssdp.follow()
dl.local_ip_for = local_ip
check("DLNA : adresse du Pi changée : écoute, annonce et recherche une seule fois",
      JOINED == ["192.0.2.9"] and SENT_S == ["ssdp:alive"] and dl.MANAGER.search_evt.is_set(), (JOINED, SENT_S))

# ---- surfaces MIDI : deux commandes bougées ensemble ne font pas un CC de 14 bits
cc = lambda ch, n, v: (0xB0, ch, n, v)               # noqa: E731
md.CTL, md.MIDX = {("cc", 0, 0): {"ch": 0}, ("cc", 0, 32): {"ch": 0}, ("cc", -1, 49): {"ch": -1}}, {}
md.HI14.clear()
two = [cc(0, 0, 100), cc(0, 32, 127), cc(5, 17, 3), cc(5, 49, 9)]
check("MIDI : curseur et bouton S du nanoKONTROL2 ensemble : deux messages", md.pair14(two) == two and not md.HI14, md.pair14(two))
check("MIDI : vrai CC de 14 bits reconnu", md.pair14([cc(1, 7, 64), cc(1, 39, 5), cc(1, 39, 6)])
      == [("cc14", 1, 7, 64 << 7 | 5), ("cc14", 1, 7, 64 << 7 | 6)])
p = md.Parser()
p.feed(b"\xf0" + b"\x01" * 100000)
check("MIDI : SysEx sans fin abandonné, messages suivants lus", not p.sysex and p.feed(b"\xb0\x07\x40") == [(0xB0, 0, 7, 0x40)], p.sysex)

# ---------------------------------------------------------------- page web : états abîmés, réglages, connexions
import audiopitx_hardware as hw                      # noqa: E402
import audiopitx_web as web                          # noqa: E402

# Même fichier écrit par plusieurs demandes au même instant : aucune erreur, jamais de fichier vide ou coupé
for name, write in (("page web", web.write_atomic), ("mises à jour", up._write)):
    shared, texts, seen = f"{T}/partage", {c * 5000 for c in "abcdefgh"}, []

    def many(i):
        for _ in range(25):
            write(shared, "abcdefgh"[i] * 5000)
            if os.name != "nt":                      # Windows refuse de remplacer un fichier en cours de lecture
                with open(shared, encoding="utf-8") as f:
                    seen.append(f.read())
    errs = together(8, many)
    with open(shared, encoding="utf-8") as f:
        seen.append(f.read())
    check(f"{name} : écritures simultanées du même fichier", not errs and set(seen) <= texts,
          (errs[:2], sorted({len(x) for x in seen})))

now_ = time.time()
STATES = {"imbriqué trop profond": "[" * 100000, "entier démesuré": '{"t": 1' + "0" * 400 + "}", "vide": "", "liste": "[1]",
          "daté NaN": '{"t": NaN}', "daté du futur": '{"t": 1e300}', "tronqué": '{"t": 12'}
path = f"{T}/etat.json"
got = {}
for name, txt in STATES.items():
    with open(path, "w") as f:
        f.write(txt)
    got[name] = attempt(web.read_state, path, 4)
check("état abîmé d'un service : pris pour absent, la page répond", all(v is None for v in got.values()), got)
with open(path, "w") as f:
    f.write('{"t": %f, "a": NaN, "b": [1e999, 2.5]}' % now_)
st = web.read_state(path, 60)
check("NaN et infini d'un état : null, le navigateur lit la réponse", st and st["a"] is None and st["b"] == [None, 2.5], st)
pl.read_from_plugin = lambda p: ('{"t": %f, "text": "x", "data": {"a": NaN, "b": 1}}' % now_).encode()
st = attempt(pl.read_status, "demo")
check("NaN dans l'état d'un plugin : null", isinstance(st, dict) and st["data"] == {"a": None, "b": 1} and not st["stale"], st)

path = f"{T}/reglages"
with open(path, "w", encoding="utf-8", newline="\n") as f:
    f.write("# note\nDLNA_NAME=avant\u2028après\nDLNA_ENABLED=1")
web.write_conf({"DLNA_ENABLED": "0", "DLNA_SERVER": "1"}, path)
check("réglages : ligne contenant un séparateur Unicode gardée entière",
      open(path, encoding="utf-8").read() == "# note\nDLNA_NAME=avant\u2028après\nDLNA_ENABLED=0\nDLNA_SERVER=1\n", open(path, encoding="utf-8").read())

SOUND = "dtparam=i2s=on\n" + hw.BEGIN + "\n[all]\ndtoverlay=gpio-ir,gpio_pin=27\n%sdtoverlay=i2s-adc-slave\ngpu_mem=16\n"
for name, mid in (("sans fin de bloc", ""), ("bloc entier", hw.END + "\n")):
    with open(f"{T}/config.txt", "w", newline="\n") as f:
        f.write(SOUND % mid)
    hw._write_block([])
    txt = open(f"{T}/config.txt").read()
    check(f"config.txt, {name} : seules les lignes du plugin ôtées", txt == "dtparam=i2s=on\ndtoverlay=i2s-adc-slave\ngpu_mem=16\n", txt)

srv = web.Server(("127.0.0.1", 0), web.H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
with socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=5) as c:
    inner = b"POST /api/inconnue HTTP/1.1\r\nHost: 127.0.0.1\r\nX-AudioPiTx: 1\r\nContent-Length: 2\r\n\r\n{}"
    c.sendall(b"POST /api/inconnue HTTP/1.1\r\nHost: 127.0.0.1\r\nX-AudioPiTx: 1\r\nTransfer-Encoding: chunked\r\n\r\n" + inner)
    raw = b""
    try:
        while True:
            buf = c.recv(65536)
            if not buf:
                break
            raw += buf
    except OSError:
        pass
check("page web : corps par morceaux refusé, jamais pris pour une autre requête", raw.count(b"HTTP/1.1 ") == 1 and b" 411 " in raw, raw[:300])

# un seul appareil ne prend pas toutes les connexions de la page (défaut vu à la relecture : 200 connexions lentes d'un
# client la bloquaient pour tous) ; ses places lui reviennent quand il ferme
def alive(c):
    try:
        c.sendall(b"GET /api/inconnue HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        c.settimeout(5)
        return c.recv(64).startswith(b"HTTP/1.1")
    except OSError:
        return False

srv.UNCOUNTED, srv.MAX_PER_ADDR = set(), 6
slow = [socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=5) for _ in range(6)]
time.sleep(0.3)
with socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=5) as c:
    over = alive(c)
check("page web : au-delà de sa part, une adresse est refusée", not over and srv.per_addr.get("127.0.0.1") == 6, (over, srv.per_addr))
srv.UNCOUNTED = {"127.0.0.1"}
with socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=5) as c:
    check("page web : … les autres adresses sont toujours servies", alive(c))
srv.UNCOUNTED = set()
for c in slow:
    c.close()
for _ in range(50):
    if not srv.per_addr:
        break
    time.sleep(0.1)
with socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=5) as c:
    check("page web : places rendues à la fermeture", alive(c) and not srv.per_addr.get("127.0.0.1", 0) > 1, srv.per_addr)
check("page web : nom en « .box » seul refusé (domaine public), « .fritz.box » admis",
      not web.host_allowed(os.uname().nodename + ".box") and web.host_allowed(os.uname().nodename + ".fritz.box")
      and web.host_allowed(os.uname().nodename + ".local"))
srv.shutdown()

# ---------------------------------------------------------------- chien de garde de systemd
class NotifySock:
    """Fausse adresse de systemd : note les envois ; occupée (« busy ») : refuse."""
    AF_UNIX, SOCK_DGRAM, sent, busy = 1, 2, [], False

    def __init__(self, *a):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def setblocking(self, on):
        assert not on

    def sendto(self, msg, addr):
        if NotifySock.busy:
            raise BlockingIOError
        NotifySock.sent.append((msg, addr))


def watchdog_with(**env):
    os.environ.update(env)
    m = load("wd_essai", os.path.join(ROOT, "engine", "audiopitx_watchdog.py"))
    for k in env:
        os.environ.pop(k, None)
    clock = [100.0]
    m.time = type("T", (), {"monotonic": staticmethod(lambda: clock[0])})
    m.socket = type("S", (), {"socket": NotifySock, "AF_UNIX": 1, "SOCK_DGRAM": 2})
    return m, clock


m, clock = watchdog_with(NOTIFY_SOCKET="@essai", WATCHDOG_USEC="40000000", WATCHDOG_PID=str(os.getpid()))
check("chien de garde : adresse de systemd retirée pour les programmes lancés", "NOTIFY_SOCKET" not in os.environ and m.EVERY == 10)
for _ in range(100):                                 # 50 s
    m.ping()
    clock[0] += 0.5
check("chien de garde : un signe par quart de délai", NotifySock.sent == [(b"WATCHDOG=1", "\0essai")] * 5, NotifySock.sent)
NotifySock.sent.clear()
NotifySock.busy = True
r = attempt(m.ping)
NotifySock.busy = False
clock[0] += 1
m.ping()
check("chien de garde : systemd occupé : nouvel essai une seconde après, sans erreur", r is None and len(NotifySock.sent) == 1, r)
NotifySock.sent.clear()
for env in ({}, {"NOTIFY_SOCKET": "/x"}, {"NOTIFY_SOCKET": "/x", "WATCHDOG_USEC": "40000000", "WATCHDOG_PID": "1"},
            {"NOTIFY_SOCKET": "x", "WATCHDOG_USEC": "abc"}):
    watchdog_with(**env)[0].ping()
check("chien de garde : sans effet hors de systemd, sans délai, ou pour un autre programme", not NotifySock.sent, NotifySock.sent)


def text(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


SRC = {"engine": ("engine", "audiopitx_engine.c"), "vban": ("vban", "audiopitx_vban.c"), "web": ("web", "audiopitx_web.py"),
       "wifi": ("web", "audiopitx_wifi.py"), "dlna": ("dlna", "audiopitx_dlna.py"), "sendspin": ("sendspin", "audiopitx_sendspin.py"),
       "snapcast": ("snapcast", "audiopitx_snapcast.py"), "airplay": ("airplay", "audiopitx_airplay.py")}
bad = [n for n, p in SRC.items() if ("WatchdogSec=" in text(f"audiopitx-{n}.service")) != ("wd_ping(" in text(*p) or "atchdog.ping" in text(*p))]
check("chien de garde : chaque service surveillé donne un signe de vie", not bad, bad)
inst = text("install.sh").replace("\\\n", " ").split("\n")
bad = [d for d in ("sendspin", "web", "dlna", "snapcast", "airplay")
       if not any("audiopitx_watchdog.py" in line and line.rstrip().endswith(f"/opt/audiopitx-{d}/") for line in inst)]
check("chien de garde : installé à côté de chaque service", not bad, bad)

# ---------------------------------------------------------------- signal d'arrêt reçu pendant une attente
STORM = """
import os, signal, sys, threading
sys.path[:0] = sys.argv[1].split(":")
import %s as m
name, (rd, wr) = "%s", os.pipe()                 # tube, sans verrou que l'arrêt pourrait laisser pris
signal.signal(signal.SIGTERM, m.%s)
def killer():
    while True:
        os.read(rd, 1); os.kill(os.getpid(), signal.SIGTERM)
threading.Thread(target=killer, daemon=True).start()
def wait(ev):                                             # à part : voir listen() de l'enregistreur
    os.write(wr, b"x")
    while not ev.is_set():
        ev.wait(0)
for i in range(1500):
    ev = type(getattr(m, name))()
    setattr(m, name, ev)
    try:
        wait(ev)
    except SystemExit:
        while not ev.is_set():
            pass
print("fini")
"""
for mod, d, ev, fn in (("audiopitx_plugin", "plugins/sdk", "stopping", "_on_term"), ("audiopitx_dlna", "dlna", "STOP", "on_stop"),
                       ("audiopitx_snapcast", "snapcast", "STOP", "on_stop"),
                       ("audiopitx_airplay", "airplay", "STOP", "on_stop")):
    try:
        r = subprocess.run([sys.executable, "-c", STORM % (mod, ev, fn), f"{ROOT}/{d}:{ROOT}/engine"], capture_output=True,
                           text=True, timeout=40)           # au-delà : SIGKILL (bloqué, il ignore SIGTERM)
        out = r.stdout.strip() or r.stderr
    except subprocess.TimeoutExpired:
        out = "bloqué"
    check(f"{mod} : arrêt demandé 1500 fois pendant une attente, jamais bloqué", out == "fini", out)

print("Robustesse : " + (f"{BAD} échec(s)" if BAD else "tout est bon"))
sys.exit(1 if BAD else 0)
