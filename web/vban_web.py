#!/usr/bin/env python3
"""Page web du transmetteur VBAN : configuration, égaliseur, vumètre, statut, extinction.

Bibliothèque standard uniquement. Le service tourne en root (systemctl, écriture de /etc).
"""
import base64, json, math, os, re, shutil, signal, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "2.0.0"
CONF = os.environ.get("VBAN_CONF", "/etc/default/vban-emitter")
EQ_LIVE = os.environ.get("VBAN_EQ_LIVE", "/dev/shm/vban-eq")          # réglage en cours (tmpfs)
EQ_SAVED = os.environ.get("VBAN_EQ_SAVED", "/etc/default/vban-eq")    # réglage conservé au redémarrage
LEVEL = os.environ.get("VBAN_LEVEL", "/dev/shm/vban-level")           # niveaux publiés par vban_send
SERVICE = "vban-emitter"
HTML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
PORT = int(os.environ.get("VBAN_WEB_PORT", "8080"))
PASSWORD = os.environ.get("VBAN_WEB_PASSWORD", "")
CLK_TCK = os.sysconf("SC_CLK_TCK")

FIELDS = {
    "VBAN_IP":       r"^[A-Za-z0-9.\-]{1,253}$",
    "VBAN_PORT":     r"^\d{1,5}$",
    "VBAN_STREAM":   r"^[A-Za-z0-9_\-]{1,16}$",
    "VBAN_DEVICE":   r"^[A-Za-z0-9:=,_.\-]{1,100}$",
    "VBAN_RATE":     r"^(44100|48000|88200|96000)$",
    "VBAN_CHANNELS": r"^(1|2)$",
    "VBAN_FORMAT":   r"^(16I|24I)$",
    "VBAN_BUFSIZE":  r"^(256|512|1024|2048|4096)$",
}

# clé JSON -> (clé du fichier, min, max, défaut) ; mêmes bornes que vban_send
EQ = {
    "bypass":    ("EQ_BYPASS", 0, 1, 0),
    "gain":      ("EQ_GAIN", -24, 12, 0.0),
    "low_gain":  ("EQ_LOW_GAIN", -12, 12, 0.0),
    "low_freq":  ("EQ_LOW_FREQ", 30, 500, 120.0),
    "mid_gain":  ("EQ_MID_GAIN", -12, 12, 0.0),
    "mid_freq":  ("EQ_MID_FREQ", 150, 8000, 1000.0),
    "mid_q":     ("EQ_MID_Q", 0.3, 5, 0.9),
    "high_gain": ("EQ_HIGH_GAIN", -12, 12, 0.0),
    "high_freq": ("EQ_HIGH_FREQ", 1500, 16000, 8000.0),
}


