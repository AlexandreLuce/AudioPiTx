"""Enregistreur : l'entrée ligne (après l'égaliseur) en fichiers WAV ou FLAC, sur la carte SD ou sur une clé USB,
téléchargeables depuis une petite page web.

Exemple de plugin AudioPiTx : copie du flux audio (ap.Audio), niveaux, actions, clé USB (ap.usb) et page web à lui.

Commandes, depuis la carte du plugin ou sa page, sans arrêter le plugin :
- Démarrer : enregistre tout de suite, dans tous les modes, jusqu'à « Arrêter » ;
- Arrêter : termine le fichier en cours ; en automatique, le suivant commence au prochain son après un silence ;
- Nouveau fichier : termine le fichier en cours et continue aussitôt dans un nouveau ;
- Automatique : suspendre / reprendre le démarrage sur le son (le réglage « Démarrage » donne l'état au lancement) ;
- Éjecter la clé USB : fichier en cours fermé, puis clé démontée par la page web (elle peut alors être retirée).

Sur clé USB, si elle est éjectée ou retirée pendant un enregistrement, le fichier est fermé et l'enregistreur
revient à l'arrêt (automatique suspendu) ; rien n'est alors écrit sur la carte SD à sa place.

Toutes les 5 secondes, ce qui est enregistré est écrit pour de bon sur la carte ou la clé (classe Safe) : une coupure de
courant ou une clé arrachée ne coûte que les dernières secondes.
"""
import collections, errno, html, os, re, shutil, struct, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import audiopitx_plugin as ap

