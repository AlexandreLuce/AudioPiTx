#!/usr/bin/env python3
"""Wi-Fi d'AudioPiTx, par NetworkManager (nmcli) : état, réseaux connus, recherche, connexion, pays, et point
d'accès de secours.

Importé par la page web. Lancé seul (« --watchdog », service audiopitx-wifi), il surveille le réseau : sans
réseau (ni Ethernet, ni Wi-Fi) pendant WIFI_AP_DELAY secondes, il ouvre le point d'accès de secours ; tant
qu'aucun appareil n'y est connecté, il retente toutes les 5 minutes les réseaux Wi-Fi connus, et referme le
point d'accès dès que l'un d'eux répond. La page web lui transmet ses demandes (ouvrir, fermer, retenter) par
le fichier CMD : un seul programme pilote le point d'accès.

Wi-Fi réglé sur Arrêt : il reste coupé tant que l'Ethernet est là. Sans Ethernet pendant RESCUE_S secondes, le
service le rallume en secours (le réglage ne change pas) : réseaux connus d'abord, point d'accès ensuite ; au
retour de l'Ethernet, il le recoupe.

Bibliothèque standard uniquement ; tourne en root (nmcli, iw, raspi-config).
"""
import json, os, re, secrets, shutil, subprocess, sys, tempfile, threading, time

CONF = os.environ.get("AUDIOPITX_WIFI_CONF", "/etc/default/audiopitx-wifi")
RUN = os.environ.get("AUDIOPITX_RUN", "/run/audiopitx")      # seul root y écrit (pas /dev/shm, partagé)
STATE = os.path.join(RUN, "wifi.json")           # état publié par le service (lu par la page web)
CMD = os.path.join(RUN, "wifi-cmd")              # demandes de la page web au service
OFF_UNTIL = os.path.join(RUN, "wifi-off-until")  # Wi-Fi coupé pour un temps (CLOCK_MONOTONIC, s) : jamais enregistré
AP_CON = "audiopitx-ap"                          # profil NetworkManager du point d'accès
NET_PREFIX = "audiopitx-wifi-"                   # profils des réseaux ajoutés par la page
AP_ADDR = "10.42.0.1"
RETRY_S = 300                                    # point d'accès sans appareil : réseaux connus retentés
JOIN_WAIT_S = 30                                 # attente d'une connexion à un réseau connu
DELAYS = (60, 120, 300, 600)
RESCUE_S = 180                                   # Wi-Fi réglé sur Arrêt et plus d'Ethernet : rallumé en secours
RESCUE_JOIN_S = 45                               # … puis point d'accès si aucun réseau connu n'a répondu
COUNTRIES = {
    "FR": "France", "BE": "Belgique", "CH": "Suisse", "LU": "Luxembourg", "MC": "Monaco", "CA": "Canada",
    "DE": "Allemagne", "ES": "Espagne", "IT": "Italie", "PT": "Portugal", "NL": "Pays-Bas", "AT": "Autriche",
    "GB": "Royaume-Uni", "IE": "Irlande", "DK": "Danemark", "SE": "Suède", "NO": "Norvège", "FI": "Finlande",
    "PL": "Pologne", "CZ": "Tchéquie", "GR": "Grèce", "US": "États-Unis", "MA": "Maroc", "TN": "Tunisie",
    "DZ": "Algérie", "SN": "Sénégal", "CI": "Côte d'Ivoire", "RE": "La Réunion", "AU": "Australie",
    "NZ": "Nouvelle-Zélande", "JP": "Japon",
}
SSID_RX = re.compile(r"^[^\x00-\x1f\x7f]{1,32}\Z")
PSK_RX = re.compile(r"^([\x20-\x7e]{8,63}|[0-9A-Fa-f]{64})\Z")
_LOCK = threading.Lock()
_CONF_LOCK = threading.RLock()                    # réglages lus, modifiés puis écrits : deux demandes à la fois, aucune perdue
_COUNTRY = []                                    # [pays, heure de lecture]
HOLD_MAX_S = 180                                 # surveillance suspendue pendant une connexion : jamais plus longtemps
JOB = {}                                         # dernière connexion demandée depuis la page


# ---------------------------------------------------------------- outils

BEAT = [lambda: None]                            # signe de vie au chien de garde de systemd (service de surveillance seul)


