"""Enregistre le flux d'AudioPiTx (copie d'écoute /api/listen, après le gain et les égaliseurs) dans un fichier WAV,
au bit près, et note chaque paquet perdu. Sert au bilan sonore : la capture s'analyse ensuite hors ligne.

Usage : python3 capture_flux.py [--tour] [--seuil DB] DUREE_S SORTIE.wav [ADRESSE]
  --tour : attend le passage d'un tour du disque de test au suivant (au moins 16 s de silence, sous −76 dBFS RMS sur
    les deux voies), puis enregistre DUREE_S à partir du début de ce silence. 860 s pour un tour complet, avec ses
    deux repères et ses deux silences ; 1 700 s pour deux. Sans --tour, la capture part tout de suite.
  --seuil DB : silence sous DB dBFS RMS au lieu de −76, pour une chaîne dont le bruit de fond est plus haut (un
    ronflement, une boucle de masse). Sans --seuil, au bout de 900 s sans silence (plus qu'un tour), le seuil passe
    3 dB au-dessus du plus bas niveau vu : celui du silence entre deux tours ; le journal le dit.
  ADRESSE : le Pi (défaut 127.0.0.1, la capture tourne sur le Pi lui-même : rien ne se perd sur le Wi-Fi).
  SORTIE « - » : PCM brut sur la sortie standard (ex. vers « flac » quand /tmp est trop petit pour un WAV).
Journal sur la sortie d'erreur : format, une ligne toutes les 10 s, chaque trou (paquets perdus), bilan final.

Un tour du disque de test (13 min 50 s) à 96 kHz / 24 bits fait 480 Mo en WAV. Sur le Pi, /tmp est souvent en
mémoire (450 Mo sur un Pi 3) : passer par flac (environ 250 Mo par tour), et écrire sur la carte SD, ex.
  nohup sh -c 'python3 capture_flux.py --tour 1700 - 2>capture.log | flac --silent --force-raw-format \\
      --endian=little --sign=signed --channels=2 --bps=24 --sample-rate=96000 -o ~/cap.flac -' &
Le silence se mesure sur le flux reçu, par blocs de 100 ms : les impulsions de la plage 68 (2 ms toutes les 6 s)
ne passent pas pour un silence. Plus long silence d'un tour, hors passage au tour suivant (environ 41 s) : 14 s, en
comptant le sinus à −70 dBFS de l'escalier (sous −76 dBFS RMS avec une chaîne de gain −2,5 dB).
Python 3 seul, sans module à installer.
"""
import collections, math, struct, sys, time, urllib.request

