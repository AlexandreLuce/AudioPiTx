"""Enregistreur : l'entrée ligne (après l'égaliseur) en fichiers WAV ou FLAC, téléchargeables depuis une petite page web.

Exemple de plugin AudioPiTx : copie du flux audio (ap.Audio), niveaux, actions et page web à lui.

Commandes, depuis la carte du plugin ou sa page, sans arrêter le plugin :
- Démarrer : enregistre tout de suite, dans tous les modes, jusqu'à « Arrêter » ;
- Arrêter : termine le fichier en cours ; en automatique, le suivant commence au prochain son après un silence ;
- Nouveau fichier : termine le fichier en cours et continue aussitôt dans un nouveau ;
- Automatique : suspendre / reprendre le démarrage sur le son (le réglage « Démarrage » donne l'état au lancement).
"""
import collections, html, os, re, shutil, struct, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import audiopitx_plugin as ap

MODE = ap.setting("MODE", "signal")
FORMAT = "wav" if ap.setting("FORMAT", "flac") == "wav" else "flac"
FLAC_LEVEL = min(8, max(0, ap.setting("FLAC_LEVEL", 5, int)))
THRESHOLD = ap.setting("THRESHOLD_DB", -50.0, float)
SILENCE_STOP = ap.setting("SILENCE_STOP", 30.0, float)
PREROLL = min(10.0, max(0.0, ap.setting("PREROLL", 2.0, float)))
MAX_SECONDS = ap.setting("MAX_MINUTES", 60.0, float) * 60
MAX_BYTES = int(ap.setting("MAX_GB", 2.0, float) * 1e9)
MIN_FREE = int(ap.setting("MIN_FREE_MB", 500.0, float) * 1e6)
WEB_PORT = ap.setting("WEB_PORT", 8940, int)
DIR = os.path.join(ap.STATE_DIR, "enregistrements")
NAME_RX = re.compile(r"^rec-\d{8}-\d{6}(-\d{1,3})?\.(wav|flac)$")
COMMANDS = ("start", "stop", "split", "auto_on", "auto_off")


def fr(x, d=0):
    """Nombre à la française : espace insécable pour les milliers, virgule décimale."""
    return f"{x:,.{d}f}".replace(",", "\u00a0").replace(".", ",")


def frg(x):
    return f"{x:g}".replace(".", ",").replace("-", "\u2212")


def new_name(ext):
    """Nom horodaté ; suffixe -2, -3… si un fichier de la même seconde existe (nouveau fichier demandé)."""
    base = time.strftime("rec-%Y%m%d-%H%M%S")
    name, n = f"{base}.{ext}", 1
    while os.path.exists(os.path.join(DIR, name)):
        n += 1
        name = f"{base}-{n}.{ext}"
    return name