MODE = ap.setting("MODE", "signal")
STORAGE = "usb" if ap.setting("STORAGE", "sd") == "usb" else "sd"
FORMAT = "wav" if ap.setting("FORMAT", "flac") == "wav" else "flac"
FLAC_LEVEL = min(8, max(0, ap.setting("FLAC_LEVEL", 5, int)))
THRESHOLD = ap.setting("THRESHOLD_DB", -50.0, float)
SILENCE_STOP = ap.setting("SILENCE_STOP", 30.0, float)
PREROLL = min(10.0, max(0.0, ap.setting("PREROLL", 2.0, float)))
MAX_SECONDS = ap.setting("MAX_MINUTES", 60.0, float) * 60
MAX_BYTES = int(ap.setting("MAX_GB", 8.0, float) * 1e9)
MIN_FREE = int(ap.setting("MIN_FREE_MB", 500.0, float) * 1e6)
# Taille d'un fichier : sous 4 Gio, limite d'un fichier WAV (tailles sur 32 bits) et des clés en FAT32 ; au-delà,
# l'enregistrement continue dans un nouveau fichier (720 min en WAV 96 kHz · 24 bits : près de 25 Go). Et la moitié de la place permise au plus : un seul fichier n'efface jamais tous les anciens
FILE_MAX = min(4_000_000_000, MAX_BYTES // 2)
RETRY_S = 30.0                              # s avant un nouvel essai sur une carte SD qui refuse l'écriture
SAFE_S = 5.0                                # s entre deux écritures forcées sur le support
WEB_PORT = ap.setting("WEB_PORT", 8940, int)
SD_DIR = os.path.join(ap.STATE_DIR, "enregistrements")
USB_SUB = "Enregistrements"                 # dans le dossier AudioPiTx de la clé
SUPPORTS = ("sd", "usb")
SUP_NAME = {"sd": "carte SD", "usb": "clé USB"}
NAME_RX = re.compile(r"^rec-\d{8}-\d{6}(-\d{1,3})?\.(wav|flac)$")
COMMANDS = ("start", "stop", "split", "auto_on", "auto_off", "eject", "usb_mount")
USB_TXT = {"none": "aucune branchée", "ejecting": "éjection en cours…", "ejected": "éjectée : elle peut être retirée",
           "removed": "retirée sans être éjectée"}


def fr(x, d=0):
    """Nombre à la française : espace insécable pour les milliers, virgule décimale."""
    return f"{x:,.{d}f}".replace(",", "\u00a0").replace(".", ",")


def frg(x):
    return f"{x:g}".replace(".", ",").replace("-", "\u2212")


USB = {"info": {"state": "none"}}           # dernier état de la clé, relu 4 fois par seconde (ap.usb)


def usb_dir():
    d = USB["info"].get("dir")
    return os.path.join(d, USB_SUB) if d else None


def sup_dir(sup):
    """Dossier des enregistrements sur ce support, ou None (clé absente, éjectée…)."""
    return SD_DIR if sup == "sd" else usb_dir()


def usb_label(info=None):
    u = info or USB["info"]
    name = u.get("label") or u.get("model") or "sans nom"
    return f"« {name} »" + (f" ({u['fs_name']})" if u.get("fs_name") else "")


def usb_text(info=None):
    """État de la clé en quelques mots, pour la page et la carte du plugin."""
    u = info or USB["info"]
    if usb_dir():
        return f"{fr(u['free'] / 1e9, 1)} Go libres sur {fr(u['total'] / 1e9, 1)} Go · {usb_label(u)}"
    return USB_TXT.get(u.get("state"), u.get("msg") or u.get("state") or "inutilisable")


def free_bytes(d):
    try:
        return shutil.disk_usage(d).free
    except OSError:
        return None


def new_name(d, ext):
    """Nom horodaté ; suffixe -2, -3… si un fichier de la même seconde existe (nouveau fichier demandé)."""
    base = time.strftime("rec-%Y%m%d-%H%M%S")
    name, n = f"{base}.{ext}", 1
    while os.path.exists(os.path.join(d, name)):
        n += 1
        name = f"{base}-{n}.{ext}"
    return name


class Safe:
    """Écrit pour de bon le fichier en cours, à intervalles réguliers. Sans cela, Linux garde jusqu'à 30 s de son en
    mémoire, et le nom du fichier avec : après une clé arrachée, il ne restait rien. Dans un fil à part : une clé lente
    peut mettre plusieurs secondes, et le son continue d'arriver. Le fichier est ouvert le temps de l'écriture seulement :
    rien ne retient la clé quand on l'éjecte."""
    FATAL = (errno.EIO, errno.ENOSPC, errno.EROFS, errno.ENODEV, errno.ENXIO)

    def __init__(self):
        self.jobs, self.job = collections.deque(), threading.Event()
        self.error = None                   # (fichier, exception), lue par la boucle d'enregistrement
        self.named = None                   # fichier dont le nom est déjà écrit dans le dossier
        threading.Thread(target=self.run, daemon=True).start()

    def ask(self, rec):
        if rec not in self.jobs:            # clé lente : la demande d'avant attend encore
            self.jobs.append(rec)
        self.job.set()

    def run(self):
        while True:
            self.job.wait()
            self.job.clear()
            while self.jobs:
                rec = self.jobs.popleft()
                try:
                    self.force(rec)
                except OSError as e:
                    if e.errno in self.FATAL:   # support plein, arraché ou en panne ; le reste (fichier effacé…) est sans suite
                        self.error = rec, e

    def force(self, rec):
        for path in [rec.path] + ([rec.dir] if self.named != rec.path else []):
            fd = os.open(path, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        self.named = rec.path


class Wav:
    """Fichier WAV dont l'en-tête est mis à jour toutes les 5 s : lisible même après une coupure de courant."""
    kind = "WAV"

    def __init__(self, rate, bits, ch, sup):
        self.rate, self.bits, self.ch, self.sup, self.dir = rate, bits, ch, sup, sup_dir(sup)
        os.makedirs(self.dir, exist_ok=True)
        self.name = new_name(self.dir, "wav")
        self.path = os.path.join(self.dir, self.name)
        self.f = open(self.path, "wb", buffering=1 << 16)
        self.size = 0
        self._header()

    def _header(self):
        ba = self.ch * self.bits // 8
        self.f.write(b"RIFF" + struct.pack("<I", 36 + self.size) + b"WAVEfmt "
                     + struct.pack("<IHHIIHH", 16, 1, self.ch, self.rate, self.rate * ba, ba, self.bits)
                     + b"data" + struct.pack("<I", self.size))

    def write(self, pcm):
        self.f.write(pcm)
        self.size += len(pcm)

    def sync(self):
        """Donne au système tout ce qui est enregistré, en-tête à jour (avant l'écriture forcée)."""
        self.f.seek(0)
        self._header()
        self.f.seek(0, 2)
        self.f.flush()

    def seconds(self):
        return self.size / (self.rate * self.ch * self.bits // 8)

    def disk(self):
        return 44 + self.size

    def close(self):
        try:
            self.sync()
        finally:
            try:                            # support disparu : le fichier est fermé quand même (clé libérée)
                self.f.close()
            except OSError:
                pass
        ap.log(f"Fichier {self.name} terminé : {fr(self.seconds() / 60, 1)} min, {fr(self.disk() / 1e6)} Mo")


class Flac:
    """Fichier FLAC (sans perte, environ deux fois plus petit qu'un WAV), encodé au fil de l'eau par le programme
    flac (paquet Debian installé avec le plugin). Après une coupure de courant, le fichier reste lisible (sa
    durée totale n'est simplement pas inscrite dans l'en-tête)."""
    kind = "FLAC"

    def __init__(self, rate, bits, ch, sup):
        self.rate, self.bits, self.ch, self.sup, self.dir = rate, bits, ch, sup, sup_dir(sup)
        os.makedirs(self.dir, exist_ok=True)
        self.name = new_name(self.dir, "flac")
        self.path = os.path.join(self.dir, self.name)
        self.size = 0
        self.p = subprocess.Popen(
            ["flac", "--silent", "--force", f"-{FLAC_LEVEL}", "--force-raw-format", "--endian=little",
             "--sign=signed", f"--channels={ch}", f"--bps={bits}", f"--sample-rate={rate}",
             f"--tag=DATE={time.strftime('%Y-%m-%dT%H:%M:%S')}", "--tag=ENCODER=AudioPiTx (plugin Enregistreur)",
             "-o", self.path, "-"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    def write(self, pcm):
        self.p.stdin.write(pcm)
        self.size += len(pcm)

    def sync(self):
        pass                                # flac écrit au fil de l'eau

    def seconds(self):
        return self.size / (self.rate * self.ch * self.bits // 8)

    def disk(self):
        try:
            return os.path.getsize(self.path)
        except OSError:
            return 0

    def close(self):
        try:
            err = self.p.communicate(timeout=20)[1]          # ferme l'entrée : flac termine le fichier
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
            err = b"flac ne termine pas"
        except OSError as e:                                 # flac déjà arrêté (support disparu)
            self.p.kill()
            self.p.wait()
            err = str(e).encode()
        if self.p.returncode:
            ap.log(f"flac : erreur {self.p.returncode} pour {self.name} : {err.decode(errors='replace')[-300:]}")
        raw = self.size + 44
        ap.log(f"Fichier {self.name} terminé : {fr(self.seconds() / 60, 1)} min, {fr(self.disk() / 1e6)} Mo"
               f" ({100 * self.disk() / raw:.0f} % du WAV)" if raw > 44 else f"Fichier {self.name} vide")


def recordings(d):
    if not d:
        return []
    try:
        names = sorted(n for n in os.listdir(d) if NAME_RX.match(n))
    except OSError:
        return []
    out = []
    for n in names:
        try:
            out.append((n, os.path.getsize(os.path.join(d, n))))
        except OSError:
            pass
    return out


SENDING = []                                # chemins des enregistrements en cours de téléchargement


def cleanup(d, sup, current="", need=0):
    """Efface les plus anciens enregistrements du dossier d au-delà de la place permise, ou pour rendre need octets à un
    support presque plein ; jamais le fichier en cours, ni un fichier en téléchargement (sa place ne serait pas rendue).
    Si tout effacer ne rendait pas need octets (support rempli par autre chose), rien n'est effacé pour cela."""
    recs = recordings(d)
    total = sum(s for _, s in recs)
    old = [(n, s) for n, s in recs if n != current and os.path.join(d, n) not in SENDING]
    if need > sum(s for _, s in old):
        need = 0
    for n, s in old:
        if total <= MAX_BYTES and need <= 0:
            break
        try:
            os.unlink(os.path.join(d, n))
            ap.log(f"{'Place maximale atteinte' if total > MAX_BYTES else 'Support presque plein'} : {n} effacé ({SUP_NAME[sup]})")
            total, need = total - s, need - s
        except OSError:
            pass


def find(sup, name):
    """(support, dossier, nom relevé dans ce dossier) d'un enregistrement : sur le support donné, ou (anciens liens /f/NOM, /del/NOM) sur le
    support en cours puis sur l'autre."""
    for s in ([sup] if sup else [STORAGE] + [x for x in SUPPORTS if x != STORAGE]):
        d = sup_dir(s)
        try:
            names = os.listdir(d) if d else []
        except OSError:                     # support retiré à l'instant
            names = []
        for n in names:
            if n == name and NAME_RX.match(n) and os.path.isfile(os.path.join(d, n)):
                return s, d, n
    return None, None, None


# ---------------------------------------------------------------- page des enregistrements

STATE = {"current": None, "state": "", "auto": MODE == "signal", "forced": False, "hold": False, "msg": ""}
PENDING = collections.deque()               # commandes venues de la page


def storage_call(action):
    """Éjecter ou monter de nouveau la clé (droit "storage" de plugin.json) ; la page web attend que les plugins
    aient fermé leurs fichiers (15 s au plus) : hors de la boucle d'enregistrement."""
    def go():
        try:
            ap.api("POST", "/api/storage", {"action": action}, timeout=30)
            STATE["msg"] = "clé USB éjectée : elle peut être retirée" if action == "eject" else "clé USB montée"
        except ap.ApiError as e:
            STATE["msg"] = f"{'éjection' if action == 'eject' else 'montage'} impossible : {e}"
        ap.log(STATE["msg"])
    threading.Thread(target=go, daemon=True).start()


def rows(sup):
    d, cur = sup_dir(sup), STATE["current"]
    recs = recordings(d)
    out = "".join(
        f"<tr><td>{html.escape(n)}{' <b>(en cours)</b>' if cur and cur.sup == sup and n == cur.name else ''}</td>"
        f"<td>{n.rsplit('.', 1)[1].upper()}</td><td>{fr(s / 1e6)} Mo</td>"
        f"<td><a href='/f/{sup}/{n}' download>Télécharger</a> "
        f"<button class='del' onclick=\"del('{sup}/{n}')\">Effacer</button></td></tr>"
        for n, s in reversed(recs))
    return out or "<tr><td colspan=4>Aucun enregistrement</td></tr>", recs


class Page(BaseHTTPRequestHandler):
    timeout = 30                            # connexion muette : fermée, sans garder un fil occupé

    def log_message(self, *a):
        pass

    def do_GET(self):
        if not ap.web_guard(self):          # même mot de passe et mêmes noms d'hôte que la page web
            return
        if self.path in ("/", "/index.html"):
            pg = self.index().encode()
            if hasattr(ap, "web_lang"):     # SDK 1.7 : dans la langue du visiteur
                pg = ap.web_lang(self, pg)
            return self._send(200, pg, "text/html; charset=utf-8")
        parts = self.path.split("/")[2:] if self.path.startswith("/f/") else []
        sup, name = (parts[0], parts[1]) if len(parts) == 2 and parts[0] in SUPPORTS else (None, "/".join(parts))
        sup, d, name = find(sup, name)
        if not d:
            return self._send(404, b"introuvable", "text/plain")
        try:
            f = open(os.path.join(d, name), "rb")
        except OSError:
            return self._send(404, b"introuvable", "text/plain")
        with f:
            size = os.fstat(f.fileno()).st_size
            self.send_response(200)
            self.send_header("Content-Type", "audio/flac" if name.endswith(".flac") else "audio/wav")
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            for k, v in ap.SEC_HEADERS:
                self.send_header(k, v)
            self.end_headers()
            SENDING.append(os.path.join(d, name))
            try:
                shutil.copyfileobj(f, self.wfile, 1 << 16)
            except OSError:
                pass
            finally:
                SENDING.remove(os.path.join(d, name))

    def index(self):
        cur = STATE["current"]
        auto = "suspendu" if not STATE["auto"] else "en attente d'un silence" if STATE["hold"] else "actif"
        u = USB["info"]
        sd_free = free_bytes(SD_DIR)
        sd_rows, sd_recs = rows("sd")
        usb_rows, usb_recs = rows("usb") if usb_dir() else ("", [])
        here = lambda s: " <b>· enregistrement ici</b>" if s == STORAGE else ""
        if usb_dir():
            usb_btn = "<button onclick=\"cmd('eject')\">Éjecter la clé USB</button>"
        elif u.get("state") in ("ejected", "error"):
            usb_btn = "<button onclick=\"cmd('usb_mount')\">Monter de nouveau la clé USB</button>"
        else:
            usb_btn = ""
        sections = ""
        if STORAGE == "sd" or sd_recs:
            sections += (f"<h2>Carte SD{here('sd')}</h2><p class=sub>{fr((sd_free or 0) / 1e9, 1)} Go libres</p>"
                         f"<table>{sd_rows}</table>")
        sections += f"<h2>Clé USB{here('usb')}</h2><p class=sub>{html.escape(usb_text())}</p>"
        if usb_dir():
            sections += f"<table>{usb_rows}</table>"
        elif STORAGE == "usb":
            sections += ("<p class=warn>Rien n'est enregistré tant qu'aucune clé ou disque USB utilisable n'est "
                         "branché (FAT32, exFAT ou ext4) : branchez-en un, il est monté tout seul.</p>")
        msg = STATE["msg"]
        return f"""<!DOCTYPE html><html lang="fr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Enregistreur AudioPiTx</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0' stop-color='%232dd4bf'/%3E%3Cstop offset='1' stop-color='%2338bdf8'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect width='32' height='32' rx='8' fill='url(%23g)'/%3E%3Cpath d='M7 16h3l2-6 4 13 3-10 2 3h4' fill='none' stroke='%2306231f' stroke-width='2.4' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E">
<style>body{{font:15px system-ui,sans-serif;background:#0a0f1c;color:#e8ecf4;max-width:860px;margin:auto;padding:20px}}
table{{width:100%;border-collapse:collapse}}td{{padding:8px 4px;border-bottom:1px solid #223}}a{{color:#2dd4bf}}
h2{{font-size:17px;margin:24px 0 2px}}h2 b{{color:#2dd4bf;font-weight:600}}.sub{{color:#8a94a8;margin:0 0 6px}}
.warn{{color:#fbbf24}}
button{{font:inherit;font-size:14px;border-radius:8px;padding:6px 12px;cursor:pointer;background:#162033;color:#e8ecf4;border:1px solid #2a3a55}}
button:hover{{border-color:#2dd4bf}}button.del{{background:#311;color:#fca5a5;border-color:#633;padding:4px 10px}}
.st{{padding:12px 14px;border-radius:12px;background:#111a2b;border:1px solid #223;margin:12px 0}}
.st b{{color:#2dd4bf}}.bar{{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0 18px}}.rec{{color:#f87171}}</style>
<h1>Enregistrements</h1>
<div class="st"><span class="{'rec' if cur else ''}">● {html.escape(STATE['state'])}</span><br>
Démarrage automatique sur le son : <b>{auto}</b> · format <b>{FORMAT.upper()}</b>{f" (compression {FLAC_LEVEL})" if FORMAT == "flac" else ""}
 · enregistre sur la <b>{SUP_NAME[STORAGE]}</b>{f'<br><span class="warn">{html.escape(msg)}</span>' if msg else ""}</div>
<div class="bar"><button onclick="cmd('start')">Démarrer</button><button onclick="cmd('stop')">Arrêter</button>
<button onclick="cmd('split')">Nouveau fichier</button>
<button onclick="cmd('{'auto_off' if STATE['auto'] else 'auto_on'}')">{'Suspendre' if STATE['auto'] else 'Reprendre'} l'automatique</button>{usb_btn}</div>
{sections}
<p style="color:#8a94a8;font-size:13px">Arrêter : en automatique, l'enregistrement reprend au prochain son après un silence de
{frg(SILENCE_STOP)} s. Nouveau fichier : coupe sans perte. Éjecter : le fichier en cours est fermé, puis la clé est
démontée ; attendez « elle peut être retirée ». Le support se choisit dans les réglages du plugin. Page rafraîchie
toutes les 5 s.</p>
<script>const H={{"X-Recorder":"1"}};
async function del(n){{if(!confirm("Effacer "+n.split("/")[1]+" ?"))return;await fetch("/del/"+n,{{method:"POST",headers:H}});location.reload()}}
async function cmd(c){{await fetch("/cmd/"+c,{{method:"POST",headers:H}});setTimeout(()=>location.reload(),c=="eject"?2500:700)}}
setTimeout(()=>location.reload(),5000)</script></html>"""

    def do_POST(self):
        if not ap.web_guard(self):
            return
        if self.headers.get("X-Recorder") != "1":
            return self._send(403, b"refuse", "text/plain")
        if self.path.startswith("/cmd/") and self.path[5:] in COMMANDS:
            PENDING.append(self.path[5:])
            return self._send(200, b"ok", "text/plain")
        parts = self.path.split("/")[2:] if self.path.startswith("/del/") else []
        sup, name = (parts[0], parts[1]) if len(parts) == 2 and parts[0] in SUPPORTS else (None, "/".join(parts))
        sup, d, name = find(sup, name)
        cur = STATE["current"]
        if not d or (cur and cur.sup == sup and cur.name == name):
            return self._send(403, b"refuse", "text/plain")
        try:
            os.unlink(os.path.join(d, name))
            ap.log(f"{name} effacé depuis la page ({SUP_NAME[sup]})")
        except OSError:
            pass
        self._send(200, b"ok", "text/plain")

    def _send(self, code, data, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in ap.SEC_HEADERS:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)


def serve():
    try:
        if hasattr(ap, "web_server"):
            srv = ap.web_server(WEB_PORT, Page)
        else:                               # SDK d'avant 1.4.2
            srv = ThreadingHTTPServer(("0.0.0.0", WEB_PORT), Page)
    except OSError as e:
        ap.log(f"Page des enregistrements impossible sur le port {WEB_PORT} : {e}")
        return
    srv.daemon_threads = True
    srv.serve_forever()


# ---------------------------------------------------------------- enregistrement

def main():
    os.makedirs(SD_DIR, exist_ok=True)
    USB["info"] = ap.usb()
    threading.Thread(target=serve, daemon=True).start()
    if FORMAT == "flac" and not shutil.which("flac"):
        ap.log("Programme flac absent : réinstaller le plugin depuis la page (paquet flac), ou choisir WAV")
        while not ap.stopping.wait(5):
            ap.status("flac absent : réinstaller le plugin, ou choisir le format WAV", False)
        return
    ap.log(f"Mode {MODE}, {FORMAT.upper()} sur la {SUP_NAME[STORAGE]}, seuil {frg(THRESHOLD)} dBFS, "
           f"pré-enregistrement {frg(PREROLL)} s, fichiers de {frg(MAX_SECONDS / 60)} min, {frg(MAX_BYTES / 1e9)} Go "
           f"max, page sur le port {WEB_PORT}")
    rec = None
    last_loud = -1e9
    want = False
    next_seq = None
    shown = checked = cleaned = 0.0
    retry = 0.0                             # carte SD en erreur : pas de nouvel essai avant cet instant
    failed = -1e9                           # dernière écriture refusée
    freed = -60.0                           # dernier ménage pour support presque plein
    note = ""                               # événement (arrêt forcé…), effacé à la commande suivante
    cond = ""                               # situation en cours (clé absente, support plein), recalculée
    pre = collections.deque()                # pré-enregistrement : derniers paquets reçus hors enregistrement
    pre_bytes = 0
    split = False
    safe = Safe()
    saved = 0.0

    def finish():
        nonlocal rec
        if rec:
            try:
                rec.close()
                safe.ask(rec)               # la fin du fichier aussi, tout de suite
            finally:
                rec = None
                STATE["current"] = None

    def lost(why):
        """Support disparu ou en erreur : fichier fermé (ce qui peut l'être), retour à l'arrêt."""
        nonlocal note, want
        try:
            finish()
        except OSError as e:
            ap.log(f"Fermeture du fichier : {e}")
        want = False
        STATE["forced"] = STATE["hold"] = False
        if STORAGE == "usb":
            STATE["auto"] = False
        note = why
        ap.log(why[0].upper() + why[1:])

    # Boucle dans sa propre fonction : l'arrêt (exception levée par le signal) peut tomber au retour en haut d'une boucle,
    # et Python 3.13 saute alors le « finally » écrit dans la même fonction : le fichier en cours n'était pas refermé
    def listen(audio):
        nonlocal checked, cleaned, cond, failed, freed, last_loud, next_seq, note, pre_bytes, rec, retry, saved, shown, split, want
        while not ap.stopping.is_set():
            pkt = audio.read()
            now = time.monotonic()
            acts = []
            a = ap.command()
            if a:
                acts.append(a)
            while PENDING:
                acts.append(PENDING.popleft())
            for act in acts:
                sound = now - last_loud < SILENCE_STOP
                if act == "start":
                    STATE["forced"], STATE["hold"], retry = True, False, 0.0
                    ap.log("Démarrage demandé")
                elif act == "stop":
                    STATE["forced"] = False
                    STATE["hold"] = STATE["auto"] and sound
                    if rec:
                        finish()
                    ap.log("Arrêt demandé" + (" : l'automatique reprendra après un silence" if STATE["hold"] else ""))
                elif act == "split":
                    if rec:
                        finish()
                        split = True
                        ap.log("Nouveau fichier demandé")
                    else:
                        note = "« Nouveau fichier » : aucun enregistrement en cours"
                elif act in ("auto_on", "auto_off"):
                    STATE["auto"] = act == "auto_on"
                    STATE["hold"], retry = False, 0.0
                    ap.log("Démarrage automatique " + ("repris" if STATE["auto"] else "suspendu"))
                elif act in ("eject", "usb_mount"):
                    if act == "eject" and rec and rec.sup == "usb":
                        lost("clé USB éjectée : enregistrement arrêté")
                    STATE["msg"] = "éjection de la clé USB…" if act == "eject" else "montage de la clé USB…"
                    storage_call("eject" if act == "eject" else "mount")
                if act in COMMANDS and act not in ("eject", "usb_mount"):
                    note = "" if act != "split" or split else note
                    STATE["msg"] = ""
            if acts:
                checked = 0.0           # décision réévaluée tout de suite, avant le prochain paquet

            if now - checked >= 0.25:   # niveau, clé USB et place libre, 4 fois par seconde
                checked = now
                USB["info"] = u = ap.usb()
                if rec and rec.sup == "usb" and not usb_dir():
                    lost({"ejecting": "clé USB éjectée", "removed": "clé USB retirée sans être éjectée"}
                         .get(u.get("state"), "clé USB plus accessible") + " : enregistrement arrêté")
                if ap.peak_db() >= THRESHOLD:
                    last_loud = now
                sound = now - last_loud < SILENCE_STOP
                if STATE["hold"] and not sound:
                    STATE["hold"] = False
                    ap.log("Silence : démarrage automatique de nouveau prêt")
                d = sup_dir(STORAGE)
                free = free_bytes(d) if d else None
                full = free is not None and free < MIN_FREE
                wanted = STATE["forced"] or (STATE["auto"] and not STATE["hold"] and sound)
                if full and wanted and now - freed >= 5:    # anciens effacés avant de renoncer, avec un dixième de marge
                    freed = now
                    cleanup(d, STORAGE, rec.name if rec else "", MIN_FREE - free + MIN_FREE // 10)
                    free = free_bytes(d)
                    full = free is not None and free < MIN_FREE
                want = wanted and d is not None and not full and now >= retry
                if not d:
                    cond = f"clé USB : {usb_text(u)}, rien n'est enregistré"
                elif full and (wanted or rec):
                    cond = f"{SUP_NAME[STORAGE]} presque pleine ({fr(free / 1e6)} Mo libres) : enregistrement arrêté"
                else:
                    cond = ""
                if rec and (not want or rec.seconds() >= MAX_SECONDS or rec.disk() >= FILE_MAX):
                    split = want                    # durée ou taille maximale : on continue dans un nouveau fichier
                    finish()
                if rec and now - cleaned >= 5:      # liste tout le dossier : pas à chaque relevé
                    cleaned = now
                    cleanup(rec.dir, rec.sup, rec.name)

            if pkt is not None and want:
                if rec and (rec.rate, rec.bits, rec.ch) != (pkt.rate, pkt.bits, pkt.ch):
                    finish()            # format de la source changé : nouveau fichier
                    split = True
                try:
                    if rec is None:
                        rec = (Flac if FORMAT == "flac" else Wav)(pkt.rate, pkt.bits, pkt.ch, STORAGE)
                        STATE["current"] = rec
                        next_seq = None
                        ap.log(f"Enregistrement de {rec.name} sur la {SUP_NAME[STORAGE]} "
                               f"({pkt.rate} Hz, {pkt.bits} bits, {pkt.ch} canaux)")
                        cleanup(rec.dir, rec.sup, rec.name)
                        if not split:   # début d'enregistrement : les secondes qui précèdent le déclenchement
                            for p in pre:
                                if (p.rate, p.bits, p.ch) == (pkt.rate, pkt.bits, pkt.ch):
                                    rec.write(p.pcm)
                        split = False
                        pre.clear()
                        pre_bytes = 0
                    if next_seq is not None:            # paquets perdus (moins d'1 s) : silence à leur place
                        gap = (pkt.seq - next_seq) & 0xFFFFFFFF
                        if 0 < gap * pkt.frames < pkt.rate:
                            rec.write(bytes(gap * len(pkt.pcm)))
                    next_seq = (pkt.seq + 1) & 0xFFFFFFFF
                    rec.write(pkt.pcm)
                    if safe.error and safe.error[0] is rec:     # refusé par le support : sans cela, vu au mieux plus tard
                        raise safe.error[1]
                    if now - saved >= SAFE_S:
                        saved = now
                        rec.sync()
                        safe.ask(rec)
                except OSError as e:                    # support plein ou disparu, flac arrêté…
                    # panne passagère : reprise aussitôt ; répétée : attendre, sinon quatre essais, fichiers et lignes au journal par seconde
                    retry, failed = now + (RETRY_S if now - failed < 2 * RETRY_S else 0.0), now
                    # clé arrachée : l'écriture échoue en général avant que la page web ne voie le retrait
                    lost("clé USB retirée sans être éjectée ? Écriture impossible, enregistrement arrêté"
                         if STORAGE == "usb" else f"écriture impossible sur la carte SD ({e.strerror or e}) : "
                         "enregistrement arrêté")
            elif pkt is not None and PREROLL > 0:
                pre.append(pkt)
                pre_bytes += len(pkt.pcm)
                limit = PREROLL * pkt.rate * pkt.ch * pkt.bits // 8
                while pre and pre_bytes > limit:
                    pre_bytes -= len(pre.popleft().pcm)

            if now - shown >= 1 or acts:
                shown = now
                d = sup_dir(STORAGE)
                recs = recordings(d)
                free = free_bytes(d) if d else None
                sd_free = free_bytes(SD_DIR)
                auto = ("suspendu" if not STATE["auto"] else
                        "en attente d'un silence" if STATE["hold"] else f"actif (seuil {frg(THRESHOLD)} dBFS)")
                items = {"Automatique": auto, "Format": FORMAT.upper(),
                         "Support": SUP_NAME[STORAGE] + (f" {usb_label()}" if STORAGE == "usb" and d else ""),
                         "Fichiers": len(recs),
                         "Place utilisée": f"{fr(sum(s for _, s in recs) / 1e6)} Mo / {fr(MAX_BYTES / 1e6)} Mo",
                         "Libre sur la carte SD": "—" if sd_free is None else f"{fr(sd_free / 1e9, 1)} Go",
                         "Clé USB": usb_text()}
                remark = note or cond or STATE["msg"]
                if remark:
                    items["Remarque"] = remark
                if rec:
                    why = "demandé" if STATE["forced"] else "son présent"
                    text = f"Enregistrement ({why}) : {rec.name} · {fr(rec.seconds() / 60, 1)} min · {fr(rec.disk() / 1e6)} Mo"
                    ok = True
                elif pkt is None and ap.level() is None:
                    text, ok = "Émetteur arrêté", False
                elif not d:
                    text = {"ejecting": "Clé USB en cours d'éjection", "ejected": "Clé USB éjectée"}.get(
                        USB["info"].get("state"), "Clé USB absente ou inutilisable") + " : rien n'est enregistré"
                    ok = False
                elif STATE["auto"] and not STATE["hold"]:
                    text, ok = "En attente du son", None
                elif STATE["hold"]:
                    text, ok = "Arrêté : reprise automatique au prochain son après un silence", None
                else:
                    text, ok = "Arrêté (bouton « Démarrer », ou reprendre l'automatique)", None
                STATE["state"] = text
                # état lisible par la console de la page web et les autres plugins (surface de contrôle MIDI…)
                ap.status(text, ok, data={"recording": bool(rec), "forced": STATE["forced"], "auto": STATE["auto"],
                                          "hold": STATE["hold"], "format": FORMAT,
                                          "file": rec.name if rec else None,
                                          "seconds": round(rec.seconds(), 1) if rec else 0,
                                          "bytes": rec.disk() if rec else 0, "threshold": THRESHOLD,
                                          "files": len(recs),
                                          "free_gb": None if free is None else round(free / 1e9, 1),
                                          "emitter": not (pkt is None and ap.level() is None),
                                          "storage": STORAGE, "storage_ok": d is not None,
                                          "usb": USB["info"].get("state"),
                                          "note": note or cond}, **items)

    with ap.Audio(timeout=0.5) as audio:
        try:
            listen(audio)
        finally:
            finish()


if __name__ == "__main__":
    main()
