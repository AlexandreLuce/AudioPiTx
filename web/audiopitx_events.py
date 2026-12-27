"""AudioPiTx : la « boîte noire » du Raspberry Pi, gardée d'un démarrage à l'autre.

Sur Raspberry Pi OS, le journal du système est en mémoire : après un redémarrage, plus rien ne dit ce qui s'est passé
avant. La page web note donc quelques événements dans un petit fichier de la carte SD (MAX au plus, environ 10 Ko) :
redémarrages, coupures de courant, services relancés ou abandonnés par systemd, alimentation trop faible, surchauffe,
changements de version. La page les affiche dans l'onglet Statut (GET /api/events).

Coupure de courant : à son arrêt, la page web écrit « arrêt normal ». Si ce mot manque au démarrage suivant, le Pi s'est
arrêté sans prévenir (courant coupé, ou système bloqué), entre la dernière heure notée et ce démarrage.

Usure de la carte SD : une écriture par événement, une par heure sinon. Un service qui redémarre en boucle ne fait qu'une
ligne, avec son compte, écrite toutes les 30 min au plus. Les compteurs du démarrage en cours sont en mémoire (/run).
"""
import json, os, re, subprocess, threading, time

MAX = 60                                    # événements gardés
PERIOD = 60                                 # s entre deux relevés
ALIVE_S = 3600                              # s entre deux « encore en marche »
LOOP_SAVE_S = 1800                          # s entre deux écritures pour un service qui redémarre en boucle
SAME_S = 3600                               # relances du même service à moins d'une heure l'une de l'autre : une seule ligne
# vcgencmd get_throttled, bits « vu depuis le démarrage »
POWER = {16: "power", 19: "hot"}
FAILED_WITH = re.compile(r"Failed with result '([a-z-]+)'")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:
        return ""


def uptime():
    try:
        with open("/proc/uptime") as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return 0.0


def clock_ok():
    """Un Pi n'a pas d'horloge : l'heure n'est juste qu'une fois demandée au réseau (ou au bout de 5 min, sans réseau)."""
    return os.path.exists("/run/systemd/timesync/synchronized") or uptime() > 300


