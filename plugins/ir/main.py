"""Télécommande infrarouge : AudioPiTx pilote l'ampli, le préampli ou le lecteur CD de la chaîne par une LED
infrarouge (GPIO12, broche 32), comme leur télécommande.

- Appareils pris dans une bibliothèque de codes (Yamaha, Marantz, Sony, Pioneer, Denon…, codes.json), appris avec un
  récepteur infrarouge (GPIO au choix) ou saisis (protocole et numéros, code Pronto) ; page « Télécommande » (port 8943).
- Automatique : une séquence quand le son arrive (allumer l'ampli, choisir l'entrée), une autre après un silence.
- Home Assistant : entités créées toutes seules par MQTT (boutons, entrée, marche / arrêt, son présent) ; API HTTP.

Émission : /dev/lircN du noyau (overlay pwm-ir-tx, chargé par la page web d'AudioPiTx tant que le plugin est
activé) : la porteuse vient du PWM matériel, la capture audio n'est jamais retardée. Une trame par écriture, les
pauses entre trames en attente : jamais plus d'une trame d'un coup, même avec gpio-ir-tx (Pi 5).
"""
import array, fcntl, glob, hashlib, json, os, queue, re, select, socket, struct, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import audiopitx_plugin as ap
import irproto as ir
import mqtt

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "page.html")
LIBRARY = os.path.join(HERE, "codes.json")
CONF_FILE = os.path.join(ap.STATE_DIR, "telecommande.json")
HA_FILE = os.path.join(ap.STATE_DIR, "home-assistant.json")

WEB_PORT = ap.setting("WEB_PORT", 8943, int)
THRESHOLD = ap.setting("THRESHOLD_DB", -50.0, float)
ON_DELAY = ap.setting("ON_DELAY", 2.0, float)
OFF_DELAY = ap.setting("OFF_DELAY", 600.0, float)
RX_GPIO = (ap.setting("RX_GPIO", "off") or "off").strip()
MQTT_HOST = (ap.setting("MQTT_HOST", "") or "").strip()
MQTT_PORT = ap.setting("MQTT_PORT", 1883, int)
MQTT_USER = ap.setting("MQTT_USER", "") or ""
MQTT_PASSWORD = ap.setting("MQTT_PASSWORD", "") or ""
HA_PREFIX = (ap.setting("HA_PREFIX", "homeassistant") or "homeassistant").strip().strip("/")
HA_NAME = (ap.setting("HA_NAME", "AudioPiTx") or "AudioPiTx").strip()
# Essais sans matériel (module rc-loopback) : chemins imposés, hors des réglages de la page
TX_FORCE = os.environ.get("IR_TX_DEVICE", "")
RX_FORCE = os.environ.get("IR_RX_DEVICE", "")

# LIRC (linux/lirc.h)
LIRC_GET_FEATURES = 0x80046900
LIRC_SET_REC_MODE = 0x40046912
LIRC_SET_SEND_CARRIER = 0x40046913
LIRC_SET_SEND_DUTY_CYCLE = 0x40046915
LIRC_SET_REC_TIMEOUT_REPORTS = 0x40046919
CAN_SEND_PULSE, CAN_SET_CARRIER, CAN_SET_DUTY, CAN_REC_MODE2 = 0x2, 0x100, 0x200, 0x40000
MODE2 = 0x4
TX_DRIVERS = ("pwm-ir-tx", "gpio-ir-tx")            # LED sur le GPIO, dans l'ordre de préférence
RX_DRIVERS = ("gpio_ir_recv",)
TEST_DRIVERS = ("rc-loopback",)

LOCK = threading.RLock()
LIB = {"devices": [], "keys": {}, "types": {}}
CONF = {"devices": [], "auto": {"active": True, "on": [], "off": []}, "power": {}, "input": {}}
MAX_DEVICES, MAX_KEYS, MAX_STEPS = 20, 60, 20
KIND_ORDER = ("power", "volume", "input", "transport", "other")


def fr(x, n=0):
    return f"{x:.{n}f}".replace(".", ",").replace("-", "−")


def slug(txt, n=24):
    s = re.sub(r"[^a-z0-9]+", "-", txt.lower().translate(str.maketrans("àâäéèêëîïôöùûüç", "aaaeeeeiioouuuc"))).strip("-")
    return s[:n].strip("-") or "appareil"


# ------------------------------------------------------------------ bibliothèque et réglages de la page

def load_library():
    try:
        with open(LIBRARY, encoding="utf-8") as f:
            d = json.load(f)
        LIB.update(d)
    except (OSError, ValueError) as e:
        ap.log("Bibliothèque de codes illisible :", e)


def lib_device(lid):
    return next((d for d in LIB["devices"] if d["id"] == lid), None)


def clean_code(c):
    return ir.check(c)


def clean_steps(steps):
    out = []
    for s in (steps or [])[:MAX_STEPS]:
        if not isinstance(s, dict):
            continue
        if "wait" in s:
            try:
                w = float(s["wait"])
            except (TypeError, ValueError):
                raise ValueError("attente : nombre de secondes attendu") from None
            out.append({"wait": max(0.1, min(w, 120.0))})
        elif isinstance(s.get("device"), str) and isinstance(s.get("key"), str):
            out.append({"device": s["device"][:32], "key": s["key"][:40],
                        "repeat": max(0, min(int(s.get("repeat") or 0), 20))})
    return out


