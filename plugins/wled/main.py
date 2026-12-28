"""WLED Audio Sync : fait réagir les modules WLED (usermod AudioReactive en mode réception) au son de l'entrée ligne,
sans micro sur les modules.

Lit le flux audio commun du moteur (après le gain et les égaliseurs) par blocs de 20 ms et envoie à chaque bloc un
paquet « Audio Sync » v2 de WLED (44 octets, UDP) : niveau brut et lissé, 16 bandes du spectre (les mêmes que WLED),
battement, fréquence dominante et son amplitude. En multicast vers 239.0.0.1 (comme un module WLED qui émet) ou
directement vers les modules listés. 50 paquets par seconde.

Échelle : un niveau L en dB (dBFS RMS, plus le gain) devient 0 au seuil de bruit et 255 à 0 dB, linéairement en dB.
Bandes : puissance de chaque bande ramenée à l'octave, + 10 dB : un bruit rose donne 16 bandes de même hauteur, au
niveau de son RMS. Gain automatique : le niveau fort de la musique (90e centile des 10 dernières secondes) est amené
à −12 dB, soit 204 sur 255.
"""
import math, re, socket, struct, threading, time, urllib.request, json
from collections import deque

import audiopitx_plugin as ap

try:
    import numpy as np
except ImportError:                         # paquet python3-numpy, installé avec le plugin
    np = None

DEST = ap.setting("DEST", "multicast")
TARGETS = [t for t in re.split(r"[\s,;]+", ap.setting("TARGETS", "") or "") if t][:16]
PORT = ap.setting("PORT", 11988, int)
AGC = ap.setting("AGC", "on") != "off"
GAIN = ap.setting("GAIN_DB", 0.0, float)
SQUELCH = min(-20.0, ap.setting("SQUELCH_DB", -60.0, float))
FALL_S = {"fast": 0.06, "normal": 0.15, "slow": 0.4}.get(ap.setting("SMOOTH", "normal"), 0.15)

GROUP = "239.0.0.1"             # groupe multicast d'Audio Sync (WLED)
HEADER = b"00002\x00"           # paquet v2 ; le module vérifie l'en-tête et la taille (44 octets)
# en-tête, pression sonore (virgule fixe 8.8), niveau brut, niveau lissé, battement, compteur de paquets (8 bits,
# le module écarte les paquets en double ou en retard), 16 bandes, passages par zéro (non calculés, laissés
# à 0), amplitude et fréquence de la raie dominante
PACKET = struct.Struct("<6s2Bff2B16BHff")
BLOCK_MS = 20                   # un paquet par bloc : 50 par seconde (WLED émet au plus toutes les 20 ms)
WIN_S = 0.021                   # fenêtre de la FFT, comme WLED (512 points à 22 kHz)
# Bandes de WLED (audio_reactive.h, 16 canaux du GEQ), en Hz, et l'amortissement des deux dernières
EDGES = (43, 86, 129, 216, 301, 430, 560, 818, 1120, 1421, 1895, 2412, 3015, 3704, 4479, 7106, 9259)
DAMP_DB = [0.0] * 14 + [20 * math.log10(0.88), 20 * math.log10(0.70)]
AGC_TARGET = -12.0              # dB : niveau fort de la musique après le gain automatique
AGC_RANGE = (-20.0, 30.0)
PEAK_DB, PEAK_GAP = 6.0, 0.12   # battement : graves 6 dB au-dessus de leur moyenne, 120 ms au moins entre deux
PEAK_X = 10 ** (PEAK_DB / 10)
CHECK_S = 60
SPARK = "▁▂▃▄▅▆▇█"


def fr(x, n=1, unit=""):
    """Nombre à la française (virgule, vrai signe moins)."""
    return f"{x:+.{n}f}".replace("-", "−").replace(".", ",") + unit


