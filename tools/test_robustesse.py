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

# ---------------------------------------------------------------- plugins
wh = load("wh", os.path.join(ROOT, "plugins", "signal-webhook", "main.py"))
wh.URL_ON = "adresse-sans-http"
r = attempt(wh.call, "on", -20.0)
check("signal-webhook : adresse sans http:// notée, plugin vivant", r is None and "échec" in wh.last_call, r)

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


def slow_fetch(location, max_age):                   # lecteur lent à répondre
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
check("DLNA : durée d'annonce bornée", all(60 <= a <= 86400 for _, a in fetched), fetched[:3])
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
                       ("audiopitx_snapcast", "snapcast", "STOP", "on_stop")):
    try:
        r = subprocess.run([sys.executable, "-c", STORM % (mod, ev, fn), f"{ROOT}/{d}:{ROOT}/engine"], capture_output=True,
                           text=True, timeout=40)           # au-delà : SIGKILL (bloqué, il ignore SIGTERM)
        out = r.stdout.strip() or r.stderr
    except subprocess.TimeoutExpired:
        out = "bloqué"
    check(f"{mod} : arrêt demandé 1500 fois pendant une attente, jamais bloqué", out == "fini", out)

print("Robustesse : " + (f"{BAD} échec(s)" if BAD else "tout est bon"))
sys.exit(1 if BAD else 0)
