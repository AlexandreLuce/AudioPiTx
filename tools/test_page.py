#!/usr/bin/env python3
"""Essai de la page web (web/page) dans un navigateur sans écran : Chromium, Chrome ou Edge.

La page tourne sur la fausse arborescence de tools/test_api.py, avec tous les plugins fournis installés et en
marche (états de tools/page/statuts.json, relevés sur un Pi), ainsi que le moteur audio et les quatre flux, avec un
lecteur connecté (tools/page/services.json). Le navigateur ouvre chaque onglet, déplie chaque
carte, puis le test vérifie :
- aucune erreur JavaScript, aucune erreur dans la console du navigateur (fichier introuvable compris) ;
- chaque onglet affiché et rempli, sans « undefined », « NaN » ni « [object Object] » dans le texte ;
- dans la console, chaque carte de traitement affichée, repliable et dépliable ;
- dans l'onglet Plugins, une carte par plugin installé, et le catalogue des plugins fournis, rangés par catégorie ;
- les pannes et les changements faits depuis un autre appareil (connexion muette, mot de passe posé, page mise à jour,
  stockage du navigateur bloqué…) : la page se remet seule ou dit quoi faire ;
- la même chose sur un écran de téléphone (390 × 844) ;
- la page en anglais (ordinateur) puis en allemand (téléphone) : plus aucun texte français à l'écran, rien qui déborde.
Le navigateur est piloté par le protocole DevTools (WebSocket, sans module à installer).

Usage : python3 tools/test_page.py [-v] [--captures DOSSIER] [--navigateur CHEMIN]
        python3 tools/test_page.py --url http://127.0.0.1:8799/ [--etats DOSSIER] [--eq FICHIER]   (page déjà
        lancée ailleurs, sur une fausse arborescence ; --etats : dossier où publier les états, la page ayant reçu les
        chemins de fixture_env(DOSSIER) ; --eq : son AUDIOPITX_EQ_SAVED, où mettre les traitements en service)
Sans --url : Linux, sans droits root (comme tools/test_api.py)."""
import base64, json, os, re, select, shutil, socket, struct, subprocess, sys, tempfile, threading, time
import urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATUTS = os.path.join(HERE, "page", "statuts.json")
SERVICES = os.path.join(HERE, "page", "services.json")
ARGS = sys.argv[1:]
VERBOSE = "-v" in ARGS
FAILS = 0
SCREENS = [("ordinateur", 1280, 900, False), ("téléphone", 390, 844, True)]
LANG_RUNS = [("en", SCREENS[0]), ("de", SCREENS[1])]
BAD_TEXT = re.compile(r"\bundefined\b|\bNaN\b|\[object Object\]")
MOJIBAKE = re.compile("Ã[\x80-\xbf]|Â[\x80-\xbf]|â€")      # UTF-8 lu comme du Latin-1 : « ProtÃ©ger »


def arg(name):
    return ARGS[ARGS.index(name) + 1] if name in ARGS and ARGS.index(name) + 1 < len(ARGS) else None


def check(name, ok, detail=""):
    global FAILS
    if VERBOSE or not ok:
        print(f"{name:<78} {'OK' if ok else 'ÉCHEC'}{'  ' + detail if detail and not ok else ''}")
    FAILS += not ok


# ---------------------------------------------------------------- WebSocket (RFC 6455, côté client) et DevTools

