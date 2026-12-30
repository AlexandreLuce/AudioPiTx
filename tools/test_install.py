#!/usr/bin/env python3
"""install.sh, sans l'exécuter : chaque fichier qu'il copie existe, chaque programme trouve à côté de lui les modules du
projet qu'il importe, et systemd accepte chaque fichier de service (systemd-analyze, s'il est là).

Usage : python3 tools/test_install.py"""
import ast, glob, os, re, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
FAILS = []


def check(name, ok, detail=""):
    print(f"{name:<78} {'OK' if ok else 'ÉCHEC  ' + str(detail)}")
    if not ok:
        FAILS.append(name)


def imports(path):
    """Modules importés par un fichier, même au fond d'une fonction."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            yield from (a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            yield n.module.split(".")[0]


with open("install.sh", encoding="utf-8") as f:
    text = f.read().replace("\\\n", " ")
dest, missing = {}, []                                      # dossier de /opt -> fichiers copiés
for line in text.splitlines():
    m = re.match(r"\s*(?:install (?:-m \d+ )?|cp )((?!-)[^|&;]+)$", line)
    words = m.group(1).split() if m else []
    if len(words) < 2 or any(c in w for w in words[:-1] for c in "$*"):
        continue
    missing += [w for w in words[:-1] if not w.startswith("/") and not os.path.exists(w)]
    dest.setdefault(words[-1].rstrip("/"), []).extend(words[:-1])
check("install.sh : chaque fichier copié existe", not missing, missing)

known = {os.path.basename(p)[:-3]: p for d in ("web", "engine") for p in glob.glob(f"{d}/audiopitx_*.py")}
for folder, main in (("/opt/audiopitx-web", "web/audiopitx_web.py"), ("/opt/audiopitx-dlna", "dlna/audiopitx_dlna.py"),
                     ("/opt/audiopitx-snapcast", "snapcast/audiopitx_snapcast.py"),
                     ("/opt/audiopitx-airplay", "airplay/audiopitx_airplay.py"),
                     ("/opt/audiopitx-sendspin", "sendspin/audiopitx_sendspin.py")):
    files = dest.get(folder, [])
    here = {os.path.basename(p)[:-3] for p in files if p.endswith(".py")}
    need, todo = set(), [p for p in files if p.endswith(".py")]
    while todo:
        for mod in imports(todo.pop()):
            if mod in known and mod not in need:
                need.add(mod)
                todo.append(known[mod])
    check(f"{folder} : programme et modules copiés", main in files and need <= here, f"{sorted(need - here)} {files}")
unused = [p for p in (x.replace(os.sep, "/") for x in glob.glob("web/audiopitx_*.py")) if p not in dest.get("/opt/audiopitx-web", [])]
check("web : aucun module oublié", not unused, unused)

units = sorted(glob.glob("*.service"))
copied = dest.get("/etc/systemd/system", [])
check("services : tous copiés", set(units) <= set(copied), sorted(set(units) - set(copied)))
if shutil.which("systemd-analyze"):
    with tempfile.TemporaryDirectory() as T:                # programmes absents ici : remplacés par un qui existe
        for u in units:
            with open(u, encoding="utf-8") as f:
                unit = re.sub(r"^(Exec\w+=[-+!@:]*)\S+", r"\1/bin/true", f.read(), flags=re.M)
            with open(os.path.join(T, u), "w", encoding="utf-8") as f:
                f.write(unit)
        for u in units:
            r = subprocess.run(["systemd-analyze", "verify", "--man=no", os.path.join(T, u)], capture_output=True, text=True, timeout=60)
            bad = [x for x in (r.stdout + r.stderr).splitlines() if u in x]
            check(f"{u} : accepté par systemd", not bad, bad)
else:
    print("systemd-analyze absent : fichiers de service non vérifiés")

# ---------------------------------------------------------------- config.txt et overlay : partie 3 lancée sur un faux /boot
boot = re.search(r"^# empreinte de ce que lit le démarrage.*?(?=^# 4\. )", open("install.sh", encoding="utf-8").read(), re.M | re.S)
with tempfile.TemporaryDirectory() as T:
    os.makedirs(os.path.join(T, "bin"))
    os.makedirs(os.path.join(T, "boot", "overlays"))
    CFG, LOG = os.path.join(T, "boot", "config.txt"), os.path.join(T, "journal")
    for name, body in (("dtc", 'while [ "$1" != -o ]; do shift; done; echo overlay > "$2"'), ("sync", f'echo "sync $*" >> {LOG}'),
                       ("mv", f'[ -z "$COUPE" ] || exit 1; echo "mv $*" >> {LOG}; exec {shutil.which("mv")} "$@"')):
        with open(os.path.join(T, "bin", name), "w", encoding="utf-8") as f:
            f.write(f"#!/bin/sh\n{body}\n")
        os.chmod(os.path.join(T, "bin", name), 0o755)

    def part3(cut=""):
        """Lance la partie 3 ; (code, REBOOT, config.txt, inodes, commandes sync et mv)."""
        open(LOG, "w").close()
        r = subprocess.run(["bash", "-c", f'set -e\nBOOT={T}/boot\nCFG=$BOOT/config.txt\n{boot.group(0)}\necho "R=$REBOOT"'],
                           capture_output=True, text=True, env={**os.environ, "PATH": f"{T}/bin:{os.environ['PATH']}", "COUPE": cut})
        with open(CFG) as f, open(LOG) as g:
            inodes = [os.stat(p).st_ino for p in (CFG, f"{T}/boot/overlays/i2s-adc-slave.dtbo") if os.path.exists(p)]
            return r.returncode, r.stdout.strip()[-3:], f.read(), inodes, g.read().replace(T + "/boot", "").split("\n")[:-1]

    first = "[pi4]\ndtparam=audio=on\ndtoverlay=i2s-adc-dual\n"
    with open(CFG, "w") as f:
        f.write(first)
    code, _, txt, _, _ = part3(cut="1")
    check("config.txt : installation coupée avant le remplacement : ancien fichier intact", code and txt == first, (code, txt))
    code, reboot, txt, ino, log = part3()
    want = "[pi4]\n#dtparam=audio=on\ndtoverlay=i2s-adc-slave\n\n[all]\ndtparam=i2s=on\n"
    check("config.txt : lignes ajoutées, redémarrage demandé", (code, reboot, txt) == (0, "R=1", want), (code, reboot, txt))
    tmp = "/config.txt.audiopitx-tmp"
    check("config.txt : écrit jusqu'à la carte, puis mis en place d'un coup", log[-3:] == [f"sync {tmp}", f"mv -f {tmp} /config.txt", "sync "], log)
    again = part3()
    check("config.txt et overlay : rien de changé, rien de réécrit", again == (0, "R=0", want, ino, []), again)
    left = [n for _, _, ns in os.walk(os.path.join(T, "boot")) for n in ns if "tmp" in n]
    check("/boot : aucun fichier de travail oublié", not left, left)
print("install.sh : " + ("défauts" if FAILS else "tout est bon"))
sys.exit(bool(FAILS))
