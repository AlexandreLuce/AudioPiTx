#!/usr/bin/env python3
"""Pages propres des plugins (Surface MIDI, Télécommande, Analyse audio, Enregistreur, Synthé, Basse acid) dans un navigateur sans écran.

Chaque plugin est chargé pour de vrai, dans un programme à part, avec sa vraie page et ses vraies réponses ; seul le
matériel manque : son état est rempli à la main, dans plusieurs situations (contrôleur branché ou non, chaque profil,
apprentissage, clé USB éjectée, son sur une seule voie, sinus de test…). Le navigateur ouvre chaque situation :
- en français sur un écran d'ordinateur, en anglais sur un écran d'ordinateur, en allemand sur un téléphone ;
- aucune erreur JavaScript, ni « undefined » ni « NaN », rien qui déborde en largeur ;
- en anglais et en allemand, plus aucun texte français, y compris dans les listes, les bulles d'aide et les graphiques.
Le protocole DevTools vient de tools/test_page.py. Fonctionne aussi sous Windows.

Usage : python3 tools/test_pages_plugins.py [-v] [--captures DOSSIER] [--navigateur CHEMIN] [plugin…]"""
import base64, json, os, re, shutil, socket, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


# ---------------------------------------------------------------- dans le programme à part : un plugin et ses situations

def scenes_midi(m):
    """Contrôleur reconnu, puis absent, puis chaque profil avec des commandes inconnues et un apprentissage."""
    now, prog = time.time(), m.mpk_preset([1] * m.MPK_LEN)
    m.rec_refresh = lambda *a, **k: None
    m.read_backup = lambda: {"1": []}
    m.EQC.update(eq={"bypass": 0, "gain": 0, "in_gain": -1.5, "flt_type": 1, "flt_freq": 1500, "geq_1": 3, "b1_gain": 2}, t=1e18)
    m.eq_now = lambda: dict(m.EQC["eq"])

    def full():
        m.S.update(device="MPK mini 2", devices=["MPK mini 2"], model="Akai MPK mini mk2", detected="mpk2", active="mpk2", error="",
                   learn="in_gain", last=(now - 3, "canal 1 · CC 70 = 64"), prog=1, slots={"synth": 2, "siren": 3},
                   programs={1: m.mpk_decode(prog), 2: m.mpk_decode(m.mpk_program("synth", prog)), 3: m.mpk_decode(m.mpk_program("siren", prog))})
        m.S["monitor"].extendleft([(now, "canal 1 · CC 70 = 64", "associé : Gain d'entrée"), (now, "canal 10 · note 36 appuyée (vélocité 90)", ""),
                                   (now, "canal 10 · note 36 relâchée", ""), (now, "canal 2 · changement de programme 3", "ignoré : un pad ou un bouton est attendu"),
                                   (now, "canal 1 · pitch bend = 8192", "Écho : temps : tourner jusqu'à la valeur actuelle")])
        m.REC.update(installed=True, active=True, data={"recording": True, "auto": True})
        m.rebuild()

    def dedicated(p):
        def go():
            m.S.update(prog=p, learn=None, last=(now, f"MPK mini : programme {p} ({'Synthé' if p == 2 else 'Sirène'})"))
            m.S["monitor"].appendleft((now, "canal 15 · note 60 appuyée (vélocité 90)", "joué par la sirène"))
            m.rebuild()
        return go

    def none():
        m.S.update(device=None, prog=0, slots={}, devices=["Launchkey Mini MK3 MIDI"], model="", detected=None, learn=None, last=None, programs={},
                   error="programme 2 : pas de réponse du MPK mini")
        m.S["monitor"].clear()
        m.REC.update(installed=True, active=False, data={})

    def profile(pid):
        def go():
            m.S.update(device="Launchkey", devices=["Launchkey"], model="", active=pid, detected=pid, error="", learn=None)
            m.S["monitor"].clear()
            m.S["monitor"].extendleft([(time.time(), f"canal {c} · CC {c} = 5", "") for c in (3, 4, 5)])
            m.SEEN.update({("cc", 2, 9): {"mid": True}, ("note", 2, 9): {"mid": False}, ("pb", 3, 0): {"mid": True}, ("pc", 3, 4): {"mid": False}})
            m.REC.update(installed=False)
            m.rebuild()
        return go
    return [full, dedicated(2), dedicated(3), none, *(profile(p) for p in m.PR.PROFILES if p != "mpk2")]


