#!/usr/bin/env python3
"""Tests de la vérification des mises à jour (web/audiopitx_update.py) : archive signée acceptée ; archive modifiée,
signée par une autre clé, sans signature, d'une autre version ou plus ancienne refusée. Sans root ni réseau : une
fausse API GitHub sur 127.0.0.1, une clé de test faite par ssh-keygen, un install.sh qui ne fait qu'écrire une ligne.

Usage : python3 tools/test_signature.py      (-v : chaque essai)"""
import http.server, importlib, io, json, os, shutil, subprocess, sys, tarfile, tempfile, threading, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERBOSE = "-v" in sys.argv[1:]
FAILS = 0
REPO = "AlexandreLuce/AudioPiTx"


def check(name, ok, detail=""):
    global FAILS
    if VERBOSE or not ok:
        print(f"{name:<70} {'OK' if ok else 'ÉCHEC'}{'  ' + detail if detail and not ok else ''}")
    FAILS += not ok


def keygen(path):
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", path], check=True)


def sign(key, path):
    subprocess.run(["ssh-keygen", "-Y", "sign", "-q", "-f", key, "-n", "audiopitx-release", path], check=True,
                   capture_output=True)
    with open(path + ".sig", "rb") as f:
        return f.read()


def archive(release, marker="installé", code=0, page="9.0.0"):
    """Archive comme celle de tools/signer_release.sh : AudioPiTx-X/install.sh et web/audiopitx_web.py."""
    files = {"install.sh": f"#!/bin/bash\necho {marker}\nexit {code}\n",
             "web/audiopitx_web.py": f'RELEASE = "{release}"\nVERSION = "{page}"\n'}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name, text in files.items():
            data = text.encode()
            ti = tarfile.TarInfo(f"AudioPiTx-{release}/{name}")
            ti.size, ti.mode = len(data), 0o755
            t.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