def clean_conf(d):
    """Configuration vérifiée (fichier, import) ; ValueError si elle est inutilisable."""
    if not isinstance(d, dict) or not isinstance(d.get("devices"), list):
        raise ValueError("configuration de télécommande invalide")
    devs, ids = [], set()
    for dv in d["devices"][:MAX_DEVICES]:
        if not isinstance(dv, dict) or not isinstance(dv.get("id"), str) or not re.match(r"^[a-z0-9-]{1,32}$", dv["id"]):
            continue
        if dv["id"] in ids:
            continue
        ids.add(dv["id"])
        keys, kids = [], set()
        for k in (dv.get("keys") or [])[:MAX_KEYS]:
            try:
                if not re.match(r"^[a-z0-9_]{1,40}$", k["id"]) or k["id"] in kids:
                    continue
                kids.add(k["id"])
                keys.append({"id": k["id"], "label": str(k.get("label") or k["id"])[:40],
                             "kind": k.get("kind") if k.get("kind") in KIND_ORDER else "other",
                             "code": clean_code(k.get("code"))})
            except (KeyError, TypeError, ValueError):
                continue
        devs.append({"id": dv["id"], "name": str(dv.get("name") or dv["id"])[:40], "lib": str(dv.get("lib") or "")[:40],
                     "brand": str(dv.get("brand") or "")[:40], "keys": keys})
    a = d.get("auto") if isinstance(d.get("auto"), dict) else {}
    auto = {"active": bool(a.get("active", True)), "on": clean_steps(a.get("on")), "off": clean_steps(a.get("off"))}
    power = {k: bool(v) for k, v in (d.get("power") or {}).items() if k in ids}
    inp = {k: str(v)[:40] for k, v in (d.get("input") or {}).items() if k in ids}
    return {"devices": devs, "auto": auto, "power": power, "input": inp}


def load_conf():
    try:
        with open(CONF_FILE, encoding="utf-8") as f:
            CONF.update(clean_conf(json.load(f)))
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError, TypeError, KeyError, OverflowError, RecursionError) as e:
        ap.log("Configuration illisible, repartie de zéro :", e)


def save_conf():
    """Écrite seulement après un changement (ajout, apprentissage, séquence, état marche / entrée) : rien en marche
    normale, la carte SD ne s'use pas."""
    with LOCK:                              # écriture comprise : deux fils à la fois se partageraient le même .tmp
        txt = json.dumps(CONF, ensure_ascii=False, indent=1)
        tmp = CONF_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(txt)
        os.replace(tmp, CONF_FILE)


def device(did):
    return next((d for d in CONF["devices"] if d["id"] == did), None)


def key_of(dv, kid):
    return next((k for k in dv["keys"] if k["id"] == kid), None)


# ------------------------------------------------------------------ périphériques LIRC

def lirc_devices():
    """[(chemin, pilote, nœud de l'arbre des périphériques)] des émetteurs et récepteurs du noyau."""
    out = []
    for rc in sorted(glob.glob("/sys/class/rc/rc*")):
        lircs = sorted(glob.glob(os.path.join(rc, "lirc*")))
        if not lircs:
            continue
        drv = ""
        try:
            with open(os.path.join(rc, "uevent"), encoding="utf-8", errors="replace") as f:
                m = re.search(r"^DRV_NAME=(.*)$", f.read(), re.M)
                drv = m.group(1) if m else ""
        except OSError:
            pass
        out.append(("/dev/" + os.path.basename(lircs[0]), drv, os.path.basename(os.path.realpath(os.path.join(rc, "device")))))
    return out


