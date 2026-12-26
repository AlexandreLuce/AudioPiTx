#!/usr/bin/env python3
"""Wi-Fi sans matériel : recherche pendant que le point d'accès est ouvert (sortie de « iw scan »), et point d'accès
rouvert tout de suite après une connexion ratée. À lancer : python3 tools/test_wifi.py"""
import atexit, os, shutil, sys, tempfile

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
      sum(n["psk"].startswith("cle:") and n["psk"].endswith("\\x") for n in w.network_secrets()) == 11, w.network_secrets())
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

print("Wi-Fi : " + ("ÉCHEC" if BAD else "tout est bon"))
sys.exit(1 if BAD else 0)
