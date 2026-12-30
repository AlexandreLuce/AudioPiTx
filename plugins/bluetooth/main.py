"""Émetteur Bluetooth : l'entrée ligne (après l'égaliseur) vers une enceinte, un casque ou un PC
Bluetooth, en A2DP par bluez-alsa (codec aptX HD, aptX ou SBC selon l'appareil et le réglage « Codec »).

Chaîne : flux commun du moteur (ap.Audio, 32 bits) -> ffmpeg (fréquence du codec ; 16 bits avec dither, ou
24 bits pour l'aptX HD) -> aplay -> bluez-alsa -> radio.

Choix selon l'appareil, une fois connecté (bluez-alsa PCM1.GetCodecs puis PCM1.SelectCodec) : le codec du réglage, ou
en automatique le meilleur que l'appareil accepte (BlueZ prend l'aptX quand l'appareil accepte aussi l'aptX HD) ; et
la fréquence de ce codec qui évite un rééchantillonnage fractionnaire : celle du moteur si l'appareil la prend, sinon
la plus haute qui la divise exactement (96 kHz -> 48 kHz, 88,2 -> 44,1). Sinon, celle que l'appareil a choisie. Le tampon d'aplay (réglage BUFFER_MS)
fixe l'essentiel du retard côté Pi ; si la lecture du flux commun prend plus de MAX_LAG_MS de retard (démarrage de la
liaison, Pi chargé), elle saute au son en cours.

Commandes (boutons de la carte) :
- Rechercher : 20 s de recherche (Bluetooth classique) ; les appareils audio vus s'ajoutent pour 10 minutes à la liste
  du réglage « Appareil », avec les appareils mémorisés (appairés : BlueZ les garde, même Pi éteint) ;
- réglage « Appareil » changé : le plugin redémarre, déconnecte l'appareil d'avant, puis connecte le nouveau (appairé
  d'abord s'il ne l'est pas) ;
- Appairer et connecter : le même appareil, si le premier essai a échoué ; il doit être en mode appairage (agent sans saisie : il répond oui aux confirmations, 0000 aux anciens appareils qui demandent un code) ;
  un PC Windows demande de confirmer ;
- Connecter, Déconnecter, Oublier : l'appareil choisi.

Le plugin tourne dans le même bac à sable que les autres (DynamicUser), mais sous un utilisateur système du nom de son
service, créé par la page web : le bus D-Bus ne connaît pas les utilisateurs créés à la volée par systemd.

La page web met le Bluetooth en service tant que le plugin est activé (« hardware » : « bluetooth ») : radio
débloquée, bluez-alsa en émetteur seul. Le plugin, lui, n'a aucun droit particulier : BlueZ se pilote par D-Bus
(busctl, bluetoothctl), bluez-alsa est ouvert au groupe audio.
"""
import fcntl, json, os, re, select, secrets, subprocess, threading, time

import audiopitx_plugin as ap


def clamp(v, lo, hi):
    return min(hi, max(lo, v))


DEVICE = (ap.setting("DEVICE", "") or "").strip()
AUTO = ap.setting("AUTO_CONNECT", True, bool)
BUFFER_MS = int(clamp(ap.setting("BUFFER_MS", 200, int), 40, 1000))
MAX_LAG = clamp(ap.setting("MAX_LAG_MS", 400, int), 100, 3000) / 1000
QUALITY = "swr" if ap.setting("QUALITY", "soxr") == "swr" else "soxr"
SBC = {"low": "basse, 213 kbit/s", "medium": "moyenne, 237 kbit/s", "high": "haute, 345 kbit/s"}.get(
    ap.setting("SBC_QUALITY", "medium"), "moyenne, 237 kbit/s")
# Codecs dans l'ordre du choix automatique (noms de bluez-alsa) ; LDAC seulement s'il est demandé (pas essayé).
AUTO_ORDER = ["aptX-HD", "aptX", "SBC"]
CODEC = ap.setting("CODEC", "auto")
CODEC = CODEC if CODEC in ("auto", "aptX-HD", "aptX", "SBC", "LDAC") else "auto"