class Sync:
    """Calcul d'un paquet par bloc de son : niveau, bandes, battement, fréquence dominante."""

    def __init__(self, rate):
        self.rate = rate
        # Ramené à 44,1 ou 48 kHz par moyenne de 2 ou 4 échantillons (le spectre ne sert que jusqu'à 9,3 kHz) :
        # FFT de 1 024 points (21 ms) quelle que soit la fréquence du flux
        self.dec = max(1, rate // 48000 if rate % 48000 == 0 else rate // 44100 if rate % 44100 == 0 else 1)
        frate = rate / self.dec
        self.n = 1 << max(8, round(math.log2(WIN_S * frate)))
        self.ch = None
        self.win = np.hanning(self.n)                               # float64 : FFT plus rapide qu'en float32 sur ARM
        self.ms_norm = 2.0 / (self.n * float((self.win ** 2).sum()))   # Σ|X|² -> carré moyen (sinus de crête 1 : 0,5)
        self.amp_norm = 2.0 / float(self.win.sum())                 # |X| -> amplitude d'un sinus
        f = np.fft.rfftfreq(self.n, 1.0 / frate)
        idx = [max(1, int(np.searchsorted(f, EDGES[0])))]
        for e in EDGES[1:]:                                         # bornes des bandes, au moins un point chacune
            idx.append(max(idx[-1] + 1, int(np.searchsorted(f, e))))
        self.idx = np.array(idx[:-1] if idx[-1] >= len(f) else idx)
        self.corr = [10 - 10 * math.log10(math.log2(b / a)) + d for a, b, d in zip(EDGES, EDGES[1:], DAMP_DB)]
        self.pk_lo, self.pk_hi = idx[0], min(idx[-1], len(f) - 1)  # fréquence dominante cherchée de 43 Hz à 9 kHz
        self.df = float(f[1])
        self.alpha = 1.0 - math.exp(-BLOCK_MS / 1000 / FALL_S)
        self.bass_a = 1.0 - math.exp(-BLOCK_MS / 500)
        self.buf = np.zeros(self.n)
        self.bands = [0.0] * 16
        self.smth = 0.0
        self.agc = 0.0
        self.loud = deque(maxlen=int(10 * 1000 / BLOCK_MS))      # niveaux des blocs avec du son, 10 s
        self.bass_avg = None
        self.last_peak = 0.0
        self.t_agc = 0.0
        self.cnt = 0

    def to8(self, db):
        """Niveau en dB (gain compris) -> 0 à 255 : 0 au seuil de bruit, 255 à 0 dB."""
        return min(255.0, max(0.0, (db - SQUELCH) * (255.0 / -SQUELCH)))

    def update_agc(self, now):
        """Toutes les secondes : rapproche le gain automatique de celui qui amène le niveau fort à AGC_TARGET
        (baisse rapide, 6 dB par seconde au plus ; montée lente, 1 dB par seconde) ; tenu pendant les silences."""
        if now - self.t_agc < 1.0:
            return
        dt, self.t_agc = min(now - self.t_agc, 2.0), now
        if not AGC or len(self.loud) < 50:
            return
        p90 = float(np.percentile(np.fromiter(self.loud, float), 90))
        want = min(AGC_RANGE[1], max(AGC_RANGE[0], AGC_TARGET - GAIN - p90))
        step = want - self.agc
        self.agc += max(-6.0 * dt, min(1.0 * dt, step))

    def block(self, pcm, ch, now):
        """Un bloc du flux commun (PCM 32 bits entrelacé, 24 bits utiles en haut) -> paquet Audio Sync (octets) et
        valeurs pour l'état du plugin."""
        step = ch * self.dec
        if self.ch != ch:                   # poids du mélange mono et de la décimation : un produit matriciel
            self.ch = ch
            w = np.array([1.0 if j % ch < 2 else 0.0 for j in range(step)])
            self.mix = w / (w.sum() * 2147483648.0)
        x = np.frombuffer(pcm, "<i4")
        x = x[:len(x) // step * step]
        mono = x.astype(np.float64).reshape(-1, step) @ self.mix
        k = len(mono)
        buf = self.buf
        if k >= self.n:
            buf[:] = mono[-self.n:]
        else:
            buf[:-k] = buf[k:]
            buf[-k:] = mono
        ms = float(np.dot(mono, mono)) / k if k else 0.0
        rms_db = 10 * math.log10(ms) if ms > 1e-15 else -150.0
        if rms_db > SQUELCH + 10:
            self.loud.append(rms_db)
        self.update_agc(now)
        g = GAIN + self.agc

        spec = np.fft.rfft(buf * self.win)
        p = spec.real * spec.real
        p += spec.imag * spec.imag
        bp = (np.add.reduceat(p, self.idx)[:16] * self.ms_norm).tolist()

        a = self.alpha                                              # retombée ; la montée est immédiate
        raw = self.to8(rms_db + g)
        self.smth = raw if raw >= self.smth else self.smth + (raw - self.smth) * a
        sq, sc, log10 = SQUELCH, 255.0 / -SQUELCH, math.log10
        bands = self.bands
        for j, (v, c) in enumerate(zip(bp, self.corr)):
            lv = min(255.0, max(0.0, (10 * log10(v) + c + g - sq) * sc)) if v > 1e-15 else 0.0
            b = bands[j]
            bands[j] = lv if lv >= b else b + (lv - b) * a

        bass = bp[0] + bp[1] + bp[2]                                # battement : 43 à 216 Hz
        peak = 0
        if self.bass_avg is None:
            self.bass_avg = bass
        elif (bass > self.bass_avg * PEAK_X and raw > 20 and now - self.last_peak >= PEAK_GAP):
            peak, self.last_peak = 1, now
        self.bass_avg += (bass - self.bass_avg) * self.bass_a

        i = int(np.argmax(p[self.pk_lo:self.pk_hi])) + self.pk_lo
        df = self.df
        major = i * df
        p0, p1, p2 = p[i - 1:i + 2].tolist()
        if p0 > 0 and p1 > 0 and p2 > 0:                            # interpolation parabolique (log)
            l0, l1, l2 = math.log(p0), math.log(p1), math.log(p2)
            den = l0 - 2 * l1 + l2
            if den < 0:
                major += 0.5 * (l0 - l2) / den * df
        major = min(EDGES[-1], max(EDGES[0], major))
        amp = math.sqrt(p1) * self.amp_norm
        mag_db = 20 * math.log10(amp) - 3.01 + g if amp > 1e-10 else -150.0
        mag = 4.0 * self.to8(mag_db)                                # les effets de WLED le divisent par 4

        self.cnt = (self.cnt + 1) & 0xFF                            # comme un module WLED : 0 à 255, puis 0
        b8 = [int(v) for v in self.bands]
        pr = int(self.smth * 256)
        pkt = PACKET.pack(HEADER, pr >> 8, pr & 0xFF, raw, self.smth, peak, self.cnt, *b8, 0, mag, major)
        return pkt, rms_db, b8, peak


class Watch(threading.Thread):
    """Autres émetteurs Audio Sync sur le même port (un module WLED en émission, un autre logiciel) : les modules
    recevraient les deux flux mélangés."""

    def __init__(self, own):
        super().__init__(daemon=True)
        self.own, self.seen, self.lock = own, {}, threading.Lock()

    def run(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((GROUP, PORT))                                   # ce que reçoit le groupe, rien d'autre
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GROUP) + socket.inet_aton("0.0.0.0"))
            s.settimeout(1.0)
        except OSError as e:
            ap.log(f"Écoute des autres émetteurs impossible : {e}")
            return
        while not ap.stopping.is_set():
            try:
                d, (ip, _) = s.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                time.sleep(1)
                continue
            if ip in self.own or not d.startswith(b"0000"):
                continue
            with self.lock:
                n, t0, _ = self.seen.get(ip, (0, time.monotonic(), 0))
                self.seen[ip] = (n + 1, t0, time.monotonic())

    def others(self):
        """[(ip, paquets par seconde)] des émetteurs entendus ces 5 dernières secondes."""
        now = time.monotonic()
        with self.lock:
            for ip in [ip for ip, v in self.seen.items() if now - v[2] > 5]:
                del self.seen[ip]
            return [(ip, n / max(1.0, now - t0)) for ip, (n, t0, _) in self.seen.items()]


def own_addresses():
    ips = {"127.0.0.1"}
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))                                 # aucun paquet envoyé : adresse de sortie
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return ips


