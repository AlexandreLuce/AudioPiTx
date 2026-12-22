"""Relève la page du plugin Analyse audio toutes les 0,5 s pendant un bilan sonore, en lignes JSON (une par relevé).

Usage : python3 releve_analyse.py ADRESSE_DU_PI DUREE_S SORTIE.jsonl
Au départ, remet les compteurs du plugin à zéro. Au premier silence de 16 s (sous −76 dBFS RMS, crêtes sous
−55 dBFS, sur la dernière seconde : seul le passage d'un tour au suivant dure autant), lance la mesure du bruit de
fond de référence.
Le plugin doit être en marche ; tant que ce relevé tourne, il fait l'analyse complète (comme page ouverte).
Après le bilan, le bouton « Bruit : estimation auto » de la page du plugin rend la référence automatique.
Python 3 seul, sans module à installer.
"""
import json, sys, time, urllib.request


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    host, dur, path = sys.argv[1], float(sys.argv[2]), sys.argv[3]
    base = f"http://{host}:8941"

    def cmd(c):
        req = urllib.request.Request(base + "/api/cmd", json.dumps({"cmd": c}).encode(),
                                     {"X-Analyzer": "1", "Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=5).read()

    with open(path, "w", encoding="utf-8", buffering=1) as f:
        cmd("reset")
        t_end = time.time() + dur
        quiet_since, noise_done, n = None, False, 0
        while time.time() < t_end:
            t = time.time()
            try:
                d = json.loads(urllib.request.urlopen(base + "/api/data", timeout=3).read())
            except Exception as e:                      # Wi-Fi capricieux : on note et on continue
                f.write(json.dumps({"err": str(e), "pc_t": t}) + "\n")
                time.sleep(0.5)
                continue
            d["pc_t"] = t
            f.write(json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n")
            n += 1
            lv = d.get("level") or {}
            rms = lv.get("rms1") or lv.get("rms") or [None, None]         # sur la dernière seconde : une impulsion
            pk = lv.get("peak1") or lv.get("peak") or [None, None]        # de 2 ms entre deux relevés compte
            if not noise_done and None not in rms and None not in pk:
                if max(rms) < -76 and max(pk) < -55:
                    quiet_since = quiet_since or t
                    if t - quiet_since >= 16:
                        cmd("noise")
                        noise_done = True
                        f.write(json.dumps({"event": "noise_cmd", "pc_t": t}) + "\n")
                        print("mesure du bruit de fond de référence lancée", file=sys.stderr)
                else:
                    quiet_since = None
            time.sleep(max(0.0, 0.5 - (time.time() - t)))
    print(f"{n} relevés dans {path}", file=sys.stderr)


if __name__ == "__main__":
    main()