A2DP_SINK = "0000110b-0000-1000-8000-00805f9b34fb"
MAC_RX = re.compile(r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$")
ANSI_RX = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\x01|\x02")
ENV = dict(os.environ, HOME=ap.RUN_DIR, LC_ALL="C.UTF-8")
RECONNECT_S = 30
MEMORY = os.path.join(ap.STATE_DIR, "appareils.json")   # dernier appareil choisi, noms des appareils vus
SEEN_S = 600                                     # appareil vu sans être appairé : gardé 10 min dans la liste
# Une connexion BlueZ peut durer plus que la page radio (5 s) : profils à négocier, appareil lent à répondre.
# busctl attend plus longtemps que BlueZ, sinon BlueZ continue seul et la demande suivante répond « In Progress ».
CONNECT_TIMEOUT_S = 60
F_SETPIPE_SZ = 1031

ERRORS = {"Transport endpoint is not connected": "le bus D-Bus refuse le plugin : page web d'AudioPiTx 2.28.0 ou "
                                                  "plus récente nécessaire (elle crée son utilisateur système), puis "
                                                  "réinstaller le plugin",
          "AuthenticationFailed": "appairage refusé (confirmation non donnée à temps ?)",
          "AuthenticationCanceled": "appairage annulé par l'appareil",
          "AuthenticationRejected": "appairage refusé par l'appareil",
          "AuthenticationTimeout": "pas de réponse de l'appareil pendant l'appairage",
          "ConnectionAttemptFailed": "appareil injoignable (éteint, hors de portée ou déjà connecté ailleurs)",
          "page-timeout": "appareil injoignable (éteint, hors de portée ou déjà connecté ailleurs)",
          "AlreadyExists": "déjà appairé",
          "InProgress": "opération déjà en cours",
          "In Progress": "opération déjà en cours",
          "AlreadyConnected": "déjà connecté",
          "Already Connected": "déjà connecté",
          "DoesNotExist": "appareil inconnu : le rechercher d'abord",
          "Blocked": "radio Bluetooth bloquée (rfkill) : désactiver puis réactiver le plugin",
          "NotReady": "adaptateur Bluetooth pas prêt",
          "profile-unavailable": "aucun profil audio commun : l'appareil n'accepte pas le son en A2DP, "
                                 "ou bluez-alsa ne tourne pas"}


def explain(msg):
    for k, v in ERRORS.items():
        if k in msg:
            return v
    return msg.strip().splitlines()[-1][:160] if msg.strip() else "erreur inconnue"


# ---------------------------------------------------------------- D-Bus (busctl)

def busctl(*args, timeout=10):
    """Sortie de busctl --system, ou (None, message d'erreur)."""
    try:
        r = subprocess.run(["busctl", "--system", f"--timeout={timeout}", *args], capture_output=True, text=True,
                           timeout=timeout + 5, env=ENV)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e)
    if r.returncode:
        return None, (r.stderr or r.stdout).strip()
    return r.stdout, ""


def managed(service, root):
    out, err = busctl("--json=short", "call", service, root, "org.freedesktop.DBus.ObjectManager",
                      "GetManagedObjects")
    if out is None:
        return None, err
    try:
        return json.loads(out)["data"][0], ""
    except (ValueError, KeyError, IndexError) as e:
        return None, f"réponse illisible ({e})"


def unv(props):
    return {k: (v.get("data") if isinstance(v, dict) else v) for k, v in props.items()}


NEEDED = ("Address", "Alias", "Paired", "Bonded", "Connected", "Class", "UUIDs", "RSSI")     # Device1, propriétés utilisées


def one_by_one():
    """Objets de BlueZ lus un par un, ou None. Certains appareils du voisinage (un trackpad Apple, par exemple) font
    échouer busctl (systemd 257 : « Failed to create new json object ») sur la liste entière : le plugin ne voyait plus
    aucun appareil, et croyait déconnecté celui qui jouait. L'appareil en cause est lu propriété par propriété."""
    out, _ = busctl("--list", "tree", "org.bluez")
    if out is None:
        return None
    objs = {}
    for path in out.split():
        m = re.fullmatch(r"/org/bluez/hci\d+(/dev(?:_[0-9A-F]{2}){6})?", path)
        if not m:
            continue
        iface = "org.bluez.Device1" if m.group(1) else "org.bluez.Adapter1"
        txt, _ = busctl("--json=short", "call", "org.bluez", path, "org.freedesktop.DBus.Properties", "GetAll", "s", iface)
        props = {}
        try:
            props = json.loads(txt)["data"][0] if txt else {}
        except (ValueError, KeyError, IndexError):
            pass
        for k in NEEDED if not props and m.group(1) else ():
            txt, _ = busctl("--json=short", "get-property", "org.bluez", path, iface, k)
            try:
                props[k] = json.loads(txt or "")
            except ValueError:                      # propriété absente (RSSI d'un appareil hors de portée)
                pass
        if props:
            objs[path] = {iface: props}
    return objs


def bluez():
    """Adaptateurs et appareils connus de BlueZ, ou (None, erreur)."""
    objs, err = managed("org.bluez", "/")
    if objs is None and "json" in err:
        objs = one_by_one()
    if objs is None:
        return None, err
    st = {"adapters": {}, "devices": {}}
    for path, ifs in objs.items():
        if "org.bluez.Adapter1" in ifs:
            st["adapters"][path] = dict(unv(ifs["org.bluez.Adapter1"]), path=path)
        if "org.bluez.Device1" in ifs:
            st["devices"][path] = dict(unv(ifs["org.bluez.Device1"]), path=path)
    return st, ""


def bluealsa_pcm(mac):
    """PCM de bluez-alsa vers cet appareil (lecture A2DP), ou None."""
    objs, _ = managed("org.bluealsa", "/org/bluealsa")
    tag = "dev_" + mac.upper().replace(":", "_")
    for path, ifs in (objs or {}).items():
        p = ifs.get("org.bluealsa.PCM1")
        if p and tag in path and "a2dp" in path.lower():
            v = unv(p)
            if v.get("Mode", "sink") == "sink":
                return dict(v, path=path)
    return None


def pcm_codecs(path):
    """Codecs que l'appareil accepte sur cette liaison et leurs fréquences (bluez-alsa PCM1.GetCodecs) :
    {codec: [fréquences en Hz]} (liste vide si bluez-alsa ne les donne pas), ou {}."""
    out, _ = busctl("--json=short", "call", "org.bluealsa", path, "org.bluealsa.PCM1", "GetCodecs")
    try:
        caps = json.loads(out)["data"][0] if out else {}
        return {c: sorted(int(r) for r in unv(v or {}).get("SupportedSampling") or []) for c, v in caps.items()}
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return {}