class Wav:
    """Fichier WAV dont l'en-tête est mis à jour toutes les 10 s : lisible même après une coupure de courant."""
    kind = "WAV"

    def __init__(self, rate, bits, ch):
        self.rate, self.bits, self.ch = rate, bits, ch
        self.name = new_name("wav")
        self.path = os.path.join(DIR, self.name)
        self.f = open(self.path, "wb", buffering=1 << 16)
        self.size = 0
        self.t0 = self.synced = time.monotonic()
        self._header()

    def _header(self):
        ba = self.ch * self.bits // 8
        self.f.write(b"RIFF" + struct.pack("<I", 36 + self.size) + b"WAVEfmt "
                     + struct.pack("<IHHIIHH", 16, 1, self.ch, self.rate, self.rate * ba, ba, self.bits)
                     + b"data" + struct.pack("<I", self.size))

    def write(self, pcm):
        self.f.write(pcm)
        self.size += len(pcm)
        if time.monotonic() - self.synced > 10:
            self.sync()

    def sync(self):
        self.synced = time.monotonic()
        self.f.seek(0)
        self._header()
        self.f.seek(0, 2)
        self.f.flush()

    def seconds(self):
        return self.size / (self.rate * self.ch * self.bits // 8)

    def disk(self):
        return 44 + self.size

    def close(self):
        self.sync()
        self.f.close()
        ap.log(f"Fichier {self.name} terminé : {fr(self.seconds() / 60, 1)} min, {fr(self.disk() / 1e6)} Mo")


class Flac:
    """Fichier FLAC (sans perte, environ deux fois plus petit qu'un WAV), encodé au fil de l'eau par le programme
    flac (paquet Debian installé avec le plugin). Après une coupure de courant, le fichier reste lisible (sa
    durée totale n'est simplement pas inscrite dans l'en-tête)."""
    kind = "FLAC"

    def __init__(self, rate, bits, ch):
        self.rate, self.bits, self.ch = rate, bits, ch
        self.name = new_name("flac")
        self.path = os.path.join(DIR, self.name)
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

    def seconds(self):
        return self.size / (self.rate * self.ch * self.bits // 8)

    def disk(self):
        try:
            return os.path.getsize(self.path)
        except OSError:
            return 0

    def close(self):
        try:
            err = self.p.communicate(timeout=60)[1]          # ferme l'entrée : flac termine le fichier
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
            err = b"flac ne termine pas"
        if self.p.returncode:
            ap.log(f"flac : erreur {self.p.returncode} pour {self.name} : {err.decode(errors='replace')[-300:]}")
        raw = self.size + 44
        ap.log(f"Fichier {self.name} terminé : {fr(self.seconds() / 60, 1)} min, {fr(self.disk() / 1e6)} Mo"
               f" ({100 * self.disk() / raw:.0f} % du WAV)" if raw > 44 else f"Fichier {self.name} vide")


def recordings():
    try:
        names = sorted(n for n in os.listdir(DIR) if NAME_RX.match(n))
    except OSError:
        return []
    out = []
    for n in names:
        try:
            out.append((n, os.path.getsize(os.path.join(DIR, n))))
        except OSError:
            pass
    return out


def cleanup(current):
    """Efface les plus anciens enregistrements au-delà de la place permise (jamais le fichier en cours)."""
    recs = recordings()
    total = sum(s for _, s in recs)
    for n, s in recs:
        if total <= MAX_BYTES:
            break
        if current and n == current.name:
            continue
        try:
            os.unlink(os.path.join(DIR, n))
            total -= s
            ap.log(f"Place maximale atteinte : {n} effacé")
        except OSError:
            pass


# ---------------------------------------------------------------- page des enregistrements

STATE = {"current": None, "state": "", "auto": MODE == "signal", "forced": False, "hold": False}
PENDING = collections.deque()               # commandes venues de la page


class Page(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if not ap.web_guard(self):          # même mot de passe et mêmes noms d'hôte que la page web
            return
        if self.path in ("/", "/index.html"):
            cur = STATE["current"]
            rows = "".join(
                f"<tr><td>{html.escape(n)}{' <b>(en cours)</b>' if cur and n == cur.name else ''}</td>"
                f"<td>{n.rsplit('.', 1)[1].upper()}</td><td>{fr(s / 1e6)} Mo</td>"
                f"<td><a href='/f/{n}' download>Télécharger</a> "
                f"<button class='del' onclick=\"del('{n}')\">Effacer</button></td></tr>"
                for n, s in reversed(recordings())) or "<tr><td colspan=4>Aucun enregistrement</td></tr>"
            auto = "suspendu" if not STATE["auto"] else "en attente d'un silence" if STATE["hold"] else "actif"
            body = f"""<!DOCTYPE html><html lang="fr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Enregistreur AudioPiTx</title>
<style>body{{font:15px system-ui,sans-serif;background:#0a0f1c;color:#e8ecf4;max-width:860px;margin:auto;padding:20px}}
table{{width:100%;border-collapse:collapse}}td{{padding:8px 4px;border-bottom:1px solid #223}}a{{color:#2dd4bf}}
button{{font:inherit;font-size:14px;border-radius:8px;padding:6px 12px;cursor:pointer;background:#162033;color:#e8ecf4;border:1px solid #2a3a55}}
button:hover{{border-color:#2dd4bf}}button.del{{background:#311;color:#fca5a5;border-color:#633;padding:4px 10px}}
.st{{padding:12px 14px;border-radius:12px;background:#111a2b;border:1px solid #223;margin:12px 0}}
.st b{{color:#2dd4bf}}.bar{{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0 18px}}.rec{{color:#f87171}}</style>
<h1>Enregistrements</h1>
<div class="st"><span class="{'rec' if cur else ''}">● {html.escape(STATE['state'])}</span><br>
Démarrage automatique sur le son : <b>{auto}</b> · format <b>{FORMAT.upper()}</b>{f" (compression {FLAC_LEVEL})" if FORMAT == "flac" else ""}
 · libre sur la carte SD : <b>{fr(shutil.disk_usage(DIR).free / 1e9, 1)} Go</b></div>
<div class="bar"><button onclick="cmd('start')">Démarrer</button><button onclick="cmd('stop')">Arrêter</button>
<button onclick="cmd('split')">Nouveau fichier</button>
<button onclick="cmd('{'auto_off' if STATE['auto'] else 'auto_on'}')">{'Suspendre' if STATE['auto'] else 'Reprendre'} l'automatique</button></div>
<table>{rows}</table>
<p style="color:#8a94a8;font-size:13px">Arrêter : en automatique, l'enregistrement reprend au prochain son après un silence de
{frg(SILENCE_STOP)} s. Nouveau fichier : coupe sans perte. Page rafraîchie toutes les 5 s.</p>
<script>const H={{"X-Recorder":"1"}};
async function del(n){{if(!confirm("Effacer "+n+" ?"))return;await fetch("/del/"+n,{{method:"POST",headers:H}});location.reload()}}
async function cmd(c){{await fetch("/cmd/"+c,{{method:"POST",headers:H}});setTimeout(()=>location.reload(),700)}}
setTimeout(()=>location.reload(),5000)</script></html>"""
            return self._send(200, body.encode(), "text/html; charset=utf-8")
        name = self.path[3:] if self.path.startswith("/f/") else ""
        if not NAME_RX.match(name) or not os.path.exists(os.path.join(DIR, name)):
            return self._send(404, b"introuvable", "text/plain")
        with open(os.path.join(DIR, name), "rb") as f:
            size = os.fstat(f.fileno()).st_size
            self.send_response(200)
            self.send_header("Content-Type", "audio/flac" if name.endswith(".flac") else "audio/wav")
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            for k, v in ap.SEC_HEADERS:
                self.send_header(k, v)
            self.end_headers()
            try:
                shutil.copyfileobj(f, self.wfile, 1 << 16)
            except OSError:
                pass

    def do_POST(self):
        if not ap.web_guard(self):
            return
        if self.headers.get("X-Recorder") != "1":
            return self._send(403, b"refuse", "text/plain")
        if self.path.startswith("/cmd/") and self.path[5:] in COMMANDS:
            PENDING.append(self.path[5:])
            return self._send(200, b"ok", "text/plain")
        name = self.path[5:] if self.path.startswith("/del/") else ""
        cur = STATE["current"]
        if not NAME_RX.match(name) or (cur and cur.name == name):
            return self._send(403, b"refuse", "text/plain")
        try:
            os.unlink(os.path.join(DIR, name))
            ap.log(f"{name} effacé depuis la page")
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
        srv = ThreadingHTTPServer(("0.0.0.0", WEB_PORT), Page)
    except OSError as e:
        ap.log(f"Page des enregistrements impossible sur le port {WEB_PORT} : {e}")
        return
    srv.daemon_threads = True
    srv.serve_forever()


# ---------------------------------------------------------------- enregistrement

def main():
    os.makedirs(DIR, exist_ok=True)
    threading.Thread(target=serve, daemon=True).start()
    if FORMAT == "flac" and not shutil.which("flac"):
        ap.log("Programme flac absent : réinstaller le plugin depuis la page (paquet flac), ou choisir WAV")
        while not ap.stopping.wait(5):
            ap.status("flac absent : réinstaller le plugin, ou choisir le format WAV", False)
        return
    ap.log(f"Mode {MODE}, {FORMAT.upper()}, seuil {frg(THRESHOLD)} dBFS, pré-enregistrement {frg(PREROLL)} s, fichiers de "
           f"{frg(MAX_SECONDS / 60)} min, {frg(MAX_BYTES / 1e9)} Go max, page sur le port {WEB_PORT}")
    rec = None
    last_loud = -1e9
    want = False
    next_seq = None
    shown = checked = 0.0
    note = ""
    pre = collections.deque()                # pré-enregistrement : derniers paquets reçus hors enregistrement
    pre_bytes = 0
    split = False

    def finish():
        nonlocal rec
        if rec:
            rec.close()
            rec = None
            STATE["current"] = None

    with ap.Audio(timeout=0.5) as audio:
        try:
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
                        STATE["forced"], STATE["hold"] = True, False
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
                        STATE["hold"] = False
                        ap.log("Démarrage automatique " + ("repris" if STATE["auto"] else "suspendu"))
                    if act in COMMANDS:
                        note = "" if act != "split" or split else note
                if acts:
                    checked = 0.0           # décision réévaluée tout de suite, avant le prochain paquet

                if now - checked >= 0.25:   # niveau et place libre, 4 fois par seconde
                    checked = now
                    if ap.peak_db() >= THRESHOLD:
                        last_loud = now
                    sound = now - last_loud < SILENCE_STOP
                    if STATE["hold"] and not sound:
                        STATE["hold"] = False
                        ap.log("Silence : démarrage automatique de nouveau prêt")
                    free = shutil.disk_usage(DIR).free
                    full = free < MIN_FREE
                    want = (STATE["forced"] or (STATE["auto"] and not STATE["hold"] and sound)) and not full
                    if full and (want or rec):
                        note = f"carte SD presque pleine ({fr(free / 1e6)} Mo libres) : enregistrement arrêté"
                    if rec and (not want or rec.seconds() >= MAX_SECONDS):
                        split = want                    # durée maximale atteinte : on continue dans un nouveau fichier
                        finish()
                    if rec:
                        cleanup(rec)

                if pkt is not None and want:
                    if rec and (rec.rate, rec.bits, rec.ch) != (pkt.rate, pkt.bits, pkt.ch):
                        finish()            # format de la source changé : nouveau fichier
                        split = True
                    try:
                        if rec is None:
                            rec = (Flac if FORMAT == "flac" else Wav)(pkt.rate, pkt.bits, pkt.ch)
                            STATE["current"] = rec
                            next_seq = None
                            ap.log(f"Enregistrement de {rec.name} ({pkt.rate} Hz, {pkt.bits} bits, {pkt.ch} canaux)")
                            cleanup(rec)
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
                    except OSError as e:                    # carte pleine, flac arrêté…
                        note = f"écriture impossible : {e}"
                        ap.log(f"Écriture impossible ({e}) : fichier fermé")
                        try:
                            finish()
                        except OSError:
                            rec = None
                            STATE["current"] = None
                        want = False
                        STATE["forced"] = False
                elif pkt is not None and PREROLL > 0:
                    pre.append(pkt)
                    pre_bytes += len(pkt.pcm)
                    limit = PREROLL * pkt.rate * pkt.ch * pkt.bits // 8
                    while pre and pre_bytes > limit:
                        pre_bytes -= len(pre.popleft().pcm)

                if now - shown >= 1 or acts:
                    shown = now
                    recs = recordings()
                    free = shutil.disk_usage(DIR).free
                    auto = ("suspendu" if not STATE["auto"] else
                            "en attente d'un silence" if STATE["hold"] else f"actif (seuil {frg(THRESHOLD)} dBFS)")
                    items = {"Automatique": auto, "Format": FORMAT.upper(), "Fichiers": len(recs),
                             "Place utilisée": f"{fr(sum(s for _, s in recs) / 1e6)} Mo / {fr(MAX_BYTES / 1e6)} Mo",
                             "Libre sur la carte": f"{fr(free / 1e9, 1)} Go"}
                    if note:
                        items["Remarque"] = note
                    if rec:
                        why = "demandé" if STATE["forced"] else "son présent"
                        text = f"Enregistrement ({why}) : {rec.name} · {fr(rec.seconds() / 60, 1)} min · {fr(rec.disk() / 1e6)} Mo"
                        ok = True
                    elif pkt is None and ap.level() is None:
                        text, ok = "Émetteur arrêté", False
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
                                              "files": len(recs), "free_gb": round(free / 1e9, 1),
                                              "emitter": not (pkt is None and ap.level() is None),
                                              "note": note}, **items)
        finally:
            finish()


if __name__ == "__main__":
    main()
