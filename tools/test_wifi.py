#!/usr/bin/env python3
"""Wi-Fi sans matériel : recherche pendant que le point d'accès est ouvert (sortie de « iw scan »), et point d'accès
rouvert tout de suite après une connexion ratée. À lancer : python3 tools/test_wifi.py"""
import atexit, os, shutil, subprocess, sys, tempfile, time

T = tempfile.mkdtemp(prefix="audiopitx-wifi-")
atexit.register(shutil.rmtree, T, True)
os.environ["AUDIOPITX_RUN"] = os.path.join(T, "run")
os.environ["AUDIOPITX_WIFI_CONF"] = os.path.join(T, "audiopitx-wifi")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web"))
import audiopitx_wifi as w

BAD = 0


def check(name, ok, detail=""):
    global BAD
    BAD += not ok
    print(("OK     " if ok else "ÉCHEC  ") + name + ("" if ok else f" : {detail}"))


def bss(mac, ssid, sig, chan, extra="", cap="ESS Privacy"):
    return (f"BSS {mac}(on wlan0)\n\tcapability: {cap} (0x0431)\n\tsignal: {sig} dBm\n\tSSID: {ssid}\n"
            f"\tDS Parameter set: channel {chan}\n{extra}")


RSN = "\tRSN:\t * Version: 1\n\t\t * Authentication suites: %s\n"
SCAN = (bss("aa:00:00:00:00:01", "Maison", "-77.00", 1, RSN % "PSK")
        + bss("aa:00:00:00:00:02", "Maison", "-55.00", 6, RSN % "PSK SAE")
        + bss("aa:00:00:00:00:03", "Caf\\xc3\\xa9: 2", "-60.00", 11, cap="ESS")
        + bss("aa:00:00:00:00:04", "", "-40.00", 6, RSN % "SAE")
        + bss("aa:00:00:00:00:05", "\\x00\\x00", "-40.00", 6, RSN % "SAE")
        + bss("aa:00:00:00:00:06", "AudioPiTx-TEST", "-30.00", 1, RSN % "PSK"))
nets = w.parse_iw(SCAN, "AudioPiTx-TEST")
check("noms : doublons réunis, accents décodés, masqués et point d'accès du Pi écartés",
      [n["ssid"] for n in nets] == ["Maison", "Café: 2"], nets)
check("borne la plus forte gardée, canal et sécurité lus",
      nets[0] == {"ssid": "Maison", "signal": 82, "security": "WPA2 WPA3", "channel": "6"}, nets[0])
check("réseau ouvert : sécurité vide", nets[1]["security"] == "", nets[1])
check("sortie vide : aucun réseau", w.parse_iw("") == [])

# douze réseaux connus : tous lus, en deux appels de nmcli quel que soit leur nombre
real_nmcli, n_calls = w.nmcli, []
SSIDS = [f"Réseau {i:02}" for i in range(1, 11)] + ["Box: 5 GHz", "a\\b"]


def nm_twelve(*a, **k):
    n_calls.append(a)
    if "NAME,UUID,TYPE,AUTOCONNECT,AUTOCONNECT-PRIORITY,ACTIVE" in a:
        rows = [f"p{i}:u{i}:802-11-wireless:yes:0:{'yes' if i == 3 else 'no'}" for i in range(12)]
        return 0, "\n".join(rows + [f"{w.AP_CON}:uap:802-11-wireless:no:0:no", "eth:e:802-3-ethernet:yes:0:yes"]) + "\n", ""
    fields = a[a.index("-f") + 1].split(",")[1:]
    val = lambda i, f: {"ssid": SSIDS[i], "mode": "infrastructure", "hidden": "yes" if i == 5 else "no",
                        "powersave": "disable", "psk": f"cle:{i}\\x"}[f.split(".")[1]]
    ids = [u for u in a[a.index("show") + 1:] if u != "u7"]               # u7 : effacé entre les deux appels
    return 10, "\n\n".join("\n".join([f"connection.uuid:{u}"] + [f"{f}:{val(int(u[1:]), f)}" for f in fields])
                           for u in ids) + "\n", "Error: u7 - no such connection profile."


w.nmcli = nm_twelve
kn = w.known_networks()
check("douze réseaux connus lus en deux appels, noms avec « : » et « \\ » compris",
      len(kn) == 12 and len(n_calls) == 2 and set(SSIDS) - {n["ssid"] for n in kn} == {SSIDS[7]}, (len(n_calls), kn))
