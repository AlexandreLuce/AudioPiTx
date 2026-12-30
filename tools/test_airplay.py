#!/usr/bin/env python3
"""Flux AirPlay, sans matériel : récepteurs d'essai écrits à part du service, source audio connue trame par trame.

- son reçu identique à la source au bit près, numéros et heures RTP suivis, renvoi des paquets perdus ;
- heure de lecture = heure de capture + retard réglé, la même sur deux appareils à la fois ;
- moteur arrêté, son sauté, autre fréquence : silence, et l'heure reste juste ;
- mot de passe, volume, appareil occupé, coupure (reprise), arrêt chez l'appareil (pas de reprise) ;
- réseau coupé pendant l'échange, conversion impossible, coupure de courant, interface réseau recréée ;
- réponses mDNS et RTSP abîmées.

Avec --shairport (Linux, shairport-sync et avahi-daemon installés, droits root) : le service trouve un vrai récepteur
AirPlay sur le réseau et lui envoie le son ; ce que shairport-sync restitue est comparé à la source.

Usage : python3 tools/test_airplay.py [-v] [son] [refus] [coupures] [ffmpeg] [soxr] [mdns] [--shairport]"""
import hashlib, importlib.util, json, os, random, re, shutil, socket, struct, subprocess, sys, tempfile, threading, time, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(ROOT, "engine"), os.path.join(ROOT, "airplay")]
import audiopitx_bus as bus  # noqa: E402

VERBOSE = "-v" in sys.argv[1:]
FAILS = []


def check(name, ok, detail=""):
    if VERBOSE or not ok:
        print(f"{name:<86} {'OK' if ok else 'ÉCHEC'}{'  ' + str(detail)[-1200:] if not ok else ''}", flush=True)
    if not ok:
        FAILS.append(name)
    return ok


