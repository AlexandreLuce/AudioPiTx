"""Aide à l'écriture des plugins AudioPiTx (bibliothèque standard uniquement).

Un plugin tourne comme service systemd « audiopitx-plugin-ID », sous un utilisateur sans droits créé pour lui
(DynamicUser). Ce module est dans son PYTHONPATH :

    import audiopitx_plugin as ap

    ap.setting("SEUIL_DB", -50, float)     # réglage saisi dans la page web (variable d'environnement)
    ap.level()                             # niveaux publiés par l'émetteur (20 fois par seconde), ou None
    ap.status("Signal présent", ok=True, Niveau="-12 dBFS")   # état affiché dans la page web
    ap.command()                           # bouton d'action pressé dans la page web, ou None
    with ap.Audio() as audio:              # copie du flux audio (après l'égaliseur)
        for pkt in audio:                  # pkt.pcm : octets PCM entrelacés (16 ou 24 bits, petit-boutiste)
            ...
    ap.stopping                            # threading.Event, levé à l'arrêt du service (SIGTERM)

Dossiers : ap.STATE_DIR (données conservées, /var/lib/private/audiopitx-plugin-ID), ap.RUN_DIR (tmpfs).
"""
import json, os, signal, socket, threading, time
from collections import namedtuple

__version__ = "1.0.1"

PLUGIN_ID = os.environ.get("AUDIOPITX_PLUGIN_ID", "dev")
PLUGIN_DIR = os.environ.get("AUDIOPITX_PLUGIN_DIR") or os.getcwd()
STATE_DIR = os.environ.get("STATE_DIRECTORY") or os.path.join(PLUGIN_DIR, ".state")
RUN_DIR = os.environ.get("RUNTIME_DIRECTORY") or os.path.join(PLUGIN_DIR, ".run")
SHM = os.environ.get("AUDIOPITX_SHM", "/dev/shm")
LEVEL = os.path.join(SHM, "audiopitx-level")
MONITOR = os.path.join(SHM, f"audiopitx-monitor-plugin-{PLUGIN_ID}")
STATUS = os.path.join(RUN_DIR, "status.json")
CMD = os.path.join(RUN_DIR, "cmd")

# Fréquences VBAN (index dans l'en-tête de paquet)
VBAN_RATES = (6000, 12000, 24000, 48000, 96000, 192000, 384000, 8000, 16000, 32000, 64000, 128000,
              256000, 512000, 11025, 22050, 44100, 88200, 176400, 352800, 705600)

stopping = threading.Event()


def _on_term(*_):
    stopping.set()
    raise SystemExit(0)


try:
    signal.signal(signal.SIGTERM, _on_term)
except ValueError:                          # importé hors du fil principal
    pass

for _d in (STATE_DIR, RUN_DIR):
    try:
        os.makedirs(_d, exist_ok=True)
    except OSError:
        pass


def log(*args):
    """Message dans le journal du plugin (visible dans la page web)."""
    print(*args, flush=True)


def setting(key, default=None, cast=str):
    """Réglage du plugin (déclaré dans plugin.json, saisi dans la page web). cast : str, int, float ou bool."""
    v = os.environ.get(key)
    if v is None or v == "":
        return default
    try:
        if cast is bool:
            return v.strip().lower() in ("1", "true", "yes", "oui", "on")
        return cast(v)
    except (TypeError, ValueError):
        return default


def _write_atomic(path, txt):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:            # état en UTF-8 quelle que soit la langue du système
        f.write(txt)
    os.replace(tmp, path)


def status(text="", ok=True, **items):
    """État affiché dans la carte du plugin : une phrase, une couleur (ok=True vert, False orange,
    None gris) et des lignes « clé : valeur ». La page le considère périmé au bout de 30 s : le
    republier régulièrement (même inchangé) si le plugin vit longtemps sans changement."""
    data = {"t": time.time(), "text": str(text), "ok": ok,
            "items": [[str(k).replace("_", " "), str(v)] for k, v in items.items()]}
    try:
        _write_atomic(STATUS, json.dumps(data, ensure_ascii=False))
    except OSError as e:
        log("État non publié :", e)


def command():
    """Action demandée depuis la page web (identifiant déclaré dans plugin.json « actions »), ou None."""
    try:
        with open(CMD) as f:
            act = f.read().strip()
        os.unlink(CMD)
        return act or None
    except OSError:
        return None


def level():
    """Dernier relevé de l'émetteur (None s'il est arrêté). Champs utiles : rate, bits, ch, stall
    (1 = pas de signal I2S), « in » et « out » : [[crête dBFS, efficace dBFS, saturation], [canal droit]]."""
    try:
        with open(LEVEL) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or time.time() - d.get("t", 0) > 2.5:
        return None
    return d


def peak_db(lv=None, which="out"):
    """Crête des deux canaux en dBFS (-120 sans signal ou émetteur arrêté)."""
    lv = level() if lv is None else lv
    try:
        return -120.0 if lv.get("stall") else max(lv[which][0][0], lv[which][1][0])
    except (AttributeError, IndexError, KeyError, TypeError):
        return -120.0


Packet = namedtuple("Packet", "pcm rate bits ch frames seq")


class Audio:
    """Copie du flux de l'émetteur (paquets VBAN déjà égalisés, ~2,5 ms chacun à 96 kHz).

    Itérer donne des Packet ; quand l'émetteur est arrêté, l'itération attend (timeout : renvoie None
    toutes les `timeout` secondes pour laisser le plugin faire autre chose)."""

    def __init__(self, timeout=1.0):
        self.timeout = timeout
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 19)
        self.sock.settimeout(timeout)
        self.port = self.sock.getsockname()[1]
        self.closed = threading.Event()
        self._announce()
        threading.Thread(target=self._keep, daemon=True).start()

    def _announce(self):
        try:
            _write_atomic(MONITOR, f"{self.port}\n")
        except OSError as e:
            log("Demande de flux impossible :", e)

    def _keep(self):                        # l'émetteur coupe la copie si le fichier a plus de 3 s
        while not self.closed.wait(1.0):
            self._announce()

    def read(self):
        """Prochain paquet, ou None au bout de `timeout` secondes sans son."""
        while True:
            try:
                data = self.sock.recv(2048)
            except socket.timeout:
                return None
            if len(data) < 28 or data[:4] != b"VBAN" or data[4] & 0xE0:   # protocole audio seulement
                continue
            sr = data[4] & 0x1F
            ch = data[6] + 1
            bits = {1: 16, 2: 24}.get(data[7] & 0x07)
            if bits is None or sr >= len(VBAN_RATES):
                continue
            pcm = data[28:]
            return Packet(pcm, VBAN_RATES[sr], bits, ch, len(pcm) // (ch * bits // 8),
                          int.from_bytes(data[24:28], "little"))

    def __iter__(self):
        while not self.closed.is_set():
            yield self.read()

    def close(self):
        self.closed.set()
        try:
            os.unlink(MONITOR)
        except OSError:
            pass
        self.sock.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
