"""Matériel des plugins sur le connecteur GPIO du Pi : overlays du noyau, pour la page web (root).

Un plugin déclare dans plugin.json le matériel qu'il utilise (champ « hardware »). Tant qu'il est activé, la page web :
- écrit les lignes dtoverlay correspondantes dans config.txt, dans un bloc à elle, à la fin du fichier (le matériel
  est donc prêt à chaque démarrage) ;
- charge les overlays tout de suite (commande dtoverlay), sans redémarrer le Pi.
Plugin désactivé ou désinstallé : bloc retiré, overlays déchargés s'ils avaient été chargés à chaud ; chargés au
démarrage, ils restent jusqu'au prochain (le plugin arrêté ne s'en sert plus).

Seul le matériel ci-dessous est accepté, sur des broches fixées ici : un plugin ne choisit ni l'overlay, ni ses
paramètres, ni une broche du son (GPIO18 à 21 : I2S ; GPIO4 : horloge SCKI de la PCM1802).

- ir-tx : émetteur infrarouge sur GPIO12 (broche 32).
  Pi 2, 3 et 4 : pwm-ir-tx ; la porteuse vient du PWM matériel, et les fronts sont posés par un minuteur du noyau.
  Mesuré sur Pi 2 et Pi 3 : aucun débordement de la capture audio, même avec des rafales de 300 ms.
  L'autre pilote, gpio-ir-tx (bit-banging), coupe les interruptions pendant toute la trame. Au-delà de 100 ms,
  l'émetteur audio perdait des échantillons ; une trame NEC de 68 ms passait encore.
  Pi 5 : gpio-ir-tx, envoyé trame par trame, car l'overlay pwm-ir-tx ne vise pas le PWM de la puce RP1.
- ir-rx : récepteur infrarouge démodulé (TSOP382…, VS1838B) pour l'apprentissage, sur une broche prise dans un
  réglage du plugin parmi RX_PINS ; décodeurs du noyau coupés (rc-empty) : le plugin lit les durées brutes.
- bluetooth : adaptateur Bluetooth du Pi (intégré, ou clé USB), sans overlay. Tant qu'un plugin qui le déclare est
  activé : radio débloquée (rfkill, bloquée par défaut sur Raspberry Pi OS), bluez-alsa en émetteur A2DP seul
  (fichier BLUEALSA_DROPIN : avec le rôle récepteur en plus, un PC Windows prend le Pi pour un casque et refuse de
  l'écouter) et sans bluealsa-aplay (il jouerait sur le Pi le son qu'un téléphone lui enverrait). Plugin désactivé :
  rôles de bluez-alsa d'origine ; la radio reste débloquée, bluealsa-aplay reste arrêté. La qualité de l'encodeur
  SBC vient d'un réglage du plugin ({"bluetooth": {"setting": "CLÉ"}}) ; les codecs SBC, aptX, aptX HD et LDAC sont
  offerts quand bluez-alsa sait les coder (l'appareil et le plugin choisissent ensuite).
- zerotier : réseau privé ZeroTier, sans overlay : paquet, dépôt et service zerotier-one gérés par
  audiopitx_zerotier.py (le Pi devient joignable depuis les autres membres du réseau ZeroTier choisi).
"""
import os, re, subprocess, threading

TX_PIN = 12                                  # GPIO12, broche 32 : PWM0 (fonction ALT0) sur Pi 2 à 4
RX_PINS = (27, 22, 23, 24, 25, 5, 6, 16, 17, 26)
HARDWARE = {"ir-tx": "émetteur infrarouge (GPIO12, broche 32)", "ir-rx": "récepteur infrarouge",
            "bluetooth": "Bluetooth (intégré ou clé USB)",
            "zerotier": "réseau privé ZeroTier (service zerotier-one)"}
BLUEALSA_DROPIN = os.environ.get("AUDIOPITX_BLUEALSA_DROPIN",
                                 "/etc/systemd/system/bluealsa.service.d/audiopitx.conf")
