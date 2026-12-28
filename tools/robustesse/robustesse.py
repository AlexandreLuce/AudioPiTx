#!/usr/bin/env python3
"""Essais de robustesse d'AudioPiTx : ce que le Pi encaisse sans que le son s'arrête, et comment il s'en remet.

Sur le Pi, en root (tuer des services, couper le réseau) :
    sudo python3 robustesse.py [-o resultats.json] ESSAI [ESSAI...]
Depuis un autre ordinateur (redémarrage propre, mesuré de l'extérieur) :
    python3 robustesse.py --pi 192.168.1.40 redemarrage

Essais (tous sans coupure de courant ; aucun ne change un réglage, sauf « redemarrage » qui redémarre le Pi) :
  services     tue (kill -9) chaque service AudioPiTx en marche : temps de reprise, durée du trou dans le son,
               effets sur les autres services
  rafale       tue le moteur, la page web et un plugin à chaque reprise (8 fois, 6 pour le plugin)
  charge       60 s de requêtes en parallèle sur la page (16 clients, 4 indicateurs, 2 écoutes)
  malforme     requêtes HTTP mal formées ou hostiles, puis 300 requêtes GET au hasard
  inactives    250 connexions qui n'envoient rien ou une demi-requête, puis 10 écoutes qui ne lisent pas
  processeur   tous les cœurs occupés à 100 % pendant 90 s (priorité normale)
  memoire      un programme prend toute la mémoire libre sauf 100 Mo pendant 60 s (dans une limite systemd)
  disque       256 Mo écrits sur la carte SD (avec fsync) puis relus
  reseau       réseau coupé 30 s (câble « débranché » ou Wi-Fi déconnecté), puis rétabli
  reseau-long  Wi-Fi coupé : le Pi retrouve-t-il seul son réseau, ou ouvre-t-il le point d'accès de secours ?
  point-acces  réseaux Wi-Fi connus rendus introuvables (en mémoire seulement, rien n'est effacé) : ouverture du
               point d'accès de secours, adresse, page, DNS et portail captif, essai raté des réseaux connus, puis
               retour seul au réseau quand il « revient » (environ 15 min)
  endurance    DUREE_S (--duree, défaut 8 h) avec une page ouverte, un relevé par minute (--vban-port : compte
               aussi un flux VBAN reçu, envoyé par un autre Pi)
  redemarrage  (depuis un autre ordinateur) redémarrage propre par la page : temps de retour, réglages gardés

Pendant chaque essai, une veille lit le flux audio commun (/run/audiopitx/audio) comme un plugin et note chaque trou
(plus de 0,25 s sans son, trames perdues, discontinuité) ; elle relève aussi les débordements de la capture (xrun)
du moteur. Résultats : JSON (-o), et un résumé en français sur la sortie standard. L'endurance écrit aussi un relevé
par minute (JSONL, à côté du fichier de résultats) : rien n'est perdu si l'essai est interrompu.
Python 3 seul, sans module à installer. Lancer les essais longs détachés de la session SSH, par exemple
    sudo systemd-run --unit=robustesse --working-directory=$PWD python3 robustesse.py -o r.json reseau endurance
"""
import argparse
import glob
import hashlib
import http.client
import json
import os
import random
import re
import signal
import socket
import statistics
import struct
import subprocess
import sys
import threading
import time

PI = "127.0.0.1"
PORT = 80
HDRS = {"X-AudioPiTx": "1"}


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- HTTP

def http_get(path, timeout=10, host=None, raw=False):
    """(statut, corps décodé ou octets, durée en s) ; statut None si pas de réponse."""
    t0 = time.monotonic()
    try:
        c = http.client.HTTPConnection(host or PI, PORT, timeout=timeout)
        c.request("GET", path)
        r = c.getresponse()
        body = r.read()
        c.close()
        if not raw:
            try:
                body = json.loads(body)
            except ValueError:
                pass
        return r.status, body, time.monotonic() - t0
    except (OSError, http.client.HTTPException) as e:
        return None, str(e), time.monotonic() - t0


def http_post(path, body, timeout=10, host=None):
    try:
        c = http.client.HTTPConnection(host or PI, PORT, timeout=timeout)
        c.request("POST", path, body=json.dumps(body), headers=dict(HDRS, **{"Content-Type": "application/json"}))
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data
    except (OSError, http.client.HTTPException) as e:
        return None, str(e)


def status(host=None, timeout=10):
    st, d, dt = http_get("/api/status?log=0", timeout, host)
    return (d if st == 200 and isinstance(d, dict) else None), dt


def pct(values, p):
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))]


def ms(x):
    return None if x is None else round(x * 1000, 1)


# ---------------------------------------------------------------- systemd, système

def sh(*cmd, timeout=30):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def show(unit, *props):
    out = sh("systemctl", "show", unit, "-p", ",".join(props))
    return dict(l.split("=", 1) for l in out.splitlines() if "=" in l)


def active_units():
    out = sh("systemctl", "list-units", "audiopitx*", "--state=active", "--no-legend", "--plain")
    return [l.split()[0] for l in out.splitlines() if l.split() and l.split()[0].endswith(".service")]


def restarts():
    return {u: int(show(u, "NRestarts").get("NRestarts") or 0) for u in active_units()}


def cpu_ns(unit):
    try:
        return int(show(unit, "CPUUsageNSec").get("CPUUsageNSec") or 0)
    except ValueError:
        return 0


def mem_unit(unit):
    """Mémoire résidente (octets) des processus de l'unité : somme des VmRSS de son cgroup (MemoryCurrent n'est pas
    tenu sur Raspberry Pi OS, dont le noyau n'active pas le contrôleur mémoire des cgroups)."""
    try:
        cg = show(unit, "ControlGroup").get("ControlGroup")
        pids = open(f"/sys/fs/cgroup{cg}/cgroup.procs").read().split()
    except (OSError, TypeError):
        return None
    tot = [proc_status(p, "VmRSS") for p in pids]
    return sum(x for x in tot if x) * 1024 if any(tot) else None


def meminfo():
    d = {}
    for l in open("/proc/meminfo"):
        k, v = l.split(":", 1)
        d[k] = int(v.split()[0]) * 1024
    return d


def temp_c():
    try:
        return int(open("/sys/class/thermal/thermal_zone0/temp").read()) / 1000
    except (OSError, ValueError):
        return None


def throttled():
    m = re.search(r"0x([0-9a-fA-F]+)", sh("vcgencmd", "get_throttled", timeout=5))
    return int(m.group(1), 16) if m else None


def web_pid():
    try:
        return int(show("audiopitx-web.service", "MainPID")["MainPID"])
    except (KeyError, ValueError):
        return 0


def proc_status(pid, key):
    try:
        for l in open(f"/proc/{pid}/status"):
            if l.startswith(key + ":"):
                return int(l.split()[1])
    except OSError:
        pass
    return None


