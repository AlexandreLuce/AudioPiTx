#!/usr/bin/env python3
"""Plugin Égaliseur automatique : calcul du réglage sur des sons de synthèse à l'équilibre connu, puis le vrai plugin lancé
en boucle fermée. Un faux moteur écrit le flux commun et lui applique les réglages reçus par une fausse page web : le
son que le plugin a réglé est mesuré ensuite. Sans matériel, ni réseau, ni root ; numpy nécessaire (sinon sauté).

Usage : python3 tools/test_autoeq.py [-v]"""
import importlib.util, json, math, mmap, os, struct, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import numpy as np
except ImportError:
    print("numpy absent : essai du plugin Égaliseur automatique sauté (sudo apt install python3-numpy)")
    sys.exit(0)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "engine"), os.path.join(ROOT, "plugins", "sdk")]
TMP = tempfile.TemporaryDirectory(prefix="audiopitx-autoeq-", ignore_cleanup_errors=True)
os.environ.update(STATE_DIRECTORY=os.path.join(TMP.name, "s0"), RUNTIME_DIRECTORY=os.path.join(TMP.name, "r0"))
import audiopitx_bus as bus  # noqa: E402
spec = importlib.util.spec_from_file_location("autoeq", os.path.join(ROOT, "plugins", "autoeq", "main.py"))
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)

VERBOSE, FAILS = "-v" in sys.argv[1:], 0
CAP, GUARD = 1 << 16, 1 << 13
# Bruit de la boucle fermée : 15,5 pas de mesure du plugin (4096 trames à 48 kHz). Avec un nombre entier de pas, chaque tour
# retomberait sur les mêmes blocs : le réglage dépendrait alors de l'instant où l'écoute commence (jusqu'à 0,3 dB, 0,7 à
# 31 Hz), quelle que soit sa durée. Ici, le 2e tour tombe entre les blocs du 1er : deux tours donnent toujours la même mesure.
LOOP = CAP - 2048
FLAT = {"eq_on": 0, "bypass": 0, "geq_on": 1, "geq_bypass": 0, **{k: 0.0 for k in A.KEYS},
        "b1_gain": 0.0, "b1_freq": 100.0, "b1_q": 0.71, "b1_shelf": 1, "b2_gain": 0.0, "b2_freq": 400.0, "b2_q": 1.0,
        "b3_gain": 0.0, "b3_freq": 2500.0, "b3_q": 1.0, "b4_gain": 0.0, "b4_freq": 8000.0, "b4_q": 0.71, "b4_shelf": 1,
        "flt_on": 1, "flt_bypass": 1, "flt2_bypass": 1, "fx_on": 1, "fx_bypass": 1, "dly_on": 1, "dly_bypass": 1}


def check(name, ok, detail=""):
    global FAILS
    if VERBOSE or not ok:
        print(f"{name:<86} {'OK' if ok else 'ÉCHEC'}  {detail}", flush=True)
    FAILS += not ok


def noise(rate, octaves, rms_db=-20.0, frames=CAP, seed=3):
    """Bruit stéréo qui boucle sans raccord, d'équilibre donné (dB par octave, courbe lissée entre les centres)."""
    f = np.fft.rfftfreq(frames, 1 / rate)
    db = np.interp(np.log2(np.maximum(f, 1)), np.log2(A.F), octaves) - 10 * np.log10(np.maximum(f, 1))
    mag = np.where((f >= 20) & (f <= 20000), 10 ** (db / 20), 0)
    x = np.fft.irfft(mag * np.exp(2j * np.pi * np.random.default_rng(seed).random((2, len(f)))), frames)
    return x * 10 ** (rms_db / 20) / math.sqrt((x ** 2).mean())


def equalize(x, eq, rate):
    f = np.fft.rfftfreq(x.shape[1], 1 / rate)
    f[0] = 1e-3
    return np.fft.irfft(np.fft.rfft(x) * A.geq_h(f, A.geq_now(eq), rate) * A.peq_h(f, eq), x.shape[1])


def pcm(x):
    return (np.clip(np.round(x.T * 2 ** 23), -2 ** 23, 2 ** 23 - 1).astype("<i4") * 256).tobytes()