def scenes_ir(m):
    """Deux appareils de la bibliothèque et un appris ; apprentissage en cours, touche reçue ; puis rien de branché."""
    m.load_library()
    m.save_conf = m.HA.publish_discovery = m.HA.publish_states = lambda *a, **k: None
    now = time.time()

    def full():
        m.do_config({"action": "add_device", "lib": "denon-amp", "name": "Rack"})
        m.do_config({"action": "add_device", "lib": "marantz-cd", "name": "CD"})
        m.do_config({"action": "add_device", "name": "Box"})
        steps = [{"device": "rack", "key": "power"}, {"wait": 3}, {"device": "rack", "key": "in_cd", "repeat": 2}]
        m.do_config({"action": "set_auto", "on": steps, "off": [{"device": "box", "key": "zz"}]})
        m.TX.fd, m.TX.path, m.TX.driver = 99, "/dev/lirc0", "pwm-ir-tx"
        m.RX.update(path="/dev/lirc1", driver="gpio_ir_recv", pin=17, last={"t": now, "code": {"p": "nec1", "d": 1, "s": -1, "f": 2}, "match": [{"name": "Denon · ampli", "label": "Marche / veille"}]})
        m.AUTO.update(present=True, lv=True, db=-62.0, last="automatique : son présent")
        m.SEND.update(count=12, errors=1)
        m.HISTORY[:] = [{"t": now, "text": "Rack : Marche / veille", "origin": o, "ok": o != "API", "err": "" if o != "API" else "touche inconnue"}
                        for o in ("page", "API", "automatique : son présent", "page : séquence « silence »")]

    def learn():
        m.LEARN.update(active=True, until=time.monotonic() + 20, result=None)
        m.CONF["auto"]["active"] = False
        m.AUTO.update(present=False, db=-120.0)

    def nothing():
        m.LEARN.update(active=False)
        m.CONF.update(devices=[], auto={"active": True, "on": [], "off": []})
        m.TX.fd, m.TX.err = None, "aucun émetteur infrarouge : plugin activé depuis la page web ? sinon redémarrer le Pi"
        m.RX.update(path="", err="récepteur introuvable : redémarrer le Pi ?", last=None)
        m.AUTO.update(present=None, lv=False, last="")
        m.HISTORY.clear()
    return [full, learn, nothing]


def scenes_analyzer(m):
    """Rien encore ; un son ordinaire avec ronflement ; une seule voie ; un sinus ; saturation et opposition de phase."""
    np, rate = m.np, 48000
    m.EMIT["lv"] = {"in": [[-3, -9, 0], [-3, -9, 0]], "eq": {"in_gain": 2.0, "bypass": 0}, "lr_fix": 1}
    rnd = np.random.default_rng(1)
    t = np.arange(rate * 13) / rate

    def sound(left, right):
        def go():
            an = m.Analyzer(rate, 24, 2)
            a = np.stack([np.broadcast_to(x, t.shape) for x in (left(), right())], 1)
            a = (np.clip(a, -1, 1 - 2 ** -23) * 2 ** 31).astype("<i4")
            raw = a.view(np.uint8).reshape(-1, 4)[:, 1:].tobytes()
            for i in range(0, len(raw), 4800 * 6):
                an.feed(raw[i:i + 4800 * 6])
                if i == 4800 * 6 * 20:
                    an.noise_meas = {"sum": np.zeros(2), "n": 0, "psd": 0.0, "k": 0}
                if i % (4800 * 60) == 0:
                    an.summary(False)
            m.STATE["snap"] = m.to_json(m.snapshot(an))
        return go
    sine, noise = lambda g=0.3, f=1000: (lambda: g * np.sin(2 * np.pi * f * t)), lambda g: (lambda: g * rnd.standard_normal(t.size))
    hum = lambda: 0.001 * np.sin(2 * np.pi * 50 * t) + 0.0005 * np.sin(2 * np.pi * 100 * t) + 1e-5 * rnd.standard_normal(t.size)
    pulse = noise(0.1)() * (t % 3 < 1.5) + 0.01
    return [lambda: m.STATE.update(snap=m.to_json(m.snapshot(None))), sound(hum, hum), sound(sine(), noise(1e-5)), sound(sine(), sine()),
            sound(sine(1.5), lambda: -sine(1.5)()), sound(lambda: pulse, lambda: 0.6 * np.roll(pulse, 3))]