class WebSocket:
    def __init__(self, url):
        u = urllib.parse.urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout=60)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        self.buf = bytearray()
        while b"\r\n\r\n" not in self.buf:
            got = self.sock.recv(4096)
            if not got:
                raise ConnectionError("WebSocket refusé")
            self.buf += got
        head, _, rest = bytes(self.buf).partition(b"\r\n\r\n")
        if b" 101 " not in head.split(b"\r\n", 1)[0] + b" ":
            raise ConnectionError("WebSocket refusé : " + head.split(b"\r\n", 1)[0].decode(errors="replace"))
        self.buf = bytearray(rest)

    def _frame(self, op, data):
        mask = os.urandom(4)
        n = len(data)
        head = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else
                                     bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536 else
                                     bytes([0x80 | 127]) + struct.pack(">Q", n))
        body = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
        self.sock.sendall(head + mask + body)

    def send(self, text):
        self._frame(1, text.encode())

    def _read(self, n):
        while len(self.buf) < n:
            got = self.sock.recv(1 << 20)
            if not got:
                raise ConnectionError("WebSocket fermé")
            self.buf += got
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def pending(self, timeout):
        return bool(self.buf) or bool(select.select([self.sock], [], [], timeout)[0])

    def recv(self):
        msg = b""
        while True:
            b0, b1 = self._read(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if b1 & 0x80 else None
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            op = b0 & 0x0F
            if op == 8:
                raise ConnectionError("WebSocket fermé par le navigateur")
            if op == 9:
                self._frame(10, data)
                continue
            if op == 10:
                continue
            msg += data
            if b0 & 0x80:
                return msg.decode("utf-8")


class DevTools:
    def __init__(self, url):
        self.ws, self.n, self.events = WebSocket(url), 0, []

    def call(self, method, **params):
        self.n += 1
        my = self.n
        self.ws.send(json.dumps({"id": my, "method": method, "params": params}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("id") == my:
                if "error" in m:
                    raise RuntimeError(f"{method} : {m['error'].get('message')}")
                return m.get("result", {})
            if "method" in m:
                self.events.append(m)

    def pump(self, seconds):
        """Laisse tourner la page (requêtes, minuteries) en recueillant les événements."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            if self.ws.pending(min(left, 0.2)):
                m = json.loads(self.ws.recv())
                if "method" in m:
                    self.events.append(m)

    def js(self, expr):
        r = self.call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            d = r["exceptionDetails"]
            raise RuntimeError("JavaScript : " + ((d.get("exception") or {}).get("description") or d.get("text", "")))
        return r["result"].get("value")

    def errors(self):
        """Erreurs vues depuis le dernier appel : exceptions, console.error, journal du navigateur."""
        out = []
        for e in self.events:
            p = e.get("params", {})
            if e["method"] == "Runtime.exceptionThrown":
                d = p.get("exceptionDetails", {})
                out.append("exception : " + ((d.get("exception") or {}).get("description") or d.get("text", ""))
                           .split("\n")[0] + f" (ligne {d.get('lineNumber', 0) + 1})")
            elif e["method"] == "Runtime.consoleAPICalled" and p.get("type") in ("error", "assert"):
                out.append("console." + p["type"] + " : " + " ".join(str(a.get("value", a.get("description", "")))
                                                                      for a in p.get("args", [])))
            elif e["method"] == "Log.entryAdded" and p.get("entry", {}).get("level") == "error":
                en = p["entry"]
                out.append(f"navigateur : {en.get('text', '')} {en.get('url', '')}".strip())
        self.events = []
        return out


def find_browser():
    names = [arg("--navigateur")] if arg("--navigateur") else [
        "chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome", "msedge",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe"]
    for n in names:
        p = shutil.which(n) or (n if os.path.isfile(n) else None)
        if p:
            return p
    sys.exit("Aucun navigateur trouvé (chromium, chrome ou edge) : sudo apt install chromium, ou --navigateur CHEMIN")


def launch_browser(profile):
    cmd = [find_browser(), "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={profile}",
           "--no-first-run", "--no-default-browser-check", "--disable-gpu", "--disable-extensions", "--mute-audio",
           "--disable-background-networking", "--disable-sync", "--disable-dev-shm-usage", "--window-size=1280,900",
           "about:blank"]
    if sys.platform.startswith("linux"):
        cmd.insert(1, "--no-sandbox")       # conteneur de GitHub Actions : pas d'espace de noms pour le bac à sable
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    port_file = os.path.join(profile, "DevToolsActivePort")
    for _ in range(300):
        if os.path.exists(port_file):
            with open(port_file) as f:
                first = f.readline().strip()
            if first.isdigit():
                port = int(first)
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as r:
                        pages = [t for t in json.load(r) if t.get("type") == "page"]
                    if pages:
                        return proc, pages[0]["webSocketDebuggerUrl"]
                except OSError:
                    pass
        if proc.poll() is not None:
            sys.exit("Le navigateur s'est arrêté au démarrage")
        time.sleep(0.1)
    proc.kill()
    sys.exit("Le navigateur ne répond pas (DevTools)")


# ---------------------------------------------------------------- plugins en marche dans la fausse arborescence

def catalog_ids():
    d = os.path.join(ROOT, "plugins")
    return sorted(n for n in os.listdir(d) if os.path.isfile(os.path.join(d, n, "plugin.json")))


DSP_KEYS = ("EQ_ON", "GEQ_ON", "FLT_ON", "FX_ON", "DLY_ON", "SIR_ON", "MIX_ON")   # traitements des plugins activés


def install_plugins(T):
    """Tous les plugins fournis, installés comme par la page (dossier recopié), et leurs traitements en service dans
    le réglage de l'égaliseur, comme la page l'écrit quand on les active."""
    for pid in catalog_ids():
        shutil.copytree(os.path.join(ROOT, "plugins", pid), os.path.join(T, "opt/audiopitx-plugins", pid),
                        ignore=shutil.ignore_patterns("__pycache__"))
    enable_dsp(os.path.join(T, "etc/default/audiopitx-eq"))


def enable_dsp(path):
    with open(path, encoding="utf-8") as f:
        lines = [l for l in f.read().splitlines() if l.split("=", 1)[0] not in DSP_KEYS]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines + [f"{k}=1" for k in DSP_KEYS]) + "\n")


def systemctl_stub(T):
    """systemctl show : tous les services en marche (cartes des plugins « en marche ») ; le reste noté seulement."""
    p = os.path.join(T, "bin", "systemctl")
    os.unlink(p)
    with open(p, "w") as f:
        f.write('#!/bin/sh\nprintf \'%s\\n\' "systemctl $*" >> "$(dirname "$0")/../calls.log"\n'
                '[ "$1" = show ] || exit 0\nshift\nfirst=1\nfor u in "$@"; do\n  case $u in -*) continue ;; esac\n'
                '  [ $first = 1 ] || echo\n  first=0\n'
                '  printf \'Id=%s\\nLoadState=loaded\\nActiveState=active\\nSubState=running\\nUnitFileState=enabled\\n'
                'NRestarts=0\\nMainPID=4242\\nResult=success\\n\' "$u"\ndone\n')
    os.chmod(p, 0o755)


def fixture_env(fix):
    """Chemins des états publiés dans le dossier fix, donnés à la page par l'environnement."""
    return {"AUDIOPITX_PLUGIN_RUN": os.path.join(fix, "plugins"), "AUDIOPITX_LEVEL": os.path.join(fix, "level"),
            "AUDIOPITX_VBAN_STATUS": os.path.join(fix, "vban.json"), "AUDIOPITX_DLNA_STATUS": os.path.join(fix, "dlna.json"),
            "AUDIOPITX_SNAPCAST_STATUS": os.path.join(fix, "snapcast.json"),
            "AUDIOPITX_AIRPLAY_STATUS": os.path.join(fix, "airplay.json"),
            "AUDIOPITX_SENDSPIN_STATUS": os.path.join(fix, "sendspin.json"),
            "AUDIOPITX_UPDATE_LIB": os.path.join(fix, "update"), "AUDIOPITX_UPDATE_JOB": os.path.join(fix, "update-job.json")}


def update_fixture(env):
    """Mise à jour proposée (version suivante : page plus récente, un plugin de plus) et dernière installation
    terminée, comme les écrit web/audiopitx_update.py (update.json, travail en cours)."""
    with open(os.path.join(ROOT, "release.json"), encoding="utf-8") as f:
        loc = json.load(f)
    rem = json.loads(json.dumps(loc))
    major, minor, patch = (rem["release"].split(".") + ["0", "0"])[:3]
    rem["release"] = nxt = f"{major}.{minor}.{int(patch) + 1}"
    p = rem["components"]["page"].split(".")
    rem["components"]["page"] = ".".join(p[:-1] + [str(int(p[-1]) + 1)])
    rem["components"]["plugin:essai"] = "1.0.0"
    rem.setdefault("names", {})["plugin:essai"] = "Plugin d'essai"
    dl = f"https://github.com/AlexandreLuce/AudioPiTx/releases/download/v{nxt}/AudioPiTx-{nxt}.tar.gz"
    state = {"checked": time.time(), "remote": rem,
             "latest": {"tag": f"v{nxt}", "name": f"AudioPiTx {nxt}", "url": "https://github.com/AlexandreLuce/AudioPiTx/releases",
                        "published": "2026-12-24T12:00:00Z", "prerelease": False, "release": nxt,
                        "body": "Notes de version : corrections et un plugin de plus.", "archive": dl, "signature": dl + ".sig"}}
    os.makedirs(env["AUDIOPITX_UPDATE_LIB"], exist_ok=True)
    with open(os.path.join(env["AUDIOPITX_UPDATE_LIB"], "update.json"), "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)
    # boîte noire : un événement de chaque sorte, comme les écrit web/audiopitx_events.py
    t, plugin = time.time(), "audiopitx-plugin-recorder.service"
    whys = ("watchdog", "exit-code", "signal", "core-dump", "oom-kill", "timeout", "start-limit-hit", "")
    ev = [{"kind": "release", "old": "0.9.1", "new": "0.9.2"}, {"kind": "power"}, {"kind": "hot"}] \
        + [{"kind": "service", "unit": "audiopitx-engine", "n": 1, "why": w} for w in whys] \
        + [{"kind": "failed", "unit": plugin, "why": "start-limit-hit"}, {"kind": "boot"}, {"kind": "cut", "last": t - 90000},
           {"kind": "service", "unit": "audiopitx-dlna", "n": 3, "why": "watchdog", "t2": t - 60}]
    with open(os.path.join(env["AUDIOPITX_UPDATE_LIB"], "events.json"), "w", encoding="utf-8") as f:
        json.dump({"boot": "essai", "alive": t, "clean": True, "release": loc["release"],
                   "events": [dict(e, t=round(t - 86400 + 3600 * i)) for i, e in enumerate(ev)]}, f)
    with open(env["AUDIOPITX_UPDATE_JOB"], "w", encoding="utf-8") as f:
        json.dump({"state": "ok", "action": "check", "step": "Vérification faite", "started": time.time() - 3,
                   "finished": time.time(), "error": None, "log": "Vérification de GitHub\nVérification faite\n"}, f)


class Statuses(threading.Thread):
    """Publie chaque seconde, comme les vrais services, les états de tools/page : celui de chaque plugin (status.json
    du SDK, tools/page/statuts.json), le relevé du moteur audio et l'état des flux VBAN, DLNA, Snapcast, Sendspin et AirPlay
    (tools/page/services.json). Jamais périmés (la page les juge morts au bout de 2,5 à 30 s)."""

    def __init__(self, fix):
        super().__init__(daemon=True)
        with open(STATUTS, encoding="utf-8") as f:
            self.st = json.load(f)
        with open(SERVICES, encoding="utf-8") as f:
            self.svc = json.load(f)
        self.env, self.stop = fixture_env(fix), threading.Event()
        os.makedirs(self.env["AUDIOPITX_PLUGIN_RUN"], exist_ok=True)
        update_fixture(self.env)
        self.write()

    @staticmethod
    def put(path, obj):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        try:
            os.replace(tmp, path)
        except PermissionError:                 # Windows : fichier ouvert par la page à cet instant
            pass

    def write(self):
        now = time.time()
        for pid, st in self.st.items():
            d = os.path.join(self.env["AUDIOPITX_PLUGIN_RUN"], f"audiopitx-plugin-{pid}")
            os.makedirs(d, exist_ok=True)
            self.put(os.path.join(d, "status.json"), dict(st, t=now))
        for pid in ("synth", "bass33", "beat88", "sampler"):
            self.put(os.path.join(self.env["AUDIOPITX_PLUGIN_RUN"], f"audiopitx-plugin-{pid}", "state.json"), dict(self.svc[pid], t=now))
        # « t » en tête, comme le moteur : la page lit alors le relevé sans le décoder
        self.put(self.env["AUDIOPITX_LEVEL"], dict({"t": now}, **{k: v for k, v in self.svc["level"].items() if k != "t"}))
        for k in ("vban", "dlna", "snapcast", "sendspin", "airplay"):
            self.put(self.env[f"AUDIOPITX_{k.upper()}_STATUS"], dict(self.svc[k], t=now))

    def run(self):
        while not self.stop.wait(1):
            self.write()


# ---------------------------------------------------------------- essais

CON_CHECK = """(() => {
  const shown = id => { const c = document.getElementById(id); return !!c && c.offsetParent !== null; };
  return { ids: CON_IDS, shown: CON_IDS.filter(shown), fold: CON_IDS.filter(id => shown(id) && CON_FOLD.includes(id)) };
})()"""


def tab_info(dt, t):
    return dt.js(f"""(() => {{
      const s = document.getElementById("t-{t}");
      return {{ shown: !!s && s.offsetParent !== null, text: s ? s.innerText : "",
                folded: s ? s.querySelectorAll(".zone.folded").length : -1 }};
    }})()""")


def bad_words(text):
    out = []
    for line in text.split("\n"):
        if BAD_TEXT.search(line):
            out.append(line.strip()[:100])
    return out


# Textes encore en français, à l'écran ou dans les bulles d'aide, une autre langue choisie : lettres du français seul, ou mots
# courants (absents de l'anglais et de l'allemand). Hors journaux et noms (translate="no").
FRENCH_JS = r"""(s => /[éèêëàâçùûîïôœ«»]|(?:^|[^\p{L}])(?:le|la|les|du|un|une|est|sont|et|ou|sur|dans|avec|sans|pour|par|pas|aucun|aucune|qui|que|ce|cette|au|aux|depuis|arr[êe]ter|flux|lecteurs?|page web|canaux|envoi|son|seuil|voie|trames?|blocs?|niveau|bande|cours|Marche|Lire|libres?|vu|retard|erreur|réglages?|caractères|puis|mais|comme|avant|voir|depuis|capture en|journal ci|absente?|échec|Place|droite|gauche|dernière|suspendu)(?![\p{L}])/u.test(s.replace(/Réunion|Côte d'Ivoire|“Retour d'essai”|„Retour d'essai“|[“„]Son présent[”“]|[“„]Allumage automatique[”“]|Installation et mise à jour|Enceinte du salon|Téléviseur du salon|Lecteur de la cuisine/g, "")))"""
LEFT_JS = r"""(() => {
  const out = new Set(), french = FRENCH, SKIP = "script,style,textarea,[translate=no]";
  const put = s => { if (french(s)) out.add(s.replace(/\s+/g, " ").trim().slice(0, 160)); };
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) if (!w.currentNode.parentElement.closest(SKIP + ",details pre,#log")) put(w.currentNode.data);
  for (const a of ["title", "aria-label", "placeholder"]) for (const e of document.querySelectorAll(`[${a}]`)) if (!e.closest(SKIP)) put(e.getAttribute(a));
  return [...out];
})()""".replace("FRENCH", FRENCH_JS)


# Phrases composées par le serveur ou les plugins, jamais montrées par l'essai : LANG.T doit les traduire en entier
COMPOSED = [
    "BitPerfect éteint : le son est recalculé (puis arrondi à 24 bits). Pour l'allumer : gain d'entrée à 0 dB, égaliseurs, filtre, effets et mixage en bypass, limiteur éteint.",
    "BitPerfect éteint : le son est recalculé (puis arrondi à 24 bits) (transition en cours). Pour l'allumer : gain d'entrée à 0 dB, égaliseurs, filtre, effets et mixage en bypass, limiteur éteint.",
    "téléchargement impossible : <urlopen error [Errno -2] Name or service not known>",
    "Connexion à « Freebox » impossible : mot de passe refusé",
    "Point d'accès de secours : nom du point d'accès : 1 à 32 caractères",
    "la version installée ne marche pas sur ce Pi : le moteur audio ne livre plus de son. Version d'avant remise en place et vérifiée : le Pi marche comme avant. Voir le journal",
    "la version installée ne marche pas sur ce Pi : la page web ne répond pas ; un service redémarre sans cesse. Version d'avant remise en place, mais le Pi ne marche toujours pas comme avant : service audiopitx-vban arrêté",
    "install.sh a échoué (code 1)", "Source audio et flux VBAN : 7 réglage(s) appliqué(s), moteur audio redémarré, flux VBAN en marche",
    "Source audio et flux VBAN : valeurs refusées, ignorées : port", "Plugins : discord, midi en cours de restauration (installation éventuelle depuis le catalogue, réglages, marche / arrêt), voir l'onglet Plugins",
    "Réseau « Freebox » : mot de passe Wi-Fi : 8 à 63 caractères (sans accents)", "débit 12,5 paquets/s au lieu de 401,7",
    "Seuil : entre -90 et 0", "RMS : G −60,2 · D −61,0 dBFS",
    "détecté : G −60,2 · D −61,0 dBFS (50,01 Hz)", "Déséquilibre : voie gauche plus forte de 3,2 dB (+2 alertes)",
    "12 (dernière il y a 5 min)", "enregistre · automatique suspendu", "Akai MPK mini mk2 prêt : apprentissage en cours",
    "« Enceinte » introuvable : appareil allumé, en mode appairage, et à portée ?", "3,2 Go libres sur 29,1 Go · retirée sans être éjectée",
    "Adaptateur éteint : radio Bluetooth bloquée (rfkill) : désactiver puis réactiver le plugin", "Délai bande 350 ms",
    "entrée −3 dB, délai 25 % ; instruments coupés ; retours délai −6,5 dB, écho coupé", "entrée fermée, filtre 40 %, réverb 100 % ; instruments 0 dB",
    "Départs des instruments avant le fader · filtre en série sur l'entrée son · retour du délai dans l'écho",
    "Désinstaller Discord ? Ses réglages et ses données (enregistrements…) seront effacés.",
    "Le Wi-Fi est la seule connexion du Pi : cette page sera injoignable pendant la coupure.\nCouper le Wi-Fi pendant combien de minutes (1 à 60) ? Il revient seul ensuite.",
]


def run_lang(dt, url, code, shots, screen=SCREENS[0]):
    """La page dans une autre langue (cookie apx_lang) : chargée sans erreur, plus aucun texte français dans les onglets."""
    label, w, h, mobile = f"langue {code}, {screen[0]}", *screen[1:]
    dt.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)
    dt.call("Network.setCookie", name="apx_lang", value=code, url=url)
    dt.call("Page.navigate", url="about:blank")
    dt.call("Page.navigate", url=url)
    for _ in range(100):
        dt.pump(0.1)
        if dt.js("document.readyState === 'complete' && typeof showTab === 'function'"):
            break
    dt.pump(2.5)
    check(f"{label} : page dans cette langue", dt.js("[document.documentElement.lang, LANG.lang, document.getElementById('langSel').value].join()")
          == ",".join([code] * 3))
    dt.js("document.getElementById('pwDlg').close()")
    left = set(dt.js(LEFT_JS))
    for t in dt.js("[...document.querySelectorAll('.tabs button')].map(b => b.dataset.t)"):
        dt.js(f"document.querySelector('.tabs button[data-t=\"{t}\"]').click()")
        dt.pump(1.2)
        dt.js(f"document.querySelectorAll('#t-{t} .zone.folded > .zhead').forEach(h => h.click())")
        dt.js("document.getElementById('evMore').click()")      # tous les événements de la boîte noire
        dt.pump(1.5)
        left |= set(dt.js(LEFT_JS))
        wide = dt.js("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check(f"{label} : onglet {t} : la page ne déborde pas en largeur", wide <= 0, f"{wide} px")
        if shots:
            dt.call("Emulation.setDeviceMetricsOverride", width=w, deviceScaleFactor=1, mobile=mobile,
                    height=min(int(dt.js("document.documentElement.scrollHeight")), 12000))
            with open(os.path.join(shots, f"{code}-{screen[0]}-{t}.png"), "wb") as f:
                f.write(base64.b64decode(dt.call("Page.captureScreenshot", format="png")["data"]))
            dt.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)
    got = dt.js(f"{json.dumps(COMPOSED)}.map(s => LANG.T(s))")
    if VERBOSE:
        print("\n".join(got))
    part = [g for g in got if dt.js(f"({FRENCH_JS})({json.dumps(g)})")]
    check(f"{label} : phrases composées traduites en entier", not part, "\n    " + "\n    ".join(part))
    err = dt.errors()
    check(f"{label} : aucune erreur JavaScript", not err, "; ".join(err)[:600])
    check(f"{label} : plus de texte français", not left, "\n    " + "\n    ".join(sorted(left)))


# Écoute dans le navigateur : un son pur en paquets VBAN, décodé et joué par la page (lsAudio, lsPlay) dans une sortie audio
# simulée, à l'horloge fournie. Renvoie la plus forte erreur (aucune dérive), ou le niveau du son et ceux des fréquences « far », dBFS.
LISTEN_JS = """(async (fs, out, f, blocks, jump, far) => {
  const N = fs / 50 * blocks, off = new OfflineAudioContext(2, Math.ceil((blocks / 50 + 0.4) * out), out);
  let now = 0;
  const ctx = {sampleRate: out, get currentTime() { return now; }, createBuffer: (...a) => off.createBuffer(...a),
               createBufferSource: () => off.createBufferSource()};
  const me = {ctx, asked: fs, gain: off.destination, next: 0, slip: 0, rate: 0, ch: 0, bits: 0, n: 0, under: 0, drop: 0, lat: 0.08};
  const x = new Float32Array(N), pkt = new Uint8Array(fs / 100 * 6);
  for (let i = 0; i < N; i++) x[i] = Math.round(0.5 * 8388607 * Math.sin(2 * Math.PI * (f * i / fs % 1))) / 8388608;
  for (let b = 0; b < 2 * blocks; b++) {
    for (let i = 0; i < fs / 100; i++) {
      const v = x[b * fs / 100 + i] * 8388608;
      for (const o of [0, 3]) { pkt[6 * i + o] = v; pkt[6 * i + o + 1] = v >> 8; pkt[6 * i + o + 2] = v >> 16; }
    }
    lsAudio(me, pkt, 0, fs / 100, 2, 3, fs);
    now = (b + 1) / 100 - (b > 20 ? jump : 0);
  }
  const y = (await off.startRendering()).getChannelData(1);
  if (!far) {
    let err = 0;
    const d = Math.round((me.next - blocks / 50) * out);
    for (let i = 0; i < N; i++) err = Math.max(err, Math.abs(y[d + i] - x[i]));
    return [err, me.under, me.drop];
  }
  const a = Math.round(out * 0.3), n = Math.round(out * (blocks / 50 - 0.5));
  const rms = Math.sqrt(y.slice(a, a + n).reduce((s, v) => s + v * v, 0) / n);
  return [20 * Math.log10(rms * Math.SQRT2), ...far.map(g => {
    let re = 0, im = 0, tot = 0;
    for (let i = 0; i < n; i++) {
      const p = 2 * Math.PI * i / n, w = 0.42 - 0.5 * Math.cos(p) + 0.08 * Math.cos(2 * p), q = 2 * Math.PI * (g * i / out % 1);
      re += w * y[a + i] * Math.cos(q); im += w * y[a + i] * Math.sin(q); tot += w;
    }
    return 20 * Math.log10(2 * Math.hypot(re, im) / tot + 1e-9);
  })];
})"""


def check_listen(dt, label):
    for fs in (96000, 44100):
        got = dt.js(f"{LISTEN_JS}({fs}, {fs}, 997, 50, 0, null)")
        check(f"{label} : écoute à {fs} Hz : échantillons joués tels quels, sans coupure", got == [0, 0, 0], str(got))
    lv = dt.js(f"{LISTEN_JS}(96000, 96000, 5000, 100, 0.05, [1700, 7100, 12300, 23000])")
    check(f"{label} : écoute, dérive de l'horloge rattrapée sans clic", abs(lv[0] + 6.02) < 0.02 and max(lv[1:]) < -100,
          ", ".join(f"{v:.1f}" for v in lv) + " dBFS")


def check_pills(dt, label):
    """En-tête : une pastille par flux activé, aucune pour un flux désactivé ; un flux activé en défaut reste affiché."""
    got = dt.js("""(async () => {
      const st = await (await fetch("/api/status?log=0")).json(), bad = [];
      const F = [["pVb", "", "VBAN_ENABLED"], ["pSs", "sendspin", "SENDSPIN_ENABLED"], ["pDl", "dlna", "DLNA_ENABLED"],
                 ["pSc", "snapcast", "SNAPCAST_ENABLED"], ["pAp", "airplay", "AIRPLAY_ENABLED"]];
      for (const on of ["0", "1"]) {
        const s = structuredClone(st);
        for (const [, part, key] of F) (part ? s[part] : s).conf = {...(part ? s[part] : s).conf, [key]: on};
        s.airplay.service = "failed";
        render(s);
        for (const [id] of F) if ((document.getElementById(id).offsetWidth > 0) !== (on === "1")) bad.push(id + " " + on);
        for (const id of ["pHealth", "pNet"]) if (!document.getElementById(id).offsetWidth) bad.push(id + " cachée");
      }
      render(st);
      return bad;
    })()""")
    check(f"{label} : une pastille par flux activé dans l'en-tête", got == [], got)


def check_mix(dt, label):
    """Carte Mixage : chaque geste arrive dans le réglage du Pi (/api/eq), et lui seul."""
    dt.js("""window.MIXT = {
      wait: ms => new Promise(r => setTimeout(r, ms)), at: s => document.querySelector("#mixCard " + s),
      eq: async () => { await MIXT.wait(350); return (await fetch("/api/eq")).json(); },
      set: b => api("/api/eq", b)}""")
    got = dt.js("""(async () => {
      const {at, eq, set} = MIXT, bad = [], f = at('[data-k="mix_in_level"] .fader');
      const key = (el, k) => el.dispatchEvent(new KeyboardEvent("keydown", {key: k, bubbles: true})), want = (what, ok) => ok || bad.push(what);
      await set({mix_in_level: 0, mix_flt_pos: 1, mix_dly_rev: 1, mix_in_dly: 25, mix_bypass: 0, dly_bypass: 1});
      key(f, "Home");
      want("fader fermé au clavier", (await eq()).mix_in_level === -40 && f.getAttribute("aria-valuetext") === "fermé");
      f.dispatchEvent(new MouseEvent("dblclick", {bubbles: true}));
      want("double-clic : 0 dB", (await eq()).mix_in_level === 0);
      const k = at('[data-k="mix_sir_dly"] .knob'); key(k, "End");
      want("départ à 100 %", (await eq()).mix_sir_dly === 100);
      at('[data-mix="mix_rev_mute"]').click();
      want("retour coupé", (await eq()).mix_rev_mute === 1 && at('[data-mix="mix_rev_mute"]').getAttribute("aria-pressed") === "true");
      const on = EQ.dly_bypass; at('[data-mixfx="dly"]').click();
      want("voyant : bypass de l'effet", (await eq()).dly_bypass === (on ? 0 : 1));
      const r = at('[data-rst="mixer"]'); r.click();
      want("par défaut : le premier appui arme", (await eq()).mix_sir_dly === 100 && r.classList.contains("arm"));
      r.click();
      const e = await eq();
      want("par défaut : départs et coupures", e.mix_sir_dly === 0 && e.mix_sir_echo === 50 && e.mix_rev_mute === 0 && e.mix_in_dly === 0);
      want("par défaut : ni le routage ni le bypass", e.mix_flt_pos === 1 && e.mix_dly_rev === 1 && e.mix_bypass === 0);
      // voie des instruments : « aucun plugin activé » seulement si aucun d'eux ne l'est, sirène ou autre
      const all = [[EQ, "sir_on"], [SYN, "on"], [TBC, "on"], [T8, "on"]], was = all.map(([o, k]) => o[k]), ins = at("#mst-sir");
      for (let i = -1; i < all.length; i++) {
        all.forEach(([o, k], j) => { o[k] = i === j; }); renderMix();
        want("voie des instruments, plugin " + i, /^Instrument[se]$/.test(ins.querySelector("h3").textContent) && ins.classList.contains("off") === (i < 0) && ins.querySelector(".mnote").hidden === (i >= 0));
      }
      all.forEach(([o, k], j) => { o[k] = was[j]; }); renderMix();
      f.scrollIntoView({block: "center"});
      const b = f.getBoundingClientRect(); return [bad.join(", "), b.x + b.width / 2, b.y + 60]; })()""")
    check(f"{label} : console : mixage : faders, départs, coupures, voyants, réglages par défaut", got[0] == "", got[0])
    # fader pris à la souris : il suit le geste sans sauter, d'où qu'on le prenne
    for kind, y in (("mousePressed", 0), ("mouseMoved", 20), ("mouseMoved", 41), ("mouseReleased", 41)):
        dt.call("Input.dispatchMouseEvent", type=kind, x=got[1], y=got[2] + y, button="left", buttons=1, clickCount=1)
    v = dt.js("MIXT.eq().then(e => e.mix_in_level)")
    check(f"{label} : console : mixage : fader glissé d'un quart de course : -8,5 dB", abs(v + 8.5) <= 0.5, str(v))
    dt.js("MIXT.set(Object.fromEntries(Object.keys(EQDEF).filter(k => k.startsWith('mix_')).map(k => [k, EQDEF[k]])))")


def check_siren(dt, label):
    """Carte Sirène dub : réglages repliés puis ouverts (retenus), courbe à glisser, niveau, son modifié à enregistrer."""
    got = dt.js("""(async () => {
      const bad = [], $1 = id => document.getElementById(id), want = (what, ok) => ok || bad.push(what), was = {...EQ}, real = window.api, sent = [];
      const wait = ms => new Promise(r => setTimeout(r, ms));
      window.api = async (u, b) => { if (!b) return real(u, b); sent.push([u, b]); return {}; };
      try {
        for (const [set, btn] of [["sirSet", "sirEdit"], ["chipSet", "chipEdit"]]) {
          want(set + " replié au départ", !$1(set).offsetParent);
          $1(btn).click();
          want(set + " ouvert", !!$1(set).offsetParent && $1(btn).getAttribute("aria-expanded") === "true");
        }
        want("ouverts : retenus", JSON.parse(localStorage.getItem("audiopitx-sirene")).length === 2);
        const cv = $1("sirCurve"), r = cv.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
        const ev = (t, dx, dy) => cv.dispatchEvent(new PointerEvent(t, {bubbles: true, button: 0, pointerId: 1, clientX: x + dx, clientY: y + dy}));
        cv.setPointerCapture = () => {};
        EQ.sir_pitch = 600; EQ.sir_rate = 4; renderEq();
        const d0 = $1("sirPath").getAttribute("d");
        ev("pointerdown", 0, 0); ev("pointermove", 3, -3);
        want("toucher la courbe ne change rien", EQ.sir_pitch === 600 && EQ.sir_rate === 4);
        ev("pointermove", 2, -20);
        want("vers le haut : plus aigu, même vitesse", EQ.sir_pitch > 900 && EQ.sir_rate === 4);
        ev("pointermove", -60, -20);
        want("vers la gauche : plus lent", EQ.sir_rate < 4);
        ev("pointerup", -60, -20);
        ev("pointermove", 80, 80);
        want("lâchée : ne suit plus", EQ.sir_rate < 4 && !dragging);
        want("courbe redessinée", $1("sirPath").getAttribute("d") !== d0 && !/NaN/.test($1("sirPath").getAttribute("d")));
        const lv = document.querySelector('[data-k="chp_level"] input'); lv.value = -30; lv.dispatchEvent(new Event("input"));
        want("niveau au curseur", EQ.chp_level === -30);
        Object.assign(EQ, {chp_sel: 2, ...CHIP.snd[1].v}); renderEq();
        want("son tel quel : rien à enregistrer", $1("chipSave").disabled);
        eqChange({chp_len: EQ.chp_len + 100});
        want("son modifié : à enregistrer, touche marquée", !$1("chipSave").disabled && !!document.querySelector('.chpad.edited[data-chip="2"]'));
        sent.length = 0; $1("chipSave").click(); await wait(80);
        want("enregistré dans le son choisi", sent.some(([u, b]) => u === "/api/eq" && b.chp_sel === 2 && b.chp_len === EQ.chp_len)
          && sent.some(([u, b]) => u === "/api/plugins" && b.command === "chipsave"));
        want("formes des sons dessinées", [...document.querySelectorAll(".chpad path")].every(p => p.getAttribute("d") && !/NaN|undefined/.test(p.getAttribute("d"))));
      } finally {
        window.api = real; clearTimeout(sendT); sendT = 0; eqDirty = {};
        Object.assign(EQ, was); renderEq();
      }
      return bad.join(", "); })()""")
    check(f"{label} : console : sirène : réglages repliables, courbe, niveau, enregistrement d'un son", got == "", got)


def check_sampler(dt, label):
    """Carte du sampler : état affiché, commandes envoyées ; repliée ou plugin arrêté, plus aucune requête pour elle."""
    got = dt.js("""(async () => {
      const bad = [], $1 = id => document.getElementById(id), want = (what, ok) => ok || bad.push(what), real = window.api, sent = [];
      const wait = ms => new Promise(r => setTimeout(r, ms));
      let gets = 0, off = false;
      window.api = async (u, b) => {
        if (b) { sent.push([u, b]); return {}; }
        if (u === "/api/sampler") gets++;
        const r = await real(u);
        return off && u === "/api/console" ? {...r, sampler: null} : r;
      };
      try {
        await wait(700);
        want("programme affiché", /Boom bap/.test($1("smpBox").querySelector(".mp-name").textContent) || document.documentElement.lang !== "fr");
        want("frappes dans la grille", $1("smpBox").querySelectorAll("[data-c].x").length > 5);
        want("état relu", gets > 0);
        const p = $1("smpBox").querySelector('[data-pad="4"]'), r = p.getBoundingClientRect();
        p.setPointerCapture = () => {};
        for (const t of ["pointerdown", "pointerup"]) p.dispatchEvent(new PointerEvent(t, {bubbles: true, cancelable: true, button: 0, pointerId: 1, clientX: r.left + 4, clientY: r.top + 4}));
        $1("smpBox").querySelector(".mp-go").click();
        await wait(300);
        const h = sent.filter(([u, b]) => u === "/api/sampler" && b.hit && b.hit[0] === 4).map(([, b]) => b.hit[1]);
        want("frappe puis relâchement envoyés : " + JSON.stringify(sent), h.length === 2 && h[0] >= 40 && h[1] === 0);
        want("départ envoyé", sent.some(([u, b]) => u === "/api/sampler" && b.run === 1));
        const fold = () => $1("smpCard").querySelector("h2.ctog .cfold").click();
        fold(); await wait(400); gets = 0; await wait(1200);
        want("repliée : état non relu", $1("smpCard").classList.contains("folded") && gets === 0);
        fold();
        off = true; smpRender(null); await wait(400); gets = 0; await wait(1200);
        want("plugin arrêté : carte absente, rien de demandé", $1("smpCard").hidden && gets === 0);
      } finally { window.api = real; }
      return bad.join(", "); })()""")
    dt.pump(4)                                          # la carte revient au relevé suivant de la console
    back = dt.js("!document.getElementById('smpCard').hidden")
    check(f"{label} : console : sampler : affichage, commandes, requêtes seulement carte ouverte", got == "" and back, got or "carte non revenue")


def check_chip(dt, label):
    """Carte Sirène dub, sons 8 bits : « Maintenir », les pads et l'arrêt envoient la bonne demande, dans l'ordre."""
    got = dt.js("""(async () => {
      const bad = [], sent = [], real = window.api, wait = ms => new Promise(r => setTimeout(r, ms)), h = document.getElementById("chipHold");
      const pad = n => document.querySelector(`[data-chip="${n}"]`), want = (what, ok) => ok || bad.push(what);
      const press = n => pad(n).dispatchEvent(new PointerEvent("pointerdown", {bubbles: true, button: 0}));
      const lit = () => [...document.querySelectorAll('.chpad[aria-pressed="true"]')].map(b => +b.dataset.chip).join();
      const last = () => JSON.stringify(sent.at(-1)), level = g => { LV = {...LV, eq: {...LV.eq, chp_gate: g}}; CHIP.lt = -1e9; sirLive(); };
      window.api = async (u, b) => { if (u !== "/api/siren" || !b) return real(u, b); sent.push(b); return b.chip ? {chp_sel: b.chip} : {}; };
      try {
        const was = EQ.chp_sel;
        press(2); await wait(60);
        want("un appui : joué une fois", last() === '{"chip":2,"mode":"once"}' && lit() === "");
        h.click(); await wait(60);
        want("maintenir : son choisi", last() === '{"chip":0,"mode":"latch"}' && h.getAttribute("aria-checked") === "true" && lit() === "2");
        press(4); await wait(60);
        want("autre son : prend sa place", last() === '{"chip":4,"mode":"latch"}' && lit() === "4");
        press(4); await wait(60);
        want("même son : arrêt", last() === '{"chip":0,"mode":"stop"}' && h.getAttribute("aria-checked") === "false" && lit() === "");
        h.click(); h.click(); await wait(60);
        want("deux appuis rapides : arrêté", last() === '{"chip":0,"mode":"stop"}' && h.getAttribute("aria-checked") === "false");
        level(1); want("maintenu ailleurs : vu", h.getAttribute("aria-checked") === "true" && lit() === "4");
        level(0); want("arrêté ailleurs : vu", h.getAttribute("aria-checked") === "false" && lit() === "");
        EQ.chp_sel = was; renderEq();
      } finally { window.api = real; }
      return bad.join(", "); })()""")
    check(f"{label} : console : sons 8 bits : maintenir, changer de son, arrêter", got == "", got)


# Pannes et appareils multiples, une par une : demandes de la page remplacées, puis remises. Renvoie ce qui ne va pas.
FAULTS = {
    "Snapcast : Couper garde le volume réel, pas la position du curseur": """
      const el = document.querySelector("#scList .rnd"), k = scFind(el), v = el.querySelector(".rvol"), was = {...k}, sent = [];
      window.api = async (u, b) => { if (!b) return real(u); sent.push(b); return {}; };
      delete scVol[k.id]; k.volume = 30; v.value = 80;
      el.querySelector(".rmute").click();
      want("volume changé ailleurs : " + JSON.stringify(sent), sent[0]?.volume === 30 && sent[0].muted === !was.muted);
      v.value = 55; v.dispatchEvent(new Event("change", {bubbles: true}));
      el.querySelector(".rmute").click();
      want("volume réglé ici à l'instant : " + JSON.stringify(sent), sent[2]?.volume === 55);
      Object.assign(k, was); delete scVol[k.id]; delete scTouch[k.id];""",
    "fréquence hors grille (bouton MIDI) : courbes redessinées une seule fois": """
      const draw = window.renderEq, was = {...EQ}; let n = 0;
      window.renderEq = () => { n++; };
      try {
        eqTouched = -1e9; clearTimeout(sendT); sendT = 0;
        for (let i = 0; i < 5; i++) syncEq({...was, flt_freq: 1234, b2_freq: 1111});
        want(`${n} fois, ${EQ.flt_freq} Hz`, n === 1 && EQ.flt_freq === 1250);
      } finally { window.renderEq = draw; Object.assign(EQ, was); renderEq(); }""",
    "relevé : boutons gardés, valeurs à jour": """
      const st = await real("/api/status?log=0"), s = structuredClone(st), usb = () => document.querySelector("#sHost [data-usb]");
      s.host.usb = {state: "mounted", label: "CLE", fs_name: "FAT32", free: 1e9, total: 2e9}; s.host.mem_avail_mb = 111;
      render(s); const b = usb(); s.host.mem_avail_mb = 222; render(s);
      want("clé USB", !!b && usb() === b && document.getElementById("sHost").innerText.includes("222 /"));
      const w = {available: true, countries: {FR: "France"}, state: "connected", device: "wlan0",
                 known: [{uuid: "u1", ssid: "Un", active: false}, {uuid: "u2", ssid: "Deux", active: true}]}, was = WF;
      const go = () => document.querySelector("#wfKnown [data-wfgo]");
      wfRender(w); const g = go(); wfRender({...w, signal: 50});
      want("réseau Wi-Fi", !!g && go() === g);
      wfRender({...w, known: w.known.slice(1)}); want("réseau oublié", !go());
      wfRender(was || {available: false}); render(st);""",
    "vumètres : flux muet rouvert": """
      const ES = window.EventSource; let n = 0;
      window.EventSource = class { constructor() { n++; this.readyState = 1; } close() {} };
      try {
        es?.close(); es = null; connectLevel(); LV = {}; esT = performance.now() - 9000; await wait(2300);
        want(`${n} ouverture(s)`, n === 2 && LV === null && document.getElementById("vuErr").textContent !== "");
      } finally { window.EventSource = ES; es = null; connectLevel(); }""",
    "écoute : reprise seule après une coupure, puis après un silence": """
      let n = 0, end = null;
      window.fetch = async (u, o) => { if (u !== "/api/listen") return net(u, o); n++;
        return new Response(new ReadableStream({start(c) { c.enqueue(new Uint8Array(28)); end = () => c.close();
          o.signal.addEventListener("abort", () => c.error(o.signal.reason)); }})); };
      try {
        lsStart(); await wait(300); end(); await wait(2500);
        want(`flux terminé : ${n} ouverture(s)`, n === 2 && !!LS);
        LS.seen -= 9000; await wait(3000);
        want(`silence : ${n} ouverture(s)`, n === 3 && !!LS);
        lsStop(); await wait(2500);
        want(`arrêt demandé : ${n} ouverture(s)`, n === 3 && !LS);
      } finally { lsStop(); }""",
    "mot de passe posé ailleurs : demandé, puis page reprise": """
      const o = document.getElementById("offline"); let n = 0;
      window.fetch = async () => { n++; return new Response("", {status: 401}); };
      await poll(); const all = n;
      want("bandeau : " + o.textContent, !o.hidden && /mot de passe/.test(o.textContent) && !!o.querySelector("button"));
      await api("/api/wifi").catch(() => {}); connectLevel();
      want("rien d'autre demandé", n === all && !es);
      window.fetch = net; await poll();
      want("page reprise", o.hidden && !noAuth && !!es);
      window.fetch = async () => { throw new TypeError("réseau"); }; await poll();
      want("Pi injoignable : " + o.textContent, !o.hidden && /injoignable/.test(o.textContent) && !o.querySelector("button"));
      window.fetch = net; await poll();""",
    "demande ratée : refaite (mise à jour, restauration)": """
      const hint = upHint; let up = 0, bk = 0;
      window.api = async u => { if (u === "/api/update" && !up++ || u === "/api/backup" && !bk++) throw new Error("raté"); return real(u); };
      await upFromStatus({essai: 1}); await upFromStatus({essai: 1}); await upFromStatus({essai: 1});
      want(`mise à jour : ${up}`, up === 2);
      await bkWatch(); await wait(3300);
      want(`restauration : ${bk}`, bk === 2);
      upHint = hint;""",
    "commandes et navigateur ancien : toujours un délai": """
      const T = AbortSignal.timeout, sig = [];
      window.fetch = async (u, o) => { sig.push(o.signal); return new Response("{}"); };
      try {
        await api("/api/config", {}); AbortSignal.timeout = undefined; await api("/api/config"); await api("/api/config", {});
        const s = within(20); await wait(80);
        want("délai", sig.length === 3 && sig.every(x => x instanceof AbortSignal) && s.aborted);
      } finally { AbortSignal.timeout = T; }""",
}


def check_faults(dt, label):
    for name, js in FAULTS.items():
        got = dt.js("""(async () => {
          const bad = [], real = window.api, net = window.fetch, wait = ms => new Promise(r => setTimeout(r, ms)), want = (what, ok) => ok || bad.push(what);
          try { %s } catch (e) { bad.push(String(e)); } finally { window.api = real; window.fetch = net; }
          return bad.join(" | "); })()""" % js)
        check(f"{label} : {name}", got == "", got)
    err = [e for e in dt.errors() if e.startswith("exception")]
    check(f"{label} : pannes : aucune exception", not err, "; ".join(err)[:600])


def check_reload(dt, label):
    """Page mise à jour depuis un autre appareil : rechargée, mais pas pendant une saisie."""
    dt.js("""(() => { window.ESSAI = 1; document.activeElement?.blur(); document.getElementById("ssForm").classList.add("dirty");
      const real = window.api; window.api = async (u, b) => { const r = await real(u, b); if (u.startsWith("/api/status")) r.version = "0.0.0"; return r; };
      poll(); })()""")
    dt.pump(1.5)
    check(f"{label} : page mise à jour ailleurs : pas rechargée pendant une saisie", dt.js("window.ESSAI") == 1)
    dt.js("document.getElementById('ssForm').classList.remove('dirty'); poll(); 0")
    dt.pump(3)
    check(f"{label} : page mise à jour ailleurs : rechargée", dt.js("window.ESSAI === undefined && typeof poll === 'function'"))


# Stockage du navigateur bloqué (cookies refusés) : le lire lève une erreur
BLOCKED_JS = """for (const k of ["localStorage", "sessionStorage"])
  Object.defineProperty(window, k, {get() { throw new DOMException("bloqué", "SecurityError"); }});"""


def check_blocked(dt, url, label):
    sid = dt.call("Page.addScriptToEvaluateOnNewDocument", source=BLOCKED_JS)["identifier"]
    dt.errors()
    dt.call("Page.navigate", url="about:blank")
    dt.call("Page.navigate", url=url)
    dt.pump(3)
    err = dt.errors()
    check(f"{label} : stockage du navigateur bloqué : aucune erreur JavaScript", not err, "; ".join(err)[:600])
    dt.call("Page.removeScriptToEvaluateOnNewDocument", identifier=sid)


def run_screen(dt, url, label, w, h, mobile, installed, shots):
    dt.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)
    dt.call("Emulation.setTouchEmulationEnabled", enabled=mobile)
    dt.call("Page.navigate", url=url)
    for _ in range(100):
        dt.pump(0.1)
        if dt.js("document.readyState === 'complete' && typeof showTab === 'function'"):
            break
    dt.pump(2.5)                                        # premières réponses de l'API, vumètres
    err = dt.errors()
    check(f"{label} : page chargée sans erreur", not err, "; ".join(err)[:600])
    # fausse arborescence sans mot de passe choisi : la page le propose d'abord, « Plus tard » la laisse utilisable
    check(f"{label} : mot de passe proposé (aucun choix fait)", dt.js("document.getElementById('pwDlg').open"))
    dt.js("document.getElementById('pwLater').click()")
    dt.pump(0.3)
    check(f"{label} : « Plus tard » ferme la fenêtre du mot de passe", not dt.js("document.querySelector('dialog[open]')"))
    txt = dt.js("document.body.innerText") or ""
    bad = MOJIBAKE.findall(txt)
    check(f"{label} : textes en UTF-8 (pas de « Ã© »)", not bad, " ".join(sorted(set(bad)))[:100])
    if not mobile:
        check_listen(dt, label)
    tabs = dt.js("[...document.querySelectorAll('.tabs button')].map(b => b.dataset.t)") or []
    check(f"{label} : onglets", len(tabs) >= 5, str(tabs))
    for t in tabs:
        dt.js(f"document.querySelector('.tabs button[data-t=\"{t}\"]').click()")
        dt.pump(1.5)
        # cartes repliées : dépliées une à une (clic sur leur en-tête, comme à la main)
        dt.js(f"document.querySelectorAll('#t-{t} .zone.folded > .zhead').forEach(h => h.click())")
        dt.pump(1.5)
        info = tab_info(dt, t)
        check(f"{label} : onglet {t} : aucune fenêtre ouverte par-dessus", not dt.js("document.querySelector('dialog[open]')"))
        check(f"{label} : onglet {t} affiché et rempli", info["shown"] and len(info["text"]) > 80,
              f"affiché={info['shown']} texte={len(info['text'])} car.")
        check(f"{label} : onglet {t} : toutes les cartes dépliées", info["folded"] == 0, f"{info['folded']} repliée(s)")
        bad = bad_words(info["text"])
        check(f"{label} : onglet {t} : ni undefined, ni NaN, ni [object Object]", not bad, " | ".join(bad[:5]))
        if t == "console":
            c = dt.js(CON_CHECK)
            missing = [i for i in c["ids"] if i not in c["shown"]]
            check(f"{label} : console : toutes les cartes de traitement affichées", not missing, ", ".join(missing))
            for cid in c["fold"]:                       # repliée puis dépliée par un clic sur son titre
                folded = dt.js(f"""(() => {{ const c = document.getElementById("{cid}");
                    c.querySelector("h2.ctog .cfold").click(); return c.classList.contains("folded"); }})()""")
                dt.pump(0.3)
                back = dt.js(f"""(() => {{ const c = document.getElementById("{cid}");
                    c.querySelector("h2.ctog .cfold").click(); return c.classList.contains("folded"); }})()""")
                check(f"{label} : console : carte {cid} repliable", folded and not back, f"repliée={folded} après={back}")
            check_siren(dt, label)
            check_sampler(dt, label)
            check_chip(dt, label)
            check_mix(dt, label)
            check_pills(dt, label)
        if t == "status":                               # boîte noire : les événements de update_fixture, tous lisibles
            few = dt.js("document.querySelectorAll('#evList li').length")
            dt.js("document.getElementById('evMore').click()")
            n = dt.js("document.querySelectorAll('#evList li').length")
            check(f"{label} : statut : derniers événements, puis tous", few == 6 and n >= 15, f"{few} puis {n}")
        if t == "config":                               # émetteur Bluetooth : avec les autres flux
            n = dt.js("[...document.querySelectorAll('#flPl > .zone')].map(e => e.id).join()")
            check(f"{label} : flux : carte de l'émetteur Bluetooth", n == "pl-bluetooth", n)
            n = dt.js("(e => !e.hidden && e.innerText.replace(/\\s+/g, ' ').trim())(document.getElementById('fBtN'))")
            check(f"{label} : flux : Bluetooth dans la chaîne audio", n == "Bluetooth non connecté", n)
            # réglage dont les choix viennent du plugin (appareils Bluetooth) : liste affichée, choix en cours gardé
            got = dt.js("""(async () => {
              const s = document.querySelector("#pl-bluetooth [data-choices]");
              if (!s) return "pas de liste";
              const t = [...s.options].map(o => o.text).join("|");
              s.value = "AA:00:00:00:00:02"; s.dispatchEvent(new Event("input", {bubbles: true}));
              await new Promise(r => setTimeout(r, 3500));
              const v = s.value; s.form.reset(); return t + " > " + v; })()""")
            check(f"{label} : flux : liste des appareils Bluetooth, choix en cours gardé",
                  got == "Aucun|Enceinte du salon · mémorisé|Bureau <b> · à appairer > AA:00:00:00:00:02", got)
        if t == "plugins":
            n = dt.js("document.querySelectorAll('#plList > .zone').length")
            check(f"{label} : plugins : une carte par plugin installé, sauf l'émetteur Bluetooth", n == installed - 1, f"{n} carte(s) / {installed - 1}")
            img = dt.js("""(() => { const l = [...document.querySelectorAll("#t-plugins .plimg")];
              return [l.length, l.filter(i => i.complete && i.naturalWidth > 0).length]; })()""")
            check(f"{label} : plugins : illustration de chaque plugin affichée (cartes et catalogue)",
                  img == [installed - 1 + len(catalog_ids())] * 2, str(img))
            cat = dt.js("document.getElementById('plCat').innerText.length")
            check(f"{label} : plugins : catalogue des plugins fournis affiché", cat > 50, f"{cat} car.")
            # titres des catégories : dans l'ordre du serveur, chaque plugin sous le sien, installé comme au catalogue
            bad = dt.js("""(() => {
              const cats = PLUG.categories, bad = [];
              for (const [box, item, id, src] of [["#plList", "zone", e => e.dataset.id, PLUG.plugins.filter(p => p.id !== "bluetooth")],
                                                  ["#plCat", "cat", e => e.querySelector("[data-cat]").dataset.cat, PLUG.catalog]]) {
                let cur = null; const seen = [], n = {};
                for (const e of document.querySelector(box).children) {
                  if (e.matches(".plgrp")) { cur = (cats.find(c => c[1] === e.textContent) || [e.textContent])[0]; seen.push(cur); continue; }
                  if (!e.matches("." + item)) { bad.push(box + " : " + e.outerHTML.slice(0, 60)); continue; }
                  const p = src.find(x => x.id === id(e)); n[cur] = 1;
                  if (!p || p.category !== cur) bad.push(`${box} : ${id(e)} sous ${cur}`);
                }
                const want = cats.map(c => c[0]).filter(c => src.some(p => p.category === c));
                if (seen.join() !== want.join() || Object.keys(n).length !== want.length) bad.push(`${box} : titres ${seen} / ${want}`);
              }
              return bad.join(" | "); })()""")
            check(f"{label} : plugins : rangés par catégorie", bad == "", bad)
        err = dt.errors()
        check(f"{label} : onglet {t} : aucune erreur JavaScript", not err, "; ".join(err)[:600])
        if shots:
            dt.call("Emulation.setDeviceMetricsOverride", width=w, deviceScaleFactor=1, mobile=mobile,
                    height=min(int(dt.js("document.documentElement.scrollHeight")), 12000))
            png = dt.call("Page.captureScreenshot", format="png")["data"]
            with open(os.path.join(shots, f"{label}-{t}.png"), "wb") as f:
                f.write(base64.b64decode(png))
            dt.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)
    if not mobile:
        check_faults(dt, label)
        check_reload(dt, label)
        check_blocked(dt, url, label)
        check(f"{label} : stockage bloqué : page en marche, fenêtre du mot de passe refermable", dt.js("""(() => {
          const d = document.getElementById("pwDlg"), open = d.open; document.getElementById("pwLater").click();
          return open && !d.open && pageVer !== null && document.getElementById("offline").hidden; })()"""))


def run_browser(url, installed):
    shots = arg("--captures")
    if shots:
        os.makedirs(shots, exist_ok=True)
    profile = tempfile.mkdtemp(prefix="audiopitx-navigateur-")
    proc, ws = launch_browser(profile)
    try:
        dt = DevTools(ws)
        for dom in ("Runtime", "Log", "Page"):
            dt.call(dom + ".enable")
        dt.errors()
        for label, w, h, mobile in SCREENS:
            # chaque essai part d'un navigateur sans réglages retenus (cartes repliées, ordre de la console)
            dt.call("Network.setCookie", name="apx_lang", value="fr", url=url)
            dt.call("Page.navigate", url=url)
            dt.pump(0.5)
            dt.js("localStorage.clear(); sessionStorage.clear()")
            run_screen(dt, url, label, w, h, mobile, installed, shots)
        for code, screen in LANG_RUNS:
            run_lang(dt, url, code, shots, screen)
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)