def wait_for(pred, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        r = pred()
        if r:
            return r
        time.sleep(0.02)
    return pred()


# ---------------------------------------------------------------- source : flux commun simulé

class Source:
    """Trame i du flux : gauche et droite tirées de i (16 bits utiles), captée à t0 + i / rate."""

    def __init__(self, rate=44100):
        self.rate, self.t0, self.on, self.skip = rate, time.monotonic(), True, 0
        rnd = random.Random(5)
        self.n = 1 << 16
        self.pcm = b"".join(struct.pack("<hh", rnd.randint(-30000, 30000), rnd.randint(-30000, 30000)) for _ in range(self.n))
        self.s32 = b"".join(b"\0\0" + self.pcm[i:i + 2] for i in range(0, len(self.pcm), 2))

    def part(self, buf, size, i, n):
        i %= self.n
        out = buf[i * size:(i + n) * size]
        while len(out) < n * size:
            out += buf[:n * size - len(out)]
        return out

    def reader(self, *a, **k):
        return Reader(self)


class Reader:
    def __init__(self, src):
        self.src, self.pos, self.rate = src, None, None

    def read(self, secs, timeout):
        s, end = self.src, time.monotonic() + timeout
        while time.monotonic() < end:
            now = int((time.monotonic() - s.t0) * s.rate)
            if self.rate != s.rate:
                self.pos, self.rate = max(now, 0), s.rate
            n = int(s.rate * secs)
            if not s.on:
                self.pos = None
            elif self.pos is None:
                self.pos = now
            elif now - self.pos >= n:
                lost, s.skip = s.skip, 0
                self.pos += lost
                if now - self.pos < n:                      # le son sauté n'est pas encore passé
                    continue
                i, self.pos = self.pos, self.pos + n
                return bus.Block(s.part(s.s32, 8, i, n), n, s.rate, 2, 24, i, s.t0 + i / s.rate, lost, lost > 0)
            time.sleep(0.002)
        return None

    def close(self):
        pass


# ---------------------------------------------------------------- récepteur AirPlay d'essai

def alac_unpack(b):
    """Trame ALAC non compressée -> PCM gros-boutiste ; vérifie l'en-tête bit par bit."""
    bits = "".join(f"{x:08b}" for x in b[:3])
    assert bits[:3] == "001" and bits[3:19] == "0" * 16 and bits[19:23] == "0001", bits
    v = int.from_bytes(b, "big")
    n = len(b) * 8 - 23
    pcm = (v & ((1 << n) - 1)) >> (n - 352 * 32)
    assert (v >> (n - 352 * 32 - 3)) & 7 == 7, "fin de trame"
    return pcm.to_bytes(352 * 4, "big")


# md5("iTunes:essai:MOT DE PASSE"), calculé à part (md5sum) : un appareil garde cette empreinte, pas le mot de passe
HA1 = {"sésame": "343d4b002af36314c674d2c69d435406", "x": "dcd5b8395421f451cdd8c222d1e61899"}


class Receiver:
    def __init__(self, password="", busy=False, lose=0.0, volume="-15.000000", codec="alac", mute=None, raw=None, fixed=False,
                 host="127.0.0.1"):
        self.host = host
        self.password, self.busy, self.lose, self.volume, self.codec = password, busy, lose, volume, codec
        self.fixed, self.nonce = fixed, "abc123"            # volume refusé ; valeur du mot de passe, changée par l'essai
        self.mute, self.raw = mute, raw                     # demande laissée sans réponse ; réponse abîmée à tout
        self.srv = socket.create_server((host, 0))
        self.port = self.srv.getsockname()[1]
        self.udp = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(3)]    # son, contrôle, heure
        for s in self.udp:
            s.bind((host, 0))
            s.settimeout(0.5)
        self.calls, self.sessions, self.conn, self.peer = [], 0, None, None
        self.titles = []
        self.clear()
        self.rnd = random.Random(3)
        for fn in (self.serve, self.audio, self.control, self.clock):
            threading.Thread(target=fn, daemon=True).start()

    def clear(self):
        self.pk, self.syncs, self.first, self.offsets, self.resent, self.lost = {}, [], None, [], 0, set()
        self.info = None

    def txt(self, **k):
        return {"et": "0,1", "cn": "0,1" if self.codec == "alac" else "0", "md": "0,1,2", "am": "Essai1,1", "tp": "UDP", **k}

    def serve(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self.talk, args=(c,), daemon=True).start()

    def talk(self, c):
        f = c.makefile("rb")
        try:
            while True:
                line = f.readline().decode().split()
                nonce = self.nonce
                if not line:
                    return
                method, uri = line[0], line[1]
                h = {}
                while True:
                    x = f.readline().decode().strip()
                    if not x:
                        break
                    k, v = x.split(": ", 1)
                    h[k.lower()] = v
                body = f.read(int(h.get("content-length", 0)))
                self.calls.append((method, uri, body))
                if self.raw is not None:
                    c.sendall(self.raw)
                    continue
                if method == self.mute:
                    continue
                code, extra, out = 200, {}, b""
                if self.password:
                    def md(s):
                        return hashlib.md5(s.encode()).hexdigest()
                    a = dict(re.findall(r'(\w+)="([^"]*)"', h.get("authorization", "")))
                    want = md(f"{HA1[self.password]}:{nonce}:{md(method + ':' + uri)}")
                    if a.get("username") != "iTunes" or a.get("response") != want:
                        code, extra = 401, {"WWW-Authenticate": f'Digest nonce="{nonce}", realm="essai"'}
                if code == 200 and method == "ANNOUNCE":
                    if self.busy:
                        code = 453
                    assert ((b"AppleLossless" in body) == (self.codec == "alac")) and b"\r\n" in body
                    self.conn = c
                elif code == 200 and method == "SETUP":
                    p = dict(x.split("=") for x in h["transport"].split(";") if "=" in x)
                    self.peer = int(p["control_port"]), int(p["timing_port"])
                    self.clear()
                    self.sessions += 1
                    ports = [s.getsockname()[1] for s in self.udp]
                    extra = {"Session": "1", "Transport": f"RTP/AVP/UDP;unicast;mode=record;server_port={ports[0]};"
                                                          f"control_port={ports[1]};timing_port={ports[2]}"}
                elif code == 200 and method == "RECORD":
                    self.info = tuple(int(x) for x in re.findall(r"=(\d+)", h["rtp-info"]))
                    extra = {"Audio-Latency": "11025"}
                elif method == "SET_PARAMETER" and body.startswith(b"volume") and self.fixed:
                    code = 455
                elif code == 200 and method == "SET_PARAMETER" and body.startswith(b"volume"):
                    self.volume = body.decode().split(":")[1].strip()
                elif method == "SET_PARAMETER":
                    self.titles.append(body)
                elif method == "GET_PARAMETER":
                    out = f"volume: {self.volume}\r\n".encode()
                c.sendall((f"RTSP/1.0 {code} X\r\nCSeq: {h['cseq']}\r\nContent-Length: {len(out)}\r\n"
                           + "".join(f"{k}: {v}\r\n" for k, v in extra.items()) + "\r\n").encode() + out)
        except OSError:
            pass
        finally:
            f.close()
            c.close()

    def take(self, d):
        _, _, seq, ts, _ = struct.unpack(">BBHII", d[:12])
        pcm = alac_unpack(d[12:]) if self.codec == "alac" else d[12:]
        self.pk[ts] = (seq, pcm)

    def audio(self):
        while True:
            try:
                d, a = self.udp[0].recvfrom(4096)
            except TimeoutError:
                continue
            except OSError:
                return
            if self.first is None:
                self.first = d[1], *struct.unpack(">HI", d[2:8])
            elif self.lose and self.rnd.random() < self.lose:         # paquet perdu, puis redemandé
                self.lost.add(d[2:4])
                self.udp[1].sendto(b"\x80\xd5\0\1" + d[2:4] + b"\0\1", (self.host, self.peer[0]))
                continue
            self.take(d)

    def control(self):
        while True:
            try:
                d, a = self.udp[1].recvfrom(4096)
            except TimeoutError:
                continue
            except OSError:
                return
            if d[1] == 0xD6:
                assert d[2:4] == d[6:8]
                self.resent += 1
                self.take(d[4:])
            elif d[1] == 0xD4:
                self.syncs.append((d[0], *struct.unpack(">IIII", d[4:20])))

    def clock(self):
        """Demande l'heure comme un vrai appareil ; écart entre son horloge (time.monotonic) et celle du service."""
        while True:
            time.sleep(0.2)
            if not self.peer:
                continue
            t1 = time.monotonic()
            try:
                self.udp[2].sendto(b"\x80\xd2\0\7" + bytes(20) + struct.pack(">II", 7, 9), (self.host, self.peer[1]))
                d = self.udp[2].recv(100)
            except OSError:
                continue
            t2 = time.monotonic()
            if len(d) != 32 or d[1] != 0xD3 or struct.unpack(">II", d[8:16]) != (7, 9):
                self.offsets.append(None)
                continue
            s, f = struct.unpack(">II", d[24:32])
            self.offsets.append(s + f / 2 ** 32 - (t1 + t2) / 2)

    def play_time(self, ts, sync=-1):
        """Heure (time.monotonic) à laquelle cet appareil joue la trame RTP ts."""
        _, _, sec, frac, now = self.syncs[sync]
        off = sorted(o for o in self.offsets if o)[len(self.offsets) // 2]
        lat = (now - self.syncs[sync][1]) & 0xFFFFFFFF
        behind = ((ts - now + (1 << 31)) & 0xFFFFFFFF) - (1 << 31)
        return sec + frac / 2 ** 32 - off + (behind + lat + 11025) / 44100

    def pcm(self):
        """Son reçu, dans l'ordre : (première heure RTP, PCM petit-boutiste, trous)."""
        if not self.pk:
            return 0, b"", 0
        ts0 = self.first[2]
        keys = sorted(self.pk, key=lambda t: (t - ts0) & 0xFFFFFFFF)
        holes = sum((b - a) & 0xFFFFFFFF != 352 for a, b in zip(keys, keys[1:]))
        be = b"".join(self.pk[k][1] for k in keys)
        le = bytearray(len(be))
        le[0::2], le[1::2] = be[1::2], be[0::2]
        return keys[0], bytes(le), holes

    def close(self, abrupt):
        if abrupt:                                          # comme un appareil débranché puis revenu : RST
            self.conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if os.name == "nt" else "ii", 1, 0))
            self.conn.shutdown(socket.SHUT_RD)              # réveille talk(), qui ferme
        else:
            self.conn.shutdown(socket.SHUT_RDWR)