def features(path, flags):
    try:
        fd = os.open(path, flags | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        buf = bytearray(4)
        fcntl.ioctl(fd, LIRC_GET_FEATURES, buf)
        return struct.unpack("I", buf)[0]
    except OSError:
        return 0
    finally:
        os.close(fd)


def pick(force, preferred, need, flags, pin=None):
    """Périphérique à utiliser : imposé, sinon le premier pilote préféré, sinon tout autre (émetteur USB…), jamais le
    module d'essai rc-loopback. pin : récepteur de cette broche d'abord (broche changée après le démarrage : l'ancien
    overlay, chargé au démarrage, reste jusqu'au suivant)."""
    devs = lirc_devices()
    if force:
        return next(((p, d, n) for p, d, n in devs if p == force), (force, "imposé", ""))
    order = sorted((x for x in devs if x[1] not in TEST_DRIVERS),
                   key=lambda x: (pin is not None and rx_pin(x[2]) != pin,
                                  preferred.index(x[1]) if x[1] in preferred else len(preferred)))
    for p, d, n in order:
        f = features(p, flags)
        if f and f & need:
            return p, d, n
    return None


def rx_pin(node):
    m = re.match(r"^ir-receiver@([0-9a-f]+)$", node or "")
    return int(m.group(1), 16) if m else None


# ------------------------------------------------------------------ émission

class Tx:
    def __init__(self):
        self.fd, self.path, self.driver, self.err, self.carrier, self.feat = None, "", "", "", None, 0
        self.checked = 0.0
        self.lock = threading.RLock()           # fil des envois et fil principal (état)

    def ensure(self, wait=True):
        """Émetteur ouvert ? wait=False : ne pas attendre la fin d'un envoi en cours (fil principal)."""
        if not self.lock.acquire(blocking=wait):
            return self.fd is not None
        try:
            return self._ensure()
        finally:
            self.lock.release()

    def _ensure(self):
        if self.fd is not None and os.path.exists(self.path):
            return True
        self.close()
        now = time.monotonic()
        if now - self.checked < 3:
            return False
        self.checked = now
        found = pick(TX_FORCE, TX_DRIVERS, CAN_SEND_PULSE, os.O_WRONLY)
        if not found:
            self.err = "aucun émetteur infrarouge : plugin activé depuis la page web ? sinon redémarrer le Pi"
            return False
        self.path, self.driver = found[0], found[1]
        try:
            self.fd = os.open(self.path, os.O_WRONLY)
            buf = bytearray(4)
            fcntl.ioctl(self.fd, LIRC_GET_FEATURES, buf)
            self.feat = struct.unpack("I", buf)[0]
            if self.feat & CAN_SET_DUTY:
                fcntl.ioctl(self.fd, LIRC_SET_SEND_DUTY_CYCLE, struct.pack("I", 33))   # LED moins chauffée
        except OSError as e:
            self.err = f"{self.path} : {e.strerror or e} (groupe video ?)"
            self.close()
            return False
        self.err, self.carrier = "", None
        ap.log(f"Émetteur : {self.path} ({self.driver})")
        return True

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        self.fd = None

    def send(self, code, repeats=0):
        """Envoie un code (trames une par une). Renvoie la durée d'émission (s) ; OSError sinon."""
        with self.lock:
            return self._send(code, repeats)

    def _send(self, code, repeats):
        if not self._ensure():
            raise OSError(self.err)
        hz, frames = ir.encode(code, repeats)
        if hz and hz != self.carrier and self.feat & CAN_SET_CARRIER:
            fcntl.ioctl(self.fd, LIRC_SET_SEND_CARRIER, struct.pack("I", hz))
            self.carrier = hz
        total = 0.0
        try:
            for i, (t, gap) in enumerate(frames):
                t0 = time.monotonic()
                os.write(self.fd, array.array("I", t).tobytes())
                total += time.monotonic() - t0
                # pause entre deux trames (et après la dernière : l'appareil sépare deux commandes)
                time.sleep(gap / 1e6 if i < len(frames) - 1 else min(gap, 50000) / 1e6)
        except OSError:
            self.close()
            raise
        return total


TX = Tx()
JOBS = queue.Queue(maxsize=40)
HISTORY = []                                  # derniers envois : t, texte, origine, résultat
SEND = {"busy": False, "end": 0.0, "count": 0, "errors": 0, "airtime": 0.0}
XRUN = {"last": None, "during": 0, "other": 0}


def describe_step(s):
    dv = device(s.get("device", ""))
    k = key_of(dv, s.get("key", "")) if dv else None
    return f"{dv['name']} · {k['label']}" if k else f"{s.get('device')} · {s.get('key')} (inconnu)"


def submit(steps, origin):
    """Met une suite d'envois et d'attentes dans la file ; ValueError si elle est pleine."""
    steps = [s for s in steps if s]
    if not steps:
        return
    try:
        JOBS.put_nowait({"steps": steps, "origin": origin})
    except queue.Full:
        raise ValueError("trop d'envois en attente") from None


def record(text, origin, ok, msg=""):
    with LOCK:
        HISTORY.insert(0, {"t": time.time(), "text": text, "origin": origin, "ok": ok, "msg": msg})
        del HISTORY[30:]


def remember_state(did, kid):
    """État supposé de l'appareil après un envoi (Home Assistant) : marche / veille, entrée choisie."""
    dv = device(did)
    k = key_of(dv, kid) if dv else None
    if not k:
        return
    changed = False
    with LOCK:
        if kid in ("power_on", "power_off") and CONF["power"].get(did) != (kid == "power_on"):
            CONF["power"][did] = kid == "power_on"
            changed = True
        elif k["kind"] == "input" and CONF["input"].get(did) != kid:
            CONF["input"][did] = kid
            changed = True
    if changed:
        save_conf()
        HA.publish_states()


def sender():
    while True:
        job = JOBS.get()
        for s in job["steps"]:
            if ap.stopping.is_set():
                return
            if "wait" in s:
                ap.stopping.wait(s["wait"])
                continue
            if "code" in s:
                code, text = s["code"], s.get("text") or ir.describe(s["code"])
            else:
                dv = device(s["device"])
                k = key_of(dv, s["key"]) if dv else None
                if not k:
                    record(describe_step(s), job["origin"], False, "touche inconnue")
                    continue
                code, text = k["code"], f"{dv['name']} · {k['label']}"
            SEND["busy"] = True
            try:
                air = TX.send(code, s.get("repeat", 0))
                SEND["count"] += 1
                SEND["airtime"] += air
                record(text, job["origin"], True)
                if "device" in s:
                    remember_state(s["device"], s["key"])
            except (OSError, ValueError) as e:
                SEND["errors"] += 1
                record(text, job["origin"], False, str(e))
            except Exception as e:                   # jamais le fil des envois arrêté pour de bon
                SEND["errors"] += 1
                record(text, job["origin"], False, repr(e))
                ap.log(f"Envoi {text} : {e!r}")
            finally:
                SEND["busy"] = False
                SEND["end"] = time.monotonic()


def watch_xruns(lv):
    """Débordements de la capture audio (relevé de l'émetteur) : ceux qui tombent pendant un envoi ou juste après
    sont comptés à part, pour vérifier que l'infrarouge ne dégrade jamais le son."""
    x = lv.get("xrun") if lv else None
    if not isinstance(x, int):
        return
    last = XRUN["last"]
    XRUN["last"] = x
    if last is None or x < last:                 # premier relevé, ou émetteur redémarré
        return
    if x > last:
        if SEND["busy"] or time.monotonic() - SEND["end"] < 1.0:      # relevé lu 4 fois par seconde
            XRUN["during"] += x - last
        else:
            XRUN["other"] += x - last


# ------------------------------------------------------------------ réception (apprentissage)

RX = {"path": "", "driver": "", "pin": None, "err": "", "last": None, "bursts": 0}
LEARN = {"active": False, "until": 0.0, "result": None}


# Même trame, protocoles que le récepteur ne distingue pas : la porteuse (Pioneer : 40 kHz) ne se voit pas après
# démodulation, et la répétition (NEC2 : trame entière) pas sur un appui bref
FAMILY = {"nec1": "nec", "nec2": "nec", "pioneer": "nec", "necx1": "necx", "necx2": "necx"}


def same_code(a, b):
    if a == b:
        return True
    fa = FAMILY.get(a.get("p"))
    return fa is not None and fa == FAMILY.get(b.get("p")) and all(a.get(k) == b.get(k) for k in "dsf")


def matches(code):
    """Touches connues qui ont ce code : appareils de la page, puis bibliothèque. Chacune avec son code exact."""
    out, seen = [], set()
    with LOCK:
        for d in CONF["devices"]:
            for k in d["keys"]:
                if same_code(k["code"], code):
                    out.append({"device": d["id"], "name": d["name"], "key": k["id"], "label": k["label"],
                                "code": k["code"]})
                    seen.add((d.get("lib"), k["id"]))
    for d in LIB["devices"]:
        for k in d["keys"]:
            if same_code(k["code"], code) and (d["id"], k["id"]) not in seen:   # pas deux fois le même appareil
                out.append({"lib": d["id"], "name": d["name"], "models": d["models"], "key": k["id"],
                            "label": k["label"], "code": k["code"]})
    out.sort(key=lambda m: m["code"] != code)   # code identique d'abord
    return out[:8]


def handle_burst(t):
    if len(t) % 2 == 0:
        t = t[:-1]
    if len(t) < 3:
        return
    own = SEND["busy"] or time.monotonic() - SEND["end"] < 0.3      # reflet de nos propres envois
    if own and not LEARN["active"]:
        return
    code = ir.decode(t)
    if code is None:
        if len(t) < 15:                          # parasite (lampe, soleil) plutôt qu'une touche
            return
        code = ir.raw_from(t)
        if code is None:
            return
    found = matches(code)
    if found and found[0]["code"] != code:      # NEC reçu, code Pioneer connu : protocole exact (porteuse 40 kHz)
        code = found[0]["code"]
    res = {"t": time.time(), "code": code, "text": ir.describe(code), "match": found, "decoded": code["p"] != "raw"}
    RX["last"] = res
    RX["bursts"] += 1
    if LEARN["active"]:
        LEARN.update(active=False, result=res)
        ap.log(f"Appris : {res['text']}")
    HA.publish_received(res)


def rx_loop():
    if RX_GPIO == "off" and not RX_FORCE:       # pas de récepteur voulu : broche jamais lue (même si un overlay
        return                                  # chargé au démarrage reste jusqu'au prochain)
    while not ap.stopping.is_set():
        found = pick(RX_FORCE, RX_DRIVERS, CAN_REC_MODE2, os.O_RDONLY, int(RX_GPIO) if RX_GPIO.isdigit() else None)
        if not found:
            RX.update(path="", driver="", pin=None, err="récepteur introuvable : redémarrer le Pi ?")
            ap.stopping.wait(5)
            continue
        path, drv, node = found
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as e:
            RX["err"] = f"{path} : {e.strerror or e}"
            ap.stopping.wait(5)
            continue
        for req, val in ((LIRC_SET_REC_MODE, MODE2), (LIRC_SET_REC_TIMEOUT_REPORTS, 1)):
            try:
                fcntl.ioctl(fd, req, struct.pack("I", val))
            except OSError:
                pass
        pin = rx_pin(node)
        RX.update(path=path, driver=drv, pin=pin, err="")
        if pin is not None and RX_GPIO.isdigit() and pin != int(RX_GPIO):
            RX["err"] = f"récepteur de GPIO{RX_GPIO} absent, lu sur GPIO{pin} : redémarrer le Pi"
        ap.log(f"Récepteur : {path} ({drv})")
        buf, start = [], 0.0

        def burst_end():
            nonlocal buf
            if buf:
                try:
                    handle_burst(buf)
                except Exception as e:               # relevé inattendu : signalé, la lecture continue
                    ap.log(f"Réception : {e!r}")
            buf = []

        try:
            while not ap.stopping.is_set():
                r, _, _ = select.select([fd], [], [], 0.15)
                if not r:
                    burst_end()                                         # 150 ms sans rien : fin de salve
                    continue
                data = os.read(fd, 4096)
                if not data:
                    break
                for (v,) in struct.iter_unpack("I", data[:len(data) // 4 * 4]):
                    kind, dur = v >> 24, v & 0xFFFFFF
                    if kind == 1:                                       # impulsion
                        if not buf:
                            start = time.monotonic()
                        if len(buf) % 2 == 0:
                            buf.append(dur)
                        else:
                            buf[-1] += dur
                    elif kind == 0:                                     # pause
                        if buf:
                            if len(buf) % 2 == 1:
                                buf.append(dur)
                            else:
                                buf[-1] += dur
                    elif kind == 3:                                     # fin de salve (délai du noyau)
                        burst_end()
                    elif kind == 4:                                     # débordement : salve perdue
                        buf = []
                if buf and (len(buf) > 1500 or time.monotonic() - start > 1.5):
                    burst_end()                                         # touche maintenue : 1,5 s suffisent
        except OSError as e:
            RX["err"] = f"{path} : {e.strerror or e}"
        finally:
            os.close(fd)
        ap.stopping.wait(2)


# ------------------------------------------------------------------ Home Assistant (MQTT)

def node_id():
    for p in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                return hashlib.sha256(f.read().strip().encode()).hexdigest()[:8]
        except OSError:
            pass
    return hashlib.sha256(socket.gethostname().encode()).hexdigest()[:8]


class HomeAssistant:
    """Entités créées par la découverte MQTT de Home Assistant : un appareil HA par appareil de la télécommande
    (boutons, liste des entrées, interrupteur marche / veille s'il a les deux codes), plus « Son présent » et
    « Allumage automatique ». Commandes reçues sur audiopitx/<id>/ir/…"""

    def __init__(self):
        self.node = node_id()
        self.base = f"audiopitx/{self.node}/ir"
        self.client = None
        self.published = set()
        try:
            with open(HA_FILE, encoding="utf-8") as f:
                topics = json.load(f)["topics"]
            self.published = {t for t in topics if isinstance(t, str)} if isinstance(topics, list) else set()
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as e:
            ap.log("Entités de Home Assistant illisibles, liste refaite :", e)
        self.sound = None

    def start(self):
        if not MQTT_HOST:
            return
        self.client = mqtt.Client(MQTT_HOST, MQTT_PORT, f"audiopitx-ir-{self.node}", MQTT_USER, MQTT_PASSWORD,
                                  will=(self.base + "/status", "offline", True), on_message=self.on_message,
                                  on_connect=self.on_connect, log=ap.log)
        self.client.subscribe(self.base + "/press", self.base + "/send", self.base + "/+/input/set",
                              self.base + "/+/power/set", self.base + "/auto/set", HA_PREFIX + "/status")
        threading.Thread(target=self.client.run, daemon=True).start()

    @property
    def connected(self):
        return bool(self.client and self.client.connected.is_set())

    def status_text(self):
        if not MQTT_HOST:
            return "désactivé (adresse du broker MQTT vide)"
        if self.connected:
            return f"connecté à {MQTT_HOST}:{MQTT_PORT}"
        return f"pas de connexion à {MQTT_HOST}:{MQTT_PORT}" + (f" ({self.client.error})" if self.client and self.client.error else "")

    def pub(self, topic, payload, retain=True):
        if self.connected:
            self.client.publish(topic, payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False),
                                retain)

    def on_connect(self):
        self.pub(self.base + "/status", "online")
        self.publish_discovery()
        self.publish_states()

    def _dev(self, dv=None):
        main = {"identifiers": [f"audiopitx_{self.node}"], "name": HA_NAME, "manufacturer": "AudioPiTx",
                "model": "Télécommande infrarouge", "sw_version": PLUGIN_VERSION}
        if not dv:
            return main
        lib = lib_device(dv.get("lib")) or {}
        return {"identifiers": [f"audiopitx_{self.node}_{dv['id']}"], "name": dv["name"],
                "manufacturer": dv.get("brand") or lib.get("brand") or "AudioPiTx",
                "model": lib.get("models") or "Télécommande infrarouge (AudioPiTx)",
                "via_device": f"audiopitx_{self.node}"}

    def publish_discovery(self):
        if not self.connected:
            return
        cfgs = {}
        avail = {"availability_topic": self.base + "/status"}

        def add(component, obj, payload):
            # obj : « appareil_touche » ; les appareils n'ont pas de « _ », les touches pas de « - » : jamais deux
            # fois le même. Le type d'entité fait aussi partie de l'identifiant (bouton power et interrupteur power).
            topic = f"{HA_PREFIX}/{component}/{self.node}/{obj}/config"
            payload.update(avail, unique_id=f"audiopitx_{self.node}_ir_{component}_{obj}")
            cfgs[topic] = payload

        add("binary_sensor", "sound", {"name": "Son présent", "state_topic": self.base + "/sound",
                                        "device_class": "sound", "device": self._dev()})
        add("switch", "auto", {"name": "Allumage automatique", "command_topic": self.base + "/auto/set",
                               "state_topic": self.base + "/auto", "icon": "mdi:auto-mode", "device": self._dev()})
        icons = {"power": "mdi:power", "power_on": "mdi:power-on", "power_off": "mdi:power-off",
                 "vol_up": "mdi:volume-plus", "vol_down": "mdi:volume-minus", "mute": "mdi:volume-mute",
                 "play": "mdi:play", "pause": "mdi:pause", "play_pause": "mdi:play-pause", "stop": "mdi:stop",
                 "next": "mdi:skip-next", "prev": "mdi:skip-previous", "open": "mdi:eject"}
        with LOCK:
            devs = [dict(d, keys=list(d["keys"])) for d in CONF["devices"]]
        for dv in devs:
            dev = self._dev(dv)
            for k in dv["keys"]:
                add("button", f"{dv['id']}_{k['id']}", {"name": k["label"], "command_topic": self.base + "/press",
                                                         "payload_press": f"{dv['id']}/{k['id']}", "device": dev,
                                                         "icon": icons.get(k["id"], "mdi:remote")})
            ins = [k["label"] for k in dv["keys"] if k["kind"] == "input"]
            if len(ins) >= 2:
                add("select", f"{dv['id']}_input", {"name": "Entrée", "options": ins, "device": dev,
                                                    "command_topic": f"{self.base}/{dv['id']}/input/set",
                                                    "state_topic": f"{self.base}/{dv['id']}/input", "icon": "mdi:import"})
            if key_of(dv, "power_on") and key_of(dv, "power_off"):
                add("switch", f"{dv['id']}_power", {"name": "Marche", "device": dev, "icon": "mdi:power",
                                                    "command_topic": f"{self.base}/{dv['id']}/power/set",
                                                    "state_topic": f"{self.base}/{dv['id']}/power"})
        for topic, payload in cfgs.items():
            self.pub(topic, payload)
        for topic in self.published - set(cfgs):                   # entités retirées : effacées dans HA
            self.pub(topic, "")
        if set(cfgs) != self.published:
            self.published = set(cfgs)
            try:
                tmp = HA_FILE + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"topics": sorted(self.published)}, f)
                os.replace(tmp, HA_FILE)
            except OSError:
                pass

    def publish_states(self):
        if not self.connected:
            return
        with LOCK:
            for dv in CONF["devices"]:
                if dv["id"] in CONF["power"]:
                    self.pub(f"{self.base}/{dv['id']}/power", "ON" if CONF["power"][dv["id"]] else "OFF")
                k = key_of(dv, CONF["input"].get(dv["id"], ""))
                if k:
                    self.pub(f"{self.base}/{dv['id']}/input", k["label"])
            self.pub(self.base + "/auto", "ON" if CONF["auto"]["active"] else "OFF")
        if self.sound is not None:
            self.pub(self.base + "/sound", "ON" if self.sound else "OFF")

    def publish_sound(self, present):
        self.sound = present
        self.pub(self.base + "/sound", "ON" if present else "OFF")

    def publish_received(self, res):
        """Touche reçue par le récepteur : déclencheur pour les automatisations (topic …/ir/received)."""
        c = res["code"]
        self.pub(self.base + "/received", {"protocol": c["p"], "device": c.get("d"), "subdevice": c.get("s"),
                                           "function": c.get("f"), "text": res["text"],
                                           "match": [f"{m['name']} · {m['label']}" for m in res["match"]]}, False)

    def on_message(self, topic, payload):
        txt = payload.decode("utf-8", "replace").strip()
        if topic == HA_PREFIX + "/status":
            if txt == "online":                                     # Home Assistant redémarré
                self.publish_discovery()
                self.publish_states()
            return
        rest = topic[len(self.base) + 1:] if topic.startswith(self.base + "/") else ""
        origin = "Home Assistant"
        if rest == "press":
            did, _, kid = txt.partition("/")
            submit([{"device": did, "key": kid}], origin)
        elif rest == "send":
            submit([parse_send(json.loads(txt or "{}"))], origin)
        elif rest == "auto/set":
            set_auto(txt.upper() == "ON")
        elif rest.endswith("/input/set"):
            dv = device(rest.split("/")[0])
            k = next((k for k in dv["keys"] if k["kind"] == "input" and k["label"] == txt), None) if dv else None
            if k:
                submit([{"device": dv["id"], "key": k["id"]}], origin)
        elif rest.endswith("/power/set"):
            did = rest.split("/")[0]
            submit([{"device": did, "key": "power_on" if txt.upper() == "ON" else "power_off"}], origin)


