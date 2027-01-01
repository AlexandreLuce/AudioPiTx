#!/usr/bin/env python3
"""Tests de l'API de la page web (web/audiopitx_web.py), sur une fausse arborescence : chaque route GET et POST,
l'en-tête X-AudioPiTx, le mot de passe, le contrôle du nom d'hôte (en-tête Host), le jeton des plugins, les erreurs.

Sans droits root et sans toucher au système : la page tourne sur un port libre, ses fichiers (/etc/default,
/run/audiopitx, plugins…) sont dans un dossier temporaire, et les commandes système qu'elle lance (systemctl, nmcli,
iw, mount…) sont remplacées par des leurres qui notent leurs appels. Linux (GitHub Actions, un Pi, un PC).

Usage : python3 tools/test_api.py      (-v : chaque essai)"""
import base64, http.client, json, os, shutil, signal, socket, stat, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web", "audiopitx_web.py")
VERBOSE = "-v" in sys.argv[1:]
# Commandes que la page peut lancer : toutes remplacées. Celles qui agissent (systemctl reboot, nmcli, rfkill…)
# pourraient sinon réussir sans root sur un PC (polkit) : le test refuse de démarrer si l'une d'elles échappe au leurre.
STUBS = ("systemctl", "systemd-run", "journalctl", "nmcli", "iw", "rfkill", "raspi-config", "dtoverlay", "vcgencmd",
         "mount", "umount", "blkid", "e2fsck", "useradd", "userdel", "groupadd", "getent", "apt-get", "dpkg-query",
         "busctl", "bluealsa", "arecord", "aplay", "ping", "hostname", "shutdown", "reboot", "poweroff", "loginctl",
         "zerotier-cli", "udevadm", "lsblk", "findmnt", "ip", "iwgetid", "wpa_cli")
FAILS = 0


def check(name, ok, detail=""):
    global FAILS
    if VERBOSE or not ok:
        print(f"{name:<70} {'OK' if ok else 'ÉCHEC'}{'  ' + str(detail)[:3000] if detail and not ok else ''}")
    FAILS += not ok


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Page:
    """Une page web lancée sur la fausse arborescence T."""

    def __init__(self, T, password="", hosts="", auth_file=None, extra_env=None):
        self.T, self.port = T, free_port()
        self.auth_file = auth_file or f"{T}/etc/default/audiopitx-web-auth"
        env = {k: v for k, v in os.environ.items() if not k.startswith("AUDIOPITX_")}
        env.update(PATH=os.path.join(T, "bin") + os.pathsep + env.get("PATH", "/usr/bin:/bin"), LANG="C.UTF-8",
                   PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1", PYTHONPATH=os.path.join(ROOT, "engine"),   # audiopitx_bus.py
                   AUDIOPITX_WEB_PORT=str(self.port), AUDIOPITX_WEB_PASSWORD=password, AUDIOPITX_WEB_HOSTS=hosts,
                   AUDIOPITX_WEB_AUTH=self.auth_file,
                   AUDIOPITX_CONF=f"{T}/etc/default/audiopitx-emitter", AUDIOPITX_RUN=f"{T}/run/audiopitx",
                   AUDIOPITX_EQ_SAVED=f"{T}/etc/default/audiopitx-eq", AUDIOPITX_LEVEL=f"{T}/shm/audiopitx-level",
                   AUDIOPITX_BUS=f"{T}/run/audiopitx/audio",
                   AUDIOPITX_SENDSPIN_CONF=f"{T}/etc/default/audiopitx-sendspin",
                   AUDIOPITX_DLNA_CONF=f"{T}/etc/default/audiopitx-dlna",
                   AUDIOPITX_AIRPLAY_CONF=f"{T}/etc/default/audiopitx-airplay",
                   AUDIOPITX_SNAPCAST_CONF=f"{T}/etc/default/audiopitx-snapcast",
                   AUDIOPITX_WIFI_CONF=f"{T}/etc/default/audiopitx-wifi",
                   AUDIOPITX_PLUGINS=f"{T}/opt/audiopitx-plugins", AUDIOPITX_PLUGIN_CATALOG=os.path.join(ROOT, "plugins"),
                   AUDIOPITX_PLUGIN_CONF_DIR=f"{T}/etc/default", AUDIOPITX_UNIT_DIR=f"{T}/etc/systemd/system",
                   AUDIOPITX_USB_PARENT=f"{T}/media/audiopitx", AUDIOPITX_BOOT_CONFIG=f"{T}/boot/config.txt",
                   AUDIOPITX_BLUEALSA_DROPIN=f"{T}/etc/bluealsa-audiopitx.conf",
                   AUDIOPITX_ZT_KEYRING=f"{T}/etc/zerotier.asc", AUDIOPITX_ZT_SOURCES=f"{T}/etc/zerotier.sources",
                   AUDIOPITX_ZT_HOME=f"{T}/var/lib/zerotier-one",
                   AUDIOPITX_UPDATE_LIB=f"{T}/var/lib", AUDIOPITX_UPDATE_API="http://127.0.0.1:9", AUDIOPITX_UPDATE_RAW="http://127.0.0.1:9")
        env.update(extra_env or {})             # tools/test_page.py : plugins en marche
        self.log = open(os.path.join(T, f"page-{self.port}.log"), "w+")
        self.proc = subprocess.Popen([sys.executable, WEB], cwd=T, env=env, stdout=self.log, stderr=subprocess.STDOUT,
                                     start_new_session=True)
        for _ in range(100):                # la page répond en moins d'une seconde d'habitude
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.2).close()
                return
            except OSError:
                if self.proc.poll() is not None:
                    break
                time.sleep(0.1)
        self.stop()
        sys.exit("La page web n'a pas démarré :\n" + self.output())

    def req(self, method, path, body=None, headers=None, raw=None, timeout=10):
        h = {"Host": f"127.0.0.1:{self.port}"}
        if method == "POST":
            h["X-AudioPiTx"] = "1"
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        h = {k: v for k, v in h.items() if v is not None}
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            try:
                c.request(method, path, body=data, headers=h)
                r = c.getresponse()
                payload = r.read()
            except (OSError, http.client.HTTPException) as e:     # connexion coupée sans réponse : statut 0
                return 0, {}, None, repr(e).encode()
            try:
                js = json.loads(payload) if r.getheader("Content-Type", "").startswith("application/json") else None
            except ValueError:
                js = None
            return r.status, dict((k.lower(), v) for k, v in r.getheaders()), js, payload
        finally:
            c.close()

    def output(self):
        self.log.flush()
        self.log.seek(0)
        return self.log.read()

    def alive(self):
        return self.proc.poll() is None

    def stop(self):
        if self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)
                self.proc.wait()


