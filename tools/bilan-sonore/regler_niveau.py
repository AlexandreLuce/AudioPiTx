"""Règle le volume de la source avant un bilan sonore : gain de la chaîne lu en direct sur un sinus du disque de test.

Usage : python3 regler_niveau.py ADRESSE_DU_PI [NIVEAU_DU_DISQUE] [CIBLE]
  NIVEAU_DU_DISQUE : niveau du sinus sur le disque, en dBFS. Défaut −20 : plage 3 (1 kHz à −20 dBFS sur les deux
    voies, 20 s), à mettre en répétition. −6 pour les plages 41 à 66, −10 pour les plages 13, 14 et 17 à 30.
  CIBLE : gain visé, en dB. Défaut −2,5 : le 0 dBFS du CD arrive à −2,5 dBFS sur la carte. Le disque monte jusqu'à
    −1 dBFS (escalier, musiques) : il reste 1,5 dB de marge avant la saturation, et les bilans restent comparables.
Une ligne par seconde : gain de chaque voie (niveau RMS du sinus + 3,01 dB − niveau du disque), écart à la cible et
sens où tourner le volume. Rien ne s'affiche hors d'un sinus stable (silence entre deux répétitions, autre plage).
Lit /api/level (les vumètres de la page web) : tourne sur le PC ou sur le Pi. Python 3 seul, sans module à installer.
"""
import json, math, sys, time, urllib.request

TOL = 0.2          # dB : écart à la cible jugé bon
CREST = (2.7, 3.4)  # crête − RMS d'un sinus pur : 3,01 dB


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    host = sys.argv[1]
    disc = float(sys.argv[2]) if len(sys.argv) > 2 else -20.0
    target = float(sys.argv[3]) if len(sys.argv) > 3 else -2.5
    tty = sys.stdout.isatty()
    print(f"sinus du disque à {disc:g} dBFS, gain visé {target:+.1f} dB (± {TOL:.1f}) ; Ctrl+C pour finir", flush=True)
    r = urllib.request.urlopen(f"http://{host}/api/level", timeout=10)
    acc, clip, t0 = [[], []], False, time.monotonic()
    for line in r:
        if not line.startswith(b"data: "):
            continue
        try:
            lv = json.loads(line[6:]).get("in")
        except ValueError:
            continue
        if lv:
            for c in range(min(2, len(lv))):
                pk, rms, cl = lv[c][:3]
                clip |= bool(cl)
                if rms > -60 and CREST[0] <= pk - rms <= CREST[1]:     # un sinus, pas du silence ni du bruit
                    acc[c].append(rms)
        if time.monotonic() - t0 < 1.0:
            continue
        g = []
        for a in acc:   # moyenne en puissance ; un niveau qui bouge de plus de 0,3 dB dans la seconde n'est pas lu
            g.append(10 * math.log10(sum(10 ** (v / 10) for v in a) / len(a)) + 3.01 - disc
                     if len(a) >= 5 and max(a) - min(a) <= 0.3 else None)
        txt = "  ".join(f"{'GD'[c]} {g[c]:+6.2f} dB" if g[c] is not None else f"{'GD'[c]}    —    " for c in range(2))
        ok = [v for v in g if v is not None]
        if clip:
            msg = "SATURATION : baisser le volume"
        elif not ok:
            msg = "pas de sinus stable"
        else:
            e = sum(ok) / len(ok) - target
            msg = "bon" if abs(e) <= TOL else (f"baisser de {e:.1f} dB" if e > 0 else f"monter de {-e:.1f} dB")
            if len(ok) == 2:
                txt += f"  (écart G/D {abs(g[0] - g[1]):.2f} dB)"
        print(("\r" if tty else "") + f"{time.strftime('%H:%M:%S')}  {txt}  →  {msg}" + (" " * 8 if tty else ""),
              end="" if tty else "\n", flush=True)
        acc, clip, t0 = [[], []], False, time.monotonic()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