def settings_snapshot(host=None):
    """Réglages vus par la page (empreinte) : ils ne doivent changer par aucun essai."""
    snap = {}
    for p in ("/api/config", "/api/eq"):
        st, d, _ = http_get(p, 15, host)
        snap[p] = d if st == 200 else None
    st, d, _ = http_get("/api/plugins", 15, host)
    if st == 200 and isinstance(d, dict):
        items = d.get("plugins") or d.get("installed") or []
        snap["/api/plugins"] = sorted((p.get("id"), p.get("version"), bool(p.get("enabled")))
                                      for p in items if isinstance(p, dict))
    else:
        snap["/api/plugins"] = None
    if host is None:
        for f in sorted(glob.glob("/etc/default/audiopitx*")):
            try:
                snap[f] = hashlib.sha256(open(f, "rb").read()).hexdigest()[:16]
            except OSError:
                snap[f] = None
    return snap


def snapshot_diff(a, b):
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


# ---------------------------------------------------------------- veille du son

class Veille:
    """Lit le flux audio commun comme un plugin (dans un processus à part, pour ne pas être freinée par les essais)
    et relève les xruns du moteur par la page. Trou : plus de 0,25 s sans son reçu, ou son discontinu."""
    GAP = 0.25

    def __init__(self):
        self.lock = threading.Lock()
        self.events, self.xruns, self.stalls = [], [], 0
        self.last_xrun = None
        self.proc = subprocess.Popen([sys.executable, "-u", os.path.abspath(__file__), "--veille"],
                                     stdout=subprocess.PIPE, text=True)
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._poll, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            with self.lock:
                self.events.append(ev)

    def _poll(self):
        while self.proc.poll() is None:
            d, _ = status(timeout=5)
            em = (d or {}).get("emitter") or {}
            x = em.get("xrun")
            if x is not None:
                with self.lock:
                    # xrun : compteur du moteur, remis à zéro quand il redémarre
                    if self.last_xrun is not None and x > self.last_xrun:
                        self.xruns.append((time.time(), x - self.last_xrun))
                    self.last_xrun = x
                    self.stalls += 1 if em.get("stall") else 0
            time.sleep(1)

    def mark(self):
        with self.lock:
            return len(self.events), len(self.xruns)

    def since(self, m):
        with self.lock:
            ev = self.events[m[0]:]
            xr = self.xruns[m[1]:]
        gaps = [e for e in ev if e.get("type") == "trou"]
        return {"trous": len(gaps), "trou_max_s": max((e["s"] for e in gaps), default=0),
                "trou_total_s": round(sum(e["s"] for e in gaps), 2),
                "trames_perdues": sum(e.get("lost", 0) for e in ev if e.get("type") == "perte"),
                "xruns": sum(n for _, n in xr), "detail": ev[:20]}

    def wait_audio(self, after, timeout=60):
        """Heure (time.time) du premier son reçu après « after », ou None."""
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                for e in reversed(self.events):
                    if e.get("type") == "son" and e["t"] > after:
                        return e["t"]
            time.sleep(0.05)
        return None

    def stop(self):
        self.proc.terminate()


def veille_process():
    """Processus de veille : une ligne JSON par événement (trou, perte, reprise du son)."""
    sys.path.insert(0, "/opt/audiopitx-web")
    import audiopitx_bus as bus
    os.nice(-5) if os.geteuid() == 0 else None
    out = lambda **e: print(json.dumps(dict(e, t=round(time.time(), 3))), flush=True)
    rd = None
    last = None
    while True:
        try:
            if rd is None:
                rd = bus.Reader()
            blk = rd.read(secs=0.05, timeout=0.5)
        except Exception as e:
            out(type="erreur", msg=str(e))
            rd = None
            time.sleep(0.2)
            continue
        if blk is None:
            continue
        # trou mesuré sur l'heure de capture (blk.t) : une veille en retard ne compte pas de faux trou
        if last is None:
            out(type="son")                         # premier bloc (toujours marqué discontinu)
        elif blk.t - last > Veille.GAP or blk.disc:
            out(type="trou", s=round(blk.t - last, 3), disc=bool(blk.disc))
            out(type="son")
        if blk.lost and last is not None:
            out(type="perte", lost=blk.lost)
        last = blk.t + blk.frames / blk.rate        # fin du bloc


# ---------------------------------------------------------------- essais