def pcm_rate(pcm):
    """Fréquence de la liaison (bluez-alsa 4.3 : Sampling ; avant : Rate), ou 0."""
    return int(pcm.get("Sampling") or pcm.get("Rate") or 0)


def best_rate(rates, eng):
    """Fréquence du codec à demander pour un moteur à `eng` Hz : la sienne si l'appareil la prend, sinon la plus haute
    qui la divise exactement (96 kHz -> 48 kHz, 88,2 -> 44,1 : rééchantillonnage d'un rapport entier) ; None : pas
    de préférence (fréquences ou moteur inconnus, aucune ne tombe juste), l'appareil garde la sienne."""
    exact = [r for r in rates or [] if r > 0 and eng and eng % r == 0]
    return max(exact) if exact else None


def wanted(pcm, eng):
    """(codec, fréquence ou None) voulus pour cette liaison, ou (None, None) : codec du réglage, ou en automatique le
    meilleur accepté par l'appareil ; fréquence selon best_rate()."""
    have = pcm.get("codecs") or {}
    if CODEC != "auto":
        codec = CODEC if CODEC in have else None
    else:
        codec = next((c for c in AUTO_ORDER if c in have), None)
    return (codec, best_rate(have.get(codec), eng)) if codec else (None, None)


def select_codec(path, codec, rate=None):
    """Change le codec de la liaison, et sa fréquence si rate (bluez-alsa PCM1.SelectCodec) ; renvoie "" ou
    l'erreur."""
    props = ["1", "Sampling", "u", str(rate)] if rate else ["0"]
    _, e = busctl("call", "org.bluealsa", path, "org.bluealsa.PCM1", "SelectCodec", "sa{sv}", codec, *props,
                  timeout=20)
    if e and rate:                                  # fréquence refusée : le codec quand même, à celle de l'appareil
        _, e2 = busctl("call", "org.bluealsa", path, "org.bluealsa.PCM1", "SelectCodec", "sa{sv}", codec, "0",
                       timeout=20)
        if not e2:
            ap.log(f"{codec_label(codec)} à {rate} Hz refusé ({explain(e)}) : fréquence choisie par l'appareil")
            return ""
    return explain(e) if e else ""


def pcm_bits(pcm):
    """Bits par échantillon du PCM de bluez-alsa (Format : signe, octets << 8, bits) : 16 (SBC, aptX) ou 24."""
    bits = int(pcm.get("Format") or 0) & 0xFF
    return bits if bits in (16, 24, 32) else 16


def codec_label(c):
    return {"aptX-HD": "aptX HD"}.get(c, c)


def is_audio(d):
    """Appareil qui reçoit du son (enceinte, casque, PC) : profil A2DP récepteur, ou classe audio/vidéo."""
    return A2DP_SINK in (d.get("UUIDs") or []) or (int(d.get("Class") or 0) >> 8 & 0x1F) == 0x04


def name(d):
    return d.get("Alias") or d.get("Name") or d.get("Address", "?")


def kept(d):
    """Appairage enregistré par BlueZ (Bonded). Connecter un appareil jamais appairé peut réussir avec une clé provisoire
    (« Paired: yes, Bonded: no », vu avec une enceinte B&W) : elle est perdue à la première coupure, ce n'est pas un
    appareil mémorisé. BlueZ avant 5.66 n'a pas Bonded : Paired."""
    return bool(d.get("Bonded", d.get("Paired")))


def find_target(st, wanted=None):
    """Appareil choisi dans le réglage DEVICE (ou wanted) : son adresse, ou son nom exact (sans tenir compte de la casse ; un nom
    qui ne fait que commencer pareil ne compte pas : « Volumio » ne doit pas prendre « Volumio2 »)."""
    wanted = DEVICE if wanted is None else wanted
    if not wanted or not st:
        return None
    devs = list(st["devices"].values())
    if MAC_RX.match(wanted):
        return next((d for d in devs if d.get("Address", "").upper() == wanted.upper()), None)
    q = wanted.casefold()
    hits = [d for d in devs if q in (str(d.get("Alias") or "").casefold(), str(d.get("Name") or "").casefold())]
    hits.sort(key=lambda d: (not kept(d), not is_audio(d), -(d.get("RSSI") or -999)))
    return hits[0] if hits else None