def check(host):
    """État d'un module : (nom affiché, réception active ou None si injoignable, détail)."""
    try:
        with urllib.request.urlopen(f"http://{host}/json/info", timeout=3) as r:
            info = json.loads(r.read(256 << 10))
        if not isinstance(info, dict):
            raise ValueError("réponse inattendue")
    except Exception as e:                  # réseau, HTTP ou JSON : le module ne répond pas comme un WLED
        return host, None, f"injoignable ({getattr(e, 'reason', None) or e})"
    u = info.get("u") if isinstance(info.get("u"), dict) else {}
    name = f"{info.get('name', host)} ({info.get('ip') or host})"
    if "AudioReactive" not in u:
        return name, False, f"WLED {info.get('ver', '?')} sans AudioReactive (version ESP32 « audioreactive » requise)"
    sync = " ".join(str(v) for v in u.get("UDP Sound Sync") or [])
    if "receive" not in sync.lower():
        return name, False, "pas en réception : Config → Usermods → AudioReactive → Sync : Receive"
    src = " ".join(str(v) for v in u.get("Audio Source") or [])
    live = "données reçues" if "receiving" in src.lower() else "rien reçu pour l'instant"
    leds = info.get("leds") if isinstance(info.get("leds"), dict) else {}
    return name, True, f"réception active, {live}, {leds.get('count', '?')} LED"