HA = HomeAssistant()
PLUGIN_VERSION = "?"


# ------------------------------------------------------------------ automatique (son présent / silence)

AUTO = {"present": None, "since": time.monotonic(), "db": -120.0, "lv": False, "last": ""}


def set_auto(on):
    with LOCK:
        if CONF["auto"]["active"] == on:
            return
        CONF["auto"]["active"] = on
    save_conf()
    ap.log("Automatique " + ("repris" if on else "suspendu"))
    HA.publish_states()


def run_sequence(which, origin):
    with LOCK:
        steps = list(CONF["auto"][which])
    if steps:
        submit(steps, origin)
        AUTO["last"] = f"{time.strftime('%H:%M:%S')} · {origin}"


def auto_tick():
    now = time.monotonic()
    lv = ap.level()
    watch_xruns(lv)
    db = ap.peak_db(lv)
    AUTO.update(db=db, lv=lv is not None)
    loud = db >= THRESHOLD
    if AUTO["present"] is None:                 # premier relevé : état de départ, sans rien envoyer (redémarrage
        if lv is not None:                      # du plugin en pleine écoute : l'ampli est déjà allumé)
            AUTO.update(present=loud, since=now)
            HA.publish_sound(loud)
        return
    if loud == AUTO["present"]:
        AUTO["since"] = now
    elif now - AUTO["since"] >= (ON_DELAY if loud else OFF_DELAY):
        AUTO.update(present=loud, since=now)
        HA.publish_sound(loud)
        if CONF["auto"]["active"]:
            try:
                run_sequence("on" if loud else "off", "automatique : son présent" if loud else "automatique : silence")
            except ValueError as e:
                ap.log("Automatique :", e)