class Memory:
    """Noms des appareils vus (BlueZ oublie en 30 s un appareil non appairé, trop court pour le choisir dans la liste) et
    dernier appareil choisi, gardés dans un fichier : changer un réglage redémarre le plugin."""

    def __init__(self, path=MEMORY):
        self.path, self.last, self.seen = path, None, {}
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            self.last = d["last"] if isinstance(d.get("last"), str) else None
            for a, v in d["seen"].items():
                if MAC_RX.match(a) and isinstance(v[0], str) and isinstance(v[1], (int, float)):
                    self.seen[a] = [v[0][:80], v[1]]
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            pass                                    # première fois, ou fichier abîmé

    def save(self):
        try:
            with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"last": self.last, "seen": self.seen}, f, ensure_ascii=False)
            os.replace(self.path + ".tmp", self.path)
        except OSError as e:
            ap.log(f"Liste des appareils non enregistrée : {e}")

    def update(self, st, now=None):
        """Appareils audio vus par BlueZ ajoutés ; ceux d'il y a plus de 10 min, non appairés, oubliés. Le fichier n'est
        écrit que si la liste ou un nom change (carte SD)."""
        now, before = time.time() if now is None else now, {a: v[0] for a, v in self.seen.items()}
        paired = set()
        for d in (st or {}).get("devices", {}).values():
            a = d.get("Address", "").upper()
            if MAC_RX.match(a) and (is_audio(d) or kept(d)):
                self.seen[a] = [str(name(d))[:80], now]
                if kept(d):
                    paired.add(a)
        if st:
            self.seen = {a: v for a, v in self.seen.items()
                         if a in paired or a == DEVICE.upper() or 0 <= now - v[1] < SEEN_S}
        if {a: v[0] for a, v in self.seen.items()} != before:
            self.save()

    def label(self, value):
        """Nom à afficher pour la valeur du réglage (une adresse, ou un nom écrit à la main)."""
        return self.seen.get(value.upper(), [value])[0]

    def choices(self, st):
        """Liste du réglage « Appareil » : [adresse, texte], mémorisés d'abord."""
        by = {d.get("Address", "").upper(): d for d in (st or {}).get("devices", {}).values()}
        out, names = [], [v[0].casefold() for v in self.seen.values()]
        for a, (n, _) in self.seen.items():
            d = by.get(a, {})
            if st is None:                          # BlueZ injoignable : état inconnu, liste gardée
                out.append((False, n.casefold(), a, n))
                continue
            how = "mémorisé" if kept(d) else "à appairer"
            if d.get("Connected"):
                how += ", connecté"
            same = f" ({a})" if names.count(n.casefold()) > 1 else ""       # deux appareils du même nom
            out.append((not kept(d), n.casefold(), a, f"{n}{same} · {how}"))
        return [[a, t] for _, _, a, t in sorted(out)]


def call(path, iface, method, *args, timeout=30):
    """Appel D-Bus vers BlueZ ; renvoie "" ou le message d'erreur expliqué."""
    _, e = busctl("call", "org.bluez", path, iface, method, *args, timeout=timeout)
    return explain(e) if e else ""


def audio_up(dev):
    """Appareil connecté ET liaison son ouverte (PCM A2DP de bluez-alsa) : lu directement, l'état de la boucle
    principale peut dater de 5 s. Un appareil connecté pour un autre profil (télécommande…) ne compte pas."""
    out, _ = busctl("get-property", "org.bluez", dev["path"], "org.bluez.Device1", "Connected")
    return bool(out and out.split()[-1] == "true" and bluealsa_pcm(dev.get("Address", "")))


def connect_audio(dev):
    """Connecte la liaison son de l'appareil ; renvoie "" ou l'erreur expliquée.
    - seulement le profil A2DP récepteur (ConnectProfile) quand l'appareil l'annonce : un Device1.Connect essaie
      tous ses profils (source audio, télécommande…), ce qui peut durer longtemps ou échouer avec un appareil qui est
      aussi une source, comme un autre Pi ou un Volumio ;
    - « In Progress » (connexion déjà lancée par BlueZ, par l'appareil ou par un essai précédent) : on laisse
      l'opération en cours finir (20 s au plus), puis on réessaie une fois ;
    - liaison son déjà ouverte : rien à faire."""
    path = dev["path"]
    if audio_up(dev):
        return ""
    if A2DP_SINK in (dev.get("UUIDs") or []):
        args = ("org.bluez.Device1", "ConnectProfile", "s", A2DP_SINK)
    else:
        args = ("org.bluez.Device1", "Connect")
    err = ""
    for _ in range(2):
        _, e = busctl("call", "org.bluez", path, *args, timeout=CONNECT_TIMEOUT_S)
        if not e or "AlreadyConnected" in e or "Already Connected" in e:
            return ""
        err = explain(e)
        if "InProgress" not in e and "In Progress" not in e:
            break
        for _ in range(10):
            if ap.stopping.wait(2):
                return err
            if audio_up(dev):
                return ""
    return "" if audio_up(dev) else err


def adapter(st):
    return st["adapters"][sorted(st["adapters"])[0]] if st and st["adapters"] else None


# ---------------------------------------------------------------- bluetoothctl (recherche, appairage)