def locate(src, pcm):
    """Trame de la source où commence pcm, si pcm la suit au bit près."""
    two = src.pcm + src.pcm
    at = two.find(pcm[:64])
    if at < 0 or at % 4:
        return None
    i, n = at // 4, len(pcm) // 4
    return i if src.part(src.pcm, 4, i, n) == pcm else None


def load(src, ffmpeg=None, delay=2000):
    T = tempfile.mkdtemp(prefix="airplay-")
    spec = importlib.util.spec_from_file_location("ap_" + os.path.basename(T).replace("-", "_"), os.path.join(ROOT, "airplay", "audiopitx_airplay.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.STATE_DIR = m.RUN_DIR = T
    m.STATUS = os.path.join(T, "status.json")
    m.FFMPEG, m.SOXR = ffmpeg, False
    m.CFG = {"name": "Essai", "delay": delay, "port": 0}
    if src:
        m.apbus = type("Bus", (), {"Reader": staticmethod(src.reader), "to_s16": staticmethod(bus.to_s16)})
    m.log.setLevel("INFO" if VERBOSE else "CRITICAL")
    m.STREAM = m.Stream()
    m.MANAGER = m.Manager()
    return m


def state(m, did):
    return next(x for x in m.MANAGER.status() if x["id"] == did)


def play(m, did, rx, **k):
    m.MANAGER.seen(did, "Appareil " + did, "127.0.0.1", rx.port, rx.txt())
    return m.MANAGER.play(did, **k)


# ---------------------------------------------------------------- essais

def test_sound():
    src = Source()
    m = load(src)
    a, b, c = Receiver(), Receiver(lose=0.05, codec="pcm"), Receiver(password="sésame")
    check("lecture demandée", play(m, "A", a) == "" and play(m, "B", b) == "" and play(m, "C", c, password="sésame") == "")
    ok = wait_for(lambda: all(state(m, x)["state"] == "playing" for x in "ABC"), 10)
    check("trois appareils en lecture, dont un à mot de passe", ok, m.MANAGER.status())
    time.sleep(4)
    pos = {}
    for n, r in (("A", a), ("B (5 % de pertes, PCM)", b), ("C", c)):
        ts, pcm, holes = r.pcm()
        i = locate(src, pcm)
        check(f"{n} : au bit près, sans trou", i is not None and not holes and len(pcm) > 3 * 44100 * 4, f"{i} {len(pcm) // 4} {holes}")
        check(f"{n} : premier paquet marqué, comme annoncé", r.first[0] == 0xE0 and (r.first[1:] == r.info), f"{r.first} {r.info}")
        good = [o for o in r.offsets if o]
        check(f"{n} : heure du Pi donnée", len(good) == len(r.offsets) > 5 and max(good) - min(good) < 0.02, r.offsets[:5])
        check(f"{n} : horloge envoyée chaque seconde", r.syncs[0][0] == 0x90 and len(r.syncs) >= 4 and all(s[0] == 0x80 for s in r.syncs[1:]), r.syncs)
        if i is not None:
            pos[n[0]] = r.play_time(ts), i, ts
            t = src.t0 + i / 44100
            t += round((r.play_time(ts) - 2 - t) * 44100 / src.n) * src.n / 44100       # le contenu se répète
            d = r.play_time(ts) - t
            check(f"{n} : joué 2 s après la capture, à 5 ms près", abs(d - 2) < 0.005, f"{d:.4f}")
    if len(pos) == 3:
        def at(n):
            t, i, ts = pos[n]
            return t - ts / 44100
        w = 2 ** 32 / 44100
        gaps = [(at(x) - at("A") + w / 2) % w - w / 2 for x in "BC"]
        check("appareils ensemble (écart < 2 ms)", all(abs(g) < 0.002 for g in gaps), gaps)
    check("paquets perdus renvoyés", b.resent == len(b.lost) > 5 and state(m, "B")["resent"] >= len(b.lost), f"{b.resent} {len(b.lost)}")
    check("volume de l'appareil gardé", state(m, "A")["volume"] == 50 and abs(float(a.volume) + 15) < 0.01, a.volume)
    m.MANAGER.set_volume("A", 80)
    check("volume réglé", wait_for(lambda: abs(float(a.volume) + 6) < 0.01, 3), a.volume)
    m.MANAGER.set_volume("A", 0)
    check("volume à zéro : muet", wait_for(lambda: float(a.volume) == -144, 3), a.volume)
    check("titre envoyé", any("Entrée ligne".encode() in t for t in a.titles), a.titles)
    # moteur arrêté 2 s, puis son sauté : silence, même horloge
    base = a.play_time(a.first[2])
    src.on = False
    time.sleep(2)
    src.on = True
    time.sleep(1)
    src.skip = 4410
    time.sleep(2)
    ts, pcm, holes = a.pcm()
    tail = pcm[-(44100 * 4):]
    i = locate(src, tail)
    t = a.play_time(ts) + (len(pcm) - len(tail)) / 4 / 44100
    d = None
    if i is not None:
        c0 = src.t0 + i / 44100
        c0 += round((t - 2 - c0) * 44100 / src.n) * src.n / 44100
        d = t - c0
    check("après une panne du moteur et un son sauté : au bit près, toujours 2 s", d and abs(d - 2) < 0.02 and not holes, f"{i} {d} {holes}")
    check("panne : du silence", bytes(44100 * 4) in pcm)
    check("horloge sans saut", abs(a.play_time(a.first[2]) - base) < 0.01, a.play_time(a.first[2]) - base)
    # valeur du mot de passe changée par l'appareil en cours d'écoute ; autre adresse du même appareil
    c.nonce = "def456"
    m.MANAGER.set_volume("C", 60)
    check("mot de passe redemandé en cours d'écoute : redonné", wait_for(lambda: abs(float(c.volume) + 12) < 0.01, 3)
          and state(m, "C")["state"] == "playing", (c.volume, state(m, "C")))
    m.MANAGER.seen("A", "A", "192.0.2.9", 9, a.txt())
    n = len(a.offsets)
    m.MANAGER.gone("A", "192.0.2.9")
    check("deuxième adresse du même appareil : la première garde le son et l'heure", state(m, "A")["ip"] == "127.0.0.1"
          and wait_for(lambda: len(a.offsets) > n + 2, 3) and None not in a.offsets[n:], (state(m, "A"), a.offsets[n:]))
    # arrêt, coupures
    t = time.monotonic()
    check("arrêt", m.MANAGER.stop("A") == "" and state(m, "A")["state"] == "idle" and a.calls[-1][0] == "TEARDOWN", a.calls[-2:])
    check("arrêt rapide", time.monotonic() - t < 2)
    n = len(a.pk)
    time.sleep(0.3)
    check("plus aucun paquet après l'arrêt", len(a.pk) <= n + 1, len(a.pk) - n)
    b.close(True)
    check("coupure : nouvel essai", wait_for(lambda: b.sessions == 2 and state(m, "B")["state"] == "playing", 8), state(m, "B"))
    check("coupure comptée", state(m, "B")["relaunches"] == 1, state(m, "B"))
    c.close(False)
    check("arrêté chez l'appareil : pas de reprise", wait_for(lambda: not state(m, "C")["desired"], 5) and "arrêté" in state(m, "C")["note"], state(m, "C"))
    m.MANAGER.save()
    f = os.path.join(m.STATE_DIR, "devices.json")       # lecture commencée il y a 3 h, service tué net à l'instant
    saved = json.load(open(f, encoding="utf-8"))
    for v in saved.values():
        v["t"] -= 3 * 3600
    json.dump(saved, open(f, "w", encoding="utf-8"))
    open(m.STATUS, "w").close()
    m2 = load(src)
    m2.STATUS = m.STATUS
    m2.STATE_DIR = m.STATE_DIR
    m2.MANAGER = m2.Manager.__new__(m2.Manager)
    m2.MANAGER.__init__()
    m2.MANAGER.file = os.path.join(m.STATE_DIR, "devices.json")
    m.MANAGER.stop("B")
    check("plus personne : flux arrêté", wait_for(lambda: not m.STREAM.ready.is_set() and not m.STREAM.live, 3))
    m2.MANAGER.seen("B", "B", "127.0.0.1", b.port, b.txt())
    check("service tué net : lecture reprise, même commencée il y a 3 h", wait_for(lambda: state(m2, "B")["state"] == "playing", 8), state(m2, "B"))
    m2.MANAGER.seen("C", "C", "127.0.0.1", c.port, c.txt(pw="true"))
    check("mot de passe gardé, pas montré", state(m2, "C")["password"] is True and "sésame" not in str(m2.MANAGER.status()))
    check("appareil arrêté : pas repris", not state(m2, "C")["desired"])
    m2.MANAGER.stop_all()
    for x in (m, m2):
        x.STOP.set()


def test_refusals():
    m = load(Source())
    pw, busy = Receiver(password="x"), Receiver(busy=True)
    play(m, "P", pw, password="faux")
    check("mauvais mot de passe : refus, sans insister", wait_for(lambda: state(m, "P")["error"], 5) == "mot de passe refusé"
          and not state(m, "P")["desired"], state(m, "P"))
    m.MANAGER.seen("Q", "Q", "127.0.0.1", pw.port, pw.txt(pw="true"))
    check("mot de passe absent : demandé", m.MANAGER.play("Q") == "mot de passe demandé par l'appareil")
    play(m, "O", busy)
    check("appareil occupé : nouvel essai plus tard", wait_for(lambda: state(m, "O")["state"] == "retry", 5) and "occupé" in state(m, "O")["error"], state(m, "O"))
    t = time.monotonic()
    m.MANAGER.stop("O")
    check("arrêt pendant l'attente : immédiat", time.monotonic() - t < 1.5 and state(m, "O")["state"] == "idle", state(m, "O"))
    for did, txt, word in (("H", {"am": "AudioAccessory5,1"}, "HomePod"), ("T", {"am": "AppleTV14,1", "sf": "0x244"}, "code"),
                           ("Z", {"tp": "TCP"}, "TCP")):
        m.MANAGER.seen(did, did, "127.0.0.1", 9, {**pw.txt(), **txt})
        check(f"{txt} : annoncé non pris en charge", word in m.MANAGER.play(did) and word in state(m, did)["unsupported"], state(m, did))
    dead = socket.create_server(("127.0.0.1", 0))
    port = dead.getsockname()[1]
    dead.close()
    m.MANAGER.seen("D", "D", "127.0.0.1", port, pw.txt())
    m.MANAGER.play("D")
    check("appareil éteint : nouveaux essais", wait_for(lambda: state(m, "D")["state"] == "retry", 8) and state(m, "D")["desired"], state(m, "D"))
    raws = [b"\r\n\r\n", b"RTSP/1.0 200 OK\r\nContent-Length: 99999999\r\n\r\n", b"RTSP/1.0 200 OK\r\nContent-Length: -1\r\n\r\n",
            b"\xff\xfe\0\r\n\r\n", b"RTSP/1.0 200 OK\r\nTransport: server_port=0\r\n\r\n", b"RTSP/1.0 200 OK\r\nTransport: ;;=;server_port=x\r\n\r\n",
            b"x" * 200000]
    for i, raw in enumerate(raws):
        play(m, f"R{i}", Receiver(raw=raw))
    ok = wait_for(lambda: all(state(m, f"R{i}")["error"] for i in range(len(raws))), 15)
    check("réponses abîmées : une erreur lisible, rien d'autre", ok and all(len(state(m, f"R{i}")["error"]) < 80 for i in range(len(raws))),
          [state(m, f"R{i}")["error"] for i in range(len(raws))])
    m.MANAGER.stop_all()
    fx = Receiver(fixed=True)
    play(m, "V", fx)
    check("volume refusé par l'appareil : joue quand même", wait_for(lambda: state(m, "V")["state"] == "playing", 8), state(m, "V"))
    m.MANAGER.stop_all()
    q = Receiver(mute="GET_PARAMETER")
    play(m, "M", q)
    check("appareil muet sur une demande facultative : joue quand même", wait_for(lambda: state(m, "M")["state"] == "playing", 20)
          and state(m, "M")["volume"] == 30, state(m, "M"))
    m.MANAGER.stop_all()
    src = Source(48000)
    m2 = load(src)
    play(m2, "F", Receiver())
    check("sans ffmpeg, source à 48 kHz : dit clairement", wait_for(lambda: "ffmpeg" in state(m2, "F")["error"], 10), state(m2, "F"))
    m2.MANAGER.stop_all()
    for x in (m, m2):
        x.STOP.set()


def test_cuts():
    m = load(Source())
    m.KEEPALIVE_S = 0.3
    m.Rtsp.__init__.__defaults__ = ("", 1)                  # appareil muet : 1 s d'attente au lieu de 6

    def count(r, method):
        return sum(c[0] == method for c in r.calls)

    def cut(did, r, method, **txt):
        """Réseau coupé pendant la première demande « method », puis revenu."""
        m.MANAGER.seen(did, did, "127.0.0.1", r.port, r.txt(**txt))
        m.MANAGER.play(did)
        wait_for(lambda: count(r, method), 5)
        r.mute = None
        return wait_for(lambda: state(m, did)["state"] == "playing", 15)
    a, b, q = Receiver(mute="OPTIONS"), Receiver(mute="POST"), Receiver(mute="OPTIONS")
    ok, n = cut("A", a, "OPTIONS"), count(a, "OPTIONS")
    check("coupure pendant OPTIONS : signe de vie toujours envoyé ensuite", ok and wait_for(lambda: count(a, "OPTIONS") > n + 2, 4),
          (n, count(a, "OPTIONS"), m.MANAGER.d["A"].skip))
    a.mute = "OPTIONS"
    check("enceinte qui ne répond plus après une telle coupure : plus « en lecture »", wait_for(lambda: state(m, "A")["state"] != "playing", 5), state(m, "A"))
    ok = cut("B", b, "POST", et="0,4")
    check("coupure pendant auth-setup : étape refaite à la reprise", ok and count(b, "POST") >= 2, (count(b, "POST"), m.MANAGER.d["B"].skip))
    play(m, "Q", q)
    check("appareil muet à OPTIONS à chaque essai : joue sans", wait_for(lambda: state(m, "Q")["state"] == "playing", 15) and "options" in m.MANAGER.d["Q"].skip, state(m, "Q"))
    if hasattr(socket, "TCP_KEEPIDLE"):
        r = m.Rtsp("127.0.0.1", q.port)
        got = [r.s.getsockopt(socket.IPPROTO_TCP, o) for o in (socket.TCP_KEEPIDLE, socket.TCP_KEEPINTVL, socket.TCP_KEEPCNT)]
        check("connexion surveillée par le noyau, même sans OPTIONS", r.s.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) and got[0] + got[1] * got[2] <= 20, got)
        r.close()
    m.MANAGER.stop_all()

    # convertisseur qui ne démarre pas en cours de lecture (ici : autre fréquence sans ffmpeg), puis de nouveau possible
    src = Source()
    m2, c = load(src), Receiver()
    play(m2, "C", c)
    wait_for(lambda: state(m2, "C")["state"] == "playing" and len(c.pk) > 50, 10)
    src.rate = 48000
    check("conversion impossible en cours de lecture : l'appareil n'est plus « en lecture »",
          wait_for(lambda: state(m2, "C")["state"] != "playing", 5), state(m2, "C"))
    check("conversion impossible : raison donnée", wait_for(lambda: "ffmpeg" in state(m2, "C")["error"], 10), state(m2, "C"))
    src.rate = 44100
    ok = wait_for(lambda: state(m2, "C")["state"] == "playing", 15)
    wait_for(lambda: len(c.pk) > 150, 15)
    ts, pcm, holes = c.pcm()
    check("conversion de nouveau possible : lecture reprise, paquets numérotés comme annoncé", ok and c.first and c.first[1:] == c.info
          and len(pcm) > 44100 * 4 and not holes and locate(src, pcm) is not None, (state(m2, "C"), c.first, c.info, len(pcm), holes))

    # coupure de courant : /run est vide au redémarrage, seule la carte SD dit quand la lecture tournait encore
    f = os.path.join(m2.STATE_DIR, "devices.json")
    saved = json.load(open(f, encoding="utf-8"))
    saved["C"]["t"] -= 3 * 3600                             # lecture commencée il y a 3 h
    json.dump(saved, open(f, "w", encoding="utf-8"))
    m2.SAVE_S = 0
    threading.Thread(target=m2.status_loop, daemon=True).start()
    wait_for(lambda: time.time() - json.load(open(f, encoding="utf-8"))["C"]["t"] < 60, 3)
    m3 = load(src)
    m3.STATE_DIR = m2.STATE_DIR
    m3.MANAGER = m3.Manager()
    m2.MANAGER.stop_all()
    m3.MANAGER.seen("C", "C", "127.0.0.1", c.port, c.txt())
    check("coupure de courant : lecture reprise, même commencée il y a 3 h", state(m3, "C")["desired"], state(m3, "C"))
    m3.MANAGER.stop_all()
    for x in (m, m2, m3):
        x.STOP.set()


def test_ffmpeg(soxr=False):
    ff = shutil.which("ffmpeg")
    if not ff:
        print("ffmpeg absent : conversion non essayée")
        return
    src = Source(48000)
    m = load(src, ff)
    if soxr:
        m.SOXR = m._has_soxr()
        if not m.SOXR:
            m.STOP.set()
            print("ffmpeg sans soxr : non essayé")
            return
    how = "ffmpeg et soxr" if soxr else "ffmpeg"
    # impulsion toutes les 0,5 s dans un silence : son heure de lecture se mesure après conversion
    pulse = bytearray(src.n * 8)
    src.n = 24000
    pulse[100 * 8:108 * 8] = struct.pack("<ii", 0x40000000, 0x40000000) * 8
    src.s32 = bytes(pulse[:src.n * 8])
    r = Receiver()
    play(m, "F", r)
    wait_for(lambda: state(m, "F")["state"] == "playing", 10)

    def pulses():
        ts, pcm, holes = r.pcm()
        v = struct.unpack(f"<{len(pcm) // 2}h", pcm)[0::2]
        out, i = [], 0
        while i < len(v):
            if v[i] > 4000:
                k = max(range(i, min(i + 40, len(v))), key=lambda j: v[j])
                out.append(r.play_time((ts + k) & 0xFFFFFFFF))
                i += 1000
            else:
                i += 1
        return out, holes
    time.sleep(4)
    got, holes = pulses()

    def errs(got, rate):
        per = src.n / rate
        return [((t - 2 - (src.t0 + 103.5 / rate) + per / 2) % per) - per / 2 for t in got]
    e = errs(got, 48000)
    check(f"48 kHz par {how} : 2 s après la capture, à 5 ms près", len(got) > 4 and not holes and max(map(abs, e)) < 0.005, (e, holes))
    n = len(got)
    src.rate = 96000                                         # moteur relancé à une autre fréquence
    time.sleep(4)
    got, holes = pulses()
    e = errs(got[n + 3:], 96000)
    check(f"passage à 96 kHz ({how}) : même appareil, même retard", len(e) > 6 and not holes and max(map(abs, e)) < 0.005 and r.sessions == 1, (e, holes, r.sessions))
    m.MANAGER.stop_all()
    m.STOP.set()


def mdns_answer(m, name=b"AABBCCDDEEFF@Salon \xc3\xa9t\xc3\xa9", port=5000, txt=(b"et=0,1", b"am=Test1,1", b"cn=0,1"), ttl=120):
    svc = b"\x05_raop\x04_tcp\x05local\0"
    inst = bytes([len(name)]) + name + b"\xc0\x0c"
    t = b"".join(bytes([len(x)]) + x for x in txt)
    out = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 2) + svc + struct.pack(">HHIH", 12, 1, ttl, len(inst)) + inst
    at = 12 + len(svc) + 10
    ptr = struct.pack(">H", 0xC000 | at)
    out += ptr + struct.pack(">HHIH", 33, 1, ttl, 8 + 1) + struct.pack(">HHH", 0, 0, port) + b"\x01x\0"[:3]
    return out + ptr + struct.pack(">HHIH", 16, 1, ttl, len(t)) + t