# ------------------------------------------------------------------ actions de la page et de l'API

def parse_send(b):
    """Corps d'une demande d'envoi : appareil et touche, code, ou code Pronto ; repeat : répétitions."""
    if not isinstance(b, dict):
        raise ValueError("JSON invalide")
    rep = max(0, min(int(b.get("repeat") or 0), 20))
    if b.get("device"):
        dv = device(str(b["device"]))
        if not dv:
            raise ValueError("appareil inconnu")
        kid = str(b.get("key", ""))
        if not key_of(dv, kid):                       # Home Assistant : libellé accepté aussi
            k = next((k for k in dv["keys"] if k["label"].lower() == kid.lower()), None)
            if not k:
                raise ValueError("touche inconnue")
            kid = k["id"]
        return {"device": dv["id"], "key": kid, "repeat": rep}
    if b.get("pronto"):
        c = ir.parse_pronto(str(b["pronto"]))
    else:
        c = clean_code(b.get("code"))
    return {"code": c, "repeat": rep, "text": "Essai · " + ir.describe(c)}


def key_from(body):
    """Touche décrite par la page : rôle, libellé, et son code (bibliothèque, code saisi, Pronto, appris)."""
    k = body.get("key") if isinstance(body.get("key"), dict) else {}
    if k.get("lib"):
        lid, lkey = k["lib"]
        ld = lib_device(lid)
        lk = next((x for x in ld["keys"] if x["id"] == lkey), None) if ld else None
        if not lk:
            raise ValueError("touche inconnue dans la bibliothèque")
        code = lk["code"]
    elif k.get("pronto"):
        code = ir.parse_pronto(str(k["pronto"]))
    else:
        code = clean_code(k.get("code"))
    role = str(k.get("role") or "")
    label = str(k.get("label") or "").strip()[:40]
    if role in LIB["keys"]:
        return role, label or LIB["keys"][role]["label"], LIB["keys"][role]["kind"], code
    if not label:
        raise ValueError("nom de la touche manquant")
    kind = "input" if role == "input" else "other"
    return ("in_" if kind == "input" else "k_") + slug(label, 30).replace("-", "_"), label, kind, code


