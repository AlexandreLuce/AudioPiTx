#!/usr/bin/env python3
"""Page web de configuration et de statut du transmetteur VBAN (stdlib uniquement)."""
import array, base64, json, math, os, re, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONF = os.environ.get("VBAN_CONF", "/etc/default/vban-emitter")
SERVICE = "vban-emitter"
HTML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
PORT = int(os.environ.get("VBAN_WEB_PORT", "8080"))
PASSWORD = os.environ.get("VBAN_WEB_PASSWORD", "")
ASOUND = os.environ.get("VBAN_ASOUND", "/etc/asound.conf")
MARKER = "# Généré par vban-web : ne pas modifier à la main"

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

def run(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except Exception as e:
        return str(e)

def read_conf():
    conf = {}
    try:
        for line in open(CONF):
            m = re.match(r"^\s*([A-Z_]+)=(.*)$", line)
            if m:
                conf[m.group(1)] = m.group(2).strip().strip('"')
    except FileNotFoundError:
        pass
    return conf

def write_conf(new):
    lines, seen = [], set()
    try:
        for line in open(CONF):
            m = re.match(r"^\s*([A-Z_]+)=", line)
            if m and m.group(1) in new:
                lines.append(f"{m.group(1)}={new[m.group(1)]}\n"); seen.add(m.group(1))
            else:
                lines.append(line)
    except FileNotFoundError:
        pass
    lines += [f"{k}={v}\n" for k, v in new.items() if k not in seen]
    tmp = CONF + ".tmp"
    with open(tmp, "w") as f:
        f.writelines(lines)
    os.replace(tmp, CONF)

def hw_device(conf):
    """Périphérique matériel de capture (plughw:... est ramené à hw:...)."""
    dev = conf.get("VBAN_DEVICE", "hw:CARD=I2SADC,DEV=0")
    return re.sub(r"^plughw:", "hw:", dev)

def write_alsa_conf(conf=None):
    """dsnoop : permet à vban_emitter ET au vumètre de lire la carte en même temps.
    vban_emitter lit 'vban_in', le vumètre lit 'vu_in'."""
    conf = conf or read_conf()
    rate = conf.get("VBAN_RATE", "96000")
    if os.path.exists(ASOUND) and MARKER not in open(ASOUND).read():
        os.replace(ASOUND, ASOUND + ".avant-vban")
    txt = f"""{MARKER}
pcm.adc_snoop {{
    type dsnoop
    ipc_key 52801
    ipc_perm 0666
    slave {{
        pcm "{hw_device(conf)}"
        rate {rate}
        format S32_LE
        channels 2
        period_size 1024
        buffer_size 8192
    }}
}}
pcm.vban_in {{ type plug; slave.pcm "adc_snoop" }}
pcm.vu_in   {{ type plug; slave.pcm "adc_snoop" }}
"""
    with open(ASOUND + ".tmp", "w") as f:
        f.write(txt)
    os.replace(ASOUND + ".tmp", ASOUND)

def dbfs(x):
    return round(20 * math.log10(x / 32768), 1) if x > 0 else -120.0

class LevelMeter:
    """Lit 'vu_in' avec arecord uniquement quand une page est ouverte."""
    def __init__(self):
        self.lock = threading.Lock()
        self.clients = 0
        self.proc = None
        self.level = {"ok": False, "error": "démarrage…"}
        self.paused = False
        threading.Thread(target=self._loop, daemon=True).start()

    def add(self, n):
        with self.lock:
            self.clients += n

    def pause(self):
        self.paused = True
        p = self.proc
        if p:
            p.kill()

    def resume(self):
        self.paused = False

    def _loop(self):
        while True:
            if self.clients <= 0 or self.paused:
                time.sleep(0.3)
                continue
            rate = int(read_conf().get("VBAN_RATE", "96000"))
            chunk = rate // 20                        # 50 ms
            try:
                self.proc = subprocess.Popen(
                    ["arecord", "-q", "-D", "vu_in", "-f", "S16_LE", "-c", "2", "-r", str(rate), "-t", "raw"],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            except Exception as e:
                self.level = {"ok": False, "error": str(e)}
                time.sleep(2)
                continue
            step = max(1, rate // 12000)              # décimation pour le RMS (économise le CPU du Pi 2)
            while self.clients > 0 and not self.paused:
                data = self.proc.stdout.read(chunk * 4)
                if len(data) < 4:
                    break
                a = array.array("h", data[: len(data) // 4 * 4])
                if sys.byteorder != "little":
                    a.byteswap()
                res = {"ok": True}
                for name, ch in (("l", a[0::2]), ("r", a[1::2])):
                    peak = max(max(ch), -min(ch))
                    sub = ch[::step]
                    rms = math.sqrt(sum(x * x for x in sub) / len(sub))
                    res[name] = {"peak": dbfs(peak), "rms": dbfs(rms), "clip": peak >= 32700}
                self.level = res
            p, self.proc = self.proc, None
            p.kill()
            err = p.stderr.read().decode(errors="replace").strip()
            p.wait()
            if self.clients > 0 and not self.paused:
                self.level = {"ok": False, "error": err or "capture interrompue"}
                time.sleep(1)

METER = LevelMeter()

_last = {"t": None, "udp": None, "rx_err": None}

def udp_counters():
    rows = [l.split() for l in open("/proc/net/snmp") if l.startswith("Udp:")]
    d = dict(zip(rows[0][1:], map(int, rows[1][1:])))
    return d.get("OutDatagrams", 0), d.get("SndbufErrors", 0)

def capture_params():
    """Paramètres réels du flux de capture ALSA en cours (prouve le 96 kHz)."""
    out = []
    base = "/proc/asound"
    if not os.path.isdir(base):
        return out
    for card in sorted(os.listdir(base)):
        p = os.path.join(base, card, "pcm0c", "sub0", "hw_params")
        if card.startswith("card") and os.path.exists(p):
            txt = open(p).read().strip()
            name = open(os.path.join(base, card, "id")).read().strip()
            out.append({"card": name, "hw_params": txt})
    return out

def status():
    show = run("systemctl", "show", SERVICE, "--property=ActiveState,SubState,MainPID,NRestarts,ActiveEnterTimestamp")
    svc = dict(l.split("=", 1) for l in show.splitlines() if "=" in l)
    now = time.time()
    out_dgrams, sndbuf_err = udp_counters()
    pps = None
    if _last["t"] and now > _last["t"]:
        pps = round((out_dgrams - _last["udp"]) / (now - _last["t"]), 1)
    _last.update(t=now, udp=out_dgrams)
    conf = read_conf()
    try:
        expected = round(int(conf.get("VBAN_RATE", 0)) / 256, 1)  # 256 échantillons max par paquet VBAN
    except ValueError:
        expected = None
    try:
        temp = round(int(open("/sys/class/thermal/thermal_zone0/temp").read()) / 1000, 1)
    except Exception:
        temp = None
    return {
        "service": svc,
        "udp_packets_per_s": pps,
        "expected_packets_per_s": expected,
        "udp_sndbuf_errors": sndbuf_err,
        "capture": capture_params(),
        "cards": open("/proc/asound/cards").read() if os.path.exists("/proc/asound/cards") else "",
        "devices": [l for l in run("arecord", "-L").splitlines() if re.match(r"^hw:", l)],
        "load": open("/proc/loadavg").read().split()[:3],
        "temp_c": temp,
        "log": run("journalctl", "-u", SERVICE, "-n", "25", "--no-pager", "-o", "short-iso"),
    }

class H(BaseHTTPRequestHandler):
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
        self.end_headers()
        return False

    def do_GET(self):
        if not self.guard():
            return
        if self.path == "/":
            self.send(200, open(HTML, "rb").read(), "text/html")
        elif self.path == "/api/status":
            try:
                self.send(200, status())
            except Exception as e:
                self.send(500, {"error": str(e)})
        elif self.path == "/api/config":
            self.send(200, read_conf())
        elif self.path == "/api/level":
            self.stream_level()
        else:
            self.send(404, {"error": "not found"})

    def stream_level(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        METER.add(1)
        try:
            while True:
                self.wfile.write(b"data: " + json.dumps(METER.level).encode() + b"\n\n")
                self.wfile.flush()
                time.sleep(0.05)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            METER.add(-1)

    def do_POST(self):
        if not self.guard():
            return
        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self.send(400, {"error": "JSON invalide"})
        if self.path == "/api/config":
            new, errors = {}, []
            for k, rx in FIELDS.items():
                v = str(body.get(k, "")).strip()
                if not re.match(rx, v):
                    errors.append(k)
                else:
                    new[k] = v
            if not errors and not (1 <= int(new["VBAN_PORT"]) <= 65535):
                errors.append("VBAN_PORT")
            if errors:
                return self.send(400, {"error": "Valeurs invalides : " + ", ".join(errors)})
            write_conf(new)
            run("systemctl", "stop", SERVICE)
            METER.pause()                   # libère dsnoop pour changer de fréquence
            time.sleep(0.5)
            write_alsa_conf(new)
            run("systemctl", "start", SERVICE)
            METER.resume()
            return self.send(200, {"ok": True})
        if self.path in ("/api/restart", "/api/stop", "/api/start"):
            run("systemctl", self.path.rsplit("/", 1)[1], SERVICE)
            return self.send(200, {"ok": True})
        self.send(404, {"error": "not found"})

if __name__ == "__main__":
    if "--write-alsa" in sys.argv:
        write_alsa_conf()
        sys.exit(0)
    print(f"VBAN web sur le port {PORT}")
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
