#!/usr/bin/env python3
"""La vie d'un Pi, rejouée pour de vrai sur une machine jetable (GitHub Actions) : vrai systemd, vrai install.sh, vrais
services avec leur bac à sable. Seuls le dossier de démarrage du Pi et la carte son sont faux.

1. la dernière version publiée est installée, des réglages sont faits depuis la page ;
2. cette version-ci est installée par-dessus : réglages gardés, page et services en marche ;
3. AirPlay est activé depuis la page ; un récepteur d'essai est trouvé par mDNS, le son arrive ;
4. le service est tué net, puis figé : systemd le relance, la lecture reprend ; la boîte noire le raconte ;
5. retour à la version publiée depuis la page, flux AirPlay en marche ; puis nouveau départ vers cette version-ci.

Installe AudioPiTx sur la machine : refusé ailleurs que sur GitHub Actions, sauf avec --machine-jetable.
Usage : sudo -E python3 tools/test_machine.py [--avant v0.9.2]"""
import http.client, json, os, re, shutil, socket, struct, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ARGS = sys.argv[1:]
if os.geteuid() or not (os.environ.get("GITHUB_ACTIONS") or "--machine-jetable" in ARGS) or os.path.exists("/proc/device-tree/model"):
    sys.exit("Installe AudioPiTx sur la machine : en root, sur GitHub Actions ou avec --machine-jetable, jamais sur un Pi")
OLD = ARGS[ARGS.index("--avant") + 1] if "--avant" in ARGS else "v0.9.2"
sys.path[:0] = [HERE, os.path.join(ROOT, "engine")]
sys.argv = sys.argv[:1]                                     # les modules d'essai lisent aussi les options
import test_airplay  # noqa: E402

FAILS = []
AP = "audiopitx-airplay"
# Faux moteur audio, lancé par le vrai service à la place du programme qui lit la carte son : install.sh le relance comme
# le vrai, et le contrôle après chaque installation entend du son
ENGINE_DIR = "/opt/essai"
ENGINE = f"""import os, sys, time
sys.path[:0] = ["{ENGINE_DIR}/tools", "{ENGINE_DIR}/engine"]
import test_services
os.makedirs("/run/audiopitx", exist_ok=True)
test_services.Engine("/run/audiopitx", "/dev/shm").start(96000)
while True:
    time.sleep(60)
"""
SAVED = "/var/lib/private/audiopitx-airplay/devices.json"


def check(name, ok, detail=""):
    print(f"{name:<86} {'OK' if ok else 'ÉCHEC  ' + str(detail)[-3000:]}", flush=True)
    if not ok:
        FAILS.append(name)
    return ok


def wait_for(pred, timeout, every=0.5):
    end = time.monotonic() + timeout
    while True:
        try:
            r = pred()
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            r = None
        if r or time.monotonic() > end:
            return r
        time.sleep(every)


def sh(*cmd, **k):
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace", **k)


def unit(name, prop):
    return sh("systemctl", "show", "-p", prop, "--value", name).stdout.strip()


def journal(name, n=40):
    return sh("journalctl", "-u", name, "-n", str(n), "--no-pager", "-o", "cat").stdout


def api(method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", 80, timeout=30)
    try:
        c.request(method, path, json.dumps(body) if body is not None else None,
                  {"X-AudioPiTx": "1", "Content-Type": "application/json"} if method == "POST" else {})
        r = c.getresponse()
        data = r.read()
        return r.status, json.loads(data) if "json" in r.getheader("Content-Type", "") else data
    finally:
        c.close()


def status():
    return api("GET", "/api/status")[1]


def install(root, name):
    t = time.monotonic()
    r = sh("bash", "install.sh", cwd=root, env={**os.environ, "DEBIAN_FRONTEND": "noninteractive"})
    check(f"{name} : install.sh va au bout ({time.monotonic() - t:.0f} s)", r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:])
    return r.stdout