def rename_key(did, old, new):
    """Identifiant de touche changé : entrée choisie et séquences suivent (LOCK tenu par l'appelant)."""
    if CONF["input"].get(did) == old:
        CONF["input"][did] = new
    for which in ("on", "off"):
        for s in CONF["auto"][which]:
            if s.get("device") == did and s.get("key") == old:
                s["key"] = new


def do_config(b):
    act = b.get("action")
    with LOCK:
        if act == "add_device":
            if len(CONF["devices"]) >= MAX_DEVICES:
                raise ValueError(f"{MAX_DEVICES} appareils au plus")
            ld = lib_device(b.get("lib") or "")
            name = str(b.get("name") or (ld["name"] if ld else "")).strip()[:40]
            if not name:
                raise ValueError("nom de l'appareil manquant")
            did, n = slug(name), 2
            while device(did):
                did, n = f"{slug(name, 21)}-{n}", n + 1
            keys = [dict(k) for k in ld["keys"]] if ld else []
            CONF["devices"].append({"id": did, "name": name, "lib": ld["id"] if ld else "",
                                    "brand": ld["brand"] if ld else "", "keys": keys})
            out = {"device": did}
        elif act in ("rename_device", "delete_device", "move_device", "set_key", "delete_key", "move_key"):
            dv = device(str(b.get("device", "")))
            if not dv:
                raise ValueError("appareil inconnu")
            if act == "rename_device":
                name = str(b.get("name") or "").strip()[:40]
                if not name:
                    raise ValueError("nom manquant")
                dv["name"] = name
            elif act == "delete_device":
                CONF["devices"].remove(dv)
                CONF["power"].pop(dv["id"], None)
                CONF["input"].pop(dv["id"], None)
            elif act == "move_device":
                i = CONF["devices"].index(dv)
                j = max(0, min(len(CONF["devices"]) - 1, i + (1 if b.get("dir") == "down" else -1)))
                CONF["devices"].insert(j, CONF["devices"].pop(i))
            elif act == "set_key":
                kid, label, kind, code = key_from(b)
                old = key_of(dv, str(b.get("replace") or ""))
                if old:                                     # touche modifiée, à sa place
                    # identifiant gardé (entité Home Assistant, séquences) sauf changement de rôle : rôle de la
                    # bibliothèque (Marche / veille -> Marche), ou touche libre devenue entrée et inversement
                    if kid in LIB["keys"] or old["id"] in LIB["keys"] or kind != old["kind"]:
                        new = kid
                        if new != old["id"]:
                            base, n = new, 2
                            while key_of(dv, new):
                                new, n = f"{base}_{n}", n + 1
                            rename_key(dv["id"], old["id"], new)
                            old["id"] = new
                    old.update(label=label, code=code, kind=kind)
                else:
                    if len(dv["keys"]) >= MAX_KEYS:
                        raise ValueError(f"{MAX_KEYS} touches au plus par appareil")
                    base, n = kid, 2
                    while key_of(dv, kid):
                        kid, n = f"{base}_{n}", n + 1
                    dv["keys"].append({"id": kid, "label": label, "kind": kind, "code": code})
            elif act == "delete_key":
                k = key_of(dv, str(b.get("key", "")))
                if k:
                    dv["keys"].remove(k)
            elif act == "move_key":
                k = key_of(dv, str(b.get("key", "")))
                if k:
                    i = dv["keys"].index(k)
                    j = max(0, min(len(dv["keys"]) - 1, i + (1 if b.get("dir") == "down" else -1)))
                    dv["keys"].insert(j, dv["keys"].pop(i))
            out = {"device": dv["id"]}
        elif act == "set_auto":
            CONF["auto"]["on"] = clean_steps(b.get("on"))
            CONF["auto"]["off"] = clean_steps(b.get("off"))
            out = {}
        elif act == "import":
            new = clean_conf(b.get("data"))
            CONF.update(new)                # sans la vider d'abord : les autres fils la lisent
            out = {"devices": len(new["devices"])}
        else:
            raise ValueError("action inconnue")
    save_conf()
    HA.publish_discovery()
    HA.publish_states()
    return dict(out, ok=True)