def wait_restart(unit, old_pid, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = show(unit, "ActiveState", "MainPID")
        pid = int(s.get("MainPID") or 0)
        if s.get("ActiveState") == "active" and pid and pid != old_pid:
            return time.time() - t0, pid
        time.sleep(0.05)
    return None, 0


def wait_web(t0, timeout=90):
    while time.time() - t0 < timeout:
        st, _, _ = http_get("/api/status?log=0", 2)
        if st == 200:
            return time.time() - t0
        time.sleep(0.1)
    return None


def kill_once(unit, veille):
    s = show(unit, "MainPID")
    pid = int(s.get("MainPID") or 0)
    if not pid:
        return {"unite": unit, "erreur": "pas de processus"}
    m = veille.mark()
    t0 = time.time()
    os.kill(pid, signal.SIGKILL)
    dt, newpid = wait_restart(unit, pid)
    r = {"unite": unit, "reprise_s": None if dt is None else round(dt, 2)}
    if unit == "audiopitx-engine.service":
        ta = veille.wait_audio(t0, 60)
        r["son_de_retour_s"] = None if ta is None else round(ta - t0, 2)
    if unit == "audiopitx-web.service":
        tw = wait_web(t0)
        r["page_de_retour_s"] = None if tw is None else round(tw, 2)
    time.sleep(2)
    r.update(son=veille.since(m))
    r["son"].pop("detail")
    return r


def essai_services(veille):
    units = active_units()
    before, snap0 = restarts(), settings_snapshot()
    res = []
    order = sorted(units, key=lambda u: (u == "audiopitx-web.service", u))   # page web en dernier
    for u in order:
        log(f"services : kill -9 {u}")
        r0 = restarts()
        r = kill_once(u, veille)
        time.sleep(5)
        r1 = restarts()
        r["autres_redemarres"] = sorted(k for k in r1 if k != u and r1.get(k, 0) > r0.get(k, 0))
        r["toujours_actifs"] = sorted(set(units) - set(active_units()))
        res.append(r)
        log(f"  {r}")
        time.sleep(3)
    return {"unites": res, "reglages_changes": snapshot_diff(snap0, settings_snapshot()),
            "redemarrages": {u: n - before.get(u, 0) for u, n in restarts().items()}}


def essai_rafale(veille):
    res = {}
    # plugin tué : de préférence un plugin sans effet sur le son ni sur un appareil
    plugins = sorted((u for u in active_units() if u.startswith("audiopitx-plugin-")),
                     key=lambda u: (u != "audiopitx-plugin-midi.service", u))
    for unit, n in [("audiopitx-engine.service", 8), ("audiopitx-web.service", 8)] + \
                   ([(plugins[0], 6)] if plugins else []):
        log(f"rafale : {unit} x{n}")
        m = veille.mark()
        t0 = time.time()
        times = []
        for i in range(n):
            pid = int(show(unit, "MainPID").get("MainPID") or 0)
            if not pid:
                break
            os.kill(pid, signal.SIGKILL)
            dt, _ = wait_restart(unit, pid, 40)
            times.append(None if dt is None else round(dt, 2))
            if dt is None:
                break
        time.sleep(8)
        st = show(unit, "ActiveState", "SubState", "Result")
        r = {"tues": len(times), "reprises_s": times, "etat_final": f"{st.get('ActiveState')}/{st.get('SubState')}",
             "duree_s": round(time.time() - t0, 1)}
        if st.get("ActiveState") != "active":
            # limite de redémarrages atteinte : se remet-il seul ? (on attend 30 s, puis on le relance à la main)
            time.sleep(30)
            r["etat_apres_30s"] = show(unit, "ActiveState").get("ActiveState")
            sh("systemctl", "reset-failed", unit)
            sh("systemctl", "start", unit)
            time.sleep(5)
            r["relance_manuelle"] = show(unit, "ActiveState").get("ActiveState")
        s = veille.since(m)
        s.pop("detail")
        r["son"] = s
        res[unit] = r
        log(f"  {r}")
        time.sleep(5)
    return res


def page_probe(stop, lat, errs, path="/api/status?log=0", every=1.0):
    while not stop.is_set():
        st, _, dt = http_get(path, 10)
        (lat.append(dt) if st == 200 else errs.append(st))
        stop.wait(every)


def cpu_share(units, secs_fn):
    """Part d'un cœur (%) de chaque unité pendant secs_fn()."""
    a = {u: cpu_ns(u) for u in units}
    t0 = time.monotonic()
    secs_fn()
    dt = time.monotonic() - t0
    return {u.replace("audiopitx-", "").replace(".service", ""): round((cpu_ns(u) - a[u]) / dt / 1e7, 1)
            for u in units}


def essai_charge(veille, secs=60, clients=16, sse=4, listen=2):
    paths = ["/api/status?log=0", "/", "/api/config", "/api/eq", "/api/plugins", "/api/status"]
    stop = threading.Event()
    lat, errs, count = [], [], [0]
    lock = threading.Lock()
    streamed = {"level": 0, "listen": 0}

    def worker():
        while not stop.is_set():
            st, _, dt = http_get(random.choice(paths), 15, raw=True)
            with lock:
                count[0] += 1
                (lat.append(dt) if st == 200 else errs.append(st))

    def stream(path, key):
        try:
            c = http.client.HTTPConnection(PI, PORT, timeout=10)
            c.request("GET", path)
            r = c.getresponse()
            while not stop.is_set():
                b = r.read1(65536) if hasattr(r, "read1") else r.read(4096)
                if not b:
                    break
                with lock:
                    streamed[key] += len(b)
            c.close()
        except (OSError, http.client.HTTPException):
            with lock:
                errs.append("flux " + key)

    m = veille.mark()
    thr = [threading.Thread(target=worker, daemon=True) for _ in range(clients)]
    thr += [threading.Thread(target=stream, args=("/api/level", "level"), daemon=True) for _ in range(sse)]
    thr += [threading.Thread(target=stream, args=("/api/listen", "listen"), daemon=True) for _ in range(listen)]
    log(f"charge : {clients} clients, {sse} indicateurs, {listen} écoutes, {secs} s")
    units = [u for u in ("audiopitx-engine.service", "audiopitx-web.service") if u in active_units()]

    def run():
        for t in thr:
            t.start()
        time.sleep(secs)
        stop.set()
    cpu = cpu_share(units, run)
    for t in thr:
        t.join(20)
    s = veille.since(m)
    s.pop("detail")
    return {"duree_s": secs, "requetes": count[0], "par_s": round(count[0] / secs, 1), "erreurs": len(errs),
            "erreurs_detail": sorted(set(map(str, errs)))[:10], "latence_ms": {"p50": ms(pct(lat, 50)),
            "p95": ms(pct(lat, 95)), "max": ms(max(lat) if lat else None)},
            "ecoute_kbit_s": round(streamed["listen"] * 8 / secs / 1000 / max(listen, 1)),
            "cpu_pct": cpu, "son": s}


def raw(req, timeout=5, read=True):
    """Envoie des octets bruts, rend la ligne de statut (ou ce qui s'est passé)."""
    try:
        s = socket.create_connection((PI, PORT), timeout=timeout)
        s.sendall(req)
        if not read:
            return s
        data = b""
        try:
            while b"\r\n" not in data and len(data) < 4096:
                b = s.recv(4096)
                if not b:
                    break
                data += b
        except socket.timeout:
            s.close()
            return "pas de réponse (connexion gardée ouverte)"
        s.close()
        if not data:
            return "fermée sans réponse"
        line = data.split(b"\r\n", 1)[0].decode("latin-1")
        m = re.match(r"HTTP/\S+ (\d{3})", line)
        return int(m.group(1)) if m else "réponse non HTTP : " + line[:40]
    except OSError as e:
        return "erreur : " + str(e)


def essai_malforme(veille):
    H = b"Host: 127.0.0.1\r\n"
    J = b"X-AudioPiTx: 1\r\nContent-Type: application/json\r\n"

    def post(path, body, extra=b""):
        return (b"POST " + path + b" HTTP/1.1\r\n" + H + J + extra +
                b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
    cases = [
        ("octets au hasard", bytes(random.Random(1).randrange(256) for _ in range(300)) + b"\r\n\r\n"),
        ("ligne de requête absurde", b"GARBAGE\r\n\r\n"),
        ("HTTP/0.9", b"GET /\r\n\r\n"),
        ("méthode PUT", b"PUT /api/config HTTP/1.1\r\n" + H + b"\r\n"),
        ("méthode DELETE", b"DELETE /api/plugins HTTP/1.1\r\n" + H + b"\r\n"),
        ("méthode OPTIONS", b"OPTIONS * HTTP/1.1\r\n" + H + b"\r\n"),
        ("adresse de 70 Ko", b"GET /" + b"a" * 70000 + b" HTTP/1.1\r\n" + H + b"\r\n"),
        ("150 en-têtes", b"GET / HTTP/1.1\r\n" + H + b"".join(b"X-%d: y\r\n" % i for i in range(150)) + b"\r\n"),
        ("en-tête de 70 Ko", b"GET / HTTP/1.1\r\n" + H + b"X-Long: " + b"y" * 70000 + b"\r\n\r\n"),
        ("adresse en UTF-8 invalide", b"GET /\xff\xfe\x00 HTTP/1.1\r\n" + H + b"\r\n"),
        ("remontée de dossier", b"GET /../../../../etc/shadow HTTP/1.1\r\n" + H + b"\r\n"),
        ("remontée encodée", b"GET /%2e%2e/%2e%2e/etc/shadow HTTP/1.1\r\n" + H + b"\r\n"),
        ("remontée dans un plugin", b"GET /plugin/x/../../../../etc/shadow HTTP/1.1\r\n" + H + b"\r\n"),
        ("paramètres absurdes", b"GET /api/status?%%%=&&==&log HTTP/1.1\r\n" + H + b"\r\n"),
        ("nom d'hôte étranger", b"GET /api/status HTTP/1.1\r\nHost: evil.example\r\n\r\n"),
        ("Authorization absurde", b"GET /api/status HTTP/1.1\r\n" + H + b"Authorization: Basic !!!\r\n\r\n"),
        ("POST sans X-AudioPiTx", b"POST /api/config HTTP/1.1\r\n" + H + b"Content-Length: 2\r\n\r\n{}"),
        ("JSON invalide", post(b"/api/config", b"{pas du json")),
        ("JSON qui n'est pas un objet", post(b"/api/config", b"[1, 2, 3]")),
        ("JSON très imbriqué", post(b"/api/config", b"[" * 5000 + b"]" * 5000)),
        ("JSON imbriqué 30 000 fois", post(b"/api/config", b"[" * 30000 + b"]" * 30000)),
        ("valeur refusée (port 99999)", post(b"/api/config", b'{"VBAN_PORT": "99999"}')),
        ("valeur avec retour à la ligne", post(b"/api/config", b'{"VBAN_STREAM": "a\\nVBAN_IP=1.2.3.4"}')),
        ("action inconnue (plugins)", post(b"/api/plugins", b'{"action": "rien"}')),
        ("action inconnue (alimentation)", post(b"/api/power", b'{"action": "rien"}')),
        ("chemin POST inconnu", post(b"/api/inconnu", b"{}")),
        ("Content-Length négatif", b"POST /api/inconnu HTTP/1.1\r\n" + H + J + b"Content-Length: -5\r\n\r\n"),
        ("Content-Length non numérique", b"POST /api/config HTTP/1.1\r\n" + H + J + b"Content-Length: abc\r\n\r\n"),
        ("ZIP de plugin abîmé", b"POST /api/plugins/upload HTTP/1.1\r\n" + H + J +
         b"Content-Type: application/zip\r\nContent-Length: 64\r\n\r\nPK\x03\x04" + bytes(60)),
        ("ZIP annoncé de 2 Go", b"POST /api/plugins/upload HTTP/1.1\r\n" + H + J +
         b"Content-Type: application/zip\r\nContent-Length: 2000000000\r\n\r\nPK"),
        ("corps plus court qu'annoncé", b"POST /api/inconnu HTTP/1.1\r\n" + H + J + b"Content-Length: 1000\r\n\r\n{}"),
    ]
    snap0 = settings_snapshot()
    m = veille.mark()
    res = []
    for name, req in cases:
        r = raw(req, timeout=40 if name == "corps plus court qu'annoncé" else 8)   # délai de la page : 30 s
        alive = http_get("/api/status?log=0", 10)[0] == 200
        res.append({"cas": name, "reponse": r, "page_vivante": alive})
        log(f"malforme : {name} -> {r}{'' if alive else ' ; PAGE MUETTE'}")
    # GET au hasard (ne change rien) : chemins connus abîmés, paramètres au hasard
    rnd = random.Random(2)
    known = ["/", "/api/status", "/api/config", "/api/eq", "/api/plugins", "/api/level", "/api/auth", "/api/console",
             "/plugin/", "/api/backup", "/api/wifi", "/api/storage", "/favicon.ico"]
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789/._-%?=&~!$'()*+,;:@[]"
    fuzz = {}
    for i in range(300):
        p = rnd.choice(known)
        if rnd.random() < 0.7:
            p += "".join(rnd.choice(alphabet) for _ in range(rnd.randrange(1, 40)))
        if p.split("?")[0] in ("/api/level",):
            continue
        st = raw(b"GET " + p.replace(" ", "%20").encode() + b" HTTP/1.1\r\n" + H + b"Connection: close\r\n\r\n", 10)
        fuzz[str(st)] = fuzz.get(str(st), 0) + 1
    s = veille.since(m)
    s.pop("detail")
    return {"cas": res, "hasard_300_get": fuzz, "reglages_changes": snapshot_diff(snap0, settings_snapshot()),
            "page_vivante": http_get("/api/status?log=0", 10)[0] == 200, "son": s}


def essai_inactives(veille, idle=200, half=50, stalled=10):
    pid = web_pid()
    rss0, thr0 = proc_status(pid, "VmRSS"), proc_status(pid, "Threads")
    _, _, lat0 = http_get("/api/status?log=0")
    m = veille.mark()
    socks = []
    for i in range(idle):
        try:
            socks.append(socket.create_connection((PI, PORT), timeout=5))
        except OSError:
            break
    for i in range(half):
        try:
            s = socket.create_connection((PI, PORT), timeout=5)
            s.sendall(b"GET /api/status HTTP/1.1\r\nHost: 127.0.0.1\r\n")   # jamais terminée
            socks.append(s)
        except OSError:
            break
    log(f"inactives : {len(socks)} connexions ouvertes")
    time.sleep(5)
    st, _, lat1 = http_get("/api/status?log=0", 15)
    rss1, thr1 = proc_status(pid, "VmRSS"), proc_status(pid, "Threads")
    time.sleep(35)                                  # après le délai de la page (30 s depuis la 2.28.1)
    st40, _, _ = http_get("/api/status?log=0", 15)
    time.sleep(20)                                  # le serveur les ferme-t-il seul ?
    still = 0
    for s in socks:
        try:
            s.setblocking(False)
            if s.recv(1) == b"":
                continue                            # fermée par le serveur
        except BlockingIOError:
            still += 1
        except OSError:
            continue
    for s in socks:
        s.close()
    time.sleep(3)
    r = {"connexions": len(socks), "page_pendant": st == 200, "page_apres_40s": st40 == 200,
         "latence_avant_ms": ms(lat0),
         "latence_pendant_ms": ms(lat1), "encore_ouvertes_apres_60s": still,
         "fils_avant": thr0, "fils_pendant": thr1, "memoire_avant_mo": round((rss0 or 0) / 1024, 1),
         "memoire_pendant_mo": round((rss1 or 0) / 1024, 1)}
    # écoutes qui ne lisent pas : le serveur garde ~2 s de paquets par écoute, puis jette
    ls = []
    for i in range(stalled):
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        s.connect((PI, PORT))
        s.sendall(b"GET /api/listen HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        ls.append(s)
    cpu = cpu_share(["audiopitx-web.service"], lambda: time.sleep(30))
    st, _, lat2 = http_get("/api/status?log=0", 15)
    rss2 = proc_status(pid, "VmRSS")
    for s in ls:
        s.close()
    time.sleep(10)
    rss3 = proc_status(web_pid(), "VmRSS")
    s_ = veille.since(m)
    s_.pop("detail")
    r.update(ecoutes_bloquees=stalled, page_pendant_ecoutes=st == 200, latence_pendant_ecoutes_ms=ms(lat2),
             cpu_web_pendant_ecoutes_pct=cpu.get("web"), memoire_pendant_ecoutes_mo=round((rss2 or 0) / 1024, 1),
             memoire_apres_mo=round((rss3 or 0) / 1024, 1), meme_processus=web_pid() == pid, son=s_)
    return r


def under_load(veille, label, start, stop_fn, secs):
    """Lance une contrainte, sonde la page chaque seconde, mesure le son, les CPU et la mémoire."""
    stop = threading.Event()
    lat, errs = [], []
    m = veille.mark()
    units = [u for u in ("audiopitx-engine.service", "audiopitx-vban.service", "audiopitx-web.service")
             if u in active_units()]
    p = threading.Thread(target=page_probe, args=(stop, lat, errs), daemon=True)
    minavail = [meminfo()["MemAvailable"]]

    def run():
        ctx = start()
        p.start()
        t0 = time.time()
        while time.time() - t0 < secs:
            minavail.append(meminfo()["MemAvailable"])
            time.sleep(1)
        stop_fn(ctx)
        stop.set()
    log(f"{label} : {secs} s")
    k0 = sh("journalctl", "-k", "-n", "0", "--show-cursor").strip().splitlines()
    cursor = k0[-1].split("cursor: ", 1)[1] if k0 and "cursor: " in k0[-1] else None
    cpu = cpu_share(units, run)
    p.join(15)
    oom = sh("journalctl", "-k", "--no-pager", "-o", "cat", *(["--after-cursor", cursor] if cursor else ["-n", "50"]))
    s = veille.since(m)
    s.pop("detail")
    return {"duree_s": secs, "son": s, "cpu_pct": cpu, "page_latence_ms": {"p50": ms(pct(lat, 50)),
            "p95": ms(pct(lat, 95)), "max": ms(max(lat) if lat else None)}, "page_erreurs": len(errs),
            "memoire_dispo_min_mo": round(min(minavail) / 2**20), "noyau_oom": [l for l in oom.splitlines()
            if "oom" in l.lower() or "out of memory" in l.lower()][:5],
            "actifs_apres": sorted(set(units) - set(active_units()))}


def essai_processeur(veille, secs=90):
    n = os.cpu_count() or 4

    def start():
        return [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(n)]

    def stop(ps):
        for x in ps:
            x.kill()
    r = under_load(veille, f"processeur ({n} cœurs à 100 %)", start, stop, secs)
    r["coeurs"] = n
    return r


def essai_memoire(veille, secs=60, keep_mb=100):
    avail = meminfo()["MemAvailable"]
    take = max(0, avail - keep_mb * 2**20)
    code = (f"import time\nb=[]\nn={take}\nwhile n>0:\n c=min(n,8<<20)\n b.append(bytearray(b'\\x01')*c)\n n-=c\n"
            f"time.sleep({secs + 30})\n")

    def start():
        return subprocess.Popen(["systemd-run", "--scope", "--quiet", "-p", f"MemoryMax={take + 64 * 2**20}",
                                 "-p", "MemorySwapMax=0", sys.executable, "-c", code])

    def stop(p):
        p.kill()
    r = under_load(veille, f"mémoire ({take >> 20} Mo pris)", start, stop, secs)
    r["pris_mo"] = take >> 20
    return r


def essai_disque(veille, mb=256):
    path = "/var/tmp/audiopitx-robustesse.tmp"
    res = {}

    def start():
        res["t0"] = time.time()
        return subprocess.Popen(["sh", "-c", f"dd if=/dev/zero of={path} bs=1M count={mb} conv=fsync 2>/dev/null"
                                 f" && echo 3 > /proc/sys/vm/drop_caches && dd if={path} of=/dev/null bs=1M"
                                 f" 2>/dev/null; echo fini"], stdout=subprocess.PIPE, text=True)

    def stop(p):
        try:
            p.wait(300)
        except subprocess.TimeoutExpired:
            p.kill()
        res["s"] = round(time.time() - res["t0"], 1)
        try:
            os.remove(path)
        except OSError:
            pass
    r = under_load(veille, f"disque ({mb} Mo écrits puis relus)", start, stop, 20)
    r["ecriture_lecture_s"] = res.get("s")
    r["mo"] = mb
    return r


def default_iface():
    m = re.search(r"default via (\S+) dev (\S+)", sh("ip", "route", "show", "default"))
    return (m.group(2), m.group(1)) if m else (None, None)


def wifi_mode():
    try:
        return json.load(open("/run/audiopitx/wifi.json")).get("mode")
    except (OSError, ValueError):
        return None


def ping_ok(gw):
    return subprocess.run(["ping", "-c", "1", "-W", "1", gw], capture_output=True).returncode == 0


def essai_reseau(veille, secs=30, long=False):
    dev, gw = default_iface()
    if not dev:
        return {"erreur": "pas de route par défaut"}
    wifi = dev.startswith("wl")
    # filet de sécurité : le réseau revient même si cet essai s'interrompt
    safety = ["nmcli", "device", "connect", dev] if wifi else ["ip", "link", "set", dev, "up"]
    sh("systemd-run", "--quiet", "--on-active=%d" % (secs + 900 if long else secs + 120), *safety)
    m = veille.mark()
    r0 = restarts()
    log(f"réseau : {dev} coupé {'jusqu au point d accès' if long else str(secs) + ' s'}")
    t0 = time.time()
    if wifi:
        sh("nmcli", "device", "disconnect", dev)
    else:
        sh("ip", "link", "set", dev, "down")
    r = {"interface": dev}
    if long:
        # le service Wi-Fi retente d'abord le réseau connu ; s'il ne revient pas, il ouvre le point d'accès de
        # secours (WIFI_AP_DELAY), puis retente le réseau connu toutes les 5 min : on note ce qui arrive
        ap = back = None
        time.sleep(3)
        while time.time() - t0 < 1000:
            if ap is None and wifi_mode() == "ap":
                ap = time.time() - t0
            if ping_ok(gw):
                back = time.time() - t0
                break
            time.sleep(1)
        r["point_d_acces_apres_s"] = None if ap is None else round(ap)
        r["retour_reseau_s"] = None if back is None else round(back, 1)
        if back is None:
            sh(*safety)
    else:
        time.sleep(secs)
        tu = time.time()
        if wifi:
            sh("nmcli", "device", "connect", dev, timeout=60)
        else:
            sh("ip", "link", "set", dev, "up")
        back = None
        while time.time() - tu < 120:
            if ping_ok(gw):
                back = time.time() - tu
                break
            time.sleep(0.5)
        r["coupure_s"] = secs
        r["reseau_de_retour_s"] = None if back is None else round(back, 1)
        r["mode_wifi"] = wifi_mode()
    time.sleep(10)
    d, _ = status()
    em = (d or {}).get("emitter") or {}
    r["vban_paquets_par_s"] = (d or {}).get("pps")
    r["vban_attendus_par_s"] = em.get("expected_pps") if em.get("vban") else None
    r1 = restarts()
    r["services_redemarres"] = sorted(k for k in r1 if r1[k] > r0.get(k, 0))
    r["services_arretes"] = sorted(set(r0) - set(active_units()))
    s = veille.since(m)
    s.pop("detail")
    r["son"] = s
    return r


def nm(*args, timeout=60):
    try:
        p = subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, "", str(e)


def dns_a(server, name, timeout=3):
    """Adresse IPv4 que le serveur DNS donne pour name (requête faite à la main), ou None."""
    q = struct.pack(">HHHHHH", 0x5A5A, 0x0100, 1, 0, 0, 0)
    q += b"".join(bytes([len(x)]) + x.encode() for x in name.split(".")) + b"\0" + struct.pack(">HH", 1, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(q, (server, 53))
        d = s.recv(1500)
    except OSError:
        return None
    finally:
        s.close()
    try:
        i = len(q)                                        # la réponse recopie la question
        for _ in range(struct.unpack(">H", d[6:8])[0]):
            if d[i] & 0xC0 == 0xC0:
                i += 2
            else:
                while d[i]:
                    i += d[i] + 1
                i += 1
            typ, _cls, _ttl, n = struct.unpack(">HHIH", d[i:i + 10])
            i += 10
            if typ == 1 and n == 4:
                return socket.inet_ntoa(d[i:i + 4])
            i += n
    except (IndexError, struct.error):
        pass
    return None


def http_host(addr, host, path="/", timeout=5):
    """(statut, Location) d'un GET vers addr avec l'en-tête Host donné (test du portail captif)."""
    try:
        c = http.client.HTTPConnection(addr, PORT, timeout=timeout)
        c.request("GET", path, headers={"Host": host})
        r = c.getresponse()
        r.read()
        c.close()
        return r.status, r.getheader("Location")
    except (OSError, http.client.HTTPException) as e:
        return None, str(e)


def wifi_state():
    try:
        return json.load(open("/run/audiopitx/wifi.json"))
    except (OSError, ValueError):
        return {}


def wifi_journal(since):
    """[(heure, message)] du service Wi-Fi depuis since (époque, s)."""
    out = sh("journalctl", "-u", "audiopitx-wifi", "-o", "short-unix", "--no-pager", "--since", "@%d" % int(since))
    res = []
    for line in out.splitlines():
        m = re.match(r"([0-9.]+) \S+ [^:]+: (.*)", line)
        if m and "audiopitx-wifi.service" not in m.group(2):
            res.append((float(m.group(1)), m.group(2)))
    return res


def ap_cycle(journal):
    """(ouverture, fermeture pour l'essai des réseaux connus, réouverture) du point d'accès, lus dans l'ordre."""
    opens = [t for t, msg in journal if msg.startswith("Point d'accès") and "ouvert" in msg]
    closes = [t for t, msg in journal if "essai des réseaux connus" in msg]
    t_open = opens[0] if opens else None
    t_close = next((t for t in closes if t_open is not None and t > t_open), None)
    t_reopen = next((t for t in opens if t_close is not None and t > t_close), None)
    return t_open, t_close, t_reopen


NET_FILES = "md5sum /etc/netplan/* $(ls /etc/NetworkManager/system-connections/* | grep -v audiopitx-ap) 2>/dev/null"


def essai_point_acces(veille, fake="02:00:5e:00:00:01"):
    """Box « disparue » : chaque réseau Wi-Fi connu est lié, en mémoire seulement (nmcli --temporary), à l'adresse
    d'une borne qui n'existe pas. Rien n'est effacé ni écrit sur la carte. On note l'ouverture du point d'accès de
    secours et ce qu'il offre (adresse, page, DNS et portail captif), son premier essai des réseaux connus (raté),
    puis, la box « revenue », le retour seul au réseau connu au prochain essai (toutes les 5 min)."""
    dev, gw = default_iface()
    if not dev or not dev.startswith("wl"):
        return {"erreur": "le Pi doit être en Wi-Fi"}
    rc, out, _ = nm("-t", "-f", "UUID,TYPE", "connection", "show")
    nets = []
    for line in out.splitlines():
        uuid, typ = line.split(":", 1)
        if typ != "802-11-wireless":
            continue
        _, o, _ = nm("-g", "802-11-wireless.mode,802-11-wireless.bssid", "connection", "show", uuid)
        mode, bssid = (o.split("\n") + ["", ""])[:2]
        if mode != "ap":
            nets.append((uuid, bssid.replace("\\", "")))
    if not nets:
        return {"erreur": "aucun réseau Wi-Fi connu"}
    netplan0 = sh("sh", "-c", NET_FILES)          # profil du point d'accès exclu : le service le réécrit
    active = sh("nmcli", "-t", "-g", "GENERAL.CONNECTION", "device", "show", dev).strip()

    def restore():
        for uuid, bssid in nets:
            nm("connection", "modify", "--temporary", uuid, "802-11-wireless.bssid", bssid)
    # filet de sécurité : réseaux remis et reconnexion forcée au bout de 25 min, même si cet essai s'interrompt
    fix = "; ".join(f"nmcli connection modify --temporary {u} 802-11-wireless.bssid '{b}'" for u, b in nets)
    net_unit = "robustesse-filet-%d" % os.getpid()                    # annulé à la fin de l'essai
    sh("systemd-run", "--quiet", "--unit=" + net_unit, "--on-active=1500", "sh", "-c",
       fix + f"; nmcli connection up {nets[0][0]}")
    m = veille.mark()
    r0 = restarts()
    snap0 = settings_snapshot()
    r = {"interface": dev, "reseaux_connus": len(nets), "delai_reglé_s": None}
    try:
        r["delai_reglé_s"] = int(re.search(r'WIFI_AP_DELAY="?(\d+)', open("/etc/default/audiopitx-wifi").read()).group(1))
    except (OSError, AttributeError):
        pass
    log(f"point d'accès : réseaux connus rendus introuvables ({len(nets)})")
    t0 = time.time()
    for uuid, _ in nets:
        nm("connection", "modify", "--temporary", uuid, "802-11-wireless.bssid", fake)
    nm("connection", "down", active)
    events = []
    last = None
    try:
        # 1. ouverture du point d'accès
        t_ap = None
        while time.time() - t0 < 600:
            st = wifi_state()
            if st.get("mode") != last:
                last = st.get("mode")
                events.append((round(time.time() - t0, 1), last))
            if last == "ap":
                t_ap = time.time() - t0
                break
            time.sleep(1)
        r["point_d_acces_apres_s"] = None if t_ap is None else round(t_ap, 1)
        if t_ap is None:
            return r
        st = wifi_state()
        r["raison"] = st.get("ap_reason")
        time.sleep(5)
        info = sh("iw", "dev", dev, "info")
        r["iw"] = {k: (re.search(k + r" (\S+)", info) or [None, None])[1] for k in ("type", "ssid", "channel")}
        r["adresse"] = bool(re.search(r"inet 10\.42\.0\.1/", sh("ip", "-4", "addr", "show", dev)))
        r["page_sur_10.42.0.1"] = http_host("10.42.0.1", "10.42.0.1")[0]
        r["dns_nom_quelconque"] = dns_a("10.42.0.1", "connectivitycheck.gstatic.com")
        r["portail_captif"] = http_host("10.42.0.1", "connectivitycheck.gstatic.com", "/generate_204")
        r["prochain_essai_annonce_s"] = st.get("next_retry_s")
        # 2. premier essai des réseaux connus : ils restent introuvables, le point d'accès doit rouvrir. Pendant
        # l'essai, le service ne publie pas son état : on suit son journal
        t_open = t_close = t_reopen = None
        while time.time() - t0 < t_ap + 420 and t_reopen is None:
            t_open, t_close, t_reopen = ap_cycle(wifi_journal(t0))
            time.sleep(2)
        r["essai_1_apres_ouverture_s"] = None if None in (t_open, t_close) else round(t_close - t_open, 1)
        r["essai_1_ferme_pendant_s"] = None if None in (t_close, t_reopen) else round(t_reopen - t_close, 1)
        # 3. la box revient : retour seul au prochain essai
        restore()
        t_fix = time.time()
        log("point d'accès : réseaux connus remis")
        back = None
        while time.time() - t_fix < 480:
            mode = wifi_state().get("mode")
            if mode != last:
                last = mode
                events.append((round(time.time() - t0, 1), last))
            if mode == "client" and ping_ok(gw):
                back = time.time() - t_fix
                break
            time.sleep(1)
        r["retour_apres_remise_s"] = None if back is None else round(back, 1)
        r["hors_reseau_total_s"] = None if back is None else round(time.time() - t0, 1)
    finally:
        restore()
        time.sleep(5)                                    # état publié après l'essai des réseaux connus
        if not ping_ok(gw):
            nm("connection", "up", nets[0][0], timeout=90)
        sh("systemctl", "stop", net_unit + ".timer")
        r["etats"] = events
    time.sleep(15)
    r["reseaux_inchanges_sur_la_carte"] = sh("sh", "-c", NET_FILES) == netplan0
    r["journal_wifi"] = [(round(t - t0, 1), msg) for t, msg in wifi_journal(t0)][-12:]
    r["reglages_changes"] = snapshot_diff(snap0, settings_snapshot())
    r1 = restarts()
    r["services_redemarres"] = sorted(k for k in r1 if r1[k] > r0.get(k, 0))
    r["services_arretes"] = sorted(set(r0) - set(active_units()))
    s = veille.since(m)
    s.pop("detail")
    r["son"] = s
    return r


class VbanCount:
    """Compte un flux VBAN reçu (n° de trame de l'en-tête) : paquets, trous, désordre."""

    def __init__(self, port):
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as out:       # adresse du Pi sur son réseau, elle seule
            out.connect(("192.0.2.1", 9))                                   # aucun paquet envoyé
            self.s.bind((out.getsockname()[0], port))
        self.s.settimeout(1)
        self.lock = threading.Lock()
        self.pk = self.lost = self.gaps = self.late = self.silent = 0
        self.longest = 0.0
        self.last_nu = self.last_t = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                b = self.s.recv(2048)
            except socket.timeout:
                continue
            if len(b) < 28 or b[:4] != b"VBAN" or b[4] & 0xE0:
                continue
            nu = int.from_bytes(b[24:28], "little")
            now = time.monotonic()
            with self.lock:
                self.pk += 1
                if self.last_nu is not None:
                    d = (nu - self.last_nu) & 0xFFFFFFFF
                    if 1 < d < 1 << 20:
                        self.lost += d - 1
                        self.gaps += 1
                    elif d >= 1 << 31:
                        self.late += 1
                if self.last_t is not None and now - self.last_t > 0.5:
                    self.silent += 1
                    self.longest = max(self.longest, now - self.last_t)
                self.last_nu, self.last_t = nu, now

    def take(self):
        with self.lock:
            d = {"paquets": self.pk, "perdus": self.lost, "trous": self.gaps, "desordre": self.late,
                 "silences": self.silent, "silence_max_s": round(self.longest, 2)}
            self.pk = self.lost = self.gaps = self.late = self.silent = 0
            self.longest = 0.0
            return d


def essai_endurance(veille, secs, out_path, vban_port=None):
    """Page ouverte (statut toutes les 2 s, indicateurs en continu) ; relevé par minute."""
    jl = (os.path.splitext(out_path)[0] if out_path else "robustesse") + "-endurance.jsonl"
    stop = threading.Event()
    lat, errs = [], []
    lock = threading.Lock()

    def page():
        while not stop.is_set():
            st, _, dt = http_get("/api/status?log=0", 10)
            with lock:
                (lat.append(dt) if st == 200 else errs.append(st))
            stop.wait(2)

    def level():
        while not stop.is_set():
            try:
                c = http.client.HTTPConnection(PI, PORT, timeout=10)
                c.request("GET", "/api/level")
                r = c.getresponse()
                while not stop.is_set() and r.read1(4096):
                    pass
                c.close()
            except (OSError, http.client.HTTPException):
                with lock:
                    errs.append("indicateurs")
                stop.wait(2)
    threading.Thread(target=page, daemon=True).start()
    threading.Thread(target=level, daemon=True).start()
    vb = VbanCount(vban_port) if vban_port else None
    units = active_units()
    r_start = restarts()
    t0 = time.time()
    m = veille.mark()
    rows = []
    cpu0 = {u: cpu_ns(u) for u in units}
    tm = time.monotonic()
    log(f"endurance : {secs} s, relevés dans {jl}")
    with open(jl, "a") as f:
        while time.time() - t0 < secs:
            stop.wait(60)
            d, dt = status(timeout=15)
            em = (d or {}).get("emitter") or {}
            now = time.monotonic()
            mi = meminfo()
            with lock:
                l, e = list(lat), list(errs)
                lat.clear()
                errs.clear()
            cpu1 = {u: cpu_ns(u) for u in units}
            s = veille.since(m)
            m = veille.mark()
            row = {"t": round(time.time()), "min": round((time.time() - t0) / 60, 1),
                   "xruns": s["xruns"], "trous": s["trous"], "trou_max_s": s["trou_max_s"],
                   "stall": em.get("stall"), "frames": em.get("frames"), "pps": (d or {}).get("pps"),
                   "temp_c": temp_c(), "throttled": throttled(), "load1": float(open("/proc/loadavg").read().split()[0]),
                   "mem_dispo_mo": round(mi["MemAvailable"] / 2**20, 1),
                   "page_p50_ms": ms(pct(l, 50)), "page_max_ms": ms(max(l) if l else None), "page_erreurs": len(e),
                   "mem_mo": {u.replace("audiopitx-", "").replace(".service", ""): round((mem_unit(u) or 0) / 2**20, 1)
                              for u in units},
                   "cpu_pct": {u.replace("audiopitx-", "").replace(".service", ""):
                               round((cpu1[u] - cpu0[u]) / (now - tm) / 1e7, 1) for u in units}}
            if vb:
                row["vban_recu"] = vb.take()
            cpu0, tm = cpu1, now
            rows.append(row)
            f.write(json.dumps(row) + "\n")
            f.flush()
    stop.set()
    r_end = restarts()
    first, last = rows[0] if rows else {}, rows[-1] if rows else {}

    def slope(name):
        """Pente de la mémoire d'une unité (Mo/h), sur la seconde moitié (après la mise en route)."""
        pts = [(r["min"], r["mem_mo"].get(name)) for r in rows[len(rows) // 2:] if r["mem_mo"].get(name) is not None]
        if len(pts) < 3:
            return None
        mx = statistics.mean(p[0] for p in pts)
        my = statistics.mean(p[1] for p in pts)
        den = sum((p[0] - mx) ** 2 for p in pts)
        return round(sum((p[0] - mx) * (p[1] - my) for p in pts) / den * 60, 2) if den else None
    names = sorted(first.get("mem_mo", {}))
    summary = {
        "duree_h": round((time.time() - t0) / 3600, 2), "releves": len(rows),
        "xruns": sum(r["xruns"] for r in rows), "trous": sum(r["trous"] for r in rows),
        "trou_max_s": max((r["trou_max_s"] for r in rows), default=0),
        "redemarrages": {u: r_end.get(u, 0) - r_start.get(u, 0) for u in r_end if r_end.get(u, 0) != r_start.get(u, 0)},
        "arretes": sorted(set(units) - set(active_units())),
        "temp_max_c": max((r["temp_c"] or 0 for r in rows), default=None),
        "throttled_vu": sorted({hex(r["throttled"]) for r in rows if r["throttled"]}),
        "mem_dispo_mo": {"debut": first.get("mem_dispo_mo"), "fin": last.get("mem_dispo_mo"),
                         "min": min((r["mem_dispo_mo"] for r in rows), default=None)},
        "mem_unites_mo": {n: {"debut": first["mem_mo"].get(n), "fin": last["mem_mo"].get(n), "pente_mo_h": slope(n)}
                          for n in names},
        "cpu_moyen_pct": {n: round(statistics.mean(r["cpu_pct"].get(n, 0) for r in rows), 1) for n in names}
        if rows else {},
        "page_p50_ms": pct([r["page_p50_ms"] for r in rows if r["page_p50_ms"]], 50),
        "page_max_ms": max((r["page_max_ms"] or 0 for r in rows), default=None),
        "page_erreurs": sum(r["page_erreurs"] for r in rows),
        "releves_fichier": jl,
    }
    if vb:
        tot = {k: sum(r["vban_recu"][k] for r in rows) for k in ("paquets", "perdus", "trous", "desordre", "silences")}
        tot["silence_max_s"] = max((r["vban_recu"]["silence_max_s"] for r in rows), default=0)
        tot["minutes_avec_pertes"] = sum(1 for r in rows if r["vban_recu"]["perdus"])
        summary["vban_recu"] = tot
    return summary


def essai_redemarrage(host):
    """Depuis un autre ordinateur : redémarrage par la page (POST /api/power), retour mesuré de l'extérieur."""
    snap0 = settings_snapshot(host)
    d, _ = status(host)
    st, _ = http_post("/api/power", {"action": "reboot"}, host=host)
    t0 = time.time()
    if st != 200:
        return {"erreur": f"redémarrage refusé ({st})"}
    log("redémarrage demandé")
    down = None
    while time.time() - t0 < 120:
        if http_get("/api/status?log=0", 2, host)[0] is None:
            down = time.time() - t0
            break
        time.sleep(0.5)
    up = audio = None
    f0 = None
    while time.time() - t0 < 600:
        d, _ = status(host, 3)
        if d:
            up = up or time.time() - t0
            em = d.get("emitter") or {}
            fr = em.get("frames")
            if fr is not None and not em.get("stall"):
                if f0 is not None and fr != f0:
                    audio = time.time() - t0
                    break
                f0 = fr
        time.sleep(1)
    time.sleep(30)                                  # les plugins et les flux démarrent après la page
    d, _ = status(host)
    snap1 = settings_snapshot(host)
    return {"page_coupee_apres_s": None if down is None else round(down, 1),
            "page_de_retour_s": None if up is None else round(up, 1),
            "son_de_retour_s": None if audio is None else round(audio, 1),
            "reglages_changes": snapshot_diff(snap0, snap1),
            "sante_apres": {f.get("id"): f.get("state") for f in (((d or {}).get("health") or {}).get("flows") or [])
                            if isinstance(f, dict)} if d else None}


# ---------------------------------------------------------------- principal

ESSAIS = ["services", "rafale", "charge", "malforme", "inactives", "processeur", "memoire", "disque", "reseau",
          "reseau-long", "point-acces", "endurance", "redemarrage"]


def main():
    global PI
    if "--veille" in sys.argv:
        return veille_process()
    ap = argparse.ArgumentParser(description="Essais de robustesse d'AudioPiTx")
    ap.add_argument("essais", nargs="+", choices=ESSAIS)
    ap.add_argument("-o", "--sortie", help="résultats (JSON)")
    ap.add_argument("--pi", help="adresse du Pi (redemarrage, depuis un autre ordinateur)")
    ap.add_argument("--duree", type=int, default=8 * 3600, help="endurance, en secondes (défaut 8 h)")
    ap.add_argument("--vban-port", type=int, help="endurance : port où compter un flux VBAN reçu")
    a = ap.parse_args()
    out = {"debut": time.strftime("%Y-%m-%d %H:%M:%S"), "essais": {}}
    if a.essais == ["redemarrage"]:
        PI = a.pi or PI
        out["essais"]["redemarrage"] = essai_redemarrage(PI)
    else:
        if os.geteuid() != 0:
            sys.exit("à lancer en root (sudo) sur le Pi")
        d, _ = status()
        out["pi"] = {"nom": os.uname().nodename, "machine": os.uname().machine,
                     "modele": open("/proc/device-tree/model").read().strip("\0") if os.path.exists(
                         "/proc/device-tree/model") else None,
                     "page": (d or {}).get("version"), "projet": (d or {}).get("release"),
                     "moteur": ((d or {}).get("emitter") or {}).get("version"),
                     "services": active_units(), "throttled_avant": throttled(), "temp_c": temp_c()}
        veille = Veille()
        time.sleep(2)
        fns = {"services": essai_services, "rafale": essai_rafale, "charge": essai_charge,
               "malforme": essai_malforme, "inactives": essai_inactives, "processeur": essai_processeur,
               "memoire": essai_memoire, "disque": essai_disque, "reseau": essai_reseau,
               "reseau-long": lambda v: essai_reseau(v, long=True), "point-acces": essai_point_acces,
               "endurance": lambda v: essai_endurance(v, a.duree, a.sortie, a.vban_port)}
        for e in a.essais:
            try:
                out["essais"][e] = fns[e](veille)
            except Exception as ex:                 # un essai raté n'arrête pas les suivants
                out["essais"][e] = {"erreur": repr(ex)}
            log(f"{e} : {json.dumps(out['essais'][e], ensure_ascii=False)[:400]}")
            if a.sortie:
                json.dump(out, open(a.sortie, "w"), ensure_ascii=False, indent=1)
            time.sleep(5)
        veille.stop()
        out["pi"]["throttled_apres"] = throttled()
    out["fin"] = time.strftime("%Y-%m-%d %H:%M:%S")
    if a.sortie:
        json.dump(out, open(a.sortie, "w"), ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
