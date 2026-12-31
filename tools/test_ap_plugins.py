#!/usr/bin/env python3
"""Plugins venus d'AP-Plugins (dépôt commun à AudioPiTx et AudioPiRx) : tous approuvés là-bas, et inchangés depuis ?

Ils se modifient là-bas (AP-Plugins/plugins, AP-Plugins/sdk), puis « tools/apx.py deposer » les écrit ici ; une correction
faite ici serait perdue pour l'autre projet, et refusée au dépôt suivant. plugins/ap-plugins.json donne leurs empreintes.

Aucun plugin n'entre ici sans être vérifié et approuvé par AP-Plugins pour les deux projets : un fichier qui n'en vient pas, ou un
plugin déposé pour essai sans approbation, est un défaut."""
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
    for d, _, noms in os.walk(ICI):
        for n in noms:
            rel = os.path.relpath(os.path.join(d, n), ICI).replace(os.sep, "/")
            if rel not in note["fichiers"] and rel != "ap-plugins.json" and "__pycache__" not in rel:
                bad += 1
                print(f"ÉCHEC plugins/{rel} : ne vient pas d'AP-Plugins, donc pas approuvé (à développer là-bas)")
    for pid in note.get("non_approuves", []):
        bad += 1
        print(f"ÉCHEC plugins/{pid} : déposé pour essai, pas approuvé par AP-Plugins (apx.py approuver, puis apx.py livrer)")
    print(f"{len(note['fichiers'])} fichiers d'AP-Plugins ({note['commit'][:12]}), {bad} défaut(s)")
    return int(bool(bad))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
