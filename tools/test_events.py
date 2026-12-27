#!/usr/bin/env python3
"""Boîte noire du Pi (web/audiopitx_events.py) : démarrages, coupures, services relancés, sur un faux Pi dont l'heure et
les services sont joués par l'essai. Usage : python3 tools/test_events.py"""
import json, os, shutil, sys, tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web"))
import audiopitx_events as events  # noqa: E402

FAILS = 0


def check(name, ok, detail=""):
    global FAILS
    print(f"{'OK    ' if ok else 'ÉCHEC '} {name}{'' if ok else ' : ' + str(detail)}")
    FAILS += not ok


class Pi:
    def __init__(self):
        self.T = tempfile.mkdtemp(prefix="apx-events-")
        self.disk, self.ram = os.path.join(self.T, "lib", "events.json"), os.path.join(self.T, "run.json")
        self.now, self.mono, self.up, self.n, self.writes = 1.8e9, 5000.0, 30.0, 0, 0
        self.svc, self.thr, self.release, self.why = {"audiopitx-engine": ("active", 0)}, 0, "0.9.2", "watchdog"
        events.time = self
        events.boot_id = lambda: f"b{self.n}"
        self.start()

    def time(self):
        return self.now

    def monotonic(self):
        return self.mono

    def write(self, path, txt):
        if path == self.disk:
            self.writes += 1
        with open(path, "w", encoding="utf-8") as f:
            f.write(txt)

    def start(self):
        self.ev = events.Events(self.disk, self.ram, self.write)

    def run(self, seconds):
        for _ in range(int(seconds // 60)):
            self.now, self.mono, self.up = self.now + 60, self.mono + 60, self.up + 60
            self.tick()

    def tick(self):
        self.ev.tick(dict(self.svc), self.thr, self.release, self.now, self.up, f"b{self.n}", lambda u: self.why)

    def reboot(self, clean, off=600):
        if clean:
            self.ev.close()
        self.now, self.up, self.n = self.now + off, 30.0, self.n + 1
        self.mono = 60.0
        if os.path.exists(self.ram):
            os.unlink(self.ram)
        self.svc = {k: ("active", 0) for k in self.svc}
        self.thr = 0
        self.start()
        self.tick()

    def kinds(self):
        return [e["kind"] for e in self.ev.events]

    def last(self):
        return self.ev.events[-1]


def main():
    p = Pi()
    p.svc["audiopitx-dlna"] = ("active", 7)                    # relances d'avant la boîte noire
    p.thr = 0x50000
    p.tick()
    check("premier lancement : rien à raconter sur le passé", p.kinds() == [], p.kinds())
    n = p.writes
    p.run(6 * 3600)
    check("6 h sans rien : une écriture par heure", p.writes - n == 6 and p.kinds() == [], p.writes - n)
    p.reboot(clean=True)
    check("redémarrage normal", p.kinds() == ["boot"] and p.last()["t"] == round(p.now - 30), p.ev.events)
    p.run(1800)
    before = p.now
    p.reboot(clean=False)
    check("coupure de courant : vue, avec la dernière heure connue à une heure près",
          p.kinds() == ["boot", "cut"] and 0 <= before - p.last()["last"] <= 3600, p.last())
    p.start()                                                  # page web relancée, même démarrage
    p.tick()
    check("page web relancée : ni démarrage ni coupure", p.kinds() == ["boot", "cut"], p.kinds())
    p.ev.close()
    p.start()
    p.tick()
    p.reboot(clean=False)
    check("page arrêtée puis relancée, puis coupure : vue", p.kinds()[-1] == "cut", p.kinds())
    p.svc["audiopitx-engine"] = ("active", 1)
    p.tick()
    e = p.last()
    check("service relancé, avec la raison", (e["kind"], e["unit"], e["n"], e["why"]) == ("service", "audiopitx-engine", 1, "watchdog"), e)
    p.start()
    p.tick()
    check("page web relancée : relance pas comptée deux fois", p.last() == e, p.last())
    k, n = len(p.ev.events), p.writes
    for i in range(2, 242):                                    # 4 h en boucle : une relance par minute
        p.svc["audiopitx-engine"] = ("activating", i)
        p.run(60)
    check("service en boucle 4 h : une seule ligne, son compte", len(p.ev.events) == k and p.last()["n"] == 241, p.last())
    check("service en boucle 4 h : 9 écritures au plus", p.writes - n <= 9, p.writes - n)
    p.svc["audiopitx-engine"] = ("active", 0)                  # relancé à la main : compteur remis à zéro
    p.tick()
    check("compteur remis à zéro : rien de plus", len(p.ev.events) == k and p.last()["n"] == 241, p.last())
    p.why = "start-limit-hit"
    for _ in range(3):
        p.svc["audiopitx-dlna"] = ("failed", 0)
        p.run(60)
    check("service abandonné : une seule ligne", p.kinds().count("failed") == 1 and p.last()["unit"] == "audiopitx-dlna", p.kinds())
    p.svc["audiopitx-dlna"] = ("active", 0)
    p.run(60)
    p.svc["audiopitx-dlna"] = ("failed", 0)
    p.run(60)
    check("abandonné de nouveau après un retour : noté", p.kinds().count("failed") == 2, p.kinds())
    p.thr = 0x50005
    p.run(300)
    check("alimentation trop faible : une ligne par démarrage", p.kinds().count("power") == 1, p.kinds())
    p.release = "0.9.3"
    p.tick()
    check("nouvelle version", (p.last()["kind"], p.last()["old"], p.last()["new"]) == ("release", "0.9.2", "0.9.3"), p.last())
    for _ in range(100):
        p.reboot(clean=True)
    check(f"{events.MAX} événements au plus, fichier petit", len(p.ev.events) == events.MAX and os.path.getsize(p.disk) < 12000,
          os.path.getsize(p.disk))
    for txt in ("", "{", "[]", "null", '{"events":5,"boot":[],"alive":"x"}', '{"events":[5,{},{"kind":[],"t":1},{"kind":"boot","t":"x"}]}',
                "[" * 50000):
        with open(p.disk, "w") as f:
            f.write(txt)
        with open(p.ram, "w") as f:
            f.write(txt)
        try:
            p.start()
            p.tick()
            ok = p.ev.listing(str) == [] and json.loads(open(p.disk, encoding="utf-8").read())["boot"] == f"b{p.n}"
        except Exception as e2:
            ok = False
            print(repr(e2))
        check(f"fichiers abîmés ({txt[:20]!r}) : repart de zéro", ok, p.ev.events)

    def full(path, txt):
        raise OSError(28, "plus de place")
    p.ev.write = full
    p.thr = 0
    p.svc["audiopitx-dlna"] = ("active", 9)
    try:
        p.tick()
        check("carte pleine : la page continue, l'événement reste affiché", p.last()["kind"] == "service")
    except OSError as e3:
        check("carte pleine", False, e3)
    shutil.rmtree(p.T)
    print(f"Boîte noire : {FAILS} échec(s)" if FAILS else "Boîte noire : OK")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