def scenes_recorder(m):
    """Automatique, puis arrêté, clé USB sous toutes ses formes."""
    os.makedirs(m.SD_DIR, exist_ok=True)
    for n in ("rec-20261228-101500.flac", "rec-20261228-111500.wav"):
        with open(os.path.join(m.SD_DIR, n), "wb") as f:
            f.write(b"\0" * 1500000)

    def usb(state, auto, info, **more):
        def go():
            m.USB["info"] = {"state": state, "label": "CLE", "fs_name": "FAT32", **more}
            m.STATE.update(auto=auto, msg=info, state=m_states[state])
        return go
    m_states = {"none": "En attente du son (seuil -50 dBFS)", "ejected": "Arrêté (bouton « Démarrer », ou reprendre l'automatique)",
                "removed": "Clé USB absente ou inutilisable : rien n'est enregistré", "error": "Émetteur arrêté",
                "mounted": "Enregistrement (demandé) : rec-20261228-111500.wav · 3,2 min · 55 Mo"}
    return [usb("none", True, ""), usb("ejected", False, "clé USB éjectée : elle peut être retirée"), usb("removed", True, "clé USB retirée sans être éjectée"),
            usb("error", True, "écriture impossible sur la carte SD (No space left on device) : enregistrement arrêté", msg="montage impossible : target is busy"),
            usb("mounted", True, "clé USB montée", dir=m.ap.STATE_DIR, free=3.2e9, total=29.1e9)]


def scenes_synth(m):
    """Une note jouée au clavier ; apprentissage d'un bouton, sans clavier ni moteur ; préréglage modifié."""
    m.load()
    m.save = lambda *a, **k: None

    def play():
        m.S.update(device="MPK mini 2", engine="ok", hint="", last="")
        m.midi((0x90, 0, 60, 100))

    def learn():
        m.release()
        m.S.update(device=None, learn="res", engine="off", hint="Moteur audio arrêté", last="")

    def changed():
        m.S.update(learn=None, fwd={"synth": True, "connected": True}, engine="ok", hint="")
        m.command({"set": {"cut": 5000, "res": 80}})
    return [play, learn, changed]


def scenes_bass33(m):
    """Motif en marche, un autre choisi ; apprentissage d'un bouton, moteur arrêté ; motif retouché, réglage modifié."""
    m.load()
    m.save = lambda *a, **k: None

    def play():
        m.S.update(device="MPK mini 2", engine="ok", hint="", last="")
        m.command({"run": 1})
        m.command({"pattern": 4})

    def learn():
        m.stop()
        m.S.update(device=None, learn="res", engine="off", hint="Moteur audio arrêté", last="")

    def changed():
        m.S.update(learn=None, fwd={"bass33": True, "connected": True}, engine="ok", hint="")
        m.command({"set": {"cut": 5000, "res": 80, "wave": 1}})
        m.command({"edit": {"n": 4, "len": 12, "steps": [36 | 256 | 1024, 48 | 256 | 2048, 36, 36 | 512] * 4}})
    return [play, learn, changed]