def source_version(root):
    with open(os.path.join(root, "web", "audiopitx_web.py"), encoding="utf-8") as f:
        return re.search(r'^VERSION = "([^"]+)"', f.read(), re.M).group(1)


def my_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]


def announce(name, port, ip):
    """Répond aux recherches mDNS, comme l'appareil."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    s.bind(("224.0.0.251", 5353))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton("224.0.0.251") + socket.inet_aton(ip))
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    out.bind((ip, 0))

    def loop():
        while True:
            q, addr = s.recvfrom(9000)
            if not struct.unpack(">H", q[2:4])[0] & 0x8000 and b"_raop" in q:
                out.sendto(test_airplay.mdns_answer(None, name.encode(), port), addr)
    threading.Thread(target=loop, daemon=True).start()


def fake_engine():
    shutil.copytree(ROOT, ENGINE_DIR, ignore=shutil.ignore_patterns(".git"), dirs_exist_ok=True)
    with open(f"{ENGINE_DIR}/moteur.py", "w", encoding="utf-8") as f:
        f.write(ENGINE)
    drop = "/etc/systemd/system/audiopitx-engine.service.d"
    os.makedirs(drop, exist_ok=True)
    with open(f"{drop}/essai.conf", "w", encoding="utf-8") as f:
        f.write(f"[Service]\nExecStart=\nExecStart=/usr/bin/python3 {ENGINE_DIR}/moteur.py\nWatchdogSec=0\n")


def main():
    os.makedirs("/boot/firmware/overlays", exist_ok=True)
    with open("/boot/firmware/config.txt", "w") as f:
        f.write("dtparam=audio=on\n")
    old_dir = "/tmp/avant"
    check(f"sources de la {OLD}", sh("git", "-C", ROOT, "worktree", "add", "-f", old_dir, OLD).returncode == 0)
    old, new = source_version(old_dir), source_version(ROOT)

    fake_engine()
    # heure juste, comme systemd-timesyncd le dit sur un Pi : sans ce repère, la boîte noire attend 5 min après l'allumage
    os.makedirs("/run/systemd/timesync", exist_ok=True)
    open("/run/systemd/timesync/synchronized", "w").close()

    # ---- 1. version publiée, réglages
    install(old_dir, OLD)
    check(f"{OLD} : page en marche", wait_for(lambda: status()["version"] == old, 30), journal("audiopitx-web"))
    st, r = api("POST", "/api/dlna", {"DLNA_ENABLED": "1", "DLNA_NAME": "Salon d'essai", "DLNA_SERVER": "1", "DLNA_PROFILE": "wav",
                                     "DLNA_LENGTH": "none"})
    check(f"{OLD} : DLNA activé depuis la page", st == 200 and wait_for(lambda: status()["dlna"]["status"]["name"] == "Salon d'essai", 20), r)
    api("POST", "/api/eq", {"in_gain": -3})

    # ---- 2. mise à jour
    out = install(ROOT, "mise à jour")
    check("mise à jour : pas de redémarrage demandé", "Pas besoin de redémarrer" in out, out[-600:])
    check("mise à jour : nouvelle page en marche", wait_for(lambda: status()["version"] == new, 30), journal("audiopitx-web"))
    s = status()
    check("mise à jour : réglages gardés", s["dlna"]["conf"]["DLNA_NAME"] == "Salon d'essai" and api("GET", "/api/eq")[1]["in_gain"] == -3, s["dlna"])
    check("mise à jour : DLNA en marche", wait_for(lambda: status()["dlna"]["status"], 20), journal("audiopitx-dlna"))
    check("AirPlay : installé, arrêté par défaut", s["airplay"]["installed"] and s["airplay"]["service"] != "active", s["airplay"])
    # paquets Python des plugins : service passager de systemd, impossible à essayer dans un conteneur
    r = sh(sys.executable, os.path.join(HERE, "test_securite.py"))
    check("sécurité, avec un vrai systemd", r.returncode == 0, "\n".join(x for x in r.stdout.splitlines() if not x.startswith("OK")) + r.stderr[-2000:])
    page = api("GET", "/")[1]
    check("page rassemblée par install.sh", b"Flux <em>AirPlay</em>" in page and b"inclure :" not in page, page[:300])

    check("boîte noire : premier relevé fait", wait_for(lambda: os.path.exists("/run/audiopitx/events-run.json"), 20), journal("audiopitx-web"))

    # ---- 3. AirPlay, avec le faux moteur audio (pas de carte son ici)
    check("faux moteur en marche", unit("audiopitx-engine", "ActiveState") == "active" and os.path.exists("/run/audiopitx/audio"),
          journal("audiopitx-engine"))
    ip = my_ip()
    rx = test_airplay.Receiver(host=ip)
    announce("AABBCCDDEEFF@Enceinte d'essai", rx.port, ip)
    st, r = api("POST", "/api/airplay", {"AIRPLAY_ENABLED": "1", "AIRPLAY_NAME": "Essai", "AIRPLAY_DELAY": "2000"})
    check("AirPlay : activé depuis la page", st == 200 and wait_for(lambda: status()["airplay"]["status"], 20), (r, journal(AP)))

    def dev():
        return next((d for d in status()["airplay"]["status"]["devices"] if d["id"] == "AABBCCDDEEFF"), None)
    check("AirPlay : appareil trouvé par mDNS", wait_for(dev, 20), (status()["airplay"], journal(AP)))
    st, r = api("POST", "/api/airplay/cmd", {"action": "play", "id": "AABBCCDDEEFF"})
    check("AirPlay : lecture depuis la page", st == 200 and wait_for(lambda: dev()["state"] == "playing", 15), (r, dev(), journal(AP)))
    time.sleep(5)
    _, pcm, holes = rx.pcm()
    check("AirPlay : son converti par ffmpeg dans le bac à sable, sans trou", len(pcm) > 3 * 176400 and not holes and max(pcm[-176400:]) > 0,
          (len(pcm), holes, journal(AP)))
    s = status()
    flow = next(f for f in s["health"]["flows"] if f["id"] == "airplay")
    check("Santé : AirPlay sans incident", flow["state"] == "ok", flow)
    me = unit(AP, "MainPID")
    with open(f"/proc/{me}/status") as f:
        uid = re.search(r"^Uid:\s+(\d+)", f.read(), re.M).group(1)
    check("AirPlay : sans droits d'administration", uid != "0", uid)
    ticks = sum(map(int, open(f"/proc/{me}/stat").read().rsplit(") ", 1)[1].split()[11:13]))
    time.sleep(10)
    ticks = sum(map(int, open(f"/proc/{me}/stat").read().rsplit(") ", 1)[1].split()[11:13])) - ticks
    print(f"AirPlay : {ticks * 100 / os.sysconf('SC_CLK_TCK') / 10:.1f} % d'un cœur pour le service (sans ffmpeg), "
          f"mémoire {int(unit(AP, 'MemoryCurrent') or 0) / 1e6:.0f} Mo avec ffmpeg", flush=True)

    # ---- 4. service tué net au bout de 3 h de lecture, puis figé
    with open(SAVED, encoding="utf-8") as f:
        saved = json.load(f)
    for v in saved.values():
        v["t"] -= 3 * 3600
    with open(SAVED, "w", encoding="utf-8") as f:
        json.dump(saved, f)
    n = rx.sessions
    sh("systemctl", "kill", "-s", "KILL", AP)
    check("AirPlay tué net : relancé, lecture reprise toute seule", wait_for(lambda: rx.sessions > n and dev()["state"] == "playing", 40),
          (rx.sessions, journal(AP)))
    os.makedirs(f"/run/systemd/system/{AP}.service.d", exist_ok=True)
    with open(f"/run/systemd/system/{AP}.service.d/essai.conf", "w") as f:
        f.write("[Service]\nWatchdogSec=8\n")
    sh("systemctl", "daemon-reload")
    sh("systemctl", "restart", AP)
    check("AirPlay relancé par l'utilisateur : lecture reprise", wait_for(lambda: dev()["state"] == "playing", 30), journal(AP))
    n, runs = rx.sessions, int(unit(AP, "NRestarts") or 0)
    sh("systemctl", "kill", "-s", "STOP", "--kill-whom=main", AP)
    check("AirPlay figé : relancé par le chien de garde, lecture reprise", wait_for(lambda: rx.sessions > n and dev()["state"] == "playing", 60),
          (rx.sessions, journal(AP)))
    check("AirPlay figé : une seule relance", int(unit(AP, "NRestarts") or 0) == runs + 1, unit(AP, "NRestarts"))
    sh("systemctl", "kill", "-s", "KILL", "audiopitx-dlna")
    check("DLNA tué net : relancé", wait_for(lambda: unit("audiopitx-dlna", "ActiveState") == "active" and status()["dlna"]["status"], 30),
          journal("audiopitx-dlna"))
    check("DLNA : dernier signe de vie gardé hors de la carte SD", os.path.exists("/run/audiopitx-dlna/audiopitx-dlna.alive"),
          sh("ls", "-la", "/run/audiopitx-dlna/", "/run/private").stdout)
    ev = wait_for(lambda: [e for e in api("GET", "/api/events")[1]["events"] if e.get("unit") == AP], 100, 3)
    check("boîte noire : relance d'AirPlay racontée", bool(ev), api("GET", "/api/events")[1])
    print("boîte noire :", [(e.get("name"), e.get("n"), e.get("why")) for e in api("GET", "/api/events")[1]["events"]][:4])
    t = time.monotonic()
    sh("systemctl", "stop", AP)
    check("AirPlay : arrêt propre et rapide", time.monotonic() - t < 8 and unit(AP, "Result") == "success" and rx.calls[-1][0] == "TEARDOWN",
          (time.monotonic() - t, unit(AP, "Result"), rx.calls[-1][:1]))
    sh("systemctl", "start", AP)
    wait_for(lambda: dev()["state"] == "playing", 30)

    # ---- 5. retour à la version publiée, puis de nouveau celle-ci
    def back(want, name):
        st, r = api("POST", "/api/update", {"action": "rollback"})

        def state():
            return api("GET", "/api/update")[1].get("job") or {}

        def done():
            j = state()
            return j if j.get("state") in ("ok", "error") else None
        time.sleep(3)
        j = wait_for(done, 420, 3) or state()                # version refusée, puis celle d'avant remise : jusqu'à 6 min
        check(f"{name} : accepté et gardé", st == 200 and j.get("state") == "ok",
              f"{st} {j.get('state')} {j.get('step')} {j.get('error')}\n{str(j.get('log'))[-2500:]}")
        check(f"{name} : page {want} en marche", wait_for(lambda: status()["version"] == want, 30), status().get("version"))
    back(old, f"retour à la {OLD}, AirPlay en marche")
    check("AirPlay inconnu de cette version : arrêté", unit(AP, "ActiveState") in ("inactive", "failed"), unit(AP, "ActiveState"))
    check("réglages toujours là", status()["dlna"]["conf"]["DLNA_NAME"] == "Salon d'essai")
    back(new, "retour vers cette version-ci")
    check("AirPlay remis en marche, comme avant", wait_for(lambda: status()["airplay"]["service"] == "active", 30), status().get("airplay"))

    for u in ("audiopitx-web", AP, "audiopitx-dlna"):
        log = sh("journalctl", "-u", u, "--no-pager", "-o", "cat").stdout
        check(f"{u} : aucune erreur Python au journal", "Traceback" not in log, log[max(0, log.find("Traceback") - 300):][:2500])
    r = sh("systemd-analyze", "security", "--no-pager").stdout
    print("\n".join(x for x in r.splitlines() if "audiopitx" in x))
    print("Machine : " + (f"{len(FAILS)} défaut(s)" if FAILS else "tout est bon"), flush=True)
    os._exit(bool(FAILS))


main()