# Qualité de l'encodeur SBC (débit en stéréo), choisie dans un réglage du plugin (« setting » de son « hardware »).
# Mesuré sur Pi 3 en Wi-Fi vers un PC : 10 coupures en 150 s en « high », 3 en « medium »
SBC_QUALITY = {"low": "213 kbit/s", "medium": "237 kbit/s", "high": "345 kbit/s", "xq": "452 kbit/s"}
# Codecs offerts aux appareils, s'ils sont compilés dans bluez-alsa (bluealsa --help ; sans -c, il n'offre que SBC).
BT_CODECS = ("SBC", "aptX", "aptX-HD", "LDAC")
BLUEALSA_TXT = """# AudioPiTx : géré par la page web tant qu'un plugin Bluetooth est activé, ne pas modifier.
# bluez-alsa en émetteur A2DP seul (le Pi envoie le son vers une enceinte, un casque ou un PC), SBC en « {sbc} ».
[Service]
ExecStart=
ExecStart=/usr/bin/bluealsa -S -p a2dp-source --sbc-quality={sbc}{codecs}
"""
MANAGED = ("pwm-ir-tx", "gpio-ir-tx", "gpio-ir")
BEGIN = "# AudioPiTx : matériel des plugins (bloc géré par la page web, ne pas modifier)"
END = "# AudioPiTx : fin du matériel des plugins"
CONFIG = os.environ.get("AUDIOPITX_BOOT_CONFIG")
DT = "/proc/device-tree"
LOCK = threading.Lock()
STATE = {"overlays": [], "reboot": False, "error": "", "bluetooth": False}


def run(*cmd, timeout=30):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:
        return 1, str(e)


def pin_label(pin):
    """« GPIO27 · broche 13 » (connecteur 40 broches)."""
    phys = {2: 3, 3: 5, 4: 7, 5: 29, 6: 31, 7: 26, 8: 24, 9: 21, 10: 19, 11: 23, 12: 32, 13: 33, 14: 8, 15: 10,
            16: 36, 17: 11, 18: 12, 19: 35, 20: 38, 21: 40, 22: 15, 23: 16, 24: 18, 25: 22, 26: 37, 27: 13}
    return f"GPIO{pin} · broche {phys.get(pin, '?')}"


def is_pi5():
    try:
        with open(os.path.join(DT, "compatible"), "rb") as f:
            return b"brcm,bcm2712" in f.read()
    except OSError:
        return False


def overlays_for(hw, conf):
    """Overlays d'un plugin activé : [(nom, ((paramètre, valeur), …))]. hw : son champ « hardware » vérifié,
    conf : ses réglages."""
    out = []
    if "ir-tx" in hw:
        out.append(("gpio-ir-tx", (("gpio_pin", str(TX_PIN)),)) if is_pi5()
                   else ("pwm-ir-tx", (("gpio_pin", str(TX_PIN)), ("func", "4"))))
    if "ir-rx" in hw:
        v = str(conf.get(hw["ir-rx"].get("pin") or "", "")).strip()
        if v in map(str, RX_PINS):
            out.append(("gpio-ir", (("gpio_pin", v), ("rc-map-name", "rc-empty"))))
    return out


def _node(name, params):
    """Nœud créé par l'overlay dans l'arbre des périphériques : présent qu'il ait été chargé au démarrage ou à chaud."""
    pin = int(dict(params).get("gpio_pin", 0))
    return {"pwm-ir-tx": "pwm-ir-transmitter", "gpio-ir-tx": f"gpio-ir-transmitter@{pin:x}",
            "gpio-ir": f"ir-receiver@{pin:x}"}[name]


def _line(name, params):
    return "dtoverlay=" + ",".join([name] + [f"{k}={v}" for k, v in params])


def config_path():
    for p in ([CONFIG] if CONFIG else []) + ["/boot/firmware/config.txt", "/boot/config.txt"]:
        if p and os.path.isfile(p):
            return p
    return None