def scenes_beat88(m):
    """Programme en marche, un autre choisi ; apprentissage d'un bouton, moteur arrêté ; programme retouché, réglages modifiés."""
    m.load()
    m.save = lambda *a, **k: None

    def play():
        m.S.update(device="MPK mini 2", engine="ok", hint="", last="")
        m.command({"run": 1})
        m.command({"prog": 4})

    def learn():
        m.command({"run": 0})
        m.S.update(device=None, learn="bdd", engine="off", hint="Moteur audio arrêté", last="")

    def changed():
        m.S.update(learn=None, fwd={"beat88": True, "connected": True}, engine="ok", hint="")
        m.command({"set": {"bdd": 90, "swing": 60, "ltc": 1}})
        m.command({"row": [0, "bd", 0x1115]})
    return [play, learn, changed]


SCENES = {"midi": scenes_midi, "ir": scenes_ir, "analyzer": scenes_analyzer, "recorder": scenes_recorder, "synth": scenes_synth, "bass33": scenes_bass33,
          "beat88": scenes_beat88}


def child(pid):
    """Sert la page du plugin ; chaque ligne lue sur l'entrée passe à la situation de ce numéro."""
    d = os.path.join(ROOT, "plugins", pid)
    sys.path[:0] = [d, os.path.join(ROOT, "plugins", "sdk"), os.path.join(ROOT, "engine")]
    if os.name == "nt":                                     # relevés de matériel absents de Windows, inutiles ici
        import types
        sys.modules["fcntl"] = types.ModuleType("fcntl")
    import main as plugin
    plugin.ap.web_guard = lambda h: True                    # pas de page web d'AudioPiTx à interroger
    scenes = SCENES[pid](plugin)
    scenes[0]()
    srv = plugin.ap.web_server(0, plugin.Page)
    shown = srv.handle_error

    def handle_error(request, client):                      # page fermée pendant une réponse : normal ici
        if not isinstance(sys.exc_info()[1], ConnectionError):
            shown(request, client)
    srv.handle_error = handle_error
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(json.dumps({"port": srv.server_address[1], "scenes": len(scenes)}), flush=True)
    for line in sys.stdin:
        scenes[int(line)]()
        print("ok", flush=True)


# ---------------------------------------------------------------- navigateur

if "--plugin" in sys.argv:
    child(sys.argv[sys.argv.index("--plugin") + 1])
    os._exit(0)

sys.path.insert(0, HERE)
import test_page as tp  # noqa: E402
check, arg = tp.check, tp.arg
RUNS = [("fr", tp.SCREENS[0]), ("en", tp.SCREENS[0]), ("de", tp.SCREENS[1])]
# Textes dessinés dans un graphique : notés au passage (le navigateur ne sait pas les relire)
CANVAS_JS = """(() => { const p = CanvasRenderingContext2D.prototype, f = p.fillText; window.DRAWN = new Set();
  p.fillText = function (s, ...a) { window.DRAWN.add(String(s)); return f.call(this, s, ...a); }; })()"""
# Fenêtres et listes qu'un geste ouvre : (plugin, situation) -> gestes, faits l'un après l'autre
GESTURES = {("midi", 0): ["document.querySelector('#surface [data-key]').click()"],
            ("ir", 0): ["document.querySelectorAll('[data-a=edit]').forEach(b => b.click())",
                        "document.querySelector('.addcard').click()", "document.getElementById('dAdd').close(); document.querySelector('[data-a=addkey]').click()",
                        *(f"document.querySelectorAll('dialog[open] [data-tab], dialog[open] .seg button')[{i}]?.click()" for i in range(4))]}


# Tous les textes de la page ; les mêmes en français et dans une autre langue : mots oubliés, sauf ceux de SAME
ALL_JS = """(() => { const out = new Set(), skip = "script,style,textarea,pre,[translate=no]", w = document.createTreeWalker(document.body, 5);
  for (let n = w.currentNode; n; n = w.nextNode()) {
    if ((n.nodeType === 1 ? n : n.parentElement).closest(skip)) continue;
    for (const t of n.nodeType === 3 ? [n.data] : ["title", "aria-label", "placeholder", "aria-valuetext", "label"].map(a => n.getAttribute(a) || ""))
      if (/\\p{L}{3}/u.test(t)) out.add(t.replace(/\\s+/g, " ").trim());
  } return [...out, ...(window.DRAWN || [])]; })()"""