class Ctl:
    """Session bluetoothctl interactive, avec un agent sans saisie qui répond aux questions : oui pour l'appareil que
    l'on appaire, non à un autre qui demanderait à s'appairer pendant ce temps."""
    asked = False                           # appairage ou connexion demandé par nous dans cette session

    def __init__(self):
        self.p = subprocess.Popen(["bluetoothctl"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, env=ENV)
        self.buf = ""
        # bluetoothctl n'est relié à BlueZ qu'après un instant, et enregistre alors son propre agent, avec saisie : avant,
        # « agent NoInputNoOutput » échouait (« Failed to register agent object »)
        self.expect([r"Agent registered"], [], 5)
        self.send("agent off")
        self.expect([r"Agent unregistered"], [r"No agent"], 3)
        self.send("agent NoInputNoOutput")
        self.expect([r"Agent registered"], [r"Failed to register"], 3)
        self.send("default-agent")

    def send(self, line):
        self.asked = self.asked or line.startswith(("pair ", "connect "))
        self.p.stdin.write((line + "\n").encode())
        self.p.stdin.flush()

    def expect(self, ok, fail, timeout):
        """Attend un des motifs ok (renvoie True) ou fail (renvoie le texte de l'échec) ; répond aux questions."""
        end = time.monotonic() + timeout
        while time.monotonic() < end and not ap.stopping.is_set():
            r, _, _ = select.select([self.p.stdout], [], [], 0.5)
            if not r:
                continue
            chunk = os.read(self.p.stdout.fileno(), 4096)
            if not chunk:
                return "bluetoothctl s'est arrêté"
            self.buf += ANSI_RX.sub("", chunk.decode(errors="replace"))
            if re.search(r"\(yes/no\)", self.buf[-200:]):
                # « Accept pairing » : appairage demandé par l'autre appareil (BlueZ accepte seul celui que nous demandons)
                foreign = not self.asked or re.search(r"Accept pairing[^\n]*\(yes/no\)", self.buf[-200:])
                self.buf = self.buf.replace("(yes/no)", "(répondu)")
                self.send("no" if foreign else "yes")
            if re.search(r"Enter PIN code", self.buf[-200:]):
                self.buf = self.buf.replace("Enter PIN code", "(code donné)")
                self.send("0000" if self.asked else secrets.token_hex(4))    # code faux : refusé, sans bloquer la suite
            for f in fail:
                m = re.search(f + r"[^\n]*", self.buf)
                if m:
                    self.buf = self.buf[m.end():]
                    return m.group(0)
            for o in ok:
                m = re.search(o, self.buf)
                if m:
                    self.buf = self.buf[m.end():]
                    return True
        return "délai dépassé"

    def close(self):
        try:
            self.send("quit")
            self.p.wait(3)
        except Exception:
            self.p.kill()


def scan(seconds=20):
    """Recherche en Bluetooth classique seul (BR/EDR) : l'A2DP n'existe pas en Bluetooth basse consommation, et une
    recherche mixte voit moins bien les appareils classiques (un Volumio n'apparaissait pas en 20 s)."""
    try:
        subprocess.run(["bluetoothctl", "--timeout", str(seconds), "scan", "bredr"], capture_output=True,
                       timeout=seconds + 10, env=ENV)
        return ""
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)


def pair(seconds=25):
    """Cherche l'appareil du réglage s'il n'est pas déjà connu, l'appaire, l'approuve et le connecte, dans une même
    session bluetoothctl : BlueZ oublie au bout de 30 s un appareil vu mais pas appairé. Renvoie "" ou l'erreur."""
    c = Ctl()
    try:
        t = find_target(bluez()[0])
        if not t:
            c.send("scan bredr")
            end = time.monotonic() + seconds
            while not t and time.monotonic() < end and not ap.stopping.is_set():
                c.expect([], [], 1)                 # lit la sortie (et répond aux questions) en attendant
                t = find_target(bluez()[0])
            c.send("scan off")
            if not t:
                return f"« {MEM.label(DEVICE)} » introuvable : appareil allumé, en mode appairage, et à portée ?"
        mac, new = t["Address"], not kept(t)
        if new and t.get("Connected"):              # clé provisoire : BlueZ la garderait telle quelle tant que ça dure
            call(t["path"], "org.bluez.Device1", "Disconnect", timeout=15)
            ap.stopping.wait(2)
        if new:
            c.send(f"pair {mac}")
            r = c.expect([r"Pairing successful", r"AlreadyExists", r"Paired: yes"],
                         [r"Failed to pair", r"not available"], 75)
            if r is not True:
                return explain(r)
        c.send(f"trust {mac}")
        c.expect([r"trust succeeded", r"Trusted: yes"], [r"Failed"], 10)
        c.send(f"connect {mac}")
        r = c.expect([r"Connection successful", r"Connected: yes"], [r"Failed to connect"], 40)
        if r is not True:
            return explain(r)
        t = find_target(bluez()[0]) if new else None
        return "connecté, mais appairage pas enregistré par l'appareil : à refaire après une coupure" \
            if t and not kept(t) else ""
    finally:
        c.close()


def switch_to(previous):
    """Appareil changé dans les réglages : l'ancien est déconnecté, le nouveau connecté (appairé d'abord s'il ne l'est
    pas). Renvoie "" ou l'erreur."""
    st = bluez()[0]
    old, new = find_target(st, previous or ""), find_target(st)
    if old and old.get("Connected") and (not new or old["path"] != new["path"]):
        call(old["path"], "org.bluez.Device1", "Disconnect", timeout=15)
    if not DEVICE:
        return ""
    return connect_audio(new) if new and kept(new) else pair()


MEM = Memory()


# ---------------------------------------------------------------- envoi du son

def _pipe_small(fd):
    try:
        fcntl.fcntl(fd, F_SETPIPE_SZ, 4096)
    except OSError:
        pass