def spectrum(x, rate, loops=3):
    sp = A.Spectrum(rate, -50)
    for _ in range(loops):
        sp.feed(pcm(x), 2)
    return sp


def shape(x, rate):
    sp = spectrum(x, rate)
    return A.levels(sp, sp.power)


def same(g, h):
    """Même réglage, à la précision de la mesure près : 31 Hz n'a que quatre raies."""
    d = np.abs(np.subtract(g, h)).round(3)          # gains au dixième : 3,1 - 2,8 dépasse 0,3 de 3e-16
    return d[0] <= 0.7 and d[1:].max() <= 0.3


def loudness(lv):
    return 10 * math.log10((10 ** (lv / 10) * A.LOUD).sum())


TILT = np.array([3, 5, 3, 0, -2, -1, 0, -3, -5, -4.0])          # source trop grave et terne : à corriger


def compute_tests():
    neutral = A.TARGETS["neutral"][1]
    for rate in (44100, 48000, 96000, 192000):
        x = noise(rate, neutral + TILT, frames=CAP * 4)
        g, drop = A.compute(spectrum(x, rate, 1), FLAT, neutral, 1.0, 9)
        y = equalize(x, dict(FLAT, **dict(zip(A.KEYS, g))), rate)
        err = shape(y, rate) - neutral
        err -= err.mean()
        check(f"{rate} Hz : la source rejoint la courbe visée", drop == 0 and abs(err).max() < 0.4, f"{np.round(err, 2)} {g}")
        diff = loudness(shape(y, rate)) - loudness(shape(x, rate))
        check(f"{rate} Hz : niveau perçu inchangé", abs(diff) < 0.3, f"{diff:+.2f} dB")
    rate = 48000
    x = noise(rate, neutral + TILT)
    base, _ = A.compute(spectrum(x, rate), FLAT, neutral, 0.75, 6)
    for name, eq in (("déjà réglé", dict(FLAT, **dict(zip(A.KEYS, base)))),
                     ("10 bandes mal réglé", dict(FLAT, **dict(zip(A.KEYS, (-8, 6, 0, 5, -7, 3, 0, 9, -9, 4))))),
                     ("paramétrique en service", dict(FLAT, eq_on=1, b1_gain=6.0, b2_gain=-5.0, b3_gain=4.0, b4_gain=-7.0))):
        g, _ = A.compute(spectrum(equalize(x * 0.3, eq, rate), rate), eq, neutral, 0.75, 6)
        check(f"même réglage quel que soit celui de départ : {name}", same(g, base), f"{g} / {base}")
    ref = dict(FLAT, geq_1=9.0, geq_5=5.0, geq_bypass=1)
    check("10 bandes en bypass : ses gains ne comptent pas", A.geq_now(ref) == [0.0] * 10)
    for limit in (3, 6):
        g, _ = A.compute(spectrum(noise(rate, neutral + 4 * TILT), rate), FLAT, neutral, 1.0, limit)
        check(f"correction limitée à {limit} dB", max(g) <= limit and min(g) >= -12, str(g))
    voice = noise(rate, np.array([-90, -80, -10, -3, 0, -6, -11, -16, -50, -90.0]))
    g, _ = A.compute(spectrum(voice, rate), FLAT, neutral, 1.0, 6)
    check("bandes sans son (téléphone, parole) : pas remontées", max(g[0], g[1], g[8], g[9]) <= 0, str(g))
    loud = noise(rate, neutral - TILT, frames=CAP * 4)
    loud *= 0.97 / np.abs(loud).max()
    sp = spectrum(loud, rate, 1)
    g, drop = A.compute(sp, FLAT, neutral + 2 * TILT, 1.0, 9)
    peak = 20 * math.log10(np.abs(equalize(loud, dict(FLAT, **dict(zip(A.KEYS, g))), rate)).max())
    check("son déjà au maximum : crêtes sous 0 dBFS après réglage", drop > 0.5 and peak < -0.5, f"crête {peak:.2f}, baisse {drop:.2f}")
    sp.lim = 3.0
    g2, drop2 = A.compute(sp, FLAT, neutral + 2 * TILT, 1.0, 9)
    check("limiteur de sortie en action : ce qu'il retient compte dans les crêtes", 2.5 < drop2 - drop < 3.5, f"{drop:.2f} puis {drop2:.2f}")