WORDS = """bass beat AudioPiTx Akai APC mini MPK Arturia MiniLab Behringer Touch Korg nanoKONTROL Novation Launch Launchkey XL Mackie MCU Pots rotation
  bank channel cycle control device focus gain marker MIDI mute master mode note pad pads ping pong pitch bend pot prog rec record arm select set
  shift solo tap tempo track transport rel auto audio max EBU ITU LUFS dBFS dBTP maxima RMS THD normal signal sinus FLAC WAV format kHz
  configuration yaml Home Assistant rest command ampli marche url http api send method POST headers rack power Arcam Aux Video Box Pause Stop
  Cambridge Code Denon Kaseikyo Sharp Harman Kardon JVC Kenwood Marantz NAD NEC NECx Samsung Onkyo Panasonic Technics Philips Phono Pioneer Pronto
  content type application json payload true title name yaml Rotel Silence Sony bits TEAC Topics Tuner Volume Yamaha audiopitx received gpio recv page plugin
  Lead Mod Octave Triangle oct Accent Shuffle Transpose clap maracas house rimshot claves start stop variation Sampler"""
SAME = {w.lower() for w in WORDS.split()}
SAID = re.compile(r"(?<![\w-])(Graves|Aigus|Bas-médium|Haut-médium|passe-(haut|bas|bande)|Diaphonie|Molette|Curseurs?|Niveaux|fois|actif|oui)(?![\w-])")
FRENCH = {}                             # (plugin, situation) -> textes de la page française