def cause(unit):
    """Raison donnée par systemd à la dernière relance d'un service : watchdog, exit-code, signal, oom-kill… ou « »."""
    try:
        out = subprocess.run(["journalctl", "-u", unit, "-n", "80", "--since", "-10min", "-o", "cat", "--no-pager"],
                             capture_output=True, text=True, errors="replace", timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    return (FAILED_WITH.findall(out) or [""])[-1]


class Events:
    def __init__(self, path, run_path, write):
        """path : fichier gardé (carte SD) ; run_path : compteurs du démarrage en cours (mémoire) ;
        write(chemin, texte) : écriture d'un coup, forcée jusqu'à la carte."""
        self.path, self.run_path, self.write = path, run_path, write
        self.lock = threading.RLock()
        d = _read(path)
        ev = d.get("events")
        self.events = [e for e in ev if isinstance(e, dict) and isinstance(e.get("kind"), str)
                       and isinstance(e.get("t"), (int, float))][-MAX:] if isinstance(ev, list) else []
        self.boot = d.get("boot") if isinstance(d.get("boot"), str) else ""
        self.alive = d.get("alive") if isinstance(d.get("alive"), (int, float)) else 0
        self.clean, self.release = d.get("clean") is True, d.get("release")
        self.first = not self.boot          # tout premier lancement : rien à raconter sur ce qui précède
        self.run = _read(run_path)
        if not isinstance(self.run.get("restarts"), dict) or not isinstance(self.run.get("failed"), list):
            self.run = {"restarts": {}, "failed": [], "power": 0}
            self.fresh = True
        else:
            self.fresh = False
        self.saved = 0.0                    # instant (time.monotonic) de la dernière écriture
        self.dirty = False
        self.rev = 0

    # -- écriture

    def save(self):
        self.saved, self.dirty = time.monotonic(), False
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self.write(self.path, json.dumps({"boot": self.boot, "alive": round(self.alive), "clean": self.clean,
                                              "release": self.release, "events": self.events}, ensure_ascii=False))
        except OSError as e:                # carte pleine ou en lecture seule : la page continue
            print("Boîte noire :", e, flush=True)

    def add(self, kind, t, **more):
        self.events = (self.events + [{"t": round(t), "kind": kind, **more}])[-MAX:]
        self.rev += 1

    # -- relevés

    def booted(self, now, up, release, bid):
        """Démarrage pas encore raconté ? (seulement quand l'heure est juste)"""
        news = False
        if bid != self.boot:
            if not self.first:
                kind, more = ("boot", {}) if self.clean else ("cut", {"last": round(self.alive)})
                self.add(kind, now - up, **more)
            self.boot, news = bid, True
        if release != self.release:
            if self.release:
                self.add("release", now, old=str(self.release), new=release)
            self.release, news = release, True
        if self.clean:                      # la page tourne : jusqu'à son arrêt, tout arrêt du Pi est une coupure
            self.clean, news = False, True
        return news

    def services(self, now, states, why):
        """states : {service: (état, relances depuis le démarrage)}."""
        news = False
        seen = self.run["restarts"]
        for unit, (active, n) in states.items():
            old = seen.get(unit)
            old = old if isinstance(old, int) else n if self.fresh and self.first else 0
            seen[unit] = n
            d = n - (old if n >= old else 0)            # compteur remis à zéro : service relancé à la main
            if d > 0:
                last = next((e for e in reversed(self.events) if e["kind"] == "service" and e.get("unit") == unit), None)
                if last and now - last.get("t2", last["t"]) < SAME_S:
                    last.update(n=last.get("n", 1) + d, t2=round(now))
                    self.rev += 1
                    self.dirty = True
                else:
                    self.add("service", now, unit=unit, n=d, why=why(unit))
                    news = True
            if active == "failed" and unit not in self.run["failed"]:
                self.run["failed"].append(unit)
                self.add("failed", now, unit=unit, why=why(unit))
                news = True
            elif active == "active" and unit in self.run["failed"]:
                self.run["failed"].remove(unit)
        return news

    def power(self, now, throttled):
        news = False
        seen = self.run.get("power") if isinstance(self.run.get("power"), int) else 0
        for bit, kind in POWER.items():
            if (throttled or 0) >> bit & 1 and not seen >> bit & 1:
                seen |= 1 << bit
                if not (self.first and self.fresh):
                    self.add(kind, now)
                    news = True
        self.run["power"] = seen
        return news

    def tick(self, states, throttled, release, now=None, up=None, bid=None, why=cause):
        now, up, bid = now or time.time(), uptime() if up is None else up, bid or boot_id()
        with self.lock:
            before = json.dumps(self.run)
            news = self.booted(now, up, release, bid)
            news |= self.services(now, states, why)
            news |= self.power(now, throttled)
            self.alive, self.first, self.fresh = now, False, False
            idle = time.monotonic() - self.saved
            if news or idle >= ALIVE_S or (self.dirty and idle >= LOOP_SAVE_S):
                self.save()
            if json.dumps(self.run) != before:
                try:
                    self.write(self.run_path, json.dumps(self.run))
                except OSError:
                    pass

    def close(self):
        """Arrêt normal de la page web (donc du Pi, si c'est lui qui s'arrête)."""
        with self.lock:
            if self.boot and self.boot == boot_id():    # sinon, ce démarrage n'est pas encore raconté
                self.alive, self.clean = time.time(), True
                self.save()

    def summary(self):
        with self.lock:
            last = self.events[-1]["t"] if self.events else 0
            return {"rev": f"{last}-{self.rev}", "count": len(self.events)}

    def listing(self, names):
        """Du plus récent au plus ancien ; names(service) : nom affiché."""
        with self.lock:
            return [dict(e, name=names(e["unit"])) if isinstance(e.get("unit"), str) else dict(e)
                    for e in reversed(self.events)]

    def loop(self, read):
        """Relevé régulier, dans son fil ; read() -> (états, throttled, version)."""
        while not clock_ok():
            time.sleep(5)
        while True:
            try:
                self.tick(*read())
            except Exception as e:          # jamais au prix de la page web
                print("Boîte noire :", repr(e), flush=True)
            time.sleep(PERIOD)