# ---------------------------------------------------------------- vrai plugin, en boucle fermée

class Bench:
    """Faux moteur (flux commun, niveaux) et fausse page web (/api/eq)."""

    def __init__(self, x, rate):
        self.x, self.rate, self.eq, self.posts, me = x, rate, dict(FLAT), [], self
        self.shm = tempfile.mkdtemp(dir=TMP.name)
        self.path = os.path.join(self.shm, "audio")
        with open(self.path, "w+b") as f:
            f.truncate(bus.HDR + CAP * 8)
            self.mm = mmap.mmap(f.fileno(), bus.HDR + CAP * 8)
        struct.pack_into("<8sIIIIIIII", self.mm, 0, bus.MAGIC, 1, bus.HDR, rate, 2, 4, 24, CAP, GUARD)
        self.seq, self.pos, self.t0, self.stop = 0, 0, time.monotonic(), threading.Event()
        self.fill()
        self.beat()

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                n = int(self.headers.get("Content-Length") or 0)
                if self.command == "POST":
                    me.posts.append(json.loads(self.rfile.read(n)))
                    me.set(**me.posts[-1])
                out = json.dumps(me.eq).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            do_POST = do_GET
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.th = threading.Thread(target=self.run, daemon=True)
        self.th.start()

    def fill(self):
        self.pcm = pcm(equalize(self.x, self.eq, self.rate))

    def write(self, end):
        """Son joué depuis le dernier passage, jusqu'à la trame end : la source boucle, à son propre rythme, dans l'anneau."""
        at, loop = max(self.pos, end - CAP), len(self.pcm) // 8
        while at < end:
            i, j = at % CAP, at % loop
            n = min(end - at, CAP - i, loop - j)
            self.mm[bus.HDR + i * 8:bus.HDR + (i + n) * 8] = self.pcm[j * 8:(j + n) * 8]
            at += n
        self.pos = end

    def set(self, **k):
        self.eq = dict(self.eq, **k)
        self.fill()

    def beat(self):
        now = time.monotonic_ns()
        self.write(int((now / 1e9 - self.t0) * self.rate))
        struct.pack_into("<I", self.mm, 40, self.seq + 1)
        struct.pack_into("<IqqIIII", self.mm, 44, self.pos & bus.M32, now, now, bus.RUNNING, 0, 0, 1)
        self.seq += 2
        struct.pack_into("<I", self.mm, 40, self.seq)

    def close(self):
        self.stop.set()
        self.th.join()
        self.srv.shutdown()
        self.mm.close()

    def run(self):
        last = 0.0
        while not self.stop.wait(0.005):
            self.beat()
            if time.monotonic() - last > 0.1:
                last = time.monotonic()
                tmp = os.path.join(self.shm, "level.tmp")
                with open(tmp, "w") as f:
                    json.dump({"t": time.time(), "eq": self.eq, "lim": 0.0}, f)
                try:
                    os.replace(tmp, os.path.join(self.shm, "audiopitx-level"))
                except PermissionError:             # Windows : lu à cet instant
                    pass