def make_tree():
    T = tempfile.mkdtemp(prefix="audiopitx-api-")
    for d in ("bin", "etc/default", "etc/systemd/system", "run/audiopitx", "shm", "opt/audiopitx-plugins",
              "media/audiopitx", "boot", "var/lib"):
        os.makedirs(os.path.join(T, d), exist_ok=True)
    for name in ("audiopitx-emitter", "audiopitx-eq", "audiopitx-sendspin", "audiopitx-dlna", "audiopitx-snapcast", "audiopitx-airplay"):
        shutil.copy(os.path.join(ROOT, name + ".conf"), os.path.join(T, "etc/default", name))
    with open(os.path.join(T, "boot/config.txt"), "w") as f:
        f.write("[all]\ndtparam=i2s=on\ndtoverlay=i2s-adc-slave\n")
    stub = os.path.join(T, "bin", "_stub")
    with open(stub, "w") as f:   # note l'appel (nom et arguments), ne fait rien
        f.write('#!/bin/sh\nprintf \'%s\\n\' "$(basename "$0") $*" >> "$(dirname "$0")/../calls.log"\nexit 0\n')
    os.chmod(stub, 0o755)
    for name in STUBS:
        os.symlink("_stub", os.path.join(T, "bin", name))
    path = os.path.join(T, "bin") + os.pathsep + os.environ.get("PATH", "")
    for name in STUBS:                      # garde-fou : aucune de ces commandes n'atteint le vrai système
        if os.path.dirname(shutil.which(name, path=path) or "") != os.path.join(T, "bin"):
            sys.exit(f"Leurre de {name} introuvable : test arrêté")
    return T


def calls(T):
    try:
        with open(os.path.join(T, "calls.log")) as f:
            return f.read()
    except OSError:
        return ""


def kv(path):
    out = {}
    try:
        with open(path) as f:
            for line in f:
                k, s, v = line.strip().partition("=")
                if s and not k.startswith("#"):
                    out[k] = v.strip('"')
    except OSError:
        pass
    return out


def wait_for(pred, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.05)
    return pred()


def first_bytes(p, path, n, timeout=4):
    """Début d'une réponse en continu (vumètres, écoute) : statut et premiers octets."""
    s = socket.create_connection(("127.0.0.1", p.port), timeout=timeout)
    try:
        s.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{p.port}\r\n\r\n".encode())
        buf, end = b"", time.monotonic() + timeout
        while time.monotonic() < end and (b"\r\n\r\n" not in buf or len(buf.split(b"\r\n\r\n", 1)[1]) < n):
            try:
                got = s.recv(4096)
            except socket.timeout:
                break
            if not got:
                break
            buf += got
        head, _, body = buf.partition(b"\r\n\r\n")
        return head.split(b"\r\n", 1)[0].decode(errors="replace"), body
    finally:
        s.close()