check("réseau actif en tête, réseau masqué reconnu",
      kn[0]["ssid"] == SSIDS[3] and [n["ssid"] for n in kn if n["hidden"]] == [SSIDS[5]], kn)
check("mots de passe des douze réseaux (sauvegarde)",
      sum(n["psk"].startswith("cle:") and n["psk"].endswith("\\x") for n in w.network_secrets()) == 11)
w.nmcli = real_nmcli

calls = []
w.wifi_device = lambda: "wlan0"
w.ap_active = lambda *a, **k: True
w.time.sleep = lambda s: None
w.read_conf = lambda: {"WIFI_AP_SSID": "AudioPiTx-TEST", "WIFI_AP_ENABLED": "1", "WIFI_AP_DELAY": "120", "WIFI_ENABLED": "1"}
answers = [(240, "", "command failed: Device or resource busy (-16)"), (0, SCAN, "")]
w.run = lambda *c, **k: (calls.append(c), answers.pop(0))[1]
check("point d'accès ouvert : recherche par iw, carte occupée retentée",
      len(w.scan()) == 2 and [c[0] for c in calls] == ["iw", "iw"], calls)

# connexion ratée depuis le point d'accès
sent = []
w.known_networks = lambda: []
w.nmcli = lambda *a, **k: (4, "", "Secrets were required, but not provided")
real_request, w.request = w.request, sent.append
w._connect("x", "Maison", "wlan0")
check("connexion ratée depuis le point d'accès : réouverture demandée", sent == ["hold", "release_ap"], sent)
sent.clear()
w.nmcli = lambda *a, **k: (0, "", "")
w._connect("x", "Maison", "wlan0")
check("connexion réussie : point d'accès non rouvert", sent == ["hold", "release"], sent)

# faute de frappe dans la clé du réseau en cours : l'ancienne clé est remise avant le retour à ce réseau
mods = []
def nm_key(*a, **k):
    if a[:2] == ("connection", "modify"):
        mods.append(a[2:])
        return 0, "", ""
    if "show" in a:
        return 0, "connection.uuid:u-maison\n802-11-wireless-security.psk:bonneclef\n", ""
    if "up" in a:
        return (4, "", "Secrets were required, but not provided") if not any("bonneclef" in m for m in mods[1:]) else (0, "", "")
    return 0, "", ""
w.nmcli, w.known_networks = nm_key, lambda: [{"ssid": "Maison", "uuid": "u-maison", "active": True, "autoconnect": True, "hidden": False}]
real_wd, w.wifi_device = w.wifi_device, lambda: "wlan0"
real_th = w.threading.Thread
class Sync:
    def __init__(self, target, args, daemon):
        self.run = lambda: target(*args)
    def start(self):
        self.run()
w.threading.Thread = Sync
w.JOB.clear()
w.save_network("Maison", "fauteclef", connect=True)
check("clé du réseau en cours mal tapée : ancienne clé remise, réseau retrouvé",
      mods and mods[-1] == ("u-maison", "wifi-sec.psk", "bonneclef") and "ancienne clé remise" in w.JOB["msg"], (mods, dict(w.JOB)))
mods.clear()
w.JOB.clear()
w.save_network("Maison", "bonneclef", connect=True)
check("clé inchangée : rien à remettre", len(mods) == 1, mods)
w.threading.Thread, w.wifi_device, w.known_networks = real_th, real_wd, lambda: []
sent.clear()

w.nmcli = lambda *a, **k: (10, "", "Error: Connection activation failed: The Wi-Fi network could not be found\nHint: x")
w._connect("x", "Maison", "wlan0")
check("réseau absent : message clair", "introuvable" in w.JOB["msg"] and "Hint" not in w.JOB["msg"], w.JOB)

# deux réseaux aux noms proches (même nom de profil) : chacun gardé, et connexion par l'UUID du bon
profiles, started = [], []


def fake_nmcli(*a, **k):
    if a[:2] == ("connection", "add"):
        profiles.append({"name": a[a.index("con-name") + 1], "ssid": a[a.index("ssid") + 1],
                         "uuid": f"uuid-{len(profiles)}", "active": False, "autoconnect": True, "hidden": False})
    return 0, "", ""