class Run:
    def __init__(self, b, name, **settings):
        self.d = os.path.join(TMP.name, name)
        os.makedirs(os.path.join(self.d, "state"), exist_ok=True)
        os.makedirs(os.path.join(self.d, "run"), exist_ok=True)
        env = dict(os.environ, AUDIOPITX_API=f"http://127.0.0.1:{b.srv.server_address[1]}", AUDIOPITX_BUS=b.path, AUDIOPITX_SHM=b.shm,
                   STATE_DIRECTORY=os.path.join(self.d, "state"), RUNTIME_DIRECTORY=os.path.join(self.d, "run"), PYTHONUTF8="1",
                   PYTHONPATH=os.pathsep.join(sys.path[:2]), PYTHONDONTWRITEBYTECODE="1", OPENBLAS_NUM_THREADS="1",
                   **{"DURATION": str(2 * LOOP / b.rate), "STRENGTH": "100", **{k: str(v) for k, v in settings.items()}})
        self.log = open(os.path.join(self.d, "log"), "w+", encoding="utf-8")
        self.p = subprocess.Popen([sys.executable, os.path.join(ROOT, "plugins", "autoeq", "main.py")], env=env, stdout=self.log,
                                  stderr=subprocess.STDOUT)

    def status(self):
        try:
            with open(os.path.join(self.d, "run", "status.json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {"text": "", "ok": None, "items": []}

    def act(self, a):
        tmp = os.path.join(self.d, "run", "cmd.t")
        with open(tmp, "w") as f:
            f.write(a)
        os.replace(tmp, os.path.join(self.d, "run", "cmd"))

    def wait(self, text, timeout=12):
        end = time.monotonic() + timeout
        while time.monotonic() < end and self.p.poll() is None:
            if text in self.status()["text"]:
                return True
            time.sleep(0.05)
        return False

    def end(self):
        self.p.terminate()
        self.p.wait(10)
        self.log.seek(0)
        out = self.log.read()
        self.log.close()
        return out


def blocker_tests():
    """Mesure refusée seulement si le son de l'entrée passe par un effet ; avec le mixage, selon ses départs."""
    flt, dly, fx = {"flt_bypass": 0}, {"dly_bypass": 0}, {"fx_bypass": 0}
    mix = {"mix_on": 1, "mix_bypass": 0, "mix_flt_pos": 0, "mix_sir_echo": 50.0, "mix_sir_rev": 30.0}
    for what, eq, want in (
            ("rien en service", {}, None), ("délai en série", dly, "délai"), ("filtre en série", flt, "filtre"),
            ("mixage en bypass : effets en série", {**mix, **dly, "mix_bypass": 1}, "délai"),
            ("mixage : effets pour la sirène seule", {**mix, **flt, **dly, **fx}, None),
            ("mixage : entrée dans le délai", {**mix, **dly, "mix_in_dly": 20.0}, "délai"),
            ("mixage : entrée dans la réverbération", {**mix, **fx, "mix_in_rev": 5.0}, "réverbération"),
            ("mixage : départ ouvert, effet en bypass", {**mix, "mix_in_echo": 40.0}, None),
            ("mixage : entrée dans le filtre", {**mix, **flt, "mix_in_flt": 50.0}, "filtre"),
            ("mixage : filtre en série sur l'entrée", {**mix, **flt, "mix_flt_pos": 1}, "filtre"),
            ("mixage : filtre en série sur la sirène", {**mix, **flt, "mix_flt_pos": 2, "mix_in_flt": 50.0}, None),
            ("mixage : la sirène sonne", {**mix, "sir_act": 1}, "sirène")):
        got = A.blocker({**FLAT, **eq})
        check(f"mesure possible ou refusée : {what}", got is None if want is None else bool(got) and want in got, str(got))


def loop_tests():
    rate, neutral = 48000, A.TARGETS["neutral"][1]
    b = Bench(noise(rate, neutral + TILT, frames=LOOP), rate)
    r, ref = Run(b, "a"), Run(b, "ref", TARGET="reference", LIMIT_DB=9)
    try:
        check("prêt au démarrage, égaliseur intact", r.wait("Prêt") and not b.posts, r.status())
        r.act("swap")
        check("rien à comparer : dit, rien de changé", r.wait("Aucun réglage d'avant") and not b.posts, r.status())
        r.act("run")
        check("écoute en cours : avancement publié", r.wait("Écoute en cours"), r.status())
        ok = r.wait("Réglé")
        err = shape(equalize(b.x, b.eq, rate), rate) - neutral
        err -= err.mean()
        check("Régler maintenant : le son en sortie suit la courbe visée", ok and abs(err).max() < 0.5, f"{np.round(err, 2)} {r.status()}")
        check("bandes réglées affichées tout de suite", ["Bandes", "toutes à 0 dB"] not in r.status()["items"], r.status())
        check("un seul réglage envoyé, 10 bandes et bypass seulement",
              len(b.posts) == 1 and set(b.posts[0]) == {*A.KEYS, "geq_bypass"}, str(b.posts))
        first = [b.eq[k] for k in A.KEYS]
        r.act("swap")
        check("comparer : réglage d'avant remis", r.wait("Réglage d'avant") and not any(b.eq[k] for k in A.KEYS), str(b.eq))
        r.act("swap")
        time.sleep(1)
        check("comparer encore : réglage automatique revenu", [b.eq[k] for k in A.KEYS] == first, str(b.eq))
        r.act("run")
        r.wait("Écoute en cours")
        check("recommencer : même réglage, sans dérive", r.wait("Réglé") and same([b.eq[k] for k in A.KEYS], first),
              f"{[b.eq[k] for k in A.KEYS]} / {first}")

        n = len(b.posts)
        r.act("run")
        r.wait("Écoute en cours")
        r.act("cancel")
        check("arrêter l'écoute", r.wait("Mesure arrêtée") and r.status()["ok"] is None and len(b.posts) == n, r.status())
        r.act("run")
        r.wait("Écoute en cours")
        time.sleep(0.6)
        b.set(geq_3=5.0)
        check("curseur touché pendant l'écoute : la main reste à l'utilisateur",
              r.wait("un réglage du son a changé") and b.eq["geq_3"] == 5.0 and len(b.posts) == n, r.status())
        for k, v, back, what in (("flt_bypass", 0, 1, "filtre résonant"), ("fx_bypass", 0, 1, "écho"), ("dly_bypass", 0, 1, "délai"),
                                 ("sir_act", 1, 0, "sirène")):
            b.set(**{k: v})
            time.sleep(0.2)
            r.act("run")
            check(f"mesure refusée : {what}", r.wait(what) and len(b.posts) == n, r.status())
            b.set(**{k: back})

        # Disque de référence : mémorisé avec un autre égaliseur en service, puis visé
        ref.act("run")
        check("référence absente : dit", ref.wait("Aucune référence"), ref.status())
        src, b.x = b.x, noise(rate, neutral + [2, 2, 0, 1, 0, 1, 1, 0, 2, 0], frames=LOOP, seed=8)
        want = shape(b.x, rate)
        b.set(geq_2=-6.0, geq_8=4.0)
        ref.act("learn")
        check("référence mémorisée", ref.wait("Référence mémorisée"), ref.status())
        b.x = src
        b.set()
        ref.act("run")
        ok = ref.wait("Réglé")
        err = shape(equalize(b.x, b.eq, rate), rate) - want
        err -= err.mean()
        check("la source prend l'équilibre du disque de référence", ok and abs(err).max() < 0.6, f"{np.round(err, 2)} {ref.status()}")
    finally:
        for p in (r, ref):
            log = p.end()
            check("journal sans erreur Python", "Traceback" not in log, log)

    b.close()


def silence_tests():
    """Son sous le seuil, et fichier enregistré abîmé."""
    b, runs = Bench(noise(48000, A.TARGETS["neutral"][1], -100), 48000), []
    for i, junk in enumerate((bytes(range(256)), b'{"before": 5, "reference": ["x"]}', b"[]")):
        d = os.path.join(TMP.name, f"j{i}", "state")
        os.makedirs(d)
        with open(os.path.join(d, "autoeq.json"), "wb") as f:
            f.write(junk)
        runs.append(Run(b, f"j{i}", DURATION="1"))
    check("fichier enregistré abîmé : démarre quand même", all(x.wait("Prêt") for x in runs), str([x.status() for x in runs]))
    runs[0].act("run")
    check("silence : attend, puis renonce sans rien changer", runs[0].wait("En attente du son") and runs[0].wait("Pas assez de son", 25)
          and not b.posts, runs[0].status())
    for x in runs:
        log = x.end()
        check("journal sans erreur Python", "Traceback" not in log, log)
    b.close()


blocker_tests()
compute_tests()
waiting = threading.Thread(target=silence_tests)            # 18 s d'attente : pendant les autres
waiting.start()
loop_tests()
waiting.join()
print("Égaliseur automatique : " + (f"{FAILS} ÉCHEC(S)" if FAILS else "tout est bon"))
sys.exit(FAILS > 0)