def run(*cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except Exception as e:
        return str(e)


def read_file(path, default=""):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return default


def read_kv(path):
    kv = {}
    for line in read_file(path).splitlines():
        m = re.match(r"^\s*([A-Z_]+)=(.*)$", line)
        if m:
            kv[m.group(1)] = m.group(2).strip().strip('"')
    return kv


def write_atomic(path, txt):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(txt)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_conf():
    return read_kv(CONF)


def write_conf(new):
    lines, seen = [], set()
    for line in read_file(CONF).splitlines(keepends=True):
        m = re.match(r"^\s*([A-Z_]+)=", line)
        if m and m.group(1) in new:
            lines.append(f"{m.group(1)}={new[m.group(1)]}\n")
            seen.add(m.group(1))
        else:
            lines.append(line)
    lines += [f"{k}={v}\n" for k, v in new.items() if k not in seen]
    write_atomic(CONF, "".join(lines))


# ---------------------------------------------------------------- Égaliseur

def eq_clean(src):
    """Valeurs bornées ; une valeur absente ou invalide reprend sa valeur par défaut."""
    out = {}
    for k, (_, lo, hi, d) in EQ.items():
        try:
            v = float(src.get(k, d))
        except (TypeError, ValueError):
            v = d
        if not math.isfinite(v):
            v = d
        v = min(hi, max(lo, v))
        out[k] = int(v != 0) if k == "bypass" else round(v, 3)
    return out


def read_eq():
    for path in (EQ_LIVE, EQ_SAVED):
        if os.path.exists(path):
            kv = read_kv(path)
            return eq_clean({k: kv[f] for k, (f, *_) in EQ.items() if f in kv})
    return eq_clean({})


def eq_text(eq):
    return ("# Égaliseur du transmetteur VBAN (modifié par la page web)\n"
            + "".join(f"{EQ[k][0]}={eq[k]}\n" for k in EQ))


class EqStore:
    """Applique tout de suite (tmpfs, lu par vban_send en < 100 ms) et n'écrit sur la
    carte SD que 2 s après le dernier changement : tourner un bouton ne l'use pas."""
    def __init__(self):
        self.lock = threading.Lock()
        self.timer = None

    def set(self, eq):
        with self.lock:
            write_atomic(EQ_LIVE, eq_text(eq))
            if self.timer:
                self.timer.cancel()
            self.timer = threading.Timer(2.0, self.flush)
            self.timer.daemon = True
            self.timer.start()

    def flush(self):
        with self.lock:
            if self.timer:
                self.timer.cancel()
                self.timer = None
            if not os.path.exists(EQ_LIVE):
                return
            txt = eq_text(read_eq())
            if read_file(EQ_SAVED) != txt:
                write_atomic(EQ_SAVED, txt)


EQSTORE = EqStore()


# ---------------------------------------------------------------- Mesures

def read_level():
    """Dernier relevé de vban_send, ou None s'il est absent ou périmé (émetteur arrêté)."""
    try:
        d = json.loads(read_file(LEVEL))
    except ValueError:
        return None
    if not isinstance(d, dict) or time.time() - d.get("t", 0) > 2.5:
        return None
    return d


def proc_ticks(pid):
    try:
        f = read_file(f"/proc/{pid}/stat").rsplit(")", 1)[1].split()
        return int(f[11]) + int(f[12])
    except (IndexError, ValueError):
        return None


def udp_sndbuf_errors():
    rows = [l.split() for l in read_file("/proc/net/snmp").splitlines() if l.startswith("Udp:")]
    try:
        return int(dict(zip(rows[0][1:], rows[1][1:])).get("SndbufErrors", 0))
    except (IndexError, ValueError):
        return None


def capture_params():
    """Paramètres réels du flux de capture ALSA en cours."""
    out = []
    base = "/proc/asound"
    if os.path.isdir(base):
        for card in sorted(os.listdir(base)):
            p = os.path.join(base, card, "pcm0c", "sub0", "hw_params")
            if card.startswith("card") and os.path.exists(p):
                out.append({"card": read_file(os.path.join(base, card, "id")).strip(),
                            "hw_params": read_file(p).strip()})
    return out


_STATIC = {}


def host_info():
    if not _STATIC:
        osr = dict(re.findall(r'^(\w+)="?([^"\n]*)"?$', read_file("/etc/os-release"), re.M))
        _STATIC.update(model=read_file("/proc/device-tree/model").strip("\x00\n ") or "Raspberry Pi",
                       os=osr.get("PRETTY_NAME", "Linux"), kernel=os.uname().release, hostname=os.uname().nodename)
    mem = dict(re.findall(r"^(\w+):\s+(\d+)", read_file("/proc/meminfo"), re.M))
    du = shutil.disk_usage("/")
    thr = re.search(r"0x([0-9a-fA-F]+)", run("vcgencmd", "get_throttled", timeout=3))
    try:
        temp = round(int(read_file("/sys/class/thermal/thermal_zone0/temp", "0")) / 1000, 1)
    except ValueError:
        temp = None
    return dict(_STATIC,
                ip=(run("hostname", "-I").split() or [""])[0],
                uptime_s=int(float(read_file("/proc/uptime", "0").split()[0])),
                mem_total_mb=int(mem.get("MemTotal", 0)) // 1024,
                mem_avail_mb=int(mem.get("MemAvailable", 0)) // 1024,
                disk_total_gb=round(du.total / 1e9, 1), disk_free_gb=round(du.free / 1e9, 1),
                throttled=int(thr.group(1), 16) if thr else None,
                load=read_file("/proc/loadavg").split()[:3], temp_c=temp)


_rates = {"t": None, "pk": None, "ticks": None, "pid": None, "pps": None, "cpu": None}
_rates_lock = threading.Lock()


def status():
    show = run("systemctl", "show", SERVICE, "--property=ActiveState,SubState,MainPID,NRestarts,"
               "ActiveEnterTimestamp,ActiveEnterTimestampMonotonic")
    svc = dict(l.split("=", 1) for l in show.splitlines() if "=" in l)
    lv = read_level()
    pid = int(svc.get("MainPID") or 0)
    now = time.monotonic()
    with _rates_lock:                       # débit et CPU mesurés sur au moins 1 s
        r = _rates
        if r["t"] is None or now - r["t"] >= 1.0:
            pk = lv["pk"] if lv else None
            ticks = proc_ticks(pid) if pid else None
            if r["t"] is not None:
                dt = now - r["t"]
                r["pps"] = (round((pk - r["pk"]) / dt, 1)
                            if pk is not None and r["pk"] is not None and pk >= r["pk"] else None)
                r["cpu"] = (round((ticks - r["ticks"]) / CLK_TCK / dt * 100, 1)
                            if ticks is not None and r["ticks"] is not None and pid == r["pid"] else None)
            r.update(t=now, pk=pk, ticks=ticks, pid=pid)
        pps, cpu = r["pps"], r["cpu"]
    host = host_info()
    since = None
    try:
        mono = int(svc.get("ActiveEnterTimestampMonotonic") or 0)
        if svc.get("ActiveState") == "active" and mono:
            since = max(0, int(float(read_file("/proc/uptime", "0").split()[0]) - mono / 1e6))
    except ValueError:
        pass
    emitter = None
    if lv:
        emitter = {k: lv.get(k) for k in ("version", "rate", "bits", "ch", "fpp", "period", "buffer", "fmt",
                                          "pk", "err", "xrun", "stall", "eq_src")}
        emitter["expected_pps"] = round(lv["rate"] / lv["fpp"], 1) if lv.get("fpp") else None
        emitter["packet_bytes"] = 28 + lv["fpp"] * lv["ch"] * lv["bits"] // 8
    return {
        "version": VERSION,
        "service": svc,
        "since_s": since,
        "emitter": emitter,
        "pps": pps,
        "cpu": cpu,
        "udp_sndbuf_errors": udp_sndbuf_errors(),
        "conf": read_conf(),
        "host": host,
        "capture": capture_params(),
        "cards": read_file("/proc/asound/cards"),
        "devices": [l for l in run("arecord", "-L").splitlines() if re.match(r"^(plug)?hw:", l)],
        "log": run("journalctl", "-u", SERVICE, "-n", "30", "--no-pager", "-o", "short-iso"),
    }


def power_later(action):
    def go():
        time.sleep(1.0)                     # laisse partir la réponse HTTP
        run("systemctl", action)
    threading.Thread(target=go, daemon=True).start()


# ---------------------------------------------------------------- HTTP

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def auth_ok(self):
        if not PASSWORD:
            return True
        h = self.headers.get("Authorization", "")
        if h.startswith("Basic "):
            try:
                return base64.b64decode(h[6:]).decode().split(":", 1)[1] == PASSWORD
            except Exception:
                return False
        return False

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def guard(self):
        if self.auth_ok():
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="VBAN"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def do_GET(self):
        if not self.guard():
            return
        path = self.path.split("?", 1)[0]
        if path == "/":
            self.send(200, read_file(HTML).encode(), "text/html")
        elif path == "/api/status":
            try:
                self.send(200, status())
            except Exception as e:
                self.send(500, {"error": str(e)})
        elif path == "/api/config":
            self.send(200, read_conf())
        elif path == "/api/eq":
            self.send(200, read_eq())
        elif path == "/api/level":
            self.stream_level()
        else:
            self.send(404, {"error": "introuvable"})

    def stream_level(self):
        """Niveaux en continu (Server-Sent Events), 20 fois par seconde."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        last, last_t = None, 0.0
        try:
            while True:
                lv = read_level()
                msg = json.dumps(lv, separators=(",", ":")) if lv else \
                    '{"ok":false,"error":"Aucune mesure : émetteur arrêté ou en démarrage"}'
                now = time.monotonic()
                if msg != last or now - last_t > 5:
                    self.wfile.write(b"data: " + msg.encode() + b"\n\n")
                    self.wfile.flush()
                    last, last_t = msg, now
                time.sleep(0.05)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_POST(self):
        if not self.guard():
            return
        if self.headers.get("X-VBAN") != "1":       # bloque les requêtes venues d'un autre site
            self.close_connection = True
            return self.send(403, {"error": "en-tête X-VBAN manquant"})
        length = int(self.headers.get("Content-Length", 0) or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.send(400, {"error": "JSON invalide"})

        if self.path == "/api/config":
            new, errors = {}, []
            for k, rx in FIELDS.items():
                v = str(body.get(k, "")).strip()
                if re.match(rx, v):
                    new[k] = v
                else:
                    errors.append(k)
            if "VBAN_PORT" in new and not 1 <= int(new["VBAN_PORT"]) <= 65535:
                errors.append("VBAN_PORT")
            if errors:
                return self.send(400, {"error": "Valeurs invalides : " + ", ".join(errors)})
            write_conf(new)
            run("systemctl", "restart", SERVICE)
            return self.send(200, {"ok": True})

        if self.path == "/api/eq":
            eq = read_eq()
            eq.update({k: v for k, v in body.items() if k in EQ})
            eq = eq_clean(eq)
            EQSTORE.set(eq)
            return self.send(200, eq)

        if self.path == "/api/service":
            action = body.get("action")
            if action not in ("start", "stop", "restart"):
                return self.send(400, {"error": "action inconnue"})
            run("systemctl", action, SERVICE)
            return self.send(200, {"ok": True})

        if self.path == "/api/power":
            action = body.get("action")
            if action not in ("poweroff", "reboot"):
                return self.send(400, {"error": "action inconnue"})
            EQSTORE.flush()
            self.send(200, {"ok": True})
            power_later(action)
            return

        self.send(404, {"error": "introuvable"})


if __name__ == "__main__":
    print(f"Page web VBAN {VERSION} sur le port {PORT}", flush=True)
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))   # arrêt du service : enregistre l'égaliseur
    ThreadingHTTPServer.daemon_threads = True
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), H)
    try:
        srv.serve_forever()
    finally:
        EQSTORE.flush()