class Modules(threading.Thread):
    """Vérifie les modules listés toutes les minutes (et sur demande) ; résout leurs noms pour l'envoi direct."""

    def __init__(self):
        super().__init__(daemon=True)
        self.state, self.addrs, self.now = [], [], threading.Event()

    def run(self):
        while not ap.stopping.is_set():
            addrs, state = [], []
            for t in TARGETS:
                try:
                    addrs.append(socket.gethostbyname(t))
                except OSError:
                    state.append((t, None, "nom inconnu"))
                    continue
                try:
                    state.append(check(t))
                except Exception as e:      # réponse d'un module inattendue : notée, la vérification continue
                    state.append((t, None, f"réponse inattendue ({e})"))
            self.addrs, self.state = addrs, state
            self.now.wait(CHECK_S)
            self.now.clear()


def spark(b8):
    return "".join(SPARK[min(7, v * 8 // 256)] for v in b8)


def main():
    if np is None:
        ap.status("numpy manquant (paquet python3-numpy)", False)
        ap.log("numpy introuvable : réinstaller le plugin depuis la page web")
        while not ap.stopping.wait(10):
            ap.status("numpy manquant (paquet python3-numpy)", False)
        return
    own = own_addresses()
    watch = Watch(own)
    watch.start()
    mods = Modules()
    mods.start()
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    tx.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
    tx.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 0)
    direct = DEST == "targets"
    where = (", ".join(TARGETS) if TARGETS else "aucun module listé") if direct else f"{GROUP} (multicast)"
    ap.log(f"Envoi Audio Sync v2 vers {where}, port {PORT} ; gain {'automatique ' if AGC else ''}{GAIN:+g} dB, "
           f"seuil {SQUELCH:g} dBFS, retombée {FALL_S * 1000:.0f} ms")
    paused, sync, sent, errors, last_err = False, None, 0, 0, ""
    t_stat, t_cmd, t_sent, rate_pps = 0.0, 0.0, (time.monotonic(), 0), 0.0
    rms_db, b8, peaks = -150.0, [0] * 16, 0
    with ap.Audio(bits=32, block_ms=BLOCK_MS, timeout=1.0) as audio:
        for pkt in audio:
            now = time.monotonic()
            act = None
            if now - t_cmd >= 0.2:                                  # boutons de la page : 5 fois par seconde suffit
                act, t_cmd = ap.command(), now
            if act == "pause":
                paused = True
                ap.log("Envoi suspendu")
            elif act == "resume":
                paused = False
                ap.log("Envoi repris")
            elif act == "check":
                mods.now.set()
            if pkt is not None:
                if sync is None or sync.rate != pkt.rate:
                    sync = Sync(pkt.rate)
                    ap.log(f"Flux {pkt.rate} Hz : FFT de {sync.n} points ({sync.n * sync.dec / pkt.rate * 1000:.0f} ms)")
                data, rms_db, b8, pk = sync.block(pkt.pcm, pkt.ch, now)
                peaks += pk
                if not paused:
                    dests = mods.addrs if direct else [GROUP]
                    for ip in dests:
                        try:
                            tx.sendto(data, (ip, PORT))
                            sent += 1
                        except OSError as e:
                            errors, last_err = errors + 1, str(e)
            if now - t_stat >= 1.0 or act:
                t0, n0 = t_sent
                rate_pps = (sent - n0) / max(1e-3, now - t0)
                t_sent, t_stat = (now, sent), now
                items = {"Destination": f"{where}, port {PORT}"}
                if pkt is None:
                    text, ok = "Pas de son : moteur audio arrêté ou sans signal", False
                elif paused:
                    text, ok = "Envoi suspendu", None
                elif direct and not mods.addrs:
                    text, ok = "Aucun module joignable dans la liste", False
                else:
                    text, ok = f"Envoi : {rate_pps:.0f} paquets/s", True
                sending = ok is True
                if sync is not None:
                    items["Niveau envoyé"] = f"{sync.smth:.0f} / 255 ({rms_db:.0f} dBFS)".replace("-", "−")
                    items["Spectre envoyé"] = spark(b8)
                    items["Gain"] = fr(GAIN + sync.agc, 1, " dB") + (" (automatique)" if AGC else "")
                    items["Battements"] = f"{peaks} en 1 s"
                for name, ok_m, msg in mods.state:
                    items[f"Module {name}"] = ("✓ " if ok_m else "⚠ ") + msg
                others = watch.others()
                if others:
                    items["Autre émetteur"] = ", ".join(f"{ip} ({pps:.0f} paquets/s)" for ip, pps in others) + \
                        " : les modules reçoivent les deux flux"
                    if ok:
                        ok = False
                        text += " · autre émetteur Audio Sync sur le réseau"
                if errors:
                    items["Erreurs d'envoi"] = f"{errors} ({last_err})"
                ap.status(text, ok, data={"sending": sending, "level": round(sync.smth) if sync else 0}, **items)
                peaks = 0


if __name__ == "__main__":
    main()