def run(prog, *args, timeout=20):
    """Sans shell : prog est toujours écrit dans le code, une valeur reçue ne peut être qu'un argument."""
    BEAT[0]()                                    # essai de plusieurs réseaux : des minutes, mais chaque commande a un délai
    try:
        p = subprocess.run([prog, *args], capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr.strip()
    except Exception as e:
        return 1, "", str(e)


def nmcli(*args, timeout=20):
    return run("nmcli", *args, timeout=timeout)


def terse(line):
    """Champs d'une ligne « nmcli -t » : séparés par « : », « \\: » et « \\\\ » échappés."""
    out, cur, i = [], "", 0
    while i < len(line):
        c = line[i]
        if c == "\\" and i + 1 < len(line):
            cur += line[i + 1]
            i += 2
            continue
        if c == ":":
            out.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    out.append(cur)
    return out


def write_atomic(path, txt, mode=0o644, create=False):
    """Fichier remplacé d'un coup. Le fichier provisoire est propre à chaque écriture : la page web, l'installation et
    le service de surveillance peuvent écrire en même temps. create : FileExistsError si path existe déjà."""
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp", dir=os.path.dirname(path))   # en 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(txt)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        if create:
            os.link(tmp, path)                                # refusé si un autre programme l'a créé entre-temps
        else:
            os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:                             # cas normal : renommé
            pass


def _esc(v):
    return '"' + re.sub(r'([\\"`$])', r"\\\1", v) + '"'


# ---------------------------------------------------------------- réglages du point d'accès

def wifi_device():
    """Première interface Wi-Fi (wlan0 en général), ou None (Pi 2, NetworkManager absent)."""
    rc, out, _ = nmcli("-t", "-f", "DEVICE,TYPE", "device", timeout=8)
    if rc:
        return None
    for line in out.splitlines():
        f = terse(line)
        if len(f) >= 2 and f[1] == "wifi":
            return f[0]
    return None


def _mac_suffix(dev):
    try:
        with open(f"/sys/class/net/{dev}/address", encoding="utf-8", errors="replace") as f:
            return f.read().strip().replace(":", "")[-4:].upper()
    except OSError:
        return secrets.token_hex(2).upper()


def defaults(dev=None):
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"          # sans caractères ambigus (l, 1, o, 0)
    return {"WIFI_AP_ENABLED": "1", "WIFI_AP_SSID": "AudioPiTx-" + _mac_suffix(dev or "wlan0"),
            "WIFI_AP_PASSWORD": "".join(secrets.choice(alphabet) for _ in range(10)),
            "WIFI_AP_DELAY": "120"}


def _parse():
    kv = {}
    try:
        with open(CONF, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r'^([A-Z][A-Z0-9_]*)=(?:"((?:[^"\\]|\\.)*)"|(.*))\s*$', line.rstrip("\n"))
                if m:
                    kv[m.group(1)] = re.sub(r"\\(.)", r"\1", m.group(2)) if m.group(2) is not None else m.group(3).strip()
    except OSError:
        pass
    return kv


def read_conf():
    kv = _parse()
    if not kv.get("WIFI_AP_SSID") or not kv.get("WIFI_AP_PASSWORD"):
        try:
            ensure_conf(force=True)                           # absent ou abîmé : recréé une fois, puis relu
            kv = _parse()
        except OSError:
            pass
    d = {"WIFI_AP_ENABLED": "1", "WIFI_AP_SSID": "AudioPiTx", "WIFI_AP_PASSWORD": "", "WIFI_AP_DELAY": "120",
         "WIFI_ENABLED": "1"}
    out = {k: kv.get(k) or d[k] for k in d}
    if out["WIFI_ENABLED"] not in ("0", "1"):
        out["WIFI_ENABLED"] = "1"
    if out["WIFI_AP_DELAY"] not in [str(x) for x in DELAYS]:
        out["WIFI_AP_DELAY"] = "120"
    return out


def write_conf(c, create=False):
    lines = ["# Point d'accès Wi-Fi de secours d'AudioPiTx (modifié par la page web)\n"]
    lines += [f"{k}={_esc(str(c.get(k, '1')))}\n" for k in ("WIFI_ENABLED", "WIFI_AP_ENABLED", "WIFI_AP_SSID", "WIFI_AP_PASSWORD",
                                                         "WIFI_AP_DELAY")]
    write_atomic(CONF, "".join(lines), 0o600, create)          # mot de passe : root seul


def save_ap(d):
    """Réglages du point d'accès de secours (page, sauvegarde restaurée) ; ValueError s'ils ne sont pas valables."""
    with _CONF_LOCK:
        write_conf(clean_ap(d, read_conf()))
    request("reload")


def _save_enabled(v):
    with _CONF_LOCK:
        write_conf({**read_conf(), "WIFI_ENABLED": v})


def ensure_conf(force=False):
    """Crée le fichier de réglages à la première installation (nom et mot de passe propres à ce Pi) ;
    force : complète un fichier sans nom ou sans mot de passe, en gardant ce qui est valable."""
    if os.path.exists(CONF) and not force:
        return
    dev = wifi_device()
    if not dev:                                               # pas de Wi-Fi (Pi 2) : rien à régler
        return
    create = not os.path.exists(CONF)
    kv, d = _parse(), defaults(dev)
    try:
        write_conf({k: kv.get(k) or d[k] for k in d}, create)
    except FileExistsError:                                   # à l'installation, la page web et « --init » le créent
        pass                                                  # en même temps : le premier gagne, son mot de passe reste


def clean_ap(body, cur):
    """Réglages du point d'accès reçus de la page (ou d'une sauvegarde) : vérifiés, complétés par cur."""
    c, errors = dict(cur), []
    if "enabled" in body:
        c["WIFI_AP_ENABLED"] = "1" if str(body["enabled"]) in ("1", "True", "true") else "0"
    if "ssid" in body:
        v = str(body["ssid"]).strip()
        if SSID_RX.match(v) and len(v.encode()) <= 32:
            c["WIFI_AP_SSID"] = v
        else:
            errors.append("nom du point d'accès : 1 à 32 caractères")
    if body.get("password"):
        v = str(body["password"])
        if re.fullmatch(r"[\x20-\x7e]{8,63}", v):
            c["WIFI_AP_PASSWORD"] = v
        else:
            errors.append("mot de passe du point d'accès : 8 à 63 caractères (sans accents)")
    if "delay" in body:
        try:
            v = int(body["delay"])
            if v not in DELAYS:
                raise ValueError
            c["WIFI_AP_DELAY"] = str(v)
        except (TypeError, ValueError):
            errors.append("délai inconnu")
    if errors:
        raise ValueError(" ; ".join(errors))
    return c


def ap_profile(c, dev):
    """Crée ou met à jour le profil NetworkManager du point d'accès (WPA2, 2,4 GHz, DHCP et DNS du Pi).
    PMF désactivée : sinon NetworkManager annonce WPA2/WPA3 (SAE) ; les téléphones choisissent alors WPA3, que
    la puce Wi-Fi du Pi 3 (BCM43430) rejette sans rien signaler, et la connexion échoue."""
    props = ["ssid", c["WIFI_AP_SSID"], "connection.autoconnect", "no",
             "802-11-wireless.mode", "ap", "802-11-wireless.band", "bg", "802-11-wireless.powersave", "2",
             "ipv4.method", "shared", "ipv4.addresses", AP_ADDR + "/24", "ipv6.method", "disabled",
             "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.proto", "rsn", "wifi-sec.pairwise", "ccmp",
             "wifi-sec.group", "ccmp", "wifi-sec.pmf", "disable", "wifi-sec.psk", c["WIFI_AP_PASSWORD"]]
    rc, out, _ = nmcli("-t", "-f", "NAME,UUID", "connection", "show", timeout=8)
    uuids = [f[1] for f in map(terse, out.splitlines()) if len(f) >= 2 and f[0] == AP_CON]
    for u in uuids[1:]:                                       # doublons éventuels : un seul profil gardé
        nmcli("connection", "delete", u)
    if uuids:
        rc, _, err = nmcli("connection", "modify", uuids[0], "connection.interface-name", dev, *props)
    else:
        rc, _, err = nmcli("connection", "add", "type", "wifi", "ifname", dev, "con-name", AP_CON, *props)
    if rc:
        raise RuntimeError("profil du point d'accès : " + (err or "erreur nmcli"))


# ---------------------------------------------------------------- état

def device_states():
    """{interface: (type, état, connexion)} pour Ethernet et Wi-Fi."""
    rc, out, _ = nmcli("-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", timeout=8)
    res = {}
    for line in out.splitlines():
        f = terse(line)
        if len(f) >= 4 and f[1] in ("ethernet", "wifi"):
            res[f[0]] = (f[1], f[2], f[3])
    return res


def radio_on():
    rc, out, _ = nmcli("radio", "wifi", timeout=8)
    return rc != 0 or out.strip() != "disabled"          # nmcli muet : supposé allumé (rien n'est coupé à tort)


def off_until():
    """Fin d'une coupure pour un temps (CLOCK_MONOTONIC, s), ou 0."""
    try:
        with open(OFF_UNTIL, encoding="utf-8", errors="replace") as f:
            t = float(f.read().strip() or 0)
        return t if t > time.monotonic() else 0.0
    except (OSError, ValueError):
        return 0.0


def radio_wanted(conf=None):
    """Wi-Fi voulu allumé : réglage enregistré, sauf coupure pour un temps en cours."""
    return (conf or read_conf())["WIFI_ENABLED"] == "1" and not off_until()


def set_radio(on, minutes=0):
    """Wi-Fi allumé ou coupé depuis la page. Coupé alors que c'est la seule connexion du Pi : seulement pour un temps
    (1 à 60 min, retour automatique), sinon la page deviendrait injoignable jusqu'à un accès au Pi. Appliqué par le
    service de surveillance, qui pilote seul la radio et le point d'accès."""
    if on:
        _save_enabled("1")
        try:
            os.unlink(OFF_UNTIL)
        except OSError:
            pass
    else:
        eth = ethernet()
        if minutes:
            if not 1 <= int(minutes) <= 60:
                raise ValueError("durée : 1 à 60 minutes")
            write_atomic(OFF_UNTIL, f"{time.monotonic() + int(minutes) * 60:.1f}\n")
        elif not eth:
            raise RuntimeError("le Wi-Fi est la seule connexion du Pi : le couper pour un temps seulement "
                               "(il revient seul), ou brancher l'Ethernet")
        else:
            _save_enabled("0")
    request("radio")


def ethernet(states=None):
    """L'Ethernet donne-t-il un réseau au Pi (câble branché et adresse obtenue, même réglé hors de NetworkManager) ?"""
    return any(t == "ethernet" and st.startswith("connected") for t, st, con in (states or device_states()).values())


def online(states=None):
    """Le Pi a-t-il un réseau (Ethernet ou Wi-Fi client, adresse obtenue) ?"""
    for dev, (typ, st, con) in (states or device_states()).items():
        if st.startswith("connected") and "externally" not in st and con != AP_CON:
            return True
    return False


def ap_active(states=None, dev=None):
    for d, (typ, st, con) in (states or device_states()).items():
        if typ == "wifi" and con == AP_CON and st.startswith("connected"):
            return True
    return False


def ap_clients(dev):
    rc, out, _ = run("iw", "dev", dev, "station", "dump", timeout=5)
    return sum(1 for l in out.splitlines() if l.startswith("Station")) if rc == 0 else 0


def _profiles(uuids, *fields, secret=False):
    """{uuid: {champ: valeur}} de plusieurs profils, en un seul appel de nmcli (0,1 s chacun sur un Pi 3)."""
    if not uuids:
        return {}
    # un profil effacé entre-temps rend une erreur, mais les autres sont donnés
    rc, out, _ = nmcli(*(["-s"] if secret else []), "-t", "-e", "no", "-f", ",".join(("connection.uuid",) + fields),
                       "connection", "show", *uuids, timeout=15)
    res, cur = {}, {}
    for line in out.split("\n"):
        k, _, v = line.partition(":")
        if k == "connection.uuid":
            cur = res[v] = {}
        elif k in fields:
            cur[k] = v
    return res


def known_networks():
    """Profils Wi-Fi client enregistrés, sans limite de nombre (le point d'accès exclu)."""
    rc, out, _ = nmcli("-t", "-f", "NAME,UUID,TYPE,AUTOCONNECT,AUTOCONNECT-PRIORITY,ACTIVE", "connection", "show", timeout=8)
    rows = [f for f in map(terse, out.splitlines()) if len(f) >= 6 and f[2] == "802-11-wireless" and f[0] != AP_CON]
    W = "802-11-wireless."
    info = _profiles([f[1] for f in rows], W + "ssid", W + "mode", W + "hidden", W + "powersave")
    nets = []
    for f in rows:
        g = info.get(f[1], {})
        if g.get(W + "mode") == "ap":
            continue
        try:
            prio = int(f[4])
        except ValueError:
            prio = 0
        nets.append({"name": f[0], "uuid": f[1], "ssid": g.get(W + "ssid") or f[0], "autoconnect": f[3] == "yes",
                     "priority": prio, "active": f[5] == "yes", "hidden": g.get(W + "hidden") == "yes",
                     "powersave": g.get(W + "powersave", "")})
    nets.sort(key=lambda n: (-n["active"], -n["priority"], n["ssid"].lower()))
    return nets


def powersave_off():
    """Économie d'énergie du Wi-Fi coupée sur tous les réseaux connus, y compris ceux créés avec le système
    (Raspberry Pi Imager, netplan, raspi-config), et sur la carte en marche. Sinon la carte s'endort entre deux
    trames : le son arrive par rafales (trous à l'écoute, retards, paquets VBAN groupés). Les profils sont
    modifiés sans être réactivés : pas de coupure. Renvoie les réseaux modifiés."""
    changed = []
    for n in known_networks():
        v = n["powersave"]
        if v and not (v.startswith("2") or "disable" in v):
            if nmcli("connection", "modify", n["uuid"], "802-11-wireless.powersave", "2", timeout=15)[0] == 0:
                changed.append(n["ssid"])
    dev = wifi_device()
    if dev:
        run("iw", "dev", dev, "set", "power_save", "off", timeout=5)
    return changed


def country():
    """Pays réglé, relu au plus une fois par minute (raspi-config : 0,2 s ; la page le demande toutes les 5 s)."""
    if not _COUNTRY or time.monotonic() - _COUNTRY[1] > 60:
        _COUNTRY[:] = [_country(), time.monotonic()]
    return _COUNTRY[0]


def _country():
    if shutil.which("raspi-config"):
        rc, out, _ = run("raspi-config", "nonint", "get_wifi_country", timeout=10)
        if rc == 0 and re.match(r"^[A-Z]{2}$", out.strip()):
            return out.strip()
    rc, out, _ = run("iw", "reg", "get", timeout=5)
    m = re.search(r"country ([A-Z]{2}):", out)
    return m.group(1) if m and m.group(1) != "00" else ""


def read_state():
    try:
        with open(STATE) as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def status():
    """État pour la page web, mot de passe du point d'accès compris (elle l'affiche)."""
    info = net_status()
    if info["available"]:
        c = read_conf()
        info["ap"] = {"enabled": c["WIFI_AP_ENABLED"] == "1", "ssid": c["WIFI_AP_SSID"],
                      "password": c["WIFI_AP_PASSWORD"], "delay": int(c["WIFI_AP_DELAY"]), "address": AP_ADDR,
                      "delays": DELAYS}
    return info


def net_status():
    """État du Wi-Fi, sans aucun mot de passe."""
    states = device_states()
    dev = next((d for d, v in states.items() if v[0] == "wifi"), None)
    if not dev:
        return {"available": False}
    typ, st, con = states.get(dev, ("wifi", "unavailable", ""))
    info = {"available": True, "device": dev, "state": st, "connection": con, "hostname": os.uname().nodename,
            "ap_active": con == AP_CON and st.startswith("connected")}
    c = read_conf()
    until = off_until()
    info["radio"] = {"on": radio_on(), "wanted": radio_wanted(c), "saved": c["WIFI_ENABLED"] == "1",
                     "off_left_s": round(until - time.monotonic()) if until else 0,
                     "rescue": bool((read_state() or {}).get("rescue")), "rescue_s": RESCUE_S}
    if st.startswith("connected") and con != AP_CON:
        rc, out, _ = nmcli("-t", "-f", "IN-USE,SSID,SIGNAL,CHAN,FREQ", "device", "wifi", "list", "ifname", dev,
                           "--rescan", "no", timeout=10)
        for line in out.splitlines():
            f = terse(line)
            if len(f) >= 5 and f[0] == "*":
                info.update(ssid=f[1], signal=int(f[2] or 0), channel=f[3], freq=f[4])
                break
    rc, out, _ = nmcli("-t", "-g", "IP4.ADDRESS", "device", "show", dev, timeout=8)
    info["ip"] = out.strip().split("\n")[0].split("/")[0] if out.strip() else ""
    info["ethernet"] = ethernet(states)
    info["online"] = online(states)
    info["known"] = known_networks()
    info["country"] = country()
    info["countries"] = COUNTRIES
    info["watchdog"] = read_state()
    with _LOCK:
        info["job"] = dict(JOB) or None
    return info


def parse_iw(txt, own=""):
    """Réseaux d'une sortie « iw scan » (le plus fort par nom), sans les réseaux masqués ni le point d'accès du Pi."""
    best = {}
    for bss in re.split(r"(?m)^BSS (?=[0-9a-f]{2}:)", txt)[1:]:
        m = re.search(r"(?m)^\tSSID: (.*)$", bss)
        if not m:
            continue
        # octets hors ASCII et espaces de bord écrits \xNN par iw
        raw = re.sub(rb"\\x([0-9a-fA-F]{2})", lambda x: bytes([int(x.group(1), 16)]), m.group(1).encode())
        ssid = raw.decode("utf-8", "replace")
        if not ssid.strip("\0") or ssid == own:
            continue
        m = re.search(r"(?m)^\tsignal: (-?[\d.]+) dBm", bss)
        dbm = min(-40.0, max(-100.0, float(m.group(1)))) if m else -100.0
        sig = round(100 - 70 * (-40 - dbm) / 60)              # même échelle que NetworkManager
        sec = []
        if re.search(r"(?m)^\tWPA:", bss):
            sec.append("WPA1")
        if re.search(r"(?m)^\tRSN:", bss):
            suites = " ".join(re.findall(r"Authentication suites: (.*)", bss))
            if "PSK" in suites or "SAE" not in suites:
                sec.append("WPA2")
            if "SAE" in suites:
                sec.append("WPA3")
        if not sec and re.search(r"(?m)^\tcapability:.*\bPrivacy\b", bss):
            sec.append("WEP")
        m = re.search(r"DS Parameter set: channel (\d+)", bss) or re.search(r"\* primary channel: (\d+)", bss)
        if ssid not in best or sig > best[ssid]["signal"]:
            best[ssid] = {"ssid": ssid, "signal": sig, "security": " ".join(sec), "channel": m.group(1) if m else ""}
    return sorted(best.values(), key=lambda n: -n["signal"])


def scan_iw(dev):
    """Recherche pendant que le point d'accès est ouvert : il reste ouvert (moins d'une seconde d'écoute ailleurs)."""
    for i in range(3):
        rc, out, err = run("iw", "dev", dev, "scan", "ap-force", timeout=20)
        if rc == 0:
            return parse_iw(out, read_conf()["WIFI_AP_SSID"])
        time.sleep(1)                                          # carte occupée (-16) : nouvel essai
    raise RuntimeError("recherche impossible : " + (err or "erreur iw"))


def scan():
    dev = wifi_device()
    if not dev:
        raise ValueError("pas d'interface Wi-Fi")
    if ap_active():                                            # nmcli ne montre alors que le point d'accès lui-même
        return scan_iw(dev)
    rc, out, err = nmcli("-t", "-f", "SSID,SIGNAL,SECURITY,CHAN", "device", "wifi", "list", "ifname", dev,
                         "--rescan", "yes", timeout=30)
    if rc:
        raise RuntimeError(err or "recherche impossible")
    best = {}
    for line in out.splitlines():
        f = terse(line)
        if len(f) < 4 or not f[0]:
            continue
        sig = int(f[1] or 0)
        if f[0] not in best or sig > best[f[0]]["signal"]:
            best[f[0]] = {"ssid": f[0], "signal": sig, "security": f[2], "channel": f[3]}
    return sorted(best.values(), key=lambda n: -n["signal"])


# ---------------------------------------------------------------- réseaux connus

def _job(**kw):
    with _LOCK:
        JOB.clear()
        JOB.update(kw, t=time.time())


def _start(ssid, uuid, dev, old=None):
    """Lance une connexion en arrière-plan ; une seule à la fois."""
    with _LOCK:
        if JOB.get("state") == "running" and time.time() - JOB["t"] < HOLD_MAX_S:
            raise RuntimeError(f"connexion à « {JOB['ssid']} » déjà en cours, attendre qu'elle finisse")
        JOB.clear()
        JOB.update(state="running", ssid=ssid, msg=f"Connexion à « {ssid} »…", t=time.time())
    threading.Thread(target=_connect, args=(uuid, ssid, dev, old), daemon=True).start()


def _find(ssid):
    for n in known_networks():
        if n["ssid"] == ssid:
            return n
    return None


def save_network(ssid, psk="", hidden=False, connect=False):
    """Ajoute (ou met à jour) un réseau connu ; connect : s'y connecter tout de suite (en arrière-plan)."""
    ssid = str(ssid or "")
    if not SSID_RX.match(ssid) or len(ssid.encode()) > 32:
        raise ValueError("nom de réseau : 1 à 32 caractères")
    psk = str(psk or "")
    if psk and not PSK_RX.match(psk):
        raise ValueError("mot de passe Wi-Fi : 8 à 63 caractères (sans accents)")
    dev = wifi_device()
    if not dev:
        raise ValueError("pas d'interface Wi-Fi")
    cur, old, key = _find(ssid), None, "802-11-wireless-security.psk"
    if cur and psk and connect:                               # clé d'un réseau connu changée : l'ancienne est gardée
        old = _profiles([cur["uuid"]], key, secret=True).get(cur["uuid"], {}).get(key) or None
        old = None if old == psk else old
    sec = ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", psk] if psk else []
    common = ["connection.autoconnect", "yes", "802-11-wireless.powersave", "2",
              "802-11-wireless.hidden", "yes" if hidden else "no"]
    if cur:
        rc, _, err = nmcli("connection", "modify", cur["uuid"], *common, *sec)
        name = cur["uuid"]
    else:
        if not psk:
            sec = []                                          # réseau ouvert
        name = NET_PREFIX + re.sub(r"[^A-Za-z0-9_.-]", "_", ssid)[:40]
        rc, _, err = nmcli("connection", "add", "type", "wifi", "ifname", dev, "con-name", name, "ssid", ssid,
                           *common, *sec)
    if rc:
        raise RuntimeError(err or "enregistrement refusé par NetworkManager")
    if connect:
        if not cur:                                           # par l'UUID : deux noms proches donnent le même nom de profil
            new = _find(ssid)
            name = new["uuid"] if new else name
        _start(ssid, name, dev, old)
    return {"ok": True}


def _connect(name, ssid, dev, old=None):
    """Connexion demandée depuis la page ; en cas d'échec, retour au réseau précédent ou au point d'accès.
    old : clé qu'avait ce réseau avant d'être changée, remise en cas d'échec (une faute de frappe dans la clé du
    réseau en cours effaçait la bonne, et le retour au réseau précédent retentait la mauvaise)."""
    was_ap = ap_active()
    prev = [n["uuid"] for n in known_networks() if n["active"]]
    request("hold")                                            # le service ne touche à rien pendant ce temps
    rc, _, err = nmcli("--wait", str(JOIN_WAIT_S), "connection", "up", name, "ifname", dev, timeout=JOIN_WAIT_S + 15)
    if rc == 0:
        _job(state="ok", ssid=ssid, msg=f"Connecté à « {ssid} »")
    else:
        low = err.lower()
        msg = ("mot de passe refusé" if "secrets" in low or "802-1x" in low
               else "réseau introuvable (éteint, hors de portée ou masqué)" if "could not be found" in low
               else err.split("\n")[0].removeprefix("Error: ") or "échec")
        if old:
            nmcli("connection", "modify", name, "wifi-sec.psk", old)
            msg = "échec avec la nouvelle clé, ancienne clé remise"
        for u in prev:
            if nmcli("--wait", str(JOIN_WAIT_S), "connection", "up", u, timeout=JOIN_WAIT_S + 15)[0] == 0:
                break
        _job(state="error", ssid=ssid, msg=f"Connexion à « {ssid} » impossible : {msg}")
    request("release_ap" if rc and was_ap else "release")


def connect(uuid):
    n = next((n for n in known_networks() if n["uuid"] == uuid), None)
    if not n:
        raise KeyError(uuid)
    _start(n["ssid"], n["uuid"], wifi_device())


def forget(uuid):
    n = next((n for n in known_networks() if n["uuid"] == uuid), None)
    if not n:
        raise KeyError(uuid)
    rc, _, err = nmcli("connection", "delete", uuid)
    if rc:
        raise RuntimeError(err or "suppression refusée")
    return n["ssid"]


def network_secrets():
    """Réseaux connus avec leur mot de passe (sauvegarde de la configuration, si demandé)."""
    nets, k = known_networks(), "802-11-wireless-security.psk"
    psk = _profiles([n["uuid"] for n in nets], k, secret=True)
    return [{"ssid": n["ssid"], "hidden": n["hidden"], "psk": psk.get(n["uuid"], {}).get(k, "")} for n in nets]


def set_country(code):
    code = str(code or "").upper()
    if code not in COUNTRIES:
        raise ValueError("pays inconnu")
    if shutil.which("raspi-config"):
        rc, _, err = run("raspi-config", "nonint", "do_wifi_country", code, timeout=30)
    else:
        rc, _, err = run("iw", "reg", "set", code, timeout=10)
    if rc:
        raise RuntimeError(err or "réglage du pays refusé")
    _COUNTRY.clear()


def request(cmd):
    """Demande au service de surveillance : ap_up, ap_down, retry, hold, release, release_ap (échec : rouvrir), reload,
    radio. Ajoutée à la suite de celles qu'il n'a pas encore lues : aucune n'efface la précédente."""
    os.makedirs(os.path.dirname(CMD), mode=0o755, exist_ok=True)
    fd = os.open(CMD, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, (cmd + "\n").encode())
    finally:
        os.close(fd)


def take_requests():
    """Demandes en attente, dans l'ordre (la même deux fois de suite : une seule). Fichier d'abord renommé : une
    demande qui arrive pendant la lecture va dans un nouveau fichier."""
    mine = CMD + ".lu"
    try:
        os.replace(CMD, mine)
        time.sleep(0.02)                                     # demande en train de s'écrire dans le fichier renommé
        with open(mine, encoding="utf-8", errors="replace") as f:
            cmds = f.read().split()
        os.unlink(mine)
    except OSError:
        return []
    return [c for i, c in enumerate(cmds) if not i or c != cmds[i - 1]][-20:]


# ---------------------------------------------------------------- service de surveillance

class Watchdog:
    def __init__(self):
        self.offline_since = time.monotonic()
        self.ap_since = None
        self.ap_reason = None                                # secours ou manuel
        self.last_retry = 0.0
        self.hold = 0.0                                      # surveillance suspendue jusqu'à (CLOCK_MONOTONIC, s)
        self.msg = ""
        self.no_eth_since = None                             # Ethernet absent depuis (CLOCK_MONOTONIC, s)
        self.rescue = False                                  # Wi-Fi réglé sur Arrêt, rallumé faute d'Ethernet
        self.rescue_fast = False                             # … point d'accès après RESCUE_JOIN_S, pas WIFI_AP_DELAY
        self.first = True

    def publish(self, dev, states, clients):
        st = {"t": time.time(), "device": dev, "mode": "ap" if self.ap_since else ("client" if online(states) else "offline"),
              "ap_reason": self.ap_reason, "ap_clients": clients, "msg": self.msg, "rescue": self.rescue,
              "ap_since": round(time.monotonic() - self.ap_since) if self.ap_since else None,
              "offline_s": round(time.monotonic() - self.offline_since) if self.offline_since else None,
              "next_retry_s": max(0, round(RETRY_S - (time.monotonic() - self.last_retry))) if self.ap_since else None}
        write_atomic(STATE, json.dumps(st))

    def ap_up(self, dev, reason):
        c = read_conf()
        try:
            ap_profile(c, dev)
        except RuntimeError as e:
            self.msg = str(e)
            log(self.msg)
            return
        rc, _, err = nmcli("--wait", "30", "connection", "up", AP_CON, "ifname", dev, timeout=45)
        if rc:
            self.msg = "ouverture du point d'accès impossible : " + err
            log(self.msg)
            return
        self.ap_since, self.ap_reason, self.last_retry = time.monotonic(), reason, time.monotonic()
        self.msg = ""
        log(f"Point d'accès « {c['WIFI_AP_SSID']} » ouvert ({reason}) : http://{AP_ADDR}")

    def ap_down(self, why):
        nmcli("--wait", "15", "connection", "down", AP_CON, timeout=25)
        self.ap_since = self.ap_reason = None
        log("Point d'accès fermé : " + why)

    def try_known(self, dev):
        """Point d'accès fermé le temps d'essayer les réseaux connus visibles ; rouvert si aucun ne répond."""
        reason = self.ap_reason or "secours"
        nets = [n for n in known_networks() if n["autoconnect"]]
        self.last_retry = time.monotonic()
        if not nets:
            return
        self.ap_down("essai des réseaux connus")
        time.sleep(3)
        nmcli("device", "wifi", "rescan", "ifname", dev, timeout=15)
        time.sleep(5)
        typ, st, con = device_states().get(dev, ("wifi", "", ""))
        if st == "connected" and con != AP_CON:               # NetworkManager l'a déjà rejoint : ne pas le relancer
            log(f"Connecté à « {next((n['ssid'] for n in nets if n['name'] == con), con)} »")
            self.offline_since = None
            return
        rc, out, _ = nmcli("-t", "-f", "SSID,SIGNAL", "device", "wifi", "list", "ifname", dev, "--rescan", "no", timeout=15)
        seen = {}
        for f in map(terse, out.splitlines()):
            if len(f) >= 2:
                seen[f[0]] = max(seen.get(f[0], 0), int(f[1] or 0))
        # visibles d'abord, par priorité puis signal ; masqués ensuite (jusqu'à 30 s chacun, sans savoir s'ils sont là)
        nets.sort(key=lambda n: (n["ssid"] not in seen, -n["priority"], -seen.get(n["ssid"], 0)))
        for n in nets:
            if n["ssid"] in seen or n["hidden"]:
                if nmcli("--wait", str(JOIN_WAIT_S), "connection", "up", n["uuid"], "ifname", dev,
                         timeout=JOIN_WAIT_S + 15)[0] == 0:
                    log(f"Connecté à « {n['ssid']} »")
                    self.offline_since = None
                    return
        log("Aucun réseau connu ne répond")
        self.ap_up(dev, reason)

    def handle(self, cmd, dev):
        """Une demande de la page ("" : aucune, état du point d'accès relu seulement)."""
        if cmd == "hold":
            self.hold = time.monotonic() + HOLD_MAX_S         # page arrêtée en pleine connexion : reprise seule
        elif cmd in ("release", "release_ap"):
            self.hold = 0.0
            self.offline_since = None if online() else time.monotonic()
        states = device_states()
        if self.ap_since and not ap_active(states):        # fermé par quelqu'un d'autre (nmcli, connexion)
            self.ap_since = self.ap_reason = None
        if not self.ap_since and ap_active(states):        # ouvert avant le démarrage du service
            self.ap_since, self.ap_reason, self.last_retry = time.monotonic(), "manuel", time.monotonic()
        if cmd == "ap_up" and not self.ap_since:
            self.ap_up(dev, "manuel")
        elif cmd == "release_ap" and not self.ap_since and radio_on():   # connexion ratée : point d'accès rouvert sans attendre
            self.ap_up(dev, "manuel" if online(states) else "secours")
        elif cmd == "ap_down" and self.ap_since:
            self.ap_down("demandé depuis la page")
            self.offline_since = None if online() else time.monotonic()   # le délai repart de zéro
        elif cmd == "retry" and self.ap_since:
            self.try_known(dev)
        elif cmd == "reload" and self.ap_since:            # réglages du point d'accès changés : rouvert
            reason = self.ap_reason
            self.ap_down("réglages modifiés")
            self.ap_up(dev, reason)
        elif cmd == "reload":                              # fermé : profil mis à jour pour la prochaine fois
            try:
                ap_profile(read_conf(), dev)
            except RuntimeError as e:
                self.msg = str(e)

    def rescue_step(self, conf, want):
        """Wi-Fi réglé sur Arrêt (réglage enregistré) : doit-il être allumé quand même ? Oui sans Ethernet depuis
        RESCUE_S, sinon le Pi serait injoignable jusqu'à ce qu'on y rebranche un câble ; non dès que l'Ethernet
        revient. Une coupure pour un temps n'est pas concernée : elle finit seule."""
        states = device_states()
        if not states:                                       # nmcli muet : rien ne change sur une panne passagère
            return want or self.rescue
        now, eth, first = time.monotonic(), ethernet(states), self.first
        self.first = False
        if eth:
            self.no_eth_since = None
        elif self.no_eth_since is None:
            self.no_eth_since = now
        saved_off = conf["WIFI_ENABLED"] != "1"
        if self.rescue and (eth or not saved_off):
            self.rescue = self.rescue_fast = False
            if saved_off:
                log("Ethernet revenu : Wi-Fi recoupé (réglé sur Arrêt)")
        elif saved_off and not eth and not self.rescue:
            if first and radio_on():                         # service relancé pendant un secours : il continue
                self.rescue = True
            elif now - self.no_eth_since >= RESCUE_S:
                self.rescue = self.rescue_fast = True
                log(f"Wi-Fi réglé sur Arrêt, mais plus d'Ethernet depuis {RESCUE_S // 60} min : rallumé en secours")
        return want or self.rescue

    def step(self, dev):
        for cmd in take_requests() or [""]:
            self.handle(cmd, dev)
        conf = read_conf()
        want = self.rescue_step(conf, radio_wanted(conf))
        if want != radio_on():                             # Wi-Fi coupé ou rallumé depuis la page, ou en secours
            if not want and self.ap_since:
                self.ap_down("Wi-Fi coupé")
            nmcli("radio", "wifi", "on" if want else "off", timeout=15)
            log("Wi-Fi " + ("rallumé" if want else "coupé" + (" pour un temps" if off_until() else "")))
            self.offline_since = None if online() else time.monotonic()
        states = device_states()
        clients = ap_clients(dev) if self.ap_since else 0
        if time.monotonic() < self.hold or not want:           # coupé (Ethernet présent, ou pour un temps) : pas de point d'accès
            pass
        elif self.ap_since:
            if online(states) and self.ap_reason == "secours":
                self.ap_down("réseau retrouvé (Ethernet)")
            elif clients == 0 and time.monotonic() - self.last_retry >= RETRY_S:
                self.try_known(dev)
        elif online(states):
            self.offline_since = None
        else:
            if self.offline_since is None:
                self.offline_since = time.monotonic()
                log("Plus de réseau")
            delay = RESCUE_JOIN_S if self.rescue_fast else int(conf["WIFI_AP_DELAY"])
            if conf["WIFI_AP_ENABLED"] == "1" and time.monotonic() - self.offline_since >= delay:
                self.ap_up(dev, "secours")
        if self.ap_since or online(states):
            self.rescue_fast = False                         # la suite suit le délai réglé
        self.publish(dev, device_states(), clients)


def log(msg):
    print(msg, flush=True)


def watchdog():
    import audiopitx_watchdog
    BEAT[0] = audiopitx_watchdog.ping
    ensure_conf()
    changed = powersave_off()
    if changed:
        log("Économie d'énergie du Wi-Fi coupée : " + ", ".join(changed))
    w = Watchdog()
    log("Surveillance du réseau : point d'accès de secours")
    while True:
        BEAT[0]()
        dev = wifi_device()
        if not dev:
            write_atomic(STATE, json.dumps({"t": time.time(), "device": None, "mode": "none"}))
            time.sleep(30)
            continue
        try:
            w.step(dev)
        except Exception as e:                               # ne s'arrête jamais sur une erreur passagère
            log(f"erreur : {e!r}")
        for _ in range(5):                                   # demandes de la page relues toutes les 2 s
            time.sleep(2)
            if os.path.exists(CMD):
                break


if __name__ == "__main__":
    if "--init" in sys.argv:
        ensure_conf()
        powersave_off()
    elif "--watchdog" in sys.argv:
        watchdog()
    else:
        print(json.dumps(net_status(), ensure_ascii=False, indent=1))
