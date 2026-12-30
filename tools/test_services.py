#!/usr/bin/env python3
"""Plugins et flux (DLNA, Snapcast, Sendspin, AirPlay) lancés pour de vrai, avec un faux moteur audio, sans matériel ni root.

Un faux moteur écrit le flux audio commun en temps réel (contenu connu, trame par trame) et ses niveaux ; la vraie page
web tourne sur la fausse arborescence de tools/test_api.py. Chaque plugin est lancé comme par systemd, puis :
- il publie son état, reçoit toutes ses actions, encaisse un moteur arrêté, relancé à une autre fréquence, et un flux
  commun illisible, sans erreur Python ;
- sa page web répond, refuse les requêtes d'un autre site et encaisse des requêtes abîmées ;
- il s'arrête proprement (SIGTERM) ;
- relancé avec des fichiers enregistrés abîmés (coupure de courant), il démarre quand même.
Le son enregistré par l'Enregistreur, envoyé à un lecteur DLNA, à un serveur Snapcast, à Sendspin et à une
enceinte AirPlay est comparé à
celui du moteur, au bit près. Rien ne sort de la machine : adresses 127.0.0.1, commandes système remplacées par des
leurres, pas d'annonce SSDP, WLED et webhook vers 127.0.0.1.

Usage : python3 tools/test_services.py [-v] [NOM...]     (NOM : un plugin, dlna, snapcast, sendspin, airplay ou fichiers ;
        rien : tout)
Linux. Un plugin dont un module manque (numpy, discord) est sauté, et le test le dit."""
import json, mmap, os, random, re, shutil, signal, socket, struct, subprocess, sys, threading, time
import wave
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "engine"), os.path.join(ROOT, "dlna")]
import audiopitx_bus as bus  # noqa: E402
import test_api  # noqa: E402

VERBOSE = "-v" in sys.argv[1:]
ONLY = [a for a in sys.argv[1:] if not a.startswith("-")]
CAP, GUARD = 1 << 16, 1 << 13
FAILS, SKIPPED, LOCK = [], [], threading.Lock()


def check(name, ok, detail=""):
    with LOCK:
        if VERBOSE or not ok:
            print(f"{name:<78} {'OK' if ok else 'ÉCHEC'}{'  ' + str(detail)[-1500:] if not ok else ''}", flush=True)
        if not ok:
            FAILS.append(name)
    return ok


