"""Enregistre le flux d'AudioPiTx (copie d'écoute /api/listen, après le gain et les égaliseurs) dans un fichier WAV,
au bit près, et note chaque paquet perdu. Sert au bilan sonore : la capture s'analyse ensuite hors ligne.

Usage : python3 capture_flux.py DUREE_S SORTIE.wav [ADRESSE]
  ADRESSE : le Pi (défaut 127.0.0.1, la capture tourne sur le Pi lui-même : rien ne se perd sur le Wi-Fi).
  SORTIE « - » : PCM brut sur la sortie standard (ex. vers « flac » quand /tmp est trop petit pour un WAV).
Journal sur la sortie d'erreur : format, une ligne toutes les 10 s, chaque trou (paquets perdus), bilan final.

Un tour du disque de test (13 min 50 s) à 96 kHz / 24 bits fait 480 Mo en WAV. Sur le Pi, /tmp est souvent en
mémoire (450 Mo sur un Pi 3) : passer par flac (environ 250 Mo), ex. pour un tour lancé pendant la dernière plage
  python3 capture_flux.py 860 - | flac --force-raw-format --endian=little --sign=signed --channels=2 \\
      --bps=24 --sample-rate=96000 -o /tmp/cap.flac -
Python 3 seul, sans module à installer.
"""
import struct, sys, time, urllib.request

RATES = (6000, 12000, 24000, 48000, 96000, 192000, 384000, 8000, 16000, 32000, 64000, 128000, 256000, 512000,
         11025, 22050, 44100, 88200, 176400, 352800, 705600)


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def wav_header(rate, ch, bits, frames):
    size = frames * ch * bits // 8
    return (b"RIFF" + struct.pack("<I", 36 + size) + b"WAVE" + b"fmt " +
            struct.pack("<IHHIIHH", 16, 1, ch, rate, rate * ch * bits // 8, ch * bits // 8, bits) +
            b"data" + struct.pack("<I", size))


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    dur, path = float(sys.argv[1]), sys.argv[2]
    host = sys.argv[3] if len(sys.argv) > 3 else "127.0.0.1"
    out = sys.stdout.buffer if path == "-" else open(path, "wb")
    r = urllib.request.urlopen(f"http://{host}/api/listen", timeout=10)
    buf, frames, lost, nxt, fmt, t_end, t_log = b"", 0, 0, None, None, None, 0.0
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
                t_end = time.time() + dur
            elif f != fmt:
                sys.exit(f"le format a changé en cours de capture : {f}")
            seq = struct.unpack_from("<I", buf, o + 24)[0]
            if nxt is not None and seq != nxt:
                miss = (seq - nxt) & 0xFFFFFFFF
                lost += miss
                log(f"trou : {miss} paquet(s) perdu(s) à {frames / fmt[0]:.3f} s")
            nxt = (seq + 1) & 0xFFFFFFFF
            out.write(buf[o + 28:o + n])
            frames += nbs
            o += n
        buf = buf[o:]
        now = time.time()
        if fmt and now - t_log >= 10:
            t_log = now
            log(f"{frames / fmt[0]:7.1f} s enregistrées, {lost} paquet(s) perdu(s)")
        if t_end and now >= t_end:
            break
    if fmt and out is not sys.stdout.buffer:
        out.seek(0)
        out.write(wav_header(*fmt, frames))
    out.flush()
    if fmt:
        log(f"fin : {frames} trames ({frames / fmt[0]:.1f} s), {lost} paquet(s) perdu(s)")


if __name__ == "__main__":
    main()