class Now:                                       # le fil de connexion, lancé tout de suite et noté
    def __init__(self, target, args, daemon):
        self.args = args

    def start(self):
        started.append(self.args[0])
        if len(started) < 2:
            w._job(state="ok", ssid=self.args[1], msg="")


w.nmcli, w.known_networks, real_thread, w.threading.Thread = fake_nmcli, lambda: profiles, w.threading.Thread, Now
w.save_network("Café 1", "motdepasse1")
w.save_network("Caf_ 1", "motdepasse2", connect=True)
w.save_network("Café 1", "motdepasse3", connect=True)
try:
    w.connect("uuid-1")
    busy = False
except RuntimeError:
    busy = True
check("seconde connexion refusée pendant la première", busy and len(started) == 2, started)
w.threading.Thread = real_thread
check("plusieurs réseaux gardés, noms proches compris", [p["ssid"] for p in profiles] == ["Café 1", "Caf_ 1"], profiles)
check("connexion au bon réseau", started == ["uuid-1", "uuid-0"], started)

# réseaux connus retentés : déjà rejoint par NetworkManager, pas de nouvelle connexion
ups = []
w.nmcli = lambda *a, **k: (ups.append(a) if "up" in a else None, (0, "", ""))[1]
w.device_states = lambda: {"wlan0": ("wifi", "connected", profiles[0]["name"])}
d = w.Watchdog()
d.try_known("wlan0")
check("réseaux retentés : liaison déjà établie gardée", not ups and d.offline_since is None, ups)

# essai des réseaux connus : visibles par signal décroissant, masqué en dernier, absent ignoré
nets = [{"name": s, "uuid": s, "ssid": s, "autoconnect": True, "priority": 0, "active": False, "hidden": s == "masqué"}
        for s in ("masqué", "faible", "absent", "fort")]
w.known_networks, tried = lambda: list(nets), []
w.device_states = lambda: {"wlan0": ("wifi", "disconnected", "")}


def nm_order(*a, **k):
    if "SSID,SIGNAL" in a:
        return 0, "faible:20\nfort:80\nfort:35\n", ""
    if "up" in a and w.AP_CON not in a:
        tried.append(a[a.index("up") + 1])
        return 4, "", "non"
    return 0, "", ""


w.nmcli, d = nm_order, w.Watchdog()
d.ap_up = lambda dev, r: tried.append("AP")
d.try_known("wlan0")
check("ordre des essais : fort, faible, masqué, puis point d'accès", tried == ["fort", "faible", "masqué", "AP"], tried)

w.request = real_request
w.ap_active = lambda *a, **k: False
w.radio_on = lambda: True
w.ap_clients = lambda dev: 0
for eth, reason in ((False, "secours"), (True, "manuel")):
    w.device_states = lambda: {"eth0": ("ethernet", "connected" if eth else "unavailable", ""),
                               "wlan0": ("wifi", "disconnected", "")}
    d, ups = w.Watchdog(), []
    d.hold = w.time.monotonic() + 60
    d.ap_up = lambda dev, r: ups.append(r)
    w.request("release_ap")
    d.step("wlan0")
    check(f"service : point d'accès rouvert tout de suite ({reason})", ups == [reason] and not d.hold, ups)

w.device_states = lambda: {"wlan0": ("wifi", "disconnected", "")}
d, ups = w.Watchdog(), []
d.ap_up = lambda dev, r: ups.append(r)
d.offline_since = w.time.monotonic() - 1000
w.request("hold")
d.step("wlan0")
held = not ups
d.hold = w.time.monotonic() - 1                              # « release » jamais venu : page arrêtée entre-temps
d.step("wlan0")
check("surveillance suspendue pendant une connexion, reprise seule ensuite", held and ups == ["secours"], (held, ups))

# Wi-Fi réglé sur Arrêt et plus d'Ethernet : rallumé en secours au bout de 3 min, point d'accès si aucun réseau connu
# ne répond, recoupé au retour de l'Ethernet (défaut vu par l'utilisateur : le Pi restait injoignable)
real_conf, real_radio_on, real_nm = w.read_conf, w.radio_on, w.nmcli
CONF_R = {"WIFI_AP_SSID": "AudioPiTx-TEST", "WIFI_AP_ENABLED": "1", "WIFI_AP_DELAY": "120", "WIFI_ENABLED": "0"}
RADIO, ETH, WL, NM = [False], ["unavailable"], [("wifi", "unavailable", "")], []
w.read_conf = lambda: dict(CONF_R)
w.radio_on = lambda: RADIO[0]
w.device_states = lambda: {"eth0": ("ethernet", ETH[0], ""), "wlan0": WL[0]}
def nm_radio(*a, **k):
    NM.append(a)
    if a[:2] == ("radio", "wifi") and len(a) > 2:
        RADIO[0] = a[2] == "on"
        WL[0] = ("wifi", "disconnected" if RADIO[0] else "unavailable", "")
    return 0, "", ""