def wait_for(pred, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        r = pred()
        if r:
            return r
        time.sleep(0.05)
    return pred()


# ---------------------------------------------------------------- faux moteur audio

def make_ring():
    """Un tour de l'anneau : trames toutes différentes (24 bits utiles), assez fortes pour compter comme du son."""
    rnd, out = random.Random(7), bytearray()
    for i in range(CAP):
        v = (i * 97 & 0x3FFFFF) - 0x200000                   # rampe : -12 dBFS crête, position reconnaissable
        out += struct.pack("<ii", v * 256, (rnd.getrandbits(22) - 0x200000) * 256)
    return bytes(out)


RING = make_ring()
RING24 = bus.to_s24(RING)


def find_pcm24(pcm):
    """(position dans l'anneau, True si tout pcm suit l'anneau au bit près) d'un PCM 24 bits stéréo."""
    head, at = pcm[:48], -1
    two = RING24 + RING24[:48]
    while True:
        at = two.find(head, at + 1)
        if at < 0:
            return None, False
        if at % 6 == 0:
            break
    n = len(pcm) // 6 * 6
    want = (RING24[at:] + RING24 * (n // len(RING24) + 1))[:n]
    return at // 6, want == pcm[:n]


class Engine:
    """Écrit l'en-tête du flux commun en temps réel ; le contenu de l'anneau est écrit une fois pour toutes."""

    def __init__(self, run, shm):
        self.path, self.level = os.path.join(run, "audio"), os.path.join(shm, "audiopitx-level")
        with open(os.path.join(HERE, "page", "services.json"), encoding="utf-8") as f:
            self.lv = json.load(f)["level"]
        self.stop_ev, self.th, self.mm = threading.Event(), None, None

    def start(self, rate):
        size = bus.HDR + CAP * 8
        with open(self.path + ".tmp", "w+b") as f:
            f.truncate(size)
            self.mm = mmap.mmap(f.fileno(), size)
        struct.pack_into("<8sIIIIIIII", self.mm, 0, bus.MAGIC, 1, bus.HDR, rate, 2, 4, 24, CAP, GUARD)
        self.mm[bus.HDR:] = RING
        self.rate, self.seq, self.t0 = rate, 0, time.monotonic()
        self.update(0, bus.RUNNING)
        os.replace(self.path + ".tmp", self.path)
        self.stop_ev.clear()
        self.th = threading.Thread(target=self.run, daemon=True)
        self.th.start()

    def update(self, wpos, state):
        now = time.monotonic_ns()
        struct.pack_into("<I", self.mm, 40, self.seq + 1)
        struct.pack_into("<IqqIIII", self.mm, 44, wpos & bus.M32, now, now, state, 0, 0, os.getpid())
        self.seq += 2
        struct.pack_into("<I", self.mm, 40, self.seq)

    def run(self):
        last = 0.0
        while not self.stop_ev.wait(0.005):
            now = time.monotonic()
            self.update(int((now - self.t0) * self.rate), bus.RUNNING)
            if now - last >= 0.1:
                last = now
                loud = [[-12.0, -15.0, 0], [-12.0, -15.0, 0]]
                self.lv.update({"t": time.time(), "rate": self.rate, "stall": 0, "in": loud, "out": loud})
                with open(self.level + ".tmp", "w") as f:
                    json.dump(self.lv, f)
                os.replace(self.level + ".tmp", self.level)

    def stop(self, unlink=True):
        self.stop_ev.set()
        self.th.join()
        self.update(int((time.monotonic() - self.t0) * self.rate), bus.STOPPED)
        if unlink:
            os.unlink(self.path)


class Hits:
    """Petit serveur HTTP qui note ce qu'il reçoit (webhook, démon ZeroTier)."""

    def __init__(self):
        self.got = got = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                n = int(self.headers.get("Content-Length") or 0)
                got.append((self.command, self.path, self.rfile.read(n)))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"[]" if self.path == "/network" else b"{}")
            do_POST = do_DELETE = do_GET
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


# ---------------------------------------------------------------- programmes lancés

class Proc:
    def __init__(self, name, cmd, env, cwd):
        self.name, self.logf = name, os.path.join(cwd, "journal.log")
        self.out = open(self.logf, "wb")
        self.beats = None
        if name in ("dlna", "snapcast", "sendspin", "airplay"):     # chien de garde, comme avec WatchdogSec=4 : un signe par seconde
            path = os.path.join(cwd, "notify")
            self.beats = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            self.beats.bind(path)
            self.beats.setblocking(False)
            env = dict(env, NOTIFY_SOCKET=path, WATCHDOG_USEC="4000000")
        self.p = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=self.out, stderr=subprocess.STDOUT)

    def log(self):
        with open(self.logf, encoding="utf-8", errors="replace") as f:
            return f.read()

    def alive(self):
        return self.p.poll() is None

    def end(self):
        """Arrêt comme systemd ; vérifie qu'il est rapide, propre, et le journal sans erreur Python."""
        was = self.alive()
        check(f"{self.name} : en marche jusqu'au bout", was, self.log())
        if self.beats:
            got = []
            try:
                while True:
                    got.append(self.beats.recv(100))
            except BlockingIOError:
                pass
            self.beats.close()
            check(f"{self.name} : signe de vie au chien de garde", len(got) >= 2 and set(got) == {b"WATCHDOG=1"}, got[:5])
        if was:
            self.p.send_signal(signal.SIGTERM)
            try:
                code = self.p.wait(8)
            except subprocess.TimeoutExpired:
                self.p.kill()
                code = "pas arrêté en 8 s"
            check(f"{self.name} : arrêt propre", code in (0, -signal.SIGTERM), f"{code}\n{self.log()}")
        self.out.close()
        check(f"{self.name} : aucune erreur Python au journal", "Traceback" not in self.log(), self.log())


class Bench:
    def __init__(self):
        self.T = T = test_api.make_tree()
        self.run, self.shm = os.path.join(T, "run/audiopitx"), os.path.join(T, "shm")
        for c in ("flac", "sh", "env", "ip"):                # vrais programmes utiles ; le reste : leurres seulement
            p = shutil.which(c)
            if p and not os.path.lexists(os.path.join(T, "bin", c)):
                os.symlink(p, os.path.join(T, "bin", c))
        self.eng = Engine(self.run, self.shm)
        self.eng.start(48000)
        import test_page                                      # traitements en service dans le réglage du son
        test_page.enable_dsp(os.path.join(T, "etc/default/audiopitx-eq"))
        self.web = test_api.Page(T)
        self.hits, self.zt = Hits(), Hits()

    def env(self, name, **extra):
        d = os.path.join(self.T, "p", name)
        os.makedirs(os.path.join(d, "state"))
        os.makedirs(os.path.join(d, "run"))
        env = {"PATH": os.path.join(self.T, "bin"), "LANG": "C.UTF-8", "HOME": d, "PYTHONDONTWRITEBYTECODE": "1",
               "PYTHONUNBUFFERED": "1", "STATE_DIRECTORY": os.path.join(d, "state"), "RUNTIME_DIRECTORY": os.path.join(d, "run"),
               "PYTHONPATH": os.pathsep.join(os.path.join(ROOT, x) for x in ("plugins/sdk", "engine")),
               "AUDIOPITX_SHM": self.shm, "AUDIOPITX_BUS": self.eng.path, "AUDIOPITX_RUN": self.run,
               "AUDIOPITX_API": f"http://127.0.0.1:{self.web.port}", "AUDIOPITX_CONF": f"{self.T}/etc/default/audiopitx-emitter",
               "AUDIOPITX_USB_STATE": os.path.join(self.run, "usb.json"), "AUDIOPITX_USB_MOUNT": f"{self.T}/media/audiopitx/usb"}
        env.update({k: str(v) for k, v in extra.items()})
        return d, env


# ---------------------------------------------------------------- plugins

# Réglages d'essai : ni réseau, ni matériel. Modules nécessaires : absents, le plugin est sauté.
SETTINGS = {"recorder": {"MODE": "manual", "FORMAT": "wav", "MIN_FREE_MB": 10},
            "midi": {"DEVICE": "contrôleur-inexistant"},
            "ir": {"RX_GPIO": "off", "IR_TX_DEVICE": "/nonexistent", "MQTT_HOST": ""},
            "wled": {"DEST": "targets", "TARGETS": "127.0.0.1"},
            "discord": {"TOKEN": ""}, "bluetooth": {"DEVICE": ""}}
MODULES = {"analyzer": "numpy", "autoeq": "numpy", "wled": "numpy", "discord": "discord"}
NASTY = [b"", b"{", b"[]", b"null", b'"x"', b"1e999", b"[" * 20000, b'{"action":[]}', b'{"action":{"a":1}}', b'{"cmd":[]}',
         b'{"action":"send","device":1,"key":[]}', b'{"action":"import","data":{"devices":[[]],"power":[1]}}',
         b'{"action":"set_auto","on":{"a":1},"off":5}', b'{"action":"assign","key":5,"fn":[]}', b'{"action":"learn","fn":{}}',
         b'{"action":"read","prog":"x"}', b'{"action":"mode","fn":"gain","mode":{}}', b'{"action":"profile","id":[]}',
         b'{"action":"set_key","device":{},"key":[1]}', b"\xff\xfe\x00", b'{"a":"\\ud800"}']


def http(port, method, path, body=None, headers=None, timeout=10):
    c = HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request(method, path, body, headers or {})
        r = c.getresponse()
        return r.status, r.read()
    except (OSError, HTTPException) as e:
        return 0, repr(e).encode()
    finally:
        c.close()


def web_page(name, port, header):
    st, b = http(port, "GET", "/")
    check(f"{name} : page web", st == 200 and b"<" in b, f"{st} {b[:200]}")
    check(f"{name} : page web : adresse inconnue refusée", http(port, "GET", "/nulle/part")[0] in (400, 404))
    check(f"{name} : page web : nom d'hôte étranger refusé", http(port, "GET", "/", headers={"Host": "pirate.example"})[0] == 421)
    paths = {"ir": ["/api/config", "/api/send", "/api/learn", "/api/sequence", "/api/auto"], "midi": ["/api/cmd"],
             "analyzer": ["/api/cmd"]}.get(name, [])
    for p in paths:
        st, b = http(port, "POST", p, b"{}")
        check(f"{name} : POST {p} venu d'un autre site refusé", st == 403, f"{st} {b[:200]}")
        for body in NASTY:
            st, b = http(port, "POST", p, body, {header: "1", "Content-Type": "application/json"})
            check(f"{name} : POST {p} {body[:30]!r} : une réponse", st != 0 and st < 500, f"{st} {b[:200]}")
        st, b = http(port, "POST", p, b"{}", {header: "1", "Content-Length": "-5"})
        check(f"{name} : POST {p}, longueur négative : une réponse", st != 0 and st < 500, f"{st} {b[:200]}")


def plugin(b, pid, restarted):
    with open(os.path.join(ROOT, "plugins", pid, "plugin.json"), encoding="utf-8") as f:
        man = json.load(f)
    if pid in MODULES and subprocess.run([sys.executable, "-c", "import " + MODULES[pid]], capture_output=True).returncode:
        SKIPPED.append(f"{pid} (module {MODULES[pid]} absent)")
        return
    port = test_api.free_port()
    extra = {s["key"]: s["default"] for s in man.get("settings", []) if s.get("default") is not None}
    extra.update(SETTINGS.get(pid, {}), AUDIOPITX_PLUGIN_ID=pid, AUDIOPITX_PLUGIN_DIR=os.path.join(ROOT, "plugins", pid),
                 AUDIOPITX_ZT_TOKEN="jetondessai", AUDIOPITX_ZT_PORT=b.zt.port)
    if man.get("web_port"):
        extra[man["web_port"]] = port
    if pid == "signal-webhook":
        extra.update(URL_ON=f"http://127.0.0.1:{b.hits.port}/on", URL_OFF="sans-http")
    d, env = b.env(pid, **extra)
    p = Proc(pid, [sys.executable, os.path.join(ROOT, "plugins", pid, "main.py")], env, d)
    stf, cmdf = os.path.join(d, "run", "status.json"), os.path.join(d, "run", "cmd")

    def status(since=0.0):
        try:
            with open(stf, encoding="utf-8") as f:
                s = json.load(f)
            return s if s["t"] > since else None
        except (OSError, ValueError):
            return None

    def act(a):
        with open(cmdf + ".t", "w") as f:                      # d'un coup, comme la page
            f.write(a)
        os.replace(cmdf + ".t", cmdf)
        return wait_for(lambda: not os.path.exists(cmdf) or not p.alive(), 8)
    s = wait_for(lambda: status() or not p.alive(), 25)
    if check(f"{pid} : état publié", isinstance(s, dict) and s.get("text"), p.log()):
        if man.get("web_port"):
            wait_for(lambda: http(port, "GET", "/")[0], 10)
            web_page(pid, port, {"ir": "X-IR", "midi": "X-Midi", "analyzer": "X-Analyzer"}.get(pid, "X"))
        if pid == "recorder":
            recorder(p, d, act)
        ids = [x["id"] for x in man.get("actions", [])]
        for a in ids and [*ids, "action-inconnue", "é" * 300]:     # sans action : le plugin ne lit pas de commande
            check(f"{pid} : action « {a[:20]} » lue", act(a) and p.alive(), p.log())
        if pid == "signal-webhook":
            check("signal-webhook : appel reçu", wait_for(lambda: any(h[1] == "/on" for h in b.hits.got), 5), b.hits.got)
        restarted.wait(60)                                     # moteur arrêté, abîmé, puis relancé à 96 kHz
        t = time.time()
        check(f"{pid} : toujours là, état publié, après la panne du moteur", wait_for(lambda: status(t + 0.1), 15), p.log())
    p.end()


def broken_state(b, restarted):
    """Chaque plugin qui garde un fichier, relancé avec ce fichier abîmé de deux façons."""
    cases = {"octets quelconques": bytes(range(256)) * 4,
             "autre forme": b'{"a": 5, "presets": 5, "devices": {"x": 1}, "map": [5], "joined": 5, "t": "x", "power": 3, "auto": []}'}
    for pid in sorted(os.listdir(os.path.join(ROOT, "plugins"))):
        main = os.path.join(ROOT, "plugins", pid, "main.py")
        if not os.path.isfile(main) or pid in MODULES:
            continue
        with open(main, encoding="utf-8") as f:
            files = set(re.findall(r'STATE_DIR, "([\w-]+\.json)"', f.read()))
        running = []
        for i, (how, data) in enumerate(cases.items() if files else ()):
            d, env = b.env(f"abime{i}-{pid}", AUDIOPITX_PLUGIN_ID=pid, AUDIOPITX_PLUGIN_DIR=os.path.dirname(main),
                           WEB_PORT=test_api.free_port(), AUDIOPITX_ZT_TOKEN="jetondessai", AUDIOPITX_ZT_PORT=b.zt.port,
                           **SETTINGS.get(pid, {}))
            for name in files:
                with open(os.path.join(d, "state", name), "wb") as f:
                    f.write(data)
            running.append((Proc(f"{pid}, fichiers abîmés ({how})", [sys.executable, main], env, d), d))
        for p, d in running:
            check(f"{p.name} : démarre", wait_for(lambda: os.path.exists(os.path.join(d, "run", "status.json")) or not p.alive(), 25))
        time.sleep(1.5 if running else 0)
        for p, _ in running:
            p.end()


def recorder(p, d, act):
    act("start")
    time.sleep(3)
    act("stop")
    time.sleep(1)
    wavs = [os.path.join(r, n) for r, _, ns in os.walk(os.path.join(d, "state")) for n in ns if n.endswith(".wav")]
    if not check("recorder : un fichier enregistré", len(wavs) == 1, f"{wavs} {p.log()}"):
        return
    with wave.open(wavs[0]) as w:
        fmt, pcm = (w.getframerate(), w.getnchannels(), w.getsampwidth()), w.readframes(w.getnframes())
    pos, same = find_pcm24(pcm)
    where = ""
    if pos is not None and not same:                       # première différence : silence (son sauté), ou autre son
        want = RING24[pos * 6:] + RING24 * (len(pcm) // len(RING24) + 1)
        i = next(k for k in range(0, len(pcm), 6) if pcm[k:k + 6] != want[k:k + 6])
        zeros = len(pcm[i:]) - len(pcm[i:].lstrip(b"\0"))
        where = f", différent à {i // 6}, {zeros // 6} trames de silence, puis position {find_pcm24(pcm[i + (zeros + 5) // 6 * 6:])}"
    check("recorder : son au bit près, sans trou", fmt == (48000, 2, 3) and len(pcm) > 48000 * 6 and same,
          f"{fmt} {len(pcm) // 6} trames, position {pos}{where} {p.log()}")


# ---------------------------------------------------------------- DLNA : faux lecteur UPnP

DESC = """<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device>
<deviceType>urn:schemas-upnp-org:device:MediaRenderer:1</deviceType><friendlyName>Lecteur d'essai</friendlyName>
<manufacturer>x</manufacturer><modelName>y</modelName><UDN>uuid:lecteur-essai</UDN><serviceList>%s</serviceList>
</device></root>""" % "".join(
    f"<service><serviceType>urn:schemas-upnp-org:service:{s}:1</serviceType><serviceId>urn:upnp-org:serviceId:{s}</serviceId>"
    f"<SCPDURL>/x.xml</SCPDURL><controlURL>/ctl/{s}</controlURL><eventSubURL>/evt</eventSubURL></service>"
    for s in ("AVTransport", "RenderingControl", "ConnectionManager"))
# lance le vrai service sans annonce sur le réseau (SSDP), avec un lecteur « découvert » sur cette machine
DLNA_RUN = """import sys, threading, time
sys.path[:0] = [%r, %r]
import audiopitx_dlna as d
class NoSsdp:
    def __init__(self, *a): raise OSError("pas d'annonce pendant l'essai")
d.Ssdp = NoSsdp
def seen():
    while d.MANAGER is None: time.sleep(0.05)
    d.MANAGER.seen(%r, "uuid:lecteur-essai::urn:schemas-upnp-org:device:MediaRenderer:1", 1800, "127.0.0.1")
threading.Thread(target=seen, daemon=True).start()
d.main()
"""


def dlna_xml():
    """Lecture du XML par le service lui-même : entités refusées (tools/test_securite.py)."""
    import audiopitx_dlna
    return audiopitx_dlna.parse_xml


class Renderer:
    def __init__(self):
        self.uri, self.state, self.calls, me = "", "STOPPED", [], self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def out(self, code, txt):
                self.send_response(code)
                self.send_header("Content-Length", str(len(txt.encode())))
                self.end_headers()
                self.wfile.write(txt.encode())

            def do_GET(self):
                self.out(200, DESC)

            def do_POST(self):
                root = dlna_xml()(self.rfile.read(int(self.headers["Content-Length"])))
                a = next(iter(next(iter(root))))
                name, args = a.tag.split("}")[-1], {c.tag: c.text or "" for c in a}
                me.calls.append(name)
                r = {}
                if name == "SetAVTransportURI":
                    me.uri = args["CurrentURI"]
                elif name in ("Play", "Stop"):
                    me.state = "PLAYING" if name == "Play" else "STOPPED"
                elif name == "GetTransportInfo":
                    r = {"CurrentTransportState": me.state}
                elif name == "GetMediaInfo":
                    r = {"CurrentURI": me.uri}
                elif name == "GetVolume":
                    r = {"CurrentVolume": "30"}
                elif name == "GetProtocolInfo":
                    r = {"Source": "", "Sink": "http-get:*:audio/wav:*,http-get:*:audio/x-wav:*,http-get:*:audio/L16:*"}
                ns = a.tag.split("}")[0][1:]
                self.out(200, '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
                              f'<u:{name}Response xmlns:u="{ns}">' + "".join(f"<{k}>{v}</{k}>" for k, v in r.items())
                              + f"</u:{name}Response></s:Body></s:Envelope>")
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/desc.xml"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


def dlna(b, restarted):
    ren, port = Renderer(), test_api.free_port()
    conf = os.path.join(b.T, "etc/default/dlna-essai")
    with open(conf, "w") as f:
        f.write(f"DLNA_ENABLED=1\nDLNA_NAME=Essai\nDLNA_SERVER=0\nDLNA_PROFILE=wav\nDLNA_LENGTH=none\nDLNA_PORT={port}\n")
    d, env = b.env("dlna", AUDIOPITX_DLNA_CONF=conf)
    p = Proc("dlna", [sys.executable, "-c", DLNA_RUN % (os.path.join(ROOT, "engine"), os.path.join(ROOT, "dlna"), ren.url)], env, d)

    def status():
        try:
            with open(os.path.join(b.shm, "audiopitx-dlna.json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def cmd(**k):
        return http(port, "POST", "/local/cmd", json.dumps(k).encode())
    seen = wait_for(lambda: status().get("renderers"), 20)
    if check("dlna : lecteur vu", seen and seen[0].get("name") == "Lecteur d'essai", f"{seen} {p.log()}"):
        udn = seen[0]["udn"]
        st, body = cmd(action="play", udn=udn, profile="wav", length="none")
        check("dlna : lecture lancée", st == 200 and ren.state == "PLAYING", f"{st} {body} {ren.calls}")
        m = re.match(r"http://[^/:]+:(\d+)(/.*)", ren.uri)
        if check("dlna : adresse du flux donnée au lecteur", bool(m), ren.uri):
            c = HTTPConnection("127.0.0.1", int(m.group(1)), timeout=10)
            c.request("GET", m.group(2))
            r = c.getresponse()
            data = r.read(44 + 48000 * 6 * 2)
            c.close()
            # du silence peut précéder le son, le temps d'ouvrir le flux commun
            pcm = data[44:]
            lead = next((i for i in range(0, len(pcm) - 6, 6) if pcm[i:i + 6] != bytes(6)), 0)
            pos, same = find_pcm24(pcm[lead:])
            check("dlna : WAV 24 bits, 48 kHz, au bit près", r.status == 200 and data[:4] == b"RIFF" and same
                  and struct.unpack_from("<IIHH", data, 24)[0] == 48000 and len(pcm) - lead > 48000 * 3, f"{r.status} {len(data)} {lead} {pos}")
        check("dlna : volume", cmd(action="volume", udn=udn, volume=40)[0] == 200 and "SetVolume" in ren.calls, ren.calls)
        check("dlna : arrêt", cmd(action="stop", udn=udn)[0] == 200 and ren.state == "STOPPED", ren.calls)
    for body in NASTY + [b'{"action":"play","udn":[]}', b'{"action":"volume","udn":"x","volume":1e999}', b'{"action":"pref","profile":[]}']:
        st, r = http(port, "POST", "/local/cmd", body)
        check(f"dlna : commande {body[:30]!r} : une réponse", st != 0, r)
    for path, body in (("/ctl/cd", b"<"), ("/ctl/cd", b"<a/>"), ("/ctl/cm", b""), ("/s/x", b""), ("/nulle", b"")):
        check(f"dlna : POST {path} {body!r} : une réponse", http(port, "POST", path, body)[0] != 0)
    for path in ("/description.xml", "/cd.xml", "/cm.xml", "/s/../../etc/passwd", "/s/wav-none-9-x.wav"):
        check(f"dlna : GET {path} : une réponse", http(port, "GET", path)[0] in (200, 404))
    restarted.wait(60)
    check("dlna : nouvelle fréquence du moteur suivie", wait_for(lambda: (status().get("native") or [0])[0] == 96000, 15), status().get("native"))
    p.end()


# ---------------------------------------------------------------- Snapcast : faux serveur (source TCP)

def snapcast(b, restarted):
    srv = socket.create_server(("127.0.0.1", 0))
    got, conns = bytearray(), []

    def serve():
        while True:
            c, _ = srv.accept()
            conns.append(c)
            while True:
                try:
                    x = c.recv(65536)
                except OSError:
                    break
                if not x:
                    break
                got.extend(x)
    threading.Thread(target=serve, daemon=True).start()
    conf = os.path.join(b.T, "etc/default/snapcast-essai")
    with open(conf, "w") as f:
        f.write(f"SNAPCAST_ENABLED=1\nSNAPCAST_MODE=remote\nSNAPCAST_NAME=Essai\nSNAPCAST_HOST=127.0.0.1\n"
                f"SNAPCAST_PORT={srv.getsockname()[1]}\nSNAPCAST_RPC_PORT={test_api.free_port()}\n")
    d, env = b.env("snapcast", AUDIOPITX_SNAPCAST_CONF=conf)
    p = Proc("snapcast", [sys.executable, os.path.join(ROOT, "snapcast", "audiopitx_snapcast.py")], env, d)
    ok = check("snapcast : son reçu par le serveur", wait_for(lambda: len(got) > 48000 * 8 * 4, 30), f"{len(got)} {p.log()}")
    if ok:
        raw = bytes(got[:48000 * 8 * 4])
        lead = next((i for i in range(0, len(raw) - 8, 8) if raw[i:i + 8] != bytes(8)), 0)
        x = raw[lead:]
        pcm = bytearray(len(x) // 4 * 3)
        for k in range(3):
            pcm[k::3] = x[k::4]
        pos, same = find_pcm24(bytes(pcm))
        check("snapcast : PCM 24 bits au bit près", same, f"position {pos}, {lead // 8} trames de silence avant")
        n = len(conns)
        conns[-1].close()                                      # serveur Snapcast relancé
        check("snapcast : reconnecté après la coupure du serveur", wait_for(lambda: len(conns) > n, 20), p.log())
    restarted.wait(60)
    n = len(got)
    check("snapcast : le son reprend après la panne du moteur", wait_for(lambda: len(got) > n + 96000 * 8, 25), p.log())
    p.end()


# ---------------------------------------------------------------- Sendspin : bibliothèque aiosendspin simulée

SENDSPIN_STUB = '''
import asyncio, enum, sys, types, json, time
def mod(name, **k):
    m = types.ModuleType(name); m.__dict__.update(k); sys.modules[name] = m; return m
class Any:
    def __init__(self, *a, **k): self.__dict__.update(k)
class Capture:
    def __init__(self, fmt): self.fmt, self.f, self._connection = fmt, open(OUT + str(len(OPENED)), "ab"), None; OPENED.append(1)
    async def start(self):
        if FAIL.pop(0) if FAIL else False: raise RuntimeError("refus d'essai")
    async def stop(self): await net(); self.f.close()
    async def feed(self, pcm, ts): await net(); self.f.write(pcm); self.f.flush(); TS.append((ts, len(pcm)))
OUT, FAIL, OPENED, TS, CLIENTS = sys.argv[1], [True], [], [], []
HANG = []
async def net():                                            # serveur qui bloque : aucun envoi ne finit
    if HANG: await asyncio.sleep(3600)
class Client:
    connected, server_info, activities, pairing_window_open, cmd = True, None, (), False, None
    def __init__(self, *a, **k): self.identity = Id(); CLIENTS.append(self)
    def __getattr__(self, n):
        if n.startswith("__"): raise AttributeError(n)
        def f(*a, **k): return None
        return f
    def now_us(self): return int(time.monotonic() * 1e6)
    def is_time_synchronized(self): return True
    def create_source_capture(self, fmt): return Capture(fmt)
    def add_server_command_listener(self, f): self.cmd = f
    async def set_unpaired_access(self, **k): pass
    async def set_source_signal(self, s): pass
    async def disconnect(self): pass
class Listener:
    def __init__(self, *a, **k): pass
    async def start(self): pass
    async def stop(self): pass
class Id:
    peer_id = "essai"; private_bytes = b"x"
    @staticmethod
    def generate(): return Id()
    @staticmethod
    def from_private_bytes(b): return Id()
class E(enum.Enum): PRESENT = "present"; ABSENT = "absent"
Codec = types.SimpleNamespace(PCM="pcm")
class RolesT:
    def __getattr__(self, n): return n
mod("aiohttp", web=types.SimpleNamespace(WebSocketResponse=object)); mod("aiohttp.web")
mod("aiosendspin"); mod("aiosendspin.models")
mod("aiosendspin.client", ClientListener=Listener, PairingSupport=Any, SendspinClient=Client)
mod("aiosendspin.models.core", DeviceInfo=Any); mod("aiosendspin.models.player", SupportedAudioFormat=Any)
mod("aiosendspin.models.types", AudioCodec=Codec, Roles=RolesT(), SignalState=E)
class Store:
    @staticmethod
    async def open(path):                                   # comme la vraie : erreur sur un fichier abîmé
        if path.exists(): json.loads(path.read_text())["records"]
        else: path.write_text('{"records": {}}')
        return Store()
mod("aiosendspin.noise", FileClientPairingStore=Store, Identity=Id, b64url_decode=lambda s: b"x", b64url_encode=lambda b: "eA")
sys.path[:0] = [%r, %r]
import audiopitx_sendspin as s
async def drive():
    while not CLIENTS or not CLIENTS[0].cmd: await asyncio.sleep(0.05)
    c = lambda x: CLIENTS[0].cmd(types.SimpleNamespace(source=types.SimpleNamespace(command=x)))
    c("start"); await asyncio.sleep(1)                      # refusé une fois, puis accepté
    c("start"); await asyncio.sleep(3.5); c("stop"); await asyncio.sleep(0.5)
    late = max(abs(TS[i + 1][0] - TS[i][0] - TS[i][1] / 6 / 48000 * 1e6) for i in range(len(TS) - 1)) if len(TS) > 1 else -1
    print("ESSAI", json.dumps({"blocs": len(TS), "ecart_us": late}), flush=True)
    s.SEND_S = 0.5                                          # serveur qui bloque pendant la lecture, puis « stop »
    c("start"); await asyncio.sleep(0.5); HANG.append(1); await asyncio.sleep(0.3); c("stop"); await asyncio.sleep(2)
    HANG.clear(); n = len(TS); c("start"); await asyncio.sleep(0.5); c("stop"); await asyncio.sleep(0.3)
    print("BLOQUE", json.dumps({"ouverts": len(OPENED), "blocs": len(TS) - n}), flush=True)
    c("start")                                              # laissé ouvert : la fréquence change pendant la lecture
real = s.main
async def main():
    t = asyncio.ensure_future(drive()); await real(); t.cancel()
asyncio.run(main())
'''


def sendspin(b, restarted):
    conf = os.path.join(b.T, "etc/default/audiopitx-sendspin")
    d, env = b.env("sendspin", AUDIOPITX_SENDSPIN_CONF=conf)
    out, state = os.path.join(d, "pcm"), os.path.join(d, "state")
    for name, txt in (("identity.json", "[]"), ("pairing.json", '{"records": {"a')):      # coupure de courant
        with open(os.path.join(state, name), "w", encoding="utf-8") as f:
            f.write(txt)
    code = SENDSPIN_STUB % (os.path.join(ROOT, "engine"), os.path.join(ROOT, "sendspin"))
    p = Proc("sendspin", [sys.executable, "-c", code, out], env, d)
    m = wait_for(lambda: re.search(r"ESSAI (\{.*\})", p.log()) or not p.alive(), 25)
    if check("sendspin : flux ouvert après un premier refus, puis fermé", hasattr(m, "group"), p.log()):
        r = json.loads(m.group(1))
        check("sendspin : appairages abîmés mis de côté, identité refaite, service démarré",
              sorted(os.listdir(state)) == ["identity.json", "pairing.json", "pairing.json.abime"]
              and "Nouvelle identité" in p.log(), p.log())
        with open(out + "1", "rb") as f:                     # 0 : ouverture refusée
            pcm = f.read()
        pos, same = find_pcm24(pcm) if len(pcm) > 48 else (None, False)
        check("sendspin : PCM 24 bits au bit près", same and len(pcm) > 48000 * 6 * 2, f"{len(pcm)} octets, position {pos} {p.log()}")
        check("sendspin : horodatage continu (moins de 1 ms d'écart)", 0 <= r["ecart_us"] < 1000, r)
        m = wait_for(lambda: re.search(r"BLOQUE (\{.*\})", p.log()) or not p.alive(), 10)
        r = json.loads(m.group(1)) if hasattr(m, "group") else {}
        check("sendspin : serveur qui bloque pendant un envoi : « stop » puis « start » passent quand même",
              r.get("ouverts") == 4 and r["blocs"] > 5, f"{r} {p.log()}")
    restarted.wait(60)
    check("sendspin : fréquence changée pendant la lecture : flux fermé, pas muet",
          wait_for(lambda: "Flux Sendspin fermé (fréquence" in p.log(), 10), p.log())
    p.end()


# ---------------------------------------------------------------- AirPlay : enceinte d'essai (tools/test_airplay.py)

# lance le vrai service sans recherche sur le réseau, avec une enceinte « découverte » sur cette machine
AIRPLAY_RUN = """import sys, threading, time
sys.path[:0] = [%r, %r]
import audiopitx_airplay as a
class NoSearch:
    def run(self):
        while a.MANAGER is None: time.sleep(0.05)
        a.MANAGER.seen("ESSAI", "Enceinte d'essai", "127.0.0.1", %d, {"et": "0,1", "cn": "0,1", "am": "Essai1,1"})
a.Browser = NoSearch
a.main()
"""


def airplay(b, restarted):
    import test_airplay
    rx, port = test_airplay.Receiver(), test_api.free_port()
    conf = os.path.join(b.T, "etc/default/airplay-essai")
    with open(conf, "w") as f:
        f.write(f"AIRPLAY_ENABLED=1\nAIRPLAY_NAME=Essai\nAIRPLAY_DELAY=2000\nAIRPLAY_PORT={port}\n")
    d, env = b.env("airplay", AUDIOPITX_AIRPLAY_CONF=conf)
    ff = shutil.which("ffmpeg")
    if ff:                                                    # la conversion depuis 48 kHz en a besoin
        env["PATH"] += os.pathsep + os.path.dirname(ff)
    p = Proc("airplay", [sys.executable, "-c", AIRPLAY_RUN % (os.path.join(ROOT, "engine"), os.path.join(ROOT, "airplay"), rx.port)], env, d)

    def device():
        try:
            with open(os.path.join(d, "run", "status.json"), encoding="utf-8") as f:
                return next(iter(json.load(f)["devices"]), {})
        except (OSError, ValueError):
            return {}

    def cmd(**k):
        return http(port, "POST", "/local/cmd", json.dumps(k).encode())
    if check("airplay : appareil vu", wait_for(device, 20), p.log()):
        st, body = cmd(action="play", id="ESSAI")
        check("airplay : lecture demandée", st == 200, f"{st} {body}")
        if ff:
            ok = wait_for(lambda: len(rx.pk) > 1000, 25)
            _, pcm, holes = rx.pcm()
            loud = sum(abs(x) > 1000 for x in struct.unpack(f"<{len(pcm) // 2}h", pcm)[-20000:])
            check("airplay : son reçu, sans trou", ok and not holes and loud > 10000 and device()["state"] == "playing", f"{len(rx.pk)} {holes} {loud} {p.log()}")
            check("airplay : volume", cmd(action="volume", id="ESSAI", volume=100)[0] == 200
                  and wait_for(lambda: float(rx.volume) == 0, 5), rx.volume)
        else:
            check("airplay : sans ffmpeg, raison donnée", wait_for(lambda: "ffmpeg" in device().get("error", ""), 15), p.log())
    for body in NASTY:
        check(f"airplay : commande {body[:30]!r} : une réponse", http(port, "POST", "/local/cmd", body)[0] in (400, 409, 413))
    for path in ("/", "/local/cmd", "/..%2f"):
        check(f"airplay : GET {path} : 404", http(port, "GET", path)[0] == 404)
    n = rx.sessions
    restarted.wait(60)
    t = len(rx.pk)
    if ff:
        check("airplay : panne du moteur et nouvelle fréquence : même connexion, le son continue",
              wait_for(lambda: len(rx.pk) > t + 500, 15) and rx.sessions == n == 1, f"{rx.sessions} {len(rx.pk) - t} {p.log()}")
        check("airplay : arrêt", cmd(action="stop", id="ESSAI")[0] == 200 and rx.calls[-1][0] == "TEARDOWN", rx.calls[-1])
        cmd(action="play", id="ESSAI")                        # en lecture à l'arrêt du service : l'appareil est libéré
        wait_for(lambda: rx.sessions == 2 and device().get("state") == "playing", 10)
    p.end()
    if ff:
        check("airplay : appareil libéré à l'arrêt du service", rx.calls[-1][0] == "TEARDOWN", rx.calls[-3:])


# ---------------------------------------------------------------- déroulement

def main():
    if not sys.platform.startswith("linux"):
        sys.exit("Linux seulement (GitHub Actions, un Pi ou un PC Linux)")
    if os.geteuid() == 0:
        sys.exit("À lancer sans droits root : rien ne doit pouvoir changer le système")
    cat = os.path.join(ROOT, "plugins")
    pids = sorted(n for n in os.listdir(cat) if os.path.isfile(os.path.join(cat, n, "plugin.json")))
    jobs = {pid: (lambda b, r, pid=pid: plugin(b, pid, r)) for pid in pids}
    jobs.update(dlna=dlna, snapcast=snapcast, sendspin=sendspin, airplay=airplay, fichiers=broken_state)
    if ONLY:
        jobs = {k: v for k, v in jobs.items() if k in ONLY}
    b, restarted, sem = Bench(), threading.Event(), threading.Semaphore(len(jobs))

    def one(name, fn):
        with sem:
            try:
                fn(b, restarted)
            except Exception as e:
                import traceback
                check(f"{name} : essai mené au bout", False, traceback.format_exc() or repr(e))
    ths = [threading.Thread(target=one, args=j, daemon=True) for j in jobs.items()]
    t0 = time.monotonic()
    for t in ths:
        t.start()
        time.sleep(0.3)                                        # pas tous au même instant : un Pi reste réactif
    # phase 1 à 48 kHz ; puis moteur arrêté, flux commun illisible, moteur relancé à 96 kHz
    time.sleep(max(1.0, 28 - (time.monotonic() - t0)))
    b.eng.stop()
    time.sleep(1.5)
    with open(b.eng.path, "wb") as f:
        f.write(b"APXBUS1\0" + b"\xff" * 5000)
    time.sleep(1.5)
    b.eng.start(96000)
    time.sleep(2)
    restarted.set()
    for t in ths:
        t.join(60)
    check("tous les essais terminés", not any(t.is_alive() for t in ths))
    check("page web : toujours en marche", b.web.alive())
    b.web.stop()
    check("page web : aucune erreur Python", "Traceback" not in b.web.output(), b.web.output())
    b.eng.stop()
    shutil.rmtree(b.T, ignore_errors=True)
    if SKIPPED:
        print("Sautés : " + ", ".join(SKIPPED))
    print("Plugins et flux :", f"{len(jobs)} programmes, tout est bon" if not FAILS else f"{len(FAILS)} échec(s)")
    sys.stdout.flush()
    os._exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
