#!/usr/bin/env python3
"""Ce qui touche aux données de l'utilisateur, sans matériel ni droits root :
- sauvegarde et restauration : aller-retour complet par la vraie page ; une section malformée n'empêche pas les autres ;
- fichiers de réglages et d'état abîmés (coupure de courant) : la page démarre, répond, et se laisse régler ;
- clé USB : branchement, éjection, retrait sans éjecter, clé vierge, montage refusé (disques et commandes simulés) ;
- config.txt du Pi : lignes ajoutées par install.sh (fonction add_cfg), sur des fichiers d'essai.
Usage : python3 tools/test_donnees.py [-v]. Linux."""
import json, os, re, shutil, subprocess, sys, tempfile, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_api  # noqa: E402
import test_page  # noqa: E402
from test_api import ROOT, check, kv, wait_for  # noqa: E402

SECTIONS = ("emitter", "eq", "sendspin", "dlna", "snapcast", "airplay")


def export(p, secrets=False):
    return json.loads(p.req("GET", "/api/backup/export" + ("?secrets=1" if secrets else ""), timeout=30)[3])


def restore(p, d):
    st, _, js, raw = p.req("POST", "/api/backup/import", d, timeout=60)
    ok = wait_for(lambda: (p.req("GET", "/api/backup")[2] or {}).get("state") != "running", 60)
    check("restauration : plugins terminés", ok)
    return st, " ; ".join(t for _, t in (js or {}).get("report", [])) or raw[:300]


def test_backup():
    T = test_api.make_tree()
    for pid in ("recorder", "signal-webhook", "echo"):
        shutil.copytree(os.path.join(ROOT, "plugins", pid), os.path.join(T, "opt/audiopitx-plugins", pid))
    p = test_api.Page(T, extra_env=test_page.fixture_env(os.path.join(T, "etats")))
    try:
        factory = export(p)
        p.req("POST", "/api/config", {"VBAN_PORT": "7123", "VBAN_STREAM": "Essai", "VBAN_DEST": "192.0.2.9"})
        p.req("POST", "/api/eq", {"in_gain": -3.5, "b1_gain": 4.5, "b2_freq": 700})
        p.req("POST", "/api/plugins", {"action": "settings", "id": "recorder", "values": {"SILENCE_STOP": 45}})
        mine = export(p)
        check("sauvegarde : les réglages changés y sont", mine["emitter"].get("VBAN_PORT") == "7123" and mine["eq"].get("in_gain") == -3.5
              and str({x["id"]: x["settings"] for x in mine["plugins"]}.get("recorder", {}).get("SILENCE_STOP")) == "45", mine)
        restore(p, factory)
        back = export(p)
        check("restauration : retour aux réglages d'origine", all(back[s] == factory[s] for s in SECTIONS),
              [(s, factory[s], back[s]) for s in SECTIONS if back[s] != factory[s]])
        st, msg = restore(p, mine)
        back = export(p)
        diff = [(s, mine[s], back[s]) for s in SECTIONS + ("plugins",) if back[s] != mine[s]]
        check("restauration : aller-retour complet, rien de perdu", st == 200 and not diff, f"{st} {msg} {diff}")
        hook = "http://ha.local:8123/api/webhook/jeton-secret"
        p.req("POST", "/api/plugins", {"action": "settings", "id": "signal-webhook", "values": {"URL_ON": hook}})
        check("sauvegarde : adresse à jeton d'un plugin seulement avec les mots de passe", "jeton-secret" not in json.dumps(export(p))
              and hook in json.dumps(export(p, True)) and b"jeton-secret" not in p.req("GET", "/api/plugins")[3])
        for section in SECTIONS + ("wifi", "plugins"):
            for junk in (None, 5, "x", [5], {"a": [1]}, [[]], [{"id": "recorder", "settings": 5, "name": ["x"]}],
                         {"networks": 5, "ap": 5, "country": 5}, {"networks": [5, {"ssid": 5}, {"ssid": "x", "psk": [1]}]}):
                d = {**mine, section: junk}
                d["emitter" if section != "emitter" else "dlna"] = {"VBAN_PORT": "7124"} if section != "emitter" else {"DLNA_NAME": "Salon"}
                p.req("POST", "/api/config", {"VBAN_PORT": "7123"})
                st, msg = restore(p, d)
                got = kv(f"{T}/etc/default/audiopitx-emitter").get("VBAN_PORT") == "7124" if section != "emitter" \
                    else kv(f"{T}/etc/default/audiopitx-dlna").get("DLNA_NAME") == "Salon"
                check(f"restauration : « {section} » = {json.dumps(junk)[:40]} : le reste est appliqué", st == 200 and got, f"{st} {msg}")
        for junk in ({}, {"audiopitx": "configuration"}, {"audiopitx": "configuration", "format": 99}):
            check(f"restauration refusée : {junk}", restore(p, junk)[0] == 400)
        out = export(p)
        check("sauvegarde sans mots de passe : aucun n'y figure", out["secrets"] is False and "password" not in json.dumps(out).lower())
        check("page toujours en marche", p.alive())
    finally:
        p.stop()
    check("sauvegarde : aucune erreur Python au journal", "Traceback" not in p.output(), p.output()[-1500:])
    shutil.rmtree(T, ignore_errors=True)