RATES = (6000, 12000, 24000, 48000, 96000, 192000, 384000, 8000, 16000, 32000, 64000, 128000, 256000, 512000,
         11025, 22050, 44100, 88200, 176400, 352800, 705600)


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def wav_header(rate, ch, bits, frames):
    size = frames * ch * bits // 8
    return (b"RIFF" + struct.pack("<I", 36 + size) + b"WAVE" + b"fmt " +
            struct.pack("<IHHIIHH", 16, 1, ch, rate, rate * ch * bits // 8, ch * bits // 8, bits) +
            b"data" + struct.pack("<I", size))


TOUR_DB, TOUR_S, BLOCK_S = -76.0, 16.0, 0.1
TOUR_WAIT_S, TOUR_UP_DB, TOUR_MAX_DB = 900.0, 3.0, -60.0   # seuil relevé après un tour sans silence, au plus −60


def power(p, ch, bits, step=8):
    """Puissance moyenne (pleine échelle = 1) du canal le plus fort d'un paquet, sur une trame sur step : une
    impulsion de 2 ms y garde plus de 20 échantillons à 96 kHz."""
    b = bits // 8
    fr, full, best = ch * b, float(1 << (bits - 1)) ** 2, 0.0
    for c in range(ch):
        v = [int.from_bytes(p[i:i + b], "little", signed=True) for i in range(c * b, len(p) - b + 1, fr * step)]
        if v:
            best = max(best, sum(x * x for x in v) / len(v) / full)
    return best


class LapWait:
    """Attente du silence entre deux tours ; garde ce silence en mémoire pour l'écrire en tête de la capture."""

    def __init__(self, rate, ch, bits, thr=None):
        self.rate, self.ch, self.bits = rate, ch, bits
        self.thr, self.auto, self.t0 = TOUR_DB if thr is None else thr, thr is None, time.time()
        self.pre, self.blk, self.blk_n, self.blk_e = [], [], 0, 0.0
        self.run, self.lost, self.last, self.mini, self.t_log = 0.0, 0, -200.0, 0.0, time.time()

    def add(self, payload, nbs):
        """Renvoie les données à écrire quand le silence a assez duré, None tant qu'on attend."""
        self.blk.append(payload)
        self.blk_n += nbs
        self.blk_e += power(payload, self.ch, self.bits) * nbs
        if self.blk_n < BLOCK_S * self.rate:
            return None
        db = 10 * math.log10(self.blk_e / self.blk_n + 1e-30)
        self.last, self.mini = db, min(self.mini, db)
        if self.auto and time.time() - self.t0 >= TOUR_WAIT_S and self.mini >= self.thr:
            self.auto = False                            # un tour passé sans silence : bruit de fond plus haut
            self.thr = min(TOUR_MAX_DB, round(self.mini + TOUR_UP_DB, 1))
            log(f"aucun silence sous {TOUR_DB:g} dBFS RMS en {TOUR_WAIT_S:g} s (bruit de fond plus haut) : "
                f"seuil relevé à {self.thr:g} dBFS RMS")
        if db < self.thr:
            self.pre += self.blk
            self.run += self.blk_n / self.rate
        else:
            self.pre, self.run, self.lost = [], 0.0, 0
        self.blk, self.blk_n, self.blk_e = [], 0, 0.0
        if time.time() - self.t_log >= 10:
            self.t_log = time.time()
            log(f"attente du passage au tour suivant : {self.last:.1f} dBFS RMS (minimum vu {self.mini:.1f}), "
                f"silence depuis {self.run:.1f} s")
        if self.run >= TOUR_S:
            log(f"silence de {self.run:.1f} s sous {self.thr:g} dBFS RMS : capture à partir de son début")
            return b"".join(self.pre)
        return None


def main():
    args = sys.argv[1:]
    lap = "--tour" in args
    args = [a for a in args if a != "--tour"]
    thr = None
    if "--seuil" in args:
        i = args.index("--seuil")
        try:
            thr = float(args[i + 1])
        except (IndexError, ValueError):
            sys.exit(__doc__)
        del args[i:i + 2]
    if len(args) < 2:
        sys.exit(__doc__)
    dur, path = float(args[0]), args[1]
    host = args[2] if len(args) > 2 else "127.0.0.1"
    out = sys.stdout.buffer if path == "-" else open(path, "wb")
    r = urllib.request.urlopen(f"http://{host}/api/listen", timeout=10)
    buf, frames, lost, nxt, fmt, t_log = b"", 0, 0, None, None, 0.0
    wait = None
    while True:
        data = r.read1(65536)
        if not data:
            log("flux interrompu par le Pi")
            break
        buf += data
        o = 0
        while len(buf) - o >= 28:
            if buf[o:o + 4] != b"VBAN":                 # ne devrait pas arriver : on se recale sur l'en-tête suivant
                j = buf.find(b"VBAN", o + 1)
                log(f"désynchronisation à la trame {frames}")
                o = j if j >= 0 else len(buf)
                continue
            if buf[o + 4] & 0xE0:                       # paquet de service (maintien de la connexion)
                o += 28
                continue
            nbs, ch, code = buf[o + 5] + 1, buf[o + 6] + 1, buf[o + 7] & 7
            bits = {1: 16, 2: 24}.get(code)
            if bits is None:
                sys.exit(f"format VBAN {code} non pris en charge (16I ou 24I attendus)")
            n = 28 + nbs * ch * bits // 8
            if len(buf) - o < n:
                break
            f = (RATES[buf[o + 4] & 0x1F], ch, bits)
            if fmt is None:
                fmt = f
                log(f"format : {f[0]} Hz, {ch} canaux, {bits} bits")
                if out is not sys.stdout.buffer:
                    out.write(wav_header(*fmt, 0))
                if lap:
                    wait = LapWait(*fmt, thr)
            elif f != fmt:
                sys.exit(f"le format a changé en cours de capture : {f}")
            seq = struct.unpack_from("<I", buf, o + 24)[0]
            if nxt is not None and seq != nxt:
                miss = (seq - nxt) & 0xFFFFFFFF
                if wait:                                 # pendant l'attente : ne compte que dans le silence gardé
                    wait.lost += miss
                    log(f"trou pendant l'attente : {miss} paquet(s) perdu(s)")
                else:
                    lost += miss
                    log(f"trou : {miss} paquet(s) perdu(s) à {frames / fmt[0]:.3f} s")
            nxt = (seq + 1) & 0xFFFFFFFF
            if wait:
                head = wait.add(buf[o + 28:o + n], nbs)
                if head is not None:
                    out.write(head)
                    frames, lost = len(head) // (ch * bits // 8), wait.lost
                    wait = None
            else:
                out.write(buf[o + 28:o + n])
                frames += nbs
            o += n
        buf = buf[o:]
        now = time.time()
        if fmt and not wait and now - t_log >= 10:
            t_log = now
            log(f"{frames / fmt[0]:7.1f} s enregistrées, {lost} paquet(s) perdu(s)")
        if fmt and not wait and frames >= dur * fmt[0]:
            break
    if fmt and out is not sys.stdout.buffer:
        out.seek(0)
        out.write(wav_header(*fmt, frames))
    out.flush()
    if fmt:
        log(f"fin : {frames} trames ({frames / fmt[0]:.1f} s), {lost} paquet(s) perdu(s)")


if __name__ == "__main__":
    main()