def main():
    url = arg("--url")
    if url:
        fix, eq = arg("--etats"), arg("--eq")
        if eq:
            enable_dsp(eq)
        pub = Statuses(fix) if fix else None
        if pub:
            pub.start()
        run_browser(url, installed=len(catalog_ids()))
    else:
        if not sys.platform.startswith("linux"):
            sys.exit("Sans --url : Linux seulement (GitHub Actions, un Pi ou un PC Linux)")
        if os.geteuid() == 0:
            sys.exit("À lancer sans droits root : la page ne doit rien pouvoir changer au système")
        sys.path.insert(0, HERE)
        import test_api
        T = test_api.make_tree()
        install_plugins(T)
        systemctl_stub(T)
        pub = Statuses(os.path.join(T, "etats"))
        pub.start()
        p = test_api.Page(T, extra_env=fixture_env(os.path.join(T, "etats")))
        try:
            run_browser(f"http://127.0.0.1:{p.port}/", installed=len(catalog_ids()))
            check("La page tourne toujours après l'essai dans le navigateur", p.alive())
        finally:
            p.stop()
        out = p.output()
        check("Aucune erreur Python dans le journal de la page", "Traceback" not in out, out[-1500:])
        shutil.rmtree(T, ignore_errors=True)
    print("Page dans le navigateur :", "tout est bon" if not FAILS else f"{FAILS} échec(s)")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
