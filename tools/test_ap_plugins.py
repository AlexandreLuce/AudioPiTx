#!/usr/bin/env python3
"""Plugins venus d'AP-Plugins (dépôt commun à AudioPiTx et AudioPiRx) : inchangés depuis leur dernier dépôt ?

Ils se modifient là-bas (AP-Plugins/plugins, AP-Plugins/sdk), puis « tools/apx.py deposer » les écrit ici ; une correction
faite ici serait perdue pour l'autre projet, et refusée au dépôt suivant. plugins/ap-plugins.json donne leurs empreintes."""
import hashlib, json, os, sys

ICI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins")


def main():
    with open(os.path.join(ICI, "ap-plugins.json"), encoding="utf-8") as f:
        note = json.load(f)
    bad = 0
    for rel, attendu in note["fichiers"].items():
        try:
            with open(os.path.join(ICI, *rel.split("/")), "rb") as f:
                vu = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
        except FileNotFoundError:
            vu = None
        if vu != attendu:
            bad += 1
            print(f"ÉCHEC plugins/{rel} : {'absent' if vu is None else 'modifié ici'} (à changer dans AP-Plugins)")
    print(f"{len(note['fichiers'])} fichiers d'AP-Plugins ({note['commit'][:12]}), {bad} défaut(s)")
    return int(bool(bad))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