def run_plugin(dt, pid, shots):
    env = {**os.environ, "AUDIOPITX_PLUGIN_ID": pid, "AUDIOPITX_PLUGIN_DIR": os.path.join(ROOT, "plugins", pid), "PYTHONUTF8": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": os.environ.get("PYTHONPATH", "")}
    d = tempfile.mkdtemp(prefix="audiopitx-page-")
    env.update(STATE_DIRECTORY=os.path.join(d, "state"), RUNTIME_DIRECTORY=os.path.join(d, "run"), MQTT_HOST="192.0.2.1" if pid == "ir" else "")
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--plugin", pid], env=env, cwd=d, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         text=True, encoding="utf-8")
    try:
        info = {}
        while "port" not in info:                           # avant : messages du plugin
            line = p.stdout.readline()
            if not line:
                check(f"{pid} : plugin chargé", False, "arrêté au démarrage")
                return
            info = json.loads(line) if line.startswith('{"port"') else {}
        url = f"http://127.0.0.1:{info['port']}/"
        for n in range(info["scenes"]):
            if n:
                p.stdin.write(f"{n}\n")
                p.stdin.flush()
                while (line := p.stdout.readline().strip()) != "ok":
                    if not line and p.poll() is not None:
                        check(f"{pid} : situation {n}", False, "plugin arrêté")
                        return
            for code, screen in RUNS:
                run_scene(dt, pid, n, url, code, screen, shots)
        if pid == "midi":                                   # page en allemand (dernière affichée) : plugin arrêté, puis revenu
            text = "document.getElementById('banners').innerText"
            dt.js("window.net = window.fetch; window.fetch = async () => { throw new TypeError('réseau'); }; 0")
            dt.pump(2)
            check("midi : plugin injoignable signalé", "Plugin nicht erreichbar" in dt.js(text), dt.js(text))
            dt.js("window.fetch = window.net; 0")
            dt.pump(1)
            check("midi : plugin revenu : message retiré", "Plugin nicht erreichbar" not in dt.js(text), dt.js(text))
        tp.check_blocked(dt, url, pid)
    finally:
        p.kill()
        p.wait()
        shutil.rmtree(d, ignore_errors=True)


def run_scene(dt, pid, n, url, code, screen, shots):
    label, w, h, mobile = f"{pid}, situation {n}, {code}", *screen[1:]
    dt.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)
    dt.call("Network.setCookie", name="apx_lang", value=code, url=url)
    dt.call("Page.navigate", url="about:blank")
    dt.errors()
    dt.call("Page.navigate", url=url)
    dt.pump(1.3)
    left, seen, words = set(), "", set()
    for g in [None, *GESTURES.get((pid, n), [])]:
        if g:
            dt.js(g + "; 0")
            dt.pump(0.6)
        dt.js("document.querySelectorAll('details').forEach(d => d.open = true)")
        left |= set(dt.js(tp.LEFT_JS)) | {s for s in dt.js("[...(window.DRAWN || [])]") if dt.js(f"({tp.FRENCH_JS})({json.dumps(s)})")}
        seen += dt.js("document.body.innerText")
        words |= {s for s in dt.js(ALL_JS) if re.search(r"[^\W\d_]{3}", s)}
    check(f"{label} : langue de la page", dt.js("document.documentElement.lang") == code, dt.js("document.documentElement.lang"))
    check(f"{label} : page remplie et visible", len(seen) > 200 and dt.js("getComputedStyle(document.documentElement).visibility") == "visible", seen[:200])
    bad = [x for x in seen.split("\n") if tp.BAD_TEXT.search(x) or tp.MOJIBAKE.search(x)]
    check(f"{label} : ni undefined, ni NaN", not bad, " | ".join(bad[:5]))
    wide = dt.js("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    out = dt.js("""[...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > document.documentElement.clientWidth + 0.5
      && !e.closest('.wrap')).slice(0, 4).map(e => (e.id || e.className || e.localName) + ' ' + e.textContent.trim().slice(0, 40)).join(' | ')""") if wide > 0 else ""
    check(f"{label} : la page ne déborde pas en largeur", wide <= 0, f"{wide} px : {out}")
    err = dt.errors()
    check(f"{label} : aucune erreur JavaScript", not err, "; ".join(err)[:600])
    if code == "fr" or (pid, n) not in FRENCH:
        FRENCH[pid, n] = words
    else:
        same = sorted(s for s in words & FRENCH[pid, n] if {w.lower() for w in re.findall(r"[^\W\d_]{3,}", re.sub(r"audiopitx/\w+/", "", s))} - SAME)
        same += sorted(s for s in words if SAID.search(s))
        check(f"{label} : aucun mot oublié (identique en français)", not same, "\n    = " + "\n    = ".join(same))
        check(f"{label} : plus de texte français", not left, "\n    " + "\n    ".join(sorted(left)))
    if shots:
        dt.call("Emulation.setDeviceMetricsOverride", width=w, deviceScaleFactor=1, mobile=mobile,
                height=max(h, min(int(dt.js("document.documentElement.scrollHeight")), 6000)))
        with open(os.path.join(shots, f"plugin-{pid}-{n}-{code}.png"), "wb") as f:
            f.write(base64.b64decode(dt.call("Page.captureScreenshot", format="png")["data"]))


def main():
    socket.setdefaulttimeout(60)
    shots = arg("--captures")
    if shots:
        os.makedirs(shots, exist_ok=True)
    todo = [p for p in SCENES if p in sys.argv[1:]] or list(SCENES)
    if "analyzer" in todo and subprocess.run([sys.executable, "-c", "import numpy"], capture_output=True).returncode:
        todo.remove("analyzer")
        print("Analyse audio : sautée (module numpy absent)")
    profile = tempfile.mkdtemp(prefix="audiopitx-navigateur-")
    proc, ws = tp.launch_browser(profile)
    try:
        dt = tp.DevTools(ws)
        for dom in ("Runtime", "Log", "Page"):
            dt.call(dom + ".enable")
        dt.call("Page.addScriptToEvaluateOnNewDocument", source=CANVAS_JS)
        for pid in todo:
            run_plugin(dt, pid, shots)
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)
    print("Pages des plugins : " + (f"{tp.FAILS} défaut(s)" if tp.FAILS else f"{', '.join(todo)}, en français, anglais et allemand : tout est bon"))
    sys.exit(bool(tp.FAILS))


if __name__ == "__main__":
    main()