def test_mdns():
    m = load(None)
    br = m.Browser()
    a = mdns_answer(m)
    br.handle(a, "192.0.2.7")
    s = m.MANAGER.status()
    check("mDNS : appareil trouvé, adresse de celui qui répond", len(s) == 1 and (s[0]["id"], s[0]["name"], s[0]["ip"], s[0]["model"])
          == ("AABBCCDDEEFF", "Salon été", "192.0.2.7", "Test1,1") and m.MANAGER.d["AABBCCDDEEFF"].port == 5000, s)
    br.handle(mdns_answer(m, ttl=0), "192.0.2.7")
    check("mDNS : départ", not m.MANAGER.status())
    rnd, bad = random.Random(1), []
    for i in range(20000):
        b = bytearray(a)
        for _ in range(rnd.randint(1, 6)):
            b[rnd.randrange(len(b))] = rnd.randrange(256)
        try:
            br.handle(bytes(b[:rnd.randint(0, len(b))] if i % 3 == 0 else b), f"192.0.2.{i % 250}")
        except Exception as e:
            bad.append((repr(e), bytes(b)))
    loop = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0) + b"\xc0\x0c" * 20
    br.handle(loop, "192.0.2.1")
    check("mDNS : 20 000 réponses abîmées sans erreur", not bad, bad[:2])
    check("mDNS : liste et réponses incomplètes bornées", len(m.MANAGER.d) <= m.DEVICES_MAX and len(br.partial) <= m.DEVICES_MAX)
    q = m.query(m.SERVICE.split("."), 12)
    check("mDNS : question bien formée", q == struct.pack(">HHHHHH", 0, 0, 1, 0, 0, 0) + b"\x05_raop\x04_tcp\x05local\0\0\x0c\0\1", q)
    if m.fcntl:                                             # clé Wi-Fi rebranchée : même adresse, autre interface
        joins = []
        br.group = type("Group", (), {"setsockopt": lambda self, *a: joins.append(a)})()
        m.fcntl = type("Fcntl", (), {"ioctl": staticmethod(lambda *a: bytes(24))})       # adresse 0.0.0.0, partout valable
        real, m.socket.if_nameindex = m.socket.if_nameindex, lambda: [(2, "wlan9")]
        br.refresh()
        old, n = list(br.socks.values()), len(joins)
        br.refresh()
        same = list(br.socks.values()) == old and len(joins) == n == 1
        m.socket.if_nameindex = lambda: [(3, "wlan9")]
        br.refresh()
        m.socket.if_nameindex = real
        check("mDNS : interface inchangée : rien de rouvert", same and len(old) == 1, (old, joins))
        check("mDNS : interface recréée avec la même adresse : recherche et abonnement refaits", len(br.socks) == 1
              and old[0].fileno() < 0 and len(joins) == 2, (br.socks, joins))
    m.STOP.set()


