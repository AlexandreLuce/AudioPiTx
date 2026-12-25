#!/usr/bin/env python3
"""Tests de la vérification des mises à jour (web/audiopitx_update.py) : archive signée acceptée ; archive modifiée,
signée par une autre clé, sans signature, d'une autre version ou plus ancienne refusée. Sans root ni réseau : une
fausse API GitHub sur 127.0.0.1, une clé de test faite par ssh-keygen, un install.sh qui ne fait qu'écrire une ligne.

Usage : python3 tools/test_signature.py      (-v : chaque essai)"""
import http.server, importlib, io, json, os, shutil, subprocess, sys, tarfile, tempfile, threading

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


def archive(release, marker="installé"):
    """Archive comme celle de tools/signer_release.sh : AudioPiTx-X/install.sh et web/audiopitx_web.py."""
    files = {"install.sh": f"#!/bin/bash\necho {marker}\n",
             "web/audiopitx_web.py": f'RELEASE = "{release}"\nVERSION = "9.0.0"\n'}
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