def test_get(p):
    st, h, _, body = p.req("GET", "/")
    check("GET / : page HTML", st == 200 and h.get("content-type", "").startswith("text/html") and b"<html" in body.lower())
    for k, v in (("x-frame-options", "DENY"), ("x-content-type-options", "nosniff")):
        check(f"GET / : en-tête de sécurité {k}", h.get(k) == v)
    csp = h.get("content-security-policy", "")
    check("GET / : rien n'est chargé d'ailleurs que du Pi (CSP)",
          all(x in csp for x in ("default-src 'self'", "object-src 'none'", "frame-ancestors 'none'")) and "http" not in csp, csp)
    st2, h2, _, gz = p.req("GET", "/", headers={"Accept-Encoding": "gzip"})
    check("GET / : page compressée (gzip)", st2 == 200 and h2.get("content-encoding") == "gzip" and gz[:2] == b"\x1f\x8b")
    # langue de la page : cookie, sinon navigateur, sinon anglais ; sans Accept-Language (programme), français
    for head, want in (({}, "fr"), ({"Accept-Language": "fr-CA,fr;q=0.9,en;q=0.8"}, "fr"), ({"Accept-Language": "de-DE,en;q=0.5"}, "de"),
                       ({"Accept-Language": "it, en;q=0.5, de;q=0.9"}, "de"), ({"Accept-Language": "ja"}, "en"),
                       ({"Accept-Language": "fr", "Cookie": "a=1; apx_lang=de"}, "de"), ({"Cookie": "apx_lang=../x"}, "fr"),
                       ({"Accept-Language": ";q=x,,de;q=,-"}, "en"), ({"Accept-Language": "fr", "Cookie": "apx_lang=xx"}, "fr")):
        stl, hl, _, js = p.req("GET", "/lang.js", headers=head)
        check(f"GET /lang.js {head} : {want}", stl == 200 and js.startswith(b'window.APX_LANG={"lang":"%s"' % want.encode())
              and hl.get("content-type", "").startswith("text/javascript") and "Cookie" in hl.get("vary", ""), js[:60])
        check(f"GET /lang.js {head} : non modifiée (304)", p.req("GET", "/lang.js", headers=dict(head, **{"If-None-Match": hl.get("etag", "")}))[0] == 304)
    st3, _, _, b3 = p.req("GET", "/", headers={"If-None-Match": h.get("etag", "")})
    check("GET / : 304 si la page n'a pas changé (ETag)", st3 == 304 and b3 == b"")

    for path in ("/api/status", "/api/status?log=0", "/api/auth", "/api/config", "/api/eq", "/api/siren", "/api/update",
                 "/api/plugins", "/api/console", "/api/storage", "/api/backup", "/api/report"):
        st, h, js, _ = p.req("GET", path, timeout=20)
        check(f"GET {path} : 200 et JSON", st == 200 and js is not None, f"{st}")
        check(f"GET {path} : pas de cache", h.get("cache-control") == "no-store")
    _, _, js, _ = p.req("GET", "/api/status?log=0")
    check("GET /api/status : version de la page", isinstance(js, dict) and js.get("version") == web_version())
    _, _, js, _ = p.req("GET", "/api/config")
    check("GET /api/config : réglages du fichier", isinstance(js, dict) and "VBAN_PORT" in js)
    _, _, js, _ = p.req("GET", "/api/eq")
    check("GET /api/eq : réglage complet", isinstance(js, dict) and "in_gain" in js and "b1_freq" in js)
    _, _, js, _ = p.req("GET", "/api/plugins")
    ids = sorted(x.get("id") for x in js.get("catalog", [])) if isinstance(js, dict) else []
    d = os.path.join(ROOT, "plugins")
    want = sorted(n for n in os.listdir(d) if os.path.isfile(os.path.join(d, n, "plugin.json")))
    check("GET /api/plugins : catalogue des plugins fournis", ids == want, f"{ids} au lieu de {want}")
    cats = [c[0] for c in js.get("categories", [])] if isinstance(js, dict) else []
    check("GET /api/plugins : chaque plugin du catalogue dans une catégorie de la liste",
          cats and all(x.get("category") in cats for x in js["catalog"]), str(cats))
    st, _, js, _ = p.req("GET", "/api/plugins?id=inexistant")
    check("GET /api/plugins?id= : ce plugin seul, sans le catalogue", st == 200 and js == {"plugins": []}, str(js)[:200])
    _, _, js, _ = p.req("GET", "/api/report")
    check("GET /api/report : texte et lien", isinstance(js, dict) and "text" in js and "issue_url" in js)
    st, h, _, body = p.req("GET", "/api/backup/export")
    check("GET /api/backup/export : fichier joint", st == 200 and "attachment" in h.get("content-disposition", "")
          and isinstance(json.loads(body), dict))
    # leurre de nmcli : aucune interface Wi-Fi
    for path, want in (("/api/wifi", (200, {"available": False})), ("/api/wifi/scan", (409, {"error": "pas d'interface Wi-Fi"}))):
        st, _, js, _ = p.req("GET", path)
        check(f"GET {path} sans Wi-Fi : {want[0]} et réponse claire", (st, js) == want, f"{st} {js}")
    st, _, _, _ = p.req("GET", "/api/plugins/log?id=inexistant")
    check("GET /api/plugins/log d'un plugin inconnu : 404", st == 404, str(st))
    pl = p.req("GET", "/api/plugins")[2]["catalog"]
    check("GET /api/plugins : chaque plugin fourni a son illustration", pl and all(c.get("image") for c in pl),
          ", ".join(c["id"] for c in pl if not c.get("image")))
    c = http.client.HTTPConnection("127.0.0.1", p.port, timeout=10)
    c.request("GET", "/api/plugins/image?id=siren", headers={"Host": f"127.0.0.1:{p.port}"})
    r = c.getresponse()
    body, csp = r.read(), r.headers.get_all("Content-Security-Policy") or []
    c.close()
    check("GET /api/plugins/image : SVG", r.status == 200 and r.getheader("Content-Type", "").startswith("image/svg+xml") and b"<svg" in body, r.status)
    check("GET /api/plugins/image : aucun script, même ouverte seule (CSP)", any("default-src 'none'" in x and "sandbox" in x for x in csp), str(csp))
    check("GET /api/plugins/image : non modifiée (304)",
          p.req("GET", "/api/plugins/image?id=siren", headers={"If-None-Match": r.getheader("ETag", "")})[0] == 304)
    for bad in ("", "inexistant", "lib", "sdk", "../siren", "..%2Fsiren", "siren%0A", "siren/../siren"):
        st, _, _, _ = p.req("GET", "/api/plugins/image?id=" + bad)
        check(f"GET /api/plugins/image?id={bad} : 404", st == 404, str(st))
    st, _, js, _ = p.req("GET", "/api/inconnue")
    check("GET d'une route inconnue : 404 JSON", st == 404 and js is not None, str(st))
    line, body = first_bytes(p, "/api/level", 6)
    check("GET /api/level : vumètres en continu (SSE)", " 200 " in line and body.startswith(b"data: "), line)
    line, body = first_bytes(p, "/api/listen", 4, timeout=3)
    check("GET /api/listen : écoute en continu, gardée vivante sans moteur", " 200 " in line and len(body) >= 4, line)