def do_learn(b):
    act = b.get("action")
    if act == "start":
        if not RX["path"]:
            raise ValueError(RX["err"] or "pas de récepteur infrarouge (réglage « Récepteur » du plugin)")
        LEARN.update(active=True, until=time.monotonic() + 30, result=None)
    elif act in ("stop", "clear"):
        LEARN.update(active=False, result=None if act == "clear" else LEARN["result"])
    else:
        raise ValueError("action inconnue")
    return {"ok": True}


def state_json():
    now = time.monotonic()
    if LEARN["active"] and now > LEARN["until"]:
        LEARN["active"] = False
    left = None
    if AUTO["present"] and not AUTO["db"] >= THRESHOLD:
        left = max(0, OFF_DELAY - (now - AUTO["since"]))
    with LOCK:
        conf = json.loads(json.dumps(CONF))
        hist = list(HISTORY[:15])
    return {
        "version": PLUGIN_VERSION, "conf": conf, "history": hist,
        "tx": {"ok": TX.fd is not None, "path": TX.path, "driver": TX.driver, "err": TX.err},
        "rx": {"ok": bool(RX["path"]), "path": RX["path"], "driver": RX["driver"], "pin": RX["pin"], "err": RX["err"],
               "want": RX_GPIO, "last": RX["last"]},
        "learn": {"active": LEARN["active"], "left": max(0, round(LEARN["until"] - now)) if LEARN["active"] else 0,
                  "result": LEARN["result"]},
        "sound": {"present": AUTO["present"], "db": AUTO["db"], "emitter": AUTO["lv"], "threshold": THRESHOLD,
                  "on_delay": ON_DELAY, "off_delay": OFF_DELAY, "off_in": left, "last": AUTO["last"]},
        "sent": {"count": SEND["count"], "errors": SEND["errors"], "queue": JOBS.qsize(),
                 "xrun_during": XRUN["during"], "xrun_other": XRUN["other"]},
        "ha": {"enabled": bool(MQTT_HOST), "connected": HA.connected, "text": HA.status_text(), "base": HA.base,
               "prefix": HA_PREFIX, "port": WEB_PORT},
    }


# ------------------------------------------------------------------ page