class Fake(http.server.BaseHTTPRequestHandler):
    files, release = {}, {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith(f"/repos/{REPO}/releases"):
            body = json.dumps([self.release]).encode()
        elif self.path in self.files:
            body = self.files[self.path]
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    if not shutil.which("ssh-keygen"):
        sys.exit("ssh-keygen absent (paquet openssh-client)")
    T = tempfile.mkdtemp(prefix="audiopitx-sig-")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    key, other = os.path.join(T, "cle"), os.path.join(T, "autre")
    keygen(key)
    keygen(other)
    with open(key + ".pub") as f:
        pub = " ".join(f.read().split()[:2])
    signers = os.path.join(T, "signers")
    with open(signers, "w") as f:
        f.write(f'audiopitx-release namespaces="audiopitx-release" {pub}\n')
    os.environ.update(AUDIOPITX_UPDATE_API=base, AUDIOPITX_UPDATE_RAW=base, AUDIOPITX_UPDATE_DOWNLOAD=base + "/dl/",
                      AUDIOPITX_UPDATE_LIB=os.path.join(T, "lib"), AUDIOPITX_UPDATE_JOB=os.path.join(T, "job.json"),
                      AUDIOPITX_UPDATE_SIGNERS=signers)
    sys.path.insert(0, os.path.join(ROOT, "web"))
    up = importlib.import_module("audiopitx_update")
    installed = up.local_manifest().get("release")       # release.json du dépôt : la version « installée »
    up.CHECK_S, up.CHECK_EVERY = 0.3, 0.0                # contrôle du Pi après l'installation : sans attente
    nothing = {"page": False, "audio": None, "units": {}}   # hors d'un Pi : rien ne marchait avant, rien n'est jugé
    real_health, up.health = up.health, lambda: nothing
    real_new, up._health_new = up._health_new, lambda: nothing

    def publish(release, data, sig, assets=True):
        name = f"AudioPiTx-{release}.tar.gz"
        Fake.files = {f"/dl/{name}": data, f"/dl/{name}.sig": sig}
        Fake.release = {"tag_name": "v" + release, "name": "AudioPiTx " + release, "draft": False,
                        "assets": [{"name": n, "browser_download_url": base + "/dl/" + n}
                                   for n in (name, name + ".sig")] if assets else []}
        up.check()
        return up.summary()

    def install():
        up.do_install()
        with open(os.environ["AUDIOPITX_UPDATE_JOB"], encoding="utf-8") as f:
            return json.load(f)

    n = [0]

    def signed(release, key_=key, data=None):
        data = data or archive(release)
        n[0] += 1                                   # ssh-keygen n'écrase pas une signature déjà là
        p = os.path.join(T, f"a{n[0]}.tar.gz")
        with open(p, "wb") as f:
            f.write(data)
        return data, sign(key_, p)

    new = "9.9.9"
    data, sig = signed(new)
    s = publish(new, data, sig)
    check("Release signée : vue comme signée", s.get("signed") is True and s.get("available") is True, str(s.get("latest")))
    j = install()
    check("Release signée : installée", j.get("state") == "ok" and "installé" in j.get("log", ""), str(j)[-400:])
    check("Release signée : signature vérifiée dans le journal", "signature valide" in j.get("log", ""))

    # install.sh échoue en route : version en marche (current) remise en place, pas celle d'encore avant (previous)
    src = os.path.join(T, "lib", "src")
    for d, code in (("current", 0), ("previous", 0)):
        os.makedirs(os.path.join(src, d))
        with open(os.path.join(src, d, "install.sh"), "w", newline="\n") as f:
            f.write(f"#!/bin/bash\necho relance-{d}\nexit {code}\n")
    fdata, fsig = signed(new, data=archive(new, marker="essai-rate", code=7))
    publish(new, fdata, fsig)
    j = install()
    log = j.get("log", "")
    check("Installation ratée : version en marche remise en place, échec gardé au journal", j.get("state") == "error"
          and "remise en place" in j.get("error", "") and "relance-current" in log and "relance-previous" not in log
          and log.rfind("essai-rate") > log.find("relance-current"), str(j)[-600:])
    with open(os.path.join(src, "current", "install.sh"), "w", newline="\n") as f:
        f.write("#!/bin/bash\nexit 3\n")
    j = install()
    check("Installation ratée, remise en place ratée aussi : dit clairement", "code 7" in j.get("error", "")
          and "code 3" in j.get("error", ""), str(j.get("error")))
    shutil.rmtree(src)
    j = install()
    check("Installation ratée sans sources gardées : pas de retour inventé", j.get("state") == "error"
          and "remise en place" not in j.get("error", ""), str(j.get("error")))

    # install.sh réussit, mais le Pi ne marche plus. Comme le vrai, ce faux install.sh garde les sources et échange les
    # dossiers ; il note aussi quelle version tourne, d'où l'état du Pi donné au contrôle.
    ran = os.path.join(T, "tourne")
    # « exec … -c » : script plus ouvert pendant l'échange (Windows refuse de renommer son dossier)
    script = ('#!/bin/bash\nexec /bin/bash -c \'\nset -e\necho "tourne-%s"\nprintf %s > "$RAN"\nK="$KEEP"; H=$(pwd -P); cd /\n'
              'if [ "$(basename "$H")" = previous ]; then mv "$K/current" "$K/swap"; mv "$K/previous" "$K/current"; '
              'mv "$K/swap" "$K/previous"\nelif [ "$(basename "$H")" != current ]; then rm -rf "$K/previous"; '
              'mv "$K/current" "$K/previous"; cp -R "$H" "$K/current"; fi\n%s\n\'\n')
    os.environ.update(RAN=ran.replace("\\", "/"), KEEP=src.replace("\\", "/"))

    def pi(names):                                       # sources gardées : {dossier: version}
        shutil.rmtree(src, ignore_errors=True)
        for d, v in names.items():
            os.makedirs(os.path.join(src, d, "web"))
            with open(os.path.join(src, d, "install.sh"), "w", newline="\n") as f:
                f.write(script % (v, v, ""))
            with open(os.path.join(src, d, "web", "audiopitx_web.py"), "w") as f:
                f.write(f'RELEASE = "{v}"\nVERSION = "{v}"\n')

    def state(page=True, audio=True, **units):
        base = {"audiopitx-engine": "active", "audiopitx-web": "active", "audiopitx-dlna": "inactive"}
        base.update({"audiopitx-" + k: v for k, v in units.items()})
        return {"page": page, "audio": audio, "units": {u: {"load": "loaded", "state": s, "enabled": "enabled", "run": f"{i}/0"}
                                                        for i, (u, s) in enumerate(base.items())}}

    def running():
        with open(ran) as f:
            return f.read()

    up.health = lambda: state()                          # avant : tout marche, DLNA arrêté

    def update(bad, last=""):
        """Mise à jour vers la 9.9.9, qui met le Pi dans l'état bad ; les autres versions marchent."""
        pi({"current": "9.1.0", "previous": "9.0.0"})
        text = (script % (new, new, last)).encode()
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            for name, b in (("install.sh", text), ("web/audiopitx_web.py", f'RELEASE = "{new}"\nVERSION = "9"\n'.encode())):
                ti = tarfile.TarInfo(f"AudioPiTx-{new}/{name}")
                ti.size, ti.mode = len(b), 0o755
                t.addfile(ti, io.BytesIO(b))
        publish(new, *signed(new, data=buf.getvalue()))
        up._health_new = lambda: (bad() if callable(bad) else bad) if running() == new else state()
        return install()

    kept = lambda: {d: open(os.path.join(src, d, "web", "audiopitx_web.py")).readline().split('"')[1] for d in sorted(os.listdir(src))}
    j = update(state())
    check("Contrôle après l'installation : version qui marche gardée", j.get("state") == "ok" and running() == new
          and kept() == {"current": new, "previous": "9.1.0"}, f"{j.get('error')} {kept()}")
    for what, bad, word in (("page muette", state(page=False), "page web"), ("plus de son", state(audio=False), "moteur audio"),
                            ("service arrêté", state(web="failed"), "audiopitx-web")):
        j = update(bad)
        check(f"Contrôle après l'installation, {what} : version d'avant remise en place et vérifiée", j.get("state") == "error"
              and running() == "9.1.0" and word in j["error"] and "remise en place et vérifiée" in j["error"]
              and kept() == {"current": "9.1.0"}, f"{j.get('error')} {running()} {kept()}")
    loop = iter(range(10 ** 9))
    j = update(lambda: dict(state(), units={**state()["units"], "audiopitx-engine": {"load": "loaded", "state": "active",
                                                                                     "run": f"{next(loop)}/0"}}))
    check("Contrôle après l'installation : service qui redémarre sans cesse vu", "sans cesse" in (j.get("error") or "")
          and running() == "9.1.0", str(j.get("error")))
    ok = dict(state(), units={**state()["units"], "audiopitx-dlna": {"load": "loaded", "state": "failed", "run": "0/0"},
                              "audiopitx-web": {"load": "not-found", "state": "inactive"}})
    j = update(ok)
    check("Contrôle : service déjà arrêté avant, ou retiré par la version : pas de retour", j.get("state") == "ok", str(j.get("error")))
    j = update(state(audio=False, engine="failed"), last='echo "OK. Configuration de démarrage modifiée : redémarrez (sudo reboot)."')
    check("Contrôle : redémarrage nécessaire : moteur pas jugé, redémarrage annoncé", j.get("state") == "ok" and j.get("reboot") is True,
          str(j.get("error")))

    pi({"current": "9.1.0", "previous": "9.0.0"})        # retour demandé vers une version qui ne marche pas ici
    up._health_new = lambda: state(page=False) if running() == "9.0.0" else state()
    up.do_rollback()
    with open(os.environ["AUDIOPITX_UPDATE_JOB"], encoding="utf-8") as f:
        j = json.load(f)
    check("Retour en arrière vers une version qui ne marche pas : version de départ remise", j.get("state") == "error"
          and running() == "9.1.0" and kept() == {"current": "9.1.0"}, f"{j.get('error')} {running()} {kept()}")
    up._health_new = lambda: state(page=False)           # la panne ne vient pas de la version
    pi({"current": "9.1.0", "previous": "9.0.0"})
    up.do_rollback()
    with open(os.environ["AUDIOPITX_UPDATE_JOB"], encoding="utf-8") as f:
        j = json.load(f)
    check("Panne qui reste après le retour : dite, sources gardées", "toujours pas" in (j.get("error") or "")
          and kept() == {"current": "9.1.0", "previous": "9.0.0"}, f"{j.get('error')} {kept()}")
    # retour à une version d'avant AirPlay, flux en marche : arrêté, et son absence n'est pas une panne
    pi({"current": "9.1.0", "previous": "9.0.0"})
    up.SYSTEMD = os.path.join(T, "systemd")
    os.makedirs(up.SYSTEMD)
    open(os.path.join(up.SYSTEMD, "audiopitx-airplay.service"), "w").close()
    up.health = lambda: state(airplay="active")
    up._health_new = lambda: state()
    up.do_rollback()
    with open(os.environ["AUDIOPITX_UPDATE_JOB"], encoding="utf-8") as f:
        j = json.load(f)
    check("Retour à une version sans AirPlay : gardée, flux arrêté", j.get("state") == "ok" and running() == "9.0.0"
          and "audiopitx-airplay : absent de cette version" in j.get("log", ""), str(j)[-500:])
    up._health_new = lambda: dict(state(), units={})
    check("Relevé vide : pas pris pour un Pi sain", up._problems(state(), up._health_new()) != [])
    up.SYSTEMD, up.health = os.path.join(T, "nulle-part"), lambda: state()
    # Pi lent : premier relevé sain une fois le délai passé ; les relevés suivants tranchent, rien n'a redémarré
    pi({"current": "9.1.0", "previous": "9.0.0"})
    late, limit = iter([state(page=False)]), up.CHECK_S
    up.CHECK_S = 0.3

    def slow():
        s = next(late, None)
        time.sleep(0 if s else 0.4)
        return s or state()
    up._health_new = slow
    up.do_rollback()
    up.CHECK_S = limit
    with open(os.environ["AUDIOPITX_UPDATE_JOB"], encoding="utf-8") as f:
        j = json.load(f)
    check("Pi lent, sain après le délai : version gardée", j.get("state") == "ok", str(j.get("error")))
    up.health, up._health_new = real_health, real_new
    h = up._health_new()                                 # vrai relevé, par « --health », comme sur le Pi
    check("--health : relevé lisible", set(h) == {"page", "audio", "units"} and isinstance(h["page"], bool), str(h))
    up.health = up._health_new = lambda: nothing
    shutil.rmtree(src)

    bad = archive(new, marker="pirate")
    publish(new, bad, sig)
    j = install()
    check("Archive modifiée après signature : refusée", j.get("state") == "error" and "signature" in (j.get("error") or "")
          and "pirate" not in j.get("log", ""), str(j)[-300:])

    data2, sig2 = signed(new, key_=other)
    publish(new, data2, sig2)
    j = install()
    check("Archive signée par une autre clé : refusée", j.get("state") == "error" and "signature" in (j.get("error") or ""))

    s = publish(new, data, sig, assets=False)
    check("Release sans archive signée : vue non signée", s.get("signed") is False)
    j = install()
    check("Release sans archive signée : refusée", j.get("state") == "error" and "signée" in (j.get("error") or ""))

    other_v, osig = signed("9.9.8")
    publish(new, other_v, osig)                         # annoncée 9.9.9, archive de la 9.9.8 (bien signée)
    j = install()
    check("Archive d'une autre version que celle annoncée : refusée", j.get("state") == "error"
          and "au lieu de" in (j.get("error") or ""), str(j.get("error")))

    old = "0.0.1"
    od, osg = signed(old)
    publish(old, od, osg)
    newer = {"release": old, "components": {"page": "99.0.0"}, "names": {}}       # composant plus récent, numéro plus bas
    Fake.files[f"/{REPO}/v{old}/release.json"] = json.dumps(newer).encode()
    up.check()
    s = up.summary()
    check("Release d'un numéro plus bas que l'installation : pas proposée", s["changes"] and s["available"] is False, str(s)[:300])
    j = install()
    check(f"Archive plus ancienne que la version installée ({installed}) : refusée", j.get("state") == "error"
          and "plus ancienne" in (j.get("error") or ""), str(j.get("error")))

    # Ancienne release resservie : bien signée, d'un numéro plus haut (numérotation reprise à 0.9.0), page plus ancienne
    for num in ("0.9.8", installed):
        od, osg = signed(num, data=archive(num, marker="vieille", page="2.35.1"))
        Fake.files.clear()
        publish(num, od, osg)
        j = install()
        check(f"Ancienne archive signée, numérotée {num} : refusée", j.get("state") == "error"
              and "malgré son numéro" in (j.get("error") or "") and "vieille" not in j.get("log", ""), str(j)[-300:])
        Fake.files[f"/{REPO}/v{num}/release.json"] = json.dumps(
            {"release": num, "components": {"page": "2.35.1", "plugin:x": "1.0"}, "names": {}}).encode()
        up.check()
        check(f"… et pas proposée ({num})", up.summary()["available"] is False, str(up.summary())[:300])
    loc = up.local_manifest()
    check("Plugin ou flux absent d'un côté : pas un retour en arrière", up.lowered(
        dict(loc, components=dict(loc["components"], airplay="1.0", **{"plugin:x": "2.0"})),
        dict(loc, components=dict(loc["components"], dlna="1.0", **{"plugin:x": "1.0"}))) == [])

    p = os.path.join(T, "a.tar.gz")
    with open(p, "wb") as f:
        f.write(data)
    with open(p + ".sig", "wb") as f:
        f.write(sig)
    check("verify_signature : bonne signature", up.verify_signature(p, p + ".sig"))
    check("verify_signature : signature vide refusée", not up.verify_signature(p, os.devnull))
    srv.shutdown()
    shutil.rmtree(T, ignore_errors=True)
    print("Tests de la signature des mises à jour :", "tout est bon" if not FAILS else f"{FAILS} échec(s)")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