class Pipeline:
    """ffmpeg -> aplay vers bluez-alsa, pour un appareil, une fréquence du moteur et une du codec."""

    def __init__(self, mac, eng_rate, bt_rate, bits):
        self.key = (mac, eng_rate, bt_rate, bits)
        self.t0 = time.monotonic()
        self.log = os.path.join(ap.RUN_DIR, "aplay.log")
        r, w = os.pipe()
        _pipe_small(w)
        dev = f"bluealsa:DEV={mac},PROFILE=a2dp"
        if bits == 16:                              # SBC, aptX : 16 bits avec dither
            af = f"aresample=osr={bt_rate}:osf=s16:resampler={QUALITY}:dither_method=triangular"
            fmt, alsa = "s16le", "S16_LE"
        else:                                       # aptX HD (S24_LE) : 32 bits, ramenés à 24 par le greffon plug
            af = f"aresample=osr={bt_rate}:osf=s32:resampler={QUALITY}"
            fmt, alsa, dev = "s32le", "S32_LE", f"plug:'{dev}'"
        try:
            with open(self.log, "wb") as lf:
                self.aplay = subprocess.Popen(
                    ["aplay", "-D", dev, "-t", "raw", "-f", alsa, "-r", str(bt_rate), "-c", "2",
                     f"--buffer-time={BUFFER_MS * 1000}"], stdin=r, stdout=subprocess.DEVNULL, stderr=lf, env=ENV)
            try:
                self.ff = subprocess.Popen(
                    ["ffmpeg", "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer", "-f", "s32le",
                     "-ar", str(eng_rate), "-ac", "2", "-i", "pipe:0", "-af", af, "-f", fmt, "-flush_packets", "1",
                     "pipe:1"], stdin=subprocess.PIPE, stdout=w, stderr=subprocess.DEVNULL, env=ENV)
            except Exception:                       # ffmpeg pas lancé (mémoire…) : aplay ne reste pas seul
                self.aplay.kill()
                self.aplay.wait()
                raise
        finally:                                    # le tube n'appartient plus qu'aux deux programmes
            os.close(r)
            os.close(w)
        _pipe_small(self.ff.stdin.fileno())

    def write(self, data):
        self.ff.stdin.write(data)

    def alive(self):
        return self.ff.poll() is None and self.aplay.poll() is None

    def underruns(self):
        try:
            with open(self.log, "rb") as f:
                return f.read().count(b"underrun")
        except OSError:
            return 0

    def last_error(self):
        try:
            with open(self.log, "rb") as f:
                lines = [ln for ln in f.read().decode(errors="replace").splitlines() if ln.strip()
                         and "underrun" not in ln and not re.match(r"^\[\d+\] D: ", ln)]
            return lines[-1][:160] if lines else ""
        except OSError:
            return ""

    def close(self):
        for p in (self.ff, self.aplay):
            try:
                p.kill()
            except OSError:
                pass
        for p in (self.ff, self.aplay):
            try:
                p.wait(3)
            except Exception:
                pass


class Sender(threading.Thread):
    """Lit le flux commun et l'envoie tant qu'un appareil est prêt (want = (adresse, fréquence, bits du codec))."""

    def __init__(self):
        super().__init__(daemon=True)
        self.lock = threading.Lock()
        self.want = None
        self.pipe = None
        self.stats = {"skips": 0, "lag": 0.0, "since": None, "error": "", "underruns": 0, "eng_rate": None}

    def set_want(self, want):
        with self.lock:
            self.want = want
            if self.pipe and (want is None or (self.pipe.key[0],) + self.pipe.key[2:] != want):
                self._close("appareil déconnecté" if want is None else "")

    def _close(self, why=""):
        if self.pipe:
            self.stats["underruns"] += self.pipe.underruns()
            self.pipe.close()
            self.pipe = None
            self.stats["since"] = None
            if why:
                ap.log(f"Envoi arrêté : {why}")

    def run(self):
        last_pkt, retry_at = time.monotonic(), 0.0
        with ap.Audio(timeout=0.5, bits=32, block_ms=10) as audio:
            while not ap.stopping.is_set():
                with self.lock:
                    want = self.want
                if want is None:
                    time.sleep(0.3)
                    audio.reader.skip_to_live()
                    continue
                pkt = audio.read()
                now = time.monotonic()
                if pkt is None:
                    if now - last_pkt > 5:
                        with self.lock:
                            self._close("pas de son du moteur audio")
                    continue
                last_pkt = now
                lag = now - pkt.t
                self.stats["lag"] = lag
                self.stats["eng_rate"] = pkt.rate
                with self.lock:
                    p = self.pipe
                    if p and (p.key[1] != pkt.rate or not p.alive()):
                        err = p.last_error() if not p.alive() else ""
                        self._close(f"aplay ou ffmpeg arrêté ({err})" if err or not p.alive() else
                                    "fréquence du moteur changée")
                        if err:
                            self.stats["error"] = err
                            retry_at = now + 3
                        p = None
                    if p is None and now >= retry_at and self.want:
                        try:
                            mac, rate, bits = self.want
                            p = self.pipe = Pipeline(mac, pkt.rate, rate, bits)
                            self.stats["since"] = time.time()
                            self.stats["error"] = ""
                            ap.log(f"Envoi démarré : {pkt.rate} Hz -> {rate} Hz {bits} bits, tampon {BUFFER_MS} ms")
                        except OSError as e:
                            self.stats["error"] = str(e)
                            retry_at = now + 5
                            continue
                if p is None:
                    continue
                if lag > MAX_LAG:
                    audio.reader.skip_to_live()     # retard pris (démarrage de la liaison, Pi chargé) : on rattrape
                    self.stats["skips"] += 1
                    continue
                try:
                    p.write(pkt.pcm)
                except (BrokenPipeError, ValueError, OSError):
                    with self.lock:
                        if self.pipe is p:
                            err = p.last_error()
                            self._close(f"aplay ou ffmpeg arrêté ({err or 'sans message'})")
                            self.stats["error"] = err
                            retry_at = time.monotonic() + 3
            with self.lock:
                self._close()


# ---------------------------------------------------------------- boucle principale

