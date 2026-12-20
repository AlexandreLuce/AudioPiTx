"""Enregistreur : l'entrée ligne (après l'égaliseur) en fichiers WAV, téléchargeables depuis une petite page web.

Exemple de plugin AudioPiTx : copie du flux audio (ap.Audio), niveaux, actions et page web à lui.
"""
import html, os, re, shutil, struct, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import audiopitx_plugin as ap

MODE = ap.setting("MODE", "signal")
THRESHOLD = ap.setting("THRESHOLD_DB", -50.0, float)
SILENCE_STOP = ap.setting("SILENCE_STOP", 30.0, float)
MAX_SECONDS = ap.setting("MAX_MINUTES", 60.0, float) * 60
MAX_BYTES = int(ap.setting("MAX_GB", 2.0, float) * 1e9)
MIN_FREE = int(ap.setting("MIN_FREE_MB", 500.0, float) * 1e6)
WEB_PORT = ap.setting("WEB_PORT", 8940, int)
DIR = os.path.join(ap.STATE_DIR, "enregistrements")
NAME_RX = re.compile(r"^rec-\d{8}-\d{6}\.wav$")


class Wav:
    """Fichier WAV dont l'en-tête est mis à jour toutes les 10 s : lisible même après une coupure de courant."""

    def __init__(self, rate, bits, ch):
        self.rate, self.bits, self.ch = rate, bits, ch
        self.name = time.strftime("rec-%Y%m%d-%H%M%S.wav")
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

    def close(self):
        self.sync()
        self.f.close()
        ap.log(f"Fichier {self.name} terminé : {self.seconds() / 60:.1f} min, {self.size / 1e6:.0f} Mo")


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

STATE = {"current": None}


class Page(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            cur = STATE["current"]
            rows = "".join(
                f"<tr><td>{html.escape(n)}{' <b>(en cours)</b>' if cur and n == cur.name else ''}</td>"
                f"<td>{s / 1e6:,.0f} Mo</td><td><a href='/f/{n}' download>Télécharger</a> "
                f"<button onclick=\"del('{n}')\">Effacer</button></td></tr>"
                for n, s in reversed(recordings())) or "<tr><td colspan=3>Aucun enregistrement</td></tr>"
            body = f"""<!DOCTYPE html><html lang="fr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Enregistreur AudioPiTx</title>
<style>body{{font:15px system-ui,sans-serif;background:#0a0f1c;color:#e8ecf4;max-width:800px;margin:auto;padding:20px}}
table{{width:100%;border-collapse:collapse}}td{{padding:8px 4px;border-bottom:1px solid #223}}a{{color:#2dd4bf}}
button{{background:#311;color:#fca5a5;border:1px solid #633;border-radius:6px;padding:4px 10px;cursor:pointer}}</style>
<h1>Enregistrements</h1><p>Libre sur la carte SD : {shutil.disk_usage(DIR).free / 1e9:.1f} Go</p>
<table>{rows}</table>
<script>async function del(n){{if(!confirm("Effacer "+n+" ?"))return;
await fetch("/del/"+n,{{method:"POST",headers:{{"X-Recorder":"1"}}}});location.reload()}}</script></html>"""
            return self._send(200, body.encode(), "text/html; charset=utf-8")
        name = self.path[3:] if self.path.startswith("/f/") else ""
        if not NAME_RX.match(name) or not os.path.exists(os.path.join(DIR, name)):
            return self._send(404, b"introuvable", "text/plain")
        with open(os.path.join(DIR, name), "rb") as f:
            size = os.fstat(f.fileno()).st_size
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.end_headers()
            try:
                shutil.copyfileobj(f, self.wfile, 1 << 16)
            except OSError:
                pass

    def do_POST(self):
        name = self.path[5:] if self.path.startswith("/del/") else ""
        cur = STATE["current"]
        if self.headers.get("X-Recorder") != "1" or not NAME_RX.match(name) or (cur and cur.name == name):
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
    ap.log(f"Mode {MODE}, seuil {THRESHOLD:g} dBFS, fichiers de {MAX_SECONDS / 60:g} min, "
           f"{MAX_BYTES / 1e9:g} Go max, page sur le port {WEB_PORT}")
    wav = None
    wanted = False                          # mode à la demande : bouton « Démarrer » pressé
    want = False                            # enregistrer maintenant
    last_loud = 0.0
    next_seq = None
    shown = checked = 0.0
    note = ""
    with ap.Audio(timeout=0.5) as audio:
        try:
            while not ap.stopping.is_set():
                pkt = audio.read()
                now = time.monotonic()
                act = ap.command()
                if act in ("start", "stop"):
                    if MODE == "manual":
                        wanted = act == "start"
                    else:
                        note = "boutons actifs en mode « à la demande » seulement"

                if now - checked >= 0.25:   # niveau et place libre, 4 fois par seconde
                    checked = now
                    if ap.peak_db() >= THRESHOLD:
                        last_loud = now
                    free = shutil.disk_usage(DIR).free
                    full = free < MIN_FREE
                    want = (wanted if MODE == "manual" else now - last_loud < SILENCE_STOP) and not full
                    if full and (wanted or wav):
                        note = f"carte SD presque pleine ({free / 1e6:.0f} Mo libres) : enregistrement arrêté"
                    if wav and (not want or wav.seconds() >= MAX_SECONDS):
                        wav.close()
                        wav = None
                    if wav:
                        cleanup(wav)

                if pkt is not None and want:
                    if wav and (wav.rate, wav.bits, wav.ch) != (pkt.rate, pkt.bits, pkt.ch):
                        wav.close()         # format de la source changé : nouveau fichier
                        wav = None
                    if wav is None:
                        wav = Wav(pkt.rate, pkt.bits, pkt.ch)
                        STATE["current"] = wav
                        next_seq = None
                        note = ""
                        ap.log(f"Enregistrement de {wav.name} ({pkt.rate} Hz, {pkt.bits} bits, {pkt.ch} canaux)")
                        cleanup(wav)
                    if next_seq is not None:            # paquets perdus (moins d'1 s) : silence à leur place
                        gap = (pkt.seq - next_seq) & 0xFFFFFFFF
                        if 0 < gap * pkt.frames < pkt.rate:
                            wav.write(bytes(gap * len(pkt.pcm)))
                    next_seq = (pkt.seq + 1) & 0xFFFFFFFF
                    wav.write(pkt.pcm)
                STATE["current"] = wav

                if now - shown >= 1 or act:
                    shown = now
                    recs = recordings()
                    items = {"Fichiers": len(recs), "Place utilisée": f"{sum(s for _, s in recs) / 1e6:,.0f} Mo"
                             f" / {MAX_BYTES / 1e6:,.0f} Mo",
                             "Libre sur la carte": f"{shutil.disk_usage(DIR).free / 1e9:.1f} Go"}
                    if note:
                        items["Remarque"] = note
                    if wav:
                        ap.status(f"Enregistrement : {wav.name} · {wav.seconds() / 60:.1f} min", True, **items)
                    elif pkt is None and ap.level() is None:
                        ap.status("Émetteur arrêté", False, **items)
                    else:
                        ap.status("En attente du son" if MODE == "signal" else "Arrêté (bouton « Démarrer »)",
                                  None, **items)
        finally:
            if wav:
                wav.close()


if __name__ == "__main__":
    main()