# ---------------------------------------------------------------- fichiers abîmés (coupure de courant, carte SD)

BROKEN = {"vide": b"", "octets quelconques": bytes(range(256)) * 8, "zéros": b"\0" * 4096, "coupé": None,
          "valeurs folles": None, "JSON d'une autre forme": b'[1, {"a": null}]'}


def broken(path, how):
    """Contenu abîmé à mettre à la place de path."""
    if BROKEN[how] is not None:
        return BROKEN[how]
    try:
        with open(path, "rb") as f:
            old = f.read()
    except OSError:
        old = b'{"t": 1, "enabled": true}'
    if how == "coupé":
        return old[:len(old) // 2]
    out = re.sub(rb"(?m)^([A-Z][A-Z0-9_]*)=.*$", lambda m: m.group(1) + b'="x; y=\xe9$(1)', old)
    return out if out != old else re.sub(rb":\s*[^,}]+", b": [null]", old)


def test_broken_files():
    """La page démarre et répond, quel que soit l'état de ses fichiers ; un réglage enregistré ensuite les répare."""
    for how in BROKEN:
        T = test_api.make_tree()
        test_page.install_plugins(T)
        env = test_page.fixture_env(os.path.join(T, "etats"))
        os.makedirs(env["AUDIOPITX_UPDATE_LIB"])
        os.makedirs(env["AUDIOPITX_PLUGIN_RUN"] + "/recorder")
        targets = [os.path.join(T, "etc/default", n) for n in
                   ("audiopitx-emitter", "audiopitx-eq", "audiopitx-sendspin", "audiopitx-dlna", "audiopitx-snapcast", "audiopitx-airplay",
                    "audiopitx-wifi", "audiopitx-web-auth", "audiopitx-plugin-recorder", "audiopitx-plugin-ir")]
        targets += [env[k] for k in env if k.endswith(("_STATUS", "_LEVEL", "_JOB"))] + [
            env["AUDIOPITX_UPDATE_LIB"] + "/update.json", env["AUDIOPITX_PLUGIN_RUN"] + "/recorder/status.json",
            f"{T}/run/audiopitx/usb.json", f"{T}/run/audiopitx/wifi.json", f"{T}/run/audiopitx/eq", f"{T}/run/audiopitx/audio",
            f"{T}/boot/config.txt", f"{T}/opt/audiopitx-plugins/echo/plugin.json"]
        auth = os.path.join(T, "etc/default/audiopitx-web-auth")
        for path in targets:
            data = broken(path, how)
            with open(path, "wb") as f:
                f.write(data)
        p = test_api.Page(T, auth_file=auth, extra_env=env)
        try:
            closed = p.req("GET", "/api/status")[0] == 401      # mot de passe illisible : fermé plutôt qu'ouvert
            if closed:
                os.unlink(auth)
                p.stop()
                p = test_api.Page(T, auth_file=auth, extra_env=env)
            bad = []
            for path in ("/", "/api/status", "/api/config", "/api/eq", "/api/plugins", "/api/console", "/api/update", "/api/storage",
                         "/api/backup", "/api/backup/export", "/api/report", "/api/wifi", "/api/siren"):
                st, _, _, raw = p.req("GET", path, timeout=30)
                if st not in (200, 409):
                    bad.append((path, st, raw[:200]))
            check(f"fichiers abîmés ({how}) : toutes les pages répondent", not bad, bad)
            st, _, js, _ = p.req("POST", "/api/config", {"VBAN_PORT": "7001", "VBAN_IP": "192.0.2.4"}, timeout=30)
            check(f"fichiers abîmés ({how}) : un réglage enregistré est relu", st == 200
                  and (p.req("GET", "/api/config")[2] or {}).get("VBAN_PORT") == "7001", f"{st} {js}")
            st, _, js, _ = p.req("POST", "/api/eq", {"in_gain": -2}, timeout=30)
            check(f"fichiers abîmés ({how}) : gain réglable", st == 200 and (p.req("GET", "/api/eq")[2] or {}).get("in_gain") == -2,
                  f"{st} {js}")
            check(f"fichiers abîmés ({how}) : page toujours en marche", p.alive())
        finally:
            p.stop()
        check(f"fichiers abîmés ({how}) : aucune erreur Python au journal", "Traceback" not in p.output(), p.output()[-2500:])
        shutil.rmtree(T, ignore_errors=True)


# ---------------------------------------------------------------- clé USB

def test_usb():
    T = tempfile.mkdtemp(prefix="audiopitx-usb-")
    os.environ.update(AUDIOPITX_USB_PARENT=os.path.join(T, "media"), AUDIOPITX_RUN=os.path.join(T, "run"))
    sys.path[:0] = [os.path.join(ROOT, "web"), os.path.join(ROOT, "engine")]
    import audiopitx_storage as st
    os.makedirs(st.MOUNT)
    sim = types.SimpleNamespace(disks=[], fs="vfat", mounted=[], cmds=[], refuse=False, busy=0, host=0, own=[])

    def run(*cmd, timeout=30):
        if cmd[0] == "systemd-run":                             # dans l'espace de montage du système
            cmd, sim.host = cmd[cmd.index("--") + 1:], sim.host + 1
        elif cmd[0] in ("mount", "umount"):
            sim.own.append(cmd)                                 # dans celui de la page : invisible des plugins
        sim.cmds.append(cmd)
        if cmd[0] == "blkid":
            return (0, f"TYPE={sim.fs}\nLABEL=CLE\nUUID=1-2") if sim.fs else (2, "")
        if cmd[0] == "mount":
            if sim.refuse:
                return 32, "mount: mauvais superbloc"
            sim.mounted = [("/dev/sda1", st.MOUNT, sim.fs)]
        if cmd[0] == "umount":
            if sim.busy > 0 and "-l" not in cmd:
                sim.busy -= 1
                return 32, "umount: target is busy"
            sim.mounted = []
        return 0, ""
    st.run, st.mounts, st.usb_disks = run, lambda: sim.mounted, lambda: sim.disks
    st.disk_key, st.model, st.partitions = lambda d: (d, "100", "S1"), lambda d: "Marque Clé", lambda d: [d + "1"]
    clock = types.SimpleNamespace(add=0.0)
    st.time = types.SimpleNamespace(time=time.time, monotonic=lambda: time.monotonic() + clock.add,
                                    sleep=lambda s: setattr(clock, "add", clock.add + s))

    def scans(n=2):
        for _ in range(n):
            st.scan(0)
            clock.add += 3
        with open(st.STATE_FILE, encoding="utf-8") as f:       # ce que lisent les plugins
            return json.load(f)
    st.adopt(0)
    check("clé USB : rien de branché", scans()["state"] == "none")
    sim.disks = ["sda"]
    s = scans()
    check("clé USB : branchée, montée, publiée pour les plugins", s["state"] == "mounted" and s["dir"] == os.path.join(st.MOUNT, "AudioPiTx")
          and os.path.isdir(s["dir"]), s)
    mount = next(c for c in sim.cmds if c[0] == "mount")
    check("clé USB : jamais exécutable", all(o in mount[4].split(",") for o in ("noexec", "nosuid", "nodev")), mount)
    sim.busy = 3
    st.eject()
    s = scans()
    check("clé USB : éjectée une fois libérée, pas remontée tant qu'elle reste branchée", s["state"] == "ejected" and not sim.mounted, s)
    group, st.GROUP = st.GROUP, "audiopitx-groupe-absent"        # système neuf, groupe impossible à créer
    try:
        st.remount()
        msg = ""
    except RuntimeError as e:
        msg = str(e)
    check("clé USB : groupe des plugins absent, refus expliqué et état gardé", "install.sh" in msg and st.info()["state"] == "ejected",
          (msg, st.info()))
    st.GROUP, st.gid = group, lambda: 0
    st._SEEN.clear()                                            # bouton « Monter de nouveau »
    try:
        st.remount()
    except ValueError:
        pass
    check("clé USB : montée de nouveau à la demande", scans()["state"] == "mounted")
    sim.busy = 10 ** 6
    try:
        st.eject()
        r = "éjectée"
    except RuntimeError as e:
        r = str(e)
    s = scans()
    check("clé USB : encore utilisée, éjection refusée, toujours montée", "encore utilisée" in r and s["state"] == "mounted", f"{r} {s}")
    sim.busy, sim.disks = 0, []
    s = scans(1)
    check("clé USB : retirée sans éjecter, signalée", s["state"] == "removed" and not sim.mounted, s)
    for fs, refuse, state in (("", False, "unsupported"), ("ntfs", False, "unsupported"), ("exfat", True, "error")):
        sim.disks = []
        scans()
        sim.disks, sim.fs, sim.refuse = ["sda"], fs, refuse
        s = scans(4)
        n = len(sim.cmds)
        scans(3)
        check(f"clé USB : {fs or 'vierge'}{', montage refusé' if refuse else ''} : expliqué, sans nouvel essai chaque seconde",
              s["state"] == state and s["msg"] and len(sim.cmds) == n, f"{s} {sim.cmds[n:]}")
    sim.disks = []
    scans()
    sim.disks, sim.fs, sim.refuse, sim.mounted = ["sda"], "ext4", False, [("/dev/sda2", "/", "ext4")]
    n = len(sim.cmds)
    s = scans()
    check("clé USB : disque du système laissé tel quel", s["state"] == "busy" and len(sim.cmds) == n, f"{s} {sim.cmds[n:]}")
    check("clé USB : montages faits par systemd, visibles des plugins (pas dans l'espace de la page)", sim.host and not sim.own, sim.own)
    shutil.rmtree(T, ignore_errors=True)


# ---------------------------------------------------------------- config.txt

def test_boot_config():
    with open(os.path.join(ROOT, "install.sh"), encoding="utf-8") as f:
        m = re.search(r"^add_cfg\(\) \{\n.*?^\}\n", f.read(), re.M | re.S)
    if not check_found(m):
        return
    T = tempfile.mkdtemp(prefix="audiopitx-cfg-")
    path = os.path.join(T, "config.txt")

    def after(txt):
        with open(path, "w", newline="") as f:
            f.write(txt)
        for _ in range(2):                                      # install.sh relancé : rien en double
            r = subprocess.run(["sh", "-eu", "-c", m.group(0) + "add_cfg dtparam=i2s=on\nadd_cfg dtoverlay=i2s-adc-slave\n"],
                               env={**os.environ, "NEW": path}, capture_output=True, text=True)
            if r.returncode:
                return "erreur : " + r.stderr
        with open(path) as f:
            return f.read()
    two = "dtparam=i2s=on\ndtoverlay=i2s-adc-slave\n"
    for name, txt, want in (
            ("fichier vide", "", "\n[all]\n" + two),
            ("section [all] à la fin", "a=1\n[all]\nb=2\n", "a=1\n[all]\nb=2\n" + two),
            ("section d'un seul modèle à la fin", "[all]\n[pi4]\nb=2\n", "[all]\n[pi4]\nb=2\n\n[all]\n" + two),
            ("dernière ligne sans fin de ligne", "[all]\nb=2", "[all]\nb=2\n" + two),
            ("déjà en place, avec options", "[all]\ndtparam=i2s=on\ndtoverlay=i2s-adc-slave,x\n", "[all]\ndtparam=i2s=on\ndtoverlay=i2s-adc-slave,x\n"),
            ("ligne en commentaire", "[all]\n#dtparam=i2s=on\n", "[all]\n#dtparam=i2s=on\n" + two)):
        got = after(txt)
        check(f"config.txt : {name}", got == want, repr(got))
    shutil.rmtree(T, ignore_errors=True)


def check_found(m):
    check("config.txt : fonction add_cfg trouvée dans install.sh", bool(m))
    return bool(m)


if __name__ == "__main__":
    if not sys.platform.startswith("linux") or os.geteuid() == 0:
        sys.exit("Linux, sans droits root")
    test_boot_config()
    test_usb()
    test_backup()
    test_broken_files()
    print("Données de l'utilisateur :", "tout est bon" if not test_api.FAILS else f"{test_api.FAILS} échec(s)")
    sys.exit(1 if test_api.FAILS else 0)