def wifi_only():
    """Vrai si la route par défaut passe par le Wi-Fi (le Bluetooth intégré partage sa puce et sa bande)."""
    try:
        with open("/proc/net/route") as f:
            for line in f.readlines()[1:]:
                p = line.split()
                if len(p) > 2 and p[1] == "00000000":
                    return p[0].startswith("wl")
    except OSError:
        pass
    return False


class Jobs(threading.Thread):
    """Opérations longues (recherche, appairage, connexion) l'une après l'autre, hors de la boucle principale."""

    def __init__(self):
        super().__init__(daemon=True)
        self.cv = threading.Condition()
        self.queue, self.current, self.last = [], None, ""

    def add(self, name, fn, quiet=False):
        with self.cv:
            if self.current == name or any(n == name for n, _, _ in self.queue):
                return
            self.queue.append((name, fn, quiet))
            self.cv.notify()

    def busy(self):
        with self.cv:
            return self.current or (self.queue[0][0] if self.queue else None)

    def run(self):
        while not ap.stopping.is_set():
            with self.cv:
                while not self.queue and not ap.stopping.is_set():
                    self.cv.wait(1)
                if ap.stopping.is_set():
                    return
                name, fn, quiet = self.queue.pop(0)
                self.current = name
            try:
                msg = fn()
            except Exception as e:                  # une opération ratée ne doit pas arrêter le plugin
                msg = str(e)
            if msg and not quiet:
                ap.log(f"{name} : {msg}")
            if not quiet or not msg:
                self.last = f"{name} : {msg or 'fait'}"
            with self.cv:
                self.current = None


def main():
    sender, jobs = Sender(), Jobs()
    sender.start()
    jobs.start()
    st, err, t_state, t_try, t_power = None, "", 0.0, 0.0, 0.0
    pcm, t_pcm, pcm_for, codecs_for, tried = None, 0.0, None, None, set()
    was_connected, wifi = None, wifi_only()
    if DEVICE != (MEM.last or ""):                  # choisi à l'instant dans les réglages
        previous, MEM.last = MEM.last, DEVICE
        MEM.save()
        jobs.add("Changement d'appareil", lambda: switch_to(previous))
    ap.log(f"Appareil : {MEM.label(DEVICE) or '(aucun choisi)'}, reconnexion automatique {'oui' if AUTO else 'non'}, "
           f"tampon {BUFFER_MS} ms, rattrapage au-delà de {int(MAX_LAG * 1000)} ms, rééchantillonnage {QUALITY}")
    if wifi:
        ap.log("Pi relié en Wi-Fi : le Bluetooth intégré partage la puce et la bande des 2,4 GHz, les flux réseau "
               "peuvent en souffrir (mesuré sur Pi 3 : ping irrégulier, flux 96 kHz / 24 bits très perturbé)")
    while not ap.stopping.is_set():
        now = time.monotonic()
        if now - t_state >= (5 if sender.stats["since"] else 2):
            t_state = now
            st, err = bluez()
            MEM.update(st)
        ad = adapter(st)
        target = find_target(st)

        cmd = ap.command()
        if cmd:
            ap.log(f"Commande : {cmd}")
            if cmd == "scan":
                jobs.add("Recherche", lambda: scan(20))
            elif not DEVICE:
                jobs.last = "choisir d'abord l'appareil (réglage « Appareil »)"
            elif cmd == "pair":
                jobs.add("Appairage", pair)
            elif cmd in ("connect", "disconnect", "forget") and not target:
                jobs.last = f"« {MEM.label(DEVICE)} » pas vu : « Rechercher », ou « Appairer et connecter »"
            elif cmd == "connect":
                jobs.add("Connexion", lambda d=dict(target): connect_audio(d) if kept(d) or d.get("Connected") else pair())
            elif cmd == "disconnect":
                sender.set_want(None)
                jobs.add("Déconnexion", lambda p=target["path"]: call(p, "org.bluez.Device1", "Disconnect",
                                                                       timeout=15))
            elif cmd == "forget" and ad:
                sender.set_want(None)
                jobs.add("Oubli", lambda p=target["path"], a=ad["path"]: call(a, "org.bluez.Adapter1", "RemoveDevice",
                                                                              "o", p, timeout=15))
            t_state = 0

        # adaptateur éteint : on l'allume (la radio est débloquée par la page web)
        if ad and not ad.get("Powered") and now - t_power > 10:
            t_power = now
            _, e = busctl("set-property", "org.bluez", ad["path"], "org.bluez.Adapter1", "Powered", "b", "true")
            if e:
                err = explain(e)
            t_state = 0

        connected = bool(target and target.get("Connected"))
        if connected != was_connected and was_connected is not None:
            ap.log(f"{name(target) if target else MEM.label(DEVICE)} {'connecté' if connected else 'déconnecté'}")
        was_connected = connected

        # reconnexion automatique
        if (AUTO and target and kept(target) and not connected and ad and ad.get("Powered")
                and not jobs.busy() and now - t_try > RECONNECT_S):
            t_try = now
            jobs.add("Reconnexion", lambda d=dict(target): connect_audio(d), quiet=True)

        if not connected:
            pcm, pcm_for, codecs_for, tried = None, None, None, set()
        elif pcm_for != target["Address"] or not pcm or now - t_pcm >= 10:
            codecs = pcm.get("codecs") if pcm and codecs_for == target["Address"] else None
            pcm, pcm_for, t_pcm = bluealsa_pcm(target["Address"]), target["Address"], now
            if pcm:
                if codecs is None:                  # une fois par connexion
                    codecs, codecs_for = pcm_codecs(pcm["path"]), target["Address"]
                pcm["codecs"] = codecs

        # codec et fréquence choisis selon l'appareil (voir en tête) ; chaque choix n'est essayé qu'une fois par
        # connexion : un appareil qui le refuse garde le sien
        switching = False
        if pcm and not jobs.busy():
            eng = int((ap.level() or {}).get("rate") or sender.stats.get("eng_rate") or 0)
            codec, rate = wanted(pcm, eng)
            if codec and (codec != pcm.get("Codec") or rate and rate != pcm_rate(pcm)) and (codec, rate) not in tried:
                tried.add((codec, rate))
                switching = True
                jobs.add(f"Codec {codec_label(codec)}" + (f" {fr(rate / 1000, 1)} kHz" if rate else ""),
                         lambda p=pcm["path"], c=codec, r=rate: select_codec(p, c, r))
        if switching or (jobs.busy() or "").startswith("Codec"):
            sender.set_want(None)                   # le PCM change de format : on le relit jusqu'à la fin
            t_pcm = 0
        else:
            sender.set_want((target["Address"], pcm_rate(pcm) or 44100, pcm_bits(pcm)) if pcm else None)

        publish(st, err, ad, target, connected, pcm, sender, jobs, wifi)
        ap.stopping.wait(1)