w.nmcli = nm_radio
d, ups, downs = w.Watchdog(), [], []
def up_r(dev, r):
    ups.append(r)
    d.ap_since, d.ap_reason, d.last_retry = w.time.monotonic(), r, w.time.monotonic()
def down_r(why):
    downs.append(why)
    d.ap_since = d.ap_reason = None
d.ap_up, d.ap_down = up_r, down_r
w.ap_active = lambda *a, **k: bool(d.ap_since)
d.step("wlan0")
d.no_eth_since -= w.RESCUE_S - 20
d.step("wlan0")
check("Wi-Fi sur Arrêt, sans Ethernet depuis moins de 3 min : toujours coupé", not RADIO[0] and not d.rescue and not ups, (RADIO, ups))
d.no_eth_since -= 30
d.step("wlan0")
check("Wi-Fi sur Arrêt, sans Ethernet depuis 3 min : rallumé en secours, réglage inchangé",
      RADIO[0] and d.rescue and CONF_R["WIFI_ENABLED"] == "0" and not ups, (RADIO, d.rescue, ups))
d.step("wlan0")
check("… point d'accès pas encore ouvert : les réseaux connus d'abord", not ups, ups)
d.offline_since -= w.RESCUE_JOIN_S + 1
d.step("wlan0")
check("… aucun réseau connu n'a répondu : point d'accès de secours ouvert", ups == ["secours"] and RADIO[0], ups)
ETH[0] = "connecting (getting IP configuration)"             # câble rebranché, pas encore d'adresse
d.step("wlan0")
check("… câble Ethernet sans adresse : le secours reste", RADIO[0] and d.rescue and not downs, (RADIO, downs))
ETH[0] = "connected (externally)"                            # Ethernet réglé hors de NetworkManager : c'est un réseau
d.step("wlan0")
check("… Ethernet revenu : point d'accès fermé et Wi-Fi recoupé seul", not RADIO[0] and not d.rescue and len(downs) == 1, (RADIO, downs))
ups.clear()
d.offline_since = None
for _ in range(3):
    d.step("wlan0")
check("… Ethernet présent : le Wi-Fi reste coupé, pas de point d'accès", not RADIO[0] and not ups, (RADIO, ups))
ETH[0] = "unavailable"                                       # réseau connu trouvé pendant le secours
d.step("wlan0")
d.no_eth_since -= w.RESCUE_S + 1
d.step("wlan0")
WL[0] = ("wifi", "connected", "audiopitx-wifi-maison")
d.offline_since = w.time.monotonic() - 1000
d.step("wlan0")
check("secours : réseau connu rejoint, pas de point d'accès", RADIO[0] and d.rescue and not ups, (RADIO, ups))
real_states = w.device_states
w.device_states = lambda: {}                                 # nmcli muet au premier relevé : rien n'est décidé
d3 = w.Watchdog()
check("nmcli muet : pas de secours décidé sans connaître l'Ethernet", d3.rescue_step(dict(CONF_R), False) is False and d3.first, d3.rescue)
w.device_states = real_states
CONF_R["WIFI_AP_ENABLED"] = "0"                              # secours désactivé : Wi-Fi rallumé quand même, sans point d'accès
ETH[0], WL[0], RADIO[0] = "unavailable", ("wifi", "unavailable", ""), False
d4, ups4 = w.Watchdog(), []
d4.ap_up = lambda dev, r: ups4.append(r)
d4.first = False
d4.step("wlan0")
d4.no_eth_since -= w.RESCUE_S + 1
d4.step("wlan0")
d4.offline_since -= 1000
d4.step("wlan0")
check("secours du point d'accès désactivé : Wi-Fi rallumé pour les réseaux connus, sans point d'accès", RADIO[0] and not ups4, (RADIO, ups4))
CONF_R["WIFI_AP_ENABLED"] = "1"
WL[0] = ("wifi", "connected", "audiopitx-wifi-maison")
d2 = w.Watchdog()                                            # service relancé pendant un secours
d2.ap_up, d2.ap_down = up_r, down_r
d2.step("wlan0")
check("service relancé pendant un secours : le Wi-Fi n'est pas recoupé", RADIO[0] and d2.rescue, (RADIO, d2.rescue))
CONF_R["WIFI_ENABLED"] = "1"                                 # rallumé depuis la page pendant le secours
d.step("wlan0")
ETH[0] = "connected"
d.step("wlan0")
check("secours puis Wi-Fi remis sur Marche : il reste allumé au retour de l'Ethernet", RADIO[0] and not d.rescue, (RADIO, d.rescue))
ETH[0], WL[0], RADIO[0] = "unavailable", ("wifi", "disconnected", ""), True   # Wi-Fi sur Marche : délai réglé, comme avant
d, ups = w.Watchdog(), []
d.ap_up = lambda dev, r: ups.append(r)
d.step("wlan0")
d.offline_since = w.time.monotonic() - w.RESCUE_JOIN_S - 5
d.step("wlan0")
early = list(ups)
d.offline_since = w.time.monotonic() - 121
d.step("wlan0")
check("Wi-Fi sur Marche : point d'accès au délai réglé, pas avant", not early and ups == ["secours"], (early, ups))
w.read_conf, w.radio_on, w.nmcli = real_conf, real_radio_on, real_nm
w.ap_active = lambda *a, **k: False
w.device_states = lambda: {"wlan0": ("wifi", "disconnected", "")}