# ---------------------------------------------------------------- vrai récepteur : shairport-sync

def test_shairport():
    T = tempfile.mkdtemp(prefix="shairport-")
    conf, out = os.path.join(T, "sps.conf"), os.path.join(T, "son.raw")
    for pw in ("", "secret"):
        with open(conf, "w") as f:
            f.write('general = { name = "Essai Shairport"; output_backend = "stdout"; interpolation = "basic"; %s };\n'
                    'sessioncontrol = { allow_session_interruption = "no"; };\n' % (f'password = "{pw}";' if pw else ""))
        src = Source()
        m = load(src)
        with open(out, "wb") as f, open(out + ".log", "wb") as lf:
            p = subprocess.Popen(["shairport-sync", "-v", "-c", conf], stdout=f, stderr=lf)

        def why():
            return m.MANAGER.status(), open(out + ".log", errors="replace").read()[-3000:]
        threading.Thread(target=m.Browser().run, daemon=True).start()
        try:
            d = wait_for(lambda: next((x for x in m.MANAGER.status() if x["name"] == "Essai Shairport"), None), 20)
            if not check(f"shairport-sync{' à mot de passe' * bool(pw)} : trouvé sur le réseau", bool(d), why()):
                continue
            check("shairport-sync : mot de passe annoncé", d["locked"] == bool(pw), d)
            if pw:
                m.MANAGER.play(d["id"], "faux")
                check("shairport-sync : mauvais mot de passe refusé", wait_for(lambda: state(m, d["id"])["error"], 8) == "mot de passe refusé", why())
            m.MANAGER.play(d["id"], pw or None)
            ok = wait_for(lambda: state(m, d["id"])["state"] == "playing", 10)
            m.MANAGER.set_volume(d["id"], 100)
            time.sleep(12)
            s = state(m, d["id"])
            check("shairport-sync : en lecture 12 s, sans reprise", ok and s["state"] == "playing" and not s["relaunches"], why())
            m.MANAGER.stop(d["id"])
            time.sleep(1)
        finally:
            m.STOP.set()
            p.terminate()
            p.wait(10)
        pcm = open(out, "rb").read()
        # il ajoute ou retire parfois une trame pour suivre l'horloge : le son est comparé par morceaux de 0,1 s
        good = total = 0
        body = pcm[:len(pcm) // 4 * 4]
        for i in range(len(body) - 4 * 4410 * 60, len(body) - 4410 * 4 * 5, 4410 * 4):
            total += 1
            good += i >= 0 and locate(src, body[i:i + 4410 * 4]) is not None
        check("shairport-sync : son restitué au bit près (hors recalages d'une trame)", total and good >= total * 0.8,
              f"{good}/{total} morceaux, {len(pcm) // 4} trames ; {why()}")
        print(f"shairport-sync{' (mot de passe)' * bool(pw)} : {good}/{total} morceaux de 0,1 s identiques à la source, {len(pcm) / 176400:.1f} s restituées")


TESTS = {"son": test_sound, "refus": test_refusals, "coupures": test_cuts, "ffmpeg": test_ffmpeg, "soxr": lambda: test_ffmpeg(True), "mdns": test_mdns}


if __name__ == "__main__":
    names = [a for a in sys.argv[1:] if a in TESTS]
    if "--shairport" in sys.argv:
        test_shairport()
    elif names:
        for n in names:
            try:
                TESTS[n]()
            except Exception:
                check(n, False, traceback.format_exc())
    else:                                                   # un processus par groupe, tous à la fois
        ps = [subprocess.Popen([sys.executable, __file__, n, *(["-v"] if VERBOSE else [])]) for n in TESTS]
        FAILS += [n for n, p in zip(TESTS, ps) if p.wait()]
        print("AirPlay : défauts dans " + ", ".join(FAILS) if FAILS else "AirPlay : tout est bon")
    sys.stdout.flush()
    os._exit(bool(FAILS))                                   # sans attendre les fils des récepteurs d'essai