MANAGED_RX = re.compile(r"\s*(\[all\]|dtoverlay=(gpio-ir-tx|pwm-ir-tx|gpio-ir)(,.*)?)?\s*")


def _without_block(txt):
    """Lignes de config.txt sans le bloc géré ici. Un repère de début sans fin (fichier modifié à la main) n'emporte
    que les lignes du bloc qui le suivent : effacer jusqu'au bout du fichier ôterait la carte son du Pi."""
    lines, keep, i = txt.splitlines(keepends=True), [], 0
    marks = [l.strip() for l in lines]
    while i < len(lines):
        if marks[i] == BEGIN:
            end = next((j for j in range(i + 1, len(lines)) if marks[j] in (BEGIN, END)), None)
            i += 1
            if end is not None and marks[end] == END:
                i = end + 1
            else:
                while i < len(lines) and MANAGED_RX.fullmatch(lines[i]):
                    i += 1
        elif marks[i] == END:                # fin orpheline
            i += 1
        else:
            keep.append(lines[i])
            i += 1
    return keep


def _write_block(wanted):
    """Bloc de config.txt à jour ; renvoie True s'il a changé. Fichier remplacé d'un coup (copie, puis renommage)."""
    path = config_path()
    if not path:
        raise OSError("config.txt introuvable")
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        old = f.read()
    new = "".join(_without_block(old)).rstrip("\n") + "\n"
    if wanted:
        # [all] : le bloc vaut pour tous les modèles, même placé après une section [pi4], [cm5]…
        new += "\n" + BEGIN + "\n[all]\n" + "".join(_line(n, p) + "\n" for n, p in wanted) + END + "\n"
    if new == old:
        return False
    tmp = path + ".audiopitx-tmp"
    with open(tmp, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(new)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    try:
        fd = os.open(os.path.dirname(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass                                 # partition FAT : le renommage suffit
    return True


def _runtime():
    """Overlays chargés à chaud : [(index, nom, ((paramètre, valeur), …))]."""
    code, out = run("dtoverlay", "-l")
    found = []
    for line in out.splitlines():
        m = re.match(r"^\s*(\d+):\s+(\S+)\s*(.*)$", line)
        if m:
            params = tuple(tuple(x.split("=", 1)) for x in m.group(3).split() if "=" in x)
            found.append((int(m.group(1)), m.group(2), params))
    return found


def apply(wanted):
    """Met le Pi dans l'état voulu : config.txt, puis overlays chargés ou retirés à chaud. Ne lève pas d'exception :
    l'état (STATE) dit ce qui reste à faire."""
    wanted = list(dict.fromkeys(wanted))
    with LOCK:
        err, reboot = [], False
        try:
            _write_block(wanted)
        except OSError as e:
            err.append(f"config.txt : {e}")
        if not os.path.isdir(DT):
            STATE.update(overlays=wanted, reboot=False, error="; ".join(err))
            return dict(STATE)
        # retire d'abord ce qui n'est plus voulu (ou plus avec ces paramètres), en commençant par le dernier chargé
        for idx, name, params in sorted(_runtime(), reverse=True):
            if name in MANAGED and (name, params) not in wanted:
                code, out = run("dtoverlay", "-r", str(idx))
                if code:
                    err.append(f"{name} : {out[-200:]}")
        for name, params in wanted:
            if os.path.exists(os.path.join(DT, _node(name, params))):
                continue                     # déjà là (chargé au démarrage ou à l'instant)
            code, out = run("dtoverlay", name, *[f"{k}={v}" for k, v in params])
            if code or not os.path.exists(os.path.join(DT, _node(name, params))):
                err.append(f"{name} : chargement à chaud impossible ({out[-200:] or 'sans message'}) : "
                           "redémarrer le Pi")
                reboot = True
        # chargés au démarrage mais plus voulus (ou sur une autre broche) : retirés au prochain démarrage seulement
        nodes = {_node(*w) for w in wanted}
        if any(node not in nodes for n in MANAGED for node in _present(n)):
            reboot = True
        STATE.update(overlays=wanted, reboot=reboot, error="; ".join(err))
        if err:
            print("Matériel des plugins :", STATE["error"], flush=True)
        return dict(STATE)


def _loaded(unit):
    code, out = run("systemctl", "show", "-p", "LoadState", "--value", unit)
    return not code and out.strip() == "loaded"


_bt_codecs = None


def bluealsa_codecs():
    """Codecs de BT_CODECS que ce bluez-alsa sait coder (ligne « a2dp-source: » de bluealsa --help)."""
    global _bt_codecs
    if _bt_codecs is None:
        _, out = run("bluealsa", "--help")
        m = re.search(r"a2dp-source:\s*([^\n]*)", out)
        if not m:
            return []                       # bluez-alsa pas (encore) installé : on redemandera
        have = {c.strip().lower() for c in m.group(1).split(",")}
        _bt_codecs = [c for c in BT_CODECS if c.lower() in have]
    return _bt_codecs


def bluetooth_apply(wanted, sbc=""):
    """Bluetooth prêt pour un plugin émetteur (wanted=True ; sbc : qualité SBC, « high » par défaut), ou bluez-alsa
    rendu à ses réglages d'origine. Ne lève pas d'exception : renvoie la liste des erreurs."""
    err, changed = [], False
    with LOCK:
        codecs = bluealsa_codecs() if wanted else []
        txt = BLUEALSA_TXT.format(sbc=sbc if sbc in SBC_QUALITY else "high",
                                  codecs="".join(f" -c {c}" for c in codecs if len(codecs) > 1))
        if wanted:
            code, out = run("rfkill", "unblock", "bluetooth")
            if code:
                err.append(f"rfkill : {out[-200:]}")
        if wanted and _loaded("bluealsa.service"):
            try:
                with open(BLUEALSA_DROPIN, encoding="utf-8", errors="replace") as f:
                    same = f.read() == txt
            except OSError:
                same = False
            if not same:
                try:
                    os.makedirs(os.path.dirname(BLUEALSA_DROPIN), exist_ok=True)
                    tmp = BLUEALSA_DROPIN + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        f.write(txt)
                    os.replace(tmp, BLUEALSA_DROPIN)
                    changed = True
                except OSError as e:
                    err.append(f"bluez-alsa : {e}")
            if _loaded("bluealsa-aplay.service"):
                code, out = run("systemctl", "is-enabled", "bluealsa-aplay.service")
                if out.strip() == "enabled" or run("systemctl", "is-active", "bluealsa-aplay.service")[1] == "active":
                    run("systemctl", "disable", "--now", "bluealsa-aplay.service")
        elif not wanted and os.path.exists(BLUEALSA_DROPIN):
            try:
                os.unlink(BLUEALSA_DROPIN)
                changed = True
            except OSError as e:
                err.append(f"bluez-alsa : {e}")
        if changed:
            run("systemctl", "daemon-reload")
            run("systemctl", "try-restart", "bluealsa.service")
        if wanted and _loaded("bluealsa.service"):
            run("systemctl", "start", "bluetooth.service", "bluealsa.service")
        STATE["bluetooth"] = bool(wanted)
    if err:
        print("Bluetooth des plugins :", "; ".join(err), flush=True)
    return err


def _present(name):
    """Nœuds de cet overlay présents dans l'arbre des périphériques."""
    try:
        entries = os.listdir(DT)
    except OSError:
        return []
    prefix = {"pwm-ir-tx": "pwm-ir-transmitter", "gpio-ir-tx": "gpio-ir-transmitter@", "gpio-ir": "ir-receiver@"}[name]
    return [e for e in entries if e == prefix or (prefix.endswith("@") and e.startswith(prefix))]
