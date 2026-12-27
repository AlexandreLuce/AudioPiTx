#!/usr/bin/env python3
"""AudioPiTx : la page web, rassemblée en un seul fichier à partir des morceaux de web/page.

web/page/index.html est le plan de la page : chaque ligne « <!-- inclure : console.js --> » est remplacée par le contenu
du morceau, sans rien ajouter ni retirer. Le navigateur reçoit ainsi une page entière en une seule demande.

  audiopitx_page.py FICHIER        écrit la page rassemblée (install.sh : /opt/audiopitx-web/index.html)

Dans le dépôt, sans installation, audiopitx_web.py rassemble la page lui-même.
"""
import os, re, sys

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "page")
INCLUDE = re.compile(r"<!-- inclure : ([\w./-]+) -->\n")


def lines(folder=DIR):
    """[(ligne, morceau, numéro dans le morceau)] de la page rassemblée."""
    out = []
    with open(os.path.join(folder, "index.html"), encoding="utf-8", newline="") as f:
        plan = f.readlines()
    for n, line in enumerate(plan, 1):
        m = INCLUDE.fullmatch(line)
        if not m:
            out.append((line, "index.html", n))
            continue
        with open(os.path.join(folder, m.group(1)), encoding="utf-8", newline="") as f:
            out += [(x, m.group(1), i) for i, x in enumerate(f, 1)]
    return out


def build(folder=DIR):
    return "".join(x[0] for x in lines(folder))


def files(folder=DIR):
    """Le plan et tous les morceaux du dossier."""
    return sorted(os.path.join(folder, n) for n in os.listdir(folder) if n.endswith((".html", ".css", ".js")))


def where(n, folder=DIR):
    """« web/page/console.js:12 » pour une ligne de la page rassemblée (messages des essais)."""
    all_ = lines(folder)
    _, name, i = all_[min(max(n, 1), len(all_)) - 1]
    return f"web/page/{name}:{i}"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage : audiopitx_page.py FICHIER")
    text = build()
    with open(sys.argv[1] + ".tmp", "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(sys.argv[1] + ".tmp", sys.argv[1])