class Page(BaseHTTPRequestHandler):
    timeout = 30                            # connexion muette : fermée, sans garder un fil occupé

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json", extra=()):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in list(ap.SEC_HEADERS) + list(extra):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not ap.web_guard(self):              # mêmes noms d'hôte et même mot de passe que la page web
            return
        path = self.path.split("?", 1)[0]
        if path == "/":
            try:
                with open(PAGE, "rb") as f:
                    pg = ap.web_lang(self, f.read()) if hasattr(ap, "web_lang") else f.read()      # SDK d'avant 1.7
                return self.send(200, pg, "text/html")
            except OSError:
                return self.send(500, b"page absente", "text/plain")
        if path == "/api/state":
            return self.send(200, state_json())
        if path == "/api/library":
            return self.send(200, {k: LIB.get(k) for k in ("devices", "keys", "types", "about")})
        if path == "/api/export":
            with LOCK:
                data = json.dumps(CONF, ensure_ascii=False, indent=1).encode()
            return self.send(200, data, "application/json",
                             [("Content-Disposition", 'attachment; filename="telecommande-audiopitx.json"')])
        self.send(404, {"error": "introuvable"})

    def do_POST(self):
        if not ap.web_guard(self):
            return
        path = self.path.split("?", 1)[0]
        if self.headers.get("X-IR") != "1":                    # requête venue d'un autre site
            return self.send(403, {"error": "en-tête X-IR: 1 manquant"})
        try:
            n = int(self.headers.get("Content-Length", 0) or 0)
            if n > 256 << 10:
                raise ValueError("requête trop grande")
            body = json.loads(self.rfile.read(max(n, 0)) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("JSON invalide")
            if path == "/api/send":
                step = parse_send(body)
                submit([step], body.get("origin") if body.get("origin") in ("page", "Home Assistant") else "API")
                return self.send(200, {"ok": True, "queued": JOBS.qsize()})
            if path == "/api/sequence":
                which = body.get("which")
                if which not in ("on", "off"):
                    raise ValueError("séquence on ou off")
                run_sequence(which, "page : séquence « son présent »" if which == "on" else "page : séquence « silence »")
                return self.send(200, {"ok": True})
            if path == "/api/auto":
                set_auto(bool(body.get("active")))
                return self.send(200, {"ok": True})
            if path == "/api/config":
                return self.send(200, do_config(body))
            if path == "/api/learn":
                return self.send(200, do_learn(body))
            return self.send(404, {"error": "introuvable"})
        except RecursionError:                                  # JSON imbriqué à l'excès
            return self.send(400, {"error": "JSON invalide"})
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError) as e:
            return self.send(400, {"error": str(e)})


def serve():
    try:
        if hasattr(ap, "web_server"):
            srv = ap.web_server(WEB_PORT, Page)
        else:                               # SDK d'avant 1.4.2
            srv = ThreadingHTTPServer(("0.0.0.0", WEB_PORT), Page)
    except OSError as e:
        ap.log(f"Page impossible sur le port {WEB_PORT} : {e}")
        return
    srv.daemon_threads = True
    srv.serve_forever()


# ------------------------------------------------------------------ programme

def publish_status():
    TX.ensure(wait=False)                       # émetteur apparu (overlay chargé après le démarrage du plugin)
    items = {}
    if TX.fd is not None:
        items["Émetteur"] = f"{TX.driver} ({TX.path})"
    items["Récepteur"] = (f"{RX['driver']}" + (f", GPIO{RX['pin']}" if RX["pin"] is not None else "")) if RX["path"] \
        else ("aucun" if RX_GPIO == "off" else RX["err"] or "…")
    with LOCK:
        n = len(CONF["devices"])
        auto = CONF["auto"]
        has_seq = bool(auto["on"] or auto["off"])
        active = auto["active"]
    if AUTO["lv"]:
        items["Son"] = ("présent" if AUTO["present"] else "silence") + f" ({fr(AUTO['db'])} dBFS, seuil {fr(THRESHOLD)})"
    items["Automatique"] = ("en marche" if active else "suspendu") if has_seq else "aucune séquence"
    items["Envois"] = f"{SEND['count']}" + (f", {SEND['errors']} échec(s)" if SEND["errors"] else "")
    items["Débordements audio pendant les envois"] = str(XRUN["during"])
    if HISTORY:
        h = HISTORY[0]
        items["Dernier envoi"] = f"{time.strftime('%H:%M:%S', time.localtime(h['t']))} · {h['text']}" + \
            ("" if h["ok"] else f" : {h['msg']}")
    items["Home Assistant"] = HA.status_text()
    if TX.fd is None and TX.err:
        text, ok = TX.err, False
    else:
        text, ok = f"Prêt · {n} appareil{'s' if n > 1 else ''}" + (" · apprentissage en cours" if LEARN["active"] else ""), True
    ap.status(text, ok, data={"sound": bool(AUTO["present"]), "auto": active, "devices": n}, **items)


def main():
    global PLUGIN_VERSION
    try:
        with open(os.path.join(HERE, "plugin.json"), encoding="utf-8") as f:
            PLUGIN_VERSION = json.load(f).get("version", "?")
    except (OSError, ValueError):
        pass
    load_library()
    load_conf()
    ap.log(f"Télécommande infrarouge {PLUGIN_VERSION} : {len(CONF['devices'])} appareil(s), bibliothèque de "
           f"{len(LIB['devices'])} appareils, page sur le port {WEB_PORT}, seuil {THRESHOLD:g} dBFS")
    TX.ensure()
    threading.Thread(target=sender, daemon=True).start()
    threading.Thread(target=rx_loop, daemon=True).start()
    threading.Thread(target=serve, daemon=True).start()
    HA.start()
    shown = 0.0
    while not ap.stopping.is_set():
        auto_tick()
        act = ap.command()
        try:
            if act == "auto_off":
                set_auto(False)
            elif act == "auto_on":
                set_auto(True)
            elif act == "run_on":
                run_sequence("on", "bouton : séquence « son présent »")
            elif act == "run_off":
                run_sequence("off", "bouton : séquence « silence »")
        except (ValueError, OSError) as e:      # OSError : carte SD pleine ou en lecture seule
            ap.log(f"Action {act} : {e}")
        now = time.monotonic()
        if now - shown >= 2 or act:
            shown = now
            publish_status()
        ap.stopping.wait(0.25)                  # 4 relevés par seconde : assez pour le son, peu de calcul
    if HA.client:
        HA.pub(HA.base + "/status", "offline")
        HA.client.stop()


if __name__ == "__main__":
    main()