def test_post(p, T):
    conf = f"{T}/etc/default/audiopitx-emitter"
    st, _, js, _ = p.req("POST", "/api/eq", {"in_gain": 1}, headers={"X-AudioPiTx": None})
    check("POST sans en-tête X-AudioPiTx : 403", st == 403, str(st))
    st, _, _, _ = p.req("POST", "/api/eq", raw=b"{pas du json")
    check("POST : JSON invalide refusé (400)", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/eq", raw=b"[1, 2]")
    check("POST : JSON qui n'est pas un objet refusé (400)", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/eq", raw=b"[" * 60000)
    check("POST : JSON imbriqué très profond refusé sans plantage", st == 400 and p.alive())
    st, h, _, _ = p.req("POST", "/api/eq", raw=b" " * 70000 + b"{}")
    check("POST plus gros que la limite : 413", st == 413 and p.alive(), str(st))
    st, _, _, _ = p.req("POST", "/api/inconnue", {})
    check("POST d'une route inconnue : 404", st == 404, str(st))

    # Réglages de l'émetteur : validation, écriture, redémarrage du seul service concerné
    st, _, _, _ = p.req("POST", "/api/config", {})
    check("POST /api/config vide : 400", st == 400, str(st))
    st, _, js, _ = p.req("POST", "/api/config", {"VBAN_PORT": "abc"})
    check("POST /api/config, port invalide : 400 et champ nommé", st == 400 and "VBAN_PORT" in (js or {}).get("error", ""))
    st, _, _, _ = p.req("POST", "/api/config", {"VBAN_PORT": "70000"})
    check("POST /api/config, port hors limites : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/config", {"VBAN_STREAM": "nom avec espaces"})
    check("POST /api/config, nom de flux invalide : 400", st == 400, str(st))
    before = calls(T)
    st, _, js, _ = p.req("POST", "/api/config", {"VBAN_IP": "192.168.1.50", "VBAN_PORT": "6981"})
    check("POST /api/config valide : 200", st == 200 and (js or {}).get("ok"), f"{st} {js}")
    check("POST /api/config : fichier écrit", kv(conf).get("VBAN_IP") == "192.168.1.50" and kv(conf).get("VBAN_PORT") == "6981")
    new = calls(T)[len(before):]
    check("POST /api/config VBAN : flux VBAN redémarré, moteur laissé", "try-restart audiopitx-vban" in new
          and "restart audiopitx-engine" not in new, new.strip())
    before = calls(T)
    st, _, js, _ = p.req("POST", "/api/config", {"ADC_MCLK": "0"})
    check("POST /api/config source audio : moteur redémarré", st == 200 and "restart audiopitx-engine" in calls(T)[len(before):])

    # Égaliseur : bornes, clés réservées au serveur, fichier en mémoire écrit aussitôt
    st, _, js, _ = p.req("POST", "/api/eq", {"in_gain": 3.5, "b2_gain": 99, "eq_on": 1, "inconnue": 5})
    check("POST /api/eq : 200 et réglage renvoyé", st == 200 and isinstance(js, dict))
    js = js or {}
    check("POST /api/eq : valeur reçue", js.get("in_gain") == 3.5)
    check("POST /api/eq : valeur hors limites ramenée à la borne", js.get("b2_gain") == 12)
    check("POST /api/eq : clé réservée au serveur ignorée (eq_on)", not js.get("eq_on"))
    check("POST /api/eq : clé inconnue ignorée", "inconnue" not in js)
    check("POST /api/eq : réglage en cours écrit pour le moteur",
          wait_for(lambda: kv(f"{T}/run/audiopitx/eq").get("IN_GAIN") in ("3.5", "3.50")), str(kv(f"{T}/run/audiopitx/eq"))[:200])
    _, _, js, _ = p.req("GET", "/api/eq")
    check("GET /api/eq : relit le réglage reçu", (js or {}).get("in_gain") == 3.5)
    st, _, _, _ = p.req("POST", "/api/siren", {"gate": 1})
    check("POST /api/siren, plugin non activé : 409", st == 409, str(st))
    for pid in ("synth", "beat88", "sampler"):
        st = [p.req("GET", f"/api/{pid}")[0], p.req("POST", f"/api/{pid}", {"run": 1})[0], p.req("GET", f"/abc/{pid}")[0]]
        check(f"/api/{pid}, plugin non activé : 409", st == [409, 409, 404], str(st))

    # Flux et services
    st, _, _, _ = p.req("POST", "/api/vban", {"enabled": 2})
    check("POST /api/vban invalide : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/vban", {"enabled": 0})
    check("POST /api/vban arrêt : 200 et enregistré", st == 200 and kv(conf).get("VBAN_ENABLED") == "0")
    st, _, _, _ = p.req("POST", "/api/service", {"action": "rm"})
    check("POST /api/service, action inconnue : 400", st == 400, str(st))
    before = calls(T)
    st, _, _, _ = p.req("POST", "/api/service", {"action": "restart"})
    check("POST /api/service restart : moteur redémarré", st == 200 and "systemctl restart audiopitx-engine" in calls(T)[len(before):])
    st, _, _, _ = p.req("POST", "/api/sendspin", {"SENDSPIN_ENABLED": "2"})
    check("POST /api/sendspin invalide : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/sendspin/pair", {"action": "x"})
    check("POST /api/sendspin/pair, action inconnue : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/sendspin/pair", {"action": "pair"})
    try:
        with open(f"{T}/run/audiopitx/sendspin-cmd") as f:
            got = f.read().strip()
    except OSError:
        got = ""
    check("POST /api/sendspin/pair : demande transmise à la passerelle", st == 200 and got == "pair", str(st))
    st, _, _, _ = p.req("POST", "/api/dlna", {"DLNA_ENABLED": "oui"})
    check("POST /api/dlna invalide : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/dlna/cmd", {"action": "rm"})
    check("POST /api/dlna/cmd, action inconnue : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/dlna/cmd", {"action": "play", "profile": "ogg"})
    check("POST /api/dlna/cmd, format inconnu : 400", st == 400, str(st))
    for body in ({"AIRPLAY_ENABLED": "1"}, {"AIRPLAY_ENABLED": "0", "AIRPLAY_NAME": "x", "AIRPLAY_DELAY": "499"},
                 {"AIRPLAY_ENABLED": "0", "AIRPLAY_NAME": 'a"b', "AIRPLAY_DELAY": "2000"}):
        st, _, _, _ = p.req("POST", "/api/airplay", body)
        check(f"POST /api/airplay {body} : 400", st == 400, str(st))
    for body in ({"action": "rm"}, {"action": "volume", "id": "a", "volume": "x"}, {"action": "play", "id": "a", "password": 5},
                 {"action": "play", "id": "a", "password": "a\r\nb"}):
        st, _, _, _ = p.req("POST", "/api/airplay/cmd", body)
        check(f"POST /api/airplay/cmd {body} : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/airplay/cmd", {"action": "search"})
    check("POST /api/airplay/cmd, service arrêté : 503", st == 503, str(st))
    st, _, _, _ = p.req("POST", "/api/snapcast", {"SNAPCAST_ENABLED": "x"})
    check("POST /api/snapcast invalide : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/snapcast/client", {"id": 5})
    check("POST /api/snapcast/client, lecteur invalide : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/snapcast/client", {"id": "a", "volume": 300, "muted": False})
    check("POST /api/snapcast/client, volume hors limites : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/snapcast/client", {"id": "a", "latency": True})
    check("POST /api/snapcast/client, retard invalide : 400", st == 400, str(st))

    # Plugins, Wi-Fi, stockage, sauvegarde, mises à jour, alimentation : erreurs propres, rien d'exécuté
    st, _, _, _ = p.req("POST", "/api/plugins", {"action": "enable", "id": "inexistant"})
    check("POST /api/plugins, plugin inconnu : 404", st == 404, str(st))
    st, _, _, _ = p.req("POST", "/api/plugins", {"action": "zzz", "id": "recorder"})
    check("POST /api/plugins, action inconnue : 4xx", 400 <= st < 500)
    st, _, _, _ = p.req("POST", "/api/plugins/upload", raw=b"")
    check("POST /api/plugins/upload vide : 413", st == 413, str(st))
    st, _, _, _ = p.req("POST", "/api/plugins/upload", raw=b"PK\x03\x04pas une archive")
    check("POST /api/plugins/upload : archive reçue, installée en tâche de fond (202)", st == 202, str(st))

    def job():
        js = p.req("GET", "/api/plugins")[2] or {}
        return js.get("job") or {}
    check("Archive abîmée : installation en échec, sans plantage", wait_for(lambda: job().get("state") == "error", 10),
          json.dumps(job(), ensure_ascii=False)[:300])
    check("Archive abîmée : aucun service créé", not [f for f in os.listdir(f"{T}/etc/systemd/system") if "abim" in f])
    st, _, _, _ = p.req("POST", "/api/wifi", {"action": "zzz"})
    check("POST /api/wifi, action inconnue (ou pas de Wi-Fi) : 400 ou 409", st in (400, 409), str(st))
    st, _, _, _ = p.req("POST", "/api/storage", {"action": "format"})
    check("POST /api/storage, action inconnue : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/backup/import", {})
    check("POST /api/backup/import vide : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/backup/import", {"format": 999, "files": {"/etc/passwd": "x"}})
    check("POST /api/backup/import inconnue : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/update", {"action": "zzz"})
    check("POST /api/update, action inconnue : 400", st == 400, str(st))
    st, _, _, _ = p.req("POST", "/api/power", {"action": "halt"})
    check("POST /api/power, action inconnue : 400", st == 400, str(st))
    check("Aucune extinction ni redémarrage demandé", not any(w in calls(T) for w in ("systemctl reboot", "systemctl poweroff")))


def test_robust(p, T):
    """Erreurs et demandes simultanées : toujours une réponse, aucun réglage perdu."""
    st, _, js, _ = p.req("POST", "/api/wifi", {"action": "radio", "on": 1, "minutes": [1]})
    check("POST /api/wifi, minutes qui n'est pas un nombre : réponse JSON d'erreur", st in (400, 409) and "error" in (js or {}),
          f"{st} {js}")
    before = kv(f"{T}/etc/default/audiopitx-emitter").get("VBAN_PORT")
    jobs = [("/api/config", {"VBAN_PORT": str(7000 + i)}) if i % 2 else ("/api/vban", {"enabled": 1}) for i in range(24)]
    with ThreadPoolExecutor(12) as ex:
        got = list(ex.map(lambda j: p.req("POST", j[0], j[1], timeout=30)[0], jobs))
    c = kv(f"{T}/etc/default/audiopitx-emitter")
    check("24 enregistrements à la fois : tous acceptés, fichier entier", got == [200] * 24 and c.get("VBAN_ENABLED") == "1"
          and c.get("VBAN_PORT", "").startswith("70"), f"{got} {c}")
    p.req("POST", "/api/config", {"VBAN_PORT": before or "6980"})
    # fichier de réglages remplacé par un dossier : erreur inattendue, rendue en JSON et non connexion coupée
    path = f"{T}/etc/default/audiopitx-emitter"
    os.rename(path, path + ".ok")
    os.makedirs(path + "/x")
    try:
        st, h, js, _ = p.req("POST", "/api/vban", {"enabled": 1})
        check("Enregistrement impossible : erreur 500 en JSON", st == 500 and "error" in (js or {}), f"{st} {js}")
        check("Erreur 500 : fin de connexion annoncée", h.get("connection") == "close", str(h))
    finally:
        shutil.rmtree(path)
        os.rename(path + ".ok", path)
    check("La page répond toujours ensuite", p.req("GET", "/api/config")[0] == 200)


def test_hosts(p):
    for host, ok in ((f"127.0.0.1:{p.port}", True), ("localhost", True), (f"[::1]:{p.port}", True),
                     (os.uname().nodename + ".local", True), ("alias-du-pi.lan", True), ("site-pirate.example", False),
                     ("127.0.0.1.site-pirate.example", False), ("", True)):
        st, _, _, _ = p.req("GET", "/api/config", headers={"Host": host} if host else {"Host": None})
        check(f"GET, Host « {host or '(absent)'} » : {'admis' if ok else 'refusé (421)'}", (st == 200) if ok else st == 421, str(st))
    st, _, _, _ = p.req("POST", "/api/eq", {"in_gain": 0}, headers={"Host": "site-pirate.example"})
    check("POST, Host étranger : 421", st == 421, str(st))
    st, _, _, _ = p.req("GET", "/", headers={"Host": "site-pirate.example"})
    check("GET /, Host étranger : 421", st == 421, str(st))
    st, _, _, _ = p.req("GET", "/api/auth", headers={"X-AudioPiTx-Host": "site-pirate.example"})
    check("GET /api/auth, page de plugin jointe par un nom étranger : 421", st == 421, str(st))
    st, _, _, _ = p.req("GET", "/api/eq", headers={"X-AudioPiTx-Token": "jeton-inventé"})
    check("Jeton de plugin inconnu : 403", st == 403, str(st))
    st, _, _, _ = p.req("POST", "/api/config", {"VBAN_PORT": "6980"}, headers={"X-AudioPiTx-Token": "jeton-inventé"})
    check("POST avec un jeton de plugin inconnu : 403", st == 403, str(st))


def basic(pw, user="admin"):
    return "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()


def test_password(T):
    """Ancien réglage (variable AUDIOPITX_WEB_PASSWORD) : repris sous forme d'empreinte, puis exigé partout."""
    p = Page(T, password="s3cret", auth_file=f"{T}/etc/default/auth-ancien")
    try:
        st, h, _, _ = p.req("GET", "/api/config")
        check("Mot de passe : sans identifiants, 401", st == 401 and "basic" in h.get("www-authenticate", "").lower())
        bad, good = basic("faux"), basic("s3cret")
        check("Mot de passe : juste, 200", p.req("GET", "/api/config", headers={"Authorization": good})[0] == 200)
        check("Mot de passe : faux, 401", p.req("GET", "/api/config", headers={"Authorization": bad})[0] == 401)
        check("Mot de passe : en-tête abîmé, 401", p.req("GET", "/api/config", headers={"Authorization": "Basic ???"})[0] == 401)
        check("Mot de passe : page refusée sans lui", p.req("GET", "/")[0] == 401)
        check("Mot de passe : POST refusé sans lui", p.req("POST", "/api/eq", {"in_gain": 0})[0] == 401)
        st = p.req("POST", "/api/eq", {"in_gain": 0}, headers={"Authorization": good, "X-AudioPiTx": None})[0]
        check("Mot de passe juste, sans X-AudioPiTx : 403", st == 403, str(st))
        st, _, js, _ = p.req("GET", "/api/auth", headers={"Authorization": good})
        check("GET /api/auth : signale le mot de passe", st == 200 and (js or {}).get("password") is True)
        st, _, js, _ = p.req("GET", "/api/status?log=0", headers={"Authorization": good})
        a = (js or {}).get("auth") or {}
        check("Statut : mot de passe repris de l'ancienne variable", a.get("mode") == "password" and a.get("legacy") is True, str(a))
        with open(p.auth_file, encoding="utf-8") as f:
            txt = f.read()
        mode = stat.S_IMODE(os.stat(p.auth_file).st_mode)
        check("Fichier du mot de passe : empreinte seule, lisible par son propriétaire seul",
              "s3cret" not in txt and "WEB_AUTH=pbkdf2_sha256$" in txt and mode == 0o600, f"{oct(mode)} {txt[-120:]}")
        # corps d'un POST refusé : jeté, pas pris pour la requête suivante de la même connexion
        c = http.client.HTTPConnection("127.0.0.1", p.port, timeout=5)
        got = []
        for _ in range(2):
            c.request("POST", "/api/eq", body=b'{"in_gain": 0}', headers={"X-AudioPiTx": "1"})
            r = c.getresponse()
            r.read()
            got.append(r.status)
        c.close()
        check("Mot de passe : deux POST refusés sur la même connexion, 401 à chaque fois", got == [401, 401], str(got))
        # 2 échecs déjà comptés (faux, abîmé ; rien pour les requêtes sans identifiants) : 3 de plus, puis 429
        for _ in range(3):
            p.req("GET", "/api/config", headers={"Authorization": basic("encore-faux")})
        st, h, _, _ = p.req("GET", "/api/config", headers={"Authorization": basic("toujours-faux")})
        check("Mot de passe : 429 après 5 échecs en une minute", st == 429 and h.get("retry-after", "").isdigit(), f"{st} {h}")
        check("Mot de passe : bon mot de passe déjà vérifié, encore admis", p.req("GET", "/api/config", headers={"Authorization": good})[0] == 200)
        st = p.req("GET", "/api/config", headers={"Authorization": basic("s3cret", "autre-nom")})[0]
        check("Mot de passe : bon mais pas encore vérifié, refusé pendant le blocage (429)", st == 429, str(st))
        # pages des plugins (vérification par 127.0.0.1) : la limite compte par visiteur, pas pour tous
        st = p.req("GET", "/api/config", headers={"Authorization": basic("s3cret", "autre-nom"),
                                                   "X-AudioPiTx-Client": "192.0.2.7"})[0]
        check("Mot de passe : un autre visiteur d'une page de plugin n'est pas bloqué", st == 200, str(st))
        st = p.req("GET", "/api/config", headers={"Authorization": basic("s3cret", "nom-3"),
                                                   "X-AudioPiTx-Client": "pas-une-adresse"})[0]
        check("Mot de passe : adresse de visiteur invalide, limite de la connexion gardée (429)", st == 429, str(st))
        # rafale d'essais envoyés à la fois : la limite tient aussi (5 calculés, plus un en cours au même instant)
        with ThreadPoolExecutor(20) as ex:
            codes = list(ex.map(lambda i: p.req("GET", "/api/config", timeout=30, headers={
                "Authorization": basic(f"rafale-{i}"), "X-AudioPiTx-Client": "192.0.2.8"})[0], range(20)))
        check("Mot de passe : rafale de 20 essais, 6 calculés au plus", 5 <= codes.count(401) <= 6 and codes.count(429) >= 14,
              str(codes))
    finally:
        p.stop()
        check("Page avec mot de passe : aucune erreur Python", "Traceback" not in p.output(), p.output()[-800:])


def test_password_choice(T):
    """Choix fait depuis la page : proposé, enregistré, changé, retiré."""
    p = Page(T, auth_file=f"{T}/etc/default/auth-choix")
    try:
        st, _, js, _ = p.req("GET", "/api/status?log=0")
        check("Choix du mot de passe : pas encore fait (unset), page ouverte", st == 200 and (js or {}).get("auth", {}).get("mode") == "unset")
        st, _, js, _ = p.req("POST", "/api/password", {"action": "set", "password": "court"})
        check("Choix du mot de passe : trop court, 400", st == 400, str(st))
        st, _, js, _ = p.req("POST", "/api/password", {"action": "set", "password": "ab\ncdefgh"})
        check("Choix du mot de passe : caractère de contrôle, 400", st == 400, str(st))
        st, _, js, _ = p.req("POST", "/api/password", {"action": "sesame"})
        check("Choix du mot de passe : action inconnue, 400", st == 400, str(st))
        st, _, js, _ = p.req("POST", "/api/password", {"action": "set", "password": "motdepasse-1"})
        check("Choix du mot de passe : enregistré", st == 200 and (js or {}).get("mode") == "password", f"{st} {js}")
        check("Choix du mot de passe : exigé aussitôt", p.req("GET", "/api/eq")[0] == 401)
        one, two = basic("motdepasse-1", "audiopitx"), basic("motdepasse-2", "audiopitx")
        check("Choix du mot de passe : admis", p.req("GET", "/api/eq", headers={"Authorization": one})[0] == 200)
        st = p.req("POST", "/api/password", {"action": "open"})[0]
        check("Choix du mot de passe : retrait refusé sans lui (401)", st == 401, str(st))
        st, _, js, _ = p.req("POST", "/api/password", {"action": "set", "password": "motdepasse-2"}, headers={"Authorization": one})
        check("Choix du mot de passe : changé", st == 200, str(st))
        check("Choix du mot de passe : l'ancien ne marche plus", p.req("GET", "/api/eq", headers={"Authorization": one})[0] == 401)
        check("Choix du mot de passe : le nouveau marche", p.req("GET", "/api/eq", headers={"Authorization": two})[0] == 200)
        st, _, js, _ = p.req("POST", "/api/password", {"action": "open"}, headers={"Authorization": two})
        check("Choix du mot de passe : page ouverte par choix (none)", st == 200 and (js or {}).get("mode") == "none", f"{st} {js}")
        check("Choix du mot de passe : page ouverte, sans identifiants", p.req("GET", "/api/eq")[0] == 200)
        with open(p.auth_file, encoding="utf-8") as f:
            check("Choix du mot de passe : « none » gardé", "WEB_AUTH=none" in f.read())
    finally:
        p.stop()
        check("Choix du mot de passe : aucune erreur Python", "Traceback" not in p.output(), p.output()[-800:])
    # Même fichier, page relancée : le choix est relu
    p = Page(T, auth_file=f"{T}/etc/default/auth-choix")
    try:
        st, _, js, _ = p.req("GET", "/api/status?log=0")
        check("Choix du mot de passe : relu au redémarrage de la page", st == 200 and (js or {}).get("auth", {}).get("mode") == "none")
    finally:
        p.stop()


def test_dropins(T):
    """install.sh : mot de passe d'un fichier de `systemctl edit` repris sous forme d'empreinte, ligne retirée."""
    sys.path.insert(0, os.path.join(ROOT, "web"))
    import audiopitx_auth as a
    d = os.path.join(T, "dropins")
    os.makedirs(d)
    with open(os.path.join(d, "override.conf"), "w", encoding="utf-8") as f:
        f.write('[Service]\nEnvironment="AUDIOPITX_WEB_PASSWORD=mon mot" AUDIOPITX_WEB_HOSTS=pi.lan\n'
                "Environment=AUTRE=1\n")
    a.PATH = os.path.join(T, "etc/default/auth-dropin")
    n = a.migrate_dropins(d)
    with open(os.path.join(d, "override.conf"), encoding="utf-8") as f:
        left = f.read()
    with open(a.PATH, encoding="utf-8") as f:
        stored = f.read().split("WEB_AUTH=", 1)[1].strip()
    check("Ancien réglage du service : ligne retirée, autres gardées", n == 1 and "PASSWORD" not in left and "AUTRE=1" in left
          and "Environment=AUDIOPITX_WEB_HOSTS=pi.lan" in left, left)
    check("Ancien réglage du service : empreinte du bon mot de passe", a.check_hash("mon mot", stored) and not a.check_hash("mon", stored))
    check("Ancien réglage du service : rien à faire la deuxième fois", a.migrate_dropins(d) == 0)


def test_chip(p, T):
    """Sons 8 bits de la sirène : un plugin « Sirène dub » en marche (état publié dans T/prun), activé dans le réglage en cours."""
    pid, run, live, chip = "siren", f"{T}/prun/audiopitx-plugin-siren", f"{T}/run/audiopitx/eq", f"{T}/run/audiopitx/chip"
    shutil.copytree(os.path.join(ROOT, "plugins", pid), f"{T}/opt/audiopitx-plugins/{pid}", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    os.makedirs(run, exist_ok=True)

    def publish(**data):
        with open(f"{run}/status.json", "w", encoding="utf-8") as f:
            json.dump({"t": time.time(), "text": "Prête", "ok": True, "items": [], "data": data}, f)

    def play(body):
        try:
            os.unlink(chip)
        except OSError:
            pass
        st, _, js, _ = p.req("POST", "/api/siren", body)
        return st, js or {}, os.path.exists(chip)

    publish(s2="Saut|wave=1,pitch=240,slide=19,seq=0,rate=14,len=260,hold=50", s3="Laser|wave=0,pitch=2400",
            s4="Un, nom = drôle|wave=99,pitch=nan,slide=-999,seq=x,rate=2,len=1e9,hold=5,inconnu=3")
    p.req("POST", "/api/eq", {"chp_level": -30, "chp_pitch": 500})
    check("Son 8 bits, plugin non activé : 409, rien de joué", play({"chip": 2})[::2] == (409, False))
    with open(live, encoding="utf-8") as f:
        txt = f.read().replace("SIR_ON=0", "SIR_ON=1")
    with open(live, "w", encoding="utf-8", newline="\n") as f:
        f.write(txt)
    time.sleep(2.5)                                          # l'écriture différée du réglage précédent est faite
    saved = kv(f"{T}/etc/default/audiopitx-eq")
    st, js, asked = play({"chip": 2})
    now = kv(live)
    check("Son 8 bits mémorisé : 200, réglages renvoyés", st == 200 and js.get("chp_pitch") == 240 and js.get("chp_sel") == 2, f"{st} {js}")
    check("Son 8 bits mémorisé : écrit pour le moteur, demande faite", asked and float(now.get("CHP_PITCH", 0)) == 240 and now.get("CHP_WAVE") == "1", str(now)[-300:])
    check("Son 8 bits mémorisé : niveau commun gardé", float(now.get("CHP_LEVEL", 0)) == -30)
    with open(chip) as f:
        at = f.read()
    check("Son 8 bits : instant de la demande", abs(time.monotonic_ns() - int(at)) < 5e9, at)
    st, js, asked = play({"chip": 0})
    check("Son 8 bits en cours : 200, joué sans changement", st == 200 and asked and js.get("chp_pitch") == 240 and js.get("chp_sel") == 2, f"{st} {js}")
    st, js, asked = play({"chip": 4})
    check("Son 8 bits aux valeurs abîmées : ramenées aux bornes ou par défaut", st == 200 and js.get("chp_wave") == 5 and js.get("chp_pitch") == 880
          and js.get("chp_slide") == -48 and js.get("chp_seq") == 1 and js.get("chp_len") == 3000, f"{st} {js}")
    check("Son 8 bits incomplet ou absent : 409, rien de joué", play({"chip": 3})[::2] == (409, False) and play({"chip": 7})[::2] == (409, False))
    check("Son 8 bits, numéro invalide : 400, rien de joué", all(play({"chip": n})[::2] == (400, False) for n in (-1, 9, "2", 1.5, True, None, [1])))
    def ask():
        with open(chip) as f:
            return [int(x) for x in f.read().split()]
    held = lambda: p.req("GET", "/api/siren")[2].get("chip")                              # noqa: E731
    st, js, _ = play({"chip": 2, "mode": "latch"})
    a = ask()
    check("Son 8 bits maintenu : 10 min au plus, réglages renvoyés", st == 200 and js.get("chp_sel") == 2 and len(a) == 2
          and a[1] - a[0] == 600 * 10**9 and held() is True, f"{st} {js} {a}")
    p.req("POST", "/api/siren", {"gate": 0})
    check("Sirène arrêtée : le son 8 bits maintenu continue", held() is True and len(ask()) == 2)
    p.req("POST", "/api/siren", {"chip": 0, "mode": "toggle"})
    check("Son 8 bits maintenu : le second appui l'arrête", ask() == [0] and held() is False)
    p.req("POST", "/api/siren", {"chip": 0, "mode": "toggle"})
    check("Son 8 bits : le premier appui le maintient", len(ask()) == 2 and held() is True)
    p.req("POST", "/api/siren", {"chip": 0})
    check("Son 8 bits joué une fois : plus maintenu", len(ask()) == 1 and held() is False)
    p.req("POST", "/api/siren", {"chip": 2, "mode": "latch"})
    st, _, js, _ = p.req("POST", "/api/siren", {"chip": 0, "mode": "stop"})
    check("Son 8 bits maintenu : arrêt", st == 200 and ask() == [0] and held() is False, f"{st} {js}")
    pad = lambda n: (p.req("POST", "/api/siren", {"chip": n, "mode": "pad"}), ask())[1]     # noqa: E731
    check("Touche, rien de maintenu : joué une fois", len(pad(2)) == 1 and held() is False)
    p.req("POST", "/api/siren", {"chip": 2, "mode": "latch"})
    check("Touche d'un autre son pendant le maintien : prend sa place", len(pad(4)) == 2 and held() is True)
    check("Touche du son maintenu : arrêt", pad(4) == [0] and held() is False)
    check("Son 8 bits, mode invalide : 400, rien de joué", all(play({"chip": 0, "mode": m})[::2] == (400, False) for m in ("hold", 1, None, [], {})))
    time.sleep(2.5)
    check("Sons 8 bits joués : rien écrit sur la carte SD", kv(f"{T}/etc/default/audiopitx-eq") == saved)
    st, _, js, _ = p.req("POST", "/api/siren", {"gate": 1})
    check("Sirène : toujours déclenchée comme avant", st == 200 and js.get("gate") is True, f"{st} {js}")
    p.req("POST", "/api/siren", {"gate": 0})


def web_version():
    with open(WEB, encoding="utf-8") as f:
        for line in f:
            if line.startswith("VERSION = "):
                return line.split('"')[1]
    return None


def main():
    if not sys.platform.startswith("linux"):
        sys.exit("Linux seulement (GitHub Actions, un Pi ou un PC Linux)")
    if os.geteuid() == 0:
        sys.exit("À lancer sans droits root : la page ne doit rien pouvoir changer au système")
    T = make_tree()
    p = Page(T, hosts="alias-du-pi.lan")
    try:
        test_get(p)
        test_post(p, T)
        test_hosts(p)
        check("La page tourne toujours après tous les essais", p.alive())
    finally:
        p.stop()
    out = p.output()
    check("Aucune erreur Python dans le journal de la page", "Traceback" not in out, out[-1500:])
    p = Page(T, auth_file=f"{T}/etc/default/auth-robuste")
    try:
        test_robust(p, T)
        check("Une seule erreur Python au journal, celle provoquée", p.output().count("Traceback") <= 2, p.output()[-1500:])
    finally:
        p.stop()
    test_password(T)
    test_password_choice(T)
    test_dropins(T)
    p = Page(T, auth_file=f"{T}/etc/default/auth-chip", extra_env={"AUDIOPITX_PLUGIN_RUN": f"{T}/prun"})
    try:
        test_chip(p, T)
        check("Sons 8 bits : aucune erreur Python au journal", "Traceback" not in p.output(), p.output()[-1500:])
    finally:
        p.stop()
    if VERBOSE:
        print("Commandes système demandées (leurres) :\n  " + "\n  ".join(sorted(set(calls(T).split("\n")) - {""})))
    shutil.rmtree(T, ignore_errors=True)
    print("Tests de l'API :", "tout est bon" if not FAILS else f"{FAILS} échec(s)")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