def fr(x, d=0):
    return f"{x:.{d}f}".replace(".", ",")


def publish(st, err, ad, target, connected, pcm, sender, jobs, wifi):
    s = sender.stats
    items, ok = {}, True
    if st is None:
        text, ok = f"BlueZ injoignable : {explain(err)}", False
    elif not ad:
        text, ok = ("Aucun adaptateur Bluetooth (Bluetooth intégré coupé par dtoverlay=disable-bt, ou clé USB "
                    "absente ou non reconnue)"), False
    elif not ad.get("Powered"):
        text, ok = f"Adaptateur éteint{' : ' + err if err else ''}", False
    elif not DEVICE:
        text, ok = "« Rechercher », puis choisir l'appareil dans le réglage « Appareil » et « Appliquer »", None
    elif not target:
        text, ok = f"« {MEM.label(DEVICE)} » pas vu : le mettre en mode appairage, puis « Appairer et connecter »", None
    elif not connected and not kept(target):
        text, ok = f"{name(target)} vu, pas appairé : le mettre en mode appairage, puis « Appairer et connecter »", None
    elif not connected:
        text, ok = (f"{name(target)} appairé, non connecté (reconnexion automatique)" if AUTO
                    else f"{name(target)} appairé, non connecté"), None
    elif not pcm:
        text, ok = f"{name(target)} connecté, sans liaison audio A2DP (bluez-alsa ?)", False
    elif s["since"]:
        text = f"Envoi vers {name(target)}"
    else:
        text, ok = f"{name(target)} prêt" + (f" : {s['error']}" if s["error"] else ", en attente du son"), \
            (False if s["error"] else None)
    if ad:
        items["Adaptateur"] = f"{ad.get('Address', '?')}{'' if ad.get('Powered') else ' (éteint)'}"
    if pcm:
        delay = int(pcm.get("Delay") or 0) / 10
        codec = pcm.get("Codec", "SBC")
        items["Codec"] = (f"{codec_label(codec)}{' (' + SBC + ')' if codec == 'SBC' else ''} · "
                          f"{fr((pcm_rate(pcm) or 44100) / 1000, 1)} kHz / {pcm_bits(pcm)} bits")
        if pcm.get("codecs"):
            items["Codecs de l'appareil"] = ", ".join(
                codec_label(c) + (f" ({' / '.join(fr(r / 1000, 1) for r in rs)} kHz)" if rs else "")
                for c, rs in sorted(pcm["codecs"].items(), key=lambda kv: (kv[0] not in AUTO_ORDER,
                                                                          (AUTO_ORDER + [kv[0]]).index(kv[0]))))
        if s["since"]:
            est = s["lag"] * 1000 + BUFFER_MS + delay
            items["Retard estimé"] = (f"≈ {fr(est)} ms (lecture {fr(s['lag'] * 1000)} ms, tampon {BUFFER_MS} ms, "
                                      f"appareil {fr(delay)} ms)")
            items["Rattrapages"] = s["skips"]
            und = s["underruns"] + (sender.pipe.underruns() if sender.pipe else 0)
            items["Tampon vide (aplay)"] = und
    if jobs.busy():
        items["En cours"] = jobs.busy() + "…"
    elif jobs.last:
        items["Dernière opération"] = jobs.last
    if target and not target.get("Connected") and target.get("RSSI"):
        items["Réception"] = f"{target['RSSI']} dBm" + (" : faible, rapprocher l'appareil" if target["RSSI"] < -80 else "")
    if connected and not kept(target):
        items["Appairage"] = "provisoire, perdu à la première coupure : mode appairage, puis « Appairer et connecter »"
    if wifi:
        items["Attention"] = "Pi en Wi-Fi : le Bluetooth gêne les flux réseau"
    ap.status(text, ok, data={"connected": bool(connected), "streaming": bool(s["since"])},
              choices={"DEVICE": MEM.choices(st)}, **items)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        pass