# plusieurs demandes avant que le service ne les lise : toutes traitées, dans l'ordre
d, done = w.Watchdog(), []
d.handle = lambda cmd, dev: done.append(cmd)
for c in ("hold", "radio", "radio", "reload", "release"):
    w.request(c)
d.step("wlan0")
check("demandes rapprochées : aucune perdue, dans l'ordre", done == ["hold", "radio", "reload", "release"], done)
d.step("wlan0")
check("demandes lues une seule fois", done[4:] == [""], done)

def refused(**body):
    try:
        w.clean_ap(body, dict(w.AP_DEFAULT) if hasattr(w, "AP_DEFAULT") else {})
    except ValueError:
        return True
    return False


check("mot de passe du point d'accès : retour à la ligne refusé, mot de passe normal accepté",
      refused(password="12345678\n") and not refused(password="12345678 ~"))

# première installation : la page web et « --init » créent les réglages au même moment (deux programmes, aucun verrou commun)
RACE = """import os, sys, time
sys.path.insert(0, sys.argv[1])
import audiopitx_wifi as w
w.wifi_device = lambda: "wlan0"
base = w.CONF
print("pret", flush=True)
start = float(sys.stdin.readline())
for i in range(60):
    w.CONF = f"{base}-{i}"
    while time.time() < start + i * 0.02:
        pass
    w.ensure_conf()
    print(w._parse().get("WIFI_AP_PASSWORD"))
"""
race_dir = os.path.join(T, "course")
env = {**os.environ, "AUDIOPITX_WIFI_CONF": os.path.join(race_dir, "audiopitx-wifi"), "PYTHONUTF8": "1"}
procs = [subprocess.Popen([sys.executable, "-c", RACE, os.path.dirname(w.__file__)], env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) for _ in range(3)]
for p in procs:
    p.stdout.readline()
start = time.time() + 0.5
for p in procs:                              # tous prêts : même heure de départ pour les trois
    p.stdin.write(f"{start}\n")
    p.stdin.flush()
res = [p.communicate(timeout=60) for p in procs]
seen = [r[0].split() for r in res]
check("réglages créés par trois programmes à la fois : aucune erreur", not any(p.returncode for p in procs),
      [r[1][-300:] for r in res])
check("… un seul mot de passe, le même pour tous", len(seen[0]) == 60 and seen[0] == seen[1] == seen[2] and "None" not in seen[0], seen)
check("… aucun fichier provisoire laissé", not [f for f in os.listdir(race_dir) if f.endswith(".tmp")], os.listdir(race_dir))

print("Wi-Fi : " + ("ÉCHEC" if BAD else "tout est bon"))
sys.exit(1 if BAD else 0)
